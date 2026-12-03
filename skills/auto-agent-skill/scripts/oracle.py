#!/usr/bin/env python3
"""Gate step 8: the red -> green oracle, test by test.

Usage: oracle.py <base-sha> --spec ORACLE.json [--head HEAD] [--compile-red warn|block] [--no-rerun]

ORACLE.json, written from the approved plan:
  {"timeout": 600,
   "setup": "python3 -m venv .venv && .venv/bin/pip install -q -e .",
   "tests": [{"name": "test_rejects_expired",
              "test_path": "tests/test_auth.py",
              "cmd": ".venv/bin/pytest tests/test_auth.py::test_rejects_expired -v",
              "red_signal": "assert 401 == 200"}],
   "unchanged_guards": [{"path": "tests/test_legacy.py", "reason": "guard for AC-3",
                         "pinned_at": "<sha of the commit that added it>"}],
   "production_paths": ["src/model/PodSpec.java"]}

  timeout     seconds for each run of each command (default 600).
  setup       optional. A command run once in each of the two temporary
              worktrees before any test. A fresh worktree holds tracked files
              only: no node_modules, no virtualenv, no build cache. Every `cmd`
              must work in such a clean checkout, after `setup`. It installs
              only inside the worktree (.venv, node_modules, target), never
              into a global or user-wide environment.
  test_path   the file that holds the test, as in the plan. It must be a file
              this diff adds or modifies.
  unchanged_guards
              optional. Changed test files that are not red -> green tests:
              a guard test, a helper, test data. Each needs `path` and
              `reason`. With `pinned_at` (the commit that added a guard
              test) the file's content there must equal its content on HEAD.
  production_paths
              optional. Changed files the test-name rules would mistake for
              tests (`PodSpec.java`, `src/spec/parser.go`): they are treated
              as production and put back to base.
  name        the test's own name, exactly as the runner prints it
              (`test_rejects_expired`, `tests::adds`, `TestRejectsExpired`).
              It must appear, case-sensitively, in the output of the red run
              and of the green run. A runner that prints nothing per test by
              default needs a verbose flag in `cmd` (pytest `-v` or `-rA`,
              unittest `-v`, go test `-v`, jest `--verbose`).
  cmd         runs exactly one changed test.
  red_signal  a literal string the failing output must contain: the reason the
              plan says the test is red. Not a generic word such as FAILED.

Two temporary worktrees of HEAD are made once and reused for every test:
  reverted    every changed production file is put back to its base state
              (content, mode and symlink; added files removed; lockfiles go
              back too but do not count as a production change; test files
              stay as on HEAD; a modified Rust file gets the base content
              with its `#[cfg(test)] mod … { … }` blocks replaced by HEAD's:
              only whole, balanced test modules come from HEAD, and a
              `#[cfg(test)]` on anything else stays as on base);
  head        untouched.
Every test file this diff adds or modifies (and every Rust file whose inline
test module changed) must be the `test_path` of an entry or be listed in
`unchanged_guards`.
For each test the script:
  1. runs `cmd` on the reverted tree: it must FAIL, by name, for the stated reason;
  2. runs it there once more: a pass, or a failure without red_signal, means
     the test is flaky (skipped with --no-rerun);
  3. runs the same `cmd` on the head tree: it must PASS, by name, and must
     have executed at least one test.

Result line and exit code:
  oracle: red_green=proven                         0
  oracle: skipped (no production changes)          0  (and the spec lists no test)
  warning: oracle: compile_red; behavioral_red_unproven   0 (with --compile-red warn)
  BLOCKED: oracle: ...                             2  (vacuous test, no test changes,
                                                       tests listed but nothing put back to base,
                                                       test file not covered, guard changed after
                                                       it was pinned, red_reason_mismatch,
                                                       compile_red with block, changed test is flaky)
  UNVERIFIED: oracle: inconclusive (...)           3  (timeout or kill, 0 tests ran, setup failed,
                                                       name not found, not green on HEAD)
Usage error, bad spec, git error or interruption by a signal: 1 (the oracle
did not run). Temporary worktrees are removed on every exit, including
SIGTERM and SIGINT; leftovers of a run that was SIGKILLed are swept by the
next run.

Output is line-buffered: a line is printed before and after every setup and
test run, and one every 60 seconds while a command is still running, so a
watcher (`run_logged.py wait --idle`) sees that the oracle is alive.
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

DOC_EXT = (".md", ".markdown", ".rst", ".adoc")
NEUTRAL = {"LICENSE", "CHANGELOG", "CHANGELOG.md", ".gitignore"}
LOCK_NAMES = {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "go.sum", "Package.resolved"}
TEST_DIRS = {"tests", "test", "__tests__", "androidTest", "integrationTest", "spec", "e2e",
             "testdata", "fixtures", "golden", "snapshots"}
COMPILE_RED = [
    r"error\[E\d+", r"error TS\d+", r"cannot find symbol", r"could not compile", r"Compilation failed",
    r"SyntaxError", r"ImportError", r"ModuleNotFoundError", r"Cannot find module", r"undefined: \w+",
    r"unresolved (import|reference)", r"does not exist in the current context",
]
# Signs that the command executed nothing ...
NO_TESTS = [
    r"\b0 passed; 0 failed\b", r"\brunning 0 tests\b", r"\bno tests ran\b", r"\bNO TESTS RAN\b",
    r"No tests? found", r"No test files found", r"\bcollected 0 items\b", r"\b0 selected\b",
    r"\bRan 0 tests\b", r"no test files", r"\b0 tests? (executed|run)\b", r"\bExecuted 0 tests\b",
    r"testPathPattern.*0 matches", r"no tests to run", r"\b0 passing\b", r"\bTotal tests: 0\b",
    r"No test matches the given testcase filter", r"\b0 passed\b(?![;,] *[1-9]\d* failed)",
]
# ... unless the same output also shows that at least one test did execute
# (cargo and go print "0 tests" for every binary or package the filter missed).
SOME_TESTS = [
    r"\brunning [1-9]\d* tests?\b", r"\b[1-9]\d* (passed|failed|passing|failing)\b", r"\bRan [1-9]\d* tests?\b",
    r"\bExecuted [1-9]\d* tests?\b", r"(?m)^\s*--- (PASS|FAIL):", r"(?m)^FAIL\s+\S+",
    r"(?m)^ok\s+\S+\s+(\(cached\)|[\d.]+s)(\s+coverage:.*)?\s*$", r"\bTotal tests: [1-9]\d*\b",
    r"\b[1-9]\d* tests? (executed|run)\b",
]
GENERIC_SIGNALS = {"fail", "failed", "failure", "error", "errors", "panic", "panicked", "exception", "traceback",
                   "assert", "assertionerror", "assertion failed", "test failed", "not ok"}
SPEC_KEYS = {"timeout", "setup", "tests", "unchanged_guards", "production_paths"}
HEARTBEAT = 60  # seconds between "still running" lines


class Interrupted(BaseException):
    """Raised from the SIGTERM / SIGINT / SIGHUP handler so that `finally` blocks run."""

    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


class SpecError(Exception):
    pass


def on_signal(signum, _frame):
    raise Interrupted(signum)


def git(*args, cwd=None):
    return subprocess.run(["git", "--literal-pathspecs", *args], check=True, capture_output=True,
                          cwd=cwd).stdout.decode("utf-8", "replace")


def is_test(path):
    parts = path.split("/")
    name = parts[-1]
    stem = name.rsplit(".", 1)[0]
    return (any(p in TEST_DIRS for p in parts[:-1]) or name.startswith("test_")
            or any(m in name for m in ("_test.", ".test.", ".spec.")) or stem.endswith(("Test", "Tests", "Spec")))


def is_lock(path):
    name = path.split("/")[-1]
    return name in LOCK_NAMES or name.endswith(".lock")


def is_neutral(path):
    name = path.split("/")[-1]
    return name in NEUTRAL or path.lower().endswith(DOC_EXT)


def kill_group(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def say(text):
    print(text, flush=True)


def run(cmd, cwd, timeout, label):
    """Run a shell command in its own process group. Return (exit code or None on timeout, combined output).

    Prints a line when the command starts, one every HEARTBEAT seconds while it runs, and one when it ends.
    """
    say(f"  … {label}: started")
    started = time.monotonic()
    proc = subprocess.Popen(cmd, shell=True, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            start_new_session=True)
    try:
        while True:
            left = timeout - (time.monotonic() - started)
            if left <= 0:
                kill_group(proc)
                out, _ = proc.communicate()
                say(f"  … {label}: timed out after {int(timeout)}s")
                return None, out.decode("utf-8", "replace")
            try:
                out, _ = proc.communicate(timeout=min(HEARTBEAT, left))
                break
            except subprocess.TimeoutExpired:
                if timeout - (time.monotonic() - started) > 0:
                    say(f"  … {label}: still running ({int(time.monotonic() - started)}s)")
        kill_group(proc)  # nothing the command left behind keeps running
        say(f"  … {label}: ended (exit {proc.returncode}, {int(time.monotonic() - started)}s)")
        return proc.returncode, out.decode("utf-8", "replace")
    except BaseException:
        kill_group(proc)
        try:
            proc.wait(timeout=10)
        except Exception:
            pass
        raise


def killed(code):
    """True when the command was ended by a signal rather than by its own verdict."""
    return code is not None and (code < 0 or code in (137, 143))


def matches(patterns, text):
    return any(re.search(p, text) for p in patterns)


def ran_no_tests(text):
    return matches(NO_TESTS, text) and not matches(SOME_TESTS, text)


def tail(text, lines=12):
    return "\n".join("      | " + line for line in text.strip().splitlines()[-lines:])


def load_spec(path):
    try:
        spec = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise SpecError(f"cannot read the spec {path}: {err}")
    if not isinstance(spec, dict):
        raise SpecError("the spec must be a JSON object")
    unknown = sorted(set(spec) - SPEC_KEYS)
    if unknown:
        raise SpecError(f"unknown key(s) in the spec: {', '.join(unknown)} (allowed: {', '.join(sorted(SPEC_KEYS))})")
    timeout = spec.get("timeout", 600)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise SpecError("`timeout` must be a positive number of seconds")
    setup = spec.get("setup")
    if setup is not None and (not isinstance(setup, str) or not setup.strip()):
        raise SpecError("`setup` must be a non-empty command string when present")
    tests = spec.get("tests", [])
    if not isinstance(tests, list):
        raise SpecError("`tests` must be a list")
    for i, test in enumerate(tests, 1):
        if not isinstance(test, dict):
            raise SpecError(f"test {i} must be an object with name, test_path, cmd and red_signal")
        for key in ("name", "test_path", "cmd", "red_signal"):
            value = test.get(key)
            if not isinstance(value, str) or not value.strip():
                raise SpecError(f"test {i} has no `{key}` (a non-empty string is required)")
        test["test_path"] = norm_path(test["test_path"])
        if test["red_signal"].strip().lower().rstrip(":!.") in GENERIC_SIGNALS:
            raise SpecError(f"test {i} ({test['name']}): red_signal `{test['red_signal']}` is generic; "
                            "use the assertion message or the wrong value the plan predicts")
    guards = spec.get("unchanged_guards", [])
    if not isinstance(guards, list):
        raise SpecError("`unchanged_guards` must be a list")
    for i, guard in enumerate(guards, 1):
        if not isinstance(guard, dict) or set(guard) - {"path", "reason", "pinned_at"}:
            raise SpecError(f"unchanged_guards entry {i} must be an object with path, reason and optionally pinned_at")
        for key in ("path", "reason"):
            value = guard.get(key)
            if not isinstance(value, str) or not value.strip():
                raise SpecError(f"unchanged_guards entry {i} has no `{key}` (a non-empty string is required)")
        if "pinned_at" in guard and (not isinstance(guard["pinned_at"], str) or not guard["pinned_at"].strip()):
            raise SpecError(f"unchanged_guards entry {i}: `pinned_at` must be a commit when present")
        guard["path"] = norm_path(guard["path"])
    production = spec.get("production_paths", [])
    if not isinstance(production, list) or any(not isinstance(p, str) or not p.strip() for p in production):
        raise SpecError("`production_paths` must be a list of paths")
    return float(timeout), setup, tests, guards, {norm_path(p) for p in production}


def norm_path(path):
    path = path.strip()
    while path.startswith("./"):
        path = path[2:]
    return path


def sweep_stale(root):
    """Remove worktrees left by an earlier oracle run that was killed outright."""
    try:
        listing = git("worktree", "list", "--porcelain", cwd=root)
    except subprocess.CalledProcessError:
        return
    for line in listing.splitlines():
        if not line.startswith("worktree "):
            continue
        tree = line[len("worktree "):]
        work = os.path.dirname(tree)
        if not os.path.basename(work).startswith("aas-oracle."):
            continue
        try:
            pid = int(open(os.path.join(work, "pid"), encoding="utf-8").read().strip())
            os.kill(pid, 0)
            continue  # its owner is still running
        except PermissionError:
            continue
        except (OSError, ValueError):
            pass
        subprocess.run(["git", "worktree", "remove", "--force", tree], cwd=root, capture_output=True)
        shutil.rmtree(work, ignore_errors=True)
    subprocess.run(["git", "worktree", "prune"], cwd=root, capture_output=True)


RUST_CFG_TEST = re.compile(rb"#\[cfg\(test\)\]")
RUST_MOD_OPEN = re.compile(rb"(?:\s|//[^\n]*\n|#\[[^\]\n]*\])*(?:pub(?:\s*\([^)]*\))?\s+)?mod\s+\w+\s*\{")


def rust_block_end(text, i):
    """`i` is just past an opening `{`. Return the index just past its matching `}`, or None when it never closes.

    Braces inside comments, strings, raw strings and char literals do not count.
    """
    depth, n = 1, len(text)
    while i < n:
        c = text[i:i + 1]
        two = text[i:i + 2]
        if two == b"//":
            j = text.find(b"\n", i)
            i = n if j < 0 else j + 1
        elif two == b"/*":
            level, i = 1, i + 2
            while i < n and level:
                if text[i:i + 2] == b"/*":
                    level, i = level + 1, i + 2
                elif text[i:i + 2] == b"*/":
                    level, i = level - 1, i + 2
                else:
                    i += 1
            if level:
                return None
        elif c == b'"':
            i += 1
            while i < n and text[i:i + 1] != b'"':
                i += 2 if text[i:i + 1] == b"\\" else 1
            if i >= n:
                return None
            i += 1
        elif c == b"r" and re.match(rb"r#*\"", text[i:i + 300]) and not re.search(rb"\w$", text[max(0, i - 2):i].removesuffix(b"b")):
            hashes = re.match(rb"r(#*)\"", text[i:i + 300]).group(1)
            closing = b'"' + hashes
            j = text.find(closing, i + 2 + len(hashes))
            if j < 0:
                return None
            i = j + len(closing)
        elif c == b"'":
            literal = re.match(rb"'(?:\\(?:x[0-9A-Fa-f]{2}|u\{[0-9A-Fa-f_]{1,8}\}|.)|[^\\'\n][\x80-\xbf]*)'", text[i:i + 16])
            i += len(literal.group(0)) if literal else 1     # otherwise a lifetime: skip the quote alone
        elif c == b"{":
            depth, i = depth + 1, i + 1
        elif c == b"}":
            depth, i = depth - 1, i + 1
            if depth == 0:
                return i
        else:
            i += 1
    return None


def rust_test_mods(text):
    """Spans of every whole `#[cfg(test)] … mod name { … }` block, outermost only.

    A `#[cfg(test)]` on anything else (a `use`, a function, `mod tests;`) is not a block and is left alone.
    Return None when a test module's braces do not balance: the caller then keeps the base file whole.
    """
    spans, pos = [], 0
    for found in RUST_CFG_TEST.finditer(text):
        if found.start() < pos:
            continue  # inside a block already taken
        opener = RUST_MOD_OPEN.match(text, found.end())
        if not opener:
            continue
        end = rust_block_end(text, opener.end())
        if end is None:
            return None
        spans.append((found.start(), end))
        pos = end
    return spans


def rust_with_head_tests(base_text, head_text):
    """Base production code plus HEAD's inline test modules. Return (new text or None, test modules differ)."""
    base_spans, head_spans = rust_test_mods(base_text), rust_test_mods(head_text)
    if base_spans is None or head_spans is None:
        return None, False
    head_mods = [head_text[a:b] for a, b in head_spans]
    base_mods = [base_text[a:b] for a, b in base_spans]
    if not head_mods or head_mods == base_mods:
        return None, False
    kept, last = [], 0
    for a, b in base_spans:
        kept.append(base_text[last:a])
        last = b
    kept.append(base_text[last:])
    body = b"".join(kept).rstrip() + b"\n"
    return body + b"".join(b"\n" + mod + b"\n" for mod in head_mods), True


