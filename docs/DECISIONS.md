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
- **Status:** active (model id confirmed in D-020)
- **Decision:** One provider-neutral `VisionLLM.generate_structured` (sync v1) with `CachedVisionClient` base; adapters in private `rodi/_llm_gemini.py` (google-genai 3.6.1) and `rodi/_llm_openai.py` (openai 3.60.0, Responses API strict json_schema), SDKs imported lazily only there. Model id only from `RODI_VLM_MODEL` (proposed `gemini-3.6-flash`, unverified until `python -m pytest -m llm -q` passes; then record the final id here/README). Disk cache in `data/cache/llm/` keyed by provider, model, prompt version, prompt-text hash, schema, params, image hashes; atomic writes; corrupt entries ignored. Timeout 60 s; our single retry layer (≤ 3 attempts, backoff) on transient errors only (SDK retries off). Errors: `ProviderRefusalError` (safety/refusal) and `LLMOutputInvalidError` (schema-invalid after one corrective retry), both `ExternalServiceError`; messages carry class/status only. Gemini: temperature 0, sanitised JSON schema; OpenAI: no `temperature` (reasoning models reject it), range keywords stripped for strict mode (Pydantic re-validates).
- **Why:** one place for keys, cost, caching and failure mapping; reproducible demo runs via cache.
- **Alternatives:** provider SDK calls inside each module (duplicated error/secret handling); async now (not needed until L5).
- **Impact:** every module calls `get_llm_client()`; L5 (A) reuses it. README must list Gemini/OpenAI (M4).

## D-014 · L2 sidewall reader policy
- **When / who:** Sat · A
- **Status:** active (thresholds are guesses until calibration on our photos); image-conflict rule superseded by D-025, default strategy by D-024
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

## D-020 · Vision model ids confirmed live: Gemini `gemini-3.6-flash` primary, OpenAI `gpt-5.4-mini` fallback
- **When / who:** Sat 21:20 · A
- **Status:** active for the model ids; primary/fallback choice superseded by D-029 (OpenAI primary, no fallback)
- **Decision:** `RODI_VLM_MODEL=gemini-3.6-flash` (primary, D-013) and `RODI_VLM_FALLBACK_PROVIDER=openai` / `RODI_VLM_FALLBACK_MODEL=gpt-5.4-mini` (D-015) are the final ids. Verified 2026-11-28: `python -m pytest -m llm -q` 4/4 passed (both providers, synthetic text read + real `SidewallRead` strict schema + cache hit). A follow-up L2 CLI run got HTTP 429 (rate limit) from Gemini on 3 attempts; the fallback answered correctly (`205/55 R16 91V XL`, DOT 34/2023, `meta.extra.fallback_used=true`). The fallback must stay configured for the graded run and the demo.
- **Why:** closes the pending model-id item of D-013; Gemini is reachable but rate-limited at times, so availability depends on D-015.
- **Alternatives:** switch primary to OpenAI now (not compared on real photos yet: decide on `eval/l1l2_eval.py` accuracy, D-015).
- **Impact:** **All:** keep both keys and the fallback vars in `.env` on the demo laptop; pre-warm the LLM cache with the demo inputs. **C:** results may show `meta.model=gpt-5.4-mini` even with Gemini as primary; that is expected.

## D-021 · L5 check-in vs check-out diff (`rodi/damage/diff.py`, `rodi.cli diff`)
- **When / who:** Sat 22:00 · A
- **Status:** active (weights are guesses: no real check-in/check-out pairs to calibrate on)
- **Decision:** `compare_walkarounds(check_in, check_out) -> WalkaroundDiff` (contract unchanged, D-009), exported from `rodi.damage`; CLI `python -m rodi.cli diff <check_in.json> <check_out.json> [--out DIR]` (exit 2 on missing/invalid/swapped files). Match = compatible zone (same/adjacent part, `sides_compatible`) × damage family (equal, or related at 0.6) × pin distance (same part and side only); threshold 0.40; one-to-one assignment maximising number of matches then total similarity (exact per connected group, greedy above 12 check-out items). `DamageMatch.confidence` = similarity × √(conf_in · conf_out). Rejected check-out items are ignored; rejected check-in items still absorb a re-detection. Either input not ok/low_confidence → `meta.extra.comparable=false` + `reason`, all lists empty. `meta.extra` keys (comma-separated damage ids, "" when none): `new_in_zone_not_confirmed_clean_at_check_in`, `not_seen_in_zone_not_confirmed_clean_at_check_out`, `new_pending_verification`, `matched_to_rejected_at_check_in`, `ambiguous_matches`; plus `comparable`, `n_check_in`, `n_check_out`, optional `reason`.
- **Why:** a wrong "this damage is new" is the costly error for the workshop (liability), so the diff prefers matches and hedges every claim it cannot back with a clean check-in view. Review findings (BOTH/no-side vs sided items, rejected re-detections, greedy under-matching) are regression-tested in `tests/damage/test_diff.py`.
- **Alternatives:** greedy matching (fewer matches → more false "new"); image-level comparison of evidence crops (needs pairs and more API calls; possible v2); adding fields to `WalkaroundDiff` (contract change, not needed for v1).
- **Impact:** **C:** if the app shows the diff, read `comparable` first; show items in `new_in_zone_not_confirmed_clean_at_check_in` / `new_pending_verification` as "posible daño nuevo (no verificable)" rather than "daño nuevo"; `matched_to_rejected_at_check_in` items are not new. Run the diff on the receptionist-reviewed check-in result so `review` decisions count.

## D-022 · L5 never claims bonnet/roof clean (E4c)
- **When / who:** Sat 23:00 · A
- **Status:** active
- **Decision:** `rodi.damage.aggregate.NEVER_CLEAN_PARTS = {bonnet, roof, roof_edge}`: when no damage is detected there they go to `unseen_zones`, never `clean_zones`. Score thresholds and weights stay unchanged (E4a/E4b/E4w: all at a local optimum, `docs/experiments/l5.md`).
- **Why:** a handheld walk-around sees top surfaces at a grazing angle; on the tune cars half of the clean bonnet/roof claims hid a real damage (2/4 vs 9 % elsewhere). Contradictions 8 → 6 across the 5 cars, F1 unchanged (0.607).
- **Alternatives:** more sharp frames per clean zone (contradiction rate flat, claims 73 → 25); also excluding lamps/mirrors/wheels (27 of 28 withdrawn claims were right).
- **Impact:** **C:** "Sin daños apreciables en: …" never lists capó/techo; they appear among the not-verifiable zones. The check-in/out diff (D-021) therefore hedges any new bonnet/roof damage.

