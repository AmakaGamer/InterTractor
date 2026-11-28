"""Manual corrections (PUT), L1 text endpoint and damage review (PATCH)."""

from __future__ import annotations

import dataclasses
import logging
from pathlib import Path
from typing import Any, NoReturn

import media
import pytest
from conftest import ClientFactory, wait_job
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel

from rodi import mocks
from rodi.api.errors import register_error_handlers
from rodi.api.store import L1_OWNER_PREFIX, MANUAL_OWNER, InspectionStore
from rodi.contracts import Origin, Status, TyreCodeResult
from rodi.services import Services


def _tread_body(**over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"inner_mm": 5.0, "centre_mm": 5.5, "outer_mm": 5.2}
    body.update(over)
    return body


def _real_parser(text: str, *, element_id: str) -> TyreCodeResult:
    """A non-mock parser result (what the real L1 module will return)."""
    parsed = mocks.parse_tyre_code(text, element_id=element_id)
    return parsed.model_copy(update={"origin": Origin.AUTO, "flags": []})


def _unreadable(text: str, *, element_id: str) -> TyreCodeResult:
    return TyreCodeResult.failed(
        level=1, element_id=element_id, status=Status.UNMEASURABLE, reason="no size", method="t"
    )


def _with_real_parser(make_client: ClientFactory, services: Services) -> TestClient:
    return make_client(services=dataclasses.replace(services, parse_tyre_code=_real_parser))


def _store(client: TestClient) -> InspectionStore:
    store: InspectionStore = client.app.state.store  # type: ignore[attr-defined]
    return store


def _new(client: TestClient) -> str:
    response = client.post("/inspections", json={})
    assert response.status_code == 201
    return str(response.json()["inspection_id"])


def _upload(client: TestClient, iid: str, part: str, pos: str = "FL") -> str:
    files = [("files", ("a.jpg", media.jpeg_bytes(), "image/jpeg"))]
    response = client.post(f"/inspections/{iid}/tyres/{pos}/{part}", files=files)
    assert response.status_code == 202
    return str(response.json()["job_id"])


def _tyre(inspection: dict[str, Any], pos: str = "FL") -> dict[str, Any]:
    tyre: dict[str, Any] = next(t for t in inspection["tyres"] if t["position"] == pos)
    return tyre


def test_manual_tread_is_built_by_the_server_with_fresh_meta(client: TestClient) -> None:
    iid = _new(client)
    wait_job(client, _upload(client, iid, "tread"))

    response = client.put(f"/inspections/{iid}/tyres/FL/tread", json=_tread_body())

    assert response.status_code == 200
    tread = _tyre(response.json())["tread"]
    assert tread["origin"] == "manual" and tread["status"] == "ok"
    meta = tread["meta"]
    assert meta["method"] == "manual" and meta["created_at"] is not None
    assert meta["model"] is None and meta["input_sha256"] == []
    assert tread["position"] == "FL" and tread["element_id"] == f"{iid}_FL"
    assert tread["min_mm"] == 5.0 and tread["category"] == "ok" and tread["needs_verification"] is False
    assert [z["uncertainty_mm"] for z in tread["zones"]] == [0.5, 0.5, 0.5]
    previous = [h.previous for h in _store(client).get(iid).history]
    assert len(previous) == 1 and previous[0].origin is Origin.MOCK
    assert client.get(f"/inspections/{iid}").json() == response.json()


def test_manual_tread_uncertainty_comes_from_settings(make_client: ClientFactory) -> None:
    client = make_client(manual_tread_uncertainty_mm=0.2)
    iid = _new(client)
    tread = _tyre(client.put(f"/inspections/{iid}/tyres/FL/tread", json=_tread_body()).json())["tread"]
    assert {z["uncertainty_mm"] for z in tread["zones"]} == {0.2}


