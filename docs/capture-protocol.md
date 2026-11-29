# Tread capture protocol — v0.2

> v0.2 (2026-11-29, D-044): face-on €2 coin, **one photo per zone**, each photo tagged with its zone.
> Replaces the ~30° tilt / rim-band model of v0.1 (D-033's capture part; its coin-first ROI stays).
> Measured so far on 2 tyres / 6 zones only (`docs/experiments/l3.md`); revise after more labelled tyres.

Goal: 3 phone photos per tyre (inner, centre, outer) that let L3 measure each groove with MAE ≤ 0.5 mm.
Receptionist budget: < 1 minute per tyre (3 shots × 2–3 s + moving the coin).

## 1. What to shoot per tyre

Steerable wheels: turn fully towards the opposite side so the tread faces out. Chock the car.

Three shots, one per zone, in the order **inner → centre → outer**:

1. Stand a **€2 coin upright in the groove** of that zone (pick the deepest-looking longitudinal groove in the zone,
   see §3), edge down on the groove floor, **face toward the camera**, the coin plane across the groove.
2. Hold the phone at tread height, ~20 cm away, **looking straight at the coin face** (no tilt needed): the whole
   coin disc and the rib top on both sides of it must be visible and sharp.
3. Take the photo, move the coin to the next zone's groove, repeat.

*Why (bda4c51, `rodi/tread/depth.py`):* depth = coin diameter (25.75 mm) − the visible part of the coin above the
rib top, with the coin's own diameter as the mm/px scale. The rib top is found in two narrow strips just beside the
coin (`rodi/tread/groove_roi.py`), so they must be in frame and free of fingers.

**Each photo carries its zone.** In the app the shot's zone is known from the step and sent with the upload; in the
correction-script test set it is the file name: `l3/<tyre_id>/inner.jpg`, `centre.jpg`, `outer.jpg` (also
`<tyre_id>_inner.jpg`, and the `labels.csv` spellings `center`, `middle`, `mid`, `in`, `interior`, `out`, `exterior`). An untagged photo still runs, but its zone is guessed from where the
coin sits in the frame, and that zone is reported `low_confidence` with a "tag the photo" flag.

Framing guide drawn on the app (C):
- A coin outline where the coin should appear, with the rib-top line just below the top of the frame guide.
- The step title names the zone ("Moneda de 2 € en el surco interior / central / exterior").

Live checks before accepting a shot (fail → re-shoot advice; the backend has the final say):
- Sharpness: Laplacian variance below threshold (35, per D-032) → `BLURRY` (advisory, the measurement still runs).
- Exposure: mean luma outside 40–220 → `UNDEREXPOSED` / `OVEREXPOSED` (blocking).
- Reference: coin not found → `REFERENCE_NOT_FOUND` (that zone is unmeasurable → manual entry).
- Resolution: shortest side < 1200 px → `LOW_RESOLUTION` (blocking).

## 2. Reference object

- **€2 coin** (default; `COIN_EUR2`, 25.75 mm diameter): the backend assumes it unless told otherwise. Use the same
  coin for all three shots; any clean €2 coin works (diameter tolerance is a few hundredths of a mm).
- **€1 coin** (23.25 mm): only in our labelled set with `reference=coin_eur1` in `labels.csv`; the app and the
  correction script assume €2.
- Printed template / ruler: not supported by the current method.

One coin per photo. Keep fingers out of the frame around the coin and the rib top.

## 3. Zone definitions (match `TreadZone` in `rodi/contracts.py`)

The tyre is mounted on the car. Looking at the outer face of the wheel:

- **inner** = the half of the tread closest to the car's longitudinal centreline (the hidden side when the wheel is
  on the car). Mark it on the sidewall with chalk at the start of the session if the app can't see it.
- **centre** = the central third of the tread width.
- **outer** = the half closest to the body panel / visible from outside the car.

For each zone, pick the deepest-looking longitudinal groove in that third and measure in it; record which groove
in `notes` (e.g. `outer_groove_2_of_3`).

## 4. `data/own/tread/labels.csv` schema

Columns (one row per zone, so three rows per tyre):

| column         | type   | notes                                                                       |
|----------------|--------|-----------------------------------------------------------------------------|
| `tyre_id`      | str    | `YYYYMMDD_<carplate-or-slug>_<pos>` e.g. `20261128_demo1_FL`                |
| `position`     | str    | `FL | FR | RL | RR | SPARE` (matches `TyrePosition`)                        |
| `zone`         | str    | `inner | centre | outer` (matches `TreadZone`)                              |
| `depth_mm`     | float  | Gauge reading, mean of ≥ 2 reads, 0.1 mm                                    |
| `photo_files`  | str    | Semicolon-separated basenames in `data/own/tread/<tyre_id>/`                |
| `lighting`     | str    | `daylight | ceiling | flash | grazing_torch | mixed`                        |
| `phone`        | str    | `<brand>_<model>` e.g. `iphone_13`, `pixel_7`                               |
| `reference`    | str    | `coin_eur1 | template_v1 | ruler | none`                                    |
| `notes`        | str    | Free text: groove picked, wear look, dirt, etc.                             |

