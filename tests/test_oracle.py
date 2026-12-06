"""Comprehensive QA & security tests for aas.oracle (pure stdlib)."""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

from aas.oracle import (
    JUnitSummary,
    OracleResult,
    apply_cache_bust,
    collect_junit,
    parse_junit_xml,
    run_warm_oracle,
)


_JUNIT_RUNNER_SCRIPT = textwrap.dedent(
    """\
    import os
    import sys
    import unittest
    import xml.etree.ElementTree as ET

    sys.path.insert(0, os.getcwd())
    out_xml = sys.argv[1]
    start_dir = sys.argv[2] if len(sys.argv) > 2 else "tests"

    suite = unittest.defaultTestLoader.discover(start_dir)
    result = unittest.TestResult()
    suite.run(result)

    ts = ET.Element(
        "testsuite",
        {
            "name": "unittest",
            "tests": str(result.testsRun),
            "failures": str(len(result.failures)),
            "errors": str(len(result.errors)),
            "skipped": str(len(result.skipped)),
        },
    )
    for test, tb in result.failures:
        tc = ET.SubElement(ts, "testcase", {"name": str(test)})
        fail = ET.SubElement(tc, "failure", {"message": "assertion failed"})
        fail.text = tb
        sys.stderr.write(tb + "\\n")
    for test, tb in result.errors:
        tc = ET.SubElement(ts, "testcase", {"name": str(test)})
        err = ET.SubElement(tc, "error", {"message": "error"})
        err.text = tb
        sys.stderr.write(tb + "\\n")
    for test, reason in result.skipped:
        tc = ET.SubElement(ts, "testcase", {"name": str(test)})
        ET.SubElement(tc, "skipped", {"message": str(reason)})

    os.makedirs(os.path.dirname(out_xml), exist_ok=True)
    ET.ElementTree(ts).write(out_xml, encoding="utf-8", xml_declaration=True)
    sys.exit(0 if result.wasSuccessful() else 1)
    """
)


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init")
    _git(repo, "config", "user.email", "qa@example.com")
    _git(repo, "config", "user.name", "QA Engineer")
    (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n", encoding="utf-8")


def _commit_all(repo: Path, msg: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", msg)
    return _git(repo, "rev-parse", "HEAD")


class TestParseJUnitXml(unittest.TestCase):
    def test_standard_testsuite_with_attributes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xml_path = Path(tmp) / "suite.xml"
            xml_path.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<testsuite name="calc" tests="5" failures="1" errors="2" skipped="1">\n'
                '  <testcase name="t1"/>\n'
                "</testsuite>\n",
                encoding="utf-8",
            )
            summary = parse_junit_xml([xml_path])
            self.assertEqual(summary.tests, 5)
            self.assertEqual(summary.failures, 1)
            self.assertEqual(summary.errors, 2)
            self.assertEqual(summary.skipped, 1)
            self.assertEqual(summary.files, [str(xml_path)])

    def test_testsuite_without_tests_attr_falls_back_to_testcases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xml_path = Path(tmp) / "cases.xml"
            xml_path.write_text(
                '<testsuite name="fallback">\n'
                '  <testcase name="pass_case"/>\n'
                '  <testcase name="fail_case"><failure message="boom"/></testcase>\n'
                '  <testcase name="err_case"><error message="crash"/></testcase>\n'
                '  <testcase name="skip_case"><skipped message="wip"/></testcase>\n'
                "</testsuite>\n",
                encoding="utf-8",
            )
            summary = parse_junit_xml([xml_path])
            self.assertEqual(summary.tests, 4)
            self.assertEqual(summary.failures, 1)
            self.assertEqual(summary.errors, 1)
            self.assertEqual(summary.skipped, 1)
            self.assertEqual(summary.files, [str(xml_path)])

    def test_testsuites_wrapper_aggregates_children_and_namespaces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xml_path = Path(tmp) / "suites.xml"
            xml_path.write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<testsuites xmlns="http://example.com/junit">\n'
                '  <testsuite name="a" tests="3" failures="1" errors="0" disabled="1"/>\n'
                '  <testsuite name="b" tests="4" failures="0" errors="2" ignored="1"/>\n'
                "</testsuites>\n",
                encoding="utf-8",
            )
            summary = parse_junit_xml([xml_path])
            self.assertEqual(summary.tests, 7)
            self.assertEqual(summary.failures, 1)
            self.assertEqual(summary.errors, 2)
            self.assertEqual(summary.skipped, 2)
            self.assertEqual(summary.files, [str(xml_path)])

    def test_unity_nunit_test_run_xml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xml_path = Path(tmp) / "unity-results.xml"
            xml_path.write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                '<test-run id="2" testcasecount="10" result="Failed" total="10" '
                'passed="7" failed="2" inconclusive="0" skipped="1" errors="0">\n'
                '  <test-suite type="Assembly" name="PlayModeTests"/>\n'
                "</test-run>\n",
                encoding="utf-8",
            )
            summary = parse_junit_xml([xml_path])
            self.assertEqual(summary.tests, 10)
            self.assertEqual(summary.failures, 2)
            self.assertEqual(summary.errors, 0)
            self.assertEqual(summary.skipped, 1)
            self.assertEqual(summary.files, [str(xml_path)])

    def test_multiple_files_and_skips_corrupt_or_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "one.xml"
            p2 = Path(tmp) / "two.xml"
            bad = Path(tmp) / "bad.xml"
            missing = Path(tmp) / "missing.xml"
            p1.write_text('<testsuite tests="2" failures="0" errors="0" skipped="0"/>', encoding="utf-8")
            p2.write_text('<test-run testcasecount="3" failed="1" errors="0" skipped="0"/>', encoding="utf-8")
            bad.write_text("<not valid xml", encoding="utf-8")

            summary = parse_junit_xml([p1, bad, missing, p2])
            self.assertIsInstance(summary, JUnitSummary)
            self.assertEqual(summary.tests, 5)
            self.assertEqual(summary.failures, 1)
            self.assertEqual(summary.files, [str(p1), str(p2)])

    def test_collect_junit_filters_stale_files_by_mtime(self) -> None:
        import os

        with tempfile.TemporaryDirectory() as tmp:
            wt = Path(tmp)
            stale = wt / "stale.xml"
            fresh = wt / "fresh.xml"
            stale.write_text('<testsuite tests="9" failures="0" errors="0" skipped="0"/>', encoding="utf-8")
            fresh.write_text('<testsuite tests="2" failures="0" errors="0" skipped="0"/>', encoding="utf-8")
            os.utime(stale, (1000.0, 1000.0))
            os.utime(fresh, (2000.0, 2000.0))

            summary = collect_junit(wt, ["*.xml"], since_mtime=1500.0)
            self.assertEqual(summary.tests, 2)
            self.assertEqual(summary.files, [str(fresh)])


