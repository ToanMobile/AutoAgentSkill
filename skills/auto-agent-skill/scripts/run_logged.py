#!/usr/bin/env python3
"""Run a command with a real time limit, or run a long command across several tool calls.

Agent hosts cap one tool call (often at 10 minutes) while a build, a test
suite or a reviewer call may need longer. This script is the one sanctioned
way to run such a command without losing its exit code.

  run_logged.py run   [--timeout 900] [--idle N] [--stdin FILE] [--out FILE] [--err FILE] -- <cmd...>
      Foreground, in its own process group. When the limit is passed the whole
      group is killed. Exit: the command's exit code;
            124 killed: ran longer than --timeout;
            125 killed: printed nothing for --idle seconds (only with --idle).

  run_logged.py start <dir> [--stdin FILE] -- <cmd...>
      Start detached. Output goes to <dir>/out.log, the exit code to <dir>/exit.
      Exit: 0 started; 127 the command does not exist (nothing was started).

  run_logged.py wait  <dir> [--max 540] [--total 1800] [--idle 600]
      Wait up to --max seconds for the command started in <dir>.
      Exit: the command's exit code when it has finished;
            75 still running (call `wait` again);
            124 killed: ran longer than --total;
            125 killed: printed nothing for --idle seconds.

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
        raise Usage("expected exactly one directory" if positional else f"unexpected argument {values[0]}")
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
    _, found = parse(opts, {"--timeout", "--idle", "--stdin", "--out", "--err"}, 0)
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
    while True:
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
        return 124
    if reason == 125:
        print(f"killed: no output for {int(idle)}s: {shown}", file=sys.stderr)
        return 125
    if code < 0:
        print(f"killed by signal {-code}: {shown}", file=sys.stderr)
    return exit_code(code)


def cmd_start(argv):
    opts, cmd = split(argv)
    values, found = parse(opts, {"--stdin"}, 1)
    if not cmd:
        raise Usage("no command after `--`")
    work = values[0]
    os.makedirs(work, exist_ok=True)
    for name in ("exit", "exit.tmp", "killed"):
        path = os.path.join(work, name)
        if os.path.exists(path):
            os.remove(path)
    stdin = open_file(found["--stdin"], "rb", "--stdin file") if "--stdin" in found else subprocess.DEVNULL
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
        stdin=stdin, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
    )
    write_atomic(os.path.join(work, "started"), str(int(time.time())))
    write_atomic(os.path.join(work, "pid"), str(proc.pid))
    print(f"started pid {proc.pid}; log {os.path.join(work, 'out.log')}")
    return 0


def read_code(path):
    """The recorded exit code, or None while there is none yet."""
    try:
        return int(open(path).read().strip())
    except (OSError, ValueError):
        return None


def cmd_wait(argv):
    values, found = parse(argv, {"--max", "--total", "--idle"}, 1)
    work = values[0]
    limit = seconds(found, "--max", "540")
    total = seconds(found, "--total", "1800")
    idle = seconds(found, "--idle", "600")
    exit_file, log, killed = os.path.join(work, "exit"), os.path.join(work, "out.log"), os.path.join(work, "killed")
    if read_code(exit_file) is not None:
        verdict = read_code(killed)
        return verdict if verdict is not None else read_code(exit_file)
    try:
        pid = int(open(os.path.join(work, "pid")).read())
        started = int(open(os.path.join(work, "started")).read())
    except (OSError, ValueError):
        raise Usage(f"{work} holds no started command (run `start` first)")
    deadline = time.time() + limit
    while True:
        code = read_code(exit_file)
        if code is not None:
            verdict = read_code(killed)
            return verdict if verdict is not None else code
        if not alive(pid):
            time.sleep(0.5)                      # the exit file is renamed into place just before the supervisor ends
            if read_code(exit_file) is not None:
                continue
            kill_group(pid)                      # whatever the lost supervisor left running must not live on
            write_atomic(exit_file, str(NOT_RUN))
            print("the started command is gone and left no exit code", file=sys.stderr)
            return NOT_RUN
        now = time.time()
        reason = None
        if now - started > total:
            reason = 124
        else:
            try:
                last = max(os.path.getmtime(log), started)
            except OSError:
                last = started
            if now - last > idle:
                reason = 125
        if reason:
            kill_group(pid)
            write_atomic(killed, str(reason))
            write_atomic(exit_file, str(reason))
            print("killed: over the total limit" if reason == 124 else "killed: no output", file=sys.stderr)
            return reason
        if now >= deadline:
            print("still running; call wait again", file=sys.stderr)
            return 75
        time.sleep(1)


def main(argv):
    commands = {"run": cmd_run, "start": cmd_start, "wait": cmd_wait}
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
