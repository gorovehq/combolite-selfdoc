"""S4b: decision-cadence over the time-series model, through the facade.

Exercises the time-series lane end to end: create the TS store + series (typed
create -- core ADR-0047), append one point per ADR at its date, then read the
points back through the engine ``TimeSeries`` leaf source (core ADR-0048) -- both
raw (``$timestamp``) and aggregated in-engine (count-in-range, the cadence
bucket). Needs the ``.so`` built against core >= 663f05d. Assertions are
deterministic lane properties: every ADR's date becomes a point, same-day ADRs
stay distinct, a ``from``/``to`` window counts exactly the decisions inside it,
and an unparseable date is skipped.
"""

from __future__ import annotations

from combolite_selfdoc import facade, ingest, retrieve
from combolite_selfdoc.ingest import _date_to_epoch_s
from combolite_selfdoc.parser import AdrRecord


def _adr(number: int, date: str) -> AdrRecord:
    return AdrRecord(
        repo="core",
        number=number,
        title=f"ADR {number}",
        status="proposed",
        date=date,
        markdown=f"# {number}. ADR {number}\n\nBody {number}.\n",
        supersedes=(),
        references=(),
    )


def _expected_ts(rec: AdrRecord) -> int:
    base = _date_to_epoch_s(rec.date)
    assert base is not None
    return base + rec.number


def test_cadence_points_roundtrip(conn: facade.Conn) -> None:
    """Every ingested ADR becomes one point at its date-epoch + number offset."""
    ingest.ensure_cadence_schema(conn)
    records = [
        _adr(10, "2026-01-15"),
        _adr(11, "2026-01-20"),
        _adr(12, "2026-03-05"),
    ]
    written = ingest.ingest_cadence(conn, records)
    assert written == len(records)
    points = retrieve.cadence_points(conn)
    assert points == sorted(_expected_ts(r) for r in records)


def test_cadence_same_day_distinct(conn: facade.Conn) -> None:
    """Two ADRs dated the same day are two distinct points (offset by number)."""
    ingest.ensure_cadence_schema(conn)
    records = [_adr(10, "2026-01-15"), _adr(11, "2026-01-15")]
    assert ingest.ingest_cadence(conn, records) == len(records)
    points = retrieve.cadence_points(conn)
    assert len(points) == len(records)
    assert points[0] != points[1]


def test_cadence_count_in_range(conn: facade.Conn) -> None:
    """A from/to window counts exactly the decisions inside it (in-engine cadence)."""
    ingest.ensure_cadence_schema(conn)
    records = [
        _adr(10, "2026-01-15"),
        _adr(11, "2026-01-20"),
        _adr(12, "2026-03-05"),
    ]
    ingest.ingest_cadence(conn, records)
    jan = _date_to_epoch_s("2026-01-01")
    feb = _date_to_epoch_s("2026-02-01")
    apr = _date_to_epoch_s("2026-04-01")
    assert jan is not None and feb is not None and apr is not None
    # Expected counts derived from the data (not magic literals).
    n_jan = sum(1 for r in records if r.date.startswith("2026-01"))
    n_febmar = sum(1 for r in records if r.date.startswith(("2026-02", "2026-03")))
    assert retrieve.cadence_count(conn, jan, feb) == n_jan
    assert retrieve.cadence_count(conn, feb, apr) == n_febmar
    assert retrieve.cadence_count(conn, jan, apr) == len(records)


def test_cadence_skips_unparseable_date(conn: facade.Conn) -> None:
    """A record with an unparseable date is skipped, not errored."""
    ingest.ensure_cadence_schema(conn)
    records = [_adr(10, "2026-01-15"), _adr(11, "not-a-date")]
    assert ingest.ingest_cadence(conn, records) == 1
    assert len(retrieve.cadence_points(conn)) == 1
