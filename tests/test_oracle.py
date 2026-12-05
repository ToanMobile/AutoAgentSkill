"""oracle.py: the two phases of the red -> green run and where `setup` runs in them.

setup(reverted) -> tests on the reverted tree (run 1 + rerun) -> setup(HEAD) -> tests on the HEAD tree.
A setup that installs into a place shared by both trees (an emulator app, a global build dir) must not be
overwritten by setup(HEAD) before the reverted runs read it, and a reverted phase that fails must stop before
setup(HEAD) runs at all.
"""
import sys

sys.dont_write_bytecode = True

import os  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402

import support  # noqa: E402
from support import commit, new_repo, sh, write_json  # noqa: E402

ORACLE = os.path.join(support.SCRIPTS, "oracle.py")

# The test reads `calc` from the shared install dir (put first on sys.path), not from its own worktree, and
# records what it saw there, so the log shows which tree's build each run used.
PHASE_TEST = """import os
import sys
import unittest
SHARED = %r
sys.path.insert(0, SHARED)
from calc import add


class T(unittest.TestCase):
    def test_adds(self):
        with open(os.path.join(SHARED, "seen.log"), "a") as log:
            log.write("%%s %%s\\n" %% (os.path.basename(os.getcwd()), add(2, 3)))
        self.assertEqual(add(2, 3), 5, "sum wrong")
"""

BASE_CALC = "def add(a, b):\n    return a - b\n"
HEAD_CALC = "def add(a, b):\n    return a + b\n"
CMD = "python3 -B -m unittest -v tests.test_calc"


def started_lines(stdout):
    return [line.strip() for line in stdout.splitlines()
            if line.startswith("  … ") and line.rstrip().endswith("started")]


def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as handle:
        return [line.strip() for line in handle if line.strip()]


class OraclePhases(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="aas-test-oracle."))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.shared = os.path.join(self.root, "installed")      # outside both worktrees
        os.makedirs(self.shared)
        self.setup_log = os.path.join(self.root, "setup.log")
        self.seen_log = os.path.join(self.shared, "seen.log")
        self.repo, self.base = new_repo(self.root, "phases", {"calc.py": BASE_CALC, "tests/__init__.py": ""})
        commit(self.repo, {"calc.py": HEAD_CALC, "tests/test_calc.py": PHASE_TEST % self.shared})
        setup = (f"cp calc.py '{self.shared}/calc.py' && "
                 f"rm -rf '{self.shared}/__pycache__' && basename \"$(pwd)\" >> '{self.setup_log}'")
        self.spec = write_json(os.path.join(self.root, "ORACLE.json"), {
            "timeout": 120, "setup": setup,
            "tests": [{"name": "test_adds", "ac_ref": "AC-1", "test_path": "tests/test_calc.py", "cmd": CMD,
                       "red_signal": "sum wrong"}]})

    def run_oracle(self):
        return sh([sys.executable, "-B", ORACLE, self.base, "--spec", self.spec], cwd=self.repo)

    def test_setup_order_and_shared_resource(self):
        done = self.run_oracle()
        self.assertEqual(done.returncode, 0, done.stdout[-3000:] + done.stderr[-2000:])
        self.assertIn("red_green=proven", done.stdout, done.stdout[-3000:])
        self.assertEqual(started_lines(done.stdout), [
            "… setup on the reverted tree: started",
            "… test_adds: run 1 on the reverted tree: started",
            "… test_adds: run 2 on the reverted tree: started",
            "… setup on the HEAD tree: started",
            "… test_adds: run on the HEAD tree: started",
            "… test_adds: run 2 on the HEAD tree: started",      # HEAD runs twice: a flaky green is not proven
        ], done.stdout[-3000:])
        # setup ran once per tree, the reverted tree first.
        self.assertEqual(read_lines(self.setup_log), ["reverted", "head"])
        # Both reverted runs read the reverted build from the shared place (2 - 3 = -1): setup(HEAD) had not
        # overwritten it yet. Only the HEAD runs saw HEAD's build.
        self.assertEqual(read_lines(self.seen_log), ["reverted -1", "reverted -1", "head 5", "head 5"])

    def test_reverted_failure_never_runs_setup_head(self):
        # The test now fails for another reason than the plan's red_signal: the reverted phase stops there.
        commit(self.repo, {"tests/test_calc.py": (PHASE_TEST % self.shared).replace('"sum wrong"', '"other"')})
        done = self.run_oracle()
        self.assertEqual(done.returncode, 2, done.stdout[-3000:] + done.stderr[-2000:])
        self.assertIn("red_reason_mismatch", done.stdout)
        self.assertNotIn("setup on the HEAD tree", done.stdout)
        self.assertNotIn("on the HEAD tree: started", done.stdout)
        self.assertEqual(read_lines(self.setup_log), ["reverted"])
        self.assertTrue(all(line.startswith("reverted ") for line in read_lines(self.seen_log)),
                        read_lines(self.seen_log))


if __name__ == "__main__":
    unittest.main()
