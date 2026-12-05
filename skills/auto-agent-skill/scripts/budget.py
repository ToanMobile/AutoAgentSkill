#!/usr/bin/env python3
"""The budget of a root task and the digest of its newest failure (unblock.md).

Usage:
  budget.py <root journal> [--subtask-journal FILE]... [--subtasks N] [--now <iso time>]
            [--gate-dir G | --log FILE]
  budget.py <journal> --stations [--now <iso time>]

<root journal> is `$ROOT/.aas/tasks/<slug>.md` of the root task; the register
of detached runs is read from `<slug>.runs` beside it (it may not exist yet).

Subtasks spend the root's budget (unblock.md, T4). Their journals are the
`<sub slug>.md` beside the root journal that its `split: <sub slug> …` lines
name, plus every --subtask-journal FILE; a `split:` line whose journal does
not exist yet is printed and not counted. A subtask journal's first
`request:` line must read `request: subtask of <root slug> — <title>`; the
root journal's must not (give the root journal instead). Each subtask's
unblock steps and active minutes (with its own `<sub slug>.runs`) are added
to the root's, each counted from its own origin but never from before the
root's; spans that overlap across journals count once.

Counts from the `request:` line, or from the newest `unblocked:` line that
carries the user's words (SKILL.md, journal table): never from an approval
(`unblocked: <head> — approved by <human>`) or a resume (`unblocked:
quota|infra|t3 — resumed by <agent>`), each exactly its form on one line
(build_prompt.is_approval, is_resume), nor from a line that opens like a
resume but is not exactly the form. An approval followed by a continuation
line carries the user's words.

The journal is split into entries by _journal.journal_entries, the reader
every other script uses: lines split on "\n" only, an entry opening at
column 0 with its time first; an indented or bulleted line is a
continuation of the entry above, never an entry of its own.

Active-minute limit by the task's tier (unblock.md, Budget): XS and S 120,
M 180, L 360; a tier not known yet (no plan self-check, no verified receipt)
counts as M. The tier is the higher of the newest verified receipt's `tier:`
(a `gate-*` directory that also counts for the waits below) and the newest
`plan-selfcheck-w<k>-r<n>.json` (predicted and declared), in the evidence
directory `<slug>.evidence` beside the journal; with subtasks, the highest
of the root's and theirs.

Wall clock (unblock.md, Budget): from the root journal's first timed line,
or from that newest `unblocked:` line with the user's words when it is the
origin, to now, waits and the time between sessions included. Over 24 hours
the budget is spent whatever its steps and minutes: it prints
`needs_human: task open over <n> h wall-clock` and exits 1. `.aas/config`
`task_wall_hours: <n>` (a whole number) can only lower the 24; a larger,
zero or unreadable value leaves 24.

Unblock steps: every `unblock[T2]`, `unblock[T3]` and `unblock[T4]` line,
written `unblock[T<n>] <class> …`. A line of class `infra` or `quota` is not
counted; every other line counts 1, a line whose class cannot be read
included. The `digest=` an author wrote on a line is never read.

Active minutes, computed twice; the larger counts:
  journal  the session intervals (`session: start` to its `session: end`; a
           session with no end line ends at its last journal line, the newest
           one now: `--now` sets "now", so run this after your `session:
           start`), minus the union of the `call:` lines' `start=` +
           `elapsed=` spans;
  runs     the union of those session intervals and every registered run that
           is not a call (from its `started` file to the mtime of its `exit`
           file; a live run to now), minus the union of the waits of the
           calls, each taken from the run directory its `call:` line names
           with `run=<dir>` (`started` to `exit`). When that directory is gone,
           the line's own span counts only if its start is within 5 s of the
           register's entry for that directory and it lasted at most 960 s; a
           call line without `run=`, or whose directory is not registered,
           takes nothing away.
Two calls that ran in parallel are taken away once. Both counts also take
away the waits of the gate's own runs (unblock.md, Budget): a registered run
whose directory is `<slug>.evidence/gate-<x>/<name>` beside the journal,
<name> one of cmd-<n>, scan-<tool>, sast-<tool> (never sast-config),
dependants, char-<n>[-head], oracle, mutation-auto, mutation-AC-<n> (each
with an optional -r<k>), from its
`started` file to the mtime of its `exit` file. The gate directory counts
only when its receipt.json holds the sha256 of its receipt.txt
(`receipt_sha256`) and a journal `gate:` line names its head; the run only
when that receipt.json lists the run's `started` and `exit` files among its
`sources`, with their current sha256. A wait ends at the first journal line
written inside it. A run with no exit file, a gone directory or an
unreadable `started` takes nothing away. A wait is capped at its own limit (cmd-<n>:
`gate_total_minutes` of `.aas/config`, default 60; every other: 3600 s) plus
60 s; the part above that stays active time. A run outside every session
interval is printed.

A dead session (no `session: end` line) ends at its last journal line. A
`session: end … (inferred)` line, which a resuming session writes for the
session that died (SKILL.md, "Resuming an unfinished task"), ends it there
too, not at its own time; neither it nor an `exited:` line, both written by
the resuming session before its `session: start`, extends a session.
Partial minutes are rounded up.

--subtasks N   optional check: the number of subtask journals found must
               be N. The tier's minute limit is multiplied by
               1 + min(n-1, 3)/2, n = the subtask journals found (unblock.md).
--gate-dir G   the gate directory `$EV/gate-<short head>` of a gate that is
               not CLEAR: prints `digest: <12 hex>`, the sha256 of the
               receipt's reasons plus the last 20 lines of every gate run in G
               (cmd-<n>, scan-<tool>, sast-<tool>, dependants, char-<n>[-head],
               oracle, mutation-auto, mutation-AC-<n>, each with an optional
               -r<k>; the newest -r<k> counts) whose run did not exit 0, with paths, hex runs and
               digits normalised; then `same failure: <k> in a row`, counted
               over the receipts of the sibling `gate-*` directories written
               since the counting origin (a CLEAR one breaks the run).
--log FILE     a failure that is not a gate (conflict, CLI error): prints
               `digest:` of the last 20 normalised lines of FILE.

Prints each counted step, each session, both active times, the tier and its
limit, the wall clock, `remaining: steps <k>, active <m> min, wall <h> h`,
and last the line
  budget: steps <a>/10, active <m>/<limit> min, wall <h>/<n> h
which is the text a `budget_exceeded:` line copies.

--stations     instead of the budget, the cost of the task per station from
               `<slug>.metrics.jsonl` beside the journal: one JSON line per
               next_step.py invocation, {"t" (its end, UTC), "station",
               "mode" (print|run|do), "executed", "agent_steps",
               "journal_auto", "read", "read_bytes", "secs"}. A markdown table
               | Station | Turns | Read bytes | Active min | Run min | Invocations |
               and a total row: turns are the invocations that left
               agent_steps > 0; read bytes the sum of read_bytes; run min the
               secs of the `run` invocations; active min the time from each
               invocation's start (t - secs) to the next one's, inside the
               journal's session intervals, minus that invocation's own secs
               when it was a `run` (the machine's time, not yours). With no
               session line, a gap counts at most 60 minutes. An unreadable
               line is skipped and named; no file prints `metrics: none`.
               Exit 0.

Exit codes: 0 one more step fits (a < 10, m < limit and the wall clock not
past its hours); 1 the budget is spent: write `budget_exceeded:` (and the
`needs_human:` line it printed for the wall clock) and go to T5; 3 the budget fits but
--gate-dir shows the same failure 3 times in a row (unblock.md, T1 row 15);
2 usage error, a journal not named `<slug>.md` or that cannot be read, no
`request:` line, a root journal that is a subtask's, a subtask journal that
does not name this root, --subtasks that differs from the journals found, a line that carries a journal prefix (SKILL.md's journal
table) but no readable time before it, a timed line with a prefix that
does not start at column 0 (indented or bulleted), an
unreadable register line, or a --gate-dir with no receipt, a CLEAR receipt,
or a newer receipt beside it.
"""
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

