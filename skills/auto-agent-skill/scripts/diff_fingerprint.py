#!/usr/bin/env python3
"""Fingerprint of what a branch changes: the thing a review PASS is bound to.

Usage: diff_fingerprint.py <base-sha> [<head>]

The fingerprint is the SHA-256 over one line per changed path:
    <status> <new mode> <new blob hash> <path>
taken from `git diff --raw` between the base and the head (default HEAD). It
changes when any changed file's bytes or mode change, when a file is added to
or dropped from the change, and for binary files and whitespace alike. It does
not change when the branch is rebased or merged onto a newer base that did not
touch those files.

Prints `<fingerprint> <number of paths>` and exits 0. Exits 1, printing
nothing on standard output, when it is called wrongly, outside a git
repository, or with a base or head that is not a commit.
"""
import hashlib
import subprocess
import sys


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout.decode("utf-8", "replace")


def main(argv):
    if any(arg in ("-h", "--help") for arg in argv):
        print(__doc__)
        return 0
    if not 1 <= len(argv) <= 2 or any(arg.startswith("-") or not arg.strip() for arg in argv):
        print("usage: diff_fingerprint.py <base-sha> [<head>]   (--help for details)", file=sys.stderr)
        return 1
    base, head = argv[0], (argv[1] if len(argv) > 1 else "HEAD")
    try:
        git("rev-parse", "--git-dir")
        for name in (base, head):
            git("rev-parse", "--verify", "--quiet", f"{name}^{{commit}}")
        raw = git("diff", "--raw", "-z", "--no-abbrev", "--no-renames", base, head)
    except FileNotFoundError:
        print("git is not installed", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as err:
        detail = err.stderr.decode("utf-8", "replace").strip() or f"not a commit: {' '.join(argv)}"
        print(f"git failed: {detail}", file=sys.stderr)
        return 1
    fields = raw.split("\0")
    lines = []
    for i in range(0, len(fields) - 1, 2):
        meta = fields[i].lstrip(":").split()
        lines.append(f"{meta[4]} {meta[1]} {meta[3]} {fields[i + 1]}")
    lines.sort()
    digest = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
    print(f"{digest} {len(lines)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
