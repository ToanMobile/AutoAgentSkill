from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

_PROTECTED_BRANCH_RE = re.compile(r"^(main|master|release/.*)$")
_WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
_GIT_FORCE_RE = re.compile(r"\bgit\b[^\n;|&]*(\s--force\b|\s-f\b|\s--no-verify\b|\spush\s+\S+\s+(main|master)\b)")


def _find_git_branch(start: Path) -> str | None:
    cur = start
    while not cur.exists() and cur != cur.parent:
        cur = cur.parent
    if cur.is_file():
        cur = cur.parent
    while True:
        dot_git = cur / ".git"
        if dot_git.is_dir():
            gitdir = dot_git
            break
        if dot_git.is_file():
            txt = dot_git.read_text(encoding="utf-8", errors="replace").strip()
            if txt.startswith("gitdir:"):
                raw = txt.split(":", 1)[1].strip()
                gitdir = (dot_git.parent / raw).resolve()
                break
        if cur == cur.parent:
            return None
        cur = cur.parent
    head_file = gitdir / "HEAD"
    if not head_file.is_file():
        return None
    head = head_file.read_text(encoding="utf-8", errors="replace").strip()
    if head.startswith("ref: refs/heads/"):
        return head[len("ref: refs/heads/"):]
    return None


def evaluate_event(event: dict[str, Any]) -> tuple[bool, str]:
    tool = str(event.get("tool_name", ""))
    inp = event.get("tool_input") or {}
    cwd = Path(str(event.get("cwd") or os.getcwd())).resolve()
    if tool in _WRITE_TOOLS:
        if os.environ.get("AAS_ALLOW_INPLACE") == "1":
            return True, ""
        raw_path = str(inp.get("file_path") or inp.get("path") or inp.get("notebook_path") or "")
        target = (cwd / raw_path).resolve(strict=False) if raw_path else cwd
        tmp_prefix = os.path.realpath("/tmp") + "/aas-"
        if str(target).startswith(tmp_prefix):
            return True, ""
        branch = _find_git_branch(target.parent if raw_path else cwd)
        if branch and _PROTECTED_BRANCH_RE.match(branch):
            return False, f"Blocked write on protected branch '{branch}'; use `aas wt new <slug>` first."
    if tool == "Bash":
        cmd = str(inp.get("command") or "")
        if _GIT_FORCE_RE.search(cmd):
            return False, "Blocked dangerous git flag (--force/-f/--no-verify/push main)."
    return True, ""


def hook_cli(_argv: list[str] | None = None) -> int:
    raw = sys.stdin.read()
    if not raw.strip():
        return 0
    try:
        event = json.loads(raw)
    except json.JSONDecodeError:
        return 0
    ok, reason = evaluate_event(event if isinstance(event, dict) else {})
    if not ok:
        print(json.dumps({"decision": "block", "reason": reason}))
        return 2
    return 0
