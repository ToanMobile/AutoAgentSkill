"""Unit tests for aas_lite.mobile_guard (Android & iOS checks)."""

from __future__ import annotations

import plistlib
import subprocess
import tempfile
import unittest
from pathlib import Path

from aas_lite.mobile_guard import MobileGuardResult, run_mobile_guard


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _write(repo: Path, rel_path: str, content: str | bytes) -> Path:
    target = repo / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        target.write_bytes(content)
    else:
        target.write_text(content, encoding="utf-8")
    return target


CLEAN_ANDROID_MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="com.example.app">
    <application android:label="Example">
        <activity
            android:name=".MainActivity"
            android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
    </application>
</manifest>
"""


class TestMobileGuard(unittest.TestCase):
    @staticmethod
    def _codes(res: MobileGuardResult) -> set[str]:
        return {f.code for f in res.findings}

    def test_non_mobile_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write(repo, "src/main.py", "print('hello')\n")
            _write(repo, "README.md", "# Pure Python Repo\n")

            res = run_mobile_guard(repo)
            self.assertFalse(res.applicable)
            self.assertTrue(res.ok)
            self.assertEqual(res.findings, [])
            self.assertEqual(res.platforms, [])

    def test_android_clean_manifest_and_gradle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write(repo, "app/src/main/AndroidManifest.xml", CLEAN_ANDROID_MANIFEST)
            _write(
                repo,
                "app/build.gradle",
                "android {\n    defaultConfig {\n        targetSdk 35\n    }\n}\n",
            )

            res = run_mobile_guard(repo)
            self.assertTrue(res.applicable)
            self.assertTrue(res.ok)
            self.assertEqual(res.findings, [])
            self.assertEqual(res.platforms, ["android"])

    def test_android_and_001_debuggable(self) -> None:
        manifest = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <application android:debuggable="true">
        <activity android:name=".MainActivity" android:exported="true" />
    </application>
</manifest>
"""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write(repo, "app/src/main/AndroidManifest.xml", manifest)

            res = run_mobile_guard(repo)
            self.assertTrue(res.applicable)
            self.assertFalse(res.ok)
            hits = [f for f in res.findings if f.code == "AND-001"]
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].severity, "P0")

        # Debug build-type manifest is ignored by main-manifest check
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write(repo, "app/src/debug/AndroidManifest.xml", manifest)
            res_debug = run_mobile_guard(repo)
            self.assertTrue(res_debug.applicable)
            self.assertTrue(res_debug.ok)
            self.assertEqual(res_debug.findings, [])

    def test_android_and_002_missing_exported(self) -> None:
        manifest = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <application>
        <activity android:name=".DeepLinkActivity">
            <intent-filter>
                <action android:name="android.intent.action.VIEW" />
            </intent-filter>
        </activity>
    </application>
</manifest>
"""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write(repo, "app/src/main/AndroidManifest.xml", manifest)

            res = run_mobile_guard(repo)
            self.assertTrue(res.applicable)
            self.assertFalse(res.ok)
            hits = [f for f in res.findings if f.code == "AND-002"]
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].severity, "P0")

    def test_android_and_003_target_sdk_below_floor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write(repo, "app/src/main/AndroidManifest.xml", CLEAN_ANDROID_MANIFEST)
            _write(
                repo,
                "app/build.gradle",
                "android {\n    defaultConfig {\n        targetSdk 33\n    }\n}\n",
            )

            res = run_mobile_guard(repo)
            self.assertTrue(res.applicable)
            self.assertTrue(res.ok)  # P1 warning does not fail P0 gate
            hits = [f for f in res.findings if f.code == "AND-003"]
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].severity, "P1")
            self.assertIn("33", hits[0].message)

            # Raising/lowering floor to 33 clears AND-003
            res_floor = run_mobile_guard(repo, target_sdk_floor=33)
            self.assertEqual(res_floor.findings, [])

    def test_android_and_101_cleartext_traffic(self) -> None:
        manifest = """<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <application android:usesCleartextTraffic="true">
        <activity android:name=".MainActivity" android:exported="true" />
    </application>
