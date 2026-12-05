#!/usr/bin/env python3
r"""Run a command with a real time limit, or run a long command across several tool calls.

Agent hosts cap one tool call (often at 10 minutes) while a build, a test
suite or a reviewer call may need longer. This script is the one sanctioned
way to run such a command without losing its exit code.

  run_logged.py run   [--timeout 900] [--idle N] [--stdin FILE] [--out FILE] [--err FILE] [--touch FILE]
                      [--role ROLE] [--source FILE:LINE|standard|.aas/config:N] [ENV] -- <cmd...>
      Foreground, in its own process group. When the limit is passed the whole
      group is killed. --out FILE takes stdout only and --err FILE stderr
      only; a stream without its option stays on this script's stdout or
      stderr. To keep both streams in one file give both options the same
      path (many test runners report on stderr). Exit: the command's exit code;
            124 killed: ran longer than --timeout;
            125 killed: printed nothing for --idle seconds (only with --idle).
      Before the command starts, `run` prints on stderr the ENV lines below,
      `run_logged: head=<git HEAD of the working directory|none> cwd=<dir>`,
      `run_logged: tree=<tree sha|none>` (TREE below),
      `run_logged: cmd=<the command, shell-quoted>` (a backslash written `\\`,
      a line break `\n`), and `run_logged: role=<ROLE>` and
      `run_logged: source=<FILE:LINE>` when given.

  run_logged.py start <dir> [--stdin FILE] [--err FILE] [--register FILE] [--reuse] [--role ROLE]
                      [--source FILE:LINE|standard|.aas/config:N] [ENV] -- <cmd...>
      Start detached. Output goes to <dir>/out.log, the exit code to <dir>/exit.
      The command line is saved as <dir>/cmdline, one argument per line (a
      backslash is written `\\`, a line break inside an argument `\n`);
      <dir>/cmd the same command on one line, shell-quoted; <dir>/pid and
      <dir>/pid_start the supervisor's pid and start time (`ps -o lstart=`:
      a pid another process holds later is never waited on or killed);
      <dir>/env holds the environment line below; <dir>/home holds `private allowed=<paths|none>
      credential=<paths|none> missing=<paths|none>` (paths joined by `,`) and
      then `path: <the private HOME>`, or `real (<why>)`, and without
      --clean-env `real (inherited environment)`; <dir>/head the git HEAD of the
      working directory when the command started (`none` outside a
      repository), <dir>/cwd that directory, <dir>/tree the TREE sha (or
      `none`), <dir>/envfp the sha256 of the command's environment (the env
      line, the <dir>/home text, every NAME=value sorted); with --stdin, <dir>/stdin holds
      `<sha256> <absolute path>` of that file as it was at the start;
      <dir>/prompt holds one line `<sha256> <absolute path>` per prompt file
      the command is given, in this order: --stdin, `--prompt-file <file>`, a
      file named in a `-p`/`--prompt`/`--print` text (`<sha256> -` of the text
      when it names no file); <dir>/role holds --role and <dir>/source
      --source; <dir>/load holds the machine's 1-minute load average when the
      command started (`unknown` where the system does not report one).
      With --err, stderr goes to that file instead of into out.log (for a
      command whose stdout is an answer to be parsed). With --register, one
      line `<iso time> <dir> <pid>` is appended to that file, so a later
      session can find a run its starter never collected.
      A run directory is used once. A <dir> that already holds a run
      (finished, still running, or gone without an exit code) is refused:
      nothing is started and nothing in it is overwritten. A retry or a redo
      takes a new directory. For a gate command it must be `<dir>-r2`, then
      `<dir>-r3`: the only rerun names gate_receipt.py reads.
      With --reuse (needs --register, refuses --err), a run of the register
      file, newest first, is taken instead of a new one when it has an exit,
      no `killed` file, an exit that is not 127 or 128 and above, is not
      itself a reused copy, and its cmdline, cwd, head, tree (not `none`),
      envfp, role, source, stdin and prompt files are byte for byte what this
      start writes. Nothing runs: every file of that run is copied into <dir>
      with its modification time, <dir>/reused holds the earlier run's
      absolute path, `reused: <earlier dir>` is printed, and `wait <dir>`
      returns its exit. The copy is not registered.
      Exit: 0 started; 127 the command does not exist (nothing was started);
            64 <dir> already holds a run (nothing was started).

  run_logged.py wait  <dir> [--max 540] [--total 1800] [--idle 600] [--touch FILE]
      Wait up to --max seconds for the command started in <dir>. <dir>/total
      keeps the largest --total any wait on the run was given (seconds).
      Exit: the command's exit code when it has finished;
            75 still running (call `wait` again);
            124 killed: ran longer than --total;
            125 killed: printed nothing for --idle seconds.

  run_logged.py pending <register file>
      List every registered run that has no exit code yet, one per line:
      `<dir> pid <pid> alive|dead started <iso time>`. A dead run whose
      directory and whose call directory `<tmp>/aas-<slug>.<x>/` are both gone
      (station 8 removed that tmp: path) is not listed.
      Exit: 0 nothing is pending (or the file does not exist);
            75 at least one run is pending: `wait` on each (a dead one ends
               with 127 at once).

TREE: `git write-tree` of a temporary copy of the working tree's index after
`git add -A` at the top level: index and working tree, tracked and untracked
files, never the ignored ones. Equal trees are equal file contents.

--role ROLE: what the command is to the gate (lint, test, build, oracle …):
letters, digits and `_.:-`, at most 64 characters. --source FILE:LINE: where
its text comes from; FILE (relative to the working directory) must have that
line. --source standard (the stack's default runner) and --source
.aas/config:<n> (a `gate_cmd:` line of the main checkout's .aas/config) are
taken as given: gate_receipt.py checks them. Both are refused with 64 when
malformed.

ENV, for `run` and `start`:
  --clean-env        run the command with an allowlisted environment only:
                     PATH, HOME, USER, LOGNAME, SHELL, LANG, LC_*, TERM,
                     TMPDIR, TZ, CI and toolchain locations (CARGO_HOME,
                     RUSTUP_HOME, GOPATH, GOROOT, GOCACHE, GOMODCACHE,
                     JAVA_HOME, GRADLE_USER_HOME, ANDROID_HOME,
                     ANDROID_SDK_ROOT, ANDROID_NDK_HOME, NVM_DIR, PNPM_HOME,
                     PYENV_ROOT, VIRTUAL_ENV, npm_config_cache, DEVELOPER_DIR,
                     SDKROOT, DOTNET_ROOT, FLUTTER_ROOT, PUB_CACHE, GEM_HOME,
                     GEM_PATH, XDG_CACHE_HOME, XDG_CONFIG_HOME, XDG_DATA_HOME)
                     MAESTRO_DRIVER_STARTUP_TIMEOUT and PYTHONDONTWRITEBYTECODE
                     (a Python run then writes no __pycache__). It always sets
                     MAESTRO_CLI_NO_ANALYTICS=1, whatever was set or passed.
  --pass-env NAME    also pass NAME (repeatable; only with --clean-env). A name
                     that looks like a credential or a shared target (it holds
                     KEY, TOKEN, SECRET, PASSWORD, PASSWD, CREDENTIAL, AUTH,
                     PRIVATE, COOKIE, KUBECONFIG, AWS_, GOOGLE_, GCP_, AZURE_,
                     GITHUB_, GH_, DATABASE_URL, _DSN, _URL, _URI,
                     CONNECTION or MAESTRO_CLOUD, in any case) is refused
                     with 64 unless --allow-credential-env is also given.
  --allow-credential-env  see --pass-env and --home-allow.
  --home-allow PATH  also link HOME/PATH into the private HOME (repeatable;
                     only with --clean-env). A path that is, holds or lies
                     inside a credential path below is refused with 64
                     unless --allow-credential-env is also given.
  With --clean-env, HOME is a private directory (<tmp>/aas-home-<uid>/<key>,
  stable for one real HOME and one set of allowed paths, so caches and
  daemons are found again) that holds:
    - links to the toolchain and cache paths of _secrets.py's HOME_LINKS
      that exist under the real HOME (.gradle/{caches,wrapper,jdks,native},
      .m2/repository, .cargo/{registry,git,bin}, .rustup, go/pkg/mod, .cache/…,
      .npm/_cacache, .pub-cache, .android, .nvm, .pyenv, .local/bin,
      Library/Developer, Library/Caches, Library/Android/sdk …);
    - .gradle/gradle.properties copied without the lines whose key matches
      pass, secret, token, cred, auth, apikey, api_key, signing, key or private
      (any case) or whose value holds a credential;
    - .gitconfig with user.name, user.email, init.defaultBranch, the
      line-ending settings and the git-lfs filter of your configuration;
    - never a credential path of HOME_CREDENTIALS (.npmrc, .netrc, .aws, .ssh,
      .docker, .config/gh, .git-credentials, .pypirc, .gem/credentials, .kube,
      .gitconfig, .m2/settings.xml, .cargo/credentials, .gnupg, the agent
      CLIs' logins, Library/Keychains …): one a command left there is removed
      before the next run.
  GRADLE_USER_HOME is set to its .gradle (a JVM takes user.home from the
  account, not from HOME); CARGO_HOME, PUB_CACHE, XDG_CONFIG_HOME and
  XDG_DATA_HOME, when set, point into it, built from the directory each named.
  git gets an empty credential.helper (GIT_CONFIG_COUNT) and
  GIT_TERMINAL_PROMPT=0. The private HOME is not a sandbox: a program that
  reads the account database (ssh, a JVM's user.home) or an absolute path
  still reaches the real files; it keeps a tool that follows HOME away from
  your credentials. `gate_home: real` in <root>/.aas/config (root: the main
  checkout of the repository the command runs in; a human sets it) keeps the
  real HOME.
  The command's environment is announced on stderr before it starts:
      run_logged: env=clean passed=<names|none>     or     run_logged: env=inherited
      run_logged: home=private allowed=<paths|none> credential=<paths|none> missing=<paths|none>
                                                    or     run_logged: home=real (gate_home: real in <file>)
  and `wait` prints those lines again, from <dir>/env and <dir>/home, before
  the timing line (`run_logged: home=real (inherited environment)` without
  --clean-env).

--touch FILE: while the command runs, the modification time of FILE (the task
lock) is refreshed every few seconds, so another session can see that this one
is alive. A FILE that does not exist is not created.

When a command has ended, `run` and `wait` print one line on stderr:
      run_logged: start=<iso time> elapsed=<seconds> exit=<code>
Limits are measured in wall-clock time. When this script sees the clock jump
(the machine slept), it adds `run_logged: the machine slept about <s>s
during this run` before that line: a kill that follows a sleep is a transport
failure to retry, not a result.

In all three:
      127 the command could not be executed (not found, not executable), or
          the started command is gone and left no exit code;
      128+N the command was killed by signal N (137 = SIGKILL, 143 = SIGTERM);
      64 this script was called wrongly (the command did not run).

A killed command is a failed command. Never treat 75 as success.
"""
import hashlib
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _secrets import clean_env, private_home  # noqa: E402

