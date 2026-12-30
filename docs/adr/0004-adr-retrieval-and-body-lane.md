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

2. **Document body — serve ABI 0.5 lane (#3), next; core#188 later; converge.** The body is
   recovered through combolite-serve's ABI 0.5 read surface (`cdbs_row_scan_next` +
   the Python `value.decode`, serve ADR-0015/0016): scan `adr_bodies`, decode each row's raw
   `cdb_value` object, take the body field. This is **lane #3** of ADR-0001's access priority
   — a combolite public interface, not direct core `src/` access — so it does not reopen the
   "no direct queries" prohibition; it does **qualify** ADR-0003's "all queries through *the
   facade*" for this one path, because the facade cannot serve it. In parallel, core#188 is
   fixed so the **preferred facade lane also reads document bodies**; once it lands, the body
   read converges back onto the facade and the serve-ABI dependency can retire.

The large-body / no-character-limit proof (#8) — a `> 8 KB` and `> 64 KB` body round-tripping
byte-exact, with a chaos red->green lever — rides on lane #2 of the body read (the serve ABI),
since that is the lane that can actually read a body back. The 8000-char cap was only ever
codebase-memory's; combolite pages large bodies through document overflow.

## Consequences

- `retrieve.py` + `test_retrieve.py` land the metadata surface now (ruff + mypy-strict clean):
  `get_meta`, `list_adrs`, absent -> `None`, ordered/filtered listing.
- Document-body retrieval and the #8 proof are the next slice, on the serve ABI lane; they are
  blocked on neither core#188 nor a facade change.
- selfdoc temporarily depends on the serve ABI `.so` for body reads (a second lane). This is a
  deliberate, time-boxed divergence from strict facade-only, recorded here and converged once
  core#188 lands.
- No core or serve code is modified from selfdoc (ADR-0001 / CLAUDE.md): the facade gap is
  tracked as core#188 against the engine.
