"""Cross-reference extraction (S2.2b parser half): supersedes + references.

Hermetic, synthetic fixtures (no engine, no corpus coupling). The edge-*write*
half is gated on a core facade fn (see ADR-0005); these tests prove the parse.
"""

from __future__ import annotations

import pytest

from combolite_selfdoc.parser import AdrParseError, parse_adr_text


def _adr(body: str, number: int = 42) -> str:
    return f"# {number}. Sample ADR\n\n- Status: Proposed\n- Date: 2026-12-30\n\n{body}\n"


def test_supersedes_markdown_link() -> None:
    rec = parse_adr_text(_adr("This decision supersedes [0024](0024-old-thing.md)."), "core")
    assert rec.supersedes == (24,)
    assert rec.references == ()


def test_supersedes_bare_number_in_title_bracket() -> None:
    # The combolite house style: "[SUPERSEDES 0024]" with a bare zero-padded number.
    rec = parse_adr_text(_adr("Status note [SUPERSEDES 0024] applies."), "core")
    assert rec.supersedes == (24,)


def test_superseded_by_is_not_captured_as_supersedes() -> None:
    # Passive "superseded by" is the reverse edge and belongs to the other ADR.
    rec = parse_adr_text(_adr("Superseded by [0028](0028-new-thing.md) in M27."), "core")
    assert rec.supersedes == ()
    assert rec.references == (28,)


def test_references_from_adr_word_and_link() -> None:
    rec = parse_adr_text(_adr("Builds on ADR-0019 and refines [0030](0030-tables.md)."), "core")
    assert rec.supersedes == ()
    assert rec.references == (19, 30)


def test_supersede_target_not_also_a_reference() -> None:
    body = "This supersedes [0024](0024-old.md); see also ADR-0024 for context."
    rec = parse_adr_text(_adr(body), "core")
    assert rec.supersedes == (24,)
    assert rec.references == ()  # 0024 classified once, as a supersede


def test_self_number_excluded() -> None:
    self_num = 42
    rec = parse_adr_text(
        _adr("Self-link [0042](0042-self.md) and ADR-0042.", number=self_num), "core"
    )
    assert self_num not in rec.supersedes
    assert self_num not in rec.references


def test_dedup_and_sorted() -> None:
    body = "See [0030](0030-a.md), ADR-0019, [0019](0019-b.md), ADR 0030."
    rec = parse_adr_text(_adr(body), "core")
    assert rec.references == (19, 30)


def test_no_cross_refs_is_empty() -> None:
    rec = parse_adr_text(_adr("A plain decision with no citations."), "core")
    assert rec.supersedes == ()
    assert rec.references == ()


def test_year_and_stray_numbers_not_matched() -> None:
    # A 4-digit year (no leading zero) and non-ADR numbers must not be captured.
    body = "Dated 2026, touches field 23 and page type 0x000A; no ADR cited."
    rec = parse_adr_text(_adr(body), "core")
    assert rec.references == ()
    assert rec.supersedes == ()


def test_bare_number_only_trusted_near_supersedes() -> None:
    # A bare 0NNN far from "supersedes" is NOT a reference (explicit forms only).
    rec = parse_adr_text(_adr("An unrelated token 0024 appears in prose."), "core")
    assert rec.references == ()
    assert rec.supersedes == ()


def test_malformed_without_header_raises() -> None:
    with pytest.raises(AdrParseError):
        parse_adr_text("no adr header here, just [0024](0024-x.md)", "core")
