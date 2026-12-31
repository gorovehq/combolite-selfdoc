"""Serve-lane relational tests (ADR-0009 S5.2): cdbs_table_create / _insert.

Proves the relational lane over the serve C ABI: create a typed table (catalog-
assigned field ids), insert typed rows (field order independent), read them back via
the 0.5 row scan, and the fail-closed paths. Hermetic; the lib is skipped if unbuilt.
"""

from __future__ import annotations

import pytest

from combolite_selfdoc import serve


def _users_table(store: serve.ServeStore) -> serve.Table:
    """Create a ``users(id INT not-null, name STRING, score F64)`` table."""
    return store.create_table(
        "users",
        [
            serve.Column("id", serve.VAL_INT, not_null=True),
            serve.Column("name", serve.VAL_STRING),
            serve.Column("score", serve.VAL_F64),
        ],
    )


def test_create_returns_field_ids(serve_store: serve.ServeStore) -> None:
    """Create yields a store id and a distinct field id per column."""
    t = _users_table(serve_store)
    assert t.store_id != 0
    assert set(t.field_ids) == {"id", "name", "score"}
    assert all(fid != 0 for fid in t.field_ids.values())
    assert len(set(t.field_ids.values())) == len(t.field_ids)


def test_insert_and_scan_back(serve_store: serve.ServeStore) -> None:
    """Rows inserted (one reversed-order) read back, one scan row each."""
    t = _users_table(serve_store)
    fid = t.field_ids
    rows = [
        {fid["id"]: 1, fid["name"]: "alice", fid["score"]: 9.5},
        {fid["score"]: 8.0, fid["name"]: "bob", fid["id"]: 2},  # reversed field order
    ]
    for r in rows:
        assert serve_store.table_insert(t.store_id, r) != 0
    scanned = list(serve_store.scan_rows(t.store_id))
    assert len(scanned) == len(rows)
    for _entry, raw in scanned:
        assert len(raw) > 0


def test_table_in_catalog(serve_store: serve.ServeStore) -> None:
    """The created table appears as a relational collection."""
    t = _users_table(serve_store)
    cols = {c.store_id: c for c in serve_store.collections()}
    assert t.store_id in cols
    assert cols[t.store_id].model == serve.MODEL_RELATIONAL
    assert cols[t.store_id].name == "users"


def test_insert_unknown_table(serve_store: serve.ServeStore) -> None:
    """Insert into a non-existent table fails closed (NOT_FOUND)."""
    with pytest.raises(serve.ServeError) as ei:
        serve_store.table_insert(999999, {1: 1})
    assert ei.value.status == serve.CDBS_E_NOT_FOUND


def test_insert_wrong_type(serve_store: serve.ServeStore) -> None:
    """A value of the wrong type for a column is rejected (INVALID_ARG)."""
    t = _users_table(serve_store)
    with pytest.raises(serve.ServeError) as ei:
        serve_store.table_insert(t.store_id, {t.field_ids["id"]: "not-an-int"})
    assert ei.value.status == serve.CDBS_E_INVALID_ARG


def test_insert_not_null_omitted(serve_store: serve.ServeStore) -> None:
    """Omitting a not-null column is rejected (INVALID_ARG)."""
    t = _users_table(serve_store)
    with pytest.raises(serve.ServeError) as ei:
        serve_store.table_insert(t.store_id, {t.field_ids["name"]: "no-id"})
    assert ei.value.status == serve.CDBS_E_INVALID_ARG


def test_create_bad_column_type(serve_store: serve.ServeStore) -> None:
    """An unknown column type is rejected at create (INVALID_ARG)."""
    with pytest.raises(serve.ServeError) as ei:
        serve_store.create_table("bad", [serve.Column("c", 99)])
    assert ei.value.status == serve.CDBS_E_INVALID_ARG
