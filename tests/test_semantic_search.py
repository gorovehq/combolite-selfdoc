"""S4a: semantic ADR search over the vector model, through the facade.

Exercises the vector lane end to end: create the collection, embed each ADR
(deterministic StubEmbedder), vec_insert, then VectorSearch with the query
embedding bound as a parameter (combolite-core ADR-0046 / #199), mapping each hit
back to its ADR via the ingest map (selfdoc ADR-0008). Needs the `.so` built
against core >= a7e94c6. A hash stub carries no real semantic similarity, so the
assertions are deterministic lane properties: an ADR's own text retrieves that ADR
as the nearest hit (an exact vector match), results are nearest-first and bounded
by k, and each hit resolves to the right ADR metadata.
"""

from __future__ import annotations

import pytest

from combolite_selfdoc import facade, ingest, retrieve
from combolite_selfdoc.embed import StubEmbedder
from combolite_selfdoc.parser import AdrRecord


def _adr(number: int) -> AdrRecord:
    return AdrRecord(
        repo="core",
        number=number,
        title=f"ADR {number} about topic {number}",
        status="proposed",
        date="2026-12-30",
        markdown=f"# {number}. ADR {number}\n\nThis decision concerns subject {number}.\n",
        supersedes=(),
        references=(),
    )


def _seed(conn: facade.Conn) -> list[AdrRecord]:
    """Ingest three ADRs (spine + body + vectors) with the default stub embedder."""
    ingest.ensure_schema(conn)
    ingest.ensure_vector_schema(conn, StubEmbedder())
    records = [_adr(24), _adr(28), _adr(30)]
    for record in records:
        ingest.ingest_adr(conn, record)
    written = ingest.ingest_vectors(conn, records)
    assert written == len(records)
    return records


def _query_text(rec: AdrRecord) -> str:
    """The exact text an ADR was embedded with (matches ingest._embed_text)."""
    return f"{rec.title}\n{rec.markdown}"


def test_self_retrieval_is_nearest(conn: facade.Conn) -> None:
    """An ADR's own text retrieves that ADR as the nearest hit (exact vector match)."""
    records = _seed(conn)
    for rec in records:
        hits = retrieve.semantic_search(conn, _query_text(rec), k=3)
        assert hits, "expected at least one hit"
        assert hits[0].adr.repo == "core"
        assert hits[0].adr.number == rec.number
        # Cosine distance of an identical vector is ~0 (float32 rounding aside).
        assert hits[0].score == pytest.approx(0.0, abs=1e-4)


def test_results_nearest_first_and_bounded(conn: facade.Conn) -> None:
    """Scores are non-decreasing (nearest first) and the hit count respects k."""
    _seed(conn)
    k = 2
    hits = retrieve.semantic_search(conn, _query_text(_adr(28)), k=k)
    assert len(hits) <= k
    scores = [h.score for h in hits]
    assert scores == sorted(scores)


def test_hit_resolves_full_metadata(conn: facade.Conn) -> None:
    """A hit carries the ADR's spine metadata (title, status, doc_entry)."""
    _seed(conn)
    target = _adr(30)
    hits = retrieve.semantic_search(conn, _query_text(target), k=1)
    assert len(hits) == 1
    meta = hits[0].adr
    assert meta.number == target.number
    assert meta.title == target.title
    assert meta.status == target.status
    assert meta.doc_entry > 0


def test_empty_collection_returns_no_hits(conn: facade.Conn) -> None:
    """Searching an empty vector collection yields no hits, not an error."""
    ingest.ensure_schema(conn)
    ingest.ensure_vector_schema(conn, StubEmbedder())
    assert retrieve.semantic_search(conn, "anything", k=5) == []


def test_k_must_be_positive(conn: facade.Conn) -> None:
    """A non-positive k is rejected fail-closed."""
    _seed(conn)
    with pytest.raises(ValueError):
        retrieve.semantic_search(conn, "x", k=0)
