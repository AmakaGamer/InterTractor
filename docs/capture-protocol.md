# Tread capture protocol — v0

> v0, will be revised after baseline results (`eval/l3_eval.py` CV on ≥ 20 tyres).

Goal: 1–3 phone photos per tyre that let L3 measure the inner, centre and outer grooves with MAE ≤ 0.5 mm.
Receptionist budget: < 1 minute per tyre. Any mounted reference must be removable in seconds.

## 1. What to shoot per tyre

Steerable wheels: turn fully towards the opposite side so the tread faces out. Chock the car.

Three shots, in order, all **portrait**, all with the tread filling ≥ 70% of the frame:

1. **Oblique tread shot (≈ 30° tilt)**, phone ~20 cm from the rubber. Hold the phone so the long axis is parallel
   to the tyre's rolling direction, then **tilt the top of the phone ~30° away from the tread** so the camera looks
   down the groove at an angle, not straight down. The main longitudinal groove is roughly centred in the frame;
   include the full width of the tread (shoulder to shoulder).
   Reference object (coin or template, see §2) sits **inside the centre groove**, flat against one wall.
   *Why the tilt (D-033): the depth cue (`rodi/tread/depth.py`) reads the coin's visible rim band as a vertical
   projection in image coords. A strict top-down shot collapses that projection to zero and the depth saturates at
   the rim-thickness limits (~0.0 or ~3.5 mm). ~30° tilt is enough to recover the parallax without losing the coin's
   circular silhouette the detector needs — coin aspect ratio should still read ≥ 0.75.*
2. **Grazing-light tread**, same framing as (1), but with the phone torch on and the phone tilted 10–20° so the torch
   rakes the groove from one side. Shadows inside the groove must be visible. Used for depth-from-shadow and as a
   second method for the centre zone.
3. **Inner-edge close-up** (optional, only if the shoulder is hidden in shot 1): angle the phone 20–30° towards the
   inner shoulder so the inner groove and a wear-indicator bar are both visible; reference in the inner groove.

Framing guide drawn on the app:
- A horizontal band marks "fill with tread".
- Three vertical guides mark the three target grooves (inner, centre, outer).
- A circle marks where to drop the reference object.
- A tilt bubble / spirit-level overlay shows **target tilt 25-35°** (from gravity). Shots outside
  20-40° are flagged `WRONG_TILT` and rejected — depth will be wildly off.

Live checks the app runs before accepting a shot (fail → re-shoot, do not store):
- Sharpness: Laplacian variance over tread ROI below threshold (35, per D-032) → `BLURRY`.
- Exposure: > 2% clipped highlights with a glare spot in the groove → `GLARE`; mean luma < threshold → `UNDEREXPOSED`.
- Framing: reference detector found the coin/template → otherwise `REFERENCE_NOT_FOUND`.
- Resolution: shortest side < 1200 px → `LOW_RESOLUTION`.
- Tilt: phone IMU pitch outside 20-40° from gravity → `WRONG_TILT` (new; see §1).

## 2. Reference objects (choose one, log which)

- **€1 coin**: the gold outer rim is nominally 3.5 mm tall; measure every coin we use with calipers and record the
  actual height in `data/own/tread/references.csv`. Insert vertically into the groove, rim flat against one wall, so
  the camera sees the visible band above the groove floor. One coin per groove.
- **Printed template** (`data/own/tread/template_A4.pdf`): black-and-white ArUco marker + millimetric scale printed
  at 100% on matte paper, laminated. Press against the tread next to the groove so the scale is coplanar with the
  rib top.
- **Metal ruler** (fallback): press on edge into the groove; harder for the receptionist, only for our calibration set.

One reference object per photo is enough. Always include the receptionist's thumb out of frame — no fingers over
the groove or the reference.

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
