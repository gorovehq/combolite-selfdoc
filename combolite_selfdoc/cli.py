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

from . import export as export_mod
from . import generator, ingest
from .facade import BindingError, Conn
from .ingest import BODY_MAX_BYTES
from .parser import AdrParseError

_DEFAULT_ADR_DIR = "docs/adr"
_DEFAULT_REPO = "selfdoc"
_DEFAULT_EXPORT = "docs/adr/_authored.ndjson"


def _build_store(conn: Conn, adr_dir: str | Path, repo: str) -> None:
    """Author the committed ADRs into ``conn`` (schema + bodies + spine)."""
    ingest.ensure_schema(conn)
    ingest.ingest_dir(conn, adr_dir, repo)


def _build_from_export(conn: Conn, export_path: str | Path) -> None:
    """Author the persisted NDJSON export into ``conn`` (schema + load)."""
    ingest.ensure_schema(conn)
    export_mod.load_authored(conn, export_mod.read_export(export_path))


def cmd_check(adr_dir: str | Path, repo: str, from_export: str | Path | None = None) -> int:
    """Run the parity gate; return 1 on any mismatch, 0 when clean.

    Default: rebuilds the store from the committed files each run — a **fidelity** gate
    (parse → store → regenerate is faithful) that fails closed on a corpus it cannot
    process. With ``from_export``, the store is built from the **persisted authored
    export** instead, so the committed ``.md`` is checked against an independent authored
    source: a hand-edit diverging from the export is caught (true drift, S6c).

    :param adr_dir: the committed ADR directory to verify.
    :param repo: the repository label.
    :param from_export: an NDJSON authored export to build the store from, or None.
    :returns: a process exit code (0 clean, 1 mismatch or unprocessable).
    """
    try:
        with tempfile.TemporaryDirectory() as tmp:
            conn = Conn(str(Path(tmp) / "selfdoc"), create=True, max_record_bytes=BODY_MAX_BYTES)
            try:
                if from_export is not None:
                    _build_from_export(conn, from_export)
                else:
                    _build_store(conn, adr_dir, repo)
                mismatches = generator.parity_report(conn, adr_dir, repo)
            finally:
                conn.close()
    except (AdrParseError, BindingError, OSError, ValueError) as exc:
        print(f"parity gate FAILED: cannot process the corpus: {exc}")
        return 1
    if mismatches:
        print(f"parity gate FAILED: {len(mismatches)} mismatch(es)")
        for m in mismatches:
            print(f"  {m.path.name} (#{m.number}): {m.reason}")
        return 1
    print("parity gate OK: the committed ADRs round-trip from the database")
    return 0


def cmd_generate(
    adr_dir: str | Path, out_dir: str | Path, repo: str, from_export: str | Path | None = None
) -> int:
    """Regenerate the ADR files from the database into ``out_dir``; return 0.

    :param adr_dir: the committed ADRs to author into the store (when not from export).
    :param out_dir: the directory to write the regenerated files into.
    :param repo: the repository label.
    :param from_export: an NDJSON authored export to build the store from, or None.
    :returns: a process exit code (0).
    """
    with tempfile.TemporaryDirectory() as tmp:
        conn = Conn(str(Path(tmp) / "selfdoc"), create=True, max_record_bytes=BODY_MAX_BYTES)
        try:
            if from_export is not None:
                _build_from_export(conn, from_export)
            else:
                _build_store(conn, adr_dir, repo)
            written = generator.write_files(conn, out_dir, repo)
        finally:
            conn.close()
    print(f"generated {len(written)} ADR file(s) into {out_dir}")
    return 0


def cmd_export(adr_dir: str | Path, out: str | Path, repo: str) -> int:
    """Serialize the authored store to a canonical NDJSON export at ``out``; return 0.

    Authors the committed ADRs into a fresh store (so the export is combolite's own
    serialized output, not a direct file copy), then writes the NDJSON snapshot.

    :param adr_dir: the committed ADRs to author into the store.
    :param out: the export file path to write.
    :param repo: the repository label.
    :returns: a process exit code (0).
    """
    with tempfile.TemporaryDirectory() as tmp:
        conn = Conn(str(Path(tmp) / "selfdoc"), create=True, max_record_bytes=BODY_MAX_BYTES)
        try:
            _build_store(conn, adr_dir, repo)
            ndjson = export_mod.export_authored(conn, repo)
        finally:
            conn.close()
    Path(out).write_text(ndjson, encoding="utf-8")
    print(f"exported authored store to {out}")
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
    chk = sub.add_parser("check", help="run the round-trip parity gate (fail-closed)")
    chk.add_argument(
        "--from-export", default=None, help="build the store from this NDJSON authored export"
    )
    gen = sub.add_parser("generate", help="regenerate ADR files from the database")
    gen.add_argument("--out", default=_DEFAULT_ADR_DIR, help="output directory")
    gen.add_argument(
        "--from-export", default=None, help="build the store from this NDJSON authored export"
    )
    exp = sub.add_parser("export", help="serialize the authored store to an NDJSON export")
    exp.add_argument("--out", default=_DEFAULT_EXPORT, help="export file path")

    args = parser.parse_args(argv)
    if args.command == "check":
        return cmd_check(args.adr_dir, args.repo, args.from_export)
    if args.command == "export":
        return cmd_export(args.adr_dir, args.out, args.repo)
    return cmd_generate(args.adr_dir, args.out, args.repo, args.from_export)
