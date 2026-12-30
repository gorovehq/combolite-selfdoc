"""Spine-metadata retrieval round-trip (#6).

Exercises the read side of the facade lane: ingest ADRs, then recover their
metadata (and the body pointer) by ``(repo, number)`` and as an ordered list,
and read the full markdown **body** back through the document lane
(``get_body``), including a body larger than one page (ADR-0042 /
combolite-core#188).
"""

from __future__ import annotations

from combolite_selfdoc import ingest, retrieve
from combolite_selfdoc.facade import Conn
from combolite_selfdoc.parser import AdrRecord

# The facade's default body cap is one page (4 KiB); the large-body test proves
# a markdown past it round-trips, which needs the raised max_record_bytes.
_ONE_PAGE_BYTES = 4096


def _rec(
    number: int,
    title: str = "t",
    status: str = "proposed",
    date: str = "2026-12-29",
) -> AdrRecord:
    """Build a synthetic ADR record (hermetic; not tied to the repo's files)."""
    return AdrRecord(
        repo="selfdoc",
        number=number,
        title=title,
        status=status,
        date=date,
        markdown=f"# {number}. {title}\n\nbody\n",
    )


def test_get_meta_roundtrips_spine(conn: Conn) -> None:
    """``get_meta`` recovers a spine row with a real body pointer."""
    ingest.ensure_schema(conn)
    for rec in (_rec(1, "first"), _rec(2, "second"), _rec(3, "third")):
        ingest.ingest_adr(conn, rec)

    got = retrieve.get_meta(conn, "selfdoc", 2)
    assert got is not None
    assert (got.repo, got.number, got.title, got.status, got.date) == (
        "selfdoc",
        2,
        "second",
        "proposed",
        "2026-12-29",
    )
    assert got.doc_entry > 0  # points at the ingested body


def test_list_adrs_orders_and_filters(conn: Conn) -> None:
    """``list_adrs`` returns spine metadata ordered by ``(repo, number)``."""
    ingest.ensure_schema(conn)
    for rec in (_rec(3), _rec(1), _rec(2)):
        ingest.ingest_adr(conn, rec)

    metas = retrieve.list_adrs(conn, repo="selfdoc")
    assert [m.number for m in metas] == [1, 2, 3]
    assert retrieve.list_adrs(conn, repo="other") == []


def test_get_meta_absent_returns_none(conn: Conn) -> None:
    """An unknown number or repo yields ``None`` (fail-closed)."""
    ingest.ensure_schema(conn)
    ingest.ingest_adr(conn, _rec(1))
    assert retrieve.get_meta(conn, "selfdoc", 999) is None
    assert retrieve.get_meta(conn, "other", 1) is None


def test_get_body_roundtrips(conn: Conn) -> None:
    """``get_body`` recovers each ADR's exact markdown through the document lane."""
    ingest.ensure_schema(conn)
    recs = [_rec(1, "first"), _rec(2, "second"), _rec(3, "third")]
    for rec in recs:
        ingest.ingest_adr(conn, rec)

    for rec in recs:
        assert retrieve.get_body(conn, "selfdoc", rec.number) == rec.markdown


def test_get_body_large_body(conn: Conn) -> None:
    """A body larger than one page round-trips byte-exact (growable buffer)."""
    ingest.ensure_schema(conn)
    big = _rec(1, "big")
    big = AdrRecord(
        repo=big.repo,
        number=big.number,
        title=big.title,
        status=big.status,
        date=big.date,
        markdown="# 1. big\n\n" + ("the quick brown fox. " * 4000),  # ~84 KiB
    )
    ingest.ingest_adr(conn, big)

    got = retrieve.get_body(conn, "selfdoc", 1)
    assert got == big.markdown
    assert got is not None
    assert len(got.encode("utf-8")) > _ONE_PAGE_BYTES


def test_get_body_absent_returns_none(conn: Conn) -> None:
    """An unknown ADR yields ``None`` (fail-closed)."""
    ingest.ensure_schema(conn)
    ingest.ingest_adr(conn, _rec(1))
    assert retrieve.get_body(conn, "selfdoc", 999) is None
    assert retrieve.get_body(conn, "other", 1) is None