STEPS_LIMIT = 10
MINUTES = 180            # the active minutes of a tier-M task, and of a task whose tier cannot be read yet
TIER_MINUTES = {"XS": 120, "S": 120, "M": 180, "L": 360}   # unblock.md, Budget: by the task's tier
TIERS = ("XS", "S", "M", "L")
CALL_CAP = 960          # the 900 s limit of one call (reviewers.md) plus a minute of slack
TIME = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?"
# An entry opens at column 0 only, its time first; an indented or bulleted line is a
# continuation, as _journal.journal_entries reads it.
LINE = re.compile(rf"^({TIME})\s+(.*)$")
INDENTED_STAMP = re.compile(rf"^\s*(?:[-*]\s+)?{TIME}\s")
# A line that opens like a resume (`unblocked: quota|infra|t3 …`) but is not exactly the form is a resume gone
# wrong, never the user's words: it resets nothing (a malformed agent line must not buy budget).
RESUME_HEAD = re.compile(r"^(quota|infra|t3)\b", re.I)
STEP = re.compile(r"^unblock\[T(\d)\]")
# The prefixes of SKILL.md's journal table (t_budget.py checks this list against the table).
PREFIXES = ("session:", "state:", "request:", "preflight:", "derived:", "spec:", "plan_round:", "plan_approved:",
            "steer:", "snapshot:", "gate:", "review:", "call:", "vote_self:", "repro:", "CI:", "exited:", "stashed:",
            "worktree_files:", "red_seen:", "guard_pinned:", "red_signal_amended:", "tmp:", "reviewer_down:",
            "root_cause:", "narrowed:", "audit_rework:", "unblock[T", "gate_diagnostic:", "ladder reset:",
            "no_change:", "budget_exceeded:", "decision:", "friction:", "needs_human:", "unblocked:", "handover:",
            "reviewer_up:", "rebased:", "split:", "merge_verdict:", "land_queue:", "land_item:", "pr:", "expand_task:")
try:        # the one journal prefix list (scripts/_journal.py); the table's list above is a subset of it
    from _journal import LINE_STARTS as _SHARED_STARTS
except Exception:   # noqa: BLE001  an older checkout without _journal.py
    _SHARED_STARTS = ()
try:        # the one entry reader, so budget.py and every other reader end an entry at the same line
    from _journal import journal_entries as _journal_entries
except Exception:   # noqa: BLE001  an older checkout without _journal.py: the fallback below
    _journal_entries = None
try:
    from _journal import lines_of as _lines_of
except Exception:   # noqa: BLE001
    _lines_of = None
try:
    from _journal import read_journal as _read_journal
except Exception:   # noqa: BLE001
    _read_journal = None
# A journal line gone wrong: up to two tokens holding a digit (a time in another form), then a prefix.
UNTIMED = re.compile(r"^\s*(?:[-*]\s+)?(?:\S*\d\S*\s+){0,2}("
                     + "|".join(re.escape(p) for p in sorted(set(PREFIXES) | set(_SHARED_STARTS), key=len, reverse=True))
                     + ")")
