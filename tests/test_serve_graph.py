"""Serve-lane graph tests (ADR-0009 S5.3): cdbs_link_* define / add / list / scan.

Proves the graph lane over the serve C ABI: define a link type, add directed edges
between real table rows, enumerate them by direction and by full scan, and the
fail-closed paths. Hermetic; the lib is skipped if unbuilt.
"""

from __future__ import annotations

import pytest

from combolite_selfdoc import serve


def _two_rows(store: serve.ServeStore) -> tuple[serve.Table, int, int]:
    """Create a 1-column table and two rows; return (table, e1, e2)."""
    t = store.create_table("node", [serve.Column("n", serve.VAL_INT, not_null=True)])
    e1 = store.table_insert(t.store_id, {t.field_ids["n"]: 1})
    e2 = store.table_insert(t.store_id, {t.field_ids["n"]: 2})
    return t, e1, e2


def test_define_and_find_type(serve_store: serve.ServeStore) -> None:
    """A defined type is found by name; an undefined one is not."""
    tid = serve_store.define_link_type("cites")
    assert tid != 0
    assert serve_store.find_link_type("cites") == tid
    assert serve_store.find_link_type("nope") is None


def test_ensure_type_idempotent(serve_store: serve.ServeStore) -> None:
    """ensure_link_type returns the same id on repeat."""
    a = serve_store.ensure_link_type("rel")
    b = serve_store.ensure_link_type("rel")
    assert a == b


def test_add_list_out_and_in(serve_store: serve.ServeStore) -> None:
    """An added edge shows under the source's OUT and the target's IN."""
    t, e1, e2 = _two_rows(serve_store)
    st = t.store_id
    tid = serve_store.define_link_type("cites")
    assert serve_store.link_add(tid, st, e1, st, e2, weight=1.5) is True

    out = list(serve_store.links(st, e1, serve.LINK_OUT, tid))
    assert len(out) == 1
    assert (out[0].src_entry, out[0].tgt_entry) == (e1, e2)
    assert out[0].weight == pytest.approx(1.5)

    inc = list(serve_store.links(st, e2, serve.LINK_IN, tid))
    assert len(inc) == 1
    assert inc[0].src_entry == e1


def test_add_duplicate_returns_false(serve_store: serve.ServeStore) -> None:
    """Re-adding the same live edge returns False (CDBS_E_EXISTS)."""
    t, e1, e2 = _two_rows(serve_store)
    st = t.store_id
    tid = serve_store.define_link_type("cites")
    assert serve_store.link_add(tid, st, e1, st, e2) is True
    assert serve_store.link_add(tid, st, e1, st, e2) is False


def test_remove_edge(serve_store: serve.ServeStore) -> None:
    """Remove drops the edge; a second remove returns False."""
    t, e1, e2 = _two_rows(serve_store)
    st = t.store_id
    tid = serve_store.define_link_type("cites")
    serve_store.link_add(tid, st, e1, st, e2)
    assert serve_store.link_remove(tid, st, e1, st, e2) is True
    assert serve_store.link_remove(tid, st, e1, st, e2) is False
    assert list(serve_store.links(st, e1, serve.LINK_OUT, tid)) == []


def test_scan_links_all(serve_store: serve.ServeStore) -> None:
    """scan_links enumerates every live edge across types."""
    t, e1, e2 = _two_rows(serve_store)
    st = t.store_id
    cites = serve_store.define_link_type("cites")
    refs = serve_store.define_link_type("refs")
    serve_store.link_add(cites, st, e1, st, e2)
    serve_store.link_add(refs, st, e2, st, e1)
    expected = {(e1, e2), (e2, e1)}
    edges = list(serve_store.scan_links())
    assert {(e.src_entry, e.tgt_entry) for e in edges} == expected
    assert len(edges) == len(expected)


def test_enforced_cardinality_refuses_second(serve_store: serve.ServeStore) -> None:
    """An enforced 1:1 type refuses a second edge from the same source."""
    t, e1, e2 = _two_rows(serve_store)
    st = t.store_id
    e3 = serve_store.table_insert(st, {t.field_ids["n"]: 3})
    tid = serve_store.define_link_type("one", cardinality=serve.LINK_CARD_1_1, enforced=True)
    assert serve_store.link_add(tid, st, e1, st, e2) is True
    with pytest.raises(serve.ServeError):
        serve_store.link_add(tid, st, e1, st, e3)
