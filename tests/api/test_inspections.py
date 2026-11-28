"""Core routes: create/get inspections, upload -> background job -> stored result (mock services)."""

from __future__ import annotations

import dataclasses
import logging
from pathlib import Path
from typing import Any, NoReturn

import media
import pytest
from conftest import ClientFactory, wait_job
from fastapi.testclient import TestClient

from rodi.api.store import StoreWriteFailed
from rodi.contracts import JobState
from rodi.services import Services

PLATE = "1234ABC"
_MIB = 1024 * 1024


def _create(client: TestClient, **body: Any) -> dict[str, Any]:
    response = client.post("/inspections", json=body)
    assert response.status_code == 201
    created: dict[str, Any] = response.json()
    return created


def _images(count: int = 2) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("files", (f"p{i}.jpg", media.jpeg_bytes(), "image/jpeg")) for i in range(count)]


def _tyre(inspection: dict[str, Any], position: str) -> dict[str, Any]:
    tyre: dict[str, Any] = next(t for t in inspection["tyres"] if t["position"] == position)
    return tyre


def test_create_then_get_round_trips(client: TestClient) -> None:
    created = _create(client)

    assert created["kind"] == "check_in"
    assert client.get(f"/inspections/{created['inspection_id']}").json() == created


def test_create_without_body_uses_defaults(client: TestClient) -> None:
    response = client.post("/inspections")

    assert response.status_code == 201
    assert response.json()["kind"] == "check_in"


def test_create_rejects_long_notes(client: TestClient) -> None:
    response = client.post("/inspections", json={"notes": "x" * 501})

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_request"


def test_tread_upload_runs_job_and_stores_mock_result(client: TestClient) -> None:
    insp_id = _create(client)["inspection_id"]

    response = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=_images(2))

    assert response.status_code == 202
    queued = response.json()
    assert queued["kind"] == "tread"
    job = wait_job(client, queued["job_id"])
    assert job["state"] == "done"
    tread = _tyre(client.get(f"/inspections/{insp_id}").json(), "FL")["tread"]
    assert len(tread["zones"]) == 3
    assert tread["origin"] == "mock"
    assert tread == job["result"]


def test_sidewall_upload_job_completes_and_result_is_stored(client: TestClient) -> None:
    insp_id = _create(client)["inspection_id"]

    queued = client.post(f"/inspections/{insp_id}/tyres/FR/sidewall", files=_images(1)).json()

    job = wait_job(client, queued["job_id"])
    assert job["state"] == "done"  # mock read_sidewall may return any status: only the flow is asserted
    sidewall = _tyre(client.get(f"/inspections/{insp_id}").json(), "FR")["sidewall"]
    assert sidewall == job["result"]
    assert sidewall["element_id"] == f"{insp_id}_FR"


def test_walkaround_upload_stores_damages(client: TestClient) -> None:
    insp_id = _create(client)["inspection_id"]

    queued = client.post(
        f"/inspections/{insp_id}/walkaround", files={"file": ("w.mp4", media.mp4_bytes(), "video/mp4")}
    ).json()

    assert queued["kind"] == "walkaround"
    assert wait_job(client, queued["job_id"])["state"] == "done"
    walkaround = client.get(f"/inspections/{insp_id}").json()["walkaround"]
    assert walkaround["element_id"] == f"{insp_id}_walkaround"
    assert walkaround["damages"]


def test_bad_element_is_stored_as_unmeasurable(make_client: ClientFactory) -> None:
    client = make_client(id_factory=lambda: "testbad01")
    insp_id = _create(client)["inspection_id"]

    queued = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=_images(1)).json()

    assert wait_job(client, queued["job_id"])["state"] == "done"
    tread = _tyre(client.get(f"/inspections/{insp_id}").json(), "FL")["tread"]
    assert tread["status"] == "unmeasurable"
    assert tread["reason"]


def test_failing_service_marks_job_failed_and_stores_error_result(
    make_client: ClientFactory, mock_services: Services
) -> None:
    def boom(*_args: object, **_kwargs: object) -> NoReturn:
        raise RuntimeError("secret internal detail")

    client = make_client(services=dataclasses.replace(mock_services, measure_tread=boom))
    insp_id = _create(client)["inspection_id"]

    response = client.post(f"/inspections/{insp_id}/tyres/RL/tread", files=_images(1))

    assert response.status_code == 202
    job = wait_job(client, response.json()["job_id"])
    assert job["state"] == "failed"
    assert job["error"]["code"] == "processing_failed"
    stored = client.get(f"/inspections/{insp_id}")
    assert stored.status_code == 200
    assert _tyre(stored.json(), "RL")["tread"]["status"] == "error"
    assert "secret internal detail" not in stored.text + str(job)


def test_unknown_inspection_is_404_and_writes_no_file(client: TestClient, tmp_path: Path) -> None:
    assert client.get("/inspections/nope").status_code == 404

    response = client.post("/inspections/nope/tyres/FL/tread", files=_images(1))

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"
    assert not (tmp_path / "uploads").exists()


def test_path_traversal_ids_are_404(client: TestClient) -> None:
    assert client.get("/inspections/..%2Fsecret").status_code == 404
    assert client.get("/inspections/a.b").status_code == 404


def test_unknown_job_is_404(client: TestClient) -> None:
    response = client.get("/jobs/missing")

    assert response.status_code == 404
    assert response.json()["code"] == "not_found"


