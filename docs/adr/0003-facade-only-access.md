# 3. Facade-only access; schema authoring through the facade (Approach A)

- Status: Proposed (human review)
- Date: 2026-12-27
- Supersedes: the access-lane decision of ADR-0002 (§ model access) and the lane sequence
  of ADR-0001 (§ decision 3).

## Context

Owner directive: **all queries, inbound and outbound, go through the public facade. There
are no direct queries unless it is an embedded project, and even then at the designer's
discretion.** combolite-selfdoc is a **consumer**, not an embedded project — so it accesses
combolite only through the public facade (`include/combolite/`), never white-box `src/`.

This supersedes two earlier decisions made before the directive (and before verifying the
facade's real state):

- ADR-0001 decision 3 sequenced lanes as `#2 core facade+CMBQL → #3 serve ABI → #1 studio
  binding.py → #4 direct C harness`. Three of those (serve KV, binding.py, C harness) are
  white-box or non-facade and are no longer selfdoc lanes.
- ADR-0002 put **schema creation + writes on the white-box C API** and reads on the facade.
  Under the directive, creation and writes must also go through the facade.

Verified engine state (see `docs/dev/facade-create-analysis.md`): F1 (the public CMBQL
**read** surface) is **done** (`cdb_conn_query`/`bind`/`next`/`column`/`close`, ABI 0.2.0,
tested + chaos-validated) — so combolite-core#164 was closed as already-implemented. But the
facade query path is **reads-only** (`cdb_compile_query`); writes and DDL compile via the
separate `cdb_compile_proc`/CMBP path the facade does not expose, and typed tables
(columns/PK/indexes) have **no CMBQL text grammar** (`CREATE STORE` is schemaless).

## Decision

1. **combolite-selfdoc is a pure facade consumer.** It links the public facade and calls
   only `include/combolite/` symbols — no `#include "src/…"`, unlike combolite-serve (which
   is the async *host*, a different role). The ADR-0002 schema (relational `adr` spine,
   document bodies, `$links` graph, `adr_vectors`, `adr_cadence`, `embargoed` enclave) is
   **unchanged** — only the access lane changes.

2. **Authoring goes through the facade (Approach A — now).** The facade gains an authoring
   surface, tracked as **combolite-core#165 (F2)**:
   - `cdb_conn_exec(conn, cmbql, len, …)` — a facade procedure/mutation entrypoint running
     `compile_proc`/CMBP; routes all proc-context CMBQL **as text** through the facade:
     `INSERT`/`UPDATE`/`DELETE`/`LINK`/`APPEND` + `CREATE STORE`/`SERIES`/`ENCLAVE KEY`/
     `LINK TYPE`/`GRANT`.
   - `cdb_conn_create_table` + `cdb_conn_create_vector` — public typed-create functions for
     the two shapes with no text grammar, over **public mirror config structs** (no internal
     layout leak — ADR-0017; an ABI-stability sync gate guards the mirrors).

3. **Approach B is the end goal.** Full CMBQL typed DDL grammar (`CREATE TABLE (col type, …,
   PRIMARY KEY(…)) INDEX …`, `CREATE VECTOR …`) replaces the typed-create C calls of (2),
   landed through the strict-parser epic (combolite-core#10). Migrate when #10 matures,
   reaching the pure "all authoring is CMBQL text" state. Until then, Approach A stands.

4. **Rejected: white-box bootstrap for creation (Approach C)** — a consumer touching
   white-box `src/` even once concedes the directive. Rejected.

## Consequences

- selfdoc is a clean facade consumer: it survives core refactors and *proves the public
  facade is sufficient to author + query every model* — itself a functional test of the
  facade's completeness (the ADR-0001 "exercise every ingest/retrieval point" goal, now also
  exercising the facade surface).
- **selfdoc S2 (ingest) is blocked on F2 (combolite-core#165)** — the facade cannot write or
  create today. S2 begins once F2 lands (or, if desired, F2 itself is the next unit of
  work in core, since selfdoc is its first consumer).
- The round-trip parity gate (author via facade → generate `docs/adr/*.md` → diff vs
  committed) is unchanged; only the write path differs.

## Dependencies

- **combolite-core#165** (F2 — facade authoring surface) blocks S2.
- Supersedes ADR-0002 (access lane) and ADR-0001 (lane sequence). See
  `docs/dev/facade-create-analysis.md`.
