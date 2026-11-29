"""Intake-sheet conformity: PUT/GET/DELETE, signature validation, staleness, privacy, store compatibility."""

from __future__ import annotations

import base64
import io
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import media
import pytest
from conftest import ClientFactory, wait_job
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from PIL.PngImagePlugin import PngInfo

from rodi.api.conformity import MAX_SIGNATURE_BYTES, clean_signature_png
from rodi.api.errors import ApiProblem
from rodi.api.store import (
    WALKAROUND_SLOT,
    ConformityRecord,
    HistoryAction,
    StoredInspection,
    clear_conformity,
    review_damage,
    set_conformity,
    set_walkaround,
)
from rodi.contracts import ReviewDecision

CUSTOMER = "Zzyzx Qwertyuiop"
OBSERVATIONS = "scratch-note-unique-417"


def _png(size: tuple[int, int] = (300, 120), *, ink: bool = True, rgba: bool = False) -> bytes:
    img = Image.new("RGBA" if rgba else "RGB", size, (255, 255, 255, 0) if rgba else (255, 255, 255))
    if ink:
        black: Any = (0, 0, 0, 255) if rgba else (0, 0, 0)
        ImageDraw.Draw(img).line([(10, 10), (size[0] - 10, size[1] - 10)], fill=black, width=4)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _fingerprint(client: TestClient, insp: str) -> str:
    return str(client.get(f"/inspections/{insp}/intake.json").json().get("sheet_fingerprint", "none"))


def _put(client: TestClient, insp: str, *, png: bytes | None = None, **data: Any) -> Any:
    form = {"accepted": "true", "accepted_pending": "true", **{k: str(v) for k, v in data.items()}}
    if form.get("sheet_fingerprint") == "None":
        del form["sheet_fingerprint"]
    elif "sheet_fingerprint" not in form:
        form["sheet_fingerprint"] = _fingerprint(client, insp)
    files = {"signature": ("sig.png", png if png is not None else _png(), "image/png")}
    return client.put(f"/inspections/{insp}/conformity", data=form, files=files)


@pytest.fixture
def insp(client: TestClient) -> str:
    insp_id: str = client.post("/inspections", json={}).json()["inspection_id"]
    files = {"file": ("w.mp4", media.mp4_bytes(), "video/mp4")}
    queued = client.post(f"/inspections/{insp_id}/walkaround", files=files)
    assert wait_job(client, queued.json()["job_id"])["state"] == "done"
    return insp_id


def _damage_ids(client: TestClient, insp: str) -> list[str]:
    damages = client.get(f"/inspections/{insp}").json()["walkaround"]["damages"]
    return [d["damage_id"] for d in damages]


def test_put_then_get_returns_metadata_only(client: TestClient, insp: str) -> None:
    r = _put(client, insp, customer_name=CUSTOMER, observations=OBSERVATIONS)
    assert r.status_code == 200
    body = r.json()
    assert body["signed"] and body["valid"] and body["needs_pending_tick"]
    assert body["customer_name"] == CUSTOMER
    assert body["signed_at_text"]
    assert r.headers["cache-control"] == "no-store"
    got = client.get(f"/inspections/{insp}/conformity").json()
    assert got == body
    assert "signature" not in json.dumps(got).lower()


def test_signature_never_in_inspection_json(client: TestClient, insp: str) -> None:
    _put(client, insp, customer_name=CUSTOMER)
    text = client.get(f"/inspections/{insp}").text
    assert "signature" not in text and "conformity" not in text and CUSTOMER not in text


def test_get_without_record_is_unsigned(client: TestClient, insp: str) -> None:
    body = client.get(f"/inspections/{insp}/conformity").json()
    assert body["signed"] is False and body["valid"] is False and body["needs_pending_tick"] is True


def test_replace_twice_keeps_one_record_and_delete_is_idempotent(
    client: TestClient, insp: str, tmp_path: Path
) -> None:
    assert _put(client, insp, customer_name="Primero").status_code == 200
    assert _put(client, insp, customer_name="Segundo").status_code == 200
    assert client.get(f"/inspections/{insp}/conformity").json()["customer_name"] == "Segundo"
    path = tmp_path / "inspections" / f"{insp}.json"
    assert isinstance(json.loads(path.read_text(encoding="utf-8"))["conformity"], dict)
    assert client.delete(f"/inspections/{insp}/conformity").json()["signed"] is False
    assert client.delete(f"/inspections/{insp}/conformity").status_code == 200
    assert json.loads(path.read_text(encoding="utf-8"))["conformity"] is None


