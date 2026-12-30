# 5. Cross-reference ingest (S2.2b): parser now, edge-write gated on a facade link fn

- Status: Proposed (human review)
- Date: 2026-12-30

## Context

S2.2b is the `$links` cross-reference graph slice of the ingest pipeline
(`docs/dev/plan.md`; the graph model of ADR-0002). An ADR cites other ADRs —
"supersedes [0024]", "builds on ADR-0019", `[0030](0030-tables.md)` — and
ADR-0002 §3 models those as `$links` edges (`supersedes`, `xref`, `builds_on`,
`relates_to`). S2.2a (the `adr` relational spine + the `adr_bodies` document
bodies) already lands through the facade (ADR-0039/0040/0042). This slice adds
the edges.

A read-only investigation of the public facade (`cdb_conn_*`, combolite-core
`include/combolite/cdb_db.h`) and an end-to-end probe against the built
`libcombolite.so` established exactly what the facade lane (#2) can and cannot
do for links:

- **Can:** author an edge — `LINK <type_id> FROM <store>:<entry> TO
  <store>:<entry> [WEIGHT w] [TIME t];` via `cdb_conn_exec`; a relational-table
  row **is** a valid link endpoint (`cdb_ref_entry(store, entry)`), with the
  store id returned by `cdb_conn_create_table` and the row's entry id read back
  via the `$entry_id` pseudo-field; and the global `$links` store is **scannable**
  for read-back (`SELECT ... FROM Scan("$links")`).
- **Cannot:** recover a **link-type id by name**. `CREATE LINK TYPE "n"
  CARDINALITY N:M;` succeeds but `cdb_conn_exec` returns only a status — not the
  assigned id. `cdb_conn_query` cannot run a mutation (`CREATE`/`RETURN` →
  "Expected valid source"). There is no link-type catalog pseudo-store, and
  `LINK "n" FROM ...` (a type **name**) is refused (`CDB_E_NOT_FOUND`). The id
  comes from an opaque shared counter (observed: table→1, lazy `$links`→2,
  first type→3), so it is **not safely predictable**.

So an edge needs a numeric type id the facade will not give back. This is the
same shape as the F1 (query) and F2 (authoring) dependencies: a facade-capability
gap, filed against the engine, never worked around in this consumer
(`CLAUDE.md`: "Engine is a dependency. Never modify combolite-core/serve from
here; file an issue").

## Decision

1. **Split S2.2b.** The **parser** half lands now: `AdrRecord` gains
   `supersedes` (ADR numbers this ADR actively supersedes — the `\bsupersedes\b`
   active verb only, excluding the passive "superseded by", which is the reverse
   edge owned by the other ADR) and `references` (every other explicitly cited
   ADR — `[NNNN](NNNN-*.md)` links and `ADR-NNNN`). It is pure Python, hermetic,
   and needs no engine support. An edge is classified once: a supersede target is
   not also a reference. `supersedes` maps to the ADR-0002 `supersedes` edge,
   `references` to `xref`.

2. **The ADR node is the relational spine row, not the document body entry**
   (a refinement of ADR-0002 §3's "ADR node = its document entry"). The spine
   store id is recoverable from `cdb_conn_create_table`; the body document store's
   id is **not** recoverable through the facade (same gap as the link-type id).
   Spine rows are valid, addressable link endpoints (probed), the spine is the
   addressable `(repo, number)` identity anyway, and this keeps the whole graph on
   ids the facade actually returns. The `adr.doc_entry` column still points at the
   body for the retrieval body lane.

3. **Edge-write is deferred, gated on a new core facade fn** —
   `cdb_conn_create_link_type(name, cardinality, ..., uint64_t *type)` returning
   the assigned id (mirroring `cdb_conn_create_table`), and/or a
   `cdb_conn_link_type_id(name)` lookup. Filed as a combolite-core issue. Once it
   lands, `ingest` ensures the link types, resolves each `(repo, number)` to its
   spine entry id, and emits a `LINK <type_id> FROM spine:src TO spine:dst` per
   extracted edge — a small, already-scoped addition.

## Alternatives rejected

- **Hardcode / compute the type id** from the construction order. Rejected: the
  shared counter is opaque and includes lazy allocations (the `$links` store), so
  any id is brittle and a landmine for future schema changes — against the
  deterministic, fail-closed discipline.
- **Probe the id at runtime** (create a sentinel edge, scan `$links`, read its
  type, then `UNLINK`). Rejected: pollutes the store transiently and is a hack
  around a missing capability.
- **Modify combolite-core from here** to add the fn directly. Rejected by project
  rule (the engine is a dependency; file an issue).

## Consequences

- S2.2b parser extraction is done and tested (11 cross-ref tests; ruff/mypy/pytest
  green). The graph *write* is unblocked the moment the core facade fn lands; the
  design above makes it a thin addition.
- The retrieval graph lane (traverse / `$links` scan) and S3 round-trip parity for
  edges follow the edge-write, so they ride the same core dependency.

## Verification

- Parser: `tests/test_parser.py` — supersedes (link + bare in-window), the passive
  "superseded by" is **not** captured, references (ADR-word + link), self excluded,
  dedup/sorted, no false match on years/`0x000A`/stray numbers, malformed input
  fails closed (`AdrParseError`).
- Facade link lane: proven by probe — `LINK <correct numeric id> FROM spine:e TO
  spine:e` succeeds, spine rows are valid endpoints, `$links` scans back; the
  single blocker is the un-recoverable type id (above).

## Update (2026-12-30): edge-write landed

The core facade gap is closed — `cdb_conn_create_link_type` / `cdb_conn_link_type_id`
shipped in combolite-core (ADR-0044, #194). `facade.py` binds them (plus the mirror
enums and `Conn.ensure_link_type`), and `ingest.ingest_links` writes the `supersedes`
and `references` edges between spine rows, with dangling cross-references skipped.
S2.2b is complete; the retrieval/traversal side of the graph rides S3.
