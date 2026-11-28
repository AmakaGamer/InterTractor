"""Shared fixtures. Never put RODI data or real photos here: fixtures are synthetic."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from rodi.config import get_settings


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Tests never depend on a developer's .env or exported RODI_* variables."""
    monkeypatch.setenv("RODI_USE_MOCKS", "0")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
