#!/usr/bin/env python3
"""Gate step 4: which changed files are locked, at which tier, with which fingerprint.

Usage: locked_files.py <base-sha> [<head>] [--gate-file <path>]... [--json]
       locked_files.py --print-agent-paths

`--gate-file` names a file (or directory) the gate commands rely on: a script
the test command runs, a Makefile. Such a file is human-tier whatever its
name. The path is taken relative to the current directory, then relative to
the repository root; it must exist on the base or on the head.

Prints one line per locked change:
    <tier> <status> <path> <blob-hash> — <reason>
Tiers: human (no agent may approve), hard (consensus PASS of two independent
reviewers), soft (review PASS). The printed set is the lock fingerprint: an
approval is valid for exactly these lines.

Every pattern matches at any depth of the tree and, except for the test
definition, without regard to letter case. Locked for every status, add
included: sensitive paths, control files, secret-scanner files, runner
configuration, manifests, agent configuration, a file that carries an
`aaf:allow(` marker on the base or on the head, a gate file, a symlink or a
submodule. An existing test or test-data file is locked when it is modified,
deleted or renamed; adding a new one is free. The reason of such a line says
whether the change only adds lines (`existing test, additions only`) or also
changes or removes existing ones (`existing test, lines changed or removed`);
the tier rules of the plan read that difference.

`--print-agent-paths` prints the agent-instruction patterns as git exclude
pathspecs, one per line (`:(exclude,glob,icase)**/CLAUDE.md`), for the
review checkouts of reviewers.md, and exits 0.

Exit codes: 0 no locked change, 3 locked changes present, 1 usage or git error.
"""
import argparse
import fnmatch
import json
import os
import subprocess
import sys

# The one definition of "test file" of the gate. static_check.py carries the same lines.
TEST_DIRS = {"tests", "test", "__tests__", "androidTest", "integrationTest", "spec", "e2e"}
TEST_DATA_DIRS = {"testdata", "fixtures", "golden", "snapshots"}

SENSITIVE = [
    ".env*", "*.pem", "*.p12", "*.jks", "*.keystore", "id_rsa*", "credentials*.json", "secrets/**",
    "*.mobileprovision", "*.provisionprofile", "google-services.json", "GoogleService-Info.plist",
]
SCANNER = [".gitleaks.toml", ".gitleaksignore", ".trufflehog.yml", ".trufflehog.yaml", ".secrets.baseline"]
# Agent hook and settings files: what an agent CLI runs on its own. Never editable, even when the request names one.
AGENT_HOOKS = [
    ".claude/settings*.json", ".claude/hooks/**", ".agents/hooks.json", ".agent/hooks.json",
    ".gemini/settings*.json", ".codex/config*", ".cursor/hooks*", ".cursor/hooks/**", ".grok/config*",
    ".grok/settings*", ".grok/sandbox.toml", ".grok/requirements.toml", ".grok/hooks*", ".grok/hooks/**",
    ".grok/plugins/**",
]
HUMAN = [
    ".autofactory/**", ".aas/**", ".github/workflows/**", ".github/actions/**", "action.yml", "action.yaml",
    ".gitlab-ci.yml", ".circleci/**", "Jenkinsfile", "azure-pipelines.yml", "bitbucket-pipelines.yml",
    ".buildkite/**", ".mcp.json", ".npmrc", ".gitattributes", ".gitmodules", ".adb-allowlist", ".adb-denylist",
    # Who must review, and what the editor, the shell or git runs on its own.
    "CODEOWNERS", ".envrc", ".vscode/tasks.json", ".husky/**", ".githooks/**", ".pre-commit-config.*",
    "lefthook*.y*ml", ".lefthook*.y*ml", ".lintstagedrc*", "lint-staged.config.*", ".overcommit.yml",
    # Dependency bots: they open and merge changes on their own.
    ".github/dependabot.y*ml", "renovate.json*", ".renovaterc*",
] + AGENT_HOOKS
RUNNER = [
    "jest.config.*", "vitest.config.*", "pytest.ini", "conftest.py", "tox.ini", "setup.cfg", "phpunit.xml*",
    "karma.conf.*", "playwright.config.*", "cypress.config.*", "tsconfig*.json", "gradlew", "settings.gradle*",
    "gradle/wrapper/**", "gradle.properties", "gradle/libs.versions.toml", "buildSrc/**", "Makefile",
    "GNUmakefile", "Dockerfile*", "docker-compose*.y*ml", "noxfile.py", "Taskfile.y*ml", "justfile", ".justfile",
    ".coveragerc",
    # What lint, format and type checks mean.
    "eslint.config.*", ".eslintrc*", ".golangci.*", ".flake8", "ruff.toml", ".ruff.toml", "mypy.ini", ".mypy.ini",
    ".pylintrc", "pylintrc", ".rubocop.yml", "clippy.toml", ".clippy.toml", "rustfmt.toml", ".rustfmt.toml",
    "biome.json", "biome.jsonc", ".prettierrc*", "prettier.config.*", ".stylelintrc*", "stylelint.config.*",
    ".swiftlint.yml", ".swiftformat", "detekt*.yml", "checkstyle*.xml",
    # The toolchain and the build that produce what the tests run against.
    ".cargo/config", ".cargo/config.toml", "rust-toolchain*", "babel.config.*", ".babelrc*", "vite.config.*",
    "webpack.config.*", "rollup.config.*",
]
MANIFEST = [
    "Cargo.toml", "package.json", "build.rs", "build.gradle*", "pyproject.toml", "requirements*.txt",
    "setup.py", "go.mod", "Podfile", "Package.swift", "pom.xml", "Gemfile", "composer.json", "pubspec.yaml",
    "*.csproj",
]
# The one list of files an agent CLI loads as instructions. Locked here; left out of every review checkout
# (`--print-agent-paths`, reviewers.md).
AGENT = [
    "CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENT.md", "GEMINI.md", "GROK.md", ".cursorrules",
    ".windsurfrules", ".clinerules", ".github/copilot-instructions.md", ".aider.conf.yml", ".mcp.json",
    ".claude/**", ".agents/**", ".agent/**", ".gemini/**", ".codex/**", ".opencode/**", ".grok/**", ".cursor/**",
    ".windsurf/**", ".clinerules/**", ".continue/**", ".github/instructions/**",
]
ALLOW_MARK = b"aaf:allow("


