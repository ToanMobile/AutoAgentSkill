#!/usr/bin/env python3
"""Gate step 4: which changed files are locked, at which tier, with which fingerprint.

Usage: locked_files.py <base-sha> [<head>] [--repo DIR] [--gate-file <path>]... [--production-path <path>]... [--json]
       locked_files.py --print-agent-paths
       locked_files.py --print-checkout-excludes

`--repo DIR` runs the script as if from DIR (default: the current directory),
so it can run from the main checkout against the task worktree: `<head>`
(default HEAD) and relative `--gate-file` paths are read there. A base..head
that changes nothing is refused (exit 1, `empty diff — run it in the task
worktree or pass --repo`): no task has an empty diff.

`--gate-file` names a file (or directory) the gate commands rely on: a script
the test command runs, a Makefile. Such a file is human-tier whatever its
name. The path is taken relative to the current directory (DIR with `--repo`),
then relative to the repository root; it must exist on the base or the head.

`--production-path` (repeatable) is an entry of the plan's `production_paths`,
relative to the repository root: that file is production code even though its
name looks like a test (`PodSpec.java`, `internal/spec/parser.go`). It only
overrides the test definition; every other pattern still applies. Each one is
printed back as a `production path: <path>` line, so the gate can tell which
list a saved output was produced with.

Prints one line per locked change:
    <tier> <status> <path> <blob-hash> — <reason>
Tiers: human (no agent may approve), hard (consensus PASS of two independent
reviewers), soft (review PASS). The printed set is the lock fingerprint: an
approval is valid for exactly these lines.

Every pattern matches at any depth of the tree and, except for the test
definition, without regard to letter case. Locked for every status, add
included: sensitive paths, control files, secret-scanner files, runner
configuration (test selection included: `.mocharc*`, `.rspec`, `*.xctestplan`,
`bunfig.toml`, `pytest.toml`, `vitest.workspace.*`, `ava.config.*`, `.nycrc*`,
`.c8rc*`, `cucumber.js`/`.y*ml`/`.json`, `jasmine.json`, `karma*.conf.js`,
`dart_test.yaml`, `*.runsettings` …), manifests (version catalogs `*.versions.toml`,
`pnpm-workspace.yaml`, `Directory.Packages.props`, `Directory.Build.props`/
`.targets`, `Pipfile`, `build.sbt`, `*.gemspec`, `mix.exs`, `constraints*.txt`,
and the install hooks and settings `.pnpmfile.cjs`, `.yarnrc.yml` included;
`.npmrc` is a human-tier control file) and
dependency lockfiles (LOCKFILES: `package-lock.json`, `npm-shrinkwrap.json`,
`pnpm-lock.yaml`, `yarn.lock`, `bun.lockb`, `bun.lock`, `deno.lock`,
`Cargo.lock`, `go.sum`, `go.work.sum`, `poetry.lock`, `uv.lock`, `pdm.lock`,
`Pipfile.lock`, `Gemfile.lock`, `composer.lock`, `Podfile.lock`,
`Package.resolved`, `Cartfile.resolved`, `gradle.lockfile`,
`buildscript-gradle.lockfile`, `gradle/dependency-locks/*.lockfile`,
`packages.lock.json`, `pubspec.lock`, `mix.lock`, `flake.lock`, `conan.lock`,
`.terraform.lock.hcl`, `Brewfile.lock.json`, any other `*.lock`, `*.lock.hcl`,
`*.lock.json`;
hard tier like the manifest beside them, reason `dependency lockfile`: a
lockfile-only edit changes what the build installs), agent configuration, a
file that carries an `aaf:allow(` marker on the base or on the head, a gate
file, a symlink or a submodule; and, human tier like the
secret-scanner files, a SAST configuration or ignore file (`.semgrep.y*ml`,
`.semgrep/**`, `.semgrepignore`, `.bandit`, `bandit.y*ml`, `.bandit.y*ml`,
`.gosec*`, `config/brakeman.ignore`, `config/brakeman.yml`): weakening it
silences the scan for every later change. An existing test or test-data
file is locked when it is modified, deleted or renamed; adding a new one is
free. The reason of such a line says what the change does to existing lines:
`existing test, additions only` (soft; only when every added block starts at
the top level or with a new declaration), `existing test, lines added inside
an existing body after base line(s) <n>; counts as lines changed or removed`
(soft; an indented statement added into an existing function, class or
fixture, e.g. `want = value` in a helper), `existing test, lines changed or
removed` (soft), or, when a changed or removed line holds an assertion
(`assert`, `expect(`, `XCTAssert`, `#expect`, `should`, `require.`, `t.Fatal`,
`verify(` …) or declares a test (`@Test`, `#[test]`, `def test`, `func Test`,
`it(` …), `existing test, assertion or test case changed or removed at base
line(s) <n>, …` (hard; a deleted test counts every such line). The tier rules
of the plan read that difference.

`--print-agent-paths` prints the agent-instruction patterns as git exclude
pathspecs, one per line (`:(exclude,glob,icase)**/CLAUDE.md`), and exits 0.
`--print-checkout-excludes` prints the same lines followed by the sensitive
paths (`.env*`, `*.pem`, `secrets/**` …) in the same form: the exclusion list
of the review checkouts of reviewers.md, so neither agent instructions nor a
tracked secret is ever written into a reviewer's checkout.

Exit codes: 0 no locked change, 3 locked changes present, 1 usage or git error
(a `--production-path` that is not a clean repo-relative path, a `--repo` that
is not inside a git work tree, an empty diff included).
"""
import argparse
import fnmatch
import json
import os
import posixpath
import re
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# The one definition of "test file" of the gate (_paths.py, shared with static_check.py and oracle.py); the names
# stay here as aliases for importers (gate_receipt.py, check_plan.py). The Maestro workspace configuration
# (MAESTRO_CONFIG) is runner configuration (RUNNER), not a flow, so not a test.
from _paths import MAESTRO_CONFIG, TEST_DATA_DIRS, TEST_DIRS, is_test  # noqa: E402,F401

