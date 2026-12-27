# 2. ADR-storage schema across all six models

- Status: Proposed (human review); **access-lane decision superseded in part by ADR-0003**
  (2026-12-27) — the schema (stores/columns/edges/vectors/series/enclave) stands, but
  creation + writes go through the public facade, not white-box C.
- Date: 2026-12-27

## Context

ADR-0001 commits combolite-selfdoc to storing combolite's own ADRs and their
knowledge-graph in a combolite database that exercises **every** data model, as a
functional test of every ingest/retrieval point. This ADR fixes the concrete schema —
which store per model, keys, columns, link types, vector config, time-series series,
enclave policy — grounded in combolite-core's **actual** APIs and spec sections (two
read-only source investigations, 2026-12-27). The load-bearing facts that shape it:

- **The one public cross-model query surface is CMBQL text** via the facade:
  `cdb_conn_query(conn, cmbql, len, &q, &err)` → `cdb_query_bind` / `cdb_query_next` /
  `cdb_query_close` (`include/combolite/cdb_db.h`). The link/vector/time-series C APIs are
  white-box `src/` headers (`cdb_link.h`, `cdb_vec.h`, `cdb_ts.h`), reached only by direct
  `src/` inclusion (ADR-0012). So the **authoring lane is facade + CMBQL** (lane #2,
  gorovehq/combolite-core#164 is the prerequisite); a white-box C ingest harness is the
  fallback lane (#4).
- **CMBQL has no `CREATE TABLE` DDL.** The EBNF (spec 11.11.3) statement set is
  LET/IF/WHILE/FOR/RETURN/CALL/INSERT/UPDATE/DELETE/LINK/UNLINK/APPEND/BEGIN/COMMIT plus
  SELECT/pipelines. A *typed* relational table (columns/PK/indexes) is created by the
  **C API `cdb_table_create`** only. CMBQL does offer store-level `CREATE STORE <name>
  MODEL (...)` (no columns) and all DML. Consequence: the schema-creation step (S2 tooling)
  is C-API; CMBQL drives data and queries thereafter.
- **Document entries are engine-assigned `uint64` IDs, not byte keys**
  (`cdb_doc_insert(... &entry)`, spec §8). There is no by-string-key get in the document
  model. "Look up ADR 0028" therefore resolves through the **relational metadata table**
  (its primary key), which then names the document entry holding the body.
- **Time-series aggregates are AVG/MIN/MAX/COUNT/SUM/FIRST/LAST** (`CDB_TS_AGG_*`) — **no
  percentile** exists (ADR-0014's planned `CDB_FEATURE_PCT_AGG` is unimplemented). Decision
  cadence uses COUNT/SUM.
- **Enclave wiring today:** `cdb_db_create_store_in_enclave` wires **only** the DOCUMENT
  model (others → `CDB_E_UNSUPPORTED`); a relational enclave table is
  `cdb_table_create_in_enclave` (ADR-0030/CR5b); vector/time-series have their own
  `*_in_enclave` (ADR-0033/0034). Links crossing an enclave↔public boundary need a joined
  store (spec 12.9) — **verify before relying**. The `rotate_overdue` param of
  `cdb_db_create_enclave` uses `{0 default, 1 warn, 2 refuse-writes, 3 refuse-open}`, which
  is **not** the DB-config `cdb_rotation_policy` enum `{0 warn, 1 refuse-writes,
  2 refuse-open}` — do not mix them.
- The CMBQL strict-parser epic (gorovehq/combolite-core#10) is in progress; per-slice text
  reachability is unverified, so the **EBNF (spec 11.11.3) is the contract** this schema
  targets, and S2 verifies each statement against the live compiler.

## Decision

Six stores (one per model) plus one enclave, all in a single `.cdb`. The **relational
`adr` table is the addressable spine**; the other stores hang off its row identifiers.

### 1. Relational — `adr` (spine, by-number lookup) · spec §9

Created by `cdb_table_create` (C API; CMBQL cannot). `cdb_table_def` columns
(`cdb_value_type` from `include/combolite/cdb_value.h`):

| column | type | notes |
|---|---|---|
| `repo` | `CDB_TYPE_STRING` | `core` / `serve` / `selfdoc` |
| `number` | `CDB_TYPE_INT` | ADR number within the repo |
| `title` | `CDB_TYPE_STRING` | |
| `status` | `CDB_TYPE_STRING` | proposed / accepted / superseded / … |
| `date` | `CDB_TYPE_TIMESTAMP` | the ADR's own date |
| `milestone` | `CDB_TYPE_STRING` | nullable |
| `doc_store` | `CDB_TYPE_INT` | id of the `adr_bodies` document store |
| `doc_entry` | `CDB_TYPE_INT` | engine-assigned entry id of the body |
| `body_rev` | `CDB_TYPE_INT` | document revision the row points at |
| `superseded_by` | `CDB_TYPE_INT` | nullable; number of the superseding ADR (denormalized convenience; the authoritative relation is the `supersedes` edge) |

- **Primary key** = composite `(repo, number)` (`def.primary_key` positions, `def.npk`=2)
  — the natural, addressable key (spec 9.3 active key). PK columns become not-null.
- **Secondary indexes** (`cdb_table_create_index`, unique=0) on `status`, `date`,
  `milestone` for filtered/sorted queries. (Indexable types exclude decimal/array/object/
  vector — all spine columns qualify.)
- CMBQL DML/query thereafter: `INSERT INTO TABLE adr (repo, number, …) VALUES ($repo,
  $number, …)`; `SELECT … FROM adr WHERE number == $n AND repo == $r`; parameters are
  `$name`, never string-built.

### 2. Document — `adr_bodies` (the prose) · spec §8

`cdb_db_create_store(db, "adr_bodies", …, CDB_MODEL_DOCUMENT, &id)`. Each ADR body is
`cdb_doc_insert(db, store, summary=title, body=<encoded object>, &entry)`; the returned
`entry` is written into `adr.doc_entry`. Body object fields (encoded per spec 14.6):
`markdown` (full source), `context`, `decision`, `consequences`, `rejected`, `status`,
`date` (mirrors for self-containment). **Full-text search** via
`cdb_doc_create_full_text` + `cdb_doc_search` for keyword retrieval over bodies. Revisions
(`cdb_doc_replace`/`_patch`) give ADR edit history; `adr.body_rev` pins the current one.

### 3. Graph/link — `$links` (the knowledge graph) · spec §6

The global link store (`CDB_MODEL_LINK`, `$links`). An **ADR node = its document entry**:
`cdb_ref_entry(doc_store, doc_entry)`. Link **types** are catalog objects created with
`cdb_link_define_type(db, name, len, cardinality, enforced, on_delete, &type)` — one per
relation, all `CDB_CARD_N_M`, recorded-only (not enforced), `on_delete = TOMBSTONE`:

- `supersedes` — ADR → ADR it supersedes (e.g. 0028 → 0024).
- `builds_on` — "builds on ADR-N".
- `xref` — generic cross-reference.
- `consumed_by` — combolite ADR → an external consumer (JEV repo / Larder); the target is
  an `external_ref` row (below).
- `relates_to` — soft association.

Edges carry the real `float weight` (default 1.0 = asserted) and a CMBQL
`PROPERTIES { … }` doc bag for edge metadata (the cross-reference category, the citing
text, the source repo). Written via CMBQL `LINK <srcRef> TO <dstRef> TYPE "supersedes"
PROPERTIES { … }`; traversed via `traverse(linkType, direction, hops)` and read via
`cdb_link_list` / `cdb_link_scan`.

**Cross-repo / cross-stack / external targets** (core ⇄ serve, combolite ⇄ JEV, Larder):
a small relational table `external_ref (id INT PK, kind STRING, name STRING, url STRING)`
holds each external node (e.g. `jev-contract#37`, `jev-storage#10`, Larder); edges
(`consumed_by` / `xref`) point from an ADR node to a `cdb_ref_entry(external_ref_store,
external_ref_id)`. This keeps the combolite ⇄ JEV map (from [[combolite-jev-xref]]) native
in the graph without depending on any JEV repo.

### 4. Vector — `adr_vectors` (semantic search) · spec §7

`cdb_vec_config { elem = CDB_VEC_F32; dims = <embedding dim, e.g. 768>; measure =
CDB_VEC_COSINE; model = "<embedding-model>"; model_version = "<ver>" }` →
`cdb_vec_create(db, "adr_vectors", …, &cfg, &id)`. Each ADR (or ADR section) is embedded
and `cdb_vec_insert(db, store, vec, len, source_store = doc_store, source_entry =
doc_entry, &entry)` — the **source provenance links the vector back to its ADR body**, and
`cdb_vec_hit.source_state` flags a stale embedding when the body revision moves. Query:
`cdb_vec_search` / CMBQL `VectorSearch(input, field, near, k, metric)` for "which decision
covers enclave key rotation?". The embedding model is an S4 concern (external model via a
git-ignored `.env` key, or a local model); dim/model/version are fixed at create and
recorded as provenance (spec 7.3). No HNSW/IVF params exist — an optional post-hoc
neighbour graph is `cdb_vec_create_graph(db, store, k)`.

### 5. Time-series — `adr_cadence` (decision cadence) · spec §10

`cdb_ts_create(db, "adr_cadence", …, late_mode = CDB_TS_LATE_ACCEPT, lateness = 0,
&store)`. One series per repo (`cdb_ts_series` with tag `repo`), `cdb_ts_def { precision =
CDB_TS_SECONDS; window = <1 day in ticks>; fields = [{ id: 1 (count), type: CDB_TYPE_INT }]
}`. One point per authored ADR (`cdb_ts_append`, `ts` = the ADR date, `count` = 1); tags
`repo`, `status`. Cadence = `cdb_ts_downsample_run` with `CDB_TS_AGG_COUNT` / `_SUM` into
daily/weekly buckets, or CMBQL `aggregate(by:[...], count(...))` over a `window(...)`.
(Percentiles are unavailable — counts/sums only.)

### 6. Enclave — `embargoed` (sensitive/embargoed ADRs) · spec §12

`cdb_db_create_enclave(db, key_ref, rotate_interval, rotate_overdue, &enc)` with
`rotate_overdue` in the **directory encoding** `{0 default, 1 warn, 2 refuse-writes,
3 refuse-open}` (not the config enum). The enclave key resolves via the DB **key provider**
(`cdb_db_config.master_key_uri` + `key_provider` resolving the master key; enclave keys are
KEK-wrapped, provider-free on open — spec 12.3). An embargoed ADR stores:
- its **body** in an enclave document store —
  `cdb_db_create_store_in_enclave(db, …, CDB_MODEL_DOCUMENT, enc, &id)` (document is the
  only model that call wires today);
- its **metadata row** in an enclave relational table —
  `cdb_table_create_in_enclave(db, …, &def, enc, &store)` (ADR-0030/CR5b).

**Open question for S2 (verify, don't assume):** a cross-reference edge between an embargoed
ADR and a public ADR crosses the enclave boundary; spec 12.9 (joined store) and the opaque-
ref rule (ADR-0032: enclave endpoints must use `cdb_ref_opaque`) govern it. S2 must confirm
the current wiring before storing such an edge; until then, embargoed-ADR cross-references
are held in the enclave's own relational metadata, not `$links`.

## Consequences

- Every model is exercised by real data: relational (spine + external_ref + enclave table),
  document (bodies + FTS + revisions), link (the cross-reference graph), vector (semantic
  search), time-series (cadence), enclave (embargoed). This is the functional-test surface
  ADR-0001 wants.
- The relational spine makes ADRs addressable by `(repo, number)` despite document entries
  being ID-keyed; `doc_entry` is the single join from spine to body, and the document entry
  is also the graph node identity — one identifier threads the whole schema.
- **The schema-creation step is C-API** (`cdb_table_create`, `cdb_db_create_store`,
  `cdb_link_define_type`, `cdb_vec_create`, `cdb_ts_create`, enclave creates); CMBQL drives
  DML and all queries. The S2 ingest tool is therefore a thin C (or binding) bootstrap that
  creates the stores, then CMBQL for the rest.
- The generator (S3) reads the relational spine + document bodies to regenerate
  `docs/adr/*.md`; the round-trip parity gate diffs generated vs committed.

## Rejected alternatives

- **Document store alone, keyed by ADR number** — impossible; document entries are
  engine-assigned IDs with no by-key get. The relational spine is required for addressing.
- **CMBQL `CREATE TABLE` for the schema** — no such statement exists; typed tables are
  C-API only.
- **Time-series percentiles for cadence** — unimplemented; counts/sums only.
- **Edges storing external (JEV/Larder) targets as link PROPERTIES only** — rejected in
  favor of first-class `external_ref` rows so the graph is traversable to the external node,
  not just annotated.
- **Storing embargoed-ADR cross-references in `$links` now** — deferred; the enclave-
  boundary link wiring (spec 12.9 / ADR-0032) must be verified in S2 first (fail-closed).

## Dependencies

- **Update (ADR-0003):** combolite-core#164 was **closed** — F1 (the facade read query
  surface) is already done. Per ADR-0003 (facade-only access), the white-box C creation path
  above is **not** used; creation + writes go through the facade, which needs the authoring
  surface **combolite-core#165 (F2)**. S2 is blocked on #165.
- Confirm (S2) the enclave↔public link wiring (spec 12.9, ADR-0032) before the enclave
  cross-reference case.
