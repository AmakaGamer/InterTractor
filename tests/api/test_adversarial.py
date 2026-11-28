"""Adversarial API tests: concurrency, corrupt store files, media edge cases, job shapes, error bodies."""

from __future__ import annotations

import dataclasses
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import media
import pytest
from conftest import ClientFactory, wait_job
from fastapi.testclient import TestClient

from rodi.contracts import ApiError, Inspection, Job, TreadResult, updated
from rodi.services import Services

_MIB = 1024 * 1024
POSITIONS = ("FL", "FR", "RL", "RR")


def _create(client: TestClient) -> str:
    response = client.post("/inspections", json={})
    assert response.status_code == 201
    return str(response.json()["inspection_id"])


def _img(data: bytes | None = None, field: str = "files") -> list[tuple[str, tuple[str, bytes, str]]]:
    return [(field, ("p.jpg", media.jpeg_bytes() if data is None else data, "image/jpeg"))]


def _vid(data: bytes | None = None) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("file", ("v.mp4", media.mp4_bytes() if data is None else data, "video/mp4"))]


def _assert_inspection_valid(client: TestClient, insp_id: str) -> Inspection:
    response = client.get(f"/inspections/{insp_id}")
    assert response.status_code == 200
    return Inspection.model_validate(response.json())


def _assert_typed_error(response: Any) -> ApiError:
    assert response.status_code >= 400
    error = ApiError.model_validate(response.json())
    assert "Traceback" not in response.text
    assert 'File "' not in response.text
    return error


# --------------------------------------------------------------------------------------- concurrency


def _tagged_tread(
    tag: str, base: Services, started: threading.Event | None, release: threading.Event | None
) -> Any:
    def measure(images: Any, *, element_id: str, position: Any = None) -> TreadResult:
        if started is not None:
            started.set()
        if release is not None:
            assert release.wait(10)
        result = base.measure_tread(images, element_id=element_id, position=position)
        return updated(result, meta=updated(result.meta, method=tag))

    return measure


def test_two_uploads_same_slot_only_latest_job_is_stored(
    make_client: ClientFactory, mock_services: Services
) -> None:
    started, release = threading.Event(), threading.Event()
    calls = {"n": 0}
    slow = _tagged_tread("first", mock_services, started, release)
    fast = _tagged_tread("second", mock_services, None, None)

    def measure(images: Any, *, element_id: str, position: Any = None) -> TreadResult:
        calls["n"] += 1
        return (
            slow(images, element_id=element_id, position=position)
            if calls["n"] == 1
            else fast(images, element_id=element_id, position=position)
        )

    client = make_client(services=dataclasses.replace(mock_services, measure_tread=measure))
    insp_id = _create(client)
    first: dict[str, Any] = {}

    def post_first() -> None:
        first["r"] = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=_img())

    thread = threading.Thread(target=post_first)
    thread.start()
    assert started.wait(10)
    second = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=_img())
    assert wait_job(client, second.json()["job_id"])["state"] == "done"
    release.set()
    thread.join(10)

    assert first["r"].status_code == 202
    assert wait_job(client, first["r"].json()["job_id"])["state"] == "done"
    tread = _assert_inspection_valid(client, insp_id).tyres[0].tread  # only FL was touched
    assert tread is not None
    assert tread.meta.method == "second"


def test_many_concurrent_jobs_on_one_inspection_lose_no_update(client: TestClient, tmp_path: Path) -> None:
    insp_id = _create(client)

    def upload(position: str, part: str) -> int:
        return client.post(f"/inspections/{insp_id}/tyres/{position}/{part}", files=_img()).status_code

    def walk() -> int:
        return client.post(f"/inspections/{insp_id}/walkaround", files=_vid()).status_code

    with ThreadPoolExecutor(max_workers=9) as pool:
        futures = [pool.submit(upload, p, part) for p in POSITIONS for part in ("sidewall", "tread")]
        futures.append(pool.submit(walk))
        codes = [f.result(30) for f in futures]

    assert codes == [202] * 9
    inspection = _assert_inspection_valid(client, insp_id)
    for tyre in inspection.tyres:
        assert tyre.sidewall is not None, tyre.position
        assert tyre.tread is not None, tyre.position
    assert inspection.walkaround is not None
    json.loads((tmp_path / "inspections" / f"{insp_id}.json").read_text(encoding="utf-8"))
    assert not list((tmp_path / "inspections").glob("*.tmp"))


