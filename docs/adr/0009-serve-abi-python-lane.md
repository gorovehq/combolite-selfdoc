# 9. Serve-ABI Python lane (access lane #3) — foundation: KV + inspection

## Status

Proposed — 2026-12-31

## Context

S4 completed the **core-facade lane**: all six data models authored and read through
`cdb_conn_*` (CMBQL) via `combolite_selfdoc/facade.py`. The plan's **S5** opens the
remaining access lanes (ADR-0001), the first being **lane #3 — the serve ABI per
model** (the JEV-stack Python lane).

combolite-serve is the async serving layer above the engine. This session shipped its
per-model C ABI (`cdbs_*`, serve ADR-0017→0023, ABI 0.6→0.11): a thin, opaque,
versioned port — KV, graph, vector, time-series, relational, enclave, plus a 0.5
read-only inspection surface. It ships as `libcdbs_abi.so` (SHARED, links the engine
statically), so a consumer loads **one** library and calls `cdbs_*` directly.

The serve ABI is materially simpler to bind than the core facade: no CMBQL to render,
and no host-environment vtable to wire — `cdbs_store_open` sets up the host
environment internally. The Python side only declares the `cdbs_*` signatures.

## Decision

Add `combolite_selfdoc/serve.py`: a ctypes binding to the serve C ABI, as the second
sanctioned access lane. This **foundation slice** binds:

- **Store lifecycle** — `ServeStore.open` / `open_keyed` (master key for the enclave
  lane) / `close`, usable as a context manager.
- **KV document lane** — `kv_put` / `kv_get` / `kv_delete` / `kv_cas` / `kv_count` /
  `kv_keys`, with Pythonic return conventions: a missing `kv_get` returns `None`; a
  `kv_cas` that is absent **or** mismatched (`CDBS_E_NOT_FOUND` / `CDBS_E_AGAIN`)
  returns `False`; `kv_delete` returns whether a value existed.
- **0.5 inspection** — `collections()` (catalog enumeration → `Collection` records,
  public live stores only) and `scan_rows(store_id)` (raw canonical row bytes).

Design mirrors `facade.py`: a hand-kept struct mirror of `cdbs_collection` (the serve
ABI has no size-probe helper), a per-resolved-path library cache (no module `global`),
and a `_find_serve_library` resolver (`$CDBS_SERVE_LIB`, then the serve submodule's
`build-*` outputs). `_buf` wraps bytes as a **non-NULL** `uint8_t[]` even when empty,
matching the ABI contract that a zero-length value/expected is passed non-NULL.

