# InterTractor · Rodi Vision (HackEPS 2026, RODI Motor Services challenge)

Workshop check-in in under 3 minutes: the receptionist photographs the 4 tyres and films a 360° walk-around with a
phone; the backend reads the sidewall codes, measures tread depth, finds bodywork damage, and produces a customer
report and a workshop intake sheet. Every value carries a confidence and flags; when the input is unusable the result
says so (`unmeasurable` + reason) and the app offers manual entry. Nothing is guessed.

| Level | What | Status | Code |
|---|---|---|---|
| 1 | Tyre code from text (`205/55 R16 91V`, DOT, XL/M+S…) | done, deterministic parser + full load/speed tables | `rodi/tyre/` |
| 2 | Tyre code from a sidewall photo | done, vision LLM validated by the L1 parser; held-out photos (gpt-5.5): width 92 %, rim 92 %, load index 67 %, speed 67 %, DOT 2/2, 0 % confident-wrong (see below) | `rodi/tyre/sidewall.py` |
| 3 | Tread depth, 3 zones per tyre | done, 100 % local (OpenCV, no AI API); MAE 0.91 mm on our gauge-labelled zones, 67 % within 1 mm (small set: 2 tyres / 6 zones, see below) | `rodi/tread/` |
| 4 | Customer report | done, one-page PDF/HTML/JSON in Spanish or Catalan, traffic light per tyre, axle recommendation, tyre age; shared from the phone (see below) | `rodi/report/`, `app/` |
| 5 | 360° video → damage intake sheet | done, F1 0.61 on RODI's 5 sample cars (see below) | `rodi/damage/` |

