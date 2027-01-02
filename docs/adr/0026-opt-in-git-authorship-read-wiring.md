# 26. Opt-in git-authorship read wiring

## Status

Proposed — 2027-01-01

## Context

ADR-0025 added the git-derived authorship fallback (`ingest.ingest_git_authorship`) but
deliberately did not wire it into the read path: doing so unconditionally would make every read
non-hermetic (a git subprocess per read) and surface real git identities for the committed ADRs
by default. ADR-0025 named the wiring an opt-in follow-up; this ADR adds it.

## Decision

Wire the fallback into `cli._read_store` behind an environment opt-in, **off by default**.

- **`SELFDOC_GIT_AUTHORSHIP`** — when truthy (`1`/`true`/`yes`/`on`), `_read_store` calls
  `ingest.ingest_git_authorship(conn, records, adr_dir, …)` after the `## Authors` ingest, so the
  read verbs (and the MCP tools, which share `_read_store`) reflect git-derived authors for ADRs
  that have no `## Authors` section. Unset or falsey (the default) → unchanged, hermetic behavior;
  no git subprocess, no identity surfaced.
- **`SELFDOC_AUTHOR_MAP`** — optional path to a JSON `string -> string` object mapping a git
  email or name to a handle, for non-noreply contributors. Loaded by `_load_author_map`,
  **fail-closed**: a missing file or non-`string->string` JSON raises `ValueError` (which the read
  verbs surface as a non-zero exit) rather than silently mapping nothing. Unset → `{}`.
- The per-record precedence is unchanged: a committed `## Authors` section still wins;
  `ingest_git_authorship` only fills records that have none.

## Consequences

- Operators can turn on git-derived authorship explicitly (e.g. in an indexing job with an
  `author_map`), accepting the non-hermetic read, while the default stays hermetic and
  identity-free — the privacy/behavior choice is explicit, never a side effect.
- `tests/test_agent_cli.py` (+6): the flag off does not invoke the fallback; on, it invokes it
  with the adr-dir + records and the granted author is visible through `authored-by`; plus the
  `author_map` loader (unset → `{}`, valid JSON, malformed / non-string fail-closed). The read
  tests stay hermetic — the fallback is monkeypatched, never a real git call.
- Completes ADR-0025's deferred wiring. Still open on #43: a grant/markdown source so `can_read`
  / `can_read_target` read back real grants.
