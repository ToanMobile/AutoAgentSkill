"""Smoke tests: every script compiles, install.sh parses, and install.sh's tree hash does not depend on which
SHA-256 tool (shasum -a 256 or sha256sum) the machine has."""
import sys

sys.dont_write_bytecode = True

import glob  # noqa: E402
import hashlib  # noqa: E402
import os  # noqa: E402
import py_compile  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402

import support  # noqa: E402
from support import sh, write  # noqa: E402


def python_files():
    return sorted(glob.glob(os.path.join(support.SCRIPTS, "*.py")) + glob.glob(os.path.join(support.LIB, "*.py")))


class Compiles(unittest.TestCase):
    def test_every_script_compiles(self):
        files = python_files()
        self.assertTrue(any(f.endswith("gate_receipt.py") for f in files), files)
        out = tempfile.mkdtemp(prefix="aas-test-pyc.")
        self.addCleanup(shutil.rmtree, out, True)
        for path in files:
            with self.subTest(path=os.path.relpath(path, support.ROOT)):
                # cfile in a temp dir: nothing is written next to the sources.
                py_compile.compile(path, cfile=os.path.join(out, os.path.basename(path) + "c"), doraise=True)

    def test_install_sh_parses(self):
        done = sh(["bash", "-n", support.INSTALL_SH])
        self.assertEqual(done.returncode, 0, done.stderr)


def install_sh_hash_code():
    """install.sh's SHA-256 tool choice and its tree_hash function, as they are in the file."""
    with open(support.INSTALL_SH, encoding="utf-8") as handle:
        text = handle.read()
    choose = re.search(r"^if command -v shasum .*?^fi\n", text, re.S | re.M)
    func = re.search(r"^tree_hash\(\) \{\n.*?^\}\n", text, re.S | re.M)
    stamp = re.search(r"^STAMP=(\S+)$", text, re.M)
    if not (choose and func and stamp):
        raise AssertionError("install.sh no longer has the SHA256 choice, tree_hash() or STAMP= this test reads")
    return f"STAMP={stamp.group(1)}\n{choose.group(0)}{func.group(0)}"


def expected_tree_hash(folder, stamp=".aas-install"):
    """tree_hash() recomputed in Python: `<hex>  ./<path>` lines in C-locale order, hashed again."""
    paths = []
    for dirpath, _dirs, names in os.walk(folder):
        for name in names:
            rel = "./" + os.path.relpath(os.path.join(dirpath, name), folder).replace(os.sep, "/")
            if name in (stamp, ".DS_Store") or name.endswith(".pyc") or "/__pycache__/" in rel:
                continue
            paths.append(rel)
    lines = []
    for rel in sorted(paths, key=lambda p: p.encode("utf-8")):
        with open(os.path.join(folder, rel), "rb") as handle:
            lines.append(f"{hashlib.sha256(handle.read()).hexdigest()}  {rel}\n")
    return hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()


class TreeHash(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="aas-test-hash."))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.folder = os.path.join(self.root, "skill")
        for path, content in {"SKILL.md": "# skill\n", "scripts/a.py": "x = 1\n", "scripts/b c.py": "y = 2\n",
                              "references/Z.md": "z\n", "references/a.md": "a\n", "empty": "",
                              ".aas-install": "stamp\n", ".DS_Store": "finder\n", "scripts/a.pyc": "\0",
                              "scripts/__pycache__/a.cpython-312.pyc": "\0"}.items():
            write(self.folder, path, content)
        self.code = install_sh_hash_code()

    def tree_hash(self, prelude=""):
        """(the SHA256 command install.sh chose, tree_hash of the folder) in a bash subshell."""
        script = f"set -euo pipefail\n{prelude}\n{self.code}\nprintf '%s\\n' \"$SHA256\"\ntree_hash \"$1\"\n"
        done = sh(["bash", "-c", script, "bash", self.folder])
        self.assertEqual(done.returncode, 0, done.stderr)
        chosen, digest = done.stdout.strip().splitlines()
        return chosen, digest

    @unittest.skipUnless(shutil.which("shasum") and shutil.which("sha256sum"), "needs both shasum and sha256sum")
    def test_shasum_and_sha256sum_give_the_same_hash(self):
        with_shasum = self.tree_hash()
        # A shell function named shasum that fails shadows the binary for install.sh's `command -v shasum &&
        # shasum -a 256 </dev/null` probe, so install.sh takes its sha256sum branch.
        with_sha256sum = self.tree_hash("shasum() { return 1; }")
        self.assertEqual(with_shasum[0], "shasum -a 256")
        self.assertEqual(with_sha256sum[0], "sha256sum")
        self.assertEqual(with_shasum[1], with_sha256sum[1])
        self.assertRegex(with_shasum[1], r"^[0-9a-f]{64}$")

    @unittest.skipUnless(shutil.which("shasum") or shutil.which("sha256sum"), "needs shasum or sha256sum")
    def test_hash_matches_python_and_ignores_stamp_and_caches(self):
        chosen, digest = self.tree_hash()
        self.assertEqual(digest, expected_tree_hash(self.folder), chosen)
        # The stamp, Finder files and Python caches do not change the hash; a real file does.
        write(self.folder, ".aas-install", digest + "\n")
        write(self.folder, "references/__pycache__/x.pyc", "\1")
        self.assertEqual(self.tree_hash()[1], digest)
        write(self.folder, "references/a.md", "changed\n")
        self.assertNotEqual(self.tree_hash()[1], digest)


if __name__ == "__main__":
    unittest.main()
