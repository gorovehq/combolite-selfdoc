# combolite-selfdoc — project rules

> Inherits the master SSDLC ruleset (~/.claude/CLAUDE.md) automatically.
> A sibling consumer of the combolite engine; keeps governance/tooling logic out of the
> core (the core engine is a dependency, never modified from here).

## Applied rule modules
@~/.claude/rules/lang-python.md
@~/.claude/rules/std-owasp-proactive.md
@~/.claude/rules/std-cwe.md
@~/.claude/rules/std-supplychain.md
@~/.claude/rules/topic-testing.md
@~/.claude/rules/topic-deterministic-gates.md
@~/.claude/rules/topic-documentation.md
@~/.claude/rules/workflow-cicd.md
@~/.claude/rules/workflow-dogfood-studio.md

## What this is
A self-documenting data store: combolite stores combolite's own dev artifacts (ADRs,
knowledge-graph cross-references, metrics) and, by exercising every data model, doubles
as a functional-test harness over every ingest/retrieval point. See
`docs/adr/0001-combolite-self-documenting-store.md`.

## Project-specific rules
- **combolite is the authored source.** `docs/adr/*.md` are **generated from the database**,
  not hand-authored once the generator + parity gate land (ADR-0001 S3/S6). Until then,
  the in-repo `.md` remain source of truth transitionally.
- **The `.cdb` is a runtime artifact, never committed** (gitignored). The committed,
  versioned product is the generated `docs/adr/*.md` and other text exports.
- **Round-trip parity is a deterministic gate** (`topic-deterministic-gates`): author in
  the DB → generate `.md` → diff vs committed; mismatch fails closed.
- **Exercise all facets.** Every combolite data model (document, relational, vector,
  time-series, graph/link, enclave) is used, so each ingest/retrieval path is tested.
- **Access lanes, in priority order** (ADR-0001): core facade + CMBQL (#2, prerequisite);
  serve ABI per model (#3); studio `binding.py` (#1); direct C harness (#4). serve's
  current KV-only ABI backs the document lane only.
- **Engine is a dependency.** Never modify combolite-core/serve from here; file an issue
  against the engine repo (e.g. the facade-F1 dependency).
- **No AI attribution in commits/PRs** (umbrella convention); attribution lives in
  `ATTRIBUTIONS.md`. Commit author email: the GitHub noreply address.
- **Secrets** (any embedding-model or API keys) come from a git-ignored `.env` / the
  secret manager, never committed.
