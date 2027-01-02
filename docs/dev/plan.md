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
  - **S3c graph-traversal readback (DONE).** `retrieve.get_links(conn, repo, number, link_type,
    direction)` (+ `get_supersedes` / `get_superseded_by` / `get_references`) reads the `$links`
    graph back via the engine `Scan("adr") WHERE $entry_id == <seed> | traverse(link:, dir:,
    min:1, max:1)` operator: seed the exact spine row by `$entry_id`, map each reached
    `$entry_id` back to its `AdrMeta`. The facade-surface gap (core#196: a trailing pipe after
    `SELECT ... FROM` was dropped) was fixed in combolite-core ADR-0045 (#198); this needs the
    `.so` on core >= `7930100`. Reached rows are read via `$entry_id` (not relational-column
    projection over traverse, which is the core#197 enhancement). `tests/test_graph_readback.py`
    now asserts the real read-back (replacing the strict-xfail tripwire). See ADR-0007.
- **S4 — vector + time-series + enclave.** Semantic ADR search; decision-cadence series;
  embargoed-ADR enclave. Closes the remaining ingest/retrieval points. Facade-support survey
  + order in ADR-0008.
  - **S4a — vector (`adr_vectors`, semantic search). DONE.** `facade.create_vector` +
    `Vector` param (binary-wrapped for `vec_insert`, raw for `VectorSearch near:`) + query-param
    bind (`cdb_query_bind`). `embed.StubEmbedder` (deterministic, offline — hermetic tests; a real
    model is a pluggable `Embedder`). `ingest.ingest_vectors` embeds each ADR, `vec_insert`s it,
    and records `(vec_entry, repo, number)` in `adr_vec_map`. `retrieve.semantic_search` runs
    `VectorSearch(near: $0)` and maps hits back via the map. Needed a core fix:
    `VectorSearch near:` only accepted a compile-time literal — fixed in combolite-core #200 /
    ADR-0046 (bound-param near). **Open gap:** `vec_insert` CMBQL can't carry provenance
    (`src_store`/`src_entry`); the consumer-side `adr_vec_map` stands in until a core 4-arg form
    lands (file against core).
  - **S4b — time-series (`adr_cadence`, decision cadence). DONE (2026-12-31).** The core
    blockers (#202) were fixed in two core PRs: #205/ADR-0047 added the TS authoring surface
    (`cdb_conn_create_ts_store`/`cdb_conn_create_ts_series` with a field schema, and the
    `APPEND … VALUE` object-encode fix), and #207/ADR-0048 added the `TimeSeries(store:, series:,
    from:, to:)` leaf query source exposing each point's `$timestamp`. Consumer side:
    `facade.create_ts_store`/`create_ts_series` + `ConnTsField`/`ConnTsConfig` mirrors;
    `ingest.ingest_cadence` appends one point per ADR at its date (epoch-second + ADR-number
    sub-day offset so same-day ADRs stay distinct); `retrieve.cadence_points` reads raw
    `$timestamp`s and `retrieve.cadence_count` counts decisions in a `[from, to)` window
    in-engine (`TimeSeries | aggregate(count(*))`). `tests/test_cadence.py` (4 tests) green.
    Deferred (not needed for cadence): CMBQL `DOWNSAMPLE` agg-selection and TS field-value
    projection (count-in-range covers cadence; cf. core #197).
  - **S4c — enclave (`embargoed`, encryption-at-rest). DONE (2026-12-31).** Core #203 was fixed in
    PR #208 / ADR-0049 (security-audited: APPROVE, F2 env://-only hardening, F1 → core #209): key
    provisioning via `master_key_uri` on `cdb_conn_config`, and three typed facade primitives
    (`cdb_conn_create_enclave` returning the id, `_open_enclave`, `_create_enclave_store`, document
    only). Consumer side: `facade.Conn(master_key_uri=…)` + `create_enclave`/`open_enclave`/
    `create_enclave_store`; `ingest.ensure_embargo_schema` (create + open the enclave, a document
    store inside it, and a plaintext meta table holding the enclave id for reopen) +
    `ingest.ingest_embargoed` (author `{repo, number, markdown}` bodies, encrypted at rest);
    `retrieve.open_embargo` + `retrieve.get_embargoed` (read back once the enclave is open). The
    enclave key is an `env://` reference; the facade accepts only that scheme. `tests/
    test_enclave_lane.py` (4) green, incl. the fail-closed property (read without the enclave open →
    `CDB_E_SECURITY`) and the no-key / non-env-scheme rejections.

> **S4 COMPLETE (2026-12-31). All 6 of 6 models are dogfooded end to end** — document, relational,
> graph, vector, time-series, enclave. Each got a core facade path, the last three built this
> campaign (#205/#207 time-series, #208 enclave). The facade-reachability pattern held across every
> model (#194 link-type, #196 traverse, #199 vector near:, #205/#207 time-series, #208 enclave): the
> engine was complete; the public facade was where consumer access was won.
- **S5 — lanes #3/#1/#4.** Extend serve's ABI per model (the JEV-stack Python lane);
  interim studio `binding.py` harness; direct C functional-test harness.
  - **S5.1 — serve-lane foundation (DONE, 2026-12-31).** `combolite_selfdoc/serve.py`:
    a ctypes binding to the serve C ABI (`cdbs_*` in `libcdbs_abi.so`), the second
    access lane. This slice binds the store lifecycle (`ServeStore.open`/`open_keyed`/
    `close`), the KV document lane (`kv_put`/`get`/`delete`/`cas`/`count`/`keys`), and
    the 0.5 inspection surface (`collections()` + `scan_rows()`). The serve per-model
    ABI (`cdbs_*` 0.6→0.11) was built this campaign in combolite-serve (serve ADR-0017
    →0023). ADR-0009; `tests/test_serve_lane.py` (12); build dep `libcdbs_abi.so`
    (skips if unbuilt). Next S5.x: per-model serve lanes (graph/vector/ts/relational/
    enclave), then lanes #1 (studio binding) / #4 (direct C harness).
  - **S5.2 — serve relational lane (DONE, 2026-12-31).** `serve.py` + the serve ABI
    0.9: `create_table` (typed `Column`s, catalog-assigned field ids via `Table`) +
    `table_insert` (`{field_id: value}`, Python-typed via `_set_value`, field order
    irrelevant); read-back via the 0.5 `scan_rows`. ADR-0009 update; `tests/
    test_serve_relational.py` (7); full suite 71.
  - **S5.3 — serve graph lane (DONE, 2026-12-31).** `serve.py` + the serve ABI 0.6:
    `define_link_type` / `find_link_type` / `ensure_link_type`, `link_add` (dup →
    False) / `link_remove` (absent → False), `links(entry, direction, type)` +
    `scan_links()`; `Link` record + `LINK_*` consts. ADR-0009 update; `tests/
    test_serve_graph.py` (7); full suite 78.
  - **S5.4 — serve vector lane (DONE, 2026-12-31).** `serve.py` + the serve ABI 0.7 +
    0.10: `create_vector` (f32) / `create_vector_typed` (`VEC_ELEM_*`), `vec_insert` /
    `vec_search` (f32) and `vec_insert_raw` / `vec_search_raw` (typed); `VecHit` record
    + `VEC_*` consts; `_register` split into `_register_vec` (lint-gate-driven). ADR-0009
    update; `tests/test_serve_vector.py` (7); full suite 85.
  - **S5.5 — serve time-series lane (DONE, 2026-12-31).** `serve.py` + the serve ABI
    0.8: `create_timeseries`, `ts_series` (create/lookup → `(id, created)`), `ts_append`
    (atomic point batch), `ts_range` (generator over half-open `[from, to)`, oldest
    first, auto-paged on `next`); `TS_*` consts; `_register_ts` helper. ADR-0009 update;
    `tests/test_serve_timeseries.py` (7); full suite 92.
  - **S5.6 — serve enclave lane (DONE, 2026-12-31) — serve lane complete.** `serve.py`
    + the serve ABI 0.11: `enclave_create` / `enclave_open` /
    `enclave_create_doc_store` / `enclave_doc_put` / `enclave_doc_get` (needs a
    master-keyed `open_keyed` store; `env://` key refs; without a key → `SECURITY`);
    `_register_enclave`. Confidentiality boundary tested (public scan/catalog refuse the
    enclave store). ADR-0009 update; `tests/test_serve_enclave.py` (6); full suite 98.
    **The serve-ABI Python lane now covers all six models.** Next: lanes #1 (studio
    `binding.py`) / #4 (direct C harness), then S6.
- **S6 — source-of-truth flip (COMPLETE, 2026-12-31).** DB is the authored source;
  `.md` is a parity-gated generation product; the external mirrors are retired.
  - **S6a — filename in schema + file generation (DONE, 2026-12-31).** Closes the S3b
    gap (slug not stored → no exact-path regen). Added a `slug` spine column (committed
    filename; `AdrRecord.slug` from the source path; carried through ingest → `AdrMeta`);
    `generator.write_files(conn, out_dir, repo)` regenerates the exact files from the DB;
    `parity_report` now guards the **path** (stored slug == filename) as well as content.
    ADR-0010; `tests/test_generate_files.py` (3, incl. a rename chaos lever); full suite
    101. Lanes #1 (studio `binding.py`) / #4 (C harness) dropped — ADR-0003 facade-only
    deprecated them (white-box `src/`). Next S6: a `generate` entry point / parity-gate CI
    wiring, then mirror retirement once parity holds.
  - **S6b — generate / parity-gate CLI (DONE, 2026-12-31).** `python -m combolite_selfdoc`
    (console script `combolite-selfdoc`): `check` (parity gate as a fail-closed command —
    exit 1 on mismatch or an unprocessable corpus, 0 clean) and `generate --out` (regen
    files from the DB via `write_files`). A fidelity gate (rebuilds from committed each
    run); true hand-edit-drift detection needs a persisted authored store (next slice) and
    the docstring says so. ADR-0011; `tests/test_cli.py` (4, malformed-ADR chaos lever);
    README usage; full suite 105. Next S6: persist the authored store so `check` guards
    true drift, then mirror retirement once parity holds.
  - **S6c — persisted authored store (DONE, 2026-12-31).** `export.py` serializes the
    store to canonical NDJSON (`docs/adr/_authored.ndjson`; authored inputs only — repo/
    number/slug/markdown; derived fields re-parsed on load). CLI `export`, `check
    --from-export` (**true-drift** gate: committed `.md` vs the persisted export, fail-
    closed), `generate --from-export`. A standing test keeps the committed export and
    `.md` in parity (adding ADR-0012 required re-exporting — the workflow exercising
    itself). ADR-0012; `tests/test_export.py` (5, hand-edit chaos lever); full suite 110.
  - **S6d — retire the external mirrors (DONE, 2026-12-31) — S6 COMPLETE.** The parity
    gate is green on content (S3b) + path (S6a) + true-drift (S6c), the condition ADR-0001
    set for demoting the external stores. ADR-0013 declares the in-repo authored store
    (`docs/adr/*.md` + `_authored.ndjson`, parity-gated) the authoritative queryable source
    of truth for combolite's own ADRs; codebase-memory `manage_adr` + file-memory mirrors
    are retired to stopgap (demoted, not deleted — deletion is a separate confirmed step).
    `memory-graph` untouched. Project-specific relaxation of `workflow-knowledge-base`.
    No code change; the previously-owed codebase-memory ADR mirror is moot. Full suite 110.
- **Hashed dependency lockfile (DONE, 2027-01-02) — selfdoc#60, ADR-0034.** Last owed #60 gate. `requirements/dev.lock` = hash-pinned transitive closure of the dev extra (gate tooling; 70 pkgs, sha256 per artifact) via `pip-compile --generate-hashes --allow-unsafe`. `--require-hashes` installable (verified). CONTRIBUTING documents reproducible install + regen. Secret-scan excludes `requirements/*.lock` (hashes not secrets). Core runtime deps empty; fuzz/docs extras stay opt-in/unlocked. **#60 fully remediated — no owed gate remains.**
- **Repo hygiene + doc-site (DONE, 2027-01-02) — selfdoc#60, ADR-0033.** pdoc doc-site generator
  (`scripts/docs.sh` → `docs/api/`, git-ignored build artifact; `docs` extra) satisfying the §1 docs
  mandate (enforced docstrings + configured generator). Added `SECURITY.md` (private advisory reporting),
  `CONTRIBUTING.md` (issue-first + gate commands + conventions), `.env.example` (COMBOLITE_LIB /
  SELFDOC_EMBED_* / SELFDOC_GIT_AUTHORSHIP placeholders, no secrets). README pointers added. check.sh
  owed-note now lists only the **hashed lockfile** as remaining. Completes the #60 cheap wins.
- **Security gates SAST+secret-scan+SCA (DONE, 2027-01-02) — selfdoc#60, ADR-0032.** bandit (per-commit, med/med; B310 urllib fixed with an http(s) scheme guard + nosec; B608 CMBQL escaped-value f-strings + fixed-arg subprocess below threshold), detect-secrets (per-commit, .secrets.baseline of test-fixture keys), pip-audit (on-demand `check.sh --audit`, network). Tools pinned in dev. Suite 211. Completes 3 of #60; owed remainder: hashed lockfile + doc-site.
- **Coverage gate (DONE, 2027-01-02) — selfdoc#60/ADR-0031; gap-analysis remediation.** Codified the
  §4 coverage mandate (was owed, `pytest -q` only). `check.sh`: `--cov-branch --cov-fail-under=90`
  baseline (suite 91.66%, no-regression floor) **+** a 100% check over the critical untrusted-input
  parse boundaries (`parser.py`, `rights_source.py`) via `coverage report --include=… --fail-under=100`.
  Both parsers at 100% line+branch (added one dedup-branch test). `pytest-cov`/`coverage` pinned into
  `dev`; `[tool.coverage.run] branch=true`; `.coverage*` ignored. Chaos-validated (fail-under exits 2
  on shortfall — shown on cli@100 and baseline@93). Owed-gates NOTE now cites the real tracking issue
  **#60** (secret-scan/SAST/SCA/lockfile/doc-site/hygiene), not a placeholder. Suite 209.
- **Coverage-guided fuzz — 2nd boundary + runner + replay (DONE, 2027-01-02) — selfdoc#33, ADR-0030.**
  Extends the atheris gate (ADR-0021 covered `parse_adr_text`) to the newer `rights_source.parse_target_grants`
  boundary (ADR-0028): `fuzz/fuzz_rights_source.py` (same fail-closed contract). Adds `scripts/fuzz.sh`
  (`parser|rights_source|all` + seconds; seeds a corpus copy; **local/on-demand only** — hosted CI hold +
  gated workflow) and `tests/test_fuzz_regressions.py` (replays saved findings under
  `tests/fuzz_corpus/<target>/` fail-closed, hermetic, per-commit; each dir seeded). Mechanizes the
  finding→committed-regression loop. atheris stays the opt-in `fuzz` extra. Full suite 208; ruff/mypy green.
  **Closes #33.** Both untrusted boundaries now under the coverage-guided gate.
- **Seed committed grant data (DONE, 2027-01-02) — selfdoc#57, ADR-0029.** Closes #43's data
  follow-up. Authorship = git-derived (git is the record; sole author `0xb007ab1e`): committed
  `docs/rights/authors.map.json` (noreply email → handle), surfaced via the ADR-0026 opt-in
  (`SELFDOC_GIT_AUTHORSHIP=1 SELFDOC_AUTHOR_MAP=…`) — no `## Authors` edits, default stays hermetic.
  Read grants = committed `docs/rights/targets.md` granting `0xb007ab1e` `can_read_target` on the 8
  first-party repos (read automatically). No `enclave:` targets (examples only) / no `## Readers`
  (no real restriction on a solo repo) — nothing fabricated. `test_rights.py` +3 guard the committed
  seed (targets parse → 8 repo grants, author_map loads, ingest round-trip). README + export updated.
  Full suite 205; ruff/mypy green. Enforcement still an explicit non-goal.
- **can_read_target grant source (DONE, 2027-01-01) — selfdoc#43, ADR-0028.** A committed
  `docs/rights/targets.md` is the source for `can_read_target` (repo/enclave) grants: `## kind:name`
  sections + `Readers:` lines. New `rights_source.py` (`parse_target_grants` → `TargetGrant`,
  fail-closed on unknown kind / duplicate; fuzz-gated in `test_parser_fuzz.py`). `ingest.ingest_target_grants`
  → `rights_targets` rows + `developers` + `can_read_target` edges (target-only handles become
  developers). `_read_store` loads the file when present (sibling of the ADR dir), so
  `readable-targets`/`target-readers` + `adr_readable_targets`/`adr_target_readers` read real grants;
  absent → empty. Hermetic, applied unconditionally. `test_rights.py` +8, `test_parser_fuzz.py` +2.
  Full suite 202; ruff/mypy green. **#43 read-grant sources complete** (`can_read` via `## Readers`,
  `can_read_target` via `docs/rights/targets.md`).
