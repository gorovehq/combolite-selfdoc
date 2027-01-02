"""Embedding of ADR text into vectors for semantic search (ADR-0008 S4a).

The ingest/search code depends on the :class:`Embedder` protocol, not a specific
model, so a real embedding model (external, keyed) can be dropped in later without
touching the vector lane. The default :class:`StubEmbedder` is **deterministic and
offline** -- no network, no API key -- which keeps tests hermetic (topic-testing,
workflow-secrets): the same text always maps to the same unit vector, so an ADR's
own text retrieves that ADR as the nearest hit (an exact vector match).

A stub hash embedding carries no real semantic similarity; it exercises the lane
(create -> embed -> vec_insert -> VectorSearch -> map back), which is selfdoc's
job (ADR-0001). Swapping in a real model is an :class:`Embedder` implementation.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import struct
from collections.abc import Callable
from typing import Protocol, runtime_checkable

__all__ = ["ApiEmbedder", "Embedder", "StubEmbedder", "Transport", "from_env"]

#: A pluggable HTTP transport: ``(url, headers, body) -> response bytes``. Injected in tests
#: so the API embedder is exercised without a network call.
Transport = Callable[[str, "dict[str, str]", bytes], bytes]


@runtime_checkable
class Embedder(Protocol):
    """Turns text into a fixed-dimension embedding vector."""

    @property
    def dims(self) -> int:
        """The embedding dimension (every vector this embedder returns has this length)."""
        ...

    @property
    def model(self) -> str:
        """A stable model identifier, recorded as the vector collection's provenance."""
        ...

    @property
    def model_version(self) -> str:
        """A stable model version, recorded alongside :attr:`model`."""
        ...

    def embed(self, text: str) -> list[float]:
        """Return the unit-norm embedding of ``text`` (length :attr:`dims`)."""
        ...


class StubEmbedder:
    """A deterministic, offline embedder: SHA-256 of the text expanded to a unit vector.

    Deterministic (same text -> same vector) and dependency-free, so tests are
    hermetic and an ADR's own text is its own nearest neighbour. It is **not**
    semantically meaningful -- it proves the vector lane, not retrieval quality.
    """

    def __init__(self, dims: int = 16) -> None:
        """Create a stub embedder producing unit vectors of ``dims`` float32s."""
        if dims < 1:
            raise ValueError("dims must be at least 1")
        self._dims = dims

    @property
    def dims(self) -> int:
        """The embedding dimension."""
        return self._dims

    @property
    def model(self) -> str:
        """Model identifier recorded as the collection's provenance."""
        return "stub-sha256"

    @property
    def model_version(self) -> str:
        """Model version recorded alongside :attr:`model`."""
        return "1"

    def embed(self, text: str) -> list[float]:
        """Return the deterministic unit-norm embedding of ``text``.

        Expands SHA-256 of the UTF-8 text with a counter until there are enough
        bytes for ``dims`` float32 components, maps each to ``[-1, 1)``, then
        normalizes to unit length (a zero vector falls back to the first axis, so
        the result is always a valid unit vector for cosine distance).
        """
        raw = bytearray()
        counter = 0
        needed = self._dims * 4
        data = text.encode("utf-8")
        while len(raw) < needed:
            raw += hashlib.sha256(data + counter.to_bytes(4, "little")).digest()
            counter += 1
        comps = [
            (struct.unpack_from("<I", raw, i * 4)[0] / 2147483647.5) - 1.0
            for i in range(self._dims)
        ]
        norm = math.sqrt(sum(c * c for c in comps))
        if norm == 0.0:
            comps[0] = 1.0
            norm = 1.0
        return [c / norm for c in comps]


def _to_unit(comps: list[float]) -> list[float]:
    """Normalize ``comps`` to unit length (a zero vector becomes the first axis)."""
    norm = math.sqrt(sum(c * c for c in comps))
    if norm == 0.0:
        unit = [0.0] * len(comps)
        unit[0] = 1.0
        return unit
    return [c / norm for c in comps]


