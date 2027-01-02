# 25. Git-derived authorship fallback

## Status

Proposed — 2027-01-01

## Context

ADR-0022 slice 2 made an ADR's committed `## Authors` section the curated source of authored
provenance. Most committed ADRs carry no such section, so their authorship is unknown to the
store. The remaining #43 authorship gap is a **fallback**: when an ADR has no `## Authors`
section, derive its authors from the file's git history. Two hazards shaped the design — privacy
(git history exposes real names and emails, master §5) and hermeticity (git is a non-hermetic,
environment-dependent subprocess the test suite must not depend on).

## Decision

Add `ingest.ingest_git_authorship(conn, records, adr_dir, *, spine_store, dev_store, author_map,
git_log)`.

- **Fallback only.** A record whose committed `authors` tuple is non-empty is skipped entirely —
  the `## Authors` section always wins; git is consulted only for records that have none.
- **Privacy-safe handle mapping (master §5).** A handle is only ever a git login handle, never a
  name or email. `_handle_from_identity` resolves a `(name, email)` with this precedence: an
  explicit `author_map` entry (by email, then name) wins; else a GitHub noreply email
  (`<id>+<handle>@users.noreply.github.com`) yields its embedded handle; else the identity is
  **skipped** — a handle is never synthesized from a real name or email.
- **Injectable, fail-open git access.** `git_log_authors(adr_dir, filename)` shells to
  `git log --format=%an\x1f%ae -- <file>` (fixed argv, no shell, no interpolation) and returns
  `[]` when git, the repo, or the file is unavailable (availability only — never an error or a
  fabricated identity). It is injected as the `git_log` parameter so the whole suite stays
  hermetic (no real repository or subprocess).
- Distinct resolved handles become `developers` rows (idempotent) and one `authored` edge each
  (many-to-many), exactly like the `## Authors` path.

### Not wired into the default read path (deferred)

`cli._read_store` is **not** changed to call this automatically. Doing so would (a) make the read
verbs non-hermetic (a git subprocess per read) and (b) surface real git identities for every
committed ADR by default — a behavior/privacy decision to make explicitly, not a side effect of a
read. Wiring it in (behind an opt-in flag, with an `author_map` for non-noreply contributors) is
the follow-up. This slice ships the capability and its hermetic tests.

## Consequences

- The authorship gap has a privacy-safe, hermetic-testable fallback mechanism. Unmappable
  contributors are skipped, not leaked; the curated `## Authors` section keeps precedence.
- `tests/test_rights.py` (+7) cover handle precedence, noreply mapping, `author_map`,
  unmappable-skip, curated-wins, dedup/many-to-many, and the fail-open real `git_log_authors`.
- Still open on #43: wiring the fallback into a read lane (opt-in) and a grant/markdown source so
  `can_read` / `can_read_target` read back real grants.
