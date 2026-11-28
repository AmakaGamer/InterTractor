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
- **Status:** active (revisit when RODI answers the open questions)
- **Decision:** `python -m rodi.cli <1|2|3|5> <inputs...> [--out DIR] [--group file|dir|auto] [--kind] [--mock]`. L1: each argument is a code, a `.txt` gives one code per line. L2: one element per image. L3: one element per tyre, per folder searched recursively: `<tyre>_<1-3|a-c|inner|centre|outer>` files grouped by prefix, else a folder of ≤ 3 photos = one tyre, else one tyre per photo; nested ids join the path (`car1_FL`). L5: one per video. Output: JSON Lines on stdout + optional `DIR/<element_id>.json` and `summary.json`; the model JSON is the output format, with `to_output()` in `rodi/cli.py` as the only adapter point. `rodi/services.py` uses a real module function if it exists, else `rodi/mocks.py` (deterministic, `origin=mock`, ids containing `bad` → `unmeasurable`); a real module that fails to import yields `error` results, never mocks. The CLI emits mock values only with `--mock`; `RODI_USE_MOCKS=1` forces mocks for the API/UI. Runtime deps pinned in `requirements.txt`.
- **Why:** RODI staff were not available to give the official schema/test-set format; these defaults accept every plausible layout (files, folders, prefixes) and keep the adapter in one function. The registry lets all three slots integrate from minute one.
- **Alternatives:** wait for RODI (blocks everyone); a fixed input manifest format (would fail if their test set looks different).
- **Impact:** B's capture protocol must name files/folders per tyre compatibly (folder or `<tyre_id>_<n>`). Ask RODI the open questions when they are back and record the answers as a new entry.

## D-011 · L1 tyre-code parser: status policy, reference date, scope
- **When / who:** Sat · A
- **Status:** active (revisit when RODI answers the L1 open questions)
- **Decision:** `rodi.tyre.parse_tyre_code` (registry entry point) wraps the pure `decode_tyre_text` (reused by L2 to validate VLM reads). Status: `ok` only when size + load + speed parse cleanly with no blocking flag and computed confidence ≥ `policy.OK_MIN_CONFIDENCE`; missing load/speed, OCR corrections (`ocr_correction` per fixed char), ambiguous/conflicting text → `low_confidence`; **DOT-only input → `low_confidence` with a spec holding only `dot`** (+ `field_missing` size), so week/year still reach the grader; no size and no dated DOT → `unmeasurable`. Out-of-range values become `null` + `out_of_range`, never clamped. A DOT needs the `DOT` keyword; 3-digit (pre-2000) DOT → `year=null` + `dot_ambiguous`; weeks 1–53 accepted in any year (manufacturer calendars, not strict ISO). `age_years` uses a `reference_date` parameter defaulting to today; the date used is written to `dot.reference_date` and `meta.extra.reference_date`. Canonical `normalized` = `[LT|T|P]W/A {R|ZR|D|B}RIM[C] LI[/LI2]S` (speed `(Y)` as `96(Y)`), markings and DOT excluded; produced only by `render_normalized`. Non-metric/flotation sizes (`31x10.50R15`) are out of scope → flagged, not decoded.
- **Why:** honest uncertainty without discarding usable partial reads; deterministic output per run day without touching `rodi/config.py` or the `TyreCodeParser` protocol.
- **Alternatives:** DOT-only → `unmeasurable` (loses week/year); pinned reference date via Settings/CLI flag (needs a config/protocol change; revisit if RODI grades `age_years`); strict ISO week-53 check (would reject real codes).
- **Impact:** C (report/app): `low_confidence` L1 results need the manual-check UI; `age_years` is relative to `dot.reference_date`. L2 must call `decode_tyre_text` on VLM transcriptions.

