"""Command-line entry point for the source-of-truth flip (S6b).

combolite is the authored source (ADR-0001); ``docs/adr/*.md`` is a generation output
guarded by a deterministic round-trip parity gate. This CLI makes both runnable:

- ``check`` — the **parity gate** as a fail-closed command: build a fresh database
  from the committed ADRs, regenerate, and compare content + path. Exit 1 on any
  mismatch (the merge guard; ``topic-deterministic-gates``), 0 when clean.
- ``generate`` — regenerate the ADR files from the database into a target directory.

Run as ``python -m combolite_selfdoc <command>``. The engine library is resolved by
:class:`facade.Conn` (``$COMBOLITE_LIB`` or the umbrella build).
"""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from . import generator, ingest
from .facade import BindingError, Conn
from .ingest import BODY_MAX_BYTES
from .parser import AdrParseError

_DEFAULT_ADR_DIR = "docs/adr"
_DEFAULT_REPO = "selfdoc"


def _build_store(conn: Conn, adr_dir: str | Path, repo: str) -> None:
    """Author the committed ADRs into ``conn`` (schema + bodies + spine)."""
    ingest.ensure_schema(conn)
    ingest.ingest_dir(conn, adr_dir, repo)


def cmd_check(adr_dir: str | Path, repo: str) -> int:
    """Run the parity gate; return 1 on any mismatch, 0 when clean.

    Rebuilds the store from the committed files each run, so it is a **fidelity** gate
    (parse → store → regenerate is faithful) that also fails closed on a corpus it
    cannot process. True authored-store drift (a hand-edit diverging from a persisted
    authored database) is caught once the store is the persisted source — a later slice.

    :param adr_dir: the committed ADR directory to verify.
    :param repo: the repository label.
    :returns: a process exit code (0 clean, 1 mismatch or unprocessable).
    """
    try:
        with tempfile.TemporaryDirectory() as tmp:
            conn = Conn(str(Path(tmp) / "selfdoc"), create=True, max_record_bytes=BODY_MAX_BYTES)
            try:
                _build_store(conn, adr_dir, repo)
                mismatches = generator.parity_report(conn, adr_dir, repo)
            finally:
                conn.close()
    except (AdrParseError, BindingError) as exc:
        print(f"parity gate FAILED: cannot process the corpus: {exc}")
        return 1
    if mismatches:
        print(f"parity gate FAILED: {len(mismatches)} mismatch(es)")
        for m in mismatches:
            print(f"  {m.path.name} (#{m.number}): {m.reason}")
        return 1
    print("parity gate OK: the committed ADRs round-trip from the database")
    return 0


def cmd_generate(adr_dir: str | Path, out_dir: str | Path, repo: str) -> int:
    """Regenerate the ADR files from the database into ``out_dir``; return 0.

    :param adr_dir: the committed ADRs to author into the store.
    :param out_dir: the directory to write the regenerated files into.
    :param repo: the repository label.
    :returns: a process exit code (0).
    """
    with tempfile.TemporaryDirectory() as tmp:
        conn = Conn(str(Path(tmp) / "selfdoc"), create=True, max_record_bytes=BODY_MAX_BYTES)
        try:
            _build_store(conn, adr_dir, repo)
            written = generator.write_files(conn, out_dir, repo)
        finally:
            conn.close()
    print(f"generated {len(written)} ADR file(s) into {out_dir}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and dispatch a subcommand; return its exit code.

    :param argv: argument vector (defaults to ``sys.argv[1:]``).
    :returns: the subcommand's process exit code.
    """
    parser = argparse.ArgumentParser(prog="combolite_selfdoc", description=__doc__)
    parser.add_argument("--adr-dir", default=_DEFAULT_ADR_DIR, help="committed ADR directory")
    parser.add_argument("--repo", default=_DEFAULT_REPO, help="repository label")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="run the round-trip parity gate (fail-closed)")
    gen = sub.add_parser("generate", help="regenerate ADR files from the database")
    gen.add_argument("--out", default=_DEFAULT_ADR_DIR, help="output directory")

    args = parser.parse_args(argv)
    if args.command == "check":
        return cmd_check(args.adr_dir, args.repo)
    return cmd_generate(args.adr_dir, args.out, args.repo)