def revert_production(tree, base, head, root, production_paths):
    """Put changed production files (and lockfiles) back to base inside `tree`.

    Return (production paths reverted, lockfiles reverted, changed test files, every added or modified path).
    A changed test file is a test file the diff adds or modifies, or a modified Rust file whose inline
    `#[cfg(test)]` module differs from the base.
    """
    reverted, locks, changed_tests, touched = [], [], [], set()
    raw = git("diff", "--name-status", "--no-renames", "-z", base, head, cwd=root).split("\0")
    for i in range(0, len(raw) - 1, 2):
        status, path = raw[i][0], raw[i + 1]
        if status in "AM":
            touched.add(path)
        if is_test(path) and path not in production_paths:
            if status in "AM":
                changed_tests.append(path)
            continue
        lock = is_lock(path)
        if is_neutral(path) and not lock:
            continue
        target = os.path.join(tree, path)
        head_text = None
        if path.endswith(".rs") and status == "M" and not os.path.islink(target) and os.path.isfile(target):
            head_text = open(target, "rb").read()
        if status == "A":
            git("rm", "-q", "-f", "--ignore-unmatch", "--", path, cwd=tree)
            if os.path.lexists(target):
                os.remove(target)
        else:
            # Content, mode and symlink-ness all come back from the base.
            git("checkout", base, "--", path, cwd=tree)
        if head_text is not None and not os.path.islink(target) and os.path.isfile(target):
            base_text = open(target, "rb").read()
            if RUST_CFG_TEST.search(head_text) or RUST_CFG_TEST.search(base_text):
                merged, differ = rust_with_head_tests(base_text, head_text)
                if merged is not None:
                    # Only HEAD's whole test modules are laid over the base production code.
                    with open(target, "wb") as handle:
                        handle.write(merged)
                    if differ:
                        changed_tests.append(path)
                elif rust_test_mods(base_text) is None or rust_test_mods(head_text) is None:
                    say(f"oracle: {path}: an inline test module does not parse; the file stays whole as on base")
        (locks if lock else reverted).append(path)
    return reverted, locks, changed_tests, touched


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="oracle.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base", help="the base sha the diff is taken from")
    parser.add_argument("--spec", required=True, help="path of ORACLE.json")
    parser.add_argument("--head", default="HEAD", help="the commit under gate (default HEAD)")
    parser.add_argument("--compile-red", choices=("warn", "block"), default="warn",
                        help="what a test that does not compile against the base means (default warn)")
    parser.add_argument("--no-rerun", action="store_true", help="skip the second run on the reverted tree")
    return parser.parse_args(argv)