class TestApplyCacheBust(unittest.TestCase):
    def test_gradlew_without_mutating_input(self) -> None:
        orig = ["./gradlew", "testDebugUnitTest"]
        snapshot = list(orig)
        busted = apply_cache_bust(orig)
        self.assertEqual(orig, snapshot)
        self.assertIsNot(busted, orig)
        self.assertIn("--rerun-tasks", busted)
        self.assertIn("--no-build-cache", busted)
        # Idempotent when called twice
        self.assertEqual(apply_cache_bust(busted), busted)

    def test_go_test_without_mutating_input(self) -> None:
        orig = ["go", "test", "./..."]
        snapshot = list(orig)
        busted = apply_cache_bust(orig)
        self.assertEqual(orig, snapshot)
        self.assertEqual(busted, ["go", "test", "-count=1", "./..."])
        # Respects existing -count flag
        already = ["go", "test", "-count=2", "./..."]
        self.assertEqual(apply_cache_bust(already), already)

    def test_pytest_and_python_m_pytest_without_mutating_input(self) -> None:
        orig_direct = ["pytest", "tests/test_app.py"]
        snap_direct = list(orig_direct)
        busted_direct = apply_cache_bust(orig_direct)
        self.assertEqual(orig_direct, snap_direct)
        self.assertEqual(
            busted_direct,
            ["pytest", "-o", "cache_dir=/tmp/pytest-nocache", "tests/test_app.py"],
        )

        orig_mod = ["python3", "-B", "-m", "pytest", "-q"]
        snap_mod = list(orig_mod)
        busted_mod = apply_cache_bust(orig_mod)
        self.assertEqual(orig_mod, snap_mod)
        self.assertEqual(
            busted_mod,
            ["python3", "-B", "-m", "pytest", "-o", "cache_dir=/tmp/pytest-nocache", "-q"],
        )
        # Idempotent
        self.assertEqual(apply_cache_bust(busted_mod), busted_mod)

    def test_jest_and_vitest_without_mutating_input(self) -> None:
        for orig in (
            ["jest", "--runInBand"],
            ["vitest", "run"],
            ["npx", "jest"],
            ["pnpm", "vitest", "run"],
        ):
            snap = list(orig)
            busted = apply_cache_bust(orig)
            self.assertEqual(orig, snap)
            self.assertEqual(busted[-1], "--no-cache")
            self.assertEqual(apply_cache_bust(busted), busted)

        already = ["vitest", "run", "--cache=false"]
        self.assertEqual(apply_cache_bust(already), already)

    def test_empty_and_unknown_commands(self) -> None:
        self.assertEqual(apply_cache_bust([]), [])
        orig = ["python3", "-m", "unittest", "discover"]
        busted = apply_cache_bust(orig)
        self.assertEqual(busted, orig)
        self.assertIsNot(busted, orig)