USAGE = 64
NOT_RUN = 127

# Runs the command, then records its exit code atomically: `wait` never sees a half-written file.
SUPERVISOR = r"""
import os, subprocess, sys
target = sys.argv[1]
try:
    code = subprocess.call(sys.argv[2:])
except OSError as err:
    sys.stderr.write("run_logged: cannot execute %s: %s\n" % (sys.argv[2], err.strerror or err))
    sys.stderr.flush()
    code = 127
if code < 0:
    code = 128 - code
tmp = target + ".tmp"
with open(tmp, "w") as handle:
    handle.write(str(code))
os.replace(tmp, target)
"""


class Usage(Exception):
    pass


def split(argv):
    if "--" not in argv:
        if any(arg in ("-h", "--help") for arg in argv):
            return argv, []
        raise Usage("put `--` before the command")
    i = argv.index("--")
    return argv[:i], argv[i + 1:]


ENV_FLAGS = {"--clean-env", "--allow-credential-env"}
LIST_FLAGS = {"--pass-env", "--home-allow"}
ROLE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}")
SLEPT = 30  # seconds: a longer gap between two polls means the machine slept


def parse(opts, flags, positional, switches=frozenset()):
    """Return (positional values, {flag: value}); anything unexpected is a usage error.

    `--pass-env` and `--home-allow` collect a list; a name in `switches` takes no value.
    """
    values, found, i = [], {}, 0
    while i < len(opts):
        arg = opts[i]
        if arg in switches:
            found[arg] = True
            i += 1
        elif arg in LIST_FLAGS and arg in flags:
            if i + 1 >= len(opts):
                raise Usage(f"{arg} needs a value")
            found.setdefault(arg, []).append(opts[i + 1])
            i += 2
        elif arg in flags:
            if i + 1 >= len(opts):
                raise Usage(f"{arg} needs a value")
            found[arg] = opts[i + 1]
            i += 2
        elif arg.startswith("-"):
            raise Usage(f"unknown option {arg}")
        else:
            values.append(arg)
            i += 1
    if len(values) != positional:
        raise Usage("expected exactly one path" if positional else f"unexpected argument {values[0]}")
    return values, found