def blob(root, commit, path):
    """The blob hash of `path` at `commit`, or None when it is not there."""
    done = subprocess.run(["git", "--literal-pathspecs", "rev-parse", "--verify", "-q", f"{commit}:{path}"],
                          cwd=root, capture_output=True)
    return done.stdout.decode().strip() if done.returncode == 0 else None


def oracle(args, timeout, setup, tests, guards, production_paths, root, work):
    reverted_tree, head_tree = os.path.join(work, "reverted"), os.path.join(work, "head")
    base = git("rev-parse", "--verify", f"{args.base}^{{commit}}", cwd=root).strip()
    head = git("rev-parse", "--verify", f"{args.head}^{{commit}}", cwd=root).strip()

    git("worktree", "add", "--detach", reverted_tree, head, cwd=root)
    reverted, locks, changed_tests, touched = revert_production(reverted_tree, base, head, root, production_paths)
    stray = sorted(production_paths - touched)
    if stray:
        raise SpecError(f"production_paths names file(s) this diff does not add or modify: {', '.join(stray)}")
    stray = sorted({t["test_path"] for t in tests} - touched)
    if stray:
        raise SpecError(f"test_path names file(s) this diff does not add or modify: {', '.join(stray)}")
    for guard in guards:
        if blob(root, head, guard["path"]) is None:
            raise SpecError(f"unchanged_guards names a file that is not on HEAD: {guard['path']}")
    if not reverted and not locks:
        if tests:
            say("BLOCKED: oracle: tests listed but no production file was put back to base "
                "(a changed production file is being read as a test: list it in production_paths)")
            return 2
        say("oracle: skipped (no production changes)")
        return 0
    if not reverted and not tests:
        say("oracle: skipped (no production changes)")
        return 0
    if not changed_tests or not tests:
        say("BLOCKED: oracle: no test changes detected for production diff")
        return 2
    covered = {t["test_path"] for t in tests} | {g["path"] for g in guards}
    uncovered = [path for path in changed_tests if path not in covered]
    if uncovered:
        for path in uncovered:
            say(f"BLOCKED: oracle: test file not covered {path}")
        return 2
    for guard in guards:
        if "pinned_at" not in guard:
            continue
        pinned = blob(root, guard["pinned_at"].strip(), guard["path"])
        if pinned is None:
            raise SpecError(f"unchanged_guards: {guard['path']} does not exist at pinned_at {guard['pinned_at']}")
        if pinned != blob(root, head, guard["path"]):
            say(f"BLOCKED: oracle: guard test changed after it was pinned {guard['path']}")
            return 2
    git("worktree", "add", "--detach", head_tree, head, cwd=root)
    say(f"oracle: {len(reverted)} production file(s) put back to base: {', '.join(reverted[:5])}"
        + (f" (+ {len(locks)} lockfile(s))" if locks else ""))

    if setup:
        for label, tree in (("reverted", reverted_tree), ("HEAD", head_tree)):
            code, out = run(setup, tree, timeout, f"setup on the {label} tree")
            if code != 0:
                why = "timeout" if code is None else f"exit {code}"
                print(f"  setup on the {label} tree: {why}\n{tail(out)}")
                print(f"UNVERIFIED: oracle: inconclusive (setup failed on {label} tree: {why})")
                return 3

    compile_red = False
    for test in tests:
        name, cmd, red_signal = test["name"], test["cmd"], test["red_signal"]

        code, out = run(cmd, reverted_tree, timeout, f"{name}: run 1 on the reverted tree")
        if code is None:
            print(f"  {name}: timed out on the reverted tree\n{tail(out)}")
            print("UNVERIFIED: oracle: inconclusive (timeout on reverted tree)")
            return 3
        if killed(code):
            print(f"  {name}: killed by a signal on the reverted tree (exit {code})\n{tail(out)}")
            print("UNVERIFIED: oracle: inconclusive (killed by a signal on reverted tree)")
            return 3
        if ran_no_tests(out):
            print(f"  {name}: the command ran no test on the reverted tree (exit {code})\n{tail(out)}")
            print(f"UNVERIFIED: oracle: inconclusive (0 tests ran for {name})")
            return 3
        if code == 0:
            print(f"  {name}: still passes without the production change\n{tail(out)}")
            print(f"BLOCKED: oracle: vacuous test — {name} still passes after reverting production changes")
            return 2
        if matches(COMPILE_RED, out):
            compile_red = True
            print(f"  {name}: compile_red on the reverted tree (exit {code})")
        else:
            if red_signal not in out:
                print(f"  {name}: red (exit {code}) but the output lacks the planned red_signal\n{tail(out)}")
                print(f"BLOCKED: oracle: red_reason_mismatch — {name} fails for a reason the plan did not state")
                return 2
            if name not in out:
                print(f"  {name}: red (exit {code}) but the runner output does not name this test\n{tail(out)}")
                print(f"UNVERIFIED: oracle: inconclusive ({name} not found in the runner output)")
                return 3
            if not args.no_rerun:
                code2, out2 = run(cmd, reverted_tree, timeout, f"{name}: run 2 on the reverted tree")
                if code2 is None or killed(code2):
                    print(f"  {name}: the rerun on the reverted tree timed out or was killed\n{tail(out2)}")
                    print("UNVERIFIED: oracle: inconclusive (timeout on reverted tree)")
                    return 3
                if code2 == 0:
                    print(f"  {name}: red once, then passed on rerun")
                    print(f"BLOCKED: oracle: changed test is flaky — {name} failed on base once, then passed on rerun")
                    return 2
                if red_signal not in out2:
                    print(f"  {name}: red twice, but the rerun lacks the red_signal\n{tail(out2)}")
                    print(f"BLOCKED: oracle: changed test is flaky — {name} failed on base for a different reason on rerun")
                    return 2
            print(f"  {name}: red on reverted tree (exit {code}, red_signal found)")

        code3, out3 = run(cmd, head_tree, timeout, f"{name}: run on the HEAD tree")
        if code3 is None or killed(code3):
            why = "timeout" if code3 is None else f"killed by a signal, exit {code3}"
            print(f"  {name}: not green on HEAD ({why})\n{tail(out3)}")
            print(f"UNVERIFIED: oracle: inconclusive ({name} is not green on HEAD: {why})")
            return 3
        if ran_no_tests(out3):
            print(f"  {name}: the command ran no test on HEAD (exit {code3})\n{tail(out3)}")
            print(f"UNVERIFIED: oracle: inconclusive (0 tests ran for {name})")
            return 3
        if code3 != 0:
            print(f"  {name}: not green on HEAD (exit {code3})\n{tail(out3)}")
            print(f"UNVERIFIED: oracle: inconclusive ({name} is not green on HEAD: exit {code3})")
            return 3
        if name not in out3:
            print(f"  {name}: exit 0 on HEAD but the runner output does not name this test\n{tail(out3)}")
            print(f"UNVERIFIED: oracle: inconclusive ({name} not found in the runner output)")
            return 3
        print(f"  {name}: green on HEAD")

    if compile_red:
        if args.compile_red == "block":
            print("BLOCKED: oracle: compile_red — the changed tests do not build against the base")
            return 2
        print("warning: oracle: compile_red; behavioral_red_unproven")
        return 0
    print(f"oracle: red_green=proven ({len(tests)} test(s), each red without the change and green with it)")
    return 0


