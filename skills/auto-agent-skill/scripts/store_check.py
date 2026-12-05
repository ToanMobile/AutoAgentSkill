#!/usr/bin/env python3
"""Gate step 5: the store rules of references/store.md §2 and §3, on the tracked files of a checkout.

Usage: store_check.py [--repo <checkout>] [--scoped-base <sha>] [--merged-manifest <file>]…
                      [--set-aside "<path>:<line>=N<k>"… --journal <task journal>]

Reads only the files git tracks in <repo> (default: the current directory),
never build output, plus each --merged-manifest given (the merged
AndroidManifest.xml a build of this gate wrote). Prints one line per finding:

    <CODE> critical|warn|unresolved <path>:<line> <the text found>

then the summary line that the gate receipt copies:

    store: <c> critical · <w> warn[ (<p> pre-existing)] · unresolved: <u>

or `store: not applicable` for a repo with no mobile app. A repo is a mobile app
when mobile_kind() says so (gate_receipt.py imports it to decide whether
store.txt is required): `flutter` (a pubspec.yaml on the Flutter SDK), `expo`
(an app.json with an "expo" key, or an app.json / app.config.* beside or under
a package.json that depends on expo), `kmp` (an iosMain or appleMain source
set), `android` (an AndroidManifest.xml), `ios` (an Info.plist or .xcodeproj).
A Heroku or web app.json alone is none of them.

Critical: AND-001 android:debuggable="true" outside src/debug/; AND-002 a
component with an <intent-filter> and no android:exported; AND-003 a targetSdk
below the floor (in a Gradle file, gradle.properties, a version catalog, Expo's
app.json or app.config.{js,ts,mjs,cjs,json}); IOS-001 a usage-description string
that is empty or a placeholder (in an Info.plist, a .strings file, Expo's
app.json or app.config.*, or an INFOPLIST_KEY_NS…UsageDescription build setting
in a .pbxproj or .xcconfig);
IOS-002 a required-reason API in iOS code with no PrivacyInfo.xcprivacy of
the app target: read in the code only (comments and string literals blanked
by static_check.code_only, a /* … */ comment over several lines included),
never in a test file (_paths.is_test). Warn: AND-101 cleartext traffic with no
networkSecurityConfig, AND-102 a sensitive permission, AND-103 allowBackup,
IOS-101 a privacy manifest that lacks the category of an API in use, IOS-102 a
purpose string under 10 characters. Unresolved: a value behind a variable;
IOS-002 a string literal of iOS code that is exactly the name of an API of the
table (a key, a selector, a class or symbol looked up at run time), when no
manifest of the app target declares its category (the STORE-IOS-002 review
item judges it); AND-000 / IOS-000 a manifest or Info.plist that is not
well-formed, then read by pattern with its comments left out.

Manifests and plists are parsed, never pattern-matched while they parse:
AndroidManifest.xml with the XML parser (pyexpat: XML comments are ignored,
any prefix an xmlns declaration binds to the Android namespace counts, else
`android:`; a DTD entity declaration is refused), Info.plist and PrivacyInfo.xcprivacy with
plistlib (XML or binary). A privacy manifest counts only when it is the app
target's: in the directory of an application's Info.plist (CFBundlePackageType
APPL, or no literal package type and no NSExtension / EXAppExtensionAttributes:
a widget's, an extension's or a framework's Info.plist is not one; one that does
not parse is not one), of a tracked INFOPLIST_FILE of a project.pbxproj that is
one, or the folder named after the .xcodeproj, or below it; never in a vendored,
built or test directory (Pods/, Carthage/, SourcePackages/, vendor/,
node_modules/, build/, a .framework, .xcframework, .bundle or .appex, a *Tests/
folder). For code inside an app directory only the manifests of that same
directory (the innermost app directory holding each) count; code outside every
app directory is covered by any app manifest. With no app directory found, any
such manifest outside those counts, unless an Info.plist was found and judged
not an app's (then none counts).

The targetSdk floor is the key `android_target_sdk_floor: <n>` of the main
checkout's .aas/config (found through `git rev-parse --git-common-dir`, so a
task worktree reads the same file) when set, else the default below (store.md §2 says how it
moves). The line `floor: …` names the source.

--merged-manifest: the run reports the merged manifests' findings only, and
counts none of the tracked files' (step 5's run printed those; the receipt
appends this summary to that one, so nothing is counted twice). A merged
finding that is the same code and text as a tracked manifest's finding is
printed with ` [same as a tracked line]` and, when it is a warn or unresolved
one, not counted again; a critical one is always counted.
--scoped-base: a critical finding on a tracked line that `git diff <sha> HEAD`
does not add is marked [pre-existing] and stays critical: it is counted, exits
2 and blocks the gate exactly as in full mode (store.md §2 says what to do).
The summary's `(<p> pre-existing)` counts those findings, which are among the
<c> critical ones. A --merged-manifest critical finding that is the same code
and text as a tracked line's pre-existing one is marked [pre-existing: same as
a tracked line]. The diff is read with core.quotePath=false through
static_check.py's header-aware parser, so a path with spaces or non-ASCII
letters, or a `+++` line inside a hunk, is read right.
--set-aside: an IOS-002 candidate that is not the API of the table (your own
`creationDate` property), as a human confirmed it: N<k> is the k-th
`needs_human:` line of --journal, `set aside IOS-002 at <path>:<line> — <why>`,
closed by an `unblocked: N<k> — …` line (written as an approval,
`— approved by <human>`). Printed as
`IOS-002 set-aside <path>:<line> (N<k>)` and not counted. Only IOS-002
candidates can be set aside.

Exit: 0 no critical finding; 2 a critical finding, or bad input (then no
summary line is printed, so the receipt says the store checks did not run).
"""