def test_manual_tread_near_threshold_sets_needs_verification(client: TestClient) -> None:
    iid = _new(client)
    body = _tread_body(inner_mm=1.7, centre_mm=4.1, outer_mm=8.0)  # 1.7 +- 0.5 straddles the 1.6 mm limit
    response = client.put(f"/inspections/{iid}/tyres/FL/tread", json=body)
    assert response.status_code == 200
    tread = _tyre(response.json())["tread"]
    assert tread["needs_verification"] is True and tread["status"] == "ok"
    assert [f["code"] for f in tread["flags"]] == ["near_threshold"]
    assert tread["category"] == "change"


@pytest.mark.parametrize(
    "payload",
    [
        {"inner_mm": -0.1, "centre_mm": 5.0, "outer_mm": 5.0},
        {"inner_mm": 5.0, "centre_mm": 5.0},
        {"inner_mm": 5.0, "centre_mm": 5.0, "outer_mm": 21.0},
        {"inner_mm": "deep", "centre_mm": 5.0, "outer_mm": 5.0},
        {"inner_mm": 5.0, "centre_mm": 5.0, "outer_mm": 5.0, "origin": "auto"},
        {"inner_mm": 5.0, "centre_mm": 5.0, "outer_mm": 5.0, "meta": {"method": "gauge"}, "confidence": 0.1},
        {"zones": []},
        {},
    ],
)
def test_manual_tread_degraded_bodies_are_422_and_store_nothing(client: TestClient, payload: Any) -> None:
    iid = _new(client)
    response = client.put(f"/inspections/{iid}/tyres/FL/tread", json=payload)
    assert response.status_code == 422 and response.json()["code"] == "invalid_request"
    assert _tyre(client.get(f"/inspections/{iid}").json())["tread"] is None


def test_manual_sidewall_from_real_parse_is_manual_with_fresh_meta(
    make_client: ClientFactory, mock_services: Services
) -> None:
    client = _with_real_parser(make_client, mock_services)
    iid = _new(client)

    response = client.put(f"/inspections/{iid}/tyres/RR/sidewall", json={"text": "205/55 R16 91V"})

    assert response.status_code == 200
    sidewall = _tyre(response.json(), "RR")["sidewall"]
    assert sidewall["origin"] == "manual" and sidewall["position"] == "RR"
    assert sidewall["element_id"] == f"{iid}_RR" and sidewall["transcription"] == "205/55 R16 91V"
    assert sidewall["meta"]["method"] == "manual" and sidewall["meta"]["input_sha256"] == []
    assert sidewall["meta"]["model"] is None and sidewall["spec"]["width_mm"] == 205


def test_manual_sidewall_from_mock_parse_is_never_manual(client: TestClient) -> None:
    iid = _new(client)
    response = client.put(f"/inspections/{iid}/tyres/FL/sidewall", json={"text": "205/55 R16 91V"})
    assert response.status_code == 422 and response.json()["code"] == "mock_not_allowed"
    assert _tyre(client.get(f"/inspections/{iid}").json())["sidewall"] is None


def test_manual_sidewall_unparsable_or_raising_parser_is_422(
    make_client: ClientFactory, mock_services: Services
) -> None:
    def boom(text: str, *, element_id: str) -> NoReturn:
        raise RuntimeError("secret-detail")

    for parser in (_unreadable, boom):
        client = make_client(services=dataclasses.replace(mock_services, parse_tyre_code=parser))
        iid = _new(client)
        response = client.put(f"/inspections/{iid}/tyres/FL/sidewall", json={"text": "???"})
        assert response.status_code == 422 and response.json()["code"] == "unparsable_code"
        assert "secret-detail" not in response.text
        assert _tyre(client.get(f"/inspections/{iid}").json())["sidewall"] is None


def test_manual_sidewall_body_validation(client: TestClient) -> None:
    iid = _new(client)
    for payload in ({}, {"text": ""}, {"text": "x" * 81}, {"text": "x", "origin": "auto"}, {"spec": {}}):
        assert client.put(f"/inspections/{iid}/tyres/FL/sidewall", json=payload).status_code == 422


