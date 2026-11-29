"""Intake-sheet PDF: page plan, texts, placeholders, pins, signature, determinism, bad images (synthetic only)."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from pathlib import Path

import pdfplumber
import pytest
from PIL import Image, ImageDraw

from rodi.contracts import (
    BBox,
    CarPart,
    CarZone,
    DamageItem,
    DamageStatus,
    DamageType,
    Evidence,
    Inspection,
    Meta,
    ReviewDecision,
    Severity,
    Side,
    Status,
    Vehicle,
    WalkaroundResult,
)
from rodi.report import intake_pdf, layout
from rodi.report.intake_pdf import plan_pages, render_intake_pdf
from rodi.report.intake_viewmodel import ConformityInfo, IntakeView, build_intake_view

NOW = datetime(2026, 11, 29, 13, 35, tzinfo=UTC)
PLATE = "9876ZZZ"
PENDING = DamageStatus.PENDING_VERIFICATION
CUSTOMER = "Cliente Sintetico"
ZONES = (
    CarZone(part=CarPart.REAR_DOOR, side=Side.RIGHT),
    CarZone(part=CarPart.FRONT_BUMPER),
    CarZone(part=CarPart.BONNET),
)


def _jpeg(width: int = 320, height: int = 200, colour: tuple[int, int, int] = (90, 120, 160)) -> bytes:
    img = Image.new("RGB", (width, height), colour)
    ImageDraw.Draw(img).rectangle((width // 3, height // 3, width // 2, height // 2), fill=(200, 40, 40))
    out = io.BytesIO()
    img.save(out, format="JPEG")
    return out.getvalue()


def _png_signature() -> bytes:
    img = Image.new("RGBA", (300, 120), (255, 255, 255, 0))
    ImageDraw.Draw(img).line((10, 100, 100, 20, 200, 90, 290, 30), fill=(0, 0, 0, 255), width=4)
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def _item(number: int, with_images: bool = True, **kw: object) -> DamageItem:
    base: dict[str, object] = {
        "damage_id": f"d{number:02d}",
        "number": number,
        "zone": ZONES[number % len(ZONES)],
        "damage_type": DamageType.DENT,
        "description_es": f"Abolladura sintetica numero {number}.",
        "severity": Severity.MODERATE,
        "confidence": 0.9,
        "status": DamageStatus.CONFIRMED,
    }
    if with_images:
        base["evidence"] = [
            Evidence(
                timestamp_s=1.0,
                frame_ref=f"l5/t/frame_{number}.jpg",
                bbox=BBox(x=0.3, y=0.3, w=0.2, h=0.2),
            )
        ]
    base.update(kw)
    return DamageItem.model_validate(base)


def _inspection(damages: list[DamageItem], **kw: object) -> Inspection:
    walkaround = WalkaroundResult.model_validate(
        {
            "status": Status.OK,
            "confidence": 0.8,
            "needs_verification": False,
            "meta": Meta(method="test"),
            "element_id": "w1",
            "damages": damages,
            "hero_frame": Evidence(timestamp_s=0.0, frame_ref="l5/t/hero.jpg"),
            "clean_zones": [CarZone(part=CarPart.ROOF)],
            **kw,
        }
    )
    return Inspection(
        inspection_id="i1",
        created_at=NOW,
        vehicle=Vehicle(plate=PLATE, make_model="Seat Ibiza"),
        walkaround=walkaround,
    )


def _view(n: int, conformity: ConformityInfo | None = None, **kw: object) -> IntakeView:
    return build_intake_view(_inspection([_item(n_) for n_ in range(1, n + 1)], **kw), conformity)


def _all_images(ref: str) -> bytes | None:
    return _jpeg()


def _none(ref: str) -> bytes | None:
    return None


def _render(view: IntakeView, images=_all_images, signature: bytes | None = None) -> bytes:  # type: ignore[no-untyped-def]
    return render_intake_pdf(view, None, images, signature)


def _text(data: bytes) -> list[str]:
    with pdfplumber.open(io.BytesIO(data)) as doc:
        return [page.extract_text() or "" for page in doc.pages]


def _signed(view: IntakeView, fingerprint: str | None = None) -> ConformityInfo:
    return ConformityInfo(
        signed_at=NOW,
        sheet_fingerprint=fingerprint or view.sheet_fingerprint,
        customer_name=CUSTOMER,
        receptionist_name="Recepcion Sintetica",
        observations="Sin comentarios.",
        accepted_pending=True,
    )


@pytest.mark.parametrize(("n", "pages"), [(0, 2), (1, 3), (3, 3), (10, 6)])
def test_page_count_matches_plan_and_formula(n: int, pages: int) -> None:
    view = _view(n)
    assert plan_pages(view).total_pages == pages
    texts = _text(_render(view))
    assert len(texts) == pages
    for index, text in enumerate(texts, start=1):
        assert f"Página {index} de {pages}" in text


def test_key_texts_on_each_page() -> None:
    view = build_intake_view(
        _inspection([_item(1), _item(2, status=PENDING), _item(3, review=ReviewDecision.REJECTED)])
    )
    pages = _text(_render(view))
    assert "Hoja de recepción del vehículo" in pages[0]
    assert "RESUMEN" in pages[0]
    assert "Confirmado" in pages[0]
    assert "Pendiente de verificar" in pages[0]
    assert "Sin daños apreciables en" in pages[0]
    assert "1 detección descartada por recepción (nº 3)." in pages[0]
    assert "Delante" in pages[0]
    assert "Abolladura sintetica numero 1." in pages[1]
    assert "Vista general" in pages[1]
    assert "Detalle ampliado" in pages[1]
    assert "Estado: Pendiente de verificar" in pages[1]
    assert "CONFORMIDAD DEL CLIENTE" in pages[-1]
    assert "Entiendo que los puntos" in pages[-1]  # second tick only because a row is pending
    assert "numero 3" not in "".join(pages)  # the rejected one is excluded


def test_second_tick_absent_without_pending_rows() -> None:
    assert "Entiendo que los puntos" not in _text(_render(_view(2)))[-1]


def test_missing_images_become_placeholders() -> None:
    pages = _text(_render(_view(1), images=_none))
    assert pages[0].count("Imagen no disponible") == 1  # hero
    assert pages[1].count("Imagen no disponible") == 2  # overview + crop


def test_available_images_show_no_placeholder() -> None:
    assert "Imagen no disponible" not in "".join(_text(_render(_view(1))))


def test_corrupt_and_huge_images_do_not_crash() -> None:
    bomb = io.BytesIO()
    Image.new("L", (9000, 9000)).save(bomb, format="PNG")  # 81 MP, over the pixel cap

    def source(ref: str) -> bytes | None:
        return {"l5/t/frame_1.jpg": b"\xff\xd8\xff not a jpeg", "l5/t/hero.jpg": bomb.getvalue()}.get(ref)

    data = _render(_view(1), images=source)
    pages = _text(data)
    assert pages[0].count("Imagen no disponible") == 1
    assert pages[1].count("Imagen no disponible") == 2


def test_image_source_raising_is_a_placeholder() -> None:
    def source(ref: str) -> bytes | None:
        raise OSError("boom")

    assert "Imagen no disponible" in _text(_render(_view(1), images=source))[1]


def test_crop_is_cut_from_frame_when_no_crop_ref() -> None:
    store = intake_pdf._ImageStore(_all_images)
    row = _view(1).rows[0]
    crop = store.crop(row)
    assert crop is not None
    assert crop.size_px[0] == crop.size_px[1]  # square, like the engine's crop


def test_embedded_images_are_downscaled() -> None:
    big = _jpeg(4000, 3000)
    store = intake_pdf._ImageStore(lambda ref: big)
    enc = store.overview(_view(1).rows[0])
    assert enc is not None
    assert max(enc.size_px) <= intake_pdf.OVERVIEW_LONG_EDGE_PX


def test_pins_drawn_for_rows_with_pins_and_not_otherwise(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int | None, bool]] = []
    real = layout.draw_pin

    def spy(pdf, x, y, number, solid, diameter_mm=layout.PIN_DIAMETER_MM):  # type: ignore[no-untyped-def]
        calls.append((number, solid))
        real(pdf, x, y, number, solid, diameter_mm)

    monkeypatch.setattr(layout, "draw_pin", spy)
    view = build_intake_view(
        _inspection([_item(1), _item(2, status=PENDING), _item(3, zone=CarZone(part=CarPart.OTHER))])
    )
    _render(view)
    numbered = {(n, s) for n, s in calls if n is not None}
    assert (1, True) in numbered
    assert (2, False) in numbered
    pinned = {pin.number for pin in view.pins}
    assert {n for n, _ in numbered if n} >= pinned
    if 3 not in pinned:
        # the diagram has no pin 3: it only appears in detail blocks (title pin), never twice on page 1
        assert [n for n, _ in calls[:6] if n == 3] == []


def test_signature_embedded_only_when_signed() -> None:
    view = _view(2)
    unsigned = _render(view, signature=_png_signature())
    with pdfplumber.open(io.BytesIO(unsigned)) as doc:
        assert len(doc.pages[-1].images) == 0
    signed_view = _view(2, _signed(view))
    with pdfplumber.open(io.BytesIO(_render(signed_view, signature=_png_signature()))) as doc:
        assert len(doc.pages[-1].images) == 1
    assert "Pendiente de firma" not in _text(_render(signed_view, signature=_png_signature()))[-1]


def test_signed_without_usable_signature_bytes_has_no_image() -> None:
    view = _view(1)
    signed_view = _view(1, _signed(view))
    for bad in (None, b"not a png", b"\x89PNG\r\n\x1a\n corrupt"):
        with pdfplumber.open(io.BytesIO(_render(signed_view, signature=bad))) as doc:
            assert len(doc.pages[-1].images) == 0


def test_stale_signature_says_pending_and_embeds_nothing() -> None:
    view = _view(1)
    stale_view = _view(1, _signed(view, fingerprint="0" * 64))
    data = _render(stale_view, signature=_png_signature())
    last = _text(data)[-1]
    assert "Pendiente de firma" in last
    assert "La hoja ha cambiado después de la firma" in last
    assert "de nuevo." in last
    with pdfplumber.open(io.BytesIO(data)) as doc:
        assert len(doc.pages[-1].images) == 0


def test_unsigned_shows_pending_signature_and_names_blank() -> None:
    last = _text(_render(_view(1)))[-1]
    assert "Pendiente de firma" in last
    assert "Atendido por" in last
    assert "Firma del cliente" in last


def test_signed_shows_names_observations_and_date() -> None:
    view = _view(1)
    last = _text(_render(_view(1, _signed(view)), signature=_png_signature()))[-1]
    assert CUSTOMER in last
    assert "Recepcion Sintetica" in last
    assert "Sin comentarios." in last
    assert "29/11/2026" in last


def test_long_names_and_observations_are_clamped() -> None:
    view = _view(1)
    info = ConformityInfo(
        signed_at=NOW,
        sheet_fingerprint=view.sheet_fingerprint,
        customer_name="N" * 80,
        receptionist_name="R" * 80,
        observations="palabra " * 200,
        accepted_pending=True,
    )
    data = _render(_view(1, info), signature=_png_signature())
    assert len(_text(data)) == 3


def test_mock_adds_banner_and_watermark() -> None:
    view = _view(1)
    assert not view.is_mock
    mock = _view(1, origin="mock")
    assert mock.is_mock
    pages = _text(_render(mock))
    assert "DATOS DE PRUEBA" in pages[0]
    with pdfplumber.open(io.BytesIO(_render(mock))) as doc:  # rotated watermark glyphs on every page
        assert all(sum(c["matrix"][1] > 0.5 for c in page.chars) >= 10 for page in doc.pages)
    assert "DATOS DE PRUEBA" not in "".join(_text(_render(view)))
    with pdfplumber.open(io.BytesIO(_render(view))) as doc:
        assert all(all(c["matrix"][1] < 0.5 for c in page.chars) for page in doc.pages)


def test_metadata_and_bytes_never_contain_plate_or_customer() -> None:
    view = _view(1)
    data = _render(_view(1, _signed(view)))
    with pdfplumber.open(io.BytesIO(data)) as doc:
        meta = " ".join(str(v) for v in doc.metadata.values())
    assert PLATE not in meta
    assert CUSTOMER not in meta
    assert "RODI MOTOR SERVICES" not in "".join(_text(data)).upper()


def test_rendering_is_deterministic() -> None:
    view = _view(4)
    assert _render(view) == _render(view)
    assert _render(view, signature=_png_signature()) == _render(view, signature=_png_signature())


def test_many_rows_overflow_to_continuation_pages() -> None:
    view = _view(40)
    plan = plan_pages(view)
    assert len(plan.summary_row_chunks) > 1
    assert sum(plan.summary_row_chunks) == 40
    texts = _text(_render(view, images=_none))
    assert len(texts) == plan.total_pages
    assert "Resumen (continuación)" in texts[1]
    assert "Sin daños apreciables en" in "".join(texts[: len(plan.summary_row_chunks)])


def test_layout_helpers_are_robust(tmp_path: Path) -> None:
    pdf = layout.new_pdf("t")
    rect = layout.fit_image_box(pdf, b"x", (0, 0), 10, 10, 40, 30, placeholder="Nada")
    assert rect == (10, 10, 40, 30)  # unusable size -> whole-box placeholder
    left, top, w, h = layout.fit_image_box(pdf, _jpeg(200, 100), (200, 100), 10, 50, 40, 40, placeholder="x")
    assert w == pytest.approx(40)
    assert h == pytest.approx(20)
    assert top == pytest.approx(60)
    assert left == pytest.approx(10)
    layout.draw_ring(pdf, 3, 3, 8, 12, bounds_mm=(0, 0, 20, 20))
    layout.draw_checkbox(pdf, 5, 5, 4.5, True)
    layout.draw_car_labels(pdf, 10, 100, front="A", rear="B", left="C", right="D")
    layout.draw_pin(pdf, 30, 30, 123, False)
    assert bytes(pdf.output()).startswith(b"%PDF")


def test_fit_image_box_backing_is_white_for_signature_and_grey_by_default() -> None:
    from rodi.report import layout

    def box_fill(**kw: object) -> tuple[float, ...]:
        pdf = layout.new_pdf("t")
        layout.fit_image_box(pdf, None, None, 20, 20, 60, 30, placeholder="x", **kw)  # type: ignore[arg-type]
        rects = pdfplumber.open(io.BytesIO(bytes(pdf.output()))).pages[0].rects
        return tuple(float(c) for c in rects[0]["non_stroking_color"])

    assert box_fill(backing=layout.WHITE) == (1.0, 1.0, 1.0)
    assert box_fill()[0] < 1.0
