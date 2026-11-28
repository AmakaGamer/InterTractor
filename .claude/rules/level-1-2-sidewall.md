---
paths:
  - "rodi/tyre/**"
  - "tests/tyre/**"
---
# Levels 1 & 2 — sidewall decoding (100 + 200 pts, auto-graded)

L1 = parse a **transcribed text** string. L2 = read the same data from a **real sidewall photo** (curved,
low-contrast embossed rubber text; hard).

## Code anatomy — example `205/55 R16 91V` + `DOT 4B2X 3423`
- `205` section width (mm) · `55` aspect ratio (sidewall height = 55% of width) · `R` radial · `16` rim diameter (in)
- `91` load index → 615 kg per tyre · `V` speed symbol → 240 km/h
- DOT: last 4 digits `WWYY` → week 34 of 2023 (age ≈ 3 years as of 2026). Pre-2000 tyres use 3 digits (`WWY`):
  report as `unmeasurable`/ambiguous rather than guessing the decade. Week must be 01–53.
- Other sidewall text: `RADIAL`, `TUBELESS`, `M+S`, `3PMSF`, `XL`/`RF` (reinforced), `ZR` (e.g. `225/45ZR17`),
  `LT`/`P` prefix, `C` (commercial) and dual load indices like `104/102R`, speed symbol in parentheses `(Y)`.
- Parser must be tolerant: extra spaces, lowercase, missing slash, OCR confusions (`O`↔`0`, `I`/`l`↔`1`, `S`↔`5`,
  `B`↔`8`) handled explicitly, with a flag recording each correction.

## Lookup tables (implement in full in code, single source `rodi/tyre/tables.py`)
- Speed (km/h): L120 M130 N140 P150 Q160 R170 S180 T190 U200 H210 V240 W270 Y300; `ZR` = > 240; `(Y)` = > 300.
- Load index (kg), from the slides: 80→450, 82→475, 84→500, 85→515, 86→530, 87→545, 88→560, 89→580, 90→600,
  91→615, 92→630, 93→650, 94→670, 95→690, 96→710, 97→730, 98→750, 99→775, 100→800, 101→825, 102→850, 103→875,
  104→900, 105→925, 106→950, 107→975, 108→1000, 109→1030, 110→1060.
  Implement the **complete standard table 60–130** from an authoritative source (ETRTO/ISO 4000); unit-test every
  slide value above.

## L2 strategy notes
- Vision LLM is the fastest path (see `llm-client.md`); feed full-resolution crops, not the whole downscaled photo.
- Preprocessing to try (measure each on our photos): CLAHE contrast, grazing-light capture, unwrapping the arc with a
  polar transform, several overlapping crops.
- Validate every read with the L1 parser; on parser rejection or disagreement between reads, re-read
  (self-consistency) and lower confidence. Unreadable fields → `null`, never guessed.
- Size code and DOT are often in different places, and the full DOT may be on one side only; the capture protocol must
  ask for both shots.
