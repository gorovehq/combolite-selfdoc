# 21. Coverage-guided fuzz for the ADR parser (atheris)

## Status

Proposed — 2026-12-31

## Context

ADR-0014 added the deterministic property-based fuzz (Hypothesis) that runs per-commit and
is the merge gate. The `topic-testing` adversarial mandate also calls for **coverage-guided**
fuzzing, explicitly scoped as a *separate, scheduled* gate (non-deterministic, billed, needs
libFuzzer/clang). selfdoc#33 tracks that second half.

## Decision

Add an atheris fuzz harness for the one parser, kept out of the per-commit path.

- **`fuzz/fuzz_parser.py`** — an atheris target over `parse_adr_text`, asserting the same
  fail-closed contract: arbitrary bytes → a record or only the typed `AdrParseError`; any
  other exception is a crash atheris reports. It lives in `fuzz/` (outside the pytest
  `tests/` tree), so the per-commit suite never imports it.
- **Opt-in `fuzz` extra** (`atheris==3.1.0`, pinned) — kept out of `dev`/CI because atheris
  needs libFuzzer/clang and is platform-specific. The Hypothesis property suite remains the
  per-commit contract.
- **Seed + corpus:** seed a *copy* of the committed ADRs into `fuzz/corpus/` and fuzz that
  (libFuzzer writes new entries into the corpus dir, so never point it at `docs/adr`); the
  generated corpus and any crash artifacts are git-ignored (`fuzz/corpus/`, `crash-*`).
- **Finding → regression:** a crash input is saved as a fixture and a committed deterministic
  regression test is added (the master regression mandate), so a gap cannot silently reopen.
- **No hosted wiring:** the account-wide hosted-CI spend hold is in force and adding/enabling
  a scheduled workflow is a gated action, so scheduling stays deferred — the target runs
  locally / on demand. Wire a scheduled run when the hold lifts.

## Consequences

- The parser now has both adversarial halves: the deterministic Hypothesis gate per-commit
  (ADR-0014) and a coverage-guided atheris target on demand (this ADR). A 46-second local
  run did 18.6M executions with **zero crashes**, consistent with the proven fail-closed
  contract. The per-commit suite is unchanged (144) — `fuzz/` is not collected.
- selfdoc#33's deliverable (harness + extra + runnable + docs) is delivered; the **hosted
  scheduled gate** remains deferred under the CI hold, so #33 stays open for that wiring.
- No new per-commit / runtime dependency; atheris is opt-in only.
