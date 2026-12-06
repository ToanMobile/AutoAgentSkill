from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import aas._util as util
import aas.tests as tmod
from aas.config import RepoConfig


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _init_py_repo(tmp: str) -> tuple[Path, str]:
    repo = Path(tmp) / "pyrepo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    (repo / "src/calc.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
    (repo / "tests/test_calc.py").write_text(
        "import unittest\nfrom src.calc import add\nclass T(unittest.TestCase):\n"
        "    def test_zero(self): self.assertEqual(add(0, 0), 0)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


class TestTestsV2(unittest.TestCase):
    def test_junit_stale_and_nunit_failed_states(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            xml = repo / "res.xml"
            xml.write_text('<test-run total="3" failed="0" inconclusive="0" skipped="0" result="Failed:Cancelled"/>', encoding="utf-8")
            now = time.time()
            res = tmod._parse_xml_reports(repo, ["*.xml"], now - 0.1)
            self.assertTrue(res["ok"])
            self.assertEqual(res["errors"], 1)

            os.utime(xml, (now - 100, now - 100))
            stale = tmod._parse_xml_reports(repo, ["*.xml"], now)
            self.assertFalse(stale["ok"])
            self.assertIn("stale", stale["error"])

    def test_stdout_stderr_and_pass_pattern_rc0_fail(self) -> None:
        pat = r"HOÀN TẤT KIỂM THỬ:\s*(?P<passed>\d+)/(?P<total>\d+)\s+PASS"
        r1 = tmod._parse_stdout_counts("HOÀN TẤT KIỂM THỬ: 9/10 PASS\n", pat)
        self.assertEqual(r1["tests"], 10)
        self.assertEqual(r1["failures"], 1)

        # unittest stderr output + multi-loop pytest output
        r2 = tmod._parse_stdout_counts("Ran 12 tests in 0.1s\nOK\n", "")
        self.assertEqual((r2["tests"], r2["failures"]), (12, 0))
        r3 = tmod._parse_stdout_counts("5 passed in 0.1s\n3 passed, 1 failed in 0.2s\n", "")
        self.assertEqual((r3["tests"], r3["failures"]), (9, 1))
        r4 = tmod._parse_stdout_counts("ℹ tests 10\nℹ fail 1\nℹ skipped 2\n", "")
        self.assertEqual((r4["tests"], r4["failures"], r4["skipped"]), (10, 1, 2))

    def test_cooldown_top_level_and_hashed_base_sha(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "aas_home"
            repo, base = _init_py_repo(tmp)
            with mock.patch.object(util, "AAS_HOME", fake_home), mock.patch.object(tmod, "AAS_HOME", fake_home):
                tmod._record_run(repo, "k1", 5)
                state = json.loads((fake_home / "state" / "pyrepo.json").read_text(encoding="utf-8"))
                self.assertIn("last_run_ts", state)
                self.assertEqual(state["baselines"]["k1"], 5)
                cfg = RepoConfig(test_cmd=[["npm", "test"]])
                cmds = tmod._prepare_cmds(cfg, "--tests=KTL_02")
                self.assertEqual(cmds, [["npm", "test", "--", "--tests=KTL_02"]])
                gcfg = RepoConfig(test_cmd=[["./gradlew", "testDebugUnitTest"]])
                self.assertIn("--no-build-cache", tmod._prepare_cmds(gcfg, "")[0])

    def test_red_clean_restore_and_compile_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "aas_home"
            repo, base = _init_py_repo(tmp)
            (repo / "src/calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            (repo / "tests/test_calc.py").write_text(
                "import unittest\nfrom src.calc import add\nclass T(unittest.TestCase):\n"
                "    def test_zero(self): self.assertEqual(add(0, 0), 0)\n"
                "    def test_pos(self): self.assertEqual(add(2, 3), 5)\n",
                encoding="utf-8",
            )
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "fix add")
            head = _git(repo, "rev-parse", "HEAD")
            cfg = RepoConfig(test_cmd=[[sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"]])
            guard_res = {"prod_files": ["src/calc.py"], "test_files": ["tests/test_calc.py"]}
            with mock.patch.object(util, "AAS_HOME", fake_home), mock.patch.object(tmod, "AAS_HOME", fake_home):
                res = tmod.run_tests(repo, base, head, cfg, guard_res, red=True)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["tests"], 2)
            self.assertEqual(_git(repo, "status", "--porcelain"), "")

            # New module unlinked during --red -> ModuleNotFoundError -> RED_COMPILE_ERROR
            (repo / "src/newmod.py").write_text("VAL = 7\n", encoding="utf-8")
            (repo / "tests/test_new.py").write_text(
                "import unittest\nfrom src.newmod import VAL\nclass N(unittest.TestCase):\n"
                "    def test_v(self): self.assertEqual(VAL, 7)\n",
                encoding="utf-8",
            )
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "add newmod")
            head2 = _git(repo, "rev-parse", "HEAD")
            g2 = {"prod_files": ["src/newmod.py"], "test_files": ["tests/test_new.py"]}
            with mock.patch.object(util, "AAS_HOME", fake_home), mock.patch.object(tmod, "AAS_HOME", fake_home):
                res2 = tmod.run_tests(repo, head, head2, cfg, g2, red=True)
            self.assertFalse(res2["ok"])
            self.assertEqual(res2["error"], "RED_COMPILE_ERROR")
            self.assertEqual(_git(repo, "status", "--porcelain"), "")

    def test_failed_test_cannot_pass_via_dict_unpack_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "aas_home"
            repo, base = _init_py_repo(tmp)
            # Failing test with parsed counts MUST return ok=False!
            (repo / "tests/test_calc.py").write_text(
                "import unittest\nfrom src.calc import add\nclass T(unittest.TestCase):\n"
                "    def test_fail(self): self.assertEqual(add(2, 3), 5)\n",
                encoding="utf-8",
            )
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "failing test")
            head = _git(repo, "rev-parse", "HEAD")
            cfg = RepoConfig(test_cmd=[[sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"]], skip_base_run=True)
            with mock.patch.object(util, "AAS_HOME", fake_home), mock.patch.object(tmod, "AAS_HOME", fake_home):
                res = tmod.run_tests(repo, base, head, cfg, {"prod_files": [], "test_files": ["tests/test_calc.py"]})
            self.assertFalse(res["ok"])
            self.assertEqual(res["failures"], 1)


if __name__ == "__main__":
    unittest.main()
