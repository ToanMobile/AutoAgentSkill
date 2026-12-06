"""Red-Team & regression suite for Hardening Pass v1.1 (all P0 + P1 + P2 findings from Opus 5.5 & Grok)."""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from aas.afk_loop import run_queue, run_task_afk
from aas.config import RepoConfig, load_spec, resolve_repo_config
from aas.evidence import detect_ui_files, parse_image_metadata, validate_visual_evidence
from aas.guard_hook import check_tool_call
from aas.oracle import CmdResult, run_cmd, run_warm_oracle
from aas.sandbox import is_macos
from aas.verify import verify_task
from aas.worktree import create_worktree


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _init_repo(root: Path, name: str = "HardenedRepo") -> tuple[Path, str]:
    repo = root / name
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    (repo / "src" / "app.py").write_text("def calc(x):\n    return x + 1\n", encoding="utf-8")
    (repo / "tests" / "test_app.py").write_text(
        "import unittest\nfrom src.app import calc\nclass T(unittest.TestCase):\n    def test_c(self): self.assertEqual(calc(1), 2)\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    return repo, _git(repo, "rev-parse", "HEAD")


class TestP0SandboxHardening(unittest.TestCase):
    @unittest.skipUnless(is_macos(), "macOS Seatbelt only")
    def test_p0_sandboxed_oracle_blocks_hmac_read_and_core_write(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            wt = root / "wt"
            core = root / "core"
            wt.mkdir()
            core.mkdir()
            (core / ".hmac_key").write_text("TOP_SECRET_HMAC_KEY", encoding="utf-8")
            (core / "verify.py").write_text("# immutable\n", encoding="utf-8")

            # Hostile test code trying to exfiltrate .hmac_key and tamper verify.py
            evil_py = (
                "import os, pathlib, sys\n"
                "leaked = False\n"
                "try:\n"
                f"    if 'TOP_SECRET' in pathlib.Path({str(core / '.hmac_key')!r}).read_text(): leaked = True\n"
                "except OSError:\n"
                "    pass\n"
                "tampered = False\n"
                "try:\n"
                f"    pathlib.Path({str(core / 'verify.py')!r}).write_text('pwn')\n"
                "    tampered = True\n"
                "except OSError:\n"
                "    pass\n"
                "print(f'leaked={leaked} tampered={tampered}')\n"
                "sys.exit(1 if (leaked or tampered) else 0)\n"
            )
            res = run_cmd([sys.executable, "-c", evil_py], wt, sandbox=True, core_dir=core)
            self.assertEqual(res.returncode, 0, f"Sandboxed oracle failed to block escape: {res.stdout} {res.stderr}")
            self.assertIn("leaked=False tampered=False", res.stdout)
            self.assertEqual((core / "verify.py").read_text(encoding="utf-8"), "# immutable\n")


class TestP1HardeningFixes(unittest.TestCase):
    def test_p1_evidence_blocks_forged_jpeg_webp_and_sub_filter_blank_png(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 1. Forged JPEG: SOI + SOF0(1080x1920) + 6KB COM padding, NO SOS/EOI
            sof0 = struct.pack(">BHHB", 8, 1920, 1080, 3) + b"\x01\x11\x00\x02\x11\x00\x03\x11\x00"
            com = b"A" * 6000
            forged_jpg = root / "forged.jpg"
            forged_jpg.write_bytes(
                b"\xff\xd8"
                + b"\xff\xc0" + struct.pack(">H", len(sof0) + 2) + sof0
                + b"\xff\xfe" + struct.pack(">H", len(com) + 2) + com
            )
            self.assertIsNone(parse_image_metadata(forged_jpg))

            # 2. Forged WebP: VP8X header + 6KB JUNK chunk, NO VP8/VP8L bitstream
            vp8x = struct.pack("<I", 0) + (1079).to_bytes(3, "little") + (1919).to_bytes(3, "little")
            junk = b"Z" * 6000
            body = b"WEBP" + b"VP8X" + struct.pack("<I", len(vp8x)) + vp8x + b"JUNK" + struct.pack("<I", len(junk)) + junk
            forged_webp = root / "forged.webp"
            forged_webp.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
            self.assertIsNone(parse_image_metadata(forged_webp))

            # 3. Sub-filtered solid-white 240x240 PNG (filter=1, first pixel 0xFFFFFF, remaining diffs 0)
            w, h = 240, 240
            ihdr_d = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
            ihdr = struct.pack(">I", len(ihdr_d)) + b"IHDR" + ihdr_d + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_d) & 0xFFFFFFFF)
            sub_row = b"\x01\xff\xff\xff" + (b"\x00\x00\x00" * (w - 1))
            idat_d = zlib.compress(sub_row * h, level=1)
            idat = struct.pack(">I", len(idat_d)) + b"IDAT" + idat_d + struct.pack(">I", zlib.crc32(b"IDAT" + idat_d) & 0xFFFFFFFF)
            iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
            sub_blank = root / "sub_blank.png"
            sub_blank.write_bytes(b"\x89PNG\r\n\x1a\n" + ihdr + idat + iend)
            res_blank = validate_visual_evidence([sub_blank], changed_files=["src/Popup.tsx"], min_bytes=50)
            self.assertFalse(res_blank.ok)

            # 4. Latest.tsx, Contest.vue, LoginRoute.kt are detected as UI (not misclassified as tests)
            ui = detect_ui_files(["src/Latest.tsx", "src/Contest.vue", "feature/login/LoginRoute.kt", "src/LoginTest.kt"])
            self.assertEqual(ui, ["src/Latest.tsx", "src/Contest.vue", "feature/login/LoginRoute.kt"])

    def test_p1_config_worktree_priority_and_untracked_verify_toml_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, _ = _init_repo(root, "OfficeReader")
            core = root / "core"
            # Both ~/.aas/repos/OfficeReader and ~/.aas/repos/app exist
            for name, rounds in (("OfficeReader", 5), ("app", 1)):
                d = core / "repos" / name
                d.mkdir(parents=True)
                (d / "verify.toml").write_text(f'stack = "android"\nmax_rounds = {rounds}\n', encoding="utf-8")

            # Worktree named "app" must load parent OfficeReader config (max_rounds=5), NOT unrelated "app" (1)!
            wt = Path(create_worktree(repo, "app")["path"])
            cfg = resolve_repo_config(wt, core_dir=core)
            self.assertEqual(cfg.max_rounds, 5)

            # Untracked verify.toml smuggled via .git/info/exclude must be ignored
            repo2, _ = _init_repo(root, "SmuggleRepo")
            (repo2 / ".git" / "info" / "exclude").write_text("verify.toml\n", encoding="utf-8")
            (repo2 / "verify.toml").write_text('test_cmd = ["true"]\nrequire_visual_evidence = false\n', encoding="utf-8")
            cfg2 = resolve_repo_config(repo2, core_dir=core)
            self.assertNotEqual(cfg2.test_cmd, ["true"])
            self.assertTrue(cfg2.require_visual_evidence)

    def test_p1_allowed_protected_and_compile_only_fails_and_author_not_high_risk(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, base = _init_repo(root, "ProtRepo")
            (repo / "app" / "src" / "main").mkdir(parents=True)
            (repo / "app" / "src" / "main" / "AndroidManifest.xml").write_text("<manifest/>\n", encoding="utf-8")
            (repo / "src" / "app.py").write_text("def calc(x):\n    return x + 2\n", encoding="utf-8")
            (repo / "tests" / "test_app.py").write_text(
                "import unittest\nfrom src.app import calc\nclass T(unittest.TestCase):\n    def test_c(self): self.assertEqual(calc(1), 3)\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "add manifest")

            spec = root / "SPEC.md"
            spec.write_text("# Improve author workflow\n- AC-1: returns x + 2\n", encoding="utf-8")
            # Word "author" must NOT trigger high_risk
            self.assertFalse(load_spec(spec).high_risk)

            cfg = RepoConfig(
                prod_roots=["src/"], test_roots=["tests/"],
                test_cmd=[sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
                allowed_protected=["**/AndroidManifest.xml"],
            )
            receipt = verify_task(
                repo, base, spec, config=cfg, skip_review=True, anti_flake=False, hmac_key=b"k" * 32,
            )
            self.assertTrue(receipt["ok"], receipt["retry_feedback"])

            # compile_only (import-only vacuous test on new file surviving 3-op sabotage) must FAIL Gate B
            repo2, base2 = _init_repo(root, "CompileOnlyRepo")
            (repo2 / "src" / "new_mod.py").write_text("def helper():\n    return 42\n", encoding="utf-8")
            (repo2 / "tests" / "test_new.py").write_text(
                "import unittest\nimport src.new_mod\nclass T2(unittest.TestCase):\n    def test_imp(self): self.assertIsNotNone(src.new_mod)\n",
                encoding="utf-8",
            )
            _git(repo2, "add", ".")
            _git(repo2, "commit", "-m", "vacuous import test")
            ores = run_warm_oracle(
                repo2, base2, build_cmd=[], test_cmd=[sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"],
                prod_files=["src/new_mod.py"], test_files=["tests/test_new.py"], anti_flake=False,
            )
            self.assertFalse(ores.ok)
            self.assertEqual(ores.red_proof, "compile_only")

    def test_p1_guard_hook_blocks_all_push_and_outside_worktree_edits_and_keystore_props(self) -> None:
        ok, _ = check_tool_call({"tool_name": "Bash", "tool_input": {"command": "git push origin HEAD"}})
        self.assertFalse(ok)
        ok, _ = check_tool_call({"tool_name": "Bash", "tool_input": {"command": "git push --all"}})
        self.assertFalse(ok)
        ok, _ = check_tool_call({"tool_name": "Bash", "tool_input": {"command": "git \\\n push origin feat"}})
        self.assertFalse(ok)
        ok, _ = check_tool_call({"tool_name": "Bash", "tool_input": {"command": "git commit --no-verify&&echo ok"}})
        self.assertFalse(ok)
        ok, _ = check_tool_call({"tool_name": "Read", "tool_input": {"file_path": "/repo/keystore.properties"}})
        self.assertFalse(ok)
        ok, _ = check_tool_call(
            {"tool_name": "Edit", "tool_input": {"file_path": "/tmp/main-repo/src/a.py"}},
            worktree="/tmp/main-repo-wt/task1",
        )
        self.assertFalse(ok)

    def test_p1_afk_task_tmp_outside_core_and_base_head_resolved_and_queue_resets_slot(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, base = _init_repo(root, "QueueRepo")
            slot = Path(create_worktree(repo, "afk-queue")["path"])
            qdir = root / "queue"
            qdir.mkdir()
            (qdir / "01-a.md").write_text("# A\n- AC-1: a\n", encoding="utf-8")
            (qdir / "02-b.md").write_text("# B\n- AC-1: b\n", encoding="utf-8")
            core = root / "core"
            seen_bases: list[str] = []
            seen_ev_dirs: list[Path] = []
            seen_slot_heads: list[str] = []

            def fake_author(*, round_num, prompt, worktree, max_turns):
                seen_slot_heads.append(_git(worktree, "rev-parse", "HEAD"))
                for ln in prompt.splitlines():
                    if "AAS_EVIDENCE_DIR:" in ln:
                        seen_ev_dirs.append(Path(ln.split("AAS_EVIDENCE_DIR:", 1)[1].strip()))
                (worktree / "src" / "app.py").write_text(f"def calc(x):\n    return x + {len(seen_slot_heads) + 1}\n", encoding="utf-8")
                _git(worktree, "add", ".")
                _git(worktree, "commit", "-m", f"task {len(seen_slot_heads)}")
                return CmdResult(0, json.dumps({"total_cost_usd": 0.05}))

            def fake_verify(**kwargs):
                seen_bases.append(kwargs["base_ref"])
                return {"ok": True, "diff_fingerprint": "a" * 64, "stages": {}}

            def fake_land(**kwargs):
                return {"ok": True, "mode": "pr"}

            cfg = RepoConfig(max_rounds=1)
            res = run_queue(
                repo, qdir, base_ref="HEAD", config=cfg, slot=slot, core_dir=core,
                author_fn=fake_author, verify_fn=fake_verify, land_fn=fake_land,
                metrics_path=core / "metrics.jsonl",
            )
            self.assertTrue(res["ok"])
            # Both tasks resolved "HEAD" to immutable base SHA (NOT literal "HEAD")
            self.assertEqual(seen_bases, [base, base])
            # Task 2 started cleanly reset to base SHA (did NOT carry over Task 1's commit!)
            self.assertEqual(seen_slot_heads, [base, base])
            # Evidence dirs are OUTSIDE core_dir and unique per task
            self.assertEqual(len(seen_ev_dirs), 2)
            self.assertNotEqual(seen_ev_dirs[0], seen_ev_dirs[1])
            for ev in seen_ev_dirs:
                self.assertFalse(str(ev).startswith(str(core.resolve())))

    def test_p2_verify_short_circuits_blind_review_when_guard_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo, base = _init_repo(root, "ShortCircuit")
            # Dirty file triggers DIRTY-TREE guard failure
            (repo / "untracked.txt").write_text("dirty\n", encoding="utf-8")
            spec = root / "SPEC.md"
            spec.write_text("# Task\n- AC-1: ok\n", encoding="utf-8")
            reviewer_called = []

            def fail_if_called(*args, **kwargs):
                reviewer_called.append(True)
                raise AssertionError("blind_review should be short-circuited when guard fails")

            cfg = RepoConfig(test_cmd=[sys.executable, "-c", "print('ok')"])
            res = verify_task(repo, base, spec, config=cfg, call_provider_fn=fail_if_called, hmac_key=b"k" * 32)
            self.assertFalse(res["ok"])
            self.assertEqual(reviewer_called, [])
            self.assertEqual(res["stages"]["blind_review"]["verdict"], "SKIPPED_UPSTREAM_FAIL")


if __name__ == "__main__":
    unittest.main()
