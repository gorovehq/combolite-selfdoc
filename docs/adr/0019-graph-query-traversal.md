# 19. graph_query traversal (agent read surface)

## Status

Proposed — 2026-12-31

## Context

The agent read surface (ADR-0015/0016/0018) exposes `get` (with an ADR's immediate
`supersedes`/`references` edges), `list`, `outline`, and `search`. #38 (the #7 follow-up)
asks for **traversal** beyond one hop: an ADR's neighborhood over the cross-reference
graph. This is the deterministic, no-dependency half of #38 (the real keyed embedder is the
other half).

## Decision

Add a breadth-first neighborhood query and expose it on both the CLI and the MCP server.

- **`retrieve.neighborhood(conn, repo, number, depth)`** — BFS from `(repo, number)` over
  the `supersedes` and `references` graph, following edges in **both directions** (what an
  ADR supersedes/references *and* what supersedes/references it), to `depth` hops. Returns
  `(nodes, edges)`: the reached `AdrMeta`, and directed `GraphEdge(src, dst, link_type)`
  records — de-duplicated and deterministically ordered. `depth < 1` raises; an absent ADR
  returns `([], [])`. Built on `retrieve.get_links` (the engine `traverse` operator, one
  hop per call) — facade-only, no new dependency.
- **CLI `graph --number N [--depth D]`** and **MCP tool `adr_graph`** render it as JSON:
  `{"nodes": [...metadata...], "edges": [{"from", "to", "type"}, ...]}`. A missing ADR or
  non-positive depth fails closed (exit 1 / `ValueError` → MCP tool error).

## Consequences

- The agent read surface now answers "how does this decision connect?" — the `search_graph`
  traversal analogue over combolite's own ADRs, deterministic and facade-only. The MCP
  server exposes five tools (`adr_get`/`adr_list`/`adr_outline`/`adr_search`/`adr_graph`).
  `tests/test_agent_cli.py` + `tests/test_mcp_server.py` grew (directed neighborhood, both
  directions, depth expansion, fail-closed missing/bad-depth). ruff (+D) / mypy-strict /
  pytest green; full suite 138.
- BFS issues a few `get_links` calls per node; cheap at this corpus size. The depth bound
  keeps it bounded.
- **#38 remainder:** a real keyed embedding model behind `Embedder` (semantic `search`);
  the stub stays the offline default so tests stay hermetic.
