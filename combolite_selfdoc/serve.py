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
    c_float,
    c_int,
    c_int64,
    c_size_t,
    c_uint8,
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

# ---- graph / link model (ABI 0.6; cdbs_abi.h) ----
LINK_OUT = 0  # edges where the entry is the source
LINK_IN = 1  # edges where the entry is the target
LINK_CARD_1_1 = 1
LINK_CARD_1_N = 2
LINK_CARD_N_M = 3  # many-to-many (general graph)
LINK_ON_DELETE_TOMBSTONE = 0
LINK_ON_DELETE_CASCADE = 1
LINK_ON_DELETE_REFUSE = 2

# ---- vector model (ABI 0.7 / 0.10; cdbs_abi.h) ----
VEC_ELEM_F32 = 0
VEC_ELEM_F16 = 1
VEC_ELEM_BF16 = 2
VEC_ELEM_I8 = 3
VEC_MEASURE_COSINE = 1
VEC_MEASURE_DOT = 2
MAX_VEC_DIMS = 4096
MAX_VEC_K = 256
MAX_VEC_MODEL_LEN = 64

# ---- time-series model (ABI 0.8; cdbs_abi.h) ----
TS_SECONDS = 0
TS_MILLIS = 1
TS_MICROS = 2
TS_NANOS = 3
MAX_TS_BATCH = 1024

# ---- enclave model (ABI 0.11; cdbs_abi.h) ----
MAX_KEYREF_LEN = 256

# ---- bounds (cdbs_abi.h; mirror for caller-side validation) ----
MAX_KEY_LEN = 512
MAX_VAL_LEN = 64 * 1024
MAX_ROW_LEN = 64 * 1024
MAX_COLLECTION_NAME_LEN = 64
MAX_LINK_TYPE_NAME_LEN = MAX_COLLECTION_NAME_LEN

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


class _Link(Structure):
    """Mirror of ``cdbs_link`` (cdbs_abi.h)."""

    _fields_ = (
        ("type", c_uint64),
        ("src_store", c_uint64),
        ("src_entry", c_uint64),
        ("tgt_store", c_uint64),
        ("tgt_entry", c_uint64),
        ("weight", c_float),
        ("flags", c_uint8),
    )


@dataclass(frozen=True)
class Link:
    """A directed graph edge read back from the store.

    :param type: the link-type id.
    :param src_store: source endpoint store id.
    :param src_entry: source endpoint entry id.
    :param tgt_store: target endpoint store id.
    :param tgt_entry: target endpoint entry id.
    :param weight: edge weight.
    """

    type: int
    src_store: int
    src_entry: int
    tgt_store: int
    tgt_entry: int
    weight: float


class _VecHit(Structure):
    """Mirror of ``cdbs_vec_hit`` (cdbs_abi.h)."""

    _fields_ = (
        ("entry", c_uint64),
        ("distance", c_double),
        ("source_store", c_uint64),
        ("source_entry", c_uint64),
        ("source_state", c_uint32),
    )


@dataclass(frozen=True)
class VecHit:
    """One nearest-neighbour hit from a vector search.

    :param entry: the matched vector's entry id.
    :param distance: distance under the base measure (smaller is closer).
    :param source_store: embedded-from store id (0 if none).
    :param source_entry: embedded-from entry id (0 if none).
    """

    entry: int
    distance: float
    source_store: int
    source_entry: int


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

    lib.cdbs_link_define_type.argtypes = [
        c_void_p,
        c_char_p,
        c_size_t,
        c_uint32,
        c_int,
        c_uint32,
        POINTER(c_uint64),
    ]
    lib.cdbs_link_define_type.restype = c_int
    lib.cdbs_link_find_type.argtypes = [
        c_void_p,
        c_char_p,
        c_size_t,
        POINTER(c_uint64),
        POINTER(c_int),
    ]
    lib.cdbs_link_find_type.restype = c_int
    lib.cdbs_link_add.argtypes = [
        c_void_p,
        c_uint64,
        c_uint64,
        c_uint64,
        c_uint64,
        c_uint64,
        c_float,
    ]
    lib.cdbs_link_add.restype = c_int
    lib.cdbs_link_remove.argtypes = [c_void_p, c_uint64, c_uint64, c_uint64, c_uint64, c_uint64]
    lib.cdbs_link_remove.restype = c_int
    lib.cdbs_link_list_next.argtypes = [
        c_void_p,
        c_uint64,
        c_uint64,
        c_int,
        c_uint64,
        POINTER(_Link),
        POINTER(_Link),
        POINTER(c_int),
    ]
    lib.cdbs_link_list_next.restype = c_int
    lib.cdbs_link_scan_next.argtypes = [c_void_p, POINTER(_Link), POINTER(_Link), POINTER(c_int)]
    lib.cdbs_link_scan_next.restype = c_int

    _register_vec(lib)
    _register_ts(lib)
    _register_enclave(lib)


