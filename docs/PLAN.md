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
| H16 | 100% (40 held-out codes, `docs/experiments/l1.md`) | not measured (no photos yet) | | 0.73 / 10 of 27 detections (P 0.63, R 0.59, F1 0.61, held-out car F1 0.67) | A numbers 2026-11-28; L5 = E3a run on RODI's 5 videos, gpt-5.4-mini |
| H21 | 100% (40 held-out codes; unchanged after DOT fixes) | held-out 5 tyres / 17 photos: width 83 %, aspect 83 %, rim 92 %, speed 58 %, load 42 %, DOT 0/2; 0 % confident-wrong | | 0.73 / P 0.63, R 0.59, F1 0.61 (unchanged) | A numbers 2026-11-29; L2 with gpt-5.4-mini (Gemini quota), `docs/experiments/l2.md` |
| H21b | 100% | held-out per photo (gpt-5.5): width 92 %, rim 92 %, load 67 %, speed 67 %, DOT 2/2; 0 % confident-wrong | | 0.73 / P 0.63, R 0.59, F1 0.61 (default mini; gpt-5.5 detect: P 0.75, R 0.52, F1 0.61, R-high 0.64) | A numbers 2026-11-29 late; L2 D-038, L5 D-036 |
| H21c | — | — | **MAE 0.91** (bias +0.12, 50 % ≤ 0.5 mm, 66.7 % ≤ 1.0 mm, 100 % bucket, 2 tyres / 6 zones) | — | B 2026-11-29 after `b/l3-zone-tag` merge: within partial-points target, half within full-points |

---

