"""ctypes binding to the combolite public facade ABI (``cdb_conn_*``).

The facade is the only sanctioned access lane for a consumer (ADR-0003,
facade-only access): a consumer links ``libcombolite.so`` and drives it through
the opaque, versioned C ABI declared in ``combolite/cdb_db.h`` -- never the
white-box engine headers. This module mirrors that ABI for Python:

* :class:`Conn` wraps ``cdb_conn_open`` / ``_close`` and the authoring surface
  (``cdb_conn_exec`` compiled CMBQL, ``cdb_conn_create_table`` typed-create) plus
  the streaming read query (``cdb_conn_query`` / ``cdb_query_next`` / ``_column``).
* The host environment is set up once per process by calling
  ``cdb_hostenv_init`` into oversized opaque buffers, so the C ops vtable never
  has to be re-declared here.

Struct layouts mirror ``include/combolite/cdb_db.h`` exactly; a change there must
be mirrored here (there is no size-probe helper on the facade yet, so this is a
hand-kept mirror, like the studio binding).
"""

from __future__ import annotations

import ctypes
import os
from collections.abc import Callable, Iterable
from ctypes import (
    POINTER,
    Structure,
    Union,
    byref,
    c_char,
    c_char_p,
    c_double,
    c_float,
    c_int,
    c_int64,
    c_size_t,
    c_uint,
    c_uint8,
    c_uint16,
    c_uint32,
    c_uint64,
    c_void_p,
)
from pathlib import Path

# ---- byte order (include/combolite/cdb_common.h); facade creates DBs little ----
ORDER_LITTLE = 0x4C
ORDER_BIG = 0x42

# ---- status codes (include/combolite/cdb_common.h) ----
CDB_OK = 0
CDB_E_INVALID_ARG = -1
CDB_E_UNSUPPORTED = -9
CDB_E_NOT_FOUND = -11
CDB_E_EXISTS = -14
CDB_E_SECURITY = -20  # security / authentication / permission denied (spec 12; enclaves)

# ---- value types (include/combolite/cdb_value.h, 0-based sequential) ----
TYPE_NULL = 0
TYPE_BOOL = 1
TYPE_INT = 2
TYPE_F64 = 3
TYPE_F32 = 4
TYPE_TIMESTAMP = 5
TYPE_REF = 6
TYPE_STRING = 7
TYPE_BINARY = 8
TYPE_DECIMAL = 9
TYPE_ARRAY = 10
TYPE_OBJECT = 11
TYPE_VECTOR = 12
TYPE_BLOB_REF = 13
TYPE_COLLATED_STRING = 14
TYPE_UNKNOWN = 15

# ---- durability (cdb_conn_durability) ----
DURABILITY_DEFAULT = 0
DURABILITY_FULL = 1
DURABILITY_NORMAL = 2
DURABILITY_OFF = 3

# ---- table layout ----
LAYOUT_ROW = 0
LAYOUT_COLUMN = 1

# Link-type mirror enums (ADR-0044). Values match cdb_conn_link_cardinality /
# cdb_conn_link_on_delete in the public header.
CDB_CONN_LINK_CARD_1_1 = 1
CDB_CONN_LINK_CARD_1_N = 2
CDB_CONN_LINK_CARD_N_M = 3
CDB_CONN_LINK_ON_DELETE_TOMBSTONE = 0
CDB_CONN_LINK_ON_DELETE_CASCADE = 1
CDB_CONN_LINK_ON_DELETE_REFUSE = 2

# Vector element type (cdb_vector_elem, cdb_value.h) -- F32 is all this lane uses.
CDB_VEC_F32 = 0
# Vector distance measure for a collection (cdb_conn_vec_measure mirror). Semantic
# ADR search uses cosine distance (1 - cosine similarity).
CDB_CONN_VEC_BASE = 0
CDB_CONN_VEC_COSINE = 1
CDB_CONN_VEC_DOT = 2
CDB_CONN_VEC_EUCLIDEAN = 3
CDB_CONN_VEC_HAMMING = 4

# cdb_decimal_mode: COMPACT fits 128-bit; the default encoding this lane writes.
DECIMAL_COMPACT = 1

# cdb_value_type (cdb_value.h) -- the field value types the TS lane uses.
CDB_TYPE_INT = 2
CDB_TYPE_F64 = 3
# Time-series precision (cdb_ts_precision, cdb_value.h).
CDB_TS_SECONDS = 0
CDB_TS_MILLIS = 1
CDB_TS_MICROS = 2
CDB_TS_NANOS = 3
# Late-point handling (cdb_conn_ts_late_mode mirror).
CDB_CONN_TS_LATE_ACCEPT = 0
CDB_CONN_TS_LATE_WITHIN = 1
CDB_CONN_TS_LATE_REJECT = 2
CDB_CONN_TS_LATE_HOLD = 3
# Must track the engine's CDB_CONN_TS_MAX_FIELDS (compile-time-asserted there).
CDB_CONN_TS_MAX_FIELDS = 16

