from __future__ import annotations
import fcntl, glob, hashlib, json, os, re, shlex, shutil, signal, subprocess, time, xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from ._util import AAS_HOME, defer_signals, run_cmd, run_git
from .config import RepoConfig, main_repo_name
_COMPILE_ERR_RE = re.compile(r"(SyntaxError|ImportError|ModuleNotFoundError|Compilation failed|Unresolved reference|error CS\d+)")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
def _to_int(val: Any) -> int:
    try:
        return int(float(str(val)))
    except (ValueError, TypeError):
        return 0
def _with_state(repo: Path, fn: Any) -> Any:
    path = AAS_HOME / "state" / f"{main_repo_name(repo)}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        fh.seek(0)
        try:
            data = json.loads(fh.read() or "{}")
        except json.JSONDecodeError:
            data = {}
        res = fn(data)
        fh.seek(0)
        fh.truncate()
        fh.write(json.dumps(data, indent=2))
        fh.flush()
        os.fsync(fh.fileno())
        return res
def _enforce_cooldown(repo: Path, cooldown_sec: int) -> None:
    if cooldown_sec <= 0:
        return
    def _reserve(d: dict[str, Any]) -> float:
        now = time.time()
        target = max(now, float(d.get("last_run_ts", 0.0)) + cooldown_sec)
        d["last_run_ts"] = target
        return max(0.0, target - now)
    if (wait := _with_state(repo, _reserve)) > 0:
        time.sleep(wait)
def _record_run(repo: Path, key: str | None = None, baseline: int | None = None) -> int | None:
    def _upd(data: dict[str, Any]) -> int | None:
        if key is None or baseline is not None:
            data["last_run_ts"] = time.time()
        bases = data.setdefault("baselines", {})
        if key and baseline is not None:
            bases[key] = baseline
        return bases.get(key) if key else None
    return _with_state(repo, _upd)
def _prepare_cmds(cfg: RepoConfig, test_args: str) -> list[list[str]]:
    extra = shlex.split(test_args) if test_args else []
    out: list[list[str]] = []
    for raw in cfg.test_cmd:
        cmd, exe = list(raw), Path(raw[0]).name
        if exe.startswith("gradle") and "--no-build-cache" not in cmd:
            cmd.append("--no-build-cache")
        if extra:
            if exe == "npm" and "--" not in cmd:
                cmd.append("--")
            cmd.extend(extra)
        out.append(cmd)
    return out


def _fail_counts(error: str) -> dict[str, Any]:
    return {"ok": False, "tests": 0, "failures": 0, "errors": 0, "skipped": 0, "error": error}
def _parse_xml_reports(repo: Path, globs: list[str], run_start: float) -> dict[str, Any]:
    files = {Path(h) for pat in globs for h in glob.glob(str(repo / pat), recursive=True) if Path(h).is_file()}
    if not files:
        return _fail_counts("no XML reports found")
    tests = failures = errors = skipped = 0
    for p in sorted(files):
        if p.stat().st_mtime < run_start - 1.0:
            return _fail_counts(f"stale XML: {p.name}")
        try:
            root = ET.parse(p).getroot()
        except ET.ParseError as exc:
            return _fail_counts(f"corrupt XML {p.name}: {exc}")
        if root.tag == "test-run":
            tests += _to_int(root.attrib.get("total", 0))
            failures += _to_int(root.attrib.get("failed", 0))
            errors += _to_int(root.attrib.get("inconclusive", 0))
            skipped += _to_int(root.attrib.get("skipped", 0))
            if root.attrib.get("result", "").lower().startswith("failed") and failures + errors == 0:
                errors += 1
        else:
            suites = [root] if root.tag == "testsuite" else (list(root.findall("testsuite")) or list(root.findall(".//testsuite")))
            for s in suites:
                tests += _to_int(s.attrib.get("tests", 0))
                failures += _to_int(s.attrib.get("failures", 0))
                errors += _to_int(s.attrib.get("errors", 0))
                skipped += _to_int(s.attrib.get("skipped", 0))
    return {
        "ok": tests > 0, "tests": tests, "failures": failures, "errors": errors,
        "skipped": skipped, "error": "" if tests else "0 tests in XML",
    }