def _register_enclave(lib: ctypes.CDLL) -> None:
    """Declare the enclave ``cdbs_enclave_*`` signatures on ``lib``.

    :param lib: the loaded shared library.
    """
    u8p = POINTER(ctypes.c_uint8)
    lib.cdbs_enclave_create.argtypes = [c_void_p, c_char_p, c_size_t, POINTER(c_uint64)]
    lib.cdbs_enclave_create.restype = c_int
    lib.cdbs_enclave_open.argtypes = [c_void_p, c_uint64]
    lib.cdbs_enclave_open.restype = c_int
    lib.cdbs_enclave_create_doc_store.argtypes = [
        c_void_p,
        c_char_p,
        c_size_t,
        c_uint64,
        POINTER(c_uint64),
    ]
    lib.cdbs_enclave_create_doc_store.restype = c_int
    lib.cdbs_enclave_doc_put.argtypes = [c_void_p, c_uint64, u8p, c_size_t, POINTER(c_uint64)]
    lib.cdbs_enclave_doc_put.restype = c_int
    lib.cdbs_enclave_doc_get.argtypes = [
        c_void_p,
        c_uint64,
        c_uint64,
        u8p,
        c_size_t,
        POINTER(c_size_t),
    ]
    lib.cdbs_enclave_doc_get.restype = c_int


def _register_ts(lib: ctypes.CDLL) -> None:
    """Declare the time-series ``cdbs_ts_*`` signatures on ``lib``.

    :param lib: the loaded shared library.
    """
    i64p = POINTER(c_int64)
    f64p = POINTER(c_double)
    lib.cdbs_ts_create.argtypes = [c_void_p, c_char_p, c_size_t, POINTER(c_uint64)]
    lib.cdbs_ts_create.restype = c_int
    lib.cdbs_ts_series.argtypes = [
        c_void_p,
        c_uint64,
        c_char_p,
        c_size_t,
        c_uint32,
        c_int,
        POINTER(c_uint64),
        POINTER(c_int),
    ]
    lib.cdbs_ts_series.restype = c_int
    lib.cdbs_ts_append.argtypes = [c_void_p, c_uint64, c_uint64, i64p, f64p, c_uint32]
    lib.cdbs_ts_append.restype = c_int
    lib.cdbs_ts_range.argtypes = [
        c_void_p,
        c_uint64,
        c_uint64,
        c_int64,
        c_int64,
        i64p,
        f64p,
        c_uint32,
        POINTER(c_uint32),
        POINTER(c_int64),
    ]
    lib.cdbs_ts_range.restype = c_int


