"""Read ADRs back from the combolite store through the facade (S3a, #6).

The read companion to :mod:`ingest`. The relational ``adr`` **spine** (the
addressable metadata, keyed ``(repo, number)``) projects cleanly through the
facade, recovering ADR metadata and the spine-to-body pointer (``doc_entry``).

The full markdown **body** is read from the ``adr_bodies`` document store by
:func:`get_body`: ADR-0042 (combolite-core#188) landed the typed document insert
(``INSERT INTO POOL ... { markdown: $0 }``) so the body's fields carry
dictionary names and project by ``Field("name")``, and the positional-parameter
fix so the body actually stores. Both lanes are the preferred facade lane (#2);
the serve ABI 0.5 read surface (#3, combolite-serve ADR-0015/0016) stays
available for the raw-object path. See combolite-selfdoc#6 / #8.
"""

from __future__ import annotations

from dataclasses import dataclass

from .cmbql import lit_int, quote_str
from .embed import Embedder, StubEmbedder
from .facade import Conn, Row, Vector
from .ingest import (
    AUTHORED_TYPE,
    BODY_STORE,
    CAN_READ_TARGET_TYPE,
    CAN_READ_TYPE,
    DEV_STORE,
    EMBARGO_META,
    EMBARGO_STORE,
    MAP_STORE,
    REFERENCES_TYPE,
    SPINE_STORE,
    SUPERSEDES_TYPE,
    TARGET_STORE,
    TS_STORE,
    VEC_STORE,
    Developer,
    _cadence_series_id,
    target_id,
)


@dataclass(frozen=True)
class AdrMeta:
    """An ADR's addressable spine metadata (no body).

    ``doc_entry`` is the engine entry id of the body in the ``adr_bodies``
    document store; :func:`get_body` reads the markdown back through it.
    """

    repo: str
    number: int
    title: str
    status: str
    date: str
    doc_entry: int
    slug: str = ""


def _row_to_meta(row: Row) -> AdrMeta:
    """Build an :class:`AdrMeta` from a spine ``SELECT`` row (7 columns)."""
    return AdrMeta(
        repo=str(row[0]),
        number=int(row[1]),  # type: ignore[call-overload]
        title=str(row[2]),
        status=str(row[3]),
        date=str(row[4]),
        doc_entry=int(row[5]),  # type: ignore[call-overload]
        slug=str(row[6]),
    )


_SPINE_PROJECTION = "repo, number, title, status, date, doc_entry, slug"


def _spine_rows(conn: Conn) -> list[Row]:
    """All spine rows as ``[repo, number, title, status, date, doc_entry, slug]``."""
    return conn.query_rows(f"SELECT {_SPINE_PROJECTION} FROM Scan({quote_str(SPINE_STORE)})")


def get_meta(conn: Conn, repo: str, number: int) -> AdrMeta | None:
    """Recover one ADR's spine metadata by ``(repo, number)``; ``None`` if absent.

    The spine is filtered by ``number`` in CMBQL (a single-column ``WHERE`` is the
    proven facade primitive), then by ``repo`` in Python (the spine key is
    ``(repo, number)``), so a number shared across repos resolves unambiguously.
    """
    rows = conn.query_rows(
        f"SELECT {_SPINE_PROJECTION} "
        f"FROM Scan({quote_str(SPINE_STORE)}) WHERE number == {lit_int(number)}"
    )
    for row in rows:
        meta = _row_to_meta(row)
        if meta.repo == repo:
            return meta
    return None


def list_adrs(conn: Conn, repo: str | None = None) -> list[AdrMeta]:
    """List ADR metadata ordered by ``(repo, number)``.

    With ``repo`` given, only that repository's ADRs; otherwise every ADR in the
    store.
    """
    metas = [_row_to_meta(row) for row in _spine_rows(conn)]
    if repo is not None:
        metas = [m for m in metas if m.repo == repo]
    metas.sort(key=lambda m: (m.repo, m.number))
    return metas