def test_late_job_after_manual_edit_does_not_overwrite(
    make_client: ClientFactory, mock_services: Services
) -> None:
    holder: dict[str, TestClient] = {}

    def slow_tread(images: list[Path], *, element_id: str, position: Any = None) -> Any:
        iid = element_id.split("_")[0]
        put = holder["c"].put(f"/inspections/{iid}/tyres/FL/tread", json=_tread_body())
        assert put.status_code == 200  # the manual edit lands while the job is still running
        return mocks.measure_tread(images, element_id=element_id, position=position)

    client = make_client(services=dataclasses.replace(mock_services, measure_tread=slow_tread))
    holder["c"] = client
    iid = _new(client)

    job = wait_job(client, _upload(client, iid, "tread"))

    assert job["state"] == "done"
    assert job["error"]["code"] == "superseded"  # the app must re-GET: the manual value won
    tread = _tyre(client.get(f"/inspections/{iid}").json())["tread"]
    assert tread["origin"] == "manual" and tread["min_mm"] == 5.0
    assert _store(client).get(iid).slot_jobs["FL.tread"] == MANUAL_OWNER


def test_applied_job_has_no_superseded_error(client: TestClient) -> None:
    iid = _new(client)
    job = wait_job(client, _upload(client, iid, "tread"))
    assert job["state"] == "done" and job["error"] is None


def test_new_upload_after_manual_edit_takes_over(client: TestClient) -> None:
    iid = _new(client)
    assert client.put(f"/inspections/{iid}/tyres/FL/tread", json=_tread_body()).status_code == 200

    wait_job(client, _upload(client, iid, "tread"))

    tread = _tyre(client.get(f"/inspections/{iid}").json())["tread"]
    assert tread["origin"] == "mock"
    assert len(_store(client).get(iid).history) == 1  # the manual value moved to history


def test_failed_retake_keeps_the_existing_ok_value(
    make_client: ClientFactory, mock_services: Services
) -> None:
    calls = {"n": 0}

    def flaky(images: list[Path], *, element_id: str, position: Any = None) -> Any:
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("model down")
        return mocks.measure_tread(images, element_id=element_id, position=position)

    client = make_client(services=dataclasses.replace(mock_services, measure_tread=flaky))
    iid = _new(client)
    assert wait_job(client, _upload(client, iid, "tread"))["state"] == "done"
    good = _tyre(client.get(f"/inspections/{iid}").json())["tread"]

    retake = wait_job(client, _upload(client, iid, "tread"))

    assert retake["state"] == "failed" and retake["error"]["code"] == "processing_failed"
    assert retake["result"]["status"] == "error"  # the error stays on the job only
    assert _tyre(client.get(f"/inspections/{iid}").json())["tread"] == good


def test_failed_first_upload_stores_the_error_result(
    make_client: ClientFactory, mock_services: Services
) -> None:
    def boom(images: list[Path], *, element_id: str, position: Any = None) -> NoReturn:
        raise RuntimeError("x")

    client = make_client(services=dataclasses.replace(mock_services, measure_tread=boom))
    iid = _new(client)
    wait_job(client, _upload(client, iid, "tread"))
    assert _tyre(client.get(f"/inspections/{iid}").json())["tread"]["status"] == "error"


def test_invalid_path_position_and_unknown_inspection(client: TestClient) -> None:
    iid = _new(client)
    bad_pos = client.put(f"/inspections/{iid}/tyres/XX/tread", json=_tread_body())
    assert bad_pos.status_code == 422 and bad_pos.json()["code"] == "invalid_position"
    unknown = client.put("/inspections/nope/tyres/FL/tread", json=_tread_body())
    assert unknown.status_code == 404


def test_malformed_json_is_422_not_500(client: TestClient) -> None:
    iid = _new(client)
    raw = client.put(
        f"/inspections/{iid}/tyres/FL/tread", content=b"{nope", headers={"content-type": "application/json"}
    )
    assert raw.status_code == 422


