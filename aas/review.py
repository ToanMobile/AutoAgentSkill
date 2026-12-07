from __future__ import annotations

import base64, concurrent.futures, json, os, re, subprocess, tempfile, urllib.error, urllib.request
from pathlib import Path
from typing import Any

from ._util import run_cmd, run_git
from .config import RepoConfig, main_repo_root
from .guard import match_path_pattern

_ACCOUNT_ALIASES = {"finos_toan": "finos", "finos_linh": "finos_team", "finos_toan_max": "max", "finos_lua": "finos_lua"}
_ACCT_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_DIFF_BUDGET = 120_000
_SYM_RE = re.compile(r"^[+-]\s*(?:async\s+)?(?:def|function|fun)\s+([A-Za-z_][A-Za-z0-9_]{2,})\b", re.M)
_ROLE_PROMPTS = (
    "Role 1 (AC / Contract / Logic / Tests): Verify every AC, cross-file caller/callee & schema contracts, and boundary/null/malformed "
    "inputs. Flag missing/hollow negative tests on behavioral prod edits as HOLLOW_TEST P1 (exempt docs/refactor-only). Cite concrete "
    "file:line + failing scenario for P0/P1 (counterparty may be outside diff); keep valid P2s; forbid style-only nits.",
    "Role 2 (Security / Failure-Mode / State): Audit error/rollback/cleanup paths (partial writes, temp/lock cleanup), race/retry/timeout "
    "risks, and security/injection/path boundaries. Cite file:line + failing scenario for P0/P1; keep valid P2s; forbid style-only nits.",
)
_SCHEMA_HINT = (
    'Return ONLY raw JSON: {"verdict":"PASS|REJECT","vision":"PASS|FAIL|SKIPPED",'
    '"findings":[{"severity":"P0|P1|P2","kind":"BUG|HOLLOW_TEST|SECURITY","file":"...","line":1,"msg":"..."}]}'
)


def _claude_config_dir(repo: Path) -> Path | None:
    cfg_path = main_repo_root(repo) / ".claude" / "settings.local.json"
    if not cfg_path.is_file():
        return None
    try:
        raw_obj = json.loads(cfg_path.read_text(encoding="utf-8"))
        acct = str(raw_obj.get("account", "")).strip() if isinstance(raw_obj, dict) else ""
    except (OSError, json.JSONDecodeError):
        return None
    if not acct or not _ACCT_RE.match(acct):
        return None
    cand = Path.home() / f".claude-{_ACCOUNT_ALIASES.get(acct, acct)}"
    return cand if cand.is_dir() else None


def _count_diff_lines(repo: Path, base_sha: str, head_sha: str, scoped: set[str]) -> int:
    res = run_git(repo, ["diff", "--numstat", "-z", "--no-renames", f"{base_sha}..{head_sha}"], text=False)
    total = 0
    for rec in res.stdout.split(b"\x00"):
        parts = rec.decode("utf-8", errors="replace").split("\t")
        if len(parts) == 3 and parts[0] != "-" and parts[1] != "-" and parts[2] in scoped:
            total += int(parts[0]) + int(parts[1])
    return total


def build_diff_packet(repo: Path, base_sha: str, head_sha: str, scoped: set[str], ctx: int = 3) -> tuple[str, bool]:
    raw = run_git(repo, ["diff", f"-U{ctx}", "--no-renames", f"{base_sha}..{head_sha}"]).stdout
    chunks = re.split(r"(?=^diff --git )", raw, flags=re.M)
    pri: list[tuple[int, str, str]] = []
    for ch in chunks:
        if not ch.strip():
            continue
        m = re.match(r"diff --git a/.+? b/(.+)", ch.splitlines()[0])
        fpath = m.group(1) if m else ""
        pri.append((0 if fpath in scoped else 1, fpath, ch))
    pri.sort(key=lambda x: (x[0], x[1]))
    out, used, truncated = [], 0, False
    for rank, _, ch in pri:
        if used + len(ch) <= _DIFF_BUDGET:
            out.append(ch)
            used += len(ch)
        else:
            if rank == 0:
                truncated = True
            break
    return "".join(out), truncated


