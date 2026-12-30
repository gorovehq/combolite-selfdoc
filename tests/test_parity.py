"""S3 round-trip parity gate: the committed ADRs regenerate byte-exact from the DB.

The deterministic gate (``topic-deterministic-gates``): author the committed
``docs/adr/*.md`` into a fresh combolite database, then regenerate and compare
byte-for-byte. A green report is the pass condition; this module also chaos-proves
the oracle goes **red** on a content drift and on a dropped ADR, so a silent
body-lane corruption can never pass unnoticed.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from combolite_selfdoc import facade, generator, ingest

_ADR_DIR = Path(__file__).resolve().parents[1] / "docs" / "adr"
_ADR_FILES = sorted(_ADR_DIR.glob("[0-9][0-9][0-9][0-9]-*.md"))
_REPO = "selfdoc"


def _copy_adrs(dest: Path) -> Path:
    """Copy the committed ADR corpus into ``dest`` and return it."""
    dest.mkdir(parents=True, exist_ok=True)
    for path in _ADR_FILES:
        shutil.copy2(path, dest / path.name)
    return dest


def test_parity_gate_is_green_for_the_committed_corpus(conn: facade.Conn) -> None:
    """Every committed ADR regenerates byte-exact from the store (the gate passes)."""
    ingest.ensure_schema(conn)
    ingest.ingest_dir(conn, _ADR_DIR, _REPO)
    assert generator.parity_report(conn, _ADR_DIR, _REPO) == []


def test_regenerate_round_trips_one_adr(conn: facade.Conn) -> None:
    """A single ADR's regenerated body equals its committed source text exactly."""
    ingest.ensure_schema(conn)
    records = ingest.ingest_dir(conn, _ADR_DIR, _REPO)
    first = records[0]
    assert generator.regenerate(conn, _REPO, first.number) == _ADR_FILES[0].read_text(
        encoding="utf-8"
    )


def test_parity_gate_detects_content_drift(conn: facade.Conn, tmp_path: Path) -> None:
    """Chaos: a committed file that diverges from its stored body is flagged (red)."""
    source = _copy_adrs(tmp_path / "corpus")
    ingest.ensure_schema(conn)
    ingest.ingest_dir(conn, source, _REPO)
    # The store now holds the exact bytes; tamper the on-disk committed copy only.
    tampered = sorted(source.glob("[0-9][0-9][0-9][0-9]-*.md"))[0]
    tampered.write_text(
        tampered.read_text(encoding="utf-8") + "\n<!-- drift -->\n", encoding="utf-8"
    )

    report = generator.parity_report(conn, source, _REPO)
    assert len(report) == 1
    assert report[0].path == tampered
    assert report[0].reason == "regenerated content differs"


def test_parity_gate_detects_missing_adr(conn: facade.Conn, tmp_path: Path) -> None:
    """Chaos: an ADR committed but absent from the store is flagged (red)."""
    source = _copy_adrs(tmp_path / "corpus")
    dropped = sorted(source.glob("[0-9][0-9][0-9][0-9]-*.md"))[0]
    dropped.unlink()  # ingest a corpus missing the first ADR...
    ingest.ensure_schema(conn)
    ingest.ingest_dir(conn, source, _REPO)

    # ...then run parity against the full committed corpus: the dropped one is absent.
    report = generator.parity_report(conn, _ADR_DIR, _REPO)
    numbers = {m.number for m in report}
    assert int(_ADR_FILES[0].name[:4]) in numbers
    assert all(m.reason == "absent from the store" for m in report)
