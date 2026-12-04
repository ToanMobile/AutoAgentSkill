"""_paths.py: the one definition of a test file, shared by static_check.py, locked_files.py and oracle.py."""
import sys

sys.dont_write_bytecode = True

import unittest  # noqa: E402

import support  # noqa: E402,F401  (puts the scripts on sys.path)
import _paths  # noqa: E402
import build_prompt  # noqa: E402
import locked_files  # noqa: E402
import oracle  # noqa: E402
import static_check  # noqa: E402

CASES = {
    ".maestro/login.yaml": True,
    ".maestro/login.yml": True,
    "app/.maestro/home.yml": True,
    ".maestro/flows/config.yaml": True,       # a flow in a subfolder that happens to be named config
    ".maestro/config.yaml": False,            # Maestro's runner configuration
    ".maestro/config.yml": False,
    "app/.maestro/config.yaml": False,
    "src/__snapshots__/a.snap": True,
    "lib/goldens/a.png": True,
    "lib/golden/a.png": True,
    "test/fixtures/data.json": True,
    "pkg/testdata/in.txt": True,
    "src/tests/helper.py": True,
    "src/test_calc.py": True,
    "src/calc_test.go": True,
    "web/a.spec.ts": True,
    "web/a.test.js": True,
    "src/PodSpec.java": True,                 # stem ends in Spec: production only via production_paths
    "src/app.py": False,
    "README.md": False,
    "config.yaml": False,
}

IMPORTERS = (("static_check", static_check), ("locked_files", locked_files), ("oracle", oracle))


class IsTest(unittest.TestCase):
    def test_cases(self):
        for path, want in CASES.items():
            with self.subTest(path=path):
                self.assertEqual(_paths.is_test(path), want)

    def test_production_path_is_never_a_test(self):
        self.assertFalse(_paths.is_test("src/PodSpec.java", {"src/PodSpec.java"}))
        self.assertFalse(locked_files.is_test("src/PodSpec.java", frozenset({"src/PodSpec.java"})))

    def test_goldens_and_snapshots_are_test_data(self):
        self.assertIn("goldens", _paths.TEST_DATA_DIRS)
        self.assertIn("__snapshots__", _paths.TEST_DATA_DIRS)
        self.assertIn(".maestro", _paths.TEST_DIRS)


class SharedDefinition(unittest.TestCase):
    def test_same_objects_in_every_importer(self):
        for name, module in IMPORTERS:
            with self.subTest(module=name):
                self.assertIs(module.is_test, _paths.is_test)
                self.assertIs(module.TEST_DIRS, _paths.TEST_DIRS)
                self.assertIs(module.TEST_DATA_DIRS, _paths.TEST_DATA_DIRS)
                self.assertIs(module.MAESTRO_CONFIG, _paths.MAESTRO_CONFIG)

    def test_same_behaviour_in_every_importer(self):
        for name, module in IMPORTERS:
            for path, want in CASES.items():
                with self.subTest(module=name, path=path):
                    self.assertEqual(module.is_test(path), want)
        for path, want in CASES.items():
            with self.subTest(module="build_prompt", path=path):
                self.assertEqual(build_prompt.is_test(path), want)


if __name__ == "__main__":
    unittest.main()