def _extra_context(repo: Path, head_sha: str, diff_text: str, prod_files: list[str], budget: int) -> str:
    parts, prod_set = [], set(prod_files)
    syms = sorted({m for m in _SYM_RE.findall(diff_text) if not m.startswith(("__", "test_")) and m != "main"})[:12]
    if syms:
        g = run_git(repo, ["grep", "-n", "-w", "-I", "-E", "-e", "|".join(syms), head_sha])
        hits = sorted((ln.removeprefix(f"{head_sha}:") for ln in g.stdout.splitlines() if ln),
                      key=lambda x: (x.split(":", 1)[0] in prod_set, x))[:35]
        if hits and len(blk := "CALLERS (1-hop):\n" + "\n".join(hits)[:4000]) <= budget:
            parts.append(blk)
            budget -= len(blk)
    files, omitted = [], 0
    for fp in sorted(prod_files):
        res = run_git(repo, ["show", f"{head_sha}:{fp}"])
        if res.returncode == 0 and "\x00" not in res.stdout:
            if len(blk := f"--- {fp} ---\n{res.stdout}") <= budget:
                files.append(blk)
                budget -= len(blk)
            else:
                omitted += 1
    if files:
        parts.append("FULL_FILES:\n" + "\n".join(files))
    if omitted:
        parts.append(f"FULL_FILES_OMITTED: {omitted} (budget)")
    return "\n\n".join(parts)


def _extract_json(raw: str, *, depth: int = 0) -> dict[str, Any] | None:
    text, dec = raw.strip(), json.JSONDecoder()
    pos = 0
    while (idx := text.find("{", pos)) != -1:
        try:
            obj, end = dec.raw_decode(text, idx)
        except json.JSONDecodeError:
            pos = idx + 1
            continue
        pos = end
        if not isinstance(obj, dict):
            continue
        if obj.get("type") == "result" and depth == 0:
            return None if obj.get("is_error") else _extract_json(str(obj.get("result", "")), depth=1)
        if "verdict" in obj:
            return obj
    return None


def _call_anthropic(prompt: str, jpegs: list[Path], timeout: int) -> dict[str, Any]:
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    model = os.environ.get("AAS_ANTHROPIC_MODEL", "claude-sonnet-4-20250514")
    content: list[dict[str, Any]] = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(p.read_bytes()).decode()}}
        for p in jpegs[:4]
    ]
    content.append({"type": "text", "text": prompt})
    body = json.dumps({"model": model, "max_tokens": 1800, "messages": [{"role": "user", "content": content}]}).encode()
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=body,
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    txt = "".join(b.get("text", "") for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "text")
    parsed = _extract_json(txt)
    if not parsed:
        return {"verdict": "REJECT", "vision": "FAIL" if jpegs else "SKIPPED", "findings": [], "error": "malformed Anthropic JSON"}
    if not jpegs:
        parsed["vision"] = "SKIPPED"
    return parsed


