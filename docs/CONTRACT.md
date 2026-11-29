# Contract v1.0: how the modules talk to each other (D-009, D-010)

> Source of truth: [`rodi/contracts.py`](../rodi/contracts.py). This page explains it and says what each slot
> does first. JSON Schemas for the app: [`docs/schema/`](schema/) (regenerate with `python -m rodi.cli schema`).

## 1. The big picture
```
 phone (Flutter, C) ──HTTP──► rodi/api.py (C) ──► rodi/services.py ──► real module or rodi/mocks.py
                                                     │  parse_tyre_code   rodi.tyre   (A, L1)
 python -m rodi.cli (A) ─────────────────────────────┤  read_sidewall     rodi.tyre   (A, L2)
   (correction script)                               │  measure_tread     rodi.tread  (B, L3)
                                                     └  analyse_walkaround rodi.damage (A, L5)
 rodi/report (C) renders an Inspection (L4 customer report, L5 intake sheet PDF)
```
`get_services()` imports the real function if its package defines it; if the package does not exist yet it
serves the mock (`services.mocked` lists which). **You never wait for another slot**: as soon as B adds
`measure_tread` to `rodi/tread/__init__.py`, the CLI and the API use it with no other change.
- A real module that exists but **fails to import** (e.g. missing `cv2`) is never replaced by a mock: its calls
  return `error` results with the import error as reason.
- The **CLI never emits mock values unless `--mock`** is passed (otherwise an unimplemented level gives `error`).
  The API may use mocks (`RODI_USE_MOCKS=1` forces them) but must show `mocked` in `/health`.

## 2. The functions (signatures are `Protocol`s in contracts.py)
| Function | Owner | Input | Output |
|---|---|---|---|
| `rodi.tyre.parse_tyre_code(text, *, element_id)` | A | code text | `TyreCodeResult(level=1)` |
| `rodi.tyre.read_sidewall(images, *, element_id, position=None)` | A | 1+ sidewall photos | `TyreCodeResult(level=2)` |
| `rodi.tread.measure_tread(images, *, element_id, position=None, zones=None)` | B | 1–3 tread photos of one tyre; `zones` = one `TreadZone \| None` per photo (D-044) | `TreadResult` |
| `rodi.damage.analyse_walkaround(video, *, element_id, kind=check_in)` | A | 360° video | `WalkaroundResult` |

`images` are `Path`s of files already on disk (the API saves uploads to `data/uploads/` first).
**They never raise on bad input**: they return a result with `status="unmeasurable"` or `"error"` and a
`reason`. Use the factories: `TreadResult.failed(element_id=..., status=Status.UNMEASURABLE, reason=..., method=...)`.

## 3. Rules every result follows (`Assessment` base)
| Field | Meaning |
|---|---|
| `status` | `ok` · `low_confidence` (value present, a human should check) · `unmeasurable` (no trustworthy value → manual entry) · `error` (processing failed) |
| `confidence` | 0–1, computed from evidence (never a hardcoded constant) |
| `needs_verification` | the UI must ask the receptionist; forced `true` for `low_confidence` |
| `flags` | list of `{code, message, field}`; codes in `FlagCode` (`blurry`, `glare`, `ocr_correction`, `near_threshold`...) |
| `reason` | human-readable; **required** when `unmeasurable`/`error` |
| `origin` | `auto` · `manual` (typed by the receptionist) · `mock` (must never reach a customer) |
| `meta` | `method`, `model`, `prompt_version`, `input_sha256`, `elapsed_s`, `created_at` (only place with timestamps) |

Unknown value → `null`, never a guess. Validation is strict: unknown fields are rejected, and derived fields
that contradict their inputs raise instead of being silently fixed. **To change a result use
`updated(result, field=value)`**: `model_copy(update=...)` skips validation and leaves derived fields stale.

### L1/L2 `TyreCodeResult`
`spec: TyreSpec` (`raw`, `normalized`, `width_mm`, `aspect_ratio`, `construction` R/D/B, `zr`, `rim_in`,
`load_index`, `load_index_dual`, `load_kg`, `speed_symbol`, `speed_kmh`, `speed_is_minimum`, `markings`
[`XL`, `M+S`, `3PMSF`...], `dot: {week, year, age_years, reference_date, ...}`), `transcription` (L1 input /
L2 verbatim read), `field_confidence` keyed by field path (`"dot.year"`), `source_files` (basenames only).

