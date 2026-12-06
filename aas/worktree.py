"""Isolated git worktree manager with APFS Copy-on-Write cache hydration (`aas wt`)."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Sequence

from .config import resolve_repo_config

__all__ = ["clean_worktree", "create_worktree", "list_worktrees", "main", "slugify_task"]

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify_task(raw: str) -> str:
    """Normalize a free-form task name into a safe branch/worktree slug."""
    slug = _SLUG_RE.sub("-", raw.strip().lower()).strip("-")
    if not slug or slug in (".", ".."):
        raise ValueError(f"Invalid worktree task slug: {raw!r}")
    return slug[:64].rstrip("-")


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, errors="replace", timeout=60, check=check,
    )


def _resolve_main_repo(repo: str | Path) -> Path:
    p = Path(repo).expanduser().resolve()
    res = _git(p, "rev-parse", "--git-common-dir", check=False)
    if res.returncode != 0:
        raise RuntimeError(f"Not a git repository: {p}")
    common = Path(res.stdout.strip())
    if not common.is_absolute():
        common = (p / common).resolve()
    if common.name == ".git":
        return common.parent
    top = _git(p, "rev-parse", "--show-toplevel", check=True).stdout.strip()
    return Path(top).resolve()


def _is_git_tracked(repo: Path, rel_path: str) -> bool:
    res = _git(repo, "ls-files", "--error-unmatch", "--", rel_path, check=False)
    return res.returncode == 0


def _cow_copy(src: Path, dst: Path) -> bool:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        try:
            res = subprocess.run(["cp", "-cR", str(src), str(dst)], capture_output=True, timeout=180, check=False)
            if res.returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        if src.is_dir():
            shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)
        return True
    except OSError:
        return False


def _strip_unity_locks(wt_path: Path) -> list[str]:
    removed: list[str] = []
    for rel in (
        "Temp/UnityLockfile",
        "Library/UnityLockfile",
        "Library/ArtifactDB-lock",
        "Library/SourceAssetDB-lock",
        "Library/EditorInstance.json",
        "Library/EditorOnlyScriptingSettings.json",
    ):
        p = wt_path / rel
        if p.exists() or p.is_symlink():
            try:
                p.unlink()
                removed.append(rel)
            except OSError:
                pass
    return removed


def create_worktree(
    repo: str | Path,
    slug_raw: str,
    *,
    base_ref: str = "HEAD",
    branch_prefix: str = "aas/",
    cow_dirs: Sequence[str] | None = None,
    core_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Create `<main_repo>-wt/<slug>` on branch `aas/<slug>` and hydrate untracked CoW caches."""
    slug = slugify_task(slug_raw)
    main_repo = _resolve_main_repo(repo)
    wt_root = main_repo.parent / f"{main_repo.name}-wt"
    wt_path = wt_root / slug
    branch = f"{branch_prefix}{slug}"

    if wt_path.exists():
        raise RuntimeError(f"Worktree path already exists: {wt_path}")
    br_check = _git(main_repo, "show-ref", "--verify", f"refs/heads/{branch}", check=False)
    if br_check.returncode == 0:
        raise RuntimeError(f"Branch already exists: {branch} (choose another slug or clean it first)")

    base_sha_res = _git(main_repo, "rev-parse", base_ref, check=False)
    if base_sha_res.returncode != 0:
        raise RuntimeError(f"Cannot resolve base_ref {base_ref!r}: {base_sha_res.stderr.strip()}")
    base_sha = base_sha_res.stdout.strip()

    wt_root.mkdir(parents=True, exist_ok=True)
    add_res = _git(main_repo, "worktree", "add", "-b", branch, str(wt_path), base_sha, check=False)
    if add_res.returncode != 0:
        raise RuntimeError(f"git worktree add failed: {add_res.stderr.strip()}")

    if cow_dirs is None:
        cfg = resolve_repo_config(main_repo, core_dir=core_dir)
        eff_cow = list(cfg.cow_dirs)
    else:
        eff_cow = list(cow_dirs)

    copied: list[str] = []
    for rel in eff_cow:
        norm = str(rel).strip().lstrip("/")
        if not norm or ".." in Path(norm).parts:
            continue
        src = main_repo / norm
        dst = wt_path / norm
        if not src.exists() or dst.exists():
            continue
        # Skip tracked files so the newly created worktree stays 100% clean in `git status`
        if _is_git_tracked(main_repo, norm):
            continue
        if _cow_copy(src, dst):
            copied.append(norm)

    _strip_unity_locks(wt_path)

    return {
        "ok": True,
        "main_repo": str(main_repo),
        "path": str(wt_path.resolve()),
        "branch": branch,
        "base_sha": base_sha,
        "copied": copied,
    }


