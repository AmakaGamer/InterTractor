# Claude Code setup for Rodi Vision (read once, 5 min)

Three people, three Claude sessions, one quality bar. This folder makes every session behave like the same
professional team. The main session orchestrates specialised subagents, hooks enforce the safety rules, and the
specs load only when they are needed so each session spends fewer tokens.

## 1. One-time setup per person (2 min)
```bash
cp .claude/templates/CLAUDE.local.<A|B|C>.md CLAUDE.local.md                  # who you are (gitignored)
cp .claude/templates/settings.local.<A|B|C>.json .claude/settings.local.json  # your slot + owned paths (gitignored)
git config core.hooksPath .githooks                                           # pre-commit secret/data scan
cp .env.example .env    # then fill in your keys yourself; agents are blocked from reading .env
```
Then restart Claude Code. The first line of every session should read `[rodi] branch=… slot=<you>`.
In `/mcp`, disable the connectors you don't need for this repo (mail, calendar, music…). Their tool lists cost
context in every session.

## 2. How a task flows
```
you ──► main session (orchestrator, Opus) ── triage S / M / L / X
           │
           ├─ S: does it itself, runs the narrowest test
           ├─ M: implementer ─► test-runner ─► reviewer(sonnet)
           ├─ L: /task  = expert-or-planner ─► implementer × steps (parallel when files are disjoint)
           │                ─► test-engineer ∥ security-auditor ─► test-runner ─► reviewer(opus) ─► fix loop ≤ 2
           │                ─► debugger if still failing ─► close: plan, PLAN.md tick, DECISIONS if needed
           └─ X: touches contracts/another slot ─► /contract-change (DECISIONS entry + heads-up), human decides
```
Every subagent returns the same ≤ 25-line report (STATUS / SUMMARY / CHANGED / TESTS / UNCERTAINTY / NEXT), so the
orchestrator's context stays small however much work happens.

## 3. The roster (model chosen by difficulty)
| Opus (judgment) | Sonnet (craft) | Haiku (mechanical, cheap) |
|---|---|---|
| `planner`, `reviewer`, `debugger`, `tread-depth-expert` (L3), `damage-detection-expert` (L5) | `implementer`, `test-engineer`, `security-auditor`, `perf-optimizer`, `tyre-domain-expert` (L1/L2), `llm-integration-expert`, `frontend-ux-expert` | `scout`, `test-runner`, `dataset-curator`, `docs-writer` |

Definitions: `.claude/agents/*.md`. Talk to one directly: "use the tread-depth-expert to …".

## 4. Commands
| Command | Use it when |
|---|---|
| `/task <goal>` | Any non-trivial feature or algorithm (the full pipeline) |
| `/audit [paths] [--perf]` | Before merging, or "find the weak points" |
| `/preflight` | Merge gate and pre-demo check (tests, lint, types, CLI smoke, secrets, data) |
| `/eval-l3`, `/eval-l5` | After touching tread / damage code or prompts |
| `/experiment <level> <hypothesis>` | Tuning methods, thresholds, prompts: one change, measured, logged |
| `/handoff` | Before `/clear`, switching task, or passing work to a teammate |
| `/contract-change <what>` | You need something in `rodi/contracts.py` or another slot's files |

## 5. Guardrails (hooks in `.claude/hooks/`, configured in `settings.json`)
- **guard.py** (before every Read/Edit/Write/Bash, in every subagent too) blocks: reading or writing `.env`/keys,
  writing content that looks like an API key, echoing secret env vars, `git add -f`, staging `data/`, force-push,
  `--no-verify`, and commits whose staged diff has secrets/RODI data/videos/files > 5 MB. It **asks you** before an
  edit outside your slot's `RODI_OWNED_PATHS`.
- **format_python.py** (after every edit) runs `ruff format` + `ruff check --fix` on the touched file and feeds
  only the leftover errors back to Claude.
- **session_context.py** (session start) injects your branch, slot, handoff note, your PLAN.md open tasks and the
  DECISIONS index, so Claude doesn't re-read the docs every session.
- **`.githooks/pre-commit`** runs the same secret/data scan for commits made outside Claude.
- `settings.json` also denies reading videos, caches, `outputs/` and `.venv/`, and asks before `git push`,
  `curl`/`wget`, `rm -rf` and `pip install`.

## 6. Token economy (why the setup is shaped like this)
- `CLAUDE.md` holds only what every session needs. The level specs are **path-scoped rules**
  (`.claude/rules/level-*.md`) that load only when that level's files are touched.
- Noisy output (tests, mypy, evals) runs inside `test-runner` (Haiku) and comes back as a few lines.
  `BASH_MAX_OUTPUT_LENGTH` caps the rest.
- Lookups go to `scout` (Haiku) instead of the orchestrator reading files.
- Briefs pass **paths, not contents**. Plans and handoffs live in `.work/`, so `/clear` is cheap and nothing is lost.
- One task per session: `/handoff` → `/clear`. Use `/compact <focus>` mid-task if needed.
- Cheaper but slower? Put `"model": "sonnet"` in your `.claude/settings.local.json` for the main session. The
  subagents keep their own models.

## 7. Where things live
| What | Where | Shared? |
|---|---|---|
| Team plan, ownership, scores | `docs/PLAN.md` (edit only your section) | yes |
| Decisions | `docs/DECISIONS.md` (append-only) | yes |
| Accuracy logs | `docs/experiments/l<N>.md` | yes |
| Task plans, handoffs, prototypes | `.work/` | no (gitignored) |
| Your identity and owned paths | `CLAUDE.local.md`, `.claude/settings.local.json` | no |

Changing this setup: it's a shared file. Make a small separate commit, announce it, and add a DECISIONS entry if it
changes how people work.
