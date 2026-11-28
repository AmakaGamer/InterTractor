from __future__ import annotations

from fastapi.testclient import TestClient

from rodi.api.app import create_app
from rodi.api.settings import ApiSettings


def _client(**overrides: object) -> TestClient:
    return TestClient(create_app(ApiSettings(**overrides)), raise_server_exceptions=False)


def test_health_reports_ok_and_mock_mode() -> None:
    response = _client(mocks=True).get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["mocks"] is True
    assert body["version"]


def test_unknown_route_returns_typed_error_without_traceback() -> None:
    response = _client().get("/does-not-exist")

    assert response.status_code == 404
    assert set(response.json()) == {"code", "message", "element_id"}
    assert response.json()["code"] == "http_404"


def test_unexpected_exception_is_hidden_behind_typed_500() -> None:
    app = create_app(ApiSettings())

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
