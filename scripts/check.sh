#!/usr/bin/env bash
# combolite-selfdoc gate suite — the jev-funnel [gates] entry point.
#
# Contract (jev-funnel SPEC §3): exit 0 = green (commit/push allowed); nonzero = BLOCK.
#   ./scripts/check.sh           deterministic suite (lint, types, full tests incl. parity)
#   ./scripts/check.sh --chaos   adversarial / fault suite (guards proven to go red on bad input)
#
# Dogfood: the full pytest run includes the round-trip parity gate (tests/test_parity.py) that
# regenerates every committed ADR from a real combolite database through the public facade ABI —
# combolite documenting combolite (ADR-0001). A guard never seen to go red is unproven, so the
# --chaos suite runs the parser property-fuzz + the parity drift/missing detectors + the
# large-body truncation lever: each asserts a guard fails closed on hostile/broken input.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$here"

chaos=0
[ "${1:-}" = "--chaos" ] && chaos=1

# Python: prefer the repo venv, fall back to python3 on PATH.
if [ -x .venv/bin/python ]; then
  PY=.venv/bin/python
else
  PY="$(command -v python3)"
fi

run() { echo "== $* ==" >&2; "$@"; }

if [ "$chaos" = 1 ]; then
  # Adversarial / chaos suite (topic-testing): each file proves a fail-closed contract —
  # the parser emits only its typed error (never a hang/garbage), and the parity gate reddens
  # on a tampered or absent ADR rather than passing silently.
  run "$PY" -m pytest -q \
    tests/test_parser_fuzz.py \
    tests/test_parity.py \
    tests/test_large_body.py
  exit 0
fi

# Deterministic gate suite (workflow-cicd order): lint → type-check → tests.
run "$PY" -m ruff check .
run "$PY" -m mypy combolite_selfdoc
run "$PY" -m pytest -q

# NOTE (owed gates, ADR-0023): coverage-threshold, secret-scan, and SCA/SAST tools are not yet
# installed in this environment. They are fail-closed when present; faking a pass would defeat the
# gate, so they are tracked as owed (selfdoc#<enroll-issue>) rather than stubbed green here.
