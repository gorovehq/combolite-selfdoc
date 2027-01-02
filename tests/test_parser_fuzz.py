"""Property-based fuzz for the ADR parser (master topic-testing: fuzz every parser).

The parser consumes ADR markdown; these Hypothesis properties prove its **fail-closed
contract**: for *arbitrary* input, ``parse_adr_text`` returns a well-formed
:class:`AdrRecord` or raises its **typed** ``AdrParseError`` — never any other
exception, never a hang (Hypothesis's deadline guards ReDoS), never a garbage record.
Derandomized so the gate's verdict is reproducible; runs in the fast suite.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from combolite_selfdoc.parser import AdrParseError, AdrRecord, parse_adr_text

_REPO = "selfdoc"
# Title text without newlines (an ADR header is a single line).
_LINE = st.text(alphabet=st.characters(exclude_characters="\n\r"))


def _assert_invariants(rec: AdrRecord, text: str, repo: str) -> None:
    """Every returned record must satisfy the parser's structural invariants."""
    assert isinstance(rec, AdrRecord)
    assert rec.markdown == text  # body stored verbatim (the authored source)
    assert rec.repo == repo
    assert isinstance(rec.number, int)
    assert rec.number >= 0
    assert isinstance(rec.title, str)
    assert isinstance(rec.status, str) and rec.status != ""  # normalized, never empty
    assert isinstance(rec.date, str)
    # Cross-references: sorted, de-duplicated, exclude self, classified once.
    for edges in (rec.supersedes, rec.references):
        assert list(edges) == sorted(set(edges))
        assert rec.number not in edges
    assert not (set(rec.supersedes) & set(rec.references))


@settings(derandomize=True, max_examples=300)
@given(st.text())
def test_arbitrary_text_is_fail_closed(text: str) -> None:
    """Arbitrary input: a well-formed record, or the typed AdrParseError — nothing else."""
    try:
        rec = parse_adr_text(text, _REPO)
    except AdrParseError:
        return  # the one allowed failure mode
    _assert_invariants(rec, text, _REPO)


def _outcome(text: str) -> tuple[str, AdrRecord | None]:
    """Parse ``text``, reducing to a comparable (kind, record) outcome."""
    try:
        return ("ok", parse_adr_text(text, _REPO))
    except AdrParseError:
        return ("raised", None)


@settings(derandomize=True, max_examples=200)
@given(st.text())
def test_parse_is_deterministic(text: str) -> None:
    """Parsing the same text twice yields the same outcome (both raise, or equal records)."""
    first, second = _outcome(text), _outcome(text)
    assert first[0] == second[0]
    if first[0] == "ok":
        assert first[1] == second[1]


@settings(derandomize=True, max_examples=300)
@given(number=st.integers(min_value=0, max_value=9999), title=_LINE, body=st.text())
def test_well_formed_header_round_trips(number: int, title: str, body: str) -> None:
    """A composed '# N. Title' ADR parses without error and recovers the number + body."""
    text = f"# {number}. {title}\n\n{body}"
    rec = parse_adr_text(text, _REPO, source_path=f"{number:04d}-x.md")
    assert rec.number == number
    assert rec.markdown == text
    assert rec.slug == f"{number:04d}-x.md"
    _assert_invariants(rec, text, _REPO)


@settings(derandomize=True, max_examples=200)
@given(targets=st.lists(st.integers(min_value=1, max_value=9999), max_size=12))
def test_adr_word_references_are_collected(targets: list[int]) -> None:
    """Cited `ADR-NNNN` numbers (except self) surface as sorted, de-duplicated edges."""
    self_number = 7
    cites = " ".join(f"ADR-{t:04d}" for t in targets)
    text = f"# {self_number}. Title\n\nSee {cites}\n"
    rec = parse_adr_text(text, _REPO)
    expected = sorted({t for t in targets if t != self_number})
    found = sorted(set(rec.supersedes) | set(rec.references))
    assert found == expected


# ---- can_read_target grant source (ADR-0028): same fail-closed contract ----

from combolite_selfdoc.rights_source import (  # noqa: E402
    TARGET_KINDS,
    RightsSourceError,
    TargetGrant,
    parse_target_grants,
)


@settings(derandomize=True, max_examples=300)
@given(st.text())
def test_target_grants_arbitrary_text_is_fail_closed(text: str) -> None:
    """Arbitrary grant-source text: a well-formed TargetGrant list, or RightsSourceError."""
    try:
        grants = parse_target_grants(text)
    except RightsSourceError:
        return  # the one allowed failure mode
    seen: set[str] = set()
    for g in grants:
        assert isinstance(g, TargetGrant)
        assert g.kind in TARGET_KINDS
        assert isinstance(g.name, str) and g.name != ""
        assert list(g.readers) == list(dict.fromkeys(g.readers))  # deduped, order-preserving
        tid = f"{g.kind}:{g.name}"
        assert tid not in seen  # targets are unique
        seen.add(tid)


@settings(derandomize=True, max_examples=200)
@given(st.text())
def test_target_grants_is_deterministic(text: str) -> None:
    """Parsing the same grant-source text twice yields the same outcome."""
    def outcome() -> tuple[str, object]:
        try:
            return ("ok", parse_target_grants(text))
        except RightsSourceError:
            return ("raised", None)

    assert outcome() == outcome()
