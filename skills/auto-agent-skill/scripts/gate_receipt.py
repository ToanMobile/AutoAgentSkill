#!/usr/bin/env python3
r"""Gate step 10: write the receipt from the files of the gate run and from git.

Usage:
  gate_receipt.py <G> --base SHA --journal FILE --plan FILE --mode scoped|full
                  [--ev DIR] [--repo DIR] [--source FILE:LINE|standard]... [--role DIR=ROLE]...
                  [--gate-file PATH]... [--scope-add PATH]... [--dep-advisories N]
                  [--proof-not-needed WHY] [--visual-pair BEFORE=AFTER]... [--coverage TEXT]
                  [--trial-merge-of SHA] [--sec001-confirmed PATH:LINE=N<k>]...
                  [--sec002-confirmed PATH:LINE=N<k>]...

Run it from the root of the checkout under gate, with the tree committed, or
pass that checkout as --repo DIR (relative <G>, --journal, --plan and --ev are
then still read from the current directory; --gate-file paths from DIR). <G>
is the gate directory `$EV/gate-<short head>`; --ev defaults to its parent. A
plan whose json block does not parse is exit 2 naming its line and column.
It writes `<G>/receipt.txt`, `<G>/receipt.json` and `<G>/oracle.txt`, and
prints the receipt. "This gate" below means written after <G>/static.txt.

Computed, never declared:
  base, head, clean tree, and HEAD unchanged since <G> was named; `check_plan.py
  selfcheck` of the plan, which must PASS (plan.md §4); hidden files
  (skip-worktree, assume-unchanged); the diff fingerprint (diff_fingerprint.py);
  the change set against the scope of the newest `spec:` journal line
  (`scope=<path>[,<path>…]`, no path with a space; `kind=`, `priority=P<n>` and the `AC-<n>:` ids
  are read from the same line); a root scope (`.`, `*`, `**`) needs tier L
  and a `decision:` line naming `scope=<it>`;
  the risk areas: the plan's `risk_areas` plus the areas a changed path or an
  added production line shows (production.md §1; AREA_CONTENT: SQL, routes,
  payment SDKs, SwiftUI/Compose/Flutter views); one the plan does not declare
  active is `BLOCKED: plan: undeclared risk area`;
  the tier, by the rules of plan.md §3: L, XS, S or M (see TIER);
  static.txt and locked.txt, each checked against a fresh run of
  static_check.py and locked_files.py on the same diff, with the plan's
  `production_paths` passed as --production-path; store.txt, required when
  store_check.mobile_kind() finds a mobile project;
  the secret scanners: gitleaks and trufflehog when installed, whether or not
  the repo configures them, and every scanner the base configures (a
  configured one that did not run blocks; not installed here, a fresh
  $EV/scan-<tool>-unavailable.log makes it wait for a human), each run being
  the exact command of gate.md step 3 over BASE..HEAD;
  each command run directory <G>/cmd-<n>[-r<k>] (run_logged.py start): its
  command line, which must begin with the command of a --source line (or the
  standard invocation of the script or target that line defines), exit code,
  duration, environment and the count of tests the runner's own summary
  reports (no count: UNVERIFIED; exit 0 with a log that reports a failed
  test: BLOCKED); the newest run of a command decides, at
  most three runs (<n>, -r2, -r3), and an earlier failure stands unless it
  left no result (127, no exit code), was the first 125 (then only a verbose
  flag may differ), or every test its log names as failed matches a glob of
  `timing_sensitive_tests` in the main checkout's .aas/config, with the same
  command (then a `retried:` line); an earlier finding of a scanner, oracle
  exit 2 or 3, and a survived mutation stand too; in
  scoped mode the run directory <G>/dependants that computed the dependant
  set, unless the test command computes it itself (`--findRelatedTests`,
  `vitest related`, `nx affected`, `turbo … --filter=...[`, `pnpm --filter "...[`);
  every PNG in $EV/proof: size, dimensions, sha256, not one colour, of this
  gate; the devices of `adb -s <serial>` and `maestro --device|--udid <id>[,…]`
  in proof.txt, in every run directory's command line and in ORACLE.json
  against the base's .adb-allowlist and .adb-denylist (a maestro call that
  drives a device without --device, or with --analyze/--api-key/--api-url or
  `maestro cloud|login|logout|list-cloud-devices`, blocks); a maestro test
  command's count from its `--format junit --output` report inside its run
  directory, else its `<k>/<n> Flows Passed|Failed` summary; with UI active, the four measure logs of ui.md §3
  ($EV/ui-measure-<item>[-<screen>].log, or $EV/ui-measure-unavailable.log);
  ORACLE.json against `check_plan.py oracle-spec` (a refusal is `oracle spec
  refused — <its message>`); the oracle run directory
  <G>/oracle[-r<k>], which must be this skill's `oracle.py <base> --spec
  <G>/ORACLE.json [--head HEAD] [--compile-red <oracle_compile_red>]` (its
  exit code and result lines become <G>/oracle.txt);
  for kind behaviour, a `red_seen:` line of this wave and a non-empty
  $EV/red-<test>.log per red→green test (characters outside A-Za-z0-9._-
  written `_`), and a `red_signal_amended:` line
  written before the wave's first `gate:` line that quotes a line of that log;
  the `guard_pinned:` blobs against HEAD and, per pinned guard, a green
  <G>/char-<n> and <G>/char-<n>-head pair whose logs name it, each run of
  the test runner of a --source line or of a plan entry (its program, leading
  options and subcommand), with no shell operator; each existing_unchanged
  test named in a green test log;
  the mutation runs <G>/mutation-AC-<n> (`oracle.py mutate --base <base>
  --spec <G>/ORACLE.json --ac AC-<n> --patch $EV/mutation-AC-<n>.diff`, exit
  0 with `mutation: AC-<n> killed by <test>`, only after red_green=proven;
  tier L: every AC with a plan red→green entry, tier M of kind behaviour: at
  least one);
  area evidence $EV/prod-<AREA>-<n>.log of this gate with run_logged.py's
  exit and clean-env lines in it (PERF: p50=, p95=, p99= or count=, and
  data_size= or concurrency=; `indicative` prints `PERF: indicative`), or
  $EV/prod-<AREA>-unavailable.log of this gate;
  a credential-like passed variable, allowed only by a `decision:` line of
  class big holding `pass_env=<NAME> target=local`;
  the result, its reasons, and the "only blocking reason" line.

Declared (printed with `(declared)`): --mode (a tier L task must be full),
--role (lint, full-lint, build, test, format), --gate-file (the same paths
given to locked_files.py; every repo script a command runs directly must be
one), --scope-add (a path a big decision added: a `decision:` line with
`class: big` names it as a whole word; never the root, a glob or `..`),
--dep-advisories (high or critical advisories in packages the diff adds
or upgrades; needed when the audit exits non-zero), --proof-not-needed
(refused when UI is active), --visual-pair (the before and after capture of a
visual-only change, refused when the plan has a red→green test that is not
visual; $G/visual.txt holds one `AC-<n>: <measurement> before
<value> after <value>` line per AC), --coverage, --trial-merge-of (checked:
HEAD is a merge of BASE and that commit), and --sec001-confirmed /
--sec002-confirmed (a SEC-001 or SEC-002 hit of static.txt that a human
confirmed as a false positive: N<k> must be the journal's k-th `needs_human:`
line, `confirm SEC-00<n> false positive at <path>:<line>`, closed by an
`unblocked: N<k> — …` line; the receipt prints `SEC-00<n> confirmed by a
human: <path>:<line> (N<k>)` and that hit no longer blocks; a secret
scanner's findings still do). --source FILE:LINE names the line of a command
source, read at --base; `standard` adds the stack's standard test runners as
a source of the test role, beside any other (gate.md step 7 says when).

TIER (plan.md §3): L when the task is P0, the plan says L, more than 5 files
change, a file is high-risk (hard or human-only locked, an existing test with
a line changed or removed, a path word of plan.md §3), SEC, MONEY, PRIV or
INFRA is active, or an active area's plan entry says `"promoted": true`. XS
when, not L: at most 30 changed lines in at most 2 production files (test
files, docs, lockfiles and LICENSE/CHANGELOG/.gitignore not counted; a binary
production file disqualifies), no locked file but a soft `existing test,
additions only` one, no active risk area, priority P2 or P3, kind behaviour
or refactor. S when every changed file is a safe doc and the task is not P0;
a doc is embedded (not safe) when its file name appears in a file that is not
a doc, when the tree has a book.toml, or when an include_str!/include_bytes!/
go:embed/doctest-glob/testfile( line names a pattern that matches it. M
otherwise. A plan that says S or XS while the diff gives another tier is
`BLOCKED` (back to station 1); a plan of M is never lowered to S or XS.

Exit codes: 0 receipt written, GATE CLEAR; 1 receipt written, GATE BLOCKED or
UNVERIFIED (the "only blocking reason" line says when it waits for someone
else); 2 bad input, git error or crash, nothing written. Every run first
removes an earlier receipt.txt, receipt.json and oracle.txt from <G>.
"""
import argparse
import fnmatch
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import time
import zlib
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import locked_files as lf  # noqa: E402

try:
    from _secrets import CREDENTIAL_NAME  # noqa: E402
except ImportError:          # without the shared list every passed name needs a decision
    CREDENTIAL_NAME = re.compile(r".")

AREAS = ["DATA", "API", "PERF", "RELY", "OBS", "SEC", "PRIV", "MONEY", "ROLLOUT", "DEP", "INFRA", "UI"]
ALWAYS_RUN = {"SEC", "MONEY", "DEP", "INFRA"}          # production.md §2: a run whatever the diff
NO_RUN = {"UI"}                                        # its evidence is the proof of step 6
PROMOTE_L = {"SEC", "MONEY", "PRIV", "INFRA"}
ROLES = {"lint", "full-lint", "build", "test", "format"}
HIGH_RISK_WORDS = {"sandbox", "hook", "hooks", "auth", "security", "migration", "migrations", "schema", "lock"}
DOC_EXT = (".md", ".markdown", ".rst", ".adoc")
NOT_DOC_DIRS = {"res", "assets", "resources", "raw", "testdata", "fixtures", "golden", "snapshots", "schemas",
                "test", "tests", "__tests__", "spec", "specs", "templates"}
NEUTRAL = {"license", "license.md", "license.txt", "changelog", "changelog.md", ".gitignore"}
LOCKFILES = {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "go.sum", "Package.resolved", "Cargo.lock",
             "Gemfile.lock", "poetry.lock", "composer.lock", "Podfile.lock", "uv.lock", "Pipfile.lock",
             "bun.lockb", "pubspec.lock", "gradle.lockfile"}
# Path triggers of production.md §1, as far as a path can show an area. Words split at / . _ -.
AREA_WORDS = {
    "DATA": {"migration", "migrations", "migrate", "alembic", "schema", "schemas", "ddl", "backfill"},
    "API": {"openapi", "swagger", "graphql", "rpc", "webhook", "webhooks"},
    "PERF": {"cache", "caches", "caching"},
    "RELY": {"retry", "retries", "queue", "queues", "worker", "workers", "consumer", "consumers", "cron"},
    "OBS": {"logging", "metrics", "telemetry", "tracing", "alerts", "monitoring"},
    "SEC": {"auth", "oauth", "security", "sandbox", "crypto", "session", "sessions", "login", "jwt", "csrf",
            "permission", "permissions", "acl"},
    "PRIV": {"privacy", "gdpr", "pii", "consent"},
    "MONEY": {"payment", "payments", "billing", "invoice", "invoices", "checkout", "refund", "refunds", "wallet",
              "quota", "quotas", "pricing", "purchase", "purchases", "iap", "stripe"},
    "INFRA": {"terraform", "helm", "k8s", "kubernetes", "kustomize", "pulumi", "cloudformation", "deploy",
              "deployment", "iam"},
}
AREA_SUBSTR = {"ROLLOUT": ("featureflag", "feature_flag", "feature-flag", "remoteconfig", "remote_config",
                           "remote-config", "rollout", "launchdarkly", "unleash", "growthbook", "statsig")}
AREA_GLOBS = {
    "DATA": ["*.sql", "*.prisma"],
    "DEP": ["*.versions.toml"],
    "API": ["*.proto", "*.graphql", "*.gql", "*.avsc", "openapi*", "swagger*"],
    "PRIV": ["PrivacyInfo.xcprivacy"],
    "INFRA": ["*.tf", "*.tfvars", "*.hcl", "Dockerfile*", "*.dockerfile", "docker-compose*.y*ml", "compose.y*ml",
              "Chart.yaml", "kustomization.y*ml", "Pulumi*.y*ml", "serverless.y*ml", "cdk.json", "Procfile",
              "app.yaml", "fly.toml", "vercel.json", "netlify.toml"],
    "UI": ["*.css", "*.scss", "*.sass", "*.less", "*.styl", "*.vue", "*.svelte", "*.jsx", "*.tsx", "*.html",
           "*.storyboard", "*.xib", "*.xaml", "*.xcassets", "*.uss", "*.uxml"],
}
UI_DIRS = {"layout", "drawable", "components", "screens", "widgets", "ui", "view", "views", "pages", "presentation"}
# Areas an added line shows by its content (production files only; tests, docs and lockfiles are not read).
AREA_CONTENT = {
    "DATA": [re.compile(r"\b(?:CREATE|ALTER|DROP|TRUNCATE)\s+(?:UNIQUE\s+)?(?:TABLE|INDEX|VIEW|SCHEMA|SEQUENCE|TRIGGER|"
                        r"COLUMN|DATABASE|TYPE|MATERIALIZED\s+VIEW)\b|\b(?:INSERT\s+INTO|DELETE\s+FROM|MERGE\s+INTO)\b|"
                        r"\bUPDATE\s+[\w.\"`\[\]]+\s+SET\b"),
             # any case where a statement starts: a line, or a string or call just opened (not English prose)
             re.compile(r"(?i)(?:^|[\"'`(])\s*(?:(?:create|alter|drop|truncate)\s+(?:unique\s+)?(?:table|index|view|"
                        r"schema|sequence|trigger|database|type|materialized\s+view)\b|(?:insert\s+into|delete\s+from|"
                        r"merge\s+into)\b|update\s+[\w.\"`\[\]]+\s+set\b)"),
             re.compile(r"\bop\.(?:create_table|drop_table|add_column|drop_column|alter_column|create_index|drop_index|"
                        r"execute)\(|\bmigrations\.(?:CreateModel|DeleteModel|AddField|RemoveField|AlterField|"
                        r"RenameField|RunSQL|RunPython)\b|^\s*(?:create_table|drop_table|add_column|remove_column|"
                        r"change_column|rename_column|add_index|remove_index)\b|\bknex\.schema\b|\bqueryInterface\.\w+\(|"
                        r"\.(?:createTable|dropTable)\(|\bnew\s+Migration\(")],
    "API": [re.compile(r"@\w+\.(?:get|post|put|patch|delete|head|options|route|api_route|websocket)\(|"
                       r"\b(?:app|router|server|api)\.(?:get|post|put|patch|delete|all|route)\(\s*['\"`]/|"
                       r"\.(?:HandleFunc|Handle|route|GET|POST|PUT|PATCH|DELETE|Any)\(\s*\"/|"
                       r"#\[(?:get|post|put|patch|delete)\(\s*\"/|"
                       r"@(?:Get|Post|Put|Patch|Delete|Request)Mapping\b|@(?:RestController|Controller)\b|"
                       r"@(?:GET|POST|PUT|PATCH|DELETE)\b|@Path\(|@(?:Get|Post|Put|Patch|Delete|All)\(|"
                       r"\[(?:Http(?:Get|Post|Put|Patch|Delete)|Route|ApiController)\b|\.Map(?:Get|Post|Put|Patch|Delete)\(|"
                       r"^\s*(?:get|post|put|patch|delete|match)\s+['\"]/|^\s*resources?\s+:\w|\bre_path\(|"
                       r"\burlpatterns\b")],
    "MONEY": [re.compile(r"(?i)\b(?:stripe|braintree|paypal|adyen|razorpay|mollie|revenuecat|chargebee|recurly)\b"),
              re.compile(r"\b(?:PaymentIntent|SetupIntent|PaymentSheet|SKPaymentQueue|SKProduct|SKPayment|BillingClient|"
                         r"launchBillingFlow|InAppPurchase|PKPaymentRequest|PaymentsClient)\b|^\s*import\s+StoreKit\b|"
                         r"\bcom\.android\.billingclient\b")],
    "UI": [re.compile(r"^\s*import\s+SwiftUI\b|:\s*View\s*\{|\bsome\s+View\b|@Composable\b|"
                      r"\bextends\s+(?:StatelessWidget|StatefulWidget)\b|\bWidget\s+build\(")],
}
UI_MEASURES = ("contrast", "labels", "hit-targets", "clipping")      # ui.md §3, the required measures
ROOT_SCOPES = {".", "*", "**"}
VERBOSE_FLAGS = {"--verbose", "-v", "-vv", "--info", "--debug", "--console=plain", "--nocapture", "--progress"}
STANDARD_RUNNERS = [["cargo", "test"], ["npm", "test"], ["pnpm", "test"], ["yarn", "test"], ["pytest"],
                    ["python", "-m", "pytest"], ["python3", "-m", "pytest"], ["go", "test"], ["./gradlew", "test"],
                    ["gradle", "test"], ["mvn", "test"], ["./mvnw", "test"], ["xcodebuild", "test"], ["swift", "test"],
                    ["flutter", "test"], ["dart", "test"], ["dotnet", "test"], ["bundle", "exec", "rspec"], ["rspec"],
                    ["vendor/bin/phpunit"], ["mix", "test"]]