def _sum_rx(rx: str, text: str) -> int:
    return sum(int(m.group(1)) for m in re.finditer(rx, text))
def _parse_stdout_counts(text: str, pass_pattern: str) -> dict[str, Any]:
    clean = _ANSI_RE.sub("", text)
    if pass_pattern:
        try:
            ms = list(re.finditer(pass_pattern, clean))
            if not ms:
                return _fail_counts("pass_pattern matched 0 times")
            passed = sum(int(m.group("passed")) for m in ms)
            total = sum(int(m.group("total")) for m in ms)
        except (re.error, IndexError, ValueError) as exc:
            return _fail_counts(f"bad pass_pattern: {exc}")
        return {
            "ok": total > 0, "tests": total, "failures": max(0, total - passed),
            "errors": 0, "skipped": 0, "error": "" if total else "total=0",
        }
    ran = list(re.finditer(r"Ran\s+(\d+)\s+tests?\b", clean))
    if ran:
        tests = sum(int(m.group(1)) for m in ran)
        f, e, sk = _sum_rx(r"failures=(\d+)", clean), _sum_rx(r"errors=(\d+)", clean), _sum_rx(r"skipped=(\d+)", clean)
        return {"ok": tests > 0, "tests": tests, "failures": f, "errors": e, "skipped": sk, "error": "" if tests else "Ran 0 tests"}
    nt = _sum_rx(r"(?:ℹ|#)\s*tests\s+(\d+)", clean)
    if nt:
        nf = _sum_rx(r"(?:ℹ|#)\s*(?:fail|cancelled)\s+(\d+)", clean)
        ns = _sum_rx(r"(?:ℹ|#)\s*(?:skipped|todo)\s+(\d+)", clean)
        return {"ok": True, "tests": nt, "failures": nf, "errors": 0, "skipped": ns, "error": ""}
    summary = "\n".join(
        ln for ln in clean.splitlines() if re.search(r"(\bin\s+[\d.]+s\b|^\s*(?:Tests?:|\d+\s+(?:passed|failed|skipped)))", ln)
    )
    p, f = _sum_rx(r"(\d+)\s+passed\b", summary), _sum_rx(r"(\d+)\s+failed\b", summary)
    e, sk = _sum_rx(r"(\d+)\s+errors?\b", summary), _sum_rx(r"(\d+)\s+skipped\b", summary)
    tot = p + f + e + sk
    return {"ok": tot > 0, "tests": tot, "failures": f, "errors": e, "skipped": sk, "error": "" if tot else "0 tests parsed"}


def _exec_suite(repo: Path, cmds: list[list[str]], cfg: RepoConfig, *, stop_on_fail: bool) -> dict[str, Any]:
    if not cmds:
        return {**_fail_counts("no test_cmd configured"), "rc": 2, "output": ""}
    for pat in cfg.junit_xml_globs:
        for hit in glob.glob(str(repo / pat), recursive=True):
            if Path(hit).is_file():
                Path(hit).unlink(missing_ok=True)
    _enforce_cooldown(repo, cfg.cooldown_sec)
    run_start = time.time()
    outputs, rcs = [], []
    for cmd in cmds:
        try:
            res = run_cmd(cmd, repo, env={"PYTHONDONTWRITEBYTECODE": "1"}, timeout=600)
        except (subprocess.TimeoutExpired, OSError) as exc:
            _record_run(repo)
            return {**_fail_counts(f"test runner error: {type(exc).__name__}"), "rc": 1, "output": ""}
        rcs.append(res.returncode)
        outputs.append(res.stdout + "\n" + res.stderr)
        if stop_on_fail and res.returncode != 0:
            break
    _record_run(repo)
    combined = "\n".join(outputs)
    parsed = (
        _parse_xml_reports(repo, cfg.junit_xml_globs, run_start)
        if cfg.junit_xml_globs else _parse_stdout_counts(combined, cfg.pass_pattern)
    )
    parsed["rc"] = next((r for r in rcs if r != 0), 0)
    parsed["output"] = combined[-4000:]
    return parsed