import argparse
import json
import os
import plistlib
import re
import subprocess
import sys
from xml.parsers import expat

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import static_check  # noqa: E402  (its header-aware diff parser and code_only)
from _paths import is_test  # noqa: E402  (one reading of what a test file is)

DEFAULT_FLOOR = 36
FLOOR_READ = "2026-12-03"
COMPONENT = re.compile(r"<(activity-alias|activity|service|receiver|provider)\b([^>]*?)(/?)>", re.S)
SENSITIVE = ("READ_SMS", "READ_CALL_LOG", "MANAGE_EXTERNAL_STORAGE", "REQUEST_INSTALL_PACKAGES",
             "QUERY_ALL_PACKAGES", "ACCESS_BACKGROUND_LOCATION")
TARGET = re.compile(r"""targetSdk(?:Version)?["']?\s*(?:[:=]\s*|\(\s*|\s+)["']?([$\w.{}-]+)""")
PLACEHOLDER = re.compile(r"(?i)^\W*(todo|tbd|fixme|placeholder|lorem ipsum.*|x{3,}|test|description|"
                         r"usage description)?\W*$")
CATEGORIES = [
    (r"UserDefaults|NSUserDefaults", "NSPrivacyAccessedAPICategoryUserDefaults"),
    (r"[cC]reationDate|[mM]odificationDate|getattrlist|(?<![\w])[fl]?stat(?:at)?\s*\(|NSFile(?:Creation|Modification)Date"
     r"|NSURL(?:ContentModification|Creation)DateKey", "NSPrivacyAccessedAPICategoryFileTimestamp"),
    (r"systemUptime|mach_absolute_time", "NSPrivacyAccessedAPICategorySystemBootTime"),
    (r"[vV]olume(?:AvailableCapacity|TotalCapacity)|systemFreeSize|systemSize|NSFileSystem(?:Free)?Size"
     r"|(?<![\w])f?statv?fs\s*\(", "NSPrivacyAccessedAPICategoryDiskSpace"),
    (r"activeInputModes", "NSPrivacyAccessedAPICategoryActiveKeyboards"),
]
# The API names of store.md's IOS-002 table and their Objective-C spellings, as a string literal of iOS code may hold
# them (a key, a selector, NSClassFromString, dlsym): name -> categories.
_FT, _DS = "NSPrivacyAccessedAPICategoryFileTimestamp", "NSPrivacyAccessedAPICategoryDiskSpace"
API_NAMES = dict(
    [(n, ("NSPrivacyAccessedAPICategoryUserDefaults",)) for n in ("UserDefaults", "NSUserDefaults")] +
    [(n, (_FT,)) for n in ("creationDate", "modificationDate", "fileModificationDate", "contentModificationDateKey",
                           "creationDateKey", "getattrlistbulk", "stat", "fstat", "fstatat", "lstat",
                           "NSFileCreationDate", "NSFileModificationDate", "NSURLContentModificationDateKey",
                           "NSURLCreationDateKey")] +
    [(n, (_FT, _DS)) for n in ("getattrlist", "fgetattrlist", "getattrlistat")] +
    [(n, ("NSPrivacyAccessedAPICategorySystemBootTime",)) for n in ("systemUptime", "mach_absolute_time")] +
    [(n, (_DS,)) for n in ("volumeAvailableCapacityKey", "volumeAvailableCapacityForImportantUsageKey",
                           "volumeAvailableCapacityForOpportunisticUsageKey", "volumeTotalCapacityKey", "systemFreeSize",
                           "systemSize", "statfs", "statvfs", "fstatfs", "fstatvfs", "NSFileSystemFreeSize",
                           "NSFileSystemSize", "NSURLVolumeAvailableCapacityKey",
                           "NSURLVolumeAvailableCapacityForImportantUsageKey",
                           "NSURLVolumeAvailableCapacityForOpportunisticUsageKey", "NSURLVolumeTotalCapacityKey")] +
    [("activeInputModes", ("NSPrivacyAccessedAPICategoryActiveKeyboards",))])