SELF_DEPENDANTS = re.compile(r"--findRelatedTests|\bvitest\s+related\b|\bnx\s+affected\b|--filter=?\S*\.\.\.\[|"
                             r"--filter\s+\S*\.\.\.\[")
# What a runner prints about the tests it ran: (pattern, how the matches give a count).
COUNTS = [
    (re.compile(r"^test result: \w+\. (\d+) passed; (\d+) failed", re.M), "sum_all"),       # cargo
    (re.compile(r"^\s*--- (?:PASS|FAIL): ", re.M), "lines"),                                 # go test -v
    (re.compile(r"^Ran (\d+) tests? in ", re.M), "last"),                                    # unittest
    (re.compile(r"^Executed (\d+) tests?", re.M), "last"),                                   # xcodebuild
    (re.compile(r"^\s*Total tests: (\d+)", re.M), "last"),                                  # dotnet
    (re.compile(r"\b(\d+) examples?, \d+ failures?", re.M), "last"),                         # rspec
    (re.compile(r"^OK \((\d+) tests?", re.M), "last"),                                       # phpunit
    (re.compile(r"^# (?:tests|pass) (\d+)", re.M), "last"),                                  # TAP, node --test
    (re.compile(r"^(\d+) tests? completed", re.M), "last"),                                  # gradle
    (re.compile(r"<testsuite\b[^>]*?\stests=\"(\d+)\"", re.M), "sum"),                      # JUnit XML report
    (re.compile(r"^\[INFO\] Tests run: (\d+), Failures", re.M), "last"),                     # maven surefire
    (re.compile(r"^Tests: (\d+), Assertions: ", re.M), "last"),                              # phpunit, failing
    (re.compile(r"\bTotal:\s+(\d+), Duration:", re.M), "last"),                              # dotnet test (new)
    (re.compile(r"^\d+:\d+ \+(\d+)(?: ~\d+)?(?: -(\d+))?: (?:All tests passed|Some tests failed)", re.M),
     "flutter"),                                                                             # flutter test, dart test
    (re.compile(r"^Test run with (\d+) tests? ", re.M), "last"),                             # swift-testing
    (re.compile(r"^Ran (\d+) tests? across ", re.M), "last"),                                # bun test
    (re.compile(r"^(\d+) tests?, \d+ failures?", re.M), "last"),                             # ExUnit
    (re.compile(r"tests? passed, \d+ tests? failed out of (\d+)", re.M), "last"),            # ctest
]
# A summary line that lists `<n> passed`, `<n> failed`… (pytest, jest, vitest, mocha, playwright).
SUMMARY_LINE = re.compile(r"^[\s=]*(?:Tests:?\s+)?\d+ (?:passed|failed|passing|failing)\b")
SUMMARY_COUNT = re.compile(r"(\d+) (?:passed|failed|passing|failing|errors?|xfailed|xpassed)\b")
NO_TESTS = re.compile(r"\bno tests ran\b|\bcollected 0 items\b|^Ran 0 tests\b|No tests found|\[no test files\]",
                      re.M)
EXIT_LINE = re.compile(r"^run_logged: start=\S+ elapsed=(\d+) exit=(-?\d+)\s*$", re.M)
ENV_LINE = re.compile(r"^run_logged: env=(clean|inherited)(?: passed=(\S*))?\s*$", re.M)
SCANNERS = {  # tool: (binary, exit code meaning findings, base files that configure it)
    "gitleaks": ("gitleaks", 1, [".gitleaks.toml", ".gitleaksignore"]),
    "trufflehog": ("trufflehog", 183, [".trufflehog.yml", ".trufflehog.yaml"]),
    "detect-secrets": ("detect-secrets-hook", 1, [".secrets.baseline"]),
}
STORE = re.compile(r"^store:\s*(\d+) critical · (\d+) warn(?: \((\d+) pre-existing\))?\s*· unresolved:\s*(\d+)\s*$",
                   re.M)
JOURNAL = re.compile(r"^(?:\S+\s+)?(spec|request|decision|guard_pinned|red_signal_amended|needs_human|unblocked|"
                     r"plan_approved|red_seen|gate):\s*(.*)$")
PERF_NUMBERS = (re.compile(r"\bp50=\S"), re.compile(r"\bp95=\S"), re.compile(r"\bp99=\S"))
BY_ID = re.compile(r"^(N\d+(?:\s*,\s*N\d+)*)\s+[—–-]+\s+\S")      # unblocked: N<k>[, N<k>…] — <words>


def runner_prefix(argv):
    """The words that name a test runner: the program, its leading options (`-m <module>` kept whole) and, when
    no module was named, its first word that is not a path here (`npm test`, `go test`, `python3 -B -m unittest`)."""
    if not argv:
        return []
    out, i, module = [argv[0]], 1, False
    while i < len(argv) and argv[i].startswith("-"):
        out.append(argv[i])
        if argv[i] == "-m" and i + 1 < len(argv):
            out.append(argv[i + 1])
            module, i = True, i + 1
        i += 1
    if not module and i < len(argv) and re.fullmatch(r"[A-Za-z][\w:-]*", argv[i]) and not os.path.exists(argv[i]):
        out.append(argv[i])
    return out


def spec_shape(data):
    """None when ORACLE.json has the shape check_plan.py oracle-spec writes, else what is wrong."""
    if not isinstance(data, dict):
        return "not a JSON object"
    for key in ("tests", "unchanged_guards", "production_paths"):
        if not isinstance(data.get(key, []), list):
            return f"`{key}` is not a list"
    for t in data.get("tests", []):
        if not isinstance(t, dict) or not all(isinstance(t.get(k, ""), str) for k in ("name", "cmd")):
            return "a `tests` entry is not an object with string name and cmd"
    return None


class BadInput(Exception):
    pass


def git(*args, check=True):
    proc = subprocess.run(["git", *args], capture_output=True)
    if check and proc.returncode:
        raise BadInput(f"git {' '.join(args[:3])} failed: {proc.stderr.decode('utf-8', 'replace').strip()}")
    return proc.stdout.decode("utf-8", "surrogateescape")


def read(path, binary=False):
    with open(path, "rb" if binary else "r", **({} if binary else {"encoding": "utf-8", "errors": "replace"})) as f:
        return f.read()


def sha256_file(path):
    return hashlib.sha256(read(path, binary=True)).hexdigest()


def word_list(path):
    return re.split(r"[/._\-]", path.lower())


def words(path):
    return set(word_list(path))


def high_risk_word(path):
    """The plan.md §3 path word that makes a file high-risk (`merge` and `queue` count in a row), or None."""
    seq = word_list(path)
    hit = sorted(HIGH_RISK_WORDS & set(seq))
    if hit:
        return hit[0]
    return "merge queue" if any(a == "merge" and b == "queue" for a, b in zip(seq, seq[1:])) else None


def is_doc(path):
    return path.lower().endswith(DOC_EXT)


def is_lockfile(path):
    return os.path.basename(path) in LOCKFILES or path.endswith(".lock")


def is_production(path, production_paths):
    if path in production_paths:
        return True
    name = os.path.basename(path).lower()
    return not (lf.is_test(path) or is_doc(path) or is_lockfile(path) or name in NEUTRAL)


def command_argv(cmd):
    """The tokens of a command as it runs: inside `sh -c '…'`, without leading VAR=value and verbose flags."""
    try:
        argv = shlex.split(cmd)
    except ValueError:
        return cmd.split()
    if len(argv) >= 3 and os.path.basename(argv[0]) in ("sh", "bash", "zsh", "dash") and argv[1] in ("-c", "-ec", "-lc"):
        return command_argv(argv[2])
    while argv and re.match(r"^[A-Za-z_]\w*=", argv[0]):
        argv = argv[1:]
    if argv and os.path.basename(argv[0]) == "env":
        return command_argv(shlex.join(argv[1:]))
    return [a for a in argv if a not in VERBOSE_FLAGS]


def same_program(ran, named):
    """`.venv/bin/pytest` runs `pytest`; `python3` runs `python`."""
    def norm(tok):
        return re.sub(r"^(python|pip)[\d.]*$", r"\1", os.path.basename(tok))
    return norm(ran) == norm(named)


def command_candidates(path, line):
    """Token lists a command taken from this source line may begin with: the line's commands (inline code, quoted
    strings, the text after a `run:`/`cmd =` key), and the standard invocation of a script or target it defines."""
    name = os.path.basename(path).lower()
    texts = re.findall(r"`([^`]+)`", line) + re.findall(r'"((?:[^"\\]|\\.)*)"', line) + re.findall(r"'([^']*)'", line)
    texts.append(re.sub(r"^(?:\s*[-*>$]\s+|\s*-\s*)*(?:[\w.\-]+\s*[:=]\s*[|>]?\s*)?", "", line))
    out = []
    for text in texts:
        try:
            tokens = shlex.split(text.strip())
        except ValueError:
            tokens = text.split()
        if tokens and tokens[0] not in ("test", "true", ":", "exit"):
            out.append(tokens)
    target = None
    if name == "package.json":
        target = re.match(r'^\s*"([^"]+)"\s*:\s*"', line)
        runners = [[pm, *run] for pm in ("npm", "pnpm", "yarn", "bun") for run in (["run"], ["run-script"], [])]
    elif name in ("makefile", "gnumakefile", "justfile", ".justfile") or name.endswith(".mk"):
        target = re.match(r"^([A-Za-z0-9_.\-/]+)\s*:(?!=)", line)
        runners = [["just"]] if "justfile" in name else [["make"], ["gmake"]]
    elif name.startswith("taskfile"):
        target = re.match(r"^\s+([\w.\-:]+):\s*$", line)
        runners = [["task"]]
    elif name.startswith("build.gradle"):
        target = re.search(r"\btask\s+(\w+)|\bregister\(\s*[\"'](\w+)", line)
        runners = [["./gradlew"], ["gradlew"], ["gradle"]]
    if target:
        out += [r + [next(g for g in target.groups() if g)] for r in runners]
    return out


# The tests a runner names as failed: (pattern, how the groups make a name).
FAILED = [
    (r"^(?:FAILED|ERROR) (?!\()(\S+)", "1"),                                    # pytest summary, collection errors too
    (r"^(\S+::\S+) (?:FAILED|ERROR)\b", "1"),                              # pytest -v
    (r"^(?:FAIL|ERROR): (\w+) \(([\w.]+)\)", "unittest"),
    (r"^\s*--- FAIL: (\S+)", "1"),                                         # go test
    (r"^test (\S+) \.\.\. FAILED\s*$", "1"),                                # cargo
    (r"^\s*(?:✕|×|✗)\s+(.+?)(?:\s+\(\d+(?:\.\d+)?\s*m?s\))?\s*$", "1"),        # jest, vitest
    (r"^\s*● (?!Console$)(.+?)\s*$", "1"),                                             # jest failure header
    (r"^\s*FAIL\s+(\S+ > .+?)\s*$", "1"),                                    # vitest
    (r"^(\S+) > (.+?) FAILED\s*$", "2"),                                    # gradle
    (r"^\[ERROR\] ([\w.$]+) -- Time elapsed:.*<<< (?:FAILURE|ERROR)!", "1"),  # maven surefire 3
    (r"^\[ERROR\] (\w+)\(([\w.$]+)\)\s+Time elapsed:.*<<< (?:FAILURE|ERROR)!", "21"),  # older surefire
    (r"^Test Case '-\[(\S+) (\w+)\]' failed", "2"),                            # xcodebuild, swift test
    (r"^\s*✘ Test (.+?) (?:recorded an issue|failed after)", "1"),            # swift-testing
    (r"^rspec \S+ # (.+?)\s*$", "1"),
    (r"^not ok \d+(?: -)? (.+?)\s*$", "tap"),
    (r"^\s*Failed (\S+) \[", "1"),                                          # dotnet test
    (r"^\d+\) ([\w\\]+::\w+)", "1"),                                          # phpunit
    (r"^\d+:\d+ \+\d+(?: ~\d+)? -\d+: (.+?) \[E\]\s*$", "1"),                   # flutter, dart
    (r"^\s*\d+ - (\S+) \((?:Failed|Timeout|SEGFAULT|Subprocess aborted|Exception|Not Run)\)", "1"),  # ctest
    (r"^\s*\d+\) test (.+?) \(([\w.]+)\)\s*$", "21"),                          # ExUnit
    (r"^(?:\[shard \d+\] )?\[(?:Failed|Timeout|Stopped|Canceled[^\]]*)\] (.+?)(?: \([^)]*\))*$", "1"),  # maestro
]
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def failed_tests(text):
    """The names of the tests a runner log reports as failed, in order, each once."""
    names, text = [], ANSI.sub("", text)
    for pattern, how in FAILED:
        for m in re.finditer(pattern, text, re.M):
            if how == "unittest":
                name = m.group(2) if m.group(2).endswith("." + m.group(1)) else f"{m.group(2)}.{m.group(1)}"
            elif how == "tap":
                if re.search(r"#\s*(?:TODO|SKIP)\b", m.group(1), re.I):
                    continue
                name = m.group(1)
            elif how == "2":
                name = f"{m.group(1)}.{m.group(2)}"
            elif how == "21":
                name = f"{m.group(2)}.{m.group(1)}"
            else:
                name = m.group(1)
            if name not in names:
                names.append(name)
    return names


# Maestro (gate.md step 7): subcommands that drive no device, and the ways it reaches Maestro Cloud.
MAESTRO_NO_DEVICE = {"list-devices", "check-syntax"}
MAESTRO_CLOUD = {"cloud", "login", "logout", "list-cloud-devices"}
MAESTRO_CLOUD_FLAGS = ("--analyze", "--api-key", "--api-url")
MAESTRO_VALUE_OPTS = {"-p", "--platform", "--udid", "--device", "--config", "--debug-output", "--format", "--output",
                      "-s", "--screen-size", "--shard-all", "--shard-split", "--test-output-dir", "--test-suite-name",
                      "-e", "--env", "--exclude-tags", "--include-tags", "--api-key", "--api-url"}
SHELL_OPS = {";", "&&", "||", "|", "&", "(", ")", ";;", "|&"}
WRAPPERS = {"exec", "env", "command", "nohup", "time", "sudo", "xargs", "timeout", "nice", "caffeinate", "npx",
            "bunx", "pnpm", "dlx", "yarn"}


