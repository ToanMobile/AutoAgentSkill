from __future__ import annotations

import argparse, os, re, shutil, subprocess
from pathlib import Path

from ._util import read_json, run_git
from .config import load_config, main_repo_root

_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_UNITY_LOCK_GLOBS = (
    "Library/EditorInstance.json",
    "Library/UnityLockfile",
    "Library/**/*-lock",
    "Library/Bee/buildprogram.lock",
    "Library/DataStore/uds*.lock",
    "Library/Search/*-lock",
    "Temp/UnityLockfile",
)


def _unity_editor_live(repo: Path) -> bool:
    if (repo / "Temp" / "UnityLockfile").exists():
        return True
    info = read_json(repo / "Library" / "EditorInstance.json", {})
    pid = info.get("process_id") if isinstance(info, dict) else None
    if type(pid) is not int or pid <= 1:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    ps = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True, timeout=5)
    return ps.returncode == 0 and Path(ps.stdout.strip()).name == "Unity"


def _is_safe_cow_entry(main: Path, rel: str) -> bool:
    parts = Path(rel).parts
    if not parts or Path(rel).is_absolute() or ".." in parts or ".git" in parts:
        return False
    if run_git(main, ["check-ignore", "-q", rel]).returncode == 0:
        return True
    tracked = run_git(main, ["ls-files", "--", rel]).stdout.strip()
    unignored = run_git(main, ["status", "--porcelain", "-uall", "--", rel]).stdout.strip()
    return not tracked and not unignored


def _unlink_or_rmtree(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path, ignore_errors=True)


def _cow_copy_dirs(main: Path, wt: Path, cow_dirs: list[str]) -> None:
    unity_live = _unity_editor_live(main)
    wt_dev = wt.stat().st_dev
    for rel in cow_dirs:
        if unity_live and Path(rel).parts and Path(rel).parts[0] == "Library":
            print(f"Warning: Unity Editor active on {main.name}; skipping CoW for {rel}")
            continue
        if not _is_safe_cow_entry(main, rel):
            continue
        src, dst = main / rel, wt / rel
        if not src.exists() or src.is_symlink() or dst.exists() or dst.is_symlink():
            continue
        if src.stat().st_dev != wt_dev or (src.is_dir() and (src / ".git").exists()):
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            res = subprocess.run(["cp", "-cR", str(src), str(dst)], capture_output=True, timeout=180)
            if res.returncode != 0:
                _unlink_or_rmtree(dst)
        except subprocess.TimeoutExpired:
            _unlink_or_rmtree(dst)
    for pat in _UNITY_LOCK_GLOBS:
        for hit in wt.glob(pat):
            if hit.is_file() or hit.is_symlink():
                hit.unlink(missing_ok=True)


def _copy_claude_local(main: Path, wt: Path) -> None:
    src, dst = main / ".claude" / "settings.local.json", wt / ".claude" / "settings.local.json"
    if src.is_file() and not src.is_symlink() and not dst.exists() and not dst.is_symlink():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def wt_new(repo: Path, slug: str, base: str = "HEAD") -> Path:
    if not _SLUG_RE.match(slug):
        raise ValueError(f"Invalid slug: {slug}")
    main = main_repo_root(repo)
    branch = f"aas/{slug}"
    if run_git(main, ["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"]).returncode == 0:
        raise ValueError(f"Branch already exists: {branch}")
    wt_root = main.parent / f"{main.name}-wt"
    wt_root.mkdir(parents=True, exist_ok=True)
    wt = wt_root / slug
    res = run_git(main, ["worktree", "add", "-b", branch, str(wt), base], timeout=120)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or f"git worktree add failed for {slug}")
    cfg, _ = load_config(main)
    _cow_copy_dirs(main, wt, cfg.cow_dirs)
    _copy_claude_local(main, wt)
    return wt


def wt_clean(repo: Path, slug: str, *, force: bool = False) -> None:
    if not _SLUG_RE.match(slug):
        raise ValueError(f"Invalid slug: {slug}")
    main = main_repo_root(repo)
    wt_root = (main.parent / f"{main.name}-wt").resolve()
    wt = (wt_root / slug).resolve()
    cwd = Path.cwd().resolve()
    if wt == main.resolve() or wt.parent != wt_root or cwd.is_relative_to(wt):
        raise ValueError(f"Refusing to remove unsafe worktree target: {wt}")
    if wt.exists() or not force:
        args = ["worktree", "remove", "-f", "-f", str(wt)] if force else ["worktree", "remove", str(wt)]
        res = run_git(main, args, timeout=180)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or f"worktree remove failed: {wt}")
    br = run_git(main, ["branch", "-D" if force else "-d", f"aas/{slug}"])
    if br.returncode != 0:
        raise RuntimeError(f"Removed worktree but branch aas/{slug} kept ({br.stderr.strip()}); retry with --force")


def wt_cli(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="aas wt")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_new = sub.add_parser("new")
    p_new.add_argument("slug")
    p_new.add_argument("--repo", default=".")
    p_new.add_argument("--base", default="HEAD")
    p_ls = sub.add_parser("list")
    p_ls.add_argument("--repo", default=".")
    p_cl = sub.add_parser("clean")
    p_cl.add_argument("slug")
    p_cl.add_argument("--repo", default=".")
    p_cl.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "new":
            print(f"Worktree ready: {wt_new(Path(args.repo), args.slug, args.base)}")
        elif args.cmd == "list":
            print(run_git(Path(args.repo), ["worktree", "list"]).stdout.strip())
        else:
            wt_clean(Path(args.repo), args.slug, force=args.force)
            print(f"Removed worktree aas/{args.slug}")
        return 0
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}")
        return 2
