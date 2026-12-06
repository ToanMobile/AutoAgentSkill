from __future__ import annotations
import argparse, contextlib, fcntl, hashlib, json, os, re, shlex, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path
from typing import Any
from ._util import AAS_HOME, notify_telegram, read_json, resolve_commit, run_cmd, run_git
from .review import _claude_config_dir
from .worktree import wt_clean, wt_new
_TTL_SEC, _META_KEYS = 86_400, {"repo", "base", "slug", "max_rounds", "author_cmd"}
_DIRS = ("inbox", "processing", "done", "needs-approval", "blocked", "vision", "tg_callbacks")
_GIT_ID = ["-c", "user.name=aas-afk", "-c", "user.email=aas-afk@local"]
def _atomic_json(path: Path, data: Any) -> None:
    (tmp := path.with_suffix(f"{path.suffix}.tmp.{os.getpid()}")).write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)
def _tg_call(method: str, payload: dict[str, Any] | None = None, *, multipart: tuple[bytes, str] | None = None) -> tuple[bool, Any]:
    tok = os.environ.get("AAS_TELEGRAM_BOT_TOKEN", "")
    if not tok:
        return False, "missing AAS_TELEGRAM_BOT_TOKEN"
    url = f"https://api.telegram.org/bot{tok}/{method}"
    data = multipart[0] if multipart else (json.dumps(payload).encode("utf-8") if payload is not None else None)
    hdrs = {"Content-Type": multipart[1] if multipart else "application/json"} if data is not None else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=hdrs), timeout=10) as resp:
            return resp.status == 200, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError) as exc:
        return False, type(exc).__name__
def _send_photo(chat_id: str, jpeg: Path, caption: str) -> bool:
    if not jpeg.is_file():
        return False
    b = f"aas-{hashlib.sha256(f'{time.time()}-{jpeg.name}'.encode()).hexdigest()[:16]}"
    head = (
        f'--{b}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat_id}\r\n'
        f'--{b}\r\nContent-Disposition: form-data; name="caption"\r\n\r\n{caption[:900]}\r\n'
        f'--{b}\r\nContent-Disposition: form-data; name="photo"; filename="{jpeg.name}"\r\nContent-Type: image/jpeg\r\n\r\n'
    )
    mp = (head.encode() + jpeg.read_bytes() + f"\r\n--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}")
    return _tg_call("sendPhoto", multipart=mp)[0]
def _pack_cb(action: str, task_id: str, head_sha: str) -> str:
    return f"{action}:{hashlib.sha256(task_id.encode('utf-8')).hexdigest()[:16]}:{head_sha[:12]}"
def _send_approval(rec: dict[str, Any]) -> None:
    cid = os.environ.get("AAS_TELEGRAM_CHAT_ID", "")
    if not cid:
        return
    tid, sha = str(rec["id"]), str(rec["head_sha"])
    for img in (rec.get("evidence_jpegs") or [])[:4]:
        _send_photo(cid, Path(img), f"AAS visual [{tid}] @{sha[:8]}")
    b1 = {"text": "✅ Duyệt (Tạo PR)", "callback_data": _pack_cb("a", tid, sha)}
    b2 = {"text": "❌ Từ chối (Hủy)", "callback_data": _pack_cb("r", tid, sha)}
    txt = f"AAS cần duyệt [{tid}] ({rec.get('reason', '')})\nRepo: {Path(rec['repo']).name}@{sha[:8]}\n{rec.get('summary', '')}"
    _tg_call("sendMessage", {"chat_id": cid, "text": txt[:4000], "reply_markup": {"inline_keyboard": [[b1, b2]]}})
def _open_pr(wt: Path, slug: str, title: str, body: str) -> tuple[bool, str]:
    try:
        push = run_git(wt, ["push", "-u", "origin", f"aas/{slug}"], timeout=120)
        if push.returncode != 0:
            return False, f"git push failed: {push.stderr.strip()[:200]}"
        pr = run_cmd(["gh", "pr", "create", "--title", title[:120], "--body", body[:3500]], wt, timeout=60)
        return (True, pr.stdout.strip()) if pr.returncode == 0 else (False, f"gh pr failed: {pr.stderr.strip()[:200]}")
    except (subprocess.TimeoutExpired, OSError) as exc:
        return False, f"PR error: {type(exc).__name__}"
