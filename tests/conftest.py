"""Shared fixtures: locate the shared library, else skip the facade suite."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Make the package importable without an install step.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from combolite_selfdoc import facade  # noqa: E402


@pytest.fixture(scope="session")
def lib_available() -> str:
    """Resolve libcombolite.so or skip the whole facade suite with guidance."""
    try:
        return facade._find_library(os.environ.get("COMBOLITE_LIB"))
    except facade.BindingError as exc:
        pytest.skip(str(exc))
        raise  # unreachable; keeps type-checkers happy


@pytest.fixture()
def conn(tmp_path: Path, lib_available: str):
    """A fresh facade connection over a throwaway database."""
    base = str(tmp_path / "selfdoc")
    c = facade.Conn(base, create=True)
    try:
        yield c
    finally:
        c.close()