_QUERY_ERR_MSG_CAP = 128
# Oversized opaque buffer for a cdb_value_writer (fields + its frame stack).
_WRITER_BUF_SIZE = 16384


class BindingError(RuntimeError):
    """The shared library could not be located or a facade call failed."""


class CdbStatusError(BindingError):
    """A facade call returned a non-OK ``cdb_status``."""

    def __init__(self, status: int, where: str, message: str = "") -> None:
        self.status = status
        self.where = where
        detail = f" ({message})" if message else ""
        super().__init__(f"{where} failed: cdb_status {status}{detail}")


class ConnConfig(Structure):
    """Mirror of ``cdb_conn_config``."""

    _fields_ = [
        ("create", c_uint),
        ("page_log2", c_uint),
        ("durability", c_int),
        ("max_open_stores", c_uint),
        ("max_record_bytes", c_size_t),
        # Appended last (core ADR-0049 #203): enclave master-key provisioning. A
        # URI ("env://VAR") resolves the master key at open; the facade accepts
        # only the env:// scheme. NULL (unset) disables enclave authoring.
        ("master_key_uri", c_char_p),
    ]


class ConnColumn(Structure):
    """Mirror of ``cdb_conn_column``."""

    _fields_ = [
        ("name", c_char_p),
        ("name_len", c_size_t),
        ("type", c_int),
        ("not_null", c_int),
        ("default_value", c_void_p),
        ("default_len", c_size_t),
    ]


class ConnTableDef(Structure):
    """Mirror of ``cdb_conn_table_def``."""

    _fields_ = [
        ("columns", POINTER(ConnColumn)),
        ("ncolumns", c_uint),
        ("primary_key", POINTER(c_uint)),
        ("npk", c_uint),
        ("keep", c_uint32),
        ("layout", c_int),
        ("group_rows", c_uint32),
        ("chunk_cap", c_uint32),
    ]


class ConnVecConfig(Structure):
    """Mirror of ``cdb_conn_vec_config`` (the facade vector-create shape)."""

    _fields_ = [
        ("elem", c_int),
        ("dims", c_uint32),
        ("measure", c_int),
        ("model", c_char_p),
        ("model_len", c_size_t),
        ("model_version", c_char_p),
        ("model_version_len", c_size_t),
    ]


class ConnTsField(Structure):
    """Mirror of ``cdb_conn_ts_field`` (a time-series field: id + value type)."""

    _fields_ = [
        ("id", c_uint64),
        ("type", c_uint8),
    ]


class ConnTsConfig(Structure):
    """Mirror of ``cdb_conn_ts_config`` (the facade TS series-create shape)."""

    _fields_ = [
        ("precision", c_uint8),
        ("window", c_int64),
        ("change_of_value", c_int),
        ("nfields", c_uint16),
        ("fields", ConnTsField * CDB_CONN_TS_MAX_FIELDS),
    ]


class QueryError(Structure):
    """Mirror of ``cdb_query_error``."""

    _fields_ = [
        ("code", c_int),
        ("line", c_uint32),
        ("column", c_uint32),
        ("message", c_char * _QUERY_ERR_MSG_CAP),
    ]

    def text(self) -> str:
        """Return the NUL-terminated diagnostic as ``str``."""
        return bytes(self.message).split(b"\x00", 1)[0].decode("utf-8", "replace")


class _CdbValueAs(Union):
    """The ``as`` union of ``cdb_value``.

    Only the scalar members this lane reads are named; ``_pad`` guarantees the
    union is at least as large as the C union (which also holds vector/decimal/
    ref structs), so ``cdb_value_read`` can never write past the buffer.
    """

    _fields_ = [
        ("boolean", c_int),
        ("i64", c_int64),
        ("f64", c_double),
        ("_pad", c_char * 64),
    ]


class CdbValue(Structure):
    """Mirror of ``cdb_value`` (read side), sized to decode with ``cdb_value_read``."""

    _fields_ = [
        ("type", c_int),
        ("tag", c_uint8),
        ("start", c_void_p),
        ("encoded_len", c_size_t),
        ("payload", c_void_p),
        ("payload_len", c_size_t),
        ("as_", _CdbValueAs),
    ]