def _finish_pr(qdir: Path, proc: Path, wt: Path, slug: str, tid: str, summary: str) -> tuple[bool, str]:
    pr_ok, info = _open_pr(wt, slug, f"feat(afk): {tid}", summary)
    os.rename(proc, qdir / ("done" if pr_ok else "blocked") / proc.name)
    notify_telegram(f"AAS AFK {'PR ready' if pr_ok else 'PR failed'} [{tid}]: {info}")
    return pr_ok, info
def _parse_task(path: Path) -> dict[str, Any]:
    lines, meta, body_start = path.read_text(encoding="utf-8").splitlines(), {}, 0
    for idx, ln in enumerate(lines):
        k, sep, v = ln.partition(":")
        if sep and k.strip().lower() in _META_KEYS:
            meta[k.strip().lower()] = v.strip()
        else:
            body_start = idx + (0 if ln.strip() else 1)
            break
    slug = re.sub(r"\.{2,}", "-", re.sub(r"[^A-Za-z0-9._-]+", "-", meta.get("slug") or path.stem))[:48].strip("._-") or "task"
    return {
        "id": path.stem, "repo": meta.get("repo", ""), "base": meta.get("base") or "main", "slug": slug,
        "max_rounds": max(1, int(meta["max_rounds"]) if meta.get("max_rounds", "").isdigit() else 3),
        "author_cmd": meta.get("author_cmd", ""), "spec": "\n".join(lines[body_start:]).strip() or path.read_text(encoding="utf-8"),
    }
def _patch_fp(wt: Path, base_sha: str) -> str:
    diff = run_git(wt, ["diff", f"{base_sha}..HEAD"]).stdout
    out = subprocess.run(["git", "patch-id", "--stable"], input=diff, capture_output=True, text=True, timeout=30).stdout
    return f"{(out.split() or [''])[0]}:{run_git(wt, ['rev-parse', 'HEAD^{tree}']).stdout.strip()}"
def _recover_and_expire(qdir: Path) -> None:
    now = time.time()
    [os.rename(p, qdir / "blocked" / p.name) for p in sorted((qdir / "processing").iterdir()) if p.is_file()]
    for p in sorted((qdir / "needs-approval").glob("*.json")):
        rec = read_json(p, {})
        if not isinstance(rec, dict) or now - float(rec.get("created_ts", 0)) <= _TTL_SEC:
            continue
        with contextlib.suppress(FileNotFoundError):
            os.rename(p, qdir / "blocked" / p.name)
            with contextlib.suppress(Exception):
                if rec.get("repo") and rec.get("slug"):
                    wt_clean(Path(rec["repo"]), str(rec["slug"]), force=True)
            notify_telegram(f"AAS AFK expired (>24h TTL): {rec.get('id', p.stem)}")
def _edit_status(cid: str, cb: dict[str, Any], status: str) -> None:
    msg = cb.get("message") if isinstance(cb.get("message"), dict) else {}
    if (mid := msg.get("message_id")) and isinstance(msg.get("text"), str):
        body = f"{msg['text'].split(chr(10) + chr(10) + '📌 ')[0][:3700]}\n\n📌 {status}"[:4000]
        _tg_call("editMessageText", {"chat_id": cid, "message_id": mid, "text": body, "reply_markup": {"inline_keyboard": []}})
