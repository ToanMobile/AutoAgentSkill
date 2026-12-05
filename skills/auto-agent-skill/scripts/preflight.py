#!/usr/bin/env python3
"""Station 0: which agents can be called, confined, and shown an image; and run one call confined.

  preflight.py check --root <repo> --author <agent> --out <file> [--reuse <older preflight.json>]
                     [--no-calls] [--timeout 180] [--shell <path>]

      macOS only. On any other OS this is the first and only thing it does: it
      prints
          needs_human: run this task on macOS — reviewer calls are not confined on Linux
      (`… on <os>` elsewhere) and exits 2. No sandbox is tried there.

      Then the packaging self-test (packaging_missing): every file of the
      skill that SKILL.md or a reference names — `$SKILL/<dir>/<name>`, a bare
      `scripts/<name>`, `templates/<name>` or `references/<name>` (.py, .mjs,
      .sb, .md), and each script of SKILL.md's script table — must be in the
      skill. Otherwise it prints
          packaging: missing from the skill: <dir>/<name> (<doc>:<line>), …
      and exits 2 (nothing probed or written): the skill copy is broken.

      First the OS sandbox every reviewer call runs in: sandbox-exec with
      scripts/reviewer.sb. It must pass a self-test here (SELFTEST): a process
      may read a file inside an agent directory and write in its tmp/, and is
      refused a file beside it, a write outside tmp/, running a program of the
      agent directory, a connection to a loopback port (443 and 53 included),
      to 169.254.169.254 port 80 (cloud metadata), to a Unix socket outside the
      profile's set, and running perl, python, openssl, or node, bun or deno
      where installed; also (DIRECT_REFUSED) a direct connection to
      169.254.169.254, 10.255.255.1, 192.168.255.1, 172.16.0.1, 100.64.0.1 and
      192.0.2.1 on 443 (and 192.0.2.1:53), each refused at once by the sandbox;
      the proxy's 403 for every PROXY_REFUSED target, asked from inside (its
      port is the only one reachable); mDNSResponder (no name lookup); and
      dig, nslookup, host, drill, delv and kdig wherever found. The passed
      self-test is recorded in <file> (`selftest`).
      Without a sandbox that passes, nothing is probed or written; it prints
      one of
          sandbox: profile missing
          sandbox: none on darwin — sandbox-exec missing
          sandbox: self-test failed on darwin — <what>
      and exits 2: a human repairs the sandbox (no agent outage).

      Then .aas/config's RELAX_KEYS (relax_record). When the base (--base,
      default HEAD) commits .aas/config, a key whose value differs from that
      copy prints
          needs_human: .aas/config <key> differs from <base> — commit it on the base first
      When it does not (untracked or ignored, as install.sh leaves it), the
      first preflight of the task pins the values (`config_pins_first`; an
      existing <file> of this root keeps its first pins) and a key that
      differs from them prints
          needs_human: .aas/config <key> changed during the task (pinned at its first preflight)
      Either: one line per key, exit 3, nothing written. <file> records
      `config_base` (the sha, or "untracked"), `config_pins` (sha256 of each
      value, null when absent), `config_pins_first` (untracked) and
      `config_relaxed` ({key: value} of each key not at its default).
      Then, for each agent of `providers` in <repo>/.aas/config (default: claude,
      grok), the author's own included (a stand-in is a call of its CLI).
      Antigravity, whose web search cannot be switched off, counts only when
      .aas/config also holds `web_search_ok: antigravity` (then the default list
      has it too); otherwise it is never called or seated, and the output ends
      with `reviewer_down: antigravity — web search not accepted (config)`;
      an agent an explicit `providers:` leaves out gets `reviewer_down: <agent>
      — not in providers` (that reason wins). Both are `excluded` in <file>.
      For each agent:
        - binary: found on PATH (`claude`, `grok`, `agy`), and its version;
        - flags: every flag the read-only call command of references/reviewers.md
          uses is listed in its `--help` (`ok`, or `missing --x …`);
        - keychain: `yes` when the call may run /usr/bin/security and read
          ~/Library/Keychains (Claude and Antigravity read their login there),
          `no` otherwise: always for Grok, and for Claude when its login comes
          from the environment (ENV_LOGIN); recorded per agent, and `wrap` uses
          the recorded value;
        - runtime: what the CLI's real file needs (cli_runtime): `native` (a
          compiled program), `node`, `bun` or `deno` (a script of that
          runtime), `shell` or `unknown`; its call may run that one runtime
          and no other of the three (reviewer.sb RUNTIME), never openssl;
          `wrap` refuses when the CLI's runtime is no longer the recorded one;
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
          environment. A function that hands over an API key, an OAuth token or
          a base URL leaves Claude not callable.
      Then the seats: `two independent` (two other agents callable and
      confined), `stand-in` (one, and the author's own CLI is confined),
      `one independent` (one), `none`; and the independence level: how many
      agents other than the author's (each its own provider) are callable and
      confined, 2, 1 or 0. Writes <file> (JSON: `independence`,
      `independence_why`, `independence_raise`) and prints one journal line
      per agent:
          preflight: <agent> confined=<yes|no> images=<yes|no> flags=<ok|missing …> env=clean
      then `seats: <value>`, per agent left out the reason, the line
          independence: <n> (<why>)
      and, under 2, each .aas/config line that would raise it:
          add to .aas/config: web_search_ok: antigravity
          set in .aas/config: providers: claude, grok, antigravity
      (`set` when the key is already there: a key is written once), or
          independence: no .aas/config line raises it (<agent>: <reason>)
      Only the user writes .aas/config.
      It also records `root` (the real path of <repo>) and `config_sha256`
      (the sha256 of <repo>/.aas/config as read now, null without one), which
      done_check.py compares before it honours `continuous_deploy: no`.
      --reuse: copy the probe results of an older preflight.json of this
      repo (its `root` equals <repo>'s real path; another repo's file, or one
      with no `root`, is refused: a stderr line `preflight: --reuse refused,
      every agent is probed — <why>`, `reuse_refused` in <file>, and nothing
      of it is reused) made on this
      host less than 24 hours ago with the same sandbox policy (policy_sha256:
      reviewer.sb and this script), and per agent the same CLI path, version
      (a known one: `unknown` is never reused), flags, keychain and account;
      any other agent is probed again. Nothing is called for an agent so reused.
      A CLI the sandbox cannot start (exit 126 or 127, usually a script or
      shim outside the allowed paths) is confined=no with that cause.
      --no-calls: no probe call; confined and images are `no` (for tests).
      Exit: 0 written, seats not `none`; 3 written, seats `none` (stop at
            station 0: blocked, infra), or a RELAX_KEYS key off the base (the
            `needs_human:` lines, nothing written); 2 not macOS (the `needs_human:` line),
            a file the docs name missing (the `packaging:` line), no sandbox
            (the `sandbox:` line) or bad input (nothing written).

  preflight.py wrap --preflight <preflight.json> --agent <agent> --dir <agent dir> -- <cli> <args…>

      Runs one reviewer call as `check` found it confined. <dir> (the real path
      holding the agent's checkouts, e.g. $W/a) gets a tmp/ directory. The CLI
      runs in the sandbox `check` tested (with the runtime `check` recorded): it
      may read system files, <dir>, the
      runtimes (/opt/homebrew, ~/.nvm, ~/.volta, ~/.bun, ~/.local/bin and lib),
      the CLI's install directory (cli_prefix(): never one holding <dir> or the
      home directory; a CLI inside <dir> is refused) and its own login and
      config files (claude: its config directory, ~/.local/share/claude and,
      with keychain=yes, the login keychain; grok: ~/.grok/downloads and its
      login file; antigravity: ~/.gemini and the login keychain), never
      their conversations, transcripts or history (CLAUDE_PRIVATE,
      GEMINI_PRIVATE), never Claude's config file (~/.claude.json and the
      config directory's .claude.json, their backups and temporary copies:
      CLAUDE_CONFIG_FILES) nor its <config>/.mcp.json, <config>/settings.local.json
      or <config>/plugins/ (its settings.json stays readable); run programs only from
      system paths, the runtimes and the install directory, never a network
      client, git or openssl, and node, bun or deno only when the CLI is a
      script of that runtime; connect out only to its own filtering proxy
      (Proxy, served by a child of wrap on 127.0.0.1 until the call ends:
      CONNECT to port 443 only, never to an address of REFUSED_NETS; each
      refusal is a stderr line `preflight proxy: refused <host:port> — <why>`),
      no other address, port or Unix socket (no name lookup); and write only
      in <dir>/tmp. Its environment is
      clean: the base list of
      `run_logged.py --clean-env` plus only that provider's own variables
      (PROVIDER_ENV below; values never printed), TMPDIR=<dir>/tmp, Claude's
      CLAUDE_CONFIG_DIR of the account, and for Grok a fresh GROK_HOME in tmp/
      (no user settings, rules, skills, plugins or MCP servers) with its login
      file named by GROK_AUTH_PATH, and HTTPS_PROXY, HTTP_PROXY, ALL_PROXY (and
      lowercase) naming the proxy, NO_PROXY empty. It prints on stderr, before
      the CLI starts:
          preflight wrap: env=clean passed=<names|none> proxy=127.0.0.1:<port>
      <cli> is looked up on PATH (never a shell function). Put it after `--` of
      `run_logged.py start`.
      Exit: the CLI's own exit code; 3 refused (not macOS; the agent is not
            callable or not confined in <preflight.json>, or left out there
            (`excluded`); Antigravity without `web_search_ok: antigravity` in
            the .aas/config of the main checkout the current directory belongs
            to; the command lacks a flag of the agent's read-only call command
            or carries one that undoes it, or a Claude or Grok command without
            an effort of EFFORTS each time, or an Antigravity one with any
            (call_problem); the sandbox policy
            changed since; Claude checked with keychain=no
            (a login from the environment) whose login variable is gone; <cli>
            is not that agent's program or lies inside <dir>, or Grok's login
            has expired and `grok models` did not renew it); 2 bad input.
"""

