# Rodi Vision — HackEPS 2026 (RODI Motor Services challenge)

> Source: `.claude/HackEPS 2026 - Repte RODI - Presentació v2.pdf` (slides in Catalan). This file is the distilled spec.
> Team/repo name: InterTractor. Prize: €1,000 per team.

## How we work (read first — every agent, every session)
Three people work in parallel, each with their own Claude. To stay aligned:
1. **Before doing anything, read `docs/PLAN.md` and `docs/DECISIONS.md`.** PLAN = milestones, who owns which paths,
   task checklists, scores. DECISIONS = choices already made (don't re-litigate them; supersede with a new entry).
2. **Know your slot.** If the user hasn't said whether they are **A** (tyre data L1/L2 + contracts/CLI + L5 engine),
   **B** (tread depth L3) or **C** (FastAPI + Flutter app, L4 report, L5 UI/PDF, demo), ask once, then work only on
   that slot's tasks and paths (ownership table in PLAN.md). Need something in another owner's path? Tell the user
   so they can coordinate; don't edit it.
3. **Build against `rodi/contracts.py`.** It is the only interface between modules. Never change it silently: a
   contract change needs a DECISIONS entry and a heads-up to the team. Use the mocks until the real module lands.
4. **Keep the docs current as you go:**
   - Finished/blocked a task → tick it / update the Status + Blockers line **in your own workstream section** of PLAN.md.
   - Made a choice that affects others or is hard to undo (library, model, data format, protocol, schema) →
     **append** a `D-NNN` entry to DECISIONS.md (next number, template at its top). Never edit old entries.
   - At sync checkpoints (H8, H16, H21) fill your numbers in the Scores table.
5. **Git:** work on `a/…`, `b/…` or `c/…` branches; merge to `main` often; `main` must always run. Shared files
   (`rodi/contracts.py`, `CLAUDE.md`, `requirements.txt`, `docs/`) go in small separate commits. Never commit
   `data/`, `.env` or API keys (keys live in `.env`: `GEMINI_API_KEY`, `OPENAI_API_KEY`).
6. **Scope discipline:** a level done well beats five half-done. If stuck, fall back to manual input and move on;
   note it in your PLAN section.

Stack (D-001/D-002): Python package `rodi/` + FastAPI, Flutter app in `app/`, Gemini/OpenAI vision (local models as
fallback). Correction script: `python -m rodi.cli <level> <images...>` → JSON per element.

## The problem in one line
A mobile app for a car workshop's **check-in**: the receptionist (no training, **< 3 min per vehicle**) photographs the
4 tyres + does a 360° walk-around; the app reads tyre sidewall data, measures tread depth, detects bodywork damage,
and produces a **customer report** and a **workshop intake sheet**.

Today it's all done by eye/paper ("was this scratch already there?" has no answer). Goal: measured, photographed, honest.

## Levels (1,200 pts total) — "better one level done well than five half-done"
| # | Name | Pts | Difficulty | Graded by |
|---|------|-----|------------|-----------|
| 1 | Decode the code (from **transcribed text**) | 100 | Easy | auto script |
| 2 | Read the sidewall (from a **real photo**) | 200 | Medium | auto script |
| 3 | How much tread is left? (depth from photos) | 300 | Hard | auto script |
| 4 | Customer report | 200 | Medium | jury |
| 5 | 360° walk-around → damage intake sheet | 400 | Very hard | jury |

If a level fails, **enter data manually and continue** — that level scores 0 but later ones still score.

### Level 1 & 2 — sidewall decoding
Example `205/55 R16 91V` + `DOT 4B2X 3423`:
- `205` width mm · `55` aspect ratio (sidewall height = 55% of width) · `R` radial · `16` rim diameter (in)
- `91` load index → 615 kg/tyre · `V` speed symbol → 240 km/h
- DOT last 4 digits `WWYY` → week 34 of 2023 (age ≈ 3 years as of 2026)
- Other sidewall text that may appear: `RADIAL`, `TUBELESS`, `M+S`, `XL`/`RF`, `ZR`, `LT`/`P` prefix.
- L1 = parse a text string. L2 = OCR on a real sidewall photo (curved, low-contrast embossed text — hard; consider
  a vision LLM, unwarping the arc, grazing light/contrast enhancement).

Lookup tables to implement in full in code:
- Speed: L120 M130 N140 P150 Q160 R170 S180 T190 U200 H210 V240 W270 Y300 (km/h).
- Load index (kg): 80→450, 82→475, 84→500, 85→515, 86→530, 87→545, 88→560, 89→580, 90→600, 91→615, 92→630,
  93→650, 94→670, 95→690, 96→710, 97→730, 98→750, 99→775, 100→800, 101→825, 102→850, 103→875, 104→900,
  105→925, 106→950, 107→975, 108→1000, 109→1030, 110→1060 (use a complete standard table 60–130).

### Level 3 — tread depth (tie-breaker!)
- Measure **3 zones per tyre: inner, centre, outer**. New tyre ≈ 8 mm.
- **1 to 3 photos** of the tread, with a capture protocol **we define**.
- Scored vs. a real depth gauge: **mean error ≤ 0.5 mm = full points; ≤ 1 mm = partial**.
- **Tie-break between teams = lowest level-3 error** → this is the most important accuracy target.
- Hints from RODI: wear indicator bars (1.6 mm), the gold rim of a €1 coin (~3.5 mm) inserted in the groove,
  grazing/raking light, phone LiDAR. References in the photo (coin, ruler, template) are **allowed** if a
  receptionist could do it.
- Traffic-light mapping (slide 8):
  - `< 1.6 mm` **Il·legal** (red) · `1.6–3 mm` **Canviar** / change (orange) · `3–4 mm` **Planificar** / plan (yellow) · `≥ 4 mm` **Correcte** (green)

### Level 4 — customer report
Per-tyre depth (FL/FR/RL/RR) with traffic-light colour, plus an axle-level recommendation. Example:
FL 4.8 🟢, FR 4.5 🟢, RL 2.7 🟠, RR 2.9 🟠 → "Recommendation: replace the rear axle". Must be clear & honest for a
non-expert customer. Should also include L1/L2 data (size, age from DOT, etc.).

### Level 5 — 360° walk-around
From a 360° video/photos, detect and **locate** damage on a top-down car diagram (numbered pins + list), e.g.
"1 scratch front bumper, 2 dent rear-right door, 3 scuffed rear rim". Each damage with its photo.
**Extra:** compare check-in vs. check-out (before/after diff).
RODI provides 360° vehicle videos **with annotated damages**.

## Evaluation
- **60%** levels passed (points on a **private test set** + demo)
- **20%** real usefulness (fast for receptionist, clear for customer)
- **10%** technical quality (robust to bad photos, clean code)
- **10%** presentation (demo clarity + answers)
- Tie → lowest level-3 error. Levels 1–3 auto-graded by **our correction script**; 4–5 judged by jury.
- Jury: Marc Pàmpols (Head of Tech), Esteban Fandos (Full-stack dev), Angel Baró (Projects & AI).

## Deliverables
1. **Repo + README**: how to run it and **which services/APIs are used** (mandatory to list AI APIs).
2. **Correction script**: receives images, returns **one JSON per element** (exact schema not in slides — ask RODI
   staff; until then design a clear, stable schema per level).
3. **Mobile app**: a prototype that really works. Mobile web is fine; phone can act as camera with compute on laptop/cloud.
4. **Live demo 5–10 min + 3 min Q&A**. Bring backup video/screenshots.

## Constraints / FAQ (relaxed)
- Processing time is **not** counted (slow OCR/AI is fine). Only the receptionist's hands-on time matters (< 3 min).
- No GPU needed; CPU models and free-tier services OK. Spend isn't judged.
- Any AI API allowed (generative or classic CV) — just declare it in the README.
- Test photos will be **normal conditions**, like ones we can take in the room. Real tyres + a depth gauge are
  available in the room → **collect our own labelled dataset** (photos + gauge readings) for L3 calibration.
- Code is ours; **do not publish/reuse RODI data outside HackEPS** (keep RODI data out of public repos).

## Dataset (`data/dataset/`, RODI-provided, ~53 MB — never commit, must be gitignored)
**Only Level 5 data so far.** No tyre/sidewall/tread images exist yet → L1–L3 data must be self-collected in the room
(tyres + depth gauge) or obtained from RODI.

5 cars, each with 3 files sharing a stem (`angel`, `bea`, `elisenda`, `jordi`, `sergi`):
- `<name>.mp4` — handheld **portrait** 360° walk-around, one continuous take, close range (~1–2 m), parking garages /
  car wash. No fixed start side or direction (route is noted in the `.txt`).
- `<name>.txt` — **ground-truth intake sheet (Spanish)**: header (vehicle model+colour, licence plate, source video,
  route) + table `# | Zona | Desperfecto | Seguridad | Dónde se ve` + free-text notes.
  - `Seguridad` = annotator confidence: `Alta`, `Media-alta`, `Media`, `Media-baja`, `Baja`.
  - `Dónde se ve` = video timestamp range `m:ss-m:ss` (sometimes `0:00 y 1:14`, or `Todo el vídeo`).
  - `Zona` vocabulary: Paragolpes delantero/trasero (+ esquina izq./dcha., centro, parte baja), Puerta
    delantera/trasera izq./dcha., Aleta delantera/trasera, Portón trasero, Capó, Techo, Llanta/Rueda X, Faros,
    Retrovisores, Bajo de puerta/estribo, Boca de combustible.
  - Damage types: rozadura (scuff), rayada (scratch), picotazo (stone chip), abolladura (dent), golpe (impact),
    grieta/pieza desencajada (crack/misaligned part), pintura quemada/desconchada (sun-burnt/peeling paint),
    ópticas amarillentas (yellowed headlights), missing parts (hubcap, fuel flap).
- `<name>.pdf` — **reference example of the expected Level-5 output** (Spanish, branded "RODI MOTOR SERVICES"):
  1. Header: Matrícula, fecha, vehículo, color + blank fields (Nº de orden, Kilómetros, Cliente, Centro); a hero frame.
  2. "Resumen": sentence summary + table `Nº | Zona | Estado` where Estado ∈ {**Confirmado**, **Pendiente de
     verificar**} + "Sin daños apreciables en: …" (clean zones).
  3. "Detalle": per damage, overview frame + zoomed crop, both with a numbered red circle, short description, Estado.
  4. "Conformidad del cliente": checkboxes, observaciones, signature blocks (cliente / recepción).
  - The PDF list is **curated, not 1:1 with the txt**: elisenda txt 6 → pdf 5 (merged same impact), sergi txt 8 → pdf 7;
    low-confidence items become "Pendiente de verificar". jordi pdf has 10, angel 2, bea 3.

| Car | Video | Damages (txt) | Notes |
|-----|-------|---------------|-------|
| angel — Renault Clio V, blue | 464x832, 60 fps, 30 s | 2 (both low/med) | wet & dirty in car wash; drops ≈ chips |
| bea — Toyota C-HR, dark grey | 720x1280, 24 fps, 27 s | 3 (med→low) | near-new; red parking light, pillars occlude |
| elisenda — Corolla Touring, white | 464x832, 30 fps, 60 s | 6 (rear-right impact) | sun reflections on white; ends with wheel close-up |
| jordi — Renault Mégane I, blue | 576x1024, 29 fps, 75 s | 10 | old car: sun-burnt roof, yellowed lights, missing hubcap |
| sergi — BMW X1 M Sport, white | 720x1280, 24 fps, 33 s | 8 (small chips/scratches) | white paint hides fine scratches |

Implications for L5: low resolution + reflections/dirt mean false positives are a real risk → output a confidence and
a "pending verification" state like RODI does; sample frames (~1–2 fps), use a vision LLM per frame/segment to
detect + localize to a car zone, dedupe across frames, pick best frame + crop as evidence, map zones onto a top-down
diagram. Evaluation against these 5 txts can be done by matching (zone, timestamp) pairs.

## Open questions to ask RODI staff early
- Exact input format and JSON output schema of the correction script for L1, L2, L3 (field names, units, zone keys).
- How the private test set is structured (one image per tyre? folders? naming?).
- L3: are depths reported per zone or per tyre average? Which zone definitions?
- Will tyre photos (sidewall / tread with gauge readings) be provided, or must we collect them all ourselves?
- L5 grading: is it matched against the `.txt` list or the curated `.pdf`? Is Spanish output expected?

## Priorities and milestones
See `docs/PLAN.md` (milestones M0–M4, owners, checklists). Answers from RODI to the questions above get recorded
in `docs/DECISIONS.md`.
