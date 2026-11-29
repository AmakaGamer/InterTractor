"""Reusable layout helpers for the PDF and HTML renderers (L4 customer report, L5 intake sheet later).

Everything here is presentation-only and language-free: text always arrives already localised.

PDF helpers (fpdf2, millimetres, A4 portrait, no automatic page break):
  ``new_pdf``           A4 document with the bundled DejaVu fonts embedded and deterministic metadata.
  ``wrap_text`` / ``fit_text`` / ``clamp_lines`` / ``paragraph``   text that can never overflow its box
                        (long strings are wrapped, then cut with an ellipsis).
  ``draw_header``       logo + workshop name + title + plate/date block.
  ``draw_banner`` / ``draw_watermark``   red full-width banner and diagonal light watermark.
  ``draw_badge``        traffic-light icon: colour + a distinct vector shape per state (legible in greyscale).
  ``draw_table``        fixed-row-height table whose cells wrap/clamp; cells may carry a badge.
  ``draw_legend`` / ``draw_footer``   colour legend with thresholds, footer block.
  ``draw_car_diagram``  top-down car (front at the top) with the 4 tyre badges + codes + depths; its geometry
                        (``CAR_W_MM`` x ``CAR_H_MM``, ``car_slots``, ``car_body_point``) is shared with the HTML
                        SVG (``car_svg``) and is meant to be reused for the L5 intake sheet's damage pins.
HTML helpers: ``badge_svg`` (inline SVG, no external resources), ``logo_data_uri``, ``state_hex``.
Logo: ``load_logo`` accepts only PNG/JPEG (magic bytes), caps size, re-encodes to a small PNG and returns
``None`` (with a log line that never contains the path) for anything missing or invalid.
"""

from __future__ import annotations

import base64
import io
import logging
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from fpdf import FPDF
from PIL import Image, UnidentifiedImageError

from rodi.contracts import TyrePosition
from rodi.report.viewmodel import State

logger = logging.getLogger(__name__)

# ---- page geometry (mm) -------------------------------------------------------------------------------
PAGE_W_MM = 210.0
PAGE_H_MM = 297.0
MARGIN_MM = 12.0
CONTENT_W_MM = PAGE_W_MM - 2 * MARGIN_MM
LINE_FACTOR = 1.25  # line height = font size (pt) * PT_TO_MM * LINE_FACTOR
PT_TO_MM = 25.4 / 72.0
ELLIPSIS = "…"

FONT_FAMILY = "DejaVu"
_FONT_DIR = Path(__file__).parent / "assets" / "fonts"
# Fixed so identical input gives byte-identical PDFs (the real report date is printed in the body).
_PDF_FIXED_DATE = datetime(2000, 1, 1, tzinfo=UTC)

Rgb = tuple[int, int, int]
INK: Rgb = (30, 30, 30)  # body text: contrast on white >= 15:1
MUTED: Rgb = (85, 85, 85)  # secondary text: contrast on white ~ 7.5:1
RULE: Rgb = (190, 190, 190)
WHITE: Rgb = (255, 255, 255)
WATERMARK_GREY: Rgb = (225, 225, 225)
BANNER_RED: Rgb = (183, 28, 28)  # white text on it: contrast ~ 6.5:1

# ---- traffic-light styling ----------------------------------------------------------------------------
# Fill colours chosen to differ in luminance as well as hue; each state also has its own shape.
STATE_RGB: dict[State, Rgb] = {
    State.OK: (46, 125, 50),
    State.PLAN: (249, 190, 20),
    State.CHANGE: (230, 110, 0),
    State.ILLEGAL: (183, 28, 28),
    State.UNMEASURED: (117, 117, 117),
}
_OCT = 0.29
_SHAPE_POINTS: dict[State, list[tuple[float, float]] | None] = {
    State.OK: None,  # circle
    State.PLAN: [(0.5, 0.04), (0.98, 0.94), (0.02, 0.94)],  # triangle
    State.CHANGE: [(0.5, 0.0), (1.0, 0.5), (0.5, 1.0), (0.0, 0.5)],  # diamond
    State.ILLEGAL: [  # octagon (stop sign)
        (_OCT, 0.0),
        (1 - _OCT, 0.0),
        (1.0, _OCT),
        (1.0, 1 - _OCT),
        (1 - _OCT, 1.0),
        (_OCT, 1.0),
        (0.0, 1 - _OCT),
        (0.0, _OCT),
    ],
    State.UNMEASURED: [
        (0.25, 0.04),
        (0.75, 0.04),
        (1.0, 0.5),
        (0.75, 0.96),
        (0.25, 0.96),
        (0.0, 0.5),
    ],  # hexagon
}


