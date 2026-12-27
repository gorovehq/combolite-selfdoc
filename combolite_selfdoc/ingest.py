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

    The large markdown *body* goes in as a bound parameter (``$0``) via the
    document insert, which handles positional parameters and so is not subject
    to the 512-byte CMBQL string-literal cap. The *spine* values are all short
    and go in as escaped literals (the typed col-list / VALUES compiler path does
    not yet bind positional ``$N`` parameters -- a tracked engine gap).
    """
    conn.exec(
        f"INSERT INTO {quote_str(BODY_STORE)} ($0, $1);",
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
