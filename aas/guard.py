from __future__ import annotations

import fnmatch, json, plistlib, re, xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from ._util import run_git
from .config import RepoConfig

_ZERO_SHA = "0" * 40
_IGNORE_DIRS = {"fixtures", "snapshots", "__snapshots__"}
_TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "androidtest", "commontest"}
_TEST_NAME_RE = re.compile(r"(^test_|\.(test|spec)\.|_test\.(go|py|rs|ts|js)$|Tests?\.(kt|java|cs|py|ts|tsx|js|jsx)$)")
_NESTED_TEST_RE = re.compile(r"(^|/)src/(test|androidTest|commonTest)/")
_DEFAULT_PROTECTED = (
    "jest.config.*", "vitest.config.*", "playwright.config.*", "pytest.ini",
    "Makefile", "build.gradle*", "libs.versions.toml",
)
_UI_EXTS = {".tsx", ".jsx", ".vue", ".svelte", ".css", ".scss", ".html", ".prefab", ".unity"}
_SEC_RE = re.compile(
    r"(AKIA[0-9A-Z]{16}|sk-(?:ant-|proj-)?[A-Za-z0-9_-]{24,}|ghp_[A-Za-z0-9]{36}"
    r"|github_pat_[A-Za-z0-9_]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\b\d{8,10}:[A-Za-z0-9_-]{35}\b)"
)
_TEST_SKIP_RE = re.compile(
    r"(\.(?:skip|only|todo|fixme)\s*\(|(?<!\.)\b(?:fit|fdescribe|xit|xdescribe|xtest)\s*\("
    r"|pytest\.skip\s*\(|skipTest\s*\(|pytest\.mark\.xfail|unittest\.expectedFailure"
    r"|\{\s*skip\s*:\s*true\b|\[Ignore\b|Assert\.Ignore\s*\(|@(?:Ignore|Disabled)\b)"
)
_TAUTOLOGY_RE = re.compile(
    r"(\bassert\s+True\b|expect\(\s*true\s*\)\.toBe\(\s*true\s*\)"
    r"|assertTrue\(\s*true\s*\)|Assert\.IsTrue\(\s*true\s*\))"
)
_EMPTY_CATCH_RE = re.compile(r"(except[^:]*:\s*pass\b|catch\s*(\([^)]*\))?\s*\{\s*\})")
_LINT_SUPPRESS_RE = re.compile(r"(#\s*(?:noqa|type:\s*ignore)|eslint-disable|@Suppress(?:Warnings)?\()")
_CODE_EXTS = {".py", ".kt", ".java", ".cs", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".go", ".rs", ".swift"}


def _fnm(p: str, pat: str) -> bool:
    return fnmatch.fnmatch(p, pat) or ("**/" in pat and fnmatch.fnmatch(p, pat.replace("**/", "")))


def match_path_pattern(path: str, pattern: str) -> bool:
    p, anchored, pat = path.lstrip("/"), "/" in pattern, pattern.lstrip("/")
    if pat.endswith("/"):
        pat = pat.rstrip("/")
        return p == pat or p.startswith(pat + "/") or _fnm(p, pat + "/**")
    if not anchored:
        return fnmatch.fnmatch(Path(p).name, pat) or _fnm(p, pat)
    return _fnm(p, pat) or (not pat.endswith("*") and _fnm(p, pat + "/**"))


def _matches_root(path: str, root: str) -> bool:
    r = root.strip("/")
    return bool(r) and (_fnm(path, r) or _fnm(path, r + "/*") or _fnm(path, r + "/**"))


def _has_ignored_dir(path: str) -> bool:
    return any(part.lower() in _IGNORE_DIRS for part in Path(path).parts[:-1])


def _is_test_path(path: str, cfg: RepoConfig) -> bool:
    if _has_ignored_dir(path):
        return False
    if any(_matches_root(path, r) for r in cfg.test_roots) or _NESTED_TEST_RE.search(path):
        return True
    parts = [p.lower() for p in Path(path).parts[:-1]]
    return any(p in _TEST_DIRS for p in parts) or bool(_TEST_NAME_RE.search(Path(path).name))