Also keep a sidecar `data/own/tread/references.csv` with `reference, id, rim_mm_measured, measured_at, notes`.

## 5. Data-collection checklist (for us, hour 1–8)

- [ ] ≥ 20 distinct tyres across ≥ 4 vehicles; mix of new (~ 8 mm), half-worn (~ 4 mm) and near-legal (< 2 mm).
- [ ] ≥ 2 phones (at least one iPhone and one Android); log model in every row.
- [ ] Lighting variants per tyre: daylight **and** grazing torch; add ceiling-light shots for ≥ 5 tyres.
- [ ] Reference variants: coin on ≥ 2/3 of tyres, template on ≥ 1/3; a few photos with **no** reference for
      ablation and to test `REFERENCE_NOT_FOUND`.
- [ ] Dirty tread: deliberately leave dust/mud on ≥ 3 tyres; also shoot the same tyre cleaned (paired sample).
- [ ] Wet tread: spray water on ≥ 2 tyres; shoot both wet and dry.
- [ ] Gauge discipline: two independent reads per zone with the depth gauge, record both in `notes`, average into
      `depth_mm`; if the two reads differ by > 0.3 mm, take a third.
- [ ] Record the picked groove in `notes`; stick to the same groove across lighting variants of a tyre.
- [ ] Keep a short video (5 s) of the tyre at session start; useful for L5 cross-checks, not for L3.

## 6. Reject conditions → flag mapping (`FlagCode`)

| Condition the shot shows                              | Receptionist action | Flag on result if we keep it     |
|-------------------------------------------------------|---------------------|----------------------------------|
| Motion blur, out of focus on tread                    | Re-shoot            | `BLURRY`                         |
| Flash reflection / sun hotspot inside the groove      | Re-shoot, no flash  | `GLARE`                          |
| Dark frame, groove bottom not visible                 | Turn torch on       | `UNDEREXPOSED`                   |
| Reference object absent or not recognised             | Add reference       | `REFERENCE_NOT_FOUND`            |
| Mud/stones/dust filling the groove                    | Brush off, re-shoot | `DIRTY`                          |
| Visible water film in the groove                      | Wipe, re-shoot      | `WET`                            |
| Tread cropped: a zone (inner/outer shoulder) missing  | Re-frame wider      | `PARTIAL_VIEW`                   |
| Shortest side < 1200 px after downscale               | Re-shoot closer     | `LOW_RESOLUTION`                 |
| Finger / tool over the groove or reference            | Re-shoot            | `OCCLUDED`                       |
| Phone held strict top-down or steeper than ~40°       | Tilt ~30°, re-shoot | `WRONG_TILT`                     |

If a zone cannot be measured from any of the 1–3 photos, that zone's `ZoneDepth` is emitted with
`status="unmeasurable"` and the matching flag; the tyre result sets `needs_verification=true` so the app offers
manual gauge entry.

## 7. Handoff to the app (what slot C must enforce before upload)

This section is the contract between B (backend) and C (app). Every L3 photo
has two gates: the on-phone advisory gate (fast, prevents obvious waste) and
the server gate in `rodi/tread/quality.py` (authoritative: the one whose
flags reach the `TreadResult`). The app does **not** block on its own gate;
it offers "Usar igualmente" so a receptionist is never stuck (`ui-design-system`
rule, D-034).

### 7.1 Reason-code map: on-phone → `FlagCode` on `TreadResult`

The app's `QualityReason` codes must line up with the backend `FlagCode` so
that a receptionist retake prompt in the app and a flag in the final report
tell the same story. Keep both in sync; any new reason code lands in both
places in the same PR.

| App `QualityReason` (`luma_quality.dart`) | Backend `FlagCode` (`rodi/contracts.py`) | Who detects it | Blocks upload? |
|---|---|---|---|
| `blurry` | `BLURRY` | both (phone Laplacian variance, backend Laplacian variance) | advisory on phone, blocks the measurement path server-side |
| `dark` | `UNDEREXPOSED` | both (mean + p95 luma) | advisory on phone, blocks server-side |
| `glare` | `GLARE` | both (clip fraction) | advisory on phone, backend only flags (does not block, per `quality.py` `usable` property) |
| — *(new)* `tilt_wrong` | `WRONG_TILT` | **phone only** (IMU) — backend can't recover tilt from a still | advisory on phone (strong warn); server trusts the phone |
| — *(no phone equivalent)* | `OVEREXPOSED` | backend only (mean luma ≥ 220) | server-side block |
| — *(no phone equivalent)* | `LOW_RESOLUTION` | backend only (short side < 1200 px after EXIF rotate) | server-side block |
| — *(no phone equivalent)* | `REFERENCE_NOT_FOUND` | backend only (coin detector) | server-side `unmeasurable` on that photo |
| — *(no phone equivalent)* | `OBJECT_NOT_FOUND` | backend only (decode failure) | server-side error on that photo |

