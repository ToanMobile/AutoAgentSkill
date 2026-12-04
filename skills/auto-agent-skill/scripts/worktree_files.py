#!/usr/bin/env python3
"""Copy the user's gitignored local files (local.properties, SDK paths, prebuilt libraries) into a new worktree.

Usage: worktree_files.py copy <root> <worktree>
       worktree_files.py scope --plan <plan file> [--base <ref>] [--repo <worktree>]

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

`scope` (unblock.md, T3 route 1: run it after a T3 subagent returns, before
anything is committed) lists what a change does outside the plan: every path
that differs between --base (default: the branch's fork point, the parent of
the oldest commit of HEAD that no other branch or remote ref holds, so work a
subagent committed is seen too; give the HEAD recorded before the hand-off,
`--base "$T3BASE"`) and the
working tree of --repo (default: the current directory), untracked files not
ignored included, renames as both paths, compared with the plan contract's
`files_to_change` (the one fenced ```json block of --plan). It prints
`outside: <path>` for a changed path that is not in `files_to_change`, and
`test-not-in-plan: <path>` for a changed test file (_paths.is_test, the plan's
`production_paths` never a test) that is neither the `test_path` of a
`red_green_tests` entry nor a path of `unchanged_guards`. It changes nothing:
reverting and logging those paths is the caller's step.
Exit codes of `scope`: 0 nothing outside the plan; 1 at least one line printed;
2 called wrongly, the plan has no readable contract, or git failed.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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


def plan_contract(path):
    """The plan contract: the first fenced ```json block of the plan file that holds an object; Refused otherwise."""
    try:
        text = open(path, encoding="utf-8").read()
    except OSError as err:
        raise Refused(f"cannot read --plan {path}: {err.strerror}")
    for block in re.finditer(r"^```json[ \t]*\r?\n(.*?)^```[ \t]*$", text, re.M | re.S):
        try:
            data = json.loads(block.group(1))
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    raise Refused(f"--plan {path} holds no fenced ```json block with the plan contract")


def plan_paths(contract):
    """(files_to_change paths, the tests the plan lists, production_paths), each a set of repo-relative paths."""
    def paths(key, field):
        out = set()
        for item in contract.get(key) or []:
            value = item.get(field) if isinstance(item, dict) else item if isinstance(item, str) else None
            if isinstance(value, str) and value.strip() and not value.startswith("proof:"):
                out.add(os.path.normpath(value.strip()).replace(os.sep, "/"))
        return out
    return (paths("files_to_change", "path"), paths("red_green_tests", "test_path") | paths("unchanged_guards", "path"),
            paths("production_paths", "path"))


def changed_paths(repo, base):
    """Every repo-relative path that differs between `base` and the working tree, untracked files not ignored
    included, renames as both paths. Refused when git fails."""
    top = git(repo, "rev-parse", "--show-toplevel")
    if top.returncode:
        raise Refused(f"{repo} is not a git checkout: {top.stderr.decode(errors='replace').strip()}")
    top = top.stdout.decode("utf-8", "replace").strip()
    diff = git(top, "diff", "--name-only", "--no-renames", "-z", base, "--")
    if diff.returncode:
        raise Refused(f"git diff {base} failed in {top}: {diff.stderr.decode(errors='replace').strip()}")
    extra = git(top, "ls-files", "--others", "--exclude-standard", "--full-name", "-z")
    if extra.returncode:
        raise Refused(f"git ls-files failed in {top}: {extra.stderr.decode(errors='replace').strip()}")
    names = diff.stdout.decode("utf-8", "replace").split("\0") + extra.stdout.decode("utf-8", "replace").split("\0")
    return sorted({n for n in names if n})


EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def branch_base(repo):
    """The default --base: where this branch's own commits start, the parent of the oldest commit reachable from
    HEAD and from no other branch or remote ref (git's empty tree when that commit is a root); HEAD when every
    commit of HEAD is on another ref too. So a subagent that commits its own work is still compared with the
    branch's fork point, never with a HEAD it moved. Refused when git fails."""
    current = git(repo, "symbolic-ref", "-q", "HEAD").stdout.decode("utf-8", "replace").strip()
    refs = git(repo, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes")
    if refs.returncode:
        raise Refused(f"git for-each-ref failed in {repo}: {refs.stderr.decode(errors='replace').strip()}")
    others = [r for r in refs.stdout.decode("utf-8", "replace").split() if r and r != current
              and not r.endswith("/HEAD")]
    own = git(repo, "rev-list", "--reverse", "HEAD", "--not", *others, "--") if others else \
        git(repo, "rev-list", "--reverse", "HEAD", "--")
    if own.returncode:
        raise Refused(f"git rev-list failed in {repo}: {own.stderr.decode(errors='replace').strip()}")
    commits = own.stdout.decode().split()
    if not commits:
        return "HEAD"
    parent = git(repo, "rev-parse", "-q", "--verify", commits[0] + "^")
    return parent.stdout.decode().strip() if parent.returncode == 0 and parent.stdout.strip() else EMPTY_TREE


def scope(plan, base=None, repo=".", say=print):
    """worktree_files.py scope: print each changed path outside the plan; return the exit code (0, 1, 2)."""
    try:
        files, tests, production = plan_paths(plan_contract(plan))
        changed = changed_paths(repo, base or branch_base(repo))
    except Refused as why:
        say(f"refused: {why}")
        return 2
    import _paths                                    # the gate's one definition of a test file
    found = 0
    for path in changed:
        if path not in files:
            say(f"outside: {path}")
            found += 1
        if _paths.is_test(path, frozenset(production)) and path not in tests:
            say(f"test-not-in-plan: {path}")
            found += 1
    return 1 if found else 0


def main(argv):
    if any(arg in ("-h", "--help") for arg in argv):
        print(__doc__)
        return 0
    if argv[:1] == ["scope"]:
        opts, i = {"--plan": None, "--base": None, "--repo": None}, 1
        while i < len(argv):
            if argv[i] not in opts or i + 1 >= len(argv) or opts[argv[i]] is not None:
                print("usage: worktree_files.py scope --plan <plan file> [--base <ref>] [--repo <worktree>]",
                      file=sys.stderr)
                return 2
            opts[argv[i]] = argv[i + 1]
            i += 2
        if not opts["--plan"]:
            print("usage: worktree_files.py scope --plan <plan file> [--base <ref>] [--repo <worktree>]",
                  file=sys.stderr)
            return 2
        return scope(opts["--plan"], opts["--base"], opts["--repo"] or ".")
    if len(argv) != 3 or argv[0] != "copy":
        print("usage: worktree_files.py copy <root> <worktree>   (--help for details)", file=sys.stderr)
        return 2
    return copy(argv[1], argv[2])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
