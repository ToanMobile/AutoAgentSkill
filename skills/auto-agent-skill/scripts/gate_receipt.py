#!/usr/bin/env python3
r"""Gate step 10: write the receipt from the files of the gate run and from git.

Usage:
  gate_receipt.py <G> --base SHA --journal FILE --plan FILE --mode scoped|full
                  [--ev DIR] [--repo DIR] [--source FILE:LINE|standard]... [--role DIR=ROLE]...
                  [--gate-file PATH]... [--scope-add PATH]...
                  [--proof-not-needed WHY] [--visual-pair BEFORE=AFTER]... [--coverage TEXT]
                  [--junit cmd-<n>=PATH]... [--trial-merge-of SHA] [--sec001-confirmed PATH:LINE=N<k>]...
                  [--sec002-confirmed PATH:LINE=N<k>]... [--data002-set-aside PATH:LINE=N<k>]...
                  [--guard001-set-aside PATH:LINE=N<k>]...
                  [--runs <G>] [--runs-register $RUNS]
                  [--ci-run $EV/ci-run-<id>.json]...

Run it from the root of the checkout under gate, with the tree committed, or
pass that checkout as --repo DIR (relative <G>, --journal, --plan and --ev are
then still read from the current directory; --gate-file paths from DIR). <G>
is the gate directory `$EV/gate-<short head>`; --ev defaults to its parent. A
plan whose json block does not parse is exit 2 naming its line and column.
It writes `<G>/receipt.txt`, `<G>/receipt.json` and `<G>/oracle.txt`, and
prints the receipt. "This gate" below means written after <G>/static.txt.
Every source that waits for a human (a scanner or SAST tool, a UI measure, an
area's evidence) is listed on the machine line `waiting: <secrets|sast|ui|prod>
<name> · …` and in receipt.json `waiting`.

Computed, never declared:
  base, head, clean tree, and HEAD unchanged since <G> was named; `check_plan.py
  selfcheck` of the plan, which must PASS (plan.md §4; an adopted PR, task
  pr-<n>, with `--head HEAD`); `check_plan.py
  verify-approved`, for every kind and tier (not exit 0: UNVERIFIED); hidden files
  (skip-worktree, assume-unchanged); the diff fingerprint (diff_fingerprint.py);
  the change set against the scope of the newest `spec:` journal line
  (`scope=<path>[,<path>…]`, no path with a space; `kind=`, `priority=P<n>` and the `AC-<n>:` ids
  are read from the same entry; the journal through _journal.journal_entries); a root scope (`.`, `*`, `**`) needs tier L
  and a `decision:` line naming `scope=<it>`;
  the risk areas: the plan's `risk_areas` plus the areas a changed path or an
  added production line shows (production.md §1; AREA_CONTENT: SQL, routes,
  payment SDKs, SwiftUI/Compose/Flutter views, outbound HTTP/gRPC client calls
  for RELY, metric and tracing calls (not log calls) for OBS; auth code on added or removed lines
  for SEC; a removed response or serializer field for API, and a removed or renamed field of
  an exported type, struct, class or interface in any production file; hand-rolled retry,
  backoff, timeout, deadline or circuit literals for RELY, metric-style increments and a new error
  branch in a request handler file for OBS (a worker, queue consumer, job or cron file too); SQL (sql_kinds):
  a query for PERF, DDL or a write for DATA, a line with both for both, also from a SQL keyword line within 3
  lines in the head or base file); one the plan does not declare active is
  `BLOCKED: plan: undeclared risk area`;
  the merge risk per area SEC, DATA, API, ROLLOUT: `found <path:line> (<what>)`,
  `none` or `cannot tell`, and RELY and OBS `cannot tell` for an ambiguous word while the area
  is not declared; a removed exported field is API `found` with the plan's `published: yes`, `none`
  with `published: no — <why>`, else `cannot tell` (gate.md step 2; ROLLOUT reads the plan's flag on
  added non-comment production lines and needs a literal default off to be
  `none`: a line that negates or compares the flag, or a value neither on nor
  off, is `cannot tell`),
  on the receipt and as `merge_risk`
  in receipt.json; it never blocks the gate (done_check.py blocks the merge);
  the changed public symbols, written to $EV/signatures-derived.txt
  (`<name> — <added|removed|changed> <path>:<line>`), and how many removed or
  changed ones the plan's changed_signatures does not name;
  SAST runs <G>/sast-<tool> (semgrep with a repo config, bandit, gosec,
  brakeman) over the changed files, every config flag naming the base's
  config copied to <G>/sast-config/ (gate.md step 3);
  the tier, by the rules of plan.md §3: L, XS, S or M (see TIER);
  static.txt and locked.txt, each checked against a fresh run of
  static_check.py and locked_files.py on the same diff, with the plan's
  `production_paths` passed as --production-path; store.txt, required when
  store_check.mobile_kind() finds a mobile project;
  the HOME of every run directory (its `home` file: a real HOME needs
  `gate_home: real` in .aas/config; a linked credential path a big
  `decision:` with `home_allow=<path>`); each --ci-run file (gate.md step 7:
  a read-only token, local actions checked too, an artifact commit of test
  or golden data only);
  a cmd-* command's duration and --total against gate_total_minutes of
  .aas/config (default 60), an oracle, mutation or CI-watch wait's against 3600 s; a cmd-* run killed at its
  cap (exit 124), an oracle or mutation run killed at 3600 s or at the spec's timeout (oracle.py's `timeout
  cap:` line), is a direct exit: its needs_human line (`set gate_total_minutes: <n> in .aas/config — …`,
  `raise the cap or split the suite — …`, oracle.py's own ask) goes in receipt.json needs_human.direct_exit;
  in scoped mode, every test file of the dependants output run by the scoped
  test command;
  the secret scanners: gitleaks and trufflehog when installed, whether or not
  the repo configures them, and every scanner the base configures (a
  configured one that did not run blocks; not installed here, a fresh
  $EV/scan-<tool>-unavailable.log makes it wait for a human), each run being
  the exact command of gate.md step 3 over BASE..HEAD;
  each command run directory <G>/cmd-<n>[-r<k>] (run_logged.py start): its
  command line, which must begin with the command of a --source line (or the
  standard invocation of the script or target that line defines) of a
  machine-readable source (machine_source: a prose file counts only when
  such a line of the base gives the same command; `standard` needs its
  stack's manifest on the base; `.aas/config:<n>` is a `gate_cmd:` line), exit code,
  duration, environment and the count of tests the runner's own summary
  reports (else the run's JUnit XML report given as --junit cmd-<n>=<path
  inside its run directory, no DTD or entity>, TAP lines whose `1..<n>` plan
  they meet, or the human's
  `count_pattern: <regex>` of .aas/config; no count: UNVERIFIED; exit 0 with a
  log or report that reports a failed test: BLOCKED); in mode full a test
  or full-lint command is its source's command as it is: a word after it that
  is not a verbose, cache-bust, no-color, report-file or whole-tree flag (a
  path, -k, -t, --grep, -run, --filter, --tests, -only-testing:, ::, a filter
  after --), a NAME=value the source does not set, or a passed runner-option
  variable (PYTEST_ADDOPTS, GOFLAGS…) is UNVERIFIED; so is a full
  run whose source is not standard, a gate_cmd: line or a CI workflow line
  (unless the plan names that file as a cmd_source), that did not start at
  the worktree's top (<run>/cwd), a `go test` without ./..., a passed name its
  source or Makefile reads, or fewer tests than $G/base-cmd-<n> ran on the
  base; mode full has no docs fast path; the newest run of a command decides, at
  most three runs (<n>, -r2, -r3), and an earlier failure stands unless it
  left no result (127, no exit code), was the first 125 (then only a verbose
  flag may differ), or every test its log names as failed matches a glob of
  `timing_sensitive_tests` in the main checkout's .aas/config, with the same
  command (then a `retried:` line); an earlier finding of a scanner, oracle
  exit 2 or 3, and a survived mutation stand too; any other earlier non-zero
  oracle exit and any earlier mutation-auto run on the same head are
  UNVERIFIED; with --runs-register $RUNS, a run directory under <G> that the
  register lists and that is gone is UNVERIFIED; in
  scoped mode the run directory <G>/dependants that computed the dependant
  set, unless the test command computes it itself (`--findRelatedTests`,
  `vitest related`, `nx affected`, `turbo … --filter=...[`, `pnpm --filter "...[`);
  every PNG in $EV/proof: size, dimensions, sha256, not one colour, of this
  gate; the devices of `adb -s <serial>` and `maestro --device|--udid <id>[,…]`
  in proof.txt, in every run directory's command line and in ORACLE.json
  against the base's .adb-allowlist and .adb-denylist, and every
  `xcrun simctl <sub> <device>` naming a UDID, never `booted` (a maestro call that
  drives a device without --device, or with --analyze/--api-key/--api-url or
  `maestro cloud|login|logout|list-cloud-devices`, blocks); a maestro test
  command's count from its `--format junit --output` report inside its run
  directory, else its `<k>/<n> Flows Passed|Failed` summary; with UI active, the five measure logs of ui.md §3
  (contrast, labels, hit-targets, clipping, keyboard: $EV/ui-measure-<item>[-<screen>].log, one per screen
  the plan's UI `screens` lists, or $EV/ui-measure[-<item>]-unavailable.log), and the required state images of
  every screen `screens` lists;
  ORACLE.json against `check_plan.py oracle-spec` (a refusal is `oracle spec
  refused — <its message>`); the oracle run directory
  <G>/oracle[-r<k>], which must be this skill's `oracle.py <base> --spec
  <G>/ORACLE.json [--head HEAD] [--compile-red <oracle_compile_red>]` (no flag
  runs as block, oracle.py's default; its
  exit code and result lines become <G>/oracle.txt);
  for kind behaviour, a `red_seen:` line of this wave (the commits base..<red_seen commit> change no
  production file, a package manifest or test-runner configuration aside) and a non-empty
  $EV/red-<test>.log per red→green test (characters outside A-Za-z0-9._-
  written `_`), bound to its run (the out.log of $EV/red-<test>[-r<k>]/, or a
  run_logged.py run log with its head=/cmd=/exit lines) of the plan's cmd at
  the red_seen: commit (with --trial-merge-of: in merge-base..PR head;
  `rebased: <old> -> <new>` lines followed), or `red_seen: adopted <sha>` with
  <sha> the PR head and red_green=proven; and a `red_signal_amended:` line
  written before the wave's first `gate:` line that quotes a line of that log;
  the `guard_pinned:` blobs against HEAD and, per pinned guard, a green
  <G>/char-<n> (on the base, or a commit adding only tests to it) and
  <G>/char-<n>-head (on HEAD) pair whose logs name it, each run of
  the test runner of a --source line or of a plan entry (its program, leading
  options and subcommand), with no shell operator; each existing_unchanged
  test named in a green test log;
  the mutation runs, only after red_green=proven, tier L and tiers M and XS of kind
  behaviour, every AC with a plan red→green entry: <G>/mutation-auto
  (`oracle.py mutate --auto … --out $EV/mutation-auto.json`; kills counted
  from its out.log `mutant i/n …` lines, the JSON bound by the `mutation: auto
  json sha256` line and agreeing), in which the AC kills at least one mutant, else <G>/mutation-AC-<n> (`oracle.py mutate
  --base <base> --spec <G>/ORACLE.json --ac AC-<n> --patch
  $EV/mutation-AC-<n>.diff`, exit 0 with `mutation: AC-<n> killed by <test>`);
  a changed production file that returns a value (or a Rust tail expression) needs a return mutant in
  mutation-auto.json or a killing AC patch that changes a return value; a changed production
  code file of kind behaviour in which oracle.py finds no mutant needs a killing AC patch that changes a
  line of it (never `none needed`);
  for kind refactor or config, for an adopted PR and tier XS of kind behaviour, a kill in every changed
  production file that has a mechanical mutant (oracle.py's auto_candidates),
  from <G>/mutation-auto's `mutation file: <path> killed=<k> survived=<s>
  inconclusive=<i>` lines (refactor, config: `--tests $G/guard-tests.json`,
  a JSON list of {name, cmd} of the plan's tests or pinned guards, which the
  run's `oracle: guard tests (--tests):` line repeats);
  area evidence $EV/prod-<AREA>-<n>.log of this gate with run_logged.py's
  exit and clean-env lines in it (PERF: p50=, p95=, p99= or count=, and
  data_size= or concurrency=; `indicative` prints `PERF: indicative`; p95
  and p99, or count, for base and for head, a timed one at least 3 samples a
  side whose median absolute deviation is within perf_budget_pct, a head more
  than perf_budget_pct (.aas/config, default 10) above the base BLOCKED unless
  the spec's AC-NFR-PERF accepts it; DATA: rows per migrated table, tied to a
  table the diff names (none with a migration in the diff: UNVERIFIED), the
  smallest below data_rehearsal_rows
  (.aas/config, default 100000) printing `lock: not measured at production
  volume (…)` and making merge risk DATA `cannot tell`; a value that is not a
  plain number or one with thousands groups of three is UNVERIFIED), or
  $EV/prod-<AREA>-unavailable.log of this gate (a numbered log older
  than this gate is ignored, listed as `earlier gate's area logs (ignored)`);
  a credential-like passed variable, allowed only by a `decision:` line of
  class big holding `pass_env=<NAME> target=local`;
  DEP: $EV/prod-DEP-audit[-<eco>].log, a run on HEAD of a known JSON scanner
  (DEP_SCANNERS) whose report is parsed, a high or critical advisory in a
  package the diff adds or changes BLOCKED; a licence log of DEP_LICENCE_TOOLS
  or $EV/prod-DEP-licence-unavailable.log (a `licence review` hand-off);
  a package a manifest adds or a major-version bump on `new dependencies:`
  (receipt.json new_deps) and the hand-off `approve dependency change`;
  a test command naming a host other than the loopback or a reserved test
  name BLOCKED; every mutable site of mutation-auto killed or covered by a
  killing AC patch, else `mutation: unkilled sites`; a run `start --reuse`
  copied counts only on this head and tree;
  --coverage: its percentage counts only when a coverage tool's summary in the out.log of a cmd-*
  run of this gate gives the same number as the lines figure of a whole-run total (coverage.py,
  istanbul: nyc, c8, jest, vitest; go tool cover -func, cargo llvm-cov, xccov with one target row) or of a
  changed-lines report (diff-cover); printed as measured, `of changed lines` from diff-cover only, else
  `of all lines (whole run)`; otherwise `coverage: not measured`; never a reason, except when the
  base configures a changed-lines tool (a `coverage_cmd:` line of .aas/config, which is also a --source
  `.aas/config:<n>` but never a full run's, or diff-cover in a CI file): then no changed-lines figure is
  UNVERIFIED;
  store, scoped mode: a critical finding store_check.py marks pre-existing, in a file the diff does
  not touch, while the diff touches no store surface (store_check.STORE_SURFACE), is no block: the `store:`
  counts leave it out, `store: pre-existing critical (not this diff): <CODE> <path>:<line>; …` names it, and
  receipt.json needs_human.handover holds `needs_human: fix pre-existing store issue <CODE> <path>:<line> in its
  own task` (journaled, no stop);
  the result, its reasons, and the "only blocking reason" line.

Declared (printed with `(declared)`): --mode (a tier L task must be full),
--role (lint, full-lint, build, test, format; with --runs <G>, each run
directory's own `role` and `source` files count, and a flag that says
otherwise is UNVERIFIED), --gate-file (the same paths
given to locked_files.py; every repo script a command runs directly must be
one), --scope-add (a path a big decision added: a `decision:` line with
`class: big` names it as a whole word; never the root, a glob or `..`),
--proof-not-needed
(refused when UI is active), --visual-pair (the before and after capture of a
visual-only change, refused when the plan has a red→green test that is not
visual or no visual entry, and needed for a visual-only plan; a `proof:<name>`
entry needs proof/<name>-before.png=proof/<name>.png; $G/visual.txt holds one `AC-<n>: <measurement> before
<value> after <value>` line per AC), --trial-merge-of (checked:
HEAD is a merge of BASE and that commit), and --sec001-confirmed /
--sec002-confirmed (a SEC-001 or SEC-002 hit of static.txt that a human
confirmed as a false positive: N<k> must be the journal's k-th `needs_human:`
line, `confirm SEC-00<n> false positive at <path>:<line>`, closed by an
`unblocked: N<k> — …` line, exactly the approval form `unblocked:
N<k> — approved by <human>` (build_prompt.is_approval) as its newest
closing; the receipt prints `SEC-00<n> confirmed by a human: <path>:<line>
(N<k>)` and that hit no longer blocks; a secret scanner's findings still
do), --data002-set-aside and --guard001-set-aside (the same for a DATA-002 or
GUARD-001 hit, the line `set aside <rule> at <path>:<line> — <why>`; printed
`<rule> confirmed by a human: …`; a GUARD-001 place is on the base side). Every static critical is listed on `static criticals:`. --source FILE:LINE names the line of a command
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
import math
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
import _journal  # noqa: E402  the scripts' one journal entry reader (no regex over physical lines here)
try:
    import _docs as DOCS  # noqa: E402  which docs are not safe docs, one definition with check_plan.py
    DOCS.not_safe, DOCS.EMBED_LINES, DOCS.RUN_ALL_LINES, DOCS.NOT_DOCS
except (ImportError, AttributeError):   # fail closed: embedded() then takes every doc for embedded (never tier S)
    DOCS = None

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
# One lockfile list with locked_files.py (its LOCKFILES, locked in the hard tier, is the source): its plain
# names joined with this list, so neither can drop a name the other knows (check_plan.py reads this set as
# GR.LOCKFILES); is_lockfile() also asks lf.is_lockfile(), which reads its patterns (`*.lock`, Gradle per-config locks).
LOCKFILES = {"package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml", "yarn.lock", "go.sum", "Package.resolved",
             "Cargo.lock", "Gemfile.lock", "poetry.lock", "composer.lock", "Podfile.lock", "uv.lock", "Pipfile.lock",
             "bun.lockb", "bun.lock", "pubspec.lock", "gradle.lockfile", "packages.lock.json"} | \
    {n for n in getattr(lf, "LOCKFILES", ()) if not set(n) & set("*?[/")}
# Path triggers of production.md §1, as far as a path can show an area. Words split at / . _ -.
AREA_WORDS = {
    "DATA": {"migration", "migrations", "migrate", "alembic", "flyway", "liquibase", "schema", "schemas", "ddl",
             "backfill"},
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
    # A new outbound HTTP or gRPC client call: an HTTP client library call, a bare fetch(, a gRPC channel or stub.
    "RELY": [re.compile(r"\b(?:requests|httpx|aiohttp|axios|got|ky|superagent|urllib3|reqwest|ureq)\.(?:get|post|put|"
                        r"patch|delete|head|request|options|stream|Session|Client|AsyncClient|ClientSession|PoolManager)"
                        r"\s*\(|(?<![\w.$])(?:fetch|axios)\(|\burlopen\(|\bhttp\.(?:Get|Post|PostForm|Head|NewRequest\w*)\(|"
                        r"\bnew\s+(?:OkHttpClient|RestTemplate|HttpClient|XMLHttpRequest)\b|\bWebClient\.(?:create|builder)\(|"
                        r"\bURLSession\.shared\b|\bAF\.request\(|\bgrpc\.(?:Dial|DialContext|NewClient|insecure_channel|"
                        r"secure_channel)\(|\bManagedChannelBuilder\b|\b\w*pb\.New\w+Client\(|_pb2_grpc\.\w+Stub\(")],
    # A new metric or tracing call: a metrics or tracing client. A log call alone does not raise OBS.
    "OBS": [re.compile(r"\b(?:metrics|statsd|meter|prometheus|prom|otel|opentelemetry|tracer|registry)\.(?:\w+\.)*"
                       r"(?:counter|gauge|histogram|timer|summary|increment|incr|decrement|observe|record|inc|"
                       r"start_span|startSpan|start_as_current_span|create_counter|create_histogram)\w*\(")],
    # Authentication and authorisation (merge risk SEC): read on added AND removed production lines.
    "SEC": [re.compile(r"(?i)authori[sz]|authenticat|permission|jwt|jsonwebtoken|(?<![a-z])sessions?(?![a-z])|"
                       r"csrf|xsrf|\bbcrypt\b|\bscrypt\b|\bargon2\w*|\bpbkdf2\w*|password_?hash|hash_?password|"
                       r"(?:check|verify)_?password|\bpasswordEncoder\b|\blogin_required\b|\bpermission_required\b|"
                       r"\bjwt_required\b|\bpassport\.\w+|\bapp\.use\(\s*\w*auth|\b(?:create|alter|drop)\s+policy\b|"
                       r"\brow\s+level\s+security\b"),
            re.compile(r"(?<=[a-z_])Sessions?(?![a-z])|@PreAuthorize\b|@PostAuthorize\b|@Secured\b|@RolesAllowed\b|\brequireAuth\w*|\bisAdmin\b|"
                       r"\bis_admin\b|\bis_superuser\b|\bisSuperuser\b|\bcanActivate\b|\bhasRole\(|\bhasAnyRole\(|"
                       r"\bhasAuthority\(|\b(?:check|require|has|is)_?(?:any_?)?[Rr]oles?\b|"
                       r"\brole\s*(?:==|!=|===|!==)|\.roles?\s*(?:==|!=|===|!==|\.includes\(|\.contains\()")],
}
# A SQL query on a changed production line asks for PERF: SELECT … FROM on one line, an upper-case SELECT that opens a
# line or a string, a lower-case `select <x>` that opens a string, or an upper-case WHERE, JOIN, GROUP BY, ORDER BY or
# HAVING that opens a line or a string. DDL and writes ask for DATA (AREA_CONTENT, on added and removed lines); a line
# with both asks for both. A changed line also counts for each SQL keyword line (SQL_CONTEXT, classed by its keyword:
# INSERT, UPDATE and DELETE are DATA, the rest PERF) or query within SQL_NEAR lines of it in the head file (the base
# file, for a removed line).
SQL_QUERY = [re.compile(r"(?i)(?:^|[\"'`(])\s*select\s+(?:distinct\s+)?\S.*?\bfrom\s+[\w\"`\[\].]"),
             re.compile(r"(?:^|[\"'`(])\s*SELECT\s+(?:DISTINCT\s+)?(?:\*|[\w\"`.\[\]]+\s*(?:,|$))"),
             re.compile(r"[\"'`]\s*select\s+\S"),
             re.compile(r"(?:^|[\"'`(])\s*(?:WHERE|(?:(?:NATURAL|LEFT|RIGHT|FULL|INNER|OUTER|CROSS)\s+)*JOIN|"
                        r"GROUP\s+BY|ORDER\s+BY|HAVING)\s+[\w\"`\[(*]")]
SQL_CONTEXT = re.compile(r"^\s*(?:[\w.\[\]]+\s*(?:=|\+=|:=)\s*)?\(?\s*[rbfuRBFU]{0,2}[\"'`]*\s*(?P<kw>SELECT|FROM|WHERE|"
                         r"(?:(?:NATURAL|LEFT|RIGHT|FULL|INNER|OUTER|CROSS)\s+)*JOIN|INSERT\s+INTO|UPDATE|DELETE\s+FROM|"
                         r"GROUP\s+BY|ORDER\s+BY|HAVING|UNION)\s+[\w\"`\[(*]")
SQL_NEAR = 3


def sql_kinds(text):
    """The areas a SQL line asks for: PERF for a query (SQL_QUERY, or a SQL_CONTEXT keyword that reads), DATA for
    DDL or a write (AREA_CONTENT DATA, or an INSERT, UPDATE or DELETE keyword line)."""
    out = {"PERF"} if any(p.search(text) for p in SQL_QUERY) else set()
    if any(p.search(text) for p in AREA_CONTENT["DATA"]):
        out.add("DATA")
    m = SQL_CONTEXT.search(text)
    if m:
        out.add("DATA" if m.group("kw").startswith(("INSERT", "UPDATE", "DELETE")) else "PERF")
    return out
# A removed or renamed field of a response type or serializer: a removed production line, not added back as it was,
# that carries a serialisation name, or that declares a field in a file named for responses, serializers or DTOs.
SERIAL_FIELD = re.compile(r"json:\"[^\"-]|@JsonProperty\b|@SerializedName\(|@SerialName\(|@Json\(\s*name\s*=|"
                          r"\[JsonProperty(?:Name)?\(|serde\(\s*rename\s*=|\bserializers\.\w*Field\(|"
                          r"\bfields\.(?:Str|String|Int|Integer|Float|Bool|Boolean|Nested|List|DateTime|Date|Dict|"
                          r"Decimal|UUID|Email|Url|Method|Function)\(")
SERIAL_FILE = re.compile(r"(?i)(?:^|/)(?:serializers?|responses?|dtos?)/|(?:serializer|response|dto)s?\.\w+$")
FIELD_LINE = re.compile(r"^\s*(?:(?:pub|public|private|protected|internal|readonly|val|var|let|const|final|override|"
                        r"open)\s+)*[A-Za-z_]\w*\??\s*:\s*[\w\[\]<>.|?\"' ]+?(?:\s*=.*?)?[,;]?\s*$|"
                        r"^\s*(?:(?:public|private|protected|final|readonly)\s+)*[A-Z][\w.<>\[\]?,]*\s+[a-z_]\w*\s*;\s*$|"
                        r"^\s*[A-Z]\w*\s+[\w.\[\]*]+\s*(?:`.*`)?\s*$")
# A removed or renamed field or property of an exported type, struct, class or interface, in any production
# file. FIELD_DECL: a field line and its name, per language; EXPORTED_TYPE: the declaration that owns it is exported.
LANG_OF = {".ts": "ts", ".tsx": "ts", ".mts": "ts", ".cts": "ts", ".js": "ts", ".jsx": "ts", ".mjs": "ts", ".cjs": "ts",
           ".go": "go", ".rs": "rs", ".kt": "kt", ".kts": "kt", ".java": "java", ".swift": "swift", ".py": "py",
           ".pyi": "py"}
FIELD_DECL = {
    "ts": re.compile(r"^\s*(?:(?:public|readonly|declare|static|abstract|override)\s+)*([A-Za-z_$][\w$]*)\s*[?!]?\s*:"
                     r"\s*[^:\s]|^\s*(?:(?:public|readonly|declare|static|override)\s+)*([A-Za-z_$][\w$]*)\s*(?:=(?!=)|;)"),
    "go": re.compile(r"^\s*([A-Z]\w*)(?:\s*,\s*[A-Z]\w*)*\s+(?:func\b.*|(?:\*|\[|map\[|chan\b|[\w.])[^(]*)$"),
    "rs": re.compile(r"^\s*pub\s+(\w+)\s*:"),
    "kt": re.compile(r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:override|open|final|lateinit|const|abstract|public)\s+)*"
                     r"(?:val|var)\s+(\w+)\s*:"),
    "java": re.compile(r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*(?:public|protected)\s+(?:(?:static|final|transient|volatile)\s+)*"
                       r"[\w<>\[\],.? ]+?\s+(\w+)\s*(?:=[^;]*)?;"),
    "swift": re.compile(r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*(?:public|open)\s+(?:(?:static|class|final|lazy|weak|unowned|"
                        r"(?:private|internal|fileprivate)\(set\))\s+)*(?:var|let)\s+(\w+)"),
    "py": re.compile(r"^\s+([A-Za-z]\w*)\s*:\s*[^=\s]"),
}
FIELD_HIDDEN = re.compile(r"\b(?:private|internal|protected|fileprivate)\b(?!\(set\))")
SWIFT_REQUIREMENT = re.compile(r"^\s*(?:static\s+)?(?:var|let)\s+(\w+)\s*:")
EXPORTED_TYPE = {
    "ts": re.compile(r"\bexport\s+(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?(?:class|interface|type)\s+"
                     r"([A-Za-z_$][\w$]*)"),
    "go": re.compile(r"^\s*(?:type\s+)?([A-Z]\w*)\s+(?:struct|interface)\s*\{"),
    "rs": re.compile(r"^\s*pub\s+(?:struct|union)\s+(\w+)"),
    "kt": re.compile(r"^\s*(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:public|data|open|sealed|abstract|final|inner|value|annotation|"
                     r"enum)\s+)*(?:class|interface|object)\s+(\w+)"),
    "java": re.compile(r"\bpublic\s+(?:(?:static|final|abstract|sealed|non-sealed)\s+)*(?:class|interface|record|enum)\s+"
                       r"(\w+)"),
    "swift": re.compile(r"\b(?:public|open)\s+(?:final\s+)?(?:class|struct|protocol|enum|actor|extension)\s+(\w+)"),
}
# A one-line Kotlin primary constructor or Java record header, its parameters in group 2
INLINE_PARAMS = {
    "kt": re.compile(r"\bclass\s+(\w+)\s*(?:<[^>()]*>)?\s*(?:(?:public|internal|private|protected)?\s*constructor\s*)?"
                     r"\((.*\b(?:val|var)\b.*)\)"),
    "java": re.compile(r"\brecord\s+(\w+)\s*(?:<[^>()]*>)?\s*\(([^)]*)\)"),
}
PY_STRING_FIELD = re.compile(r"^\s+([A-Za-z]\w*)\s*:\s*[rRbBuU]?([\"'])[\w.\[\], |]+\2\s*(?:=.*)?$")


def py_models(lines):
    """The classes of a Python file that are dataclasses or models (PY_MODEL bases), or subclass one of them in the
    same file (`class User(Base)` where `class Base(BaseModel)`)."""
    classes = []
    for k, text in enumerate(lines):
        m = re.match(r"^class\s+([A-Za-z_]\w*)\s*(?:\((.*)\))?\s*:", text)
        if m:
            decorated = any(PY_DATACLASS.match(lines[j]) for j in range(max(0, k - 4), k))
            classes.append((m.group(1), m.group(2) or "", decorated))
    models = {name for name, bases, dec in classes if dec or PY_MODEL.search(bases)}
    for _ in range(4):
        grown = models | {name for name, bases, _ in classes
                          if set(re.findall(r"\b([A-Za-z_]\w*)\b", bases)) & models}
        if grown == models:
            break
        models = grown
    return models


def inline_names(lang, params):
    """The names a Kotlin constructor (`val`/`var` ones) or Java record header declares."""
    if lang == "kt":
        return [m.group(1) for m in re.finditer(r"\b(?:val|var)\s+(\w+)\s*:", params)
                if not FIELD_HIDDEN.search(params[max(0, m.start() - 20):m.start()])]
    return [m.group(1) for m in re.finditer(r"(\w+)\s*(?:,|$)", params.strip()) if m.group(1) not in ("final",)]


PY_MODEL = re.compile(r"\b(?:TypedDict|BaseModel|BaseSettings|NamedTuple|Schema)\b")
PY_DATACLASS = re.compile(r"^\s*@(?:\w+\.)*(?:dataclass|define|frozen|attrs|s)\b")
# RELY and OBS from hand-rolled code, on changed production code lines with comments and strings blanked.
# RELY_LITERAL: a retry, backoff, timeout, deadline or circuit setting given a literal, or a well-known retry or timeout
# helper; RELY_WORD: one of those words alone (cannot tell). OBS_METRIC: a metric-style increment or instrument;
# OBS_WORD: an increment of a name holding counter or metric (cannot tell); OBS_ERROR: a new error branch, read only in
# a request handler file (a HANDLER_WORDS word in its path, or a route declaration in it).
RELY_LITERAL = re.compile(r"(?i)\b\w*(?:retr(?:y|ies)|backoff|timeout|deadline|circuit)\w*\s*(?:[:=]|=>)\s*\(?\s*-?\d|"
                          r"\b\w*(?:retr(?:y|ies)|backoff|timeout|deadline)\w*\s*\(\s*-?\d|"
                          r"@retry\b|@backoff\.|\btenacity\b|\bRetry\(|\bcircuit_?breaker\b|"
                          r"\bwithTimeout\w*\(|\bcontext\.With(?:Timeout|Deadline)\(|\basyncio\.wait_for\(|"
                          r"\bAbortSignal\.timeout\(|\.timeout\(\s*\d|\bresilience4j\b|\bPolly\b|"
                          r"\bsleep\([^)]*\*\*\s*\w*attempt|\b2\s*\*\*\s*\w*(?:attempt|retr)|"
                          # A backoff sleep growing with a loop variable, an attempts limit, Go timers
                          r"\bsleep\w*\([^)]*(?:\*\*|<<)\s*[A-Za-z_(]|\bsleep\w*\(\s*[\d.]+\s*\*\s*[A-Za-z_]\w*\s*\)|"
                          r"\b\w*attempts?\w*\s*(?:[:=]|=>)\s*\(?\s*\d|\btime\.(?:After|NewTimer|AfterFunc)\(")
# A reliability setting in a configuration file (YAML, JSON, TOML, properties…), read on the raw line
RELY_CONFIG = re.compile(r"(?i)[\w.\-]*(?:retr(?:y|ies)|backoff|timeout|deadline|circuit|attempts)[\w.\-]*[\"']?\s*"
                         r"[:=]\s*[\"']?\d")
CONFIG_EXT = {".yml", ".yaml", ".json", ".toml", ".properties", ".ini", ".conf", ".cfg", ".hcl", ".env"}
WORD_IGNORE = {"settimeout", "cleartimeout"}      # a UI timer, not a reliability setting
RELY_WORD = re.compile(r"(?i)\b\w*(?:retr(?:y|ies)|backoff|timeout|deadline|circuit)\w*\b")
OBS_METRIC = re.compile(r"\.inc\(\s*\d*\s*\)|\b\w*(?:[Hh]istogram|[Gg]auge)\w*\s*(?:\.\s*\w+\s*)?\(|"
                        r"\b(?:new\s+)?(?:Counter|Histogram|Gauge|Summary|UpDownCounter)\s*\(\s*[\"'\w{]|"
                        r"\b\w*(?:[Cc]ounter|[Mm]etric)\w*\s*\.\s*(?:inc|add|increment|incr|record|observe|labels)\w*\(")
OBS_WORD = re.compile(r"(?i)\b\w*(?:counter|metric)\w*\s*(?:\+=|\+\+|=\s*\w*(?:counter|metric)\w*\s*\+)|"
                      r"\+\+\s*\w*(?:counter|metric)")
OBS_ERROR = re.compile(r"^\s*(?:except\b|rescue\b|}?\s*catch\b|if\s+err\s*!=\s*nil|"
                       r"raise\s+\w*(?:Error|Exception)|throw\s+(?:new\s+)?\w*(?:Error|Exception))|\.catch\(|"
                       r"\bres\.status\(\s*5\d\d|\babort\(\s*5\d\d|\bHttpStatus\.INTERNAL_SERVER_ERROR\b|"
                       r"\bhttp\.StatusInternalServerError\b|\bstatus\.HTTP_5\d\d|\bstatus(?:_code)?\s*=\s*5\d\d\b")
REQUEST_WORDS = {"handler", "handlers", "controller", "controllers", "routes", "router", "routers", "endpoint",
                 "endpoints", "resolver", "resolvers", "views", "api", "apis"}
# Background paths fail silently as well: workers, queue consumers, jobs, cron
HANDLER_WORDS = REQUEST_WORDS | {"worker", "workers", "consumer", "consumers", "job", "jobs", "cron", "crons", "cronjob",
                                 "cronjobs", "scheduler", "schedulers", "daemon", "daemons"}
# A worker, queue consumer, job or cron declaration in a file makes it a handler file too
WORKER_DECL = re.compile(r"@(?:shared_task|(?:app|celery)\.task|Scheduled|KafkaListener|RabbitListener|SqsListener|"
                         r"JmsListener|StreamListener|Cron|Interval|Processor|Process|EventPattern|MessagePattern)\b|"
                         r"\binclude\s+Sidekiq::(?:Worker|Job)\b|<\s*(?:ApplicationJob|ActiveJob::Base)\b|"
                         r"\bnew\s+Worker\s*\(|\bcron\.schedule\s*\(|\bschedule\.every\b|\bBackgroundService\b|"
                         r"\bIHostedService\b|\bCoroutineWorker\b|\bListenableWorker\b|\bWorkManager\b|"
                         r"\bimplements\s+(?:Job|MessageListener)\b|\bconsumer\.(?:subscribe|run|consume)\s*\(|"
                         r"\bchannel\.consume\s*\(|\.basic_consume\s*\(|\bReceiveMessage(?:WithContext)?\s*\(")
# The default a line gives the plan's ROLLOUT flag, read after the flag's name: a value after `=` (not `==`), `:`,
# `,`, `(`, `=>`, `??`, `||` or `default`, or a plist/XML value (`?:` is FLAG_NEGATED). FLAG_OPENS: the line only opens the entry
# (`<key>…</key>`, `flag:`, `"flag": {`), so its value is on the next added lines of the hunk.
VALUE_LEAD = r"(?:(?<![=!<>])=(?![=>~])|(?<!:):(?!:)|,|\(|=>|\?\?|\|\||\bdefault\w*)\s*\(?\s*[\"'`]?(?:[A-Za-z_]\w*\.)*"
FLAG_OFF = re.compile(r"(?i)" + VALUE_LEAD + r"(?:false|off|disabled?|0)[\"'`]?(?![\w.])|<false\s*/>|"
                      r">\s*(?:false|off|disabled|0)\s*<")
FLAG_ON = re.compile(r"(?i)" + VALUE_LEAD + r"(?:true|on|enabled?|1)[\"'`]?(?![\w.])|<true\s*/>|"
                     r">\s*(?:true|on|enabled|1)\s*<")
FLAG_OPENS = re.compile(r"^[\"'`]?\s*(?:</key>|[:=]\s*[{(\[]?|[{(\[])?\s*,?\s*$")
# S-M7: a mention of the flag on a line that negates or compares (`!=`, `==`, `not `, `!` before a call, `is False`,
# `is not`, `?:`) cannot tell: the default it shows may be the state that runs the new code. FLAG_VALUE: the mention
# is given a value right after it (`= x`, `: x`, `=> x`, `, x`); a value neither on nor off cannot tell either, and so
# does a rollout share above zero (FLAG_SHARE: `percent(100)`, `rollout: 50`).
FLAG_NEGATED = re.compile(r"!=|==|\bnot\s|(?<![\w!=<>)\]'\"`])!\s*(?=[\w$.(])|\bis\s+(?:False|not)\b|\?:")
FLAG_VALUE = re.compile(r"^[\"'`]?\s*[\])]?\s*(?:(?<![=!<>])=(?![=>~])|(?<!:):(?!:)|=>|,)\s*\S")
FLAG_SHARE = re.compile(r"(?i)\b(?:percent\w*|rollout\w*|ratio|weight|fraction|share)[\"'`]?\s*(?:=>|[:=(])\s*\(?\s*"
                        r"(?:0*[1-9]|0*\.0*[1-9])")
# Merge risk: what makes a change unsafe to merge without a human, read from the diff itself.
DATA_RISK = [
    (re.compile(r"(?is)\bdrop\s+(?:table|column|index|view|schema|database|constraint|type|sequence|trigger|"
                r"materialized\s+view)\b"), "DROP"),
    (re.compile(r"(?is)\btruncate\b"), "TRUNCATE"),
    (re.compile(r"(?is)\balter\s+table\b.*\b(?:drop|rename)\b"), "ALTER … DROP|RENAME"),
    (re.compile(r"(?is)\brename\s+(?:table|column)\b|\brename_(?:column|table)\b|\bRenameField\b|\bRemoveField\b|"
                r"\bDeleteModel\b|\bop\.drop_(?:column|table)\(|\bremove_column\b|\bdrop_table\b|\.dropTable\("),
     "RENAME/DROP"),
    (re.compile(r"(?is)\bdelete\s+from\s+[\w.\"`\[\]]+(?!.*\bwhere\b)"), "DELETE without WHERE"),
    (re.compile(r"(?is)\bupdate\s+[\w.\"`\[\]]+\s+set\b(?!.*\bwhere\b)"), "UPDATE without WHERE"),
    (re.compile(r"(?is)^(?=.*\badd\b)(?=.*\bnot\s+null\b)(?!.*\bdefault\b)"), "NOT NULL column with no default"),
    (re.compile(r"(?is)^(?=.*\badd_column\b)(?=.*\bnull:\s*false\b)(?!.*\bdefault:)"), "NOT NULL column with no default"),
    (re.compile(r"(?is)^(?=.*\bop\.add_column\()(?=.*\bnullable\s*=\s*False\b)(?!.*\bserver_default\b)"),
     "NOT NULL column with no default"),
    (re.compile(r"\bfallbackToDestructiveMigration\w*\b"), "fallbackToDestructiveMigration"),
]
MIGRATION_WORDS = {"migration", "migrations", "migrate", "alembic", "flyway", "liquibase"}
# Changed public symbols and exported symbols (merge risk API): (pattern, top-level only).
SIGNATURES = [
    (re.compile(r"^\s*export\s+(?:default\s+)?(?:declare\s+)?(?:async\s+)?(?:abstract\s+)?"
                r"(?:function\*?|class|const|let|var|interface|type|enum)\s+([A-Za-z_$][\w$]*)"), False),
    (re.compile(r"^\s*pub\s+(?:async\s+)?(?:unsafe\s+)?(?:fn|struct|enum|trait|type|const|static|mod|union)\s+(\w+)"),
     False),
    (re.compile(r"^\s*(?:@\w+\s+)*(?:public|open)\s+(?:(?:static|final|abstract|override|async|sealed|"
                r"synchronized|virtual|partial|readonly|class|struct|func|fun|var|let|enum|interface|protocol|"
                r"record|default|suspend|inline|data|const|extension)\s+)*(?:[\w<>\[\],.?]+\s+)??(\w+)\s*[(<:{=]"),
     False),
    (re.compile(r"^(?:async\s+)?def\s+([A-Za-z]\w*)\s*\("), True),
    (re.compile(r"^class\s+([A-Za-z]\w*)"), True),
    (re.compile(r"^func\s+(?:\([^)]*\)\s*)?([A-Z]\w*)"), True),
    (re.compile(r"^type\s+([A-Z]\w*)\s+(?:struct|interface|func|\w)"), True),
    (re.compile(r"^(?:(?:public|open|override|suspend|inline|data|sealed|abstract|enum|internal)\s+)*"
                r"(?:fun|class|interface|object)\s+(?:<[^>]*>\s*)?(?:[\w.]+\.)?(\w+)"), True),
    (re.compile(r"^(?:abstract\s+|final\s+)?(?:interface|protocol|struct|enum)\s+([A-Za-z]\w*)"), True),
]
PROTO_DECL = re.compile(r"^\s*(?:(?:repeated|optional|required)\s+)?([\w.<>, ]+?)\s+(\w+)\s*=\s*(\d+)|"
                        r"^\s*(rpc|message|enum|service)\s+(\w+)")
GQL_FIELD = re.compile(r"^\s*(\w+)\s*(?:\([^)]*\))?\s*:\s*[\w\[\]!]+|^\s*(?:type|enum|input|interface)\s+(\w+)|"
                       r"^\s*([A-Z][A-Z0-9_]+)\s*$")
YAML_KEY = re.compile(r"^(\s*)(?:-\s+)?[\"']?([^\"'\s:#][^\"':#]*?)[\"']?\s*:(?:\s|$)")
YAML_ITEM = re.compile(r"^(\s*)-\s+[\"']?([^\"'#:{}\[\]]+?)[\"']?\s*$")
# A store or deployment step in a CI workflow (P6): never allowed in a CI-only run.
WORKFLOW_DEPLOY = re.compile(
    r"(?i)\b(?:npm|yarn|pnpm|bun|cargo|gem|twine|poetry|flit|hatch|dotnet\s+nuget|mvn|gradlew?|\./gradlew)\b[^\n#]*"
    r"\b(?:publish|deploy|upload|push)\w*\b|\bdocker\s+(?:push|buildx\s+build\s[^\n]*--push)|\bgh\s+release\b|"
    r"\bfastlane\b|\baltool\b|\bnotarytool\b|\btestflight\b|\bsemantic-release\b|\bgoreleaser\b|"
    r"\bfirebase\s+(?:deploy|appdistribution)|\bvercel\b|\bnetlify\s+deploy|\bkubectl\s+(?:apply|rollout|set)\b|"
    r"\bterraform\s+apply\b|\bhelm\s+(?:upgrade|install)\b|\baws\s+s3\s+(?:cp|sync)\b|\bgsutil\s+(?:cp|rsync)\b|"
    r"\bflyctl\s+deploy\b|\bheroku\b|\bwrangler\s+(?:deploy|publish)\b|\bserverless\s+deploy\b|\bsls\s+deploy\b")
WORKFLOW_USES_DENY = {"deploy", "deployment", "publish", "release", "releases", "pages", "testflight", "appstore",
                      "playstore", "firebase", "pypi", "distribution", "upload", "store", "signing", "notarize"}
WORKFLOW_USES_DENY_PREFIX = ("aws-actions/", "azure/", "google-github-actions/", "docker/login-action",
                             "hashicorp/setup-terraform", "pulumi/", "superfly/", "cloudflare/", "amondnet/vercel")
WORKFLOW_USES_ALLOW = ("actions/upload-artifact", "actions/download-artifact")
# SAST: tool -> (exit code meaning findings, files of the base that configure it).
SAST = {
    "semgrep": (1, [".semgrep.yml", ".semgrep.yaml", ".semgrep"]),
    "bandit": (1, [".bandit", "bandit.yml", "bandit.yaml"]),
    "gosec": (1, [".gosec.json", ".gosec.yml"]),
    "brakeman": (3, ["config/brakeman.yml", "config/brakeman.ignore"]),
}
# The config flags of each SAST tool and the base files they may name, copied to <G>/sast-config/<same path>
SAST_CONFIG = {
    "semgrep": [(("--config", "-c", "-f"), (".semgrep.yml", ".semgrep.yaml", ".semgrep"))],
    "bandit": [(("-c", "--configfile"), ("bandit.yml", "bandit.yaml", "pyproject.toml")), (("--ini",), (".bandit",))],
    "gosec": [(("-conf",), (".gosec.json", ".gosec.yml"))],
    "brakeman": [(("-c", "--config-file"), ("config/brakeman.yml",)),
                 (("-i", "--ignore-config"), ("config/brakeman.ignore",))],
}
CREDENTIAL_HOME = (".npmrc", ".netrc", ".aws", ".ssh", ".docker", ".config/gh", ".git-credentials", ".pypirc",
                   ".gem/credentials", ".kube")
UI_STATES = ("with-data", "loading", "empty", "error")
STATE_WORDS = {"loading": re.compile(r"(?i)\bloading\b|\bisLoading\b|\bskeleton\b|\bspinner\b|"
                                     r"CircularProgress|ProgressView|ActivityIndicator"),
               "empty": re.compile(r"(?i)\bempty\s*state\b|EmptyState|EmptyView|\bisEmpty\b|\bno results\b|"
                                   r"\bnothing here\b"),
               "error": re.compile(r"(?i)\berror\s*state\b|ErrorState|ErrorView|\bonError\b|\bshowError\b|"
                                   r"\berrorMessage\b|\bretry\b")}
UI_MEASURES = ("contrast", "labels", "hit-targets", "clipping", "keyboard")   # ui.md §3, the required measures
# (keyboard: the tab order and the focused element at each step, with reduced motion). Localisation files that
# make `text-scale` a required measure, and the right-to-left locales that make `rtl` one too (paths at HEAD; test
# files and vendored or build directories aside)
L10N_FILE = re.compile(r"(?:^|/)res/values[^/]*/strings\.xml$|\.lproj/[^/]+\.(?:strings|stringsdict)$|\.xcstrings$|"
                       r"\.arb$|\.pot?$|(?:^|/)(?:i18n|l10n|locales?|lang|langs|translations|messages)/(?:[^/]+/)*"
                       r"[^/]+\.(?:json|ya?ml)$")
RTL_CODES = r"(?:ar|fa|he|iw|ur|ps|yi|dv|ckb|sd|ug)"
RTL_LOCALE = re.compile(r"(?:^|/)values-" + RTL_CODES + r"(?:-[^/]*)?/strings\.xml$|(?:^|/)" + RTL_CODES +
                        r"(?:[-_][A-Za-z]+)?\.lproj/|_" + RTL_CODES + r"(?:_[A-Za-z]+)?\.arb$|(?:^|/)" + RTL_CODES +
                        r"(?:[-_][A-Za-z]+)?\.(?:json|ya?ml|po)$|(?:^|/)(?:i18n|l10n|locales?|lang|langs|translations|"
                        r"messages)/" + RTL_CODES + r"(?:[-_][A-Za-z]+)?/|(?:^|/)" + RTL_CODES +
                        r"(?:_[A-Za-z]+)?/LC_MESSAGES/")
L10N_SKIP_DIRS = {"node_modules", "vendor", "Pods", "build", "dist", "target", ".gradle", "third_party"}
ROOT_SCOPES = {".", "*", "**"}
WAIT_CAP = 3600                 # Seconds; the --total of an oracle, mutation or CI-watch wait (cmd-*: gate_total_minutes)
GATE_MINUTES = 60               # The default of gate_total_minutes, the kill cap of one cmd-* run
# A line that returns a value (`return <expr>`; a bare `return` returns none), on code with strings blanked
RETURN_VALUE = re.compile(r"(?<![\w.$@])return(?:[ \t]+(?=[^\s;}])|\()")      # `return x`, `return(x)`
# Expression bodies that return a value without the keyword, by file type
EXPR_BODY = [
    ((".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".cs", ".dart", ".php"),
     re.compile(r"=>\s*(?![\s{]|$)")),                                          # an arrow with an expression body
    ((".kt", ".kts"), re.compile(r"\bfun\s+(?:<[^>]*>\s*)?[\w.]+\s*\([^)]*\)\s*(?::\s*[^=]+?)?=\s*\S")),
    ((".scala",), re.compile(r"\bdef\s+\w+[^=]*=\s*\S")),
    ((".py", ".pyi"), re.compile(r"\blambda\b[^:]*:\s*\S")),
]
ARROW_AFTER_PARAMS = re.compile(r"\)\s*(?::[^=]*)?=>\s*(?![\s{]|$)")   # no file type known: an arrow after a param list
RUBY_NOT_TAIL = re.compile(r"^(?:def|class|module|if|elsif|else|unless|while|until|for|case|when|begin|rescue|ensure|"
                           r"end|return|raise|require|include|extend|attr_\w+|private|protected|public|puts|print|p|"
                           r"yield|break|next)\b|^[#}{)\]]|^\w+\s*(?:[-+*/|&]?=)(?!=)|\bdo\s*(?:\|[^|]*\|)?$")
RETURN_WORD = re.compile(r"(?<![\w.$@])return\b")
STRING_START = re.compile(r"""^(?:[rRbBuUfF]{0,2}|@|\$|@\$|\$@)["'`]""")


def diff_hunks(text, path):
    """[(removed lines, added lines)] of each hunk of a unified diff `text` in file `path` (b/ side), read by the
    hunk header's counts so a removed `-- comment` line is not taken for a file header."""
    out, current, i, lines = [], None, 0, text.splitlines()
    while i < len(lines):
        raw = lines[i]
        m = re.match(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@", raw)
        if raw.startswith("+++ "):
            name = raw[4:].strip().strip('"')
            current = name[2:] if name.startswith("b/") else name
        elif m:
            old, new = int(m.group(1) if m.group(1) is not None else 1), int(m.group(2) if m.group(2) is not None else 1)
            removed, added = [], []
            i += 1
            while i < len(lines) and (old > 0 or new > 0):
                body = lines[i]
                if body.startswith("\\"):
                    i += 1
                    continue
                if body.startswith("-"):
                    removed.append(body[1:])
                    old -= 1
                elif body.startswith("+"):
                    added.append(body[1:])
                    new -= 1
                else:
                    old, new = old - 1, new - 1
                i += 1
            if current == path:
                out.append((removed, added))
            continue
        i += 1
    return out


def code_key(code, raw):
    """A line compared without whitespace or comments: its code (static_check's code_only, same offsets) with the
    string literals it blanked put back."""
    if len(code) != len(raw):
        return re.sub(r"\s+", "", raw)
    out, i = [], 0
    while i < len(raw):
        if code[i] == " " and raw[i] not in " \t":
            j = i
            while j < len(raw) and code[j] == " ":
                j += 1
            seg = raw[i:j]
            if STRING_START.match(seg.lstrip()):
                out.append(seg.strip())
            i = j
            continue
        out.append(code[i])
        i += 1
    return re.sub(r"\s+", "", "".join(out))


def returns_value(code, raw, path=""):
    """True when a line returns a value. `code` is `raw` with comments and strings blanked (static_check's
    code_only keeps every offset), so `return 'home'` is a return whose value was blanked: the raw text after the
    keyword then starts a string literal. With `path` also an expression body: a JS/TS/C#/Dart/PHP
    arrow `=> expr`, Kotlin `fun f() = expr`, Scala `def f = expr`, a Python `lambda …: expr`."""
    if RETURN_VALUE.search(code):
        return True
    ext = os.path.splitext(path)[1].lower()
    if any((ext in exts or not ext) and pattern.search(code) for exts, pattern in EXPR_BODY[1:]):
        return True
    if (ext in EXPR_BODY[0][0] and EXPR_BODY[0][1].search(code)) or (not ext and ARROW_AFTER_PARAMS.search(code)):
        return True
    for m in RETURN_WORD.finditer(code):
        if code[m.end():].strip() or len(raw) != len(code):
            continue
        rest = raw[m.end():].lstrip()
        if STRING_START.match(rest):
            return True
    return False
RUST_NOT_TAIL = re.compile(r"^(?:let|fn|pub|use|mod|struct|enum|impl|trait|type|const|static|if|else|match|for|while|"
                           r"loop|where|unsafe|async|extern|crate|return|break|continue|#|//|\.\.)\b|^[#}{)\]]")
CODE_EXT = {".py", ".pyi", ".rb", ".ex", ".exs", ".lua", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts",
            ".php", ".java", ".kt", ".kts", ".cs", ".dart", ".groovy", ".scala", ".go", ".rs", ".c", ".h", ".cc",
            ".cpp", ".cxx", ".hpp", ".hh", ".m", ".mm", ".swift"}
VERBOSE_FLAGS = {"--verbose", "-v", "-vv", "--info", "--debug", "--console=plain", "--nocapture", "--progress"}
# In mode full, a test or full-lint command is its source line's command as it is. A word after it may only
# be one of these: a verbose, cache-bust or no-color flag, or a word that widens the run to the whole tree
# (`./...`, `--workspace`). Anything else (a path, `-k`, `-t`, `--grep`, `-run`, `--filter`, `--tests`,
# `-only-testing:`, `::`, a filter after `--`) narrows the run, and a narrowed run is not a full run.
FULL_EXTRA_OK = VERBOSE_FLAGS | {
    "-vvv", "--stacktrace", "--output-on-failure", "--no-transfer-progress", "-ntp", "--batch-mode",    # verbose/plain
    "--no-cache", "--cache-clear", "-count=1", "--rerun-tasks", "--no-build-cache", "-pno:cacheprovider",  # cache-bust
    "--no-daemon", "--ci", "--run", "--watch=false", "--watchAll=false", "--no-watch",
    "--no-color", "--no-colors", "--color=never", "--color=no", "--color=false", "--colors=never", "--colors=false",
    "--colour=never", "--color=0", "-color=never", "--no-ansi", "--ansi=false", "--console=plain",          # no-color
    "./...", "//...", "--workspace", "--all", "--all-targets", "--all-features",                    # widen
}
# flag + value pairs that neither narrow nor filter: (flag, value or None for any value), per program
FULL_EXTRA_PAIRS = {
    "*": {("-p", "no:cacheprovider"), ("-count", "1"), ("--color", "never"), ("--color", "no"), ("--colors", "never"),
          # a report file of the whole run (the JUnit XML count source) narrows nothing
          ("--junitxml", None), ("--junit-xml", None), ("--junit", None), ("--reporter", None), ("--reporters", None),
          ("--test-reporter", None), ("--test-reporter-destination", None), ("--outputFile", None),
          ("--output-file", None), ("--logger", None), ("--results-directory", None), ("--junitfile", None)},
    "maestro": {("--format", None), ("--output", None)},
    # `-scheme`, `-project`, `-workspace` (and `-testPlan`) choose which tests run: in a full run they
    # come from the source line (a CI workflow's or a `gate_cmd:` line), never added after it
    "xcodebuild": {("-enableCodeCoverage", "YES"), ("-destination", None),
                   ("-configuration", None), ("-sdk", None), ("-derivedDataPath", None),
                   ("-resultBundlePath", None)},
}
# flag -> test of its value, per program: ctest's `--test-dir` may name the top build directory only (one path
# component, `build`); a deeper one (`build/net`) runs only the tests registered below it
FULL_EXTRA_CHECKED = {
    "ctest": {"--test-dir": lambda v: bool(re.fullmatch(r"[\w.\-]+/?", v)) and v.strip("/") not in (".", "..")},
}
# a coverage measurement (the coverage run is a cmd-* run too) narrows nothing: these words, or a word beginning so
FULL_EXTRA_OK |= {"--cov", "--cov-branch", "--coverage", "-cover", "--enable-code-coverage", "--code-coverage"}
FULL_EXTRA_PREFIX = ("--cov=", "--cov-report=", "--cov-config=", "--coverage=", "--coverage.", "-coverprofile=",
                     "-covermode=", "-coverpkg=", "--coverageReporters=", "--coverage-reporter=")
FULL_ROLES = {"test", "full-lint"}
# the leading `NAME=value` words a full run may add before its source's command (they cannot select tests)
FULL_ENV_OK = {"CI", "NO_COLOR", "FORCE_COLOR", "TERM", "PYTHONDONTWRITEBYTECODE", "PYTHONUNBUFFERED", "TZ", "LANG",
               "LC_ALL", "COLUMNS"}
# a variable a runner reads its options or its test selection from: passed into a full run (`--pass-env`) it can
# narrow the run as a flag can (PYTEST_ADDOPTS='-k x', GOFLAGS=-run=X, GTEST_FILTER, MAVEN_OPTS=-Dtest=X…); a name that ends
# in FLAGS/OPTS/OPTIONS counts with or without an underscore before it (GOFLAGS, RUSTFLAGS, JAVA_TOOL_OPTIONS)
RUNNER_OPTION_ENV = re.compile(r"(?i)ADDOPTS|(?:FLAGS|OPTS|OPTIONS)$|(?:^|_)(?:OPTS|OPTIONS|FLAGS|ARGS|ARGUMENTS|FILTER|PATTERN|GREP|ONLY|"
                               r"SKIP|SELECT|SELECTION)(?:_|$)|^(?:TESTS?|SPECS?)$|^TEST_(?:NAMES?|FILES?|PATHS?|"
                               r"PATTERN|CASES?|SUITES?)$|^(?:PYTEST|JEST|VITEST|MOCHA|NEXTEST|GTEST|CTEST|BUN_TEST|"
                               r"CARGO_TEST|RUST_TEST)_")
STANDARD_RUNNERS = [["cargo", "test"], ["npm", "test"], ["pnpm", "test"], ["yarn", "test"], ["pytest"],
                    ["python", "-m", "pytest"], ["python3", "-m", "pytest"], ["go", "test"], ["./gradlew", "test"],
                    ["gradle", "test"], ["mvn", "test"], ["./mvnw", "test"], ["xcodebuild", "test"], ["swift", "test"],
                    ["flutter", "test"], ["dart", "test"], ["dotnet", "test"], ["bundle", "exec", "rspec"], ["rspec"],
                    ["vendor/bin/phpunit"], ["mix", "test"],
                    # check_plan's `cmd_source: default` runners (CMD_DEFAULT)
                    ["python", "-m", "unittest"], ["python3", "-m", "unittest"], ["py.test"], ["cargo", "nextest"],
                    ["node", "--test"], ["bun", "test"], ["deno", "test"], ["sbt", "test"], ["ctest"],
                    ["bazel", "test"], ["bazelisk", "test"], ["maestro", "test"], ["phpunit"]]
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
# store_check.py may end the summary with ` · pre-existing critical (not this diff): <ids>` (group 5;
# `<CODE> <path>:<line>` joined by ", "), findings it does not count in <c>
STORE = re.compile(r"^store:\s*(\d+) critical · (\d+) warn(?: \((\d+) pre-existing\))?\s*· unresolved:\s*(\d+)"
                   r"(?: · pre-existing critical \(not this diff\): (.+?))?\s*$",
                   re.M)
# The journal prefixes the gate reads. Entries come from _journal.journal_entries (an entry opens only at
# column 0 with an optional time stamp before a known prefix; every other line continues the entry above it), so a
# continuation line inside a request, a gate_diagnostic or any other entry never reads as a `decision:`, an
# `unblocked:` or a `spec:` line, and a multi-line `spec:` or `request:` keeps all its lines.
JOURNAL_READ = ("spec", "request", "decision", "guard_pinned", "red_signal_amended", "needs_human", "unblocked",
                "plan_approved", "red_seen", "gate", "rebased")
PERF_NUMBERS = (re.compile(r"\bp50=\S"), re.compile(r"\bp95=\S"), re.compile(r"\bp99=\S"))
# Base and head numbers of a PERF log: `base_p95=12ms` / `head_p95=…`, or a line labelled `base` or `head`
# (one of the two words) holding `p95=…`, `p99=…` or `count=…`; a unit (ns, us, µs, ms, s) is normalised to ms.
# A value runs on over digits, `.`, `,` and `_` (so `1,250` and `120.0.1` are read whole, never cut at
# the first separator); perf_number() then accepts only a plain number or one with `,`/`_` thousands groups of three
PERF_NUM = r"(\d(?:[\d.,_]*\d)?)"
PERF_PAIR = re.compile(r"\b(base|head)[_ ](p95|p99|count)\s*=\s*" + PERF_NUM + r"\s*(ns|us|µs|ms|s)?(?![\w.])", re.I)
PERF_LABEL = re.compile(r"(?i)\b(base|head)\b")
PERF_VALUE = re.compile(r"(?<![\w.])(p95|p99|count)\s*=\s*" + PERF_NUM + r"\s*(ns|us|µs|ms|s)?(?![\w.])", re.I)
PERF_UNIT_MS = {None: 1.0, "": 1.0, "ns": 1e-6, "us": 1e-3, "µs": 1e-3, "ms": 1.0, "s": 1000.0}


def perf_number(text):
    """The float of a PERF value: a plain number (`1250`, `12.5`) or one whose `,` or `_` thousands
    separators sit in groups of three (`1,250`, `1_250_000.5`); None for anything else (`120.0.1`, `1,25`)."""
    if re.fullmatch(r"\d+(?:\.\d+)?", text) or re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", text) or \
            re.fullmatch(r"\d{1,3}(?:_\d{3})+(?:\.\d+)?", text):
        return float(text.replace(",", "").replace("_", ""))
    return None
PERF_BUDGET_PCT = 10            # `perf_budget_pct` of .aas/config, default 10: a head
                                # p95/p99 (or count) more than that many percent above the base blocks the gate
DATA_REHEARSAL_ROWS = 100000    # `data_rehearsal_rows` of .aas/config, default 100000
# A host a test command line names (gate.md step 7): a URL's host, an IPv4 address, or the value of a host flag or a
# *HOST variable; only the loopback and the reserved test names may appear
TEST_HOST = re.compile(r"\b[a-z][a-z0-9+.\-]*://(?:[^@/\s'\"]*@)?(\[[0-9a-f:.]+\]|[^/:\s?#'\"]+)|"
                       r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?![\w.])|"
                       r"(?:--(?:db-|database-|api-)?(?:host|hostname|server|endpoint)|\b\w*HOST)[= ]['\"]?"
                       r"([^\s'\":/]+)", re.I)
LOCAL_HOST = re.compile(r"(?i)^(?:localhost|127(?:\.\d{1,3}){3}|\[?::1\]?|0\.0\.0\.0|.*\.(?:local|test|invalid|"
                        r"localhost))$")
PERF_SAMPLES = 3                # timed samples per side of a PERF comparison (p95, p99)
DATA_ROWS = re.compile(r"(?<![\w.])rows\s*=\s*(\d{1,3}(?:[,_]\d{3})+|\d+)(?![\w.]|[,_]\d)")   # `rows=<n>` of a DATA log
_ROWS_N = r"(\d{1,3}(?:[,_]\d{3})+|\d+)(?![\w.]|[,_]\d)"
# A table-qualified row count of a DATA log: `rows <table>=<n>`, or `table <table> rows=<n>`, `table=<table> …
# rows=<n>`, `<table>: rows=<n>` on one line
DATA_TABLE_ROWS = (re.compile(r"(?<![\w.])rows\s+([A-Za-z_][\w.$\"`]*)\s*=\s*" + _ROWS_N),
                   re.compile(r"(?i)\btable[\s=:]+[\"`]?([A-Za-z_][\w.$]*)[\"`]?\b.*?(?<![\w.])rows\s*=\s*" + _ROWS_N),
                   re.compile(r"^\s*[\"`]?([A-Za-z_][\w.$]*)[\"`]?\s*:\s*rows\s*=\s*" + _ROWS_N, re.M))
# The DB tool's own table of row counts: a `|` header naming a table column and a count column (psql
# pg_stat_user_tables relname | n_live_tup, mysql information_schema TABLE_NAME | TABLE_ROWS …)
DATA_TABLE_COLS = ({"relname", "table_name", "tablename", "table", "name"},
                   {"n_live_tup", "reltuples", "table_rows", "row_count", "rows", "count"})


def data_table_rows(text):
    """[(table, rows)] a DATA log states per table; a bare `rows=<n>` names no table and is not one."""
    out = []
    for line in text.splitlines():
        for rx in DATA_TABLE_ROWS:
            m = rx.search(line)
            if m:
                out.append((m.group(1).strip("\"`"), int(m.group(2).replace(",", "").replace("_", ""))))
                break
    cols = None
    for line in text.splitlines():
        cells = [c.strip().strip("\"`").lower() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cols is None:
            t = next((i for i, c in enumerate(cells) if c in DATA_TABLE_COLS[0]), None)
            n = next((i for i, c in enumerate(cells) if c in DATA_TABLE_COLS[1]), None)
            cols = (t, n) if t is not None and n is not None else None
        elif cols and len(cells) > max(cols) and re.fullmatch(r"\d+(?:\.0+)?", cells[cols[1]]) and \
                re.fullmatch(r"[a-z_][\w.$]*", cells[cols[0]]):
            out.append((cells[cols[0]], int(float(cells[cols[1]]))))
        elif cols and not re.fullmatch(r"[-+\s|]*", line):
            cols = None if "|" not in line else cols
    return out
# The static criticals only a human's closed line sets aside
SET_ASIDE_RULES = ("SEC-001", "SEC-002", "DATA-002", "GUARD-001")
BY_ID = re.compile(r"^(N\d+(?:\s*,\s*N\d+)*)\s+[—–-]+\s+\S")      # unblocked: N<k>[, N<k>…] — <words>


# What a coverage tool prints for a whole run: (tool, pattern; every group a percentage). A --coverage
# percentage counts only when one of these lines, in the out.log of a cmd-* run of this gate, gives the same number.
PCT = r"(\d+(?:\.\d+)?)"
# (tool, pattern, scope). Each pattern's last group is the one figure the receipt may show: the LINES
# column of a whole-run total (never a per-package, per-file, per-target, Functions, Branches or Statements column).
# Only a changed-lines report (diff-cover) has scope "changed"; every other is "whole": printed "of all lines (whole
# run)", whatever the --coverage text says.
COVERAGE_TOOLS = [
    ("diff-cover", re.compile(r"^Coverage: " + PCT + r"%\s*$", re.M), "changed"),
    ("coverage.py", re.compile(r"^TOTAL\s+\d+\s+\d+(?:\s+\d+\s+\d+)?\s+" + PCT + r"%\s*$", re.M), "whole"),
    ("coverage.py", re.compile(r"\bTotal coverage: " + PCT + r"%"), "whole"),
    ("istanbul (nyc, c8, jest, vitest)", re.compile(r"^All files\s*\|\s*[\d.]+\s*\|\s*[\d.]+\s*\|\s*[\d.]+\s*\|\s*" +
                                                    PCT + r"\s*\|", re.M), "whole"),
    ("istanbul (nyc, c8, jest, vitest)", re.compile(r"^Lines\s*:\s*" + PCT + r"%\s*\(\s*\d+/\d+\s*\)", re.M), "whole"),
    ("go tool cover -func", re.compile(r"^total:\s+\(statements\)\s+" + PCT + r"%\s*$", re.M), "whole"),
    # cargo llvm-cov's TOTAL row: Regions, Missed, Cover, Functions, Missed, Executed, Lines, Missed, Cover…: the
    # third percentage is the lines one
    ("cargo llvm-cov", re.compile(r"^TOTAL\s+\d+\s+\d+\s+(?:[\d.]+%|-)\s+\d+\s+\d+\s+(?:[\d.]+%|-)\s+\d+\s+\d+\s+" +
                                  PCT + r"%", re.M), "whole"),
]
# xccov prints one row per target and no total: its row counts as the whole run only when the log has exactly one
XCCOV_ROW = re.compile(r"^\s*(?:\d+\s+)?\S+\.(?:app|xctest|framework|appex|dylib|a)\s+(?:\d+\s+)?" + PCT +
                       r"% \(\d+/\d+\)\s*$", re.M)


# The machine-readable command sources (gate.md step 7). A command a prose file names (CLAUDE.md, AGENTS.md,
# a README) counts only when one of these, read at the base, gives it too.
MACHINE_NAMES = {"package.json", "makefile", "gnumakefile", "justfile", ".justfile", "taskfile.yml", "taskfile.yaml",
                 "taskfile.dist.yml", "taskfile.dist.yaml", "build.gradle", "build.gradle.kts", "pyproject.toml",
                 "tox.ini", "noxfile.py", "cargo.toml", ".gitlab-ci.yml", "azure-pipelines.yml",
                 "bitbucket-pipelines.yml",
                 # The rest of check_plan's CMD_SOURCE_FILES, so a plan's `cmd_source` it accepts
                 # is a source here too; a `--source <file>:<line>` of them still needs that line to give the command
                 "deno.json", "deno.jsonc", "settings.gradle", "settings.gradle.kts", "pom.xml", "build.sbt",
                 "setup.cfg", "pytest.ini", "go.mod", "package.swift", "gemfile", "rakefile", "composer.json",
                 "mix.exs", "pubspec.yaml", "cmakelists.txt", "meson.build", "build.bazel", "module.bazel"}
EXACT_NAMES = {"BUILD", "WORKSPACE", "WORKSPACE.bazel"}     # Bazel: these names exactly (a `docs/build` is prose)
# `--source standard`: the stack default a runner stands for needs that stack's manifest on the base
STANDARD_MANIFEST = [(("cargo",), ["Cargo.toml"]), (("go",), ["go.mod"]), (("swift",), ["Package.swift"]),
                     (("xcodebuild",), ["Package.swift", "*.xcodeproj", "project.pbxproj", "*.xcworkspace"]),
                     (("npm",), ["package.json"]), (("pnpm",), ["package.json"]), (("yarn",), ["package.json"]),
                     (("pytest",), ["pyproject.toml", "setup.cfg", "tox.ini", "pytest.ini", "setup.py", "conftest.py"]),
                     (("python", "-m"), ["pyproject.toml", "setup.cfg", "tox.ini", "pytest.ini", "setup.py",
                                         "conftest.py"]),
                     (("gradlew",), ["build.gradle", "build.gradle.kts"]), (("gradle",), ["build.gradle", "build.gradle.kts"]),
                     (("mvn",), ["pom.xml"]), (("mvnw",), ["pom.xml"]), (("flutter",), ["pubspec.yaml"]),
                     (("dart",), ["pubspec.yaml"]), (("dotnet",), ["*.csproj", "*.fsproj", "*.sln"]),
                     (("bundle",), ["Gemfile"]), (("rspec",), ["Gemfile"]), (("phpunit",), ["composer.json"]),
                     (("mix",), ["mix.exs"]),
                     (("py.test",), ["pyproject.toml", "setup.cfg", "tox.ini", "pytest.ini", "setup.py", "conftest.py"]),
                     (("node",), ["package.json"]), (("bun",), ["package.json", "bunfig.toml"]),
                     (("deno",), ["deno.json", "deno.jsonc"]), (("sbt",), ["build.sbt"]), (("ctest",), ["CMakeLists.txt"]),
                     (("bazel",), ["BUILD", "BUILD.bazel", "MODULE.bazel", "WORKSPACE", "WORKSPACE.bazel"]),
                     (("bazelisk",), ["BUILD", "BUILD.bazel", "MODULE.bazel", "WORKSPACE", "WORKSPACE.bazel"]),
                     (("maestro",), ["*.yaml", "*.yml"]), (("phpunit",), ["composer.json"])]
# python's own options before `-m` (`python3 -B -m unittest`): skipped when matching a standard runner
PY_OPTS = re.compile(r"^-[BdEhiIOPqsSuvVx]+$")


def standard_argv(argv):
    """argv with a python interpreter's own options before `-m` dropped, so `python3 -B -m unittest` is the standard
    `python3 -m unittest` (check_plan's CMD_DEFAULT allows those options too)."""
    if argv and re.fullmatch(r"python[\d.]*", os.path.basename(argv[0])):
        i = 1
        while i < len(argv) and PY_OPTS.match(argv[i]):
            i += 1
        return [argv[0]] + argv[i:]
    return argv


def machine_source(path):
    """True for a machine-readable command source: package.json scripts, a Makefile, justfile or Taskfile
    target, a gradle task, a CI workflow, pyproject, tox, noxfile, Cargo.toml, .autofactory/config.toml, or a
    `gate_cmd:` line of .aas/config."""
    path = os.path.normpath(path).replace(os.sep, "/")
    name = os.path.basename(path).lower()
    return name in MACHINE_NAMES or os.path.basename(path) in EXACT_NAMES or \
        name.endswith((".mk", ".csproj", ".fsproj", ".sln")) or path in (".autofactory/config.toml", ".aas/config") or \
        bool(re.fullmatch(r"(?:.*/)?\.github/workflows/[^/]+\.ya?ml|(?:.*/)?\.circleci/config\.ya?ml", path))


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


def store_surface():
    """The store surfaces of store.md §1 as a list of patterns: store_check.STORE_SURFACE, the one definition (one
    pattern, or a map of platform to pattern); None when store_check.py does not export it."""
    try:
        from store_check import STORE_SURFACE as surface
    except ImportError:
        return None
    rxs = list(surface.values()) if isinstance(surface, dict) else list(surface) \
        if isinstance(surface, (list, tuple)) else [surface]
    return [re.compile(rx) if isinstance(rx, str) else rx for rx in rxs]


def screen_slug(name):
    """The file-name key of a plan `screens[].screen` (any human name), the one definition: runs of characters
    other than word characters and `.` become `-`, ends trimmed (`Settings/Profile` -> `Settings-Profile`, `Sign in
    (modal)` -> `Sign-in-modal`; "" when it holds no such character); ui-<key>-<state>-…png and
    ui-measure-<item>-<key>.log use it."""
    return re.sub(r"[^\w.]+", "-", str(name).strip()).strip("-")


# ---- dependencies: the DEP scan (gate.md step 7, "Dependency audit") and new dependencies ----------------------
# Ecosystem of a manifest or lockfile (basename patterns, fnmatch)
DEP_ECOSYSTEMS = (
    ("npm", ("package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
             "pnpm-workspace.yaml", "bun.lock", "bun.lockb")),
    ("pypi", ("requirements*.txt", "constraints*.txt", "pyproject.toml", "Pipfile", "Pipfile.lock", "poetry.lock",
              "uv.lock", "setup.py", "setup.cfg")),
    ("cargo", ("Cargo.toml", "Cargo.lock")),
    ("go", ("go.mod", "go.sum")),
    ("maven", ("build.gradle", "build.gradle.kts", "*.versions.toml", "pom.xml", "gradle.lockfile", "build.sbt")),
    ("cocoapods", ("Podfile", "Podfile.lock")),
    ("swift", ("Package.swift", "Package.resolved")),
    ("pub", ("pubspec.yaml", "pubspec.lock")),
    ("rubygems", ("Gemfile", "Gemfile.lock", "*.gemspec")),
    ("composer", ("composer.json", "composer.lock")),
    ("nuget", ("*.csproj", "*.fsproj", "*.vbproj", "packages.lock.json", "Directory.Packages.props")),
    ("hex", ("mix.exs", "mix.lock")),
)
# The known JSON scanners: (name, ecosystems or "*" for every one, the argv after any launcher, flags that narrow
# the scan or drop advisories). `run_logged: cmd=` of $EV/prod-DEP-audit[-<eco>].log must be one of them.
DEP_SCANNERS = (
    ("npm audit", {"npm"}, ("npm", "audit"), ("--json",), ("--omit", "--production", "--only", "--prod")),
    ("pnpm audit", {"npm"}, ("pnpm", "audit"), ("--json",), ("--prod", "-P", "--dev", "-D", "--ignore",
                                                                "--ignore-unfixable")),
    ("yarn npm audit", {"npm"}, ("yarn", "npm", "audit"), ("--json",), ("--environment", "--exclude", "--ignore")),
    ("yarn audit", {"npm"}, ("yarn", "audit"), ("--json",), ("--groups",)),
    ("pip-audit", {"pypi"}, ("pip-audit",), ("-f json",), ("--ignore-vuln",)),
    ("osv-scanner", "*", ("osv-scanner",), ("--format json",), ("--config",)),
    ("cargo audit", {"cargo"}, ("cargo", "audit"), ("--json",), ("--ignore",)),
    ("govulncheck", {"go"}, ("govulncheck",), ("-json|-format json",), ()),
    ("bundle-audit", {"rubygems"}, ("bundle-audit", "check"), ("--format json",), ("--ignore",)),
    ("composer audit", {"composer"}, ("composer", "audit"), ("--format json",), ("--ignore-severity",
                                                                               "--no-dev", "--abandoned")),
    ("dotnet list package", {"nuget"}, ("dotnet", "list", "package"), ("--vulnerable", "--format json"), ()),
)
# The known licence tools: (name, ecosystems, argv after any launcher, required flags, how its output is read:
# "json" a parsed licence list, "exit" its exit code alone)
DEP_LICENCE_TOOLS = (
    ("license-checker", {"npm"}, ("license-checker",), ("--json",), "json"),
    ("license-checker-rseidelsohn", {"npm"}, ("license-checker-rseidelsohn",), ("--json",), "json"),
    ("pip-licenses", {"pypi"}, ("pip-licenses",), ("-f json",), "json"),
    ("cargo deny", {"cargo"}, ("cargo", "deny"), ("licenses",), "exit"),
    ("go-licenses", {"go"}, ("go-licenses",), (), "csv"),
    ("license_finder", "*", ("license_finder",), (), "exit"),
    ("composer licenses", {"composer"}, ("composer", "licenses"), ("--format json",), "json"),
)
# One leading launcher may come before the tool (`npx license-checker`, `python3 -m pip_audit`)
DEP_LAUNCHERS = (("npx", "--yes"), ("npx",), ("pnpm", "dlx"), ("pnpm", "exec"), ("yarn", "dlx"), ("bunx",),
                 ("uvx",), ("pipx", "run"), ("bundle", "exec"), ("python3", "-m"), ("python", "-m"))
COPYLEFT = re.compile(r"\b(?:A?GPL|LGPL|SSPL|EUPL|OSL|CC-BY-SA|CC-BY-NC|Commons Clause|BUSL|UNKNOWN|UNLICENSED|"
                      r"Custom|SEE LICEN[CS]E IN)\b", re.I)
DEP_SEVERITY = {"critical": "critical", "high": "high", "moderate": "moderate", "medium": "moderate",
                "low": "low", "info": "low", "none": "low"}


def dep_ecosystem(path):
    """The ecosystem of a manifest or lockfile path, or None."""
    base = os.path.basename(path)
    return next((eco for eco, globs in DEP_ECOSYSTEMS if any(fnmatch.fnmatchcase(base, g) for g in globs)), None)


def dep_tool(argv, table):
    """(entry of `table`, argv after the launcher) when `argv` runs one of its tools with its required flags, else
    (None, reason). A required flag `-f json` matches `-f json`, `-fjson`, `--format json` and `--format=json`; `a|b`
    is either."""
    argv = [a for a in argv]
    for launcher in DEP_LAUNCHERS:
        if [os.path.basename(a) for a in argv[:len(launcher)]] == list(launcher):
            argv = argv[len(launcher):]
            break
    if argv:
        argv = [os.path.basename(argv[0]).replace("pip_audit", "pip-audit")] + argv[1:]
    words = []
    for a in argv:
        words += a.split("=", 1) if a.startswith("-") and "=" in a else [a]
    for entry in table:
        prog = entry[2]
        if tuple(words[:len(prog)]) != prog and not (prog[0] == "cargo" and words[:1] == [f"cargo-{prog[1]}"]
                                                     and words[1:2] == [prog[1]]):
            continue
        joined = " " + " ".join(words) + " "
        for flag in entry[3]:
            forms = set()
            for alt in flag.split("|"):
                forms.add(alt)
                if alt.startswith("-f ") or alt.startswith("--format "):
                    value = alt.split(" ", 1)[1]
                    forms |= {f"-f {value}", f"--format {value}", f"-f{value}"}
            if not any(f" {f} " in joined for f in forms):
                return None, f"{entry[0]} without {flag}"
        return entry, words
    return None, "not a known tool"


def dep_json_docs(text):
    """Every JSON object or list in a log (the run_logged lines and anything that is not JSON skipped)."""
    text = "\n".join(l for l in text.splitlines() if not l.startswith("run_logged:"))
    docs, i, decoder = [], 0, json.JSONDecoder()
    while True:
        m = re.compile(r"^[ \t]*[\[{]", re.M).search(text, i)
        if not m:
            return docs
        start = m.end() - 1
        try:
            doc, end = decoder.raw_decode(text, start)
        except ValueError:
            i = start + 1
            continue
        docs.append(doc)
        i = end


def dep_name(name, eco=None):
    name = str(name or "").strip().lower()
    return re.sub(r"[-_.]+", "-", name) if eco == "pypi" else name


def dep_advisories(tool, docs):
    """[(package, severity)] from a scanner's JSON (severity critical, high, moderate, low or unrated), None when the
    report has none of its shapes, or a str naming an error the scanner reported."""
    found, shaped = [], False

    def sev(value):
        value = str(value or "").strip().lower()
        if re.fullmatch(r"\d+(?:\.\d+)?", value):
            score = float(value)
            return "critical" if score >= 9 else "high" if score >= 7 else "moderate" if score >= 4 else "low"
        return DEP_SEVERITY.get(value, "unrated")
    for doc in docs:
        if isinstance(doc, dict) and isinstance(doc.get("error"), (dict, str)) and len(doc) <= 2:
            err = doc["error"]
            return "the scanner reported an error: " + str(err.get("summary") or err.get("code") or err
                                                           if isinstance(err, dict) else err)[:160]
        if tool in ("npm audit", "pnpm audit", "yarn npm audit") and isinstance(doc, dict):
            if isinstance(doc.get("vulnerabilities"), dict) and "auditReportVersion" in doc:
                shaped = True
                found += [(v.get("name") or k, sev(v.get("severity"))) for k, v in doc["vulnerabilities"].items()
                          if isinstance(v, dict)]
            elif isinstance(doc.get("advisories"), dict):
                shaped = True
                found += [(a.get("module_name"), sev(a.get("severity"))) for a in doc["advisories"].values()
                          if isinstance(a, dict)]
            elif isinstance(doc.get("children"), dict) and "value" in doc:       # yarn 4: one object per advisory
                shaped = True
                found.append((doc["value"], sev(doc["children"].get("Severity"))))
        elif tool == "yarn audit" and isinstance(doc, dict):
            if doc.get("type") == "auditAdvisory" and isinstance(doc.get("data"), dict):
                adv = doc["data"].get("advisory") or {}
                found.append((adv.get("module_name"), sev(adv.get("severity"))))
            if doc.get("type") in ("auditAdvisory", "auditSummary"):
                shaped = True
        elif tool == "pip-audit" and isinstance(doc, dict) and isinstance(doc.get("dependencies"), list):
            shaped = True
            for d in doc["dependencies"]:
                if isinstance(d, dict):
                    found += [(d.get("name"), sev(v.get("severity") if isinstance(v, dict) else None))
                              for v in d.get("vulns") or []]
        elif tool == "osv-scanner" and isinstance(doc, dict) and isinstance(doc.get("results"), list):
            shaped = True
            for r in doc["results"]:
                for p in (r.get("packages") or []) if isinstance(r, dict) else []:
                    if not isinstance(p, dict):
                        continue
                    name = (p.get("package") or {}).get("name")
                    groups = [g for g in p.get("groups") or [] if isinstance(g, dict)]
                    if groups:
                        found += [(name, sev(g.get("max_severity"))) for g in groups]
                    else:
                        found += [(name, sev((v.get("database_specific") or {}).get("severity")))
                                  for v in p.get("vulnerabilities") or [] if isinstance(v, dict)]
        elif tool == "cargo audit" and isinstance(doc, dict) and isinstance(doc.get("vulnerabilities"), dict):
            shaped = True
            for v in doc["vulnerabilities"].get("list") or []:
                if isinstance(v, dict):
                    adv = v.get("advisory") or {}
                    found.append(((v.get("package") or {}).get("name") or adv.get("package"),
                                  sev(adv.get("severity"))))
        elif tool == "govulncheck" and isinstance(doc, dict):
            if "config" in doc or "progress" in doc or "osv" in doc:
                shaped = True
            finding = doc.get("finding")
            if isinstance(finding, dict):
                shaped = True
                trace = [t for t in finding.get("trace") or [] if isinstance(t, dict)]
                found.append((trace[0].get("module") if trace else finding.get("osv"), "unrated"))
        elif tool == "bundle-audit" and isinstance(doc, dict) and isinstance(doc.get("results"), list):
            shaped = True
            found += [((r.get("gem") or {}).get("name"), sev((r.get("advisory") or {}).get("criticality")))
                      for r in doc["results"] if isinstance(r, dict)]
        elif tool == "composer audit" and isinstance(doc, dict) and isinstance(doc.get("advisories"), (dict, list)):
            shaped = True
            groups = doc["advisories"].items() if isinstance(doc["advisories"], dict) else []
            for name, advs in groups:
                found += [(name, sev(a.get("severity"))) for a in advs or [] if isinstance(a, dict)]
        elif tool == "dotnet list package" and isinstance(doc, dict) and isinstance(doc.get("projects"), list):
            shaped = True
            for proj in doc["projects"]:
                for fw in (proj.get("frameworks") or []) if isinstance(proj, dict) else []:
                    for key in ("topLevelPackages", "transitivePackages"):
                        for p in (fw.get(key) or []) if isinstance(fw, dict) else []:
                            if isinstance(p, dict):
                                found += [(p.get("id"), sev(v.get("severity"))) for v in p.get("vulnerabilities") or []
                                          if isinstance(v, dict)]
    if tool == "govulncheck":       # one advisory per (osv, module); a finding repeats per call site
        found = list(dict.fromkeys(found))
    return found if shaped else None


def dep_licences(tool, docs, text):
    """{package: licence text} from a licence tool's output, None when it has none of the tool's shapes."""
    out = {}
    if tool.startswith("license-checker"):
        doc = next((d for d in docs if isinstance(d, dict) and all(isinstance(v, dict) for v in d.values())), None)
        if doc is None:
            return None
        for key, v in doc.items():
            lic = v.get("licenses")
            out[key.rpartition("@")[0] or key] = ", ".join(lic) if isinstance(lic, list) else str(lic or "")
    elif tool == "pip-licenses":
        doc = next((d for d in docs if isinstance(d, list) and all(isinstance(x, dict) for x in d)), None)
        if doc is None:
            return None
        out = {str(x.get("Name")): str(x.get("License") or "") for x in doc}
    elif tool == "composer licenses":
        doc = next((d for d in docs if isinstance(d, dict) and isinstance(d.get("dependencies"), dict)), None)
        if doc is None:
            return None
        for name, v in doc["dependencies"].items():
            lic = v.get("license") if isinstance(v, dict) else None
            out[name] = ", ".join(lic) if isinstance(lic, list) else str(lic or "")
    elif tool == "go-licenses":                     # `go-licenses report`: module,url,licence per line
        for line in text.splitlines():
            cells = line.split(",")
            if len(cells) == 3 and not line.startswith("run_logged:"):
                out[cells[0].strip()] = cells[2].strip()
        if not out and re.search(r"\breport\b", text):
            return None
    return out


def dep_majors(spec):
    """The breaking-change key of a version spec (`^1.2.3` -> (1,), `0.4` -> (0, 4), `0.0.3` -> (0, 0, 3)), and the
    version text it was read from; (None, "") when the spec names no version."""
    m = re.search(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(spec or ""))
    if not m:
        return None, ""
    parts = [int(p) for p in m.groups() if p is not None]
    key = []
    for p in parts:
        key.append(p)
        if p:
            break
    return tuple(key), m.group(0)


def toml_sections(text):
    """[(section name, {key: raw value text})] of a TOML file, read line by line (multi-line arrays and inline
    tables joined): enough for dependency tables, never a full TOML parser."""
    out, name, table, buf, key = [], "", {}, None, None
    for raw in text.splitlines():
        line = re.sub(r"(?<![\"'\w])#.*$", "", raw).rstrip() if '"' not in raw and "'" not in raw else raw.rstrip()
        if buf is not None:
            buf += " " + line.strip()
            if buf.count("[") - buf.count("]") <= 0 and buf.count("{") - buf.count("}") <= 0:
                table[key], buf = buf, None
            continue
        m = re.match(r"^\s*\[\[?\s*([^\]]+?)\s*\]\]?\s*$", line)
        if m:
            out.append((name, table))
            name, table = m.group(1).strip(), {}
            continue
        m = re.match(r"^\s*(\"[^\"]+\"|'[^']+'|[\w.\-]+)\s*=\s*(.*)$", line)
        if m:
            key, value = m.group(1).strip("\"'"), m.group(2).strip()
            if value.count("[") > value.count("]") or value.count("{") > value.count("}"):
                buf = value
            else:
                table[key] = value
    out.append((name, table))
    return out


def toml_string(value):
    m = re.match(r"""^\s*["']([^"']*)["']""", value or "")
    return m.group(1) if m else None


def pep508(item):
    """(name, version spec) of a PEP 508 requirement string."""
    m = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9._\-]*)\s*(?:\[[^\]]*\])?\s*(.*)$", item)
    return (m.group(1), m.group(2).split(";")[0].strip()) if m else (None, "")


# The manifests manifest_versions reads (I3's list); another manifest's change counts as unreadable
MANIFEST_READ = ("package.json", "composer.json", "requirements*.txt", "constraints*.txt", "pyproject.toml", "Pipfile",
                 "Cargo.toml", "*.versions.toml", "go.mod", "build.gradle", "build.gradle.kts", "Podfile", "Gemfile",
                 "Package.swift", "pubspec.yaml")


def manifest_versions(path, text):
    """{package: version spec} declared by a manifest (I3's list), {} for a file it does not read, None when the
    file is one it reads but does not parse."""
    base = os.path.basename(path)
    out = {}
    try:
        if base == "package.json":
            data = json.loads(text or "{}")
            for key in ("dependencies", "devDependencies", "optionalDependencies"):
                for name, spec in (data.get(key) or {}).items():
                    out[name] = str(spec)
        elif base == "composer.json":
            data = json.loads(text or "{}")
            for key in ("require", "require-dev"):
                for name, spec in (data.get(key) or {}).items():
                    if "/" in name:                     # php and ext-* are platform requirements
                        out[name.lower()] = str(spec)
        elif fnmatch.fnmatchcase(base, "requirements*.txt") or fnmatch.fnmatchcase(base, "constraints*.txt"):
            for line in text.splitlines():
                line = line.split(" #")[0].strip()
                if line and not line.startswith(("#", "-")):
                    name, spec = pep508(line)
                    if name:
                        out[dep_name(name, "pypi")] = spec
        elif base in ("pyproject.toml", "Pipfile", "Cargo.toml") or base.endswith(".versions.toml"):
            sections = toml_sections(text)
            refs = {k: toml_string(v) or "" for n, t in sections if n == "versions" for k, v in t.items()}
            for name, table in sections:
                if base == "pyproject.toml" and name in ("project", "project.optional-dependencies",
                                                         "dependency-groups"):
                    keys = ["dependencies"] if name == "project" else list(table)
                    for k in keys:
                        for item in re.findall(r"""["']([^"']+)["']""", table.get(k, "")):
                            n, spec = pep508(item)
                            if n:
                                out[dep_name(n, "pypi")] = spec
                elif (base == "pyproject.toml" and re.fullmatch(r"tool\.poetry\.(?:group\.[\w.\-]+\.)?"
                                                                r"(?:dev-)?dependencies", name)) or \
                        (base == "Pipfile" and name in ("packages", "dev-packages")) or \
                        (base == "Cargo.toml" and re.fullmatch(r"(?:target\..+\.|workspace\.)?(?:dev-|build-)?"
                                                               r"dependencies", name)):
                    for k, v in table.items():
                        if k == "python":
                            continue
                        spec = toml_string(v)
                        if spec is None:
                            m = re.search(r"""\bversion\s*=\s*["']([^"']*)["']""", v)
                            spec = m.group(1) if m else v
                        out[dep_name(k, "pypi") if base != "Cargo.toml" else k] = spec
                elif base.endswith(".versions.toml") and name in ("libraries", "plugins"):
                    for k, v in table.items():
                        whole = toml_string(v)
                        if whole is not None:
                            mod, _, ver = whole.rpartition(":")
                            out[mod or whole] = ver
                            continue
                        mod = re.search(r"""\b(?:module|id)\s*=\s*["']([^"']+)["']""", v)
                        grp = re.search(r"""\bgroup\s*=\s*["']([^"']+)["'].*?\bname\s*=\s*["']([^"']+)["']""", v)
                        ver = re.search(r"""\bversion\s*=\s*["']([^"']+)["']""", v)
                        ref = re.search(r"""\bversion\.ref\s*=\s*["']([^"']+)["']""", v) or \
                            re.search(r"""\bversion\s*=\s*\{\s*ref\s*=\s*["']([^"']+)["']""", v)
                        key = mod.group(1) if mod else f"{grp.group(1)}:{grp.group(2)}" if grp else k
                        out[key] = ver.group(1) if ver else refs.get(ref.group(1), "") if ref else ""
        elif base == "go.mod":
            block = False
            for line in text.splitlines():
                line = line.split("//")[0].strip()
                if re.match(r"^require\s*\($", line):
                    block = True
                    continue
                if block and line == ")":
                    block = False
                    continue
                m = re.match(r"^(?:require\s+)?(\S+)\s+(v\S+)$", line) if block or line.startswith("require ") \
                    else None
                if m:
                    out[m.group(1)] = m.group(2)
        elif base in ("build.gradle", "build.gradle.kts"):
            for m in re.finditer(r"""\b\w*(?:[Ii]mplementation|[Aa]pi|[Cc]ompileOnly|[Rr]untimeOnly|kapt|ksp|"""
                                 r"""annotationProcessor|classpath)\s*\(?\s*["']([\w.\-]+:[\w.\-]+)(?::([^"'@]+))?""",
                                 text):
                out[m.group(1)] = m.group(2) or ""
        elif base == "Podfile":
            for m in re.finditer(r"""^\s*pod\s+["']([^"']+)["'](?:\s*,\s*["']([^"']+)["'])?""", text, re.M):
                out[m.group(1)] = m.group(2) or ""
        elif base == "Gemfile":
            for m in re.finditer(r"""^\s*gem\s+["']([^"']+)["'](?:\s*,\s*["']([^"']+)["'])?""", text, re.M):
                out[m.group(1)] = m.group(2) or ""
        elif base == "Package.swift":
            for m in re.finditer(r"""\.package\s*\(\s*(?:name\s*:\s*"[^"]*"\s*,\s*)?(?:url|path|id)\s*:\s*"([^"]+)"\s*,"""
                                 r"""\s*(?:from\s*:\s*|exact\s*:\s*|\.upToNextM\w+\s*\(\s*from\s*:\s*|"""
                                 r"""\.exact\s*\(\s*|branch\s*:\s*|revision\s*:\s*)?"([^"]*)\"""", text):
                out[re.sub(r"\.git$", "", m.group(1)).rstrip("/").rsplit("/", 1)[-1].lower()] = m.group(2)
        elif base == "pubspec.yaml":
            section = None
            for line in text.splitlines():
                if re.match(r"^\S", line):
                    section = line.split(":")[0].strip()
                    continue
                m = re.match(r"^  ([A-Za-z_][\w]*)\s*:\s*(.*)$", line)
                if m and section in ("dependencies", "dev_dependencies"):
                    out[m.group(1)] = m.group(2).strip().strip("\"'")
                m = re.match(r"^    version\s*:\s*(.+)$", line)
                if m and section in ("dependencies", "dev_dependencies") and out:
                    out[list(out)[-1]] = m.group(1).strip().strip("\"'")
        else:
            return {}
    except (ValueError, AttributeError, TypeError):
        return None
    return out


def lock_versions(path, text):
    """{package: version} a lockfile resolves, None for a lockfile it does not read (then every advisory counts)."""
    base = os.path.basename(path)
    out = {}
    try:
        if base in ("package-lock.json", "npm-shrinkwrap.json"):
            data = json.loads(text or "{}")
            for key, v in (data.get("packages") or {}).items():
                if key and isinstance(v, dict):
                    out[key.rpartition("node_modules/")[2]] = str(v.get("version"))
            for key, v in (data.get("dependencies") or {}).items():
                if isinstance(v, dict):
                    out.setdefault(key, str(v.get("version")))
        elif base == "yarn.lock":
            name = None
            for line in text.splitlines():
                m = re.match(r'^"?(@?[^@\s"]+)@', line)
                if m and not line.startswith(" "):
                    name = m.group(1)
                m = re.match(r'^\s+version:?\s+"?([^"\s]+)"?', line)
                if m and name:
                    out[name] = m.group(1)
        elif base == "pnpm-lock.yaml":
            for m in re.finditer(r"^\s{2}'?/?(@?[^@\s'/][^@\s']*)@([^\s:'(]+)", text, re.M):
                out[m.group(1)] = m.group(2)
        elif base in ("Cargo.lock", "poetry.lock", "uv.lock"):
            eco = None if base == "Cargo.lock" else "pypi"
            for name, table in toml_sections(text):
                if name == "package" and "name" in table:
                    out[dep_name(toml_string(table["name"]), eco)] = toml_string(table.get("version", "")) or ""
        elif base == "go.sum":
            for line in text.splitlines():
                cells = line.split()
                if len(cells) >= 2:
                    out[cells[0]] = cells[1].split("/")[0]
        elif base in ("Gemfile.lock", "Podfile.lock"):
            for m in re.finditer(r"^\s{4}-?\s*\"?([^\s(\"]+) \(([^)=<>~ ]+)\)", text, re.M):
                out[m.group(1)] = m.group(2)
        elif base == "Pipfile.lock":
            data = json.loads(text or "{}")
            for group in ("default", "develop"):
                for name, v in (data.get(group) or {}).items():
                    out[dep_name(name, "pypi")] = str((v or {}).get("version", "")).lstrip("=")
        elif base == "composer.lock":
            data = json.loads(text or "{}")
            for group in ("packages", "packages-dev"):
                for p in data.get(group) or []:
                    out[str(p.get("name")).lower()] = str(p.get("version"))
        elif base == "pubspec.lock":
            name = None
            for line in text.splitlines():
                m = re.match(r"^  ([\w]+):\s*$", line)
                if m:
                    name = m.group(1)
                m = re.match(r'^    version:\s*"?([^"\s]+)"?', line)
                if m and name:
                    out[name] = m.group(1)
        elif base == "Package.resolved":
            data = json.loads(text or "{}")
            pins = data.get("pins") or (data.get("object") or {}).get("pins") or []
            for p in pins:
                name = p.get("identity") or p.get("package") or ""
                out[str(name).lower()] = str((p.get("state") or {}).get("version") or (p.get("state") or {}).get(
                    "revision"))
        elif base == "gradle.lockfile":
            for line in text.splitlines():
                m = re.match(r"^([\w.\-]+:[\w.\-]+):([^=]+)=", line)
                if m:
                    out[m.group(1)] = m.group(2)
        else:
            return None
    except (ValueError, AttributeError, TypeError):
        return None
    return out


def dep_commands(root, paths):
    """The DEP runs next_step.py makes for the changed manifest and lockfile `paths` of the worktree `root`:
    [{"log": file name in $EV, "argv": [...] or None, "cwd": directory relative to root, "text": why}]. A run with
    argv is made as `run_logged.py run --clean-env … -- <argv> > "$EV/<log>" 2>&1` from <root>/<cwd>; one with argv
    None is a file written with `text` (no tool for that ecosystem). A tool that is not installed needs no special
    case: its log exits 127 and the gate reads it as unavailable."""
    ecos = {}
    for p in paths:
        eco = dep_ecosystem(p)
        if eco:
            ecos.setdefault(eco, []).append(p)
    out, osv, unlicensed = [], [], []
    files = lambda eco: {os.path.basename(p) for p in ecos[eco]}             # noqa: E731
    cwd = lambda eco: os.path.dirname(sorted(ecos[eco], key=len)[0])       # noqa: E731
    for eco in sorted(ecos):
        argv = None
        if eco == "npm":
            has = lambda name: name in files(eco) or os.path.isfile(os.path.join(root, cwd(eco), name))  # noqa
            if has("pnpm-lock.yaml"):
                argv = ["pnpm", "audit", "--json"]
            elif has("yarn.lock"):
                argv = ["yarn", "npm", "audit", "--json", "--recursive"] if has(".yarnrc.yml") else \
                    ["yarn", "audit", "--json"]
            else:
                argv = ["npm", "audit", "--json"]
        elif eco == "pypi":
            reqs = sorted(p for p in ecos[eco] if fnmatch.fnmatchcase(os.path.basename(p), "requirements*.txt"))
            if reqs:
                argv = ["pip-audit", "-f", "json"] + [a for r in reqs for a in ("-r", os.path.relpath(r, cwd(eco)))]
        elif eco == "cargo":
            argv = ["cargo", "audit", "--json"]
        elif eco == "go":
            argv = ["govulncheck", "-json", "./..."]
        elif eco == "rubygems":
            argv = ["bundle-audit", "check", "--format", "json"]
        elif eco == "composer":
            argv = ["composer", "audit", "--format=json"]
        elif eco == "nuget":
            argv = ["dotnet", "list", "package", "--vulnerable", "--include-transitive", "--format", "json"]
        if argv is None:
            osv.append(eco)
        else:
            out.append({"log": "prod-DEP-audit.log" if not out else f"prod-DEP-audit-{eco}.log", "argv": argv,
                        "cwd": cwd(eco), "text": f"dependency audit for {eco}"})
        lic = {"npm": ["license-checker", "--json"], "pypi": ["pip-licenses", "--format=json"],
               "cargo": ["cargo", "deny", "check", "licenses"], "go": ["go-licenses", "report", "./..."],
               "rubygems": ["license_finder"], "composer": ["composer", "licenses", "--format=json"]}.get(eco)
        if lic:
            n = sum(1 for o in out if o["log"].startswith("prod-DEP-licence"))
            out.append({"log": "prod-DEP-licence.log" if not n else f"prod-DEP-licence-{eco}.log", "argv": lic,
                        "cwd": cwd(eco), "text": f"licence check for {eco}"})
        else:
            unlicensed.append(eco)
    if osv:
        out.append({"log": "prod-DEP-audit.log" if not any(o["log"].startswith("prod-DEP-audit") for o in out)
                    else "prod-DEP-audit-osv.log", "argv": ["osv-scanner", "--format", "json", "-r", "."],
                    "cwd": "", "text": "dependency audit for " + ", ".join(osv)})
    if unlicensed:
        out.append({"log": "prod-DEP-licence-unavailable.log", "argv": None, "cwd": "",
                    "text": "no licence tool for " + ", ".join(unlicensed) + " — a human reviews the licences of "
                            "the changed packages"})
    return out


class BadInput(Exception):
    pass


def git(*args, check=True):
    proc = subprocess.run(["git", *args], capture_output=True)
    if check and proc.returncode:
        raise BadInput(f"git {' '.join(args[:3])} failed: {proc.stderr.decode('utf-8', 'replace').strip()}")
    return proc.stdout.decode("utf-8", "surrogateescape")


def approval_form(text):
    """True when `text` (a whole `unblocked:` entry) is exactly an approval form, by build_prompt.is_approval,
    the one definition every script uses. build_prompt.py missing beside this script is bad input (exit 2): no
    set-aside is ever read without it."""
    try:
        import build_prompt  # noqa: E402
        check = build_prompt.is_approval
    except (ImportError, AttributeError) as err:
        raise BadInput(f"build_prompt.py offers no is_approval() beside gate_receipt.py ({err}): an approval cannot "
                       "be read")
    return bool(text) and bool(check(text))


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
    return os.path.basename(path) in LOCKFILES or path.endswith(".lock") or \
        bool(getattr(lf, "is_lockfile", lambda _p: False)(path))


def static_check_module():
    """static_check.py, imported on first use (its comment and string reading); None when it does not import."""
    try:
        import static_check
        return static_check
    except Exception:                 # noqa: BLE001 — a broken import must not crash the receipt
        return None


def lf_comment(text):
    """True when the line holds nothing but a comment (static_check.is_comment)."""
    sc = static_check_module()
    return sc.is_comment(text) if sc else bool(re.match(r"\s*(?://|#|/\*|\*|--\s|<!--)", text))


MARKUP = (".xml", ".plist", ".html", ".htm", ".xhtml", ".svg")


def strip_comments(path, text):
    """`text` without its comments, its string literals kept: static_check.code_only's reading of quotes and comment
    markers (`//`, `/* */`, `#` in hash-comment languages), plus `<!-- -->`; in markup only `<!-- -->` is a comment.
    None when static_check.py does not import."""
    sc = static_check_module()
    if sc is None:
        return None
    if sc.is_comment(text):
        return ""
    markup = path.lower().endswith(MARKUP)
    single, hash_line = path.endswith(sc.SINGLE_QUOTE_STRING), path.endswith(sc.HASH_LINE)
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("<!--", i):
            j = text.find("-->", i + 4)
            i = n if j < 0 else j + 3
            continue
        if not markup and ((text.startswith("//", i) and not hash_line) or (c == "#" and hash_line)):
            break
        if not markup and text.startswith("/*", i) and not hash_line:
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
            continue
        if c == '"' or (c == "`" and not markup) or (c == "'" and (single or markup)):
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" and not markup else 1
            j = min(j + 1, n)
            out.append(text[i:j])
            i = j
            continue
        out.append(c)
        i += 1
    return "".join(out)


def is_production(path, production_paths):
    if path in production_paths:
        return True
    name = os.path.basename(path).lower()
    return not (lf.is_test(path) or is_doc(path) or is_lockfile(path) or name in NEUTRAL)


def yaml_code(text):
    """YAML text without comments: a `#` at the line start or after whitespace, outside quotes."""
    out = []
    for line in text.splitlines():
        quote, cut = None, len(line)
        for i, ch in enumerate(line):
            if quote:
                if ch == quote:
                    quote = None
            elif ch in "'\"":
                quote = ch
            elif ch == "#" and (i == 0 or line[i - 1].isspace()):
                cut = i
                break
        out.append(line[:cut])
    return "\n".join(out)


def flag_values(args, flags):
    """The values of each flag in `flags`, given as `<flag> <value>` or `<flag>=<value>`."""
    out = []
    for i, a in enumerate(args):
        for flag in flags:
            if a == flag and i + 1 < len(args):
                out.append(args[i + 1])
            elif a.startswith(flag + "="):
                out.append(a.split("=", 1)[1])
    return out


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


def leading_env(cmd):
    """The leading `NAME=value` words of a command as it runs (inside `sh -c '…'`, after `env`), in order."""
    try:
        argv = shlex.split(cmd)
    except ValueError:
        return []
    if len(argv) >= 3 and os.path.basename(argv[0]) in ("sh", "bash", "zsh", "dash") and argv[1] in ("-c", "-ec", "-lc"):
        return leading_env(argv[2])
    out = []
    while argv and re.match(r"^[A-Za-z_]\w*=", argv[0]):
        out.append(argv[0])
        argv = argv[1:]
    if argv and os.path.basename(argv[0]) == "env":
        out += leading_env(shlex.join(argv[1:]))
    return out


def full_extra(program, extra):
    """The words of `extra` (what a command adds after its source's command) that may narrow a full run:
    every word that is not a verbose, cache-bust, no-color, coverage or widening flag (FULL_EXTRA_OK,
    FULL_EXTRA_PREFIX), a known flag with its value (FULL_EXTRA_PAIRS) or a bare `--` before such words. `[]` when the
    run stays full."""
    pairs = FULL_EXTRA_PAIRS["*"] | FULL_EXTRA_PAIRS.get(os.path.basename(program), set())
    checked = FULL_EXTRA_CHECKED.get(os.path.basename(program), {})
    bad, i = [], 0
    while i < len(extra):
        word = extra[i]
        if word in FULL_EXTRA_OK or word == "--" or word.startswith(FULL_EXTRA_PREFIX):
            i += 1
            continue
        flag, eq, value = word.partition("=")
        if eq and flag in checked and checked[flag](value):
            i += 1
            continue
        if word in checked and i + 1 < len(extra) and checked[word](extra[i + 1]):
            i += 2
            continue
        if eq and any(f == flag and v in (None, value) for f, v in pairs):
            i += 1
            continue
        if i + 1 < len(extra) and any(f == word and v in (None, extra[i + 1]) for f, v in pairs):
            i += 2
            continue
        bad.append(word)
        i += 1
    return bad


XML_DTD = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)", re.I)


def report_cases(path):
    """The <testcase> elements of the JUnit XML report `path`. A report that declares a DTD or an entity
    (`<!DOCTYPE`, `<!ENTITY`) is refused before any parse: an entity can multiply the test cases or stall the parse
    (/usr/bin/python3 3.9 expands it in full). Raises ValueError with the reason; ET.ParseError/OSError pass up."""
    with open(path, "rb") as f:
        data = f.read()
    if XML_DTD.search(data):
        raise ValueError("declares a DTD or an entity (<!DOCTYPE/<!ENTITY): not read")
    return [e for e in ET.fromstring(data).iter() if e.tag == "testcase"]


def same_program(ran, named):
    """`.venv/bin/pytest` runs `pytest`; `python3` runs `python`."""
    def norm(tok):
        return re.sub(r"^(python|pip)[\d.]*$", r"\1", os.path.basename(tok))
    return norm(ran) == norm(named)


CI_FILE = re.compile(r"(?:^|/)(?:\.github/workflows/[^/]+\.ya?ml|\.gitlab-ci\.yml|\.circleci/config\.ya?ml|"
                     r"azure-pipelines\.yml|bitbucket-pipelines\.yml)$")
CI_KEY = re.compile(r"^(\s*)(?:-\s+)?(run|script|before_script|after_script|command|commands|cmd)\s*:\s*(.*?)\s*$")
JSON_SCRIPTS = {"package.json": "scripts", "composer.json": "scripts", "deno.json": "tasks", "deno.jsonc": "tasks"}


def strip_comment(text, marks=("#",)):
    """`text` without a trailing comment that starts outside quotes (a mark at the start or after a space)."""
    quote = None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote and text[i - 1] != "\\":
                quote = None
        elif ch in "\"'`":
            quote = ch
        elif any(text.startswith(m, i) for m in marks) and (i == 0 or text[i - 1] in " \t"):
            return text[:i].rstrip()
    return text


def definition_lines(path, lines):
    """{line number: text} of the lines of a machine-readable source that define a command: never a
    comment; in package.json/composer.json only the `scripts` object (deno.json `tasks`), so a `description`
    string backs nothing; in a CI file only `run:`/`script:`/`command:` values and the block or list under them;
    elsewhere every line with its comment removed."""
    name = os.path.basename(path).lower()
    norm = os.path.normpath(path).replace(os.sep, "/")
    out = {}
    if name in JSON_SCRIPTS:
        depth, inside = 0, None
        for n, line in enumerate(lines, 1):
            if inside is None and re.match(r'^\s*"' + JSON_SCRIPTS[name] + r'"\s*:\s*\{', line):
                inside = depth + 1
                if "}" in line.split("{", 1)[1]:
                    out[n] = line.split("{", 1)[1]
                    inside = None
                depth += line.count("{") - line.count("}")
                continue
            if inside is not None and depth == inside and re.match(r'^\s*"', line):
                out[n] = line
            depth += line.count("{") - line.count("}")
            if inside is not None and depth < inside:
                inside = None
        return out
    if CI_FILE.search(norm):
        block = None                    # indent of the key whose block (`|`, `>`, a list) we are in
        for n, line in enumerate(lines, 1):
            bare = strip_comment(line)
            if not bare.strip():
                continue
            indent = len(line) - len(line.lstrip())
            if block is not None and indent > block:
                out[n] = re.sub(r"^\s*-\s+", "", bare)
                continue
            block = None
            m = CI_KEY.match(bare)
            if m:
                if m.group(3) and m.group(3) not in ("|", ">", "|-", ">-", "|+", ">+"):
                    out[n] = m.group(3)
                else:
                    block = len(m.group(1))
        return out
    marks = ("#", "//") if name.startswith("build.gradle") or name.startswith("settings.gradle") else \
        ("//",) if name.endswith((".csproj", ".fsproj", ".sln", "pom.xml")) else ("#",)
    for n, line in enumerate(lines, 1):
        if re.match(r"^\s*(?:#|//|;|<!--|/\*|\*)", line):
            continue
        bare = strip_comment(line, marks)
        if bare.strip():
            out[n] = bare
    return out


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


def device_list(text):
    """The device ids of an .adb-allowlist or .adb-denylist: each line cut at `#` and stripped, its non-empty tokens
    kept (a commented-out device is not listed; a file of comments only lists none)."""
    return [token for line in text.splitlines() for token in line.split("#", 1)[0].strip().split()]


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


# `xcrun simctl` subcommands whose first argument is a device; it must be a UDID, never `booted`
SIMCTL_DEVICE_SUBS = {"io", "ui", "spawn", "install", "uninstall", "launch", "terminate", "boot", "shutdown", "erase",
                      "openurl", "addmedia", "privacy", "push", "status_bar", "keychain", "get_app_container", "getenv",
                      "location", "pbcopy", "pbpaste", "pbsync", "delete", "rename", "clone", "upgrade", "appinfo",
                      "listapps", "logverbose", "icloud_sync", "diagnose", "darwinup", "install_app_data", "monitor",
                      "bootstatus", "addphoto", "addvideo"}
# Options of the device subcommands that take a value before the device (`launch --stdout <path> <UDID>`)
SIMCTL_VALUE_OPTS = {"--stdout", "--stderr", "-a", "--arch", "--set", "-t", "--type", "--mask", "--codec",
                     "--display", "--terminate-after", "-p"}
INTERP_CODE = re.compile(r"(?:^|[\s/])(?:python[\d.]*|node|ruby|perl|osascript)\s+(?:-\S+\s+)*-[ce]\s+(.*)", re.S)
UDID = re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}")


def simctl_calls(text):
    """(udids, problems) of every `xcrun simctl <sub> <device>` call (and a bare `simctl`): the device must be a
    simulator UDID; `booted`, a name or none at all is a problem."""
    udids, problems = [], []
    calls = [args[args.index("simctl") + 1:] for _, args in program_calls(text, {"xcrun"}) if "simctl" in args]
    calls += [args for _, args in program_calls(text, {"simctl"})]
    for m in INTERP_CODE.finditer(text):       # simctl inside `python3 -c '…'`, `node -e '…'`
        tokens = re.findall(r"[A-Za-z0-9_.\-/]+", m.group(1))
        calls += [tokens[i + 1:i + 8] for i, tok in enumerate(tokens) if tok == "simctl" or tok.endswith("/simctl")]
    for args in calls:
        rest, i = [], 0
        while i < len(args):                    # options, and the value of one that takes a value, are skipped
            a = args[i]
            if a.startswith("-"):
                i += 2 if a in SIMCTL_VALUE_OPTS else 1
                continue
            rest.append(a)
            i += 1
        sub = rest[0] if rest else None
        if sub not in SIMCTL_DEVICE_SUBS:
            continue
        device = rest[1] if len(rest) > 1 else None
        if device and UDID.fullmatch(device):
            udids.append(device)
        else:
            problems.append(f"xcrun simctl {sub} {device or ''}".rstrip() + " does not name the simulator by its UDID "
                            "(`booted` or a name can pick another simulator; `xcrun simctl list devices booted` "
                            "gives the UDID)")
    return udids, problems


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
    'nodevice' or 'device' (ids: the device ids of --device/--udid, before or after the subcommand). The cloud check
    runs first, always; `-h`, `--help`, `-v` and `--version` are harmless only with no subcommand (`maestro
    --version`), and `-h`/`--help` after a subcommand only when no flow path follows it (`maestro test --help`);
    anything else that carries them is read as a device call."""
    sub, skip, ids, pos = None, False, [], []
    for i, a in enumerate(args):
        if skip:
            skip = False
        elif a in MAESTRO_VALUE_OPTS:
            skip = True
        elif not a.startswith("-"):
            if sub is None:
                sub = a
            else:
                pos.append(a)
        if a in ("--device", "--udid") and i + 1 < len(args):
            ids += args[i + 1].split(",")
        elif a.startswith(("--device=", "--udid=")):
            ids += a.split("=", 1)[1].split(",")
    out = [f for f in MAESTRO_CLOUD_FLAGS if any(a == f or a.startswith(f + "=") for a in args)]
    if sub in MAESTRO_CLOUD or out:
        return "cloud", [f"`maestro {sub}`" if sub in MAESTRO_CLOUD else f"`{out[0]}`"]
    if sub is None and any(a in ("-h", "--help", "-v", "--version") for a in args):
        return None, []
    if sub is not None and not pos and any(a in ("-h", "--help") for a in args):
        return None, []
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
        self.direct, self.handover = [], []      # receipt.json needs_human: direct_exit (a stop), handover (no stop)

    # ---- bookkeeping -------------------------------------------------------------------------
    def reason(self, cls, text, step):
        if (cls, text, step) not in self.reasons:
            self.reasons.append((cls, text, step))

    def wait(self, kind, name, text, step):
        """A reason that waits for a human, and its source on the machine line `waiting: <kind>
        <name> · …` of receipt.txt and receipt.json `waiting` (kind secrets|sast|ui|prod), which done_check.py
        closes one by one from the human's closed needs_human lines."""
        self.reason("WAIT_AREA", text, step)
        self.__dict__.setdefault("waiting", [])
        if f"{kind} {name}" not in self.waiting:
            self.waiting.append(f"{kind} {name}")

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
        # Logical entries through _journal (read_journal: split on LF only, a lone CR stays in its line)
        text = _journal.read_journal(a.journal)
        if text is None:
            raise BadInput(f"{a.journal} cannot be read")
        journal = [(p, t) for p, t in _journal.journal_entries(text) if p in JOURNAL_READ]
        # one-line forms (red_seen, rebased, guard_pinned, red_signal_amended) are read from their entry's first line
        # only, as before; spec, request and decision keep every line of their entry
        first = lambda t: t.split("\n", 1)[0].strip()      # noqa: E731
        self.source(a.journal)
        specs = [t for p, t in journal if p == "spec"]
        if not specs:
            raise BadInput(f"{a.journal} has no `spec:` line")
        spec = self.spec_text = specs[-1]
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
                parts = first(t).split()
                if len(parts) >= 2:
                    self.pins[parts[0]] = parts[1]          # the newest line for a path counts
        # This wave: the lines after the newest `plan_approved:` (every line when there is none).
        starts = [i for i, (p, _) in enumerate(journal) if p == "plan_approved"]
        wave = journal[starts[-1] + 1:] if starts else journal
        first_gate = next((i for i, (p, _) in enumerate(wave) if p == "gate"), len(wave))
        self.amended = {}               # test -> (observed line, written before this wave's first gate:)
        for i, (p, t) in enumerate(wave):
            if p == "red_signal_amended":
                parts = first(t).split(" | ")
                self.amended[parts[0].strip()] = (parts[-1].strip() if len(parts) >= 3 else "", i < first_gate)
        self.red_seen, self.adopted, seen_at = {}, None, {}
        for i, (p, t) in enumerate(wave):
            m = re.match(r"^(.+?)\s+([0-9a-fA-F]{7,64})\s+exit\s+(-?\d+)\s*$", first(t)) if p == "red_seen" else None
            adopted = re.match(r"^adopted\s+([0-9a-fA-F]{7,64})\s*$", first(t)) if p == "red_seen" else None
            if adopted:
                self.adopted = adopted.group(1)
            elif m:
                self.red_seen[m.group(1)] = (m.group(2), int(m.group(3)))
                seen_at[m.group(1)] = i
        # A pre-push rebase: `rebased: <old sha> -> <new sha>` lines written after a red_seen: line map its commit.
        self.rebased = {}                # test -> [sha, mapped sha, …]
        for name, (sha, _) in self.red_seen.items():
            chain = [sha]
            for p, t in wave[seen_at[name] + 1:]:
                m = re.match(r"^([0-9a-fA-F]{7,64})\s*(?:->|→)\s*([0-9a-fA-F]{7,64})\b", first(t)) if p == "rebased" \
                    else None
                if m and (m.group(1).startswith(chain[-1]) or chain[-1].startswith(m.group(1))):
                    chain.append(m.group(2))
            self.rebased[name] = chain
        # needs_human entries in journal order: N<k> is asked[k-1] = [text, closed, newest closing text]. A closing
        # names N<k> after that line was written (`unblocked: N<k>[, N<k>…] — …`); the newest closing counts.
        asked = []
        for p, t in journal:
            if p == "needs_human":
                asked.append([t, False, None])
            elif p == "unblocked" and BY_ID.match(t):
                for k in re.findall(r"N(\d+)", BY_ID.match(t).group(1)):
                    if 1 <= int(k) <= len(asked):
                        asked[int(k) - 1][1] = True
                        asked[int(k) - 1][2] = t
        self.asked = asked
        # (rule, path:line) -> N<k>: a static critical a human set aside (gate.md step 3). SEC-001/SEC-002: `confirm
        # <rule> false positive at <path>:<line>`; DATA-002, GUARD-001: `set aside <rule> at <path>:<line> — <why>`
        # (a GUARD-001 place is on the base side: the removed guard).
        # The closing must be exactly the approval form (build_prompt.is_approval: one line,
        # `unblocked: N<k> — approved by <human>`); any other `unblocked:` text is the user's words, never a set-aside.
        self.sec_ok = {}
        for rule, items, flag, ask in (
                ("SEC-001", a.sec001_confirmed, "--sec001-confirmed", "confirm SEC-001 false positive at "),
                ("SEC-002", a.sec002_confirmed, "--sec002-confirmed", "confirm SEC-002 false positive at "),
                ("DATA-002", getattr(a, "data002_set_aside", None) or [], "--data002-set-aside",
                 "set aside DATA-002 at "),
                ("GUARD-001", getattr(a, "guard001_set_aside", None) or [], "--guard001-set-aside",
                 "set aside GUARD-001 at ")):
            for item in items:
                m = re.fullmatch(r"(\S+:\d+)=N(\d+)", item)
                if not m:
                    raise BadInput(f"{flag} {item}: write <path>:<line>=N<k>")
                where, k = m.group(1), int(m.group(2))
                line = asked[k - 1] if 1 <= k <= len(asked) else None
                if not line or not line[1] or not re.fullmatch(re.escape(ask) + re.escape(where) + r"\b.*", line[0],
                                                                re.I):
                    raise BadInput(f"{flag} {item}: N{k} is not a closed `needs_human: {ask}{where}` line")
                if not approval_form(line[2]):
                    raise BadInput(f"{flag} {item}: N{k} is closed by `unblocked: {first(line[2] or '')[:80]}`, "
                                   f"which is not the approval form `unblocked: N{k} — approved by <human>` (one "
                                   "line, nothing after; any other wording is the user's words, not an approval)")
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
        # An adopted PR's plan must list every file of its diff: --head is the head under gate (with a trial
        # merge, the merge commit, so the diff read is receipt base..receipt head)
        head = ["--head", self.head] if self.adopted_pr() else []
        # The same form next_step emits and gate.md step 1 shows: --repo <checkout> --base <base> [--head]
        root = git("rev-parse", "--show-toplevel").strip()
        p = subprocess.run([sys.executable, "-B", tool, "selfcheck", self.args.plan, "--journal", self.args.journal,
                            "--repo", root, "--base", self.base] + head, capture_output=True, text=True)
        try:
            data = json.loads(p.stdout)
        except ValueError:
            data = None
        if p.returncode == 0 and isinstance(data, dict) and data.get("result") == "PASS":
            self.selfcheck_passed = True
            return
        if p.returncode == 1 and isinstance(data, dict):
            items = sorted({str(f.get("item")) for f in data.get("failed_checks") or [] if isinstance(f, dict)})
            self.reason("BLOCKED", f"plan: check_plan.py selfcheck FAIL ({', '.join(items) or 'no item named'}) — "
                                   "the plan must pass it before the gate (plan.md §4)", 1)
        else:
            why = (p.stderr.strip().splitlines() or ["no message"])[-1]
            self.reason("BLOCKED", f"plan: check_plan.py selfcheck did not run (exit {p.returncode}: {why})", 1)

    def adopted_pr(self):
        """True for an adopted PR (handover.md, "Landing open PRs"): the task slug, the journal's file name, is
        pr-<n>, or the journal holds `red_seen: adopted <sha>`."""
        slug = os.path.basename(self.args.journal)
        slug = slug[:-3] if slug.endswith(".md") else slug
        return bool(re.fullmatch(r"pr-\d+", slug)) or bool(getattr(self, "adopted", None))

    def verify_approved(self):
        """`check_plan.py verify-approved` for every kind and tier: plan_approved: sha256 equals the plan file, not
        voided, and a CONVERGED plan round (tier XS/S: a PASS self-check). Anything but exit 0 is UNVERIFIED."""
        tool = os.path.join(HERE, "check_plan.py")
        p = subprocess.run([sys.executable, "-B", tool, "verify-approved", "--journal", self.args.journal, "--plan",
                            self.args.plan, "--ev", self.ev], capture_output=True, text=True)
        if p.returncode == 0:
            self.approval_line = "plan approval: verified (check_plan.py verify-approved)"
            return
        text = (p.stderr.strip() or p.stdout.strip()).splitlines() or ["no message"]
        why = re.sub(r"^check_plan\.py(?: verify-approved)?:\s*", "", text[-1])
        try:
            data = json.loads(p.stdout)
            if isinstance(data, dict) and (data.get("reasons") or data.get("reason")):
                why = "; ".join(map(str, data.get("reasons") or [data.get("reason")]))
        except ValueError:
            pass
        self.approval_line = f"plan approval: not verified (exit {p.returncode})"
        self.reason("UNVERIFIED", f"plan: approval not verified by check_plan.py verify-approved (exit {p.returncode}: "
                                  f"{why[:300]})", 1)

    def declared_areas(self):
        """(active areas, areas answered N/A) from the plan's risk_areas, whatever its shape."""
        active, na = set(), set()
        self.promoted = set()

        def take(name, value):
            name = str(name).strip().upper().split()[0] if str(name).strip() else ""
            name = re.sub(r"[^A-Z]", "", name)
            if name not in AREAS:
                return
            # A dict entry is N/A only by its `how`, as check_plan.risk_entries reads it; an `N/A` in
            # any other field (`check`, `evidence`…) leaves the area active
            texts = [value] if isinstance(value, str) else \
                [value.get("how")] if isinstance(value, dict) and isinstance(value.get("how"), str) else []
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
        named = re.match(r"^gate-([0-9a-f]{4,64})$", short)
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

    def diff_lines(self):
        """[(path, old path, '+'|'-', line, text, hunk)] of every added and removed line of BASE..HEAD (renames
        followed); `line` counts on the new side for '+', on the base side for '-'; `hunk` numbers the hunks."""
        if getattr(self, "_diff_lines", None) is not None:
            return self._diff_lines
        out, path, old, new_line, old_line, hunk, n = [], None, None, 0, 0, False, 0
        diff = git("-c", "core.quotePath=false", "diff", "-U0", "--no-color", "--no-ext-diff", "--src-prefix=a/",
                   "--dst-prefix=b/", "-M", self.base, self.head, "--")
        for text in diff.splitlines():
            if text.startswith("diff --git "):
                path, old, hunk = None, None, False
            elif not hunk and text.startswith("--- "):
                old = text[6:] if text.startswith("--- a/") else None
            elif not hunk and text.startswith("+++ "):
                path = text[6:] if text.startswith("+++ b/") else None
            elif text.startswith("@@"):
                m = re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)", text)
                old_line, new_line, hunk, n = (int(m.group(1)) if m else 0), (int(m.group(2)) if m else 0), True, n + 1
            elif hunk and text.startswith("+"):
                out.append((path or old, old or path, "+", new_line, text[1:], n))
                new_line += 1
            elif hunk and text.startswith("-"):
                out.append((path or old, old or path, "-", old_line, text[1:], n))
                old_line += 1
        self._diff_lines = out
        return out

    def content_areas(self):
        """{area: '<path>:<line>'}: the first added production line whose content shows the area (AREA_CONTENT); for
        SEC a removed production line counts too (`<path>:<base line> (removed)`)."""
        found, self.content_match = {}, {}
        for path, old, side, line, text, _ in sorted(self.diff_lines(), key=lambda d: d[2] != "+"):   # added first
            where = path if side == "+" else old
            if not where or not is_production(where, self.production_paths):
                continue
            for area, patterns in AREA_CONTENT.items():
                if area in found or (side == "-" and area != "SEC"):
                    continue
                hit = next((m for m in (p.search(text) for p in patterns) if m), None)
                if hit:
                    found[area] = f"{where}:{line}" + (" (removed)" if side == "-" else "")
                    self.content_match[area] = hit.group(0).strip()
        if "API" not in found:          # A removed or renamed response or serializer field
            added = {(p, " ".join(t.split())) for p, _, s, _, t, _ in self.diff_lines() if s == "+"}
            for path, old, side, line, text, _ in self.diff_lines():
                if side != "-" or not old or not is_production(old, self.production_paths) or is_doc(old) or \
                        not text.strip() or (path, " ".join(text.split())) in added or lf_comment(text):
                    continue
                if SERIAL_FIELD.search(text) or (SERIAL_FILE.search(old) and FIELD_LINE.search(text)):
                    found["API"] = f"{old}:{line} (removed field)"
                    self.content_match["API"] = text.strip()[:60]
                    self.serial_removal = found["API"]
                    break
        if "API" not in found:          # A removed or renamed field of an exported type
            removed = self.field_removals()
            if removed:
                where, name, owner = removed[0]
                found["API"] = f"{where} (removed field {name} of exported {owner})"
                self.content_match["API"] = name
        self.unsure = {}
        for area, strong, word, what in (("RELY", RELY_LITERAL, RELY_WORD, "retry, backoff, timeout, deadline or "
                                          "circuit literal"),
                                         ("OBS", OBS_METRIC, OBS_WORD, "metric-style increment")):
            hit = None if area in found else self.hand_rolled(strong, word, area == "RELY")
            if hit and hit[0] == "found":
                found[area] = f"{hit[1]} (content: {what})"
                self.content_match[area] = hit[2]
            elif hit:
                self.unsure[area] = f"{hit[1]} (`{hit[2]}`: {what}?)"
        if "OBS" not in found:
            for path, _, side, line, text, _ in self.diff_lines():
                if side == "+" and path and is_production(path, self.production_paths) and not is_doc(path) and \
                        os.path.splitext(path)[1].lower() in CODE_EXT and self.handler_file(path):
                    code = self.code_of(path, text)
                    if OBS_ERROR.search(code):
                        found["OBS"] = f"{path}:{line} (content: new error branch in a request handler)"
                        self.content_match["OBS"] = code.strip()[:40]
                        self.unsure.pop("OBS", None)
                        break
        return found

    def code_of(self, path, text):
        """`text` with its comments and strings blanked (static_check.code_only); `text` when that does not import."""
        sc = static_check_module()
        return sc.code_only(path, text) if sc else text

    def head_code(self, path):
        """The HEAD file `path` as code lines: static_check.code_lines, which carries a block comment
        or a multi-line string (Python and Swift triple quotes, Swift raw strings) open at a line's end on to the
        next lines; code_only line by line when that helper is missing; the raw lines when static_check is."""
        cache = self.__dict__.setdefault("_head_code", {})
        if path not in cache:
            text = git("show", f"{self.head}:{path}", check=False)
            sc = static_check_module()
            if sc and hasattr(sc, "code_lines"):
                cache[path] = sc.code_lines(path, text).split("\n")
            else:
                cache[path] = [sc.code_only(path, l) if sc else l for l in text.split("\n")]
        return cache[path]

    def hand_rolled(self, strong, word, removed_too):
        """("found", where, match) for the first changed production code line (added; for RELY removed too)
        that `strong` matches, else ("unsure", where, word) for the first that only `word` matches, else None."""
        unsure = None
        for path, old, side, line, text, _ in sorted(self.diff_lines(), key=lambda d: d[2] != "+"):
            where = path if side == "+" else old
            ext = os.path.splitext(where or "")[1].lower()
            if (side == "-" and not removed_too) or not where or not is_production(where, self.production_paths) or \
                    is_doc(where) or (ext not in CODE_EXT and not (removed_too and ext in CONFIG_EXT)):
                continue
            at = f"{where}:{line}" + ("" if side == "+" else " (removed)")
            if ext in CONFIG_EXT:           # RELY only: a retry or timeout setting given a number in a config file
                m = None if re.match(r"^\s*(?:#|//|;)", text) else RELY_CONFIG.search(text)
                if m:
                    return "found", at, m.group(0).strip()[:40]
                continue
            code = self.code_of(where, text)
            m = strong.search(code)
            if m:
                return "found", at, m.group(0).strip()[:40]
            m = next((w for w in word.finditer(code) if w.group(0).lower() not in WORD_IGNORE), None)
            if m and not unsure:
                unsure = ("unsure", at, m.group(0).strip()[:40])
        return unsure

    def request_file(self, path):
        """A file on a request path: a REQUEST_WORDS word in its path, or a route declaration in it."""
        if words(path) & REQUEST_WORDS:
            return True
        cache = self.__dict__.setdefault("_request", {})
        if path not in cache:
            text = git("show", f"{self.head}:{path}", check=False)
            cache[path] = any(p.search(l) for l in text.splitlines() for p in AREA_CONTENT["API"])
        return cache[path]

    def handler_file(self, path):
        """A request handler file: a HANDLER_WORDS word in its path (worker, consumer, job and cron words too),
        or a route declaration (AREA_CONTENT API) or a worker, queue consumer, job or cron declaration
        (WORKER_DECL) in it."""
        if words(path) & HANDLER_WORDS:
            return True
        cache = self.__dict__.setdefault("_routes", {})
        if path not in cache:
            text = git("show", f"{self.head}:{path}", check=False)
            cache[path] = any(p.search(l) for l in text.splitlines() for p in AREA_CONTENT["API"]) or \
                any(WORKER_DECL.search(l) for l in self.head_code(path))
        return cache[path]

    def field_removals(self):
        """[('<old path>:<base line>', field, owner)] for each removed production line that declares a field
        or property of an exported type (EXPORTED_TYPE, or a TS type exported by `export { X }`; Python: a
        dataclass, TypedDict, pydantic or NamedTuple class, or a subclass of one in the same file, whose name has no
        leading `_`) and that no added line declares again in the same exported type of the same file (the
        same name added to an object literal or to another type does not hide it). Also a
        parameter dropped from a one-line Kotlin primary constructor (`val`/`var`) or Java record header."""
        if getattr(self, "_field_removals", None) is not None:
            return self._field_removals
        out, added = [], {}
        for path, _, side, hline, text, _ in self.diff_lines():
            lang = LANG_OF.get(os.path.splitext(path or "")[1].lower())
            if side == "+" and lang:
                found = self.field_of(lang, self.code_of(path, text), text)
                if found:
                    owner = self.exported_owner(path, hline, lang, protocol_only=found[1], rev=self.head)
                    if owner:
                        added.setdefault(path, set()).add((owner, found[0]))
        for path, old, side, line, text, _ in self.diff_lines():
            lang = LANG_OF.get(os.path.splitext(old or "")[1].lower())
            if side != "-" or not lang or not is_production(old, self.production_paths) or lf_comment(text):
                continue
            code = self.code_of(old, text)
            header = INLINE_PARAMS.get(lang) and INLINE_PARAMS[lang].search(code)
            if header and EXPORTED_TYPE[lang].search(code) and not (lang == "kt" and FIELD_HIDDEN.search(
                    code[:header.start(2)])):
                kept = self.inline_params(path, lang, header.group(1))
                for name in inline_names(lang, header.group(2)):
                    if kept is not None and name not in kept:
                        out.append((f"{old}:{line}", name, header.group(1)))
                continue
            found = self.field_of(lang, code, text)
            if not found or FIELD_HIDDEN.search(code):
                continue
            owner = self.exported_owner(old, line, lang, protocol_only=found[1])
            if owner and (owner, found[0]) not in added.get(path, set()):
                out.append((f"{old}:{line}", found[0], owner))
        self._field_removals = out
        return out

    @staticmethod
    def field_of(lang, code, raw):
        """(field name, is a Swift protocol requirement) when a line declares a field, else None. Python: also a
        field whose annotation is a string (`parent: "User"`), which code_only blanks."""
        m = FIELD_DECL[lang].match(code)
        if m:
            return next(g for g in m.groups() if g), False
        if lang == "swift":
            m = SWIFT_REQUIREMENT.match(code)
            return (m.group(1), True) if m else None
        if lang == "py" and len(code) == len(raw):
            m = PY_STRING_FIELD.match(raw)
            if m and not code[m.end(1):].strip(" :="):
                return m.group(1), False
        return None

    def inline_params(self, path, lang, owner):
        """The parameter names of type `owner`'s one-line header in `path` at the head, or None when the head has
        no such header (the type moved or became multi-line: the line rules above decide then)."""
        text = git("show", f"{self.head}:{path}", check=False)
        for line in text.splitlines():
            m = INLINE_PARAMS[lang].search(self.code_of(path, line))
            if m and m.group(1) == owner:
                return set(inline_names(lang, m.group(2)))
        return None

    def exported_owner(self, path, line, lang, protocol_only=False, rev=None):
        """The name of the exported type that owns line `line` of `path` at `rev` (default the base; the nearest
        unclosed `{` or `(` above it, read with its declaration up to 3 lines back; Python: the class one indent
        up), or None."""
        rev = rev or self.base
        cache = self.__dict__.setdefault("_rev_files", {})
        if (rev, path) not in cache:
            cache[(rev, path)] = git("show", f"{rev}:{path}", check=False).splitlines()
        lines = cache[(rev, path)]
        if not 1 <= line <= len(lines):
            return None
        if lang == "py":
            indent = len(lines[line - 1]) - len(lines[line - 1].lstrip())
            for k in range(line - 2, -1, -1):
                text = lines[k]
                if not text.strip() or text.lstrip().startswith("#") or len(text) - len(text.lstrip()) >= indent:
                    continue
                m = re.match(r"^class\s+([A-Za-z]\w*)\s*(?:\((.*)\))?\s*:", text)
                if not m or m.group(1).startswith("_"):
                    return None
                decorated = any(PY_DATACLASS.match(lines[j]) for j in range(max(0, k - 4), k))
                return m.group(1) if decorated or PY_MODEL.search(m.group(2) or "") or \
                    (set(re.findall(r"\b([A-Za-z_]\w*)\b", m.group(2) or "")) & py_models(lines)) else None
            return None
        depth = 0
        for k in range(line - 2, -1, -1):
            for ch in reversed(self.code_of(path, lines[k])):
                if ch in "})":
                    depth += 1
                elif ch in "{(" and depth:
                    depth -= 1
                elif ch in "{(":
                    decl = lines[k]
                    for j in range(k, max(-1, k - 4), -1):
                        joined = " ".join(self.code_of(path, lines[i]).strip() for i in range(j, k + 1))
                        if sum(joined.count(c) for c in "{(") - sum(joined.count(c) for c in "})") != 1:
                            break               # another bracket opens between: not the owner's declaration
                        if re.search(r"\b(?:class|interface|type|struct|union|object|record|protocol|actor|"
                                     r"extension)\b", lines[j]):
                            decl = joined
                            break
                    if lang == "swift" and protocol_only and not re.search(r"\b(?:public|open)\s+protocol\b", decl):
                        return None
                    if lang == "kt" and re.search(r"\b(?:private|internal|protected)\b", decl):
                        return None
                    m = EXPORTED_TYPE[lang].search(decl)
                    if not m and lang == "ts":        # `interface User {…}` exported by `export { User }`
                        plain = re.search(r"\b(?:class|interface|type)\s+([A-Za-z_$][\w$]*)", decl)
                        if plain and re.search(r"\bexport\s*(?:type\s*)?\{[^}]*\b" + re.escape(plain.group(1)) +
                                               r"\b|\bexport\s+default\s+" + re.escape(plain.group(1)) + r"\b",
                                               "\n".join(lines)):
                            return plain.group(1)
                    return m.group(1) if m else None
        return None

    def sql_areas(self):
        """{area: ('<path>:<line>', what)}: PERF and DATA asked for by SQL on a changed production line (sql_kinds of
        the line itself, or of a line within SQL_NEAR lines of it in the head file, the base file for a removed line);
        a line can ask for both."""
        found = {}
        for path, old, side, line, text, _ in sorted(self.diff_lines(), key=lambda d: d[2] != "+"):   # added first
            where = path if side == "+" else old
            if not where or not is_production(where, self.production_paths) or is_doc(where):
                continue
            at = f"{where}:{line}" + ("" if side == "+" else " (removed)")
            for area in sorted(sql_kinds(text)):
                found.setdefault(area, (at, "SQL query" if area == "PERF" else "SQL write or DDL"))
            for area, near in self.sql_near(self.head if side == "+" else self.base, where, line).items():
                found.setdefault(area, (at, f"{'SQL query' if area == 'PERF' else 'SQL write'}: line {near} near it"))
        return found

    def sql_near(self, commit, path, line):
        """{area: line number}: the first line within SQL_NEAR lines of <line> in <commit>:<path> that holds a SQL
        keyword line (SQL_CONTEXT) or a query (SQL_QUERY), per area it asks for (sql_kinds without DDL)."""
        cache = self.__dict__.setdefault("_sql_files", {})
        if (commit, path) not in cache:
            cache[(commit, path)] = git("show", f"{commit}:{path}", check=False).splitlines()
        text, out = cache[(commit, path)], {}
        for n in range(max(1, line - SQL_NEAR), min(len(text), line + SQL_NEAR) + 1):
            m = SQL_CONTEXT.search(text[n - 1])
            if any(p.search(text[n - 1]) for p in SQL_QUERY) or m and not m.group("kw").startswith(
                    ("INSERT", "UPDATE", "DELETE")):
                out.setdefault("PERF", n)
            if m and m.group("kw").startswith(("INSERT", "UPDATE", "DELETE")):
                out.setdefault("DATA", n)
        return out

    # ---- merge risk from the diff ------------------------------------------------------------
    def statements(self, side, prod_only=True):
        """[(path, first line, text)]: in a .sql file, the `side` lines of one hunk joined and split into statements
        at `;`; in any other file, each line (a statement split over lines there is read line by line: stricter)."""
        out, groups = [], {}
        for path, old, s, line, text, n in self.diff_lines():
            where = path if s == "+" else old
            if s != side or not where or (prod_only and not is_production(where, self.production_paths)):
                continue
            groups.setdefault((where, n if where.lower().endswith(".sql") else (n, line)), []).append((line, text))
        for (where, _), lines in groups.items():
            start, buf = lines[0][0], []
            for line, text in lines:
                if not buf:
                    start = line
                for i, part in enumerate(text.split(";")):
                    if i:
                        out.append((where, start, " ".join(buf)))
                        buf, start = [], line
                    if part.strip():
                        buf.append(part)
            if buf:
                out.append((where, start, " ".join(buf)))
        return out

    def symbol_lines(self, side):
        """{path: {name: (line, text)}} of public declarations on `side` lines (SIGNATURES) of production files."""
        found = {}
        for path, old, s, line, text, _ in self.diff_lines():
            where = path if s == "+" else old
            if s != side or not where or not is_production(where, self.production_paths) or is_doc(where):
                continue
            for pattern, top in SIGNATURES:
                m = pattern.match(text)
                if m and not (top and text[:1].isspace()):
                    name = next(g for g in m.groups() if g)
                    if name not in ("if", "for", "while", "return", "new", "else", "switch", "catch"):
                        found.setdefault(where, {}).setdefault(name, (line, text.strip()))
                    break
        return found

    def public_package(self, path):
        """True when `path` belongs to a package others can import: a package.json without "private": true, a lib
        crate that publishes, a Go module outside internal/ and main, a Python project, a Swift library product,
        a Gradle or Maven build that publishes. None when nothing says."""
        parts = path.split("/")
        for i in range(len(parts) - 1, -1, -1):
            d = "/".join(parts[:i])
            pre = d + "/" if d else ""
            pkg = git("show", f"{self.base}:{pre}package.json", check=False)
            if pkg:
                return not re.search(r'"private"\s*:\s*true', pkg)
            cargo = git("show", f"{self.base}:{pre}Cargo.toml", check=False)
            if cargo:
                return not re.search(r"(?m)^\s*publish\s*=\s*false", cargo)
            if git("show", f"{self.base}:{pre}go.mod", check=False):
                return "internal" not in parts and not re.search(
                    r"(?m)^package\s+main\b", git("show", f"{self.base}:{path}", check=False))
            if any(git("show", f"{self.base}:{pre}{f}", check=False) for f in ("pyproject.toml", "setup.py", "setup.cfg")):
                return not any(p.startswith("_") and p != "__init__.py" for p in parts)
            swift = git("show", f"{self.base}:{pre}Package.swift", check=False)
            if swift:
                return ".library(" in swift
            gradle = "".join(git("show", f"{self.base}:{pre}{f}", check=False)
                             for f in ("build.gradle", "build.gradle.kts", "pom.xml"))
            if gradle:
                return bool(re.search(r"maven-publish|\bpublishing\s*\{|<distributionManagement>", gradle))
        return None

    def merge_risk(self):
        """Per area SEC, DATA, API, ROLLOUT `found <evidence>` | `none` | `cannot tell`, never declared."""
        risk = {}
        sec = self.content_areas().get("SEC")
        if sec:     # L6: name the matched pattern, as DATA does
            removed = sec.endswith(" (removed)")
            sec = f"{sec[:-len(' (removed)')] if removed else sec} ({'removed line, ' if removed else ''}auth pattern " \
                  f"`{self.content_match['SEC'][:40]}`)"
        risk["SEC"] = ("found", sec) if sec else ("cannot tell", "SEC is active and no auth pattern was found") \
            if "SEC" in self.active else ("none", "")
        # DATA
        data = None
        for r in self.rows:
            status, path = r[3], r[5]
            if status in "AMRC" and path and is_production(path, self.production_paths) and not is_doc(path) and (
                    words(path) & MIGRATION_WORDS or re.match(r"^V\d+(?:[._]\d+)*__\w+\.sql$", os.path.basename(path))
                    or re.search(r"(?i)(?:^|/)db[./_-]changelog", path)):
                data = f"{path} (migration file {'added' if status == 'A' else 'changed'})"
                break
        if not data:
            for where, line, text in self.statements("+"):
                hit = next((why for pattern, why in DATA_RISK if pattern.search(text)), None)
                sqlish = re.search(r"(?i)\b(?:select|insert|update|delete|create|alter|drop|truncate|rename|table|"
                                   r"column|add_column|op\.|fallbackToDestructiveMigration)", text)
                if hit and sqlish:
                    data = f"{where}:{line} ({hit})"
                    break
        risk["DATA"] = ("found", data) if data else ("none", "")
        self._api_unsure = None
        api = self.api_break()
        if not api:
            api = self.field_risk()
        risk["API"] = ("found", api) if api else ("cannot tell", self._api_unsure) if self._api_unsure else ("none", "")
        # ROLLOUT
        if "ROLLOUT" not in self.active:
            risk["ROLLOUT"] = ("none", "")
        else:
            flag = self.plan_flag()
            risk["ROLLOUT"] = ("cannot tell", "the plan's ROLLOUT entry names no flag") if not flag else \
                self.rollout_default(flag)
        # A RELY or OBS word that no pattern settles is `cannot tell` while the plan does not declare the area
        for area in ("RELY", "OBS"):
            where = getattr(self, "unsure", {}).get(area)
            risk[area] = ("cannot tell", where) if where and area not in self.active else ("none", "")
        self.risk = risk
        self.render_risk()

    def render_risk(self):
        """The `merge risk:` line from self.risk (DATA's `cannot tell` shows its evidence too)."""
        self.risk = {k: (r, re.sub(r"[;\n]", ",", e)) for k, (r, e) in self.risk.items()}   # one line, `;` between
        shown = []
        for area in ("SEC", "DATA", "API", "ROLLOUT", "RELY", "OBS"):
            result, evidence = self.risk[area]
            shown.append(f"{area} {result}" + (f" {evidence}" if result == "found" or area in ("RELY", "OBS", "DATA")
                                               and evidence else ""))
        self.risk_line = "merge risk: " + "; ".join(shown)

    def field_risk(self):
        """Merge risk API for a removed field of an exported type (field_removals) or of a response type or
        serializer (content_areas): `found` when the plan's API entry says `published: yes` or a manifest says the
        package is published (whatever the plan says); none when the plan's API entry says `published: no — <why>`
        in its `published` key; else `cannot tell` (sets _api_unsure).
        Returns the `found` evidence or None."""
        removed = [(w, f"removed field {n} of exported {o}") for w, n, o in self.field_removals()]
        serial = getattr(self, "serial_removal", None)
        if serial:
            removed.append((serial.split(" (")[0], "removed field of a response type or serializer"))
        if not removed:
            return None
        published = self.plan_published()
        where, what = removed[0]
        if self.public_package(where.rsplit(":", 1)[0]):   # a manifest that publishes beats the plan's `no`
            return f"{where} ({what}, published package)"
        if published == "yes":
            return f"{where} ({what}, published: yes in the plan)"
        if published == "no":
            return None
        self._api_unsure = self._api_unsure or f"{where} {what}; the plan's API entry does not say `published: no — " \
                                               "<why>`"
        return None

    def plan_published(self):
        """`yes` or `no` from the plan's API entry `"published": "yes|no — <why>"` (or `published: …` in its
        text); `no` counts only with a reason after the dash. None when it says neither."""
        raw = self.plan.get("risk_areas", [])
        items = list(raw.items()) if isinstance(raw, dict) else \
            [((i.get("area") or i.get("name") or i.get("id") or "") if isinstance(i, dict) else str(i).partition(":")[0],
              i if isinstance(i, dict) else str(i).partition(":")[2]) for i in (raw if isinstance(raw, list) else [])]
        for name, value in items:
            if re.sub(r"[^A-Z]", "", str(name).strip().upper().split()[0] if str(name).strip() else "") != "API":
                continue
            if isinstance(value, dict):          # The `published` key only, never text in another key
                text = str(value.get("published") or "")
            else:
                found = re.fullmatch(r"\s*published\s*[:=]\s*(.*?)\s*", str(value))
                text = found.group(1) if found else ""
            m = re.match(r"^\s*(yes|no)\b\s*(?:[—–-]+\s*(\S.*))?$", text, re.I)
            if m and (m.group(1).lower() == "yes" or m.group(2)):
                return m.group(1).lower()
        return None

    def plan_flag(self):
        """The flag the plan's ROLLOUT entry names: `"flag": "<name>"` (or flag_name, feature_flag), or `flag=<name>`
        / `flag: <name>` in its text. None when it names none."""
        raw = self.plan.get("risk_areas", [])
        items = list(raw.items()) if isinstance(raw, dict) else \
            [((i.get("area") or i.get("name") or i.get("id") or "") if isinstance(i, dict) else str(i).partition(":")[0],
              i if isinstance(i, dict) else str(i).partition(":")[2]) for i in (raw if isinstance(raw, list) else [])]
        for name, value in items:
            if re.sub(r"[^A-Z]", "", str(name).strip().upper().split()[0] if str(name).strip() else "") != "ROLLOUT":
                continue
            if isinstance(value, dict):
                for key in ("flag", "flag_name", "feature_flag"):
                    if isinstance(value.get(key), str) and value[key].strip():
                        return value[key].strip()
                value = " ".join(v for v in value.values() if isinstance(v, str))
            m = re.search(r"\bflag\s*[=:]\s*[`\"']?([\w.\-/]+)", str(value))
            if m:
                return m.group(1)
        return None

    def rollout_default(self, flag):
        """(result, evidence) for the plan's flag, read only on added production lines with comments taken
        out (strings kept: a flag is often a string key). `found` when the flag is absent or a line gives it a default
        of true/on/1/enabled; `cannot tell` when a line that mentions it negates or compares (FLAG_NEGATED), when a
        value given to it is neither on nor off or is a rollout share above zero, or when no default can be seen;
        `none` only for a literal default of false/off/0/disabled (a remote-config default included: the value may
        sit on one of the next three added lines of the same hunk, as in a plist or YAML entry) and no such line."""
        name = re.compile(r"(?<![\w-])" + re.escape(flag) + r"(?![\w-])")
        lines = [(p, line, text, hunk) for p, _, s, line, text, hunk in self.diff_lines()
                 if s == "+" and p and is_production(p, self.production_paths) and not is_doc(p)]
        code = []
        for p, line, text, hunk in lines:
            bare = strip_comments(p, text)
            if bare is None:
                return "cannot tell", "static_check.py did not import, so comments cannot be told from code"
            code.append((p, line, bare, hunk))
        hits = [i for i, (_, _, bare, _) in enumerate(code) if name.search(bare)]
        if not hits:
            return "found", f"the plan's flag {flag} is not in the diff's added production code (comments not " \
                           "counted)"
        on, off, unclear = None, None, None
        for i in hits:
            p, line, bare, hunk = code[i]
            if FLAG_NEGATED.search(bare):
                unclear = unclear or (f"{p}:{line}", "negates or compares it")
            found = list(name.finditer(bare))
            for k, m in enumerate(found):          # each mention: what follows it, up to the next mention
                tail = bare[m.end():found[k + 1].start() if k + 1 < len(found) else len(bare)]
                after = [c[2] for c in code[i + 1:i + 4] if c[0] == p and c[3] == hunk] \
                    if k + 1 == len(found) and FLAG_OPENS.match(tail) else []
                texts = [tail]
                for text in after:
                    if name.search(text):
                        break                                # another entry of the same flag decides for itself
                    texts.append(text)
                if not any(FLAG_ON.search(t) for t in texts) and any(FLAG_SHARE.search(t) for t in texts):
                    unclear = unclear or (f"{p}:{line}", "gives it a rollout share above zero")
                for text in texts:
                    if FLAG_ON.search(text):
                        on = on or f"{p}:{line}"
                        break
                    if FLAG_OFF.search(text):
                        off = off or f"{p}:{line}"
                        break
                    if text is tail and FLAG_VALUE.match(text):
                        unclear = unclear or (f"{p}:{line}", "gives it a value that is neither on nor off")
                        break
        if on:
            return "found", f"flag {flag} defaults on at {on}"
        if unclear:
            return "cannot tell", f"flag {flag}: the line at {unclear[0]} {unclear[1]}, so its default may run the " \
                                  "new code"
        if off:
            return "none", f"flag {flag} defaults off at {off}"
        return "cannot tell", f"flag {flag} is in the diff, but no added line shows its default off"

    def api_break(self):
        """The first breaking API change the diff shows, or None. Sets _api_unsure when an exported symbol is
        removed from a package that nothing marks as public or private."""
        added_lines, removed_lines = {}, {}
        for path, old, s, line, text, _ in self.diff_lines():
            (added_lines if s == "+" else removed_lines).setdefault(path if s == "+" else old, []).append((line, text))
        for path in list(removed_lines) + [p for p in added_lines if p not in removed_lines]:
            lines = removed_lines.get(path, [])
            name = os.path.basename(path).lower()
            new_side = added_lines.get(path, [])
            if not new_side:       # a renamed file: its added lines sit under the new path
                new_side = [x for p, o, s, l, t, _ in self.diff_lines() if s == "+" and o == path for x in [(l, t)]]
            if name.endswith(".proto"):
                kept = {self.proto_key(t) for _, t in new_side} - {None}
                for line, text in lines:
                    key = self.proto_key(text)
                    if key and key not in kept:
                        return f"{path}:{line} (removed or renumbered {key[0]} {key[1]} in .proto)"
            elif name.endswith((".graphql", ".gql", ".graphqls")):
                kept = {m.group(1) or m.group(2) or m.group(3) for _, t in new_side for m in [GQL_FIELD.match(t)] if m}
                for line, text in lines:
                    m = GQL_FIELD.match(text)
                    if m and (m.group(1) or m.group(2) or m.group(3)) not in kept:
                        return f"{path}:{line} (removed field {m.group(1) or m.group(2) or m.group(3)} in a GraphQL schema)"
            elif re.match(r"^(?:openapi|swagger)", name) or name.endswith((".yaml", ".yml", ".json")) and re.search(
                    r"(?m)^\s*[\"']?(?:openapi|swagger)[\"']?\s*:", git("show", f"{self.base}:{path}", check=False)):
                def keys(src):
                    out = []
                    for _, t in src:
                        m = YAML_KEY.match(t) or YAML_ITEM.match(t)
                        if m:
                            out.append((len(m.group(1)), m.group(2).strip()))
                    return out
                kept = keys(new_side)
                for line, text in lines:
                    for key in keys([(line, text)]):
                        if key in kept:
                            kept.remove(key)
                        else:
                            return f"{path}:{line} (removed path, property or enum value {key[1]} in an OpenAPI file)"
                for line, text in new_side:
                    if re.search(r"\brequired\b", text) and not any(
                            re.search(r"\brequired\b", t) and t.strip() == text.strip() for _, t in lines):
                        return f"{path}:{line} (added `required` in an OpenAPI file)"
        # a removed route
        added_text = {" ".join(t.split()) for ts in added_lines.values() for _, t in ts}
        for path, lines in removed_lines.items():
            if not is_production(path, self.production_paths):
                continue
            for line, text in lines:
                if any(p.search(text) for p in AREA_CONTENT["API"]) and " ".join(text.split()) not in added_text and \
                        re.search(r"[\"'`]/", text):
                    return f"{path}:{line} (removed route)"
        # a removed or renamed exported symbol of a public package
        removed, added = self.symbol_lines("-"), self.symbol_lines("+")
        still = {n for names in added.values() for n in names}
        for path, names in removed.items():
            gone = [(n, v) for n, v in names.items() if n not in still]
            if not gone:
                continue
            public = self.public_package(path)
            if public:
                name, (line, _) = gone[0]
                return f"{path}:{line} (removed or renamed exported symbol {name})"
            if public is None and re.match(r"^\s*(?:export|pub|public|open)\b", gone[0][1][1]):
                self._api_unsure = f"{path}:{gone[0][1][0]} removes exported {gone[0][0]}; no manifest says " \
                                   "whether its package is published"
        return None

    @staticmethod
    def proto_key(text):
        m = PROTO_DECL.match(text)
        if not m:
            return None
        if m.group(4):
            return (m.group(4), m.group(5))
        return ("field", f"{m.group(2)} = {m.group(3)} ({' '.join(m.group(1).split())})")

    # ---- changed public symbols --------------------------------------------------------------
    def signatures(self):
        """Derive the changed public symbols from the diff into $EV/signatures-derived.txt (`<name> — <added|removed|
        changed> <path>:<line>` per line: check_review.py reads the name before ` — `) and count the removed or
        changed ones the plan's changed_signatures does not name."""
        removed, added = self.symbol_lines("-"), self.symbol_lines("+")
        rows = []
        for path in sorted(set(removed) | set(added)):
            for name in sorted(set(removed.get(path, {})) | set(added.get(path, {}))):
                r, a = removed.get(path, {}).get(name), added.get(path, {}).get(name)
                if r and a and r[1] == a[1]:
                    continue               # the same declaration moved: no change of signature
                how = "changed" if r and a else "added" if a else "removed"
                rows.append((name, how, f"{path}:{(a or r)[0]}"))
        declared = json.dumps(self.plan.get("changed_signatures") or [], ensure_ascii=False)
        missing = [r for r in rows if r[1] != "added" and not re.search(
            r"(?<![\w$])" + re.escape(r[0]) + r"(?![\w$])", declared)]
        path = os.path.join(self.ev, "signatures-derived.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("".join(f"{n} — {how} {where}\n" for n, how, where in rows))
        self.source(path)
        self.signatures_line = f"signatures: {len(rows)} derived, {len(missing)} not in plan" + (
            f" ({', '.join(n for n, _, _ in missing[:8])}{', …' if len(missing) > 8 else ''})" if missing else "")

    def areas(self):
        declared, na = self.declared_areas()
        self.triggers = self.path_areas()
        for area, where in self.content_areas().items():
            self.triggers.setdefault(area, f"{where} (content)")
        for area, (where, what) in self.sql_areas().items():
            self.triggers.setdefault(area, f"{where} (content: {what})")
        undeclared = [a for a in AREAS if a in self.triggers and a not in declared]
        for area in undeclared:
            self.reason("BLOCKED", f"plan: undeclared risk area {area} ({self.triggers[area]})", 2)
        self.active = [a for a in AREAS if a in declared or a in self.triggers]
        self.undeclared = undeclared

    def embedded(self, docs):
        """Docs that are not safe docs (plan.md §3): a code or build step embeds or runs them, or an agent reads them
        as instructions — _docs.not_safe, the one definition with check_plan.py safe_doc (SKILL.md,
        `*.rules.md`, CLAUDE.md, AGENTS.md, .cursorrules, a prompt file, a doc in a skill's directory, a doc a
        doctest, mdsh, jupytext or MDX build runs), read on the head and the base; or whose file name appears in a
        file that is not a doc. Fail closed when unsure (no _docs: every doc)."""
        if DOCS is None:
            return set(docs)
        out = set()
        for rev in dict.fromkeys((self.head, self.base)):
            tree = git("ls-tree", "-r", "--name-only", rev).splitlines()
            hits = git("grep", "-h", "-I", "-E", DOCS.EMBED_LINES, rev, "--", check=False)
            run_all = bool(git("grep", "-l", "-I", "-E", DOCS.RUN_ALL_LINES, rev, "--", ".", *DOCS.NOT_DOCS,
                               check=False).strip())
            out |= {doc for doc in docs if DOCS.not_safe(doc, tree, hits, run_all, self.paths)}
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
                                *self.production_flags(), *self.static_journal_flags()], capture_output=True,
                               text=True)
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
        found = re.findall(r"^(\S+) critical (\S+:\d+)", text, re.M)
        hits = [(r, w) for r, w in found if r in SET_ASIDE_RULES]
        stray = sorted(set(self.sec_ok) - set(hits))
        if stray:
            raise BadInput("a --sec00N-confirmed, --data002-set-aside or --guard001-set-aside flag names no critical "
                           "finding of that rule in static.txt: " + ", ".join(f"{r} {w}" for r, w in stray))
        self.sec_lines = [f"{r} confirmed by a human: {w} ({self.sec_ok[(r, w)]})" for r, w in sorted(set(hits))
                          if (r, w) in self.sec_ok]
        critical_left = critical - sum(1 for hit in hits if hit in self.sec_ok)
        warns = [f"{m.group(1)} {m.group(2)}" for m in
                 re.finditer(r"^(\S+) warn (\S+:\d+)", text, re.M)]
        shown = f" ({', '.join(warns[:8])}{', …' if len(warns) > 8 else ''})" if warns else ""
        self.static_line = f"static checks: {critical} critical · {warn} warn{shown} · suppressions: {supp}"
        # Every critical finding by rule and place on its own line (the `static checks:` line keeps the form
        # mech_score.py reads), a human set-aside named beside it, so DATA-002 and the others are on the receipt
        if found:
            self.sec_lines = [("static criticals: " + " · ".join(
                f"{r} {w}" + (f" (set aside by a human, {self.sec_ok[(r, w)]})" if (r, w) in self.sec_ok else "")
                for r, w in found[:12]) + (" · …" if len(found) > 12 else ""))] + self.sec_lines
        if critical_left:
            self.reason("BLOCKED", f"static checks: {critical_left} critical finding(s)", 3)

    def static_journal_flags(self):
        """`--journal <file>` for static_check.py when it takes one (DATA-002 reads the journal's
        `expand_task:` entries), so the gate's own run sees what the saved static.txt saw; [] otherwise."""
        try:
            takes = "--journal" in read(os.path.join(HERE, "static_check.py"))
        except OSError:
            takes = False
        return ["--journal", os.path.abspath(self.args.journal)] if takes else []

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

    def earlier_on_head(self, name, keep):
        """[(run name, exit code)] of the earlier runs of <name> (not the newest) for which keep(code) holds,
        unless the run's recorded head (run_logged.py's <dir>/head) names another commit than this receipt's head."""
        out = []
        for _, path in self.all_runs(name)[:-1]:
            head = (self.run_file(path, "head") or "").strip()
            code = self.run_facts(path)[0]
            if head and head != "none" and head != self.head:
                continue
            if keep(code):
                out.append((os.path.basename(path), code))
        return out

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
            if code == 124:                     # A kill at the wait cap is not a test failure
                limit = self.total_limit()
                total = self.run_file(path, "total")
                total = int(total) if total and re.fullmatch(r"\d+", total) else None
                if total is not None and total < limit * 60:
                    continue                    # killed at its own shorter --total: the -r<k> rerun the receipt asks
                self.reason("BLOCKED", f"{label}: {run} timed out at gate_total_minutes ({limit} min), then {name} "
                                       "passed on retry — a kill at the cap is not a flaky test"
                            + self.raise_cap(earlier, limit, self.run_facts(path)[1], out), 7)
                return None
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
                self.wait("secrets", tool, f"secret scan: {tool} unavailable here", 3)
            elif tool in configured:
                parts.append(f"{tool} configured, not run")
                self.reason("BLOCKED", f"secret scan: {tool} configured but not run", 3)
            elif installed and tool != "detect-secrets":
                parts.append(f"{tool} installed, not run")
                self.reason("UNVERIFIED", f"secret scanner {tool} is installed but was not run over BASE..HEAD", 3)
        self.scanner_line = "secret scanner: " + (" · ".join(parts) if parts else "not configured, none installed")

    def sast_files(self, tool):
        """The changed production files a SAST tool reads, [] when it has none to read."""
        prod = [p for r in self.rows if r[3] != "D" for p in [r[5]] if is_production(p, self.production_paths)]
        if tool == "semgrep":
            return prod
        if tool == "bandit":
            return [p for p in prod if p.endswith(".py")]
        if tool == "gosec":
            return [p for p in prod if p.endswith(".go")]
        rails = "rails" in git("show", f"{self.base}:Gemfile", check=False).lower() and self.exists(
            "config/application.rb", (self.base,))
        return [p for p in prod if p.endswith((".rb", ".erb", ".haml", ".slim"))] if rails else []

    def sast_configured(self, tool):
        files = SAST[tool][1]
        if any(self.exists(f, (self.base,)) for f in files) or (tool == "semgrep" and git(
                "ls-tree", "--name-only", self.base, ".semgrep/", check=False).strip()):
            return True
        if tool == "bandit" and re.search(r"(?m)^\[tool\.bandit\]", git("show", f"{self.base}:pyproject.toml",
                                                                         check=False)):
            return True
        hooks = "".join(git("show", f"{self.base}:{n}", check=False)
                        for n in (".pre-commit-config.yaml", ".pre-commit-config.yml"))
        lint = "".join(git("show", f"{self.base}:{n}", check=False)
                       for n in (".golangci.yml", ".golangci.yaml", ".golangci.toml", ".golangci.json"))
        return bool(re.search(rf"\b{tool}\b", hooks)) or (tool == "gosec" and bool(re.search(r"\bgosec\b", lint)))

    def sast_problem(self, tool, cmd, files):
        """Why a SAST run is not the command of gate.md step 3 (None when it is)."""
        try:
            argv = shlex.split(cmd or "")
        except ValueError:
            return "its command line does not parse"
        found = shutil.which(tool)
        if not argv or not (argv[0] == tool or (found and os.path.realpath(argv[0]) == os.path.realpath(found))):
            return f"its program is not the installed {tool}"
        args = argv[1:]
        joined = " ".join(args)
        if tool == "semgrep":
            if "--metrics=off" not in args and not any(a == "--metrics" and args[i + 1:i + 2] == ["off"]
                                                       for i, a in enumerate(args)):
                return "no `--metrics off` (semgrep must send nothing out)"
            if not flag_values(args, ("--config", "-c", "-f")):
                return "no --config: the base's .semgrep.yml or .semgrep/ (no registry rules: they download)"
            if "--error" not in args:
                return "no --error (findings would exit 0)"
        elif tool == "bandit" and not re.search(r"(?:^|\s)(?:-lll|--severity-level[ =]high)(?:\s|$)", joined):
            return "not `--severity-level high`"
        elif tool == "gosec" and not re.search(r"(?:^|\s)-severity[ =]high(?:\s|$)", joined):
            return "not `-severity high`"
        elif tool == "brakeman" and not re.search(r"(?:^|\s)-w3(?:\s|$)", joined):
            return "not `-w3`"
        problem = self.sast_config_problem(tool, args)
        if problem:
            return problem
        named = {re.sub(r"^\./", "", a).rstrip("/") for a in args}
        for path in files:
            d = os.path.dirname(path)
            if tool == "gosec":
                ok = "..." in named or d in named or (d + "/...") in named or any(
                    n.endswith("/...") and (d + "/").startswith(n[:-3]) for n in named)
            else:
                ok = path in named
            if not ok:
                return f"it does not read the changed file {path}"
        return None

    def base_config(self, path, tool):
        """True when the base holds this SAST config (pyproject.toml only with a [tool.bandit] table)."""
        if path == ".semgrep":
            return bool(git("ls-tree", "--name-only", self.base, ".semgrep/", check=False).strip())
        if path == "pyproject.toml":
            return bool(re.search(r"(?m)^\[tool\.bandit\]", git("show", f"{self.base}:pyproject.toml", check=False)))
        return self.exists(path, (self.base,))

    def sast_config_problem(self, tool, args):
        """A SAST run reads the base's config, never the branch's: every config flag names
        <G>/sast-config/<base path>, byte for byte the base's file (or `.semgrep/` tree), and a config the base has
        must be passed. Brakeman reads config/brakeman.* on its own, so a branch change to them needs the flag."""
        root = os.path.realpath(os.path.join(self.g, "sast-config"))
        changed = set(git("diff", "--name-only", "--no-renames", self.base, "HEAD", check=False).split())
        if tool == "bandit" and any(a in ("-r", "--recursive") for a in args):
            return "-r reads the branch's own .bandit: name the files"
        for flags, names in SAST_CONFIG[tool]:
            given = []
            for value in flag_values(args, flags):
                real = os.path.realpath(value)
                rel = os.path.relpath(real, root)
                if not os.path.isabs(value) or rel.startswith("..") or rel not in names:
                    return (f"its {flags[0]} {value} is not a copy of the base's config in $G/sast-config/ "
                            f"({' or '.join(names)})")
                if not self.base_config(rel, tool):
                    return f"its {flags[0]} names {rel}, which the base does not have"
                if os.path.isdir(real):
                    want = sorted(git("ls-tree", "-r", "--name-only", self.base, rel + "/", check=False).split())
                    have = sorted(os.path.relpath(os.path.join(d, f), os.path.dirname(real))
                                  for d, _, fs in os.walk(real) for f in fs)
                    same = want == have and all(git("show", f"{self.base}:{f}", check=False) ==
                                                read(os.path.join(os.path.dirname(real), f)) for f in want)
                else:
                    same = os.path.isfile(real) and git("show", f"{self.base}:{rel}", check=False) == read(real)
                if not same:
                    return f"$G/sast-config/{rel} is not the base's {rel}"
                if os.path.isfile(real):
                    self.source(real)
                given.append(rel)
            on_base = [n for n in names if self.base_config(n, tool)]
            if on_base and not given:
                return (f"it does not pass the base's {on_base[0]} ({flags[0]} \"$G/sast-config/{on_base[0]}\", "
                        f"copied with git show)")
            if tool == "brakeman" and not given and changed & set(names):
                return f"the branch changes {sorted(changed & set(names))[0]}, which brakeman reads on its own"
        return None

    def sast(self):
        """Semgrep (with a repo config), bandit (Python), gosec (Go), brakeman (Rails) over the changed files, each
        in <G>/sast-<tool>; a high or critical finding blocks, and so does a configured tool that did not run."""
        parts, installed_any = [], False
        for tool, (finding_code, _) in SAST.items():
            installed = shutil.which(tool) is not None
            installed_any |= installed
            configured = self.sast_configured(tool)
            files = self.sast_files(tool)
            run = self.newest_run(f"sast-{tool}")
            unavailable = os.path.join(self.ev, f"sast-{tool}-unavailable.log")
            if not files and not run:
                if configured and tool == "semgrep":
                    parts.append(f"{tool} not applicable (no changed production file)")
                continue
            if tool == "semgrep" and not configured and not run:
                continue                    # semgrep runs only with the repo's own rules
            if run:
                code, _, cmd = self.run_facts(run)
                self.env_check(f"sast {tool}", run)
                for earlier in self.earlier_runs(f"sast-{tool}", (finding_code,)):
                    self.reason("BLOCKED", f"sast: {tool} reported a high or critical finding in {earlier}", 3)
                problem = self.sast_problem(tool, cmd, files)
                if problem:
                    parts.append(f"{tool} not counted")
                    self.reason("BLOCKED" if configured else "UNVERIFIED",
                                f"sast: {os.path.basename(run)} is not the {tool} run of gate.md step 3: {problem}", 3)
                elif code == 0:
                    parts.append(f"{tool} exit 0")
                elif code == finding_code:
                    parts.append(f"{tool} exit {code} (findings)")
                    self.reason("BLOCKED", f"sast: {tool} reported a high or critical finding", 3)
                else:
                    parts.append(f"{tool} exit {code}")
                    self.reason("BLOCKED" if configured else "UNVERIFIED",
                                f"sast: {tool} did not run (exit {code})", 3)
            elif configured and not installed and os.path.isfile(unavailable) and self.fresh(unavailable):
                self.source(unavailable)
                parts.append(f"{tool} unavailable here (awaiting a human)")
                self.wait("sast", tool, f"sast: {tool} unavailable here", 3)
            elif configured:
                parts.append(f"{tool} configured, not run")
                self.reason("BLOCKED", f"sast: {tool} configured but not run", 3)
            elif installed:
                parts.append(f"{tool} installed, not run")
                self.reason("UNVERIFIED", f"sast: {tool} is installed but was not run over the changed files", 3)
        self.sast_line = "sast: " + (" · ".join(parts) if parts else
                                     "none installed" if not installed_any else "not applicable")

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
        lines, critical, listed = [], 0, []
        for i, (text, code) in enumerate(runs):
            summary = STORE.findall(text)
            if code == "0" and not summary and re.search(r"^store: not applicable\s*$", text, re.M):
                lines.append("store: not applicable")
                if mobile:
                    self.reason("UNVERIFIED", f"store checks: {mobile_note}", 5)
            elif code not in ("0", "2") or not summary:
                lines.append(f"store: did not run (exit {code})")
                self.reason("UNVERIFIED", "store checks did not run", 5)
            else:
                c, warn, pre, unresolved, ids = summary[-1]
                lines.append(f"store: {c} critical · {warn} warn" + (f" ({pre} pre-existing)" if pre else "") +
                             f" · unresolved: {unresolved}")
                critical += int(c) or (code == "2")
                listed += [(i, one) for one in re.split(r", (?=[A-Z][A-Z0-9]*-\d+ )", ids.strip()) if one] if ids \
                    else []
        self.store_line = lines[-1] if len(lines) == 1 else \
            lines[0] + " · merged manifest: " + "; ".join(l[len("store: "):] for l in lines[1:])
        # A pre-existing critical finding store_check.py lists as not this diff's (its summary's
        # `· pre-existing critical (not this diff): <ids>`, not counted in <c>) is no gate block once the gate's own
        # diff agrees (store_touch); one it does not agree on is counted back and blocks.
        ids, back = [], []
        for i, one in listed:
            why = self.store_touch(one, [text for text, _ in runs])
            if why and one not in [b for b, _ in back]:
                back.append((one, why))
            elif not why and one not in ids:
                ids.append(one)
        ids = [one for one in ids if one not in [b for b, _ in back]]
        self.store_pre_line = "store: pre-existing critical (not this diff): " + ", ".join(ids) if ids else None
        for one in ids:         # receipt.json needs_human.handover: journal it, no stop
            ask = f"needs_human: fix pre-existing store issue {one} in its own task"
            if ask not in self.handover:
                self.handover.append(ask)
        for one, why in back:
            self.reason("BLOCKED", f"store compliance: {one} is listed as pre-existing and not this diff's, but {why} "
                                   "(store.md §2: it blocks)", 5)
        if critical:
            pre = sum(int(found[-1][2] or 0) for found in (STORE.findall(text) for text, _ in runs) if found)
            self.reason("BLOCKED", f"store compliance: {critical} critical finding(s)" +
                        (f", {pre} pre-existing (store.md §2: a separate task first, or needs_human)" if pre else ""), 5)

    def store_touch(self, one, texts):
        """Why the pre-existing store critical `one` (`<CODE> <path>:<line>`, as store_check.py lists it
        under `pre-existing critical (not this diff):`) still blocks, or None when it does not. The gate checks the
        listing against its own diff, whatever --scoped-base store_check.py was given:
          - mode full: every critical finding blocks;
          - a finding line `<CODE> critical <path>:<line> … [pre-existing, not this diff]` (or `[pre-existing: same
            as a tracked line, not this diff]`) must be in store.txt;
          - its file (an IOS-003 bundle: any file in it) must be no path of this diff;
          - the diff must touch no store surface (STORE_SURFACE, store.md §1), on either platform."""
        if self.args.mode != "scoped":
            return "mode full: every critical finding blocks"
        m = re.fullmatch(r"(\S+) (.+):(\d+)", one)
        if not m:
            return "the id cannot be read as `<CODE> <path>:<line>`"
        code, path, line_no = m.groups()
        marked = re.compile(r"^" + re.escape(code) + r" critical " + re.escape(path) + ":" + line_no +
                            r" .*\[pre-existing(?:: same as a tracked line)?, not this diff\]\s*$", re.M)
        if not any(marked.search(text) for text in texts):
            return "store.txt has no finding line for it marked `[pre-existing, not this diff]`"
        hit = next((p for p in self.paths if p == path or p.startswith(path.rstrip("/") + "/")), None)
        if hit:
            return f"this diff touches {hit}"
        surface = store_surface()
        if surface is None:
            return "store_check.py exports no STORE_SURFACE"
        surface = next((p for p in self.paths if any(rx.search(p) for rx in surface)), None)
        if surface:
            return f"this diff touches the store surface {surface}"
        return None

    # ---- run directories -----------------------------------------------------------------------
    def run_facts(self, run):
        """(exit code or None, elapsed seconds or None, command text or None) of a run_logged.py start directory.
        A run `start --reuse` copied from an earlier one (its `reused` file) is that run only when its recorded head
        and tree are this gate's HEAD and HEAD's tree (the gate's tree is clean); else its exit is not read."""
        for name in ("exit", "killed", "cmdline", "env", "out.log", "started", "reused", "tree"):
            self.source(os.path.join(run, name))
        reuse = Gate.reuse_problem(self, run)
        if reuse:
            self.reason("UNVERIFIED", f"{os.path.basename(run)}: reused, but {reuse}: it is not a run of this head",
                        7)

        def number(name):
            try:
                return int(read(os.path.join(run, name)).strip())
            except (OSError, ValueError):
                return None
        code = number("killed") if number("killed") is not None else number("exit")
        code = None if reuse else code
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

    def reuse_problem(self, run):
        """None for a run that was not reused, or one reused on this head and tree; else what differs."""
        path = os.path.join(run, "reused")
        if not os.path.isfile(path):
            return None
        head = (read(os.path.join(run, "head")) if os.path.isfile(os.path.join(run, "head")) else "").strip()
        tree = (read(os.path.join(run, "tree")) if os.path.isfile(os.path.join(run, "tree")) else "").strip()
        want = git("rev-parse", "--verify", "--quiet", f"{self.head}^{{tree}}", check=False).strip()
        if not head or not self.same_commit(head, self.head):
            return f"its head {head[:12] or 'is not recorded'} is not HEAD {self.head[:12]}"
        if not tree or tree != want:
            return f"its tree {tree[:12] or 'is not recorded'} is not HEAD's tree {want[:12]}"
        if os.path.isfile(os.path.join(run, "killed")):
            return "the run it copies was killed"
        return None

    def reused_ok(self, run):
        """True for a run copied by `start --reuse` from an earlier run of this head and tree."""
        return bool(run) and os.path.isfile(os.path.join(run, "reused")) and Gate.reuse_problem(self, run) is None

    def host_check(self, label, cmd):
        """A test command line that names a host other than the loopback or a reserved test name (TEST_HOST,
        LOCAL_HOST) is BLOCKED with the host: a gate or oracle test never reaches a shared, staging or production
        host. Install commands are not test commands."""
        hosts = sorted({h for m in TEST_HOST.finditer(cmd or "") for h in m.groups() if h and not LOCAL_HOST.match(h)})
        if hosts:
            self.reason("BLOCKED", f"tests: {label} names the host {', '.join(hosts[:3])} (only localhost, 127.0.0.1, "
                                   "::1, *.local, *.test or *.invalid; gate.md step 7)", 7)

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

    def outcome(self, label, code, step, elapsed=None):
        if code is None:
            self.reason("UNVERIFIED", f"{label} did not finish (no exit code: call `wait` again)", step)
        elif code == 0:
            return True
        elif code == 124:
            minutes = f" after {max(1, round(elapsed / 60))} min" if elapsed is not None else ""
            self.reason("BLOCKED", f"{label} timed out{minutes}", step)
        elif code == 125:
            self.reason("BLOCKED", f"{label} timed out", step)
        elif code > 128:
            self.reason("BLOCKED", f"{label} was killed by a signal", step)
        else:
            self.reason("BLOCKED", f"{label} failed (exit {code})", step)
        return False

    def wait_cap_check(self, label, run, code, elapsed, step=8):
        """An oracle, mutation or CI-watch wait is capped at WAIT_CAP seconds (gate_total_minutes caps only
        cmd-* runs): a larger --total, or a run that lasted longer without being killed, is UNVERIFIED."""
        total = Gate.run_file(self, run, "total")
        if total and re.fullmatch(r"\d+", total) and int(total) > WAIT_CAP:
            self.reason("UNVERIFIED", f"{label}: waited with --total {total}, more than the {WAIT_CAP} s cap of "
                                      "oracle, mutation and CI-watch waits", step)
        elif elapsed is not None and code not in (124, 125) and elapsed > WAIT_CAP + 60:
            self.reason("UNVERIFIED", f"{label}: ran {elapsed // 60} min, longer than the {WAIT_CAP} s cap of oracle, "
                                      "mutation and CI-watch waits", step)

    # ---- step 7: commands ------------------------------------------------------------------------
    def run_file(self, run, name):
        """The stripped text of a one-line file run_logged.py wrote into a run directory, or None."""
        path = os.path.join(run, name)
        if not os.path.isfile(path):
            return None
        self.source(path)
        return read(path).strip()

    def discover_runs(self, roles, names):
        """With --runs, the role and source each run directory records (run_logged.py --role, --source). A flag
        that says otherwise is a conflict: UNVERIFIED. Returns {name: source} for the recorded sources."""
        recorded = {}
        if not self.args.runs:
            return recorded
        if os.path.realpath(self.args.runs) != os.path.realpath(self.g):
            raise BadInput(f"--runs {self.args.runs}: give the gate directory <G> itself")
        self.source_fixes = []
        for name in names:
            runs = self.all_runs(name)
            srcs = []
            for _, run in runs:
                role = self.run_file(run, "role")
                if role is not None and role not in ROLES:
                    raise BadInput(f"{os.path.basename(run)}/role: `{role}` is not one of {', '.join(sorted(ROLES))}")
                if role and name in roles and roles[name] != role:
                    self.reason("UNVERIFIED", f"--runs: {os.path.basename(run)} records role {role}, the flags say "
                                              f"{roles[name]}", 7)
                elif role:
                    roles.setdefault(name, role)
                srcs.append((run, (self.run_file(run, "source") or "").split("\n")[0].strip()))
            # E-L13: the newest run's source is the command's source. An earlier run that recorded another source is
            # excused only when it exited 0 and a later run of it on the same head (this receipt's) records the
            # newest source: it stays on the receipt as `source corrected:`. Any other difference is UNVERIFIED.
            final = srcs[-1][1] if srcs and srcs[-1][1] else next((src for _, src in reversed(srcs) if src), "")
            for k, (run, src) in enumerate(srcs):
                if not src or src == final:
                    continue
                head = (self.run_file(run, "head") or "").strip()
                later = [r for r, s2 in srcs[k + 1:] if s2 == final and
                         (self.run_file(r, "head") or "").strip() == head]
                if self.run_facts(run)[0] == 0 and head == self.head and later:
                    self.source_fixes.append(f"source corrected: {os.path.basename(run)} (exit 0, --source {src}) "
                                             f"→ {os.path.basename(later[0])} (--source {final}); the earlier run "
                                             "stays in <G>")
                else:
                    self.reason("UNVERIFIED", f"--runs: the runs of {name} record different sources "
                                              f"({src}, {final})", 7)
            if final:
                recorded[name] = final
        given = set(self.args.source)
        for name, src in sorted(recorded.items()):
            if given and src not in given:
                self.reason("UNVERIFIED", f"--runs: {name} records source {src}, which no --source flag names", 7)
        return recorded

    def register_check(self):
        """E-M5: with --runs-register "$RUNS", every run directory under <G> that the register lists (one line per
        `run_logged.py start --register`: `<time> <directory> <pid>`) must still exist: a deleted run (a failed cmd-1
        removed before a rerun) is UNVERIFIED. Directories outside <G> are not this gate's."""
        path = self.args.runs_register
        if not path:
            return
        try:
            lines = read(path).splitlines()
        except FileNotFoundError:
            self.reason("UNVERIFIED", f"runs register: {path} does not exist, so the runs this gate started cannot be "
                                      "checked (gate.md step 7: `start … --register \"$RUNS\"`)", 7)
            return
        root = os.path.realpath(self.g)
        gone = []
        for line in lines:
            parts = line.split(" ")
            if len(parts) < 3 or not parts[-1].isdigit():
                continue
            work = " ".join(parts[1:-1])
            real = os.path.realpath(work)
            if real != root and real.startswith(root + os.sep) and not os.path.isdir(work):
                rel = os.path.relpath(real, root)
                if rel not in gone:
                    gone.append(rel)
        for rel in gone:
            self.reason("UNVERIFIED", f"runs register: $G/{rel} was started (listed in {path}) but its run directory "
                                      "is gone: an earlier run is never deleted (gate.md step 7)", 7)

    def total_limit(self):
        """gate_total_minutes of .aas/config (default GATE_MINUTES): the longest a gate command may run."""
        values = self.config_list("gate_total_minutes")
        if not values:
            return GATE_MINUTES
        if len(values) != 1 or not re.fullmatch(r"[1-9]\d{0,3}", values[0]):
            raise BadInput(f".aas/config: gate_total_minutes must be a whole number of minutes, not {', '.join(values)}")
        return int(values[0])

    def raise_cap(self, cmd, limit, elapsed, out):
        """The direct exit of a cmd-* run that needs more than gate_total_minutes, appended to its reason and kept
        in receipt.json `needs_human`. The estimate comes from the runner's last progress percentage when it prints
        one (pytest `[ 45%]`, Gradle `45% EXECUTING`); otherwise it is only "more than" the cap."""
        minutes = (elapsed or limit * 60) / 60
        pct = [int(a or b) for a, b in re.findall(r"\[\s*(\d{1,3})%\]|(?<!\S)(\d{1,3})% EXECUTING",
                                                  ANSI.sub("", out or ""))]
        need = round(minutes * 100 / pct[-1]) if pct and 0 < pct[-1] < 100 else None   # about: a second of clock drift is not a minute
        if need is not None and need <= limit:
            need = None
        want = min(9999, max(limit + 10, int(math.ceil((need * 1.25 if need else limit * 2) / 10.0)) * 10))
        shown = " ".join((cmd or "the command").split())
        shown = shown if len(shown) <= 120 else shown[:117] + "…"
        return self.direct_exit(f"needs_human: set gate_total_minutes: {want} in .aas/config — {shown} needs " +
                                (f"about {need} minutes" if need else f"more than {limit} minutes"))

    def direct_exit(self, line):
        """Keep `line` in receipt.json needs_human.direct_exit (a stop: unblock.md row 9, never the ladder) and
        return the suffix of the reason that asks for it."""
        direct = self.__dict__.setdefault("direct", [])
        if line not in direct:
            direct.append(line)
        return f" — direct exit (unblock.md), not a ladder case: {line}"

    def cap_kill(self, label, run, code):
        """(how, direct-exit suffix) of an oracle or mutation run killed at a cap, else ('', ''). oracle.py's own
        line `timeout cap: <run> killed at <N>s — needs_human: <ask>` (a run killed at the spec's timeout, exit
        124) gives `needs_human: <ask> — <run> killed at <N>s`; a run killed at its --total wait cap (exit 124,
        no such line) gives `needs_human: raise the cap or split the suite — <label> was killed at the 3600 s
        wait cap (exit 124)`."""
        out = os.path.join(run, "out.log") if run else ""
        hits = re.findall(r"^timeout cap: (.+?) — (needs_human: \S.*?)\s*$",
                          read(out) if out and os.path.isfile(out) else "", re.M)
        if hits:
            return "killed at the oracle spec's timeout", \
                Gate.direct_exit(self, f"{hits[-1][1]} — {hits[-1][0]}")
        if code == 124:
            return "killed at its --total wait cap", Gate.direct_exit(
                self, f"needs_human: raise the cap or split the suite — {label} was killed at the {WAIT_CAP} s wait "
                      "cap (exit 124)")
        return "", ""

    def commands(self):
        roles = {}
        for value in self.args.role:
            name, _, role = value.partition("=")
            if role not in ROLES or not re.fullmatch(r"cmd-\d+", name):
                raise BadInput(f"--role {value}: give cmd-<n>=<{'|'.join(sorted(ROLES))}>")
            roles[name] = role
        names = sorted({re.sub(r"-r\d+$", "", os.path.basename(p))
                        for p in glob.glob(os.path.join(glob.escape(self.g), "cmd-*")) if os.path.isdir(p)},
                       key=lambda s: int(re.sub(r"\D", "", s) or 0))
        recorded = self.discover_runs(roles, names)
        if recorded:
            self.args.source = list(self.args.source) + sorted(set(recorded.values()) - set(self.args.source))
        sources = self.cmd_sources = self.source_lines()
        limit = self.limit_minutes = self.total_limit()
        for name in names:
            if name not in roles:
                raise BadInput(f"{name}: give its role with --role {name}=<{'|'.join(sorted(ROLES))}>")
        for name in roles:
            if name not in names:
                raise BadInput(f"--role {name}: no run directory {name} in {self.g}")
        junits = {}
        for value in self.args.junit:
            run_name, _, report = value.partition("=")
            if not re.fullmatch(r"cmd-\d+", run_name) or not report:
                raise BadInput(f"--junit {value}: give cmd-<n>=<path of the JUnit XML report the run wrote>")
            if run_name not in names:
                raise BadInput(f"--junit {value}: no run directory {run_name} in {self.g}")
            junits.setdefault(run_name, []).append(report)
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
            if roles[name] == "test":
                self.host_check(label, cmd)
            if runs[-1][0] > 3 or len(runs) > 3:
                self.reason("BLOCKED", f"{name} was run {max(len(runs), runs[-1][0])} times: a command runs at most "
                                       f"3 times ({name}, -r2, -r3)", 7)
            elif code == 0 and len(runs) > 1:
                line = self.retry_check(name, roles[name], runs, cmd)
                if line:
                    self.retried.append(line)
            env = self.env_check(label, run)
            if self.full_rule(roles[name]):
                for passed in self.env_of(run)[1]:
                    if RUNNER_OPTION_ENV.search(passed):
                        self.reason("UNVERIFIED", f"{label}: mode full, but it was passed {passed}, a variable a "
                                                  "runner can read options or a test selection from: a full run "
                                                  "is not given one (gate.md step 7)", 7)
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
                        cases = report_cases(report)
                        n = sum(1 for e in cases if "skip" not in (e.get("status") or "").lower())
                        failed = sum(1 for e in cases for f in e if f.tag in ("failure", "error"))
                        if failed:
                            self.reason("BLOCKED", f"tests: the maestro JUnit report of {os.path.basename(run)} "
                                                   f"lists {failed} failed flow(s)", 7)
                    except ValueError as err:
                        self.reason("UNVERIFIED", f"tests: the maestro JUnit report {report} {err}", 7)
                    except (ET.ParseError, OSError):
                        self.reason("UNVERIFIED", f"tests: the maestro JUnit report {report} does not parse", 7)
                count_from = ""
                for report in junits.get(name, []):
                    got = self.junit_count(run, report)
                    if got is not None:
                        n, count_from = got, f" from {os.path.basename(report)}"
                tap_problem = None
                if n is None:
                    n, tap_problem = self.tap_count(out)
                    count_from = " from TAP" if n is not None else ""
                    if tap_problem:
                        self.reason("UNVERIFIED", f"tests: {os.path.basename(run)}/out.log: {tap_problem}: the count "
                                                  "does not stand (gate.md step 7)", 7)
                if n is None and not tap_problem and self.count_pattern() is not None:
                    hits = list(self.count_pattern().finditer(ANSI.sub("", out)))
                    if hits:
                        last = hits[-1].group(1) if hits[-1].lastindex else hits[-1].group(0)
                        n = int(last) if re.fullmatch(r"\s*\d+\s*", last or "") else None
                        count_from = " from count_pattern" if n is not None else ""
                extra = f"   ({n} tests{count_from})" if n is not None else ""
                if n is None and tap_problem:
                    pass
                elif n is None:
                    self.reason("UNVERIFIED", f"tests: no count in {os.path.basename(run)}/out.log (give the run's "
                                              f"JUnit XML report as --junit {name}=<path inside {os.path.basename(run)}/>"
                                              ", print TAP, or ask a human for `count_pattern: <regex>` in "
                                              ".aas/config; gate.md step 7)", 7)
                elif n == 0:
                    self.reason("UNVERIFIED", f"{label} ran 0 tests", 7)
                else:
                    tests_ran.append((name, cmd))
                    self.green_logs.append(out)
                    if self.full_rule(roles[name]):
                        base_text = self.base_count_check(label, name, n, cmd)
                        if base_text:
                            extra = extra[:-1] + base_text + ")"
            own = {recorded[name]: sources[recorded[name]]} if name in recorded else sources
            key = self.matching_source(cmd, own, roles[name]) if cmd else None
            shown_source = None
            narrowed = self.narrowed_by(cmd, own, roles[name]) if cmd and not key and self.full_rule(roles[name]) \
                else []
            if narrowed:
                # A filtered or narrowed command is not a full run, whatever its source
                self.reason("UNVERIFIED", f"{label}: mode full, but the command adds {' '.join(narrowed[:6])}"
                                          f"{' …' if len(narrowed) > 6 else ''} to its source's command, which may "
                                          "narrow the run (a path, a test filter such as -k, -t, --grep, -run, "
                                          "--filter, --tests, -only-testing:, ::, a filter after --, or a NAME=value "
                                          "the source does not set): a filtered run is not a full run; run the "
                                          "source's command as it is (only a verbose, cache-bust or no-color flag "
                                          "may follow; gate.md step 7)", 7)
            elif not key:
                self.reason("UNVERIFIED", f"{label}: not the command of a --source line read at the base "
                                          f"({', '.join(own) or 'no --source given'}): give the line of the plan's "
                                          "`cmd_source` that holds it as --source <file>:<line>, or --source standard "
                                          "for a stack's own runner; a script of the repo counts only through a "
                                          "machine-readable line that runs it or a `gate_cmd:` line of .aas/config "
                                          "(gate.md step 7)", 7)
            else:
                shown_source, problem = self.source_problem(key, cmd, roles[name])
                if problem:
                    self.reason("UNVERIFIED", f"{label}: {problem}", 7)
                elif self.full_rule(roles[name]):
                    self.full_run_checks(label, run, cmd, key, shown_source)
            total = self.run_file(run, "total")
            total = int(total) if total and re.fullmatch(r"\d+", total) else None
            over = elapsed is not None and code not in (124, 125) and elapsed > limit * 60 + 60
            if total is not None and total > limit * 60:
                self.reason("UNVERIFIED", f"{label}: waited with --total {total}, more than gate_total_minutes "
                                          f"({limit} min)" + (self.raise_cap(cmd, limit, elapsed, out) if over else ""), 7)
            elif over:
                self.reason("UNVERIFIED", f"{label}: ran {elapsed // 60} min, longer than gate_total_minutes "
                                          f"({limit} min) allows" + self.raise_cap(cmd, limit, elapsed, out), 7)
            if code == 124 and total is not None and total < limit * 60:
                self.reason("BLOCKED", f"{label} timed out at its --total {total}, under gate_total_minutes "
                                       f"({limit} min): start it again (-r<k>) and wait with --total {limit * 60}", 7)
            elif code == 124:
                # The cap is a kill; a command that needs longer is a direct exit, never a ladder case
                minutes = max(1, round(elapsed / 60)) if elapsed is not None else limit
                self.reason("BLOCKED", f"{label} timed out after {minutes} min" + self.raise_cap(cmd, limit, elapsed,
                                                                                               out), 7)
            else:
                self.outcome(label, code, 7, elapsed)
            if cmd:
                executables |= self.script_paths(cmd)
            text = cmd if cmd else "(command line not recorded)"
            shown = f"exit {code}" if code is not None else "no exit code"
            self.cmd_lines.append(f"  {roles[name]:<9} {os.path.basename(run)}: {text}   {shown}   "
                                  f"{elapsed if elapsed is not None else '?'}s{extra}   {env}"
                                  + (f"   source {shown_source}" if shown_source else ""))
        gate_files = {os.path.normpath(g) for g in self.args.gate_file}
        for path in sorted(executables - gate_files):
            self.reason("UNVERIFIED", f"gate file not declared: {path} is run by a gate command but was not "
                                      "given to locked_files.py with --gate-file", 4)
        self.fast_path = False
        # tier S (every file a safe doc) in mode full runs the tests (no docs fast path) but, as the fast path,
        # has no production change for the oracle, the red-first check or the mutants to prove
        self.docs_only = self.tier_value == "S"
        if not names:
            if early:
                self.cmd_lines = ["  commands skipped: an earlier step blocked"]
            elif self.tier_value == "S" and self.args.mode != "full":
                self.fast_path = True
                self.cmd_lines = [f"  docs_fast_path: skipped lint and tests for {len(self.paths)} doc file(s)"]
            else:
                # Mode full has no docs fast path; a full gate runs the tests, docs or not
                self.reason("UNVERIFIED", f"no test command is configured for mode {self.args.mode}" +
                            (" (mode full runs the whole suite even for docs: no docs fast path)"
                             if self.tier_value == "S" else ""), 7)
        elif not any(r == "test" for r in roles.values()) and (self.tier_value != "S" or self.args.mode == "full"):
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
                log = os.path.join(dep, "out.log")
                uncovered = self.uncovered_dependants(read(log) if os.path.isfile(log) else "",
                                                      [c for _, c in tests_ran if c])
                if uncovered:
                    self.reason("UNVERIFIED", f"scoped mode: the dependants output names {len(uncovered)} test file(s) "
                                              f"the scoped test command does not run ({', '.join(uncovered[:5])}"
                                              f"{', …' if len(uncovered) > 5 else ''}): run full mode", 7)
            elif self_computing:
                self.scoped_line = f"scoped tests: {self_computing[0]} · dependants from: the runner itself"
            else:
                self.reason("UNVERIFIED", "scoped mode: no record of how the dependant set was computed "
                                          f"({os.path.join(os.path.basename(self.g), 'dependants')} missing)", 7)

    def junit_count(self, run, report):
        """The number of test cases (skipped ones aside) in the JUnit XML report `report`, which the run wrote
        inside its own directory (<run>/…, written after it started); a failed or errored case is BLOCKED. None, with
        the reason written, when the report does not count."""
        label = os.path.basename(run)
        path = report if os.path.isabs(report) else os.path.join(run, report) \
            if not os.path.exists(report) else os.path.abspath(report)
        real, home = os.path.realpath(path), os.path.realpath(run)
        if not real.startswith(home + os.sep) or not os.path.isfile(real):
            self.reason("UNVERIFIED", f"tests: the JUnit report {report} is not a file inside {label}/ (the run "
                                      "writes it there)", 7)
            return None
        started = self.run_file(run, "started")
        if started and re.fullmatch(r"\d+", started) and os.path.getmtime(real) < int(started) - 1:
            self.reason("UNVERIFIED", f"tests: the JUnit report {report} was written before {label} started", 7)
            return None
        self.source(real)
        try:
            cases = report_cases(real)
        except ValueError as err:
            self.reason("UNVERIFIED", f"tests: the JUnit report {report} of {label} {err}", 7)
            return None
        except (ET.ParseError, OSError):
            self.reason("UNVERIFIED", f"tests: the JUnit report {report} of {label} does not parse", 7)
            return None
        failed = sum(1 for e in cases if any(f.tag in ("failure", "error") for f in e))
        if failed:
            self.reason("BLOCKED", f"tests: the JUnit report {report} of {label} lists {failed} failed test(s)", 7)
        return sum(1 for e in cases if not any(f.tag == "skipped" for f in e))

    @staticmethod
    def tap_count(text):
        """(count, problem) of TAP output: the number of test lines (`ok <n>`, `not ok <n>`, `# SKIP` ones
        aside) at the outermost level (the least indented plan line's; a nested subtest's lines are its parent's)
        when the output has a plan line `1..<n>` there. The plans at that level must add up to the
        test lines there, and `Bail out!` stops the run; either is a problem and no count. (None, None) when the
        output is not TAP."""
        text = ANSI.sub("", text)
        plans = [(len(m.group(1)), int(m.group(2))) for m in re.finditer(r"^([ \t]*)1\.\.(\d+)[ \t]*(?:#[^\n]*)?$", text, re.M)]
        if not plans:
            return None, None
        if re.search(r"^[ \t]*Bail out!", text, re.M):
            return None, "the TAP output says `Bail out!` (the run stopped)"
        level = min(indent for indent, _ in plans)
        lines = [m.group(2) for m in re.finditer(r"^([ \t]*)(?:not )?ok[ \t]+\d+\b([^\n]*)$", text, re.M)
                 if len(m.group(1)) == level]
        planned = sum(n for indent, n in plans if indent == level)
        if len(lines) != planned:
            return None, f"the TAP plan says {planned} test(s) but the output has {len(lines)} test line(s)"
        n = sum(1 for rest in lines if not re.search(r"#\s*skip\b", rest, re.I))
        return (n if lines or planned == 0 else None), None

    def count_pattern(self):
        """The compiled `count_pattern: <regex>` of the main checkout's .aas/config (human-written; its first
        group, or the whole match, is the number of tests run, the last match counting), or None."""
        if "_count_pattern" not in self.__dict__:
            self._count_pattern = None
            path = self.aas_config_path()
            if os.path.isfile(path):
                values = [m.group(1) for m in (re.match(r"\s*count_pattern\s*:\s*(\S.*?)\s*$", l)
                                               for l in read(path).splitlines()) if m]
                if len(values) > 1:
                    raise BadInput(f"{path}: count_pattern is given {len(values)} times")
                if values:
                    self.source(path)
                    try:
                        self._count_pattern = re.compile(values[0], re.M)
                    except re.error as err:
                        raise BadInput(f"{path}: count_pattern does not compile: {err}")
        return self._count_pattern

    def home_check(self):
        """The HOME of every run directory of this gate, from the `home` file run_logged.py --clean-env writes
        (`private` or `real`, then optional `allowed: <relpath>[, …]`). A real HOME needs `gate_home: real` in
        .aas/config; a credential-like allowed path needs a big `decision:` line holding `home_allow=<path>`."""
        config = self.config_list("gate_home")
        if config and config != ["real"] and config != ["private"]:
            raise BadInput(f".aas/config: gate_home must be real or private, not {', '.join(config)}")
        real_ok = config == ["real"]
        private, real, allowed, credentials = [], [], [], set()
        for path in sorted(glob.glob(os.path.join(glob.escape(self.g), "*", "cmdline"))):
            run = os.path.dirname(path)
            name = os.path.basename(run)
            text = self.run_file(run, "home")
            kind = text.split()[0].rstrip(",;").lower() if text else None
            # run_logged.py: `private allowed=<paths|none> credential=<paths|none> missing=<paths|none>`, then
            # `path: <dir>`; `allowed: …` / `credential: …` on lines of their own are read the same way
            header = "\n".join(x for x in (text or "").split("\n") if not re.match(r"\s*path\b", x))
            for m in re.finditer(r"\b(?:allowed|credential)[=:][ \t]*([^\s,]+(?:,[ \t]*[^\s,]+)*)", header):
                for item in re.split(r"[,\s]+", m.group(1)):
                    item = item.strip().strip("~/").rstrip("/")
                    if item and item != "none" and item not in allowed:
                        allowed.append(item)
            for m in re.finditer(r"\bcredential[=:][ \t]*([^\s,]+(?:,[ \t]*[^\s,]+)*)", header):
                credentials |= {c.strip().strip("~/").rstrip("/") for c in m.group(1).split(",") if c.strip() != "none"}
            if kind == "private":
                private.append(name)
            elif kind == "real":
                real.append(name)
                if not real_ok:
                    self.reason("UNVERIFIED", f"home: {name} ran with the real HOME, and .aas/config has no "
                                              "`gate_home: real`", 7)
            else:
                real.append(name)
                self.reason("UNVERIFIED", f"home: {name} records no private HOME (no `home` file from "
                                          "run_logged.py --clean-env)", 7)
        for item in allowed:
            credential = item in credentials or any(item == c or item.startswith(c + "/") or c.startswith(item + "/")
                                                    for c in CREDENTIAL_HOME)
            if credential and not any(re.search(r"\bclass:\s*big\b", d) and re.search(
                    r"\bhome_allow=~?/?" + re.escape(item) + r"(?![\w./-])", d) for d in self.decisions):
                self.reason("BLOCKED", f"home: the private HOME links {item}, a credential path, without a big "
                                       f"`decision:` line holding `home_allow={item}`", 7)
        if not private and not real:
            self.home_line = None
            return
        kind = "real" if real else "private"
        shown = f" ({', '.join(real)})" if real and private else ""
        self.home_line = f"home: {kind}{shown}" + (" (gate_home: real)" if real and real_ok else "") + \
            (f", allowed: {', '.join(allowed)}" if allowed else "")

    def workflow_problem(self, path, seen=None):
        """Why a workflow may not serve a CI-only run (P6), read from the base: None when it may. Its token must be
        read-only; a local action or reusable workflow it uses (`uses: ./…`) is checked the same way."""
        if not path or not re.match(r"^\.github/workflows/[^/]+\.ya?ml$", path):
            return f"`{path}` is not a workflow file under .github/workflows/"
        proc = subprocess.run(["git", "show", f"{self.base}:{path}"], capture_output=True)
        if proc.returncode:
            return f"{path} is not on the base"
        if path in self.paths:
            return f"{path} is changed in the diff"
        text = yaml_code(proc.stdout.decode("utf-8", "replace"))
        if not re.search(r"\bworkflow_dispatch\b", text) and seen is None:
            return f"{path} has no workflow_dispatch trigger"
        problem = self.permissions_problem(path, text, top=seen is None) or self.steps_problem(path, text, seen)
        return problem

    def permissions_problem(self, path, text, top):
        """The token is read-only: every `permissions:` is read-all, {} or keys of read/none; the top-level
        workflow must say so itself (the repo default is unknown here)."""
        lines = text.splitlines()
        for i, line in enumerate(lines):
            m = re.match(r"^(\s*)permissions\s*:\s*(.*?)\s*$", line)
            if not m:
                continue
            inline, indent = m.group(2), len(m.group(1))
            if inline:
                values = re.findall(r"[\w-]+\s*:\s*([\w-]+)", inline) if inline.startswith("{") else [inline]
                if inline not in ("{}", "read-all") and not all(v in ("read", "none") for v in values):
                    return f"{path} gives the token `permissions: {inline}`, not read-only"
                continue
            for nxt in lines[i + 1:]:
                if not nxt.strip():
                    continue
                if len(nxt) - len(nxt.lstrip()) <= indent:
                    break
                v = re.match(r"^\s*[\w-]+\s*:\s*([\w-]+)", nxt)
                if not v or v.group(1) not in ("read", "none"):
                    return f"{path} gives the token `{nxt.strip()}`, not read-only"
        if top and not re.search(r"(?m)^permissions\s*:", text):
            self.ci_unknown = f"{path} has no top-level `permissions:`, so the token's rights are the repo default, " \
                              "unknown here"
        return None

    def steps_problem(self, path, text, seen):
        if re.search(r"(?m)^\s+environment\s*:", text):
            return f"{path} has a job with `environment:`"
        other = sorted({m for m in re.findall(r"\bsecrets\s*\.\s*(\w+)", text) if m != "GITHUB_TOKEN"})
        if other or re.search(r"\bsecrets\s*\[|\bsecrets\s*:\s*inherit\b|\btoJSON\(\s*secrets\s*\)", text):
            return f"{path} uses secrets other than GITHUB_TOKEN ({', '.join(other) or 'secrets: inherit or a lookup'})"
        deploy = WORKFLOW_DEPLOY.search(text)
        if deploy:
            return f"{path} has a step that deploys, publishes, releases or uploads (`{deploy.group(0).strip()[:60]}`)"
        seen = set(seen or ()) | {path}
        for action in re.findall(r"\buses:\s*[\"']?([^\s\"'#]+)", text):
            low = action.lower()
            if action.startswith("./"):
                problem = self.local_action_problem(path, action[2:].rstrip("/"), seen)
                if problem:
                    return problem
                continue
            if low.startswith(WORKFLOW_USES_ALLOW):
                continue
            if low.startswith(WORKFLOW_USES_DENY_PREFIX) or set(re.split(r"[/_.@-]", low)) & WORKFLOW_USES_DENY:
                return f"{path} uses `{action}`, an action that deploys, publishes, signs or uploads"
        return None

    def local_action_problem(self, path, rel, seen):
        """A local action (`./dir` with action.yml) or reusable workflow (`./.github/workflows/x.yml`): on the
        base, nothing under it changed in the diff, and its text passes the same checks."""
        if rel in seen:
            return None
        if any(p == rel or p.startswith(rel + "/") for p in self.paths):
            return f"{path} uses ./{rel}, which the diff changes"
        if re.search(r"\.ya?ml$", rel):
            return self.workflow_problem(rel, seen | {path}) if rel.startswith(".github/workflows/") else \
                f"{path} uses ./{rel}, not a workflow under .github/workflows/"
        for name in ("action.yml", "action.yaml"):
            proc = subprocess.run(["git", "show", f"{self.base}:{rel}/{name}"], capture_output=True)
            if proc.returncode == 0:
                return self.steps_problem(f"{rel}/{name}", yaml_code(proc.stdout.decode("utf-8", "replace")),
                                          seen | {path})
        return f"{path} uses ./{rel}, which has no action.yml on the base"

    def ci_runs(self):
        """P6: each --ci-run $EV/ci-run-<id>.json (`gh run view <id> --json databaseId,headSha,conclusion,workflowName,
        path,url,event`): an allowed workflow, dispatched on this head (or on the parent of one commit that holds only
        files of its artifact, $EV/ci-run-<id>/, byte for byte), and successful."""
        self.ci_lines = []
        for value in self.args.ci_run:
            path = value if os.path.isabs(value) else os.path.join(self.ev, value) \
                if not os.path.isfile(value) else value
            name = os.path.basename(path)
            try:
                data = json.loads(read(path))
            except (OSError, ValueError):
                self.reason("UNVERIFIED", f"ci run: {name} is missing or does not parse", 7)
                continue
            self.source(path)
            if not isinstance(data, dict) or not all(k in data for k in ("databaseId", "headSha", "conclusion",
                                                                         "workflowName", "path", "event")):
                self.reason("UNVERIFIED", f"ci run: {name} lacks the fields of `gh run view --json databaseId,headSha,"
                                          "conclusion,workflowName,path,url,event`", 7)
                continue
            rid, head = str(data["databaseId"]), str(data["headSha"])
            if name != f"ci-run-{rid}.json":
                self.reason("UNVERIFIED", f"ci run: {name} holds run {rid} (write it as $EV/ci-run-{rid}.json)", 7)
            self.ci_unknown = None
            problem = self.workflow_problem(str(data["path"]).split("@")[0])
            if problem:
                self.reason("BLOCKED", f"ci run #{rid}: workflow not allowed for a CI-only run — {problem}", 7)
            elif self.ci_unknown:
                self.reason("UNVERIFIED", f"ci run #{rid}: {self.ci_unknown}", 7)
            if data["event"] != "workflow_dispatch":
                self.reason("UNVERIFIED", f"ci run #{rid}: event {data['event']}, not workflow_dispatch", 7)
            tips = [self.head] + ([self.trial] if getattr(self, "trial", None) else [])
            committed = 0
            if head not in tips:
                tip = next((t for t in tips if git("rev-list", "--parents", "-n", "1", t).split()[1:] == [head]), None)
                if not tip:
                    self.reason("UNVERIFIED", f"ci run #{rid}: ran on {head[:12]}, neither HEAD nor the parent of HEAD",
                                7)
                else:
                    files, why = self.artifact_commit(tip, os.path.join(os.path.dirname(path), f"ci-run-{rid}"))
                    if why:
                        self.reason("UNVERIFIED", f"ci run #{rid}: ran on the parent of HEAD, but {why}", 7)
                    committed = files
            if data["conclusion"] != "success":
                self.reason("BLOCKED", f"ci run #{rid}: conclusion {data['conclusion']}", 7)
            watch = os.path.join(os.path.dirname(path), f"ci-run-{rid}-watch")
            if os.path.isdir(watch):         # The watch's wait is capped like the oracle's
                wcode, welapsed, _ = self.run_facts(watch)
                self.wait_cap_check(f"ci run #{rid} watch", watch, wcode, welapsed, 7)
            self.ci_lines.append(f"ci run: {data['workflowName']} #{rid} {data['conclusion']} on {head}" +
                                 (f", {committed} files committed from its artifact" if committed else ""))

    def artifact_commit(self, tip, folder):
        """(n, None) when commit `tip` (one parent) holds only files of the downloaded artifact `folder`, each byte for
        byte the same as a file of that name there; (0, why) otherwise."""
        if not os.path.isdir(folder):
            return 0, f"its artifact was not downloaded to {folder}"
        parent = git("rev-parse", f"{tip}^").strip()
        rows = list(lf.changes(parent, tip))
        if not rows:
            return 0, "HEAD changes nothing"
        found = {}
        for dirpath, _, names in os.walk(folder):
            for n in names:
                full = os.path.join(dirpath, n)
                found.setdefault(n, []).append(full)
        for r in rows:
            status, path = r[3], r[5]
            if status not in "AM":
                return 0, f"HEAD {'deletes' if status == 'D' else 'renames'} {r[4]}, not a file of the artifact"
            if not lf.is_test(path, frozenset(self.plan.get("production_paths") or [])):
                return 0, f"{path} is not test or golden data (only those may come from a CI artifact)"
            blob = subprocess.run(["git", "cat-file", "blob", f"{tip}:{path}"], capture_output=True).stdout
            cands = [f for f in found.get(os.path.basename(path), []) if read(f, binary=True) == blob]
            rel = [f for f in cands if path.endswith(os.path.relpath(f, folder).split(os.sep, 1)[-1].replace(os.sep, "/"))
                   or os.path.relpath(f, folder).replace(os.sep, "/").endswith(path)]
            if not (rel or cands):
                return 0, f"{path} is not byte for byte a file of the artifact"
            self.source((rel or cands)[0])
        return len(rows), None

    def uncovered_dependants(self, text, cmds):
        """The test files the dependants output names that no scoped test command runs: a command covers a file
        when it names the file, its module (`tests.test_x`, `tests/test_x`), or a directory or package holding it
        (`tests`, `./pkg/...`, `./...`)."""
        tokens = set()
        for cmd in cmds:
            for word in command_argv(cmd):
                for part in re.split(r"::|[=,]", word):
                    part = part.strip().strip("'\"")
                    if part:
                        tokens.add(re.sub(r"^\./", "", part).rstrip("/") or ".")
        tree = set(git("ls-tree", "-r", "--name-only", "HEAD").splitlines())
        out = []
        for word in re.findall(r"[\w./\-]+", text):
            path = re.sub(r"^\./", "", word)
            if path not in tree or not lf.is_test(path) or path in out:
                continue
            stem = os.path.splitext(path)[0]
            dotted = stem.replace("/", ".")
            dirs = [path.rsplit("/", i)[0] for i in range(1, path.count("/") + 1)]
            covered = {path, stem, dotted} | set(dirs) | {d.replace("/", ".") for d in dirs}
            if "..." in tokens or any(t in covered or t.startswith(dotted + ".") or
                                      (t.endswith("/...") and t[:-4] in dirs) for t in tokens):
                continue
            out.append(path)
        return out

    def aas_config_path(self):
        common = git("rev-parse", "--path-format=absolute", "--git-common-dir").strip()
        return os.path.join(os.path.dirname(os.path.normpath(common)), ".aas", "config")

    def gate_cmd_lines(self, key="gate_cmd"):
        """{'.aas/config:<n>': [candidates]} of the `gate_cmd: <command>` lines of the main checkout's .aas/config
        (key="coverage_cmd": its `coverage_cmd: <command>` lines)."""
        path = self.aas_config_path()
        out = {}
        if os.path.isfile(path):
            for n, text in enumerate(read(path).splitlines(), 1):
                m = re.match(r"^\s*" + key + r"\s*:\s*(\S.*?)\s*$", text)
                if m:
                    self.source(path)
                    out[f".aas/config:{n}"] = command_candidates(".aas/config", "`" + m.group(1).replace("`", "") + "`")
        return out

    def source_lines(self):
        """{'<file>:<line>' | 'standard': [token lists a command may begin with]}, each line read at --base; a
        `.aas/config:<n>` source is a `gate_cmd:` line of the main checkout's .aas/config."""
        out = {}
        for value in self.args.source:
            if value == "standard":
                out[value] = [list(r) for r in STANDARD_RUNNERS]
                continue
            m = re.fullmatch(r"(.+):(\d+)", value)
            if not m:
                raise BadInput(f"--source {value}: give <file>:<line> (the line on the base that holds the command) "
                               "or standard")
            if os.path.normpath(m.group(1)) == os.path.join(".aas", "config"):
                cmds = self.gate_cmd_lines()
                cmds.update(self.gate_cmd_lines("coverage_cmd"))      # The human's changed-lines tool
                if value not in cmds:
                    raise BadInput(f"--source {value}: line {m.group(2)} of .aas/config is not a `gate_cmd: <command>` "
                                   "line (nor a `coverage_cmd: <command>` line)")
                out[value] = cmds[value]
                continue
            proc = subprocess.run(["git", "show", f"{self.base}:{m.group(1)}"], capture_output=True)
            if proc.returncode:
                raise BadInput(f"--source {value}: {m.group(1)} is not a file on the base")
            lines = proc.stdout.decode("utf-8", "replace").splitlines()
            if not 1 <= int(m.group(2)) <= len(lines):
                raise BadInput(f"--source {value}: {m.group(1)} has {len(lines)} line(s) on the base")
            if machine_source(m.group(1)):     # a comment or a non-command string gives no command
                text = definition_lines(m.group(1), lines).get(int(m.group(2)))
                out[value] = command_candidates(m.group(1), text) if text else []
            else:
                out[value] = command_candidates(m.group(1), lines[int(m.group(2)) - 1])
        return out

    def from_source(self, cmd, sources, role):
        """The command is a --source line's command, or the standard invocation of the script or target that line
        defines; arguments may follow (a scoped test selection), and a runner's verbose flag may be added."""
        return self.matching_source(cmd, sources, role) is not None

    def full_rule(self, role):
        """True when the command of `role` must be a full run: mode full, role test or full-lint."""
        return getattr(getattr(self, "args", None), "mode", None) == "full" and role in FULL_ROLES

    def matching_source(self, cmd, sources, role, full=None):
        """The key of the first source whose line gives `cmd` (from_source), or None. With the full rule (mode full,
        role test or full-lint; `full` None means as full_rule says), what follows the source's command may not
        narrow the run (full_narrowing)."""
        if full is None:
            full = self.full_rule(role)
        for key, candidates in sources.items():
            if key == "standard" and role != "test":
                continue
            argv = standard_argv(command_argv(cmd)) if key == "standard" else command_argv(cmd)
            for raw in candidates:
                cand = command_argv(shlex.join(raw))
                if cand and len(argv) >= len(cand) and same_program(argv[0], cand[0]) and \
                        argv[1:len(cand)] == cand[1:] and \
                        len(script_ops(cmd)) <= len([w for w in cand if w in SHELL_OPS]):
                    if full and self.full_narrowing(cmd, raw, argv[len(cand):]):
                        continue
                    return key
        return None

    def full_narrowing(self, cmd, raw, extra):
        """What may narrow a full run of `cmd` against the source candidate `raw` (its token list), `extra`
        being the words after the candidate's command: those words (full_extra), and a leading `NAME=value` that is
        neither in the candidate nor harmless (FULL_ENV_OK). [] when the run stays full."""
        own = set(leading_env(shlex.join(raw)))
        env = [w for w in leading_env(cmd) if w not in own and w.split("=", 1)[0] not in FULL_ENV_OK]
        return env + full_extra(command_argv(cmd)[0] if command_argv(cmd) else "", extra)

    def narrowed_by(self, cmd, sources, role):
        """The words that keep `cmd` from being a full run of a source it otherwise matches, or []."""
        for key, candidates in sources.items():
            if key == "standard" and role != "test":
                continue
            argv = standard_argv(command_argv(cmd)) if key == "standard" else command_argv(cmd)
            for raw in candidates:
                cand = command_argv(shlex.join(raw))
                if cand and len(argv) >= len(cand) and same_program(argv[0], cand[0]) and \
                        argv[1:len(cand)] == cand[1:]:
                    words = self.full_narrowing(cmd, raw, argv[len(cand):])
                    if words:
                        return words
        return []

    def plan_source_ok(self, key):
        """True when the approved plan names the source line `key` (<file>:<line>) for a test: an entry
        whose `cmd_source` is that file and whose `cmd` is that line's command with a selection after it (check_plan.py
        selfcheck accepted it, in this gate). A line whose command IS a plan test's `cmd` runs that one test, so it is
        never a full run's source this way."""
        if not getattr(self, "selfcheck_passed", False) or key == "standard" or ":" not in key:
            return False
        path = os.path.normpath(key.rsplit(":", 1)[0])
        cands = (getattr(self, "cmd_sources", None) or {}).get(key) or self.machine_lines().get(key) or []
        ok = False
        for t in self.red_green_tests():
            if not isinstance(t, dict) or not isinstance(t.get("cmd_source"), str) or \
                    os.path.normpath(t["cmd_source"].strip()) != path or not isinstance(t.get("cmd"), str):
                continue
            argv = command_argv(t["cmd"])
            for raw in cands:
                cand = command_argv(shlex.join(raw))
                if cand and len(argv) >= len(cand) and same_program(argv[0], cand[0]) and \
                        argv[1:len(cand)] == cand[1:]:
                    if len(argv) == len(cand):
                        return False        # the line runs exactly the plan's one test
                    ok = True
        return ok

    def full_run_checks(self, label, run, cmd, key, shown):
        """A full run (mode full, role test or full-lint) of a command that matches its source:
        - its source is `standard`, a `gate_cmd:` line of .aas/config or a CI workflow's line, not a Makefile,
          package.json or other target, unless the approved plan names that line for a test (plan_source_ok);
        - it ran at the worktree's top (the run's `cwd`);
        - `go test` names `./...`, and `cargo test` in a workspace with a root package has `--workspace` (`--all`);
        - no `--pass-env` name it was given is read by its source file or its Makefile (`$(NAME)`, `${NAME}`, `$NAME`):
          a make variable selects as a filter does."""
        keys = [key] + re.findall(r"\(also (\S+?)\)", shown or "")
        # A `coverage_cmd:` line is the human's coverage command, never the whole suite's source
        keys = [k for k in keys if k not in self.gate_cmd_lines("coverage_cmd")] or \
            ["a `coverage_cmd:` line of .aas/config:0"]
        files = [k.rsplit(":", 1)[0] if k != "standard" else k for k in keys]
        if not any(f == "standard" or os.path.normpath(f) == os.path.join(".aas", "config") or CI_FILE.search(
                os.path.normpath(f).replace(os.sep, "/")) for f in files) and not any(
                self.plan_source_ok(k) for k in keys):
            self.reason("UNVERIFIED", f"{label}: mode full, but its source {shown or key} is a target of "
                                      f"{files[0]}, which can name any subset of the suite: a full run comes from a "
                                      "CI workflow's line, a `gate_cmd:` line of .aas/config, or --source standard, "
                                      "or from a line the approved plan names for a test's `cmd` (its `cmd_source`, "
                                      "the test's selection after it; gate.md step 7)", 7)
        where = self.run_file(run, "cwd")
        top = os.path.realpath(git("rev-parse", "--show-toplevel").strip())
        if not where:
            self.reason("UNVERIFIED", f"{label}: mode full, but its run directory records no working directory "
                                      "(`cwd`, written by run_logged.py start): a full run starts at the worktree's "
                                      "top (gate.md step 7)", 7)
        elif os.path.realpath(where.strip()) != top:
            self.reason("UNVERIFIED", f"{label}: mode full, but it ran in {where.strip()}, not at the worktree's top "
                                      f"{top}: a run started in a subdirectory tests only that subtree (gate.md "
                                      "step 7)", 7)
        argv = standard_argv(command_argv(cmd))
        prog = [os.path.basename(a) for a in argv[:2]]
        if prog[:2] == ["go", "test"] and "./..." not in argv:
            self.reason("UNVERIFIED", f"{label}: mode full, but `go test` without `./...` tests only the package of "
                                      "its directory: a full Go run names `./...` (gate.md step 7)", 7)
        if prog[:1] == ["cargo"] and len(argv) > 1 and argv[1] in ("test", "nextest") and \
                not {"--workspace", "--all"} & set(argv):
            manifest = git("show", f"{self.base}:Cargo.toml", check=False)
            if re.search(r"(?m)^\s*\[workspace\]", manifest) and re.search(r"(?m)^\s*\[package\]", manifest):
                self.reason("UNVERIFIED", f"{label}: mode full, but `cargo {argv[1]}` in a workspace whose root is a "
                                          "package tests only that package: add `--workspace` (gate.md step 7)", 7)
        passed = [n for n in self.env_of(run)[1] if not RUNNER_OPTION_ENV.search(n)]
        if passed:
            texts = []
            for f in files:
                if f != "standard" and os.path.normpath(f) != os.path.join(".aas", "config"):
                    texts.append(git("show", f"{self.base}:{f}", check=False))
            if prog[:1] and re.sub(r"^g", "", prog[0]) == "make":
                for path in git("ls-tree", "-r", "--name-only", self.base).splitlines():
                    if os.path.basename(path).lower() in ("makefile", "gnumakefile") or path.endswith(".mk"):
                        texts.append(git("show", f"{self.base}:{path}", check=False))
            if key.startswith(".aas/config:") or key == "standard":
                texts.append(cmd)
            read_by = [n for n in passed if any(re.search(r"\$(?:\(|\{)?" + re.escape(n) + r"\b", t) for t in texts)]
            if read_by:
                self.reason("UNVERIFIED", f"{label}: mode full, but it was passed {', '.join(read_by)}, which its "
                                          "source or Makefile reads (`$(NAME)`, `${NAME}`, `$NAME`): a variable the "
                                          "command reads can select the tests as a filter does; a full run is not "
                                          "given one (gate.md step 7)", 7)

    def base_count_check(self, label, name, n, cmd):
        """When $G/base-<cmd-n> holds the same command run on the base (`head` the base), a full run's
        count `n` must be at least that run's count, unless the diff removes tests (a deleted test file, or a locked
        change that removes lines of an existing test). Returns the text added to the command line."""
        run = os.path.join(self.g, f"base-{name}")
        if not os.path.isdir(run):
            return ""
        code, _, base_cmd = self.run_facts(run)
        head = self.run_file(run, "head")
        out = read(os.path.join(run, "out.log")) if os.path.isfile(os.path.join(run, "out.log")) else ""
        if not head or not self.same_commit(head.strip(), self.base):
            self.reason("UNVERIFIED", f"{label}: base-{name} did not run on the base {self.base[:12]} (its `head` "
                                      f"is {(head or 'not recorded').strip()[:12]}): no base count to compare", 7)
            return ""
        if (base_cmd or "") != (cmd or ""):
            self.reason("UNVERIFIED", f"{label}: base-{name} ran another command ({(base_cmd or '?')[:80]}): the "
                                      "base count comes from the same command (gate.md step 7)", 7)
            return ""
        base_n = self.count_tests(out)
        if base_n is None:
            self.reason("UNVERIFIED", f"{label}: base-{name}/out.log has no test count to compare", 7)
            return ""
        if n < base_n:
            removed = [l for l in git("diff", "--name-status", "--no-renames", self.base, self.head).splitlines()
                       if l.startswith("D\t") and lf.is_test(l.split("\t", 1)[1])] + \
                [i["path"] for i in getattr(self, "locked", []) if str(i.get("reason", "")).endswith(
                    "lines changed or removed")]
            if not removed:
                self.reason("UNVERIFIED", f"{label}: mode full, but it ran {n} tests, fewer than the {base_n} the same "
                                          f"command ran on the base (base-{name}): a full run is not narrower than "
                                          "the base's (gate.md step 7)", 7)
        return f"; base {base_n}"

    def machine_lines(self):
        """{'<file>:<line>': [candidates]} of every line of the base's machine-readable command sources
        (machine_source) and of the `gate_cmd:` lines of .aas/config: where a command named by prose must also be."""
        if getattr(self, "_machine_lines", None) is None:
            out = {}
            for path in git("ls-tree", "-r", "--name-only", self.base).splitlines():
                if not machine_source(path) or path.startswith(".aas/"):
                    continue
                text = git("show", f"{self.base}:{path}", check=False)
                for n, line in sorted(definition_lines(path, text.splitlines()[:5000]).items()):
                    cands = command_candidates(path, line)
                    if cands:
                        out[f"{path}:{n}"] = cands
            out.update(self.gate_cmd_lines())
            self._machine_lines = out
        return self._machine_lines

    def source_problem(self, key, cmd, role):
        """(shown source, problem or None) for the source `key` a command came from. A machine-readable
        source counts as it is; `standard` needs its stack's manifest on the base; any other file (CLAUDE.md, a
        README, a script) counts only when a machine-readable line of the base gives the same command."""
        if key == "standard":
            argv = standard_argv(command_argv(cmd))
            words = [re.sub(r"^python[\d.]*$", "python", os.path.basename(a)) for a in argv[:3]]
            if words[:3] == ["python", "-m", "unittest"]:
                want = ["*.py"]               # the standard library's runner: the stack is Python itself
            else:
                want = next((globs for prog, globs in STANDARD_MANIFEST if words[:len(prog)] == list(prog)), None)
            tree = [os.path.basename(p) for p in git("ls-tree", "-r", "--name-only", self.base).splitlines()]
            if want and not any(fnmatch.fnmatch(t, g) for t in tree for g in want):
                return key, f"--source standard, but the base has no {' or '.join(want)} for `{' '.join(argv[:2])}` " \
                            "(a stack default needs its manifest)"
            return key, None
        if machine_source(key.rsplit(":", 1)[0]):
            return key, None
        backing = self.matching_source(cmd, self.machine_lines(), role)
        if backing:
            return f"{key} (also {backing})", None
        return key, f"its source {key} is not machine-readable and no machine-readable line of the base gives the " \
                    "command (package.json scripts, a Makefile, justfile or Taskfile target, a gradle task, a CI " \
                    "workflow run:, pyproject, tox or noxfile, `gate_cmd:` of .aas/config; gate.md step 7)"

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

    def simctl_problems(self, text):
        """The problems of the simctl calls in `text`: no UDID, or (with an .adb-allowlist on the base) a UDID
        the allowlist does not name, or one the denylist names."""
        udids, problems = simctl_calls(text)
        allow = {d.lower() for d in device_list(git("show", f"{self.base}:.adb-allowlist", check=False))}
        deny = {d.lower() for d in device_list(git("show", f"{self.base}:.adb-denylist", check=False))}
        for udid in sorted(set(udids)):
            if udid.lower() in deny:
                problems.append(f"simulator {udid} is in .adb-denylist")
            elif allow and udid.lower() not in allow:
                problems.append(f"simulator {udid} is not in .adb-allowlist")
        return problems

    def device_problems(self, ids):
        """Each device id against the base's .adb-allowlist and .adb-denylist (adb serial, emulator, simulator)."""
        allow = device_list(git("show", f"{self.base}:.adb-allowlist", check=False))
        deny = device_list(git("show", f"{self.base}:.adb-denylist", check=False))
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
            for problem in adb_problems + self.simctl_problems(text):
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
            for problem in adb_problems + self.simctl_problems(text):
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
        if "UI" in self.active and images:
            self.required_states(images)

    def required_states(self, images):
        """Every screen captured as `ui-<screen>-<state>-<viewport>.png` needs its with-data image, and each
        loading, empty or error state that the added lines of a file naming that screen show (or that the plan's UI
        entry lists as `"states": ["<screen>:<state>"]`); a missing one is BLOCKED unless a `needs_human: capture
        <state> of <screen> — <why>` line stands for it."""
        captured = {}
        for path in images:
            name = os.path.basename(path)
            m = re.match(r"^ui-(.+?)-(with-data|data|loading|empty|error)(?:-.+)?\.png$", name)
            if m and not name.endswith("-before.png"):
                captured.setdefault(m.group(1), set()).add("with-data" if m.group(2) == "data" else m.group(2))
        if not captured:
            self.reason("BLOCKED", "ui: no proof image is named ui-<screen>-<state>-<viewport>.png (ui.md §5), so the "
                                   "required states cannot be checked", 6)
            return
        captured = {next((p for p in self.plan_screens() if p.lower() == s.lower()), s): v for s, v in captured.items()}
        required = {s: {"with-data"} for s in captured}
        for path, old, side, _, text, _ in self.diff_lines():
            if side != "+" or not path or not is_production(path, self.production_paths):
                continue
            flat = re.sub(r"[-_\s]", "", path.lower())
            for screen in captured:
                if re.sub(r"[-_\s]", "", screen.lower()) in flat:
                    required[screen] |= {s for s, p in STATE_WORDS.items() if p.search(text)}
        for entry in self.ui_entries():
            for item in (entry.get("states") if isinstance(entry, dict) and isinstance(entry.get("states"), list) else []):
                screen, _, state = str(item).rpartition(":")
                if screen and state in UI_STATES:
                    required.setdefault(screen.strip(), {"with-data"}).add(state)
        for screen, states in self.plan_screens().items():        # Every screen the plan lists
            key = next((s for s in required if s.lower() == screen.lower()), screen)
            required.setdefault(key, {"with-data"}).update(states)
        asked = [item[0].split("\n", 1)[0] for item in getattr(self, "asked", [])]    # Its first line
        missing = []
        for screen in sorted(required):
            for state in [s for s in UI_STATES if s in required[screen] - captured.get(screen, set())]:
                if any(re.match(rf"capture\s+{re.escape(state)}\b", t, re.I) and screen.lower() in t.lower()
                       for t in asked):
                    continue
                missing.append(f"ui-{screen}-{state}-<viewport>.png")
        for name in missing:
            self.reason("BLOCKED", f"ui: required state image missing: {name} (or `needs_human: capture <state> of "
                                   "<screen> — <why>`)", 6)

    def ui_entries(self):
        """The plan's UI entries of risk_areas (dicts)."""
        raw = self.plan.get("risk_areas", [])
        return [v for k, v in raw.items() if str(k).strip().upper().startswith("UI") and isinstance(v, dict)] \
            if isinstance(raw, dict) else \
            [i for i in (raw if isinstance(raw, list) else []) if isinstance(i, dict) and
             str(i.get("area") or i.get("name") or i.get("id") or "").strip().upper().startswith("UI")]

    def plan_screens(self):
        """{screen: {states}} of the plan's UI entry `screens` (check_plan.py): a list of `<screen>` or
        `<screen>:<state>[,<state>…]` strings, of {"screen"|"name": …, "states": […]} objects, or an object
        {screen: [states] | "<state>, …"}. Each screen needs its with-data image at least."""
        out = {}
        for entry in self.ui_entries():
            raw = entry.get("screens")
            items = list(raw.items()) if isinstance(raw, dict) else [(x, None) for x in raw] if isinstance(raw, list) \
                else []
            for item, states in items:
                if isinstance(item, dict):
                    item, states = item.get("screen") or item.get("name") or "", item.get("states")
                item = str(item).strip()
                if states is None and ":" in item:
                    item, _, states = item.partition(":")
                    item = item.strip()
                if isinstance(states, str):
                    states = re.split(r"[\s,;/|]+", states)
                if not item:
                    continue
                key = screen_slug(item) or item
                out.setdefault(key, {"with-data"}).update(
                    s for s in (states or []) if isinstance(s, str) and s.strip() in UI_STATES)
        return out

    def ui_items(self):
        """ui.md §3: the five required measures, plus `text-scale` when the repo ships localisation files at
        HEAD (L10N_FILE) and `rtl` when it also ships a right-to-left locale (RTL_LOCALE) or an AndroidManifest sets
        android:supportsRtl="true"."""
        items = list(UI_MEASURES)
        tree = [p for p in git("ls-tree", "-r", "--name-only", self.head, check=False).splitlines()
                if not lf.is_test(p) and not (set(p.split("/")[:-1]) & L10N_SKIP_DIRS)]
        if any(L10N_FILE.search(p) for p in tree):
            items.append("text-scale")
            rtl = any(RTL_LOCALE.search(p) for p in tree) or any(
                re.search(r"android:supportsRtl\s*=\s*\"true\"", git("show", f"{self.head}:{p}", check=False))
                for p in tree if p.endswith("AndroidManifest.xml"))
            if rtl:
                items.append("rtl")
        return items

    def ui_measures(self):
        """ui.md §3: one log per required measure, `$EV/ui-measure-<item>[-<screen>].log`, written like area evidence;
        `$EV/ui-measure-unavailable.log` stands for every measure that cannot be taken here, and
        `$EV/ui-measure-<item>-unavailable.log` for that item alone. When the plan lists `screens`, each
        listed screen needs its own log of every item (`ui-measure-<item>-<screen>.log`; with one screen listed,
        `ui-measure-<item>.log` serves it too); `text-scale` and `rtl` too where ui.md §3 requires them
        (ui_items)."""
        state = {}
        unavailable = os.path.join(self.ev, "ui-measure-unavailable.log")
        screens = sorted(self.plan_screens())
        items = self.ui_items()
        for item in items:
            logs = [p for p in sorted(glob.glob(os.path.join(glob.escape(self.ev), f"ui-measure-{item}*.log")))
                    if re.fullmatch(re.escape(f"ui-measure-{item}") + r"(?:-[\w.\-]+)?\.log", os.path.basename(p))
                    and not p.endswith("-unavailable.log")]
            mine = os.path.join(self.ev, f"ui-measure-{item}-unavailable.log")
            gone = [u for u in (unavailable, mine) if os.path.isfile(u) and self.fresh(u)]
            if item == "contrast" and mine in gone:
                # A contrast run saved as unavailable (ui.md §5, the limit) stands only when every row
                # it failed is `contrast not measured` (text over an image or a gradient); a `contrast` or
                # `colour not read` row is a defect, never set aside this way
                rows = []
                for raw in read(mine).splitlines():
                    try:
                        row = json.loads(raw) if raw.lstrip().startswith("[") else None
                    except ValueError:
                        row = None
                    if isinstance(row, list) and row and isinstance(row[0], str):
                        rows.append(row[0])
                other = sorted({r for r in rows if r != "contrast not measured"})
                if re.search(r"^ui-measure:\s*fail\b", read(mine), re.M) and other:
                    gone.remove(mine)
                    self.reason("BLOCKED", f"ui: ui-measure-contrast-unavailable.log holds failing rows other than "
                                           f"`contrast not measured` ({', '.join(other)}): fix them; only text drawn "
                                           "over an image or a gradient waits for a human (ui.md §5)", 6)
            lacking = []
            if logs and screens:     # Computed with an unavailable log too; it never makes a screen ok
                named = {os.path.basename(p)[len(f"ui-measure-{item}"):-4].lstrip("-").lower() for p in logs}
                lacking = [sc for sc in screens if sc.lower() not in named and not (len(screens) == 1 and "" in named)]
            if not gone:
                for sc in lacking:
                    self.reason("BLOCKED", f"ui: measure missing for {item} on {sc} (ui-measure-{item}-{sc}.log; the "
                                           "plan's UI entry lists that screen)", 6)
            if logs:
                problems = [f"{os.path.basename(p)} {why}" for p in logs for why in [self.log_problem(p, "ui")] if why]
                for problem in problems:
                    self.reason("UNVERIFIED", f"ui: measure log {problem}", 6)
                failed = []
                for p in logs:          # ui.md §5: every measure ends with `ui-measure: pass|fail <n>`; the last one counts
                    said = re.findall(r"^ui-measure:\s*(pass|fail)\b(.*)$", read(p), re.M)
                    if not said:
                        failed.append(p)
                        self.reason("BLOCKED", f"ui: measure log {os.path.basename(p)} has no `ui-measure: pass` line", 6)
                    elif said[-1][0] != "pass":
                        failed.append(p)
                        self.reason("BLOCKED", f"ui: measure log {os.path.basename(p)} says ui-measure: fail"
                                               f"{said[-1][1].rstrip()}", 6)
                state[item] = "fail" if failed else "unverified" if problems else "ok"
                if state[item] == "ok" and lacking:     # a listed screen without its log is never ok
                    state[item] = "unavailable" if gone else "missing"
                    for u in gone:
                        self.source(u)
            elif gone:
                state[item] = "unavailable"
                for u in gone:
                    self.source(u)
            else:
                state[item] = "missing"
                self.reason("BLOCKED", f"ui: measure missing for {item} (ui-measure-{item}.log" +
                            (f", one per screen: {', '.join(f'ui-measure-{item}-{sc}.log' for sc in screens)}"
                             if len(screens) > 1 else "") +
                            "; when it cannot be taken here, save the attempt as "
                            f"$EV/ui-measure-{item}-unavailable.log and write `needs_human: measure {item} on <screen> "
                            "— <reason>`)", 6)
        waiting = [i for i in items if state[i] == "unavailable"]
        for item in waiting:
            self.wait("ui", item, f"ui: measures unavailable here ({', '.join(waiting)})", 6)
        return "ui measures: " + " ".join(f"{i}={state[i]}" for i in items)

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
        visual_entries = [t for t in self.plan_tests() if t.get("visual")]
        if visual and not visual_entries:
            self.reason("BLOCKED", "oracle: --visual-pair given, but the plan has no visual entry", 8)
        if self.kind == "behaviour" and visual_entries and not self.red_green_tests() and not visual:
            self.reason("UNVERIFIED", "oracle: visual-only plan needs --visual-pair", 8)
        pairs = {(os.path.realpath(b if os.path.isabs(b) else os.path.join(self.ev, b)),
                  os.path.realpath(a if os.path.isabs(a) else os.path.join(self.ev, a)))
                 for b, _, a in (v.partition("=") for v in self.args.visual_pair)}
        for t in visual_entries:
            # `test_path: proof:<name>` binds the entry to $EV/proof/<name>-before.png = $EV/proof/<name>.png
            m = re.fullmatch(r"proof:([A-Za-z0-9._-]+)", str(t.get("test_path", "")))
            if m and visual:
                want = tuple(os.path.realpath(os.path.join(self.ev, "proof", m.group(1) + suffix))
                             for suffix in ("-before.png", ".png"))
                if want not in pairs:
                    self.reason("UNVERIFIED", f"oracle: visual entry {t.get('name') or m.group(0)} needs --visual-pair "
                                              f"proof/{m.group(1)}-before.png=proof/{m.group(1)}.png", 8)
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
        for t in self.plan_tests():
            self.host_check(f"plan test {t.get('name') or '?'}", str(t.get("cmd") or ""))
        if os.path.isfile(spec):
            self.source(spec)
            self.spec_check(spec)
        elif self.kind == "behaviour" and not visual and not self.fast_path and before_ok and \
                not (getattr(self, "docs_only", False) and self.args.mode == "full") and \
                os.path.isfile(os.path.join(HERE, "check_plan.py")):
            self.fresh_spec(os.path.join(HERE, "check_plan.py"))       # say why there is no ORACLE.json
        if run:
            code, elapsed, cmd = self.run_facts(run)
            self.env_check("oracle", run)
            self.wait_cap_check("oracle", run, code, elapsed)
            problem = self.oracle_call_problem(cmd)
            if problem:
                self.reason("UNVERIFIED", f"oracle: {os.path.basename(run)} is not `oracle.py <base> --spec "
                                          f"$G/ORACLE.json --compile-red <oracle_compile_red>`: {problem}", 8)
            for earlier in self.earlier_runs("oracle", (2, 3)):
                self.reason("BLOCKED", f"oracle: {earlier} did not prove the tests, and the oracle's runs are never "
                                       "retried (gate.md step 7)", 8)
            for earlier, ecode in self.earlier_on_head("oracle", lambda c: c not in (0, 2, 3)):
                self.reason("UNVERIFIED", f"oracle: an earlier run {earlier} on this head exited "
                                          f"{'with no exit code' if ecode is None else ecode}: it stays visible, a "
                                          "rerun does not replace it (it counts as UNVERIFIED unless the head changed)", 8)
            text = read(os.path.join(run, "out.log")) if os.path.isfile(os.path.join(run, "out.log")) else ""
            out_lines = [l for l in text.splitlines() if not l.startswith("  … ")]
            out_lines.append(f"exit {code}")
            results = [l for l in text.splitlines() if re.match(r"^(oracle:|BLOCKED: oracle|UNVERIFIED: oracle|warning: oracle)", l)]
            proven = re.search(r"^oracle: red_green=proven \((\d+) test", text, re.M)
            if problem:
                self.oracle_line = "oracle: not counted — not this skill's oracle run"
            elif code == 0 and proven:
                self.proven = True
                self.single_green = re.findall(r"^oracle: single green run: (.+?) — second green from the mutation "
                                               r"baseline required$", text, re.M)
                self.oracle_line = f"oracle: red_green=proven ({proven.group(1)} tests)" + self.compile_red_new(text)
                deps = re.findall(r"^oracle: deps-from (\S+): (.+?) \(read-only links", text, re.M)
                if deps:           # What the human-installed worktree lent the oracle's worktrees
                    self.oracle_line += f"; dependency dirs linked from $WT: {deps[-1][1]}"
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
            elif code == 124:           # killed at a cap: not proven, not a red, and a direct exit
                how, kill = self.cap_kill("oracle", run, code)
                for line in (l for l in results if l.startswith("UNVERIFIED")):
                    self.reason("UNVERIFIED", line.split(": ", 1)[1], 8)
                self.reason("UNVERIFIED", f"oracle: timeout — {how} (exit 124)" + kill, 8)
                self.oracle_line = "oracle: timeout"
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
        elif getattr(self, "docs_only", False) and self.args.mode == "full":
            self.oracle_line = "oracle: skipped (tier S: safe docs only, no production change)"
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
            self.host_check(f"characterization run {name}", cmd)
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
            on_head = re.sub(r"-r\d+$", "", name).endswith("-head")
            ran = (self.run_file(run, "head") or "").strip()
            if not ran or not (self.same_commit(ran, self.head) if on_head else self.char_base(ran)):
                want = f"HEAD {self.head[:12]}" if on_head else \
                    f"the base {self.base[:12]} or a commit that adds only tests to it"
                self.reason("UNVERIFIED", f"oracle: characterization run {name} did not run on {want} (its `head` is "
                                          f"{ran[:12] or 'not recorded'})", 8)
                continue
            if code != 0:
                tree = "HEAD" if on_head else "the base"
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
                    self.reason("UNVERIFIED", f"oracle: {what} test {name} is named in no green test log: run the "
                                              "scoped tests with its test file in the selection and the runner's "
                                              "verbose flag, so the log names each test (gate.md step 8)", 8)
        self.test_first()
        visual_txt = os.path.join(self.g, "visual.txt")
        if os.path.isfile(visual_txt):
            self.source(visual_txt)
            out_lines += read(visual_txt).splitlines()
        self.oracle_text = "\n".join(out_lines) + ("\n" if out_lines else "")     # written by main, after every check

    def compile_red_new(self, text):
        """A red that oracle.py proved by a compile failure on new symbols only is never silent on the
        receipt: `; red: compile (new symbols: <names>) — <test>` per test, from its `oracle: red: compile (new
        symbols: …) — <test>, killed mutant(s) …` lines. Each named symbol must be on an added production line of
        the diff (a whole word), else UNVERIFIED; a result line that claims one with no such line is UNVERIFIED."""
        found = re.findall(r"^oracle: red: compile \(new symbols: (.+?)\) — (\S+), killed mutant\(s\) \S.*$", text, re.M)
        claimed = re.search(r"^oracle: red_green=proven \(.*; red: compile \(new symbols\) for (.+)\)\s*$", text, re.M)
        if claimed and not found:
            self.reason("UNVERIFIED", "oracle: the result line names a red by compile failure on new symbols, but the "
                                      "out.log has no `oracle: red: compile (new symbols: …) — <test>, killed "
                                      "mutant(s) …` line", 8)
        if not found:
            return ""
        added = [self.code_of(path, text_) for path, _, side, _, text_, _ in self.diff_lines()
                 if side == "+" and path and is_production(path, self.production_paths) and not is_doc(path)]
        parts = []
        for names, test in found:
            symbols = [n.strip() for n in names.split(",") if n.strip()]
            missing = [n for n in symbols if not any(re.search(r"(?<![\w$])" + re.escape(n) + r"(?![\w$])", a)
                                                     for a in added)]
            if missing:
                self.reason("UNVERIFIED", f"oracle: red by compile failure for {test} names {', '.join(missing)}, "
                                          "which no added production line of the diff declares", 8)
            parts.append(f"{', '.join(symbols)} — {test}")
        return "; red: compile (new symbols: " + "; ".join(parts) + ")"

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
        """Each red→green test was seen red in this wave (`red_seen:` + a non-empty $EV/red-<test>.log), and a
        `red_signal_amended:` line came before this wave's first `gate:` line and quotes a line of that log."""
        self.test_first_line = None
        if self.kind != "behaviour" or self.fast_path or (getattr(self, "docs_only", False) and
                                                          self.args.mode == "full"):
            return
        adopted = [t["name"] for t in self.red_green_tests() if t["name"] not in self.red_seen] if self.adopted else []
        if adopted:
            # P1: `red_seen: adopted <head sha>` stands for every red→green test with no line of its own; the oracle's
            # red on the base is then the only proof accepted.
            commit = self.commit_of(self.adopted)
            tip = getattr(self, "trial", None) or self.head
            if not commit or commit != self.commit_of(tip):
                self.reason("BLOCKED", f"oracle: red_seen: adopted {self.adopted} is not the PR head", 8)
            if not self.proven:
                self.reason("BLOCKED", "oracle: red_seen: adopted needs the oracle to prove red on the base for every "
                                       f"red→green test ({', '.join(adopted)})", 8)
            self.test_first_line = "test-first: not shown (adopted PR)"
        for test in self.red_green_tests():
            name = test["name"]
            if name in adopted:
                continue
            safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)
            log = os.path.join(self.ev, "red-" + safe + ".log")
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
                chain = self.rebased.get(name, [sha])
                commit = self.commit_of(chain[-1])
                mapped = f" (rebased to {chain[-1]})" if len(chain) > 1 else ""
                if getattr(self, "trial", None):
                    # On a trial merge the red commit belongs to the PR head, after its merge-base with the base
                    mb = git("merge-base", self.base, self.trial, check=False).strip()
                    inside = commit and self.is_ancestor(commit, self.trial) and (
                        commit == mb or not self.is_ancestor(commit, mb))
                    where = "between the merge-base and the PR head"
                else:
                    inside = commit and self.is_ancestor(self.base, commit) and self.is_ancestor(commit, self.head)
                    where = "between the base and HEAD"
                if not inside:
                    self.reason("BLOCKED", f"oracle: red_seen: {name} at {sha}{mapped}, which is not a commit {where}",
                                8)
                elif code == 0:
                    self.reason("BLOCKED", f"oracle: red_seen: {name} exit 0 — the test was not seen red", 8)
                if inside:
                    start = mb if getattr(self, "trial", None) else self.base
                    edits = self.red_range_production(start, commit)
                    if edits:
                        self.reason("UNVERIFIED", f"oracle: red_seen: {name} at {sha}{mapped}: the commits up to it "
                                                  f"({start[:12]}..{commit[:12]}) change production file(s) "
                                                  f"{', '.join(edits[:5])}{' …' if len(edits) > 5 else ''}: the test "
                                                  "must be seen red against the base's production code — commit the "
                                                  "test (and its test data) first, see it red, then the fix "
                                                  "(station 3)", 8)
                if text.strip():
                    self.red_run_check(test, safe, text, sha, code)
            if name in self.amended:
                observed, before_gate = self.amended[name]
                if not before_gate:
                    self.reason("BLOCKED", f"oracle: red_signal_amended for {name} was written after this wave's "
                                           "first gate: line", 8)
                if not observed or not any(observed in line for line in text.splitlines()):
                    self.reason("BLOCKED", f"oracle: red_signal_amended for {name} quotes no line of "
                                           f"{os.path.basename(log)}", 8)

    def red_range_production(self, start, commit):
        """The production files `start..commit` changes (the range a red_seen: commit closes): every changed
        path but a test file or test data (is_test), a doc, a lockfile or LICENSE-like file (is_production), a
        package manifest and test-runner configuration (locked_files MANIFEST, RUNNER: what a new test may need); a
        path the plan lists in production_paths always counts."""
        names = git("diff", "--name-only", "-z", "--no-renames", start, commit, check=False).split("\0")
        return sorted(p for p in names if p and (p in self.production_paths or (
            is_production(p, self.production_paths) and not lf.matches(p, lf.MANIFEST) and
            not lf.matches(p, lf.RUNNER))))

    def commit_of(self, sha):
        return git("rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}", check=False).strip() or None

    @staticmethod
    def is_ancestor(a, b):
        return subprocess.run(["git", "merge-base", "--is-ancestor", a, b], capture_output=True).returncode == 0

    def red_run_check(self, test, safe, text, sha, code):
        """$EV/red-<test>.log is bound to the run that wrote it: byte for byte the out.log of a run directory
        $EV/red-<test>[-r<k>] (`run_logged.py start`), or a `run_logged.py run` log carrying that run's own
        `run_logged: head=`, `run_logged: cmd=` and exit lines. Its command is the plan entry's cmd, its head the
        red_seen: commit, its exit red_seen:'s."""
        name = test["name"]
        log = os.path.join(self.ev, "red-" + safe + ".log")
        data = read(log, binary=True)
        runs = [p for p in glob.glob(os.path.join(glob.escape(self.ev), "red-" + safe + "*"))
                if os.path.isdir(p) and re.fullmatch(re.escape("red-" + safe) + r"(?:-r\d+)?", os.path.basename(p))]
        bound = [r for r in sorted(runs) if os.path.isfile(os.path.join(r, "out.log")) and
                 read(os.path.join(r, "out.log"), binary=True) == data]
        if bound:
            run = bound[-1]
            where = os.path.basename(run)
            rcode, _, cmd = self.run_facts(run)
            if cmd is None:
                cmd = self.run_file(run, "cmd")
            head = self.run_file(run, "head")
        else:
            heads = re.findall(r"^run_logged: head=(\S+)", text, re.M)
            cmds = re.findall(r"^run_logged: cmd=(.*)$", text, re.M)
            codes = EXIT_LINE.findall(text)
            if not (heads and cmds and codes):
                self.reason("BLOCKED", f"oracle: red-{safe}.log is not bound to its run: neither the out.log of a run "
                                       f"directory $EV/red-{safe}/ nor a run_logged.py run log with its head=, cmd= "
                                       "and exit lines (station 3)", 8)
                return
            where, head, rcode = f"red-{safe}.log", heads[-1], int(codes[-1][1])
            cmd = re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), cmds[-1])
        if not cmd or command_argv(cmd) != command_argv(str(test.get("cmd") or "")):
            self.reason("BLOCKED", f"oracle: {where} ran `{(cmd or '(no command line)')[:200]}`, not the plan's cmd "
                                   f"for {name}", 8)
        want = self.commit_of(sha)
        if not head or head == "none":
            self.reason("BLOCKED", f"oracle: {where} records no head (run_logged.py writes it)", 8)
        elif not ((want and self.commit_of(head) == want) or head.lower().startswith(sha.lower())):
            self.reason("BLOCKED", f"oracle: {where} ran at {head[:12]}, not at the red_seen: commit {sha}", 8)
        if rcode != code:
            self.reason("BLOCKED", f"oracle: {where} exited {rcode}, red_seen: says exit {code}", 8)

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

    def char_base(self, rev):
        """True when a char-<n> run's recorded head is the base, or a commit on top of it whose every change is a
        test file (the characterization commit of gate.md step 8: base + the test only)."""
        sha = git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", check=False).strip()
        if not sha or sha == self.base:
            return bool(sha)
        if subprocess.run(["git", "merge-base", "--is-ancestor", self.base, sha], capture_output=True).returncode:
            return False
        changed = git("diff", "--name-only", "--no-renames", self.base, sha, check=False).splitlines()
        return bool(changed) and all(lf.is_test(p) for p in changed)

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
        if ac == "auto":
            parsed = tool_args(rest, {"--spec", "--head", "--pass-env", "--base", "--out", "--tests", "--deps-from",
                                      "--workers", "--budget"}, {"--allow-credential-env", "--auto"})
            if parsed is None or "--auto" not in parsed[1]:
                return "it is not `oracle.py mutate --auto` with the options of gate.md step 8"
            # --workers N and --budget SECS change only how long the run takes: a kill under several workers is
            # confirmed serially, a mutant the budget leaves unrun is an unkilled site (unkilled_check)
            for opt in ("--workers", "--budget"):
                values = parsed[1].pop(opt, [])
                if len(values) > 1 or any(not re.fullmatch(r"[1-9]\d{0,6}", v) for v in values):
                    return f"its {opt} is not one whole number above 0"
            if os.path.realpath(parsed[1].get("--out", [""])[0] or "/nonexistent") != \
                    os.path.realpath(os.path.join(self.ev, "mutation-auto.json")):
                return "its --out is not $EV/mutation-auto.json"
            parsed[1].pop("--auto")
            parsed[1].pop("--out")
            # --tests FILE, the guard tests the mutants also run against: tests of the plan or pinned guards
            tests = parsed[1].pop("--tests", [])
            if len(tests) > 1:
                return "an option given twice"
            self.guard_test_names = None
            if tests:
                problem = self.guard_tests_problem(tests[0])
                if problem:
                    return problem
        else:
            parsed = tool_args(rest, {"--spec", "--head", "--pass-env", "--deps-from"} |
                               ({"--base", "--ac", "--patch"} if ac else {"--compile-red", "--rerun"}),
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
        if "--deps-from" in opts:
            # The human-installed dependency dirs of the task's worktree, linked read-only into the oracle's
            # worktrees: only the worktree under gate itself, given as an absolute path
            deps = opts["--deps-from"][0]
            top = os.path.realpath(git("rev-parse", "--show-toplevel").strip())
            if not os.path.isabs(deps) or os.path.realpath(deps) != top:
                return f"its --deps-from {deps} is not the worktree under gate ({top}, as an absolute path)"
        if ac == "auto":
            return None
        if ac:
            if opts.get("--ac") != [ac]:
                return f"its --ac is not {ac}"
            patch = os.path.join(self.ev, f"mutation-{ac}.diff")
            if os.path.realpath(opts.get("--patch", [""])[0] or "/nonexistent") != os.path.realpath(patch):
                return f"its --patch is not $EV/mutation-{ac}.diff"
        else:
            # --rerun flaky leaves a test without a flaky signal one green HEAD run; oracle() then needs its green
            # run in the mutation baseline (flaky_singles)
            if opts.get("--rerun", ["always"])[0] not in ("always", "flaky"):
                return "its --rerun is not always or flaky"
            # Block by default; warn only when .aas/config says so. oracle.py's own default is block too, so a
            # run without --compile-red runs as block.
            want = self.config_list("oracle_compile_red") or ["block"]
            if len(want) != 1 or want[0] not in ("warn", "block"):
                raise BadInput(f".aas/config: oracle_compile_red must be warn or block, not {', '.join(want)}")
            if opts.get("--compile-red", ["block"])[0] != want[0]:
                return f"its --compile-red is not {want[0]} (oracle_compile_red of .aas/config, default block)"
        return None

    def guard_tests_problem(self, path):
        """Why --tests FILE of `mutate --auto` is not $G/guard-tests.json holding only tests of the plan (its
        existing_unchanged, guard or red→green entries, with the plan's cmd) or pinned guards; None when it is.
        Sets guard_test_names, which the run's out.log line `oracle: guard tests (--tests): …` must repeat."""
        want = os.path.join(self.g, "guard-tests.json")
        if os.path.realpath(path) != os.path.realpath(want):
            return "its --tests is not $G/guard-tests.json"
        try:
            data = json.loads(read(want))
        except (OSError, ValueError):
            return "its --tests file $G/guard-tests.json is missing or does not parse"
        if not isinstance(data, list) or not data or not all(
                isinstance(t, dict) and set(t) == {"name", "cmd"} and all(isinstance(t[k], str) for k in t)
                for t in data):
            return "its --tests file is not a JSON list of {\"name\", \"cmd\"}"
        self.source(want)
        plan = {str(t["name"]): str(t.get("cmd") or "") for t in self.plan_tests() if t.get("name")}
        pinned = set(self.pins) | {n for p in self.pins for n in self.guard_names(p)}
        for test in data:
            if test["name"] not in plan and test["name"] not in pinned:
                return f"its --tests names {test['name']}, not a test of the plan or a pinned guard"
            if plan.get(test["name"]) and " ".join(plan[test["name"]].split()) != " ".join(test["cmd"].split()):
                return f"its --tests entry {test['name']} does not run the plan's cmd for it"
        self.guard_test_names = [t["name"] for t in data]
        return None

    def mutation(self):
        """Tiers M and L (P0 included) and tier XS, kind behaviour: every AC with a red→green entry in the plan kills at
        least one mechanical mutant of `oracle.py mutate --auto` (<G>/mutation-auto, $EV/mutation-auto.json), else
        the author's patch of that AC kills (`oracle.py mutate --ac AC-<n> --patch $EV/mutation-AC-<n>.diff` in
        <G>/mutation-AC-<n>). An AC with neither is UNVERIFIED; a surviving patch is BLOCKED."""
        ac_tests = self.ac_tests()
        # Tier XS of kind behaviour is held to the per-AC rule of tier M too (and to its per-file kills,
        # file_kills)
        needed = self.tier_value == "L" or self.priority == "P0" or \
            (self.tier_value in ("M", "XS") and self.kind == "behaviour")
        self.no_candidate_text = None
        if not needed or not ac_tests:
            self.mutation_line = "mutation: not required" + ("" if ac_tests else " (no AC has a red→green entry)")
            return
        if not self.proven:
            self.mutation_line = "mutation: not run — the oracle is not proven"
            self.reason("UNVERIFIED", f"oracle: tier {self.tier_value} needs a mutation check, which runs only after "
                                      f"red_green=proven ({self.oracle_line})", 8)
            return
        acs = sorted(ac_tests, key=lambda a: int(a[3:]))
        auto, auto_part = self.auto_mutants(acs)
        patched, patch_parts = [], []
        for ac in acs:
            if not self.newest_run(f"mutation-{ac}"):
                if not auto.get(ac):
                    self.reason("UNVERIFIED", f"oracle: mutation check missing for {ac}: no auto mutant killed by it "
                                              f"and no $EV/mutation-{ac}.diff run", 8)
                continue
            result = self.patch_result(ac, ac_tests[ac])
            patch_parts.append(f"{ac} {result}")
            if result == "killed":
                patched.append(ac)
        for ac in acs:
            if not auto.get(ac) and self.newest_run(f"mutation-{ac}") and ac not in patched:
                self.reason("UNVERIFIED", f"oracle: {ac} kills no auto mutant and its own mutation patch did not "
                                          "kill", 8)
        returns = self.return_check(patched)
        self.returns_checked = True
        self._killing = patched
        unkilled = self.unkilled_check(self._auto_data, getattr(self, "_auto_log", ""), patched) \
            if getattr(self, "_auto_data", None) else ""
        self.mutation_line = "mutation: " + auto_part + (f"; patch {', '.join(patch_parts)}" if patch_parts else "") + \
            (f"; returns: {returns}" if returns else "")
        if self.kind == "behaviour":
            self.no_candidate_text = self.no_candidate_check(patched)
            if self.no_candidate_text:
                self.mutation_line += f"; no mutant: {self.no_candidate_text}"
        self.mutation_line += unkilled

    def no_candidate_check(self, patched):
        """Kind behaviour: a changed production code file in which oracle.py finds no mechanical mutant
        (mutable_files) is never `none needed`: a killed mutant in it in the counted mutate --auto run, or the killing
        patch of one of its ACs ($EV/mutation-AC-<n>.diff, `patched`) that touches it (a hunk in that file). Else
        UNVERIFIED. Returns `<file> mutant|patch AC-<n>|missing · …`,
        or "" when every changed production code file has a mutant (or that cannot be read)."""
        need = self.mutable_files()
        if need is None:
            return ""
        free = sorted(p for p in self.paths if p not in need and is_production(p, self.production_paths) and
                      not is_doc(p) and os.path.splitext(p)[1].lower() in CODE_EXT and
                      self.exists(p, (self.head,)))
        data = getattr(self, "_auto_data", None) or {}
        killed = {str(m.get("file")) for m in data.get("mutants", []) or []
                  if isinstance(m, dict) and m.get("result") == "killed"}
        shown = []
        for path in free:
            if path in killed:              # the counted mutate --auto run killed a mutant in it after all
                shown.append(f"{path} mutant")
                continue
            by = next((ac for ac in sorted(patched, key=lambda a: int(a[3:])) if self.patch_touches(ac, path)), None)
            if by:
                shown.append(f"{path} patch {by}")
                continue
            shown.append(f"{path} missing")
            self.reason("UNVERIFIED", f"oracle: {path} has no mechanical mutant (oracle.py finds no mutable changed "
                                      "line in it), so a test's kill cannot show it is exercised: the killing patch of "
                                      "one of its ACs ($EV/mutation-AC-<n>.diff, `oracle.py mutate --ac`) must change "
                                      "a code line of it (a comment, blank, re-spaced or re-added line does not "
                                      "count; gate.md step 8)", 8)
        return " · ".join(shown)

    def patch_touches(self, ac, path):
        """True when $EV/mutation-<ac>.diff (a patch whose run killed with that AC's own test, `patched`)
        changes a code line of `path`. A hunk in that file must remove or add a line with code on it
        (static_check.code_only non-empty) that the other side of the hunk does not hold again, compared without
        whitespace and comments (string literals kept, code_key); a comment, a blank line, or a re-spaced or
        re-added line changes no code."""
        try:
            text = read(os.path.join(self.ev, f"mutation-{ac}.diff"))
        except OSError:
            return False
        sc = static_check_module()
        code = (lambda t: sc.code_only(path, t)) if sc else (lambda t: t)

        def key(line):              # its code without whitespace and comments, string literals kept
            bare = strip_comments(path, line)
            bare = line if bare is None else bare
            return code_key(code(bare), bare)
        for removed, added in diff_hunks(text, path):
            gone = [key(r) for r in removed if code(r).strip()]
            new = [key(a) for a in added if code(a).strip()]
            if any(k and k not in new for k in gone) or any(k and k not in gone for k in new):
                return True
        return False

    def ac_tests(self):
        """{AC-<n>: [names of its red→green tests]} from the plan."""
        out = {}
        for t in self.red_green_tests():
            ac = re.fullmatch(r"\s*AC-(\d+)\s*", str(t.get("ac_ref", "")))
            if ac:
                out.setdefault(f"AC-{ac.group(1)}", []).append(t["name"])
        return out

    def patch_result(self, ac, tests):
        """The result of the newest <G>/mutation-<ac> run (`oracle.py mutate --ac <ac> --patch
        $EV/mutation-<ac>.diff`): killed, survived, timeout, inconclusive or `not counted`, its reasons written."""
        run = self.newest_run(f"mutation-{ac}")
        code, elapsed, cmd = self.run_facts(run)
        self.env_check(f"mutation run {os.path.basename(run)}", run)
        self.wait_cap_check(f"oracle: {os.path.basename(run)}", run, code, elapsed)
        for earlier in self.earlier_runs(f"mutation-{ac}", (1,)):
            self.reason("BLOCKED", f"oracle: mutation survived in {earlier}; a rerun does not wipe it", 8)
        patch = os.path.join(self.ev, f"mutation-{ac}.diff")
        problem = self.oracle_call_problem(cmd, ac) or (None if os.path.isfile(patch) else f"no {patch}")
        if problem:
            self.reason("UNVERIFIED", f"oracle: {os.path.basename(run)} is not `oracle.py mutate --base <base> "
                                      f"--spec $G/ORACLE.json --ac {ac} --patch $EV/mutation-{ac}.diff`: "
                                      f"{problem}", 8)
            return "not counted"
        self.source(patch)
        out = read(os.path.join(run, "out.log")) if os.path.isfile(os.path.join(run, "out.log")) else ""
        by = re.findall(r"^mutation: " + re.escape(ac) + r" killed by (.+?)\s*$", out, re.M)
        if code == 0 and by and by[-1] in tests:
            return "killed"
        how, kill = self.cap_kill(f"mutation run for {ac}", run, code)
        if code == 124:
            self.reason("UNVERIFIED", f"oracle: mutation run for {ac} timeout — {how} (exit 124)" + kill, 8)
            return "timeout"
        if code == 1:
            self.reason("BLOCKED", f"oracle: mutation survived — the test for {ac} still passes", 8)
            return "survived"
        self.reason("UNVERIFIED", f"oracle: mutation run for {ac} inconclusive (exit {code}"
                                  f"{'' if code != 0 else ', no `killed by` line naming its test'})" + kill, 8)
        return "inconclusive"

    def return_files(self):
        """{path: [head line texts]} of the changed production files whose added lines return a value
        (returns_value: `return <expr>` or a returned string literal, never a `return` in a comment or string) or, in Rust, end a block with a tail expression (an added
        line with no `;` that the head file closes with `}` on its next line)."""
        sc = static_check_module()
        files = {}
        for path, _, side, line, text, _ in self.diff_lines():
            if side != "+" or not path or not is_production(path, self.production_paths) or is_doc(path) or \
                    os.path.splitext(path)[1].lower() not in CODE_EXT:
                continue
            code = sc.code_only(path, text) if sc else text
            if returns_value(code, text, path) or self.return_continuation(path, line, sc) or \
                    (path.endswith(".rs") and self.rust_tail(path, line, code, text)) or \
                    (path.endswith(".rb") and self.ruby_tail(path, line, code)):
                files.setdefault(path, []).append(text.strip())
        return files

    def head_lines(self, path):
        cache = self.__dict__.setdefault("_head_files", {})
        if path not in cache:
            cache[path] = git("show", f"{self.head}:{path}", check=False).splitlines()
        return cache[path]

    def return_continuation(self, path, line, sc):
        """Head line `line` continues a multi-line `return` (a `return (`, `return [`, `return {` … above
        it whose bracket is still open), so changing it changes the returned value."""
        lines = self.head_code(path)     # Whole-file reading, comments and multi-line strings carried
        depth = 0
        for k in range(line - 2, max(-1, line - 22), -1):
            if k >= len(lines):
                continue
            code = lines[k]
            depth += sum(code.count(c) for c in "([{") - sum(code.count(c) for c in ")]}")
            if depth > 0 and RETURN_WORD.search(code):
                return True
            if code.rstrip().endswith((";", ":")) and depth <= 0 and k < line - 2:
                return False
        return False

    def ruby_tail(self, path, line, code):
        """An added Ruby line that is the last expression of a method (the head's next code line is
        `end`): Ruby returns it."""
        bare = code.strip()
        if not bare or RUBY_NOT_TAIL.match(bare):
            return False
        after = [l.strip() for l in self.head_lines(path)[line:] if l.strip() and not l.strip().startswith("#")]
        return bool(after) and re.match(r"^end\b", after[0]) is not None

    def rust_tail(self, path, line, code, raw=""):
        bare = code.strip() or ("\"\"" if STRING_START.match(raw.strip()) else "")   # a string literal tail
        if not bare or bare.endswith((";", "{", "}", ",", "(", "[", "=>", "=", "&&", "||")) or \
                RUST_NOT_TAIL.match(bare):
            return False
        after = [l.strip() for l in self.head_lines(path)[line:] if l.strip()]
        return bool(after) and after[0].startswith("}")

    def return_check(self, patched):
        """A changed production file that returns a value (return_files) needs a **killed** return mutant
        (an op naming `return` or `tail`) in $EV/mutation-auto.json; with none (no auto run counted; a return
        mutant that survived or was inconclusive), the killing patch of one of its ACs (`patched`,
        $EV/mutation-<AC>.diff) must change a return value in that file (patch_changes_return). Else UNVERIFIED `no
        return mutant for <file>`. Returns the receipt text, or "" when no file returns a value."""
        data = getattr(self, "_auto_data", None) or {}
        files = self.return_files()
        shown = []
        for path in sorted(files):
            if any(isinstance(m, dict) and str(m.get("file")) == path and m.get("result") == "killed" and
                   re.search(r"(?i)return|tail", str(m.get("op"))) for m in data.get("mutants", []) or []):
                shown.append(f"{path} mutant")
                continue
            by = next((ac for ac in sorted(patched, key=lambda a: int(a[3:]))
                       if self.patch_changes_return(ac, path, files[path])), None)
            if by:
                shown.append(f"{path} patch {by}")
                continue
            shown.append(f"{path} missing")
            self.reason("UNVERIFIED", f"oracle: no return mutant for {path}: $EV/mutation-auto.json lists no killed "
                                      "one, so the killing patch of one of its ACs ($EV/mutation-AC-<n>.diff, "
                                      "`oracle.py mutate --ac`) must change a return value in it: replace a line that "
                                      "returns a value with a different one (gate.md step 8)", 8)
        return " · ".join(shown)

    def patch_changes_return(self, ac, path, tails):
        """True when $EV/mutation-<ac>.diff changes a return value in `path`: one of its hunks in that
        file removes a line that returns a value (or is one of the Rust `tails`) and adds lines none of which is
        that line again, compared without whitespace and comments (string literals kept). A re-added, re-spaced or
        newly added return elsewhere is not a change of a return value."""
        try:
            text = read(os.path.join(self.ev, f"mutation-{ac}.diff"))
        except OSError:
            return False
        sc = static_check_module()
        code = (lambda s: sc.code_only(path, s)) if sc else (lambda s: s)
        for removed, added in diff_hunks(text, path):
            if not added:
                continue
            keys = {code_key(code(a), a) for a in added}
            if any((returns_value(code(r), r, path) or r.strip() in tails) and code_key(code(r), r) not in keys
                   for r in removed):
                return True
        return False

    def mutable_files(self):
        """{path} of the changed production files that have at least one mechanical mutant (oracle.py's own
        auto_candidates, so the receipt and the mutants agree on "a mutable line"); None when that cannot be read."""
        try:
            import oracle as orc
            root = git("rev-parse", "--show-toplevel").strip()
            found = orc.auto_candidates(root, self.base, self.head, set(self.production_paths))
            # The old path of a rename is not asked for (its only mutant restores a file the task moved)
            renamed = set()
            status = git("diff", "--name-status", "-M", "-z", self.base, self.head, check=False).split("\0")
            i = 0
            while i < len(status) - 1:
                if status[i][:1] in ("R", "C"):
                    if status[i][:1] == "R":
                        renamed.add(status[i + 1])
                    i += 3
                else:
                    i += 2
            return {path for path, mutants in found.items() if mutants and path not in renamed}
        except Exception:                 # noqa: BLE001 — unreadable: every changed production file is asked
            return None

    def file_kills(self):
        """Kind refactor or config, every adopted PR, and tier XS of kind behaviour: each changed
        production file that has a mechanical
        mutant needs at least one of them killed in <G>/mutation-auto (`oracle.py mutate --auto`; for refactor and
        config with `--tests <the plan's guard tests>`), read from its out.log line `mutation file: <path>
        killed=<k> survived=<s> inconclusive=<i>`, which must agree with its `mutant i/n` lines. Else UNVERIFIED."""
        self.file_kill_line = None
        why = f"kind {self.kind}" if self.kind in ("refactor", "config") else \
            "an adopted PR" if self.adopted_pr() else \
            "tier XS, kind behaviour" if self.tier_value == "XS" and self.kind == "behaviour" else None
        if not why or self.fast_path or (getattr(self, "docs_only", False) and self.args.mode == "full"):
            return
        need = self.mutable_files()
        if need is not None and not need:
            if self.kind == "behaviour":
                # Never `none needed` for a behaviour change: each file needs a killing AC patch in it
                # (no_candidate_check, run by mutation())
                self.file_kill_line = "mutation files: no changed production line has a mutant" + \
                    (f" — each needs a killing AC patch: {self.no_candidate_text}"
                     if getattr(self, "no_candidate_text", None) else "")
            else:
                self.file_kill_line = "mutation files: none needed (no changed production line has a mutant)"
            if self.proven or self.kind != "behaviour":
                self.xs_returns()       # A file that returns a value still needs its return checked
            return
        if self.blocked_before(8):
            self.file_kill_line = "mutation files: not run — an earlier step blocked"
            return
        if self.kind == "behaviour" and not self.proven:
            self.file_kill_line = "mutation files: not run — the oracle is not proven"
            self.reason("UNVERIFIED", f"oracle: {why} needs `oracle.py mutate --auto` with a kill in every changed "
                                      "production file, which runs only after red_green=proven", 8)
            return
        logged, log, data = self.auto_run(False)
        if logged is None:
            self.file_kill_line = f"mutation files: {log}"
            if log == "auto not run":
                self.reason("UNVERIFIED", f"oracle: {why} needs `oracle.py mutate --auto"
                                          f"{' --tests $G/guard-tests.json' if self.kind != 'behaviour' else ''}` with a "
                                          "kill in every changed production file: no <G>/mutation-auto run", 8)
            return
        per = {m.group(1): tuple(int(m.group(i)) for i in (2, 3, 4)) for m in re.finditer(
            r"^mutation file: (.+?) killed=(\d+) survived=(\d+) inconclusive=(\d+)\s*$", log, re.M)}
        derived = {}
        for path, _, _, result in logged:
            derived.setdefault(path, [0, 0, 0])[("killed", "survived", "inconclusive").index(result)] += 1
        stated = data.get("per_file") if isinstance(data.get("per_file"), dict) else {}
        stated = {p: tuple(v.get(k) for k in ("killed", "survived", "inconclusive")) for p, v in stated.items()
                  if isinstance(v, dict)}
        off = sorted(p for p in set(per) | set(derived) | set(stated)
                     if per.get(p) != tuple(derived.get(p, (0, 0, 0))) or (stated and stated.get(p, per.get(p)) !=
                                                                           per.get(p)))
        if off:
            self.reason("UNVERIFIED", "oracle: the `mutation file:` lines of mutation-auto/out.log do not agree with "
                                      f"its mutant lines or its JSON per_file ({', '.join(off[:3])})", 8)
            self.file_kill_line = "mutation files: not counted"
            return
        files = sorted(need) if need is not None else sorted(
            p for p in self.paths if is_production(p, self.production_paths) and not is_doc(p))
        shown = []
        for path in files:
            if path not in per:
                self.reason("UNVERIFIED", f"oracle: no `mutation file: {path} …` line in mutation-auto/out.log ({why} "
                                          "needs a kill in every changed production file)", 8)
                shown.append(f"{path} no line")
                continue
            killed, survived, unclear = per[path]
            if not killed + survived + unclear and need is None:
                shown.append(f"{path} no mutable line")      # oracle.py gives every file with a mutable line a mutant
                continue
            if not killed + survived + unclear:
                self.reason("UNVERIFIED", f"oracle: no mechanical mutant of {path} ran (it has a mutable line)", 8)
            elif not killed:
                self.reason("UNVERIFIED", f"oracle: no mechanical mutant of {path} was killed ({survived} survived, "
                                          f"{unclear} inconclusive): {why} needs its tests to kill one", 8)
            shown.append(f"{path} {killed}/{killed + survived + unclear} killed")
        self.file_kill_line = "mutation files: " + " · ".join(shown) + \
            self.unkilled_check(data, log, self.killing_patches())
        self.xs_returns()

    def xs_returns(self):
        """Below tier M (tiers M and L check it in mutation()), kind behaviour: a file that returns a value
        needs a killed return mutant or a killing AC patch that changes a return value; appended to the
        `mutation files:` line."""
        if self.kind != "behaviour" or self.tier_value in ("M", "L") or self.priority == "P0" or \
                getattr(self, "returns_checked", False):
            return
        returns = self.return_check(self.killing_patches())
        if returns:
            self.file_kill_line += f"; returns: {returns}"

    def auto_mutants(self, acs):
        """({AC: mutants it killed}, receipt text) from <G>/mutation-auto and $EV/mutation-auto.json."""
        logged, _, _ = found = Gate.auto_run(self, True)     # through the class: a stubbed Gate reads it too
        if logged is None:
            return {}, found[1]
        per_ac = {ac: sum(1 for m in logged if m[3] == "killed" and ac in m[2]) for ac in acs}
        killed = sum(1 for m in logged if m[3] == "killed")
        return per_ac, f"auto {killed}/{len(logged)} killed; " + ", ".join(f"{ac} {per_ac[ac]}" for ac in acs)

    def auto_run(self, per_ac=True):
        """(mutant lines [(file, line, killers, result)], out.log text, JSON object) of <G>/mutation-auto, checked
        against $EV/mutation-auto.json; (None, receipt text, None) when it is not counted, with the reason
        written. `per_ac`: the JSON must hold per_ac (every AC mutation check; file_kills reads mutants and per_file)."""
        run = self.newest_run("mutation-auto")
        path = os.path.join(self.ev, "mutation-auto.json")
        self._auto_tried = True
        if not run:
            return None, "auto not run", None
        code, elapsed, cmd = self.run_facts(run)
        for earlier, ecode in Gate.earlier_on_head(self, "mutation-auto", lambda c: True):
            self.reason("UNVERIFIED", f"oracle: an earlier mutation-auto run {earlier} on this head (exit "
                                      f"{'none' if ecode is None else ecode}) stays visible: a rerun does not replace "
                                      "it (it counts as UNVERIFIED unless the head changed)", 8)
        self.env_check(f"mutation run {os.path.basename(run)}", run)
        Gate.wait_cap_check(self, f"oracle: {os.path.basename(run)}", run, code, elapsed)
        problem = self.oracle_call_problem(cmd, "auto")
        if problem:
            self.reason("UNVERIFIED", f"oracle: {os.path.basename(run)} is not `oracle.py mutate --auto --base <base> "
                                      f"--spec $G/ORACLE.json --out $EV/mutation-auto.json`: {problem}", 8)
            return None, "auto not counted", None
        how, kill = Gate.cap_kill(self, "mutation-auto", run, code)
        if code == 124:
            self.reason("UNVERIFIED", f"oracle: mutation-auto timeout — {how} (exit 124)" + kill, 8)
            return None, "auto timeout", None
        if code != 0:
            self.reason("UNVERIFIED", f"oracle: mutation-auto inconclusive (exit {code})" + kill, 8)
            return None, f"auto inconclusive (exit {code})", None
        try:
            data = json.loads(read(path))
        except (OSError, ValueError):
            self.reason("UNVERIFIED", "oracle: $EV/mutation-auto.json is missing or does not parse", 8)
            return None, "auto not counted", None
        self.source(path)
        # oracle.py's schema: an object with base, head, mutants (a list of objects) and per_ac (an object)
        keys = ("base", "head", "mutants", "per_ac") if per_ac else ("base", "head", "mutants")
        missing = [k for k in keys if k not in data] if isinstance(data, dict) else None
        if missing is None or missing or not isinstance(data["mutants"], list) or \
                not all(isinstance(m, dict) for m in data["mutants"]) or \
                not isinstance(data.get("per_ac", {}), dict):
            self.reason("UNVERIFIED", "oracle: $EV/mutation-auto.json is not oracle.py's object (base, head, mutants "
                                      "list, per_ac)" + (f": missing {', '.join(missing)}" if missing else ""), 8)
            return None, "auto not counted", None
        mutants = data["mutants"]
        started = Gate.run_file(self, run, "started") or ""
        # a reused run's JSON is the one its earlier run wrote (bound below by the sha256 line of its out.log)
        if not self.fresh(path) and not (Gate.reused_ok(self, run) and started.isdigit() and
                                         os.path.getmtime(path) >= int(started) - 1):
            self.reason("UNVERIFIED", "oracle: $EV/mutation-auto.json was written before this gate", 8)
            return None, "auto not counted", None
        if not self.same_commit(str(data["head"]), self.head) or not self.same_commit(str(data["base"]), self.base):
            self.reason("UNVERIFIED", "oracle: $EV/mutation-auto.json is for another base or head", 8)
            return None, "auto not counted", None
        # The kills are counted from the run's own out.log, one `mutant <i>/<n> <file>:<line> <op>: killed by
        # AC-x[,AC-y] | survived | inconclusive` line per mutant, and the JSON is bound to it by the last line
        # `mutation: auto json sha256 <hex>`; the JSON must agree mutant by mutant.
        log = read(os.path.join(run, "out.log")) if os.path.isfile(os.path.join(run, "out.log")) else ""
        sums = re.findall(r"^mutation: auto json sha256 ([0-9a-f]{64})\s*$", log, re.M)
        if not sums or sums[-1] != sha256_file(path):
            self.reason("UNVERIFIED", "oracle: $EV/mutation-auto.json is not the file its run wrote (no `mutation: "
                                      "auto json sha256` line in its out.log, or another sha256)", 8)
            return None, "auto not counted", None
        # A path may hold spaces; it ends at the last `:<line> ` before the operator token, which holds no
        # `:<digits> ` (oracle.py's labels: `== -> !=`, `int +1`, `return -> None`, `reinsert` …)
        lines = re.findall(r"^mutant (\d+)/(\d+) (.+):(\d+) (\S(?:(?!:\d+ ).)*?): (killed by (\S+)|survived|"
                           r"inconclusive)\s*$", log, re.M)
        logged = [(m[2], int(m[3]), sorted(m[6].split(",")) if m[6] else [],
                   "killed" if m[6] else m[5]) for m in lines]
        stated = [(str(m.get("file")), m.get("line"), sorted(m.get("killed_by") or []), m.get("result"))
                  for m in mutants]
        ops = [m[4] for m in lines] == [str(m.get("op")) for m in mutants]
        if logged != stated or not ops or \
                any(int(m[0]) != i or int(m[1]) != len(lines) for i, m in enumerate(lines, 1)):
            self.reason("UNVERIFIED", "oracle: $EV/mutation-auto.json does not agree with the mutant lines of "
                                      f"{os.path.basename(run)}/out.log", 8)
            return None, "auto not counted", None
        names = getattr(self, "guard_test_names", None)
        said = re.findall(r"^oracle: guard tests \(--tests\): (.*?)\s*$", log, re.M)
        if names and said[-1:] != [", ".join(names)]:
            self.reason("UNVERIFIED", f"oracle: {os.path.basename(run)}/out.log does not name the guard tests of "
                                      "$G/guard-tests.json (`oracle: guard tests (--tests): …`)", 8)
            return None, "auto not counted", None
        self._auto_data, self._auto_log = data, log
        return logged, log, data

    def flaky_singles(self):
        """`oracle.py --rerun flaky`: a test the oracle ran green once on HEAD (`oracle: single green run: <name>`)
        counts only when the counted mutate --auto run of this head lists it in its JSON's baseline_green and prints
        `mutation: baseline green: <AC|guards> <name>`."""
        singles = list(dict.fromkeys(getattr(self, "single_green", None) or []))
        if not singles:
            return
        if not getattr(self, "_auto_tried", False) and self.newest_run("mutation-auto"):
            Gate.auto_run(self, False)
        data = getattr(self, "_auto_data", None) or {}
        log = getattr(self, "_auto_log", "") if data else ""
        listed = data.get("baseline_green") if isinstance(data.get("baseline_green"), list) else []
        green = {str(b.get("name")) for b in listed if isinstance(b, dict)} & \
            set(re.findall(r"^mutation: baseline green: \S+ (.+?)\s*$", log, re.M))
        missing = [name for name in singles if name not in green]
        for name in missing:
            self.reason("UNVERIFIED", f"oracle: {name} has one green run on head and no mutation baseline", 8)
        if not missing:
            self.oracle_line += f"; second green from the mutation baseline: {', '.join(singles)}"

    def killing_patches(self):
        """The ACs whose newest <G>/mutation-<AC> run killed with that AC's own test (patch_result), read once."""
        if getattr(self, "_killing", None) is None:
            acs = self.ac_tests()
            self._killing = [ac for ac in sorted(acs, key=lambda a: int(a[3:])) if self.newest_run(f"mutation-{ac}")
                             and self.patch_result(ac, acs[ac]) == "killed"]
        return self._killing

    def patch_head_lines(self, ac):
        """{path: {HEAD line numbers}} that a hunk of $EV/mutation-<ac>.diff removes or replaces (its `-` lines,
        numbered on the old side, which is HEAD)."""
        out, path, left = {}, None, [0, 0]
        try:
            text = read(os.path.join(self.ev, f"mutation-{ac}.diff"))
        except OSError:
            return out
        old = 0
        for line in text.splitlines():
            if left[0] <= 0 and left[1] <= 0:
                m = re.match(r"^--- (?:a/)?([^\t]+?)\s*(?:\t.*)?$", line)
                if m:
                    path = m.group(1)
                    continue
                m = re.match(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,(\d+))? @@", line)
                if m:
                    old, left = int(m.group(1)), [int(m.group(2) or 1), int(m.group(3) or 1)]
                continue
            if line.startswith("-"):
                out.setdefault(path, set()).add(old)
                old, left[0] = old + 1, left[0] - 1
            elif line.startswith("+"):
                left[1] -= 1
            elif not line.startswith("\\"):
                old, left = old + 1, [left[0] - 1, left[1] - 1]
        return out

    def unkilled_check(self, data, log, patched):
        """Every mutable site on a changed production line is killed: oracle.py lists the others as JSON `unkilled`
        and its out.log line `UNVERIFIED: unkilled sites <file>:<line> …` (a site none of whose mutants was killed,
        or that the time budget left unrun); a HEAD line that a hunk of a killing $EV/mutation-AC-<n>.diff
        (`patched`) removes or replaces covers its site. What remains is UNVERIFIED `mutation: unkilled sites …`.
        Returns the receipt suffix, `""` when every site is killed or covered."""
        if getattr(self, "_unkilled_text", None) is not None:
            return self._unkilled_text
        self._unkilled_text = ""
        raw = data.get("unkilled", [])
        if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
            self.reason("UNVERIFIED", "oracle: $EV/mutation-auto.json `unkilled` is not a list of <file>:<line>", 8)
            raw = []
        sites, killed = set(raw), {}
        for m in data.get("mutants") or []:
            site = f"{m.get('file')}:{m.get('line')}"
            killed[site] = killed.get(site, False) or m.get("result") == "killed"
        sites |= {site for site, hit in killed.items() if not hit}
        said = re.findall(r"^UNVERIFIED: unkilled sites (.+?)\s*$", log or "", re.M)
        if set(said[-1].split() if said else []) != set(" ".join(raw).split()):
            self.reason("UNVERIFIED", "oracle: the `UNVERIFIED: unkilled sites` line of mutation-auto/out.log does "
                                      "not agree with $EV/mutation-auto.json `unkilled`", 8)
        cover = {}
        for ac in patched:
            for path, lines in self.patch_head_lines(ac).items():
                cover.setdefault(path, set()).update(lines)

        def order(site):
            path, _, line = site.rpartition(":")
            return path, int(line) if line.isdigit() else -1
        left = sorted((x for x in sites if not (order(x)[1] > 0 and order(x)[1] in cover.get(order(x)[0], ()))),
                      key=order)
        if left:
            shown = " ".join(left[:30]) + (f" … ({len(left) - 30} more)" if len(left) > 30 else "")
            self.reason("UNVERIFIED", f"mutation: unkilled sites {shown}", 8)
            self._unkilled_text = f"; unkilled sites: {shown}"
        return self._unkilled_text

    # ---- step 7 (Dependency audit) and step 10: the DEP scan and new dependencies ---------------------------------
    def dep_changes(self):
        """From the manifest and lockfile diff: `new_deps` (I3: a package a manifest adds, or a major-version
        increase), {ecosystem: [paths]}, and {ecosystem: changed package names} where a name is changed when a
        manifest or lockfile adds it or changes its version (an ecosystem is missing from it when one of its changed
        files cannot be read: then every advisory of a scan of that ecosystem counts)."""
        if getattr(self, "_dep_changes", None) is not None:
            return self._dep_changes
        new, ecos, changed, unread = [], {}, {}, set()
        for path in self.paths:
            eco = dep_ecosystem(path)
            if not eco:
                continue
            ecos.setdefault(eco, []).append(path)
            changed.setdefault(eco, set())
            before = git("show", f"{self.base}:{path}", check=False) if self.exists(path, (self.base,)) else ""
            after = git("show", f"{self.head}:{path}", check=False) if self.exists(path, (self.head,)) else ""
            reader = lock_versions if is_lockfile(path) else manifest_versions
            a, b = reader(path, before), reader(path, after)
            if a is None or b is None:
                unread.add(eco)
                if reader is manifest_versions:
                    new.append(f"{path}: dependencies not readable")
                continue
            if reader is manifest_versions and not any(fnmatch.fnmatchcase(os.path.basename(path), g)
                                                       for g in MANIFEST_READ):
                unread.add(eco)         # a manifest manifest_versions does not read (pom.xml, *.csproj, mix.exs …)
            for name, spec in sorted(b.items()):
                old = a.get(name)
                if old != spec:
                    changed[eco].add(dep_name(name, "pypi"))
                if reader is lock_versions:
                    continue
                if name not in a:
                    new.append(f"{name} added {dep_majors(spec)[1] or spec or 'unversioned'}")
                    continue
                was, now = dep_majors(old), dep_majors(spec)
                if was[0] is not None and now[0] is not None and now[0] > was[0]:
                    new.append(f"{name} major {'.'.join(map(str, was[0]))}.x→{now[1]}")
        for eco in unread:
            changed.pop(eco, None)
        self._dep_changes = (list(dict.fromkeys(new)), ecos, changed)
        return self._dep_changes

    def dep_log(self, path, table, label):
        """(entry of `table`, argv words, exit code) of a DEP log written by `run_logged.py run`, its reason written
        when it does not count ((None, None, code)); ("unavailable", argv words, 127) when the tool is not
        installed."""
        name, text = os.path.basename(path), read(path)
        self.source(path)
        codes = EXIT_LINE.findall(text)
        code = int(codes[-1][1]) if codes else None
        cmd = re.findall(r"^run_logged: cmd=(.*?)\s*$", text, re.M)
        try:
            argv = shlex.split(cmd[-1]) if cmd else []
        except ValueError:
            argv = []
        if code == 127 or re.search(r"^run_logged: cannot execute ", text, re.M):
            return "unavailable", argv, 127
        problem = self.log_problem(path, "prod")
        if problem and not problem.startswith("exit "):
            self.reason("UNVERIFIED", f"prod: {name} {problem}", 10)
            return None, None, code
        where = re.findall(r"^run_logged: head=(\S+) cwd=(.*?)\s*$", text, re.M)
        if not where or not self.same_commit(where[-1][0], self.head):
            self.reason("UNVERIFIED", f"dep: {name} did not run on HEAD {self.head[:12]} (its `run_logged: head=` "
                                      f"is {(where[-1][0] if where else 'not recorded')[:12]})", 10)
            return None, None, code
        top = os.path.realpath(git("rev-parse", "--show-toplevel").strip())
        cwd = os.path.realpath(where[-1][1])
        if cwd != top and not cwd.startswith(top + os.sep):
            self.reason("UNVERIFIED", f"dep: {name} ran in {where[-1][1]}, outside the worktree under gate", 10)
            return None, None, code
        entry, words = dep_tool(argv, table)
        if entry is None:
            self.reason("UNVERIFIED", f"dep: {name} is not a run of a known {label} ({words}: "
                                      f"{(cmd[-1] if cmd else 'no `run_logged: cmd=` line')[:100]}; gate.md step 7 "
                                      "lists them)", 10)
            return None, None, code
        return entry, words, code

    def dep_evidence(self, parts):
        """Risk area DEP (gate.md step 7, "Dependency audit"): $EV/prod-DEP-audit[-<eco>].log, a run of a known JSON
        scanner whose report is parsed (high and critical advisories in the packages the diff adds or changes; an
        advisory with no severity counts as high), and a licence check, $EV/prod-DEP-licence[-<eco>].log of a known
        licence tool or $EV/prod-DEP-licence-unavailable.log (a human's licence review). Sets self.dep (receipt.json
        `dep`) and returns the `dep audit:` text."""
        new, ecos, changed = self.dep_changes()
        self.dep = {"scanner": None, "high": None, "critical": None, "licence": None, "log": None}
        logs = sorted(glob.glob(os.path.join(glob.escape(self.ev), "prod-DEP-audit*.log")))
        stale = [l for l in logs if not self.fresh(l)]
        self.stale_area_logs += [os.path.basename(l) for l in stale]
        scanners, covered, waiting, tools, counted = [], set(), set(), [], []
        high = critical = unrated = outside = 0
        hit = []
        for log in [l for l in logs if l not in stale]:
            name = os.path.basename(log)
            entry, words, code = self.dep_log(log, DEP_SCANNERS, "JSON scanner")
            parts.append(f"{name} sha256 {sha256_file(log)} exit {code if code is not None else '?'}")
            if entry == "unavailable":
                tool = dep_tool(words, DEP_SCANNERS)[0]
                waiting |= set(ecos) if not tool or tool[1] == "*" else tool[1] & set(ecos)
                tools.append(words[0] if words else name)
                continue
            if entry is None:
                continue
            narrow = [f for f in entry[4] if any(w == f for w in words)]
            if narrow:
                self.reason("UNVERIFIED", f"dep: {name} narrows the scan ({', '.join(narrow)})", 10)
                continue
            found = dep_advisories(entry[0], dep_json_docs(read(log)))
            if isinstance(found, str):
                self.reason("UNVERIFIED", f"dep: {name}: {found}", 10)
                continue
            if found is None:
                self.reason("UNVERIFIED", f"dep: {name} holds no {entry[0]} JSON report", 10)
                continue
            if code and not found:
                self.reason("UNVERIFIED", f"dep: {name} exited {code} but its report lists no advisory", 10)
                continue
            mine = set(ecos) if entry[1] == "*" else entry[1] & set(ecos)
            covered |= mine
            scope = None if any(e not in changed for e in mine) else \
                {n for e in mine for n in changed.get(e, set())}
            for pkg, sev in found:
                if sev not in ("critical", "high", "unrated"):
                    continue
                if scope is not None and dep_name(pkg, "pypi") not in scope:
                    outside += 1
                    continue
                critical += sev == "critical"
                high += sev != "critical"
                unrated += sev == "unrated"
                hit.append(str(pkg))
            scanners.append(entry[0])
            counted.append(name)
        old = [os.path.basename(l) for l in glob.glob(os.path.join(glob.escape(self.ev), "prod-DEP-[0-9]*.log"))]
        unavailable = os.path.join(self.ev, "prod-DEP-unavailable.log")
        if os.path.isfile(unavailable) and self.fresh(unavailable):
            self.source(unavailable)
            parts.append(f"prod-DEP-unavailable.log sha256 {sha256_file(unavailable)} (awaiting a human)")
            waiting |= set(ecos) - covered
            tools.append("prod-DEP-unavailable.log")
        if tools:
            self.wait("prod", "DEP", "prod: evidence unavailable for DEP" +
                      f" (no audit tool: {', '.join(t for t in tools if not t.endswith('.log')) or 'see the log'})",
                      10)
        if not counted and not tools:
            parts.append("missing for DEP")
            self.reason("BLOCKED", "prod: evidence missing for DEP", 10)
            if old:
                self.reason("UNVERIFIED", f"dep: {', '.join(sorted(old))} is no scan the gate reads: save the "
                                          "scanner's JSON run as $EV/prod-DEP-audit.log (gate.md step 7)", 10)
        for eco in sorted(set(ecos) - covered - waiting) if counted else []:
            self.reason("UNVERIFIED", f"dep: no counted scan covers the {eco} files ({', '.join(ecos[eco][:3])}): run "
                                      f"its scanner as $EV/prod-DEP-audit-{eco}.log (gate.md step 7)", 10)
        if high + critical:
            shown = ", ".join(list(dict.fromkeys(hit))[:6]) + (" …" if len(set(hit)) > 6 else "")
            self.reason("BLOCKED", f"dep: {high + critical} high/critical advisory(ies) in packages this diff adds or "
                                   f"changes ({shown})", 10)
        licence = self.dep_licence(ecos, changed, parts)
        if counted:
            self.dep.update(scanner=", ".join(scanners), high=high, critical=critical, log=counted[0])
        self.dep["licence"] = licence
        if not counted:
            audit = "unavailable (no audit tool) — awaiting a human" if tools else "missing"
        else:
            audit = f"{', '.join(scanners)} ({', '.join(counted)}): {critical} critical · {high} high in packages " \
                    "this diff adds or changes" + (f" ({unrated} without a severity, counted as high)" if unrated
                                                   else "") + \
                    (f" · {outside} high/critical in packages it does not change (not counted)" if outside else "")
        return f"{audit} · licence: {licence}"

    def dep_licence(self, ecos, changed, parts):
        """The licence half of DEP: `checked`, `unavailable` or `missing`, its reasons and hand-offs written."""
        logs = [l for l in sorted(glob.glob(os.path.join(glob.escape(self.ev), "prod-DEP-licence*.log")))
                if not l.endswith("-unavailable.log")]
        stale = [l for l in logs if not self.fresh(l)]
        self.stale_area_logs += [os.path.basename(l) for l in stale]
        covered, review, missing_tools, checked = set(), [], [], False
        for log in [l for l in logs if l not in stale]:
            name = os.path.basename(log)
            entry, words, code = self.dep_log(log, DEP_LICENCE_TOOLS, "licence tool")
            parts.append(f"{name} sha256 {sha256_file(log)} exit {code if code is not None else '?'}")
            if entry == "unavailable":
                missing_tools.append(words[0] if words else name)
                continue
            if entry is None:
                continue
            if code:
                self.reason("BLOCKED", f"dep: licence check failed ({name} exit {code})", 10)
                continue
            mine = set(ecos) if entry[1] == "*" else entry[1] & set(ecos)
            if entry[4] != "exit":
                found = dep_licences(entry[0], dep_json_docs(read(log)), read(log))
                if found is None:
                    self.reason("UNVERIFIED", f"dep: {name} holds no {entry[0]} licence list", 10)
                    continue
                scope = None if any(e not in changed for e in mine) else \
                    {n for e in mine for n in changed.get(e, set())}
                review += [f"{pkg} ({lic or 'no licence'})" for pkg, lic in sorted(found.items())
                           if (scope is None or dep_name(pkg, "pypi") in scope) and (not lic or COPYLEFT.search(lic))]
            covered |= mine
            checked = True
        if review:
            self.handover_ask(f"needs_human: licence review: {', '.join(review[:12])}" +
                              (" …" if len(review) > 12 else ""))
        unavailable = os.path.join(self.ev, "prod-DEP-licence-unavailable.log")
        why = None
        if os.path.isfile(unavailable) and self.fresh(unavailable):
            self.source(unavailable)
            parts.append(f"prod-DEP-licence-unavailable.log sha256 {sha256_file(unavailable)}")
            why = next((l.strip() for l in read(unavailable).splitlines() if l.strip()), "no reason given")[:160]
        if missing_tools:
            why = (why + "; " if why else "") + f"{', '.join(missing_tools)} not installed"
        left = sorted(set(ecos) - covered)
        if why and (left or not checked):
            self.handover_ask(f"needs_human: licence review: {why}" +
                              (f" ({', '.join(left)})" if left else ""))
            return "unavailable"
        if not checked or left:
            self.reason("BLOCKED", "dep: no licence check" + (f" for {', '.join(left)}" if left and checked else "") +
                        ": save $EV/prod-DEP-licence.log from a known licence tool, or "
                        "$EV/prod-DEP-licence-unavailable.log with the reason (gate.md step 7)", 10)
            return "missing"
        return "checked"

    def handover_ask(self, ask):
        """A needs_human line receipt.json carries under `handover` (journaled, no stop; done_check closes it only
        by a forge-verified approval)."""
        if ask not in self.handover:
            self.handover.append(ask)

    # ---- step 10: area evidence -------------------------------------------------------------------
    def area_evidence(self):
        parts, dep, indicative, data_rows = [], "not applicable", [], []
        self.perf_accepted_lines, self.perf_capacity_lines = [], []
        self.stale_area_logs = []
        self.dep = None
        for area in self.active:
            if area in NO_RUN:
                continue
            if area == "DEP":
                dep = self.dep_evidence(parts)
                continue
            logs = sorted(glob.glob(os.path.join(glob.escape(self.ev), f"prod-{area}-[0-9]*.log")))
            # A log older than this gate's static.txt belongs to an earlier gate: it is ignored, neither
            # evidence nor a block; the area then needs a fresh log of its own (gate.md step 10)
            stale = [l for l in logs if not self.fresh(l)]
            self.stale_area_logs += [os.path.basename(l) for l in stale]
            logs = [l for l in logs if l not in stale]
            unavailable = os.path.join(self.ev, f"prod-{area}-unavailable.log")
            if logs:
                for log in logs:
                    name = os.path.basename(log)
                    problem = self.log_problem(log, "prod")
                    codes = EXIT_LINE.findall(read(log))
                    code = int(codes[-1][1]) if codes else None
                    parts.append(f"{name} sha256 {sha256_file(log)} exit {code if code is not None else '?'}")
                    if problem and problem.startswith("exit "):
                        self.reason("BLOCKED", f"prod: evidence run failed for {area} ({name} {problem})", 10)
                    elif problem:
                        self.reason("UNVERIFIED", f"prod: {name} {problem}", 10)
                    if area == "DATA":
                        data_rows.append((name, data_table_rows(read(log)), bool(DATA_ROWS.findall(read(log)))))
                    if area == "PERF":
                        text = read(log)
                        if not (all(p.search(text) for p in PERF_NUMBERS) or re.search(r"\bcount=\S", text)) or \
                                not re.search(r"\b(?:data_size|concurrency)=\S", text):
                            self.reason("UNVERIFIED", f"prod: {name} lacks p50=, p95=, p99= (or count=) and "
                                                      "data_size= or concurrency= (production.md §2, PERF)", 10)
                        if re.search(r"\bindicative\b", text, re.I):
                            indicative.append(name)
                        self.perf_compare(name, text)
            elif os.path.isfile(unavailable) and self.fresh(unavailable):
                self.source(unavailable)
                parts.append(f"prod-{area}-unavailable.log sha256 {sha256_file(unavailable)} (awaiting a human)")
                self.wait("prod", area, f"prod: evidence unavailable for {area}", 10)
            else:
                parts.append(f"missing for {area}")
                self.reason("BLOCKED", f"prod: evidence missing for {area}", 10)
        self.dep_line = f"dep audit: {dep}"
        # I3: a package a manifest adds, or a major-version increase, is a human's to approve, whatever the scan says
        self.new_deps = self.dep_changes()[0]
        self.new_deps_line = f"new dependencies: {'; '.join(self.new_deps)}" if self.new_deps else None
        if self.new_deps:
            self.handover_ask(f"needs_human: approve dependency change: {'; '.join(self.new_deps)}")
        self.area_line = "area evidence: " + (" · ".join(parts) if parts else "none required")
        self.data_volume(data_rows)
        # its own line, so a reviewer's AREA_EVIDENCE block (check_review reads the `area evidence:` line) is never
        # asked to carry a log of an earlier gate
        self.stale_area_line = "earlier gate's area logs (ignored): " + ", ".join(self.stale_area_logs) \
            if self.stale_area_logs else None
        self.perf_line = f"PERF: indicative ({', '.join(indicative)})" if indicative else None
        # The one PERF threshold, printed on every receipt (the reviewers read it from this token)
        budget = self.perf_budget()
        self.perf_budget_line = f"perf budget: perf_budget_pct={budget:g} (" + \
            (".aas/config" if self.config_list("perf_budget_pct") else "default") + ")"
        self.perf_accept_line = "PERF regression accepted: " + "; ".join(self.perf_accepted_lines) \
            if self.perf_accepted_lines else None
        self.perf_capacity_line = "PERF capacity (base → head): " + "; ".join(self.perf_capacity_lines) \
            if self.perf_capacity_lines else None

    def data_volume(self, data_rows):
        """The volume the DATA run's locks were read at. `data_rows` is [(log name, [(table, rows)], bare `rows=`
        seen)] of this gate's numbered DATA logs. The log states the rows per migrated table (data_table_rows: `rows
        <table>=<n>`, `table <table> rows=<n>`, or the DB tool's table); a count counts only for a table the diff's
        changed lines name. With a migration or a risky statement in the diff (merge risk DATA `found`), a log set
        with no such count is UNVERIFIED. When the smallest n
        is below `data_rehearsal_rows` of .aas/config (default DATA_REHEARSAL_ROWS), the receipt prints
        `lock: not measured at production volume (…)` and merge risk DATA becomes `cannot tell`: a lock taken on a
        few rows says nothing about a large table, so a human merges."""
        self.data_lock_line = None
        if not data_rows:
            return
        need = self.data_rehearsal_rows()
        changed = "\n".join(t for p, _, _, _, t, _ in self.diff_lines() if p and not lf.is_test(p)).lower()

        def touched(table):
            return any(re.search(r"(?<![\w$])" + re.escape(t) + r"(?![\w$])", changed)
                       for t in {table.lower(), table.lower().rsplit(".", 1)[-1]})
        counted = [(name, min(n for t, n in rows if touched(t))) for name, rows, _ in data_rows
                   if any(touched(t) for t, _ in rows)]
        if not counted:
            if getattr(self, "risk", {}).get("DATA", ("none",))[0] == "found":
                named = sorted({t for _, rows, _ in data_rows for t, _ in rows})
                bare = any(b for _, _, b in data_rows)
                self.reason("UNVERIFIED", f"prod: {', '.join(n for n, _, _ in data_rows)} print no `rows=<n>` for the "
                                          "migrated tables" +
                                          (f" (counts for {', '.join(named[:4])}, which the diff does not name)"
                                           if named else " (a bare `rows=<n>` names no table)" if bare else "") +
                                          ": the lock each statement takes is read at a volume, which the log states "
                                          "per table as `rows <table>=<n>` (production.md §2, DATA)", 10)
            return
        name, low = min(counted, key=lambda item: item[1])
        if low >= need:
            self.data_lock_line = f"lock: rehearsed at rows={low} or more per migrated table ({name}; " \
                                  f"data_rehearsal_rows {need})"
            return
        why = f"{name}: rows={low} below data_rehearsal_rows {need}"
        self.data_lock_line = f"lock: not measured at production volume ({why})"
        result, evidence = self.risk.get("DATA", ("none", ""))
        self.risk["DATA"] = ("cannot tell", f"lock not measured at production volume ({why})" +
                             (f", migration {evidence}" if result == "found" and evidence else ""))
        self.render_risk()

    def data_rehearsal_rows(self):
        """`data_rehearsal_rows: <n>` of the main checkout's .aas/config (human-written, a whole number),
        default DATA_REHEARSAL_ROWS."""
        values = self.config_list("data_rehearsal_rows")
        if not values:
            return DATA_REHEARSAL_ROWS
        if len(values) != 1 or not re.fullmatch(r"[1-9]\d{0,11}", values[0]):
            raise BadInput(f".aas/config: data_rehearsal_rows must be one whole number of rows, not {', '.join(values)}")
        return int(values[0])

    def perf_compare(self, name, text):
        """A PERF log compares base and head numerically. It must give p95 and p99 (or, for a deterministic
        counter, count) for both base and head (PERF_PAIR or a labelled line); each is the median of its values. A
        head value more than perf_budget_pct above the base is BLOCKED unless the spec's AC-NFR-PERF accepts it
        (perf_accepted). Missing pairs are UNVERIFIED."""
        found = {"base": {}, "head": {}}
        bad = []                        # Values that do not parse, `<side> <metric>=<text>`
        for m in PERF_PAIR.finditer(text):
            value = perf_number(m.group(3))
            if value is None:
                bad.append(f"{m.group(1).lower()}_{m.group(2).lower()}={m.group(3)}")
            found[m.group(1).lower()].setdefault(m.group(2).lower(), []).append(
                None if value is None else value * PERF_UNIT_MS[(m.group(4) or "").lower() or None])
        for line in text.splitlines():
            labels = {l.lower() for l in PERF_LABEL.findall(PERF_PAIR.sub("", line))}
            if len(labels) != 1:
                continue
            side = labels.pop()
            for m in PERF_VALUE.finditer(PERF_PAIR.sub("", line)):
                value = perf_number(m.group(2))
                if value is None:
                    bad.append(f"{side} {m.group(1).lower()}={m.group(2)}")
                found[side].setdefault(m.group(1).lower(), []).append(
                    None if value is None else value * PERF_UNIT_MS[(m.group(3) or "").lower() or None])
        # production.md §2 PERF, capacity: on a request path, the queries and outbound calls of one request, base
        # and head (the reviewers judge an increase; the gate requires the numbers and shows them)
        request = [p for p in self.paths if is_production(p, self.production_paths) and not is_doc(p) and
                   os.path.splitext(p)[1].lower() in CODE_EXT and self.exists(p, (self.head,)) and
                   self.request_file(p)]
        if request:
            shown = []
            for key in ("queries_per_request", "calls_per_request"):
                pair = [re.findall(r"(?<![\w.])" + key + r"\s*=\s*(\d+(?:\.\d+)?)(?![\w.])", "\n".join(
                    l for l in text.splitlines() if {w.lower() for w in PERF_LABEL.findall(l)} == {side})) +
                    re.findall(r"(?i)\b" + side + r"[_ ]" + key + r"\s*=\s*(\d+(?:\.\d+)?)(?![\w.])", text)
                    for side in ("base", "head")]
                if not pair[0] or not pair[1]:
                    self.reason("UNVERIFIED", f"prod: {name} does not give {key}= for both base and head: the change "
                                              f"is on a request path ({request[0]}; production.md §2, PERF, "
                                              "capacity)", 10)
                else:
                    shown.append(f"{key} {pair[0][-1]} → {pair[1][-1]}")
            if shown:
                self.perf_capacity_lines.append(f"{name} " + ", ".join(shown))
        metrics = [k for k in ("p95", "p99") if found["base"].get(k) and found["head"].get(k)]
        if len(metrics) < 2:
            metrics = ["count"] if found["base"].get("count") and found["head"].get("count") else []
        if not metrics:
            self.reason("UNVERIFIED", f"prod: {name} does not give p95= and p99= (or count=) for both base and head "
                                      "(`base_p95=… head_p95=…`, or a line labelled base and one labelled head; "
                                      "production.md §2, PERF): the gate compares them", 10)
            return
        if bad:
            # A value that does not parse is never skipped: the comparison cannot be made
            self.reason("UNVERIFIED", f"prod: {name}: PERF value(s) that do not parse as a number "
                                      f"({', '.join(bad[:4])}{', …' if len(bad) > 4 else ''}): write plain numbers, "
                                      "or `,`/`_` thousands separators in groups of three (production.md §2, PERF)", 10)
            return
        budget = self.perf_budget()
        for metric in metrics:
            base = sorted(v for v in found["base"][metric] if v is not None)
            head = sorted(v for v in found["head"][metric] if v is not None)
            b, h = base[len(base) // 2], head[len(head) // 2]
            if metric != "count":
                # A timed percentile is a sample: at least PERF_SAMPLES per side, and each side's median absolute
                # deviation within perf_budget_pct of its median (one outlier does not move a median), else the noise
                # is as wide as the budget it is read at
                if min(len(base), len(head)) < PERF_SAMPLES:
                    self.reason("UNVERIFIED", f"prod: {name}: {metric} needs at least {PERF_SAMPLES} timed samples "
                                              f"per side (base {len(base)}, head {len(head)}; production.md §2, PERF)",
                                10)
                    continue
                noisy = []
                for side, v, med in (("base", base, b), ("head", head, h)):
                    mad = sorted(abs(x - med) for x in v)[len(v) // 2]
                    if med > 0 and mad / med * 100 > budget:
                        noisy.append(f"{side} {mad / med * 100:.0f}%")
                if noisy:
                    self.reason("UNVERIFIED", f"prod: {name}: {metric} samples vary {', '.join(noisy)} around the "
                                              f"median (median absolute deviation), more than perf_budget_pct "
                                              f"{budget:g}%: the noise hides a regression of that size; take more or "
                                              "steadier samples (production.md §2, PERF)", 10)
                    continue
            if h <= b * (1 + budget / 100.0) and not (b == 0 and h > 0):
                continue
            pct = "∞" if b == 0 else f"{(h / b - 1) * 100:.0f}"
            if self.perf_accepted(metric, b, h):
                self.perf_accepted_lines.append(f"{name} {metric} {pct}% above base, accepted by AC-NFR-PERF")
                continue
            unit = "" if metric == "count" else " ms"
            self.reason("BLOCKED", f"prod: {name}: head {metric} {h:g}{unit} is {pct}% above base {b:g}{unit} (more "
                                   f"than perf_budget_pct {budget:g}% worse) and the spec's AC-NFR-PERF does not "
                                   "accept it (production.md §2, PERF)", 10)

    def perf_budget(self):
        """`perf_budget_pct: <n>` of the main checkout's .aas/config (human-written; a whole or decimal
        number from 0 to 100), default PERF_BUDGET_PCT (10). The one PERF threshold: the gate blocks a head more than
        that many percent above the base, and the reviewers raise a P1 above it."""
        values = self.config_list("perf_budget_pct")
        if not values:
            return float(PERF_BUDGET_PCT)
        if len(values) != 1 or not re.fullmatch(r"\d{1,3}(?:\.\d+)?", values[0]) or float(values[0]) > 100:
            raise BadInput(f".aas/config: perf_budget_pct must be one number of percent from 0 to 100, not "
                           f"{', '.join(values)}")
        return float(values[0])

    def perf_accepted(self, metric, base, head):
        """True when the spec line's `AC-NFR-PERF:` target accepts the head value: an absolute bound on that
        percentile (`p95 under 200 ms`, `p99 <= 1 s`, a count `at most 12`) the head meets, or an allowed
        regression (`up to 30% slower`, `+30%`) the change stays within."""
        m = re.search(r"\bAC-NFR-PERF:\s*(.*?)(?:\|\s*(?:trace|derived)\b|\bAC-(?:NFR-)?\w+:|$)",
                      getattr(self, "spec_text", "") or "")
        if not m:
            return False
        target = m.group(1)
        bound = r"(?:under|below|less than|at most|no more than|within|<=|≤|<)\s*" + PERF_NUM + \
            r"\s*(ns|us|µs|ms|s)?(?![\w.])"
        key = metric if metric != "count" else r"(?:count|quer(?:y|ies)|calls?|rows?|allocations?)"
        for hit in re.finditer(r"(?i)\b" + key + r"\b[^|;,]*?" + bound, target):
            number = perf_number(hit.group(1))
            if number is None:
                continue
            limit = number * PERF_UNIT_MS[(hit.group(2) or "").lower() or None]
            if head <= limit if metric != "count" else head <= number:
                return True
        for hit in re.finditer(r"(?i)(?:up to|at most|within|no more than|\+)\s*([\d.]+)\s*%\s*(?:slower|worse|"
                               r"regression|increase|more|higher)?|([\d.]+)\s*%\s*(?:slower|worse|regression)",
                               target):
            try:
                allowed = float(hit.group(1) or hit.group(2))
            except ValueError:
                continue
            if base > 0 and (head / base - 1) * 100 <= allowed:
                return True
        return False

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

    def changed_lines_tool(self):
        """Where the base configures a changed-lines coverage tool, or None: a `coverage_cmd:` line of the
        main checkout's .aas/config (human-written), or diff-cover named in a CI file of the base."""
        if self.gate_cmd_lines("coverage_cmd"):
            return "a `coverage_cmd:` line of .aas/config"
        for path in git("ls-tree", "-r", "--name-only", self.base).splitlines():
            if CI_FILE.search(path) and re.search(r"(?i)(?<![\w-])diff[-_]cover(?![\w-])",
                                                  git("show", f"{self.base}:{path}", check=False)):
                return f"diff-cover in {path} on the base"
        return None

    def coverage(self):
        """The receipt's `coverage:` line (coverage_line). When the base configures a changed-lines tool
        (changed_lines_tool), a missing changed-lines figure is UNVERIFIED: the line must be `<n>% of changed lines —
        measured by diff-cover …` from a cmd-* run of this gate."""
        line = self.coverage_line()
        where = self.changed_lines_tool()
        if where and not re.match(r"coverage: [\d.]+% of changed lines — measured by ", line):
            self.reason("UNVERIFIED", f"coverage: the base configures a changed-lines coverage tool ({where}), and no "
                                      "changed-lines figure was measured in a cmd-* run of this gate: run it as a "
                                      "command of this gate and give its figure as --coverage '<n>% of changed lines' "
                                      "(gate.md step 10)", 10)
            line += f"; changed lines: UNVERIFIED — the base configures {where}"
        self.cov_line = line

    def coverage_line(self):
        """The --coverage percentage counts only when a coverage tool printed that number (at the precision
        declared) in the out.log of a cmd-* run of this gate. Only the lines figure of a whole-run total
        counts (COVERAGE_TOOLS; an xccov target row only when it is the log's one row), and what the receipt prints is
        what was measured: `coverage: <n>% of changed lines — measured by diff-cover in <run>/out.log` from a
        changed-lines report only; any other tool gives `coverage: <n>% of all lines (whole run) — measured by <tool>
        in <run>/out.log`, whatever the --coverage text says. Otherwise `coverage: not measured`, naming a declared
        text that no such line backs. Never a reason: coverage is information for the reviewers and has no floor."""
        text = self.args.coverage
        if not text:
            return "coverage: not measured"
        m = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
        if not m:
            return f"coverage: not measured — --coverage {text!r} gives no percentage"
        want = m.group(1)
        places = len(want.split(".")[1]) if "." in want else 0
        same = lambda value: value is not None and f"{float(value):.{places}f}" == f"{float(want):.{places}f}"  # noqa
        found = None
        for run in sorted(glob.glob(os.path.join(glob.escape(self.g), "cmd-*"))):
            log = os.path.join(run, "out.log")
            if not os.path.isfile(log):
                continue
            out = ANSI.sub("", read(log))
            hits = [(tool, scope, hit.groups()[-1]) for tool, pattern, scope in COVERAGE_TOOLS
                    for hit in pattern.finditer(out)]
            rows = XCCOV_ROW.findall(out)
            if len(rows) == 1:
                hits.append(("xccov", "whole", rows[0]))
            for tool, scope, value in hits:
                if same(value) and (found is None or scope == "changed" and found[1] != "changed"):
                    found = (tool, scope, os.path.basename(run), log)
        if not found:
            return f"coverage: not measured — --coverage {text!r} is not the lines figure of a whole-run total or " \
                   "a changed-lines report in a coverage tool's output of a cmd-* run of this gate (gate.md step 10)"
        tool, scope, run, log = found
        self.source(log)
        what = "of changed lines" if scope == "changed" else "of all lines (whole run)"
        note = "" if scope == "changed" or not re.search(r"(?i)\bchanged\b", text) else \
            "; changed lines not measured (no changed-lines report such as diff-cover)"
        return f"coverage: {want}% {what} — measured by {tool} in {run}/out.log{note}"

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
        lines.append(getattr(self, "approval_line", "plan approval: not checked"))
        lines.append(f"commands (text from {', '.join(a.source)} at {self.base[:12]}):" if a.source else
                     "commands (no --source given):")
        lines += self.cmd_lines + getattr(self, "retried", []) + getattr(self, "source_fixes", [])
        if self.scoped_line:
            lines.append(self.scoped_line)
        if getattr(self, "home_line", None):
            lines.append(self.home_line)
        lines += getattr(self, "ci_lines", [])
        lines += [
            "scope: every file in scope" if not self.outside else
            f"scope: {len(self.outside)} file(s) outside the scope ({', '.join(self.outside[:5])})",
            f"risk areas: {areas} — recomputed from the diff: {recomputed}",
        ]
        if self.triggers:
            lines.append("area triggers: " + " · ".join(f"{k.lower()} {v}" for k, v in self.triggers.items()))
        lines += [self.risk_line, self.signatures_line]
        lines += [self.static_line] + getattr(self, "sec_lines", []) + [self.scanner_line, self.sast_line,
                                                                        self.locked_line]
        if a.gate_file:
            lines.append(f"gate files (declared): {', '.join(a.gate_file)}")
        lines += [self.store_line] + ([self.store_pre_line] if getattr(self, "store_pre_line", None) else []) + \
            [self.dep_line] + ([self.new_deps_line] if getattr(self, "new_deps_line", None) else []) + \
            [self.area_line] + \
            ([self.stale_area_line] if getattr(self, "stale_area_line", None) else []) + \
            [self.perf_budget_line] + \
            ([self.perf_line] if self.perf_line else []) + \
            ([self.perf_accept_line] if getattr(self, "perf_accept_line", None) else []) + \
            ([self.perf_capacity_line] if getattr(self, "perf_capacity_line", None) else []) + \
            ([self.data_lock_line] if getattr(self, "data_lock_line", None) else []) + [
                  getattr(self, "cov_line", None) or self.coverage_line(),
                  self.proof_line] + ([self.ui_line] if self.ui_line else []) + [self.oracle_line,
                  getattr(self, "spec_line", "oracle spec: no ORACLE.json")] + \
            ([self.test_first_line] if getattr(self, "test_first_line", None) else []) + [
                  self.mutation_line] + ([self.file_kill_line] if getattr(self, "file_kill_line", None) else []) + [
                  f"evidence: {self.g}"]
        if only:
            lines.append(only)
        if getattr(self, "waiting", None):
            lines.append("waiting: " + " · ".join(self.waiting))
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
    parser.add_argument("--proof-not-needed")
    parser.add_argument("--visual-pair", action="append", default=[])
    parser.add_argument("--coverage")
    parser.add_argument("--junit", action="append", default=[])
    parser.add_argument("--trial-merge-of")
    parser.add_argument("--sec001-confirmed", action="append", default=[])
    parser.add_argument("--sec002-confirmed", action="append", default=[])
    parser.add_argument("--data002-set-aside", action="append", default=[])
    parser.add_argument("--guard001-set-aside", action="append", default=[])
    parser.add_argument("--ci-run", action="append", default=[])
    parser.add_argument("--runs")
    parser.add_argument("--runs-register")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 2
    if args.repo:
        args.ci_run = [os.path.abspath(c) if os.path.exists(c) else c for c in args.ci_run]
        for key in ("runs", "runs_register"):
            if getattr(args, key):
                setattr(args, key, os.path.abspath(getattr(args, key)))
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
        gate.verify_approved()
        gate.scope_check()
        gate.areas()
        gate.locked_check()
        gate.tier()
        gate.root_scope_check()
        gate.merge_risk()
        gate.signatures()
        gate.static()
        gate.scanners()
        gate.sast()
        gate.store()
        gate.commands()
        gate.home_check()
        gate.ci_runs()
        gate.register_check()
        gate.device_check()
        gate.proof()
        gate.oracle()
        gate.mutation()
        gate.file_kills()
        gate.flaky_singles()
        gate.area_evidence()
        gate.coverage()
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
                   "declared": declared, "merge_risk": {k: {"result": r, "evidence": e} for k, (r, e) in gate.risk.items()},
                   "needs_human": {"direct_exit": gate.direct, "handover": gate.handover},
                   "waiting": getattr(gate, "waiting", []),
                   "dep": getattr(gate, "dep", None), "new_deps": getattr(gate, "new_deps", []),
                   "written": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                  handle, indent=1)
        handle.write("\n")
    sys.stdout.write(receipt)
    return 0 if result == "CLEAR" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
