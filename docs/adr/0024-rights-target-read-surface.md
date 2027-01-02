# 24. Rights-target read surface: CLI verbs and MCP tools

## Status

Proposed — 2027-01-01

## Context

ADR-0022 slice 5 added the data layer for `can_read` grants to non-ADR targets (repos and
enclaves): the `rights_targets` registry and the distinct `can_read_target` edge type, with the
`retrieve.readable_targets` / `retrieve.target_readers` accessors. That slice was data-only —
no agent-facing surface — mirroring how slice 1's developer/authored data preceded slice 4's
CLI verbs and MCP tools. This ADR adds the missing surface for targets (selfdoc#43).

## Decision

Expose the two slice-5 accessors through the same read lanes as the ADR rights verbs (slice 4),
read-only, facade-only (ADR-0003), fail-closed.

- **CLI** (`cli.py`): `readable-targets --dev <id>` prints the repo/enclave targets a developer
  may read; `target-readers --kind <repo|enclave> --name <name>` prints the developers who may
  read a target. Both emit JSON and return 0 with an empty array when there is no grant.
- **MCP** (`mcp_server.py`): `adr_readable_targets` and `adr_target_readers`, pure data functions
  registered as tools (the read set is now eleven tools).
- **Read store wiring**: `_read_store` now calls `ensure_rights_targets_schema`, so the target
  registry and edge type exist for the scans even when no grant source is present (a scan of a
  missing store would otherwise error). `can_read_target` grants still have no markdown source,
  so the verbs read back empty until one lands — the same transitional state as slice 4's
  `can-read`.
- **Fail-safe reads**: an unknown target kind or absent developer/target reads back `[]`, not an
  error. Kind validation is an ingest concern (`ingest_target` raises `GrantError`), not a read
  concern — the read path never raises on a bad lookup.

## Consequences

- The rights-target lane now has a complete read surface (data + CLI + MCP), matching the ADR
  rights lane. Access stays **modeled, not enforced**: a grant records intent; the enclave KEK
  boundary is what gates real decryption.
- `tests/test_agent_cli.py` (+3) and `tests/test_mcp_server.py` (+2) cover the verbs and tools,
  including the empty-without-grant-source and unknown-kind fail-safe paths, against the real
  engine through the facade.
- Still open on #43: a markdown/grant source so `can_read` and `can_read_target` read back real
  grants, and the git-derived authorship fallback (slice 2b).