def get_body(conn: Conn, repo: str, number: int) -> str | None:
    """Recover one ADR's full markdown body by ``(repo, number)``; ``None`` if absent.

    Resolves the spine's ``doc_entry`` pointer, then projects the ``markdown``
    field of that body document. The typed document insert (ADR-0042) gives the
    field a dictionary name, so ``Field("markdown")`` resolves; the document scan
    is pinned to the one body by the engine ``$entry_id`` pseudo-field.
    """
    meta = get_meta(conn, repo, number)
    if meta is None:
        return None
    rows = conn.query_rows(
        'SELECT Field("markdown") '
        f"FROM Scan({quote_str(BODY_STORE)}) "
        f'WHERE Field("$entry_id") == {lit_int(meta.doc_entry)}'
    )
    for row in rows:
        value = row[0]
        if isinstance(value, str):
            return value
    return None


_DIRECTIONS = frozenset({"fwd", "rev", "both"})


def _entry_meta_index(conn: Conn) -> tuple[dict[tuple[str, int], int], dict[int, AdrMeta]]:
    """Index the spine once: ``(repo, number) -> entry id`` and ``entry id -> meta``.

    The spine row is the ADR graph node (selfdoc ADR-0005); its engine ``$entry_id``
    is the ``$links`` endpoint, so these two maps turn an ADR key into a traverse
    seed and a reached entry id back into an :class:`AdrMeta`.
    """
    rows = conn.query_rows(
        f'SELECT {_SPINE_PROJECTION}, Field("$entry_id") '
        f"FROM Scan({quote_str(SPINE_STORE)})"
    )
    key_to_entry: dict[tuple[str, int], int] = {}
    entry_to_meta: dict[int, AdrMeta] = {}
    for row in rows:
        meta = _row_to_meta(row)
        entry = row[7]
        if isinstance(entry, int):
            key_to_entry[(meta.repo, meta.number)] = entry
            entry_to_meta[entry] = meta
    return key_to_entry, entry_to_meta


def get_links(
    conn: Conn,
    repo: str,
    number: int,
    link_type: str,
    direction: str = "fwd",
) -> list[AdrMeta]:
    """Return the ADRs one ``link_type`` hop from ``(repo, number)`` (S3c).

    Reads the ``$links`` graph back through the engine ``traverse`` operator
    (combolite-core ADR-0045 / #196). ``direction`` is ``"fwd"`` (edges *out* of
    this ADR, e.g. what it supersedes), ``"rev"`` (edges *in*, e.g. what supersedes
    it), or ``"both"``. The traverse yields reached ``$entry_id``s, mapped back to
    their spine metadata; a reached entry with no spine row is skipped. Returns
    ``[]`` if the ADR is absent. Ordered by ``(repo, number)``.
    """
    if direction not in _DIRECTIONS:
        raise ValueError(f"direction must be one of {sorted(_DIRECTIONS)}, not {direction!r}")
    key_to_entry, entry_to_meta = _entry_meta_index(conn)
    seed = key_to_entry.get((repo, number))
    if seed is None:
        return []
    # link_type / direction go in as CMBQL string literals (direction is checked
    # against the allow-list above; quote_str escapes the type name) -- no
    # interpolation of untrusted text into the query.
    rows = conn.query_rows(
        'SELECT Field("$entry_id") '
        f"FROM Scan({quote_str(SPINE_STORE)}) "
        f'WHERE Field("$entry_id") == {lit_int(seed)} '
        f"| traverse(link: {quote_str(link_type)}, dir: {quote_str(direction)}, min: 1, max: 1)"
    )
    reached: list[AdrMeta] = []
    for row in rows:
        entry = row[0]
        if isinstance(entry, int):
            meta = entry_to_meta.get(entry)
            if meta is not None:
                reached.append(meta)
    reached.sort(key=lambda m: (m.repo, m.number))
    return reached


def get_supersedes(conn: Conn, repo: str, number: int) -> list[AdrMeta]:
    """The ADRs that ``(repo, number)`` supersedes (outgoing ``supersedes`` edges)."""
    return get_links(conn, repo, number, SUPERSEDES_TYPE, "fwd")


