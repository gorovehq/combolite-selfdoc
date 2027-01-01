# 18. MCP server — combolite as the agent ADR store (manage_adr replacement)

## Status

Proposed — 2026-12-31

## Context

#7's purpose: let agents use combolite as the ADR store instead of codebase-memory's
`manage_adr`, whose 8000-char document cap is not combolite's (ADR-0017 proved combolite
has no such limit). ADR-0013 retired the external mirrors and named the needed piece — an
agent-facing interface the `workflow-knowledge-base` rule can point at. ADR-0015/0016
delivered the read surface as a CLI (`get`/`list`/`outline`/`search`). #7 offered an **MCP
server OR a CLI**; this adds the MCP server, the form an MCP-speaking agent calls directly.

## Decision

Add `combolite_selfdoc/mcp_server.py`: an MCP server (SDK `mcp` 2.4.1, `MCPServer`)
exposing the read surface as tools — `adr_get` / `adr_list` / `adr_outline` / `adr_search`
— read-only, facade-only (ADR-0003), fail-closed, over the persisted authored store.

- The tool **data functions are pure** (`get_adr` / `list_adrs` / `outline_adr` /
  `search_adrs`, returning JSON-able values), reusing the CLI read store (`_read_store`
  builds spine + body + links + vectors). `build_server()` registers them; `main()` runs a
  stdio server; entry point `combolite-selfdoc-mcp`.
- A missing ADR / non-positive `k` raises `ValueError` → surfaced as an MCP tool error
  (fail-closed). No body-size cap (ADR-0017).
- The young `mcp` SDK is an **opt-in extra** (`pip install -e '.[mcp]'`), pinned exact,
  kept out of the empty core dependency set (supply-chain lean). The module imports the SDK
  lazily inside `build_server`, so the package imports without the extra; tests
  `importorskip("mcp")`.

## Consequences

- #7 is satisfied: agents reach combolite's ADRs through **both** an MCP server and a CLI,
  with the full read surface and no 8000-char cap — the `manage_adr` replacement. The
  `workflow-knowledge-base` rule can point at `combolite-selfdoc-mcp`. The tool data
  functions are unit-tested (`tests/test_mcp_server.py`, 6); a live stdio transport is SDK
  glue, out of scope. ruff (+D) / mypy-strict / pytest green; full suite 132.
- **Follow-ups (new issue, not #7):** a real keyed embedding model behind `Embedder` (the
  stub is lane-proof, not semantic), and a broader `graph_query` traversal tool/verb.
- `mcp` 2.x is new and its API churned (FastMCP → MCPServer); pinned exact and isolated in
  one module + an extra, so a future bump is contained.