def _handle_cb(qdir: Path, cid: str, cb: dict[str, Any], parts: list[str]) -> bool:
    hits = [
        (jf, r) for jf in sorted((qdir / "needs-approval").glob("*.json")) for r in [read_json(jf, {})]
        if isinstance(r, dict) and hashlib.sha256(str(r.get("id", "")).encode()).hexdigest()[:16] == parts[1]
        and str(r.get("head_sha", "")).startswith(parts[2])
    ]
    if len(hits) != 1:
        _edit_status(cid, cb, f"{'✅ Đã duyệt' if parts[0] == 'a' else '❌ Đã từ chối'} · AAS đã nhận (không còn task chờ)")
        return False
    src, rec = hits[0]
    proc = qdir / "processing" / src.name
    with contextlib.suppress(FileNotFoundError):
        os.rename(src, proc)
    if not proc.exists():
        return False
    wt, repo, slug = Path(rec["wt"]), Path(rec["repo"]), str(rec["slug"])
    if parts[0] == "r":
        with contextlib.suppress(Exception):
            wt_clean(repo, slug, force=True)
        os.rename(proc, qdir / "blocked" / src.name)
        _edit_status(cid, cb, "❌ Đã từ chối & dọn worktree")
        notify_telegram(f"AAS AFK rejected & cleaned: {rec['id']}")
    elif wt.is_dir() and run_git(wt, ["rev-parse", "HEAD"]).stdout.strip() == rec["head_sha"]:
        pr_ok, info = _finish_pr(qdir, proc, wt, slug, str(rec["id"]), str(rec.get("summary", "")))
        _edit_status(cid, cb, f"✅ Đã duyệt · {info}" if pr_ok else f"⚠️ Tạo PR lỗi: {info[:120]}")
    else:
        os.rename(proc, qdir / "blocked" / src.name)
        _edit_status(cid, cb, "⚠️ Bị chặn (HEAD đã thay đổi)")
        notify_telegram(f"AAS AFK blocked (HEAD mismatch): {rec['id']}")
        return False
    return True
def _iter_updates(qdir: Path, shared: bool, offset: int) -> list[tuple[Path | None, dict[str, Any]]]:
    if not shared:
        ok, data = _tg_call(f"getUpdates?timeout=0&offset={offset}")
        return [(None, u) for u in (data.get("result") or []) if isinstance(u, dict)] if ok and isinstance(data, dict) else []
    files = sorted((qdir / "tg_callbacks").glob("*.json"))
    out = [(jf, obj) for jf in files if isinstance(obj := read_json(jf, None), dict)]
    [jf.unlink(missing_ok=True) for jf in files if jf not in {x[0] for x in out}]
    return out
def _poll_telegram(qdir: Path) -> int:
    cid, shared = os.environ.get("AAS_TELEGRAM_CHAT_ID", ""), os.environ.get("AAS_TELEGRAM_SHARED_BOT") == "1"
    if not cid or not os.environ.get("AAS_TELEGRAM_BOT_TOKEN"):
        return 0
    off_path, handled = qdir / "tg_offset.json", 0
    offset = int((read_json(off_path, {}) or {}).get("offset", 0))
    for cb_file, upd in _iter_updates(qdir, shared, offset):
        if not shared:
            offset = max(offset, int(upd.get("update_id", 0)) + 1)
            _atomic_json(off_path, {"offset": offset})
        cb = upd.get("callback_query")
        if isinstance(cb, dict) and str(((cb.get("message") or {}).get("chat") or {}).get("id", "")) == str(cid):
            if not shared:
                _tg_call("answerCallbackQuery", {"callback_query_id": cb.get("id", "")})
            parts = str(cb.get("data", "")).split(":")
            if len(parts) == 3 and parts[0] in ("a", "r") and len(parts[1]) == 16 and len(parts[2]) == 12:
                handled += int(_handle_cb(qdir, cid, cb, parts))
        if cb_file is not None:
            cb_file.unlink(missing_ok=True)
    return handled
def _run_author(wt: Path, task: dict[str, Any], feedback: str) -> int:
    prompt = f"Task: {task['id']}\n\nSPEC:\n{task['spec']}\n" + (f"\nFeedback:\n{feedback}\nFix root cause." if feedback else "")
    if task["author_cmd"]:
        return run_cmd(shlex.split(task["author_cmd"]), wt, timeout=600, stdin_text=prompt).returncode
    env, drop = ({"CLAUDE_CONFIG_DIR": str(cdir)}, ()) if (cdir := _claude_config_dir(wt)) else ({}, ("CLAUDE_CONFIG_DIR",))
    return run_cmd(["claude", "-p", "--no-session-persistence"], wt, env=env, drop_keys=drop, timeout=600, stdin_text=prompt).returncode
def _verify_cmd(wt: Path, base_sha: str, spec_file: Path, vdir: Path) -> list[str]:
    boot = "import runpy,sys;sys.path[:0]=[sys.argv[1]];sys.argv=['aas',*sys.argv[2:]];runpy.run_module('aas.verify',run_name='__main__')"
    return [sys.executable, "-I", "-B", "-c", boot, str(Path(__file__).resolve().parent.parent), "verify",
            "--repo", str(wt), "--base", base_sha, "--spec", str(spec_file), "--vision-dir", str(vdir), "--afk", "--json"]
