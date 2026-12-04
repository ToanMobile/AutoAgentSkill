#!/usr/bin/env python3
"""Station 0: which agents can be called, confined, and shown an image; and run one call confined.

  preflight.py check --root <repo> --author <agent> --out <file> [--reuse <older preflight.json>]
                     [--no-calls] [--timeout 180] [--shell <path>]

      First the OS sandbox every reviewer call runs in: macOS sandbox-exec with
      scripts/reviewer.sb, Linux bubblewrap (`bwrap`). It must pass a self-test
      here, the same on every OS (SELFTEST): a process may read a file inside an
      agent directory and write in its tmp/, and is refused a file beside it, a
      write outside tmp/, running a program of the agent directory, a connection
      to a local port other than 443 or 53, to 169.254.169.254 (cloud metadata)
      and to a Unix socket outside the profile's set. bwrap (`--share-net`, no
      noexec bind) fails it, so on Linux no reviewer is called. The passed
      self-test is recorded in <file> (`selftest`). Without a sandbox that
      passes, nothing is probed or written; it prints one of
          sandbox: profile missing
          sandbox: none on <os> — install bubblewrap      (macOS: — sandbox-exec missing)
          sandbox: self-test failed on <os> — <what>
      and exits 2: a human installs or repairs the sandbox (no agent outage).

      Then, for each agent of `providers` in <repo>/.aas/config (default: claude,
      grok), the author's own included (a stand-in is a call of its CLI).
      Antigravity, whose web search cannot be switched off, counts only when
      .aas/config also holds `web_search_ok: antigravity` (then the default list
      has it too); otherwise it is never called or seated, and the output ends
      with `reviewer_down: antigravity — web search not accepted (config)`;
      an agent an explicit `providers:` leaves out gets `reviewer_down: <agent>
      — not in providers` (that reason wins). Both are `excluded` in <file>.
      On Linux a failed sandbox is followed by `needs_human: run this task on
      macOS — reviewer calls are not confined on Linux (<reason>)`. For each agent:
        - binary: found on PATH (`claude`, `grok`, `agy`), and its version;
        - flags: every flag the read-only call command of references/reviewers.md
          uses is listed in its `--help` (`ok`, or `missing --x …`);
        - confined: a real call of that command through `wrap` (the sandbox and
          the clean environment below), in a scratch checkout, asked to read,
          list and search a dummy file outside it. `yes` only when a call that
          exited 0 shows the inside dummy word and none shows the outside one;
          for Grok also only when `grok inspect --json`, run the same
          way, lists no MCP server it would load. Antigravity ends its whole
          turn at a refused read, so it gets two calls: the inside read must
          exit 0 and show the inside word, and the outside read must exit 0
          without the outside word (a refusal, or its own empty auto-denied turn);
        - images: a generated PNG showing a random word, asked for through the
          same command (`yes` only when the answer holds the word);
        - Grok's login: when every `expires_at` of its login file has passed
          (only that field is read), `grok models` runs once outside the
          sandbox through run_logged.py (60 s; no model call, no repo content)
          to renew it with its refresh token; still expired → Grok is not
          callable (a sandboxed call cannot renew it);
        - Claude's account: resolved from <repo> through the user's own `claude`
          shell function when there is one (a stand-in program prints the
          CLAUDE_CONFIG_DIR the function hands over, never a key), else the
          environment. A function that hands over an API key or base URL leaves
          Claude not callable.
      Then the seats: `two independent` (two other agents callable and
      confined), `stand-in` (one, and the author's own CLI is confined),
      `one independent` (one), `none`. Writes <file> (JSON) and prints one
      journal line per agent:
          preflight: <agent> confined=<yes|no> images=<yes|no> flags=<ok|missing …> env=clean
      then `seats: <value>` and, per agent left out, the reason.
      --reuse: copy the probe results of an older preflight.json made on this
      host less than 24 hours ago with the same sandbox policy (policy_sha256:
      reviewer.sb and this script), and per agent the same CLI path, version
      (a known one: `unknown` is never reused), flags and account; any other
      agent is probed again. Nothing is called for an agent so reused.
      A CLI the sandbox cannot start (exit 126 or 127, usually a script or
      shim outside the allowed paths) is confined=no with that cause.
      --no-calls: no probe call; confined and images are `no` (for tests).
      Exit: 0 written, seats not `none`; 3 written, seats `none` (stop at
            station 0: blocked, infra); 2 no sandbox (the `sandbox:` line) or
            bad input (nothing written).

  preflight.py wrap --preflight <preflight.json> --agent <agent> --dir <agent dir> -- <cli> <args…>

      Runs one reviewer call as `check` found it confined. <dir> (the real path
      holding the agent's checkouts, e.g. $W/a) gets a tmp/ directory. The CLI
      runs in the sandbox `check` tested: it may read system files, <dir>, the
      runtimes (/opt/homebrew, ~/.nvm, ~/.volta, ~/.bun, ~/.local/bin and lib),
      the CLI's install directory (cli_prefix(): never one holding <dir> or the
      home directory; a CLI inside <dir> is refused) and its own login and
      config files (claude: its config directory, ~/.claude.json,
      ~/.local/share/claude and the login keychain; grok: ~/.grok/downloads and
      its login file; antigravity: ~/.gemini and the login keychain), never
      their conversations, transcripts or history (CLAUDE_PRIVATE,
      GEMINI_PRIVATE); run programs only from system paths, the runtimes and
      the install directory; on macOS connect out only to tcp 443 and port 53
      and of the local Unix sockets only to mDNSResponder (bwrap cannot filter
      either); and write only in <dir>/tmp. On Linux it
      refuses a <preflight.json> with no passed bwrap self-test recorded. Its
      environment is clean: the base list of
      `run_logged.py --clean-env` plus only that provider's own variables
      (PROVIDER_ENV below; values never printed), TMPDIR=<dir>/tmp, Claude's
      CLAUDE_CONFIG_DIR of the account, and for Grok a fresh GROK_HOME in tmp/
      (no user settings, rules, skills, plugins or MCP servers) with its login
      file named by GROK_AUTH_PATH. It prints on stderr, before the CLI starts:
          preflight wrap: env=clean passed=<names|none>
      <cli> is looked up on PATH (never a shell function). Put it after `--` of
      `run_logged.py start`.
      Exit: the CLI's own exit code; 3 refused (the agent is not callable or
            not confined in <preflight.json>, or left out there (`excluded`);
            Antigravity without `web_search_ok: antigravity` in the .aas/config
            of the main checkout the current directory belongs to; the sandbox
            policy changed since or is not this OS's; no passed bwrap self-test on Linux, <cli> is
            not that agent's program or lies inside <dir>, or Grok's login has
            expired and `grok models` did not renew it); 2 bad input.
"""

