"""MCP server exposing selfdoc's read surface — combolite as the ADR store (#7).

The capstone of the source-of-truth flip: ADR-0013 retired the external mirrors and made
the in-repo authored store authoritative; this wraps the proven read verbs
(:mod:`combolite_selfdoc.cli`) as MCP tools so an agent reads ADRs from combolite instead
of codebase-memory's `manage_adr` (whose 8000-char document cap ADR-0017 showed combolite
does not have). Read-only, facade-only (ADR-0003), fail-closed.

Tools: ``adr_get`` / ``adr_list`` / ``adr_outline`` / ``adr_search`` / ``adr_graph`` and the
multi-rights reads ``adr_authored_by`` / ``adr_can_read`` / ``adr_authors`` / ``adr_readers``
and the rights-target reads ``adr_readable_targets`` / ``adr_target_readers`` (ADR-0022;
ADR-0024). The data functions are pure (return JSON-able values) so they unit-test without a
live transport; :func:`build_server` registers them and :func:`main` runs a stdio server.

Requires the optional ``mcp`` extra (``pip install -e '.[mcp]'``); the young ``mcp`` SDK is
pinned and kept out of the core/dev dependency set.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import embed, retrieve
from .cli import (
    _DEFAULT_ADR_DIR,
    _DEFAULT_EXPORT,
    _DEFAULT_REPO,
    _HEADING,
    _dev_dict,
    _meta_dict,
    _read_store,
    _target_dict,
)

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

_ADR_DIR = _DEFAULT_ADR_DIR
_REPO = _DEFAULT_REPO
_EXPORT = _DEFAULT_EXPORT


def get_adr(number: int) -> dict[str, object]:
    """Return ADR ``number`` as metadata + full body + cross-reference edges.

    :param number: the ADR number.
    :returns: the ADR record (repo/number/title/status/date/slug/body + edge lists).
    :raises ValueError: if no such ADR exists (fail-closed).
    """
    with _read_store(_ADR_DIR, _REPO, _EXPORT) as conn:
        meta = retrieve.get_meta(conn, _REPO, number)
        if meta is None:
            raise ValueError(f"ADR not found: {_REPO} #{number}")
        record = _meta_dict(meta)
        record["body"] = retrieve.get_body(conn, _REPO, number) or ""
        record["supersedes"] = [m.number for m in retrieve.get_supersedes(conn, _REPO, number)]
        record["superseded_by"] = [
            m.number for m in retrieve.get_superseded_by(conn, _REPO, number)
        ]
        record["references"] = [m.number for m in retrieve.get_references(conn, _REPO, number)]
        return record


def list_adrs() -> list[dict[str, object]]:
    """Return every ADR's metadata (no body), ordered by number."""
    with _read_store(_ADR_DIR, _REPO, _EXPORT) as conn:
        return [_meta_dict(m) for m in retrieve.list_adrs(conn, _REPO)]


def outline_adr(number: int) -> list[dict[str, object]]:
    """Return ADR ``number``'s heading outline (level + text + line).

    :param number: the ADR number.
    :returns: one entry per heading.
    :raises ValueError: if no such ADR exists (fail-closed).
    """
    with _read_store(_ADR_DIR, _REPO, _EXPORT) as conn:
        body = retrieve.get_body(conn, _REPO, number)
        if body is None:
            raise ValueError(f"ADR not found: {_REPO} #{number}")
    return [
        {"level": len(m.group(1)), "text": m.group(2), "line": body.count("\n", 0, m.start()) + 1}
        for m in _HEADING.finditer(body)
    ]


def graph_adr(number: int, depth: int = 1) -> dict[str, object]:
    """Return ADR ``number``'s cross-reference neighborhood within ``depth`` hops.

    :param number: the ADR to start from.
    :param depth: the maximum hops to traverse (>= 1).
    :returns: ``{"nodes": [...], "edges": [{"from", "to", "type"}, ...]}``.
    :raises ValueError: if no such ADR exists, or ``depth`` is not positive (fail-closed).
    """
    with _read_store(_ADR_DIR, _REPO, _EXPORT) as conn:
        nodes, edges = retrieve.neighborhood(conn, _REPO, number, depth)
        if not nodes:
            raise ValueError(f"ADR not found: {_REPO} #{number}")
        return {
            "nodes": [_meta_dict(m) for m in nodes],
            "edges": [{"from": e.src, "to": e.dst, "type": e.link_type} for e in edges],
        }


