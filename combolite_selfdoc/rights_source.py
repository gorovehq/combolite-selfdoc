"""Committed source for ``can_read_target`` grants (ADR-0028).

``can_read`` grants are ADR-scoped, so their committed source is a per-ADR ``## Readers``
section (ADR-0027). ``can_read_target`` grants are **not** ADR-scoped -- they name a repo or
enclave -- so they get their own committed, parity-friendly source file:
``docs/rights/targets.md``.

Format (hand-authored, lenient): each ``## <kind>:<name>`` heading declares a grantable
target (``kind`` = ``repo`` | ``enclave``); a ``Readers:`` line anywhere in that section lists
the developer handles granted ``can_read_target`` on it (comma / newline separated). A section
with no ``Readers:`` line (or an empty one) declares the target with no grants. Example::

    ## repo:combolite-selfdoc
    Readers: alice-h, bob-h

    ## enclave:governance
    Readers: carol-h

Parsed fail-closed into :class:`TargetGrant` rows that :func:`ingest.ingest_target_grants`
rebuilds into ``rights_targets`` rows + ``can_read_target`` edges. Access is **modeled, not
enforced** (ADR-0022) -- a reader here records intent; a consumer enforces it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

# Mirrors ingest.TARGET_KINDS. Duplicated (not imported) to keep this parse module free of an
# ingest import cycle; a test asserts the two stay in step.
TARGET_KINDS = ("repo", "enclave")

# A target heading: ``## <kind>:<name>``. ``\w+`` (not an alternation of the known kinds) so an
# unknown kind still matches and is rejected fail-closed, rather than silently skipped.
_SECTION = re.compile(r"^##[ \t]+(\w+):(\S+)[ \t]*$", re.MULTILINE)
_READERS_LINE = re.compile(r"^[ \t]*Readers:(.*)$", re.MULTILINE)


class RightsSourceError(ValueError):
    """The ``can_read_target`` grant source was malformed (bad kind or duplicate target)."""


@dataclass(frozen=True)
class TargetGrant:
    """One grantable non-ADR target and the developer handles granted read on it.

    ``kind`` is one of :data:`TARGET_KINDS`; ``name`` is the repo/enclave name; ``readers`` is
    the deduplicated handle tuple in document order (empty when the target has no grants).
    """

    kind: str
    name: str
    readers: tuple[str, ...]


def _split_handles(body: str) -> tuple[str, ...]:
    """Deduplicated handles from a ``Readers:`` line body (comma/newline, markers stripped)."""
    out: list[str] = []
    for raw in re.split(r"[,\n]", body):
        tok = raw.strip().strip("-* \t")
        if tok and tok not in out:
            out.append(tok)
    return tuple(out)


def parse_target_grants(text: str) -> list[TargetGrant]:
    """Parse the ``can_read_target`` grant source ``text`` into :class:`TargetGrant` rows.

    Lenient and fail-closed: prose and unrelated headings are ignored; a ``## <kind>:<name>``
    heading with an unknown ``kind`` or a duplicated ``kind:name`` raises
    :class:`RightsSourceError` (never a bare/other exception). A section's ``Readers:`` line (if
    any) supplies its handles. Returns the targets in document order.
    """
    matches = list(_SECTION.finditer(text))
    grants: list[TargetGrant] = []
    seen: set[str] = set()
    for i, m in enumerate(matches):
        kind, name = m.group(1), m.group(2)
        if kind not in TARGET_KINDS:
            raise RightsSourceError(
                f"unknown target kind {kind!r} (expected one of {TARGET_KINDS})"
            )
        tid = f"{kind}:{name}"
        if tid in seen:
            raise RightsSourceError(f"duplicate target {tid!r} in the grant source")
        seen.add(tid)
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        section = text[m.end() : end]
        reader_line = _READERS_LINE.search(section)
        readers = _split_handles(reader_line.group(1)) if reader_line else ()
        grants.append(TargetGrant(kind=kind, name=name, readers=readers))
    return grants


def read_target_grants(path: str | Path) -> list[TargetGrant]:
    """Read and parse the grant-source file at ``path`` (UTF-8). Fail-closed on malformed text."""
    return parse_target_grants(Path(path).read_text(encoding="utf-8"))
