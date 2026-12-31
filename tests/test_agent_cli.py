"""Agent-facing read surface (#7): JSON get / list / outline over the authored store.

These verbs are the ``manage_adr`` replacement an agent shells to (ADR-0013 made the
in-repo authored store authoritative). The tests prove they emit well-formed JSON over the
committed corpus, read the full body with no char cap, and fail closed (exit 1) on a
missing ADR.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from combolite_selfdoc import cli, ingest, parser

_ADR_DIR = Path(__file__).resolve().parent.parent / "docs" / "adr"


def _embed_query(number: int, filename: str) -> str:
    """The exact text ADR ``number`` was embedded with (matches ingest._embed_text)."""
    md = (_ADR_DIR / filename).read_text(encoding="utf-8")
    rec = parser.parse_adr_text(md, "selfdoc", source_path=filename)
    return ingest._embed_text(rec)


def _committed_numbers() -> list[int]:
    """The numbers of the committed ADR files (the parity-globbed set)."""
    return sorted(int(p.name[:4]) for p in _ADR_DIR.glob("[0-9][0-9][0-9][0-9]-*.md"))


def test_list_covers_every_committed_adr(capsys: pytest.CaptureFixture[str]) -> None:
    """``list`` emits one metadata record per committed ADR, ordered by number."""
    assert cli.main(["list"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["number"] for r in rows] == _committed_numbers()
    for row in rows:
        assert row["slug"].endswith(".md")
        assert row["title"] and row["status"]


def test_get_returns_full_body_and_edges(capsys: pytest.CaptureFixture[str]) -> None:
    """``get`` returns the full body (no cap) and the supersedes/references edges."""
    # ADR-0013 (retire the external mirrors) is a known content anchor.
    number = 13
    assert cli.main(["get", "--number", str(number)]) == 0
    record = json.loads(capsys.readouterr().out)
    committed = (_ADR_DIR / f"{number:04d}-retire-external-mirrors.md").read_text(encoding="utf-8")
    assert record["number"] == number
    assert record["body"] == committed  # full body, round-tripped through the store
    # ADR-0013 cites ADR-0001/0010/0011/0012 — the cross-reference edges are built.
    assert {1, 10, 11, 12} <= set(record["references"])
    assert number not in record["references"]
    assert isinstance(record["supersedes"], list)
    assert isinstance(record["superseded_by"], list)


def test_get_missing_fails_closed(capsys: pytest.CaptureFixture[str]) -> None:
    """A missing ADR exits non-zero and prints nothing to stdout (fail-closed)."""
    assert cli.main(["get", "--number", "99999"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "not found" in captured.err


def test_outline_lists_headings_h1_first(capsys: pytest.CaptureFixture[str]) -> None:
    """``outline`` returns the heading tree, the H1 title first."""
    assert cli.main(["outline", "--number", "13"]) == 0
    outline = json.loads(capsys.readouterr().out)
    assert outline[0]["level"] == 1
    assert {"level", "text", "line"} <= outline[0].keys()
    assert any(h["text"] == "Decision" for h in outline)


def test_outline_missing_fails_closed(capsys: pytest.CaptureFixture[str]) -> None:
    """A missing ADR outline exits non-zero (fail-closed)."""
    assert cli.main(["outline", "--number", "99999"]) == 1
    assert capsys.readouterr().out == ""


def test_search_returns_its_own_adr_first(capsys: pytest.CaptureFixture[str]) -> None:
    """Searching an ADR's own embed-text returns that ADR as the nearest hit."""
    number = 13
    query = _embed_query(number, "0013-retire-external-mirrors.md")
    assert cli.main(["search", "--query", query, "--k", "3"]) == 0
    hits = json.loads(capsys.readouterr().out)
    assert hits[0]["number"] == number
    assert {"number", "title", "slug", "score"} <= hits[0].keys()


def test_search_respects_k(capsys: pytest.CaptureFixture[str]) -> None:
    """``--k`` bounds the number of hits returned."""
    k = 2
    assert cli.main(["search", "--query", "mirrors", "--k", str(k)]) == 0
    assert len(json.loads(capsys.readouterr().out)) == k


def test_search_bad_k_fails_closed(capsys: pytest.CaptureFixture[str]) -> None:
    """A non-positive ``--k`` exits non-zero and writes nothing to stdout."""
    assert cli.main(["search", "--query", "x", "--k", "0"]) == 1
    assert capsys.readouterr().out == ""
