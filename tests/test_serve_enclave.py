"""Serve-lane enclave tests (ADR-0009 S5.6): cdbs_enclave_* keyed create/put/get.

Proves the enclave lane over the serve C ABI: a keyed store (master key) creates an
enclave and an encrypted document store, round-trips a document, and holds the
confidentiality boundary — a public inspection path refuses an enclave store, and
every enclave call without a master key fails closed. Hermetic; the lib and keys are
set up per test; skipped if the lib is unbuilt.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from combolite_selfdoc import serve

# 64 hex chars = a 32-byte key, for the built-in env:// key provider.
_MK_HEX = "11" * 32
_EK_HEX = "22" * 32
_MK_URI = "env://CDBS_SELFDOC_MK"
_EK_URI = "env://CDBS_SELFDOC_EK"


@pytest.fixture
def keyed_store(serve_lib_available: str, tmp_path: Path) -> Iterator[serve.ServeStore]:
    """A master-keyed store, so the enclave lane is usable."""
    os.environ["CDBS_SELFDOC_MK"] = _MK_HEX
    os.environ["CDBS_SELFDOC_EK"] = _EK_HEX
    base = str(tmp_path / "enc.cdb")
    with serve.ServeStore.open_keyed(base, "tenant", _MK_URI, lib_path=serve_lib_available) as s:
        yield s


def _enc_store(s: serve.ServeStore) -> int:
    """Create + open an enclave and a document store within it."""
    eid = s.enclave_create(_EK_URI)
    s.enclave_open(eid)
    return s.enclave_create_doc_store("secret", eid)


def test_doc_round_trip(keyed_store: serve.ServeStore) -> None:
    """A document put into the enclave reads back byte-for-byte."""
    store = _enc_store(keyed_store)
    body = b'{"classified": true, "note": "eyes only"}'
    entry = keyed_store.enclave_doc_put(store, body)
    assert entry != 0
    assert keyed_store.enclave_doc_get(store, entry) == body


def test_public_scan_refused(keyed_store: serve.ServeStore) -> None:
    """A public row scan refuses an enclave store (confidentiality boundary)."""
    store = _enc_store(keyed_store)
    keyed_store.enclave_doc_put(store, b"secret")
    with pytest.raises(serve.ServeError) as ei:
        list(keyed_store.scan_rows(store))
    assert ei.value.status == serve.CDBS_E_SECURITY


def test_enclave_absent_from_public_catalog(keyed_store: serve.ServeStore) -> None:
    """The enclave store does not appear in the public catalog."""
    store = _enc_store(keyed_store)
    assert store not in {c.store_id for c in keyed_store.collections()}


def test_no_master_key_fails_closed(serve_lib_available: str, tmp_path: Path) -> None:
    """Without a master key, enclave_create fails closed (SECURITY)."""
    base = str(tmp_path / "plain.cdb")
    with serve.ServeStore.open(base, "tenant", lib_path=serve_lib_available) as s:
        with pytest.raises(serve.ServeError) as ei:
            s.enclave_create(_EK_URI)
        assert ei.value.status == serve.CDBS_E_SECURITY


def test_create_over_long_key_ref(keyed_store: serve.ServeStore) -> None:
    """An over-long key reference is rejected (TOO_LARGE)."""
    with pytest.raises(serve.ServeError) as ei:
        keyed_store.enclave_create("env://" + "A" * serve.MAX_KEYREF_LEN)
    assert ei.value.status == serve.CDBS_E_TOO_LARGE


def test_get_unknown_entry(keyed_store: serve.ServeStore) -> None:
    """Reading a non-existent entry fails closed (NOT_FOUND)."""
    store = _enc_store(keyed_store)
    with pytest.raises(serve.ServeError) as ei:
        keyed_store.enclave_doc_get(store, 999999)
    assert ei.value.status == serve.CDBS_E_NOT_FOUND
