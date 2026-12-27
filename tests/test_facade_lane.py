"""S2.1 smoke tests: the Python -> facade -> engine lane works end to end.

Proves the foundational access lane for the ingest pipeline (ADR-0001 lane #2,
core facade + CMBQL): create the relational ``adr`` spine (ADR-0002) through the
typed-create facade call, write a typed row with the col-list / VALUES INSERT
(combolite-core#166 / ADR-0040), read a typed column back, and exercise the
document lane plus fail-closed behaviour. These are also the first functional
tests of the self-documenting store over real engine code.
"""

from __future__ import annotations

import pytest

from combolite_selfdoc import facade
from combolite_selfdoc.facade import Column


def _make_adr_spine(conn: facade.Conn) -> int:
    """Create the ADR-0002 relational spine (subset: repo, number, title)."""
    return conn.create_table(
        "adr",
        [
            Column("repo", facade.TYPE_STRING, not_null=True),
            Column("number", facade.TYPE_INT, not_null=True),
            Column("title", facade.TYPE_STRING),
        ],
        primary_key=[0, 1],  # composite (repo, number), spec 9.3 active key
    )


def test_relational_spine_roundtrip(conn: facade.Conn) -> None:
    """create_table + typed col-list INSERT + typed column read-back."""
    store = _make_adr_spine(conn)
    assert store != 0

    conn.exec(
        'INSERT INTO TABLE "adr" (repo, number, title) '
        'VALUES ("core", 40, "Typed INSERT via facade");'
    )

    rows = conn.query_rows('SELECT title FROM Scan("adr") WHERE number == 40')
    assert len(rows) == 1
    assert rows[0][0] == "Typed INSERT via facade"


def test_relational_insert_unknown_column_fails_closed(conn: facade.Conn) -> None:
    """An INSERT naming a column the table lacks is rejected, not silently OK."""
    _make_adr_spine(conn)
    with pytest.raises(facade.CdbStatusError) as ei:
        conn.exec('INSERT INTO TABLE "adr" (nope) VALUES (1);')
    assert ei.value.status == facade.CDB_E_NOT_FOUND
    # Nothing was written.
    assert conn.query_rows('SELECT title FROM Scan("adr")') == []


def test_document_lane(conn: facade.Conn) -> None:
    """The document model: CREATE STORE + INSERT + read back one row."""
    conn.exec('CREATE STORE "adr_bodies" MODEL document;')
    assert conn.query_rows('SELECT summary FROM Scan("adr_bodies")') == []
    conn.exec('INSERT INTO "adr_bodies" ("{\\"k\\":1}", "a summary");')
    rows = conn.query_rows('SELECT summary FROM Scan("adr_bodies")')
    assert len(rows) == 1


def test_malformed_statement_fails_closed(conn: facade.Conn) -> None:
    """A malformed statement raises with a positional diagnostic, never runs."""
    with pytest.raises(facade.CdbStatusError) as ei:
        conn.exec("NOT CMBQL ;;")
    assert ei.value.status != facade.CDB_OK
