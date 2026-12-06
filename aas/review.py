from __future__ import annotations

import base64
import concurrent.futures
import json
import os
import re
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from ._util import run_cmd, run_git
from .config import RepoConfig, main_repo_root
from .guard import match_path_pattern

_ACCOUNT_ALIASES = {
    "finos_toan": "finos",
    "finos_linh": "finos_team",
    "finos_toan_max": "max",
    "finos_lua": "finos_lua",
}
_ACCT_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_DIFF_BUDGET = 120_000
_ROLE_PROMPTS = (
    "Role 1 (AC / Logic / Hollow-Test): Verify every AC against the diff. Flag hollow tests (HOLLOW_TEST) as P1.",
    "Role 2 (Security / Edge-case / Regression): Audit security, crash/race risks, and regressions outside the happy path.",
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
        acct = str(json.loads(cfg_path.read_text(encoding="utf-8")).get("account", "")).strip()
    except (OSError, json.JSONDecodeError):
        return None
    if not acct or not _ACCT_RE.match(acct):
        return None
    mapped = _ACCOUNT_ALIASES.get(acct, acct)
    cand = Path.home() / f".claude-{mapped}"
    return cand if cand.is_dir() else None


def _count_diff_lines(repo: Path, base_sha: str, head_sha: str, scoped: set[str]) -> int:
    res = run_git(repo, ["diff", "--numstat", "-z", "--no-renames", f"{base_sha}..{head_sha}"], text=False)
    total = 0
    for rec in res.stdout.split(b"\x00"):
        parts = rec.decode("utf-8", errors="replace").split("\t")
        if len(parts) == 3 and parts[0] != "-" and parts[1] != "-" and parts[2] in scoped:
            total += int(parts[0]) + int(parts[1])
    return total


def build_diff_packet(repo: Path, base_sha: str, head_sha: str, scoped: set[str]) -> tuple[str, bool]:
    raw = run_git(repo, ["diff", "-U3", "--no-renames", f"{base_sha}..{head_sha}"]).stdout
    chunks = re.split(r"(?=^diff --git )", raw, flags=re.M)
    pri: list[tuple[int, str, str]] = []
    for ch in chunks:
        if not ch.strip():
            continue
        m = re.match(r"diff --git a/.+? b/(.+)", ch.splitlines()[0])
        fpath = m.group(1) if m else ""
        pri.append((0 if fpath in scoped else 1, fpath, ch))
    pri.sort(key=lambda x: (x[0], x[1]))
    out: list[str] = []
    used = 0
    prod_test_truncated = False
    for rank, _, ch in pri:
        if used + len(ch) <= _DIFF_BUDGET:
            out.append(ch)
            used += len(ch)
        else:
            if rank == 0:
                prod_test_truncated = True
            break
    return "".join(out), prod_test_truncated


def _extract_json(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            if obj.get("type") == "result":
                if obj.get("is_error"):
                    return None
                return _extract_json(str(obj.get("result", "")))
            if "verdict" in obj:
                return obj
    except json.JSONDecodeError:
        pass
    for m in re.finditer(r"\{[\s\S]*\}", text):
        try:
            cand = json.loads(m.group(0))
            if isinstance(cand, dict) and "verdict" in cand:
                return cand
        except json.JSONDecodeError:
            continue
    return None


def _call_anthropic(prompt: str, jpegs: list[Path], timeout: int) -> dict[str, Any]:
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    model = os.environ.get("AAS_ANTHROPIC_MODEL", "claude-sonnet-4-20250514")
    content: list[dict[str, Any]] = []
    for img in jpegs[:4]:
        b64 = base64.b64encode(img.read_bytes()).decode("ascii")
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}})
    content.append({"type": "text", "text": prompt})
    body = json.dumps({"model": model, "max_tokens": 1800, "messages": [{"role": "user", "content": content}]}).encode()
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=body,
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    txt = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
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
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for img in jpegs[:4]:
        b64 = base64.b64encode(img.read_bytes()).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": content}], "temperature": 0}).encode()
    req = urllib.request.Request(url, data=body, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    txt = str(data["choices"][0]["message"]["content"])
    parsed = _extract_json(txt)
    if not parsed:
        return {"verdict": "REJECT", "vision": "FAIL" if jpegs else "SKIPPED", "findings": [], "error": "malformed OpenAI/xAI JSON"}
    if not jpegs:
        parsed["vision"] = "SKIPPED"
    return parsed


def _call_claude_cli(repo: Path, prompt: str, timeout: int) -> dict[str, Any]:
    cdir = _claude_config_dir(repo)
    with tempfile.TemporaryDirectory(prefix="aas-rev-") as tmp:
        env: dict[str, str] = {"TMPDIR": tmp}
        if cdir:
            env["CLAUDE_CONFIG_DIR"] = str(cdir)
        cmd = [
            "claude", "-p", "--tools", "", "--strict-mcp-config",
            "--no-session-persistence", "--disable-slash-commands", "--output-format", "json",
        ]
        saved = os.environ.pop("ANTHROPIC_API_KEY", None)
        try:
            res = run_cmd(cmd, Path(tmp), env=env, timeout=timeout, stdin_text=prompt)
        finally:
            if saved is not None:
                os.environ["ANTHROPIC_API_KEY"] = saved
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
    except (urllib.error.URLError, TimeoutError, OSError, KeyError, IndexError) as exc:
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


def _merge_seats(seats: list[dict[str, Any]]) -> dict[str, Any]:
    seen: set[tuple[str, int, str]] = set()
    merged: list[dict[str, Any]] = []
    errors: list[str] = []
    vision_rank = {"FAIL": 3, "PASS": 2, "SKIPPED": 1}
    vision = "SKIPPED"
    any_reject = False
    for s in seats:
        if s.get("error"):
            errors.append(str(s["error"]))
        if str(s.get("verdict", "")).upper() != "PASS":
            any_reject = True
        v = str(s.get("vision", "SKIPPED")).upper()
        if vision_rank.get(v, 0) > vision_rank[vision]:
            vision = v
        for f in s.get("findings") or []:
            sev = str(f.get("severity", "P2")).upper()
            if str(f.get("kind", "")).upper() == "HOLLOW_TEST" and sev == "P2":
                sev = "P1"
            key = (str(f.get("file", "")), int(f.get("line", 0) or 0), sev)
            if key not in seen:
                seen.add(key)
                merged.append({**f, "severity": sev})
    p2s = [f for f in merged if f["severity"] == "P2"]
    if len(p2s) >= 2:
        for f in p2s:
            f["severity"] = "P1"
    blocking = [f for f in merged if f["severity"] in ("P0", "P1")]
    ok = not errors and not any_reject and not blocking and vision != "FAIL"
    return {
        "ok": ok,
        "verdict": "PASS" if ok else "REJECT",
        "vision": vision,
        "findings": merged,
        "errors": errors,
        "seats": len(seats),
    }


def run_review(
    repo: Path,
    base_sha: str,
    head_sha: str,
    spec_text: str,
    cfg: RepoConfig,
    guard_res: dict[str, Any],
    jpegs: list[Path],
    *,
    panel: bool = False,
    single: bool = False,
    afk: bool = False,
    print_only: bool = False,
) -> dict[str, Any]:
    scoped = set(guard_res["prod_files"]) | set(guard_res["test_files"])
    diff_text, truncated = build_diff_packet(repo, base_sha, head_sha, scoped)
    if truncated:
        return {"ok": False, "verdict": "REJECT", "vision": "SKIPPED", "findings": [], "errors": ["prod/test diff >120KB"]}
    base_prompt = f"SPEC:\n{spec_text}\n\nDIFF:\n{diff_text}\n\n{_SCHEMA_HINT}\n"
    if print_only:
        return {"ok": True, "verdict": "PRINT", "vision": "SKIPPED", "packet": base_prompt, "findings": [], "errors": []}
    lines = _count_diff_lines(repo, base_sha, head_sha, scoped)
    high_risk = any(
        match_path_pattern(f, pat)
        for f in guard_res["all_files"]
        for pat in cfg.high_risk_paths
    )
    eff_single = single and not afk
    want_panel = (not eff_single) and (
        panel or afk or cfg.finos_mode or high_risk or lines > 250 or len(guard_res["prod_files"]) > 6
    )
    p1, p2, cross = _pick_providers()
    prompt1 = f"{_ROLE_PROMPTS[0]}\n\n{base_prompt}"
    prompt2 = f"{_ROLE_PROMPTS[1]}\n\n{base_prompt}"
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
        p2_cnt = sum(1 for f in (s1.get("findings") or []) if str(f.get("severity", "")).upper() == "P2")
        if not eff_single and p2_cnt >= 2:
            seats.append(_run_seat(repo, p2, prompt2, [], cfg.reviewer_timeout_sec))
    return _merge_seats(seats)
