r"""Safe CMBQL literal rendering.

The facade's ``cdb_conn_exec`` takes CMBQL as text and the ctypes lane cannot
build binary ``cdb_value`` bind parameters, so ingest interpolates values into
the statement. That is an injection surface (CWE-89-class): every interpolated
value MUST pass through these helpers, which escape exactly the sequences the
CMBQL lexer unescapes in a double-quoted string (``\\`` ``"`` ``\\n`` ``\\r``
``\\t`` ``\\0``). Numeric values are rendered from a validated ``int``.
"""

from __future__ import annotations

_STRING_ESCAPES = (
    ("\\", "\\\\"),  # backslash first, so later escapes are not re-escaped
    ('"', '\\"'),
    ("\n", "\\n"),
    ("\r", "\\r"),
    ("\t", "\\t"),
    ("\x00", ""),  # a NUL would terminate the source text; drop it
)


def quote_str(s: str) -> str:
    """Render ``s`` as a CMBQL double-quoted string literal, fully escaped."""
    out = s
    for raw, esc in _STRING_ESCAPES:
        out = out.replace(raw, esc)
    return f'"{out}"'


def lit_int(n: int) -> str:
    """Render an integer literal (rejects non-int input via ``int()``)."""
    return str(int(n))
