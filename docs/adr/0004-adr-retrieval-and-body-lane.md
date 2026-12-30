# 4. ADR retrieval: spine metadata via the facade; document body via the serve ABI

- Status: Proposed (human review)
- Date: 2026-12-29
- Issues: combolite-selfdoc#6 (retrieval), #8 (large-body / no-char-limit proof),
  combolite-core#188 (facade document-projection gap)
- Qualifies: ADR-0003 (facade-only access) for the document-body read path only (below).

## Context

S2.2 gave selfdoc an ingest path (`ingest.py`): each ADR writes a relational `adr`
**spine** row (addressable metadata, keyed `(repo, number)`) and an `adr_bodies`
**document** body. S3/#6 needs the read side — recover an ADR's metadata and its full
markdown body — the first half of the generator + parity gate and the foundation for the
agent-facing interface (#7).

Building it surfaced a hard facade limitation (combolite-core#188): a document body written
through the facade is **not retrievable by `Field()` projection** — `Scan("adr_bodies")`
projects NULL for every body field, a named-column document `INSERT` is rejected
("malformed"), and only `$entry_id` reads. The write is one-way through the facade. The
relational spine projects cleanly; the document body does not.

ADR-0003 mandates facade-only access. But the facade cannot read what it wrote for the
document model, so the body half of retrieval cannot be done facade-only today.

## Decision

Split retrieval by what the facade can do, and pick the body lane deliberately (owner
decision, 2026-12-29):

1. **Spine metadata — facade lane (#2), now.** `retrieve.py` exposes `get_meta(conn, repo,
   number) -> AdrMeta | None` and `list_adrs(conn, repo=None) -> list[AdrMeta]` over the
   relational spine (`SELECT ... FROM Scan("adr") WHERE number == N`, then disambiguate
   `repo` in Python since the spine key is `(repo, number)`). Fully facade-only,
   ADR-0003-compliant. This ADR's PR lands this half.

2. **Document body — facade lane (#2).** Originally planned as a temporary detour through
   combolite-serve's ABI 0.5 read surface (lane #3) until core#188 landed. In the event,
   **core#188 landed first** (ADR-0042 / combolite-core#189), so the body read goes straight
   onto the preferred facade lane with no serve-ABI detour: `ingest` authors each body with the
   typed document insert `INSERT INTO POOL "adr_bodies" { markdown: $0, title: $1 }`, and
   `retrieve.get_body(conn, repo, number) -> str | None` resolves the spine's `doc_entry` then
   projects `Field("markdown")` from that body (pinned by the `$entry_id` pseudo-field). Fully
   facade-only, ADR-0003-compliant — the "all queries through the facade" rule holds for the
   body path too; the serve-ABI qualification is not needed.

The large-body / no-character-limit proof (#8) — a body far past one page round-tripping
byte-exact — rides the facade lane: a connection opens with a raised `max_record_bytes`
(`ingest.BODY_MAX_BYTES`, the engine's 1 MiB facade cap) so the body pages through document
overflow (ADR-0042). `test_retrieve.test_get_body_large_body` asserts an ~84 KiB body
round-trips. The 8000-char cap was only ever codebase-memory's; combolite has no such limit.

## Consequences

- `retrieve.py` + `test_retrieve.py` land both surfaces (ruff + mypy-strict clean): spine
  metadata (`get_meta`, `list_adrs`, absent -> `None`, ordered/filtered listing) **and** the
  document body (`get_body`, absent -> `None`, plus an ~84 KiB large-body round-trip for #8).
- `ingest` authors bodies via the typed POOL document insert; `Conn` gains `max_record_bytes`
  so a body larger than one page stores (overflow pages, ADR-0042).
- No serve-ABI dependency: the body read is facade-only, so the time-boxed lane-#3 divergence
  this ADR anticipated never had to be taken.
- No core or serve code is modified from selfdoc (ADR-0001 / CLAUDE.md): the facade gap was
  tracked as core#188 and fixed in the engine (ADR-0042 / combolite-core#189), consumed here.
