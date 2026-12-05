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

from aas_lite.afk_loop import (
    format_metrics_report,
    land_task,
    record_metric,
    summarize_metrics,
)
from aas_lite.blind_review import run_blind_review
from aas_lite.config import RepoConfig, load_spec
from aas_lite.guard import run_guard
from aas_lite.oracle import CmdResult, run_warm_oracle
from aas_lite.receipt import sign_receipt
from aas_lite.sandbox import build_author_sandbox_cmd, is_macos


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
            self.assertEqual(seen, ["grok", "claude-adversarial"])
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


if __name__ == "__main__":
    unittest.main()
