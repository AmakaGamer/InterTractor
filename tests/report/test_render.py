"""Report rendering: one-page PDF, escaped self-contained HTML, logo validation (offline, synthetic data)."""

from __future__ import annotations

import io
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

import pdfplumber
import pytest
from PIL import Image

from rodi.contracts import (
    DotCode,
    Inspection,
    Meta,
    Origin,
    Status,
    TreadResult,
    TreadZone,
    TyreCodeResult,
    TyreInspection,
    TyrePosition,
    TyreSpec,
    Vehicle,
    WearPattern,
    ZoneDepth,
)
from rodi.report.html import render_html
from rodi.report.layout import LOGO_MAX_BYTES, load_logo
from rodi.report.pdf import render_pdf
from rodi.report.strings import Lang
from rodi.report.viewmodel import ReportBranding, build_report_view

P = TyrePosition
LANGS = (Lang.ES, Lang.CA)
_ZONES = (TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER)


def _tread(depth_mm: float, origin: Origin = Origin.AUTO, wear: WearPattern | None = None) -> TreadResult:
    worn = wear is WearPattern.INNER_EDGE
    zones = [
        ZoneDepth(
            zone=z,
            depth_mm=depth_mm - (2.0 if worn and z is TreadZone.INNER else 0.0),
            uncertainty_mm=0.05,
            confidence=0.9,
            status=Status.OK,
        )
        for z in _ZONES
    ]
    return TreadResult(
        element_id="t",
        status=Status.OK,
        confidence=0.9,
        needs_verification=any(z.near_threshold for z in zones),
        zones=zones,
        origin=origin,
        wear=wear or WearPattern.EVEN,
        meta=Meta(method="test"),
    )


def _sidewall(age_years: float) -> TyreCodeResult:
    spec = TyreSpec(
        raw="205/55 R16 91V",
        normalized="205/55 R16 91V",
        load_index=91,
        speed_symbol="V",
        dot=DotCode(raw="DOT 2519", week=25, year=2019, age_years=age_years),
    )
    return TyreCodeResult(
        element_id="s", level=2, status=Status.OK, confidence=0.9, spec=spec, meta=Meta(method="test")
    )


def _inspection(
    depths: dict[TyrePosition, float | None],
    *,
    plate: str | None = "1234ABC",
    origin: Origin = Origin.AUTO,
    age_years: float = 2.0,
    wear: WearPattern | None = None,
) -> Inspection:
    tyres = [
        TyreInspection(
            position=pos,
            sidewall=_sidewall(age_years),
            tread=None if depth is None else _tread(depth, origin, wear),
        )
        for pos, depth in depths.items()
    ]
    return Inspection(
        inspection_id="i1",
        created_at=datetime(2026, 11, 28, tzinfo=UTC),
        vehicle=Vehicle(plate=plate),
        tyres=tyres,
    )


EXAMPLE = {P.FL: 4.8, P.FR: 4.5, P.RL: 2.7, P.RR: 2.9}


def _pdf(inspection: Inspection, lang: Lang, branding: ReportBranding | None = None) -> bytes:
    return render_pdf(build_report_view(inspection, lang, branding), branding)


def _text(pdf_bytes: bytes) -> str:
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as doc:
        return " ".join((page.extract_text() or "") for page in doc.pages)


def _pages(pdf_bytes: bytes) -> int:
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as doc:
        return len(doc.pages)


def _png(path: Path) -> Path:
    Image.new("RGB", (80, 40), (200, 30, 30)).save(path, format="PNG")
    return path


@pytest.mark.parametrize(
    ("lang", "axle", "terms"),
    [
        (Lang.ES, "Eje trasero: Cambiar", ["Correcto", "Planificar", "Cambiar", "Ilegal", "Recomendación"]),
        (Lang.CA, "Eix posterior: Canviar", ["Correcte", "Planificar", "Canviar", "Il·legal", "Recomanació"]),
    ],
)
def test_pdf_is_one_page_with_slide_terms_and_axle_sentence(lang: Lang, axle: str, terms: list[str]) -> None:
    pdf = _pdf(_inspection(EXAMPLE), lang)
    text = _text(pdf)
    assert _pages(pdf) == 1
    assert axle in text
    for term in terms:
        assert term in text
    for value in ("4,8 mm", "2,7 mm", "205/55 R16 91V", "1234ABC"):
        assert value in text


