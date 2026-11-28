# Local identity (copy to ./CLAUDE.local.md: gitignored, never committed)

I am **slot A: tyre data (L1, L2) + contracts/CLI + 360° damage engine (L5)** on team InterTractor.
- My paths: `rodi/contracts.py` (shared interface, D-004), `rodi/cli.py`, `rodi/llm.py`, `rodi/tyre/`, `rodi/damage/`,
  `eval/l1l2_*`, `eval/l5_*`, `tests/{tyre,damage}/`, CLI/contract tests, `data/own/sidewall/`.
- Contract changes: `/contract-change` → new D-NNN in docs/DECISIONS.md + heads-up to the team, separate commit.
- My planners: `tyre-domain-expert` (L1/L2), `damage-detection-expert` (L5), `llm-integration-expert` (llm.py, prompts).
- My accuracy loops: `/experiment l2 …`, `/experiment l5 …` → `/eval-l5`.
- Update only "Workstream A" in docs/PLAN.md. Branch prefix `a/`. Rebase daily: `git pull --rebase origin main`.
