from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import aas.review as rmod
import aas.verify as vmod
from aas.config import RepoConfig
from aas.guard_hook import evaluate_event


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _init_repo(tmp: str) -> tuple[Path, str]:
    repo = Path(tmp) / "revrepo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    (repo / "src/a.py").write_text("def f(): return 1\n", encoding="utf-8")
    (repo / "tests/test_a.py").write_text(
        "import unittest\nfrom src.a import f\nclass T(unittest.TestCase):\n"
        "    def test_f(self): self.assertEqual(f(), 1)\n",
        encoding="utf-8",
    )
    (repo / "verify.toml").write_text(
        f'test_cmd = ["{sys.executable}", "-B", "-m", "unittest", "discover", "-s", "tests"]\n'
        'prod_roots = ["src/"]\ntest_roots = ["tests/"]\nskip_base_run = true\n',
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


class TestReviewAndVerifyV2(unittest.TestCase):
    def test_auto_panel_triggers_and_sequential_zero_dollar(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base = _init_repo(tmp)
            (repo / "src/a.py").write_text("def f(): return 2\n", encoding="utf-8")
            (repo / "tests/test_a.py").write_text(
                "import unittest\nfrom src.a import f\nclass T(unittest.TestCase):\n"
                "    def test_f(self): self.assertEqual(f(), 2)\n",
                encoding="utf-8",
            )
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "chg")
            head = _git(repo, "rev-parse", "HEAD")
            guard_res = {"prod_files": ["src/a.py"], "test_files": ["tests/test_a.py"], "all_files": ["src/a.py", "tests/test_a.py"]}
            calls: list[str] = []

            def fake_seat(_r: Path, prov: str, prompt: str, jpegs: list[Path], _t: int) -> dict:
                calls.append(prov)
                return {"verdict": "PASS", "vision": "PASS" if jpegs else "SKIPPED", "findings": []}

            with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(rmod, "_run_seat", side_effect=fake_seat):
                # Small interactive diff -> 1 seat
                r1 = rmod.run_review(repo, base, head, "AC-1", RepoConfig(), guard_res, [])
                self.assertEqual(r1["seats"], 1)
                self.assertTrue(r1["ok"])
                # finos_mode -> auto 2 seats; afk overrides single
                r2 = rmod.run_review(repo, base, head, "AC-1", RepoConfig(finos_mode=True), guard_res, [], single=True, afk=True)
                self.assertEqual(r2["seats"], 2)
                # Vision FAIL > PASS > SKIPPED
                merged = rmod._merge_seats([
                    {"verdict": "PASS", "vision": "PASS", "findings": []},
                    {"verdict": "PASS", "vision": "SKIPPED", "findings": []},
                ])
                self.assertEqual(merged["vision"], "PASS")
                self.assertTrue(merged["ok"])

    def test_claude_envelope_and_profile_alias_map(self) -> None:
        inner = json.dumps({"verdict": "PASS", "vision": "SKIPPED", "findings": []})
        env_ok = json.dumps({"type": "result", "is_error": False, "result": f"```json\n{inner}\n```"})
        parsed = rmod._extract_json(env_ok)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["verdict"], "PASS")
        self.assertIsNone(rmod._extract_json(json.dumps({"type": "result", "is_error": True, "result": inner})))
        self.assertEqual(rmod._ACCOUNT_ALIASES["finos_toan"], "finos")
        self.assertEqual(rmod._ACCOUNT_ALIASES["finos_linh"], "finos_team")
        self.assertEqual(rmod._ACCOUNT_ALIASES["finos_toan_max"], "max")

    def test_exit_precedence_and_json_error_contract(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base = _init_repo(tmp)
            # Dirty tree -> Exit 2 JSON
            (repo / "dirty.txt").write_text("x", encoding="utf-8")
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                rc = vmod.main(["verify", "--repo", str(repo), "--base", base, "--json"])
            self.assertEqual(rc, 2)
            out = json.loads(buf.getvalue())
            self.assertEqual(out["exit_code"], 2)
            self.assertIn("DIRTY-TREE", out["summary"])

            # Mutually exclusive --panel --single with --json -> Exit 2 valid JSON
            buf2 = io.StringIO()
            with mock.patch("sys.stdout", buf2):
                with self.assertRaises(SystemExit) as cm:
                    vmod.main(["verify", "--panel", "--single", "--json"])
            self.assertEqual(cm.exception.code, 2)
            self.assertEqual(json.loads(buf2.getvalue())["verdict"], "ERROR")

    def test_guard_hook_parent_walk_and_tmp_whitelist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, _ = _init_repo(tmp)
            # Direct write to nested non-existent subdir on main -> blocked
            ok, reason = evaluate_event({
                "tool_name": "Write",
                "cwd": str(repo),
                "tool_input": {"file_path": "newdir/sub/file.py"},
            })
            self.assertFalse(ok)
            self.assertIn("main", reason)
            # /tmp/aas-* whitelist allowed even when cwd is main repo
            ok_tmp, _ = evaluate_event({
                "tool_name": "Write",
                "cwd": str(repo),
                "tool_input": {"file_path": "/tmp/aas-spec-demo.md"},
            })
            self.assertTrue(ok_tmp)
            # aas wt clean --force and git commit -m "fix -f" allowed; git push -u origin main blocked
            ok_wt, _ = evaluate_event({"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": "aas wt clean demo --force"}})
            ok_msg, _ = evaluate_event({"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": 'git commit -m "fix -f"'}})
            ok_git, _ = evaluate_event({"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": "git push --force origin x"}})
            ok_main, _ = evaluate_event({"tool_name": "Bash", "cwd": str(repo), "tool_input": {"command": "git push -u origin main"}})
            self.assertTrue(ok_wt)
            self.assertTrue(ok_msg)
            self.assertFalse(ok_git)
            self.assertFalse(ok_main)

            # _extract_json with prose braces + _merge_seats with range line "10-15"
            prose = 'Check {foo} then {"verdict":"PASS","vision":"SKIPPED","findings":[{"severity":"P2","kind":"HOLLOW_TEST","file":"a.py","line":"10-15","msg":"x"}]} end'
            ex = rmod._extract_json(prose)
            self.assertIsNotNone(ex)
            merged = rmod._merge_seats([ex])
            self.assertFalse(merged["ok"])
            self.assertEqual(merged["findings"][0]["severity"], "P1")
            self.assertEqual(merged["findings"][0]["line"], 10)


if __name__ == "__main__":
    unittest.main()