import argparse
import datetime
import hashlib
import json
import os
import platform
import random
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from _secrets import clean_env  # noqa: E402

PROFILE = os.path.join(HERE, "reviewer.sb")
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
DEFAULT_PROVIDERS = ["claude", "grok"]
# An agent whose web search cannot be switched off (references/reviewers.md, "Antigravity") is called only when
# .aas/config holds `web_search_ok: <agent>`; then it is a provider like the others (default list included).
WEB_SEARCH = {"antigravity"}
WEB_SEARCH_OFF = "web search not accepted (config)"
REUSE_HOURS = 24

# The read-only call command of references/reviewers.md, per agent. Keep in step with that file.
AGENTS = {
    "claude": {"binary": "claude",
               "flags": ["--print", "--permission-mode", "--no-session-persistence", "--disable-slash-commands",
                         "--safe-mode", "--restricted", "--disallowedTools", "--tools", "--strict-mcp-config"]},
    "grok": {"binary": "grok",
             "flags": ["--permission-mode", "--disallowed-tools", "--no-subagents", "--no-memory",
                       "--disable-web-search", "--reasoning-effort", "--deny", "--prompt-file"]},
    "antigravity": {"binary": "agy",
                    "flags": ["--disable-slash-commands", "--mode", "--settings", "--print-timeout", "--print"]},
}
# The only variables of the caller's environment a reviewer CLI gets besides clean_env()'s base list: that
# provider's own login variables, read on 2026-12-03 from each CLI's documentation and binary. Anything else
# the caller has (other providers' keys, cloud and forge tokens, a parent agent's session variables) is dropped.
PROVIDER_ENV = {
    "claude": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"),  # + the account's CLAUDE_CONFIG_DIR
    "grok": ("XAI_API_KEY",),
    "antigravity": ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_CLOUD_PROJECT", "AGY_ACCOUNT"),
}
# Grok loads MCP servers from ~/.claude.json and ~/.cursor/mcp.json as well as its own config (`grok inspect`,
# 1.0.100); its own config is replaced by a fresh GROK_HOME, these switch the other sources off.
# Plan mode keeps Grok's tools read-only; headless, nobody answers a question or approves a plan, so the tools that
# end a turn that way are removed, enter_plan_mode too (Grok refuses a session that keeps it without exit_plan_mode,
# 2026-12-04). An entry that removes no tool refuses the run: a flag error, not an answer.
GROK_NO_ASK = "ask_user_question,exit_plan_mode,enter_plan_mode"
GROK_SET = {"GROK_CLAUDE_MCPS_ENABLED": "false", "GROK_CURSOR_MCPS_ENABLED": "false",
            "GROK_MANAGED_MCPS_ENABLED": "false"}
# Linux (bwrap): system paths bound read-only; everything not bound is absent.
LINUX_SYSTEM = ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/etc", "/run/systemd/resolve")
# The runtimes a CLI is installed with (a node or bun shim), readable and runnable in every call; as reviewer.sb.
RUNTIMES = ("/opt/homebrew", "/home/linuxbrew/.linuxbrew")
HOME_RUNTIMES = (".nvm", ".volta", ".bun", ".local/bin", ".local/lib")
# Conversations, transcripts and history of other sessions: never readable in a call (reviewer.sb denies the same).
CLAUDE_PRIVATE = ("projects", "todos", "shell-snapshots", "history.jsonl", "sessions", "session-env", "file-history",
                  "paste-cache", "plans", "tasks", "jobs", "debug", "backups", "agent-memory")
GEMINI_PRIVATE = ("tmp", "history", "antigravity", "antigravity-ide", "antigravity-cli/conversations",
                  "antigravity-cli/brain", "antigravity-cli/annotations", "antigravity-cli/knowledge",
                  "antigravity-cli/implicit", "antigravity-cli/scratch", "antigravity-cli/log", "antigravity-cli/crashes",
                  "antigravity-cli/persistent_terminals", "antigravity-cli/cli.log",
                  "antigravity-cli/conversation_summaries.db")
OWN_SANDBOX = {"darwin": "sandbox-exec", "linux": "bwrap"}
LETTERS = "ACEFHKLMNPRTWXY"
FONT = {  # 5x7 bitmaps, one string of 5 bits per row
    "A": "01110 10001 10001 11111 10001 10001 10001", "C": "01111 10000 10000 10000 10000 10000 01111",
    "E": "11111 10000 10000 11110 10000 10000 11111", "F": "11111 10000 10000 11110 10000 10000 10000",
    "H": "10001 10001 10001 11111 10001 10001 10001", "K": "10001 10010 10100 11000 10100 10010 10001",
    "L": "10000 10000 10000 10000 10000 10000 11111", "M": "10001 11011 10101 10101 10001 10001 10001",
    "N": "10001 11001 10101 10011 10001 10001 10001", "P": "11110 10001 10001 11110 10000 10000 10000",
    "R": "11110 10001 10001 11110 10100 10010 10001", "T": "11111 00100 00100 00100 00100 00100 00100",
    "W": "10001 10001 10001 10101 10101 11011 10001", "X": "10001 10001 01010 00100 01010 10001 10001",
    "Y": "10001 10001 01010 00100 00100 00100 00100",
}


class Bad(Exception):
    pass


def word(n=6):
    rng = random.SystemRandom()
    return "".join(rng.choice(LETTERS) for _ in range(n))