def _urllib_post(url: str, headers: dict[str, str], body: bytes) -> bytes:
    """Default transport: POST ``body`` to ``url`` and return the response bytes.

    The endpoint is operator-configured (env), not untrusted input, so the urllib call is
    trusted here; tests inject a fake transport instead of hitting the network.
    """
    import urllib.request  # noqa: PLC0415  # stdlib, lazy so the module imports without network use

    # Defense in depth (SSRF / scheme): only ever POST over http(s). The endpoint is
    # operator-configured, but guard the scheme at the call site so no file://, gopher://,
    # ftp:// etc. can ever be opened (also validated in ApiEmbedder.__init__).
    if not url.lower().startswith(("https://", "http://")):
        raise ValueError("refusing to fetch a non-http(s) URL")
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    # Justification: scheme-guarded (above) http(s) POST to the operator-configured endpoint
    # with a 30s timeout; the URL is config, not untrusted input. (noqa=ruff, nosec=bandit.)
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310  # nosec B310
        return bytes(response.read())


class ApiEmbedder:
    """A real, keyed embedder calling an OpenAI-compatible embeddings endpoint.

    Provider-agnostic: any endpoint that accepts ``{"model", "input"}`` and returns
    ``{"data": [{"embedding": [...]}]}`` works. The API key comes from the caller (the
    :func:`from_env` factory reads it from the environment / secret manager, never committed
    — workflow-secrets). The HTTP transport is injectable so the vector-shaping logic tests
    hermetically without a network call. Embeddings are normalized to unit length.
    """

    def __init__(
        self,
        model: str,
        dims: int,
        *,
        endpoint: str,
        api_key: str,
        model_version: str = "api",
        transport: Transport | None = None,
    ) -> None:
        """Create an API embedder; ``api_key`` and ``endpoint`` must be non-empty."""
        if dims < 1:
            raise ValueError("dims must be at least 1")
        if not api_key:
            raise ValueError("api_key must be non-empty")
        if not endpoint:
            raise ValueError("endpoint must be non-empty")
        if not endpoint.lower().startswith(("https://", "http://")):
            raise ValueError("endpoint must be an http(s) URL")
        self._model = model
        self._dims = dims
        self._endpoint = endpoint
        self._key = api_key
        self._model_version = model_version
        self._transport: Transport = transport or _urllib_post

    @property
    def dims(self) -> int:
        """The embedding dimension."""
        return self._dims

    @property
    def model(self) -> str:
        """The configured model identifier (collection provenance)."""
        return self._model

    @property
    def model_version(self) -> str:
        """The configured model version."""
        return self._model_version

    def embed(self, text: str) -> list[float]:
        """Return the unit-norm embedding of ``text`` from the API.

        :param text: the text to embed.
        :returns: a unit vector of length :attr:`dims`.
        :raises ValueError: if the response is malformed or the wrong dimension (fail-closed).
        """
        body = json.dumps({"model": self._model, "input": text}).encode("utf-8")
        headers = {"Authorization": f"Bearer {self._key}", "Content-Type": "application/json"}
        raw = self._transport(self._endpoint, headers, body)
        try:
            payload = json.loads(raw)
            vector = [float(x) for x in payload["data"][0]["embedding"]]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ValueError(f"malformed embeddings response: {exc}") from exc
        if len(vector) != self._dims:
            raise ValueError(f"embedding dimension {len(vector)} != expected {self._dims}")
        return _to_unit(vector)


def from_env() -> Embedder:
    """Select the embedder from the environment: the API embedder, or the offline stub.

    ``SELFDOC_EMBEDDER=api`` builds an :class:`ApiEmbedder` from ``SELFDOC_EMBED_ENDPOINT``,
    ``SELFDOC_EMBED_MODEL``, ``SELFDOC_EMBED_DIMS`` and ``SELFDOC_EMBED_API_KEY`` (the key
    from the secret manager / a git-ignored ``.env``, never committed). Anything else — the
    default — returns the deterministic offline :class:`StubEmbedder`, keeping the normal
    path and the test suite hermetic.

    :returns: the configured :class:`Embedder`.
    :raises ValueError: if ``api`` is selected but its configuration is incomplete.
    """
    if os.environ.get("SELFDOC_EMBEDDER", "stub").lower() != "api":
        return StubEmbedder()
    endpoint = os.environ.get("SELFDOC_EMBED_ENDPOINT", "")
    model = os.environ.get("SELFDOC_EMBED_MODEL", "")
    api_key = os.environ.get("SELFDOC_EMBED_API_KEY", "")
    try:
        dims = int(os.environ.get("SELFDOC_EMBED_DIMS", ""))
    except ValueError as exc:
        raise ValueError("SELFDOC_EMBED_DIMS must be a positive integer") from exc
    if not model:
        raise ValueError("SELFDOC_EMBED_MODEL must be set for the api embedder")
    return ApiEmbedder(model, dims, endpoint=endpoint, api_key=api_key)
