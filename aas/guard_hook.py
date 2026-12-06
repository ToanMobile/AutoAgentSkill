from __future__ import annotations
import json, os, re, shlex, sys
from pathlib import Path
from typing import Any
_PROTECTED_BRANCH_RE = re.compile(r"^(main|master|release/.*)$")
_WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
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
                gitdir = (dot_git.parent / txt.split(":", 1)[1].strip()).resolve()
                break
        if cur == cur.parent:
            return None
        cur = cur.parent
    head_file = gitdir / "HEAD"
    if not head_file.is_file():
        return None
    head = head_file.read_text(encoding="utf-8", errors="replace").strip()
    return head[len("ref: refs/heads/"):] if head.startswith("ref: refs/heads/") else None
def _dangerous_git_cmd(cmd: str) -> bool:
    for seg in re.split(r"&&|\|\||\n|[|;&]", cmd.replace("\\\n", " ")):
        try:
            toks = shlex.split(seg)
        except ValueError:
            toks = seg.split()
        i = 0
        while i < len(toks) and (Path(toks[i]).name == "env" or "=" in toks[i] or toks[i].startswith("-")):
            i += 1
        if i >= len(toks) or Path(toks[i]).name != "git":
            continue
        rest, j = toks[i + 1:], 0
        while j < len(rest) and rest[j].startswith("-"):
            j += 2 if rest[j] in ("-C", "-c", "--git-dir", "--work-tree") else 1
        if j >= len(rest):
            continue
        sub, args = rest[j], rest[j + 1:]
        shorts = {ch for a in args if a.startswith("-") and not a.startswith("--") for ch in a[1:]}
        if "--no-verify" in args or (sub in ("commit", "merge", "cherry-pick") and "n" in shorts):
            return True
        if sub == "reset" and "--hard" in args:
            return True
        if sub in ("push", "branch", "checkout", "switch", "clean") and (
            "--force" in args or "f" in shorts or any(a.startswith("--force-with-lease") for a in args)
        ):
            return True
        if sub == "push":
            for arg in args:
                if not arg.startswith("-"):
                    target = arg.split(":")[-1].lstrip("+").removeprefix("refs/heads/")
                    if _PROTECTED_BRANCH_RE.match(target):
                        return True
    return False
def evaluate_event(event: dict[str, Any]) -> tuple[bool, str]:
    tool, inp = str(event.get("tool_name", "")), event.get("tool_input") or {}
    cwd = Path(str(event.get("cwd") or os.getcwd())).resolve()
    if tool in _WRITE_TOOLS:
        if os.environ.get("AAS_ALLOW_INPLACE") == "1":
            return True, ""
        raw_path = str(inp.get("file_path") or inp.get("path") or inp.get("notebook_path") or "")
        target = (cwd / raw_path).resolve(strict=False) if raw_path else cwd
        if str(target).startswith(os.path.realpath("/tmp") + "/aas-"):
            return True, ""
        branch = _find_git_branch(target.parent if raw_path else cwd)
        if branch and _PROTECTED_BRANCH_RE.match(branch):
            return False, f"Blocked write on protected branch '{branch}'; use `aas wt new <slug>` first."
    if tool == "Bash" and _dangerous_git_cmd(str(inp.get("command") or "")):
        return False, "Blocked dangerous git command (--force/-f/--no-verify/push protected branch)."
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