def test_unticked_is_422_and_pending_needs_second_tick(client: TestClient, insp: str) -> None:
    r = _put(client, insp, accepted="false")
    assert (r.status_code, r.json()["code"]) == (422, "not_accepted")
    r = _put(client, insp, accepted_pending="false")
    assert (r.status_code, r.json()["code"]) == (422, "pending_not_accepted")
    assert client.get(f"/inspections/{insp}/conformity").json()["signed"] is False


def test_second_tick_not_needed_when_nothing_pending(client: TestClient, insp: str) -> None:
    for damage_id in _damage_ids(client, insp):
        client.patch(f"/inspections/{insp}/damages/{damage_id}", json={"review": "accepted"})
    r = _put(client, insp, accepted_pending="false")
    assert r.status_code == 200 and r.json()["needs_pending_tick"] is False


@pytest.mark.parametrize(
    ("png", "code"),
    [
        (media.jpeg_bytes(), "signature_invalid"),
        (b"", "signature_invalid"),
        (b"hello text body", "signature_invalid"),
        (_png()[:60], "signature_invalid"),  # truncated
        (_png((1300, 200)), "signature_invalid"),  # too wide
        (_png((1000, 700)), "signature_invalid"),  # too tall
        (_png(ink=False), "signature_empty"),
        (Image.new("RGB", (300, 120), (0, 0, 0)), "signature_invalid"),  # all black: not handwriting
        (_png(ink=False, rgba=True), "signature_empty"),
    ],
)
def test_bad_signatures_are_rejected_with_code(
    client: TestClient, insp: str, png: bytes | Image.Image, code: str
) -> None:
    if isinstance(png, Image.Image):
        buffer = io.BytesIO()
        png.save(buffer, format="PNG")
        png = buffer.getvalue()
    r = _put(client, insp, png=png)
    assert (r.status_code, r.json()["code"]) == (422, code)
    assert client.get(f"/inspections/{insp}/conformity").json()["signed"] is False


def test_oversized_signature_is_413(client: TestClient, insp: str) -> None:
    r = _put(client, insp, png=media.png_bytes() + b"\x00" * (MAX_SIGNATURE_BYTES + 10))
    assert (r.status_code, r.json()["code"]) == (413, "too_large")


def test_overlong_fields_are_422(client: TestClient, insp: str) -> None:
    r = _put(client, insp, customer_name="x" * 81)
    assert (r.status_code, r.json()["code"]) == (422, "field_too_long")
    r = _put(client, insp, observations="y" * 301)
    assert (r.status_code, r.json()["code"]) == (422, "field_too_long")
    assert _put(client, insp, customer_name="x" * 80, observations="y" * 300).status_code == 200


def test_unknown_inspection_404_and_no_walkaround_409(client: TestClient) -> None:
    assert _put(client, "nope0000").status_code == 404
    assert client.get("/inspections/nope0000/conformity").status_code == 404
    assert client.delete("/inspections/nope0000/conformity").status_code == 404
    empty: str = client.post("/inspections", json={}).json()["inspection_id"]
    r = _put(client, empty)
    assert (r.status_code, r.json()["code"]) == (409, "no_walkaround")
    assert client.get(f"/inspections/{empty}/conformity").json()["signed"] is False


def test_review_after_signing_works_and_makes_signature_stale(client: TestClient, insp: str) -> None:
    assert _put(client, insp).json()["valid"] is True
    first = _damage_ids(client, insp)[0]
    assert (
        client.patch(f"/inspections/{insp}/damages/{first}", json={"review": "rejected"}).status_code == 200
    )
    state = client.get(f"/inspections/{insp}/conformity").json()
    assert state["signed"] is True and state["valid"] is False and state["signed_at_text"] is None


def test_review_note_change_makes_signature_stale(client: TestClient, insp: str) -> None:
    assert _put(client, insp).json()["valid"] is True
    first = _damage_ids(client, insp)[0]
    body = {"review": "unreviewed", "review_note": "ok"}
    assert client.patch(f"/inspections/{insp}/damages/{first}", json=body).status_code == 200
    # the note is printed on the sheet, so the customer must sign again
    assert client.get(f"/inspections/{insp}/conformity").json()["valid"] is False


def test_logs_contain_neither_names_nor_signature(
    client: TestClient, insp: str, caplog: pytest.LogCaptureFixture
) -> None:
    png = _png()
    with caplog.at_level(logging.DEBUG):
        _put(client, insp, png=png, customer_name=CUSTOMER, observations=OBSERVATIONS)
        _put(client, insp, png=b"bad", customer_name=CUSTOMER)
        client.get(f"/inspections/{insp}/conformity")
    assert CUSTOMER not in caplog.text and OBSERVATIONS not in caplog.text
    assert base64.b64encode(png)[:40].decode() not in caplog.text


