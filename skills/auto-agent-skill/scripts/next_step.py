#!/usr/bin/env python3
"""Say where a task stands and which steps come next. Reads; never writes, never decides a result.

Usage: next_step.py --root ROOT --slug SLUG [--skill DIR]

ROOT is the main checkout (it owns .aas/), SLUG the task, DIR the skill
whose scripts the printed commands name (default: this script's own skill
directory, so `next_step.py --root "$ROOT" --slug <slug>` is enough). It reads:
  - the journal $ROOT/.aas/tasks/<slug>.md: the state, request, spec,
    preflight, derived, plan_round, plan_approved, snapshot, red_seen, gate,
    review, call, CI, pr, handover, merge_verdict, needs_human, unblocked,
    session, steer, narrowed, audit_rework, split and tmp lines;
  - $ROOT/.aas/config (land, oracle_compile_red, ci_wait_minutes, providers,
    web_search_ok: no agent outside `providers` is seated, and Antigravity
    only with `web_search_ok: antigravity`) and the plan files
    <slug>.plan.draft.md and <slug>.plan.md;
  - the evidence directory $EV: preflight.json, plan-selfcheck-w*-r*.json,
    plan-check-*, plan-round-w*-r*.json, every gate directory gate-*/
    (receipt.txt: the one whose `head:` or `trial merge of:` is the worktree's
    HEAD), mech-score.json, review-merged.json, ci-checks.json,
    pr-view.json, pr-merged.json, done-check.json, merge-verdict-r<k>.json
    (and the answers merge-r<k>-<agent>[-retry].out: a round whose call
    failed is spent);
  - for an adopted PR (task pr-<n>), the newest
    $ROOT/.aas/tasks/land-*.evidence/pr-<n>.json (headRefName, headRefOid);
  - the root task's journal and its `split:` lines when this task is a
    subtask (`request: subtask of <root>`), read as budget.py reads them;
  - the register $RUNS (runs started and not collected);
  - the task worktree $ROOT/../<repo>-wt/<slug> (head, base sha, and the
    diff fingerprint through diff_fingerprint.py).

It prints one JSON object:
  {"state", "station", "tier", "land", "facts": {paths, head, base sha,
   fingerprint, PR number, head branch …}, "done": [what the files show],
   "next": [{"why", "cmd", "text"}, …], "waiting": [{"what", …}, …]}
`next` holds the next required steps of the current station, in order. A
`cmd` is the command of the reference text named in `text`, copied with its
shell variables ($SKILL, $ROOT, $WT, $EV, $G, $LOCK, $RUNS, $BASE, $W) and
placeholders (<slug>, <base>, <base sha>, <head sha>, <number>, <head
branch>, the fingerprint …) filled in where the files hold the value, so that
it runs as printed; a value the files do not hold stays as the text writes
it (`<…>`, or `$W` before the `tmp:` line of the call directory), and an
optional `[…]` part is printed only when it applies. A command that must run
in the task worktree starts with `cd "<worktree>" && `. A `cmd` that appends a
journal line has `text` null (the `call:` line of each call names the $EV
answer file, with `run=` the very --run-dir under the `tmp:` path, as
done_check.py binds it); so does a command the text gives only in words (the
push, the CI watch, the install, the red run, a prompt or answer copy), and a
step that is not one command (`cmd` null: writing code, a plan, a report).
The reviewers' diff is the receipt's base..head (a trial merge's commit when
the receipt is of one). Tier XS prints no evidence branch, bundle or retro.
A seat left empty at tier M or L gets a stand-in where reviewers.md allows
one, else one independent reviewer (`--one-independent`), else (an outage)
`needs_human: restore <agent>`. Kind refactor or config, and an adopted PR
not of kind behaviour, get $G/guard-tests.json and `mutate --auto --tests`
(gate.md step 8). The report's first line is done-check.json's
`report_first_line`. REQUEST and SPEC are built with `build_prompt.py
request-block` and `spec-block`; a review's PLAN is the plan file itself,
its PLAN_LISTS `check_review.py plan-lists`, its --read-budget review.md §4's
(12 plus 4 per changed file, at most 60, counted from the receipt's diff);
DECISIONS is `none` without a `decision:` line. The tier is the higher of
the receipt's (or the predicted one) and the plan's declared tier. Agents of
every author provider (done_check.py's author set) are never seated; the
config values are read lower-cased, and `not in providers` is the reason
given when both policy reasons apply. Both seats are started, then both
collected; the checkouts are removed (`--force`, head copies first, then
prune) only at station 8, before the tmp: paths (done_check.py re-runs
every seat's check from them), and before a checkout path is reused; a
merge verdict has its own checkout per round, $W/v<k>/base. done_check gets
--repo. From review round 2 the PRIOR_FINDINGS block and --prior,
--prior-findings and --prior-severity (from the audit_rework: lines).
Kind refactor or config starts no oracle (oracle-spec and `mutate --auto
--tests` only). The receipt command carries --gate-file, --runs-register
and, without the UI area, --proof-not-needed. Before `gh pr merge` it prints
the fetch and `rev-parse origin/<base>`; a base that moved (origin/<base> is
not the receipt's base) goes the trial-merge way, at station 6 too. Station
8 takes `MERGED` in pr-merged.json as the change being on the base and ends
with `session: end` and the lock release. A task with a handover: line on
this head, its session ended and its lock released, and its PR open, has
ended: nothing is printed but that. A dead run under a removed call
directory is not waited for (run_logged.py pending skips it too).
A newest `session: start` whose session is gone (the
lock stale or absent, or taken after that line) gets `session: end
(inferred)` and `exited: session — …` before the new start, unless it wrote
a stop (quota, restore, T3), which gets its `unblocked: … — resumed by` form.
Under `land: merge`, merge_blockers entries are read by their beginning
(handover.md closing step 5.2): only the verdict's → the next verdict step;
`BLOCK:` → rework; anything else → nothing is merged. A merge needs a
done-check.json of this head and diff. `waiting` lists runs to collect and
open needs_human lines. Every result comes from a script's output file
(selfcheck, plan round, receipt, merged review, done-check, merge verdict);
when a file is missing the step that writes it comes next. The station text
of SKILL.md and the reference files stays the rule: this is a map of it.

Used at session start, on resume, and after each step when unsure.

Exit codes: 0 printed; 2 bad arguments (no such root, a bad slug).
"""
import glob
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

AGENTS = ("claude", "grok", "agy")
OTHERS = {"claude": ("grok", "agy"), "grok": ("claude", "agy"), "agy": ("claude", "grok")}
PROVIDER = {"claude": "anthropic", "grok": "xai", "agy": "google"}
FILE_AGENT = {"claude": "claude", "grok": "grok", "agy": "antigravity"}
# SKILL.md, config: `providers` lists who may be called (default claude, grok); Antigravity, whose web search cannot
# be turned off, is called only with the line `web_search_ok: antigravity`, and is still listed when `providers` is set.
WEB_SEARCH = {"agy"}
PREFIXES = ("state", "request", "spec", "preflight", "derived", "plan_round", "plan_approved", "snapshot",
            "red_seen", "gate", "review", "call", "CI", "pr", "handover", "merge_verdict", "needs_human", "unblocked",
            "session", "steer", "narrowed", "tmp", "reviewer_down", "reviewer_up", "decision", "vote_self",
            "repro", "budget_exceeded", "exited", "audit_rework", "root_cause", "split")
LINE = re.compile(r"^(?:\S+\s+)?(" + "|".join(PREFIXES) + r"):\s*(.*)$")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
PASSING = ("Consensus PASS", "PASS after adjudication", "PASS (tier S, one reviewer)",
           "PASS (tier XS, one reviewer)", "PASS (one independent reviewer)")
VERDICT_BLOCKER = "no independent merge verdict on this head"
# handover.md closing step 5.2: the merge_blockers entries that ask only for the next verdict step, by their beginning
VERDICT_ENTRY = re.compile(r"no independent merge verdict on this head|merge verdict r[1-9]\d* (?:MALFORMED|does not count)")
VARS = ("SKILL", "ROOT", "WT", "EV", "G", "LOCK", "RUNS", "BASE", "W")
VAR = re.compile(r"\$(" + "|".join(VARS) + r")(?![A-Za-z0-9_])")
UNSAFE_IN_QUOTES = re.compile(r'["$`\\\n]')
SCANNERS = (("gitleaks", 'python3 "$SKILL/scripts/run_logged.py" start "$G/scan-gitleaks" --register "$RUNS" '
                         '--clean-env -- gitleaks detect --no-banner --redact --log-opts "$BASE..HEAD"'),
            ("trufflehog", 'python3 "$SKILL/scripts/run_logged.py" start "$G/scan-trufflehog" --register "$RUNS" '
                           '--clean-env -- trufflehog git "file://$PWD" --since-commit "$BASE" --fail --no-update'),
            ("detect-secrets-hook", 'python3 "$SKILL/scripts/run_logged.py" start "$G/scan-detect-secrets" '
                                    '--register "$RUNS" --clean-env -- sh -c \'detect-secrets-hook --baseline '
                                    '.secrets.baseline $(git diff --name-only --diff-filter=AM "$0" HEAD)\' "$BASE"'))
WAIT_SCAN = ('python3 "$SKILL/scripts/run_logged.py" wait "$G/scan-{name}" --max 540 --total 1800 --idle 1200 '
             '--touch "$LOCK"')


TIERS = ("XS", "S", "M", "L")


def higher(*tiers):
    """The highest of the tiers given (XS < S < M < L); unknown values aside; None when there is none."""
    known = [t for t in tiers if t in TIERS]
    return max(known, key=TIERS.index) if known else None


def q(value):
    return shlex.quote(str(value))


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return None


def load_json(path):
    text = read(path)
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def git(cwd, *args):
    try:
        done = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def sha256(path):
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def same_commit(a, b):
    a, b = str(a or "").lower(), str(b or "").lower()
    return bool(len(a) >= 7 and len(b) >= 7 and (a.startswith(b) or b.startswith(a)))


