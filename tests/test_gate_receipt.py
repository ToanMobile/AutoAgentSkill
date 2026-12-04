"""gate_receipt.py: device lists (.adb-allowlist / .adb-denylist), maestro_call and adb_calls."""
import sys

sys.dont_write_bytecode = True

import os  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
import types  # noqa: E402
import unittest  # noqa: E402

import support  # noqa: E402,F401  (puts the scripts on sys.path)
from support import new_repo  # noqa: E402
import gate_receipt as GR  # noqa: E402

NEEDS_HUMAN = "device {}: the base has no .adb-allowlist (needs_human: name an allowed device)"


class DeviceList(unittest.TestCase):
    def test_comment_line_inline_comment_and_blank_lines(self):
        text = "# lab phones\nemulator-5554  # the CI emulator\n\n  R58M  pixel-7 # two on a line\n#old-1\n"
        self.assertEqual(GR.device_list(text), ["emulator-5554", "R58M", "pixel-7"])

    def test_comments_only_lists_none(self):
        self.assertEqual(GR.device_list("# nobody yet\n   # old-1\n"), [])
        self.assertEqual(GR.device_list(""), [])


class DeviceProblems(unittest.TestCase):
    """Gate.device_problems reads the lists from the base commit (git show <base>:<file>) in the cwd's repo."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="aas-test-devices."))
        self.addCleanup(shutil.rmtree, self.root, True)

    def problems(self, files, ids):
        repo, base = new_repo(self.root, f"r{len(os.listdir(self.root))}", files)
        here = os.getcwd()
        os.chdir(repo)
        try:
            return GR.Gate.device_problems(types.SimpleNamespace(base=base), ids)
        finally:
            os.chdir(here)

    def test_allowlist_and_denylist_with_comments(self):
        files = {".adb-allowlist": "# phones\nemulator-5554  # CI\n# old-phone\n",
                 ".adb-denylist": "#bad-1\nprod-phone # never\n"}
        self.assertEqual(self.problems(files, ["emulator-5554"]), [])
        # A commented-out device is not allowed, nor is a word of a comment.
        self.assertEqual(self.problems(files, ["old-phone"]), ["device old-phone is not in .adb-allowlist"])
        self.assertEqual(self.problems(files, ["CI"]), ["device CI is not in .adb-allowlist"])
        self.assertEqual(self.problems(files, ["phones"]), ["device phones is not in .adb-allowlist"])
        # The inline comment is cut, so the denied device is denied; a commented-out denial denies nothing.
        self.assertEqual(self.problems(files, ["prod-phone"]), ["device prod-phone is in .adb-denylist"])
        self.assertNotIn("denylist", " ".join(self.problems(files, ["bad-1"])))

    def test_comments_only_allowlist_needs_human(self):
        files = {".adb-allowlist": "# name the allowed devices here\n# emulator-5554\n"}
        self.assertEqual(self.problems(files, ["emulator-5554"]), [NEEDS_HUMAN.format("emulator-5554")])

    def test_no_allowlist_needs_human(self):
        self.assertEqual(self.problems({"README": "x\n"}, ["emulator-5554"]), [NEEDS_HUMAN.format("emulator-5554")])

    def test_comments_only_denylist_denies_nothing(self):
        files = {".adb-allowlist": "emulator-5554\n", ".adb-denylist": "# emulator-5554\n#  # \n"}
        self.assertEqual(self.problems(files, ["emulator-5554"]), [])


class MaestroCall(unittest.TestCase):
    CASES = (
        (["--device", "emulator-5554", "test", "flow.yaml"], ("device", ["emulator-5554"])),
        (["test", "--device", "emulator-5554", "flow.yaml"], ("device", ["emulator-5554"])),
        (["test", "--udid", "A1B2,C3D4", "flow.yaml"], ("device", ["A1B2", "C3D4"])),
        (["test", "--udid=A1B2", "flow.yaml"], ("device", ["A1B2"])),
        (["test", "flow.yaml"], ("nodevice", [])),
        (["test", "flow.yaml", "-v"], ("nodevice", [])),
        (["cloud", "--app-file", "a.apk", "flows/"], ("cloud", ["`maestro cloud`"])),
        (["cloud"], ("cloud", ["`maestro cloud`"])),
        (["cloud", "-v"], ("cloud", ["`maestro cloud`"])),
        (["test", "-h", "--api-key", "k"], ("cloud", ["`--api-key`"])),
        (["--version"], (None, [])),
        (["-v"], (None, [])),
        (["test", "--help"], (None, [])),
        (["list-devices"], (None, [])),
    )

    def test_cases(self):
        for args, want in self.CASES:
            with self.subTest(args=" ".join(args)):
                self.assertEqual(GR.maestro_call(args), want)


class AdbCalls(unittest.TestCase):
    CASES = (
        ("adb -s emulator-5554 shell screencap -p", (["emulator-5554"], [])),
        ("adb -d install a.apk", ([], ["adb -d picks a device without -s <serial>"])),
        ("adb shell input tap 1 1", ([], ["adb without -s <serial>"])),
        ("adb devices", ([], [])),
        ("adb -s R58M install a.apk && adb -e shell ls", (["R58M"], ["adb -e picks a device without -s <serial>"])),
    )

    def test_cases(self):
        for text, want in self.CASES:
            with self.subTest(text=text):
                self.assertEqual(GR.adb_calls(text), want)


if __name__ == "__main__":
    unittest.main()
