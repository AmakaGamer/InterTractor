"""Multi-page A4 PDF of the L5 intake sheet ("Hoja de recepción"), rendered from an ``IntakeView``.

Pages: 1 summary (header grid, summary, top-down car with numbered pins, table, clean/unseen lines, hero frame),
optional "Resumen (continuación)" pages when the table does not fit, detail pages (3 damages each: overview frame
and zoomed crop with a red numbered ring), and the last "Conformidad del cliente" page.

Safety: every text is wrapped/clamped, automatic page breaks are off, the page count is planned before drawing
("Página n de N"), images are decoded defensively (size caps, Pillow verify, EXIF, downscale, JPEG re-encode) and
anything unusable becomes an "Imagen no disponible" placeholder. The signature image is embedded only when the
view says the sheet is signed and the bytes decode. Output is deterministic; the plate is never in metadata.
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass

from fpdf import FPDF
from PIL import Image, ImageOps, UnidentifiedImageError

from rodi.contracts import BBox
from rodi.damage.evidence import crop_box
from rodi.report import layout
from rodi.report.artifacts import ImageSource
from rodi.report.intake_strings import ti
from rodi.report.intake_viewmodel import (
    IntakeRow,
    IntakeView,
    Pin,
    RowStatus,
    SigState,
    spread_pins,
)
from rodi.report.layout import Rgb
from rodi.report.viewmodel import ReportBranding

logger = logging.getLogger(__name__)

# ---- image safety / size caps (guesses owned by C; keep a 10-damage sheet well under ~3 MB) ----------------
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000  # decompression-bomb guard, below Pillow's own default
WORKING_LONG_EDGE_PX = 1800  # decoded frames are downscaled to this before cropping
OVERVIEW_LONG_EDGE_PX = 900  # embedded size of overview/hero frames (plan: <= 900 px, JPEG q80)
CROP_LONG_EDGE_PX = 700
JPEG_QUALITY = 80
SIGNATURE_MAX_PIXELS = 2_000_000
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_WHITE_RGB = (255, 255, 255)

# ---- page geometry (mm) ---------------------------------------------------------------------------------
_FOOTER_TOP_MM = 273.0
_CONTENT_BOTTOM_MM = _FOOTER_TOP_MM - 2.0
_SLIM_CONTENT_TOP_MM = 26.0
_GRID_ROW_H_MM = 9.0
_ROW_H_MM = 7.0
_TABLE_HEAD_H_MM = 7.0
_TABLE_WIDTHS_MM = (14.0, 70.0, 40.0, 62.0)
_TABLE_PT = 8.5
_TEXT_PT = 9.0
_TAIL_PT = 8.5
_PIN_SEP_MM = 5.4  # pins closer than this overlap (diameter 5 mm); used to re-spread on the narrow body
_STATUS_MARKER_MM = 3.6
_BLOCK_H_MM = 80.0
_DETAIL_PER_PAGE = 3
_IMG_W_MM = 44.0
_IMG_H_MM = 62.0
_HERO_W_MM = layout.CONTENT_W_MM - layout.CAR_W_MM - 4.0
_HERO_H_MM = 46.0
_RING_MIN_MM, _RING_MAX_MM, _RING_PAD = 3.0, 20.0, 1.25
_CROP_RING_SHARE = 0.2  # ring radius as a share of the crop width (crop is centred on the bbox)
_CONTINUATION_SUFFIX = " (continuación)"
_NO_VALUE = ti("missing_value")
_BLANK_FIELDS = frozenset({ti("order_number"), ti("mileage"), ti("customer")})


# ---- page plan -------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class PagePlan:
    """Pages of the sheet: table rows per summary page (first = page 1), detail pages, total."""

    summary_row_chunks: tuple[int, ...]
    detail_pages: int
    total_pages: int


def _tail_lines(pdf: FPDF, view: IntakeView) -> list[tuple[str, bool, Rgb]]:
    """Wrapped lines under the table: clean zones, unseen zones (bold), discarded and no-pin notes (muted)."""
    layout.use_font(pdf, _TAIL_PT)
    width = layout.CONTENT_W_MM
    out: list[tuple[str, bool, Rgb]] = []
    for text, bold, colour, cap in (
        (view.clean_line, False, layout.INK, 3),
        (view.unseen_line, True, layout.INK, 2),
        (view.discarded_line, False, layout.MUTED, 2),
        (view.no_pin_note, False, layout.MUTED, 2),
    ):
        if text:
            layout.use_font(pdf, _TAIL_PT, bold)
            lines = layout.clamp_lines(pdf, layout.wrap_text(pdf, text, width), cap, width)
            out.extend((line, bold, colour) for line in lines)
    return out


def _tail_h_mm(lines: list[tuple[str, bool, Rgb]]) -> float:
    return len(lines) * layout.line_height_mm(_TAIL_PT) + (2.0 if lines else 0.0)


@dataclass(frozen=True)
class _Page1:
    banner_y: float | None
    grid_y: float
    summary_y: float
    summary_lines: list[tuple[str, bool]]
    visual_y: float
    table_y: float
    tail: list[tuple[str, bool, Rgb]]


def _page1_layout(pdf: FPDF, view: IntakeView) -> _Page1:
    y = layout.MARGIN_MM + layout.HEADER_H_MM
    banner_y: float | None = None
    if view.is_mock and view.mock_banner:
        banner_y, y = y, y + layout.BANNER_H_MM + 2
    grid_y = y
    y += 4 * _GRID_ROW_H_MM + 2
    summary_y = y
    y += layout.line_height_mm(10) + 0.5
    lines: list[tuple[str, bool]] = []
    layout.use_font(pdf, _TEXT_PT)
    width = layout.CONTENT_W_MM
    for text, bold, cap in ((view.summary, False, 3), (view.inconclusive_note, True, 2)):
        if text:
            layout.use_font(pdf, _TEXT_PT, bold)
            wrapped = layout.clamp_lines(pdf, layout.wrap_text(pdf, text, width), cap, width)
            lines.extend((line, bold) for line in wrapped)
    y += len(lines) * layout.line_height_mm(_TEXT_PT) + 2
    visual_y = y
    y += layout.CAR_H_MM + 6
    return _Page1(banner_y, grid_y, summary_y, lines, visual_y, y, _tail_lines(pdf, view))


def _capacity(avail_mm: float) -> int:
    return max(0, int((avail_mm - _TABLE_HEAD_H_MM) / _ROW_H_MM))


def _split_rows(n_rows: int, first: tuple[int, int], cont: tuple[int, int]) -> tuple[int, ...]:
    """Rows per summary page. ``first``/``cont`` = (capacity with the tail lines, capacity without)."""
    first_with, first_without = first
    cont_with, cont_without = cont
    if n_rows <= first_with:
        return (n_rows,)
    chunks = [first_without]
    remaining = n_rows - first_without
    while remaining > cont_with and cont_without > 0:
        chunks.append(cont_without)
        remaining -= cont_without
    chunks.append(max(remaining, 0))
    return tuple(chunks)


def _plan(view: IntakeView, page1: _Page1) -> PagePlan:
    tail_h = _tail_h_mm(page1.tail)
    first_avail = _CONTENT_BOTTOM_MM - page1.table_y
    cont_avail = _CONTENT_BOTTOM_MM - _SLIM_CONTENT_TOP_MM
    chunks = _split_rows(
        len(view.rows),
        (_capacity(first_avail - tail_h), _capacity(first_avail)),
        (_capacity(cont_avail - tail_h), _capacity(cont_avail)),
    )
    n_detail = -(-len(view.rows) // _DETAIL_PER_PAGE)
    return PagePlan(chunks, n_detail, len(chunks) + n_detail + 1)


def plan_pages(view: IntakeView) -> PagePlan:
    """Pages the sheet will have (1 summary [+ continuation] + ceil(rows/3) detail + 1 conformity). Pure."""
    pdf = layout.new_pdf(view.title)
    return _plan(view, _page1_layout(pdf, view))


# ---- images ----------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class _Encoded:
    data: bytes
    size_px: tuple[int, int]


def _decode_image(data: bytes) -> Image.Image | None:
    """Defensive decode: size caps, Pillow verify, EXIF transpose, RGB, downscaled; ``None`` for anything bad."""
    if not data or len(data) > MAX_IMAGE_BYTES:
        return None
    try:
        with Image.open(io.BytesIO(data)) as probe:
            if probe.width * probe.height > MAX_IMAGE_PIXELS:
                logger.warning("intake image skipped: too many pixels")
                return None
            probe.verify()
        with Image.open(io.BytesIO(data)) as img:
            img.load()
            rgb = ImageOps.exif_transpose(img).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        logger.warning("intake image skipped: unreadable")
        return None
    if rgb.width < 1 or rgb.height < 1:
        return None
    rgb.thumbnail((WORKING_LONG_EDGE_PX, WORKING_LONG_EDGE_PX))
    return rgb


def _encode(img: Image.Image, long_edge_px: int) -> _Encoded:
    small = img.copy()
    small.thumbnail((long_edge_px, long_edge_px))
    out = io.BytesIO()
    small.save(out, format="JPEG", quality=JPEG_QUALITY)
    return _Encoded(out.getvalue(), small.size)


def _square_crop(img: Image.Image, bbox: BBox) -> Image.Image:
    """Square crop centred on the bbox (same rule as the engine's crops), white padding past the frame edge."""
    x0, y0, side = crop_box(bbox, img.width, img.height)
    canvas = Image.new("RGB", (side, side), _WHITE_RGB)
    src = (max(x0, 0), max(y0, 0), min(x0 + side, img.width), min(y0 + side, img.height))
    if src[2] > src[0] and src[3] > src[1]:
        canvas.paste(img.crop(src), (src[0] - x0, src[1] - y0))
    return canvas


class _ImageStore:
    """Fetches and decodes refs once per render; every failure becomes ``None`` (placeholder)."""

    def __init__(self, source: ImageSource) -> None:
        self._source = source
        self._cache: dict[str, Image.Image | None] = {}

    def image(self, ref: str | None) -> Image.Image | None:
        if ref is None:
            return None
        if ref not in self._cache:
            try:
                data = self._source(ref)
            except (OSError, ValueError, KeyError):
                logger.warning("intake image source failed")
                data = None
            self._cache[ref] = _decode_image(data) if data else None
        return self._cache[ref]

    def overview(self, row: IntakeRow, long_edge_px: int = OVERVIEW_LONG_EDGE_PX) -> _Encoded | None:
        img = self.image(row.overview_ref)
        return _encode(img, long_edge_px) if img is not None else None

    def crop(self, row: IntakeRow) -> _Encoded | None:
        ready = self.image(row.crop_ref)
        if ready is not None:
            return _encode(ready, CROP_LONG_EDGE_PX)
        frame = self.image(row.overview_ref)
        if frame is None or row.bbox is None:
            return None
        return _encode(_square_crop(frame, row.bbox), CROP_LONG_EDGE_PX)


def _signature_image(png: bytes | None) -> _Encoded | None:
    """Validate and flatten the signature PNG; ``None`` when absent or not a sane PNG."""
    if png is None or not png.startswith(_PNG_MAGIC):
        return None
    try:
        with Image.open(io.BytesIO(png)) as probe:
            if probe.width * probe.height > SIGNATURE_MAX_PIXELS:
                return None
            probe.verify()
        with Image.open(io.BytesIO(png)) as img:
            rgba = img.convert("RGBA")
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        logger.warning("signature image skipped: unreadable")
        return None
    flat = Image.new("RGB", rgba.size, _WHITE_RGB)
    flat.paste(rgba, mask=rgba.getchannel("A"))
    out = io.BytesIO()
    flat.save(out, format="PNG")
    return _Encoded(out.getvalue(), flat.size)


# ---- common page parts -----------------------------------------------------------------------------------
def _begin_page(pdf: FPDF, view: IntakeView, *, first: bool) -> None:
    if not first:
        pdf.add_page()
    if view.is_mock and view.mock_banner:
        layout.draw_watermark(pdf, layout.watermark_label(view.mock_banner))


def _draw_slim_header(pdf: FPDF, view: IntakeView, subtitle: str) -> float:
    right_w = 70.0
    left_w = layout.CONTENT_W_MM - right_w - 3
    layout.put_text(
        pdf, layout.MARGIN_MM, layout.MARGIN_MM, view.workshop_name, size_pt=11, width_mm=left_w, bold=True
    )
    layout.put_text(
        pdf,
        layout.MARGIN_MM,
        layout.MARGIN_MM + 5.2,
        subtitle,
        size_pt=9,
        width_mm=left_w,
        color=layout.MUTED,
    )
    if view.plate:
        layout.put_text(
            pdf,
            layout.MARGIN_MM + layout.CONTENT_W_MM - right_w,
            layout.MARGIN_MM,
            f"{ti('plate')}: {view.plate}",
            size_pt=9,
            width_mm=right_w,
            align="R",
        )
    layout.draw_rule(pdf, 22.0)
    return _SLIM_CONTENT_TOP_MM


def _draw_footer(pdf: FPDF, view: IntakeView, page_no: int, total: int) -> None:
    layout.draw_rule(pdf, _FOOTER_TOP_MM)
    layout.paragraph(
        pdf,
        layout.MARGIN_MM,
        _FOOTER_TOP_MM + 1,
        layout.CONTENT_W_MM,
        view.footer,
        size_pt=7,
        max_lines=2,
        color=layout.MUTED,
    )
    meta_y = layout.PAGE_H_MM - layout.MARGIN_MM - layout.line_height_mm(7.5)
    layout.put_text(
        pdf,
        layout.MARGIN_MM,
        meta_y,
        f"{view.workshop_name} · {view.date_text}",
        size_pt=7.5,
        width_mm=layout.CONTENT_W_MM - 40,
        color=layout.MUTED,
    )
    layout.put_text(
        pdf,
        layout.MARGIN_MM + layout.CONTENT_W_MM - 40,
        meta_y,
        ti("page", n=page_no, total=total),
        size_pt=7.5,
        width_mm=40,
        color=layout.MUTED,
        align="R",
    )


# ---- page 1 ----------------------------------------------------------------------------------------------
def _draw_info_grid(pdf: FPDF, view: IntakeView, y_mm: float) -> None:
    col_w = layout.CONTENT_W_MM / 2
    for index, field in enumerate(view.fields[:8]):
        x = layout.MARGIN_MM + (index % 2) * col_w
        y = y_mm + (index // 2) * _GRID_ROW_H_MM
        layout.put_text(pdf, x, y, field.label, size_pt=8, width_mm=col_w - 4, color=layout.MUTED)
        value_y = y + layout.line_height_mm(8)
        if field.value:
            layout.put_text(pdf, x, value_y, field.value, size_pt=10, width_mm=col_w - 4, bold=True)
        elif field.label in _BLANK_FIELDS:
            pdf.set_draw_color(*layout.MUTED)  # blank line to fill by hand
            pdf.set_line_width(0.2)
            pdf.line(x, value_y + 4.2, x + col_w - 6, value_y + 4.2)
        else:
            layout.put_text(pdf, x, value_y, _NO_VALUE, size_pt=10, width_mm=col_w - 4, color=layout.MUTED)


def _pin_positions(pins: list[Pin]) -> list[tuple[Pin, float, float]]:
    """Pins in diagram mm, re-spread for the narrow body (the view's spread assumes a 74 x 51 mm box)."""
    if not pins:
        return []
    body_w = layout.car_body_point(1.0, 0.0)[0] - layout.car_body_point(0.0, 0.0)[0]
    body_h = layout.car_body_point(0.0, 1.0)[1] - layout.car_body_point(0.0, 0.0)[1]
    spread = spread_pins([(p.x, p.y) for p in pins], _PIN_SEP_MM / body_w, _PIN_SEP_MM / body_h)
    out: list[tuple[Pin, float, float]] = []
    for pin, (fx, fy) in zip(pins, spread, strict=True):
        px, py = layout.car_body_point(fx, fy)
        out.append((pin, px, py))
    return out


def _draw_visual(pdf: FPDF, view: IntakeView, y_mm: float, images: _ImageStore) -> None:
    x = layout.MARGIN_MM
    layout.draw_car_diagram(pdf, x, y_mm, [])
    layout.draw_car_labels(
        pdf,
        x,
        y_mm,
        front=ti("diagram_front"),
        rear=ti("diagram_rear"),
        left=ti("diagram_left"),
        right=ti("diagram_right"),
    )
    for pin, px, py in _pin_positions(view.pins):
        layout.draw_pin(pdf, x + px, y_mm + py, pin.number, pin.status is RowStatus.CONFIRMED)
    legend_y = y_mm + layout.CAR_H_MM + 1.5
    for index, (key, solid) in enumerate((("legend_confirmed", True), ("legend_pending", False))):
        lx = x + index * 28
        layout.draw_pin(pdf, lx + 1.8, legend_y + 1.8, None, solid, diameter_mm=_STATUS_MARKER_MM)
        layout.put_text(pdf, lx + 4.5, legend_y, ti(key), size_pt=7, width_mm=34, color=layout.MUTED)
    hero_x = x + layout.CAR_W_MM + 4
    hero = None
    if view.hero_ref:
        frame = images.image(view.hero_ref)
        hero = _encode(frame, OVERVIEW_LONG_EDGE_PX) if frame is not None else None
    layout.fit_image_box(
        pdf,
        hero.data if hero else None,
        hero.size_px if hero else None,
        hero_x,
        y_mm,
        _HERO_W_MM,
        _HERO_H_MM,
        placeholder=ti("img_missing"),
    )
    layout.put_text(
        pdf,
        hero_x,
        y_mm + _HERO_H_MM + 0.8,
        ti("hero_caption"),
        size_pt=7.5,
        width_mm=_HERO_W_MM,
        color=layout.MUTED,
    )


def _draw_rows_table(pdf: FPDF, y_mm: float, rows: list[IntakeRow]) -> float:
    pdf.set_fill_color(240, 240, 240)
    pdf.rect(layout.MARGIN_MM, y_mm, sum(_TABLE_WIDTHS_MM), _TABLE_HEAD_H_MM, style="F")
    heads = (ti("col_number"), ti("col_zone"), ti("col_damage"), ti("col_status"))
    x = layout.MARGIN_MM
    head_y = y_mm + (_TABLE_HEAD_H_MM - layout.line_height_mm(_TABLE_PT)) / 2
    for width, label in zip(_TABLE_WIDTHS_MM, heads, strict=True):
        layout.put_text(pdf, x + 1, head_y, label, size_pt=_TABLE_PT, width_mm=width - 2, bold=True)
        x += width
    y = y_mm + _TABLE_HEAD_H_MM
    text_y_off = (_ROW_H_MM - layout.line_height_mm(_TABLE_PT)) / 2
    for row in rows:
        x = layout.MARGIN_MM
        w_num, w_zone, w_dmg, w_status = _TABLE_WIDTHS_MM
        layout.put_text(
            pdf, x + 1, y + text_y_off, str(row.number), size_pt=_TABLE_PT, width_mm=w_num - 2, bold=True
        )
        layout.put_text(
            pdf, x + w_num + 1, y + text_y_off, row.zone_text, size_pt=_TABLE_PT, width_mm=w_zone - 2
        )
        layout.put_text(
            pdf,
            x + w_num + w_zone + 1,
            y + text_y_off,
            row.damage_text,
            size_pt=_TABLE_PT,
            width_mm=w_dmg - 2,
        )
        sx = x + w_num + w_zone + w_dmg
        solid = row.status is RowStatus.CONFIRMED
        layout.draw_pin(pdf, sx + 3.2, y + _ROW_H_MM / 2, None, solid, diameter_mm=_STATUS_MARKER_MM)
        layout.put_text(
            pdf,
            sx + 6.5,
            y + text_y_off,
            row.status_label,
            size_pt=_TABLE_PT,
            width_mm=w_status - 7.5,
            bold=True,
        )
        y += _ROW_H_MM
        layout.draw_rule(pdf, y)
    return y


def _draw_tail(pdf: FPDF, y_mm: float, lines: list[tuple[str, bool, Rgb]]) -> float:
    y = y_mm + 1.0
    for text, bold, colour in lines:
        y = layout.put_text(
            pdf,
            layout.MARGIN_MM,
            y,
            text,
            size_pt=_TAIL_PT,
            width_mm=layout.CONTENT_W_MM,
            bold=bold,
            color=colour,
        )
    return y


def _right_lines(view: IntakeView) -> list[str]:
    lines = [f"{ti('plate')}: {view.plate}"] if view.plate else []
    lines.append(f"{ti('date')}: {view.date_text}")
    return lines


def _draw_summary_page1(
    pdf: FPDF,
    view: IntakeView,
    page1: _Page1,
    rows: list[IntakeRow],
    branding: ReportBranding,
    images: _ImageStore,
    *,
    tail: bool,
) -> None:
    layout.draw_header(
        pdf,
        y_mm=layout.MARGIN_MM,
        workshop_name=view.workshop_name,
        title=view.title,
        logo=layout.load_logo(branding.logo_path),
        right_lines=_right_lines(view),
    )
    if page1.banner_y is not None and view.mock_banner:
        layout.draw_banner(pdf, page1.banner_y, view.mock_banner)
    _draw_info_grid(pdf, view, page1.grid_y)
    y = layout.put_text(
        pdf,
        layout.MARGIN_MM,
        page1.summary_y,
        ti("sec_summary").upper(),
        size_pt=10,
        width_mm=layout.CONTENT_W_MM,
        bold=True,
    )
    for text, bold in page1.summary_lines:
        y = layout.put_text(
            pdf, layout.MARGIN_MM, y, text, size_pt=_TEXT_PT, width_mm=layout.CONTENT_W_MM, bold=bold
        )
    _draw_visual(pdf, view, page1.visual_y, images)
    y = _draw_rows_table(pdf, page1.table_y, rows)
    if tail:
        _draw_tail(pdf, y, page1.tail)


def _draw_summary_continuation(
    pdf: FPDF, view: IntakeView, rows: list[IntakeRow], tail_lines: list[tuple[str, bool, Rgb]] | None
) -> None:
    top = _draw_slim_header(pdf, view, ti("sec_summary") + _CONTINUATION_SUFFIX)
    y = _draw_rows_table(pdf, top, rows)
    if tail_lines:
        _draw_tail(pdf, y, tail_lines)


# ---- detail pages ----------------------------------------------------------------------------------------
def _ring_radius_mm(bbox: BBox, rect: tuple[float, float, float, float]) -> float:
    _, _, w, h = rect
    radius = max(bbox.w * w, bbox.h * h) / 2 * _RING_PAD
    return min(max(radius, _RING_MIN_MM), _RING_MAX_MM)


def _draw_image_pair(pdf: FPDF, row: IntakeRow, x_mm: float, y_mm: float, images: _ImageStore) -> None:
    over, crop = images.overview(row), images.crop(row)
    spots = (
        (x_mm, over, ti("img_overview"), True),
        (x_mm + _IMG_W_MM + 4, crop, ti("img_crop"), False),
    )
    for left, enc, caption, is_overview in spots:
        rect = layout.fit_image_box(
            pdf,
            enc.data if enc else None,
            enc.size_px if enc else None,
            left,
            y_mm,
            _IMG_W_MM,
            _IMG_H_MM,
            placeholder=ti("img_missing"),
        )
        if enc is not None and row.bbox is not None:
            if is_overview:
                cx = rect[0] + (row.bbox.x + row.bbox.w / 2) * rect[2]
                cy = rect[1] + (row.bbox.y + row.bbox.h / 2) * rect[3]
                radius = _ring_radius_mm(row.bbox, rect)
            else:
                cx, cy, radius = rect[0] + rect[2] / 2, rect[1] + rect[3] / 2, rect[2] * _CROP_RING_SHARE
            layout.draw_ring(pdf, cx, cy, radius, row.number, bounds_mm=(left, y_mm, _IMG_W_MM, _IMG_H_MM))
        layout.put_text(
            pdf, left, y_mm + _IMG_H_MM + 0.6, caption, size_pt=7.5, width_mm=_IMG_W_MM, color=layout.MUTED
        )
        if enc is not None and row.bbox is None and is_overview:
            layout.put_text(
                pdf,
                left,
                y_mm + _IMG_H_MM + 0.6 + layout.line_height_mm(7.5),
                ti("img_no_box"),
                size_pt=7.5,
                width_mm=_IMG_W_MM,
                color=layout.MUTED,
            )


def _draw_detail_text(pdf: FPDF, row: IntakeRow, x_mm: float, y_mm: float, width_mm: float) -> None:
    y = layout.put_text(pdf, x_mm, y_mm, ti("description") + ":", size_pt=8.5, width_mm=width_mm, bold=True)
    y = layout.paragraph(pdf, x_mm, y, width_mm, row.description or _NO_VALUE, size_pt=_TEXT_PT, max_lines=5)
    y += 1.5
    facts = [
        f"{ti('severity_label')}: {row.severity_text}" if row.severity_text else None,
        f"{ti('reliability_label')}: {row.reliability_text}"
        if not row.reliability_text.endswith("recepción")
        else row.reliability_text,
        row.seen_text,
    ]
    for text in (f for f in facts if f):
        y = layout.paragraph(pdf, x_mm, y, width_mm, text, size_pt=_TEXT_PT, max_lines=2)
    y = layout.paragraph(
        pdf,
        x_mm,
        y + 1,
        width_mm,
        ti("status_line", status=row.status_label),
        size_pt=_TEXT_PT,
        max_lines=1,
        bold=True,
    )
    if row.pending_explain:
        y = layout.paragraph(
            pdf, x_mm, y + 1, width_mm, row.pending_explain, size_pt=8.5, max_lines=2, color=layout.MUTED
        )
    if row.review_note:
        layout.paragraph(
            pdf, x_mm, y + 1, width_mm, row.review_note, size_pt=8.5, max_lines=3, color=layout.MUTED
        )


def _draw_detail_block(pdf: FPDF, row: IntakeRow, y_mm: float, images: _ImageStore) -> None:
    x, w = layout.MARGIN_MM, layout.CONTENT_W_MM
    pdf.set_draw_color(*layout.RULE)
    pdf.set_line_width(0.3)
    pdf.rect(x, y_mm + 1, w, _BLOCK_H_MM - 3, style="D")
    solid = row.status is RowStatus.CONFIRMED
    layout.draw_pin(pdf, x + 6, y_mm + 6.2, row.number, solid)
    status_w = 62.0
    layout.put_text(
        pdf,
        x + 11.5,
        y_mm + 3.6,
        f"{row.zone_text} — {row.damage_text}",
        size_pt=10.5,
        width_mm=w - 11.5 - status_w - 4,
        bold=True,
    )
    sx = x + w - status_w - 2
    layout.draw_pin(pdf, sx + 1.8, y_mm + 6.2, None, solid, diameter_mm=_STATUS_MARKER_MM)
    layout.put_text(pdf, sx + 5, y_mm + 4.4, row.status_label, size_pt=9, width_mm=status_w - 4, bold=True)
    _draw_image_pair(pdf, row, x + 3, y_mm + 11.5, images)
    text_x = x + 3 + 2 * _IMG_W_MM + 8
    _draw_detail_text(pdf, row, text_x, y_mm + 11.5, x + w - text_x - 3)


# ---- conformity page -------------------------------------------------------------------------------------
def _draw_tick(pdf: FPDF, y_mm: float, text: str, checked: bool) -> float:
    layout.draw_checkbox(pdf, layout.MARGIN_MM, y_mm, 4.5, checked)
    end = layout.paragraph(
        pdf, layout.MARGIN_MM + 7, y_mm, layout.CONTENT_W_MM - 7, text, size_pt=_TEXT_PT, max_lines=2
    )
    return max(end, y_mm + 4.5) + 2.5


def _draw_observations(pdf: FPDF, y_mm: float, text: str | None) -> float:
    y = layout.put_text(
        pdf,
        layout.MARGIN_MM,
        y_mm,
        ti("observations") + ":",
        size_pt=9,
        width_mm=layout.CONTENT_W_MM,
        bold=True,
    )
    box_h = 26.0
    pdf.set_draw_color(*layout.RULE)
    pdf.set_line_width(0.3)
    pdf.rect(layout.MARGIN_MM, y + 0.5, layout.CONTENT_W_MM, box_h, style="D")
    if text:
        layout.paragraph(
            pdf, layout.MARGIN_MM + 2, y + 2, layout.CONTENT_W_MM - 4, text, size_pt=_TEXT_PT, max_lines=5
        )
    else:
        for k in (1, 2, 3):
            layout.draw_rule(pdf, y + 0.5 + k * box_h / 4)
    return y + box_h + 5


def _draw_signature_blocks(pdf: FPDF, view: IntakeView, y_mm: float, signature: _Encoded | None) -> None:
    conf = view.conformity
    left_x, left_w = layout.MARGIN_MM, 104.0
    right_x = layout.MARGIN_MM + left_w + 8
    right_w = layout.CONTENT_W_MM - left_w - 8
    layout.put_text(pdf, left_x, y_mm, ti("customer_signature"), size_pt=9, width_mm=left_w, bold=True)
    box_y, box_h = y_mm + 5, 32.0
    show_image = signature is not None and conf.state is SigState.SIGNED
    layout.fit_image_box(
        pdf,
        signature.data if show_image and signature else None,
        signature.size_px if show_image and signature else None,
        left_x,
        box_y,
        left_w,
        box_h,
        placeholder=ti("unsigned"),
        backing=layout.WHITE,
    )
    y = box_y + box_h + 1.5
    if conf.state is SigState.STALE:
        y = layout.paragraph(
            pdf,
            left_x,
            y,
            left_w,
            conf.state_text or ti("stale"),
            size_pt=8.5,
            max_lines=3,
            bold=True,
            color=layout.BANNER_RED,
        )
    name = conf.customer_name
    y = layout.put_text(
        pdf, left_x, y + 1, f"{ti('name')}: {name or '_' * 24}", size_pt=_TEXT_PT, width_mm=left_w
    )
    when = conf.signed_at_text or "_" * 16
    layout.put_text(pdf, left_x, y + 0.5, f"{ti('signed_at')}: {when}", size_pt=_TEXT_PT, width_mm=left_w)
    layout.put_text(pdf, right_x, y_mm, ti("reception"), size_pt=9, width_mm=right_w, bold=True)
    who = conf.receptionist_name or "_" * 18
    layout.put_text(pdf, right_x, box_y, f"{ti('attended_by')}: {who}", size_pt=_TEXT_PT, width_mm=right_w)
    sig_box_y = box_y + 7
    pdf.set_draw_color(*layout.RULE)
    pdf.set_line_width(0.3)
    pdf.rect(right_x, sig_box_y, right_w, 21.0, style="D")
    layout.put_text(
        pdf, right_x, sig_box_y + 21.5, ti("signature"), size_pt=8, width_mm=right_w, color=layout.MUTED
    )
    layout.put_text(
        pdf, right_x, sig_box_y + 25.5, f"{ti('date')}: {view.date_text}", size_pt=_TEXT_PT, width_mm=right_w
    )


def _draw_conformity_page(pdf: FPDF, view: IntakeView, signature: _Encoded | None) -> None:
    conf = view.conformity
    y = _draw_slim_header(pdf, view, ti("sec_conformity"))
    y = layout.put_text(
        pdf,
        layout.MARGIN_MM,
        y,
        ti("sec_conformity").upper(),
        size_pt=12,
        width_mm=layout.CONTENT_W_MM,
        bold=True,
    )
    y = layout.paragraph(
        pdf, layout.MARGIN_MM, y + 1.5, layout.CONTENT_W_MM, ti("conf_intro"), size_pt=_TEXT_PT, max_lines=3
    )
    signed = conf.state is SigState.SIGNED
    y = _draw_tick(pdf, y + 4, ti("tick_1"), signed)
    if conf.needs_pending_tick:
        y = _draw_tick(pdf, y, ti("tick_2"), signed and conf.accepted_pending)
    y = _draw_observations(pdf, y + 3, conf.observations)
    _draw_signature_blocks(pdf, view, y, signature)


# ---- entry point -----------------------------------------------------------------------------------------
def _chunks(rows: list[IntakeRow], sizes: tuple[int, ...]) -> list[list[IntakeRow]]:
    out: list[list[IntakeRow]] = []
    start = 0
    for size in sizes:
        out.append(rows[start : start + size])
        start += size
    return out


def render_intake_pdf(
    view: IntakeView,
    branding: ReportBranding | None,
    images: ImageSource,
    signature_png: bytes | None,
) -> bytes:
    """Render the sheet as a multi-page A4 PDF.

    ``images`` resolves refs to JPEG bytes (``None`` -> placeholder); ``signature_png`` is embedded only when the
    view's conformity state is signed (pass ``None`` otherwise). Deterministic; never raises for bad images.
    """
    brand = branding or ReportBranding()
    store = _ImageStore(images)
    pdf = layout.new_pdf(view.title)
    page1 = _page1_layout(pdf, view)
    plan = _plan(view, page1)
    chunks = _chunks(view.rows, plan.summary_row_chunks)
    last = len(chunks) - 1
    page_no = 1
    _begin_page(pdf, view, first=True)
    _draw_summary_page1(pdf, view, page1, chunks[0], brand, store, tail=last == 0)
    _draw_footer(pdf, view, page_no, plan.total_pages)
    for index, chunk in enumerate(chunks[1:], start=1):
        page_no += 1
        _begin_page(pdf, view, first=False)
        _draw_summary_continuation(pdf, view, chunk, page1.tail if index == last else None)
        _draw_footer(pdf, view, page_no, plan.total_pages)
    for start in range(0, len(view.rows), _DETAIL_PER_PAGE):
        page_no += 1
        _begin_page(pdf, view, first=False)
        top = _draw_slim_header(pdf, view, ti("sec_detail"))
        for offset, row in enumerate(view.rows[start : start + _DETAIL_PER_PAGE]):
            _draw_detail_block(pdf, row, top + offset * _BLOCK_H_MM, store)
        _draw_footer(pdf, view, page_no, plan.total_pages)
    page_no += 1
    _begin_page(pdf, view, first=False)
    _draw_conformity_page(pdf, view, _signature_image(signature_png))
    _draw_footer(pdf, view, page_no, plan.total_pages)
    return bytes(pdf.output())
