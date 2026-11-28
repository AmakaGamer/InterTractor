"""Request-size, pending-job, lock-table and error-text limits of the API."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from conftest import ClientFactory
from media import jpeg_bytes

from rodi.api.settings import ApiSettings
from rodi.api.uploads import request_cap_bytes
from rodi.contracts import JobKind

_SMALL = {"max_image_mb": 1, "max_video_mb": 1}
_CAP_BYTES = request_cap_bytes(ApiSettings(**_SMALL))


def _chunks(total_bytes: int, chunk_bytes: int = 64 * 1024) -> Iterator[bytes]:
    sent = 0
    while sent < total_bytes:
        size = min(chunk_bytes, total_bytes - sent)
        yield b"x" * size
        sent += size


def test_chunked_body_over_cap_is_413_typed(make_client: ClientFactory) -> None:
    client = make_client(**_SMALL)
    resp = client.post("/tyre-codes", content=_chunks(_CAP_BYTES + 1))
    assert resp.status_code == 413
    assert resp.json()["code"] == "too_large"


def test_chunked_multipart_over_cap_is_413_typed(make_client: ClientFactory) -> None:
    client = make_client(**_SMALL)
    inspection_id = client.post("/inspections").json()["inspection_id"]
    resp = client.post(
        f"/inspections/{inspection_id}/walkaround",
        content=_chunks(_CAP_BYTES + 1),
        headers={"content-type": "multipart/form-data; boundary=zzz"},
    )
    assert resp.status_code == 413
    assert resp.json()["code"] == "too_large"


def test_declared_content_length_over_cap_is_413(make_client: ClientFactory) -> None:
    client = make_client(**_SMALL)
    resp = client.post("/tyre-codes", content=b"x" * (_CAP_BYTES + 1))
    assert resp.status_code == 413


def test_body_exactly_at_cap_is_not_rejected_for_size(make_client: ClientFactory) -> None:
    client = make_client(**_SMALL)
    resp = client.post("/tyre-codes", content=_chunks(_CAP_BYTES))
    assert resp.status_code != 413
    assert resp.json()["code"] == "invalid_request"


def test_multipart_part_flood_is_rejected(make_client: ClientFactory) -> None:
    client = make_client()
    inspection_id = client.post("/inspections").json()["inspection_id"]
    files = [("files", (f"a{i}.jpg", jpeg_bytes(), "image/jpeg")) for i in range(40)]
    resp = client.post(f"/inspections/{inspection_id}/tyres/FL/sidewall", files=files)
    assert resp.status_code in (400, 413, 422)
    assert "code" in resp.json()


def test_pending_job_cap_returns_429_and_leaves_no_uploads(
    make_client: ClientFactory, tmp_path: Path
) -> None:
    client = make_client(max_pending_jobs=1)
    client.app.state.registry.create(JobKind.TREAD, "other")  # type: ignore[attr-defined]
    inspection_id = client.post("/inspections").json()["inspection_id"]
    resp = client.post(
        f"/inspections/{inspection_id}/tyres/FL/sidewall",
        files=[("files", ("a.jpg", jpeg_bytes(), "image/jpeg"))],
    )
    assert resp.status_code == 429
    assert resp.json()["code"] == "too_many_jobs"
    leftovers = [p for p in (tmp_path / "uploads").rglob("*") if p.is_file()]
    assert leftovers == []


def test_pending_cap_direct_on_registry() -> None:
    from rodi.api.errors import ApiProblem
    from rodi.api.jobs import JobRegistry

    registry = JobRegistry(max_pending=2)
    registry.create(JobKind.SIDEWALL, "a")
    registry.create(JobKind.TREAD, "a")
    try:
        registry.create(JobKind.TREAD, "a")
    except ApiProblem as exc:
        assert (exc.status_code, exc.code) == (429, "too_many_jobs")
    else:
        raise AssertionError("expected 429")


def test_get_unknown_inspection_creates_no_lock_entry(make_client: ClientFactory) -> None:
    client = make_client()
    store = client.app.state.store  # type: ignore[attr-defined]
    assert client.get("/inspections/doesnotexist").status_code == 404
    assert client.put("/inspections/doesnotexist/tyres/FL/sidewall", json={}).status_code in (404, 422)
    assert store._locks == {}


def test_http_error_messages_are_fixed_text(client: object) -> None:
    from fastapi.testclient import TestClient

    assert isinstance(client, TestClient)
    missing = client.get("/no/such/route/zzz-secret")
    assert missing.status_code == 404
    assert missing.json()["message"] == "Not found"
    wrong_method = client.delete("/health")
    assert wrong_method.status_code == 405
    assert wrong_method.json()["message"] == "Method not allowed"


def test_store_write_leaves_no_temp_files(make_client: ClientFactory, tmp_path: Path) -> None:
    client = make_client()
    client.post("/inspections")
    names = sorted(p.name for p in (tmp_path / "inspections").iterdir())
    assert len(names) == 1
    assert names[0].endswith(".json")
