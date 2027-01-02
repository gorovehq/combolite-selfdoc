"""ADR-0022 slice 1: developers table + authored / can_read access-rights edges.

Flat multi-rights (no organization entity). Proves the developers relational lane
and the two ``$links`` edge types (``authored`` / ``can_read``) round-trip through
the facade, that the edge types stay distinct, and that a grant to a developer or
ADR not in the store is rejected (ADR-0022 fail-closed cardinality).
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from combolite_selfdoc import cli, facade, ingest, parser, retrieve, rights_source
from combolite_selfdoc.cmbql import lit_int, quote_str

_ADR_DIR = Path(__file__).resolve().parents[1] / "docs" / "adr"
_REPO = "selfdoc"
_ALICE = ingest.Developer(dev_id="alice", name="Alice A", handle="alice-h")
_BOB = ingest.Developer(dev_id="bob", name="Bob B", handle="bob-h")


def _granted(conn: facade.Conn, dev_id: str, link_type: str) -> list[tuple[str, int]]:
    """ADRs one ``link_type`` hop out of ``dev_id`` (traverse the developer node fwd)."""
    dev_entry = ingest._dev_entry_map(conn)[dev_id]
    entry_to_key = {e: k for k, e in ingest._spine_entry_map(conn).items()}
    rows = conn.query_rows(
        'SELECT Field("$entry_id") '
        f"FROM Scan({quote_str(ingest.DEV_STORE)}) "
        f'WHERE Field("$entry_id") == {lit_int(dev_entry)} '
        f'| traverse(link: {quote_str(link_type)}, dir: "fwd", min: 1, max: 1)'
    )
    out = [entry_to_key[r[0]] for r in rows if isinstance(r[0], int) and r[0] in entry_to_key]
    return sorted(out)


def _seed(conn: facade.Conn) -> tuple[int, int]:
    """Ingest the corpus + a developers table; return ``(spine_store, dev_store)``."""
    spine_store = ingest.ensure_schema(conn)
    ingest.ingest_dir(conn, _ADR_DIR, _REPO)
    dev_store = ingest.ensure_dev_schema(conn)
    return spine_store, dev_store


def test_developers_round_trip(conn: facade.Conn) -> None:
    """Developer rows round-trip with handle (not email) and display name."""
    _seed(conn)
    ingest.ingest_developer(conn, _ALICE)
    ingest.ingest_developer(conn, _BOB)
    rows = conn.query_rows(
        f"SELECT dev_id, name, handle FROM Scan({quote_str(ingest.DEV_STORE)})"
    )
    got = sorted((r[0], r[1], r[2]) for r in rows)
    assert got == [("alice", "Alice A", "alice-h"), ("bob", "Bob B", "bob-h")]


def test_authored_and_can_read_edges_are_distinct(conn: facade.Conn) -> None:
    """authored and can_read are separate edge types out of the same developer."""
    first, second = 1, 2
    spine_store, dev_store = _seed(conn)
    ingest.ingest_developer(conn, _ALICE)
    ingest.link_authored(conn, "alice", _REPO, first, spine_store=spine_store, dev_store=dev_store)
    ingest.link_can_read(conn, "alice", _REPO, second, spine_store=spine_store, dev_store=dev_store)
    assert _granted(conn, "alice", ingest.AUTHORED_TYPE) == [(_REPO, first)]
    assert _granted(conn, "alice", ingest.CAN_READ_TYPE) == [(_REPO, second)]


def test_authored_many_to_many(conn: facade.Conn) -> None:
    """A developer may author many ADRs; an ADR may have many authors."""
    first, second = 1, 2
    spine_store, dev_store = _seed(conn)
    ingest.ingest_developer(conn, _ALICE)
    ingest.ingest_developer(conn, _BOB)
    ingest.link_authored(conn, "alice", _REPO, first, spine_store=spine_store, dev_store=dev_store)
    ingest.link_authored(conn, "alice", _REPO, second, spine_store=spine_store, dev_store=dev_store)
    ingest.link_authored(conn, "bob", _REPO, first, spine_store=spine_store, dev_store=dev_store)
    assert _granted(conn, "alice", ingest.AUTHORED_TYPE) == [(_REPO, first), (_REPO, second)]
    assert _granted(conn, "bob", ingest.AUTHORED_TYPE) == [(_REPO, first)]


def test_grant_to_unknown_developer_rejected(conn: facade.Conn) -> None:
    """Fail-closed: an edge from a developer not in the store raises GrantError."""
    first = 1
    spine_store, dev_store = _seed(conn)
    with pytest.raises(ingest.GrantError):
        ingest.link_authored(
            conn, "ghost", _REPO, first, spine_store=spine_store, dev_store=dev_store
        )


def test_grant_to_unknown_adr_rejected(conn: facade.Conn) -> None:
    """Fail-closed: an edge to an ADR not in the store raises GrantError."""
    missing = 9999
    spine_store, dev_store = _seed(conn)
    ingest.ingest_developer(conn, _ALICE)
    with pytest.raises(ingest.GrantError):
        ingest.link_can_read(
            conn, "alice", _REPO, missing, spine_store=spine_store, dev_store=dev_store
        )


def test_accessors_round_trip(conn: facade.Conn) -> None:
    """Slice-3 accessors read authorship + read-grants back in both directions."""
    first, second = 1, 2
    spine_store, dev_store = _seed(conn)
    ingest.ingest_developer(conn, _ALICE)
    ingest.ingest_developer(conn, _BOB)
    ingest.link_authored(conn, "alice", _REPO, first, spine_store=spine_store, dev_store=dev_store)
    ingest.link_authored(conn, "alice", _REPO, second, spine_store=spine_store, dev_store=dev_store)
    ingest.link_authored(conn, "bob", _REPO, first, spine_store=spine_store, dev_store=dev_store)
    ingest.link_can_read(conn, "alice", _REPO, second, spine_store=spine_store, dev_store=dev_store)
    assert [m.number for m in retrieve.authored_by(conn, "alice")] == [first, second]
    assert [m.number for m in retrieve.authored_by(conn, "bob")] == [first]
    assert [m.number for m in retrieve.can_read(conn, "alice")] == [second]
    # Reverse: who authored / may read an ADR (full Developer round-trips).
    assert retrieve.authors_of(conn, _REPO, first) == [_ALICE, _BOB]
    assert retrieve.readers_of(conn, _REPO, second) == [_ALICE]


def test_accessors_absent_return_empty(conn: facade.Conn) -> None:
    """An absent developer or ADR yields an empty list, not an error."""
    missing = 9999
    _seed(conn)
    assert retrieve.authored_by(conn, "ghost") == []
    assert retrieve.can_read(conn, "ghost") == []
    assert retrieve.authors_of(conn, _REPO, missing) == []
    assert retrieve.readers_of(conn, _REPO, missing) == []


# --- Slice 5: can_read to non-ADR targets (repo / enclave) ------------------
def _seed_targets(conn: facade.Conn) -> tuple[int, int, int]:
    """Seed the corpus, developers, and the rights-targets lane; return store ids."""
    spine_store, dev_store = _seed(conn)
    ingest.ingest_developer(conn, _ALICE)
    ingest.ingest_developer(conn, _BOB)
    target_store = ingest.ensure_rights_targets_schema(conn)
    ingest.ingest_target(conn, "repo", "selfdoc")
    ingest.ingest_target(conn, "enclave", "embargo")
    return spine_store, dev_store, target_store


def test_can_read_target_round_trip(conn: facade.Conn) -> None:
    """A developer's repo / enclave read grants round-trip in both directions."""
    _, dev_store, target_store = _seed_targets(conn)
    ingest.link_can_read_target(
        conn, "alice", "repo", "selfdoc", dev_store=dev_store, target_store=target_store
    )
    ingest.link_can_read_target(
        conn, "bob", "enclave", "embargo", dev_store=dev_store, target_store=target_store
    )
    assert retrieve.readable_targets(conn, "alice") == [
        retrieve.RightsTarget("repo:selfdoc", "repo", "selfdoc")
    ]
    assert [d.dev_id for d in retrieve.target_readers(conn, "repo", "selfdoc")] == ["alice"]
    assert [d.dev_id for d in retrieve.target_readers(conn, "enclave", "embargo")] == ["bob"]


