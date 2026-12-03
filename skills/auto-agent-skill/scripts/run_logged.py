#!/usr/bin/env python3
"""Run a command with a real time limit, or run a long command across several tool calls.

Agent hosts cap one tool call (often at 10 minutes) while a build, a test
suite or a reviewer call may need longer. This script is the one sanctioned
way to run such a command without losing its exit code.

  run_logged.py run   [--timeout 900] [--idle N] [--stdin FILE] [--out FILE] [--err FILE] [--touch FILE] -- <cmd...>
      Foreground, in its own process group. When the limit is passed the whole
      group is killed. Exit: the command's exit code;
            124 killed: ran longer than --timeout;
            125 killed: printed nothing for --idle seconds (only with --idle).

  run_logged.py start <dir> [--stdin FILE] [--err FILE] [--register FILE] -- <cmd...>
      Start detached. Output goes to <dir>/out.log, the exit code to <dir>/exit.
      With --err, stderr goes to that file instead of into out.log (for a
      command whose stdout is an answer to be parsed). With --register, one
      line `<iso time> <dir> <pid>` is appended to that file, so a later
      session can find a run its starter never collected.
      A run directory is used once. A <dir> that already holds a run
      (finished, still running, or gone without an exit code) is refused:
      nothing is started and nothing in it is overwritten. A retry or a redo
      takes a new directory (`<dir>-retry`, `<dir>-r2`).
      Exit: 0 started; 127 the command does not exist (nothing was started);
            64 <dir> already holds a run (nothing was started).

  run_logged.py wait  <dir> [--max 540] [--total 1800] [--idle 600] [--touch FILE]
      Wait up to --max seconds for the command started in <dir>.
      Exit: the command's exit code when it has finished;
            75 still running (call `wait` again);
            124 killed: ran longer than --total;
            125 killed: printed nothing for --idle seconds.

  run_logged.py pending <register file>
      List every registered run that has no exit code yet, one per line:
      `<dir> pid <pid> alive|dead started <iso time>`.
      Exit: 0 nothing is pending (or the file does not exist);
            75 at least one run is pending: `wait` on each (a dead one ends
               with 127 at once).

--touch FILE: while the command runs, the modification time of FILE (the task
lock) is refreshed every few seconds, so another session can see that this one
is alive. A FILE that does not exist is not created.

When a command has ended, `run` and `wait` print one line on stderr:
      run_logged: start=<iso time> elapsed=<seconds> exit=<code>

In all three:
      127 the command could not be executed (not found, not executable), or
          the started command is gone and left no exit code;
      128+N the command was killed by signal N (137 = SIGKILL, 143 = SIGTERM);
      64 this script was called wrongly (the command did not run).

A killed command is a failed command. Never treat 75 as success.
"""
import os
import shutil
import signal
import subprocess
import sys
import threading
import time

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


def parse(opts, flags, positional):
    """Return (positional values, {flag: value}); anything unexpected is a usage error."""
    values, found, i = [], {}, 0
    while i < len(opts):
        arg = opts[i]
        if arg in flags:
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