def _is_prod_path(path: str, cfg: RepoConfig) -> bool:
    if _has_ignored_dir(path) or _is_test_path(path, cfg):
        return False
    return any(_matches_root(path, r) for r in cfg.prod_roots) if cfg.prod_roots else Path(path).suffix.lower() in _CODE_EXTS


def _is_ui_path(path: str, cfg: RepoConfig) -> bool:
    if cfg.ui_globs:
        return any(match_path_pattern(path, g) for g in cfg.ui_globs)
    p = Path(path)
    return p.suffix.lower() in _UI_EXTS or (p.suffix.lower() == ".xml" and "res/layout" in path)


def _parse_raw_diff(raw: bytes) -> list[dict[str, str]]:
    tokens, entries, i = raw.split(b"\x00"), [], 0
    while i + 1 < len(tokens):
        meta = tokens[i].decode("utf-8", errors="replace").lstrip(":")
        path = tokens[i + 1].decode("utf-8", errors="replace")
        i += 2
        parts = meta.split()
        if len(parts) >= 5 and path:
            entries.append({
                "old_mode": parts[0], "new_mode": parts[1], "old_sha": parts[2],
                "new_sha": parts[3], "status": parts[4][0], "path": path,
            })
    return entries


def _added_lines_by_file(diff_bytes: bytes) -> dict[str, list[tuple[int, str]]]:
    by_file: dict[str, list[tuple[int, str]]] = {}
    cur, lineno, in_hunk = "", 0, False
    for raw_ln in diff_bytes.split(b"\n"):
        line = raw_ln.decode("utf-8", errors="replace").rstrip("\r")
        if line.startswith("diff --git "):
            cur, in_hunk = "", False
        elif not in_hunk and line.startswith("+++ "):
            target = line[4:].rstrip("\t")
            cur = target[2:] if target.startswith("b/") else ""
            if cur:
                by_file.setdefault(cur, [])
        elif line.startswith("@@ "):
            m = re.search(r"\+(\d+)", line)
            lineno, in_hunk = (int(m.group(1)) if m else 0), True
        elif in_hunk and cur:
            if line.startswith("+"):
                by_file[cur].append((lineno, line[1:]))
                lineno += 1
            elif line.startswith(" "):
                lineno += 1
    return by_file