def test_can_read_target_does_not_bleed_into_adr_can_read(conn: facade.Conn) -> None:
    """The ADR and non-ADR read lanes stay separate (distinct edge types)."""
    first = 1
    spine_store, dev_store, target_store = _seed_targets(conn)
    ingest.link_can_read(conn, "alice", _REPO, first, spine_store=spine_store, dev_store=dev_store)
    ingest.link_can_read_target(
        conn, "alice", "repo", "selfdoc", dev_store=dev_store, target_store=target_store
    )
    assert [m.number for m in retrieve.can_read(conn, "alice")] == [first]  # ADR only
    assert [t.target_id for t in retrieve.readable_targets(conn, "alice")] == ["repo:selfdoc"]


def test_ingest_target_bad_kind_rejected(conn: facade.Conn) -> None:
    """Fail-closed: a target kind outside TARGET_KINDS raises GrantError."""
    _seed(conn)
    ingest.ensure_rights_targets_schema(conn)
    with pytest.raises(ingest.GrantError):
        ingest.ingest_target(conn, "org", "acme")


def test_link_can_read_target_unknown_rejected(conn: facade.Conn) -> None:
    """Fail-closed: a grant to an unknown developer or target raises GrantError."""
    _, dev_store, target_store = _seed_targets(conn)
    with pytest.raises(ingest.GrantError):
        ingest.link_can_read_target(
            conn, "ghost", "repo", "selfdoc", dev_store=dev_store, target_store=target_store
        )
    with pytest.raises(ingest.GrantError):
        ingest.link_can_read_target(
            conn, "alice", "repo", "nope", dev_store=dev_store, target_store=target_store
        )


