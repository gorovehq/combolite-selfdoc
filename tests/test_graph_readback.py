"""S3c: read the $links cross-reference graph back through the facade.

The engine `Scan("store") | traverse(...)` path now executes through the facade
(combolite-core ADR-0045 / #196), so `retrieve.get_links` recovers an ADR's
neighbours: reached `$entry_id`s mapped back to their spine metadata. Needs the
`.so` built against core >= 7930100. Replaces the earlier strict-xfail tripwire
that encoded this behaviour before the engine fix landed (selfdoc ADR-0007).
"""

from __future__ import annotations

import pytest

from combolite_selfdoc import facade, ingest, retrieve
from combolite_selfdoc.parser import AdrRecord


def _adr(
    number: int, supersedes: tuple[int, ...] = (), references: tuple[int, ...] = ()
) -> AdrRecord:
    return AdrRecord(
        repo="core",
        number=number,
        title=f"ADR {number}",
        status="proposed",
        date="2026-12-30",
        markdown=f"# {number}. ADR {number}\n\nbody\n",
        supersedes=supersedes,
        references=references,
    )


def _graph(conn: facade.Conn) -> None:
    """28 supersedes+references 24; 30 references 24 and 28."""
    store = ingest.ensure_schema(conn)
    records = [
        _adr(24),
        _adr(28, supersedes=(24,), references=(24,)),
        _adr(30, references=(24, 28)),
    ]
    for record in records:
        ingest.ingest_adr(conn, record)
    ingest.ingest_links(conn, records, store)


def _numbers(metas: list[retrieve.AdrMeta]) -> list[int]:
    return [m.number for m in metas]


def test_get_supersedes_outgoing(conn: facade.Conn) -> None:
    """ADR 28 supersedes 24; 24 supersedes nothing."""
    _graph(conn)
    assert _numbers(retrieve.get_supersedes(conn, "core", 28)) == [24]
    assert retrieve.get_supersedes(conn, "core", 24) == []


def test_get_superseded_by_incoming(conn: facade.Conn) -> None:
    """24 is superseded by 28 (reverse edge)."""
    _graph(conn)
    assert _numbers(retrieve.get_superseded_by(conn, "core", 24)) == [28]


def test_get_references_outgoing_multiple(conn: facade.Conn) -> None:
    """30 references both 24 and 28, returned ordered by (repo, number)."""
    _graph(conn)
    assert _numbers(retrieve.get_references(conn, "core", 30)) == [24, 28]


def test_get_links_resolves_reached_metadata(conn: facade.Conn) -> None:
    """A reached node comes back as its full spine metadata, not just a number."""
    _graph(conn)
    reached = retrieve.get_supersedes(conn, "core", 28)
    assert _numbers(reached) == [24]
    assert reached[0].repo == "core"
    assert reached[0].title == "ADR 24"


def test_get_links_absent_adr_is_empty(conn: facade.Conn) -> None:
    """An ADR not in the store has no neighbours (not an error)."""
    _graph(conn)
    assert retrieve.get_links(conn, "core", 999, ingest.SUPERSEDES_TYPE, "fwd") == []


def test_get_links_rejects_bad_direction(conn: facade.Conn) -> None:
    """An unknown direction fails closed."""
    _graph(conn)
    with pytest.raises(ValueError, match="direction"):
        retrieve.get_links(conn, "core", 28, ingest.SUPERSEDES_TYPE, "sideways")
