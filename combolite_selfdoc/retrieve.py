"""Read ADRs back from the combolite store through the facade (S3a, #6).

The read companion to :mod:`ingest`. The relational ``adr`` **spine** (the
addressable metadata, keyed ``(repo, number)``) projects cleanly through the
facade, so this module recovers ADR metadata and the spine-to-body pointer
(``doc_entry``) today.

Recovering the full markdown **body** from the ``adr_bodies`` document store is
*not* wired here yet: a document body written through the facade is currently
not retrievable by ``Field()`` projection (combolite-core#188 — the write-only
round-trip). The body lane is pending that fix (preferred facade lane #2) or the
serve ABI 0.5 read surface (lane #3, combolite-serve ADR-0015/0016, which can
read a document row as its raw object). See combolite-selfdoc#6 / #8.
"""

from __future__ import annotations

from dataclasses import dataclass

from .cmbql import lit_int, quote_str
from .facade import Conn, Row
from .ingest import SPINE_STORE


@dataclass(frozen=True)
class AdrMeta:
    """An ADR's addressable spine metadata (no body).

    ``doc_entry`` is the engine entry id of the body in the ``adr_bodies``
    document store, for the body lane once combolite-core#188 lands.
    """

    repo: str
    number: int
    title: str
    status: str
    date: str
    doc_entry: int


def _row_to_meta(row: Row) -> AdrMeta:
    """Build an :class:`AdrMeta` from a spine ``SELECT`` row (6 columns)."""
    return AdrMeta(
        repo=str(row[0]),
        number=int(row[1]),  # type: ignore[call-overload]
        title=str(row[2]),
        status=str(row[3]),
        date=str(row[4]),
        doc_entry=int(row[5]),  # type: ignore[call-overload]
    )


def _spine_rows(conn: Conn) -> list[Row]:
    """All spine rows as ``[repo, number, title, status, date, doc_entry]``."""
    return conn.query_rows(
        "SELECT repo, number, title, status, date, doc_entry "
        f"FROM Scan({quote_str(SPINE_STORE)})"
    )


def get_meta(conn: Conn, repo: str, number: int) -> AdrMeta | None:
    """Recover one ADR's spine metadata by ``(repo, number)``; ``None`` if absent.

    The spine is filtered by ``number`` in CMBQL (a single-column ``WHERE`` is the
    proven facade primitive), then by ``repo`` in Python (the spine key is
    ``(repo, number)``), so a number shared across repos resolves unambiguously.
    """
    rows = conn.query_rows(
        "SELECT repo, number, title, status, date, doc_entry "
        f"FROM Scan({quote_str(SPINE_STORE)}) WHERE number == {lit_int(number)}"
    )
    for row in rows:
        meta = _row_to_meta(row)
        if meta.repo == repo:
            return meta
    return None


def list_adrs(conn: Conn, repo: str | None = None) -> list[AdrMeta]:
    """List ADR metadata ordered by ``(repo, number)``.

    With ``repo`` given, only that repository's ADRs; otherwise every ADR in the
    store.
    """
    metas = [_row_to_meta(row) for row in _spine_rows(conn)]
    if repo is not None:
        metas = [m for m in metas if m.repo == repo]
    metas.sort(key=lambda m: (m.repo, m.number))
    return metas
