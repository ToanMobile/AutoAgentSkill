#!/usr/bin/env python3
"""Gate step 3: static checks on the lines a branch adds.

Usage: static_check.py <base-sha> [<head>] [--json]

Reads `git diff -U0 <base> <head>` and reports rule hits on added lines only.
Prints `RULE severity path:line` per finding, then one summary line; the
matched text is never printed, so a secret does not end up in a log or receipt.

Rules: SEC-001 (critical) SEC-002 LAZY-001 (critical) ERR-001 (critical)
LOG-001 TEST-SKIP ALLOW-001.

SEC-001 is checked on every added line, lockfiles and build directories
included; the other rules skip those. A password inside a URL is not SEC-001
when the password part is entirely one placeholder (`${...}`, `$NAME`, `{...}`,
`{{...}}`, `%s`, `%(name)s`, `<...>`).

LOG-001 is reported as `info`, not `warn`, for `console.log(` and
`System.out.println(` when the base version of the same file already makes
that call: the line is printed as `LOG-001 info path:line base=<line>` and
costs nothing. A new file has no base version and gets no such exemption.

An ALLOW-001 line ends with `suppresses=<RULE>` when the marker validly turns
off a finding on its line, otherwise `suppresses=none`; mech_score.py reads it.

Suppression marker, on the line itself: `aaf:allow(<RULE>) <reason>`. It turns
off exactly that rule on exactly that line, and only when a reason follows it
inside the same comment. SEC-001 cannot be suppressed. Every added marker is
reported as ALLOW-001 and counted in `suppressions`, whether or not it
suppressed anything.

Exit codes: 0 no critical finding, 2 at least one critical finding,
1 usage or git error.
"""
import argparse
import json
import re
import subprocess
import sys

SKIP_DIRS = {"target", "build", "node_modules", "dist", ".gradle", "Pods"}
LOCKFILES = {
    "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "go.sum", "Package.resolved",
    "Cargo.lock", "Gemfile.lock", "poetry.lock", "composer.lock", "Podfile.lock",
}
DOC_EXT = (".md", ".markdown", ".rst", ".adoc")
# The one definition of "test file" of the gate. locked_files.py carries the same lines.
TEST_DIRS = {"tests", "test", "__tests__", "androidTest", "integrationTest", "spec", "e2e"}
TEST_DATA_DIRS = {"testdata", "fixtures", "golden", "snapshots"}
# A line that holds nothing but a comment starts with one of these.
COMMENT = re.compile(r"^(//|#(?!\[)|\*(?=\s|/|$)|/\*|--(?=\s|$)|<!--|;)")
MARKER = re.compile(r"aaf:allow\(([^)\n]*)(\)?)")
SUPPRESSIBLE = {"SEC-002", "LAZY-001", "ERR-001", "LOG-001", "TEST-SKIP"}

# The password part of a URL that is entirely one placeholder is not a secret.
# build_prompt.py carries the same two lines.
PLACEHOLDER = r"(?:\$\{[^}\s]*\}|\$[A-Za-z_][A-Za-z0-9_]*|\{\{[^}\s]*\}\}|\{[^{}\s]*\}|%s|%\([A-Za-z_][A-Za-z0-9_]*\)s|<[^<>\s]*>)"
URL_PASSWORD = r"[a-z][a-z0-9+.-]*://[^/\s:@]+:(?!" + PLACEHOLDER + r"@)[^/\s:@]{4,}@"

