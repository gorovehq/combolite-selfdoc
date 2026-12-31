"""ctypes binding to the combolite-serve C ABI (``cdbs_*``) — the serve lane.

The serve lane is combolite-selfdoc's second sanctioned access path (ADR-0009,
access lane #3). Where :mod:`combolite_selfdoc.facade` drives the *core* facade
(``cdb_conn_*`` in ``libcombolite.so``, CMBQL), this module drives the *serve*
layer's per-model C ABI (``cdbs_*`` in ``libcdbs_abi.so``). The serve ABI is a
thin, opaque, versioned port over the engine: no CMBQL, no host-environment vtable
to wire — :c:func:`cdbs_store_open` sets up the host environment internally, so the
Python side only declares the ``cdbs_*`` signatures and calls them.

This first slice binds the foundation: the store handle (open / keyed open /
close), the KV document lane (``cdbs_kv_*``), and the 0.5 read-only inspection
surface (catalog enumeration + raw row scan). Later slices add the graph, vector,
time-series, relational, and enclave per-model lanes.

Struct layouts mirror ``combolite-serve/include/combolite_serve/cdbs_abi.h``
exactly; a change there must be mirrored here (the serve ABI has no size-probe
helper, so this is a hand-kept mirror, like the core facade binding).
"""

from __future__ import annotations

import ctypes
import os
from collections.abc import Iterator
from ctypes import (
    POINTER,
    Structure,
    byref,
    c_char,
    c_int,
    c_size_t,
    c_uint32,
    c_uint64,
    c_void_p,
)
from dataclasses import dataclass
from pathlib import Path

# ---- status codes (combolite-serve/include/combolite_serve/cdbs_status.h) ----
CDBS_OK = 0
CDBS_E_INVALID_ARG = -1
CDBS_E_NOMEM = -2
CDBS_E_SHUTDOWN = -3
CDBS_E_AGAIN = -4
CDBS_E_NOT_FOUND = -5
CDBS_E_BUFFER_TOO_SMALL = -6
CDBS_E_TOO_LARGE = -7
CDBS_E_UNSUPPORTED = -8
CDBS_E_SECURITY = -9
CDBS_E_EXISTS = -10

# ---- model ids (cdbs_model; cdbs_abi.h) ----
MODEL_RELATIONAL = 1
MODEL_DOCUMENT = 2
MODEL_VECTOR = 3
MODEL_TIME_SERIES = 4
MODEL_GRAPH = 5

# ---- bounds (cdbs_abi.h; mirror for caller-side validation) ----
MAX_KEY_LEN = 512
MAX_VAL_LEN = 64 * 1024
MAX_ROW_LEN = 64 * 1024
MAX_COLLECTION_NAME_LEN = 64

_STATUS_NAME = {
    CDBS_E_INVALID_ARG: "INVALID_ARG",
    CDBS_E_NOMEM: "NOMEM",
    CDBS_E_SHUTDOWN: "SHUTDOWN",
    CDBS_E_AGAIN: "AGAIN",
    CDBS_E_NOT_FOUND: "NOT_FOUND",
    CDBS_E_BUFFER_TOO_SMALL: "BUFFER_TOO_SMALL",
    CDBS_E_TOO_LARGE: "TOO_LARGE",
    CDBS_E_UNSUPPORTED: "UNSUPPORTED",
    CDBS_E_SECURITY: "SECURITY",
    CDBS_E_EXISTS: "EXISTS",
}


class BindingError(RuntimeError):
    """The serve shared library could not be located or loaded."""


class ServeError(RuntimeError):
    """A ``cdbs_*`` call returned a non-OK status.

    :param status: the raw ``cdbs_status`` integer.
    :param op: the operation name, for the message.
    """

    def __init__(self, status: int, op: str) -> None:
        self.status = status
        name = _STATUS_NAME.get(status, str(status))
        super().__init__(f"{op} failed: CDBS_E_{name} ({status})")


class _Collection(Structure):
    """Mirror of ``cdbs_collection`` (cdbs_abi.h)."""

    _fields_ = (
        ("name", c_char * (MAX_COLLECTION_NAME_LEN + 1)),
        ("name_len", c_size_t),
        ("model", c_uint32),
        ("store_id", c_uint64),
        ("full_text", c_int),
    )


