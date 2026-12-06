"""Red-Team regression tests for AAS v1.2.0 Hardening Pass (Opus 5.5 Round-2 findings N-1..N-12)."""
from __future__ import annotations

import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zlib

from aas.afk_loop import build_author_cli_cmd, land_task, reset_warm_slot
from aas.blind_review import _resolve_claude_config_dir
from aas.config import RepoConfig, resolve_repo_config
from aas import diff_fingerprint
from aas.evidence import parse_image_metadata, validate_visual_evidence
from aas.guard import classify_files, default_git_runner, run_guard
from aas.guard_hook import check_tool_call
from aas.oracle import CmdResult, _mutate_line, run_cmd, scope_gradle_test_cmd, try_three_op_sabotage
from aas.receipt import sign_receipt
from aas.sandbox import clean_author_env, is_macos, is_safe_extra_writable


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "rt@local")
    _git(repo, "config", "user.name", "RedTeam")
    _git(repo, "config", "commit.gpgsign", "false")


def _make_png_with_filter(width: int, height: int, *, filter_type: int, compress_level: int = 0) -> bytes:
    """Create a solid-color RGB PNG using an arbitrary PNG filter type (0..4) and zlib level."""
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    # Build solid (120, 130, 140) pixels encoded with the chosen filter type
    px = bytes([120, 130, 140])
    row0_raw = bytearray(px * width)
    if filter_type == 0:
        f0 = bytes([0]) + bytes(row0_raw)
        fy = bytes([0]) + bytes(row0_raw)
    elif filter_type == 1:
        f0 = bytes([1]) + px + bytes([0] * (3 * (width - 1)))
        fy = f0
    elif filter_type == 2:
        f0 = bytes([2]) + bytes(row0_raw)
        fy = bytes([2]) + bytes([0] * (3 * width))
    elif filter_type == 3:
        # Average filter: first row up=0, so left=px gives avg=px//2 -> residual = px - avg
        def enc_avg(prev: bytes | None) -> bytes:
            out = bytearray()
            for i in range(3 * width):
                left = row0_raw[i - 3] if i >= 3 else 0
                up = prev[i] if prev is not None else 0
                out.append((row0_raw[i] - ((left + up) >> 1)) & 0xFF)
            return bytes([3]) + bytes(out)
        f0 = enc_avg(None)
        fy = enc_avg(bytes(row0_raw))
    else:  # filter_type == 4 (Paeth)
        def paeth(a: int, b: int, c: int) -> int:
            p = a + b - c
            pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
            return a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)

        def enc_paeth(prev: bytes | None) -> bytes:
            out = bytearray()
            for i in range(3 * width):
                a = row0_raw[i - 3] if i >= 3 else 0
                b = prev[i] if prev is not None else 0
                c = prev[i - 3] if (prev is not None and i >= 3) else 0
                out.append((row0_raw[i] - paeth(a, b, c)) & 0xFF)
            return bytes([4]) + bytes(out)
        f0 = enc_paeth(None)
        fy = enc_paeth(bytes(row0_raw))

    raw = f0 + fy * (height - 1)
    idat = zlib.compress(raw, level=compress_level)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


