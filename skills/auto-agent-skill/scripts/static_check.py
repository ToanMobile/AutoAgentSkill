#!/usr/bin/env python3
"""Gate step 3: static checks on the lines a branch adds.

Usage: static_check.py <base-sha> [<head>] [--repo DIR] [--production-path PATH]... [--json]

Reads `git diff -U0 <base> <head>` of the repository at --repo DIR (default:
the current directory; from $ROOT pass the task worktree, "$WT") and reports
rule hits on added lines only.
Prints `production paths: <paths|none>`, then `RULE severity path:line` per
finding, then one summary line; the matched text is never printed, so a
secret does not end up in a log or receipt.

Rules: SEC-001 (critical) SEC-002 (critical; warn in a test file)
LAZY-001 (critical) ERR-001 (critical) LOG-001 TEST-SKIP ALLOW-001.

--production-path PATH (repeatable; the plan's `production_paths`) marks a
file as production although the test-file rules (a `spec` directory, a
`*Spec` stem…) would read it as a test: LOG-001 and SEC-002 then treat it as
production, and TEST-SKIP and the LAZY-001 test exemption no longer apply.

SEC-001 is the credential list of _secrets.py, shared with build_prompt.py
and memory.py (private key, AWS, GitHub, GitLab, Slack, Google, Stripe and
`sk-` tokens, a JWT, a password inside a URL, a GCP service-account key,
`Bearer <token>`). It is checked on every added line, lockfiles and build
directories included; the other rules skip those. A password inside a URL is
not SEC-001 when the password part is entirely one placeholder (`${...}`,
`$NAME`, `{...}`, `{{...}}`, `%s`, `%(name)s`, `<...>`).

A test file is a file under a test directory (tests, test, __tests__,
androidTest, integrationTest, spec, e2e, .maestro) or a test-data directory
(testdata, fixtures, golden, snapshots), or one named test_*, *_test.*,
*.test.*, *.spec.*, or with a stem ending Test, Tests or Spec.
`.maestro/config.yaml` (or `.yml`) directly under `.maestro` is Maestro's
runner config and is not a test file; every other file under `.maestro` is.

SEC-002 is a name holding password, passwd, secret, token or api_key given a
quoted value of 4 or more characters with at most one space; in a config file
(.properties, .yaml, .yml, .toml, .ini, .cfg, .conf, .env*) an unquoted value
of 4 or more characters counts too (not true/false/yes/no/on/off/null/none/~).
It is critical on any added line outside a test file, docs and comments
included; in a test file it is a warn. Not SEC-002: a value that is entirely
one placeholder (the list above, or `${{ ... }}`); a name whose last word
marks a label, setting or location (label, hint, title, type, header, name,
field, url, uri, path, file, placeholder, prompt, text, message, msg, caption,
description, desc, env, var, regex, pattern, policy, enabled, required,
length, mode: `password_label`, `token_type`); and a name where the secret
word is only the start of tokenizer, tokenize(d), tokenization or secretary.

LOG-001 is reported as `info`, not `warn`, for `console.log(` and
`System.out.println(` when the base version of the same file already makes
that call: the line is printed as `LOG-001 info path:line base=<line>` and
costs nothing. A new file has no base version and gets no such exemption.

An ALLOW-001 line ends with `suppresses=<RULE>` when the marker validly turns
off a finding on its line, otherwise `suppresses=none`; mech_score.py reads it.

Suppression marker, on the line itself: `aaf:allow(<RULE>) <reason>`. It turns
off exactly that rule on exactly that line, and only when a reason follows it
inside the same comment. SEC-001, and SEC-002 outside test files, cannot be
suppressed. Every added marker is reported as ALLOW-001 and counted in
`suppressions`, whether or not it suppressed anything.

Exit codes: 0 no critical finding, 2 at least one critical finding,
1 usage or git error (a --production-path that is not a clean relative path
among them).
"""
import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _secrets import CREDENTIALS, PLACEHOLDER  # noqa: E402

SKIP_DIRS = {"target", "build", "node_modules", "dist", ".gradle", "Pods"}
LOCKFILES = {
    "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "go.sum", "Package.resolved",
    "Cargo.lock", "Gemfile.lock", "poetry.lock", "composer.lock", "Podfile.lock",
}
DOC_EXT = (".md", ".markdown", ".rst", ".adoc")
# The one definition of "test file" of the gate. locked_files.py carries the same lines.
TEST_DIRS = {"tests", "test", "__tests__", "androidTest", "integrationTest", "spec", "e2e", ".maestro"}
TEST_DATA_DIRS = {"testdata", "fixtures", "golden", "snapshots"}
MAESTRO_CONFIG = "config.y*ml"  # .maestro/config.yaml is runner config, never a flow
# A line that holds nothing but a comment starts with one of these.
COMMENT = re.compile(r"^(//|#(?!\[)|\*(?=\s|/|$)|/\*|--(?=\s|$)|<!--|;)")
MARKER = re.compile(r"aaf:allow\(([^)\n]*)(\)?)")
SUPPRESSIBLE = {"SEC-002", "LAZY-001", "ERR-001", "LOG-001", "TEST-SKIP"}