def config_root():
    """The main checkout of the repository that holds the working directory (it owns .aas/), or None."""
    try:
        done = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                              capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return os.path.dirname(done.stdout.strip().rstrip("/")) if done.returncode == 0 and done.stdout.strip() else None


def gate_home_real():
    """The config file when <root>/.aas/config says `gate_home: real` (a human's choice), else None."""
    root = config_root()
    if not root:
        return None
    path = os.path.join(root, ".aas", "config")
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except OSError:
        return None
    values = [m.group(1).strip() for m in (re.match(r"\s*gate_home\s*:(.*)$", line) for line in lines) if m]
    if len(values) > 1:
        raise Usage(f"gate_home is given {len(values)} times in {path}")
    return path if values == ["real"] else None


def environment(found):
    """(environment for the command or None to inherit, the lines that announce it, the text of <dir>/home)."""
    if "--clean-env" not in found:
        if any(flag in found for flag in ("--pass-env", "--allow-credential-env", "--home-allow")):
            raise Usage("--pass-env, --home-allow and --allow-credential-env need --clean-env")
        return None, ["run_logged: env=inherited"], "real (inherited environment)\n"
    try:
        env, names = clean_env(found.get("--pass-env", []), "--allow-credential-env" in found)
    except ValueError as err:
        raise Usage(str(err))
    shown = ",".join(name if name in env else f"{name}(unset)" for name in names)
    lines = [f"run_logged: env=clean passed={shown or 'none'}"]
    config = gate_home_real()
    if config:
        lines.append(f"run_logged: home=real (gate_home: real in {config})")
        return env, lines, f"real (gate_home: real in {config})\n"
    try:
        changes, record = private_home(env, found.get("--home-allow", []), "--allow-credential-env" in found)
    except ValueError as err:
        raise Usage(str(err))
    except OSError as err:
        raise Usage(f"cannot build the private HOME: {err}")
    env.update(changes)
    state = " ".join(f"{key}={','.join(record[key]) or 'none'}" for key in ("allowed", "credential", "missing"))
    lines.append(f"run_logged: home=private {state}")
    return env, lines, f"private {state}\npath: {record['path']}\n"


