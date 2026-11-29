# DECISIONS — Rodi Vision

> **Append-only** log of choices that affect more than one person or are hard to undo. Read it before working.
> Add new entries at the bottom with the next number; never rewrite old ones — supersede them with a new entry
> ("Supersedes D-00X") and mark the old one's Status line.

Template:
```
## D-NNN · <short title>
- **When / who:** <day HH:MM> · <slot A/B/C>
- **Status:** active | superseded by D-NNN
- **Decision:** <what we do>
- **Why:** <reason>
- **Alternatives:** <what we rejected>
- **Impact:** <who/what must change>
```

---

## D-001 · Stack: FastAPI backend + Flutter app
- **When / who:** Sat, kickoff · team
- **Status:** active
- **Decision:** Python package `rodi/` with a FastAPI server; Flutter mobile app. The phone is the camera, compute runs on a laptop or cloud.
- **Why:** CV/AI tooling is in Python; RODI allows the phone to be just a camera; Flutter gives a real mobile app for the demo.
- **Alternatives:** mobile web (less polish), full JS (worse CV tooling).
- **Impact:** C owns `rodi/api.py` + `app/`; everyone else exposes plain Python functions.

## D-002 · AI providers
- **When / who:** Sat, kickoff · team
- **Status:** active
- **Decision:** Gemini as default vision model (native video input with timestamps for L5); OpenAI as alternative; local models (PaddleOCR/Tesseract, YOLO, Ollama) allowed as fallback. Every service used goes in the README.
- **Why:** team has access to Gemini + OpenAI; RODI allows any AI API if declared.
- **Alternatives:** local-only (lower accuracy on OCR and damage).
- **Impact:** keys in `.env` (`GEMINI_API_KEY`, `OPENAI_API_KEY`), never committed.

## D-003 · Team split A/B/C and path ownership
- **When / who:** Sat, kickoff · team
- **Status:** active
- **Decision:** A = contracts/CLI + L1/L2 + L5 engine; B = L3 only; C = API + Flutter + L4 + L5 UI/PDF + demo. Ownership table in `docs/PLAN.md`.
- **Why:** L3 is worth 300 pts and breaks ties → one person full time; one owner per path avoids merge conflicts.
- **Impact:** see PLAN.md.

## D-004 · `rodi/contracts.py` is the single interface
- **When / who:** Sat, kickoff · team
- **Status:** active
- **Decision:** Pydantic models in `rodi/contracts.py` define every input/output (TyreSpec, TreadResult, DamageItem, Inspection…). The CLI and API serialize from these. If RODI's required JSON differs, add an adapter in `rodi/cli.py`; don't reshape the models.
- **Why:** lets all three build against mocks from H1.5 without waiting on each other.
- **Impact:** changes to contracts need a new entry here + a heads-up to the team.

## D-005 · Data stays out of git
- **When / who:** Sat, kickoff · team
- **Status:** active
- **Decision:** RODI data (`data/dataset/`) and our own photos/labels (`data/own/`) live in gitignored `data/`, shared via team drive.
- **Why:** RODI forbids publishing their data; videos show real licence plates.

## D-006 · L5 reports confidence; receptionist confirms
- **When / who:** Sat, kickoff · team
- **Status:** active
- **Decision:** each detected damage carries a confidence; high → "Confirmado" candidate, low → "Pendiente de verificar". The app lets the receptionist confirm/reject with one tap before the PDF.
- **Why:** subtle damage is hard even for humans; RODI's own sample PDFs use exactly these two states.
- **Impact:** `DamageItem` needs `confidence` + `status`; C builds the confirm UI.

## D-007 · Claude Code agent system and guardrails (`.claude/`)
- **When / who:** Sat · proposed by the slot that added `.claude/` (review at the next sync)
- **Status:** active
- **Decision:** every teammate uses the shared `.claude/` setup. The main session orchestrates 16 subagents with a model per job (Opus: planner, reviewer, debugger, L3 and L5 experts; Sonnet: implementer, tests, security, perf, L1/L2, vision-client and UX experts; Haiku: scout, test-runner, dataset-curator, docs). The protocol is in `.claude/rules/agent-workflow.md`; slash commands are `/task`, `/audit`, `/preflight`, `/eval-l3`, `/eval-l5`, `/experiment`, `/handoff`, `/contract-change`. The hooks block reading or writing secrets, committing `data/` or keys, force-push and skipping git hooks, and they ask before an edit outside your slot's paths (`RODI_OWNED_PATHS`). Conventions: task plans and handoffs go in `.work/` (gitignored); accuracy logs go in `docs/experiments/l<N>.md`; vision calls go through `rodi/llm.py` (A); scorers are `eval/l1l2_eval.py`, `eval/l3_eval.py`, `eval/l5_eval.py`; tool config lives in `pyproject.toml` (ruff, mypy, pytest) and dev tools in `requirements-dev.txt`.
- **Why:** three parallel Claudes need the same quality bar and the same guardrails without spending tokens on re-orientation. Path-scoped rules load the spec for a level only when it is being worked on.
- **Alternatives:** one shared CLAUDE.md only (more tokens per session, no enforcement).
- **Impact:** each person copies their slot templates from `.claude/templates/` (see `.claude/README.md`) and runs `git config core.hooksPath .githooks` once.

