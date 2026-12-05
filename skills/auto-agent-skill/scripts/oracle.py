#!/usr/bin/env python3
"""Gate step 8: the red -> green oracle, test by test.

Usage: oracle.py <base-sha> --spec ORACLE.json [--head HEAD] [--compile-red warn|block] [--rerun always|flaky]
                 [--pass-env NAME]... [--allow-credential-env] [--deps-from DIR]
       oracle.py mutate --base SHA --spec ORACLE.json --ac AC-<n> --patch FILE [--head HEAD]
                 [--pass-env NAME]... [--allow-credential-env] [--deps-from DIR]
       oracle.py mutate --auto --base SHA --spec ORACLE.json --out FILE [--tests FILE] [--head HEAD]
                 [--workers N] [--budget SECS] [--pass-env NAME]... [--allow-credential-env] [--deps-from DIR]

ORACLE.json, written from the approved plan:
  {"timeout": 600,
   "setup": "python3 -m venv .venv && .venv/bin/pip install -q -e .",
   "tests": [{"name": "test_rejects_expired", "ac_ref": "AC-1",
              "test_path": "tests/test_auth.py",
              "cmd": ".venv/bin/pytest tests/test_auth.py::test_rejects_expired -v",
              "red_signal": "assert 401 == 200"}],
   "unchanged_guards": [{"path": "tests/test_legacy.py", "reason": "guard for AC-3",
                         "pinned_at": "<sha of the commit that added it>"}],
   "production_paths": ["src/model/PodSpec.java"]}

  timeout     seconds for each run of each command (default 600); a run
              killed there, or that exits 124 (a `timeout` wrapper), is a
              timeout (exit 124 below).
  setup       optional. A command run once in each of the two temporary
              worktrees, before the tests of that tree (see the phases below). A fresh worktree holds tracked files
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
              optional. Changed files the test-name, doc or lockfile rules
              would misread (`PodSpec.java`, `src/spec/parser.go`, a `.md`
              template the app ships): they are treated as production and
              put back to base.
  ac_ref      the AC the test proves, as in the plan; `mutate` runs the
              tests of one AC.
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
              `#[cfg(test)]` on anything else stays as on base; a new
              Rust file with an inline test module keeps only its test
              modules, and each parent that declares it on HEAD (`mod
              <name>;` at the start of a line in lib.rs, main.rs, mod.rs
              or <dir>.rs) gets `#[cfg(test)] mod <name>;` when its base
              lacks it, so the tests are found; a test module that does
              not parse, no such parent, a `#[path]` declaration or a
              parent that is itself new without a test module is BLOCKED
              (exit 2), naming the fix: move the tests to tests/);
  head        untouched.
Right after each worktree is made, the files named by `worktree_copy_files`
in the main checkout's .aas/config are copied into it (worktree_files.py;
the main checkout is found through `git rev-parse --git-common-dir`). A
refused copy is BLOCKED (exit 2) with the reason.

--deps-from DIR (every mode): when the install needs package scripts or a
native build, a human runs it in the task's worktree ($WT, SKILL.md station
2) and the oracle reuses it instead of installing in its own trees. DIR must
be that worktree: the linked git worktree the oracle runs in (its top
level; not the main checkout), checked out at the commit under gate;
anything else is refused (oracle: exit 1 `oracle did not run: --deps-from
…`; mutate: exit 2 `refused: …`). Its untracked dependency dirs at any
depth — node_modules, Pods, vendor/bundle, .venv (not under .git, build,
target, dist, .gradle, DerivedData, .build, .next, .expo) — are linked into
each oracle worktree right after the copy above, where the tree has no such
path: a node_modules becomes a folder of the tree's own holding one link per
entry (its caches .cache, .vite, .vitest, .parcel-cache, .turbo, .jest-cache
are not linked, so a run writes its own), any other dir one link. Refused
too: a node_modules entry (top level or @scope) that links into DIR outside
a dependency dir (a workspace package) and a .venv holding an editable
install of DIR (a .pth, .egg-link, direct_url.json or __editable__ file
naming it): the trees would run DIR's code, not their own. The links are
read-only by check: every entry under them is fingerprinted (type, size,
mtime, link target) before the first run and after every run; a change is
`UNVERIFIED: oracle: inconclusive (a run wrote into the dependency dirs
linked from --deps-from: <paths>)` (exit 3; mutate: `mutation: <AC|auto>
inconclusive (…)`). With a .venv linked, every run gets
PYTHONDONTWRITEBYTECODE=1. The output records it: `oracle: deps-from <DIR>:
<dirs> (read-only links into each oracle tree; …)`, then per tree `oracle:
deps-from: <tree> tree: linked <dirs>[; not linked: <dir> (the tree has it)]`.
The links are removed before the trees, never what they point at.

Every command (setup and cmd) runs with the clean environment of
`run_logged.py --clean-env` (its allowlist, with MAESTRO_CLI_NO_ANALYTICS=1
always set), plus each --pass-env NAME. A name that looks like a credential
is refused (exit 1) unless --allow-credential-env is given. The
first line printed is `oracle: env=clean passed=<names|none>`.

Every test file this diff adds or modifies (and every Rust file whose inline
test module changed) must be the `test_path` of an entry or be listed in
`unchanged_guards`. Inside those files every test the diff adds or changes
is listed (`oracle: changed test <path>: <name>`) and must be named by an
entry with that `test_path`, or its file must be in `unchanged_guards`.
Test definitions are read for Python, Go, Rust, Java, Kotlin, Groovy, Scala,
Swift, C#, C++ (gtest), JavaScript/TypeScript, Dart, Ruby, Elixir and PHP.
A Maestro flow (a .yaml or .yml file under a `.maestro` directory) is one
test. Its name is Maestro's: the `name:` of the config section before the
first `---` line, else the file name without its extension. The runner
config `.maestro/config.yaml` (or `.yml`) directly under `.maestro` is not
a test file: the oracle reverts it with the production code.
A changed test file of another type that is not in `unchanged_guards` passes
only when every hunk of its diff (the changed lines and git's hunk heading)
contains the name of an entry with that `test_path`; otherwise UNVERIFIED.
In a file whose tests are read, a hunk that changes a line outside every test
definition (a helper, a fixture, setUp, module level; blank lines, comments
and added import lines aside) is UNVERIFIED the same way, unless the hunk
names an entry with that `test_path` or the file is in `unchanged_guards`.
In a Rust file that is not a test file, a line outside every item gated
by `#[cfg(…test…)]` (a module, a test-only fn, const, use …; the whole
file under an inner `#![cfg(test)]`) is production code (put back to base
on the reverted tree), not such a line; and a hunk that defines `fn <name>` names the entry whose
name is `<name>` or ends in `::<name>` (`tests::adds`).
The runs come in two phases, never interleaved: `setup` on the reverted tree,
then steps 1 and 2 for every test; only when that whole phase holds, `setup`
on the head tree, then step 3 for every test. A setup that installs into a
resource both trees share (an emulator app, a local database or port) thus
never replaces the build under test; a BLOCKED or UNVERIFIED in the reverted
phase ends the run before `setup` on HEAD.
For each test the script:
  1. runs `cmd` on the reverted tree: it must FAIL, by name, for the stated reason.
     A run that exits non-zero with a build or import error (SyntaxError,
     ImportError, error[E…], cannot find symbol…) is compile_red, even when
     the runner then reports 0 tests — except a SyntaxError raised inside a
     test (JSON.parse, ast.parse): when tests ran, a line names this test as
     failed, no other build sign is present and nothing says a test file
     failed to load (`Test suite failed to run`, `ERROR collecting` …), it is
     an ordinary red (`mutate` reads it as a kill the same way); a run that exits 0 after running a test
     is a vacuous test, whatever else its output says. Otherwise a line of
     the output must name the test as failed (the kill rule of `mutate`
     below): a line that names it as passed is a vacuous test too (another
     test failed the command), and no such line is UNVERIFIED;
  2. runs it there once more: a pass, a failure without red_signal, or the
     test named as passed means the test is flaky; again a line must name it
     as failed;
  3. runs the same `cmd` on the head tree twice: each run must PASS, by
     name, and must have executed at least one test. A test green on the
     first run and not on the second is flaky on HEAD: UNVERIFIED
     (`… is flaky on HEAD — green once, then <why> on the rerun`).
  --rerun flaky (default always): the second HEAD run happens only on a
  flaky signal (`<name>: flaky signal (<why>): run 2 on the HEAD tree`);
  without one the test prints `oracle: single green run: <name> — second
  green from the mutation baseline required`, and the gate then needs that
  test's `mutation: baseline green: <AC> <name>` line in mutate --auto's
  out.log on the same head. A flaky signal: timing_sensitive_tests of
  .aas/config names the test (its name or last part, as the gate's retry
  rule); its cmd, or its definition on HEAD (the whole test file when the
  definition is not found), holds a clock, sleep, timer, random, uuid,
  thread, network, /tmp, environment, timeout, retry or flaky marker
  (FLAKY_CODE); that tree's first run printed a retry, timeout, leak, race
  or open-handle message (FLAKY_OUTPUT) or took half the timeout or more.
  The reverted tree's second run is never skipped.
  The second run must execute the test, never replay a cached result: it
     runs with `-count=1` added to GOFLAGS (Go's test cache off); a command
     whose build tool keeps a test cache that only its command line turns
     off (gradle without `--rerun-tasks`/`--no-build-cache`, bazel without
     `--nocache_test_results`) is UNVERIFIED before the rerun (`the HEAD
     rerun may be a cache replay; give the test command <flag>`), and a rerun
     whose output shows a cached result (`ok <pkg> (cached)`, `(cached)
     PASSED`, a gradle test task `UP-TO-DATE`/`FROM-CACHE`, `N actionable
     tasks:` with none executed) is UNVERIFIED (`the HEAD rerun was a cache
     replay, not a run`).
A compile_red is the one red the plan's red_signal cannot state; it stays
`--compile-red` (block by default) except in one case, proven instead of
assumed: every compiler diagnostic of the reverted run (an `error:`/`error[E…]`/
`error TS…`/`error CS…`/`Error:`/`e:` line, a Go `<file>.go:<l>:<c>:` line, a
Maven `[ERROR] <file>:[l,c]` line; summaries such as `could not compile`
aside) names an unknown symbol (cannot find function `x`, `undefined: X`,
`cannot find symbol` + `symbol: method x`, `Unresolved reference x`,
`cannot find 'x' in scope`, `has no exported member 'x'`, `The name 'x' does
not exist`, `use of undeclared identifier 'x'`, `Method not found: 'x'` …),
the test file and each symbol's file are of a compiled language (Go, Rust,
Java, Kotlin, Scala, Swift, C#, F#, C, C++, Objective-C, Dart, TypeScript),
and every such symbol is a public top-level declaration this diff adds
(gate_receipt.py's SIGNATURES, the rule of $EV/signatures-derived.txt; a
name a removed line declares does not count). Then, after the HEAD runs,
the test must kill a mechanical mutant of `mutate --auto` (at most 12 per
file, picked as there) in each file that declares one of its symbols, on
the HEAD tree, and pass again on the unmutated tree. Proven, it prints
`oracle: red: compile (new symbols: <names>) — <test>, killed mutant(s)
<file>:<line> <op>` and counts as red (the result line names it); not
proven, it is a compile_red like any other.
"By name" means the test's whole title, after colour codes are removed: the
name not preceded by a letter, digit, `_` or `-`, and followed by the end of
the line, by a mark such as `(`, `[`, `:` or `)`, or by spaces and then a mark
or a status word (FAIL, PASS, ERROR, ok, skip, `with data set`). So `adds` is
not named by the title `adds negative numbers`.

Result line and exit code:
  oracle: red_green=proven                         0  (`; red: compile (new symbols) for <tests>` added
                                                       when a new-symbol compile red was proven)
  oracle: skipped (no production changes)          0  (and the spec lists no test)
  warning: oracle: compile_red; behavioral_red_unproven   0 (only with --compile-red warn; block is the default)
  BLOCKED: oracle: ...                             2  (vacuous test (also: the named test
                                                       passed while the command failed), no test changes,
                                                       tests listed but nothing put back to base,
                                                       test file not covered, changed test not in
                                                       the plan, guard changed after it was pinned,
                                                       worktree_copy_files refused, red_reason_mismatch,
                                                       compile_red with block, changed test is flaky,
                                                       a new Rust module's tests cannot be kept)
  UNVERIFIED: oracle: inconclusive (...)           3  (timeout or kill, 0 tests ran, setup failed,
                                                       name not found, a red run with no line
                                                       naming the test as failed, not green on HEAD
                                                       (either of its two runs: flaky on HEAD), a HEAD
                                                       rerun that may be or was a cache replay,
                                                       a test file whose tests are not read, a run
                                                       that wrote into the --deps-from links)
  timeout cap: <run> killed at <N>s — needs_human: raise the oracle spec's timeout or split the suite
                                                 124  (after the UNVERIFIED line, when a run
                                                       timed out: a direct exit, never a retry)
Usage error, bad spec, a refused --pass-env or --deps-from, git error or interruption by a
signal: 1 (the oracle did not run). Temporary worktrees are removed on every exit, including
SIGTERM and SIGINT; leftovers of a run that was SIGKILLed are swept by the
next run.

Output is line-buffered: a line is printed before and after every setup and
test run, and one every 60 seconds while a command is still running, so a
watcher (`run_logged.py wait --idle`) sees that the oracle is alive.

mutate: the mutation check, proof that the tests of one AC bite. In a
temporary worktree of HEAD it applies --patch FILE, a unified diff (`git diff`
output, any context size) that replaces lines of production code. Refused
(exit 2, `refused: <why>`): a test file, a doc or a lockfile (a file listed in
production_paths is production whatever its name or extension), a file the
task (--base..HEAD) did not add or modify, a new, deleted,
renamed or binary file or a mode change; a hunk that removes no line, removes
a line the task did not add or change, changes nothing, or whose old side is
not HEAD's text at its stated line numbers. The one hunk that may remove no
line is a re-insert: its added lines are exactly the lines one deletion-only
hunk of the task (--base..HEAD) removed, put back where they were removed
(so a fix that only deletes lines can have a mutation too). Then it copies
`worktree_copy_files`, runs `setup`, and runs each test whose `ac_ref` is --ac,
in the clean environment above, until one is killed:
  mutation: AC-<n> killed by <name>        0  the test exited non-zero, a line
                                              of its output names it by name
                                              with a failure mark and no pass
                                              mark, and no line names it with
                                              only a pass mark. Failure marks:
                                              FAIL, failed, ERROR, not ok, ✕, ✗,
                                              ×, ●, ❌, Dart's `[E]`, or a
                                              numbered entry `<n>) <title>`
                                              (mocha, RSpec, PHPUnit) outside a
                                              list of skipped, risky,
                                              incomplete, pending or warned
                                              tests
  mutation: AC-<n> survived                1  every test of the AC passed
  refused: <why>                           2  also: usage error, bad spec, git
                                              error, no test with that ac_ref,
                                              a mutation that does not build
  mutation: AC-<n> inconclusive (<why>)    3  setup failed, a timeout (exit 124
                                              and the `timeout cap:` line) or kill,
                                              0 tests ran, or a failure whose
                                              output names no test of the AC
  mutation: AC-<n> inconclusive — build cache may replay the unmutated
  result; give the test command <flag>     3  instead of `survived` when a test
                                              command runs Gradle without
                                              --rerun-tasks/--no-build-cache or
                                              Bazel without --nocache_test_results
After every run its temporary worktrees are removed and `git worktree prune`
is run, in every mode.

mutate --auto: mechanical mutants, no patch and no --ac. The mutants come from
the lines the task (--base..HEAD) added or changed in production files (the
same files `--patch` may touch; comment lines, blank lines and a Rust file's
`#[cfg(…test…)]`-gated items, modules and test-only fns alike, aside; code inside string literals and trailing
comments is never mutated), one operator each:
  `== -> !=`, `!= -> ==` (also `===`/`!==`), `< -> <=`, `<= -> <`, `> -> >=`,
  `>= -> >` (a bare `<` or `>` only with a space on both sides), `&& -> ||`,
  `|| -> &&` (and `and`/`or` in Python, Ruby and Elixir), `true -> false`,
  `false -> true` (and `True`/`False`), `remove !` (a leading `!`),
  `remove not` (Python, Ruby, Elixir), `int +1` and `int -1` (an integer
  literal right beside a comparison operator), `* -> /`, `+ -> -`, `- -> +`
  (binary only: a word, `)` or `]`, one space, the operator, one space), and
  the return mutants (every op that starts with `return `), on the
  expression of a `return` that starts with code and ends on its line
  (before a `;` or trailing comment, brackets balanced, not ending in an
  operator):
    `return -> None|nil|null`: replaced by the language's null, in Python
    (None), Ruby, Elixir, Lua (nil), JavaScript, TypeScript, PHP, Java,
    Kotlin, C#, Dart, Groovy, Scala (null);
    `return true -> false`, `return false -> true` and `return int +1` (an
    integer literal plus one, its type suffix kept: `0u32 -> 1u32`; not an
    octal-looking `0…`; `return int -1` instead on a value +1 would
    overflow: the maximum of an 8/16/32/64-bit type, signed or unsigned, or
    of the literal's suffix): a literal expression in Go, Rust, C, C++, Swift,
    Kotlin and Java (there it gets no null mutant: null does not build
    against a primitive), and a Rust tail literal alone on its line that is
    a function's value (the nearest less-indented line above opens the `fn`
    on one line, and the next code line is its `}` at that indent);
    `return string -> empty` (`""`, a return of one non-empty string
    literal and nothing else) and `return
    negate` (`!(<expr>)`, a comparison, `&&` or `||` at the expression's top
    level, no `?:`, one value): the same seven languages, also instead of
    null;
    `return string -> empty` also in Python, Ruby, Lua, JavaScript,
    TypeScript, PHP, Dart and Groovy: a return of one non-empty
    single- or double-quoted literal (in JS/TS also a template literal with
    no `${`), its quotes emptied (`return 'home'` -> `return ''`), instead
    of null;
    `return nil -> error`: Go's last `nil` of a `return` in a top-level func
    whose one-line signature ends in an `error` result (as many values as
    results), replaced by `errors.New("aas mutant")`, or `fmt.Errorf(…)`,
    only when the file already imports "errors" or "fmt"; not inside a func
    literal.
  A return mutant wins over the same edit under another name.
A deletion-only hunk of a production file (one whose removed lines are not all
blank or comments) gets the mutant `reinsert`: its removed lines put back
where they were; a deleted production file gets `reinsert` of the whole base
file (line 0). Every such mutable site gets its mutant: no count cap. They
are numbered, printed and written in file, line and operator order, and
start in this order: the files in turn, one mutant each; inside a file the
re-inserts, then its first return mutant, then one operator on every line
before a second one on any. --budget SECS (default 1200) caps them by time:
no mutant starts after SECS of mutant runs; one not started is written
`inconclusive` after the line `  <label>: not run — time budget <SECS>s
spent`. --workers N (default min(4, CPUs)) runs them in N temporary
worktrees of HEAD at once, each set up and checked on the unmutated HEAD as
below; a kill found while other workers run counts only when, after all of
them, the killing test kills that mutant again alone in the first worktree
(then the unmutated recheck below): its first killing AC, and another only
while that AC has no confirmed kill (killed_by and per_ac count confirmed
kills); a mutant left inconclusive by a
timeout or kill runs again alone while the budget lasts. --workers 1: one
worktree.
Each worktree is set up once
(worktree_copy_files, then `setup`), whose state is then taken with
`git status --porcelain --ignored --untracked-files=all`. After every test
run (the unmutated ones included) every new untracked or ignored file (a
test database, a cache, a report) is removed and every tracked file the run
changed goes back to HEAD (the mutated file aside, until its mutant is done);
a tree that still differs ends the run (exit 3, no file). After a kill, each
killing test runs once more on the unmutated tree: unless it passes there,
named, the failure came from state, not the mutant, and the mutant is
inconclusive. `setup` must not install a copy of the
code (a non-editable install, a prebuilt bundle), and each `cmd` must build
what it tests, or every mutant survives. For each AC with a red->green test
(`ac_ref`) that AC's tests run in the clean environment until one is killed,
by the same failure rule as `--patch`. --tests FILE adds guard tests, a JSON
list of {"name", "cmd"} (a refactor's or config change's characterization or
existing tests; they stay guard tests, never red->green ones): they run as one
more group, `guards`, under the same rule, so --auto works for any kind of
task, one with no `ac_ref` test included. First every one of those tests runs
once on the unmutated HEAD in that worktree: each must pass and be named
there, otherwise no failure on a mutant could be told from a broken
environment (exit 3). After each mutant its file is put back (`git checkout
-- <path>`; a re-inserted deleted file is removed) and given a newer mtime
than any before, so no build or bytecode cache replays an earlier mutant;
what a run left behind is named on an indented line. Per mutant:
  killed        at least one AC killed it (`killed_by` lists them);
  survived      every test of every AC passed;
  inconclusive  no kill (or a kill whose test then failed on the unmutated
                tree), and a run timed out or was killed, ran 0 tests,
                failed without naming its test, did not build (never a kill
                here), or an AC's command lacks the build-cache
                flag above (Gradle --rerun-tasks/--no-build-cache, Bazel
                --nocache_test_results).
Tests without `ac_ref` are not run (unless --tests names them). --out FILE
gets one JSON object, written only when every mutant has a result:
  {"base": "<sha>", "head": "<sha>",
   "mutants": [{"file": "<path>", "line": <HEAD line; for reinsert the line
                the lines go back after, 0 = top>, "op": "<operator>",
                "killed_by": ["AC-1", …], "result": "killed|survived|inconclusive"}],
   "per_ac": {"AC-1": <mutants it killed>, …},   (every AC with a test, 0 included; `guards` with --tests)
   "per_file": {"<path>": {"killed": k, "survived": s, "inconclusive": i}, …},
               (every production file the task adds, modifies or deletes; 0/0/0 = it has no mutable line)
   "unkilled": ["<file>:<line>", …],   (each place of a mutant not killed, sorted; [] when all are)
   "budget": {"seconds": <SECS>, "not_run": <mutants not started>},
   "baseline_green": [{"ac": "AC-1", "name": "<test>"}, …]}   (each test green on the unmutated HEAD in every
               worktree, also printed `mutation: baseline green: <AC> <name>` after the baselines; [] with no mutant)
Each mutant ends with exactly one line, at the start of the line:
  mutant <i>/<n> <file>:<line> <op>: killed by AC-x[,AC-y…][,guards] | survived | inconclusive
(details, a reason among them, are indented lines before it). Then one line
per production file of per_file, in path order:
  mutation file: <path> killed=<k> survived=<s> inconclusive=<i>
then a line `mutation: auto <AC> killed none — it needs mutate --patch` for each AC at 0,
then `mutation: auto <k>/<n> killed; AC-1 <k1>, AC-2 <k2>`, then, when a
mutant is not killed (survived, inconclusive or not run), `UNVERIFIED:
unkilled sites <file>:<line> …` (the JSON's unkilled; an AC patch that kills
on such a line is the gate's to subtract), and last
`mutation: auto json sha256 <sha256 of the --out file's bytes>`. Exit 0 when --out is written (whatever the kills: the receipt
reads per_ac); 2 refused (`refused: <why>`: usage, bad spec, no test with an
ac_ref and no --tests, a bad --tests file, an --out whose folder does not
exist, git error, worktree_copy_files refused); 3 `mutation: auto
inconclusive (<why>)`: a test not green on the unmutated HEAD, a shared
worktree that cannot be made clean, or interrupted by a signal (no file); 124
when that came from a setup or unmutated-HEAD run killed at the timeout, with the
`timeout cap:` line (a mutant's run at the timeout only makes it inconclusive).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _secrets import clean_env  # noqa: E402
# is_test is the gate's one definition of a test file or test data (_paths.py, shared with static_check.py and
# locked_files.py): goldens, __snapshots__ and the Maestro rule included, so the three scripts cannot drift.
from static_check import HASH_LINE, code_only, header_path, is_comment  # noqa: E402
from _paths import MAESTRO_CONFIG, TEST_DATA_DIRS, TEST_DIRS, is_test  # noqa: E402,F401
import worktree_files  # noqa: E402

DOC_EXT = (".md", ".markdown", ".rst", ".adoc")
NEUTRAL = {"LICENSE", "CHANGELOG", "CHANGELOG.md", ".gitignore"}
LOCK_NAMES = {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "go.sum", "Package.resolved"}
COMPILE_RED = [
    r"error\[E\d+", r"error TS\d+", r"cannot find symbol", r"could not compile", r"Compilation failed",
    r"SyntaxError", r"ImportError", r"ModuleNotFoundError", r"Cannot find module", r"undefined: \w+",
    r"unresolved (import|reference)", r"does not exist in the current context",
]
# A SyntaxError a test raises while it runs (JSON.parse of an empty string, ast.parse) is a test failure,
# not a build that failed. Read so only when a test ran and failed by name, no other COMPILE_RED sign is present and
# nothing says the test file failed to load (runtime_syntax_error).
LOAD_ERROR = [
    r"Test suite failed to run", r"ERROR collecting", r"\[(?:build|setup) failed\]", r"ImportError while",
    r"Error while loading", r"Failed to load", r"failed to load", r"SyntaxError while", r"Unable to load",
    r"unittest\.loader", r"_FailedTest", r"Error: Cannot find", r"while importing",
]
# A compile_red that names only public symbols this diff adds, in a compiled language, is the one
# compile_red the oracle can still prove: the tests of a new API cannot build against the base. It counts as a red
# only when the test then kills a mechanical mutant in each file that declares one of those symbols (new_symbol_red).
COMPILED_EXT = (".go", ".rs", ".java", ".kt", ".kts", ".scala", ".swift", ".cs", ".fs", ".c", ".h", ".cc", ".cpp",
                ".cxx", ".hpp", ".hh", ".m", ".mm", ".dart", ".ts", ".tsx", ".mts", ".cts")
# A compiler diagnostic line (an error, never a warning). Each one must name an unknown symbol (UNKNOWN_SYMBOL), or
# be a summary line (COMPILE_SUMMARY); any other diagnostic keeps the compile_red as it is.
COMPILE_DIAG = [
    re.compile(r"\berror(?:\[E\d+\])?:\s"), re.compile(r"\berror (?:TS|CS)\d+\b"), re.compile(r"^e: "),
    re.compile(r"\bError: "), re.compile(r"^(?:vet: )?\S+\.go:\d+(?::\d+)?: "),
    re.compile(r"^\[ERROR\] \S+:\[\d+,\d+\] "), re.compile(r"^\[error\] \S+\.scala:\d+"),
]
COMPILE_SUMMARY = [
    re.compile(r"^error: could not compile\b"), re.compile(r"^error: aborting due to\b"),
    re.compile(r"Compilation failed\b"), re.compile(r"^\[ERROR\] COMPILATION ERROR"),
    re.compile(r"^\S+\.go:\d+(?::\d+)?: too many errors$"), re.compile(r"^\d+ errors? generated\.?$"),
    re.compile(r"^error: \S+ command failed with exit code \d+"),
]
UNKNOWN_SYMBOL = [
    # Rust
    re.compile(r"cannot find (?:function|value|type|struct|trait|macro|module|crate|attribute macro|derive macro|"
               r"tuple struct or tuple variant|struct, variant or union type|unit struct, unit variant or constant) "
               r"`(?:[\w:]+::)?(\w+)!?`"),
    re.compile(r"unresolved import `(?:[\w:]+::)?(\w+)`"),
    re.compile(r"failed to resolve: (?:use of undeclared (?:type|crate or module) `(\w+)`|could not find `(\w+)` in)"),
    re.compile(r"no (?:method|function|associated item|variant or associated item) named `(\w+)` found"),
    # Go
    re.compile(r"has no field or method (\w+)"), re.compile(r"\bundefined: (?:\w+\.)?(\w+)\s*$"),
    # Kotlin, Scala
    re.compile(r"Unresolved reference:?\s*['`]?(\w+)"), re.compile(r"not found: (?:value|type|object|method) (\w+)"),
    re.compile(r"value (\w+) is not a member of"),
    # Swift
    re.compile(r"cannot find (?:type )?'(\w+)' in scope"), re.compile(r"has no member(?: named)? '(\w+)'"),
    # TypeScript, JavaScript modules
    re.compile(r"Cannot find name '(\w+)'"), re.compile(r"has no exported member(?: named)? '(\w+)'"),
    re.compile(r"Property '(\w+)' does not exist on type"), re.compile(r"does not provide an export named '(\w+)'"),
    # C#
    re.compile(r"The name '(\w+)' does not exist in the current context"),
    re.compile(r"does not contain a definition for '(\w+)'"),
    re.compile(r"The type or namespace name '(\w+)' could not be found"),
    # C, C++, Objective-C
    re.compile(r"use of undeclared identifier '(\w+)'"), re.compile(r"call to undeclared function '(\w+)'"),
    re.compile(r"'(\w+)' was not declared in this scope"), re.compile(r"no member named '(\w+)' in"),
    re.compile(r"implicit declaration of function '(\w+)'"),
    # Dart
    re.compile(r"(?:Method|Getter|Setter) not found: '(\w+)'"), re.compile(r"Undefined name '(\w+)'"),
    re.compile(r"The (?:method|getter|setter|function) '(\w+)' isn't defined"), re.compile(r"Type '(\w+)' not found"),
]
JAVA_CANNOT_FIND = re.compile(r"cannot find symbol")
JAVA_SYMBOL_LINE = re.compile(r"^\s*(?:\[ERROR\]\s*)?symbol:\s+(?:(?:static\s+)?(?:method|variable|class|interface|enum|"
                              r"record|constructor)\s+)?(\w+)")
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
AC_ID = re.compile(r"AC-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")
HEARTBEAT = 60  # seconds between "still running" lines
YAML_DOC_END = re.compile(r"^---[ \t]*$", re.M)
YAML_NAME = re.compile(r"^name[ \t]*:[ \t]*(.*?)[ \t]*$", re.M)


class Interrupted(BaseException):
    """Raised from the SIGTERM / SIGINT / SIGHUP handler so that `finally` blocks run."""

    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


class SpecError(Exception):
    pass


class Blocked(Exception):
    """The reverted tree cannot be built safely: BLOCKED (exit 2) with this reason."""


class DepsWritten(Exception):
    """A run wrote into a dependency dir linked from --deps-from (UNVERIFIED, exit 3)."""


# ---- --deps-from: the human-installed dependency dirs of the task's worktree -------------------------------------
# When the install needs package scripts or a native build, a human runs it in $WT (SKILL.md, station 2) and the
# oracle's fresh worktrees get these dirs as links: never a copy that could differ, never written (checked after
# every run), and refused when they would bring $WT's own code into a tree that must run its own.
DEP_NAMES = ("node_modules", "Pods", ".venv")
DEP_PATHS = ("vendor/bundle",)
DEP_PRUNE = {".git", "build", "target", "dist", ".gradle", "DerivedData", ".build", ".next", ".expo"}
# Caches a test run writes inside node_modules: not linked, so each tree writes its own.
NODE_CACHES = {".cache", ".vite", ".vitest", ".parcel-cache", ".turbo", ".jest-cache"}
DEPS = {"src": None, "dirs": [], "sources": [], "made": [], "print": None}


def deps_setup(dir_arg, root, head):
    """Check --deps-from DIR and find its dependency dirs. DIR must be the task's worktree: the linked git worktree
    this oracle runs in (its top level), checked out at the commit under gate. Raises SpecError naming why not."""
    src = os.path.realpath(dir_arg)
    if not os.path.isdir(src):
        raise SpecError(f"--deps-from {dir_arg}: not a directory")
    if src != os.path.realpath(root):
        raise SpecError(f"--deps-from {dir_arg}: not the task's worktree (the oracle runs in {root}; give that "
                        "worktree, \"$WT\", where the human ran the install)")
    git_dir = os.path.realpath(os.path.join(src, git("rev-parse", "--git-dir", cwd=src).strip()))
    common = os.path.realpath(os.path.join(src, git("rev-parse", "--git-common-dir", cwd=src).strip()))
    if git_dir == common:
        raise SpecError(f"--deps-from {dir_arg}: the main checkout, not a task's worktree (`git worktree add`)")
    at = git("rev-parse", "--verify", "HEAD^{commit}", cwd=src).strip()
    if at != head:
        raise SpecError(f"--deps-from {dir_arg}: its HEAD {at[:12]} is not the commit under gate {head[:12]}")
    found = []
    for dirpath, dirnames, _files in os.walk(src):
        rel_dir = os.path.relpath(dirpath, src)
        keep = []
        for name in sorted(dirnames):
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            if name in DEP_NAMES or any(rel == d or rel.endswith("/" + d) for d in DEP_PATHS):
                if not git("ls-files", "--", rel, cwd=src).strip():     # a tracked one is in every tree already
                    found.append(rel)
            elif name not in DEP_PRUNE and not os.path.islink(os.path.join(dirpath, name)):
                keep.append(name)
        dirnames[:] = keep
    for rel in found:
        deps_leak(src, rel)
    return src, found


def deps_leak(src, rel):
    """Refuse a dependency dir that would run the worktree's own code in an oracle tree: a node_modules package
    linked into the worktree outside node_modules (a workspace package), a .venv with an editable install of it."""
    base = os.path.join(src, rel)
    name = rel.rsplit("/", 1)[-1]
    if name == "node_modules":
        entries = []
        for entry in sorted(os.listdir(base)):
            entries.append(entry)
            scope = os.path.join(base, entry)
            if entry.startswith("@") and os.path.isdir(scope) and not os.path.islink(scope):
                entries += [f"{entry}/{e}" for e in sorted(os.listdir(scope))]
        for entry in entries:
            path = os.path.join(base, entry)
            if not os.path.islink(path):
                continue
            target = os.path.realpath(path)
            inside = target.startswith(src + os.sep)
            dep = any(part in DEP_NAMES for part in os.path.relpath(target, src).split(os.sep)) if inside else True
            if inside and not dep:
                raise SpecError(f"--deps-from: {rel}/{entry} links to {os.path.relpath(target, src)} in the worktree "
                                "(a workspace package): the oracle trees would run the worktree's code, not their own; "
                                "run the oracle without --deps-from (a `setup` that installs) or ask a human")
    elif name == ".venv":
        needles = {src, src.rstrip(os.sep) + os.sep}
        for dirpath, _dirs, files in os.walk(base):
            for f in files:
                if not (f.endswith((".pth", ".egg-link")) or f == "direct_url.json" or f.startswith("__editable__")):
                    continue
                try:
                    with open(os.path.join(dirpath, f), encoding="utf-8", errors="replace") as handle:
                        text = handle.read(65536)
                except OSError:
                    continue
                if any(n in text for n in needles) or "file://" + src in text:
                    raise SpecError(f"--deps-from: {rel} holds an editable install of the worktree "
                                    f"({os.path.relpath(os.path.join(dirpath, f), src)}): the oracle trees would "
                                    "import the worktree's code, not their own; run the oracle without --deps-from")


def link_deps(tree):
    """Link DEPS' dependency dirs into the oracle worktree `tree`: a node_modules gets a folder of its own whose
    entries are links (its caches aside), any other dir one link. Prints what it linked."""
    if not DEPS["src"]:
        return
    done, skipped = [], []
    for rel in DEPS["dirs"]:
        source, target = os.path.join(DEPS["src"], rel), os.path.join(tree, rel)
        if os.path.lexists(target):
            skipped.append(f"{rel} (the tree has it)")
            continue
        if not os.path.isdir(os.path.dirname(target)):
            skipped.append(f"{rel} (no such folder in the tree)")
            continue
        if rel.rsplit("/", 1)[-1] == "node_modules":
            os.mkdir(target)
            DEPS["made"].append(target)
            for entry in sorted(os.listdir(source)):
                if entry not in NODE_CACHES:
                    os.symlink(os.path.join(source, entry), os.path.join(target, entry))
        else:
            os.symlink(source, target)
            DEPS["made"].append(target)
        done.append(rel)
    say(f"oracle: deps-from: {os.path.basename(tree)} tree: linked {', '.join(done) or 'nothing'}"
        + (f"; not linked: {', '.join(skipped)}" if skipped else ""))


def deps_sources():
    """The paths --deps-from links point at (each node_modules entry but its caches, each other dir)."""
    out = []
    for rel in DEPS["dirs"]:
        source = os.path.join(DEPS["src"], rel)
        if rel.rsplit("/", 1)[-1] == "node_modules":
            out += [os.path.join(source, e) for e in sorted(os.listdir(source)) if e not in NODE_CACHES]
        else:
            out.append(source)
    return out


def deps_print(sources):
    """{path: (kind, size, mtime) | (link target)} of every entry under `sources`, links not followed."""
    seen = {}

    def note(path):
        try:
            st = os.lstat(path)
        except OSError:
            seen[path] = ("gone",)
            return False
        if os.path.islink(path):
            seen[path] = ("l", os.readlink(path))
        elif os.path.isdir(path):
            seen[path] = ("d",)
            return True
        else:
            seen[path] = ("f", st.st_size, st.st_mtime_ns, st.st_mode)
        return False

    for top in sources:
        if not note(top):
            continue
        for dirpath, dirnames, files in os.walk(top):
            for name in dirnames + files:
                note(os.path.join(dirpath, name))
    return seen


def deps_unchanged():
    """Raise DepsWritten when a run changed anything under the linked dependency dirs."""
    now = deps_print(DEPS["sources"])
    before = DEPS["print"]
    changed = sorted(p for p in set(now) | set(before) if now.get(p) != before.get(p))
    if changed:
        shown = [os.path.relpath(p, DEPS["src"]) for p in changed[:5]]
        raise DepsWritten(", ".join(shown) + (f" (+{len(changed) - 5} more)" if len(changed) > 5 else ""))


def unlink_deps():
    """Remove the links link_deps made (before the worktrees go), never what they point at."""
    for path in DEPS["made"]:
        try:
            if os.path.islink(path):
                os.unlink(path)
            elif os.path.isdir(path):
                for entry in os.listdir(path):
                    if os.path.islink(os.path.join(path, entry)):
                        os.unlink(os.path.join(path, entry))
        except OSError:
            pass
    DEPS["made"] = []


def deps_start(dir_arg, root, head_rev, env):
    """--deps-from: check DIR, take the fingerprint of what will be linked, print the line oracle.txt keeps."""
    head = git("rev-parse", "--verify", f"{head_rev}^{{commit}}", cwd=root).strip()
    src, dirs = deps_setup(dir_arg, root, head)
    DEPS.update(src=src, dirs=dirs)
    DEPS["sources"] = deps_sources()
    DEPS["print"] = deps_print(DEPS["sources"])
    extra = ""
    if any(rel.rsplit("/", 1)[-1] == ".venv" for rel in dirs):
        env["PYTHONDONTWRITEBYTECODE"] = "1"      # no bytecode written into the linked virtualenv
        extra = "; PYTHONDONTWRITEBYTECODE=1"
    say(f"oracle: deps-from {src}: {', '.join(dirs) or 'no dependency dir found'} (read-only links into each "
        f"oracle tree; a run that writes into them is UNVERIFIED{extra})")


def on_signal(signum, _frame):
    raise Interrupted(signum)


def git(*args, cwd=None):
    return subprocess.run(["git", "--literal-pathspecs", *args], check=True, capture_output=True,
                          cwd=cwd).stdout.decode("utf-8", "replace")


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


_SAY = threading.Lock()


def say(text):
    with _SAY:                    # parallel mutant workers print too: one whole line (or block) at a time
        print(text, flush=True)


# The runs killed at the spec's `timeout` (or that exited 124, a `timeout` wrapper's kill), outside a mutant: a
# step that then ends inconclusive ends at its cap (cap_exit), a direct exit for a human, never a retry.
class _InMutant(threading.local):
    on = False                    # per thread: a parallel worker's mutant run is not another worker's setup


CAPPED, IN_MUTANT = [], _InMutant()
LIVE = set()                      # the process groups running now, killed on an interruption


def run(cmd, cwd, timeout, label, env):
    """run_command (exit 124 read as a timeout: None), then, with --deps-from, the check that the run wrote nothing
    into the linked dependency dirs (DepsWritten otherwise)."""
    code, out = run_command(cmd, cwd, timeout, label, env)
    if code == 124:
        say(f"  … {label}: exit 124, read as a timeout")
        code = None
    if code is None and not IN_MUTANT.on:
        CAPPED.append((label, int(timeout)))
    if DEPS["src"] and DEPS["sources"]:
        deps_unchanged()
    return code, out


def cap_exit(code):
    """124 and the line `timeout cap: …` when the step ends inconclusive (3) after a run outside a mutant was
    killed at its cap; else `code`."""
    if code != 3 or not CAPPED:
        return code
    label, seconds = CAPPED[0]
    print(f"timeout cap: {label} killed at {seconds}s — needs_human: raise the oracle spec's timeout or split the "
          "suite")
    return 124


def run_command(cmd, cwd, timeout, label, env):
    """Run a shell command in its own process group. Return (exit code or None on timeout, combined output).

    Prints a line when the command starts, one every HEARTBEAT seconds while it runs, and one when it ends.
    """
    say(f"  … {label}: started")
    started = time.monotonic()
    proc = subprocess.Popen(cmd, shell=True, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            start_new_session=True, env=env)
    LIVE.add(proc)
    if STOP.is_set():                                     # stopped while it started: never left running
        kill_group(proc)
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
    finally:
        LIVE.discard(proc)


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
        if "ac_ref" in test and not (isinstance(test["ac_ref"], str) and AC_ID.fullmatch(test["ac_ref"])):
            raise SpecError(f"test {i} ({test['name']}): `ac_ref` must be an AC id such as AC-3")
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


RUST_CFG_ANY_TEST = re.compile(rb"#\[cfg\([^\]\n]*\btest\b[^\]\n]*\)\]")
RUST_INNER_CFG_TEST = re.compile(rb"#!\[cfg\([^\]\n]*\btest\b[^\]\n]*\)\]")
RUST_ATTRS = re.compile(rb"(?:\s|//[^\n]*\n|/\*.*?\*/|#\[[^\]\n]*\])*", re.S)


def rust_item_end(text, i):
    """`i` is where a Rust item starts. Return the index just past it: past its first `;` outside brackets, or past
    the `}` closing its first `{` outside brackets (and a `;` right after it); None when that cannot be read."""
    depth, n = 0, len(text)
    while i < n:
        c, two = text[i:i + 1], text[i:i + 2]
        if two == b"//":
            j = text.find(b"\n", i)
            i = n if j < 0 else j + 1
        elif two == b"/*":
            j = text.find(b"*/", i + 2)
            if j < 0:
                return None
            i = j + 2
        elif c == b'"':
            i += 1
            while i < n and text[i:i + 1] != b'"':
                i += 2 if text[i:i + 1] == b"\\" else 1
            if i >= n:
                return None
            i += 1
        elif c in (b"(", b"["):
            depth, i = depth + 1, i + 1
        elif c in (b")", b"]"):
            depth, i = depth - 1, i + 1
        elif c == b";" and depth <= 0:
            return i + 1
        elif c == b"{" and depth <= 0:
            end = rust_block_end(text, i + 1)
            if end is None:
                return None
            after = re.match(rb"[ \t]*;", text[end:])
            return end + (after.end() if after else 0)
        else:
            i += 1
    return None


def rust_test_items(text):
    """Spans of every item gated by a `#[cfg(…test…)]` attribute (a module, a fn, a const, a use, an impl …),
    outermost only; the whole file when it holds an inner `#![cfg(…test…)]`. None when one cannot be read: the
    caller then counts every line. Wider than rust_test_mods on purpose: a test-only fn or const outside a module
    is test code, never the production change."""
    if RUST_INNER_CFG_TEST.search(text):
        return [(0, len(text))]
    spans, pos = [], 0
    for found in RUST_CFG_ANY_TEST.finditer(text):
        if found.start() < pos:
            continue
        start = RUST_ATTRS.match(text, found.end()).end()
        end = rust_item_end(text, start)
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


RUST_CRATE_DIRS = ("bin", "examples", "benches")


def rust_parents(path):
    """(module name, candidate parent files) of a Rust module file; (None, []) for a crate root (lib.rs, main.rs,
    build.rs, a file directly under bin/, examples/ or benches/), which no parent declares."""
    parts = path.split("/")
    name = parts[-1]
    if name in ("lib.rs", "main.rs", "build.rs") or (len(parts) >= 2 and parts[-2] in RUST_CRATE_DIRS):
        return None, []
    if name == "mod.rs":
        if len(parts) < 2:
            return "", []
        module, folder = parts[-2], parts[:-2]
    else:
        module, folder = name[:-3], parts[:-1]
    inside = (lambda f: "/".join(folder + [f]))
    found = [inside("lib.rs"), inside("main.rs"), inside("mod.rs")]
    if folder:
        found.append("/".join(folder[:-1] + [folder[-1] + ".rs"]))
    return module, found


def rust_declare_stub(tree, head, root, path):
    """Make the reverted tree compile the test-only stub of the new Rust file `path`: every parent that declares
    it on HEAD (`mod <name>;` at the start of a line) gets `#[cfg(test)] mod <name>;` appended on the reverted
    tree when it lacks the declaration there. Raises Blocked when the declaration cannot be found or kept."""
    module, parents = rust_parents(path)
    if module is None:
        return
    fix = (f"put the tests of {path} in an integration test under tests/, or in an existing module's "
           "#[cfg(test)] block")
    if not module:
        raise Blocked(f"{path}: a new Rust module whose name cannot be read; {fix}")
    decl = re.compile(rb"(?m)^(?:pub(?:\s*\([^)]*\))?\s+)?mod\s+" + re.escape(module.encode()) + rb"\s*;")
    declaring = []
    for parent in parents:
        text = file_at(root, head, parent).encode("utf-8", "surrogateescape")
        m = decl.search(text)
        if not m:
            continue
        before = text[:m.start()].rstrip().rsplit(b"\n", 1)[-1].strip()
        if before.startswith(b"#[path"):
            raise Blocked(f"{path}: its parent {parent} declares it with #[path = …]; {fix}")
        declaring.append(parent)
    if not declaring:
        raise Blocked(f"{path}: a new Rust module with an inline test module, but no parent ({', '.join(parents)}) "
                      f"declares `mod {module};` at the start of a line on HEAD; {fix}")
    for parent in declaring:
        target = os.path.join(tree, parent)
        if os.path.islink(target) or not os.path.isfile(target):
            raise Blocked(f"{path}: its parent {parent} is new too and has no inline test module, so nothing on "
                          f"the reverted tree declares it; {fix}")
        text = open(target, "rb").read()
        if decl.search(text):
            continue
        with open(target, "wb") as handle:
            handle.write(text.rstrip(b"\n") + b"\n\n#[cfg(test)]\nmod " + module.encode() + b";\n")
        say(f"oracle: {path}: new Rust module, only its test modules kept; {parent} declares it under "
            "#[cfg(test)] on the reverted tree")


def revert_production(tree, base, head, root, production_paths):
    """Put changed production files (and lockfiles) back to base inside `tree`.

    Return (production paths reverted, lockfiles reverted, changed test files, every added or modified path).
    A changed test file is a test file the diff adds or modifies, a modified Rust file whose inline
    `#[cfg(test)]` module differs from the base, or a new Rust file with an inline test module: on the reverted
    tree that file holds only its test modules, declared `#[cfg(test)] mod <name>;` in its reverted parent
    (rust_declare_stub). Raises Blocked when that cannot be done safely.
    """
    reverted, locks, changed_tests, touched, new_rust = [], [], [], set(), []
    raw = git("diff", "--name-status", "--no-renames", "-z", base, head, cwd=root).split("\0")
    for i in range(0, len(raw) - 1, 2):
        status, path = raw[i][0], raw[i + 1]
        if status in "AM":
            touched.add(path)
        if is_test(path) and path not in production_paths:
            if status in "AM":
                changed_tests.append(path)
            continue
        lock = is_lock(path) and path not in production_paths
        if is_neutral(path) and not lock and path not in production_paths:
            continue
        target = os.path.join(tree, path)
        head_text = None
        if path.endswith(".rs") and status == "M" and not os.path.islink(target) and os.path.isfile(target):
            head_text = open(target, "rb").read()
        if status == "A" and path.endswith(".rs") and not os.path.islink(target) and os.path.isfile(target):
            added = open(target, "rb").read()
            if RUST_CFG_TEST.search(added):
                spans = rust_test_mods(added)
                if spans is None:
                    raise Blocked(f"{path}: a new Rust file whose inline #[cfg(test)] module does not parse, so its "
                                  "tests cannot be kept on the reverted tree — balance its braces, or move the tests "
                                  "to an integration test under tests/")
                if spans:
                    new_rust.append((path, b"".join(added[a:b] + b"\n" for a, b in spans)))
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
    for path, stub in new_rust:
        # A new Rust file keeps only its inline test modules, so its tests are found (and fail) on the base code.
        target = os.path.join(tree, path)
        os.makedirs(os.path.dirname(target), exist_ok=True)   # `git rm` drops a folder it empties
        with open(target, "wb") as handle:
            handle.write(stub)
        changed_tests.append(path)
    for path, _stub in new_rust:
        rust_declare_stub(tree, head, root, path)
    return reverted, locks, changed_tests, touched


def main_root(root):
    """The main checkout of this repository (where `.aas/config` lives), or None when there is none."""
    common = git("rev-parse", "--git-common-dir", cwd=root).strip()
    common = os.path.realpath(os.path.join(root, common))
    return os.path.dirname(common) if os.path.basename(common) == ".git" else None


def copy_local_files(main_checkout, tree):
    """Copy the `worktree_copy_files` of .aas/config into `tree`. Return True when the copy was refused."""
    if main_checkout is None:
        say("oracle: worktree_copy_files: no main checkout found; nothing copied")
        link_deps(tree)
        return False
    lines = []
    code = worktree_files.copy(main_checkout, tree, say=lines.append)
    for line in lines:
        if not line.startswith("refused: "):
            say(f"oracle: worktree_copy_files: {line}")
    if code == 2:
        why = next((line[len("refused: "):] for line in lines if line.startswith("refused: ")), "refused")
        say(f"BLOCKED: oracle: worktree_copy_files refused — {why}")
        return True
    link_deps(tree)
    return False


# Where a test is defined, per file type: (extensions, pattern, group of the name, how its body ends).
TEST_DEFS = [
    ((".py",), re.compile(r"^[ \t]*(?:async[ \t]+)?def[ \t]+(test\w*)[ \t]*\(", re.M), 1, "indent"),
    ((".go",), re.compile(r"^func[ \t]+(?:\([^)]*\)[ \t]*)?((?:Test|Benchmark|Fuzz|Example)\w*)[ \t]*\(", re.M), 1, "brace"),
    ((".rs",), re.compile(r"#\[(?:[\w:]+::)?(?:test|rstest)(?:\([^)\n]*\))?\]\s*(?:#\[[^\n]*\]\s*|//[^\n]*\n\s*)*"
                          r"(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+(\w+)"), 1, "brace"),
    ((".java", ".kt", ".kts", ".groovy", ".scala", ".swift"),
     re.compile(r"@(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate)\b(?:\([^)]*\))?\s*"
                r"(?:@\w+(?:\([^)]*\))?\s*)*(?:(?:public|protected|private|static|final|suspend|override|internal|open|async|throws)\s+)*"
                r"(?:void\s+|fun\s+|func\s+|def\s+)?(`[^`\n]+`|\w+)\s*\("), 1, "brace"),
    ((".java", ".kt", ".swift", ".php"), re.compile(r"(?:\bvoid|\bfunc|\bfun|\bfunction)\s+(test\w+)\s*\("), 1, "brace"),
    ((".cs",), re.compile(r"\[(?:Fact|Theory|Test|TestMethod|TestCase)\b[^\]]*\]\s*(?:\[[^\]]*\]\s*)*"
                          r"(?:(?:public|private|internal|protected|static|async|virtual)\s+)*(?:void|Task(?:<[^>]*>)?)\s+(\w+)\s*\("), 1, "brace"),
    ((".c", ".cc", ".cpp", ".cxx"), re.compile(r"\bTEST(?:_F|_P)?\s*\(\s*(\w+\s*,\s*\w+)\s*\)"), 1, "brace"),
    ((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".dart"),
     re.compile(r"(?<![\w.$])(?:it|test|specify|testWidgets)(?:\.(?:only|skip|todo|concurrent|failing))?"
                r"(?:\.each\s*(?:\([^)]*\)|`[^`]*`))?\s*\(\s*(['\"`])((?:\\.|(?!\1).)*)\1"), 2, "paren"),
    ((".rb", ".ex", ".exs"), re.compile(r"^[ \t]*(?:it|specify|scenario|test)\s*\(?\s*(['\"])((?:\\.|(?!\1).)*)\1", re.M), 2, "end"),
    ((".rb",), re.compile(r"^[ \t]*def\s+(test_\w+)", re.M), 1, "end"),
]


def balanced_end(text, i, open_ch, close_ch):
    """`i` is at an opening bracket. Index just past its match, or None. Strings and comments are skipped."""
    depth, n = 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            if j < 0:
                return None
            i = j + 2
            continue
        if c in "\"`":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            i = j + 1
            continue
        if c == "'":
            close = re.match(r"'(?:\\.[^'\n]{0,8}|[^\\'\n])'", text[i:i + 12])
            i += len(close.group(0)) if close else 1     # a char literal, or a lone quote (Rust lifetime, prose)
            continue
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return None


def line_bounds(text, pos):
    """(start, end) of the line that holds index `pos`; end is the index of its newline or len(text)."""
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    return start, len(text) if end < 0 else end


def width(line):
    line = line.expandtabs()
    return len(line) - len(line.lstrip())


def block_end(text, m, how):
    """End of an indentation (`indent`) or `end`-keyword (`end`) block whose header is at match `m`, or None."""
    head_start, pos = line_bounds(text, m.start())
    indent = width(text[head_start:pos])
    if how == "indent":                                    # a signature may span lines: the body starts after the `:`
        while pos < len(text) and not re.search(r":\s*(#.*)?$", text[line_bounds(text, max(pos - 1, 0))[0]:pos]):
            pos = line_bounds(text, pos + 1)[1]
    while pos < len(text):
        start, nxt = line_bounds(text, pos + 1)
        line = text[start:nxt]
        if line.strip() and width(line) <= indent:
            return nxt if how == "end" and line.strip().startswith("end") else pos
        pos = nxt
    return len(text)


def is_maestro_flow(path):
    return ".maestro" in path.split("/")[:-1] and path.endswith((".yaml", ".yml")) and is_test(path)


def maestro_flow_name(path, text):
    """Maestro's name for a flow: `name:` in the config section before the first `---`, else the file stem."""
    end = YAML_DOC_END.search(text)
    found = YAML_NAME.search(text[:end.start()]) if end else None
    value = found.group(1) if found else ""
    if value[:1] in ("'", '"'):
        quote = value[0]
        close = value.find(quote, 1)
        while quote == "'" and close != -1 and value[close + 1:close + 2] == "'":
            close = value.find(quote, close + 2)           # '' is a quote inside a single-quoted value
        value = value[1:close] if close != -1 else ""
        value = value.replace("''", "'") if quote == "'" else value
    else:
        value = re.split(r"[ \t]#", value, maxsplit=1)[0].strip()
    return value or path.split("/")[-1].rsplit(".", 1)[0]


