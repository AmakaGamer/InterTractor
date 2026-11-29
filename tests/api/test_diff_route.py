"""Check-in vs check-out route (L5 extra, D-021 engine, D-035 route)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from rodi.contracts import WalkaroundDiff
from tests.api import media
from tests.api.conftest import wait_job


def _inspection(client: TestClient, *, video: bool = True) -> str:
    insp_id: str = client.post("/inspections", json={}).json()["inspection_id"]
    if video:
        files = {"file": ("w.mp4", media.mp4_bytes(), "video/mp4")}
        queued = client.post(f"/inspections/{insp_id}/walkaround", files=files)
        assert wait_job(client, queued.json()["job_id"])["state"] == "done"
    return insp_id


def test_diff_returns_a_valid_walkaround_diff(client: TestClient) -> None:
    check_in, check_out = _inspection(client), _inspection(client)
    resp = client.get(f"/inspections/{check_out}/diff/{check_in}")
    assert resp.status_code == 200
    diff = WalkaroundDiff.model_validate_json(resp.content)
    assert diff.check_in_element_id != diff.check_out_element_id or diff.meta.extra.get("comparable") is False


def test_diff_without_walkaround_is_409(client: TestClient) -> None:
    check_in, check_out = _inspection(client, video=False), _inspection(client)
    resp = client.get(f"/inspections/{check_out}/diff/{check_in}")
    assert resp.status_code == 409
    assert resp.json()["code"] == "no_walkaround"


def test_diff_unknown_inspection_is_404(client: TestClient) -> None:
    check_out = _inspection(client)
    assert client.get(f"/inspections/{check_out}/diff/does-not-exist").status_code == 404


def test_diff_with_itself_is_422(client: TestClient) -> None:
    insp = _inspection(client)
    resp = client.get(f"/inspections/{insp}/diff/{insp}")
    assert resp.status_code == 422
    assert resp.json()["code"] == "same_inspection"