## D-008 · How the app reaches the backend (demo network)
- **When / who:** Sat, M0 · C
- **Status:** active
- **Decision:** the API runs on a laptop with `uvicorn rodi.api:app --host 0.0.0.0 --port 8000`; the Android app
  (demo phone is Android) calls it over the LAN. The base URL is set at build time with
  `--dart-define=RODI_API_BASE=http://<laptop-ip>:8000` and can be edited on the app's first screen. Plain HTTP is
  allowed **only in debug builds** (`android/app/src/debug/AndroidManifest.xml`); release builds stay HTTPS-only.
  API settings use env vars with prefix `RODI_API_` (`rodi/api/settings.py`), e.g. `RODI_API_CORS_ORIGINS`.
- **Why:** fastest working setup on the hackathon Wi-Fi; no keys or model calls on the phone (security rules).
- **Alternatives:** HTTPS tunnel (ngrok/Tailscale Funnel) — fallback if the venue Wi-Fi isolates clients.
- **Impact:** domain modules (A, B) only need to expose Python functions; C wires them into `rodi/api/`.
  `rodi/__init__.py` was created by C as an empty package marker (A owns the rest of `rodi/`).

## D-009 · Contract v1.0 (`rodi/contracts.py`, schema `1.0`)
- **When / who:** Sat · A
- **Status:** active
- **Decision:** one result model per level, all sharing the `Assessment` envelope (`status`, `confidence`, `needs_verification`, `flags[{code,message,field}]`, `reason`, `origin` auto/manual/mock, `meta`): `TyreCodeResult` (L1/L2, `spec: TyreSpec` with nested `dot`), `TreadResult` (L3, 3 `ZoneDepth`s, stored at 0.1 mm, derived `min_mm`/`mean_mm`/`category`/`wear`), `WalkaroundResult` (L5, `DamageItem` with structured `CarZone{part, side, detail_es}`, RODI `Estado` as `status`, app `review` separate, evidence frames + normalised bbox, diagram pin, clean/unseen zones), `WalkaroundDiff` (stretch), `Inspection` (vehicle + 4 tyres + walk-around + axle recommendations), `Job`/`ApiError` for the API. Traffic-light thresholds and wear heuristic live only in contracts.py. Strict validation (`extra="forbid"`; inconsistent derived values raise; results are changed with `updated()`, not `model_copy`). L3 honesty enforced: measured zones need `uncertainty_mm > 0` (rounded up), `ok` needs 3 ok zones, `needs_verification` required near thresholds or with doubtful zones, `category` only with 3 measured zones. Evidence refs cannot contain `..`. Module functions are `Protocol`s: `rodi.tyre.parse_tyre_code`, `rodi.tyre.read_sidewall`, `rodi.tread.measure_tread`, `rodi.damage.analyse_walkaround`; they return `status=unmeasurable/error` instead of raising. JSON Schemas exported to `docs/schema/` for the Flutter app (a test fails if they are stale). Guide: `docs/CONTRACT.md`.
- **Why:** one honest-uncertainty shape everywhere lets the CLI, API, reports and app be generic; strictness catches producer bugs early; structured zones make L5 eval matching and diagram pins possible without string parsing.
- **Alternatives:** flat dicts per level (no validation); free-text zones (hard to evaluate/map); separate L1/L2 models (same data, double work).
- **Impact:** B implements `measure_tread` returning `TreadResult`; C builds API/app/reports on `Inspection`, `Job` and `docs/schema/`; additive fields are free, anything else bumps `SCHEMA_VERSION` (see CONTRACT.md §6).

## D-010 · Correction-script I/O and mock fallback while RODI staff are unavailable
- **When / who:** Sat · A
- **Status:** active, input rules confirmed and extended by D-018 (RODI: formats are ours to choose)
- **Decision:** `python -m rodi.cli <1|2|3|5> <inputs...> [--out DIR] [--group file|dir|auto] [--kind] [--mock]`. L1: each argument is a code, a `.txt` gives one code per line. L2: one element per image. L3: one element per tyre, per folder searched recursively: `<tyre>_<1-3|a-c|inner|centre|outer>` files grouped by prefix, else a folder of ≤ 3 photos = one tyre, else one tyre per photo; nested ids join the path (`car1_FL`). L5: one per video. Output: JSON Lines on stdout + optional `DIR/<element_id>.json` and `summary.json`; the model JSON is the output format, with `to_output()` in `rodi/cli.py` as the only adapter point. `rodi/services.py` uses a real module function if it exists, else `rodi/mocks.py` (deterministic, `origin=mock`, ids containing `bad` → `unmeasurable`); a real module that fails to import yields `error` results, never mocks. The CLI emits mock values only with `--mock`; `RODI_USE_MOCKS=1` forces mocks for the API/UI. Runtime deps pinned in `requirements.txt`.
- **Why:** RODI staff were not available to give the official schema/test-set format; these defaults accept every plausible layout (files, folders, prefixes) and keep the adapter in one function. The registry lets all three slots integrate from minute one.
- **Alternatives:** wait for RODI (blocks everyone); a fixed input manifest format (would fail if their test set looks different).
- **Impact:** B's capture protocol must name files/folders per tyre compatibly (folder or `<tyre_id>_<n>`). Ask RODI the open questions when they are back and record the answers as a new entry.