SENSITIVE = [
    ".env*", "*.pem", "*.p12", "*.jks", "*.keystore", "id_rsa*", "credentials*.json", "secrets/**",
    "*.mobileprovision", "*.provisionprofile", "google-services.json", "GoogleService-Info.plist",
]
SCANNER = [".gitleaks.toml", ".gitleaksignore", ".trufflehog.yml", ".trufflehog.yaml", ".secrets.baseline"]
# SAST configuration and ignore files: human tier, as SCANNER (a weaker rule set silences every later scan).
SAST = [".semgrep.y*ml", ".semgrep/**", ".semgrepignore", ".bandit", "bandit.y*ml", ".bandit.y*ml", ".gosec*",
        "config/brakeman.ignore", "config/brakeman.yml"]
# Agent hook and settings files: what an agent CLI runs on its own. Never editable, even when the request names one.
AGENT_HOOKS = [
    ".claude/settings*.json", ".claude/hooks/**", ".agents/hooks.json", ".agent/hooks.json",
    ".gemini/settings*.json", ".codex/config*", ".cursor/hooks*", ".cursor/hooks/**", ".grok/config*",
    ".grok/settings*", ".grok/sandbox.toml", ".grok/requirements.toml", ".grok/hooks*", ".grok/hooks/**",
    ".grok/plugins/**",
]
# CI definitions: done_check.py verifies the report's `CI:` line against this list.
CI = [
    ".github/workflows/**", ".github/actions/**", "action.yml", "action.yaml", ".gitlab-ci.yml", ".circleci/**",
    "Jenkinsfile", "azure-pipelines.yml", "bitbucket-pipelines.yml", ".buildkite/**",
]
HUMAN = [".autofactory/**", ".aas/**"] + CI + [
    ".mcp.json", ".npmrc", ".gitattributes", ".gitmodules", ".adb-allowlist", ".adb-denylist",
    # Who must review, and what the editor, the shell or git runs on its own.
    "CODEOWNERS", ".envrc", ".vscode/tasks.json", ".husky/**", ".githooks/**", ".pre-commit-config.*",
    "lefthook*.y*ml", ".lefthook*.y*ml", ".lintstagedrc*", "lint-staged.config.*", ".overcommit.yml",
    # Dependency bots: they open and merge changes on their own.
    ".github/dependabot.y*ml", "renovate.json*", ".renovaterc*",
] + AGENT_HOOKS
RUNNER = [
    "jest.config.*", "vitest.config.*", "pytest.ini", "conftest.py", "tox.ini", "setup.cfg", "phpunit.xml*",
    "karma.conf.*", "playwright.config.*", "cypress.config.*", "tsconfig*.json", "gradlew", "settings.gradle*",
    "gradle/wrapper/**", "gradle.properties", "buildSrc/**", "Makefile",
    "GNUmakefile", "Dockerfile*", "docker-compose*.y*ml", "noxfile.py", "Taskfile.y*ml", "justfile", ".justfile",
    ".coveragerc", ".maestro/config.y*ml",
    # What lint, format and type checks mean.
    "eslint.config.*", ".eslintrc*", ".golangci.*", ".flake8", "ruff.toml", ".ruff.toml", "mypy.ini", ".mypy.ini",
    ".pylintrc", "pylintrc", ".rubocop.yml", "clippy.toml", ".clippy.toml", "rustfmt.toml", ".rustfmt.toml",
    "biome.json", "biome.jsonc", ".prettierrc*", "prettier.config.*", ".stylelintrc*", "stylelint.config.*",
    ".swiftlint.yml", ".swiftformat", "detekt*.yml", "checkstyle*.xml",
    # The toolchain and the build that produce what the tests run against.
    ".cargo/config", ".cargo/config.toml", "rust-toolchain*", "babel.config.*", ".babelrc*", "vite.config.*",
    "webpack.config.*", "rollup.config.*",
    # r9 (SA M7): what selects the tests a "full" run executes (a narrowed spec/skip list narrows every later run).
    ".mocharc*", ".rspec", ".rspec-local", "*.xctestplan", "bunfig.toml", "pytest.toml", ".pytest.toml",
    "vitest.workspace.*", "vitest.projects.*", "ava.config.*", ".nycrc*", ".c8rc*", "cucumber.js", "cucumber.cjs",
    "cucumber.mjs", "cucumber.json", "cucumber.y*ml", "jasmine.json", "karma.config.*", "karma*.conf.js",
    "dart_test.yaml", "*.runsettings", ".config/nextest.toml",
]
# Dependency lockfiles: the exact versions (and hashes) a build installs. A lockfile-only edit changes the supply chain
# as much as a manifest edit does, so they are locked like the manifests (hard tier, every status). The one list of
# the skill: gate_receipt.py's LOCKFILES and is_lockfile() read it from here (DEP area, not production code).
LOCKFILES = [
    "package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "bun.lockb", "bun.lock",
    "deno.lock", "Cargo.lock", "go.sum", "go.work.sum", "poetry.lock", "uv.lock", "pdm.lock", "Pipfile.lock",
    "Gemfile.lock", "composer.lock", "Podfile.lock", "Package.resolved", "Cartfile.resolved", "gradle.lockfile",
    "buildscript-gradle.lockfile", "gradle/dependency-locks/*.lockfile", "packages.lock.json", "pubspec.lock",
    "mix.lock", "flake.lock", "conan.lock", ".terraform.lock.hcl", "Brewfile.lock.json",
    "*.lock",   # any other `<name>.lock`: gate_receipt.py and static_check.py read it as a lockfile too
    "*.lock.hcl", "*.lock.json",   # r9 (SA m7): Terraform provider pins, Homebrew bundle pins and the like
]
MANIFEST = [
    "Cargo.toml", "package.json", "build.rs", "build.gradle*", "pyproject.toml", "requirements*.txt",
    "setup.py", "go.mod", "Podfile", "Package.swift", "pom.xml", "Gemfile", "composer.json", "pubspec.yaml",
    "*.csproj", "*.versions.toml",  # version catalogs: gradle/libs.versions.toml and its siblings
    # r9 (SA m7): more manifests and dependency pins, and the package managers' install hooks and settings
    # (`.pnpmfile.cjs` runs code on install, `.yarnrc.yml` picks the registry and the yarn binary).
    "pnpm-workspace.yaml", "Directory.Packages.props", "Directory.Build.props", "Directory.Build.targets",
    "*.fsproj", "*.vbproj", "Pipfile", "build.sbt", "*.gemspec", "mix.exs", "constraints*.txt", "Brewfile",
    "deno.json", "deno.jsonc", ".pnpmfile.cjs", ".yarnrc.yml", ".yarnrc", ".bunfig.toml",
] + LOCKFILES
# The one list of files an agent CLI loads as instructions. Locked here; left out of every review checkout
# (`--print-agent-paths`, reviewers.md).
AGENT = [
    "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENT.md", "GEMINI.md", "GROK.md", ".cursorrules",
    ".windsurfrules", ".clinerules", ".github/copilot-instructions.md", ".aider.conf.yml", ".mcp.json",
    ".claude/**", ".agents/**", ".agent/**", ".gemini/**", ".codex/**", ".opencode/**", ".grok/**", ".cursor/**",
    ".windsurf/**", ".clinerules/**", ".continue/**", ".github/instructions/**",
]
ALLOW_MARK = b"aaf:allow("
# A line of an existing test that checks something or declares a test. Changing or removing one is hard tier.
ASSERTION = re.compile("|".join([
    r"\bassert", r"\brefute", r"XCTAssert", r"XCTFail", r"#expect\b", r"#require\b", r"\bexpect\w*\s*\(",
    r"\bshould", r"\bis_expected\b", r"\brequire\.", r"\bt\.(?:Errorf?|Fatalf?|Fail|FailNow)\b", r"\bfail\s*\(",
    r"\bverify\s*\(", r"\.raises\b", r"@Test\b", r"#\[(?:\w+::)?test\b", r"\bfunc\s+Test", r"\bdef\s+test",
    r"\b(?:it|test\w*|specify)\s*\(",
]), re.IGNORECASE)
# The first significant line of an added block that starts a new member rather than a statement in an existing body.
DECLARATION = re.compile(
    r"^\s*(?:@|#\[|(?:export\s+)?(?:async\s+)?(?:def|func|fun|function|class|object|struct|impl|enum|interface|"
    r"protocol|extension|describe|context|module)\b|(?:public|private|protected|internal|static|override|open|final)\b"
    r"|(?:it|test\w*|specify|describe|context)\s*\()")
