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