def _find_library(explicit: str | None = None) -> str:
    """Locate ``libcombolite.so``.

    Order: an explicit path, ``$COMBOLITE_LIB``, then the umbrella's
    ``build-studio-*`` and ``build-shared`` outputs (the shared-library presets).
    Accelerated builds are preferred over the CPU-only build when several are
    present, so a GPU-capable ``.so`` is used when one has been built; the ABI is
    identical across presets, so the fallback is transparent.
    """
    if explicit:
        return explicit
    env = os.environ.get("COMBOLITE_LIB")
    if env:
        return env
    here = Path(__file__).resolve()
    umbrella = here.parents[2]  # .../db-combolite
    candidates = [
        umbrella / f"build-studio-{b}" / "combolite-core" / "libcombolite.so"
        for b in ("both", "cuda", "vulkan", "cpu")
    ]
    candidates += [
        umbrella / "combolite-core" / "build-shared" / "libcombolite.so",
        Path("/usr/local/lib/libcombolite.so"),
        Path("/usr/lib/libcombolite.so"),
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    raise BindingError(
        "libcombolite.so not found. Build it with the CUDA preset for GPU-accelerated "
        "vector work (includes Pascal sm_61): `cmake --preset studio-cuda && "
        "cmake --build --preset studio-cuda` (needs nvcc on PATH). With no CUDA toolkit, "
        "build the CPU preset instead: `cmake --preset studio-cpu && "
        "cmake --build --preset studio-cpu`. Or set COMBOLITE_LIB."
    )


def _register_enclave(lib: ctypes.CDLL) -> None:
    """Declare the enclave authoring signatures (core ADR-0049 #203).

    Split out of :class:`_Lib` so the loader's registration method stays within
    its statement budget; purely declarative, no behaviour.
    """
    lib.cdb_conn_create_enclave.argtypes = [
        c_void_p,
        c_char_p,
        c_size_t,
        c_uint64,
        c_uint32,
        POINTER(c_uint64),
    ]
    lib.cdb_conn_create_enclave.restype = c_int
    lib.cdb_conn_open_enclave.argtypes = [c_void_p, c_uint64]
    lib.cdb_conn_open_enclave.restype = c_int
    lib.cdb_conn_create_enclave_store.argtypes = [
        c_void_p,
        c_char_p,
        c_size_t,
        c_uint64,
        POINTER(c_uint64),
    ]
    lib.cdb_conn_create_enclave_store.restype = c_int


class _Lib:
    """Loads the shared library once and declares the facade signatures."""

    def __init__(self, path: str) -> None:
        self.path = path
        lib = ctypes.CDLL(path)
        self._lib = lib

        lib.cdb_hostenv_init.argtypes = [c_void_p, c_void_p]
        lib.cdb_hostenv_init.restype = None

        lib.cdb_conn_open.argtypes = [
            POINTER(c_void_p),
            c_void_p,
            c_char_p,
            POINTER(ConnConfig),
        ]
        lib.cdb_conn_open.restype = c_int

        lib.cdb_conn_close.argtypes = [c_void_p]
        lib.cdb_conn_close.restype = c_int

        lib.cdb_conn_exec.argtypes = [
            c_void_p,
            c_char_p,
            c_size_t,
            c_void_p,
            c_size_t,
            POINTER(QueryError),
        ]
        lib.cdb_conn_exec.restype = c_int

        lib.cdb_conn_create_table.argtypes = [
            c_void_p,
            c_char_p,
            c_size_t,
            POINTER(ConnTableDef),
            POINTER(c_uint64),
        ]
        lib.cdb_conn_create_table.restype = c_int

        # Vector-collection authoring through the facade (ADR-0008 S4a).
        lib.cdb_conn_create_vector.argtypes = [
            c_void_p,
            c_char_p,
            c_size_t,
            POINTER(ConnVecConfig),
            POINTER(c_uint64),
        ]
        lib.cdb_conn_create_vector.restype = c_int

        # ADR-0047 (core #205): time-series authoring through the facade.
        lib.cdb_conn_create_ts_store.argtypes = [
            c_void_p,
            c_char_p,
            c_size_t,
            c_int,
            c_int64,
            POINTER(c_uint64),
        ]
        lib.cdb_conn_create_ts_store.restype = c_int
        lib.cdb_conn_create_ts_series.argtypes = [
            c_void_p,
            c_char_p,
            c_size_t,
            c_char_p,
            c_size_t,
            POINTER(ConnTsConfig),
            POINTER(c_uint64),
        ]
        lib.cdb_conn_create_ts_series.restype = c_int

        # ADR-0049 (core #203): enclave authoring through the facade.
        _register_enclave(lib)

        # ADR-0044 (core #194): link-type authoring through the facade.
        lib.cdb_conn_create_link_type.argtypes = [
            c_void_p,
            c_char_p,
            c_size_t,
            c_int,  # cardinality (CDB_CONN_LINK_CARD_*)
            c_int,  # enforced (0/1)
            c_int,  # on_delete (CDB_CONN_LINK_ON_DELETE_*)
            POINTER(c_uint64),
        ]
        lib.cdb_conn_create_link_type.restype = c_int

        lib.cdb_conn_link_type_id.argtypes = [
            c_void_p,
            c_char_p,
            c_size_t,
            POINTER(c_uint64),
        ]
        lib.cdb_conn_link_type_id.restype = c_int

        lib.cdb_conn_query.argtypes = [
            c_void_p,
            c_char_p,
            c_size_t,
            POINTER(c_void_p),
            POINTER(QueryError),
        ]
        lib.cdb_conn_query.restype = c_int

        lib.cdb_query_next.argtypes = [c_void_p, POINTER(c_int)]
        lib.cdb_query_next.restype = c_int

        lib.cdb_query_column_count.argtypes = [c_void_p]
        lib.cdb_query_column_count.restype = c_size_t

        lib.cdb_value_read.argtypes = [c_void_p, c_size_t, c_int, POINTER(CdbValue)]
        lib.cdb_value_read.restype = c_int

        # Bind a typed parameter to a compiled read query ($0, $1, ...) before
        # iteration; user data stays a typed param, never interpolated into text.
        lib.cdb_query_bind.argtypes = [
            c_void_p,
            c_uint32,
            c_char_p,
            c_size_t,
            POINTER(CdbValue),
        ]
        lib.cdb_query_bind.restype = c_int

        # Writer functions, used to build bound parameters (the uncapped,
        # injection-safe value lane; CMBQL string literals cap at 512 bytes).
        lib.cdb_value_writer_init.argtypes = [c_void_p, c_void_p, c_size_t, c_int, c_int]
        lib.cdb_value_writer_init.restype = None
        lib.cdb_value_write_string.argtypes = [c_void_p, c_char_p, c_size_t]
        lib.cdb_value_write_string.restype = c_int
        lib.cdb_value_write_int.argtypes = [c_void_p, c_int64]
        lib.cdb_value_write_int.restype = c_int
        # Vector value writer: elems are host-order float32 for CDB_VEC_F32.
        lib.cdb_value_write_vector.argtypes = [c_void_p, c_int, c_uint64, c_void_p]
        lib.cdb_value_write_vector.restype = c_int
        lib.cdb_value_write_binary.argtypes = [c_void_p, c_void_p, c_size_t]
        lib.cdb_value_write_binary.restype = c_int
        lib.cdb_value_writer_len.argtypes = [c_void_p]
        lib.cdb_value_writer_len.restype = c_size_t

        lib.cdb_query_column.argtypes = [
            c_void_p,
            c_size_t,
            POINTER(c_int),
            POINTER(c_void_p),
            POINTER(c_size_t),
        ]
        lib.cdb_query_column.restype = c_int

        lib.cdb_query_close.argtypes = [c_void_p]
        lib.cdb_query_close.restype = c_int


_LIB_CACHE: dict[str, _Lib] = {}


def _lib(path: str | None = None) -> _Lib:
    resolved = _find_library(path)
    cached = _LIB_CACHE.get(resolved)
    if cached is None:
        cached = _Lib(resolved)
        _LIB_CACHE[resolved] = cached
    return cached


class Column:
    """A typed column spec for :meth:`Conn.create_table`."""

    __slots__ = ("name", "type", "not_null")

    def __init__(self, name: str, type_: int, not_null: bool = False) -> None:
        self.name = name
        self.type = type_
        self.not_null = not_null


class Row:
    """One result row: a tuple of ``(type, value)`` pairs, indexable by column."""

    __slots__ = ("_cells",)

    def __init__(self, cells: list[tuple[int, object]]) -> None:
        self._cells = cells

    def __len__(self) -> int:
        return len(self._cells)

    def __getitem__(self, i: int) -> object:
        return self._cells[i][1]

    def type(self, i: int) -> int:
        """Return the ``cdb_value_type`` of column ``i``."""
        return self._cells[i][0]


class Query:
    """An executing streaming query; iterate to get :class:`Row` objects."""

    def __init__(self, lib: _Lib, handle: c_void_p, keepalive: list[object] | None = None) -> None:
        self._lib = lib
        self._h = handle
        # Bound-param backing buffers must outlive the query (cdb_query_bind keeps
        # pointers into them for variable-size values).
        self._keepalive = keepalive or []

    def __iter__(self) -> Query:
        return self

    def __next__(self) -> Row:
        has = c_int(0)
        st = self._lib._lib.cdb_query_next(self._h, byref(has))
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_query_next")
        if not has.value:
            raise StopIteration
        return self._read_row()

    def _read_row(self) -> Row:
        ncols = self._lib._lib.cdb_query_column_count(self._h)
        cells: list[tuple[int, object]] = []
        for i in range(ncols):
            kind = c_int(0)
            data = c_void_p(0)
            length = c_size_t(0)
            st = self._lib._lib.cdb_query_column(
                self._h, i, byref(kind), byref(data), byref(length)
            )
            if st != CDB_OK:
                raise CdbStatusError(st, "cdb_query_column")
            cells.append(
                (kind.value, _decode_column(self._lib._lib, kind.value, data, length.value))
            )
        return Row(cells)

    def close(self) -> None:
        """Release the query (safe to call once)."""
        if self._h:
            self._lib._lib.cdb_query_close(self._h)
            self._h = c_void_p(0)

    def __enter__(self) -> Query:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


# Fixed scalars decode from the whole encoded value read by cdb_value_read.
_SCALAR_DECODERS: dict[int, Callable[[CdbValue], object]] = {
    TYPE_INT: lambda v: v.as_.i64,
    TYPE_BOOL: lambda v: bool(v.as_.boolean),
    TYPE_F64: lambda v: v.as_.f64,
}


def _decode_column(lib: ctypes.CDLL, kind: int, data: c_void_p, length: int) -> object:
    """Decode a column's bytes into a Python value.

    Variable-size types (string/binary) arrive as their decoded payload; fixed
    scalars arrive as the whole encoded value and are decoded with
    ``cdb_value_read`` (little-endian: the facade creates databases that way).
    """
    if not data or length == 0:
        return None
    if kind in (TYPE_STRING, TYPE_COLLATED_STRING):
        return ctypes.string_at(data, length).decode("utf-8", "replace")
    if kind == TYPE_BINARY:
        return ctypes.string_at(data, length)
    raw = ctypes.string_at(data, length)
    val = CdbValue()
    if lib.cdb_value_read(data, length, ORDER_LITTLE, byref(val)) != CDB_OK:
        return raw  # fall back to raw bytes on a decode miss
    decoder = _SCALAR_DECODERS.get(kind)
    return decoder(val) if decoder is not None else raw


class Vector:
    """A float32 embedding, bound as a ``$N`` parameter.

    Used for ``vec_insert`` (the stored embedding) and ``VectorSearch(... near: $N)``
    (the query embedding). Encoded via ``cdb_value_write_vector`` as ``CDB_VEC_F32``;
    the dimension count is ``len(data)`` and must match the collection's ``dims``.
    """

    __slots__ = ("data",)

    def __init__(self, data: Iterable[float]) -> None:
        """Build a vector from an iterable of floats (at least one dimension)."""
        self.data: tuple[float, ...] = tuple(float(x) for x in data)
        if not self.data:
            raise ValueError("Vector must have at least one dimension")

    def __len__(self) -> int:
        """Return the dimension count."""
        return len(self.data)


def _build_param(lib: ctypes.CDLL, value: object) -> tuple[CdbValue, object]:
    """Encode a Python ``int``/``str`` into a ``cdb_value`` bound parameter.

    Returns the value and the buffer backing it; the buffer must be kept alive
    for as long as the parameter is used (``cdb_value.start`` points into it).
    """
    writer = (c_char * _WRITER_BUF_SIZE)()
    if isinstance(value, bool):
        raise TypeError("bool parameters are not supported in this lane")
    if isinstance(value, int):
        enc: ctypes.Array[c_char] = (c_char * 32)()
        lib.cdb_value_writer_init(
            byref(writer), byref(enc), len(enc), ORDER_LITTLE, DECIMAL_COMPACT
        )
        if lib.cdb_value_write_int(byref(writer), value) != CDB_OK:
            raise CdbStatusError(CDB_E_INVALID_ARG, "cdb_value_write_int")
    elif isinstance(value, str):
        data = value.encode("utf-8")
        enc = (c_char * (len(data) + 64))()
        lib.cdb_value_writer_init(
            byref(writer), byref(enc), len(enc), ORDER_LITTLE, DECIMAL_COMPACT
        )
        if lib.cdb_value_write_string(byref(writer), data, len(data)) != CDB_OK:
            raise CdbStatusError(CDB_E_INVALID_ARG, "cdb_value_write_string")
    elif isinstance(value, Vector):
        # vec_insert reads its payload via reg_get_str (STRING/BINARY only), and
        # cdb_vec_insert then decodes those bytes as an encoded vector value. So
        # encode the vector value first, then wrap those bytes in a BINARY value:
        # the binary payload the engine reads back IS the encoded vector.
        dims = len(value.data)
        vec_buf = (c_char * (dims * 4 + 64))()
        lib.cdb_value_writer_init(
            byref(writer), byref(vec_buf), len(vec_buf), ORDER_LITTLE, DECIMAL_COMPACT
        )
        elems = (c_float * dims)(*value.data)
        if lib.cdb_value_write_vector(byref(writer), CDB_VEC_F32, dims, byref(elems)) != CDB_OK:
            raise CdbStatusError(CDB_E_INVALID_ARG, "cdb_value_write_vector")
        vec_len = lib.cdb_value_writer_len(byref(writer))
        bin_writer = (c_char * _WRITER_BUF_SIZE)()
        enc = (c_char * (vec_len + 64))()
        lib.cdb_value_writer_init(
            byref(bin_writer), byref(enc), len(enc), ORDER_LITTLE, DECIMAL_COMPACT
        )
        if lib.cdb_value_write_binary(byref(bin_writer), byref(vec_buf), vec_len) != CDB_OK:
            raise CdbStatusError(CDB_E_INVALID_ARG, "cdb_value_write_binary")
        elen = lib.cdb_value_writer_len(byref(bin_writer))
        val = CdbValue()
        if lib.cdb_value_read(byref(enc), elen, ORDER_LITTLE, byref(val)) != CDB_OK:
            raise CdbStatusError(CDB_E_INVALID_ARG, "cdb_value_read (vector param)")
        val.start = ctypes.cast(enc, c_void_p)
        val.encoded_len = elen
        return val, enc
    else:
        raise TypeError(f"unsupported parameter type: {type(value).__name__}")
    elen = lib.cdb_value_writer_len(byref(writer))
    val = CdbValue()
    if lib.cdb_value_read(byref(enc), elen, ORDER_LITTLE, byref(val)) != CDB_OK:
        raise CdbStatusError(CDB_E_INVALID_ARG, "cdb_value_read (param)")
    # cdb_value_read decodes payload/scalars but does not anchor start/encoded_len
    # to this buffer; a typed-table INSERT copies the whole encoded value, so pin
    # them to the encoding we just wrote.
    val.start = ctypes.cast(enc, c_void_p)
    val.encoded_len = elen
    return val, enc


def _build_bind_param(lib: ctypes.CDLL, value: object) -> tuple[CdbValue, object]:
    """Encode a parameter for the READ lane (``cdb_query_bind``).

    Differs from :func:`_build_param` only for :class:`Vector`: ``VectorSearch(...
    near: $N)`` wants a vector-typed value (the engine decodes it as the query
    embedding), whereas ``vec_insert`` reads raw bytes and needs the binary-wrapped
    form. ``int``/``str`` encode identically, so delegate those.
    """
    if isinstance(value, Vector):
        dims = len(value.data)
        enc = (c_char * (dims * 4 + 64))()
        writer = (c_char * _WRITER_BUF_SIZE)()
        lib.cdb_value_writer_init(
            byref(writer), byref(enc), len(enc), ORDER_LITTLE, DECIMAL_COMPACT
        )
        elems = (c_float * dims)(*value.data)
        if lib.cdb_value_write_vector(byref(writer), CDB_VEC_F32, dims, byref(elems)) != CDB_OK:
            raise CdbStatusError(CDB_E_INVALID_ARG, "cdb_value_write_vector")
        elen = lib.cdb_value_writer_len(byref(writer))
        val = CdbValue()
        if lib.cdb_value_read(byref(enc), elen, ORDER_LITTLE, byref(val)) != CDB_OK:
            raise CdbStatusError(CDB_E_INVALID_ARG, "cdb_value_read (vector bind)")
        val.start = ctypes.cast(enc, c_void_p)
        val.encoded_len = elen
        return val, enc
    return _build_param(lib, value)


class Conn:
    """An open connection to one ``.cdb`` database, driven via the facade."""

    def __init__(
        self,
        base: str,
        create: bool = True,
        lib_path: str | None = None,
        max_record_bytes: int = 0,
        master_key_uri: str = "",
    ) -> None:
        """Open (or create) a database at ``base``.

        ``max_record_bytes`` raises the engine's largest document-body / record
        bound (``cfg.doc_max``); ``0`` uses the facade default (4 KiB), which
        caps a document body at one page. A store that holds large bodies (an
        ADR's markdown) opens with it set -- see :data:`ingest.BODY_MAX_BYTES`.
        The engine bounds it at ``CDB_FACADE_MAX_RECORD`` (1 MiB) fail-closed.

        ``master_key_uri`` provisions the enclave master key (core ADR-0049 S4c):
        an ``env://VAR`` URI (the only scheme the facade accepts) whose variable
        holds the hex key. Set it to author or open an enclave; leave empty to
        disable enclave support. The URI references a secret -- never inline a key.
        """
        self._lib = _lib(lib_path)
        # Oversized opaque buffers for cdb_hostenv and cdb_env; cdb_hostenv_init
        # fills them and env points into he, so both must outlive the connection.
        self._he = (c_char * 8192)()
        self._env = (c_char * 2048)()
        self._lib._lib.cdb_hostenv_init(byref(self._he), byref(self._env))
        cfg = ConnConfig()
        cfg.create = 1 if create else 0
        cfg.max_record_bytes = max_record_bytes
        # Keep the encoded URI alive for the duration of the open call (cfg holds
        # the pointer; the facade copies it into owned memory during open).
        self._mk_uri = master_key_uri.encode("utf-8") if master_key_uri else None
        cfg.master_key_uri = self._mk_uri
        handle = c_void_p(0)
        st = self._lib._lib.cdb_conn_open(
            byref(handle), byref(self._env), base.encode("utf-8"), byref(cfg)
        )
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_conn_open")
        self._h = handle

    def close(self) -> None:
        """Close the connection (safe to call once)."""
        if self._h:
            self._lib._lib.cdb_conn_close(self._h)
            self._h = c_void_p(0)

    def __enter__(self) -> Conn:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def exec(self, cmbql: str, params: list[object] | None = None) -> None:
        """Run a CMBQL statement (DDL or DML), optionally with bound parameters.

        Parameters (referenced as ``$0``, ``$1``, ... in the statement) are the
        uncapped, injection-safe way to pass values: CMBQL string *literals* cap
        at 512 bytes, so anything larger (an ADR body) must be a parameter.
        """
        lib = self._lib._lib
        err = QueryError()
        blob = cmbql.encode("utf-8")
        n = len(params) if params else 0
        arr = None
        keepalive: list[object] = []
        if n:
            arr = (CdbValue * n)()
            for i, p in enumerate(params or []):
                val, backing = _build_param(lib, p)
                arr[i] = val
                keepalive.append(backing)
        st = lib.cdb_conn_exec(self._h, blob, len(blob), arr, n, byref(err))
        # keepalive must outlive the call: the params point into those buffers.
        del keepalive
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_conn_exec", err.text())

    def create_table(
        self, name: str, columns: list[Column], primary_key: list[int] | None = None
    ) -> int:
        """Create a typed relational store and return its store id."""
        n = len(columns)
        arr = (ConnColumn * n)()
        keep_names = [c.name.encode("utf-8") for c in columns]
        for i, (col, nm) in enumerate(zip(columns, keep_names, strict=True)):
            arr[i].name = nm
            arr[i].name_len = len(nm)
            arr[i].type = col.type
            arr[i].not_null = 1 if col.not_null else 0
            arr[i].default_value = None
            arr[i].default_len = 0
        definition = ConnTableDef()
        definition.columns = arr
        definition.ncolumns = n
        pk = primary_key or []
        if pk:
            pk_arr = (c_uint * len(pk))(*pk)
            definition.primary_key = pk_arr
            definition.npk = len(pk)
        else:
            pk_arr = None
            definition.npk = 0
        definition.layout = LAYOUT_ROW
        store = c_uint64(0)
        nm = name.encode("utf-8")
        st = self._lib._lib.cdb_conn_create_table(
            self._h, nm, len(nm), byref(definition), byref(store)
        )
        # Keep pk_arr/arr alive through the call (local refs suffice).
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_conn_create_table")
        return store.value

    def create_vector(
        self,
        name: str,
        dims: int,
        measure: int = CDB_CONN_VEC_COSINE,
        model: str = "",
        model_version: str = "",
    ) -> int:
        """Create a float32 vector collection and return its store id (ADR-0008 S4a).

        ``dims`` is the embedding dimension (1..65535); ``measure`` the distance
        (default cosine). ``model``/``model_version`` record provenance of the
        embedding model. Author vectors with ``exec("vec_insert INTO VECTORS ...",
        [Vector(...)])`` and search with ``VectorSearch(..., near: $0)``.
        """
        cfg = ConnVecConfig()
        cfg.elem = CDB_VEC_F32
        cfg.dims = dims
        cfg.measure = measure
        model_b = model.encode("utf-8")
        version_b = model_version.encode("utf-8")
        cfg.model = model_b or None
        cfg.model_len = len(model_b)
        cfg.model_version = version_b or None
        cfg.model_version_len = len(version_b)
        store = c_uint64(0)
        nm = name.encode("utf-8")
        st = self._lib._lib.cdb_conn_create_vector(self._h, nm, len(nm), byref(cfg), byref(store))
        # model_b/version_b stay referenced through the call (cfg holds pointers).
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_conn_create_vector")
        return store.value

    def create_ts_store(
        self,
        name: str,
        late_mode: int = CDB_CONN_TS_LATE_ACCEPT,
        lateness: int = 0,
    ) -> int:
        """Create an (empty) time-series store and return its id (ADR-0047 S4b).

        A usable TS store comes from this typed create, not ``exec("CREATE STORE
        ... MODEL timeseries")`` (which makes a generic, unusable store). Add
        series with :meth:`create_ts_series`.
        """
        store = c_uint64(0)
        nm = name.encode("utf-8")
        st = self._lib._lib.cdb_conn_create_ts_store(
            self._h, nm, len(nm), late_mode, lateness, byref(store)
        )
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_conn_create_ts_store")
        return store.value

    def create_ts_series(
        self,
        store: str,
        name: str,
        fields: Iterable[tuple[int, int]],
        precision: int = CDB_TS_MILLIS,
        window: int = 0,
    ) -> int:
        """Create (or return) a series in a TS store and return its id (ADR-0047).

        ``fields`` is an iterable of ``(field_id, value_type)`` pairs, ids strictly
        increasing. A bare ``APPEND ... VALUE x`` targets field id 1, so a cadence
        series uses a single field with id 1. Append points with
        ``exec("APPEND INTO TIMESERIES ... SERIES <id> TIME <t> VALUE <v>")`` and
        read them with ``TimeSeries(store:, series:, ...)``.
        """
        cfg = ConnTsConfig()
        cfg.precision = precision
        cfg.window = window
        cfg.change_of_value = 0
        field_list = list(fields)
        if not field_list or len(field_list) > CDB_CONN_TS_MAX_FIELDS:
            raise CdbStatusError(-1, "create_ts_series", "nfields out of range")
        cfg.nfields = len(field_list)
        for i, (fid, ftype) in enumerate(field_list):
            cfg.fields[i].id = fid
            cfg.fields[i].type = ftype
        series = c_uint64(0)
        sb = store.encode("utf-8")
        nb = name.encode("utf-8")
        st = self._lib._lib.cdb_conn_create_ts_series(
            self._h, sb, len(sb), nb, len(nb), byref(cfg), byref(series)
        )
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_conn_create_ts_series")
        return series.value

    def create_enclave(
        self,
        key_ref: str,
        rotate_interval: int = 0,
        rotate_overdue: int = 0,
    ) -> int:
        """Create + open an enclave, returning its id (core ADR-0049 S4c).

        ``key_ref`` resolves the enclave's own key; the facade accepts only the
        ``env://VAR`` scheme (anything else, e.g. ``file://``, is rejected
        fail-closed). Requires the connection to have been opened with
        ``master_key_uri`` set, else the engine fails closed (CDB_E_SECURITY).
        Place a document store in the enclave with :meth:`create_enclave_store`.
        """
        kb = key_ref.encode("utf-8")
        out = c_uint64(0)
        st = self._lib._lib.cdb_conn_create_enclave(
            self._h, kb, len(kb), rotate_interval, rotate_overdue, byref(out)
        )
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_conn_create_enclave")
        return out.value

    def open_enclave(self, enclave_id: int) -> None:
        """Open an existing enclave (by id) so its stores decrypt (ADR-0049).

        The recorded key reference is resolved and authenticated against a root
        page; a wrong key fails closed (CDB_E_SECURITY). Requires ``master_key_uri``
        on the connection.
        """
        st = self._lib._lib.cdb_conn_open_enclave(self._h, enclave_id)
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_conn_open_enclave")

    def create_enclave_store(self, name: str, enclave_id: int) -> int:
        """Create a DOCUMENT store inside an open enclave, returning its id.

        The enclave must already be open in this session (its key encrypts the
        store's pages). Author bodies with ``exec("INSERT INTO ...")`` and read
        them with ``query_*`` once the enclave is open; a read without the enclave
        open fails closed (CDB_E_SECURITY). Document model only (ADR-0049).
        """
        nb = name.encode("utf-8")
        out = c_uint64(0)
        st = self._lib._lib.cdb_conn_create_enclave_store(
            self._h, nb, len(nb), enclave_id, byref(out)
        )
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_conn_create_enclave_store")
        return out.value

    def create_link_type(
        self,
        name: str,
        cardinality: int = CDB_CONN_LINK_CARD_N_M,
        enforced: bool = False,
        on_delete: int = CDB_CONN_LINK_ON_DELETE_TOMBSTONE,
    ) -> int:
        """Define a link type and return its engine-assigned id (ADR-0044).

        Raises :class:`CdbStatusError` with ``CDB_E_EXISTS`` if the name is
        already a link type; recover an existing type's id with
        :meth:`link_type_id`.
        """
        out = c_uint64(0)
        nm = name.encode("utf-8")
        st = self._lib._lib.cdb_conn_create_link_type(
            self._h, nm, len(nm), cardinality, 1 if enforced else 0, on_delete, byref(out)
        )
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_conn_create_link_type")
        return out.value

    def link_type_id(self, name: str) -> int | None:
        """Return an existing link type's id by name, or ``None`` if absent.

        The idempotent companion to :meth:`create_link_type` (create; on
        ``CDB_E_EXISTS`` look up).
        """
        out = c_uint64(0)
        nm = name.encode("utf-8")
        st = self._lib._lib.cdb_conn_link_type_id(self._h, nm, len(nm), byref(out))
        if st == CDB_E_NOT_FOUND:
            return None
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_conn_link_type_id")
        return out.value

    def ensure_link_type(
        self,
        name: str,
        cardinality: int = CDB_CONN_LINK_CARD_N_M,
    ) -> int:
        """Idempotently ensure a link type exists; return its id.

        Creates it, or recovers the id if it already exists -- so a repeated
        ingest over the same database is safe.
        """
        try:
            return self.create_link_type(name, cardinality)
        except CdbStatusError as exc:
            if exc.status != CDB_E_EXISTS:
                raise
            existing = self.link_type_id(name)
            if existing is None:  # pragma: no cover - EXISTS then missing is impossible
                raise
            return existing

    def query(self, cmbql: str, params: list[object] | None = None) -> Query:
        """Compile and start a CMBQL read query; iterate the returned object.

        ``params`` bind ``$0``, ``$1``, ... as typed values (never interpolated):
        a :class:`Vector` binds as the query embedding for ``VectorSearch(... near:
        $N)``; ``int``/``str`` bind as scalars. Binding happens before iteration.
        """
        lib = self._lib._lib
        err = QueryError()
        blob = cmbql.encode("utf-8")
        handle = c_void_p(0)
        st = lib.cdb_conn_query(self._h, blob, len(blob), byref(handle), byref(err))
        if st != CDB_OK:
            raise CdbStatusError(st, "cdb_conn_query", err.text())
        keepalive: list[object] = []
        for i, p in enumerate(params or []):
            val, backing = _build_bind_param(lib, p)
            keepalive.append(backing)
            bst = lib.cdb_query_bind(handle, i, None, 0, byref(val))
            if bst != CDB_OK:
                lib.cdb_query_close(handle)
                raise CdbStatusError(bst, "cdb_query_bind")
        return Query(self._lib, handle, keepalive)

    def query_rows(self, cmbql: str, params: list[object] | None = None) -> list[Row]:
        """Convenience: run a query and materialize all rows."""
        q = self.query(cmbql, params)
        try:
            return list(q)
        finally:
            q.close()
