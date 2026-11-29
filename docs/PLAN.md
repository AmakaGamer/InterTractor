# PLAN — Rodi Vision (team of 3, ~24h)

> Living document. **Read before you start working; update your own section when a task changes state.**
> Spec lives in `CLAUDE.md`. Choices live in `docs/DECISIONS.md`.
> H0 = hackathon start (Saturday). Write real clock times next to the H-marks once known.

## Who is who
| Slot | Person | Focus |
|------|--------|-------|
| A | _claim me_ | Tyre data (L1, L2) + contracts/CLI, then 360° damage engine (L5) |
| B | _claim me_ | Tread depth (L3) — the tie-breaker, full focus |
| C | _claim me_ | FastAPI + Flutter app, customer report (L4), intake sheet UI/PDF (L5), demo |

## Ownership (one owner per path → no merge conflicts)
| Path | Owner | Notes |
|------|-------|-------|
| `rodi/contracts.py` | A (shared) | **The interface.** Change only with a DECISIONS entry + tell the team |
| `rodi/cli.py` | A | Correction script: `python -m rodi.cli <level> <images...>` → JSON per element |
| `rodi/tyre/` | A | L1 parser, load/speed tables, L2 sidewall OCR |
| `rodi/damage/` | A | L5 engine: frames → detections → aggregated damage list |
| `rodi/tread/` | B | L3 depth estimation + capture protocol |
| `rodi/api.py` | C | FastAPI endpoints; calls tyre/tread/damage via contracts |
| `rodi/report/` | C | L4 customer report + L5 intake sheet (HTML → PDF) |
| `app/` | C | Flutter app |
| `eval/l3_*` · `eval/l5_*` · `eval/l1l2_*` | B · A · A | Scorers on our labelled data / `data/dataset/*.txt` |
| `tests/` | each owner for their module | |
| `data/own/tread/`, `data/own/sidewall/` | B, A | Gitignored; share via team drive. Labels in `labels.csv` |
| `CLAUDE.md`, `requirements.txt`, `docs/` | shared | Small separate commits, announce in chat |

## Repo layout (created in M0)
```
rodi/            python package (deps in root requirements.txt)
  contracts.py   pydantic models: TyreSpec, TreadResult, DamageItem, Inspection, ...
  cli.py         correction script entry point
  tyre/  tread/  damage/  report/  api.py
tests/  eval/
app/             Flutter project
data/            gitignored: dataset/ (RODI), own/ (our photos + labels)
docs/PLAN.md  docs/DECISIONS.md
```

## Milestones
✅ = sync checkpoint: everyone merges to `main`, runs end-to-end, updates the Scores table.

| When | Milestone | A | B | C |
|------|-----------|---|---|---|
| H0–H1.5 | **M0 Foundations (together)** | Ask RODI the open questions (CLI JSON schema, test-set format, L5 grading). Write `contracts.py` + mock impls + CLI skeleton | `rodi/tread` stub; capture protocol v0 | FastAPI stub on mocks; Flutter project calling `/health` from the phone |
| H1.5–H8 | **M1 Core levels** | L1 parser + full tables + tests; L2 v1 (vision LLM → validated by L1 parser) | Collect ≥20 tyres × 3 zones (photos + gauge) — **everyone helps 30 min at H1.5**; baseline algorithm + `eval/l3` | API endpoints on mocks; Flutter 4-tyre capture → upload → results screen |
| ✅ H8 | **Sync 1** | L1/L2 real behind the API; photo → JSON works from the phone | | |
| H8–H16 | **M2 Accuracy + 360°** | L5 engine: frame sampling, blur filter, tiling, VLM per frame, cross-frame vote, dedupe; `eval/l5` vs the 5 txts | Iterate L3 to ≤0.5 mm mean error on a held-out split; plug into CLI | L4 report (traffic lights, axle recommendation, tyre age); L5 intake sheet UI (top-down pins, confirm/reject per item) + PDF in RODI format |
| ✅ H16 | **Sync 2 — feature freeze for L1–L3 CLI** | Full CLI run on our held-out data; record scores below | | |
| H16–H21 | **M3 Robustness & polish** | L2/L5 robustness; stretch: check-in vs check-out diff | Bad-photo handling, manual-entry fallback, tie-break tuning | Guided capture hints, <3 min receptionist timing test, UI polish |
| H21–H24 | **M4 Ship (together)** | README: how to run + every service/API used | README L3 section, numbers for slides | Backup demo video/screenshots, slides; 2 full demo rehearsals |