Phone-side `QualityReason` is a stable string; rename needs a `/contract-change`
because it also appears in the Spanish strings table (`strings.dart`).

### 7.2 New: tilt check (D-033 is only enforceable on the phone)

> **Obsolete in v0.2:** the face-on coin method does not need a tilt; this check and `WRONG_TILT` are not
> required. Kept for history until C removes the tilt guidance from the app.

The visible-rim-band formula in `depth.py` needs an oblique shot. The
backend cannot distinguish a top-down framing from an undetectable coin —
both look the same. The **only** place tilt is knowable is the phone's IMU
at the moment the shutter fires.

Phone-side algorithm (one-shot, at shutter):

1. Read the accelerometer vector `(ax, ay, az)` in device coordinates; if
   the `sensors_plus` plugin is already wired for the walk-around ring, reuse
   its stream.
2. Compute pitch from gravity:
   `pitch_deg = atan2(-az, sqrt(ax² + ay²)) × 180 / π`
   (0° = phone flat on its back, 90° = phone vertical / portrait held
   normally for a sidewall; 60° ≈ the camera looking "30° down from
   vertical" that the capture protocol §1 wants).
3. Accept `60° ≤ pitch_deg ≤ 70°` (i.e. 20°–30° from vertical). Warn
   outside that band:
   - `pitch_deg > 70°` → "Inclina el móvil ~30° hacia la rueda"
     (receptionist holding the phone too vertically — too close to a
     side-on shot).
   - `pitch_deg < 60°` → "Inclínalo menos, no apuntes directo al suelo"
     (receptionist shooting top-down — the depth signal collapses).
4. The reason code is `tilt_wrong`; the backend `FlagCode` on the eventual
   `TreadResult` is `WRONG_TILT`.
5. The check runs **only** on tread shots (`ShotKind.treadFrontLeft` and
   siblings), never on sidewall or walk-around.

Advisory only, per the design system: "Repetir" is the primary action,
"Usar igualmente" is the secondary action with Spanish copy already in
`QualityReason` → `Strings.qualityHint`. Add one new string row for
`tilt_wrong`.

### 7.3 Thresholds and their provenance

All five phone thresholds are **guesses until we run a calibration shoot**.
This is not a regression from the backend's work — the backend thresholds
in `rodi/tread/quality.py` are also calibrated on tread photos, not
sidewall photos, so cross-applying them would be wrong. The handoff is:

| Threshold | Current value | Source | Recalibrate on |
|---|---|---|---|
| `QualityThresholds.minSharpness` | 12 | guess (D-034) | the 60 sidewall photos + any new tread photos from the demo-prep shoot |
| `QualityThresholds.darkMean` | 28 | guess (D-034) — tyres are naturally dark | same |
| `QualityThresholds.darkP95` | 70 | guess (D-034) | same |
| `QualityThresholds.maxClipped` | 0.22 | guess (D-034) | same |
| *(new)* tilt band | 60°–70° | derived from capture-protocol §1 "~30° tilt" (geometry) | one tread-shoot session with the phone held at known angles |

Record every tuning run in `docs/experiments/l3.md` even when the eval is
L2 — the gate is shared.

### 7.4 What the backend does with the phone's flags

The app uploads the photo **plus** the list of phone-side flags it raised
(whether or not the receptionist used "Usar igualmente"). The backend
preserves those flags on the `TreadResult`: a receptionist override on an
obviously blurry shot still shows up in the audit trail, and the report
can say "medido con reserva" rather than silently trusting the override.

This behaviour is not yet wired. Current state: the app discards the
verdict after showing the warning; the backend re-measures from scratch.
Minimal wire-in when we next touch the API:

- `POST /inspections/{id}/photos` accepts an optional
  `phone_quality: {reason: str, overridden: bool}` field.
- `rodi/tread/measure.py` merges that into the per-image `Flag` list with
  `message="receptionist_override"` when `overridden=true`.
- No contract change (`TreadResult.flags` is already `list[Flag]`), so no
  `/contract-change` needed; add a `D-NNN` describing the merge rule.

### 7.5 Out of scope for this handoff

- Real-time tilt indicator (a live bubble that updates at 30 Hz) — the
  shutter-time one-shot above is enough for the demo. A live indicator is
  a stretch goal for after the hackathon.
- Server-side check that the phone IMU report is plausible (e.g. a frozen
  value across every photo = phone lying flat on the counter). Trust the
  phone until we have evidence of fraud.
- LiDAR depth cue on iPhone Pro models (CLAUDE.md L3 hint). Out of scope:
  not in every phone, and not reproducible on Android.