COMMENT = re.compile(r"^\s*(?://|/\*|\*|--|#(?!\[))")
SHOWN_LINES = 20  # line numbers named on one locked.txt line; the rest are counted


def git(*args, stdin=None):
    return subprocess.run(["git", *args], check=True, capture_output=True, input=stdin).stdout


def text(raw):
    return raw.decode("utf-8", "surrogateescape")


def matches(path, patterns):
    """True when a pattern matches the path at any depth, ignoring case.

    `dir/**` matches every file under a directory `dir` anywhere in the tree;
    any other pattern matches the last segments of the path.
    """
    parts = path.lower().split("/")
    for pattern in patterns:
        segs = pattern.lower().split("/")
        if segs[-1] == "**":
            head = segs[:-1]
            for i in range(len(parts) - len(head)):
                if all(fnmatch.fnmatchcase(parts[i + j], head[j]) for j in range(len(head))):
                    return True
        elif len(segs) <= len(parts):
            tail = parts[len(parts) - len(segs):]
            if all(fnmatch.fnmatchcase(tail[j], segs[j]) for j in range(len(segs))):
                return True
    return False


def changes(base, head):
    """Yield (old_mode, new_mode, new_blob, status, old_path, new_path)."""
    fields = text(git("diff", "--raw", "-z", "-M", "--no-abbrev", base, head, "--")).split("\0")
    i = 0
    while i < len(fields) and fields[i]:
        meta = fields[i].lstrip(":").split()
        status = meta[4][0]
        if status in "RC":
            yield meta[0], meta[1], meta[3], status, fields[i + 1], fields[i + 2]
            i += 3
        else:
            yield meta[0], meta[1], meta[3], status, fields[i + 1], fields[i + 1]
            i += 2