# ------------------------------------------------------------------------------------ store robustness


def _file(tmp_path: Path, insp_id: str) -> Path:
    return tmp_path / "inspections" / f"{insp_id}.json"


@pytest.mark.parametrize("content", [b"", b"{", b"{}", b"[]", b"null", b'{"format": 1}'])
def test_corrupt_json_file_is_typed_500_not_crash(client: TestClient, tmp_path: Path, content: bytes) -> None:
    insp_id = _create(client)
    _file(tmp_path, insp_id).write_bytes(content)

    response = client.get(f"/inspections/{insp_id}")

    assert response.status_code == 500
    assert _assert_typed_error(response).code == "store_failed"


def test_non_utf8_garbage_file_is_store_failed(client: TestClient, tmp_path: Path) -> None:
    insp_id = _create(client)
    _file(tmp_path, insp_id).write_bytes(b"\xff\xfe\x00\x9f\x92garbage" * 20)

    response = client.get(f"/inspections/{insp_id}")

    assert response.status_code == 500
    assert _assert_typed_error(response).code == "store_failed"


def test_corrupt_file_upload_leaves_no_orphan_job_crash(client: TestClient, tmp_path: Path) -> None:
    insp_id = _create(client)
    _file(tmp_path, insp_id).write_bytes(b"{")

    response = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=_img())

    assert response.status_code == 500
    _assert_typed_error(response)
    uploads = tmp_path / "uploads" / insp_id
    assert not uploads.exists() or not any(uploads.iterdir())


def test_leftover_tmp_file_is_ignored_and_overwritten(client: TestClient, tmp_path: Path) -> None:
    insp_id = _create(client)
    (tmp_path / "inspections" / f"{insp_id}.json.tmp").write_text("{truncated", encoding="utf-8")

    _assert_inspection_valid(client, insp_id)
    job = client.post(f"/inspections/{insp_id}/tyres/FR/tread", files=_img()).json()
    assert wait_job(client, job["job_id"])["state"] == "done"

    assert (
        next(t.tread for t in _assert_inspection_valid(client, insp_id).tyres if t.position.value == "FR")
        is not None
    )
    # Writes use unique temp names now: only the planted stale file may remain, no new leftovers.
    assert [t.name for t in (tmp_path / "inspections").glob("*.tmp")] == [f"{insp_id}.json.tmp"]


def test_orphan_tmp_without_json_is_404(client: TestClient, tmp_path: Path) -> None:
    (tmp_path / "inspections").mkdir(parents=True, exist_ok=True)
    (tmp_path / "inspections" / "ghost.json.tmp").write_text("{}", encoding="utf-8")

    assert client.get("/inspections/ghost").status_code == 404


@pytest.mark.parametrize(
    "raw_id",
    [
        "%C3%A9%C3%B1",  # unicode
        "caf%C3%A9",
        "a.b",
        "..",
        "%2e%2e",
        "a%2Fb",
        "a%5Cb",
        "x" * 5000,
        "a" * 65,
        "id%0A",
        "id%00",
        "%20",
        "-lead",
        "_lead",
        "%EF%BC%91%EF%BC%92",  # fullwidth digits
    ],
)
def test_odd_inspection_ids_are_404_everywhere(client: TestClient, raw_id: str) -> None:
    for method, suffix, kwargs in [
        ("get", "", {}),
        ("post", "/tyres/FL/tread", {"files": _img()}),
        ("post", "/walkaround", {"files": _vid()}),
        ("put", "/tyres/FL/tread", {"json": {}}),
        ("patch", "/damages/d1", {"json": {"review": "accepted"}}),
    ]:
        response = getattr(client, method)(f"/inspections/{raw_id}{suffix}", **kwargs)
        assert response.status_code in (404, 405, 422), (method, response.status_code)
        assert response.status_code != 500
        _assert_typed_error(response)


