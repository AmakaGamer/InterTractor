"""One-page A4 PDF of the customer report (fpdf2, DejaVu Sans embedded).

Every block has a fixed or clamped height and automatic page breaks are off, so the output is always exactly one
page: long names, plates, notes and footers are wrapped then cut with an ellipsis instead of overflowing.
The plate appears only in the page body (never in metadata or filenames). Metadata is deterministic.
"""

from __future__ import annotations

from fpdf import FPDF

from rodi.report import layout
from rodi.report.layout import CarTyreMark, Cell
from rodi.report.strings import t
from rodi.report.viewmodel import AxleBlock, ReportBranding, ReportView, State, TyreRow

# sums to layout.CONTENT_W_MM (186); the depth column fits its bold header ("Profundidad"/"Profunditat") at 10 pt
_TABLE_WIDTHS_MM = (30.0, 28.0, 27.0, 33.0, 44.0, 24.0)
_TABLE_SIZE_PT = 10.0
_ROW_H_MM = 16.0
_AXLE_BOX_H_MM = 24.0
_AXLE_GAP_MM = 3.0
_AXLE_TEXT_TOP_MM = 9.2  # offset of the sentences below the axle headline
_AXLE_MAX_LINES = 6  # safety cap; the box grows with the text up to this
_OVERVIEW_GAP_MM = 3.0  # between the axle boxes and the car diagram
_AXLE_TEXT_PT = 9.0
_NOTES_SIZE_PT = 9.0
_NO_VALUE = "—"
_LEGEND_STATES = (State.OK, State.PLAN, State.CHANGE, State.ILLEGAL)


def _axle_lines(pdf: FPDF, axle: AxleBlock, text_w_mm: float) -> list[str]:
    layout.use_font(pdf, _AXLE_TEXT_PT)
    lines = layout.wrap_text(pdf, layout.join_sentences(axle.sentences), text_w_mm)
    return layout.clamp_lines(pdf, lines, _AXLE_MAX_LINES, text_w_mm)


def _axle_box_h_mm(n_lines: int) -> float:
    """Box height: the default, grown when the text needs more lines (headline 9.2 mm + lines + padding)."""
    return max(_AXLE_BOX_H_MM, _AXLE_TEXT_TOP_MM + n_lines * layout.line_height_mm(_AXLE_TEXT_PT) + 2.5)


def _draw_axle(pdf: FPDF, y_mm: float, axle: AxleBlock, width_mm: float) -> float:
    x, w = layout.MARGIN_MM, width_mm
    text_x, text_w = x + 19, w - 22
    lines = _axle_lines(pdf, axle, text_w)
    box_h = _axle_box_h_mm(len(lines))
    colour = layout.STATE_RGB[axle.state]
    pdf.set_fill_color(*layout.state_tint(axle.state))
    pdf.set_draw_color(*colour)
    pdf.set_line_width(0.8)
    pdf.rect(x, y_mm, w, box_h, style="DF")
    layout.draw_badge(pdf, axle.state, x + 3.5, y_mm + (box_h - 12) / 2, 12)
    layout.put_text(pdf, text_x, y_mm + 2.2, axle.headline, size_pt=12.5, width_mm=text_w, bold=True)
    y = y_mm + _AXLE_TEXT_TOP_MM
    for line in lines:
        y = layout.put_text(pdf, text_x, y, line, size_pt=_AXLE_TEXT_PT, width_mm=text_w)
    return y_mm + box_h + _AXLE_GAP_MM


def _tyre_cells(row: TyreRow) -> list[Cell]:
    reliability = row.reliability_label or row.unmeasured_text or _NO_VALUE
    return [
        Cell(row.position_label, bold=True),
        Cell(row.depth_text or _NO_VALUE, bold=True),
        Cell(row.state_label, badge=row.state),
        Cell(reliability),
        Cell(row.size_text),
        Cell(row.age_text),
    ]


