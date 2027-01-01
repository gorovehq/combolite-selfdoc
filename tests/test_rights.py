"""ADR-0022 slice 1: developers table + authored / can_read access-rights edges.

Flat multi-rights (no organization entity). Proves the developers relational lane
and the two ``$links`` edge types (``authored`` / ``can_read``) round-trip through
the facade, that the edge types stay distinct, and that a grant to a developer or
ADR not in the store is rejected (ADR-0022 fail-closed cardinality).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from combolite_selfdoc import facade, ingest, retrieve
from combolite_selfdoc.cmbql import lit_int, quote_str

_ADR_DIR = Path(__file__).resolve().parents[1] / "docs" / "adr"
_REPO = "selfdoc"
_ALICE = ingest.Developer(dev_id="alice", name="Alice A", handle="alice-h")
_BOB = ingest.Developer(dev_id="bob", name="Bob B", handle="bob-h")


def _granted(conn: facade.Conn, dev_id: str, link_type: str) -> list[tuple[str, int]]:
    """ADRs one ``link_type`` hop out of ``dev_id`` (traverse the developer node fwd)."""
    dev_entry = ingest._dev_entry_map(conn)[dev_id]
    entry_to_key = {e: k for k, e in ingest._spine_entry_map(conn).items()}
    rows = conn.query_rows(
        'SELECT Field("$entry_id") '
        f"FROM Scan({quote_str(ingest.DEV_STORE)}) "
        f'WHERE Field("$entry_id") == {lit_int(dev_entry)} '
        f'| traverse(link: {quote_str(link_type)}, dir: "fwd", min: 1, max: 1)'
    )
    out = [entry_to_key[r[0]] for r in rows if isinstance(r[0], int) and r[0] in entry_to_key]
    return sorted(out)


def _seed(conn: facade.Conn) -> tuple[int, int]:
    """Ingest the corpus + a developers table; return ``(spine_store, dev_store)``."""
    spine_store = ingest.ensure_schema(conn)
    ingest.ingest_dir(conn, _ADR_DIR, _REPO)
    dev_store = ingest.ensure_dev_schema(conn)
    return spine_store, dev_store


def test_developers_round_trip(conn: facade.Conn) -> None:
    """Developer rows round-trip with handle (not email) and display name."""
    _seed(conn)
    ingest.ingest_developer(conn, _ALICE)
    ingest.ingest_developer(conn, _BOB)
    rows = conn.query_rows(
        f"SELECT dev_id, name, handle FROM Scan({quote_str(ingest.DEV_STORE)})"
    )
    got = sorted((r[0], r[1], r[2]) for r in rows)
    assert got == [("alice", "Alice A", "alice-h"), ("bob", "Bob B", "bob-h")]


def test_authored_and_can_read_edges_are_distinct(conn: facade.Conn) -> None:
    """authored and can_read are separate edge types out of the same developer."""
    first, second = 1, 2
    spine_store, dev_store = _seed(conn)
    ingest.ingest_developer(conn, _ALICE)
    ingest.link_authored(conn, "alice", _REPO, first, spine_store=spine_store, dev_store=dev_store)
    ingest.link_can_read(conn, "alice", _REPO, second, spine_store=spine_store, dev_store=dev_store)
    assert _granted(conn, "alice", ingest.AUTHORED_TYPE) == [(_REPO, first)]
    assert _granted(conn, "alice", ingest.CAN_READ_TYPE) == [(_REPO, second)]


def test_authored_many_to_many(conn: facade.Conn) -> None:
    """A developer may author many ADRs; an ADR may have many authors."""
    first, second = 1, 2
    spine_store, dev_store = _seed(conn)
    ingest.ingest_developer(conn, _ALICE)
    ingest.ingest_developer(conn, _BOB)
    ingest.link_authored(conn, "alice", _REPO, first, spine_store=spine_store, dev_store=dev_store)
    ingest.link_authored(conn, "alice", _REPO, second, spine_store=spine_store, dev_store=dev_store)
    ingest.link_authored(conn, "bob", _REPO, first, spine_store=spine_store, dev_store=dev_store)
    assert _granted(conn, "alice", ingest.AUTHORED_TYPE) == [(_REPO, first), (_REPO, second)]
    assert _granted(conn, "bob", ingest.AUTHORED_TYPE) == [(_REPO, first)]


def test_grant_to_unknown_developer_rejected(conn: facade.Conn) -> None:
    """Fail-closed: an edge from a developer not in the store raises GrantError."""
    first = 1
    spine_store, dev_store = _seed(conn)
    with pytest.raises(ingest.GrantError):
        ingest.link_authored(
            conn, "ghost", _REPO, first, spine_store=spine_store, dev_store=dev_store
        )


def test_grant_to_unknown_adr_rejected(conn: facade.Conn) -> None:
    """Fail-closed: an edge to an ADR not in the store raises GrantError."""
    missing = 9999
    spine_store, dev_store = _seed(conn)
    ingest.ingest_developer(conn, _ALICE)
    with pytest.raises(ingest.GrantError):
        ingest.link_can_read(
            conn, "alice", _REPO, missing, spine_store=spine_store, dev_store=dev_store
        )


def test_accessors_round_trip(conn: facade.Conn) -> None:
    """Slice-3 accessors read authorship + read-grants back in both directions."""
    first, second = 1, 2
    spine_store, dev_store = _seed(conn)
    ingest.ingest_developer(conn, _ALICE)
    ingest.ingest_developer(conn, _BOB)
    ingest.link_authored(conn, "alice", _REPO, first, spine_store=spine_store, dev_store=dev_store)
    ingest.link_authored(conn, "alice", _REPO, second, spine_store=spine_store, dev_store=dev_store)
    ingest.link_authored(conn, "bob", _REPO, first, spine_store=spine_store, dev_store=dev_store)
    ingest.link_can_read(conn, "alice", _REPO, second, spine_store=spine_store, dev_store=dev_store)
    assert [m.number for m in retrieve.authored_by(conn, "alice")] == [first, second]
    assert [m.number for m in retrieve.authored_by(conn, "bob")] == [first]
    assert [m.number for m in retrieve.can_read(conn, "alice")] == [second]
    # Reverse: who authored / may read an ADR (full Developer round-trips).
    assert retrieve.authors_of(conn, _REPO, first) == [_ALICE, _BOB]
    assert retrieve.readers_of(conn, _REPO, second) == [_ALICE]


def test_accessors_absent_return_empty(conn: facade.Conn) -> None:
    """An absent developer or ADR yields an empty list, not an error."""
    missing = 9999
    _seed(conn)
    assert retrieve.authored_by(conn, "ghost") == []
    assert retrieve.can_read(conn, "ghost") == []
    assert retrieve.authors_of(conn, _REPO, missing) == []
    assert retrieve.readers_of(conn, _REPO, missing) == []