@pytest.mark.parametrize("position", ["SPARE", "XX", "fl"])
def test_invalid_position_is_422(client: TestClient, position: str) -> None:
    insp_id = _create(client)["inspection_id"]

    response = client.post(f"/inspections/{insp_id}/tyres/{position}/tread", files=_images(1))

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_position"


def test_wrong_magic_bytes_is_415(client: TestClient) -> None:
    insp_id = _create(client)["inspection_id"]
    fake = [("files", ("a.jpg", b"%PDF-1.4 not an image", "image/jpeg"))]

    response = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=fake)

    assert response.status_code == 415
    assert response.json()["code"] == "unsupported_media"


def test_image_in_walkaround_slot_is_415(client: TestClient) -> None:
    insp_id = _create(client)["inspection_id"]

    response = client.post(
        f"/inspections/{insp_id}/walkaround", files={"file": ("a.mp4", media.jpeg_bytes(), "video/mp4")}
    )

    assert response.status_code == 415


def test_empty_missing_and_too_many_files_are_422(client: TestClient) -> None:
    insp_id = _create(client)["inspection_id"]
    url = f"/inspections/{insp_id}/tyres/FL/tread"

    empty = client.post(url, files=[("files", ("a.jpg", b"", "image/jpeg"))])
    none = client.post(url)
    four = client.post(url, files=_images(4))

    assert (empty.status_code, empty.json()["code"]) == (422, "empty_file")
    assert (none.status_code, none.json()["code"]) == (422, "no_files")
    assert (four.status_code, four.json()["code"]) == (422, "too_many_files")


def test_oversize_file_is_413(make_client: ClientFactory) -> None:
    client = make_client(max_image_mb=1)
    insp_id = _create(client)["inspection_id"]
    big = media.jpeg_bytes() + b"\x00" * _MIB

    response = client.post(
        f"/inspections/{insp_id}/tyres/FL/tread", files=[("files", ("a.jpg", big, "image/jpeg"))]
    )

    assert response.status_code == 413
    assert response.json()["code"] == "too_large"


def test_oversize_request_is_rejected_by_middleware_before_parsing(make_client: ClientFactory) -> None:
    client = make_client(max_image_mb=1, max_video_mb=1)
    insp_id = _create(client)["inspection_id"]
    # cap = 3 MiB (images) + 1 MiB overhead = 4 MiB; a 5 MiB body must be refused up front.
    response = client.post(
        f"/inspections/{insp_id}/tyres/FL/tread",
        content=b"x" * (5 * _MIB),
        headers={"content-type": "multipart/form-data; boundary=zzz"},
    )

    assert response.status_code == 413
    assert response.json()["code"] == "too_large"


def test_corrupt_store_file_gives_generic_500(client: TestClient, tmp_path: Path) -> None:
    insp_id = _create(client)["inspection_id"]
    (tmp_path / "inspections" / f"{insp_id}.json").write_text("{not json", encoding="utf-8")

    response = client.get(f"/inspections/{insp_id}")

    assert response.status_code == 500
    assert response.json()["code"] == "store_failed"


def test_plate_is_never_logged(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    insp_id = _create(client, vehicle={"plate": PLATE})["inspection_id"]
    queued = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=_images(1)).json()
    wait_job(client, queued["job_id"])
    client.get(f"/inspections/{insp_id}")

    assert PLATE not in caplog.text


def test_create_seeds_four_empty_tyres_sorted(client: TestClient) -> None:
    tyres = client.post("/inspections", json={}).json()["tyres"]
    assert [t["position"] for t in tyres] == ["FL", "FR", "RL", "RR"]
    assert all(t["sidewall"] is None and t["tread"] is None for t in tyres)


def test_tyres_stay_sorted_after_uploads_in_reverse_order(client: TestClient) -> None:
    iid = client.post("/inspections", json={}).json()["inspection_id"]
    for pos in ("RR", "FL", "RL"):
        files = [("files", ("a.jpg", media.jpeg_bytes(), "image/jpeg"))]
        job = client.post(f"/inspections/{iid}/tyres/{pos}/tread", files=files).json()
        wait_job(client, job["job_id"])
    tyres = client.get(f"/inspections/{iid}").json()["tyres"]
    assert [t["position"] for t in tyres] == ["FL", "FR", "RL", "RR"]
    assert [t["tread"] is not None for t in tyres] == [True, False, True, True]


def test_claim_failure_marks_job_failed_and_removes_uploads(client: TestClient, tmp_path: Path) -> None:
    iid = client.post("/inspections", json={}).json()["inspection_id"]
    store = client.app.state.store  # type: ignore[attr-defined]
    registry = client.app.state.registry  # type: ignore[attr-defined]

    def broken_update(*_a: object, **_k: object) -> NoReturn:
        raise StoreWriteFailed("disk full")

    store.update = broken_update
    files = [("files", ("a.jpg", media.jpeg_bytes(), "image/jpeg"))]
    response = client.post(f"/inspections/{iid}/tyres/FL/tread", files=files)

    assert response.status_code >= 500 and response.json()["code"] == "store_failed"
    jobs = list(registry._jobs.values())
    assert len(jobs) == 1 and jobs[0].state is JobState.FAILED
    assert jobs[0].error is not None and jobs[0].error.code == "store_failed"
    uploads = tmp_path / "uploads" / iid
    assert not uploads.exists() or not list(uploads.iterdir())