ANDROID_NS = "http://schemas.android.com/apk/res/android"
# Not the app target's: third-party, built or test directories (a privacy manifest there is not the app's own).
NOT_APP_DIR = re.compile(r"(^|/)(Pods|Carthage|SourcePackages|\.build|vendor|third[_-]?party|node_modules|DerivedData|build"
                         r"|[^/]*(Tests|UITests|Specs?))/|\.(framework|xcframework|bundle|appex)/", re.I)
IOS_CODE = re.compile(r"\.(swift|m|mm|h|c|cpp)$|/(ios|apple|macos|darwin)\w*Main/.*\.kt$", re.I)


class Bad(ValueError):
    pass


def git(repo, *args):
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True)
    if p.returncode != 0:
        raise Bad("git %s: %s" % (" ".join(args), p.stderr.decode("utf-8", "replace").strip()))
    return p.stdout.decode("utf-8", "surrogateescape")


def code_text(path, text):
    """`text` with its comments and string literals blanked: static_check.code_only line by line, which also
    tells whether a line leaves a /* … */ comment open (that comment then runs on). Lines and columns are kept.
    Cross pass (round 9): static_check.code_lines when it is there, which also carries a Swift triple-quoted string
    over its lines (its lines are string, never code: no IOS-002 critical from them; string_literals still reads
    them for an API name, as `unresolved`)."""
    if hasattr(static_check, "code_lines"):
        return static_check.code_lines(path, text)
    out, open_block = [], False
    for line in text.split("\n"):
        head = ""
        if open_block:
            end = line.find("*/")
            if end < 0:
                out.append(" " * len(line))
                continue
            head, line = " " * (end + 2), line[end + 2:]
        # an unclosed /* blanks to the end and stops at an appended */, which X then survives; a // or an open
        # string blanks X too, and plain code keeps the appended */ itself
        probe = static_check.code_only(path, line + "*/X")
        open_block = probe.endswith("X") and not probe[len(line):len(line) + 2].strip()
        out.append(head + static_check.code_only(path, line))
    return "\n".join(out)


def blank_xml_comments(text):
    """`text` with every <!-- … --> blanked (newlines kept), for the pattern fallbacks and line lookups."""
    return re.sub(r"<!--.*?(?:-->|$)", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)


class XmlNode(object):
    __slots__ = ("tag", "attrs", "line", "start", "children")

    def __init__(self, tag, attrs, line, start):
        self.tag, self.attrs, self.line, self.start, self.children = tag, attrs, line, start, []

    def iter(self):
        yield self
        for c in self.children:
            for n in c.iter():
                yield n


def parse_xml(text):
    """The element tree of an XML text, each element with its tag (prefix dropped), its attributes by qualified name
    (`android:exported`) and its line and byte offset; comments and processing instructions are not elements.
    Raises ValueError when the text is not well-formed or declares an entity (a DTD entity is refused, never
    expanded). Prefixes are not resolved here: android_prefixes() reads the xmlns declarations."""
    data = text.encode("utf-8")
    p = expat.ParserCreate("utf-8")
    p.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    stack, roots = [], []

    def start(name, attrs):
        node = XmlNode(name.rpartition(":")[2], dict(attrs), p.CurrentLineNumber, p.CurrentByteIndex)
        (stack[-1].children if stack else roots).append(node)
        stack.append(node)

    def end(name):
        stack.pop()

    def entity(*args):
        raise ValueError("it declares an entity")

    p.StartElementHandler, p.EndElementHandler, p.EntityDeclHandler = start, end, entity
    try:
        p.Parse(data, True)
    except expat.ExpatError as e:
        raise ValueError(str(e))
    if len(roots) != 1:
        raise ValueError("no root element")
    return roots[0], data


def android_prefixes(nodes):
    """The prefixes bound to the Android namespace anywhere in the document (`xmlns:a="…/apk/res/android"`); a
    manifest that binds none is read with the conventional `android`."""
    found = {k.split(":", 1)[1] for n in nodes for k, v in n.attrs.items() if k.startswith("xmlns:") and v == ANDROID_NS}
    return found or {"android"}


def attr_line(data, node, local):
    """The line of attribute <prefix>:<local> inside node's start tag (the tag's own line when not found)."""
    tag = data[node.start:data.find(b">", node.start) + 1 or len(data)]
    m = re.search(rb"(?:[\w.-]+:)?" + re.escape(local.encode()) + rb"\s*=", tag)
    return node.line + (tag[:m.start()].count(b"\n") if m else 0)