def state_hex(state: State) -> str:
    """CSS hex colour of a state."""
    r, g, b = STATE_RGB[state]
    return f"#{r:02x}{g:02x}{b:02x}"


def state_tint(state: State, amount: float = 0.88) -> Rgb:
    """Very light tint of the state colour (box backgrounds); ``amount`` = share of white."""
    r, g, b = STATE_RGB[state]
    return (
        round(r + (255 - r) * amount),
        round(g + (255 - g) * amount),
        round(b + (255 - b) * amount),
    )


# ---- text sanitising ----------------------------------------------------------------------------------
def clean_text(text: str) -> str:
    """Collapse whitespace and drop control/format characters (no glyph in the font, can break layout)."""
    kept = "".join(
        " " if ch.isspace() else ch for ch in text if unicodedata.category(ch)[0] != "C" or ch.isspace()
    )
    return " ".join(kept.split())


# ---- logo ---------------------------------------------------------------------------------------------
LOGO_MAX_BYTES = 2 * 1024 * 1024  # input file cap
LOGO_MAX_PIXELS = 16_000_000  # decompression-bomb guard
LOGO_MAX_SIDE_PX = 600  # embedded size; plenty for a 30 mm logo at 300 dpi
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"


@dataclass(frozen=True)
class LoadedLogo:
    """A validated logo, re-encoded as PNG (metadata stripped)."""

    png_bytes: bytes
    width_px: int
    height_px: int


def _skip(reason: str) -> None:
    logger.warning("report logo skipped: %s", reason)  # never log the path (may contain a user name)


def load_logo(path: Path | None) -> LoadedLogo | None:
    """Read and validate a PNG/JPEG logo; ``None`` when unset, unreadable, too big or not a real image."""
    if path is None:
        return None
    try:
        if not path.is_file() or path.stat().st_size > LOGO_MAX_BYTES:
            _skip("missing or larger than the size cap")
            return None
        with path.open("rb") as handle:
            data = handle.read(LOGO_MAX_BYTES + 1)
    except OSError:
        _skip("unreadable")
        return None
    if not (data.startswith(_PNG_MAGIC) or data.startswith(_JPEG_MAGIC)):
        _skip("not a PNG or JPEG (magic bytes)")
        return None
    return _reencode_logo(data)


def _reencode_logo(data: bytes) -> LoadedLogo | None:
    try:
        with Image.open(io.BytesIO(data)) as probe:
            if probe.width * probe.height > LOGO_MAX_PIXELS:
                _skip("too many pixels")
                return None
            probe.load()
            image = probe.convert("RGBA")
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        _skip("corrupt image")
        return None
    image.thumbnail((LOGO_MAX_SIDE_PX, LOGO_MAX_SIDE_PX))
    flat = Image.new("RGB", image.size, WHITE)
    flat.paste(image, mask=image.getchannel("A"))  # avoids alpha handling differences between viewers
    out = io.BytesIO()
    flat.save(out, format="PNG")
    return LoadedLogo(out.getvalue(), flat.width, flat.height)


def logo_data_uri(logo: LoadedLogo) -> str:
    """``data:`` URI for HTML (no external resource)."""
    return "data:image/png;base64," + base64.b64encode(logo.png_bytes).decode("ascii")


# ---- HTML helper --------------------------------------------------------------------------------------
def badge_shape(state: State) -> str:
    """SVG elements (100 x 100 box) of a state's badge: colour + its own shape."""
    fill = state_hex(state)
    points = _SHAPE_POINTS[state]
    if points is None:
        return f'<circle cx="50" cy="50" r="48" fill="{fill}" stroke="#1e1e1e" stroke-width="4"/>'
    pts = " ".join(f"{x * 100:.1f},{y * 100:.1f}" for x, y in points)
    return (
        f'<polygon points="{pts}" fill="{fill}" stroke="#1e1e1e" stroke-width="4" stroke-linejoin="round"/>'
    )


def badge_svg(state: State, size_px: int = 22) -> str:
    """Inline SVG badge for a state (decorative: the word always sits next to it, hence aria-hidden)."""
    return (
        f'<svg class="badge badge-{state.value}" width="{size_px}" height="{size_px}" viewBox="0 0 100 100" '
        f'aria-hidden="true" focusable="false">{badge_shape(state)}</svg>'
    )