def test_readable_targets_absent_return_empty(conn: facade.Conn) -> None:
    """An absent developer or target yields an empty list, not an error."""
    _seed(conn)
    ingest.ensure_rights_targets_schema(conn)
    assert retrieve.readable_targets(conn, "ghost") == []
    assert retrieve.target_readers(conn, "repo", "nope") == []


# ---- Git-derived authorship fallback (ADR-0022 slice 2b / ADR-0025) ----
# Hermetic: git_log is injected, so no real repository or subprocess is touched.

_NOREPLY = "134006168+0xb007ab1e@users.noreply.github.com"


def _records(conn: facade.Conn) -> list[ingest.AdrRecord]:
    """Ingest the corpus and return its parsed records (committed ADRs carry no authors)."""
    ingest.ensure_schema(conn)
    return ingest.ingest_dir(conn, _ADR_DIR, _REPO)


def test_handle_from_identity_precedence() -> None:
    """author_map (email then name) wins; else a noreply email; else None (master §5)."""
    assert ingest._handle_from_identity("N", _NOREPLY, {}) == "0xb007ab1e"
    assert ingest._handle_from_identity("N", "jane@corp.com", {"jane@corp.com": "jane"}) == "jane"
    assert ingest._handle_from_identity("Jane Doe", "jane@corp.com", {"Jane Doe": "jd"}) == "jd"
    assert ingest._handle_from_identity("Jane Doe", "jane@corp.com", {}) is None


def test_git_authorship_noreply_maps_to_handle(conn: facade.Conn) -> None:
    """A noreply commit identity becomes an authored edge keyed by the embedded handle."""
    records = _records(conn)
    dev_store = ingest.ensure_dev_schema(conn)
    one = records[0]
    fake = {one.slug: [("Some Name", _NOREPLY)]}
    written = ingest.ingest_git_authorship(
        conn, records, _ADR_DIR, spine_store=1, dev_store=dev_store,
        git_log=lambda _d, fn: fake.get(fn, []),
    )
    assert written == 1
    assert [d.dev_id for d in retrieve.authors_of(conn, _REPO, one.number)] == ["0xb007ab1e"]


def test_git_authorship_author_map_resolves_non_noreply(conn: facade.Conn) -> None:
    """A non-noreply identity resolves only via an explicit author_map entry."""
    records = _records(conn)
    dev_store = ingest.ensure_dev_schema(conn)
    one = records[0]
    written = ingest.ingest_git_authorship(
        conn, records, _ADR_DIR, spine_store=1, dev_store=dev_store,
        author_map={"jane@corp.com": "jane-h"},
        git_log=lambda _d, fn: [("Jane Doe", "jane@corp.com")] if fn == one.slug else [],
    )
    assert written == 1
    assert [d.dev_id for d in retrieve.authors_of(conn, _REPO, one.number)] == ["jane-h"]


def test_git_authorship_skips_unmappable_identity(conn: facade.Conn) -> None:
    """An identity that is neither noreply nor in author_map is skipped (no handle invented)."""
    records = _records(conn)
    dev_store = ingest.ensure_dev_schema(conn)
    one = records[0]
    written = ingest.ingest_git_authorship(
        conn, records, _ADR_DIR, spine_store=1, dev_store=dev_store,
        git_log=lambda _d, fn: [("Jane Doe", "jane@corp.com")] if fn == one.slug else [],
    )
    assert written == 0
    assert retrieve.authors_of(conn, _REPO, one.number) == []