- **can_read grant source (DONE, 2027-01-01) — selfdoc#43, ADR-0027.** A committed `## Readers`
  ADR section is the source for `can_read` grants (developer handles who may read the ADR),
  mirroring `## Authors`. Parser: `_READERS_SECTION` + `AdrRecord.readers` via the shared
  `_parse_handle_section` (fuzz-covered, fail-closed). Ingest: `ingest.ingest_grants` →
  `developers` rows + `can_read` edges (reader-only handles become developers; many-to-many).
  `_read_store` applies it **unconditionally** (hermetic committed markdown, unlike the opt-in git
  fallback), so `can-read`/`readers` + `adr_can_read`/`adr_readers` read back real grants. Export
  re-parses markdown → `readers` survives parity, no schema change. Modeled, not enforced.
  `tests/test_rights.py` +5, `tests/test_agent_cli.py` +1. Full suite 191; ruff/mypy green.
  Remaining #43: the `can_read_target` (repo/enclave) grant source (not ADR-scoped → a separate
  committed source).
- **Git-authorship read wiring (DONE, 2027-01-01) — selfdoc#43, ADR-0026.** Wires the slice-2b
  fallback into `cli._read_store` behind an **opt-in**, off by default. `SELFDOC_GIT_AUTHORSHIP`
  truthy → reads (CLI + MCP, shared `_read_store`) derive authors from git for ADRs lacking
  `## Authors`; unset → unchanged/hermetic, no git call, no identity surfaced. `SELFDOC_AUTHOR_MAP`
  = optional JSON `str->str` (email/name→handle) for non-noreply contributors, fail-closed on a
  bad file (`_load_author_map`). Per-record `## Authors` still wins. `tests/test_agent_cli.py` +6
  (off-not-invoked, on-invoked-with-records, on-feeds-the-read, author-map unset/valid/malformed);
  reads stay hermetic (fallback monkeypatched). Full suite 185; ruff/mypy green. #43 open: a grant
  source for `can_read` / `can_read_target`.