# ---- PDF primitives -----------------------------------------------------------------------------------
def new_pdf(title: str) -> FPDF:
    """A4 portrait page with DejaVu embedded, no auto page break and fixed metadata (no plate, no date)."""
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=False)
    pdf.set_margins(MARGIN_MM, MARGIN_MM, MARGIN_MM)
    pdf.add_font(FONT_FAMILY, "", str(_FONT_DIR / "DejaVuSans.ttf"))
    pdf.add_font(FONT_FAMILY, "B", str(_FONT_DIR / "DejaVuSans-Bold.ttf"))
    pdf.set_title(clean_text(title))
    pdf.set_producer("Rodi Vision")
    pdf.set_creation_date(_PDF_FIXED_DATE)
    pdf.add_page()
    return pdf


def use_font(pdf: FPDF, size_pt: float, bold: bool = False) -> None:
    pdf.set_font(FONT_FAMILY, "B" if bold else "", size_pt)


def join_sentences(sentences: Sequence[str]) -> str:
    """Join sentences into one paragraph, each ending with exactly one full stop."""
    return " ".join(f"{clean_text(x).rstrip('.')}." for x in sentences if clean_text(x))


def watermark_label(banner: str) -> str:
    """Short watermark text from the mock banner ("DATOS DE PRUEBA - no válido..." -> "DATOS DE PRUEBA")."""
    return banner.split(" - ")[0].strip()


def line_height_mm(size_pt: float) -> float:
    """Line height in mm for a font size in points."""
    return size_pt * PT_TO_MM * LINE_FACTOR


def fit_text(pdf: FPDF, text: str, width_mm: float) -> str:
    """Cut ``text`` with an ellipsis so it fits ``width_mm`` in the current font."""
    text = clean_text(text)
    if pdf.get_string_width(text) <= width_mm:
        return text
    cut = text
    while cut and pdf.get_string_width(cut + ELLIPSIS) > width_mm:
        cut = cut[:-1]
    return cut.rstrip() + ELLIPSIS


def wrap_text(pdf: FPDF, text: str, width_mm: float) -> list[str]:
    """Greedy word wrap in the current font; words wider than the box are broken by characters."""
    lines: list[str] = []
    current = ""
    for word in clean_text(text).split():
        while pdf.get_string_width(word) > width_mm and len(word) > 1:
            head = word
            while len(head) > 1 and pdf.get_string_width(head) > width_mm:
                head = head[:-1]
            if current:
                lines.append(current)
                current = ""
            lines.append(head)
            word = word[len(head) :]
        candidate = f"{current} {word}".strip()
        if current and pdf.get_string_width(candidate) > width_mm:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def clamp_lines(pdf: FPDF, lines: list[str], max_lines: int, width_mm: float) -> list[str]:
    """Keep at most ``max_lines`` lines; the last kept line ends with an ellipsis when something was dropped."""
    if max_lines <= 0:
        return []
    if len(lines) <= max_lines:
        return lines
    kept = lines[:max_lines]
    kept[-1] = fit_text(pdf, kept[-1].rstrip() + ELLIPSIS, width_mm)
    return kept


def put_text(
    pdf: FPDF,
    x_mm: float,
    y_mm: float,
    text: str,
    *,
    size_pt: float,
    width_mm: float,
    bold: bool = False,
    color: Rgb = INK,
    align: str = "L",
) -> float:
    """One line of text, ellipsised to ``width_mm``; returns the y below it."""
    use_font(pdf, size_pt, bold)
    pdf.set_text_color(*color)
    height = line_height_mm(size_pt)
    pdf.set_xy(x_mm, y_mm)
    pdf.cell(width_mm, height, fit_text(pdf, text, width_mm), align=align)
    return y_mm + height


def paragraph(
    pdf: FPDF,
    x_mm: float,
    y_mm: float,
    width_mm: float,
    text: str,
    *,
    size_pt: float,
    max_lines: int,
    bold: bool = False,
    color: Rgb = INK,
) -> float:
    """Wrapped text clamped to ``max_lines``; returns the y below the last drawn line."""
    use_font(pdf, size_pt, bold)
    lines = clamp_lines(pdf, wrap_text(pdf, text, width_mm), max_lines, width_mm)
    y = y_mm
    for line in lines:
        y = put_text(pdf, x_mm, y, line, size_pt=size_pt, width_mm=width_mm, bold=bold, color=color)
    return y