SEC_001 = [
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bgh[pousr]_[A-Za-z0-9]{36,}",
    r"\bgithub_pat_[A-Za-z0-9_]{22,}",
    r"\bsk-(ant-|proj-)?(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{20,}",
    r"\bglpat-[A-Za-z0-9_-]{20,}",
    URL_PASSWORD,
    r"\bxox[a-z]-[A-Za-z0-9-]{10,}",
    r"\bAIza[0-9A-Za-z_-]{35}\b",
    r"\b[sr]k_live_[0-9A-Za-z]{16,}",
    r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
    r"\"private_key_id\"\s*:\s*\"[0-9a-f]{20,}\"",
    r"\"type\"\s*:\s*\"service_account\"",
]
# A name that contains password/passwd/secret/token/api_key (snake, kebab or camel
# case, quoted or not) given a quoted string of 4 or more characters that holds
# at most one space: a sentence ("Forgot your password?") is UI copy, not a value.
SEC_002 = (
    r"(?i)(?:password|passwd|secret|token|api[_-]?key)[\w-]*[\"']?"
    r"\s*(?:=>|:|=)\s*(?:\"(?=[^\"]{4,}\")[^\"\s]+(?:\s[^\"\s]+)?\"|'(?=[^']{4,}')[^'\s]+(?:\s[^'\s]+)?')"
)
PLACEHOLDER_TEXT = [r"\.\.\.\s*existing code\s*\.\.\.", r"TODO" + r":\s*implement"]
PLACEHOLDER_CODE = [r"\btodo!\(", r"\bunimplemented!\(", r"\bNotImplementedError\b"]
PLACEHOLDER_TEST_OK = [r"pytest\.raises\(\s*NotImplementedError", r"assertRaises\("]
EMPTY_CATCH = [
    r"catch\s*(\([^)]*\))?\s*\{\s*\}",
    r"\bexcept\b[^:]*:\s*pass\b",
    r"\.catch\(\s*(\([^)]*\)|\w+)\s*=>\s*\{\s*\}\s*\)",
    r"if\s+err\s*!=\s*nil\s*\{\s*\}",
]
# An opener on one added line whose body is the next added line (comment and
# blank lines in between do not count as a body).
OPEN_BRACE = [
    r"catch\s*(\([^)]*\))?\s*\{\s*$",
    r"\.catch\(\s*(\([^)]*\)|\w+)\s*=>\s*\{\s*$",
    r"if\s+err\s*!=\s*nil\s*\{\s*$",
]
OPEN_EXCEPT = r"\bexcept\b[^:]*:\s*$"
LOGGING = [r"\bconsole\.log\(", r"\bSystem\.out\.println\(", r"\.printStackTrace\(", r"\bdbg!\("]
# Calls that can be a program's output channel: exempt when the base file already uses them.
OUTPUT_CHANNEL = LOGGING[:2]
TEST_SKIP = [
    r"#\[ignore", r"\b(xit|fit|xdescribe)\(", r"\.(skip|only|todo)\(", r"mark\.(skip|skipif|xfail)",
    r"@(Ignore|Disabled)\b", r"\bt\.Skip(f|Now)?\(", r"\[Ignore\b", r"\bSkip\s*=", r"\bXCTSkip\b",
]


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True).stdout.decode("utf-8", "replace")


def is_test(path):
    """A test file or test data: the same definition in static_check.py and locked_files.py."""
    parts = path.split("/")
    name = parts[-1]
    stem = name.rsplit(".", 1)[0]
    return (
        any(p in TEST_DIRS or p in TEST_DATA_DIRS for p in parts[:-1])
        or name.startswith("test_")
        or any(m in name for m in ("_test.", ".test.", ".spec."))
        or stem.endswith(("Test", "Tests", "Spec"))
    )


def is_lockfile(path):
    name = path.split("/")[-1]
    return name in LOCKFILES or name.endswith(".lock")


def in_skip_dir(path):
    return any(p in SKIP_DIRS for p in path.split("/")[:-1])


def unquote(value):
    """Undo git's C-style quoting of a path that holds a quote, a backslash or a control byte."""
    simple = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
    out, i = bytearray(), 0
    while i < len(value):
        ch = value[i]
        if ch == "\\" and i + 1 < len(value):
            nxt = value[i + 1]
            if nxt in simple:
                out.append(simple[nxt])
                i += 2
                continue
            octal = re.match(r"[0-7]{1,3}", value[i + 1:])
            if octal:
                out.append(int(octal.group(0), 8) & 0xFF)
                i += 1 + len(octal.group(0))
                continue
        out.extend(ch.encode("utf-8", "replace"))
        i += 1
    return out.decode("utf-8", "replace")


