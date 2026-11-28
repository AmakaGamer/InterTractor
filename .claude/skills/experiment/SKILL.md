---
name: experiment
description: Hypothesis-driven accuracy experiment for L2/L3/L5 - one change, measured against the logged baseline with the right eval and cross-validation, kept or reverted, and logged in docs/experiments/. Use for any tuning of methods, thresholds, prompts or preprocessing.
argument-hint: <level> <hypothesis>
---

# /experiment

Input: $ARGUMENTS (for example `l3 grazing-light shadow length reduces centre-zone bias`).

1. **Frame** (≤ 5 lines): hypothesis, the single change, metric to move, success threshold, cost (API calls).
   More than one change at a time → split it into separate experiments.
2. **Baseline**: last row of `docs/experiments/l<N>.md`. If there is none, run the eval first (`/eval-l3`,
   `/eval-l5`) and log it as `baseline`.
3. **Implement behind a parameter/flag** (default unchanged) via `implementer`; throwaway prototypes go in
   `.work/l<N>/`. For method design questions, consult the level expert first.
4. **Measure** with the eval through `test-runner`. Rules: L3 leave-one-tyre-out CV; L5 report the held-out car
   separately; never tune on what you evaluate on.
5. **Decide**: keep only if the metric improves beyond noise (for L3: ≥ 0.05 mm MAE, or fewer large errors without a
   higher MAE) and nothing else regresses. Keep → make it the default and add a test; else → revert the default.
6. **Log** one row in `docs/experiments/l<N>.md`: date, id (`l3-007`), hypothesis, change, before → after,
   decision. Add 1–3 lines of insight below the table if the result was surprising.