def test_bodies(path, text):
    """{test name: [text of each definition]} for the tests defined in `text`; None for a file type not read."""
    found = test_defs(path, text)
    if found is None:
        return None
    bodies = {}
    for name, start, end in found:
        bodies.setdefault(name, []).append(text[start:end].rstrip())
    return bodies


def test_line_spans(path, text):
    """[(first line, last line)] (1-based) of each test definition in `text`; None for a file type not read."""
    found = test_defs(path, text)
    if found is None:
        return None
    return [(text.count("\n", 0, start) + 1, text.count("\n", 0, start + len(text[start:end].rstrip())) + 1)
            for _, start, end in found]


def test_defs(path, text):
    """[(test name, start, end)] of the tests defined in `text` (character offsets); None for a file type not read."""
    if is_maestro_flow(path):
        return [(maestro_flow_name(path, text), 0, len(text))] if text.strip() else []
    defs = [(rx, group, how) for exts, rx, group, how in TEST_DEFS if path.endswith(exts)]
    if not defs:
        return None
    found, taken = [], -1
    for start, m, group, how in sorted(((m.start(), m, group, how) for rx, group, how in defs for m in rx.finditer(text)),
                                       key=lambda item: item[0]):
        if start >= taken:                                 # two patterns can match one definition: keep the first
            found.append((start, m, group, how))
            taken = m.end()
    result = []
    for k, (start, m, group, how) in enumerate(found):
        limit = found[k + 1][0] if k + 1 < len(found) else len(text)
        if how == "brace":
            at = text.find("{", m.end())
            end = balanced_end(text, at, "{", "}") if 0 <= at < limit else None
        elif how == "paren":
            end = balanced_end(text, text.rfind("(", m.start(), m.end()), "(", ")")
        else:
            end = block_end(text, m, how)
            start = line_bounds(text, m.start())[0]
            if how == "indent":                            # decorators above a Python test belong to it
                while start > 0:
                    prev = line_bounds(text, start - 1)[0]
                    if not text[prev:start - 1].strip().startswith("@"):
                        break
                    start = prev
        name = m.group(group)
        if path.endswith((".c", ".cc", ".cpp", ".cxx")):
            name = re.sub(r"\s*,\s*", ".", name)           # gtest prints Suite.Name
        result.append((name.strip("`"), start, limit if end is None else end))
    return result


