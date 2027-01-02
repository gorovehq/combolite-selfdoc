"""The MCP server read tools (#7 capstone): combolite as the agent ADR store.

The tool data functions are pure, so they test without a live transport. A live stdio
server is out of scope here (the functions are the logic; the transport is SDK glue). The
``mcp`` extra gates these tests — skipped if it is not installed.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from combolite_selfdoc import ingest, mcp_server, parser  # noqa: E402

_ADR_DIR = Path(__file__).resolve().parent.parent / "docs" / "adr"
_EXPECTED_TOOLS = {
    "adr_get",
    "adr_list",
    "adr_outline",
    "adr_search",
    "adr_graph",
    "adr_authored_by",
    "adr_can_read",
    "adr_authors",
    "adr_readers",
    "adr_readable_targets",
    "adr_target_readers",
}


def _committed_count() -> int:
    """The number of committed ADR files."""
    return len(list(_ADR_DIR.glob("[0-9][0-9][0-9][0-9]-*.md")))


def _embed_query(filename: str) -> str:
    """The exact text an ADR was embedded with (matches ingest._embed_text)."""
    md = (_ADR_DIR / filename).read_text(encoding="utf-8")
    return ingest._embed_text(parser.parse_adr_text(md, "selfdoc", source_path=filename))


def test_list_covers_every_committed_adr() -> None:
    """``list_adrs`` returns one record per committed ADR."""
    assert len(mcp_server.list_adrs()) == _committed_count()


def test_get_returns_body_and_edges() -> None:
    """``get_adr`` returns the full body and the cross-reference edges."""
    number = 13
    record = mcp_server.get_adr(number)
    assert record["number"] == number
    refs = record["references"]
    assert isinstance(refs, list)
    assert {1, 10, 11, 12} <= set(refs)
    assert isinstance(record["body"], str) and record["body"]


def test_get_missing_raises() -> None:
    """A missing ADR raises ValueError (fail-closed → an MCP tool error)."""
    with pytest.raises(ValueError, match="not found"):
        mcp_server.get_adr(99999)


def test_outline_h1_first() -> None:
    """``outline_adr`` returns the heading tree with the H1 first."""
    outline = mcp_server.outline_adr(13)
    assert outline[0]["level"] == 1
    assert any(h["text"] == "Decision" for h in outline)


def test_search_returns_own_adr_first() -> None:
    """Searching an ADR's own embed-text returns that ADR first."""
    number = 13
    hits = mcp_server.search_adrs(_embed_query("0013-retire-external-mirrors.md"), k=3)
    assert hits[0]["number"] == number


def test_graph_adr_returns_neighborhood() -> None:
    """``graph_adr`` returns nodes + directed edges for an ADR."""
    number = 13
    graph = mcp_server.graph_adr(number, 1)
    nodes = graph["nodes"]
    edges = graph["edges"]
    assert isinstance(nodes, list) and isinstance(edges, list)
    assert number in {n["number"] for n in nodes}
    assert any(e["from"] == number for e in edges)


def test_graph_adr_missing_raises() -> None:
    """A missing ADR graph raises ValueError (fail-closed)."""
    with pytest.raises(ValueError, match="not found"):
        mcp_server.graph_adr(99999, 1)


def test_authors_empty_for_adr_without_authors() -> None:
    """A committed ADR carries no ## Authors section yet → authors/readers are empty, not errors."""
    assert mcp_server.get_authors(13) == []
    assert mcp_server.get_readers(13) == []


def test_authors_missing_adr_raises() -> None:
    """``get_authors`` on a missing ADR raises ValueError (fail-closed)."""
    with pytest.raises(ValueError, match="not found"):
        mcp_server.get_authors(99999)


def test_authored_by_empty_for_unknown_developer() -> None:
    """``get_authored_by`` / ``get_can_read`` return [] for a developer not in the store."""
    assert mcp_server.get_authored_by("nobody") == []
    assert mcp_server.get_can_read("nobody") == []


def test_readable_targets_empty_for_unknown_developer() -> None:
    """``get_readable_targets`` returns [] for a developer not in the store (ADR-0024)."""
    assert mcp_server.get_readable_targets("nobody") == []


def test_target_readers_empty_for_unknown_target() -> None:
    """``get_target_readers`` returns [] for an ungranted target, and is fail-safe on a bad
    kind (kind validation is an ingest concern, not a read concern) (ADR-0024)."""
    assert mcp_server.get_target_readers("repo", "larder") == []
    assert mcp_server.get_target_readers("bogus", "x") == []


def test_build_server_registers_the_read_tools() -> None:
    """``build_server`` registers exactly the expected read tools."""
    server = mcp_server.build_server()
    tools = asyncio.run(server.list_tools())
    assert {t.name for t in tools} == _EXPECTED_TOOLS
