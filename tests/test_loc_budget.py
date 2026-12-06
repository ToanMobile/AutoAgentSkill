from __future__ import annotations

import ast
import io
import subprocess
import tokenize
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CORE_CAPS_P1 = {
    "aas/__init__.py": 10,
    "aas/_util.py": 90,
    "aas/config.py": 100,
    "aas/guard.py": 340,
    "aas/tests.py": 235,
    "aas/evidence.py": 110,
    "aas/review.py": 295,
    "aas/worktree.py": 165,
    "aas/guard_hook.py": 95,
    "aas/verify.py": 165,
    "install.sh": 85,
    "skills/aas/SKILL.md": 60,
}
AFK_CAP_P2 = {"aas/afk.py": 250}

NON_CORE_ALLOWLIST = {
    "README.md",
    "LICENSE",
    "THREAT_MODEL.md",
    ".gitignore",
    "VERSION",
    "verify.toml",
    "verify.toml.example",
    ".github/workflows/ci.yml",
    "tests/__init__.py",
    "docs/afk-setup.md",
}

STDLIB_ALLOWLIST = {
    "__future__", "argparse", "base64", "concurrent", "contextlib",
    "dataclasses", "fcntl", "fnmatch", "glob", "hashlib", "io", "json",
    "os", "pathlib", "plistlib", "re", "shlex", "shutil", "signal",
    "struct", "subprocess", "sys", "tempfile", "time", "tomllib",
    "typing", "urllib", "xml",
}
BANNED_NAMES = {"eval", "exec", "compile", "__import__", "__builtins__"}

REQUIRED_REGRESSION_TESTS = {
    "tests/test_guard_v2.py": {
        "test_test_skip_and_tautology_only_on_tests",
        "test_secret_scans_all_files_and_excludes_fixtures",
        "test_unity_meta_three_invariants",
        "test_package_json_scripts_and_custom_rules",
        "test_test_roots_precedence_and_globs",
    },
    "tests/test_tests_v2.py": {
        "test_junit_stale_and_nunit_failed_states",
        "test_stdout_stderr_and_pass_pattern_rc0_fail",
        "test_cooldown_top_level_and_hashed_base_sha",
        "test_red_clean_restore_and_compile_error",
    },
    "tests/test_review_and_verify_v2.py": {
        "test_auto_panel_triggers_and_sequential_zero_dollar",
        "test_claude_envelope_and_profile_alias_map",
        "test_exit_precedence_and_json_error_contract",
        "test_guard_hook_parent_walk_and_tmp_whitelist",
    },
    "tests/test_config_and_worktree_v2.py": {
        "test_config_external_priority_and_legacy_keys",
        "test_worktree_cow_libs_and_unity_locks",
    },
}


def _count_stmts(tree: ast.AST) -> int:
    return sum(1 for node in ast.walk(tree) if isinstance(node, ast.stmt))


class TestAntiBloatLocks(unittest.TestCase):
    def _has_afk(self) -> bool:
        return (ROOT / "aas/afk.py").exists()

    def test_tracked_file_allowlist(self) -> None:
        out = subprocess.check_output(["git", "-C", str(ROOT), "ls-files"], text=True)
        allowed = set(CORE_CAPS_P1) | set(NON_CORE_ALLOWLIST)
        if self._has_afk():
            allowed |= set(AFK_CAP_P2)
        unexpected = [
            f for f in out.splitlines()
            if f not in allowed and not (f.startswith("tests/test_") and f.endswith(".py"))
        ]
        self.assertEqual(unexpected, [], f"Unexpected tracked files: {unexpected}")

    def test_loc_and_ast_budgets(self) -> None:
        caps = dict(CORE_CAPS_P1)
        total_cap, ast_cap = 1750, 1250
        if self._has_afk():
            caps.update(AFK_CAP_P2)
            total_cap, ast_cap = 2000, 1450
        total_lines = 0
        total_stmts = 0
        for rel, cap in caps.items():
            path = ROOT / rel
            self.assertTrue(path.is_file(), f"Missing core file: {rel}")
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertLessEqual(len(lines), cap, f"{rel}: {len(lines)} > {cap} LoC")
            total_lines += len(lines)
            if rel.startswith("aas/") and rel.endswith(".py"):
                text = path.read_text(encoding="utf-8")
                total_stmts += _count_stmts(ast.parse(text, filename=rel))
                for i, ln in enumerate(lines, 1):
                    self.assertLessEqual(len(ln), 140, f"{rel}:{i} exceeds 140 chars")
                non_empty = [len(ln) for ln in lines if ln.strip()]
                if non_empty:
                    self.assertLessEqual(sum(non_empty) / len(non_empty), 85.0, f"{rel} avg > 85")
                for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                    if tok.type == tokenize.OP and tok.string == ";":
                        self.fail(f"Semicolon packing forbidden in {rel}:{tok.start[0]}")
        self.assertLessEqual(total_lines, total_cap, f"Total core LoC {total_lines} > {total_cap}")
        self.assertLessEqual(total_stmts, ast_cap, f"Total AST stmts {total_stmts} > {ast_cap}")

        test_lines = sum(
            len(p.read_text(encoding="utf-8").splitlines())
            for p in sorted((ROOT / "tests").glob("test_*.py"))
        )
        self.assertLessEqual(test_lines, 1800, f"Test LoC {test_lines} > 1800")

    def test_frozen_stdlib_import_allowlist_and_forbidden_arch(self) -> None:
        for path in sorted((ROOT / "aas").glob("*.py")):
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text, filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertIn(top, STDLIB_ALLOWLIST | {"aas"}, f"{path.name}: banned {top}")
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        continue
                    top = (node.module or "").split(".")[0]
                    self.assertIn(top, STDLIB_ALLOWLIST | {"aas"}, f"{path.name}: banned {top}")
                elif isinstance(node, ast.Name):
                    self.assertNotIn(node.id, BANNED_NAMES, f"{path.name}: banned {node.id}")
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    self.assertNotIn("sandbox-exec", node.value, f"{path.name}: sandbox-exec banned")

    def test_verify_toml_self_lock(self) -> None:
        vpath = ROOT / "verify.toml"
        text = vpath.read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertLessEqual(len(lines), 40, f"verify.toml {len(lines)} > 40 LoC")
        self.assertNotIn("sh -c", text)
        self.assertNotIn("bash -c", text)
        cfg = tomllib.loads(text)
        protected = set(cfg.get("protected_paths", []))
        for req in ("tests/test_loc_budget.py", "THREAT_MODEL.md", "verify.toml"):
            self.assertIn(req, protected, f"verify.toml missing protected_path {req}")

    def test_required_regression_tests_have_assertions(self) -> None:
        for rel, required in REQUIRED_REGRESSION_TESTS.items():
            path = ROOT / rel
            self.assertTrue(path.is_file(), f"Missing regression test file: {rel}")
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
            found: dict[str, ast.FunctionDef] = {}
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef) and node.name in required:
                    found[node.name] = node
            missing = required - set(found)
            self.assertEqual(missing, set(), f"{rel} missing required tests: {missing}")
            for name, fn in found.items():
                has_assert = any(
                    isinstance(n, ast.Assert)
                    or (isinstance(n, ast.Attribute) and n.attr.startswith("assert"))
                    for n in ast.walk(fn)
                )
                self.assertTrue(has_assert, f"{rel}:{name} lacks assertions")


if __name__ == "__main__":
    unittest.main()