def list_worktrees(repo: str | Path) -> list[dict[str, Any]]:
    """Return parsed list of git worktrees for *repo*."""
    main_repo = _resolve_main_repo(repo)
    out = _git(main_repo, "worktree", "list", "--porcelain", check=True).stdout
    items: list[dict[str, Any]] = []
    cur: dict[str, Any] = {}
    for raw in out.splitlines():
        line = raw.strip()
        if not line:
            if cur:
                items.append(cur)
                cur = {}
            continue
        if line.startswith("worktree "):
            cur["path"] = str(Path(line[len("worktree "):]).resolve())
        elif line.startswith("HEAD "):
            cur["head"] = line[len("HEAD "):]
        elif line.startswith("branch "):
            ref = line[len("branch "):]
            cur["branch"] = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref
        elif line == "detached":
            cur["detached"] = True
        elif line.startswith("prunable"):
            cur["prunable"] = True
    if cur:
        items.append(cur)
    return items


def clean_worktree(
    repo: str | Path,
    slug_raw: str,
    *,
    force: bool = False,
    delete_branch: bool = False,
    branch_prefix: str = "aas/",
) -> dict[str, Any]:
    """Remove `<main_repo>-wt/<slug>` and optionally delete its branch."""
    slug = slugify_task(slug_raw)
    main_repo = _resolve_main_repo(repo)
    wt_path = main_repo.parent / f"{main_repo.name}-wt" / slug
    branch = f"{branch_prefix}{slug}"

    args = ["worktree", "remove"]
    if force:
        args.append("--force")
    args.append(str(wt_path))
    rem = _git(main_repo, *args, check=False)
    if rem.returncode != 0 and wt_path.exists():
        return {"ok": False, "error": rem.stderr.strip(), "path": str(wt_path)}
    _git(main_repo, "worktree", "prune", check=False)

    branch_deleted = False
    if delete_branch:
        flag = "-D" if force else "-d"
        dres = _git(main_repo, "branch", flag, branch, check=False)
        branch_deleted = dres.returncode == 0
    return {"ok": True, "path": str(wt_path), "branch": branch, "branch_deleted": branch_deleted}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aas wt", description="Manage isolated AAS git worktrees (APFS CoW)")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_new = sub.add_parser("new", help="Create isolated worktree <repo>-wt/<slug> on branch aas/<slug>")
    p_new.add_argument("slug", help="Short task slug (e.g. fix-keyboard-popup)")
    p_new.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_new.add_argument("--base", default="HEAD", help="Base ref (default: HEAD)")
    p_new.add_argument("--json", dest="as_json", action="store_true", help="Output JSON")

    p_ls = sub.add_parser("list", help="List active worktrees")
    p_ls.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_ls.add_argument("--json", dest="as_json", action="store_true", help="Output JSON")

    p_cl = sub.add_parser("clean", help="Remove a worktree created by aas wt new")
    p_cl.add_argument("slug", help="Task slug to remove")
    p_cl.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_cl.add_argument("--force", action="store_true", help="Force removal even if dirty")
    p_cl.add_argument("--delete-branch", action="store_true", help="Also delete branch aas/<slug>")
    p_cl.add_argument("--json", dest="as_json", action="store_true", help="Output JSON")

    p_pr = sub.add_parser("prune", help="Prune stale git worktree metadata")
    p_pr.add_argument("--repo", default=".", help="Repository path (default: .)")

    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.subcommand == "new":
            info = create_worktree(args.repo, args.slug, base_ref=args.base)
            if args.as_json:
                print(json.dumps(info, indent=2, ensure_ascii=False))
            else:
                print(f"Worktree ready: {info['path']}")
                print(f"Branch: {info['branch']} (base {info['base_sha'][:12]})")
                if info["copied"]:
                    print(f"CoW hydrated: {', '.join(info['copied'])}")
            return 0
        if args.subcommand == "list":
            items = list_worktrees(args.repo)
            if args.as_json:
                print(json.dumps(items, indent=2, ensure_ascii=False))
            else:
                for it in items:
                    br = it.get("branch") or ("detached" if it.get("detached") else "?")
                    flag = " [prunable]" if it.get("prunable") else ""
                    print(f"  {it.get('path')}  [{br}]{flag}")
            return 0
        if args.subcommand == "clean":
            res = clean_worktree(args.repo, args.slug, force=args.force, delete_branch=args.delete_branch)
            if args.as_json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            elif res["ok"]:
                print(f"Removed worktree: {res['path']}" + (f" (deleted branch {res['branch']})" if res["branch_deleted"] else ""))
            else:
                print(f"error: {res.get('error')}", file=sys.stderr)
            return 0 if res["ok"] else 1
        main_repo = _resolve_main_repo(args.repo)
        _git(main_repo, "worktree", "prune", check=True)
        print(f"Pruned stale worktrees in {main_repo}")
        return 0
    except (RuntimeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