def search_adrs(query: str, k: int = 5) -> list[dict[str, object]]:
    """Return the ``k`` ADRs nearest to ``query`` (number/title/slug/score).

    :param query: the free-text query.
    :param k: the number of hits (>= 1).
    :returns: nearest hits, nearest first.
    :raises ValueError: if ``k`` is not positive (fail-closed).
    """
    with _read_store(_ADR_DIR, _REPO, _EXPORT) as conn:
        hits = retrieve.semantic_search(conn, query, k=k, embedder=embed.from_env())
        return [
            {"number": h.adr.number, "title": h.adr.title, "slug": h.adr.slug, "score": h.score}
            for h in hits
        ]


def get_authored_by(dev_id: str) -> list[dict[str, object]]:
    """Return the ADRs ``dev_id`` authored (metadata, no body), ordered (ADR-0022)."""
    with _read_store(_ADR_DIR, _REPO, _EXPORT) as conn:
        return [_meta_dict(m) for m in retrieve.authored_by(conn, dev_id)]


def get_can_read(dev_id: str) -> list[dict[str, object]]:
    """Return the ADRs ``dev_id`` may read (ADR-0022; modeled, not enforced)."""
    with _read_store(_ADR_DIR, _REPO, _EXPORT) as conn:
        return [_meta_dict(m) for m in retrieve.can_read(conn, dev_id)]


def get_authors(number: int) -> list[dict[str, str]]:
    """Return the developers who authored ADR ``number`` (ADR-0022).

    :raises ValueError: if no such ADR exists (fail-closed).
    """
    with _read_store(_ADR_DIR, _REPO, _EXPORT) as conn:
        if retrieve.get_meta(conn, _REPO, number) is None:
            raise ValueError(f"ADR not found: {_REPO} #{number}")
        return [_dev_dict(d) for d in retrieve.authors_of(conn, _REPO, number)]


def get_readers(number: int) -> list[dict[str, str]]:
    """Return the developers who may read ADR ``number`` (ADR-0022; modeled, not enforced).

    :raises ValueError: if no such ADR exists (fail-closed).
    """
    with _read_store(_ADR_DIR, _REPO, _EXPORT) as conn:
        if retrieve.get_meta(conn, _REPO, number) is None:
            raise ValueError(f"ADR not found: {_REPO} #{number}")
        return [_dev_dict(d) for d in retrieve.readers_of(conn, _REPO, number)]


def get_readable_targets(dev_id: str) -> list[dict[str, str]]:
    """Return the repo/enclave targets ``dev_id`` may read (ADR-0022 slice 5; modeled)."""
    with _read_store(_ADR_DIR, _REPO, _EXPORT) as conn:
        return [_target_dict(t) for t in retrieve.readable_targets(conn, dev_id)]


def get_target_readers(kind: str, name: str) -> list[dict[str, str]]:
    """Return the developers who may read target ``kind:name`` (ADR-0022 slice 5; modeled)."""
    with _read_store(_ADR_DIR, _REPO, _EXPORT) as conn:
        return [_dev_dict(d) for d in retrieve.target_readers(conn, kind, name)]


def build_server() -> MCPServer:
    """Build the MCP server with the selfdoc read tools registered.

    :returns: an :class:`MCPServer` ready to :meth:`run`.
    """
    from mcp.server.mcpserver import MCPServer  # noqa: PLC0415  # optional extra: lazy import

    server: MCPServer = MCPServer(
        name="combolite-selfdoc",
        instructions=(
            "Read combolite's own ADRs from its self-documenting store: get an ADR with its "
            "full body and cross-reference edges, list ADRs, outline one, or search."
        ),
    )
    server.tool(name="adr_get", description="One ADR: metadata + full body + edges.")(get_adr)
    server.tool(name="adr_list", description="Every ADR's metadata (no body).")(list_adrs)
    server.tool(name="adr_outline", description="One ADR's heading outline.")(outline_adr)
    server.tool(name="adr_search", description="Nearest ADRs to a query.")(search_adrs)
    server.tool(name="adr_graph", description="An ADR's cross-reference neighborhood.")(graph_adr)
    server.tool(name="adr_authored_by", description="ADRs a developer authored.")(get_authored_by)
    server.tool(name="adr_can_read", description="ADRs a developer may read.")(get_can_read)
    server.tool(name="adr_authors", description="Developers who authored an ADR.")(get_authors)
    server.tool(name="adr_readers", description="Developers who may read an ADR.")(get_readers)
    server.tool(
        name="adr_readable_targets", description="Repo/enclave targets a developer may read."
    )(get_readable_targets)
    server.tool(
        name="adr_target_readers", description="Developers who may read a repo/enclave target."
    )(get_target_readers)
    return server


def main(argv: list[str] | None = None) -> int:
    """Run the stdio MCP server; return a process exit code.

    :param argv: unused (accepted for a uniform entry-point signature).
    :returns: 0.
    """
    del argv
    build_server().run("stdio")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