def file_at(root, commit, path):
    done = subprocess.run(["git", "--literal-pathspecs", "show", f"{commit}:{path}"], cwd=root, capture_output=True)
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else ""


def names_match(name, spec_name):
    return name == spec_name or re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", spec_name) is not None


def unnamed_hunks(root, base, head, path, tests):
    """Start lines (on HEAD) of the hunks of `path` that name no test of an entry with that test_path."""
    names = [t["name"] for t in tests if t["test_path"] == path]
    diff = git("diff", "-U0", "--no-color", "--no-ext-diff", "--no-renames", base, head, "--", path, cwd=root)
    hunks, current = [], None
    for line in diff.split("\n"):
        if line.startswith("@@"):
            found = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$", line)
            current = [int(found.group(1)) if found else 0, found.group(2) if found else line]
            hunks.append(current)
        elif current is not None and line[:1] in ("+", "-"):
            current.append(line[1:])
    return [h[0] for h in hunks
            if not any(re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text) for name in names for text in h[1:])]


HASH_COMMENT = (".py", ".rb", ".ex", ".exs", ".yaml", ".yml")
IMPORT_LINE = re.compile(r"^\s*(?:import\s|from\s+\S+\s+import\s|use\s|using\s|#include\s)")
GO_IMPORT_PATH = re.compile(r"^\s*(?:[\w.]+\s+)?\"[^\"]+\"\s*$")