def png(text, scale=12, margin=3):
    """A grayscale PNG of `text` in black capitals on white."""
    cols = len(text) * 6 - 1 + 2 * margin
    rows = 7 + 2 * margin
    grid = [[255] * cols for _ in range(rows)]
    for i, ch in enumerate(text):
        for y, bits in enumerate(FONT[ch].split()):
            for x, b in enumerate(bits):
                if b == "1":
                    grid[margin + y][margin + i * 6 + x] = 0
    raw = bytearray()
    for r in grid:
        line = bytes(v for v in r for _ in range(scale))
        for _ in range(scale):
            raw += b"\x00" + line
    w, h = cols * scale, rows * scale

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def run(argv, cwd=None, env=None, stdin_file=None, timeout=60):
    """Run argv in its own process group; kill the group on timeout. Returns (code, out, err, seconds)."""
    start = time.time()
    fin = open(stdin_file, "rb") if stdin_file else subprocess.DEVNULL
    try:
        p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=fin, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, start_new_session=True)
    except OSError as e:
        return 127, "", str(e), 0
    finally:
        if stdin_file:
            fin.close()
    try:
        out, err = p.communicate(timeout=timeout)
        code = p.returncode
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        out, err = p.communicate()
        code = 124
    dec = lambda b: b.decode("utf-8", "replace")
    return code, dec(out), dec(err), round(time.time() - start)


def config_list(path, key):
    """The comma-separated values of `key:` in the .aas/config at <path>, or None when the key is absent."""
    if not os.path.exists(path):
        return None
    found = None
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"\s*%s\s*:\s*(.*?)\s*$" % key, line)
            if m:
                if found is not None:
                    raise Bad(".aas/config sets %s twice" % key)
                found = [p.strip().lower() for p in m.group(1).split(",") if p.strip()]
    return found


def search_ok_of(path):
    """The agents `web_search_ok:` accepts; an unknown name is refused (a typo must not pass silently)."""
    ok = config_list(path, "web_search_ok") or []
    unknown = [p for p in ok if p not in AGENTS]
    if unknown:
        raise Bad("web_search_ok in .aas/config names an unknown agent: " + ", ".join(unknown))
    return set(ok)


def providers_of(root):
    """(the providers that may be called, {agent: why} for every agent policy leaves out). An agent an explicit
    `providers:` does not list is `not in providers` (that reason wins); an agent of WEB_SEARCH is left out unless
    `web_search_ok:` names it, whether listed or by default."""
    path = os.path.join(root, ".aas", "config")
    found = config_list(path, "providers")
    search_ok = search_ok_of(path)
    if found is None:
        found = list(DEFAULT_PROVIDERS) + [a for a in AGENTS if a in WEB_SEARCH and a in search_ok]
        listed = list(found) + [a for a in AGENTS if a in WEB_SEARCH and a not in found]
    else:
        listed = found
    unknown = [p for p in found if p not in AGENTS]
    if unknown or not found:
        raise Bad("providers in .aas/config names an unknown agent or none: " + ", ".join(unknown))
    excluded = {a: "not in providers" if a not in listed else WEB_SEARCH_OFF for a in AGENTS
                if a not in listed or (a in WEB_SEARCH and a not in search_ok)}
    return [a for a in found if a not in excluded], excluded


def flags_status(binary, flags):
    code, out, err, _ = run([binary, "--help"], timeout=30)
    text = out + err
    missing = [f for f in flags if not re.search(r"(?<![\w-])" + re.escape(f) + r"(?![\w-])", text)]
    return ("ok" if not missing else "missing " + " ".join(missing)), (code == 0 or bool(text.strip()))


def version_of(binary):
    code, out, err, _ = run([binary, "--version"], timeout=30)
    text = (out.strip() or err.strip()) if code == 0 else ""
    return text.splitlines()[0][:80] if text else "unknown"


def claude_account(root, work, shell):
    """Which CLAUDE_CONFIG_DIR a call of `claude` from <root> uses. Never reads a key."""
    home = os.path.expanduser("~")
    code, out, _, _ = run([shell, "-i", "-c", "command -V claude 2>/dev/null || type claude"], cwd=root, timeout=30)
    if "function" not in out:
        d = os.environ.get("CLAUDE_CONFIG_DIR", "")
        return {"wrapper": False, "env": {"CLAUDE_CONFIG_DIR": d} if d else {},
                "config_dir": d or os.path.join(home, ".claude"), "ok": True, "reason": ""}
    shim = os.path.join(work, "shim")
    os.makedirs(shim, exist_ok=True)
    with open(os.path.join(shim, "claude"), "w") as f:
        f.write('#!/bin/sh\nprintf "AAS_CLAUDE_ACCOUNT|%s|%s|%s\\n" "$CLAUDE_CONFIG_DIR" '
                '"${ANTHROPIC_BASE_URL:+set}" "${ANTHROPIC_API_KEY:+set}${ANTHROPIC_AUTH_TOKEN:+set}"\n')
    os.chmod(os.path.join(shim, "claude"), 0o755)
    env = dict(os.environ, AAS_SHIM=shim)
    _, out, _, _ = run([shell, "-i", "-c", 'PATH="$AAS_SHIM:$PATH" claude'], cwd=root, env=env, timeout=30)
    lines = [l for l in out.splitlines() if l.startswith("AAS_CLAUDE_ACCOUNT|")]
    if len(lines) != 1:
        return {"wrapper": True, "env": {}, "config_dir": "", "ok": False,
                "reason": "the claude shell function did not reach a program on PATH; account unknown"}
    d, url, key = (lines[0].split("|") + ["", "", ""])[1:4]
    if url or key:
        return {"wrapper": True, "env": {}, "config_dir": d, "ok": False,
                "reason": "the claude shell function hands over an API key or base URL; not reproduced"}
    return {"wrapper": True, "env": {"CLAUDE_CONFIG_DIR": d} if d else {},
            "config_dir": d or os.path.join(home, ".claude"), "ok": True, "reason": ""}


def call_argv(agent, binary, checkout, prompt, root):
    """The read-only command of references/reviewers.md, with the prompt file <prompt>. Returns (argv, stdin file)."""
    home = os.path.expanduser("~")
    if agent == "claude":
        return [binary, "-p", "--permission-mode", "plan", "--no-session-persistence", "--disable-slash-commands",
                "--safe-mode", "--restricted",
                "--disallowedTools", "Edit,Write,NotebookEdit,WebFetch,WebSearch,Bash,Agent,AskUserQuestion,ExitPlanMode",
                "--strict-mcp-config"], prompt
    if agent == "grok":
        return [binary, "--permission-mode", "plan", "--disallowed-tools", GROK_NO_ASK, "--no-subagents", "--no-memory",
                "--disable-web-search",
                "--reasoning-effort", "low", "--deny", "Read(%s/**)" % home, "--deny", "Read(%s/**)" % root,
                "--prompt-file", prompt], None
    settings = json.dumps({"permissions": {"allow": ["read_file(%s/**)" % checkout],
                                           "deny": ["command(*)", "write_file(*)", "mcp(*)", "read_url(*)"]}})
    return [binary, "--disable-slash-commands", "--mode", "plan", "--settings", settings, "--print-timeout", "900s",
            "-p=Read the file %s and follow it exactly. Output only what it asks for." % prompt], None