</manifest>
"""
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write(repo, "app/src/main/AndroidManifest.xml", manifest)

            res = run_mobile_guard(repo)
            self.assertTrue(res.applicable)
            self.assertTrue(res.ok)  # P1 warning
            hits = [f for f in res.findings if f.code == "AND-101"]
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].severity, "P1")

    def test_android_and_102_newly_added_read_sms_in_diff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init")
            _git(repo, "config", "user.name", "AAS Test")
            _git(repo, "config", "user.email", "aas-test@example.com")
            _git(repo, "config", "commit.gpgsign", "false")

            _write(repo, "app/src/main/AndroidManifest.xml", CLEAN_ANDROID_MANIFEST)
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "base manifest")
            base = _git(repo, "rev-parse", "HEAD")

            with_sms = CLEAN_ANDROID_MANIFEST.replace(
                "<application",
                '    <uses-permission android:name="android.permission.READ_SMS" />\n    <application',
            )
            _write(repo, "app/src/main/AndroidManifest.xml", with_sms)
            _git(repo, "add", "-A")
            _git(repo, "commit", "-m", "add READ_SMS")

            res = run_mobile_guard(repo, base_ref=base)
            self.assertTrue(res.applicable)
            self.assertTrue(res.ok)  # P1 warning
            hits = [f for f in res.findings if f.code == "AND-102"]
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].severity, "P1")
            self.assertIn("READ_SMS", hits[0].message)

            # When READ_SMS already existed in base and was not newly added, AND-102 is not raised
            head = _git(repo, "rev-parse", "HEAD")
            res_same = run_mobile_guard(repo, base_ref=head)
            self.assertNotIn("AND-102", self._codes(res_same))

    def test_ios_ios_001_arbitrary_loads(self) -> None:
        plist_data = {
            "CFBundleIdentifier": "com.example.ios",
            "NSAppTransportSecurity": {
                "NSAllowsArbitraryLoads": True,
            },
            "NSCameraUsageDescription": "Scan QR codes",
        }
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write(repo, "MyApp/Info.plist", plistlib.dumps(plist_data))

            res = run_mobile_guard(repo)
            self.assertTrue(res.applicable)
            self.assertTrue(res.ok)  # P1 warning
            self.assertEqual(res.platforms, ["ios"])
            hits = [f for f in res.findings if f.code == "IOS-001"]
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].severity, "P1")

    def test_ios_ios_002_empty_camera_usage_description(self) -> None:
        plist_data = {
            "CFBundleIdentifier": "com.example.ios",
            "NSCameraUsageDescription": "   ",
        }
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write(repo, "MyApp/Info.plist", plistlib.dumps(plist_data))

            res = run_mobile_guard(repo)
            self.assertTrue(res.applicable)
            self.assertTrue(res.ok)  # P1 warning
            self.assertEqual(res.platforms, ["ios"])
            hits = [f for f in res.findings if f.code == "IOS-002"]
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].severity, "P1")
            self.assertIn("NSCameraUsageDescription", hits[0].message)

    def test_ios_clean_plist(self) -> None:
        plist_data = {
            "CFBundleIdentifier": "com.example.ios",
            "NSAppTransportSecurity": {
                "NSAllowsArbitraryLoads": False,
            },
            "NSCameraUsageDescription": "Used to scan receipts",
        }
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write(repo, "MyApp/Info.plist", plistlib.dumps(plist_data))

            res = run_mobile_guard(repo)
            self.assertTrue(res.applicable)
            self.assertTrue(res.ok)
            self.assertEqual(res.findings, [])
            self.assertEqual(res.platforms, ["ios"])

    def test_ios_test_target_plist_ignored(self) -> None:
        plist_data = {
            "NSAppTransportSecurity": {"NSAllowsArbitraryLoads": True},
            "NSCameraUsageDescription": "",
        }
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _write(repo, "MyAppTests/Info.plist", plistlib.dumps(plist_data))

            res = run_mobile_guard(repo)
            self.assertFalse(res.applicable)
            self.assertTrue(res.ok)
            self.assertEqual(res.findings, [])


if __name__ == "__main__":
    unittest.main()
