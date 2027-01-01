# Authoring guide — how a doc gets into the self-stored repo

How a piece of documentation (an ADR, the cross-reference graph, metrics, embeddings) lands
in `combolite-selfdoc`, end to end. This is the how-to; the *why* lives in the ADRs it cites
(`docs/adr/`).

## What "self-stored" means

`combolite-selfdoc` stores combolite's own development artifacts **inside a combolite
database**, exercising every data model — so the repo doubles as a functional-test harness
over each ingest/retrieval path (ADR-0001). Three load-bearing facts:

- **The database is the authored source of truth** (the source-of-truth flip, ADR-0013). The
  `docs/adr/*.md` files are a *generated, parity-gated product*; `docs/adr/_authored.ndjson`
  is the *persisted authored store* (committed, canonical text).
- **The `.cdb` is never committed** — it is a git-ignored runtime artifact. The project
  commits *text exports*, not the binary database.
- **External mirrors are retired** (ADR-0013). codebase-memory's `manage_adr` is no longer
  combolite's ADR store; `combolite-selfdoc` is authoritative. Do **not** mirror selfdoc ADRs
  back into codebase-memory.

Access is **facade-only** (ADR-0003): everything goes through the public `cdb_conn_*` CMBQL
facade, never the engine's white-box `src/`. The engine is a dependency, never modified from
here.

## The data-model lanes

One ADR, when ingested, touches several combolite data models at once:

| Model | Store | Holds |
|---|---|---|
| relational | `adr` spine | one row: repo, number, title, status, date, `doc_entry`, slug |
| document | `adr_bodies` | the full markdown body as a **bound-parameter document** — rides overflow pages, so there is **no 8000-char cap** (ADR-0017) |
| graph / link | `$links` | `supersedes` + `references` edges, derived from the body's `ADR-NNNN` citations |
| vector | `adr_vectors` | one embedding per ADR (offline stub by default; a real keyed model via env — ADR-0020) for semantic `search` |
| time-series | `adr_cadence` | one point per ADR at its date — the project's decision cadence |
| enclave | confidential lane | embargoed / confidential ADRs, behind a confidentiality boundary |

## Scenario: adding a new ADR "0022 — Adopt Foo"

### 1. Write the markdown (the human edit surface)

`docs/adr/0022-adopt-foo.md`:

```markdown
# 22. Adopt Foo

## Status
Proposed — 2026-12-31

## Context
... prose that may cite other decisions, e.g. ADR-0018 ...

## Decision
...

## Consequences
...
```

- The `# N. Title` H1 is **mandatory** (the parser keys off it).
- An ADR file is named `NNNN-slug.md` (zero-padded number). The filename is the `slug`.
- `ADR-NNNN` mentions in the body become cross-reference edges automatically.

### 2. Parse

`combolite_selfdoc/parser.py` turns the markdown into an `AdrRecord` — number, title,
status, date, slug, the full markdown, and the extracted `supersedes` / `references` numbers.
Fail-closed: anything it cannot parse (no H1) raises the typed `AdrParseError`, never a bare
exception.

### 3. Ingest into the store

`combolite_selfdoc/ingest.py` writes the record across the lanes in the table above
(relational spine + document body + graph edges + vector + time-series), all through the
facade. The large body rides a **bound parameter**, not a CMBQL string literal, so it is not
subject to any small-literal cap.

### 4. Persist as committed text — refresh the export

```sh
python -m combolite_selfdoc export       # writes docs/adr/_authored.ndjson
```

`_authored.ndjson` is canonical NDJSON: one line per ADR carrying only the **authored inputs**
(`repo`, `number`, `slug`, `markdown`), sorted and stable. Derived fields (title/status/date/
edges) are re-parsed on load, never duplicated.