## D-011 · HTTP API v1: inspection-centric, background jobs, server-built manual edits
- **When / who:** Sat, M0 · C
- **Status:** active
- **Decision:** the app works on one `Inspection` per vehicle (`POST /inspections` seeds FL/FR/RL/RR). Each slot
  (`<pos>.sidewall`, `<pos>.tread`, `walkaround`) takes an upload that becomes a background `Job` (`GET /jobs/{id}`);
  the newest writer of a slot wins (late or superseded jobs are dropped, flagged `error.code=superseded`), and a failed
  retake never overwrites a good value. Manual edits are built on the server from typed fields only (`PUT …/sidewall
  {text}`, `PUT …/tread {inner_mm, centre_mm, outer_mm}` with `manual_tread_uncertainty_mm`=0.5, to agree with B);
  mock data can never be stored as manual. L5 items get `PATCH …/damages/{id}` confirm/reject (D-006). Storage: one
  JSON file per inspection in `data/inspections/` with a history of replaced values; uploads in `data/uploads/<id>/`
  (magic-byte MIME, size caps, request-size limit, server filenames). Single uvicorn worker. Full table: CONTRACT.md §5.
- **Why:** the reports (L4/L5) need everything about one car together; the receptionist keeps shooting while AI
  runs (< 3 min); honest uncertainty survives manual entry; a restart mid-demo loses nothing.
- **Alternatives:** stateless per-level endpoints (app stitches results); waiting for each result (too slow);
  client-sent result models for edits (let mock values pass as manual); SQLite (overkill).
- **Impact:** A/B need nothing new (functions via `rodi/services.py`). B: confirm the 0.5 mm manual gauge
  uncertainty. C's Flutter app builds on this table.

## D-012 · L1 tyre-code parser: status policy, reference date, scope
- **When / who:** Sat · A
- **Status:** active (revisit when RODI answers the L1 open questions)
- **Decision:** `rodi.tyre.parse_tyre_code` (registry entry point) wraps the pure `decode_tyre_text` (reused by L2 to validate VLM reads). Status: `ok` only when size + load + speed parse cleanly with no blocking flag and computed confidence ≥ `policy.OK_MIN_CONFIDENCE`; missing load/speed, OCR corrections (`ocr_correction` per fixed char), ambiguous/conflicting text → `low_confidence`; **DOT-only input → `low_confidence` with a spec holding only `dot`** (+ `field_missing` size), so week/year still reach the grader; no size and no dated DOT → `unmeasurable`. Out-of-range values become `null` + `out_of_range`, never clamped. A DOT needs the `DOT` keyword; 3-digit (pre-2000) DOT → `year=null` + `dot_ambiguous`; weeks 1–53 accepted in any year (manufacturer calendars, not strict ISO). `age_years` uses a `reference_date` parameter defaulting to today; the date used is written to `dot.reference_date` and `meta.extra.reference_date`. Canonical `normalized` = `[LT|T|P]W/A {R|ZR|D|B}RIM[C] LI[/LI2]S` (speed `(Y)` as `96(Y)`), markings and DOT excluded; produced only by `render_normalized`. Non-metric/flotation sizes (`31x10.50R15`) are out of scope → flagged, not decoded.
- **Why:** honest uncertainty without discarding usable partial reads; deterministic output per run day without touching `rodi/config.py` or the `TyreCodeParser` protocol.
- **Alternatives:** DOT-only → `unmeasurable` (loses week/year); pinned reference date via Settings/CLI flag (needs a config/protocol change; revisit if RODI grades `age_years`); strict ISO week-53 check (would reject real codes).
- **Impact:** C (report/app): `low_confidence` L1 results need the manual-check UI; `age_years` is relative to `dot.reference_date`. L2 must call `decode_tyre_text` on VLM transcriptions.