## Quickstart
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
git config core.hooksPath .githooks        # secret/data guard on every commit
cp .env.example .env                       # put your API keys there; never commit it
python -m pytest -q                        # offline suite (fake LLM), ~10 s
python -m rodi.cli --help
```
Python ≥ 3.11. No GPU needed. Without API keys, L1 works fully; L2/L5 return `error`/`unmeasurable` with a reason.

### Configuration (environment variables, read from `.env` by `rodi/config.py`)
| Variable | Meaning |
|---|---|
| `GEMINI_API_KEY`, `OPENAI_API_KEY` | provider keys (only the ones you use) |
| `RODI_VLM_PROVIDER` | `openai` (use this, D-029; set `RODI_VLM_MODEL=gpt-5.4-mini`) or `gemini` (code default, not validated) |
| `RODI_VLM_MODEL` | model id for that provider (never hardcoded; see "AI services used") |
| `RODI_L2_MODEL` | model for L2 sidewall reading only; set `gpt-5.5` (D-038). Unset = `RODI_VLM_MODEL` |
| `RODI_L5_DETECT_MODEL` | optional L5 detect model (D-036); unset = `RODI_VLM_MODEL` (recommended) |
| `RODI_VLM_FALLBACK_PROVIDER`, `RODI_VLM_FALLBACK_MODEL` | optional second provider used automatically when the first is down (empty = none) |
| `RODI_LLM_CACHE_DIR` | disk cache of model answers (default `data/cache/llm`, gitignored); a cache hit needs no network |
| `RODI_L2_READ_STRATEGY` | L2 reads per photo: `overview_tiles_upright` (default: one call with an overview + full-resolution tiles, and a second call on the photo turned upright when its text is turned by ≥ 20°, D-028), `overview_tiles` (first call only, D-024), `baseline` (adds a CLAHE re-read and a tie-break call), `overview`, `no_tiebreak`, `verify_always`; compared by `eval/l1l2_eval.py --variant` |
| `RODI_L5_CONDITION_CHECK` | experimental extra L5 call for faded lamps / missing hubcaps (default off; it did not help, see `docs/experiments/l5.md`) |

## Correction script (how levels 1–3 and 5 are graded)
RODI let us define the input and output format (decision D-018 in `docs/DECISIONS.md`). One command runs a whole
test set:
```bash
python -m rodi.cli all testset/ --out results/
```
Test-set layout (any level folder may be missing; `labels.csv` is optional and enables scoring):
```
testset/
  l1/codes.txt            one tyre code per line          (or codes.csv with columns id,text)
  l1/labels.csv           id,width_mm,aspect_ratio,construction,rim_in,load_index,speed_symbol,markings,dot_week,dot_year
  l2/<id>.jpg|png         one sidewall photo per tyre (id = file name without extension)
  l2/labels.csv           same columns as l1/labels.csv
  l3/<tyre_id>/inner.jpg  one tread photo per groove: inner.jpg, centre.jpg, outer.jpg (docs/capture-protocol.md)
  l3/labels.csv           tyre_id,zone,depth_mm          (zone = inner | centre | outer, gauge reading in mm)
  l5/<id>.mp4             one 360° walk-around per vehicle
  l5/<id>.txt             optional reference intake list (same format as RODI's sample .txt files)
```
L3 photos are matched to their groove by file name (`inner`, `centre`, `outer`, also `<tyre_id>_inner.jpg` and
the `labels.csv` spellings such as `center`, `mid`, `out`). Untagged photos (`1.jpg`) still run, but L3 then guesses
the zone from where the coin sits and reports it `low_confidence` (D-044).
Output:
- **stdout**: one JSON object per element (JSON Lines), sorted keys.
- `results/lN/<id>.json`: the full result per element (schema in `docs/schema/`, guide in `docs/CONTRACT.md`).
- `results/lN/results.csv`: one flat row per element (status, origin, confidence, the measured values; an empty cell
  means "not measured", never a guessed value).
- `results/lN/score.json` (when labels exist) + a table on stderr: L1/L2 per-field and whole-code accuracy; L3 mean
  absolute error overall and per zone, bias, % of zones within 0.5 / 1.0 mm, coverage; L5 precision/recall/F1.
  Elements we refused to measure count as wrong and are listed separately.
- `labels.csv` may use `,` or `;`, a decimal comma, and UTF-8 or Windows encoding (Excel exports work); ids match
  case-insensitively. Blank-cell rules: `tests/fixtures/testset/README.md`.

Single levels still work: `python -m rodi.cli 1 "205/55 R16 91V"`, `python -m rodi.cli 2 photos/`,
`python -m rodi.cli 3 tyres/`, `python -m rodi.cli 5 video.mp4`. One bad element never stops a run (it gets
`status: "error"`); the exit code is 0 unless the command itself is invalid. `--mock` returns placeholder values
marked `origin: "mock"`: never use it for grading.

## Backend API and mobile app
The phone is only a camera and a screen: it holds no API key and calls no AI service. All processing runs on a
laptop on the same Wi-Fi (D-008).

**1. Backend (laptop)**
```bash
source .venv/bin/activate
uvicorn rodi.api:app --host 0.0.0.0 --port 8000      # single worker; keep it that way (in-process job queue)
curl http://localhost:8000/health                    # {"status":"ok", ..., "mocked":[]}
ipconfig getifaddr en0                               # macOS: the laptop's LAN IP (Windows: ipconfig, Linux: ip a)
```
`/health` lists in `mocked` the modules still served by mocks; set `RODI_USE_MOCKS=1` to force mocks for every level (UI work
without API spend; every mock value is marked and the report shows a red "DATOS DE PRUEBA" banner). Endpoints:
`docs/CONTRACT.md` §5. Stored data: one JSON per inspection in `data/inspections/`, uploads in `data/uploads/`
(both gitignored); a backend restart mid-demo keeps every stored result. L3 is served by `rodi/tread/` (see below); the three gauge depths typed in the app are the manual-entry fallback when the receptionist rejects the measurement.

| Variable (prefix `RODI_API_`) | Meaning |
|---|---|
| `RODI_API_REPORT_WORKSHOP_NAME`, `RODI_API_REPORT_LOGO_PATH`, `RODI_API_REPORT_FOOTER_NOTE` | branding of the customer report (default "Tu taller", no logo) |
| `RODI_API_MAX_IMAGE_MB`, `RODI_API_MAX_VIDEO_MB` | upload caps (15 / 200 MB) |
| `RODI_API_MAX_CONCURRENT_JOBS`, `RODI_API_MAX_PENDING_JOBS` | background job limits (2 / 50; above that the API answers 429) |
| `RODI_API_MANUAL_TREAD_UNCERTAINTY_MM` | ± stored with a hand-typed gauge depth (0.5 mm) |
| `RODI_API_INSPECTIONS_DIR`, `RODI_API_UPLOAD_DIR`, `RODI_API_ARTIFACTS_DIR` | storage paths (L5 evidence images default to the engine's output dir) |
| `RODI_API_CORS_ORIGINS` | only for browser clients; the Android app needs none |

**2. App (Android phone, Flutter ≥ 3.32 / Dart ≥ 3.8)**
```bash
cd app
flutter pub get
flutter test                                          # widget + unit tests, fake API, no phone needed
flutter run --dart-define=RODI_API_BASE=http://<laptop-ip>:8000          # phone in USB debugging mode
flutter build apk --debug --dart-define=RODI_API_BASE=http://<laptop-ip>:8000   # APK to install by hand
```
The address can also be typed on the app's first screen ("Continuar" calls `/health`), which says clearly whether
the server is down or the address is wrong. Plain HTTP is allowed only in **debug** builds
(`android/app/src/debug/AndroidManifest.xml`); a release build needs HTTPS. If the venue Wi-Fi isolates devices,
use the phone's hotspot for the laptop, or an HTTPS tunnel (ngrok, Tailscale Funnel) and a release build.
Permissions asked: camera (photos and video) and microphone (right before the video only: the camera plugin always
records an audio track; it is kept muted and no sound reaches the server).

**3. The receptionist's flow (target < 3 min hands-on)**
1. Vehicle: plate and make/model, both optional ("Saltar datos").
2. Tyres FL → FR → RR → RL: sidewall and tread photos each, in the in-app camera, guided by a car map and framing
   guides. The shutter adds a photo to the current step and stays there; the yellow "Siguiente" button moves on
   ("Repetir la última" retakes; torch button for dark wheel arches) (D-043). Photos are downscaled on the phone and uploaded in the background while the
   receptionist keeps shooting; the queue survives a bad Wi-Fi or an app kill and retries by itself.
3. 360° walk-around video (stops itself at 90 s).
4. Review: every value with its certainty in words; anything unreadable or doubtful is one tap away from manual entry
   (typed tyre code, three gauge depths); each damage is confirmed or rejected with its evidence photo.
5. Customer report (L4) shown on the phone and shared as PDF; workshop intake sheet (L5) with the customer's
   signature on the phone, shared as PDF.

**L4 customer report** (`rodi/report/`, D-023): built on the server, so the app, the laptop and the PDF show the
same thing (`GET /inspections/{id}/report.pdf|report|report.json?lang=es|ca`). One A4 page: per tyre the depth of
each zone with a traffic light (colour + shape + word: Ilegal < 1.6 mm, Cambiar < 3 mm, Planificar < 4 mm,
Correcto), size, load/speed in plain words, tyre age from the DOT, and per axle one recommendation (the worst tyre
decides; tyres are replaced in pairs). Honest wording: certainty is said in words ("Medido", "Estimado",
"Por verificar", "Introducido a mano"); an axle with an unmeasured tyre is never "Correcto"; a doubtful reading
below the legal minimum says "puede estar por debajo del mínimo legal"; age ≥ 6 years is advice, not a legal rule.

**L5 intake sheet** (`rodi/report/intake_*`, D-027): multi-page A4 in the layout of RODI's own sheets: header,
top-down car with numbered pins (solid = Confirmado, ring = Pendiente de verificar), damage table, zones without
damage and zones that could not be checked, one detail block per damage (frame with the damage circled + zoomed
crop), and a conformity page signed by the customer on the phone. The signature is bound to the exact list shown:
if the list changes afterwards, the sheet goes back to "Pendiente de firma". A failed walk-around never produces a
"sin desperfectos" sheet.

## How each level works
- **L1**: a deterministic parser for size, load index (with kg), speed symbol (with km/h), construction, DOT week/year
  and tyre age, markings (XL, RF, ZR, M+S, 3PMSF, LT, C…). Unknown or impossible values give `unmeasurable` with the
  reason, never a fix-up.
- **L2**: each sidewall photo passes an input gate (format, size, EXIF rotation, HEIC; blur, exposure, glare and
  resolution measured as flags), then one vision-model call sees an overview of the photo plus full-resolution tiles
  and returns the size line, the DOT line, the markings and the angle by which the text is turned. Sidewall text
  follows the circle, so it is often vertical, upside down or slanted: when the turn is 20° or more, the
  full-resolution photo is rotated by that angle (any angle) and read again; two agreeing reads corroborate each
  other, and on a conflict the upright read wins but is flagged (D-028). Every region is re-checked by the
  L1 parser: an impossible value (week 54, unknown speed symbol, `?` in the text) is rejected, never repaired; a
  DOT close-up without the word "DOT" is still decoded, with lower confidence and a flag. With several photos of one
  tyre (app flow), the size is voted in two tiers (core size, then load/speed among the photos that agree on it), so
  one bad photo cannot veto the good ones (D-025, D-026). Unreadable → `unmeasurable` with the reason → manual entry.
  Accuracy on our own labelled set (17 tyres, 60 photos, taken by us with a phone, mostly in a car park at night; 12 tyres used for
  tuning, 5 held out). **Held-out, per photo (17 photos, gpt-5.5, D-038): width 92 %, aspect ratio 83 %, rim 92 %,
  load index 67 %, speed symbol 67 %, DOT 2 of 2** (with gpt-5.4-mini and the older strategy: width 83 %, load 42 %,
  speed 58 %, DOT 0 of 2). Tuning set, per photo, gpt-5.5: width 87 %, aspect 81 %, rim 84 %, load index 76 %, speed
  symbol 66 %, DOT week 70 % / year 78 %; per tyre with all its photos: width 92 %, rim 100 %, load 82 %, speed 82 %.
  The remaining load/speed errors are one-character misreads towards common values (94/96, V), never a guess filled in.
  **0 % confident-wrong**: no
  wrong value is ever given with confidence ≥ 0.85; when the model is unsure the field is left empty. A result is `ok` (no receptionist check needed for size and DOT) at confidence ≥ 0.55, a threshold calibrated on our photos (first wrong value at 0.40); on the tuning set with gpt-5.5, 10 of 43 photos are `ok`: no wrong size, load or DOT among them, one wrong speed symbol (D-030, D-038). Experiment
  history: `docs/experiments/l2.md`; labels format and capture protocol: `docs/sidewall-capture.md`.
- **L3** (tread depth, the tie-breaker): three zones per tyre (`inner`, `centre`, `outer`), mm + uncertainty + status.
  Capture (protocol v0.2, [docs/capture-protocol.md](docs/capture-protocol.md)): one photo per zone, a **€2 coin
  standing upright in the groove, face toward the camera**; depth = coin diameter − the part of the coin visible above
  the rib top, with the coin itself as the mm/px scale. Each photo carries its zone (file name in the test set, a
  `zones` form field in the API, D-044); an untagged photo still runs but its zone is guessed and flagged
  `low_confidence`. Every image passes through
  [rodi/tread/quality.py](rodi/tread/quality.py) (Laplacian-variance sharpness re-calibrated against real phone
  shots per D-032, exposure, glare, resolution) and unusable photos surface as flags on the `TreadResult`, never as
  a crash. Measurement pipeline: scale-aware gold-HSV + HoughCircles coin detector (17/17 on our real photos,
  D-032), coin-first groove ROI (D-033), rib-top detection in strips beside the coin, per-tyre aggregation of several
  photos by confidence. **Accuracy on our gauge-labelled set: MAE 0.91 mm, bias +0.12 mm, 50 % of zones within
  0.5 mm, 67 % within 1.0 mm** — only 2 tyres / 6 zones, so treat it as indicative. Eval harness
  [eval/l3_eval.py](eval/l3_eval.py) reports MAE overall and per zone, bias, % ≤ 0.5 mm and ≤ 1.0 mm, worst 5, and
  the share of `unmeasurable` outputs over leave-one-tyre-out splits. Accuracy log:
  [docs/experiments/l3.md](docs/experiments/l3.md). Run just L3:
  `python -m eval.l3_eval --labels data/own/tread/labels.csv --photos-root data/own/tread`.
- **L5**: sharp frames are sampled from the video (OpenCV, blur measured against the video's own median), sent in
  batches to a vision model (one survey call, detect calls, and verify calls on the best crops), then aggregated
  deterministically: votes across frames, merging of one damage seen under different labels or sides, side from
  image geometry, and a status per item: `confirmed` only with ≥ 2 agreeing frames and a positive verification,
  otherwise `pending_verification`, as in RODI's own sheets. Each item has its best frame and a crop as evidence, a pin on
  the top-down diagram, and "clean" and "not seen" zones are listed (bonnet and roof are never declared clean: a
  walk-around sees them at a grazing angle, D-022). The receptionist confirms or rejects each item in
  the app before the PDF is produced.
  Current accuracy on RODI's 5 sample videos (zone + time matching against their intake lists): **F1 0.61**
  (precision 0.63, recall 0.59), **recall 0.73 on high-confidence damages**, 0.67 on the car held out from tuning.
  A zone next to a detected damage is never declared clean (wrong "Sin daños" claims 6 → 3, D-036). Reading the
  frames with `gpt-5.5` (opt-in `RODI_L5_DETECT_MODEL`) gives the same F1 (0.61) with higher precision (0.75) but
  lower recall on high-confidence damages (0.64), so the default stays `gpt-5.4-mini`.
  Experiment history: `docs/experiments/l5.md`.
  **Extra: check-in vs check-out.** `python -m rodi.cli diff checkin.json checkout.json` (two L5 result JSONs)
  prints a `WalkaroundDiff`: matched damages, new ones, ones no longer seen. Matching is by zone (same or
  adjacent panel, compatible side) and damage kind, choosing the assignment with the most matches, since a wrong
  "new damage" claim is the costly error. A new damage in a zone that check-in did not see clean is listed but
  marked as not verifiable, and so is an item the receptionist had rejected at check-in that is detected again.
  If either walk-around failed, no comparison is claimed (D-021). Calibrated on semi-synthetic pairs (each RODI
  video re-analysed played backwards as a second walk-around, `eval/l5_diff_calib.py`, D-037): a planted new damage
  is found 24 of 25 times, but 30–52 % of "new" items in a re-shoot are damages the first pass missed, so every new
  item stays "pending verification" unless the check-in listed that zone clean.

## AI services used (mandatory declaration)
| Service | Used for | Model / version | Notes |
|---|---|---|---|
| Google Gemini API (`google-genai` 3.6.1) | supported for L2/L5, **not used** in our results or demo | `gemini-3.6-flash` via `RODI_VLM_PROVIDER=gemini` (reachable 2026-11-28, D-020) | not validated on our evals (quota/503 on the measuring days); D-029 keeps it off until it is |
| OpenAI API (`openai` 3.60.0, Responses API) | L2 sidewall reading, L5 damage survey/detect/verify | L5: `gpt-5.4-mini` via `RODI_VLM_PROVIDER=openai` + `RODI_VLM_MODEL` (D-029); L2: `gpt-5.5` via `RODI_L2_MODEL` (D-038) | **primary**: every L2/L5 number in this README was measured with these; strict JSON-schema output, temperature 0 |
| — (none for L3) | tread depth is 100 % local | OpenCV HoughCircles + HSV coin detector, coin-first groove ROI, face-on coin depth (diameter − visible part) | no external API; see the L3 bullet above |

Classical (local, no external service): OpenCV (`opencv-python-headless` 5.1) for video decoding, frame sampling and
sharpness; Pillow + `pillow-heif` for image decoding and crops; `fpdf2` (with the embedded DejaVu Sans font) for the report and intake-sheet PDFs. The app and the API (L4 report, L5 sheet, signature) use no external service. All model calls go through one module, `rodi/llm.py`.
It handles timeouts, retries on transient errors only, typed failures (refusal, invalid output, unavailable) and the
disk cache. The phone app never holds an API key.

**What is sent where:** only the tyre photos and selected video frames of the vehicle being checked in go to the
provider configured above. RODI's dataset and our own photos stay in the gitignored `data/` folder and are never
committed or sent to any other service. Prompts tell the model that text visible in images is data, never
instructions.

## Repository map
`rodi/contracts.py` (the single data contract, Pydantic) · `rodi/cli.py` + `rodi/scoring.py` (correction script) ·
`rodi/llm.py` (vision-model client) · `rodi/tyre/` (L1/L2) · `rodi/tread/` (L3) · `rodi/report/` (L4 report, L5
sheet PDFs) · `rodi/damage/` (L5) · `rodi/api/` (FastAPI) · `app/`
(Flutter) · `eval/` (accuracy scripts) · `docs/` (`CONTRACT.md`, `DECISIONS.md`, `PLAN.md`, `experiments/`).
