"""Serve-lane vector tests (ADR-0009 S5.4): cdbs_vec_* create / insert / search.

Proves the vector lane over the serve C ABI: an f32 store (create / insert / kNN
search with correct ordering), a typed (i8) store via the raw element paths, catalog
model check, and the fail-closed paths. Hermetic; the lib is skipped if unbuilt.
"""

from __future__ import annotations

import struct

import pytest

from combolite_selfdoc import serve


def _f32_store(store: serve.ServeStore, dims: int = 3) -> int:
    """Create a cosine f32 vector store with a required model tag."""
    return store.create_vector("emb", dims, "test-model", "v1")


def test_create_insert_search_order(serve_store: serve.ServeStore) -> None:
    """kNN returns the aligned vector first, then the diagonal."""
    vs = _f32_store(serve_store)
    e_x = serve_store.vec_insert(vs, [1.0, 0.0, 0.0])
    e_y = serve_store.vec_insert(vs, [0.0, 1.0, 0.0])
    e_d = serve_store.vec_insert(vs, [1.0, 1.0, 0.0])
    hits = serve_store.vec_search(vs, [1.0, 0.0, 0.0], 2)
    assert [h.entry for h in hits] == [e_x, e_d]
    assert e_y not in {h.entry for h in hits}
    assert hits[0].distance <= hits[1].distance


def test_search_k_bounds_result(serve_store: serve.ServeStore) -> None:
    """A search returns at most as many hits as vectors present."""
    vs = _f32_store(serve_store)
    inserted = [serve_store.vec_insert(vs, [float(i), 0.0, 0.0]) for i in (1, 2)]
    hits = serve_store.vec_search(vs, [1.0, 0.0, 0.0], serve.MAX_VEC_K)
    assert len(hits) == len(inserted)


def test_vector_in_catalog(serve_store: serve.ServeStore) -> None:
    """The vector store appears as a vector collection."""
    vs = _f32_store(serve_store)
    cols = {c.store_id: c for c in serve_store.collections()}
    assert cols[vs].model == serve.MODEL_VECTOR
    assert cols[vs].name == "emb"


def test_typed_i8_raw_round_trip(serve_store: serve.ServeStore) -> None:
    """A typed i8 store inserts and searches via the raw element paths."""
    dims = 3
    vs = serve_store.create_vector_typed(
        "emb8", dims, serve.VEC_ELEM_I8, "test-model", "v1"
    )
    near = struct.pack("3b", 100, 0, 0)
    far = struct.pack("3b", 0, 100, 0)
    e_near = serve_store.vec_insert_raw(vs, near, dims)
    serve_store.vec_insert_raw(vs, far, dims)
    hits = serve_store.vec_search_raw(vs, near, dims, 1)
    assert hits[0].entry == e_near


def test_search_unknown_store(serve_store: serve.ServeStore) -> None:
    """Searching a non-existent store fails closed (NOT_FOUND)."""
    with pytest.raises(serve.ServeError) as ei:
        serve_store.vec_search(999999, [1.0, 0.0, 0.0], 1)
    assert ei.value.status == serve.CDBS_E_NOT_FOUND


def test_insert_dims_mismatch(serve_store: serve.ServeStore) -> None:
    """Inserting a wrong-length vector is rejected (INVALID_ARG)."""
    vs = _f32_store(serve_store, dims=3)
    with pytest.raises(serve.ServeError) as ei:
        serve_store.vec_insert(vs, [1.0, 0.0])  # only 2 of 3 dims
    assert ei.value.status == serve.CDBS_E_INVALID_ARG


def test_search_zero_k(serve_store: serve.ServeStore) -> None:
    """A k of zero is rejected (INVALID_ARG)."""
    vs = _f32_store(serve_store)
    serve_store.vec_insert(vs, [1.0, 0.0, 0.0])
    with pytest.raises(serve.ServeError) as ei:
        serve_store.vec_search(vs, [1.0, 0.0, 0.0], 0)
    assert ei.value.status == serve.CDBS_E_INVALID_ARG
