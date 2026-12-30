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
from .facade import Conn, Row
from .ingest import BODY_STORE, REFERENCES_TYPE, SPINE_STORE, SUPERSEDES_TYPE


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


def _row_to_meta(row: Row) -> AdrMeta:
    """Build an :class:`AdrMeta` from a spine ``SELECT`` row (6 columns)."""
    return AdrMeta(
        repo=str(row[0]),
        number=int(row[1]),  # type: ignore[call-overload]
        title=str(row[2]),
        status=str(row[3]),
        date=str(row[4]),
        doc_entry=int(row[5]),  # type: ignore[call-overload]
    )


def _spine_rows(conn: Conn) -> list[Row]:
    """All spine rows as ``[repo, number, title, status, date, doc_entry]``."""
    return conn.query_rows(
        f"SELECT repo, number, title, status, date, doc_entry FROM Scan({quote_str(SPINE_STORE)})"
    )


def get_meta(conn: Conn, repo: str, number: int) -> AdrMeta | None:
    """Recover one ADR's spine metadata by ``(repo, number)``; ``None`` if absent.

    The spine is filtered by ``number`` in CMBQL (a single-column ``WHERE`` is the
    proven facade primitive), then by ``repo`` in Python (the spine key is
    ``(repo, number)``), so a number shared across repos resolves unambiguously.
    """
    rows = conn.query_rows(
        "SELECT repo, number, title, status, date, doc_entry "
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
        'SELECT repo, number, title, status, date, doc_entry, Field("$entry_id") '
        f"FROM Scan({quote_str(SPINE_STORE)})"
    )
    key_to_entry: dict[tuple[str, int], int] = {}
    entry_to_meta: dict[int, AdrMeta] = {}
    for row in rows:
        meta = _row_to_meta(row)
        entry = row[6]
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