def git(*args, stdin=None):
    return subprocess.run(["git", *args], check=True, capture_output=True, input=stdin).stdout


def text(raw):
    return raw.decode("utf-8", "surrogateescape")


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


def classify(old_mode, new_mode, status, old_path, new_path, gate_files, marked, additions_only=frozenset()):
    """Return (tier, reason) or None when the change is not locked.

    `marked` is the set of paths (old or new) whose blob carries an allow marker.
    `additions_only` is the set of modified paths where nothing was changed or removed.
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
        if matches(path, HUMAN):
            return "human", "control file"
    for path in paths:
        if matches(path, RUNNER + MANIFEST + AGENT):
            return "hard", "manifest, runner or agent configuration"
    if any(path in marked for path in paths):
        return "hard", "carries an allow marker"
    if status == "A":
        return None  # a new test file is free
    if is_test(old_path):
        if status == "M" and old_path in additions_only:
            return "soft", "existing test, additions only"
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
    if argv == ["--print-agent-paths"]:
        print("\n".join(f":(exclude,glob,icase)**/{pattern}" for pattern in AGENT))
        return 0
    parser.add_argument("base", help="the base sha (git merge-base origin/<base> HEAD)")
    parser.add_argument("head", nargs="?", default="HEAD")
    parser.add_argument("--gate-file", action="append", default=[], metavar="PATH")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 1
    try:
        for rev in (args.base, args.head):
            git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
        gate_files = resolve_gate_files(args.gate_file, args.base, args.head)
        rows = list(changes(args.base, args.head))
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
            verdict = classify(old_mode, new_mode, status, old_path, new_path, gate_files, marked, additions_only)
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
        lines = [json.dumps({"locked": locked})]
    else:
        lines = [f"{item['tier']} {item['status']} {item['path']} {item['blob']} — {item['reason']}" for item in locked]
        lines.append(f"head lock: {len(locked)} locked file(s) changed")
    sys.stdout.buffer.write(("\n".join(lines) + "\n").encode("utf-8", "surrogateescape"))
    return 3 if locked else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
