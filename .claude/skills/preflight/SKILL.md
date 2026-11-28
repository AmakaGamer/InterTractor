---
name: preflight
description: Merge gate - runs tests, lint, types, the correction-script smoke test and the secret/data scan through the test-runner, and prints a PASS/FAIL table. Use before merging to main, before the demo, and at the end of /task.
---

# /preflight

Delegate to `test-runner` with exactly these commands (skip a line if its target does not exist yet and mark it SKIP):

1. `python -m pytest -q`
2. `ruff check . && ruff format --check .`
3. `mypy rodi`
4. `python -m rodi.cli 1 tests/fixtures/cli/l1/*` (and levels 2, 3 on `tests/fixtures/cli/l2/*`, `l3/*` if present)
   then check that every output JSON parses and has
   `schema_version`, `status`, `element_id`.
5. `python3 .claude/hooks/secret_scan.py --all`
6. `git status --porcelain | grep -E '^(\?\?|A ).*(data/|outputs/|\.env$|\.mp4$)' || true` → must be empty.

Then print only:
```
PREFLIGHT  tests ✅ | lint ✅ | types ❌ (3) | cli ✅ | secrets ✅ | data ✅
BLOCKERS: path:line — message (max 8)
```
FAIL on any ❌. Do not fix anything here; propose the next step (tier S yourself, otherwise `implementer`).