def shell_words(text):
    """The words of one shell line, operators split off; a line shlex cannot read is split on blanks."""
    try:
        lex = shlex.shlex(text, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        return list(lex)
    except ValueError:
        return text.split()


def script_ops(cmd):
    """The shell operators (and `$(`/backticks) a command adds when it runs through `sh -c '…'`; [] otherwise
    (an argv run without a shell has no operators)."""
    try:
        argv = shlex.split(cmd or "")
    except ValueError:
        return ["unparsable"]
    while argv and re.fullmatch(r"[A-Za-z_]\w*=.*", argv[0]):
        argv = argv[1:]
    if argv and os.path.basename(argv[0]) == "env":
        argv = [a for a in argv[1:] if not re.fullmatch(r"[A-Za-z_]\w*=.*", a)]
    if len(argv) >= 3 and os.path.basename(argv[0]) in ("sh", "bash", "zsh", "dash") and argv[1] in ("-c", "-ec", "-lc"):
        ops = [w for w in shell_words(argv[2]) if w in SHELL_OPS or (w and set(w) <= set(";&|"))]
        return ops + (["$("] if "$(" in argv[2] or "`" in argv[2] else []) + script_ops(argv[2])
    return []


# What a runner prints when a test failed: read even when the command exited 0.
FAILURE_SIGNS = [
    re.compile(r"^FAILED \((?:failures|errors)=\d+", re.M),                     # unittest
    re.compile(r"^test result: FAILED\b", re.M),                                # cargo
    re.compile(r"^--- FAIL: |^FAIL\s+\S+\s+[\d.]+s\s*$", re.M),                   # go test
    re.compile(r"Tests run: \d+, Failures: [1-9]|Tests run: \d+, Failures: \d+, Errors: [1-9]"),  # maven
    re.compile(r"^\d+ tests? completed, [1-9]\d* failed", re.M),                 # gradle
    re.compile(r"^FAILURES!$|^ERRORS!$", re.M),                                   # phpunit
    re.compile(r"\bwith [1-9]\d* failures? \(", re.M),                            # xcodebuild
    re.compile(r"^\s*Failed:\s+[1-9]", re.M),                                     # dotnet
    re.compile(r": Some tests failed\.?$", re.M),                                # flutter, dart
    re.compile(r"^(?:\[shard \d+\] )?[1-9]\d*/\d+ Flows? Failed", re.M),            # maestro
    re.compile(r"^\d+ examples?, [1-9]\d* failures?", re.M),                       # rspec
    re.compile(r"^not ok \d+(?!.*#\s*(?:TODO|SKIP))", re.M | re.I),                # TAP
]


def failures_reported(text):
    """True when a runner log reports a failed test (a summary count or a runner's failure line)."""
    text = ANSI.sub("", text)
    for line in text.splitlines():
        if SUMMARY_LINE.match(line) and any(int(n) for n in re.findall(
                r"(\d+) (?:failed|failing|errors?)\b", line)):
            return True
    return any(p.search(text) for p in FAILURE_SIGNS)


def program_calls(text, names):
    """[(program, args)] of every call of a program in `names` in a command text: in command position, after a
    launcher (`npx`, `env`, `xargs -a f`, `timeout 60`…), and inside `sh -c '…'` strings."""
    calls = []
    for line in text.splitlines():
        words, start, wrapped = shell_words(line), True, False
        for i, word in enumerate(words):
            if any(c.isspace() for c in word):
                calls += program_calls(word, names)
            base = os.path.basename(word)
            if word in SHELL_OPS:
                start, wrapped = True, False
            elif (start or wrapped) and base in names:
                args = []
                for arg in words[i + 1:]:
                    if arg in SHELL_OPS:
                        break
                    args.append(arg)
                calls.append((base, args))
                start = wrapped = False
            elif start and re.fullmatch(r"[A-Za-z_]\w*=.*", word):
                continue
            elif (start or wrapped) and base in WRAPPERS:
                start, wrapped = False, True
            else:
                start = False
    return calls


def maestro_calls(text):
    """The argument lists of every `maestro` call in a command text."""
    return [args for _, args in program_calls(text, {"maestro"})]


def adb_calls(text):
    """(serials, problems) of every `adb` call: a device is named only by a leading `-s <serial>`; any other way
    to pick one (`-d`, `-e`, `-t <id>`, `ANDROID_SERIAL`, none at all) blocks, except `devices`, `version`, `help`."""
    serials, problems = [], []
    for _, args in program_calls(text, {"adb"}):
        serial, i, bad = None, 0, None
        while i < len(args) and args[i].startswith("-"):
            if args[i] == "-s" and i + 1 < len(args):
                serial, i = args[i + 1], i + 2
            else:
                bad = args[i]
                break
        sub = args[i] if i < len(args) else None
        if bad:
            problems.append(f"adb {bad} picks a device without -s <serial>")
        elif serial is None and sub not in (None, "devices", "version", "help"):
            problems.append("adb without -s <serial>")
        if serial:
            serials.append(serial)
    return serials, problems


def tool_args(args, value_opts, flags):
    """(positionals, {option: [values]}) of a tool's arguments, or None when an option is not one of
    `value_opts`/`flags` exactly (no abbreviation) or a value is missing."""
    pos, opts, i = [], {}, 0
    while i < len(args):
        a = args[i]
        if a.startswith("-") and a != "-":
            name, eq, value = a.partition("=")
            if name in flags and not eq:
                opts.setdefault(name, []).append(True)
            elif name in value_opts:
                if not eq:
                    if i + 1 >= len(args):
                        return None
                    i += 1
                    value = args[i]
                opts.setdefault(name, []).append(value)
            else:
                return None
        else:
            pos.append(a)
        i += 1
    return pos, opts


def maestro_call(args):
    """(what, ids) of one call: what is None (drives no device), 'cloud' (ids: what sends data out),
    'nodevice' or 'device' (ids: the device ids of --device/--udid, before or after the subcommand)."""
    if any(a in ("-h", "--help", "-v", "--version") for a in args):
        return None, []
    sub, skip, ids = None, False, []
    for i, a in enumerate(args):
        if skip:
            skip = False
        elif a in MAESTRO_VALUE_OPTS:
            skip = True
        elif sub is None and not a.startswith("-"):
            sub = a
        if a in ("--device", "--udid") and i + 1 < len(args):
            ids += args[i + 1].split(",")
        elif a.startswith(("--device=", "--udid=")):
            ids += a.split("=", 1)[1].split(",")
    out = [f for f in MAESTRO_CLOUD_FLAGS if any(a == f or a.startswith(f + "=") for a in args)]
    if sub in MAESTRO_CLOUD or out:
        return "cloud", [f"`maestro {sub}`" if sub in MAESTRO_CLOUD else f"`{out[0]}`"]
    if sub in MAESTRO_NO_DEVICE:
        return None, []
    ids = [i.strip() for i in ids if i.strip()]
    return ("device" if ids else "nodevice"), ids


def maestro_junit(args):
    """The --output file of a `--format junit` call, else None."""
    fmt = out = None
    for i, a in enumerate(args):
        for flag in ("--format", "--output"):
            value = args[i + 1] if a == flag and i + 1 < len(args) else a.split("=", 1)[1] \
                if a.startswith(flag + "=") else None
            if value is not None:
                fmt, out = (value, out) if flag == "--format" else (fmt, value)
    return out if fmt and fmt.lower() == "junit" else None


def load_of(run, text):
    """The 1-minute load average of a run: <run>/load, else the last `load average(s):` line of its log."""
    path = os.path.join(run, "load")
    if os.path.isfile(path) and read(path).split() and read(path).split()[0] != "unknown":
        return read(path).split()[0]
    found = re.findall(r"load averages?:\s*([0-9]+(?:[.,][0-9]+)?)", text)
    return found[-1] if found else None


class Gate:
    def __init__(self, args):
        self.args = args
        self.g = os.path.abspath(args.gate_dir)
        self.ev = os.path.abspath(args.ev or os.path.dirname(self.g))
        self.reasons = []            # (class, text, step); class BLOCKED | UNVERIFIED | WAIT_LOCK | WAIT_AREA
        self.lines = []
        self.sources = {}
        self.notes = []

    # ---- bookkeeping -------------------------------------------------------------------------
    def reason(self, cls, text, step):
        if (cls, text, step) not in self.reasons:
            self.reasons.append((cls, text, step))

    def source(self, path):
        if os.path.isfile(path):
            rel = os.path.relpath(path, self.ev)
            self.sources[rel if not rel.startswith("..") else path] = sha256_file(path)

    def blocked_before(self, step):
        """True when a BLOCKED or UNVERIFIED reason (not a waiting one) comes from a step before `step`."""
        return any(cls in ("BLOCKED", "UNVERIFIED") and s < step for cls, _, s in self.reasons)

    # ---- inputs ------------------------------------------------------------------------------
    def load(self):
        a = self.args
        if not os.path.isdir(self.g):
            raise BadInput(f"{a.gate_dir} is not a directory")
        if a.mode not in ("scoped", "full"):
            raise BadInput("--mode is scoped or full")
        self.base = git("rev-parse", "--verify", "--quiet", f"{a.base}^{{commit}}").strip()
        self.head = git("rev-parse", "--verify", "HEAD^{commit}").strip()
        if subprocess.run(["git", "merge-base", "--is-ancestor", self.base, self.head]).returncode:
            raise BadInput(f"--base {a.base} is not an ancestor of HEAD")
        journal = [(m.group(1), m.group(2).strip()) for m in map(JOURNAL.match, read(a.journal).splitlines()) if m]
        self.source(a.journal)
        specs = [t for p, t in journal if p == "spec"]
        if not specs:
            raise BadInput(f"{a.journal} has no `spec:` line")
        spec = specs[-1]
        kind = re.search(r"\bkind\s*[=:]\s*(behaviour|refactor|config|docs)\b", spec)
        prio = re.search(r"\bpriority\s*[=:]\s*(P[0-3])\b", spec)
        scope = re.search(r"\bscope\s*[=:]\s*([^\s|;]+(?:\s*,\s*[^\s|;]+)*)", spec)
        for name, found in (("kind=", kind), ("priority=", prio), ("scope=", scope)):
            if not found:
                raise BadInput(f"the newest `spec:` line has no `{name}` value")
        self.kind, self.priority = kind.group(1), prio.group(1)
        self.scope = [s.strip().strip("/") or "." for s in scope.group(1).split(",") if s.strip()]
        self.acs = sorted({int(n) for n in re.findall(r"\bAC-(\d+):", spec)})
        self.request = next((t for p, t in journal if p == "request"), "")
        self.decisions = [t for p, t in journal if p == "decision"]
        self.pins = {}
        for p, t in journal:
            if p == "guard_pinned":
                parts = t.split()
                if len(parts) >= 2:
                    self.pins[parts[0]] = parts[1]          # the newest line for a path counts
        # This wave: the lines after the newest `plan_approved:` (every line when there is none).
        starts = [i for i, (p, _) in enumerate(journal) if p == "plan_approved"]
        wave = journal[starts[-1] + 1:] if starts else journal
        first_gate = next((i for i, (p, _) in enumerate(wave) if p == "gate"), len(wave))
        self.amended = {}               # test -> (observed line, written before this wave's first gate:)
        for i, (p, t) in enumerate(wave):
            if p == "red_signal_amended":
                parts = t.split(" | ")
                self.amended[parts[0].strip()] = (parts[-1].strip() if len(parts) >= 3 else "", i < first_gate)
        self.red_seen = {}
        for p, t in wave:
            m = re.match(r"^(.+?)\s+([0-9a-fA-F]{7,40})\s+exit\s+(-?\d+)\s*$", t) if p == "red_seen" else None
            if m:
                self.red_seen[m.group(1)] = (m.group(2), int(m.group(3)))
        asked = []                      # needs_human lines in journal order: N<k> is asked[k-1]; [text, closed]
        for p, t in journal:
            if p == "needs_human":
                asked.append([t, False])
            elif p == "unblocked" and BY_ID.match(t):
                for k in re.findall(r"N(\d+)", BY_ID.match(t).group(1)):
                    if 1 <= int(k) <= len(asked):
                        asked[int(k) - 1][1] = True
        self.sec_ok = {}                # (rule, path:line) -> N<k>: a SEC-001/SEC-002 hit a human confirmed
        for rule, items in (("SEC-001", a.sec001_confirmed), ("SEC-002", a.sec002_confirmed)):
            flag = f"--{rule.lower().replace('-', '')}-confirmed"
            for item in items:
                m = re.fullmatch(r"(\S+:\d+)=N(\d+)", item)
                if not m:
                    raise BadInput(f"{flag} {item}: write <path>:<line>=N<k>")
                where, k = m.group(1), int(m.group(2))
                line = asked[k - 1] if 1 <= k <= len(asked) else None
                if not line or not line[1] or not re.fullmatch(
                        rf"confirm {rule} false positive at " + re.escape(where) + r"\b.*", line[0], re.I):
                    raise BadInput(f"{flag} {item}: N{k} is not a closed `needs_human: confirm {rule} "
                                   f"false positive at {where}` line")
                self.sec_ok[(rule, where)] = f"N{k}"
        self.plan = self.load_plan(a.plan)
        self.production_paths = [p for p in (self.plan.get("production_paths") or []) if isinstance(p, str)]
        static = os.path.join(self.g, "static.txt")
        self.gate_start = (os.path.getmtime(static) if os.path.isfile(static) else os.path.getmtime(self.g)) - 1

    def fresh(self, path):
        """A file this gate run wrote: not older than its static.txt."""
        return os.path.getmtime(path) >= self.gate_start

    def load_plan(self, path):
        text = read(path)
        self.source(path)
        block = re.search(r"```json\s*\n(.*?)\n```", text, re.S)
        try:
            plan = json.loads(block.group(1) if block else text)
        except ValueError as err:
            first = text.count("\n", 0, block.start(1)) if block else 0
            where = f"line {first + err.lineno} column {err.colno}" if hasattr(err, "lineno") else "somewhere"
            raise BadInput(f"{path}: the plan's json block does not parse at {where}: {getattr(err, 'msg', err)}; "
                           f"run check_plan.py selfcheck on it and fix what it names")
        if not isinstance(plan, dict):
            raise BadInput(f"{path}: the plan's json block is not an object")
        tests = plan.get("red_green_tests") or []
        if not isinstance(tests, list) or not all(
                isinstance(t, dict) and all(isinstance(v, str) for k, v in t.items()
                                            if k in ("name", "cmd", "test_path", "ac_ref", "red_signal", "red_condition"))
                for t in tests):
            raise BadInput(f"{path}: the plan's red_green_tests is not a list of objects with string fields; "
                           "run check_plan.py selfcheck on it and fix what it names")
        return plan

    def selfcheck(self):
        """check_plan.py selfcheck must PASS on the approved plan right before the gate (plan.md §4)."""
        tool = os.path.join(HERE, "check_plan.py")
        if not os.path.isfile(tool):
            raise BadInput("check_plan.py is missing beside gate_receipt.py")
        p = subprocess.run([sys.executable, "-B", tool, "selfcheck", self.args.plan, "--journal", self.args.journal,
                            "--base", self.base], capture_output=True, text=True)
        try:
            data = json.loads(p.stdout)
        except ValueError:
            data = None
        if p.returncode == 0 and isinstance(data, dict) and data.get("result") == "PASS":
            return
        if p.returncode == 1 and isinstance(data, dict):
            items = sorted({str(f.get("item")) for f in data.get("failed_checks") or [] if isinstance(f, dict)})
            self.reason("BLOCKED", f"plan: check_plan.py selfcheck FAIL ({', '.join(items) or 'no item named'}) — "
                                   "the plan must pass it before the gate (plan.md §4)", 1)
        else:
            why = (p.stderr.strip().splitlines() or ["no message"])[-1]
            self.reason("BLOCKED", f"plan: check_plan.py selfcheck did not run (exit {p.returncode}: {why})", 1)

    def declared_areas(self):
        """(active areas, areas answered N/A) from the plan's risk_areas, whatever its shape."""
        active, na = set(), set()
        self.promoted = set()

        def take(name, value):
            name = str(name).strip().upper().split()[0] if str(name).strip() else ""
            name = re.sub(r"[^A-Z]", "", name)
            if name not in AREAS:
                return
            texts = [value] if isinstance(value, str) else \
                [v for v in (value.values() if isinstance(value, dict) else []) if isinstance(v, str)]
            (na if any(re.match(r"\s*N/?A\b", t) for t in texts) else active).add(name)
            if isinstance(value, dict) and value.get("promoted") is True:
                self.promoted.add(name)

        raw = self.plan.get("risk_areas", [])
        if isinstance(raw, dict):
            for key, value in raw.items():
                take(key, value)
        elif isinstance(raw, list):
            for item in raw:
                if isinstance(item, str):
                    head, _, rest = item.partition(":")
                    take(head, rest.strip() or item)
                elif isinstance(item, dict):
                    name = item.get("area") or item.get("name") or item.get("id") or ""
                    take(name, item)
        return active, na

    # ---- steps 1, 2, 9: git facts --------------------------------------------------------------
    def git_facts(self):
        hidden = [l for l in git("ls-files", "-v").splitlines() if re.match(r"^[a-zS] ", l)]
        if hidden:
            self.reason("BLOCKED", f"hidden files: {len(hidden)} file(s) marked skip-worktree or assume-unchanged", 1)
        dirty = git("status", "--porcelain").splitlines()
        short = os.path.basename(self.g)
        named = re.match(r"^gate-([0-9a-f]{4,40})$", short)
        moved = not named or not self.head.startswith(named.group(1))
        if dirty or moved:
            self.reason("UNVERIFIED", "tree changed during gate", 9)
        self.tree_note = "clean tree before and after" if not (dirty or moved) else \
            (f"tree not clean: {len(dirty)} path(s)" if dirty else f"HEAD is not the commit {short} was made for")
        fp = subprocess.run([sys.executable, "-B", os.path.join(HERE, "diff_fingerprint.py"), self.base, "HEAD"],
                            capture_output=True, text=True)
        if fp.returncode or len(fp.stdout.split()) != 2:
            raise BadInput("diff_fingerprint.py failed: " + ((fp.stderr.strip().splitlines() or ["no message"])[-1]))
        self.fingerprint, self.npaths = fp.stdout.split()
        self.rows = list(lf.changes(self.base, self.head))       # (old_mode, new_mode, blob, status, old, new)
        self.paths = sorted({p for r in self.rows for p in ((r[5],) if r[3] in "A" else (r[4], r[5]))})
        self.numstat = {}
        for field in git("diff", "--numstat", "-z", "--no-renames", self.base, self.head, "--").split("\0"):
            parts = field.split("\t", 2)
            if len(parts) == 3:
                added, removed, path = parts
                self.numstat[path] = None if added == "-" else int(added) + int(removed)
        if self.args.trial_merge_of:
            parents = git("rev-list", "--parents", "-n", "1", "HEAD").split()[1:]
            other = git("rev-parse", "--verify", "--quiet", f"{self.args.trial_merge_of}^{{commit}}").strip()
            if parents != [self.base, other]:
                raise BadInput("--trial-merge-of: HEAD is not a merge of --base and that commit")
            self.trial = other

    # ---- step 2: scope, areas, tier ------------------------------------------------------------
    def in_scope(self, path):
        allowed = list(self.scope) + list(self.args.scope_add)
        return any(s in ROOT_SCOPES or path == s or path.startswith(s + "/") for s in allowed)

    def root_scope_check(self):
        """A scope of the whole repository (`.`, `*`, `**`) needs tier L and a `decision:` line naming it."""
        for s in sorted(set(self.scope) & ROOT_SCOPES):
            named = any(re.search(r"\bscope=" + re.escape(s) + r"(?=[\s|,;]|$)", d) for d in self.decisions)
            if self.tier_value != "L" or not named:
                self.reason("BLOCKED", f"scope: root scope `{s}` needs tier L and a `decision:` line naming "
                                       f"`scope={s}`", 2)

    def scope_check(self):
        for path in self.args.scope_add:
            norm = os.path.normpath(path) if path else "."
            if norm in ROOT_SCOPES or norm.startswith(("..", "/")) or path.rstrip("/") != norm or "*" in path:
                raise BadInput(f"--scope-add {path}: give one repository path (never the root, a glob or `..`); "
                               "the whole repository is the spec's root scope, which needs tier L")
            word = r"(?<![\w./-])" + re.escape(path) + r"(?![\w./-])"
            if not any(re.search(r"\bclass:\s*big\b", d) and re.search(word, d) for d in self.decisions):
                raise BadInput(f"--scope-add {path}: no `decision:` line with `class: big` names it")
        outside = [p for p in self.paths if not self.in_scope(p)]
        self.outside = outside
        if outside:
            self.reason("BLOCKED", f"scope: {len(outside)} file(s) outside the task scope", 2)

    def path_areas(self):
        found = {}
        for path in self.paths:
            low_words = words(path)
            name = os.path.basename(path)
            parts = path.split("/")
            for area in AREAS:
                hit = bool(AREA_WORDS.get(area, set()) & low_words) or any(
                    fnmatch.fnmatch(name.lower(), g.lower()) for g in AREA_GLOBS.get(area, [])) or any(
                    sub in path.lower() for sub in AREA_SUBSTR.get(area, ()))
                if area == "UI" and not hit:
                    hit = any(p.lower() in UI_DIRS or p.lower().startswith(("layout-", "drawable-"))
                              for p in parts[:-1]) and is_production(path, self.production_paths)
                if area == "DEP" and (lf.matches(path, lf.MANIFEST) or is_lockfile(path)):
                    hit = True
                if hit:
                    found.setdefault(area, path)
        return found

    def content_areas(self):
        """{area: '<path>:<line>'}: the first added production line whose content shows the area (AREA_CONTENT)."""
        found, path, line, hunk = {}, None, 0, False
        diff = git("-c", "core.quotePath=false", "diff", "-U0", "--no-color", "--no-ext-diff", "--src-prefix=a/",
                   "--dst-prefix=b/", "-M", self.base, self.head, "--")
        for text in diff.splitlines():
            if text.startswith("diff --git "):
                path, hunk = None, False
            elif not hunk and text.startswith("+++ "):
                path = text[6:] if text.startswith("+++ b/") else None
                if path and not is_production(path, self.production_paths):
                    path = None
            elif text.startswith("@@"):
                m = re.match(r"^@@ -\S+ \+(\d+)", text)
                line, hunk = (int(m.group(1)) if m else 0), True
            elif hunk and text.startswith("+") and path:
                for area, patterns in AREA_CONTENT.items():
                    if area not in found and any(p.search(text[1:]) for p in patterns):
                        found[area] = f"{path}:{line}"
                line += 1
        return found

    def areas(self):
        declared, na = self.declared_areas()
        self.triggers = self.path_areas()
        for area, where in self.content_areas().items():
            self.triggers.setdefault(area, f"{where} (content)")
        undeclared = [a for a in AREAS if a in self.triggers and a not in declared]
        for area in undeclared:
            self.reason("BLOCKED", f"plan: undeclared risk area {area} ({self.triggers[area]})", 2)
        self.active = [a for a in AREAS if a in declared or a in self.triggers]
        self.undeclared = undeclared

    def embedded(self, docs):
        """Docs a code or build step may embed or run: fail closed when unsure."""
        tree = git("ls-tree", "-r", "--name-only", "HEAD").splitlines()
        if any(os.path.basename(p) == "book.toml" for p in tree):
            return set(docs)
        out = set()
        hits = git("grep", "-h", "-I", "-E", r"doctest-glob|testfile\(|include_str!|include_bytes!|go:embed",
                   "HEAD", "--", ".", check=False)
        patterns = {os.path.basename(t) for t in re.findall(r"[\w./*?\-]*[*?][\w./*?\-]*|[\w./\-]+\.\w+", hits)}
        for doc in docs:
            if any(fnmatch.fnmatch(os.path.basename(doc), p) for p in patterns if p):
                out.add(doc)
        for doc in docs:          # its file name in any file that is not a doc (as check_plan.py reads it)
            hit = git("grep", "-l", "-F", "-I", os.path.basename(doc), "HEAD", "--", ".",
                      *[f":(exclude,glob,icase)**/*{e}" for e in DOC_EXT], check=False).strip()
            if hit:
                out.add(doc)
        return out

    def tier(self):
        why_l = []
        plan_tier = str(self.plan.get("tier", "")).strip().upper()
        if self.priority == "P0":
            why_l.append("P0")
        if plan_tier == "L":
            why_l.append("the plan says L")
        if len(self.rows) > 5:
            why_l.append(f"{len(self.rows)} files changed (more than 5)")
        for item in self.locked:
            if item["tier"] in ("human", "hard"):
                why_l.append(f"high-risk file {item['path']} ({item['tier']} tier)")
            elif item["reason"].endswith("lines changed or removed"):
                why_l.append(f"high-risk file {item['path']} (existing test, lines changed or removed)")
        for path in self.paths:
            hit = high_risk_word(path)
            if hit:
                why_l.append(f"high-risk file {path} (word {hit})")
        for area in self.active:
            if area in PROMOTE_L:
                why_l.append(f"area {area}")
            elif area in self.promoted:
                why_l.append(f"area {area} (the plan's entry says promoted)")
        prod = [p for p in self.paths if is_production(p, self.production_paths)]
        docs = [p for p in self.paths if is_doc(p) and p not in self.production_paths]
        self.prod_files = prod
        if why_l:
            self.tier_value, self.tier_why = "L", why_l
        else:
            self.tier_rest(prod, docs)
        if plan_tier in ("S", "XS") and self.tier_value != plan_tier:
            self.reason("BLOCKED", f"tier: the plan says {plan_tier}, the diff gives {self.tier_value} "
                                   "(back to station 1 for the challenge)", 2)
        elif plan_tier == "M" and self.tier_value in ("S", "XS"):
            # the diff never lowers the review the plan was challenged for
            self.tier_value, self.tier_why = "M", [f"the plan says M (the diff alone gives {self.tier_value})"]

    def tier_rest(self, prod, docs):
        """XS, S or M for a diff that is not tier L."""
        lines = [self.numstat.get(p) for p in prod]
        locked_ok = all(i["tier"] == "soft" and i["reason"].endswith("additions only") for i in self.locked)
        xs_fail = []
        if any(n is None for n in lines):
            xs_fail.append("a binary production file")
        elif sum(lines) > 30:
            xs_fail.append(f"{sum(lines)} changed production lines")
        if len(prod) > 2:
            xs_fail.append(f"{len(prod)} production files")
        if not locked_ok:
            xs_fail.append("a locked file")
        if self.active:
            xs_fail.append("an active risk area")
        if self.priority not in ("P2", "P3"):
            xs_fail.append(self.priority)
        if self.kind not in ("behaviour", "refactor"):
            xs_fail.append(f"kind {self.kind}")
        if not prod:
            xs_fail.append("no production file")
        safe = [d for d in docs if not (set(d.lower().split("/")[:-1]) & NOT_DOC_DIRS)
                and not lf.matches(d, lf.AGENT) and not any(i["path"] == d for i in self.locked)]
        if not xs_fail:
            self.tier_value = "XS"
            self.tier_why = [f"{sum(lines)} production line(s) in {len(prod)} file(s), no locked file, no risk area, "
                             f"{self.priority}, {self.kind}"]
        elif len(safe) == len(self.paths) and self.paths and not (set(safe) & self.embedded(safe)):
            self.tier_value, self.tier_why = "S", [f"{len(safe)} safe doc(s), none embedded"]
        else:
            self.tier_value = "M"
            self.tier_why = ["not L; not XS: " + ", ".join(xs_fail)]

    # ---- step 3: static checks and secret scanners ---------------------------------------------
    def static(self):
        path = os.path.join(self.g, "static.txt")
        if not os.path.isfile(path):
            self.reason("UNVERIFIED", "static checks did not run", 3)
            self.static_line = "static checks: did not run"
            return
        self.source(path)
        text = read(path)
        code = re.findall(r"^exit (\d+)\s*$", text, re.M)
        fresh = subprocess.run([sys.executable, "-B", os.path.join(HERE, "static_check.py"), self.base, "HEAD",
                                *self.production_flags()], capture_output=True, text=True)
        saved = [l for l in text.splitlines() if l.strip() and not re.match(r"^exit \d+$", l)]
        if not code or code[-1] == "1" or fresh.returncode == 1:
            self.reason("UNVERIFIED", "static checks did not run", 3)
        elif saved != [l for l in fresh.stdout.splitlines() if l.strip()] or int(code[-1]) != fresh.returncode:
            self.reason("UNVERIFIED", "static checks: static.txt differs from static_check.py on this diff "
                                      "(with the plan's production_paths)", 3)
        summary = re.search(r"^static checks: (\d+) critical · (\d+) warn · suppressions: (\d+)", text, re.M)
        if not summary:
            self.static_line = "static checks: no summary line"
            self.reason("UNVERIFIED", "static checks did not run", 3)
            return
        critical, warn, supp = (int(n) for n in summary.groups())
        hits = [(r, w) for r, w in re.findall(r"^(\S+) critical (\S+:\d+)", text, re.M) if r in ("SEC-001", "SEC-002")]
        stray = sorted(set(self.sec_ok) - set(hits))
        if stray:
            raise BadInput("a --sec00N-confirmed flag names no critical finding of that rule in static.txt: " +
                           ", ".join(f"{r} {w}" for r, w in stray))
        self.sec_lines = [f"{r} confirmed by a human: {w} ({self.sec_ok[(r, w)]})" for r, w in sorted(set(hits))
                          if (r, w) in self.sec_ok]
        critical_left = critical - sum(1 for hit in hits if hit in self.sec_ok)
        warns = [f"{m.group(1)} {m.group(2)}" for m in
                 re.finditer(r"^(\S+) warn (\S+:\d+)", text, re.M)]
        shown = f" ({', '.join(warns[:8])}{', …' if len(warns) > 8 else ''})" if warns else ""
        self.static_line = f"static checks: {critical} critical · {warn} warn{shown} · suppressions: {supp}"
        if critical_left:
            self.reason("BLOCKED", f"static checks: {critical_left} critical finding(s)", 3)

    def production_flags(self):
        return [f for p in self.production_paths for f in ("--production-path", p)]

    def all_runs(self, name):
        """[(k, run directory)] of <G>/<name>, <name>-r2, <name>-r3 …, oldest first."""
        runs = []
        for path in glob.glob(os.path.join(glob.escape(self.g), name + "*")):
            m = re.fullmatch(re.escape(name) + r"(?:-r(\d+))?", os.path.basename(path))
            if m and os.path.isdir(path):
                runs.append((int(m.group(1) or 1), path))
        return sorted(runs)

    def newest_run(self, name):
        """The newest run directory of <G>/<name> (None when there is none)."""
        runs = self.all_runs(name)
        return runs[-1][1] if runs else None

    def earlier_runs(self, name, codes):
        """The earlier runs of <name> (not the newest) that exited with one of `codes`: a rerun never wipes them."""
        return [os.path.basename(path) for _, path in self.all_runs(name)[:-1] if self.run_facts(path)[0] in codes]

    def config_list(self, key):
        """The comma list of `key:` in the main checkout's .aas/config; [] without the file or the key."""
        common = git("rev-parse", "--path-format=absolute", "--git-common-dir").strip()
        path = os.path.join(os.path.dirname(os.path.normpath(common)), ".aas", "config")
        if not os.path.isfile(path):
            return []
        self.source(path)
        values = [m.group(1) for m in (re.match(rf"\s*{re.escape(key)}\s*:(.*)$", l)
                                       for l in read(path).splitlines()) if m]
        if len(values) > 1:
            raise BadInput(f"{path}: {key} is given {len(values)} times")
        return [v.strip() for v in values[0].split(",") if v.strip()] if values else []

    def retry_check(self, name, role, runs, cmd):
        """A pass after a failure of the same command counts only when every test that failed earlier is named in
        that run's log and matches timing_sensitive_tests (gate.md step 7). Returns the `retried:` line or None."""
        label = "tests" if role == "test" else role
        globs = self.config_list("timing_sensitive_tests")
        tests, loads, idle = [], [], False
        for _, path in runs[:-1]:
            code, _, earlier = self.run_facts(path)
            run = os.path.basename(path)
            if code in (0, None, 127):          # passed, or no result: vanished or could not start
                continue
            if earlier is None or command_argv(earlier) != command_argv(cmd or ""):
                self.reason("BLOCKED", f"{label}: {run} failed (exit {code}), then {name} passed with another "
                                       "command", 7)
                return None
            if code == 125 and not idle:        # the one verbose rerun after a first idle kill
                idle = True
                continue
            out = read(os.path.join(path, "out.log")) if os.path.isfile(os.path.join(path, "out.log")) else ""
            failed = failed_tests(out) if role == "test" and code not in (124, 125) and code < 128 else []
            # a glob matches the full test id or its last component (`a.B.test_x`, `f.py::B::test_x`, `B#test_x`)
            bad = [t for t in failed if not any(fnmatch.fnmatchcase(t, g) or
                                                fnmatch.fnmatchcase(re.split(r"::|[.#/]", t)[-1], g) for g in globs)]
            if not failed or bad:
                what = f"{', '.join(bad)} not in timing_sensitive_tests" if failed else \
                    f"no failed test named in {run}/out.log (exit {code})"
                self.reason("BLOCKED", f"{label}: {name} failed, then passed on retry — {what} "
                                       "(unblock.md T1 flaky)", 7)
                return None
            tests += [t for t in failed if t not in tests]
            load = load_of(path, out)
            if load:
                loads.append(load)
        if not tests:
            return None
        return f"retried: {name} ×{len(runs)} — {', '.join(tests)} (timing_sensitive_tests; " \
               f"load {', '.join(loads) or 'not recorded'})"

    def runs_named(self, prefix):
        """The newest run directory of every <prefix><n> in <G>."""
        names = {re.sub(r"-r\d+$", "", os.path.basename(p))
                 for p in glob.glob(os.path.join(glob.escape(self.g), prefix + "*")) if os.path.isdir(p)}
        return [self.newest_run(n) for n in sorted(names)]

    DETECT_SECRETS = ('detect-secrets-hook --baseline .secrets.baseline $(git diff --name-only --diff-filter=AM "$0" '
                      'HEAD)')

    def scan_problem(self, tool, cmd):
        """Why a scan run is not the command of gate.md step 3 over BASE..HEAD (None when it is)."""
        try:
            argv = shlex.split(cmd or "")
        except ValueError:
            return "its command line does not parse"
        if argv and re.fullmatch(r"[A-Za-z_]\w*=.*", argv[0]):
            return "it sets variables before the scanner"
        if tool == "detect-secrets":
            if len(argv) == 4 and os.path.basename(argv[0]) == "sh" and argv[1] == "-c" and \
                    argv[2] == self.DETECT_SECRETS and self.same_commit(argv[3], self.base):
                return None
            return "not the detect-secrets-hook command of gate.md step 3 with the base as $0"
        found = shutil.which(SCANNERS[tool][0])
        if not argv or not (argv[0] == SCANNERS[tool][0] or
                            (found and os.path.realpath(argv[0]) == os.path.realpath(found))):
            return f"its program is not the installed {SCANNERS[tool][0]}"
        if tool == "gitleaks":
            parsed = tool_args(argv[1:], {"--log-opts", "--report-path", "--report-format"},
                               {"--no-banner", "--redact", "-v", "--verbose"})
            if not parsed or parsed[0] != ["detect"] or len(parsed[1].get("--log-opts", [])) != 1:
                return "not `gitleaks detect … --log-opts <base>..HEAD` with the options of gate.md step 3"
            rng = parsed[1]["--log-opts"][0].split("..")
            if len(rng) != 2 or not self.same_commit(rng[0], self.base) or not self.same_commit(rng[1], self.head):
                return f"its range is not {self.base[:12]}..HEAD"
            return None
        parsed = tool_args(argv[1:], {"--since-commit"}, {"--fail", "--no-update", "--json", "-j", "--no-verification"})
        if not parsed or len(parsed[0]) != 2 or parsed[0][0] != "git" or "--fail" not in parsed[1] or \
                len(parsed[1].get("--since-commit", [])) != 1:
            return "not `trufflehog git file://<worktree> --since-commit <base> --fail` (gate.md step 3)"
        url = parsed[0][1]
        top = git("rev-parse", "--show-toplevel").strip()
        if not url.startswith("file://") or os.path.realpath(url[7:]) != os.path.realpath(top):
            return "its repository is not this worktree"
        if not self.same_commit(parsed[1]["--since-commit"][0], self.base):
            return f"its --since-commit is not {self.base[:12]}"
        return None

    def scanners(self):
        configured = set()
        for tool, (_, _, files) in SCANNERS.items():
            if any(self.exists(f, (self.base,)) for f in files):
                configured.add(tool)
        for name in (".pre-commit-config.yaml", ".pre-commit-config.yml"):
            text = git("show", f"{self.base}:{name}", check=False)
            for tool in SCANNERS:
                if tool in text:
                    configured.add(tool)
        parts = []
        for tool, (binary, finding_code, _) in SCANNERS.items():
            installed = shutil.which(binary) is not None
            run = self.newest_run(f"scan-{tool}")
            unavailable = os.path.join(self.ev, f"scan-{tool}-unavailable.log")
            problem = None
            if run:
                code, _, cmd = self.run_facts(run)
                self.env_check(f"secret scanner {tool}", run)
                for earlier in self.earlier_runs(f"scan-{tool}", (finding_code,)):
                    self.reason("BLOCKED", f"static checks: secret scanner: {tool} reported findings in {earlier}", 3)
                problem = self.scan_problem(tool, cmd)
            if problem:
                parts.append(f"{tool} not counted ({os.path.basename(run)} is not the scan)")
                self.reason("BLOCKED" if tool in configured else "UNVERIFIED",
                            f"secret scan: {os.path.basename(run)} is not the {tool} scan of gate.md step 3: {problem}",
                            3)
            elif run:
                if code == 0:
                    parts.append(f"{tool} exit 0")
                elif code == finding_code:
                    parts.append(f"{tool} exit {code} (findings)")
                    self.reason("BLOCKED", f"static checks: secret scanner: {tool} reported findings", 3)
                else:
                    parts.append(f"{tool} exit {code}")
                    self.reason("UNVERIFIED", f"secret scanner {tool} did not run (exit {code})", 3)
            elif tool in configured and not installed and os.path.isfile(unavailable) and self.fresh(unavailable):
                self.source(unavailable)
                parts.append(f"{tool} unavailable here (awaiting a human)")
                self.reason("WAIT_AREA", f"secret scan: {tool} unavailable here", 3)
            elif tool in configured:
                parts.append(f"{tool} configured, not run")
                self.reason("BLOCKED", f"secret scan: {tool} configured but not run", 3)
            elif installed and tool != "detect-secrets":
                parts.append(f"{tool} installed, not run")
                self.reason("UNVERIFIED", f"secret scanner {tool} is installed but was not run over BASE..HEAD", 3)
        self.scanner_line = "secret scanner: " + (" · ".join(parts) if parts else "not configured, none installed")

    # ---- step 4: locked files ----------------------------------------------------------------
    def locked_check(self):
        cmd = [sys.executable, "-B", os.path.join(HERE, "locked_files.py"), self.base, "HEAD",
               *[f for g in self.args.gate_file for f in ("--gate-file", g)], *self.production_flags()]
        fresh = subprocess.run(cmd + ["--json"], capture_output=True, text=True)
        if fresh.returncode not in (0, 3):
            raise BadInput(f"locked_files.py failed: {fresh.stderr.strip()}")
        self.locked = json.loads(fresh.stdout)["locked"]
        printed = subprocess.run(cmd, capture_output=True, text=True).stdout
        path = os.path.join(self.g, "locked.txt")
        if not os.path.isfile(path):
            self.reason("UNVERIFIED", "locked-file check did not run", 4)
        else:
            self.source(path)
            text = read(path)
            code = re.findall(r"^exit (\d+)\s*$", text, re.M)
            saved = sorted(l for l in text.splitlines() if l.strip() and not re.match(r"^exit \d+$", l))
            want = sorted(l for l in printed.splitlines() if l.strip())
            if not code or code[-1] not in ("0", "3"):
                self.reason("UNVERIFIED", "locked-file check did not run", 4)
            elif saved != want:
                self.reason("UNVERIFIED", "locked-file check: locked.txt differs from locked_files.py with the "
                                          "declared --gate-file paths and the plan's production_paths", 4)
        entries, human_named, waiting = [], [], 0
        always_first = lf.SENSITIVE + [".aas/**"] + lf.AGENT_HOOKS
        for item in self.locked:
            label = {"human": "human-only tier", "hard": "hard tier", "soft": "soft tier"}[item["tier"]]
            if item["tier"] == "human":
                named = self.names_in_request(item["path"]) and not any(
                    lf.matches(p, always_first) for p in (item["path"], item["old_path"]))
                if named:
                    human_named.append(item["path"])
                    state = "awaiting human approval"
                else:
                    state = "human-only file changed, not named by the request"
            else:
                waiting += 1
                state = "awaiting review"
            entries.append(f"{item['path']} {item['status']} {item['blob'][:12]} — {label} ({item['reason']}) — {state}")
        early = [i for i in self.locked if i["tier"] == "human" and i["path"] not in human_named]
        if early:
            self.reason("BLOCKED", "head lock: human-only file changed", 4)
        for path in human_named:
            self.reason("WAIT_LOCK", f"head lock: human approval required for {path}", 4)
        if waiting:
            self.reason("WAIT_LOCK", f"head lock: {waiting} locked file(s) changed without approval", 4)
        self.locked_line = "locked files: " + (" · ".join(entries) if entries else "none")

    def names_in_request(self, path):
        """The request names the exact file, or a directory that holds it written with its slash (`config/`)."""
        parts = path.split("/")
        exact = r"(?<![\w./-])" + re.escape(path) + r"(?![\w./-])"
        dirs = [r"(?<![\w./-])" + re.escape("/".join(parts[:i]) + "/") for i in range(1, len(parts))]
        return any(re.search(p, self.request) for p in [exact] + dirs)

    # ---- step 5: store ---------------------------------------------------------------------------
    def store(self):
        path = os.path.join(self.g, "store.txt")
        try:
            from store_check import mobile_kind, Bad as StoreBad      # one detection for both scripts
        except ImportError as err:
            raise BadInput(f"store_check.py offers no mobile_kind(): {err}")
        try:
            mobile = mobile_kind(git("rev-parse", "--show-toplevel").strip()) is not None
        except (StoreBad, OSError):
            mobile = True                       # unsure: store.txt is required
        if not os.path.isfile(path):
            self.store_line = "store: not applicable" if not mobile else "store: did not run"
            if mobile:
                self.reason("UNVERIFIED", "store checks did not run (the repo has a mobile project)", 5)
            return
        self.source(path)
        # One run per `exit N` line: the tracked files, then the merged manifest when step 7 built the app.
        runs = re.findall(r"(.*?)^exit (\d+)\s*$", read(path), re.M | re.S)
        mobile_note = "store.txt says not applicable, but the repo has a mobile project"
        if not runs:
            self.store_line = "store: did not run"
            self.reason("UNVERIFIED", "store checks did not run", 5)
            return
        lines, critical = [], 0
        for text, code in runs:
            summary = STORE.findall(text)
            if code == "0" and not summary and re.search(r"^store: not applicable\s*$", text, re.M):
                lines.append("store: not applicable")
                if mobile:
                    self.reason("UNVERIFIED", f"store checks: {mobile_note}", 5)
            elif code not in ("0", "2") or not summary:
                lines.append(f"store: did not run (exit {code})")
                self.reason("UNVERIFIED", "store checks did not run", 5)
            else:
                c, warn, pre, unresolved = summary[-1]
                lines.append(f"store: {c} critical · {warn} warn" + (f" ({pre} pre-existing)" if pre else "") +
                             f" · unresolved: {unresolved}")
                critical += int(c) or (code == "2")
        self.store_line = lines[-1] if len(lines) == 1 else \
            lines[0] + " · merged manifest: " + "; ".join(l[len("store: "):] for l in lines[1:])
        if critical:
            self.reason("BLOCKED", f"store compliance: {critical} critical finding(s)", 5)

    # ---- run directories -----------------------------------------------------------------------
    def run_facts(self, run):
        """(exit code or None, elapsed seconds or None, command text or None) of a run_logged.py start directory."""
        for name in ("exit", "killed", "cmdline", "env", "out.log", "started"):
            self.source(os.path.join(run, name))

        def number(name):
            try:
                return int(read(os.path.join(run, name)).strip())
            except (OSError, ValueError):
                return None
        code = number("killed") if number("killed") is not None else number("exit")
        started = number("started")
        elapsed = None
        if code is not None and started is not None:
            elapsed = max(0, int(round(os.path.getmtime(os.path.join(run, "exit")) - started)))
        cmd = None
        if os.path.isfile(os.path.join(run, "cmdline")):
            # one argument per line; `\\` is a backslash and `\n` a line break, decoded left to right
            args = [re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), l)
                    for l in read(os.path.join(run, "cmdline")).splitlines()]
            cmd = " ".join(shlex.quote(a) for a in args)
        return code, elapsed, cmd

    def env_of(self, run):
        """(clean?, passed names) from <run>/env or the env line in its log; (None, []) when not recorded."""
        for name in ("env", "out.log"):
            path = os.path.join(run, name)
            if os.path.isfile(path):
                m = ENV_LINE.search(read(path))
                if m:
                    passed = [n.replace("(unset)", "") for n in (m.group(2) or "").split(",") if n and n != "none"]
                    return m.group(1) == "clean", passed
        return None, []

    def count_tests(self, text):
        """The number of tests the runner says it ran; 0 when it says none ran; None when it says nothing."""
        found, text = [], ANSI.sub("", text)
        shards = dict(re.findall(r"^(\[shard \d+\] )?\d+/(\d+) Flows? (?:Passed|Failed)\b", text, re.M))
        if shards:                                                                           # maestro
            found.append(sum(int(n) for n in shards.values()))
        for line in text.splitlines():
            if SUMMARY_LINE.match(line):
                found.append(sum(int(n) for n in SUMMARY_COUNT.findall(line)))
        for pattern, how in COUNTS:
            hits = pattern.findall(text)
            if hits:
                found.append(len(hits) if how == "lines" else
                             sum(int(a) + int(b) for a, b in hits) if how == "sum_all" else
                             sum(int(n) for n in hits) if how == "sum" else
                             int(hits[-1][0]) + int(hits[-1][1] or 0) if how == "flutter" else int(hits[-1]))
        if found:
            return max(found)
        return 0 if NO_TESTS.search(text) else None

    def env_check(self, label, run):
        clean, passed = self.env_of(run)
        if clean is None:
            self.reason("UNVERIFIED", f"{label}: no record that it ran with a clean environment", 7)
            return "env not recorded"
        if not clean:
            self.reason("UNVERIFIED", f"{label}: ran with the inherited environment (no --clean-env)", 7)
            return "env inherited"
        self.credential_check(label, passed)
        return f"env clean, passed {','.join(passed) or 'none'}"

    def credential_check(self, label, passed):
        """A credential-like passed name needs a big `decision:` line with `pass_env=<NAME> target=local`."""
        for name in passed:
            if CREDENTIAL_NAME.search(name) and not any(
                    re.search(r"\bclass:\s*big\b", d) and re.search(rf"\bpass_env={re.escape(name)}(?![\w])", d)
                    and re.search(r"\btarget=local\b", d) for d in self.decisions):
                self.reason("BLOCKED", f"env: {label} was passed {name} without a big `decision:` line holding "
                                       f"`pass_env={name} target=local`", 7)

    def outcome(self, label, code, step):
        if code is None:
            self.reason("UNVERIFIED", f"{label} did not finish (no exit code: call `wait` again)", step)
        elif code == 0:
            return True
        elif code in (124, 125):
            self.reason("BLOCKED", f"{label} timed out", step)
        elif code > 128:
            self.reason("BLOCKED", f"{label} was killed by a signal", step)
        else:
            self.reason("BLOCKED", f"{label} failed (exit {code})", step)
        return False

    # ---- step 7: commands ------------------------------------------------------------------------
    def commands(self):
        roles = {}
        for value in self.args.role:
            name, _, role = value.partition("=")
            if role not in ROLES or not re.fullmatch(r"cmd-\d+", name):
                raise BadInput(f"--role {value}: give cmd-<n>=<{'|'.join(sorted(ROLES))}>")
            roles[name] = role
        sources = self.cmd_sources = self.source_lines()
        names = sorted({re.sub(r"-r\d+$", "", os.path.basename(p))
                        for p in glob.glob(os.path.join(glob.escape(self.g), "cmd-*")) if os.path.isdir(p)},
                       key=lambda s: int(re.sub(r"\D", "", s) or 0))
        for name in names:
            if name not in roles:
                raise BadInput(f"{name}: give its role with --role {name}=<{'|'.join(sorted(ROLES))}>")
        for name in roles:
            if name not in names:
                raise BadInput(f"--role {name}: no run directory {name} in {self.g}")
        self.cmd_lines = []
        self.green_logs = []            # out.log of every test command that exited 0 with a count above 0
        tests_ran = []
        early = any(c == "BLOCKED" and s <= 5 for c, _, s in self.reasons)
        executables = set()
        self.retried = []
        for name in names:
            runs = self.all_runs(name)
            run = runs[-1][1]
            label = f"command {roles[name]} ({os.path.basename(run)})"
            code, elapsed, cmd = self.run_facts(run)
            if runs[-1][0] > 3 or len(runs) > 3:
                self.reason("BLOCKED", f"{name} was run {max(len(runs), runs[-1][0])} times: a command runs at most "
                                       f"3 times ({name}, -r2, -r3)", 7)
            elif code == 0 and len(runs) > 1:
                line = self.retry_check(name, roles[name], runs, cmd)
                if line:
                    self.retried.append(line)
            env = self.env_check(label, run)
            out = read(os.path.join(run, "out.log")) if os.path.isfile(os.path.join(run, "out.log")) else ""
            extra = ""
            if roles[name] == "test" and code == 0 and failures_reported(out):
                self.reason("BLOCKED", f"{label} exited 0, but its log reports failed tests "
                                       f"({', '.join(failed_tests(out)[:3]) or 'a failure count above 0'})", 7)
            if roles[name] == "test" and code == 0:
                n = self.count_tests(out)
                for args in maestro_calls(cmd or ""):
                    report = maestro_junit(args)
                    if not report:
                        continue
                    if os.path.dirname(os.path.realpath(report)) != os.path.realpath(run) or \
                            not os.path.isfile(report):
                        self.reason("UNVERIFIED", f"tests: the maestro JUnit report {report} is not a file of "
                                                  f"{os.path.basename(run)}/", 7)
                        continue
                    self.source(report)
                    try:
                        cases = [e for e in ET.parse(report).iter() if e.tag == "testcase"]
                        n = sum(1 for e in cases if "skip" not in (e.get("status") or "").lower())
                        failed = sum(1 for e in cases for f in e if f.tag in ("failure", "error"))
                        if failed:
                            self.reason("BLOCKED", f"tests: the maestro JUnit report of {os.path.basename(run)} "
                                                   f"lists {failed} failed flow(s)", 7)
                    except (ET.ParseError, OSError):
                        self.reason("UNVERIFIED", f"tests: the maestro JUnit report {report} does not parse", 7)
                extra = f"   ({n} tests)" if n is not None else ""
                if n is None:
                    self.reason("UNVERIFIED", f"tests: no count in {os.path.basename(run)}/out.log", 7)
                elif n == 0:
                    self.reason("UNVERIFIED", f"{label} ran 0 tests", 7)
                else:
                    tests_ran.append((name, cmd))
                    self.green_logs.append(out)
            if not cmd or not self.from_source(cmd, sources, roles[name]):
                self.reason("UNVERIFIED", f"{label}: not the command of a --source line read at the base "
                                          f"({', '.join(sources) or 'no --source given'})", 7)
            self.outcome(label, code, 7)
            if cmd:
                executables |= self.script_paths(cmd)
            text = cmd if cmd else "(command line not recorded)"
            shown = f"exit {code}" if code is not None else "no exit code"
            self.cmd_lines.append(f"  {roles[name]:<9} {os.path.basename(run)}: {text}   {shown}   "
                                  f"{elapsed if elapsed is not None else '?'}s{extra}   {env}")
        gate_files = {os.path.normpath(g) for g in self.args.gate_file}
        for path in sorted(executables - gate_files):
            self.reason("UNVERIFIED", f"gate file not declared: {path} is run by a gate command but was not "
                                      "given to locked_files.py with --gate-file", 4)
        self.fast_path = False
        if not names:
            if early:
                self.cmd_lines = ["  commands skipped: an earlier step blocked"]
            elif self.tier_value == "S":
                self.fast_path = True
                self.cmd_lines = [f"  docs_fast_path: skipped lint and tests for {len(self.paths)} doc file(s)"]
            else:
                self.reason("UNVERIFIED", f"no test command is configured for mode {self.args.mode}", 7)
        elif not any(r == "test" for r in roles.values()) and self.tier_value != "S":
            self.reason("UNVERIFIED", f"no test command is configured for mode {self.args.mode}", 7)
        if self.tier_value == "L" and self.args.mode != "full":
            self.reason("UNVERIFIED", "mode scoped, but tier L needs a full gate", 7)
        self.scoped_line = None
        if self.args.mode == "scoped" and tests_ran:
            dep = self.newest_run("dependants")
            self_computing = [c for _, c in tests_ran if c and SELF_DEPENDANTS.search(c)]
            if dep:
                code, _, cmd = self.run_facts(dep)
                if set(script_ops(cmd)) & {"||", ";", "&", "|&"}:
                    self.reason("UNVERIFIED", "dependants command: a shell operator hides its exit code", 7)
                self.env_check("dependants command", dep)
                self.outcome("dependants command", code, 7)
                self.scoped_line = f"scoped tests: {tests_ran[0][1] or tests_ran[0][0]} · dependants from: " \
                                   f"{cmd or '(command line not recorded)'} exit {code}"
            elif self_computing:
                self.scoped_line = f"scoped tests: {self_computing[0]} · dependants from: the runner itself"
            else:
                self.reason("UNVERIFIED", "scoped mode: no record of how the dependant set was computed "
                                          f"({os.path.join(os.path.basename(self.g), 'dependants')} missing)", 7)

    def source_lines(self):
        """{'<file>:<line>' | 'standard': [token lists a command may begin with]}, each line read at --base."""
        out = {}
        for value in self.args.source:
            if value == "standard":
                out[value] = [list(r) for r in STANDARD_RUNNERS]
                continue
            m = re.fullmatch(r"(.+):(\d+)", value)
            if not m:
                raise BadInput(f"--source {value}: give <file>:<line> (the line on the base that holds the command) "
                               "or standard")
            proc = subprocess.run(["git", "show", f"{self.base}:{m.group(1)}"], capture_output=True)
            if proc.returncode:
                raise BadInput(f"--source {value}: {m.group(1)} is not a file on the base")
            lines = proc.stdout.decode("utf-8", "replace").splitlines()
            if not 1 <= int(m.group(2)) <= len(lines):
                raise BadInput(f"--source {value}: {m.group(1)} has {len(lines)} line(s) on the base")
            out[value] = command_candidates(m.group(1), lines[int(m.group(2)) - 1])
        return out

    def from_source(self, cmd, sources, role):
        """The command is a --source line's command, or the standard invocation of the script or target that line
        defines; arguments may follow (a scoped test selection), and a runner's verbose flag may be added."""
        argv = command_argv(cmd)
        for key, candidates in sources.items():
            if key == "standard" and role != "test":
                continue
            for cand in candidates:
                cand = command_argv(shlex.join(cand))
                if cand and len(argv) >= len(cand) and same_program(argv[0], cand[0]) and \
                        argv[1:len(cand)] == cand[1:] and \
                        len(script_ops(cmd)) <= len([w for w in cand if w in SHELL_OPS]):
                    return True
        return False

    def script_paths(self, cmd):
        """Repo files a command runs directly: the executable of each shell segment, and the Makefile of `make`."""
        found = set()
        try:
            argv = shlex.split(cmd)
        except ValueError:
            return found
        segments = [argv]
        if len(argv) >= 3 and os.path.basename(argv[0]) in ("sh", "bash", "zsh", "dash") and argv[1] in ("-c", "-ec", "-lc"):
            segments = [shlex.split(s) for s in re.split(r"&&|\|\||;|\|", argv[2]) if s.strip()]
        for seg in segments:
            seg = [s for s in seg if not re.match(r"^\w+=", s)] or seg
            if not seg:
                continue
            exe = seg[0]
            if os.path.basename(exe) in ("make", "gmake"):
                for mk in ("GNUmakefile", "makefile", "Makefile"):
                    if self.exists(mk):
                        found.add(mk)
                        break
            elif os.path.basename(exe) in ("sh", "bash", "python", "python3", "node", "ruby", "perl") and len(seg) > 1:
                cand = os.path.normpath(seg[1])
                if self.exists(cand):
                    found.add(cand)
            else:
                cand = os.path.normpath(exe)
                if "/" in exe and self.exists(cand):
                    found.add(cand)
        return found

    def exists(self, path, revs=None):
        return any(subprocess.run(["git", "cat-file", "-e", f"{rev}:{path}"], capture_output=True).returncode == 0
                   for rev in (revs or (self.base, self.head)))

    # ---- step 6: proof -------------------------------------------------------------------------
    def png_check(self, path):
        """(width, height, problem or None)."""
        data = read(path, binary=True)
        if len(data) < 8192:
            return 0, 0, f"{len(data)} bytes (under 8192)"
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return 0, 0, "not a PNG"
        pos, idat, ihdr = 8, b"", None
        while pos + 8 <= len(data):
            length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
            chunk = data[pos + 8:pos + 8 + length]
            if ctype == b"IHDR":
                ihdr = struct.unpack(">IIBBBBB", chunk)
            elif ctype == b"IDAT":
                idat += chunk
            elif ctype == b"IEND":
                break
            pos += 12 + length
        if not ihdr:
            return 0, 0, "no IHDR chunk"
        width, height, depth, color, _, _, interlace = ihdr
        if width < 100 or height < 100:
            return width, height, f"{width}×{height} (under 100×100)"
        if interlace:
            return width, height, "interlaced PNG: cannot check that it is not one colour"
        channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color)
        if channels is None:
            return width, height, "unknown PNG colour type"
        try:
            raw = zlib.decompress(idat)
        except zlib.error:
            return width, height, "corrupt image data"
        bpp = max(1, channels * depth // 8)
        stride = (width * channels * depth + 7) // 8
        prev, first, varied = bytearray(stride), None, False
        for row in range(height):
            start = row * (stride + 1)
            if start + stride + 1 > len(raw):
                return width, height, "truncated image data"
            kind, line = raw[start], bytearray(raw[start + 1:start + 1 + stride])
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                up, ul = prev[i], (prev[i - bpp] if i >= bpp else 0)
                if kind == 1:
                    line[i] = (line[i] + left) & 255
                elif kind == 2:
                    line[i] = (line[i] + up) & 255
                elif kind == 3:
                    line[i] = (line[i] + (left + up) // 2) & 255
                elif kind == 4:
                    p = left + up - ul
                    pa, pb, pc = abs(p - left), abs(p - up), abs(p - ul)
                    line[i] = (line[i] + (left if pa <= pb and pa <= pc else up if pb <= pc else ul)) & 255
            if first is None:
                first = bytes(line[:bpp]) if depth >= 8 else None
            if not varied:
                if depth >= 8:
                    varied = any(bytes(line[i:i + bpp]) != first for i in range(0, stride - bpp + 1, bpp))
                else:
                    varied = len(set(line)) > 1 or (row and bytes(line) != bytes(prev))
            prev = line
            if varied:
                break
        if not varied:
            return width, height, "blank: a single colour"
        return width, height, None

    def device_problems(self, ids):
        """Each device id against the base's .adb-allowlist and .adb-denylist (adb serial, emulator, simulator)."""
        allow = git("show", f"{self.base}:.adb-allowlist", check=False).split()
        deny = git("show", f"{self.base}:.adb-denylist", check=False).split()
        problems = []
        for serial in ids:
            if serial in deny:
                problems.append(f"device {serial} is in .adb-denylist")
            elif not allow:
                problems.append(f"device {serial}: the base has no .adb-allowlist (needs_human: name an allowed "
                                "device)")
            elif serial not in allow:
                problems.append(f"device {serial} is not in .adb-allowlist")
        return problems

    def maestro_devices(self, text, where, step):
        """The device ids of the maestro calls in `text`; a call without --device, or one to Maestro Cloud, blocks."""
        ids = []
        for args in maestro_calls(text):
            what, found = maestro_call(args)
            if what == "cloud":
                self.reason("BLOCKED", f"maestro: {found[0]} sends data out ({where})", step)
                continue
            elif what == "nodevice":
                self.reason("BLOCKED", f"device: maestro without --device ({where})", step)
            ids += found
        return ids

    def device_check(self):
        """Every run directory's command line and ORACLE.json's commands: adb -s and maestro --device, allowed."""
        texts = []
        for path in sorted(glob.glob(os.path.join(glob.escape(self.g), "*", "cmdline"))):
            texts.append((os.path.basename(os.path.dirname(path)), self.run_facts(os.path.dirname(path))[2] or ""))
        spec = os.path.join(self.g, "ORACLE.json")
        try:
            data = json.loads(read(spec)) if os.path.isfile(spec) else {}
        except ValueError:
            data = {}
        if isinstance(data, dict):
            for t in data.get("tests") if isinstance(data.get("tests"), list) else []:
                if isinstance(t, dict) and isinstance(t.get("cmd"), str):
                    texts.append(("ORACLE.json", t["cmd"]))
            if isinstance(data.get("setup"), str):
                texts.append(("ORACLE.json", data["setup"]))
        for where, text in texts:
            serials, adb_problems = adb_calls(text)
            for problem in adb_problems:
                self.reason("BLOCKED", f"device: {problem} ({where})", 7)
            for problem in self.device_problems(sorted(set(serials + self.maestro_devices(text, where, 7)))):
                self.reason("BLOCKED", f"device: {problem} ({where})", 7)

    def proof(self):
        images = sorted(glob.glob(os.path.join(glob.escape(self.ev), "proof", "*.png")))
        problems, shown = [], []
        for path in images:
            self.source(path)
            w, h, problem = self.png_check(path)
            if not self.fresh(path):
                problem = "captured before this gate (move earlier images out of proof/)"
            name = os.path.relpath(path, self.ev)
            shown.append(f"{name} (sha256 {sha256_file(path)}, {w}×{h}, {os.path.getsize(path)} bytes)")
            if problem:
                problems.append(f"{name}: {problem}")
        proof_txt = os.path.join(self.g, "proof.txt")
        devices = []
        if os.path.isfile(proof_txt):
            self.source(proof_txt)
            text = read(proof_txt)
            serials, adb_problems = adb_calls(text)
            for problem in adb_problems:
                self.reason("BLOCKED", f"device: {problem} (proof.txt)", 6)
            devices = sorted(set(serials) | set(self.maestro_devices(text, "proof.txt", 6)))
            problems += self.device_problems(devices)
        needed = "UI" in self.active or not (self.args.proof_not_needed or self.tier_value == "S")
        if self.args.proof_not_needed and "UI" in self.active:
            problems.append("--proof-not-needed, but the UI area is active")
        if images:
            self.proof_line = "proof: " + " · ".join(shown) + (f" · devices: {', '.join(devices)}" if devices else "")
        elif self.tier_value == "S" and "UI" not in self.active:
            self.proof_line = "proof: not needed — docs only (tier S)"
        elif self.args.proof_not_needed and "UI" not in self.active:
            self.proof_line = f"proof: not needed — {self.args.proof_not_needed} (declared)"
        else:
            self.proof_line = "proof: missing"
        if (needed and not images) or problems:
            detail = "; ".join(problems) if problems else "no image in proof/"
            self.reason("BLOCKED", f"proof required ({detail})", 6)
        self.ui_line = self.ui_measures() if "UI" in self.active else None

    def ui_measures(self):
        """ui.md §3: one log per required measure, `$EV/ui-measure-<item>[-<screen>].log`, written like area evidence;
        `$EV/ui-measure-unavailable.log` stands for every measure that cannot be taken here."""
        state = {}
        unavailable = os.path.join(self.ev, "ui-measure-unavailable.log")
        for item in UI_MEASURES:
            logs = [p for p in sorted(glob.glob(os.path.join(glob.escape(self.ev), f"ui-measure-{item}*.log")))
                    if re.fullmatch(re.escape(f"ui-measure-{item}") + r"(?:-[\w.\-]+)?\.log", os.path.basename(p))
                    and not p.endswith("-unavailable.log")]
            if logs:
                problems = [f"{os.path.basename(p)} {why}" for p in logs for why in [self.log_problem(p, "ui")] if why]
                for problem in problems:
                    self.reason("UNVERIFIED", f"ui: measure log {problem}", 6)
                state[item] = "unverified" if problems else "ok"
            elif os.path.isfile(unavailable) and self.fresh(unavailable):
                state[item] = "unavailable"
            else:
                state[item] = "missing"
                self.reason("BLOCKED", f"ui: measure missing for {item} (ui-measure-{item}.log)", 6)
        waiting = [i for i in UI_MEASURES if state[i] == "unavailable"]
        if waiting:
            self.source(unavailable)
            self.reason("WAIT_AREA", f"ui: measures unavailable here ({', '.join(waiting)})", 6)
        return "ui measures: " + " ".join(f"{i}={state[i]}" for i in UI_MEASURES)

    def log_problem(self, path, label):
        """Why an evidence log written through `run_logged.py run` does not count (None when it does): no exit line,
        a non-zero exit, no clean environment, or older than this gate. A credential-like passed name is checked."""
        self.source(path)
        text = read(path)
        codes = EXIT_LINE.findall(text)
        env = ENV_LINE.search(text)
        if env and env.group(1) == "clean":
            self.credential_check(f"{label} {os.path.basename(path)}",
                                  [n for n in (env.group(2) or "").split(",") if n and n != "none"])
        if not codes:
            return "holds no `run_logged: … exit=` line"
        if not env or env.group(1) != "clean":
            return "did not run with a clean environment"
        if not self.fresh(path):
            return "was written before this gate"
        if int(codes[-1][1]):
            return f"exit {codes[-1][1]}"
        return None

    # ---- step 8: oracle ------------------------------------------------------------------------
    def oracle(self):
        out_lines = []
        spec = os.path.join(self.g, "ORACLE.json")
        before_ok = not self.blocked_before(8)
        visual = []
        for value in self.args.visual_pair:
            before, _, after = value.partition("=")
            if not after:
                raise BadInput(f"--visual-pair {value}: give BEFORE.png=AFTER.png")
            pair = []
            for img in (before, after):
                path = img if os.path.isabs(img) else os.path.join(self.ev, img)
                if not os.path.isfile(path):
                    side = "before" if img == before else "after"
                    self.reason("UNVERIFIED", f"oracle: visual {side}-capture missing ({img})", 8)
                    pair.append(None)
                    continue
                self.source(path)
                problem = self.png_check(path)[2]
                if problem:
                    self.reason("BLOCKED", f"oracle: visual capture invalid ({img}: {problem})", 8)
                pair.append(sha256_file(path))
            if pair[0] and pair[0] == pair[1]:
                self.reason("BLOCKED", f"oracle: visual change not observable ({before} and {after} are identical)", 8)
            visual.append(f"oracle: visual {before} sha256 {pair[0] or 'missing'} → {after} sha256 {pair[1] or 'missing'}")
        if visual and self.red_green_tests():
            self.reason("BLOCKED", "oracle: --visual-pair stands in only for visual ACs; the oracle must run the "
                                   "plan's red→green test(s) " + ", ".join(t["name"] for t in self.red_green_tests()), 8)
        if visual:
            # $G/visual.txt: one line per AC, `AC-<n>: <measurement> before <value> after <value>`
            measured = {}
            path = os.path.join(self.g, "visual.txt")
            for m in re.finditer(r"^AC-(\d+):\s*\S.*?\s+before\s+(\S.*?)\s+after\s+(\S.*?)\s*$",
                                 read(path) if os.path.isfile(path) else "", re.M):
                measured.setdefault(int(m.group(1)), []).append(m.group(2) != m.group(3))
            for n in self.acs:
                if n not in measured:
                    self.reason("UNVERIFIED", f"oracle: visual measurement missing for AC-{n} ($G/visual.txt)", 8)
                elif not all(measured[n]):
                    self.reason("BLOCKED", f"oracle: visual change not observable for AC-{n}", 8)
        run = self.newest_run("oracle")
        self.proven = False
        if os.path.isfile(spec):
            self.source(spec)
            self.spec_check(spec)
        elif self.kind == "behaviour" and not visual and not self.fast_path and before_ok and \
                os.path.isfile(os.path.join(HERE, "check_plan.py")):
            self.fresh_spec(os.path.join(HERE, "check_plan.py"))       # say why there is no ORACLE.json
        if run:
            code, _, cmd = self.run_facts(run)
            self.env_check("oracle", run)
            problem = self.oracle_call_problem(cmd)
            if problem:
                self.reason("UNVERIFIED", f"oracle: {os.path.basename(run)} is not `oracle.py <base> --spec "
                                          f"$G/ORACLE.json --compile-red <oracle_compile_red>`: {problem}", 8)
            for earlier in self.earlier_runs("oracle", (2, 3)):
                self.reason("BLOCKED", f"oracle: {earlier} did not prove the tests, and the oracle's runs are never "
                                       "retried (gate.md step 7)", 8)
            text = read(os.path.join(run, "out.log")) if os.path.isfile(os.path.join(run, "out.log")) else ""
            out_lines = [l for l in text.splitlines() if not l.startswith("  … ")]
            out_lines.append(f"exit {code}")
            results = [l for l in text.splitlines() if re.match(r"^(oracle:|BLOCKED: oracle|UNVERIFIED: oracle|warning: oracle)", l)]
            proven = re.search(r"^oracle: red_green=proven \((\d+) test", text, re.M)
            if problem:
                self.oracle_line = "oracle: not counted — not this skill's oracle run"
            elif code == 0 and proven:
                self.proven = True
                self.oracle_line = f"oracle: red_green=proven ({proven.group(1)} tests)"
            elif code == 0 and re.search(r"^warning: oracle: compile_red; behavioral_red_unproven", text, re.M):
                self.oracle_line = "oracle: compile_red; behavioral_red_unproven"
            elif code == 0 and re.search(r"^oracle: skipped \(", text, re.M):
                self.oracle_line = re.findall(r"^(oracle: skipped \(.*\))", text, re.M)[-1]
            elif code in (2, 3):
                cls = "BLOCKED" if code == 2 else "UNVERIFIED"
                lines = [l for l in results if l.startswith(cls)]
                for line in lines or [f"{cls}: oracle: exit {code}"]:
                    self.reason(cls, line.split(": ", 1)[1], 8)
                self.oracle_line = f"oracle: {cls} (exit {code})"
            else:
                self.reason("UNVERIFIED", "oracle did not run" + (f" (exit {code})" if code is not None else
                                                                  " (no exit code: call `wait` again)"), 8)
                self.oracle_line = "oracle: did not run"
            if not os.path.isfile(spec):
                self.reason("UNVERIFIED", "oracle: ORACLE.json is missing from the gate directory", 8)
        elif visual and self.kind == "behaviour":
            self.oracle_line = f"oracle: visual red_green ({len(visual)} pair(s))"
            self.proven = not any(s == 8 for _, _, s in self.reasons)
        elif self.kind in ("refactor", "config"):
            self.oracle_line = "oracle: skipped (no behaviour change claimed)"
        elif self.fast_path:
            self.oracle_line = "oracle: skipped (docs fast path)"
        elif not before_ok:
            self.oracle_line = "oracle: not run — an earlier step blocked"
        else:
            self.reason("UNVERIFIED", "oracle did not run", 8)
            self.oracle_line = "oracle: did not run"
        out_lines += visual
        # characterization pins and runs
        for path, sha in sorted(self.pins.items()):
            pinned = git("rev-parse", "--verify", "--quiet", f"{sha}:{path}", check=False).strip()
            now = git("rev-parse", "--verify", "--quiet", f"HEAD:{path}", check=False).strip()
            out_lines.append(f"guard_pinned {path} at {sha}: blob {pinned or 'missing'}, HEAD blob {now or 'missing'}")
            if not pinned or pinned != now:
                self.reason("BLOCKED", f"oracle: characterization test changed after it was proven {path}", 8)
        green = {}                      # char-<n> | char-<n>-head -> out.log of a run that exited 0 with tests
        for run in self.runs_named("char-"):
            code, _, cmd = self.run_facts(run)
            name = os.path.basename(run)
            self.env_check(f"characterization run {name}", run)
            log = os.path.join(run, "out.log")
            text = read(log) if os.path.isfile(log) else ""
            count = self.count_tests(text)
            out_lines.append(f"{name}: {cmd or '(command line not recorded)'} exit {code} tests {count}")
            # the test runner of a --source line or of a plan entry, with its own selection, and no shell operator
            runners = [runner_prefix(command_argv(str(t.get("cmd") or ""))) for t in self.plan_tests()]
            runners += [runner_prefix(command_argv(shlex.join(c))) for k, cands in self.cmd_sources.items()
                        for c in cands]
            argv = command_argv(cmd or "")
            if script_ops(cmd or "") or not any(r and len(argv) >= len(r) and same_program(argv[0], r[0]) and
                                                argv[1:len(r)] == r[1:] for r in runners):
                self.reason("UNVERIFIED", f"oracle: {name} does not run the test runner of a --source line or of the plan",
                            8)
                continue
            if code != 0:
                tree = "HEAD" if re.sub(r"-r\d+$", "", name).endswith("-head") else "the base"
                self.reason("BLOCKED", f"oracle: characterization test is not green on {tree} ({name}, exit {code})", 8)
            elif not count:
                self.reason("UNVERIFIED", f"oracle: characterization run {name} reports no test run", 8)
            else:
                green[re.sub(r"-r\d+$", "", name)] = text
        for path in sorted(self.pins):
            names = self.guard_names(path)
            if not any(k + "-head" in green and all(any(n in green[x] for n in names) for x in (k, k + "-head"))
                       for k in green if not k.endswith("-head")):
                self.reason("UNVERIFIED", f"oracle: no green char-<n> (base) and char-<n>-head run pair names the "
                                          f"pinned guard {path}", 8)
        if not self.fast_path:
            # every kind: an existing_unchanged or guard test shows it ran by its name, not by the suite count alone
            rg = self.red_green_tests()
            unchanged = {t["name"]: "existing_unchanged" if t.get("existing_unchanged") else "guard"
                         for t in self.plan_tests() if t.get("name") and t not in rg and not t.get("visual")}
            if self.kind in ("refactor", "config") and not self.pins and not unchanged:
                self.reason("UNVERIFIED", f"oracle: kind {self.kind}, but no pinned characterization test and no "
                                          "existing_unchanged test shows the code covered", 8)
            logs = self.green_logs + [t for k, t in green.items() if k.endswith("-head")]
            for name, what in unchanged.items():
                words = {name, re.split(r"::|[.#/]", name)[-1]}
                if not any(re.search(r"(?<![\w])" + re.escape(w) + r"(?![\w])", log) for w in words for log in logs):
                    self.reason("UNVERIFIED", f"oracle: {what} test {name} is named in no green test log", 8)
        self.test_first()
        visual_txt = os.path.join(self.g, "visual.txt")
        if os.path.isfile(visual_txt):
            self.source(visual_txt)
            out_lines += read(visual_txt).splitlines()
        self.oracle_text = "\n".join(out_lines) + ("\n" if out_lines else "")     # written by main, after every check

    def plan_tests(self):
        return [t for t in (self.plan.get("red_green_tests") or []) if isinstance(t, dict)]

    def red_green_tests(self):
        """The plan's red→green entries: not a guard, not existing_unchanged, not visual (as check_plan.py does)."""
        return [t for t in self.plan_tests() if t.get("name") and not t.get("existing_unchanged")
                and not t.get("visual") and " ".join(str(t.get("red_condition", "")).split()).lower().rstrip(".")
                != "no behaviour change"]

    def guard_names(self, path):
        """What a runner prints for a guard test file: the plan's names for it, else its path, module or stem."""
        names = [t["name"] for t in self.plan_tests() if t.get("test_path") == path and t.get("name")]
        stem = os.path.splitext(path)[0]
        return names or [path, stem.replace("/", "."), os.path.basename(stem)]

    def test_first(self):
        """J19: each red→green test was seen red in this wave (`red_seen:` + a non-empty $EV/red-<test>.log), and a
        `red_signal_amended:` line came before this wave's first `gate:` line and quotes a line of that log."""
        if self.kind != "behaviour" or self.fast_path:
            return
        for test in self.red_green_tests():
            name = test["name"]
            log = os.path.join(self.ev, "red-" + re.sub(r"[^A-Za-z0-9._-]", "_", name) + ".log")
            text = read(log) if os.path.isfile(log) else ""
            if os.path.isfile(log):
                self.source(log)
            if not text.strip():
                self.reason("BLOCKED", f"oracle: {os.path.basename(log)} is missing or empty (station 3: see the "
                                       "test red)", 8)
            if name not in self.red_seen:
                self.reason("BLOCKED", f"oracle: no red_seen: line for {name} in this wave", 8)
            else:
                sha, code = self.red_seen[name]
                commit = git("rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}", check=False).strip()
                inside = commit and all(subprocess.run(["git", "merge-base", "--is-ancestor", a, b]).returncode == 0
                                        for a, b in ((self.base, commit), (commit, self.head)))
                if not inside:
                    self.reason("BLOCKED", f"oracle: red_seen: {name} at {sha}, which is not a commit between the "
                                           "base and HEAD", 8)
                elif code == 0:
                    self.reason("BLOCKED", f"oracle: red_seen: {name} exit 0 — the test was not seen red", 8)
            if name in self.amended:
                observed, before_gate = self.amended[name]
                if not before_gate:
                    self.reason("BLOCKED", f"oracle: red_signal_amended for {name} was written after this wave's "
                                           "first gate: line", 8)
                if not observed or not any(observed in line for line in text.splitlines()):
                    self.reason("BLOCKED", f"oracle: red_signal_amended for {name} quotes no line of "
                                           f"{os.path.basename(log)}", 8)

    def fresh_spec(self, tool):
        """Run check_plan.py oracle-spec on the plan; its refusal (exit 2) becomes a BLOCKED reason with its message."""
        fresh = subprocess.run([sys.executable, "-B", tool, "oracle-spec", self.args.plan, "--journal",
                                self.args.journal], capture_output=True, text=True)
        if fresh.returncode == 2:
            message = (fresh.stderr.strip().splitlines() or ["exit 2"])[-1]
            message = re.sub(r"^check_plan\.py oracle-spec:\s*", "", message)
            self.reason("BLOCKED", f"oracle spec refused — {message}", 8)
        return fresh

    def spec_check(self, spec):
        try:
            saved = json.loads(read(spec))
        except ValueError:
            self.reason("UNVERIFIED", "oracle: ORACLE.json does not parse", 8)
            return
        shape = spec_shape(saved)
        if shape:
            self.reason("UNVERIFIED", f"oracle: ORACLE.json is not the object oracle-spec writes ({shape})", 8)
            return
        self.spec_line = (f"oracle spec: ORACLE.json sha256 {sha256_file(spec)} · unchanged_guards: "
                          f"{len(saved.get('unchanged_guards') or [])} · production_paths: "
                          f"{len(saved.get('production_paths') or [])} · red_signal_amended: "
                          f"{', '.join(sorted(self.amended)) or 'none'}")
        tool = os.path.join(HERE, "check_plan.py")
        if not os.path.isfile(tool):
            self.reason("UNVERIFIED", "oracle: check_plan.py is missing, ORACLE.json cannot be checked against the plan", 8)
            return
        fresh = self.fresh_spec(tool)
        if fresh.returncode == 2:
            return
        try:
            want = json.loads(fresh.stdout)
        except ValueError:
            self.reason("UNVERIFIED", f"oracle: check_plan.py oracle-spec failed (exit {fresh.returncode})", 8)
            return
        for key in ("tests", "unchanged_guards", "production_paths"):
            if (saved.get(key) or []) != (want.get(key) or []):
                self.reason("BLOCKED", f"oracle: ORACLE.json `{key}` differs from check_plan.py oracle-spec", 8)

    def same_commit(self, rev, want):
        return git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", check=False).strip() == want

    def oracle_call_problem(self, cmd, ac=None):
        """Why a run's command is not this skill's `oracle.py` (ac None) or `oracle.py mutate --ac <ac>` exactly as
        gate.md step 8 gives it: the gate's base and ORACLE.json, HEAD, the configured --compile-red, the $EV patch."""
        argv = command_argv(cmd or "")
        tool = next((i for i, a in enumerate(argv) if os.path.basename(a) == "oracle.py"), None)
        if tool is None or os.path.realpath(argv[tool]) != os.path.join(os.path.realpath(HERE), "oracle.py"):
            return "it does not run this skill's oracle.py"
        rest = argv[tool + 1:]
        if ac:
            if rest[:1] != ["mutate"]:
                return "it is not `oracle.py mutate`"
            rest = rest[1:]
        parsed = tool_args(rest, {"--spec", "--head", "--pass-env"} | ({"--base", "--ac", "--patch"} if ac else
                                                                         {"--compile-red"}),
                           {"--allow-credential-env"})
        if parsed is None:
            return "an option it does not know, or a missing value"
        pos, opts = parsed
        if any(len(v) > 1 for k, v in opts.items() if k != "--pass-env"):
            return "an option given twice"
        base = opts.get("--base", [None])[0] if ac else (pos[0] if len(pos) == 1 else None)
        if (pos if ac else pos[1:]) or not base or not self.same_commit(base, self.base):
            return f"its base is not {self.base[:12]}, or it has extra words"
        if os.path.realpath(opts.get("--spec", [""])[0] or "/nonexistent") != \
                os.path.realpath(os.path.join(self.g, "ORACLE.json")):
            return "its --spec is not $G/ORACLE.json"
        if "--head" in opts and not self.same_commit(opts["--head"][0], self.head):
            return "its --head is not HEAD"
        if ac:
            if opts.get("--ac") != [ac]:
                return f"its --ac is not {ac}"
            patch = os.path.join(self.ev, f"mutation-{ac}.diff")
            if os.path.realpath(opts.get("--patch", [""])[0] or "/nonexistent") != os.path.realpath(patch):
                return f"its --patch is not $EV/mutation-{ac}.diff"
        else:
            want = self.config_list("oracle_compile_red") or ["warn"]
            if len(want) != 1 or want[0] not in ("warn", "block"):
                raise BadInput(f".aas/config: oracle_compile_red must be warn or block, not {', '.join(want)}")
            if opts.get("--compile-red", ["warn"])[0] != want[0]:
                return f"its --compile-red is not {want[0]} (oracle_compile_red of .aas/config)"
        return None

    def mutation(self):
        """J9: `oracle.py mutate` runs in <G>/mutation-AC-<n>, on the patch $EV/mutation-AC-<n>.diff. Tier L (P0
        included): every AC with a red→green entry in the plan; tier M of kind behaviour: at least one."""
        ac_tests = {}
        for t in self.red_green_tests():
            ac = re.fullmatch(r"\s*AC-(\d+)\s*", str(t.get("ac_ref", "")))
            if ac:
                ac_tests.setdefault(f"AC-{ac.group(1)}", []).append(t["name"])
        every = self.tier_value == "L" or self.priority == "P0"
        if not (every or (self.tier_value == "M" and self.kind == "behaviour")) or not ac_tests:
            self.mutation_line = "mutation: not required" + ("" if ac_tests else " (no AC has a red→green entry)")
            return
        if not self.proven:
            self.mutation_line = "mutation: not run — the oracle is not proven"
            self.reason("UNVERIFIED", f"oracle: tier {self.tier_value} needs a mutation check, which runs only after "
                                      f"red_green=proven ({self.oracle_line})", 8)
            return
        killed, ran = [], 0
        for ac in sorted(ac_tests, key=lambda a: int(a[3:])):
            run = self.newest_run(f"mutation-{ac}")
            if not run:
                if every:
                    self.reason("BLOCKED", f"oracle: mutation check missing for {ac}", 8)
                continue
            ran += 1
            code, _, cmd = self.run_facts(run)
            self.env_check(f"mutation run {os.path.basename(run)}", run)
            for earlier in self.earlier_runs(f"mutation-{ac}", (1,)):
                self.reason("BLOCKED", f"oracle: mutation survived in {earlier}; a rerun does not wipe it", 8)
            patch = os.path.join(self.ev, f"mutation-{ac}.diff")
            problem = self.oracle_call_problem(cmd, ac) or (None if os.path.isfile(patch) else f"no {patch}")
            if problem:
                self.reason("UNVERIFIED", f"oracle: {os.path.basename(run)} is not `oracle.py mutate --base <base> "
                                          f"--spec $G/ORACLE.json --ac {ac} --patch $EV/mutation-{ac}.diff`: "
                                          f"{problem}", 8)
                continue
            self.source(patch)
            out = read(os.path.join(run, "out.log")) if os.path.isfile(os.path.join(run, "out.log")) else ""
            by = re.findall(r"^mutation: " + re.escape(ac) + r" killed by (.+?)\s*$", out, re.M)
            if code == 0 and by and by[-1] in ac_tests[ac]:
                killed.append(ac)
            elif code == 1:
                self.reason("BLOCKED", f"oracle: mutation survived — the test for {ac} still passes", 8)
            else:
                self.reason("UNVERIFIED", f"oracle: mutation run for {ac} inconclusive (exit {code}"
                                          f"{'' if code != 0 else ', no `killed by` line naming its test'})", 8)
        if not every and not ran:
            self.reason("BLOCKED", "oracle: mutation check missing (tier M, kind behaviour: at least one AC)", 8)
        self.mutation_line = f"mutation: {len(killed)} of {len(ac_tests) if every else ran or 1} AC(s) killed" + \
            (f" ({', '.join(killed)})" if killed else "")

    # ---- step 10: area evidence -------------------------------------------------------------------
    def area_evidence(self):
        parts, dep, indicative = [], "not applicable", []
        for area in self.active:
            if area in NO_RUN:
                continue
            logs = sorted(glob.glob(os.path.join(glob.escape(self.ev), f"prod-{area}-[0-9]*.log")))
            unavailable = os.path.join(self.ev, f"prod-{area}-unavailable.log")
            if logs:
                for log in logs:
                    name = os.path.basename(log)
                    problem = self.log_problem(log, "prod")
                    codes = EXIT_LINE.findall(read(log))
                    code = int(codes[-1][1]) if codes else None
                    parts.append(f"{name} sha256 {sha256_file(log)} exit {code if code is not None else '?'}")
                    if area == "DEP" and code and problem == f"exit {code}":
                        dep = f"{name} exit {code}"
                        if self.args.dep_advisories is None:
                            self.reason("UNVERIFIED", f"dep: the audit exited {code}: give --dep-advisories", 10)
                        else:
                            dep += f" · {self.args.dep_advisories} high/critical in added or upgraded packages (declared)"
                            if self.args.dep_advisories:
                                self.reason("BLOCKED", f"dep: {self.args.dep_advisories} high/critical advisory(ies)", 10)
                        continue
                    if problem and problem.startswith("exit "):
                        self.reason("BLOCKED", f"prod: evidence run failed for {area} ({name} {problem})", 10)
                    elif problem:
                        self.reason("UNVERIFIED", f"prod: {name} {problem}", 10)
                    if area == "DEP":
                        dep = f"{name} exit {code if code is not None else '?'}"
                    if area == "PERF":
                        text = read(log)
                        if not (all(p.search(text) for p in PERF_NUMBERS) or re.search(r"\bcount=\S", text)) or \
                                not re.search(r"\b(?:data_size|concurrency)=\S", text):
                            self.reason("UNVERIFIED", f"prod: {name} lacks p50=, p95=, p99= (or count=) and "
                                                      "data_size= or concurrency= (production.md §2, PERF)", 10)
                        if re.search(r"\bindicative\b", text, re.I):
                            indicative.append(name)
            elif os.path.isfile(unavailable) and self.fresh(unavailable):
                self.source(unavailable)
                parts.append(f"prod-{area}-unavailable.log sha256 {sha256_file(unavailable)} (awaiting a human)")
                self.reason("WAIT_AREA", f"prod: evidence unavailable for {area}", 10)
                if area == "DEP":
                    dep = "unavailable (no audit tool) — awaiting a human"
            else:
                parts.append(f"missing for {area}")
                self.reason("BLOCKED", f"prod: evidence missing for {area}", 10)
                if area == "DEP":
                    dep = "missing"
        self.dep_line = f"dep audit: {dep}"
        self.area_line = "area evidence: " + (" · ".join(parts) if parts else "none required")
        self.perf_line = f"PERF: indicative ({', '.join(indicative)})" if indicative else None

    # ---- the receipt -----------------------------------------------------------------------------
    def result(self):
        hard = [r for r in self.reasons if r[0] in ("BLOCKED", "UNVERIFIED")]
        wait_lock = [r for r in self.reasons if r[0] == "WAIT_LOCK"]
        wait_area = [r for r in self.reasons if r[0] == "WAIT_AREA"]
        if any(r[0] == "BLOCKED" for r in hard) or (hard and (wait_lock or wait_area)):
            result = "BLOCKED"
        elif hard:
            result = "UNVERIFIED"
        elif wait_lock or wait_area:
            result = "BLOCKED"
        else:
            result = "CLEAR"
        only = None
        if not hard and (wait_lock or wait_area):
            which = "lock and area evidence are the only blocking reasons" if wait_lock and wait_area else \
                "lock is the only blocking reason" if wait_lock else "area evidence is the only blocking reason"
            only = f"{which}; commands, proof and oracle passed"
        return result, only

    def build(self):
        a = self.args
        result, only = self.result()
        areas = ", ".join(self.active) or "none"
        recomputed = "same" if not self.undeclared else "+ " + ", ".join(self.undeclared)
        lines = [
            f"GATE {result} — mode {a.mode}",
            f"base: {self.base}    head: {self.head}    ({self.tree_note})",
            f"diff: {self.fingerprint} ({self.npaths} paths)    tier: {self.tier_value}    kind: {self.kind}",
            f"tier reasons: {'; '.join(self.tier_why)}",
        ]
        if getattr(self, "trial", None):
            lines.append(f"trial merge of: {self.trial} onto {self.base}")
        lines.append(f"commands (text from {', '.join(a.source)} at {self.base[:12]}):" if a.source else
                     "commands (no --source given):")
        lines += self.cmd_lines + getattr(self, "retried", [])
        if self.scoped_line:
            lines.append(self.scoped_line)
        lines += [
            "scope: every file in scope" if not self.outside else
            f"scope: {len(self.outside)} file(s) outside the scope ({', '.join(self.outside[:5])})",
            f"risk areas: {areas} — recomputed from the diff: {recomputed}",
        ]
        if self.triggers:
            lines.append("area triggers: " + " · ".join(f"{k.lower()} {v}" for k, v in self.triggers.items()))
        lines += [self.static_line] + getattr(self, "sec_lines", []) + [self.scanner_line, self.locked_line]
        if a.gate_file:
            lines.append(f"gate files (declared): {', '.join(a.gate_file)}")
        lines += [self.store_line, self.dep_line, self.area_line] + ([self.perf_line] if self.perf_line else []) + [
                  f"coverage: {a.coverage} (declared)" if a.coverage else "coverage: not measured",
                  self.proof_line] + ([self.ui_line] if self.ui_line else []) + [self.oracle_line,
                  getattr(self, "spec_line", "oracle spec: no ORACLE.json"),
                  self.mutation_line, f"evidence: {self.g}"]
        if only:
            lines.append(only)
        if result != "CLEAR":
            lines.append("reasons (when not CLEAR):")
            for cls, text, _ in self.reasons:
                prefix = "BLOCKED" if cls.startswith("WAIT") else cls
                lines.append(f"  - {prefix}: {text}")
        return result, "\n".join(lines) + "\n"


def main(argv):
    parser = argparse.ArgumentParser(prog="gate_receipt.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("gate_dir", metavar="G")
    parser.add_argument("--base", required=True)
    parser.add_argument("--journal", required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--ev")
    parser.add_argument("--repo")
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--role", action="append", default=[])
    parser.add_argument("--gate-file", action="append", default=[])
    parser.add_argument("--scope-add", action="append", default=[])
    parser.add_argument("--dep-advisories", type=int)
    parser.add_argument("--proof-not-needed")
    parser.add_argument("--visual-pair", action="append", default=[])
    parser.add_argument("--coverage")
    parser.add_argument("--trial-merge-of")
    parser.add_argument("--sec001-confirmed", action="append", default=[])
    parser.add_argument("--sec002-confirmed", action="append", default=[])
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 2
    if args.repo:
        for key in ("gate_dir", "journal", "plan", "ev"):
            if getattr(args, key):
                setattr(args, key, os.path.abspath(getattr(args, key)))
        try:
            os.chdir(args.repo)
        except OSError as err:
            print(f"gate_receipt: --repo {args.repo}: {err.strerror}", file=sys.stderr)
            return 2
    # a run that writes no receipt leaves none behind that would still match its receipt.json
    for name in ("receipt.txt", "receipt.json", "oracle.txt"):
        try:
            os.remove(os.path.join(args.gate_dir, name))
        except OSError:
            pass
    gate = Gate(args)
    try:
        gate.load()
        gate.git_facts()
        gate.selfcheck()
        gate.scope_check()
        gate.areas()
        gate.locked_check()
        gate.tier()
        gate.root_scope_check()
        gate.static()
        gate.scanners()
        gate.store()
        gate.commands()
        gate.device_check()
        gate.proof()
        gate.oracle()
        gate.mutation()
        gate.area_evidence()
        result, receipt = gate.build()
    except (BadInput, OSError) as err:
        print(f"gate_receipt: {err}", file=sys.stderr)
        return 2
    except Exception as err:          # a crash writes no receipt: exit 2, never the 1 of a written receipt
        print(f"gate_receipt: internal error, no receipt written: {type(err).__name__}: {err}", file=sys.stderr)
        return 2
    with open(os.path.join(gate.g, "oracle.txt"), "w", encoding="utf-8") as handle:
        handle.write(gate.oracle_text)
    gate.source(os.path.join(gate.g, "oracle.txt"))
    path = os.path.join(gate.g, "receipt.txt")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(receipt)
    declared = {k: v for k, v in vars(args).items()
                if k not in ("gate_dir", "base", "journal", "plan", "ev", "repo") and v not in (None, [], "")}
    with open(os.path.join(gate.g, "receipt.json"), "w", encoding="utf-8") as handle:
        json.dump({"receipt_sha256": sha256_file(path), "sources": dict(sorted(gate.sources.items())),
                   "declared": declared, "written": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                  handle, indent=1)
        handle.write("\n")
    sys.stdout.write(receipt)
    return 0 if result == "CLEAR" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
