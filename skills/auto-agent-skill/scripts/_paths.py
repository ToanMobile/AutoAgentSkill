"""Shared by the scripts, not run on its own: the gate's one definition of a test file or test data.

static_check.py, locked_files.py and oracle.py import it (and keep the names
TEST_DIRS, TEST_DATA_DIRS, MAESTRO_CONFIG and is_test as aliases for their
own importers: gate_receipt.py, check_plan.py, build_prompt.py), so the
three can never disagree on what a test file is.

A test file is a file under a test directory (TEST_DIRS) or a test-data
directory (TEST_DATA_DIRS) at any depth, or one named test_*, *_test.*,
*.test.*, *.spec.*, or with a stem ending Test, Tests or Spec. A Maestro flow
(`.maestro/<flow>.yaml`) is a test file; `.maestro/config.yaml` (or `.yml`)
directly under `.maestro` is Maestro's runner configuration and is not.
A path in `production` (the plan's `production_paths`) is never a test.
"""
import fnmatch

TEST_DIRS = {"tests", "test", "__tests__", "androidTest", "integrationTest", "spec", "e2e", ".maestro"}
TEST_DATA_DIRS = {"testdata", "fixtures", "golden", "goldens", "snapshots", "__snapshots__"}
MAESTRO_CONFIG = "config.y*ml"  # .maestro/config.yaml is runner config, never a flow


def is_test(path, production=frozenset()):
    """A test file or test data (see the module text). A path in `production` is never a test."""
    if path in production:
        return False
    parts = path.split("/")
    name = parts[-1]
    if len(parts) > 1 and parts[-2] == ".maestro" and fnmatch.fnmatchcase(name, MAESTRO_CONFIG):
        return False
    stem = name.rsplit(".", 1)[0]
    return (
        any(p in TEST_DIRS or p in TEST_DATA_DIRS for p in parts[:-1])
        or name.startswith("test_")
        or any(m in name for m in ("_test.", ".test.", ".spec."))
        or stem.endswith(("Test", "Tests", "Spec"))
    )