def get_superseded_by(conn: Conn, repo: str, number: int) -> list[AdrMeta]:
    """The ADRs that supersede ``(repo, number)`` (incoming ``supersedes`` edges)."""
    return get_links(conn, repo, number, SUPERSEDES_TYPE, "rev")


def get_references(conn: Conn, repo: str, number: int) -> list[AdrMeta]:
    """The ADRs that ``(repo, number)`` references (outgoing ``references`` edges)."""
    return get_links(conn, repo, number, REFERENCES_TYPE, "fwd")


@dataclass(frozen=True)
class GraphEdge:
    """A directed cross-reference edge ``src -> dst`` of a given ``link_type``."""

    src: int
    dst: int
    link_type: str


def neighborhood(
    conn: Conn, repo: str, number: int, depth: int = 1
) -> tuple[list[AdrMeta], list[GraphEdge]]:
    """Return the ADRs reachable from ``(repo, number)`` within ``depth`` hops + their edges.

    Breadth-first over the ``supersedes`` and ``references`` graph, following edges in both
    directions (so both "what this supersedes" and "what supersedes this" are reached). Each
    :class:`GraphEdge` records the true direction (``src -> dst``). Nodes and edges are
    de-duplicated and deterministically ordered. Returns ``([], [])`` if the ADR is absent.

    :param conn: an open connection.
    :param repo: the repository label.
    :param number: the ADR to start from.
    :param depth: the maximum number of hops (>= 1).
    :returns: ``(nodes, edges)`` — reachable ADR metadata and the directed edges between them.
    :raises ValueError: if ``depth`` is not positive.
    """
    if depth < 1:
        raise ValueError("depth must be at least 1")
    seed = get_meta(conn, repo, number)
    if seed is None:
        return ([], [])
    metas: dict[int, AdrMeta] = {number: seed}
    edges: set[GraphEdge] = set()
    frontier = {number}
    seen = {number}
    for _ in range(depth):
        nxt: set[int] = set()
        for num in frontier:
            for link_type in (SUPERSEDES_TYPE, REFERENCES_TYPE):
                for m in get_links(conn, repo, num, link_type, "fwd"):
                    edges.add(GraphEdge(num, m.number, link_type))
                    metas[m.number] = m
                    if m.number not in seen:
                        nxt.add(m.number)
                for m in get_links(conn, repo, num, link_type, "rev"):
                    edges.add(GraphEdge(m.number, num, link_type))
                    metas[m.number] = m
                    if m.number not in seen:
                        nxt.add(m.number)
        seen |= nxt
        frontier = nxt
        if not frontier:
            break
    nodes = sorted(metas.values(), key=lambda x: (x.repo, x.number))
    ordered = sorted(edges, key=lambda e: (e.src, e.dst, e.link_type))
    return (nodes, ordered)


@dataclass(frozen=True)
class SearchHit:
    """One semantic-search result: an ADR and its distance to the query."""

    adr: AdrMeta
    score: float  # engine distance (cosine: lower is nearer)


def _vec_entry_map(conn: Conn) -> dict[int, tuple[str, int]]:
    """Map each vector entry id to its ADR ``(repo, number)`` (the ingest-time link)."""
    rows = conn.query_rows(f"SELECT vec_entry, repo, number FROM Scan({quote_str(MAP_STORE)})")
    out: dict[int, tuple[str, int]] = {}
    for row in rows:
        vec_entry, repo, number = row[0], row[1], row[2]
        if isinstance(vec_entry, int) and isinstance(repo, str) and isinstance(number, int):
            out[vec_entry] = (repo, number)
    return out