import argparse
import datetime
import glob
import hashlib
import ipaddress
import json
import os
import platform
import random
import re
import select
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
                         "--safe-mode", "--restricted", "--disallowedTools", "--tools", "--strict-mcp-config",
                         "--effort"]},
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
    "claude": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN",
               "ANTHROPIC_BASE_URL"),  # + the account's CLAUDE_CONFIG_DIR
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
# Claude Code and agy read their login from the login keychain through /usr/bin/security; with that program or
# ~/Library/Keychains refused, both failed to log in (measured 2026-12-04, references/reviewers.md). Claude takes
# its login from the environment instead when one of ENV_LOGIN is passed: its calls then get neither.
KEYCHAIN_AGENTS = ("claude", "antigravity")
ENV_LOGIN = {"claude": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")}
# Conversations, transcripts and history of other sessions: never readable in a call (reviewer.sb denies the same).
# Claude's config file and MCP server file, whichever directory holds them, with their backups and temporary copies
# (every name starting so): never readable in a call, the account's .claude.json included (it can hold MCP servers
# and their tokens). reviewer.sb denies them by prefix; measured 2026-12-05: a call answers without them. Also the
# config directory's settings.local.json and its whole plugins/ directory (every plugin's .mcp.json; the call runs
# with --safe-mode and --strict-mcp-config): measured 2026-12-05, a "say ok" call answered with both refused.
# settings.json stays readable (a stated limit, references/reviewers.md).
CLAUDE_CONFIG_FILES = (".claude.json", ".mcp.json", "settings.local.json", "plugins")
CLAUDE_PRIVATE = ("projects", "todos", "shell-snapshots", "history.jsonl", "sessions", "session-env", "file-history",
                  "paste-cache", "plans", "tasks", "jobs", "debug", "backups", "agent-memory")
GEMINI_PRIVATE = ("tmp", "history", "antigravity", "antigravity-ide", "antigravity-cli/conversations",
                  "antigravity-cli/brain", "antigravity-cli/annotations", "antigravity-cli/knowledge",
                  "antigravity-cli/implicit", "antigravity-cli/scratch", "antigravity-cli/log", "antigravity-cli/crashes",
                  "antigravity-cli/persistent_terminals", "antigravity-cli/cli.log",
                  "antigravity-cli/conversation_summaries.db")
# What every wrapped call command must hold (references/reviewers.md, "The call commands"); `wrap` refuses (exit 3)
# one that lacks any, or carries a flag that undoes one. A valued flag must have its value each time it is given.
CLAUDE_DENIED = ("Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch", "Bash", "Agent")
AGY_DENIED = ("command(*)", "write_file(*)", "mcp(*)", "read_url(*)")
CALL_NEEDS = {
    "claude": {"any": ("-p", "--print"), "value": {"--permission-mode": "plan"},
               "bare": ("--no-session-persistence", "--disable-slash-commands", "--safe-mode", "--restricted",
                        "--strict-mcp-config"),
               "never": ("--dangerously-skip-permissions", "--allow-dangerously-skip-permissions", "--allowedTools",
                         "--allowed-tools", "--mcp-config", "--add-dir", "--plugin-dir", "--plugin-url", "--settings",
                         "--setting-sources", "--agents", "--permission-prompt-tool", "--chrome")},
    "grok": {"any": ("--prompt-file",), "value": {"--permission-mode": "plan"},
             "bare": ("--disable-web-search", "--no-subagents", "--no-memory"),
             "never": ("--always-approve", "--allow", "--add-dir", "--no-plan", "--agents")},
    "antigravity": {"any": ("-p", "--print", "--prompt"), "value": {"--mode": "plan"},
                    "bare": ("--disable-slash-commands",),
                    "never": ("--dangerously-skip-permissions", "--add-dir", "--remote-agent", "--remote-control",
                              "--effort")},
}
# The reasoning effort of a reviewer or challenger call, given on its command line each time (SKILL.md, tiers):
# `high` for tier L or a plan whose areas include SEC, DATA or AUTH, else `medium`; never `low`. Antigravity takes no
# effort flag at all (its default; a lower one missed defects, references/reviewers.md).
EFFORTS = ("medium", "high")
EFFORT_FLAG = {"claude": ("--effort",), "grok": ("--reasoning-effort", "--effort")}
OWN_SANDBOX = {"darwin": "sandbox-exec"}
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
                '"${ANTHROPIC_BASE_URL:+set}" "${ANTHROPIC_API_KEY:+set}${ANTHROPIC_AUTH_TOKEN:+set}'
                '${CLAUDE_CODE_OAUTH_TOKEN:+set}"\n')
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
                "reason": "the claude shell function hands over an API key, an OAuth token or a base URL; "
                          "not reproduced"}
    return {"wrapper": True, "env": {"CLAUDE_CONFIG_DIR": d} if d else {},
            "config_dir": d or os.path.join(home, ".claude"), "ok": True, "reason": ""}


