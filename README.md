# combolite-selfdoc

combolite's **self-documenting data store**: combolite dogfooding itself as the durable,
authored source for its own development artifacts — ADRs, the knowledge-graph of
cross-references, metrics — the same way combolite is the durable substrate inside the
JEV SSDLC stack.

The store deliberately exercises **every combolite data model** (document, relational,
vector, time-series, graph/link, enclave), so it doubles as a **functional-test harness**
over every ingest and retrieval point.

- The `.cdb` database is a **runtime artifact** (gitignored), not committed.
- The committed, versioned product is the **generated `docs/adr/*.md`** emitted from the
  database — combolite is the authored source.

See `docs/adr/0001-combolite-self-documenting-store.md` for the architecture decision and
`docs/dev/plan.md` for the sliced delivery plan. **New to authoring?** Start with
`docs/authoring-guide.md` — how a doc (ADR, graph, metrics) gets into the self-stored repo,
end to end.

## Generate / verify (CLI)

The database is the authored source; `docs/adr/*.md` is a generation output guarded by a
deterministic round-trip parity gate (`docs/adr/0009`–`0011`). The engine library is found
via `$COMBOLITE_LIB` or the umbrella build.

```sh
# Run the parity gate (fail-closed: exit 1 on a mismatch or an unprocessable corpus).
python -m combolite_selfdoc check

# Regenerate the ADR files from the database into a directory.
python -m combolite_selfdoc generate --out /tmp/adr-out
```

The **persisted authored store** is `docs/adr/_authored.ndjson` (a committed, canonical
text export — the `.cdb` itself is a gitignored runtime artifact). Authoring workflow:
edit/add a `docs/adr/NNNN-*.md`, refresh the export, and commit both; the `--from-export`
check then guards against drift between the two.

```sh
# Refresh the persisted authored store after editing an ADR.
python -m combolite_selfdoc export

# True-drift gate: verify the committed .md matches the persisted export (fail-closed).
python -m combolite_selfdoc check --from-export docs/adr/_authored.ndjson
```

## Agent read surface

An agent reads ADRs from the authored store (the `manage_adr` replacement — no
8000-char body cap) through JSON-emitting, read-only, fail-closed verbs:

```sh
python -m combolite_selfdoc list                 # all ADRs' metadata (JSON array)
python -m combolite_selfdoc get --number 13      # one ADR: metadata + full body + edges
python -m combolite_selfdoc outline --number 13  # heading tree (level/text/line)
python -m combolite_selfdoc search --query "..." --k 5  # nearest ADRs (number/title/slug/score)
python -m combolite_selfdoc graph --number 13 --depth 2  # cross-reference neighborhood (nodes + edges)
python -m combolite_selfdoc authored-by --dev alice      # ADRs a developer authored (JSON)
python -m combolite_selfdoc authors --number 13          # developers who authored an ADR (JSON)
python -m combolite_selfdoc can-read --dev alice         # ADRs a developer may read (modeled)
python -m combolite_selfdoc readers --number 13          # developers who may read an ADR (modeled)
python -m combolite_selfdoc readable-targets --dev alice # repo/enclave targets a developer may read
python -m combolite_selfdoc target-readers --kind repo --name combolite-core  # who may read a target
```

`get` includes the ADR's `supersedes`/`superseded_by`/`references` edges. A missing ADR exits
non-zero.

The `authored-by` / `authors` / `can-read` / `readers` verbs (ADR-0022) read the multi-rights
lane: authorship comes from each ADR's optional `## Authors` section (a comma/newline list of
developer handles). Access (`can-read`/`readers`) is **modeled, not enforced** — the verbs
report recorded grants; enforcement is a consumer's job.

**Committed grant data (ADR-0029).** `can_read_target` grants live in `docs/rights/targets.md`
(`## <kind>:<name>` headings + `Readers:` lines; ADR-0028), read automatically, so
`readable-targets` / `target-readers` return the seeded grants. Authorship is **git-derived**
(git is the record; the sole first-party author is `0xb007ab1e`) via the opt-in fallback —
`docs/rights/authors.map.json` maps the git email to the handle, and reads surface it only when
enabled (ADR-0026 keeps the default hermetic):

```sh
SELFDOC_GIT_AUTHORSHIP=1 SELFDOC_AUTHOR_MAP=docs/rights/authors.map.json \
  python -m combolite_selfdoc authored-by --dev 0xb007ab1e   # all ADRs (git-derived)
```

`search` uses a deterministic **offline stub** embedder by default (lane-proof, not semantic).
For real semantic search, point it at an OpenAI-compatible embeddings endpoint via the
environment (the key comes from your secret store / a git-ignored `.env`, never committed):

```sh
export SELFDOC_EMBEDDER=api
export SELFDOC_EMBED_ENDPOINT=https://api.example.com/v1/embeddings
export SELFDOC_EMBED_MODEL=text-embedding-3-small
export SELFDOC_EMBED_DIMS=1536
export SELFDOC_EMBED_API_KEY=...        # from the secret manager, not the repo
```

### MCP server

The same read surface is exposed as an MCP server — combolite as the ADR store an agent
calls instead of `manage_adr` (no 8000-char cap). Install the extra and run it:

```sh
pip install -e '.[mcp]'
combolite-selfdoc-mcp          # stdio MCP server
# tools: adr_get / adr_list / adr_outline / adr_search / adr_graph
#        adr_authored_by / adr_can_read / adr_authors / adr_readers   (ADR-0022 multi-rights)
```

Point an MCP-speaking agent (or the `workflow-knowledge-base` rule) at it. Read-only,
facade-only.

## Fuzzing the parser

The ADR parser is gated per-commit by deterministic property-based fuzz
(`tests/test_parser_fuzz.py`, Hypothesis). Coverage-guided fuzzing is an on-demand extra
(atheris needs libFuzzer/clang; not in CI):

```sh
pip install -e '.[fuzz]'
mkdir -p fuzz/corpus && cp docs/adr/[0-9]*.md fuzz/corpus/   # seed a copy (keep docs/adr clean)
python fuzz/fuzz_parser.py -max_total_time=60 fuzz/corpus    # corpus grows here (git-ignored)
```

A crash becomes a committed regression test. (Hosted scheduling is deferred under the CI hold.) Writing an ADR stays file-based (edit the `.md`, run
`export`, commit both).

## Contributing, security, API docs

- **Contributing:** [`CONTRIBUTING.md`](CONTRIBUTING.md) — issue-first, branch/commit conventions, and the gate commands.
- **Security:** [`SECURITY.md`](SECURITY.md) — report vulnerabilities privately (never a public issue).
- **Local env:** copy [`.env.example`](.env.example) to `.env` (git-ignored); placeholders only, no secrets.
- **API docs:** `pip install -e '.[docs]' && scripts/docs.sh` renders the docstrings to `docs/api/` (a build artifact, not committed).

> Status: S0 scaffold. The all-facets ingest pipeline depends on combolite-core's public
> facade query surface (CMBQL / `cdb_exec.h`, facade slice F1).
