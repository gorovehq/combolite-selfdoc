# 6. Regenerator and the round-trip parity gate (S3b)

- Status: Proposed (human review)
- Date: 2026-12-30

## Context

ADR-0001 makes combolite the authored source: the committed `docs/adr/*.md` are
reproducible from the database, and round-trip parity is a deterministic gate
(`topic-deterministic-gates`) — author in the DB, regenerate `.md`, diff against
committed, fail closed on a mismatch. S3a landed retrieval (`retrieve.py`: spine
metadata, body markdown, listing). S3b is the regenerator plus that gate.

The `adr_bodies` document store holds each ADR's **full source text verbatim**
(`parser` sets `markdown` to the whole file), so regeneration of a file's content
is the body read-back, and parity is a byte-exact string compare. Two questions
had to be settled: how a regenerated file is matched to its committed counterpart,
and how the `$links` graph is read back.

## Decisions

- **Regenerator = body read-back.** `generator.regenerate(conn, repo, number)`
  returns the stored body — byte-identical to the committed file when the
  round-trip is faithful. `regenerate_all` maps every ADR number in a repo to its
  body.
- **Parity is matched by `(repo, number)` on content, not filename.** The
  committed filename/slug is not in the ADR-0002 schema, so regenerating the exact
  file *path* from the DB is deferred (it needs the source filename stored). The
  stated S3 property — regenerated *content* == committed content — is independent
  of the path, so `parity_report` parses each committed `NNNN-*.md`'s number,
  regenerates that ADR's body, and compares bytes. It reports each file that is
  absent from the store or whose content differs.
- **The gate is the pytest suite** (`tests/test_parity.py`). selfdoc has no
  separate CI/shell gate harness; the test suite is the enforcement point. A
  non-empty `parity_report` fails the test (fail-closed). Per
  `topic-deterministic-gates`, the oracle is chaos-validated: tests prove it goes
  **red** on a content drift (a committed file diverging from its stored body) and
  on a dropped ADR (committed but absent from the store). This is the real teeth —
  it catches a body-lane truncation, re-encoding, or a silently altered/missing
  ADR.
- **`$links` read-back uses the engine `traverse` operator, not `Scan("$links")`.**
  The `$links` store is scannable but its edges expose no `$from`/`$to`/`$type`
  pseudo-fields to project; `$depth` is the hop count. Graph read-back is the
  `Scan("store") | traverse(link:, dir:, min:, max:)` pipeline (combolite-core
  TRAVERSE, by link-type *name*). This was confirmed reachable through the facade,
  so it is **not** a core gap — it is the next slice (S3c), not a blocker for S3b.

## Consequences

- The committed corpus is now provably reproducible from the DB, byte-exact, with
  a gate that is known to fail on corruption — the ADR-0001 parity mandate is met
  for content. This ADR, once committed, is itself covered by that gate (dogfood).
- DB→exact-file-path regeneration (writing the committed filenames) and the S3c
  graph read-back remain open; both are tracked in `docs/dev/plan.md`.
