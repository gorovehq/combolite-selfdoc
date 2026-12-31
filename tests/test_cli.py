"""S6b: the generate / parity-gate CLI entry point.

Proves the runnable flip commands: ``check`` is the fail-closed parity gate (exit 0
clean, 1 on drift) and ``generate`` regenerates the ADR files from the database.
Chaos-proves the gate command goes non-zero on a tampered corpus. Needs the engine
library; skipped if unavailable.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from combolite_selfdoc import cli

_ADR_DIR = Path(__file__).resolve().parents[1] / "docs" / "adr"
_ADR_FILES = sorted(_ADR_DIR.glob("[0-9][0-9][0-9][0-9]-*.md"))
_REPO = "selfdoc"


def test_check_passes_on_committed_corpus(lib_available: str) -> None:
    """The parity gate command exits 0 for the committed ADRs."""
    assert cli.main(["--adr-dir", str(_ADR_DIR), "check"]) == 0


def test_check_fails_closed_on_malformed(lib_available: str, tmp_path: Path) -> None:
    """Chaos: a corpus with a malformed ADR makes the gate command fail closed (exit 1)."""
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    for path in _ADR_FILES:
        shutil.copy2(path, corpus / path.name)
    # A globbed NNNN-*.md with no '# N. Title' header -> AdrParseError -> fail closed.
    (corpus / "9999-malformed.md").write_text("no header here\n", encoding="utf-8")
    assert cli.main(["--adr-dir", str(corpus), "check"]) == 1


def test_generate_writes_files(lib_available: str, tmp_path: Path) -> None:
    """The generate command regenerates every ADR file into the target directory."""
    out = tmp_path / "out"
    rc = cli.main(["--adr-dir", str(_ADR_DIR), "generate", "--out", str(out)])
    assert rc == 0
    assert {p.name for p in out.glob("*.md")} == {p.name for p in _ADR_FILES}


def test_generate_output_matches_committed(lib_available: str, tmp_path: Path) -> None:
    """Generated files are byte-identical to the committed source."""
    out = tmp_path / "out"
    cli.main(["--adr-dir", str(_ADR_DIR), "generate", "--out", str(out)])
    for committed in _ADR_FILES:
        assert (out / committed.name).read_text(encoding="utf-8") == committed.read_text(
            encoding="utf-8"
        )
