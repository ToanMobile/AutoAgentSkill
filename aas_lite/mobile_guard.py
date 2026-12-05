from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import plistlib
import re
import subprocess
from typing import Optional
import xml.etree.ElementTree as ET

from .guard import GitRunner, GuardFinding, default_git_runner, parse_unified_diff

ANDROID_NS = "http://schemas.android.com/apk/res/android"
_EXPORTED_TAGS = frozenset({"activity", "activity-alias", "service", "receiver"})
_NON_MAIN_MANIFEST_DIRS = frozenset({"debug", "androidtest", "test", "testfixtures"})
_SKIP_DIRS = frozenset({
    ".git", "node_modules", "build", ".gradle", "Pods", "DerivedData", "Carthage",
    ".build", "SourcePackages", "vendor", "dist", "target", "__pycache__", ".venv", "venv",
})
_TARGET_SDK_RE = re.compile(r"\btargetSdk(?:Version)?(?:\s*\.set)?\s*(?:=\s*|\(\s*|\s+)(\d+)\b")
_HIGH_RISK_PERM_RE = re.compile(
    r"\b(READ_SMS|RECEIVE_SMS|(?:READ_|WRITE_)?CALL_LOG|MANAGE_EXTERNAL_STORAGE"
    r"|REQUEST_INSTALL_PACKAGES|QUERY_ALL_PACKAGES)\b"
)
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


@dataclass(frozen=True)
class MobileGuardResult:
    applicable: bool
    ok: bool
    findings: list[GuardFinding] = field(default_factory=list)
    platforms: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "applicable": self.applicable,
            "ok": self.ok,
            "platforms": list(self.platforms),
            "findings": [f.to_dict() for f in self.findings],
        }


def _find_line(text: str, needle: str) -> int:
    for idx, line in enumerate(text.splitlines(), start=1):
        if needle in line:
            return idx
    return 1


def _is_main_manifest(rel_path: str) -> bool:
    return not any(p.lower() in _NON_MAIN_MANIFEST_DIRS for p in rel_path.replace("\\", "/").split("/")[:-1])


def _is_ios_test_or_bundle(rel_path: str) -> bool:
    return any(p.endswith(("Tests", "UITests", ".framework", ".xcframework", ".bundle")) for p in rel_path.replace("\\", "/").split("/")[:-1])


def detect_mobile_files(repo: Path) -> tuple[list[Path], list[Path], list[Path]]:
    """Return (android_manifests, gradle_files, ios_plists) discovered under repo."""
    manifests: list[Path] = []
    gradles: list[Path] = []
    plists: list[Path] = []
    for root, dirs, files in os.walk(repo):
        dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS and not d.endswith((".framework", ".xcframework")))
        root_path = Path(root)
        for fname in sorted(files):
            fpath = root_path / fname
            if fname == "AndroidManifest.xml":
                manifests.append(fpath)
            elif fname in ("build.gradle", "build.gradle.kts"):
                gradles.append(fpath)
            elif fname == "Info.plist" and not _is_ios_test_or_bundle(fpath.relative_to(repo).as_posix()):
                plists.append(fpath)
    return manifests, gradles, plists


def check_android_manifest(xml_text: str, rel_path: str) -> list[GuardFinding]:
    """Validate an AndroidManifest.xml string for AND-001, AND-002, and AND-101."""
    if not _is_main_manifest(rel_path):
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        return [GuardFinding("AND-000", "P0", rel_path, 1, f"Malformed AndroidManifest.xml: {exc}")]

    findings: list[GuardFinding] = []
    debuggable_attr = f"{{{ANDROID_NS}}}debuggable"
    exported_attr = f"{{{ANDROID_NS}}}exported"
    cleartext_attr = f"{{{ANDROID_NS}}}usesCleartextTraffic"
    name_attr = f"{{{ANDROID_NS}}}name"

    for elem in root.iter():
        tag = elem.tag.rsplit("}", 1)[-1]
        if elem.attrib.get(debuggable_attr, "").strip().lower() == "true":
            findings.append(GuardFinding("AND-001", "P0", rel_path, _find_line(xml_text, "debuggable"), 'android:debuggable="true" is forbidden in main AndroidManifest.xml'))
        if elem.attrib.get(cleartext_attr, "").strip().lower() == "true":
            findings.append(GuardFinding("AND-101", "P1", rel_path, _find_line(xml_text, "usesCleartextTraffic"), 'android:usesCleartextTraffic="true" enabled in main AndroidManifest.xml'))
        if tag in _EXPORTED_TAGS and any(c.tag.rsplit("}", 1)[-1] == "intent-filter" for c in elem) and exported_attr not in elem.attrib:
            comp = elem.attrib.get(name_attr, tag)
            line = _find_line(xml_text, comp) if comp != tag else _find_line(xml_text, f"<{tag}")
            findings.append(GuardFinding("AND-002", "P0", rel_path, line, f"<{tag}> ({comp}) has <intent-filter> without android:exported"))
    return findings


