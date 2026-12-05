"""Unit tests for aas_lite.guard using real temporary git repositories."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from aas_lite.guard import GuardResult, run_guard


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


class _TempGitRepo:
    """Helper managing an isolated temporary git repository."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name)
        _git(self.path, "init")
        _git(self.path, "config", "user.name", "AAS Test")
        _git(self.path, "config", "user.email", "aas-test@example.com")
        _git(self.path, "config", "commit.gpgsign", "false")
        _git(self.path, "config", "core.autocrlf", "false")

    def cleanup(self) -> None:
        self._tmp.cleanup()

    def write(self, rel_path: str, content: str) -> Path:
        target = self.path / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return target

    def commit_files(self, files: dict[str, str], message: str) -> str:
        for rel, content in files.items():
            self.write(rel, content)
        _git(self.path, "add", "-A")
        _git(self.path, "commit", "-m", message)
        return _git(self.path, "rev-parse", "HEAD")

    def delete_and_commit(self, rel_paths: list[str], message: str) -> str:
        for rel in rel_paths:
            (self.path / rel).unlink()
        _git(self.path, "add", "-A")
        _git(self.path, "commit", "-m", message)
        return _git(self.path, "rev-parse", "HEAD")


class TestGuard(unittest.TestCase):
    def _new_repo(self, base_files: dict[str, str] | None = None) -> tuple[_TempGitRepo, str]:
        repo = _TempGitRepo()
        self.addCleanup(repo.cleanup)
        initial = base_files or {
            "src/app.py": "def add(a: int, b: int) -> int:\n    return a + b\n",
            "tests/test_app.py": "from src.app import add\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        }
        base = repo.commit_files(initial, "base")
        return repo, base

    @staticmethod
    def _codes(res: GuardResult) -> set[str]:
        return {f.code for f in res.findings}

    def test_clean_valid_diff_passes(self) -> None:
        repo, base = self._new_repo()
        repo.commit_files(
            {
                "src/app.py": (
                    "def add(a: int, b: int) -> int:\n"
                    "    return a + b\n\n"
                    "def mul(a: int, b: int) -> int:\n"
                    "    return a * b\n"
                ),
                "tests/test_app.py": (
                    "from src.app import add, mul\n\n"
                    "def test_add():\n"
                    "    assert add(1, 2) == 3\n\n"
                    "def test_mul():\n"
                    "    assert mul(2, 3) == 6\n"
                ),
            },
            "add mul",
        )
        res = run_guard(repo.path, base)
        self.assertTrue(res.ok, res.findings)
        self.assertEqual(res.findings, [])
        self.assertTrue(res.diff_fingerprint)
        self.assertEqual(len(res.diff_fingerprint), 64)
        self.assertEqual(res.prod_files, ["src/app.py"])
        self.assertEqual(res.test_files, ["tests/test_app.py"])

    def test_empty_diff_blocked_unless_allowed(self) -> None:
        repo, base = self._new_repo()
        res_blocked = run_guard(repo.path, base)
        self.assertFalse(res_blocked.ok)
        self.assertIn("EMPTY-DIFF", self._codes(res_blocked))

        res_allowed = run_guard(repo.path, base, allow_empty_diff=True)
        self.assertTrue(res_allowed.ok)
        self.assertEqual(res_allowed.findings, [])

    def test_dirty_tree_untracked_and_modified_unstaged(self) -> None:
        # Untracked file
        repo, base = self._new_repo()
        repo.commit_files({"src/app.py": "def add(a, b):\n    return a + b\n# ok\n"}, "head")
        repo.write("untracked_note.txt", "temp")
        res = run_guard(repo.path, base)
        self.assertFalse(res.ok)
        dirty = [f for f in res.findings if f.code == "DIRTY-TREE"]
        self.assertEqual(len(dirty), 1)
        self.assertEqual(dirty[0].severity, "P0")
        self.assertEqual(dirty[0].path, "untracked_note.txt")

        # Modified unstaged file
        repo2, base2 = self._new_repo()
        repo2.commit_files({"src/app.py": "def add(a, b):\n    return a + b\n# head\n"}, "head")
        repo2.write("src/app.py", "def add(a, b):\n    return a + b\n# dirty\n")
        res2 = run_guard(repo2.path, base2)
        self.assertFalse(res2.ok)
        dirty2 = [f for f in res2.findings if f.code == "DIRTY-TREE"]
        self.assertEqual(len(dirty2), 1)
        self.assertEqual(dirty2[0].severity, "P0")
        self.assertEqual(dirty2[0].path, "src/app.py")

    def test_symlink_new(self) -> None:
        repo, base = self._new_repo()
        link_path = repo.path / "src" / "alias.py"
        os.symlink("app.py", link_path)
        _git(repo.path, "add", "src/alias.py")
        _git(repo.path, "commit", "-m", "add symlink")

        res = run_guard(repo.path, base)
        self.assertFalse(res.ok)
        sym = [f for f in res.findings if f.code == "SYMLINK-NEW"]
        self.assertEqual(len(sym), 1)
        self.assertEqual(sym[0].severity, "P0")
        self.assertEqual(sym[0].path, "src/alias.py")

    def test_locked_paths_and_allowed_protected(self) -> None:
        protected_cases = [
            (".github/workflows/ci.yml", "name: CI\n"),
            ("verify.toml", 'stack = "python"\n'),
            ("build.gradle", "plugins {}\n"),
            ("Assets/Scripts/Game.asmdef", '{"name": "Game"}\n'),
            ("ProjectSettings/ProjectSettings.asset", "serializedVersion: 1\n"),
            ("AndroidManifest.xml", "<manifest/>\n"),
            ("proguard-rules.pro", "-keep class Foo\n"),
        ]
        for rel_path, content in protected_cases:
            with self.subTest(path=rel_path):
                repo, base = self._new_repo()
                files = {rel_path: content}
                if rel_path.startswith("Assets/"):
                    files[f"{rel_path}.meta"] = "fileFormatVersion: 2\n"
                repo.commit_files(files, f"touch {rel_path}")

                res = run_guard(repo.path, base)
                self.assertFalse(res.ok, f"Expected LOCKED-PATH for {rel_path}")
                locked = [f for f in res.findings if f.code == "LOCKED-PATH" and f.path == rel_path]
                self.assertEqual(len(locked), 1)
                self.assertEqual(locked[0].severity, "P0")

                # Explicitly allowing that protected path permits it
                res_allowed = run_guard(repo.path, base, allowed_protected=[rel_path])
                self.assertTrue(res_allowed.ok, f"Expected allowed_protected to permit {rel_path}: {res_allowed.findings}")
                self.assertNotIn("LOCKED-PATH", self._codes(res_allowed))

    def test_sensitive_files_and_env_example_exception(self) -> None:
        for rel_path in (".env", "app.keystore", "google-services.json"):
            with self.subTest(path=rel_path):
                repo, base = self._new_repo()
                repo.commit_files({rel_path: "placeholder=1\n"}, f"add {rel_path}")
                res = run_guard(repo.path, base)
                self.assertFalse(res.ok)
                hits = [f for f in res.findings if f.code == "SENSITIVE-FILE" and f.path == rel_path]
                self.assertEqual(len(hits), 1)
                self.assertEqual(hits[0].severity, "P0")

        # .env.example is explicitly allowed
        repo, base = self._new_repo()
        repo.commit_files({".env.example": "APP_ENV=development\n"}, "add .env.example")
        res = run_guard(repo.path, base)
        self.assertTrue(res.ok, res.findings)
        self.assertNotIn("SENSITIVE-FILE", self._codes(res))

    def test_unity_meta_pairing(self) -> None:
        # Missing .meta on add -> flagged with UNITY-META (P1)
        repo, base = self._new_repo()
        repo.commit_files({"Assets/Foo.cs": "public class Foo {}\n"}, "add Foo.cs without meta")
        res = run_guard(repo.path, base)
        meta_hits = [f for f in res.findings if f.code == "UNITY-META"]
        self.assertEqual(len(meta_hits), 1)
        self.assertEqual(meta_hits[0].severity, "P1")
        self.assertEqual(meta_hits[0].path, "Assets/Foo.cs")

        # Paired with .meta on add -> clean
        repo2, base2 = self._new_repo()
        repo2.commit_files(
            {
                "Assets/Foo.cs": "public class Foo {}\n",
                "Assets/Foo.cs.meta": "fileFormatVersion: 2\nguid: abcdef0123456789\n",
            },
            "add Foo.cs with meta",
        )
        res2 = run_guard(repo2.path, base2)
        self.assertTrue(res2.ok)
        self.assertEqual(res2.findings, [])

        # Delete asset without deleting .meta -> flagged
        base3 = _git(repo2.path, "rev-parse", "HEAD")
        repo2.delete_and_commit(["Assets/Foo.cs"], "delete Foo.cs without meta")
        res3 = run_guard(repo2.path, base3)
        self.assertIn("UNITY-META", self._codes(res3))

    def test_sec_001_secrets(self) -> None:
        aws_key = "AKIA" + "0123456789ABCDEF"
        gh_token = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1"
        priv_key_hdr = "-----BEGIN " + "RSA PRIVATE KEY-----"

        samples = [
            ("aws", f'AWS_ID = "{aws_key}"\n'),
            ("github", f'GH = "{gh_token}"\n'),
            ("private_key", f'KEY = """\n{priv_key_hdr}\n"""\n'),
        ]
        for label, body in samples:
            with self.subTest(secret=label):
                repo, base = self._new_repo()
                repo.commit_files({"src/creds.py": body}, f"add {label}")
                res = run_guard(repo.path, base)
                self.assertFalse(res.ok)
                sec_hits = [f for f in res.findings if f.code == "SEC-001"]
                self.assertGreaterEqual(len(sec_hits), 1)
                self.assertEqual(sec_hits[0].severity, "P0")

        # Placeholder value should not trigger SEC-001
        repo_ok, base_ok = self._new_repo()
        repo_ok.commit_files({"src/config.py": 'api_key = "your_api_key"\n'}, "placeholder")
        res_ok = run_guard(repo_ok.path, base_ok)
        self.assertTrue(res_ok.ok, res_ok.findings)
        self.assertNotIn("SEC-001", self._codes(res_ok))

    def test_test_skip(self) -> None:
        cases = [
            ("java_ignore", "tests/FooTest.java", "@Ignore\npublic void testFoo() {}\n"),
            ("pytest_skip", "tests/test_foo.py", "@pytest.mark.skip\ndef test_foo():\n    assert True\n"),
            ("js_skip", "tests/foo.test.js", 'it.skip("works", () => { expect(1).toBe(1); });\n'),
        ]
        for label, rel, body in cases:
            with self.subTest(case=label):
                repo, base = self._new_repo()
                repo.commit_files({rel: body}, f"add {label}")
                res = run_guard(repo.path, base)
                self.assertFalse(res.ok)
                self.assertIn("TEST-SKIP", self._codes(res))

    def test_lint_suppress(self) -> None:
        cases = [
            ("eslint", "src/ui.js", "// eslint-disable-next-line no-unused-vars\nconst x = 1;\n"),
            ("noqa", "src/util.py", "import os  # noqa: F401\n"),
        ]
        for label, rel, body in cases:
            with self.subTest(case=label):
                repo, base = self._new_repo()
                repo.commit_files({rel: body}, f"add {label}")
                res = run_guard(repo.path, base)
                self.assertFalse(res.ok)
                self.assertIn("LINT-SUPPRESS", self._codes(res))

    def test_err_001_empty_catch_and_except(self) -> None:
        cases = [
            ("py_single", "src/a.py", "try:\n    run()\nexcept: pass\n"),
            ("py_multi", "src/b.py", "try:\n    run()\nexcept Exception:\n    pass\n"),
            ("js_single", "src/c.js", "try { run(); } catch (e) {}\n"),
            ("js_multi", "src/d.js", "try {\n  run();\n} catch (e) {\n}\n"),
        ]
        for label, rel, body in cases:
            with self.subTest(case=label):
                repo, base = self._new_repo()
                repo.commit_files({rel: body}, f"add {label}")
                res = run_guard(repo.path, base)
                self.assertFalse(res.ok)
                self.assertIn("ERR-001", self._codes(res))

    def test_env_backdoor_prod_blocked_test_allowed(self) -> None:
        snippet = "if (process.env.NODE_ENV === 'test') { bypassAuth(); }\n"

        # Prod file -> blocked
        repo, base = self._new_repo()
        repo.commit_files({"src/auth.js": snippet}, "prod test-env backdoor")
        res_prod = run_guard(repo.path, base)
        self.assertFalse(res_prod.ok)
        self.assertIn("TEST-ENV-BACKDOOR", self._codes(res_prod))

        # Test file -> allowed
        repo2, base2 = self._new_repo()
        repo2.commit_files({"tests/auth.test.js": snippet}, "test file env check")
        res_test = run_guard(repo2.path, base2)
        self.assertTrue(res_test.ok, res_test.findings)
        self.assertNotIn("TEST-ENV-BACKDOOR", self._codes(res_test))

    def test_data_002_destructive_sql(self) -> None:
        # DROP TABLE in migration -> blocked
        repo, base = self._new_repo()
        repo.commit_files({"migrations/001_drop.sql": "DROP TABLE users;\n"}, "drop users")
        res = run_guard(repo.path, base)
        self.assertFalse(res.ok)
        self.assertIn("DATA-002", self._codes(res))

        # DELETE FROM without WHERE in migration -> blocked
        repo2, base2 = self._new_repo()
        repo2.commit_files({"migrations/002_purge.sql": "DELETE FROM sessions;\n"}, "purge sessions")
        res2 = run_guard(repo2.path, base2)
        self.assertFalse(res2.ok)
        self.assertIn("DATA-002", self._codes(res2))

        # DELETE FROM with WHERE -> allowed
        repo3, base3 = self._new_repo()
        repo3.commit_files(
            {"migrations/003_cleanup.sql": "DELETE FROM sessions WHERE expired = 1;\n"},
            "scoped cleanup",
        )
        res3 = run_guard(repo3.path, base3)
        self.assertTrue(res3.ok, res3.findings)
        self.assertNotIn("DATA-002", self._codes(res3))

    def test_assert_deleted(self) -> None:
        repo, base = self._new_repo(
            {
                "tests/test_calc.py": (
                    "def test_sum():\n"
                    "    result = 1 + 2\n"
                    "    assert result == 3\n"
                ),
            }
        )
        # Deleting assertion without replacement -> ASSERT-DELETED (P0)
        repo.commit_files(
            {
                "tests/test_calc.py": (
                    "def test_sum():\n"
                    "    result = 1 + 2\n"
                    "    print(result)\n"
                ),
            },
            "remove assertion",
        )
        res = run_guard(repo.path, base)
        self.assertFalse(res.ok)
        hits = [f for f in res.findings if f.code == "ASSERT-DELETED"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].severity, "P0")

        # Replacing assertion with another assertion -> clean
        repo2, base2 = self._new_repo(
            {
                "tests/test_calc.py": (
                    "def test_sum():\n"
                    "    assert 1 + 2 == 3\n"
                ),
            }
        )
        repo2.commit_files(
            {
                "tests/test_calc.py": (
                    "def test_sum():\n"
                    "    assert sum([1, 2]) == 3\n"
                ),
            },
            "replace assertion",
        )
        res2 = run_guard(repo2.path, base2)
        self.assertTrue(res2.ok, res2.findings)
        self.assertNotIn("ASSERT-DELETED", self._codes(res2))

    def test_guard_deleted(self) -> None:
        repo, base = self._new_repo(
            {
                "src/handler.py": (
                    "def delete_account(req):\n"
                    "    requireAuth(req)\n"
                    "    return perform_delete(req)\n"
                ),
            }
        )
        # Removing auth guard without replacement -> GUARD-DELETED (P1)
        repo.commit_files(
            {
                "src/handler.py": (
                    "def delete_account(req):\n"
                    "    return perform_delete(req)\n"
                ),
            },
            "remove auth guard",
        )
        res = run_guard(repo.path, base)
        hits = [f for f in res.findings if f.code == "GUARD-DELETED"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].severity, "P1")
        self.assertEqual(hits[0].path, "src/handler.py")

        # Replacing auth guard with another guard -> clean
        repo2, base2 = self._new_repo(
            {
                "src/handler.py": (
                    "def delete_account(req):\n"
                    "    requireAuth(req)\n"
                    "    return perform_delete(req)\n"
                ),
            }
        )
        repo2.commit_files(
            {
                "src/handler.py": (
                    "def delete_account(req):\n"
                    "    verifyToken(req)\n"
                    "    return perform_delete(req)\n"
                ),
            },
            "swap auth guard",
        )
        res2 = run_guard(repo2.path, base2)
        self.assertTrue(res2.ok, res2.findings)
        self.assertNotIn("GUARD-DELETED", self._codes(res2))


if __name__ == "__main__":
    unittest.main()
