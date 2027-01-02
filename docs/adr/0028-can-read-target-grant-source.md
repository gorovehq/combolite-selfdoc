# 28. The can_read_target grant source: docs/rights/targets.md

## Status

Proposed — 2027-01-01

## Context

ADR-0027 gave `can_read` (developer → ADR) a committed source: a per-ADR `## Readers` section.
`can_read_target` (ADR-0022 slice 5) grants read on a **non-ADR** target — a repo or enclave —
which is a `rights_targets` row, not an ADR. A per-ADR section cannot express it, so slice 5
shipped the edge + accessors (`retrieve.readable_targets` / `retrieve.target_readers`) with no
committed source, and the `readable-targets` / `target-readers` verbs always read back empty.
It needs its own committed, parity-friendly, hermetic source file.

## Decision

A single committed markdown file, **`docs/rights/targets.md`**, is the source for
`can_read_target` grants.

- **Format** (hand-authored, lenient): each `## <kind>:<name>` heading declares a grantable
  target (`kind` = `repo` | `enclave`); a `Readers:` line in that section lists the developer
  handles granted `can_read_target` on it (comma / newline separated). A section with no/empty
  `Readers:` line declares the target with no grants. Prose and unrelated headings are ignored.
- **Parser** (`combolite_selfdoc/rights_source.py`): `parse_target_grants` → `TargetGrant` rows,
  **fail-closed** — an unknown kind or a duplicated `kind:name` raises the typed
  `RightsSourceError`, never a bare exception or hang. It is a new untrusted-input boundary, so
  it ships with a Hypothesis property gate (`tests/test_parser_fuzz.py`): arbitrary text yields a
  well-formed `TargetGrant` list or `RightsSourceError`, nothing else. `TARGET_KINDS` is
  duplicated from `ingest` (to avoid an import cycle) and a test keeps the two in step.
- **Ingest** (`ingest.ingest_target_grants`): creates each not-yet-present target row (idempotent;
  `ingest_target` re-validates the kind), a `developers` row for each distinct reader (a
  target-only handle is a developer too), then one `can_read_target` edge per (reader, target).
- **Read wiring**: `cli._read_store` loads `docs/rights/targets.md` (the sibling of the ADR dir)
  **when present** and ingests it, so the `readable-targets` / `target-readers` verbs and the
  `adr_readable_targets` / `adr_target_readers` MCP tools read back the real grants; absent →
  empty, unchanged. Hermetic committed markdown, so applied unconditionally (like `## Readers`,
  unlike the opt-in git fallback).
- Access stays **modeled, not enforced** (ADR-0022).

## Consequences

- `can_read_target` now has a committed, hermetic, fail-closed grant source — completing the
  read-grant sources for #43 (`can_read` via `## Readers`, `can_read_target` via
  `docs/rights/targets.md`). No such file is committed yet, so behavior is unchanged until grants
  are entered (the `## Readers` / `## Authors` precedent: capability ships, grants are data entry).
- `tests/test_rights.py` (+8: `TARGET_KINDS` in-step, parse basic / no-readers / unknown-kind /
  duplicate, ingest round-trip, reader-only developer, CLI read-back + empty-without-source) and
  `tests/test_parser_fuzz.py` (+2 fail-closed + deterministic properties). Full suite 202.
- The `rights_source` module isolates the new parse boundary from the ADR parser and from ingest
  (no cycle), keeping each surface single-purpose.
