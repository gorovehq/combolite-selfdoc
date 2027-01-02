#!/usr/bin/env bash
# combolite-selfdoc gate suite — the jev-funnel [gates] entry point.
#
# Contract (jev-funnel SPEC §3): exit 0 = green (commit/push allowed); nonzero = BLOCK.
#   ./scripts/check.sh           deterministic suite (lint, types, SAST, secret-scan, tests+coverage)
#   ./scripts/check.sh --chaos   adversarial / fault suite (guards proven to go red on bad input)
#   ./scripts/check.sh --audit   SCA: pip-audit over the deps (network; on-demand, not per-commit)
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
audit=0
[ "${1:-}" = "--chaos" ] && chaos=1
[ "${1:-}" = "--audit" ] && audit=1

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

if [ "$audit" = 1 ]; then
  # SCA (workflow-vuln-mgmt): pip-audit queries the PyPI/OSV advisory DB over the network, so it
  # is an on-demand / scheduled gate — NOT per-commit (a per-commit net call would hang offline).
  # Block on any known vulnerability in the resolved dependency set.
  run "$PY" -m pip_audit --progress-spinner off
  exit 0
fi

# Deterministic gate suite (workflow-cicd order): lint → type-check → SAST → secret-scan → tests.
run "$PY" -m ruff check .
run "$PY" -m mypy combolite_selfdoc
# SAST (lang-python, workflow-cicd): block on medium-severity/medium-confidence+ findings. The
# CMBQL f-string queries (B608, low confidence) escape every value via lit_int/quote_str, and the
# one urllib call (B310) is scheme-guarded + nosec-justified, so this is clean; a new real issue
# reddens it. Offline + fast, so it runs per-commit.
run "$PY" -m bandit -q -r combolite_selfdoc --severity-level medium --confidence-level medium
# Secret-scan (workflow-secrets): fail on any secret not in the audited .secrets.baseline (the
# recorded entries are test fixtures — fake keys). Offline, over tracked files only. The hashed
# lockfile (requirements/*.lock) is excluded — its sha256 artifact hashes are not secrets.
echo "== detect-secrets-hook (secret scan) ==" >&2
git ls-files -z -- ':!requirements/*.lock' \
  | xargs -0 "$PY" -m detect_secrets.pre_commit_hook --baseline .secrets.baseline
# Coverage (master §4, ADR-0031): ≥90% line+branch baseline (no-regression floor; the mandate
# minimum), AND 100% on the critical untrusted-input parse boundaries — parser.py (ADR markdown)
# and rights_source.py (can_read_target source). Fail-closed: pytest-cov / coverage exit nonzero
# below the threshold, and set -e blocks. Proven to go red (coverage exits 2 on a shortfall).
run "$PY" -m pytest -q --cov=combolite_selfdoc --cov-branch --cov-report=term-missing \
  --cov-fail-under=90
run "$PY" -m coverage report --include='*/parser.py,*/rights_source.py' --fail-under=100

# Gates (selfdoc#60, now fully remediated): SAST (bandit), secret-scan (detect-secrets), SCA
# (pip-audit, --audit), coverage (ADR-0031), doc-site (pdoc — scripts/docs.sh, ADR-0033), and the
# hashed lockfile (requirements/dev.lock, ADR-0034) have all landed. No gate is owed here. Hosted
# CI (DAST/image scan on hosted runners) is deferred under the account-wide spend hold.