### L3 `TreadResult`
`zones`: exactly `inner`, `centre`, `outer` when `ok`/`low_confidence`. Each `ZoneDepth` has `depth_mm`
(stored at **0.1 mm**), `uncertainty_mm` (half-width of a ~90% interval, **required and > 0** for measured
zones, rounded **up** to 0.1 mm), `confidence`, `status`, `flags`. Enforced invariants:
- `ok` ⇒ all three zones `ok`. A zone may be `unmeasurable` only inside a `low_confidence` result.
- `needs_verification` must be `true` if any zone is low-confidence/unmeasured or its interval straddles a
  threshold (`zone.near_threshold`). This also covers rounding across a threshold (1.55 → 1.6).
- Derived: `min_mm`, `mean_mm` (measured zones), `category` (from `min_mm`, **only when all 3 zones are
  measured**, else `null`), per-zone `category`, `wear` (`even`, `inner_edge`, `outer_edge`, `both_edges`,
  `centre`, `unknown`).
Thresholds live **only** in contracts.py: `tread_category(mm)` → `illegal` < 1.6 ≤ `change` < 3 ≤ `plan` < 4 ≤ `ok`.
Out-of-range raw estimates: use `clamp_depth(raw)` and attach the returned `value_clamped` flag.

### L5 `WalkaroundResult`
`damages: [DamageItem]` with `damage_id` (stable) + `number` (pin), `zone: {part, side, detail_es}`
(`CarPart` mirrors RODI's "Zona" vocabulary), `damage_type`, `description_es`, `severity`, `confidence`,
`status` (`confirmed` = Confirmado / `pending_verification` = Pendiente de verificar), `seen` time ranges or
`seen_whole_video`, `evidence` (frame + normalised `bbox` + crop, best first), `diagram` pin (x 0 = car's left,
y 0 = front), `review` (`unreviewed`/`accepted`/`rejected`, set by the app, D-006). Plus `clean_zones`
("Sin daños apreciables en"), `unseen_zones` (honest coverage), `hero_frame`, `video` info.
`WalkaroundDiff` is ready for the check-in vs check-out stretch goal.

### Inspection (what the API stores and the reports render)
`Inspection{inspection_id, kind, created_at, vehicle{plate, make_model, colour, mileage_km, order_number},
tyres[{position, sidewall, tread}], walkaround, recommendations[AxleRecommendation], notes}`.
The plate is personal data: never log it, never send it to an AI service.
Manual entry = the same result model with `origin="manual"`, `method="manual"`.

## 4. Correction script (`python -m rodi.cli`), assumptions in D-010
```bash
python -m rodi.cli 1 "205/55 R16 91V" codes.txt          # one element per code / per non-empty line
python -m rodi.cli 2 photos/ --out outputs/l2            # one element per image (--group dir: per folder)
python -m rodi.cli 3 tyres/ --out outputs/l3             # one element per tyre (grouping rules below)
python -m rodi.cli 5 data/dataset/jordi.mp4              # one element per video
python -m rodi.cli schema                                # refresh docs/schema/ after a contract change
```
**L3 grouping (`--group auto`)**, per folder (searched recursively, hidden files skipped):
1. files named `<tyre>_<1-3 | a-c | inner | centre | outer>` → grouped by `<tyre>` (`FL_1.jpg`+`FL_2.jpg` → `FL`);
2. else a folder with ≤ 3 photos → one tyre named after the folder (`tyres/FL/1.jpg` → `FL`);
3. else one tyre per photo (`tyre_01.jpg` … `tyre_20.jpg` → 20 tyres).
Nested folders join the path (`set/car1/FL/` → `car1_FL`); duplicate ids get `_2`, `_3`. A folder named like its
photos' prefix is not doubled (`FL/FL_inner.jpg` → `FL`).

**L3 zone of each photo (D-044):** the last `_`/`-` token of the file name, with the `labels.csv` zone spellings
(`inner.jpg`, `FL_centre.jpg`, `FL-out.png` → inner/centre/outer; `FL_1.jpg` → none). When at least one photo of a
tyre is tagged, the CLI passes `zones=[...]` (one per photo, `None` for untagged ones) to `measure_tread`; otherwise
it calls without `zones` and L3 guesses the zone from the coin's position (reported `low_confidence`).

stdout = JSON Lines (one element per line, sorted keys); `--out DIR` also writes `DIR/<element_id>.json` +
`summary.json`. An element that crashes becomes `status: "error"`; exit code is 0 unless the invocation is
invalid. Position (`FL/FR/RL/RR`) is inferred from the element id. When RODI tells us their JSON format, only
`to_output()` in `rodi/cli.py` changes (adapter, D-004).

### 4.1 Canonical test set and one-command grading (D-018)
RODI left the format to us. Any D-010 layout still works; this is the one we document for graders:
```
testset/l1/codes.txt (+ labels.csv)   testset/l2/<id>.jpg (+ labels.csv)
testset/l3/<tyre_id>/inner.jpg centre.jpg outer.jpg (+ labels.csv: tyre_id,zone,depth_mm)   testset/l5/<id>.mp4 (+ <id>.txt)
python -m rodi.cli all testset/ --out results/
  -> results/lN/<id>.json, summary.json, results.csv (flat, empty = not measured), score.json (if labels)
```
Unmeasurable/error elements count as wrong in `score.json` and are listed apart. Columns and metrics: D-018.
`results.csv` has an `origin` column (`mock` rows are never real). Labels: `,` or `;`, decimal comma ok, ids
matched case-insensitively without extension; blank-cell rules in `tests/fixtures/testset/README.md`. Code: `rodi/scoring.py`.

## 5. HTTP API v1 (built in `rodi/api/`, D-011; update this table when it changes)
| Method | Path | Body → Response |
|---|---|---|
| GET | `/health` | → `{status, service, version, schema_version, mocks, mocked: [...]}` |
| POST | `/inspections` | `{vehicle?, kind?, notes?}` → 201 `Inspection` (FL, FR, RL, RR seeded, always sorted) |
| GET | `/inspections/{id}` | → `Inspection` |
| POST | `/inspections/{id}/tyres/{position}/sidewall` | multipart `files` 1–3 images (jpeg/png; HEIC → 415) → 202 `Job` |
| POST | `/inspections/{id}/tyres/{position}/tread` | multipart `files` 1–3 images, optional repeated `zones` (`inner\|centre\|outer`, same order as `files`, D-044; unknown → ignored, never 422) → 202 `Job` |
| POST | `/inspections/{id}/walkaround` | multipart `file` 1 video (mp4/mov) → 202 `Job` |
| GET | `/jobs/{job_id}` | → `Job` (`result` discriminated by `level`; `error.code=superseded` on DONE = re-GET the inspection) |
| POST | `/tyre-codes` | `{text, inspection_id?, position?}` → `TyreCodeResult` (L1, sync; stored in the sidewall slot only if ok/low_confidence) |
| PUT | `/inspections/{id}/tyres/{position}/sidewall` | manual `{text}` → `Inspection` (server parses; `origin=manual`) |
| PUT | `/inspections/{id}/tyres/{position}/tread` | manual `{inner_mm, centre_mm, outer_mm}` → `Inspection` (server sets uncertainty + `needs_verification`) |
| PATCH | `/inspections/{id}/damages/{damage_id}` | `{review, review_note?}` → `DamageItem` |
| GET | `/inspections/{id}/report?lang=es\|ca` | L4 customer report → HTML (A4 print CSS, CSP, `no-store`); `lang` default `es`, other → 422 `unsupported_language`; render failure → 500 `report_failed` |
| GET | `/inspections/{id}/report.pdf?lang=es\|ca` | → one-page A4 PDF, `attachment; filename="informe-<first 8 chars of id>.pdf"` (no plate) |
| GET | `/inspections/{id}/report.json?lang=es\|ca` | → `ReportView` (already localised text; recommendations computed on the fly, not stored) |
| GET | `/inspections/{id}/intake.json` | L5 intake sheet → `IntakeView` (Spanish text; never contains the signature image; includes `sheet_fingerprint`, `discarded_count` and, while the signature is valid, the customer name/observations: LAN-only demo, no authentication); no walkaround → 409 `no_walkaround`, failed → 409 `walkaround_unusable` |
| GET | `/inspections/{id}/diff/{checkin_id}` | L5 extra: this inspection's walk-around (check-out) vs an earlier one (check-in) → `WalkaroundDiff` (D-021 engine, D-035); unknown id → 404, missing walk-around → 409 `no_walkaround`, same id → 422 `same_inspection`; not comparable → 200 with `meta.extra.comparable=false` |
| GET | `/inspections/{id}/intake.pdf` | → multi-page A4 PDF, `attachment; filename="hoja-recepcion-<first 8 chars of id>.pdf"`; signature embedded only while valid (sheet unchanged since signing); render failure → 500 `report_failed` |
| PUT | `/inspections/{id}/conformity` | multipart `signature` (PNG ≤ 256 KB) + `accepted`, `sheet_fingerprint` (required: the `IntakeView.sheet_fingerprint` the customer saw; mismatch → 409 `sheet_changed`, nothing stored), `accepted_pending?`, `customer_name?`, `receptionist_name?`, `observations?` → `ConformityState` (ticks + names + signature stored atomically) |
| GET | `/inspections/{id}/conformity` | → `ConformityState` (never the PNG; it does include the names and observations, LAN-only demo without authentication; `valid=false` when the sheet changed after signing) |
| DELETE | `/inspections/{id}/conformity` | → `ConformityState` (idempotent clear) |
| GET | `/inspections/{id}/artifacts/{ref}` | → evidence JPEG, only refs referenced by this inspection's walkaround; any failure is the same 404 |
Errors: `ApiError{code, message, element_id}`. Element ids for API calls: `<inspection_id>_<position>`.

## 6. Changing the contract
Additive optional fields and new enum values: allowed with a heads-up (clients must tolerate unknown enum
values). Renaming/removing/changing meaning: `/contract-change` → new `D-NNN`, bump `SCHEMA_VERSION`,
regenerate `docs/schema/`, separate commit, tell the team to `git pull --rebase origin main`.

## 7. First steps per slot (M0, now)
**Everyone**
1. `git pull` · `source .venv/bin/activate && pip install -r requirements.txt -r requirements-dev.txt` ·
   `git config core.hooksPath .githooks` · copy your slot templates from `.claude/templates/`.
2. Check it works: `python -m pytest -q` and `python -m rodi.cli 3 <any .jpg> --mock`.
3. Write your name in the "Who is who" table of `docs/PLAN.md`. At H1.5 everyone helps B collect tread data (30 min).

**A — tyre data + CLI + L5 engine**
1. `rodi/tyre/__init__.py` exporting `parse_tyre_code` (L1 parser + `tables.py` load/speed tables) → the CLI
   picks it up automatically. Tests in `tests/tyre/`.
2. Real provider in `rodi/llm.py` (Gemini first, check the SDK docs), then `read_sidewall`.
3. `rodi/damage/` + `eval/l5_eval.py` against `data/dataset/*.txt`.

**B — tread depth (L3)**
1. `rodi/tread/__init__.py` exporting `measure_tread(images, *, element_id, position=None) -> TreadResult`
   (start by returning `TreadResult.failed(...)`; the mock disappears for L3 as soon as it exists).
   Keep heavy imports (`cv2`, models) importable on a clean machine: an import failure turns every L3
   element into `error`.
2. `docs/capture-protocol.md` v0: which 1–3 photos per tyre, which reference (coin/ruler), how inner/outer are
   identified in the photo, and the file layout (`<tyre_id>/` folder or `<tyre_id>_<n>.jpg`).
3. `data/own/tread/labels.csv` + `eval/l3_eval.py` (leave-one-tyre-out).

**C — API, app, reports**
1. `rodi/api.py` with `/health` and the endpoints above calling `get_services()`; jobs in memory to start.
2. Flutter project in `app/` hitting `/health` from the phone; Dart models from `docs/schema/*.json`.
3. Build the L4 report and L5 intake sheet against mock data: `python -m rodi.cli 3 ... --mock --out` and
   `python -m rodi.cli 5 any.mp4 --mock`. IDs containing `bad` (e.g. `FL_bad.jpg`) return `unmeasurable` to
   test the manual-entry screen. Never render a result with `origin="mock"` as real in the demo.