## D-023 · L4 customer report: backend-rendered PDF/HTML/JSON, es+ca, honest wording
- **When / who:** Sun, M2 · C
- **Status:** active
- **Decision:** `rodi/report/` builds the report on the server: `recommend.py` (pure; per axle the worst tyre
  decides with the contracts.py thresholds, replace in pairs, missing/doubtful/mock → `needs_verification`; computed
  on the fly, not stored), `viewmodel.py` (all customer text localised es/ca from `strings.py`; slide terms
  Ilegal/Cambiar/Planificar/Correcto · Il·legal/Canviar/Planificar/Correcte), `pdf.py` (fpdf2, one A4 page, DejaVu
  Sans embedded from `rodi/report/assets/fonts/` with its licence), `html.py`, `layout.py` (reusable for the L5 sheet:
  badges, table, legend, top-down car diagram). Routes: `GET /inspections/{id}/report|report.pdf|report.json?lang=es|ca`
  (no-store, CSP on HTML, PDF named `informe-<id8>.pdf`, never the plate). Honesty rules: colour + shape + word;
  certainty in words (manual → "Introducido a mano"; auto ≥ 0.8 "Medido", ≥ 0.5 "Estimado", else/needs_verification
  "Por verificar"; bands are C constants B may recalibrate); an axle with an unmeasured tyre is never "Correcto";
  a doubtful illegal reading is worded "puede estar por debajo del mínimo legal"; doubtful sidewall data and age are
  marked "por verificar"; age ≥ 6 years is advice, not a legal rule; mock data → red "DATOS DE PRUEBA" banner +
  watermark. Header workshop name/logo/footer from `RODI_API_REPORT_*` (default "Tu taller"). Dates in Europe/Madrid
  (zoneinfo, fallback EU DST rule when tzdata is missing). The app shows a native preview from `report.json` (no
  re-translation in Dart) and shares the PDF with `share_plus` (temp copy cleared on the next share / new check-in).
- **Why:** one tested engine for app, laptop demo and the L5 sheet; the jury values clarity and honesty for a
  non-expert customer; no GTK/system installs on Windows.
- **Alternatives:** PDF built on the phone with Flutter `pdf` (logic duplicated in Dart); WeasyPrint (needs GTK);
  showing the PDF in-app (needs a viewer, tiny on a phone).
- **Impact:** new deps `fpdf2` (runtime), `pdfplumber` (dev), `share_plus` (Flutter). B: confirm the confidence
  bands when L3 is calibrated. A: L2 `low_confidence` sidewall values show as "por verificar" in the report.

## D-024 · L2 default read strategy `overview_tiles` + DOT parser fixes from our sidewall photos
- **When / who:** Sun 2026-11-29 · A
- **Status:** active (measured with the OpenAI fallback only: Gemini quota exhausted; re-check on Gemini)
- **Decision:** `Settings.l2_read_strategy` default `baseline` → `overview_tiles` (override: `RODI_L2_READ_STRATEGY`). DOT parser: a 4-digit group with an impossible week followed by another 4-digit group is not the date (`DOT 110UT 5504 0725` → 07/2025); commas separate DOT groups. A `dot_line` without the word DOT is decoded when it ends in a 4-digit date (bare date or TIN body), for clear and partial regions, with the existing repair confidence factor and `other` flag. L2 eval ignores `RADIAL`/`TUBELESS` in the markings metric.
- **Why:** first labelled dataset (17 tyres, 60 photos, `data/own/sidewall/`). On the 12 dev tyres `overview_tiles` is best on 6/8 fields (width 77 %, load index 66 %, DOT year 56 %), 0 % confident-wrong, 1 call per photo vs 2.1 for baseline (`docs/experiments/l2.md`). The parser fixes recover DOTs the model read correctly (DOT year 33 → 56 %) with 0 % DOT hallucination; L1 held-out stays 100 %.
- **Alternatives:** baseline/verify_always (worse, 2+ calls), overview (load index 41 %), no_tiebreak (worse everywhere); accepting any 4-digit number as a date without the DOT region (hallucination risk).
- **Impact:** **All:** L2 reads cost half the calls. **C:** no API change; every L2 result is still `low_confidence` until the confidence calibration (next A task), so keep the manual confirmation step in the app.

## D-025 · L2: when photos of one tyre disagree, a clearly dominant value wins (flagged, never ok)
- **When / who:** Sun 2026-11-29 · A
- **Status:** active (ratio is a guess; field-level voting is the planned v2)
- **Decision:** `rodi.tyre.validate._merge_single`: if the images of one tyre give different size (or DOT) values, the value whose summed confidence is ≥ `IMAGE_DOMINANCE_RATIO` (2.0) × every other value's wins; its confidence is scaled by its share and it keeps `reads_disagree` (so status stays at most `low_confidence`). Otherwise the field is null as before (supersedes that part of D-014).
- **Why:** with several photos per tyre (app flow) one bad photo (too far, glare) vetoed the good ones: per-tyre width accuracy on our dev tyres 17 % → 33 %, 0 % confident-wrong (`docs/experiments/l2.md`). The graded L2 set has one photo per tyre (D-018), so this does not change the correction-script score.
- **Alternatives:** majority by photo count (a far blurry photo counts as much as a sharp close-up); field-level voting across photos (width agrees even when the load index differs: better, more work, next).
- **Impact:** **C:** a tyre with several photos now more often returns a size, flagged `reads_disagree`; keep showing it as "por verificar".

