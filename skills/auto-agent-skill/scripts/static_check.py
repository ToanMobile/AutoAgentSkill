#!/usr/bin/env python3
"""Gate step 3: static checks on the lines a branch adds and removes.

Usage: static_check.py <base-sha> [<head>] [--repo DIR] [--production-path PATH]... [--journal FILE] [--json]

Reads `git diff -U0 <base> <head>` of the repository at --repo DIR (default:
the current directory; from $ROOT pass the task worktree, "$WT") and reports
rule hits on added lines; GUARD-001, SEC-001 and a removed Prisma model also
on removed lines.
Prints `production paths: <paths|none>`, then `RULE severity path:line` per
finding, then one summary line; the matched text is never printed, so a
secret does not end up in a log or receipt.

Rules: SEC-001 (critical) SEC-002 (critical; warn in a test file only for a
fixture placeholder value)
LAZY-001 (critical) ERR-001 (critical) ERR-UNWRAP (critical) DATA-002
(critical) GUARD-001 (critical) LOG-001 TEST-SKIP UI-001 ALLOW-001.

Removed lines (a file on both sides; a deleted file's code went whole), as
`RULE critical <base path>:<base line> removed=<kind>`: GUARD-001 for a
production line holding a guard (removed_findings: `auth` an auth,
permission, CSRF, TLS-verify, secure-cookie or rate-limit check, or an
admin/owner/role test in a condition; `error` a catch/except/rescue, `if err
!= nil`, throw/raise, an error return, finally/defer; `validation` validate,
assert/require/check(, sanitize/escape, ValueError, IllegalArgument…;
`unwrap` a None/nil/null test, if let/guard let, `?.`, `??`, ok-check,
unwrap_or/orElse…) the diff does not replace: not the same code (whitespace
aside) on an added line anywhere, not a guard of the same kind among the
added lines of the same hunk, not the guard's own name (6 or more word
characters) on an added line anywhere; a guard under a definition, or a
decorator above one, that its hunk removes with no definition added is not
counted, nor a stub (`raise NotImplementedError`, `todo!()` …). Test
files, docs, comment lines skip it. SEC-001 `removed=secret`
for a removed line holding a credential that no added line holds again (it
stays in the history: rotate it), any file. A human sets either aside on the
receipt (gate_receipt.py).

DATA-002 (critical; expand/contract) is a migration step that loses or locks
stored data, on a line the diff adds to a production file (not a test file,
not docs, not a comment line):
  SQL, in a .sql file or a string of any language: `DROP COLUMN`, `RENAME
  COLUMN`, an `ALTER TABLE` clause `DROP <name>` or `RENAME <name> TO` (not
  before CONSTRAINT, INDEX, KEY, DEFAULT, NOT, TO …), `CHANGE <old> <new>`,
  `sp_rename … 'COLUMN'`; `DROP TABLE` (not of a table the same file, or the
  up file of a `…down…` file, creates) and `TRUNCATE` (in another language's
  string only upper case, `drop table if exists` or `truncate table`); a type
  change (`ALTER [COLUMN] c [SET DATA] TYPE`, SQL Server `ALTER COLUMN c
  <type>`, `MODIFY c`); `ALTER [COLUMN] c SET NOT NULL` unless a `CHECK (c IS
  NOT NULL) NOT VALID` constraint on that table and column comes before it in
  the file or is on the base;
  Rails remove_column(s)/rename_column/remove_reference(s)/remove_belongs_to/
  remove_timestamps, Django RemoveField/RenameField, Alembic drop_column and
  alter_column(new_column_name=), EF Core, GRDB and Liquibase column drops
  and renames;
  in a migration file only (a folder migrations, migration, migrate, alembic,
  liquibase, flyway, changelog(s), changesets, or a name holding
  `migration`): Rails t.remove/t.rename…, change_column, change_column_null
  … false; Alembic alter_column(type_= or nullable=False); knex/TypeORM/
  Sequelize/Laravel dropColumn(s)/renameColumn/removeColumn/dropTimestamps…;
  Ecto remove/rename table; Kotlin/Java dropColumn(/renameColumn(; a table
  drop (drop_table, dropTable(IfExists), Schema::drop(IfExists), DeleteModel,
  DropTable) under the create rule above;
  Prisma: a model of a changed .prisma file that keeps fewer columns than on
  base (a scalar field removed or renamed, its @map changed), reported at
  `model <Name> {`; a model of a changed or deleted .prisma file whose name
  and table (`@@map`) no .prisma file of the head holds, reported at its base
  line with `removed=model`;
  a lock on a table that holds rows (not one the same file creates;
  lock_changes): `ADD [COLUMN] c <type> … NOT NULL` with no DEFAULT,
  identity or serial, on any engine; when the head names PostgreSQL
  (is_postgres) also CREATE INDEX, DROP INDEX, REINDEX and REFRESH
  MATERIALIZED VIEW without CONCURRENTLY, ADD FOREIGN KEY or CHECK without
  NOT VALID, ADD UNIQUE or PRIMARY KEY without USING INDEX, ADD COLUMN with a
  volatile DEFAULT or GENERATED … STORED, VACUUM FULL, CLUSTER, LOCK TABLE,
  SET TABLESPACE, and in a migration file Rails add_index without
  `algorithm: :concurrently`, add_foreign_key without `validate: false`,
  add_column `null: false` without `default:`, Django AddIndex/AddConstraint,
  Alembic create_index without postgresql_concurrently=True and add_column
  nullable=False without server_default.
The statement is read in the HEAD file (`ALTER TABLE t` on a context line
counts for an added `DROP c`). No aaf:allow marker turns it off. A --json
finding carries `names`, the table and column it changes. With --journal
FILE (read through _journal.py), an `expand_task: <slug|PR #n> — <what it
expanded>` entry clears a finding, printed `DATA-002 info path:line
expand=<slug|#n>` at no cost, when expand_merged() holds: a commit of the
base merged it (a PR: subject `Merge pull request #<n> …` or ending
`(#<n>)`; a task: trailer `Task: <slug>` or a merge of `task/<slug>`), that
commit changes a migration, SQL or .prisma file, and the entry names the
finding's table or column (a whole word, any case). Otherwise it prints
`data: expand_task <ref> <why>; DATA-002 stays critical`, <why> one of `is
not merged on the base <sha>`, `(commit <sha>) changes no migration or
schema file`, `names none of <names> (DATA-002 at <path>:<line>)`; then only
a human's set-aside clears it (gate_receipt.py names it on the receipt).

UI-001 (warn, never a blocker) is token drift: when the repository holds a
design-token file on the head (`*tokens.json`, `theme.ts|tsx|js|mjs|cjs`,
`colors.xml`, `Color+….swift`, `tailwind.config.*`), an added line of a
changed UI file (.css .scss .sass .less .styl .vue .svelte .jsx .tsx .html
.swift .kt .dart, `*.styles.ts|js`, `*.css.ts|js`, an Android
`res/layout*` or `res/drawable*` .xml) that holds a raw hex colour (`#rgb`,
`#rrggbb`, `#rrggbbaa`, `0xAARRGGBB`) or a px/dp/sp size (`12px`, `16dp`,
`16.dp`) is listed, one finding per line, for the report's token-drift line
(ui.md). Not UI-001: a test file, a token file itself, a comment line or
comment, a zero size, a link target (`href="#top"`, `url(#clip)`).

--production-path PATH (repeatable; the plan's `production_paths`) marks a
file as production although the test-file rules (a `spec` directory, a
`*Spec` stem…) would read it as a test: LOG-001, ERR-UNWRAP and SEC-002 then
treat it as production, and TEST-SKIP and the LAZY-001 test exemption no longer apply.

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

SEC-002 is _secrets.sec_002, the rule build_prompt.py also applies to every
prompt block: a name holding password, passwd, secret, token or api_key given a
quoted value of 4 or more characters with at most one space; in a config file
(.properties, .yaml, .yml, .toml, .ini, .cfg, .conf, .env*) an unquoted value
of 4 or more characters counts too (not true/false/yes/no/on/off/null/none/~).
It is critical on any added line outside a test file, docs and comments
included. In a test file it is critical too, unless every value it matched is a
fixture placeholder (_secrets.is_placeholder: `example`, `dummy`, `test`,
`fake`, `changeme`, `xxx…`, `***` …): then it is a warn. Not SEC-002: a value that is entirely
one placeholder (the list above, or `${{ ... }}`); a name whose last word
marks a label, setting or location (label, hint, title, type, header, name,
field, url, uri, path, file, placeholder, prompt, text, message, msg, caption,
description, desc, env, var, regex, pattern, policy, enabled, required,
length, mode: `password_label`, `token_type`); and a name where the secret
word is only the start of tokenizer, tokenize(d), tokenization or secretary.

ERR-UNWRAP is a value forced out of an optional or a result on an added
production line: Rust `.unwrap(`, `.expect(`, `.unwrap_unchecked(`,
`.unwrap_err(`, `.expect_err(` (spaces allowed before the `(`) and
`Option::unwrap`/`Result::expect`… as a path, Kotlin `!!` anywhere in code,
Swift `try!`, `as!` and an implicitly unwrapped `Type!` after a `:` (a
declaration or a parameter), TypeScript's non-null `!` before `.`, `[` or
`(` (`a!.b`, `m.get(k)![0]`, `f!()`), a Go type assertion `x.(T)` that is
not the last value of a two-value assignment (`v, ok := x.(T)`; `x.(type)`
is a switch), Java `get()`/`getAsInt()`… on an Optional (a findFirst,
findAny, findById, max, min, reduce or Optional.of… call, or a name the file
declares Optional). Only the code of the line counts, read in the whole HEAD
file: a line inside a block comment (nested in Rust, Kotlin and Swift), a
multi-line or raw string or a TypeScript template literal is no code, while
the code inside a string interpolation (`${a!.b}` in TypeScript and Kotlin,
`\\(x!)` in Swift) is. When that reading does not close at the end of the
file, each line is read alone. A test file is exempt (a file
named by --production-path is not one), and so is a line inside a Rust
file's `#[cfg(test)]` module on the head (read as oracle.py reads those
modules); comment lines and docs never match.

LOG-001 is reported as `info`, not `warn`, for `console.log(` and
`System.out.println(` when the base version of the same file already makes
that call: the line is printed as `LOG-001 info path:line base=<line>` and
costs nothing. A new file has no base version and gets no such exemption.

An ALLOW-001 line ends with `suppresses=<RULE>` when the marker validly turns
off a finding on its line, otherwise `suppresses=none`; mech_score.py reads it.
A marker that silences a SAST tool of the gate is an ALLOW-001 too, ending
`suppresses=sast:<marker>` and counted in `suppressions`, on any added line
but docs: `# nosec` / `// #nosec` (bandit, gosec), `nosemgrep` in a comment,
`//nolint` bare or listing gosec, and `@SuppressWarnings("…security…")`.
mech_score.py charges it like a marker that suppresses nothing.

Suppression marker, on the line itself: `aaf:allow(<RULE>) <reason>`. It turns
off exactly that rule on exactly that line, and only when a reason follows it
inside the same comment. SEC-001, and SEC-002 unless it is a test file's
fixture-placeholder warn, cannot be suppressed. Every added marker is reported as ALLOW-001 and counted in
`suppressions`, whether or not it suppressed anything.

Exit codes: 0 no critical finding, 2 at least one critical finding,
1 usage or git error (a --production-path that is not a clean relative path
among them).
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _secrets import CREDENTIALS, sec_002  # noqa: E402
import _secrets  # noqa: E402

try:
    from _secrets import is_placeholder  # noqa: E402  (the fixture-placeholder list, _secrets.py)
except ImportError:                       # an older _secrets.py: no value counts as a placeholder (stricter)
    def is_placeholder(_value):
        return False

SKIP_DIRS = {"target", "build", "node_modules", "dist", ".gradle", "Pods"}
# The lockfiles whose added lines get SEC-001 only (every other rule skips them). Deliberately not the wider list of
# locked_files.LOCKFILES (the lock and DEP list): a name added here would turn rules off, so it only ever shrinks.
LOCKFILES = {
    "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "go.sum", "Package.resolved",
    "Cargo.lock", "Gemfile.lock", "poetry.lock", "composer.lock", "Podfile.lock",
}
DOC_EXT = (".md", ".markdown", ".rst", ".adoc")
# The one definition of "test file" of the gate is _paths.py (shared with locked_files.py and oracle.py); the names
# stay here as aliases for importers (build_prompt.py).
from _paths import MAESTRO_CONFIG, TEST_DATA_DIRS, TEST_DIRS, is_test  # noqa: E402,F401
# A line that holds nothing but a comment starts with one of these.
COMMENT = re.compile(r"^(//|#(?!\[)|\*(?=\s|/|$)|/\*|--(?=\s|$)|<!--|;)")
MARKER = re.compile(r"aaf:allow\(([^)\n]*)(\)?)")
SUPPRESSIBLE = {"SEC-002", "LAZY-001", "ERR-001", "ERR-UNWRAP", "LOG-001", "TEST-SKIP", "UI-001"}

# SEC-001 is the shared credential list (_secrets.py), the same in build_prompt.py and memory.py.
SEC_001 = CREDENTIALS
# SEC-002 is _secrets.sec_002, the same rule build_prompt.py applies to every prompt block.
PLACEHOLDER_TEXT = [r"\.\.\.\s*existing code\s*\.\.\.", r"TODO" + r":\s*implement"]
PLACEHOLDER_CODE = [r"\btodo!\(", r"\bunimplemented!\(", r"\bNotImplementedError\b"]
PLACEHOLDER_TEST_OK = [r"pytest\.raises\(\s*NotImplementedError", r"assertRaises\("]
EMPTY_CATCH = [
    r"catch\s*(\([^)]*\))?\s*\{\s*\}",
    r"\bexcept\b[^:]*:\s*pass\b",
    r"\bexcept\b[^:]*:\s*\.\.\.\s*(?:#.*)?$",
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
# ERR-UNWRAP: a value forced out of an optional or a result, which crashes the app when it is absent.
RUST_FORCE = r"(?:unwrap|expect|unwrap_unchecked|unwrap_err|expect_err)"
UNWRAP = [
    ((".rs",), re.compile(r"\.\s*" + RUST_FORCE + r"\s*\(|\b(?:Option|Result)\s*::\s*" + RUST_FORCE + r"\b")),
    ((".kt", ".kts"), re.compile(r"!!")),
    ((".swift",), re.compile(r"\btry!|\bas!|:\s*(?:\[[^\]\n]*\]|[A-Za-z_][\w.]*(?:<[^>\n]*>)?)!(?![=\w.(])")),
    ((".ts", ".tsx", ".mts", ".cts"), re.compile(r"(?<=[\w)\]$])!(?=[.\[(])")),
    ((".go",), lambda code, _names: go_unchecked(code)),
    ((".java",), lambda code, names: java_optional_get(code, names)),
]
UNWRAP_EXT = tuple(ext for exts, _rx in UNWRAP for ext in exts)
# A marker that silences a SAST tool the gate runs (gate.md step 3): each is reported like an aaf:allow marker.
SAST_MARKERS = [
    ("nosec", re.compile(r"(?i)(?:#|//|/\*)\s*#?\s*nosec(?![\w-])")),                     # bandit, gosec
    ("nosemgrep", re.compile(r"(?i)(?:#|//|/\*|--|<!--)\s*nosemgrep(?![\w-])")),            # semgrep
    ("nolint", re.compile(r"//\s*nolint(?:(?![:\w-])|:[\w\s,-]*?(?<![\w-])gosec(?![\w-]))")),  # golangci: bare or gosec
    ("SuppressWarnings", re.compile(r"@SuppressWarnings\s*\([^)]*\"[^\"]*(?i:security)[^\"]*\"")),
]
# Where a `#` starts a comment, and where a `'` starts a string (elsewhere it is a char literal or a lifetime).
HASH_LINE = (".py", ".pyi", ".rb", ".ex", ".exs", ".sh", ".bash", ".zsh", ".yaml", ".yml", ".toml", ".pl", ".r")
SINGLE_QUOTE_STRING = (".py", ".pyi", ".rb", ".ex", ".exs", ".sh", ".bash", ".zsh", ".js", ".jsx", ".ts", ".tsx",
                       ".mjs", ".cjs", ".mts", ".cts", ".dart", ".php", ".lua", ".yaml", ".yml", ".toml", ".pl")
# UI-001, token drift: a design-token file in the repository (on the head) ...
TOKEN_FILE = re.compile(r"(?:^|/)(?:[\w.-]*tokens\.json|theme\.(?:ts|tsx|js|mjs|cjs)|colors\.xml|Color\+[^/]*\.swift"
                        r"|tailwind\.config\.(?:js|ts|cjs|mjs))$")
# ... makes a new raw colour or size literal in a changed UI file a warn (Android res/values* files define tokens).
UI_FILE = re.compile(r"(?:\.(?:css|scss|sass|less|styl|vue|svelte|jsx|tsx|html?|swift|kt|dart)"
                     r"|\.(?:styles?|css)\.(?:ts|js)|(?:^|/)res/(?:layout|drawable)[\w-]*/[^/]+\.xml)$")
UI_LITERAL = [
    re.compile(r"(?<![\w&/=])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![\w-])"),   # #rgb … #rrggbbaa
    re.compile(r"\b0[xX][0-9a-fA-F]{8}\b"),                                                 # Compose Color(0xFF…)
    re.compile(r"(?<![\w.])(?:\d*\.)?\d+\.?(?:px|dp|sp)\b"),                                # 12px, 16dp, 16.dp
]
UI_NOT_LITERAL = re.compile(r"(?:href|src|to|id|for|xlink:href)\s*=\s*[\"']#|url\(\s*[\"']?#")
TEST_SKIP = [
    r"#\[ignore", r"\b(xit|fit|xdescribe)\(", r"\.(skip|only|todo)\(", r"mark\.(skip|skipif|xfail)",
    r"@(Ignore|Disabled)\b", r"\bt\.Skip(f|Now)?\(", r"\[Ignore\b", r"\bSkip\s*=", r"\bXCTSkip\b",
]


REPO = "."  # the repository read, set by --repo


def git(*args):
    return subprocess.run(["git", "-C", REPO, *args], check=True, capture_output=True).stdout.decode("utf-8", "replace")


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
    diff = diff_text(base, head)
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
DIFFS = {}


def diff_text(base, head):
    """`git diff -U0 -M <base> <head>` of REPO, read once."""
    key = (REPO, base, head)
    if key not in DIFFS:
        DIFFS[key] = git("-c", "core.quotePath=false", "diff", "-U0", "--no-color", "--no-ext-diff", "--no-textconv",
                         "--src-prefix=a/", "--dst-prefix=b/", "-M", base, head, "--")
    return DIFFS[key]


def hunks(base, head):
    """[(base path, head path, [(base line, text) removed], [(head line, text) added])], one per hunk of a file
    that is on both sides (a deleted file's code went whole, a new file removes nothing)."""
    found, old, new, current, in_header = [], None, None, None, False
    for raw in diff_text(base, head).split("\n"):
        if raw.startswith("diff --git "):
            old, new, current, in_header = None, None, None, True
        elif in_header and raw.startswith("--- "):
            old = header_path(raw)
        elif in_header and raw.startswith("+++ "):
            new = header_path(raw)
        elif raw.startswith("@@"):
            in_header = False
            m = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", raw)
            current = None
            if m and old and new:
                current = (old, new, [], [], [int(m.group(1)), int(m.group(2))])
                found.append(current)
        elif in_header or current is None:
            continue
        elif raw.startswith("-"):
            current[2].append((current[4][0], raw[1:].rstrip("\r")))
            current[4][0] += 1
        elif raw.startswith("+"):
            current[3].append((current[4][1], raw[1:].rstrip("\r")))
            current[4][1] += 1
    return [h[:4] for h in found]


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


# The languages whose `"""` (Python also `'''`) opens a string that may run over several lines
# (Swift, also as the raw `#"""` … `"""#`; Kotlin; Java text blocks; Scala; Groovy; Dart; Python).
TRIPLE_QUOTE = (".swift", ".kt", ".kts", ".java", ".scala", ".groovy", ".dart", ".py", ".pyi")
TRIPLE_SINGLE = (".py", ".pyi", ".dart")
RAW_TRIPLE = (".kt", ".kts", ".scala")          # their `"""` string has no escapes: a backslash is a plain character


def _escapes(path, close):
    """True when a backslash escapes the next character inside the triple-quoted string that `close` ends."""
    return close in ('"""', "'''") and not path.endswith(RAW_TRIPLE)


def _scan(path, text):
    """(code, open): `text` with string literals and comments blanked (same length), and what is still open at its
    end: `*/` for an unclosed block comment, the closing delimiter of an unclosed triple-quoted string (three double
    quotes, a Swift raw string's `#` after them; three single quotes), else None."""
    out, i, n = list(text), 0, len(text)
    single, hash_line = path.endswith(SINGLE_QUOTE_STRING), path.endswith(HASH_LINE)
    triple = path.endswith(TRIPLE_QUOTE)
    while i < n:
        c = text[i]
        if (text.startswith("//", i) and not hash_line) or (c == "#" and hash_line):
            out[i:] = " " * (n - i)
            break
        if text.startswith("/*", i) and not hash_line:
            j = text.find("*/", i + 2)
            if j < 0:
                out[i:] = " " * (n - i)
                return "".join(out), "*/"
            out[i:j + 2] = " " * (j + 2 - i)
            i = j + 2
            continue
        if triple:
            found = re.match(r"(#*)(\"\"\"|''')", text[i:i + 24])
            if found and (found.group(2) == '"""' or path.endswith(TRIPLE_SINGLE)) and \
                    (found.group(1) == "" or path.endswith(".swift")):
                close = found.group(2) + found.group(1)
                j = i + len(found.group(0))
                esc = _escapes(path, close)
                while j < n and not text.startswith(close, j):
                    j += 2 if (esc and text[j] == "\\") else 1
                if j >= n:
                    out[i:] = " " * (n - i)
                    return "".join(out), close
                j += len(close)
                out[i:j] = " " * (j - i)
                i = j
                continue
        if c == '"' or c == "`" or (c == "'" and single):
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            j = min(j + 1, n)
            out[i:j] = " " * (j - i)
            i = j
            continue
        if c == "'":                                       # a char literal; a lone quote (a Rust lifetime) stays
            literal = re.match(r"'(?:\\.[^'\n]{0,8}|[^\\'\n])'", text[i:i + 12])
            if literal:
                out[i:i + len(literal.group(0))] = " " * len(literal.group(0))
                i += len(literal.group(0))
                continue
        i += 1
    return "".join(out), None


def code_only(path, text):
    """`text` (one line) with string literals and comments blanked out (same length): what is left is code.
    Shared with oracle.py, whose mechanical mutants never touch a string or a comment. A triple-quoted string
    (Swift's raw form with `#` too) is blanked whole, or to the end of the line when it does not close on it."""
    return _scan(path, text)[0]


def code_lines(path, text):
    """A whole file's `text` with comments and strings blanked, lines and columns kept: code_only line by line, with
    a block comment or a triple-quoted string left open at the end of a line carried on to the lines after it (a
    Swift triple-quoted string's lines are string, never code)."""
    out, state = [], None
    for line in text.split("\n"):
        head = ""
        if state:
            k, j = 0, -1
            while k < len(line):
                if line.startswith(state, k):
                    j = k
                    break
                k += 2 if (state != "*/" and _escapes(path, state) and line[k] == "\\") else 1
            if j < 0:
                out.append(" " * len(line))
                continue
            head, line, state = " " * (j + len(state)), line[j + len(state):], None
        code, state = _scan(path, line)
        out.append(head + code)
    return "\n".join(out)


# ---- ERR-UNWRAP: the code of a whole file ------------------------------------------------------------------------
# The four languages of UNWRAP, read over the whole HEAD file so that a line inside a block comment, a multi-line
# string or a template literal is not code, while the code of an interpolation inside a string is (`${a!.b}`,
# `"\(x!)"`, `"${y!!}"`): a force there crashes the same way.
NESTED_COMMENT = (".rs", ".kt", ".kts", ".swift")       # `/* /* */ */` nests in these
TEMPLATE_EXT = (".ts", ".tsx", ".mts", ".cts")


def _blank(out, a, b):
    for k in range(a, b):
        if out[k] != "\n":
            out[k] = " "


def unwrap_code(path, text):
    """`text` (a whole file of an UNWRAP language) with comments and string literals blanked, line breaks and
    columns kept; the code of a string interpolation is kept as code. Returns (code, closed): `closed` is False
    when a comment or string is still open at the end of the file (the reading lost its way)."""
    out, n, i = list(text), len(text), 0
    rust, kotlin, swift = path.endswith(".rs"), path.endswith((".kt", ".kts")), path.endswith(".swift")
    ts = path.endswith(TEMPLATE_EXT)
    nested = path.endswith(NESTED_COMMENT)
    # A frame: ["code", closer, depth] (closer None at top level; ")" or "}" inside an interpolation),
    # ["block", depth], or ["str", close, escape, interpolation opener, multi-line].
    stack = [["code", None, 0]]
    while i < n:
        top = stack[-1]
        kind = top[0]
        if kind == "block":
            if text.startswith("*/", i):
                _blank(out, i, i + 2)
                i += 2
                top[1] -= 1
                if top[1] == 0:
                    stack.pop()
            elif nested and text.startswith("/*", i):
                _blank(out, i, i + 2)
                i += 2
                top[1] += 1
            else:
                _blank(out, i, i + 1)
                i += 1
            continue
        if kind == "str":
            close, esc, interp, multi = top[1], top[2], top[3], top[4]
            if text.startswith(close, i):
                _blank(out, i, i + len(close))
                i += len(close)
                stack.pop()
            elif text[i] == "\n" and not multi:
                stack.pop()                                  # an unclosed one-line string ends with its line
            elif interp and text.startswith(interp, i):
                _blank(out, i, i + len(interp))
                i += len(interp)
                stack.append(["code", "}" if interp.endswith("{") else ")", 0])
            elif esc and text.startswith(esc, i):
                end = min(n, i + len(esc) + 1)
                _blank(out, i, end)
                i = end
            else:
                _blank(out, i, i + 1)
                i += 1
            continue
        # code
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            _blank(out, i, j)
            i = j
            continue
        if text.startswith("/*", i):
            _blank(out, i, i + 2)
            i += 2
            stack.append(["block", 1])
            continue
        if top[1] is not None:                              # inside an interpolation
            opener = "{" if top[1] == "}" else "("
            if c == top[1] and top[2] == 0:
                _blank(out, i, i + 1)
                i += 1
                stack.pop()
                continue
            if c == opener:
                top[2] += 1
            elif c == top[1]:
                top[2] -= 1
        frame = None
        if rust:
            raw = re.match(r"(?<![\w])b?r(#*)\"", text[i:i + 260]) if c in "br" and (i == 0 or not (
                text[i - 1].isalnum() or text[i - 1] == "_")) else None
            if raw:
                frame, length = ["str", '"' + raw.group(1), None, None, True], len(raw.group(0))
            elif c == '"':
                frame, length = ["str", '"', "\\", None, True], 1
            elif c == "'":
                literal = re.match(r"'(?:\\.[^'\n]{0,8}|[^\\'\n])'", text[i:i + 12])
                if literal:
                    _blank(out, i, i + len(literal.group(0)))
                    i += len(literal.group(0))
                    continue
        elif kotlin:
            if text.startswith('"""', i):
                frame, length = ["str", '"""', None, "${", True], 3
            elif c == '"':
                frame, length = ["str", '"', "\\", "${", False], 1
            elif c == "'":
                literal = re.match(r"'(?:\\.[^'\n]{0,8}|[^\\'\n])'", text[i:i + 12])
                if literal:
                    _blank(out, i, i + len(literal.group(0)))
                    i += len(literal.group(0))
                    continue
        elif swift:
            found = re.match(r"(#*)(\"\"\"|\")", text[i:i + 260]) if c in '#"' else None
            if found:
                hashes, quotes = found.group(1), found.group(2)
                frame = ["str", quotes + hashes, "\\" + hashes, "\\" + hashes + "(", quotes == '"""']
                length = len(found.group(0))
        elif ts:
            if c == "`":
                frame, length = ["str", "`", "\\", "${", True], 1
            elif c in "'\"":
                frame, length = ["str", c, "\\", None, False], 1
        if frame:
            _blank(out, i, i + length)
            i += length
            stack.append(frame)
            continue
        i += 1
    return "".join(out), len(stack) == 1


# ---- DATA-002: a migration that drops, renames, empties or rewrites stored data ------------------------------------
# Expand/contract: the old shape goes only after an earlier, merged task expanded the schema (`expand_task:` in the
# journal, naming the table or column); otherwise the finding is critical.
DATA_SQL_EXT = (".sql", ".ddl", ".psql", ".pgsql", ".mysql", ".sqlite")
DATA_DIRS = {"migrations", "migration", "migrate", "alembic", "liquibase", "flyway", "changelog", "changelogs",
             "changesets"}
SQL_IDENT = r"(?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[\w$]+)"
SQL_NAME = SQL_IDENT + r"(?:\s*\.\s*" + SQL_IDENT + r")*"
# SQL, on any production line (a .sql file, or SQL in a string of any language: Room, Doctrine, TypeORM, raw).
SQL_DROP_RENAME = re.compile(r"(?i)\b(?:DROP|RENAME)\s+COLUMN\b|\bsp_rename\b[^;\n]*,\s*N?'COLUMN'")
SQL_ALTER = re.compile(r"(?i)\bALTER\s+TABLE\s+(?:ONLY\s+)?(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?(" + SQL_NAME + ")")
# DROP TABLE and TRUNCATE: any case in a SQL file; in a string of another language upper case, `drop table if
# exists` or `truncate table` (not a UI text such as "drop table rows").
TABLES = "(" + SQL_NAME + r"(?:\s*,\s*" + SQL_NAME + ")*)"
SQL_DROP_TABLE = re.compile(r"(?i)\bDROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?" + TABLES)
CODE_DROP_TABLE = re.compile(r"(?:\bDROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?|(?i:\bdrop\s+table\s+if\s+exists\s+))" + TABLES)
SQL_TRUNCATE = re.compile(r"(?i)\bTRUNCATE\s+(?:TABLE\s+)?(?:ONLY\s+)?" + TABLES)
CODE_TRUNCATE = re.compile(r"(?:\bTRUNCATE\s+(?:TABLE\s+)?|(?i:\btruncate\s+table\s+))(?:ONLY\s+)?" + TABLES)
SQL_CREATE_TABLE = re.compile(r"(?i)\bCREATE\s+(?:(?:GLOBAL|LOCAL)\s+)?(?:TEMP(?:ORARY)?\s+|UNLOGGED\s+)?TABLE\s+"
                              r"(?:IF\s+NOT\s+EXISTS\s+)?(" + SQL_NAME + ")")
SQL_ALTER_COLUMN = re.compile(r"(?i)(ALTER|MODIFY)\s+(COLUMN\s+)?(" + SQL_IDENT + r")(?:\s+(\w+)(?:\s+(\w+))?"
                              r"(?:\s+(\w+))?)?")
SQL_NOT_VALID = re.compile(r"(?i)ADD\s+(?:CONSTRAINT\s+" + SQL_IDENT + r"\s+)?CHECK\s*\(\s*(" + SQL_IDENT +
                           r")\s+IS\s+NOT\s+NULL\s*\)\s*NOT\s+VALID\b")
# The clauses of ALTER TABLE that are no column: a bare `DROP <name>` (MySQL, SQLite) or `RENAME <name> TO`
# (PostgreSQL) names a column unless one of these words follows.
SQL_NOT_COLUMN = {"CONSTRAINT", "INDEX", "KEY", "PRIMARY", "FOREIGN", "CHECK", "PARTITION", "DEFAULT", "NOT",
                  "IDENTITY", "EXPRESSION", "TRIGGER", "ROW", "SYSTEM", "PERIOD", "UNIQUE", "FULLTEXT", "SPATIAL",
                  "STATISTICS", "ATTRIBUTE", "TO", "AS", "COLUMNSTORE", "CLUSTERED", "NONCLUSTERED", "COLUMN"}
# After `ALTER COLUMN <c>`: words that do not change its type (SQL Server's `ALTER COLUMN c <type>` does).
SQL_KEEP_TYPE = {"SET", "DROP", "ADD", "RESTART", "RESET", "OPTIONS", "COMMENT", "UNSET"}
# Migration DSLs whose names say what they do, in any production file of their language.
DATA_CALLS = [
    ((".rb",), re.compile(r"\b(?:remove_column|remove_columns|rename_column|remove_reference|remove_references|"
                          r"remove_belongs_to|remove_timestamps)\b")),
    ((".py",), re.compile(r"\b(?:RemoveField|RenameField)\s*\(|\b(?:op|batch_op)\s*\.\s*drop_column\s*\(|"
                          r"\.\s*alter_column\s*\([^)]*\bnew_column_name\s*=")),
    ((".cs",), re.compile(r"\.\s*(?:DropColumn|RenameColumn)\s*(?:<[^>\n]*>)?\s*\(")),
    ((".swift",), re.compile(r"\.\s*(?:drop|rename)\s*\(\s*column\s*:")),
    ((".xml", ".yaml", ".yml", ".json"), re.compile(r"<\s*(?:dropColumn|renameColumn)\b|[\"']?\b(?:dropColumn|"
                                                    r"renameColumn)[\"']?\s*:")),
]
# Names a UI or a data grid may use too, and type or NOT NULL changes: only in a migration file (a
# migrations/migrate/alembic… folder, or a file whose name holds `migration`).
DATA_CALLS_IN_MIGRATIONS = [
    ((".rb",), re.compile(r"\bt\s*\.\s*(?:remove|rename|remove_references?|remove_belongs_to|remove_timestamps)\b|"
                          r"\bchange_column\b|\bchange_column_null\b[^\n]*,\s*false\b")),
    ((".py",), re.compile(r"\.\s*alter_column\s*\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*?\b(?:type_\s*=|"
                          r"nullable\s*=\s*False\b)")),
    ((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".php"),
     re.compile(r"(?:\.|->)\s*(?:dropColumns?|renameColumn|removeColumn|dropTimestamps(?:Tz)?|dropSoftDeletes(?:Tz)?|"
                r"dropRememberToken|dropMorphs|dropNullableMorphs)\s*\(")),
    ((".ex", ".exs"), re.compile(r"^\s*(?:remove|remove_if_exists)\s+:\w+|\brename\s+table\s*\(", re.M)),
    ((".kt", ".kts", ".java"), re.compile(r"\b(?:dropColumn|renameColumn)\s*\(")),
]
# A table dropped (in a migration file) or created (any file), by DSL: a drop of a table the same file, or the up
# file of a down file, creates is the undo of that create, not a contract step.
TABLE_ARG = r"\s*\(?\s*(?:name\s*[:=]\s*)?[:\"'`]?(\w+)"
DROP_TABLE_CALL = re.compile(r"\b(?:drop_table|dropTable|dropTableIfExists|DropTable|DeleteModel|Schema\s*::\s*"
                             r"(?:drop|dropIfExists))\b" + TABLE_ARG)
CREATE_TABLE_CALL = re.compile(r"\b(?:create_table|createTable|CreateTable|CreateModel|Schema\s*::\s*create)\b"
                               + TABLE_ARG)
PRISMA_BLOCK = re.compile(r"^\s*(model|type|enum|view)\s+(\w+)\s*\{", re.M)
# The names a DATA-002 statement or call holds (the table and column an `expand_task:` must name).
NAME_RX = [
    re.compile(r"(?i)\bALTER\s+TABLE\s+(?:ONLY\s+)?(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?(" + SQL_NAME + ")"),
    re.compile(r"(?i)\b(?:DROP|RENAME|CHANGE|ALTER|MODIFY)\s+(?!TABLE\b)(?:COLUMN\s+)?(?:IF\s+EXISTS\s+)?(" + SQL_IDENT +
               r")(?:\s+(?:TO\s+)?(" + SQL_IDENT + "))?"),
    re.compile(r"(?i)\b(?:DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?|TRUNCATE\s+(?:TABLE\s+)?(?:ONLY\s+)?)" + TABLES),
    re.compile(r"[\"'`]([A-Za-z_][\w.]*)[\"'`]"),
    re.compile(r"(?<![\w:]):([A-Za-z_]\w*)"),
    re.compile(r"\b(?:table|column|name|model_name|table_name|column_name|new_column_name|tableName|columnName|"
               r"newColumnName|to)\s*[:=]\s*[\"'`:]?([A-Za-z_]\w*)"),
]
PROSE_NAME_RX = [re.compile(r"(?i)\b([A-Za-z_]\w*)\s+(?:column|field|table|attribute|model)s?\b"),
                 re.compile(r"(?i)\b(?:column|field|table|attribute|model)s?\s+[\"'`]?([A-Za-z_][\w.]*)")]
NOT_NAMES = {
    "table", "column", "if", "exists", "not", "null", "only", "to", "as", "cascade", "restrict", "set", "data",
    "type", "drop", "rename", "change", "alter", "modify", "add", "constraint", "default", "index", "key", "primary",
    "foreign", "check", "unique", "using", "is", "valid", "truncate", "temporary", "temp", "the", "a", "an", "old",
    "new", "this", "that", "its", "each", "every", "and", "or", "of", "from", "in", "on", "with", "for", "by", "string",
    "text", "integer", "int", "bigint", "smallint", "boolean", "bool", "datetime", "date", "time", "timestamp",
    "timestamps", "float", "decimal", "numeric", "json", "jsonb", "uuid", "references", "varchar", "char", "true",
    "false", "none", "nil", "columns", "field", "fields", "model", "models", "attribute", "attributes",
}


def is_migration_path(path):
    parts = path.split("/")
    return any(p.lower() in DATA_DIRS for p in parts[:-1]) or "migration" in parts[-1].lower()


def is_schema_path(path):
    """A migration file, a SQL file or a Prisma schema: what an expand step's commit must change."""
    return path.lower().endswith(DATA_SQL_EXT + (".prisma",)) or is_migration_path(path)


def bare_name(ident):
    """`schema."Users"` -> `users`: the last part of a qualified name, unquoted, lower case."""
    return re.split(r"\s*\.\s*", ident.strip())[-1].strip("\"`[]").lower()


def data_names(text, prose=False):
    """The table and column names `text` (a statement, a DSL call, a plan line) names, lower case: SQL ALTER
    TABLE/DROP/RENAME/CHANGE/ALTER/MODIFY/DROP TABLE/TRUNCATE operands, quoted names, Ruby symbols, `table:`/
    `column=`… values; with `prose`, also the word before or after column, field, table, attribute or model."""
    found = set()
    for k, rx in enumerate(NAME_RX + (PROSE_NAME_RX if prose else [])):
        for m in rx.finditer(text):
            for group in m.groups():
                for part in re.split(r"\s*,\s*", group or ""):
                    # a SQL name counts by its last part (not its schema); a quoted `users.email` by both
                    for name in [bare_name(part)] if k < 3 else re.split(r"\s*\.\s*", part):
                        name = name.strip("\"`[]").lower()
                        if re.fullmatch(r"[a-z_$][\w$]*", name) and name not in NOT_NAMES:
                            found.add(name)
    return found


def names_in(text, names):
    """The names of `names` that `text` holds as a whole word (any case)."""
    return {n for n in names if re.search(r"(?<![A-Za-z0-9_])" + re.escape(n) + r"(?![A-Za-z0-9_])", text, re.I)}


def sql_blank(text):
    """SQL `text` with `--` and `/* */` comments blanked (line breaks kept); quoted names and strings stay."""
    out, i, n = list(text), 0, len(text)
    while i < n:
        c = text[i]
        if c in "'\"`":
            j = text.find(c, i + 1)
            i = n if j < 0 else j + 1
            continue
        if text.startswith("--", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            out[i:j] = " " * (j - i)
            i = j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            _blank(out, i, j)
            i = j
            continue
        i += 1
    return "".join(out)


def _top_commas(text):
    """Offsets of the commas of `text` outside brackets and quotes."""
    found, depth, i, n = [], 0, 0, len(text)
    while i < n:
        c = text[i]
        if c in "'\"`":
            j = text.find(c, i + 1)
            i = n if j < 0 else j + 1
            continue
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == "," and depth <= 0:
            found.append(i)
        i += 1
    return found


def _statement(text, at, stop):
    """The statement of `text` around offset `at`: from after the last `stop` character before it to the next."""
    start = max(text.rfind(ch, 0, at) for ch in stop) + 1
    ends = [k for k in (text.find(ch, at) for ch in stop) if k >= 0]
    return text[start:min(ends) if ends else len(text)]


def sql_changes(text, stop=";", sql=True, created=frozenset(), base_valid=lambda: set()):
    """{offset: names} of `text` (comments already blanked) where a statement drops or renames a column, drops a
    table (not one in `created`) or empties one (TRUNCATE), changes a column's type (`ALTER [COLUMN] c [SET DATA]
    TYPE`, SQL Server's `ALTER COLUMN c <type>`, `MODIFY c`) or sets it NOT NULL with no `CHECK (c IS NOT NULL) NOT
    VALID` constraint on that table and column before it (in `text`, or base_valid(): such pairs of the base). An
    ALTER TABLE statement ends at the first character of `stop` (`;`, and in a file of another language the quote
    that ends the string holding it)."""
    hits, valid = {}, set()
    for m in SQL_DROP_RENAME.finditer(text):
        hits[m.start()] = set()
    for m in (SQL_DROP_TABLE if sql else CODE_DROP_TABLE).finditer(text):
        if not {bare_name(t) for t in re.split(r"\s*,\s*", m.group(1))} <= created:
            hits[m.start()] = set()
    for m in (SQL_TRUNCATE if sql else CODE_TRUNCATE).finditer(text):
        hits[m.start()] = set()
    for alter in SQL_ALTER.finditer(text):
        table = bare_name(alter.group(1))
        ends = [k for k in (text.find(ch, alter.end()) for ch in stop) if k >= 0]
        end = min(ends) if ends else len(text)
        body_start = alter.end()
        body = text[body_start:end]
        starts = [0] + [k + 1 for k in _top_commas(body)]
        for s in starts:
            clause = re.match(r"\s*", body[s:])
            at = s + clause.end()
            rest = body[at:]
            check = SQL_NOT_VALID.match(rest)
            if check:
                valid.add((table, bare_name(check.group(1))))
                continue
            col = SQL_ALTER_COLUMN.match(rest)
            if col and col.group(3).strip("\"`[]").upper() not in SQL_NOT_COLUMN:
                words = [w.upper() for w in col.groups()[3:] if w]
                pair = (table, bare_name(col.group(3)))
                if col.group(1).upper() == "MODIFY" or words[:1] == ["TYPE"] or words == ["SET", "DATA", "TYPE"] or (
                        col.group(2) and words and words[0] not in SQL_KEEP_TYPE | {"TYPE"}) or (
                        words == ["SET", "NOT", "NULL"] and pair not in valid and pair not in base_valid()):
                    hits[body_start + at] = set()
                continue
            m = re.match(r"(?i)(DROP|RENAME|CHANGE)\s+(?:COLUMN\s+)?(?:IF\s+EXISTS\s+)?(" + SQL_IDENT + r")"
                         r"(?:\s+(" + SQL_IDENT + r"))?", rest)
            if not m:
                continue
            verb, first, second = m.group(1).upper(), m.group(2), m.group(3)
            bare = first.strip("\"`[]").upper()
            if verb in ("DROP", "RENAME") and bare in SQL_NOT_COLUMN and \
                    not re.match(r"(?i)(?:DROP|RENAME)\s+COLUMN\b", rest):
                continue
            if verb == "RENAME" and not re.match(r"(?i)RENAME\s+(?:COLUMN\s+)?" + SQL_IDENT + r"\s+TO\b", rest):
                continue
            if verb == "CHANGE":
                if not second or first.strip("\"`[]").lower() == second.strip("\"`[]").lower():
                    continue
            hits[body_start + at] = set()
    for at in hits:
        hits[at] = data_names(_statement(text, at, stop))
    return hits, valid


# Lock risks (DATA-002 too): a statement that holds a long lock on a table that already has rows (not one the same
# file creates). Any engine: `ADD [COLUMN] c <type> … NOT NULL` with no DEFAULT (fails on a table with rows, or
# rewrites it). On PostgreSQL only: CREATE [UNIQUE] INDEX, DROP INDEX, REINDEX and REFRESH MATERIALIZED VIEW without
# CONCURRENTLY; ADD … FOREIGN KEY or CHECK without NOT VALID; ADD UNIQUE / PRIMARY KEY without USING INDEX; ADD COLUMN
# with a volatile DEFAULT or GENERATED … STORED (a table rewrite); VACUUM FULL, CLUSTER, LOCK TABLE, SET TABLESPACE.
SQL_INDEX = re.compile(r"(?i)\bCREATE\s+(?:UNIQUE\s+)?INDEX\b(?!\s+CONCURRENTLY)(?:\s+IF\s+NOT\s+EXISTS)?(?:\s+" +
                       SQL_IDENT + r")?\s+ON\s+(?:ONLY\s+)?(" + SQL_NAME + r")")
CODE_INDEX = re.compile(r"\bCREATE\s+(?:UNIQUE\s+)?INDEX\b(?!\s+CONCURRENTLY)(?:\s+IF\s+NOT\s+EXISTS)?(?:\s+" +
                        SQL_IDENT + r")?\s+ON\s+(?:ONLY\s+)?(" + SQL_NAME + r")")
PG_STATEMENT = re.compile(r"(?i)\b(?:DROP\s+INDEX|REINDEX(?:\s+\(\w+\))?\s+(?:INDEX|TABLE|SCHEMA|DATABASE))\b"
                          r"(?!\s+CONCURRENTLY)|\bREFRESH\s+MATERIALIZED\s+VIEW\b(?!\s+CONCURRENTLY)|"
                          r"\bVACUUM\s+(?:\(\s*)?FULL\b|\bCLUSTER\s+" + SQL_IDENT + r"|\bLOCK\s+TABLE\b")
VOLATILE_DEFAULT = re.compile(r"(?i)\bDEFAULT\s+\(?\s*(?:random|gen_random_uuid|uuid_generate_v[14]|clock_timestamp|"
                              r"timeofday|nextval)\s*\(|\bGENERATED\s+ALWAYS\s+AS\s*\(.*\bSTORED\b")
FILLED = re.compile(r"(?i)\bDEFAULT\b|\bGENERATED\b|\bIDENTITY\b|\b(?:BIG|SMALL)?SERIAL\d?\b|\bAUTO_?INCREMENT\b")
# Migration DSLs on PostgreSQL: Rails add_index without algorithm: :concurrently, add_foreign_key without validate:
# false, add_column … null: false without default:; Django AddIndex / AddConstraint (not …Concurrently); Alembic
# create_index without postgresql_concurrently=True, add_column(… nullable=False) without server_default.
LOCK_CALLS = [
    ((".rb",), re.compile(r"\badd_index\b(?![^\n]*algorithm:\s*:concurrently)|\badd_foreign_key\b(?![^\n]*validate:"
                          r"\s*false)|\badd_column\b(?=[^\n]*null:\s*false)(?![^\n]*default:)"), True),
    ((".py",), re.compile(r"\bmigrations\s*\.\s*Add(?:Index|Constraint)\s*\(|\bop\s*\.\s*create_index\s*\("
                          r"(?![^)]*postgresql_concurrently\s*=\s*True)|\bop\s*\.\s*add_column\s*\((?=(?:[^()]|"
                          r"\([^()]*\))*nullable\s*=\s*False)(?!(?:[^()]|\([^()]*\))*server_default)"), True),
]


def is_postgres(head, cache={}):
    """True when the head names PostgreSQL in a config, manifest, schema or migration file (a `postgres` URL or
    adapter, the `pg`/`psycopg`/`asyncpg`/`postgres` driver, a Prisma `provider = "postgresql"`) or a migration
    uses CONCURRENTLY."""
    key = (REPO, head)
    if key not in cache:
        done = subprocess.run(["git", "-C", REPO, "grep", "-l", "-I", "-i", "-E",
                               r"postgres|psycopg|asyncpg|concurrently|\"pg\"|'pg'", head, "--",
                               "*.yml", "*.yaml", "*.toml", "*.json", "*.prisma", ".env*", "*.env", "*.properties",
                               "*.ini", "*.cfg", "*.conf", "Gemfile", "*.gemspec", "*.gradle", "*.gradle.kts",
                               "pom.xml", "go.mod", "requirements*.txt", "Pipfile", "setup.py", "*.sql", "*.psql",
                               "*.pgsql", "*.exs", "Cargo.toml", "*.csproj", "docker-compose*", "compose*"],
                              capture_output=True)
        cache[key] = bool(done.stdout.strip())
    return cache[key]


def lock_changes(text, stop, sql, created, postgres):
    """{offset: names} of `text` (comments blanked) where a statement takes a long lock on a table that has rows:
    the rules above; a table in `created` (the same file creates it) is empty and exempt."""
    hits = {}
    if postgres:
        for m in (SQL_INDEX if sql else CODE_INDEX).finditer(text):
            if bare_name(m.group(1)) not in created:
                hits[m.start()] = {bare_name(m.group(1))}
        for m in PG_STATEMENT.finditer(text):
            if sql or m.group(0).isupper():
                hits[m.start()] = set()
    for alter in SQL_ALTER.finditer(text):
        table = bare_name(alter.group(1))
        if table in created:
            continue
        ends = [k for k in (text.find(ch, alter.end()) for ch in stop) if k >= 0]
        body = text[alter.end():min(ends) if ends else len(text)]
        for s0 in [0] + [k + 1 for k in _top_commas(body)]:
            nxt = [k for k in _top_commas(body) if k >= s0]
            clause = body[s0:nxt[0] if nxt else len(body)].strip()
            add = re.match(r"(?i)ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(?!CONSTRAINT\b|FOREIGN\b|CHECK\b|UNIQUE\b|"
                           r"PRIMARY\b|INDEX\b|KEY\b)(" + SQL_IDENT + r")\s+\w", clause)
            at = alter.end() + s0 + (len(body[s0:]) - len(body[s0:].lstrip()))
            if add and re.search(r"(?i)\bNOT\s+NULL\b", clause) and not FILLED.search(clause):
                hits[at] = {table, bare_name(add.group(1))}
            elif not postgres:
                continue
            elif add and VOLATILE_DEFAULT.search(clause):
                hits[at] = {table, bare_name(add.group(1))}
            elif re.match(r"(?i)ADD\s+(?:CONSTRAINT\s+" + SQL_IDENT + r"\s+)?(?:FOREIGN\s+KEY|CHECK)\b", clause) and \
                    not re.search(r"(?i)\bNOT\s+VALID\b", clause):
                hits[at] = {table} | data_names(clause)
            elif re.match(r"(?i)ADD\s+(?:CONSTRAINT\s+" + SQL_IDENT + r"\s+)?(?:UNIQUE|PRIMARY\s+KEY)\b", clause) and \
                    not re.search(r"(?i)\bUSING\s+INDEX\b", clause):
                hits[at] = {table}
            elif re.match(r"(?i)SET\s+TABLESPACE\b", clause):
                hits[at] = {table}
    return hits


def prisma_fields(text):
    """{model: ({column}, line of `model X {`, table)} of a Prisma schema: a field's column is its `@map("…")` or
    its name; a relation field (its type is a model of the schema, or it carries @relation) has no column; the
    table is the model's `@@map("…")` or its name."""
    blocks, models = [], set()
    for m in PRISMA_BLOCK.finditer(text):
        if m.group(1) == "model":
            models.add(m.group(2))
        close = text.find("\n}", m.end())
        close = len(text) if close < 0 else close
        blocks.append((m.group(1), m.group(2), text.count("\n", 0, m.start(1)) + 1, text[m.end():close]))
    fields = {}
    for kind, name, line, body in blocks:
        if kind != "model":
            continue
        columns = set()
        for raw in body.split("\n"):
            code = raw.split("//", 1)[0].strip()
            f = re.match(r"(\w+)\s+(\w+)(\[\])?(\?)?(.*)$", code)
            if not f or code.startswith("@@"):
                continue
            if f.group(2) in models or "@relation" in f.group(5):
                continue
            mapped = re.search(r"@map\(\s*(?:name\s*:\s*)?\"([^\"]+)\"", f.group(5))
            columns.add(mapped.group(1) if mapped else f.group(1))
        table = re.search(r"@@map\(\s*(?:name\s*:\s*)?\"([^\"]+)\"", body)
        fields[name] = (columns, line, table.group(1) if table else name)
    return fields


def show(rev, path):
    done = subprocess.run(["git", "-C", REPO, "show", f"{rev}:{path}"], capture_output=True)
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


DATA_HINT = re.compile(r"(?i)drop|renam|remov|change|truncat|alter|modify|delete|nullable|type_|not\s+null|\btype\b|"
                       r"index|constraint|foreign|add_column|vacuum|cluster|lock\s+table|refresh|tablespace")


def _code(path, text):
    """A file's text for DATA-002: SQL with comments blanked; another language with its comment lines blanked
    (SQL sits in its strings, so strings stay)."""
    if path.lower().endswith(DATA_SQL_EXT):
        return sql_blank(text)
    return "\n".join(" " * len(l) if is_comment(l) else l for l in text.split("\n"))


def created_tables(head, path, code):
    """The tables `code` (the file `path`) creates, SQL or DSL, and those its up file creates when it is a down
    file (`…down.sql` -> `…up.sql`)."""
    texts = [code]
    name = path.rsplit("/", 1)[-1]
    k = name.lower().rfind("down")
    if k >= 0:
        up = path[:len(path) - len(name)] + name[:k] + ("Up" if name[k] == "D" else "up") + name[k + 4:]
        other = show(head, up)
        if other is not None:
            texts.append(_code(up, other))
    return {bare_name(m.group(1)) for t in texts for rx in (SQL_CREATE_TABLE, CREATE_TABLE_CALL)
            for m in rx.finditer(t)}


def _call_segment(code, start, end):
    """The text of the DSL call matched at code[start:end]: to its closing `)` when a `(` follows on its line, to
    the next `>` for an XML tag, else its line and the deeper-indented lines after it (YAML, Ruby, Elixir)."""
    line_end = code.find("\n", end)
    line_end = len(code) if line_end < 0 else line_end
    if code[start] == "<":
        j = code.find(">", end)
        return code[start:len(code) if j < 0 else j + 1]
    p = code.find("(", start, line_end)
    if p >= 0:
        depth, j = 0, p
        while j < min(len(code), p + 4000):
            depth += {"(": 1, ")": -1}.get(code[j], 0)
            if depth == 0:
                break
            j += 1
        return code[start:j + 1]
    line_start = code.rfind("\n", 0, start) + 1
    indent = len(code[line_start:line_end]) - len(code[line_start:line_end].lstrip(" \t-"))
    seg_end = line_end
    for _ in range(12):
        nxt = code.find("\n", seg_end + 1)
        nxt = len(code) if nxt < 0 else nxt
        line = code[seg_end + 1:nxt]
        if seg_end >= len(code) or not line.strip() or len(line) - len(line.lstrip(" \t")) <= indent:
            break
        seg_end = nxt
    return code[start:seg_end]


def base_not_valid(base, cache={}):
    """{(table, column)} with a `CHECK (c IS NOT NULL) NOT VALID` constraint in a production file of the base."""
    key = (REPO, base)
    if key not in cache:
        pairs = set()
        done = subprocess.run(["git", "-C", REPO, "grep", "-l", "-z", "-I", "-i", "-E", "not[[:space:]]+valid", base,
                               "--"], capture_output=True)
        for item in done.stdout.decode("utf-8", "replace").split("\0"):
            path = item.split(":", 1)[1] if ":" in item else ""
            text = show(base, path) if path and not is_test(path) and not path.lower().endswith(DOC_EXT) else None
            if text is not None:
                sql = path.lower().endswith(DATA_SQL_EXT)
                pairs |= sql_changes(_code(path, text), ";" if sql else ";\"'`", sql)[1]
        cache[key] = pairs
    return cache[key]


def data_changes(base, head, path, added):
    """{HEAD line: names}, among `added` (the lines the diff adds), where `path` drops, renames, empties or rewrites
    stored data (DATA-002): SQL anywhere (a comment aside), a migration DSL call by its language (some only in a
    migration file); `names` are the table and column it names."""
    low = path.lower()
    sql, migration = low.endswith(DATA_SQL_EXT), is_migration_path(path)
    calls = [rx for exts, rx in DATA_CALLS if low.endswith(exts)]
    if migration:
        calls += [rx for exts, rx in DATA_CALLS_IN_MIGRATIONS if low.endswith(exts)]
    text = show(head, path)
    if text is None:
        return {}
    code = _code(path, text)
    created = created_tables(head, path, code)
    hits = sql_changes(code, ";" if sql else ";\"'`", sql, created, lambda: base_not_valid(base))[0]
    postgres = is_postgres(head)
    for at, names in lock_changes(code, ";" if sql else ";\"'`", sql, created, postgres).items():
        hits.setdefault(at, set()).update(names)
    if migration and postgres:
        for exts, rx, _pg in LOCK_CALLS:
            if low.endswith(exts):
                for m in rx.finditer(code):
                    seg = _call_segment(code, m.start(), m.end())
                    names = data_names(seg)
                    if not names & created:
                        hits.setdefault(m.start(), set()).update(names)
    for rx in calls:
        for m in rx.finditer(code):
            hits.setdefault(m.start(), set()).update(data_names(_call_segment(code, m.start(), m.end())))
    if migration:
        for m in DROP_TABLE_CALL.finditer(code):
            if bare_name(m.group(1)) not in created:
                hits.setdefault(m.start(), set()).update(
                    {bare_name(m.group(1))} | data_names(_call_segment(code, m.start(), m.end())))
    found = {}
    for offset, names in hits.items():
        line = code.count("\n", 0, offset) + 1
        if line in added:
            found.setdefault(line, set()).update(names)
    return found


def prisma_dropped(base, head, old_path, path):
    """[(HEAD line of `model X {`, [columns], names)] for each model of the Prisma schema `path` that keeps fewer
    columns than it had on base (a field removed, renamed, or its @map changed). A model removed whole is not
    counted. `names`: the columns, the model and its table."""
    before, after = show(base, old_path), show(head, path)
    if before is None or after is None:
        return []
    old, new = prisma_fields(before), prisma_fields(after)
    found = []
    for model in sorted(new):
        if model in old:
            gone = sorted(old[model][0] - new[model][0])
            if gone:
                names = {g.lower() for g in gone} | {model.lower(), new[model][2].lower(), old[model][2].lower()}
                found.append((new[model][1], gone, names))
    return sorted(found)


def prisma_models_removed(base, head, production):
    """[(base path, base line of `model X {`, [columns], names)] for each model of a changed or deleted Prisma
    schema of the base that no Prisma file of the head still holds: neither the model's name nor its table (its
    `@@map`) is a model or table on head (a model moved to another file of a multi-file schema, or renamed with the
    same `@@map`, keeps its table). `names`: the model, its table and its columns."""
    raw = git("diff", "--name-status", "-z", "-M", base, head, "--").split("\0")
    olds, i = [], 0
    while i < len(raw) - 1:
        status = raw[i]
        if status[:1] in ("R", "C"):
            old, i = raw[i + 1], i + 3
        else:
            old, i = raw[i + 1], i + 2
        if status[:1] in ("M", "R", "D") and old.lower().endswith(".prisma") and not in_skip_dir(old) and \
                not (is_test(old) and old not in production):
            olds.append(old)
    if not olds:
        return []
    kept = set()
    for path in git("ls-tree", "-r", "--name-only", "-z", head).split("\0"):
        if path.lower().endswith(".prisma") and not in_skip_dir(path) and not (is_test(path) and
                                                                                 path not in production):
            for model, (_cols, _line, table) in prisma_fields(show(head, path) or "").items():
                kept |= {model.lower(), table.lower()}
    found = []
    for old in olds:
        for model, (columns, line, table) in sorted(prisma_fields(show(base, old) or "").items()):
            if model.lower() not in kept and table.lower() not in kept:
                found.append((old, line, sorted(columns), {model.lower(), table.lower()} | {c.lower() for c in columns}))
    return found


EXPAND_REF = re.compile(r"^(?:PR\s*#(\d+)|#(\d+)|([a-z0-9][a-z0-9-]{0,39}))(?=\s|$)")
EXPAND_CACHE = {}


def _git_in(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True).stdout.decode("utf-8",
                                                                                                    "replace")


def expand_commits(repo, base, ref):
    """The commits reachable from `base` that merged the expand step `ref`: ("pr", n) by its merge or squash
    subject (`Merge pull request #<n> …`, `… (#<n>)`), ("slug", s) by its trailer `Task: <s>` or the merge of its
    branch `task/<s>`."""
    kind, value = ref
    if kind == "pr":
        rx = re.compile(r"^Merge pull request #" + value + r"\b|\(#" + value + r"\)\s*$")
        rows = [r.split(" ", 1) for r in _git_in(repo, "log", "--format=%H %s", base).splitlines()]
        return [r[0] for r in rows if len(r) == 2 and rx.search(r[1])]
    slug = re.escape(value)
    rx = re.compile(r"(?m)^Task:[ \t]*" + slug + r"[ \t]*$|^Merge (?:pull request #\d+ from \S*?|branch '(?:\S*/)?)"
                    r"task/" + slug + r"(?:'|\s|$)")
    rows = [r.split("\x01", 1) for r in _git_in(repo, "log", "--format=%H%x01%B%x00", base).split("\x00")]
    return [r[0].strip() for r in rows if len(r) == 2 and rx.search(r[1])]


def commit_files(repo, sha):
    """The paths commit `sha` changes against its first parent (all of its tree for a root commit)."""
    parents = _git_in(repo, "rev-list", "--parents", "-n", "1", sha).split()[1:]
    span = [parents[0], sha] if parents else ["--root", sha]
    return [p for p in _git_in(repo, "diff-tree", "-r", "--no-commit-id", "--name-only", "--no-renames", "-z",
                               *span).split("\0") if p]


def expand_merged(base, entry, names, repo=None):
    """(ref, problem) for the text of one `expand_task:` entry (`<slug|PR #n> — <what it expanded>`, continuation
    lines included) on the commit `base` of the repository `repo` (default: --repo). `ref` is `#<n>` or the slug
    (None when the entry does not start with one). `problem` is None when a commit reachable from `base` merged
    that step (expand_commits), one such commit changes a migration or schema file (is_schema_path) and the entry
    names, as a whole word in any case, one of `names` (the table and column of the change: data_names); else it
    says why not (`is not merged on the base <sha>`, `(commit <sha>) changes no migration or schema file`, `names
    none of <names>`). check_plan.py imports it, so the plan and the gate clear the same expand steps."""
    repo = repo or REPO
    m = EXPAND_REF.match(str(entry or "").split("\n", 1)[0].strip())
    if not m:
        return None, "does not start with <slug|PR #n>"
    ref = ("pr", m.group(1) or m.group(2)) if (m.group(1) or m.group(2)) else ("slug", m.group(3))
    shown = f"#{ref[1]}" if ref[0] == "pr" else ref[1]
    key = (os.path.abspath(repo), base, ref)
    if key not in EXPAND_CACHE:
        try:
            short = _git_in(repo, "rev-parse", "--short=12", base).strip()
            commits = expand_commits(repo, base, ref)
            if not commits:
                EXPAND_CACHE[key] = f"is not merged on the base {short}"
            elif not any(is_schema_path(p) for c in commits for p in commit_files(repo, c)):
                EXPAND_CACHE[key] = f"(commit {commits[0][:12]}) changes no migration or schema file"
            else:
                EXPAND_CACHE[key] = None
        except (subprocess.CalledProcessError, OSError):
            EXPAND_CACHE[key] = f"cannot be read on the base {base} (git failed)"
    problem = EXPAND_CACHE[key]
    wanted = sorted({str(n).lower() for n in names if n})
    if problem is None and not names_in(str(entry), wanted):
        problem = "names none of " + (", ".join(wanted) or "the changed tables or columns (none read)")
    return shown, problem


def rust_test_lines(head, path, cache):
    """HEAD line numbers inside the `#[cfg(test)]` modules of a Rust file (oracle.py's reading of them)."""
    if path not in cache:
        from oracle import rust_test_mods  # noqa: E402  (oracle.py imports this file: import it late)
        done = subprocess.run(["git", "-C", REPO, "show", f"{head}:{path}"], capture_output=True)
        data = done.stdout if done.returncode == 0 else b""
        lines = set()
        for a, b in rust_test_mods(data) or []:
            lines.update(range(data[:a].count(b"\n") + 1, data[:b].count(b"\n") + 2))
        cache[path] = lines
    return cache[path]


# Go: a type assertion `x.(T)` panics when x holds another type, unless it is the last value of a two-value
# assignment (`v, ok := x.(T)`, `if v, ok := x.(T); ok {`); `x.(type)` is a type switch.
GO_ASSERT = re.compile(r"(?<=[\w)\]])\.\((?!\s*type\s*\))")
GO_COMMA_OK = re.compile(r"^\s*(?:(?:else\s+)?if\s+|var\s+)?[\w.\[\]]+\s*,\s*[\w.]+\s*:?=(?!=)")
# Java: Optional's `get()` (and OptionalInt's getAsInt()…) throws when it is empty: on a call that returns an
# Optional, or on a name the file declares as an Optional (a variable, field, parameter or method).
JAVA_GET = r"\s*\.\s*(?:get|getAsInt|getAsLong|getAsDouble)\s*\(\s*\)"
PAREN = r"\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)"
JAVA_OPT_CALL = re.compile(r"\b(?:findFirst|findAny|findById|max|min|reduce|Optional\s*\.\s*(?:of|ofNullable|empty))"
                           r"\s*" + PAREN + JAVA_GET)
JAVA_OPT_DECL = re.compile(r"\bOptional(?:Int|Long|Double)?\b\s*(?:<(?:[^<>]|<(?:[^<>]|<[^<>]*>)*>)*>)?\s+(\w+)|"
                           r"\bvar\s+(\w+)\s*=\s*(?:Optional\s*\.|[\w.]*\.\s*(?:findById|findFirst|findAny)\s*\()")


def go_unchecked(code):
    """True when the Go code line holds a type assertion without its `, ok`."""
    for m in GO_ASSERT.finditer(code):
        depth, j = 1, m.end()
        while j < len(code) and depth:
            depth += {"(": 1, ")": -1}.get(code[j], 0)
            j += 1
        rest = code[j:].strip()
        if not (GO_COMMA_OK.match(code) and (not rest or rest.startswith(";"))):
            return True
    return False


def java_names(code):
    """The names a Java file (its code) declares as an Optional."""
    return {m.group(1) or m.group(2) for m in JAVA_OPT_DECL.finditer(code)}


def java_optional_get(code, names=None):
    """True when the Java code line takes a value out of an Optional with get() (`names`: java_names of the file;
    None: the names this line declares)."""
    if JAVA_OPT_CALL.search(code):
        return True
    names = java_names(code) if names is None else names
    return bool(names) and re.search(r"\b(?:" + "|".join(sorted(map(re.escape, names))) + r")\s*(?:" + PAREN +
                                     r")?" + JAVA_GET, code) is not None


def unwrap_lines(head, path, cache):
    """(lines, code lines, Java Optional names) of the HEAD file `path` for ERR-UNWRAP, comments and strings
    blanked over the whole file (unwrap_code; code_lines for Go and Java); None when it cannot be read or its
    reading does not close at the end of the file (each line is then read alone, code_only)."""
    if path not in cache:
        text = show(head, path)
        if text is None:
            code, closed = "", False
        elif path.endswith((".go", ".java")):
            code, closed = code_lines(path, text), True
        else:
            code, closed = unwrap_code(path, text)
        names = java_names(code) if path.endswith(".java") else None
        cache[path] = (text.split("\n"), code.split("\n"), names) if closed else None
    return cache[path]


def unwrap_hit(path, text, line_no=None, lines=None):
    """True when the code part of the line forces a value out (ERR-UNWRAP). With `lines` (unwrap_lines of the
    HEAD file) the line is read in its file: a line inside a block comment, a multi-line string or a template
    literal is no code, the code of a string interpolation is; without, the line is read alone."""
    rules = [rx for exts, rx in UNWRAP if path.endswith(exts)]
    if not rules:
        return False
    code, names = None, None
    if lines and line_no and line_no <= len(lines[0]) and lines[0][line_no - 1].rstrip("\r") == text:
        code, names = lines[1][line_no - 1], lines[2]
    if code is None:
        code = code_only(path, text)
    return any(rx(code, names) if callable(rx) else rx.search(code) for rx in rules)


def sec_002_values(path, text):
    """The values that make `sec_002(path, text)` true (_secrets.sec_002_values, else read with its patterns)."""
    if hasattr(_secrets, "sec_002_values"):
        return _secrets.sec_002_values(path, text)
    found = [m.group("dq") or m.group("sq") for m in _secrets.SEC_002.finditer(text)
             if _secrets.secret_name(m.group("key"))
             and not _secrets.SEC_002_PLACEHOLDER.fullmatch(m.group("dq") or m.group("sq"))]
    name = (path or "").rsplit("/", 1)[-1].lower()
    if name and (name.endswith(_secrets.CONFIG_FILES) or name.startswith(".env")):
        m = _secrets.SEC_002_BARE.match(text)
        if m and _secrets.secret_name(m.group("key")):
            found.append(m.group("val").rstrip(","))
    return found


def fixture_only(path, text):
    """True when every SEC-002 value on the line is a fixture placeholder. A hit whose values cannot be read is
    never one (the finding stays critical)."""
    values = sec_002_values(path, text)
    return bool(values) and all(is_placeholder(v) for v in values)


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


def token_files(head):
    """The design-token files on `head` (TOKEN_FILE), build and vendored folders aside."""
    names = git("-c", "core.quotePath=false", "ls-tree", "-r", "--name-only", head).split("\n")
    return sorted(n for n in names if n and TOKEN_FILE.search(n) and not in_skip_dir(n))


def ui_literal(text):
    """True when the line, its comments left out, holds a raw hex colour or px/dp/sp size (UI-001). A `#name`
    that is a link target (`href="#top"`, `url(#clip)`) or a zero size is not one."""
    code = re.sub(r"/\*.*?\*/|<!--.*?-->", "", text)
    code = re.sub(r"(?:^|\s)//.*$", "", code)
    code = UI_NOT_LITERAL.sub("", code)
    for rx in UI_LITERAL:
        for m in rx.finditer(code):
            if not re.fullmatch(r"(?:0*\.)?0+\.?(?:px|dp|sp)", m.group(0)):
                return True
    return False


# ---- GUARD-001 and SEC-001 on removed lines ------------------------------------------------------------------------
# A guard a production line of the base held, by kind; the first pattern that matches the line's code names it.
WEAK_AUTH = r"\b(?:current_?user|currentUser|is_?admin|isAdmin|is_?owner|isOwner|is_?authenticated|isAuthenticated|" \
            r"is_?staff|is_?superuser|role|roles|permissions?|logged_?in|loggedIn|session)\b"
GUARDS = [
    ("auth", re.compile(
        r"\b(?:login_required|permission_required|user_passes_test|staff_member_required|admin_required|"
        r"require_?auth\w*|requireAuth\w*|requires_?auth\w*|require_?(?:user|admin|login|role)\w*|"
        r"requireUser|requireAdmin|requireLogin|requireRole|authenticate\w*|ensure_?authenticated|"
        r"ensureAuthenticated|ensure_?logged_?in|authori[sz]e\w*|Authori[sz]e\w*|PreAuthorize|PostAuthorize|Secured|"
        r"RolesAllowed|has_?perm\w*|hasPermission|has_?role|hasRole|hasAuthority|hasAnyRole|check_?permission\w*|"
        r"checkPermission\w*|policy_scope|verify_authenticity_token|protect_from_forgery|csrf\w*|Csrf\w*|"
        r"verify_?jwt\w*|jwt_required|verify_?token\w*|verifyToken\w*|jwt\s*\.\s*verify|passport\s*\.\s*authenticate|"
        r"rate_?limit\w*|rateLimit\w*|throttle\w*|verify\s*=\s*True|rejectUnauthorized\s*:\s*true|"
        r"httpOnly\s*:\s*true|secure\s*:\s*true)\b")),
    ("auth", re.compile(r"^\s*(?:if|unless|elif|elsif|else\s+if|guard|when|assert|require|abort|deny)\b.*" + WEAK_AUTH +
                        r"|" + WEAK_AUTH + r".*\b(?:raise|throw|abort|deny|forbid\w*|401|403|Unauthori[sz]ed|"
                        r"Forbidden)\b")),
    ("error", re.compile(
        r"\bcatch\b|\bexcept\b[^:]*:|\brescue\b|\bif\s+err\s*!=\s*nil\b|\.\s*catch\s*\(|\brecover\s*\(\s*\)|"
        r"\bon_?[Ee]rror\b|\breturn\s+Err\s*\(|\breturn\b[^;\n]*,\s*err\b|\bthrow\b|\braise\b|\bpanic\s*\(|"
        r"\bfinally\b|\bdefer\b")),
    ("validation", re.compile(
        r"\b(?:validat\w*|Validat\w*|assert\w*|precondition\w*|Precondition\w*|sanitiz\w*|Sanitiz\w*|"
        r"escape\w*|htmlspecialchars|strip_tags|bleach|ValueError|TypeError|RangeError|IllegalArgument\w*|"
        r"IllegalState\w*|ArgumentException|ArgumentNullException|ArgumentOutOfRange\w*|Invalid\w*|"
        r"BadRequest\w*|UnprocessableEntity|safeParse|is_?valid|isValid|max_?length|maxLength|min_?length|minLength|"
        r"allow_?list|allowlist|whitelist|requireNonNull|checkNotNull|checkArgument|checkState)\b|"
        r"\b(?:require|check|assert)\s*\(|\bschema\s*\.\s*(?:parse|validate)\b")),
    ("unwrap", re.compile(
        r"\bif\s+let\b|\bguard\s+let\b|\bwhile\s+let\b|\?\?|\?\.|\?:|\bis\s+(?:not\s+)?None\b|"
        r"[!=]==?\s*(?:null|nil|None|undefined)\b|\b(?:null|nil|undefined)\s*[!=]==?|\bunwrap_or\w*|\bok_or\w*|"
        r"\bisPresent\b|\bisEmpty\b|\bifPresent\w*|\borElse\w*|\bgetOrElse\b|\bgetOrDefault\b|"
        r",\s*ok\s*:?=|\bif\s*!?\s*ok\b|\blet\s+Some\b|\bNone\s*=>|\bletNotNull\b|\bhas_?key\b|"
        r"\bhasOwnProperty\b")),
]
# A line that opens a definition: a guard inside a definition the same hunk removes went with its code.
DEF_LINE = re.compile(
    r"^\s*(?:(?:export|public|private|protected|internal|static|async|override|open|final|suspend|inline|"
    r"pub(?:\s*\([^)]*\))?|unsafe|abstract|default|extern\s+\S+)\s+)*"
    r"(?:def|function|fn|func|fun|class|struct|enum|impl|interface|trait|module|object|sub|procedure)\b|"
    r"^\s*(?:[\w<>\[\],.?]+\s+)+\w+\s*\([^;]*\)\s*(?:throws\s+[\w.,\s]+)?\{?\s*$|"
    r"^\s*(?:export\s+)?(?:const|let|var)\s+\w+\s*=\s*(?:async\s*)?(?:function\b|\([^)]*\)\s*=>|\w+\s*=>)")
DECORATOR = re.compile(r"^\s*(?:@|\[)\w")
# A stub the change replaces is no guard: `raise NotImplementedError`, `todo!()`, UnsupportedOperationException …
STUB = re.compile(r"(?i)NotImplemented|UnsupportedOperation|\btodo!|\bunimplemented!|not\s+(?:yet\s+)?implemented")


def norm_code(path, text):
    """The code of one line, string literals and comments blanked, all whitespace removed."""
    return re.sub(r"\s+", "", code_only(path, text))


def guard_of(path, text):
    """(kind, token) of the first guard the line's code holds, or None. Strings and comments are not code; a name
    in a decorator or annotation (`@login_required`, `[Authorize]`) counts."""
    code = code_only(path, text)
    if DECORATOR.match(text):
        code = text
    if STUB.search(text):
        return None
    for kind, rx in GUARDS:
        m = rx.search(code)
        if m:
            return kind, m.group(0).strip()
    return None


def removed_findings(base, head, production):
    """GUARD-001 (critical) for each removed production line that holds a guard (an auth or permission check, a
    validation, an error branch, an unwrap guard) the diff does not replace; SEC-001 (critical) for each removed line
    that holds a credential no added line holds again (still in the base's history: rotate it). Findings name the
    base path and line, with `removed=<kind|secret>`.
    Replaced: the same code (whitespace aside) is an added line anywhere in the diff (a move); an added line of the
    same hunk holds a guard of the same kind (rewritten in place); the guard's name, when it is a word of 6 or more
    characters (`login_required`, `validate_email`), is on an added line anywhere (moved into a helper or a
    middleware). Not counted: a guard under a definition, or a decorator above one, that the same hunk removes
    (the code it guarded went with it), test files (unless --production-path), docs, comment lines, lockfiles and
    build directories (SEC-001 still reads those)."""
    found = hunks(base, head)
    added_code, added_text = set(), []
    for _old, new, _rem, add in found:
        for _n, text in add:
            added_code.add(norm_code(new, text))
            added_text.append(text)
    added_all = "\n".join(added_text)
    findings = []
    for old, new, removed, added in found:
        skip = in_skip_dir(old) or is_lockfile(old)
        for n, text in removed:
            if any(re.search(p, text) for p in SEC_001) and not any(
                    m.group(0) in added_all for p in SEC_001 for m in re.finditer(p, text)):
                findings.append({"rule": "SEC-001", "severity": "critical", "path": old, "line": n,
                                 "removed": "secret"})
        if skip or old.lower().endswith(DOC_EXT) or (is_test(old) and old not in production and
                                                      new not in production):
            continue
        hunk_kinds = {g[0] for g in (guard_of(new, t) for _n, t in added if not is_comment(t)) if g}
        # a definition this hunk removes and does not write again (no definition among its added lines)
        def_gone = not any(DEF_LINE.search(code_only(new, t)) for _n, t in added)
        gone_def = False
        for k, (n, text) in enumerate(removed):
            if is_comment(text) or not text.strip():
                continue
            if def_gone and DEF_LINE.search(code_only(old, text)) and norm_code(old, text) not in added_code:
                gone_def = True
            guard = guard_of(old, text)
            if not guard:
                continue
            kind, token = guard
            above_def = def_gone and DECORATOR.match(text) and any(
                DEF_LINE.search(code_only(old, t)) and norm_code(old, t) not in added_code for _m, t in removed[k + 1:])
            if gone_def or above_def or norm_code(old, text) in added_code or kind in hunk_kinds or (
                    re.fullmatch(r"\w{6,}", token) and re.search(r"(?<!\w)" + re.escape(token) + r"(?!\w)",
                                                                added_all)):
                continue
            findings.append({"rule": "GUARD-001", "severity": "critical", "path": old, "line": n, "removed": kind})
    return findings


class Unreadable(Exception):
    """--journal cannot be read (exit 1)."""


def expand_data(findings, base, journal):
    """With --journal, a DATA-002 finding becomes `info` with `expand=<slug|#n>` when an `expand_task:` entry
    clears it (expand_merged: merged on `base`, its commit changes a migration or schema file, the entry names the
    finding's table or column; the first such entry). Returns the notes on the entries that clear nothing."""
    data = [f for f in findings if f["rule"] == "DATA-002"]
    if not journal:
        return []
    import _journal  # noqa: E402
    text = _journal.read_journal(journal)
    if text is None:
        raise Unreadable(f"--journal {journal}: cannot be read")
    entries = [t for p, t in _journal.journal_entries(text) if p == "expand_task"] if data else []
    notes = []
    for f in data:
        for entry in entries:
            shown, problem = expand_merged(base, entry, f.get("names", []))
            if shown is None:
                continue
            if problem is None:
                f["severity"], f["expand"] = "info", shown
                break
            where = f" (DATA-002 at {f['path']}:{f['line']})" if problem.startswith("names ") else ""
            note = f"data: expand_task {'PR ' if shown.startswith('#') else ''}{shown} {problem}{where}; DATA-002 " \
                   "stays critical"
            if note not in notes:
                notes.append(note)
    return notes


def check(base, head, production=frozenset()):
    findings, suppressions = [], 0
    opener = {}  # path -> (line_no of the last line seen, text of the pending opener line)
    base_files, rust_tests, unwrap_files = {}, {}, {}
    data_lines, data_hint = {}, set()  # DATA-002: path -> {added line numbers}; the paths worth reading
    OLD_PATH.clear()
    DIFFS.clear()
    tokens = None   # the design-token files on head, read once when a UI file has an added line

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
        if not doc and not test:
            data_lines.setdefault(path, set()).add(line_no)
            if not comment and DATA_HINT.search(text):
                data_hint.add(path)
        prose = doc or comment
        allowed = suppressed_rules(text)

        markers = len(MARKER.findall(text))
        sast = [] if doc else [name for name, rx in SAST_MARKERS for _ in rx.finditer(text)]
        suppressions += markers + len(sast)
        if secret:
            report("SEC-001", "critical")
        if sec_002(path, text):
            if test and fixture_only(path, text):
                report("SEC-002", "warn", allowed)     # a fixture placeholder in a test file
            else:
                report("SEC-002", "critical")          # a real-looking value: critical in tests too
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
                hit = (re.search(OPEN_EXCEPT, pending) and code in ("pass", "...")) or (
                    any(re.search(p, pending) for p in OPEN_BRACE) and code.startswith("}")
                )
            if hit:
                report("ERR-001", "critical", allowed)
            if not test and UNWRAP_EXT and path.endswith(UNWRAP_EXT) and unwrap_hit(
                    path, text, line_no, unwrap_lines(head, path, unwrap_files)) and not (
                    path.endswith(".rs") and line_no in rust_test_lines(head, path, rust_tests)):
                report("ERR-UNWRAP", "critical", allowed)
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
        if not test and not comment and UI_FILE.search(path) and not TOKEN_FILE.search(path) and ui_literal(text):
            if tokens is None:
                tokens = token_files(head)
            if tokens:
                report("UI-001", "warn", allowed)      # token drift: listed for the report, never a blocker
        # One ALLOW-001 per marker; each names the rule it really turned off, if any.
        turned_off = sorted(used)
        for i in range(markers):
            findings.append({"rule": "ALLOW-001", "severity": "warn", "path": path, "line": line_no,
                             "suppresses": turned_off[i] if i < len(turned_off) else "none"})
        for name in sast:
            findings.append({"rule": "ALLOW-001", "severity": "warn", "path": path, "line": line_no,
                             "suppresses": f"sast:{name}"})
    # DATA-002: critical, never suppressed by a marker; expand_data() makes it `info` when the journal names a
    # merged expand step, gate_receipt.py takes a human's set-aside.
    for path in sorted(data_hint):
        for line_no, names in sorted(data_changes(base, head, path, data_lines[path]).items()):
            findings.append({"rule": "DATA-002", "severity": "critical", "path": path, "line": line_no,
                             "names": sorted(names)})
    findings += removed_findings(base, head, production)
    for path, old in sorted(OLD_PATH.items()):
        if old and path.lower().endswith(".prisma") and not (is_test(path) and path not in production) \
                and not in_skip_dir(path):
            for line_no, columns, names in prisma_dropped(base, head, old, path):
                findings.append({"rule": "DATA-002", "severity": "critical", "path": path, "line": line_no,
                                 "columns": columns, "names": sorted(names)})
    for old, line_no, columns, names in prisma_models_removed(base, head, production):
        findings.append({"rule": "DATA-002", "severity": "critical", "path": old, "line": line_no,
                         "columns": columns, "names": sorted(names), "removed": "model"})
    return findings, suppressions


def main(argv):
    parser = argparse.ArgumentParser(prog="static_check.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base", help="the base sha (git merge-base origin/<base> HEAD)")
    parser.add_argument("head", nargs="?", default="HEAD")
    parser.add_argument("--repo", default=".", metavar="DIR", help="the repository to read (default: here)")
    parser.add_argument("--production-path", action="append", default=[], metavar="PATH",
                        help="a changed file that is production although its name reads as a test (repeatable)")
    parser.add_argument("--journal", metavar="FILE",
                        help="the task journal: an `expand_task:` line naming a merged expand step makes DATA-002 info")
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
        notes = expand_data(findings, args.base, args.journal)
    except Unreadable as err:
        print(f"static_check.py: {err}", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as err:
        detail = err.stderr.decode("utf-8", "replace").strip() or "not a commit in this repository"
        print(f"git failed: {detail}", file=sys.stderr)
        return 1
    critical = sum(1 for f in findings if f["severity"] == "critical")
    warn = sum(1 for f in findings if f["severity"] == "warn")
    info = len(findings) - critical - warn
    if args.json:
        print(json.dumps({"production_paths": production, "notes": notes, "critical": critical, "warn": warn, "info": info,
                          "suppressions": suppressions, "findings": findings}))
    else:
        print(f"production paths: {', '.join(production) or 'none'}")
        for f in findings:
            tail = ""
            if "suppresses" in f:
                tail = f" suppresses={f['suppresses']}"
            elif "base_line" in f:
                tail = f" base={f['base_line']}"
            elif "expand" in f:
                tail = f" expand={f['expand']}"
            elif "removed" in f:
                tail = f" removed={f['removed']}"
            print(f"{f['rule']} {f['severity']} {f['path']}:{f['line']}{tail}")
        for note in notes:
            print(note)
        print(f"static checks: {critical} critical · {warn} warn · suppressions: {suppressions}")
    return 2 if critical else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
