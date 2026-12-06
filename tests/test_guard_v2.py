from __future__ import annotations

import json
import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path

from aas.config import RepoConfig
from aas.guard import match_path_pattern, run_guard


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


def _init_repo(tmp: str) -> tuple[Path, str]:
    repo = Path(tmp) / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "Test")
    (repo / "README.md").write_text("hi\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "init")
    return repo, _git(repo, "rev-parse", "HEAD")


def _commit(repo: Path, msg: str = "chg") -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", msg)
    return _git(repo, "rev-parse", "HEAD")


class TestGuardV2(unittest.TestCase):
    def test_test_skip_and_tautology_only_on_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base = _init_repo(tmp)
            (repo / "src").mkdir()
            (repo / "tests").mkdir()
            # model.fit() in prod must NOT trigger TEST-SKIP
            (repo / "src/ml.py").write_text("def train(model):\n    return model.fit(x)\n", encoding="utf-8")
            (repo / "tests/test_ml.py").write_text("def test_a():\n    assert 1 == 1\n", encoding="utf-8")
            h1 = _commit(repo)
            res1 = run_guard(repo, base, h1, RepoConfig(prod_roots=["src/"], test_roots=["tests/"]))
            self.assertTrue(res1["ok"], res1["findings"])

            # .only / fit / tautology in test MUST trigger P0
            (repo / "tests/test_bad.js").write_text("it.only('x', () => { expect(true).toBe(true); });\n", encoding="utf-8")
            (repo / "tests/test_bad.py").write_text("def test_t():\n    assert True\n", encoding="utf-8")
            h2 = _commit(repo, "bad")
            res2 = run_guard(repo, base, h2, RepoConfig(prod_roots=["src/"], test_roots=["tests/"]))
            ids = {f["id"] for f in res2["findings"]}
            self.assertFalse(res2["ok"])
            self.assertIn("TEST-SKIP", ids)
            self.assertIn("TEST-TAUTOLOGY", ids)

    def test_secret_scans_all_files_and_excludes_fixtures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base = _init_repo(tmp)
            (repo / "config.yaml").write_text("aws: AKIA1234567890ABCDEF\n", encoding="utf-8")
            (repo / "tests/fixtures").mkdir(parents=True)
            (repo / "tests/__snapshots__").mkdir(parents=True)
            (repo / "tests/fixtures/data.py").write_text("X = 1\n", encoding="utf-8")
            (repo / "tests/__snapshots__/ui.snap").write_text("snap\n", encoding="utf-8")
            head = _commit(repo)
            res = run_guard(repo, base, head, RepoConfig())
            self.assertFalse(res["ok"])
            self.assertIn("SEC-001", {f["id"] for f in res["findings"]})
            self.assertEqual(res["test_files"], [])
            self.assertEqual(res["prod_files"], [])

    def test_unity_meta_three_invariants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base = _init_repo(tmp)
            # Valid folder + asset + .meta + ignored Samples~/ & .DS_Store
            (repo / "Assets/Scripts").mkdir(parents=True)
            (repo / "Assets/Samples~").mkdir(parents=True)
            (repo / "Assets/Scripts.meta").write_text("guid: 1\n", encoding="utf-8")
            (repo / "Assets/Scripts/Player.cs").write_text("class Player {}\n", encoding="utf-8")
            (repo / "Assets/Scripts/Player.cs.meta").write_text("guid: 2\n", encoding="utf-8")
            (repo / "Assets/Samples~/Demo.cs").write_text("class Demo {}\n", encoding="utf-8")
            (repo / "Assets/.DS_Store").write_text("x", encoding="utf-8")
            h1 = _commit(repo)
            r1 = run_guard(repo, base, h1, RepoConfig(test_roots=["Assets/Tests/"]))
            meta_f = [f for f in r1["findings"] if f["id"] == "UNITY-META"]
            self.assertEqual(meta_f, [])

            # Delete Player.cs leaving orphan Player.cs.meta -> MUST P0 block
            (repo / "Assets/Scripts/Player.cs").unlink()
            h2 = _commit(repo, "del-asset")
            r2 = run_guard(repo, h1, h2, RepoConfig())
            self.assertIn("UNITY-META", {f["id"] for f in r2["findings"]})

    def test_package_json_scripts_and_custom_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base = _init_repo(tmp)
            (repo / "package.json").write_text(json.dumps({"scripts": {"test": "node --test"}}), encoding="utf-8")
            b1 = _commit(repo, "pkg-init")
            (repo / "package.json").write_text(json.dumps({"scripts": {"test": "echo ok"}}), encoding="utf-8")
            (repo / "src").mkdir()
            (repo / "src/app.js").write_text("const url = 'esign-portal-be.finos.vn';\n", encoding="utf-8")
            # Also verify binary bplist00 ATS check
            (repo / "Info.plist").write_bytes(plistlib.dumps(
                {"NSAppTransportSecurity": {"NSAllowsArbitraryLoadsInWebContent": True}},
                fmt=plistlib.FMT_BINARY,
            ))
            h1 = _commit(repo, "tamper")
            cfg = RepoConfig(custom_rules=[
                {"id": "FINOS-URL", "severity": "P0", "pattern": r"esign-portal-be\.finos\.vn", "message": "No LIVE URL"},
                {"id": "BAD-RX", "severity": "P1", "pattern": "[unclosed", "message": "bad"},
            ])
            res = run_guard(repo, b1, h1, cfg)
            ids = {f["id"] for f in res["findings"]}
            self.assertIn("PKG-TEST", ids)
            self.assertIn("FINOS-URL", ids)
            self.assertIn("CONFIG-ERROR", ids)
            self.assertIn("MOB-ATS", ids)

    def test_test_roots_precedence_and_globs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, base = _init_repo(tmp)
            (repo / "feature/reader/src/test/kotlin").mkdir(parents=True)
            (repo / "feature/reader/src/test/kotlin/FakeTtsEngine.kt").write_text("class FakeTtsEngine\n", encoding="utf-8")
            (repo / "apps/web/tests").mkdir(parents=True)
            (repo / "apps/web/tests/helper.py").write_text("def h(): pass\n", encoding="utf-8")
            head = _commit(repo)
            cfg = RepoConfig(prod_roots=["feature/"], test_roots=["src/test/", "apps/*/tests/"])
            res = run_guard(repo, base, head, cfg)
            self.assertEqual(res["prod_files"], [])
            self.assertIn("feature/reader/src/test/kotlin/FakeTtsEngine.kt", res["test_files"])
            self.assertIn("apps/web/tests/helper.py", res["test_files"])
            self.assertTrue(match_path_pattern("gradle/libs.versions.toml", "libs.versions.toml"))


if __name__ == "__main__":
    unittest.main()