def header_path(raw):
    """The path on a `--- a/x` or `+++ b/x` header line; None for /dev/null."""
    value = raw[4:]
    if value.startswith('"') and value.rstrip().endswith('"') and len(value.rstrip()) >= 2:
        value = unquote(value.rstrip()[1:-1])
    elif value.endswith("\t"):
        value = value[:-1]  # git puts a tab after a path that holds a space
    if value == "/dev/null":
        return None
    return value[2:] if value[:2] in ("a/", "b/") else value


def added_lines(base, head):
    """Yield (path, line_number, text) for every added line.

    A `+++ ` line names a file only inside a file header, directly after the
    `--- ` line and before that file's first hunk. Inside a hunk every line
    that starts with `+` is content, whatever follows the `+`.
    """
    diff = git("-c", "core.quotePath=false", "diff", "-U0", "--no-color", "--no-ext-diff", "--no-textconv",
               "--src-prefix=a/", "--dst-prefix=b/", "-M", base, head, "--")
    path, old, line_no, in_header, after_minus = None, None, 0, False, False
    for raw in diff.split("\n"):
        if raw.startswith("diff --git "):
            path, old, in_header, after_minus = None, None, True, False
        elif in_header and raw.startswith("--- "):
            old, after_minus = header_path(raw), True
        elif in_header and after_minus and raw.startswith("+++ "):
            path, after_minus = header_path(raw), False
            if path:
                OLD_PATH[path] = old  # None for a new file
        elif raw.startswith("@@"):
            in_header, after_minus = False, False
            match = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", raw)
            line_no = int(match.group(1)) if match else 0
        elif in_header:
            after_minus = False  # index, mode, rename and `Binary files` lines
        elif raw.startswith("+") and path:
            yield path, line_no, raw[1:].rstrip("\r")
            line_no += 1


OLD_PATH = {}  # new path -> path on the base (None for a new file), filled by added_lines()


def base_output_line(base, path, pattern, cache):
    """Line number of the first non-comment use of `pattern` in the base version of `path`, or None."""
    old = OLD_PATH.get(path)
    if not old:
        return None
    if old not in cache:
        done = subprocess.run(["git", "show", f"{base}:{old}"], capture_output=True)
        cache[old] = done.stdout.decode("utf-8", "replace").split("\n") if done.returncode == 0 else []
    for number, line in enumerate(cache[old], 1):
        if re.search(pattern, line) and not is_comment(line):
            return number
    return None


def is_comment(text):
    """True when the line holds nothing but a comment."""
    rest = text.strip()
    while rest:
        if rest.startswith("*/"):
            rest = rest[2:].lstrip()
            continue
        closed = re.match(r"/\*.*?\*/\s*", rest) or re.match(r"<!--.*?-->\s*", rest)
        if not closed:
            break
        rest = rest[closed.end():]
    return not rest or bool(COMMENT.match(rest))


def suppressed_rules(text):
    """Rules a marker on this line turns off: a known rule name, then a reason in the same comment."""
    rules = set()
    for match in MARKER.finditer(text):
        if match.group(2) != ")" or match.group(1) not in SUPPRESSIBLE:
            continue
        reason = text[match.end():]
        for stop in ("aaf:allow(", "*/", "-->"):
            cut = reason.find(stop)
            if cut >= 0:
                reason = reason[:cut]
        if re.search(r"\w", reason):
            rules.add(match.group(1))
    return rules


