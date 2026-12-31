"""S6c: the persisted authored store (NDJSON export) and the true-drift gate.

The ``.cdb`` is a runtime artifact; the committed NDJSON export is the persisted
authored store. These tests prove the export is deterministic and round-trips, that the
committed export stays in parity with the committed ``.md`` (so neither can silently
rot), and — the point of the flip — that a hand-edit diverging from the export is
caught (true drift), via the ``check --from-export`` CLI path.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from combolite_selfdoc import cli, export, facade, generator, ingest

_ADR_DIR = Path(__file__).resolve().parents[1] / "docs" / "adr"
_EXPORT = _ADR_DIR / "_authored.ndjson"
_ADR_FILES = sorted(_ADR_DIR.glob("[0-9][0-9][0-9][0-9]-*.md"))
_REPO = "selfdoc"


def test_export_is_deterministic_and_round_trips(conn: facade.Conn) -> None:
    """Export twice is identical, and export→parse→re-export is stable."""
    ingest.ensure_schema(conn)
    ingest.ingest_dir(conn, _ADR_DIR, _REPO)
    first = export.export_authored(conn, _REPO)
    assert first == export.export_authored(conn, _REPO)
    assert first.strip() != ""
    # One line per committed ADR.
    assert len([ln for ln in first.splitlines() if ln.strip()]) == len(_ADR_FILES)


def test_load_authored_reproduces_bodies(conn: facade.Conn) -> None:
    """Loading the export into a fresh store reproduces every committed body."""
    ingest.ensure_schema(conn)
    export.load_authored(conn, _EXPORT.read_text(encoding="utf-8"))
    assert generator.parity_report(conn, _ADR_DIR, _REPO) == []


def test_committed_export_matches_committed_md() -> None:
    """Standing gate: the committed export regenerates the committed .md (exit 0)."""
    assert cli.main(["--adr-dir", str(_ADR_DIR), "check", "--from-export", str(_EXPORT)]) == 0


def test_check_from_export_detects_hand_edit(lib_available: str, tmp_path: Path) -> None:
    """Chaos: a committed .md edited away from the export is caught (exit 1)."""
    corpus = tmp_path / "adr"
    corpus.mkdir()
    for path in _ADR_FILES:
        shutil.copy2(path, corpus / path.name)
    edited = sorted(corpus.glob("[0-9][0-9][0-9][0-9]-*.md"))[0]
    edited.write_text(edited.read_text(encoding="utf-8") + "\nhand edit\n", encoding="utf-8")
    rc = cli.main(["--adr-dir", str(corpus), "check", "--from-export", str(_EXPORT)])
    assert rc == 1


def test_generate_from_export_matches_committed(lib_available: str, tmp_path: Path) -> None:
    """Generating from the export reproduces the committed .md byte-for-byte."""
    out = tmp_path / "out"
    rc = cli.main(["generate", "--from-export", str(_EXPORT), "--out", str(out)])
    assert rc == 0
    for committed in _ADR_FILES:
        assert (out / committed.name).read_text(encoding="utf-8") == committed.read_text(
            encoding="utf-8"
        )
