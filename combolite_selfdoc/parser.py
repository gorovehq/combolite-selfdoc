"""Parse an ADR markdown file into a structured record (ADR-0002 schema).

The parser is deliberately lenient about the ADR house style, which varies a
little across the combolite repos: the title is the ``# N. Title`` H1, and the
status/date come from either a ``- Status:`` / ``- **Status:**`` bullet or a
``## Status`` / ``## Date`` section. Everything else is kept as the raw markdown
body (the ``adr_bodies`` document stores the full source for round-trip parity).

Cross-reference extraction (S2.2b) populates :attr:`AdrRecord.supersedes` (the
ADR numbers this ADR *actively* supersedes) and :attr:`AdrRecord.references`
(every other ADR it cross-references). These feed the ``$links`` graph slice:
``supersedes`` maps to the ADR-0002 ``supersedes`` edge, ``references`` to the
generic ``xref`` edge. Writing the edges themselves is gated on a core facade
fn to recover a link-type id by name (combolite-core dependency; see
``docs/adr/0005-xref-ingest-and-facade-link-gap.md`` and ``docs/dev/plan.md``);
the parse half here is standalone and needs no engine support.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

_H1 = re.compile(r"^#\s+(\d+)\.\s+(.*?)\s*$", re.MULTILINE)
_STATUS_BULLET = re.compile(r"^\s*-\s*\*{0,2}Status\*{0,2}\s*:\s*(.+?)\s*$", re.MULTILINE)
_DATE_BULLET = re.compile(r"^\s*-\s*\*{0,2}Date\*{0,2}\s*:\s*(.+?)\s*$", re.MULTILINE)
_STATUS_SECTION = re.compile(r"^##\s+Status\s*$\n+(.+?)\s*$", re.MULTILINE)
# A leading status word, up to the first clause/paren/semicolon/comma.
_STATUS_WORD = re.compile(r"^([A-Za-z][A-Za-z /-]*?)(?:\s*[;(,]|$)")
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# Authorship (ADR-0022 slice 2): an optional ``## Authors`` section is the authored,
# committed, round-tripping provenance source -- a comma/newline list of developer
# handles. It lives in the markdown body, so it is exported and parity-gated with no
# new field; the developers + ``authored`` edges are rebuilt from it at ingest.
_AUTHORS_SECTION = re.compile(
    r"^##\s+Authors\s*$\n(.*?)(?=^#{1,6}\s|\Z)", re.MULTILINE | re.DOTALL
)
# Read grants (ADR-0022 slice 1 / ADR-0027): an optional ``## Readers`` section is the
# committed, round-tripping source for ``can_read`` -- a comma/newline list of developer
# handles who may read this ADR. Same body shape as ``## Authors`` (handles, not emails),
# exported and parity-gated; the ``can_read`` edges are rebuilt from it at ingest. Access is
# modeled, not enforced (the consumer enforces).
_READERS_SECTION = re.compile(
    r"^##\s+Readers\s*$\n(.*?)(?=^#{1,6}\s|\Z)", re.MULTILINE | re.DOTALL
)

# Cross-reference forms (S2.2b). An ADR number is 3-4 digits; the explicit forms
# below are unambiguous. ``_ADR_BARE`` (zero-padded, e.g. 0024) is only trusted
# inside a narrow window after the active verb "supersedes", so a stray 4-digit
# number (a year, a page type) elsewhere is never mistaken for a reference.
_ADR_LINK = re.compile(r"\[(\d{3,4})\]\(\d{3,4}-[^)\s]+\.md\)")  # [0028](0028-....md)
_ADR_WORD = re.compile(r"\bADR[-\s]?(\d{3,4})\b", re.IGNORECASE)  # ADR-0019 / ADR 0019
_ADR_BARE = re.compile(r"\b(0\d{3})\b")  # zero-padded bare number, e.g. 0024
# The active verb only (not the passive "superseded by", which is the *reverse*
# edge and belongs to the other ADR). \bsupersedes\b excludes "superseded".
_SUPERSEDES = re.compile(r"\bsupersedes\b", re.IGNORECASE)
_SUPERSEDES_WINDOW = 60  # chars after "supersedes" to scan for the target number


class AdrParseError(ValueError):
    """The markdown did not contain a recognizable ADR header."""


@dataclass(frozen=True)
class AdrRecord:
    """One ADR, parsed into the fields the ingest pipeline writes."""

    repo: str
    number: int
    title: str
    status: str
    date: str
    markdown: str
    source_path: str = ""
    # Graph slice (S2.2b): the cross-reference edges, by target ADR number.
    # ``supersedes`` = ADRs this one actively supersedes (ADR-0002 supersedes
    # edge); ``references`` = every other ADR it cites (ADR-0002 xref edge).
    # Both are sorted, de-duplicated, and exclude this ADR's own number.
    supersedes: tuple[int, ...] = field(default_factory=tuple)
    references: tuple[int, ...] = field(default_factory=tuple)
    # Authorship (ADR-0022 slice 2): developer handles from the ``## Authors``
    # section, in document order, de-duplicated. Empty when the section is absent
    # (git-derived fallback is a later slice). These are committed (in the body) and
    # drive the ``developers`` rows + ``authored`` edges rebuilt at ingest.
    authors: tuple[str, ...] = field(default_factory=tuple)
    # Read grants (ADR-0027): developer handles from the ``## Readers`` section, in document
    # order, de-duplicated. Empty when absent. Committed in the body (exported + parity-gated);
    # drives the ``can_read`` edges rebuilt at ingest. Modeled, not enforced (ADR-0022).
    readers: tuple[str, ...] = field(default_factory=tuple)

    @property
    def slug(self) -> str:
        """The committed filename (e.g. ``0001-title.md``), from the source path.

        Empty when parsed from text with no source path. Stored in the spine so
        the exact file path is reproducible from the database (S6a).
        """
        return Path(self.source_path).name if self.source_path else ""


def _normalize_status(raw: str) -> str:
    """Reduce a status line to its leading state word (lowercased)."""
    m = _STATUS_WORD.match(raw.strip())
    word = (m.group(1) if m else raw).strip().lower()
    return word or "unknown"


def _explicit_refs(text: str) -> set[int]:
    """ADR numbers cited via an unambiguous form: a ``[NNNN](NNNN-*.md)`` link or ``ADR-NNNN``."""
    nums: set[int] = set()
    for rx in (_ADR_LINK, _ADR_WORD):
        nums.update(int(m.group(1)) for m in rx.finditer(text))
    return nums


def _supersedes_targets(text: str) -> set[int]:
    """ADR numbers in the window after each active ``supersedes`` verb (link/ADR-word/bare)."""
    nums: set[int] = set()
    for m in _SUPERSEDES.finditer(text):
        window = text[m.end() : m.end() + _SUPERSEDES_WINDOW]
        for rx in (_ADR_LINK, _ADR_WORD, _ADR_BARE):
            nums.update(int(g.group(1)) for g in rx.finditer(window))
    return nums


def _cross_refs(text: str, self_number: int) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Return ``(supersedes, references)`` for ``text``, excluding ``self_number``.

    ``references`` is every explicitly cited ADR that is not a supersede target
    (so an edge is classified once: a superseded ADR is a ``supersedes`` edge,
    not also an ``xref``).
    """
    supersedes = _supersedes_targets(text)
    supersedes.discard(self_number)
    references = _explicit_refs(text) - supersedes
    references.discard(self_number)
    return tuple(sorted(supersedes)), tuple(sorted(references))