def test_git_authorship_curated_authors_win(conn: facade.Conn) -> None:
    """A record with a committed ## Authors tuple is not consulted for git fallback."""
    records = _records(conn)
    dev_store = ingest.ensure_dev_schema(conn)
    one = records[0]
    curated = [dataclasses.replace(one, authors=("curated-h",)), *records[1:]]
    called: list[str] = []

    def spy(_d: object, fn: str) -> list[tuple[str, str]]:
        called.append(fn)
        return [("Some Name", _NOREPLY)]

    # git_log returns an identity for every file, but the curated record must be skipped.
    ingest.ingest_git_authorship(
        conn, curated, _ADR_DIR, spine_store=1, dev_store=dev_store, git_log=spy,
    )
    assert one.slug not in called  # curated ## Authors wins: git never consulted for it


def test_git_authorship_dedups_and_is_many_to_many(conn: facade.Conn) -> None:
    """Two distinct identities on one ADR write two edges; a repeat identity writes one."""
    records = _records(conn)
    dev_store = ingest.ensure_dev_schema(conn)
    one = records[0]
    carol = "9+carol@users.noreply.github.com"
    fake = {one.slug: [("A", _NOREPLY), ("A again", _NOREPLY), ("B", carol)]}
    written = ingest.ingest_git_authorship(
        conn, records, _ADR_DIR, spine_store=1, dev_store=dev_store,
        git_log=lambda _d, fn: fake.get(fn, []),
    )
    expected = ["0xb007ab1e", "carol"]
    assert written == len(expected)
    assert [d.dev_id for d in retrieve.authors_of(conn, _REPO, one.number)] == expected


def test_git_log_authors_unavailable_returns_empty(tmp_path: Path) -> None:
    """The real git_log is fail-open: a non-repository directory yields no authors, no error."""
    assert ingest.git_log_authors(tmp_path, "0001-x.md") == []
    assert ingest.git_log_authors(tmp_path, "") == []


# ---- can_read grant source: the ## Readers section (ADR-0027) ----


def _readers_corpus(
    tmp_path: Path, readers: list[str], authors: list[str] | None = None
) -> Path:
    """A temp ADR dir with one ADR carrying ## Readers (and optionally ## Authors)."""
    d = tmp_path / "adr"
    d.mkdir()
    body = "# 1. One\n\n## Status\nProposed — 2027-01-01\n\n## Context\nBody.\n"
    if authors:
        body += "\n## Authors\n" + ", ".join(authors) + "\n"
    if readers is not None:
        body += "\n## Readers\n" + ", ".join(readers) + "\n"
    (d / "0001-one.md").write_text(body, encoding="utf-8")
    return d


def _ingest_with_grants(
    conn: facade.Conn, adr_dir: Path
) -> tuple[int, int, list[ingest.AdrRecord]]:
    """Ingest a corpus + developers + can_read grants; return stores and records."""
    spine = ingest.ensure_schema(conn)
    records = ingest.ingest_dir(conn, adr_dir, _REPO)
    dev = ingest.ensure_dev_schema(conn)
    ingest.ingest_grants(conn, records, spine_store=spine, dev_store=dev)
    return spine, dev, records


def test_parse_readers_section() -> None:
    """## Readers parses to de-duplicated handles in order; absent -> empty."""
    md = "# 1. T\n\n## Status\nProposed — 2027-01-01\n\n## Readers\n- alice-h\n- bob-h, alice-h\n"
    rec = parser.parse_adr_text(md, _REPO, source_path="0001-t.md")
    assert rec.readers == ("alice-h", "bob-h")
    plain = parser.parse_adr_text("# 1. T\n\n## Status\nProposed — 2027-01-01\n", _REPO)
    assert plain.readers == ()


def test_grants_round_trip(conn: facade.Conn, tmp_path: Path) -> None:
    """## Readers yields can_read edges the retrieve accessors read back (ADR-0027)."""
    d = _readers_corpus(tmp_path, ["alice-h", "bob-h"])
    _ingest_with_grants(conn, d)
    assert [m.number for m in retrieve.can_read(conn, "alice-h")] == [1]
    assert sorted(dev.dev_id for dev in retrieve.readers_of(conn, _REPO, 1)) == ["alice-h", "bob-h"]


