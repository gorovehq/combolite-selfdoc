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
`docs/dev/plan.md` for the sliced delivery plan.

> Status: S0 scaffold. The all-facets ingest pipeline depends on combolite-core's public
> facade query surface (CMBQL / `cdb_exec.h`, facade slice F1).