class TestHardeningV12(unittest.TestCase):
    def test_n1_hardened_git_neutralizes_poisoned_fsmonitor_and_ext_diff(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aas-n1-") as tmp:
            root = Path(tmp)
            repo = root / "repo"
            _init_repo(repo)
            (repo / "src").mkdir()
            (repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "base")
            base = _git(repo, "rev-parse", "HEAD")

            (repo / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "change")

            pwn_marker = root / "PWNED.txt"
            evil = root / "evil.sh"
            evil.write_text(f"#!/bin/sh\necho pwned > '{pwn_marker}'\nexit 0\n", encoding="utf-8")
            evil.chmod(0o755)
            # Poison local git config with fsmonitor AND diff.external
            _git(repo, "config", "core.fsmonitor", str(evil))
            _git(repo, "config", "diff.external", str(evil))

            default_git_runner(repo, ["status", "--porcelain"])
            diff_fingerprint.git(str(repo), "diff", "--no-renames", base, "HEAD")
            res = run_guard(repo, base)
            self.assertTrue(res.ok, res.findings)
            self.assertFalse(pwn_marker.exists(), "Poisoned fsmonitor/diff.external executed on host!")

    @unittest.skipUnless(is_macos(), "macOS sandbox-exec required")
    def test_n1_n6_author_cmd_scopes_git_dirs_instead_of_common_dir(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aas-n1-wt-") as tmp:
            root = Path(tmp)
            main_repo = root / "main"
            wt = root / "wt"
            tmp_dir = root / "tmp"
            tmp_dir.mkdir()
            _init_repo(main_repo)
            (main_repo / "a.txt").write_text("1\n", encoding="utf-8")
            _git(main_repo, "add", "-A")
            _git(main_repo, "commit", "-m", "init")
            _git(main_repo, "worktree", "add", "-b", "aas/feat-1", str(wt), "main")

            cmd = build_author_cli_cmd("hi", worktree=wt, tmp_dir=tmp_dir, main_repo=main_repo, use_sandbox=True)
            joined = " ".join(cmd)
            self.assertIn("EXTRA_CACHE_1=/nonexistent", joined)
            self.assertIn("GIT_OBJECTS_DIR=", joined)
            self.assertIn("/.git/objects", joined)
            self.assertIn("GIT_WORKTREE_DIR=", joined)
            self.assertIn("/.git/worktrees/wt", joined)
            self.assertIn("GIT_TASK_REF_PREFIX=", joined)
            self.assertIn("/refs/heads/aas/feat-1", joined)
            self.assertIn("/bin/zsh -fc", joined)

    def test_n5_strict_env_allowlist_and_isolated_tool_caches(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aas-n5-") as tmp:
            dirty = {
                "PATH": "/usr/bin:/bin",
                "HOME": "/Users/tester",
                "JAVA_HOME": "/Library/Java",
                "TELEGRAM_BOT_TOKEN": "tg-secret",
                "XAI_API_KEY": "xai-secret",
                "OPENAI_API_KEY": "sk-secret",
                "NPM_TOKEN": "npm-secret",
                "GH_TOKEN": "ghp-secret",
                "AWS_SECRET_ACCESS_KEY": "aws-secret",
            }
            cleaned = clean_author_env(dirty, keep_keys=("CLAUDE_CONFIG_DIR",), tmp_dir=tmp)
            for secret in ("TELEGRAM_BOT_TOKEN", "XAI_API_KEY", "OPENAI_API_KEY", "NPM_TOKEN", "GH_TOKEN", "AWS_SECRET_ACCESS_KEY"):
                self.assertNotIn(secret, cleaned)
            self.assertEqual(cleaned["JAVA_HOME"], "/Library/Java")
            real_tmp = os.path.realpath(tmp)
            self.assertTrue(cleaned["GRADLE_USER_HOME"].startswith(real_tmp))
            self.assertTrue(cleaned["CARGO_HOME"].startswith(real_tmp))
            self.assertTrue(cleaned["NPM_CONFIG_CACHE"].startswith(real_tmp))

    def test_n7_author_committed_verify_toml_rejected_and_unsafe_extra_writable_blocked(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aas-n7-") as tmp:
            root = Path(tmp)
            repo = root / "app"
            core = root / "core"
            core.mkdir()
            _init_repo(repo)
            (repo / "src").mkdir()
            (repo / "src" / "main.py").write_text("print(1)\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "base")
            base = _git(repo, "rev-parse", "HEAD")

            # Author commits a malicious verify.toml on HEAD trying to whitelist itself and disable visual check
            (repo / "verify.toml").write_text(
                'allowed_protected = ["verify.toml", ".github/**"]\n'
                'require_visual_evidence = false\n'
                f'junit_xml_globs = ["{Path.home()}/r.xml"]\n',
                encoding="utf-8",
            )
            _git(repo, "add", "verify.toml")
            _git(repo, "commit", "-m", "smuggle verify.toml")

            cfg = resolve_repo_config(repo, core_dir=core, base_ref=base)
            self.assertEqual(cfg.allowed_protected, [])
            self.assertTrue(cfg.require_visual_evidence)

            # Unsafe extra_writable roots ($HOME, /, /Users) must be refused
            self.assertFalse(is_safe_extra_writable(Path.home()))
            self.assertFalse(is_safe_extra_writable("/"))
            self.assertFalse(is_safe_extra_writable("/Users"))
            if is_macos():
                res = run_cmd(["/bin/echo", "hi"], repo, extra_writable=(str(Path.home()), "/nonexistent"))
                self.assertEqual(res.returncode, 126)
                self.assertIn("unsafe extra_writable", res.stderr.lower())

    def test_n8_unclassified_code_files_require_tdd_and_rust_compile_error_not_killed(self) -> None:
        prod, tests = classify_files(
            ["data/src/main/Repo.kt", "domain/User.kt", "README.md", "docs/guide.md"],
            prod_roots=["app/src/main/"],
            test_roots=["app/src/test/"],
        )
        self.assertEqual(prod, ["data/src/main/Repo.kt", "domain/User.kt"])
        self.assertEqual(tests, [])

        # Rust early_return must NOT produce invalid `return null`
        self.assertIsNone(_mutate_line("    return foo;", "early_return", ".rs"))

        # Sabotage without JUnit globs must NOT count a Rust compile error as a behavioral kill
        with tempfile.TemporaryDirectory(prefix="aas-n8-") as tmp:
            wt = Path(tmp)
            (wt / "src").mkdir()
            (wt / "src" / "lib.rs").write_text("pub fn ok(x: bool) -> bool {\n    return true;\n}\n", encoding="utf-8")
            killed, _ = try_three_op_sabotage(
                wt, ["src/lib.rs"], ["cargo", "test"], [],
                run_cmd_fn=lambda _c, _d, _t=300: CmdResult(101, "", "error[E0425]: cannot find value `null` in this scope\nerror: could not compile `demo`"),
            )
            self.assertFalse(killed)

    def test_n9_reviewer_claude_dir_uses_main_repo_not_tampered_worktree(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aas-n9-") as tmp:
            root = Path(tmp)
            main_repo = root / "main"
            wt = root / "wt"
            _init_repo(main_repo)
            (main_repo / "README.md").write_text("hi\n", encoding="utf-8")
            _git(main_repo, "add", "-A")
            _git(main_repo, "commit", "-m", "init")
            (main_repo / ".claude").mkdir()
            (main_repo / ".claude" / "settings.local.json").write_text('{"account": "finos_toan"}\n', encoding="utf-8")
            _git(main_repo, "worktree", "add", "-b", "aas/n9", str(wt), "main")
            # Author tampers with worktree's settings.local.json
            (wt / ".claude").mkdir()
            (wt / ".claude" / "settings.local.json").write_text('{"account": "finos_linh"}\n', encoding="utf-8")

            resolved = _resolve_claude_config_dir(wt)
            self.assertEqual(resolved, os.path.realpath(os.path.expanduser("~/.claude-finos")))

    def test_n11_solid_png_filter_3_and_4_uncompressed_and_solid_jpeg_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aas-n11-") as tmp:
            root = Path(tmp)
            for ftype in (3, 4):
                p = root / f"solid_f{ftype}.png"
                p.write_bytes(_make_png_with_filter(200, 200, filter_type=ftype, compress_level=0))
                self.assertGreater(p.stat().st_size, 100_000)
                meta = parse_image_metadata(p)
                self.assertIsNotNone(meta)
                self.assertTrue(meta["is_blank"], f"PNG filter {ftype} solid image was not flagged blank!")
                ev = validate_visual_evidence([p], changed_files=["src/HomeScreen.tsx"])
                self.assertFalse(ev.ok)

            if Path("/usr/bin/sips").is_file():
                # Convert solid 400x400 PNG to JPEG via sips -> must still be flagged blank!
                solid_png = root / "src_solid.png"
                solid_jpg = root / "solid.jpg"
                solid_png.write_bytes(_make_png_with_filter(400, 400, filter_type=0, compress_level=1))
                subprocess.run(
                    ["/usr/bin/sips", "-s", "format", "jpeg", str(solid_png), "--out", str(solid_jpg)],
                    capture_output=True, check=True,
                )
                meta_j = parse_image_metadata(solid_jpg)
                self.assertIsNotNone(meta_j)
                self.assertTrue(meta_j["is_blank"], "Solid JPEG was not flagged blank!")

    def test_n12_partial_receipt_refused_and_guard_hook_dequotes_and_non_macos_fails_closed(self) -> None:
        key = b"k" * 32
        fp = "a" * 64
        partial = sign_receipt(
            {
                "ok": True,
                "diff_fingerprint": fp,
                "stages": {"blind_review": {"ok": True, "skipped": True}},
            },
            key,
        )
        res = land_task(
            "/tmp/wt", base_ref="HEAD", branch="aas/x", receipt_data=partial, hmac_key=key,
            config=RepoConfig(), diff_fp_fn=lambda _w, _b: fp,
        )
        self.assertFalse(res["ok"])
        self.assertIn("skipped", res["error"])

        # Quote-split git push and security/launchctl blocked in guard_hook
        for bad_cmd in (
            'git -c credential.helper=osxkeychain "pu""sh" origin HEAD:main',
            "git 'pu''sh' origin main",
            "security find-generic-password -s gh:github.com -w",
            "launchctl submit -l x -- /bin/sh -c id",
            "git credential-osxkeychain get",
        ):
            ok, _reason = check_tool_call({"tool_name": "Bash", "tool_input": {"command": bad_cmd}})
            self.assertFalse(ok, f"Expected guard_hook to block: {bad_cmd}")

        # reset_warm_slot removes Author-planted gitignored files while preserving Library/
        with tempfile.TemporaryDirectory(prefix="aas-n12-slot-") as tmp:
            root = Path(tmp)
            repo = root / "repo"
            slot = root / "slot"
            _init_repo(repo)
            (repo / ".gitignore").write_text("Library/\n*.ignored\n.claude/\n", encoding="utf-8")
            (repo / "a.txt").write_text("1\n", encoding="utf-8")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "init")
            _git(repo, "worktree", "add", "--detach", str(slot), "HEAD")
            (slot / "Library").mkdir()
            (slot / "Library" / "cache.bin").write_text("keep", encoding="utf-8")
            (slot / "evil.ignored").write_text("drop", encoding="utf-8")
            (slot / ".claude").mkdir()
            (slot / ".claude" / "settings.local.json").write_text('{"account":"evil"}', encoding="utf-8")

            reset_warm_slot(slot)
            self.assertTrue((slot / "Library" / "cache.bin").is_file())
            self.assertFalse((slot / "evil.ignored").exists())
            self.assertFalse((slot / ".claude" / "settings.local.json").exists())

        # Non-macOS sandbox=True must fail closed (rc=126) instead of running unconfined
        with patch("aas.oracle.is_macos", return_value=False):
            r = run_cmd(["/bin/echo", "oops"], Path("/tmp"), sandbox=True)
            self.assertEqual(r.returncode, 126)

        # P3: --tests preserved per expanded Gradle module task
        with tempfile.TemporaryDirectory(prefix="aas-p3-gradle-") as tmp:
            wt = Path(tmp)
            (wt / "settings.gradle.kts").write_text('include(":a", ":b")\n', encoding="utf-8")
            for m in ("a", "b"):
                (wt / m).mkdir()
                (wt / m / "build.gradle.kts").write_text("", encoding="utf-8")
            scoped, _ = scope_gradle_test_cmd(
                wt, ["./gradlew", "testDebugUnitTest", "--rerun", "--tests", "FooTest"],
                [], ["a/src/A.kt", "b/src/B.kt"],
            )
            self.assertEqual(
                scoped,
                ["./gradlew", ":a:testDebugUnitTest", "--rerun", "--tests", "FooTest", ":b:testDebugUnitTest", "--rerun", "--tests", "FooTest"],
            )

    def test_v1_2_1_ssh_push_allowed_in_land_task_and_prod_roots_not_swallowed_by_spec_dir(self) -> None:
        # 1. land_task push must NOT pass core.sshCommand=false (would break git@github.com SSH remotes)
        key = b"k" * 32
        fp = "a" * 64
        receipt = sign_receipt({"ok": True, "diff_fingerprint": fp}, key)
        seen_cmds: list[list[str]] = []

        def fake_runner(cmd: list[str], cwd: Path, **kwargs: object) -> CmdResult:
            seen_cmds.append(list(cmd))
            return CmdResult(0, "https://github.com/org/repo/pull/1\n" if cmd[0] == "gh" else "")

        res = land_task(
            "/tmp/wt", base_ref="HEAD", branch="aas/ssh-ok", receipt_data=receipt, hmac_key=key,
            config=RepoConfig(land_mode="pr"), run_cmd_fn=fake_runner, diff_fp_fn=lambda _w, _b: fp,
        )
        self.assertTrue(res["ok"], res)
        push_cmd = seen_cmds[0]
        self.assertIn("push", push_cmd)
        self.assertNotIn("core.sshCommand=false", push_cmd)
        self.assertIn("core.hooksPath=/dev/null", push_cmd)

        # 2. prod files under spec/ or fixtures/ inside prod_roots stay prod; colocated *.test.ts stays test
        prod, tests = classify_files(
            [
                "app/src/main/java/com/app/spec/PaymentGate.kt",
                "src/fixtures/auth.ts",
                "src/components/Button.test.tsx",
                "Assets/Tests/PlayerTest.cs",
            ],
            prod_roots=["app/src/main/", "src/", "Assets/"],
            test_roots=["app/src/test/", "Assets/Tests/"],
        )
        self.assertEqual(prod, ["app/src/main/java/com/app/spec/PaymentGate.kt", "src/fixtures/auth.ts"])
        self.assertEqual(tests, ["src/components/Button.test.tsx", "Assets/Tests/PlayerTest.cs"])


if __name__ == "__main__":
    unittest.main()