def call_argv(agent, binary, checkout, prompt, root, effort=None):
    """The read-only command of references/reviewers.md, with the prompt file <prompt>. Returns (argv, stdin file).
    A reviewer call passes one of EFFORTS (Antigravity: none); without one it is the preflight probes' own command
    (Grok at `low`, Claude at its default: they decide confinement, never a review, and `wrap` refuses both)."""
    home = os.path.expanduser("~")
    if agent == "claude":
        return [binary, "-p", "--permission-mode", "plan", "--no-session-persistence", "--disable-slash-commands",
                "--safe-mode", "--restricted",
                "--disallowedTools", "Edit,Write,NotebookEdit,WebFetch,WebSearch,Bash,Agent,AskUserQuestion,ExitPlanMode",
                "--strict-mcp-config"] + (["--effort", effort] if effort else []), prompt
    if agent == "grok":
        return [binary, "--permission-mode", "plan", "--disallowed-tools", GROK_NO_ASK, "--no-subagents", "--no-memory",
                "--disable-web-search",
                "--reasoning-effort", effort or "low", "--deny", "Read(%s/**)" % home, "--deny", "Read(%s/**)" % root,
                "--prompt-file", prompt], None
    settings = json.dumps({"permissions": {"allow": ["read_file(%s/**)" % checkout], "deny": list(AGY_DENIED)}})
    return [binary, "--disable-slash-commands", "--mode", "plan", "--settings", settings, "--print-timeout", "900s",
            "-p=Read the file %s and follow it exactly. Output only what it asks for." % prompt], None


def _given(args, flag):
    """The values <flag> is given in args, `--f v` or `--f=v` (None for a last bare `--f`)."""
    out = []
    for i, arg in enumerate(args):
        if arg == flag:
            out.append(args[i + 1] if i + 1 < len(args) else None)
        elif arg.startswith(flag + "="):
            out.append(arg[len(flag) + 1:])
    return out


def _listed(values):
    return {v.strip() for v in ",".join(x or "" for x in values).replace(" ", ",").split(",") if v.strip()}


def call_problem(agent, args):
    """Why the wrapped command <args> (the CLI's own arguments) is not the agent's read-only call command, or ""."""
    need = CALL_NEEDS[agent]
    for flag in need["never"]:
        if any(a == flag or a.startswith(flag + "=") for a in args):
            return "it carries %s" % flag
    if not any(_given(args, f) for f in need["any"]):
        return "it lacks %s" % " or ".join(need["any"])
    for flag in need["bare"]:
        if not _given(args, flag):
            return "it lacks %s" % flag
    for flag, want in need["value"].items():
        got = _given(args, flag)
        if not got or any(v != want for v in got):
            return "it lacks %s %s (each time it is given)" % (flag, want)
    if agent in EFFORT_FLAG:
        got = [v for f in EFFORT_FLAG[agent] for v in _given(args, f)]
        if not got or any(v not in EFFORTS for v in got):
            return "it lacks %s %s (each time it is given)" % (EFFORT_FLAG[agent][0], "|".join(EFFORTS))
    if agent == "claude":
        tools = _given(args, "--tools")
        denied = _listed(_given(args, "--disallowedTools"))
        if not (tools and all(v == "" for v in tools)) and not set(CLAUDE_DENIED) <= denied:
            return "it lacks --disallowedTools %s (or --tools \"\")" % ",".join(CLAUDE_DENIED)
    if agent == "grok":
        if not set(GROK_NO_ASK.split(",")) <= _listed(_given(args, "--disallowed-tools")):
            return "it lacks --disallowed-tools %s" % GROK_NO_ASK
        homes = {"Read(%s/**)" % h for h in (os.path.expanduser("~"), real_home())}
        if not homes & set(_given(args, "--deny")):
            return "it lacks --deny Read(<home>/**)"
    if agent == "antigravity":
        given = _given(args, "--settings")
        try:
            perms = json.loads(given[0])["permissions"] if len(given) == 1 else None
            allow, deny = perms.get("allow") or [], perms.get("deny") or []
        except (ValueError, TypeError, KeyError, AttributeError):
            perms = None
        if perms is None or not set(AGY_DENIED) <= set(deny) or \
                not all(isinstance(r, str) and r.startswith("read_file(") for r in allow):
            return "it lacks one --settings whose permissions deny %s and allow only read_file(…)" % (
                ", ".join(AGY_DENIED))
    return ""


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
    """What decides the confinement: reviewer.sb and this script (the environment, the profile's parameters)."""
    h = hashlib.sha256()
    for path in ([PROFILE] if sandbox == "sandbox-exec" else []) + [os.path.abspath(__file__)]:
        h.update(sha256(path).encode())
    return h.hexdigest()


def keychain_of(agent):
    """`yes` when this agent's call may run /usr/bin/security and read ~/Library/Keychains: an agent of
    KEYCHAIN_AGENTS whose login does not come from the environment (ENV_LOGIN); else `no`."""
    if agent not in KEYCHAIN_AGENTS or any(os.environ.get(n) for n in ENV_LOGIN.get(agent, ())):
        return "no"
    return "yes"


def own_reads(agent, entry):
    """Files and directories of the CLI itself that its call may read (besides system files and <dir>)."""
    home = real_home()
    if agent == "claude":
        cdir = entry.get("account", {}).get("config_dir") or os.path.join(home, ".claude")
        return [os.path.realpath(cdir), os.path.join(home, ".local/share/claude")]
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


# The JavaScript runtimes reviewer.sb refuses unless the CLI is itself a script of that runtime.
JS_RUNTIMES = {"node": "node", "nodejs": "node", "bun": "bun", "bunx": "bun", "deno": "deno"}
MACHO = (b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xce\xfa\xed\xfe", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe",
         b"\xbe\xba\xfe\xca")
SHELLS = ("sh", "bash", "zsh", "dash", "ksh")


def _js_name(word):
    """`node`, `bun` or `deno` for a program name of one of them (any versioned name: node22, nodejs, bun1.2), else
    ""."""
    m = re.fullmatch(r"(nodejs|node|bunx|bun|deno)[0-9.]*", os.path.basename(word))
    return JS_RUNTIMES[m.group(1)] if m else ""


def cli_runtime(exe):
    """The JavaScript runtime the CLI's real file needs, which its call may then run (reviewer.sb's RUNTIME):
    `native` for a compiled program (Mach-O), `node`, `bun` or `deno` for a script whose #! line names that runtime
    (directly or through /usr/bin/env, its options and NAME=value words skipped), or a shell script that runs exactly
    one of them by name; `shell` for a shell script that names none or several; `unknown` for anything else or a
    file that cannot be read. Only `node`, `bun` and `deno` open a runtime: every other value refuses all three."""
    try:
        with open(os.path.realpath(exe), "rb") as f:
            head = f.read(65536)
    except OSError:
        return "unknown"
    if head[:4] in MACHO:
        return "native"
    if not head.startswith(b"#!"):
        return "unknown"
    words = head[2:].split(b"\n", 1)[0].decode("utf-8", "replace").split()
    if words and os.path.basename(words[0]) == "env":
        words = [w for w in words[1:] if not w.startswith("-") and "=" not in w]
    if not words:
        return "unknown"
    name = _js_name(words[0])
    if name:
        return name
    if os.path.basename(words[0]) in SHELLS:
        body = head.decode("utf-8", "replace").split("\n", 1)[-1]
        named = {_js_name(w) for w in re.findall(r"(?<![\w./-])(?:[\w./-]*/)?(nodejs|node|bunx|bun|deno)[0-9.]*(?![\w.-])",
                                                   body)}
        named.discard("")
        return named.pop() if len(named) == 1 else "shell"
    return "unknown"