def draw_badge(pdf: FPDF, state: State, x_mm: float, y_mm: float, size_mm: float) -> None:
    """Traffic-light icon: state colour + its own shape (circle/triangle/diamond/octagon/hexagon)."""
    pdf.set_fill_color(*STATE_RGB[state])
    pdf.set_draw_color(*INK)
    pdf.set_line_width(0.3)
    points = _SHAPE_POINTS[state]
    if points is None:
        pdf.ellipse(x_mm, y_mm, size_mm, size_mm, style="DF")
    else:
        pdf.polygon([(x_mm + px * size_mm, y_mm + py * size_mm) for px, py in points], style="DF")


def draw_rule(pdf: FPDF, y_mm: float, color: Rgb = RULE) -> None:
    """Thin horizontal rule across the content width."""
    pdf.set_draw_color(*color)
    pdf.set_line_width(0.2)
    pdf.line(MARGIN_MM, y_mm, MARGIN_MM + CONTENT_W_MM, y_mm)


HEADER_H_MM = 24.0
_LOGO_BOX_W_MM = 34.0
_LOGO_BOX_H_MM = 18.0
_HEADER_RIGHT_W_MM = 62.0


def draw_header(
    pdf: FPDF,
    *,
    y_mm: float,
    workshop_name: str,
    title: str,
    logo: LoadedLogo | None,
    right_lines: Sequence[str],
) -> float:
    """Logo (optional), workshop name + title on the left, ``right_lines`` (plate/date) right-aligned."""
    text_x = MARGIN_MM
    if logo is not None:
        pdf.image(
            io.BytesIO(logo.png_bytes),
            x=MARGIN_MM,
            y=y_mm,
            w=_LOGO_BOX_W_MM,
            h=_LOGO_BOX_H_MM,
            keep_aspect_ratio=True,
        )
        text_x += _LOGO_BOX_W_MM + 4
    right_x = MARGIN_MM + CONTENT_W_MM - _HEADER_RIGHT_W_MM
    left_w = right_x - text_x - 3
    y = put_text(pdf, text_x, y_mm, workshop_name, size_pt=15, width_mm=left_w, bold=True)
    put_text(pdf, text_x, y + 1, title, size_pt=11, width_mm=left_w, color=MUTED)
    ry = y_mm
    for line in right_lines[:3]:
        ry = put_text(pdf, right_x, ry, line, size_pt=9, width_mm=_HEADER_RIGHT_W_MM, align="R")
    draw_rule(pdf, y_mm + HEADER_H_MM - 2)
    return y_mm + HEADER_H_MM


BANNER_H_MM = 8.0


def draw_banner(pdf: FPDF, y_mm: float, text: str) -> float:
    """Full-width red banner with white bold text; returns the y below it (with a small gap)."""
    pdf.set_fill_color(*BANNER_RED)
    pdf.rect(MARGIN_MM, y_mm, CONTENT_W_MM, BANNER_H_MM, style="F")
    put_text(
        pdf,
        MARGIN_MM + 2,
        y_mm + 1.4,
        text,
        size_pt=10,
        width_mm=CONTENT_W_MM - 4,
        bold=True,
        color=WHITE,
        align="C",
    )
    return y_mm + BANNER_H_MM + 2


def draw_watermark(pdf: FPDF, text: str, *, size_pt: float = 58, angle_deg: float = 45) -> None:
    """Diagonal light-grey text centred on the page. Call it first so the content stays on top."""
    use_font(pdf, size_pt, bold=True)
    label = clean_text(text)
    width = pdf.get_string_width(label)
    cx, cy = PAGE_W_MM / 2, PAGE_H_MM / 2
    pdf.set_text_color(*WATERMARK_GREY)
    with pdf.rotation(angle_deg, cx, cy):
        pdf.text(cx - width / 2, cy + size_pt * PT_TO_MM * 0.35, label)


@dataclass(frozen=True)
class Cell:
    """One table cell: wrapped text (max ``max_lines``) with an optional leading badge."""

    text: str
    bold: bool = False
    badge: State | None = None
    color: Rgb = INK


