# 12. Source-of-truth flip (S6c): the persisted authored store

## Status

Proposed — 2026-12-31

## Context

S6a/S6b made `docs/adr/*.md` reproducible from a combolite store and gave the parity
gate a runnable command. But `check` rebuilt the store from the very files it verified,
so it was only a **fidelity** gate (ADR-0011): it proved the engine round-trips the
corpus, not that the committed `.md` still matches an independent authored source. A
hand-edit to a `.md` could not be caught, because there was no persisted authored store
to diff against.

The project rules commit **text exports**, not the `.cdb` (a gitignored runtime
artifact). A committed, deterministic serialization of the authored store is therefore
the way to persist it — diffable, reviewable, and independent of the generated `.md`.

## Decision

Persist the authored store as a canonical **NDJSON export**, `docs/adr/_authored.ndjson`,
and check the committed `.md` against it.

- **`export.py`** serializes the store to NDJSON — one line per ADR, sorted by
  `(repo, number)`, with sorted keys and `ensure_ascii=False` for stable bytes. Each
  line carries only the **authored inputs**: `repo`, `number`, `slug`, `markdown`.
  Title/status/date/cross-references are re-derived by parsing the markdown on load, so
  the export never stores derived duplicates. `load_authored` reloads it into a store.
- **CLI `export`** authors the committed `.md` into a fresh store and writes the NDJSON
  (so the export is combolite's own serialized output, not a file copy).
- **CLI `check --from-export <f>`** builds the store from the export, then runs the
  parity report against the committed `.md`. A committed file that diverges from the
  export is reported — **true drift detection** (content or path), fail-closed.
- **CLI `generate --from-export <f>`** regenerates the `.md` from the export.

The authoring workflow becomes: edit/add a `.md`, run `export` to refresh
`_authored.ndjson`, commit both. A standing test asserts the committed export
regenerates the committed `.md`, so the two cannot silently diverge — adding this very
ADR required re-exporting, which is the workflow exercising itself.

## Consequences

- `check --from-export` is the **true-drift** gate the flip needed: hand-edit a
  committed `.md` without refreshing the export (or vice versa) and the gate goes red
  (`tests/test_export.py` chaos-proves it). The persisted NDJSON is the authored store.
- `.md` stays the human edit surface (good DX for a docs repo) and the committed
  product; the export is the persisted authored snapshot that makes drift catchable.
  The cost is the re-export step, enforced by the standing parity test.
- `tests/test_export.py` (5): deterministic export, load reproduces bodies, the standing
  committed-export↔committed-`.md` parity, a hand-edit chaos lever, and generate-from-
  export fidelity. ruff (+D) / mypy-strict / pytest green; full suite 110.
- Next / final S6: retire the external mirrors (codebase-memory `manage_adr`, file
  memory) now that the in-repo authored store + parity gate hold.
