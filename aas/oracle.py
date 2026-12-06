"""Warm in-place Red->Green oracle and anti-cheat test runner for AAS."""
from __future__ import annotations

from dataclasses import dataclass, field
import glob as globlib
import inspect
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from typing import Any, Callable, Sequence
import xml.etree.ElementTree as ET

from .sandbox import (
    AUTHOR_SB,
    SANDBOX_EXEC,
    _darwin_temp_root,
    build_author_sandbox_cmd,
    clean_author_env,
    hardened_git_argv,
    is_macos,
    is_safe_extra_writable,
    safe_git_env,
)

__all__ = [
    "CmdResult", "JUnitSummary", "OracleResult",
    "apply_cache_bust", "collect_junit", "parse_junit_xml",
    "run_cmd", "run_warm_oracle", "scope_gradle_test_cmd", "try_three_op_sabotage",
]

RunCmdFn = Callable[..., Any]

_SHELL_META = ("&&", "||", "|", ";", ">", "<")
_SKIP_PREFIXES = ("#", "//", "/*", "*", "import ", "from ", "package ", "using ", "@")
_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_BOOL_RE = re.compile(r"\b(True|False|true|false)\b")
_CMP_TWO_RE = re.compile(r"(===|!==|==|!=|<=|>=)")
_CMP_ONE_RE = re.compile(r"(?<![<=!\-])(\s+)([<>])(\s+)(?![=>])")
_RETURN_RE = re.compile(r"^(\s*return\s+)(.+?)(;?\s*)$")
_NUM_RE = re.compile(r"^-?\d+(?:\.\d+)?[fFdDlLuU]*$")
_BOOL_FLIP = {"True": "False", "False": "True", "true": "false", "false": "true"}
_CMP_FLIP = {"===": "!==", "!==": "===", "==": "!=", "!=": "==", "<=": ">", ">=": "<", "<": ">", ">": "<"}


class _GitError(RuntimeError):
    pass


@dataclass
class CmdResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


@dataclass
class JUnitSummary:
    tests: int = 0
    failures: int = 0
    errors: int = 0
    skipped: int = 0
    files: list[str] = field(default_factory=list)


@dataclass
class OracleResult:
    ok: bool
    red_proof: str
    head_junit: JUnitSummary | None
    red_junit: JUnitSummary | None
    base_test_count: int | None
    errors: list[str]
    stdout_tail: str
    sabotage_applied: str | None = None


def _seed_isolated_gradle_home(oracle_tmp: Path, cmd: Sequence[str]) -> None:
    """APFS CoW-seed ONLY safe Gradle caches/wrapper (never init.d/init.gradle/gradle.properties) into TMP_DIR."""
    if not cmd or Path(cmd[0]).name.lower() not in {"gradlew", "gradlew.bat", "gradle"}:
        return
    src_gradle = Path(os.path.expanduser("~/.gradle"))
    dst_gradle = oracle_tmp / "gradle-home"
    if not src_gradle.is_dir():
        return
    dst_gradle.mkdir(parents=True, exist_ok=True)
    for sub in ("caches", "wrapper"):
        src = src_gradle / sub
        dst = dst_gradle / sub
        if src.is_dir() and not dst.exists():
            cp_cmd = ["cp", "-cR", str(src), str(dst)] if is_macos() else ["cp", "-R", str(src), str(dst)]
            subprocess.run(cp_cmd, capture_output=True, timeout=60, check=False)


def _safe_extra_writable_dirs(globs: Sequence[str]) -> tuple[str, str]:
    ext_dirs: list[str] = []
    for pat in globs:
        p = Path(pat)
        if p.is_absolute():
            root_dir = p.parent
            while any(ch in str(root_dir) for ch in "*?["):
                root_dir = root_dir.parent
            rs = str(root_dir)
            if is_safe_extra_writable(rs) and rs not in ext_dirs:
                ext_dirs.append(rs)
    return (
        ext_dirs[0] if len(ext_dirs) >= 1 else "/nonexistent",
        ext_dirs[1] if len(ext_dirs) >= 2 else "/nonexistent",
    )