def _parse_handle_section(text: str, section: re.Pattern[str]) -> tuple[str, ...]:
    """Developer handles from a handle-list section, in order, de-duplicated.

    Lenient like the rest of the parser: the section body is split on commas and
    newlines, each token stripped of list/bold markers. Empty when the section is
    absent. A handle is used verbatim as the developer id (ADR-0022; handle, not
    email). Shared by ``## Authors`` (authored) and ``## Readers`` (can_read).
    """
    m = section.search(text)
    if not m:
        return ()
    out: list[str] = []
    for raw in re.split(r"[,\n]", m.group(1)):
        tok = raw.strip().strip("-* \t")
        if tok and tok not in out:
            out.append(tok)
    return tuple(out)


def _parse_authors(text: str) -> tuple[str, ...]:
    """Developer handles from the ``## Authors`` section (authored provenance, ADR-0022)."""
    return _parse_handle_section(text, _AUTHORS_SECTION)


def _parse_readers(text: str) -> tuple[str, ...]:
    """Developer handles from the ``## Readers`` section (``can_read`` grants, ADR-0027)."""
    return _parse_handle_section(text, _READERS_SECTION)


def parse_adr_text(text: str, repo: str, source_path: str = "") -> AdrRecord:
    """Parse ADR markdown ``text`` for ``repo`` into an :class:`AdrRecord`."""
    h1 = _H1.search(text)
    if not h1:
        raise AdrParseError(f"no '# N. Title' header found ({source_path or 'text'})")
    number = int(h1.group(1))
    title = h1.group(2).strip()

    status_raw = ""
    bullet = _STATUS_BULLET.search(text)
    if bullet:
        status_raw = bullet.group(1)
    else:
        section = _STATUS_SECTION.search(text)
        if section:
            status_raw = section.group(1)
    status = _normalize_status(status_raw) if status_raw else "unknown"

    date = ""
    date_bullet = _DATE_BULLET.search(text)
    if date_bullet:
        iso = _ISO_DATE.search(date_bullet.group(1))
        date = iso.group(0) if iso else date_bullet.group(1).strip()
    else:
        iso = _ISO_DATE.search(text)
        date = iso.group(0) if iso else ""

    supersedes, references = _cross_refs(text, number)
    authors = _parse_authors(text)
    readers = _parse_readers(text)

    return AdrRecord(
        repo=repo,
        number=number,
        title=title,
        status=status,
        date=date,
        markdown=text,
        source_path=source_path,
        supersedes=supersedes,
        references=references,
        authors=authors,
        readers=readers,
    )


def parse_adr_file(path: str | Path, repo: str) -> AdrRecord:
    """Parse the ADR markdown at ``path`` for ``repo``."""
    p = Path(path)
    return parse_adr_text(p.read_text(encoding="utf-8"), repo, source_path=str(p))


def parse_adr_dir(directory: str | Path, repo: str) -> list[AdrRecord]:
    """Parse every ``NNNN-*.md`` ADR in ``directory`` (sorted by number)."""
    d = Path(directory)
    records = [parse_adr_file(p, repo) for p in sorted(d.glob("[0-9][0-9][0-9][0-9]-*.md"))]
    records.sort(key=lambda r: r.number)
    return records