def tracked(repo):
    return [f for f in git(repo, "ls-files", "-z").split("\0") if f]


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def mobile_kind(repo, files=None):
    """"flutter" | "expo" | "kmp" | "android" | "ios" for a checkout holding a mobile app, else None.

    Reads only tracked files (git ls-files of <repo>); raises Bad (a ValueError) when <repo> is not a checkout."""
    files = tracked(repo) if files is None else files
    base = os.path.basename

    def text(p):
        with open(os.path.join(repo, p), encoding="utf-8", errors="replace") as f:
            return f.read()

    if any(base(f) == "pubspec.yaml" and re.search(r"(?m)^\s*(sdk:\s*flutter|flutter:)", text(f)) for f in files):
        return "flutter"
    packages = {os.path.dirname(f): read_json(os.path.join(repo, f)) or {} for f in files if base(f) == "package.json"}

    def on_expo(d):
        while True:
            pkg = packages.get(d, {})
            if any(isinstance(pkg.get(k), dict) and "expo" in pkg[k] for k in ("dependencies", "devDependencies")):
                return True
            if not d:
                return False
            d = os.path.dirname(d)

    for f in files:
        if base(f) == "app.json" and "expo" in (read_json(os.path.join(repo, f)) or {}) \
                or re.fullmatch(r"app\.(json|config\.(js|ts|mjs|cjs|json))", base(f)) and on_expo(os.path.dirname(f)):
            return "expo"
    if any(re.search(r"(^|/)src/(ios|apple)\w*Main/", f) for f in files):
        return "kmp"
    if any(base(f) == "AndroidManifest.xml" for f in files):
        return "android"
    if any(base(f) == "Info.plist" or ".xcodeproj/" in f for f in files):
        return "ios"
    return None


def closed_asks(journal):
    """The journal's needs_human lines in order, as [text, closed by an `unblocked: N<k> — …` line]."""
    asked = []
    with open(journal, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"^(?:\S+\s+)?(needs_human|unblocked):\s*(.*?)\s*$", line)
            if m and m.group(1) == "needs_human":
                asked.append([m.group(2), False])
            elif m:
                ids = re.match(r"^(N\d+(?:\s*,\s*N\d+)*)\s+[—–-]+\s+\S", m.group(2))
                for k in re.findall(r"N(\d+)", ids.group(1)) if ids else []:
                    if 1 <= int(k) <= len(asked):
                        asked[int(k) - 1][1] = True
    return asked


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def floor_of(repo):
    """The key of the main checkout's .aas/config: a task worktree has no .aas/ of its own."""
    common = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    path = os.path.join(os.path.dirname(os.path.normpath(common)), ".aas", "config")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            vals = re.findall(r"(?m)^\s*android_target_sdk_floor\s*:\s*(.*?)\s*$", f.read())
        if len(vals) > 1:
            raise Bad(".aas/config sets android_target_sdk_floor twice")
        if vals:
            if not re.fullmatch(r"\d{2}", vals[0]):
                raise Bad("android_target_sdk_floor must be a number: " + vals[0])
            return int(vals[0]), ".aas/config"
    return DEFAULT_FLOOR, "default of store_check.py, as read " + FLOOR_READ


def added_lines(repo, base):
    """{path: the line numbers `git diff <base> HEAD` adds}, read by static_check.added_lines (core.quotePath=false,
    file headers told apart from hunk lines)."""
    git(repo, "rev-parse", "--verify", "--quiet", base + "^{commit}")
    static_check.REPO = repo
    added = {}
    try:
        for path, ln, _ in static_check.added_lines(base, "HEAD"):
            added.setdefault(path, set()).add(ln)
    except subprocess.CalledProcessError as e:
        raise Bad("git diff %s HEAD: %s" % (base, (e.stderr or b"").decode("utf-8", "replace").strip()))
    return added


def manifest_rules(path, text, add):
    """The AND-* rules on one AndroidManifest.xml, parsed (comments ignored). A manifest that is not well-formed is
    AND-000 unresolved and is read by the patterns below instead, its comments blanked first: never less than that."""
    try:
        root, data = parse_xml(text)
    except ValueError as e:
        add("AND-000", "unresolved", path, 1, "not well-formed XML (%s): read by pattern, comments left out" % e)
        return manifest_patterns(path, blank_xml_comments(text), add)
    in_debug = "/src/debug/" in "/" + path
    nodes = list(root.iter())
    prefixes = sorted(android_prefixes(nodes))

    def val(n, k):
        for pre in prefixes:
            if pre + ":" + k in n.attrs:
                return n.attrs[pre + ":" + k]
        return None

    for n in nodes:
        v = val(n, "debuggable")
        if v is not None and not in_debug:
            if v.strip().lower() == "true":
                add("AND-001", "critical", path, attr_line(data, n, "debuggable"), 'android:debuggable="true"')
            elif re.match(r"\s*[@$]", v):
                add("AND-001", "unresolved", path, attr_line(data, n, "debuggable"), "android:debuggable = " + v.strip())
        if n.tag in ("activity-alias", "activity", "service", "receiver", "provider") and val(n, "exported") is None \
                and any(c.tag == "intent-filter" for c in n.iter()):
            add("AND-002", "critical", path, n.line, "<%s %s> with an intent-filter, no android:exported"
                % (n.tag, val(n, "name") or "?"))
    secure = any(val(n, "networkSecurityConfig") is not None for n in nodes)
    for n in nodes:
        if (val(n, "usesCleartextTraffic") or "").strip().lower() == "true" and not secure:
            add("AND-101", "warn", path, attr_line(data, n, "usesCleartextTraffic"), 'android:usesCleartextTraffic="true"')
        perm = re.fullmatch(r"android\.permission\.(%s)" % "|".join(SENSITIVE), (val(n, "name") or "").strip())
        if perm:
            add("AND-102", "warn", path, attr_line(data, n, "name"), perm.group(1))
        if (val(n, "allowBackup") or "").strip().lower() == "true":
            add("AND-103", "warn", path, attr_line(data, n, "allowBackup"), 'android:allowBackup="true"')


