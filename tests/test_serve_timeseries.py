"""Serve-lane time-series tests (ADR-0009 S5.5): cdbs_ts_* create/series/append/range.

Proves the time-series lane over the serve C ABI: create a store and a named series,
append points, read a half-open range (oldest first, auto-paged), catalog model check,
and the fail-closed paths. Hermetic; the lib is skipped if unbuilt.
"""

from __future__ import annotations

import pytest

from combolite_selfdoc import serve


def _series(store: serve.ServeStore) -> tuple[int, int]:
    """Create a ts store and a 'temp' series; return (ts_store, series_id)."""
    ts = store.create_timeseries("metrics")
    sid, created = store.ts_series(ts, "temp", precision=serve.TS_SECONDS)
    assert created is True
    return ts, sid


def test_series_lookup_idempotent(serve_store: serve.ServeStore) -> None:
    """A second ts_series on the same name finds it (created False), same id."""
    ts, sid = _series(serve_store)
    sid2, created2 = serve_store.ts_series(ts, "temp")
    assert sid2 == sid
    assert created2 is False


def test_append_and_range(serve_store: serve.ServeStore) -> None:
    """Appended points read back oldest-first within a half-open range."""
    ts, sid = _series(serve_store)
    points = [(10, 1.5), (20, 2.5), (30, 3.5)]
    serve_store.ts_append(ts, sid, points)
    got = list(serve_store.ts_range(ts, sid, 10, 31))
    assert got == points


def test_range_is_half_open(serve_store: serve.ServeStore) -> None:
    """from <= ts < to: the upper bound is excluded."""
    ts, sid = _series(serve_store)
    serve_store.ts_append(ts, sid, [(10, 1.0), (20, 2.0), (30, 3.0)])
    got = list(serve_store.ts_range(ts, sid, 10, 30))
    assert [t for t, _ in got] == [10, 20]


def test_range_paging(serve_store: serve.ServeStore) -> None:
    """A batch smaller than the data still returns every point via paging."""
    ts, sid = _series(serve_store)
    points = [(i, float(i)) for i in range(1, 11)]
    serve_store.ts_append(ts, sid, points)
    got = list(serve_store.ts_range(ts, sid, 1, 11, batch=3))
    assert got == points


def test_timeseries_in_catalog(serve_store: serve.ServeStore) -> None:
    """The ts store appears as a time-series collection."""
    ts, _sid = _series(serve_store)
    cols = {c.store_id: c for c in serve_store.collections()}
    assert cols[ts].model == serve.MODEL_TIME_SERIES
    assert cols[ts].name == "metrics"


def test_series_no_create_missing(serve_store: serve.ServeStore) -> None:
    """Looking up an absent series with create=False fails closed (NOT_FOUND)."""
    ts = serve_store.create_timeseries("m2")
    with pytest.raises(serve.ServeError) as ei:
        serve_store.ts_series(ts, "ghost", create=False)
    assert ei.value.status == serve.CDBS_E_NOT_FOUND


def test_append_unknown_store(serve_store: serve.ServeStore) -> None:
    """Appending to a non-existent store fails closed (NOT_FOUND)."""
    with pytest.raises(serve.ServeError) as ei:
        serve_store.ts_append(999999, 1, [(1, 1.0)])
    assert ei.value.status == serve.CDBS_E_NOT_FOUND