def _call_openai_compat(prompt: str, jpegs: list[Path], timeout: int) -> dict[str, Any]:
    if os.environ.get("XAI_API_KEY"):
        key, url = os.environ["XAI_API_KEY"], "https://api.x.ai/v1/chat/completions"
        model = os.environ.get("AAS_XAI_MODEL", "grok-3")
    else:
        key, url = os.environ.get("OPENAI_API_KEY", ""), "https://api.openai.com/v1/chat/completions"
        model = os.environ.get("AAS_OPENAI_MODEL", "gpt-4o")
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}] + [
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64.b64encode(p.read_bytes()).decode('ascii')}"}}
        for p in jpegs[:4]
    ]
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": content}], "temperature": 0}).encode()
    req = urllib.request.Request(url, data=body, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    parsed = _extract_json(str(data["choices"][0]["message"]["content"]))
    if not parsed:
        return {"verdict": "REJECT", "vision": "FAIL" if jpegs else "SKIPPED", "findings": [], "error": "malformed OpenAI/xAI JSON"}
    if not jpegs:
        parsed["vision"] = "SKIPPED"
    return parsed


def _call_claude_cli(repo: Path, prompt: str, timeout: int) -> dict[str, Any]:
    cdir = _claude_config_dir(repo)
    with tempfile.TemporaryDirectory(prefix="aas-rev-") as tmp:
        env = {"TMPDIR": tmp, **({"CLAUDE_CONFIG_DIR": str(cdir)} if cdir else {})}
        drop = ("ANTHROPIC_API_KEY",) if cdir else ("ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR")
        cmd = [
            "claude", "-p", "--tools", "", "--strict-mcp-config",
            "--no-session-persistence", "--disable-slash-commands", "--output-format", "json",
        ]
        res = run_cmd(cmd, Path(tmp), env=env, drop_keys=drop, timeout=timeout, stdin_text=prompt)
    if res.returncode != 0:
        return {"verdict": "REJECT", "vision": "SKIPPED", "findings": [], "error": f"claude rc={res.returncode}"}
    parsed = _extract_json(res.stdout)
    if not parsed:
        return {"verdict": "REJECT", "vision": "SKIPPED", "findings": [], "error": "malformed claude JSON"}
    parsed["vision"] = "SKIPPED"
    return parsed


def _run_seat(repo: Path, provider: str, prompt: str, jpegs: list[Path], timeout: int) -> dict[str, Any]:
    try:
        if provider == "anthropic":
            return _call_anthropic(prompt, jpegs, timeout)
        if provider == "openai":
            return _call_openai_compat(prompt, jpegs, timeout)
        return _call_claude_cli(repo, prompt, timeout)
    except (
        urllib.error.URLError, subprocess.TimeoutExpired, json.JSONDecodeError,
        TimeoutError, OSError, KeyError, IndexError, TypeError, AttributeError, ValueError, UnicodeDecodeError,
    ) as exc:
        return {"verdict": "REJECT", "vision": "SKIPPED", "findings": [], "error": f"{provider}: {type(exc).__name__}"}


def _pick_providers() -> tuple[str, str, bool]:
    has_ant = bool(os.environ.get("ANTHROPIC_API_KEY"))
    has_oai = bool(os.environ.get("XAI_API_KEY") or os.environ.get("OPENAI_API_KEY"))
    if has_ant and has_oai:
        return "anthropic", "openai", True
    if has_ant:
        return "anthropic", "anthropic", False
    if has_oai:
        return "openai", "openai", False
    return "claude_cli", "claude_cli", False


def _safe_line(val: Any) -> int:
    m = re.search(r"\d+", str(val or ""))
    return int(m.group(0)) if m else 0


def _merge_seats(seats: list[dict[str, Any]]) -> dict[str, Any]:
    seen: set[tuple[str, int, str, str, str]] = set()
    merged, errors = [], []
    vision_rank, vision, any_reject = {"FAIL": 3, "PASS": 2, "SKIPPED": 1}, "SKIPPED", False
    for s in seats:
        if s.get("error"):
            errors.append(str(s["error"]))
        if str(s.get("verdict", "")).upper() != "PASS":
            any_reject = True
        v = str(s.get("vision", "SKIPPED")).upper()
        if vision_rank.get(v, 0) > vision_rank[vision]:
            vision = v
        raw_findings = s.get("findings")
        for f in (raw_findings if isinstance(raw_findings, list) else []):
            if not isinstance(f, dict):
                continue
            sev = str(f.get("severity") or "P2").upper()
            kind = str(f.get("kind", "")).upper()
            if kind == "HOLLOW_TEST" and sev not in ("P0", "P1"):
                sev = "P1"
            ln = _safe_line(f.get("line"))
            key = (str(f.get("file", "")), ln, sev, kind, str(f.get("msg", ""))[:60])
            if key not in seen:
                seen.add(key)
                merged.append({**f, "severity": sev, "line": ln})
    p2s = [f for f in merged if f["severity"] == "P2"]
    if len(p2s) >= 2:
        for f in p2s:
            f["severity"] = "P1"
    blocking = [f for f in merged if f["severity"] in ("P0", "P1")]
    ok = not errors and not any_reject and not blocking and vision != "FAIL"
    return {"ok": ok, "verdict": "PASS" if ok else "REJECT", "vision": vision, "findings": merged, "errors": errors, "seats": len(seats)}


def run_review(
    repo: Path, base_sha: str, head_sha: str, spec_text: str, cfg: RepoConfig, guard_res: dict[str, Any], jpegs: list[Path],
    *, panel: bool = False, single: bool = False, afk: bool = False, print_only: bool = False,
) -> dict[str, Any]:
    scoped = set(guard_res["prod_files"]) | set(guard_res["test_files"])
    diff_text, truncated = build_diff_packet(repo, base_sha, head_sha, scoped, ctx=8)
    ctx_label = "-U8" if not truncated else "-U3 (fallback)"
    if truncated:
        diff_text, truncated = build_diff_packet(repo, base_sha, head_sha, scoped, ctx=3)
    if truncated:
        return {"ok": False, "verdict": "REJECT", "vision": "SKIPPED", "findings": [], "errors": ["prod/test diff >120KB"]}
    extra = _extra_context(repo, head_sha, diff_text, guard_res["prod_files"], max(0, _DIFF_BUDGET - len(diff_text)))
    base_prompt = f"SPEC:\n{spec_text}\n\nDIFF_CONTEXT: {ctx_label}\nDIFF:\n{diff_text}\n\n{extra}\n\n{_SCHEMA_HINT}\n"
    if print_only:
        return {"ok": True, "verdict": "PRINT", "vision": "SKIPPED", "packet": base_prompt, "findings": [], "errors": []}
    lines = _count_diff_lines(repo, base_sha, head_sha, scoped)
    high_risk = any(match_path_pattern(f, pat) for f in guard_res["all_files"] for pat in cfg.high_risk_paths)
    eff_single = single and not afk
    want_panel = (not eff_single) and (
        panel or afk or cfg.finos_mode or high_risk or lines > 250 or len(guard_res["prod_files"]) > 6
    )
    p1, p2, cross = _pick_providers()
    prompt1, prompt2 = f"{_ROLE_PROMPTS[0]}\n\n{base_prompt}", f"{_ROLE_PROMPTS[1]}\n\n{base_prompt}"
    if want_panel and cross:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_run_seat, repo, p1, prompt1, jpegs, cfg.reviewer_timeout_sec)
            f2 = pool.submit(_run_seat, repo, p2, prompt2, [], cfg.reviewer_timeout_sec)
            seats = [f1.result(), f2.result()]
    elif want_panel:
        seats = [
            _run_seat(repo, p1, prompt1, jpegs, cfg.reviewer_timeout_sec),
            _run_seat(repo, p2, prompt2, [], cfg.reviewer_timeout_sec),
        ]
    else:
        s1 = _run_seat(repo, p1, prompt1, jpegs, cfg.reviewer_timeout_sec)
        seats = [s1]
        fs = s1.get("findings") if isinstance(s1.get("findings"), list) else []
        p2_cnt = sum(1 for f in fs if isinstance(f, dict) and str(f.get("severity") or "P2").upper() == "P2")
        if not eff_single and p2_cnt >= 2:
            seats.append(_run_seat(repo, p2, prompt2, [], cfg.reviewer_timeout_sec))
    return _merge_seats(seats)
