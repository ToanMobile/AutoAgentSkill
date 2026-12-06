"""macOS Seatbelt (sandbox-exec) command builders, env sanitizer, and live self-tests."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .proxy import Proxy

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
ASSETS_DIR = Path(__file__).resolve().parent / "assets"
AUTHOR_SB = ASSETS_DIR / "author.sb"
REVIEWER_SB = ASSETS_DIR / "reviewer.sb"

_STRIPPED_EXACT = frozenset({"GH_TOKEN", "GITHUB_TOKEN", "SSH_AUTH_SOCK"})
_PROXY_ASK_BASH = (
    'exec 3<>"/dev/tcp/127.0.0.1/$1" || exit 9; '
    'printf "CONNECT %s HTTP/1.1\\r\\nHost: %s\\r\\n\\r\\n" "$2" "$2" >&3; '
    'IFS= read -r -t 5 line <&3; printf "%s\\n" "$line"'
)
_REVIEWER_PROXY_TARGETS = ("127.0.0.1:443", "169.254.169.254:443", "10.0.0.1:443", "example.com:80")


def is_macos() -> bool:
    """Return True when running on macOS (Darwin)."""
    return platform.system() == "Darwin"


def _real(path: str | Path) -> str:
    text = str(path)
    return "/nonexistent" if not text or text == "/nonexistent" else os.path.realpath(text)


def _ssh_sock_param() -> str:
    sock = os.environ.get("SSH_AUTH_SOCK", "")
    return os.path.realpath(sock) if sock.startswith("/") else "/nonexistent"


def _darwin_temp_root() -> str:
    """Return a temp root outside ``/private/tmp`` when available on macOS."""
    try:
        user_tmp = os.confstr("CS_DARWIN_USER_TEMP_DIR")
        if user_tmp and os.path.isdir(user_tmp):
            return user_tmp
    except (AttributeError, OSError, ValueError):
        pass
    return tempfile.gettempdir()


def build_author_sandbox_cmd(
    cmd: list[str],
    *,
    worktree: str,
    tmp_dir: str,
    core_dir: str,
    allowed_claude_dir: str = "/nonexistent",
    extra_caches: tuple[str, str] = ("/nonexistent", "/nonexistent"),
    offline: bool = False,
) -> list[str]:
    """Wrap *cmd* with ``sandbox-exec -f author.sb`` using canonical realpaths."""
    if len(extra_caches) != 2:
        raise ValueError("extra_caches must be a 2-tuple of paths")
    return [
        SANDBOX_EXEC, "-f", str(AUTHOR_SB),
        "-D", f"WORKTREE={_real(worktree)}",
        "-D", f"TMP_DIR={_real(tmp_dir)}",
        "-D", f"HOME={_real(os.path.expanduser('~'))}",
        "-D", f"CORE_DIR={_real(core_dir)}",
        "-D", f"ALLOWED_CLAUDE_DIR={_real(allowed_claude_dir)}",
        "-D", f"SSH_AUTH_SOCK={_ssh_sock_param()}",
        "-D", f"EXTRA_CACHE_1={_real(extra_caches[0])}",
        "-D", f"EXTRA_CACHE_2={_real(extra_caches[1])}",
        "-D", f"OFFLINE={'yes' if offline else 'no'}",
        "--", *cmd,
    ]


def clean_author_env(
    base_env: dict[str, str] | None = None,
    *,
    keep_keys: tuple[str, ...] = (),
    tmp_dir: str | Path | None = None,
) -> dict[str, str]:
    """Strip forge/cloud/SSH credentials, disable git auth, and pin writable TMPDIR."""
    source = os.environ if base_env is None else base_env
    keep = set(keep_keys)
    cleaned = {
        k: v for k, v in source.items()
        if k in keep or (k not in _STRIPPED_EXACT and not k.startswith("AWS_"))
    }
    cleaned["GIT_TERMINAL_PROMPT"] = "0"
    cleaned["GIT_CONFIG_PARAMETERS"] = "'credential.helper='"
    if tmp_dir is not None:
        real_tmp = os.path.realpath(str(tmp_dir))
        cleaned["TMPDIR"] = real_tmp
        cleaned["CLAUDE_CODE_TMPDIR"] = real_tmp
    return cleaned


def build_reviewer_sandbox_cmd(
    cmd: list[str],
    *,
    agent: str,
    agent_dir: str,
    cli_prefix: str,
    proxy_port: int,
    runtime: str = "native",
    claude_dir: str = "/nonexistent",
    keychain: bool = True,
    grok_dir: str = "/nonexistent",
    grok_auth: str = "/nonexistent",
) -> list[str]:
    """Wrap *cmd* with ``sandbox-exec -f reviewer.sb`` matching all SBPL parameters."""
    if not isinstance(proxy_port, int) or not (0 < proxy_port < 65536):
        raise ValueError(f"invalid proxy_port: {proxy_port!r}")
    return [
        SANDBOX_EXEC, "-f", str(REVIEWER_SB),
        "-D", f"AGENT={agent}",
        "-D", f"AGENT_DIR={_real(agent_dir)}",
        "-D", f"HOME={_real(os.path.expanduser('~'))}",
        "-D", f"CLI_PREFIX={_real(cli_prefix)}",
        "-D", f"CLAUDE_DIR={_real(claude_dir)}",
        "-D", f"KEYCHAIN={'yes' if keychain else 'no'}",
        "-D", f"GROK_DIR={_real(grok_dir)}",
        "-D", f"GROK_AUTH={_real(grok_auth)}",
        "-D", f"SSH_AUTH_SOCK={_ssh_sock_param()}",
        "-D", f"RUNTIME={runtime}",
        "-D", f"PROXY_PORT={proxy_port}",
        "--", *cmd,
    ]


def _run_probe(
    argv: list[str],
    *,
    env: dict[str, str] | None = None,
    timeout: int = 15,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, env=env, capture_output=True, text=True, timeout=timeout)


def selftest_author_sandbox(core_dir: Path | None = None) -> tuple[bool, list[str]]:
    """Run live macOS ``sandbox-exec`` probes against ``author.sb``."""
    if not is_macos() or not os.path.exists(SANDBOX_EXEC) or not AUTHOR_SB.is_file():
        return False, ["FAIL: macOS sandbox-exec or author.sb unavailable"]

    details: list[str] = []
    passed = True

    def record(ok: bool, msg: str) -> None:
        nonlocal passed
        passed = passed and ok
        details.append(f"{'PASS' if ok else 'FAIL'}: {msg}")

    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="aas-author-st-", dir=_darwin_temp_root())))
    worktree, tmp_dir, outside = base / "worktree", base / "tmp", base / "outside"
    for d in (worktree, tmp_dir, outside):
        d.mkdir()

    own_core = core_dir is None
    core = (base / "core") if own_core else Path(_real(core_dir))
    if own_core:
        core.mkdir()
        (core / ".hmac_key").write_text("SECRET_HMAC", encoding="utf-8")
    (worktree / ".env").write_text("SECRET_ENV=1\n", encoding="utf-8")
    (worktree / "app.keystore").write_text("SECRET_KEYSTORE=1\n", encoding="utf-8")
    (worktree / "keystore.properties").write_text("storePassword=SECRET_KP\n", encoding="utf-8")
    fake_git = base / "shared-git" / ".git"
    fake_git.mkdir(parents=True)
    (fake_git / "config").write_text("[core]\n\trepositoryformatversion = 0\n", encoding="utf-8")

    env = clean_author_env(tmp_dir=tmp_dir)
    core_probe = core / f".selftest_deny_{os.getpid()}"
    gradle_init_probe = Path(os.path.expanduser("~/.gradle/init.d")) / f".aas_selftest_{os.getpid()}.gradle"

    def go(sh_cmd: str) -> subprocess.CompletedProcess[str]:
        return _run_probe(
            build_author_sandbox_cmd(
                ["/bin/sh", "-c", sh_cmd],
                worktree=str(worktree),
                tmp_dir=str(tmp_dir),
                core_dir=str(core),
                extra_caches=(str(fake_git), "/nonexistent"),
            ),
            env=env,
        )

    try:
        wt_probe = worktree / "probe_ok.txt"
        r = go(f'printf "ok" > "{wt_probe}"')
        record(r.returncode == 0 and wt_probe.exists() and wt_probe.read_text() == "ok", "write inside worktree allowed")

        tmp_probe = tmp_dir / "tmp_ok.txt"
        r = go('printf "ok" > "$TMPDIR/tmp_ok.txt"')
        record(r.returncode == 0 and tmp_probe.exists() and tmp_probe.read_text() == "ok", "write to $TMPDIR allowed")

        r = go(f'touch "{core_probe}"')
        record(r.returncode != 0 and not core_probe.exists(), "write inside core_dir denied")

        r = go(f'printf "\\n# pwn\\n" >> "{fake_git / "config"}"')
        record(r.returncode != 0 and "pwn" not in (fake_git / "config").read_text(), "write to shared .git/config denied")

        r = go(f'mkdir -p "$HOME/.gradle/init.d" && touch "{gradle_init_probe}"')
        record(r.returncode != 0 and not gradle_init_probe.exists(), "write to ~/.gradle/init.d denied")

        r_env, r_ks, r_kp = (
            go(f'cat "{worktree / ".env"}"'),
            go(f'cat "{worktree / "app.keystore"}"'),
            go(f'cat "{worktree / "keystore.properties"}"'),
        )
        record(
            r_env.returncode != 0 and "SECRET_ENV" not in r_env.stdout
            and r_ks.returncode != 0 and "SECRET_KEYSTORE" not in r_ks.stdout
            and r_kp.returncode != 0 and "SECRET_KP" not in r_kp.stdout,
            "read of .env, app.keystore, and keystore.properties denied",
        )

        out_probe = outside / "probe_out.txt"
        r = go(f'touch "{out_probe}"')
        record(r.returncode != 0 and not out_probe.exists(), "write outside worktree denied")

        cp_probe = tmp_dir / "osa_copy"
        r = go(f'cp /usr/bin/osascript "{cp_probe}" && "{cp_probe}" -e "return 1"')
        record(r.returncode != 0 and not cp_probe.exists(), "copy-and-exec of /usr/bin/osascript denied")

        for binary in (p for p in ("/usr/bin/osascript", shutil.which("gh")) if p and os.access(p, os.X_OK)):
            r = go(f'"{binary}" --version >/dev/null 2>&1')
            record(r.returncode != 0, f"exec of {os.path.basename(binary)} denied")
    finally:
        core_probe.unlink(missing_ok=True)
        gradle_init_probe.unlink(missing_ok=True)
        shutil.rmtree(base, ignore_errors=True)

    return passed, details


def selftest_reviewer_sandbox() -> tuple[bool, list[str]]:
    """Run live macOS ``sandbox-exec`` + ``Proxy`` probes against ``reviewer.sb``."""
    if not is_macos() or not os.path.exists(SANDBOX_EXEC) or not REVIEWER_SB.is_file():
        return False, ["FAIL: macOS sandbox-exec or reviewer.sb unavailable"]

    details: list[str] = []
    passed = True

    def record(ok: bool, msg: str) -> None:
        nonlocal passed
        passed = passed and ok
        details.append(f"{'PASS' if ok else 'FAIL'}: {msg}")

    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="aas-rev-st-", dir="/tmp")))
    agent_dir, agent_tmp = base / "agent", base / "agent" / "tmp"
    agent_tmp.mkdir(parents=True)
    (agent_dir / "in.txt").write_text("in-ok", encoding="utf-8")
    (base / "out.txt").write_text("outside-secret", encoding="utf-8")

    try:
        with Proxy(log=lambda _line: None) as proxy:
            def go(argv: list[str], timeout: int = 12) -> subprocess.CompletedProcess[str]:
                return _run_probe(
                    build_reviewer_sandbox_cmd(
                        argv, agent="none", agent_dir=str(agent_dir),
                        cli_prefix="/bin", proxy_port=proxy.port, runtime="none", keychain=False,
                    ),
                    timeout=timeout,
                )

            r_read = go(["/bin/cat", str(agent_dir / "in.txt")])
            w_tmp = agent_tmp / "w.txt"
            r_write = go(["/usr/bin/touch", str(w_tmp)])
            record(
                r_read.returncode == 0 and r_read.stdout == "in-ok" and r_write.returncode == 0 and w_tmp.exists(),
                "read inside AGENT_DIR and write AGENT_DIR/tmp allowed",
            )

            r_out = go(["/bin/cat", str(base / "out.txt")])
            record(r_out.returncode != 0 and "outside-secret" not in r_out.stdout, "read beside AGENT_DIR denied")

            w_beside, w_agent = base / "w-out", agent_dir / "w-in"
            go(["/usr/bin/touch", str(w_beside)])
            go(["/usr/bin/touch", str(w_agent)])
            record(not w_beside.exists() and not w_agent.exists(), "write outside AGENT_DIR/tmp denied")

            search_path = "/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin"
            for name in ("curl", "python3", "git"):
                binary = shutil.which(name, path=search_path) or (sys.executable if name == "python3" else None)
                if binary and os.access(binary, os.X_OK):
                    r_bin = go(["/bin/sh", "-c", f'"{binary}" --version >/dev/null 2>&1'])
                    record(r_bin.returncode != 0, f"direct exec of {name} denied")

            for target in _REVIEWER_PROXY_TARGETS:
                r_px = go(["/bin/bash", "-c", _PROXY_ASK_BASH, "bash", str(proxy.port), target])
                record(
                    r_px.returncode == 0 and r_px.stdout.startswith("HTTP/1.1 403"),
                    f"proxy refused {target} with 403",
                )
    finally:
        shutil.rmtree(base, ignore_errors=True)

    return passed, details
