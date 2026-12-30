# 7. $links graph read-back blocked on the facade traverse gap (S3c)

- Status: Proposed (human review)
- Date: 2026-12-30

## Context

S3c reads the `$links` cross-reference graph back: given an ADR, recover the ADRs
it supersedes / references (authored in S2.2b). The engine's graph read primitive
is the `traverse` operator — `Scan("store") | traverse(link:, dir:, min:, max:)` —
reached nodes streamed with a shortest-hop `$depth` (`src/cdb_exec.c`
`traverse_next`). Edges are **not** projectable from `Scan("$links")` (they expose
only `$id`; no `$from`/`$to`/`$type`), so `traverse` is the intended read path.

As a facade-only consumer (ADR-0003), selfdoc reaches `traverse` only through
`cdb_conn_query` (CMBQL text). Probing that path shows it does **not** execute the
walk: a `SELECT … FROM Scan(store) WHERE … | traverse(…)` returns the child
`Scan`'s **seed** rows, and `$depth` is never populated.

```
SELECT number, Field("$depth")
FROM Scan("adr") WHERE number == 28
   | traverse(link: "supersedes", dir: "fwd", min: 1, max: 1)
-- expected: (24, 1)   [the reached node]
-- actual:   (28, None) [the seed, unfiltered]
```

The low-level wire/exec path works (`test_exec_traverse_live.c`), so the defect is
in the CMBQL-text → `cdb_conn_query` surface, not the operator. Filed as
**combolite-core#196** (a facade-surface gap over a working engine primitive, like
the #194 link-type-id gap).

## Decisions

- **S3c graph read-back is deferred, blocked on combolite-core#196.** We do not ship
  a `retrieve.get_links` that would return wrong data; the read API lands when the
  engine path is fixed.
- **A strict-xfail tripwire encodes the intended behaviour**
  (`tests/test_graph_readback.py`): it authors a `supersedes` edge and asserts the
  traverse query returns the reached neighbour at `$depth == 1`. It `xfail`s on
  today's engine; when core#196 is fixed and the `.so` rebuilt, it `XPASS`es, and
  `strict=True` turns that into a failure — a deterministic signal to finish S3c.
  (`topic-deterministic-gates`: the gap cannot silently reopen, and the fix cannot
  silently land unnoticed.)
- **Authoring is unaffected.** S2.2b edge-authoring (`ingest.ingest_links`) and the
  `$links` row-count readback remain correct; only neighbour/field projection via
  `traverse` is blocked.

## Consequences

- The `$links` model is write-complete but not yet read-complete through the facade;
  S3 content parity (S3b) is unaffected (it does not use the graph).
- When core#196 lands: add `retrieve.get_links` (supersedes/references neighbours by
  `(repo, number)`), convert the tripwire into a real read-back test, and close S3c.

## Update (2026-12-30): unblocked and shipped (S3c done)

The facade gap is fixed — combolite-core ADR-0045 (#198) makes `SELECT … FROM Scan(s)
| traverse(…)` execute through `cdb_conn_query`. `retrieve.get_links` (+ `get_supersedes`
/ `get_superseded_by` / `get_references`) now reads the `$links` graph back: seed the
exact spine row by `$entry_id`, traverse one hop, and map each reached `$entry_id` to its
`AdrMeta`. Reached nodes are read via `$entry_id` rather than projecting their relational
columns over traverse (that ergonomic path is the core#197 enhancement). The strict-xfail
tripwire is replaced by real read-back tests in `tests/test_graph_readback.py`. Needs the
`.so` on core >= `7930100`. S3c is complete.