def marked_objects(specs):
    """The `<rev>:<path>` specs whose blob contains an allow marker."""
    marked = set()
    if not specs:
        return marked
    out = git("cat-file", "--batch", stdin="".join(s + "\n" for s in specs).encode("utf-8", "surrogateescape"))
    pos = 0
    for spec in specs:
        end = out.index(b"\n", pos)
        header = out[pos:end].split()
        pos = end + 1
        if len(header) == 3 and header[2].isdigit():  # <sha> <type> <size>; anything else is "missing"
            size = int(header[2])
            if header[1] == b"blob" and ALLOW_MARK in out[pos:pos + size]:
                marked.add(spec)
            pos += size + 1
    return marked


def is_lockfile(path):
    """True for a dependency lockfile: a LOCKFILES pattern at any depth, any letter case (`*.lock` included)."""
    return matches(path, LOCKFILES)


def under(path, gate_files):
    return any(path == g or path.startswith(g + "/") for g in gate_files)


def additions_only_paths(base, head):
    """Modified paths in which no existing line was changed or removed (binary files never qualify)."""
    fields = text(git("diff", "--numstat", "-z", "--no-renames", base, head, "--")).split("\0")
    paths = set()
    for field in fields:
        parts = field.split("\t", 2)
        if len(parts) == 3 and parts[1] == "0" and parts[0].isdigit():
            paths.add(parts[2])
    return paths


