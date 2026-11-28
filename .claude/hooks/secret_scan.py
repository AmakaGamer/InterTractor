#!/usr/bin/env python3
"""Secret and RODI-data scanner shared by the Claude Code guard hook and the git pre-commit hook.

Usage:
    python3 .claude/hooks/secret_scan.py --staged   # scan what is about to be committed (exit 1 on issues)
    python3 .claude/hooks/secret_scan.py --all      # scan every tracked file

Stdlib only. Patterns are written so that this file never matches itself.
"""

from __future__ import annotations

import fnmatch
import re
import subprocess
import sys
from pathlib import PurePosixPath

SECRET_PATTERNS: dict[str, re.Pattern[str]] = {
    "Anthropic API key": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "OpenAI-style key": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}"),
    "AWS access key id": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    "Slack token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "Private key block": re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----"),
    "Hardcoded credential": re.compile(
        r"(?i)\b(?:api[_-]?key|secret|token|password)\b\s*[:=]\s*['\"][A-Za-z0-9_\-/+=]{24,}['\"]"
    ),
}

# Paths that must never be committed (RODI data, generated output, agent scratch, secrets).
FORBIDDEN_PATH_GLOBS = (
    "data/*",
    "outputs/*",
    ".work/*",
    ".env",
    ".env.local",
    "*.pem",
    "*.key",
    "*.p12",
    "credentials*.json",
    "service-account*.json",
    "CLAUDE.local.md",
    ".claude/settings.local.json",
)
FORBIDDEN_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv"}
MAX_FILE_BYTES = 5 * 1024 * 1024


def find_secrets(text: str) -> list[str]:
    """Return the names of secret patterns found in ``text`` (never the secret itself)."""
    return [name for name, pattern in SECRET_PATTERNS.items() if pattern.search(text)]


def forbidden_path_reason(path: str) -> str | None:
    p = PurePosixPath(path)
    if p.suffix.lower() in FORBIDDEN_EXTENSIONS:
        return f"video file ({p.suffix})"
    for glob in FORBIDDEN_PATH_GLOBS:
        if fnmatch.fnmatch(path, glob) or fnmatch.fnmatch(p.name, glob):
            return f"matches forbidden path '{glob}'"
    return None


def _git(*args: str) -> str:
    # Decode as UTF-8 explicitly: on Windows the default code page cannot decode some UTF-8 bytes (e.g. "·"), the
    # reader thread fails and stdout comes back None, crashing the scan.
    result = subprocess.run(
        ["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
    )
    return result.stdout or ""


def scan_staged() -> list[str]:
    issues: list[str] = []
    for path in filter(None, _git("diff", "--cached", "--name-only", "--diff-filter=ACMR").splitlines()):
        reason = forbidden_path_reason(path)
        if reason:
            issues.append(f"{path}: {reason}")
        size = _git("cat-file", "-s", f":{path}").strip()
        if size.isdigit() and int(size) > MAX_FILE_BYTES:
            issues.append(f"{path}: larger than 5 MB ({int(size) // 1024} KB)")

    current = "?"
    for line in _git("diff", "--cached", "-U0", "--no-color").splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            for name in find_secrets(line):
                issues.append(f"{current}: possible {name} in an added line")
    return issues


def scan_all() -> list[str]:
    issues: list[str] = []
    for path in filter(None, _git("ls-files").splitlines()):
        reason = forbidden_path_reason(path)
        if reason:
            issues.append(f"{path}: tracked but {reason}")
            continue
        try:
            with open(path, encoding="utf-8", errors="ignore") as fh:
                text = fh.read(MAX_FILE_BYTES)
        except OSError:
            continue
        issues.extend(f"{path}: possible {name}" for name in find_secrets(text))
    return issues


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else "--staged"
    issues = scan_all() if mode == "--all" else scan_staged()
    if issues:
        print("Secret/data scan FAILED:", file=sys.stderr)
        for issue in issues[:30]:
            print(f"  - {issue}", file=sys.stderr)
        print("Unstage the files or remove the secret (use env vars; see .env.example).", file=sys.stderr)
        return 1
    print("Secret/data scan passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
