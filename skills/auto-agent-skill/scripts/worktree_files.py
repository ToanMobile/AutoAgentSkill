#!/usr/bin/env python3
"""Copy the user's gitignored local files (local.properties, SDK paths, prebuilt libraries) into a new worktree.

Usage: worktree_files.py copy <root> <worktree>

<root> is the main checkout. The files to copy are named by the key
`worktree_copy_files` of <root>/.aas/config, one line:

    worktree_copy_files: CarConnect/local.properties, PhoneConnect/local.properties, CarConnect/app/libs/*.aar

Each entry is a path or a glob (`*`, `?`, `[...]`, `**`) relative to <root>.
Every file it matches is copied to the same relative path inside <worktree>:
a real copy, never a symlink or a hard link, so a test that writes to the file
cannot change the main checkout's copy.

Refused (exit 2, nothing copied), before anything is copied: an entry that is
absolute or contains `..`; a match that resolves outside <root> (a symlink
pointing out); an entry without a wildcard that names a directory (a glob
copies the files it matches and passes over directories); a match git tracks
in <root>; a destination
that is not ignored in <worktree> (`git check-ignore`), because the copy could
then be committed; a destination that exists as a directory or a symlink; the
key given twice.

Prints `copied <path> <bytes>` per file, `missing <entry>` for an entry that
matches nothing, and `refused: <reason>`. `.aas/config` is `key: value`
lines; only this one key is read, and no TOML form (`[worktree] copy_files`)
is understood. oracle.py runs the same copy into its two temporary worktrees.

Exit codes: 0 copied everything (or no config, or no key);
            2 refused or called wrongly (nothing was copied);
            3 at least one entry matched nothing (every other file was copied).
"""
import glob
import os
import re
import shutil
import subprocess
import sys

KEY = "worktree_copy_files"


class Refused(Exception):
    pass


def entries(root):
    """The entries of the key, [] when there is no config or no key."""
    path = os.path.join(root, ".aas", "config")
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except FileNotFoundError:
        return []
    except OSError as err:
        raise Refused(f"cannot read {path}: {err.strerror}")
    values = [m.group(1) for m in (re.match(rf"\s*{KEY}\s*:(.*)$", line) for line in lines) if m]
    if len(values) > 1:
        raise Refused(f"{KEY} is given {len(values)} times in {path}")
    return [item.strip() for item in values[0].split(",") if item.strip()] if values else []


def git(cwd, *args, stdin=None):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, input=stdin)


def plan(root, worktree):
    """Return ([(relative path, source, destination)], [missing entries]); raise Refused for any bad entry."""
    real_root = os.path.realpath(root)
    files, missing = [], []
    for entry in entries(root):
        parts = re.split(r"[\\/]+", entry)
        if os.path.isabs(entry) or entry.startswith("~") or re.match(r"[A-Za-z]:", entry) or ".." in parts:
            raise Refused(f"entry {entry!r} must be a path inside the checkout: no absolute path, no `..`")
        pattern = glob.has_magic(entry)
        found = sorted(glob.glob(os.path.join(glob.escape(root), entry), recursive=True))
        if not pattern and not os.path.lexists(os.path.join(root, entry)):
            found = []
        if not found:
            missing.append(entry)
        for source in found:
            rel = os.path.relpath(source, root).replace(os.sep, "/")
            real = os.path.realpath(source)
            if os.path.commonpath([real_root, real]) != real_root:
                raise Refused(f"{rel} (from {entry!r}) resolves outside the checkout")
            if os.path.isdir(real):
                if pattern:
                    continue                       # a glob may match directories on its way; only files are copied
                raise Refused(f"{rel} is a directory; name the files or use a glob such as {rel}/*")
            files.append((rel, source, os.path.join(worktree, rel)))
    paths = sorted({rel for rel, _, _ in files})
    if not paths:
        return [], missing
    tracked = git(root, "--literal-pathspecs", "ls-files", "-z", "--", *paths)
    if tracked.returncode:
        raise Refused(f"git ls-files failed in {root}: {tracked.stderr.decode(errors='replace').strip()}")
    for rel in filter(None, tracked.stdout.decode("utf-8", "replace").split("\0")):
        raise Refused(f"{rel} is tracked by git; only ignored local files are copied")
    ignored = git(worktree, "check-ignore", "-z", "--stdin", stdin="\0".join(paths).encode() + b"\0")
    if ignored.returncode not in (0, 1):
        raise Refused(f"git check-ignore failed in {worktree}: {ignored.stderr.decode(errors='replace').strip()}")
    ignored = set(ignored.stdout.decode("utf-8", "replace").split("\0"))
    for rel in paths:
        if rel not in ignored:
            raise Refused(f"{rel} is not ignored in {worktree}: a copy there could be committed")
    for rel, _, dest in files:
        if os.path.islink(dest) or os.path.isdir(dest):
            raise Refused(f"{rel} already exists in {worktree} as a {'symlink' if os.path.islink(dest) else 'directory'}")
    return files, missing


def copy(root, worktree, say=print):
    """Copy the configured files; return the exit code. Says one line per file and per missing entry."""
    if not os.path.isdir(root) or not os.path.isdir(worktree):
        say(f"refused: {root if not os.path.isdir(root) else worktree} is not a directory")
        return 2
    try:
        files, missing = plan(root, worktree)
    except Refused as why:
        say(f"refused: {why}")
        return 2
    for rel, source, dest in files:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(source, dest)          # the bytes, never a link
        shutil.copymode(source, dest)
        say(f"copied {rel} {os.path.getsize(dest)}")
    for entry in missing:
        say(f"missing {entry}")
    return 3 if missing else 0


def main(argv):
    if any(arg in ("-h", "--help") for arg in argv):
        print(__doc__)
        return 0
    if len(argv) != 3 or argv[0] != "copy":
        print("usage: worktree_files.py copy <root> <worktree>   (--help for details)", file=sys.stderr)
        return 2
    return copy(argv[1], argv[2])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