def neutral_line(path, line, added):
    """A changed line that cannot change what a test checks: blank, a comment, or an added import."""
    bare = line.strip()
    if not bare or bare.startswith("//") or (bare.startswith("#") and path.endswith(HASH_COMMENT)):
        return True
    return added and (IMPORT_LINE.match(line) is not None or (path.endswith(".go") and GO_IMPORT_PATH.match(line)))


def outside_hunks(root, base, head, path, tests):
    """Start lines (on HEAD) of the hunks of a read test file that change a line outside every test definition
    (a helper, a fixture, setUp, module level) and name no test of a spec entry with that test_path."""
    spans = {"+": test_line_spans(path, file_at(root, head, path)) or [],
             "-": test_line_spans(path, file_at(root, base, path)) or []}
    names = [t["name"] for t in tests if t["test_path"] == path]
    # A Rust production file: its lines outside every #[cfg(test)]-gated item (a module, and also a test-only fn,
    # const or use) are the production change (reverted), never a test helper. An item that cannot be read leaves
    # every line counted.
    modules = {}
    if path.endswith(".rs") and not is_test(path):
        for side, commit in (("+", head), ("-", base)):
            data = file_at(root, commit, path).encode("utf-8", "surrogateescape")
            found = rust_test_items(data)
            modules[side] = None if found is None else \
                [(data[:a].count(b"\n") + 1, data[:b].count(b"\n") + 1) for a, b in found]
    patterns = [r"(?<!\w)" + re.escape(n) + r"(?!\w)" for n in names]
    if path.endswith(".rs"):
        patterns += [r"\bfn\s+" + re.escape(n.rsplit("::", 1)[-1]) + r"\b" for n in names]
    diff = git("diff", "-U0", "--no-color", "--no-ext-diff", "--no-renames", base, head, "--", path, cwd=root)
    hunks, current = [], None
    for line in diff.split("\n"):
        found = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$", line)
        if found:
            current = {"at": int(found.group(2)), "-": int(found.group(1)), "+": int(found.group(2)),
                       "outside": False, "text": [found.group(3)]}
            hunks.append(current)
        elif current is not None and line[:1] in ("+", "-"):
            side, number = line[0], current[line[0]]
            production = modules.get(side) is not None and \
                not any(first <= number <= last for first, last in modules[side])
            if not neutral_line(path, line[1:], side == "+") and not production and \
                    not any(first <= number <= last for first, last in spans[side]):
                current["outside"] = True
            current[side] += 1
            current["text"].append(line[1:])
    return [h["at"] for h in hunks if h["outside"]
            and not any(re.search(rx, t) for rx in patterns for t in h["text"])]


def unlisted_tests(root, base, head, changed_tests, tests, guards):
    """List every test the diff adds or changes. Return 2 (after a BLOCKED line) when one is not in the spec,
    3 (after an UNVERIFIED line) when a file whose tests are not read has a hunk that names no spec test, else 0.

    A test is covered by a spec entry with the same test_path whose name names it, or by its file being
    listed in unchanged_guards. In a file whose tests are read, a hunk that changes a line outside every test
    (a helper, a fixture, setUp, module level) and names no spec test is also UNVERIFIED (3), unless the file
    is in unchanged_guards: such a line can change what an existing test checks.
    """
    guard_reason = {g["path"]: g["reason"] for g in guards}
    blocked, unread, outside = False, [], []
    for path in changed_tests:
        head_bodies = test_bodies(path, file_at(root, head, path))
        if head_bodies is None:
            if path in guard_reason:
                say(f"oracle: {path}: test names are not read for this file type (unchanged_guards: {guard_reason[path]})")
                continue
            lines = unnamed_hunks(root, base, head, path, tests)
            if lines:
                unread.append(f"{path} at line {', '.join(str(n) for n in lines[:5])}")
            else:
                say(f"oracle: {path}: test names are not read for this file type; every hunk names a test of the spec")
            continue
        lines = outside_hunks(root, base, head, path, tests)
        if lines and path in guard_reason:
            say(f"oracle: {path}: a change outside every test (unchanged_guards: {guard_reason[path]})")
        elif lines:
            outside.append(f"{path} at line {', '.join(str(n) for n in lines[:5])}")
        base_bodies = test_bodies(path, file_at(root, base, path)) or {}
        for name in sorted(head_bodies):
            if sorted(head_bodies[name]) == sorted(base_bodies.get(name, [])):
                continue
            if any(t["test_path"] == path and names_match(name, t["name"]) for t in tests):
                say(f"oracle: changed test {path}: {name}")
            elif path in guard_reason:
                say(f"oracle: changed test {path}: {name} (unchanged_guards: {guard_reason[path]})")
            else:
                say(f"BLOCKED: oracle: changed test {name} is not in the plan ({path})")
                blocked = True
    if blocked:
        return 2
    if unread:
        say(f"UNVERIFIED: oracle: inconclusive (test names are not read in {'; '.join(unread)}: "
            "a hunk there names no test of the spec)")
        return 3
    if outside:
        say(f"UNVERIFIED: oracle: inconclusive (a change outside every test — a helper, fixture, setUp or "
            f"module-level line — that names no test of the spec: {'; '.join(outside)}; it can change what an "
            "existing test checks: name it in the plan or list the file in unchanged_guards)")
        return 3
    return 0


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="oracle.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base", help="the base sha the diff is taken from")
    parser.add_argument("--spec", required=True, help="path of ORACLE.json")
    parser.add_argument("--head", default="HEAD", help="the commit under gate (default HEAD)")
    parser.add_argument("--compile-red", choices=("warn", "block"), default="block",
                        help="what a test that does not compile against the base means (default block; warn only "
                             "when .aas/config says oracle_compile_red: warn)")
    parser.add_argument("--pass-env", action="append", default=[], metavar="NAME",
                        help="also pass this variable to setup and cmd (repeatable)")
    parser.add_argument("--allow-credential-env", action="store_true",
                        help="allow a --pass-env name that looks like a credential (only after a `decision:` line)")
    parser.add_argument("--deps-from", metavar="DIR",
                        help="the task's worktree ($WT) where a human ran the install: its node_modules, Pods, "
                             "vendor/bundle and .venv are linked, read-only, into the oracle's worktrees")
    parser.add_argument("--rerun", choices=("always", "flaky"), default="always",
                        help="the second green run on HEAD: always (default), or only on a flaky signal, the second "
                             "green then due from mutate --auto's unmutated baseline")
    return parser.parse_args(argv)


def blob(root, commit, path):
    """The blob hash of `path` at `commit`, or None when it is not there."""
    done = subprocess.run(["git", "--literal-pathspecs", "rev-parse", "--verify", "-q", f"{commit}:{path}"],
                          cwd=root, capture_output=True)
    return done.stdout.decode().strip() if done.returncode == 0 else None


def compile_symbols(out):
    """The unknown symbols a compile_red output names, in order; None when a compiler diagnostic of it names no
    unknown symbol (a type error, a syntax error, a missing file or package: not a new API) or none is named."""
    lines, names = plain_lines(out), []
    for i, line in enumerate(lines):
        if not (any(rx.search(line) for rx in COMPILE_DIAG) or matches(COMPILE_RED, line)):
            continue
        if any(rx.search(line) for rx in COMPILE_SUMMARY):
            continue
        found = None
        for rx in UNKNOWN_SYMBOL:
            m = rx.search(line)
            if m:
                found = next(g for g in m.groups() if g)
                break
        if found is None and JAVA_CANNOT_FIND.search(line):
            for later in lines[i + 1:i + 5]:                  # javac: the source line, the caret, then `symbol:`
                m = JAVA_SYMBOL_LINE.match(later)
                if m:
                    found = m.group(1)
                    break
        if found is None:
            return None
        names.append(found)
    return names or None


def added_symbols(root, base, head, files):
    """{name: path}: the top-level public declarations (gate_receipt.py's SIGNATURES, the rule of
    $EV/signatures-derived.txt) on the lines this diff adds to `files`, less every name a removed line of those files
    declares (a moved or changed declaration is not new). {} when gate_receipt.py does not import."""
    try:
        import gate_receipt  # noqa: E402  (imported here only: it imports this module on its own use)
        signatures = gate_receipt.SIGNATURES
    except Exception:  # noqa: BLE001 — no derivation, no exemption (the compile_red stays as it is)
        return {}
    added, removed = {}, set()
    for path in sorted(files):
        diff = git("diff", "-U0", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", base, head, "--",
                   path, cwd=root)
        for line in diff.split("\n"):
            if line.startswith(("+++", "---")) or not line[:1] in ("+", "-"):
                continue
            text = line[1:]
            for pattern, top in signatures:
                m = pattern.match(text)
                if m and not (top and text[:1].isspace()):
                    name = next(g for g in m.groups() if g)
                    if line[0] == "+":
                        added.setdefault(name, path)
                    else:
                        removed.add(name)
                    break
    return {name: path for name, path in added.items() if name not in removed}


def new_symbol_red(test, out, added):
    """{name: path} when the reverted-tree output of `test` is a compile_red caused only by symbols this diff adds
    (`added`, from added_symbols) to files of a compiled language, and the test itself is in one; else None."""
    if not test["test_path"].endswith(COMPILED_EXT):
        return None
    names = compile_symbols(out)
    if not names or any(n not in added or not added[n].endswith(COMPILED_EXT) for n in names):
        return None
    return {n: added[n] for n in names}


def new_symbol_proof(test, files, candidates, tree, base, head, clean, timeout, env):
    """The mutation proof of a new-symbol compile red, on the HEAD tree (set up, `clean` its state after setup): in
    each of `files`, a mechanical mutant (mutate --auto's, at most AUTO_MAX per file, picked as there) that this
    test kills, and that it passes again on the unmutated tree. Return ([`<path>:<line> <op>`, …], None) or
    (None, why not)."""
    ac = test.get("ac_ref") or "red"
    by_ac, proofs = {ac: [test]}, []
    for path in sorted(files):
        mine = candidates.get(path) or []
        if not mine:
            return None, f"no mechanical mutant in {path}"
        chosen = pick_mutants({path: mine}, AUTO_MAX)
        hit = None
        for i, mutant in enumerate(chosen, 1):
            label = f"{test['name']}: new-symbol mutant {i}/{len(chosen)} {path}:{mutant['line']} {mutant['op']}"
            entry = {"file": path, "line": mutant["line"], "op": mutant["op"], "killed_by": [],
                     "result": "inconclusive"}
            try:
                kills = auto_one(entry, mutant, tree, base, by_ac, [ac], timeout, env, label,
                                 lambda: restore_state(tree, head, clean, keep=path))
                problem = put_back(tree, head, mutant, clean)
            except Unclean as err:
                return None, str(err)
            if kills and not problem:
                problem = recheck_kills(entry, kills, by_ac, tree, head, clean, timeout, env, label)
            if problem:
                return None, problem
            say(f"  {label}: " + ("killed" if entry["result"] == "killed" else entry["result"]))
            if entry["result"] == "killed":
                hit = mutant
                break
        if hit is None:
            return None, f"{test['name']} killed none of the {len(chosen)} mutant(s) tried in {path}"
        proofs.append(f"{path}:{hit['line']} {hit['op']}")
    return proofs, None


# A test result a build tool replayed from its cache instead of running the test (go test, bazel, gradle).
CACHE_REPLAY = [
    re.compile(r"^ok\s+\S+\s+\(cached\)"),                                  # go test
    re.compile(r"\(cached\)\s+PASSED\b"),                                     # bazel test
    re.compile(r"^> Task \S*test\S* (?:UP-TO-DATE|FROM-CACHE)\s*$", re.I),       # gradle, a test task
    re.compile(r"^\d+ actionable tasks?: (?!.*\bexecuted\b)"),                 # gradle, no task executed
]


def rerun_env(env):
    """The environment of the second HEAD run: Go's test cache off (`-count=1` in GOFLAGS; a `-count` on the
    command line still wins, and a go command that has no such flag ignores it)."""
    env = dict(os.environ if env is None else env)
    env["GOFLAGS"] = (env.get("GOFLAGS", "") + " -count=1").strip()
    return env


def cache_replay(out):
    """The first output line that shows a cached test result rather than a run, or None."""
    for line in plain_lines(out):
        if any(rx.search(line.strip()) for rx in CACHE_REPLAY):
            return line.strip()
    return None


def runtime_syntax_error(name, out):
    """True when the only COMPILE_RED sign of a failed run is a SyntaxError raised inside a test that ran and failed
    by name: a test failure, not a build or load error."""
    return (re.search(r"SyntaxError", out) is not None
            and not matches([p for p in COMPILE_RED if p != r"SyntaxError"], out)
            and not matches(LOAD_ERROR, out) and not ran_no_tests(out)
            and (matches(SOME_TESTS, out) or re.search(r"(?m)^\s*(?:#|ℹ)\s*(?:tests|fail) [1-9]\d*\s*$", out))
            and failure_line(name, out) is not None)


def build_failed_run(name, code, out):
    """A run that exits non-zero with a build or import error (compile red / the mutant does not build)."""
    return code != 0 and matches(COMPILE_RED, out) and not runtime_syntax_error(name, out)


def head_problem(name, code, out):
    """Why one run of `name` on the HEAD tree is not green, as (detail, reason); None when it is green by name."""
    if code is None or killed(code):
        why = "timeout" if code is None else f"killed by a signal, exit {code}"
        return f"not green on HEAD ({why})", f"is not green on HEAD: {why}"
    if ran_no_tests(out):
        return f"the command ran no test on HEAD (exit {code})", "0 tests ran"
    if code != 0:
        return f"not green on HEAD (exit {code})", f"is not green on HEAD: exit {code}"
    if not named(name, out):
        return "exit 0 on HEAD but the runner output does not name this test", "not found in the runner output"
    return None


# A flaky signal: what makes a test's second run on a tree worth its time. In the test's code or its cmd: a clock,
# a sleep or timer, randomness, threads, the network, a shared temp path, a retry or flaky marker. In a run's output:
# a retry, timeout, leak or race message.
FLAKY_CODE = re.compile(
    r"(?i:\b(?:u?sleep|nanosleep|setTimeout|setInterval|setImmediate|requestAnimationFrame|waitFor\w*|wait_for\w*|"
    r"eventually|retry\w*|retries|flaky|rerun\w*|random\w*|randint|randrange|shuffle\w*|uuid\w*|faker|"
    r"SecureRandom|arc4random\w*|thread\w*|multiprocessing|goroutine|tokio|spawn\w*|executor\w*|DispatchQueue|"
    r"socket\w*|localhost|urlopen|urllib|requests|httpx|axios|fetch|URLSession|HttpClient|fixedClock|useFakeTimers|"
    r"timeout|deadline|perf_counter|monotonic|currentTimeMillis|nanoTime|time\.time|time\.now|time\.since|"
    r"datetime\.(?:now|utcnow|today)|date\.today|Date\.now|Instant\.now|LocalDate(?:Time)?\.now|Clock\.|"
    r"DispatchTime\.now|ProcessInfo|getenv|environ|process\.env)\b)|new Date\(\s*\)|Date\(\s*\)|\bgo\s+func\b|"
    r"127\.0\.0\.1|https?://|/tmp/")
FLAKY_OUTPUT = re.compile(r"(?i)\b(?:flaky|rerun\w*|retr(?:y|ied|ying|ies)|timed? ?out|timeout|deadline exceeded|"
                          r"open handles?|did not exit|leak\w*|ResourceWarning|unclosed|data race|race condition|"
                          r"unhandled\s*promise\s*rejection|UnhandledPromiseRejection|not wrapped in act)\b")


def sensitive_globs(main_checkout):
    """The `timing_sensitive_tests:` globs of the main checkout's .aas/config ([] without it)."""
    try:
        text = open(os.path.join(main_checkout or "", ".aas", "config"), encoding="utf-8").read()
    except OSError:
        return []
    found = [m.group(1) for m in (re.match(r"\s*timing_sensitive_tests\s*:(.*)$", l) for l in text.splitlines()) if m]
    return [g.strip() for v in found for g in v.split(",") if g.strip()]