def _register_vec(lib: ctypes.CDLL) -> None:
    """Declare the vector-lane ``cdbs_vec_*`` signatures on ``lib``.

    :param lib: the loaded shared library.
    """
    f32p = POINTER(c_float)
    hitp = POINTER(_VecHit)
    lib.cdbs_vec_create.argtypes = [
        c_void_p,
        c_char_p,
        c_size_t,
        c_uint32,
        c_uint32,
        c_char_p,
        c_size_t,
        c_char_p,
        c_size_t,
        POINTER(c_uint64),
    ]
    lib.cdbs_vec_create.restype = c_int
    lib.cdbs_vec_create_typed.argtypes = [
        c_void_p,
        c_char_p,
        c_size_t,
        c_uint32,
        c_uint32,
        c_uint32,
        c_char_p,
        c_size_t,
        c_char_p,
        c_size_t,
        POINTER(c_uint64),
    ]
    lib.cdbs_vec_create_typed.restype = c_int
    lib.cdbs_vec_insert.argtypes = [c_void_p, c_uint64, f32p, c_uint32, POINTER(c_uint64)]
    lib.cdbs_vec_insert.restype = c_int
    lib.cdbs_vec_insert_raw.argtypes = [c_void_p, c_uint64, c_void_p, c_uint32, POINTER(c_uint64)]
    lib.cdbs_vec_insert_raw.restype = c_int
    lib.cdbs_vec_search.argtypes = [
        c_void_p,
        c_uint64,
        f32p,
        c_uint32,
        c_uint32,
        hitp,
        POINTER(c_uint32),
    ]
    lib.cdbs_vec_search.restype = c_int
    lib.cdbs_vec_search_raw.argtypes = [
        c_void_p,
        c_uint64,
        c_void_p,
        c_uint32,
        c_uint32,
        hitp,
        POINTER(c_uint32),
    ]
    lib.cdbs_vec_search_raw.restype = c_int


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


def _link_from(link: _Link) -> Link:
    """Convert a ``_Link`` struct into a public :class:`Link`.

    :param link: the C struct read back from the store.
    :returns: the immutable public edge record.
    """
    return Link(
        type=link.type,
        src_store=link.src_store,
        src_entry=link.src_entry,
        tgt_store=link.tgt_store,
        tgt_entry=link.tgt_entry,
        weight=link.weight,
    )


