"""ADR-0022 slice 2: authored provenance population from the ``## Authors`` section.

The authored source of truth for authorship is a committed ``## Authors`` section in
the ADR markdown (so it round-trips through the export, parity-gated, with no new
field). These tests prove the parser extracts the handles and that
:func:`ingest.ingest_authorship` rebuilds the ``developers`` rows + ``authored``
edges from them (many-to-many, idempotent developer creation). Git-derived fallback
is a later slice.
"""

from __future__ import annotations

from combolite_selfdoc import facade, ingest
from combolite_selfdoc.cmbql import lit_int, quote_str
from combolite_selfdoc.parser import parse_adr_text

_REPO = "selfdoc"


def _adr(number: int, title: str, authors: list[str] | None = None) -> str:
    """Synthetic ADR markdown with an optional ``## Authors`` section."""
    block = f"\n\n## Authors\n{', '.join(authors)}" if authors else ""
    return f"# {number}. {title}\n\n## Status\nProposed — 2027-01-01\n\n## Context\nBody.{block}\n"


def _authored(conn: facade.Conn, dev_id: str) -> list[int]:
    """ADR numbers the developer ``dev_id`` authored (traverse the developer node fwd)."""
    dev_entry = ingest._dev_entry_map(conn)[dev_id]
    entry_to_key = {e: k for k, e in ingest._spine_entry_map(conn).items()}
    rows = conn.query_rows(
        'SELECT Field("$entry_id") '
        f"FROM Scan({quote_str(ingest.DEV_STORE)}) "
        f'WHERE Field("$entry_id") == {lit_int(dev_entry)} '
        f'| traverse(link: {quote_str(ingest.AUTHORED_TYPE)}, dir: "fwd", min: 1, max: 1)'
    )
    nums = [entry_to_key[r[0]][1] for r in rows if isinstance(r[0], int) and r[0] in entry_to_key]
    return sorted(nums)


def test_parser_reads_authors_in_order_deduped() -> None:
    """The ``## Authors`` section yields handles in document order, de-duplicated."""
    rec = parse_adr_text(_adr(1, "T", ["alice", "bob", "alice"]), _REPO)
    assert rec.authors == ("alice", "bob")


def test_parser_no_authors_section_is_empty() -> None:
    """An ADR with no ``## Authors`` section has no authors (git fallback is later)."""
    assert parse_adr_text(_adr(1, "T"), _REPO).authors == ()


def test_parser_strips_list_and_bold_markers() -> None:
    """Bullet / bold markers around a handle are stripped."""
    text = "# 1. T\n\n## Status\nProposed\n\n## Authors\n- **alice**\n- bob\n"
    assert parse_adr_text(text, _REPO).authors == ("alice", "bob")


def test_ingest_authorship_populates_developers_and_edges(conn: facade.Conn) -> None:
    """Authors sections drive developer rows + many-to-many authored edges."""
    first, second, edges = 1, 2, 3
    records = [
        parse_adr_text(_adr(first, "One", ["alice", "bob"]), _REPO),
        parse_adr_text(_adr(second, "Two", ["alice"]), _REPO),
    ]
    spine_store = ingest.ensure_schema(conn)
    for rec in records:
        ingest.ingest_adr(conn, rec)
    dev_store = ingest.ensure_dev_schema(conn)
    written = ingest.ingest_authorship(conn, records, spine_store=spine_store, dev_store=dev_store)
    assert written == edges
    rows = conn.query_rows(f"SELECT dev_id FROM Scan({quote_str(ingest.DEV_STORE)})")
    assert sorted(str(r[0]) for r in rows) == ["alice", "bob"]
    assert _authored(conn, "alice") == [first, second]
    assert _authored(conn, "bob") == [first]


def test_ingest_authorship_skips_existing_developer(conn: facade.Conn) -> None:
    """A handle already in the developers table is not inserted twice."""
    first = 1
    records = [parse_adr_text(_adr(first, "One", ["alice", "bob"]), _REPO)]
    spine_store = ingest.ensure_schema(conn)
    ingest.ingest_adr(conn, records[0])
    dev_store = ingest.ensure_dev_schema(conn)
    ingest.ingest_developer(conn, ingest.Developer(dev_id="alice", name="Alice A", handle="alice"))
    ingest.ingest_authorship(conn, records, spine_store=spine_store, dev_store=dev_store)
    rows = conn.query_rows(f"SELECT dev_id, name FROM Scan({quote_str(ingest.DEV_STORE)})")
    # alice kept her pre-existing row (name preserved, not re-inserted); bob added with
    # no name (an empty string stores as NULL, read back as None).
    got = sorted((r[0], r[1]) for r in rows)
    assert got == [("alice", "Alice A"), ("bob", None)]
