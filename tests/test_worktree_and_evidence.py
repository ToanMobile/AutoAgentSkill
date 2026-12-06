"""Behavioral Red->Green tests for `aas.worktree` (Worktree-First isolation) and `aas.evidence` (Gate D)."""
from __future__ import annotations

import os
import struct
import subprocess
import tempfile
import time
import unittest
import zlib
from pathlib import Path

from aas.config import RepoConfig
from aas.evidence import (
    detect_ui_files,
    parse_image_metadata,
    validate_visual_evidence,
)
from aas.verify import verify_task
from aas.worktree import clean_worktree, create_worktree, list_worktrees, slugify_task


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _init_git_repo(root: Path, name: str = "DemoApp") -> Path:
    repo = root / name
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "src").mkdir()
    (repo / "tests").mkdir()
    (repo / "src" / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    (repo / "tests" / "test_app.py").write_text(
        "import unittest\nfrom src.app import greet\nclass T(unittest.TestCase):\n    def test_g(self): self.assertEqual(greet(), 'hi')\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    return repo


def _make_valid_png(path: Path, width: int = 360, height: int = 640, pad_bytes: int = 6000) -> Path:
    """Create a genuine valid PNG with real width*height RGB scanlines."""
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr_crc = struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF)
    ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + ihdr_crc
    rows = bytearray()
    if pad_bytes < 500:
        # Small non-blank pattern that compresses well below 5 KB for the min_bytes test
        row_a = b"\x00" + (b"\x10\x20\x30" * width)
        row_b = b"\x00" + (b"\x40\x50\x60" * width)
        rows.extend(row_a)
        rows.extend(row_b * (height - 1))
        idat_data = zlib.compress(bytes(rows), level=9)
    else:
        # Varied deterministic RGB pattern whose real compressed IDAT exceeds 5 KB
        for y in range(height):
            rows.append(0)
            for x in range(width):
                rows.append((x * 7 + y * 13) & 0xFF)
                rows.append((x * 3 ^ y * 11) & 0xFF)
                rows.append((x * 17 + y * 5) & 0xFF)
        idat_data = zlib.compress(bytes(rows), level=1)
    idat_crc = struct.pack(">I", zlib.crc32(b"IDAT" + idat_data) & 0xFFFFFFFF)
    idat = struct.pack(">I", len(idat_data)) + b"IDAT" + idat_data + idat_crc
    iend_crc = struct.pack(">I", zlib.crc32(b"IEND") & 0xFFFFFFFF)
    iend = struct.pack(">I", 0) + b"IEND" + iend_crc
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(sig + ihdr + idat + iend)
    return path


class TestWorktreeManager(unittest.TestCase):
    def test_slugify_and_create_list_clean_worktree_with_cow(self) -> None:
        self.assertEqual(slugify_task("Fix OnePlus 15 Keyboard Popup!"), "fix-oneplus-15-keyboard-popup")
        with self.assertRaises(ValueError):
            slugify_task("///")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _init_git_repo(root, "OfficeLike")
            # Untracked/gitignored local config files that should be CoW-copied into the worktree
            (repo / ".gitignore").write_text("local.properties\n.claude/settings.local.json\n", encoding="utf-8")
            (repo / "local.properties").write_text("sdk.dir=/fake/sdk\n", encoding="utf-8")
            (repo / ".claude").mkdir()
            (repo / ".claude" / "settings.local.json").write_text('{"account":"finos_toan"}\n', encoding="utf-8")
            _git(repo, "add", ".gitignore")
            _git(repo, "commit", "-m", "ignore local")

            info = create_worktree(
                repo,
                "Fix Popup Keyboard",
                cow_dirs=["local.properties", ".claude/settings.local.json"],
            )
            wt_path = Path(info["path"])
            self.assertTrue(wt_path.is_dir())
            self.assertEqual(info["branch"], "aas/fix-popup-keyboard")
            self.assertEqual(wt_path.parent.name, "OfficeLike-wt")
            self.assertEqual((wt_path / "local.properties").read_text(encoding="utf-8"), "sdk.dir=/fake/sdk\n")
            self.assertIn("finos_toan", (wt_path / ".claude" / "settings.local.json").read_text(encoding="utf-8"))

            # Main repo stays completely clean while worktree is edited
            (wt_path / "src" / "app.py").write_text("def greet():\n    return 'isolated'\n", encoding="utf-8")
            self.assertEqual(_git(repo, "status", "--short"), "")

            listed = list_worktrees(repo)
            paths = [item["path"] for item in listed]
            self.assertIn(str(wt_path.resolve()), paths)

            # Duplicate slug fails cleanly
            with self.assertRaises(RuntimeError):
                create_worktree(repo, "fix-popup-keyboard")

            # Clean removes worktree cleanly
            res = clean_worktree(repo, "fix-popup-keyboard", force=True, delete_branch=True)
            self.assertTrue(res["ok"])
            self.assertFalse(wt_path.exists())


class TestVisualAcceptanceEvidence(unittest.TestCase):
    def test_detect_ui_files_separates_ui_from_backend(self) -> None:
        backend = [
            "core/data/src/main/java/Repo.kt",
            "app/src/test/java/LoginScreenTest.kt",
            "app/src/main/AndroidManifest.xml",
            "aas/verify.py",
            "tests/test_ui.py",
        ]
        self.assertEqual(detect_ui_files(backend), [])

        mixed = [
            "core/data/Repo.kt",
            "app/src/main/res/layout/dialog_rename.xml",
            "feature/settings/src/main/java/ui/SettingsScreen.kt",
            "src/components/SignButton.tsx",
            "Assets/UI/HUD.prefab",
        ]
        ui = detect_ui_files(mixed)
        self.assertEqual(
            ui,
            [
                "app/src/main/res/layout/dialog_rename.xml",
                "feature/settings/src/main/java/ui/SettingsScreen.kt",
                "src/components/SignButton.tsx",
                "Assets/UI/HUD.prefab",
            ],
        )

    def test_validate_visual_evidence_blocks_missing_fake_tiny_and_stale(self) -> None:
        # Pure logic -> not_required
        ok_logic = validate_visual_evidence([], changed_files=["src/math.py"])
        self.assertTrue(ok_logic.ok)
        self.assertFalse(ok_logic.required)
        self.assertEqual(ok_logic.status, "not_required")

        ui_files = ["feature/home/ui/RenameDialog.kt"]

        # UI diff with no evidence -> fail-closed
        missing = validate_visual_evidence([], changed_files=ui_files)
        self.assertFalse(missing.ok)
        self.assertTrue(missing.required)
        self.assertTrue(any("missing" in e.lower() or "screenshot" in e.lower() for e in missing.errors))

        with tempfile.TemporaryDirectory() as td:
            ev_dir = Path(td) / "evidence"
            ev_dir.mkdir()

            # Corrupt/fake PNG -> rejected
            fake = ev_dir / "fake.png"
            fake.write_bytes(b"not a real png" * 600)
            res_fake = validate_visual_evidence([fake], changed_files=ui_files)
            self.assertFalse(res_fake.ok)

            # Tiny 10x10 PNG -> rejected (below 200x200)
            tiny = _make_valid_png(ev_dir / "tiny.png", width=10, height=10, pad_bytes=6000)
            res_tiny = validate_visual_evidence([tiny], changed_files=ui_files)
            self.assertFalse(res_tiny.ok)

            # Blank small PNG (< 5 KB) -> rejected
            small = _make_valid_png(ev_dir / "small.png", width=400, height=800, pad_bytes=10)
            res_small = validate_visual_evidence([small], changed_files=ui_files)
            self.assertFalse(res_small.ok)

            # Stale screenshot (older than 24h) -> rejected
            stale = _make_valid_png(ev_dir / "stale.png", width=400, height=800, pad_bytes=6000)
            old_ts = time.time() - 100000
            os.utime(stale, (old_ts, old_ts))
            res_stale = validate_visual_evidence([stale], changed_files=ui_files)
            self.assertFalse(res_stale.ok)

            # Valid fresh screenshot -> PASS with metadata + SHA-256
            good_dir = Path(td) / "good"
            good = _make_valid_png(good_dir / "popup_pass.png", width=1080, height=2400, pad_bytes=6000)
            meta = parse_image_metadata(good)
            self.assertIsNotNone(meta)
            assert meta is not None
            self.assertEqual((meta["width"], meta["height"]), (1080, 2400))

            res_good = validate_visual_evidence([good_dir], changed_files=ui_files)
            self.assertTrue(res_good.ok, res_good.errors)
            self.assertEqual(len(res_good.artifacts), 1)
            self.assertEqual(len(res_good.artifacts[0]["sha256"]), 64)

    def test_verify_task_enforces_visual_evidence_on_ui_diff(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = _init_git_repo(root, "UiRepo")
            base = _git(repo, "rev-parse", "HEAD")

            # Change a UI file + test
            (repo / "src" / "PopupDialog.tsx").write_text("export const PopupDialog = () => 'fixed';\n", encoding="utf-8")
            (repo / "src" / "app.py").write_text("def greet():\n    return 'fixed'\n", encoding="utf-8")
            (repo / "tests" / "test_app.py").write_text(
                "import unittest\nfrom src.app import greet\nclass T(unittest.TestCase):\n    def test_g(self): self.assertEqual(greet(), 'fixed')\n",
                encoding="utf-8",
            )
            _git(repo, "add", ".")
            _git(repo, "commit", "-m", "fix ui popup")

            spec = root / "SPEC.md"
            spec.write_text("# Fix Popup\n- AC-1: PopupDialog renders cleanly above keyboard\n", encoding="utf-8")
            cfg = RepoConfig(
                prod_roots=["src/"],
                test_roots=["tests/"],
                test_cmd=["python3", "-B", "-m", "unittest", "discover", "-s", "tests"],
            )

            # Without --evidence -> Gate D fails closed
            fail_receipt = verify_task(
                repo, base, spec, config=cfg, skip_review=True, anti_flake=False,
                hmac_key=b"k" * 32,
            )
            self.assertFalse(fail_receipt["ok"])
            self.assertFalse(fail_receipt["stages"]["visual_evidence"]["ok"])
            self.assertIn("VISUAL", fail_receipt["retry_feedback"])

            # With valid acceptance screenshot -> PASS and SHA-256 recorded in receipt
            ev_dir = root / "evidence"
            _make_valid_png(ev_dir / "popup_success.png", width=1080, height=2400, pad_bytes=6000)
            pass_receipt = verify_task(
                repo, base, spec, config=cfg, skip_review=True, anti_flake=False,
                evidence_paths=[ev_dir], hmac_key=b"k" * 32,
            )
            self.assertTrue(pass_receipt["ok"], pass_receipt["retry_feedback"])
            self.assertTrue(pass_receipt["stages"]["visual_evidence"]["ok"])
            self.assertEqual(len(pass_receipt["stages"]["visual_evidence"]["artifacts"]), 1)


if __name__ == "__main__":
    unittest.main()