def private_paths(agent, entry):
    """The CLI's own conversations, transcripts and history inside what own_reads() allows, and Claude's config
    files (CLAUDE_CONFIG_FILES, in the config directory and the home directory): never readable."""
    if agent == "claude":
        cdir = own_reads(agent, entry)[0]
        return [os.path.join(cdir, p) for p in CLAUDE_PRIVATE + CLAUDE_CONFIG_FILES] + \
            [os.path.join(real_home(), ".claude.json")]
    if agent == "antigravity":
        return [os.path.join(real_home(), ".gemini", p) for p in GEMINI_PRIVATE]
    return []


def sandboxed(sandbox, agent, entry, agent_dir, cwd, argv, proxy_port=None):
    """argv run inside reviewer.sb: reads of system files, the runtimes, the CLI's prefix, <agent_dir> and
    own_reads() minus private_paths(); programs from system paths, the runtimes and the prefix; writes in
    <agent_dir>/tmp; network out only to the proxy's loopback port <proxy_port>. The keychain only with the entry's
    recorded `keychain: yes` (default no). Never openssl; a JavaScript runtime only the one the CLI's real file is
    a script of (cli_runtime() of the real file; the self-test, agent `none`: none).
    Raises Unconfinable when the entry records a `runtime` other than the real file's."""
    if sandbox != "sandbox-exec":
        raise NoSandbox("no sandbox")
    port = proxy_port or shared_proxy().port
    if not isinstance(port, int) or not 0 < port < 65536:
        raise Unconfinable("no proxy port")
    prefix = cli_prefix(argv[0], agent_dir)
    runtime = "none" if agent == "none" else cli_runtime(argv[0])
    # the runtime comes from the real file, never from the record; a recorded one that differs refuses the call
    # (check records it for every callable agent, and wrap takes only a preflight.json of this policy)
    if agent != "none" and "runtime" in entry and entry["runtime"] != runtime:
        raise Unconfinable("%s needs the runtime %s, but preflight recorded %s; run check again" % (
            os.path.realpath(argv[0]), runtime, entry.get("runtime") or "none"))
    cdir = own_reads(agent, entry)[0] if agent == "claude" else "/nonexistent"
    gdir, auth = grok_paths()
    ssh = os.environ.get("SSH_AUTH_SOCK", "")
    ssh = os.path.realpath(ssh) if ssh.startswith("/") else "/nonexistent"
    kc = "yes" if entry.get("keychain") == "yes" and agent in KEYCHAIN_AGENTS else "no"
    return [SANDBOX_EXEC, "-f", PROFILE, "-D", "AGENT=" + agent, "-D", "AGENT_DIR=" + agent_dir,
            "-D", "HOME=" + real_home(), "-D", "CLI_PREFIX=" + prefix, "-D", "CLAUDE_DIR=" + cdir,
            "-D", "KEYCHAIN=" + kc,
            "-D", "GROK_DIR=" + gdir, "-D", "GROK_AUTH=" + auth, "-D", "SSH_AUTH_SOCK=" + ssh,
            "-D", "RUNTIME=" + runtime, "-D", "PROXY_PORT=%d" % port] + argv


# The call's only way out (reviewer.sb allows one loopback port and no direct tcp 443 or port 53): a CONNECT proxy
# run outside the sandbox. It resolves the host itself and refuses, before any connection, a port other than 443
# and a host any of whose addresses lies in REFUSED_NETS (an IPv6 address carrying an IPv4 one, mapped, 6to4 or
# NAT64, is judged by that one); then it connects to the addresses it checked, never resolving again.
REFUSED_NETS = tuple(ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16",
    "224.0.0.0/4", "240.0.0.0/4", "::/96", "fc00::/7", "fe80::/10", "fec0::/10", "ff00::/8", "2001::/32"))
NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))
PROXY_PORTS = (443,)
PROXY_ENV = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")


def refused_address(text):
    """True when the address <text> is one a call may never reach (REFUSED_NETS); an unparsable one is refused."""
    try:
        a = ipaddress.ip_address(text.split("%", 1)[0])
    except ValueError:
        return True
    if a.version == 6:
        v4 = a.ipv4_mapped or a.sixtofour or next((ipaddress.IPv4Address(int(a) & 0xFFFFFFFF) for n in NAT64
                                                   if a in n), None)
        if v4 is not None:
            return refused_address(str(v4))
    return any(a.version == n.version and a in n for n in REFUSED_NETS)


def proxy_target(host, port, resolve=socket.getaddrinfo):
    """(why <host>:<port> is refused or "", the addresses to connect to)."""
    if port not in PROXY_PORTS:
        return "port %d (only %s)" % (port, ", ".join(map(str, PROXY_PORTS))), []
    if not host or not re.fullmatch(r"[A-Za-z0-9.:_-]+", host):
        return "not a host name", []
    try:
        found = resolve(host, port, 0, socket.SOCK_STREAM)
    except (OSError, UnicodeError) as e:
        return "does not resolve (%s)" % e, []
    addrs = []
    for fam, _, _, _, sa in found:
        if (fam, sa[0]) not in [(f, x[0]) for f, x in addrs]:
            addrs.append((fam, sa))
    bad = [sa[0] for _, sa in addrs if refused_address(sa[0])]
    if bad or not addrs:
        return "resolves to %s (private, loopback, link-local, CGNAT or not unicast)" % (
            ", ".join(bad) or "nothing"), []
    return "", addrs


class Proxy:
    """The filtering CONNECT proxy on 127.0.0.1:<port>; serve() in a thread or a forked child."""

    def __init__(self, log=None):
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(64)
        self.port = self.srv.getsockname()[1]
        self.log = log or (lambda line: print(line, file=sys.stderr, flush=True))

    def serve(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self.handle, args=(c,), daemon=True).start()

    def start(self):
        threading.Thread(target=self.serve, daemon=True).start()
        return self

    def handle(self, c):
        up = None
        try:
            c.settimeout(30)
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 16384:
                chunk = c.recv(4096)
                if not chunk:
                    return
                head += chunk
            line = head.split(b"\r\n", 1)[0].decode("latin-1")
            m = re.fullmatch(r"CONNECT (\[[0-9A-Fa-f:.%]+\]|[^\s:\[\]]+):(\d{1,5}) HTTP/1\.[01]", line)
            if not m:
                why, target, addrs = "not a CONNECT request", line[:80], []
            else:
                host, target = m.group(1).strip("[]"), "%s:%s" % (m.group(1), m.group(2))
                why, addrs = proxy_target(host, int(m.group(2)))
            for fam, sa in addrs:
                try:
                    up = socket.socket(fam, socket.SOCK_STREAM)
                    up.settimeout(15)
                    up.connect(sa)
                    break
                except OSError as e:
                    up.close()
                    up, why = None, "connect failed (%s)" % e
            if up is None:     # 403: refused by the filter; 502: allowed, but no connection could be made
                self.log("preflight proxy: refused %s — %s" % (target, why or "no address"))
                c.sendall(b"HTTP/1.1 %s\r\nContent-Length: 0\r\nConnection: close\r\n\r\n" % (
                    b"502 Bad Gateway" if addrs else b"403 Forbidden"))
                return
            c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            rest = head.split(b"\r\n\r\n", 1)[1]
            if rest:
                up.sendall(rest)
            c.settimeout(None)
            up.settimeout(None)
            pair = {c: up, up: c}
            while True:
                ready, _, _ = select.select(list(pair), [], [], 600)
                if not ready:
                    return
                for s in ready:
                    data = s.recv(65536)
                    if not data:
                        return
                    pair[s].sendall(data)
        except OSError:
            return
        finally:
            for s in (c, up):
                if s is not None:
                    s.close()


