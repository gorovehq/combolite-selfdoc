#!/usr/bin/env bash
# Coverage-guided fuzz runner (atheris) — selfdoc#33, the scheduled / on-demand half of the
# topic-testing adversarial mandate. LOCAL ONLY: the account-wide hosted-CI spend hold is in
# force and adding/enabling a scheduled workflow is a gated action, so this is never wired to
# hosted CI — run it by hand or from a local scheduler.
#
# The per-commit merge gate is the deterministic Hypothesis property suite
# (tests/test_parser_fuzz.py); this is the non-deterministic, billed, coverage-guided complement.
# Needs the opt-in extra:  pip install -e '.[fuzz]'  (atheris needs libFuzzer/clang).
#
# Usage:
#   scripts/fuzz.sh [parser|rights_source|all] [seconds]
# Examples:
#   scripts/fuzz.sh parser 120          # fuzz parse_adr_text for 120s
#   scripts/fuzz.sh rights_source 60    # fuzz parse_target_grants for 60s
#   scripts/fuzz.sh all 60              # each target for 60s
#
# A crash is saved by libFuzzer as a crash-* file; commit it under
# tests/fuzz_corpus/<target>/ so tests/test_fuzz_regressions.py replays it deterministically
# (the master regression mandate: every finding becomes a committed regression test).
set -euo pipefail
IFS=$'\n\t'

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

target="${1:-all}"
seconds="${2:-60}"
py="${PY:-.venv/bin/python}"

run_one() {
  local name="$1" harness="fuzz/fuzz_$1.py" src="$2"
  local corpus="fuzz/corpus/$name"
  # Seed a COPY of the committed source files — libFuzzer writes new entries into the corpus
  # dir, so never point it at the tracked source tree (keeps docs/** clean).
  mkdir -p "$corpus"
  # shellcheck disable=SC2086  # $src is an intentional glob to word-split
  cp $src "$corpus"/ 2>/dev/null || true
  echo "== fuzzing $name ($seconds s), corpus $corpus =="
  "$py" "$harness" "-max_total_time=$seconds" -print_final_stats=1 "$corpus"
}

case "$target" in
  parser)        run_one parser        "docs/adr/[0-9]*.md" ;;
  rights_source) run_one rights_source "docs/rights/targets.md" ;;
  all)
    run_one parser        "docs/adr/[0-9]*.md"
    run_one rights_source "docs/rights/targets.md"
    ;;
  *)
    echo "usage: scripts/fuzz.sh [parser|rights_source|all] [seconds]" >&2
    exit 2
    ;;
esac