@dataclass(frozen=True)
class Collection:
    """A public, live store reported by catalog enumeration.

    :param name: the store name.
    :param model: a ``MODEL_*`` value.
    :param store_id: the stable core object id.
    :param full_text: whether the store has full-text settings.
    """

    name: str
    model: int
    store_id: int
    full_text: bool


def _find_serve_library(explicit: str | None = None) -> str:
    """Locate ``libcdbs_abi.so``.

    Order: an explicit path, ``$CDBS_SERVE_LIB``, then the serve submodule's
    build directories under the umbrella (``build-plain`` first, then the
    sanitizer builds). Raises :class:`BindingError` with build guidance if none
    is found.

    :param explicit: an explicit path, taking precedence over the environment.
    :returns: the resolved shared-library path.
    """
    if explicit:
        return explicit
    env = os.environ.get("CDBS_SERVE_LIB")
    if env:
        return env
    here = Path(__file__).resolve()
    umbrella = here.parents[2]  # .../db-combolite
    serve = umbrella / "combolite-serve"
    candidates = [
        serve / b / "libcdbs_abi.so" for b in ("build-plain", "build-asan", "build", "build-tsan")
    ]
    candidates += [
        Path("/usr/local/lib/libcdbs_abi.so"),
        Path("/usr/lib/libcdbs_abi.so"),
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    raise BindingError(
        "libcdbs_abi.so not found. Build it: `cd combolite-serve && cmake -S . -B build-plain "
        "&& cmake --build build-plain --target cdbs_abi`. Or set CDBS_SERVE_LIB."
    )


def _register(lib: ctypes.CDLL) -> None:
    """Declare every bound ``cdbs_*`` signature on ``lib`` (purely declarative).

    :param lib: the loaded shared library.
    """
    u8p = POINTER(ctypes.c_uint8)
    lib.cdbs_store_open.argtypes = [POINTER(c_void_p), ctypes.c_char_p, ctypes.c_char_p]
    lib.cdbs_store_open.restype = c_int
    lib.cdbs_store_open_keyed.argtypes = [
        POINTER(c_void_p),
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_char_p,
    ]
    lib.cdbs_store_open_keyed.restype = c_int
    lib.cdbs_store_close.argtypes = [c_void_p]
    lib.cdbs_store_close.restype = c_int

    lib.cdbs_kv_put.argtypes = [c_void_p, u8p, c_size_t, u8p, c_size_t]
    lib.cdbs_kv_put.restype = c_int
    lib.cdbs_kv_get.argtypes = [c_void_p, u8p, c_size_t, u8p, c_size_t, POINTER(c_size_t)]
    lib.cdbs_kv_get.restype = c_int
    lib.cdbs_kv_del.argtypes = [c_void_p, u8p, c_size_t]
    lib.cdbs_kv_del.restype = c_int
    lib.cdbs_kv_cas.argtypes = [c_void_p, u8p, c_size_t, u8p, c_size_t, u8p, c_size_t]
    lib.cdbs_kv_cas.restype = c_int
    lib.cdbs_kv_count.argtypes = [c_void_p, POINTER(c_size_t)]
    lib.cdbs_kv_count.restype = c_int
    lib.cdbs_kv_key_at.argtypes = [c_void_p, c_size_t, u8p, c_size_t, POINTER(c_size_t)]
    lib.cdbs_kv_key_at.restype = c_int

    lib.cdbs_catalog_next.argtypes = [c_void_p, c_uint64, POINTER(_Collection), POINTER(c_int)]
    lib.cdbs_catalog_next.restype = c_int
    lib.cdbs_row_scan_next.argtypes = [
        c_void_p,
        c_uint64,
        c_uint64,
        POINTER(c_uint64),
        u8p,
        c_size_t,
        POINTER(c_size_t),
        POINTER(c_int),
    ]
    lib.cdbs_row_scan_next.restype = c_int


_LIB_CACHE: dict[str, ctypes.CDLL] = {}


def _load(explicit: str | None = None) -> ctypes.CDLL:
    """Load and register ``libcdbs_abi.so``, cached per resolved path.

    :param explicit: an explicit path; otherwise resolved from the environment.
    :returns: the registered shared library.
    """
    path = _find_serve_library(explicit)
    lib = _LIB_CACHE.get(path)
    if lib is None:
        try:
            lib = ctypes.CDLL(path)
        except OSError as exc:  # pragma: no cover - environment specific
            raise BindingError(f"failed to load {path}: {exc}") from exc
        _register(lib)
        _LIB_CACHE[path] = lib
    return lib


def _buf(data: bytes) -> ctypes.Array[ctypes.c_uint8]:
    """Return a ``uint8_t[]`` view of ``data``.

    An empty ``bytes`` maps to a valid, non-NULL zero-length array, matching the
    ABI contract that a zero-length value/expected is passed non-NULL with len 0
    (a NULL pointer with len 0 would be rejected as INVALID_ARG).

    :param data: the bytes to wrap.
    :returns: a ctypes array (zero-length for empty input).
    """
    return (ctypes.c_uint8 * len(data))(*data)


def _check(status: int, op: str) -> None:
    """Raise :class:`ServeError` unless ``status`` is OK.

    :param status: the ``cdbs_status`` returned.
    :param op: the operation name for the error message.
    """
    if status != CDBS_OK:
        raise ServeError(status, op)


class ServeStore:
    """A combolite-serve store handle over the ``cdbs_*`` C ABI.

    Open with :meth:`open` (or :meth:`open_keyed` for the enclave master key) and
    use as a context manager; the handle is closed on exit. Every method holds the
    engine lock for its call (the ABI is synchronous).
    """

    def __init__(self, handle: c_void_p, lib: ctypes.CDLL) -> None:
        """Wrap an open handle. Prefer :meth:`open` / :meth:`open_keyed`.

        :param handle: the opaque ``cdbs_store *``.
        :param lib: the loaded shared library.
        """
        self._h: c_void_p | None = handle
        self._lib = lib

    @classmethod
    def open(cls, path: str, namespace: str, *, lib_path: str | None = None) -> ServeStore:
        """Open (creating if absent) a store at ``path`` under ``namespace``.

        :param path: filesystem base path; its parent directory must exist.
        :param namespace: the document-pool label (1..64 bytes).
        :param lib_path: an explicit ``libcdbs_abi.so`` path (first load only).
        :returns: an open :class:`ServeStore`.
        """
        lib = _load(lib_path)
        out = c_void_p()
        _check(
            lib.cdbs_store_open(byref(out), path.encode(), namespace.encode()),
            "cdbs_store_open",
        )
        return cls(out, lib)

    @classmethod
    def open_keyed(
        cls, path: str, namespace: str, master_key_uri: str, *, lib_path: str | None = None
    ) -> ServeStore:
        """Open with a master key provisioned, enabling the enclave lane.

        :param path: filesystem base path.
        :param namespace: the document-pool label.
        :param master_key_uri: a key reference, ``env://VAR`` only.
        :param lib_path: an explicit ``libcdbs_abi.so`` path (first load only).
        :returns: an open :class:`ServeStore`.
        """
        lib = _load(lib_path)
        out = c_void_p()
        _check(
            lib.cdbs_store_open_keyed(
                byref(out), path.encode(), namespace.encode(), master_key_uri.encode()
            ),
            "cdbs_store_open_keyed",
        )
        return cls(out, lib)

    def _handle(self) -> c_void_p:
        """Return the live handle or raise if closed.

        :returns: the opaque handle.
        """
        if self._h is None:
            raise ServeError(CDBS_E_INVALID_ARG, "use after close")
        return self._h

    def close(self) -> None:
        """Close the handle (idempotent)."""
        if self._h is not None:
            self._lib.cdbs_store_close(self._h)
            self._h = None

    def __enter__(self) -> ServeStore:
        """Enter the context, returning self."""
        return self

    def __exit__(self, *exc: object) -> None:
        """Close the handle on context exit."""
        self.close()

    # ---- KV document lane (cdbs_kv_*) -----------------------------------------

    def kv_put(self, key: bytes, value: bytes) -> None:
        """Store ``value`` under ``key`` (upsert); key/value may be any bytes.

        :param key: 1..512 bytes.
        :param value: 0..64 KiB.
        """
        _check(
            self._lib.cdbs_kv_put(self._handle(), _buf(key), len(key), _buf(value), len(value)),
            "cdbs_kv_put",
        )

    def kv_get(self, key: bytes) -> bytes | None:
        """Return the value stored under ``key``, or None if absent.

        Uses a size probe then a single sized read, so no fixed cap is assumed.

        :param key: the lookup key.
        :returns: the stored bytes, or None.
        """
        h, kb = self._handle(), _buf(key)
        need = c_size_t(0)
        st = self._lib.cdbs_kv_get(h, kb, len(key), None, 0, byref(need))
        if st == CDBS_E_NOT_FOUND:
            return None
        if st == CDBS_OK:
            return b""  # found, zero-length value
        if st != CDBS_E_BUFFER_TOO_SMALL:
            raise ServeError(st, "cdbs_kv_get")
        out = (ctypes.c_uint8 * need.value)()
        _check(self._lib.cdbs_kv_get(h, kb, len(key), out, need.value, byref(need)), "cdbs_kv_get")
        return bytes(out[: need.value])

    def kv_delete(self, key: bytes) -> bool:
        """Delete ``key``; return True if it existed, False otherwise.

        :param key: the key to delete.
        :returns: whether a value was removed.
        """
        st = self._lib.cdbs_kv_del(self._handle(), _buf(key), len(key))
        if st == CDBS_E_NOT_FOUND:
            return False
        _check(st, "cdbs_kv_del")
        return True

    def kv_cas(self, key: bytes, expected: bytes, new_value: bytes) -> bool:
        """Compare-and-swap: set ``key`` to ``new_value`` only if it holds ``expected``.

        :param key: the key.
        :param expected: the required current value.
        :param new_value: the value to set on a match.
        :returns: True on swap, False if the key is absent or the value did not
            match (CDBS_E_NOT_FOUND / CDBS_E_AGAIN).
        """
        st = self._lib.cdbs_kv_cas(
            self._handle(),
            _buf(key),
            len(key),
            _buf(expected),
            len(expected),
            _buf(new_value),
            len(new_value),
        )
        if st in (CDBS_E_NOT_FOUND, CDBS_E_AGAIN):
            return False
        _check(st, "cdbs_kv_cas")
        return True

    def kv_count(self) -> int:
        """Return the number of keys in the store.

        :returns: the key count.
        """
        n = c_size_t(0)
        _check(self._lib.cdbs_kv_count(self._handle(), byref(n)), "cdbs_kv_count")
        return n.value

    def kv_keys(self) -> list[bytes]:
        """Return every key in the store (index order).

        :returns: the list of keys.
        """
        h = self._handle()
        out: list[bytes] = []
        for i in range(self.kv_count()):
            need = c_size_t(0)
            st = self._lib.cdbs_kv_key_at(h, i, None, 0, byref(need))
            if st == CDBS_OK:
                out.append(b"")
                continue
            if st != CDBS_E_BUFFER_TOO_SMALL:
                raise ServeError(st, "cdbs_kv_key_at")
            kb = (ctypes.c_uint8 * need.value)()
            _check(self._lib.cdbs_kv_key_at(h, i, kb, need.value, byref(need)), "cdbs_kv_key_at")
            out.append(bytes(kb[: need.value]))
        return out

    # ---- read-only inspection (ABI 0.5) ---------------------------------------

    def collections(self) -> Iterator[Collection]:
        """Enumerate the public, live stores (enclave/dropped excluded).

        :returns: an iterator of :class:`Collection`.
        """
        h = self._handle()
        after = 0
        while True:
            col = _Collection()
            done = c_int(0)
            st = self._lib.cdbs_catalog_next(h, after, byref(col), byref(done))
            _check(st, "cdbs_catalog_next")
            if done.value:
                return
            yield Collection(
                name=col.name[: col.name_len].decode(errors="replace"),
                model=col.model,
                store_id=col.store_id,
                full_text=bool(col.full_text),
            )
            after = col.store_id

    def scan_rows(self, store_id: int) -> Iterator[tuple[int, bytes]]:
        """Scan a document / row-layout store, yielding ``(entry_id, raw_bytes)``.

        The bytes are the row's raw canonical ``cdb_value`` encoding; decode with
        the value reader in :mod:`combolite_selfdoc.facade` if needed.

        :param store_id: the store to scan (from :meth:`collections`).
        :returns: an iterator of (entry id, canonical row bytes).
        """
        h = self._handle()
        after = 0
        buf = (ctypes.c_uint8 * MAX_ROW_LEN)()
        while True:
            entry = c_uint64(0)
            length = c_size_t(0)
            done = c_int(0)
            _check(
                self._lib.cdbs_row_scan_next(
                    h, store_id, after, byref(entry), buf, MAX_ROW_LEN, byref(length), byref(done)
                ),
                "cdbs_row_scan_next",
            )
            if done.value:
                return
            yield entry.value, bytes(buf[: length.value])
            after = entry.value