- **Multi-rights slice 2b (DONE, 2027-01-01) — selfdoc#43, ADR-0025.** Git-derived authorship
  **fallback** for ADRs with no committed `## Authors`. `ingest.ingest_git_authorship` (fallback
  only — `## Authors` wins) resolves each git `(name, email)` privacy-safely: `author_map`
  (email→name) → GitHub noreply `<id>+<handle>@…` → else **skip** (never synthesize a handle from
  a real name/email, master §5). `git_log_authors` shells `git log` (fixed argv, fail-open to `[]`)
  and is **injectable**, so the suite stays hermetic. Distinct handles → `developers` rows +
  `authored` edges (many-to-many). Deliberately **not** auto-wired into `_read_store` (would make
  reads non-hermetic + surface git identities by default — an opt-in follow-up). `tests/test_rights.py`
  +7 (precedence, noreply, author_map, skip-unmappable, curated-wins, dedup, fail-open). Full suite
  179; ruff/mypy green. #43 open: wire the fallback (opt-in) + a grant source.
- **Multi-rights slice 6 (DONE, 2027-01-01) — selfdoc#43, ADR-0024.** Agent read surface for
  rights targets (the slice-5 data layer had none). `cli.py`: `readable-targets --dev` /
  `target-readers --kind --name` (JSON, fail-closed, empty-until-grant). `mcp_server.py`:
  `adr_readable_targets` / `adr_target_readers` (read set now 11 tools). `_read_store` now wires
  `ensure_rights_targets_schema` so the scans have a registry/edge type even with no grant source.
  Reads are fail-safe (unknown kind/target → `[]`, not an error; kind validation stays an ingest
  concern). `tests/test_agent_cli.py` +3, `tests/test_mcp_server.py` +2. Full suite 172; ruff/mypy
  green; parity unaffected (ADR-0024 in both `docs/adr/*.md` and the authoritative export). #43
  stays open: a grant/markdown source + git-authorship fallback (slice 2b).
