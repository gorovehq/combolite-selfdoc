# combolite-selfdoc — delivery plan

Sliced plan for the self-documenting store (see `docs/adr/0001-combolite-self-documenting-store.md`).
Each slice is reviewed before the next starts. Gated actions (remote repo, push, umbrella
wire, GitHub issue/board, deploy) are surfaced for approval, never taken autonomously.

## Dependency

Per **ADR-0003** (facade-only access) + `docs/dev/facade-create-analysis.md`: facade F1
(read query) is **done** (combolite-core#164 closed). **F2 — facade authoring surface
(`cdb_conn_exec` + `cdb_conn_create_table`/`_vector`, Approach A) is DONE** (combolite-core
#165 / PR #167, ADR-0039), and typed-column CMBQL writes landed too: `INSERT INTO TABLE t
(cols) VALUES (...)` now populates typed columns (combolite-core#166 / PR #168, ADR-0040).
**S2 is unblocked** — the relational spine, document and vector stores are all authored
through the facade. Approach B (full CMBQL typed DDL, via core#10) remains the end goal.

## Slices

- **S0 — scaffold (this drive).** Local staging repo, CLAUDE.md, README, ADR-0001, this
  plan, `.gitignore`. Then (gated) create the gorovehq remote, push, wire as umbrella
  submodule, stand up tracker + project board, file the tracking issue.
- **S1 — ADR schema design (all 6 models).** DONE — `docs/adr/0002-adr-storage-schema.md`.
  Relational `adr` spine (PK `(repo,number)`) + document bodies + `$links` cross-reference
  graph + `adr_vectors` + `adr_cadence` time-series + `embargoed` enclave; grounded in the
  real core APIs/CMBQL EBNF. Key findings: CMBQL has no `CREATE TABLE` (typed schema is
  C-API `cdb_table_create`); document entries are id-keyed so the relational spine does
  by-number lookup; no time-series percentile; enclave↔public link wiring deferred to an
  S2 verify.
- **S2 — ingest pipeline (F2 unblocked).** Parse `docs/adr/*.md` → write to the DB via the
  facade/CMBQL lane. Exercises document + relational + graph ingest.
  - **S2.1 — facade lane (DONE).** `combolite_selfdoc/facade.py` ctypes binding to the
    public `cdb_conn_*` ABI (lane #2) + lane smoke tests: relational spine `create_table`,
    typed col-list INSERT read-back, document store, fail-closed (unknown column, malformed
    statement). `pyproject.toml` with ruff/mypy/pytest gates (all green). The `.so` is the
    `studio-cuda` preset's `libcombolite.so` (GPU-accelerated vector work, Pascal sm_61
    included; needs nvcc), with the `studio-cpu` build as the no-GPU fallback — `_find_library`
    prefers an accelerated build when present, and the ABI is identical across presets.
  - **S2.2a — ADR parser + spine/body ingest (DONE).** Parse `docs/adr/*.md` into the
    ADR-0002 schema and write the relational spine row + document body (`parser.py`,
    `ingest.py`; retrieval in `retrieve.py`).
  - **S2.2b — `$links` cross-reference graph (DONE).** The parser extracts
    cross-references into `AdrRecord.supersedes` / `.references`; `ingest.ingest_links`
    ensures the `supersedes` / `references` link types (idempotent) and authors a
    `LINK <type> FROM spine:src TO spine:dst` edge per reference (dangling targets
    skipped). The ADR node is the relational **spine row** (store id from
    `create_table`, entry id via `$entry_id`), refining ADR-0002 §3. The core facade
    gap (recover a link-type id by name) is closed — `cdb_conn_create_link_type` /
    `cdb_conn_link_type_id` (core ADR-0044, combolite-core#194), bound in `facade.py`.
    See `docs/adr/0005-xref-ingest-and-facade-link-gap.md`.
- **S3 — retrieval + generator + parity gate.** Read the DB; regenerate `docs/adr/*.md`;
  deterministic round-trip parity gate (generated == committed, fail-closed).
  - **S3a retrieval DONE** (`retrieve.py`): spine metadata, body markdown, listing.
  - **S3b generator + parity gate DONE** (`generator.py`, `tests/test_parity.py`): the
    `adr_bodies` store holds each ADR's full source verbatim, so `regenerate` is the body
    read-back and `parity_report` is a byte-exact compare, matched by `(repo, number)` on
    content. The pytest gate is green on the committed corpus and chaos-proves it goes red on
    content drift and on a dropped ADR. (Filename/slug is not in the schema, so DB->exact
    file *path* regeneration is a later slice; the content-parity property is independent.)
  - **S3c graph-traversal readback (BLOCKED on combolite-core#196).** The read path is the
    engine `Scan("store") | traverse(link:, dir:, min:, max:)` operator (NOT `Scan("$links")`
    projection -- edges carry no `$from`/`$to` pseudo-fields; `$depth` is the hop). Through the
    facade (`cdb_conn_query`) it returns the `Scan` seed rows instead of the reached neighbours
    and never populates `$depth` -- the wire/exec path works, so it is a facade-surface gap
    (core#196, like #194). A strict-xfail tripwire (`tests/test_graph_readback.py`) encodes the
    intended behaviour and flips red when the fix lands; `retrieve.get_links` + the real
    read-back land then. See ADR-0007.
- **S4 — vector + time-series + enclave.** Semantic ADR search; decision-cadence series;
  embargoed-ADR enclave. Closes the remaining ingest/retrieval points.
- **S5 — lanes #3/#1/#4.** Extend serve's ABI per model (the JEV-stack Python lane);
  interim studio `binding.py` harness; direct C functional-test harness.
- **S6 — source-of-truth flip.** DB becomes authored source; `.md` generation-only;
  external mirrors (codebase-memory, file memory) retire once parity holds.

## Seed data

The first ingest corpus is the existing combolite ADR set and the cross-reference map
already indexed in the `codebase-memory` stores: core ADRs 0001–0038, serve ADRs
0001–0013, the core ⇄ serve / JEV-stack / Larder cross-references, and the
`combolite-jev-xref` relationships.
