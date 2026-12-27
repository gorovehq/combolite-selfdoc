# Decision support: facade create/author cycle — what it would take

Analysis feeding ADR-0003. The owner directive: combolite-selfdoc (a consumer, not an
embedded project) must do **all queries, inbound and outbound, through the public facade** —
no white-box `src/` access unless embedded, and even then at designer discretion. This
documents what it would take to author (create + write) entirely through the facade, with
pros/cons, so the approach choice is informed. Decision: **Approach A now, Approach B as
the end goal.**

## Verified engine facts (2026-12-27)

1. **The facade query path is reads-only.** `cdb_conn_query` compiles via
   `cdb_compile_query` (read query → CMBQ wire). Writes **and** DDL compile via the
   *separate* `cdb_compile_proc` (→ CMBP bytecode): `CREATE STORE` is emitted as
   `CDB_MUT_CREATE_STORE` in the proc/mutation path, and INSERT/UPDATE/DELETE/LINK/APPEND
   live there too. The facade does not expose that path — so **not even data writes go
   through the facade today**, only reads.
2. **Typed tables have no text grammar.** CMBQL `CREATE STORE … MODEL relational` makes a
   *bare/schemaless* store (`src/cdb_table.c:1862`); columns/PK/indexes require the C
   `cdb_table_create(def)`. There is no `CREATE TABLE (col type, …)` statement.
3. F1 (the read surface) is **done** — `cdb_conn_query`/`bind`/`next`/`column_count`/
   `column`/`close`, ABI 0.2.0, tested + chaos-validated. (This is why combolite-core#164
   was closed as already-implemented.)

## The gap

Facade has **F0** (open/close/tx) + **F1** (read query). Missing for the full author cycle:

- **M1 — a facade procedure/mutation entrypoint** (run `compile_proc`/CMBP), call it **F2**.
  The common prerequisite to every approach — without it, `INSERT` can't go through the
  facade.
- **M2 — typed-table creation** (columns/PK/indexes); no text grammar exists.
- **M3 — specialized-model creation** (vector config, ts def, link type, enclave). Link
  type / series / enclave-key are already proc-context CMBQL, reachable *once F2 lands*;
  typed-table and vector-config shapes are the real gaps.

## Approaches

### A. Facade proc-exec (F2) + a small typed-create C surface — hybrid *(chosen, now)*

Work: (1) `cdb_conn_exec(conn, cmbql, len, …)` running `compile_proc`/CMBP in the facade —
opaque, bounded, fail-closed; unlocks all proc-context CMBQL as text (DML + `CREATE
STORE`/`SERIES`/`ENCLAVE KEY`/`LINK TYPE`/`GRANT`). (2) Public facade C functions for the
two no-grammar shapes — `cdb_conn_create_table` (public column-def mirror) and
`cdb_conn_create_vector` (public cfg mirror).

- **Pros:** moderate effort; F2 unlocks the bulk via text immediately; no risky new parser
  grammar; mirrors how F0/F1 were built; the C create calls are through the *public facade*,
  not white-box `src/`.
- **Cons:** two mechanisms (text for most, a few typed C calls); the public mirror structs
  are ABI-stability liabilities needing a sync gate (ADR-0017 — never leak internal layout);
  not 100% "everything is CMBQL text."

### B. Full CMBQL typed DDL (F2 + new `CREATE TABLE/VECTOR/…` grammar) — purest *(end goal)*

Work: F2, plus new CMBQL grammar (`CREATE TABLE name (col type [NOT NULL] [DEFAULT …], …,
PRIMARY KEY(…)) INDEX …`, `CREATE VECTOR …(dims, metric, model)`) — EBNF (spec 11.11.3) +
compiler + new CMBP mutation opcodes + canonical encoding + crash sweeps + fuzz/chaos +
spec §9/§11 updates, landed through the strict-parser epic (combolite-core#10).

- **Pros:** purest "all through the facade as CMBQL text" — one uniform lane, no public C
  struct proliferation, fully parameterizable/diffable DDL; matches the directive literally;
  best long-term consumer ergonomics.
- **Cons:** largest core work; touches the engine's riskiest boundary (untrusted text →
  schema mutation — Security tenet demands heavy adversarial testing); high blast radius;
  contends with core#10. A multi-slice engine epic.

### C. White-box bootstrap for creation only; facade for all data — smallest *(rejected)*

Work: F2 for data writes; schema creation stays white-box C, run once at store init.

- **Pros:** smallest core surface; creation is a one-time bootstrap; no public create
  structs, no new grammar; fastest to a working S2.
- **Cons:** violates the directive's intent — a consumer touches white-box `src/` for
  creation; two lanes persist. Rejected.

## Decision

**A now, B later.** F2 (combolite-core#165) is the real, correctly-scoped core slice (it
replaces the mis-premised #164). Approach A delivers facade-only authoring with F2 +
`cdb_conn_create_table`/`cdb_conn_create_vector`; Approach B migrates the typed-create C
calls into CMBQL text grammar once core#10 matures, reaching the pure "all as text" end
state. selfdoc S2 ingest is blocked on F2 (core#165). Recorded in ADR-0003 (supersedes the
access-lane decision of ADR-0002 and the lane sequence of ADR-0001).