- **jev-funnel enrollment (DONE, 2027-01-01) — ADR-0023.** Closes the dogfood hole: the repo
  was warn-only (unenrolled), so nothing blocked a commit that regressed the gates. Added
  `.jev-funnel.toml` (`enrolled=true`; `require_adr=true`, `require_changelog=false` — no
  CHANGELOG here) + a real `scripts/check.sh`: `check` = ruff → mypy --strict → full pytest
  (incl. the round-trip **parity** dogfood gate); `--chaos` = parser property-fuzz + parity
  drift/missing + large-body truncation levers (guards proven to go red). Now gated fail-closed
  by the git-hook floor **and** the Claude Code adapter (agent `--no-verify` refused). Owed
  (tracked, not faked): coverage-threshold / secret-scan / SCA tools absent in-env. Verified:
  `check.sh` green (ruff + mypy 13 files + 167 tests), `check.sh --chaos` green.
- **Multi-rights slice 5 (DONE, 2027-01-01) — selfdoc#43.** `can_read` to a non-ADR target
  (repo / enclave), ADR-0022. `ingest.py`: a `rights_targets` registry (`target_id` = `kind:name`,
  `kind` ∈ {repo, enclave}) — each row a node — plus a **distinct** `can_read_target` edge type
  (keeps these edges single-target-store, so a reader never confuses a target entry with an ADR
  spine entry), via `ensure_rights_targets_schema` / `ingest_target` / `link_can_read_target`.
  `retrieve.py`: `RightsTarget` + `readable_targets(dev_id)` / `target_readers(kind, name)`.
  Access stays **modeled, not enforced** (an `enclave:embargo` grant records intent; the enclave's
  KEK boundary is what gates decryption). Fail-closed: bad kind / unknown developer / unknown
  target → `GrantError`. `tests/test_rights.py` → 12, incl. the **cross-store non-bleed proof**
  (an ADR `can_read` and a `can_read_target` on the same developer stay in separate lanes). Full
  suite 167; ruff/mypy green; parity unaffected. **Data layer only** — CLI verbs + MCP tools for
  targets are an optional follow-up; git-derived authorship fallback (slice 2b) also remains. #43
  stays open for those.
