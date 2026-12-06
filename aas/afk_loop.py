"""Outer AFK host runner: APFS CoW warm slots, flock locks, circuit breakers, land gate."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime, timezone
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Sequence
import urllib.error
import urllib.request

from .config import RepoConfig, load_config, load_spec, resolve_repo_config
from .guard import default_git_runner, fingerprint_from_entries, parse_raw_diff
from .oracle import CmdResult
from .receipt import DEFAULT_HMAC_KEY_PATH, ensure_hmac_key, verify_receipt
from .sandbox import (
    _darwin_temp_root,
    build_author_sandbox_cmd,
    clean_author_env,
    hardened_git_argv,
    is_macos,
    safe_git_env,
)
from .verify import verify_task

__all__ = [
    "DEFAULT_CORE_DIR", "DEFAULT_COW_DIRS", "DEFAULT_MIN_FREE_DISK_GB",
    "OscillationTracker", "QueueCircuitBreaker", "ResourceLock",
    "bootstrap_warm_slot", "build_author_cli_cmd", "check_free_disk_gb",
    "cleanup_stack_hygiene", "compute_diff_fingerprint", "detect_claude_config_dir",
    "device_lock", "heavy_build_lock", "land_task", "reset_warm_slot",
    "run_process_group", "run_queue", "run_task_afk", "send_telegram_alert",
    "strip_unity_locks", "record_metric", "summarize_metrics", "format_metrics_report",
]

DEFAULT_CORE_DIR = Path.home() / ".aas"
DEFAULT_COW_DIRS: tuple[str, ...] = ("Library", ".gradle", "node_modules", "Pods", "local.properties")
DEFAULT_MIN_FREE_DISK_GB = 10.0

_CLAUDE_ACCOUNT_DIRS: dict[str, str] = {
    "finos_toan": "~/.claude-finos",
    "finos_linh": "~/.claude-finos_team",
    "finos_toan_max": "~/.claude-max",
    "finos_lua": "~/.claude-finos_lua",
}
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")

RunCmdFn = Callable[..., CmdResult]


def run_process_group(
    cmd: Sequence[str], cwd: Path, *, env: dict[str, str] | None = None, timeout_sec: int = 300,
) -> CmdResult:
    """Run command in its own process group and killpg the whole tree on timeout."""
    try:
        proc = subprocess.Popen(
            list(cmd), cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, errors="replace", start_new_session=True,
        )
    except OSError as exc:
        return CmdResult(returncode=127, stderr=str(exc))
    try:
        out, err = proc.communicate(timeout=timeout_sec)
        return CmdResult(returncode=proc.returncode or 0, stdout=out, stderr=err)
    except subprocess.TimeoutExpired:
        out = err = ""
        for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, None)):
            try:
                os.killpg(proc.pid, sig)
            except OSError:
                pass
            try:
                out, err = proc.communicate(timeout=wait)
                break
            except subprocess.TimeoutExpired:
                continue
        return CmdResult(124, out or "", (err or "") + f"\n[afk] timed out after {timeout_sec}s", True)


def check_free_disk_gb(path: str | Path, min_free_gb: float = DEFAULT_MIN_FREE_DISK_GB) -> tuple[bool, float]:
    """Return ``(ok, free_gb)`` checking available disk space at *path*."""
    target = Path(path)
    probe = target if target.exists() else target.parent
    free_gb = shutil.disk_usage(str(probe)).free / (1024 ** 3)
    return free_gb >= min_free_gb, round(free_gb, 2)


def strip_unity_locks(slot: str | Path) -> list[str]:
    """Remove Unity EditorInstance/lock files and Temp/ so batchmode never deadlocks."""
    root = Path(slot)
    removed: list[str] = []
    lib = root / "Library"
    if lib.is_dir():
        targets = [
            lib / "EditorInstance.json",
            lib / "EditorOnlyScriptingSettings.json",
            *sorted(lib.glob("*-lock")),
            lib / "UnityLockfile",
        ]
        for item in targets:
            if item.exists() or item.is_symlink():
                try:
                    shutil.rmtree(item) if item.is_dir() and not item.is_symlink() else item.unlink()
                    removed.append(item.relative_to(root).as_posix())
                except OSError:
                    pass
    temp_dir = root / "Temp"
    if temp_dir.exists():
        shutil.rmtree(temp_dir, ignore_errors=True)
        removed.append("Temp")
    return removed


def reset_warm_slot(
    slot: str | Path,
    base_ref: str = "HEAD",
    *,
    preserve_ignored: Sequence[str] = DEFAULT_COW_DIRS,
    dot_git_snapshot: bytes | None = None,
    run_cmd_fn: RunCmdFn | None = None,
) -> None:
    """Reset tracked files and all untracked/ignored junk except allowlisted CoW caches."""
    slot_path = Path(slot)
    if dot_git_snapshot is not None:
        dot_git = slot_path / ".git"
        if dot_git.is_file() or not dot_git.exists():
            dot_git.write_bytes(dot_git_snapshot)
    runner = run_cmd_fn or run_process_group
    clean_args = ["clean", "-fdx"]
    for item in preserve_ignored:
        norm = item.strip().strip("/")
        if norm:
            clean_args.extend(["-e", norm, "-e", f"{norm}/**"])
    for git_args in (["reset", "--hard", base_ref], clean_args):
        argv = hardened_git_argv(slot_path, git_args)
        if run_cmd_fn is not None:
            res = runner(argv, slot_path, timeout_sec=120)
        else:
            res = runner(argv, slot_path, env=safe_git_env(), timeout_sec=120)
        if res.returncode != 0:
            raise RuntimeError(f"warm slot reset failed ({' '.join(argv)}): {res.stderr.strip()}")


def bootstrap_warm_slot(
    repo: str | Path, slot: str | Path, *, base_ref: str = "HEAD",
    cow_dirs: Sequence[str] = DEFAULT_COW_DIRS, min_free_gb: float = DEFAULT_MIN_FREE_DISK_GB,
    run_cmd_fn: RunCmdFn | None = None,
) -> dict[str, Any]:
    """Create or reset a same-volume APFS CoW warm worktree slot with disk-space and Unity lock hygiene."""
    repo_path, slot_path = Path(repo), Path(slot)
    slot_path.parent.mkdir(parents=True, exist_ok=True)
    disk_ok, free_gb = check_free_disk_gb(slot_path.parent, min_free_gb)
    if not disk_ok:
        raise RuntimeError(f"Insufficient free disk space: {free_gb:.2f} GB < {min_free_gb:.2f} GB")

    runner = run_cmd_fn or run_process_group
    created = not (slot_path / ".git").exists()
    if created:
        argv = hardened_git_argv(repo_path, ["worktree", "add", "--detach", str(slot_path), base_ref])
        res = runner(argv, repo_path, timeout_sec=120) if run_cmd_fn else runner(argv, repo_path, env=safe_git_env(), timeout_sec=120)
        if res.returncode != 0:
            raise RuntimeError(f"git worktree add failed: {res.stderr.strip()}")
    else:
        reset_warm_slot(slot_path, base_ref, preserve_ignored=cow_dirs, run_cmd_fn=runner)

    same_volume = os.stat(repo_path).st_dev == os.stat(slot_path.parent).st_dev
    cloned: list[str] = []
    skipped_cross_volume: list[str] = []
    ordered_dirs = list(dict.fromkeys([*cow_dirs, "local.properties"]))
    for rel in ordered_dirs:
        src, dst = repo_path / rel, slot_path / rel
        if not src.exists() or dst.exists():
            continue
        if not same_volume:
            skipped_cross_volume.append(rel)
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        cp_cmd = ["cp", "-cR", str(src), str(dst)] if is_macos() else ["cp", "-R", str(src), str(dst)]
        cp_res = runner(cp_cmd, slot_path, timeout_sec=180)
        if cp_res.returncode == 0:
            cloned.append(rel)

    stripped = strip_unity_locks(slot_path)
    return {
        "slot": str(slot_path), "created": created, "same_volume": same_volume,
        "cloned": cloned, "skipped_cross_volume": skipped_cross_volume,
        "stripped_locks": stripped, "free_gb": free_gb,
    }


class ResourceLock:
    """Kernel-managed exclusive ``fcntl.flock`` lock (auto-released even on SIGKILL/OOM)."""

    def __init__(self, path: str | Path, *, blocking: bool = True, timeout_sec: float | None = None) -> None:
        self.path = Path(path)
        self.blocking = blocking
        self.timeout_sec = timeout_sec
        self._fd: int | None = None

    def acquire(self) -> ResourceLock:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.path), os.O_CREAT | os.O_RDWR, 0o600)
        deadline = None if self.timeout_sec is None else time.monotonic() + self.timeout_sec
        try:
            if self.blocking and deadline is None:
                fcntl.flock(fd, fcntl.LOCK_EX)
            else:
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if not self.blocking or (deadline is not None and time.monotonic() >= deadline):
                            raise TimeoutError(f"Could not acquire lock: {self.path}")
                        time.sleep(0.05)
            os.ftruncate(fd, 0)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd
        return self

    def release(self) -> None:
        if self._fd is None:
            return
        try:
            fcntl.flock(self._fd, fcntl.LOCK_UN)
        finally:
            os.close(self._fd)
            self._fd = None

    def __enter__(self) -> ResourceLock:
        return self.acquire()

    def __exit__(self, *_exc: object) -> None:
        self.release()


def heavy_build_lock(lock_dir: str | Path) -> ResourceLock:
    return ResourceLock(Path(lock_dir) / "heavy-build.lock")


def device_lock(lock_dir: str | Path, serial: str) -> ResourceLock:
    safe = _SAFE_NAME_RE.sub("_", serial.strip()) or "unknown"
    return ResourceLock(Path(lock_dir) / f"device-{safe}.lock")


def _load_adb_allowlist(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    return {
        ln.strip() for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    }


def cleanup_stack_hygiene(
    slot: str | Path, *, repo: str | Path | None = None, device_serial: str | None = None,
    adb_allowlist_path: str | Path | None = None, run_cmd_fn: RunCmdFn | None = None,
) -> dict[str, Any]:
    """Clean Unity zombie locks and optionally reset allowlisted Android emulator display state."""
    slot_path = Path(slot)
    stripped = strip_unity_locks(slot_path)
    adb_reset = False
    adb_skipped_reason = ""
    if device_serial:
        allow_path = Path(adb_allowlist_path) if adb_allowlist_path else (Path(repo or slot_path) / ".adb-allowlist")
        allowed = _load_adb_allowlist(allow_path)
        if device_serial in allowed:
            runner = run_cmd_fn or run_process_group
            r1 = runner(["adb", "-s", device_serial, "shell", "settings", "put", "system", "font_scale", "1.0"], slot_path, timeout_sec=15)
            r2 = runner(["adb", "-s", device_serial, "shell", "cmd", "uimode", "night", "no"], slot_path, timeout_sec=15)
            adb_reset = r1.returncode == 0 and r2.returncode == 0
        else:
            adb_skipped_reason = f"device {device_serial!r} not in .adb-allowlist"
    return {"stripped_locks": stripped, "adb_reset": adb_reset, "adb_skipped_reason": adb_skipped_reason}


@dataclass
class OscillationTracker:
    """Detects non-adjacent A->B->A error loops and zero-progress tree hashes across rounds."""

    seen_error_digests: dict[str, int] = field(default_factory=dict)
    seen_tree_hashes: dict[str, int] = field(default_factory=dict)

    @staticmethod
    def error_digest(text: str) -> str:
        norm = re.sub(r"\s+", " ", text.strip())
        return hashlib.sha256(norm.encode("utf-8")).hexdigest() if norm else ""

    def record(self, round_num: int, *, error_text: str = "", tree_hash: str = "") -> tuple[bool, str]:
        if tree_hash:
            if tree_hash in self.seen_tree_hashes:
                prev = self.seen_tree_hashes[tree_hash]
                return True, f"no net progress: tree hash {tree_hash[:12]} repeated from round {prev}"
            self.seen_tree_hashes[tree_hash] = round_num
        digest = self.error_digest(error_text)
        if digest:
            if digest in self.seen_error_digests:
                prev = self.seen_error_digests[digest]
                return True, f"oscillation detected: error digest {digest[:12]} repeated from round {prev}"
            self.seen_error_digests[digest] = round_num
        return False, ""


@dataclass
class QueueCircuitBreaker:
    """Halts the entire AFK queue after N consecutive blocked tasks."""

    max_consecutive_blocked: int = 3
    consecutive_blocked: int = 0
    halted: bool = False
    halt_reason: str = ""

    def record_outcome(self, ok: bool, task_name: str = "") -> bool:
        if ok:
            self.consecutive_blocked = 0
            return False
        self.consecutive_blocked += 1
        if self.consecutive_blocked >= self.max_consecutive_blocked:
            self.halted = True
            self.halt_reason = (
                f"circuit breaker tripped after {self.consecutive_blocked} consecutive blocked tasks"
                + (f" (latest: {task_name})" if task_name else "")
            )
            return True
        return False


def detect_claude_config_dir(repo: str | Path) -> str:
    """Resolve the single repo-bound CLAUDE_CONFIG_DIR from .claude/settings.local.json."""
    settings = Path(repo) / ".claude" / "settings.local.json"
    if settings.is_file():
        try:
            acct = str(json.loads(settings.read_text(encoding="utf-8")).get("account") or "").strip()
            if acct in _CLAUDE_ACCOUNT_DIRS:
                return os.path.realpath(os.path.expanduser(_CLAUDE_ACCOUNT_DIRS[acct]))
        except (OSError, ValueError):
            pass
    env_dir = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    return os.path.realpath(os.path.expanduser(env_dir)) if env_dir else "/nonexistent"


def _detect_scoped_git_dirs(worktree: str | Path) -> tuple[str, str, str, str]:
    """Return narrow (objects_dir, worktree_git_dir, task_ref_prefix, task_log_prefix) for worktree commits."""
    wt = Path(worktree)
    try:
        common = default_git_runner(wt, ["rev-parse", "--path-format=absolute", "--git-common-dir"]).strip()
        wt_git = default_git_runner(wt, ["rev-parse", "--path-format=absolute", "--git-dir"]).strip()
    except (subprocess.SubprocessError, OSError):
        return ("/nonexistent", "/nonexistent", "/nonexistent", "/nonexistent")
    if not common or not wt_git:
        return ("/nonexistent", "/nonexistent", "/nonexistent", "/nonexistent")
    common_real = os.path.realpath(common)
    wt_git_real = os.path.realpath(wt_git)
    # Never grant whole main .git directory as git_worktree_dir (only .git/worktrees/<slug>)
    scoped_wt = wt_git_real if wt_git_real != common_real else "/nonexistent"
    objects_dir = os.path.join(common_real, "objects") if os.path.isdir(os.path.join(common_real, "objects")) else "/nonexistent"
    ref_prefix = "/nonexistent"
    log_prefix = "/nonexistent"
    try:
        branch = default_git_runner(wt, ["symbolic-ref", "--short", "-q", "HEAD"]).strip()
    except (subprocess.SubprocessError, OSError):
        branch = ""
    if branch and branch not in ("main", "master") and not branch.startswith("release/"):
        ref_prefix = os.path.join(common_real, "refs", "heads", branch)
        log_prefix = os.path.join(common_real, "logs", "refs", "heads", branch)
    return (objects_dir, scoped_wt, ref_prefix, log_prefix)


def build_author_cli_cmd(
    prompt: str, *, worktree: str | Path, tmp_dir: str | Path, core_dir: str | Path = DEFAULT_CORE_DIR,
    main_repo: str | Path | None = None,
    max_turns: int = 40, model: str = "", allowed_claude_dir: str | None = None,
    extra_caches: tuple[str, str] = ("/nonexistent", "/nonexistent"), use_sandbox: bool | None = None,
    offline: bool = False, allow_keychain: bool | None = None,
) -> list[str]:
    """Build ``zsh -fc 'claude ...'`` wrapped in ``author.sb`` (no ~/.zshrc leak, scoped git writes)."""
    claude_exe = shutil.which("claude") or "claude"
    parts = [
        shlex.quote(claude_exe), "-p",
        "--permission-mode", "bypassPermissions",
        "--max-turns", str(max_turns),
        "--no-session-persistence",
        "--output-format", "json",
    ]
    if model:
        parts.extend(["--model", shlex.quote(model)])
    tmp_path = Path(tmp_dir)
    if tmp_path.is_dir():
        core_real = os.path.realpath(os.path.expanduser(str(core_dir)))
        wt_real = os.path.realpath(os.path.expanduser(str(worktree)))
        hook_boot = "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); runpy.run_module('aas.guard_hook', run_name='__main__')"
        hook_cmd = (
            f"AAS_WORKTREE={shlex.quote(wt_real)} "
            f"AAS_CORE_DIR={shlex.quote(core_real)} "
            f"{shlex.quote(sys.executable)} -I -B -c {shlex.quote(hook_boot)} {shlex.quote(core_real)}"
        )
        hook_settings = {
            "hooks": {
                "PreToolUse": [
                    {"matcher": "*", "hooks": [{"type": "command", "command": hook_cmd}]}
                ]
            }
        }
        hook_file = tmp_path / "hook_settings.json"
        hook_file.write_text(json.dumps(hook_settings, indent=2) + "\n", encoding="utf-8")
        parts.extend(["--settings", shlex.quote(str(hook_file))])
        prompt_file = tmp_path / "author_prompt.md"
        prompt_file.write_text(prompt, encoding="utf-8")
        shell_cmd = f"{' '.join(parts)} < {shlex.quote(str(prompt_file))}"
    else:
        parts.extend(["--", shlex.quote(prompt)])
        shell_cmd = " ".join(parts)
    inner = ["/bin/zsh", "-fc", shell_cmd]
    sandbox_on = is_macos() if use_sandbox is None else use_sandbox
    if not sandbox_on:
        return inner
    acct_source = main_repo if main_repo is not None else worktree
    claude_dir = allowed_claude_dir if allowed_claude_dir is not None else detect_claude_config_dir(acct_source)
    obj_dir, wt_git_dir, ref_pfx, log_pfx = _detect_scoped_git_dirs(worktree)
    need_kc = (not bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"))) if allow_keychain is None else allow_keychain
    return build_author_sandbox_cmd(
        inner, worktree=str(worktree), tmp_dir=str(tmp_dir), core_dir=str(core_dir),
        allowed_claude_dir=claude_dir, extra_caches=extra_caches,
        git_objects_dir=obj_dir, git_worktree_dir=wt_git_dir,
        git_task_ref_prefix=ref_pfx, git_task_log_prefix=log_pfx,
        allow_keychain=need_kc, offline=offline,
    )


def compute_diff_fingerprint(worktree: str | Path, base_ref: str, head_ref: str = "HEAD") -> str:
    raw = default_git_runner(Path(worktree), ["diff", "--raw", "-z", "--no-abbrev", "--no-renames", base_ref, head_ref])
    return fingerprint_from_entries(parse_raw_diff(raw))


def _git_tree_hash(worktree: str | Path) -> str:
    try:
        return default_git_runner(Path(worktree), ["rev-parse", "HEAD^{tree}"]).strip()
    except (subprocess.SubprocessError, OSError):
        return ""


def send_telegram_alert(message: str, *, token: str | None = None, chat_id: str | None = None) -> bool:
    """Send a concise Telegram Bot alert using stdlib urllib when credentials exist."""
    tok = (token if token is not None else os.environ.get("TELEGRAM_BOT_TOKEN", "")).strip()
    cid = (chat_id if chat_id is not None else os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
    if not tok or not cid:
        return False
    payload = json.dumps({"chat_id": cid, "text": message[:3800]}).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{tok}/sendMessage",
        data=payload, headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= getattr(resp, "status", 200) < 300
    except (urllib.error.URLError, OSError, ValueError):
        return False


def land_task(
    worktree: str | Path, *, base_ref: str, branch: str, receipt_data: dict[str, Any],
    hmac_key: bytes, config: RepoConfig, pr_title: str = "", pr_body: str = "",
    run_cmd_fn: RunCmdFn | None = None, diff_fp_fn: Callable[[Path, str], str] | None = None,
) -> dict[str, Any]:
    """Outer-only push & land gate: verifies HMAC receipt + live diff fingerprint; FinOS never auto-merges."""
    wt = Path(worktree)
    ok_sig, sig_reason = verify_receipt(receipt_data, hmac_key)
    if not ok_sig:
        return {"ok": False, "action": "blocked", "error": f"invalid receipt HMAC: {sig_reason}"}
    if receipt_data.get("ok") is not True:
        return {"ok": False, "action": "blocked", "error": "receipt ok is not True"}
    stages = receipt_data.get("stages") or {}
    if isinstance(stages, dict):
        skipped_stages = [name for name, st in stages.items() if isinstance(st, dict) and st.get("skipped") is True]
        if skipped_stages:
            return {"ok": False, "action": "blocked", "error": f"partial receipt refused (skipped stages: {', '.join(skipped_stages)})"}
    expected_fp = str(receipt_data.get("diff_fingerprint") or "")
    current_fp = diff_fp_fn(wt, base_ref) if diff_fp_fn else compute_diff_fingerprint(wt, base_ref)
    if not expected_fp or not current_fp or not hmac.compare_digest(expected_fp, current_fp):
        return {"ok": False, "action": "blocked", "error": "diff_fingerprint mismatch against verified receipt"}

    runner = run_cmd_fn or run_process_group
    review_force_pr = bool(stages.get("blind_review", {}).get("force_pr_only")) if isinstance(stages, dict) else False
    pr_only = config.finos_mode or config.no_auto_merge or config.land_mode == "pr" or review_force_pr
    # Host-authorized push: keep hooks/fsmonitor disabled, but do NOT disable core.sshCommand (SSH remotes need it).
    push_cmd = [
        "git", "-C", str(wt), "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null",
        "push", "-u", "origin", f"HEAD:refs/heads/{branch}",
    ]
    push = runner(push_cmd, wt, timeout_sec=120) if run_cmd_fn else runner(push_cmd, wt, env=safe_git_env(), timeout_sec=120)
    if push.returncode != 0:
        return {"ok": False, "action": "pr" if pr_only else "merge", "branch": branch, "error": f"git push failed: {push.stderr.strip()}"}
    title = pr_title or f"aas: {branch}"
    body = pr_body or f"Verified by AAS (fingerprint `{expected_fp[:12]}`)."
    pr = runner(["gh", "pr", "create", "--head", branch, "--title", title, "--body", body], wt, timeout_sec=60)
    if pr.returncode != 0:
        return {"ok": False, "action": "pr" if pr_only else "merge", "branch": branch, "error": f"gh pr create failed: {pr.stderr.strip()}"}
    pr_url = pr.stdout.strip()
    if pr_only:
        return {"ok": True, "action": "pr", "branch": branch, "pr_url": pr_url, "diff_fingerprint": expected_fp}

    rev_cmd = hardened_git_argv(wt, ["rev-parse", "HEAD"])
    head_sha_proc = runner(rev_cmd, wt, timeout_sec=15) if run_cmd_fn else runner(rev_cmd, wt, env=safe_git_env(), timeout_sec=15)
    head_sha = head_sha_proc.stdout.strip() if head_sha_proc.returncode == 0 else ""
    merge_cmd = ["gh", "pr", "merge", branch, "--squash"] + (["--match-head-commit", head_sha] if head_sha else [])
    merge = runner(merge_cmd, wt, timeout_sec=60)
    if merge.returncode != 0:
        return {"ok": False, "action": "merge", "branch": branch, "pr_url": pr_url, "error": f"gh pr merge failed: {merge.stderr.strip()}"}
    return {"ok": True, "action": "merge", "branch": branch, "pr_url": pr_url, "diff_fingerprint": expected_fp}


def _extract_cost_usd(author_out: Any) -> float:
    if isinstance(author_out, dict):
        return float(author_out.get("cost_usd", author_out.get("total_cost_usd", 0.0)) or 0.0)
    if isinstance(author_out, CmdResult) and author_out.stdout.strip().startswith("{"):
        try:
            parsed = json.loads(author_out.stdout)
            return float(parsed.get("total_cost_usd", parsed.get("cost_usd", 0.0)) or 0.0)
        except (ValueError, TypeError):
            return 0.0
    return 0.0


def run_task_afk(
    repo: str | Path, spec_path: str | Path, *, base_ref: str = "HEAD",
    config: RepoConfig | None = None, slot: str | Path | None = None,
    core_dir: str | Path = DEFAULT_CORE_DIR, hmac_key_path: str | Path | None = None,
    branch: str = "", device_serial: str | None = None, max_wall_sec: float | None = None,
    author_fn: Callable[..., Any] | None = None, verify_fn: Callable[..., dict[str, Any]] | None = None,
    land_fn: Callable[..., dict[str, Any]] | None = None, run_cmd_fn: RunCmdFn | None = None,
    clock_fn: Callable[[], float] = time.monotonic, tree_hash_fn: Callable[[Path], str] | None = None,
    diff_fp_fn: Callable[[Path, str], str] | None = None,
) -> dict[str, Any]:
    """Run a single AFK task across up to ``config.max_rounds`` fresh-context rounds."""
    repo_path, spec_file = Path(repo), Path(spec_path)
    cfg = config or resolve_repo_config(repo_path, core_dir=core_dir)
    spec = load_spec(spec_file)
    worktree = Path(slot) if slot else repo_path
    core_path = Path(core_dir)
    key_path = Path(hmac_key_path) if hmac_key_path else (core_path / ".hmac_key" if core_dir != DEFAULT_CORE_DIR else DEFAULT_HMAC_KEY_PATH)
    hmac_key = ensure_hmac_key(key_path)
    task_branch = branch or f"aas/{_SAFE_NAME_RE.sub('-', spec_file.stem).strip('-') or 'task'}"
    wall_limit = max_wall_sec if max_wall_sec is not None else float(cfg.round_timeout_sec * max(cfg.max_rounds, 1))
    started = clock_fn()
    tracker = OscillationTracker()
    spent_usd = 0.0
    retry_feedback = ""
    prior_findings: list[dict[str, Any]] = []
    last_receipt: dict[str, Any] | None = None
    lock_dir = core_path / "locks"
    # Resolve base_ref to an immutable commit SHA before Author makes any commits
    resolved_base = base_ref
    if (worktree / ".git").exists():
        try:
            sha = default_git_runner(worktree, ["rev-parse", "--verify", f"{base_ref}^{{commit}}"]).strip()
            if not sha:
                raise RuntimeError("empty commit sha")
            resolved_base = sha
        except (subprocess.SubprocessError, OSError, RuntimeError) as exc:
            return {"ok": False, "status": "blocked", "rounds": 0, "spent_usd": 0.0, "reason": f"failed to resolve immutable base_ref {base_ref!r}: {exc}", "receipt": None}
    dot_git_file = worktree / ".git"
    dot_git_snapshot = dot_git_file.read_bytes() if dot_git_file.is_file() else None
    claude_dir = detect_claude_config_dir(repo_path)
    # Keep task_tmp OUTSIDE CORE_DIR so author.sb last-match CORE_DIR deny never blocks TMP_DIR/evidence
    task_tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="aas-task-", dir=_darwin_temp_root())))
    evidence_dir = task_tmp / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)

    with ExitStack() as stack:
        if cfg.heavy_build:
            stack.enter_context(heavy_build_lock(lock_dir))
        if device_serial:
            stack.enter_context(device_lock(lock_dir, device_serial))
        try:
            for round_num in range(1, max(cfg.max_rounds, 1) + 1):
                if clock_fn() - started > wall_limit:
                    return {"ok": False, "status": "blocked", "rounds": round_num - 1, "spent_usd": round(spent_usd, 4), "reason": f"wall-clock limit exceeded ({wall_limit:.0f}s)", "receipt": last_receipt}
                if spent_usd >= cfg.max_budget_usd:
                    return {"ok": False, "status": "blocked", "rounds": round_num - 1, "spent_usd": round(spent_usd, 4), "reason": f"budget cap exceeded (${spent_usd:.2f} >= ${cfg.max_budget_usd:.2f})", "receipt": last_receipt}

                evidence_hint = (
                    f"\n\n## AFK Execution Contract\n"
                    f"- Commit ALL your changes inside this isolated worktree before ending your turn (uncommitted files fail Gate A DIRTY-TREE).\n"
                    f"- Never push, merge, or touch harness files.\n"
                    f"- If this task modifies UI/UX files, save real success-state screenshot(s) (PNG/JPG/WebP, secrets masked) to:\n"
                    f"AAS_EVIDENCE_DIR: {evidence_dir}\n"
                )
                prompt = spec.raw_text + evidence_hint + (f"\n\n## Previous Verification Feedback (Round {round_num - 1})\n{retry_feedback}\n" if retry_feedback else "")
                if author_fn is not None:
                    author_res = author_fn(round_num=round_num, prompt=prompt, worktree=worktree, max_turns=cfg.max_turns_per_round)
                else:
                    cmd = build_author_cli_cmd(
                        prompt, worktree=worktree, tmp_dir=task_tmp, core_dir=core_path,
                        main_repo=repo_path, allowed_claude_dir=claude_dir,
                        max_turns=cfg.max_turns_per_round, offline=cfg.author_offline,
                    )
                    runner = run_cmd_fn or run_process_group
                    author_env = clean_author_env(
                        keep_keys=("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"),
                        tmp_dir=task_tmp,
                    )
                    if claude_dir != "/nonexistent":
                        author_env["CLAUDE_CONFIG_DIR"] = claude_dir
                    author_res = runner(cmd, worktree, env=author_env, timeout_sec=cfg.round_timeout_sec)
                spent_usd += _extract_cost_usd(author_res)

                if dot_git_snapshot is not None:
                    cur_dot_git = dot_git_file.read_bytes() if dot_git_file.is_file() else b""
                    if cur_dot_git != dot_git_snapshot:
                        dot_git_file.write_bytes(dot_git_snapshot)
                        return {"ok": False, "status": "blocked", "rounds": round_num, "spent_usd": round(spent_usd, 4), "reason": "worktree .git pointer was tampered during Author round", "receipt": last_receipt}

                if verify_fn is not None:
                    receipt_data = verify_fn(repo=worktree, base_ref=resolved_base, spec_path=spec_file, expected_spec_sha=spec.sha256, config=cfg, hmac_key=hmac_key, prior_findings=prior_findings)
                else:
                    receipt_data = verify_task(repo=worktree, base_ref=resolved_base, spec_path=spec_file, config=cfg, expected_spec_sha=spec.sha256, hmac_key=hmac_key, core_dir=core_path, prior_findings=prior_findings, evidence_paths=[evidence_dir])
                last_receipt = receipt_data

                if receipt_data.get("ok") is True:
                    if land_fn is not None:
                        land_res = land_fn(worktree=worktree, base_ref=resolved_base, branch=task_branch, receipt_data=receipt_data, hmac_key=hmac_key, config=cfg, pr_title=spec.title)
                    else:
                        land_res = land_task(worktree, base_ref=resolved_base, branch=task_branch, receipt_data=receipt_data, hmac_key=hmac_key, config=cfg, pr_title=spec.title, run_cmd_fn=run_cmd_fn, diff_fp_fn=diff_fp_fn)
                    return {
                        "ok": bool(land_res.get("ok")), "status": "landed" if land_res.get("ok") else "land_failed",
                        "rounds": round_num, "spent_usd": round(spent_usd, 4), "receipt": receipt_data, "land": land_res,
                    }

                retry_feedback = str(receipt_data.get("retry_feedback") or "verification failed")
                prior_findings = list(receipt_data.get("findings") or [])
                tree_hash = tree_hash_fn(worktree) if tree_hash_fn else _git_tree_hash(worktree)
                tripped, reason = tracker.record(round_num, error_text=retry_feedback, tree_hash=tree_hash)
                if tripped:
                    return {"ok": False, "status": "oscillation_halted", "rounds": round_num, "spent_usd": round(spent_usd, 4), "reason": reason, "receipt": last_receipt}
                if cfg.cooldown_sec > 0 and round_num < cfg.max_rounds:
                    time.sleep(cfg.cooldown_sec)
        finally:
            cleanup_stack_hygiene(worktree, repo=repo_path, device_serial=device_serial, run_cmd_fn=run_cmd_fn)
            shutil.rmtree(task_tmp, ignore_errors=True)

    return {
        "ok": False, "status": "blocked", "rounds": max(cfg.max_rounds, 1),
        "spent_usd": round(spent_usd, 4), "reason": retry_feedback or "max rounds exhausted", "receipt": last_receipt,
    }


def run_queue(
    repo: str | Path, queue_dir: str | Path, *, base_ref: str = "HEAD",
    config: RepoConfig | None = None, max_consecutive_blocked: int = 3,
    task_runner_fn: Callable[[Path], dict[str, Any]] | None = None,
    notify_fn: Callable[[str], bool] | None = None,
    metrics_path: str | Path | None = None,
    **task_kwargs: Any,
) -> dict[str, Any]:
    """Process ``queue/*.md`` in FIFO order, resetting warm slot between tasks and halting on breaker trip."""
    repo_path = Path(repo)
    specs = sorted(p for p in Path(queue_dir).glob("*.md") if p.is_file())
    breaker = QueueCircuitBreaker(max_consecutive_blocked=max_consecutive_blocked)
    notifier = notify_fn or send_telegram_alert
    results: list[dict[str, Any]] = []
    remaining: list[str] = []

    resolved_base = base_ref
    try:
        sha = default_git_runner(repo_path, ["rev-parse", base_ref]).strip()
        if sha:
            resolved_base = sha
    except (subprocess.SubprocessError, OSError):
        pass

    slot = task_kwargs.get("slot")
    for idx, spec_file in enumerate(specs):
        t_task = time.monotonic()
        if idx > 0 and slot is not None and task_runner_fn is None:
            reset_warm_slot(slot, resolved_base, run_cmd_fn=task_kwargs.get("run_cmd_fn"))
        if task_runner_fn is not None:
            res = task_runner_fn(spec_file)
        else:
            res = run_task_afk(repo, spec_file, base_ref=resolved_base, config=config, **task_kwargs)
        elapsed_s = round(time.monotonic() - t_task, 2)
        item = {"spec": spec_file.name, "elapsed_s": elapsed_s, **res}
        results.append(item)
        if metrics_path is not None:
            record_metric(metrics_path, {
                "mode": "afk",
                "repo": repo_path.resolve().name,
                "spec": spec_file.name,
                "ok": bool(res.get("ok")),
                "status": res.get("status", ""),
                "rounds": res.get("rounds", 0),
                "spent_usd": res.get("spent_usd", 0.0),
                "elapsed_s": elapsed_s,
            })
        if breaker.record_outcome(bool(res.get("ok")), spec_file.name):
            remaining = [p.name for p in specs[idx + 1 :]]
            notifier(f"[AAS] QUEUE HALTED: {breaker.halt_reason}. Remaining: {len(remaining)}")
            break

    return {
        "ok": all(r.get("ok") for r in results) and not breaker.halted,
        "halted": breaker.halted, "halt_reason": breaker.halt_reason,
        "results": results, "remaining": remaining,
    }


def record_metric(metrics_path: str | Path, entry: dict[str, Any]) -> None:
    """Append one JSONL telemetry record to *metrics_path* under an exclusive flock."""
    path = Path(metrics_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"timestamp": datetime.now(timezone.utc).isoformat(), **entry}
    line = json.dumps(row, ensure_ascii=False) + "\n"
    with open(path, "a", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            fh.write(line)
            fh.flush()
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def summarize_metrics(metrics_path: str | Path) -> dict[str, Any]:
    """Aggregate real AFK telemetry from ``metrics.jsonl`` (done%, avg $/task, elapsed, fail stages)."""
    path = Path(metrics_path)
    rows: list[dict[str, Any]] = []
    if path.is_file():
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    rows.append(obj)
            except ValueError:
                continue
    total = len(rows)
    done = sum(1 for r in rows if r.get("ok") is True)
    blocked = total - done
    total_usd = round(sum(float(r.get("spent_usd", 0.0) or 0.0) for r in rows), 4)
    total_sec = round(sum(float(r.get("elapsed_s", 0.0) or 0.0) for r in rows), 2)
    total_rounds = sum(int(r.get("rounds", 0) or 0) for r in rows)
    fail_stages: dict[str, int] = {}
    by_mode: dict[str, int] = {}
    by_repo: dict[str, int] = {}
    for r in rows:
        mode = str(r.get("mode") or "afk")
        by_mode[mode] = by_mode.get(mode, 0) + 1
        repo_name = str(r.get("repo") or "").strip()
        if repo_name:
            by_repo[repo_name] = by_repo.get(repo_name, 0) + 1
        if r.get("ok") is not True:
            st = str(r.get("fail_stage") or r.get("status") or "unknown")
            fail_stages[st] = fail_stages.get(st, 0) + 1
    return {
        "total": total,
        "done": done,
        "blocked": blocked,
        "done_pct": round((done * 100.0 / total), 1) if total else 0.0,
        "total_usd": total_usd,
        "avg_usd_per_task": round(total_usd / total, 4) if total else 0.0,
        "avg_usd_per_done": round(total_usd / done, 4) if done else 0.0,
        "avg_elapsed_s": round(total_sec / total, 1) if total else 0.0,
        "avg_rounds": round(total_rounds / total, 2) if total else 0.0,
        "fail_stages": fail_stages,
        "by_mode": by_mode,
        "by_repo": by_repo,
    }


def format_metrics_report(summary: dict[str, Any]) -> str:
    """Render a concise human-readable AFK & verify telemetry report."""
    lines = [
        f"AAS Report — tasks: {summary['total']} | done: {summary['done']} ({summary['done_pct']}%) | blocked: {summary['blocked']}",
        f"Cost: total=${summary['total_usd']:.2f} | avg/task=${summary['avg_usd_per_task']:.2f} | avg/done=${summary['avg_usd_per_done']:.2f}",
        f"Speed: avg_elapsed={summary['avg_elapsed_s']}s | avg_rounds={summary['avg_rounds']}",
    ]
    if summary.get("by_mode"):
        modes = ", ".join(f"{k}={v}" for k, v in sorted(summary["by_mode"].items()))
        lines.append(f"By mode: {modes}")
    if summary.get("by_repo"):
        repos = ", ".join(f"{k}={v}" for k, v in sorted(summary["by_repo"].items()))
        lines.append(f"By repo: {repos}")
    if summary.get("fail_stages"):
        parts = ", ".join(f"{k}={v}" for k, v in sorted(summary["fail_stages"].items()))
        lines.append(f"Failures by stage: {parts}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m aas.afk_loop", description="AAS AFK runner & telemetry")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    rep = sub.add_parser("report", help="Summarize metrics.jsonl telemetry")
    rep.add_argument("--core-dir", default=str(DEFAULT_CORE_DIR), help="Core dir containing metrics.jsonl")
    rep.add_argument("--json", dest="as_json", action="store_true", help="Output JSON summary")

    run = sub.add_parser("run", help="Run single --spec or FIFO --queue AFK task(s)")
    run.add_argument("--repo", default=".", help="Target repository path (default: .)")
    src = run.add_mutually_exclusive_group(required=True)
    src.add_argument("--spec", default=None, help="Path to single SPEC.md task file")
    src.add_argument("--queue", default=None, help="Directory holding *.md task specs")
    run.add_argument("--base", default="HEAD", help="Base git ref (default: HEAD)")
    run.add_argument("--slot", default=None, help="Existing isolated worktree slot path (default: auto-create under <repo>-wt/)")
    run.add_argument("--core-dir", default=str(DEFAULT_CORE_DIR), help="Core directory")
    run.add_argument("--config", default=None, help="Path to verify.toml (default: auto-resolve / auto-detect)")
    run.add_argument("--json", dest="as_json", action="store_true", help="Output JSON results")

    args = parser.parse_args(list(argv) if argv is not None else None)
    core = Path(args.core_dir)
    if args.subcommand == "report":
        summary = summarize_metrics(core / "metrics.jsonl")
        print(json.dumps(summary, indent=2, ensure_ascii=False) if args.as_json else format_metrics_report(summary))
        return 0

    repo_real = Path(args.repo).expanduser().resolve()
    cfg = resolve_repo_config(repo_real, config_path=args.config, core_dir=core)
    if args.slot:
        slot_path = Path(args.slot).expanduser().resolve()
    else:
        slug = _SAFE_NAME_RE.sub("-", (Path(args.spec).stem if args.spec else "queue")).strip("-")[:40] or "task"
        slot_path = repo_real.parent / f"{repo_real.name}-wt" / f"afk-{slug}"
        bootstrap_warm_slot(repo_real, slot_path, base_ref=args.base, cow_dirs=cfg.cow_dirs)

    t0 = time.monotonic()
    if args.spec:
        res = run_task_afk(repo_real, args.spec, base_ref=args.base, config=cfg, slot=slot_path, core_dir=core)
        record_metric(core / "metrics.jsonl", {
            "mode": "afk",
            "repo": repo_real.name,
            "spec": str(args.spec),
            "ok": bool(res.get("ok")),
            "status": res.get("status", ""),
            "rounds": res.get("rounds", 0),
            "spent_usd": res.get("spent_usd", 0.0),
            "elapsed_s": round(time.monotonic() - t0, 2),
        })
    else:
        res = run_queue(
            repo_real, args.queue, base_ref=args.base, config=cfg,
            slot=slot_path, core_dir=core, metrics_path=core / "metrics.jsonl",
        )
    print(json.dumps(res, indent=2, ensure_ascii=False) if args.as_json else format_metrics_report(summarize_metrics(core / "metrics.jsonl")))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
