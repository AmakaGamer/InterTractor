from __future__ import annotations

import dataclasses

from fastapi.testclient import TestClient

from rodi.api.app import create_app
from rodi.api.errors import ApiProblem
from rodi.api.settings import ApiSettings
from rodi.services import Services, get_services


def _client(**overrides: object) -> TestClient:
    app = create_app(ApiSettings(**overrides), get_services(use_mocks=True))
    return TestClient(app, raise_server_exceptions=False)


def test_health_with_mock_services_lists_mocked_modules() -> None:
    response = _client().get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["mocks"] is True
    assert len(body["mocked"]) == 4
    assert body["mocked"] == sorted(body["mocked"])
    assert body["version"]
    assert body["schema_version"]


def test_health_reports_no_mocks_when_nothing_is_mocked() -> None:
    real = dataclasses.replace(get_services(use_mocks=True), mocked=frozenset())
    assert isinstance(real, Services)

    body = TestClient(create_app(ApiSettings(), real)).get("/health").json()

    assert body["mocks"] is False
    assert body["mocked"] == []


def test_unknown_route_returns_typed_error_without_traceback() -> None:
    response = _client().get("/does-not-exist")

    assert response.status_code == 404
    assert set(response.json()) == {"code", "message", "element_id"}
    assert response.json()["code"] == "http_404"


def test_api_problem_maps_to_typed_error_body() -> None:
    app = create_app(ApiSettings(), get_services(use_mocks=True))

    @app.get("/unsupported")
    async def unsupported() -> None:
        raise ApiProblem(415, "unsupported_media", "Not an image")

    response = TestClient(app).get("/unsupported")

    assert response.status_code == 415
    assert response.json() == {"code": "unsupported_media", "message": "Not an image", "element_id": None}


def test_unexpected_exception_is_hidden_behind_typed_500() -> None:
    app = create_app(ApiSettings(), get_services(use_mocks=True))

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    response = TestClient(app, raise_server_exceptions=False).get("/boom")

    assert response.status_code == 500
    assert response.json()["code"] == "internal_error"
    assert "secret internal detail" not in response.text


def test_cors_allows_only_configured_origin() -> None:
    client = _client(cors_origins=["http://allowed.test"])

    allowed = client.get("/health", headers={"Origin": "http://allowed.test"})
    other = client.get("/health", headers={"Origin": "http://evil.test"})

    assert allowed.headers.get("access-control-allow-origin") == "http://allowed.test"
    assert "access-control-allow-origin" not in other.headers


def test_invalid_settings_are_rejected() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ApiSettings(max_image_mb=0)
