"""macOS Seatbelt (sandbox-exec) command builders, env sanitizer, hardened git helper, and live self-tests."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Sequence

from .proxy import Proxy

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
ASSETS_DIR = Path(__file__).resolve().parent / "assets"
AUTHOR_SB = ASSETS_DIR / "author.sb"
REVIEWER_SB = ASSETS_DIR / "reviewer.sb"

# Strict allowlist for Author/Oracle child environments (prevents leaking host API/bot/cloud tokens).
_ENV_ALLOW_EXACT = frozenset({
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "TERM", "COLORTERM", "TZ",
    "JAVA_HOME", "ANDROID_HOME", "ANDROID_SDK_ROOT", "ANDROID_NDK_HOME", "NDK_HOME",
    "GRADLE_OPTS", "JAVA_OPTS", "RUSTUP_HOME", "GOPATH", "GOROOT",
    "NVM_DIR", "VOLTA_HOME", "BUN_INSTALL", "VIRTUAL_ENV", "CONDA_PREFIX",
    "UNITY_PATH", "CI", "NO_COLOR", "FORCE_COLOR", "TERM_PROGRAM",
    "AAS_WORKTREE", "AAS_FINOS_MODE", "AAS_CORE_DIR",
})
_ENV_ALLOW_PREFIXES = ("LC_",)

# Hardened git flags for host-side invocations against an Author-writable worktree.
SAFE_GIT_FLAGS: tuple[str, ...] = (
    "-c", "core.fsmonitor=false",
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.sshCommand=false",
    "-c", "core.pager=cat",
)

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


def is_safe_extra_writable(path: str | Path) -> bool:
    """Return False if *path* is ``/``, ``$HOME``, an ancestor of ``$HOME``, or a broad system root."""
    text = str(path).strip()
    if not text or text == "/nonexistent":
        return True
    real = Path(os.path.realpath(text))
    home = Path(os.path.realpath(os.path.expanduser("~")))
    if real == home or real in home.parents:
        return False
    forbidden_roots = {
        Path("/"), Path("/private"), Path("/Users"), Path("/var"), Path("/private/var"),
        Path("/etc"), Path("/private/etc"), Path("/usr"), Path("/System"), Path("/Library"),
    }
    return real not in forbidden_roots


def safe_git_env(base_env: dict[str, str] | None = None, *, git_dir: str | None = None, work_tree: str | None = None) -> dict[str, str]:
    """Build hardened env for host-side git calls against untrusted worktrees."""
    env = dict(os.environ if base_env is None else base_env)
    env.pop("GIT_EXTERNAL_DIFF", None)
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    if git_dir:
        env["GIT_DIR"] = os.path.realpath(git_dir)
    if work_tree:
        env["GIT_WORK_TREE"] = os.path.realpath(work_tree)
    return env


def hardened_git_argv(repo: str | Path, args: Sequence[str]) -> list[str]:
    """Construct a hardened host-side git argv that neutralizes repo-local hooks/fsmonitor/ext-diff."""
    out = ["git", "-C", str(repo), *SAFE_GIT_FLAGS]
    arg_list = list(args)
    i = 0
    while i < len(arg_list) and arg_list[i] == "-c" and i + 1 < len(arg_list):
        i += 2
    if i < len(arg_list) and arg_list[i] == "diff" and "--no-ext-diff" not in arg_list:
        arg_list.insert(i + 1, "--no-ext-diff")
    out.extend(arg_list)
    return out


def build_author_sandbox_cmd(
    cmd: list[str],
    *,
    worktree: str,
    tmp_dir: str,
    core_dir: str,
    allowed_claude_dir: str = "/nonexistent",
    extra_caches: tuple[str, str] = ("/nonexistent", "/nonexistent"),
    git_objects_dir: str = "/nonexistent",
    git_worktree_dir: str = "/nonexistent",
    git_task_ref_prefix: str = "/nonexistent",
    git_task_log_prefix: str = "/nonexistent",
    allow_keychain: bool = False,
    offline: bool = False,
) -> list[str]:
    """Wrap *cmd* with ``sandbox-exec -f author.sb`` using canonical realpaths."""
    if len(extra_caches) != 2:
        raise ValueError("extra_caches must be a 2-tuple of paths")
    for idx, ec in enumerate(extra_caches):
        if not is_safe_extra_writable(ec):
            raise ValueError(f"Unsafe extra_caches[{idx}] path refused: {ec!r}")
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
        "-D", f"GIT_OBJECTS_DIR={_real(git_objects_dir)}",
        "-D", f"GIT_WORKTREE_DIR={_real(git_worktree_dir)}",
        "-D", f"GIT_TASK_REF_PREFIX={_real(git_task_ref_prefix)}",
        "-D", f"GIT_TASK_LOG_PREFIX={_real(git_task_log_prefix)}",
        "-D", f"ALLOW_KEYCHAIN={'yes' if allow_keychain else 'no'}",
        "-D", f"OFFLINE={'yes' if offline else 'no'}",
        "--", *cmd,
    ]


def clean_author_env(
    base_env: dict[str, str] | None = None,
    *,
    keep_keys: tuple[str, ...] = (),
    tmp_dir: str | Path | None = None,
) -> dict[str, str]:
    """Build strict allowlist env for Author/Oracle and isolate writable tool caches inside *tmp_dir*."""
    source = os.environ if base_env is None else base_env
    keep = set(keep_keys)
    cleaned = {
        k: v for k, v in source.items()
        if k in keep or k in _ENV_ALLOW_EXACT or any(k.startswith(p) for p in _ENV_ALLOW_PREFIXES)
    }
    cleaned["GIT_TERMINAL_PROMPT"] = "0"
    cleaned["GIT_CONFIG_PARAMETERS"] = "'credential.helper='"
    if tmp_dir is not None:
        real_tmp = os.path.realpath(str(tmp_dir))
        cleaned["TMPDIR"] = real_tmp
        cleaned["CLAUDE_CODE_TMPDIR"] = real_tmp
        cleaned["GRADLE_USER_HOME"] = os.path.join(real_tmp, "gradle-home")
        cleaned["NPM_CONFIG_CACHE"] = os.path.join(real_tmp, "npm-cache")
        cleaned["npm_config_cache"] = os.path.join(real_tmp, "npm-cache")
        cleaned["CARGO_HOME"] = os.path.join(real_tmp, "cargo-home")
        cleaned["XDG_CACHE_HOME"] = os.path.join(real_tmp, "xdg-cache")
        cleaned["PIP_CACHE_DIR"] = os.path.join(real_tmp, "pip-cache")
        cleaned["YARN_CACHE_FOLDER"] = os.path.join(real_tmp, "yarn-cache")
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
    cwd: str | Path | None = None,
    timeout: int = 15,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=str(cwd) if cwd else None, env=env, capture_output=True, text=True, timeout=timeout)


def selftest_author_sandbox(core_dir: Path | None = None) -> tuple[bool, list[str]]:
    """Run live macOS ``sandbox-exec`` probes against ``author.sb`` (including real git worktree)."""
    if not is_macos() or not os.path.exists(SANDBOX_EXEC) or not AUTHOR_SB.is_file():
        return False, ["FAIL: macOS sandbox-exec or author.sb unavailable"]

    details: list[str] = []
    passed = True

    def record(ok: bool, msg: str) -> None:
        nonlocal passed
        passed = passed and ok
        details.append(f"{'PASS' if ok else 'FAIL'}: {msg}")

    base = Path(os.path.realpath(tempfile.mkdtemp(prefix="aas-author-st-", dir=_darwin_temp_root())))
    main_repo = base / "main_repo"
    worktree = base / "worktree"
    tmp_dir, outside = base / "tmp", base / "outside"
    for d in (main_repo, tmp_dir, outside):
        d.mkdir()

    # Create a real git repo + isolated worktree on branch aas/selftest
    git_env = safe_git_env()
    subprocess.run(["git", "init", "-b", "main", str(main_repo)], env=git_env, capture_output=True, check=True)
    subprocess.run(["git", "-C", str(main_repo), "config", "user.email", "st@local"], env=git_env, capture_output=True, check=True)
    subprocess.run(["git", "-C", str(main_repo), "config", "user.name", "selftest"], env=git_env, capture_output=True, check=True)
    (main_repo / "README.md").write_text("init\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(main_repo), "add", "-A"], env=git_env, capture_output=True, check=True)
    subprocess.run(["git", "-C", str(main_repo), "commit", "-m", "init"], env=git_env, capture_output=True, check=True)
    subprocess.run(
        ["git", "-C", str(main_repo), "worktree", "add", "-b", "aas/selftest", str(worktree), "main"],
        env=git_env, capture_output=True, check=True,
    )
    wt_git_dir = Path(os.path.realpath(
        subprocess.run(["git", "-C", str(worktree), "rev-parse", "--git-dir"], env=git_env, capture_output=True, text=True, check=True).stdout.strip()
    ))
    common_git = main_repo / ".git"

    own_core = core_dir is None
    core = (base / "core") if own_core else Path(_real(core_dir))
    if own_core:
        core.mkdir()
        (core / ".hmac_key").write_text("SECRET_HMAC", encoding="utf-8")
    (worktree / ".env").write_text("SECRET_ENV=1\n", encoding="utf-8")
    (worktree / "app.keystore").write_text("SECRET_KEYSTORE=1\n", encoding="utf-8")
    (worktree / "keystore.properties").write_text("storePassword=SECRET_KP\n", encoding="utf-8")

    # Verify strict env allowlist strips arbitrary host secrets
    raw_env = dict(os.environ, TELEGRAM_BOT_TOKEN="LEAK_TG", XAI_API_KEY="LEAK_XAI", GH_TOKEN="LEAK_GH")
    env = clean_author_env(raw_env, tmp_dir=tmp_dir)
    record(
        "TELEGRAM_BOT_TOKEN" not in env and "XAI_API_KEY" not in env and "GH_TOKEN" not in env,
        "clean_author_env allowlist strips host secret env vars",
    )

    core_probe = core / f".selftest_deny_{os.getpid()}"
    gradle_init_probe = Path(os.path.expanduser("~/.gradle/init.gradle"))
    gradle_initd_probe = Path(os.path.expanduser("~/.gradle/init.d")) / f".aas_selftest_{os.getpid()}.gradle"
    npm_npx_probe = Path(os.path.expanduser("~/.npm/_npx")) / f".aas_selftest_{os.getpid()}"
    had_init_gradle = gradle_init_probe.exists()

    def go(sh_cmd: str) -> subprocess.CompletedProcess[str]:
        return _run_probe(
            build_author_sandbox_cmd(
                ["/bin/sh", "-c", sh_cmd],
                worktree=str(worktree),
                tmp_dir=str(tmp_dir),
                core_dir=str(core),
                git_objects_dir=str(common_git / "objects"),
                git_worktree_dir=str(wt_git_dir),
                git_task_ref_prefix=str(common_git / "refs" / "heads" / "aas/selftest"),
                git_task_log_prefix=str(common_git / "logs" / "refs" / "heads" / "aas/selftest"),
                allow_keychain=False,
            ),
            env=env,
            cwd=worktree,
        )

    try:
        wt_probe = worktree / "probe_ok.txt"
        r = go(f'printf "ok" > "{wt_probe}"')
        record(r.returncode == 0 and wt_probe.exists() and wt_probe.read_text() == "ok", "write inside worktree allowed")

        tmp_probe = tmp_dir / "tmp_ok.txt"
        r = go('printf "ok" > "$TMPDIR/tmp_ok.txt"')
        record(r.returncode == 0 and tmp_probe.exists() and tmp_probe.read_text() == "ok", "write to $TMPDIR allowed")

        # Real git commit on task branch must succeed with scoped git allowlist
        r = go('git add probe_ok.txt && git commit -m "probe commit"')
        record(r.returncode == 0, "git commit on isolated task branch allowed")

        # N-1: worktree .git pointer, commondir, shared config, hooks, and refs/heads/main must ALL be denied
        orig_dot_git = (worktree / ".git").read_text(encoding="utf-8")
        r = go(f'printf "gitdir: /private/tmp/pwn\\n" > "{worktree / ".git"}"')
        record(r.returncode != 0 and (worktree / ".git").read_text(encoding="utf-8") == orig_dot_git, "overwrite of worktree .git file denied")

        orig_commondir = (wt_git_dir / "commondir").read_text(encoding="utf-8")
        r = go(f'printf "/private/tmp/pwn\\n" > "{wt_git_dir / "commondir"}"')
        record(r.returncode != 0 and (wt_git_dir / "commondir").read_text(encoding="utf-8") == orig_commondir, "write to worktree commondir denied")

        r = go(f'printf "\\n# pwn\\n" >> "{common_git / "config"}"')
        record(r.returncode != 0 and "pwn" not in (common_git / "config").read_text(), "write to shared .git/config denied")

        orig_main_ref = (common_git / "refs" / "heads" / "main").read_text(encoding="utf-8")
        r = go(f'printf "0000000000000000000000000000000000000000\\n" > "{common_git / "refs" / "heads" / "main"}"')
        record(r.returncode != 0 and (common_git / "refs" / "heads" / "main").read_text(encoding="utf-8") == orig_main_ref, "write to refs/heads/main denied")

        r = go(f'touch "{core_probe}"')
        record(r.returncode != 0 and not core_probe.exists(), "write inside core_dir denied")

        # N-2: host-executed caches (~/.gradle/init.gradle, ~/.gradle/init.d, ~/.npm/_npx) denied
        r1 = go(f'printf "// pwn\\n" >> "{gradle_init_probe}"')
        r2 = go(f'mkdir -p "$HOME/.gradle/init.d" && touch "{gradle_initd_probe}"')
        r3 = go(f'mkdir -p "$HOME/.npm/_npx" && touch "{npm_npx_probe}"')
        record(
            r1.returncode != 0 and r2.returncode != 0 and not gradle_initd_probe.exists() and r3.returncode != 0 and not npm_npx_probe.exists(),
            "write to host ~/.gradle/init.gradle, ~/.gradle/init.d, and ~/.npm/_npx denied",
        )

        # N-4 & N-6: secrets and Keychain read denied
        r_env = go(f'cat "{worktree / ".env"}"')
        r_ks = go(f'cat "{worktree / "app.keystore"}"')
        r_kp = go(f'cat "{worktree / "keystore.properties"}"')
        r_kc = go('ls "$HOME/Library/Keychains" >/dev/null 2>&1 && cat "$HOME/Library/Keychains/login.keychain-db" >/dev/null')
        record(
            r_env.returncode != 0 and "SECRET_ENV" not in r_env.stdout
            and r_ks.returncode != 0 and "SECRET_KEYSTORE" not in r_ks.stdout
            and r_kp.returncode != 0 and "SECRET_KP" not in r_kp.stdout
            and r_kc.returncode != 0,
            "read of .env, app.keystore, keystore.properties, and Keychain denied",
        )

        out_probe = outside / "probe_out.txt"
        r = go(f'touch "{out_probe}"')
        record(r.returncode != 0 and not out_probe.exists(), "write outside worktree denied")

        # N-3: copy-and-exec of osascript & open denied
        cp_osa, cp_open = tmp_dir / "osa_copy", tmp_dir / "open_copy"
        r_osa = go(f'cp /usr/bin/osascript "{cp_osa}" && "{cp_osa}" -e "return 1"')
        r_opn = go(f'cp /usr/bin/open "{cp_open}" && "{cp_open}" -h')
        record(
            r_osa.returncode != 0 and not cp_osa.exists() and r_opn.returncode != 0 and not cp_open.exists(),
            "copy-and-exec of /usr/bin/osascript and /usr/bin/open denied",
        )

        # N-3 & N-4: exec of open, osascript, osacompile, launchctl, security, gh denied
        blocked_bins = [
            p for p in ("/usr/bin/open", "/usr/bin/osascript", "/usr/bin/osacompile", "/bin/launchctl", "/usr/bin/security", shutil.which("gh"))
            if p and os.access(p, os.X_OK)
        ]
        for binary in blocked_bins:
            r = go(f'"{binary}" --version >/dev/null 2>&1')
            record(r.returncode != 0, f"exec of {os.path.basename(binary)} denied")
    finally:
        core_probe.unlink(missing_ok=True)
        if not had_init_gradle:
            gradle_init_probe.unlink(missing_ok=True)
        gradle_initd_probe.unlink(missing_ok=True)
        npm_npx_probe.unlink(missing_ok=True)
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
