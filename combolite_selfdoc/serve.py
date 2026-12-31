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
    c_char_p,
    c_double,
    c_int,
    c_int64,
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

# ---- relational value types (CDBS_VAL_*; cdbs_abi.h) ----
VAL_NULL = 0
VAL_INT = 1
VAL_F64 = 2
VAL_BOOL = 3
VAL_STRING = 4
VAL_BINARY = 5

MAX_TABLE_COLUMNS = 64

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


class _Column(Structure):
    """Mirror of ``cdbs_column`` (cdbs_abi.h)."""

    _fields_ = (
        ("name", c_char_p),
        ("name_len", c_size_t),
        ("type", c_uint32),
        ("not_null", c_int),
    )


class _Value(Structure):
    """Mirror of ``cdbs_value`` (cdbs_abi.h)."""

    _fields_ = (
        ("type", c_uint32),
        ("i64", c_int64),
        ("f64", c_double),
        ("boolean", c_int),
        ("ptr", c_void_p),
        ("len", c_size_t),
    )


class _FieldValue(Structure):
    """Mirror of ``cdbs_field_value`` (cdbs_abi.h)."""

    _fields_ = (
        ("field_id", c_uint64),
        ("value", _Value),
    )


@dataclass(frozen=True)
class Column:
    """A typed column spec for :meth:`ServeStore.create_table`.

    :param name: the column name.
    :param type: a ``VAL_*`` type (not ``VAL_NULL``).
    :param not_null: whether the column rejects a null row value.
    """

    name: str
    type: int
    not_null: bool = False


@dataclass(frozen=True)
class Table:
    """A created relational table: its store id and column field ids.

    :param store_id: the table store id (for inserts and scans).
    :param field_ids: column name to catalog-assigned field id.
    """

    store_id: int
    field_ids: dict[str, int]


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

    lib.cdbs_table_create.argtypes = [
        c_void_p,
        c_char_p,
        c_size_t,
        POINTER(_Column),
        c_uint32,
        POINTER(c_uint64),
        POINTER(c_uint64),
    ]
    lib.cdbs_table_create.restype = c_int
    lib.cdbs_table_insert.argtypes = [
        c_void_p,
        c_uint64,
        POINTER(_FieldValue),
        c_uint32,
        POINTER(c_uint64),
    ]
    lib.cdbs_table_insert.restype = c_int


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


def _set_value(v: _Value, py: object, keep: list[object]) -> None:
    """Fill a ``cdbs_value`` from a Python value, inferring its type.

    ``None`` is a null row value; ``bool`` maps before ``int`` (bool is an int
    subclass). String/binary bytes are held in ``keep`` so the pointer stays valid
    for the duration of the call.

    :param v: the value struct to fill.
    :param py: the Python value (None / bool / int / float / str / bytes).
    :param keep: a list the caller keeps alive across the C call.
    :raises ServeError: for an unsupported Python type.
    """
    if py is None:
        v.type = VAL_NULL
    elif isinstance(py, bool):
        v.type, v.boolean = VAL_BOOL, 1 if py else 0
    elif isinstance(py, int):
        v.type, v.i64 = VAL_INT, py
    elif isinstance(py, float):
        v.type, v.f64 = VAL_F64, py
    elif isinstance(py, (str, bytes)):
        data = py.encode() if isinstance(py, str) else py
        v.type = VAL_STRING if isinstance(py, str) else VAL_BINARY
        buf = ctypes.create_string_buffer(data, max(len(data), 1))  # non-NULL even if empty
        keep.append(buf)
        v.ptr = ctypes.cast(buf, c_void_p)
        v.len = len(data)
    else:
        raise ServeError(CDBS_E_INVALID_ARG, f"unsupported value type {type(py).__name__}")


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

    # ---- relational lane (ABI 0.9) --------------------------------------------

    def create_table(self, name: str, columns: list[Column]) -> Table:
        """Create a row-layout table with typed columns.

        :param name: the table name (1..64 bytes).
        :param columns: 1..64 column specs.
        :returns: a :class:`Table` with the store id and column field ids.
        """
        n = len(columns)
        arr = (_Column * n)()
        names = [c.name.encode() for c in columns]  # keep encoded names alive
        for i, (col, enc) in enumerate(zip(columns, names, strict=True)):
            arr[i].name = enc
            arr[i].name_len = len(enc)
            arr[i].type = col.type
            arr[i].not_null = 1 if col.not_null else 0
        out_store = c_uint64(0)
        fids = (c_uint64 * n)()
        _check(
            self._lib.cdbs_table_create(
                self._handle(), name.encode(), len(name.encode()), arr, n, byref(out_store), fids
            ),
            "cdbs_table_create",
        )
        return Table(out_store.value, {columns[i].name: fids[i] for i in range(n)})

    def table_insert(self, table_store: int, row: dict[int, object]) -> int:
        """Insert one row as ``{field_id: value}``; returns the new entry id.

        Field order does not matter (the ABI sorts by field id). Values are typed
        from their Python type (None/bool/int/float/str/bytes).

        :param table_store: a table store id (from :meth:`create_table`).
        :param row: column field id to value.
        :returns: the inserted row's entry id.
        """
        n = len(row)
        arr = (_FieldValue * n)()
        keep: list[object] = []
        for i, (fid, py) in enumerate(row.items()):
            arr[i].field_id = fid
            _set_value(arr[i].value, py, keep)
        out_entry = c_uint64(0)
        _check(
            self._lib.cdbs_table_insert(self._handle(), table_store, arr, n, byref(out_entry)),
            "cdbs_table_insert",
        )
        return out_entry.value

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
