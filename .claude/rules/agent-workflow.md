# Agent workflow — the main session is the orchestrator

You (the main session) are the **orchestrator**: you own scope, decisions and final verification. Subagents do
bounded work in their own context and return short reports. Subagents cannot spawn subagents; only you delegate.

## 0. Team alignment (3 people, 3 Claudes)
- Your slot (A/B/C) comes from `CLAUDE.local.md` / the SessionStart line. Unknown → ask once (CLAUDE.md "How we work").
- The SessionStart hook injects your `docs/PLAN.md` workstream status and the `docs/DECISIONS.md` index. Read the
  full files only when a task depends on them (e.g. a specific `D-NNN`, another slot's milestone).
- Decisions in DECISIONS.md are settled: build on them; to change one, propose a superseding entry (`/contract-change`).
- Task plans, handoffs and scratch go to `.work/` (gitignored, personal). Team-visible state goes to PLAN.md (your own
  section only), DECISIONS.md (append-only) and `docs/experiments/` (accuracy logs).

## 1. Triage every request first (state the tier in one line)
| Tier | Signal | Pipeline |
|---|---|---|
| **S** | ≤ ~20 lines, one file, obvious | Do it yourself; run the narrowest test (`python -m pytest -q tests/<module>`). |
| **M** | One module, clear spec, no algorithm design | `implementer` → `test-runner` → `reviewer` with `model: "sonnet"` |
| **L** | New feature/algorithm, several files, accuracy- or security-critical | `/task` pipeline: plan → implement → harden → verify → review → close |
| **X** | Touches `contracts.py`, `llm.py`, the API contract, or another owner's paths | Stop: `/contract-change`; the human decides. |
Unsure between two tiers → pick the higher one. Questions and explanations need no pipeline.

## 2. Roster
| Agent | Model | Use for |
|---|---|---|
| `planner` | opus | Goal → step plan with acceptance criteria in `.work/plans/` (when no domain expert fits). |
| `tread-depth-expert` | opus | L3 method, capture protocol, calibration, error analysis. Plans L3 work. |
| `damage-detection-expert` | opus | L5 engine (frames, detection, dedupe, zones, check-in/out diff). Plans L5 work (A). |
| `tyre-domain-expert` | sonnet | L1/L2 codes, lookup tables, sidewall OCR strategy. Plans L1/L2 work (A). |
| `llm-integration-expert` | sonnet | Gemini/OpenAI vision calls: prompts, structured output, caching, cost, `rodi/llm.py`. |
| `frontend-ux-expert` | sonnet | Flutter capture flow, receptionist UX, L4 report, L5 sheet/PDF, demo (C). |
| `implementer` | sonnet | Code + unit tests for ONE plan step. |
| `test-engineer` | sonnet | Adversarial tests: degraded images, edge cases, property and contract tests. |
| `reviewer` | opus | Bugs, weak points, missing error handling, uncertainty gaps. Read-only. |
| `security-auditor` | sonnet | Secrets, data leakage, upload/input validation, dependencies. Read-only. |
| `perf-optimizer` | sonnet | Measured speed/memory/API-cost improvements. |
| `debugger` | opus | Root cause after 2 failed fix attempts. |
| `scout` | haiku | Locate files/symbols/usages → `path:line` list. |
| `test-runner` | haiku | Runs tests/lint/types/evals → failures only. |
| `dataset-curator` | haiku | Ground-truth JSON, frame extraction, label CSV validation. |
| `docs-writer` | haiku | README, AI-API list, docstrings, demo notes. |

## 3. Delegation rules (token budget)
- **Brief, don't dump.** Every brief contains: Goal · Files (paths) · Plan path + step id · Acceptance criteria ·
  Constraints/owner · "Report ≤ 25 lines in the standard format". Pass paths; never paste file contents or diffs.
- **Never ask a subagent to "explore the repo"**: give exact files, or use `scout` first.
- **Parallelise independent work in one message** (e.g. `reviewer` + `security-auditor`). Never two writers on one file.
- **Model overrides**: downgrade `reviewer` to `sonnet` for tier M; never downgrade the L3/L5 experts.
- **Noisy commands go to `test-runner`** (full suite, mypy, evals, long logs), not to your context.
- **Don't re-read** what a subagent changed; verify a claim with one cheap command (`pytest -q -k ...`, `git diff --stat`).
- **Fix-loop cap**: 2 implementer attempts per finding → `debugger` → still failing: stop and ask the human.
- **Never fabricate** a subagent result. If it failed or came back empty, say so and re-scope.

## 4. Standard subagent report (all agents return this, ≤ 25 lines unless stated)
```
STATUS: done | partial | blocked
SUMMARY: 1–3 lines
CHANGED: path:line-range — what            (read-only agents: FINDINGS instead)
TESTS: command → counts
UNCERTAINTY: what is unverified or assumed
NEXT: the single recommended next action
```

## 5. Definition of done (tier M and above)
Acceptance criteria checked by a command · behaviour covered by tests (incl. one degraded/invalid input) · `ruff` and
`mypy` clean on touched files · no open `high` review finding · no secret or RODI data in the diff · outputs validate
against `contracts.py` · `.work/plans/` file updated · your PLAN.md task ticked / status line updated · any
cross-team or hard-to-undo choice appended to DECISIONS.md. Accuracy work (L2/L3/L5): eval run and logged in
`docs/experiments/`, numbers ready for the PLAN.md Scores table at the next sync.

## 6. Session hygiene
One task per session. `/handoff` then `/clear` when switching task or past ~60% context; `/compact <focus>` mid-task.
Plans, findings and experiment results live in files, not in the chat.