# SEC-001 is the shared credential list (_secrets.py), the same in build_prompt.py and memory.py.
SEC_001 = CREDENTIALS
# A name that contains password/passwd/secret/token/api_key (snake, kebab, dotted or camel
# case, quoted or not) given a quoted string of 4 or more characters that holds
# at most one space: a sentence ("Forgot your password?") is UI copy, not a value,
# and a value that is entirely one placeholder (`${DB_PASSWORD}`, `<token>`) is not one either.
SECRET_WORD = r"(?:password|passwd|secret|token|api[_-]?key)"
SEC_002 = re.compile(
    r"(?i)(?<![\w.-])(?P<key>[\w.-]*?" + SECRET_WORD + r"[\w.-]*)[\"']?"
    r"\s*(?:=>|:|=)\s*(?:\"(?=[^\"]{4,}\")(?P<dq>[^\"\s]+(?:\s[^\"\s]+)?)\"|'(?=[^']{4,}')(?P<sq>[^'\s]+(?:\s[^'\s]+)?)')"
)
# The same name given an unquoted value, in a config file (CONFIG_FILES): `password=...`, `password: ...`.
SEC_002_BARE = re.compile(
    r"(?i)^\s*(?:export\s+)?(?P<key>[\w.-]*?" + SECRET_WORD + r"[\w.-]*)[ \t]*[:=][ \t]*"
    r"(?P<val>[^\s'\"#;!&*|>\[{][^\n]*?)[ \t]*(?:[ \t][#;].*)?$"
)
CONFIG_FILES = (".properties", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".env")
BARE_NOT_VALUE = {"true", "false", "yes", "no", "on", "off", "null", "none", "nil", "~"}
SEC_002_PLACEHOLDER = re.compile(PLACEHOLDER + r"|\$\{\{.*\}\}")
# A name whose last word is one of these names a label, a setting or a location, not a secret
# (`password_label`, `passwordHint`, `token_type`, `api_key_header`, `SECRET_SCREEN_TITLE`).
NOT_SECRET_LAST = {"label", "labels", "hint", "title", "type", "header", "name", "field", "url", "uri", "path",
                   "file", "placeholder", "prompt", "text", "message", "msg", "caption", "description", "desc",
                   "env", "var", "regex", "pattern", "policy", "enabled", "required", "length", "mode"}
# Whole words that only start like a secret word.
NOT_SECRET_WORDS = {"tokenizer", "tokenizers", "tokenize", "tokenized", "tokenization", "secretary", "secretaries"}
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


REPO = "."  # the repository read, set by --repo


def git(*args):
    return subprocess.run(["git", "-C", REPO, *args], check=True, capture_output=True).stdout.decode("utf-8", "replace")


def is_test(path):
    """A test file or test data: the same definition in static_check.py and locked_files.py."""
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
        done = subprocess.run(["git", "-C", REPO, "show", f"{base}:{old}"], capture_output=True)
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


def secret_name(key):
    """False for a name that only labels or locates a secret, or only starts like a secret word."""
    words = [w.lower() for w in re.split(r"[_.\-\s]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", key)) if w]
    if not words or words[-1] in NOT_SECRET_LAST:
        return False
    return re.search(SECRET_WORD, "_".join(w for w in words if w not in NOT_SECRET_WORDS), re.I) is not None


def sec_002(path, text):
    """True when the line gives a secret-like name a value that is not a placeholder."""
    def value(v):
        return not SEC_002_PLACEHOLDER.fullmatch(v)
    if any(secret_name(m.group("key")) and value(m.group("dq") or m.group("sq")) for m in SEC_002.finditer(text)):
        return True
    name = path.rsplit("/", 1)[-1].lower()
    if name.endswith(CONFIG_FILES) or name.startswith(".env"):
        m = SEC_002_BARE.match(text)
        if m and secret_name(m.group("key")):
            v = m.group("val").rstrip(",")
            return len(v) >= 4 and v.lower() not in BARE_NOT_VALUE and value(v)
    return False


def check(base, head, production=frozenset()):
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
        test = is_test(path) and path not in production
        comment = is_comment(text)
        prose = doc or comment
        allowed = suppressed_rules(text)

        markers = len(MARKER.findall(text))
        suppressions += markers
        if secret:
            report("SEC-001", "critical")
        if sec_002(path, text):
            if test:
                report("SEC-002", "warn", allowed)
            else:
                report("SEC-002", "critical")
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
    parser.add_argument("--repo", default=".", metavar="DIR", help="the repository to read (default: here)")
    parser.add_argument("--production-path", action="append", default=[], metavar="PATH",
                        help="a changed file that is production although its name reads as a test (repeatable)")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_intermixed_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 1
    production = []
    for raw in args.production_path:
        path = raw.strip()
        while path.startswith("./"):
            path = path[2:]
        if not path or path.startswith("/") or ".." in path.split("/"):
            print(f"static_check.py: --production-path {raw!r} is not a clean relative path", file=sys.stderr)
            return 1
        if path not in production:
            production.append(path)
    global REPO
    REPO = args.repo
    if not os.path.isdir(REPO):
        print(f"static_check.py: --repo {REPO}: not a directory", file=sys.stderr)
        return 1
    try:
        for rev in (args.base, args.head):
            git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
        findings, suppressions = check(args.base, args.head, frozenset(production))
    except subprocess.CalledProcessError as err:
        detail = err.stderr.decode("utf-8", "replace").strip() or "not a commit in this repository"
        print(f"git failed: {detail}", file=sys.stderr)
        return 1
    critical = sum(1 for f in findings if f["severity"] == "critical")
    warn = sum(1 for f in findings if f["severity"] == "warn")
    info = len(findings) - critical - warn
    if args.json:
        print(json.dumps({"production_paths": production, "critical": critical, "warn": warn, "info": info,
                          "suppressions": suppressions, "findings": findings}))
    else:
        print(f"production paths: {', '.join(production) or 'none'}")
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
