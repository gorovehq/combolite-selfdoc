# Contributing to combolite-selfdoc

External bug fixes and suggestions are welcome and go through the **same review pipeline** as
internal work — triaged, labelled, reviewed, and never merged unreviewed.

## Before you start
- **File an issue first** (bug report or suggestion). Work is tracked; PRs reference their issue
  (`Fixes #N`). Security reports go to the private channel in [`SECURITY.md`](SECURITY.md), never
  a public issue.

## Setup
```sh
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'          # gate tooling (ruff, mypy, pytest-cov, bandit, detect-secrets, …)
# optional extras: '.[mcp]' (MCP server), '.[fuzz]' (atheris), '.[docs]' (pdoc)
```

**Reproducible gate env (hash-pinned, std-supplychain):** the `dev` closure is locked with
cryptographic hashes in [`requirements/dev.lock`](requirements/dev.lock). For a byte-reproducible,
tamper-evident install, use it instead of the extra:
```sh
pip install --require-hashes -r requirements/dev.lock && pip install -e . --no-deps
```
Regenerate the lock whenever a dependency pin changes (pip-compile resolves the closure + hashes):
```sh
pip install pip-tools
pip-compile --generate-hashes --allow-unsafe --extra dev -o requirements/dev.lock pyproject.toml
```

## Branch & commit
- Branch off `main`: `type_short-description` (`feat_`, `fix_`, `test_`, `docs_`, `build_`,
  `refactor_`). Keep branches short-lived.
- **Conventional Commits** (`type(scope): summary`), imperative, ≤72-char subject.
- **Sign your commits**; author email = your GitHub noreply address.
- **No AI attribution** in commits/PRs (umbrella convention); attribution lives in
  `ATTRIBUTIONS.md`.

## The gate (must be green before a PR)
```sh
./scripts/check.sh            # ruff + mypy + bandit + detect-secrets + tests + coverage
./scripts/check.sh --chaos    # adversarial / fail-closed levers
./scripts/check.sh --audit    # SCA (pip-audit; network, on-demand)
```
Coverage must stay ≥90% line+branch, 100% on the critical parsers. Every bug fix ships a
regression test that fails before the fix. Adding/editing an ADR? Regenerate the authored export
(`python -m combolite_selfdoc export --out docs/adr/_authored.ndjson`) — the parity gate checks it.

## Docs
Public symbols carry docstrings (ruff `D` enforces it). Build the API site locally with
`scripts/docs.sh`. Update the README / ADRs / CHANGELOG in the **same PR** as the change.

## Pull request
Small and single-purpose; state what / why / risk / test evidence. At least one approving review
(security-focused for auth/crypto/parser/dependency changes). All gates green before merge.