# ---------------------------------------------------------------------------------------- /tyre-codes


def test_tyre_code_unattached_returns_level_1_and_stores_nothing(client: TestClient) -> None:
    response = client.post("/tyre-codes", json={"text": "205/55 R16 91V"})
    assert response.status_code == 200
    body = response.json()
    assert body["level"] == 1 and body["spec"]["width_mm"] == 205


def test_tyre_code_attached_mock_keeps_origin_and_gets_l1_owner(client: TestClient) -> None:
    iid = _new(client)
    payload = {"text": "205/55 R16 91V", "inspection_id": iid, "position": "FR"}
    response = client.post("/tyre-codes", json=payload)
    assert response.status_code == 200
    sidewall = _tyre(client.get(f"/inspections/{iid}").json(), "FR")["sidewall"]
    assert sidewall["level"] == 1 and sidewall["element_id"] == f"{iid}_FR"
    assert sidewall["origin"] == "mock"  # mock output is never relabelled as manual
    assert response.json() == sidewall  # response is the stored value
    owner = _store(client).get(iid).slot_jobs["FR.sidewall"]
    assert owner.startswith(L1_OWNER_PREFIX) and owner != MANUAL_OWNER


def test_tyre_code_real_result_keeps_origin_auto_and_parser_method(
    make_client: ClientFactory, mock_services: Services
) -> None:
    client = _with_real_parser(make_client, mock_services)
    iid = _new(client)
    response = client.post("/tyre-codes", json={"text": "205/55 R16", "inspection_id": iid, "position": "FL"})
    sidewall = _tyre(client.get(f"/inspections/{iid}").json())["sidewall"]
    assert sidewall["origin"] == "auto" and sidewall["meta"]["method"] != "manual"
    assert response.json() == sidewall


def test_tyre_code_newest_attach_wins_over_manual_and_older_attach(
    make_client: ClientFactory, mock_services: Services
) -> None:
    client = _with_real_parser(make_client, mock_services)
    iid = _new(client)
    assert client.put(f"/inspections/{iid}/tyres/FL/sidewall", json={"text": "195/65 R15"}).status_code == 200
    attach = {"text": "205/55 R16 91V", "inspection_id": iid, "position": "FL"}
    client.post("/tyre-codes", json=attach)
    first_owner = _store(client).get(iid).slot_jobs["FL.sidewall"]
    client.post("/tyre-codes", json=attach)
    stored = _store(client).get(iid)
    assert stored.slot_jobs["FL.sidewall"] != first_owner
    assert _tyre(stored.inspection.model_dump(mode="json"))["sidewall"]["spec"]["width_mm"] == 205


def test_tyre_code_unusable_result_is_returned_but_not_attached(
    make_client: ClientFactory, mock_services: Services
) -> None:
    client = make_client(services=dataclasses.replace(mock_services, parse_tyre_code=_unreadable))
    iid = _new(client)
    response = client.post("/tyre-codes", json={"text": "???", "inspection_id": iid, "position": "FL"})
    assert response.status_code == 200 and response.json()["status"] == "unmeasurable"
    assert _tyre(client.get(f"/inspections/{iid}").json())["sidewall"] is None
    assert "FL.sidewall" not in _store(client).get(iid).slot_jobs