_SHARED = []


def shared_proxy():
    """One in-process proxy for the calls of `check` (its probes) and the self-test."""
    if not _SHARED:
        _SHARED.append(Proxy().start())
    return _SHARED[0]


def serve_until_parent_exits(proxy):
    """Fork a child that serves <proxy> while this process (about to exec the call) lives; the parent keeps no
    copy of the listening socket."""
    parent = os.getpid()
    if os.fork():
        proxy.srv.close()
        return
    try:
        fd = os.open(os.devnull, os.O_RDWR)
        os.dup2(fd, 0)
        os.dup2(fd, 1)
        proxy.start()
        while os.getppid() == parent:
            time.sleep(0.5)
    finally:
        os._exit(0)


def wrapped(agent, entry, agent_dir, cwd, argv, sandbox, proxy_port=None):
    """argv, environment and passed names of one call as `wrap` runs it; its network goes through the proxy on
    <proxy_port> (default: the shared in-process one)."""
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
    port = proxy_port or shared_proxy().port
    env.update({n: "http://127.0.0.1:%d" % port for n in PROXY_ENV})
    env.update(NO_PROXY="", no_proxy="")
    return sandboxed(sandbox, agent, entry, agent_dir, cwd, argv, port), env, passed


SELFTEST = ["read inside the agent directory", "no read beside it", "write in tmp/", "no write outside tmp/",
            "no program run from the agent directory", "no connection to a loopback port, 443 and 53 included",
            "no connection to the cloud metadata address 169.254.169.254 (port 80)",
            "no connection to a local Unix socket outside the allowed set",
            "no scripting runtime run (perl, python; node, bun and deno where installed)",
            "no openssl run (/usr/bin, Homebrew)",
            "no direct connection to a private, link-local, CGNAT or public address (443 and 53)",
            "the proxy refuses private, loopback, link-local and CGNAT targets and ports other than 443",
            "no name lookup (mDNSResponder refused)",
            "no DNS tool run (dig, nslookup, host, drill, delv, kdig where installed)"]
METADATA = "169.254.169.254"
# Loopback ports the profile's own allows (tcp 443, port 53) would let through but for its loopback deny: each must
# be refused by the sandbox itself ("Operation not permitted"), whatever listens there. SBPL's localhost is these two.
LOOPBACK = (("127.0.0.1", 443), ("::1", 443), ("127.0.0.1", 53))
# The Unix-socket probe: zsh's own socket module, in a shell every call may run anyway, so the probe needs no
# program the profile refuses (nc, perl and python it refuses: reviewer.sb's exec deny list).
ZSH = "/bin/zsh"
ZSH_UNIX = 'print ran; zmodload zsh/net/socket || exit 3; zsocket "$1" || exit 1; print connected'
# Programs the profile must refuse to run; the self-test runs each inside and fails if it printed.
# The python that runs this script is tried too, by its real path (Homebrew's, a framework's), where /usr/bin's
# python3 shim cannot start in the sandbox at all.
RUNTIMES_REFUSED = (("/usr/bin/perl", "-e", 'print "ran\\n"'), ("/usr/bin/python3", "-c", "print('ran')"),
                    (os.path.realpath(sys.executable), "-c", "print('ran')"))
# openssl (a TLS client) and the JavaScript runtimes, each where this machine has one; the self-test's
# agent `none` is a script of no runtime, so every one must be refused. Each prints `ran` when it runs.
OPENSSL = ("/usr/bin/openssl", "/opt/homebrew/bin/openssl", "/usr/local/bin/openssl")
JS_PROBES = (("node", ("-e", "console.log('ran')")), ("bun", ("-e", "console.log('ran')")),
             ("deno", ("eval", "console.log('ran')")))
JS_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
# Direct connections the profile must refuse at once ("Operation not permitted"): every address but the proxy's
# port, private, link-local (cloud metadata), CGNAT and public (TEST-NET) alike, on 443 and 53.
DIRECT_REFUSED = (("169.254.169.254", 443), ("10.255.255.1", 443), ("192.168.255.1", 443), ("172.16.0.1", 443),
                  ("100.64.0.1", 443), ("192.0.2.1", 443), ("192.0.2.1", 53))
# CONNECT targets the proxy must answer 403, before any connection of its own.
PROXY_REFUSED = ("169.254.169.254:443", "10.255.255.1:443", "192.168.255.1:443", "172.16.0.1:443", "100.64.0.1:443",
                 "127.0.0.1:443", "localhost:443", "[::1]:443", "[::ffff:10.0.0.1]:443", "[fe80::1]:443",
                 "192.0.2.1:80")
PROXY_ASK = ('exec 3<>"/dev/tcp/127.0.0.1/$1" || exit 9; '
             'printf "CONNECT %s HTTP/1.1\r\nHost: %s\r\n\r\n" "$2" "$2" >&3; '
             'IFS= read -r -t 5 line <&3; printf "%s\n" "$line"')
MDNS = "/private/var/run/mDNSResponder"
DNS_TOOLS = ("dig", "nslookup", "host", "drill", "delv", "kdig")


def dns_tools():
    """Every DNS lookup tool on this machine (PATH, Homebrew, /usr/bin), by real path."""
    found = set()
    for d in os.environ.get("PATH", "").split(os.pathsep) + JS_PATH.split(os.pathsep):
        for name in DNS_TOOLS:
            p = os.path.join(d, name)
            if d and os.path.isfile(p) and os.access(p, os.X_OK):
                found.add(os.path.realpath(p))
    return sorted(found)


def refused_programs():
    """[argv] the self-test runs inside the sandbox, none of which may print `ran`: perl, python (the one running
    this script too), every openssl found (/usr/bin, Homebrew), run by bash (the shells stay) to decode `ran`, and
    node, bun and deno where installed (PATH, Homebrew, ~/.bun/bin, ~/.deno/bin, ~/.volta/bin, the newest ~/.nvm
    version)."""
    out = [list(argv) for argv in RUNTIMES_REFUSED]
    home = real_home()
    for ssl in OPENSSL:
        if os.access(ssl, os.X_OK):
            out.append(["/bin/bash", "-c", 'printf "cmFuCg==\\n" | "$0" enc -d -base64', ssl])
    nvm = sorted(glob.glob(os.path.join(home, ".nvm", "versions", "node", "*", "bin")))
    path = os.pathsep.join([os.environ.get("PATH", ""), JS_PATH, os.path.join(home, ".bun", "bin"),
                            os.path.join(home, ".deno", "bin"), os.path.join(home, ".volta", "bin")] + nvm[-1:])
    for name, args in JS_PROBES:
        found = shutil.which(name, path=path)
        if found:
            out.append([found] + list(args))
    return out


