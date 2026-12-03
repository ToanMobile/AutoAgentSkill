#!/usr/bin/env python3
"""Gate step 8: the red -> green oracle, test by test.

Usage: oracle.py <base-sha> --spec ORACLE.json [--head HEAD] [--compile-red warn|block] [--no-rerun]

ORACLE.json, written from the approved plan:
  {"timeout": 600,
   "setup": "npm ci --ignore-scripts",
   "tests": [{"name": "test_rejects_expired",
              "cmd": "pytest tests/test_auth.py::test_rejects_expired -v",
              "red_signal": "assert 401 == 200"}]}

  timeout     seconds for each run of each command (default 600).
  setup       optional. A command run once in each of the two temporary
              worktrees before any test. A fresh worktree holds tracked files
              only: no node_modules, no virtualenv, no build cache. Every `cmd`
              must work in such a clean checkout, after `setup`.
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
              stay as on HEAD; a Rust file that exists on base keeps HEAD's
              inline #[cfg(test)] module on top of the base production code);
  head        untouched.
For each test the script:
  1. runs `cmd` on the reverted tree: it must FAIL, by name, for the stated reason;
  2. runs it there once more: a pass, or a failure without red_signal, means
     the test is flaky (skipped with --no-rerun);
  3. runs the same `cmd` on the head tree: it must PASS, by name, and must
     have executed at least one test.

Result line and exit code:
  oracle: red_green=proven                         0
  oracle: skipped (no production changes)          0
  warning: oracle: compile_red; behavioral_red_unproven   0 (with --compile-red warn)
  BLOCKED: oracle: ...                             2  (vacuous test, no test changes,
                                                       red_reason_mismatch, compile_red with block,
                                                       changed test is flaky)
  UNVERIFIED: oracle: inconclusive (...)           3  (timeout or kill, 0 tests ran, setup failed,
                                                       name not found, not green on HEAD)
Usage error, bad spec, git error or interruption by a signal: 1 (the oracle
did not run). Temporary worktrees are removed on every exit, including
SIGTERM and SIGINT; leftovers of a run that was SIGKILLed are swept by the
next run.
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
SPEC_KEYS = {"timeout", "setup", "tests"}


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


def run(cmd, cwd, timeout):
    """Run a shell command in its own process group. Return (exit code or None on timeout, combined output)."""
    proc = subprocess.Popen(cmd, shell=True, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=timeout)
        kill_group(proc)  # nothing the command left behind keeps running
        return proc.returncode, out.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        kill_group(proc)
        out, _ = proc.communicate()
        return None, out.decode("utf-8", "replace")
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
        raise SpecError(f"unknown key(s) in the spec: {', '.join(unknown)} (allowed: timeout, setup, tests)")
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
            raise SpecError(f"test {i} must be an object with name, cmd and red_signal")
        for key in ("name", "cmd", "red_signal"):
            value = test.get(key)
            if not isinstance(value, str) or not value.strip():
                raise SpecError(f"test {i} has no `{key}` (a non-empty string is required)")
        if test["red_signal"].strip().lower().rstrip(":!.") in GENERIC_SIGNALS:
            raise SpecError(f"test {i} ({test['name']}): red_signal `{test['red_signal']}` is generic; "
                            "use the assertion message or the wrong value the plan predicts")
    return float(timeout), setup, tests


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


def revert_production(tree, base, head, root):
    """Put changed production files (and lockfiles) back to base inside `tree`.

    Return (production paths reverted, lockfiles reverted, has test changes).
    """
    reverted, locks, tests_changed = [], [], False
    raw = git("diff", "--name-status", "--no-renames", "-z", base, head, cwd=root).split("\0")
    for i in range(0, len(raw) - 1, 2):
        status, path = raw[i][0], raw[i + 1]
        if is_test(path):
            tests_changed = True
            continue
        lock = is_lock(path)
        if is_neutral(path) and not lock:
            continue
        target = os.path.join(tree, path)
        head_tests = None
        if path.endswith(".rs") and status == "M" and not os.path.islink(target) and os.path.isfile(target):
            head_text = open(target, "rb").read()
            head_cut = head_text.find(b"#[cfg(test)]")
            if head_cut >= 0:
                head_tests = head_text[head_cut:]
        if status == "A":
            git("rm", "-q", "-f", "--ignore-unmatch", "--", path, cwd=tree)
            if os.path.lexists(target):
                os.remove(target)
        else:
            # Content, mode and symlink-ness all come back from the base.
            git("checkout", base, "--", path, cwd=tree)
        if head_tests is not None and not os.path.islink(target) and os.path.isfile(target):
            # Keep HEAD's inline test module on top of the base production code.
            base_text = open(target, "rb").read()
            base_cut = base_text.find(b"#[cfg(test)]")
            base_tests = b"" if base_cut < 0 else base_text[base_cut:]
            if head_tests != base_tests:
                tests_changed = True
            with open(target, "wb") as handle:
                handle.write((base_text if base_cut < 0 else base_text[:base_cut]) + head_tests)
        (locks if lock else reverted).append(path)
    return reverted, locks, tests_changed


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


def oracle(args, timeout, setup, tests, root, work):
    reverted_tree, head_tree = os.path.join(work, "reverted"), os.path.join(work, "head")
    base = git("rev-parse", "--verify", f"{args.base}^{{commit}}", cwd=root).strip()
    head = git("rev-parse", "--verify", f"{args.head}^{{commit}}", cwd=root).strip()

    git("worktree", "add", "--detach", reverted_tree, head, cwd=root)
    reverted, locks, tests_changed = revert_production(reverted_tree, base, head, root)
    if not reverted:
        print("oracle: skipped (no production changes)")
        return 0
    if not tests_changed or not tests:
        print("BLOCKED: oracle: no test changes detected for production diff")
        return 2
    git("worktree", "add", "--detach", head_tree, head, cwd=root)
    print(f"oracle: {len(reverted)} production file(s) put back to base: {', '.join(reverted[:5])}"
          + (f" (+ {len(locks)} lockfile(s))" if locks else ""))

    if setup:
        for label, tree in (("reverted", reverted_tree), ("HEAD", head_tree)):
            code, out = run(setup, tree, timeout)
            if code != 0:
                why = "timeout" if code is None else f"exit {code}"
                print(f"  setup on the {label} tree: {why}\n{tail(out)}")
                print(f"UNVERIFIED: oracle: inconclusive (setup failed on {label} tree: {why})")
                return 3

    compile_red = False
    for test in tests:
        name, cmd, red_signal = test["name"], test["cmd"], test["red_signal"]

        code, out = run(cmd, reverted_tree, timeout)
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
                code2, out2 = run(cmd, reverted_tree, timeout)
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

        code3, out3 = run(cmd, head_tree, timeout)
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
        timeout, setup, tests = load_spec(args.spec)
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
        return oracle(args, timeout, setup, tests, root, work)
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
