# 16. Agent read surface: search + the full graph/vector read store

## Status

Proposed — 2026-12-31

## Context

ADR-0015 added the agent read verbs (`get` / `list` / `outline`), but its store builders
(`ingest_dir` / `load_authored`) populate only the relational spine and the document body
— **not** the cross-reference graph (`ingest_links`) or the vector lane
(`ingest_vectors`). So `get`'s `supersedes` / `references` edges always came back empty,
and there was no store for a semantic `search` verb to query. The read surface was
advertising edges it never built.

## Decision

Give the agent read store the full graph + vector lanes, and add the `search` verb.

- **`_read_store` builds every lane** the read surface needs: after authoring the spine +
  bodies (from the persisted export, or the committed `.md` fallback), it runs
  `ingest_links` (cross-reference edges) and `ensure_vector_schema` + `ingest_vectors`
  (embeddings). The content-only parity builders (`check` / `generate` / `export`) are
  left unchanged — parity is content, not graph. Now `get`'s edges resolve (e.g. ADR-0013
  → references 1/10/11/12).
- **`search --query Q [--k K]`** — the `k` nearest ADRs as JSON (number/title/slug/score),
  via the engine `VectorSearch` through the facade, using the deterministic offline
  `StubEmbedder` that built the store's vectors. An ADR's own embed-text (title + body)
  retrieves that ADR first; a non-positive `k` fails closed (exit 1). The stub proves the
  lane, not retrieval quality — a real embedding model is a pluggable follow-up
  (`Embedder`), keyed via the secret manager, never committed.

## Consequences

- The agent read surface is now whole and correct: `get` returns real edges, `search`
  returns ranked hits — the `manage_adr` + `search_graph` read semantics over combolite,
  facade-only (ADR-0003), no body-size cap. `tests/test_agent_cli.py` grew to 8
  (edges non-empty for a citing ADR; `search` exact-match + `--k` bound + fail-closed `k`).
  ruff (+D) / mypy-strict / pytest green; full suite 122.
- Building the graph + vector lanes per read-verb call is cheap at this corpus size
  (deterministic SHA-256 stub, ~15 ADRs); revisit if the corpus grows.
- **Still open on #7:** a real (keyed) embedding model behind `Embedder`; a broader
  `graph_query` traversal verb; and an **MCP server** wrapping `get`/`list`/`outline`/
  `search` as tools so `workflow-knowledge-base` can point at it directly.
