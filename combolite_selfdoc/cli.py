"""Command-line entry point for the source-of-truth flip (S6b).

combolite is the authored source (ADR-0001); ``docs/adr/*.md`` is a generation output
guarded by a deterministic round-trip parity gate. This CLI makes both runnable:

- ``check`` — the **parity gate** as a fail-closed command: build a fresh database
  from the committed ADRs, regenerate, and compare content + path. Exit 1 on any
  mismatch (the merge guard; ``topic-deterministic-gates``), 0 when clean.
- ``generate`` — regenerate the ADR files from the database into a target directory.
- ``export`` — serialize the authored store to the canonical NDJSON snapshot.

The **agent-facing read surface** (#7, the ``manage_adr`` replacement; ADR-0013 made the
in-repo authored store authoritative) emits JSON to stdout, read-only, fail-closed, over
the persisted authored store (facade-only, no 8000-char body cap):

- ``get`` — one ADR's metadata + full body + supersedes/references edges.
- ``list`` — every ADR's metadata (no body), ordered.
- ``outline`` — one ADR's heading outline (level + text + line).
- ``search`` — the nearest ADRs to a query.
- ``graph`` — one ADR's cross-reference neighborhood (nodes + directed edges) to a depth.
- ``authored-by`` / ``can-read`` — the ADRs a developer authored / may read (ADR-0022).
- ``authors`` / ``readers`` — the developers who authored / may read one ADR (ADR-0022).
- ``readable-targets`` / ``target-readers`` — the repo/enclave targets a developer may read /
  the developers who may read one target (ADR-0022 slice 5; ADR-0024).

Run as ``python -m combolite_selfdoc <command>``. The engine library is resolved by
:class:`facade.Conn` (``$COMBOLITE_LIB`` or the umbrella build).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from . import embed, generator, ingest, retrieve, rights_source
from . import export as export_mod
from .facade import BindingError, Conn
from .ingest import BODY_MAX_BYTES
from .parser import AdrParseError

_DEFAULT_ADR_DIR = "docs/adr"
_DEFAULT_REPO = "selfdoc"
_DEFAULT_EXPORT = "docs/adr/_authored.ndjson"
_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$", re.MULTILINE)

# Opt-in git-derived authorship fallback (ADR-0025 / ADR-0026). OFF by default so reads stay
# hermetic and no real git identity is surfaced without an explicit choice. When enabled, the
# read store also derives authors from git history for ADRs with no ## Authors section.
_GIT_AUTHORSHIP_ENV = "SELFDOC_GIT_AUTHORSHIP"
_AUTHOR_MAP_ENV = "SELFDOC_AUTHOR_MAP"
_TRUTHY = frozenset({"1", "true", "yes", "on"})


def _git_authorship_enabled() -> bool:
    """True when the opt-in git-authorship fallback is enabled via the environment."""
    return os.environ.get(_GIT_AUTHORSHIP_ENV, "").strip().lower() in _TRUTHY


def _load_author_map() -> dict[str, str]:
    """Load the optional email/name -> handle map from ``$SELFDOC_AUTHOR_MAP`` (JSON).

    Returns ``{}`` when the variable is unset. Fail-closed: a missing file or malformed /
    non-``str->str`` JSON raises :class:`ValueError` rather than silently mapping nothing.
    """
    path = os.environ.get(_AUTHOR_MAP_ENV, "").strip()
    if not path:
        return {}
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"author map {path!r} is unreadable or not JSON: {exc}") from exc
    if not isinstance(raw, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in raw.items()
    ):
        raise ValueError(f"author map {path!r} must be a JSON object of string->string")
    return raw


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


@contextmanager
def _read_store(adr_dir: str | Path, repo: str, export: str | Path | None) -> Iterator[Conn]:
    """Open a read-only store for the agent verbs; fail closed on an unusable corpus.

    Prefers the persisted authored export (ADR-0013 authoritative); falls back to the
    committed ``.md`` when the export is absent. Built in a temp directory per call.

    :param adr_dir: the committed ADR directory (the fallback source).
    :param repo: the repository label.
    :param export: an explicit NDJSON export path, or None to use the default/fallback.
    :yields: an open :class:`Conn`; closed on exit.
    """
    source = export if export is not None else _DEFAULT_EXPORT
    use_export = Path(source).is_file()
    with tempfile.TemporaryDirectory() as tmp:
        conn = Conn(str(Path(tmp) / "selfdoc"), create=True, max_record_bytes=BODY_MAX_BYTES)
        try:
            spine = ingest.ensure_schema(conn)
            if use_export:
                records = export_mod.load_authored(conn, export_mod.read_export(source))
            else:
                records = ingest.ingest_dir(conn, adr_dir, repo)
            # The agent read surface needs the full graph + vector lanes, unlike the
            # content-only parity builders: wire cross-reference edges and embeddings.
            # The embedder is env-selected (offline stub by default); search uses the same.
            ingest.ingest_links(conn, records, spine)
            embedder = embed.from_env()
            ingest.ensure_vector_schema(conn, embedder)
            ingest.ingest_vectors(conn, records, embedder)
            # Multi-rights lane (ADR-0022): developers + authored edges, from each ADR's
            # committed ## Authors section. can_read grants have no markdown source yet, so
            # the can-read/readers verbs read back empty until a grant source lands.
            dev_store = ingest.ensure_dev_schema(conn)
            ingest.ingest_authorship(conn, records, spine_store=spine, dev_store=dev_store)
            # Read grants (ADR-0027): can_read edges from each ADR's committed ## Readers
            # section. Hermetic (committed markdown), so always applied -- this is the grant
            # source the can-read / readers verbs read back.
            ingest.ingest_grants(conn, records, spine_store=spine, dev_store=dev_store)
            # Rights-targets lane (ADR-0022 slice 5 / ADR-0024): create the registry + edge
            # type so the target read verbs can scan.
            target_store = ingest.ensure_rights_targets_schema(conn)
            # can_read_target grant source (ADR-0028): the committed docs/rights/targets.md
            # (sibling of the ADR dir). Hermetic committed markdown, applied when present, so
            # readable-targets / target-readers read back the real grants; absent -> empty.
            rights_path = Path(adr_dir).parent / "rights" / "targets.md"
            if rights_path.is_file():
                ingest.ingest_target_grants(
                    conn,
                    rights_source.read_target_grants(rights_path),
                    dev_store=dev_store,
                    target_store=target_store,
                )
            # Opt-in git-authorship fallback (ADR-0026): derive authors from git history for
            # ADRs with no ## Authors. OFF by default (hermetic, no identity surfaced); when on,
            # the curated ## Authors still wins per-record (ingest_git_authorship skips them).
            if _git_authorship_enabled():
                ingest.ingest_git_authorship(
                    conn,
                    records,
                    adr_dir,
                    spine_store=spine,
                    dev_store=dev_store,
                    author_map=_load_author_map(),
                )
            yield conn
        finally:
            conn.close()


def _meta_dict(meta: retrieve.AdrMeta) -> dict[str, object]:
    """Render an :class:`AdrMeta` as a plain JSON-serializable dict."""
    return {
        "repo": meta.repo,
        "number": meta.number,
        "title": meta.title,
        "status": meta.status,
        "date": meta.date,
        "slug": meta.slug,
    }


def _dev_dict(dev: ingest.Developer) -> dict[str, str]:
    """Render a :class:`ingest.Developer` as a plain JSON-serializable dict."""
    return {"dev_id": dev.dev_id, "name": dev.name, "handle": dev.handle}


def _target_dict(target: retrieve.RightsTarget) -> dict[str, str]:
    """Render a :class:`retrieve.RightsTarget` as a plain JSON-serializable dict."""
    return {"target_id": target.target_id, "kind": target.kind, "name": target.name}


def cmd_get(adr_dir: str | Path, repo: str, number: int, export: str | Path | None) -> int:
    """Print one ADR (metadata + body + edges) as JSON; return 1 if not found.

    :param adr_dir: the committed ADR directory (fallback source).
    :param repo: the repository label.
    :param number: the ADR number to fetch.
    :param export: an explicit NDJSON export path, or None.
    :returns: a process exit code (0 found, 1 not found).
    """
    try:
        with _read_store(adr_dir, repo, export) as conn:
            meta = retrieve.get_meta(conn, repo, number)
            if meta is None:
                print(f"ADR not found: {repo} #{number}", file=sys.stderr)
                return 1
            record = _meta_dict(meta)
            record["body"] = retrieve.get_body(conn, repo, number) or ""
            record["supersedes"] = [m.number for m in retrieve.get_supersedes(conn, repo, number)]
            record["superseded_by"] = [
                m.number for m in retrieve.get_superseded_by(conn, repo, number)
            ]
            record["references"] = [m.number for m in retrieve.get_references(conn, repo, number)]
    except (AdrParseError, BindingError, OSError, ValueError) as exc:
        print(f"get failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(record, ensure_ascii=False, indent=2))
    return 0


def cmd_list(adr_dir: str | Path, repo: str, export: str | Path | None) -> int:
    """Print every ADR's metadata (no body) as a JSON array; return 0.

    :param adr_dir: the committed ADR directory (fallback source).
    :param repo: the repository label.
    :param export: an explicit NDJSON export path, or None.
    :returns: a process exit code (0).
    """
    try:
        with _read_store(adr_dir, repo, export) as conn:
            metas = [_meta_dict(m) for m in retrieve.list_adrs(conn, repo)]
    except (AdrParseError, BindingError, OSError, ValueError) as exc:
        print(f"list failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(metas, ensure_ascii=False, indent=2))
    return 0


def cmd_outline(adr_dir: str | Path, repo: str, number: int, export: str | Path | None) -> int:
    """Print one ADR's heading outline as JSON; return 1 if not found.

    :param adr_dir: the committed ADR directory (fallback source).
    :param repo: the repository label.
    :param number: the ADR number to outline.
    :param export: an explicit NDJSON export path, or None.
    :returns: a process exit code (0 found, 1 not found).
    """
    try:
        with _read_store(adr_dir, repo, export) as conn:
            body = retrieve.get_body(conn, repo, number)
            if body is None:
                print(f"ADR not found: {repo} #{number}", file=sys.stderr)
                return 1
    except (AdrParseError, BindingError, OSError, ValueError) as exc:
        print(f"outline failed: {exc}", file=sys.stderr)
        return 1
    outline = [
        {"level": len(m.group(1)), "text": m.group(2), "line": body.count("\n", 0, m.start()) + 1}
        for m in _HEADING.finditer(body)
    ]
    print(json.dumps(outline, ensure_ascii=False, indent=2))
    return 0


def _graph_json(
    adr_dir: str | Path, repo: str, number: int, depth: int, export: str | Path | None
) -> dict[str, object] | None:
    """Build the neighborhood JSON for ADR ``number``, or None if it is absent."""
    with _read_store(adr_dir, repo, export) as conn:
        nodes, edges = retrieve.neighborhood(conn, repo, number, depth)
        if not nodes:
            return None
        return {
            "nodes": [_meta_dict(m) for m in nodes],
            "edges": [{"from": e.src, "to": e.dst, "type": e.link_type} for e in edges],
        }


def cmd_graph(
    adr_dir: str | Path, repo: str, number: int, depth: int, export: str | Path | None
) -> int:
    """Print ADR ``number``'s cross-reference neighborhood as JSON; return 1 if absent.

    :param adr_dir: the committed ADR directory (fallback source).
    :param repo: the repository label.
    :param number: the ADR to start from.
    :param depth: the maximum hops to traverse (>= 1).
    :param export: an explicit NDJSON export path, or None.
    :returns: a process exit code (0 found, 1 not found or bad depth).
    """
    try:
        graph = _graph_json(adr_dir, repo, number, depth, export)
    except (AdrParseError, BindingError, OSError, ValueError) as exc:
        print(f"graph failed: {exc}", file=sys.stderr)
        return 1
    if graph is None:
        print(f"ADR not found: {repo} #{number}", file=sys.stderr)
        return 1
    print(json.dumps(graph, ensure_ascii=False, indent=2))
    return 0


def cmd_search(
    adr_dir: str | Path, repo: str, query: str, k: int, export: str | Path | None
) -> int:
    """Print the ``k`` nearest ADRs to ``query`` as JSON; return 1 on a bad query.

    Uses the deterministic offline :class:`StubEmbedder` (same one used to build the
    read store's vectors), so an ADR's own text retrieves that ADR exactly; a real
    embedding model is a pluggable follow-up. Each hit carries number/title/slug/score.

    :param adr_dir: the committed ADR directory (fallback source).
    :param repo: the repository label.
    :param query: the free-text query to embed and search.
    :param k: the number of nearest hits to return (>= 1).
    :param export: an explicit NDJSON export path, or None.
    :returns: a process exit code (0 ok, 1 on a bad query or unusable corpus).
    """
    try:
        with _read_store(adr_dir, repo, export) as conn:
            hits = retrieve.semantic_search(conn, query, k=k, embedder=embed.from_env())
            results = [
                {"number": h.adr.number, "title": h.adr.title, "slug": h.adr.slug, "score": h.score}
                for h in hits
            ]
    except (AdrParseError, BindingError, OSError, ValueError) as exc:
        print(f"search failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


def cmd_authored_by(adr_dir: str | Path, repo: str, dev_id: str, export: str | Path | None) -> int:
    """Print the ADRs ``dev_id`` authored as a JSON array; return 0 (empty if none)."""
    try:
        with _read_store(adr_dir, repo, export) as conn:
            metas = [_meta_dict(m) for m in retrieve.authored_by(conn, dev_id)]
    except (AdrParseError, BindingError, OSError, ValueError) as exc:
        print(f"authored-by failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(metas, ensure_ascii=False, indent=2))
    return 0


def cmd_can_read(adr_dir: str | Path, repo: str, dev_id: str, export: str | Path | None) -> int:
    """Print the ADRs ``dev_id`` may read as a JSON array; return 0 (empty if none).

    Access is modeled, not enforced -- this reports the recorded ``can_read`` grants.
    """
    try:
        with _read_store(adr_dir, repo, export) as conn:
            metas = [_meta_dict(m) for m in retrieve.can_read(conn, dev_id)]
    except (AdrParseError, BindingError, OSError, ValueError) as exc:
        print(f"can-read failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(metas, ensure_ascii=False, indent=2))
    return 0


def cmd_authors(adr_dir: str | Path, repo: str, number: int, export: str | Path | None) -> int:
    """Print the developers who authored ADR ``number`` as JSON; return 1 if absent."""
    try:
        with _read_store(adr_dir, repo, export) as conn:
            if retrieve.get_meta(conn, repo, number) is None:
                print(f"ADR not found: {repo} #{number}", file=sys.stderr)
                return 1
            devs = [_dev_dict(d) for d in retrieve.authors_of(conn, repo, number)]
    except (AdrParseError, BindingError, OSError, ValueError) as exc:
        print(f"authors failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(devs, ensure_ascii=False, indent=2))
    return 0


def cmd_readers(adr_dir: str | Path, repo: str, number: int, export: str | Path | None) -> int:
    """Print the developers who may read ADR ``number`` as JSON; return 1 if absent.

    Access is modeled, not enforced -- this reports the recorded ``can_read`` grants.
    """
    try:
        with _read_store(adr_dir, repo, export) as conn:
            if retrieve.get_meta(conn, repo, number) is None:
                print(f"ADR not found: {repo} #{number}", file=sys.stderr)
                return 1
            devs = [_dev_dict(d) for d in retrieve.readers_of(conn, repo, number)]
    except (AdrParseError, BindingError, OSError, ValueError) as exc:
        print(f"readers failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(devs, ensure_ascii=False, indent=2))
    return 0


def cmd_readable_targets(
    adr_dir: str | Path, repo: str, dev_id: str, export: str | Path | None
) -> int:
    """Print the repo/enclave targets ``dev_id`` may read as JSON; return 0 (empty if none).

    Access is modeled, not enforced -- this reports the recorded ``can_read_target`` grants
    (ADR-0022 slice 5 / ADR-0024), a lane distinct from the ADR ``can_read`` verbs.
    """
    try:
        with _read_store(adr_dir, repo, export) as conn:
            targets = [_target_dict(t) for t in retrieve.readable_targets(conn, dev_id)]
    except (AdrParseError, BindingError, OSError, ValueError) as exc:
        print(f"readable-targets failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(targets, ensure_ascii=False, indent=2))
    return 0


def cmd_target_readers(
    adr_dir: str | Path, repo: str, kind: str, name: str, export: str | Path | None
) -> int:
    """Print the developers who may read target ``kind:name`` as JSON; return 0 (empty if none).

    Access is modeled, not enforced -- this reports the recorded ``can_read_target`` grants
    (ADR-0022 slice 5 / ADR-0024). An unknown kind/target is not an error: it reads back empty.
    """
    try:
        with _read_store(adr_dir, repo, export) as conn:
            devs = [_dev_dict(d) for d in retrieve.target_readers(conn, kind, name)]
    except (AdrParseError, BindingError, OSError, ValueError) as exc:
        print(f"target-readers failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(devs, ensure_ascii=False, indent=2))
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
    get = sub.add_parser("get", help="print one ADR (metadata + body + edges) as JSON")
    get.add_argument("--number", type=int, required=True, help="ADR number")
    get.add_argument("--from-export", default=None, help="NDJSON authored export to read from")
    lst = sub.add_parser("list", help="print every ADR's metadata as JSON (no body)")
    lst.add_argument("--from-export", default=None, help="NDJSON authored export to read from")
    out = sub.add_parser("outline", help="print one ADR's heading outline as JSON")
    out.add_argument("--number", type=int, required=True, help="ADR number")
    out.add_argument("--from-export", default=None, help="NDJSON authored export to read from")
    sch = sub.add_parser("search", help="print the nearest ADRs to a query as JSON")
    sch.add_argument("--query", required=True, help="free-text query")
    sch.add_argument("--k", type=int, default=5, help="number of hits (>= 1)")
    sch.add_argument("--from-export", default=None, help="NDJSON authored export to read from")
    grf = sub.add_parser("graph", help="print an ADR's cross-reference neighborhood as JSON")
    grf.add_argument("--number", type=int, required=True, help="ADR number")
    grf.add_argument("--depth", type=int, default=1, help="max hops to traverse (>= 1)")
    grf.add_argument("--from-export", default=None, help="NDJSON authored export to read from")
    aby = sub.add_parser("authored-by", help="print the ADRs a developer authored as JSON")
    aby.add_argument("--dev", required=True, help="developer id")
    aby.add_argument("--from-export", default=None, help="NDJSON authored export to read from")
    car = sub.add_parser("can-read", help="print the ADRs a developer may read as JSON")
    car.add_argument("--dev", required=True, help="developer id")
    car.add_argument("--from-export", default=None, help="NDJSON authored export to read from")
    aut = sub.add_parser("authors", help="print the developers who authored an ADR as JSON")
    aut.add_argument("--number", type=int, required=True, help="ADR number")
    aut.add_argument("--from-export", default=None, help="NDJSON authored export to read from")
    rdr = sub.add_parser("readers", help="print the developers who may read an ADR as JSON")
    rdr.add_argument("--number", type=int, required=True, help="ADR number")
    rdr.add_argument("--from-export", default=None, help="NDJSON authored export to read from")
    rta = sub.add_parser(
        "readable-targets", help="print the repo/enclave targets a developer may read as JSON"
    )
    rta.add_argument("--dev", required=True, help="developer id")
    rta.add_argument("--from-export", default=None, help="NDJSON authored export to read from")
    tre = sub.add_parser(
        "target-readers", help="print the developers who may read a repo/enclave target as JSON"
    )
    tre.add_argument("--kind", required=True, help="target kind (repo / enclave)")
    tre.add_argument("--name", required=True, help="target name")
    tre.add_argument("--from-export", default=None, help="NDJSON authored export to read from")

    args = parser.parse_args(argv)
    dispatch: dict[str, Callable[[], int]] = {
        "check": lambda: cmd_check(args.adr_dir, args.repo, args.from_export),
        "export": lambda: cmd_export(args.adr_dir, args.out, args.repo),
        "generate": lambda: cmd_generate(args.adr_dir, args.out, args.repo, args.from_export),
        "get": lambda: cmd_get(args.adr_dir, args.repo, args.number, args.from_export),
        "list": lambda: cmd_list(args.adr_dir, args.repo, args.from_export),
        "outline": lambda: cmd_outline(args.adr_dir, args.repo, args.number, args.from_export),
        "search": lambda: cmd_search(args.adr_dir, args.repo, args.query, args.k, args.from_export),
        "graph": lambda: cmd_graph(
            args.adr_dir, args.repo, args.number, args.depth, args.from_export
        ),
        "authored-by": lambda: cmd_authored_by(args.adr_dir, args.repo, args.dev, args.from_export),
        "can-read": lambda: cmd_can_read(args.adr_dir, args.repo, args.dev, args.from_export),
        "authors": lambda: cmd_authors(args.adr_dir, args.repo, args.number, args.from_export),
        "readers": lambda: cmd_readers(args.adr_dir, args.repo, args.number, args.from_export),
        "readable-targets": lambda: cmd_readable_targets(
            args.adr_dir, args.repo, args.dev, args.from_export
        ),
        "target-readers": lambda: cmd_target_readers(
            args.adr_dir, args.repo, args.kind, args.name, args.from_export
        ),
    }
    return dispatch[args.command]()
