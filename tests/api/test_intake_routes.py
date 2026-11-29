"""Intake sheet routes: JSON + PDF, signature validity, privacy, failure isolation, real-image embedding."""

from __future__ import annotations

import base64
import io
import logging
from pathlib import Path
from typing import Any

import media
import pdfplumber
import pytest
from conftest import ClientFactory, wait_job
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from rodi.api.store import InspectionStore, StoredInspection
from rodi.contracts import Evidence, WalkaroundResult, updated
from rodi.report.intake_viewmodel import IntakeView

PLATE = "ZQX-9917"
CUSTOMER = "Zzyzx Qwertyuiop"
PENDING_TEXT = "Pendiente de firma"
PNG_MAGIC_B64 = base64.b64encode(b"\x89PNG").decode("ascii")[:4]  # "iVBO"


def _png() -> bytes:
    img = Image.new("RGB", (300, 120), (255, 255, 255))
    ImageDraw.Draw(img).line([(10, 10), (290, 110)], fill=(0, 0, 0), width=4)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _sign(client: TestClient, insp: str, **data: str) -> None:
    fingerprint = client.get(f"/inspections/{insp}/intake.json").json()["sheet_fingerprint"]
    form = {"accepted": "true", "accepted_pending": "true", "sheet_fingerprint": fingerprint, **data}
    files = {"signature": ("sig.png", _png(), "image/png")}
    assert client.put(f"/inspections/{insp}/conformity", data=form, files=files).status_code == 200


def _pdf_pages(body: bytes) -> list[Any]:
    return list(pdfplumber.open(io.BytesIO(body)).pages)


def _text(body: bytes) -> str:
    return "\n".join((p.extract_text() or "") for p in _pdf_pages(body))


@pytest.fixture
def insp(client: TestClient) -> str:
    insp_id: str = client.post("/inspections", json={"vehicle": {"plate": PLATE}}).json()["inspection_id"]
    files = {"file": ("w.mp4", media.mp4_bytes(), "video/mp4")}
    queued = client.post(f"/inspections/{insp_id}/walkaround", files=files)
    assert wait_job(client, queued.json()["job_id"])["state"] == "done"
    return insp_id


def test_intake_json_validates_and_has_no_signature(client: TestClient, insp: str) -> None:
    _sign(client, insp, customer_name=CUSTOMER)
    resp = client.get(f"/inspections/{insp}/intake.json")
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-store"
    IntakeView.model_validate_json(resp.content)
    assert PNG_MAGIC_B64 not in resp.text
    assert "base64" not in resp.text.lower()


def test_intake_pdf_headers_pages_and_unsigned_text(client: TestClient, insp: str) -> None:
    resp = client.get(f"/inspections/{insp}/intake.pdf")
    assert resp.status_code == 200
    assert resp.content.startswith(b"%PDF")
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["cache-control"] == "no-store"
    assert resp.headers["content-disposition"] == f'attachment; filename="hoja-recepcion-{insp[:8]}.pdf"'
    assert PLATE not in resp.headers["content-disposition"]
    pages = _pdf_pages(resp.content)
    assert len(pages) >= 2
    assert PENDING_TEXT in _text(resp.content)
    assert not pages[-1].images


def test_signed_pdf_has_date_and_signature_image_on_last_page(client: TestClient, insp: str) -> None:
    _sign(client, insp)
    signed_at = client.get(f"/inspections/{insp}/conformity").json()["signed_at_text"]
    assert signed_at
    body = client.get(f"/inspections/{insp}/intake.pdf").content
    assert PENDING_TEXT not in _text(body)
    assert signed_at in _text(body)
    assert _pdf_pages(body)[-1].images


def test_rejecting_a_damage_after_signing_makes_signature_stale(client: TestClient, insp: str) -> None:
    _sign(client, insp)
    damage_id = client.get(f"/inspections/{insp}").json()["walkaround"]["damages"][0]["damage_id"]
    patched = client.patch(f"/inspections/{insp}/damages/{damage_id}", json={"review": "rejected"})
    assert patched.status_code == 200
    body = client.get(f"/inspections/{insp}/intake.pdf").content
    assert PENDING_TEXT in _text(body) or "firma" in _text(body).lower()
    assert not _pdf_pages(body)[-1].images


