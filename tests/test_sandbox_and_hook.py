"""Unit and live macOS Seatbelt security tests for proxy, sandbox, and guard_hook."""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aas_lite.guard_hook import check_tool_call
from aas_lite.proxy import Proxy, proxy_target, refused_address
from aas_lite.sandbox import (
    _darwin_temp_root,
    build_author_sandbox_cmd,
    clean_author_env,
    is_macos,
    selftest_author_sandbox,
    selftest_reviewer_sandbox,
)


def _fake_resolver(ips: list[tuple[int, str]]):
    def _resolve(host: str, port: int, family: int, socktype: int):
        results = []
        for fam, ip in ips:
            sa = (ip, port) if fam == socket.AF_INET else (ip, port, 0, 0)
            results.append((fam, socket.SOCK_STREAM, 6, "", sa))
        return results

    return _resolve


def _send_raw_request(port: int, request: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        sock.settimeout(5)
        sock.sendall(request)
        chunks: list[bytes] = []
        while True:
            try:
                data = sock.recv(4096)
            except socket.timeout:
                break
            if not data:
                break
            chunks.append(data)
            if b"\r\n\r\n" in b"".join(chunks):
                break
        return b"".join(chunks)


class TestProxyFiltering(unittest.TestCase):
    """Tests for SSRF/address filtering in aas_lite.proxy."""

    def test_refused_address_blocks_private_loopback_link_local_and_mapped(self) -> None:
        refused_ips = [
            "127.0.0.1",
            "127.255.255.254",
            "10.0.0.1",
            "169.254.169.254",
            "172.16.0.1",
            "172.31.255.255",
            "192.168.1.1",
            "0.0.0.0",
            "100.64.0.1",
            "::1",
            "::ffff:127.0.0.1",
            "::ffff:10.0.0.1",
            "::ffff:169.254.169.254",
            "fe80::1%lo0",
            "fc00::1",
            "64:ff9b::127.0.0.1",
            "not-an-ip",
            "",
        ]
        for ip in refused_ips:
            with self.subTest(ip=ip):
                self.assertTrue(refused_address(ip), f"expected {ip!r} to be refused")

    def test_refused_address_allows_public_unicast(self) -> None:
        for ip in ("1.1.1.1", "8.8.8.8", "93.184.216.34", "2606:4700:4700::1111"):
            with self.subTest(ip=ip):
                self.assertFalse(refused_address(ip), f"expected {ip!r} to be allowed")

    def test_proxy_target_refuses_non_443_and_private_resolutions(self) -> None:
        public_resolve = _fake_resolver([(socket.AF_INET, "93.184.216.34")])

        reason, addrs = proxy_target("example.com", 80, resolve=public_resolve)
        self.assertNotEqual(reason, "")
        self.assertIn("80", reason)
        self.assertEqual(addrs, [])

        blocked_cases = [
            (socket.AF_INET, "127.0.0.1"),
            (socket.AF_INET, "10.0.0.1"),
            (socket.AF_INET, "169.254.169.254"),
            (socket.AF_INET, "172.16.0.1"),
            (socket.AF_INET, "192.168.1.1"),
            (socket.AF_INET6, "::1"),
            (socket.AF_INET6, "::ffff:127.0.0.1"),
        ]
        for fam, ip in blocked_cases:
            with self.subTest(ip=ip):
                reason, addrs = proxy_target(
                    "evil.example",
                    443,
                    resolve=_fake_resolver([(fam, ip)]),
                )
                self.assertNotEqual(reason, "")
                self.assertEqual(addrs, [])

        # Mixed public + private resolution must still be refused completely.
        mixed_resolve = _fake_resolver(
            [(socket.AF_INET, "93.184.216.34"), (socket.AF_INET, "10.0.0.1")]
        )
        reason, addrs = proxy_target("dual.example", 443, resolve=mixed_resolve)
        self.assertNotEqual(reason, "")
        self.assertEqual(addrs, [])

        # Invalid hostname and DNS failure.
        reason, addrs = proxy_target("bad host/path", 443, resolve=public_resolve)
        self.assertNotEqual(reason, "")
        self.assertEqual(addrs, [])

        def _failing_resolve(*_args: object):
            raise socket.gaierror("NXDOMAIN")

        reason, addrs = proxy_target("missing.example", 443, resolve=_failing_resolve)
        self.assertNotEqual(reason, "")
        self.assertEqual(addrs, [])

    def test_proxy_target_allows_public_ip_on_443(self) -> None:
        resolve = _fake_resolver(
            [
                (socket.AF_INET, "93.184.216.34"),
                (socket.AF_INET, "93.184.216.34"),  # duplicate should be deduplicated
            ]
        )
        reason, addrs = proxy_target("example.com", 443, resolve=resolve)
        self.assertEqual(reason, "")
        self.assertEqual(addrs, [(socket.AF_INET, ("93.184.216.34", 443))])

    def test_live_proxy_returns_403_for_refused_connect_targets(self) -> None:
        logs: list[str] = []
        with Proxy(log=logs.append) as proxy:
            resp_loopback = _send_raw_request(
                proxy.port,
                b"CONNECT 127.0.0.1:443 HTTP/1.1\r\nHost: 127.0.0.1:443\r\n\r\n",
            )
            self.assertTrue(
                resp_loopback.startswith(b"HTTP/1.1 403 Forbidden"),
                f"unexpected loopback response: {resp_loopback!r}",
            )

            resp_port80 = _send_raw_request(
                proxy.port,
                b"CONNECT example.com:80 HTTP/1.1\r\nHost: example.com:80\r\n\r\n",
            )
            self.assertTrue(
                resp_port80.startswith(b"HTTP/1.1 403 Forbidden"),
                f"unexpected port-80 response: {resp_port80!r}",
            )

            resp_ipv6_loopback = _send_raw_request(
                proxy.port,
                b"CONNECT [::1]:443 HTTP/1.1\r\nHost: [::1]:443\r\n\r\n",
            )
            self.assertTrue(
                resp_ipv6_loopback.startswith(b"HTTP/1.1 403 Forbidden"),
                f"unexpected IPv6 loopback response: {resp_ipv6_loopback!r}",
            )

            resp_non_connect = _send_raw_request(
                proxy.port,
                b"GET http://example.com/ HTTP/1.1\r\nHost: example.com\r\n\r\n",
            )
            self.assertTrue(
                resp_non_connect.startswith(b"HTTP/1.1 403 Forbidden"),
                f"unexpected GET response: {resp_non_connect!r}",
            )
        self.assertGreaterEqual(len(logs), 4)


class TestSandboxAndEnv(unittest.TestCase):
    """Tests for clean_author_env and live macOS sandbox-exec enforcement."""

    def test_clean_author_env_strips_credentials_and_disables_git_prompts(self) -> None:
        dirty = {
            "PATH": "/usr/bin:/bin",
            "HOME": "/Users/tester",
            "GH_TOKEN": "ghp_secret",
            "GITHUB_TOKEN": "gho_secret",
            "SSH_AUTH_SOCK": "/tmp/agent.sock",
            "AWS_ACCESS_KEY_ID": "AKIA1234",
            "AWS_SECRET_ACCESS_KEY": "secret",
            "SAFE_VAR": "keepme",
        }
        cleaned = clean_author_env(dirty)
        self.assertNotIn("GH_TOKEN", cleaned)
        self.assertNotIn("GITHUB_TOKEN", cleaned)
        self.assertNotIn("SSH_AUTH_SOCK", cleaned)
        self.assertNotIn("AWS_ACCESS_KEY_ID", cleaned)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", cleaned)
        self.assertEqual(cleaned["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(cleaned["GIT_CONFIG_PARAMETERS"], "'credential.helper='")
        self.assertEqual(cleaned["SAFE_VAR"], "keepme")
        self.assertEqual(cleaned["PATH"], "/usr/bin:/bin")

        kept = clean_author_env(dirty, keep_keys=("GH_TOKEN",))
        self.assertEqual(kept["GH_TOKEN"], "ghp_secret")
        self.assertNotIn("GITHUB_TOKEN", kept)

    @unittest.skipUnless(is_macos(), "macOS sandbox-exec required")
    def test_selftest_author_sandbox_live(self) -> None:
        ok, details = selftest_author_sandbox()
        self.assertTrue(ok, "author sandbox selftest failed:\n" + "\n".join(details))
        self.assertTrue(details)
        for line in details:
            self.assertTrue(line.startswith("PASS:"), f"unexpected selftest entry: {line}")

    @unittest.skipUnless(is_macos(), "macOS sandbox-exec required")
    def test_selftest_reviewer_sandbox_live(self) -> None:
        ok, details = selftest_reviewer_sandbox()
        self.assertTrue(ok, "reviewer sandbox selftest failed:\n" + "\n".join(details))
        self.assertTrue(details)
        for line in details:
            self.assertTrue(line.startswith("PASS:"), f"unexpected selftest entry: {line}")

    @unittest.skipUnless(is_macos(), "macOS sandbox-exec required")
    def test_author_sandbox_denies_sibling_claude_profile_live(self) -> None:
        """Live probe: author.sb allows ALLOWED_CLAUDE_DIR reads but denies sibling ~/.claude-other."""
        base = Path(os.path.realpath(tempfile.mkdtemp(prefix="aas-claude-iso-", dir=_darwin_temp_root())))
        try:
            fake_home = base / "home"
            worktree = base / "worktree"
            tmp_dir = base / "tmp"
            core_dir = base / "core"
            allowed_profile = fake_home / ".claude-allowed"
            sibling_profile = fake_home / ".claude-other"
            default_profile = fake_home / ".claude"
            for directory in (worktree, tmp_dir, core_dir, allowed_profile, sibling_profile, default_profile):
                directory.mkdir(parents=True)

            (allowed_profile / "settings.json").write_text("ALLOWED_PROFILE_OK", encoding="utf-8")
            (allowed_profile / ".env").write_text("ALLOWED_DIR_ENV_SECRET", encoding="utf-8")
            (sibling_profile / "settings.json").write_text("SIBLING_PROFILE_SECRET", encoding="utf-8")
            (default_profile / "settings.json").write_text("DEFAULT_PROFILE_SECRET", encoding="utf-8")

            env = clean_author_env({**os.environ, "HOME": str(fake_home)})

            def _run(sh_cmd: str) -> subprocess.CompletedProcess[str]:
                with mock.patch.dict(os.environ, {"HOME": str(fake_home)}):
                    argv = build_author_sandbox_cmd(
                        ["/bin/sh", "-c", sh_cmd],
                        worktree=str(worktree),
                        tmp_dir=str(tmp_dir),
                        core_dir=str(core_dir),
                        allowed_claude_dir=str(allowed_profile),
                    )
                return subprocess.run(argv, env=env, capture_output=True, text=True, timeout=15)

            # Reading inside the explicitly allowed profile succeeds.
            r_allowed = _run(f'cat "{allowed_profile / "settings.json"}"')
            self.assertEqual(r_allowed.returncode, 0, r_allowed.stderr)
            self.assertEqual(r_allowed.stdout, "ALLOWED_PROFILE_OK")

            # Reading a sibling fake ~/.claude-other profile MUST be denied.
            r_sibling = _run(f'cat "{sibling_profile / "settings.json"}"')
            self.assertNotEqual(r_sibling.returncode, 0)
            self.assertNotIn("SIBLING_PROFILE_SECRET", r_sibling.stdout)

            # Reading default ~/.claude profile MUST also be denied.
            r_default = _run(f'cat "{default_profile / "settings.json"}"')
            self.assertNotEqual(r_default.returncode, 0)
            self.assertNotIn("DEFAULT_PROFILE_SECRET", r_default.stdout)

            # Secret .env inside ALLOWED_CLAUDE_DIR still remains read-denied (last-match rule).
            r_env = _run(f'cat "{allowed_profile / ".env"}"')
            self.assertNotEqual(r_env.returncode, 0)
            self.assertNotIn("ALLOWED_DIR_ENV_SECRET", r_env.stdout)

            # Writing into ALLOWED_CLAUDE_DIR remains write-denied.
            write_probe = allowed_profile / "tamper.txt"
            r_write = _run(f'touch "{write_probe}"')
            self.assertNotEqual(r_write.returncode, 0)
            self.assertFalse(write_probe.exists())
        finally:
            shutil.rmtree(base, ignore_errors=True)


class TestGuardHook(unittest.TestCase):
    """Tests for PreToolUse guard_hook.check_tool_call."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="aas-hook-")
        self.root = Path(os.path.realpath(self._tmp.name))
        self.worktree = self.root / "worktree"
        self.core_dir = self.root / "core"
        self.worktree.mkdir()
        self.core_dir.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _check(self, tool_name: str, tool_input: dict[str, object]) -> tuple[bool, str]:
        return check_tool_call(
            {"tool_name": tool_name, "tool_input": tool_input},
            worktree=str(self.worktree),
            core_dir=str(self.core_dir),
        )

    def test_blocks_dangerous_bash_commands(self) -> None:
        blocked_commands = [
            "git push --force",
            "git push -f origin feat/x",
            "git push --force-with-lease origin feat/x",
            "git push origin main",
            "git push origin master",
            "git push origin HEAD:refs/heads/main",
            "git commit --no-verify -m 'bypass'",
            "fastlane deliver",
            "gradlew publishRelease",
            "./gradlew publishReleaseBundle",
            "rm -rf /",
            "rm -rf ~",
            "rm -rf $HOME/projects",
            f"rm -rf {self.root / 'outside'}",
            "cat .env",
            "cat .env.production",
            "cat app.keystore",
            "cat ~/.ssh/id_rsa",
            f"echo hacked > {self.core_dir}/.hmac_key",
            "touch ~/.aas-lite/pwn",
            "export CLAUDE_CONFIG_DIR=~/.claude-other",
            "CLAUDE_CONFIG_DIR=/tmp/alt claude -p hi",
            "unset CLAUDE_CONFIG_DIR",
            "echo tampered > verify.py",
        ]
        for cmd in blocked_commands:
            with self.subTest(cmd=cmd):
                allowed, reason = self._check("Bash", {"command": cmd})
                self.assertFalse(allowed, f"expected Bash command to be blocked: {cmd!r}")
                self.assertTrue(reason, f"expected non-empty block reason for: {cmd!r}")

    def test_blocks_secret_reads_and_core_dir_writes(self) -> None:
        secret_paths = [
            str(self.worktree / ".env"),
            str(self.worktree / ".env.local"),
            str(self.worktree / "app.keystore"),
            str(self.worktree / "release.jks"),
            str(self.worktree / "google-services.json"),
            str(self.worktree / "GoogleService-Info.plist"),
            "~/.ssh/id_ed25519",
        ]
        for path in secret_paths:
            with self.subTest(read_path=path):
                allowed, reason = self._check("Read", {"file_path": path})
                self.assertFalse(allowed, f"expected Read to block secret path: {path!r}")
                self.assertTrue(reason)

        for tool in ("Write", "Edit", "MultiEdit"):
            target = str(self.core_dir / ".hmac_key")
            with self.subTest(tool=tool, target=target):
                allowed, reason = self._check(tool, {"file_path": target})
                self.assertFalse(allowed, f"expected {tool} inside core_dir to be blocked")
                self.assertTrue(reason)

        for protected in ("verify.py", "SPEC.md", "verify.toml", "author.sb", "reviewer.sb"):
            with self.subTest(protected=protected):
                allowed, reason = self._check("Edit", {"file_path": str(self.worktree / protected)})
                self.assertFalse(allowed, f"expected Edit on {protected!r} to be blocked")
                self.assertTrue(reason)

    def test_allows_normal_commands_and_worktree_edits(self) -> None:
        allowed_bash = [
            "pytest",
            "pytest -q tests/test_app.py",
            "git status",
            "git diff HEAD",
            "rm -rf build/tmp_out",
        ]
        for cmd in allowed_bash:
            with self.subTest(cmd=cmd):
                allowed, reason = self._check("Bash", {"command": cmd})
                self.assertTrue(allowed, f"expected Bash command to be allowed: {cmd!r}, got: {reason}")

        for tool in ("Read", "Edit", "Write"):
            for target in (str(self.worktree / "src" / "app.py"), "src/app.py"):
                with self.subTest(tool=tool, target=target):
                    allowed, reason = self._check(tool, {"file_path": target})
                    self.assertTrue(allowed, f"expected {tool} on {target!r} to be allowed, got: {reason}")


if __name__ == "__main__":
    unittest.main()
