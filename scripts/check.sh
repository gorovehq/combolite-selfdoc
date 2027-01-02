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

# Deterministic gate suite (workflow-cicd order): lint → type-check → tests + coverage.
run "$PY" -m ruff check .
run "$PY" -m mypy combolite_selfdoc
# Coverage (master §4, ADR-0031): ≥90% line+branch baseline (no-regression floor; the mandate
# minimum), AND 100% on the critical untrusted-input parse boundaries — parser.py (ADR markdown)
# and rights_source.py (can_read_target source). Fail-closed: pytest-cov / coverage exit nonzero
# below the threshold, and set -e blocks. Proven to go red (coverage exits 2 on a shortfall).
run "$PY" -m pytest -q --cov=combolite_selfdoc --cov-branch --cov-report=term-missing \
  --cov-fail-under=90
run "$PY" -m coverage report --include='*/parser.py,*/rights_source.py' --fail-under=100

# NOTE (owed gates, tracked: selfdoc#60): secret-scan, SAST (bandit), SCA (pip-audit), a hashed
# lockfile, and a doc-site generator are not yet installed/configured in this environment. They
# are fail-closed when present; faking a pass would defeat the gate, so they are tracked as owed
# (#60) rather than stubbed green here. Coverage (above) is no longer owed — it landed in ADR-0031.