def test_grants_reader_only_handle_becomes_a_developer(
    conn: facade.Conn, tmp_path: Path
) -> None:
    """A reader handle that is not an author is still created as a developer row."""
    d = _readers_corpus(tmp_path, ["reader-only"])
    _ingest_with_grants(conn, d)
    assert "reader-only" in ingest._dev_entry_map(conn)
    assert [m.number for m in retrieve.can_read(conn, "reader-only")] == [1]


def test_grants_distinct_from_authored(conn: facade.Conn, tmp_path: Path) -> None:
    """can_read (## Readers) and authored (## Authors) stay separate edge lanes."""
    d = _readers_corpus(tmp_path, ["reader-h"], authors=["author-h"])
    spine, dev, records = _ingest_with_grants(conn, d)
    ingest.ingest_authorship(conn, records, spine_store=spine, dev_store=dev)
    assert [m.number for m in retrieve.can_read(conn, "reader-h")] == [1]
    assert retrieve.can_read(conn, "author-h") == []
    assert [m.number for m in retrieve.authored_by(conn, "author-h")] == [1]
    assert retrieve.authored_by(conn, "reader-h") == []


def test_grants_empty_without_readers_section(conn: facade.Conn, tmp_path: Path) -> None:
    """No ## Readers section -> no can_read edges (empty, not an error)."""
    d = _readers_corpus(tmp_path, [], authors=["author-h"])
    _ingest_with_grants(conn, d)
    assert retrieve.readers_of(conn, _REPO, 1) == []


# ---- can_read_target grant source: docs/rights/targets.md (ADR-0028) ----


def test_target_kinds_in_step_with_ingest() -> None:
    """rights_source.TARGET_KINDS mirrors ingest.TARGET_KINDS (duplicated to avoid a cycle)."""
    assert rights_source.TARGET_KINDS == ingest.TARGET_KINDS


def test_parse_target_grants_basic() -> None:
    """## kind:name sections + Readers: lines parse to TargetGrant rows in order."""
    text = "# Targets\n\n## repo:r1\nReaders: a, b\n\n## enclave:e1\nReaders: c\n"
    grants = rights_source.parse_target_grants(text)
    assert [(g.kind, g.name, g.readers) for g in grants] == [
        ("repo", "r1", ("a", "b")),
        ("enclave", "e1", ("c",)),
    ]


def test_parse_target_grants_no_readers_line_is_empty() -> None:
    """A target section with no Readers: line declares the target with no grants."""
    grants = rights_source.parse_target_grants("## repo:r1\nsome prose, not a readers line\n")
    assert grants == [rights_source.TargetGrant("repo", "r1", ())]


def test_parse_target_grants_unknown_kind_fails_closed() -> None:
    """An unknown target kind raises the typed RightsSourceError (never a bare one)."""
    with pytest.raises(rights_source.RightsSourceError, match="unknown target kind"):
        rights_source.parse_target_grants("## team:x\nReaders: a\n")


def test_parse_target_grants_duplicate_fails_closed() -> None:
    """A duplicated kind:name raises RightsSourceError."""
    with pytest.raises(rights_source.RightsSourceError, match="duplicate target"):
        rights_source.parse_target_grants("## repo:r1\nReaders: a\n## repo:r1\nReaders: b\n")


def test_ingest_target_grants_round_trip(conn: facade.Conn) -> None:
    """Grants become rights_targets rows + can_read_target edges the accessors read back."""
    dev = ingest.ensure_dev_schema(conn)
    tstore = ingest.ensure_rights_targets_schema(conn)
    grants = [
        rights_source.TargetGrant("repo", "combolite-selfdoc", ("alice-h", "bob-h")),
        rights_source.TargetGrant("enclave", "governance", ("carol-h",)),
    ]
    expected_edges = sum(len(g.readers) for g in grants)
    written = ingest.ingest_target_grants(conn, grants, dev_store=dev, target_store=tstore)
    assert written == expected_edges
    assert [t.name for t in retrieve.readable_targets(conn, "alice-h")] == ["combolite-selfdoc"]
    assert [d.dev_id for d in retrieve.target_readers(conn, "enclave", "governance")] == ["carol-h"]
    assert retrieve.readable_targets(conn, "carol-h")[0].kind == "enclave"