def _hit_from(hit: _VecHit) -> VecHit:
    """Convert a ``_VecHit`` struct into a public :class:`VecHit`.

    :param hit: the C struct from a search.
    :returns: the immutable public hit record.
    """
    return VecHit(
        entry=hit.entry,
        distance=hit.distance,
        source_store=hit.source_store,
        source_entry=hit.source_entry,
    )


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

    # ---- graph / link lane (ABI 0.6) ------------------------------------------

    def define_link_type(
        self,
        name: str,
        *,
        cardinality: int = LINK_CARD_N_M,
        enforced: bool = False,
        on_delete: int = LINK_ON_DELETE_TOMBSTONE,
    ) -> int:
        """Define a link type (immediate commit); returns its id.

        :param name: the type name (1..64 bytes).
        :param cardinality: a ``LINK_CARD_*`` value (N_M for a general graph).
        :param enforced: reject an add that would break cardinality.
        :param on_delete: a ``LINK_ON_DELETE_*`` value.
        :returns: the assigned link-type id.
        """
        out = c_uint64(0)
        _check(
            self._lib.cdbs_link_define_type(
                self._handle(),
                name.encode(),
                len(name.encode()),
                cardinality,
                1 if enforced else 0,
                on_delete,
                byref(out),
            ),
            "cdbs_link_define_type",
        )
        return out.value

    def find_link_type(self, name: str) -> int | None:
        """Return a link type's id by name, or None if undefined.

        :param name: the type name.
        :returns: the type id, or None.
        """
        out = c_uint64(0)
        found = c_int(0)
        _check(
            self._lib.cdbs_link_find_type(
                self._handle(), name.encode(), len(name.encode()), byref(out), byref(found)
            ),
            "cdbs_link_find_type",
        )
        return out.value if found.value else None

    def ensure_link_type(self, name: str, **kw: int | bool) -> int:
        """Define a link type, or return the existing one's id (idempotent).

        :param name: the type name.
        :param kw: forwarded to :meth:`define_link_type`.
        :returns: the type id.
        """
        existing = self.find_link_type(name)
        if existing is not None:
            return existing
        return self.define_link_type(name, **kw)  # type: ignore[arg-type]

    def link_add(
        self,
        link_type: int,
        src_store: int,
        src_entry: int,
        tgt_store: int,
        tgt_entry: int,
        *,
        weight: float = 0.0,
    ) -> bool:
        """Add a directed edge; returns False if the live edge already exists.

        :param link_type: the link-type id.
        :param src_store: source store id.
        :param src_entry: source entry id.
        :param tgt_store: target store id.
        :param tgt_entry: target entry id.
        :param weight: edge weight.
        :returns: True if added, False if already present (CDBS_E_EXISTS).
        """
        st = self._lib.cdbs_link_add(
            self._handle(), link_type, src_store, src_entry, tgt_store, tgt_entry, weight
        )
        if st == CDBS_E_EXISTS:
            return False
        _check(st, "cdbs_link_add")
        return True

    def link_remove(
        self, link_type: int, src_store: int, src_entry: int, tgt_store: int, tgt_entry: int
    ) -> bool:
        """Remove a directed edge; returns False if it was not present.

        :param link_type: the link-type id.
        :param src_store: source store id.
        :param src_entry: source entry id.
        :param tgt_store: target store id.
        :param tgt_entry: target entry id.
        :returns: True if removed, False if absent (CDBS_E_NOT_FOUND).
        """
        st = self._lib.cdbs_link_remove(
            self._handle(), link_type, src_store, src_entry, tgt_store, tgt_entry
        )
        if st == CDBS_E_NOT_FOUND:
            return False
        _check(st, "cdbs_link_remove")
        return True

    def links(
        self, entry_store: int, entry_id: int, direction: int, link_type: int
    ) -> Iterator[Link]:
        """Enumerate one entry's live edges of a type in a direction.

        :param entry_store: the entry's store id.
        :param entry_id: the entry id.
        :param direction: ``LINK_OUT`` or ``LINK_IN``.
        :param link_type: the link-type id.
        :returns: an iterator of :class:`Link`.
        """
        h = self._handle()
        prev: _Link | None = None
        while True:
            out = _Link()
            done = c_int(0)
            _check(
                self._lib.cdbs_link_list_next(
                    h,
                    entry_store,
                    entry_id,
                    direction,
                    link_type,
                    byref(prev) if prev is not None else None,
                    byref(out),
                    byref(done),
                ),
                "cdbs_link_list_next",
            )
            if done.value:
                return
            yield _link_from(out)
            prev = out

    def scan_links(self) -> Iterator[Link]:
        """Enumerate every live edge in the store (all types).

        :returns: an iterator of :class:`Link`.
        """
        h = self._handle()
        prev: _Link | None = None
        while True:
            out = _Link()
            done = c_int(0)
            _check(
                self._lib.cdbs_link_scan_next(
                    h, byref(prev) if prev is not None else None, byref(out), byref(done)
                ),
                "cdbs_link_scan_next",
            )
            if done.value:
                return
            yield _link_from(out)
            prev = out

    # ---- vector lane (ABI 0.7 / 0.10) -----------------------------------------

    def create_vector(
        self,
        name: str,
        dims: int,
        model: str,
        model_version: str,
        *,
        measure: int = VEC_MEASURE_COSINE,
    ) -> int:
        """Create an f32 vector store; returns its store id.

        :param name: the store name (1..64 bytes).
        :param dims: the dimension count (1..4096).
        :param model: the embedding model name (required, 1..64 bytes).
        :param model_version: the model version (required, 1..64 bytes).
        :param measure: a ``VEC_MEASURE_*`` base distance.
        :returns: the vector store id.
        """
        out = c_uint64(0)
        mb, vb = model.encode(), model_version.encode()
        _check(
            self._lib.cdbs_vec_create(
                self._handle(), name.encode(), len(name.encode()), dims, measure,
                mb, len(mb), vb, len(vb), byref(out),
            ),
            "cdbs_vec_create",
        )
        return out.value

    def create_vector_typed(
        self,
        name: str,
        dims: int,
        elem: int,
        model: str,
        model_version: str,
        *,
        measure: int = VEC_MEASURE_COSINE,
    ) -> int:
        """Create a vector store with an explicit element type; returns its id.

        :param name: the store name (1..64 bytes).
        :param dims: the dimension count (1..4096).
        :param elem: a ``VEC_ELEM_*`` element type.
        :param model: the embedding model name (required).
        :param model_version: the model version (required).
        :param measure: a ``VEC_MEASURE_*`` base distance.
        :returns: the vector store id.
        """
        out = c_uint64(0)
        mb, vb = model.encode(), model_version.encode()
        _check(
            self._lib.cdbs_vec_create_typed(
                self._handle(), name.encode(), len(name.encode()), dims, elem, measure,
                mb, len(mb), vb, len(vb), byref(out),
            ),
            "cdbs_vec_create_typed",
        )
        return out.value

    def vec_insert(self, vec_store: int, vec: list[float]) -> int:
        """Insert an f32 vector; returns the new entry id.

        :param vec_store: an f32 vector store id.
        :param vec: the embedding (its length is the store's dims).
        :returns: the inserted entry id.
        """
        n = len(vec)
        arr = (c_float * n)(*vec)
        out = c_uint64(0)
        _check(
            self._lib.cdbs_vec_insert(self._handle(), vec_store, arr, n, byref(out)),
            "cdbs_vec_insert",
        )
        return out.value

    def vec_insert_raw(self, vec_store: int, elems: bytes, dims: int) -> int:
        """Insert a typed vector from raw element bytes; returns the entry id.

        :param vec_store: a typed vector store id.
        :param elems: the raw element bytes (``dims`` * element size).
        :param dims: the dimension count.
        :returns: the inserted entry id.
        """
        buf = _buf(elems)
        out = c_uint64(0)
        _check(
            self._lib.cdbs_vec_insert_raw(self._handle(), vec_store, buf, dims, byref(out)),
            "cdbs_vec_insert_raw",
        )
        return out.value

    def vec_search(self, vec_store: int, query: list[float], k: int) -> list[VecHit]:
        """Search an f32 vector store for the k nearest neighbours.

        :param vec_store: an f32 vector store id.
        :param query: the f32 query vector.
        :param k: the neighbour count (1..256).
        :returns: hits, nearest first.
        """
        arr = (c_float * len(query))(*query)
        hits = (_VecHit * k)()
        n = c_uint32(k)
        _check(
            self._lib.cdbs_vec_search(
                self._handle(), vec_store, arr, len(query), k, hits, byref(n)
            ),
            "cdbs_vec_search",
        )
        return [_hit_from(hits[i]) for i in range(n.value)]

    def vec_search_raw(self, vec_store: int, query: bytes, dims: int, k: int) -> list[VecHit]:
        """Search a typed vector store from raw query bytes for k neighbours.

        :param vec_store: a typed vector store id.
        :param query: the raw query element bytes.
        :param dims: the dimension count.
        :param k: the neighbour count (1..256).
        :returns: hits, nearest first.
        """
        buf = _buf(query)
        hits = (_VecHit * k)()
        n = c_uint32(k)
        _check(
            self._lib.cdbs_vec_search_raw(
                self._handle(), vec_store, buf, dims, k, hits, byref(n)
            ),
            "cdbs_vec_search_raw",
        )
        return [_hit_from(hits[i]) for i in range(n.value)]

    # ---- time-series lane (ABI 0.8) -------------------------------------------

    def create_timeseries(self, name: str) -> int:
        """Create a time-series store; returns its store id.

        :param name: the store name (1..64 bytes).
        :returns: the time-series store id.
        """
        out = c_uint64(0)
        _check(
            self._lib.cdbs_ts_create(self._handle(), name.encode(), len(name.encode()), byref(out)),
            "cdbs_ts_create",
        )
        return out.value

    def ts_series(
        self, ts_store: int, name: str, *, precision: int = TS_SECONDS, create: bool = True
    ) -> tuple[int, bool]:
        """Create or look up a named series; returns (series_id, created).

        :param ts_store: a time-series store id.
        :param name: the series name.
        :param precision: a ``TS_*`` timestamp precision.
        :param create: create the series if absent.
        :returns: the series id and whether it was created this call.
        """
        out = c_uint64(0)
        created = c_int(0)
        _check(
            self._lib.cdbs_ts_series(
                self._handle(), ts_store, name.encode(), len(name.encode()),
                precision, 1 if create else 0, byref(out), byref(created),
            ),
            "cdbs_ts_series",
        )
        return out.value, bool(created.value)

    def ts_append(self, ts_store: int, series: int, points: list[tuple[int, float]]) -> None:
        """Append (timestamp, value) points to a series atomically.

        :param ts_store: a time-series store id.
        :param series: a series id.
        :param points: (ts, value) points (1..1024 per call).
        """
        n = len(points)
        ts_arr = (c_int64 * n)(*(p[0] for p in points))
        val_arr = (c_double * n)(*(p[1] for p in points))
        _check(
            self._lib.cdbs_ts_append(self._handle(), ts_store, series, ts_arr, val_arr, n),
            "cdbs_ts_append",
        )

    def ts_range(
        self, ts_store: int, series: int, from_ts: int, to_ts: int, *, batch: int = MAX_TS_BATCH
    ) -> Iterator[tuple[int, float]]:
        """Read points with ``from_ts <= ts < to_ts``, oldest first (auto-paged).

        :param ts_store: a time-series store id.
        :param series: a series id.
        :param from_ts: inclusive lower timestamp.
        :param to_ts: exclusive upper timestamp.
        :param batch: points per underlying call (1..1024).
        :returns: an iterator of (timestamp, value).
        """
        h = self._handle()
        out_ts = (c_int64 * batch)()
        out_val = (c_double * batch)()
        cursor = from_ts
        while cursor < to_ts:
            n = c_uint32(0)
            nxt = c_int64(0)
            _check(
                self._lib.cdbs_ts_range(
                    h, ts_store, series, cursor, to_ts, out_ts, out_val, batch, byref(n), byref(nxt)
                ),
                "cdbs_ts_range",
            )
            for i in range(n.value):
                yield out_ts[i], out_val[i]
            if n.value == 0 or nxt.value <= cursor:
                return
            cursor = nxt.value

    # ---- enclave lane (ABI 0.11) ----------------------------------------------

    def enclave_create(self, key_ref: str) -> int:
        """Create an enclave keyed by ``key_ref``; returns its enclave id.

        Requires a store opened with :meth:`open_keyed` (a master key); otherwise
        every enclave call fails ``CDBS_E_SECURITY``.

        :param key_ref: an enclave key reference (``env://VAR``, 1..256 bytes).
        :returns: the enclave id.
        """
        out = c_uint64(0)
        kb = key_ref.encode()
        _check(
            self._lib.cdbs_enclave_create(self._handle(), kb, len(kb), byref(out)),
            "cdbs_enclave_create",
        )
        return out.value

    def enclave_open(self, enclave_id: int) -> None:
        """Open an existing enclave so its stores can be created/used.

        :param enclave_id: the enclave id.
        """
        _check(self._lib.cdbs_enclave_open(self._handle(), enclave_id), "cdbs_enclave_open")

    def enclave_create_doc_store(self, name: str, enclave_id: int) -> int:
        """Create a document store inside an open enclave; returns its store id.

        :param name: the store name (1..64 bytes).
        :param enclave_id: an open enclave id.
        :returns: the enclave document store id.
        """
        out = c_uint64(0)
        _check(
            self._lib.cdbs_enclave_create_doc_store(
                self._handle(), name.encode(), len(name.encode()), enclave_id, byref(out)
            ),
            "cdbs_enclave_create_doc_store",
        )
        return out.value

    def enclave_doc_put(self, enc_store: int, body: bytes) -> int:
        """Insert an encrypted document; returns the new entry id.

        :param enc_store: an enclave document store id.
        :param body: the document bytes (serve wraps them canonically).
        :returns: the inserted entry id.
        """
        out = c_uint64(0)
        bb = _buf(body)
        st = self._lib.cdbs_enclave_doc_put(self._handle(), enc_store, bb, len(body), byref(out))
        _check(st, "cdbs_enclave_doc_put")
        return out.value

    def enclave_doc_get(self, enc_store: int, entry: int) -> bytes:
        """Read an encrypted document back as its original bytes.

        Uses a size probe then a sized read, so no fixed cap is assumed.

        :param enc_store: an enclave document store id.
        :param entry: the document entry id.
        :returns: the decrypted document bytes.
        """
        h = self._handle()
        need = c_size_t(0)
        st = self._lib.cdbs_enclave_doc_get(h, enc_store, entry, None, 0, byref(need))
        if st == CDBS_OK:
            return b""
        if st != CDBS_E_BUFFER_TOO_SMALL:
            raise ServeError(st, "cdbs_enclave_doc_get")
        out = (ctypes.c_uint8 * need.value)()
        _check(
            self._lib.cdbs_enclave_doc_get(h, enc_store, entry, out, need.value, byref(need)),
            "cdbs_enclave_doc_get",
        )
        return bytes(out[: need.value])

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