class Task:
    def __init__(self, root, slug, skill):
        self.root, self.slug, self.skill = root, slug, skill
        tasks = os.path.join(root, ".aas", "tasks")
        self.tasks = tasks
        self.journal_path = os.path.join(tasks, f"{slug}.md")
        self.plan = os.path.join(tasks, f"{slug}.plan.md")
        self.draft = os.path.join(tasks, f"{slug}.plan.draft.md")
        self.ev = os.path.join(tasks, f"{slug}.evidence")
        self.lock = os.path.join(tasks, f"{slug}.lock")
        self.runs = os.path.join(tasks, f"{slug}.runs")
        self.wt = os.path.normpath(os.path.join(root, "..", os.path.basename(os.path.normpath(root)) + "-wt", slug))
        text = read(self.journal_path)
        self.exists = text is not None
        self.lines = []
        for raw in (text or "").splitlines():
            found = LINE.match(raw.strip())
            if found:
                self.lines.append((found.group(1), found.group(2).strip()))
        self.config = {}
        for raw in (read(os.path.join(root, ".aas", "config")) or "").splitlines():
            key, sep, value = raw.partition(":")
            if sep and re.fullmatch(r"\s*[a-z_]+\s*", key):
                self.config.setdefault(key.strip(), value.strip())
        self.done, self.next, self.waiting = [], [], []
        self.state = self.spec = self.base = self.kind = self.author = self.head = self.short = None
        self.base_sha = self.fingerprint = self.g = self.receipt = self.w = None
        self.number, self.head_branch, self.pr_head, self.adopted = None, f"task/{slug}", None, None
        self.land = "merge" if self.config.get("land") == "merge" else "pr"

    # ---- the journal ----------------------------------------------------------------------------
    def all(self, prefix):
        return [(i, text) for i, (p, text) in enumerate(self.lines) if p == prefix]

    def newest(self, prefix):
        found = self.all(prefix)
        return found[-1] if found else (None, None)

    def after(self, index, *prefixes):
        return [(i, p, t) for i, (p, t) in enumerate(self.lines) if i > (index if index is not None else -1)
                and p in prefixes]

    def J(self, line):
        """The command that appends one journal line with the time in front."""
        return f"printf '%s %s\\n' \"$(date -u +%Y-%m-%dT%H:%MZ)\" {q(line)} >> {q(self.journal_path)}"

    def step(self, why, cmd=None, text=None):
        self.next.append({"why": why, "cmd": cmd, "text": text})

    # ---- filling the text's commands ------------------------------------------------------------
    def values(self):
        return {"SKILL": self.skill, "ROOT": self.root, "WT": self.wt, "EV": self.ev, "G": self.g,
                "LOCK": self.lock, "RUNS": self.runs, "BASE": self.base_sha, "W": self.w}

    def placeholders(self):
        receipt = self.receipt or {}
        return {"<slug>": self.slug, "<base>": self.base, "<base sha>": self.base_sha, "<head sha>": self.head,
                "<your worktree>": self.wt, "<number>": self.number, "<head branch>": self.head_branch,
                "<base sha from the gate receipt>": receipt.get("base"), "<receipt base>": receipt.get("base"),
                "<PR head sha>": self.pr_head or self.head, "<PR head>": self.pr_head or self.head,
                "<receipt head>": receipt.get("head"), "<fingerprint>": self.bind_diff(),
                "<the 64-hex fingerprint>": self.bind_diff(), "<task branch>": self.head_branch}

    def fill(self, template, extra=None):
        """The template with every known $VAR and <placeholder> replaced: raw inside double quotes (when the value
        holds no quote, $, backtick, backslash or line break), shell-quoted outside quotes; unknown ones stay."""
        values = self.values()
        holders = dict(self.placeholders(), **(extra or {}))
        out, i, dq, sq = [], 0, False, False
        while i < len(template):
            c = template[i]
            if c == "'" and not dq:
                sq = not sq
            elif c == '"' and not sq:
                dq = not dq
            elif c == "$" and not sq:
                found = VAR.match(template, i)
                if found and values.get(found.group(1)) is not None:
                    value = str(values[found.group(1)])
                    if not dq:
                        out.append(q(value))
                        i = found.end()
                        continue
                    if not UNSAFE_IN_QUOTES.search(value):
                        out.append(value)
                        i = found.end()
                        continue
            elif c == "<":
                key = next((k for k in sorted(holders, key=len, reverse=True)
                            if holders[k] is not None and template.startswith(k, i)), None)
                end = i + len(key) - 1 if key else -1
                if not key:
                    whole = re.match(r"<[^<>\n]*>", template[i:])
                    if whole:
                        out.append(whole.group(0))
                        i += len(whole.group(0))
                        continue
                if key:
                    value = str(holders[key])
                    if dq and not UNSAFE_IN_QUOTES.search(value):
                        out.append(value)
                        i = end + 1
                        continue
                    if sq and "'" not in value:
                        out.append(value)
                        i = end + 1
                        continue
                    if not dq and not sq:
                        out.append(q(value))
                        i = end + 1
                        continue
            out.append(c)
            i += 1
        return "".join(out)

    def cmd(self, why, template, text, extra=None, cd=False):
        """A step whose command is `template` of reference `text`; cd: run it in the task worktree (True) or in
        that directory (later lines of the same command run there too)."""
        body = "\n".join(self.fill(line, extra) for line in template.split("\n"))
        if cd:
            body = f'cd {q(self.wt if cd is True else cd)} && ' + body
        self.step(why, body, text)

    # ---- facts ----------------------------------------------------------------------------------
    def facts(self):
        for _, text in self.all("state"):
            found = re.search(r"(?:→|->)\s*([a-z_]+)", text)
            if found:
                self.state = found.group(1)
        _, self.spec = self.newest("spec")
        self.pairs = dict(re.findall(r"(?<!\S)([a-z_]+)=(\S+)", self.spec or ""))
        self.base = self.pairs.get("base")
        self.kind = self.pairs.get("kind")
        starts = [t.split()[1] for _, t in self.all("session") if t.split()[:1] == ["start"] and len(t.split()) > 1]
        self.author = self.pairs.get("author") or (starts[-1] if starts else None)
        if self.author == "antigravity":
            self.author = "agy"
        if any(re.search(r"\bland=merge\b", t) for _, t in self.all("steer")):
            self.land = "merge"
        self.session_open = bool(self.all("session")) and self.all("session")[-1][1].startswith("start")
        # The call directory $W: the newest `tmp:` line naming an aas-<slug>.* directory.
        for _, text in self.all("tmp"):
            path = (text.split() or [""])[0]
            if re.search(r"/aas-" + re.escape(self.slug) + r"\.[^/]+$", path.rstrip("/")):
                self.w = path.rstrip("/")
        # The PR: `pr: #<n> <url>`, or an adopted PR's own number and land-*.evidence/pr-<n>.json.
        _, pr = self.newest("pr")
        found = re.match(r"#(\d+)", pr or "")
        adopted = re.fullmatch(r"pr-(\d+)", self.slug)
        if found:
            self.number = found.group(1)
        if adopted:
            self.number = self.number or adopted.group(1)
            files = sorted(glob.glob(os.path.join(glob.escape(self.tasks), "land-*.evidence",
                                                  f"pr-{adopted.group(1)}.json")))
            self.adopted = load_json(files[-1]) if files else {}
            if isinstance(self.adopted, dict) and self.adopted.get("headRefName"):
                self.head_branch = str(self.adopted["headRefName"])
            else:
                self.head_branch = None
        # The worktree, head, base sha and fingerprint.
        self.head = git(self.wt, "rev-parse", "HEAD") if os.path.isdir(self.wt) else None
        self.short = git(self.wt, "rev-parse", "--short", "HEAD") if self.head else None
        if self.head and self.base:
            self.base_sha = git(self.wt, "merge-base", f"origin/{self.base}", "HEAD") or \
                git(self.wt, "merge-base", self.base, "HEAD")
        if self.head and self.base_sha and self.base_sha != self.head:
            try:
                done = subprocess.run([sys.executable, "-B", os.path.join(self.skill, "scripts", "diff_fingerprint.py"),
                                       self.base_sha, self.head, "--repo", self.wt], capture_output=True, text=True,
                                      timeout=60)
                self.fingerprint = done.stdout.split()[0] if done.returncode == 0 and done.stdout.split() else None
            except (OSError, subprocess.TimeoutExpired):
                pass
        self.receipt = self.receipt_for_head()
        self.g = os.path.dirname(self.receipt["path"]) if self.receipt else \
            (os.path.join(self.ev, f"gate-{self.short}") if self.short else None)
        self.pr_head = (self.receipt or {}).get("trial_of") or (self.receipt or {}).get("head") or self.head
        self.plan_json = self.plan_contract(self.plan)
        self.merged = load_json(os.path.join(self.ev, "review-merged.json"))
        self.done_check = load_json(os.path.join(self.ev, "done-check.json"))
        self.tier = higher((self.receipt or {}).get("tier") or self.predicted_tier(),
                           str((self.plan_json or {}).get("tier") or "").strip().upper() or None)
        if self.adopted is not None and self.tier in ("XS", "S"):
            self.tier = "M"                     # an adopted PR is planned at tier M or higher (handover.md)

    def receipt_for_head(self):
        """The newest receipt of $EV/gate-*/ for this HEAD: its `head:` is HEAD, or its `trial merge of:` is (the
        gate of a trial merge onto a base that moved, gate.md "Before entering base")."""
        if not self.head:
            return None
        found = []
        for path in glob.glob(os.path.join(glob.escape(self.ev), "gate-*", "receipt.txt")):
            data = self.read_receipt(path)
            if data and (same_commit(data.get("head"), self.head) or same_commit(data.get("trial_of"), self.head)):
                found.append((os.path.getmtime(path), path, data))
        return max(found)[2] if found else None

    def bind_diff(self):
        """The fingerprint a review, a verdict and done_check bind to: the receipt's `diff:` (the trial merge's,
        when there is one), else the one computed from the worktree."""
        return (self.receipt or {}).get("diff") or self.fingerprint

    @staticmethod
    def read_receipt(path):
        text = read(path)
        if text is None:
            return None
        out = {"path": path, "text": text}
        found = re.search(r"(?m)^GATE (CLEAR|BLOCKED|UNVERIFIED)\b(?:.*?mode (\w+))?", text)
        out["result"], out["mode"] = (found.group(1), found.group(2)) if found else (None, None)
        for key, pattern in (("base", r"(?m)^base:\s*([0-9a-f]{7,64})"), ("head", r"head:\s*([0-9a-f]{7,64})"),
                             ("trial_of", r"(?m)^trial merge of:\s*([0-9a-f]{7,64})"),
                             ("diff", r"(?m)^diff:\s*([0-9a-f]{64})"), ("tier", r"tier:\s*(XS|S|M|L)\b")):
            found = re.search(pattern, text)
            out[key] = found.group(1) if found else None
        out["waiting_only"] = bool(re.search(r"\b(lock and area evidence|area evidence|lock) (?:is|are) the only "
                                             r"blocking reasons?\b", text))
        return out

    @staticmethod
    def plan_contract(path):
        text = read(path)
        if text is None:
            return None
        for block in re.finditer(r"^```json[ \t]*\r?\n(.*?)^```[ \t]*$", text, re.M | re.S):
            try:
                data = json.loads(block.group(1))
            except ValueError:
                continue
            if isinstance(data, dict):
                return data
        return None

    def predicted_tier(self):
        files = sorted(glob.glob(os.path.join(glob.escape(self.ev), "plan-selfcheck-w*-r*.json")),
                       key=lambda p: [int(n) for n in re.findall(r"\d+", os.path.basename(p))])
        data = load_json(files[-1]) if files else None
        predicted = (str((data or {}).get("tier") or "").split() or [None])[0]
        return higher(predicted, str((data or {}).get("declared_tier") or "").strip().upper() or None)

    def budget(self):
        """The root task and its subtasks, read as budget.py reads them: a journal whose first `request:` line is
        `request: subtask of <root>` spends <root>'s budget; the root's `split: <sub slug>` lines name the subtask
        journals beside it (one not written yet is not counted)."""
        try:
            import budget
            split_re, sub_re = budget.SPLIT, budget.SUBTASK_OF
        except Exception:
            split_re = re.compile(r"^split:\s*([a-z0-9][a-z0-9-]{0,39})(?=\s|$)")
            sub_re = re.compile(r"^request:\s*subtask of\s+([a-z0-9][a-z0-9-]{0,39})(?=\s|$)")
        requests = self.all("request")
        parent = sub_re.match("request: " + requests[0][1]) if requests else None
        root = parent.group(1) if parent else self.slug
        journal = os.path.join(self.tasks, f"{root}.md")
        if root == self.slug:
            splits = [t for _, t in self.all("split")]
        else:
            splits = []
            for raw in (read(journal) or "").splitlines():
                found = LINE.match(raw.strip())
                if found and found.group(1) == "split":
                    splits.append(found.group(2).strip())
        subs = []
        for text in splits:
            found = split_re.match("split: " + text)
            if found and found.group(1) not in subs:
                subs.append(found.group(1))
        written = [sub for sub in subs if os.path.isfile(os.path.join(self.tasks, f"{sub}.md"))]
        return {"root": root, "root_journal": journal, "subtasks": subs, "subtask_journals": len(written)}

    def others(self):
        """The agents, in the table's order, whose provider is none of the author's: done_check.py's author set
        (`author=`, every `session: start <agent>`, preflight.json's author), else the spec's author alone."""
        authors = self.author_providers()
        if authors is None:
            if self.author not in OTHERS:
                return []
            authors = {PROVIDER[self.author]}
        return [a for a in AGENTS if PROVIDER[a] not in authors]

    def callable_agents(self):
        """The agents of others() without those preflight shows not callable or a reviewer_down: line (with no later
        reviewer_up:) names."""
        return [a for a in self.others() if self.agent_up(a)]

    def config_names(self, key):
        """The comma-separated values of a .aas/config key, lower-cased (as preflight.py reads them), or None."""
        value = self.config.get(key)
        return None if value is None else [v.strip().lower() for v in value.split(",") if v.strip()]

    def excluded(self, agent):
        """The policy reason that keeps agent out (SKILL.md, "Source leaves the machine"), or None. When both apply,
        `not in providers` is the one given (preflight.py prints that line; check_plan.py and done_check.py test
        `providers` first)."""
        name = FILE_AGENT[agent]
        listed = self.config_names("providers")
        if listed is not None and name not in listed:
            return "not in providers"
        if agent in WEB_SEARCH and name not in (self.config_names("web_search_ok") or []):
            return "web search not accepted (config)"
        return None

    def policy_reason(self, agent):
        """Why policy leaves agent's seat empty (reviewers.md, "Who may be called"), or None (callable, or an outage)."""
        entry = self.preflight_entry(agent)
        return self.excluded(agent) or self.preflight_excluded(agent) or (
            "not in providers" if entry.get("reason") == "not in providers" else None) or (
            "file access not confined (preflight)" if entry.get("callable") is True and entry.get("confined") != "yes"
            else None)

    def preflight_excluded(self, agent):
        """The reason preflight.json's `excluded` gives for agent (`not in providers`, `web search not accepted
        (config)`), or None."""
        found = (load_json(os.path.join(self.ev, "preflight.json")) or {}).get("excluded") or {}
        why = found.get(FILE_AGENT[agent]) or found.get(agent) if isinstance(found, dict) else None
        return str(why) if why else None

    def preflight_entry(self, agent):
        providers = (load_json(os.path.join(self.ev, "preflight.json")) or {}).get("providers") or {}
        entry = providers.get(agent) or providers.get(FILE_AGENT[agent])
        return entry if isinstance(entry, dict) else {}

    def standin_ok(self):
        """reviewers.md, The stand-in: tier M (not L, XS, S), not P0, no `standin: deny`, your own CLI confined, no
        human-only lock waiting on the receipt."""
        entry = self.preflight_entry(self.author) if self.author in FILE_AGENT else {}
        return (self.tier == "M" and self.pairs.get("priority") != "P0"
                and str(self.config.get("standin") or "").strip().lower() != "deny"
                and entry.get("callable") is True and entry.get("confined") == "yes" and not self.excluded(self.author)
                and not re.search(r"human-only tier[^\n·]*awaiting human approval", (self.receipt or {}).get("text", "")))

    def agent_up(self, agent):
        if self.excluded(agent) or self.preflight_excluded(agent):
            return False
        pre = load_json(os.path.join(self.ev, "preflight.json")) or {}
        providers = pre.get("providers") or {}
        entry = providers.get(agent) or providers.get(FILE_AGENT[agent]) or {}
        if providers and (entry.get("callable") is not True or entry.get("confined") != "yes"):
            return False
        down = [i for i, t in self.all("reviewer_down") if t.split()[:1] in ([agent], [FILE_AGENT[agent]])]
        up = [i for i, t in self.all("reviewer_up") if t.split()[:1] in ([agent], [FILE_AGENT[agent]])]
        return not (down and (not up or up[-1] < down[-1]))

    def author_providers(self):
        """done_check.py's author set (`author=`, every `session: start <agent>`, preflight.json's author), as
        providers; None when the author cannot be told."""
        try:
            import done_check
            specs = [t for _, t in self.all("spec")]
            providers, why = done_check.authors(self.lines, specs, self.ev)
        except Exception:
            return None
        return None if why or not providers else providers

    # ---- pending runs and human work ---------------------------------------------------------------
    def pending(self):
        try:
            import run_logged
        except ImportError:
            return
        latest = {}
        for raw in (read(self.runs) or "").splitlines():
            parts = raw.split(" ")
            if len(parts) >= 3 and parts[-1].isdigit():
                latest[" ".join(parts[1:-1])] = int(parts[-1])
        for work, pid in latest.items():
            if run_logged.read_code(os.path.join(work, "exit")) is not None:
                continue
            recorded = run_logged.read_code(os.path.join(work, "pid"))
            if recorded is not None and recorded != pid:
                continue
            if getattr(run_logged, "removed_call_dir", lambda w, p: False)(work, pid):
                continue                        # its $W was removed at station 8 (run_logged.py pending skips it too)
            self.waiting.append({"what": "run", "dir": work, "pid": pid, "alive": run_logged.alive(pid),
                                 "cmd": self.fill('python3 "$SKILL/scripts/run_logged.py" wait "<dir>" --max 540 '
                                                  '--touch "$LOCK"', {"<dir>": work})})

    def open_needs_human(self):
        try:
            import done_check
            lines, _, _ = done_check.needs_human_lines(self.lines)
        except Exception:                       # the numbering is done_check.py's; without it, list none
            return []
        return [line for line in lines if line["closed_by"] is None]

    # ---- the stations -----------------------------------------------------------------------------
    def run(self):
        if not self.exists:
            self.station, self.state, self.tier = 0, "new", None
            self.station0_new()
            return
        self.facts()
        self.pending()
        for line in self.open_needs_human():
            self.waiting.append({"what": "needs_human", "id": line["id"], "text": line["text"]})
        runs = any(w["what"] == "run" for w in self.waiting)
        if self.ended_at_pr() and not runs:
            self.station = 7
            self.done.append(f"handover on this head ({self.head[:7]}), session ended, lock released: the task ended "
                             "at its open PR")
            self.step("nothing to do: the task stopped at its open PR (handover.md, closing steps 4 and 6). Resume only "
                      "when something changed (the PR merged, CI finished, review feedback, the user's words): take "
                      "the lock, refresh pr-view.json and ci-checks.json (station 6), and run next_step.py again", None)
            return
        dead = self.session_open and self.state != "done" and self.dead_session()
        if (not self.session_open or dead) and self.state != "done":
            self.lock_steps(runs, dead)
        elif runs:
            self.pending_step()
        state = self.state or "new"
        if state == "done":
            self.station = 8
            self.done.append("state: done")
            return
        if state == "blocked":
            self.station = "blocked"
            self.blocked()
            return
        if state in ("new", "ready"):
            if not self.spec:
                self.station = 0
                self.station0()
            elif not self.approved():
                self.station = 1
                self.station1()
            else:
                self.station = 2
                self.done.append("plan approved")
                self.step("the plan is approved: go to station 2", self.J("state: ready → running — plan approved"))
                self.station2()
            return
        if state == "running":
            if not self.head:
                self.station = 2
                self.station2()
            else:
                self.station = 3
                self.station3()
            return
        if state == "gating":
            if self.gate_passed():
                self.station = 5
                self.station5()
            else:
                self.station = 4
                self.station4()
            return
        if state == "review":
            if self.merged_pr():
                self.station = 8
                self.station8()
            elif not self.gate_passed():
                self.station = 6
                self.head_moved()
            elif not os.path.isfile(os.path.join(self.ev, "pr-view.json")) or not self.newest("CI")[1]:
                self.station = 6
                self.station6()
            else:
                self.station = 7
                self.station7()
            return
        self.station = None
        self.step(f"unknown state `{state}` in the journal: read SKILL.md, States and the journal")

    def lock_steps(self, runs=False, dead=False):
        self.cmd("take the task lock (exit 3: another session holds it, stop; exit 4: a stale lock was replaced)",
                 'python3 -B "$SKILL/scripts/lock.py" acquire "$LOCK" --agent <agent>', "SKILL.md, Task lock")
        if runs:
            self.pending_step()
        stop = self.stop_kind()
        if dead and not stop:
            self.step("the last session died with no end line and no stop line (context, crash, closed terminal): end "
                      "it for it (SKILL.md, Resuming an unfinished task, step 1); no resume form follows",
                      self.J("session: end (inferred)"))
            self.step("and say why it ended, as far as you can see",
                      self.J("exited: session — <the reason you can see, or unknown>"))
        self.step("start the session", self.J("session: start <agent> <model>"))
        if stop:
            self.step(f"the last session stopped on {stop}: end that stop (SKILL.md, Resuming an unfinished task, step 1)",
                      self.J(f"unblocked: {stop} — resumed by <agent>"))

    def ended_at_pr(self):
        """A task that stopped at its open PR: state review, a handover: line for this head, the newest session line
        `end`, the lock released (absent), and the PR not merged. That is an ending, not a session to resume."""
        if self.state != "review" or not self.head or self.session_open or not self.all("session"):
            return False
        if not self.handover_for_head() or self.merged_pr():
            return False
        try:
            import lock
            record, unreadable = lock.read_lock(self.lock)
            return lock.judge(self.lock, record, unreadable, [])[0] == "absent"
        except Exception:
            return False

    def session_starts(self):
        """(index, timestamp) of each `session: start` line, the timestamp as the journal writes it (or None)."""
        out, k = [], -1
        for raw in (read(self.journal_path) or "").splitlines():
            found = LINE.match(raw.strip())
            if not found:
                continue
            k += 1
            if found.group(1) == "session" and found.group(2).strip().startswith("start"):
                stamp = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d)(?::\d\d)?Z\s", raw.strip())
                out.append((k, stamp.group(1) if stamp else None))
        return out

    def dead_session(self):
        """The newest session line is `start` and its session is gone: lock.py judges the lock stale or absent, or
        the lock was taken more than a minute after that line (a resuming session replaced it: acquire exit 4)."""
        try:
            import calendar
            import time
            import lock
            record, unreadable = lock.read_lock(self.lock)
            word = lock.judge(self.lock, record, unreadable, [])[0]
        except Exception:                       # cannot tell: never infer an end
            return False
        if word in ("stale", "absent"):
            return True
        starts = self.session_starts()
        stamp = starts[-1][1] if starts else None
        try:
            began = calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M"))
            taken = calendar.timegm(time.strptime(str((record or {}).get("started")), "%Y-%m-%dT%H:%M:%SZ"))
        except (TypeError, ValueError):
            return False
        return taken >= began + 60

    def stop_kind(self):
        """`quota`, `infra` or `t3` when the newest session wrote that stop's needs_human line and no `unblocked:`
        follows it (SKILL.md, Resuming an unfinished task, step 1); else None."""
        starts = [i for i, t in self.all("session") if t.startswith("start")]
        kind = None
        for i, text in self.all("needs_human"):
            if starts and i < starts[-1]:
                continue
            if "quota exhausted" in text:
                kind = (i, "quota")
            elif re.match(r"restore \S+", text):
                kind = (i, "infra")
            elif "T3 needs a fresh session" in text:
                kind = (i, "t3")
        if kind and not self.after(kind[0], "unblocked"):
            return kind[1]
        return None

    def pending_step(self):
        self.cmd("before any other git command, list the runs a session started and never collected; wait on each "
                 "(`waiting`), write `exited: <dir> <code|lost>` for each that had ended",
                 'python3 "$SKILL/scripts/run_logged.py" pending "$RUNS"', "SKILL.md, Resuming step 1")

    def station0_new(self):
        self.cmd("make the task folder and keep .aas/ out of git (SKILL.md, States and the journal)",
                 'mkdir -p "$ROOT/.aas/tasks"\n'
                 'EXC="$(git rev-parse --path-format=absolute --git-common-dir)/info/exclude"\n'
                 'grep -qxF \'.aas/\' "$EXC" 2>/dev/null || echo \'.aas/\' >> "$EXC"', "SKILL.md, States and the journal",
                 cd=self.root)
        self.lock_steps()
        self.step("write the request verbatim, before anything else", self.J("request: <the user's request, verbatim>"))
        self.step("take the task", self.J("state: new → ready — taken"))
        self.station0()

    def station0(self):
        if not self.newest("request")[1] and self.exists:
            self.step("write the request verbatim", self.J("request: <the user's request, verbatim>"))
        if os.path.isfile(os.path.join(self.ev, "preflight.json")):
            self.done.append("preflight.json")
        else:
            self.cmd("preflight: sandbox, agents, seats; then one `preflight:` journal line per agent",
                     'python3 "$SKILL/scripts/preflight.py" check --root "$ROOT" --author <your agent> '
                     '--out "$EV/preflight.json"', "reviewers.md, Preflight")
        for agent in AGENTS:
            reason = self.excluded(agent)
            if reason and not any(t.split()[:1] == [FILE_AGENT[agent]] and reason in t for _, t in self.all("reviewer_down")):
                self.step(f"{FILE_AGENT[agent]} is excluded by .aas/config: never called nor seated (SKILL.md, \"Source "
                          "leaves the machine\")", self.J(f"reviewer_down: {FILE_AGENT[agent]} — {reason}"))
        derived = {t.split()[0] for _, t in self.all("derived") if t.split()}
        for field in ("scope", "priority", "kind", "base"):
            if field not in derived:
                self.step(f"derive {field} (SKILL.md station 0)", self.J(f"derived: {field} = <value> — from "
                                                                          "\"<source sentence>\" | default"))
        if not os.path.isfile(os.path.join(self.ev, "memory-selected.txt")):
            self.cmd("read repo memory for the scope, one --scope per scope path; save the output",
                     'python3 "$SKILL/scripts/memory.py" select "$ROOT/.aas/memory.md" --scope <scope path> '
                     '> "$EV/memory-selected.txt"', "handover.md, Repo memory (Read)")
        self.step("a bug: save the failing command and its output as $EV/repro.txt (or `repro: not run — <reason>`); "
                  "a cited issue or document: $EV/request-ref-<id>.txt with its sha256 on the spec line", None)
        self.step("fix the spec (SKILL.md station 0, the format of the spec: line)",
                  self.J("spec: <the work> kind=<k> priority=P<n> scope=<path> base=<branch> author=<agent> "
                         "<config pairs> continuous_deploy=<yes|no> (<file>|none) AC-1: <text> | trace: \"<sentence>\" "
                         "not covered: \"<sentence>\" — <why> non-goals: <…>"))

    # ---- station 1 ----------------------------------------------------------------------------
    def approved(self):
        """check_plan.py verify-approved decides; without it, the newest plan_approved: must name the plan's sha."""
        if not os.path.isfile(self.plan):
            return False
        try:
            done = subprocess.run([sys.executable, "-B", os.path.join(self.skill, "scripts", "check_plan.py"),
                                   "verify-approved", "--journal", self.journal_path, "--plan", self.plan,
                                   "--ev", self.ev], capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            return False
        if done.returncode in (0, 1):
            return done.returncode == 0
        i, text = self.newest("plan_approved")
        return bool(text and f"sha256={sha256(self.plan)}" in text and not self.after(i, "spec", "narrowed"))

    def wave_round(self):
        """(wave, round, the newest plan_round text of that wave or None)."""
        rounds = []
        for i, text in self.all("plan_round"):
            found = re.search(r"wave=(\d+)\s+round=(\d+)", text)
            if found:
                rounds.append((i, int(found.group(1)), int(found.group(2)), text))
        if not rounds:
            return 1, 1, None
        i, wave, rnd, text = rounds[-1]
        if self.after(i, "spec", "narrowed"):
            return wave + 1, 1, None
        if "result=CONVERGED" in text:
            return wave, rnd, text
        return wave, rnd + 1, text

    def station1(self):
        wave, rnd, last = self.wave_round()
        if last and "result=CONVERGED" in last:
            self.done.append(f"plan round w{wave}-r{rnd} CONVERGED")
            self.approve(f"plan-round-w{wave}-r{rnd}.json CONVERGED")
            return
        if not os.path.isfile(self.draft):
            self.step("write the plan contract (plan.md §2) as the draft $ROOT/.aas/tasks/<slug>.plan.draft.md", None)
        selfcheck = os.path.join(self.ev, f"plan-selfcheck-w{wave}-r{rnd}.json")
        sc = load_json(selfcheck)
        fresh = sc and sc.get("contract_sha256") in self.contract_hashes(self.draft)
        if not fresh:
            self.cmd(f"self-check the draft, wave {wave} round {rnd}",
                     'python3 "$SKILL/scripts/check_plan.py" selfcheck "$ROOT/.aas/tasks/<slug>.plan.draft.md" '
                     '--journal "$ROOT/.aas/tasks/<slug>.md" > "$EV/plan-selfcheck-w<wave>-r<round>.json"',
                     "plan.md §4", {"<wave>": wave, "<round>": rnd})
            return
        failed = {f.get("item") for f in sc.get("failed_checks", []) if isinstance(f, dict)}
        if sc.get("result") != "PASS" and failed - {"not-covered"}:
            self.step(f"fix the draft for {', '.join(sorted(failed))}, then self-check it again", None)
            return
        self.done.append(f"selfcheck w{wave}-r{rnd} {sc.get('result')} tier {sc.get('tier')}")
        if sc.get("challengers_needed") == 0:
            if sc.get("result") == "PASS":
                self.approve(f"PASS selfcheck of tier {sc.get('tier')}")
            else:
                self.step("fix the draft: a plan of tier XS or S converges on a PASS self-check", None)
            return
        self.challenge(wave, rnd, self.callable_agents(), sc)

    def contract_hashes(self, path):
        text = read(path)
        if text is None:
            return set()
        try:
            import build_prompt
            return build_prompt.plan_contract_hashes(text)
        except Exception:
            return set()

    def call_dir(self):
        """reviewers.md, Preparing a call: $W, until a `tmp:` line records it."""
        if self.w:
            self.done.append(f"call directory {self.w}")
            return
        self.cmd("make the call directory $W; write its real path as `tmp: <path>` (later commands use it)",
                 'W=$(cd "$(mktemp -d "${TMPDIR:-/tmp}/aas-<slug>.XXXXXX")" && pwd -P)\n'
                 'mkdir -p "$W/a" "$W/b" "$W/io"\necho "$W"', "reviewers.md, Preparing a call")
        self.step("record it", self.J("tmp: <the path it printed>"))

    def checkout(self, seat, head):
        """The commands of one agent's checkout (reviewers.md, Preparing a call); head: also the head copy."""
        lines = ['{ echo .; python3 "$SKILL/scripts/locked_files.py" --print-checkout-excludes; } > '
                 '"$W/io/checkout-paths.txt"',
                 'git -C "$ROOT" worktree add --no-checkout --detach "$W/a/base" <base sha>',
                 'git -C "$W/a/base" checkout -q <base sha> --pathspec-from-file="$W/io/checkout-paths.txt"',
                 'mkdir -p "$W/a/base/.aas" && git -C "$W/a/base" ls-files > "$W/a/base/.aas/files.txt"']
        if head:
            lines += ['git -C "$ROOT" worktree add --no-checkout --detach "$W/a/base/.aas/head" <head sha>',
                      'git -C "$W/a/base/.aas/head" checkout -q <head sha> '
                      '--pathspec-from-file="$W/io/checkout-paths.txt"']
        body = "\n".join(lines).replace("$W/a/", f"$W/{seat}/")
        self.cleanup_checkouts(f"seat {seat}'s checkout path is taken by an earlier call: remove it first "
                               "(reviewers.md, After each call)", [seat])
        base = (self.receipt or {}).get("base") if head else (
            self.base_sha or (git(self.root, "rev-parse", f"origin/{self.base}") if self.base else None))
        self.cmd(f"the checkout of seat {seat}: a clean copy of the base" + (" with the head copy" if head else ""),
                 body, "reviewers.md, Preparing a call", {"<base sha>": base, "<head sha>": self.diff_head()})

    def review_budget(self):
        """review.md §4: 12 reads or searches plus 4 per changed file of the reviewers' diff (receipt base..head), at
        most 60; check_review.py refuses a prompt under it. None when the diff cannot be listed here."""
        base, head = (self.receipt or {}).get("base"), self.diff_head()
        names = None
        for cwd in (self.wt, self.root):
            if base and head and cwd and os.path.isdir(cwd):
                names = git(cwd, "diff", "--name-only", base, head)
                if names is not None:
                    break
        if names is None:
            return None
        return min(60, 12 + 4 * len([n for n in names.splitlines() if n.strip()]))

    def diff_head(self):
        """The new side of the diff the reviewers get: the receipt's head (a trial merge's commit, gate.md "Before
        entering base"), else HEAD."""
        return (self.receipt or {}).get("head") or self.head

    def start_wait(self, station, agent, seat, suffix=""):
        """reviewers.md step 5 for one call (a re-ask: suffix `-retry`, the same agent in a new run directory)."""
        self.run_calls(station, [(agent, seat, suffix)])

    def run_calls(self, station, calls):
        """reviewers.md step 5: start every call through preflight.py wrap, then collect them, the read-only listing
        of step 4 before the first start and after the last wait. calls: [(agent, seat, suffix)]."""
        if not calls:
            return
        names = " and ".join(FILE_AGENT[a] for a, _, _ in calls)
        self.cmd(f"write $W/io/ro_state.sh (reviewers.md step 4), then the read-only listing before the {names} "
                 "call" + ("s" if len(calls) > 1 else ""),
                 'sh "$W/io/ro_state.sh" > "$W/io/ro-before.txt" 2>&1', "reviewers.md, step 4")
        for agent, seat, suffix in calls:
            name = FILE_AGENT[agent]
            run = {"<station>-<agent A>": f"{station}-{name}{suffix}", "<station>": station, "<agent A>": name}
            self.cmd(f"start {name} from its checkout, confined by preflight.py wrap, with its command of `The call "
                     "commands` ($P: its prompt copy in the checkout)"
                     + ("; start every agent before collecting any" if len(calls) > 1 else ""),
                     'cd "$W/a/base" && python3 "$SKILL/scripts/run_logged.py" start "$W/io/<station>-<agent A>" '
                     '--err "$W/io/<station>-<agent A>.err" --register "$RUNS" -- python3 "$SKILL/scripts/preflight.py" '
                     'wrap --preflight "$EV/preflight.json" --agent <agent A> --dir "$W/a" -- '
                     '<the agent\'s command from the next section>'.replace("$W/a", f"$W/{seat}"),
                     "reviewers.md, step 5", run)
        for agent, seat, suffix in calls:
            name = FILE_AGENT[agent]
            run = {"<station>-<agent A>": f"{station}-{name}{suffix}", "<station>": station, "<agent A>": name}
            self.cmd(f"collect {name}: repeat while it exits 75"
                     + (" (alternate between the runs, one wait per tool call)" if len(calls) > 1 else ""),
                     'python3 "$SKILL/scripts/run_logged.py" wait "$W/io/<station>-<agent A>" --max 540 --total 900 '
                     '--idle 960 --touch "$LOCK"', "reviewers.md, step 5", run)
        self.cmd("the read-only listing after " + ("them" if len(calls) > 1 else "it")
                 + "; exit 0 and no output: nothing changed",
                 'sh "$W/io/ro_state.sh" > "$W/io/ro-after.txt" 2>&1\n'
                 'diff "$W/io/ro-before.txt" "$W/io/ro-after.txt"', "reviewers.md, After each call")

    def cleanup_checkouts(self, why, seats=None):
        """reviewers.md, After each call: `git worktree remove --force` for each head copy, then each checkout, then
        prune. Only the paths that exist are named; the text gives the command in words, so `text` is null."""
        if not self.w:
            return False
        if seats is None:                       # every seat: a, b and each verdict round's v<k>
            seats = sorted(n for n in os.listdir(self.w) if re.fullmatch(r"a|b|v[1-9]\d*", n)) \
                if os.path.isdir(self.w) else []
        bases = [os.path.join(self.w, seat, "base") for seat in seats]
        paths = [p for p in [os.path.join(b, ".aas", "head") for b in bases] + bases if os.path.isdir(p)]
        if not paths:
            return False
        self.step(why, "\n".join([f"git -C {q(self.root)} worktree remove --force {q(p)}" for p in paths]
                                 + [f"git -C {q(self.root)} worktree prune"]), None)
        return True

    def decisions_text(self):
        n = len(self.all("decision"))
        return (f"DECISIONS holds the {n} decision: line(s) (big ones with the votes, small ones question and option)"
                if n else "the task has no decision: line, so decisions.txt holds the one word `none`")

    def request_spec_blocks(self):
        """reviewers.md step 1: REQUEST and SPEC are built from the journal by build_prompt.py, never typed."""
        self.cmd("the REQUEST block, built from the journal (request:, steer:, unblocked: lines)",
                 'python3 "$SKILL/scripts/build_prompt.py" request-block --journal "$ROOT/.aas/tasks/<slug>.md" > '
                 '"$W/io/request.txt"', "reviewers.md step 1")
        self.cmd("the SPEC block: the newest spec: line",
                 'python3 "$SKILL/scripts/build_prompt.py" spec-block --journal "$ROOT/.aas/tasks/<slug>.md" > '
                 '"$W/io/spec.txt"', "reviewers.md step 1")

    def challenge(self, wave, rnd, agents, sc):
        tag = f"w{wave}-r{rnd}"
        merged = load_json(os.path.join(self.ev, f"plan-round-{tag}.json"))
        if merged:
            self.done.append(f"plan-round-{tag}.json {merged.get('result')}")
            if not os.path.isfile(os.path.join(self.ev, f"plan-draft-{tag}.md")):
                self.step("copy the draft the challengers saw (plan.md §7)",
                          self.fill('cp "$ROOT/.aas/tasks/<slug>.plan.draft.md" "$EV/plan-draft-w<wave>-r<round>.md"',
                                    {"<wave>": wave, "<round>": rnd}), None)
            line = merged.get("plan_round_line")
            if line and not any(t.strip() == str(line).replace("plan_round:", "").strip() for _, t in
                                self.all("plan_round")):
                self.step("write the round's plan_round line verbatim",
                          self.J(str(line) if str(line).startswith("plan_round:") else f"plan_round: {line}"))
            if merged.get("result") == "NEEDS_DECISION":
                self.step("a choice is needed: vote blind (SKILL.md, How to vote), write `decision:`, put it in the "
                          "plan, then run one more round", None)
            elif merged.get("result") == "NOT_CONVERGED":
                self.step(f"fix only what was raised (plan.md §7; next: {merged.get('next')}), then self-check for "
                          f"round {rnd + 1}", None)
            return
        if not agents:
            self.step("no challenger can be called: reviewers.md, When an agent cannot be called "
                      "(blocked, reason infra, when no seat is left)", None)
            return
        budget = sc.get("read_budget_round1") if rnd == 1 else None
        seats = list(zip(agents[:2], "ab"))
        ph = {"<wave>": wave, "<round>": rnd, "<round-1>": rnd - 1}
        todo = [(a, s) for a, s in seats if not os.path.isfile(
            os.path.join(self.ev, f"plan-check-{tag}-{FILE_AGENT[a]}.json"))]
        if todo:
            self.call_dir()
        calls = [(a, s) for a, s in todo if not os.path.isfile(os.path.join(self.ev, f"plan-{tag}-{FILE_AGENT[a]}.out"))]
        if calls:
            self.request_spec_blocks()
            self.step("write the blocks PLAN (the draft, failed_checks, open issues) and DECISIONS under $W/io/ "
                      "(reviewers.md step 1, the block table): " + self.decisions_text(), None)
        for agent, seat in calls:
            name = FILE_AGENT[agent]
            self.checkout(seat, head=False)
            self.step(f"build {name}'s prompt and copy it to $W/{seat}/base/.aas/plan-{name}.prompt.md (reviewers.md "
                      f"step 1, 3; read budget {budget or 'read_budget_next_round of the round before'})",
                      self.fill(f'python3 "$SKILL/scripts/build_prompt.py" --station plan --agent {name} '
                                f'--read-budget {budget or "<n>"} --selfcheck "$EV/plan-selfcheck-w<wave>-r<round>.json" '
                                f'--block REQUEST="$W/io/request.txt" --block SPEC="$W/io/spec.txt" '
                                f'--block DECISIONS="$W/io/decisions.txt" --block PLAN="$W/io/plan.txt" --spill-dir "$W/{seat}/base/.aas/blocks" --out '
                                f'"$W/io/plan-{name}.prompt.md" && cp "$W/io/plan-{name}.prompt.md" '
                                f'"$W/{seat}/base/.aas/plan-{name}.prompt.md"', ph), None)
        self.run_calls("plan", [(a, s, "") for a, s in calls])
        for agent, seat in todo:
            name = FILE_AGENT[agent]
            if (agent, seat) in calls:
                self.step(f"copy {name}'s answer untouched",
                          self.fill(f'cp "$W/io/plan-{name}/out.log" "$EV/plan-w<wave>-r<round>-{name}.out"', ph), None)
            self.cmd(f"check {name}'s answer" + (" (--previous: the round before)" if rnd > 1 else ""),
                     'python3 "$SKILL/scripts/check_plan.py" check "$ROOT/.aas/tasks/<slug>.plan.draft.md" --journal '
                     '"$ROOT/.aas/tasks/<slug>.md" --answer "$EV/plan-w<wave>-r<round>-<agent>.out" --run-dir '
                     '"<its run_logged.py run directory>"'
                     + (' --previous "$EV/plan-round-w<wave>-r<round-1>.json"' if rnd > 1 else "")
                     + ' > "$EV/plan-check-w<wave>-r<round>-<agent>.json"', "plan.md §5",
                     dict(ph, **{"<agent>": name, "<its run_logged.py run directory>":
                                 f"{self.w}/io/plan-{name}" if self.w else None}))
            self.call_line("challenge", name, "<CONVERGED|REVISE|NEEDS_DECISION|MALFORMED|TRANSPORT of the check>",
                           os.path.join(self.ev, f"plan-w{wave}-r{rnd}-{name}.out"), f"plan-{name}")
        names = [FILE_AGENT[a] for a, _ in seats]
        merge = ('python3 "$SKILL/scripts/check_plan.py" merge --selfcheck "$EV/plan-selfcheck-w<wave>-r<round>.json" '
                 '--a "$EV/plan-check-w<wave>-r<round>-<agent a>.json"')
        merge += (' --b "$EV/plan-check-w<wave>-r<round>-<agent b>.json"' if len(names) > 1 else ' --single "<reason>"')
        merge += (' --previous "$EV/plan-round-w<wave>-r<round-1>.json"' if rnd > 1 else "")
        merge += ' > "$EV/plan-round-w<wave>-r<round>.json"'
        self.cmd("merge the round" + ("" if len(names) > 1 else " with one challenger (--single: the empty seat's "
                                                                "reason)"), merge, "plan.md §6",
                 dict(ph, **{"<agent a>": names[0], "<agent b>": names[1] if len(names) > 1 else None,
                             "<reason>": self.empty_reason([a for a, _ in seats])}))
        self.step("copy the draft the challengers saw (plan.md §7: the next round's plan diff is diff -u of the two "
                  "newest copies)", self.fill('cp "$ROOT/.aas/tasks/<slug>.plan.draft.md" '
                                              '"$EV/plan-draft-w<wave>-r<round>.md"', ph), None)

    def empty_reason(self, seated):
        """The policy reason of the one empty seat (its reviewer_down: line's text, which check_plan merge --single
        looks up), or None when no seat or more than one is empty, or the seat is empty by an outage."""
        empty = [a for a in self.others() if a not in seated]
        return self.policy_reason(empty[0]) if len(empty) == 1 else None

    def approve(self, why):
        self.step(f"save the converged contract as the plan ({why}); plan.md §8",
                  f"cp {q(self.draft)} {q(self.plan)}", None)
        self.step("write plan_approved with the plan's sha256",
                  f"printf '%s plan_approved: <summary> sha256=%s\\n' \"$(date -u +%Y-%m-%dT%H:%MZ)\" "
                  f"\"$(shasum -a 256 {q(self.plan)} | cut -d' ' -f1)\" >> {q(self.journal_path)}")
        self.cmd("check the approval (exit 0: approved)",
                 'python3 "$SKILL/scripts/check_plan.py" verify-approved --journal "$ROOT/.aas/tasks/<slug>.md" --plan '
                 '"$ROOT/.aas/tasks/<slug>.plan.md"', "plan.md §8")

    # ---- stations 2 and 3 ---------------------------------------------------------------------
    def station2(self):
        if self.adopted is not None:
            if not self.head_branch:
                self.step("save the PR as pr-<n>.json in the queue's evidence directory (handover.md, Landing open "
                          "PRs): its headRefName is the branch to work on", None)
                return
            self.cmd("an adopted PR works on its own head branch (SKILL.md station 2)",
                     'git -C "$ROOT" fetch origin && git -C "$ROOT" worktree add "$WT" -b <head branch> '
                     'origin/<head branch>', "SKILL.md station 2")
            self.cmd("copy the git-ignored local files (exit 2: needs_human; exit 3: worktree_files: lines)",
                     'python3 -B "$SKILL/scripts/worktree_files.py" copy "$ROOT" "$WT"', "SKILL.md station 2")
        elif git(self.root, "rev-parse", "--verify", "-q", f"refs/heads/task/{self.slug}"):
            self.cmd("the worktree is gone but its branch exists: add it back (no -b), then copy the local files "
                     "and install again", 'git worktree add "$WT" task/<slug>', "SKILL.md, Resuming step 4", cd=self.root)
            self.cmd("copy the git-ignored local files (exit 2: needs_human; exit 3: worktree_files: lines)",
                     'python3 -B "$SKILL/scripts/worktree_files.py" copy "$ROOT" "$WT"', "SKILL.md station 2")
        else:
            self.cmd("make the worktree and branch; copy the git-ignored local files (exit 2: needs_human; exit 3: "
                     "worktree_files: lines)",
                     'git fetch origin\ngit worktree add "$WT" -b task/<slug> origin/<base>\n'
                     'python3 -B "$SKILL/scripts/worktree_files.py" copy "$ROOT" "$WT"', "SKILL.md station 2",
                     cd=self.root)
        self.step("install the dependencies in the worktree: the stack's frozen command that runs no package scripts, "
                  "through run_logged.py run --clean-env (SKILL.md station 2; the form of gate.md step 8)",
                  self.fill('(cd "$WT" && python3 "$SKILL/scripts/run_logged.py" run --timeout 1800 --clean-env --touch '
                            '"$LOCK" -- <the frozen install of SKILL.md station 2>)'), None)

    def guard_tests(self):
        """The plan's guard and existing_unchanged entries (not visual) with a name and a cmd, as {name, cmd}, each
        name once (gate.md step 8, $G/guard-tests.json)."""
        try:
            import check_plan
            is_guard = check_plan.is_guard
        except Exception:
            def is_guard(t):
                return str(t.get("red_condition") or "").strip().lower().rstrip(".") == "no behaviour change"
        out, names = [], set()
        for t in (self.plan_json or {}).get("red_green_tests") or []:
            if not isinstance(t, dict) or t.get("visual") or not t.get("name") or not t.get("cmd"):
                continue
            guard = t.get("existing_unchanged") is True or is_guard(t)
            if guard and str(t["name"]) not in names:
                names.add(str(t["name"]))
                out.append({"name": str(t["name"]), "cmd": str(t["cmd"])})
        return out

    def red_tests(self):
        """The red→green entries of the approved plan, as check_plan.py counts them, each name once."""
        tests = [t for t in (self.plan_json or {}).get("red_green_tests") or [] if isinstance(t, dict) and t.get("name")]
        try:
            import check_plan
            tests = [t for t in tests if check_plan.is_red_green(t)]
        except Exception:
            tests = [t for t in tests if not t.get("existing_unchanged") and not t.get("visual")]
        out, names = [], set()
        for test in tests:
            if str(test["name"]) not in names:
                names.add(str(test["name"]))
                out.append(test)
        return out

    def station3(self):
        i, _ = self.newest("plan_approved")
        if not self.after(i, "snapshot"):
            self.step("write the snapshot before the writing pass", self.J(f"snapshot: {self.head}"))
        else:
            self.done.append("snapshot")
        if self.adopted is not None:
            # Its existing commits stand for station 3; the oracle proves the red tests red on the base.
            if not any(t.split()[:2] == ["adopted", self.head] for _, t in self.all("red_seen")):
                self.step("an adopted PR's commits stand for station 3 (handover.md, Landing open PRs); after a new "
                          "commit write the line again with the new head", self.J(f"red_seen: adopted {self.head}"))
            else:
                self.done.append(f"red_seen adopted {self.head}")
        else:
            seen = {t.split()[0] for _, t in self.all("red_seen") if t.split()}
            for test in self.red_tests():
                name = str(test["name"])
                safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)
                if name in seen:
                    self.done.append(f"red_seen {name}")
                    continue
                self.step(f"write the red test {name}, run the plan entry's cmd exactly, at the commit red_seen: will "
                          f"name, and see it red for the planned reason ({test.get('red_signal')}); SKILL.md station 3",
                          f"cd {q(self.wt)} && python3 {q(os.path.join(self.skill, 'scripts', 'run_logged.py'))} run "
                          f"--clean-env --touch {q(self.lock)} -- {test.get('cmd') or '<cmd>'} > "
                          f"{q(os.path.join(self.ev, f'red-{safe}.log'))} 2>&1", None)
                self.step("record it before the first production commit",
                          self.J(f"red_seen: {name} <git rev-parse HEAD at that run> exit <n>"))
        self.step("make the smallest fix, see each red test green, commit explicit paths with `Task: "
                  f"{self.slug}`, write root_cause: for a bug", None)
        self.step("go to the gate", self.J("state: running → gating — <head sha> committed"))

    # ---- stations 4 and 5 ---------------------------------------------------------------------
    def gate_passed(self):
        r = self.receipt
        return bool(r and (r.get("result") == "CLEAR" or (r.get("result") == "BLOCKED" and r.get("waiting_only"))))

    def gate_mode(self):
        cfg_full = self.land == "merge" or self.tier == "L" or any(t.startswith("none") for _, t in self.all("CI"))
        return "full" if cfg_full else "scoped"

    def production_paths(self):
        return [str(p) for p in (self.plan_json or {}).get("production_paths") or [] if isinstance(p, str)]

    def station4(self):
        if self.receipt and self.receipt.get("result"):
            self.done.append(f"receipt {self.receipt['result']} on {self.short}")
            b = self.budget()
            self.cmd("the budget of the root task, its subtasks included, and the failure's digest; exit 1: the budget "
                     "is spent, 3: the same failure 3 times in a row",
                     'python3 -B "$SKILL/scripts/budget.py" "$ROOT/.aas/tasks/<slug>.md" --gate-dir "$G"',
                     "unblock.md, Budget of a root task", {"<slug>": b["root"]})
            self.step(f"the gate is {self.receipt['result']}: unblock.md (T1 classify), fix, commit, gate again",
                      None)
            return
        mode, prod = self.gate_mode(), self.production_paths()
        pp = "".join(f" --production-path {q(p)}" for p in prod)
        self.cmd("gate on a clean, committed tree: `git status --porcelain` must print nothing",
                 'cd "$WT"\nBASE=$(git -C "$WT" merge-base origin/<base> HEAD)\ngit status --porcelain\n'
                 'G="$EV/gate-$(git rev-parse --short HEAD)"\nmkdir -p "$G"', "gate.md, Before you start")
        self.cmd("step 1: the approved plan's self-check; it must PASS",
                 'python3 "$SKILL/scripts/check_plan.py" selfcheck "$ROOT/.aas/tasks/<slug>.plan.md" --journal '
                 '"$ROOT/.aas/tasks/<slug>.md"', "gate.md step 1")
        self.cmd("step 1: hidden files", "git ls-files -v | grep -E '^[a-zS] '", "gate.md step 1", cd=True)
        self.cmd("step 2: what the diff touches", 'git diff --name-status -M "$BASE" HEAD', "gate.md step 2", cd=True)
        self.cmd("step 3: static checks" + (" (--production-path from the plan)" if prod else ""),
                 'python3 "$SKILL/scripts/static_check.py" "$BASE" HEAD --repo "$WT"' + pp + ' > "$G/static.txt"; '
                 'echo "exit $?" >> "$G/static.txt"', "gate.md step 3", cd=True)
        import shutil
        for binary, start in SCANNERS:
            if shutil.which(binary):
                name = start.split('"$G/scan-')[1].split('"')[0]
                self.cmd(f"step 3: the secret scanner {name} (installed here)", start, "gate.md step 3", cd=True)
                self.cmd(f"collect {name}: repeat while it exits 75", WAIT_SCAN.format(name=name), "gate.md step 3")
        self.cmd("step 4: locked files; --gate-file for each script a gate command runs (Makefile, a CI script …)",
                 'python3 "$SKILL/scripts/locked_files.py" "$BASE" HEAD --repo "$WT" --gate-file <script 1> --gate-file '
                 '<script 2>' + pp + ' > "$G/locked.txt"; echo "exit $?" >> "$G/locked.txt"', "gate.md step 4", cd=True)
        store = ('{ echo \'$ store_check.py --repo . --scoped-base <base sha>\'; python3 "$SKILL/scripts/store_check.py" '
                 '--repo . --scoped-base "$BASE"; echo "exit $?"; } > "$G/store.txt" 2>&1')
        if mode == "full":
            store = store.replace(" --scoped-base <base sha>", "").replace(' --scoped-base "$BASE"', "")
        self.cmd(f"step 5: store rules ({mode} mode)", store, "gate.md step 5", cd=True)
        self.step("step 6: proof (UI captures and measures, ui.md) when the plan has the area UI; step 7: each command "
                  "of the base's sources, one run directory $G/cmd-<n> each (the commands below, per command)", None)
        # gate.md step 8, "Guards are shown to run": kind refactor or config, and an adopted PR not of kind behaviour.
        guard = self.kind in ("refactor", "config") or (self.adopted is not None and self.kind != "behaviour")
        if self.tier != "S":
            self.cmd("step 7: one command of the base (role and FILE:LINE of its source)",
                     'python3 "$SKILL/scripts/run_logged.py" start "$G/cmd-1" --register "$RUNS" --role <role> '
                     '--source <FILE:LINE> --clean-env -- <command…>', "gate.md step 7", cd=True)
            self.cmd("collect it: repeat while it exits 75",
                     'python3 "$SKILL/scripts/run_logged.py" wait  "$G/cmd-1" --max 540 --total 1800 --idle 1200 '
                     '--touch "$LOCK"', "gate.md step 7")
        if self.tier != "S" or guard:
            self.cmd("step 8: ORACLE.json from the approved plan (--setup: the frozen install of station 2)",
                     'python3 "$SKILL/scripts/check_plan.py" oracle-spec "$ROOT/.aas/tasks/<slug>.plan.md" --journal '
                     '"$ROOT/.aas/tasks/<slug>.md" --timeout 600 --setup "<setup command>" > "$G/ORACLE.json.tmp" && '
                     'mv "$G/ORACLE.json.tmp" "$G/ORACLE.json"', "gate.md step 8", cd=True)
        # gate.md step 8: for kind refactor or config the oracle is not started (oracle-spec and mutate --auto --tests
        # only; the receipt says `oracle: skipped (no behaviour change claimed)`).
        if self.tier != "S" and self.kind not in ("refactor", "config"):
            compile_red = "warn" if self.config.get("oracle_compile_red") == "warn" else "block"
            self.cmd("step 8: the oracle",
                     'python3 "$SKILL/scripts/run_logged.py" start "$G/oracle" --register "$RUNS" --clean-env -- '
                     'python3 "$SKILL/scripts/oracle.py" "$BASE" --spec "$G/ORACLE.json" --compile-red <block|warn>',
                     "gate.md step 8", {"<block|warn>": compile_red}, cd=True)
            self.cmd("collect it: repeat while it exits 75",
                     'python3 "$SKILL/scripts/run_logged.py" wait "$G/oracle" --max 540 --total 3600 --idle 900 '
                     '--touch "$LOCK"', "gate.md step 8")
        if guard:
            guards = self.guard_tests()
            self.step("step 8: $G/guard-tests.json, the plan's guard and existing_unchanged tests as {name, cmd} with "
                      "the plan's cmd (a pinned characterization guard: the command of its char-<n>-head run); gate.md "
                      "step 8, Guards are shown to run" + ("" if guards else " — the plan names none: add a guard "
                                                           "(a characterization test) to the plan first"),
                      f"printf '%s\\n' {q(json.dumps(guards))} > {q(os.path.join(self.g, 'guard-tests.json'))}"
                      if guards and self.g else None)
            self.cmd("step 8: the mechanical mutants with the guard tests: every changed production file with a mutant "
                     "needs a kill (kind refactor or config, adopted PR)",
                     'python3 "$SKILL/scripts/run_logged.py" start "$G/mutation-auto" --register "$RUNS" --clean-env -- '
                     'python3 "$SKILL/scripts/oracle.py" mutate --auto --base "$BASE" --spec "$G/ORACLE.json" --tests '
                     '"$G/guard-tests.json" --out "$EV/mutation-auto.json"', "gate.md step 8", cd=True)
            self.cmd("collect it: repeat while it exits 75",
                     'python3 "$SKILL/scripts/run_logged.py" wait "$G/mutation-auto" --max 540 --total 3600 '
                     '--idle 900 --touch "$LOCK"', "gate.md step 8")
        elif self.tier == "L" or (self.tier == "M" and self.kind == "behaviour"):
            self.cmd("step 8: the mechanical mutants, after red_green=proven (tier M behaviour, L)",
                     'python3 "$SKILL/scripts/run_logged.py" start "$G/mutation-auto" --register "$RUNS" '
                     '--clean-env -- python3 "$SKILL/scripts/oracle.py" mutate --auto --base "$BASE" --spec '
                     '"$G/ORACLE.json" --out "$EV/mutation-auto.json"', "gate.md step 8", cd=True)
            self.cmd("collect it: repeat while it exits 75",
                     'python3 "$SKILL/scripts/run_logged.py" wait "$G/mutation-auto" --max 540 --total 3600 '
                     '--idle 900 --touch "$LOCK"', "gate.md step 8")
        areas = {str(a).upper() for a in (self.plan_json or {}).get("risk_areas") or [] if isinstance(a, str)}
        proof = self.tier != "S" and "UI" not in areas
        self.cmd(f"step 10: the receipt ({mode} mode); one --gate-file <path> per script of step 4's list; --runs-register: every "
                 "run the register lists must still exist" + ("; --proof-not-needed \"<reason>\" when no image is "
                                                              "needed (no UI area), else capture the proof (step 6)"
                                                              if proof else ""),
                 'python3 "$SKILL/scripts/gate_receipt.py" "$G" --repo "$WT" --base "$BASE" --journal '
                 '"$ROOT/.aas/tasks/<slug>.md" --plan "$ROOT/.aas/tasks/<slug>.plan.md" --mode <scoped|full> --runs "$G" '
                 '--gate-file <path> --runs-register "$RUNS"' + (' --proof-not-needed "<reason>"' if proof else ""),
                 "gate.md step 10", {"<scoped|full>": mode}, cd=True)
        self.step("write the gate line", self.J(f"gate: <CLEAR|BLOCKED|UNVERIFIED> head={self.head} mode={mode} — "
                                                "<reason>"))

    def review_round(self):
        """(plan wave, review round): the first review is round 1, each rework after the approval adds one."""
        wave = 1
        for _, text in self.all("plan_round"):
            found = re.search(r"wave=(\d+)", text)
            if found:
                wave = int(found.group(1))
        i, _ = self.newest("plan_approved")
        return wave, 1 + len(self.after(i, "audit_rework"))

    def station5(self):
        self.done.append(f"gate {self.receipt['result']} on {self.short}")
        mech = load_json(os.path.join(self.ev, "mech-score.json"))
        if mech is None:
            self.cmd("the mechanical score", 'python3 "$SKILL/scripts/mech_score.py" --static "$G/static.txt" '
                     '--receipt "$G/receipt.txt" > "$EV/mech-score.json"; echo "exit $?"', "review.md §2")
        merged = self.merged
        if merged and same_commit(merged.get("head"), self.pr_head) and merged.get("diff") == self.bind_diff():
            self.done.append(f"review-merged.json {merged.get('result')}")
            result = str(merged.get("result"))
            if result in PASSING:
                self.step("the review passed on this diff: open the PR (station 6)",
                          self.J("state: gating → review — review " + result))
            elif result == "REWORK":
                self.step("rework (review.md §11): write audit_rework:, fix, commit, gate again",
                          self.J("state: gating → running — review REWORK"))
            else:
                self.step(f"merged result `{result}`: {merged.get('note') or 'review.md §10'}"
                          + ("; the merge after it takes --adjudication-prompt and --rebuttal-prompt, the prompts "
                             "build_prompt.py wrote for those calls" if "djudication" in result else ""), None)
            return
        agents = self.callable_agents()
        seats = list(zip(agents[:1] if self.tier in ("XS", "S") else agents[:2], "ab"))
        if not seats:
            self.step("no reviewer can be called: reviewers.md, When an agent cannot be called", None)
            return
        standin = alone = None
        if self.tier not in ("XS", "S") and len(seats) == 1:
            rest = [a for a in self.others() if a != seats[0][0]]
            other = rest[0] if rest else None
            why = self.policy_reason(other) if other else None
            label = FILE_AGENT[other] if other else "no other provider: every other one wrote this task"
            if self.standin_ok():
                standin = self.author
                seats.append((standin, "b"))
                self.step(f"seat b is empty ({label}: {why or 'down'}): a stand-in, a fresh session of your own CLI, "
                          "sits there (reviewers.md, The stand-in): both seats must PASS, the report carries "
                          "`same_account — no independent auditor yet`, never auto-merged", None)
            elif why:
                alone = why
                self.step(f"seat b is empty by policy ({label}: {why}) and no stand-in may sit: the review runs with "
                          "one independent reviewer (reviewers.md, One independent reviewer); its PASS opens the PR "
                          "with `needs_human: review the diff — only <agent> reviewed it (<reason>)`", None)
            elif other is None:
                self.step("seat b cannot be filled: every provider but one wrote this task (done_check.py's author "
                          "set) and no stand-in may sit; reviewers.md, Who may be called: stop and say so",
                          self.J("needs_human: review the diff — no second independent reviewer (every other provider "
                                 "wrote this task)"))
                return
            else:
                self.step(f"{label} is down and no stand-in may sit: retry it (reviewers.md, When an agent cannot be "
                          "called); still down → state blocked, reason infra",
                          self.J(f"needs_human: restore {label}"))
                return
        wave, rnd = self.review_round()
        self.step("compare the diff with the plan's files_to_change and scope (review.md §2); save the plan's "
                  "changed_signatures as $EV/signatures.txt (review.md §3)", None)
        self.call_dir()
        if (self.receipt or {}).get("trial_of"):
            self.cmd("the numbered diff of the trial merge the receipt gated: its base and head (check_review.py "
                     "compares it with that range)", 'git -C "$WT" diff <receipt base> <receipt head> | python3 '
                     '"$SKILL/scripts/numbered_diff.py" > "$W/io/diff.txt"', "reviewers.md step 2")
        else:
            self.cmd("the numbered diff", 'git -C "$WT" diff <base sha from the gate receipt> HEAD | python3 '
                     '"$SKILL/scripts/numbered_diff.py" > "$W/io/diff.txt"', "reviewers.md step 2")
        ph = {"<wave>": wave, "<round>": rnd,
              "<the `mechanical` field of mech-score.json>": (mech or {}).get("mechanical")}
        # PLAN is the saved plan file, unchanged (review.md §3: check_review.py binds it to --plan byte for byte).
        budget = self.review_budget()
        build = ('python3 "$SKILL/scripts/build_prompt.py" --station review --agent grok --read-budget '
                 f'{budget or "<n>"} '
                 '--block REQUEST="$W/io/request.txt" --block SPEC="$W/io/spec.txt" '
                 '--block DECISIONS="$W/io/decisions.txt" --block PLAN="$ROOT/.aas/tasks/<slug>.plan.md" '
                 '--block PLAN_LISTS="$W/io/plan-lists.txt" --block RECEIPT="$W/io/receipt.txt" --block DIFF="$W/io/diff.txt" --spill-dir "$W/a/base/.aas/blocks" '
                 '--out "$W/io/review-grok.prompt.md"')
        check_tpl = ('python3 "$SKILL/scripts/check_review.py" check --answer "$EV/review-w<wave>-r<round>-<agent>.out" '
                     '--run-dir "$W/io/review-<agent>" --diff "$W/io/diff.txt" --receipt "$G/receipt.txt" --spec '
                     '"$W/io/spec.txt" --request "$W/io/request.txt" --plan "$ROOT/.aas/tasks/<slug>.plan.md" '
                     '--signatures "$EV/signatures.txt" --derived-signatures "$EV/signatures-derived.txt" --prompt '
                     '"$W/io/review-<agent>.prompt.md" --mechanical <the `mechanical` field of mech-score.json> --ev '
                     '"$EV" --repo <your worktree> --base <base sha> --head <head sha> --model <model>{stand}{prior} > '
                     '"$EV/review-w<wave>-r<round>-<agent>.check.json"; echo "exit $?"')
        # From review round 2 on (review.md §8): the PRIOR_FINDINGS block and --prior, --prior-findings, --prior-severity.
        prior = self.prior_findings() if rnd > 1 else None
        prior_flags = ""
        if prior is not None:
            build = build.replace(' --block DIFF="$W/io/diff.txt"',
                                  ' --block DIFF="$W/io/diff.txt" --block PRIOR_FINDINGS="$W/io/prior-findings.txt"')
            sev = " ".join(f"--prior-severity {f}={p or '<P0|P1|P2>'}" for f, p in prior) or \
                "--prior-severity F<k>=<P0|P1|P2>"
            prior_flags = (f' --prior {len(prior) or "<n>"} --prior-findings "$W/io/prior-findings.txt" ' + sev)
        checks, calls, todo = [], [], []
        for agent, seat in seats:
            name = FILE_AGENT[agent]
            check = os.path.join(self.ev, f"review-w{wave}-r{rnd}-{name}.check.json")
            cph = dict(ph, **{"<agent>": name, "<base sha>": (self.receipt or {}).get("base"),
                              "<head sha>": self.diff_head()})
            stand = " --stand-in" if agent == standin else ""
            if os.path.isfile(check):
                self.done.append(os.path.basename(check))
                retry = check.replace(".check.json", "-retry.check.json")
                if os.path.isfile(retry):
                    self.done.append(os.path.basename(retry))
                    checks.append(name + "-retry")
                elif str((load_json(check) or {}).get("verdict")) == "INCONCLUSIVE":
                    self.reask(name, agent, seat, build, check_tpl.format(stand=stand, prior=prior_flags), cph)
                    checks.append(name + "-retry")
                else:
                    checks.append(name)
                continue
            checks.append(name)
            todo.append((agent, seat, name, cph, stand))
            if not os.path.isfile(os.path.join(self.ev, f"review-w{wave}-r{rnd}-{name}.out")):
                calls.append((agent, seat, name))
        if calls:
            self.request_spec_blocks()
            self.cmd("the PLAN_LISTS block, printed by check_review.py from the plan, the numbered diff and the "
                     "signatures (never typed or edited; check requires this very output)",
                     'python3 "$SKILL/scripts/check_review.py" plan-lists --plan "$ROOT/.aas/tasks/<slug>.plan.md" '
                     '--diff "$W/io/diff.txt" --signatures "$EV/signatures.txt" --derived-signatures '
                     '"$EV/signatures-derived.txt" > "$W/io/plan-lists.txt"', "reviewers.md step 1")
            self.step("write the blocks RECEIPT (it starts with $G/receipt.txt unchanged) and DECISIONS under $W/io/ "
                      "(reviewers.md step 1, the table): " + self.decisions_text() + "; PLAN is the plan file itself, "
                      "unchanged; the read budget is review.md §4's, 12 plus 4 per changed file, at most 60: "
                      + (f"{budget} for this diff" if budget else "count the diff's files") + ". build_prompt.py refuses a review without REQUEST, SPEC, "
                      "PLAN, RECEIPT and DIFF" + (": tier XS too" if self.tier == "XS" else ""), None)
        if calls and prior is not None:
            self.step(f"review round {rnd}: write $W/io/prior-findings.txt, the PRIOR_FINDINGS block: every verified "
                      "finding an earlier round sent to rework, F1..Fn as in the audit_rework: lines, with severity, "
                      "category, location, description; no reviewer, score or verdict (review.md §3)", None)
        for agent, seat, name in calls:
            self.checkout(seat, head=True)
            if prior is None:
                self.cmd(f"build {name}'s prompt", build.replace("grok", name).replace("$W/a/", f"$W/{seat}/"),
                         "reviewers.md step 1")
            else:                               # reviewers.md's form has no PRIOR_FINDINGS block: `text` is null
                self.step(f"build {name}'s prompt with the PRIOR_FINDINGS block (review round {rnd})",
                          self.fill(build.replace("grok", name).replace("$W/a/", f"$W/{seat}/")), None)
            self.step("copy it into its checkout: this is $P (reviewers.md step 3)",
                      self.fill(f'cp "$W/io/review-{name}.prompt.md" "$W/{seat}/base/.aas/review-{name}.prompt.md"'),
                      None)
        self.run_calls("review", [(a, s, "") for a, s, _ in calls])
        for agent, seat, name, cph, stand in todo:
            if (agent, seat, name) in calls:
                self.step(f"copy {name}'s answer untouched",
                          self.fill(f'cp "$W/io/review-{name}/out.log" "$EV/review-w<wave>-r<round>-{name}.out"', ph),
                          None)
            if prior is None:
                self.cmd(f"check {name}'s answer", check_tpl.format(stand=stand, prior=""), "review.md §8", cph)
            else:                               # review.md §8 gives the round-2 flags in words: `text` is null
                self.step(f"check {name}'s answer (review round {rnd}: --prior, --prior-findings, one --prior-severity "
                          "per F<k>; review.md §8)", self.fill(check_tpl.format(stand=stand, prior=prior_flags), cph),
                          None)
            self.call_line("review", name, "<the check verdict>",
                           os.path.join(self.ev, f"review-w{wave}-r{rnd}-{name}.out"), f"review-{name}")
        merge = ('python3 "$SKILL/scripts/check_review.py" merge --a "$EV/<…>-<agent A>.check.json" --b '
                 '"$EV/<…>-<agent B>.check.json" --head <head sha> --diff <the 64-hex fingerprint> --receipt '
                 '"$G/receipt.txt" --journal "$ROOT/.aas/tasks/<slug>.md" > "$EV/review-merged.json"')
        if len(checks) == 1:
            merge = merge.replace(' --b "$EV/<…>-<agent B>.check.json"', "")
        if alone:
            merge = merge.replace(' > "$EV/review-merged.json"', ' --one-independent "<reason>" > "$EV/review-merged.json"')
        self.cmd("merge the reviews" + (f" (one independent reviewer: --a only, --one-independent)" if alone else
                                        " (tier XS or S: --a only)" if len(checks) == 1 else ""), merge, "review.md §10",
                 {"<…>-<agent A>": f"review-w{wave}-r{rnd}-{checks[0]}",  # `<agent>-retry` after a re-ask
                  "<…>-<agent B>": f"review-w{wave}-r{rnd}-{checks[-1]}", "<head sha>": self.pr_head, "<reason>": alone})
        self.step("write one review: line per reviewer",
                  self.J(f"review: <reviewer> <verdict> P0=<n> P1=<n> head={self.head} diff={self.bind_diff()}"))

    def prior_findings(self):
        """[(F<k>, P0|P1|P2 or None)] of the audit_rework: lines since plan_approved (review.md §3: F1..Fn as numbered
        there), in order, each id once."""
        i, _ = self.newest("plan_approved")
        out, seen = [], set()
        for _, _, text in self.after(i, "audit_rework"):
            for fid, sev in re.findall(r"\b(F[1-9]\d*)\b(?:\s+(P[0-2])\b)?", text):
                if fid not in seen:
                    seen.add(fid)
                    out.append((fid, sev or None))
        return out

    def reask(self, name, agent, seat, build, check_tpl, cph):
        """review.md §8, Inconclusive: the same prompt built again with a REASK block (the check file's `reask`
        text), the same agent in a new run directory `…-retry`, the answer `…-retry.out` checked with that prompt and
        --first the first check file. The text gives these changes in words, so `text` is null."""
        first = '"$EV/review-w<wave>-r<round>-<agent>.check.json"'
        self.step(f"{name}'s answer is INCONCLUSIVE: ask once more (review.md §8); its reask text as the REASK block",
                  self.fill('python3 -c \'import json, sys; print(json.load(open(sys.argv[1]))["reask"])\' '
                            + first + ' > "$W/io/reask-<agent>.txt"', cph), None)
        self.step(f"build {name}'s prompt again: the same blocks plus REASK",
                  self.fill(build.replace("grok", name).replace("$W/a/", f"$W/{seat}/").replace(
                      ' --spill-dir', ' --block REASK="$W/io/reask-<agent>.txt" --spill-dir').replace(
                      f'review-{name}.prompt.md"', f'review-{name}-retry.prompt.md"'), cph), None)
        self.step("copy it into its checkout: this is $P of the re-ask",
                  self.fill(f'cp "$W/io/review-{name}-retry.prompt.md" "$W/{seat}/base/.aas/review-{name}-retry.prompt.md"'),
                  None)
        self.start_wait("review", agent, seat, "-retry")
        self.step(f"copy {name}'s second answer untouched beside the first",
                  self.fill(f'cp "$W/io/review-{name}-retry/out.log" "$EV/review-w<wave>-r<round>-{name}-retry.out"',
                            cph), None)
        retry = check_tpl.replace('<agent>.out"', '<agent>-retry.out"').replace(
            '"$W/io/review-<agent>" ', '"$W/io/review-<agent>-retry" ').replace(
            '"$W/io/review-<agent>.prompt.md"', '"$W/io/review-<agent>-retry.prompt.md"').replace(
            ' > "$EV/review-w<wave>-r<round>-<agent>.check.json"',
            f' --first {first} > "$EV/review-w<wave>-r<round>-<agent>-retry.check.json"')
        self.step(f"check the re-ask with its own prompt and --first the first check (review.md §8)",
                  self.fill(retry, cph), None)
        self.call_line("review", name, "<the check verdict>",
                       os.path.join(self.ev, f"review-w{cph['<wave>']}-r{cph['<round>']}-{name}-retry.out"),
                       f"review-{name}-retry")

    # ---- stations 6, 7, 8 -----------------------------------------------------------------------
    def head_moved(self):
        """At station 6 or 7 a HEAD with no passing receipt: every new commit goes back to the gate."""
        self.step("HEAD has no passing receipt of its own (a new commit since the gate): every new commit goes back "
                  "to the gate and the review of exactly that diff (SKILL.md, States)",
                  self.J(f"state: review → running — new commit {self.head}"))
        self.step("then the gate", self.J(f"state: running → gating — {self.head} committed"))

    def forge(self, name, ext, timeout, gh, text):
        return ('python3 "$SKILL/scripts/run_logged.py" run --timeout ' + str(timeout) + ' --touch "$LOCK" --out '
                f'"$EV/{name}.{ext}" --err "$EV/{name}.err" -- {gh}', text)

    def station6(self):
        self.done.append("review passed")
        if self.base_moved():
            self.trial_merge_step()
        self.step("push the branch, never with force (SKILL.md station 6)",
                  f"cd {q(self.wt)} && " + self.fill("git push origin <head branch>"), None)
        if not self.number:
            self.step("open the PR with handover.md's body (gh pr create), then write the `pr:` line", None)
            self.step("record it", self.J("pr: #<n> <url>"))
        if self.tier == "XS":
            self.done.append("tier XS: no evidence branch, no evidence bundle (SKILL.md, Runbook per tier)")
        else:
            self.step("push the evidence pieces of the tier (handover.md, Evidence bundle)", None)
        minutes = str(self.config.get("ci_wait_minutes") or "30").strip()      # SKILL.md, config: default 30
        total = str(int(minutes) * 60) if minutes.isdigit() and int(minutes) > 0 else "<ci_wait_minutes × 60>"
        self.step("wait for the PR's CI checks, at most ci_wait_minutes, through run_logged.py (SKILL.md station 6)",
                  self.fill('python3 "$SKILL/scripts/run_logged.py" start "$EV/ci-watch" --register "$RUNS" -- '
                            'gh pr checks <number> --watch'), None)
        self.step("collect it: repeat while it exits 75",
                  self.fill(f'python3 "$SKILL/scripts/run_logged.py" wait "$EV/ci-watch" --max 540 --total {total} '
                            '--touch "$LOCK"'), None)
        for name, gh in (("ci-checks", "gh pr checks <number> --json name,state,workflow,link"),
                         ("pr-view", "gh pr view <number> --json state,headRefOid,reviews,mergeable")):
            template, text = self.forge(name, "json", 120, gh, "handover.md, When DONE may be written")
            self.cmd(f"save what the forge says: $EV/{name}.json", template, text)
        self.step("write the CI line (station 6)", self.J("CI: <job> runs <command> (<workflow file on base>:<line>) "
                                                          "| CI: none — <reason> | CI: running"))

    def base_now(self):
        """origin/<base> as the main checkout knows it now (no fetch: this script never writes), or None."""
        return git(self.root, "rev-parse", f"origin/{self.base}") if self.base else None

    def base_moved(self):
        """True when origin/<base> is known and is not the receipt's base (handover.md closing step 5.4)."""
        now, base = self.base_now(), (self.receipt or {}).get("base")
        return bool(now and base and not same_commit(now, base))

    def trial_merge_step(self):
        self.step(f"the base moved: origin/{self.base} is {self.base_now()}, the receipt's base "
                  f"{(self.receipt or {}).get('base')}: trial-merge and run a full gate on the merged tree (gate.md, "
                  "Before entering base; its receipt carries `trial merge of:`), then review and done_check of it; "
                  "nothing is merged before", None)

    def done_check_cmd(self, why, verdicts=()):
        template = ('python3 "$SKILL/scripts/done_check.py" --journal "$ROOT/.aas/tasks/<slug>.md" --merged '
                    '"$EV/review-merged.json" --receipt "$G/receipt.txt" --ev "$EV" --head <head sha> --fingerprint '
                    '<sha256> --ci-file "$EV/ci-checks.json" --pr-file "$EV/pr-view.json" --repo "$ROOT"'
                    + "".join(f' --verdict "$EV/{os.path.basename(v)}"' for v in verdicts)
                    + ' > "$EV/done-check.json"; echo "exit $?"')
        self.cmd(why, template, "handover.md, When DONE may be written" + (", closing step 5" if verdicts else ""),
                 {"<sha256>": self.bind_diff(), "<head sha>": self.pr_head})

    def handover_for_head(self):
        _, text = self.newest("handover")
        return bool(text and self.head and re.search(r"head=" + re.escape(self.head[:7]), text))

    def merged_pr(self):
        for name in ("pr-merged.json", "pr-view.json"):
            data = load_json(os.path.join(self.ev, name))
            if isinstance(data, dict) and str(data.get("state", "")).upper() == "MERGED":
                return True
        return False

    def dc_current(self, dc):
        """done-check.json is for this head and diff, and newer than what it read."""
        if not dc or not same_commit(dc.get("head"), self.pr_head) or dc.get("diff") != self.bind_diff():
            return False
        inputs = [os.path.join(self.ev, n) for n in ("pr-view.json", "ci-checks.json", "review-merged.json")]
        return os.path.getmtime(os.path.join(self.ev, "done-check.json")) >= max(
            [os.path.getmtime(p) for p in inputs if os.path.isfile(p)] or [0])

    def station7(self):
        dc = self.done_check
        if not self.dc_current(dc):
            self.done_check_cmd("closing step 1: the missing and merge_blockers lists for this head and diff")
            return
        self.done.append(f"done-check: {dc.get('report')}")
        # handover.md: the report's line 1 is done_check's `report_first_line` (DONE WITH WATCH when only the
        # post-merge watch is open); the handover: line follows `report`.
        first = dc.get("report_first_line") if dc.get("report_first_line") in ("DONE", "DONE WITH WATCH", "NOT DONE") \
            else (dc.get("report") or "<DONE|DONE WITH WATCH|NOT DONE>")
        why_first = f"; its first line: `{first}` (done-check.json report_first_line)"
        merged = self.merged or {}
        if not self.handover_for_head():
            if self.receipt and self.receipt.get("result") == "CLEAR" and str(merged.get("result")) in PASSING:
                self.cmd("closing step 2: repo memory as pending lines, one call per new line (handover.md, Repo "
                         "memory, Write)", 'python3 "$SKILL/scripts/memory.py" add "$ROOT/.aas/memory.md" --key '
                         '<kind>:<key> --scope \'<glob>\' --conf <n> --text \'<text>\' --pending <slug>',
                         "handover.md, Repo memory")
            if self.tier == "XS":
                self.done.append("tier XS: no retro, no evidence piece (SKILL.md, Runbook per tier)")
                self.step("write the report ($EV/report.md), print it, bring the PR body in line" + why_first, None)
            else:
                self.cmd("closing step 3: the retro", 'python3 "$SKILL/scripts/retro.py" "$ROOT/.aas/tasks/<slug>.md" '
                         '--out "$EV/retro.md"', "handover.md, closing step 3")
                self.step("write the report ($EV/report.md), print it, bring the PR body in line, add piece 9"
                          + why_first, None)
            self.step("closing step 4: the handover line",
                      self.J(f"handover: {dc.get('report') or '<DONE|NOT DONE>'} head={self.head} "
                             f"diff={self.bind_diff()} report={os.path.join(self.ev, 'report.md')}"))
        else:
            self.done.append("handover on this head")
        if self.land == "merge":
            self.merge_steps(dc)
            if any(s["cmd"] and "gh pr merge" in s["cmd"] for s in self.next):
                return
        self.step("closing step 6: end the session" + (" (land: pr — the task stops at the open PR)"
                                                        if self.land != "merge" else ""),
                  self.J("session: end <agent> <model>"))
        self.cmd("release the task lock", 'python3 -B "$SKILL/scripts/lock.py" release "$LOCK"',
                 "handover.md, closing step 6")

    def verdict_files(self):
        """{round: path} of $EV/merge-verdict-r<k>.json (the -malformed copies kept aside are not rounds)."""
        out = {}
        for path in glob.glob(os.path.join(glob.escape(self.ev), "merge-verdict-r*.json")):
            found = re.fullmatch(r"merge-verdict-r([1-9]\d*)\.json", os.path.basename(path))
            if found:
                out[int(found.group(1))] = path
        return out

    def blocked_head(self, rounds):
        """A BLOCK on this head, in any round or file: a verdict JSON, a `merge_verdict: BLOCK` line or a
        `call: merge … BLOCK` line. It blocks this head for good."""
        for path in list(rounds.values()) + glob.glob(os.path.join(glob.escape(self.ev), "merge-verdict-r*-*.json")):
            data = load_json(path) or {}
            if data.get("result") == "BLOCK" and same_commit(data.get("head"), self.pr_head):
                return os.path.basename(path)
        for prefix in ("merge_verdict", "call"):
            for _, text in self.all(prefix):
                if prefix == "call" and not text.startswith("merge "):
                    continue
                head = re.search(r"\bhead=([0-9a-f]{7,64})", text)
                if re.search(r"\bBLOCK\b", text) and head and same_commit(head.group(1), self.pr_head):
                    return f"{prefix}: {text[:80]}"
        return None

    def merge_steps(self, dc):
        blockers = [str(b) for b in dc.get("merge_blockers") or []]
        rounds = self.verdict_files()
        blocked = self.blocked_head(rounds) or next((b[:80] for b in blockers if b.startswith("BLOCK:")), None)
        if blocked:
            k = max(rounds) if rounds else self.verdict_rounds_used(rounds)
            self.step(f"a merge verdict BLOCK on this head ({blocked}): PR feedback, one rework (review.md §12, §11); "
                      "never overruled, never put to another agent. Its blockers at path:line are findings MERGE-<kind> "
                      "(P0 for secret or security, else P1)",
                      self.J("audit_rework: F<n> <P0|P1> MERGE-<kind> <path:line> <problem> …"))
            self.step("back to station 3", self.J("state: review → running — merge verdict BLOCK"))
            self.step(f"then: fix with a new commit → gate (station 4) → review (station 5) → push, CI (station 6) → "
                      f"done_check (station 7) → verdict round {k + 1} on the new head; when the rework loop cannot fix "
                      "it the PR stops: `Ready to merge — BLOCK: <problem>: a human decides`", None)
            return
        if dc.get("missing") or [b for b in blockers if not VERDICT_ENTRY.match(b)]:
            self.step("merge_blockers or missing hold more than the verdict: nothing is merged; the report's line 3 "
                      "says why (handover.md, closing step 5)", None)
            return
        if dc.get("merge_ok") is True:
            self.done.append(f"merge_ok on {self.pr_head}, diff {self.bind_diff()}, verdict {dc.get('merge_verdict')}")
            if self.base_moved():
                self.trial_merge_step()
                return
            self.cmd("closing step 5.4: merge only when the base has not moved: fetch", 'git -C "$ROOT" fetch origin',
                     "handover.md, closing step 5")
            self.cmd(f"then origin/{self.base} must still be the receipt's base {(self.receipt or {}).get('base')}; "
                     "otherwise run next_step.py again (the trial-merge route) and merge nothing",
                     'git -C "$ROOT" rev-parse origin/<base>', "handover.md, closing step 5")
            n = {"<n>": self.number}
            delete = load_json(os.path.join(self.ev, "pr-children.json")) == []
            for why, name, ext, timeout, gh in (
                    ("the merge methods the repo allows", "repo-merge", "json", 120,
                     "gh repo view --json squashMergeAllowed,mergeCommitAllowed,rebaseMergeAllowed"),
                    ("open PRs stacked on this branch ([]: --delete-branch is allowed)", "pr-children", "json", 120,
                     "gh pr list --base <head branch> --state open --json number"),
                    ("merge, bound to this head: pick one method, by repo-merge.json and the base's convention"
                     + ("" if delete else "; add --delete-branch only when pr-children.json is [] and the branch is "
                                          "this repo's"),
                     "pr-merge", "out", 300, "gh pr merge <n> --squash|--merge|--rebase --match-head-commit <head sha>"
                                             + (" --delete-branch" if delete else "")),
                    ("confirm it: `\"state\": \"MERGED\"` with a mergeCommit, else nothing landed", "pr-merged", "json",
                     120, "gh pr view <n> --json state,mergeCommit")):
                template, text = self.forge(name, ext, timeout, gh, "handover.md, The merge command")
                self.cmd(why, template, text, dict(n, **{"<head sha>": self.pr_head}))
                if name == "repo-merge":
                    self.cmd("the base's convention", "git -C \"$ROOT\" log --first-parent -20 --format='%P | %s' "
                             "origin/<base>", "handover.md, The merge command")
            return
        k = max(rounds) if rounds else 0
        last = load_json(rounds[k]) if rounds else None
        if last is not None:
            read_file = str((dc.get("merge_verdict_read") or {}).get("file") or "")
            if not read_file or os.path.realpath(read_file) != os.path.realpath(rounds[k]) or \
                    os.path.getmtime(rounds[k]) > os.path.getmtime(os.path.join(self.ev, "done-check.json")):
                self.done_check_cmd(f"closing step 5.3: done_check again with every verdict (round {k} is the newest)",
                                    [rounds[n] for n in sorted(rounds)])
                return
        if last is not None and same_commit(last.get("head"), self.pr_head) and \
                str(last.get("result")) == "MALFORMED" and not last.get("retry"):
            agent = str(last.get("agent") or "<agent>")
            self.cmd(f"the verdict of round {k} is MALFORMED: move it aside (never redirect onto the --first file) "
                     f"and ask {agent} once more", 'mv "$EV/merge-verdict-r<k>.json" "$EV/merge-verdict-r<k>-malformed.json"',
                     "reviewers.md, The merge verdict (MALFORMED)", {"<k>": k})
            self.step(f"call {agent} again with the same prompt ($P) in the run directory $W/io/merge-r{k}-{agent}-retry "
                      "(reviewers.md step 5); copy the answer untouched",
                      self.fill(f'cp "$W/io/merge-r{k}-{agent}-retry/out.log" "$EV/merge-r{k}-{agent}-retry.out"'), None)
            self.verdict_step(k, agent, retry=True)
            return
        # A new round: the first of claude, grok, antigravity whose provider is none of the author's (done_check.py's
        # author set), callable and confined, and that did not give a MALFORMED re-ask on this head.
        authors = self.author_providers()
        spent = set()
        for path in rounds.values():
            data = load_json(path) or {}
            if same_commit(data.get("head"), self.pr_head) and data.get("result") == "MALFORMED" and data.get("retry"):
                spent.add(str(data.get("agent")))
        for entry in blockers:                  # a round that does not count: the next agent takes round k+1
            found = re.match(r"merge verdict r([1-9]\d*) does not count", entry)
            if found and int(found.group(1)) in rounds:
                spent.add(str((load_json(rounds[int(found.group(1))]) or {}).get("agent")))
        agent = None if authors is None else next(
            (a for a in AGENTS if PROVIDER[a] not in authors and self.agent_up(a) and FILE_AGENT[a] not in spent), None)
        if not agent:
            self.step("no independent agent can give the merge verdict" + (" (the author cannot be told)" if authors
                                                                            is None else "")
                      + ": the PR stops, `Ready to merge — no independent merge verdict: a human clicks merge`", None)
            return
        k = self.verdict_rounds_used(rounds) + 1
        name = FILE_AGENT[agent]
        ph = {"<k>": k, "<agent>": name}
        self.call_dir()
        seat = f"v{k}"                          # reviewers.md, The merge verdict: a fresh checkout per round
        self.checkout(seat, head=True)
        self.cmd(f"independent merge verdict, round {k}, by {name}: the numbered diff of the receipt's base and head",
                 'git -C "$WT" diff <receipt base> <receipt head> | python3 "$SKILL/scripts/numbered_diff.py" > '
                 '"$EV/merge-diff-r<k>.txt"', "reviewers.md, The merge verdict", ph)
        self.cmd("the SPEC block: the newest spec: line, built from the journal",
                 'python3 "$SKILL/scripts/build_prompt.py" spec-block --journal "$ROOT/.aas/tasks/<slug>.md" > '
                 '"$W/io/spec.txt"', "reviewers.md step 1")
        build = ('python3 -B "$SKILL/scripts/build_prompt.py" --station merge --agent <agent> --block '
                 'SPEC="$W/io/spec.txt" --block DIFF="$EV/merge-diff-r<k>.txt" --block RECEIPT="$G/receipt.txt" --block '
                 'CI_CHECKS="$EV/ci-checks.json" --block DONE_CHECK="$EV/done-check.json" --block '
                 'REVIEW_SUMMARY="$EV/review-merged.json" --spill-dir "<checkout>/.aas/blocks" --out '
                 '"$W/io/merge-r<k>-<agent>.prompt.md"')
        if agent == "claude":
            build = build.replace(' --spill-dir "<checkout>/.aas/blocks"', " --no-tools")
        self.cmd("build the verdict prompt; DIFF and CI_CHECKS are the very files `verdict` checks"
                 + (" (Claude with no tools; a prompt that does not fit: --spill-dir and the read-only command)"
                    if agent == "claude" else ""), build, "reviewers.md, The merge verdict",
                 dict(ph, **{"<checkout>": f"{self.w}/{seat}/base" if self.w else None}))
        self.cmd("copy it into the checkout: this is $P (reviewers.md step 3)",
                 'cp "$W/io/merge-r<k>-<agent>.prompt.md" "<checkout>/.aas/merge-<agent>.prompt.md"',
                 "reviewers.md, The merge verdict", dict(ph, **{"<checkout>": f"{self.w}/{seat}/base" if self.w else None}))
        self.start_wait(f"merge-r{k}", agent, seat)
        self.cmd("copy the answer untouched", 'cp "$W/io/merge-r<k>-<agent>/out.log" "$EV/merge-r<k>-<agent>.out"',
                 "reviewers.md, The merge verdict", ph)
        self.verdict_step(k, name)

    def verdict_step(self, k, name, retry=False):
        suffix = "-retry" if retry else ""
        template = ('python3 -B "$SKILL/scripts/check_review.py" verdict --answer "$EV/merge-r<k>-<agent>.out" '
                    '--run-dir "$W/io/merge-r<k>-<agent>" --receipt "$G/receipt.txt" --head <PR head> --diff '
                    '<fingerprint> --numbered-diff "$EV/merge-diff-r<k>.txt" --ci-file "$EV/ci-checks.json" '
                    '--prompt "$W/io/merge-r<k>-<agent>.prompt.md" --repo "$WT" > "$EV/merge-verdict-r<k>.json"')
        if retry:
            template = template.replace('merge-r<k>-<agent>.out"', 'merge-r<k>-<agent>-retry.out"').replace(
                '"$W/io/merge-r<k>-<agent>" ', '"$W/io/merge-r<k>-<agent>-retry" ').replace(
                ' > "$EV/merge-verdict-r<k>.json"', ' --first "$EV/merge-verdict-r<k>-malformed.json" > '
                                                    '"$EV/merge-verdict-r<k>.json"')
        self.cmd("check the verdict" + (" of the re-ask (--first: the MALFORMED one kept aside)" if retry else ""),
                 template, "reviewers.md, The merge verdict", {"<k>": k, "<agent>": name})
        self.call_line("merge", name, "<the verdict result: APPROVE_MERGE|BLOCK|MALFORMED>",
                       os.path.join(self.ev, f"merge-r{k}-{name}{suffix}.out"), f"merge-r{k}-{name}{suffix}")
        self.step("then the merge_verdict: line",
                  self.J(f"merge_verdict: <APPROVE_MERGE|BLOCK — <problem>> {name} r{k} head={self.pr_head} "
                         f"file={os.path.join(self.ev, f'merge-verdict-r{k}.json')}"))
        rounds = self.verdict_files()
        rounds[k] = os.path.join(self.ev, f"merge-verdict-r{k}.json")
        self.done_check_cmd("closing step 5.3: done_check again with every verdict; merge only on merge_ok: true",
                            [rounds[n] for n in sorted(rounds)])

    def call_line(self, role, name, result, answer, run):
        """reviewers.md, After each call, step 4: the call: line, naming the $EV answer file, with run= the run
        directory given to --run-dir (the real path under the `tmp:` directory $W)."""
        where = f"{self.w}/io/{run}" if self.w else f"<the tmp: path>/io/{run}"
        self.step(f"write the call: line of {name} (role {role}): run= is the --run-dir above, under the tmp: path; "
                  "start and elapsed from the run_logged: line of `wait`",
                  self.J(f"call: {role} {name} <model> {result} {answer} run={where} nonce=<nonce> start=<iso> "
                         "elapsed=<s>"))

    def verdict_rounds_used(self, rounds):
        """The highest verdict round any file or call line shows: a verdict, an answer (also -retry, -discarded), a
        `call: merge` line. A round whose call failed is spent, so the next agent takes round k+1."""
        used = set(rounds)
        for path in glob.glob(os.path.join(glob.escape(self.ev), "merge-r*-*.out")):
            found = re.match(r"merge-r([1-9]\d*)-", os.path.basename(path))
            if found:
                used.add(int(found.group(1)))
        for _, text in self.all("call"):
            found = re.match(r"merge\s.*?\bmerge-r([1-9]\d*)-", text)
            if found:
                used.add(int(found.group(1)))
        return max(used) if used else 0

    def station8(self):
        self.done.append("PR merged")
        merged = next((n for n in ("pr-merged.json", "pr-view.json")
                       if str((load_json(os.path.join(self.ev, n)) or {}).get("state", "")).upper() == "MERGED"), None)
        if merged:
            # handover.md, Station 8: the PR state MERGED shows the change is on the base; after a squash merge
            # `merge-base --is-ancestor` exits 1, so it is not asked.
            self.done.append(f"{merged}: MERGED — the change is on the base")
        else:
            self.cmd("the change is on the base", 'git merge-base --is-ancestor <head> origin/<base>',
                     "handover.md, Station 8", {"<head>": self.head}, cd=True)
        self.cmd("remove the worktree (clean only, never --force)", 'git -C "$ROOT" worktree remove "$WT"',
                 "handover.md, Station 8")
        self.cmd("delete the local branch (its own head branch)", 'git -C "$ROOT" branch -D <head branch>',
                 "handover.md, Station 8")
        self.cmd("prune", 'git -C "$ROOT" worktree prune', "handover.md, Station 8")
        self.cmd("repo memory: promote", 'python3 "$SKILL/scripts/memory.py" promote "$ROOT/.aas/memory.md" --slug <slug>',
                 "handover.md, Station 8")
        self.cmd("reinforce each line the report's section 4 names, once", 'python3 "$SKILL/scripts/memory.py" '
                 'reinforce "$ROOT/.aas/memory.md" --key <kind>:<key>', "handover.md, Repo memory")
        self.cmd("then age the file", 'python3 "$SKILL/scripts/memory.py" prune "$ROOT/.aas/memory.md"',
                 "handover.md, Repo memory (Clean)")
        # The checkouts of every call stay until here (done_check.py re-runs every seat's check from them).
        self.cleanup_checkouts("remove every call's checkout, head copies first, then prune, before the tmp: paths go")
        leftovers = [t.split()[0] for _, t in self.all("tmp") if t.split()]
        self.step("remove the directories of the leftover tmp: lines: " + (", ".join(leftovers) or "none"), None)
        self.step("look at the base's CI for the merged commit; red: unblock.md, Red base", None)
        self.step("done, when the report is DONE and no needs_human line is open",
                  self.J("state: review → done — merged"))
        self.step("closing step 6: end the session", self.J("session: end <agent> <model>"))
        self.cmd("release the task lock", 'python3 -B "$SKILL/scripts/lock.py" release "$LOCK"',
                 "handover.md, closing step 6")

    def blocked(self):
        i, _ = self.newest("state")
        self.step("blocked: say what blocks it (the newest state line and the open needs_human lines); a later "
                  "`unblocked:` line or a resumed infra/quota/T3 stop brings it back to ready (SKILL.md)", None)
        if not self.newest("handover")[1] or self.newest("handover")[0] < (i or 0):
            self.step("a blocked task still writes the report and the handover line (handover.md, closing steps 3, "
                      "4, 6)", self.J("handover: NOT DONE head=<sha|none> diff=<fingerprint|none> report=<path>"))

    def output(self):
        facts = {"root": self.root, "slug": self.slug, "journal": self.journal_path, "plan": self.plan,
                 "draft": self.draft, "ev": self.ev, "lock": self.lock, "runs": self.runs, "worktree": self.wt}
        if self.exists:
            facts["budget"] = self.budget()
            facts.update({"base": self.base, "base_sha": self.base_sha, "head": self.head,
                          "fingerprint": self.fingerprint, "bound_diff": self.bind_diff(), "gate_dir": self.g,
                          "author": self.author, "kind": self.kind, "call_dir": self.w, "pr_number": self.number,
                          "head_branch": self.head_branch,
                          "report_first_line": (self.done_check or {}).get("report_first_line"),
                          "receipt": {k: v for k, v in (self.receipt or {}).items() if k != "text"} or None})
        return {"state": self.state, "station": self.station, "tier": self.tier, "land": self.land, "facts": facts,
                "done": self.done, "next": self.next, "waiting": self.waiting}


def main(argv):
    if any(arg in ("-h", "--help") for arg in argv):
        print(__doc__)
        return 0
    args = {"--root": None, "--slug": None, "--skill": None}
    i = 0
    while i < len(argv):
        if argv[i] not in args or i + 1 >= len(argv) or args[argv[i]] is not None:
            print(f"next_step: usage: --root ROOT --slug SLUG [--skill DIR] (bad or repeated: {argv[i]})",
                  file=sys.stderr)
            return 2
        args[argv[i]] = argv[i + 1]
        i += 2
    if not args["--root"] or not args["--slug"]:
        print("next_step: usage: --root ROOT --slug SLUG [--skill DIR]", file=sys.stderr)
        return 2
    root = os.path.abspath(args["--root"])
    if not os.path.isdir(root):
        print(f"next_step: --root {root} is not a directory", file=sys.stderr)
        return 2
    if not SLUG.fullmatch(args["--slug"]):
        print(f"next_step: --slug {args['--slug']!r}: lower-case letters, digits and hyphens, at most 40",
              file=sys.stderr)
        return 2
    skill = os.path.abspath(args["--skill"] or os.path.dirname(HERE))
    task = Task(root, args["--slug"], skill)
    task.run()
    print(json.dumps(task.output(), indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
