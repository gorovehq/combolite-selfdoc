# 14. Property-based fuzz for the ADR parser

## Status

Proposed — 2026-12-31

## Context

The master `topic-testing` mandate requires property-based fuzzing, in the fast
deterministic suite, for any parser of untrusted-ish input: it is the *proof* of the
parser's fail-closed contract, which example-based tests under-cover. `parser.py` is the
one parser in this repo — it turns ADR markdown into `AdrRecord` for the whole ingest
pipeline — and had only example-based tests. That gap was tracked but not yet closed.

The ADR markdown is repo-controlled (lower risk than network input), but the parser is
still the boundary where free-form text becomes structured records, and it uses several
regexes (a classic ReDoS / unexpected-exception surface). The contract worth proving:
for **arbitrary** input, `parse_adr_text` returns a well-formed `AdrRecord` or raises its
**typed** `AdrParseError` — never another exception, never a hang, never a garbage record.

## Decision

Add `tests/test_parser_fuzz.py` using **Hypothesis**, pinned exactly as a dev dependency
(`hypothesis==6.179.0`). Hypothesis is pure-Python and the properties run in the fast
suite (per the mandate), so it belongs in `dev`, not a heavy opt-in extra. The properties,
all `derandomize=True` for a reproducible gate verdict:

- **Fail-closed contract** — arbitrary `st.text()`: a well-formed record or
  `AdrParseError`, nothing else; the record satisfies its structural invariants
  (body stored verbatim, repo preserved, non-negative integer number, non-empty
  normalized status, cross-references sorted + de-duplicated + self-excluded + classified
  once). An untyped exception or a hang (Hypothesis's deadline guards ReDoS) fails the gate.
- **Determinism** — the same input parses to the same outcome twice.
- **Well-formed round-trip** — a composed `# N. Title` ADR parses without error and
  recovers the number, body, and slug.
- **Cross-reference collection** — cited `ADR-NNNN` numbers (except self) surface as the
  expected sorted, de-duplicated edge set.

A property test *is* its own red lever: any contract violation makes Hypothesis shrink to
a counterexample and fail the gate — the systematic form of "prove the guard goes red".

## Consequences

- The parser's fail-closed contract is now proven across hundreds of generated inputs per
  run, closing the one standing chaos-coverage gap noted for selfdoc. ruff (+D) /
  mypy-strict / pytest green; full suite 114.
- New dev dependency `hypothesis` (pinned, vetted: widely-used, maintained, pure-Python);
  dev-only, not shipped. No production dependency change.
- Coverage-guided fuzzing (atheris/libFuzzer) remains out of scope — the mandate scopes it
  to a separate scheduled gate, and the deterministic property suite covers the per-commit
  contract for this repo-controlled parser.