## D-013 · Vision-model client (`rodi/llm.py`)
- **When / who:** Sat · A
- **Status:** active (model id pending human smoke test)
- **Decision:** One provider-neutral `VisionLLM.generate_structured` (sync v1) with `CachedVisionClient` base; adapters in private `rodi/_llm_gemini.py` (google-genai 3.6.1) and `rodi/_llm_openai.py` (openai 3.60.0, Responses API strict json_schema), SDKs imported lazily only there. Model id only from `RODI_VLM_MODEL` (proposed `gemini-3.6-flash`, unverified until `python -m pytest -m llm -q` passes; then record the final id here/README). Disk cache in `data/cache/llm/` keyed by provider, model, prompt version, prompt-text hash, schema, params, image hashes; atomic writes; corrupt entries ignored. Timeout 60 s; our single retry layer (≤ 3 attempts, backoff) on transient errors only (SDK retries off). Errors: `ProviderRefusalError` (safety/refusal) and `LLMOutputInvalidError` (schema-invalid after one corrective retry), both `ExternalServiceError`; messages carry class/status only. Gemini: temperature 0, sanitised JSON schema; OpenAI: no `temperature` (reasoning models reject it), range keywords stripped for strict mode (Pydantic re-validates).
- **Why:** one place for keys, cost, caching and failure mapping; reproducible demo runs via cache.
- **Alternatives:** provider SDK calls inside each module (duplicated error/secret handling); async now (not needed until L5).
- **Impact:** every module calls `get_llm_client()`; L5 (A) reuses it. README must list Gemini/OpenAI (M4).

## D-014 · L2 sidewall reader policy
- **When / who:** Sat · A
- **Status:** active (thresholds are guesses until calibration on our photos)
- **Decision:** `rodi.tyre.read_sidewall` (now served by the registry; L2 no longer mocked). Per image: input gate (magic bytes, ≤ 50 MB, ≤ 100 Mpx, EXIF transpose, HEIC) → quality flags; unusable image → no model call, `unmeasurable`. Read 1 = overview + 4 full-res tiles; read 2 = CLAHE view; read 3 = sharpened grey view only on a size/DOT conflict; ≤ 3 calls/image, identical requests never vote twice. Every region is validated by `decode_tyre_text` (D-012). **`ok` needs 2 agreeing reads** (`CONFIRM_READS_FOR_OK = 2`), so a clean photo costs 2 calls; one uncorroborated read is capped at `low_confidence`. Conflicts without a 2-of-3 majority → field `null` + `reads_disagree`. Markings: intersection across reads (disagreement flagged, non-blocking). Image-quality flags lower confidence. Provider refusal → `llm_refused`; failure → `error` + `llm_failed`; invalid output → `unmeasurable`. No key → `error` per element, exit 0. Labels format and metrics: `eval/l1l2_eval.py`; capture protocol: `docs/sidewall-capture.md`.
- **Why:** self-reported model confidence is uncalibrated; corroboration is the cheapest guard against confident hallucinations (processing time is not graded).
- **Alternatives:** single read (half the cost, more confident-wrong outputs); always 3 reads (cost).
- **Impact:** C: L2 `low_confidence` results need the manual-check UI; API calls cost ~2 VLM calls per sidewall photo. Revisit `CONFIRM_READS_FOR_OK` after the eval.

## D-015 · Automatic vision-provider fallback (Gemini → OpenAI)
- **When / who:** Sat · A
- **Status:** active
- **Decision:** Optional `RODI_VLM_FALLBACK_PROVIDER` / `RODI_VLM_FALLBACK_MODEL` (Settings). `get_llm_client()` then returns a `FallbackVisionClient`: on a primary service failure the call goes to the fallback; refusals and invalid output are never re-asked elsewhere. Circuit breaker: primary skipped for `FALLBACK_COOLDOWN_S` (300 s) after exhausted transient retries or 2 consecutive failures; if the fallback fails during cooldown the primary is probed once. Thread-safe (lock + per-thread "who answered"); `read_sidewall` uses one process-wide default client (restart to pick up `.env` changes). Results record the answering model in `meta.model` and `meta.extra.fallback_used=true` when the fallback answered. Verified live 2026-11-28: every Gemini flash model returned 503/504 ("high demand"); `openai` / `gpt-5.4-mini` passed both smoke tests (incl. the real `SidewallRead` strict schema) and an end-to-end L2 CLI run (correct `205/55 R16 91V XL`, DOT 34/2023, 2 calls). Primary stays Gemini `gemini-3.6-flash` (D-013) until it is reachable and evaluated.
- **Why:** a provider outage during the demo or the graded run must not zero L2; processing time is not graded.
- **Alternatives:** manual `.env` switch (slow, error-prone under pressure); OpenAI as primary (not yet compared on our photos).
- **Impact:** C/API: reuse one client per process; reports can show which model read a tyre. README must list both services (M4). Compare both models on `eval/l1l2_eval.py` once photos exist and pick the primary by accuracy.

