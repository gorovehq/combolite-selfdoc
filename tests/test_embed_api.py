"""The keyed API embedder (#38): real embeddings behind the Embedder protocol, tested offline.

The HTTP transport is injected, so the vector-shaping + fail-closed logic is exercised
without a network call or a real key. The offline stub stays the default (``from_env``), so
the rest of the suite remains hermetic.
"""

from __future__ import annotations

import json

import pytest

from combolite_selfdoc import embed

_DIMS = 4


def _fake_transport(embedding: list[float]) -> embed.Transport:
    """A transport returning a canned OpenAI-shaped embeddings response."""

    def post(url: str, headers: dict[str, str], body: bytes) -> bytes:
        assert headers["Authorization"].startswith("Bearer ")
        assert json.loads(body)["input"]  # the text was sent
        return json.dumps({"data": [{"embedding": embedding}]}).encode("utf-8")

    return post


def test_api_embedder_normalizes_and_reports_provenance() -> None:
    """A well-shaped response becomes a unit vector; model/dims are provenance."""
    emb = embed.ApiEmbedder(
        "text-embedding-3-small",
        _DIMS,
        endpoint="https://example/v1/embeddings",
        api_key="test-key",
        transport=_fake_transport([3.0, 0.0, 4.0, 0.0]),
    )
    vec = emb.embed("hello")
    assert len(vec) == _DIMS
    assert pytest.approx(sum(c * c for c in vec), rel=1e-6) == 1.0  # unit length
    assert emb.model == "text-embedding-3-small"
    assert emb.dims == _DIMS
    assert embed.Embedder in type(emb).__mro__ or isinstance(emb, embed.Embedder)


def test_api_embedder_wrong_dimension_fails_closed() -> None:
    """A response whose embedding is the wrong length is rejected."""
    emb = embed.ApiEmbedder(
        "m", _DIMS, endpoint="https://e", api_key="k", transport=_fake_transport([1.0, 2.0])
    )
    with pytest.raises(ValueError, match="dimension"):
        emb.embed("x")


def test_api_embedder_requires_key_and_endpoint() -> None:
    """Construction fails closed without a key or endpoint."""
    with pytest.raises(ValueError, match="api_key"):
        embed.ApiEmbedder("m", _DIMS, endpoint="https://e", api_key="")
    with pytest.raises(ValueError, match="endpoint"):
        embed.ApiEmbedder("m", _DIMS, endpoint="", api_key="k")
    # Scheme guard (SSRF / scheme hardening): only http(s) endpoints are accepted.
    with pytest.raises(ValueError, match="http"):
        embed.ApiEmbedder("m", _DIMS, endpoint="file:///etc/passwd", api_key="k")


def test_api_transport_refuses_non_http_url() -> None:
    """The default urllib transport refuses a non-http(s) URL (scheme guard at the call site)."""
    with pytest.raises(ValueError, match="non-http"):
        embed._urllib_post("ftp://host/x", {}, b"{}")


def test_from_env_defaults_to_stub(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no SELFDOC_EMBEDDER, the offline stub is selected (hermetic default)."""
    monkeypatch.delenv("SELFDOC_EMBEDDER", raising=False)
    assert isinstance(embed.from_env(), embed.StubEmbedder)


def test_from_env_api_builds_configured_embedder(monkeypatch: pytest.MonkeyPatch) -> None:
    """SELFDOC_EMBEDDER=api builds an ApiEmbedder from the env config (no network)."""
    monkeypatch.setenv("SELFDOC_EMBEDDER", "api")
    monkeypatch.setenv("SELFDOC_EMBED_ENDPOINT", "https://example/v1/embeddings")
    monkeypatch.setenv("SELFDOC_EMBED_MODEL", "text-embedding-3-small")
    monkeypatch.setenv("SELFDOC_EMBED_DIMS", str(_DIMS))
    monkeypatch.setenv("SELFDOC_EMBED_API_KEY", "test-key")
    emb = embed.from_env()
    assert isinstance(emb, embed.ApiEmbedder)
    assert emb.dims == _DIMS


def test_from_env_api_without_key_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """SELFDOC_EMBEDDER=api without a key fails closed."""
    monkeypatch.setenv("SELFDOC_EMBEDDER", "api")
    monkeypatch.setenv("SELFDOC_EMBED_ENDPOINT", "https://e")
    monkeypatch.setenv("SELFDOC_EMBED_MODEL", "m")
    monkeypatch.setenv("SELFDOC_EMBED_DIMS", str(_DIMS))
    monkeypatch.delenv("SELFDOC_EMBED_API_KEY", raising=False)
    with pytest.raises(ValueError, match="api_key"):
        embed.from_env()
