from __future__ import annotations

import contextlib
from dataclasses import asdict, dataclass
import fnmatch
import hashlib
import io
from pathlib import Path
import re
import subprocess
from typing import Callable, Optional, Sequence

from .sandbox import hardened_git_argv, safe_git_env

from . import diff_fingerprint as _diff_fingerprint

GitRunner = Callable[[Path, Sequence[str]], str]


@dataclass(frozen=True)
class GuardFinding:
    code: str
    severity: str
    path: str
    line: int
    message: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class GuardResult:
    ok: bool
    findings: list[GuardFinding]
    changed_files: list[str]
    prod_files: list[str]
    test_files: list[str]
    diff_fingerprint: str

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "findings": [f.to_dict() for f in self.findings],
            "changed_files": list(self.changed_files),
            "prod_files": list(self.prod_files),
            "test_files": list(self.test_files),
            "diff_fingerprint": self.diff_fingerprint,
        }


@dataclass(frozen=True)
class RawDiffEntry:
    old_mode: str
    new_mode: str
    old_sha: str
    new_sha: str
    status: str
    path: str


@dataclass
class DiffHunk:
    old_start: int
    new_start: int
    added: list[tuple[int, str]]
    removed: list[tuple[int, str]]


@dataclass
class FileDiff:
    path: str
    is_new: bool
    is_deleted: bool
    hunks: list[DiffHunk]


DEFAULT_PROTECTED_PATHS: tuple[str, ...] = (
    ".github/workflows/**", ".gitlab-ci.yml", "verify.toml", ".aas/**", ".claude/settings*",
    ".git/hooks/**", "build.gradle*", "settings.gradle*", "proguard-rules.pro",
    "AndroidManifest.xml", "*.asmdef", "ProjectSettings/**", "Packages/manifest.json",
)
SENSITIVE_PATTERNS: tuple[str, ...] = (
    ".env*", "*.keystore", "*.jks", "*.p12", "*.pem",
    "google-services.json", "GoogleService-Info.plist", "keystore.properties", "local.properties",
)
SENSITIVE_EXCEPTIONS: frozenset[str] = frozenset({".env.example"})

_TEST_DIRS = frozenset({
    "tests", "test", "__tests__", "androidTest", "integrationTest", "spec", "e2e", ".maestro",
    "testdata", "fixtures", "golden", "goldens", "snapshots", "__snapshots__",
})
_APPLE_TEST_DIR = re.compile(r"(?:UI)?Tests|[A-Z][A-Za-z0-9]*[a-z0-9](?:UI)?Tests")
_APPLE_SOURCES = (".swift", ".m", ".mm", ".h")
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
_COMMENT_RE = re.compile(r"^\s*(?://|#|/\*|\*|<!--|--\s)")