## D-012 · Vision-model client (`rodi/llm.py`)
- **When / who:** Sat · A
- **Status:** active (model id pending human smoke test)
- **Decision:** One provider-neutral `VisionLLM.generate_structured` (sync v1) with `CachedVisionClient` base; adapters in private `rodi/_llm_gemini.py` (google-genai 3.6.1) and `rodi/_llm_openai.py` (openai 3.60.0, Responses API strict json_schema), SDKs imported lazily only there. Model id only from `RODI_VLM_MODEL` (proposed `gemini-3.6-flash`, unverified until `python -m pytest -m llm -q` passes; then record the final id here/README). Disk cache in `data/cache/llm/` keyed by provider, model, prompt version, prompt-text hash, schema, params, image hashes; atomic writes; corrupt entries ignored. Timeout 60 s; our single retry layer (≤ 3 attempts, backoff) on transient errors only (SDK retries off). Errors: `ProviderRefusalError` (safety/refusal) and `LLMOutputInvalidError` (schema-invalid after one corrective retry), both `ExternalServiceError`; messages carry class/status only. Gemini: temperature 0, sanitised JSON schema; OpenAI: no `temperature` (reasoning models reject it), range keywords stripped for strict mode (Pydantic re-validates).
- **Why:** one place for keys, cost, caching and failure mapping; reproducible demo runs via cache.
- **Alternatives:** provider SDK calls inside each module (duplicated error/secret handling); async now (not needed until L5).
- **Impact:** every module calls `get_llm_client()`; L5 (A) reuses it. README must list Gemini/OpenAI (M4).

## D-013 · L2 sidewall reader policy
- **When / who:** Sat · A
- **Status:** active (thresholds are guesses until calibration on our photos)
- **Decision:** `rodi.tyre.read_sidewall` (now served by the registry; L2 no longer mocked). Per image: input gate (magic bytes, ≤ 50 MB, ≤ 100 Mpx, EXIF transpose, HEIC) → quality flags; unusable image → no model call, `unmeasurable`. Read 1 = overview + 4 full-res tiles; read 2 = CLAHE view; read 3 = sharpened grey view only on a size/DOT conflict; ≤ 3 calls/image, identical requests never vote twice. Every region is validated by `decode_tyre_text` (D-011). **`ok` needs 2 agreeing reads** (`CONFIRM_READS_FOR_OK = 2`), so a clean photo costs 2 calls; one uncorroborated read is capped at `low_confidence`. Conflicts without a 2-of-3 majority → field `null` + `reads_disagree`. Markings: intersection across reads (disagreement flagged, non-blocking). Image-quality flags lower confidence. Provider refusal → `llm_refused`; failure → `error` + `llm_failed`; invalid output → `unmeasurable`. No key → `error` per element, exit 0. Labels format and metrics: `eval/l1l2_eval.py`; capture protocol: `docs/sidewall-capture.md`.
- **Why:** self-reported model confidence is uncalibrated; corroboration is the cheapest guard against confident hallucinations (processing time is not graded).
- **Alternatives:** single read (half the cost, more confident-wrong outputs); always 3 reads (cost).
- **Impact:** C: L2 `low_confidence` results need the manual-check UI; API calls cost ~2 VLM calls per sidewall photo. Revisit `CONFIRM_READS_FOR_OK` after the eval.

## D-014 · Automatic vision-provider fallback (Gemini → OpenAI)
- **When / who:** Sat · A
- **Status:** active
- **Decision:** Optional `RODI_VLM_FALLBACK_PROVIDER` / `RODI_VLM_FALLBACK_MODEL` (Settings). `get_llm_client()` then returns a `FallbackVisionClient`: on a primary service failure the call goes to the fallback; refusals and invalid output are never re-asked elsewhere. Circuit breaker: primary skipped for `FALLBACK_COOLDOWN_S` (300 s) after exhausted transient retries or 2 consecutive failures; if the fallback fails during cooldown the primary is probed once. Thread-safe (lock + per-thread "who answered"); `read_sidewall` uses one process-wide default client (restart to pick up `.env` changes). Results record the answering model in `meta.model` and `meta.extra.fallback_used=true` when the fallback answered. Verified live 2026-11-28: every Gemini flash model returned 503/504 ("high demand"); `openai` / `gpt-5.4-mini` passed both smoke tests (incl. the real `SidewallRead` strict schema) and an end-to-end L2 CLI run (correct `205/55 R16 91V XL`, DOT 34/2023, 2 calls). Primary stays Gemini `gemini-3.6-flash` (D-012) until it is reachable and evaluated.
- **Why:** a provider outage during the demo or the graded run must not zero L2; processing time is not graded.
- **Alternatives:** manual `.env` switch (slow, error-prone under pressure); OpenAI as primary (not yet compared on our photos).
- **Impact:** C/API: reuse one client per process; reports can show which model read a tyre. README must list both services (M4). Compare both models on `eval/l1l2_eval.py` once photos exist and pick the primary by accuracy.
