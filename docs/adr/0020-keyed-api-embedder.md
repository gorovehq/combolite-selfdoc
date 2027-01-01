# 20. Keyed API embedder (real semantic search)

## Status

Proposed — 2026-12-31

## Context

`search` (ADR-0016) ran on the deterministic offline `StubEmbedder` (SHA-256), which is
lane-proof but not semantically meaningful — it ranks only exact own-text matches. #38's
remaining half asks for a **real** embedding model so `search` returns semantically relevant
ADRs. The `Embedder` protocol (ADR-0008) was designed for exactly this swap; the constraints
are that tests stay hermetic (no network/key — `topic-testing`) and the key never lands in
the repo (`workflow-secrets`).

## Decision

Add a keyed, provider-agnostic `ApiEmbedder` and an env-driven selector; keep the stub the
default.

- **`embed.ApiEmbedder`** calls an OpenAI-compatible embeddings endpoint
  (`{"model", "input"}` → `{"data": [{"embedding": [...]}]}`), normalizes to a unit vector,
  and records model/dims as collection provenance. The **HTTP transport is injectable**
  (`Transport = (url, headers, body) -> bytes`; default is stdlib `urllib`, no dependency),
  so the vector-shaping + fail-closed logic is tested without a network call or real key. A
  malformed or wrong-dimension response, or a missing key/endpoint, fails closed.
- **`embed.from_env()`** selects the embedder: `SELFDOC_EMBEDDER=api` builds `ApiEmbedder`
  from `SELFDOC_EMBED_ENDPOINT` / `_MODEL` / `_DIMS` / `_API_KEY` (key from the secret
  manager or a git-ignored `.env`, never committed); anything else returns the offline
  `StubEmbedder`.
- **Both sides use the same selection:** `cli._read_store` embeds the store's vectors with
  `from_env()`, and `search` queries with `from_env()` — so the query and the stored vectors
  always share a model/dimension (the vector collection rejects a mismatch). Applies to the
  CLI and the MCP `adr_search` tool alike.

## Consequences

- `search` is semantically real when `SELFDOC_EMBEDDER=api` is configured, and stays the
  deterministic offline stub otherwise — so the default path and the whole test suite remain
  hermetic. No key or endpoint is committed. `tests/test_embed_api.py` (6) covers
  normalization, provenance, wrong-dimension + missing-key/endpoint fail-closed, and the
  `from_env` selection (stub default, api build, api-without-key rejection) — all with an
  injected transport. ruff (+D) / mypy-strict / pytest green; full suite 144.
- **Closes #38** (its graph_query half landed in ADR-0019). No new runtime dependency — the
  default transport is stdlib `urllib`; a heavier HTTP client, if ever wanted, stays an
  opt-in choice behind the same `Transport`.
- The real API path itself (network) is exercised only with a configured key, not in CI;
  the thin `urllib` POST is documented and isolated.