- **Multi-rights slice 4 (DONE, 2027-01-01) — selfdoc#43.** CLI verbs + MCP tools consume the
  slice-3 accessors (ADR-0022). `cli.py`: `authored-by` / `can-read` (by `--dev`) and `authors`
  / `readers` (by `--number`), JSON, fail-closed; `_read_store` now also builds the developers
  lane (`ensure_dev_schema` + `ingest_authorship`) so the verbs see authorship from each ADR's
  `## Authors`. `mcp_server.py`: `adr_authored_by` / `adr_can_read` / `adr_authors` /
  `adr_readers` (9 tools total). **Bugfix + regression:** a `traverse` over an *unregistered*
  link type does not filter, so an unwritten `can_read` wrongly matched the `authored` edges;
  `ensure_dev_schema` now registers both edge types, and `test_can_read_empty_without_grant_source`
  locks it. `tests/test_agent_cli.py` (+4) / `test_mcp_server.py` (+3). Full suite 162;
  ruff/mypy green; parity unaffected. README updated. can_read grants have no markdown source
  yet (grants are programmatic), so `can-read`/`readers` read empty on the corpus until a grant
  source lands. Next: `can_read` → repo/enclave targets (slice 5); git-fallback (slice 2b).
- **Multi-rights slice 3 (DONE, 2027-01-01) — selfdoc#43.** Retrieve accessors for the
  developers lane + authored/can_read edges (ADR-0022). `retrieve.py` gains `authored_by` /
  `can_read` (ADRs one hop fwd out of a developer) and `authors_of` / `readers_of` (developers
  one hop rev into an ADR), plus a `_dev_index` (dev_id↔entry↔`Developer`), reusing the engine
  `traverse` operator and the spine index. `can_read` reports the recorded grants; access stays
  **modeled, not enforced** (ADR-0022). `tests/test_rights.py` → 9 (accessor round-trip in both
  directions with full `Developer` fidelity; absent developer/ADR → `[]`). Full suite 156;
  ruff/mypy green; parity unaffected. Next: CLI verbs + MCP tools to consume (slice 4).
