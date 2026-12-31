"""S4c: embargoed ADRs over the enclave model, through the facade.

The sixth and final ADR-0002 model. Exercises encryption-at-rest end to end: a
connection provisions the master key (``master_key_uri``), creates + opens an
enclave, places a document store inside it, and authors ADR bodies there (core
ADR-0049). The security property is the point: on a fresh connection a read of the
embargo store WITHOUT the enclave open fails closed (CDB_E_SECURITY), and the
bodies decrypt only after ``open_embargo``. Needs the ``.so`` built against core >=
414dbb2. Also checks the fail-closed guards: no master key, and the facade's
env://-only key-scheme allow-list.
"""

from __future__ import annotations

import os

import pytest

from combolite_selfdoc import facade, ingest, retrieve
from combolite_selfdoc.parser import AdrRecord

# 32-byte keys as 64 hex chars (the env:// provider decodes hex).
_MK_HEX = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
_ENC_HEX = "11223344556677889900aabbccddeeff11223344556677889900aabbccddeeff"
_MK_ENV = "CDB_SELFDOC_MK"
_MK_URI = f"env://{_MK_ENV}"


def _adr(number: int) -> AdrRecord:
    return AdrRecord(
        repo="core",
        number=number,
        title=f"ADR {number}",
        status="proposed",
        date="2026-12-31",
        markdown=f"# {number}. embargoed decision {number}\n\nSecret body {number}.\n",
        supersedes=(),
        references=(),
    )


def _provision_keys() -> None:
    os.environ[_MK_ENV] = _MK_HEX
    os.environ[ingest.EMBARGO_KEY_ENV] = _ENC_HEX


def _open(base: str, create: bool, master_key_uri: str = _MK_URI) -> facade.Conn:
    return facade.Conn(
        base,
        create=create,
        max_record_bytes=ingest.BODY_MAX_BYTES,
        master_key_uri=master_key_uri,
    )


def test_embargo_roundtrip_and_failclosed(tmp_path: object, lib_available: str) -> None:
    """Embargoed bodies are encrypted at rest: unreadable without the enclave open."""
    _provision_keys()
    base = str(tmp_path / "sd")  # type: ignore[operator]
    records = [_adr(1), _adr(2)]

    # Author: provision the enclave + store, write the bodies (enclave open on create).
    c = _open(base, True)
    ingest.ensure_embargo_schema(c)
    assert ingest.ingest_embargoed(c, records) == len(records)
    assert len(retrieve.get_embargoed(c)) == len(records)
    c.close()

    # Fresh connection, master key present but enclave NOT opened: fail closed.
    c = _open(base, False)
    with pytest.raises(facade.CdbStatusError) as ei:
        retrieve.get_embargoed(c)
    assert ei.value.status == facade.CDB_E_SECURITY

    # Open the enclave: the bodies decrypt and match.
    retrieve.open_embargo(c)
    bodies = retrieve.get_embargoed(c)
    assert len(bodies) == len(records)
    assert sorted(b[1] for b in bodies) == sorted(r.number for r in records)
    assert all(b[2].startswith("# ") for b in bodies)
    c.close()


def test_embargo_requires_master_key(tmp_path: object, lib_available: str) -> None:
    """Without a provisioned master key, enclave authoring is refused fail-closed."""
    base = str(tmp_path / "sd_nomk")  # type: ignore[operator]
    c = facade.Conn(base, create=True)  # no master_key_uri
    with pytest.raises(facade.CdbStatusError) as ei:
        c.create_enclave(ingest.EMBARGO_KEY_REF)
    assert ei.value.status == facade.CDB_E_SECURITY
    c.close()


def test_embargo_rejects_non_env_key_scheme(tmp_path: object, lib_available: str) -> None:
    """The facade accepts only env:// keys; file:// is rejected fail-closed (ADR-0049)."""
    _provision_keys()
    base = str(tmp_path / "sd_scheme")  # type: ignore[operator]
    c = _open(base, True)
    with pytest.raises(facade.CdbStatusError) as ei:
        c.create_enclave("file:///tmp/does-not-matter")
    assert ei.value.status == facade.CDB_E_SECURITY
    c.close()


def test_embargo_rejects_non_env_master_scheme(tmp_path: object, lib_available: str) -> None:
    """A file:// master key is rejected at open, before any database exists."""
    base = str(tmp_path / "sd_mkscheme")  # type: ignore[operator]
    with pytest.raises(facade.CdbStatusError) as ei:
        _open(base, True, master_key_uri="file:///tmp/does-not-matter")
    assert ei.value.status == facade.CDB_E_SECURITY
