"""Shared fixtures for tyre tests."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from rodi.tyre.sidewall import default_client


@pytest.fixture(autouse=True)
def _fresh_default_client() -> Iterator[None]:
    """The process-wide vision client must never leak between tests."""
    default_client.cache_clear()
    yield
    default_client.cache_clear()
