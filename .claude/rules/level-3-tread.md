---
paths:
  - "rodi/tread/**"
  - "tests/tread/**"
  - "eval/l3_eval.py"
  - "data/own/tread/**"
  - "docs/capture-protocol.md"
---
# Level 3 — tread depth (300 pts, auto-graded, **the tie-breaker**)

## Requirements
- Measure **3 zones per tyre: inner, centre, outer** (mm, 1 decimal). New tyre ≈ 8 mm.
- **1 to 3 photos** of the tread per tyre, with a capture protocol **we define** (`docs/capture-protocol.md`).
- Scored against a real depth gauge: **mean error ≤ 0.5 mm = full points; ≤ 1 mm = partial**.
- **Tie-break between teams = lowest L3 error.** This is the single most important accuracy target.
- References in the photo (coin, ruler, printed template) are **allowed** if a receptionist could do it.

## Hints from RODI
Wear indicator bars (TWI, 1.6 mm high), the gold rim of a €1 coin (~3.5 mm, measure it with calipers) inserted in the
groove, grazing/raking light, phone LiDAR.

## Traffic light (slide 8)
`< 1.6 mm` **Il·legal** (red) · `1.6–3 mm` **Canviar** / change (orange) · `3–4 mm` **Planificar** / plan (yellow) ·
`≥ 4 mm` **Correcte** (green). Near a threshold with an overlapping uncertainty interval → `needs_verification`.

## Our labelled dataset (collect from hour 1: tyres and a depth gauge are in the room)
- Photos in `data/own/tread/<tyre_id>/`, labels in `data/own/tread/labels.csv` with columns
  `tyre_id, position, zone, depth_mm, photo_files, lighting, phone, reference, notes`
  (`zone ∈ {inner, centre, outer}`, `depth_mm` = gauge reading, ≥ 2 readings averaged).
- Vary on purpose: phones, light (daylight, ceiling, flash, grazing torch), distance, angle, dirty tread, worn and
  new tyres. Test photos will be "normal conditions, like the ones we can take in the room".

## Evaluation discipline (`eval/l3_eval.py`)
- Report: MAE overall and per zone, bias (mean signed error), % of zones ≤ 0.5 mm and ≤ 1.0 mm, worst 5 cases with
  their flags, and the share of `unmeasurable` outputs.
- **Leave-one-tyre-out cross-validation**: never calibrate and evaluate on photos of the same tyre (leakage).
- Every change is an experiment logged in `docs/experiments/l3.md` (`/experiment`). Keep it only if CV MAE improves.
