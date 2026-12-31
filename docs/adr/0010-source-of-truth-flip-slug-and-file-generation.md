# 10. Source-of-truth flip (S6a): filename in the schema + file generation

## Status

Proposed — 2026-12-31

## Context

ADR-0001 makes the database the **authored source**; the committed `docs/adr/*.md`
are to become a pure generation output, guarded by a deterministic round-trip parity
gate. S3b built two thirds of that: `generator.regenerate` / `parity_report` and
`tests/test_parity.py` prove every committed ADR's **content** round-trips byte-exact
from the store, chaos-proven to go red on drift or a dropped ADR.

One gap was named and deferred in S3b: the committed **filename/slug was not in the
ADR-0002 schema**, so the database could reproduce an ADR's *bytes* but not its
*file path*. Content parity alone cannot make `.md` a true generation output — you
could not regenerate the files, only compare them.

The access-lane decisions (ADR-0003 facade-only) settled the write path; the serve-ABI
Python lane (ADR-0009) finished exercising all six models. The remaining S6 work is the
**flip itself**: make `.md` generation-only. S6a is its first, deterministic slice.

## Decision

Store the committed filename in the spine and generate the files from it.

- **Schema:** add a `slug` column (the committed filename, e.g.
  `0001-….md`) to the ADR spine, as the last column (the `(repo, number)` primary key
  is unchanged). The parser exposes it as `AdrRecord.slug`, derived from the source
  path captured at parse time; ingest writes it; retrieval returns it on `AdrMeta`.
- **Generation:** `generator.write_files(conn, out_dir, repo)` regenerates every ADR
  of a repo into `out_dir/<slug>` from its stored body — the database → files path
  that makes `docs/adr/*.md` a generation output, not a hand-authored artifact.
- **Path parity:** `parity_report` now also flags a committed file whose name differs
  from the stored slug (`stored slug 'x' != filename`), so the deterministic gate
  guards the **path**, not only the content. `tests/test_generate_files.py`
  chaos-proves it goes red when a committed file is renamed away from its slug.

Mirror retirement (codebase-memory `manage_adr`, file memory) stays a later S6 slice,
gated on the full flip holding — it is a policy/ops step, not code, and out of scope
here.

## Consequences

- The exact committed tree is now reproducible from the database: `write_files` plus
  the content+path parity gate make the flip real for the files. The in-repo `.md`
  can become generation-only without losing path fidelity.
- Additive, backward-compatible: `slug` defaults to empty, so pre-existing rows and
  text-only parses (no source path) still work; the existing content-parity gate is
  unchanged and still green. Full suite 101 (ruff +D / mypy-strict / pytest green).
- The schema change flows through the parity gate's fresh-ingest automatically; no
  migration of a persisted store is needed (the `.cdb` is a runtime artifact, rebuilt
  from the committed source each run).
- Next S6 slices: a `generate` entry point / CI wiring that regenerates and runs the
  parity gate as the merge guard, then mirror retirement once parity holds.