Later S5 slices extend `serve.py` per model (graph, vector, time-series, relational,
enclave) and add the remaining lanes (#1 studio `binding.py`, #4 direct C harness).

## Consequences

- selfdoc now has **two** native access lanes over the same engine — the core facade
  (`libcombolite.so`, CMBQL) and the serve ABI (`libcdbs_abi.so`, `cdbs_*`). Each
  exercises a different consumer surface, strengthening the dogfood harness.
- A **new build dependency**: the serve lane needs `libcdbs_abi.so`
  (`cd combolite-serve && cmake -S . -B build-plain && cmake --build build-plain
  --target cdbs_abi`). The suite **skips** the serve tests when it is absent (like the
  core lane), so the gate never hard-fails on an unbuilt lib.
- The serve ABI is **synchronous** (lock-held) at the C level; an `asyncio` wrapper
  (the async DataStorePort of serve ADR-0009) can layer over `ServeStore` later.
- `tests/test_serve_lane.py` (12) proves the lane end to end: KV round-trip, upsert,
  binary/empty values, delete, CAS (match/mismatch/absent), a large value (probe
  path), catalog + raw row scan, unknown-store fail-closed, use-after-close, and
  persistence across reopen. ruff (+D) / mypy-strict / pytest green; full suite 64.

## Update — S5.2: relational lane (2026-12-31)

Extended `serve.py` with the relational model over the serve ABI 0.9
(`cdbs_table_create` / `cdbs_table_insert`):

- `Column` (name + `VAL_*` type + not-null) and `Table` (store id + column →
  field-id map) dataclasses; `VAL_*` value-type constants; struct mirrors
  `_Column` / `_Value` / `_FieldValue`.
- `ServeStore.create_table(name, columns) -> Table` — the field ids are
  catalog-assigned, so create returns them for inserts.
- `ServeStore.table_insert(table_store, {field_id: value}) -> entry_id` — field
  order is irrelevant (the ABI sorts by id); values are typed from their Python
  type via `_set_value` (None/bool/int/float/str/bytes, with `bool` matched before
  `int`). String/binary buffers are kept alive across the call.
- Read-back reuses the 0.5 `scan_rows`.

`tests/test_serve_relational.py` (7): field-id assignment, insert + scan-back
(including a reversed-field-order row), catalog model check, and fail-closed paths
(unknown table, wrong-type value, not-null omitted, bad column type). ruff (+D) /
mypy-strict / pytest green; full suite 71. Next per-model slices: graph, vector,
time-series, enclave.

## Update — S5.3: graph / link lane (2026-12-31)

Extended `serve.py` with the graph model over the serve ABI 0.6 (`cdbs_link_*`):

- `LINK_OUT` / `LINK_IN`, `LINK_CARD_*`, `LINK_ON_DELETE_*` constants; the `_Link`
  struct mirror and the public `Link` edge record (`_link_from` converts).
- `define_link_type(name, *, cardinality=N_M, enforced=False, on_delete=TOMBSTONE)`,
  `find_link_type(name) -> id | None`, and idempotent `ensure_link_type`.
- `link_add(type, src_store, src_entry, tgt_store, tgt_entry, *, weight=0.0)` —
  returns False on a duplicate live edge (`CDBS_E_EXISTS`); `link_remove(...)` —
  returns False if absent (`CDBS_E_NOT_FOUND`).
- `links(entry_store, entry_id, direction, link_type)` (one entry's edges, paged via
  the `after` cursor) and `scan_links()` (every live edge, all types).

`tests/test_serve_graph.py` (7): define/find, idempotent ensure, add + OUT/IN
enumeration with weight, duplicate → False, remove (+ second remove False), full
scan across types, and an enforced-1:1 type refusing a second edge. ruff (+D) /
mypy-strict / pytest green; full suite 78. Next per-model slices: vector,
time-series, enclave.

## Update — S5.4: vector lane (2026-12-31)

Extended `serve.py` with the vector model over the serve ABI 0.7 + 0.10
(`cdbs_vec_*`):

- `VEC_ELEM_*` (f32/f16/bf16/i8), `VEC_MEASURE_*`, and the vector bounds; the
  `_VecHit` struct mirror and the public `VecHit` record (`_hit_from` converts).
- `create_vector(name, dims, model, model_version, *, measure=COSINE)` (f32) and
  `create_vector_typed(..., elem, ...)` — the embedding model + version are required.
- `vec_insert(store, list[float])` / `vec_search(store, query, k) -> [VecHit]` on the
  f32 path; `vec_insert_raw(store, bytes, dims)` / `vec_search_raw(store, bytes, dims,
  k)` on the typed path.
- The register split grew past the statement cap, so the vector signatures live in a
  `_register_vec` helper called from `_register` (a deterministic lint gate drove the
  refactor, not a suppression).

`tests/test_serve_vector.py` (7): f32 create/insert/kNN with correct ordering,
k bounded by vectors present, catalog model check, a typed-i8 raw round-trip, and
fail-closed paths (unknown store, dims mismatch, zero k). ruff (+D) / mypy-strict /
pytest green; full suite 85. Next per-model slices: time-series, enclave.

## Update — S5.5: time-series lane (2026-12-31)

Extended `serve.py` with the time-series model over the serve ABI 0.8 (`cdbs_ts_*`),
registered via a `_register_ts` helper:

- `TS_*` precision constants and `MAX_TS_BATCH`.
- `create_timeseries(name)`, `ts_series(store, name, *, precision=SECONDS,
  create=True) -> (series_id, created)`.
- `ts_append(store, series, [(ts, value), ...])` — atomic; splits the points into the
  parallel `int64[]` / `double[]` the ABI takes.
- `ts_range(store, series, from_ts, to_ts, *, batch=1024)` — a generator over the
  half-open `[from, to)` range, oldest first, **auto-paged** on the ABI's `next`
  continuation timestamp (stops when `next` reaches `to` or stops advancing).

`tests/test_serve_timeseries.py` (7): idempotent series lookup, append + range
round-trip, half-open upper-bound exclusion, paging with a batch smaller than the
data, catalog model check, and fail-closed paths (absent series with `create=False`,
unknown store). ruff (+D) / mypy-strict / pytest green; full suite 92. Next per-model
slice: enclave.

## Update — S5.6: enclave lane (2026-12-31) — serve lane complete

Extended `serve.py` with the enclave model over the serve ABI 0.11 (`cdbs_enclave_*`),
registered via `_register_enclave` — the **last** of the six data models:

- `MAX_KEYREF_LEN`; `enclave_create(key_ref) -> id`, `enclave_open(id)`,
  `enclave_create_doc_store(name, enclave_id) -> store`, `enclave_doc_put(store,
  body) -> entry`, `enclave_doc_get(store, entry) -> bytes` (size-probe then sized
  read, like `kv_get`).
- The enclave lane requires a **master-keyed** store — `open_keyed` (bound in S5.1).
  Keys are `env://VAR` references (the built-in hex key provider), never inline keys
  (master §5 / `workflow-secrets`). Without a master key every enclave call fails
  `CDBS_E_SECURITY`.
- `enclave_doc_put` passes the body bytes straight through; serve wraps them in the
  canonical `{1: binary}` value the engine's doc insert requires.

`tests/test_serve_enclave.py` (6): keyed round-trip, the **confidentiality boundary**
(a public row scan of an enclave store → `CDBS_E_SECURITY`; the enclave store absent
from the public catalog), no-master-key → `SECURITY`, an over-long key reference →
`TOO_LARGE`, and an unknown entry → `NOT_FOUND`. ruff (+D) / mypy-strict / pytest
green; full suite 98.

**The serve-ABI Python lane now covers all six ADR-0002 models** — document (S5.1),
relational (S5.2), graph (S5.3), vector (S5.4), time-series (S5.5), enclave (S5.6) —
plus the 0.5 inspection surface. Next (plan S5): the remaining access lanes — #1 the
studio `binding.py` harness and #4 the direct C functional-test harness.
