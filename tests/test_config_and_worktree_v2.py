from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import aas._util as util
import aas.config as cmod
import aas.evidence as emod
import aas.worktree as wmod


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _init_repo(tmp: str, name: str = "demo") -> Path:
    repo = Path(tmp) / name
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / ".gitignore").write_text("*.aar\nLibrary/\n.claude/settings.local.json\n", encoding="utf-8")
    (repo / "README.md").write_text("ok\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return repo


class TestConfigAndWorktreeV2(unittest.TestCase):
    def test_config_external_priority_and_legacy_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "aas_home"
            repo = _init_repo(tmp, "GeelyEx2")
            ext = fake_home / "repos" / "GeelyEx2" / "verify.toml"
            ext.parent.mkdir(parents=True)
            ext.write_text(
                'stack = "android"\n'
                'test_cmd = ["./CarConnect/gradlew", "test"]\n'
                'reports = ["**/build/test-results/**/*.xml"]\n'
                'land_mode = "pr"\n'
                'heavy_build = true\n'
                'oracle_offline = true\n',
                encoding="utf-8",
            )
            with mock.patch.object(util, "AAS_HOME", fake_home), mock.patch.object(cmod, "AAS_HOME", fake_home):
                cfg, src = cmod.load_config(repo)
            self.assertEqual(src, str(ext))
            self.assertEqual(cfg.stack, "android")
            self.assertEqual(cfg.test_cmd, [["./CarConnect/gradlew", "test"]])
            self.assertEqual(cfg.junit_xml_globs, ["**/build/test-results/**/*.xml"])

            # Shell wrapper string rejected
            with self.assertRaises(ValueError):
                cmod._normalize_test_cmd("pytest")
            with self.assertRaises(ValueError):
                cmod._normalize_test_cmd(["sh", "-c", "pytest"])

    def test_worktree_cow_libs_and_unity_locks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "aas_home"
            repo = _init_repo(tmp, "AppRepo")
            # CarConnect/app/libs contains only ignored *.aar (dir itself not ignored)
            (repo / "CarConnect/app/libs").mkdir(parents=True)
            (repo / "CarConnect/app/libs/sherpa.aar").write_bytes(b"aar")
            (repo / "Library/DataStore").mkdir(parents=True)
            (repo / "Library/ArtifactDB").write_bytes(b"db")
            (repo / "Library/DataStore/uds1.lock").write_text("l", encoding="utf-8")
            (repo / "Library/UnityLockfile").write_text("l", encoding="utf-8")
            (repo / ".claude").mkdir()
            (repo / ".claude/settings.local.json").write_text('{"account":"finos_toan"}', encoding="utf-8")
            ext = fake_home / "repos" / "AppRepo" / "verify.toml"
            ext.parent.mkdir(parents=True)
            ext.write_text('cow_dirs = ["CarConnect/app/libs", "Library"]\n', encoding="utf-8")
            with mock.patch.object(util, "AAS_HOME", fake_home), mock.patch.object(cmod, "AAS_HOME", fake_home):
                wt = wmod.wt_new(repo, "feat-1")
                self.assertTrue((wt / "CarConnect/app/libs/sherpa.aar").is_file())
                self.assertTrue((wt / "Library/ArtifactDB").is_file())
                self.assertFalse((wt / "Library/DataStore/uds1.lock").exists())
                self.assertFalse((wt / "Library/UnityLockfile").exists())
                self.assertTrue((wt / ".claude/settings.local.json").is_file())
                wmod.wt_clean(repo, "feat-1", force=True)
                self.assertFalse(wt.exists())

    @unittest.skipUnless(shutil.which("sips"), "macOS sips required")
    def test_evidence_blank_32bpp_vs_rich_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p_blank = Path(tmp) / "blank.bmp"
            p_rich = Path(tmp) / "rich.bmp"
            w, h = 240, 240
            hdr = b"BM" + (54 + w * h * 4).to_bytes(4, "little") + b"\x00\x00\x00\x00" + (54).to_bytes(4, "little")
            dib = (40).to_bytes(4, "little") + w.to_bytes(4, "little") + h.to_bytes(4, "little") + (1).to_bytes(2, "little") + (32).to_bytes(2, "little") + b"\x00" * 24
            # Solid black RGBA (0,0,0,255) must be detected as blank!
            p_blank.write_bytes(hdr + dib + (b"\x00\x00\x00\xff" * (w * h)))
            # Rich gradient RGBA must pass!
            rich_px = bytearray()
            for y in range(h):
                for x in range(w):
                    rich_px.extend((x % 256, y % 256, (x + y) % 256, 255))
            p_rich.write_bytes(hdr + dib + bytes(rich_px))
            png_blank, png_rich = Path(tmp) / "blank.png", Path(tmp) / "rich.png"
            subprocess.run(["sips", "-s", "format", "png", str(p_blank), "--out", str(png_blank)], check=True, capture_output=True)
            subprocess.run(["sips", "-s", "format", "png", str(p_rich), "--out", str(png_rich)], check=True, capture_output=True)
            ok_b, _ = emod.check_image(png_blank)
            ok_r, _ = emod.check_image(png_rich)
            self.assertFalse(ok_b)
            self.assertTrue(ok_r)
            jpegs = emod.normalize_for_vision([png_rich], Path(tmp) / "vis")
            self.assertEqual(len(jpegs), 1)
            self.assertLessEqual(jpegs[0].stat().st_size, 400_000)


if __name__ == "__main__":
    unittest.main()