def manifest_patterns(path, text, add):
    """The pattern reading of a manifest that does not parse (its comments already blanked)."""
    in_debug = "/src/debug/" in "/" + path
    for m in re.finditer(r'android:debuggable\s*=\s*"true"', text):
        if not in_debug:
            add("AND-001", "critical", path, line_of(text, m.start()), m.group(0))
    for m in COMPONENT.finditer(text):
        attrs, closed = m.group(2), m.group(3)
        if closed or "android:exported" in attrs:
            continue
        end = text.find("</%s>" % m.group(1), m.end())
        body = text[m.end():end if end >= 0 else len(text)]
        if "<intent-filter" in body:
            name = re.search(r'android:name\s*=\s*"([^"]*)"', attrs)
            add("AND-002", "critical", path, line_of(text, m.start()), "<%s %s> with an intent-filter, no android:exported"
                % (m.group(1), name.group(1) if name else "?"))
    for m in re.finditer(r'android:usesCleartextTraffic\s*=\s*"true"', text):
        if "android:networkSecurityConfig" not in text:
            add("AND-101", "warn", path, line_of(text, m.start()), m.group(0))
    for m in re.finditer(r'android:name\s*=\s*"android\.permission\.(%s)"' % "|".join(SENSITIVE), text):
        add("AND-102", "warn", path, line_of(text, m.start()), m.group(1))
    for m in re.finditer(r'android:allowBackup\s*=\s*"true"', text):
        add("AND-103", "warn", path, line_of(text, m.start()), m.group(0))


def load_plist(raw):
    """A plist file's top-level dict, XML or binary (plistlib), or raises ValueError."""
    try:
        data = plistlib.loads(raw)
    except Exception as e:  # plistlib raises several kinds (InvalidFileException, ExpatError, ValueError…)
        raise ValueError(str(e) or e.__class__.__name__)
    if data is None:                  # an empty <plist/>: no key at all
        return {}
    if not isinstance(data, dict):
        raise ValueError("its top level is not a dictionary")
    return data


def plist_purposes(path, raw, add):
    """IOS-001 / IOS-102 on an Info.plist, parsed (XML comments ignored, binary read too). One that does not parse is
    IOS-000 unresolved and is read by pattern, comments left out."""
    text = blank_xml_comments(raw.decode("utf-8", "replace"))
    try:
        data = load_plist(raw)
    except ValueError as e:
        add("IOS-000", "unresolved", path, 1, "Info.plist does not parse (%s): read by pattern, comments left out" % e)
        for m in re.finditer(r"<key>\s*(NS\w+UsageDescription)\s*</key>\s*(?:<string>(.*?)</string>|<string\s*/>)",
                             text, re.S):
            purpose(path, line_of(text, m.start()), m.group(1), m.group(2) or "", add)
        return
    for key in sorted(k for k in data if isinstance(k, str) and re.fullmatch(r"NS\w+UsageDescription", k)):
        m = re.search(r"<key>\s*%s\s*</key>" % re.escape(key), text)
        ln = line_of(text, m.start()) if m else 1
        if isinstance(data[key], str):
            purpose(path, ln, key, data[key], add)
        else:
            add("IOS-001", "critical", path, ln, "%s is not a string" % key)


def declared_categories(raw):
    """The NSPrivacyAccessedAPIType values of a privacy manifest (plistlib), or None when it does not parse."""
    try:
        data = load_plist(raw)
    except ValueError:
        return None
    out = set()
    for entry in data.get("NSPrivacyAccessedAPITypes") or []:
        if isinstance(entry, dict) and isinstance(entry.get("NSPrivacyAccessedAPIType"), str):
            out.add(entry["NSPrivacyAccessedAPIType"].strip())
    return out


