from __future__ import annotations

import fcntl
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import aas.afk as amod


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _init_repo(tmp: str) -> tuple[Path, str]:
    repo = Path(tmp) / "afkrepo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return repo, _git(repo, "rev-parse", "HEAD")


class TestAfkV2(unittest.TestCase):
    def test_lock_first_nonblocking_and_crash_recovery_ttl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            qdir = Path(tmp) / "afk"
            for sub in amod._DIRS:
                (qdir / sub).mkdir(parents=True)
            # Holding exclusive lock -> afk_cli exits 0 immediately without touching processing/
            (qdir / "processing" / "live.md").write_text("x", encoding="utf-8")
            with (qdir / "afk.lock").open("a+") as fh:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                rc = amod.afk_cli(["--queue-dir", str(qdir), "--poll-only"])
                self.assertEqual(rc, 0)
                self.assertTrue((qdir / "processing" / "live.md").exists())
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)

            # After lock released: stale processing/ -> blocked/ and >24h needs-approval -> blocked/
            stale_rec = {"id": "old-task", "head_sha": "a" * 40, "created_ts": time.time() - 90_000}
            (qdir / "needs-approval" / "old-task.json").write_text(json.dumps(stale_rec), encoding="utf-8")
            with mock.patch.object(amod, "notify_telegram") as n_mock:
                rc2 = amod.afk_cli(["--queue-dir", str(qdir), "--poll-only"])
            self.assertEqual(rc2, 0)
            self.assertTrue((qdir / "blocked" / "live.md").exists())
            self.assertTrue((qdir / "blocked" / "old-task.json").exists())
            n_mock.assert_called_once()

    def test_callback_packing_64b_collision_and_idempotent_approval(self) -> None:
        cb1 = amod._pack_cb("a", "2026-12-06_VeryLongRepoName_task_alpha", "1234567890abcdef" * 3)
        cb2 = amod._pack_cb("a", "2026-12-06_VeryLongRepoName_task_beta", "1234567890abcdef" * 3)
        self.assertLessEqual(len(cb1.encode("utf-8")), 64)
        self.assertEqual(len(cb1), 31)
        self.assertNotEqual(cb1, cb2)

        with tempfile.TemporaryDirectory() as tmp:
            repo, base = _init_repo(tmp)
            wt = amod.wt_new(repo, "ui-task", base)
            head_sha = amod.resolve_commit(wt, "HEAD")
            qdir = Path(tmp) / "afk"
            for sub in amod._DIRS:
                (qdir / sub).mkdir(parents=True)
            rec = {
                "id": "ui-task", "repo": str(repo), "slug": "ui-task", "wt": str(wt),
                "base_sha": base, "head_sha": head_sha, "summary": "ok", "created_ts": time.time(),
            }
            (qdir / "needs-approval" / "ui-task.json").write_text(json.dumps(rec), encoding="utf-8")
            updates = {"ok": True, "result": [
                # Wrong chat_id -> ignored
                {"update_id": 10, "callback_query": {"id": "c0", "message": {"chat": {"id": 999}}, "data": amod._pack_cb("a", "ui-task", head_sha)}},
                # Valid chat_id + duplicate double-tap -> only handled once
                {"update_id": 11, "callback_query": {"id": "c1", "message": {"chat": {"id": 123}}, "data": amod._pack_cb("a", "ui-task", head_sha)}},
                {"update_id": 12, "callback_query": {"id": "c2", "message": {"chat": {"id": 123}}, "data": amod._pack_cb("a", "ui-task", head_sha)}},
            ]}

            def fake_tg(method: str, payload: dict | None = None, **_kw: object) -> tuple[bool, object]:
                if method.startswith("getUpdates"):
                    return True, updates
                return True, {"ok": True}

            with mock.patch.dict(os.environ, {"AAS_TELEGRAM_BOT_TOKEN": "tok", "AAS_TELEGRAM_CHAT_ID": "123"}), \
                 mock.patch.object(amod, "_tg_call", side_effect=fake_tg), \
                 mock.patch.object(amod, "_open_pr", return_value=(True, "https://github.com/x/y/pull/1")) as pr_mock, \
                 mock.patch.object(amod, "notify_telegram"):
                handled = amod._poll_telegram(qdir)
            self.assertEqual(handled, 1)
            pr_mock.assert_called_once()
            self.assertTrue((qdir / "done" / "ui-task.json").exists())
            self.assertEqual(json.loads((qdir / "tg_offset.json").read_text())["offset"], 13)
            amod.wt_clean(repo, "ui-task", force=True)

    def test_inbox_rc3_visual_approval_and_loop_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base = _init_repo(tmp)
            qdir = Path(tmp) / "afk"
            for sub in amod._DIRS:
                (qdir / sub).mkdir(parents=True)
            img = Path(tmp) / "shot.jpg"
            img.write_bytes(b"\xff\xd8\xff\xe0jpeg")
            (qdir / "inbox" / "ui-1.md").write_text(
                f"repo: {repo}\nbase: main\nslug: ui-1\nauthor_cmd: true\n\nAC-1: Update button\n",
                encoding="utf-8",
            )
            verify_out = json.dumps({
                "verdict": "NEEDS_HUMAN_VISUAL", "exit_code": 3, "head_sha": base,
                "evidence_jpegs": [str(img)], "summary": "guard=True tests=True ev=True rev=PASS",
            })
            fake_verify = subprocess.CompletedProcess([], 3, verify_out, "")
            with mock.patch.object(amod, "run_cmd", return_value=fake_verify), \
                 mock.patch.object(amod, "_send_approval") as send_mock:
                did = amod._process_one_inbox(qdir)
            self.assertTrue(did)
            send_mock.assert_called_once()
            rec = json.loads((qdir / "needs-approval" / "ui-1.json").read_text())
            self.assertEqual(rec["reason"], "NEEDS_HUMAN_VISUAL")
            self.assertEqual(rec["evidence_jpegs"], [str(img)])
            amod.wt_clean(repo, "ui-1", force=True)

            # Loop detection: unchanged patch-id + tree on round 2 breaks immediately to blocked/
            (qdir / "inbox" / "loop-1.md").write_text(
                f"repo: {repo}\nbase: main\nslug: loop-1\nmax_rounds: 3\nauthor_cmd: true\n\nAC-1: fix\n",
                encoding="utf-8",
            )
            fake_fail = subprocess.CompletedProcess([], 1, json.dumps({"summary": "tests failed"}), "")
            with mock.patch.object(amod, "run_cmd", return_value=fake_fail) as rc_mock, \
                 mock.patch.object(amod, "notify_telegram") as n_mock:
                amod._process_one_inbox(qdir)
            # Round 1 runs author + verify (2 calls); round 2 runs author then hits duplicate fp before verify (3 calls total)
            self.assertEqual(rc_mock.call_count, 3)
            self.assertTrue((qdir / "blocked" / "loop-1.md").exists())
            self.assertIn("loop detected", n_mock.call_args[0][0])
            amod.wt_clean(repo, "loop-1", force=True)

            # _parse_task preserves AC-1: in spec even with no blank line
            tfile = qdir / "inbox" / "ac-check.md"
            tfile.write_text("repo: /tmp/r\nAC-1: keep me\n", encoding="utf-8")
            parsed = amod._parse_task(tfile)
            self.assertIn("AC-1: keep me", parsed["spec"])

            # Shared-bot mode drains tg_callbacks/*.json without calling getUpdates (zero 409)
            wt2 = amod.wt_new(repo, "shared-1", base)
            sha2 = amod.resolve_commit(wt2, "HEAD")
            (qdir / "needs-approval" / "shared-1.json").write_text(json.dumps({
                "id": "shared-1", "repo": str(repo), "slug": "shared-1", "wt": str(wt2),
                "base_sha": base, "head_sha": sha2, "summary": "ok", "created_ts": time.time(),
            }), encoding="utf-8")
            (qdir / "tg_callbacks" / "100.json").write_text(json.dumps({
                "callback_query": {"id": "s1", "message": {"chat": {"id": 123}, "message_id": 77, "text": "Task"}, "data": amod._pack_cb("r", "shared-1", sha2)}
            }), encoding="utf-8")
            tg_methods: list[str] = []
            def fake_shared_tg(method: str, *_a: object, **_kw: object) -> tuple[bool, dict]:
                assert not method.startswith("getUpdates"), "must not poll getUpdates"
                tg_methods.append(method)
                return True, {"ok": True}
            with mock.patch.dict(os.environ, {"AAS_TELEGRAM_BOT_TOKEN": "t", "AAS_TELEGRAM_CHAT_ID": "123", "AAS_TELEGRAM_SHARED_BOT": "1"}), \
                 mock.patch.object(amod, "_tg_call", side_effect=fake_shared_tg), \
                 mock.patch.object(amod, "notify_telegram"):
                self.assertEqual(amod._poll_telegram(qdir), 1)
            self.assertIn("editMessageText", tg_methods)
            self.assertFalse((qdir / "tg_callbacks" / "100.json").exists())
            self.assertTrue((qdir / "blocked" / "shared-1.json").exists())


if __name__ == "__main__":
    unittest.main()
