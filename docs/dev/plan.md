# combolite-selfdoc — delivery plan

Sliced plan for the self-documenting store (see `docs/adr/0001-combolite-self-documenting-store.md`).
Each slice is reviewed before the next starts. Gated actions (remote repo, push, umbrella
wire, GitHub issue/board, deploy) are surfaced for approval, never taken autonomously.

## Dependency

The all-facets pipeline is gated on **combolite-core facade F1** (`cdb_exec.h` / public
CMBQL query), lane #2. Slices S2+ cannot complete until it lands. S0/S1 are independent.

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
- **S2 — ingest pipeline (blocked on core facade F1).** Parse `docs/adr/*.md` → write to
  the DB via the facade/CMBQL lane. Exercises document + relational + graph ingest.
- **S3 — retrieval + generator + parity gate.** Read the DB → regenerate `docs/adr/*.md`;
  deterministic round-trip parity gate (generated == committed, fail-closed).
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