@pytest.mark.parametrize("lang", LANGS)
def test_pdf_has_footer_and_automatic_disclaimer(lang: Lang) -> None:
    text = " ".join(_text(_pdf(_inspection(EXAMPLE), lang)).split())
    expected = {
        Lang.ES: "Informe generado automáticamente; los valores marcados 'Por verificar' deben comprobarse en el taller",
        Lang.CA: "Informe generat automàticament; els valors marcats 'Per verificar' s'han de comprovar al taller",
    }[lang]
    assert expected in text
    assert "28/11/2026" in text


@pytest.mark.parametrize(("lang", "banner"), [(Lang.ES, "DATOS DE PRUEBA"), (Lang.CA, "DADES DE PROVA")])
def test_mock_banner_and_diagonal_watermark_only_for_mock(lang: Lang, banner: str) -> None:
    mock = _pdf(_inspection(EXAMPLE, origin=Origin.MOCK), lang)
    real = _pdf(_inspection(EXAMPLE), lang)
    assert banner in _text(mock)
    assert banner not in _text(real)
    with pdfplumber.open(io.BytesIO(mock)) as doc:
        rotated = "".join(c["text"] for c in doc.pages[0].chars if c["matrix"][1] > 0.5)  # 45 degree text
    assert banner.replace(" ", "") in rotated.replace(" ", "")


def test_unmeasured_tyres_show_words_not_numbers() -> None:
    pdf = _pdf(_inspection(dict.fromkeys((P.FL, P.FR, P.RL, P.RR))), Lang.ES)
    text = " ".join(_text(pdf).split())
    assert _pages(pdf) == 1
    assert "No se ha podido medir" in text
    assert "No medido" in text
    assert "Correcto" not in text.split("Qué significa")[0]


def test_missing_tyres_render() -> None:
    pdf = _pdf(_inspection({P.FL: 5.0}), Lang.CA)
    assert _pages(pdf) == 1
    assert "Roda no revisada" in " ".join(_text(pdf).split())


def test_worst_case_content_stays_on_one_page_and_inside_the_page() -> None:
    inspection = _inspection(
        {**EXAMPLE, P.SPARE: 3.1},
        plate="X" * 250,
        age_years=9.0,
        wear=WearPattern.INNER_EDGE,
    )
    branding = ReportBranding(workshop_name="W" * 400, footer_note="Nota muy larga " * 200)
    view = build_report_view(inspection, Lang.CA, branding)
    assert len(view.notes) >= 8  # the premise: every note is present
    pdf = render_pdf(view, branding)
    assert _pages(pdf) == 1
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        page = doc.pages[0]
        assert page.chars
        assert all(c["x0"] >= 0 and c["x1"] <= page.width + 0.5 for c in page.chars)
        assert all(c["top"] >= 0 and c["bottom"] <= page.height + 0.5 for c in page.chars)
    assert "automàticament" in _text(pdf)  # footer survives the truncation of everything else


def test_pdf_metadata_has_no_plate_and_is_deterministic() -> None:
    inspection = _inspection(EXAMPLE, plate="9999ZZZ")
    first, second = _pdf(inspection, Lang.ES), _pdf(inspection, Lang.ES)
    assert first == second
    with pdfplumber.open(io.BytesIO(first)) as doc:
        assert "9999ZZZ" not in " ".join(str(v) for v in doc.metadata.values())
        assert "9999ZZZ" in (doc.pages[0].extract_text() or "")


def test_pdf_embeds_dejavu() -> None:
    assert b"DejaVu" in _pdf(_inspection(EXAMPLE), Lang.ES)


def test_html_escapes_everything_dynamic() -> None:
    evil = "<script>alert(1)</script>"
    inspection = _inspection(EXAMPLE, plate='"><img src=x onerror=alert(2)>')
    branding = ReportBranding(workshop_name=evil, footer_note="<b>x</b>")
    html = render_html(build_report_view(inspection, Lang.ES, branding), branding)
    assert "<script" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<img src=x" not in html
    assert "<b>x</b>" not in html