## Workstream A — Tyre data & 360°
**Status:** M0 contract done (D-009, D-010, `docs/CONTRACT.md`) · M1 L1 parser done (`rodi/tyre/`, D-012, 98% cov) · L2 v1 code + real Gemini/OpenAI client (D-013, D-014) + auto fallback verified live with OpenAI `gpt-5.4-mini` (D-015) · model ids confirmed live: `gemini-3.6-flash` + fallback `gpt-5.4-mini`, `pytest -m llm` 4/4 (D-020; Gemini can return 429, fallback covers it) · **Blockers:** none; Gemini free-tier quota exhausted 2026-11-29 (billing to enable), OpenAI fallback covers it · M2 L5 engine v1 done on `a/l5-engine` (D-016; `rodi/damage/`, `eval/l5_*`), served by the registry; L5 eval: F1 0.61 (P 0.63 / R 0.59), recall high-conf 0.73, held-out 0.67 after E3a split-item merge (`docs/experiments/l5.md`); E3b condition call rejected (flag off, gpt-5.4-mini sees no defects); E4 free cache-only sweep: thresholds/weights at optimum, top surfaces never clean (D-022, contradictions 8 → 6); more F1 needs paid calls; M3 done: L5 + L2 (synthetic) robustness, check-in/out diff (D-021) · **2026-11-29 late:** L2 reads with gpt-5.5 via `RODI_L2_MODEL` (D-038; held-out per photo load 42→67 %, speed 58→67 %, DOT 0/2→2/2, 0 % confident-wrong — **set `RODI_L2_MODEL=gpt-5.5` in your .env**); L5 E5: gpt-5.5 detect opt-in only (held-out did not confirm), clean-zone neighbour rule kept (contradictions 6→3, D-036); diff calibrated on reversed re-analyses, match threshold 0.45 (D-037, `eval/l5_diff_calib.py`)
- [x] M0: ask RODI open questions — *answered: formats are ours; chosen in D-018 (L3 per-zone scoring and L5 .txt/.pdf still open)*
- [x] M0b: implement D-018 — `rodi.cli all testset/`, `results.csv`, `score.json` (`rodi/scoring.py`), `tests/fixtures/testset/` in `/preflight`
- [x] M0: `rodi/contracts.py` + mocks for every level; CLI skeleton returns mock JSON (+ `rodi/services.py` registry, JSON Schemas in `docs/schema/`)
- [x] M1: L1 parser (`205/55 R16 91V`, DOT `WWYY`, XL/ZR/M+S/LT…) + full load/speed tables + tests — *`decode_tyre_text` ready for L2 validation*
- [x] M1: L2 v1 — sidewall photo → VLM → parse/validate with L1 — *done 2026-11-29: 17 tyres / 60 labelled photos (`data/own/sidewall/`); `overview_tiles_upright` default (D-024 + D-028: text at any angle re-read upright), DOT parser fixes, two-tier vote across photos (D-025/D-026). Held-out (5 tyres, used once): per photo width 83 %, aspect 83 %, rim 92 %, speed 58 %, load 42 %, DOT 0/2; 0 % confident-wrong (`docs/experiments/l2.md`). Open: Gemini has no billing (all numbers are gpt-5.4-mini; run with `RODI_VLM_PROVIDER=openai`); confidence calibration so a single read can be `ok` (UX only)*
- [x] M2: L5 frame sampling + blur filter (relative to video median) + dedupe — *`rodi/damage/frames.py`; batches of 6 frames instead of tiling (frames are ≤ 1280 px)*
- [x] M2: L5 VLM detection → structured JSON (survey + detect batches + verify; side from geometry) — *`vlm_schema.py`, `prompts/`, `orientation.py`*
- [x] M2: L5 cross-frame voting + dedupe by zone; best frame + crop as evidence — *`aggregate.py`, `evidence.py`, `walkaround.py`*
- [x] M2: `eval/l5` — match (zone, timestamp) against `data/dataset/*.txt` — *baseline + E1/E2 logged in `docs/experiments/l5.md`*
- [x] M3: robustness; stretch: check-in vs check-out diff — *L5: 78 adversarial tests, no-car → never clean/confirmed, CLI missing path → error row; L2: 24 end-to-end degraded-photo/impossible-answer tests (`tests/tyre/test_sidewall_robustness.py`, synthetic; recheck on real photos); diff done: `rodi/damage/diff.py` + `rodi.cli diff` (D-021, 44 tests, weights uncalibrated: no paired videos); pair eval ready: `eval/l5_diff_eval.py` on `data/own/walkaround_pairs/<car>/{checkin,checkout}.mp4 + new_damages.txt`*
- [x] M3b: L5 E5 (stronger model, clean-zone rule), diff calibration, L2 model upgrade — *D-036/D-037/D-038; logs in `docs/experiments/l5.md`, `l2.md`*
- [x] M3c: D-044 zone tag — contract `zones=`, CLI reads each photo's zone from its name (`testset/l3/<tyre>/inner.jpg`…), API `zones` form field; only C's 3-shot tread step in the app left
- [ ] M4: README sections — *A's done (run, `rodi.cli all`, L1/L2/L5 method + numbers, AI services table); B (L3) and C (API/app/report) placeholders marked in README*

