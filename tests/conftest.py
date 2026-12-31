"""Shared fixtures: locate the shared library, else skip the facade suite."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

# Make the package importable without an install step.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from combolite_selfdoc import (
    facade,  # noqa: E402
    serve,  # noqa: E402
)
from combolite_selfdoc.ingest import BODY_MAX_BYTES  # noqa: E402


@pytest.fixture(scope="session")
def lib_available() -> str:
    """Resolve libcombolite.so or skip the whole facade suite with guidance."""
    try:
        return facade._find_library(os.environ.get("COMBOLITE_LIB"))
    except facade.BindingError as exc:
        pytest.skip(str(exc))
        raise  # unreachable; keeps type-checkers happy


@pytest.fixture()
def conn(tmp_path: Path, lib_available: str) -> Iterator[facade.Conn]:
    """A fresh facade connection over a throwaway database."""
    base = str(tmp_path / "selfdoc")
    # Raised body bound so ADR-body document tests (ingest/retrieve) can store a
    # markdown larger than one page (ADR-0042).
    c = facade.Conn(base, create=True, max_record_bytes=BODY_MAX_BYTES)
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(scope="session")
def serve_lib_available() -> str:
    """Resolve libcdbs_abi.so (the serve lane) or skip the serve suite."""
    try:
        return serve._find_serve_library(os.environ.get("CDBS_SERVE_LIB"))
    except serve.BindingError as exc:
        pytest.skip(str(exc))
        raise  # unreachable; keeps type-checkers happy


@pytest.fixture()
def serve_store(tmp_path: Path, serve_lib_available: str) -> Iterator[serve.ServeStore]:
    """A fresh serve-lane store over a throwaway database."""
    base = str(tmp_path / "serve_selfdoc")
    s = serve.ServeStore.open(base, "tenant_a", lib_path=serve_lib_available)
    try:
        yield s
    finally:
        s.close()
