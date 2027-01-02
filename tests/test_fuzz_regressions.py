"""Deterministic replay of saved fuzz findings (selfdoc#33, master regression mandate).

The coverage-guided atheris harnesses (``fuzz/fuzz_parser.py``, ``fuzz/fuzz_rights_source.py``)
are non-deterministic and billed, so they run on demand — not per commit. But **every finding
becomes a committed deterministic regression test** so a fixed gap can never silently reopen.

This test is that mechanism: it replays each saved input under ``tests/fuzz_corpus/<target>/``
through the matching parser and asserts the **fail-closed contract** — a well-formed result or
the parser's *typed* error, never an untyped exception or crash. Drop a crashing input from a
fuzz run into the target's directory and it is covered here automatically (hermetic, no atheris).
Each directory ships a seed fixture so the harness is exercised even before any finding lands.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from combolite_selfdoc.parser import AdrParseError, parse_adr_text
from combolite_selfdoc.rights_source import RightsSourceError, parse_target_grants

_CORPUS = Path(__file__).resolve().parent / "fuzz_corpus"


def _cases(target: str) -> list[Path]:
    """Every saved fixture for ``target`` (sorted for a reproducible test id order)."""
    return sorted((_CORPUS / target).glob("*"))


@pytest.mark.parametrize("fixture", _cases("parser"), ids=lambda p: p.name)
def test_parser_fixture_is_fail_closed(fixture: Path) -> None:
    """A saved parse_adr_text input replays to a record or the typed AdrParseError."""
    text = fixture.read_bytes().decode("utf-8", "replace")
    try:
        parse_adr_text(text, "fuzz")
    except AdrParseError:
        pass  # the one allowed failure mode


@pytest.mark.parametrize("fixture", _cases("rights_source"), ids=lambda p: p.name)
def test_rights_source_fixture_is_fail_closed(fixture: Path) -> None:
    """A saved parse_target_grants input replays to a list or the typed RightsSourceError."""
    text = fixture.read_bytes().decode("utf-8", "replace")
    try:
        parse_target_grants(text)
    except RightsSourceError:
        pass  # the one allowed failure mode


def test_each_target_has_at_least_its_seed() -> None:
    """Both corpus directories exist and carry their seed fixture (the harness is live)."""
    assert _cases("parser"), "tests/fuzz_corpus/parser is empty (missing seed fixture)"
    assert _cases("rights_source"), "tests/fuzz_corpus/rights_source is empty (missing seed)"
