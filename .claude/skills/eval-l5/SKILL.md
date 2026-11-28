---
name: eval-l5
description: Run the level-5 damage-detection evaluation against the RODI ground truth (zone + timestamp matching) through the test-runner and compare with the last logged result. Use after any change in rodi/damage/ or its prompts.
argument-hint: "[--car <name>] [extra eval args]"
---

# /eval-l5

1. If `data/dataset/ground_truth.json` is missing, delegate its creation to `dataset-curator` first.
2. Delegate to `test-runner`: `python eval/l5_eval.py --quiet $ARGUMENTS`. Return exactly: precision, recall, F1
   overall and per car, the same for high-confidence ground truth only (`Alta`/`Media-alta`), the share of
   `Pendiente de verificar`, the LLM calls and image tokens used, and the 5 most damaging errors (FP/FN with car,
   zone, time).
3. Read only the last row of `docs/experiments/l5.md` (create with the header below if missing).
4. Print ≤ 12 lines: current versus previous, delta, the dominant error class (reflection, wrong zone, missed chip,
   duplicate, …). Warn if a change improved the tuning cars but not the held-out car.

Log header: `| date | id | hypothesis | change | P/R/F1 before → after | held-out F1 | calls/car | decision |`
