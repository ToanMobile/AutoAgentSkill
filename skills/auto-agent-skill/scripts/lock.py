#!/usr/bin/env python3
"""The task lock: one session owns a task at a time.

Usage:
  lock.py acquire <lockfile> --agent <name> [--takeover]
  lock.py refresh <lockfile>
  lock.py release <lockfile>
  lock.py status  <lockfile>

Each tool call of an agent CLI runs in a short-lived shell, so the pid of
that shell is dead by the next call. The lock therefore records host,
machine id, agent, start time and the chain of processes above this script,
each with its pid and start time, from the calling shell up to and including
the first ancestor that is not a shell or a plain wrapper: the agent CLI. On
the same machine the lock is
  live   while any recorded process (pid 1 never counts) still runs with the
         same start time;
  stale  at once when every recorded process is gone.
Journal age and the lock's mtime are never the test on the same machine.

A lock written on another host (a checkout on a shared disk) cannot be
checked: it counts as live. Only `acquire --takeover`, given when the user
has told this session to take the task over, replaces it, and only when its
mtime is older than 45 minutes (`run_logged.py --touch` keeps the mtime
fresh while a command runs). `--takeover` also replaces a lock file that
cannot be read; it never replaces a lock this machine can check.

acquire   creates the lock atomically. Exit:
            0 taken: the lock was absent, or this session already holds it
              (the same agent process is in both chains);
            3 held: another live session, a lock from another host, or an
              unreadable file; prints who and why. Touch nothing of the task;
            4 a stale lock was replaced; prints whose it was and why it was
              stale. Write `session: start` noting the takeover.
refresh   sets the mtime to now. Exit 0 done; 3 not this session's lock;
          5 absent.
release   removes the lock. Exit 0 removed, or already absent; 3 not this
          session's lock (left in place).
status    prints `live | stale | absent — <reason>`. Exit 0 live; 1 stale;
          5 absent.
Every subcommand exits 2 on a usage error or when the process chain cannot be
read.
"""
import fcntl
import json
import os
import socket
import subprocess
import sys
import time

TAKEOVER_AGE = 45 * 60
# Processes passed over on the way up to the agent CLI: the shell of one tool
# call and plain wrappers that live only as long as the command.
PASS_OVER = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "ash", "fish", "tcsh", "csh", "busybox",
             "env", "nohup", "timeout", "gtimeout", "nice", "xargs", "stdbuf"}
FORMAT = "auto-agent-skill task lock 1"


class BadInput(Exception):
    pass


def proc_info(pid):
    """(ppid, start, name) of a running process, or None when it is gone."""
    stat = f"/proc/{pid}/stat"
    if os.path.exists("/proc/self/stat"):
        try:
            with open(stat) as handle:
                data = handle.read()
        except OSError:
            return None
        name = data[data.index("(") + 1:data.rindex(")")]
        fields = data[data.rindex(")") + 2:].split()
        return int(fields[1]), "ticks:" + fields[19], name
    env = dict(os.environ, LC_ALL="C", LANG="C")
    try:
        out = subprocess.run(["ps", "-o", "ppid=", "-o", "lstart=", "-o", "comm=", "-p", str(pid)],
                             capture_output=True, text=True, env=env, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as err:
        raise BadInput(f"cannot run ps: {err}")
    line = out.stdout.strip()
    if out.returncode != 0 or not line:
        return None
    parts = line.split()
    if len(parts) < 7:
        raise BadInput(f"cannot read ps output for pid {pid}: {line!r}")
    return int(parts[0]), " ".join(parts[1:6]), " ".join(parts[6:])


def short(name):
    return os.path.basename(name.strip()).lstrip("-")


def chain():
    """The recorded processes: from this script's parent up to the agent CLI."""
    found, pid = [], os.getppid()
    while pid > 1 and len(found) < 64:
        info = proc_info(pid)
        if info is None:
            break
        ppid, start, name = info
        found.append({"pid": pid, "start": start, "name": short(name)})
        if short(name) not in PASS_OVER:
            break
        pid = ppid
    if not found:
        raise BadInput("cannot read the chain of parent processes")
    return found


def machine_id():
    for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
        try:
            with open(path) as handle:
                value = handle.read().strip()
            if value:
                return value
        except OSError:
            pass
    if sys.platform == "darwin":
        try:
            out = subprocess.run(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                                 capture_output=True, text=True, timeout=20).stdout
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    return line.split("=")[-1].strip().strip('"')
        except (OSError, subprocess.TimeoutExpired):
            pass
    return ""


def iso(stamp):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(stamp))


def read_lock(path):
    """(record, None) for a readable lock; (None, reason) for an unreadable one; (None, None) when absent."""
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except FileNotFoundError:
        return None, None
    except OSError as err:
        return None, f"cannot be read ({err.strerror})"
    try:
        record = json.loads(text)
    except ValueError:
        return None, "is not a lock written by lock.py (not JSON)"
    if (not isinstance(record, dict) or record.get("format") != FORMAT
            or not isinstance(record.get("ancestors"), list)
            or not all(isinstance(a, dict) and isinstance(a.get("pid"), int) and isinstance(a.get("start"), str)
                       for a in record["ancestors"])):
        return None, "is not a lock written by lock.py (fields missing)"
    return record, None


