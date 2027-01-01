"""Prove combolite has no 8000-char ADR limit (#8): large bodies round-trip byte-exact.

The 8000-char cap was codebase-memory's (`set_sections`), not combolite's. selfdoc writes
the ADR markdown as a document bound parameter, so a large body rides document overflow
pages with no small-literal cap. These tests make that a **gated property**: a body well
over 8000 chars — and one over 64 KB, crossing overflow pages — recovers byte-exact; the
configured ceiling (``BODY_MAX_BYTES``) rejects an over-large body fail-closed; and a
one-byte truncation is shown to flip the byte-exact assertion red (the oracle is
load-bearing).
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from combolite_selfdoc import ingest, retrieve
from combolite_selfdoc.facade import BindingError, Conn
from combolite_selfdoc.ingest import BODY_MAX_BYTES
from combolite_selfdoc.parser import parse_adr_text

_MANAGE_ADR_CAP = 8000  # codebase-memory's set_sections limit — the thing we are beating.
_OVERFLOW_BYTES = 96 * 1024  # comfortably over a 64 KB document overflow boundary.


def _make_adr(body_len: int) -> str:
    """A well-formed ADR whose body is at least ``body_len`` characters."""
    filler = "lorem ipsum dolor " * ((body_len // 18) + 1)
    return f"# 1. Large body\n\n- Status: Accepted\n- Date: 2026-01-01\n\n{filler}\n"


def _round_trip(text: str) -> str | None:
    """Ingest ``text`` as ADR #1 and read its body back through the retrieval API."""
    with tempfile.TemporaryDirectory() as tmp:
        conn = Conn(str(Path(tmp) / "selfdoc"), create=True, max_record_bytes=BODY_MAX_BYTES)
        try:
            ingest.ensure_schema(conn)
            ingest.ingest_adr(conn, parse_adr_text(text, "r", source_path="0001-large.md"))
            return retrieve.get_body(conn, "r", 1)
        finally:
            conn.close()


@pytest.mark.parametrize("body_len", [_MANAGE_ADR_CAP + 1, _OVERFLOW_BYTES])
def test_large_body_round_trips_byte_exact(body_len: int) -> None:
    """A body over the 8000-char cap (and over 64 KB) recovers byte-exact."""
    text = _make_adr(body_len)
    assert len(text) > body_len
    assert _round_trip(text) == text


def test_over_ceiling_fails_closed() -> None:
    """A body past the configured ceiling (BODY_MAX_BYTES) is rejected, not truncated."""
    text = _make_adr(BODY_MAX_BYTES + 50_000)
    with pytest.raises(BindingError):
        _round_trip(text)


def test_byte_exact_assertion_is_load_bearing() -> None:
    """Chaos lever: a one-byte truncation of the recovered body flips the assert red."""
    text = _make_adr(_OVERFLOW_BYTES)
    recovered = _round_trip(text)
    assert recovered == text  # the real property
    assert recovered is not None
    assert recovered[:-1] != text  # dropping one byte is detectable (oracle is real)