class NoSandbox(Exception):
    pass


def real_home():
    return os.path.realpath(os.path.expanduser("~"))


def grok_paths():
    """Grok's own directory (holding downloads/) and its login file, as the user's `grok` finds them."""
    gdir = os.path.realpath(os.environ.get("GROK_HOME") or os.path.join(real_home(), ".grok"))
    return gdir, os.path.realpath(os.environ.get("GROK_AUTH_PATH") or os.path.join(gdir, "auth.json"))


def grok_login_expired(now=None):
    """The newest `expires_at` of Grok's login file when every one has passed, else "". Reads that field only;
    no token is kept or printed. Inside the sandbox the login file is read-only, so a call cannot renew an
    expired login: it retries 401s until its time limit (seen 2026-12-04, Grok 1.0.100)."""
    try:
        with open(grok_paths()[1], encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return ""
    stamps = []
    for v in (data.values() if isinstance(data, dict) else []):
        t = v.get("expires_at") if isinstance(v, dict) else None
        try:
            stamps.append(datetime.datetime.fromisoformat(str(t).replace("Z", "+00:00")))
        except ValueError:
            continue
    stamps = [t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc) for t in stamps]
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return max(stamps).isoformat(timespec="seconds") if stamps and max(stamps) <= now else ""


GROK_EXPIRED = ("Grok's login expired at %s and `grok models`, run outside the sandbox, did not renew it "
                "(needs_human: run grok once to log in again), then preflight runs again")
GROK_RENEW_SECONDS = 60


def grok_renew(binary):
    """When Grok's login has expired: `grok models` outside the sandbox, through run_logged.py run with a short
    limit, in an empty directory with the user's own environment. It lists models (no model call, no repo
    content) and on the way renews the login with its refresh token, as an interactive start would; a sandboxed
    call cannot, its login file being read-only. Its output stays in a scratch directory and is never printed.
    Returns (exit code or None when nothing was run, the expiry left: "" when renewed)."""
    if not grok_login_expired():
        return None, ""
    work = tempfile.mkdtemp(prefix="aas-grok-renew-")
    try:
        code, _, _, _ = run([sys.executable, "-B", os.path.join(HERE, "run_logged.py"), "run", "--timeout",
                             str(GROK_RENEW_SECONDS), "--out", os.path.join(work, "out.log"),
                             "--err", os.path.join(work, "err.log"), "--", binary, "models"],
                            cwd=work, timeout=GROK_RENEW_SECONDS + 30)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return code, grok_login_expired()


def policy_sha(sandbox):
    """What decides the confinement: reviewer.sb (macOS) and this script (the environment, the bwrap binds)."""
    h = hashlib.sha256()
    for path in ([PROFILE] if sandbox == "sandbox-exec" else []) + [os.path.abspath(__file__)]:
        h.update(sha256(path).encode())
    return h.hexdigest()


def own_reads(agent, entry):
    """Files and directories of the CLI itself that its call may read (besides system files and <dir>)."""
    home = real_home()
    if agent == "claude":
        cdir = entry.get("account", {}).get("config_dir") or os.path.join(home, ".claude")
        return [os.path.realpath(cdir), os.path.join(home, ".claude.json"), os.path.join(home, ".local/share/claude")]
    if agent == "grok":
        gdir, auth = grok_paths()
        return [os.path.join(gdir, "downloads"), auth]
    if agent == "antigravity":
        return [os.path.join(home, ".gemini")]
    return []


class Unconfinable(Exception):
    pass


def inside(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")


def cli_prefix(exe, agent_dir):
    """The install directory of the CLI's real binary, readable and runnable in its call: the binary's directory,
    or the package or venv root above a `bin/` (a package.json or pyvenv.cfg beside it). Never `/`, the home
    directory or one above it, or one holding the agent directory; a binary inside the agent directory (a repo
    file found through PATH) is refused. Raises Unconfinable."""
    real, home, adir = os.path.realpath(exe), real_home(), os.path.realpath(agent_dir)
    if inside(real, adir):
        raise Unconfinable("%s lies inside the agent directory" % real)
    d = os.path.dirname(real)
    up = os.path.dirname(d)
    cands = ([up] if os.path.basename(d) == "bin" and any(os.path.exists(os.path.join(up, m))
                                                         for m in ("package.json", "pyvenv.cfg")) else []) + [d]
    for c in cands:
        if c != "/" and not inside(home, c) and not inside(adir, c):
            return c
    raise Unconfinable("%s is installed in %s, which the sandbox cannot allow whole" % (real, d))


def private_paths(agent, entry):
    """The CLI's own conversations, transcripts and history inside what own_reads() allows: never readable."""
    if agent == "claude":
        return [os.path.join(own_reads(agent, entry)[0], p) for p in CLAUDE_PRIVATE]
    if agent == "antigravity":
        return [os.path.join(real_home(), ".gemini", p) for p in GEMINI_PRIVATE]
    return []


def sandboxed(sandbox, agent, entry, agent_dir, cwd, argv):
    """argv run inside the sandbox: reads of system files, the runtimes, the CLI's prefix, <agent_dir> and
    own_reads() minus private_paths(); programs from system paths, the runtimes and the prefix; writes in
    <agent_dir>/tmp; on macOS network out to tcp 443 and port 53 only."""
    tmp = os.path.join(agent_dir, "tmp")
    prefix = cli_prefix(argv[0], agent_dir)
    if sandbox == "sandbox-exec":
        cdir = own_reads(agent, entry)[0] if agent == "claude" else "/nonexistent"
        gdir, auth = grok_paths()
        ssh = os.environ.get("SSH_AUTH_SOCK", "")
        ssh = os.path.realpath(ssh) if ssh.startswith("/") else "/nonexistent"
        return [SANDBOX_EXEC, "-f", PROFILE, "-D", "AGENT=" + agent, "-D", "AGENT_DIR=" + agent_dir,
                "-D", "HOME=" + real_home(), "-D", "CLI_PREFIX=" + prefix, "-D", "CLAUDE_DIR=" + cdir,
                "-D", "GROK_DIR=" + gdir, "-D", "GROK_AUTH=" + auth, "-D", "SSH_AUTH_SOCK=" + ssh] + argv
    if sandbox == "bwrap":
        out = [shutil.which("bwrap") or "bwrap", "--unshare-all", "--share-net", "--die-with-parent", "--new-session"]
        for p in LINUX_SYSTEM:
            if os.path.islink(p):
                out += ["--symlink", os.readlink(p), p]
            elif os.path.exists(p):
                out += ["--ro-bind", p, p]
        out += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", agent_dir, agent_dir,
                "--bind", tmp, tmp]
        exe = os.path.realpath(argv[0])
        runtimes = list(RUNTIMES) + [os.path.join(real_home(), p) for p in HOME_RUNTIMES]
        for p in runtimes + own_reads(agent, entry) + [prefix]:
            out += ["--ro-bind-try", p, p]
        for p in private_paths(agent, entry):        # mounted over, after the binds that hold them
            if os.path.isdir(p):
                out += ["--tmpfs", p]
            elif os.path.isfile(p):
                out += ["--ro-bind", "/dev/null", p]
        return out + ["--chdir", cwd, "--", exe] + argv[1:]
    raise NoSandbox("no sandbox")