def test_signature_is_reencoded_without_metadata() -> None:
    img = Image.new("RGB", (200, 80), "white")
    ImageDraw.Draw(img).line([(5, 5), (190, 70)], fill="black", width=3)
    info = PngInfo()
    info.add_text("Comment", "secret-meta")
    out = io.BytesIO()
    img.save(out, format="PNG", pnginfo=info)
    assert b"secret-meta" in out.getvalue()
    cleaned = clean_signature_png(out.getvalue())
    assert b"secret-meta" not in cleaned
    reopened = Image.open(io.BytesIO(cleaned))
    assert reopened.mode == "L" and reopened.size == (200, 80) and not reopened.info


def test_old_store_file_without_conformity_still_loads(make_client: ClientFactory, tmp_path: Path) -> None:
    client = make_client()
    insp_id: str = client.post("/inspections", json={}).json()["inspection_id"]
    path = tmp_path / "inspections" / f"{insp_id}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("conformity")
    path.write_text(json.dumps(data), encoding="utf-8")
    assert client.get(f"/inspections/{insp_id}").status_code == 200
    assert client.get(f"/inspections/{insp_id}/conformity").json()["signed"] is False


def test_pure_helpers_and_conformity_survives_other_store_edits(client: TestClient, insp: str) -> None:
    stored: StoredInspection = client.app.state.store.get(insp)  # type: ignore[attr-defined]
    record = ConformityRecord(signature_png_b64="AAAA", signed_at=datetime.now(UTC), sheet_fingerprint="f")
    signed = set_conformity(stored, record)
    assert signed.conformity == record and signed.history == stored.history
    walk = signed.inspection.walkaround
    assert walk is not None
    reviewed = review_damage(signed, walk.damages[0].damage_id, ReviewDecision.ACCEPTED, None)
    assert reviewed.conformity == record
    replaced = set_walkaround(signed, walk, job_id=None, action=HistoryAction.MANUAL_EDIT)
    assert replaced.conformity == record
    assert clear_conformity(signed).conformity is None
    assert clear_conformity(stored) is stored
    assert "AAAA" not in repr(signed.conformity)


def test_put_without_fingerprint_is_422(client: TestClient, insp: str) -> None:
    r = _put(client, insp, sheet_fingerprint=None)
    assert r.status_code == 422
    assert client.get(f"/inspections/{insp}/conformity").json()["signed"] is False


def test_put_with_stale_fingerprint_is_409_and_stores_nothing(client: TestClient, insp: str) -> None:
    seen = _fingerprint(client, insp)
    first = _damage_ids(client, insp)[0]
    client.patch(f"/inspections/{insp}/damages/{first}", json={"review": "rejected"})
    r = _put(client, insp, sheet_fingerprint=seen, customer_name=CUSTOMER)
    assert (r.status_code, r.json()["code"]) == (409, "sheet_changed")
    assert client.get(f"/inspections/{insp}/conformity").json()["signed"] is False


def test_new_job_result_clears_conformity_but_manual_edit_does_not(client: TestClient, insp: str) -> None:
    stored: StoredInspection = client.app.state.store.get(insp)  # type: ignore[attr-defined]
    record = ConformityRecord(signature_png_b64="AAAA", signed_at=datetime.now(UTC), sheet_fingerprint="f")
    signed = set_conformity(stored, record)
    walk = signed.inspection.walkaround
    assert walk is not None
    manual = set_walkaround(signed, walk, job_id=None, action=HistoryAction.MANUAL_EDIT)
    assert manual.conformity == record
    claimed = manual.model_copy(update={"slot_jobs": {**manual.slot_jobs, WALKAROUND_SLOT: "job-x"}})
    accepted = set_walkaround(claimed, walk, job_id="job-x", action=HistoryAction.JOB_RESULT)
    assert accepted.conformity is None


def test_dimension_caps_apply_before_decoding_without_global_warning_filters() -> None:
    import warnings

    before = list(warnings.filters)
    bomb = Image.new("1", (1200, 600), 1)
    out = io.BytesIO()
    bomb.save(out, format="PNG")
    with pytest.raises(ApiProblem) as caught:
        clean_signature_png(out.getvalue())
    assert caught.value.code == "signature_empty"  # all-white 1-bit pad at the size cap decodes fine
    assert warnings.filters == before