def _car_marks(view: ReportView) -> list[CarTyreMark]:
    return [
        CarTyreMark(
            row.position,
            row.state,
            t(view.lang, f"pos_short_{row.position.value}"),
            row.depth_text or _NO_VALUE,
        )
        for row in view.tyres
        if row.position in layout.car_slots()
    ]


def _draw_notes(pdf: FPDF, y_mm: float, bottom_mm: float, title: str, notes: list[str]) -> float:
    if not notes:
        return y_mm
    y = layout.put_text(
        pdf, layout.MARGIN_MM, y_mm, title, size_pt=10, width_mm=layout.CONTENT_W_MM, bold=True
    )
    line_h = layout.line_height_mm(_NOTES_SIZE_PT)
    max_lines = int((bottom_mm - y) / line_h)
    if max_lines <= 0:
        return y_mm
    layout.use_font(pdf, _NOTES_SIZE_PT)
    width = layout.CONTENT_W_MM - 4
    lines: list[str] = []
    for note in notes:
        lines.extend(layout.wrap_text(pdf, note, width))
    lines = layout.clamp_lines(pdf, lines, max_lines, width)
    for line in lines:
        y = layout.put_text(pdf, layout.MARGIN_MM + 4, y, line, size_pt=_NOTES_SIZE_PT, width_mm=width)
    return y + 2


def render_pdf(view: ReportView, branding: ReportBranding | None = None) -> bytes:
    """Render ``view`` as a one-page A4 PDF (bytes). Logo problems are skipped silently (logged)."""
    brand = branding or ReportBranding()
    pdf = layout.new_pdf(view.title)
    if view.is_mock and view.mock_banner:
        layout.draw_watermark(pdf, layout.watermark_label(view.mock_banner))
    right = [f"{view.date_label}: {view.date_text}"]
    if view.plate:
        right.insert(0, f"{view.plate_label}: {view.plate}")
    y = layout.draw_header(
        pdf,
        y_mm=layout.MARGIN_MM,
        workshop_name=view.workshop_name,
        title=view.title,
        logo=layout.load_logo(brand.logo_path),
        right_lines=right,
    )
    if view.is_mock and view.mock_banner:
        y = layout.draw_banner(pdf, y, view.mock_banner)
    y = layout.put_text(
        pdf,
        layout.MARGIN_MM,
        y,
        view.recommendation_title,
        size_pt=10,
        width_mm=layout.CONTENT_W_MM,
        bold=True,
    )
    y += 1
    axles_w = layout.CONTENT_W_MM - layout.CAR_W_MM - _OVERVIEW_GAP_MM
    overview_top = y
    for axle in view.axles[:2]:
        y = _draw_axle(pdf, y, axle, axles_w)
    layout.draw_car_diagram(
        pdf, layout.MARGIN_MM + axles_w + _OVERVIEW_GAP_MM, overview_top, _car_marks(view)
    )
    y = layout.draw_table(
        pdf,
        y_mm=y + 1,
        widths_mm=_TABLE_WIDTHS_MM,
        header=view.tyre_columns,
        rows=[_tyre_cells(row) for row in view.tyres[:5]],
        row_h_mm=_ROW_H_MM,
        size_pt=_TABLE_SIZE_PT,
        header_h_mm=8.0,
    )
    legend_h = layout.legend_height_mm(len(_LEGEND_STATES))
    footer_top = layout.footer_top_mm()
    notes_bottom = footer_top - 3 - legend_h
    y = _draw_notes(pdf, y + 4, notes_bottom, t(view.lang, "notes_title"), view.notes)
    layout.draw_legend(
        pdf,
        y_mm=max(y + 2, footer_top - 2 - legend_h),
        title=view.legend_title,
        items=list(zip(_LEGEND_STATES, view.legend, strict=False)),
        note=view.legend[len(_LEGEND_STATES)] if len(view.legend) > len(_LEGEND_STATES) else "",
    )
    layout.draw_footer(
        pdf,
        note=view.footer,
        meta_line=f"{view.workshop_name} · {view.date_text}",
        auto_line=t(view.lang, "footer_auto"),
    )
    return bytes(pdf.output())
