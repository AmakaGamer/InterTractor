"""Self-contained HTML of the customer report: every dynamic string escaped, inline CSS, logo as data URI.

No external resources (no fonts, scripts, images or links), so it works offline on a phone and prints on A4
(``@page``). State = colour + inline SVG shape + word, like the PDF.
"""

from __future__ import annotations

from html import escape

from rodi.report import layout
from rodi.report.strings import t
from rodi.report.viewmodel import AxleBlock, ReportBranding, ReportView, State, TyreRow

_LEGEND_STATES = (State.OK, State.PLAN, State.CHANGE, State.ILLEGAL)

_CSS = """
*{box-sizing:border-box}
body{margin:0;font-family:"DejaVu Sans",Verdana,Arial,sans-serif;color:#1e1e1e;background:#fff;line-height:1.35;
font-size:15px}
.page{max-width:820px;margin:0 auto;padding:14px;position:relative}
header{display:flex;gap:14px;align-items:center;border-bottom:1px solid #bebebe;padding-bottom:10px;flex-wrap:wrap}
header img{max-height:64px;max-width:140px}
.head-main{flex:1 1 220px;min-width:0}
.head-main h1{margin:0;font-size:1.35em;overflow-wrap:anywhere}
.head-main p{margin:2px 0 0;color:#555}
.head-meta{text-align:right;font-size:.9em;overflow-wrap:anywhere}
.banner{background:#b71c1c;color:#fff;font-weight:bold;text-align:center;padding:8px;margin:10px 0}
.watermark{position:fixed;top:50%;left:50%;transform:translate(-50%,-50%) rotate(-45deg);font-size:min(12vw,86px);
font-weight:bold;color:rgba(0,0,0,.08);white-space:nowrap;pointer-events:none;z-index:0}
h2{font-size:1.05em;margin:16px 0 6px}
.overview{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.overview .axles{flex:1 1 300px;min-width:0}
.overview .car{flex:0 1 300px}
.axle{display:flex;gap:12px;align-items:center;border:3px solid;border-radius:6px;padding:10px 12px;margin:8px 0}
.axle .badge{flex:0 0 auto;width:48px;height:48px}
.axle h3{margin:0;font-size:1.25em}
.axle p{margin:3px 0 0;font-size:.92em}
table{width:100%;border-collapse:collapse;font-size:.88em}
th{background:#f0f0f0;text-align:left}
th,td{padding:6px 5px;border-bottom:1px solid #bebebe;vertical-align:top;overflow-wrap:anywhere}
.state{white-space:nowrap}
.state .badge{vertical-align:middle;margin-right:5px}
.legend{list-style:none;padding:0;margin:6px 0;display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));
gap:6px;font-size:.9em}
.legend .badge{vertical-align:middle;margin-right:6px}
.note{color:#555;font-size:.85em}
footer{border-top:1px solid #bebebe;margin-top:16px;padding-top:8px;color:#555;font-size:.8em}
footer p{margin:2px 0}
.content{position:relative;z-index:1}
@page{size:A4;margin:12mm}
@media print{body{font-size:11px}.page{max-width:none;padding:0}.watermark{position:fixed}
.axle,tr,.legend li{break-inside:avoid}}
@media (max-width:520px){.head-meta{text-align:left}th:nth-child(5),td:nth-child(5){min-width:120px}}
"""


def _e(value: object) -> str:
    return escape(str(value), quote=True)


def _axle_html(axle: AxleBlock) -> str:
    colour = layout.state_hex(axle.state)
    r, g, b = layout.state_tint(axle.state)
    tint = f"#{r:02x}{g:02x}{b:02x}"
    sentences = _e(layout.join_sentences(axle.sentences))
    return (
        f'<section class="axle" style="border-color:{colour};background:{tint}">'
        f"{layout.badge_svg(axle.state, 48)}<div><h3>{_e(axle.headline)}</h3><p>{sentences}</p></div></section>"
    )


def _row_html(row: TyreRow) -> str:
    reliability = row.reliability_label or row.unmeasured_text or "—"
    return (
        f"<tr><th scope='row'>{_e(row.position_label)}</th>"
        f"<td><strong>{_e(row.depth_text or chr(0x2014))}</strong></td>"
        f'<td class="state">{layout.badge_svg(row.state, 18)}{_e(row.state_label)}</td>'
        f"<td>{_e(reliability)}</td><td>{_e(row.size_text)}</td><td>{_e(row.age_text)}</td></tr>"
    )


def _car_marks(view: ReportView) -> list[layout.CarTyreMark]:
    return [
        layout.CarTyreMark(
            row.position, row.state, t(view.lang, f"pos_short_{row.position.value}"), row.depth_text or "—"
        )
        for row in view.tyres
        if row.position in layout.car_slots()
    ]


def _logo_html(branding: ReportBranding) -> str:
    logo = layout.load_logo(branding.logo_path)
    if logo is None:
        return ""
    return f'<img alt="" src="{layout.logo_data_uri(logo)}">'


def render_html(view: ReportView, branding: ReportBranding | None = None) -> str:
    """Render ``view`` as a standalone HTML5 document (str). Logo problems are skipped silently (logged)."""
    brand = branding or ReportBranding()
    lang = view.lang.value
    meta = [f"{_e(view.date_label)}: {_e(view.date_text)}"]
    if view.plate:
        meta.insert(0, f"{_e(view.plate_label)}: <strong>{_e(view.plate)}</strong>")
    banner = ""
    watermark = ""
    if view.is_mock and view.mock_banner:
        banner = f'<div class="banner" role="alert">{_e(view.mock_banner)}</div>'
        watermark = (
            f'<div class="watermark" aria-hidden="true">{_e(layout.watermark_label(view.mock_banner))}</div>'
        )
    columns = "".join(f"<th scope='col'>{_e(c)}</th>" for c in view.tyre_columns)
    notes = ""
    if view.notes:
        items = "".join(f"<li>{_e(n)}</li>" for n in view.notes)
        notes = f"<h2>{_e(t(view.lang, 'notes_title'))}</h2><ul>{items}</ul>"
    legend_items = "".join(
        f"<li>{layout.badge_svg(state, 18)}{_e(text)}</li>"
        for state, text in zip(_LEGEND_STATES, view.legend, strict=False)
    )
    legend_note = view.legend[len(_LEGEND_STATES)] if len(view.legend) > len(_LEGEND_STATES) else ""
    return (
        f'<!DOCTYPE html>\n<html lang="{lang}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{_e(view.title)}</title><style>{_CSS}</style></head><body>{watermark}"
        f'<div class="page"><div class="content"><header>{_logo_html(brand)}'
        f'<div class="head-main"><h1>{_e(view.workshop_name)}</h1><p>{_e(view.title)}</p></div>'
        f'<div class="head-meta">{"<br>".join(meta)}</div></header>{banner}'
        f"<h2>{_e(view.recommendation_title)}</h2><div class='overview'><div class='axles'>"
        f"{''.join(_axle_html(a) for a in view.axles)}</div>{layout.car_svg(_car_marks(view))}</div>"
        f"<table><thead><tr>{columns}</tr></thead><tbody>{''.join(_row_html(r) for r in view.tyres)}</tbody></table>"
        f"{notes}<h2>{_e(view.legend_title)}</h2><ul class='legend'>{legend_items}</ul>"
        f'<p class="note">{_e(legend_note)}</p>'
        f"<footer><p>{_e(view.footer)}</p><p>{_e(view.workshop_name)} &middot; {_e(view.date_text)}</p>"
        f"<p>{_e(t(view.lang, 'footer_auto'))}</p></footer></div></div></body></html>\n"
    )
