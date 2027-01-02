"""Ingest ADR markdown into the combolite store through the facade (S2.2).

Writes two of the ADR-0002 models: the relational ``adr`` spine (the
addressable metadata, by ``(repo, number)``) and the ``adr_bodies`` document
store (the full markdown, so the store round-trips back to the committed
``.md``). The spine's ``doc_entry`` column points at the body's engine-assigned
entry id, recovered via the ``$entry_id`` pseudo-field after the insert.

S2.2b adds the ``$links`` cross-reference graph: :func:`ingest_links` writes a
``supersedes`` edge per :attr:`AdrRecord.supersedes` and a ``references`` edge per
:attr:`AdrRecord.references`, between the spine rows (the ADR node is the spine
row, whose store id is recoverable from ``create_table`` and whose entry id is the
``$entry_id`` pseudo-field -- selfdoc ADR-0005). Edges are authored through the
facade link-type API (core ADR-0044 / #194): ``cdb_conn_create_link_type`` returns
the numeric type id that ``LINK <type> FROM store:entry TO store:entry`` needs.

The vector / time-series / enclave models are later slices (S4); see
``docs/dev/plan.md``.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .cmbql import lit_int, quote_str
from .embed import Embedder, StubEmbedder
from .facade import (
    CDB_TS_SECONDS,
    CDB_TYPE_F64,
    TYPE_INT,
    TYPE_STRING,
    Column,
    Conn,
    Vector,
)
from .parser import AdrRecord, parse_adr_dir
from .rights_source import TargetGrant

# CMBQL string literals cap at 512 bytes; spine values are all short, so they go
# in as escaped literals. A value at risk of exceeding this (none on the spine
# today) would need a bound parameter instead.
_LITERAL_MAX = 512

SPINE_STORE = "adr"
BODY_STORE = "adr_bodies"

# Recommended ``Conn(max_record_bytes=...)`` for a database that holds ADR
# bodies: the engine's facade cap (``CDB_FACADE_MAX_RECORD``, 1 MiB). The
# default 4 KiB would cap a body at one page; an ADR's markdown can exceed it,
# so the body document store needs the raised bound (ADR-0042). A body larger
# than this is refused fail-closed rather than truncated.
BODY_MAX_BYTES = 1024 * 1024

_SPINE_COLUMNS = [
    Column("repo", TYPE_STRING, not_null=True),
    Column("number", TYPE_INT, not_null=True),
    Column("title", TYPE_STRING),
    Column("status", TYPE_STRING),
    Column("date", TYPE_STRING),
    Column("doc_entry", TYPE_INT),
    Column("slug", TYPE_STRING),
]


def ensure_schema(conn: Conn) -> int:
    """Create the relational spine and the document body store (idempotent per db).

    Returns the spine store id.
    """
    store = conn.create_table(SPINE_STORE, _SPINE_COLUMNS, primary_key=[0, 1])
    conn.exec(f"CREATE STORE {quote_str(BODY_STORE)} MODEL document;")
    return store


def _newest_body_entry(conn: Conn) -> int:
    """Return the highest body entry id (the one just inserted, single-writer)."""
    rows = conn.query_rows(f'SELECT Field("$entry_id") FROM Scan({quote_str(BODY_STORE)})')
    ids = [r[0] for r in rows if isinstance(r[0], int)]
    return max(ids) if ids else 0


def _spine_literal(value: str) -> str:
    """Escape a short spine string as a CMBQL literal (bounded by the 512 cap)."""
    if len(value.encode("utf-8")) > _LITERAL_MAX:
        raise ValueError(f"spine value exceeds the {_LITERAL_MAX}-byte CMBQL literal cap")
    return quote_str(value)


def ingest_adr(conn: Conn, rec: AdrRecord) -> int:
    """Write one ADR: its document body, then its spine row. Returns ``doc_entry``.

    The body is authored with the typed document form
    ``INSERT INTO POOL "adr_bodies" { markdown: $0, title: $1 }`` (ADR-0042), so
    its fields carry dictionary *names* and are projectable by ``Field("name")``
    -- the retrieval body lane (:func:`retrieve.get_body`) reads ``markdown``
    back. The large markdown rides a bound parameter (``$0``), past the 512-byte
    CMBQL string-literal cap; the connection must be opened with a
    ``max_record_bytes`` large enough for the body (see :data:`BODY_MAX_BYTES`).
    The *spine* values are all short and go in as escaped literals.
    """
    conn.exec(
        f"INSERT INTO POOL {quote_str(BODY_STORE)} {{ markdown: $0, title: $1 }};",
        params=[rec.markdown, rec.title],
    )
    doc_entry = _newest_body_entry(conn)
    conn.exec(
        f"INSERT INTO TABLE {quote_str(SPINE_STORE)} "
        f"(repo, number, title, status, date, doc_entry, slug) VALUES ("
        f"{_spine_literal(rec.repo)}, {lit_int(rec.number)}, {_spine_literal(rec.title)}, "
        f"{_spine_literal(rec.status)}, {_spine_literal(rec.date)}, {lit_int(doc_entry)}, "
        f"{_spine_literal(rec.slug)});"
    )
    return doc_entry


def ingest_dir(conn: Conn, directory: str | Path, repo: str) -> list[AdrRecord]:
    """Parse and ingest every ADR in ``directory`` for ``repo`` (ascending number)."""
    records = parse_adr_dir(directory, repo)
    for rec in records:
        ingest_adr(conn, rec)
    return records


# $links cross-reference edge types (ADR-0002 §3 graph model): the active
# "supersedes" relation and the generic cross-reference ("xref" in ADR-0002).
SUPERSEDES_TYPE = "supersedes"
REFERENCES_TYPE = "references"


def _spine_entry_map(conn: Conn) -> dict[tuple[str, int], int]:
    """Map each ``(repo, number)`` to its spine row's engine entry id.

    The ADR node is the spine row (selfdoc ADR-0005); its entry id is the link
    endpoint. Read via the ``$entry_id`` pseudo-field alongside the key columns.
    """
    rows = conn.query_rows(
        f'SELECT repo, number, Field("$entry_id") FROM Scan({quote_str(SPINE_STORE)})'
    )
    out: dict[tuple[str, int], int] = {}
    for row in rows:
        repo, number, entry = row[0], row[1], row[2]
        if isinstance(repo, str) and isinstance(number, int) and isinstance(entry, int):
            out[(repo, number)] = entry
    return out


def ingest_links(conn: Conn, records: list[AdrRecord], spine_store: int) -> int:
    """Write the ``$links`` cross-reference edges for already-ingested ``records``.

    Call after :func:`ingest_dir` (every spine row must exist so a reference
    resolves to an endpoint). ``spine_store`` is the id from :func:`ensure_schema`.
    Ensures the two link types (idempotent), then for each record writes a
    ``supersedes`` edge per :attr:`AdrRecord.supersedes` target and a
    ``references`` edge per :attr:`AdrRecord.references` target, each from the
    record's spine row to the target's. A reference to an ADR that is not in the
    store (a dangling cross-reference) is skipped. Returns the number of edges
    written.
    """
    supersedes_type = conn.ensure_link_type(SUPERSEDES_TYPE)
    references_type = conn.ensure_link_type(REFERENCES_TYPE)
    entries = _spine_entry_map(conn)
    written = 0
    for rec in records:
        src = entries.get((rec.repo, rec.number))
        if src is None:  # pragma: no cover - a record is always in the store
            continue
        edges: list[tuple[int, tuple[int, ...]]] = [
            (supersedes_type, rec.supersedes),
            (references_type, rec.references),
        ]
        for type_id, targets in edges:
            for number in targets:
                dst = entries.get((rec.repo, number))
                if dst is None:
                    continue  # dangling cross-reference: the target ADR is not stored
                conn.exec(
                    f"LINK {lit_int(type_id)} "
                    f"FROM {lit_int(spine_store)}:{lit_int(src)} "
                    f"TO {lit_int(spine_store)}:{lit_int(dst)};"
                )
                written += 1
    return written


# --- Slice 1 (ADR-0022): developers + access-rights edges -------------------
# Flat multi-rights: a ``developers`` relational table (attributes) plus two graph
# edge types into the existing ``$links`` lane -- ``authored`` (a developer wrote
# an ADR) and ``can_read`` (a developer may read an ADR). No organization entity
# (ADR-0022 non-goal). A developer node is its row in DEV_STORE (its ``$entry_id``
# is the link endpoint), mirroring the ADR-node-is-the-spine-row pattern. Access is
# MODELED, not enforced -- enforcement is a consumer (ADR-0022). ``can_read`` to a
# repo or enclave target is a later slice (those need node handles ADRs have today).
DEV_STORE = "developers"
AUTHORED_TYPE = "authored"
CAN_READ_TYPE = "can_read"

_DEV_COLUMNS = [
    Column("dev_id", TYPE_STRING, not_null=True),
    Column("name", TYPE_STRING),
    Column("handle", TYPE_STRING),
]


class GrantError(ValueError):
    """An access-rights edge named a developer or ADR not in the store (fail-closed)."""


@dataclass(frozen=True)
class Developer:
    """A developer: a stable ``dev_id`` plus display ``name`` and ``handle``.

    ``handle`` is a git/login handle, never an email (privacy, master §5). There is
    no organization -- developers are flat (ADR-0022).
    """

    dev_id: str
    name: str = ""
    handle: str = ""


def ensure_dev_schema(conn: Conn) -> int:
    """Create the ``developers`` table + register its edge types; return its store id.

    Registers ``authored`` and ``can_read`` (idempotent) so a reader can filter on
    either type even before any edge of that type exists -- a ``traverse`` over an
    unregistered link type does not filter, so an unwritten ``can_read`` would wrongly
    match the ``authored`` edges (ADR-0022 slice 1).
    """
    store = conn.create_table(DEV_STORE, _DEV_COLUMNS, primary_key=[0])
    conn.ensure_link_type(AUTHORED_TYPE)
    conn.ensure_link_type(CAN_READ_TYPE)
    return store


def ingest_developer(conn: Conn, dev: Developer) -> None:
    """Insert one developer row. Call after :func:`ensure_dev_schema`."""
    conn.exec(
        f"INSERT INTO TABLE {quote_str(DEV_STORE)} (dev_id, name, handle) VALUES ("
        f"{quote_str(dev.dev_id)}, {quote_str(dev.name)}, {quote_str(dev.handle)});"
    )


def _dev_entry_map(conn: Conn) -> dict[str, int]:
    """Map each ``dev_id`` to its ``developers`` row entry id (the link endpoint)."""
    rows = conn.query_rows(
        f'SELECT dev_id, Field("$entry_id") FROM Scan({quote_str(DEV_STORE)})'
    )
    out: dict[str, int] = {}
    for row in rows:
        dev_id, entry = row[0], row[1]
        if isinstance(dev_id, str) and isinstance(entry, int):
            out[dev_id] = entry
    return out


def _link_grant(
    conn: Conn,
    dev_id: str,
    repo: str,
    number: int,
    link_type: str,
    *,
    spine_store: int,
    dev_store: int,
) -> None:
    """Write one ``developer -link_type-> adr`` edge, fail-closed.

    A grant to a developer or ADR not in the store raises :class:`GrantError`
    (ADR-0022 cardinality: an edge to a missing entity is rejected, not skipped --
    unlike a free-text ADR cross-reference, a grant is authored data). Ensures the
    link type (idempotent). The developer node is ``dev_store:dev_entry``; the ADR
    node is ``spine_store:adr_entry``.
    """
    src = _dev_entry_map(conn).get(dev_id)
    if src is None:
        raise GrantError(f"unknown developer {dev_id!r}")
    dst = _spine_entry_map(conn).get((repo, number))
    if dst is None:
        raise GrantError(f"unknown ADR {repo}#{number}")
    type_id = conn.ensure_link_type(link_type)
    conn.exec(
        f"LINK {lit_int(type_id)} "
        f"FROM {lit_int(dev_store)}:{lit_int(src)} "
        f"TO {lit_int(spine_store)}:{lit_int(dst)};"
    )


def link_authored(
    conn: Conn,
    dev_id: str,
    repo: str,
    number: int,
    *,
    spine_store: int,
    dev_store: int,
) -> None:
    """Record that ``dev_id`` authored ADR ``(repo, number)`` (ADR-0022). Fail-closed."""
    _link_grant(
        conn, dev_id, repo, number, AUTHORED_TYPE, spine_store=spine_store, dev_store=dev_store
    )


def link_can_read(
    conn: Conn,
    dev_id: str,
    repo: str,
    number: int,
    *,
    spine_store: int,
    dev_store: int,
) -> None:
    """Record that ``dev_id`` may read ADR ``(repo, number)`` (ADR-0022). Fail-closed.

    Access is MODELED, not enforced -- enforcement is a consumer. A ``can_read``
    target that is a repo or enclave is a later slice.
    """
    _link_grant(
        conn, dev_id, repo, number, CAN_READ_TYPE, spine_store=spine_store, dev_store=dev_store
    )


# --- Slice 5 (ADR-0022): can_read to a non-ADR target (repo / enclave) ------
# An ADR node is its spine row; a repo or enclave has no such row, so a grantable
# non-ADR target is a row in ``rights_targets`` (kind + name), and its node is that
# row. A DISTINCT edge type (``can_read_target``) keeps these edges single-target-
# store, so a reader never confuses a target entry with an ADR (spine) entry -- the
# ``can_read`` type stays dev -> ADR only. Access is still MODELED, not enforced: a
# ``can_read_target`` to ``enclave:embargo`` records the grant; the enclave's own
# KEK boundary is what actually gates decryption (ADR-0022; core ADR-0028).
TARGET_STORE = "rights_targets"
CAN_READ_TARGET_TYPE = "can_read_target"
TARGET_KINDS = ("repo", "enclave")

_TARGET_COLUMNS = [
    Column("target_id", TYPE_STRING, not_null=True),  # f"{kind}:{name}"
    Column("kind", TYPE_STRING, not_null=True),
    Column("name", TYPE_STRING, not_null=True),
]


def target_id(kind: str, name: str) -> str:
    """The stable id of a grantable non-ADR target: ``f"{kind}:{name}"``."""
    return f"{kind}:{name}"


def ensure_rights_targets_schema(conn: Conn) -> int:
    """Create the ``rights_targets`` table + register the ``can_read_target`` type.

    Registers the edge type (idempotent) so a reader can filter on it before any
    such edge exists (see :func:`ensure_dev_schema`). Returns the store id.
    """
    store = conn.create_table(TARGET_STORE, _TARGET_COLUMNS, primary_key=[0])
    conn.ensure_link_type(CAN_READ_TARGET_TYPE)
    return store


def ingest_target(conn: Conn, kind: str, name: str) -> None:
    """Insert one grantable target row (ADR-0022 slice 5). Fail-closed on a bad kind.

    ``kind`` must be one of :data:`TARGET_KINDS` (``repo`` / ``enclave``); anything
    else raises :class:`GrantError`. Call after :func:`ensure_rights_targets_schema`.
    """
    if kind not in TARGET_KINDS:
        raise GrantError(f"unknown target kind {kind!r} (expected one of {TARGET_KINDS})")
    conn.exec(
        f"INSERT INTO TABLE {quote_str(TARGET_STORE)} (target_id, kind, name) VALUES ("
        f"{quote_str(target_id(kind, name))}, {quote_str(kind)}, {quote_str(name)});"
    )


def _target_entry_map(conn: Conn) -> dict[str, int]:
    """Map each ``target_id`` to its ``rights_targets`` row entry id (the endpoint)."""
    rows = conn.query_rows(
        f'SELECT target_id, Field("$entry_id") FROM Scan({quote_str(TARGET_STORE)})'
    )
    out: dict[str, int] = {}
    for row in rows:
        tid, entry = row[0], row[1]
        if isinstance(tid, str) and isinstance(entry, int):
            out[tid] = entry
    return out


def link_can_read_target(
    conn: Conn,
    dev_id: str,
    kind: str,
    name: str,
    *,
    dev_store: int,
    target_store: int,
) -> None:
    """Record that ``dev_id`` may read the non-ADR target ``kind:name`` (ADR-0022). Fail-closed.

    Raises :class:`GrantError` if the developer or the target is not in the store.
    Access is MODELED, not enforced -- enforcement is a consumer.
    """
    src = _dev_entry_map(conn).get(dev_id)
    if src is None:
        raise GrantError(f"unknown developer {dev_id!r}")
    dst = _target_entry_map(conn).get(target_id(kind, name))
    if dst is None:
        raise GrantError(f"unknown target {target_id(kind, name)!r}")
    type_id = conn.ensure_link_type(CAN_READ_TARGET_TYPE)
    conn.exec(
        f"LINK {lit_int(type_id)} "
        f"FROM {lit_int(dev_store)}:{lit_int(src)} "
        f"TO {lit_int(target_store)}:{lit_int(dst)};"
    )


def ingest_target_grants(
    conn: Conn,
    grants: list[TargetGrant],
    *,
    dev_store: int,
    target_store: int,
) -> int:
    """Populate ``rights_targets`` rows + ``can_read_target`` edges from the grant source.

    The committed ``can_read_target`` source (``docs/rights/targets.md`` parsed to
    :class:`~combolite_selfdoc.rights_source.TargetGrant` rows, ADR-0028): creates each
    not-yet-present target row (idempotent; fail-closed on a bad kind via :func:`ingest_target`),
    a ``developers`` row for each distinct not-yet-present reader, then one ``can_read_target``
    edge per (reader, target). Call after :func:`ensure_rights_targets_schema` and
    :func:`ensure_dev_schema`. Access is modeled, not enforced (ADR-0022). Returns the edge
    count.
    """
    existing_targets = set(_target_entry_map(conn))
    for grant in grants:
        tid = target_id(grant.kind, grant.name)
        if tid not in existing_targets:
            ingest_target(conn, grant.kind, grant.name)
            existing_targets.add(tid)

    existing_devs = set(_dev_entry_map(conn))
    new_devs: list[str] = []
    for grant in grants:
        for handle in grant.readers:
            if handle not in existing_devs and handle not in new_devs:
                new_devs.append(handle)
    for handle in new_devs:
        ingest_developer(conn, Developer(dev_id=handle, handle=handle))

    written = 0
    for grant in grants:
        for handle in grant.readers:
            link_can_read_target(
                conn, handle, grant.kind, grant.name,
                dev_store=dev_store, target_store=target_store,
            )
            written += 1
    return written


def ingest_authorship(
    conn: Conn,
    records: list[AdrRecord],
    *,
    spine_store: int,
    dev_store: int,
) -> int:
    """Populate developers + ``authored`` edges from the records' ``## Authors`` (ADR-0022 slice 2).

    The authored provenance source: each record's :attr:`AdrRecord.authors` (handles
    from its committed ``## Authors`` section). Creates a ``developers`` row for each
    distinct, not-yet-present author (``dev_id`` = handle), then writes one
    ``authored`` edge per (author, ADR) -- many-to-many. Call after
    :func:`ingest_dir` and :func:`ensure_dev_schema`. Idempotent developer creation
    (skips handles already in the table). Returns the number of edges written.

    Git-derived authorship for records with no ``## Authors`` section is a later
    slice (non-hermetic; a privacy decision on name/handle mapping); this populates
    only the authored source of truth.
    """
    existing = set(_dev_entry_map(conn))
    new_devs: list[str] = []
    for rec in records:
        for handle in rec.authors:
            if handle not in existing and handle not in new_devs:
                new_devs.append(handle)
    for handle in new_devs:
        ingest_developer(conn, Developer(dev_id=handle, handle=handle))

    dev_entries = _dev_entry_map(conn)
    adr_entries = _spine_entry_map(conn)
    type_id = conn.ensure_link_type(AUTHORED_TYPE)
    written = 0
    for rec in records:
        dst = adr_entries.get((rec.repo, rec.number))
        if dst is None:  # pragma: no cover - a record is always in the store
            continue
        for handle in rec.authors:
            src = dev_entries.get(handle)
            if src is None:  # pragma: no cover - just inserted above
                raise GrantError(f"unknown developer {handle!r}")
            conn.exec(
                f"LINK {lit_int(type_id)} "
                f"FROM {lit_int(dev_store)}:{lit_int(src)} "
                f"TO {lit_int(spine_store)}:{lit_int(dst)};"
            )
            written += 1
    return written


def ingest_grants(
    conn: Conn,
    records: list[AdrRecord],
    *,
    spine_store: int,
    dev_store: int,
) -> int:
    """Populate developers + ``can_read`` edges from the records' ``## Readers`` (ADR-0027).

    The committed read-grant source: each record's :attr:`AdrRecord.readers` (handles from its
    ``## Readers`` section). Creates a ``developers`` row for each distinct not-yet-present
    reader (``dev_id`` = handle; a reader-only handle is a developer too), then writes one
    ``can_read`` edge per (reader, ADR) -- many-to-many. Call after :func:`ingest_dir` and
    :func:`ensure_dev_schema`. Idempotent developer creation. Access is modeled, not enforced
    (ADR-0022). Returns the number of edges written.
    """
    existing = set(_dev_entry_map(conn))
    new_devs: list[str] = []
    for rec in records:
        for handle in rec.readers:
            if handle not in existing and handle not in new_devs:
                new_devs.append(handle)
    for handle in new_devs:
        ingest_developer(conn, Developer(dev_id=handle, handle=handle))

    dev_entries = _dev_entry_map(conn)
    adr_entries = _spine_entry_map(conn)
    type_id = conn.ensure_link_type(CAN_READ_TYPE)
    written = 0
    for rec in records:
        dst = adr_entries.get((rec.repo, rec.number))
        if dst is None:  # pragma: no cover - a record is always in the store
            continue
        for handle in rec.readers:
            src = dev_entries[handle]
            conn.exec(
                f"LINK {lit_int(type_id)} "
                f"FROM {lit_int(dev_store)}:{lit_int(src)} "
                f"TO {lit_int(spine_store)}:{lit_int(dst)};"
            )
            written += 1
    return written


# ---- Git-derived authorship fallback (ADR-0022 slice 2b / ADR-0025). ----
# Privacy (master §5): a handle is only ever a git login handle, never a person's name or
# email. The one privacy-safe automatic mapping is the GitHub noreply form
# "<id>+<handle>@users.noreply.github.com"; any other identity needs an explicit author_map
# entry, else it is skipped -- a handle is never synthesized from a real name or email.
_NOREPLY_RE = re.compile(
    r"^(?:\d+\+)?(?P<handle>[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)@users\.noreply\.github\.com$"
)
# git log field separator: ASCII unit separator, which cannot occur in a name or email.
_GIT_FIELD_SEP = "\x1f"


def _handle_from_identity(name: str, email: str, author_map: Mapping[str, str]) -> str | None:
    """Resolve a git ``(name, email)`` to a privacy-safe handle, or ``None`` if unmappable.

    Precedence: an explicit ``author_map`` entry (by email, then by name) wins; else a GitHub
    noreply email yields its embedded handle; else ``None`` (skip). Never derives a handle from
    a real name or email (master §5).
    """
    if email in author_map:
        return author_map[email]
    if name in author_map:
        return author_map[name]
    match = _NOREPLY_RE.match(email.strip())
    return match.group("handle") if match else None


def git_log_authors(adr_dir: str | Path, filename: str) -> list[tuple[str, str]]:
    """Return ``(name, email)`` for every commit touching ``filename`` under ``adr_dir``.

    Newest first, as git yields. Non-hermetic (shells to ``git``); injected in tests. Returns
    ``[]`` when git, the repository, or the file is unavailable -- a missing history yields no
    fallback authors, never an error or a fabricated identity (fail-open for availability only).
    """
    if not filename:
        return []
    try:
        result = subprocess.run(  # noqa: S603 - fixed argv, no shell, no user interpolation
            ["git", "-C", str(adr_dir), "log", f"--format=%an{_GIT_FIELD_SEP}%ae", "--", filename],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    authors: list[tuple[str, str]] = []
    for line in result.stdout.splitlines():
        if _GIT_FIELD_SEP in line:
            name, email = line.split(_GIT_FIELD_SEP, 1)
            authors.append((name, email))
    return authors


def ingest_git_authorship(
    conn: Conn,
    records: list[AdrRecord],
    adr_dir: str | Path,
    *,
    spine_store: int,
    dev_store: int,
    author_map: Mapping[str, str] | None = None,
    git_log: Callable[[str | Path, str], list[tuple[str, str]]] = git_log_authors,
) -> int:
    """Fallback authored edges from git history for records with no ``## Authors`` (ADR-0025).

    Only records whose committed :attr:`AdrRecord.authors` tuple is **empty** are considered --
    a present ``## Authors`` section is the curated source of truth and always wins; git is the
    fallback. For each such record, ``git_log(adr_dir, filename)`` yields the file's commit
    identities; each is resolved to a handle via :func:`_handle_from_identity` (noreply or
    ``author_map``; unmappable identities are skipped, master §5). Distinct handles become
    ``developers`` rows (idempotent) and one ``authored`` edge each (many-to-many). Call after
    :func:`ingest_authorship` and :func:`ensure_dev_schema`. Returns the number of edges written.

    ``git_log`` is injectable so tests stay hermetic (no real repository or subprocess).
    """
    amap: Mapping[str, str] = author_map or {}
    # Resolve each fallback record to its distinct, privacy-safe handles (document order).
    resolved: list[tuple[AdrRecord, list[str]]] = []
    wanted: list[str] = []
    for rec in records:
        if rec.authors:  # curated ## Authors wins; no git fallback for this ADR
            continue
        handles: list[str] = []
        for name, email in git_log(adr_dir, rec.slug):
            handle = _handle_from_identity(name, email, amap)
            if handle is not None and handle not in handles:
                handles.append(handle)
        if handles:
            resolved.append((rec, handles))
            for handle in handles:
                if handle not in wanted:
                    wanted.append(handle)

    existing = set(_dev_entry_map(conn))
    for handle in wanted:
        if handle not in existing:
            ingest_developer(conn, Developer(dev_id=handle, handle=handle))

    dev_entries = _dev_entry_map(conn)
    adr_entries = _spine_entry_map(conn)
    type_id = conn.ensure_link_type(AUTHORED_TYPE)
    written = 0
    for rec, handles in resolved:
        dst = adr_entries.get((rec.repo, rec.number))
        if dst is None:  # pragma: no cover - a record is always in the store
            continue
        for handle in handles:
            src = dev_entries[handle]
            conn.exec(
                f"LINK {lit_int(type_id)} "
                f"FROM {lit_int(dev_store)}:{lit_int(src)} "
                f"TO {lit_int(spine_store)}:{lit_int(dst)};"
            )
            written += 1
    return written


# ---- Vector model (ADR-0002 §4 / ADR-0008 S4a): semantic ADR search. ----
VEC_STORE = "adr_vectors"
# vec_insert through the facade cannot carry provenance (the CMBQL grammar takes
# only (store, data); src_store/src_entry need a 4-arg form core does not expose
# yet), so a consumer-side map links each vector entry back to its ADR. This IS
# the provenance, authored right after the insert (the single-writer newest-entry
# pattern). A future core enhancement could fold it into the vector record.
MAP_STORE = "adr_vec_map"

_MAP_COLUMNS = [
    Column("vec_entry", TYPE_INT, not_null=True),
    Column("repo", TYPE_STRING, not_null=True),
    Column("number", TYPE_INT, not_null=True),
]


def ensure_vector_schema(conn: Conn, embedder: Embedder) -> int:
    """Create the vector collection and its entry->ADR map (idempotent per db).

    ``embedder`` fixes the collection's dimension and records its model/version as
    the collection's provenance. Returns the vector store id.
    """
    store = conn.create_vector(
        VEC_STORE,
        embedder.dims,
        model=embedder.model,
        model_version=embedder.model_version,
    )
    conn.create_table(MAP_STORE, _MAP_COLUMNS, primary_key=[0])
    return store


def _newest_vector_entry(conn: Conn) -> int:
    """Return the highest vector entry id (the one just inserted, single-writer)."""
    rows = conn.query_rows(f'SELECT Field("$entry_id") FROM Scan({quote_str(VEC_STORE)})')
    ids = [r[0] for r in rows if isinstance(r[0], int)]
    return max(ids) if ids else 0


def _embed_text(rec: AdrRecord) -> str:
    """The text embedded for an ADR: its title and body (deterministic per record)."""
    return f"{rec.title}\n{rec.markdown}"


def ingest_vectors(conn: Conn, records: list[AdrRecord], embedder: Embedder | None = None) -> int:
    """Embed each ADR and write it to the vector collection, mapping back to the ADR.

    Call after :func:`ensure_vector_schema` (same ``embedder``). For each record:
    embed its title+body, ``vec_insert`` the embedding, then record ``(vec_entry,
    repo, number)`` in the map so a search hit (a vector entry id) resolves to its
    ADR. Returns the number of vectors written. Defaults to a :class:`StubEmbedder`
    (deterministic, offline).
    """
    emb = embedder or StubEmbedder()
    written = 0
    for rec in records:
        vec = emb.embed(_embed_text(rec))
        conn.exec(
            f"vec_insert INTO VECTORS ({quote_str(VEC_STORE)}, $0);",
            params=[Vector(vec)],
        )
        vec_entry = _newest_vector_entry(conn)
        conn.exec(
            f"INSERT INTO TABLE {quote_str(MAP_STORE)} (vec_entry, repo, number) VALUES ("
            f"{lit_int(vec_entry)}, {quote_str(rec.repo)}, {lit_int(rec.number)});"
        )
        written += 1
    return written


# --- S4b time-series (decision cadence) ------------------------------------
# One point per ADR at its date: the series is the project's decision cadence
# over time, read back in-engine by retrieve.cadence_count. A bare APPEND VALUE
# targets field id 1 (core ADR-0047), so the series carries a single F64 field
# with that id.
TS_STORE = "adr_cadence"
TS_SERIES = "decisions"
_TS_FIELD_ID = 1


def _date_to_epoch_s(date: str) -> int | None:
    """Parse an ADR ``YYYY-MM-DD`` date to a UTC epoch-second, or None if unparseable."""
    try:
        dt = datetime.strptime(date.strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except (ValueError, AttributeError):
        return None
    return int(dt.timestamp())


def ensure_cadence_schema(conn: Conn) -> tuple[int, int]:
    """Create the decision-cadence TS store and its one series (ADR-0008 S4b).

    Returns ``(store_id, series_id)``. The store MUST come from the typed TS
    create -- ``CREATE STORE ... MODEL timeseries`` makes an unusable generic
    store (core ADR-0047); the series carries a single F64 field (id 1) so a bare
    ``APPEND ... VALUE 1.0`` lands in it. Precision is seconds (ADR dates are
    day-granular).
    """
    store = conn.create_ts_store(TS_STORE)
    series = conn.create_ts_series(
        TS_STORE, TS_SERIES, [(_TS_FIELD_ID, CDB_TYPE_F64)], precision=CDB_TS_SECONDS
    )
    return store, series


def _cadence_series_id(conn: Conn) -> int:
    """The decision series id (a Scan over a TS store lists its series as rows)."""
    rows = conn.query_rows(f'SELECT Field("$entry_id") FROM Scan({quote_str(TS_STORE)})')
    ids = [r[0] for r in rows if isinstance(r[0], int)]
    if not ids:
        raise RuntimeError("cadence series missing; call ensure_cadence_schema first")
    return min(ids)


def ingest_cadence(conn: Conn, records: list[AdrRecord], series: int | None = None) -> int:
    """Append one cadence point per ADR at its date (ADR-0008 S4b).

    Each ADR becomes one point; the series is the project's decision cadence,
    queried in-engine by :func:`retrieve.cadence_count` / :func:`retrieve.cadence_points`.
    The point timestamp is the date's UTC epoch-second plus the ADR number as a
    sub-day offset, so several ADRs dated the same day stay distinct points
    without leaving their day/month bucket. A record with an unparseable date is
    skipped. The value is a constant ``1.0`` (one decision per point). Returns the
    number of points written.
    """
    sid = series if series is not None else _cadence_series_id(conn)
    written = 0
    for rec in records:
        base = _date_to_epoch_s(rec.date)
        if base is None:
            continue
        ts = base + rec.number  # sub-day offset keeps same-day ADRs distinct
        conn.exec(
            f"APPEND INTO TIMESERIES {quote_str(TS_STORE)} SERIES {lit_int(sid)} "
            f"TIME {lit_int(ts)} VALUE 1.0;"
        )
        written += 1
    return written


# --- S4c enclave (embargoed ADRs) ------------------------------------------
# The sixth model: ADRs held in an encryption-at-rest enclave (core ADR-0049).
# A body authored here is encrypted on disk and readable only while the enclave
# is open; a consumer provisions the master key at connection open and the
# enclave key via an env:// reference.
EMBARGO_KEY_ENV = "CDB_SELFDOC_ENCLAVE_KEY"
EMBARGO_KEY_REF = f"env://{EMBARGO_KEY_ENV}"
EMBARGO_STORE = "embargoed"
# The enclave id is assigned by the engine; persist it in a plaintext meta table
# so a later connection can open the enclave (consumer-side id capture, as the
# vector lane maps entry->ADR). The id is not secret; the bodies are.
EMBARGO_META = "embargo_meta"
_EMBARGO_META_COLUMNS = [Column("enclave_id", TYPE_INT, not_null=True)]


def ensure_embargo_schema(conn: Conn) -> tuple[int, int]:
    """Create + open the embargo enclave and its document store (ADR-0008 S4c).

    Returns ``(enclave_id, store_id)``. The connection MUST have been opened with
    ``master_key_uri`` set, and ``EMBARGO_KEY_ENV`` must hold the enclave key
    (hex), or the engine fails closed (CDB_E_SECURITY). The enclave id is written
    to a plaintext meta table so :func:`retrieve.open_embargo` can reopen it.
    """
    enc = conn.create_enclave(EMBARGO_KEY_REF)
    store = conn.create_enclave_store(EMBARGO_STORE, enc)
    conn.create_table(EMBARGO_META, _EMBARGO_META_COLUMNS, primary_key=[0])
    conn.exec(
        f"INSERT INTO TABLE {quote_str(EMBARGO_META)} (enclave_id) VALUES ({lit_int(enc)});"
    )
    return enc, store


def ingest_embargoed(conn: Conn, records: list[AdrRecord]) -> int:
    """Author each ADR body into the embargo enclave store (ADR-0008 S4c).

    The enclave must be open (``ensure_embargo_schema`` opens it on create). Each
    body is a document ``{ repo, number, markdown }``, encrypted at rest; read it
    back with :func:`retrieve.get_embargoed` once the enclave is open. Returns the
    number of bodies written.
    """
    written = 0
    for rec in records:
        conn.exec(
            f"INSERT INTO POOL {quote_str(EMBARGO_STORE)} "
            "{ repo: $0, number: $1, markdown: $2 };",
            params=[rec.repo, rec.number, rec.markdown],
        )
        written += 1
    return written