def draw_table(
    pdf: FPDF,
    *,
    y_mm: float,
    widths_mm: Sequence[float],
    header: Sequence[str],
    rows: Sequence[Sequence[Cell]],
    row_h_mm: float,
    size_pt: float = 8,
    header_h_mm: float = 7.0,
    badge_mm: float = 5.0,
) -> float:
    """Fixed-height-row table; every cell wraps and clamps and its text block is vertically centred in the row.

    Returns the y below the table.
    """
    line_h = line_height_mm(size_pt)
    pdf.set_fill_color(240, 240, 240)
    pdf.rect(MARGIN_MM, y_mm, sum(widths_mm), header_h_mm, style="F")
    x = MARGIN_MM
    head_y = y_mm + (header_h_mm - line_h) / 2
    for width, label in zip(widths_mm, header, strict=False):
        put_text(pdf, x + 1, head_y, label, size_pt=size_pt, width_mm=width - 2, bold=True)
        x += width
    y = y_mm + header_h_mm
    max_lines = max(1, int((row_h_mm - 1.5) / line_h))
    for row in rows:
        x = MARGIN_MM
        for width, cell in zip(widths_mm, row, strict=False):
            text_x, text_w = x + 1, width - 2
            if cell.badge is not None:
                draw_badge(pdf, cell.badge, x + 1, y + (row_h_mm - badge_mm) / 2, badge_mm)
                text_x, text_w = x + badge_mm + 2.5, width - badge_mm - 3.5
            use_font(pdf, size_pt, cell.bold)
            lines = clamp_lines(pdf, wrap_text(pdf, cell.text, text_w), max_lines, text_w)
            top = y + (row_h_mm - len(lines) * line_h) / 2
            for index, line in enumerate(lines):
                put_text(
                    pdf,
                    text_x,
                    top + index * line_h,
                    line,
                    size_pt=size_pt,
                    width_mm=text_w,
                    bold=cell.bold,
                    color=cell.color,
                )
            x += width
        y += row_h_mm
        draw_rule(pdf, y)
    return y


# ---- top-down car diagram (shared geometry for PDF and HTML SVG) ----------------------------------------
CAR_W_MM = 74.0
CAR_H_MM = 51.0
_BODY = (26.0, 3.0, 22.0, 45.0)  # x, y, w, h of the body outline inside the diagram box
_TYRE_W_MM, _TYRE_H_MM, _TYRE_OVERLAP_MM = 4.0, 11.0, 1.5
_CAR_BADGE_MM = 6.5
_CAR_TEXT_W_MM = 13.0
_TYRE_TOP_MM = {"F": 9.0, "R": 32.0}
_BODY_FILL: Rgb = (245, 245, 245)
_GLASS_FILL: Rgb = (214, 214, 214)
_TYRE_FILL: Rgb = (60, 60, 60)
_Point = tuple[float, float]


@dataclass(frozen=True)
class CarTyreMark:
    """What to print at one tyre position of the diagram (all text already localised)."""

    position: TyrePosition
    state: State
    code: str  # short position code ("DI", "TD", ...)
    depth_text: str  # "4,8 mm" or "—"


@dataclass(frozen=True)
class TyreSlot:
    """Geometry (mm, relative to the diagram's top-left) of one tyre, its badge and its text column."""

    tyre: tuple[float, float, float, float]
    badge: _Point
    text_x: float
    right_side: bool
    centre_y: float


def car_slots() -> dict[TyrePosition, TyreSlot]:
    """Slots of the four standard positions; front is the top of the diagram, left the viewer's left."""
    body_x, _, body_w, _ = _BODY
    left_x = body_x - _TYRE_W_MM + _TYRE_OVERLAP_MM
    right_x = body_x + body_w - _TYRE_OVERLAP_MM
    slots: dict[TyrePosition, TyreSlot] = {}
    axles = (("F", TyrePosition.FL, TyrePosition.FR), ("R", TyrePosition.RL, TyrePosition.RR))
    for axle, left, right in axles:
        top = _TYRE_TOP_MM[axle]
        centre_y = top + _TYRE_H_MM / 2
        badge_y = centre_y - _CAR_BADGE_MM / 2
        left_badge_x = left_x - 1.5 - _CAR_BADGE_MM
        right_badge_x = right_x + _TYRE_W_MM + 1.5
        slots[left] = TyreSlot(
            (left_x, top, _TYRE_W_MM, _TYRE_H_MM),
            (left_badge_x, badge_y),
            left_badge_x - 1.0 - _CAR_TEXT_W_MM,
            False,
            centre_y,
        )
        slots[right] = TyreSlot(
            (right_x, top, _TYRE_W_MM, _TYRE_H_MM),
            (right_badge_x, badge_y),
            right_badge_x + _CAR_BADGE_MM + 1.0,
            True,
            centre_y,
        )
    return slots


def car_body_point(fx: float, fy: float) -> _Point:
    """Diagram point (mm) for a body-relative position: ``fx`` 0 = left .. 1 = right, ``fy`` 0 = front .. 1 = rear.

    Intended for the L5 intake sheet (numbered damage pins); values are clamped to the body outline.
    """
    x, y, w, h = _BODY
    return x + min(max(fx, 0.0), 1.0) * w, y + min(max(fy, 0.0), 1.0) * h


