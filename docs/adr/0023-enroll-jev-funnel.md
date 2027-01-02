# 23. Enroll combolite-selfdoc in the jev-funnel SSDLC gate

## Status

Proposed — 2027-01-01

## Context

The dogfood mandate (workflow-dogfood-studio, this repo's CLAUDE.md) requires that all
development run through the framework's own fail-closed gates, not just pytest invoked by hand.
The harness-agnostic enforcement layer is the **jev-funnel** (workflow-ssdlc-funnel): a global
git-hook floor plus a Claude Code adapter, keyed off a per-repo `.jev-funnel.toml` — present =
enrolled (gated), absent = warn-only.

combolite-selfdoc was **not enrolled**: every commit and push this repo produced logged
`jev-funnel: repo not enrolled (...) — 'funnel enroll' to gate it. [warn-only]`. The gates
existed (ruff, mypy --strict, the pytest suite including the round-trip parity gate) but nothing
blocked a commit that regressed them, and the agent-only session-end cadence never ran here.
That is the real dogfood hole for selfdoc.

## Decision

Enroll the repo: commit `.jev-funnel.toml` and a real `scripts/check.sh`.

- **`[gates]`** — `check = scripts/check.sh` runs the deterministic suite in workflow-cicd order:
  `ruff check` (lint), `mypy combolite_selfdoc` (strict types), then the full `pytest` suite. The
  suite already includes the round-trip **parity gate** (tests/test_parity.py): every committed
  ADR regenerates byte-exact from a real combolite database through the public facade ABI, so the
  gate is itself a dogfood of the engine (ADR-0001).
- **`chaos = scripts/check.sh --chaos`** runs the adversarial / fault suite — the parser
  property-fuzz plus the parity drift/missing detectors and the large-body truncation lever. Each
  proves a guard fails closed (goes red) on hostile or broken input; a guard never seen red is
  unproven (topic-testing, topic-deterministic-gates).
- **`[cadence]`** — `require_adr = true` (a code change touches docs/adr/, matching established
  practice — every slice lands an ADR). `require_changelog = false`: this repo keeps no CHANGELOG;
  its authored product is the DB-generated `docs/adr/*.md` plus `docs/dev/plan.md`. Revisit if a
  CHANGELOG is adopted.

### Owed gates (tracked, not faked)

Coverage-threshold, secret-scan, and SCA/SAST tools are not yet installed in this environment.
Faking a green pass would defeat the gate, so `check.sh` omits them with a note rather than
stubbing them; they are tracked as owed. When a tool is present it is wired fail-closed.

## Consequences

- A commit or push that breaks lint, types, the suite, or the parity gate is now **blocked**
  here, by both the git-hook floor and the Claude Code adapter (`--no-verify` is refused to the
  agent; a human bypass is logged, never silent).
- The session-end agent cadence can be extended later via `[cadence.agent]` (e.g. a
  codebase-memory ADR-mirror check, a new-boundary-codified check); left empty for now.
- No engine change; no change to the authored corpus. The enrollment itself is dogfooded: this
  commit passes `scripts/check.sh` and touches docs/adr/ to satisfy the cadence it turns on.