Sleep: rotate in pairs during M2/M3; never all three asleep before Sync 2.
Rule of thumb from RODI: *one level done well beats five half-done* — if a level is stuck, enter data manually and move on.

## Scores (update at each sync)
| Sync | L1 acc. | L2 acc. | L3 mean err (mm) | L5 recall high-conf / false pos. | Notes |
|------|---------|---------|------------------|----------------------------------|-------|
| H8 | | | | | |
| H16 | | | | | |
| H21 | | | | | |

---

## Workstream A — Tyre data & 360°
**Status:** M0 contract done (D-009, D-010, `docs/CONTRACT.md`) · M1 L1 parser done (`rodi/tyre/`, D-012, 98% cov) · L2 v1 code + real Gemini/OpenAI client (D-013, D-014) + auto fallback verified live with OpenAI `gpt-5.4-mini` (D-015; Gemini 503 on 2026-11-28) · **Blockers:** L2 accuracy unknown: needs sidewall photos in `data/own/sidewall/` (protocol `docs/sidewall-capture.md`) + `RODI_VLM_MODEL` confirmed via `pytest -m llm` · M2 L5 engine v1 done on `a/l5-engine` (D-016; `rodi/damage/`, `eval/l5_*`), served by the registry; L5 eval: F1 0.61 (P 0.63 / R 0.59), recall high-conf 0.73, held-out 0.67 after E3a split-item merge (`docs/experiments/l5.md`); E3b condition call rejected (flag off, gpt-5.4-mini sees no defects); M3 L5 robustness done
- [x] M0: ask RODI open questions — *answered: formats are ours; chosen in D-018 (L3 per-zone scoring and L5 .txt/.pdf still open)*
- [x] M0b: implement D-018 — `rodi.cli all testset/`, `results.csv`, `score.json` (`rodi/scoring.py`), `tests/fixtures/testset/` in `/preflight`
- [x] M0: `rodi/contracts.py` + mocks for every level; CLI skeleton returns mock JSON (+ `rodi/services.py` registry, JSON Schemas in `docs/schema/`)
- [x] M1: L1 parser (`205/55 R16 91V`, DOT `WWYY`, XL/ZR/M+S/LT…) + full load/speed tables + tests — *`decode_tyre_text` ready for L2 validation*
- [ ] M1: L2 v1 — sidewall photo → VLM → parse/validate with L1; collect a few sidewall photos with labels — **TODO (human, blocked 2026-11-28: no photos yet)** *code done (`rodi/tyre/sidewall.py`, `eval/l1l2_eval.py`); TODO: collect ≥15 tyres + labels.csv, run smoke + eval, calibrate (plan step 6)*
- [x] M2: L5 frame sampling + blur filter (relative to video median) + dedupe — *`rodi/damage/frames.py`; batches of 6 frames instead of tiling (frames are ≤ 1280 px)*
- [x] M2: L5 VLM detection → structured JSON (survey + detect batches + verify; side from geometry) — *`vlm_schema.py`, `prompts/`, `orientation.py`*
- [x] M2: L5 cross-frame voting + dedupe by zone; best frame + crop as evidence — *`aggregate.py`, `evidence.py`, `walkaround.py`*
- [x] M2: `eval/l5` — match (zone, timestamp) against `data/dataset/*.txt` — *baseline + E1/E2 logged in `docs/experiments/l5.md`*
- [ ] M3: robustness; stretch: check-in vs check-out diff — *L5 done: 78 adversarial tests (`tests/damage/test_walkaround_robustness.py`), fixed no-car → never clean/confirmed, CLI missing path → error row; L2 robustness waits for photos; diff not started*
- [ ] M4: README sections — *A's done (run, `rodi.cli all`, L1/L2/L5 method + numbers, AI services table); B (L3) and C (API/app/report) placeholders marked in README*