def test_tyre_code_service_raising_returns_error_result(
    make_client: ClientFactory, mock_services: Services, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(text: str, *, element_id: str) -> NoReturn:
        raise RuntimeError("secret-detail")

    client = make_client(services=dataclasses.replace(mock_services, parse_tyre_code=boom))
    iid = _new(client)
    payload = {"text": "205/55 R16", "inspection_id": iid, "position": "FL"}
    with caplog.at_level(logging.ERROR):
        response = client.post("/tyre-codes", json=payload)
    body = response.json()
    assert response.status_code == 200 and body["level"] == 1 and body["status"] == "error"
    assert "secret-detail" not in response.text
    assert _tyre(client.get(f"/inspections/{iid}").json())["sidewall"] is None


def test_tyre_code_validation(client: TestClient) -> None:
    iid = _new(client)
    cases: list[dict[str, Any]] = [
        {"text": "x", "inspection_id": iid},
        {"text": "x", "position": "FL"},
        {"text": "x" * 81},
        {"text": ""},
        {"text": "x", "extra": 1},
    ]
    for payload in cases:
        assert client.post("/tyre-codes", json=payload).status_code == 422
    unknown = client.post("/tyre-codes", json={"text": "x", "inspection_id": "nope", "position": "FL"})
    assert unknown.status_code == 404


# ------------------------------------------------------------------------------------- 422 messages


def test_422_names_the_field_but_never_echoes_input(client: TestClient) -> None:
    echoed = "PLATE-1234-X"
    response = client.post("/inspections", json={"vehicle": {"mileage_km": echoed}})
    body = response.json()
    assert response.status_code == 422 and body["code"] == "invalid_request"
    assert "vehicle.mileage_km" in body["message"] and echoed not in response.text

    iid = _new(client)
    neg = client.put(f"/inspections/{iid}/tyres/FL/tread", json=_tread_body(inner_mm=-1))
    assert "body.inner_mm" in neg.json()["message"]


def test_validation_error_escaping_a_route_is_422_not_500() -> None:
    class Strict(BaseModel):
        n: int

    app = FastAPI()
    register_error_handlers(app)

    @app.get("/boom")
    def boom() -> None:
        Strict.model_validate({"n": "SECRET-VALUE"})

    response = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert response.status_code == 422 and response.json()["code"] == "invalid_request"
    assert "n:" in response.json()["message"] and "SECRET-VALUE" not in response.text


# ---------------------------------------------------------------------------------------- damage review


def _with_walkaround(client: TestClient) -> str:
    iid = _new(client)
    files = [("file", ("v.mp4", media.mp4_bytes(), "video/mp4"))]
    job = client.post(f"/inspections/{iid}/walkaround", files=files).json()
    assert wait_job(client, job["job_id"])["state"] == "done"
    return iid


def test_damage_accept_and_reject(client: TestClient) -> None:
    iid = _with_walkaround(client)
    damages = client.get(f"/inspections/{iid}").json()["walkaround"]["damages"]
    ids = [d["damage_id"] for d in damages]

    accepted = client.patch(f"/inspections/{iid}/damages/{ids[0]}", json={"review": "accepted"})
    rejected = client.patch(
        f"/inspections/{iid}/damages/{ids[1]}", json={"review": "rejected", "review_note": "old scratch"}
    )

    assert accepted.status_code == 200 and accepted.json()["review"] == "accepted"
    assert rejected.json()["review"] == "rejected" and rejected.json()["review_note"] == "old scratch"
    after = client.get(f"/inspections/{iid}").json()["walkaround"]["damages"]
    assert [d["review"] for d in after] == ["accepted", "rejected", "unreviewed"]
    assert len(_store(client).get(iid).history) == 2


def test_damage_unknown_id_and_no_walkaround_are_404(client: TestClient) -> None:
    iid = _with_walkaround(client)
    assert client.patch(f"/inspections/{iid}/damages/zzz", json={"review": "accepted"}).status_code == 404
    empty = _new(client)
    assert client.patch(f"/inspections/{empty}/damages/d01", json={"review": "accepted"}).status_code == 404
    assert client.patch("/inspections/nope/damages/d01", json={"review": "accepted"}).status_code == 404


def test_damage_invalid_review_is_422(client: TestClient) -> None:
    iid = _with_walkaround(client)
    for payload in ({"review": "maybe"}, {}, {"review": "accepted", "review_note": "x" * 501}):
        assert client.patch(f"/inspections/{iid}/damages/d01", json=payload).status_code == 422