def semantic_search(
    conn: Conn, query: str, k: int = 5, embedder: Embedder | None = None
) -> list[SearchHit]:
    """Return the ``k`` ADRs whose embedding is nearest to ``query`` (ADR-0008 S4a).

    Embeds ``query`` with ``embedder`` (default :class:`StubEmbedder`, which MUST
    match the one used at ingest -- same model/dimension -- or the collection
    rejects the query vector), runs the engine ``VectorSearch`` operator through the
    facade (the query embedding is a bound parameter, combolite-core ADR-0046 /
    #199), then resolves each hit's vector entry id back to its ADR via the ingest
    map (:func:`ingest.ingest_vectors`). Nearest first; a hit whose ADR is absent is
    skipped. ``k`` must be a positive integer.
    """
    if k < 1:
        raise ValueError("k must be at least 1")
    emb = embedder or StubEmbedder()
    qvec = emb.embed(query)
    rows = conn.query_rows(
        'SELECT Field("$entry_id"), Field("$score") '
        f"FROM VectorSearch(Scan({quote_str(VEC_STORE)}), "
        f'field: "$vector", near: $0, k: {lit_int(k)})',
        [Vector(qvec)],
    )
    vec_to_key = _vec_entry_map(conn)
    key_to_entry, entry_to_meta = _entry_meta_index(conn)
    hits: list[SearchHit] = []
    for row in rows:
        vec_entry, score = row[0], row[1]
        if not isinstance(vec_entry, int):
            continue
        key = vec_to_key.get(vec_entry)
        if key is None:
            continue
        spine_entry = key_to_entry.get(key)
        meta = entry_to_meta.get(spine_entry) if spine_entry is not None else None
        if meta is None:
            continue
        dist = float(score) if isinstance(score, (int, float)) else 0.0
        hits.append(SearchHit(adr=meta, score=dist))
    return hits


def cadence_points(conn: Conn, series: int | None = None) -> list[int]:
    """Return the decision-cadence point timestamps, oldest first (ADR-0008 S4b).

    Reads the series' points through the engine ``TimeSeries`` leaf source (core
    ADR-0048), projecting each point's ``$timestamp``. One timestamp per ADR
    ingested by :func:`ingest.ingest_cadence`.
    """
    sid = series if series is not None else _cadence_series_id(conn)
    rows = conn.query_rows(
        f'SELECT Field("$timestamp") FROM TimeSeries(store: {quote_str(TS_STORE)}, '
        f"series: {lit_int(sid)})"
    )
    return sorted(int(r[0]) for r in rows if isinstance(r[0], int))


def cadence_count(
    conn: Conn, from_s: int, to_s: int, series: int | None = None
) -> int:
    """Count decision-cadence points in ``[from_s, to_s)`` -- a cadence bucket.

    In-engine count-in-range: the ``TimeSeries`` leaf (core ADR-0048) bounded by
    ``from``/``to``, aggregated by ``count(*)``. ``from_s``/``to_s`` are UTC
    epoch-seconds (matching :func:`ingest.ingest_cadence`). Returns the number of
    decisions in the window.
    """
    sid = series if series is not None else _cadence_series_id(conn)
    rows = conn.query_rows(
        f"SELECT n FROM TimeSeries(store: {quote_str(TS_STORE)}, series: {lit_int(sid)}, "
        f"from: {lit_int(from_s)}, to: {lit_int(to_s)}) | aggregate(n: count(*))"
    )
    if not rows:
        return 0
    val = rows[0][0]
    return int(val) if isinstance(val, int) else 0


def embargo_enclave_id(conn: Conn) -> int | None:
    """The embargo enclave's id, from the plaintext meta table (ADR-0008 S4c).

    Returns None if the embargo lane was never provisioned
    (:func:`ingest.ensure_embargo_schema`). The id is not secret; the bodies are.
    """
    rows = conn.query_rows(f"SELECT enclave_id FROM Scan({quote_str(EMBARGO_META)})")
    ids = [r[0] for r in rows if isinstance(r[0], int)]
    return ids[0] if ids else None


def open_embargo(conn: Conn) -> None:
    """Open the embargo enclave so its bodies decrypt (ADR-0008 S4c).

    Requires the connection to carry the master key (opened with
    ``master_key_uri``) and the enclave key in ``EMBARGO_KEY_ENV``. Raises if the
    lane was never provisioned; a wrong key fails closed (CDB_E_SECURITY).
    """
    eid = embargo_enclave_id(conn)
    if eid is None:
        raise RuntimeError("embargo enclave not provisioned; call ensure_embargo_schema first")
    conn.open_enclave(eid)


