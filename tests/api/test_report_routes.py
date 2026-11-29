"""L4 report routes: HTML / PDF / JSON for one inspection, headers, errors and log hygiene."""

from __future__ import annotations

import io
import logging
from typing import Any

import media
import pdfplumber
import pytest
from conftest import ClientFactory, wait_job
from fastapi.testclient import TestClient

from rodi.report.viewmodel import ReportView

PLATE = "9999ZZZ"
LEAK_TEXT = "boom-secret-detail"
POSITIONS = ("FL", "FR", "RL", "RR")


def _filled_inspection(client: TestClient) -> str:
    created = client.post("/inspections", json={"vehicle": {"plate": PLATE}})
    assert created.status_code == 201
    insp_id: str = created.json()["inspection_id"]
    for pos in POSITIONS:
        for part in ("sidewall", "tread"):
            files = [("files", ("a.jpg", media.jpeg_bytes(), "image/jpeg"))]
            queued = client.post(f"/inspections/{insp_id}/tyres/{pos}/{part}", files=files)
            assert queued.status_code == 202
            assert wait_job(client, queued.json()["job_id"])["state"] == "done"
    return insp_id


@pytest.fixture
def insp(client: TestClient) -> str:
    return _filled_inspection(client)


@pytest.mark.parametrize("lang", ["es", "ca"])
def test_html_report_ok_with_security_headers(client: TestClient, insp: str, lang: str) -> None:
    r = client.get(f"/inspections/{insp}/report", params={"lang": lang})
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/html; charset=utf-8"
    assert r.headers["cache-control"] == "no-store"
    assert (
        r.headers["content-security-policy"] == "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
    )
    assert "<html" in r.text.lower()


@pytest.mark.parametrize("lang", ["es", "ca"])
def test_pdf_report_is_one_page_attachment_without_plate(client: TestClient, insp: str, lang: str) -> None:
    r = client.get(f"/inspections/{insp}/report.pdf", params={"lang": lang})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["cache-control"] == "no-store"
    disposition = r.headers["content-disposition"]
    assert disposition == f'attachment; filename="informe-{insp[:8]}.pdf"'
    assert PLATE not in disposition
    assert r.content.startswith(b"%PDF")
    with pdfplumber.open(io.BytesIO(r.content)) as pdf:
        assert len(pdf.pages) == 1


@pytest.mark.parametrize("lang", ["es", "ca"])
def test_json_report_validates_as_report_view(client: TestClient, insp: str, lang: str) -> None:
    r = client.get(f"/inspections/{insp}/report.json", params={"lang": lang})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["cache-control"] == "no-store"
    view = ReportView.model_validate(r.json())
    assert view.axles


def test_lang_defaults_to_spanish(client: TestClient, insp: str) -> None:
    default = client.get(f"/inspections/{insp}/report.json").json()
    es = client.get(f"/inspections/{insp}/report.json", params={"lang": "es"}).json()
    assert default == es


def test_report_of_empty_inspection_still_renders(client: TestClient) -> None:
    insp_id = client.post("/inspections").json()["inspection_id"]
    assert client.get(f"/inspections/{insp_id}/report").status_code == 200
    assert client.get(f"/inspections/{insp_id}/report.pdf").status_code == 200


@pytest.mark.parametrize("suffix", ["report", "report.pdf", "report.json"])
def test_unknown_inspection_is_404(client: TestClient, suffix: str) -> None:
    r = client.get(f"/inspections/nope0000/{suffix}")
    assert r.status_code == 404
    assert r.json()["code"] == "not_found"


@pytest.mark.parametrize("suffix", ["report", "report.pdf", "report.json"])
@pytest.mark.parametrize("lang", ["en", "fr", "", "x" * 100])
def test_bad_language_is_422(client: TestClient, insp: str, suffix: str, lang: str) -> None:
    r = client.get(f"/inspections/{insp}/{suffix}", params={"lang": lang})
    assert r.status_code == 422
    if len(lang) <= 16:
        assert r.json()["code"] == "unsupported_language"


@pytest.mark.parametrize(
    ("suffix", "target"),
    [("report.pdf", "render_pdf"), ("report", "render_html"), ("report.json", "build_report_view")],
)
def test_render_failure_is_generic_500(
    client: TestClient,
    insp: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    suffix: str,
    target: str,
) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError(f"{LEAK_TEXT} {PLATE}")

    monkeypatch.setattr(f"rodi.api.report_routes.{target}", boom)
    with caplog.at_level(logging.DEBUG):
        r = client.get(f"/inspections/{insp}/{suffix}")
    assert r.status_code == 500
    assert r.json()["code"] == "report_failed"
    assert LEAK_TEXT not in r.text
    assert PLATE not in r.text
    assert LEAK_TEXT not in caplog.text
    assert PLATE not in caplog.text
    assert "report rendering failed exc_type=RuntimeError" in caplog.text
    assert "boom" in caplog.text  # the traceback frames are logged (source lines only, never the message)


def test_plate_never_logged_on_success(
    client: TestClient, insp: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        for suffix in ("report", "report.pdf", "report.json"):
            assert client.get(f"/inspections/{insp}/{suffix}").status_code == 200
    assert PLATE not in caplog.text


def test_report_does_not_modify_stored_inspection(client: TestClient, insp: str) -> None:
    before = client.get(f"/inspections/{insp}").json()
    client.get(f"/inspections/{insp}/report.json")
    assert client.get(f"/inspections/{insp}").json() == before


def test_make_client_factory_works_with_report(make_client: ClientFactory) -> None:
    c = make_client()
    insp_id = c.post("/inspections").json()["inspection_id"]
    assert c.get(f"/inspections/{insp_id}/report.json").status_code == 200
