"""Configuration and specification loading for AAS (pure stdlib)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import subprocess
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from .sandbox import hardened_git_argv, safe_git_env

VALID_STACKS = frozenset({"auto", "android", "unity", "web", "python", "rust"})
VALID_LAND_MODES = frozenset({"pr", "merge"})

_HIGH_RISK_RE = re.compile(
    r"\b(?:auth(?:enticat\w*|oriz\w*|n|z)?|security|payments?|money|migrations?|schemas?|finos|live)\b",
    re.IGNORECASE,
)
_EXPLICIT_AC_RE = re.compile(
    r"^\s*(?:[-*+]\s*(?:\[[ xX]\]\s*)?|\d+[.)]\s*|#{1,6}\s*)?"
    r"(?:\*{1,2})?AC[-\s]?(\d+)(?:\*{1,2})?\s*[:\-–—]\s*(.+?)\s*$",
    re.IGNORECASE,
)
_AC_HEADING_RE = re.compile(r"^\s*#{1,6}\s*(?:acceptance\s+criteria|acs?)\b", re.IGNORECASE)
_HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.+?)\s*$")
_BULLET_RE = re.compile(r"^\s*(?:[-*+]\s*(?:\[[ xX]\]\s*)?|\d+[.)]\s+)(.+?)\s*$")
_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}


@dataclass
class RepoConfig:
    """Repository verification, sandbox, and landing configuration."""

    stack: str = "auto"
    build_cmd: list[str] = field(default_factory=list)
    test_cmd: list[str] = field(default_factory=list)
    targeted_test_cmd: str = ""
    junit_xml_globs: list[str] = field(default_factory=list)
    prod_roots: list[str] = field(default_factory=lambda: ["src/", "app/src/main/", "Assets/"])
    test_roots: list[str] = field(default_factory=lambda: ["tests/", "test/", "app/src/test/", "Assets/Tests/"])
    protected_paths: list[str] = field(
        default_factory=lambda: [".github/", "verify.toml", "keystore.properties", "local.properties", "google-services.json"]
    )
    extra_protected_paths: list[str] = field(default_factory=list)
    allowed_protected: list[str] = field(default_factory=list)
    cow_dirs: list[str] = field(default_factory=lambda: ["Library", ".gradle", "node_modules", "Pods"])
    land_mode: str = "pr"
    finos_mode: bool = False
    no_auto_merge: bool = False
    web_search_ok: bool = False
    providers: list[str] = field(default_factory=lambda: ["claude", "grok"])
    author_provider: str = "claude"
    max_rounds: int = 3
    max_turns_per_round: int = 40
    max_budget_usd: float = 4.0
    round_timeout_sec: int = 720
    reviewer_timeout_sec: int = 480
    heavy_build: bool = False
    android_target_sdk_floor: int = 35
    cooldown_sec: int = 0
    author_offline: bool = False
    oracle_offline: bool = True
    reviewer_fallback: bool = False
    reviewer_retry_malformed: bool = False
    max_skipped_tests: int | None = 0
    require_visual_evidence: bool = True

    def __post_init__(self) -> None:
        self.stack = self.stack.strip().lower() or "auto"
        if self.stack not in VALID_STACKS:
            raise ValueError(f"Unsupported stack: {self.stack!r}")
        self.land_mode = self.land_mode.strip().lower() or "pr"
        if self.land_mode not in VALID_LAND_MODES:
            raise ValueError(f"Unsupported land_mode: {self.land_mode!r}")
        if self.finos_mode or self.no_auto_merge:
            self.land_mode = "pr"


@dataclass
class SpecDoc:
    """Parsed specification document with SHA-256 integrity hash and ACs."""

    path: Path
    raw_text: str
    sha256: str
    title: str
    acs: list[tuple[str, str]]
    high_risk: bool


def _iter_outside_quotes(text: str):
    """Yield (index, char) for characters outside single- or double-quoted strings."""
    quote: str | None = None
    escaped = False
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
        elif quote == '"' and ch == "\\":
            escaped = True
        elif quote is not None:
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        else:
            yield idx, ch


def _strip_comment(line: str) -> str:
    for idx, ch in _iter_outside_quotes(line):
        if ch == "#":
            return line[:idx]
    return line


def _parse_value(raw: str) -> Any:
    val = raw.strip()
    if not val:
        raise ValueError("Empty TOML value")
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), "\\" + m.group(1)), val[1:-1])
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        return val[1:-1]
    if val[0] == "[" and val[-1] == "]":
        inner = val[1:-1].strip()
        if not inner:
            return []
        cuts = [-1]
        depth = 0
        for idx, ch in _iter_outside_quotes(inner):
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
            elif ch == "," and depth == 0:
                cuts.append(idx)
        cuts.append(len(inner))
        return [_parse_value(inner[a + 1 : b]) for a, b in zip(cuts, cuts[1:]) if inner[a + 1 : b].strip()]
    if val in ("true", "false"):
        return val == "true"
    num = val.replace("_", "")
    if re.fullmatch(r"[+-]?\d+", num):
        return int(num)
    if re.fullmatch(r"[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|[+-]?\d+[eE][+-]?\d+", num):
        return float(num)
    raise ValueError(f"Unsupported TOML value: {val!r}")


def parse_toml(text: str) -> dict[str, Any]:
    """Parse flat or sectioned TOML into a flattened dict (Python 3.9+ stdlib)."""
    result: dict[str, Any] = {}
    lines = text.splitlines()
    idx = 0
    while idx < len(lines):
        cleaned = _strip_comment(lines[idx]).strip()
        idx += 1
        if not cleaned or (cleaned.startswith("[") and cleaned.endswith("]")):
            continue
        if "=" not in cleaned:
            raise ValueError(f"Invalid TOML line {idx}: {cleaned!r}")
        key_part, val_buf = (p.strip() for p in cleaned.split("=", 1))
        key = key_part.strip('"').strip("'")
        depth = sum(1 if c == "[" else -1 if c == "]" else 0 for _, c in _iter_outside_quotes(val_buf))
        while depth > 0 and idx < len(lines):
            nxt = _strip_comment(lines[idx]).strip()
            idx += 1
            if nxt:
                val_buf = f"{val_buf} {nxt}"
                depth += sum(1 if c == "[" else -1 if c == "]" else 0 for _, c in _iter_outside_quotes(nxt))
        if depth != 0:
            raise ValueError(f"Unclosed array for key {key!r}")
        result[key] = _parse_value(val_buf)
    return result


def load_config(path: str | Path | None = None) -> RepoConfig:
    """Load RepoConfig from a TOML file; return defaults if path is None or missing."""
    if path is None or not Path(path).exists():
        return RepoConfig()
    raw = parse_toml(Path(path).read_text(encoding="utf-8"))
    valid = {f.name for f in fields(RepoConfig)}
    kwargs = {k: v for k, v in raw.items() if k in valid}
    if "max_budget_usd" in kwargs and isinstance(kwargs["max_budget_usd"], int) and not isinstance(kwargs["max_budget_usd"], bool):
        kwargs["max_budget_usd"] = float(kwargs["max_budget_usd"])
    return RepoConfig(**kwargs)


def _has_npm_test_script(package_json: Path) -> bool:
    try:
        data = json.loads(package_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    script = ((data.get("scripts") or {}).get("test") or "").strip() if isinstance(data, dict) else ""
    return bool(script) and "no test specified" not in script.lower()


def detect_repo_config(repo: str | Path) -> RepoConfig:
    """Zero-config stack auto-detection from a repository directory (read-only)."""
    repo_path = Path(repo)
    repo_str = str(repo_path).lower()
    if (repo_path / "Assets").is_dir() and (repo_path / "ProjectSettings").is_dir():
        return RepoConfig(
            stack="unity",
            prod_roots=["Assets/"],
            test_roots=["Assets/Tests/", "Assets/Editor/Tests/"],
            cow_dirs=["Library", ".claude/settings.local.json"],
            junit_xml_globs=["test-results/*.xml"],
            heavy_build=True,
            reviewer_retry_malformed=True,
            reviewer_fallback=True,
        )
    if (repo_path / "gradlew").is_file() or any(repo_path.glob("*/gradlew")):
        cow_dirs = [".gradle", "local.properties", ".claude/settings.local.json"]
        if (repo_path / "CarConnect" / "gradlew").is_file():
            cow_dirs.extend([
                "CarConnect/local.properties", "CarConnect/.gradle", "CarConnect/app/libs",
            ])
        if (repo_path / "gradlew").is_file():
            test_cmd = ["./gradlew", "testDebugUnitTest", "--rerun", "--no-daemon"]
        elif (repo_path / "CarConnect" / "gradlew").is_file():
            test_cmd = ["./CarConnect/gradlew", "-p", "CarConnect", "testDebugUnitTest", "--no-daemon"]
        else:
            nested = sorted(repo_path.glob("*/gradlew"))
            sub = nested[0].parent.name
            test_cmd = [f"./{sub}/gradlew", "-p", sub, "testDebugUnitTest", "--no-daemon"]
        android_prod = ["app/src/main/", "core/", "feature/", "data/", "domain/", "ui/", "lib/", "shared/src/", "CarConnect/app/src/main/"]
        android_test = ["app/src/test/", "src/test/", "CarConnect/app/src/test/"]
        for ng in sorted(repo_path.glob("*/gradlew")):
            sub = ng.parent.name
            for p_root in (f"{sub}/app/src/main/", f"{sub}/src/main/"):
                if p_root not in android_prod:
                    android_prod.append(p_root)
            for t_root in (f"{sub}/app/src/test/", f"{sub}/src/test/"):
                if t_root not in android_test:
                    android_test.append(t_root)
        return RepoConfig(
            stack="android",
            prod_roots=android_prod,
            test_roots=android_test,
            cow_dirs=cow_dirs,
            test_cmd=test_cmd,
            junit_xml_globs=["**/build/test-results/**/*.xml"],
            heavy_build=True,
            reviewer_retry_malformed=True,
            reviewer_fallback=True,
        )
    pkg_json = repo_path / "package.json"
    finos = any(part.lower() == "finos" for part in repo_path.parts) or "finos" in repo_path.name.lower()
    if pkg_json.is_file() or finos:
        return RepoConfig(
            stack="web",
            prod_roots=["src/", "app/"],
            test_roots=["tests/", "__tests__/"],
            cow_dirs=["node_modules", ".claude/settings.local.json"],
            test_cmd=["npm", "test"] if _has_npm_test_script(pkg_json) else [],
            junit_xml_globs=[],
            finos_mode=finos,
            cooldown_sec=15 if finos else 0,
            reviewer_retry_malformed=True,
            reviewer_fallback=True,
        )
    if (repo_path / "Cargo.toml").is_file():
        return RepoConfig(
            stack="rust",
            prod_roots=["src/"],
            test_roots=["tests/"],
            cow_dirs=["target", ".claude/settings.local.json"],
            test_cmd=["cargo", "test"],
            reviewer_retry_malformed=True,
            reviewer_fallback=True,
        )
    if any((repo_path / marker).is_file() for marker in ("pyproject.toml", "setup.py", "requirements.txt")):
        return RepoConfig(
            stack="python",
            prod_roots=["src/", "app/"],
            test_roots=["tests/", "test/"],
            cow_dirs=[".venv", ".claude/settings.local.json"],
            reviewer_retry_malformed=True,
            reviewer_fallback=True,
        )
    return RepoConfig(reviewer_retry_malformed=True, reviewer_fallback=True)


def _main_repo_path(repo_path: Path) -> Path | None:
    """If repo_path is a git worktree, return the parent main repository directory path."""
    dot_git = Path(repo_path) / ".git"
    if not dot_git.is_file():
        return None
    try:
        first = dot_git.read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()
    except (OSError, IndexError):
        return None
    if not first.lower().startswith("gitdir:"):
        return None
    raw_dir = first.split(":", 1)[1].strip()
    gitdir = Path(raw_dir) if Path(raw_dir).is_absolute() else (Path(repo_path) / raw_dir).resolve()
    # Standard worktree layout: <main_repo>/.git/worktrees/<slot>
    if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
        return gitdir.parent.parent.parent
    return None


def _main_repo_name(repo_path: Path) -> str | None:
    """If repo_path is a git worktree, return the parent main repository directory name."""
    parent = _main_repo_path(repo_path)
    return parent.name if parent is not None else None


def _is_in_repo_config_trusted(repo_path: Path, base_ref: str | None = None) -> bool:
    """Only trust <repo>/verify.toml if it matches immutable base_ref (or is tracked & unmodified)."""
    if not (repo_path / ".git").exists():
        return True
    in_repo = repo_path / "verify.toml"
    if not in_repo.is_file():
        return False
    env = safe_git_env()
    if base_ref:
        res = subprocess.run(
            hardened_git_argv(repo_path, ["show", f"{base_ref}:verify.toml"]),
            capture_output=True, timeout=15, check=False, env=env,
        )
        if res.returncode != 0:
            return False
        try:
            return res.stdout == in_repo.read_bytes()
        except OSError:
            return False
    tracked = subprocess.run(
        hardened_git_argv(repo_path, ["ls-files", "--error-unmatch", "--", "verify.toml"]),
        capture_output=True, timeout=15, check=False, env=env,
    )
    if tracked.returncode != 0:
        return False
    dirty_wt = subprocess.run(
        hardened_git_argv(repo_path, ["diff", "--quiet", "--", "verify.toml"]),
        capture_output=True, timeout=15, check=False, env=env,
    )
    dirty_idx = subprocess.run(
        hardened_git_argv(repo_path, ["diff", "--cached", "--quiet", "--", "verify.toml"]),
        capture_output=True, timeout=15, check=False, env=env,
    )
    return dirty_wt.returncode == 0 and dirty_idx.returncode == 0


def resolve_repo_config(
    repo: str | Path,
    *,
    config_path: str | Path | None = None,
    core_dir: str | Path | None = None,
    base_ref: str | None = None,
) -> RepoConfig:
    """Resolve RepoConfig: explicit path > ~/.aas/repos/<main_repo>/verify.toml > base-trusted <repo>/verify.toml > auto-detect."""
    if config_path is not None and Path(config_path).is_file():
        return load_config(config_path)
    repo_path = Path(repo)
    try:
        repo_name = repo_path.resolve().name
    except OSError:
        repo_name = repo_path.name
    core_root = Path(core_dir) if core_dir is not None else Path(os.environ.get("AAS_HOME") or (Path.home() / ".aas"))
    candidates: list[str] = []
    parent_name = _main_repo_name(repo_path)
    if parent_name:
        candidates.append(parent_name)
    if repo_name and repo_name not in candidates:
        candidates.append(repo_name)
    for name in candidates:
        external_cfg = core_root / "repos" / name / "verify.toml"
        if external_cfg.is_file():
            return load_config(external_cfg)
    in_repo_cfg = repo_path / "verify.toml"
    if in_repo_cfg.is_file() and _is_in_repo_config_trusted(repo_path, base_ref=base_ref):
        return load_config(in_repo_cfg)
    return detect_repo_config(repo_path)


def load_spec(path: str | Path) -> SpecDoc:
    """Load a spec file, extract acceptance criteria, SHA-256 hash, and risk flag."""
    spec_path = Path(path)
    raw_bytes = spec_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    raw_text = raw_bytes.decode("utf-8")
    lines = raw_text.splitlines()
    title = next((m.group(1).strip() for ln in lines if (m := _HEADING_RE.match(ln))), "")
    title = title or next((ln.strip() for ln in lines if ln.strip()), spec_path.stem)

    acs = [(f"AC-{int(m.group(1))}", m.group(2).strip()) for ln in lines if (m := _EXPLICIT_AC_RE.match(ln))]
    if not acs:
        in_section = False
        for ln in lines:
            if _AC_HEADING_RE.match(ln):
                in_section = True
            elif in_section and _HEADING_RE.match(ln):
                break
            elif in_section and (bm := _BULLET_RE.match(ln)):
                acs.append((f"AC-{len(acs) + 1}", bm.group(1).strip()))
    if not acs:
        body = next((ln.strip() for ln in lines if ln.strip() and not _HEADING_RE.match(ln)), title)
        acs = [("AC-1", body)]

    return SpecDoc(
        path=spec_path,
        raw_text=raw_text,
        sha256=sha256,
        title=title,
        acs=acs,
        high_risk=bool(_HIGH_RISK_RE.search(raw_text)),
    )


def verify_spec_hash(path: str | Path, expected_sha256: str) -> bool:
    """Verify a spec file's exact UTF-8 bytes match expected_sha256."""
    try:
        actual = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return False
    return hmac.compare_digest(actual, expected_sha256.strip().lower())
