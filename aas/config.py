from __future__ import annotations
import argparse, re, tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any
from ._util import AAS_HOME, run_git
_SHELL_C_RE = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")


@dataclass
class RepoConfig:
    stack: str = ""
    test_cmd: list[list[str]] = field(default_factory=list)
    junit_xml_globs: list[str] = field(default_factory=list)
    pass_pattern: str = ""
    prod_roots: list[str] = field(default_factory=list)
    test_roots: list[str] = field(default_factory=list)
    ui_globs: list[str] = field(default_factory=list)
    protected_paths: list[str] = field(default_factory=list)
    high_risk_paths: list[str] = field(default_factory=list)
    cow_dirs: list[str] = field(default_factory=list)
    custom_rules: list[dict[str, Any]] = field(default_factory=list)
    finos_mode: bool = False
    cooldown_sec: int = 0
    max_skipped_tests: int = 0
    reviewer_timeout_sec: int = 180
    skip_base_run: bool = False


def main_repo_root(repo: Path) -> Path:
    res = run_git(repo, ["rev-parse", "--path-format=absolute", "--git-common-dir"])
    c = Path(res.stdout.strip()) if res.returncode == 0 and res.stdout.strip() else None
    return c.parent if c and c.name == ".git" else repo.resolve()
def main_repo_name(repo: Path) -> str:
    return main_repo_root(repo).name


def _normalize_test_cmd(raw: Any) -> list[list[str]]:
    if not raw:
        return []
    if isinstance(raw, list) and all(isinstance(x, str) and x.strip() for x in raw):
        cmds = [raw]
    elif isinstance(raw, list) and all(isinstance(x, list) and x and all(isinstance(y, str) and y.strip() for y in x) for x in raw):
        cmds = raw
    else:
        raise ValueError("test_cmd must be non-empty list[str] or list[list[str]]")
    for cmd in cmds:
        i = 0
        while i < len(cmd) and (Path(cmd[i]).name == "env" or "=" in cmd[i] or cmd[i] in ("-i", "-u", "-0")):
            i += 2 if cmd[i] == "-u" else 1
        if i < len(cmd) and cmd[i].startswith("-S"):
            raise ValueError(f"env -S forbidden in test_cmd: {cmd}")
        if i < len(cmd) and Path(cmd[i]).name in ("sh", "bash", "zsh") and any(_SHELL_C_RE.match(a) for a in cmd[i + 1:]):
            raise ValueError(f"Shell wrapper forbidden in test_cmd: {cmd}")
    return cmds

def _read_git_toml(repo: Path, ref: str) -> bytes | None:
    ls = run_git(repo, ["ls-tree", ref, "--", "verify.toml"])
    parts = ls.stdout.strip().split() if ls.returncode == 0 else []
    if len(parts) < 3:
        return None
    if parts[0] not in ("100644", "100755"):
        raise ValueError(f"Unsafe verify.toml mode: {ls.stdout.strip()}")
    blob = run_git(repo, ["cat-file", "blob", parts[2]], text=False)
    return blob.stdout if blob.returncode == 0 else None

def load_config(repo: Path, base_sha: str | None = None) -> tuple[RepoConfig, str]:
    ext = AAS_HOME / "repos" / main_repo_name(repo) / "verify.toml"
    ref = base_sha or "HEAD"
    raw_bytes, source = (ext.read_bytes(), str(ext)) if ext.is_file() else (_read_git_toml(repo, ref), f"{ref}:verify.toml")
    if raw_bytes is None:
        return RepoConfig(), "defaults"
    flat: dict[str, Any] = {}
    for k, v in tomllib.loads(raw_bytes.decode("utf-8")).items():
        flat.update(v) if isinstance(v, dict) and k != "custom_rules" else flat.__setitem__(k, v)
    if "reports" in flat and "junit_xml_globs" not in flat:
        flat["junit_xml_globs"] = flat["reports"]
    if "custom_rules" in flat and not (isinstance(flat["custom_rules"], list) and all(isinstance(r, dict) for r in flat["custom_rules"])):
        raise ValueError("custom_rules must be a list of tables ([[custom_rules]])")
    valid = {f.name for f in fields(RepoConfig)}
    kwargs = {k: v for k, v in flat.items() if k in valid}
    kwargs["test_cmd"] = _normalize_test_cmd(kwargs.get("test_cmd"))
    return RepoConfig(**kwargs), source

def init_cli(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="aas init")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    work = Path(args.repo).resolve()
    repo = main_repo_root(work)
    if ((work / "verify.toml").exists() or (repo / "verify.toml").exists()) and not args.force:
        print("In-repo verify.toml exists; pass --force to shadow.")
        return 2
    dest = AAS_HOME / "repos" / repo.name / "verify.toml"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists() or args.force:
        dest.write_text('stack = ""\ntest_cmd = []\njunit_xml_globs = []\nmax_skipped_tests = 0\n', encoding="utf-8")
    return 0
