"""Persist / reload the authored store as a canonical text export (S6c).

The ``.cdb`` is a runtime artifact (gitignored); the project commits **text exports**
instead (ADR-0001 / project rules). This module serializes the authored combolite
store to a deterministic NDJSON file and reloads it, so the export is a committable,
diffable snapshot of the authored content — the persisted authored store.

One NDJSON line per ADR, sorted by ``(repo, number)``, with sorted keys and
``ensure_ascii=False`` so the bytes are stable and reviewable:

    {"markdown": "...", "number": 1, "repo": "selfdoc", "slug": "0001-….md"}

``markdown`` is the ADR's full authored body; ``slug`` is its filename. Everything
else (title/status/date/cross-references) is derived by re-parsing the markdown on
load, so the export carries only the authored inputs, never derived duplicates.
"""

from __future__ import annotations

import json
from pathlib import Path

from .facade import Conn
from .ingest import ingest_adr
from .parser import AdrRecord, parse_adr_text
from .retrieve import get_body, list_adrs


def export_authored(conn: Conn, repo: str) -> str:
    """Serialize ``repo``'s authored ADRs from the store to canonical NDJSON.

    :param conn: an open connection to the authored store.
    :param repo: the repository whose ADRs to export.
    :returns: the NDJSON text (one line per ADR, ``(repo, number)`` order).
    """
    lines: list[str] = []
    for meta in list_adrs(conn, repo):
        body = get_body(conn, repo, meta.number)
        if body is None:
            continue
        record = {"repo": meta.repo, "number": meta.number, "slug": meta.slug, "markdown": body}
        lines.append(json.dumps(record, ensure_ascii=False, sort_keys=True))
    return "".join(line + "\n" for line in lines)


def parse_export(ndjson: str) -> list[AdrRecord]:
    """Parse an NDJSON authored export into :class:`AdrRecord` objects.

    Each line's ``markdown`` is re-parsed (with ``slug`` as the source path) so the
    record's derived fields match what parsing the committed ``.md`` would give.

    :param ndjson: the export text.
    :returns: the parsed records, in file order.
    :raises ValueError: on a malformed line or a missing required key.
    """
    records: list[AdrRecord] = []
    for raw in ndjson.splitlines():
        line = raw.strip()
        if not line:
            continue
        obj = json.loads(line)
        try:
            repo, slug, markdown = obj["repo"], obj["slug"], obj["markdown"]
        except (KeyError, TypeError) as exc:
            raise ValueError(f"malformed export line: {exc}") from exc
        records.append(parse_adr_text(markdown, repo, source_path=slug))
    return records


def load_authored(conn: Conn, ndjson: str) -> list[AdrRecord]:
    """Load an NDJSON authored export into ``conn`` (schema must already exist).

    :param conn: an open connection with the spine + body schema created.
    :param ndjson: the export text.
    :returns: the loaded records.
    """
    records = parse_export(ndjson)
    for rec in records:
        ingest_adr(conn, rec)
    return records


def read_export(path: str | Path) -> str:
    """Read an NDJSON export file as text.

    :param path: the export file path.
    :returns: its contents.
    """
    return Path(path).read_text(encoding="utf-8")
