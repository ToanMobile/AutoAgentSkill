#!/usr/bin/env python3
"""Fingerprint of what a branch changes: the thing a review PASS is bound to.

Usage: diff_fingerprint.py <base-sha> [<head>] [--repo DIR]

The fingerprint is the SHA-256 over one line per changed path:
    <status> <new mode> <new blob hash> <path>
taken from `git diff --raw` between the base and the head (default HEAD). It
changes when any changed file's bytes or mode change, when a file is added to
or dropped from the change, and for binary files and whitespace alike. It does
not change when the branch is rebased or merged onto a newer base that did not
touch those files.

--repo DIR runs it against the repository at DIR (the task worktree, "$WT")
instead of the current directory.

Prints `<fingerprint> <number of paths>` and exits 0. Exits 1, printing
nothing on standard output, when it is called wrongly, outside a git
repository, with a base or head that is not a commit, or when base..head
changes nothing (`empty diff — run it in the task worktree or pass --repo`):
an empty fingerprint is never valid for a task.
"""
import hashlib
import os
import subprocess
import sys

_SAFE_GIT_FLAGS = (
    "-c", "core.fsmonitor=false",
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.sshCommand=false",
    "-c", "core.pager=cat",
)


def git(repo, *args):
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
    env.pop("GIT_EXTERNAL_DIFF", None)
    arg_list = list(args)
    if arg_list and arg_list[0] == "diff" and "--no-ext-diff" not in arg_list:
        arg_list = ["diff", "--no-ext-diff", *arg_list[1:]]
    return subprocess.run(
        ["git", "-C", repo, *_SAFE_GIT_FLAGS, *arg_list],
        check=True, capture_output=True, env=env,
    ).stdout.decode("utf-8", "replace")


def main(argv):
    if any(arg in ("-h", "--help") for arg in argv):
        print(__doc__)
        return 0
    repo, args = ".", list(argv)
    if "--repo" in args:
        at = args.index("--repo")
        if at + 1 >= len(args) or args.count("--repo") > 1:
            args = []                                   # a usage error below
        else:
            repo = args[at + 1]
            del args[at:at + 2]
    if not 1 <= len(args) <= 2 or any(arg.startswith("-") or not arg.strip() for arg in args) or not repo.strip():
        print("usage: diff_fingerprint.py <base-sha> [<head>] [--repo DIR]   (--help for details)", file=sys.stderr)
        return 1
    base, head = args[0], (args[1] if len(args) > 1 else "HEAD")
    try:
        git(repo, "rev-parse", "--git-dir")
        for name in (base, head):
            git(repo, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}")
        raw = git(repo, "diff", "--raw", "-z", "--no-abbrev", "--no-renames", base, head)
    except FileNotFoundError:
        print("git is not installed", file=sys.stderr)
        return 1
    except NotADirectoryError:
        print(f"--repo {repo}: not a directory", file=sys.stderr)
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
    if not lines:
        print("empty diff — run it in the task worktree or pass --repo", file=sys.stderr)
        return 1
    lines.sort()
    digest = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
    print(f"{digest} {len(lines)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