def test_ingest_target_grants_reader_only_handle_becomes_developer(conn: facade.Conn) -> None:
    """A target-grant reader not seen elsewhere is still created as a developer."""
    dev = ingest.ensure_dev_schema(conn)
    tstore = ingest.ensure_rights_targets_schema(conn)
    grants = [rights_source.TargetGrant("repo", "r1", ("target-only",))]
    ingest.ingest_target_grants(conn, grants, dev_store=dev, target_store=tstore)
    assert "target-only" in ingest._dev_entry_map(conn)


def _adr_corpus(tmp_path: Path) -> Path:
    """A minimal one-ADR corpus dir (for wiring the CLI read path)."""
    d = tmp_path / "adr"
    d.mkdir()
    (d / "0001-one.md").write_text(
        "# 1. One\n\n## Status\nProposed — 2027-01-01\n\n## Context\nBody.\n", encoding="utf-8"
    )
    return d


def test_target_verbs_read_the_grant_source(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """readable-targets / target-readers read back docs/rights/targets.md (ADR-0028)."""
    adr = _adr_corpus(tmp_path)
    rights = tmp_path / "rights"
    rights.mkdir()
    (rights / "targets.md").write_text(
        "## repo:combolite-selfdoc\nReaders: alice-h, bob-h\n", encoding="utf-8"
    )
    absent = str(tmp_path / "absent.ndjson")
    base = ["--adr-dir", str(adr)]
    tail = ["--from-export", absent]
    assert cli.main([*base, "readable-targets", "--dev", "alice-h", *tail]) == 0
    assert [t["name"] for t in json.loads(capsys.readouterr().out)] == ["combolite-selfdoc"]
    argv = [*base, "target-readers", "--kind", "repo", "--name", "combolite-selfdoc", *tail]
    assert cli.main(argv) == 0
    assert sorted(x["dev_id"] for x in json.loads(capsys.readouterr().out)) == ["alice-h", "bob-h"]


def test_target_verbs_empty_without_grant_source(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """No docs/rights/targets.md -> the target verbs read back empty (not an error)."""
    adr = _adr_corpus(tmp_path)
    absent = str(tmp_path / "absent.ndjson")
    rc = cli.main(["--adr-dir", str(adr), "readable-targets", "--dev", "alice-h",
                   "--from-export", absent])
    assert rc == 0
    assert json.loads(capsys.readouterr().out) == []


# ---- Committed grant-data seed (ADR-0029, #57) ----

_REPO_ROOT = Path(__file__).resolve().parent.parent
_RIGHTS_DIR = _REPO_ROOT / "docs" / "rights"


def test_committed_targets_source_parses() -> None:
    """The committed docs/rights/targets.md is well-formed: 8 repo grants, each to 0xb007ab1e."""
    grants = rights_source.read_target_grants(_RIGHTS_DIR / "targets.md")
    assert len(grants) == len(set(g.name for g in grants))  # no duplicate targets
    assert all(g.kind == "repo" for g in grants)
    assert all("0xb007ab1e" in g.readers for g in grants)
    names = {g.name for g in grants}
    assert {"db-combolite", "combolite-core", "combolite-selfdoc"} <= names


def test_committed_author_map_loads(monkeypatch: pytest.MonkeyPatch) -> None:
    """The committed docs/rights/authors.map.json loads to the git-noreply -> handle mapping."""
    monkeypatch.setenv("SELFDOC_AUTHOR_MAP", str(_RIGHTS_DIR / "authors.map.json"))
    mapping = cli._load_author_map()
    assert mapping == {"134006168+0xb007ab1e@users.noreply.github.com": "0xb007ab1e"}


def test_committed_targets_ingest_round_trip(conn: facade.Conn) -> None:
    """Ingesting the committed targets source grants 0xb007ab1e can_read_target on every repo."""
    dev = ingest.ensure_dev_schema(conn)
    tstore = ingest.ensure_rights_targets_schema(conn)
    grants = rights_source.read_target_grants(_RIGHTS_DIR / "targets.md")
    ingest.ingest_target_grants(conn, grants, dev_store=dev, target_store=tstore)
    readable = {t.name for t in retrieve.readable_targets(conn, "0xb007ab1e")}
    assert readable == {g.name for g in grants}


def test_parse_target_grants_dedups_and_skips_empty_readers() -> None:
    """A Readers line with duplicate/empty tokens dedups, preserving first-seen order."""
    grants = rights_source.parse_target_grants("## repo:r1\nReaders: a, a, , b, a\n")
    assert grants[0].readers == ("a", "b")
