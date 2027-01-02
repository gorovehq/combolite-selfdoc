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


def test_graph_returns_directed_neighborhood(capsys: pytest.CaptureFixture[str]) -> None:
    """``graph`` returns the ADR's neighbors and directed edges (both directions)."""
    number = 13
    assert cli.main(["graph", "--number", str(number), "--depth", "1"]) == 0
    graph = json.loads(capsys.readouterr().out)
    nodes = {n["number"] for n in graph["nodes"]}
    assert number in nodes
    assert {1, 10, 11, 12} <= nodes  # outgoing references
    edges = {(e["from"], e["to"], e["type"]) for e in graph["edges"]}
    assert (number, 1, "references") in edges  # outgoing
    assert any(e["to"] == number for e in graph["edges"])  # incoming too


def test_graph_depth_expands(capsys: pytest.CaptureFixture[str]) -> None:
    """A deeper traversal reaches at least as many nodes."""
    assert cli.main(["graph", "--number", "13", "--depth", "1"]) == 0
    d1 = len(json.loads(capsys.readouterr().out)["nodes"])
    assert cli.main(["graph", "--number", "13", "--depth", "2"]) == 0
    d2 = len(json.loads(capsys.readouterr().out)["nodes"])
    assert d2 >= d1


def test_graph_missing_fails_closed(capsys: pytest.CaptureFixture[str]) -> None:
    """A missing ADR graph exits non-zero with empty stdout."""
    assert cli.main(["graph", "--number", "99999"]) == 1
    assert capsys.readouterr().out == ""


def test_graph_bad_depth_fails_closed(capsys: pytest.CaptureFixture[str]) -> None:
    """A non-positive ``--depth`` exits non-zero with empty stdout."""
    assert cli.main(["graph", "--number", "13", "--depth", "0"]) == 1
    assert capsys.readouterr().out == ""


def _authors_corpus(tmp_path: Path, authors: list[str]) -> Path:
    """A temp ADR dir with one ADR carrying a ``## Authors`` section (slice 4)."""
    d = tmp_path / "adr"
    d.mkdir()
    body = (
        "# 1. One\n\n## Status\nProposed — 2027-01-01\n\n"
        "## Context\nBody.\n\n## Authors\n" + ", ".join(authors) + "\n"
    )
    (d / "0001-one.md").write_text(body, encoding="utf-8")
    return d


def test_authored_by_and_authors_verbs(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """``authored-by`` / ``authors`` read authorship from the ## Authors section (ADR-0022)."""
    d = _authors_corpus(tmp_path, ["alice", "bob"])
    absent = str(tmp_path / "absent.ndjson")  # force the adr-dir path, not the committed export
    base = ["--adr-dir", str(d)]
    tail = ["--from-export", absent]
    assert cli.main([*base, "authored-by", "--dev", "alice", *tail]) == 0
    assert [r["number"] for r in json.loads(capsys.readouterr().out)] == [1]
    assert cli.main([*base, "authors", "--number", "1", *tail]) == 0
    assert [x["dev_id"] for x in json.loads(capsys.readouterr().out)] == ["alice", "bob"]


def test_authors_missing_adr_exits_1(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """``authors`` on an absent ADR fails closed (exit 1)."""
    d = _authors_corpus(tmp_path, ["alice"])
    absent = str(tmp_path / "absent.ndjson")
    argv = ["--adr-dir", str(d), "authors", "--number", "9999", "--from-export", absent]
    assert cli.main(argv) == 1


def test_can_read_empty_without_grant_source(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """``can-read`` returns [] (no grant source in the markdown yet), exit 0."""
    d = _authors_corpus(tmp_path, ["alice"])
    absent = str(tmp_path / "absent.ndjson")
    argv = ["--adr-dir", str(d), "can-read", "--dev", "alice", "--from-export", absent]
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_readable_targets_empty_without_grant_source(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """``readable-targets`` returns [] with no grant source, exit 0 (ADR-0024).

    Proves the rights-targets schema is wired into the read store (the scan would error if
    the registry/edge type were missing) and the verb runs end-to-end against the engine.
    """
    d = _authors_corpus(tmp_path, ["alice"])
    absent = str(tmp_path / "absent.ndjson")
    argv = ["--adr-dir", str(d), "readable-targets", "--dev", "alice", "--from-export", absent]
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_target_readers_empty_without_grant_source(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """``target-readers`` returns [] with no grant source, exit 0 (ADR-0024)."""
    d = _authors_corpus(tmp_path, ["alice"])
    absent = str(tmp_path / "absent.ndjson")
    argv = [
        "--adr-dir", str(d), "target-readers", "--kind", "repo", "--name", "larder",
        "--from-export", absent,
    ]
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_target_readers_unknown_kind_reads_empty_not_error(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """An unknown target kind reads back [] (exit 0) -- kind validation is an ingest concern,
    not a read concern (ADR-0024); the read path is fail-safe, never raising on a bad lookup."""
    d = _authors_corpus(tmp_path, ["alice"])
    absent = str(tmp_path / "absent.ndjson")
    argv = [
        "--adr-dir", str(d), "target-readers", "--kind", "bogus", "--name", "x",
        "--from-export", absent,
    ]
    assert cli.main(argv) == 0
    assert json.loads(capsys.readouterr().out) == []
