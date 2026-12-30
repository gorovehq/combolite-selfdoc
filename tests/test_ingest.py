"""S2.2: parse real ADRs and ingest the relational spine + document bodies.

Dogfoods selfdoc's own ``docs/adr/*.md`` as the first ingest corpus, and
adversarially checks that interpolated values are injection-safe.
"""

from __future__ import annotations

from pathlib import Path

from combolite_selfdoc import facade, ingest, retrieve
from combolite_selfdoc.parser import AdrRecord, parse_adr_dir, parse_adr_text

_ADR_DIR = Path(__file__).resolve().parents[1] / "docs" / "adr"
# Derived from the committed files, not hardcoded: selfdoc documents itself, so the
# ADR set grows. The parser must cover exactly the committed NNNN-*.md corpus.
_ADR_FILES = sorted(_ADR_DIR.glob("[0-9][0-9][0-9][0-9]-*.md"))
_ADR_NUMBERS = [int(p.name[:4]) for p in _ADR_FILES]
_ADR_COUNT = len(_ADR_NUMBERS)


def test_parse_own_adrs() -> None:
    """The committed selfdoc ADRs parse into well-formed records."""
    records = parse_adr_dir(_ADR_DIR, "selfdoc")
    assert [r.number for r in records] == _ADR_NUMBERS
    by_num = {r.number: r for r in records}
    assert by_num[2].title.lower().startswith("adr-storage schema")
    assert all(r.title for r in records)
    assert all(r.status for r in records)
    assert by_num[1].status == "proposed"


def test_parse_status_section_form() -> None:
    """A ``## Status`` section is parsed as well as a ``- Status:`` bullet."""
    decision_number = 7
    text = "# 7. A decision\n\n## Status\n\nAccepted\n\n## Context\n\nx\n"
    rec = parse_adr_text(text, "core")
    assert rec.number == decision_number
    assert rec.status == "accepted"


def test_ingest_spine_and_bodies(conn: facade.Conn) -> None:
    """Ingest the real ADRs; the spine is queryable and resolves to bodies."""
    ingest.ensure_schema(conn)
    records = ingest.ingest_dir(conn, _ADR_DIR, "selfdoc")
    assert len(records) == _ADR_COUNT

    # The spine holds one row per ADR.
    numbers = sorted(
        int(r[0])  # type: ignore[call-overload]
        for r in conn.query_rows('SELECT number FROM Scan("adr")')
    )
    assert numbers == _ADR_NUMBERS

    # By-number lookup returns the title and a real body entry pointer.
    rows = conn.query_rows('SELECT title, doc_entry FROM Scan("adr") WHERE number == 2')
    assert len(rows) == 1
    assert "schema" in str(rows[0][0]).lower()
    doc_entry = int(rows[0][1])  # type: ignore[call-overload]
    assert doc_entry > 0

    # The document store holds one body per ADR, each readable back verbatim
    # through the facade body lane (ADR-0042 named document fields).
    bodies = conn.query_rows('SELECT Field("markdown") FROM Scan("adr_bodies")')
    assert len(bodies) == _ADR_COUNT
    by_num = {r.number: r for r in records}
    for number in _ADR_NUMBERS:
        assert retrieve.get_body(conn, "selfdoc", number) == by_num[number].markdown


def test_ingest_is_injection_safe(conn: facade.Conn) -> None:
    """A hostile title with quotes/escapes/CMBQL is stored verbatim, not executed."""
    ingest.ensure_schema(conn)
    nasty = 'He said "DROP STORE \\"adr\\""; -- \n\t end'
    rec = AdrRecord(
        repo="selfdoc",
        number=999,
        title=nasty,
        status="proposed",
        date="2026-12-27",
        markdown="# 999. " + nasty + "\n\nbody\n",
    )
    ingest.ingest_adr(conn, rec)

    # The injection did not drop/alter the store and the title round-trips exactly.
    rows = conn.query_rows('SELECT title FROM Scan("adr") WHERE number == 999')
    assert len(rows) == 1
    assert rows[0][0] == nasty
    # The store still exists and holds exactly the one row.
    assert len(conn.query_rows('SELECT number FROM Scan("adr")')) == 1


def _scan_links(conn: facade.Conn) -> int:
    """Count edges in the global $links store."""
    return len(conn.query_rows('SELECT Field("$id") FROM Scan("$links")'))


def _rec(
    number: int, supersedes: tuple[int, ...] = (), references: tuple[int, ...] = ()
) -> AdrRecord:
    return AdrRecord(
        repo="core",
        number=number,
        title=f"ADR {number}",
        status="proposed",
        date="2026-12-30",
        markdown=f"# {number}. ADR {number}\n\nbody\n",
        supersedes=tuple(supersedes),
        references=tuple(references),
    )


def test_ingest_links_writes_cross_reference_edges(conn: facade.Conn) -> None:
    """S2.2b: supersedes/references edges are authored into $links, dangling skipped."""
    store = ingest.ensure_schema(conn)
    records = [
        _rec(24),
        _rec(28, supersedes=(24,), references=(99,)),  # 99 is dangling (not stored)
        _rec(30, references=(24, 28)),
    ]
    for rec in records:
        ingest.ingest_adr(conn, rec)

    # 28->24 (supersedes), 30->24, 30->28 (references); the 28->99 ref is skipped.
    expected_edges = 3
    written = ingest.ingest_links(conn, records, store)
    assert written == expected_edges
    assert _scan_links(conn) == expected_edges


def test_ingest_links_empty_when_no_cross_refs(conn: facade.Conn) -> None:
    """No cross-references -> no edges (and the link types still ensure cleanly)."""
    store = ingest.ensure_schema(conn)
    records = [_rec(1), _rec(2)]
    for rec in records:
        ingest.ingest_adr(conn, rec)
    assert ingest.ingest_links(conn, records, store) == 0
    assert _scan_links(conn) == 0


def test_ensure_link_type_is_idempotent(conn: facade.Conn) -> None:
    """Creating a link type twice recovers the same id (create; on EXISTS, look up)."""
    ingest.ensure_schema(conn)
    first = conn.ensure_link_type(ingest.SUPERSEDES_TYPE)
    second = conn.ensure_link_type(ingest.SUPERSEDES_TYPE)
    assert first != 0
    assert first == second
    # A never-defined type looks up as absent.
    assert conn.link_type_id("never-defined") is None


def test_ingest_links_corpus_smoke(conn: facade.Conn) -> None:
    """The real selfdoc ADRs ingest and their cross-references land in $links."""
    store = ingest.ensure_schema(conn)
    records = ingest.ingest_dir(conn, _ADR_DIR, "selfdoc")
    written = ingest.ingest_links(conn, records, store)
    # The committed corpus has at least one cross-reference (ADR-0003/0005 cite others).
    assert written >= 1
    assert _scan_links(conn) == written