def run_cmd(
    cmd: Sequence[str],
    cwd: Path,
    timeout_sec: int = 300,
    *,
    sandbox: bool = True,
    offline: bool = True,
    core_dir: Path | None = None,
    extra_writable: tuple[str, str] = ("/nonexistent", "/nonexistent"),
) -> CmdResult:
    """Run build/test command in a new process group; fail-closed confine inside author.sb."""
    eff_cmd = list(cmd)
    oracle_tmp: Path | None = None
    env: dict[str, str] | None = None
    if sandbox:
        if not (is_macos() and os.path.exists(SANDBOX_EXEC) and AUTHOR_SB.is_file()):
            return CmdResult(returncode=126, stderr="[oracle] macOS sandbox-exec and author.sb required when sandbox=True")
        for ec in extra_writable:
            if not is_safe_extra_writable(ec):
                return CmdResult(returncode=126, stderr=f"[oracle] refused unsafe extra_writable path: {ec!r}")
        oracle_tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="aas-oracle-", dir=_darwin_temp_root())))
        _seed_isolated_gradle_home(oracle_tmp, eff_cmd)
        eff_core = core_dir if core_dir is not None else Path(os.environ.get("AAS_HOME") or (Path.home() / ".aas"))
        eff_cmd = build_author_sandbox_cmd(
            eff_cmd,
            worktree=str(cwd),
            tmp_dir=str(oracle_tmp),
            core_dir=str(eff_core),
            extra_caches=extra_writable,
            allow_keychain=False,
            offline=offline,
        )
        env = clean_author_env(tmp_dir=oracle_tmp)
    try:
        try:
            proc = subprocess.Popen(
                eff_cmd, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, errors="replace", start_new_session=True,
            )
        except OSError as exc:
            return CmdResult(returncode=127, stderr=str(exc))
        try:
            out, err = proc.communicate(timeout=timeout_sec)
            return CmdResult(returncode=proc.returncode or 0, stdout=out, stderr=err)
        except subprocess.TimeoutExpired:
            out = err = ""
            for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, None)):
                try:
                    os.killpg(proc.pid, sig)
                except OSError:
                    pass
                try:
                    out, err = proc.communicate(timeout=wait)
                    break
                except subprocess.TimeoutExpired:
                    continue
            return CmdResult(124, out or "", (err or "") + f"\n[oracle] timed out after {timeout_sec}s", True)
    finally:
        if oracle_tmp is not None:
            shutil.rmtree(oracle_tmp, ignore_errors=True)


