# Experiment logs (accuracy work)

One file per level, append-only, one row per experiment (`/experiment` writes them, `/eval-l3` and `/eval-l5` read
the last row). Numbers here feed the Scores table in `docs/PLAN.md` and the presentation slides.

| File | Owner | Metric |
|---|---|---|
| `l1.md` | A | whole-code and field accuracy on the 40-code held-out set |
| `l2.md` | A | field accuracy on our labelled sidewall photos |
| `l3.md` | B | leave-one-tyre-out MAE per zone, % ≤ 0.5 mm, % ≤ 1 mm |
| `l5.md` | A | precision / recall / F1 vs the RODI txts, held-out car F1, calls per car |

Row format: `| date | id | hypothesis | change | before → after | key secondary metric | decision |`
No RODI images or plates here; numbers and short notes only.