def flaky_in_code(test, root, head, globs):
    """Why `test` may be flaky before it runs: timing_sensitive_tests names it (its name or its last part, as the
    gate's retry rule), or its cmd, or its definition on HEAD (the whole test file when the definition cannot be
    found), holds a FLAKY_CODE marker. None otherwise."""
    import fnmatch
    name = test["name"]
    last = re.split(r"::|[.#/]", name)[-1]
    if any(fnmatch.fnmatchcase(name, g) or fnmatch.fnmatchcase(last, g) for g in globs):
        return "timing_sensitive_tests names it"
    m = FLAKY_CODE.search(test["cmd"])
    if m:
        return f"its cmd holds `{m.group(0)}`"
    text = file_at(root, head, test["test_path"])
    bodies = test_bodies(test["test_path"], text) or {}
    code = "\n".join(b for n, found in bodies.items() if names_match(n, name) for b in found) or text
    m = FLAKY_CODE.search(code)
    return f"its test code holds `{m.group(0)}`" if m else None


def flaky_in_run(out, secs, timeout):
    """Why one run's output or time is a flaky signal (a FLAKY_OUTPUT message, or over half the timeout), or None."""
    m = FLAKY_OUTPUT.search("\n".join(plain_lines(out)))
    if m:
        return f"its output says `{m.group(0)}`"
    return f"it took {int(secs)}s, over half the {int(timeout)}s timeout" if secs * 2 >= timeout else None


def timed_run(cmd, cwd, timeout, label, env):
    """run(), and the seconds it took."""
    started = time.monotonic()
    code, out = run(cmd, cwd, timeout, label, env)
    return code, out, time.monotonic() - started


def oracle(args, timeout, setup, tests, guards, production_paths, root, work, env):
    reverted_tree, head_tree = os.path.join(work, "reverted"), os.path.join(work, "head")
    base = git("rev-parse", "--verify", f"{args.base}^{{commit}}", cwd=root).strip()
    head = git("rev-parse", "--verify", f"{args.head}^{{commit}}", cwd=root).strip()

    git("worktree", "add", "--detach", reverted_tree, head, cwd=root)
    main_checkout = main_root(root)
    if copy_local_files(main_checkout, reverted_tree):
        return 2
    try:
        reverted, locks, changed_tests, touched = revert_production(reverted_tree, base, head, root, production_paths)
    except Blocked as err:
        say(f"BLOCKED: oracle: {err}")
        return 2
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
    code = unlisted_tests(root, base, head, changed_tests, tests, guards)
    if code:
        return code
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
    if copy_local_files(main_checkout, head_tree):
        return 2
    say(f"oracle: {len(reverted)} production file(s) put back to base: {', '.join(reverted[:5])}"
        + (f" (+ {len(locks)} lockfile(s))" if locks else ""))

    def set_up(label, tree):
        """Run `setup` in `tree`; 0, or 3 after an UNVERIFIED line."""
        if not setup:
            return 0
        code, out = run(setup, tree, timeout, f"setup on the {label} tree", env)
        if code == 0:
            return 0
        why = "timeout" if code is None else f"exit {code}"
        print(f"  setup on the {label} tree: {why}\n{tail(out)}")
        print(f"UNVERIFIED: oracle: inconclusive (setup failed on {label} tree: {why})")
        return 3

    # Two phases, never interleaved: setup(reverted) and every test's runs on the reverted tree, then, only when
    # that whole phase holds, setup(HEAD) and every test on HEAD. A resource outside the worktrees (an app
    # installed on an emulator, a local database or port) then always holds the build of the phase being tested.
    if set_up("reverted", reverted_tree):
        return 3
    # --rerun flaky: the second green run on HEAD only on a flaky signal (flaky_in_code, flaky_in_run); otherwise
    # mutate --auto's unmutated baseline of the same test on the same head is the second green (the gate checks it).
    globs = sensitive_globs(main_checkout) if args.rerun == "flaky" else []
    in_code = {t["name"]: flaky_in_code(t, root, head, globs) if args.rerun == "flaky" else None for t in tests}
    compile_red = False
    new_symbols, added = {}, None   # test name -> {symbol: file} of a compile_red caused only by new symbols
    for test in tests:
        name, cmd, red_signal = test["name"], test["cmd"], test["red_signal"]

        code, out = run(cmd, reverted_tree, timeout, f"{name}: run 1 on the reverted tree", env)
        if code is None:
            print(f"  {name}: timed out on the reverted tree\n{tail(out)}")
            print("UNVERIFIED: oracle: inconclusive (timeout on reverted tree)")
            return 3
        if killed(code):
            print(f"  {name}: killed by a signal on the reverted tree (exit {code})\n{tail(out)}")
            print("UNVERIFIED: oracle: inconclusive (killed by a signal on reverted tree)")
            return 3
        # A failed build or import is compile red even when the runner then reports 0 tests collected.
        # A command that exits 0 is never compile red, whatever its output says.
        build_failed = build_failed_run(name, code, out)
        if not build_failed and ran_no_tests(out):
            print(f"  {name}: the command ran no test on the reverted tree (exit {code})\n{tail(out)}")
            print(f"UNVERIFIED: oracle: inconclusive (0 tests ran for {name})")
            return 3
        if code == 0:
            print(f"  {name}: still passes without the production change\n{tail(out)}")
            print(f"BLOCKED: oracle: vacuous test — {name} still passes after reverting production changes")
            return 2
        if build_failed:
            print(f"  {name}: compile_red on the reverted tree (exit {code})")
            if added is None:
                added = added_symbols(root, base, head, [p for p in reverted if p.endswith(COMPILED_EXT)])
            symbols = new_symbol_red(test, out, added)
            if symbols:
                new_symbols[name] = symbols
                print(f"  {name}: the build fails only on symbols this diff adds: "
                      + ", ".join(f"{n} ({p})" for n, p in symbols.items()))
            else:
                compile_red = True
        else:
            if red_signal not in out:
                print(f"  {name}: red (exit {code}) but the output lacks the planned red_signal\n{tail(out)}")
                print(f"BLOCKED: oracle: red_reason_mismatch — {name} fails for a reason the plan did not state")
                return 2
            verdict = not_failing_by_name(name, out, code, "run 1")
            if verdict:
                return verdict
            code2, out2 = run(cmd, reverted_tree, timeout, f"{name}: run 2 on the reverted tree", env)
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
            if passed_line(name, out2) and not failure_line(name, out2):
                print(f"  {name}: the command failed on rerun, but this test passed\n{tail(out2)}")
                print(f"BLOCKED: oracle: changed test is flaky — {name} failed on base once, then passed on rerun")
                return 2
            verdict = not_failing_by_name(name, out2, code2, "run 2")
            if verdict:
                return verdict
            print(f"  {name}: red on reverted tree (exit {code}, red_signal found, failed by name)")

    if set_up("HEAD", head_tree):
        return 3
    head_clean = tree_state(head_tree) if new_symbols and not compile_red else None
    for test in tests:
        name, cmd = test["name"], test["cmd"]
        # One run on HEAD, a second one on a flaky signal; a test that is not green either time is not proven green.
        signal_ = "--rerun always" if args.rerun == "always" else in_code[name]
        for attempt in (1, 2):
            which = "run on the HEAD tree" if attempt == 1 else "run 2 on the HEAD tree"
            if attempt == 2:
                if not signal_:
                    break
                if args.rerun == "flaky":
                    say(f"  {name}: flaky signal ({signal_}): run 2 on the HEAD tree")
                # The rerun must execute the test. Go's test cache is turned off through GOFLAGS; a
                # build tool whose cache only the command line can turn off must carry its flag.
                flag = cache_flag(cmd)
                if flag:
                    print(f"  {name}: green on the first HEAD run; the rerun could replay that cached result "
                          f"(the command lacks {flag})")
                    print(f"UNVERIFIED: oracle: inconclusive ({name}: the HEAD rerun may be a cache replay; give "
                          f"the test command {flag})")
                    return 3
            code3, out3, secs = timed_run(cmd, head_tree, timeout, f"{name}: {which}",
                                          env if attempt == 1 else rerun_env(env))
            problem = head_problem(name, code3, out3)
            if attempt == 1 and not problem and args.rerun == "flaky":
                signal_ = signal_ or flaky_in_run(out3, secs, timeout)
            replay = cache_replay(out3) if attempt == 2 and not problem else None
            if replay:
                print(f"  {name}: the second HEAD run replayed a cached result: {replay}\n{tail(out3)}")
                print(f"UNVERIFIED: oracle: inconclusive ({name}: the HEAD rerun was a cache replay, not a run; "
                      "give the test command a flag that turns the test cache off)")
                return 3
            if problem and attempt == 1:
                print(f"  {name}: {problem[0]}\n{tail(out3)}")
                why = f"0 tests ran for {name}" if problem[1] == "0 tests ran" else f"{name} {problem[1]}"
                print(f"UNVERIFIED: oracle: inconclusive ({why})")
                return 3
            if problem:
                print(f"  {name}: green on the first HEAD run, then {problem[0]} on the second\n{tail(out3)}")
                print(f"UNVERIFIED: oracle: inconclusive ({name} is flaky on HEAD — green once, then "
                      f"{problem[1]} on the rerun)")
                return 3
        if signal_:
            print(f"  {name}: green on HEAD (twice)")
        else:
            print(f"  {name}: green on HEAD (once; no rerun: no flaky signal)")
            say(f"oracle: single green run: {name} — second green from the mutation baseline required")

    proven_new = []
    if new_symbols and not compile_red:
        # Each new-symbol compile red is proven by a kill in every file that declares one of its symbols.
        problem = restore_state(head_tree, head, head_clean)
        candidates = auto_candidates(root, base, head, production_paths) if not problem else {}
        for test in tests:
            symbols = new_symbols.get(test["name"])
            if not symbols:
                continue
            proofs, why = (None, problem) if problem else new_symbol_proof(
                test, set(symbols.values()), candidates, head_tree, base, head, head_clean, timeout, env)
            if not proofs:
                print(f"  {test['name']}: the build fails only on new symbols, but no mutation proof: {why}")
                compile_red = True
                break
            proven_new.append(test["name"])
            say(f"oracle: red: compile (new symbols: {', '.join(symbols)}) — {test['name']}, killed mutant(s) "
                f"{'; '.join(proofs)}")

    if compile_red:
        if args.compile_red == "block":
            print("BLOCKED: oracle: compile_red — the changed tests do not build against the base")
            return 2
        print("warning: oracle: compile_red; behavioral_red_unproven")
        return 0
    print(f"oracle: red_green=proven ({len(tests)} test(s), each red without the change and green with it"
          + (f"; red: compile (new symbols) for {', '.join(proven_new)}" if proven_new else "") + ")")
    return 0


# ---- mutate: the mutation check of one AC ------------------------------------------------------

class Refused(Exception):
    """The mutation patch or the request is refused (exit 2)."""


class Unclean(Exception):
    """mutate --auto: the shared worktree cannot be put back to its clean state (exit 3)."""


FORBIDDEN_HEADERS = ("new file mode", "deleted file mode", "old mode", "new mode", "rename from", "rename to",
                     "copy from", "copy to", "similarity index", "dissimilarity index", "Binary files",
                     "GIT binary patch")
# A test command whose build tool may replay a cached result of the unmutated code, and the flag that stops it.
BUILD_CACHE = [
    (re.compile(r"(?:^|[\s;&|(/])(?:gradlew|gradle)(?:\.bat)?(?=\s|$|[;&|)])"),
     re.compile(r"(?:^|\s)--(?:rerun-tasks|no-build-cache)(?=\s|$|[;&|)])"), "--rerun-tasks"),
    (re.compile(r"(?:^|[\s;&|(/])(?:bazel|bazelisk)(?=\s|$|[;&|)])"),
     re.compile(r"(?:^|\s)--nocache_test_results(?=\s|$|[;&|)])"), "--nocache_test_results"),
]
FAIL_WORD = re.compile(r"(?i)(?<![\w-])(?:fail(?:ed|s|ure)?|error(?:ed)?|not ok)(?![\w-])|[✕✗✘×●❌]|\[E\]")
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
NUMBERED = re.compile(r"^\s*\d+\)\s")
# A list heading: PHPUnit "There was 1 failure:", "2 tests triggered 2 warnings:", RSpec "Failures:", "Pending: (...)".
LIST_HEADER = re.compile(r"(?i)^\s*(?:there (?:was|were) \d+ (?P<kind>.+?)|\d+ tests? triggered \d+ (?P<issue>.+?)"
                         r"|(?P<rspec>failures|pending))\s*:(?:\s*\(.*\))?\s*$")
FAILING_LIST = re.compile(r"(?i)^(?:phpunit )?(?:failures?|errors?)$")
PASS_WORD = re.compile(r"(?i)(?<![\w-])pass(?:ed|es)?(?![\w-])|(?<![\w-])(?<!not )ok(?![\w-])|[✓✔]")


def parse_patch(text):
    """{path: [hunk]} of a unified diff. A hunk: {"start": old start line, "old": [...], "new": [...],
    "removed": [old line numbers], "old_eof": bool, "new_eof": bool, "old_count": n, "added": [added lines],
    "added_at": [old lines before each added line]} (`*_eof`: that side ends without a newline).
    Raises Refused on anything but in-place edits of text files."""
    files, path, old_path, hunk, left_old, left_new, last = {}, None, None, None, 0, 0, None
    started = False
    for raw in text.split("\n"):
        if hunk is not None and (left_old or left_new) and raw[:1] in (" ", "-", "+", ""):
            kind, body = (raw[:1] or " "), raw[1:]
            if kind in " -":
                if not left_old:
                    raise Refused(f"{path}: a hunk has more old lines than its heading counts")
                if kind == "-":
                    hunk["removed"].append(hunk["start"] + len(hunk["old"]))
                hunk["old"].append(body)
                left_old -= 1
            if kind in " +":
                if not left_new:
                    raise Refused(f"{path}: a hunk has more new lines than its heading counts")
                if kind == "+":
                    hunk["added_at"].append(len(hunk["old"]))   # old lines before this added line
                    hunk["added"].append(body)
                hunk["new"].append(body)
                left_new -= 1
            last = kind
            continue
        if raw.startswith("\\"):
            if hunk is None or last is None:
                raise Refused("a `\\ No newline` marker outside a hunk")
            if last in " -":
                hunk["old_eof"] = True
            if last in " +":
                hunk["new_eof"] = True
            continue
        if hunk is not None and (left_old or left_new):
            raise Refused(f"{path}: a hunk ends before the line counts of its heading")
        last = None
        if raw.startswith(FORBIDDEN_HEADERS):
            raise Refused(f"the patch creates, deletes, renames or changes the mode of a file, or is binary: {raw[:60]!r}")
        if raw.startswith("--- "):
            old_path, path, hunk, started = header_path(raw), None, None, True
        elif raw.startswith("+++ ") and started and path is None:
            path = header_path(raw)
            if old_path is None or path is None:
                raise Refused("the patch creates or deletes a file")
            if path != old_path:
                raise Refused(f"the patch renames {old_path} to {path}")
            if path in files:
                raise Refused(f"{path} appears twice in the patch")
            files[path] = []
        elif raw.startswith("@@"):
            found = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", raw)
            if not found or path is None:
                raise Refused(f"a hunk heading outside a file or not readable: {raw[:60]!r}")
            left_old = 1 if found.group(2) is None else int(found.group(2))
            left_new = 1 if found.group(4) is None else int(found.group(4))
            hunk = {"start": int(found.group(1)), "old": [], "new": [], "removed": [], "old_eof": False,
                    "new_eof": False, "old_count": left_old, "added_at": [], "added": []}
            files[path].append(hunk)
        elif not started or raw.startswith(("diff --git ", "index ")) or not raw.strip():
            continue                                          # preamble, file headings, blank lines
        else:
            raise Refused(f"a line outside any hunk: {raw[:60]!r} (give plain `git diff` output)")
    if hunk is not None and (left_old or left_new):
        raise Refused(f"{path}: the last hunk ends before the line counts of its heading")
    if not files or not any(files.values()):
        raise Refused("the patch changes no file")
    return files


def task_files(root, base, head, production_paths):
    """{path: set of HEAD line numbers the task added or changed} for the production files the task adds or modifies.
    Returns (that map, {path: why it may not be mutated} for the other files the task touches)."""
    allowed, other = {}, {}
    raw = git("diff", "--name-status", "--no-renames", "-z", base, head, cwd=root).split("\0")
    for i in range(0, len(raw) - 1, 2):
        status, path = raw[i][0], raw[i + 1]
        if status not in "AM":
            continue
        if path in production_paths:
            allowed[path] = set()                         # production by the plan, whatever its extension
        elif is_test(path):
            other[path] = "a test file"
        elif is_lock(path):
            other[path] = "a lockfile"
        elif is_neutral(path):
            other[path] = "a doc or neutral file (list it in production_paths if it is production)"
        else:
            allowed[path] = set()
    for path in allowed:
        diff = git("diff", "-U0", "--no-color", "--no-ext-diff", "--no-renames", base, head, "--", path, cwd=root)
        for found in re.finditer(r"(?m)^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", diff):
            start, count = int(found.group(1)), 1 if found.group(2) is None else int(found.group(2))
            allowed[path].update(range(start, start + count))
    return allowed, other


def deletions(root, base, head, paths):
    """{path: {HEAD line the removed lines followed (0 = top): [removed lines]}} of the deletion-only hunks of
    base..head in `paths`. A hunk whose removed lines are all blank or comments is left out."""
    found = {}
    for path in sorted(paths):
        diff = git("diff", "-U0", "--no-color", "--no-ext-diff", "--no-renames", base, head, "--", path, cwd=root)
        current = None
        for line in diff.split("\n"):
            head_line = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", line)
            if head_line:
                current = None
                if head_line.group(2) == "0":
                    current = found.setdefault(path, {}).setdefault(int(head_line.group(1)), [])
            elif current is not None and line.startswith("-") and not line.startswith("--- "):
                current.append(line[1:])
        for after, lines in list(found.get(path, {}).items()):
            if all(not text.strip() or is_comment(text) for text in lines):
                del found[path][after]
        if path in found and not found[path]:
            del found[path]
    return found


