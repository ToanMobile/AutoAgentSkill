"""Packaging: every file of the skill that SKILL.md, a reference or a template names by `$SKILL/<dir>/<name>` (or by a
bare `scripts/<name>` / `templates/<name>` / `references/<name>`) is shipped, and every script imports only modules the
skill ships or the standard library. A doc naming a missing module is a broken skill, whatever the scripts do."""
import sys

sys.dont_write_bytecode = True

import ast  # noqa: E402
import glob  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import unittest  # noqa: E402

import support  # noqa: E402

NAMED = re.compile(r"(?:\$SKILL/|(?<![\w/.$-]))(scripts|templates|references)/([A-Za-z0-9_][A-Za-z0-9_.-]*\.(?:py|mjs|sb|md))")


def docs():
    return [os.path.join(support.SKILL, "SKILL.md")] + sorted(
        glob.glob(os.path.join(support.SKILL, "references", "*.md"))
        + glob.glob(os.path.join(support.SKILL, "templates", "*.md")))


class Shipped(unittest.TestCase):
    def test_every_named_file_exists(self):
        missing = []
        for doc in docs():
            with open(doc, encoding="utf-8") as handle:
                for number, line in enumerate(handle, 1):
                    for kind, name in NAMED.findall(line):
                        if "<" in name or "*" in name:
                            continue
                        if not os.path.isfile(os.path.join(support.SKILL, kind, name)):
                            missing.append(f"{os.path.relpath(doc, support.SKILL)}:{number}: {kind}/{name}")
        self.assertEqual(missing, [], "docs name files the skill does not ship:\n" + "\n".join(missing))

    def test_key_modules_are_named_and_shipped(self):
        for name in ("ui_measure.mjs", "_journal.py", "_docs.py", "reviewer.sb", "next_step.py"):
            with self.subTest(name=name):
                self.assertTrue(os.path.isfile(os.path.join(support.SCRIPTS, name)), name)

    def test_scripts_import_only_shipped_or_stdlib_modules(self):
        shipped = {os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(support.SCRIPTS, "*.py"))}
        stdlib = set(getattr(sys, "stdlib_module_names", ())) or None
        problems = []
        for path in sorted(glob.glob(os.path.join(support.SCRIPTS, "*.py"))):
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module.split(".")[0]]
                for name in names:
                    if name in shipped or name == "__future__":
                        continue
                    if stdlib is not None and name not in stdlib:
                        problems.append(f"{os.path.basename(path)}:{node.lineno}: import {name}")
        self.assertEqual(problems, [], "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
