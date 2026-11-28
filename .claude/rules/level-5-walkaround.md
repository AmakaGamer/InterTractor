---
paths:
  - "rodi/damage/**"
  - "tests/damage/**"
  - "eval/l5_eval.py"
  - "rodi/report/**"
  - "app/**"
---
# Level 5 — 360° walk-around → damage intake sheet (400 pts, judged by the jury)

From a 360° video/photos, detect and **locate** damage on a top-down car diagram (numbered pins + list), e.g.
"1 scratch front bumper, 2 dent rear-right door, 3 scuffed rear rim". Each damage comes with its photo.
**Extra:** compare check-in versus check-out (before/after diff).
Split: slot **A** builds the engine (`rodi/damage/`, `eval/l5_eval.py`); slot **C** builds the intake-sheet UI and PDF
(`rodi/report/`, `app/`). Each `DamageItem` carries `confidence` + `status`; the receptionist confirms/rejects each item
with one tap before the PDF (D-006).

## Dataset `data/dataset/` (RODI-provided, ~53 MB, confidential, gitignored, never commit)
5 cars, 3 files per stem (`angel`, `bea`, `elisenda`, `jordi`, `sergi`):
- `<name>.mp4`: handheld **portrait** 360° walk-around, one continuous take, close range (~1–2 m), parking garages /
  car wash. No fixed start side or direction (the route is in the `.txt`).
- `<name>.txt`: **ground-truth intake sheet (Spanish)**: header (model + colour, plate, source video, route) + table
  `# | Zona | Desperfecto | Seguridad | Dónde se ve` + free-text notes.
  - `Seguridad` (annotator confidence): `Alta`, `Media-alta`, `Media`, `Media-baja`, `Baja`.
  - `Dónde se ve`: timestamp range `m:ss-m:ss` (sometimes `0:00 y 1:14`, or `Todo el vídeo`).
  - `Zona` vocabulary: Paragolpes delantero/trasero (+ esquina izq./dcha., centro, parte baja), Puerta
    delantera/trasera izq./dcha., Aleta delantera/trasera, Portón trasero, Capó, Techo, Llanta/Rueda X, Faros,
    Retrovisores, Bajo de puerta/estribo, Boca de combustible.
  - Damage types: rozadura (scuff), rayada (scratch), picotazo (stone chip), abolladura (dent), golpe (impact),
    grieta/pieza desencajada (crack/misaligned part), pintura quemada/desconchada (sun-burnt/peeling paint),
    ópticas amarillentas (yellowed headlights), missing parts (hubcap, fuel flap).
- `<name>.pdf`: **reference example of the expected output** (Spanish, branded "RODI MOTOR SERVICES"):
  1. Header: Matrícula, fecha, vehículo, color + blank fields (Nº de orden, Kilómetros, Cliente, Centro); hero frame.
  2. "Resumen": summary sentence + table `Nº | Zona | Estado`, Estado ∈ {**Confirmado**, **Pendiente de verificar**}
     + "Sin daños apreciables en: …" (clean zones).
  3. "Detalle": per damage, overview frame + zoomed crop, both with a numbered red circle, short description, Estado.
  4. "Conformidad del cliente": checkboxes, observaciones, signature blocks (cliente / recepción).
  - The PDF list is **curated, not 1:1 with the txt**: elisenda txt 6 → pdf 5 (merged same impact), sergi txt 8 →
    pdf 7; low-confidence items become "Pendiente de verificar". jordi pdf has 10, angel 2, bea 3.

| Car | Video | Damages (txt) | Notes |
|-----|-------|---------------|-------|
| angel — Renault Clio V, blue | 464x832, 60 fps, 30 s | 2 (both low/med) | wet and dirty in car wash; drops ≈ chips |
| bea — Toyota C-HR, dark grey | 720x1280, 24 fps, 27 s | 3 (med→low) | near-new; red parking light, pillars occlude |
| elisenda — Corolla Touring, white | 464x832, 30 fps, 60 s | 6 (rear-right impact) | sun reflections on white; ends with wheel close-up |
| jordi — Renault Mégane I, blue | 576x1024, 29 fps, 75 s | 10 | old car: sun-burnt roof, yellowed lights, missing hubcap |
| sergi — BMW X1 M Sport, white | 720x1280, 24 fps, 33 s | 8 (small chips/scratches) | white paint hides fine scratches |

Read the PDFs only with the `pages` parameter and only when the layout matters; this table is the summary.
Preprocessed artefacts: `data/dataset/ground_truth.json` (from the txts) and frames in `data/frames/<car>/`.

## Implications
Low resolution, reflections and dirt mean false positives are a real risk → output a confidence and the "Pendiente de
verificar" state as RODI does. Sample frames (~1–2 fps, sharpest per window), use a vision LLM per frame/segment to
detect and localise to a zone, dedupe across frames, pick the best frame + crop as evidence, map zones onto a
top-down diagram. Evaluate against the 5 txts by matching (zone, timestamp-overlap) pairs: precision, recall, F1 per
car, logged in `docs/experiments/l5.md`. Do not overfit prompts to 5 cars: hold one car out when tuning.
