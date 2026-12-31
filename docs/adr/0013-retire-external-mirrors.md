# 13. Retire the external mirrors (S6 complete)

## Status

Proposed — 2026-12-31

## Context

ADR-0001 made combolite its own authored store and set an explicit condition for
demoting the external stores that previously held combolite's development artifacts:

> codebase-memory and file memory retire to mirror/stopgap status once the database lane
> is proven at parity. Transitional: both coexist until a round-trip parity gate is green.

That condition is now **met**. The database lane is proven at parity on three axes:

- **Content** — S3b: every committed ADR regenerates byte-exact from the store
  (`generator.parity_report`, `tests/test_parity.py`, chaos-proven on drift / dropped ADR).
- **Path** — S6a (ADR-0010): the committed filename is stored, so the exact files
  regenerate; parity guards the path (`tests/test_generate_files.py`, rename chaos).
- **True drift** — S6c (ADR-0012): a persisted authored export (`docs/adr/_authored.ndjson`)
  is an independent source; `check --from-export` catches a committed `.md` that diverges
  from it (`tests/test_export.py`, hand-edit chaos). S6b (ADR-0011) made the gate a
  runnable, fail-closed command.

So the in-repo authored store is proven as combolite's queryable source of truth for its
own ADRs, and the external mirrors are now redundant.

## Decision

Retire the external mirrors of combolite's own ADRs to stopgap status, effective now:

- The **authoritative, queryable source of truth** for combolite's own ADRs is the
  in-repo authored store: `docs/adr/*.md` (the committed product) plus
  `docs/adr/_authored.ndjson` (the persisted authored store), guarded by the parity gate.
- The **codebase-memory `manage_adr`** ADR mirror and the **file-based session memory**
  notes are no longer maintained as ground truth for combolite's own ADRs. They are not
  written to or relied on as authoritative; they remain only as historical stopgaps and
  may be deleted later as a separate, explicitly-confirmed step (ADR-0001 specified
  *demotion*, not deletion, so nothing external is destroyed here).
- This is the project-specific relaxation ADR-0001 decision 3 anticipated: for
  combolite's own ADRs it supersedes `workflow-knowledge-base`'s "codebase-memory is
  ground truth". The rule still governs *other* projects; `memory-graph` (unrelated
  reverse-engineering graphs) is untouched.

A standing consequence of the flip (ADR-0012): any new or edited ADR is authored as
`.md`, the export is refreshed (`python -m combolite_selfdoc export`), and both are
committed — the parity gate, not an external mirror, is what keeps the record honest.

## Consequences

- **S6 is complete.** combolite is its own authored, parity-gated source of truth for
  its ADRs across every data model; the external mirrors are demoted.
- The previously-owed "mirror recent selfdoc ADRs into codebase-memory" task is **moot** —
  that mirror is retired, not updated.
- No code change: the mirroring was never in selfdoc code; retirement is a policy /
  source-of-truth decision recorded here. Full suite 110 (this ADR round-trips the parity
  gate; the export is refreshed to include it).
- Deleting the external stores' combolite data, if desired, is a separate destructive
  action to be confirmed explicitly — out of scope for this demotion.
