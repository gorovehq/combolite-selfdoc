# 8. S4 scope: vector, time-series, enclave — facade support survey and order

- Status: Proposed (human review)
- Date: 2026-12-30

## Context

S4 closes the remaining ingest/retrieval points of the six-model schema (ADR-0002):
the **vector** store (`adr_vectors`, semantic search), the **time-series** store
(`adr_cadence`, decision cadence), and the **enclave** (`embargoed`, sensitive
ADRs). selfdoc is facade-only (ADR-0003), so each model must be reachable through
`cdb_conn_*` + CMBQL. Before building, I surveyed what the facade actually exposes
for each — the traverse gap (ADR-0007 / core#196) showed a model can be
engine-complete yet facade-unreachable.

## Findings (facade support per model)

- **Vector — fully supported, no gap.**
  - Create: `cdb_conn_create_vector(name, cfg, *id)` with `cdb_conn_vec_config
    { elem = CDB_VEC_F32 (0), dims, measure = CDB_CONN_VEC_COSINE (1), model,
    model_version }`.
  - Encode an embedding as a bound param: `cdb_value_write_vector(w, elem, dims,
    elems)` (public, `cdb_value.h`).
  - Insert with provenance: `vec_insert INTO VECTORS "adr_vectors" ($0, <src_store>,
    <src_entry>)`, `$0` the vector param — `src` links the embedding back to its ADR
    body entry (a stale body revision flags `source_state`).
  - Search: `SELECT Field("$entry_id"), Field("$score") FROM
    VectorSearch(Scan("adr_vectors"), field: "$vector", near: $0, k: <k>)`, `$0`
    the query embedding (`near` is an expression position, so a param works).
  - → **S4a, first.** All five pieces confirmed against core `7930100`.

- **Time-series — no facade create fn (likely a core gap).** `cdb_conn_create_*`
  covers table / vector / link-type only; there is no `cdb_conn_create_timeseries`.
  Whether TS create + append + downsample are reachable via CMBQL text alone is
  unconfirmed; aggregates are COUNT/SUM/AVG/MIN/MAX/FIRST/LAST only (no RATE), so
  cadence uses COUNT/SUM (ADR-0002). → **S4b**: confirm the CMBQL surface; if
  absent, file a core facade gap (a `cdb_conn_create_timeseries`, pattern of #194)
  before the consumer work.

- **Enclave — no facade create fn, document-model-only, needs a key provider (most
  complex).** No `cdb_conn_create_enclave`; `cdb_db_create_store_in_enclave` wires
  only the document model (others → `CDB_E_UNSUPPORTED`); enclave keys resolve via
  the DB key provider (`cdb_db_config.master_key_uri` + `key_provider`). The facade
  enclave surface (open/create/policy) is unconfirmed and almost certainly needs
  additions + key-provider plumbing. → **S4c, last**; expect a core facade gap and
  crypto/key handling.

## Decisions

- **Order: S4a vector → S4b time-series → S4c enclave**, easiest-and-supported
  first, so momentum isn't blocked on core additions, and each core gap is filed
  with a working consumer design behind it (the #194/#196 pattern).
- **Embeddings are a deterministic stub by default.** A `StubEmbedder` (hash → a
  fixed-dim unit vector) keeps tests hermetic — no network, no API key (topic-testing;
  `workflow-secrets`). A real embedding model is an optional, keyed path (`.env`),
  never exercised in tests. The ingest/search code depends on an `Embedder`
  protocol, not a specific model.
- **Provenance is mandatory.** Every embedding's `vec_insert` carries its source
  `(body store, doc_entry)` so a vector traces back to its ADR body and a moved body
  revision surfaces as stale.
- **S4b/S4c may each produce a combolite-core issue** (facade create fns) before the
  selfdoc slice — surfaced here so the core work is expected, not a surprise.

## Consequences

- S4a is pure consumer work on an already-supported lane. S4b and S4c likely pair a
  core facade addition with the consumer slice; they are gated on confirming/adding
  that surface. Each slice updates `docs/dev/plan.md` and the exercise-all-models
  invariant (ADR-0001) as it lands.

## Update (2026-12-31): S4a + S4b shipped; only S4c (enclave) remains, core-blocked (#203)

- **S4a (vector) shipped** — combolite-core #200 / ADR-0046 made `VectorSearch near:`
  accept a bound parameter (facade semantic search), and selfdoc #18 added the
  `embed`/`ingest`/`retrieve` vector lane. Prediction held: vector was the supported
  model, modulo the one `near`-param fix.
- **S4b (time-series) was BLOCKED — combolite-core#202; now SHIPPED (2026-12-31).** The
  survey's gap was real and larger than "a create fn": series creation was unreachable
  (every CMBQL series-create passed `cdb_ts_series(..., def=NULL)`, lookup-only) and the
  points read surface was missing (`Scan` lists series, `cdb_ts_range` wasn't in the query
  engine). Fixed across two core PRs — **#205/ADR-0047** (write: `cdb_conn_create_ts_store`,
  `cdb_conn_create_ts_series` with a field schema, `APPEND … VALUE` object-encode fix) and
  **#207/ADR-0048** (read: the `TimeSeries(store:, series:, from:, to:)` leaf query source,
  point `$timestamp`). Consumer lane landed here: `facade.create_ts_store`/`create_ts_series`
  (+ `ConnTsField`/`ConnTsConfig` mirrors), `ingest.ingest_cadence` (one point per ADR at its
  date), `retrieve.cadence_points` (raw `$timestamp`) and `retrieve.cadence_count` (in-engine
  count-in-range cadence); `tests/test_cadence.py` green. Deferred, not needed for cadence:
  `DOWNSAMPLE` agg-selection and TS field-value projection (count-in-range covers cadence).
- **S4c (enclave) remains BLOCKED — combolite-core#203, and larger still.** Three facade gaps:
  no key provisioning on `cdb_conn_config` (foundational, security-sensitive — the
  master key can't be supplied through `cdb_conn_open`), no `CREATE STORE … IN ENCLAVE`
  CMBQL, and no enclave-id capture.
- **Decision: S4 continues, enclave last.** **5 of 6 models** (document, relational, graph,
  vector, time-series) are now dogfooded end to end. Only S4c (enclave) remains, blocked on a
  real core facade slice (#203). The facade-reachability pattern held across every model landed
  (#194, #196, #199, #205/#207): the engine is complete; the public facade is where consumer
  access is won or lost — and #203 is the final facade gap.
