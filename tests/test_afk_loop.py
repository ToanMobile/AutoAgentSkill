"""Unit and integration tests for aas_lite.afk_loop."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

from aas_lite.afk_loop import (
    OscillationTracker,
    QueueCircuitBreaker,
    ResourceLock,
    bootstrap_warm_slot,
    build_author_cli_cmd,
    land_task,
    reset_warm_slot,
    run_queue,
    run_task_afk,
    strip_unity_locks,
)
from aas_lite.config import RepoConfig
from aas_lite.oracle import CmdResult
from aas_lite.receipt import sign_receipt


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return res.stdout.strip()


class TestUnityLocksAndWarmSlot(unittest.TestCase):
    """Tests for strip_unity_locks, bootstrap_warm_slot, and reset_warm_slot."""

    def test_strip_unity_locks_removes_locks_and_temp_but_keeps_artifact_db(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aas-unity-") as tmp:
            slot = Path(tmp)
            lib = slot / "Library"
            temp_dir = slot / "Temp"
            lib.mkdir()
            temp_dir.mkdir()

            editor_instance = lib / "EditorInstance.json"
            foo_lock = lib / "foo-lock"
            unity_lockfile = lib / "UnityLockfile"
            artifact_db = lib / "ArtifactDB"
            temp_file = temp_dir / "shader.tmp"

            editor_instance.write_text('{"process_id": 42}', encoding="utf-8")
            foo_lock.write_text("locked", encoding="utf-8")
            unity_lockfile.write_text("locked", encoding="utf-8")
            artifact_db.write_bytes(b"artifact-db-binary-data")
            temp_file.write_text("stale", encoding="utf-8")

            removed = strip_unity_locks(slot)

            self.assertFalse(editor_instance.exists())
            self.assertFalse(foo_lock.exists())
            self.assertFalse(unity_lockfile.exists())
            self.assertFalse(temp_dir.exists())
            self.assertTrue(artifact_db.exists())
            self.assertEqual(artifact_db.read_bytes(), b"artifact-db-binary-data")

            self.assertIn("Library/EditorInstance.json", removed)
            self.assertIn("Library/foo-lock", removed)
            self.assertIn("Library/UnityLockfile", removed)
            self.assertIn("Temp", removed)

    def test_bootstrap_and_reset_warm_slot_preserves_gitignored_cache_same_volume(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aas-warm-") as tmp:
            root = Path(os.path.realpath(tmp))
            repo = root / "repo"
            slot = root / "warm-slot"
            repo.mkdir()

            _git(repo, "init")
            _git(repo, "config", "user.email", "qa@example.com")
            _git(repo, "config", "user.name", "QA Tester")
            (repo / ".gitignore").write_text("Library/\n.gradle/\nTemp/\n", encoding="utf-8")
            (repo / "tracked.txt").write_text("baseline-v1\n", encoding="utf-8")
            _git(repo, "add", ".gitignore", "tracked.txt")
            _git(repo, "commit", "-m", "initial commit")

            # Seed gitignored cache directory plus Unity lock/temp files in source repo.
            (repo / "Library").mkdir()
            (repo / "Library" / "ArtifactDB").write_text("cached-artifacts-v1", encoding="utf-8")
            (repo / "Library" / "EditorInstance.json").write_text('{"pid":99}', encoding="utf-8")
            (repo / "Library" / "foo-lock").write_text("lock", encoding="utf-8")
            (repo / "Temp").mkdir()
            (repo / "Temp" / "old.tmp").write_text("old", encoding="utf-8")

            info = bootstrap_warm_slot(repo, slot, cow_dirs=("Library",), min_free_gb=0.01)

            self.assertTrue(info["created"])
            self.assertTrue(info["same_volume"])
            self.assertIn("Library", info["cloned"])
            self.assertEqual(info["skipped_cross_volume"], [])
            self.assertIn("Library/EditorInstance.json", info["stripped_locks"])
            self.assertIn("Library/foo-lock", info["stripped_locks"])
            self.assertTrue((slot / "Library" / "ArtifactDB").is_file())
            self.assertEqual((slot / "Library" / "ArtifactDB").read_text(encoding="utf-8"), "cached-artifacts-v1")
            self.assertFalse((slot / "Library" / "EditorInstance.json").exists())
            self.assertFalse((slot / "Library" / "foo-lock").exists())

            # Dirty tracked file, add untracked junk, and update gitignored cache in slot.
            (slot / "tracked.txt").write_text("modified-by-author\n", encoding="utf-8")
            (slot / "junk_untracked.txt").write_text("junk", encoding="utf-8")
            (slot / "Library" / "ArtifactDB").write_text("warmed-artifacts-v2", encoding="utf-8")

            reset_warm_slot(slot)

            self.assertEqual((slot / "tracked.txt").read_text(encoding="utf-8"), "baseline-v1\n")
            self.assertFalse((slot / "junk_untracked.txt").exists())
            # Gitignored CoW cache MUST survive reset_warm_slot (`git clean -fd`, NOT `-fdx`).
            self.assertTrue((slot / "Library" / "ArtifactDB").is_file())
            self.assertEqual((slot / "Library" / "ArtifactDB").read_text(encoding="utf-8"), "warmed-artifacts-v2")

            # Re-bootstrapping an existing slot resets it without recreating worktree and keeps cache.
            (slot / "tracked.txt").write_text("dirty-again\n", encoding="utf-8")
            info2 = bootstrap_warm_slot(repo, slot, cow_dirs=("Library",), min_free_gb=0.01)
            self.assertFalse(info2["created"])
            self.assertEqual((slot / "tracked.txt").read_text(encoding="utf-8"), "baseline-v1\n")
            self.assertEqual((slot / "Library" / "ArtifactDB").read_text(encoding="utf-8"), "warmed-artifacts-v2")

    def test_bootstrap_warm_slot_rejects_insufficient_disk_space(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aas-disk-") as tmp:
            root = Path(tmp)
            with self.assertRaises(RuntimeError) as ctx:
                bootstrap_warm_slot(root / "repo", root / "slot", min_free_gb=1e9)
            self.assertIn("Insufficient free disk space", str(ctx.exception))


class TestResourceLock(unittest.TestCase):
    """Tests for fcntl.flock-based ResourceLock."""

    def test_non_blocking_second_acquisition_blocked_and_releases_cleanly(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aas-lock-") as tmp:
            lock_path = Path(tmp) / "locks" / "heavy-build.lock"
            first = ResourceLock(lock_path, blocking=False)
            first.acquire()
            try:
                self.assertEqual(lock_path.read_text(encoding="ascii").strip(), str(os.getpid()))

                second = ResourceLock(lock_path, blocking=False)
                with self.assertRaises(TimeoutError):
                    second.acquire()

                timed = ResourceLock(lock_path, blocking=True, timeout_sec=0.1)
                with self.assertRaises(TimeoutError):
                    timed.acquire()
            finally:
                first.release()

            # Calling release again is a safe no-op, and a new acquisition succeeds cleanly.
            first.release()
            with ResourceLock(lock_path, blocking=False) as reacquired:
                self.assertIsNotNone(reacquired)

    def test_context_manager_releases_lock_on_exception(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aas-lock-exc-") as tmp:
            lock_path = Path(tmp) / "device.lock"
            with self.assertRaises(ValueError):
                with ResourceLock(lock_path, blocking=False):
                    raise ValueError("simulated failure")

            with ResourceLock(lock_path, blocking=False):
                pass


class TestOscillationAndCircuitBreaker(unittest.TestCase):
    """Tests for OscillationTracker and QueueCircuitBreaker."""

    def test_oscillation_tracker_detects_non_adjacent_aba_error_digest(self) -> None:
        tracker = OscillationTracker()
        tripped1, reason1 = tracker.record(1, error_text="AssertionError: expected 1 got 2", tree_hash="tree-1")
        self.assertFalse(tripped1)
        self.assertEqual(reason1, "")

        tripped2, reason2 = tracker.record(2, error_text="KeyError: 'missing_field'", tree_hash="tree-2")
        self.assertFalse(tripped2)
        self.assertEqual(reason2, "")

        # Same error A again (even with different whitespace) in round 3 triggers A -> B -> A detection.
        tripped3, reason3 = tracker.record(3, error_text="  AssertionError:\nexpected   1 got 2  ", tree_hash="tree-3")
        self.assertTrue(tripped3)
        self.assertIn("oscillation", reason3)
        self.assertIn("round 1", reason3)

    def test_oscillation_tracker_detects_duplicate_tree_hash(self) -> None:
        tracker = OscillationTracker()
        tripped1, _ = tracker.record(1, error_text="error alpha", tree_hash="deadbeef12345678")
        self.assertFalse(tripped1)

        tripped2, reason2 = tracker.record(2, error_text="error beta", tree_hash="deadbeef12345678")
        self.assertTrue(tripped2)
        self.assertIn("tree hash", reason2)
        self.assertIn("round 1", reason2)

    def test_queue_circuit_breaker_trips_after_3_blocked_and_resets_on_pass(self) -> None:
        breaker = QueueCircuitBreaker(max_consecutive_blocked=3)

        self.assertFalse(breaker.record_outcome(False, "task-1"))
        self.assertEqual(breaker.consecutive_blocked, 1)
        self.assertFalse(breaker.halted)

        self.assertFalse(breaker.record_outcome(False, "task-2"))
        self.assertEqual(breaker.consecutive_blocked, 2)
        self.assertFalse(breaker.halted)

        # A pass resets the consecutive counter back to zero.
        self.assertFalse(breaker.record_outcome(True, "task-3"))
        self.assertEqual(breaker.consecutive_blocked, 0)
        self.assertFalse(breaker.halted)

        # Now three consecutive blocked tasks trip the breaker.
        self.assertFalse(breaker.record_outcome(False, "task-4"))
        self.assertFalse(breaker.record_outcome(False, "task-5"))
        self.assertTrue(breaker.record_outcome(False, "task-6"))
        self.assertTrue(breaker.halted)
        self.assertIn("3 consecutive blocked", breaker.halt_reason)
        self.assertIn("task-6", breaker.halt_reason)

    def test_run_queue_stops_remaining_tasks_when_breaker_trips(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aas-queue-") as tmp:
            qdir = Path(tmp) / "queue"
            qdir.mkdir()
            for idx in range(1, 6):
                (qdir / f"0{idx}-task.md").write_text(f"# Task {idx}\nAC-1: work\n", encoding="utf-8")

            alerts: list[str] = []
            res = run_queue(
                tmp,
                qdir,
                max_consecutive_blocked=3,
                task_runner_fn=lambda spec: {"ok": False, "status": "blocked"},
                notify_fn=lambda msg: alerts.append(msg) or True,
            )
            self.assertFalse(res["ok"])
            self.assertTrue(res["halted"])
            self.assertEqual(len(res["results"]), 3)
            self.assertEqual(res["remaining"], ["04-task.md", "05-task.md"])
            self.assertEqual(len(alerts), 1)


class TestLandTaskAndCliBuilder(unittest.TestCase):
    """Tests for land_task security gates and build_author_cli_cmd."""

    def setUp(self) -> None:
        self.hmac_key = b"k" * 32
        self.fp = "a" * 64

    def _signed_receipt(self, *, ok: bool = True, fp: str | None = None) -> dict[str, Any]:
        return sign_receipt(
            {"ok": ok, "diff_fingerprint": self.fp if fp is None else fp},
            self.hmac_key,
        )

    def test_land_task_rejects_missing_or_tampered_hmac_and_fp_mismatch(self) -> None:
        cfg = RepoConfig(land_mode="merge", finos_mode=False)
        commands: list[list[str]] = []

        def fake_runner(cmd: list[str], cwd: Path, **kwargs: Any) -> CmdResult:
            commands.append(list(cmd))
            return CmdResult(returncode=0)

        # Missing HMAC signature.
        res_missing = land_task(
            "/tmp/wt",
            base_ref="HEAD",
            branch="aas/task",
            receipt_data={"ok": True, "diff_fingerprint": self.fp},
            hmac_key=self.hmac_key,
            config=cfg,
            run_cmd_fn=fake_runner,
            diff_fp_fn=lambda _wt, _base: self.fp,
        )
        self.assertFalse(res_missing["ok"])
        self.assertEqual(res_missing["action"], "blocked")
        self.assertIn("HMAC", res_missing["error"])

        # Tampered receipt payload after signing.
        tampered = self._signed_receipt()
        tampered["diff_fingerprint"] = "b" * 64
        res_tampered = land_task(
            "/tmp/wt",
            base_ref="HEAD",
            branch="aas/task",
            receipt_data=tampered,
            hmac_key=self.hmac_key,
            config=cfg,
            run_cmd_fn=fake_runner,
            diff_fp_fn=lambda _wt, _base: "b" * 64,
        )
        self.assertFalse(res_tampered["ok"])
        self.assertEqual(res_tampered["action"], "blocked")
        self.assertIn("HMAC", res_tampered["error"])

        # Validly signed receipt with ok=False must be blocked.
        res_not_ok = land_task(
            "/tmp/wt",
            base_ref="HEAD",
            branch="aas/task",
            receipt_data=self._signed_receipt(ok=False),
            hmac_key=self.hmac_key,
            config=cfg,
            run_cmd_fn=fake_runner,
            diff_fp_fn=lambda _wt, _base: self.fp,
        )
        self.assertFalse(res_not_ok["ok"])
        self.assertEqual(res_not_ok["action"], "blocked")

        # Validly signed receipt whose diff_fingerprint does not match live worktree diff.
        res_fp_mismatch = land_task(
            "/tmp/wt",
            base_ref="HEAD",
            branch="aas/task",
            receipt_data=self._signed_receipt(fp=self.fp),
            hmac_key=self.hmac_key,
            config=cfg,
            run_cmd_fn=fake_runner,
            diff_fp_fn=lambda _wt, _base: "c" * 64,
        )
        self.assertFalse(res_fp_mismatch["ok"])
        self.assertEqual(res_fp_mismatch["action"], "blocked")
        self.assertIn("diff_fingerprint", res_fp_mismatch["error"])

        # None of the blocked cases should invoke git push/merge or gh.
        self.assertEqual(commands, [])

    def test_land_task_strictly_blocks_auto_merge_for_finos_mode_and_pr_mode(self) -> None:
        receipt = self._signed_receipt()

        # Case 1: finos_mode=True (even if caller requests land_mode="merge" or mutates it later).
        finos_cfg = RepoConfig(finos_mode=True, land_mode="merge")
        self.assertEqual(finos_cfg.land_mode, "pr")
        finos_cfg.land_mode = "merge"  # force mutation to verify defense-in-depth inside land_task

        finos_cmds: list[list[str]] = []

        def finos_runner(cmd: list[str], cwd: Path, **kwargs: Any) -> CmdResult:
            finos_cmds.append(list(cmd))
            if cmd[0] == "gh":
                return CmdResult(returncode=0, stdout="https://github.com/org/repo/pull/42\n")
            return CmdResult(returncode=0)

        res_finos = land_task(
            "/tmp/wt",
            base_ref="HEAD",
            branch="aas/finos-fix",
            receipt_data=receipt,
            hmac_key=self.hmac_key,
            config=finos_cfg,
            run_cmd_fn=finos_runner,
            diff_fp_fn=lambda _wt, _base: self.fp,
        )
        self.assertTrue(res_finos["ok"])
        self.assertEqual(res_finos["action"], "pr")
        self.assertEqual(res_finos["pr_url"], "https://github.com/org/repo/pull/42")
        self.assertFalse(any("merge" in cmd for cmd in finos_cmds), f"unexpected merge in finos_mode: {finos_cmds}")
        self.assertEqual(finos_cmds[0][0], "git")
        self.assertIn("push", finos_cmds[0])
        self.assertEqual(finos_cmds[1][:3], ["gh", "pr", "create"])

        # Case 2: land_mode="pr" (non-FinOS).
        pr_cfg = RepoConfig(finos_mode=False, land_mode="pr")
        pr_cmds: list[list[str]] = []

        def pr_runner(cmd: list[str], cwd: Path, **kwargs: Any) -> CmdResult:
            pr_cmds.append(list(cmd))
            if cmd[0] == "gh":
                return CmdResult(returncode=0, stdout="https://github.com/org/repo/pull/43\n")
            return CmdResult(returncode=0)

        res_pr = land_task(
            "/tmp/wt",
            base_ref="HEAD",
            branch="aas/pr-fix",
            receipt_data=receipt,
            hmac_key=self.hmac_key,
            config=pr_cfg,
            run_cmd_fn=pr_runner,
            diff_fp_fn=lambda _wt, _base: self.fp,
        )
        self.assertTrue(res_pr["ok"])
        self.assertEqual(res_pr["action"], "pr")
        self.assertFalse(any("merge" in cmd for cmd in pr_cmds), f"unexpected merge in pr mode: {pr_cmds}")

        # Case 3: explicit merge mode without finos_mode/no_auto_merge pushes branch, creates PR, and merges with --match-head-commit.
        merge_cfg = RepoConfig(finos_mode=False, no_auto_merge=False, land_mode="merge")
        merge_cmds: list[list[str]] = []

        def merge_runner(cmd: list[str], cwd: Path, **kwargs: Any) -> CmdResult:
            merge_cmds.append(list(cmd))
            if cmd[:3] == ["gh", "pr", "create"]:
                return CmdResult(returncode=0, stdout="https://github.com/org/repo/pull/99\n")
            if "rev-parse" in cmd:
                return CmdResult(returncode=0, stdout="deadbeef1234567890\n")
            return CmdResult(returncode=0)

        res_merge = land_task(
            "/tmp/wt",
            base_ref="HEAD",
            branch="aas/merge-fix",
            receipt_data=receipt,
            hmac_key=self.hmac_key,
            config=merge_cfg,
            run_cmd_fn=merge_runner,
            diff_fp_fn=lambda _wt, _base: self.fp,
        )
        self.assertTrue(res_merge["ok"])
        self.assertEqual(res_merge["action"], "merge")
        self.assertEqual(len(merge_cmds), 4)
        self.assertEqual(merge_cmds[0][3], "push")
        self.assertEqual(merge_cmds[1][:3], ["gh", "pr", "create"])
        self.assertEqual(merge_cmds[3][:3], ["gh", "pr", "merge"])
        self.assertIn("--match-head-commit", merge_cmds[3])
        self.assertIn("deadbeef1234567890", merge_cmds[3])

    def test_build_author_cli_cmd_uses_zsh_ic_wrapper(self) -> None:
        cmd_plain = build_author_cli_cmd(
            "Fix bug with 'quotes'",
            worktree="/tmp/wt",
            tmp_dir="/tmp/tmp",
            core_dir="/tmp/core",
            max_turns=25,
            model="sonnet",
            use_sandbox=False,
        )
        self.assertEqual(cmd_plain[:2], ["/bin/zsh", "-ic"])
        self.assertIn("claude -p ", cmd_plain[2])
        self.assertIn("--max-turns 25", cmd_plain[2])
        self.assertIn("--no-session-persistence", cmd_plain[2])
        self.assertIn("--output-format json", cmd_plain[2])
        self.assertIn("--model sonnet", cmd_plain[2])

        cmd_sandbox = build_author_cli_cmd(
            "Fix bug",
            worktree="/tmp/wt",
            tmp_dir="/tmp/tmp",
            core_dir="/tmp/core",
            allowed_claude_dir="/tmp/claude-profile",
            use_sandbox=True,
        )
        self.assertEqual(cmd_sandbox[0], "/usr/bin/sandbox-exec")
        sep_idx = cmd_sandbox.index("--")
        self.assertEqual(cmd_sandbox[sep_idx + 1 : sep_idx + 3], ["/bin/zsh", "-ic"])
        self.assertIn("claude -p ", cmd_sandbox[sep_idx + 3])


class TestRunTaskAfk(unittest.TestCase):
    """Tests for run_task_afk retry loop, landing, and max_rounds halt."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aas-afk-")
        self.root = Path(os.path.realpath(self._tmp.name))
        self.repo = self.root / "repo"
        self.core_dir = self.root / "core"
        self.repo.mkdir()
        self.core_dir.mkdir()
        self.spec = self.repo / "SPEC.md"
        self.spec.write_text("# Fix Null Check\n\n- AC-1: Handle null input safely\n", encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_fails_round_1_feeds_feedback_passes_round_2_and_lands(self) -> None:
        cfg = RepoConfig(max_rounds=3, cooldown_sec=0, land_mode="pr")
        prompts_seen: list[str] = []
        prior_findings_seen: list[list[dict[str, Any]]] = []
        land_calls: list[dict[str, Any]] = []

        def author_fn(*, round_num: int, prompt: str, worktree: Path, max_turns: int) -> dict[str, Any]:
            prompts_seen.append(prompt)
            return {"cost_usd": 0.25}

        def verify_fn(
            *,
            repo: Path,
            base_ref: str,
            spec_path: Path,
            expected_spec_sha: str,
            config: RepoConfig,
            hmac_key: bytes,
            prior_findings: list[dict[str, Any]],
        ) -> dict[str, Any]:
            prior_findings_seen.append(list(prior_findings))
            if len(prior_findings_seen) == 1:
                return {
                    "ok": False,
                    "retry_feedback": "Missing null guard in handler.py:18",
                    "findings": [{"id": "F-1", "severity": "P1"}],
                }
            return sign_receipt({"ok": True, "diff_fingerprint": "f" * 64}, hmac_key)

        def land_fn(**kwargs: Any) -> dict[str, Any]:
            land_calls.append(kwargs)
            return {"ok": True, "action": "pr", "pr_url": "https://github.com/org/repo/pull/99"}

        res = run_task_afk(
            self.repo,
            self.spec,
            config=cfg,
            core_dir=self.core_dir,
            author_fn=author_fn,
            verify_fn=verify_fn,
            land_fn=land_fn,
            tree_hash_fn=lambda _wt: f"tree-round-{len(prompts_seen)}",
        )

        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "landed")
        self.assertEqual(res["rounds"], 2)
        self.assertAlmostEqual(res["spent_usd"], 0.5)
        self.assertEqual(len(prompts_seen), 2)
        self.assertNotIn("Previous Verification Feedback", prompts_seen[0])
        self.assertIn("Missing null guard in handler.py:18", prompts_seen[1])
        self.assertEqual(prior_findings_seen[0], [])
        self.assertEqual(prior_findings_seen[1], [{"id": "F-1", "severity": "P1"}])
        self.assertEqual(len(land_calls), 1)
        self.assertEqual(res["land"]["action"], "pr")

    def test_halts_at_max_rounds_3_on_persistent_fail(self) -> None:
        cfg = RepoConfig(max_rounds=3, cooldown_sec=0)
        author_rounds: list[int] = []
        land_called = False

        def author_fn(*, round_num: int, prompt: str, worktree: Path, max_turns: int) -> dict[str, Any]:
            author_rounds.append(round_num)
            return {"cost_usd": 0.1}

        def verify_fn(**kwargs: Any) -> dict[str, Any]:
            idx = len(author_rounds)
            return {
                "ok": False,
                "retry_feedback": f"distinct failure round {idx}",
                "findings": [{"id": f"F-{idx}"}],
            }

        def land_fn(**kwargs: Any) -> dict[str, Any]:
            nonlocal land_called
            land_called = True
            return {"ok": True}

        res = run_task_afk(
            self.repo,
            self.spec,
            config=cfg,
            core_dir=self.core_dir,
            author_fn=author_fn,
            verify_fn=verify_fn,
            land_fn=land_fn,
            tree_hash_fn=lambda _wt: f"unique-tree-{len(author_rounds)}",
        )

        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "blocked")
        self.assertEqual(res["rounds"], 3)
        self.assertEqual(author_rounds, [1, 2, 3])
        self.assertFalse(land_called)
        self.assertIn("distinct failure round 3", res["reason"])


if __name__ == "__main__":
    unittest.main()