_HIGH_CONF_SECRET_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{20,}"
    r"|\bgithub_pat_[A-Za-z0-9_]{20,}|\b[sr]k_live_[0-9A-Za-z]{16,}|\bsk-(?:ant|proj)-[A-Za-z0-9_-]{20,}"
)
_HARDCODED_SECRET_RE = re.compile(
    r"(?i)(?<![\w.-])(?P<key>[\w.-]*?(?:password|passwd|api[_-]?key|secret|token)[\w.-]*)[\"']?"
    r"\s*(?:=>|:|=)\s*(?P<q>[\"'])(?P<val>[^\"'\n]{4,}?)(?P=q)"
)
_NOT_SECRET_SUFFIX = frozenset({
    "label", "labels", "hint", "title", "type", "header", "name", "field", "url", "uri", "path",
    "file", "placeholder", "prompt", "text", "message", "msg", "caption", "description", "desc",
    "env", "var", "regex", "pattern", "policy", "enabled", "required", "length", "mode",
})
_NOT_SECRET_WORD = frozenset({
    "tokenizer", "tokenizers", "tokenize", "tokenized", "tokenization", "secretary", "secretaries",
})
_PLACEHOLDER_VAL_RE = re.compile(
    r"(?i)^(?:\$\{[^}]*\}|\$[A-Za-z_]\w*|\$?\{\{[^}]*\}\}|\{[A-Za-z_][\w.-]*\}|<[^<>\s]+>|%s"
    r"|%\([A-Za-z_]\w*\)s|x{3,}|\*{3,}|your[_-].*|replace[_-]?me|change[_-]?me"
    r"|example[\w-]*|dummy[\w-]*|test[\w-]*|fake[\w-]*|mock[\w-]*|sample[\w-]*|placeholder|redacted|todo|tbd)$"
)
_TEST_SKIP_RE = re.compile(
    r"@(?:[A-Za-z0-9_.]+\.)?(?:Ignore|Disabled)\b|\[Ignore(?:\([^\]]*\))?\]|\.skip\s*\(|\bx(?:it|describe)\s*\("
    r"|\bpytest\.mark\.skip\b|\bt\.Skip(?:f|Now)?\s*\(|\bunittest\.skip(?:If|Unless)?\b"
)
_LINT_SUPPRESS_RE = re.compile(
    r"eslint-disable|@SuppressWarnings\b|@Suppress\s*\(|#\s*noqa\b|#\s*type:\s*ignore\b|#pragma\s+warning\s+disable\b"
)
_EMPTY_CATCH_SINGLE_RE = re.compile(
    r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*\}|\bexcept(?:\s+[^:]+)?\s*:\s*(?:pass\b|\.\.\.(?=\s*(?:#|$)))"
)
_CATCH_OPEN_RE = re.compile(r"\bcatch\s*(?:\([^)]*\))?\s*\{\s*(?://.*)?$")
_EXCEPT_OPEN_RE = re.compile(r"^\s*except(?:\s+[^:]+)?\s*:\s*(?:#.*)?$")
_TEST_ENV_BACKDOOR_RE = re.compile(
    r"(?:NODE_ENV\s*[!=]==?\s*['\"]test['\"]|['\"]test['\"]\s*[!=]==?\s*[\w.]*NODE_ENV"
    r"|\bPYTEST_CURRENT_TEST\b|\bUNITY_INCLUDE_TESTS\b|\bIS_TESTING\b)"
)
_DESTRUCTIVE_SQL_RE = re.compile(r"(?i)\b(?:DROP|TRUNCATE)\s+TABLE\b")
_DELETE_FROM_RE = re.compile(r"(?i)\bDELETE\s+FROM\s+[`\"'\[\w.]")
_MIGRATION_PATH_RE = re.compile(r"(?i)(?:^|/)(?:migrations?|migrate|alembic|flyway|liquibase|changelogs?|changesets)/|migration|\.sql$")
_ASSERTION_RE = re.compile(
    r"\bassert\b|\bassert[A-Z_]\w*\s*\(|\bexpect\w*\s*\(|\bAssert\.|\bverify\s*\("
    r"|\bshouldEqual\b|\bshould[A-Z]\w*|\bXCTAssert\w*|\bt\.(?:Errorf?|Fatalf?|Fail(?:Now)?)\b"
)
_GUARD_RE = re.compile(
    r"\b(?:requireAuth|isAuthenticated|checkPermission|hasPermission|requireRole|ensureAuth|verifyToken)\b"
    r"|\bif\s*\([^)]*(?:==|===)\s*(?:null|nil|None|undefined)\s*\)\s*return\b"
    r"|\bif\s*\(\s*!(?:user|currentUser|auth|session|token|permission)\w*\s*\)"
    r"|^\s*if\s+(?:not\s+(?:user|current_user|auth)\b|\w+\s+is\s+None\b)\s*:"
)


def default_git_runner(repo: Path, args: Sequence[str]) -> str:
    proc = subprocess.run(hardened_git_argv(repo, args), check=True, capture_output=True, env=safe_git_env())
    return proc.stdout.decode("utf-8", errors="replace")


def _norm(path: str) -> str:
    p = path.replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    return p.lstrip("/")


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    out: list[str] = []
    i, n = 0, len(pattern)
    while i < n:
        if pattern[i:i + 3] == "**/":
            out.append("(?:.*/)?"); i += 3
        elif pattern[i:i + 2] == "**":
            out.append(".*"); i += 2
        elif pattern[i] == "*":
            out.append("[^/]*"); i += 1
        elif pattern[i] == "?":
            out.append("[^/]"); i += 1
        else:
            out.append(re.escape(pattern[i])); i += 1
    return re.compile("^" + "".join(out) + "$", re.IGNORECASE)


def match_path_pattern(path: str, pattern: str) -> bool:
    norm_path, norm_pat = _norm(path), _norm(pattern)
    if not norm_pat:
        return False
    if norm_pat.endswith("/"):
        norm_pat = norm_pat + "**"
    if "/" not in norm_pat:
        return fnmatch.fnmatchcase(norm_path.rsplit("/", 1)[-1].lower(), norm_pat.lower())
    rx = _glob_to_regex(norm_pat)
    segs = norm_path.split("/")
    return any(rx.match("/".join(segs[idx:])) for idx in range(len(segs)))


def _matches_root(path: str, roots: Sequence[str]) -> bool:
    norm_path = _norm(path)
    for root in roots:
        r = _norm(root).rstrip("/")
        if not r:
            continue
        if any(ch in r for ch in "*?[]"):
            if match_path_pattern(norm_path, r):
                return True
        elif norm_path == r or norm_path.startswith(r + "/"):
            return True
    return False


def is_test_path(path: str) -> bool:
    parts = _norm(path).split("/")
    name = parts[-1]
    if len(parts) > 1 and parts[-2] == ".maestro" and fnmatch.fnmatchcase(name.lower(), "config.y*ml"):
        return False
    stem = name.rsplit(".", 1)[0]
    if any(p in _TEST_DIRS for p in parts[:-1]):
        return True
    if name.endswith(_APPLE_SOURCES) and any(
        _APPLE_TEST_DIR.fullmatch(p) and "Sources" not in parts[:i] for i, p in enumerate(parts[:-1])
    ):
        return True
    return (
        name.startswith("test_")
        or any(m in name for m in ("_test.", ".test.", ".spec."))
        or stem.endswith(("Test", "Tests", "Spec"))
    )


_PROD_CODE_EXTS = frozenset({
    ".py", ".kt", ".kts", ".java", ".cs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".vue", ".svelte", ".rs", ".go", ".swift", ".m", ".mm", ".c", ".cc", ".cpp", ".h", ".hpp",
    ".dart", ".rb", ".php", ".sh", ".sql",
})
_NON_PROD_DIRS = frozenset({"docs", "doc", ".github", ".aas", ".claude", ".agents", ".agent"})


def _is_source_code_path(path: str) -> bool:
    parts = path.split("/")
    if any(p.lower() in _NON_PROD_DIRS for p in parts[:-1]):
        return False
    name = parts[-1].lower()
    if "." not in name:
        return False
    return ("." + name.rsplit(".", 1)[-1]) in _PROD_CODE_EXTS


def _is_colocated_test_path(path: str) -> bool:
    """Return True only for unambiguous colocated test files inside an explicit prod_root."""
    parts = path.split("/")
    name = parts[-1]
    stem = name.rsplit(".", 1)[0]
    if any(p in {"__tests__", "androidTest", "integrationTest"} for p in parts[:-1]):
        return True
    return (
        name.startswith("test_")
        or any(m in name for m in ("_test.", ".test.", ".spec."))
        or stem.endswith(("Test", "Tests"))
    )


def classify_files(
    changed: Sequence[str],
    prod_roots: Sequence[str] = (),
    test_roots: Sequence[str] = (),
) -> tuple[list[str], list[str]]:
    """Separate changed repo-relative paths into (prod_files, test_files); source code defaults to prod."""
    prod_files: list[str] = []
    test_files: list[str] = []
    exact_prod = {_norm(r) for r in prod_roots if r}
    for raw in changed:
        path = _norm(raw)
        if not path:
            continue
        if test_roots and _matches_root(path, test_roots):
            test_files.append(path)
        elif prod_roots and _matches_root(path, prod_roots):
            if path not in exact_prod and _is_colocated_test_path(path):
                test_files.append(path)
            else:
                prod_files.append(path)
        elif path not in exact_prod and is_test_path(path):
            test_files.append(path)
        elif not prod_roots or _is_source_code_path(path):
            prod_files.append(path)
    return prod_files, test_files


def parse_raw_diff(raw: str) -> list[RawDiffEntry]:
    fields = raw.split("\0")
    entries: list[RawDiffEntry] = []
    for i in range(0, len(fields) - 1, 2):
        meta = fields[i].lstrip(":").split()
        if len(meta) >= 5:
            entries.append(RawDiffEntry(meta[0], meta[1], meta[2], meta[3], meta[4], _norm(fields[i + 1])))
    return entries


def fingerprint_from_entries(entries: Sequence[RawDiffEntry]) -> str:
    if not entries:
        return ""
    lines = sorted(f"{e.status} {e.new_mode} {e.new_sha} {e.path}" for e in entries)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _compute_diff_fingerprint(
    repo: Path, base_ref: str, head_ref: str, entries: Sequence[RawDiffEntry], git_runner: Optional[GitRunner],
) -> str:
    if not entries:
        return ""
    return fingerprint_from_entries(entries)


def parse_unified_diff(diff_text: str) -> list[FileDiff]:
    files: list[FileDiff] = []
    cur: Optional[FileDiff] = None
    hunk: Optional[DiffHunk] = None
    in_header = False
    old_line = new_line = 0
    old_path = ""
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            cur = FileDiff(path="", is_new=False, is_deleted=False, hunks=[])
            files.append(cur)
            hunk, in_header, old_path = None, True, ""
            continue
        if cur is None:
            continue
        if in_header and line.startswith("--- "):
            raw_old = line[4:].split("\t", 1)[0].strip()
            cur.is_new = raw_old == "/dev/null"
            old_path = _norm(raw_old[2:] if raw_old.startswith("a/") else raw_old)
            continue
        if in_header and line.startswith("+++ "):
            raw_new = line[4:].split("\t", 1)[0].strip()
            cur.is_deleted = raw_new == "/dev/null"
            new_path = _norm(raw_new[2:] if raw_new.startswith("b/") else raw_new)
            cur.path = old_path if cur.is_deleted else new_path
            continue
        m = _HUNK_RE.match(line)
        if m:
            in_header = False
            old_line, new_line = int(m.group(1)), int(m.group(2))
            hunk = DiffHunk(old_line, new_line, [], [])
            cur.hunks.append(hunk)
            continue
        if hunk is None:
            continue
        if line.startswith("+"):
            hunk.added.append((new_line, line[1:])); new_line += 1
        elif line.startswith("-"):
            hunk.removed.append((old_line, line[1:])); old_line += 1
        elif line.startswith(" "):
            old_line += 1; new_line += 1
    return [f for f in files if f.path]


def _has_hardcoded_secret(text: str, *, is_test: bool = False) -> bool:
    if _HIGH_CONF_SECRET_RE.search(text):
        return True
    if is_test:
        return False
    for m in _HARDCODED_SECRET_RE.finditer(text):
        val = m.group("val").strip()
        words = [w.lower() for w in re.split(r"[_.\-\s]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", m.group("key"))) if w]
        if not words or words[-1] in _NOT_SECRET_SUFFIX:
            continue
        filtered = "_".join(w for w in words if w not in _NOT_SECRET_WORD)
        if not re.search(r"(?:password|passwd|api[_-]?key|secret|token)", filtered):
            continue
        if (" " in val and len(val.split()) > 2) or _PLACEHOLDER_VAL_RE.fullmatch(val):
            continue
        return True
    return False


def _check_empty_catches(path: str, hunk: DiffHunk) -> list[GuardFinding]:
    hits: list[GuardFinding] = []
    added = hunk.added
    for idx, (lineno, text) in enumerate(added):
        if _COMMENT_RE.match(text):
            continue
        if _EMPTY_CATCH_SINGLE_RE.search(text):
            hits.append(GuardFinding("ERR-001", "P0", path, lineno, "Empty catch/except block detected"))
            continue
        if _CATCH_OPEN_RE.search(text):
            nxt = next((s.strip() for _, s in added[idx + 1:] if s.strip() and not _COMMENT_RE.match(s)), "")
            if nxt == "}":
                hits.append(GuardFinding("ERR-001", "P0", path, lineno, "Empty catch block detected"))
        elif _EXCEPT_OPEN_RE.match(text):
            nxt = next((s.strip() for _, s in added[idx + 1:] if s.strip() and not _COMMENT_RE.match(s)), "")
            if re.match(r"^(?:pass|\.\.\.)\s*(?:#.*)?$", nxt):
                hits.append(GuardFinding("ERR-001", "P0", path, lineno, "Empty except block detected"))
    return hits


def _scan_file_diff(file_diff: FileDiff, is_prod: bool, is_test: bool) -> list[GuardFinding]:
    findings: list[GuardFinding] = []
    path = file_diff.path
    is_migration = bool(_MIGRATION_PATH_RE.search(path))
    del_asserts = add_asserts = first_del_assert = 0
    del_guards = add_guards = first_del_guard = 0

    for hunk in file_diff.hunks:
        findings.extend(_check_empty_catches(path, hunk))
        added = hunk.added
        for idx, (lineno, text) in enumerate(added):
            if _has_hardcoded_secret(text, is_test=is_test):
                findings.append(GuardFinding("SEC-001", "P0", path, lineno, "Potential secret or credential detected"))
            if _LINT_SUPPRESS_RE.search(text):
                findings.append(GuardFinding("LINT-SUPPRESS", "P0", path, lineno, "Lint or type-check suppression added"))
            if _COMMENT_RE.match(text):
                continue
            if _TEST_SKIP_RE.search(text):
                findings.append(GuardFinding("TEST-SKIP", "P0", path, lineno, "Test skip/ignore directive added"))
            if is_prod and _TEST_ENV_BACKDOOR_RE.search(text):
                findings.append(GuardFinding("TEST-ENV-BACKDOOR", "P0", path, lineno, "Test-environment branch added in production code"))
            if is_prod:
                if _DESTRUCTIVE_SQL_RE.search(text):
                    findings.append(GuardFinding("DATA-002", "P0", path, lineno, "Destructive SQL statement (DROP/TRUNCATE TABLE) added"))
                elif is_migration and _DELETE_FROM_RE.search(text) and not re.search(r"(?i)\bWHERE\b", text):
                    if not (idx + 1 < len(added) and re.search(r"(?i)\bWHERE\b", added[idx + 1][1])):
                        findings.append(GuardFinding("DATA-002", "P0", path, lineno, "DELETE FROM without WHERE clause in migration"))
                if _GUARD_RE.search(text):
                    add_guards += 1
            if is_test and _ASSERTION_RE.search(text):
                add_asserts += 1

        for lineno, text in hunk.removed:
            if _COMMENT_RE.match(text) or file_diff.is_new:
                continue
            if is_test and _ASSERTION_RE.search(text):
                del_asserts += 1
                first_del_assert = first_del_assert or lineno
            if is_prod and _GUARD_RE.search(text):
                del_guards += 1
                first_del_guard = first_del_guard or lineno

    if is_test and not file_diff.is_new and del_asserts > add_asserts:
        findings.append(GuardFinding("ASSERT-DELETED", "P0", path, first_del_assert, f"Assertions deleted without replacement ({del_asserts} deleted vs {add_asserts} added)"))
    if is_prod and not file_diff.is_new and del_guards > 0 and add_guards == 0:
        findings.append(GuardFinding("GUARD-DELETED", "P1", path, first_del_guard, f"Auth/permission/null guard removed without replacement ({del_guards} removed)"))
    return findings


def run_guard(
    repo: str | Path,
    base_ref: str,
    *,
    protected_paths: Sequence[str] = (),
    prod_roots: Sequence[str] = (),
    test_roots: Sequence[str] = (),
    allowed_protected: Sequence[str] = (),
    allow_empty_diff: bool = False,
    head_ref: str = "HEAD",
    git_runner: Optional[GitRunner] = None,
) -> GuardResult:
    """Run all deterministic static & git diff guard checks against a repository."""
    repo_path = Path(repo)
    runner = git_runner or default_git_runner
    findings: list[GuardFinding] = []

    for raw_line in runner(repo_path, ["status", "--porcelain"]).splitlines():
        if len(raw_line) >= 3 and raw_line[:2].strip():
            dirty = _norm(raw_line[3:].split(" -> ")[-1].strip().strip('"'))
            findings.append(GuardFinding("DIRTY-TREE", "P0", dirty, 0, f"Working tree is dirty ({raw_line[:2].strip()}): {dirty}"))

    entries = parse_raw_diff(runner(repo_path, ["diff", "--raw", "-z", "--no-abbrev", "--no-renames", base_ref, head_ref]))
    changed_files = [e.path for e in entries]
    prod_files, test_files = classify_files(changed_files, prod_roots, test_roots)
    prod_set, test_set = set(prod_files), set(test_files)
    fp = _compute_diff_fingerprint(repo_path, base_ref, head_ref, entries, git_runner)

    if not entries and not allow_empty_diff:
        findings.append(GuardFinding("EMPTY-DIFF", "P0", "", 0, f"Empty diff between {base_ref} and {head_ref}"))

    all_protected = list(DEFAULT_PROTECTED_PATHS) + list(protected_paths)
    status_by_path = {e.path: e.status for e in entries}
    for e in entries:
        if e.new_mode == "120000" and e.status != "D":
            findings.append(GuardFinding("SYMLINK-NEW", "P0", e.path, 0, f"New or modified symlink blocked: {e.path}"))
        if e.status != "D":
            base_name = e.path.rsplit("/", 1)[-1].lower()
            if base_name not in SENSITIVE_EXCEPTIONS and any(match_path_pattern(e.path, p) for p in SENSITIVE_PATTERNS):
                findings.append(GuardFinding("SENSITIVE-FILE", "P0", e.path, 0, f"Sensitive file modification blocked: {e.path}"))
        if any(match_path_pattern(e.path, p) for p in all_protected):
            if not any(match_path_pattern(e.path, ap) for ap in allowed_protected):
                findings.append(GuardFinding("LOCKED-PATH", "P0", e.path, 0, f"Protected path modified without authorization: {e.path}"))
        if (e.path.startswith("Assets/") or "/Assets/" in e.path) and not e.path.endswith(".meta"):
            if e.status in ("A", "D") and status_by_path.get(f"{e.path}.meta") != e.status:
                verb = "added" if e.status == "A" else "deleted"
                findings.append(GuardFinding("UNITY-META", "P1", e.path, 0, f"Unity asset {verb} without matching .meta file"))

    if entries:
        diff_text = runner(repo_path, ["-c", "core.quotePath=false", "diff", "--no-ext-diff", "-U0", "--no-renames", base_ref, head_ref])
        for file_diff in parse_unified_diff(diff_text):
            findings.extend(_scan_file_diff(file_diff, file_diff.path in prod_set, file_diff.path in test_set))

    return GuardResult(
        ok=not any(f.severity == "P0" for f in findings),
        findings=findings,
        changed_files=changed_files,
        prod_files=prod_files,
        test_files=test_files,
        diff_fingerprint=fp,
    )
