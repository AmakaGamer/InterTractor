# Rodi Vision — HackEPS 2026 (RODI Motor Services challenge)

> Team/repo: InterTractor (3 people) · Prize €1,000 per team · Slides: `data/Presentacio_Repte_RODI.pdf` (Catalan,
> gitignored). The detailed spec per level lives in `.claude/rules/level-*.md` (auto-loaded when you touch that
> level's files; read the file explicitly when planning a level before its files exist).

## How we work (read first — every agent, every session)
Three people work in parallel, each with their own Claude. To stay aligned:
1. **`docs/PLAN.md` and `docs/DECISIONS.md` are the team's source of truth.** PLAN = milestones, path ownership,
   checklists, scores. DECISIONS = choices already made (don't re-litigate them; supersede with a new entry).
   The SessionStart hook injects your PLAN section and the decision index; open the full files when a task depends
   on them.
2. **Know your slot.** `CLAUDE.local.md` says whether you are **A** (tyre data L1/L2 + contracts/CLI + L5 engine),
   **B** (tread depth L3) or **C** (FastAPI + Flutter app, L4 report, L5 UI/PDF, demo). If it's missing, ask once,
   then work only on that slot's tasks and paths (ownership table in PLAN.md). Need something in another owner's
   path? Tell the user so they can coordinate; don't edit it.
3. **Build against `rodi/contracts.py`.** It is the only interface between modules. Never change it silently: a
   contract change needs a DECISIONS entry and a heads-up to the team (`/contract-change`). Use the mocks until the
   real module lands.
4. **Keep the docs current as you go:**
   - Finished/blocked a task → tick it / update the Status + Blockers line **in your own workstream section** of PLAN.md.
   - Made a choice that affects others or is hard to undo (library, model, data format, protocol, schema) →
     **append** a `D-NNN` entry to DECISIONS.md (next number, template at its top). Never edit old entries.
   - At sync checkpoints (H8, H16, H21) fill your numbers in the Scores table.
5. **Git:** work on `a/…`, `b/…` or `c/…` branches; merge to `main` often; `main` must always run. Shared files
   (`rodi/contracts.py`, `CLAUDE.md`, `requirements.txt`, `docs/`, `.claude/`) go in small separate commits. Never
   commit `data/`, `.env` or API keys (keys live in `.env`: `GEMINI_API_KEY`, `OPENAI_API_KEY`).
6. **Scope discipline:** a level done well beats five half-done. If stuck, fall back to manual input and move on;
   note it in your PLAN section.

Stack (D-001/D-002): Python package `rodi/` + FastAPI, Flutter app in `app/`, Gemini/OpenAI vision (local models as
fallback). Correction script: `python -m rodi.cli <level> <images...>` → JSON per element.

## The problem in one line
A mobile app for a car workshop's **check-in**: the receptionist (no training, **< 3 min per vehicle**) photographs
the 4 tyres + does a 360° walk-around; the app reads tyre sidewall data, measures tread depth, detects bodywork
damage, and produces a **customer report** and a **workshop intake sheet**. Today it's all done by eye/paper ("was
this scratch already there?" has no answer). Goal: measured, photographed, honest.

## Levels (1,200 pts total) — "better one level done well than five half-done"
| # | Name | Pts | Graded by | Owner | Spec |
|---|------|-----|-----------|-------|------|
| 1 | Decode the code (from **transcribed text**) | 100 | auto script | A | `.claude/rules/level-1-2-sidewall.md` |
| 2 | Read the sidewall (from a **real photo**) | 200 | auto script | A | same |
| 3 | Tread depth, 3 zones/tyre — **tie-breaker** | 300 | auto script | B | `.claude/rules/level-3-tread.md` |
| 4 | Customer report | 200 | jury | C | `.claude/rules/level-4-report.md` |
| 5 | 360° walk-around → damage intake sheet | 400 | jury | A engine · C UI/PDF | `.claude/rules/level-5-walkaround.md` |

If a level fails, **enter data manually and continue** — that level scores 0 but later ones still score.

## Evaluation
**60%** levels passed (private test set + demo) · **20%** real usefulness (fast for receptionist, clear for customer)
· **10%** technical quality (robust to bad photos, clean code) · **10%** presentation (demo clarity + answers).
Tie → lowest L3 error. Levels 1–3 auto-graded by **our correction script**; 4–5 judged by the jury
(Marc Pàmpols, Head of Tech · Esteban Fandos, full-stack dev · Angel Baró, Projects & AI).

## Deliverables
1. **Repo + README**: how to run it and **which services/APIs are used** (mandatory to list AI APIs).
2. **Correction script**: images in → **one JSON per element** (`.claude/rules/correction-contract.md`; exact schema
   not in slides — ask RODI staff).
3. **Mobile app**: a prototype that really works (phone as camera, compute on laptop/cloud is fine).
4. **Live demo 5–10 min + 3 min Q&A**. Bring backup video/screenshots.

## Constraints / FAQ (relaxed)
- Processing time is **not** counted; only the receptionist's hands-on time matters (< 3 min). No GPU needed.
- Any AI API allowed (generative or classic CV) — just declare it in the README.
- Test photos will be **normal conditions**, like ones we can take in the room. Real tyres + a depth gauge are in
  the room → **collect our own labelled dataset** for L3 calibration.
- **Do not publish/reuse RODI data outside HackEPS.** Dataset in `data/dataset/` (L5 only: 5 cars × mp4/txt/pdf,
  details in the L5 rule). No tyre images were provided: L1–L3 data is self-collected.

## Non-negotiables (enforced by `.claude/hooks/` and `.githooks/pre-commit`)
1. RODI data and our photos stay in gitignored `data/`; never in commits, docs, tests or undeclared services.
2. Secrets only from env vars; agents never read `.env`; no key in code, logs, tests, prompts or the app.
3. Honest uncertainty: every measurement carries `confidence` + flags; never invent a value. Unusable input →
   `None` + reason → manual entry in the app.
4. All outputs are Pydantic models from `rodi/contracts.py`; the CLI never crashes on one bad element.
5. No untested behaviour: changes ship with tests; `/preflight` green before merging to `main`.

## Commands
- Setup: `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt -r requirements-dev.txt`
  then once per clone `git config core.hooksPath .githooks`
- Test `python -m pytest -q` · Lint `ruff check . && ruff format --check .` · Types `mypy rodi`
- Agent workflow: `/task <goal>` (big work) · `/audit` (weak points) · `/preflight` (merge gate) · `/eval-l3`,
  `/eval-l5` · `/experiment` · `/handoff` · `/contract-change`

## Open questions to RODI staff (answers go in DECISIONS.md)
- **Answered (D-018):** input/output format, test-set structure and zone keys are **ours to define**. We publish a
  canonical `testset/` layout (`l1/ l2/ l3/<tyre_id>/ l5/` + optional `labels.csv`) and one command
  `python -m rodi.cli all testset/ --out results/` (JSON per element + `results.csv` + `score.json`).
- Still open: L3 per zone or per-tyre average in their scoring (we output both; per zone is primary)? L5 graded
  against the `.txt` list or the curated `.pdf`? Is Spanish output expected?

## Agents
The main session orchestrates specialised subagents per `.claude/rules/agent-workflow.md` (always loaded).
Human guide: `.claude/README.md`. Priorities and milestones: `docs/PLAN.md`.