## Workstream B — Tread depth (L3)
**Status:** M0 + eval harness + quality gate + baseline stages 1–7 + **real-photo tuning on 17 coin-in-groove + 2 labelled tyres + 6-zone eval** (2026-11-29). Coin detector v2 (D-032): 1/17 → 17/17 on phone shots. Coin-first groove ROI (D-033): bypasses global detector when a coin is present. Depth formula switched from `rim_mm - band` to `diameter_mm - band` (face-on €2 coin, max 25.75 mm). Rib-top detector uses **edge-density** on shoulder columns (|Sobel-y|; sidewall above the tread is smooth, rib surface is textured). The shoulder sampling margin was switched from a fixed 8 px to `0.30 * a_px` (scales with coin size) because an 8-px margin let the coin's rim shadow bleed into the |Sobel-y| profile and trigger a spurious early rib-top on 3/6 zones. **MAE on the 6-zone labelled set went 8.32 → 2.48 → 0.91 mm (9×)** — now **within the partial-points target (1.0 mm)**; 50 % zones within 0.5 mm (full-points), 66.7 % within 1.0 mm; bias nearly eliminated (+1.56 → +0.12). Per-zone MAE: inner 1.35, centre 0.73, outer 0.65. Supporting fixes: `measure_tread(zone_hint=...)` replaces the broken image-thirds `_coin_zone` heuristic; `FlagCode.BLURRY` is advisory (D-034); multi-photo aggregator picks the highest-confidence per-image depth and adds `METHODS_DISAGREE` when per-shot spread > 1.0 mm. 147 tread tests + mypy green · **Residual:** tyre1 inner 2.40 mm off (6.8 vs 4.4) — remaining feature above the rib in that one shoulder band; adversarial degraded-image tests · **2026-11-29 (`b/l3-zone-tag` **merged to `main`**, commit `c4f5efe`):** `measure_tread(zones=...)` takes one zone per photo, else reads `_inner/_centre/_outer` from the filename (bare `inner.jpg` works too), else guesses (→ `low_confidence` + flag, preserved across the multi-photo combine); default coin is now €2 (CLI/API were silently using €1 dimensions → ~10 % under-read); capture protocol v0.2 (face-on €2 coin, 3 shots per tyre, no tilt). Re-eval after merge: MAE unchanged at 0.91 mm (eval already passed `zone_hint` + `coin_spec` per row). **Blocker:** passing zones from the API and the app needs A's contract kwarg + C's upload field and 3-shot tread step (D-044: A's contract + CLI part on `a/d039-zones`, C's part pending); the CLI already works via filenames. Next: adversarial degraded-image tests, residual inner-zone fix on tyre1
- [x] M0: `rodi/tread` stub conforming to `TreadResult`; capture protocol v0 — now v0.1 with ~30° tilt requirement (D-033)
- [x] M1: dataset — 2 tyres × 3 zones (inner/centre/outer) with vernier-caliper gauge readings and side-view + ~30° tilted photos, €2 coin reference, documented in `data/own/tread/labels.csv` + `data/own/tread/README.md`; 17 coin-example shots on other cars kept for coin-detector robustness. *Scope reduction vs the original ≥20 tyres target: dataset is a 2-person collection constraint, not a plan gap*
- [x] M1: baseline method — stages 1 (preprocess), 2 (coin), 3 (grooves), 4 (zones), 5 (scale), 6 (depth), 7 (aggregator) wired in `rodi/tread/measure.py`; eval harness `eval/l3_eval.py` ready (MAE/bias/%≤0.5·1.0/worst 5). Plan: `.work/plans/l3_baseline.md`.
- [x] M1b: real-photo robustness — coin detector v2 (D-032) + coin-first groove ROI (D-033) + BLURRY threshold re-calibrated 100→35 (D-032); end-to-end 15/17 phone shots return a depth
- [~] M2: CLI wire-in done (`python -m rodi.cli 3 <tyres...>` and `python -m rodi.cli all testset/` call `rodi.tread.measure_tread` via `rodi/services.py`; `mocked` set is empty); remaining — LOTO calibration + iterate to ≤0.5 mm on held-out — *blocked on method: current coin-only reference caps measurable depth at ~3.0–3.5 mm; a taller reference (2 cm template or stacked coins) is needed before more tuning helps. Plan in `.work/plans/l3_taller_reference.md`*
- [~] M3: bad photos → explicit flags via `rodi/tread/quality.py` (D-031) + silent-clamp guard in `depth.py` (actionable tilt hint when coin is near-top-down, D-033); UNMEASURABLE reasons differentiate "no usable photos" vs "reference not found" vs "no zone could be measured"; manual-entry fallback = C's UI turf
- [~] M4: README L3 section landed; `data/own/tread/README.md` documents the per-tyre folder layout + €2 coin reference; numbers for slides wait on taller-reference method extension

