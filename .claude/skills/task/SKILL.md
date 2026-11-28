---
name: task
description: Orchestrated multi-agent delivery for a tier-L task (new feature, algorithm, multi-file or accuracy/security-critical change) - plan, implement, harden, verify, review, close. Use whenever a request is bigger than a small fix.
argument-hint: <what to build or change>
---

# /task: orchestrated delivery

Task: $ARGUMENTS

You are the orchestrator (`.claude/rules/agent-workflow.md`). Keep your own context small: paths, verdicts, counts.

## 0. Frame (you, ≤ 10 lines of output)
- Confirm the tier. If it is really S or M, say so and use the lighter pipeline.
- Owner and paths from `CLAUDE.local.md`. Out of scope or touches `contracts.py`/`llm.py` without being A →
  `/contract-change` and stop.
- Glob `.work/plans/*` for an existing plan on this topic → resume it instead of re-planning.
- Pick the planner: L1/L2 → `tyre-domain-expert` · L3 → `tread-depth-expert` · L5 → `damage-detection-expert` ·
  LLM client/prompts → `llm-integration-expert` · UI/report → `frontend-ux-expert` · otherwise → `planner`.

## 1. Plan
Brief the planner: goal, constraints, owner, relevant paths, "write `.work/plans/<owner>-<slug>.md`". Read only the
plan's Steps table and Risks. If the plan has > 6 steps, a `CONTRACT CHANGE`, a new dependency or a paid-API-heavy
design, show the human a ≤ 6-line summary and wait for approval. Set `status: in-progress`.

## 2. Implement (per step, in dependency order)
One `implementer` per step. Steps with disjoint files and no dependency run in parallel (several Agent calls in
one message). Brief template:
```
Goal: <step text>  Plan: .work/plans/<file>.md step <id>
Files: <paths>     Owner: <A|B|C> (stay inside these paths)
Acceptance: <commands → expected>
Report ≤ 25 lines in the standard format.
```
`partial`/`blocked` → one retry with the error excerpt → `debugger` → stop and ask the human.

## 3. Harden (parallel, one message)
- `test-engineer` on the new public interfaces (degraded inputs, boundaries, failure paths).
- `security-auditor` if the change touches config/env, uploads, API, `app/`, `llm.py`, git hooks or dependencies.

## 4. Verify
`test-runner`: `python -m pytest -q`, `ruff check .`, `mypy rodi`, the plan's acceptance commands, and
`/eval-l3` or `/eval-l5` when accuracy is involved.

## 5. Review
`reviewer` on `git diff main...HEAD -- <touched paths>` (opus; `model: "sonnet"` only if the diff is < 80 lines and
not L3/L5/security). Fix `high` and `medium` findings via `implementer` (≤ 2 loops each); log `low` ones in the plan.
Re-run step 4 after fixes.

## 6. Close
- Plan (`.work/plans/`): `status: done` + a 3-line outcome (what, numbers, open risks).
- Team state: tick the task / update the Status line in **your own** section of `docs/PLAN.md`; append a `D-NNN` to
  `docs/DECISIONS.md` for any cross-team or hard-to-undo choice made; accuracy work → row in `docs/experiments/`.
- Tell the human: what was built, test/eval numbers, open risks, a suggested Conventional Commit message.
  Do not commit or push unless asked.
