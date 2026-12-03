#!/usr/bin/env python3
"""Annotate a unified diff with old-side and new-side line numbers.

Usage: git diff <base> HEAD | python3 numbered_diff.py

Reviewers read the diff from a clean checkout of the base, so they cannot
look up new-side line numbers themselves. Each hunk line is prefixed with
`<old>|<new>`; a side that has no line shows `-`. Headers pass through.
"""
import re
import sys

HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def main() -> int:
    if any(arg in ("-h", "--help") for arg in sys.argv[1:]):
        print(__doc__)
        return 0
    if sys.argv[1:]:
        print("usage: git diff <base> HEAD | numbered_diff.py   (it takes no arguments)", file=sys.stderr)
        return 1
    old = new = None
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", errors="replace").rstrip("\n")
        match = HUNK.match(line)
        if match:
            old, new = int(match.group(1)), int(match.group(2))
            print(line)
        elif line.startswith("diff --git"):
            old = new = None
            print(line)
        elif old is None:
            print(line)
        elif line.startswith("+"):
            print(f"{'-':>6}|{new:<6} {line}")
            new += 1
        elif line.startswith("-"):
            print(f"{old:>6}|{'-':<6} {line}")
            old += 1
        elif line.startswith("\\"):
            print(f"{'':>6} {'':<6} {line}")
        else:
            print(f"{old:>6}|{new:<6} {line}")
            old += 1
            new += 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