def git_head():
    """git HEAD of the working directory, or `none` outside a repository or before its first commit."""
    try:
        done = subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], capture_output=True, text=True,
                              timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return "none"
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else "none"


def tree_hash():
    """TREE of the working directory: `git write-tree` of a temporary copy of its index after `git add -A` at the top
    level (tracked and untracked files, never ignored ones), or `none` outside a repository or when git fails."""
    import tempfile
    def git(*args, env=None):
        done = subprocess.run(["git", *args], capture_output=True, text=True, timeout=120, env=env)
        return done.stdout.strip() if done.returncode == 0 else None
    tmp = None
    try:
        top, index = git("rev-parse", "--show-toplevel"), git("rev-parse", "--path-format=absolute", "--git-path", "index")
        if not top or not index:
            return "none"
        handle, tmp = tempfile.mkstemp(prefix="run_logged-index.")
        os.close(handle)
        if os.path.isfile(index):
            shutil.copyfile(index, tmp)
        else:
            os.remove(tmp)                     # no index yet: git starts an empty one
        env = dict(os.environ, GIT_INDEX_FILE=tmp)
        if git("-C", top, "add", "-A", env=env) is None:
            return "none"
        return git("-C", top, "write-tree", env=env) or "none"
    except (OSError, subprocess.TimeoutExpired):
        return "none"
    finally:
        for path in (tmp, f"{tmp}.lock") if tmp else ():
            if os.path.isfile(path):
                os.remove(path)


def env_fingerprint(env, env_lines, home):
    """<dir>/envfp: sha256 of the env line, the <dir>/home text and every NAME=value the command gets, sorted."""
    names = env if env is not None else os.environ
    text = env_lines[0] + "\n" + home + "".join(f"{k}={names[k]}\n" for k in sorted(names))
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


# The files a reused run must hold byte for byte as this start would write them.
REUSE_KEYS = ("cmdline", "cwd", "head", "tree", "envfp", "role", "source", "stdin", "prompt")


def reusable(register, want):
    """The newest run of the register file whose REUSE_KEYS files equal `want` ({name: text or None}), that ended
    with an exit it gave itself (no `killed`, not 127, not a signal) and is not a reused copy; else None."""
    try:
        lines = open(register).read().splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        parts = line.split(" ")
        if len(parts) < 3:
            continue
        work = " ".join(parts[1:-1])
        code = read_code(os.path.join(work, "exit"))
        if code is None or code == NOT_RUN or code >= 128 or code < 0:
            continue
        if any(os.path.exists(os.path.join(work, name)) for name in ("killed", "reused")):
            continue
        have = {}
        for name in REUSE_KEYS:
            try:
                with open(os.path.join(work, name)) as handle:
                    have[name] = handle.read()
            except OSError:
                have[name] = None
        if have == want:
            return os.path.abspath(work)
    return None


def role_source(found):
    """(role or None, source `FILE:LINE`, `standard`, `.aas/config:<n>` or None); a bad value is a usage error."""
    role, source = found.get("--role"), found.get("--source")
    if role is not None and not ROLE.fullmatch(role):
        raise Usage(f"--role {role!r}: letters, digits and `_.:-`, at most 64 characters (lint, test, build …)")
    if source is not None and (source == "standard" or re.fullmatch(r"\.aas/config:[1-9][0-9]*", source)):
        # gate.md step 7: `standard` (the stack's default runner, its manifest on the base) and `.aas/config:<n>`
        # (a `gate_cmd:` line of the main checkout's .aas/config, which a worktree does not hold): gate_receipt.py
        # checks both against the base and the main checkout.
        return role, source
    if source is not None:
        found_ = re.fullmatch(r"(.+):([1-9][0-9]*)", source)
        if not found_:
            raise Usage(f"--source {source!r} is not FILE:LINE")
        path, number = found_.group(1), int(found_.group(2))
        try:
            lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
        except OSError as err:
            raise Usage(f"--source {source}: cannot read {path} from {os.getcwd()}: {err.strerror}")
        if number > len(lines):
            raise Usage(f"--source {source}: {path} has {len(lines)} lines")
    return role, source


PROMPT_TEXT = ("-p", "--prompt", "--print")