## Workstream B — Tread depth (L3)
**Status:** M0 + eval harness + quality gate + baseline stages 1–7 + **real-photo tuning on 17 coin-in-groove + 8 tyre1 shots** (2026-11-28). Coin detector v2 (D-021): 1/17 → 17/17 detection on phone shots via downscaled gold-HSV + HoughCircles. Coin-first groove ROI (D-022): bypasses global groove detector when a coin is present, 0/17 → 15/17 end-to-end depth. Depth saturates at 0.0/3.5 mm because current shots are near-top-down; `rodi/tread/depth.py` now surfaces an actionable "tilt phone ~30° and re-shoot" `VALUE_CLAMPED` flag. Capture protocol v0 updated for ~30° tilt + `WRONG_TILT` reject. 131 tread tests pass · **Blockers:** one tyre re-shot at ~30° tilt + gauge readings to validate a real MAE number; `tyre1_measured/` caliper photos not yet transcribed to `labels.csv`
- [x] M0: `rodi/tread` stub conforming to `TreadResult`; capture protocol v0 — now v0.1 with ~30° tilt requirement (D-022)
- [ ] M1: dataset — ≥20 tyres × inner/centre/outer gauge readings + 1–3 photos each, `data/own/tread/labels.csv` — *17 coin-example shots + 8 tyre1 shots organised in `data/own/tread/{coin_examples,tyre1_measured}/`; tyre1 caliper reads pending human transcription*
- [x] M1: baseline method — stages 1 (preprocess), 2 (coin), 3 (grooves), 4 (zones), 5 (scale), 6 (depth), 7 (aggregator) wired in `rodi/tread/measure.py`; eval harness `eval/l3_eval.py` ready (MAE/bias/%≤0.5·1.0/worst 5). Plan: `.work/plans/l3_baseline.md`.
- [x] M1b: real-photo robustness — coin detector v2 (D-021) + coin-first groove ROI (D-022) + BLURRY threshold re-calibrated 100→35 (D-021); end-to-end 15/17 phone shots return a depth
- [ ] M2: LOTO calibration + iterate to ≤0.5 mm on held-out; wire into CLI end-to-end (currently served via `rodi/services.py`) — *blocked on one ~30° tilted re-shoot with gauge readings; current near-top-down shots make depth saturate even though pipeline runs*
- [~] M3: bad photos → explicit flags via `rodi/tread/quality.py` (D-020) + silent-clamp guard in `depth.py` (actionable tilt hint when coin is near-top-down, D-022); UNMEASURABLE reasons differentiate "no usable photos" vs "reference not found" vs "no zone could be measured"; manual-entry fallback = C's UI turf
- [~] M4: README L3 section landed; `data/own/tread/README.md` documents the re-shoot protocol; numbers for slides wait on one tilted re-shoot

## Workstream C — App & reports
**Status:** M1 built: capture flow + review/edit (D-019), 130 Flutter + 317 API tests green; video verified on the real phone (720p, ~33 MB per 90 s); full timed run pending; next M2 (L4 report) · **Blockers:** none (0.5 mm manual tread uncertainty + tread photo order to agree with B)
- [x] M0: FastAPI stub — `rodi/api/` (`uvicorn rodi.api:app --host 0.0.0.0 --port 8000`), typed errors, `/health`, tests in `tests/api/`
- [x] M0: Flutter Android project `app/` with connection screen calling `/health` (D-008); `flutter test` green
- [x] M0: verify from the real phone over the venue Wi-Fi (connect, server down, wrong address: all OK)
- [x] M0: level endpoints on mocks: inspections, uploads → jobs, manual edits, `/tyre-codes`, damage review (D-011)
- [x] M1: Flutter flow: vehicle → 4 tyres (sidewall + tread) → 360° video → background upload → review + manual edits (D-019); real-phone timed run pending
- [ ] M2: L4 customer report (per-tyre depth + traffic light, axle recommendation, tyre size/age)
- [ ] M2: L5 intake sheet: 360° video capture/upload, top-down car with numbered pins, confirm/reject per item, PDF like RODI's
- [ ] M3: guided capture hints, timing test (<3 min), polish
- [ ] M4: backup demo video/screenshots, slides, rehearsals

---

## Git rules
- Branch per person: `a/<topic>`, `b/<topic>`, `c/<topic>`. Merge to `main` often; **`main` must always run**.
- Don't edit another owner's paths without asking them.
- Shared files (`rodi/contracts.py`, `CLAUDE.md`, `requirements.txt`, `docs/`) → small separate commits, announced.
- In `PLAN.md` edit only your own workstream section + your column of a sync row. `DECISIONS.md` is append-only.
- Never commit `data/`, `.env` or keys. Keys go in `.env` (gitignored) and are read from env vars.
