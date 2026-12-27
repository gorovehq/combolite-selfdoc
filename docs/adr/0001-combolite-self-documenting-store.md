# 1. combolite as its own self-documenting data store

- Status: Proposed (human review); **lane sequence (decision 3) superseded by ADR-0003**
  (2026-12-27) — the lane is the public facade only (facade-only access); serve/binding.py/
  C-harness are no longer selfdoc lanes.
- Date: 2026-12-27

## Context

combolite's development artifacts live today in external stores: the in-repo
`docs/adr/*.md` files are the authored source of truth; the `codebase-memory`
`manage_adr` document store holds queryable ADR mirrors (one per submodule project);
file-based session memory holds working notes; a separate `memory-graph` MCP server
holds unrelated reverse-engineering graphs. None of these is combolite.

Owner directive: combolite should **dogfood itself** as the durable, self-documenting
store for its own ADRs, knowledge-graph cross-references, metrics, and related dev
artifacts — the same way combolite is used as the durable substrate inside the JEV
SSDLC stack. Two further constraints make this more than a document store:

1. The store must exercise **every combolite data model** — document, relational,
   vector, time-series, graph/link, and enclave — so it doubles as a **functional-test
   harness** over every ingest and retrieval point.
2. combolite becomes the **authored source**; the in-repo `docs/adr/*.md` are
   generated *from* the database, not hand-authored alongside it.

A verification pass established the current lane reality: combolite-serve's C ABI is
**KV-only** (`cdbs_kv_put/get/del/cas/count/key_at`, 64 KiB values) and cannot reach
the relational/vector/time-series/graph/enclave models; core's public facade
(`include/combolite/cdb_db.h` + `src/cdb_db_facade.c`) is **F0 only** (open/close/tx) —
the CMBQL query surface (`cdb_exec.h`, facade slice F1) is not yet public; the studio's
`binding.py` (ctypes over core `src/`) is today's richest multi-model Python lane.

## Decision

1. **New sibling repository `combolite-selfdoc`** (gorovehq), wired as an umbrella
   submodule, with its issue tracker and project board stood up from minute one
   (`workflow-bootstrap`, `workflow-issue-tracking`). It hosts the store and the
   ingest/generation tooling. Core and serve stay clean (a consumer tool, not engine
   code).

2. **All-facets model mapping** (each model exercised = a functional test of that
   model's ingest and retrieval path):
   - **Document store** — ADR bodies (the prose of each `NNNN-*.md`).
   - **Graph/link** — cross-references between ADRs: `supersedes` / `superseded_by` /
     `builds_on` / `xref` / `consumed_by`, plus the cross-repository and cross-stack
     edges (core ⇄ serve, combolite ⇄ JEV, external embedders).
   - **Relational** — ADR metadata table: number, title, status, date, milestone,
     repo, superseding relation (queryable, indexed).
   - **Vector** — embeddings of ADR/section text for semantic search ("which decision
     covers enclave key rotation?").
   - **Time-series** — decision cadence: per-day ADR counts, status transitions over
     time.
   - **Enclave** — embargoed or security-sensitive ADRs encrypted at rest (dogfoods
     the M27 enclave path on real data).

3. **Access-lane sequence** (owner priority; all are wanted, in this order):
   1. **(#2) Finish core public facade + CMBQL** (`cdb_exec.h`, facade F1+) as the one
      public lane that reaches every model. **Prerequisite** for the all-facets
      pipeline; tracked against combolite-core.
   2. **(#3) Extend combolite-serve's C ABI** per model, so the Python/serve lane used
      inside the JEV stack reaches every model (a multi-slice serve ABI epic).
   3. **(#1) studio `binding.py`** (ctypes over core `src/`) as an interim all-facets
      harness while #2/#3 land.
   4. **(#4) A direct C functional-test harness** against core `src/`.
   serve's current KV-only ABI backs the **document lane** only until #3.

4. **Storage.** The `.cdb` database is a **runtime/build artifact** (gitignored;
   optional git-LFS if a snapshot ever needs pinning), **never committed** to history.
   The committed, versioned product is the **generated `docs/adr/*.md`** (and other
   text exports) emitted *from* the database. This keeps git text-diffable and honors
   repo hygiene (no large binary in history).

5. **Source-of-truth flip.** The combolite database becomes the **authored source**;
   `docs/adr/*.md` are regenerated from it. This supersedes, for combolite's own ADRs,
   the `workflow-knowledge-base` rule's "codebase-memory is ground truth": codebase-
   memory and file memory retire to mirror/stopgap status once the database lane is
   proven at parity. Transitional: both coexist until a round-trip parity gate is green.

## Consequences

- combolite is dogfooded on real, continuously growing data; every model and every
  ingest/retrieval path gets ongoing functional coverage.
- A **round-trip parity gate** becomes possible and deterministic: author in the DB →
  generate `docs/adr/*.md` → diff against the committed files; a mismatch fails closed
  (`topic-deterministic-gates`).
- Costs: the all-facets pipeline **depends on core facade F1** (prerequisite, lane #2);
  a new repo to maintain and keep gated/boarded; the authored-source flip needs the
  generator and the parity gate green before `.md` stops being hand-authored.

## Rejected alternatives

- **serve KV-only as the all-facets lane** — cannot reach relational/vector/ts/graph/
  enclave; it backs the document lane only.
- **Committing the `.cdb` binary** — violates repo hygiene (no large binary in git
  history); the generated `.md` is the versioned product instead.
- **Keeping the external stores (codebase-memory / file memory / memory-graph) as the
  permanent home** — contradicts the dogfood directive; they stay only as transitional
  mirrors.
- **Hosting in combolite-core or combolite-serve** — couples a consumer tool into the
  engine; a sibling keeps the engine repos clean.

## Dependencies

- **Update (ADR-0003):** facade F1 (read query) is **done** (core#164 closed as
  already-implemented; the surface shipped in `cdb_db.h`, not `cdb_exec.h`). The remaining
  dependency is **combolite-core#165 (F2 — facade authoring surface)**, which the facade-only
  access decision (ADR-0003) requires for creation + writes. S2 is blocked on #165.
