---
name: contract-change
description: Propose (or, as the owner, apply) a change to a shared contract or another slot's files - rodi/contracts.py, rodi/llm.py, the CLI JSON, the API, requirements, a settled DECISIONS entry - without breaking teammates. Follows D-004 (DECISIONS entry + heads-up). Use whenever work needs something outside your ownership.
argument-hint: <what needs to change and why>
---

# /contract-change

Request: $ARGUMENTS

1. **Impact** via `scout`: every usage of the affected symbols/fields (path:line), grouped by owner slot
   (ownership table in `docs/PLAN.md`).
2. **Draft a decision entry** using the template at the top of `docs/DECISIONS.md` (next free `D-NNN`; read only
   the template and the last entry number). Include: current → proposed (exact fields/types/signatures),
   why, alternatives, impact per slot, compatibility (prefer **additive optional fields**; a breaking change bumps
   `schema_version` and lists the migrations), the tests to add. If it supersedes an entry, say "Supersedes D-00X".
3. **If you are not the owner**: show the draft to the user and stop. Give them a one-line heads-up message for the
   team chat. Meanwhile, keep working against a local adapter or stub inside your own paths.
4. **If you are the owner** and the user approves: append the entry (never edit old entries; only flip the old
   entry's Status line to "superseded by D-NNN"), implement via `implementer` with contract tests for old and new
   payloads, run `/preflight`, and remind the user to announce it so teammates rebase (`git pull --rebase origin main`).
   Commit the contract change separately from feature work.
