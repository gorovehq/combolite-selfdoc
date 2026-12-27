"""Parse an ADR markdown file into a structured record (ADR-0002 schema).

The parser is deliberately lenient about the ADR house style, which varies a
little across the combolite repos: the title is the ``# N. Title`` H1, and the
status/date come from either a ``- Status:`` / ``- **Status:**`` bullet or a
``## Status`` / ``## Date`` section. Everything else is kept as the raw markdown
body (the ``adr_bodies`` document stores the full source for round-trip parity).
Section extraction and cross-reference edges are a later ingest slice; this
record carries what the relational spine and the document body need now.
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
    # Reserved for the graph slice (S2.2b): numbers this ADR supersedes / builds on.
    supersedes: tuple[int, ...] = field(default_factory=tuple)


def _normalize_status(raw: str) -> str:
    """Reduce a status line to its leading state word (lowercased)."""
    m = _STATUS_WORD.match(raw.strip())
    word = (m.group(1) if m else raw).strip().lower()
    return word or "unknown"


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

    return AdrRecord(
        repo=repo,
        number=number,
        title=title,
        status=status,
        date=date,
        markdown=text,
        source_path=source_path,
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