def removed_checks(base, head, status, old_path, new_path):
    """Base line numbers of the changed or removed lines of an existing test that match ASSERTION."""
    if status == "D":
        blob = git("cat-file", "blob", f"{base}:{old_path}")
        if b"\0" in blob:
            return []
        return [n for n, line in enumerate(text(blob).split("\n"), 1) if ASSERTION.search(line)]
    out = text(git("diff", "-U0", "--no-color", "--no-ext-diff", "--no-textconv",
                   f"{base}:{old_path}", f"{head}:{new_path}"))
    found, old_line = [], None
    for line in out.split("\n"):
        hunk = re.match(r"^@@ -(\d+)(?:,\d+)? \+\d+(?:,\d+)? @@", line)
        if hunk:
            old_line = int(hunk.group(1))
        elif old_line is not None and line.startswith("-"):
            if ASSERTION.search(line[1:]):
                found.append(old_line)
            old_line += 1
    return found


def inserted_inside(base, head, path):
    """Base line numbers after which an additions-only diff inserts a block into an existing body.

    A pure-insertion hunk is inside an existing body when its first significant line (not blank, not a comment)
    is indented and does not declare something new (a function, class, test, decorator or annotation).
    """
    out = text(git("diff", "-U0", "--no-color", "--no-ext-diff", "--no-textconv", f"{base}:{path}", f"{head}:{path}"))
    found, after, block = [], None, None
    for line in out.split("\n") + ["@@"]:
        if line.startswith("@@"):
            if block:
                first = next((l for l in block if l.strip() and not COMMENT.match(l)), None)
                if first is not None and first[:len(first) - len(first.lstrip())].expandtabs(4) \
                        and not DECLARATION.match(first):
                    found.append(after)
            hunk = re.match(r"^@@ -(\d+)(?:,\d+)? \+\d+(?:,\d+)? @@", line)
            after, block = (int(hunk.group(1)), []) if hunk else (None, None)
        elif block is not None and line.startswith("+"):
            block.append(line[1:])
    return found