def same_machine(record):
    mine, theirs = machine_id(), str(record.get("machine") or "")
    if mine and theirs:
        return mine == theirs
    return record.get("host") == socket.gethostname()


def judge(path, record, unreadable, mine):
    """(word, reason, ours) for the lock at path."""
    if record is None and unreadable is None:
        return "absent", "no lock file", False
    if record is None:
        return "live", f"the lock file {unreadable}; treated as held (a human removes it, " \
                       "or the user tells this session to take over: acquire --takeover)", False
    who = f"{record.get('agent', '?')} on {record.get('host', '?')} since {record.get('started', '?')}"
    if not same_machine(record):
        age = int((time.time() - os.path.getmtime(path)) // 60)
        rule = "older than 45 minutes: replaced only when the user tells this session to take over " \
               "(acquire --takeover)" if age * 60 >= TAKEOVER_AGE else "not older than 45 minutes"
        return "live", f"held by {who}; written on another host, whose processes cannot be checked; " \
                       f"last refreshed {age} min ago, {rule}", False
    keys = {(a["pid"], a["start"]) for a in mine}
    alive = []
    for entry in record["ancestors"]:
        if entry["pid"] <= 1:
            continue
        info = proc_info(entry["pid"])
        if info is not None and info[1] == entry["start"]:
            alive.append(entry)
    if not alive:
        pids = ", ".join(f"{a.get('name', '?')} {a['pid']}" for a in record["ancestors"]) or "none"
        return "stale", f"held by {who}; every recorded process is gone ({pids})", False
    ours = any((a["pid"], a["start"]) in keys for a in alive)
    first = alive[-1]
    return "live", f"held by {who}; {first.get('name', '?')} {first['pid']} still runs — " \
                   + ("this session" if ours else "another session"), ours


def write_new(path, agent, mine):
    record = {"format": FORMAT, "agent": agent, "host": socket.gethostname(), "machine": machine_id(),
              "started": iso(time.time()), "ancestors": mine}
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(record, handle, indent=1)
        handle.write("\n")
    try:
        os.link(tmp, path)                      # atomic: fails when the lock exists
    finally:
        os.unlink(tmp)


def guarded(path):
    """Serialise every lock.py call on this directory (released when the process exits)."""
    directory = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(directory):
        raise BadInput(f"no directory {directory}")
    fd = os.open(directory, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def main(argv):
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if len(argv) < 2 or argv[0] not in ("acquire", "refresh", "release", "status"):
        raise BadInput("usage: lock.py acquire|refresh|release|status <lockfile> [--agent <name>] (see --help)")
    command, path, rest = argv[0], argv[1], argv[2:]
    agent, takeover = None, False
    while rest:
        flag = rest.pop(0)
        if flag == "--agent" and command == "acquire" and rest:
            agent = rest.pop(0)
        elif flag == "--takeover" and command == "acquire":
            takeover = True
        else:
            raise BadInput(f"unexpected argument {flag}")
    if command == "acquire" and not (agent and agent.strip()):
        raise BadInput("acquire needs --agent <name>")
    guarded(path)
    mine = chain()
    record, unreadable = read_lock(path)
    word, reason, ours = judge(path, record, unreadable, mine)

    if command == "status":
        print(f"{word} — {reason}")
        return {"live": 0, "stale": 1, "absent": 5}[word]
    if command == "refresh":
        if word == "absent":
            print("absent — nothing to refresh: acquire the lock")
            return 5
        if not ours:
            print(f"not refreshed: {word} — {reason}")
            return 3
        os.utime(path)
        print(f"refreshed — {reason}")
        return 0
    if command == "release":
        if word == "absent":
            print("absent — nothing to release")
            return 0
        if not ours:
            print(f"not released: {word} — {reason}")
            return 3
        os.unlink(path)
        print("released")
        return 0
    # acquire
    if word == "absent":
        write_new(path, agent, mine)
        print(f"taken by {agent}")
        return 0
    if ours:
        os.utime(path)
        print(f"taken — already held by this session ({reason})")
        return 0
    replaceable = word == "stale"
    if takeover and record is None:
        replaceable = True
    elif takeover and not same_machine(record) and time.time() - os.path.getmtime(path) >= TAKEOVER_AGE:
        replaceable = True
    if not replaceable:
        print(f"held — {reason}")
        return 3
    os.unlink(path)
    write_new(path, agent, mine)
    print(f"stale lock replaced, now held by {agent} — it was: {reason}"
          + (" (taken over on the user's word)" if word != "stale" else ""))
    return 4


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BadInput as err:
        print(f"lock.py: {err}", file=sys.stderr)
        sys.exit(2)