def prompts(cmd, stdin):
    """Lines of <dir>/prompt: `<sha256> <absolute path>` for each prompt file the command is given, in this order:
    --stdin, --prompt-file, a file named in a -p text; `<sha256> -` (of the text) for a -p text that names none."""
    def digest(path):
        try:
            with open(path, "rb") as handle:
                return hashlib.sha256(handle.read()).hexdigest()
        except OSError as err:
            raise Usage(f"cannot read the prompt file {path}: {err.strerror}")
    out = [f"{digest(stdin)} {os.path.abspath(stdin)}"] if stdin else []
    for i, arg in enumerate(cmd):
        flag, eq, value = arg.partition("=")
        if not eq:
            value = cmd[i + 1] if i + 1 < len(cmd) else None
        if flag == "--prompt-file" and value:
            if os.path.isfile(value):
                out.append(f"{digest(value)} {os.path.abspath(value)}")
        elif flag in PROMPT_TEXT and value and (eq or not value.startswith("-")):
            files = [token for token in (t.strip("\"'.,;:()") for t in [value] + value.split()) if token
                     and os.path.isfile(token)]
            for path in dict.fromkeys(files):
                out.append(f"{digest(path)} {os.path.abspath(path)}")
            if not files:
                out.append(f"{hashlib.sha256(value.encode()).hexdigest()} -")
    return out


def one_line(text):
    return text.replace("\\", "\\\\").replace("\n", "\\n")


def clock(state):
    """Call once per poll: adds to state[1] the seconds the wall clock jumped (the machine slept)."""
    now = time.time()
    if now - state[0] > SLEPT:
        state[1] += now - state[0]
    state[0] = now
    return now


def slept_note(state):
    if state[1]:
        print(f"run_logged: the machine slept about {int(state[1])}s during this run", file=sys.stderr)


def seconds(found, name, default):
    raw = found.get(name, default)
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        raise Usage(f"{name} needs a number of seconds, got {raw!r}")
    if value <= 0:
        raise Usage(f"{name} must be greater than 0")
    return value


def same_file(a, b):
    return os.path.realpath(a) == os.path.realpath(b)


def open_file(path, mode, what):
    try:
        return open(path, mode)
    except OSError as err:
        raise Usage(f"cannot open {what} {path}: {err.strerror}")


def write_atomic(path, text):
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w") as handle:
        handle.write(text)
    os.replace(tmp, path)


def iso(stamp):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(stamp))


def timing(started, ended, code):
    print(f"run_logged: start={iso(started)} elapsed={max(0, int(round(ended - started)))} exit={code}", file=sys.stderr)


def heartbeat(path, state):
    """Refresh the mtime of the --touch file, at most once every 5 seconds. Never creates it."""
    if not path or time.time() - state[0] < 5:
        return
    state[0] = time.time()
    try:
        if os.path.isfile(path):
            os.utime(path, None)
    except OSError:
        pass


def start_time(pid):
    """The start time `ps -o lstart=` gives for pid (spaces collapsed), "" when no process has it, None when ps
    cannot tell."""
    try:
        done = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, text=True, timeout=20)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return " ".join(done.stdout.split()) if done.returncode in (0, 1) else None


def reused(pid, work):
    """True when <work>/pid_start names the supervisor's start time and the process now holding pid started at
    another time: the pid was reused, so neither it nor its group is this run's."""
    try:
        recorded = " ".join(open(os.path.join(work, "pid_start")).read().split())
    except (OSError, TypeError):
        return False
    now = start_time(pid)
    return bool(recorded and now and now != recorded)


def kill_group(pid, work=None):
    if work and reused(pid, work):
        return  # another process holds the pid now; our group is gone (a pid is not reused while its group lives)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError):
            return  # the group is gone (macOS reports EPERM once only zombies remain)
        time.sleep(2)


