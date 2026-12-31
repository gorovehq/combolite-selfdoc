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

from combolite_selfdoc import cli

_ADR_DIR = Path(__file__).resolve().parent.parent / "docs" / "adr"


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
    assert isinstance(record["supersedes"], list)
    assert isinstance(record["references"], list)
    assert number not in record["supersedes"]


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