def _glass_polygons() -> list[list[_Point]]:
    """Windscreen (near the front) and rear window as trapezoids, in diagram mm."""
    return [
        [
            car_body_point(0.12, 0.26),
            car_body_point(0.88, 0.26),
            car_body_point(0.98, 0.42),
            car_body_point(0.02, 0.42),
        ],
        [
            car_body_point(0.1, 0.78),
            car_body_point(0.9, 0.78),
            car_body_point(0.82, 0.9),
            car_body_point(0.18, 0.9),
        ],
    ]


def draw_car_diagram(pdf: FPDF, x_mm: float, y_mm: float, marks: Sequence[CarTyreMark]) -> None:
    """Top-down car (front up) at (x_mm, y_mm), ``CAR_W_MM`` x ``CAR_H_MM``; marks get badge, code and depth."""
    bx, by, bw, bh = _BODY
    pdf.set_fill_color(*_BODY_FILL)
    pdf.set_draw_color(*INK)
    pdf.set_line_width(0.5)
    pdf.rect(x_mm + bx, y_mm + by, bw, bh, style="DF", round_corners=True, corner_radius=7)
    pdf.set_fill_color(*_GLASS_FILL)
    pdf.set_line_width(0.25)
    for poly in _glass_polygons():
        pdf.polygon([(x_mm + px, y_mm + py) for px, py in poly], style="DF")
    by_position = {m.position: m for m in marks}
    code_h, depth_h = line_height_mm(7), line_height_mm(8)
    for position, slot in car_slots().items():
        tx, ty, tw, th = slot.tyre
        pdf.set_fill_color(*_TYRE_FILL)
        pdf.set_line_width(0.3)
        pdf.rect(x_mm + tx, y_mm + ty, tw, th, style="DF", round_corners=True, corner_radius=1)
        mark = by_position.get(position)
        if mark is None:
            continue
        draw_badge(pdf, mark.state, x_mm + slot.badge[0], y_mm + slot.badge[1], _CAR_BADGE_MM)
        align = "L" if slot.right_side else "R"
        top = y_mm + slot.centre_y - (code_h + depth_h) / 2
        text_x = x_mm + slot.text_x
        put_text(
            pdf,
            text_x,
            top,
            mark.code,
            size_pt=7,
            width_mm=_CAR_TEXT_W_MM,
            bold=True,
            color=MUTED,
            align=align,
        )
        put_text(
            pdf,
            text_x,
            top + code_h,
            mark.depth_text,
            size_pt=8,
            width_mm=_CAR_TEXT_W_MM,
            bold=True,
            align=align,
        )


def car_svg(marks: Sequence[CarTyreMark], max_width_px: int = 300) -> str:
    """Inline SVG of the same diagram (viewBox in mm; the codes and depths are real text)."""
    bx, by, bw, bh = _BODY
    parts = [
        f'<rect x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="7" fill="#f5f5f5" '
        'stroke="#1e1e1e" stroke-width="0.5"/>'
    ]
    for poly in _glass_polygons():
        pts = " ".join(f"{px:.1f},{py:.1f}" for px, py in poly)
        parts.append(f'<polygon points="{pts}" fill="#d6d6d6" stroke="#1e1e1e" stroke-width="0.25"/>')
    by_position = {m.position: m for m in marks}
    for position, slot in car_slots().items():
        tx, ty, tw, th = slot.tyre
        parts.append(f'<rect x="{tx}" y="{ty}" width="{tw}" height="{th}" rx="1" fill="#3c3c3c"/>')
        mark = by_position.get(position)
        if mark is None:
            continue
        parts.append(
            f'<svg x="{slot.badge[0]:.1f}" y="{slot.badge[1]:.1f}" width="{_CAR_BADGE_MM}" height="{_CAR_BADGE_MM}" '
            f'viewBox="0 0 100 100">{badge_shape(mark.state)}</svg>'
        )
        anchor = "start" if slot.right_side else "end"
        anchor_x = slot.text_x if slot.right_side else slot.text_x + _CAR_TEXT_W_MM
        parts.append(
            f'<text x="{anchor_x:.1f}" y="{slot.centre_y - 0.6:.1f}" text-anchor="{anchor}" font-size="2.4" '
            f'font-weight="bold" fill="#555">{escape(mark.code)}</text>'
            f'<text x="{anchor_x:.1f}" y="{slot.centre_y + 2.6:.1f}" text-anchor="{anchor}" font-size="2.9" '
            f'font-weight="bold" fill="#1e1e1e">{escape(mark.depth_text)}</text>'
        )
    return (
        f'<svg class="car" viewBox="0 0 {CAR_W_MM:g} {CAR_H_MM:g}" aria-hidden="true" focusable="false" '
        f'style="width:100%;max-width:{max_width_px}px;height:auto" '
        'font-family="DejaVu Sans,Verdana,Arial,sans-serif">' + "".join(parts) + "</svg>"
    )