CLASS = re.compile(r"^\]\s*([A-Za-z][A-Za-z_-]*)(?=\s|:|$)")
RUN_DIR = re.compile(r"\brun=(\S+)")
SLUG = r"[a-z0-9][a-z0-9-]{0,39}"
SPLIT = re.compile(rf"^split:\s*({SLUG})(?=\s|$)")
SUBTASK_OF = re.compile(rf"^request:\s*subtask of\s+({SLUG})(?=\s|$)")
NORMALISE = [
    (re.compile(r"(?<![\w.~-])(?:/[^\s/:'\"()\[\],;]+){2,}/?"), "<path>"),
    (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"), "<uuid>"),
    (re.compile(r"\b(?=[0-9a-fA-F]*[a-fA-F])(?=[0-9a-fA-F]*\d)[0-9a-fA-F]{7,}\b"), "<hex>"),
    (re.compile(r"0x[0-9a-fA-F]+"), "<hex>"),
    (re.compile(r"\d+"), "<n>"),
]
# The gate's runs whose output the failure digest reads (unblock.md, "Failure digest"); `sast-config` is the SAST
# configuration copy, not a run.
GATE_RUN = re.compile(r"^(cmd-\d+|scan-[\w.-]+?|sast-(?!config(?:-r\d+)?$)[\w.-]+?|dependants|char-\d+(?:-head)?|oracle"
                      r"|mutation-auto|mutation-AC-\d+)(?:-r(\d+))?$")
# The gate's own runs whose wait is not active time (unblock.md, Budget): the same runs as GATE_RUN, `sast-<tool>`
# like `scan-<tool>`; `sast-config` is a copy, not a run, and is never a wait.
WAIT_RUN = re.compile(r"^(cmd-\d+|scan-[\w.-]+?|sast-(?!config(?:-r\d+)?$)[\w.-]+?|dependants|char-\d+(?:-head)?"
                      r"|oracle|mutation-auto|mutation-AC-\d+)(?:-r\d+)?$")
WAIT_CAP = 3600          # oracle, mutation and every other gate run (gate.md); cmd-<n>: gate_total_minutes
WAIT_SLACK = 60
GATE_MINUTES = 60        # SKILL.md, configuration: the default of gate_total_minutes
WALL_HOURS = 24          # unblock.md, Budget: the wall-clock ceiling; task_wall_hours can only lower it


class BadInput(Exception):
    pass


try:        # one definition of the approval and the resume forms (build_prompt.py)
    from build_prompt import is_approval, is_resume
except Exception:   # noqa: BLE001  build_prompt.py unreadable: anything that looks like either form resets nothing
    def is_approval(text):
        return " — approved by " in str(text or "")

    def is_resume(text):
        return " — resumed by " in str(text or "")


def when(text):
    text = text.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    if re.search(r"[+-]\d{4}$", text):
        text = text[:-2] + ":" + text[-2:]
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        raise BadInput(f"cannot read the time {text!r}")
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def epoch(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc)


def fmt(stamp):
    return stamp.strftime("%Y-%m-%dT%H:%M:%SZ")


def union(spans):
    merged = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def overlap(spans, a, b):
    return sum(max(0.0, (min(b, y) - max(a, x)).total_seconds()) for x, y in spans)


def clipped_seconds(spans, origin, waits):
    """Seconds covered by `spans` after `origin`, minus the part covered by `waits`."""
    total = 0.0
    for a, b in union(spans):
        a = max(a, origin)
        if b > a:
            total += (b - a).total_seconds() - overlap(waits, a, b)
    return max(0.0, total)


try:        # run_logged's test of a reused pid: <work>/pid_start against `ps -o lstart=`
    from run_logged import reused as _reused
except Exception:   # noqa: BLE001  an older checkout without it: the same test here
    def _reused(pid, work):
        try:
            recorded = " ".join(open(os.path.join(work, "pid_start")).read().split())
            done = subprocess.run(["ps", "-o", "lstart=", "-p", str(int(pid))], capture_output=True, text=True,
                                  timeout=20)
        except (OSError, TypeError, ValueError, subprocess.TimeoutExpired):
            return False
        now = " ".join(done.stdout.split()) if done.returncode in (0, 1) else None
        return bool(recorded and now and now != recorded)


def alive(pid, work=None):
    """pid runs; with work, it is still the supervisor <work>/pid_start recorded (a reused pid is not the run)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    except (OSError, OverflowError, ValueError):
        return False
    return not (work and _reused(pid, work))


def key(path):
    return os.path.normpath(os.path.abspath(path))


def read_register(path, now):
    """{run dir: (register start, started, ended or None, gone)} from the register file."""
    runs = {}
    if not os.path.exists(path):
        return runs
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()
    except OSError as err:
        raise BadInput(f"cannot read the register {path}: {err.strerror}")
    for raw in lines:
        if not raw.strip():
            continue
        parts = raw.split()
        if len(parts) < 3 or not parts[-1].isdigit():
            raise BadInput(f"a register line that cannot be read: {raw.strip()[:120]}")
        registered, work, pid = when(parts[0]), " ".join(parts[1:-1]), int(parts[-1])
        started, ended, gone = registered, None, not os.path.isdir(work)
        try:
            started = epoch(int(open(os.path.join(work, "started")).read().strip()))
        except (OSError, ValueError):
            pass
        exit_file = os.path.join(work, "exit")
        if os.path.exists(exit_file):
            ended = epoch(os.path.getmtime(exit_file))
        elif not gone and alive(pid, work):
            ended = max(now, started)
        runs[key(work)] = (registered, started, ended, gone)
    return runs


def normalise(text):
    for pattern, token in NORMALISE:
        text = pattern.sub(token, text)
    return text


def tail(path, n=20):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read().splitlines()[-n:]
    except OSError as err:
        raise BadInput(f"cannot read {path}: {err.strerror}")


def receipt_of(gate):
    """(written time, result, reasons) of <gate>/receipt.txt, or None when it has none."""
    path = os.path.join(gate, "receipt.txt")
    if not os.path.isfile(path):
        return None
    lines = tail(path, 10 ** 6)
    head = re.match(r"^GATE (CLEAR|BLOCKED|UNVERIFIED)\b", lines[0] if lines else "")
    if not head:
        raise BadInput(f"{path} does not start with `GATE <result>`")
    written = epoch(os.path.getmtime(path))
    try:
        with open(os.path.join(gate, "receipt.json"), encoding="utf-8") as handle:
            written = when(json.load(handle)["written"])
    except (OSError, ValueError, KeyError, TypeError, BadInput):
        pass
    reasons, inside = [], False
    for line in lines:
        if line.startswith("reasons (when not CLEAR):"):
            inside = True
        elif inside and line.startswith("  - "):
            reasons.append(line[4:].strip())
        elif inside:
            inside = False
    return written, head.group(1), reasons


def gate_digest(gate):
    found = receipt_of(gate)
    if found is None:
        raise BadInput(f"{gate} has no receipt.txt: run gate_receipt.py first")
    _, result, reasons = found
    if result == "CLEAR":
        return None
    newest = {}
    for name in sorted(os.listdir(gate)):
        m = GATE_RUN.match(name)
        if m and os.path.isdir(os.path.join(gate, name)):
            rank = int(m.group(2) or 1)
            if rank >= newest.get(m.group(1), (0, ""))[0]:
                newest[m.group(1)] = (rank, name)
    parts = ["reasons:"] + [normalise(r) for r in sorted(reasons)]
    for base in sorted(newest):
        work = os.path.join(gate, newest[base][1])
        try:
            code = open(os.path.join(work, "exit")).read().strip()
        except OSError:
            code = "none"
        if code != "0":
            parts.append(f"command {base} exit {normalise(code)}:")
            parts += [normalise(line.rstrip()) for line in tail(os.path.join(work, "out.log"))]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:12]


def same_in_a_row(gate, digest, origin):
    gate = key(gate)
    parent, mine = os.path.dirname(gate), None
    history = []
    for name in os.listdir(parent):
        other = key(os.path.join(parent, name))
        if not name.startswith("gate-") or not os.path.isdir(other):
            continue
        found = receipt_of(other)
        if found is None:
            continue
        if other == gate:
            mine = found[0]
        history.append((found[0], other, found[1]))
    newer = [o for w, o, _ in history if mine is not None and w > mine and o != gate]
    if newer:
        raise BadInput(f"{newer[0]} holds a newer receipt than --gate-dir: give the newest gate")
    count = 0
    for written, other, result in sorted(history, reverse=True):
        if written < origin or result == "CLEAR":
            break
        if (digest if other == gate else gate_digest(other)) != digest:
            break
        count += 1
    return count


_STAMP_OPEN = re.compile(r"^\d{4}-\d{2}-\d{2}T\S*\s+")
_PREFIX_OPEN = re.compile(r"^(?:unblock\[T\d+\]|(?:" + "|".join(
    re.escape(p[:-1]) for p in sorted(set(PREFIXES) | set(_SHARED_STARTS), key=len, reverse=True)
    if p.endswith(":")) + r"):)")


def _fallback_lines_of(text):
    """As _journal.lines_of: split on "\n" only, a "\r" right before a "\n" dropped."""
    parts = str(text or "").split("\n") if text else []
    if parts and parts[-1] == "":
        parts.pop()
    return [part[:-1] if part.endswith("\r") else part for part in parts]


def _fallback_entries(text):
    """As _journal.journal_entries(text, with_index=True), for a checkout without _journal.py: an entry opens at
    column 0 on a time stamp or a known prefix; any other line continues the entry above it."""
    entries = []
    for i, line in enumerate(_fallback_lines_of(text)):
        if _STAMP_OPEN.match(line) or _PREFIX_OPEN.match(line):
            entries.append([i, line])
        elif entries:
            entries[-1][1] += "\n" + line
    return [(i, None, body.strip()) for i, body in entries]


def journal_lines(text):
    """The journal's lines as every reader splits them: on "\n" only (_journal.lines_of)."""
    return (_lines_of if _lines_of is not None and _journal_entries is not None else _fallback_lines_of)(text)


def parse(lines, continued=None):
    """The journal's (time, text) entries, split into entries by _journal.journal_entries (the one reader; an
    entry opens at column 0, a line split on "\n" only). Also used by retro.py. BadInput for a line that opens
    an entry or carries a journal prefix with no readable time at column 0 before it (it would be dropped
    silently, or read differently by another reader): an indented or bulleted `<time> <prefix>:` line included.
    `continued`, a set, receives the index of each entry that has a continuation line (a non-blank
    line that opens no entry), which makes an approval the user's words."""
    text = "\n".join(str(x).rstrip("\n") for x in lines)
    raw_lines = journal_lines(text)
    if _journal_entries is not None and _lines_of is not None:
        opened = {i: body for i, _, body in _journal_entries(text, with_index=True)}
    else:
        opened = {i: body for i, _, body in _fallback_entries(text)}
    entries = []
    for index, raw in enumerate(raw_lines):
        number = index + 1
        if index in opened:
            m = LINE.match(raw)
            if not m:
                raise BadInput(f"line {number} opens a journal entry but has no readable time at its start "
                               f"(`2026-12-03T14:05Z <prefix>: …`): {raw.strip()[:120]}")
            entries.append((when(m.group(1)), m.group(2).strip()))
            if continued is not None and "\n" in opened[index]:
                continued.add(len(entries) - 1)
        elif INDENTED_STAMP.match(raw) and UNTIMED.match(raw):
            raise BadInput(f"line {number} is a timed journal line that does not start at column 0 (indented or "
                           f"bulleted): every other reader takes it as part of the entry above; write it at column "
                           f"0: {raw.strip()[:120]}")
        elif UNTIMED.match(raw):
            raise BadInput(f"line {number} has a journal prefix but no readable time (`2026-12-03T14:05Z …`): "
                           f"{raw.strip()[:120]}")
    return entries


def user_words(text, continued=False):
    """(SKILL.md, journal table, `unblocked:`) True for an `unblocked:` line with the user's words, the only
    kind that resets the budget and the ladder. An approval (`… — approved by <human>`) and a resume
    (`quota|infra|t3 — resumed by <agent>`), each exactly its form on one line (build_prompt.is_approval and
    is_resume), are not; an approval with a continuation line is (its words are the user's); a line that opens
    like a resume but is not exactly the form is not (RESUME_HEAD)."""
    body = text[len("unblocked:"):].strip() if text.startswith("unblocked:") else None
    if body is None or RESUME_HEAD.match(body) or is_resume(body):
        return False
    return continued or not is_approval(body)


def origin_index(entries, continued=frozenset()):
    """Index of the counting origin: the newest `request:` line or `unblocked:` line with the user's words
    (user_words); approvals and resumes never move it. `continued`: the indices parse() found continued."""
    starts = [i for i, (_, text) in enumerate(entries)
              if text.startswith("request:") or user_words(text, i in continued)]
    if not starts:
        raise BadInput("the journal has no `request:` line")
    return starts[-1]


def unblock_steps(entries):
    """(time, text, rung, class or None, counted) for every unblock[T2|T3|T4] line. Also used by retro.py."""
    found = []
    for stamp, text in entries:
        m = STEP.match(text)
        if not m or m.group(1) not in ("2", "3", "4"):
            continue
        c = CLASS.match(text[m.end() - 1:])
        cls = c.group(1).lower().replace("-", "_") if c and not c.group(1).startswith("digest") else None
        found.append((stamp, text, int(m.group(1)), cls, cls not in ("infra", "quota")))
    return found


def clip(spans, origin):
    return [(max(a, origin), b) for a, b in spans if b > max(a, origin)]


def gate_minutes(journal):
    """gate_total_minutes of `$ROOT/.aas/config` (the journal is `$ROOT/.aas/tasks/<slug>.md`), else 60."""
    config = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(journal))), "config")
    try:
        with open(config, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                m = re.match(r"^\s*gate_total_minutes\s*:\s*(\d+)\s*$", line)
                if m and int(m.group(1)) > 0:
                    return int(m.group(1))
    except OSError:
        pass
    return GATE_MINUTES


def wall_hours(journal):
    """task_wall_hours of `$ROOT/.aas/config`: it only lowers WALL_HOURS. A larger, zero or unreadable value, or no
    config, leaves WALL_HOURS (a guard is never loosened by a typo)."""
    if not journal:
        return WALL_HOURS
    config = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(journal))), "config")
    found = []
    try:
        with open(config, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                m = re.match(r"^\s*task_wall_hours\s*:\s*(\S.*?)\s*$", line)
                if m:
                    found.append(m.group(1))
    except OSError:
        pass
    hours = WALL_HOURS
    for value in found:          # every line counts: the lowest valid value wins
        if re.fullmatch(r"\d+", value) and 0 < int(value) < hours:
            hours = int(value)
    return hours


def tier_minutes(tier, subtasks=1):
    """The active-minute limit of a root task of `tier` (XS, S, M, L; None or another value: MINUTES) with
    `subtasks` subtask journals (unblock.md, Budget: times 1 + min(n-1, 3)/2)."""
    n = max(1, subtasks)
    return int(TIER_MINUTES.get(tier, MINUTES) * (1 + min(n - 1, 3) / 2))


def higher(*tiers):
    known = [t for t in tiers if t in TIERS]
    return max(known, key=TIERS.index) if known else None


def task_tier(journal, entries):
    """(tier or None, source) of the task whose journal is `journal`: the higher of the newest verified receipt's
    `tier:` (a `gate-*` directory whose receipt.json holds receipt.txt's sha256 and whose head a `gate:` line
    names) and the newest plan self-check's (`plan-selfcheck-w<k>-r<n>.json`: its predicted `tier` and the plan's
    `declared_tier`), as next_step.py reads them. None before either exists."""
    if not journal:
        return None, "no journal path"
    evidence = os.path.abspath(journal)[:-3] + ".evidence"
    found, sources = [], []
    receipts = []
    try:
        names = sorted(os.listdir(evidence))
    except OSError:
        names = []
    for name in names:
        gate = os.path.join(evidence, name)
        if name.startswith("gate-") and os.path.isdir(gate) and receipt_sources(gate, entries)[0] is not None:
            try:
                with open(os.path.join(gate, "receipt.txt"), encoding="utf-8", errors="replace") as handle:
                    m = re.search(r"\btier:\s*(XS|S|M|L)\b", handle.read())   # as next_step.py reads it
                receipts.append((os.path.getmtime(os.path.join(gate, "receipt.txt")), name, m.group(1) if m else None))
            except OSError:
                continue
    if receipts:
        _, name, tier = max(receipts)
        found.append(tier)
        sources.append(f"{name}/receipt.txt tier {tier or 'unreadable'}")
    checks = [(tuple(int(x) for x in m.groups()), n) for n in names
              for m in [re.fullmatch(r"plan-selfcheck-w(\d+)-r(\d+)\.json", n)] if m]
    if checks:
        name = max(checks)[1]
        try:
            with open(os.path.join(evidence, name), encoding="utf-8") as handle:
                data = json.load(handle)
            predicted = (str(data.get("tier") or "").split() or [None])[0]
            declared = str(data.get("declared_tier") or "").strip().upper() or None
        except (OSError, ValueError, AttributeError):
            predicted = declared = None
        found += [predicted, declared]
        sources.append(f"{name} tier {predicted or 'unreadable'}, declared {declared or 'none'}")
    return higher(*found), "; ".join(sources) or "no plan self-check or verified receipt yet"


def sha256_of(path):
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def receipt_sources(gate, entries):
    """The `sources` of `<gate>/receipt.json`, or a reason the gate dir does not count: its receipt.json must hold
    the sha256 of receipt.txt (`receipt_sha256`), and a journal `gate:` line must name its head."""
    try:
        with open(os.path.join(gate, "receipt.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        sources, written = data["sources"], data["receipt_sha256"]
    except (OSError, ValueError, KeyError, TypeError):
        return None, "no readable receipt.json with receipt_sha256 and sources"
    if not isinstance(sources, dict) or written != sha256_of(os.path.join(gate, "receipt.txt")):
        return None, "receipt.json does not match receipt.txt"
    short = os.path.basename(gate)[len("gate-"):].lower()
    heads = [m.group(1).lower() for _, text in entries if text.startswith("gate:")
             for m in [re.search(r"\bhead=([0-9a-fA-F]{7,64})\b", text)] if m]
    if len(short) < 7 or not any(h.startswith(short) or short.startswith(h) for h in heads):
        return None, "no journal `gate:` line names this head"
    return sources, None


def gate_waits(journal, runs, out, tag="", minutes=None, entries=()):
    """The waits of the gate's own registered runs under `<slug>.evidence/gate-*/` (unblock.md, Budget).

    A gate dir counts only when its receipt.json holds receipt.txt's sha256 and a journal `gate:` line names its
    head; a run only when that receipt.json lists its `started` and `exit` files among its sources with their
    current sha256. A wait ends at the first journal line written inside it (the author was not waiting)."""
    if not journal:
        return []
    evidence = os.path.realpath(os.path.abspath(journal)[:-3] + ".evidence")
    minutes = gate_minutes(journal) if minutes is None else minutes
    stamps = sorted(stamp for stamp, _ in entries)
    waits, gates = [], {}
    for work, (_, started, ended, gone) in sorted(runs.items()):
        real = os.path.realpath(work)
        gate, name = os.path.split(real)
        if os.path.dirname(gate) != evidence or not os.path.basename(gate).startswith("gate-") \
                or not WAIT_RUN.match(name):
            continue
        if gone or ended is None or not os.path.isfile(os.path.join(work, "exit")):
            out.append(f"{tag}gate run wait not verifiable, none taken off: {work}")
            continue
        if gate not in gates:
            gates[gate] = receipt_sources(gate, entries)
        sources, why = gates[gate]
        rel = os.path.relpath(real, evidence)
        if sources is not None and any(sources.get(os.path.join(rel, f)) != sha256_of(os.path.join(real, f))
                                       for f in ("started", "exit")):
            why = "the receipt did not read this run"
        if why:
            out.append(f"{tag}gate run wait not verifiable ({why}), none taken off: {work}")
            continue
        try:
            started = epoch(int(open(os.path.join(work, "started")).read().strip()))
        except (OSError, ValueError):
            out.append(f"{tag}gate run wait not verifiable, none taken off: {work}")
            continue
        cap = (minutes * 60 if name.startswith("cmd-") else WAIT_CAP) + WAIT_SLACK
        end = min(ended, started + timedelta(seconds=cap))
        if end < ended:
            out.append(f"{tag}gate run wait capped at {cap} s: {work}")
        inside = next((t for t in stamps if started < t < end), None)
        if inside is not None:
            end = inside
            out.append(f"{tag}gate run wait cut at the journal line of {fmt(inside)}: {work}")
        if end <= started:
            continue
        waits.append((started, end))
        out.append(f"{tag}gate run wait taken off: {gate.rsplit(os.sep, 1)[-1]}/{name} "
                   f"{(end - started).total_seconds() / 60:.1f} min")
    return waits


def journal_spans(entries, now, runs, out, tag):
    """(sessions, call-line waits, run-directory waits, call dirs) of one journal."""
    sessions, open_at, last = [], None, None
    for stamp, text in entries:
        if text.startswith("session:"):
            word = text[len("session:"):].split()
            if word and word[0] == "start":
                if open_at is not None:
                    sessions.append((open_at, last))
                open_at = stamp
            elif word and word[0] == "end" and "(inferred)" in word:
                if open_at is not None:     # the dead session ends at its own last line
                    sessions.append((open_at, last if last is not None else open_at))
                    open_at = None
                continue
            elif word and word[0] == "end" and open_at is not None:
                sessions.append((open_at, stamp))
                open_at = None
        elif text.startswith("exited:"):    # written by a resuming session before its `session: start`
            continue
        last = stamp
    if open_at is not None:
        sessions.append((open_at, max(now, open_at)))

    line_waits, run_waits, call_dirs = [], [], set()
    for stamp, text in entries:
        if not text.startswith("call:"):
            continue
        s, e = re.search(r"\bstart=(\S+)", text), re.search(r"\belapsed=(\d+(?:\.\d+)?)\b", text)
        span = None
        if s and e:
            begin = when(s.group(1))
            span = (begin, begin + timedelta(seconds=float(e.group(1))))
            line_waits.append(span)
        r = RUN_DIR.search(text)
        if not r:
            continue
        work = key(r.group(1))
        call_dirs.add(work)
        run = runs.get(work)
        if run is None:
            out.append(f"{tag}call run not in the register, no wait taken off: {r.group(1)}")
            continue
        registered, started, ended, gone = run
        if not gone and ended is not None:
            run_waits.append((started, ended))
        elif gone and span and abs((span[0] - registered).total_seconds()) <= 5 \
                and (span[1] - span[0]).total_seconds() <= CALL_CAP:
            run_waits.append(span)
        else:
            out.append(f"{tag}call wait not verifiable, none taken off: {r.group(1)}")
    return sessions, line_waits, run_waits, call_dirs


def compute(lines, subtasks, now, runs, subs=(), path=None, sub_paths=None):
    """The budget of a root task. `subs`: (slug, journal lines, register runs) of each subtask journal.
    `path` and `sub_paths` ({slug: journal path}) locate the evidence directories whose gate runs are waits."""
    continued = set()
    entries = parse(lines, continued)
    first = origin_index(entries, continued)
    origin, origin_text = entries[first]
    out = [f"counted from {fmt(origin)}: {origin_text[:100]}"]
    tier, why = task_tier(path, entries)
    tiers = [tier]
    journals = [("", entries, first, origin, runs)]
    gates = gate_waits(path, runs, out, "", None, entries)
    for slug, sub_lines, sub_runs in subs:
        sub_continued = set()
        sub_entries = parse(sub_lines, sub_continued)
        sub_first = origin_index(sub_entries, sub_continued)
        sub_tier, sub_why = task_tier((sub_paths or {}).get(slug), sub_entries)
        tiers.append(sub_tier)
        if sub_tier:
            why += f"; [{slug}] {sub_why}"
        sub_origin = max(origin, sub_entries[sub_first][0])
        out.append(f"subtask {slug}: counted from {fmt(sub_origin)}")
        journals.append((f"[{slug}] ", sub_entries, sub_first, sub_origin, sub_runs))
        gates += gate_waits((sub_paths or {}).get(slug), sub_runs, out, f"[{slug}] ",
                            gate_minutes(path) if path else None, sub_entries)

    steps = 0
    for tag, ents, idx, o, _ in journals:
        for stamp, text, _, cls, counted in unblock_steps(ents[idx + 1:]):
            if tag and stamp < o:      # a subtask's step from before the root's origin
                continue
            if not counted:
                out.append(f"step not counted ({cls}): {tag}{text[:100]}")
                continue
            steps += 1
            out.append(f"step {steps}: {tag}{text[:100]}")

    sessions, line_waits, run_waits, call_dirs, per_journal = [], [], [], set(), []
    for tag, ents, idx, o, jruns in journals:
        js, lw, rw, cd = journal_spans(ents, now, jruns, out, tag)
        per_journal.append((tag, o, js, jruns))
        sessions += clip(js, o)
        line_waits += lw
        run_waits += rw
        call_dirs |= cd
    all_sessions = [s for _, _, js, _ in per_journal for s in js]

    for tag, o, js, _ in per_journal:
        for a, b in js:
            a2 = max(a, o)
            if b > a2:
                out.append(f"{tag}session {fmt(a2)} → {fmt(b)}: {(b - a2).total_seconds() / 60:.1f} min, of which "
                           f"{overlap(union(line_waits), a2, b) / 60:.1f} min waiting on calls (call: lines)")
    own_runs = []
    for tag, o, _, jruns in per_journal:
        for work, (registered, started, ended, gone) in sorted(jruns.items()):
            if work in call_dirs:
                continue
            end = ended if ended is not None else started
            own_runs += clip([(started, end)], o)
            if end > o and not any(a <= started and end <= b for a, b in all_sessions):
                out.append(f"{tag}run outside every session: {work} {fmt(started)} → {fmt(end)}")

    by_journal = clipped_seconds(sessions, origin, union(line_waits + gates))
    by_runs = clipped_seconds(sessions + own_runs, origin, union(run_waits + gates))
    m_journal, m_runs = (math.ceil(s / 60 - 1e-9) for s in (by_journal, by_runs))
    minutes = max(m_journal, m_runs)
    out.append(f"active: journal {m_journal} min, runs {m_runs} min → {minutes} min counted")
    tier = higher(*tiers)
    limit = tier_minutes(tier, subtasks)
    out.append(f"tier {tier or 'unknown'} ({why}): {TIER_MINUTES.get(tier, MINUTES)} active min"
               + (f", times {1 + min(max(1, subtasks) - 1, 3) / 2:g} for {subtasks} subtasks" if subtasks > 1 else ""))
    # the wall clock: from the journal's first line, or from the user's newest unblocked: line when that is the origin
    hours = wall_hours(path)
    wall_from = origin if origin_text.startswith("unblocked:") else min(stamp for stamp, _ in entries[:first + 1])
    wall = max(0.0, (now - wall_from).total_seconds()) / 3600
    over = wall > hours
    out.append(f"wall clock: {wall:.1f} h since {fmt(wall_from)}, limit {hours} h")
    if over:
        out.append(f"needs_human: task open over {hours} h wall-clock")
    out.append(f"remaining: steps {max(0, STEPS_LIMIT - steps)}, active {max(0, limit - minutes)} min, "
               f"wall {max(0.0, hours - wall):.1f} h")
    out.append(f"budget: steps {steps}/{STEPS_LIMIT}, active {minutes}/{limit} min, wall {math.floor(wall)}/{hours} h")
    return out, steps < STEPS_LIMIT and minutes < limit and not over, origin


def read_journal(path):
    """The journal's lines, read by _journal.read_journal (as stored, newline="") and split on "\n" only: a
    lone "\r" or U+2028 stays inside its line. Also used by retro.py."""
    if _read_journal is not None and _lines_of is not None and _journal_entries is not None:
        text = _read_journal(path)
        if text is None:
            raise BadInput(f"cannot read the journal {path}")
        return journal_lines(text)
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as handle:
            return journal_lines(handle.read())
    except OSError as err:
        raise BadInput(f"cannot read the journal {path}: {err.strerror}")


def first_request(entries):
    return next((text for _, text in entries if text.startswith("request:")), None)


def subtask_journals(path, lines, explicit, now):
    """[(slug, lines, runs)] of the subtask journals of the root journal `path`, and the lines to print."""
    root_slug = os.path.basename(path)[:-3]
    try:
        request = first_request(parse(lines))
    except BadInput as err:
        raise BadInput(f"{path}: {err}")
    parent = SUBTASK_OF.match(request or "")
    if parent:
        raise BadInput(f"{path} is the journal of a subtask of {parent.group(1)}: "
                       f"give the root journal {parent.group(1)}.md (unblock.md, Budget)")
    folder = os.path.dirname(path)
    wanted, notes = [], []
    for _, text in parse(lines):
        m = SPLIT.match(text)
        if m:
            sub = os.path.join(folder, m.group(1) + ".md")
            if os.path.isfile(sub):
                wanted.append(sub)
            else:
                notes.append(f"subtask {m.group(1)}: no journal yet, not counted")
    for sub in explicit:
        if not sub.endswith(".md") or not os.path.isfile(sub):
            raise BadInput(f"--subtask-journal {sub}: not a journal file `<sub slug>.md`")
        wanted.append(sub)
    found, seen = [], {os.path.realpath(path)}
    for sub in wanted:
        real = os.path.realpath(sub)
        if real in seen:
            if real == os.path.realpath(path):
                raise BadInput(f"{sub} is the root journal itself, not a subtask")
            continue
        seen.add(real)
        sub_lines = read_journal(sub)
        try:
            request = first_request(parse(sub_lines))
        except BadInput as err:
            raise BadInput(f"{sub}: {err}")
        m = SUBTASK_OF.match(request or "")
        if not m or m.group(1) != root_slug:
            raise BadInput(f"{sub}: its first `request:` line must read `request: subtask of {root_slug} — <title>`")
        found.append((os.path.basename(sub)[:-3], sub_lines, read_register(sub[:-3] + ".runs", now), sub))
    return found, notes


METRIC_MODES = ("print", "run", "do")
METRIC_GAP = 3600        # --stations with no session line: one gap between invocations counts at most this


def metrics_path(journal):
    """`<slug>.metrics.jsonl` beside the journal `<slug>.md` (next_step.py writes one line per invocation)."""
    return journal[:-3] + ".metrics.jsonl"


def _count(value, real=False):
    """A non-negative int (a number of seconds too when `real`), else ValueError; bool is no number."""
    if isinstance(value, bool) or not isinstance(value, (int, float) if real else int) or value < 0:
        raise ValueError(value)
    return float(value) if real else value


def read_metrics(path):
    """(rows sorted by end time, notes) of a metrics file; (None, notes) when it does not exist. A row: t (end,
    datetime), start, station (int or None), mode, agent_steps, executed, journal_auto, read_bytes, secs. A line
    that is not one well-formed object of next_step.py's form is skipped and named in the notes."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except FileNotFoundError:
        return None, [f"metrics: none ({os.path.basename(path)} missing)"]
    except OSError as err:
        raise BadInput(f"cannot read {path}: {err.strerror}")
    rows, notes = [], []
    for number, raw in enumerate(text.split("\n"), 1):
        if not raw.strip():
            continue
        try:
            item = json.loads(raw)
            if not isinstance(item, dict) or item.get("mode") not in METRIC_MODES:
                raise ValueError("form")
            station = item.get("station")
            if station is not None:
                _count(station)
            secs = _count(item.get("secs", 0), real=True)
            end = when(str(item["t"]))
            rows.append({"t": end, "start": end - timedelta(seconds=secs), "station": station,
                         "mode": item["mode"], "agent_steps": _count(item.get("agent_steps", 0)),
                         "executed": _count(item.get("executed", 0)),
                         "journal_auto": _count(item.get("journal_auto", 0)),
                         "read_bytes": _count(item.get("read_bytes", 0)), "secs": secs})
        except (ValueError, KeyError, TypeError, BadInput):
            notes.append(f"metrics line {number} unreadable, skipped")
    rows.sort(key=lambda r: r["start"])
    return rows, notes


def station_costs(rows, sessions):
    """{station: {invocations, turns, read_bytes, active, run, executed, journal_auto}} (seconds) from metrics rows
    (read_metrics) and the journal's session intervals (journal_spans): see --stations."""
    sessions = union(sessions)
    costs = {}
    for i, row in enumerate(rows):
        c = costs.setdefault(row["station"], {"invocations": 0, "turns": 0, "read_bytes": 0, "active": 0.0,
                                              "run": 0.0, "executed": 0, "journal_auto": 0})
        c["invocations"] += 1
        c["turns"] += 1 if row["agent_steps"] > 0 else 0
        for field in ("read_bytes", "executed", "journal_auto"):
            c[field] += row[field]
        a = row["start"]
        b = max(a, rows[i + 1]["start"] if i + 1 < len(rows) else row["t"])
        own = min(row["t"], b)
        if sessions:
            span, mine = overlap(sessions, a, b), overlap(sessions, a, own)
        else:
            span = min((b - a).total_seconds(), METRIC_GAP)
            mine = min((own - a).total_seconds(), span)
        if row["mode"] == "run":
            c["run"] += row["secs"]
            span -= mine
        c["active"] += max(0.0, span)
    return costs


def station_report(path, now):
    """(markdown lines, costs, notes) of --stations for the journal at `path`."""
    rows, notes = read_metrics(metrics_path(path))
    if rows is None:
        return notes, {}, notes
    sessions = []
    try:
        entries = parse(read_journal(path))
        sessions = journal_spans(entries, now, {}, [], "")[0]
    except BadInput as err:
        notes.append(f"journal unreadable, gaps capped at {METRIC_GAP // 60} min: {err}")
    if not sessions:
        notes.append(f"no session interval in the journal: each gap counts at most {METRIC_GAP // 60} min")
    costs = station_costs(rows, sessions)
    lines = ["| Station | Turns | Read bytes | Active min | Run min | Invocations |", "|---|---|---|---|---|---|"]
    total = {"invocations": 0, "turns": 0, "read_bytes": 0, "active": 0.0, "run": 0.0}
    for station in sorted(costs, key=lambda s: -1 if s is None else s):
        c = costs[station]
        for field in total:
            total[field] += c[field]
        lines.append(f"| {'-' if station is None else station} | {c['turns']} | {c['read_bytes']} | "
                     f"{c['active'] / 60:.1f} | {c['run'] / 60:.1f} | {c['invocations']} |")
    lines.append(f"| total | {total['turns']} | {total['read_bytes']} | {total['active'] / 60:.1f} | "
                 f"{total['run'] / 60:.1f} | {total['invocations']} |")
    return lines + notes, costs, notes


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    path, rest, subtasks, now = argv[0], argv[1:], None, datetime.now(timezone.utc)
    gate = log = None
    explicit, stations = [], False
    while rest:
        flag = rest.pop(0)
        if flag == "--subtasks" and rest and rest[0].isdigit() and subtasks is None:
            subtasks = int(rest.pop(0))
        elif flag == "--subtask-journal" and rest:
            explicit.append(rest.pop(0))
        elif flag == "--now" and rest:
            now = when(rest.pop(0))
        elif flag == "--gate-dir" and rest and gate is None and log is None:
            gate = rest.pop(0)
        elif flag == "--log" and rest and gate is None and log is None:
            log = rest.pop(0)
        elif flag == "--stations" and not stations:
            stations = True
        else:
            raise BadInput(f"unexpected argument {flag}")
    if not path.endswith(".md"):
        raise BadInput(f"{path}: the journal is `<slug>.md`, beside its register `<slug>.runs`")
    if stations:
        if gate is not None or log is not None or explicit or subtasks is not None:
            raise BadInput("--stations takes only --now")
        print("\n".join(station_report(path, now)[0]))
        return 0
    lines = read_journal(path)
    runs = read_register(path[:-3] + ".runs", now)
    subs, notes = subtask_journals(path, lines, explicit, now)
    if subtasks is not None and subtasks != len(subs):
        raise BadInput(f"--subtasks {subtasks}, but {len(subs)} subtask journals were found "
                       f"(`split:` lines and --subtask-journal)")
    out, fits, origin = compute(lines, len(subs), now, runs, [x[:3] for x in subs], path,
                                {x[0]: x[3] for x in subs})
    out[1:1] = notes
    repeated = False
    if gate is not None:
        digest = gate_digest(gate)
        if digest is None:
            raise BadInput(f"{gate}: the gate is CLEAR, there is no failure to digest")
        count = same_in_a_row(gate, digest, origin)
        out[-1:-1] = [f"digest: {digest}", f"same failure: {count} in a row"]
        repeated = count >= 3
    elif log is not None:
        digest = hashlib.sha256("\n".join(normalise(l.rstrip()) for l in tail(log)).encode()).hexdigest()[:12]
        out.insert(-1, f"digest: {digest}")
    print("\n".join(out))
    return 1 if not fits else 3 if repeated else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BadInput as err:
        print(f"budget.py: {err}", file=sys.stderr)
        sys.exit(2)