def test_odd_ids_in_tyre_codes_attachment_are_404(client: TestClient) -> None:
    response = client.post(
        "/tyre-codes", json={"text": "205/55 R16 91V", "inspection_id": "../x", "position": "FL"}
    )

    assert response.status_code == 404
    _assert_typed_error(response)


# ------------------------------------------------------------------------------------------- uploads


@pytest.mark.parametrize("brand", [b"heic", b"heix", b"mif1", b"msf1"])
@pytest.mark.parametrize("slot", ["tread", "sidewall"])
def test_heic_to_tyre_slot_is_415_with_clear_message(client: TestClient, brand: bytes, slot: str) -> None:
    insp_id = _create(client)

    response = client.post(f"/inspections/{insp_id}/tyres/FL/{slot}", files=_img(media.ftyp(brand)))

    assert response.status_code == 415
    error = _assert_typed_error(response)
    assert error.code == "unsupported_media"
    assert "HEIC" in error.message
    assert not list((client.app.state.settings.upload_dir / insp_id).glob("*"))  # nothing left on disk


@pytest.mark.parametrize(
    "data", [media.heic_bytes(), media.ftyp(b"mif1"), media.png_bytes(), media.jpeg_bytes()]
)
def test_images_to_walkaround_slot_are_415(client: TestClient, data: bytes) -> None:
    insp_id = _create(client)

    response = client.post(f"/inspections/{insp_id}/walkaround", files=_vid(data))

    assert response.status_code == 415
    assert _assert_typed_error(response).code == "unsupported_media"


@pytest.mark.parametrize(
    "data",
    [media.mp4_bytes(), media.mov_bytes(), media.mov_atom_bytes(), media.ftyp(b"avif"), media.ftyp(b"XXXX")],
)
def test_video_or_unknown_brand_to_tyre_slot_is_415(client: TestClient, data: bytes) -> None:
    insp_id = _create(client)

    response = client.post(f"/inspections/{insp_id}/tyres/RR/sidewall", files=_img(data))

    assert response.status_code == 415


@pytest.mark.parametrize("data", [media.mov_bytes(), media.mov_atom_bytes(), media.ftyp(b"mp42")])
def test_mov_and_mp4_variants_accepted_for_walkaround(client: TestClient, data: bytes) -> None:
    insp_id = _create(client)

    assert client.post(f"/inspections/{insp_id}/walkaround", files=_vid(data)).status_code == 202


@pytest.mark.parametrize(
    "data",
    [
        b"\xff\xd8\xff",  # JPEG magic, nothing after
        media.png_bytes()[:8],  # PNG signature only
    ],
)
def test_magic_only_files_do_not_crash_the_job(client: TestClient, data: bytes) -> None:
    insp_id = _create(client)

    response = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=_img(data))

    assert response.status_code == 202
    job = wait_job(client, response.json()["job_id"])
    assert job["state"] in ("done", "failed")
    Job.model_validate(job)
    _assert_inspection_valid(client, insp_id)


def test_truncated_video_header_is_415_not_500(client: TestClient) -> None:
    insp_id = _create(client)

    response = client.post(f"/inspections/{insp_id}/walkaround", files=_vid(b"\x00\x00\x00\x18ftyp"))

    assert response.status_code == 415


def test_exactly_at_cap_over_http_is_accepted_and_cap_plus_one_rejected(make_client: ClientFactory) -> None:
    client = make_client(max_image_mb=1)
    insp_id = _create(client)
    head = media.jpeg_bytes()
    at_cap = head + b"\x00" * (_MIB - len(head))

    ok = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=_img(at_cap))
    over = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=_img(at_cap + b"\x00"))

    assert ok.status_code == 202
    assert over.status_code == 413
    assert _assert_typed_error(over).code == "too_large"


def test_three_files_at_cap_each_pass_request_middleware(make_client: ClientFactory) -> None:
    client = make_client(max_image_mb=1)
    insp_id = _create(client)
    head = media.jpeg_bytes()
    at_cap = head + b"\x00" * (_MIB - len(head))
    files = [("files", (f"p{i}.jpg", at_cap, "image/jpeg")) for i in range(3)]

    assert client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=files).status_code == 202


