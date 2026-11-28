---
name: audit
description: Parallel quality audit of the current branch - reviewer (bugs, robustness, uncertainty) + security-auditor, optionally perf-optimizer - consolidated into one ranked list. Use before merging to main or when asked to find weak points.
argument-hint: "[paths] [--perf]"
---

# /audit

Scope: $ARGUMENTS (default: everything changed versus `main`).

1. Get the scope cheaply: `git diff --stat main...HEAD` (plus uncommitted: `git status -s`). If empty, say so and stop.
2. In **one message**, launch in parallel:
   - `reviewer`: "Review `git diff main...HEAD -- <paths>`; full checklist; ≤ 10 findings."
   - `security-auditor`: "Audit the same diff plus repo-wide secret/data checks."
   - `perf-optimizer` only if `--perf` was given: "Profile the changed hot paths; propose, don't edit."
3. Merge the results: dedupe overlapping findings, rank `high` → `low`, keep path:line and the one-line fix.
4. Output ≤ 25 lines:
```
VERDICT: ship | fix-then-ship | rework
1. [high] path:line — issue → fix   (source: reviewer)
...
```
5. Ask which findings to fix; fixes then go through `implementer` (tier M) or `/task` (tier L).
