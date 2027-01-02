# 27. The can_read grant source: a committed ## Readers section

## Status

Proposed — 2027-01-01

## Context

ADR-0022 slice 1 modeled `can_read` (developer → ADR) edges and the read accessors
(`retrieve.can_read` / `retrieve.readers_of`), but there was no committed source for the grants,
so the `can-read` / `readers` verbs always read back empty. `## Authors` (ADR-0022 slice 2) is the
committed, parity-round-tripping source for the `authored` edge; `can_read` needs the same — a
source that lives in the repository text, is exported and parity-gated, and is hermetic (no
external input).

## Decision

An optional **`## Readers`** section in an ADR's markdown body is the committed source for that
ADR's `can_read` grants — a comma/newline list of developer handles who may read it. It mirrors
`## Authors` exactly.

- **Parser**: `_READERS_SECTION` + `AdrRecord.readers` (a deduplicated handle tuple, document
  order, empty when absent), parsed by the shared `_parse_handle_section` (also backing
  `## Authors`). Lenient and fail-closed like the rest of the parser — the existing property-fuzz
  over `parse_adr_text` covers the new section (same typed-or-record contract; it cannot throw).
- **Ingest**: `ingest.ingest_grants` creates a `developers` row for each distinct reader handle
  (a reader-only handle is a developer too) and one `can_read` edge per (reader, ADR) —
  many-to-many, idempotent developer creation — mirroring `ingest_authorship`.
- **Read wiring**: `cli._read_store` calls `ingest_grants` **unconditionally** (unlike the
  opt-in, non-hermetic git-authorship fallback): `## Readers` is committed markdown, so the read
  is hermetic. The `can-read` / `readers` verbs and the `adr_can_read` / `adr_readers` MCP tools
  now read back the real grants. The export re-parses the markdown, so `readers` survives the
  export/parity path with no schema change.
- Access stays **modeled, not enforced** (ADR-0022): a `## Readers` entry records intent; a
  consumer enforces it.

## Consequences

- `can_read` now has a committed, hermetic, parity-gated grant source; grants are data entry
  (no committed ADR carries a `## Readers` section yet, exactly as none carries `## Authors`).
- `tests/test_rights.py` (+5) and `tests/test_agent_cli.py` (+1) cover parsing, round-trip,
  reader-only-developer, authored/can_read lane separation, empty-absent, and the CLI read-back.
- Still open on #43: the `can_read_target` (repo/enclave) grant source — those grants are not
  ADR-scoped, so a `## Readers` section does not fit; a separate committed source (e.g. a central
  grants file) is the remaining follow-up.