def checks_reason(lines):
    shown = ", ".join(str(n) for n in lines[:SHOWN_LINES])
    more = f" (+{len(lines) - SHOWN_LINES} more)" if len(lines) > SHOWN_LINES else ""
    return f"existing test, assertion or test case changed or removed at base line(s) {shown}{more}"


def classify(old_mode, new_mode, status, old_path, new_path, gate_files, marked, additions_only=frozenset(),
             production=frozenset(), checks=lambda: [], inserted=lambda: []):
    """Return (tier, reason) or None when the change is not locked.

    `marked` is the set of paths (old or new) whose blob carries an allow marker.
    `additions_only` is the set of modified paths where nothing was changed or removed.
    `production` is the set of `--production-path` values. `checks` returns the base line numbers of the
    assertion or test-case lines the change touches (`removed_checks`); it is called only for an existing
    test whose change is not additions only. `inserted` returns the base line numbers after which an
    additions-only change inserts into an existing body (`inserted_inside`).
    """
    if "120000" in (old_mode, new_mode):
        return "human", "symlink"
    if "160000" in (old_mode, new_mode):
        return "human", "submodule"
    paths = [new_path] if status == "A" else [old_path, new_path]
    for path in paths:
        if under(path, gate_files):
            return "human", "file the gate commands rely on"
        if matches(path, SENSITIVE):
            return "human", "sensitive path"
        if matches(path, SCANNER):
            return "human", "secret-scanner configuration"
        if matches(path, SAST):
            return "human", "SAST configuration"
        if matches(path, HUMAN):
            return "human", "control file"
    for path in paths:
        if matches(path, LOCKFILES):
            return "hard", "dependency lockfile"
        if matches(path, RUNNER + MANIFEST + AGENT):
            return "hard", "manifest, runner or agent configuration"
    if any(path in marked for path in paths):
        return "hard", "carries an allow marker"
    if status == "A":
        return None  # a new test file is free
    if is_test(old_path, production):
        if status == "M" and old_path in additions_only:
            inside = inserted()
            if not inside:
                return "soft", "existing test, additions only"
            shown = ", ".join(str(n) for n in inside[:SHOWN_LINES]) + \
                (f" (+{len(inside) - SHOWN_LINES} more)" if len(inside) > SHOWN_LINES else "")
            return "soft", (f"existing test, lines added inside an existing body after base line(s) {shown}; "
                            "counts as lines changed or removed")
        lines = checks()
        if lines:
            return "hard", checks_reason(lines)
        return "soft", "existing test, lines changed or removed"
    return None


def exists(rev, path):
    return subprocess.run(["git", "cat-file", "-e", f"{rev}:{path}"], capture_output=True).returncode == 0


def resolve_gate_files(values, base, head):
    """Repo-relative paths of the --gate-file values; raises ValueError for one that cannot be found."""
    prefix = text(git("rev-parse", "--show-prefix")).strip()
    top = os.path.realpath(text(git("rev-parse", "--show-toplevel")).strip())
    resolved = set()
    for value in values:
        if not value.strip():
            raise ValueError("--gate-file needs a path")
        if os.path.isabs(value):
            candidates = [os.path.relpath(os.path.realpath(value), top)]
        else:
            candidates = [os.path.normpath(os.path.join(prefix, value)), os.path.normpath(value)]
        found = None
        for candidate in candidates:
            candidate = candidate.replace(os.sep, "/")
            if candidate in (".", "") or candidate.startswith("../") or candidate == "..":
                continue
            if exists(base, candidate) or exists(head, candidate):
                found = candidate
                break
        if found is None:
            raise ValueError(f"--gate-file {value}: no such path on {base} or {head}")
        resolved.add(found)
    return resolved


