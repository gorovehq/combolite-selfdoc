# 22. Multi-rights without multi-tenancy: developers + access rights (flat)

## Status

Proposed — 2027-01-01

## Context

selfdoc#43 was first broadened to a central, org-wide, multi-project, multi-model repository
(a withdrawn ADR-0022). The owner reversed that: **the product is not currently suited for
multi-tenancy**, so the organization/tenant hierarchy is dropped. What survives is the wish to
**preserve all the multi-* capability, flat** — and to make the one missing piece, access
**rights**, trackable and modeled.

This ADR settles the re-scoped #43's open questions with defaults so a build slice is
unblocked. It is a decision record, not implementation. It stays facade-only (ADR-0003),
fail-closed, and parity-gated, and changes nothing in combolite-core (the engine is a
dependency).

## Decision

### Preserve (already exist — do NOT regress)

- **Multi-write** — the engine's concurrent-writer / multi-reader support (the in-process
  coordinator, baton, crash-safety). Not a selfdoc change; named so it is not lost.
- **Multi-model** — selfdoc exercises all six data models over its corpus (ADR-0001, ADR-0002).
- **Multi-project** — one store may hold artifacts from many projects via the existing `repo`
  scoping on the `adr` spine. This stays **flat**: no organization entity above it.

### Add: multi-rights (developers + access rights, flat)

Model developers and access **rights** WITHOUT an organization hierarchy — hybrid: a
relational table for attributes, graph edges (the `$links` lane, reusing
`ingest_links` / `get_links` / `neighborhood`) for relationships.

```
developer ─ authored ─> adr            (authorship; many-to-many)
developer ─ can_read ─> adr | repo | enclave   (access rights, as relationships)
```

- `developers(dev_id, name, handle)` — **handle, not email** (privacy, master §5). No
  `organizations` table, no tenancy.
- **Access is modeled, not enforced** in selfdoc: `can_read` edges *record* rights;
  enforcement is an authz/governance concern and **stays out of the engine and out of
  selfdoc** (governance is a consumer). The confidential lane keeps using the existing enclave
  confidentiality boundary (KEK-wrapped keys; core ADR-0028). Enforcement / RBAC is out of
  scope.

### Settled defaults (one per open question)

1. **Authorship/rights provenance — authored-when-present, git-derived fallback.** An optional
   `authors:` front-matter field is the **authored** source of truth and round-trips through
   the export; when absent, authorship is **derived** from the git commit author at ingest (a
   rebuilt projection, not committed). This honors the flip (ADR-0013) without forcing
   front-matter onto the existing corpus.

2. **What round-trips through `_authored.ndjson`.** The **authored** entities —
   `developers`, authored `authored` edges, and `can_read` grants — are committed and
   **parity-gated**. **Derived** data stays rebuilt at ingest and is **not** exported:
   git-derived authorship, plus the existing cross-reference graph, vectors, and cadence.

3. **Cardinality (fail-closed).** A `developer` stands alone (no org to belong to). An `adr`
   (artifact) has **0..N** authors — much of the corpus predates authorship, so it is
   optional. An `authored` or `can_read` edge to a non-existent developer or target is
   **rejected**.

### Build slices (gated on this ADR; follow the authoring guide's "adding a new lane")

1. `developers` table + `authored` / `can_read` edges (`ingest.py`).
2. Provenance population: authored `authors:` front-matter, git-derived fallback.
3. Accessors (`retrieve.py`): authored-by / authors-of / can-read (graph traverse).
4. Persist + parity for the authored entities; consume via CLI verbs + MCP tools.
5. Deterministic tests + fail-closed levers per slice.

## Consequences

- selfdoc gains developers + access-rights modeling while staying flat — no organization, no
  tenancy. Queries: authored-by / authors-of / can-read via relational lookup + graph traverse
  (the existing `neighborhood` / `adr_graph` reach the new node/edge types).
- Authored developers/edges are committed + parity-gated; derived data (git authorship, graph,
  vectors, cadence) stays rebuilt — consistent with ADR-0013.
- **Explicit non-goals:** an `organizations` entity, tenant isolation, a central org-wide
  repository, a generalized artifacts registry, access **enforcement** / RBAC, an in-store
  version-history lane (git remains the version history), and any combolite-core change.
- Supersedes the withdrawn central-org-repository framing of #43.
