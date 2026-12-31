# 11. Source-of-truth flip (S6b): the generate / parity-gate CLI

## Status

Proposed — 2026-12-31

## Context

ADR-0001 makes the database the authored source and `docs/adr/*.md` a generation
output; S3b built the content parity gate and S6a (ADR-0010) added filename storage
plus `generator.write_files`, so the exact files are reproducible from the database.
What was missing was a **runnable entry point**: regeneration and the parity gate
lived only inside pytest (`test_parity.py`, `test_generate_files.py`). The flip needs
a command a human or CI can invoke — the deterministic merge guard
(`topic-deterministic-gates`) must be a real fail-closed command, not only a test.

## Decision

Add a package CLI, `python -m combolite_selfdoc` (console script
`combolite-selfdoc`), with two subcommands over `--adr-dir` / `--repo`:

- **`check`** — the parity gate as a fail-closed command. It builds a fresh store from
  the committed ADRs, runs `parity_report` (content + path), prints any mismatch, and
  exits **1** on a mismatch or a corpus it cannot process (a malformed ADR, an engine
  error), **0** when clean. Because it rebuilds from the committed files each run, it
  is a **fidelity** gate (parse → store → regenerate is faithful) — it proves the
  engine round-trips the corpus, and fails closed otherwise. Catching an authored-store
  *hand-edit* drift needs a persisted authored store (a later S6 slice); it is out of
  scope here and the docstring says so, rather than pretending `check` detects it.
- **`generate`** — regenerate every ADR file from the database into `--out` via
  `write_files`, so regeneration is a first-class command.

The CLI resolves the engine library through `facade.Conn` (`$COMBOLITE_LIB` or the
umbrella build) and opens throwaway databases under a temp directory — it never writes
a `.cdb` into the tree (the `.cdb` is a runtime artifact).

## Consequences

- The parity gate is now runnable locally and CI-wireable: `python -m combolite_selfdoc
  check` is the fail-closed guard (local-first; hosted CI stays on the account-wide
  hold). The README documents both commands.
- `tests/test_cli.py` (4) covers the contract: `check` exits 0 on the committed corpus,
  **fails closed (exit 1) on a malformed ADR** (the chaos lever), and `generate`
  reproduces every file byte-for-byte. ruff (+D) / mypy-strict / pytest green; full
  suite 105.
- Honest scope: the fidelity-gate limitation (no hand-edit-drift detection without a
  persisted authored store) is documented, not papered over — the earlier chaos oracle
  for decoupled content/path drift remains in `test_parity.py` / `test_generate_files.py`.
- Next S6: persist the authored store (or an export) so `check` guards true drift, then
  retire the external mirrors (codebase-memory `manage_adr`, file memory) once parity
  holds.
