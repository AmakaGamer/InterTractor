#!/usr/bin/env python3
"""SessionStart hook: inject a compact team-status brief so Claude never re-reads big docs just to orient itself.

Prints (<= ~25 lines): branch and slot, a pending handoff note, the agent's own in-progress task plans, the slot's
workstream section from docs/PLAN.md (status + open tasks only) and a one-line-per-entry index of docs/DECISIONS.md.
Stdout becomes session context. Never fails the session.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

SLOT_HEADINGS = {"A": "Workstream A", "B": "Workstream B", "C": "Workstream C"}


def plan_section(plan: str, slot: str) -> list[str]:
    heading = SLOT_HEADINGS.get(slot)
    if not heading:
        return []
    match = re.search(rf"^## {re.escape(heading)}.*?(?=^## |^---|\Z)", plan, flags=re.M | re.S)
    if not match:
        return []
    lines = match.group(0).strip().splitlines()
    keep = [lines[0]] + [ln for ln in lines[1:] if ln.startswith("**Status") or ln.startswith("- [ ]")]
    return keep[:12]


def decision_index(text: str) -> list[str]:
    entries = re.findall(r"^## (D-\d{3}) · (.+)$", text, flags=re.M)
    status = re.findall(r"^## D-\d{3}.*?\n(?:.*\n)*?- \*\*Status:\*\* (.+)$", text, flags=re.M)
    out = []
    for i, (num, title) in enumerate(entries):
        st = status[i].strip() if i < len(status) else "?"
        out.append(f"{num} {title} [{st}]")
    return out


def main() -> None:
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or ".")
    branch = subprocess.run(
        ["git", "branch", "--show-current"], capture_output=True, text=True, cwd=root, check=False
    ).stdout.strip() or "detached"
    slot = (os.environ.get("RODI_OWNER") or "").upper()

    out = [f"[rodi] branch={branch} slot={slot or 'UNKNOWN -> ask the user once (A/B/C), see .claude/README.md'}"]

    handoff = root / ".work" / "handoff" / f"{branch.replace('/', '_')}.md"
    if handoff.exists():
        out.append(f"[rodi] handoff note: {handoff.relative_to(root)} (read it if continuing earlier work)")

    plans_dir = root / ".work" / "plans"
    if plans_dir.is_dir():
        active = [
            p.name
            for p in sorted(plans_dir.glob("*.md"))
            if "status: in-progress" in p.read_text(encoding="utf-8", errors="ignore")[:400]
        ]
        if active:
            out.append(f"[rodi] task plans in progress: {', '.join(active[:5])}")

    plan_md = root / "docs" / "PLAN.md"
    if plan_md.exists() and slot:
        section = plan_section(plan_md.read_text(encoding="utf-8", errors="ignore"), slot)
        if section:
            out.append("[rodi] your PLAN.md section (open items):")
            out.extend(f"  {line}" for line in section)

    decisions_md = root / "docs" / "DECISIONS.md"
    if decisions_md.exists():
        index = decision_index(decisions_md.read_text(encoding="utf-8", errors="ignore"))
        if index:
            out.append("[rodi] decisions (read the full entry only when relevant): " + " | ".join(index))

    print("\n".join(out))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # never break session start
        pass