def alive(pid, work=None):
    """pid runs; with work, it is still the supervisor <work>/pid_start recorded (not a reused pid)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return not (work and reused(pid, work))


def exit_code(code):
    """A command killed by signal N reports 128+N, as a shell would."""
    return 128 - code if code < 0 else code


def pump(source, sink, stamp):
    for chunk in iter(lambda: source.read1(65536), b""):
        stamp[0] = time.time()
        try:
            sink.write(chunk)
            sink.flush()
        except (OSError, ValueError):
            pass
    source.close()


def cmd_run(argv):
    opts, cmd = split(argv)
    _, found = parse(opts, {"--timeout", "--idle", "--stdin", "--out", "--err", "--touch", "--role", "--source"}
                     | LIST_FLAGS, 0, ENV_FLAGS)
    if not cmd:
        raise Usage("no command after `--`")
    role, source = role_source(found)
    env, env_lines, _ = environment(found)
    timeout = seconds(found, "--timeout", "900")
    idle = seconds(found, "--idle", None)
    stdin = open_file(found["--stdin"], "rb", "--stdin file") if "--stdin" in found else subprocess.DEVNULL
    files = [found[name] for name in ("--out", "--err") if name in found]
    out = open_file(found["--out"], "wb", "--out file") if "--out" in found else None
    if out is not None and "--err" in found and same_file(found["--out"], found["--err"]):
        err = out                       # one handle: two would overwrite each other's lines
    else:
        err = open_file(found["--err"], "wb", "--err file") if "--err" in found else None
    # With an idle limit, output that is not going to a file is piped through us so it can be watched.
    watch_out = idle is not None and out is None
    watch_err = idle is not None and err is None
    for line in env_lines + [f"run_logged: head={git_head()} cwd={one_line(os.getcwd())}",
                             f"run_logged: tree={tree_hash()}",
                             f"run_logged: cmd={one_line(shlex.join(cmd))}"] + \
            ([f"run_logged: role={role}"] if role else []) + ([f"run_logged: source={source}"] if source else []):
        print(line, file=sys.stderr, flush=True)
    try:
        proc = subprocess.Popen(
            cmd, stdin=stdin,
            stdout=subprocess.PIPE if watch_out else out,
            stderr=subprocess.PIPE if watch_err else err,
            start_new_session=True, env=env,
        )
    except OSError as failure:
        print(f"run_logged: cannot execute {cmd[0]}: {failure.strerror or failure}", file=sys.stderr)
        return NOT_RUN
    def stop(signum, _frame):
        # If this script is told to stop, the foreground command must not live on as an orphan.
        kill_group(proc.pid)
        sys.exit(128 + signum)

    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, stop)
    started = time.time()
    stamp = [started]
    pumps = []
    if watch_out:
        pumps.append(threading.Thread(target=pump, args=(proc.stdout, sys.stdout.buffer, stamp), daemon=True))
    if watch_err:
        pumps.append(threading.Thread(target=pump, args=(proc.stderr, sys.stderr.buffer, stamp), daemon=True))
    for thread in pumps:
        thread.start()

    def last_output():
        latest = stamp[0]
        for path in files:
            try:
                latest = max(latest, os.path.getmtime(path))
            except OSError:
                pass
        return latest

    reason = None
    beat = [0.0]
    sleep_state = [started, 0.0]
    while True:
        heartbeat(found.get("--touch"), beat)
        try:
            code = proc.wait(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            pass
        now = clock(sleep_state)
        if now - started > timeout:
            reason = 124
        elif idle is not None and now - last_output() > idle:
            reason = 125
        if reason:
            kill_group(proc.pid)
            proc.wait()
            break
    for thread in pumps:
        thread.join(timeout=5)
    shown = " ".join(cmd)[:120]
    if reason == 124:
        print(f"timed out after {int(timeout)}s: {shown}", file=sys.stderr)
    elif reason == 125:
        print(f"killed: no output for {int(idle)}s: {shown}", file=sys.stderr)
    elif code < 0:
        print(f"killed by signal {-code}: {shown}", file=sys.stderr)
    final = reason or exit_code(code)
    clock(sleep_state)
    slept_note(sleep_state)
    timing(started, time.time(), final)
    return final


def load_average():
    """The 1-minute load average as text, or `unknown`."""
    try:
        return f"{os.getloadavg()[0]:.2f}"
    except (OSError, AttributeError):
        return "unknown"


def cmd_start(argv):
    opts, cmd = split(argv)
    values, found = parse(opts, {"--stdin", "--err", "--register", "--role", "--source"} | LIST_FLAGS, 1,
                          ENV_FLAGS | {"--reuse"})
    if not cmd:
        raise Usage("no command after `--`")
    if "--reuse" in found and ("--register" not in found or "--err" in found):
        raise Usage("--reuse needs --register FILE (the runs it may reuse) and takes no --err")
    role, source = role_source(found)
    env, env_lines, home = environment(found)
    given = prompts(cmd, found.get("--stdin"))
    work = values[0]
    # A run directory is used once: an earlier run's answer and exit code are never overwritten.
    if any(os.path.exists(os.path.join(work, name)) for name in RUN_FILES):
        code, pid = read_code(os.path.join(work, "exit")), read_code(os.path.join(work, "pid"))
        state = (f"finished, exit {code}" if code is not None else
                 f"still running, pid {pid}" if pid is not None and alive(pid, work) else "left without an exit code")
        raise Usage(f"{work} already holds a run ({state}): `start` never reuses a run directory. Nothing was started "
                    "and nothing was overwritten; use a new directory (the same name with -r2, then -r3, added)")
    try:
        os.makedirs(work, exist_ok=True)
    except OSError as err:
        raise Usage(f"cannot create the run directory {work}: {err.strerror or err}")
    stdin_line = None
    if "--stdin" in found:
        with open_file(found["--stdin"], "rb", "--stdin file") as handle:
            stdin_line = f"{hashlib.sha256(handle.read()).hexdigest()} {os.path.abspath(found['--stdin'])}\n"
    record = {"cmdline": "".join(escape(arg) + "\n" for arg in cmd), "cwd": os.getcwd() + "\n",
              "head": git_head() + "\n", "tree": tree_hash() + "\n",
              "envfp": env_fingerprint(env, env_lines, home) + "\n", "role": role + "\n" if role else None,
              "source": source + "\n" if source else None, "stdin": stdin_line,
              "prompt": "".join(line + "\n" for line in given) if given else None}
    earlier = reusable(found["--register"], record) if "--reuse" in found and record["tree"] != "none\n" else None
    if earlier:
        for name in sorted(os.listdir(earlier)):
            if os.path.isfile(os.path.join(earlier, name)) and not name.endswith(".tmp"):
                shutil.copy2(os.path.join(earlier, name), os.path.join(work, name))
        write_atomic(os.path.join(work, "reused"), earlier + "\n")
        print(f"reused: {earlier}")
        return 0
    stdin = open_file(found["--stdin"], "rb", "--stdin file") if "--stdin" in found else subprocess.DEVNULL
    if "--err" in found and same_file(found["--err"], os.path.join(work, "out.log")):
        raise Usage("--err names <dir>/out.log, where stderr goes anyway without --err")
    err = open_file(found["--err"], "wb", "--err file") if "--err" in found else subprocess.STDOUT
    register = open_file(found["--register"], "a", "--register file") if "--register" in found else None
    write_atomic(os.path.join(work, "cmd"), shlex.join(cmd) + "\n")
    write_atomic(os.path.join(work, "env"), env_lines[0] + "\n")
    write_atomic(os.path.join(work, "home"), home)
    write_atomic(os.path.join(work, "load"), load_average() + "\n")
    for name, text in record.items():
        if text is not None:
            write_atomic(os.path.join(work, name), text)
    for line in env_lines:
        print(line, file=sys.stderr)
    log = open(os.path.join(work, "out.log"), "wb")
    if shutil.which(cmd[0], path=(env if env is not None else os.environ).get("PATH")) is None:
        # Fail now instead of leaving a `wait` to find out.
        message = f"run_logged: cannot execute {cmd[0]}: not found or not executable"
        log.write((message + "\n").encode())
        log.close()
        write_atomic(os.path.join(work, "exit"), str(NOT_RUN))
        print(message, file=sys.stderr)
        return NOT_RUN
    proc = subprocess.Popen(
        [sys.executable, "-c", SUPERVISOR, os.path.join(work, "exit"), *cmd],
        stdin=stdin, stdout=log, stderr=err, start_new_session=True, env=env,
    )
    now = int(time.time())
    write_atomic(os.path.join(work, "started"), str(now))
    write_atomic(os.path.join(work, "pid"), str(proc.pid))
    stamp = start_time(proc.pid)
    if stamp:
        write_atomic(os.path.join(work, "pid_start"), stamp + "\n")
    if "--err" in found:
        write_atomic(os.path.join(work, "errpath"), os.path.abspath(found["--err"]))
    if register:
        register.write(f"{iso(now)} {os.path.abspath(work)} {proc.pid}\n")
        register.close()
    print(f"started pid {proc.pid}; log {os.path.join(work, 'out.log')}")
    return 0


RUN_FILES = ("exit", "exit.tmp", "killed", "errpath", "pid", "pid_start", "started", "out.log", "cmdline", "cmd", "env", "home",
             "head", "cwd", "tree", "envfp", "reused", "role", "source", "stdin", "prompt", "load", "total", "total.tmp")


def escape(arg):
    r"""One argument on one line of <dir>/cmdline: a backslash as `\\`, a line break as `\n`."""
    return arg.replace("\\", "\\\\").replace("\n", "\\n")


def read_code(path):
    """The recorded exit code, or None while there is none yet."""
    try:
        return int(open(path).read().strip())
    except (OSError, ValueError):
        return None


def record_total(work, total):
    """<dir>/total: the largest --total (seconds) any `wait` on this run was given, so the gate can hold it
    against gate_total_minutes; it only grows."""
    path = os.path.join(work, "total")
    old, total = read_code(path), int(-(-total // 1))        # whole seconds, rounded up
    if old is None or total > old:
        tmp = path + ".tmp"
        with open(tmp, "w") as handle:
            handle.write(f"{total}\n")
        os.replace(tmp, path)


def cmd_wait(argv):
    values, found = parse(argv, {"--max", "--total", "--idle", "--touch"}, 1)
    work = values[0]
    limit = seconds(found, "--max", "540")
    total = seconds(found, "--total", "1800")
    idle = seconds(found, "--idle", "600")
    exit_file, log, killed = os.path.join(work, "exit"), os.path.join(work, "out.log"), os.path.join(work, "killed")
    sleep_state = [time.time(), 0.0]

    def started_at():
        try:
            return int(open(os.path.join(work, "started")).read())
        except (OSError, ValueError):
            return None

    def finished(code):
        verdict = read_code(killed)
        final = verdict if verdict is not None else code
        for name, prefix in (("env", ""), ("home", "run_logged: home=")):
            try:
                print(prefix + open(os.path.join(work, name)).read().splitlines()[0].strip(), file=sys.stderr)
            except (OSError, IndexError):
                pass
        slept_note(sleep_state)
        begun = started_at()
        if begun is not None:
            try:
                timing(begun, os.path.getmtime(exit_file), final)
            except OSError:
                pass
        return final

    if os.path.isfile(os.path.join(work, "pid")):
        record_total(work, total)
    if read_code(exit_file) is not None:
        return finished(read_code(exit_file))
    try:
        pid = int(open(os.path.join(work, "pid")).read())
        started = int(open(os.path.join(work, "started")).read())
    except (OSError, ValueError):
        raise Usage(f"{work} holds no started command (run `start` first)")
    watched = [log]
    try:
        watched.append(open(os.path.join(work, "errpath")).read().strip())
    except OSError:
        pass
    deadline = time.time() + limit
    beat = [0.0]
    while True:
        clock(sleep_state)
        heartbeat(found.get("--touch"), beat)
        code = read_code(exit_file)
        if code is not None:
            return finished(code)
        if not alive(pid, work):
            time.sleep(0.5)                      # the exit file is renamed into place just before the supervisor ends
            if read_code(exit_file) is not None:
                continue
            kill_group(pid, work)                # whatever the lost supervisor left running must not live on
            write_atomic(exit_file, str(NOT_RUN))
            print("the started command is gone and left no exit code", file=sys.stderr)
            return finished(NOT_RUN)
        now = time.time()
        reason = None
        if now - started > total:
            reason = 124
        else:
            last = started
            for path in watched:
                try:
                    last = max(last, os.path.getmtime(path))
                except OSError:
                    pass
            if now - last > idle:
                reason = 125
        if reason:
            kill_group(pid, work)
            write_atomic(killed, str(reason))
            write_atomic(exit_file, str(reason))
            print("killed: over the total limit" if reason == 124 else "killed: no output", file=sys.stderr)
            return finished(reason)
        if now >= deadline:
            print("still running; call wait again", file=sys.stderr)
            return 75
        time.sleep(1)


CALL_DIR = re.compile(r"^(.*/aas-[a-z0-9][a-z0-9-]{0,39}\.[^/]+)/")


def removed_call_dir(work, pid):
    """True for a run that cannot be pending any more: its process is gone, its directory is gone, and so is the
    call directory `$W` (`<tmp>/aas-<slug>.<x>/`) it lay under (station 8 removed the tmp: path). A run whose
    process lives, or whose directory is merely missing elsewhere ($G), is still listed."""
    found = CALL_DIR.match(os.path.abspath(work))
    return bool(found) and not alive(pid, work) and not os.path.exists(work) and not os.path.exists(found.group(1))


def cmd_pending(argv):
    values, _ = parse(argv, set(), 1)
    try:
        lines = open(values[0]).read().splitlines()
    except FileNotFoundError:
        return 0
    except OSError as err:
        raise Usage(f"cannot read {values[0]}: {err.strerror}")
    latest = {}                                   # `start` registers a directory once; were it listed twice, the newest line counts
    for line in lines:
        parts = line.split(" ")
        if len(parts) < 3 or not parts[-1].isdigit():
            continue
        latest[" ".join(parts[1:-1])] = (parts[0], int(parts[-1]))
    pending = 0
    for work, (stamp, pid) in latest.items():
        if read_code(os.path.join(work, "exit")) is not None:
            continue
        recorded = read_code(os.path.join(work, "pid"))
        if recorded is not None and recorded != pid:
            continue                              # the pid file names another process: this line is not that directory's run
        if removed_call_dir(work, pid):
            continue                              # its $W was removed at station 8: nothing is left to wait on
        pending += 1
        print(f"{work} pid {pid} {'alive' if alive(pid, work) else 'dead'} started {stamp}")
    return 75 if pending else 0


def help_text():
    """The docstring and both lists of the private HOME, in full."""
    from _secrets import HOME_CREDENTIALS, HOME_LINKS
    return (__doc__ + "\nPrivate HOME, linked when present under the real HOME (HOME_LINKS):\n  "
            + "\n  ".join(HOME_LINKS) + "\n\nPrivate HOME, never linked or copied (HOME_CREDENTIALS):\n  "
            + "\n  ".join(HOME_CREDENTIALS) + "\n")


def main(argv):
    commands = {"run": cmd_run, "start": cmd_start, "wait": cmd_wait, "pending": cmd_pending}
    if argv and argv[0] in ("-h", "--help"):
        print(help_text())
        return 0
    if not argv or argv[0] not in commands:
        print(__doc__, file=sys.stderr)
        return USAGE
    own = argv[1:argv.index("--")] if "--" in argv else argv[1:]
    if any(arg in ("-h", "--help") for arg in own):
        print(help_text())
        return 0
    try:
        return commands[argv[0]](argv[1:])
    except Usage as problem:
        print(f"run_logged: usage: {problem}\n       run_logged.py --help shows the forms", file=sys.stderr)
        return USAGE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