def apply_patch(tree, files, allowed, other, removed_blocks=None):
    """Check every hunk against the task's lines and HEAD's text, then write the mutated files into `tree`.

    A hunk that removes no line passes only as a re-insert: its added lines, all at one place, are exactly the
    lines one deletion-only hunk of the task removed (`removed_blocks`, from deletions()), at that place."""
    removed_blocks = removed_blocks or {}
    for path, hunks in files.items():
        if path not in allowed:
            raise Refused(f"{path}: {other.get(path, 'a file this task does not add or modify')} — "
                          "a mutation changes production code the task added or changed")
        target = os.path.join(tree, path)
        if os.path.islink(target) or not os.path.isfile(target):
            raise Refused(f"{path}: not a regular file on HEAD")
        with open(target, "rb") as handle:
            content = handle.read().decode("utf-8", "surrogateescape")
        lines = content.split("\n")
        final_nl = content.endswith("\n") or content == ""
        if final_nl:
            lines.pop()
        end = 0
        for hunk in sorted(hunks, key=lambda h: h["start"]):
            start = hunk["start"]
            at = hunk["at"] = start if hunk["old_count"] == 0 else start - 1   # index of the first old line
            where = f"{path}: the hunk at line {start}"
            if not hunk["removed"]:
                spots = set(hunk["added_at"])
                after = at + (hunk["added_at"][0] if hunk["added_at"] else 0)
                block = removed_blocks.get(path, {}).get(after)
                if len(spots) != 1 or block is None or hunk["added"] != block or hunk["old_eof"] != hunk["new_eof"]:
                    raise Refused(f"{where} removes no line; a mutation replaces a line the task added or changed, "
                                  "or puts back exactly the lines a deletion-only hunk of the task removed, "
                                  "where they were")
            stray = [n for n in hunk["removed"] if n not in allowed[path]]
            if stray:
                raise Refused(f"{where} changes line {stray[0]}, which the task did not add or change")
            if hunk["old"] == hunk["new"] and hunk["old_eof"] == hunk["new_eof"]:
                raise Refused(f"{where} changes nothing")
            if at < end:
                raise Refused(f"{where} overlaps the hunk before it")
            stop = at + len(hunk["old"])
            if lines[at:stop] != hunk["old"]:
                raise Refused(f"{where}: its old side is not HEAD's text at those line numbers")
            if (hunk["old_eof"] or hunk["new_eof"]) and stop != len(lines):
                raise Refused(f"{where}: a `No newline` marker on a hunk that does not end the file")
            if stop == len(lines) and hunk["old_eof"] != (not final_nl):
                raise Refused(f"{where}: its old side is not HEAD's text at the end of the file")
            end = stop
        for hunk in sorted(hunks, key=lambda h: -h["start"]):
            at = hunk["at"]
            if at + len(hunk["old"]) == len(lines):
                final_nl = not hunk["new_eof"]
            lines[at:at + len(hunk["old"])] = hunk["new"]
        text = "\n".join(lines) + ("\n" if final_nl and lines else "")
        with open(target, "wb") as handle:
            handle.write(text.encode("utf-8", "surrogateescape"))
    changed = set(git("diff", "--name-only", "-z", cwd=tree).split("\0")) - {""}
    if changed != set(files):
        raise Refused(f"the patch leaves the tree unchanged or changes other files ({', '.join(sorted(changed)) or 'none'})")


def cache_flag(cmd):
    """The flag `cmd` lacks so that its build tool cannot replay a cached test result, or None."""
    for tool, flag_rx, flag in BUILD_CACHE:
        if tool.search(cmd) and not flag_rx.search(cmd):
            return flag
    return None


def title_rx(name):
    """The test's whole title on a line: see "By name" in the docstring."""
    return re.compile(r"(?<![\w-])" + re.escape(name)
                      + r"(?=$|[^\w\s.-]|\.(?!\w)|[ \t]+(?:[^\w\s]|(?i:fail|pass|error|ok\b|not ok|skip|with data set)))")


def plain_lines(out):
    return [ANSI.sub("", line) for line in out.splitlines()]


def named(name, out):
    title = title_rx(name)
    return any(title.search(line) for line in plain_lines(out))


def failure_line(name, out):
    """The first line of `out` that names `name` as failed, or None; None also when a line names it as passed."""
    title, found, kind = title_rx(name), None, None
    for line in plain_lines(out):
        header = LIST_HEADER.match(line)
        if header:
            kind = header.group("kind") or header.group("issue") or header.group("rspec")
            continue
        at = title.search(line)
        if not at:
            continue
        rest = line[:at.start()] + " " + line[at.end():]
        failed = FAIL_WORD.search(rest) or (NUMBERED.match(line) and (kind is None or FAILING_LIST.match(kind)))
        if PASS_WORD.search(rest) and not FAIL_WORD.search(rest):
            return None                                    # the test itself passed: never a kill
        if failed and not PASS_WORD.search(rest) and found is None:
            found = line.strip()
    return found


def passed_line(name, out):
    """The first line of `out` that names `name` with a pass mark and no failure mark, or None."""
    title = title_rx(name)
    for line in plain_lines(out):
        at = title.search(line)
        if at:
            rest = line[:at.start()] + " " + line[at.end():]
            if PASS_WORD.search(rest) and not FAIL_WORD.search(rest):
                return line.strip()
    return None


def not_failing_by_name(name, out, code, which):
    """On the reverted tree: 0 when a line of `out` names `name` as failed (failure_line, as mutate's kill rule),
    else print why and return the exit code: 2 when a line names it as passed (another test failed the command:
    the planned test is vacuous), 3 when no line names it as failed."""
    if failure_line(name, out):
        return 0
    if passed_line(name, out):
        print(f"  {name}: {which} on the reverted tree exited {code}, but this test passed: "
              f"{passed_line(name, out)}\n{tail(out)}")
        print(f"BLOCKED: oracle: vacuous test — {name} passed after reverting production changes "
              "(another test failed the command)")
        return 2
    print(f"  {name}: red (exit {code}) but no runner line names this test as failed\n{tail(out)}")
    print(f"UNVERIFIED: oracle: inconclusive ({name} not shown failing in the runner output of {which})")
    return 3