@pytest.mark.parametrize("lang", LANGS)
def test_html_is_self_contained_with_print_css(lang: Lang, tmp_path: Path) -> None:
    branding = ReportBranding(logo_path=_png(tmp_path / "logo.png"))
    html = render_html(build_report_view(_inspection(EXAMPLE), lang, branding), branding)
    assert not re.search(r"https?://|//cdn|@import|url\(|<link|<script|src=\"(?!data:)", html)
    assert "@page{size:A4" in html
    assert 'name="viewport"' in html
    assert f'<html lang="{lang.value}"' in html
    assert 'src="data:image/png;base64,' in html
    assert "<svg" in html  # shape icons are inline


def test_html_mock_banner_only_for_mock() -> None:
    mock = render_html(build_report_view(_inspection(EXAMPLE, origin=Origin.MOCK), Lang.ES))
    real = render_html(build_report_view(_inspection(EXAMPLE), Lang.ES))
    assert "DATOS DE PRUEBA" in mock
    assert "DATOS DE PRUEBA" not in real


def test_valid_logo_is_embedded_in_pdf_and_keeps_one_page(tmp_path: Path) -> None:
    branding = ReportBranding(logo_path=_png(tmp_path / "logo.png"))
    pdf = _pdf(_inspection(EXAMPLE), Lang.ES, branding)
    assert _pages(pdf) == 1
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        assert len(doc.pages[0].images) == 1


def _bad_logos(tmp_path: Path) -> dict[str, Path]:
    cases = {
        "text.png": b"not an image at all",
        "svg.png": b'<svg xmlns="http://www.w3.org/2000/svg"></svg>',
        "bad_png.png": b"\x89PNG\r\n\x1a\n" + b"garbage" * 20,
        "bad_jpg.jpg": b"\xff\xd8\xff\xe0" + b"garbage" * 20,
        "huge.png": b"\x89PNG\r\n\x1a\n" + b"\x00" * (LOGO_MAX_BYTES + 10),
        "empty.png": b"",
    }
    paths = {}
    for name, data in cases.items():
        paths[name] = tmp_path / name
        paths[name].write_bytes(data)
    paths["missing.png"] = tmp_path / "missing.png"
    paths["a_directory"] = tmp_path
    return paths


def test_invalid_logos_are_skipped_without_crash_or_path_in_logs(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    secret_dir = tmp_path / "private-user-name"
    secret_dir.mkdir()
    caplog.set_level(logging.DEBUG)
    for name, path in _bad_logos(secret_dir).items():
        assert load_logo(path) is None, name
        branding = ReportBranding(logo_path=path)
        view = build_report_view(_inspection(EXAMPLE), Lang.ES, branding)
        assert _pages(render_pdf(view, branding)) == 1, name
        assert "<img" not in render_html(view, branding), name
    assert "private-user-name" not in caplog.text
    assert "logo skipped" in caplog.text


def test_oversized_pixel_logo_is_downscaled(tmp_path: Path) -> None:
    path = tmp_path / "big.png"
    Image.new("RGB", (2400, 1200), (10, 10, 10)).save(path, format="PNG")
    logo = load_logo(path)
    assert logo is not None
    assert max(logo.width_px, logo.height_px) <= 600


@pytest.mark.parametrize("lang", LANGS)
def test_no_table_header_is_truncated(lang: Lang) -> None:
    view = build_report_view(_inspection(EXAMPLE), lang)
    text = _text(render_pdf(view))
    for header in view.tyre_columns:
        assert not header.endswith("…")
        assert header in text  # drawn in full, not cut with an ellipsis
    assert "…" not in text.split(view.legend_title)[0].split(view.tyre_columns[0])[-1][:200]


@pytest.mark.parametrize("lang", LANGS)
def test_car_diagram_shows_each_tyre_code_and_depth(lang: Lang) -> None:
    inspection = _inspection({**EXAMPLE, P.RR: None})
    pdf = _pdf(inspection, lang)
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        words = [w["text"] for w in doc.pages[0].extract_words()]
    codes = {"es": ["DI", "DD", "TI", "TD"], "ca": ["DE", "DD", "PE", "PD"]}[lang.value]
    for code in codes:
        assert code in words
    assert "—" in words  # unmeasured tyre: no number on the diagram
    assert _pages(pdf) == 1
    assert "<svg" in render_html(build_report_view(inspection, lang)).split("</h2>")[1]


def test_car_body_point_is_clamped_inside_the_body() -> None:
    from rodi.report.layout import car_body_point

    assert car_body_point(-5, -5) == car_body_point(0, 0)
    assert car_body_point(9, 9) == car_body_point(1, 1)
