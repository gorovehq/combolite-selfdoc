# 31. Coverage gate: ≥90% baseline + 100% on the critical parse boundaries

## Status

Proposed — 2027-01-02

## Context

master §4 mandates a CI-enforced coverage gate (≥90% line+branch everywhere, 100% on critical
paths, no regression), and `topic-deterministic-gates` requires prose mandates to be codified as
fail-closed gates. `scripts/check.sh` ran `pytest -q` with **no coverage measurement** and
declared the coverage threshold *owed* (tooling absent). This is a standing gap: the parsers
(`parser.py`, `rights_source.py`) consume untrusted input and the rights lane models access, yet
nothing enforced their coverage.

A gap-analysis (session 2027-01-02) measured the suite at **91.66%** total line+branch, with
`parser.py` already at 100% and `rights_source.py` at 98% (one uncovered dedup branch in
`_split_handles`).

## Decision

Codify the coverage gate in `scripts/check.sh`, fail-closed, two-tier:

- **Baseline** — `pytest --cov=combolite_selfdoc --cov-branch --cov-fail-under=90`. The mandate
  minimum and a no-regression floor; the suite clears it at 91.66%. (Per the §4 enforcement note,
  a single repo-wide `--cov-fail-under` is the baseline; branch coverage is on.)
- **Critical = 100%** — a second `coverage report --include='*/parser.py,*/rights_source.py'
  --fail-under=100`. The designated critical paths are the two **untrusted-input parse
  boundaries** (the trust boundary where hostile bytes enter): ADR markdown (`parser.py`) and the
  `can_read_target` grant source (`rights_source.py`). Both are at 100% line+branch. Other
  modules (ingest/retrieve/facade/serve/cli) sit at the baseline; designating *only* the parse
  boundaries critical is honest (they are the §4 "data handling / input" surface) rather than
  vacuously claiming 100% everywhere.
- To reach 100% on `rights_source.py`, one test was added exercising the dedup/skip branch of a
  `Readers:` line (`test_parse_target_grants_dedups_and_skips_empty_readers`).
- `pytest-cov==7.0.0` + `coverage==7.18.1` join the pinned `dev` extra (dev-only, not shipped;
  the empty core dependency set is unchanged); `[tool.coverage.run] branch=true` is configured.
  `.coverage*` is git-ignored.

## Consequences

- The coverage mandate is now enforced, not owed. **Chaos-validated** (the guard is proven to go
  red): `coverage report --fail-under=100` exits 2 on any module below 100% (demonstrated on
  `cli.py` at 88%), and the baseline exits 2 below 90% (demonstrated at `--fail-under=93`).
- `scripts/check.sh`'s owed-gates note now cites the real tracking issue **#60** (secret-scan,
  SAST, SCA, hashed lockfile, doc-site, hygiene files) instead of a `#<enroll-issue>` placeholder;
  coverage is struck from the owed list.
- A regression that drops a critical parser below 100%, or the suite below 90%, blocks the commit
  locally (and any future hosted run), per the fail-closed contract.