def get_embargoed(conn: Conn) -> list[tuple[str, int, str]]:
    """Every embargoed ADR body as ``(repo, number, markdown)`` (ADR-0008 S4c).

    The embargo enclave MUST be open (call :func:`open_embargo` first); a read
    without it fails closed -- ``CdbStatusError`` with status ``CDB_E_SECURITY``,
    the encrypted-at-rest guarantee. The bodies are the documents authored by
    :func:`ingest.ingest_embargoed`.
    """
    rows = conn.query_rows(
        f'SELECT Field("repo"), Field("number"), Field("markdown") '
        f"FROM Scan({quote_str(EMBARGO_STORE)})"
    )
    out: list[tuple[str, int, str]] = []
    for r in rows:
        if isinstance(r[0], str) and isinstance(r[1], int) and isinstance(r[2], str):
            out.append((r[0], r[1], r[2]))
    return out


# --- Multi-rights accessors (ADR-0022 slice 3) -----------------------------
# Read the developers lane + authored/can_read edges back. A developer node is its
# ``developers`` row; an edge is dev -> ADR, so fwd from a developer reaches ADRs
# (spine) and rev from an ADR reaches developers. Access is MODELED, not enforced:
# ``can_read`` reports the recorded grants; enforcement is a consumer (ADR-0022).
def _dev_index(conn: Conn) -> tuple[dict[str, int], dict[int, Developer]]:
    """Index developers once: ``dev_id -> entry id`` and ``entry id -> Developer``."""
    rows = conn.query_rows(
        f'SELECT dev_id, name, handle, Field("$entry_id") FROM Scan({quote_str(DEV_STORE)})'
    )
    id_to_entry: dict[str, int] = {}
    entry_to_dev: dict[int, Developer] = {}
    for row in rows:
        dev_id, name, handle, entry = row[0], row[1], row[2], row[3]
        if isinstance(dev_id, str) and isinstance(entry, int):
            dev = Developer(
                dev_id=dev_id,
                name=name if isinstance(name, str) else "",
                handle=handle if isinstance(handle, str) else "",
            )
            id_to_entry[dev_id] = entry
            entry_to_dev[entry] = dev
    return id_to_entry, entry_to_dev


def _adrs_from_developer(conn: Conn, dev_id: str, link_type: str) -> list[AdrMeta]:
    """ADRs one ``link_type`` hop out of developer ``dev_id`` (fwd)."""
    id_to_entry, _ = _dev_index(conn)
    seed = id_to_entry.get(dev_id)
    if seed is None:
        return []
    _, entry_to_meta = _entry_meta_index(conn)
    rows = conn.query_rows(
        'SELECT Field("$entry_id") '
        f"FROM Scan({quote_str(DEV_STORE)}) "
        f'WHERE Field("$entry_id") == {lit_int(seed)} '
        f'| traverse(link: {quote_str(link_type)}, dir: "fwd", min: 1, max: 1)'
    )
    out = [entry_to_meta[r[0]] for r in rows if isinstance(r[0], int) and r[0] in entry_to_meta]
    out.sort(key=lambda m: (m.repo, m.number))
    return out


def _developers_to_adr(conn: Conn, repo: str, number: int, link_type: str) -> list[Developer]:
    """Developers one ``link_type`` hop into ADR ``(repo, number)`` (rev)."""
    key_to_entry, _ = _entry_meta_index(conn)
    seed = key_to_entry.get((repo, number))
    if seed is None:
        return []
    _, entry_to_dev = _dev_index(conn)
    rows = conn.query_rows(
        'SELECT Field("$entry_id") '
        f"FROM Scan({quote_str(SPINE_STORE)}) "
        f'WHERE Field("$entry_id") == {lit_int(seed)} '
        f'| traverse(link: {quote_str(link_type)}, dir: "rev", min: 1, max: 1)'
    )
    out = [entry_to_dev[r[0]] for r in rows if isinstance(r[0], int) and r[0] in entry_to_dev]
    out.sort(key=lambda d: d.dev_id)
    return out


def authored_by(conn: Conn, dev_id: str) -> list[AdrMeta]:
    """ADRs ``dev_id`` authored (ADR-0022). ``[]`` if the developer is absent."""
    return _adrs_from_developer(conn, dev_id, AUTHORED_TYPE)