@pytest.mark.parametrize("path", ["intake.json", "intake.pdf"])
def test_unknown_inspection_is_404(client: TestClient, path: str) -> None:
    assert client.get(f"/inspections/nope/{path}").status_code == 404


@pytest.mark.parametrize("path", ["intake.json", "intake.pdf"])
def test_no_walkaround_is_409(client: TestClient, path: str) -> None:
    insp_id: str = client.post("/inspections", json={}).json()["inspection_id"]
    resp = client.get(f"/inspections/{insp_id}/{path}")
    assert resp.status_code == 409
    assert resp.json()["code"] == "no_walkaround"


def test_render_failure_is_generic_500_without_leaking(
    client: TestClient, insp: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(*_args: object, **_kwargs: object) -> bytes:
        raise RuntimeError(f"secret plate {PLATE} {CUSTOMER}")

    monkeypatch.setattr("rodi.api.intake_routes.render_intake_pdf", boom)
    with caplog.at_level(logging.DEBUG):
        resp = client.get(f"/inspections/{insp}/intake.pdf")
    assert resp.status_code == 500
    assert resp.json()["code"] == "report_failed"
    assert PLATE not in resp.text
    assert PLATE not in caplog.text
    assert CUSTOMER not in caplog.text
    assert "RuntimeError" in caplog.text


def test_plate_and_names_never_logged(
    client: TestClient, insp: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        _sign(client, insp, customer_name=CUSTOMER)
        client.get(f"/inspections/{insp}/intake.json")
        client.get(f"/inspections/{insp}/intake.pdf")
    assert PLATE not in caplog.text
    assert CUSTOMER not in caplog.text


def _real_refs(stored: StoredInspection) -> StoredInspection:
    walk = stored.inspection.walkaround
    assert walk is not None
    damages = [
        updated(
            d,
            evidence=[
                Evidence(timestamp_s=1.0, frame_ref=f"l5/car/frame_{i}.jpg", crop_ref=f"l5/car/crop_{i}.jpg")
            ],
        )
        for i, d in enumerate(walk.damages)
    ]
    hero = Evidence(timestamp_s=0.0, frame_ref="l5/car/hero.jpg")
    new_walk: WalkaroundResult = updated(walk, damages=damages, hero_frame=hero)
    return stored.model_copy(update={"inspection": updated(stored.inspection, walkaround=new_walk)})


def test_real_artifacts_are_embedded_on_detail_pages(make_client: ClientFactory, tmp_path: Path) -> None:
    root = tmp_path / "out"
    (root / "l5" / "car").mkdir(parents=True)
    client = make_client(artifacts_dir=root)
    insp_id: str = client.post("/inspections", json={}).json()["inspection_id"]
    files = {"file": ("w.mp4", media.mp4_bytes(), "video/mp4")}
    queued = client.post(f"/inspections/{insp_id}/walkaround", files=files)
    assert wait_job(client, queued.json()["job_id"])["state"] == "done"
    store: InspectionStore = client.app.state.store  # type: ignore[attr-defined]
    stored = store.update(insp_id, _real_refs)
    walk = stored.inspection.walkaround
    assert walk is not None
    names = ["hero"] + [f"{k}_{i}" for i in range(len(walk.damages)) for k in ("frame", "crop")]
    for name in names:
        out = io.BytesIO()
        Image.new("RGB", (640, 480), (200, 40, 40)).save(out, format="JPEG")
        (root / "l5" / "car" / f"{name}.jpg").write_bytes(out.getvalue())
    body = client.get(f"/inspections/{insp_id}/intake.pdf").content
    pages = _pdf_pages(body)
    assert len(pages) >= 2
    assert all(p.images for p in pages[1:-1]) and any(p.images for p in pages[1:-1])