> **Standing rule (the flip's workflow):** adding or editing *any* ADR `.md` requires a
> re-export, then committing **both** the `.md` and the refreshed `_authored.ndjson`. A
> standing test asserts the committed export regenerates the committed `.md`, so the two can
> never silently diverge.

### 5. Run the gates (deterministic, fail-closed — run locally)

```sh
# fidelity: build a fresh store from the committed .md, regenerate, diff (byte-exact or exit 1)
python -m combolite_selfdoc check

# true drift: build the store from the persisted export, diff vs the committed .md
python -m combolite_selfdoc check --from-export docs/adr/_authored.ndjson

# the full suite (includes the deterministic parser property-fuzz), lint, types
.venv/bin/python3 -m pytest -q
.venv/bin/python3 -m ruff check combolite_selfdoc tests
.venv/bin/python3 -m mypy combolite_selfdoc tests
```

The engine library is resolved by `facade.Conn` (`$COMBOLITE_LIB`, or the umbrella build).
Gates run locally first (the hosted-CI spend hold is in force).

### 6. Read it back / consume it

CLI (JSON, read-only, fail-closed):

```sh
python -m combolite_selfdoc list
python -m combolite_selfdoc get --number 22        # metadata + full body + edges
python -m combolite_selfdoc outline --number 22
python -m combolite_selfdoc search --query "..." --k 5
python -m combolite_selfdoc graph --number 22 --depth 2
```

MCP server (the `manage_adr` replacement an agent calls — ADR-0018):

```sh
pip install -e '.[mcp]'
combolite-selfdoc-mcp        # tools: adr_get / adr_list / adr_outline / adr_search / adr_graph
```

### 7. Regenerate the `.md` from the database (DB is source of truth)

```sh
python -m combolite_selfdoc generate --out /tmp/adr-out
```

### 8. Land it — the git cadence

Branch (`docs_…` / `feat_…` / `test_…`) → **signed** commit (1Password SSH, the GitHub
noreply email, **no AI attribution**) → PR → reviewed, gated merge (squash) → **bump the
umbrella submodule pointer** → `scripts/check-submodule-sync.sh` reports `0 drifted`.

## How non-ADR artifacts get in

Today they are **derived at ingest**, not authored separately:

- **Knowledge / memory graph** = the `$links` cross-reference graph. `ingest.ingest_links`
  extracts `ADR-NNNN` citations from the bodies — there is no separate graph-authoring step.
- **Metrics** = the `adr_cadence` time-series (one point per ADR date).
- **Embeddings** = the `adr_vectors` lane (stub, or a real keyed model via
  `SELFDOC_EMBEDDER=api` — ADR-0020).

### Adding a genuinely new artifact type (a new lane)

To store something not derived from ADRs (e.g. a standalone graph), add a lane following the
same pattern — all facade-only, fail-closed, parity-gated:

1. **Schema + write** in `ingest.py`: facade `create_table` / `create_vector` / `create_*`,
   then a typed insert.
2. **Accessor** in `retrieve.py`: a typed read over the facade primitives.
3. **Persist**: include it in `export` so the authored store round-trips, and extend the
   parity gate if it is part of the committed product.
4. **Consume**: a CLI verb in `cli.py` and/or an MCP tool in `mcp_server.py`.
5. **Prove it**: a deterministic test (and a fail-closed / chaos lever) in `tests/`.

## Fuzzing the parser

The parser is gated per-commit by deterministic property-based fuzz
(`tests/test_parser_fuzz.py`, Hypothesis — ADR-0014). Coverage-guided fuzzing is an on-demand
extra (`fuzz/fuzz_parser.py`, atheris — ADR-0021); see the README "Fuzzing the parser"
section. A crash becomes a committed regression test.

## References

ADR-0001 (self-documenting store), ADR-0002 (six data models), ADR-0003 (facade-only),
ADR-0013 (source-of-truth flip + mirror retirement), ADR-0015/0016/0018 (agent read surface +
MCP), ADR-0017 (no char limit), ADR-0019 (graph traversal), ADR-0020 (keyed embedder),
ADR-0014/0021 (parser fuzzing). The plan is `docs/dev/plan.md`.
