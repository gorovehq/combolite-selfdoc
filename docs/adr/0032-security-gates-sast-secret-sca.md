# 32. Security gates: SAST, secret-scan, and SCA

## Status

Proposed — 2027-01-02

## Context

The gap-analysis (#60) found three workflow-cicd security gates *owed* — SAST, secret-scan, and
SCA — none installed. `scripts/check.sh` named them as a placeholder. They are cheap, local, and
offline (SAST/secret-scan) or on-demand (SCA), so they are remediated now.

## Decision

- **SAST — `bandit`** over `combolite_selfdoc`, per-commit (offline, fast), blocking at
  **medium-severity + medium-confidence**. Triage of the initial run:
  - **B608 hardcoded-SQL (28, low confidence)** — the CMBQL query strings are built with
    f-strings, but every interpolated value passes through `lit_int` (integer cast) or
    `quote_str` (escaped string literal), so they are parameterization-equivalent, not raw SQL.
    Below the confidence threshold → not blocking.
  - **B404/B603/B607 subprocess (low severity)** — `ingest.git_log_authors` runs `git log` with a
    fixed argument list, no shell, the only variable being a committed ADR filename. Below the
    severity threshold → not blocking.
  - **B310 urllib (medium/high) — fixed, not suppressed blindly.** `embed._urllib_post` now
    **guards the URL scheme** (only `http(s)://` is ever opened, in both `ApiEmbedder.__init__`
    and at the call site — defense in depth against `file://`/SSRF), with a `# nosec B310`
    carrying that justification. Tests cover both guards (`test_api_embedder_requires_key_and_endpoint`,
    `test_api_transport_refuses_non_http_url`).
- **Secret-scan — `detect-secrets`** per-commit (offline), over tracked files via the
  pre-commit hook against a committed **`.secrets.baseline`**. The three baseline entries are
  **test fixtures** (a `"test-key"` and two obvious hex test keys in the enclave-lane tests), not
  real secrets; a secret *not* in the baseline fails the gate.
- **SCA — `pip-audit`**, **on-demand** via `scripts/check.sh --audit` (it queries the PyPI/OSV
  advisory DB over the network, so it must not be a per-commit gate — that would hang offline).
  Blocks on any known vulnerability in the resolved deps. Clean after upgrading the environment's
  `pip` (the only finding was the installer itself, not a project dependency).
- `bandit==1.9.4`, `detect-secrets==1.5.0`, `pip-audit==2.10.1` join the pinned `dev` extra
  (dev-only; the core dependency set stays empty).

## Consequences

- SAST + secret-scan run on every commit (inside the funnel pre-commit); SCA runs on demand /
  scheduled. All three are fail-closed: the tool's nonzero exit + `set -e` blocks.
- A real hardening shipped alongside the gate: the API embedder now rejects non-`http(s)`
  endpoints (scheme allow-list), closing the one genuine bandit finding rather than waving it.
- `check.sh`'s owed-gates note (#60) now lists only the hashed lockfile and the doc-site
  generator as remaining. Suite 211; ruff / mypy-strict / bandit / detect-secrets / coverage green.