@pytest.mark.parametrize("field", ["file", "image", "photos", ""])
def test_wrong_field_name_is_422_no_files(client: TestClient, field: str) -> None:
    insp_id = _create(client)

    response = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=_img(field=field or "x"))

    assert response.status_code == 422
    assert _assert_typed_error(response).code in ("no_files", "invalid_request")


def test_non_file_form_field_named_files_is_not_a_500(client: TestClient) -> None:
    insp_id = _create(client)

    tyre = client.post(f"/inspections/{insp_id}/tyres/FL/tread", data={"files": "not a file"})
    walk = client.post(f"/inspections/{insp_id}/walkaround", data={"file": "not a file"})

    for response in (tyre, walk):
        assert 400 <= response.status_code < 500
        _assert_typed_error(response)


def test_mixed_valid_and_invalid_files_leave_no_files_on_disk(client: TestClient, tmp_path: Path) -> None:
    insp_id = _create(client)
    files = [
        ("files", ("a.jpg", media.jpeg_bytes(), "image/jpeg")),
        ("files", ("b.jpg", b"%PDF-1.7 not an image", "image/jpeg")),
    ]

    response = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=files)

    assert response.status_code == 415
    uploads = tmp_path / "uploads" / insp_id
    assert not uploads.exists() or not list(uploads.iterdir())
    tyres = _assert_inspection_valid(client, insp_id).tyres
    assert all(t.sidewall is None and t.tread is None for t in tyres)


def test_json_body_to_multipart_endpoint_is_typed_422(client: TestClient) -> None:
    insp_id = _create(client)

    response = client.post(f"/inspections/{insp_id}/tyres/FL/tread", json={"files": []})

    assert response.status_code == 422
    _assert_typed_error(response)


# --------------------------------------------------------------------------------------- job lifecycle


def test_job_polled_while_running_validates_as_job(
    make_client: ClientFactory, mock_services: Services
) -> None:
    snapshots: list[dict[str, Any]] = []
    holder: dict[str, TestClient] = {}

    def measure(images: Any, *, element_id: str, position: Any = None) -> TreadResult:
        registry = holder["c"].app.state.registry  # type: ignore[attr-defined]
        for job_id in list(registry._jobs):
            response = holder["c"].get(f"/jobs/{job_id}")
            snapshots.append({"status": response.status_code, "body": response.json()})
        return mock_services.measure_tread(images, element_id=element_id, position=position)

    client = make_client(services=dataclasses.replace(mock_services, measure_tread=measure))
    holder["c"] = client
    insp_id = _create(client)

    response = client.post(f"/inspections/{insp_id}/tyres/FL/tread", files=_img())

    assert response.status_code == 202
    queued = Job.model_validate(response.json())
    assert queued.state.value == "queued"
    assert queued.result is None
    assert queued.error is None
    assert snapshots
    for snap in snapshots:
        assert snap["status"] == 200
        running = Job.model_validate(snap["body"])
        assert running.state.value == "running"
        assert running.result is None
        assert 0.0 <= running.progress <= 1.0
    final = Job.model_validate(wait_job(client, queued.job_id))
    assert final.state.value == "done"
    assert final.progress == 1.0
    assert final.result is not None


def test_failed_job_never_leaks_exception_text(make_client: ClientFactory, mock_services: Services) -> None:
    leak_marker = "SECRET-token-/etc/passwd-C:\\Users\\bob"

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError(leak_marker)

    services = dataclasses.replace(
        mock_services, measure_tread=boom, read_sidewall=boom, analyse_walkaround=boom, parse_tyre_code=boom
    )
    client = make_client(services=services)
    insp_id = _create(client)
    texts: list[str] = []

    for path, files in [
        ("tyres/FL/tread", _img()),
        ("tyres/FL/sidewall", _img()),
        ("walkaround", _vid()),
    ]:
        queued = client.post(f"/inspections/{insp_id}/{path}", files=files)
        job = wait_job(client, queued.json()["job_id"])
        assert job["state"] == "failed"
        Job.model_validate(job)
        texts.append(queued.text + json.dumps(job))
    texts.append(client.get(f"/inspections/{insp_id}").text)
    code = client.post("/tyre-codes", json={"text": "205/55 R16 91V"})
    texts.append(code.text)

    assert code.status_code == 200
    for text in texts:
        assert "SECRET" not in text
        assert "passwd" not in text
        assert "Traceback" not in text