def _invoke_runner(runner: RunCmdFn, cmd: list[str], cwd: Path, timeout_sec: int) -> CmdResult:
    try:
        params = list(inspect.signature(runner).parameters.values())
        pos = [p for p in params if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
        varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
        raw = runner(cmd, cwd) if (not varargs and len(pos) == 2) else runner(cmd, cwd, timeout_sec)
    except (TypeError, ValueError):
        raw = runner(cmd, cwd, timeout_sec)
    if isinstance(raw, CmdResult):
        return raw
    if hasattr(raw, "returncode"):
        return CmdResult(
            int(raw.returncode), str(getattr(raw, "stdout", "") or ""),
            str(getattr(raw, "stderr", "") or ""), bool(getattr(raw, "timed_out", False)),
        )
    if isinstance(raw, tuple):
        return CmdResult(
            int(raw[0]) if raw else 1,
            str(raw[1]) if len(raw) > 1 and raw[1] is not None else "",
            str(raw[2]) if len(raw) > 2 and raw[2] is not None else "",
        )
    return CmdResult(returncode=int(raw))


def _parse_cmd(cmd_str: str) -> list[str]:
    text = cmd_str.strip()
    if not text:
        return []
    return ["sh", "-c", text] if any(tok in text for tok in _SHELL_META) else shlex.split(text)


def _tail(stdout: str, stderr: str, max_chars: int = 4000) -> str:
    combined = "\n".join(p.strip() for p in (stdout, stderr) if p and p.strip())
    return combined[-max_chars:] if len(combined) > max_chars else combined


def _tag(elem: ET.Element) -> str:
    return elem.tag.rsplit("}", 1)[-1]


def _int_attr(elem: ET.Element, *names: str) -> int:
    for name in names:
        if name in elem.attrib:
            try:
                return max(0, int(float(elem.attrib[name].strip())))
            except ValueError:
                return 0
    return 0


def _parse_testsuite(elem: ET.Element) -> tuple[int, int, int, int]:
    if "tests" in elem.attrib:
        return (
            _int_attr(elem, "tests"), _int_attr(elem, "failures"),
            _int_attr(elem, "errors"), _int_attr(elem, "skipped", "disabled", "ignored"),
        )
    suites = [c for c in elem if _tag(c) == "testsuite"]
    if suites:
        vals = [_parse_testsuite(c) for c in suites]
        return tuple(sum(v[i] for v in vals) for i in range(4))  # type: ignore[return-value]
    cases = [c for c in elem if _tag(c) == "testcase"]
    return (
        len(cases),
        sum(1 for c in cases if any(_tag(k) == "failure" for k in c)),
        sum(1 for c in cases if any(_tag(k) == "error" for k in c)),
        sum(1 for c in cases if any(_tag(k) == "skipped" for k in c)),
    )


def parse_junit_xml(paths: list[Path]) -> JUnitSummary:
    """Parse JUnit (<testsuite>/<testsuites>) and Unity NUnit (<test-run>) XML files."""
    tests = failures = errors = skipped = 0
    files: list[str] = []
    for raw_path in paths:
        path = Path(raw_path)
        try:
            root = ET.parse(path).getroot()
        except (ET.ParseError, OSError):
            continue
        name = _tag(root)
        if name == "test-run":
            t, f = _int_attr(root, "total", "testcasecount"), _int_attr(root, "failed")
            e, s = _int_attr(root, "errors"), _int_attr(root, "skipped")
        elif name == "testsuites":
            suites = [c for c in root if _tag(c) == "testsuite"]
            if suites:
                vals = [_parse_testsuite(c) for c in suites]
                t, f, e, s = (sum(v[i] for v in vals) for i in range(4))
            else:
                t, f, e, s = _parse_testsuite(root) if "tests" in root.attrib else (0, 0, 0, 0)
        elif name == "testsuite":
            t, f, e, s = _parse_testsuite(root)
        else:
            continue
        tests += t; failures += f; errors += e; skipped += s
        files.append(str(path))
    return JUnitSummary(tests=tests, failures=failures, errors=errors, skipped=skipped, files=files)


def collect_junit(worktree: Path, globs: list[str], since_mtime: float = 0.0) -> JUnitSummary:
    """Collect JUnit/NUnit XML files matching globs, filtering stale files by mtime."""
    wt, matched, seen = Path(worktree), [], set()
    for pat in globs:
        if not pat:
            continue
        cands = [Path(p) for p in globlib.glob(pat, recursive=True)] if Path(pat).is_absolute() else list(wt.glob(pat))
        for cand in sorted(cands, key=str):
            if cand in seen or not cand.is_file():
                continue
            try:
                if since_mtime > 0.0 and cand.stat().st_mtime < since_mtime:
                    continue
            except OSError:
                continue
            seen.add(cand)
            matched.append(cand)
    return parse_junit_xml(matched)


def apply_cache_bust(cmd: list[str]) -> list[str]:
    """Return a copy of cmd with anti-cache flags injected for Gradle/Go/pytest/Jest/Vitest."""
    out = list(cmd)
    if not out:
        return out
    head = Path(out[0]).name.lower()
    if head in {"gradlew", "gradlew.bat", "gradle"}:
        if "--rerun" not in out:
            for flag in ("--rerun-tasks", "--no-build-cache"):
                if flag not in out:
                    out.append(flag)
    elif head == "go" and len(out) >= 2 and out[1] == "test":
        if not any(a == "-count" or a.startswith("-count=") for a in out[2:]):
            out.insert(2, "-count=1")
    elif head in {"pytest", "py.test"} or (
        head.startswith("python") and "-m" in out
        and out.index("-m") + 1 < len(out) and out[out.index("-m") + 1] == "pytest"
    ):
        idx = 0 if head in {"pytest", "py.test"} else out.index("-m") + 1
        if not any("cache_dir=" in a for a in out):
            out[idx + 1:idx + 1] = ["-o", "cache_dir=/tmp/pytest-nocache"]
    elif (
        head in {"jest", "vitest"}
        or (head in {"npx", "pnpm", "yarn", "bunx"}
            and any(Path(tok).name.lower() in {"jest", "vitest"} for tok in out[1:3]))
    ):
        if "--no-cache" not in out and "--cache=false" not in out:
            out.append("--no-cache")
    return out


_GRADLE_ROOT_BUILD_FILES = frozenset({
    "settings.gradle", "settings.gradle.kts",
    "build.gradle", "build.gradle.kts",
    "gradle.properties", "gradle/libs.versions.toml",
})
_GRADLE_FLAGS_WITH_ARG = frozenset({
    "-x", "--exclude-task",
    "-P", "--project-prop",
    "-D", "--system-prop",
    "--tests",
    "-b", "--build-file",
    "-c", "--settings-file",
    "-p", "--project-dir",
    "-I", "--init-script",
    "-g", "--gradle-user-home",
    "--console", "--warning-mode", "--configuration-cache-problems",
})


def _find_gradle_subproject(worktree: Path, rel_path: str) -> str | None:
    """Walk up from a changed file to find its nearest Gradle subproject relative path."""
    norm = rel_path.replace("\\", "/").lstrip("./")
    if norm in _GRADLE_ROOT_BUILD_FILES or norm.startswith(("buildSrc/", "gradle/")):
        return None
    parts = Path(norm).parts
    for depth in range(len(parts) - 1, 0, -1):
        cand_rel = "/".join(parts[:depth])
        cand_dir = worktree / cand_rel
        if (cand_dir / "build.gradle.kts").is_file() or (cand_dir / "build.gradle").is_file():
            return cand_rel
    return None


def scope_gradle_test_cmd(
    worktree: Path,
    test_cmd: Sequence[str],
    junit_globs: Sequence[str],
    changed_files: Sequence[str],
) -> tuple[list[str], list[str]]:
    """Scope unqualified root Gradle test tasks to only changed subprojects in multi-module repos."""
    cmd, globs = list(test_cmd), list(junit_globs)
    if not cmd or not changed_files:
        return cmd, globs
    head = Path(cmd[0]).name.lower()
    if head not in {"gradlew", "gradlew.bat", "gradle"}:
        return cmd, globs
    wt = Path(worktree)
    if not ((wt / "settings.gradle.kts").is_file() or (wt / "settings.gradle").is_file()):
        return cmd, globs
    # Identify real task indices while skipping option arguments (e.g. `-x lint`, `-P key=val`, `--tests Foo`)
    task_indices: list[int] = []
    skip_next = False
    for i, tok in enumerate(cmd[1:], 1):
        if skip_next:
            skip_next = False
            continue
        if tok in _GRADLE_FLAGS_WITH_ARG:
            skip_next = True
            continue
        if tok.startswith("-"):
            continue
        if ":" in tok:
            return cmd, globs
        task_indices.append(i)
    if not task_indices:
        return cmd, globs
    modules: set[str] = set()
    for rel in changed_files:
        mod = _find_gradle_subproject(wt, rel)
        if mod is None:
            return cmd, globs
        modules.add(mod)
    if not modules:
        return cmd, globs
    sorted_mods = sorted(modules)
    has_rerun = "--rerun" in cmd[1:]
    # Preserve per-task `--tests <pattern>` pairs on every expanded module task
    tests_filters: list[str] = []
    i = 1
    while i < len(cmd):
        if cmd[i] == "--tests" and i + 1 < len(cmd):
            tests_filters.append(cmd[i + 1])
            i += 2
        else:
            i += 1
    scoped_cmd: list[str] = [cmd[0]]
    skip_next_tests = False
    for idx, tok in enumerate(cmd[1:], 1):
        if skip_next_tests:
            skip_next_tests = False
            continue
        if idx in task_indices:
            for mod in sorted_mods:
                gradle_mod = ":" + mod.replace("/", ":")
                scoped_cmd.append(f"{gradle_mod}:{tok}")
                if has_rerun:
                    scoped_cmd.append("--rerun")
                for tf in tests_filters:
                    scoped_cmd.extend(["--tests", tf])
        elif tok == "--rerun" and has_rerun:
            continue
        elif tok == "--tests" and tests_filters:
            skip_next_tests = True
            continue
        else:
            scoped_cmd.append(tok)
    scoped_globs: list[str] = []
    for pat in globs:
        if pat.startswith("**/build/test-results/"):
            suffix = pat[len("**/"):]
            scoped_globs.extend(f"{mod}/{suffix}" for mod in sorted_mods)
        else:
            scoped_globs.append(pat)
    return scoped_cmd, scoped_globs


def _clear_pyc(worktree: Path, rel_paths: Sequence[str]) -> None:
    """Remove stale .pyc files for modified/restored Python modules (prevents 1s mtime cache hits)."""
    for rel in rel_paths:
        if not rel.endswith(".py"):
            continue
        fpath = worktree / rel
        pycache = fpath.parent / "__pycache__"
        if pycache.is_dir():
            for pyc in pycache.glob(f"{fpath.stem}.*.pyc"):
                try:
                    pyc.unlink()
                except OSError:
                    pass


def _git(worktree: Path, *args: str) -> str:
    try:
        return subprocess.run(
            hardened_git_argv(worktree, args), check=True,
            capture_output=True, text=True, errors="replace", timeout=60, env=safe_git_env(),
        ).stdout
    except (subprocess.SubprocessError, OSError) as exc:
        raise _GitError(f"git {' '.join(args)} failed: {(getattr(exc, 'stderr', '') or str(exc)).strip()}") from exc


def _git_path_exists(worktree: Path, ref: str, rel_path: str) -> bool:
    return subprocess.run(
        hardened_git_argv(worktree, ["cat-file", "-e", f"{ref}:{rel_path}"]),
        capture_output=True, timeout=30, env=safe_git_env(),
    ).returncode == 0


def _changed_lines(worktree: Path, base_ref: str | None, rel_path: str) -> set[int] | None:
    if not base_ref:
        return None
    try:
        diff = _git(worktree, "diff", "-U0", base_ref, "HEAD", "--", rel_path)
    except _GitError:
        return None
    lines: set[int] = set()
    for row in diff.splitlines():
        m = _HUNK_RE.match(row)
        if m:
            start, count = int(m.group(1)), int(m.group(2)) if m.group(2) is not None else 1
            if count > 0:
                lines.update(range(start, start + count))
    return lines or None


def _mutate_line(line: str, op: str, suffix: str) -> str | None:
    stripped = line.lstrip()
    if not stripped or stripped.startswith(_SKIP_PREFIXES):
        return None
    if op == "bool_flip":
        m = _BOOL_RE.search(line)
        return line[:m.start()] + _BOOL_FLIP[m.group(1)] + line[m.end():] if m else None
    if op == "cmp_flip":
        m = _CMP_TWO_RE.search(line)
        if m:
            return line[:m.start()] + _CMP_FLIP[m.group(1)] + line[m.end():]
        m = _CMP_ONE_RE.search(line)
        return line[:m.start(2)] + _CMP_FLIP[m.group(2)] + line[m.end(2):] if m else None
    if op == "early_return":
        m = _RETURN_RE.match(line)
        if not m:
            return None
        expr = m.group(2).strip()
        if not expr or expr.endswith(("(", "[", "{", ",", "\\")):
            return None
        if expr.startswith(('"', "'", 'f"', "f'", '$"', "`")) and expr.endswith(('"', "'", "`")):
            repl = '"__sabotage__"' if expr in ('""', "''") else '""'
        elif _NUM_RE.match(expr):
            repl = "1" if expr in ("0", "0.0") else "0"
        elif suffix == ".py":
            repl = None if expr == "None" else "None"
        elif suffix in (".rs", ".swift"):
            # Avoid invalid `return null` syntax/type compile errors in Rust/Swift
            repl = "None" if (suffix == ".rs" and expr.startswith("Some(")) else None
        else:
            repl = None if expr in ("null", "nil", "undefined") else ("nil" if suffix == ".go" else "null")
        return f"{m.group(1)}{repl}{m.group(3)}" if repl is not None else None
    return None


_COMPILE_ERR_RE = re.compile(
    r"(?:error\[E\d+\]|could not compile|SyntaxError:|Compilation failed|cannot find symbol|error: cannot find|failed to compile)",
    re.IGNORECASE,
)
_TEST_FAIL_RE = re.compile(
    r"(?:FAILED|AssertionError|AssertionFailedError|test result:\s*FAILED|not ok\s+\d|failures:\s*[1-9]|\b[1-9]\d*\s+failed\b)",
)


def try_three_op_sabotage(
    worktree: Path, prod_files: list[str], test_cmd: list[str], junit_globs: list[str],
    run_cmd_fn: RunCmdFn | None = None, *, base_ref: str | None = None, timeout_sec: int = 300,
    core_dir: Path | None = None, offline: bool = True,
) -> tuple[bool, str | None]:
    """Try up to 3 single-line mutations on changed prod lines; restore in finally, stop at first kill."""
    wt, globs = Path(worktree), list(junit_globs)
    if run_cmd_fn is not None:
        runner = run_cmd_fn
    else:
        extra_w = _safe_extra_writable_dirs(globs)
        runner = lambda c, d, t=300: run_cmd(c, d, t, extra_writable=extra_w, core_dir=core_dir, offline=offline)
    by_op: dict[str, list[tuple[str, int, str, str]]] = {"bool_flip": [], "cmp_flip": [], "early_return": []}
    for rel_path in prod_files:
        fpath = wt / rel_path
        if not fpath.is_file():
            continue
        changed = _changed_lines(wt, base_ref, rel_path)
        for idx, raw in enumerate(fpath.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)):
            if changed is not None and (idx + 1) not in changed:
                continue
            body = raw.rstrip("\r\n")
            eol = raw[len(body):]
            for op in by_op:
                if len(by_op[op]) < 3:
                    mut = _mutate_line(body, op, fpath.suffix.lower())
                    if mut is not None and mut != body:
                        by_op[op].append((rel_path, idx, op, mut + eol))
    candidates = [
        by_op[op][i] for i in range(3) for op in ("bool_flip", "cmp_flip", "early_return") if i < len(by_op[op])
    ][:3]
    for rel_path, idx, op, new_line in candidates:
        fpath = wt / rel_path
        orig_bytes = fpath.read_bytes()
        lines = orig_bytes.decode("utf-8", errors="replace").splitlines(keepends=True)
        lines[idx] = new_line
        try:
            fpath.write_bytes("".join(lines).encode("utf-8"))
            _clear_pyc(wt, [rel_path])
            t0 = time.time()
            res = _invoke_runner(runner, list(test_cmd), wt, timeout_sec)
            if globs:
                summary = collect_junit(wt, globs, since_mtime=t0)
                killed = summary.tests > 0 and (summary.failures >= 1 or (res.returncode != 0 and not res.timed_out))
            else:
                combined_out = f"{res.stdout}\n{res.stderr}"
                compile_only_err = bool(_COMPILE_ERR_RE.search(combined_out)) and not bool(_TEST_FAIL_RE.search(combined_out))
                killed = res.returncode != 0 and not res.timed_out and not compile_only_err
        finally:
            fpath.write_bytes(orig_bytes)
            _clear_pyc(wt, [rel_path])
        if killed:
            return True, f"{rel_path}:{idx + 1} ({op})"
    return False, None