def is_app_plist(raw):
    """Whether an Info.plist is an application's: CFBundlePackageType `APPL`, or no literal package type (absent or
    a build variable such as $(PRODUCT_BUNDLE_PACKAGE_TYPE)) and no NSExtension / EXAppExtensionAttributes (an app
    extension, a widget). Another literal type (FMWK, XPC!, BNDL…) or a plist that does not parse is not (fail
    closed: its directory's privacy manifest is not counted for the app)."""
    try:
        data = load_plist(raw)
    except ValueError:
        return False
    kind = data.get("CFBundlePackageType")
    if isinstance(kind, str) and kind.strip() == "APPL":
        return True
    if isinstance(kind, str) and kind.strip() and "$" not in kind:
        return False
    return "NSExtension" not in data and "EXAppExtensionAttributes" not in data


def app_dirs(files, read, read_bytes=None):
    """(the app target directories, whether an Info.plist was found and judged not an app's). An app directory is
    the directory of a tracked Info.plist that is_app_plist() accepts, of each INFOPLIST_FILE of a project.pbxproj
    (relative to the project's directory) that is tracked and accepted, and the folder named after each .xcodeproj;
    none in NOT_APP_DIR (a .framework, .appex, vendored, built or test directory) or a test path."""
    tracked_set = set(files)
    dirs, refused = set(), False

    def judge(f):
        nonlocal refused
        if NOT_APP_DIR.search("/" + f) or is_test(f) or f not in tracked_set or read_bytes is None:
            refused = True
            return False
        ok = is_app_plist(read_bytes(f))
        refused = refused or not ok
        return ok

    for f in files:
        if NOT_APP_DIR.search("/" + f) or is_test(f):
            continue
        if os.path.basename(f) == "Info.plist" and judge(f):
            dirs.add(os.path.dirname(f))
        m = re.match(r"(.*?)([^/]+)\.xcodeproj/project\.pbxproj$", f)
        if m:
            proj = m.group(1).rstrip("/")
            dirs.add(os.path.join(proj, m.group(2)) if proj else m.group(2))
            for v in re.findall(r'INFOPLIST_FILE\s*=\s*"?([^";\n]+?)"?\s*;', read(f)):
                v = re.sub(r"^\$[({](SRCROOT|PROJECT_DIR)[)}]/", "", v.strip())
                if v and "$" not in v:
                    v = os.path.normpath(os.path.join(proj, v))
                    if judge(v):
                        d = os.path.dirname(v)
                        dirs.add("" if d in (".", "") else d)
    return dirs, refused


def owner_dir(path, dirs):
    """The innermost app directory holding <path>, or None."""
    d = os.path.dirname(path)
    held = [a for a in dirs if a == "" or d == a or d.startswith(a + "/")]
    return max(held, key=len) if held else None


def app_manifest(path, dirs, refused=False):
    """Whether a PrivacyInfo.xcprivacy is the app target's (see the docstring)."""
    if NOT_APP_DIR.search("/" + path) or is_test(path):
        return False
    if not dirs:
        return not refused
    return owner_dir(path, dirs) is not None


def string_literals(text):
    """(line, content) of each string literal of C-family code (C, Objective-C, Swift, Kotlin): "…", the triple-quoted
    form and Swift's raw #"…"#; comments and C character literals skipped."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if text[i] == "'":
            m = re.match(r"'(?:\\.[^'\n]{0,8}|[^\\'\n])'", text[i:i + 12])
            i += len(m.group(0)) if m else 1
            continue
        m = re.match(r'(#*)("""|")', text[i:i + 20])
        if not m:
            i += 1
            continue
        hashes, quote = m.group(1), m.group(2)
        start = i + len(m.group(0))
        if quote == '"' and not hashes:
            j = start
            while j < n and text[j] not in '"\n':
                j += 2 if text[j] == "\\" else 1
            out.append((line_of(text, i), text[start:j]))
            i = j + 1
            continue
        end = text.find(quote + hashes, start)
        end = n if end < 0 else end
        out.append((line_of(text, i), text[start:end]))
        i = end + len(quote) + len(hashes)
    return out


def purpose(code_path, ln, key, value, add):
    v = value.strip()
    if re.search(r"\$\(|\$\{", v):
        add("IOS-001", "unresolved", code_path, ln, "%s = %s" % (key, v))
    elif PLACEHOLDER.fullmatch(v):
        add("IOS-001", "critical", code_path, ln, "%s = %r" % (key, v))
    elif len(v) < 10:
        add("IOS-102", "warn", code_path, ln, "%s = %r" % (key, v))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=".")
    ap.add_argument("--scoped-base")
    ap.add_argument("--merged-manifest", action="append", default=[])
    ap.add_argument("--set-aside", action="append", default=[])
    ap.add_argument("--journal")
    try:
        a = ap.parse_args()
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        return run(a)
    except (Bad, OSError) as e:
        print("store_check: error: %s" % e, file=sys.stderr)
        return 2


