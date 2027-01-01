# 17. Proven: no 8000-char ADR limit (large bodies round-trip byte-exact)

## Status

Proposed — 2026-12-31

## Context

The driving concern behind selfdoc (#1, #7) was to use combolite as the ADR store and
**not be restricted to a character limit**. The 8000-char cap is codebase-memory's
`set_sections`, not combolite's — `ingest_adr` writes the ADR markdown as a document
**bound parameter** (not the 512-byte CMBQL string-literal path), so a large body persists
through the `adr_bodies` document store's overflow pages. #8 asks that this be a **proven,
gated property**, not an assumption.

## Decision

Add `tests/test_large_body.py` proving the property deterministically:

- **Byte-exact round-trip** for a body over the 8000-char cap, and for one over 64 KB
  (crossing document overflow pages): ingest → `retrieve.get_body` → `== ` the input.
- **Ceiling is fail-closed, not lossy.** selfdoc opens the body store with
  `max_record_bytes = BODY_MAX_BYTES` (1 MiB). A body past that ceiling is **rejected**
  (`BindingError`, engine `cdb_status -6`), never silently truncated — so the limit is an
  explicit, documented budget, not an 8000-char surprise.
- **Load-bearing oracle (chaos lever):** a one-byte truncation of the recovered body is
  shown to flip the byte-exact assertion red, so the gate cannot pass on a truncated read.

The practical ceiling is therefore **`BODY_MAX_BYTES` (1 MiB)**, ~130× codebase-memory's
8000 chars; raising it is a one-constant change bounded by the engine's record budget.

## Consequences

- combolite's "no 8000-char limit" is now a gated fact: `tests/test_large_body.py` (4 —
  two sizes + fail-closed ceiling + chaos lever). ruff (+D) / mypy-strict / pytest green;
  full suite 126. Closes #8.
- The ceiling is the configured `BODY_MAX_BYTES`, enforced fail-closed by the engine; no
  selfdoc code path truncates a body. core#186 (reading a body larger than `doc_max`
  reports corruption) is not reached here — selfdoc sizes `max_record_bytes` to hold the
  body, so bodies ride overflow within budget.