def check(base, head):
    findings, suppressions = [], 0
    opener = {}  # path -> (line_no of the last line seen, text of the pending opener line)
    base_files = {}

    for path, line_no, text in added_lines(base, head):
        used = set()  # rules a marker on this line really turned off

        def report(rule, severity, allowed=frozenset(), **extra):
            if rule in allowed:
                used.add(rule)
            else:
                findings.append({"rule": rule, "severity": severity, "path": path, "line": line_no, **extra})

        secret = any(re.search(p, text) for p in SEC_001)
        if in_skip_dir(path) or is_lockfile(path):
            if secret:  # a secret is a secret wherever the file lives
                report("SEC-001", "critical")
            continue

        doc = path.lower().endswith(DOC_EXT)
        test = is_test(path)
        comment = is_comment(text)
        prose = doc or comment
        allowed = suppressed_rules(text)

        markers = len(MARKER.findall(text))
        suppressions += markers
        if secret:
            report("SEC-001", "critical")
        if re.search(SEC_002, text):
            report("SEC-002", "warn", allowed)
        if any(re.search(p, text, re.I) for p in PLACEHOLDER_TEXT):
            report("LAZY-001", "critical", allowed)
        elif not prose and any(re.search(p, text) for p in PLACEHOLDER_CODE):
            if not (test and any(re.search(p, text) for p in PLACEHOLDER_TEST_OK)):
                report("LAZY-001", "critical", allowed)

        last = opener.get(path)
        pending = last[1] if last and last[0] == line_no - 1 else None
        if doc:
            opener.pop(path, None)
        elif comment or not text.strip():
            if pending is not None:
                opener[path] = (line_no, pending)  # a comment or blank line is not a body
        else:
            bare = re.sub(r"/\*.*?\*/", "", text)  # a comment inside the braces is not a body
            stripped = re.sub(r"\s*(#|//).*$", "", bare)
            code = stripped.strip()
            hit = any(re.search(p, text) or re.search(p, bare) for p in EMPTY_CATCH)
            if not hit and pending is not None:
                hit = (re.search(OPEN_EXCEPT, pending) and code == "pass") or (
                    any(re.search(p, pending) for p in OPEN_BRACE) and code.startswith("}")
                )
            if hit:
                report("ERR-001", "critical", allowed)
            if not test and any(re.search(p, text) for p in LOGGING):
                base_line = None
                if not any(re.search(p, text) for p in LOGGING[2:]):
                    for pattern in OUTPUT_CHANNEL:
                        if re.search(pattern, text):
                            base_line = base_output_line(base, path, pattern, base_files)
                            if base_line is None:
                                break
                if base_line is not None:
                    findings.append({"rule": "LOG-001", "severity": "info", "path": path, "line": line_no,
                                     "base_line": base_line})
                else:
                    report("LOG-001", "warn", allowed)
            if re.search(OPEN_EXCEPT, stripped) or any(re.search(p, stripped) for p in OPEN_BRACE):
                opener[path] = (line_no, stripped)
            else:
                opener.pop(path, None)
        if (test or path.endswith(".rs")) and not doc and any(re.search(p, text) for p in TEST_SKIP):
            report("TEST-SKIP", "warn", allowed)
        # One ALLOW-001 per marker; each names the rule it really turned off, if any.
        turned_off = sorted(used)
        for i in range(markers):
            findings.append({"rule": "ALLOW-001", "severity": "warn", "path": path, "line": line_no,
                             "suppresses": turned_off[i] if i < len(turned_off) else "none"})
    return findings, suppressions


def main(argv):
    parser = argparse.ArgumentParser(prog="static_check.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base", help="the base sha (git merge-base origin/<base> HEAD)")
    parser.add_argument("head", nargs="?", default="HEAD")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 1
    try:
        for rev in (args.base, args.head):
            git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
        findings, suppressions = check(args.base, args.head)
    except subprocess.CalledProcessError as err:
        detail = err.stderr.decode("utf-8", "replace").strip() or "not a commit in this repository"
        print(f"git failed: {detail}", file=sys.stderr)
        return 1
    critical = sum(1 for f in findings if f["severity"] == "critical")
    warn = sum(1 for f in findings if f["severity"] == "warn")
    info = len(findings) - critical - warn
    if args.json:
        print(json.dumps({"critical": critical, "warn": warn, "info": info, "suppressions": suppressions,
                          "findings": findings}))
    else:
        for f in findings:
            tail = ""
            if "suppresses" in f:
                tail = f" suppresses={f['suppresses']}"
            elif "base_line" in f:
                tail = f" base={f['base_line']}"
            print(f"{f['rule']} {f['severity']} {f['path']}:{f['line']}{tail}")
        print(f"static checks: {critical} critical · {warn} warn · suppressions: {suppressions}")
    return 2 if critical else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
