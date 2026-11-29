"""D-044: optional ``zones`` form field on the tread upload, one zone per photo, forwarded to L3."""

from __future__ import annotations

import dataclasses
from typing import Any

import media
import pytest
from conftest import ClientFactory, wait_job
from fastapi.testclient import TestClient

from rodi.contracts import TreadResult, TreadZone
from rodi.services import Services, get_services


def _images(count: int) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("files", (f"p{i}.jpg", media.jpeg_bytes(), "image/jpeg")) for i in range(count)]


def _upload(client: TestClient, **form: Any) -> dict[str, Any]:
    insp_id = client.post("/inspections").json()["inspection_id"]
    response = client.post(f"/inspections/{insp_id}/tyres/FL/tread", **form)
    assert response.status_code == 202
    job: dict[str, Any] = wait_job(client, response.json()["job_id"])
    assert job["state"] == "done"
    return job


@pytest.fixture
def recorded(make_client: ClientFactory, mock_services: Services) -> tuple[TestClient, list[dict[str, Any]]]:
    calls: list[dict[str, Any]] = []

    def record(images: Any, **kwargs: Any) -> TreadResult:
        calls.append(kwargs)
        return mock_services.measure_tread(images, **kwargs)

    return make_client(services=dataclasses.replace(mock_services, measure_tread=record)), calls


def test_zones_are_forwarded_in_file_order(recorded: tuple[TestClient, list[dict[str, Any]]]) -> None:
    client, calls = recorded
    _upload(client, files=_images(3), data={"zones": ["inner", "centre", "outer"]})
    assert calls[0]["zones"] == [TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER]


def test_old_client_without_zones_still_works(recorded: tuple[TestClient, list[dict[str, Any]]]) -> None:
    client, calls = recorded
    _upload(client, files=_images(2))
    assert "zones" not in calls[0]


def test_unknown_zone_values_never_fail_the_upload(recorded: tuple[TestClient, list[dict[str, Any]]]) -> None:
    client, calls = recorded
    _upload(client, files=_images(2), data={"zones": ["sideways", "Exterior"]})
    assert calls[0]["zones"] == [None, TreadZone.OUTER]


def test_only_unknown_zone_values_are_sent_as_no_zones(
    recorded: tuple[TestClient, list[dict[str, Any]]],
) -> None:
    client, calls = recorded
    _upload(client, files=_images(1), data={"zones": ["?"]})
    assert "zones" not in calls[0]


def test_real_l3_accepts_zones_from_the_api(make_client: ClientFactory) -> None:
    """End to end with the real registry: the job finishes with a contract-valid TreadResult, no TypeError."""
    client = make_client(services=get_services(use_mocks=False))
    job = _upload(client, files=_images(1), data={"zones": ["centre"]})
    result = TreadResult.model_validate(job["result"])
    assert result.status.value in ("ok", "low_confidence", "unmeasurable")