## D-016 · L5 engine v1: selected frames → survey/detect/verify calls → deterministic aggregation
- **When / who:** Sat 19:30 · A
- **Status:** active (all weights/thresholds are guesses until the first real-provider eval on the 4 tune cars)
- **Decision:** `rodi.damage.analyse_walkaround` (now served by the registry; L5 no longer mocked), method `vlm_frames_v1`. Frames: sharpest per 1 s window, relative blur gate (0.35 × the video's median sharpness; absolute thresholds fail because medians differ ~20× between the RODI videos), dHash dedupe, ≤ 81 frames. Calls through `generate_structured` only (provider-neutral; Gemini native video is a later experiment): 1 survey (16 thumbnails: route, conditions, hero) + detect batches of 6 consecutive frames with 1-frame overlap (≤ 16) + verify of the best clusters with a box-drawn frame + native crops (≤ 10); **hard cap 27 calls/video** (~10–26 expected). Car left/right comes from image geometry (`view` + where the car's front points), not from the model's guess; doubtful side ⇒ "(lado por confirmar)" and never `confirmed`. `confirmed` needs score ≥ 0.70 + ≥ 2 frames + a positive verification + side_conf ≥ 0.7; otherwise `pending_verification`; score < 0.30 or verify `not_damage` ≥ 0.7 ⇒ dropped (its zone is never listed as clean). Model free text never reaches the output (Spanish texts from templates). Envelope: unusable video ⇒ `unmeasurable` (no call); no client / all detect calls failed ⇒ `error` + `llm_failed`/`llm_refused`; partial failures ⇒ `low_confidence`, uncovered zones in `unseen_zones`. Eval: `eval/l5_gt.py` (GT without plates in `data/l5/ground_truth.json`, because `data/dataset/` is read-only; sergi's txt sides are mirrored → override in `data/l5/gt_overrides.json`) and `eval/l5_eval.py` (zone/neighbour + side + time ±2 s, one-to-one matching; micro F1 primary; elisenda held out).
- **Why:** OpenAI (the only provider answering today, D-015) takes images, not video; batching gives the model temporal context against reflections at bounded cost; corroboration (several frames + a verify call on different bytes) is what makes "Confirmado" honest.
- **Alternatives:** one call per frame (3–5× cost, no context, more reflection FPs); native Gemini video (Gemini down, Gemini-only); a local detector (no training data, new deps).
- **Impact:** **C:** evidence images are written under `Settings.output_dir` (`outputs/`) and refs are relative to it, e.g. `l5/<element_id>/<sha12>/frames/t0012.30.jpg`, `.../crops/<name>.jpg`, `.../hero.jpg`; the API needs `GET /artifacts/{ref:path}` resolving `output_dir / ref` with an `is_relative_to(output_dir.resolve())` check, JPEG only. Images are clean: C draws the numbered red circle (frame: around `Evidence.bbox`; crop: the bbox is centred and spans the central 1/2.5 of the crop). `side=both` items carry the LEFT pin; draw a mirrored second pin at `x' = 1 - x`. A cold video costs ~10–26 VLM calls and ~1 min: pre-warm the cache with the demo video. Frames sent to the vision API can show the plate (README must declare it). Ask RODI: left/right convention (sergi's txt is mirrored) and txt-vs-PDF grading.

## D-017 · L5 detect prompt v2 + verification can only promote (supersedes the verify-veto part of D-016)
- **When / who:** Sat 20:15 · A
- **Status:** active
- **Decision:** Defaults `RODI_L5_DETECT_PROMPT=l5-detect-v2` and `RODI_L5_VERIFY_MODE=promote_only` (Settings). The verify call can turn an item `confirmed`; a `not_damage` verdict no longer deletes it, the item stays `pending_verification` for the receptionist's one-tap review (D-006). Items are still dropped when the detect evidence alone scores < 0.30. The old behaviour stays selectable (`l5-detect-v1`, `veto`) for experiments. Evidence: `docs/experiments/l5.md` E1/E2: full run F1 0.13 → 0.56, recall on high-confidence GT 0 → 0.73, held-out 0.29 → 0.60.
- **Why:** with the only reachable model (gpt-5.4-mini, D-015) the verify call rejected nearly every real damage; a missed damage is worse for the workshop than a pending one the receptionist rejects in one tap.
- **Alternatives:** keep the veto with a higher threshold (still deletes real damage at 0.8–0.9); drop the verify call (loses the only path to `confirmed`).
- **Impact:** **C:** expect more `pending_verification` items per car (~6 per car on the RODI videos, precision ~0.5), so the confirm/reject UI is essential and should be fast; very few items arrive `confirmed`. Cost ~16 VLM calls/video.

## D-018 · Correction-script I/O is ours to define: canonical test-set layout, `all` run, flat CSV, built-in scoring
- **When / who:** Sat 2026-11-28 · A (RODI staff answer: "full freedom on input/output format and test-set structure")
- **Status:** active (answers the CLAUDE.md open questions on CLI I/O, test-set structure, zone keys)
- **Decision:** we keep D-010 unchanged (every layout it accepts still works; `schema_version` stays `1.0`; the
  per-element JSON is still the contract model, `to_output()` stays the identity) and add a **canonical layout**
  that we hand RODI with the README, so they can grade in one command:
  ```
  testset/
    l1/codes.txt            one code per line (id = codes_001…)   | or codes.csv: id,text
    l1/labels.csv           id,width_mm,aspect_ratio,construction,rim_in,load_index,speed_symbol,dot_week,dot_year
    l2/<id>.jpg|png          one sidewall photo per tyre (id = file stem)
    l2/labels.csv           same columns as l1/labels.csv (+ optional raw)
    l3/<tyre_id>/*.jpg      1–3 tread photos of ONE tyre, taken with B's docs/capture-protocol.md
                            (names free; inner/centre/outer or 1/2/3 if the protocol assigns zones)
    l3/labels.csv           tyre_id,zone,depth_mm   (zone ∈ inner|centre|outer, gauge mm, long format)
    l5/<id>.mp4             one walk-around per vehicle
    l5/<id>.txt             optional: RODI intake list in the dataset .txt format (eval/l5_gt.py parser)
  ```
  New CLI surface (A implements, additive only):
  1. `python -m rodi.cli all testset/ --out results/` runs every `lN/` folder that exists → `results/lN/<id>.json`
     + `results/lN/summary.json`; a missing or failing level never stops the others.
  2. `results/lN/results.csv`: one flat row per element (`element_id,status,confidence,needs_verification,` +
     level fields: L1/L2 the `labels.csv` columns; L3 `inner_mm,centre_mm,outer_mm,min_mm,category`; L5
     `n_damages,n_confirmed`), mm with 1 decimal, empty cell = not measured (never a guessed value).
  3. If `lN/labels.csv` (or L5 `.txt`) exists, `results/lN/score.json` + a printed table: L1/L2 per-field and
     whole-code accuracy, L3 MAE overall/per zone, % zones ≤ 0.5 / ≤ 1.0 mm, bias; L5 precision/recall/F1
     (eval/l5_eval.py matching). An element with `status` unmeasurable/error counts as wrong (honest, no
     silent exclusion) and is listed separately so the jury sees we refused rather than guessed.
  Zone keys are fixed: `inner | centre | outer` (inner = vehicle side). Units: mm, kg, km/h; ids are file stems.
- **Why:** with the format ours, the score depends on graders running it without friction and reading it fast:
  one command, a fixed folder they can fill with their photos, a CSV they can diff against a gauge sheet, and the
  score computed the same way we compute ours (no divergence between our eval and theirs). Keeping D-010 as a
  superset means no teammate code or data has to move.
- **Alternatives:** a JSON manifest listing every file (more typing for graders, easy to get wrong); changing the
  per-element JSON to a flat shape (breaks the API/app built on the models, loses confidence/flags); scoring only
  in `eval/` scripts (graders would need to learn a second tool).
- **Impact:** **B:** `measure_tread(photos)` receives the 1–3 photos of `l3/<tyre_id>/` in name order; if your
  protocol assigns a zone per photo, name them `inner/centre/outer` and say so in `docs/capture-protocol.md`;
  write `data/own/tread/labels.csv` so that `tyre_id,zone,depth_mm` can be exported as `l3/labels.csv` (your extra
  columns are fine) — then `python -m rodi.cli all` gives you the L3 MAE with the grader's exact rules. **C:** no API
  or schema change; the demo can show `results.csv`/`score.json`; the app's manual edits stay `origin=manual`, which
  the CLI never produces. **A:** implement `all`, `results.csv`, scoring and a tiny `tests/fixtures/testset/` used
  by `/preflight`; README "How RODI grades us" section.

## D-019 · Flutter capture flow (M1): in-app camera, persisted upload queue, Spanish UI
- **When / who:** Sat, M1 · C
- **Status:** active
- **Decision:** the app (`app/`) shoots with the in-app `camera` package: per tyre FL → FR → RR → RL one sidewall +
  one tread photo (up to 3 per slot via "Añadir otra"; the shot list is data in `ShotPlan`, easy to change once A/B
  fix their protocols), then a 360° video, auto-stopped at 90 s, recorded with the camera re-opened at `ResolutionPreset.high`
  (720p on CameraX, ~3 Mbps measured: 90 s ≈ 33 MB; `videoBitrate` is ignored by camera_android_camerax 0.6.19, so
  4K would be ~580 MB). The plugin always attaches a muted audio track, so the app asks for the microphone permission
  right before the first video; the track stays muted (no sound reaches the server/AI). Photos are downscaled on the phone
  (`flutter_image_compress`, long edge ≤ 2576 px, JPEG). Each slot is uploaded as ONE bundle with all its photos
  (a new shot waits for the previous request, then supersedes it). The upload queue is persisted with
  `path_provider` and resumes after an app kill; retries 5xx/network with backoff, 4xx → manual retry or manual entry;
  polling times out (3 min photos, 10 min video). Review screen shows + edits everything (typed code, 3 gauge depths,
  damage confirm/reject). UI strings in Spanish in `app/lib/src/l10n/strings.dart`. State: plain ChangeNotifier.
- **Why:** < 3 min hands-on (no app switching, receptionist never waits); a flaky Wi-Fi or a killed app loses
  nothing; video stays under the 200 MB server cap; every value correctable (manual fallback).
- **Alternatives:** system camera via `image_picker` (extra tap per shot, no overlays); in-memory queue (loses shots);
  fixed 5 shots per tyre (too slow, guesses A/B's protocols).
- **Impact:** B's tread protocol should define a fixed photo ORDER per tyre (the API renames files; order is kept).
  A: sidewall gets 1–3 photos per tyre. Not yet verified on the real phone (checklist `.work/ux/C-m1-phone-checklist.md`).

## D-020 · L3 image-quality gate: thresholds and flag mapping
- **When / who:** 2026-11-28 · B (originally recorded as D-011; renumbered on rebase because slot C had already taken D-011 for the HTTP API)
- **Status:** active
- **Decision:** every image entering the L3 pipeline passes through `rodi/tread/quality.py` before any algorithm runs. Thresholds (named constants with inline rationale): `MIN_SHORT_SIDE_PX=1200` (capture protocol §1), `BLURRY_LAPLACIAN_VAR=100.0` on the luminance channel, `UNDEREXPOSED_MEAN_LUMA=40.0`, `OVEREXPOSED_MEAN_LUMA=220.0`, `GLARE_CLIP_FRACTION=0.02` (fraction of pixels saturated to 255 in any channel), `MAX_SIDE_PX=4096` (downscale, don't reject). Decode is EXIF-aware (`PIL.ImageOps.exif_transpose`) with HEIC via `pillow-heif`. Corrupt bytes raise `InputQualityError` which `measure_tread` catches and converts to an `OBJECT_NOT_FOUND` flag tagged with the filename; everything else returns a `QualityReport` whose flags are copied into the `TreadResult`.
- **Why:** gives the app one honest, reusable language for "re-shoot" prompts (every flag code is in `FlagCode`), decouples quality from any one measurer, and fails per-element instead of crashing the per-element CLI loop. Thresholds seeded from the capture protocol; tuned against the 4 real top-down overviews of tyre1 (sharpness 35–61, all flagged BLURRY as expected — overview distance is too far). Will be re-calibrated once close-up coin-in-groove shots exist.
- **Alternatives:** inline quality checks inside each measurer (duplicated logic, no shared vocabulary for the app); reject at decode time (loses the per-flag diagnosis the receptionist needs).
- **Impact:** C's capture UI can show live hints keyed on these exact `FlagCode` values (`blurry`, `glare`, `underexposed`, `overexposed`, `low_resolution`, `object_not_found`). Any future L3 measurer (coin-reference, VLM) reuses the same gate — no new decode or size logic.

## D-021 · L3 coin detector v2 (two-path) + BLURRY threshold re-calibrated on real photos
- **When / who:** 2026-11-29 · B
- **Status:** active (supersedes the BLURRY threshold in D-020; D-020's quality-gate design otherwise unchanged)
- **Decision:** `rodi/tread/coin.py` now runs two detection paths and unions them. (a) Hough+gold path: downscale to short-side 1024 px, `cv2.HoughCircles` with resolution-adaptive radii (`minRadius=0.04*short`, `maxRadius=0.22*short`, `minDist=0.08*short`, `param1=150`, `param2=30`), then keep only circles whose inner 0.7r disc is >=25% gold (HSV hue 12-35, S>=70, V>=60). (b) Original ellipse-contour path, retained for synthetic greyscale fixtures, with `_MIN_CONTOUR_PTS` and `_MIN_CONTOUR_AREA_PX2` scaled from the 400 px baseline so tiny bolt contours on 4096 px photos are rejected. Results from both paths are merged, deduplicated by centre distance (NMS at 0.6 * max_a), and sorted by score. In `rodi/tread/quality.py`, `BLURRY_LAPLACIAN_VAR` is lowered from 100.0 to 35.0.
- **Why:** before the change, the detector found the coin cleanly in 1/17 real phone photos (`data/own/tread/coin_examples/`) and the quality gate blocked 10/17 as BLURRY even though a human recognises them as sharp. Root cause of the coin failure: thresholds calibrated on 400 px synthetic fixtures (coin radius ~90 px) let 15-40 px alloy-wheel bolts through while real coins (radius 200-300 px on 4284 px short-side) were sometimes missed because the Canny-contour path cannot close the coin outline against skin and dark rubber. Root cause of the quality failure: Laplacian variance at the 4096 px analysis resolution is ~35-230 for sharp tread close-ups (lots of smooth rubber area dilutes the local-edge variance), far below the generic "sharp phone > 500" heuristic. Numbers after the change: 17/17 coin hits with the top-ranked detection in the correct location and semi-major axis 217-296 px; 15/17 pass the quality gate (2 remaining BLURRY flags are legitimate motion-blurred shots, Laplacian 26-29); all 107 pre-existing tread tests still green; detector runtime ~0.25 s per photo on a laptop CPU. New real-photo smoke test in `tests/tread/test_coin_real_photos.py` marked `data`, skips when the dataset is absent.
- **Alternatives:** (i) train a small CNN to detect the coin -- heavy for a hackathon, needs labelled bounding boxes we do not have. (ii) ask the receptionist to use a printed scale card instead -- D-022 territory, kept as a fallback; a coin is still the most convenient one-item receptionist tool. (iii) raise `BLURRY_LAPLACIAN_VAR` instead of lowering it (asking for sharper photos) -- would require tripod/good light we cannot guarantee; the capture-protocol doc keeps the "steady hands, close-up" guidance but does not bank on it.
- **Impact:** slot B (L3) coin-reference pipeline now runs end-to-end on real phone photos. Slot C's capture UI must treat BLURRY more leniently (the `FlagCode.BLURRY` label remains stable; only the firing threshold changed), so no code change required on the C side. If any downstream code was tuned to the previous BLURRY rate, flag it on `/handoff`. No contract change: `TreadResult`, `Flag` and `CoinDetection` shapes are untouched. The `spec` parameter of `detect_coins` is kept for future colour-prior tuning; still unused at call sites.

## D-022 · L3 coin-first groove ROI (deprecates the global groove detector on the end-to-end path)
- **When / who:** 2026-11-29 · B
- **Status:** active (supersedes the "global groove detector + coin match" path from the plan v1 for images where a coin is present; the global detector stays as a last-resort fallback)
- **Decision:** a new pure module `rodi/tread/groove_roi.py` exports `groove_from_coin_roi(pre, coin, *, slab_width_frac=1.5) -> Groove | None`. Given one `CoinDetection`, it treats `coin.ellipse.cx_px` as the groove axis (the capture protocol guarantees the 1-euro coin is inserted edge-down **inside one groove**) and derives `rib_top_y_mean` from two shoulder columns located just outside the coin's horizontal rim (`cx ± a_px + _SHOULDER_MARGIN_PX`, width `_SHOULDER_THICKNESS_PX = 12 px`). On each shoulder it computes per-row mean luminance in a vertical window `cy ± 1.8*b_px` restricted to the ROI mask, keeps rows whose mean luminance is above `v_min + 0.5*(v_max - v_min)`, and returns the TOPMOST (smallest y) such row. The groove `width_px` is set to `2 * a_px` (coin diameter proxy), and the groove axis endpoints span the ROI row range. `measure_tread`'s `_process_one_image` now prefers this path whenever any coin is detected: coins are ranked by score (already sorted), each claims one zone per the image-thirds rule (same `inner/centre/outer` convention as `assign_zones`), capped at `_MAX_COINS_PER_IMAGE=2` with `_COIN_MIN_SCORE=0.2`. The global `find_grooves` + `assign_zones` path only runs when no coin is detected; it emits `REFERENCE_NOT_FOUND` because the scale is unknown.
- **Why:** before the change the end-to-end pipeline measured 1/17 photos in `data/own/tread/coin_examples` and that single reading was 0.0 mm. Diagnosis: `find_grooves` returned 1-3 grooves per image, often including an edge-x spurious band (x=7, x=8) and sometimes missing the real groove, and when a coin DID match a groove it was frequently a bogus big circle (hand / alloy wheel) rather than the actual 1-euro coin. The coin detector is now reliable (D-021, 17/17 on these photos), so the coin's x-centre IS the groove's x. Taking the topmost bright shoulder row (vs the median of all bright rows) prevents the "bright area is tall so the median lands deep below the rib, giving band > rim_mm and depth clamped to 0" failure mode. After the change on the same 17 photos: 15/17 produce a measurable zone (status `low_confidence`), 2/17 remain `unmeasurable` (coin detected but shoulders have insufficient contrast), 13 non-zero depth readings across the measured zones; `coin_in_groove_05.jpg` now reports 3.5 mm on centre and outer (previously 0.0 mm on centre only), within the "likely 2-5 mm" range the diagnostic indicated for a daily-driver tread. No gauge-calibrated accuracy numbers yet (labels.csv does not have per-zone gauge entries for coin_examples); MAE pending a labelling pass.
- **Alternatives:** (i) trust the global `find_grooves` output and only use the coin to pick the "correct" groove among its candidates -- fails when `find_grooves` misses the real groove entirely (image 09 of 17). (ii) brightness-weighted centroid of the shoulder rows (soft-argmax) -- tried; collapses to the middle of the search window on near-top-down photos where the whole tread is bright. (iii) raise the coin score floor so only the true coin passes -- scores on real photos overlap with spurious circles (0.51-0.75 range), not separable without more signal. (iv) remove the fallback path entirely -- breaks the "no coin, all unmeasurable" diagnostic the capture UI wants (keep as `REFERENCE_NOT_FOUND` so the receptionist knows to re-shoot with the coin).
- **Impact:** slot B's L3 pipeline now produces depth numbers end-to-end on real phone photos; the "0.0 mm on one image, nothing on the rest" bottleneck is gone. The `Groove` dataclass and `CoinDetection` contract are unchanged. `rodi/tread/zones.py` is unused on the coin-first path but still consumed by the fallback, so it stays. **Residual issue:** many measurable depths land at the 3.5 mm clamp (coin edge flush with or sunk below the rib surface in the image) -- these photos appear too close to top-down for the visible-rim-band model in `rodi/tread/depth.py`, which assumes an oblique view. Fixing this is the next L3 experiment (either require a shallower camera angle in the capture protocol, or switch the depth formula to work on a top-down shadow/parallax cue).