def main(argv):
    parser = argparse.ArgumentParser(prog="locked_files.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    if argv in (["--print-agent-paths"], ["--print-checkout-excludes"]):
        patterns = AGENT + (SENSITIVE if argv[0] == "--print-checkout-excludes" else [])
        print("\n".join(f":(exclude,glob,icase)**/{pattern}" for pattern in patterns))
        return 0
    parser.add_argument("base", help="the base sha (git merge-base origin/<base> HEAD)")
    parser.add_argument("head", nargs="?", default="HEAD")
    parser.add_argument("--repo", default=".", metavar="DIR", help="the task worktree (default: the current directory)")
    parser.add_argument("--gate-file", action="append", default=[], metavar="PATH")
    parser.add_argument("--production-path", action="append", default=[], metavar="PATH")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 1
    production = set(args.production_path)
    for path in sorted(production):
        if (not path or path != posixpath.normpath(path) or path.startswith(("/", "../")) or path in (".", "..")
                or "\\" in path or "\0" in path):
            print(f"error: --production-path {path!r}: not a clean path relative to the repository root",
                  file=sys.stderr)
            return 1
    inside = subprocess.run(["git", "-C", args.repo, "rev-parse", "--is-inside-work-tree"], capture_output=True)
    if not os.path.isdir(args.repo) or inside.stdout.strip() != b"true":
        print(f"error: --repo {args.repo}: not inside a git work tree", file=sys.stderr)
        return 1
    os.chdir(args.repo)
    try:
        for rev in (args.base, args.head):
            git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
        gate_files = resolve_gate_files(args.gate_file, args.base, args.head)
        rows = list(changes(args.base, args.head))
        if not rows:
            raise ValueError(f"empty diff {args.base}..{args.head} — run it in the task worktree or pass --repo")
        specs = []
        for old_mode, new_mode, _, status, old_path, new_path in rows:
            if status != "A" and old_mode not in ("120000", "160000"):
                specs.append(f"{args.base}:{old_path}")
            if status != "D" and new_mode not in ("120000", "160000"):
                specs.append(f"{args.head}:{new_path}")
        marked = {spec.split(":", 1)[1] for spec in marked_objects(specs)}
        locked = []
        additions_only = additions_only_paths(args.base, args.head)
        for old_mode, new_mode, new_blob, status, old_path, new_path in rows:
            checks = (lambda s=status, o=old_path, n=new_path: removed_checks(args.base, args.head, s, o, n))
            inserted = (lambda o=old_path: inserted_inside(args.base, args.head, o))
            verdict = classify(old_mode, new_mode, status, old_path, new_path, gate_files, marked, additions_only,
                               production, checks, inserted)
            if not verdict:
                continue
            locked.append({"tier": verdict[0], "status": status, "path": new_path, "old_path": old_path,
                           "blob": "-" if status == "D" else new_blob, "reason": verdict[1]})
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as err:
        detail = (err.stderr or b"").decode("utf-8", "replace").strip() or "not a commit in this repository"
        print(f"git failed: {detail}", file=sys.stderr)
        return 1
    order = {"human": 0, "hard": 1, "soft": 2}
    locked.sort(key=lambda item: (order[item["tier"]], item["path"]))
    if args.json:
        lines = [json.dumps({"locked": locked, "production_paths": sorted(production)})]
    else:
        lines = [f"{item['tier']} {item['status']} {item['path']} {item['blob']} — {item['reason']}" for item in locked]
        lines += [f"production path: {path}" for path in sorted(production)]
        lines.append(f"head lock: {len(locked)} locked file(s) changed")
    sys.stdout.buffer.write(("\n".join(lines) + "\n").encode("utf-8", "surrogateescape"))
    return 3 if locked else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
