"""Serve-lane tests (ADR-0009, access lane #3): the ``cdbs_*`` C ABI via ctypes.

Proves the serve lane end to end on a throwaway database: the KV document lane
(put / get / delete / CAS / count / keys), absence and mismatch paths, the 0.5
inspection surface (catalog + raw row scan), and handle lifecycle. Hermetic — a
temp dir per test, the lib skipped if unbuilt.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from combolite_selfdoc import serve


def test_kv_round_trip(serve_store: serve.ServeStore) -> None:
    """A value stored under a key reads back byte-exact."""
    items = {b"alpha": b"one", b"beta": b"two"}
    for k, v in items.items():
        serve_store.kv_put(k, v)
    for k, v in items.items():
        assert serve_store.kv_get(k) == v
    assert serve_store.kv_count() == len(items)


def test_kv_upsert_and_binary_keys(serve_store: serve.ServeStore) -> None:
    """A second put replaces; keys and values may hold arbitrary bytes."""
    key = b"\x00\x01\xffnon-utf8"
    serve_store.kv_put(key, b"v1")
    serve_store.kv_put(key, b"v2")
    assert serve_store.kv_get(key) == b"v2"
    assert serve_store.kv_count() == 1
    assert key in serve_store.kv_keys()


def test_kv_empty_value(serve_store: serve.ServeStore) -> None:
    """A zero-length value round-trips as empty, distinct from absent."""
    serve_store.kv_put(b"k", b"")
    assert serve_store.kv_get(b"k") == b""
    assert serve_store.kv_get(b"missing") is None


def test_kv_delete(serve_store: serve.ServeStore) -> None:
    """Delete removes an existing key and reports absence otherwise."""
    serve_store.kv_put(b"k", b"v")
    assert serve_store.kv_delete(b"k") is True
    assert serve_store.kv_get(b"k") is None
    assert serve_store.kv_delete(b"k") is False


def test_kv_cas(serve_store: serve.ServeStore) -> None:
    """CAS swaps only on an exact match of the current value."""
    serve_store.kv_put(b"k", b"old")
    assert serve_store.kv_cas(b"k", b"wrong", b"new") is False
    assert serve_store.kv_get(b"k") == b"old"
    assert serve_store.kv_cas(b"k", b"old", b"new") is True
    assert serve_store.kv_get(b"k") == b"new"


def test_kv_large_value(serve_store: serve.ServeStore) -> None:
    """A large value (probe path) reads back whole."""
    big = bytes(range(256)) * 200  # 51200 bytes, under the 64 KiB bound
    serve_store.kv_put(b"big", big)
    assert serve_store.kv_get(b"big") == big


def test_collections_lists_namespace_pool(serve_store: serve.ServeStore) -> None:
    """The namespace document pool appears as a public live collection."""
    serve_store.kv_put(b"k", b"v")  # ensure the pool has content
    cols = list(serve_store.collections())
    assert any(c.model == serve.MODEL_DOCUMENT for c in cols)
    assert all(c.store_id != 0 for c in cols)


def test_scan_rows_reads_documents(serve_store: serve.ServeStore) -> None:
    """Raw row scan over the document pool yields one row per stored key."""
    keys = {b"a": b"1", b"b": b"2"}
    for k, v in keys.items():
        serve_store.kv_put(k, v)
    pool = next(c for c in serve_store.collections() if c.model == serve.MODEL_DOCUMENT)
    rows = list(serve_store.scan_rows(pool.store_id))
    assert len(rows) == len(keys)
    for entry_id, raw in rows:
        assert entry_id != 0
        assert isinstance(raw, bytes) and len(raw) > 0


def test_scan_rows_unknown_store(serve_store: serve.ServeStore) -> None:
    """Scanning a non-existent store id fails closed (NOT_FOUND)."""
    with pytest.raises(serve.ServeError) as ei:
        list(serve_store.scan_rows(999999))
    assert ei.value.status == serve.CDBS_E_NOT_FOUND


def test_use_after_close(serve_store: serve.ServeStore) -> None:
    """A call after close is rejected, and close is idempotent."""
    serve_store.close()
    serve_store.close()  # idempotent
    with pytest.raises(serve.ServeError):
        serve_store.kv_put(b"k", b"v")


def test_persistence_across_reopen(serve_lib_available: str, tmp_path: Path) -> None:
    """Committed data is visible after closing and reopening the store."""
    base = str(tmp_path / "persist")
    with serve.ServeStore.open(base, "ns", lib_path=serve_lib_available) as s:
        s.kv_put(b"k", b"durable")
    with serve.ServeStore.open(base, "ns", lib_path=serve_lib_available) as s:
        assert s.kv_get(b"k") == b"durable"


def test_too_large_key(serve_store: serve.ServeStore) -> None:
    """An over-bound key is refused (TOO_LARGE), nothing stored."""
    with pytest.raises(serve.ServeError) as ei:
        serve_store.kv_put(b"x" * (serve.MAX_KEY_LEN + 1), b"v")
    assert ei.value.status == serve.CDBS_E_TOO_LARGE
