# 30. Coverage-guided fuzz: second boundary, runner, and regression replay

## Status

Proposed — 2027-01-02

## Context

ADR-0021 (PR #41) wired the coverage-guided atheris gate for the ADR parser
(`parse_adr_text`) — the scheduled / on-demand half of the `topic-testing` adversarial mandate,
kept out of the per-commit gate (non-deterministic, billed, needs libFuzzer/clang). Since then
ADR-0028 added a **second** untrusted-input boundary, `rights_source.parse_target_grants` (the
`docs/rights/targets.md` parser). The mandate fuzzes *every* boundary, so the coverage-guided gate
must cover it too. Two supporting gaps also remained: no convenience runner, and no mechanical
"finding → committed regression test" replay (ADR-0021 described the convention but shipped no
harness for it).

## Decision

- **Second harness** `fuzz/fuzz_rights_source.py`: an atheris target over `parse_target_grants`,
  asserting the same fail-closed contract the Hypothesis property suite proves
  (`tests/test_parser_fuzz.py`) — arbitrary bytes yield a `TargetGrant` list or only the typed
  `RightsSourceError`; anything else is a crash atheris reports. Mirrors `fuzz/fuzz_parser.py`.
- **Runner** `scripts/fuzz.sh [parser|rights_source|all] [seconds]`: seeds a **copy** of the
  committed source files into `fuzz/corpus/<target>/` (libFuzzer writes into the corpus dir, so it
  never points at the tracked tree) and runs the target with a time budget. **Local / on-demand
  only** — the account-wide hosted-CI spend hold is in force and adding/enabling a scheduled
  workflow is a gated action, so no hosted workflow is added here; hosted scheduling is owed once
  the hold lifts and a workflow is authored/authorized.
- **Regression replay** `tests/test_fuzz_regressions.py`: replays every saved input under
  `tests/fuzz_corpus/<target>/` through the matching parser and asserts the fail-closed contract —
  hermetic, in the per-commit suite, no atheris. A crash input dropped into the target's directory
  is covered automatically (the master regression mandate: a finding becomes a committed
  deterministic regression test, so the gap can never silently reopen). Each directory ships a seed
  fixture so the harness is exercised before any finding lands.

## Consequences

- Both untrusted-input boundaries (`parse_adr_text`, `parse_target_grants`) are now under the
  coverage-guided gate, matching the per-commit property suite's coverage.
- The finding→regression loop is mechanical: save the crash file under `tests/fuzz_corpus/<target>/`
  and `test_fuzz_regressions.py` locks it in. `tests/test_fuzz_regressions.py` (+3 seed-backed
  cases) keeps the suite green (208) with ruff (+D) / mypy-strict clean; atheris stays an opt-in
  `fuzz` extra, never in `dev`/per-commit.
- No production or per-commit dependency change; no hosted CI enabled (hold honored). Closes #33.
- Complements ADR-0021 (does not supersede it); future boundaries add a harness beside these two.
