#!/usr/bin/env python3
"""PreToolUse guard for Rodi Vision (runs for the main session and every subagent).

Blocks (exit 2; the reason on stderr is shown to Claude):
  * reading or writing secret files (.env, keys, credentials)
  * writing content that contains API keys or private keys
  * shell commands that print secrets or dump the environment
  * force-adding ignored files, force-pushing, skipping git hooks, staging data/
  * commits whose staged diff contains secrets or RODI data
Asks the human (permissionDecision "ask") before editing files outside RODI_OWNED_PATHS.

Stdlib only. Fails open on internal errors so a bug here never blocks normal work.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from secret_scan import find_secrets, scan_staged  # noqa: E402

SECRET_FILE_GLOBS = (
    ".env",
    ".env.local",
    ".env.*.local",
    ".env.production",
    "*.pem",
    "*.key",
    "*.p12",
    "credentials*.json",
    "service-account*.json",
    "id_rsa*",
    "id_ed25519*",
)
SECRET_FILE_ALLOW = {".env.example", ".env.sample", ".env.template"}
ALWAYS_WRITABLE = (
    "docs/PLAN.md",  # each slot edits only its own section (team rule)
    "docs/DECISIONS.md",  # append-only (team rule)
    "docs/experiments/*",
    ".work/*",
    "CLAUDE.local.md",
)
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}

ENV_DUMP = re.compile(r"(^|[;&|(]\s*)(printenv|env|export\s+-p|set)\s*($|[;&|>)])")
SECRET_VAR = re.compile(r"\$\{?[A-Z0-9_]*(API_KEY|SECRET|TOKEN|PASSWORD)[A-Z0-9_]*\}?")
SAFE_TEST = re.compile(r"-[nz]\s+\"?\$\{?[A-Z0-9_]+\}?\"?")
PY_SECRET_READ = re.compile(r"(os\.environ|getenv)\W[^)\n]{0,60}(API_KEY|SECRET|TOKEN|PASSWORD)")


def block(message: str) -> None:
    print(f"BLOCKED by .claude/hooks/guard.py: {message}", file=sys.stderr)
    sys.exit(2)


def ask(message: str) -> None:
    decision = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": message,
        }
    }
    print(json.dumps(decision))
    sys.exit(0)


def is_secret_file(path: str) -> bool:
    name = Path(path).name
    if name in SECRET_FILE_ALLOW:
        return False
    return any(fnmatch.fnmatch(name, glob) for glob in SECRET_FILE_GLOBS)


HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?\n\s*\2\s*(?=\n|$)", re.S)
SEGMENT_SPLIT = re.compile(r"\n|;|&&|\|\||\|")


def strip_heredocs(command: str) -> str:
    """Remove heredoc bodies: they are data being written, not commands being run."""
    return HEREDOC.sub("<<HEREDOC", command)


def git_segments(command: str) -> list[str]:
    segments = (seg.strip() for seg in SEGMENT_SPLIT.split(command))
    return [seg.lower() for seg in segments if re.match(r"^(sudo\s+)?git\s", seg)]


def check_bash(full_command: str) -> None:
    found = find_secrets(full_command)
    if found:
        block(f"command contains what looks like a secret ({', '.join(found)}). Keys live only in .env.")

    command = strip_heredocs(full_command)
    try:
        tokens = shlex.split(command, posix=True)
    except ValueError:
        tokens = command.split()

    for token in tokens:
        if is_secret_file(token.strip("'\";,()")):
            block(
                f"command references a secret file ('{token}'). Agents never read or copy secret files; "
                "ask the human to do it. Edit .gitignore with the Edit tool instead of shell redirects."
            )

    if ENV_DUMP.search(command):
        block("dumping the environment can leak API keys. Check one variable with: "
              "python3 -c \"import os; print(bool(os.getenv('ANTHROPIC_API_KEY')))\"")
    if SECRET_VAR.search(SAFE_TEST.sub("", command)):
        block("command expands a secret variable. Use `[ -n \"$VAR\" ]` or bool(os.getenv(...)) to test presence.")
    for match in PY_SECRET_READ.finditer(command):
        if "bool(" not in command[max(0, match.start() - 8) : match.start()]:
            block("command reads a secret from the environment. Wrap it in bool(...) to test presence only.")

    for seg in git_segments(command):
        if re.search(r"\s--no-verify\b", seg):
            block("--no-verify skips the secret/data pre-commit hook.")
        if re.match(r"^(sudo\s+)?git\s+add\b", seg):
            if re.search(r"\s(-f|--force)\b", seg):
                block("git add --force would stage gitignored files (RODI data, secrets).")
            if re.search(r"\s(\./)?(data|outputs|\.work)(/|\s|$)", seg):
                block("data/, outputs/ and .work/ are never committed.")
        if re.match(r"^(sudo\s+)?git\s+push\b", seg) and re.search(r"\s(-f|--force|--force-with-lease)\b", seg):
            block("force-push is not allowed on this team repo; ask the human.")
        if re.match(r"^(sudo\s+)?git\s+commit\b", seg):
            issues = scan_staged()
            if issues:
                block("staged changes failed the secret/data scan:\n  - " + "\n  - ".join(issues[:15]))


def check_write(tool: str, tool_input: dict, project_dir: Path) -> None:
    path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    if path and is_secret_file(path):
        block(f"writing to secret file '{Path(path).name}' is not allowed; ask the human to edit it.")

    parts: list[str] = [str(tool_input.get(key, "")) for key in ("content", "new_string", "new_source")]
    parts.extend(str(edit.get("new_string", "")) for edit in tool_input.get("edits", []) or [])
    found = find_secrets("\n".join(parts))
    if found:
        block(f"content looks like it contains a secret ({', '.join(found)}). Read keys from env vars only.")

    owned = os.environ.get("RODI_OWNED_PATHS", "").strip()
    if not owned or not path:
        return
    try:
        rel = Path(path).resolve().relative_to(project_dir.resolve()).as_posix()
    except ValueError:
        return  # outside the repo (scratch dirs): not an ownership question
    globs = [g.strip() for g in owned.split(",") if g.strip()] + list(ALWAYS_WRITABLE)
    if not any(fnmatch.fnmatch(rel, g) for g in globs):
        owner = os.environ.get("RODI_OWNER", "?")
        ask(
            f"'{rel}' is outside owner {owner}'s paths. Prefer /contract-change; "
            "approve only if the owner agreed to this edit."
        )


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        sys.exit(0)
    tool = payload.get("tool_name", "")
    tool_input = payload.get("tool_input", {}) or {}
    project_dir = Path(os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or ".")

    if tool == "Read" and is_secret_file(str(tool_input.get("file_path", ""))):
        block("secret files are never read by agents. Use .env.example to learn variable names.")
    elif tool == "Bash":
        check_bash(str(tool_input.get("command", "")))
    elif tool in EDIT_TOOLS:
        check_write(tool, tool_input, project_dir)
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:  # fail open: never break the session because of a guard bug
        print(f"guard.py internal error (allowed): {exc}", file=sys.stderr)
        sys.exit(0)
