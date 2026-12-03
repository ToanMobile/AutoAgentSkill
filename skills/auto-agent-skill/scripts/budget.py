#!/usr/bin/env python3
"""The budget of a root task, computed from its journal (unblock.md, "Budget of a root task").

Usage:
  budget.py <journal> [--subtasks N] [--now <iso time>]

Counts from the `request:` line, or from the newest `unblocked:` line that
carries the user's words (any `unblocked:` line except the resume forms
`unblocked: quota|infra|t3 — resumed by …`).

Unblock steps: every `unblock[T2]`, `unblock[T3]` and `unblock[T4]` line,
written `unblock[T<n>] <class> digest=<digest>: …`. A line of class `infra`
or `quota` is not counted; class `flaky_test` counts once per digest; a line
whose class cannot be read is counted. Every such line is counted however its
class and digest are written: the parse never drops a step.

Active minutes: the sum of the session intervals, each from a
`session: start` line to its `session: end` line. A session with no end line
ends at its last journal line; the newest one, when it has no end line, ends
now (`--now` sets "now"), so run this after writing your `session: start`.
From that sum the waits on other agents are taken away: the union of the
spans `start=<iso>` + `elapsed=<s>` of the `call:` lines, so two calls that
ran in parallel are taken away once. A `call:` line without both values
takes nothing away. Partial minutes are rounded up.

--subtasks N   the number of subtasks the task was split into; the minute
               limit 180 is multiplied by 1 + min(N-1, 3)/2 (unblock.md).

Prints each counted step, each session, and last the line
  budget: steps <a>/10, active <m>/<limit> min
which is the text a `budget_exceeded:` line copies.

Exit codes: 0 one more step fits (a < 10 and m < limit); 1 the budget is
spent: write `budget_exceeded:` and go to T5; 2 usage error, a journal that
cannot be read, no `request:` line, or a `session:` or `call:` line whose time
cannot be read.
"""
import math
import re
import sys
from datetime import datetime, timedelta, timezone

STEPS_LIMIT = 10
MINUTES = 180
TIME = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?"
LINE = re.compile(rf"^\s*(?:[-*]\s+)?({TIME})\s+(.*)$")
RESUME = re.compile(r"^(quota|infra|t3)\b", re.I)
STEP = re.compile(r"^unblock\[T(\d)\]")
CLASS = re.compile(r"^\]\s*([A-Za-z][A-Za-z_-]*)(?=\s|:|$)")
DIGEST = re.compile(r"\bdigest=(.*?)(?::\s|:$|$)")


class BadInput(Exception):
    pass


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


def compute(lines, subtasks, now):
    entries = []
    for raw in lines:
        m = LINE.match(raw)
        if m:
            entries.append((when(m.group(1)), m.group(2).strip()))
        elif re.search(r"(?:^|\s)(?:session:\s*(?:start|end)\b|call:)", raw):
            raise BadInput(f"a journal line without a readable time: {raw.strip()[:120]}")
    starts = [i for i, (_, text) in enumerate(entries)
              if text.startswith("request:")
              or (text.startswith("unblocked:") and not RESUME.match(text[len("unblocked:"):].strip()))]
    if not starts:
        raise BadInput("the journal has no `request:` line")
    first = starts[-1]
    origin, origin_text = entries[first]
    out = [f"counted from {origin.strftime('%Y-%m-%dT%H:%M:%SZ')}: {origin_text[:100]}"]

    steps, flaky = 0, set()
    for stamp, text in entries[first + 1:]:
        m = STEP.match(text)
        if not m or m.group(1) not in ("2", "3", "4"):
            continue
        head = text[m.end() - 1:]
        c, d = CLASS.match(head), DIGEST.search(head)
        cls = c.group(1).lower().replace("-", "_") if c and not c.group(1).startswith("digest") else None
        digest = d.group(1).strip() if d else None
        if cls in ("infra", "quota"):
            out.append(f"step not counted ({cls}): {text[:100]}")
            continue
        if cls == "flaky_test" and digest:
            if digest in flaky:
                out.append(f"step not counted (flaky_test digest counted once): {text[:100]}")
                continue
            flaky.add(digest)
        steps += 1
        out.append(f"step {steps}: {text[:100]}")

    sessions, open_at, last = [], None, None
    for stamp, text in entries:
        if text.startswith("session:"):
            word = text[len("session:"):].split()
            if word and word[0] == "start":
                if open_at is not None:
                    sessions.append((open_at, last))
                open_at = stamp
            elif word and word[0] == "end" and open_at is not None:
                sessions.append((open_at, stamp))
                open_at = None
        last = stamp
    if open_at is not None:
        sessions.append((open_at, max(now, open_at)))

    waits = []
    for stamp, text in entries:
        if text.startswith("call:"):
            s, e = re.search(r"\bstart=(\S+)", text), re.search(r"\belapsed=(\d+(?:\.\d+)?)\b", text)
            if s and e:
                begin = when(s.group(1))
                waits.append((begin, begin + timedelta(seconds=float(e.group(1)))))
    waits = union(waits)

    seconds = 0.0
    for a, b in sessions:
        a = max(a, origin)
        if b <= a:
            continue
        span = (b - a).total_seconds()
        waited = overlap(waits, a, b)
        seconds += span - waited
        out.append(f"session {a.strftime('%Y-%m-%dT%H:%M:%SZ')} → {b.strftime('%Y-%m-%dT%H:%M:%SZ')}: "
                   f"{span / 60:.1f} min, of which {waited / 60:.1f} min waiting on calls")
    minutes = math.ceil(max(0.0, seconds) / 60 - 1e-9)
    n = max(1, subtasks)
    limit = int(MINUTES * (1 + min(n - 1, 3) / 2))
    out.append(f"budget: steps {steps}/{STEPS_LIMIT}, active {minutes}/{limit} min")
    return out, steps < STEPS_LIMIT and minutes < limit


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    path, rest, subtasks, now = argv[0], argv[1:], 0, datetime.now(timezone.utc)
    while rest:
        flag = rest.pop(0)
        if flag == "--subtasks" and rest and rest[0].isdigit():
            subtasks = int(rest.pop(0))
        elif flag == "--now" and rest:
            now = when(rest.pop(0))
        else:
            raise BadInput(f"unexpected argument {flag}")
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()
    except OSError as err:
        raise BadInput(f"cannot read the journal {path}: {err.strerror}")
    out, fits = compute(lines, subtasks, now)
    print("\n".join(out))
    return 0 if fits else 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BadInput as err:
        print(f"budget.py: {err}", file=sys.stderr)
        sys.exit(2)