def can_read(conn: Conn, dev_id: str) -> list[AdrMeta]:
    """ADRs ``dev_id`` may read (ADR-0022; modeled, not enforced). ``[]`` if absent."""
    return _adrs_from_developer(conn, dev_id, CAN_READ_TYPE)


def authors_of(conn: Conn, repo: str, number: int) -> list[Developer]:
    """Developers who authored ADR ``(repo, number)`` (ADR-0022). ``[]`` if absent."""
    return _developers_to_adr(conn, repo, number, AUTHORED_TYPE)


def readers_of(conn: Conn, repo: str, number: int) -> list[Developer]:
    """Developers who may read ADR ``(repo, number)`` (ADR-0022; modeled). ``[]`` if absent."""
    return _developers_to_adr(conn, repo, number, CAN_READ_TYPE)


# --- Multi-rights: non-ADR can_read targets (ADR-0022 slice 5) --------------
@dataclass(frozen=True)
class RightsTarget:
    """A grantable non-ADR read target: a ``kind`` (repo / enclave) and a ``name``."""

    target_id: str
    kind: str
    name: str


def _target_index(conn: Conn) -> tuple[dict[str, int], dict[int, RightsTarget]]:
    """Index rights targets once: ``target_id -> entry`` and ``entry -> RightsTarget``."""
    rows = conn.query_rows(
        f'SELECT target_id, kind, name, Field("$entry_id") FROM Scan({quote_str(TARGET_STORE)})'
    )
    id_to_entry: dict[str, int] = {}
    entry_to_target: dict[int, RightsTarget] = {}
    for row in rows:
        tid, kind, name, entry = row[0], row[1], row[2], row[3]
        if isinstance(tid, str) and isinstance(kind, str) and isinstance(entry, int):
            id_to_entry[tid] = entry
            entry_to_target[entry] = RightsTarget(
                target_id=tid, kind=kind, name=name if isinstance(name, str) else ""
            )
    return id_to_entry, entry_to_target


def readable_targets(conn: Conn, dev_id: str) -> list[RightsTarget]:
    """The non-ADR targets ``dev_id`` may read (ADR-0022; modeled). ``[]`` if absent.

    Separate from :func:`can_read` (which returns ADR targets) -- a distinct edge
    type keeps the two from bleeding together. Ordered by ``target_id``.
    """
    id_to_entry, _ = _dev_index(conn)
    seed = id_to_entry.get(dev_id)
    if seed is None:
        return []
    _, entry_to_target = _target_index(conn)
    rows = conn.query_rows(
        'SELECT Field("$entry_id") '
        f"FROM Scan({quote_str(DEV_STORE)}) "
        f'WHERE Field("$entry_id") == {lit_int(seed)} '
        f'| traverse(link: {quote_str(CAN_READ_TARGET_TYPE)}, dir: "fwd", min: 1, max: 1)'
    )
    out = [entry_to_target[r[0]] for r in rows if isinstance(r[0], int) and r[0] in entry_to_target]
    out.sort(key=lambda t: t.target_id)
    return out


def target_readers(conn: Conn, kind: str, name: str) -> list[Developer]:
    """Developers who may read the non-ADR target ``kind:name`` (ADR-0022). ``[]`` if absent."""
    id_to_entry, _ = _target_index(conn)
    seed = id_to_entry.get(target_id(kind, name))
    if seed is None:
        return []
    _, entry_to_dev = _dev_index(conn)
    rows = conn.query_rows(
        'SELECT Field("$entry_id") '
        f"FROM Scan({quote_str(TARGET_STORE)}) "
        f'WHERE Field("$entry_id") == {lit_int(seed)} '
        f'| traverse(link: {quote_str(CAN_READ_TARGET_TYPE)}, dir: "rev", min: 1, max: 1)'
    )
    out = [entry_to_dev[r[0]] for r in rows if isinstance(r[0], int) and r[0] in entry_to_dev]
    out.sort(key=lambda d: d.dev_id)
    return out