def _parse_verify_json(stdout: str, stderr: str) -> dict[str, Any]:
    with contextlib.suppress(json.JSONDecodeError):
        if (idx := stdout.find("{")) != -1 and isinstance(obj := json.loads(stdout[idx:]), dict):
            return obj
    return {"summary": (stderr or stdout)[:300]}
def _process_one_inbox(qdir: Path) -> bool:
    if not (items := sorted(p for p in (qdir / "inbox").glob("*.md") if p.is_file())):
        return False
    proc = qdir / "processing" / items[0].name
    with contextlib.suppress(FileNotFoundError):
        os.rename(items[0], proc)
    if not proc.exists():
        return False
    task, feedback = {"id": proc.stem}, ""
    try:
        task = _parse_task(proc)
        repo = Path(task["repo"]).resolve() if task["repo"] else Path.cwd().resolve()
        base_sha, wt = resolve_commit(repo, task["base"]), wt_new(repo, task["slug"], task["base"])
        vdir, seen_fp = qdir / "vision" / task["id"], set()
        vdir.mkdir(parents=True, exist_ok=True)
        (spec_file := vdir / "spec.md").write_text(task["spec"], encoding="utf-8")
        for _ in range(task["max_rounds"]):
            _run_author(wt, task, feedback)
            if run_git(wt, ["status", "--porcelain"]).stdout.strip():
                run_git(wt, ["add", "-A"])
                if (c_res := run_git(wt, [*_GIT_ID, "commit", "-m", f"chore(afk): {task['id']}"])).returncode != 0:
                    feedback = f"git commit failed: {c_res.stderr[:200]}"
                    break
            if (fp := _patch_fp(wt, base_sha)) in seen_fp:
                feedback = "loop detected (duplicate patch-id + tree)"
                break
            seen_fp.add(fp)
            res = run_cmd(_verify_cmd(wt, base_sha, spec_file, vdir), wt, timeout=600)
            data = _parse_verify_json(res.stdout, res.stderr)
            if res.returncode == 0:
                _finish_pr(qdir, proc, wt, task["slug"], task["id"], str(data.get("summary", "")))
                return True
            if res.returncode == 3 and (data.get("evidence_jpegs") or []):
                rec = {
                    "id": task["id"], "repo": str(repo), "slug": task["slug"], "wt": str(wt), "base_sha": base_sha,
                    "head_sha": data.get("head_sha") or resolve_commit(wt, "HEAD"), "evidence_jpegs": data["evidence_jpegs"],
                    "summary": str(data.get("summary", "")), "reason": "NEEDS_HUMAN_VISUAL", "created_ts": time.time(),
                }
                _atomic_json(qdir / "needs-approval" / f"{task['id']}.json", rec)
                proc.unlink(missing_ok=True)
                _send_approval(rec)
                return True
            feedback = str(data.get("summary", res.stderr[:400]))
    except Exception as exc:
        feedback = f"{type(exc).__name__}: {exc}"
    if proc.exists():
        os.rename(proc, qdir / "blocked" / proc.name)
    notify_telegram(f"AAS AFK blocked [{task['id']}]: {feedback[:300]}")
    return True
def afk_cli(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="aas afk")
    ap.add_argument("--queue-dir", default=str(AAS_HOME / "afk"))
    [ap.add_argument(f, action="store_true") for f in ("--poll-only", "--once")]
    args = ap.parse_args(argv)
    qdir = Path(args.queue_dir).resolve()
    [(qdir / sub).mkdir(parents=True, exist_ok=True) for sub in _DIRS]
    with (qdir / "afk.lock").open("a+", encoding="utf-8") as fh:
        for i in range(5 if args.poll_only else 1):
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                time.sleep(0.15) if (args.poll_only and i < 4) else None
                continue
            try:
                _recover_and_expire(qdir)
                _poll_telegram(qdir)
                while not args.poll_only and _process_one_inbox(qdir) and not args.once:
                    pass
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            break
    return 0
