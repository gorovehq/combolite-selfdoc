"""Ingest ADR markdown into the combolite store through the facade (S2.2).

Writes two of the ADR-0002 models: the relational ``adr`` spine (the
addressable metadata, by ``(repo, number)``) and the ``adr_bodies`` document
store (the full markdown, so the store round-trips back to the committed
``.md``). The spine's ``doc_entry`` column points at the body's engine-assigned
entry id, recovered via the ``$entry_id`` pseudo-field after the insert.

The ``$links`` cross-reference graph and the vector / time-series / enclave
models are later slices (S2.2b / S4); see ``docs/dev/plan.md``.
"""

from __future__ import annotations

from pathlib import Path

from .cmbql import lit_int, quote_str
from .facade import TYPE_INT, TYPE_STRING, Column, Conn
from .parser import AdrRecord, parse_adr_dir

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
        f"INSERT INTO POOL {quote_str(BODY_STORE)} "
        "{ markdown: $0, title: $1 };",
        params=[rec.markdown, rec.title],
    )
    doc_entry = _newest_body_entry(conn)
    conn.exec(
        f"INSERT INTO TABLE {quote_str(SPINE_STORE)} "
        f"(repo, number, title, status, date, doc_entry) VALUES ("
        f"{_spine_literal(rec.repo)}, {lit_int(rec.number)}, {_spine_literal(rec.title)}, "
        f"{_spine_literal(rec.status)}, {_spine_literal(rec.date)}, {lit_int(doc_entry)});"
    )
    return doc_entry


def ingest_dir(conn: Conn, directory: str | Path, repo: str) -> list[AdrRecord]:
    """Parse and ingest every ADR in ``directory`` for ``repo`` (ascending number)."""
    records = parse_adr_dir(directory, repo)
    for rec in records:
        ingest_adr(conn, rec)
    return records
