#!/usr/bin/env python3
"""Gate step 3: static checks on the lines a branch adds.

Usage: static_check.py <base-sha> [<head>] [--repo DIR] [--production-path PATH]... [--journal FILE] [--json]

Reads `git diff -U0 <base> <head>` of the repository at --repo DIR (default:
the current directory; from $ROOT pass the task worktree, "$WT") and reports
rule hits on added lines only.
Prints `production paths: <paths|none>`, then `RULE severity path:line` per
finding, then one summary line; the matched text is never printed, so a
secret does not end up in a log or receipt.

Rules: SEC-001 (critical) SEC-002 (critical; warn in a test file only for a
fixture placeholder value)
LAZY-001 (critical) ERR-001 (critical) ERR-UNWRAP (critical) DATA-002
(critical) LOG-001 TEST-SKIP UI-001 ALLOW-001.

DATA-002 (critical; R8, expand/contract) is a migration that drops or
renames a column or field, on a line the diff adds to a production file
(not a test file, not docs, not a comment line):
  SQL, in a .sql file or in a string of any language: `DROP COLUMN`,
  `RENAME COLUMN`, an `ALTER TABLE` clause `DROP <name>` (MySQL, SQLite) or
  `RENAME <name> TO` (PostgreSQL) unless the word after DROP/RENAME is a
  CONSTRAINT, INDEX, KEY, PRIMARY, FOREIGN, CHECK, DEFAULT, NOT, TO …,
  `CHANGE [COLUMN] <old> <new>` with two names, `sp_rename … 'COLUMN'`;
  Rails `remove_column(s)`, `rename_column`, `remove_reference`,
  `remove_belongs_to`, `remove_timestamps`; Django `RemoveField`/`RenameField`;
  Alembic `op.drop_column`, `alter_column(… new_column_name=…)`; EF Core
  `DropColumn`/`RenameColumn`; GRDB `.drop(column:`/`.rename(column:`;
  Liquibase `dropColumn`/`renameColumn`;
  in a migration file only (a folder migrations, migration, migrate, alembic,
  liquibase, flyway, changelog(s), changesets, or a file name holding
  `migration`): Rails `t.remove`/`t.rename`…, knex/TypeORM/Sequelize/Laravel
  `dropColumn(s)`, `renameColumn`, `removeColumn`, `dropTimestamps`,
  `dropSoftDeletes`…, Ecto `remove :x`/`rename table(…)`, Kotlin/Java
  `dropColumn(`/`renameColumn(`;
  Prisma: a model of a changed `.prisma` file that keeps fewer columns than
  on base (a scalar field removed or renamed, or its @map changed; a
  relation field has no column; a model removed whole is not counted),
  reported at the HEAD line of `model <Name> {`.
The statement is read in the HEAD file, so `ALTER TABLE t` on a context line
and `DROP c` on an added line counts; the line reported is the one holding
DROP/RENAME/CHANGE or the call. No `aaf:allow` marker turns it off. With
--journal FILE (the task journal, read through _journal.py), an
`expand_task: <slug|PR #n> — …` entry naming an expand step merged on the
base makes every DATA-002 an `info` line `DATA-002 info path:line
expand=<slug|#n>` (costs nothing): a PR is merged when a commit of the base
has the subject `Merge pull request #<n> …` or one ending `(#<n>)`; a task
when one carries the trailer `Task: <slug>` or merges `task/<slug>`. An entry
that is not merged prints `data: expand_task <ref> is not merged on the base
<sha>; DATA-002 stays critical`. Otherwise only a human's set-aside clears it
(gate_receipt.py names it on the receipt).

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
`(` (`a!.b`, `m.get(k)![0]`, `f!()`). Only the code of the line counts:
string literals and comments are left out, read in the whole HEAD file
(round 10): a line inside a block comment (nested in Rust, Kotlin and
Swift), a Rust or Swift/Kotlin multi-line string, a Rust raw string or a
TypeScript template literal is no code, while the code inside a string
interpolation (`${a!.b}` in TypeScript and Kotlin, `\\(x!)` in Swift) is.
When that reading does not close at the end of the file, each line is read
alone (as before). A test file is exempt (a file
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


# Cross pass (round 9): the languages whose `"""` (Python also `'''`) opens a string that may run over several lines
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


# ---- ERR-UNWRAP: the code of a whole file (round 10, H2) -----------------------------------------------------------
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


# ---- DATA-002: a migration that drops or renames a column (round 10, R8) --------------------------------------------
# Expand/contract: a column or field the old code still reads is dropped or renamed only after an earlier, merged
# task expanded the schema (`expand_task:` in the journal); otherwise the finding is critical.
DATA_SQL_EXT = (".sql", ".ddl", ".psql", ".pgsql", ".mysql", ".sqlite")
DATA_DIRS = {"migrations", "migration", "migrate", "alembic", "liquibase", "flyway", "changelog", "changelogs",
             "changesets"}
# SQL, on any production line (a .sql file, or SQL in a string of any language: Room, Doctrine, TypeORM, raw).
SQL_DROP_RENAME = re.compile(r"(?i)\b(?:DROP|RENAME)\s+COLUMN\b|\bsp_rename\b[^;\n]*,\s*N?'COLUMN'")
SQL_ALTER = re.compile(r"(?i)\bALTER\s+TABLE\s+(?:ONLY\s+)?(?:IF\s+EXISTS\s+)?(?:ONLY\s+)?"
                       r"(?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[\w$]+)(?:\s*\.\s*(?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[\w$]+))*")
# The clauses of ALTER TABLE that are no column: a bare `DROP <name>` (MySQL, SQLite) or `RENAME <name> TO`
# (PostgreSQL) names a column unless one of these words follows.
SQL_NOT_COLUMN = {"CONSTRAINT", "INDEX", "KEY", "PRIMARY", "FOREIGN", "CHECK", "PARTITION", "DEFAULT", "NOT",
                  "IDENTITY", "EXPRESSION", "TRIGGER", "ROW", "SYSTEM", "PERIOD", "UNIQUE", "FULLTEXT", "SPATIAL",
                  "STATISTICS", "ATTRIBUTE", "TO", "AS", "COLUMNSTORE", "CLUSTERED", "NONCLUSTERED", "COLUMN"}
SQL_IDENT = r"(?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[\w$]+)"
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
# Names a UI or a data grid may use too: only in a migration file (a migrations/migrate/alembic… folder, or a file
# whose name holds `migration`).
DATA_CALLS_IN_MIGRATIONS = [
    ((".rb",), re.compile(r"\bt\s*\.\s*(?:remove|rename|remove_references?|remove_belongs_to|remove_timestamps)\b")),
    ((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".php"),
     re.compile(r"(?:\.|->)\s*(?:dropColumns?|renameColumn|removeColumn|dropTimestamps(?:Tz)?|dropSoftDeletes(?:Tz)?|"
                r"dropRememberToken|dropMorphs|dropNullableMorphs)\s*\(")),
    ((".ex", ".exs"), re.compile(r"^\s*(?:remove|remove_if_exists)\s+:\w+|\brename\s+table\s*\(", re.M)),
    ((".kt", ".kts", ".java"), re.compile(r"\b(?:dropColumn|renameColumn)\s*\(")),
]
PRISMA_BLOCK = re.compile(r"^\s*(model|type|enum|view)\s+(\w+)\s*\{", re.M)


def is_migration_path(path):
    parts = path.split("/")
    return any(p.lower() in DATA_DIRS for p in parts[:-1]) or "migration" in parts[-1].lower()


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


def sql_column_changes(text, stop=";"):
    """Offsets in `text` (comments already blanked) where a statement drops or renames a column. An ALTER TABLE
    statement ends at the first character of `stop` (`;`, and in a file of another language the quote that ends
    the string holding it)."""
    hits = {m.start() for m in SQL_DROP_RENAME.finditer(text)}
    for alter in SQL_ALTER.finditer(text):
        ends = [k for k in (text.find(ch, alter.end()) for ch in stop) if k >= 0]
        end = min(ends) if ends else len(text)
        body_start = alter.end()
        body = text[body_start:end]
        starts = [0] + [k + 1 for k in _top_commas(body)]
        for s in starts:
            clause = re.match(r"\s*", body[s:])
            at = s + clause.end()
            rest = body[at:]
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
            hits.add(body_start + at)
    return sorted(hits)


def prisma_fields(text):
    """{model: ({column}, line of `model X {`)} of a Prisma schema: a field's column is its `@map("…")` or its
    name; a relation field (its type is a model of the schema, or it carries @relation) has no column."""
    blocks, models = [], set()
    for m in PRISMA_BLOCK.finditer(text):
        if m.group(1) == "model":
            models.add(m.group(2))
        close = text.find("\n}", m.end())
        close = len(text) if close < 0 else close
        blocks.append((m.group(1), m.group(2), text.count("\n", 0, m.start()) + 1, text[m.end():close]))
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
        fields[name] = (columns, line)
    return fields


def show(rev, path):
    done = subprocess.run(["git", "-C", REPO, "show", f"{rev}:{path}"], capture_output=True)
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


DATA_HINT = re.compile(r"(?i)drop|renam|remov|change")


def data_changes(head, path, added):
    """HEAD line numbers, among `added` (the lines the diff adds), where `path` drops or renames a column
    (DATA-002): SQL anywhere (a comment aside), a migration DSL call by its language (some only in a migration
    file)."""
    sql = path.lower().endswith(DATA_SQL_EXT)
    calls = [rx for exts, rx in DATA_CALLS if path.lower().endswith(exts)]
    if is_migration_path(path):
        calls += [rx for exts, rx in DATA_CALLS_IN_MIGRATIONS if path.lower().endswith(exts)]
    text = show(head, path)
    if text is None:
        return []
    if sql:
        code = sql_blank(text)
    else:   # a comment line is no statement; SQL sits in a string here, so strings stay
        code = "\n".join(" " * len(l) if is_comment(l) else l for l in text.split("\n"))
    offsets = sql_column_changes(code, stop=";" if sql else ";\"'`")
    offsets += [m.start() for rx in calls for m in rx.finditer(code)]
    return sorted({code.count("\n", 0, o) + 1 for o in offsets} & set(added))


def prisma_dropped(base, head, old_path, path):
    """[(HEAD line of `model X {`, [columns])] for each model of the Prisma schema `path` that keeps fewer columns
    than it had on base (a field removed, renamed, or its @map changed). A model removed whole is not counted."""
    before, after = show(base, old_path), show(head, path)
    if before is None or after is None:
        return []
    old, new = prisma_fields(before), prisma_fields(after)
    found = []
    for model in sorted(new):
        if model in old:
            gone = sorted(old[model][0] - new[model][0])
            if gone:
                found.append((new[model][1], gone))
    return sorted(found)


EXPAND_REF = re.compile(r"^(?:PR\s*#(\d+)|#(\d+)|([a-z0-9][a-z0-9-]{0,39}))(?=\s|$)")


def expand_refs(journal_text):
    """The refs of the journal's `expand_task:` entries, in order: ("pr", n) or ("slug", slug) (_journal's entry
    reader: an `expand_task:` inside another entry's continuation line is no entry)."""
    import _journal  # noqa: E402
    refs = []
    for prefix, text in _journal.journal_entries(journal_text):
        if prefix != "expand_task":
            continue
        m = EXPAND_REF.match(text.split("\n", 1)[0].strip())
        if m:
            refs.append(("pr", m.group(1) or m.group(2)) if (m.group(1) or m.group(2)) else ("slug", m.group(3)))
    return refs


def expand_merged(base, ref):
    """True when the expand step `ref` is merged on `base` (an ancestor of the diff's base): a PR by its merge or
    squash subject (`Merge pull request #<n> `, `… (#<n>)`), a task by its commit trailer `Task: <slug>` or the
    merge of its branch `task/<slug>`."""
    kind, value = ref
    if kind == "pr":
        subjects = git("log", "--format=%s", base)
        return re.search(r"(?m)^Merge pull request #" + value + r"\b|\(#" + value + r"\)\s*$", subjects) is not None
    bodies = git("log", "--format=%B%x00", base)
    slug = re.escape(value)
    return re.search(r"(?m)^Task:[ \t]*" + slug + r"[ \t]*$|^Merge (?:pull request #\d+ from \S*?|branch '(?:\S*/)?)"
                     r"task/" + slug + r"(?:'|\s|$)", bodies) is not None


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


def unwrap_lines(head, path, cache):
    """The HEAD file `path` as code lines for ERR-UNWRAP (unwrap_code over the whole file); None when it cannot be
    read or its reading does not close at the end of the file (each line is then read alone, code_only)."""
    if path not in cache:
        text = show(head, path)
        code, closed = unwrap_code(path, text) if text is not None else ("", False)
        cache[path] = (text.split("\n"), code.split("\n")) if closed else None
    return cache[path]


def unwrap_hit(path, text, line_no=None, lines=None):
    """True when the code part of the line forces a value out (ERR-UNWRAP). With `lines` (unwrap_lines of the
    HEAD file) the line is read in its file: a line inside a block comment, a multi-line string or a template
    literal is no code, the code of a string interpolation is (H2, round 10); without, the line is read alone."""
    rules = [rx for exts, rx in UNWRAP if path.endswith(exts)]
    if not rules:
        return False
    code = None
    if lines and line_no and line_no <= len(lines[0]) and lines[0][line_no - 1].rstrip("\r") == text:
        code = lines[1][line_no - 1]
    if code is None:
        code = code_only(path, text)
    return any(rx.search(code) for rx in rules)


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


class Unreadable(Exception):
    """--journal cannot be read (exit 1)."""


def expand_data(findings, base, journal):
    """R8: with --journal, every DATA-002 finding becomes `info` with `expand=<slug|#n>` when an `expand_task:` entry
    names an expand step merged on `base` (the first such entry); the lines for entries that are not merged.
    Without --journal, or with no merged entry, DATA-002 stays critical."""
    data = [f for f in findings if f["rule"] == "DATA-002"]
    if not journal:
        return []
    import _journal  # noqa: E402
    text = _journal.read_journal(journal)
    if text is None:
        raise Unreadable(f"--journal {journal}: cannot be read")
    if not data:
        return []
    notes, merged = [], None
    short = git("rev-parse", "--short=12", base).strip()
    for kind, value in expand_refs(text):
        shown = f"#{value}" if kind == "pr" else value
        if expand_merged(base, (kind, value)):
            merged = merged or shown
        else:
            notes.append(f"data: expand_task {'PR ' if kind == 'pr' else ''}{shown} is not merged on the base "
                         f"{short}; DATA-002 stays critical")
    if merged:
        for f in data:
            f["severity"], f["expand"] = "info", merged
        return []
    return notes


def check(base, head, production=frozenset()):
    findings, suppressions = [], 0
    opener = {}  # path -> (line_no of the last line seen, text of the pending opener line)
    base_files, rust_tests, unwrap_files = {}, {}, {}
    data_lines, data_hint = {}, set()  # DATA-002: path -> {added line numbers}; the paths worth reading
    OLD_PATH.clear()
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
                hit = (re.search(OPEN_EXCEPT, pending) and code == "pass") or (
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
    # DATA-002 (R8, round 10): a migration that drops or renames a column or field. Critical; never suppressed by a
    # marker; main() makes it `info` when the journal names a merged expand step, gate_receipt.py takes a human's
    # set-aside.
    for path in sorted(data_hint):
        for line_no in data_changes(head, path, data_lines[path]):
            findings.append({"rule": "DATA-002", "severity": "critical", "path": path, "line": line_no})
    for path, old in sorted(OLD_PATH.items()):
        if old and path.lower().endswith(".prisma") and not (is_test(path) and path not in production) \
                and not in_skip_dir(path):
            for line_no, columns in prisma_dropped(base, head, old, path):
                findings.append({"rule": "DATA-002", "severity": "critical", "path": path, "line": line_no,
                                 "columns": columns})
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
            print(f"{f['rule']} {f['severity']} {f['path']}:{f['line']}{tail}")
        for note in notes:
            print(note)
        print(f"static checks: {critical} critical · {warn} warn · suppressions: {suppressions}")
    return 2 if critical else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
