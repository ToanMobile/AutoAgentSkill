"""Red->Green behavioral tests for all 8 audit findings (4 P1 + 4 P2)."""
from __future__ import annotations

import json
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from aas.afk_loop import build_author_cli_cmd, main as afk_main, run_task_afk, summarize_metrics
from aas.blind_review import run_blind_review
from aas.config import RepoConfig, detect_repo_config, load_spec
from aas.evidence import capture_android_screenshot, parse_image_metadata, validate_visual_evidence
from aas.guard import run_guard
from aas.oracle import CmdResult, run_warm_oracle, scope_gradle_test_cmd
from aas.verify import main as verify_main, resolve_default_base_ref
from aas.worktree import create_worktree


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _init_repo(root: Path, name: str = "AuditRepo") -> tuple[Path, str]:
    repo = root / name
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    (repo / "src" / "app.py").write_text("def val():\n    return 1\n", encoding="utf-8")
    (repo / "tests" / "test_app.py").write_text(
        "import unittest\nfrom src.app import val\nclass T(unittest.TestCase):\n    def test_v(self): self.assertEqual(val(), 1)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


def _make_real_png(path: Path, width: int = 240, height: int = 240, *, blank: bool = False) -> Path:
    """Create a genuine valid PNG whose IDAT decompresses to width*height RGB pixels."""
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
    rows = bytearray()
    if blank:
        row = b"\x00" + (b"\xff\xff\xff" * width)
        rows.extend(row * height)
    else:
        # Varied deterministic RGB pattern (~high entropy so compressed PNG > 5 KB)
        for y in range(height):
            rows.append(0)
            for x in range(width):
                rows.append((x * 7 + y * 13) & 0xFF)
                rows.append((x * 3 ^ y * 11) & 0xFF)
                rows.append((x * 17 + y * 5) & 0xFF)
    idat_data = zlib.compress(bytes(rows), level=1)
    idat = struct.pack(">I", len(idat_data)) + b"IDAT" + idat_data + struct.pack(">I", zlib.crc32(b"IDAT" + idat_data) & 0xFFFFFFFF)
    iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(sig + ihdr + idat + iend)
    return path


def _make_forged_ihdr_png(path: Path) -> Path:
    """Create a forged PNG claiming 1080x2400 in IHDR but containing only a 1-pixel IDAT + 6KB tEXt."""
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", 1080, 2400, 8, 2, 0, 0, 0)
    ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
    idat_data = zlib.compress(b"\x00\x11\x22\x33")
    idat = struct.pack(">I", len(idat_data)) + b"IDAT" + idat_data + struct.pack(">I", zlib.crc32(b"IDAT" + idat_data) & 0xFFFFFFFF)
    txt_data = b"Comment\x00" + (b"A" * 6000)
    txt = struct.pack(">I", len(txt_data)) + b"tEXt" + txt_data + struct.pack(">I", zlib.crc32(b"tEXt" + txt_data) & 0xFFFFFFFF)
    iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(sig + ihdr + idat + txt + iend)
    return path


class TestP1AuditFixes(unittest.TestCase):
    def test_p1_1_afk_main_bootstraps_isolated_worktree_not_main(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, _ = _init_repo(root, "MainApp")
            spec = root / "task-1.md"
            spec.write_text("# Fix\n- AC-1: returns 2\n", encoding="utf-8")
            core = root / "core"
            captured_slots: list[Path] = []

            def fake_run_task_afk(r, s, **kwargs):
                slot = kwargs.get("slot")
                self.assertIsNotNone(slot, "afk_loop.main must pass an isolated worktree slot")
                slot_p = Path(slot)
                captured_slots.append(slot_p)
                self.assertNotEqual(slot_p.resolve(), repo.resolve())
                self.assertTrue(slot_p.is_dir())
                return {"ok": True, "status": "landed", "rounds": 1, "spent_usd": 0.1}

            with mock.patch("aas.afk_loop.run_task_afk", side_effect=fake_run_task_afk):
                rc = afk_main(["run", "--repo", str(repo), "--spec", str(spec), "--core-dir", str(core), "--json"])
            self.assertEqual(rc, 0)
            self.assertEqual(len(captured_slots), 1)
            self.assertEqual(_git(repo, "status", "--short"), "")

    def test_p1_2_run_task_afk_wires_evidence_dir_into_prompt_and_verify(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, base = _init_repo(root, "UiAfk")
            spec = root / "ui-task.md"
            spec.write_text("# UI Fix\n- AC-1: render popup\n", encoding="utf-8")
            core = root / "core"
            cfg = RepoConfig(
                prod_roots=["src/"], test_roots=["tests/"],
                test_cmd=["python3", "-B", "-m", "unittest", "discover", "-s", "tests"],
                require_visual_evidence=True,
                max_rounds=1,
            )

            def fake_author(*, round_num, prompt, worktree, max_turns):
                # Prompt must tell Author where to save visual acceptance screenshots
                self.assertIn("evidence", prompt.lower())
                # Extract the evidence dir path mentioned in prompt
                ev_dir = None
                for line in prompt.splitlines():
                    if "AAS_EVIDENCE_DIR:" in line:
                        ev_dir = Path(line.split("AAS_EVIDENCE_DIR:", 1)[1].strip())
                        break
                self.assertIsNotNone(ev_dir, "Prompt must specify AAS_EVIDENCE_DIR")
                assert ev_dir is not None
                _make_real_png(ev_dir / "pass.png", 240, 240, blank=False)
                # Commit a UI change + passing behavioral test
                (worktree / "src" / "PopupDialog.tsx").write_text("export const Popup = () => 'ok';\n", encoding="utf-8")
                (worktree / "src" / "app.py").write_text("def val():\n    return 2\n", encoding="utf-8")
                (worktree / "tests" / "test_app.py").write_text(
                    "import unittest\nfrom src.app import val\nclass T(unittest.TestCase):\n    def test_v(self): self.assertEqual(val(), 2)\n",
                    encoding="utf-8",
                )
                _git(worktree, "add", ".")
                _git(worktree, "commit", "-m", "ui fix")
                return CmdResult(0, json.dumps({"total_cost_usd": 0.1}))

            def fake_land(**kwargs):
                return {"ok": True, "mode": "pr"}

            with mock.patch("aas.afk_loop.verify_task", wraps=__import__("aas.verify", fromlist=["verify_task"]).verify_task) as spy_verify:
                # Skip blind review by stubbing run_blind_review to PASS
                from aas.blind_review import ReviewResult, SeatResult
                with mock.patch("aas.verify.run_blind_review", return_value=ReviewResult(True, "PASS", [SeatResult("grok", "PASS", "fp")])):
                    res = run_task_afk(
                        repo, spec, base_ref=base, config=cfg, core_dir=core,
                        author_fn=fake_author, land_fn=fake_land,
                    )
            self.assertTrue(res["ok"], res)
            self.assertTrue(res["receipt"]["stages"]["visual_evidence"]["ok"])
            self.assertEqual(len(res["receipt"]["stages"]["visual_evidence"]["artifacts"]), 1)
            self.assertTrue(spy_verify.called)

    def test_p1_3_high_risk_blind_review_degrades_gracefully_when_grok_down_and_claude_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, base = _init_repo(root, "AuthRepo")
            (repo / "src" / "app.py").write_text("def val():\n    return 2\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "auth fix")
            spec_p = root / "SPEC.md"
            spec_p.write_text("# Auth Security Fix\n- AC-1: auth returns 2\n", encoding="utf-8")
            spec = load_spec(spec_p)
            self.assertTrue(spec.high_risk)
            fp = run_guard(repo, base, prod_roots=["src/"], test_roots=["tests/"]).diff_fingerprint
            calls: list[tuple[str, str]] = []

            def fake_provider(prov: str, prompt: str, checkout: Path, effort: str) -> str:
                calls.append((prov, effort))
                if prov == "grok":
                    raise RuntimeError("grok timed out after 480s")
                return json.dumps({
                    "verdict": "PASS",
                    "diff_fingerprint": fp,
                    "ac_matrix": [{"ac_id": "AC-1", "met": True, "evidence": "src/app.py:1"}],
                    "files_checked": ["src/app.py"],
                    "findings": [],
                })

            cfg = RepoConfig(providers=["claude", "grok"], author_provider="claude", reviewer_fallback=True, web_search_ok=False)
            res = run_blind_review(repo, base, spec, ["src/app.py"], {}, cfg, call_provider_fn=fake_provider)
            self.assertTrue(res.ok, res.errors)
            self.assertTrue(res.fallback_used)
            self.assertTrue(res.force_pr_only)
            self.assertEqual(calls, [("grok", "high"), ("grok", "diff-only"), ("claude-adversarial", "high")])

    def test_p1_4_evidence_rejects_forged_ihdr_and_blank_white_png_and_atomic_snap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            forged = _make_forged_ihdr_png(root / "forged.png")
            self.assertIsNone(parse_image_metadata(forged))
            res_forged = validate_visual_evidence([forged], changed_files=["src/Popup.tsx"])
            self.assertFalse(res_forged.ok)

            blank = _make_real_png(root / "blank.png", 240, 240, blank=True)
            res_blank = validate_visual_evidence([blank], changed_files=["src/Popup.tsx"], min_bytes=100)
            self.assertFalse(res_blank.ok)

            real = _make_real_png(root / "real.png", 240, 240, blank=False)
            res_real = validate_visual_evidence([real], changed_files=["src/Popup.tsx"])
            self.assertTrue(res_real.ok, res_real.errors)

            # capture_android_screenshot must NOT leave corrupt file when adb outputs text error
            out_png = root / "corrupt_snap.png"
            fake_proc = subprocess.CompletedProcess(["adb"], 0, stdout=b"error: device offline\n", stderr=b"")
            with mock.patch("shutil.which", return_value="/usr/bin/adb"), mock.patch("subprocess.run", return_value=fake_proc):
                with self.assertRaises(RuntimeError):
                    capture_android_screenshot(out_png)
            self.assertFalse(out_png.exists(), "Failed capture must not leave corrupt .png on disk")


class TestP2AuditFixes(unittest.TestCase):
    def test_p2_5_gradle_scoping_preserves_flag_args_and_respects_base_test_count(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            wt = Path(td) / "MultiMod"
            for rel in ("settings.gradle.kts", "gradlew", "core/common/build.gradle.kts", "core/data/build.gradle.kts"):
                p = wt / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("// stub\n", encoding="utf-8")

            cmd = ["./gradlew", "testDebugUnitTest", "-x", "lint", "-P", "ci=true", "--rerun"]
            scoped, _ = scope_gradle_test_cmd(
                wt, cmd, ["**/build/test-results/**/*.xml"],
                changed_files=["core/common/src/main/A.kt", "core/data/src/main/B.kt"],
            )
            self.assertEqual(
                scoped,
                ["./gradlew", ":core:common:testDebugUnitTest", "--rerun", ":core:data:testDebugUnitTest", "--rerun", "-x", "lint", "-P", "ci=true"],
            )

            # When base_test_count is explicitly set, run_warm_oracle must NOT narrow Gradle command
            seen_cmds: list[list[str]] = []

            def fake_run(c, cwd, timeout=300):
                seen_cmds.append(list(c))
                return CmdResult(0, "ok", "")

            run_warm_oracle(
                wt, "HEAD", build_cmd=[], test_cmd=["./gradlew", "testDebugUnitTest", "--rerun"],
                prod_files=[], test_files=["core/common/src/test/ATest.kt"],
                base_test_count=1000, anti_flake=False, run_cmd_fn=fake_run,
            )
            self.assertIn("testDebugUnitTest", seen_cmds[0])

    def test_p2_6_build_author_cli_cmd_wires_guard_hook_settings(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wt, tmp_d, core = root / "wt", root / "tmp", root / "core"
            for d in (wt, tmp_d, core):
                d.mkdir()
            cmd = build_author_cli_cmd("do task", worktree=wt, tmp_dir=tmp_d, core_dir=core, use_sandbox=False)
            hook_cfg = tmp_d / "hook_settings.json"
            self.assertTrue(hook_cfg.is_file(), "hook_settings.json must be generated")
            data = json.loads(hook_cfg.read_text(encoding="utf-8"))
            self.assertIn("aas.guard_hook", json.dumps(data))
            self.assertIn("--settings", " ".join(cmd))

    def test_p2_7_worktree_strips_unity_locks_and_android_cow_excludes_build(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Android detect_repo_config must not CoW-copy dirty 'build' outputs
            and_repo = root / "AndApp"
            and_repo.mkdir()
            (and_repo / "gradlew").write_text("#!/bin/sh\n", encoding="utf-8")
            self.assertNotIn("build", detect_repo_config(and_repo).cow_dirs)

            # Unity create_worktree must strip Library/UnityLockfile
            u_repo, _ = _init_repo(root, "UnityGame")
            (u_repo / ".gitignore").write_text("Library/\n", encoding="utf-8")
            _git(u_repo, "add", ".gitignore")
            _git(u_repo, "commit", "-m", "ignore Library")
            (u_repo / "Library").mkdir()
            (u_repo / "Library" / "UnityLockfile").write_text("locked", encoding="utf-8")
            (u_repo / "Library" / "cache.bin").write_bytes(b"abc")
            info = create_worktree(u_repo, "fix-hud", cow_dirs=["Library"])
            wt = Path(info["path"])
            self.assertTrue((wt / "Library" / "cache.bin").is_file())
            self.assertFalse((wt / "Library" / "UnityLockfile").exists())

    def test_p2_8_verify_default_base_resolves_merge_base_and_records_parent_repo_name(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, base = _init_repo(root, "OfficeReader")
            info = create_worktree(repo, "my-fix")
            wt = Path(info["path"])
            (wt / "src" / "app.py").write_text("def val():\n    return 99\n", encoding="utf-8")
            (wt / "tests" / "test_app.py").write_text(
                "import unittest\nfrom src.app import val\nclass T(unittest.TestCase):\n    def test_v(self): self.assertEqual(val(), 99)\n",
                encoding="utf-8",
            )
            _git(wt, "add", ".")
            _git(wt, "commit", "-m", "change in wt")

            # Default base resolution on branch aas/my-fix must resolve to main's base SHA (not HEAD!)
            resolved_base = resolve_default_base_ref(wt)
            self.assertEqual(resolved_base, base)

            spec = root / "SPEC.md"
            spec.write_text("# Fix\n- AC-1: returns 99\n", encoding="utf-8")
            cfg = root / "verify.toml"
            cfg.write_text('test_cmd = ["python3", "-B", "-m", "unittest", "discover", "-s", "tests"]\n', encoding="utf-8")
            core = root / "core"

            # Run verify_main WITHOUT --base (should auto-resolve base!) and verify metrics repo name is OfficeReader
            rc = verify_main([
                "run", "--repo", str(wt), "--spec", str(spec), "--config", str(cfg),
                "--skip-review", "--no-anti-flake", "--core-dir", str(core),
                "--hmac-key", str(core / ".hmac_key"),
            ])
            self.assertEqual(rc, 0)
            summary = summarize_metrics(core / "metrics.jsonl")
            self.assertEqual(summary["by_repo"], {"OfficeReader": 1})


if __name__ == "__main__":
    unittest.main()