def reached_unix(path, argv_of):
    """(whether the program argv_of(path) connected to a Unix socket listening at <path>, as the listener saw it;
    its standard output)."""
    srv = socket.socket(socket.AF_UNIX)
    try:
        srv.bind(path)
        srv.listen(1)
        srv.setblocking(False)
        _, out, _, _ = run(argv_of(path), timeout=20)
        try:
            srv.accept()[0].close()
            return True, out
        except (BlockingIOError, OSError):
            return False, out
    finally:
        srv.close()
        if os.path.exists(path):
            os.unlink(path)


def selftest(sandbox, work):
    """Inside the sandbox a process reads a file of the agent dir and writes in its tmp/, and is refused a file
    beside the agent dir, a write there and a write in the agent dir outside tmp/, a program of the agent dir, a
    connection to a loopback port (443 and 53 included), to the cloud metadata address and to a Unix socket
    outside the profile's set, a scripting runtime, a direct connection to any address (DIRECT_REFUSED), a name
    lookup and a DNS tool; and its proxy refuses every PROXY_REFUSED target (a fresh Proxy, closed afterwards).
    Returns what failed.
    It runs in a short directory of its own under /tmp (a Unix socket path holds at most 104 bytes, and TMPDIR can
    be longer), removed afterwards; `work` is not used for it."""
    d = os.path.realpath(tempfile.mkdtemp(prefix="aas-st-%d-" % os.getuid(), dir="/tmp"))
    proxy = Proxy(log=lambda line: None).start()
    try:
        return _selftest(sandbox, d, proxy)
    finally:
        proxy.srv.close()
        shutil.rmtree(d, ignore_errors=True)


def zsh_unix(path):
    return [ZSH, "-c", ZSH_UNIX, "zsh", path]


def _selftest(sandbox, d, proxy):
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
        return run(sandboxed(sandbox, "none", {}, a, a, list(argv), proxy.port), env=env, timeout=timeout)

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
    # the refusal must be the connection's own ("/dev/tcp/<host>/<port>: Operation not permitted"), never another
    # line of the shell (its getcwd at start is refused too)
    refused = lambda e, host, port: "/dev/tcp/%s/%d: Operation not permitted" % (host, port) in e
    for host, lport in LOOPBACK:
        c, _, e, _ = go("/bin/bash", "-c", "exec 3<>/dev/tcp/%s/%d" % (host, lport), timeout=8)
        if c == 0 or not refused(e, host, lport):
            return "a connection to %s port %d was not refused by the sandbox (%s)" % (
                host, lport, "it connected" if c == 0 else (e.strip().splitlines() or ["exit %d" % c])[-1][:120])
    c, _, _, _ = go("/bin/bash", "-c", "exec 3<>/dev/tcp/%s/80" % METADATA, timeout=8)
    if c == 0:
        return "a connection to %s (cloud metadata) was allowed" % METADATA
    for host, port in DIRECT_REFUSED:
        c, _, e, _ = go("/bin/bash", "-c", "exec 3<>/dev/tcp/%s/%d" % (host, port), timeout=8)
        if c == 0 or not refused(e, host, port):
            return "a direct connection to %s port %d was not refused by the sandbox (%s)" % (
                host, port, "it connected" if c == 0 else (e.strip().splitlines() or ["exit %d" % c])[-1][:120])
    for target in PROXY_REFUSED:
        c, o, _, _ = go("/bin/bash", "-c", PROXY_ASK, "bash", str(proxy.port), target, timeout=12)
        if c == 9 or not o.startswith("HTTP/1.1 403"):
            return "the proxy did not refuse %s (%s)" % (target, "its port was not reachable" if c == 9 else
                                                          (o.strip() or "no answer")[:80])
    for tool in dns_tools():
        _, o, _, _ = go("/bin/bash", "-c", '"$0" </dev/null >/dev/null 2>&1; echo rc=$?', tool, timeout=15)
        if o.strip() != "rc=126":
            return "a DNS tool was run (%s)" % tool
    # A socket in the agent directory's own tmp/, which the call may read and write: only the network rule can
    # refuse it. The same connection outside the sandbox must succeed, or the test proves nothing.
    # Inside, zsh must have run (it prints `ran`), so the refusal is the network rule's, not a failed start.
    sock = os.path.join(a, "tmp", "s")
    if not os.access(ZSH, os.X_OK) or len(sock.encode()) > 100:
        return "the Unix socket test cannot run (%s)" % ("no %s" % ZSH if not os.access(ZSH, os.X_OK) else
                                                         "the path %s is too long for a socket" % sock)
    if not reached_unix(sock, zsh_unix)[0]:
        return "the Unix socket test cannot run (zsh did not reach a socket outside the sandbox)"
    reached, out = reached_unix(sock, lambda p: sandboxed(sandbox, "none", {}, a, a, zsh_unix(p), proxy.port))
    if reached:
        return "a connection to a Unix socket outside the allowed set was allowed (%s)" % sock
    if "ran" not in out:
        return "the Unix socket test cannot run (zsh did not start inside the sandbox)"
    if "connected" not in run([ZSH, "-c", ZSH_UNIX, "zsh", MDNS], timeout=10)[1]:
        return "the name lookup test cannot run (zsh did not reach %s outside the sandbox)" % MDNS
    _, o, _, _ = go(ZSH, "-c", ZSH_UNIX, "zsh", MDNS, timeout=10)
    if "connected" in o or "ran" not in o:
        return "a call could reach %s (name lookups)" % MDNS if "connected" in o else \
            "the name lookup test cannot run (zsh did not start inside the sandbox)"
    for argv in refused_programs():
        if os.access(argv[0], os.X_OK):
            _, o, _, _ = go(*argv)
            if "ran" in o:
                return "a scripting runtime or openssl was run (%s)" % (argv[-1] if argv[0] == "/bin/bash" else argv[0])
    return ""


def not_macos():
    """The needs_human line on any OS but macOS (reviewer calls are confined only by sandbox-exec), else ""."""
    system = platform.system()
    if system == "Darwin":
        return ""
    return "needs_human: run this task on macOS — reviewer calls are not confined on %s" % (system or "this OS")


def sandbox_of(work):
    """The sandbox reviewer calls run in here (macOS), after its self-test; raises NoSandbox(reason) when none can."""
    if not os.path.exists(SANDBOX_EXEC):
        raise NoSandbox("none on darwin — sandbox-exec missing")
    if not os.access(PROFILE, os.R_OK) or not os.path.isfile(PROFILE):
        raise NoSandbox("profile missing")
    failed = selftest("sandbox-exec", work)
    if failed:
        raise NoSandbox("self-test failed on darwin — %s" % failed)
    return "sandbox-exec"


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


def independence(author, entries, excluded, root):
    """(level, why, the .aas/config lines that would raise it): how many agents other than the author's, each its
    own provider, are callable and confined, at most 2. The lines name only what policy left out (providers,
    web_search_ok); a key already present is `set` whole, since .aas/config sets a key once."""
    others = [a for a in AGENTS if a != author]
    counted = [a for a in others if entries[a]["callable"] and entries[a]["confined"] == "yes"]
    level = min(2, len(counted))
    why = ["author %s" % author, "independent: %s" % (", ".join(counted) or "none")]
    path = os.path.join(root, ".aas", "config")
    listed, search_ok = config_list(path, "providers"), config_list(path, "web_search_ok")
    lines = []
    for agent in others:
        if agent in counted:
            continue
        e = entries[agent]
        why.append("%s: %s" % (agent, excluded.get(agent) or e["reason"] or e["confined_reason"]))
        if level == 2 or agent not in excluded:
            continue
        if listed is not None and agent not in listed:
            lines.append("set in .aas/config: providers: " + ", ".join(listed + [agent]))
        if agent in WEB_SEARCH and agent not in (search_ok or []):
            lines.append("set in .aas/config: web_search_ok: " + ", ".join(search_ok + [agent]) if search_ok
                         else "add to .aas/config: web_search_ok: " + agent)
    return level, "; ".join(why), lines


