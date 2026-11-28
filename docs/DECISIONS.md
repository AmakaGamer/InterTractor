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