def _check_package_json(repo: Path, entry: dict[str, str], findings: list[dict[str, Any]]) -> None:
    if entry["status"] == "D":
        return
    def _scripts(sha: str) -> dict[str, Any] | None:
        if sha == _ZERO_SHA:
            return {}
        blob = run_git(repo, ["cat-file", "blob", sha], text=False)
        if blob.returncode != 0:
            return None
        try:
            obj = json.loads(blob.stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return obj.get("scripts", {}) if isinstance(obj, dict) else None

    old_s, new_s = _scripts(entry["old_sha"]), _scripts(entry["new_sha"])
    if new_s is None or not isinstance(new_s, dict):
        findings.append({"id": "PKG-TEST", "severity": "P0", "file": entry["path"], "msg": "Malformed package.json"})
        return
    old_s = old_s if isinstance(old_s, dict) else {}
    for k in set(old_s) | set(new_s):
        if re.search(r"(^|[:_-])(test|e2e|pretest|posttest)(?=$|[:_-])", k, re.I) and old_s.get(k) != new_s.get(k):
            findings.append({"id": "PKG-TEST", "severity": "P0", "file": entry["path"], "msg": f"Test script altered: {k}"})


def _check_mobile_manifest(repo: Path, head_sha: str, entry: dict[str, str], findings: list[dict[str, Any]]) -> None:
    if entry["status"] == "D":
        return
    path, name = entry["path"], Path(entry["path"]).name
    if name not in ("AndroidManifest.xml", "Info.plist"):
        return
    blob = run_git(repo, ["cat-file", "blob", f"{head_sha}:{path}"], text=False)
    if blob.returncode != 0:
        return
    if name == "AndroidManifest.xml":
        try:
            root = ET.fromstring(blob.stdout)
        except ET.ParseError:
            return
        for elem in root.iter():
            for k, v in elem.attrib.items():
                if k.endswith("usesCleartextTraffic") and v.lower() == "true":
                    findings.append({"id": "MOB-CLEARTEXT", "severity": "P0", "file": path, "msg": "usesCleartextTraffic=true"})
    else:
        try:
            data = plistlib.loads(blob.stdout)
        except Exception:
            return
        ats = data.get("NSAppTransportSecurity", {}) if isinstance(data, dict) else {}
        if isinstance(ats, dict):
            for key in ("NSAllowsArbitraryLoads", "NSAllowsArbitraryLoadsInWebContent"):
                if ats.get(key) is True:
                    findings.append({"id": "MOB-ATS", "severity": "P0", "file": path, "msg": f"{key}=true"})


def _unity_ignored(path: str) -> bool:
    return any(part.startswith(".") or part.endswith("~") or part.endswith(".tmp") for part in Path(path).parts)


def _has_assets_seg(path: str) -> bool:
    parts = Path(path).parts
    return "Assets" in parts and parts.index("Assets") < len(parts) - 1


def _check_unity_meta(repo: Path, head_sha: str, cfg: RepoConfig, entries: list[dict[str, str]], findings: list[dict[str, Any]]) -> None:
    if cfg.stack not in ("", "unity"):
        return
    relevant = [e["path"] for e in entries if _has_assets_seg(e["path"]) and not _unity_ignored(e["path"])]
    if not relevant:
        return
    ls = run_git(repo, ["ls-tree", "-r", "--name-only", "-z", head_sha], text=False)
    head_files = {p.decode("utf-8", errors="replace") for p in ls.stdout.split(b"\x00") if p}
    if cfg.stack == "" and not any(f.endswith(".meta") for f in head_files):
        return
    head_dirs: set[str] = set()
    for f in head_files:
        cur = Path(f).parent
        while str(cur) not in ("", "."):
            head_dirs.add(cur.as_posix())
            cur = cur.parent
    checked: set[str] = set()
    for p in relevant:
        if p.endswith(".meta"):
            target = p[:-5]
            if (p in head_files) != (target in (head_files | head_dirs)):
                findings.append({"id": "UNITY-META", "severity": "P0", "file": p, "msg": f"Orphan or missing target {target}"})
        elif (p in head_files) != ((p + ".meta") in head_files):
            findings.append({"id": "UNITY-META", "severity": "P0", "file": p, "msg": f"Missing or orphan {p}.meta"})
        cur = Path(p).parent
        while str(cur) not in ("", ".") and _has_assets_seg(cur.as_posix()):
            d = cur.as_posix()
            if d not in checked and not _unity_ignored(d):
                checked.add(d)
                if (d in head_dirs) != ((d + ".meta") in head_files):
                    findings.append({"id": "UNITY-META", "severity": "P0", "file": d, "msg": f"Folder .meta mismatch: {d}.meta"})
            cur = cur.parent


def _run_custom_rules(cfg: RepoConfig, added: dict[str, list[tuple[int, str]]], findings: list[dict[str, Any]]) -> None:
    for rule in cfg.custom_rules:
        rid, sev = str(rule.get("id", "CUSTOM")), str(rule.get("severity", "P1")).upper()
        pat, msg = str(rule.get("pattern", "")), str(rule.get("message", rid))
        raw_p = rule.get("paths") or []
        paths = [raw_p] if isinstance(raw_p, str) else list(raw_p)
        if not pat:
            findings.append({"id": "CONFIG-ERROR", "severity": "P0", "file": "verify.toml", "msg": f"{rid}: empty pattern"})
            continue
        try:
            rx = re.compile(pat)
        except re.error as exc:
            findings.append({"id": "CONFIG-ERROR", "severity": "P0", "file": "verify.toml", "msg": f"{rid}: {exc}"})
            continue
        for fpath, lines in added.items():
            if paths and not any(match_path_pattern(fpath, p) for p in paths):
                continue
            for lineno, text in lines:
                if rx.search(text[:4096]):
                    findings.append({"id": rid, "severity": sev, "file": fpath, "line": lineno, "msg": msg})


def run_guard(repo: Path, base_sha: str, head_sha: str, cfg: RepoConfig) -> dict[str, Any]:
    raw = run_git(repo, ["diff", "--raw", "--full-index", "--no-renames", "-z", f"{base_sha}..{head_sha}"], text=False)
    diff = run_git(repo, ["diff", "-U0", "--no-renames", f"{base_sha}..{head_sha}"], text=False)
    if raw.returncode != 0 or diff.returncode != 0:
        return {
            "ok": False, "findings": [{"id": "GIT-DIFF", "severity": "P0", "file": "", "msg": "git diff failed"}],
            "prod_files": [], "test_files": [], "ui_files": [], "all_files": [],
        }
    entries, added = _parse_raw_diff(raw.stdout), _added_lines_by_file(diff.stdout)
    findings: list[dict[str, Any]] = []
    prod_files, test_files, ui_files = [], [], []
    protected = list(_DEFAULT_PROTECTED) + list(cfg.protected_paths)
    for entry in entries:
        p = entry["path"]
        if entry["new_mode"] in ("120000", "160000"):
            findings.append({"id": "OBJ-MODE", "severity": "P0", "file": p, "msg": f"Blocked git mode {entry['new_mode']}"})
        if any(match_path_pattern(p, pat) for pat in protected):
            findings.append({"id": "PROTECTED", "severity": "P0", "file": p, "msg": "Protected path modified"})
        is_test, is_prod = _is_test_path(p, cfg), _is_prod_path(p, cfg)
        if is_test:
            test_files.append(p)
        elif is_prod:
            prod_files.append(p)
        if _is_ui_path(p, cfg):
            ui_files.append(p)
        if Path(p).name == "package.json":
            _check_package_json(repo, entry, findings)
        _check_mobile_manifest(repo, head_sha, entry, findings)
        for lineno, text in added.get(p, []):
            chunk = text[:4096]
            if _SEC_RE.search(chunk):
                findings.append({"id": "SEC-001", "severity": "P0", "file": p, "line": lineno, "msg": "Secret detected"})
            if is_test and _TEST_SKIP_RE.search(chunk):
                findings.append({"id": "TEST-SKIP", "severity": "P0", "file": p, "line": lineno, "msg": "Skipped/focused test"})
            if is_test and _TAUTOLOGY_RE.search(chunk):
                findings.append({"id": "TEST-TAUTOLOGY", "severity": "P0", "file": p, "line": lineno, "msg": "Tautology assert"})
            if (is_prod or is_test) and _EMPTY_CATCH_RE.search(chunk):
                findings.append({"id": "ERR-001", "severity": "P1", "file": p, "line": lineno, "msg": "Empty catch/except"})
            if (is_prod or is_test) and _LINT_SUPPRESS_RE.search(chunk):
                findings.append({"id": "LINT-SUPPRESS", "severity": "P1", "file": p, "line": lineno, "msg": "Lint suppression"})
    _check_unity_meta(repo, head_sha, cfg, entries, findings)
    _run_custom_rules(cfg, added, findings)
    if prod_files and not test_files:
        findings.append({"id": "PROD-NO-TEST", "severity": "P1", "file": prod_files[0], "msg": "Prod changed without tests"})
    blocking = [f for f in findings if f["severity"] in ("P0", "P1")]
    return {
        "ok": not blocking, "findings": findings, "prod_files": sorted(prod_files),
        "test_files": sorted(test_files), "ui_files": sorted(ui_files), "all_files": [e["path"] for e in entries],
    }
