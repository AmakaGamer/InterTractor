"""API test fixtures: app on tmp_path dirs, mock services, deterministic inspection ids."""

from __future__ import annotations

import itertools
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from rodi.api.app import create_app
from rodi.api.settings import ApiSettings
from rodi.services import Services, get_services

# tests/ has no __init__.py (importlib mode): make the sibling helper module importable under both
# ``python -m pytest`` and plain ``pytest``.
_HERE = str(Path(__file__).parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

ClientFactory = Callable[..., TestClient]


@pytest.fixture
def mock_services() -> Services:
    return get_services(use_mocks=True)


@pytest.fixture
def make_client(tmp_path: Path, mock_services: Services) -> ClientFactory:
    """Build a client; ``services``/``id_factory`` and any ``ApiSettings`` field can be overridden."""

    def build(
        *,
        services: Services | None = None,
        id_factory: Callable[[], str] | None = None,
        **settings: Any,
    ) -> TestClient:
        counter = itertools.count(1)
        cfg = ApiSettings(
            inspections_dir=tmp_path / "inspections",
            upload_dir=tmp_path / "uploads",
            **settings,
        )
        factory = id_factory or (lambda: f"insp{next(counter):04d}")
        app = create_app(cfg, services or mock_services, factory)
        return TestClient(app, raise_server_exceptions=False)

    return build


@pytest.fixture
def client(make_client: ClientFactory) -> TestClient:
    return make_client()


def wait_job(client: TestClient, job_id: str, timeout_s: float = 5.0) -> dict[str, Any]:
    """Poll ``GET /jobs/{id}`` until the job is done or failed."""
    deadline = time.monotonic() + timeout_s
    while True:
        body: dict[str, Any] = client.get(f"/jobs/{job_id}").json()
        if body["state"] in ("done", "failed") or time.monotonic() > deadline:
            return body
        time.sleep(0.02)