def _restore_head(worktree: Path, head_sha: str, prod_files: Sequence[str], deleted_in_head: list[str]) -> None:
    _git(worktree, "reset", "--hard", head_sha)
    for rel_path in deleted_in_head:
        target = worktree / rel_path
        if target.exists() or target.is_symlink():
            target.unlink()
    _clear_pyc(worktree, prod_files)


def run_warm_oracle(
    worktree: str | Path, base_ref: str, *, build_cmd: list[str], test_cmd: list[str],
    prod_files: list[str], test_files: list[str], junit_globs: Sequence[str] = (),
    targeted_test_cmd: str = "", base_test_count: int | None = None,
    max_skipped: int | None = 0,
    timeout_sec: int = 300, anti_flake: bool = True, cache_bust: bool = True,
    core_dir: Path | None = None, offline: bool = True,
    run_cmd_fn: RunCmdFn | None = None,
) -> OracleResult:
    """Warm in-place oracle: HEAD green -> Red->Green proof (or 3-op sabotage) -> anti-flake rerun."""
    wt, globs = Path(worktree), list(junit_globs)
    if run_cmd_fn is not None:
        runner = run_cmd_fn
    else:
        extra_w = _safe_extra_writable_dirs(globs)
        runner = lambda c, d, t=300: run_cmd(c, d, t, extra_writable=extra_w, core_dir=core_dir, offline=offline)
    if base_test_count is None:
        scoped_test, globs = scope_gradle_test_cmd(wt, list(test_cmd), globs, [*prod_files, *test_files])
    else:
        scoped_test = list(test_cmd)
    eff_test = apply_cache_bust(scoped_test) if cache_bust else scoped_test
    targeted = _parse_cmd(targeted_test_cmd)
    eff_red = (apply_cache_bust(targeted) if cache_bust else targeted) if targeted else eff_test
    head_junit: JUnitSummary | None = None
    red_junit: JUnitSummary | None = None
    sabotage_applied: str | None = None
    last_tail = ""

    def _fail(red_proof: str, msg: str, tail: str = "") -> OracleResult:
        return OracleResult(
            ok=False, red_proof=red_proof, head_junit=head_junit, red_junit=red_junit,
            base_test_count=base_test_count, errors=[msg],
            stdout_tail=tail or last_tail, sabotage_applied=sabotage_applied,
        )

    # Step 1: HEAD Build & Test
    if build_cmd:
        build_res = _invoke_runner(runner, list(build_cmd), wt, timeout_sec)
        last_tail = _tail(build_res.stdout, build_res.stderr)
        if build_res.timed_out:
            return _fail("error", f"HEAD build timed out after {timeout_sec}s")
        if build_res.returncode != 0:
            return _fail("error", f"HEAD build failed (exit {build_res.returncode})")

    t_head = time.time()
    head_res = _invoke_runner(runner, eff_test, wt, timeout_sec)
    last_tail = _tail(head_res.stdout, head_res.stderr)
    if globs:
        head_junit = collect_junit(wt, globs, since_mtime=t_head)
    if head_res.timed_out:
        return _fail("error", f"HEAD tests timed out after {timeout_sec}s")
    if head_res.returncode != 0:
        return _fail("error", f"HEAD tests failed (exit {head_res.returncode})")
    if globs:
        assert head_junit is not None
        if not head_junit.files or head_junit.tests <= 0:
            return _fail("error", "HEAD tests produced no executed tests in JUnit XML")
        if head_junit.failures > 0 or head_junit.errors > 0:
            return _fail("error", f"HEAD JUnit reported failures={head_junit.failures}, errors={head_junit.errors}")
        if base_test_count is not None and head_junit.tests < base_test_count:
            return _fail("error", f"Test count regressed: head={head_junit.tests} < base={base_test_count}")
        if max_skipped is not None and head_junit.skipped > max_skipped:
            return _fail("vacuous_fail", f"Skipped tests detected in JUnit XML: skipped={head_junit.skipped} > max_skipped={max_skipped}")

    # Step 2: Red->Green Proof & Step 3: Restore HEAD + Anti-Flake rerun
    red_proof, head_sha, dirty_prod, deleted_in_head = "not_required", None, False, []
    try:
        if prod_files:
            if not test_files:
                return _fail("vacuous_fail", "Production files changed with no test changes")
            head_sha = _git(wt, "rev-parse", "HEAD").strip()
            in_base = [p for p in prod_files if _git_path_exists(wt, base_ref, p)]
            new_only = [p for p in prod_files if p not in in_base]
            deleted_in_head = [p for p in in_base if not _git_path_exists(wt, head_sha, p)]
            dirty_prod = True
            if in_base:
                _git(wt, "checkout", base_ref, "--", *in_base)
            for rel_path in new_only:
                target = wt / rel_path
                if target.exists() or target.is_symlink():
                    target.unlink()
            _clear_pyc(wt, prod_files)

            t_red = time.time()
            red_res = _invoke_runner(runner, eff_red, wt, timeout_sec)
            last_tail = _tail(red_res.stdout, red_res.stderr)
            if globs:
                red_junit = collect_junit(wt, globs, since_mtime=t_red)
            if red_res.timed_out:
                return _fail("error", f"Red test run timed out after {timeout_sec}s")
            if red_res.returncode == 0:
                return _fail("vacuous_fail", "Tests still passed after reverting production files to base")
            if red_junit and red_junit.files and red_junit.tests > 0 and red_junit.errors == 0 and red_junit.failures >= 1:
                red_proof = "behavioral"
            else:
                _restore_head(wt, head_sha, prod_files, deleted_in_head)
                dirty_prod = False
                killed, sabotage_applied = try_three_op_sabotage(
                    wt, list(prod_files), eff_red, globs, runner, base_ref=base_ref, timeout_sec=timeout_sec,
                    core_dir=core_dir, offline=offline,
                )
                if not killed:
                    return _fail(
                        "compile_only",
                        "Tests failed only to compile on base and survived 3-op mutation sabotage — add behavioral assertions",
                    )
                red_proof = "mutation_killed"

        if dirty_prod and head_sha:
            _restore_head(wt, head_sha, prod_files, deleted_in_head)
            dirty_prod = False
        if anti_flake:
            t_af = time.time()
            af_res = _invoke_runner(runner, eff_test, wt, timeout_sec)
            af_tail = _tail(af_res.stdout, af_res.stderr)
            if af_res.timed_out:
                return _fail("error", f"Anti-flake rerun timed out after {timeout_sec}s", af_tail)
            if af_res.returncode != 0:
                return _fail("error", f"Anti-flake rerun failed (exit {af_res.returncode})", af_tail)
            if globs:
                af_junit = collect_junit(wt, globs, since_mtime=t_af)
                if not af_junit.files or af_junit.tests <= 0 or af_junit.failures > 0 or af_junit.errors > 0:
                    return _fail(
                        "error",
                        f"Anti-flake JUnit failed (tests={af_junit.tests}, failures={af_junit.failures}, errors={af_junit.errors})",
                        af_tail,
                    )
    except _GitError as exc:
        return _fail("error", str(exc))
    finally:
        if dirty_prod and head_sha:
            _restore_head(wt, head_sha, prod_files, deleted_in_head)

    return OracleResult(
        ok=True, red_proof=red_proof, head_junit=head_junit, red_junit=red_junit,
        base_test_count=base_test_count, errors=[], stdout_tail=last_tail,
        sabotage_applied=sabotage_applied,
    )