def check_gradle_target_sdk(gradle_text: str, rel_path: str, target_sdk_floor: int = 35) -> list[GuardFinding]:
    """Check Gradle build script for targetSdk/targetSdkVersion below target_sdk_floor."""
    findings: list[GuardFinding] = []
    cleaned = _BLOCK_COMMENT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), gradle_text)
    for lineno, line in enumerate(cleaned.splitlines(), start=1):
        code = line.split("//", 1)[0]
        for m in _TARGET_SDK_RE.finditer(code):
            sdk = int(m.group(1))
            if sdk < target_sdk_floor:
                findings.append(GuardFinding("AND-003", "P1", rel_path, lineno, f"targetSdk ({sdk}) is below floor ({target_sdk_floor})"))
    return findings


def check_android_diff_permissions(diff_text: str) -> list[GuardFinding]:
    """Flag newly added high-risk Android permissions in unified diff output."""
    findings: list[GuardFinding] = []
    for file_diff in parse_unified_diff(diff_text):
        if not file_diff.path.endswith("AndroidManifest.xml"):
            continue
        for hunk in file_diff.hunks:
            for lineno, text in hunk.added:
                if text.strip().startswith("<!--"):
                    continue
                for m in _HIGH_RISK_PERM_RE.finditer(text):
                    findings.append(GuardFinding("AND-102", "P1", file_diff.path, lineno, f"High-risk Android permission added: {m.group(1)}"))
    return findings


def check_ios_plist(plist_bytes: bytes, rel_path: str) -> list[GuardFinding]:
    """Validate an iOS Info.plist payload for IOS-001 and IOS-002."""
    try:
        data = plistlib.loads(plist_bytes)
    except Exception as exc:
        return [GuardFinding("IOS-000", "P1", rel_path, 1, f"Malformed Info.plist: {exc}")]
    if not isinstance(data, dict):
        return []

    findings: list[GuardFinding] = []
    preview = plist_bytes.decode("utf-8", errors="ignore")
    ats = data.get("NSAppTransportSecurity")
    if (isinstance(ats, dict) and ats.get("NSAllowsArbitraryLoads") is True) or data.get("NSAllowsArbitraryLoads") is True:
        findings.append(GuardFinding("IOS-001", "P1", rel_path, _find_line(preview, "NSAllowsArbitraryLoads"), "NSAllowsArbitraryLoads is enabled in Info.plist"))

    for key, value in sorted(data.items()):
        if isinstance(key, str) and key.startswith("NS") and key.endswith("UsageDescription"):
            if not isinstance(value, str) or not value.strip():
                findings.append(GuardFinding("IOS-002", "P1", rel_path, _find_line(preview, key), f"Usage description key '{key}' is missing a non-empty description string"))
    return findings


def run_mobile_guard(
    repo: str | Path,
    base_ref: Optional[str] = None,
    *,
    target_sdk_floor: int = 35,
    head_ref: str = "HEAD",
    git_runner: Optional[GitRunner] = None,
) -> MobileGuardResult:
    """Auto-detect Android/iOS project files and run mobile-specific guard checks."""
    repo_path = Path(repo)
    manifests, gradles, plists = detect_mobile_files(repo_path)
    platforms = (["android"] if (manifests or gradles) else []) + (["ios"] if plists else [])
    if not platforms:
        return MobileGuardResult(applicable=False, ok=True, findings=[])

    findings: list[GuardFinding] = []
    for manifest in manifests:
        findings.extend(check_android_manifest(manifest.read_text(encoding="utf-8", errors="replace"), manifest.relative_to(repo_path).as_posix()))
    for gradle in gradles:
        findings.extend(check_gradle_target_sdk(gradle.read_text(encoding="utf-8", errors="replace"), gradle.relative_to(repo_path).as_posix(), target_sdk_floor=target_sdk_floor))
    if "android" in platforms and base_ref:
        runner = git_runner or default_git_runner
        try:
            diff_text = runner(repo_path, ["-c", "core.quotePath=false", "diff", "-U0", "--no-renames", base_ref, head_ref])
            findings.extend(check_android_diff_permissions(diff_text))
        except (subprocess.CalledProcessError, FileNotFoundError):
            pass
    for plist in plists:
        findings.extend(check_ios_plist(plist.read_bytes(), plist.relative_to(repo_path).as_posix()))

    return MobileGuardResult(
        applicable=True,
        ok=not any(f.severity == "P0" for f in findings),
        findings=findings,
        platforms=platforms,
    )
