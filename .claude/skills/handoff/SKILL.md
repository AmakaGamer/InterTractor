---
name: handoff
description: Save the current task state to a short handoff note so the session can be cleared (/clear) and resumed cheaply later or by a teammate. Use when switching tasks, before /clear, or when context is above ~60%.
---

# /handoff

Write `.work/handoff/<branch with / replaced by _>.md` (overwrite), ≤ 40 lines, from what you already know (don't
re-read files to write it):

```markdown
# Handoff — <branch> — <date time>
## Goal
## Done (with verification: command → result)
## In progress (file:line, what is half-done)
## Next steps (ordered, each one actionable)
## Decisions made (and why, one line each)
## Open questions / risks
## Key files
## Resume with
<the exact first prompt to paste after /clear>
```

Then tell the user: "Handoff saved to <path>. Run `/clear`; the SessionStart hook will point the next session at
this note." Also update the plan file's status/notes if a plan is active.
