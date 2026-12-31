"""Regenerate ADR markdown from the combolite store, and the parity report (S3).

combolite is the authored source (ADR-0001): the committed ``docs/adr/*.md`` are
reproducible from the database. The ``adr_bodies`` document store holds each ADR's
**full source text verbatim** (:mod:`parser` sets ``markdown`` to the whole file),
so regeneration is :func:`retrieve.get_body` and parity is a byte-exact compare.

:func:`parity_report` is the deterministic round-trip gate's oracle
(``topic-deterministic-gates``): ingest the committed files into a fresh database,
then confirm every committed file's exact bytes come back out. A divergence -- a
body-lane truncation, re-encoding, a dropped or altered ADR -- is reported, and
the gate (``tests/test_parity.py``) fails closed on a non-empty report.

Matching is by ``(repo, number)`` on *content*. S6a also stores each ADR's committed
filename (``slug``) in the spine, so :func:`write_files` regenerates the exact file
*paths* from the database and :func:`parity_report` guards the filename too (not just
the content). The database is now the authored source, and ``docs/adr/*.md`` is a pure
generation output (ADR-0001 flip).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .facade import Conn
from .parser import parse_adr_file
from .retrieve import get_body, get_meta, list_adrs


def regenerate(conn: Conn, repo: str, number: int) -> str | None:
    """Return the regenerated markdown for one ADR, or ``None`` if it is absent.

    The regenerated text is the ADR's stored source body -- byte-identical to the
    committed file when the round-trip is faithful.
    """
    return get_body(conn, repo, number)


def regenerate_all(conn: Conn, repo: str) -> dict[int, str]:
    """Map each ADR number in ``repo`` to its regenerated markdown body.

    Skips an ADR whose body cannot be read (a broken spine-to-body pointer), so a
    missing body surfaces as an absent key the parity report then flags.
    """
    out: dict[int, str] = {}
    for meta in list_adrs(conn, repo):
        body = get_body(conn, repo, meta.number)
        if body is not None:
            out[meta.number] = body
    return out


def write_files(conn: Conn, out_dir: str | Path, repo: str) -> list[Path]:
    """Regenerate every ADR of ``repo`` from the database into ``out_dir``.

    The database is the authored source (ADR-0001); this makes ``docs/adr/*.md``
    a pure generation output (S6a). Each ADR is written to ``out_dir/<slug>`` with
    its stored body bytes, where ``slug`` is the committed filename captured at
    ingest. An ADR with no stored slug is skipped (its path is not reproducible).

    :param conn: an open connection to the authored store.
    :param out_dir: the directory to write the generated files into.
    :param repo: the repository whose ADRs to generate.
    :returns: the written paths, sorted by ADR number.
    """
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for meta in list_adrs(conn, repo):
        if not meta.slug:
            continue
        body = get_body(conn, repo, meta.number)
        if body is None:
            continue
        path = directory / meta.slug
        path.write_text(body, encoding="utf-8")
        written.append(path)
    return written


@dataclass(frozen=True)
class ParityMismatch:
    """One committed ADR file whose regenerated content does not match it."""

    path: Path
    number: int
    reason: str


def parity_report(conn: Conn, source_dir: str | Path, repo: str) -> list[ParityMismatch]:
    """Compare every committed ADR file in ``source_dir`` to its regenerated body.

    For each ``NNNN-*.md`` file: parse its number, regenerate that ADR's body from
    the database, and compare byte-for-byte against the committed text. Returns one
    :class:`ParityMismatch` per file that is missing from the database or whose
    regenerated content differs. An empty list means the store faithfully
    reproduces every committed ADR (the gate's pass condition).
    """
    directory = Path(source_dir)
    mismatches: list[ParityMismatch] = []
    for path in sorted(directory.glob("[0-9][0-9][0-9][0-9]-*.md")):
        committed = path.read_text(encoding="utf-8")
        record = parse_adr_file(path, repo)
        regenerated = regenerate(conn, repo, record.number)
        if regenerated is None:
            mismatches.append(ParityMismatch(path, record.number, "absent from the store"))
            continue
        if regenerated != committed:
            mismatches.append(ParityMismatch(path, record.number, "regenerated content differs"))
        meta = get_meta(conn, repo, record.number)
        if meta is not None and meta.slug != path.name:
            mismatches.append(
                ParityMismatch(path, record.number, f"stored slug {meta.slug!r} != filename")
            )
    return mismatches
