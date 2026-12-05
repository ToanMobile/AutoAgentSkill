#!/usr/bin/env python3
"""Annotate a unified diff with old-side and new-side line numbers, changed hunks only.

Usage: git diff <base> HEAD | python3 numbered_diff.py

Reviewers read the diff from a clean checkout of the base, so they cannot
look up new-side line numbers themselves. Each hunk line is prefixed with
`<old>|<new>`; a side that has no line shows `-`. Headers pass through.

A hunk keeps at most CONTEXT (3) unchanged lines before its first change and
after its last; a run of more than 2 x CONTEXT unchanged lines between two
changes splits it in two, each part under its own `@@ -o,n +o,n @@` header.
So a diff made with a wider context (`diff.context`, `-U<n>`, `-W`) is cut to
what git's default shows, never a whole file; a default `git diff` passes
through unchanged.
"""
import re
import sys

HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
CONTEXT = 3


def numbered(kind, old, new, line):
    if kind == "+":
        return f"{'-':>6}|{new:<6} {line}"
    if kind == "-":
        return f"{old:>6}|{'-':<6} {line}"
    if kind == "\\":
        return f"{'':>6} {'':<6} {line}"
    return f"{old:>6}|{new:<6} {line}"


def span(start, count):
    """git's `start,count` (`start` alone for one line; the line before for none)."""
    return str(start) if count == 1 else f"{start - 1 if count == 0 and start else start},{count}"


def cut(header, rows):
    """The output lines of one hunk. `rows`: (kind, old, new, line), kind ' ', '+', '-' or '\\'."""
    lines = [i for i, row in enumerate(rows) if row[0] != "\\"]
    changes = [p for p, i in enumerate(lines) if rows[i][0] in "+-"]
    kept = set()
    for p in changes:
        kept.update(lines[max(0, p - CONTEXT):p + CONTEXT + 1])
    if not changes or len(kept) == len(lines):
        return [header] + [numbered(*row) for row in rows]
    parts, part, previous = [], [], None
    for i, row in enumerate(rows):
        keep = i in kept if row[0] != "\\" else previous in kept
        if keep:
            part.append(row)
        elif part and row[0] != "\\":
            parts.append(part)
            part = []
        if row[0] != "\\":
            previous = i
    if part:
        parts.append(part)
    out = []
    for part in parts:
        body = [r for r in part if r[0] != "\\"]
        old_rows, new_rows = [r for r in body if r[0] in " -"], [r for r in body if r[0] in " +"]
        tail = header.split("@@", 2)[2] if header.count("@@") >= 2 and not out else ""
        out.append(f"@@ -{span(body[0][1], len(old_rows))} +{span(body[0][2], len(new_rows))} @@{tail}")
        out += [numbered(*row) for row in part]
    return out


def main() -> int:
    if any(arg in ("-h", "--help") for arg in sys.argv[1:]):
        print(__doc__)
        return 0
    if sys.argv[1:]:
        print("usage: git diff <base> HEAD | numbered_diff.py   (it takes no arguments)", file=sys.stderr)
        return 1
    old = new = None
    header, rows = None, []

    def flush():
        if header is not None:
            for line in cut(header, rows):
                print(line)
        rows.clear()

    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", errors="replace").rstrip("\n")
        match = HUNK.match(line)
        if match:
            flush()
            old, new = int(match.group(1)), int(match.group(2))
            header = line
        elif line.startswith("diff --git") or old is None:
            flush()
            header = None
            if line.startswith("diff --git"):
                old = new = None
            print(line)
        elif line.startswith("+"):
            rows.append(("+", old, new, line))
            new += 1
        elif line.startswith("-"):
            rows.append(("-", old, new, line))
            old += 1
        elif line.startswith("\\"):
            rows.append(("\\", old, new, line))
        else:
            rows.append((" ", old, new, line))
            old += 1
            new += 1
    flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
