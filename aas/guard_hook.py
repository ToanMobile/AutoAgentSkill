"""Fast PreToolUse JSON guard hook for Claude Code (AAS)."""
from __future__ import annotations

import json
import os
import re
import shlex
import sys
from typing import Any

PROTECTED_FILENAMES = frozenset({"verify.py", "SPEC.md", "verify.toml", "author.sb", "reviewer.sb"})
_WRITE_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
_PATH_KEYS = ("file_path", "path", "notebook_path")

_SECRET_PATH_RES = (
    (re.compile(r"(?:^|/)\.env(?:\.[^/\s'\"]+)?$"), "secret .env file"),
    (re.compile(r"(?:^|/)\.envrc$"), "secret .envrc file"),
    (re.compile(r"(?:^|/)keystore\.properties$", re.IGNORECASE), "keystore.properties"),
    (re.compile(r"\.(?:keystore|jks|p12)$", re.IGNORECASE), "keystore/signing file"),
    (re.compile(r"(?:^|/)google-services\.json$"), "google-services.json"),
    (re.compile(r"(?:^|/)GoogleService-Info\.plist$"), "GoogleService-Info.plist"),
    (re.compile(r"(?:^|/|~)\.ssh(?:/|$)"), "~/.ssh directory"),
)
_SECRET_CMD_RE = re.compile(
    r"(?:^|[\s'\"=/])(?:\.env(?:\.[\w.-]+)?|\.envrc|keystore\.properties|[^\s'\"]+\.(?:keystore|jks|p12)|"
    r"google-services\.json|GoogleService-Info\.plist|~/\.ssh(?:/|\b)|/\.ssh(?:/|\b))"
)
_BASH_RULES = (
    (re.compile(r"\bgit\b[^;&|\n]*\bpush\b"), "blocked git push (only host land_task may push)"),
    (re.compile(r"(?:^|[\s;|&])--no-verify(?=$|[\s;|&])"), "blocked --no-verify flag"),
    (re.compile(r"(?:^|[;&|\s])(?:fastlane|fastboot|launchctl|osascript|osacompile|security)\b|(?:\.?/)?gradlew?\b[^;&|\n]*\bpublish\w*|\bgit[\s-]+credential(?:[\s-]|\b)"), "blocked release/device/keychain/launchd command"),
    (re.compile(r"(?:^|[;&|\s])(?:export\s+|env\s+|unset\s+)?CLAUDE_CONFIG_DIR(?:=|\b)"), "blocked modifying CLAUDE_CONFIG_DIR"),
    (_SECRET_CMD_RE, "blocked touching secret/credential files or ~/.ssh"),
)
_SHELL_WRITE_RE = re.compile(
    r"(?:>>?|\b(?:tee|rm|mv|cp|chmod|chown|truncate|install|dd|touch)\b|"
    r"\b(?:sed|perl)\s+-i|\b(?:write_text|write_bytes|unlink|rmtree)\b|open\s*\()"
)


def _norm_path(path: str, worktree: str | None) -> str:
    expanded = os.path.expanduser(path)
    if not os.path.isabs(expanded) and worktree:
        expanded = os.path.join(worktree, expanded)
    return os.path.realpath(expanded)


def _is_within(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False


def _check_rm(command: str, worktree: str | None) -> str | None:
    wt_real = os.path.realpath(worktree) if worktree else None
    home_real = os.path.realpath(os.path.expanduser("~"))
    for segment in re.split(r"[;&|\n]+", command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            tokens = segment.split()
        idx = 0
        while idx < len(tokens) and (tokens[idx] in {"sudo", "env", "command"} or "=" in tokens[idx]):
            idx += 1
        if idx >= len(tokens) or os.path.basename(tokens[idx]) != "rm":
            continue
        flags, targets, end_opts = "", [], False
        for tok in tokens[idx + 1 :]:
            if tok == "--" and not end_opts:
                end_opts = True
            elif not end_opts and tok.startswith("-"):
                flags += tok.lstrip("-")
            else:
                targets.append(tok)
        if not ("r" in flags.lower() and "f" in flags):
            continue
        for target in targets:
            if target in {"/", "/*", "~", "~/", "$HOME", "${HOME}"} or target.startswith(("$HOME/", "${HOME}/")):
                return f"blocked destructive rm -rf on {target}"
            resolved = _norm_path(target, wt_real)
            if resolved in {"/", home_real}:
                return f"blocked destructive rm -rf on {target}"
            if wt_real and not _is_within(resolved, wt_real):
                return f"blocked rm -rf outside worktree: {target}"
    return None


def check_tool_call(
    event: dict[str, Any],
    *,
    worktree: str | None = None,
    core_dir: str | None = None,
) -> tuple[bool, str]:
    """Return ``(allowed, reason)`` for a Claude Code PreToolUse hook event."""
    tool_name = str(event.get("tool_name") or "")
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return True, ""

    if tool_name == "Bash":
        command = re.sub(r"\\\r?\n", " ", str(tool_input.get("command") or ""))
        # Normalize simple shell quote-splitting tricks (e.g. `git "pu""sh"` -> `git push`)
        dequoted = re.sub(r"['\"\\]", "", command)
        for pattern, reason in _BASH_RULES:
            if pattern.search(command) or pattern.search(dequoted):
                return False, reason
        rm_err = _check_rm(command, worktree)
        if rm_err:
            return False, rm_err
        if _SHELL_WRITE_RE.search(command):
            if core_dir:
                core_real = os.path.realpath(os.path.expanduser(core_dir))
                if core_dir in command or core_real in command or "~/.aas" in command:
                    return False, f"blocked modifying core_dir ({core_dir})"
            for name in PROTECTED_FILENAMES:
                if re.search(rf"(?:^|[\s/'\"]){re.escape(name)}(?:$|[\s'\"])", command):
                    return False, f"blocked modifying protected harness file: {name}"
        return True, ""

    core_real = os.path.realpath(os.path.expanduser(core_dir)) if core_dir else None
    wt_real = os.path.realpath(os.path.expanduser(worktree)) if worktree else None
    for key in _PATH_KEYS:
        raw_path = tool_input.get(key)
        if not raw_path:
            continue
        path_str = str(raw_path)
        for pattern, label in _SECRET_PATH_RES:
            if pattern.search(path_str):
                return False, f"blocked access to {label}: {path_str}"
        if tool_name in _WRITE_TOOLS:
            resolved = _norm_path(path_str, worktree)
            if core_real and _is_within(resolved, core_real):
                return False, f"blocked editing file inside core_dir: {path_str}"
            if wt_real and not _is_within(resolved, wt_real):
                return False, f"blocked editing file outside worktree ({wt_real}): {path_str}"
            if os.path.basename(resolved) in PROTECTED_FILENAMES:
                return False, f"blocked editing protected harness file: {path_str}"
    return True, ""


def main() -> int:
    """CLI entrypoint: reads hook JSON from stdin, exits 0 (allow) or 2 (block)."""
    raw = sys.stdin.read().strip()
    if not raw:
        return 0
    try:
        event = json.loads(raw)
        if not isinstance(event, dict):
            raise ValueError("event must be a JSON object")
    except ValueError as exc:
        print(json.dumps({"decision": "block", "reason": f"invalid hook JSON: {exc}"}))
        return 2

    allowed, reason = check_tool_call(
        event,
        worktree=os.environ.get("AAS_WORKTREE") or None,
        core_dir=os.environ.get("AAS_CORE_DIR") or None,
    )
    if allowed:
        return 0
    payload = json.dumps({"decision": "block", "reason": reason})
    print(payload, file=sys.stderr)
    print(payload)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
