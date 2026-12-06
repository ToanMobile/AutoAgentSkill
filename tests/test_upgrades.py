"""Unit & live-sandbox tests for the 4 production upgrades:
1. Reviewer retry-on-malformed + conditional auto-fallback forcing PR-only.
2. Runtime skipped test detection (`max_skipped`) in JUnit XML oracle.
3. Optional `author.sb` offline network egress lock (`OFFLINE=yes`).
4. `metrics.jsonl` telemetry recording, aggregation, and report formatting + `force_pr_only` land gate.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from aas.afk_loop import (
    format_metrics_report,
    land_task,
    record_metric,
    summarize_metrics,
)
from aas.blind_review import build_grok_cli_cmd, run_blind_review
from aas.config import RepoConfig, load_spec, resolve_repo_config
from aas.guard import run_guard
from aas.oracle import CmdResult, JUnitSummary, run_warm_oracle, scope_gradle_test_cmd
from aas.receipt import sign_receipt
from aas.sandbox import build_author_sandbox_cmd, is_macos
from aas.verify import compact_oracle_stage, main as verify_main


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _make_repo(tmp: Path) -> tuple[Path, str]:
    repo = tmp / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "tests" / "test_app.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b + 0\n", encoding="utf-8")
    (repo / "tests" / "test_app.py").write_text("def test_add():\n    from src.app import add\n    assert add(1, 2) == 3\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "head")
    return repo, base


class TestReviewerResilienceAndFallback(unittest.TestCase):
    def test_retry_on_malformed_recovers_without_new_author_round(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, base = _make_repo(root)
            spec_p = root / "spec.md"
            spec_p.write_text("# Task\n- AC-1: add works\n", encoding="utf-8")
            spec = load_spec(spec_p)
            fp = run_guard(repo, base, prod_roots=["src/"], test_roots=["tests/"]).diff_fingerprint
            calls: list[str] = []

            def fake_call(provider: str, prompt: str, checkout: Path, effort: str) -> str:
                calls.append(provider)
                if len(calls) == 1:
                    return "I will inspect the file..."
                return json.dumps({
                    "verdict": "PASS",
                    "diff_fingerprint": fp,
                    "ac_matrix": [{"ac_id": "AC-1", "met": True, "evidence": "src/app.py:2"}],
                    "files_checked": ["src/app.py"],
                    "findings": [],
                    "holdout_test": None,
                })

            cfg = RepoConfig(
                providers=["claude", "grok"], author_provider="claude",
                reviewer_retry_malformed=True, reviewer_fallback=False,
            )
            res = run_blind_review(repo, base, spec, ["src/app.py"], {}, cfg, call_provider_fn=fake_call)
            self.assertTrue(res.ok)
            self.assertEqual(calls, ["grok", "grok"])
            self.assertFalse(res.fallback_used)
            self.assertFalse(res.force_pr_only)

    def test_timeout_triggers_fallback_and_forces_pr_only(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, base = _make_repo(root)
            spec_p = root / "spec.md"
            spec_p.write_text("# Task\n- AC-1: add works\n", encoding="utf-8")
            spec = load_spec(spec_p)
            fp = run_guard(repo, base, prod_roots=["src/"], test_roots=["tests/"]).diff_fingerprint
            seen: list[str] = []

            def fake_call(provider: str, prompt: str, checkout: Path, effort: str) -> str:
                seen.append(provider)
                if provider == "grok":
                    raise RuntimeError("grok timed out after 480s")
                return json.dumps({
                    "verdict": "PASS",
                    "diff_fingerprint": fp,
                    "ac_matrix": [{"ac_id": "AC-1", "met": True, "evidence": "src/app.py:2"}],
                    "files_checked": ["src/app.py"],
                    "findings": [],
                    "holdout_test": None,
                })

            cfg = RepoConfig(
                providers=["claude", "grok"], author_provider="claude",
                web_search_ok=False, reviewer_fallback=True, land_mode="merge",
            )
            res = run_blind_review(repo, base, spec, ["src/app.py"], {}, cfg, call_provider_fn=fake_call)
            self.assertTrue(res.ok)
            self.assertEqual(seen, ["grok", "grok", "claude-adversarial"])
            self.assertTrue(res.fallback_used)
            self.assertTrue(res.force_pr_only)

            # Verify land_task honors force_pr_only even when land_mode="merge"
            key = os.urandom(32)
            receipt = sign_receipt({
                "ok": True,
                "diff_fingerprint": fp,
                "stages": {"blind_review": {"force_pr_only": True}},
            }, key)
            cmds: list[list[str]] = []

            def fake_runner(cmd: list[str], cwd: Path, **kw) -> CmdResult:
                cmds.append(cmd)
                return CmdResult(returncode=0, stdout="https://github.com/org/repo/pull/1\n")

            landed = land_task(
                repo, base_ref=base, branch="aas/fb", receipt_data=receipt,
                hmac_key=key, config=cfg, run_cmd_fn=fake_runner, diff_fp_fn=lambda _w, _b: fp,
            )
            self.assertTrue(landed["ok"])
            self.assertEqual(landed["action"], "pr")
            self.assertFalse(any("merge" in c for c in cmds))


class TestOracleRuntimeSkipDetection(unittest.TestCase):
    def test_runtime_skipped_junit_blocked_by_max_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, base = _make_repo(root)

            def fake_runner(cmd: list[str], cwd: Path, timeout_sec: int = 300) -> CmdResult:
                xml = cwd / "junit.xml"
                xml.write_text('<testsuite tests="3" failures="0" errors="0" skipped="1"/>', encoding="utf-8")
                return CmdResult(returncode=0, stdout="ok")

            res = run_warm_oracle(
                repo, base, build_cmd=[], test_cmd=["fake-test"],
                prod_files=["src/app.py"], test_files=["tests/test_app.py"],
                junit_globs=["junit.xml"], max_skipped=0, anti_flake=False,
                cache_bust=False, run_cmd_fn=fake_runner,
            )
            self.assertFalse(res.ok)
            self.assertEqual(res.red_proof, "vacuous_fail")
            self.assertTrue(any("Skipped tests detected" in e for e in res.errors))


class TestAuthorOfflineSandboxAndMetrics(unittest.TestCase):
    @unittest.skipUnless(is_macos(), "macOS sandbox-exec required")
    def test_author_sb_offline_blocks_outbound_network_live(self) -> None:
        with tempfile.TemporaryDirectory(dir="/tmp") as td:
            base = Path(os.path.realpath(td))
            wt, tmp_d, core = base / "wt", base / "tmp", base / "core"
            for d in (wt, tmp_d, core):
                d.mkdir()
            cmd = build_author_sandbox_cmd(
                ["/usr/bin/python3", "-c", "import socket; s=socket.socket(); s.settimeout(2); s.connect(('1.1.1.1', 443))"],
                worktree=str(wt), tmp_dir=str(tmp_d), core_dir=str(core), offline=True,
            )
            proc = subprocess.run(cmd, cwd=str(wt), capture_output=True, text=True, timeout=15)
            self.assertNotEqual(proc.returncode, 0, f"Offline author.sb unexpectedly allowed network: {proc.stderr}")

    def test_metrics_jsonl_recording_and_report(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mp = Path(td) / "metrics.jsonl"
            record_metric(mp, {"spec": "a.md", "ok": True, "rounds": 1, "spent_usd": 0.62, "elapsed_s": 120.0})
            record_metric(mp, {"spec": "b.md", "ok": True, "rounds": 2, "spent_usd": 1.38, "elapsed_s": 240.0})
            record_metric(mp, {"spec": "c.md", "ok": False, "rounds": 3, "spent_usd": 2.00, "elapsed_s": 300.0, "fail_stage": "blind_review"})
            summary = summarize_metrics(mp)
            self.assertEqual(summary["total"], 3)
            self.assertEqual(summary["done"], 2)
            self.assertEqual(summary["blocked"], 1)
            self.assertAlmostEqual(summary["done_pct"], 66.7, places=1)
            self.assertAlmostEqual(summary["total_usd"], 4.0, places=2)
            self.assertEqual(summary["fail_stages"], {"blind_review": 1})
            report = format_metrics_report(summary)
            self.assertIn("done: 2 (66.7%)", report)
            self.assertIn("blind_review=1", report)

    def test_grok_cli_max_turns_and_diff_only_retry_on_timeout(self) -> None:
        cmd_tools = build_grok_cli_cmd(
            "/usr/local/bin/grok", effort="high", real_home="/Users/x",
            repo="/tmp/repo", prompt_file="/tmp/prompt.txt", diff_only=False,
        )
        self.assertIn("--max-turns", cmd_tools)
        self.assertIn("read_file,grep,list_dir", cmd_tools)

        cmd_diff_only = build_grok_cli_cmd(
            "/usr/local/bin/grok", effort="high", real_home="/Users/x",
            repo="/tmp/repo", prompt_file="/tmp/prompt.txt", diff_only=True,
        )
        idx = cmd_diff_only.index("--tools")
        self.assertEqual(cmd_diff_only[idx + 1], "read_file")
        didx = cmd_diff_only.index("--disallowed-tools")
        self.assertIn("read_file", cmd_diff_only[didx + 1])

        with tempfile.TemporaryDirectory() as td:
            repo, base = _make_repo(Path(td))
            spec_p = Path(td) / "SPEC.md"
            spec_p.write_text("# Task\n- AC-1: returns 2\n", encoding="utf-8")
            spec = load_spec(spec_p)
            guard = run_guard(repo, base, prod_roots=["src/"], test_roots=["tests/"])
            calls: list[tuple[str, str]] = []

            def fake_provider(prov: str, prompt: str, checkout: Path, effort: str) -> str:
                calls.append((prov, effort))
                if len(calls) == 1:
                    raise RuntimeError("grok timed out after 480s")
                return json.dumps({
                    "verdict": "PASS",
                    "diff_fingerprint": guard.diff_fingerprint,
                    "files_checked": ["src/app.py"],
                    "ac_matrix": [{"ac_id": "AC-1", "met": True, "evidence": "src/app.py:1"}],
                    "findings": [],
                })

            cfg = RepoConfig(providers=["claude", "grok"], author_provider="claude", reviewer_fallback=True)
            res = run_blind_review(
                repo, base, spec, guard.prod_files, {"guard_ok": True}, cfg,
                call_provider_fn=fake_provider,
            )
            self.assertTrue(res.ok, res.errors)
            self.assertEqual(calls[0][0], "grok")
            self.assertEqual(calls[1], ("grok", "diff-only"))
            self.assertFalse(res.force_pr_only)

    def test_scope_gradle_test_cmd_multi_module_and_root_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wt = Path(td) / "OfficeReader"
            for rel in (
                "settings.gradle.kts",
                "gradlew",
                "core/common/build.gradle.kts",
                "core/data/build.gradle.kts",
                "feature/tools/build.gradle.kts",
            ):
                p = wt / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("// stub\n", encoding="utf-8")

            base_cmd = ["./gradlew", "testDebugUnitTest", "--rerun", "--no-daemon"]
            base_globs = ["**/build/test-results/**/*.xml"]

            scoped_cmd, scoped_globs = scope_gradle_test_cmd(
                wt, base_cmd, base_globs,
                changed_files=[
                    "core/common/src/main/Foo.kt",
                    "core/data/src/test/BarTest.kt",
                ],
            )
            self.assertEqual(
                scoped_cmd,
                ["./gradlew", ":core:common:testDebugUnitTest", "--rerun", ":core:data:testDebugUnitTest", "--rerun", "--no-daemon"],
            )
            self.assertEqual(
                scoped_globs,
                ["core/common/build/test-results/**/*.xml", "core/data/build/test-results/**/*.xml"],
            )

            # Root build file change -> keep full root test command
            full_cmd, full_globs = scope_gradle_test_cmd(
                wt, base_cmd, base_globs,
                changed_files=["gradle/libs.versions.toml", "core/common/src/main/Foo.kt"],
            )
            self.assertEqual(full_cmd, base_cmd)
            self.assertEqual(full_globs, base_globs)

            # Already module-scoped command -> unchanged
            explicit = ["./gradlew", ":app:testDebugUnitTest", "--no-daemon"]
            ex_cmd, ex_globs = scope_gradle_test_cmd(wt, explicit, base_globs, changed_files=["core/common/src/main/Foo.kt"])
            self.assertEqual(ex_cmd, explicit)
            self.assertEqual(ex_globs, base_globs)

    def test_resolve_repo_config_inherits_from_git_worktree_parent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            main_repo = root / "OfficeReader"
            main_repo.mkdir()
            _git(main_repo, "init")
            _git(main_repo, "config", "user.email", "t@example.com")
            _git(main_repo, "config", "user.name", "Test")
            (main_repo / "README.md").write_text("hi\n", encoding="utf-8")
            _git(main_repo, "add", ".")
            _git(main_repo, "commit", "-m", "init")

            wt = root / "OfficeReader-wt" / "pro-ads-pr1"
            wt.parent.mkdir(parents=True)
            _git(main_repo, "worktree", "add", "-b", "task/pr1", str(wt), "HEAD")

            core = root / "aas-core"
            cfg_dir = core / "repos" / "OfficeReader"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "verify.toml").write_text('stack = "android"\nmax_rounds = 4\n', encoding="utf-8")

            resolved = resolve_repo_config(wt, core_dir=core)
            self.assertEqual(resolved.stack, "android")
            self.assertEqual(resolved.max_rounds, 4)

    def test_verify_cli_records_metrics_and_compacts_junit_files(self) -> None:
        # 1. Compaction caps JUnit XML file list while preserving exact file_count
        big_files = [f"/repo/m{i}/TEST-{i}.xml" for i in range(150)]
        oracle_stage = compact_oracle_stage({
            "ok": True,
            "red_proof": "behavioral",
            "head_junit": {"tests": 1000, "failures": 0, "errors": 0, "skipped": 0, "files": big_files},
            "red_junit": {"tests": 10, "failures": 1, "errors": 0, "skipped": 0, "files": big_files[:30]},
            "errors": [],
        })
        self.assertEqual(oracle_stage["head_junit"]["file_count"], 150)
        self.assertEqual(len(oracle_stage["head_junit"]["files"]), 20)
        self.assertEqual(oracle_stage["red_junit"]["file_count"], 30)
        self.assertEqual(len(oracle_stage["red_junit"]["files"]), 20)

        # 2. verify.main writes telemetry entry to <core_dir>/metrics.jsonl
        with tempfile.TemporaryDirectory() as td:
            repo, base = _make_repo(Path(td))
            (repo / "src" / "app.py").write_text("def add(a, b):\n    return a + b + 1\n", encoding="utf-8")
            (repo / "tests" / "test_app.py").write_text(
                "import unittest\nfrom src.app import add\nclass T(unittest.TestCase):\n    def test_add(self): self.assertEqual(add(1, 2), 4)\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "real behavioral change")
            spec_p = Path(td) / "SPEC.md"
            spec_p.write_text("# Task\n- AC-1: returns a + b + 1\n", encoding="utf-8")
            cfg_p = Path(td) / "verify.toml"
            cfg_p.write_text('test_cmd = ["python3", "-m", "unittest", "discover", "-s", "tests"]\n', encoding="utf-8")
            core = Path(td) / "core"
            rc = verify_main([
                "run", "--repo", str(repo), "--base", base, "--spec", str(spec_p),
                "--config", str(cfg_p), "--skip-review", "--no-anti-flake", "--core-dir", str(core),
                "--hmac-key", str(core / ".hmac_key"),
            ])
            self.assertEqual(rc, 0)
            summary = summarize_metrics(core / "metrics.jsonl")
            self.assertEqual(summary["total"], 1)
            self.assertEqual(summary["done"], 1)
            self.assertEqual(summary["by_mode"].get("verify"), 1)


if __name__ == "__main__":
    unittest.main()