def run(a):
    repo = os.path.realpath(a.repo)
    top = git(repo, "rev-parse", "--show-toplevel").strip()
    if os.path.realpath(top) != repo:
        raise Bad("--repo must be the top of a checkout: " + top)
    aside = {}
    if a.set_aside and not a.journal:
        raise Bad("--set-aside needs --journal (the human's closed needs_human line)")
    asked = closed_asks(a.journal) if a.set_aside else []
    for s in a.set_aside:
        m = re.fullmatch(r"(.+):(\d+)=N(\d+)", s)
        if not m:
            raise Bad("--set-aside wants <path>:<line>=N<k>: " + s)
        k = int(m.group(3))
        ask = asked[k - 1] if 1 <= k <= len(asked) else None
        if not ask or not ask[1] or not re.match(r"set aside IOS-002 at %s:%s\b" % (re.escape(m.group(1)), m.group(2)),
                                                ask[0], re.I):
            raise Bad("--set-aside %s: N%d is not a closed `needs_human: set aside IOS-002 at %s:%s — …` line"
                      % (s, k, m.group(1), m.group(2)))
        aside[(m.group(1), int(m.group(2)))] = "N%d" % k
    files = tracked(repo)
    base = os.path.basename
    android = [f for f in files if base(f) == "AndroidManifest.xml"]
    plists = [f for f in files if base(f) == "Info.plist"]
    ios_project = bool(plists) or any(".xcodeproj/" in f for f in files) or any(re.search(r"/(ios|apple)\w*Main/", f)
                                                                                for f in files)
    if not (mobile_kind(repo, files) or a.merged_manifest):
        print("store: not applicable")
        return 0
    floor, source = floor_of(repo)
    print("floor: targetSdk %d (%s)" % (floor, source))
    scoped = added_lines(repo, a.scoped_base) if a.scoped_base else None
    found = []

    def add(code, kind, path, ln, what):
        found.append([code, kind, path, ln, what, ""])

    def read(path):
        with open(os.path.join(repo, path), encoding="utf-8", errors="replace") as f:
            return f.read()

    def read_bytes(path):
        with open(os.path.join(repo, path), "rb") as f:
            return f.read()

    for p in android:
        manifest_rules(p, read(p), add)
    if a.merged_manifest:
        return merged_only(a, found, scoped, add)
    for p in files:
        if re.search(r"\.gradle(\.kts)?$|(^|/)gradle\.properties$|libs\.versions\.toml$|(^|/)app\.json$"
                     r"|(^|/)app\.config\.(js|ts|mjs|cjs|json)$", p):
            text = read(p)
            for m in TARGET.finditer(text):
                v = m.group(1).strip("\"'")
                ln = line_of(text, m.start())
                if v.isdigit():
                    if int(v) < floor:
                        add("AND-003", "critical", p, ln, "targetSdk %s < %d" % (v, floor))
                else:
                    add("AND-003", "unresolved", p, ln, "targetSdk = " + v)
    for p in plists:
        plist_purposes(p, read_bytes(p), add)
    for p in files:
        # Xcode's generated Info.plist (GENERATE_INFOPLIST_FILE): the build setting INFOPLIST_KEY_<key> holds the
        # string, in project.pbxproj (`= "…";` or a bare word up to `;`) or in an .xcconfig (to the end of the line)
        if p.endswith(".pbxproj"):
            rx = r'INFOPLIST_KEY_(NS\w+UsageDescription)\s*=\s*("(?:[^"\\]|\\.)*"|[^;\n]*);'
        elif p.endswith(".xcconfig"):
            rx = r'(?m)^\s*INFOPLIST_KEY_(NS\w+UsageDescription)(?:\[[^\]]*\])*\s*=[ \t]*(.*?)[ \t]*(?://.*)?$'
        else:
            continue
        text = read(p)
        for m in re.finditer(rx, text):
            v = m.group(2).strip()
            if len(v) >= 2 and v[0] == v[-1] == '"':
                v = v[1:-1]
            purpose(p, line_of(text, m.start()), m.group(1), v, add)
    for p in files:
        if p.endswith(".strings") or base(p) in ("app.json", "app.config.json"):
            text = read(p)
            for m in re.finditer(r'"?(NS\w+UsageDescription)"?\s*[=:]\s*"((?:[^"\\]|\\.)*)"', text):
                purpose(p, line_of(text, m.start()), m.group(1), m.group(2), add)
        elif re.fullmatch(r"app\.config\.(js|ts|mjs|cjs)", base(p)):
            # Expo's dynamic config: a quoted literal is judged; anything else (a variable, a call) is unresolved
            text = read(p)
            for m in re.finditer(r"""["']?(NS\w+UsageDescription)["']?\s*:\s*(?:(["'`])((?:(?!\2)[^\\]|\\.)*)\2|([^,}\n]*))""",
                                 text):
                value = m.group(3) if m.group(2) else "${%s}" % m.group(4).strip()
                purpose(p, line_of(text, m.start()), m.group(1), value, add)
    if ios_project:
        dirs, refused = app_dirs(files, read, read_bytes)
        every = [p for p in files if base(p) == "PrivacyInfo.xcprivacy"]
        manifests = [p for p in every if app_manifest(p, dirs, refused)]
        for p in every:
            if p not in manifests:
                print("privacy manifest not the app target's, not counted: %s" % p)
        declared_in = {}
        for p in manifests:
            cats = declared_categories(read_bytes(p))
            if cats is None:
                add("IOS-000", "unresolved", p, 1, "PrivacyInfo.xcprivacy does not parse: its categories read by "
                    "pattern, comments left out")
                cats = set(re.findall(r"NSPrivacyAccessedAPICategory\w+", blank_xml_comments(read(p))))
            declared_in[p] = cats

        def covering(p):
            """The manifests that count for code at <p>: those of its own app directory (the innermost one holding
            it), so another target's manifest never covers it; code outside every app directory: every one."""
            own = owner_dir(p, dirs) if dirs else None
            if own is None:
                return manifests
            return [m for m in manifests if owner_dir(m, dirs) == own]

        def hit(p, ln, what, cats, string):
            mine = covering(p)
            declared = set().union(*(declared_in[m] for m in mine)) if mine else set()
            if (p, ln) in aside:
                print("IOS-002 set-aside %s:%d (%s)" % (p, ln, aside.pop((p, ln))))
            elif not mine:
                add("IOS-002", "unresolved" if string else "critical", p, ln, "%s (%s)" % (what, ", ".join(cats)))
            elif not set(cats) & declared:
                add("IOS-002" if string else "IOS-101", "unresolved" if string else "warn", p, ln,
                    "%s (%s)" % (what, ", ".join(cats)))

        for p in files:
            if not IOS_CODE.search("/" + p) or is_test(p):
                continue
            raw = read(p)
            text = code_text(p, raw)
            for rx, cat in CATEGORIES:
                for m in re.finditer(rx, text):
                    hit(p, line_of(text, m.start()), m.group(0).strip(), (cat,), False)
            # a required-reason API named only in a string (a key, a selector, a class or symbol looked up at run
            # time): unresolved, never silently unseen; the STORE-IOS-002 review item judges it
            for ln, value in string_literals(raw):
                if value.strip() in API_NAMES:
                    hit(p, ln, '"%s" in a string' % value.strip(), API_NAMES[value.strip()], True)
    if aside:
        raise Bad("--set-aside names no IOS-002 candidate: " + ", ".join("%s:%d" % k for k in aside))
    pre = 0
    for f in found:
        # a critical finding the diff does not add is labelled, never lowered: it blocks in both modes
        if f[1] == "critical" and scoped is not None and f[3] not in scoped.get(f[2], ()):
            f[5] = " [pre-existing]"
            pre += 1
    for f in found:
        print("%s %s %s:%d %s%s" % (f[0], f[1], f[2], f[3], f[4], f[5]))
    crit = sum(1 for f in found if f[1] == "critical")
    warn = sum(1 for f in found if f[1] == "warn")
    unres = sum(1 for f in found if f[1] == "unresolved")
    print("store: %d critical · %d warn%s · unresolved: %d" % (crit, warn, " (%d pre-existing)" % pre if pre else "",
                                                               unres))
    return 2 if crit else 0