def test_job_ids_are_not_guessable_and_unknown_forms_404(client: TestClient) -> None:
    for job_id in ("0", "../x", "x" * 3000, "%00", "%C3%A9"):
        response = client.get(f"/jobs/{job_id}")
        assert response.status_code == 404
        _assert_typed_error(response)


# ----------------------------------------------------------------------------- error bodies, round-trip


def test_every_error_response_is_a_typed_api_error(client: TestClient) -> None:
    insp_id = _create(client)
    requests = [
        ("get", "/nope", {}),
        ("get", "/inspections/zzz", {}),
        ("get", "/jobs/zzz", {}),
        ("delete", f"/inspections/{insp_id}", {}),
        ("post", "/inspections", {"content": b"{not json", "headers": {"content-type": "application/json"}}),
        ("post", "/inspections", {"json": {"kind": "bogus"}}),
        ("post", "/inspections", {"json": {"unknown": 1}}),
        ("post", "/inspections", {"json": [1, 2]}),
        ("post", "/tyre-codes", {"json": {}}),
        ("post", "/tyre-codes", {"json": {"text": "x" * 81}}),
        ("post", "/tyre-codes", {"json": {"text": "205/55 R16", "position": "FL"}}),
        ("post", "/tyre-codes", {"content": b"\xff\xfe", "headers": {"content-type": "application/json"}}),
        (
            "put",
            f"/inspections/{insp_id}/tyres/FL/tread",
            {"content": b"[", "headers": {"content-type": "application/json"}},
        ),
        ("put", f"/inspections/{insp_id}/tyres/SPARE/tread", {"json": {}}),
        ("patch", f"/inspections/{insp_id}/damages/x", {"json": {"review": "maybe"}}),
        ("patch", f"/inspections/{insp_id}/damages/x", {"json": {"review": "accepted"}}),
        ("post", f"/inspections/{insp_id}/tyres/SPARE/tread", {"files": _img()}),
        ("post", f"/inspections/{insp_id}/tyres/FL/tread", {}),
        ("post", f"/inspections/{insp_id}/walkaround", {"files": _img()}),
    ]
    for method, path, kwargs in requests:
        response = getattr(client, method)(path, **kwargs)
        assert 400 <= response.status_code < 500, (method, path, response.status_code, response.text)
        _assert_typed_error(response)


def test_inspection_stays_contract_valid_after_every_operation(client: TestClient) -> None:
    insp_id = _create(client)
    _assert_inspection_valid(client, insp_id)

    for position in POSITIONS:
        for part in ("sidewall", "tread"):
            job = client.post(f"/inspections/{insp_id}/tyres/{position}/{part}", files=_img()).json()
            wait_job(client, job["job_id"])
            _assert_inspection_valid(client, insp_id)
    walk = client.post(f"/inspections/{insp_id}/walkaround", files=_vid()).json()
    wait_job(client, walk["job_id"])
    inspection = _assert_inspection_valid(client, insp_id)
    assert inspection.walkaround is not None

    client.post(
        "/tyre-codes", json={"text": "205/55 R16 91V DOT 2319", "inspection_id": insp_id, "position": "FL"}
    )
    _assert_inspection_valid(client, insp_id)
    for damage in inspection.walkaround.damages[:2]:
        client.patch(f"/inspections/{insp_id}/damages/{damage.damage_id}", json={"review": "rejected"})
        _assert_inspection_valid(client, insp_id)
    client.put(f"/inspections/{insp_id}/tyres/RR/tread", json={"garbage": True})
    final = _assert_inspection_valid(client, insp_id)
    assert [t.position.value for t in final.tyres] == list(POSITIONS)