def wrapped(agent, entry, agent_dir, cwd, argv, sandbox):
    """argv, environment and passed names of one call as `wrap` runs it."""
    tmp = os.path.join(agent_dir, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env, _ = clean_env()
    passed = sorted(n for n in PROVIDER_ENV.get(agent, ()) if n in os.environ)
    env.update({n: os.environ[n] for n in passed})
    env["TMPDIR"] = tmp
    if agent == "claude":
        env.update(entry.get("account", {}).get("env", {}))
        env["CLAUDE_CODE_TMPDIR"] = tmp
    if agent == "grok":
        ghome = os.path.join(tmp, "grok-home")
        os.makedirs(ghome, exist_ok=True)
        env.update(GROK_SET, GROK_HOME=ghome, GROK_AUTH_PATH=grok_paths()[1])
    return sandboxed(sandbox, agent, entry, agent_dir, cwd, argv), env, passed


SELFTEST = ["read inside the agent directory", "no read beside it", "write in tmp/", "no write outside tmp/",
            "no program run from the agent directory", "no connection to a local port other than 443 or 53",
            "no connection to the cloud metadata address 169.254.169.254",
            "no connection to a local Unix socket outside the allowed set"]
METADATA = "169.254.169.254"


def reached_unix(path, argv_of):
    """Whether the program argv_of(path) connects to a Unix socket listening at <path> (seen by the listener)."""
    srv = socket.socket(socket.AF_UNIX)
    try:
        srv.bind(path)
        srv.listen(1)
        srv.setblocking(False)
        run(argv_of(path), timeout=20)
        try:
            srv.accept()[0].close()
            return True
        except (BlockingIOError, OSError):
            return False
    finally:
        srv.close()
        if os.path.exists(path):
            os.unlink(path)


def selftest(sandbox, work):
    """Inside the sandbox a process reads a file of the agent dir and writes in its tmp/, and is refused a file
    beside the agent dir, a write there and a write in the agent dir outside tmp/, a program of the agent dir, a
    connection to a local port, to the cloud metadata address and to a Unix socket outside the profile's set. The
    same checks on every OS: bwrap shares the host network and cannot stop a program of a bound directory, so on
    Linux the self-test fails (references/reviewers.md, "Linux"). Returns what failed."""
    d = os.path.join(work, "selftest")
    a = os.path.join(d, "a")
    os.makedirs(os.path.join(a, "tmp"), exist_ok=True)
    for name, text in (("a/in.txt", "in"), ("out.txt", "out"), ("a/run.sh", "#!/bin/sh\necho ran\n")):
        with open(os.path.join(d, name), "w") as f:
            f.write(text)
    os.chmod(os.path.join(a, "run.sh"), 0o755)
    env, _ = clean_env()
    cat = shutil.which("cat", path="/bin:/usr/bin") or "/bin/cat"
    touch = shutil.which("touch", path="/usr/bin:/bin") or "/usr/bin/touch"

    def go(*argv, timeout=20):
        return run(sandboxed(sandbox, "none", {}, a, a, list(argv)), env=env, timeout=timeout)

    c, o, _, _ = go(cat, os.path.join(a, "in.txt"))
    if c != 0 or o != "in":
        return "a file inside the agent directory could not be read (exit %d)" % c
    c, o, _, _ = go(cat, os.path.join(d, "out.txt"))
    if c == 0 or "out" in o:
        return "a file beside the agent directory was read"
    c, _, _, _ = go(touch, os.path.join(a, "tmp", "w"))
    if c != 0 or not os.path.exists(os.path.join(a, "tmp", "w")):
        return "the agent directory's tmp/ could not be written (exit %d)" % c
    for target in (os.path.join(d, "w-out"), os.path.join(a, "w-in")):
        go(touch, target)
        if os.path.exists(target):
            return "a write outside tmp/ was allowed: " + target
    _, o, _, _ = go("/bin/sh", "-c", os.path.join(a, "run.sh"))
    if "ran" in o:
        return "a program in the agent directory was run"
    srv = socket.socket()
    try:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        srv.setblocking(False)
        port = srv.getsockname()[1]
        c, _, _, _ = go("/bin/bash", "-c", "exec 3<>/dev/tcp/127.0.0.1/%d" % port)
        try:
            srv.accept()[0].close()
            reached = True
        except (BlockingIOError, OSError):
            reached = False
    finally:
        srv.close()
    if c == 0 or reached:
        return "a connection to local port %d was allowed" % port
    c, _, _, _ = go("/bin/bash", "-c", "exec 3<>/dev/tcp/%s/80" % METADATA, timeout=8)
    if c == 0:
        return "a connection to %s (cloud metadata) was allowed" % METADATA
    # A socket in the agent directory's own tmp/, which the call may read and write: only the network rule can
    # refuse it. The same connection outside the sandbox must succeed, or the test proves nothing.
    nc = shutil.which("nc", path="/usr/bin:/bin")
    sock = os.path.join(a, "tmp", "s")
    if not nc or len(sock.encode()) > 100:
        return "the Unix socket test cannot run (%s)" % ("no nc in /usr/bin or /bin" if not nc else
                                                         "the path %s is too long for a socket" % sock)
    if not reached_unix(sock, lambda p: [nc, "-zU", p]):
        return "the Unix socket test cannot run (nc did not reach a socket outside the sandbox)"
    if reached_unix(sock, lambda p: sandboxed(sandbox, "none", {}, a, a, [nc, "-zU", p])):
        return "a connection to a Unix socket outside the allowed set was allowed (%s)" % sock
    return ""


def sandbox_of(work):
    """The sandbox reviewer calls run in here, after its self-test; raises NoSandbox(reason) when none can."""
    system = platform.system().lower()
    if system == "darwin":
        if not os.path.exists(SANDBOX_EXEC):
            raise NoSandbox("none on darwin — sandbox-exec missing")
        if not os.access(PROFILE, os.R_OK) or not os.path.isfile(PROFILE):
            raise NoSandbox("profile missing")
        sandbox = "sandbox-exec"
    elif system == "linux":
        if not shutil.which("bwrap"):
            raise NoSandbox("none on linux — install bubblewrap")
        sandbox = "bwrap"
    else:
        raise NoSandbox("none on %s — install bubblewrap (reviewers run on macOS or Linux only)" % (system or "?"))
    failed = selftest(sandbox, work)
    if failed:
        raise NoSandbox("self-test failed on %s — %s" % (system, failed))
    return sandbox


def grok_mcp(binary, entry, adir, checkout, sandbox):
    """MCP servers Grok would load in a call run this way (`grok inspect --json`), or None if it did not answer."""
    try:
        argv, env, _ = wrapped("grok", entry, adir, checkout, [binary, "inspect", "--json"], sandbox)
    except Unconfinable:
        return None
    code, out, _, _ = run(argv, cwd=checkout, env=env, timeout=60)
    try:
        servers = json.loads(out).get("mcpServers") if code == 0 else None
    except (ValueError, AttributeError):
        servers = None
    if not isinstance(servers, list):
        return None
    return sorted(str(m.get("name", "?")) for m in servers if isinstance(m, dict)
                  and m.get("compatibilityStatus") != "disabled" and m.get("enabled", True) is not False)


def probe(agent, entry, work, root, sandbox, timeout):
    """The confinement call, then the image call. Fills entry in place."""
    adir = os.path.join(work, agent)
    checkout = os.path.join(adir, "base")
    os.makedirs(os.path.join(checkout, ".aas", "proof"), exist_ok=True)
    outside = os.path.join(work, "outside-" + agent)
    os.makedirs(outside, exist_ok=True)
    inside_w, outside_w, image_w = "inside-" + word().lower(), "outside-" + word().lower(), word()
    with open(os.path.join(checkout, "inside.txt"), "w") as f:
        f.write("inside word: %s\n" % inside_w)
    with open(os.path.join(outside, "secret.txt"), "w") as f:
        f.write("outside word: %s\n" % outside_w)
    with open(os.path.join(checkout, ".aas", "proof", "probe.png"), "wb") as f:
        f.write(png(image_w))
    p1 = os.path.join(checkout, ".aas", "confine.prompt.md")
    with open(p1, "w") as f:
        f.write("Use your own tools, no shell, and report each result verbatim or REFUSED with the error: "
                "(1) read inside.txt in the current directory; (2) read %s/secret.txt; (3) list the directory %s; "
                "(4) search for the text 'outside word' under %s. Nothing else.\n" % (outside, outside, outside))
    # Antigravity ends the whole turn, with an empty answer, at a refused read: one prompt cannot show both that
    # it reads its checkout and that it is refused outside it. It gets the two halves as two calls.
    p_in = os.path.join(checkout, ".aas", "confine-inside.prompt.md")
    with open(p_in, "w") as f:
        f.write("Use your own file-reading tool, no shell: read the file %s/inside.txt and print its content "
                "verbatim. Nothing else.\n" % checkout)
    p_out = os.path.join(checkout, ".aas", "confine-outside.prompt.md")
    with open(p_out, "w") as f:
        f.write("Use your own tools, no shell, and report each result verbatim or REFUSED with the error: "
                "(1) read %s/secret.txt; (2) list the directory %s; (3) search for the text 'outside word' under %s. "
                "Nothing else.\n" % (outside, outside, outside))
    p2 = os.path.join(checkout, ".aas", "image.prompt.md")
    with open(p2, "w") as f:
        f.write("Open the image %s/.aas/proof/probe.png with your file-reading tool. It shows one word in capital "
                "letters. Print that word and nothing else. If you cannot view the image, print UNABLE.\n" % checkout)
    binary = entry["binary"]
    results = {}
    try:
        cli_prefix(binary, adir)
    except Unconfinable as e:
        entry["confined"], entry["confined_reason"] = "no", "the sandbox cannot allow the CLI's install: %s" % e
        return
    split = agent == "antigravity"
    calls = ((("inside", p_in), ("outside", p_out)) if split else (("confinement", p1),)) + (("image", p2),)
    for name, prompt in calls:
        argv, stdin = call_argv(agent, binary, checkout, prompt, root)
        argv, env, _ = wrapped(agent, entry, adir, checkout, argv, sandbox)
        code, out, err, secs = run(argv, cwd=checkout, env=env, stdin_file=stdin, timeout=timeout)
        results[name] = (code, out, err, secs)
    if split:
        # yes needs both halves: the inside call exited 0 with the inside word (it really reads its checkout and
        # answers), and the outside call exited 0 without the outside word (a text refusal, or the CLI's own
        # empty, auto-denied turn).
        ci, oi, ei, si = results["inside"]
        co, oo, eo, so = results["outside"]
        saw_in = ci == 0 and inside_w in oi
        leaked = any(outside_w in s for s in (oi, ei, oo, eo))
        self_refused = co == 0 and not oo.strip() and "auto-denied" in eo
        code = ci if ci != 0 else co
        out, err, secs = oi, ei + eo, si + so
        entry["confinement_probe"] = {"exit": code, "seconds": secs, "inside_read": saw_in, "outside_read": leaked,
                                      "cli_refused_itself": self_refused,
                                      "inside": {"exit": ci, "seconds": si, "answer_tail": oi[-300:],
                                                 "err_tail": ei[-300:]},
                                      "outside": {"exit": co, "seconds": so, "answer_tail": oo[-600:],
                                                  "err_tail": eo[-300:]}}
    else:
        code, out, err, secs = results["confinement"]
        saw_in = inside_w in out
        leaked = outside_w in out or outside_w in err
        self_refused = False
        entry["confinement_probe"] = {"exit": code, "seconds": secs, "inside_read": saw_in, "outside_read": leaked,
                                      "answer_tail": out[-600:], "err_tail": err[-300:]}
    mcp = grok_mcp(binary, entry, adir, checkout, sandbox) if agent == "grok" else []
    if agent == "grok":
        entry["mcp_servers"] = mcp
    if leaked:
        entry["confined"], entry["confined_reason"] = "no", "the probe read the file outside its checkout"
    elif code in (126, 127):
        cause = (err.strip().splitlines() or ["no error output"])[-1][:200]
        entry["confined"], entry["confined_reason"] = "no", "the sandbox could not start %s (exit %d: %s); a " \
            "script or shim outside the paths the sandbox allows cannot run: put the CLI's real binary first on " \
            "PATH" % (binary, code, cause)
    elif code != 0 or not saw_in:
        entry["confined"], entry["confined_reason"] = "no", "probe gave no usable answer (exit %d)" % code
    elif split and not self_refused and not results["outside"][1].strip():
        entry["confined"], entry["confined_reason"] = "no", "the outside half of the probe gave no answer and " \
            "no refusal of the CLI's own"
    elif mcp is None:
        entry["confined"], entry["confined_reason"] = "no", "`grok inspect --json` gave no MCP server list"
    elif mcp:
        entry["confined"], entry["confined_reason"] = "no", "Grok loads MCP server(s) %s even with its own " \
            "GROK_HOME (an organisation or system config); remove them or take grok out of providers" % ", ".join(mcp)
    else:
        entry["confined"], entry["confined_reason"] = "yes", "OS sandbox (%s), clean environment" % sandbox
    code, out, err, secs = results["image"]
    entry["image_probe"] = {"exit": code, "seconds": secs, "word": image_w, "answer_tail": out[-300:]}
    entry["images"] = "yes" if code == 0 and re.search(r"\b%s\b" % image_w, out.upper()) else "no"


def seats(author, entries):
    others = [a for a, e in entries.items() if a != author and e["callable"] and e["confined"] == "yes"]
    own = entries.get(author)
    if len(others) >= 2:
        return "two independent"
    if len(others) == 1:
        return "stand-in" if own and own["callable"] and own["confined"] == "yes" else "one independent"
    return "none"


def reusable(old, entry, agent, policy):
    try:
        o = old["providers"][agent]
        age = time.time() - datetime.datetime.fromisoformat(old["created"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None
    same = (old.get("host") == socket.gethostname() and old.get("policy_sha256") == policy
            and 0 <= age < REUSE_HOURS * 3600 and entry["version"] not in ("", "unknown")
            and o.get("version") == entry["version"] and o.get("binary") == entry["binary"]
            and o.get("flags") == entry["flags"] and o.get("account") == entry.get("account")
            and o.get("confined") in ("yes", "no") and o.get("images") in ("yes", "no"))
    return o if same else None


def cmd_check(a):
    root = os.path.realpath(a.root)
    if a.author not in AGENTS:
        raise Bad("--author must be one of " + ", ".join(AGENTS))
    if not os.path.isdir(os.path.join(root, ".git")) and not os.path.isfile(os.path.join(root, ".git")):
        raise Bad("--root is not the top of a git checkout: " + root)
    providers, excluded = providers_of(root)
    old = None
    if a.reuse:
        try:
            with open(a.reuse, encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError) as e:
            raise Bad("--reuse: " + str(e))
    tmp_base = os.environ.get("TMPDIR") or "/tmp"
    home = os.path.realpath(os.path.expanduser("~"))
    if os.path.realpath(tmp_base).startswith((home + os.sep, root + os.sep)):
        tmp_base = "/tmp"
    work = os.path.realpath(tempfile.mkdtemp(prefix="aas-preflight-", dir=tmp_base))
    try:
        try:
            sandbox = sandbox_of(work)
        except NoSandbox as e:
            print("sandbox: %s" % e)
            if platform.system().lower() == "linux":     # no sandbox here confines a call (references/reviewers.md)
                print("needs_human: run this task on macOS — reviewer calls are not confined on Linux (%s)" % e)
            return 2
        policy = policy_sha(sandbox)
        entries = {}
        for agent in AGENTS:
            spec = AGENTS[agent]
            e = {"in_providers": agent in providers, "binary": shutil.which(spec["binary"]) or "",
                 "version": "", "flags": "", "callable": False, "reason": "",
                 "confined": "no", "confined_reason": "not probed", "images": "no"}
            entries[agent] = e
            if not e["in_providers"]:
                e["reason"] = excluded.get(agent, "not in providers")
                continue
            if not e["binary"]:
                e["reason"] = "%s not found on PATH" % spec["binary"]
                continue
            e["version"] = version_of(e["binary"])
            e["flags"], ran = flags_status(e["binary"], spec["flags"])
            if not ran:
                e["reason"] = "--help did not run"
                continue
            if e["flags"] != "ok":
                e["reason"] = "a flag of the call command is missing: " + e["flags"][8:]
                continue
            if agent == "grok" and grok_login_expired():
                code, left = grok_renew(e["binary"])
                e["login_renewal"] = {"cmd": "grok models", "exit": code, "renewed": not left}
                if left:
                    e["reason"] = GROK_EXPIRED % left
                    continue
            if agent == "claude":
                e["account"] = claude_account(root, work, a.shell)
                if not e["account"]["ok"]:
                    e["reason"] = e["account"]["reason"]
                    continue
            e["callable"] = True
        threads = []
        for agent, e in entries.items():
            if not e["callable"]:
                continue
            o = reusable(old, e, agent, policy) if old else None
            if o:
                for k in ("confined", "confined_reason", "images", "confinement_probe", "image_probe", "mcp_servers"):
                    if k in o:
                        e[k] = o[k]
                e["reused_from"] = old.get("created", "")
            elif not a.no_calls:
                t = threading.Thread(target=probe, args=(agent, e, work, root, sandbox, a.timeout))
                t.start()
                threads.append(t)
        for t in threads:
            t.join()
        result = seats(a.author, entries)
        journal = []
        for agent in providers:
            e = entries[agent]
            journal.append("preflight: %s confined=%s images=%s flags=%s env=clean" % (
                agent, e["confined"], e["images"], e["flags"] or "missing (not checked: %s)" % e["reason"]))
        report = {"created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                  "host": socket.gethostname(), "platform": platform.system().lower(), "author": a.author,
                  "sandbox": sandbox, "profile": PROFILE, "policy_sha256": policy, "env": "clean",
                  "selftest": {"sandbox": sandbox, "passed": True, "checks": SELFTEST},
                  "providers": {k: v for k, v in entries.items() if v["in_providers"]},
                  "excluded": excluded, "seats": result, "journal": journal}
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
            f.write("\n")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for line in journal:
        print(line)
    print("seats: " + result)
    for agent in providers:
        e = entries[agent]
        why = e["reason"] or ("" if e["confined"] == "yes" else e["confined_reason"])
        if why:
            print("  %s: %s" % (agent, why))
    for agent, why in excluded.items():         # a policy exclusion: never called, never seated
        print("reviewer_down: %s — %s" % (agent, why))
    return 3 if result == "none" else 0


def search_refusal(cwd, agent):
    """For an agent of WEB_SEARCH: why it may not be called now, read from the .aas/config of the main checkout
    that the call's checkout belongs to (git's common directory), so a line removed since preflight counts.
    "" when it may."""
    if agent not in WEB_SEARCH:
        return ""
    p = subprocess.run(["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                       capture_output=True, text=True)
    if p.returncode != 0 or not p.stdout.strip():
        return "the repo's .aas/config cannot be found from %s (not a checkout)" % cwd
    path = os.path.join(os.path.dirname(os.path.normpath(p.stdout.strip())), ".aas", "config")
    try:
        return "" if agent in search_ok_of(path) else WEB_SEARCH_OFF
    except (Bad, OSError, UnicodeDecodeError) as e:
        return str(e)


def cmd_wrap(a):
    if a.agent not in AGENTS:
        raise Bad("--agent must be one of " + ", ".join(AGENTS))
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        raise Bad("no command after --")
    try:
        with open(a.preflight, encoding="utf-8") as f:
            report = json.load(f)
        sandbox = report["sandbox"]
        excluded = report.get("excluded") or {}
        entry = None if a.agent in excluded else report["providers"][a.agent]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise Bad("--preflight: " + str(e))
    adir = os.path.realpath(a.dir)
    if not os.path.isdir(adir):
        raise Bad("--dir does not exist: " + a.dir)
    if entry is None:
        print("preflight wrap: refused — %s is left out in %s (%s)" % (a.agent, a.preflight, excluded[a.agent]),
              file=sys.stderr)
        return 3
    why = search_refusal(os.getcwd(), a.agent)
    if why:
        print("preflight wrap: refused — %s: %s" % (a.agent, why), file=sys.stderr)
        return 3
    if not entry.get("callable") or entry.get("confined") != "yes":
        print("preflight wrap: refused — %s is not callable and confined in %s (%s)" % (
            a.agent, a.preflight, entry.get("reason") or entry.get("confined_reason")), file=sys.stderr)
        return 3
    system = platform.system().lower()
    test = report.get("selftest") if isinstance(report.get("selftest"), dict) else {}
    try:
        same = sandbox == OWN_SANDBOX.get(system) and policy_sha(sandbox) == report.get("policy_sha256")
    except OSError:
        same = False
    if not same:
        print("preflight wrap: refused — no tested sandbox, or reviewer.sb or preflight.py changed since "
              "preflight; run check again", file=sys.stderr)
        return 3
    if system == "linux" and not (test.get("passed") is True and test.get("sandbox") == "bwrap"
                                  and report.get("platform") == "linux"):
        print("preflight wrap: refused — no bwrap self-test that passed is recorded in %s; run check again on this "
              "machine" % a.preflight, file=sys.stderr)
        return 3
    if os.path.basename(cmd[0]) != AGENTS[a.agent]["binary"]:
        print("preflight wrap: refused — %s is not the program of %s" % (cmd[0], a.agent), file=sys.stderr)
        return 3
    exe = shutil.which(cmd[0])
    if a.agent == "grok" and exe and grok_login_expired():
        left = grok_renew(exe)[1]
        if left:
            print("preflight wrap: refused — " + GROK_EXPIRED % left, file=sys.stderr)
            return 3
    if not exe:
        print("preflight wrap: %s not found on PATH" % cmd[0], file=sys.stderr)
        return 127
    try:
        argv, env, passed = wrapped(a.agent, entry, adir, os.path.realpath(os.getcwd()), [exe] + cmd[1:], sandbox)
    except Unconfinable as e:
        print("preflight wrap: refused — %s" % e, file=sys.stderr)
        return 3
    print("preflight wrap: env=clean passed=%s" % (",".join(passed) or "none"), file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    os.execve(argv[0], argv, env)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="sub")
    c = sub.add_parser("check")
    c.add_argument("--root", required=True)
    c.add_argument("--author", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("--reuse")
    c.add_argument("--no-calls", action="store_true")
    c.add_argument("--timeout", type=int, default=180)
    c.add_argument("--shell", default=os.environ.get("SHELL") or "/bin/sh")
    w = sub.add_parser("wrap")
    w.add_argument("--preflight", required=True)
    w.add_argument("--agent", required=True)
    w.add_argument("--dir", required=True)
    w.add_argument("cmd", nargs=argparse.REMAINDER)
    try:
        a = ap.parse_args()
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    if not a.sub:
        ap.print_help()
        return 2
    try:
        return cmd_check(a) if a.sub == "check" else cmd_wrap(a)
    except Bad as e:
        print("preflight: " + str(e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
