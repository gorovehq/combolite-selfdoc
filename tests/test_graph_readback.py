"""S3c tripwire: reading the $links graph back through the facade `traverse`.

The intended read path for the ``$links`` cross-reference graph is the engine
``Scan("store") | traverse(link:, dir:, min:, max:)`` operator. Through the facade
(``cdb_conn_query``) it currently returns the child ``Scan``'s seed rows instead of
the reached neighbours, with ``$depth`` unpopulated -- combolite-core#196 (selfdoc
ADR-0007). The wire/exec path works; only the CMBQL-text surface is affected.

This test asserts the *correct* behaviour and is marked ``xfail(strict=True)``: it
fails as expected on today's engine, and when core#196 is fixed (and the ``.so``
rebuilt) it ``XPASS``es, which strict-xfail turns into a failure -- a deterministic
signal to add ``retrieve.get_links`` and close S3c. The gap cannot silently reopen,
and the fix cannot silently land unnoticed (topic-deterministic-gates).
"""

from __future__ import annotations

import pytest

from combolite_selfdoc import facade, ingest
from combolite_selfdoc.parser import AdrRecord


def _adr(number: int, supersedes: tuple[int, ...] = ()) -> AdrRecord:
    return AdrRecord(
        repo="core",
        number=number,
        title=f"ADR {number}",
        status="proposed",
        date="2026-12-30",
        markdown=f"# {number}. ADR {number}\n\nbody\n",
        supersedes=supersedes,
    )


@pytest.mark.xfail(
    reason="combolite-core#196: cdb_conn_query traverse returns seed rows, not neighbours",
    strict=True,
)
def test_traverse_reads_supersedes_neighbour(conn: facade.Conn) -> None:
    """ADR 28 supersedes 24; a fwd 1-hop traverse must reach 24 at depth 1."""
    store = ingest.ensure_schema(conn)
    records = [_adr(24), _adr(28, supersedes=(24,))]
    for record in records:
        ingest.ingest_adr(conn, record)
    ingest.ingest_links(conn, records, store)

    rows = conn.query_rows(
        'SELECT number, Field("$depth") FROM Scan("adr") WHERE number == 28 '
        '| traverse(link: "supersedes", dir: "fwd", min: 1, max: 1)'
    )
    reached = {(row[0], row[1]) for row in rows}
    assert reached == {(24, 1)}