## Workstream C — App & reports
**Status:** M2 done: L4 report (D-023) + L5 intake sheet with on-phone signature (D-027); L5 sheet verified with A's real engine on elisenda (engine side-swap + smeared crops reported to A); M4 README C done; M3 guided capture + quality check + UI polish done (D-034); next: real-phone check and timing test · **Blockers:** none (0.5 mm manual tread uncertainty + tread photo order to agree with B)
- [x] M0: FastAPI stub — `rodi/api/` (`uvicorn rodi.api:app --host 0.0.0.0 --port 8000`), typed errors, `/health`, tests in `tests/api/`
- [x] M0: Flutter Android project `app/` with connection screen calling `/health` (D-008); `flutter test` green
- [x] M0: verify from the real phone over the venue Wi-Fi (connect, server down, wrong address: all OK)
- [x] M0: level endpoints on mocks: inspections, uploads → jobs, manual edits, `/tyre-codes`, damage review (D-011)
- [x] M1: Flutter flow: vehicle → 4 tyres (sidewall + tread) → 360° video → background upload → review + manual edits (D-019); real-phone timed run pending
- [x] M2: L4 customer report (per-tyre depth + traffic light, axle recommendation, tyre size/age), es+ca, PDF shared from the app (D-023)
- [x] M2: L5 intake sheet: top-down car with numbered pins, confirm/reject per item, multi-page PDF like RODI's, on-phone conformity signature (D-027)
- [x] M3: guided capture + on-phone quality check (D-034) — *car map is the navigation (tap a wheel, Flanco/Banda switch, wheel halves fill), framing guide per shot kind, flash + haptics, torch, walk-around ring on the video; `LumaQualityGate` warns (dark/glare/blur, thresholds are guesses) with "Usar igualmente"; 221 Flutter tests*
- [x] M3: UI/UX polish — *RODI design system (palette from the slides, Archivo font, tokens, light/dark), all screens restyled, review car overview; rendered at phone size in widget tests, **not yet seen on the real phone***
- [x] M3: sidewall code breakdown on the tyre card like RODI's slide (7 fields, "No leído"/"Comprobar", DOT-only read kept) — *installed on the phone, not yet seen with a live result; L2 reader issues found on real photos (prompt example 91V copied, one bad photo erases a good size, `D17.98M` breaks the parser, OpenAI invents sizes on far shots) reported to A*
- [x] App testing aids: Windows build + gallery/file picker (D-039), skip buttons + "Descargar PDF" (D-040)
- [x] UI v2 redesign (D-043) — *RODI logo/palette, camera stays on step until Siguiente + torch + car map, review/report/intake/diff/signature restyled, tyre loader; 331 Flutter tests; installed on the phone, not yet tried with a live inspection*
- [x] L5 circles on the damage: coarse-to-fine zoom call in A's engine, always a circle (D-041, D-042, experiment l5-E6) — *A to review; `tests/damage/test_evidence.py` does not import on Windows (`os.geteuid`), pre-existing, A to fix*
- [ ] M3: timing test < 3 min on the real phone + calibrate quality thresholds on our photos
- [x] M4: README C sections (backend run + `RODI_API_*` table, app build/run + phone↔laptop, receptionist flow, L4/L5 method, no external service for app/report) + `app/README.md` — *Flutter steps not re-run on this laptop (no SDK here)*
- [ ] M4: backup demo video/screenshots, slides, rehearsals

---

## Git rules
- Branch per person: `a/<topic>`, `b/<topic>`, `c/<topic>`. Merge to `main` often; **`main` must always run**.
- Don't edit another owner's paths without asking them.
- Shared files (`rodi/contracts.py`, `CLAUDE.md`, `requirements.txt`, `docs/`) → small separate commits, announced.
- In `PLAN.md` edit only your own workstream section + your column of a sync row. `DECISIONS.md` is append-only.
- Never commit `data/`, `.env` or keys. Keys go in `.env` (gitignored) and are read from env vars.