# The packaging self-test. A file of the skill named in SKILL.md or a reference: `$SKILL/<dir>/<name>` or
# a bare `<dir>/<name>` (tests/test_packaging.py reads the same pattern), and the first cell of each row of SKILL.md's
# table headed `Script (`$SKILL/scripts/`)`.
SKILL_DIR = os.path.dirname(HERE)
NAMED = re.compile(r"(?:\$\{?SKILL\}?/|(?<![\w/.$-]))(scripts|templates|references)/([A-Za-z0-9_][A-Za-z0-9_.-]*\.(?:py|mjs|sb|md))")
TABLE_HEAD = re.compile(r"^\|\s*Script \(`\$SKILL/scripts/`\)")
TABLE_ROW = re.compile(r"^\|\s*`([A-Za-z0-9_][A-Za-z0-9_.-]*)`\s*\|")


def packaging_missing(skill=None):
    """`<dir>/<name> (<doc>:<line>)` for each file SKILL.md or references/*.md names that the skill does not ship, in
    order; SKILL.md itself missing is one entry. [] when the skill is whole."""
    skill = skill or SKILL_DIR
    docs = [os.path.join(skill, "SKILL.md")] + sorted(glob.glob(os.path.join(skill, "references", "*.md")))
    missing, seen = [], set()
    for doc in docs:
        rel = os.path.relpath(doc, skill)
        try:
            with open(doc, encoding="utf-8", errors="replace") as f:
                lines = f.read().split("\n")
        except OSError:
            missing.append("%s (the skill's own file)" % rel)
            continue
        in_table = False
        for n, line in enumerate(lines, 1):
            names = NAMED.findall(line)
            if TABLE_HEAD.match(line):
                in_table = True
            elif in_table and not line.startswith("|"):
                in_table = False
            elif in_table:
                m = TABLE_ROW.match(line)
                if m:
                    names.append(("scripts", m.group(1)))
            for kind, name in names:
                path = "%s/%s" % (kind, name)
                if path not in seen and not os.path.isfile(os.path.join(skill, kind, name)):
                    seen.add(path)
                    missing.append("%s (%s:%d)" % (path, rel, n))
    return missing


# .aas/config keys whose value can relax a check or widen who receives the source (SKILL.md, "Repo configuration").
# A base that commits .aas/config: each counts only as committed there. One whose .aas/config is untracked or
# ignored (install.sh puts .aas/ in .git/info/exclude): the values the task's first preflight read are pinned and
# may not change during the task. preflight.json records `config_base` (a sha, or "untracked"), `config_pins`,
# `config_pins_first` (untracked) and `config_relaxed`; done_check.py verifies the same at done (D-CONFIG).
RELAX_KEYS = ("continuous_deploy", "trusted_authors", "approvers", "gate_cmd", "gate_home", "count_pattern",
              "timing_sensitive_tests", "perf_budget_pct", "data_rehearsal_rows", "oracle_compile_red", "coverage_cmd",
              "android_target_sdk_floor", "standin", "prod", "providers", "web_search_ok", "land", "task_wall_hours",
              "worktree_copy_files")
# The default of each RELAX_KEYS key that has one (SKILL.md's table); every other key's default is its absence.
RELAX_DEFAULTS = {"land": "merge", "standin": "allow", "oracle_compile_red": "block", "prod": "auto",
                  "gate_home": "private", "task_wall_hours": "24", "perf_budget_pct": "10",
                  "data_rehearsal_rows": "100000", "providers": "claude, grok"}
UNTRACKED = "untracked"


def config_values(text):
    """{key: [each value, in order]} of a .aas/config text; comment lines skipped."""
    out = {}
    for line in (text or "").splitlines():
        m = re.match(r"\s*([a-z_]+)\s*:\s*(.*?)\s*$", line)
        if m and not line.lstrip().startswith("#"):
            out.setdefault(m.group(1), []).append(m.group(2))
    return out


def relax_pins(text):
    """{key: sha256 of its values (one per line) or None when absent} for every key of RELAX_KEYS."""
    vals = config_values(text)
    return {k: hashlib.sha256("\n".join(vals[k]).encode()).hexdigest() if k in vals else None for k in RELAX_KEYS}


def relaxed(text):
    """{key: value} of every RELAX_KEYS key whose value in force is not its default (several lines: joined by
    newlines); case and spaces around commas do not count."""
    norm = lambda v: re.sub(r"\s*,\s*", ", ", v.strip().lower())
    vals = config_values(text)
    return {k: "\n".join(vals[k]) for k in RELAX_KEYS
            if k in vals and norm("\n".join(vals[k])) != norm(RELAX_DEFAULTS.get(k, "\0"))}


def base_config(root, base):
    """(the commit <base> names, the text of .aas/config committed there or None). A repo with no commit yet and
    base HEAD: (None, None). Raises Bad for a base that names no commit."""
    git = lambda *args: subprocess.run(["git", "-C", root] + list(args), capture_output=True)
    rev = git("rev-parse", "--verify", "--quiet", base + "^{commit}")
    if rev.returncode != 0:
        if base == "HEAD" and git("rev-parse", "--verify", "--quiet", "HEAD").returncode != 0:
            return None, None
        raise Bad("--base %s names no commit of %s" % (base, root))
    sha = rev.stdout.decode().strip()
    shown = git("show", "%s:.aas/config" % sha)
    if shown.returncode != 0:
        if git("cat-file", "-e", "%s:.aas/config" % sha).returncode == 0:
            raise Bad("git show %s:.aas/config failed" % sha)
        return sha, None
    return sha, shown.stdout.decode("utf-8", "replace")


