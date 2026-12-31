# 15. Agent-facing read surface (the manage_adr replacement)

## Status

Proposed — 2026-12-31

## Context

ADR-0013 retired the external mirrors and made the in-repo authored store the
authoritative source of truth for combolite's own ADRs. That created the need #7 names:
an **agent-facing interface** so agents read ADRs from selfdoc instead of codebase-memory,
whose `manage_adr` store caps a written document at 8000 chars — a cap that is
codebase-memory's, not combolite's (combolite pages large bodies through `doc_max`).

`retrieve.py` already provides the typed, facade-only read primitives (#6:
`get_meta` / `get_body` / `list_adrs` / `get_supersedes` / `get_references` / …). What was
missing is a runnable surface an agent can call.

## Decision

Add agent-facing **read verbs** to the CLI, emitting JSON to stdout, read-only and
fail-closed, over the persisted authored store (ADR-0013). The engine's `facade.Conn`
resolves the library; no new runtime dependency.

- `get --number N` — one ADR as JSON: metadata + the **full body** (no 8000-char cap,
  read back through the `adr_bodies` document overflow) + `supersedes` / `superseded_by` /
  `references` edge numbers. A missing ADR exits 1 and writes nothing to stdout.
- `list` — every ADR's metadata (no body) as a JSON array, ordered by number.
- `outline --number N` — the ADR's heading tree (level + text + line) as JSON.
- Source: the persisted authored export (`docs/adr/_authored.ndjson`) by default, falling
  back to the committed `.md` when the export is absent; `--from-export` overrides. The
  store is built read-only in a temp directory per call; unusable input fails closed.

Write stays via the flip workflow (edit a `.md`, `export`, commit both) — the CLI's
`get`/`list`/`outline` are the read half; an agent authors through files, not a `put` verb.

## Consequences

- An agent gets the core `manage_adr` read semantics (`get` / `list`) plus `outline`, with
  **no body-size cap** — the gap #7 identified — through a shellable JSON interface,
  facade-only (ADR-0003). `tests/test_agent_cli.py` (5) proves JSON shape, full-body
  round-trip, and fail-closed exit on a missing ADR. ruff (+D) / mypy-strict / pytest
  green; full suite 119.
- **Follow-ups (keep #7 open):** `search` (semantic/full-text) needs an embedding backend,
  and `graph_query` a traversal surface — both deferred; and an **MCP server** wrapping
  these verbs as `adr_get` / `adr_put` / `adr_search` tools, once the read surface proves
  out, so the `workflow-knowledge-base` rule can point at it directly.
