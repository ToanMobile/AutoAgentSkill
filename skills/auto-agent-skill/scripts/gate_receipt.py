#!/usr/bin/env python3
r"""Gate step 10: write the receipt from the files of the gate run and from git.

Usage:
  gate_receipt.py <G> --base SHA --journal FILE --plan FILE --mode scoped|full
                  [--ev DIR] [--source FILE@SHA] [--role DIR=ROLE]... [--tests DIR=N]...
                  [--gate-file PATH]... [--scope-add PATH]... [--no-run AREA=WHY]...
                  [--dep-advisories N] [--proof-not-needed WHY] [--visual-pair BEFORE=AFTER]...
                  [--coverage TEXT] [--trial-merge-of SHA] [--sec001-confirmed PATH:LINE=N<k>]...

Run it from the root of the checkout under gate, with the tree committed. <G>
is the gate directory `$EV/gate-<short head>`; --ev defaults to its parent.
It writes `<G>/receipt.txt`, `<G>/receipt.json` and `<G>/oracle.txt`, and
prints the receipt.

Computed, never declared:
  base, head, clean tree, and HEAD unchanged since <G> was named; hidden files
  (skip-worktree, assume-unchanged); the diff fingerprint (diff_fingerprint.py);
  the change set against the scope of the newest `spec:` journal line
  (`scope=<path>[,<path>…]`; `kind=`, `priority=P<n>` and the `AC-<n>:` ids
  are read from the same line);
  the risk areas: the plan's `risk_areas` plus the path triggers of
  production.md §1 (an area a path triggers that the plan does not declare
  active is `BLOCKED: plan: undeclared risk area`);
  the tier, by the rules of plan.md §3: L, XS, S or M (see TIER);
  static.txt and locked.txt, each checked against a fresh run of
  static_check.py and locked_files.py on the same diff; store.txt;
  the secret scanners: gitleaks and trufflehog when installed, whether or not
  the repo configures them, and every scanner the base configures;
  each command run directory <G>/cmd-<n>[-r<k>] (run_logged.py start): its
  command line, exit code, duration, environment and the count of tests the
  runner reports; the newest run of a command decides; in scoped mode the run
  directory <G>/dependants that computed the dependant set, unless the test
  command computes it itself (`--findRelatedTests`, `vitest related`,
  `nx affected`, `turbo … --filter=...[`, `pnpm --filter "...[`);
  every PNG in $EV/proof: size, dimensions, sha256, not one colour, not older
  than this gate; the devices of `adb -s` in proof.txt against the base's
  .adb-allowlist and .adb-denylist;
  ORACLE.json against `check_plan.py oracle-spec` (a refusal is `oracle spec
  refused — <its message>`); the oracle run directory
  <G>/oracle[-r<k>] (its exit code and result lines become <G>/oracle.txt);
  the `guard_pinned:` blobs against HEAD; the characterization runs <G>/char-<n>;
  the mutation runs <G>/mutation-AC-<n> (tier L or P0; only an exit from 1 to
  123 counts as caught);
  area evidence $EV/prod-<AREA>-<n>.log with the exit code that run_logged.py
  printed into it, or $EV/prod-<AREA>-unavailable.log;
  the result, its reasons, and the "only blocking reason" line.

Declared (printed with `(declared)`): --mode (a tier L task must be full),
--source, --role (lint, full-lint, build, test, format), --tests (only when
the runner prints no count), --gate-file (the same paths given to
locked_files.py; every repo script a command runs directly must be one),
--scope-add (a file a big decision added; a `decision:` line must name it),
--no-run (an active area whose run condition of production.md §2 does not
hold; never SEC, MONEY, DEP, INFRA), --dep-advisories (high or critical
advisories in packages the diff adds or upgrades; needed when the audit exits
non-zero), --proof-not-needed (refused when UI is active), --visual-pair (the
before and after capture of a visual-only change; $G/visual.txt holds one
`AC-<n>: <measurement> before <value> after <value>` line per AC), --coverage, and
--trial-merge-of (checked: HEAD is a merge of BASE and that commit), and
--sec001-confirmed (a SEC-001 hit of static.txt that a human confirmed as a
false positive: N<k> must be the journal's k-th `needs_human:` line, `confirm
SEC-001 false positive at <path>:<line>`, closed by an `unblocked: N<k> — …`
line; the receipt prints `SEC-001 confirmed by a human: <path>:<line> (N<k>)`
and that hit no longer blocks; a secret scanner's findings still do).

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
`BLOCKED` (back to station 1).

Exit codes: 0 receipt written, GATE CLEAR; 1 receipt written, GATE BLOCKED or
UNVERIFIED (the "only blocking reason" line says when it waits for someone
else); 2 bad input or git error, nothing written, and an earlier receipt.txt,
receipt.json and oracle.txt in <G> are removed.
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
    "DATA": ["*.sql"],
    "API": ["*.proto", "*.graphql", "*.gql", "*.avsc", "openapi*", "swagger*"],
    "PRIV": ["PrivacyInfo.xcprivacy"],
    "INFRA": ["*.tf", "*.tfvars", "*.hcl", "Dockerfile*", "*.dockerfile", "docker-compose*.y*ml", "compose.y*ml",
              "Chart.yaml", "kustomization.y*ml", "Pulumi*.y*ml", "serverless.y*ml", "cdk.json", "Procfile",
              "app.yaml", "fly.toml", "vercel.json", "netlify.toml"],
    "UI": ["*.css", "*.scss", "*.sass", "*.less", "*.styl", "*.vue", "*.svelte", "*.jsx", "*.tsx", "*.html",
           "*.storyboard", "*.xib", "*.xaml", "*.xcassets", "*.uss", "*.uxml"],
}
UI_DIRS = {"layout", "drawable", "components", "screens", "widgets", "ui"}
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
JOURNAL = re.compile(r"^(?:\S+\s+)?(spec|request|decision|guard_pinned|red_signal_amended|needs_human|unblocked):"
                     r"\s*(.*)$")
BY_ID = re.compile(r"^(N\d+(?:\s*,\s*N\d+)*)\s+[—–-]+\s+\S")      # unblocked: N<k>[, N<k>…] — <words>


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
        self.amended = [t.split("|")[0].strip() for p, t in journal if p == "red_signal_amended"]
        asked = []                      # needs_human lines in journal order: N<k> is asked[k-1]; [text, closed]
        for p, t in journal:
            if p == "needs_human":
                asked.append([t, False])
            elif p == "unblocked" and BY_ID.match(t):
                for k in re.findall(r"N(\d+)", BY_ID.match(t).group(1)):
                    if 1 <= int(k) <= len(asked):
                        asked[int(k) - 1][1] = True
        self.sec001_ok = {}
        for item in a.sec001_confirmed:
            m = re.fullmatch(r"(\S+:\d+)=N(\d+)", item)
            if not m:
                raise BadInput(f"--sec001-confirmed {item}: write <path>:<line>=N<k>")
            where, k = m.group(1), int(m.group(2))
            line = asked[k - 1] if 1 <= k <= len(asked) else None
            if not line or not line[1] or not re.fullmatch(
                    r"confirm SEC-001 false positive at " + re.escape(where) + r"\b.*", line[0], re.I):
                raise BadInput(f"--sec001-confirmed {item}: N{k} is not a closed `needs_human: confirm SEC-001 "
                               f"false positive at {where}` line")
            self.sec001_ok[where] = f"N{k}"
        self.plan = self.load_plan(a.plan)

    def load_plan(self, path):
        text = read(path)
        self.source(path)
        block = re.search(r"```json\s*\n(.*?)\n```", text, re.S)
        try:
            plan = json.loads(block.group(1) if block else text)
        except ValueError as err:
            raise BadInput(f"{path}: the plan's json block does not parse: {err}")
        if not isinstance(plan, dict):
            raise BadInput(f"{path}: the plan's json block is not an object")
        return plan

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
            raise BadInput("diff_fingerprint.py failed")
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
        return any(s in (".", "**") or path == s or path.startswith(s + "/") for s in allowed)

    def scope_check(self):
        for path in self.args.scope_add:
            if not any(path in d for d in self.decisions):
                raise BadInput(f"--scope-add {path}: no `decision:` line of the journal names it")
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
                              for p in parts[:-1]) and not lf.is_test(path)
                if area == "DEP" and (lf.matches(path, lf.MANIFEST) or is_lockfile(path)):
                    hit = True
                if hit:
                    found.setdefault(area, path)
        return found

    def areas(self):
        declared, na = self.declared_areas()
        self.triggers = self.path_areas()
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
        production_paths = set(self.plan.get("production_paths") or [])
        prod = [p for p in self.paths if is_production(p, production_paths)]
        docs = [p for p in self.paths if is_doc(p)]
        self.prod_files = prod
        if why_l:
            self.tier_value, self.tier_why = "L", why_l
            return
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
        if plan_tier in ("S", "XS") and self.tier_value != plan_tier:
            self.reason("BLOCKED", f"tier: the plan says {plan_tier}, the diff gives {self.tier_value} "
                                   "(back to station 1 for the challenge)", 2)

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
        fresh = subprocess.run([sys.executable, "-B", os.path.join(HERE, "static_check.py"), self.base, "HEAD"],
                               capture_output=True, text=True)
        saved = [l for l in text.splitlines() if l.strip() and not re.match(r"^exit \d+$", l)]
        if not code or code[-1] == "1" or fresh.returncode == 1:
            self.reason("UNVERIFIED", "static checks did not run", 3)
        elif saved != [l for l in fresh.stdout.splitlines() if l.strip()] or int(code[-1]) != fresh.returncode:
            self.reason("UNVERIFIED", "static checks: static.txt differs from static_check.py on this diff", 3)
        summary = re.search(r"^static checks: (\d+) critical · (\d+) warn · suppressions: (\d+)", text, re.M)
        if not summary:
            self.static_line = "static checks: no summary line"
            self.reason("UNVERIFIED", "static checks did not run", 3)
            return
        critical, warn, supp = (int(n) for n in summary.groups())
        hits = [w for r, w in re.findall(r"^(\S+) critical (\S+:\d+)", text, re.M) if r == "SEC-001"]
        stray = sorted(set(self.sec001_ok) - set(hits))
        if stray:
            raise BadInput(f"--sec001-confirmed names no SEC-001 finding of static.txt: {', '.join(stray)}")
        self.sec_lines = [f"SEC-001 confirmed by a human: {w} ({self.sec001_ok[w]})" for w in sorted(set(hits))
                          if w in self.sec001_ok]
        critical_left = critical - sum(1 for w in hits if w in self.sec001_ok)
        warns = [f"{m.group(1)} {m.group(2)}" for m in
                 re.finditer(r"^(\S+) warn (\S+:\d+)", text, re.M)]
        shown = f" ({', '.join(warns[:8])}{', …' if len(warns) > 8 else ''})" if warns else ""
        self.static_line = f"static checks: {critical} critical · {warn} warn{shown} · suppressions: {supp}"
        if critical_left:
            self.reason("BLOCKED", f"static checks: {critical_left} critical finding(s)", 3)

    def newest_run(self, name):
        """The newest run directory of <G>/<name>: name, name-r2, name-r3 … (None when there is none)."""
        runs = []
        for path in glob.glob(os.path.join(glob.escape(self.g), name + "*")):
            m = re.fullmatch(re.escape(name) + r"(?:-r(\d+))?", os.path.basename(path))
            if m and os.path.isdir(path):
                runs.append((int(m.group(1) or 1), path))
        return max(runs)[1] if runs else None

    def runs_named(self, prefix):
        """The newest run directory of every <prefix><n> in <G>."""
        names = {re.sub(r"-r\d+$", "", os.path.basename(p)) for p in glob.glob(os.path.join(glob.escape(self.g), prefix + "*"))
                 if os.path.isdir(p)}
        return [self.newest_run(n) for n in sorted(names)]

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
        parts, missing_tool = [], []
        for tool, (binary, finding_code, _) in SCANNERS.items():
            installed = shutil.which(binary) is not None
            required = installed and (tool != "detect-secrets" or tool in configured)
            run = self.newest_run(f"scan-{tool}")
            if run:
                code, _, _ = self.run_facts(run)
                self.env_check(f"secret scanner {tool}", run)
                if code == 0:
                    parts.append(f"{tool} exit 0")
                elif code == finding_code:
                    parts.append(f"{tool} exit {code} (findings)")
                    self.reason("BLOCKED", f"static checks: secret scanner: {tool} reported findings", 3)
                else:
                    parts.append(f"{tool} exit {code}")
                    self.reason("UNVERIFIED", f"secret scanner {tool} did not run (exit {code})", 3)
            elif required:
                parts.append(f"{tool} installed, not run")
                self.reason("UNVERIFIED", f"secret scanner {tool} is installed but was not run over BASE..HEAD", 3)
            elif tool in configured:
                missing_tool.append(tool)
        if missing_tool:
            parts.append(f"not run (tool missing: {', '.join(missing_tool)})")
            if {"SEC", "PRIV"} & set(self.active):
                self.reason("UNVERIFIED", "secret scanner configured but not installed", 3)
        self.scanner_line = "secret scanner: " + (" · ".join(parts) if parts else "not configured, none installed")

    # ---- step 4: locked files ----------------------------------------------------------------
    def locked_check(self):
        cmd = [sys.executable, "-B", os.path.join(HERE, "locked_files.py"), self.base, "HEAD", "--json"]
        for g in self.args.gate_file:
            cmd += ["--gate-file", g]
        fresh = subprocess.run(cmd, capture_output=True, text=True)
        if fresh.returncode not in (0, 3):
            raise BadInput(f"locked_files.py failed: {fresh.stderr.strip()}")
        self.locked = json.loads(fresh.stdout)["locked"]
        path = os.path.join(self.g, "locked.txt")
        if not os.path.isfile(path):
            self.reason("UNVERIFIED", "locked-file check did not run", 4)
        else:
            self.source(path)
            text = read(path)
            code = re.findall(r"^exit (\d+)\s*$", text, re.M)
            saved = sorted(l for l in text.splitlines() if re.match(r"^(human|hard|soft) ", l))
            want = sorted(f"{i['tier']} {i['status']} {i['path']} {i['blob']} — {i['reason']}" for i in self.locked)
            if not code or code[-1] not in ("0", "3"):
                self.reason("UNVERIFIED", "locked-file check did not run", 4)
            elif saved != want:
                self.reason("UNVERIFIED", "locked-file check: locked.txt differs from locked_files.py with the "
                                          "declared --gate-file paths", 4)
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
        tree = git("ls-tree", "-r", "--name-only", "HEAD").splitlines()
        mobile = any(os.path.basename(p) in ("AndroidManifest.xml", "Info.plist") or ".xcodeproj/" in p
                     for p in tree)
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
        found = []
        for line in text.splitlines():
            if SUMMARY_LINE.match(line):
                found.append(sum(int(n) for n in SUMMARY_COUNT.findall(line)))
        for pattern, how in COUNTS:
            hits = pattern.findall(text)
            if hits:
                found.append(len(hits) if how == "lines" else
                             sum(int(a) + int(b) for a, b in hits) if how == "sum_all" else int(hits[-1]))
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
        for name in passed:
            if CREDENTIAL_NAME.search(name) and not any(name in d for d in self.decisions):
                self.reason("BLOCKED", f"env: {label} was passed {name} without a `decision:` line", 7)
        return f"env clean, passed {','.join(passed) or 'none'}"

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
        declared_tests = {}
        for value in self.args.tests:
            name, _, n = value.partition("=")
            if not n.isdigit():
                raise BadInput(f"--tests {value}: give cmd-<n>=<count>")
            declared_tests[name] = int(n)
        names = sorted({re.sub(r"-r\d+$", "", os.path.basename(p)) for p in glob.glob(os.path.join(glob.escape(self.g), "cmd-*"))
                        if os.path.isdir(p)}, key=lambda s: int(re.sub(r"\D", "", s) or 0))
        for name in names:
            if name not in roles:
                raise BadInput(f"{name}: give its role with --role {name}=<{'|'.join(sorted(ROLES))}>")
        for name in roles:
            if name not in names:
                raise BadInput(f"--role {name}: no run directory {name} in {self.g}")
        self.cmd_lines = []
        tests_ran = []
        early = any(c == "BLOCKED" and s <= 5 for c, _, s in self.reasons)
        executables = set()
        for name in names:
            run = self.newest_run(name)
            label = f"command {roles[name]} ({os.path.basename(run)})"
            code, elapsed, cmd = self.run_facts(run)
            env = self.env_check(label, run)
            out = read(os.path.join(run, "out.log")) if os.path.isfile(os.path.join(run, "out.log")) else ""
            extra = ""
            if roles[name] == "test" and code == 0:
                n = self.count_tests(out)
                if n is None and name in declared_tests:
                    n, extra = declared_tests[name], f"   ({declared_tests[name]} tests, declared)"
                elif n is not None:
                    extra = f"   ({n} tests)"
                if n is None:
                    self.reason("UNVERIFIED", f"{label}: the count of tests run is not in its log (give --tests)", 7)
                elif n == 0:
                    self.reason("UNVERIFIED", f"{label} ran 0 tests", 7)
                else:
                    tests_ran.append((name, cmd))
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
                self.env_check("dependants command", dep)
                self.outcome("dependants command", code, 7)
                self.scoped_line = f"scoped tests: {tests_ran[0][1] or tests_ran[0][0]} · dependants from: " \
                                   f"{cmd or '(command line not recorded)'} exit {code}"
            elif self_computing:
                self.scoped_line = f"scoped tests: {self_computing[0]} · dependants from: the runner itself"
            else:
                self.reason("UNVERIFIED", "scoped mode: no record of how the dependant set was computed "
                                          f"({os.path.join(os.path.basename(self.g), 'dependants')} missing)", 7)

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

    def proof(self):
        images = sorted(glob.glob(os.path.join(glob.escape(self.ev), "proof", "*.png")))
        gate_start = os.path.getmtime(os.path.join(self.g, "static.txt")) if \
            os.path.isfile(os.path.join(self.g, "static.txt")) else os.path.getmtime(self.g)
        problems, shown = [], []
        for path in images:
            self.source(path)
            w, h, problem = self.png_check(path)
            if os.path.getmtime(path) < gate_start - 1:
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
            devices = sorted(set(re.findall(r"\badb\s+-s\s+(\S+)", text)))
            if re.search(r"\badb\b(?!\s+-s\b)\s+(?:exec-out|shell|install)", text):
                problems.append("an adb command without -s <serial> in proof.txt")
            allow = git("show", f"{self.base}:.adb-allowlist", check=False).split()
            deny = git("show", f"{self.base}:.adb-denylist", check=False).split()
            for serial in devices:
                if serial in deny:
                    problems.append(f"device {serial} is in .adb-denylist")
                elif not allow:
                    problems.append(f"device {serial}: the base has no .adb-allowlist (needs_human: name an allowed "
                                    "device)")
                elif serial not in allow:
                    problems.append(f"device {serial} is not in .adb-allowlist")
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
            code, _, _ = self.run_facts(run)
            self.env_check("oracle", run)
            text = read(os.path.join(run, "out.log")) if os.path.isfile(os.path.join(run, "out.log")) else ""
            out_lines = [l for l in text.splitlines() if not l.startswith("  … ")]
            out_lines.append(f"exit {code}")
            results = [l for l in text.splitlines() if re.match(r"^(oracle:|BLOCKED: oracle|UNVERIFIED: oracle|warning: oracle)", l)]
            proven = re.search(r"^oracle: red_green=proven \((\d+) test", text, re.M)
            if code == 0 and proven:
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
        for run in self.runs_named("char-"):
            code, _, cmd = self.run_facts(run)
            name = os.path.basename(run)
            self.env_check(f"characterization run {name}", run)
            log = os.path.join(run, "out.log")
            count = self.count_tests(read(log)) if os.path.isfile(log) else None
            out_lines.append(f"{name}: {cmd or '(command line not recorded)'} exit {code} tests {count}")
            if code != 0:
                tree = "HEAD" if re.sub(r"-r\d+$", "", name).endswith("-head") else "the base"
                self.reason("BLOCKED", f"oracle: characterization test is not green on {tree} ({name}, exit {code})", 8)
            elif not count:
                self.reason("UNVERIFIED", f"oracle: characterization run {name} reports no test run", 8)
        visual_txt = os.path.join(self.g, "visual.txt")
        if os.path.isfile(visual_txt):
            self.source(visual_txt)
            out_lines += read(visual_txt).splitlines()
        self.oracle_text = "\n".join(out_lines) + ("\n" if out_lines else "")     # written by main, after every check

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
        self.spec_line = (f"oracle spec: ORACLE.json sha256 {sha256_file(spec)} · unchanged_guards: "
                          f"{len(saved.get('unchanged_guards') or [])} · production_paths: "
                          f"{len(saved.get('production_paths') or [])} · red_signal_amended: "
                          f"{', '.join(self.amended) or 'none'}")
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

    def mutation(self):
        required = self.tier_value == "L" or self.priority == "P0"
        if not required:
            self.mutation_line = "mutation: not required"
            return
        if not self.proven:
            self.mutation_line = "mutation: not run — the oracle is not proven"
            return
        path = os.path.join(self.g, "mutation.txt")
        self.source(path)
        killed = 0
        for n in self.acs:
            run = self.newest_run(f"mutation-AC-{n}")
            if not run:
                self.reason("BLOCKED", f"oracle: mutation check missing for AC-{n}", 8)
                continue
            code, _, _ = self.run_facts(run)
            if code == 0:
                self.reason("BLOCKED", f"oracle: mutation survived — the test for AC-{n} still passes", 8)
            elif code is not None and 1 <= code <= 123:          # a test failure; 124 and above prove nothing
                killed += 1
            else:
                self.reason("UNVERIFIED", f"oracle: mutation run for AC-{n} inconclusive (exit {code})", 8)
        if not os.path.isfile(path):
            self.reason("BLOCKED", "oracle: mutation.txt (one line per AC: file:line and the mutation) is missing", 8)
        self.mutation_line = f"mutation: {killed} of {len(self.acs)} ACs killed"

    # ---- step 10: area evidence -------------------------------------------------------------------
    def area_evidence(self):
        no_run = {}
        for value in self.args.no_run:
            area, _, why = value.partition("=")
            if area not in AREAS or not why.strip():
                raise BadInput(f"--no-run {value}: give AREA=<why its run condition does not hold>")
            if area in ALWAYS_RUN:
                raise BadInput(f"--no-run {area}: production.md §2 always requires a run for {area}")
            no_run[area] = why.strip()
        parts, dep = [], "not applicable"
        for area in self.active:
            if area in NO_RUN:
                continue
            if area in no_run:
                parts.append(f"{area} no run: {no_run[area]} (declared)")
                continue
            logs = sorted(glob.glob(os.path.join(glob.escape(self.ev), f"prod-{area}-[0-9]*.log")))
            unavailable = os.path.join(self.ev, f"prod-{area}-unavailable.log")
            if logs:
                for log in logs:
                    self.source(log)
                    text = read(log)
                    codes = EXIT_LINE.findall(text)
                    code = int(codes[-1][1]) if codes else None
                    name = os.path.basename(log)
                    parts.append(f"{name} sha256 {sha256_file(log)} exit {code if code is not None else '?'}")
                    if code is None:
                        self.reason("UNVERIFIED", f"prod: {name} holds no `run_logged: … exit=` line (run it "
                                                  "through run_logged.py with its stderr in the log)", 10)
                        continue
                    env = ENV_LINE.search(text)
                    if not env or env.group(1) != "clean":
                        self.reason("UNVERIFIED", f"prod: {name} did not run with a clean environment", 10)
                    if area == "DEP":
                        dep = f"{name} exit {code}"
                        if code:
                            if self.args.dep_advisories is None:
                                self.reason("UNVERIFIED", f"dep: the audit exited {code}: give --dep-advisories", 10)
                            else:
                                dep += f" · {self.args.dep_advisories} high/critical in added or upgraded " \
                                       "packages (declared)"
                                if self.args.dep_advisories:
                                    self.reason("BLOCKED", f"dep: {self.args.dep_advisories} high/critical "
                                                           "advisory(ies)", 10)
                    elif code:
                        self.reason("BLOCKED", f"prod: evidence run failed for {area} ({name} exit {code})", 10)
            elif os.path.isfile(unavailable):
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
        lines.append(f"commands (text from {a.source or 'source not given'}{' (declared)' if a.source else ''}):")
        lines += self.cmd_lines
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
        lines += [self.store_line, self.dep_line, self.area_line,
                  f"coverage: {a.coverage} (declared)" if a.coverage else "coverage: not measured",
                  self.proof_line, self.oracle_line,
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
    parser.add_argument("--source")
    parser.add_argument("--role", action="append", default=[])
    parser.add_argument("--tests", action="append", default=[])
    parser.add_argument("--gate-file", action="append", default=[])
    parser.add_argument("--scope-add", action="append", default=[])
    parser.add_argument("--no-run", action="append", default=[])
    parser.add_argument("--dep-advisories", type=int)
    parser.add_argument("--proof-not-needed")
    parser.add_argument("--visual-pair", action="append", default=[])
    parser.add_argument("--coverage")
    parser.add_argument("--trial-merge-of")
    parser.add_argument("--sec001-confirmed", action="append", default=[])
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 2
    gate = Gate(args)
    try:
        gate.load()
        gate.git_facts()
        gate.scope_check()
        gate.areas()
        gate.locked_check()
        gate.tier()
        gate.static()
        gate.scanners()
        gate.store()
        gate.commands()
        gate.proof()
        gate.oracle()
        gate.mutation()
        gate.area_evidence()
        result, receipt = gate.build()
    except (BadInput, OSError) as err:
        print(f"gate_receipt: {err}", file=sys.stderr)
        # nothing written, and no earlier receipt left that would still match its receipt.json
        for name in ("receipt.txt", "receipt.json", "oracle.txt"):
            try:
                os.remove(os.path.join(args.gate_dir, name))
            except OSError:
                pass
        return 2
    with open(os.path.join(gate.g, "oracle.txt"), "w", encoding="utf-8") as handle:
        handle.write(gate.oracle_text)
    gate.source(os.path.join(gate.g, "oracle.txt"))
    path = os.path.join(gate.g, "receipt.txt")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(receipt)
    declared = {k: v for k, v in vars(args).items()
                if k not in ("gate_dir", "base", "journal", "plan", "ev") and v not in (None, [], "")}
    with open(os.path.join(gate.g, "receipt.json"), "w", encoding="utf-8") as handle:
        json.dump({"receipt_sha256": sha256_file(path), "sources": dict(sorted(gate.sources.items())),
                   "declared": declared, "written": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                  handle, indent=1)
        handle.write("\n")
    sys.stdout.write(receipt)
    return 0 if result == "CLEAR" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
