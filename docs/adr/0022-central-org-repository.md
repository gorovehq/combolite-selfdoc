# 22. Central org repository: organization → developers → artifacts

## Status

Proposed — 2027-01-01

## Context

selfdoc today is a flat, ADR-only, author-agnostic store: the `adr` spine is keyed
`(repo, number)`; there is no organization, project, or developer entity; the graph links
ADR↔ADR only (ADR-0002); and authorship lives in git, not the store. selfdoc#43 broadens the
goal: a **central, org-wide, multi-project, multi-model information repository** — one
organization with many developers, who author/own many artifacts (ADRs *and any stored item
of any data model*: document, relational, vector, time-series, graph, enclave) across many
projects.

This is a schema addition, not an engine change — combolite's relational + graph + `traverse`
+ enclave models already support it (ADR-0003 facade-only), and it widens the multi-model
surface selfdoc exists to exercise (ADR-0001). This ADR settles the open design questions with
defaults so the build slices are unblocked; it records decisions, not the implementation.

## Decision

Model the hierarchy as a **hybrid**: relational tables for entity attributes, graph edges
(the `$links` lane, reusing `ingest_links` / `get_links` / `neighborhood`) for relationships.

```
organization ─ has_member ─> developer ─ authored ─> artifact   (many; across projects + models)
organization ─ owns ───────> project  ─ contains ─> artifact
artifact ─ supersedes/references ─> artifact                     (generalized ADR cross-refs)
```

**Generalize the spine into an `artifacts` registry** — one row per stored item of any kind;
ADRs become `kind=adr`. Each row references its payload in the native model lane (document
body, vector entry, time-series series, enclave blob, relational rows).

Relational stores (attributes): `organizations(org_id, name)`,
`projects(project_id, org_id, name)`, `developers(dev_id, name, handle)` — **handle, not
email** (privacy, master §5) — and `artifacts(artifact_id, project_id, kind, title,
created, …)`.

### Settled defaults (one per open question)

1. **Authorship provenance — authored-when-present, git-derived fallback.** An optional
   `authors:` (and `org:`/`project:`) front-matter field is the **authored** source of truth
   and round-trips through the export; when absent, authorship is **derived** from the git
   commit author at ingest (a rebuilt projection, not committed). This honors the flip
   (ADR-0013: the DB's *authored* data is the source of truth) without forcing front-matter
   onto the existing corpus.

2. **What round-trips through `_authored.ndjson`.** The **authored** entities —
   organizations, projects, developers, the artifacts registry, and authored authorship — are
   committed and **parity-gated**. **Derived** data stays rebuilt at ingest and is **not**
   exported: the cross-reference graph (as today), vectors, the cadence time-series, and
   git-derived authorship.

3. **Version model — git is the version history; no in-store version lane in v1.** The repo
   (committed `.md` + `_authored.ndjson`) already versions every text artifact, and combolite
   does not expose arbitrary per-record history by default (YAGNI, master anti-gold-plating).
   Non-git-diffable payloads (e.g. enclave blobs) may get an explicit `artifact_versions` lane
   **later** if a real need appears; deferred, not built now.

4. **Access — modeled, not enforced, in selfdoc.** selfdoc may record access *relationships*
   (optional `developer -can_read-> project|enclave` edges) and uses the existing **enclave
   confidentiality boundary** (KEK-wrapped keys, ADR-0028 in core) for the confidential lane.
   **Enforcement is an authz/governance concern and stays out of the engine and out of
   selfdoc's core** (project rule: governance is a consumer) — a consuming app enforces it.
   v1 models membership/ownership/authorship; access-grant edges + enforcement are out of
   scope (a separate issue).

5. **Cardinality (fail-closed).** A `project` belongs to **exactly one** `organization`; an
   `artifact` belongs to **exactly one** `project`; a `developer` belongs to **≥1**
   organization. An `artifact` has **0..N** authors (much of the existing corpus predates
   authorship, so authorship is optional). Any edge to a non-existent entity is **rejected**.

6. **Migration — expand/contract, ADRs never break.** Introduce the `artifacts` registry and
   the org/project/developer tables alongside the current `adr` spine; backfill each ADR as a
   `kind=adr` artifact referencing its existing spine + body; keep every ADR path and the
   parity gate green throughout. No destructive rename.

### Build slices (gated on this ADR; follow the authoring guide's "adding a new lane")

1. `organizations` / `projects` / `developers` tables + the `artifacts` registry (`ingest.py`).
2. Graph edges `has_member` / `owns` / `contains` / `authored` via `$links`.
3. Backfill ADRs as `kind=adr`; keep the ADR path + parity working.
4. Provenance population (authored front-matter, git-derived fallback).
5. Accessors (`retrieve.py`): by-org / by-project / by-developer / by-kind (join + traverse).
6. Persist + parity for the authored entities; consume via CLI verbs + MCP tools.
7. Deterministic tests + fail-closed levers per slice.

## Consequences

- selfdoc becomes a central, org-wide, multi-project, multi-model repository — one
  organization, its developers, and their artifacts across every model — queryable by
  relational join + graph traverse (the existing `adr_graph` / `neighborhood` reach the new
  node types). The multi-model surface selfdoc exercises widens accordingly (ADR-0001).
- Authored org/project/developer/artifact data is committed + parity-gated; derived data
  (graph, vectors, cadence, git authorship) stays rebuilt — consistent with ADR-0013.
- **Explicit non-goals (this ADR):** access *enforcement* / RBAC (governance is a consumer),
  an in-store version-history lane (git is the version store in v1), and any combolite-core
  change (engine is a dependency; all work is selfdoc schema + facade use).
- Superseded framing: this supersedes the original flat "ADR-authorship only" scope of #43.
  Build proceeds in the slices above after this ADR is accepted.