def parse_mutate_args(argv):
    parser = argparse.ArgumentParser(prog="oracle.py mutate", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", required=True, help="the base sha the task's diff is taken from")
    parser.add_argument("--spec", required=True, help="path of ORACLE.json")
    parser.add_argument("--ac", help="the AC whose tests must kill the mutant, e.g. AC-2 (with --patch)")
    parser.add_argument("--patch", help="the mutation, a unified diff against HEAD (with --ac)")
    parser.add_argument("--auto", action="store_true",
                        help="a mechanical mutant on every mutable site of the changed lines; run every AC on each")
    parser.add_argument("--workers", type=int, metavar="N",
                        help="with --auto: mutants run in N isolated worktrees at once (default min(4, CPUs))")
    parser.add_argument("--budget", type=float, default=AUTO_BUDGET, metavar="SECS",
                        help=f"with --auto: no mutant starts after SECS of mutant runs (default {AUTO_BUDGET})")
    parser.add_argument("--out", help="with --auto: where the JSON result is written ($EV/mutation-auto.json)")
    parser.add_argument("--tests", metavar="FILE",
                        help="with --auto: the guard tests, a JSON list of {\"name\", \"cmd\"} ($G/guard-tests.json)")
    parser.add_argument("--head", default="HEAD", help="the commit under gate (default HEAD)")
    parser.add_argument("--pass-env", action="append", default=[], metavar="NAME",
                        help="also pass this variable to setup and cmd (repeatable)")
    parser.add_argument("--allow-credential-env", action="store_true",
                        help="allow a --pass-env name that looks like a credential (only after a `decision:` line)")
    parser.add_argument("--deps-from", metavar="DIR",
                        help="the task's worktree ($WT) where a human ran the install (as for the oracle)")
    args = parser.parse_args(argv)
    if args.auto and (args.ac or args.patch or not args.out):
        parser.error("--auto takes --out and neither --ac nor --patch")
    if (args.tests or args.workers is not None or args.budget != AUTO_BUDGET) and not args.auto:
        parser.error("--tests, --workers and --budget go with --auto")
    if (args.workers is not None and args.workers < 1) or not args.budget > 0:
        parser.error("--workers takes a whole number of at least 1, --budget a positive number of seconds")
    if not args.auto and (not args.ac or not args.patch or args.out):
        parser.error("give --ac and --patch, or --auto with --out")
    return args


def mutate(args, timeout, setup, tests, production_paths, root, work, env):
    ac = args.ac
    mine = [t for t in tests if t.get("ac_ref") == ac]
    if not mine:
        raise Refused(f"ORACLE.json has no red->green test with ac_ref {ac}")
    try:
        patch = open(args.patch, encoding="utf-8", errors="surrogateescape").read()
    except OSError as err:
        raise Refused(f"cannot read the patch {args.patch}: {err.strerror}")
    files = parse_patch(patch)
    base = git("rev-parse", "--verify", f"{args.base}^{{commit}}", cwd=root).strip()
    head = git("rev-parse", "--verify", f"{args.head}^{{commit}}", cwd=root).strip()
    allowed, other = task_files(root, base, head, production_paths)
    tree = os.path.join(work, "mutant")
    git("worktree", "add", "--detach", tree, head, cwd=root)
    apply_patch(tree, files, allowed, other, deletions(root, base, head, allowed))
    say(f"oracle: mutation of {ac} applied to {', '.join(sorted(files))}")
    if copy_local_files(main_root(root), tree):
        raise Refused("worktree_copy_files refused")
    if setup:
        code, out = run(setup, tree, timeout, "setup on the mutated tree", env)
        if code != 0:
            why = "timeout" if code is None else f"exit {code}"
            print(f"  setup on the mutated tree: {why}\n{tail(out)}")
            print(f"mutation: {ac} inconclusive (setup failed: {why})")
            return 3
    unclear, broken = [], []
    for test in mine:
        name = test["name"]
        code, out = run(test["cmd"], tree, timeout, f"{name}: run on the mutated tree", env)
        if code is None or killed(code):
            unclear.append(f"{name}: {'timeout' if code is None else f'killed, exit {code}'}")
            print(f"  {name}: timed out or killed on the mutated tree\n{tail(out)}")
            continue
        line = failure_line(name, out) if code != 0 else None
        if line:
            print(f"  {name}: {line}")
            print(f"mutation: {ac} killed by {name}")
            return 0
        if code != 0 and matches(COMPILE_RED, out):
            broken.append(name)
            print(f"  {name}: the mutated code does not build (exit {code})\n{tail(out)}")
        elif ran_no_tests(out):
            unclear.append(f"0 tests ran for {name}")
            print(f"  {name}: the command ran no test (exit {code})\n{tail(out)}")
        elif code != 0:
            unclear.append(f"{name} exited {code} but no failure line names it")
            print(f"  {name}: exit {code}, no output line names it as failed\n{tail(out)}")
        else:
            print(f"  {name}: still passes with the mutation")
    if broken:
        raise Refused(f"the mutation does not build ({', '.join(broken)}): pick another mutation")
    cached = sorted({flag for flag in (cache_flag(t["cmd"]) for t in mine) if flag})
    if cached:
        print(f"mutation: {ac} inconclusive — build cache may replay the unmutated result; "
              f"give the test command {' / '.join(cached)}")
        return 3
    if unclear:
        print(f"mutation: {ac} inconclusive ({'; '.join(unclear)})")
        return 3
    print(f"mutation: {ac} survived")
    return 1


# ---- mutate --auto: mechanical mutants over every AC -------------------------------------------

AUTO_MAX = 12                                            # mutants per file of a new-symbol compile-red proof
AUTO_BUDGET = 1200                                       # seconds of mutant runs of mutate --auto
WORD_LOGIC = (".py", ".pyi", ".rb", ".ex", ".exs")       # files where `and`, `or`, `not` are operators
CMP = r"(?:(?<![<>=!])(?:===|!==|==|!=|<=|>=)(?![=>])|(?<=\s)[<>](?=\s))"
# (op label, pattern on the masked line, replacement of the match, files it applies to or None for every file)
OPERATORS = [
    ("== -> !=", re.compile(r"(?<![=!<>])===(?!=)"), "!==", None),
    ("!= -> ==", re.compile(r"(?<![=!<>])!==(?!=)"), "===", None),
    ("== -> !=", re.compile(r"(?<![=!<>])==(?!=)"), "!=", None),
    ("!= -> ==", re.compile(r"(?<![=!<>])!=(?!=)"), "==", None),
    ("< -> <=", re.compile(r"(?<=\s)<(?=\s)"), "<=", None),
    ("<= -> <", re.compile(r"(?<![<=])<=(?![=>])"), "<", None),
    ("> -> >=", re.compile(r"(?<=\s)>(?=\s)"), ">=", None),
    (">= -> >", re.compile(r"(?<![>=-])>=(?![=])"), ">", None),
    ("&& -> ||", re.compile(r"&&(?!=)"), "||", None),
    ("|| -> &&", re.compile(r"\|\|(?!=)"), "&&", None),
    ("and -> or", re.compile(r"(?<![\w.])and(?=\s)"), "or", WORD_LOGIC),
    ("or -> and", re.compile(r"(?<![\w.])or(?=\s)"), "and", WORD_LOGIC),
    ("true -> false", re.compile(r"(?<![\w.$])true(?![\w$])"), "false", None),
    ("false -> true", re.compile(r"(?<![\w.$])false(?![\w$])"), "true", None),
    ("true -> false", re.compile(r"(?<![\w.$])True(?![\w$])"), "False", None),
    ("false -> true", re.compile(r"(?<![\w.$])False(?![\w$])"), "True", None),
    ("remove !", re.compile(r"(?<![\w)\]}!?\"'`])!(?=[\w(!$@])"), "", None),
    ("remove not", re.compile(r"(?<![\w.])not\s+(?=[\w(\[{\"'-])"), "", WORD_LOGIC),
    # Arithmetic, binary only: a word, `)` or `]`, one space, the operator, one space (`a * b`, `n - 1`), so a
    # pointer, `**`, `++`, `+=`, a unary minus, a YAML or Markdown list dash and `import *` are never touched.
    ("* -> /", re.compile(r"(?<=[\w)\]] )\*(?= )"), "/", None),
    ("+ -> -", re.compile(r"(?<=[\w)\]] )\+(?= )"), "-", None),
    ("- -> +", re.compile(r"(?<=[\w)\]] )-(?= )"), "+", None),
]
# `return <expr>` -> `return <null>`, in languages where any return may be null at compile time or at run time.
NULL_OF = [((".py", ".pyi"), "None"), ((".rb", ".ex", ".exs", ".lua"), "nil"),
           ((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".php", ".java", ".kt", ".kts", ".cs",
             ".dart", ".groovy", ".scala"), "null")]
RETURN_WORD = re.compile(r"(?<![\w.$@])return(?=[ \t])")
# Literal returns (`return true|false`, `return <integer>`; a Rust tail literal) get a value mutant in these
# languages, where `return -> null` does not apply or does not build against a primitive result.
LITERAL_RETURN = (".go", ".rs", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx", ".swift", ".kt", ".kts",
                  ".java")
INT_LITERAL = re.compile(r"(-?)(\d+)(_?[iu](?:8|16|32|64|128|size)|[uU]?[lL]{0,2}|[lL]{1,2}[uU])")
# The maxima of the common integer types (i8/u8 … i64/u64): `return int +1` on one of them goes one down instead.
INT_TYPE_MAX = {(1 << b) - 1 for b in (7, 8, 15, 16, 31, 32, 63, 64)}
GO_ERROR_MAKER = [(re.compile(r'(?m)^[ \t]*(?:import[ \t]+)?"errors"[ \t]*(?://.*)?$'), 'errors.New("aas mutant")'),
                  (re.compile(r'(?m)^[ \t]*(?:import[ \t]+)?"fmt"[ \t]*(?://.*)?$'), 'fmt.Errorf("aas mutant")')]
NULL_WORDS = {"None", "null", "nil", "undefined", "NULL"}
INT_BESIDE_CMP = [re.compile(CMP + r"\s*(?P<num>-?\d+)(?![\w.])"), re.compile(r"(?<![\w.])(?P<num>-?\d+)\s*" + CMP)]


def line_mutants(path, text, body=None, number=None):
    """[(op, start, end, replacement)] for one production line, in column order, one per site and operator.
    With the file's lines (`body`) and this line's 1-based `number`, the mutants that need the file are added too:
    Go's `return nil -> error` and a Rust tail literal."""
    bare = code_only(path, text)
    if not bare.strip():
        return []
    found = []
    if body is not None and number:
        found += go_nil_mutants(path, text, bare, body, number) + rust_tail_mutants(path, text, bare, body, number)
    for op, rx, repl, exts in OPERATORS:
        if exts and not path.endswith(exts):
            continue
        for m in rx.finditer(bare):
            found.append((m.start(), op, m.start(), m.end(), repl))
    found += return_mutants(path, text, bare)
    for rx in INT_BESIDE_CMP:
        for m in rx.finditer(bare):
            digits = m.group("num")
            if digits.lstrip("-").startswith("0") and len(digits.lstrip("-")) > 1:
                continue                                   # an octal-looking literal
            value = int(digits)
            for op, new in (("int +1", value + 1), ("int -1", value - 1)):
                found.append((m.start("num"), op, m.start("num"), m.end("num"), str(new)))
    # A return mutant wins over the same edit under another name (`return true -> false` over `true -> false`).
    seen, result = {(start, end, repl) for _, op, start, end, repl in found if op.startswith("return ")}, []
    for _, op, start, end, repl in sorted(found):
        if op.startswith("return ") or (start, end, repl) not in seen:
            seen.add((start, end, repl))
            result.append((op, start, end, repl))
    return result


def literal_value_mutants(path, expr, start, end):
    """[(column, op, start, end, new)]: `return true -> false`, `return false -> true`, or `return int +1` (an
    integer literal plus one, its type suffix kept) for the literal `expr` at text[start:end], in LITERAL_RETURN
    languages; [] for anything else."""
    if not path.endswith(LITERAL_RETURN):
        return []
    if expr in ("true", "false"):
        flip = "false" if expr == "true" else "true"
        return [(start, f"return {expr} -> {flip}", start, end, flip)]
    m = INT_LITERAL.fullmatch(expr)
    if m and not (len(m.group(2)) > 1 and m.group(2).startswith("0")):      # an octal-looking literal stays
        value, suffix = int(m.group(1) + m.group(2)), m.group(3)
        bits = re.search(r"(\d+)$", suffix)
        cap = None
        if bits:
            cap = (1 << int(bits.group(1))) - 1 if "u" in suffix.lower() else (1 << (int(bits.group(1)) - 1)) - 1
        if value in INT_TYPE_MAX or (cap is not None and value >= cap):
            # +1 would not build (or would wrap) at a type's maximum: go one down instead
            return [(start, "return int -1", start, end, f"{value - 1}{suffix}")]
        return [(start, "return int +1", start, end, f"{value + 1}{suffix}")]
    return []


def return_spans(path, text, bare, strings=False):
    """[(start, end, code)] of every `return <expr>` whose whole expression is on this line: the expression up to
    a `;` or a trailing comment, with balanced brackets and not ending in an operator. The expression starts with
    code; with `strings`, one that starts with a string literal counts too."""
    hash_comment = path.endswith(HASH_LINE)
    spans = []
    for m in RETURN_WORD.finditer(bare):
        start = m.end()
        while start < len(text) and text[start] in " \t":
            start += 1
        if start >= len(text) or (bare[start] in " \t" and not (strings and text[start] in "\"'`")):
            continue                                   # nothing, a comment, or a string when strings are not asked
        semi = bare.find(";", start)
        end = semi if semi >= 0 else len(text)
        if semi < 0:                                   # a trailing comment is blank in `bare`: cut where it starts
            for k in range(start, len(text)):
                if not bare[k:].strip() and text[k:].lstrip().startswith(("#",) if hash_comment else ("//", "/*")):
                    end = k
                    break
        while end > start and text[end - 1] in " \t":
            end -= 1
        code = bare[start:end]
        if not text[start:end].strip() or code.rstrip()[-1:] in tuple("+-*/%&|=,.\\:?([{") or \
                any(code.count(a) != code.count(b) for a, b in ("()", "[]", "{}")):
            continue
        spans.append((start, end, code))
    return spans


STRING_LITERAL = re.compile(r'"(?:[^"\\\n]|\\.)+"')
# In the null languages where both quote kinds make a string (and JS/TS template literals with no `${`), a
# return of one non-empty string literal gets `return string -> empty` (its own quotes, emptied) instead of
# `return -> <null>`, which these returns never got (`return 'home'` had no mutant at all). C# and Scala are left
# out: their `'x'` is a char, and `''` would not build.
QUOTED_STRING_RETURN = (".py", ".pyi", ".rb", ".lua", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts",
                        ".php", ".dart", ".groovy")
QUOTED_LITERAL = re.compile(r'"(?:[^"\\\n]|\\.)+"|\'(?:[^\'\\\n]|\\.)+\'')
TEMPLATE_LITERAL = re.compile(r"`(?:[^`\\$\n]|\\.|\$(?!\{))+`")
TEMPLATE_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")


def quoted_string_return(path, expr):
    """True when `expr` is one non-empty string literal in a QUOTED_STRING_RETURN language: single or double quotes
    (no triple quote, no prefix such as f or r), or in JS/TS a template literal with no `${…}`."""
    if not path.endswith(QUOTED_STRING_RETURN):
        return False
    return bool(QUOTED_LITERAL.fullmatch(expr) or (path.endswith(TEMPLATE_EXT) and TEMPLATE_LITERAL.fullmatch(expr)))


BOOL_TOP = re.compile(CMP + r"|&&|\|\|")


def top_level(code):
    """`code` with everything inside (), [] or {} blanked: what is left is the expression's top level."""
    out, depth = [], 0
    for c in code:
        if c in ")]}":
            depth = max(depth - 1, 0)
        out.append(c if depth == 0 else " ")
        if c in "([{":
            depth += 1
    return "".join(out)


def value_mutants(path, expr, code, start, end):
    """In LITERAL_RETURN languages, the value mutant of a returned expression: literal_value_mutants for a literal;
    `return string -> empty` (`""`) for one non-empty string literal; `return negate` (`!(<expr>)`) for a boolean
    expression (a comparison, `&&` or `||` at its top level; not a `?:`, not several values). [] otherwise."""
    literal = literal_value_mutants(path, expr, start, end)
    if literal or not path.endswith(LITERAL_RETURN):
        return literal
    if STRING_LITERAL.fullmatch(expr):
        return [(start, "return string -> empty", start, end, '""')]
    top = top_level(code)
    if BOOL_TOP.search(top) and not re.search(r"[?,]", top):
        return [(start, "return negate", start, end, f"!({expr})")]
    return []


def return_mutants(path, text, bare):
    """[(column, op, start, end, new)] for each `return <expr>` of return_spans: `return -> <null>` where the
    language has one (NULL_OF); in LITERAL_RETURN languages a literal, string-literal or boolean expression gets
    its value_mutants instead (null does not build against a primitive or a non-null result)."""
    null = next((word for exts, word in NULL_OF if path.endswith(exts)), None)
    found = []
    quoted = path.endswith(QUOTED_STRING_RETURN)
    for start, end, code in return_spans(path, text, bare, strings=path.endswith(LITERAL_RETURN) or quoted):
        expr = text[start:end].strip()
        if quoted and quoted_string_return(path, expr):
            found.append((start, "return string -> empty", start, end, expr[0] * 2))
            continue
        if not code[:1].strip() and not STRING_LITERAL.fullmatch(expr):
            continue                                   # starts with a string but is more than one literal
        value = value_mutants(path, expr, code.strip(), start, end)
        if value:
            found += value
        elif null and expr not in NULL_WORDS:
            found.append((start, f"return -> {null}", start, end, null))
    return found


def go_nil_mutants(path, text, bare, body, number):
    """[(column, "return nil -> error", start, end, maker)] for the last `nil` of a Go `return` inside a top-level
    func whose signature (its one `func` line, ending in `{`) has `error` as its last result, the return's value
    count matching the results. The file must already import "errors" (errors.New) or "fmt" (fmt.Errorf), so the
    mutant builds without a new import. Anything less simple (a func literal on the way, a multi-line signature)
    gets no mutant."""
    if not path.endswith(".go"):
        return []
    maker = next((new for rx, new in GO_ERROR_MAKER if rx.search("\n".join(body))), None)
    if not maker:
        return []
    first_return = RETURN_WORD.search(bare)
    signature, after = None, bare[:first_return.start()] if first_return else bare
    for k in range(number - 2, -1, -1):
        line = body[k].rstrip("\r")
        code = code_only(path, line)
        if line.startswith(("func ", "func(")):
            signature = code.rstrip()
            break
        literal = re.search(r"(?<![\w.])func\b", code)
        if literal:                                    # a func literal on the way must close before this line
            tail = code[literal.start():] + after
            if tail.count("{") > tail.count("}"):
                return []
        after = code + after
    if not signature or not signature.endswith("{"):
        return []
    single = re.search(r"\)\s*error\s*\{$", signature)
    many = re.search(r"\)\s*\(([^()]*)\)\s*\{$", signature)
    results = [r.strip() for r in many.group(1).split(",")] if many else []
    found = []
    for start, end, code in return_spans(path, text, bare, strings=True):
        if re.search(r"(?<![\w.])func\b", bare[:start]):
            continue
        items, depth, last = [], 0, 0
        for k, c in enumerate(code):
            depth += (c in "([{") - (c in ")]}")
            if c == "," and depth == 0:
                items.append((last, k))
                last = k + 1
        items.append((last, len(code)))
        first, stop = items[-1]
        value = text[start + first:start + stop]
        if value.strip() != "nil":
            continue
        if not ((single and len(items) == 1) or
                (results and len(results) == len(items) and re.search(r"(?:^|\s)error$", results[-1]))):
            continue
        at = start + first + value.index("nil")
        found.append((at, "return nil -> error", at, at + 3, maker))
    return found


RUST_FN_OPEN = re.compile(r"^\s*(?:pub(?:\s*\([^)]*\))?\s+)?(?:(?:const|async|unsafe)\s+|extern\s+\S+\s+)*"
                          r"fn\s+\w+.*\{$")


def indent_of(line):
    return len(line) - len(line.lstrip(" \t"))


def rust_tail_mutants(path, text, bare, body, number):
    """[(column, op, start, end, new)] for a Rust tail literal (`true`, `false` or an integer, nothing else on the
    line) that is a function's value: the nearest less-indented line above opens the `fn` on that one line, and
    the next code line is its closing `}` at the `fn` line's indent. Anything less simple gets no mutant."""
    if not path.endswith(".rs"):
        return []
    expr = bare.strip()
    if not expr or not literal_value_mutants(path, expr, 0, 0):
        return []
    depth, opener, closer, fn_indent = indent_of(text), None, None, None
    for k in range(number - 2, -1, -1):
        line = body[k].rstrip("\r")
        if line.strip() and not is_comment(line) and indent_of(line) < depth:
            opener, fn_indent = code_only(path, line).rstrip(), indent_of(line)
            break
    for k in range(number, len(body)):
        line = body[k].rstrip("\r")
        if line.strip() and not is_comment(line):
            closer = line
            break
    if opener is None or not RUST_FN_OPEN.match(opener) or closer is None or closer.strip() != "}" or \
            indent_of(closer) != fn_indent:
        return []
    at = bare.index(expr)
    return literal_value_mutants(path, expr, at, at + len(expr))


def spread(items, count):
    """`count` items of `items`, evenly spaced, in their order."""
    if count >= len(items):
        return list(items)
    return [items[(i * len(items)) // count] for i in range(count)]


def auto_candidates(root, base, head, production_paths):
    """Every mechanical mutant of the task, as {path: [mutant]}; a mutant is {"file","line","op",...}."""
    allowed, _other = task_files(root, base, head, production_paths)
    per_file = {}
    for path, (after, removed) in blocks_of(deletions(root, base, head, allowed)):
        per_file.setdefault(path, []).append({"file": path, "line": after, "op": "reinsert", "rank": -1,
                                              "insert": removed})
    raw = git("diff", "--name-status", "--no-renames", "-z", base, head, cwd=root).split("\0")
    for i in range(0, len(raw) - 1, 2):
        status, path = raw[i][0], raw[i + 1]
        if status == "D" and (path in production_paths or not (is_test(path) or is_lock(path) or is_neutral(path))):
            per_file.setdefault(path, []).append({"file": path, "line": 0, "op": "reinsert", "rank": -1,
                                                  "restore": True})
    for path in sorted(allowed):
        text = file_at(root, head, path)
        # A Rust file's #[cfg(test)]-gated items (modules, test-only fns and consts) are test code: a mutant there
        # would be "killed" by the test it edits. One that cannot be read leaves every line a candidate.
        tests = rust_test_items(text.encode("utf-8", "surrogateescape")) if path.endswith(".rs") else []
        test_lines = set()
        for a, b in tests or []:
            first = text.encode("utf-8", "surrogateescape")[:a].count(b"\n") + 1
            last = text.encode("utf-8", "surrogateescape")[:b].count(b"\n") + 1
            test_lines.update(range(first, last + 1))
        body = text.split("\n")
        for number in sorted(allowed[path]):
            if number in test_lines or number > len(body):
                continue
            line = body[number - 1].rstrip("\r")
            if not line.strip() or is_comment(line):
                continue
            for rank, (op, start, end, repl) in enumerate(line_mutants(path, line, body, number)):
                per_file.setdefault(path, []).append({"file": path, "line": number, "op": op, "rank": rank,
                                                      "span": (start, end), "repl": repl})
    return per_file


def blocks_of(found):
    """[(path, (after, lines))] of deletions()' map, in order."""
    return [(path, (after, found[path][after])) for path in sorted(found) for after in sorted(found[path])]


def pick_mutants(per_file, limit=AUTO_MAX):
    """At most `limit` mutants: slots dealt over the files in turn; inside a file re-inserts first, then spread
    evenly over the lines, one operator per line before a second one. A file with a return mutant among its
    candidates always gets one: when none was picked, it is added as one slot more, over `limit` (gate.md: no
    return mutant means an AC patch must change a return value)."""
    quota, left = {path: 0 for path in per_file}, limit
    while left > 0:
        given = False
        for path in sorted(per_file):
            if left > 0 and quota[path] < len(per_file[path]):
                quota[path], left, given = quota[path] + 1, left - 1, True
        if not given:
            break
    chosen = []
    for path in sorted(per_file):
        ranks = sorted({m["rank"] for m in per_file[path]})
        take, picked = quota[path], []
        for rank in ranks:
            same = [m for m in per_file[path] if m["rank"] == rank]
            picked += spread(same, take - len(picked))
            if len(picked) >= take:
                break
        returns = [m for m in per_file[path] if m["op"].startswith("return ")]
        if returns and not any(m["op"].startswith("return ") for m in picked):
            picked.append(returns[0])               # one slot more: no operator or re-insert is given up for it
        chosen += sorted(picked, key=lambda m: (m["line"], m["rank"]))
    return chosen


def write_mutant(tree, base, mutant):
    """Apply one mutant inside `tree` (a worktree of HEAD). Return False when it changes nothing."""
    path = mutant["file"]
    target = os.path.join(tree, path)
    if mutant.get("restore"):
        git("checkout", base, "--", path, cwd=tree)
    else:
        if os.path.islink(target) or not os.path.isfile(target):
            return False
        with open(target, "rb") as handle:
            lines = [piece for piece in re.split(r"(?<=\n)", handle.read().decode("utf-8", "surrogateescape"))
                     if piece]
        if "insert" in mutant:
            at = mutant["line"]
            if at and at <= len(lines) and not lines[at - 1].endswith("\n"):
                lines[at - 1] += "\n"
            lines[at:at] = [text + "\n" for text in mutant["insert"]]
        else:
            line = lines[mutant["line"] - 1]
            start, end = mutant["span"]
            lines[mutant["line"] - 1] = line[:start] + mutant["repl"] + line[end:]
        with open(target, "wb") as handle:
            handle.write("".join(lines).encode("utf-8", "surrogateescape"))
    return bool(git("status", "--porcelain", "--", path, cwd=tree).strip())


def run_ac(ac, ac_tests, tree, timeout, env, label, between=None):
    """Run one AC's tests on a mutant until one kills it. Return ("killed", name) | ("survived", None) |
    ("inconclusive", why)."""
    unclear = []
    for test in ac_tests:
        name = test["name"]
        code, out = run(test["cmd"], tree, timeout, f"{label} {ac} {name}", env)
        problem = between() if between else None
        if problem:
            raise Unclean(problem)
        if code is None or killed(code):
            unclear.append(f"{name}: {'timeout' if code is None else f'killed, exit {code}'}")
        elif build_failed_run(name, code, out):
            unclear.append(f"{name}: the mutant does not build")
        elif code != 0 and failure_line(name, out):
            return "killed", name
        elif ran_no_tests(out):
            unclear.append(f"0 tests ran for {name}")
        elif code != 0:
            unclear.append(f"{name} exited {code} but no failure line names it")
    cached = sorted({flag for flag in (cache_flag(t["cmd"]) for t in ac_tests) if flag})
    if cached:
        unclear.append(f"build cache may replay the unmutated result; give the test command {' / '.join(cached)}")
    return ("inconclusive", "; ".join(unclear)) if unclear else ("survived", None)


GUARDS = "guards"                                        # the label of the --tests guard tests


def load_guard_tests(path):
    """The guard tests of --tests FILE: a JSON list of {"name", "cmd"}, each a non-empty string. Raises Refused."""
    try:
        data = json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise Refused(f"cannot read --tests {path}: {err}")
    if not isinstance(data, list) or not data:
        raise Refused("--tests must be a non-empty JSON list of {\"name\", \"cmd\"}")
    for i, test in enumerate(data, 1):
        if not isinstance(test, dict) or set(test) != {"name", "cmd"} or \
                not all(isinstance(test[k], str) and test[k].strip() for k in ("name", "cmd")):
            raise Refused(f"--tests entry {i} must be an object with exactly a non-empty name and cmd")
    return data


def tree_state(tree):
    """`git status --porcelain --ignored --untracked-files=all` of `tree` as a set of entries: tracked changes,
    every untracked file and every ignored file (each file of an ignored folder too)."""
    out = subprocess.run(["git", "status", "--porcelain", "-z", "--ignored", "--untracked-files=all"], cwd=tree,
                         capture_output=True, check=True).stdout
    return set(out.decode("utf-8", "surrogateescape").split("\0")) - {""}


def restore_state(tree, head, clean, keep=None):
    """Put `tree` back to the state `clean` (taken after setup, before the unmutated run): a new untracked or
    ignored file (a test's database, a cache, a report) is removed, a tracked file the run changed goes back to
    HEAD; `keep` (the mutated file, between two test runs of one mutant) is left alone. Return None, or why the
    tree still differs (then no later run can be trusted)."""
    new = {e for e in tree_state(tree) - clean if e[3:] != keep}
    if new:
        say(f"  put back in the shared worktree: {', '.join(sorted(e[3:] for e in new)[:5])}"
            + (f" (+{len(new) - 5} more)" if len(new) > 5 else ""))
    for entry in sorted(new, key=lambda e: -len(e)):
        path = entry[3:]
        target = os.path.normpath(os.path.join(tree, path))
        if not target.startswith(os.path.join(tree, "")):
            continue
        if entry[:2] in ("??", "!!"):
            if os.path.isdir(target) and not os.path.islink(target):
                shutil.rmtree(target, ignore_errors=True)
            elif os.path.lexists(target):
                os.remove(target)
        else:
            git("reset", "-q", "--", path, cwd=tree)
            if blob(tree, head, path) is not None:
                git("checkout", "--", path, cwd=tree)
                bump_mtime(target)
            elif os.path.lexists(target):
                os.remove(target)
    now = tree_state(tree)
    left = {e for e in now - clean if e[3:] != keep}
    lost = {e for e in clean - now if e[:2] not in ("??", "!!")}   # a tracked change setup made, now gone
    if left or lost:
        return f"the shared worktree is not clean after a run: {', '.join(sorted(e[3:] for e in left | lost)[:5])}"
    return None


_MTIME = [0]
_MTIME_LOCK = threading.Lock()


def bump_mtime(path):
    """Give `path` a modification time later than any this run set before, a whole second apart: a build or
    bytecode cache keyed on (mtime, size) can then never replay an earlier mutant (`==` -> `!=` keeps the size)."""
    if os.path.isfile(path) and not os.path.islink(path):
        with _MTIME_LOCK:
            stamp = max(int(time.time()), _MTIME[0] + 1)
            _MTIME[0] = stamp
        os.utime(path, (stamp, stamp))


def put_back(tree, head, mutant, clean):
    """Undo one mutant in the shared worktree: `git checkout -- <path>` (a re-inserted deleted file is removed),
    then restore_state() to the state taken after setup. Return None, or why the tree could not be made clean."""
    path = mutant["file"]
    target = os.path.join(tree, path)
    git("reset", "-q", "--", path, cwd=tree)
    if blob(tree, head, path) is not None:
        git("checkout", "--", path, cwd=tree)
    elif os.path.lexists(target):
        os.remove(target)
    bump_mtime(target)
    return restore_state(tree, head, clean)


def auto_baseline(by_ac, acs, tree, head, main_checkout, setup, timeout, env, tag=""):
    """Set up the one shared worktree (worktree_copy_files, then `setup`, once), take its state (`clean`), run
    every test once on the unmutated HEAD there and put the tree back to `clean`. Return (why a test is not green
    or the tree cannot be put back, or None; clean)."""
    if copy_local_files(main_checkout, tree):
        raise Refused("worktree_copy_files refused")
    if setup:
        code, out = run(setup, tree, timeout, f"setup on the unmutated HEAD (once, for every mutant){tag}", env)
        if code != 0:
            say(tail(out))
            return f"setup failed on the unmutated HEAD: {'timeout' if code is None else f'exit {code}'}", None
    clean = tree_state(tree)
    for ac in acs:
        for test in by_ac[ac]:
            code, out = run(test["cmd"], tree, timeout, f"unmutated HEAD {ac} {test['name']}{tag}", env)
            if code != 0 or ran_no_tests(out) or not named(test["name"], out):
                say(tail(out))
                return (f"{ac} {test['name']} is not green on the unmutated HEAD: "
                        + ("timeout" if code is None else f"exit {code}" if code else "0 tests ran or not named")), None
            problem = restore_state(tree, head, clean)
            if problem:
                return problem, None
    return None, clean


def recheck_kills(entry, kills, by_ac, tree, head, clean, timeout, env, label):
    """After a kill and put_back: run each killing test once more on the unmutated tree. It must pass, named;
    otherwise the failure came from state the run left (a database, a cache), not from the mutant, and the mutant
    is inconclusive. Return None, or why the tree could not be put back afterwards."""
    for ac, name in kills:
        test = next(t for t in by_ac[ac] if t["name"] == name)
        IN_MUTANT.on = True
        try:
            code, out = run(test["cmd"], tree, timeout, f"{label}: recheck {ac} {name} on the unmutated tree", env)
        finally:
            IN_MUTANT.on = False
        problem = restore_state(tree, head, clean)
        if code != 0 or ran_no_tests(out) or not named(name, out) or failure_line(name, out):
            say(f"  {label}: {ac} {name} is not green on the unmutated tree after the kill "
                f"({'timeout' if code is None else f'exit {code}'}): the kill is not counted\n{tail(out)}")
            entry["killed_by"], entry["result"] = [], "inconclusive"
            return problem
        if problem:
            return problem
    return None


def production_files(root, base, head, production_paths):
    """Every production file the task adds, modifies or deletes (the files mutants come from)."""
    allowed, _other = task_files(root, base, head, production_paths)
    files = set(allowed)
    raw = git("diff", "--name-status", "--no-renames", "-z", base, head, cwd=root).split("\0")
    for i in range(0, len(raw) - 1, 2):
        status, path = raw[i][0], raw[i + 1]
        if status == "D" and (path in production_paths or not (is_test(path) or is_lock(path) or is_neutral(path))):
            files.add(path)
    return sorted(files)


def order_mutants(per_file):
    """(every candidate of auto_candidates in file and line order, the indexes of that list in the order they start)
    — the time budget may stop the run before the last: the files in turn, one mutant each; inside a file its
    re-inserts, then its first return mutant, then by rank and line (one operator on every line before a second one
    on any)."""
    queues = {}
    for path in sorted(per_file):
        first_return = next((m for m in per_file[path] if m["op"].startswith("return ")), None)
        queues[path] = sorted(per_file[path], key=lambda m: (0 if m["rank"] < 0 else 1 if m is first_return else 2,
                                                             m["rank"], m["line"]))
    starts = []
    while any(queues.values()):
        for path in sorted(queues):
            if queues[path]:
                starts.append(queues[path].pop(0))
    shown = [m for path in sorted(per_file) for m in sorted(per_file[path], key=lambda m: (m["line"], m["rank"]))]
    at = {id(m): i for i, m in enumerate(shown)}
    return shown, [at[id(m)] for m in starts]


def confirm_kills(entry, kills, mutant, by_ac, tree, base, head, clean, timeout, env, label, credited):
    """After a parallel run: apply the mutant again in `tree`, alone (no other worker runs), and run its first
    killing test once, then each other killing test whose AC has no confirmed kill yet (`credited`, updated); a kill
    that does not repeat, or is not run again, is not counted. Then recheck_kills on the unmutated tree. Return
    None, or why the tree could not be put back."""
    confirmed = []
    if write_mutant(tree, base, mutant):
        bump_mtime(os.path.join(tree, mutant["file"]))
        for k, (ac, name) in enumerate(kills):
            if k and ac in credited:
                continue
            test = next(t for t in by_ac[ac] if t["name"] == name)
            IN_MUTANT.on = True
            try:
                verdict, detail = run_ac(ac, [test], tree, timeout, env, f"{label}: alone",
                                         lambda: restore_state(tree, head, clean, keep=mutant["file"]))
            finally:
                IN_MUTANT.on = False
            if verdict == "killed":
                confirmed.append((ac, name))
                credited.add(ac)
            else:
                say(f"  {label}: {ac} {name} does not kill it when run alone ({verdict}"
                    f"{': ' + detail if detail else ''}): the kill is not counted")
    problem = put_back(tree, head, mutant, clean)
    entry["killed_by"] = [ac for ac in entry["killed_by"] if any(ac == a for a, _ in confirmed)]
    if not entry["killed_by"]:
        entry["result"] = "inconclusive"
        return problem
    return problem or recheck_kills(entry, confirmed, by_ac, tree, head, clean, timeout, env, label)


def mutate_auto(args, timeout, setup, tests, production_paths, root, work, env):
    by_ac = {}
    for test in tests:
        if test.get("ac_ref"):
            by_ac.setdefault(test["ac_ref"], []).append(test)
    guard_tests = load_guard_tests(args.tests) if args.tests else []
    if not by_ac and not guard_tests:
        raise Refused("ORACLE.json has no red->green test with an ac_ref (give the guard tests with --tests)")
    base = git("rev-parse", "--verify", f"{args.base}^{{commit}}", cwd=root).strip()
    head = git("rev-parse", "--verify", f"{args.head}^{{commit}}", cwd=root).strip()
    acs = sorted(by_ac, key=lambda ac: [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", ac)])
    if guard_tests:
        by_ac[GUARDS] = guard_tests
        acs.append(GUARDS)
        say(f"oracle: guard tests (--tests): {', '.join(t['name'] for t in guard_tests)}")
    # Every mutable site of the changed production lines gets its mutant; the time budget, not a count, ends the run.
    chosen, run_order = order_mutants(auto_candidates(root, base, head, production_paths))
    budget = float(args.budget)
    workers = max(1, min(args.workers or min(4, os.cpu_count() or 1), len(chosen) or 1))
    say(f"oracle: auto mutants: {len(chosen)} (every mutable site of the changed production lines), ACs "
        f"{', '.join(acs)}; workers {workers}, budget {int(budget)}s")
    main_checkout = main_root(root)
    results = [{"file": m["file"], "line": m["line"], "op": m["op"], "killed_by": [], "result": "inconclusive"}
               for m in chosen]
    labels = [f"mutant {i}/{len(chosen)} {m['file']}:{m['line']} {m['op']}" for i, m in enumerate(chosen, 1)]
    trees, cleans = [], []
    if chosen:
        for k in range(workers):
            trees.append(os.path.join(work, "auto" if k == 0 else f"auto-{k + 1}"))
            git("worktree", "add", "--detach", trees[k], head, cwd=root)
        found = run_parallel(workers, lambda k: auto_baseline(by_ac, acs, trees[k], head, main_checkout, setup, timeout,
                                                              env, "" if workers == 1 else f" (worker {k + 1})"))
        for why, clean in found:
            if why:
                say(f"mutation: auto inconclusive ({why})")
                return 3
            cleans.append(clean)
    # Each test green, named, on the unmutated HEAD in every worktree: the second green run of an oracle test that
    # `oracle.py --rerun flaky` ran once on HEAD (the gate matches these lines).
    baseline = [{"ac": ac, "name": t["name"]} for ac in acs for t in by_ac[ac]] if chosen else []
    for item in baseline:
        say(f"mutation: baseline green: {item['ac']} {item['name']}")
    serial, ran, provisional, problems = workers == 1, [False] * len(chosen), {}, []
    lock, cursor, started = threading.Lock(), [0], time.monotonic()

    def one(k, i, alone=serial):
        """Mutant i in worker k's tree. Alone (no other worker runs): the kill recheck at once. Parallel: the kills
        stay provisional until confirm_kills. Return why the tree is not clean, or None."""
        mutant, entry, label, tree, clean = chosen[i], results[i], labels[i], trees[k], cleans[k]
        try:
            kills = auto_one(entry, mutant, tree, base, by_ac, acs, timeout, env, label,
                             lambda: restore_state(tree, head, clean, keep=mutant["file"]))
            problem = put_back(tree, head, mutant, clean)
        except Unclean as err:
            kills, problem = [], str(err)
            entry["killed_by"], entry["result"] = [], "inconclusive"
        if kills and not problem:
            if alone:
                problem = recheck_kills(entry, kills, by_ac, tree, head, clean, timeout, env, label)
            else:
                provisional[i] = kills
        return problem

    def worker(k):
        while not STOP.is_set():
            with lock:
                if cursor[0] >= len(chosen) or time.monotonic() - started >= budget:
                    return None
                i = run_order[cursor[0]]
                cursor[0] += 1
            ran[i] = True
            problem = one(k, i)
            if problem:
                problems.append(problem)
                STOP.set()
                return None
        return None

    if chosen:
        run_parallel(workers, worker)
        if problems:
            say(f"mutation: auto inconclusive ({problems[0]})")
            return 3
    if not serial:
        # Alone in worker 1's tree, in order: each kill of the parallel phase repeats (else it is not counted),
        # and a mutant left inconclusive (a timeout under load) runs again while the budget lasts.
        credited = set()
        for i in range(len(chosen)):
            entry, problem = results[i], None
            try:
                if i in provisional:
                    problem = confirm_kills(entry, provisional[i], chosen[i], by_ac, trees[0], base, head, cleans[0],
                                            timeout, env, labels[i], credited)
                elif ran[i] and entry["result"] == "inconclusive" and time.monotonic() - started < budget and \
                        any(re.search(r": (?:timeout|killed, exit)", why) for why in entry.get("_unclear", [])):
                    say(f"  {labels[i]}: inconclusive in the parallel phase; run again alone")
                    entry["killed_by"], entry["result"] = [], "inconclusive"
                    problem = one(0, i, alone=True)
            except Unclean as err:
                problem = str(err)
            if problem:
                say(f"mutation: auto inconclusive ({problem})")
                return 3
    # The one result line of each mutant, in index order (gate_receipt.py counts the kills from these lines).
    for i, entry in enumerate(results):
        entry.pop("_unclear", None)
        if not ran[i]:
            say(f"  {labels[i]}: not run — time budget {int(budget)}s spent")
        say(f"{labels[i]}: " + (f"killed by {','.join(entry['killed_by'])}" if entry["result"] == "killed"
                                else entry["result"]))
    per_ac = {ac: sum(1 for r in results if ac in r["killed_by"]) for ac in acs}
    per_file = {path: {kind: sum(1 for r in results if r["file"] == path and r["result"] == kind)
                       for kind in ("killed", "survived", "inconclusive")}
                for path in sorted(set(production_files(root, base, head, production_paths))
                                   | {r["file"] for r in results})}
    unkilled = sorted({(r["file"], r["line"]) for r in results if r["result"] != "killed"})
    unkilled = [f"{path}:{line}" for path, line in unkilled]
    data = {"base": base, "head": head, "mutants": results, "per_ac": per_ac, "per_file": per_file,
            "unkilled": unkilled, "budget": {"seconds": int(budget), "not_run": ran.count(False)},
            "baseline_green": baseline}
    body = (json.dumps(data, indent=1) + "\n").encode("utf-8")
    partial = args.out + ".partial"
    with open(partial, "wb") as handle:
        handle.write(body)
    os.replace(partial, args.out)
    for path, count in per_file.items():
        say(f"mutation file: {path} killed={count['killed']} survived={count['survived']} "
            f"inconclusive={count['inconclusive']}")
    for ac in acs:
        if not per_ac[ac] and ac != GUARDS:
            say(f"mutation: auto {ac} killed none — it needs mutate --patch")
    killed_count = sum(1 for r in results if r["result"] == "killed")
    say(f"mutation: auto {killed_count}/{len(results)} killed; "
        + ", ".join(f"{ac} {per_ac[ac]}" for ac in acs))
    if unkilled:
        say(f"UNVERIFIED: unkilled sites {' '.join(unkilled)}")
    say(f"mutation: auto json sha256 {hashlib.sha256(body).hexdigest()}")
    return 0


STOP = threading.Event()          # set when a worker's tree cannot be made clean, or on an interruption


def run_parallel(count, job):
    """job(k) for k in 0..count-1, each in its own thread (count 1: in this one); [results] in k order. The first
    exception of a job is raised here once every thread ended; an interruption of this thread (a signal) stops the
    others' runs first."""
    if count == 1:
        return [job(0)]
    out, errors = [None] * count, []

    def body(k):
        try:
            out[k] = job(k)
        except BaseException as err:          # noqa: B902 — handed to the main thread
            errors.append(err)
            STOP.set()

    threads = [threading.Thread(target=body, args=(k,), daemon=True) for k in range(count)]
    for thread in threads:
        thread.start()
    try:
        while any(t.is_alive() for t in threads):
            for thread in threads:
                thread.join(0.2)
    except BaseException:
        STOP.set()
        for proc in list(LIVE):
            kill_group(proc)
        for thread in threads:
            thread.join(10)
        raise
    if errors:
        raise errors[0]
    return out


def auto_one(entry, mutant, tree, base, by_ac, acs, timeout, env, label, between=None):
    """Apply one mutant in the shared `tree` and run every AC on it; fill entry's killed_by and result. Details are
    printed as indented lines; the caller puts the file back and prints the mutant's one result line."""
    if not write_mutant(tree, base, mutant):
        say(f"  {label}: the mutant changes nothing")
        return []
    bump_mtime(os.path.join(tree, mutant["file"]))
    unclear, kills = [], []
    for ac in acs:
        IN_MUTANT.on = True
        try:
            verdict, detail = run_ac(ac, by_ac[ac], tree, timeout, env, label, between)
        finally:
            IN_MUTANT.on = False
        if verdict == "killed":
            entry["killed_by"].append(ac)
            kills.append((ac, detail))
            say(f"  {label}: {ac} killed it ({detail})")
        elif verdict == "inconclusive":
            unclear.append(f"{ac}: {detail}")
            say(f"  {label}: {ac} inconclusive ({detail})")
    entry["result"] = "killed" if entry["killed_by"] else ("inconclusive" if unclear else "survived")
    entry["_unclear"] = unclear
    return kills


def main_mutate(argv):
    try:
        args = parse_mutate_args(argv)
    except SystemExit as stop:  # argparse: 0 after --help, 2 on a usage error
        return 0 if stop.code == 0 else 2
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass
    if not args.auto and not AC_ID.fullmatch(args.ac):
        print(f"refused: --ac {args.ac!r} is not an AC id such as AC-3")
        return 2
    if args.auto and not os.path.isdir(os.path.dirname(os.path.abspath(args.out))):
        print(f"refused: --out {args.out}: its folder does not exist")
        return 2
    try:
        timeout, setup, tests, _guards, production_paths = load_spec(args.spec)
        root = git("rev-parse", "--show-toplevel").strip()
        env, passed = clean_env(args.pass_env, args.allow_credential_env)
    except (SpecError, ValueError) as err:
        print(f"refused: {err}")
        return 2
    except (subprocess.CalledProcessError, OSError):
        print("refused: not inside a git repository")
        return 2
    say(f"oracle: env=clean passed={','.join(n if n in env else f'{n}(unset)' for n in passed) or 'none'}")
    if args.deps_from:
        try:
            deps_start(args.deps_from, root, args.head, env)
        except (SpecError, subprocess.CalledProcessError, OSError) as err:
            print(f"refused: {err}" if isinstance(err, SpecError) else f"refused: --deps-from {args.deps_from}: {err}")
            return 2
    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, on_signal)
    work = None
    try:
        sweep_stale(root)
        work = tempfile.mkdtemp(prefix="aas-oracle.")
        with open(os.path.join(work, "pid"), "w", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
        if args.auto:
            return cap_exit(mutate_auto(args, timeout, setup, tests, production_paths, root, work, env))
        return cap_exit(mutate(args, timeout, setup, tests, production_paths, root, work, env))
    except (Refused, SpecError) as err:
        print(f"refused: {err}")
        return 2
    except subprocess.CalledProcessError as err:
        detail = (err.stderr or b"").decode("utf-8", "replace").strip() or f"exit {err.returncode}"
        print(f"refused: git failed: {' '.join(str(a) for a in err.cmd[:4])}…: {detail}")
        return 2
    except Interrupted as stop:
        print(f"mutation: {'auto' if args.auto else args.ac} inconclusive (interrupted by signal {stop.signum})")
        return 3
    except DepsWritten as err:
        print(f"mutation: {'auto' if args.auto else args.ac} inconclusive (a run wrote into the dependency dirs "
              f"linked from --deps-from: {err})")
        return 3
    finally:
        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(signum, signal.SIG_IGN)
        unlink_deps()
        if work:
            for name in sorted(os.listdir(work)):
                if os.path.isdir(os.path.join(work, name)):
                    subprocess.run(["git", "worktree", "remove", "--force", os.path.join(work, name)], cwd=root,
                                   capture_output=True)
            shutil.rmtree(work, ignore_errors=True)
            subprocess.run(["git", "worktree", "prune"], cwd=root, capture_output=True)


def main(argv):
    if argv[:1] == ["mutate"]:
        return main_mutate(argv[1:])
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

    try:
        env, passed = clean_env(args.pass_env, args.allow_credential_env)
    except ValueError as err:
        print(f"oracle did not run: {err}", file=sys.stderr)
        return 1
    say(f"oracle: env=clean passed={','.join(n if n in env else f'{n}(unset)' for n in passed) or 'none'}")
    if args.deps_from:
        try:
            deps_start(args.deps_from, root, args.head, env)
        except (SpecError, subprocess.CalledProcessError, OSError) as err:
            print(f"oracle did not run: {err}" if isinstance(err, SpecError) else
                  f"oracle did not run: --deps-from {args.deps_from}: {err}", file=sys.stderr)
            return 1

    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, on_signal)
    work = None
    try:
        sweep_stale(root)
        work = tempfile.mkdtemp(prefix="aas-oracle.")
        with open(os.path.join(work, "pid"), "w", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
        return cap_exit(oracle(args, timeout, setup, tests, guards, production_paths, root, work, env))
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
    except DepsWritten as err:
        print(f"UNVERIFIED: oracle: inconclusive (a run wrote into the dependency dirs linked from --deps-from: {err})")
        return 3
    finally:
        # Cleanup must not be cut short by a second signal.
        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(signum, signal.SIG_IGN)
        unlink_deps()
        if work:
            for tree in (os.path.join(work, "reverted"), os.path.join(work, "head")):
                subprocess.run(["git", "worktree", "remove", "--force", tree], cwd=root, capture_output=True)
            shutil.rmtree(work, ignore_errors=True)
            subprocess.run(["git", "worktree", "prune"], cwd=root, capture_output=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
