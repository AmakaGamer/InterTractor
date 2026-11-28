#!/usr/bin/env python3
"""PostToolUse hook: format and lint-fix the Python file Claude just edited.

Silent when clean (no tokens spent). If ruff finds issues it cannot fix, prints at most 15 lines to stderr
and exits 2 so Claude sees them and fixes them in the same turn. Skips silently when ruff is not installed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def find_ruff(project_dir: Path) -> str | None:
    venv_ruff = project_dir / ".venv" / "bin" / "ruff"
    if venv_ruff.exists():
        return str(venv_ruff)
    return shutil.which("ruff")


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    tool_input = payload.get("tool_input", {}) or {}
    path = Path(str(tool_input.get("file_path", "")))
    if path.suffix != ".py" or not path.exists():
        return 0

    project_dir = Path(os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or ".")
    ruff = find_ruff(project_dir)
    if ruff is None:
        return 0

    subprocess.run([ruff, "format", "--quiet", str(path)], capture_output=True, check=False, cwd=project_dir)
    check = subprocess.run(
        [ruff, "check", "--fix", "--quiet", "--output-format=concise", str(path)],
        capture_output=True,
        text=True,
        check=False,
        cwd=project_dir,
    )
    if check.returncode != 0 and check.stdout.strip():
        lines = check.stdout.strip().splitlines()
        print(f"ruff found {len(lines)} issue(s) it could not auto-fix in {path.name}:", file=sys.stderr)
        print("\n".join(lines[:15]), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