## D-026 · L2: size voted in two tiers across photos of one tyre (core size, then load/speed)
- **When / who:** Sun 2026-11-29 · A
- **Status:** active (refines D-025 for the size; DOT keeps the whole-value vote)
- **Decision:** `rodi.tyre.validate._vote_size`: across the photos of one tyre, first vote the core size (class, width, aspect ratio, construction, rim) with the D-025 dominance rule (2× summed confidence); then only the photos that agree on the core vote on load index + speed symbol, and a photo that shows no load/speed does not vote against one. A load/speed conflict without a dominant value drops only those fields (size kept, `reads_disagree`). Any disagreement scales the confidence by the winning share and keeps `reads_disagree`; "205/55 R16" + "205/55 R16 91V" is agreement, not a conflict.
- **Why:** whole-key voting threw away sizes that every photo agreed on (one photo missed the load index, or read 87T vs 87V). Per tyre on our 12 dev tyres: width 33 → 83 %, aspect 42 → 92 %, rim 33 → 83 %, load index 36 → 64 %, 11/12 tyres with a size, 0 % confident-wrong (`docs/experiments/l2.md`). Per-photo results (graded set) unchanged.
- **Alternatives:** independent vote per field (could mix width from one photo and rim from another into a size nobody read); D-025 whole-key vote.
- **Impact:** **C:** multi-photo tyres return a size far more often; still `low_confidence`/"por verificar" when photos disagreed.