- **Multi-rights slice 2 (DONE, 2027-01-01) — selfdoc#43.** Authored provenance population
  (ADR-0022 default #1, authored half). `parser.py` extracts an optional `## Authors` section
  (committed in the body, so it round-trips through the export, parity-gated, no new field) into
  `AdrRecord.authors` (handles, document order, de-duplicated; handle not email). `ingest.py`
  gains `ingest_authorship`: rebuilds `developers` rows (idempotent, skips existing) + `authored`
  edges from those sections, many-to-many. `tests/test_provenance.py` (5) prove parse
  order/dedup/marker-stripping, population + many-to-many edges, and skip-existing. Full suite
  154. **Deferred to slice 2b:** git-derived authorship fallback for ADRs with no `## Authors`
  section (non-hermetic; needs a privacy decision on git-name→handle mapping). No committed ADR
  carries an `## Authors` section yet (authorship is data entry / the git-fallback's job), so
  parity is unaffected.
- **Multi-rights slice 1 (DONE, 2027-01-01) — selfdoc#43.** ADR-0022 (multi-rights, flat;
  multi-tenancy dropped): `ingest.py` gains a `developers` relational table
  (`dev_id`/`name`/`handle` — handle, not email) and two `$links` edge types, `authored` and
  `can_read` (a developer → ADR), via `ensure_dev_schema` / `ingest_developer` /
  `link_authored` / `link_can_read`. The developer node is its `developers` row (mirrors
  ADR-node-is-the-spine-row); access is **modeled, not enforced** (enforcement is a consumer).
  Fail-closed: a grant to a developer/ADR not in the store raises `GrantError`
  (ADR-0022 cardinality; cross-store, many-to-many). `tests/test_rights.py` (5) prove
  round-trip, distinct edge types, many-to-many, and both rejection paths. Full suite 149.
  `can_read` to a repo/enclave target + provenance population are later slices (#43 stays open).
- **Agent read surface (DONE, 2026-12-31) — #7 read half.** ADR-0015: JSON `get` /
  `list` / `outline` CLI verbs over the persisted authored store (ADR-0013 authoritative),
  read-only, fail-closed, facade-only, no 8000-char body cap — the `manage_adr` read
  replacement an agent shells to. Built on `retrieve.py` (#6, closed). `tests/test_agent_cli.py`
  (5). Follow-ups keep #7 open: `search` (needs embedder) + `graph_query`, and an MCP wrapper.
- **Coverage-guided fuzz (DONE/on-demand, 2026-12-31) — selfdoc#33 harness.** ADR-0021:
  `fuzz/fuzz_parser.py` atheris target over `parse_adr_text` (fail-closed contract), opt-in
  `fuzz` extra (`atheris==3.1.0`, not dev/CI), seeded from the committed ADRs, corpus/crash
  artifacts git-ignored; kept out of the pytest tree. 46s local run = 18.6M execs, 0 crashes.
  Hosted scheduled gate deferred under the CI hold (gated); #33 stays open for that wiring.
- **Keyed API embedder (DONE, 2026-12-31) — closes #38.** ADR-0020: `embed.ApiEmbedder`
  (OpenAI-compatible endpoint, injectable stdlib-urllib transport, unit-normalized, fail-closed)
  + `embed.from_env()` selector (`SELFDOC_EMBEDDER=api` with `_ENDPOINT/_MODEL/_DIMS/_API_KEY`
  from the secret store, never committed; stub otherwise). `_read_store` + `search` both use
  `from_env()` so query/stored vectors share the model. Stub stays the hermetic default.
  `tests/test_embed_api.py` (6, injected transport). Full suite 144. No new runtime dep.
- **graph_query traversal (DONE, 2026-12-31) — #38 half.** ADR-0019: `retrieve.neighborhood`
  (BFS over supersedes/references, both directions, to depth; directed `GraphEdge`), exposed as
  CLI `graph --number/--depth` + MCP tool `adr_graph` (JSON nodes+edges, fail-closed). MCP now 5
  tools. Full suite 138. #38 remainder: real keyed `Embedder` for semantic search.
- **MCP server (DONE, 2026-12-31) — satisfies #7.** ADR-0018: `combolite_selfdoc/mcp_server.py`
  exposes the read surface as MCP tools (`adr_get`/`adr_list`/`adr_outline`/`adr_search`) via the
  `mcp` 2.4.1 SDK — combolite as the `manage_adr` replacement, no 8000-char cap. Pure tool data
  functions (unit-tested, 6) reuse the CLI read store; `mcp` is an opt-in extra (`.[mcp]`), lazily
  imported, entry point `combolite-selfdoc-mcp`. Both MCP + CLI now deliver #7's ask. Full suite 132.
  Follow-ups (new issue, not #7): real keyed `Embedder`; broader `graph_query`.
- **No-char-limit proven (DONE, 2026-12-31) — closes #8.** ADR-0017: `tests/test_large_body.py`
  proves a body over the 8000-char cap and over 64 KB (overflow pages) round-trips byte-exact;
  the configured ceiling (`BODY_MAX_BYTES` 1 MiB, ~130× the 8000-char `set_sections` cap) rejects
  an over-large body fail-closed (engine `cdb_status -6`), never truncates; a one-byte-truncation
  chaos lever proves the oracle is load-bearing. Full suite 126.
- **Agent search + graph read store (DONE, 2026-12-31) — #7 cont.** ADR-0016: `_read_store`
  now builds the cross-reference graph (`ingest_links`) + vector lane (`ingest_vectors`),
  fixing `get`'s always-empty edges; adds `search --query/--k` (JSON nearest hits via
  `VectorSearch` + deterministic `StubEmbedder`, fail-closed `k`). `tests/test_agent_cli.py`
  → 8. Still open on #7: a real keyed embedder, a `graph_query` verb, and an MCP wrapper.
- **Parser property-fuzz (DONE, 2026-12-31).** Closes the standing chaos-coverage gap:
  `tests/test_parser_fuzz.py` (Hypothesis, pinned dev dep) proves the parser's fail-closed
  contract over arbitrary input (typed `AdrParseError` or a well-formed record — never an
  untyped exception / hang / garbage), plus determinism, round-trip, and cross-ref
  properties. ADR-0014; full suite 114.

## Seed data

The first ingest corpus is the existing combolite ADR set and the cross-reference map
already indexed in the `codebase-memory` stores: core ADRs 0001–0038, serve ADRs
0001–0013, the core ⇄ serve / JEV-stack / Larder cross-references, and the
`combolite-jev-xref` relationships.