class TestWarmOracleRealGitRepo(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aas-oracle-test-")
        self.root = Path(self._tmp.name)
        self.repo = self.root / "repo"
        self.runner_script = self.root / "run_junit.py"
        self.runner_script.write_text(_JUNIT_RUNNER_SCRIPT, encoding="utf-8")
        self.junit_xml = self.root / "reports" / "junit.xml"
        _init_repo(self.repo)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _junit_cmd(self) -> list[str]:
        return [sys.executable, "-B", str(self.runner_script), str(self.junit_xml), "tests"]

    def _unittest_cmd(self) -> list[str]:
        return [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"]

    def _assert_worktree_clean_at(self, expected_sha: str) -> None:
        self.assertEqual(_git(self.repo, "rev-parse", "HEAD"), expected_sha)
        self.assertEqual(_git(self.repo, "status", "--porcelain"), "")

    def test_honest_bugfix_behavioral_red_to_green_with_junit(self) -> None:
        (self.repo / "src").mkdir()
        (self.repo / "tests").mkdir()
        (self.repo / "src" / "__init__.py").write_text("", encoding="utf-8")
        (self.repo / "src" / "calc.py").write_text(
            "def add(a: int, b: int) -> int:\n    return a - b  # buggy\n",
            encoding="utf-8",
        )
        (self.repo / "tests" / "test_base.py").write_text(
            "import unittest\n\nclass BaseTest(unittest.TestCase):\n"
            "    def test_sanity(self):\n        self.assertEqual(1 + 1, 2)\n",
            encoding="utf-8",
        )
        base_sha = _commit_all(self.repo, "base: buggy add")

        # Fix the bug and add a real regression test
        (self.repo / "src" / "calc.py").write_text(
            "def add(a: int, b: int) -> int:\n    return a + b\n",
            encoding="utf-8",
        )
        (self.repo / "tests" / "test_calc.py").write_text(
            "import unittest\nfrom src.calc import add\n\n"
            "class CalcTest(unittest.TestCase):\n"
            "    def test_add_positive(self):\n        self.assertEqual(add(2, 3), 5)\n",
            encoding="utf-8",
        )
        head_sha = _commit_all(self.repo, "fix: add returns sum")

        res = run_warm_oracle(
            self.repo,
            base_sha,
            build_cmd=[],
            test_cmd=self._junit_cmd(),
            prod_files=["src/calc.py"],
            test_files=["tests/test_calc.py"],
            junit_globs=[str(self.junit_xml)],
            base_test_count=1,
            anti_flake=True,
        )
        self.assertIsInstance(res, OracleResult)
        self.assertTrue(res.ok, msg=f"Unexpected errors: {res.errors}\n{res.stdout_tail}")
        self.assertEqual(res.red_proof, "behavioral")
        self.assertIsNotNone(res.head_junit)
        assert res.head_junit is not None
        self.assertEqual(res.head_junit.tests, 2)
        self.assertIsNotNone(res.red_junit)
        assert res.red_junit is not None
        self.assertGreaterEqual(res.red_junit.failures, 1)
        self.assertEqual(res.red_junit.errors, 0)
        self.assertEqual(res.errors, [])
        self._assert_worktree_clean_at(head_sha)
        self.assertIn("return a + b", (self.repo / "src" / "calc.py").read_text(encoding="utf-8"))

    def test_honest_bugfix_without_junit_uses_sabotage_and_restores_clean(self) -> None:
        (self.repo / "src").mkdir()
        (self.repo / "tests").mkdir()
        (self.repo / "src" / "__init__.py").write_text("", encoding="utf-8")
        (self.repo / "src" / "check.py").write_text(
            "def is_positive(x: int) -> bool:\n    return x < 0\n",
            encoding="utf-8",
        )
        base_sha = _commit_all(self.repo, "base: wrong comparator")

        (self.repo / "src" / "check.py").write_text(
            "def is_positive(x: int) -> bool:\n    return x > 0\n",
            encoding="utf-8",
        )
        (self.repo / "tests" / "test_check.py").write_text(
            "import unittest\nfrom src.check import is_positive\n\n"
            "class CheckTest(unittest.TestCase):\n"
            "    def test_pos(self):\n        self.assertTrue(is_positive(5))\n"
            "        self.assertFalse(is_positive(-1))\n",
            encoding="utf-8",
        )
        head_sha = _commit_all(self.repo, "fix: positive check")

        res = run_warm_oracle(
            self.repo,
            base_sha,
            build_cmd=[],
            test_cmd=self._unittest_cmd(),
            prod_files=["src/check.py"],
            test_files=["tests/test_check.py"],
            junit_globs=(),
            anti_flake=True,
        )
        self.assertTrue(res.ok, msg=f"Unexpected errors: {res.errors}")
        self.assertEqual(res.red_proof, "mutation_killed")
        self.assertIsNotNone(res.sabotage_applied)
        self.assertIsNone(res.head_junit)
        self._assert_worktree_clean_at(head_sha)
        self.assertIn("return x > 0", (self.repo / "src" / "check.py").read_text(encoding="utf-8"))

    def test_vacuous_test_fails_and_restores_worktree_clean_at_head(self) -> None:
        (self.repo / "src").mkdir()
        (self.repo / "tests").mkdir()
        (self.repo / "src" / "__init__.py").write_text("", encoding="utf-8")
        (self.repo / "src" / "math_ops.py").write_text(
            "def double(x: int) -> int:\n    return x * 3\n",
            encoding="utf-8",
        )
        base_sha = _commit_all(self.repo, "base: triple")

        (self.repo / "src" / "math_ops.py").write_text(
            "def double(x: int) -> int:\n    return x * 2\n",
            encoding="utf-8",
        )
        (self.repo / "tests" / "test_vacuous.py").write_text(
            "import unittest\n\nclass VacuousTest(unittest.TestCase):\n"
            "    def test_always_true(self):\n        self.assertTrue(True)\n",
            encoding="utf-8",
        )
        head_sha = _commit_all(self.repo, "feat: fix double with vacuous test")

        res = run_warm_oracle(
            self.repo,
            base_sha,
            build_cmd=[],
            test_cmd=self._junit_cmd(),
            prod_files=["src/math_ops.py"],
            test_files=["tests/test_vacuous.py"],
            junit_globs=[str(self.junit_xml)],
            anti_flake=True,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.red_proof, "vacuous_fail")
        self.assertTrue(any("still passed" in e.lower() for e in res.errors))
        # Crucial: worktree MUST still be restored cleanly to HEAD!
        self._assert_worktree_clean_at(head_sha)
        self.assertIn("return x * 2", (self.repo / "src" / "math_ops.py").read_text(encoding="utf-8"))

    def test_prod_changed_with_zero_test_files_is_vacuous_fail(self) -> None:
        (self.repo / "src").mkdir()
        (self.repo / "tests").mkdir()
        (self.repo / "src" / "__init__.py").write_text("", encoding="utf-8")
        (self.repo / "src" / "util.py").write_text("VALUE = 1\n", encoding="utf-8")
        (self.repo / "tests" / "test_existing.py").write_text(
            "import unittest\n\nclass ExistingTest(unittest.TestCase):\n"
            "    def test_ok(self):\n        self.assertEqual(1, 1)\n",
            encoding="utf-8",
        )
        base_sha = _commit_all(self.repo, "base")

        (self.repo / "src" / "util.py").write_text("VALUE = 2\n", encoding="utf-8")
        head_sha = _commit_all(self.repo, "change prod only")

        res = run_warm_oracle(
            self.repo,
            base_sha,
            build_cmd=[],
            test_cmd=self._junit_cmd(),
            prod_files=["src/util.py"],
            test_files=[],
            junit_globs=[str(self.junit_xml)],
            anti_flake=True,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.red_proof, "vacuous_fail")
        self.assertTrue(any("no test changes" in e.lower() for e in res.errors))
        self._assert_worktree_clean_at(head_sha)

    def test_base_test_count_regression_rejected(self) -> None:
        (self.repo / "tests").mkdir()
        (self.repo / "tests" / "test_only_one.py").write_text(
            "import unittest\n\nclass OneTest(unittest.TestCase):\n"
            "    def test_one(self):\n        self.assertTrue(True)\n",
            encoding="utf-8",
        )
        base_sha = _commit_all(self.repo, "base with 1 test")

        res = run_warm_oracle(
            self.repo,
            base_sha,
            build_cmd=[],
            test_cmd=self._junit_cmd(),
            prod_files=[],
            test_files=["tests/test_only_one.py"],
            junit_globs=[str(self.junit_xml)],
            base_test_count=3,
            anti_flake=True,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.red_proof, "error")
        self.assertIsNotNone(res.head_junit)
        assert res.head_junit is not None
        self.assertEqual(res.head_junit.tests, 1)
        self.assertEqual(res.base_test_count, 3)
        self.assertTrue(any("regressed" in e.lower() for e in res.errors))

    def test_brand_new_module_import_error_triggers_sabotage_mutation_killed(self) -> None:
        (self.repo / "src").mkdir()
        (self.repo / "tests").mkdir()
        (self.repo / "src" / "__init__.py").write_text("", encoding="utf-8")
        (self.repo / "tests" / "test_base.py").write_text(
            "import unittest\n\nclass BaseTest(unittest.TestCase):\n"
            "    def test_ok(self):\n        self.assertEqual(2 + 2, 4)\n",
            encoding="utf-8",
        )
        base_sha = _commit_all(self.repo, "base without feature module")

        # Brand-new module & test: reverting prod deletes src/new_feature.py -> ImportError (compile_red)
        (self.repo / "src" / "new_feature.py").write_text(
            "def is_adult(age: int) -> bool:\n"
            "    if age >= 18:\n"
            "        return True\n"
            "    return False\n",
            encoding="utf-8",
        )
        (self.repo / "tests" / "test_new_feature.py").write_text(
            "import unittest\nfrom src.new_feature import is_adult\n\n"
            "class NewFeatureTest(unittest.TestCase):\n"
            "    def test_adult_boundary(self):\n"
            "        self.assertTrue(is_adult(18))\n"
            "        self.assertTrue(is_adult(30))\n"
            "        self.assertFalse(is_adult(17))\n",
            encoding="utf-8",
        )
        head_sha = _commit_all(self.repo, "feat: add new_feature module")

        res = run_warm_oracle(
            self.repo,
            base_sha,
            build_cmd=[],
            test_cmd=self._junit_cmd(),
            prod_files=["src/new_feature.py"],
            test_files=["tests/test_new_feature.py"],
            junit_globs=[str(self.junit_xml)],
            base_test_count=1,
            anti_flake=True,
        )
        self.assertTrue(res.ok, msg=f"Unexpected errors: {res.errors}\n{res.stdout_tail}")
        self.assertEqual(res.red_proof, "mutation_killed")
        self.assertIsNotNone(res.sabotage_applied)
        assert res.sabotage_applied is not None
        self.assertTrue(res.sabotage_applied.startswith("src/new_feature.py:"))
        self.assertIsNotNone(res.red_junit)
        assert res.red_junit is not None
        self.assertGreaterEqual(res.red_junit.errors, 1)
        self.assertEqual(res.red_junit.failures, 0)
        # Worktree must be clean and unmutated at HEAD
        self._assert_worktree_clean_at(head_sha)
        self.assertIn("if age >= 18:", (self.repo / "src" / "new_feature.py").read_text(encoding="utf-8"))

    def test_flaky_test_caught_by_anti_flake_rerun(self) -> None:
        self.junit_xml.parent.mkdir(parents=True, exist_ok=True)
        counter_file = self.junit_xml.parent / "run_counter.txt"
        (self.repo / "src").mkdir()
        (self.repo / "tests").mkdir()
        (self.repo / "src" / "__init__.py").write_text("", encoding="utf-8")
        (self.repo / "src" / "adder.py").write_text(
            "def add(a: int, b: int) -> int:\n    return a - b\n",
            encoding="utf-8",
        )
        base_sha = _commit_all(self.repo, "base: buggy adder")

        (self.repo / "src" / "adder.py").write_text(
            "def add(a: int, b: int) -> int:\n    return a + b\n",
            encoding="utf-8",
        )
        # Passes on 1st HEAD run, fails on Red run (before touching counter), fails on 2nd HEAD (anti-flake) run!
        (self.repo / "tests" / "test_flaky.py").write_text(
            "from pathlib import Path\n"
            "import unittest\n"
            "from src.adder import add\n\n"
            f"COUNTER = Path({str(counter_file)!r})\n\n"
            "class FlakyTest(unittest.TestCase):\n"
            "    def test_flaky_add(self):\n"
            "        self.assertEqual(add(2, 3), 5)\n"
            "        count = int(COUNTER.read_text()) if COUNTER.exists() else 0\n"
            "        count += 1\n"
            "        COUNTER.write_text(str(count))\n"
            "        self.assertEqual(count, 1, f'flaked on run #{count}')\n",
            encoding="utf-8",
        )
        head_sha = _commit_all(self.repo, "fix: adder with flaky test")

        res = run_warm_oracle(
            self.repo,
            base_sha,
            build_cmd=[],
            test_cmd=self._junit_cmd(),
            prod_files=["src/adder.py"],
            test_files=["tests/test_flaky.py"],
            junit_globs=[str(self.junit_xml)],
            anti_flake=True,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.red_proof, "error")
        self.assertTrue(any("anti-flake" in e.lower() for e in res.errors), msg=f"Errors: {res.errors}")
        self.assertEqual(counter_file.read_text(), "2")
        self._assert_worktree_clean_at(head_sha)


if __name__ == "__main__":
    unittest.main()
