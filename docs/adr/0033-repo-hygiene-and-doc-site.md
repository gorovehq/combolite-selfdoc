# 33. Repo hygiene files and a doc-site generator

## Status

Proposed — 2027-01-02

## Context

The gap-analysis (#60) flagged missing repository hygiene and the absent doc-site generator
required by the master §1 docs mandate. Docstrings exist and are enforced (ruff `D`), but nothing
rendered them to browsable pages, and the open-contribution / secrets mandates lacked their
on-ramp files. These are cheap, local remediations.

## Decision

- **Doc-site generator — `pdoc`.** `scripts/docs.sh` renders the docstrings to HTML
  (`docs/api/`). pdoc is pure-Python, imports the package cleanly (the facade loads
  `libcombolite.so` lazily, so doc generation needs no engine build), and renders all modules.
  The output is a **build artifact — git-ignored, built on demand / in CI / on release, not
  committed** (§1 proportionality: a configured generator + current source docs, not committed
  HTML). `pdoc==16.0.0` is an opt-in `docs` extra (not in `dev`).
- **`SECURITY.md`** — routes vulnerability reports to GitHub's private advisory flow (never a
  public issue), with no personal contact details; states the scope (parsers, enclave lane, API
  egress) and that engine issues go to the engine repo.
- **`CONTRIBUTING.md`** — the open-contribution on-ramp: issue-first, branch/commit conventions
  (`type_` prefixes, Conventional Commits, signed, no-AI-attribution), the gate commands
  (`check.sh` / `--chaos` / `--audit`), the export/parity step for ADR changes, and the docs/PR
  expectations.
- **`.env.example`** — placeholder-only documentation of the runtime env: `COMBOLITE_LIB`, the
  `SELFDOC_EMBED_*` embedder config, and the `SELFDOC_GIT_AUTHORSHIP` / `SELFDOC_AUTHOR_MAP`
  authorship opt-in. No secrets (workflow-secrets); `.env` stays git-ignored.

## Consequences

- The §1 docs mandate is met: enforced docstrings + a configured generator + a one-command build
  (`scripts/docs.sh`), with the README pointing at it. `docs/api/` is git-ignored.
- External contributors and vulnerability reporters have the standard on-ramp files.
- `check.sh`'s owed-gates note (#60) now lists only the **hashed lockfile** as remaining — the
  last cheap-win gap after SAST/secret/SCA (ADR-0032), coverage (ADR-0031), and this.
