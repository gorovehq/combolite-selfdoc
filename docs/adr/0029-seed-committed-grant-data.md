# 29. Seed committed developer + read-grant data

## Status

Proposed — 2027-01-02

## Context

The multi-rights capability (ADR-0022 slices 1–6, 2b; grant sources ADR-0027/0028) shipped with
no committed grant data, so the rights verbs read back empty (#57). Seeding real data requires two
decisions that only the maintainer can make, because the data asserts real provenance (who
authored / who may read) and must not be fabricated (master §5 privacy; no invented records).

Git is the authorship record: the sole first-party author across all 28 ADRs is `0xb007ab1e`
(`134006168+0xb007ab1e@users.noreply.github.com`).

## Decision

**Authorship — git-derived via the opt-in fallback (ADR-0026), not curated `## Authors`.**
- Commit `docs/rights/authors.map.json`, a `string -> string` map from the git noreply email to
  the handle `0xb007ab1e` (handle, not email, in the graph — master §5). The noreply address is
  already public in git history and the handle is the maintainer's chosen public handle, so the
  map leaks nothing new.
- No `## Authors` sections are added to the ADRs: authorship stays derived from git (the record),
  avoiding 28 in-band assertions that could drift from history. The read path surfaces it only
  when explicitly enabled (ADR-0026 keeps the default hermetic): canonical self-doc reads run with
  `SELFDOC_GIT_AUTHORSHIP=1 SELFDOC_AUTHOR_MAP=docs/rights/authors.map.json`, under which
  `authored-by --dev 0xb007ab1e` returns all 28 ADRs.

**Read grants — seed `can_read_target` only, leave `can_read` empty.**
- Commit `docs/rights/targets.md` (ADR-0028 format) granting `0xb007ab1e` `can_read_target` on the
  umbrella and every first-party `combolite-*` repository (8 `repo:` targets). Truthful: the sole
  developer may read every first-party repo. `readable-targets --dev 0xb007ab1e` returns the 8;
  `target-readers` returns `0xb007ab1e` per repo.
- No `enclave:` targets: `enclave:governance` / `enclave:embargo` appear only as illustrative
  examples in ADRs/comments, not real enclaves — seeding them would fabricate targets.
- No per-ADR `## Readers` grants: on a solo repo there is no real read *restriction* to record, and
  the author implicitly reads all. Inventing reader grants would fabricate restrictions.

## Consequences

- The rights verbs now read back real, committed, truthful data: `readable-targets` /
  `target-readers` from `docs/rights/targets.md` (hermetic, always applied), and `authored-by` from
  git under the documented opt-in.
- `tests/test_rights.py` (+3) guard the committed seed deterministically: `targets.md` parses to 8
  `repo` grants each naming `0xb007ab1e`; `authors.map.json` loads to the expected single mapping;
  the target read verb returns the 8 over the committed source. These are hermetic (file reads, no
  git subprocess).
- Closes #57. Enforcement stays an explicit non-goal (#43): the grants are modeled, not enforced.
- Future contributors: add their handle to `authors.map.json` (email → handle) and, if a real read
  restriction arises, a `## Readers` section or a `targets.md` entry.