def main(argv):
    try:
        args = parse_args(argv)
    except SystemExit as stop:  # argparse: 0 after --help, 2 on a usage error
        return 0 if stop.code == 0 else 1
    try:
        sys.stdout.reconfigure(line_buffering=True)   # a log file must see each line as it is printed
    except (AttributeError, ValueError):
        pass
    try:
        timeout, setup, tests, guards, production_paths = load_spec(args.spec)
    except SpecError as err:
        print(f"oracle did not run: {err}", file=sys.stderr)
        return 1
    try:
        root = git("rev-parse", "--show-toplevel").strip()
    except (subprocess.CalledProcessError, OSError) as err:
        detail = err.stderr.decode("utf-8", "replace").strip() if isinstance(err, subprocess.CalledProcessError) else err
        print(f"oracle did not run: not inside a git repository ({detail})", file=sys.stderr)
        return 1

    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, on_signal)
    work = None
    try:
        sweep_stale(root)
        work = tempfile.mkdtemp(prefix="aas-oracle.")
        with open(os.path.join(work, "pid"), "w", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
        return oracle(args, timeout, setup, tests, guards, production_paths, root, work)
    except SpecError as err:
        print(f"oracle did not run: {err}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as err:
        detail = (err.stderr or b"").decode("utf-8", "replace").strip() or f"exit {err.returncode}"
        print(f"oracle did not run: git failed: {' '.join(str(a) for a in err.cmd[:4])}…: {detail}", file=sys.stderr)
        return 1
    except Interrupted as stop:
        print(f"oracle did not run: interrupted by signal {stop.signum}; temporary worktrees removed", file=sys.stderr)
        return 1
    finally:
        # Cleanup must not be cut short by a second signal.
        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(signum, signal.SIG_IGN)
        if work:
            for tree in (os.path.join(work, "reverted"), os.path.join(work, "head")):
                subprocess.run(["git", "worktree", "remove", "--force", tree], cwd=root, capture_output=True)
            shutil.rmtree(work, ignore_errors=True)
            subprocess.run(["git", "worktree", "prune"], cwd=root, capture_output=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