def _run_with_base_checkout(repo: Path, base_sha: str, paths_a: list[str], paths_md: list[str], fn: Any) -> Any:
    prev_term = None
    try:
        prev_term = signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(SystemExit(143)))
    except ValueError:
        pass
    cleanup = [p for p in paths_md if not (repo / p).exists()]
    try:
        for p in paths_a:
            tp = repo / p
            if tp.is_dir() and not tp.is_symlink():
                shutil.rmtree(tp, ignore_errors=True)
            else:
                tp.unlink(missing_ok=True)
        if paths_md:
            run_git(repo, ["checkout", base_sha, "--", *paths_md], check=True)
        return fn()
    finally:
        with defer_signals():
            run_git(repo, ["reset", "--hard", "HEAD"])
            if cleanup:
                run_git(repo, ["clean", "-fd", "--", *cleanup])
        if prev_term is not None:
            try:
                signal.signal(signal.SIGTERM, prev_term)
            except ValueError:
                pass
        if run_git(repo, ["status", "--porcelain"]).stdout.strip():
            raise RuntimeError("Worktree dirty after base checkout restore")


def run_tests(
    repo: Path, base_sha: str, head_sha: str, cfg: RepoConfig, guard_res: dict[str, Any], *, red: bool = False, test_args: str = ""
) -> dict[str, Any]:
    cmds = _prepare_cmds(cfg, test_args)
    if not cmds:
        return {**_fail_counts("no test_cmd configured"), "rc": 2}
    key = hashlib.sha256(json.dumps([base_sha, cmds, cfg.junit_xml_globs]).encode()).hexdigest()[:12]
    skip_base = cfg.skip_base_run or cfg.finos_mode or bool(test_args)
    raw = run_git(repo, ["diff", "--raw", "--no-renames", "-z", f"{base_sha}..{head_sha}"], text=False).stdout.split(b"\x00")
    st_map: dict[str, str] = {}
    for i in range(0, len(raw) - 1, 2):
        parts = raw[i].decode("utf-8", errors="replace").lstrip(":").split()
        if len(parts) >= 5:
            st_map[raw[i + 1].decode("utf-8", errors="replace")] = parts[4][0]
    if red:
        prod = set(guard_res["prod_files"])
        pa, pmd = [p for p in prod if st_map.get(p) == "A"], [p for p in prod if st_map.get(p) in ("M", "D", "T")]
        red_res = _run_with_base_checkout(repo, base_sha, pa, pmd, lambda: _exec_suite(repo, cmds, cfg, stop_on_fail=False))
        if red_res["tests"] == 0 or (red_res["failures"] == 0 and bool(_COMPILE_ERR_RE.search(red_res["output"]))):
            return {"ok": False, "error": "RED_COMPILE_ERROR", "red": red_res}
        if red_res["failures"] + red_res["errors"] < 1:
            return {"ok": False, "error": "RED check failed: tests still pass on base code", "red": red_res}
    baseline = None if skip_base else _record_run(repo, key)
    if not skip_base and baseline is None:
        all_a, all_md = [p for p, s in st_map.items() if s == "A"], [p for p, s in st_map.items() if s in ("M", "D", "T")]
        base_res = _run_with_base_checkout(repo, base_sha, all_a, all_md, lambda: _exec_suite(repo, cmds, cfg, stop_on_fail=True))
        if base_res["ok"] and base_res["rc"] == 0:
            baseline = _record_run(repo, key, base_res["tests"])
    g = _exec_suite(repo, cmds, cfg, stop_on_fail=True)
    ok = (
        g["ok"] and g["rc"] == 0 and g["tests"] > 0 and g["failures"] + g["errors"] == 0
        and g["skipped"] <= cfg.max_skipped_tests and (baseline is None or g["tests"] >= baseline)
    )
    err = g["error"] or (f"skipped {g['skipped']} > {cfg.max_skipped_tests}" if g["skipped"] > cfg.max_skipped_tests else "")
    if not err and baseline is not None and g["tests"] < baseline:
        err = f"test count regressed ({g['tests']} < baseline {baseline})"
    return {**g, "ok": ok, "error": err or ("" if ok else f"rc={g['rc']} f={g['failures']} e={g['errors']}"), "baseline": baseline}