## D-027 · L5 intake sheet: multi-page PDF, on-phone conformity signature bound to the shown sheet
- **When / who:** Sun, M2 · C
- **Status:** active
- **Decision:** `rodi/report/intake_*` renders RODI-style multi-page A4 (Spanish only): page 1 header grid + summary
  + top-down car with numbered pins (solid = Confirmado, ring = Pendiente de verificar; from `DamageItem.diagram`,
  else zone point) + table + "Sin daños apreciables en" / "No se ha podido revisar" / discarded lines + hero frame;
  detail pages (~3 damages each: overview frame with red numbered ring at the bbox + zoomed crop, description,
  reliability in words); last page conformity (ticks, observations, customer signature, reception). Rejected items
  are omitted (numbers stay stable, discarded count shown); accepted → Confirmado; unreviewed keeps the engine status;
  a failed/absent walk-around → 409, never "sin desperfectos"; zero rows with unseen zones → "en las zonas
  revisadas". Customer signs on the phone (`CustomPainter`, no package): `PUT /inspections/{id}/conformity`
  (multipart PNG + ticks + optional names + `sheet_fingerprint` of the sheet shown; 409 `sheet_changed` on mismatch).
  The fingerprint covers every shown row (incl. description, severity, evidence, review note), clean/unseen zones,
  walk-around status and video identity; a later change makes the signature stale ("Pendiente de firma") and a new
  walk-around job result clears it. Signature PNG validated (magic, ≤256 KB, dimension caps, ink 40 px-30 %),
  re-encoded without metadata, stored base64 in the C-owned store envelope (not in `Inspection`), never logged or
  returned. Evidence served by `GET /inspections/{id}/artifacts/{ref}` (allowlist of that walk-around's refs, `l5/`
  prefix, JPEG only, path confined to `artifacts_dir` → A's `output_dir`; every failure the same 404). Routes:
  `intake.json`, `intake.pdf` (`hoja-recepcion-<id8>.pdf`). App: "Hoja de recepción y firma" card on the L4 report +
  review shortcut → intake screen → signature → share. LAN-only demo, no auth: names/observations are returned by
  the conformity and intake endpoints.
- **Why:** matches RODI's reference sheet that the jury knows; a signature is only meaningful for the exact list
  the customer saw; evidence images must never let the API read arbitrary files.
- **Alternatives:** paper signature boxes (no demo moment); compact 2-page sheet (crops too small); showing rejected
  items struck through (clutter); signature `PUT` without fingerprint (could sign a list the customer never saw).
- **Impact:** A: the sheet shows the engine's zones/sides and crops as-is. Verified on RODI's elisenda video
  (2026-11-29): left/right sides look swapped versus the ground truth (rear-right impact reported as left, right
  side listed as clean) and some crops are smeared by edge padding. Mock walk-arounds have no `l5/` images, so mock
  demos show "Imagen no disponible".

## D-028 · L2: text at any angle: the model reports the turn, a second read sees the photo upright
- **When / who:** Sun 2026-11-29 · A
- **Status:** active (supersedes the default of D-024; measured with OpenAI gpt-5.4-mini; held-out of D-024 not re-run: it may be used once)
- **Decision:** `SidewallRead.text_rotation_deg` (−180…180, clockwise turn that makes the main text read left to right upright; prompt `sidewall-v2`). New strategy `overview_tiles_upright` (now the default): when the first read reports a turn of ≥ `UPRIGHT_MIN_DEG` (20°) either way, the full-resolution photo is rotated by that angle (canvas expanded, grey corners) and read again (overview + tiles). `validate.prefer_upright`: agreement corroborates (support 2); a conflict is won by the upright read, scaled and flagged `reads_disagree`; a group only one read parsed comes from that read. Level photos still cost one call.
- **Why:** sidewall text follows the circle, so in phone photos it is often vertical, upside down or slanted (both held-out DOT misses were 90° turns). On the 12 dev tyres, same prompt, per photo: width 74 → 81 %, rim 78 → 84 %, load index 55 → 59 %, speed 55 → 59 %, DOT week 40 → 60 %, year 44 → 56 %; 0 % confident-wrong; 1.5 calls per photo.
- **Alternatives:** classic CV orientation (structure tensor of the edges): wrong on about half our photos (rim spokes, tread and ground dominate); sending 4 fixed rotations of every tile (4× tokens, still no slanted angles).
- **Impact:** **All:** a turned photo costs one extra call. **C:** nothing to change; the capture hint "keep the text horizontal" stays useful but is no longer required.

## D-029 · OpenAI `gpt-5.4-mini` is the primary vision model for the graded run and the demo; no Gemini fallback
- **When / who:** Sun 2026-11-29 · A
- **Status:** active (supersedes the primary/fallback choice of D-020; D-002 stays: the code still supports both)
- **Decision:** `.env`: `RODI_VLM_PROVIDER=openai`, `RODI_VLM_MODEL=gpt-5.4-mini`, fallback empty (`.env.example` updated). Gemini is not used until it is validated on `eval/l1l2_eval.py` and `eval/l5_eval.py`.
- **Why:** every L2 and L5 number we report (D-016…D-028, README) was measured with gpt-5.4-mini; Gemini was never evaluated (503/429 on the days we measured). C's API run on elisenda that touched Gemini (`fallback_used=true`) returned the rear-right impact on the LEFT and claimed the right flank clean, while three OpenAI runs of the same video (one cached, two fresh) put it on the RIGHT; the side logic cannot detect a provider that reads `front_of_car` the other way round consistently (test `test_every_front_of_car_answer_mirrored_flips_every_side_consistently`). Our Gemini key is free tier with an exhausted quota, and free-tier terms may allow the provider to use the content: we must not send RODI videos there.
- **Alternatives:** keep Gemini primary with OpenAI fallback (3 failed retries per call, mixed-model results, unvalidated sides); Gemini fallback (same risk when OpenAI is down: an honest "unmeasurable" is better).
- **Impact:** **All:** set the two variables in your `.env` and restart the API; re-run any L5 result you want to show. **C:** the elisenda sheet from your run is not representative; please send the LLM cache entries of that run (files in `data/cache/llm` written at that time) so A can replay it.

## D-030 · L2 `ok` is a calibrated threshold (0.55); one clear read can be ok; a DOT not in the photo does not block
- **When / who:** Sun 2026-11-29 · A
- **Status:** active (calibrated on 43 dev photos / 12 tyres; the held-out set was not used again)
- **Decision:** `rodi.tyre.validate`: `ok` iff a size was read, overall confidence ≥ `L2_OK_MIN_CONFIDENCE` (0.55), the size/DOT regions are not marked partly legible, and no blocking flag (L1 blocking flags, `reads_disagree`, `other` = DOT keyword repaired). Two agreeing reads are no longer required (the `CONFIRM_READS_FOR_OK` cap is gone). `field_missing` on the DOT blocks only when a DOT was read but some read omitted it, not when no DOT is in the photo(s). L1 (`policy.OK_MIN_CONFIDENCE` 0.85) is unchanged. `ok` covers size and DOT; markings keep their own `field_confidence["markings"]`.
- **Why:** with the old rule no photo or tyre was ever `ok` (every result needed the receptionist). On dev, per photo, every result with confidence ≥ 0.41 had all size and DOT values right; the first wrong one is at 0.40, so 0.55 keeps a margin. Result: 6/43 photos and 1/12 tyres `ok`, 0 wrong size/DOT values among them (`docs/experiments/l2.md`). Markings were wrong in 3 of those 6 (missed 3PMSF symbol, a probable invented M+S), always with markings confidence 0.34–0.49.
- **Alternatives:** keep 0.85 (nothing is ever ok); 0.45 (closer to the first error at 0.40, on 43 photos); counting markings in `ok` (they are the least reliable field and our markings labels are the weakest).
- **Impact:** **C:** an `ok` L2 result can be shown as "Leído" without the confirm tap for size/DOT; still show markings as "por verificar" when `field_confidence["markings"] < 0.55`, and the DOT as "no visible en la foto" when `spec.dot` is null. **All:** expect some `ok` L2 results now.

## D-031 · L3 image-quality gate: thresholds and flag mapping
- **When / who:** 2026-11-28 · B (originally recorded as D-011 then D-020 on B's branch; renumbered on merge with origin/main because slot A had already taken D-020 for the vision-model ids)
- **Status:** active (BLURRY threshold superseded by D-032)
- **Decision:** every image entering the L3 pipeline passes through `rodi/tread/quality.py` before any algorithm runs. Thresholds (named constants with inline rationale): `MIN_SHORT_SIDE_PX=1200` (capture protocol §1), `BLURRY_LAPLACIAN_VAR=100.0` on the luminance channel, `UNDEREXPOSED_MEAN_LUMA=40.0`, `OVEREXPOSED_MEAN_LUMA=220.0`, `GLARE_CLIP_FRACTION=0.02` (fraction of pixels saturated to 255 in any channel), `MAX_SIDE_PX=4096` (downscale, don't reject). Decode is EXIF-aware (`PIL.ImageOps.exif_transpose`) with HEIC via `pillow-heif`. Corrupt bytes raise `InputQualityError` which `measure_tread` catches and converts to an `OBJECT_NOT_FOUND` flag tagged with the filename; everything else returns a `QualityReport` whose flags are copied into the `TreadResult`.
- **Why:** gives the app one honest, reusable language for "re-shoot" prompts (every flag code is in `FlagCode`), decouples quality from any one measurer, and fails per-element instead of crashing the per-element CLI loop. Thresholds seeded from the capture protocol; tuned against the 4 real top-down overviews of tyre1 (sharpness 35–61, all flagged BLURRY as expected — overview distance is too far). Will be re-calibrated once close-up coin-in-groove shots exist.
- **Alternatives:** inline quality checks inside each measurer (duplicated logic, no shared vocabulary for the app); reject at decode time (loses the per-flag diagnosis the receptionist needs).
- **Impact:** C's capture UI can show live hints keyed on these exact `FlagCode` values (`blurry`, `glare`, `underexposed`, `overexposed`, `low_resolution`, `object_not_found`). Any future L3 measurer (coin-reference, VLM) reuses the same gate — no new decode or size logic.

## D-032 · L3 coin detector v2 (two-path) + BLURRY threshold re-calibrated on real photos
- **When / who:** 2026-11-29 · B (originally recorded as D-021 on B's branch; renumbered on merge with origin/main because slot A had already taken D-021 for the L5 check-in/out diff)
- **Status:** active (supersedes the BLURRY threshold in D-031; D-031's quality-gate design otherwise unchanged)
- **Decision:** `rodi/tread/coin.py` now runs two detection paths and unions them. (a) Hough+gold path: downscale to short-side 1024 px, `cv2.HoughCircles` with resolution-adaptive radii (`minRadius=0.04*short`, `maxRadius=0.22*short`, `minDist=0.08*short`, `param1=150`, `param2=30`), then keep only circles whose inner 0.7r disc is >=25% gold (HSV hue 12-35, S>=70, V>=60). (b) Original ellipse-contour path, retained for synthetic greyscale fixtures, with `_MIN_CONTOUR_PTS` and `_MIN_CONTOUR_AREA_PX2` scaled from the 400 px baseline so tiny bolt contours on 4096 px photos are rejected. Results from both paths are merged, deduplicated by centre distance (NMS at 0.6 * max_a), and sorted by score. In `rodi/tread/quality.py`, `BLURRY_LAPLACIAN_VAR` is lowered from 100.0 to 35.0.
- **Why:** before the change, the detector found the coin cleanly in 1/17 real phone photos (`data/own/tread/coin_examples/`) and the quality gate blocked 10/17 as BLURRY even though a human recognises them as sharp. Root cause of the coin failure: thresholds calibrated on 400 px synthetic fixtures (coin radius ~90 px) let 15-40 px alloy-wheel bolts through while real coins (radius 200-300 px on 4284 px short-side) were sometimes missed because the Canny-contour path cannot close the coin outline against skin and dark rubber. Root cause of the quality failure: Laplacian variance at the 4096 px analysis resolution is ~35-230 for sharp tread close-ups (lots of smooth rubber area dilutes the local-edge variance), far below the generic "sharp phone > 500" heuristic. Numbers after the change: 17/17 coin hits with the top-ranked detection in the correct location and semi-major axis 217-296 px; 15/17 pass the quality gate (2 remaining BLURRY flags are legitimate motion-blurred shots, Laplacian 26-29); all 107 pre-existing tread tests still green; detector runtime ~0.25 s per photo on a laptop CPU. New real-photo smoke test in `tests/tread/test_coin_real_photos.py` marked `data`, skips when the dataset is absent.
- **Alternatives:** (i) train a small CNN to detect the coin -- heavy for a hackathon, needs labelled bounding boxes we do not have. (ii) ask the receptionist to use a printed scale card instead -- D-033 territory, kept as a fallback; a coin is still the most convenient one-item receptionist tool. (iii) raise `BLURRY_LAPLACIAN_VAR` instead of lowering it (asking for sharper photos) -- would require tripod/good light we cannot guarantee; the capture-protocol doc keeps the "steady hands, close-up" guidance but does not bank on it.
- **Impact:** slot B (L3) coin-reference pipeline now runs end-to-end on real phone photos. Slot C's capture UI must treat BLURRY more leniently (the `FlagCode.BLURRY` label remains stable; only the firing threshold changed), so no code change required on the C side. If any downstream code was tuned to the previous BLURRY rate, flag it on `/handoff`. No contract change: `TreadResult`, `Flag` and `CoinDetection` shapes are untouched. The `spec` parameter of `detect_coins` is kept for future colour-prior tuning; still unused at call sites.

## D-033 · L3 coin-first groove ROI (deprecates the global groove detector on the end-to-end path)
- **When / who:** 2026-11-29 · B (originally recorded as D-022 on B's branch; renumbered on merge with origin/main because slot A had already taken D-022 for the L5 bonnet/roof policy)
- **Status:** active (supersedes the "global groove detector + coin match" path from the plan v1 for images where a coin is present; the global detector stays as a last-resort fallback)
- **Decision:** a new pure module `rodi/tread/groove_roi.py` exports `groove_from_coin_roi(pre, coin, *, slab_width_frac=1.5) -> Groove | None`. Given one `CoinDetection`, it treats `coin.ellipse.cx_px` as the groove axis (the capture protocol guarantees the 1-euro coin is inserted edge-down **inside one groove**) and derives `rib_top_y_mean` from two shoulder columns located just outside the coin's horizontal rim (`cx ± a_px + _SHOULDER_MARGIN_PX`, width `_SHOULDER_THICKNESS_PX = 12 px`). On each shoulder it computes per-row mean luminance in a vertical window `cy ± 1.8*b_px` restricted to the ROI mask, keeps rows whose mean luminance is above `v_min + 0.5*(v_max - v_min)`, and returns the TOPMOST (smallest y) such row. The groove `width_px` is set to `2 * a_px` (coin diameter proxy), and the groove axis endpoints span the ROI row range. `measure_tread`'s `_process_one_image` now prefers this path whenever any coin is detected: coins are ranked by score (already sorted), each claims one zone per the image-thirds rule (same `inner/centre/outer` convention as `assign_zones`), capped at `_MAX_COINS_PER_IMAGE=2` with `_COIN_MIN_SCORE=0.2`. The global `find_grooves` + `assign_zones` path only runs when no coin is detected; it emits `REFERENCE_NOT_FOUND` because the scale is unknown.
- **Why:** before the change the end-to-end pipeline measured 1/17 photos in `data/own/tread/coin_examples` and that single reading was 0.0 mm. Diagnosis: `find_grooves` returned 1-3 grooves per image, often including an edge-x spurious band (x=7, x=8) and sometimes missing the real groove, and when a coin DID match a groove it was frequently a bogus big circle (hand / alloy wheel) rather than the actual 1-euro coin. The coin detector is now reliable (D-032, 17/17 on these photos), so the coin's x-centre IS the groove's x. Taking the topmost bright shoulder row (vs the median of all bright rows) prevents the "bright area is tall so the median lands deep below the rib, giving band > rim_mm and depth clamped to 0" failure mode. After the change on the same 17 photos: 15/17 produce a measurable zone (status `low_confidence`), 2/17 remain `unmeasurable` (coin detected but shoulders have insufficient contrast), 13 non-zero depth readings across the measured zones; `coin_in_groove_05.jpg` now reports 3.5 mm on centre and outer (previously 0.0 mm on centre only), within the "likely 2-5 mm" range the diagnostic indicated for a daily-driver tread. No gauge-calibrated accuracy numbers yet (labels.csv does not have per-zone gauge entries for coin_examples); MAE pending a labelling pass.
- **Alternatives:** (i) trust the global `find_grooves` output and only use the coin to pick the "correct" groove among its candidates -- fails when `find_grooves` misses the real groove entirely (image 09 of 17). (ii) brightness-weighted centroid of the shoulder rows (soft-argmax) -- tried; collapses to the middle of the search window on near-top-down photos where the whole tread is bright. (iii) raise the coin score floor so only the true coin passes -- scores on real photos overlap with spurious circles (0.51-0.75 range), not separable without more signal. (iv) remove the fallback path entirely -- breaks the "no coin, all unmeasurable" diagnostic the capture UI wants (keep as `REFERENCE_NOT_FOUND` so the receptionist knows to re-shoot with the coin).
- **Impact:** slot B's L3 pipeline now produces depth numbers end-to-end on real phone photos; the "0.0 mm on one image, nothing on the rest" bottleneck is gone. The `Groove` dataclass and `CoinDetection` contract are unchanged. `rodi/tread/zones.py` is unused on the coin-first path but still consumed by the fallback, so it stays. **Residual issue:** many measurable depths land at the 3.5 mm clamp (coin edge flush with or sunk below the rib surface in the image) -- these photos appear too close to top-down for the visible-rim-band model in `rodi/tread/depth.py`, which assumes an oblique view. Fixing this is the next L3 experiment (either require a shallower camera angle in the capture protocol, or switch the depth formula to work on a top-down shadow/parallax cue).

## D-034 · App design system (RODI palette, Archivo) + guided capture: car map navigation, framing guides, advisory on-phone quality check
- **When / who:** Sun 2026-11-29 · C
- **Status:** active (quality thresholds are guesses until measured on our sidewall/tread photos)
- **Decision:** (1) **Design system** in `app/lib/src/theme/rodi_theme.dart`, spec in `.claude/rules/ui-design-system.md`:
  RODI colours taken from the challenge slides (yellow `#F6D000` as the only accent, ink `#1F1F22`, graphite
  `#36373A`, steel `#8E8E93`, mist `#F3F3F4`), traffic-light colours identical to the PDF (`STATE_RGB`), Archivo font
  (SIL OFL, bundled in `app/assets/fonts/`, no network), spacing/radius/motion tokens, light theme for data screens and
  dark theme over the camera, an explicit 300 ms fade-and-rise page transition (the SDK default changes between Flutter
  versions and broke two tests on 3.50). New agent `flutter-ui-engineer` applies it. (2) **Guided capture**: a
  top-down car (`CarTyreMap`) is the navigation: tap any wheel to shoot it (any order), each wheel shows its two photos
  (top half flanco, bottom half banda: empty/uploading/done/failed) and pulses twice when it becomes the target; a
  Flanco/Banda switch; the plan order is still the default and `ShotPlan` is unchanged. A framing guide per shot kind
  (sidewall arcs / tread frame with INT·CENTRO·EXT) with one instruction line; shutter flash + haptics; torch button
  (`TorchCapable`, camera LED); full-bleed preview (cover, no letterbox). The video screen shows a ring around the car
  that fills at 60 s as a pace guide. (3) **Quality check** `LumaQualityGate` (`app/lib/src/capture/luma_quality.dart`):
  the downscaled JPEG is decoded at 384 px wide; dark = mean < 28 and p95 < 70; glare = > 22 % pixels ≥ 250;
  blurry = Laplacian variance < 12 in the central 60 %. It **warns, never blocks**: a sheet shows the photo, the cause
  and the fix, with "Repetir foto" (primary) and "Usar igualmente" (`InspectionController.keepAnyway` queues the same
  photo, no second shot). An undecodable photo passes (the server measures it again).
- **Why:** the UI is what the jury touches (20 % usefulness + demo); a car diagram is how a workshop thinks about tyres
  and lets the receptionist follow their own walking route; black rubber is naturally dark and low-contrast, so a hard
  gate with guessed thresholds would reject good photos and cost time, while a warning costs one tap.
- **Alternatives:** keep the linear 8-step list (forces a route around the car); hard reject on blur (false rejects on
  dark tyres); live blur on the preview stream (needs image streaming, CPU on the phone, more risk before the demo);
  `google_fonts` package (downloads at run time, fails offline).
- **Impact:** **B:** the tread guide shows three zones INT/CENTRO/EXT across the frame; tell C if your capture protocol
  needs another framing (it is one painter in `framing_guide.dart`). **A:** none (same uploads, same slots). Tests:
  `app/test/luma_quality_test.dart`, `guided_capture_test.dart`. Not yet seen on the real phone.

## D-035 · Check-in vs check-out in the API and app; "next step" line on the review screen
- **When / who:** Sun 2026-11-29 · C
- **Status:** active
- **Decision:** `GET /inspections/{id}/diff/{checkin_id}` wraps A's `compare_walkarounds` (no new logic; errors in
  CONTRACT.md §5). The app remembers the last finished inspection for the session (memory only) and, when the next
  one has a walk-around, the review shows "Comparar con la inspección anterior" → `DiffScreen`: new damages first
  (with a hand-over hint), then the ones already there, then the ones not seen now; "not comparable" is said, never
  hidden. The review also shows one `ReviewNextStep` line: failed uploads > processing > N points to check > done.
- **Why:** the L5 extra is visible in the demo with two inspections of the same car; a receptionist always knows the
  next action.
- **Alternatives:** picking the check-in from a list (needs a list endpoint and plate search: later); comparing on the
  phone (logic duplicated).
- **Impact:** **A:** none (route only calls `rodi.damage.diff`). Demo: finish a check-in, then start a new inspection
  of the same car and record again.

## D-036 · L5 E5: per-stage model settings, gpt-5.5 detect stays opt-in, no clean claim next to a candidate
- **When / who:** Sun 2026-11-29 · A
- **Status:** active (5 cars, 29 GT items; one TP ≈ 0.035 F1)
- **Decision:** (1) New settings `RODI_L5_DETECT_MODEL`, `RODI_L5_CONDITION_MODEL` (blank = the default `vlm_model`,
  D-029) and `RODI_L5_CONDITION_IMAGES`; defaults unchanged, so the default run and its cache are the same as before.
  (2) The default detect model stays `gpt-5.4-mini`. `gpt-5.5` for detect is opt-in: tune F1 0.579 → 0.650, but the
  held-out car 0.667 → 0.444 and all-cars high-severity recall 0.727 → 0.636 (more precise, fewer finds). (3) The
  condition check stays off (adds nothing on top of gpt-5.5 detect). (4) E5-C: a zone bordering any damage candidate
  (zone adjacency table, compatible side, adjacent bumper third) is listed "not seen", never "Sin daños apreciables".
- **Why:** on a check-in sheet a missed pre-existing damage costs more than a false item the receptionist rejects
  (D-006). E5-C only withdraws claims: wrong clean claims 6 → 3 on all cars, F1 unchanged (`docs/experiments/l5.md`).
- **Alternatives:** gpt-5.5 detect by default (higher precision, lower recall, ~+1 call/video and a pricier model);
  `DROP_BELOW` 0.25 with gpt-5.5 (F1 0.681 on tune but precision 0.667 < 0.70 floor).
- **Impact:** **C:** the intake sheet lists fewer zones as clean (more "no revisado"); no contract or API change.
  **All:** `RODI_L5_DETECT_MODEL=gpt-5.5` is available if precision matters more in a demo; cold runs then cost more.

## D-037 · L5 diff: match threshold 0.45 after a semi-synthetic calibration; "new" items stay hedged
- **When / who:** Sun 2026-11-29 · A
- **Status:** active (refines D-021; semi-synthetic pairs from RODI's videos, no real check-in/check-out pairs)
- **Decision:** `rodi.damage.diff.MIN_MATCH_SIMILARITY` 0.40 → 0.45, so a damage on a neighbouring panel with only a
  related type (0.70 × 0.60 = 0.42) is reported as new instead of being absorbed by an old one. Other weights unchanged.
  `eval/l5_diff_calib.py` (score / halves / make-reversed / reshoot) is the calibration tool.
- **Why:** on time-reversed re-analyses of the 4 tune cars, transplanted new damage is found 64 → 71 of 90, false "new"
  claims (15/29) and planted-damage recall (24/25) unchanged; held-out car identical (`docs/experiments/l5.md`).
- **Alternatives:** keep 0.40 (knife edge right at a common pair); 0.50+ (same numbers, less margin for real matches).
- **Impact:** **C:** in a re-shoot 30–52 % of "new" items are damages the check-in missed, not new damage: keep showing
  every new item as "posible daño nuevo — verificar" with the check-in photo of that zone; only a zone the check-in
  listed clean supports "nuevo". No contract or API change.

## D-038 · L2 sidewall reading uses `gpt-5.5` via `RODI_L2_MODEL`; L5 and the rest keep `gpt-5.4-mini`
- **When / who:** Sun 2026-11-29 · A
- **Status:** active (supersedes D-029 for L2 only; 12 dev tyres / 43 photos, held-out 5 tyres / 17 photos)
- **Decision:** new setting `RODI_L2_MODEL` (blank = `RODI_VLM_MODEL`); `.env.example` sets it to `gpt-5.5`. Same
  strategy (`overview_tiles_upright`, D-028), prompt and `ok` threshold 0.55 (D-030). No field-level vote across photos.
- **Why:** the misses were one-character misreads towards common values, identical across photos of a tyre (a vote
  cannot fix them). gpt-5.5, per photo: dev load 58.6 → 75.9 %, speed 58.6 → 65.5 %, DOT year 55.6 → 77.8 %; held-out
  load 42 → 67 %, speed 58 → 67 %, DOT 0/2 → 2/2; confident-wrong 0 % (`docs/experiments/l2.md`).
- **Alternatives:** keep mini (cheaper, faster, worse on every field); field-level vote (helps only multi-photo tyres:
  the graded set has one photo per tyre); targeted re-read tiles (not needed after the model change).
- **Impact:** **All:** set `RODI_L2_MODEL=gpt-5.5` in your `.env`, otherwise L2 stays on mini. L2 caches are per model,
  so the first run re-pays the calls; a photo takes ~40 s (processing time is not graded). **C:** `ok` now happens on
  ~1 in 4 photos; 1 of 10 dev `ok` photos had a wrong speed symbol, so keep the speed visible on the confirm screen.
## D-039 · App: pick saved photos/videos (`image_picker`) and a Windows desktop build for testing
- **When / who:** Sun 2026-11-29 · C
- **Status:** active
- **Decision:** the app gets `image_picker` (Flutter team plugin): a "Galería" button on the photo stage and "Elegir vídeo" on the video stage feed a saved photo/video through the same downscale, quality check and upload queue as a camera shot. `app/windows/` is added; on desktop the camera is replaced by `FileCaptureService` (shutter = file dialog), so the full flow runs on the laptop: `cd app; flutter run -d windows --dart-define=RODI_API_BASE=http://localhost:8000`.
- **Why:** test the L2/L3/L5 readers with photos taken earlier without walking to a car or using the phone every time; faster iteration for every slot.
- **Alternatives:** `file_picker` (works too, but `image_picker` gives the native gallery on Android and is endorsed for Windows); a separate test script (does not exercise the app).
- **Impact:** **C:** demo stays on the phone (the jury must see the camera flow). **All:** picked files are uploaded to our own API only, like camera shots; RODI videos stay in `data/` and must not be copied into the app's folders.

## D-040 · App: "Descargar PDF" via `file_saver`; skip buttons in capture
- **When / who:** Sun 2026-11-29 · C
- **Status:** active
- **Decision:** report and intake screens get "Descargar PDF" next to "Compartir PDF": the same server PDF saved through the native "Guardar como" dialog (`file_saver` 0.3.x; Windows dialog, Android system file picker, no storage permission). Capture gets "Saltar al vídeo" (photo stage, while photos are missing) and "Saltar vídeo" (video stage): the review shows the missing tyres as "Sin foto" and no walk-around, exactly as an unfinished check-in.
- **Why:** user feedback: a PDF to keep on the laptop, and testing one tyre without shooting all eight photos.
- **Alternatives:** `file_selector` (no Android save dialog); hiding skip behind a debug flag (the receptionist also needs it when a wheel is not reachable).
- **Impact:** **C** only. Resume after a skipped video reopens the capture screen (existing rule: no video queued = capture not finished).

## D-041 · L5 damage location: coarse-to-fine zoom call per damage; no circle when it cannot be located
- **When / who:** Sun 2026-11-29 · C (in A's engine, at the user's request; A to review)
- **Status:** superseded by D-042 (the "no circle" rule only; the zoom call stays)
- **Decision:** after aggregation, the best evidence frame of each final damage is cropped around the detect box (`rodi/damage/refine.py`, prompt `l5-refine-v1`) and the vision model is asked once, with that one image, for a tight box. Plausible box → it replaces the detect box (circle and crop move there). "Not visible" or a box over half the zoom → the evidence keeps the frame but has no box and no crop: the PDF prints "Ubicación exacta sin confirmar · ver plano", the app shows the frame. Failed call → detect box kept. At most `MAX_REFINE_CALLS` = 12 per video (call cap 27 → 39). Setting `RODI_L5_REFINE_BOXES` (default true). No contract change (`Evidence.bbox` was already optional); `meta.extra.refine_*` counts and `meta.prompt_version` record it.
- **Why:** users saw the damage named correctly but circled in the wrong place (wheel, floor). Detect boxes from multi-frame calls are unreliable; a zoomed single-image call puts ~9 of 15 on the damage (was ~4) and removes the confident-but-wrong circles (experiment l5-E6).
- **Alternatives:** grid overlay, lettered cells, full gpt-5.4, local Qwen2.5-VL 3B (Ollama), Gemini native boxes (quota exhausted): all tried in l5-E6, worse or unavailable. Retry Gemini boxes for this one step when its quota allows.
- **Impact:** **A:** review `refine.py` and the hook in `walkaround.py` (`_make_refiner`, `_make_evidence_lookup`); old-pipeline tests now build `Settings(..., l5_refine_boxes=False)`. **C:** PDF caption reworded. **All:** L5 runs make up to ~8 more model calls per car.

## D-042 · L5: every damage always has a circle (supersedes the "no circle" rule of D-041)
- **When / who:** Sun 2026-11-29 · C (user decision)
- **Status:** active
- **Decision:** the zoom call of D-041 always yields a box. Prompt `l5-refine-v2` asks for the best guess even when the model is unsure; "not visible" → that guess is used, a box over half the zoom → used as is (broad but on the area), failed call or malformed box → the detect box is kept. `Evidence.bbox` and the crop are therefore always present for engine results; `meta.extra.refine_{refined,vague,not_found,failed}` still says how sure each circle is.
- **Why:** the user (product owner) requires a circle on every damage, as accurate as possible: an intake sheet without a marked spot is not acceptable.
- **Alternatives:** no circle when unsure (D-041, rejected by the user); a wider "approximate" ring (would need a contract field to tell the PDF/app; not now).
- **Impact:** **A:** review; **C:** the PDF "Ubicación exacta sin confirmar" caption now only appears for results without a box (mocks/legacy). Unsure circles are not visually distinguished yet.

## D-043 · App UI v2: RODI-branded redesign, camera stays on a step until "Siguiente"
- **When / who:** Sun 2026-11-29 · C (user decision, design iterated as an HTML mock-up)
- **Status:** active
- **Decision:** all app screens restyled (RODI logo bundled with RODI's permission, yellow verdict band, EU plate, tyre map with depth columns, tread cross-section, horizontal damage plan shared by report/intake/diff, spinning tyre loader that fills yellow). Capture: the shutter always adds a photo to the current step and stays; a yellow "Siguiente" button (caption = destination) moves to the next open step or the video; car map with split wheels on top; torch button. No auto-advance, no auto-jump to the video.
- **Why:** the user found auto-advance unintuitive (pressing the shutter again is the natural way to keep shooting) and the report looked generic.
- **Alternatives:** keep auto-advance with an "Añadir otra" button (old flow, rejected by the user).
- **Impact:** **C only** (`app/`). Removed keys: `add-another`, `kind-sidewall`, `kind-tread`, `shot-feedback`, `summaryVerify`. The report fetches inspection + intake best-effort for zones/DOT/damages (no contract change). Tyre-level "Confirmar" would need an API/controller change (not done).

## D-044 · L3: every tread photo carries its zone end to end (`zones=`); zoned `testset/l3/` layout
- **When / who:** Sun 2026-11-29 · A (contract, CLI) on B's proposal (drafted as "D-039", then "D-043", before C took those numbers)
- **Status:** active (contract, L3, CLI, API field); the app's 3-shot tread step (C) pending
- **Decision:**
  1. **Contract (A, additive, `SCHEMA_VERSION` stays `1.0`, no output change):** `TreadMeasurer.__call__` gains
     `zones: Sequence[TreadZone | None] | None = None`, parallel to `images` (`zones[i]` = groove the coin sits in on
     `images[i]`; `None` = unknown). The L3 mock accepts and ignores it.
  2. **L3 (B, PR #1 `b/l3-zone-tag`):** `rodi.tread.measure_tread(zones=...)` applies one zone per photo; untagged
     photos fall back to the filename suffix, then to the image-thirds guess, which is reported `low_confidence` with
     a "tag the photo" flag. Default coin is now €2 (`COIN_EUR2`); the CLI/API had been measuring with €1 sizes.
  3. **CLI / test set (A, extends D-018):** canonical layout `testset/l3/<tyre_id>/inner.jpg`, `centre.jpg`,
     `outer.jpg` (also `<tyre_id>_inner.jpg` and the `labels.csv` zone spellings: center/middle/mid, in/int/interior,
     out/ext/exterior). `rodi.cli.tread_zone_of` reads the last `_`/`-` token of the file name with
     `scoring.zone_key`; the CLI passes `zones=` **only when at least one photo is tagged**, so measurers without the
     argument keep working. `l3/FL/FL_inner.jpg` is now tyre `FL` (was `FL_FL`, which never matched its labels).
     Untagged layouts of D-010/D-018 (`l3/FL/1.jpg`) still work, with guessed zones.
  4. **API (done on `a/d039-zones`, in C's `rodi/api/` for C to review) + app (C, pending):** optional repeated multipart field `zones` on
     `POST /inspections/{id}/tyres/{position}/tread` (one per file, same order; missing/invalid → `None`, never 422)
     forwarded as `services.measure_tread(..., zones=...)`; the app's tread step becomes 3 guided shots per tyre
     ("Moneda de 2 € en el surco interior / central / exterior", coin face toward the camera, no tilt), each upload
     sending its zone. Capture protocol v0.2 (`docs/capture-protocol.md`, B) describes the shots.
- **Why:** L3's 0.91 mm MAE (6 labelled zones) is measured with the zone known; the CLI and API called
  `measure_tread` without it, so zones were guessed from image thirds, a heuristic B's own commit calls broken.
  Wrong zone ⇒ wrong per-zone score, and per zone is our primary L3 output (D-018).
- **Alternatives:** filename only, no contract change (works for the CLI; the API stores uploads without client
  filenames, so the app needs the field); one photo with three coins (coins shade each other, zone still a guess);
  keep guessing (wrong per-zone values in the graded run).
- **Impact:** **A:** done here (contract, mock, CLI, fixture tyre `l3/RL/`, README, `docs/CONTRACT.md`).
  **B:** merge PR #1 first (the real `measure_tread` needs the argument before the CLI sends it for tagged photos);
  run `/eval-l3`. **C:** review the API field; build the 3-shot tread step that sends `zones`; until then app readings come back
  `low_confidence` / needs verification. **Graders:** name tread photos by groove.
