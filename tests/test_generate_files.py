"""S6a: filename/slug in the schema → full-path file generation + path parity.

The database is the authored source (ADR-0001); ``docs/adr/*.md`` is a pure
generation output. S6a stores each ADR's committed filename (``slug``) in the spine,
so :func:`generator.write_files` reproduces the exact files, and the parity gate also
guards the path (not just content). Chaos-proves the path oracle goes red on a rename.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from combolite_selfdoc import facade, generator, ingest, retrieve

_ADR_DIR = Path(__file__).resolve().parents[1] / "docs" / "adr"
_ADR_FILES = sorted(_ADR_DIR.glob("[0-9][0-9][0-9][0-9]-*.md"))
_REPO = "selfdoc"


def test_slug_round_trips(conn: facade.Conn) -> None:
    """Each ADR's stored slug equals its committed filename."""
    ingest.ensure_schema(conn)
    ingest.ingest_dir(conn, _ADR_DIR, _REPO)
    by_number = {m.number: m.slug for m in retrieve.list_adrs(conn, _REPO)}
    for path in _ADR_FILES:
        number = int(path.name.split("-", 1)[0])
        assert by_number[number] == path.name


def test_write_files_reproduces_corpus(conn: facade.Conn, tmp_path: Path) -> None:
    """Generating from the DB reproduces every committed file byte-for-byte."""
    ingest.ensure_schema(conn)
    ingest.ingest_dir(conn, _ADR_DIR, _REPO)
    out = tmp_path / "generated"
    written = generator.write_files(conn, out, _REPO)

    assert {p.name for p in written} == {p.name for p in _ADR_FILES}
    for committed in _ADR_FILES:
        regenerated = out / committed.name
        assert regenerated.read_text(encoding="utf-8") == committed.read_text(encoding="utf-8")


def test_path_parity_detects_rename(conn: facade.Conn, tmp_path: Path) -> None:
    """Chaos: a committed file renamed away from its stored slug is flagged (red)."""
    source = tmp_path / "corpus"
    source.mkdir()
    for path in _ADR_FILES:
        shutil.copy2(path, source / path.name)
    ingest.ensure_schema(conn)
    ingest.ingest_dir(conn, source, _REPO)

    # Rename one committed file to a different (same-number) slug after ingest, so the
    # stored slug no longer matches the on-disk filename; content is untouched.
    original = sorted(source.glob("[0-9][0-9][0-9][0-9]-*.md"))[0]
    number = original.name.split("-", 1)[0]
    renamed = original.rename(source / f"{number}-renamed.md")

    report = generator.parity_report(conn, source, _REPO)
    assert any(m.path == renamed and "slug" in m.reason for m in report)
