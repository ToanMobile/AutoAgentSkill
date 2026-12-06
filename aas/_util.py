from __future__ import annotations

import contextlib, json, os, signal, subprocess, urllib.error, urllib.request
from pathlib import Path
from typing import Any

AAS_HOME = Path(os.environ.get("AAS_HOME", str(Path.home() / ".aas")))
_GIT_ENV_DROP = ("GIT_EXTERNAL_DIFF", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")
_GIT_FLAGS = [
    "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.pager=cat",
    "-c", "core.quotePath=false", "-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false",
]


def clean_env(extra: dict[str, str] | None = None, *, drop_git: bool = False, drop_keys: tuple[str, ...] = ()) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("AAS_TELEGRAM_") and k not in drop_keys}
    if drop_git:
        for k in _GIT_ENV_DROP:
            env.pop(k, None)
        env["GIT_TERMINAL_PROMPT"] = "0"
    if extra:
        env.update(extra)
    return env

def run_git(repo: Path, args: list[str], *, check: bool = False, text: bool = True, timeout: int = 60) -> Any:
    ga = [args[0], "--no-ext-diff", "--no-textconv", *args[1:]] if args and args[0] in ("diff", "show") else args
    cmd = ["git", "-C", str(repo), *_GIT_FLAGS, *ga]
    kw: dict[str, Any] = {"errors": "replace"} if text else {}
    return subprocess.run(cmd, capture_output=True, text=text, check=check, timeout=timeout, env=clean_env(drop_git=True), **kw)

def resolve_commit(repo: Path, ref: str) -> str:
    res = run_git(repo, ["rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"])
    if res.returncode != 0 or not res.stdout.strip():
        raise ValueError(f"Invalid git commit ref: {ref}")
    return res.stdout.strip()

@contextlib.contextmanager
def defer_signals() -> Any:
    prev: dict[int, Any] = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(ValueError):
            prev[sig] = signal.signal(sig, signal.SIG_IGN)
    try:
        yield
    finally:
        for sig, h in prev.items():
            with contextlib.suppress(ValueError):
                signal.signal(sig, h)


def run_cmd(
    cmd: list[str], cwd: Path, *, env: dict[str, str] | None = None,
    drop_keys: tuple[str, ...] = (), timeout: int = 300, stdin_text: str | None = None,
) -> Any:
    proc = subprocess.Popen(
        cmd, cwd=str(cwd), env=clean_env(env, drop_keys=drop_keys),
        stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True,
    )
    try:
        out, err = proc.communicate(input=stdin_text, timeout=timeout)
        return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
    except BaseException:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(Exception):
            proc.wait(timeout=5)
        raise


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def notify_telegram(text: str, *, token: str = "", chat_id: str = "") -> tuple[bool, str]:
    tok, cid = token or os.environ.get("AAS_TELEGRAM_BOT_TOKEN", ""), chat_id or os.environ.get("AAS_TELEGRAM_CHAT_ID", "")
    if not tok or not cid:
        return False, "telegram env not configured"
    data = json.dumps({"chat_id": cid, "text": text[:4000]}).encode("utf-8")
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status == 200, f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, type(exc).__name__