def draw_legend(
    pdf: FPDF,
    *,
    y_mm: float,
    title: str,
    items: Sequence[tuple[State, str]],
    note: str,
    note_lines: int = 3,
) -> float:
    """Legend title, state items in two columns (badge + text with thresholds) and a note below."""
    y = put_text(pdf, MARGIN_MM, y_mm, title, size_pt=10, width_mm=CONTENT_W_MM, bold=True)
    col_w = CONTENT_W_MM / 2
    row_h = 6.5
    for index, (state, text) in enumerate(items):
        col, row = index % 2, index // 2
        x = MARGIN_MM + col * col_w
        top = y + 1 + row * row_h
        draw_badge(pdf, state, x, top, 4.6)
        put_text(pdf, x + 6.5, top + 0.4, text, size_pt=8, width_mm=col_w - 8)
    rows = (len(items) + 1) // 2
    y = y + 1 + rows * row_h
    return paragraph(pdf, MARGIN_MM, y, CONTENT_W_MM, note, size_pt=7.5, max_lines=note_lines, color=MUTED)


def legend_height_mm(items: int, note_lines: int = 3) -> float:
    """Height used by ``draw_legend`` (so the caller can reserve space)."""
    return line_height_mm(10) + 1 + ((items + 1) // 2) * 6.5 + note_lines * line_height_mm(7.5)


FOOTER_H_MM = 19.0


def draw_footer(pdf: FPDF, *, note: str, meta_line: str, auto_line: str) -> None:
    """Footer pinned to the bottom margin: branding note (<= 2 lines), meta line, automatic-report disclaimer."""
    top = PAGE_H_MM - MARGIN_MM - FOOTER_H_MM
    draw_rule(pdf, top)
    y = paragraph(pdf, MARGIN_MM, top + 1, CONTENT_W_MM, note, size_pt=7.5, max_lines=2, color=MUTED)
    y = put_text(pdf, MARGIN_MM, y + 0.5, meta_line, size_pt=7.5, width_mm=CONTENT_W_MM, color=MUTED)
    paragraph(pdf, MARGIN_MM, y + 0.5, CONTENT_W_MM, auto_line, size_pt=7.5, max_lines=2, color=MUTED)


def footer_top_mm() -> float:
    """y of the footer's top edge."""
    return PAGE_H_MM - MARGIN_MM - FOOTER_H_MM


# ---- L5 intake-sheet primitives (damage pins, rings, checkboxes, contained images) --------------------
PIN_DIAMETER_MM = 5.0
PIN_RED: Rgb = BANNER_RED
_PIN_FONT_PT = 8.0
_PIN_FONT_WIDE_PT = 6.0  # three-digit numbers
_RING_LINE_MM = 0.9
_IMAGE_BACKING: Rgb = (232, 232, 232)


def draw_pin(
    pdf: FPDF, x_mm: float, y_mm: float, number: int | None, solid: bool, diameter_mm: float = PIN_DIAMETER_MM
) -> None:
    """Numbered pin centred at (x_mm, y_mm): solid red disc + white number, or white disc + red ring + red number.

    Fill versus ring (not only colour) tells the two states apart, also in greyscale. ``number=None`` draws
    just the marker (legend, table).
    """
    left, top = x_mm - diameter_mm / 2, y_mm - diameter_mm / 2
    pdf.set_draw_color(*PIN_RED)
    pdf.set_line_width(0.3 if solid else 0.7)
    pdf.set_fill_color(*(PIN_RED if solid else WHITE))
    pdf.ellipse(left, top, diameter_mm, diameter_mm, style="DF")
    if number is None:
        return
    size_pt = _PIN_FONT_PT if number < 100 else _PIN_FONT_WIDE_PT
    put_text(
        pdf,
        left,
        y_mm - line_height_mm(size_pt) / 2,
        str(number),
        size_pt=size_pt,
        width_mm=diameter_mm,
        bold=True,
        color=WHITE if solid else PIN_RED,
        align="C",
    )


def draw_ring(
    pdf: FPDF,
    cx_mm: float,
    cy_mm: float,
    radius_mm: float,
    number: int | None = None,
    bounds_mm: tuple[float, float, float, float] | None = None,
) -> None:
    """Red ring (no fill) around a damage, with a small numbered badge at its upper-left, kept inside ``bounds_mm``."""
    pdf.set_draw_color(*PIN_RED)
    pdf.set_line_width(_RING_LINE_MM)
    pdf.ellipse(cx_mm - radius_mm, cy_mm - radius_mm, 2 * radius_mm, 2 * radius_mm, style="D")
    if number is None:
        return
    offset = radius_mm * 0.7071
    bx, by = cx_mm - offset, cy_mm - offset
    if bounds_mm is not None:
        half = PIN_DIAMETER_MM / 2
        x0, y0, w, h = bounds_mm
        bx = min(max(bx, x0 + half), x0 + w - half)
        by = min(max(by, y0 + half), y0 + h - half)
    draw_pin(pdf, bx, by, number, solid=True)


def draw_checkbox(pdf: FPDF, x_mm: float, y_mm: float, size_mm: float, checked: bool) -> None:
    """Square box with a vector tick (no font glyph needed)."""
    pdf.set_draw_color(*INK)
    pdf.set_line_width(0.4)
    pdf.set_fill_color(*WHITE)
    pdf.rect(x_mm, y_mm, size_mm, size_mm, style="DF")
    if checked:
        pdf.set_line_width(0.7)
        pdf.line(x_mm + size_mm * 0.2, y_mm + size_mm * 0.55, x_mm + size_mm * 0.42, y_mm + size_mm * 0.78)
        pdf.line(x_mm + size_mm * 0.42, y_mm + size_mm * 0.78, x_mm + size_mm * 0.82, y_mm + size_mm * 0.22)


def draw_car_labels(
    pdf: FPDF, x_mm: float, y_mm: float, *, front: str, rear: str, left: str, right: str
) -> None:
    """Orientation words around the car diagram placed at (x_mm, y_mm); text arrives already localised."""
    bx, by, bw, bh = _BODY
    mid_x = x_mm + bx + bw / 2
    label_h = line_height_mm(7)
    put_text(pdf, mid_x - 10, y_mm - 0.2, front, size_pt=7, width_mm=20, bold=True, color=MUTED, align="C")
    put_text(
        pdf, mid_x - 10, y_mm + by + bh + 0.2, rear, size_pt=7, width_mm=20, bold=True, color=MUTED, align="C"
    )
    mid_y = y_mm + by + bh / 2 - label_h / 2
    put_text(pdf, x_mm + 2, mid_y, left, size_pt=7, width_mm=14, bold=True, color=MUTED)
    put_text(
        pdf, x_mm + CAR_W_MM - 16, mid_y, right, size_pt=7, width_mm=14, bold=True, color=MUTED, align="R"
    )


def fit_image_box(
    pdf: FPDF,
    image: bytes | None,
    size_px: tuple[int, int] | None,
    x_mm: float,
    y_mm: float,
    w_mm: float,
    h_mm: float,
    *,
    placeholder: str,
    backing: Rgb = _IMAGE_BACKING,
) -> tuple[float, float, float, float]:
    """Contain-fit ``image`` (already validated JPEG/PNG bytes) in a box filled with ``backing`` (grey for photos).

    Without a usable image the box shows ``placeholder`` and the whole box is returned.
    """
    pdf.set_fill_color(*backing)
    pdf.set_draw_color(*RULE)
    pdf.set_line_width(0.2)
    pdf.rect(x_mm, y_mm, w_mm, h_mm, style="DF")
    if image is None or size_px is None or size_px[0] <= 0 or size_px[1] <= 0:
        paragraph(
            pdf,
            x_mm + 2,
            y_mm + h_mm / 2 - line_height_mm(8),
            w_mm - 4,
            placeholder,
            size_pt=8,
            max_lines=2,
            color=MUTED,
        )
        return x_mm, y_mm, w_mm, h_mm
    scale = min(w_mm / size_px[0], h_mm / size_px[1])
    draw_w, draw_h = size_px[0] * scale, size_px[1] * scale
    left, top = x_mm + (w_mm - draw_w) / 2, y_mm + (h_mm - draw_h) / 2
    pdf.image(io.BytesIO(image), x=left, y=top, w=draw_w, h=draw_h)
    return left, top, draw_w, draw_h
