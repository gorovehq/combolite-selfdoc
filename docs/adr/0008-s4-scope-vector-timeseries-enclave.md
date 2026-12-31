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

## Update (2026-12-31): S4 COMPLETE — all six models (S4a vector + S4b time-series + S4c enclave) shipped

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
- **S4c (enclave) was BLOCKED — combolite-core#203; now SHIPPED (2026-12-31).** The three gaps
  (no key provisioning on `cdb_conn_config`, no store-in-enclave path, no enclave-id capture) were
  fixed in core **#208 / ADR-0049** — `master_key_uri` on the config + three typed facade
  primitives (`cdb_conn_create_enclave` returning the id, `_open_enclave`, `_create_enclave_store`,
  document only), **security-audited** (independent appsec: APPROVE, no High/Critical; F2 fixed with
  an `env://`-only key-scheme allow-list; F1 engine wipe-on-open-failure → core #209). Consumer lane
  landed here: `facade.Conn(master_key_uri=…)` + `create_enclave`/`open_enclave`/
  `create_enclave_store`; `ingest.ensure_embargo_schema` + `ingest.ingest_embargoed` (encrypted
  `{repo, number, markdown}` bodies, enclave id persisted in a plaintext meta table for reopen);
  `retrieve.open_embargo` + `retrieve.get_embargoed`. `tests/test_enclave_lane.py` proves the
  encryption-at-rest property (read without the enclave open → `CDB_E_SECURITY`) + the no-key /
  non-env-scheme rejections.
- **Decision: S4 COMPLETE.** **All 6 of 6 models** (document, relational, graph, vector,
  time-series, enclave) are dogfooded end to end — the milestone. The facade-reachability pattern
  held across every model landed (#194, #196, #199, #205/#207, #208): the engine was complete; the
  public facade was where consumer access was won or lost — and every gap is now closed.