def kill_group(pid):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError):
            return  # the group is gone (macOS reports EPERM once only zombies remain)
        time.sleep(2)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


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
    _, found = parse(opts, {"--timeout", "--idle", "--stdin", "--out", "--err", "--touch"}, 0)
    if not cmd:
        raise Usage("no command after `--`")
    timeout = seconds(found, "--timeout", "900")
    idle = seconds(found, "--idle", None)
    stdin = open_file(found["--stdin"], "rb", "--stdin file") if "--stdin" in found else subprocess.DEVNULL
    files = [found[name] for name in ("--out", "--err") if name in found]
    out = open_file(found["--out"], "wb", "--out file") if "--out" in found else None
    err = open_file(found["--err"], "wb", "--err file") if "--err" in found else None
    # With an idle limit, output that is not going to a file is piped through us so it can be watched.
    watch_out = idle is not None and out is None
    watch_err = idle is not None and err is None
    try:
        proc = subprocess.Popen(
            cmd, stdin=stdin,
            stdout=subprocess.PIPE if watch_out else out,
            stderr=subprocess.PIPE if watch_err else err,
            start_new_session=True,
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
    while True:
        heartbeat(found.get("--touch"), beat)
        try:
            code = proc.wait(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            pass
        now = time.time()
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
    timing(started, time.time(), final)
    return final


def cmd_start(argv):
    opts, cmd = split(argv)
    values, found = parse(opts, {"--stdin", "--err", "--register"}, 1)
    if not cmd:
        raise Usage("no command after `--`")
    work = values[0]
    # A run directory is used once: an earlier run's answer and exit code are never overwritten.
    if any(os.path.exists(os.path.join(work, name)) for name in ("exit", "exit.tmp", "killed", "errpath", "pid", "started", "out.log")):
        code, pid = read_code(os.path.join(work, "exit")), read_code(os.path.join(work, "pid"))
        state = (f"finished, exit {code}" if code is not None else
                 f"still running, pid {pid}" if pid is not None and alive(pid) else "left without an exit code")
        raise Usage(f"{work} already holds a run ({state}): `start` never reuses a run directory. Nothing was started "
                    "and nothing was overwritten; use a new directory (the same name with -retry or -r2 added)")
    os.makedirs(work, exist_ok=True)
    stdin = open_file(found["--stdin"], "rb", "--stdin file") if "--stdin" in found else subprocess.DEVNULL
    err = open_file(found["--err"], "wb", "--err file") if "--err" in found else subprocess.STDOUT
    register = open_file(found["--register"], "a", "--register file") if "--register" in found else None
    log = open(os.path.join(work, "out.log"), "wb")
    if shutil.which(cmd[0]) is None:
        # Fail now instead of leaving a `wait` to find out.
        message = f"run_logged: cannot execute {cmd[0]}: not found or not executable"
        log.write((message + "\n").encode())
        log.close()
        write_atomic(os.path.join(work, "exit"), str(NOT_RUN))
        print(message, file=sys.stderr)
        return NOT_RUN
    proc = subprocess.Popen(
        [sys.executable, "-c", SUPERVISOR, os.path.join(work, "exit"), *cmd],
        stdin=stdin, stdout=log, stderr=err, start_new_session=True,
    )
    now = int(time.time())
    write_atomic(os.path.join(work, "started"), str(now))
    write_atomic(os.path.join(work, "pid"), str(proc.pid))
    if "--err" in found:
        write_atomic(os.path.join(work, "errpath"), os.path.abspath(found["--err"]))
    if register:
        register.write(f"{iso(now)} {os.path.abspath(work)} {proc.pid}\n")
        register.close()
    print(f"started pid {proc.pid}; log {os.path.join(work, 'out.log')}")
    return 0


def read_code(path):
    """The recorded exit code, or None while there is none yet."""
    try:
        return int(open(path).read().strip())
    except (OSError, ValueError):
        return None


def cmd_wait(argv):
    values, found = parse(argv, {"--max", "--total", "--idle", "--touch"}, 1)
    work = values[0]
    limit = seconds(found, "--max", "540")
    total = seconds(found, "--total", "1800")
    idle = seconds(found, "--idle", "600")
    exit_file, log, killed = os.path.join(work, "exit"), os.path.join(work, "out.log"), os.path.join(work, "killed")

    def started_at():
        try:
            return int(open(os.path.join(work, "started")).read())
        except (OSError, ValueError):
            return None

    def finished(code):
        verdict = read_code(killed)
        final = verdict if verdict is not None else code
        begun = started_at()
        if begun is not None:
            try:
                timing(begun, os.path.getmtime(exit_file), final)
            except OSError:
                pass
        return final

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
        heartbeat(found.get("--touch"), beat)
        code = read_code(exit_file)
        if code is not None:
            return finished(code)
        if not alive(pid):
            time.sleep(0.5)                      # the exit file is renamed into place just before the supervisor ends
            if read_code(exit_file) is not None:
                continue
            kill_group(pid)                      # whatever the lost supervisor left running must not live on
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
            kill_group(pid)
            write_atomic(killed, str(reason))
            write_atomic(exit_file, str(reason))
            print("killed: over the total limit" if reason == 124 else "killed: no output", file=sys.stderr)
            return finished(reason)
        if now >= deadline:
            print("still running; call wait again", file=sys.stderr)
            return 75
        time.sleep(1)


def cmd_pending(argv):
    values, _ = parse(argv, set(), 1)
    try:
        lines = open(values[0]).read().splitlines()
    except FileNotFoundError:
        return 0
    except OSError as err:
        raise Usage(f"cannot read {values[0]}: {err.strerror}")
    latest = {}                                   # a directory used again counts by its newest start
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
            continue                              # the directory was restarted without --register and is no longer this run
        pending += 1
        print(f"{work} pid {pid} {'alive' if alive(pid) else 'dead'} started {stamp}")
    return 75 if pending else 0


def main(argv):
    commands = {"run": cmd_run, "start": cmd_start, "wait": cmd_wait, "pending": cmd_pending}
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if not argv or argv[0] not in commands:
        print(__doc__, file=sys.stderr)
        return USAGE
    own = argv[1:argv.index("--")] if "--" in argv else argv[1:]
    if any(arg in ("-h", "--help") for arg in own):
        print(__doc__)
        return 0
    try:
        return commands[argv[0]](argv[1:])
    except Usage as problem:
        print(f"run_logged: usage: {problem}\n       run_logged.py --help shows the forms", file=sys.stderr)
        return USAGE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