def merged_only(a, tracked_found, scoped, add):
    """The --merged-manifest run: the merged manifests' findings only. The tracked manifests' findings (read
    above, never printed or counted here) decide only what is the same finding: labelled pre-existing with a
    pre-existing tracked one (still critical), or, a warn or unresolved one, not counted again."""
    pre_keys, seen = set(), {}      # the tracked critical findings the diff does not add
    for f in tracked_found:
        if f[1] == "critical" and scoped is not None and f[3] not in scoped.get(f[2], ()):
            pre_keys.add((f[0], f[4]))
        seen.setdefault((f[0], f[4]), f)
    del tracked_found[:]
    for p in a.merged_manifest:
        with open(p, encoding="utf-8", errors="replace") as f:
            manifest_rules(p, f.read(), add)
    found, pre, dup = tracked_found, 0, 0
    for f in found:
        key = (f[0], f[4])
        if f[1] == "critical" and key in pre_keys:
            f[5] = " [pre-existing: same as a tracked line]"
            pre += 1
        elif f[1] != "critical" and key in seen:
            f[5] = " [same as a tracked line %s:%d]" % (seen[key][2], seen[key][3])
            dup += 1
    for f in found:
        print("%s %s %s:%d %s%s" % (f[0], f[1], f[2], f[3], f[4], f[5]))
    counted = [f for f in found if not f[5].startswith(" [same as a tracked line ")]
    crit = sum(1 for f in counted if f[1] == "critical")
    warn = sum(1 for f in counted if f[1] == "warn")
    unres = sum(1 for f in counted if f[1] == "unresolved")
    print("store: %d critical · %d warn%s · unresolved: %d" % (crit, warn, " (%d pre-existing)" % pre if pre else "",
                                                               unres))
    return 2 if crit else 0


if __name__ == "__main__":
    sys.exit(main())
