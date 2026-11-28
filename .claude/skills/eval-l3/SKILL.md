---
name: eval-l3
description: Run the level-3 tread-depth evaluation (leave-one-tyre-out CV against gauge labels) through the test-runner and compare with the last logged result. Use after any change in rodi/tread/ or the capture protocol.
argument-hint: "[extra eval args]"
---

# /eval-l3

1. Delegate to `test-runner`: `python eval/l3_eval.py --quiet $ARGUMENTS`. Ask it to return the metrics exactly:
   overall MAE, MAE per zone (inner/centre/outer), bias, % ≤ 0.5 mm, % ≤ 1.0 mm, % unmeasurable, the worst 5 cases
   (tyre/zone, error, flags), and the number of tyres/zones evaluated.
2. Read only the last table row of `docs/experiments/l3.md` (create the file with the header below if missing).
3. Print ≤ 12 lines: current versus previous, delta, and one sentence on the dominant error source.
   Flag in bold if MAE > 0.5 mm (full-points threshold) or if fewer than 15 tyres were evaluated (weak evidence).
4. Do not log a row here; `/experiment` logs it with a hypothesis.

Log header: `| date | id | hypothesis | change | MAE before → after | ≤0.5mm % | decision |`