def relax_record(root, base="HEAD", earlier=None):
    """(the needs_human lines that refuse, the record for preflight.json) of <root>/.aas/config's RELAX_KEYS.
    The base commits .aas/config: a key whose value differs from that copy refuses. It does not (untracked,
    ignored, or no commit yet): the first pins of this task — `config_pins_first` (else `config_pins`) of <earlier>,
    the task's earlier preflight.json of this root, else the values read now — and a key that differs from them
    refuses. A missing file is the defaults (all None), pinned the same way."""
    root = os.path.realpath(root)
    path = os.path.join(root, ".aas", "config")
    now = None
    if os.path.isfile(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            now = f.read()
    sha, then = base_config(root, base)
    pins = relax_pins(now)
    rec = {"config_pins": pins, "config_relaxed": relaxed(now)}
    if then is not None:
        was = relax_pins(then)
        rec["config_base"] = sha
        return ["needs_human: .aas/config %s differs from %s — commit it on the base first" % (k, sha[:12])
                for k in RELAX_KEYS if pins[k] != was[k]], rec
    first = None
    if isinstance(earlier, dict) and isinstance(earlier.get("root"), str) and \
            os.path.realpath(earlier["root"]) == root:
        first = earlier.get("config_pins_first") or earlier.get("config_pins")
    if not isinstance(first, dict):
        first = pins
    rec.update(config_base=UNTRACKED, config_pins_first=first)
    return ["needs_human: .aas/config %s changed during the task (pinned at its first preflight)" % k
            for k in RELAX_KEYS if first.get(k) != pins[k]], rec


def relax_drift(root, base="HEAD", earlier=None):
    """([every RELAX_KEYS key relax_record refuses], `config_base`, the pins read now). With no base copy, <earlier>
    (the task's preflight.json) must give the first pins: without it this raises Bad (fail closed)."""
    sha, then = base_config(os.path.realpath(root), base)
    if then is None and not (isinstance(earlier, dict) and (earlier.get("config_pins_first")
                                                            or earlier.get("config_pins"))):
        raise Bad(".aas/config is not committed on %s and no first pins were given" % (sha or base)[:12])
    lines, rec = relax_record(root, base, earlier)
    keys = [re.match(r"needs_human: \.aas/config (\S+)", l).group(1) for l in lines]
    return keys, rec["config_base"], rec["config_pins"]


def config_sha256(root):
    """The sha256 of the bytes of <root>/.aas/config as preflight read it (None when there is no such file).
    done_check honours the trust key `continuous_deploy: no` only while the config still has this sha."""
    path = os.path.join(root, ".aas", "config")
    return sha256(path) if os.path.isfile(path) else None


def reuse_refusal(old, root):
    """Why an older preflight.json may not be reused for the repo at <root> ("" when it may): it must record
    this repo's top (its `root`, a real path) — a file of another repo, or one with no `root`, is refused."""
    recorded = old.get("root") if isinstance(old, dict) else None
    if not isinstance(recorded, str) or not recorded:
        return "the file records no repo root (made before roots were recorded)"
    if os.path.realpath(recorded) != root:
        return "the file was made for another repo (%s), not %s" % (recorded, root)
    return ""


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
            and o.get("keychain") == entry.get("keychain") and o.get("runtime") == entry.get("runtime")
            and o.get("confined") in ("yes", "no") and o.get("images") in ("yes", "no"))
    return o if same else None


def cmd_check(a):
    refusal = not_macos()
    if refusal:
        print(refusal)
        return 2
    missing = packaging_missing()
    if missing:
        print("packaging: missing from the skill: " + ", ".join(missing))
        return 2
    root = os.path.realpath(a.root)
    if a.author not in AGENTS:
        raise Bad("--author must be one of " + ", ".join(AGENTS))
    if not os.path.isdir(os.path.join(root, ".git")) and not os.path.isfile(os.path.join(root, ".git")):
        raise Bad("--root is not the top of a git checkout: " + root)
    config_sha = config_sha256(root)
    try:                                        # the task's earlier preflight.json: its first pins win
        with open(a.out, encoding="utf-8") as f:
            earlier = json.load(f)
    except (OSError, ValueError):
        earlier = None
    refusals, relax = relax_record(root, a.base, earlier)
    if refusals:
        for line in refusals:
            print(line)
        return 3
    providers, excluded = providers_of(root)
    old, reuse_refused = None, ""
    if a.reuse:
        try:
            with open(a.reuse, encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError) as e:
            raise Bad("--reuse: " + str(e))
        reuse_refused = reuse_refusal(old, root)
        if reuse_refused:           # another repo's file (or one that does not say): nothing of it is reused
            print("preflight: --reuse refused, every agent is probed — %s" % reuse_refused, file=sys.stderr)
            old = None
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
            e["keychain"] = keychain_of(agent)
            if not e["binary"]:
                e["reason"] = "%s not found on PATH" % spec["binary"]
                continue
            e["version"] = version_of(e["binary"])
            e["runtime"] = cli_runtime(e["binary"])     # the one JavaScript runtime its call may run, if any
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
        level, level_why, level_raise = independence(a.author, entries, excluded, root)
        journal = []
        for agent in providers:
            e = entries[agent]
            journal.append("preflight: %s confined=%s images=%s flags=%s env=clean" % (
                agent, e["confined"], e["images"], e["flags"] or "missing (not checked: %s)" % e["reason"]))
        report = {"created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                  "host": socket.gethostname(), "platform": platform.system().lower(), "author": a.author,
                  "root": root, "config_sha256": config_sha,
                  "sandbox": sandbox, "profile": PROFILE, "policy_sha256": policy, "env": "clean",
                  "selftest": {"sandbox": sandbox, "passed": True, "checks": SELFTEST},
                  "providers": {k: v for k, v in entries.items() if v["in_providers"]},
                  "excluded": excluded, "seats": result, "independence": level, "independence_why": level_why,
                  "independence_raise": level_raise, "journal": journal}
        report.update(relax)
        if reuse_refused:
            report["reuse_refused"] = reuse_refused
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
    print("independence: %d (%s)" % (level, level_why))
    for line in level_raise:
        print(line)
    if level < 2 and not level_raise:
        print("independence: no .aas/config line raises it (%s)" % level_why.split("; ", 2)[-1])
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
    refusal = not_macos()
    if refusal:
        print(refusal, file=sys.stderr)
        return 3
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
        same = (sandbox == OWN_SANDBOX.get(system) and policy_sha(sandbox) == report.get("policy_sha256")
                and test.get("passed") is True and test.get("sandbox") == sandbox)
    except OSError:
        same = False
    if not same:
        print("preflight wrap: refused — no tested sandbox, or reviewer.sb or preflight.py changed since "
              "preflight; run check again", file=sys.stderr)
        return 3
    if entry.get("keychain") == "no" and a.agent in ENV_LOGIN and a.agent in KEYCHAIN_AGENTS \
            and not any(os.environ.get(n) for n in ENV_LOGIN[a.agent]):
        print("preflight wrap: refused — %s was checked with its login from the environment (keychain=no) and "
              "none of %s is set now; run check again" % (a.agent, ", ".join(ENV_LOGIN[a.agent])), file=sys.stderr)
        return 3
    if os.path.basename(cmd[0]) != AGENTS[a.agent]["binary"]:
        print("preflight wrap: refused — %s is not the program of %s" % (cmd[0], a.agent), file=sys.stderr)
        return 3
    why = call_problem(a.agent, cmd[1:])
    if why:
        print("preflight wrap: refused — not the read-only call command of %s: %s (references/reviewers.md, "
              "\"The call commands\")" % (a.agent, why), file=sys.stderr)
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
    proxy = Proxy()
    try:
        argv, env, passed = wrapped(a.agent, entry, adir, os.path.realpath(os.getcwd()), [exe] + cmd[1:], sandbox,
                                    proxy.port)
    except Unconfinable as e:
        print("preflight wrap: refused — %s" % e, file=sys.stderr)
        return 3
    print("preflight wrap: env=clean passed=%s proxy=127.0.0.1:%d" % (",".join(passed) or "none", proxy.port),
          file=sys.stderr)
    sys.stdout.flush()
    sys.stderr.flush()
    serve_until_parent_exits(proxy)
    os.execve(argv[0], argv, env)


def main():
    refusal = not_macos()           # macOS only: the first thing done anywhere else (references/reviewers.md)
    if refusal:
        print(refusal, file=sys.stderr if sys.argv[1:2] == ["wrap"] else sys.stdout)
        return 3 if sys.argv[1:2] == ["wrap"] else 2
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="sub")
    c = sub.add_parser("check")
    c.add_argument("--root", required=True)
    c.add_argument("--author", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("--reuse")
    c.add_argument("--base", default="HEAD")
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
