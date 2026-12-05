#!/usr/bin/env python3
"""Say where a task stands and which steps come next; `run` also does the mechanical ones. Never decides a result.

Usage: next_step.py --root ROOT --slug SLUG [--skill DIR]
       next_step.py run --root ROOT --slug SLUG [--max 540] [--test CMD --source FILE:LINE|standard|.aas/config:N
                        [--role ROLE]] [--dependants CMD] [--setup CMD|none]
       next_step.py do journal  --root ROOT --slug SLUG <kind> <text>
       next_step.py do spec     --root ROOT --slug SLUG --json FILE [--dry-run]
       next_step.py do pieces   --root ROOT --slug SLUG
       next_step.py do ro-state --root ROOT --slug SLUG [--verdict <k>]
       next_step.py do bundle   --root ROOT --slug SLUG --agent claude|grok|antigravity
                                --station plan|review|adjudication|rebuttal|images|t3|vote-Q<n>|merge
                                (--seat a|b | --round <k>) [--suffix -retry|-retry<n>|-r<n>]
                                [--prompt FILE] [--no-tools]

ROOT is the main checkout (it owns .aas/), SLUG the task, DIR the skill whose scripts the printed commands name
(default: this script's own skill directory). It reads the journal $ROOT/.aas/tasks/<slug>.md (through _journal.py),
.aas/config, the plan files, the evidence directory $EV (preflight.json, the plan checks and rounds, every gate-*/ receipt of
the worktree's HEAD, mech-score, review-merged, ci-checks, pr-view, pr-merged, done-check, merge-verdict-r<k>), an
adopted PR's land-*.evidence/pr-<n>.json, a subtask's root journal, the run register $RUNS and the task worktree.

It prints one JSON object: {"state", "station", "tier", "land", "checklist" (the tier's step of
references/checklists.md), "independence" ({level, preflight, counted, why, config_line, merge_eligible}),
"facts" (paths, head, base sha, fingerprint, PR, budget …), "done", "next": [{"why", "cmd", "text"}],
"waiting" (runs to collect, open needs_human lines), "read" (["<file>§<heading>", …]: the sections of SKILL.md and
the references this station's steps follow)}. `next` holds the current station's steps in order; each
`cmd` is the reference text's command (`text` names it) with $SKILL, $ROOT, $WT, $EV, $G, $LOCK, $RUNS, $BASE
and $W and the <placeholders> filled where the files hold the value; what they do not hold stays as written.
A journal line's `cmd` appends it with the time; `cmd` null is the agent's work (code, a plan, a report). The
station text of SKILL.md and the references stays the rule: this is a map of it.

run       executes, in order, every printed step marked mechanical in the code (nothing left to fill, no judgement):
          journal lines through do journal's checks, the local commands, the reviewer and challenger calls through
          the preflight wrap exactly as printed (both seats started before either wait), the forge reads, push-check
          then the push and the PR, the evidence push, done_check, and the merge only on done-check.json's merge_ok;
          at station 4 the gate commands, the oracle and the mutants start together (each `start --reuse`), then
          each is collected (with --deps-from the oracle and the mutants start once the gate is collected; with a
          device or a database one after the other);
          it reads the files again after a journal line, the receipt, the mutants or a step whose values come from
          what just ran. It stops at the first step that
          is the agent's (`agent step: <why>`, exit 0), a non-zero exit (`exit <n>: <why>`, exit 1; a run the
          receipt judges goes on), a refused line (`refused: …`, exit 1), a needs_human stop (its line, exit 3),
          or when --max seconds are spent (`time: …`, exit 75: call it again; nothing is started twice, a written
          output is not redone). It prints the final JSON above plus "stopped", "ran" and "seconds". --test,
          --source, --role, --dependants and --setup fill the gate's step-7 and step-8 commands; without them a
          re-gate takes them from this task's earlier gate (a clean-env run; the dependants only for the same
          changed files). An oracle that fails or a run killed at its cap skips the mutants and goes to the
          receipt; its direct exit stops the gate.
do        one step the text prescribes, with all its checks; prints one JSON object (exit 0) or `refused: <why>`
          (exit 2); never decides a result.
  journal   checks `<kind>: <text>` against FORMS (SKILL.md's journal table, unblock.md's `unblock[T<n>]`) and
            appends it: refused are an unknown kind or form, a line break but "\\n" or a later line that would
            open or smuggle an entry, a credential or SEC-002 value, a journal not started by `session: start`, a
            second `request:` or `narrowed:`, a `state:` that is no move of the state table from the current state
            (`→ split`, `split → done`, `→ done` with open needs_human lines), a `spec:` without kind=, priority=,
            scope=, bugfix=, a `decision:` without its class and four machine fields (or a big one before its
            `vote_self:`), an `unblocked:` naming no N<k> or resuming no stop, an `expand_task:` slug of no done
            task, a lock that is not this session's, and any line while a call is in flight.
  spec      builds the derived: lines and the spec: line (SKILL.md station 0) from the JSON the agent wrote
            ($EV/spec.json: work, kind, priority, scope, base?, bugfix, continuous_deploy, request_refs?, nfr?, acs,
            not_covered?, non_goals?, from?) and the .aas/config pairs, and appends each through journal's checks.
  pieces    writes pieces 1 to 8 of the tier into $EV/bundle/ (handover.md, Evidence bundle); no journal line.
  ro-state  writes $W/io/ro_state.sh, reviewers.md step 4's listing with the real paths, and prints the before
            and after commands.
  bundle    checks the prompt build_prompt.py wrote (its blocks, spills, checkout, unused run directory, a callable
            and confined agent; --low refused), copies it into the checkout as $P and prints the exact start and
            wait commands, the nonce and, for a review, the check command.

Every invocation appends one line to $ROOT/.aas/tasks/<slug>.metrics.jsonl: {t, station, mode, executed,
agent_steps, journal_auto, read, read_bytes, secs}.

Exit codes: 0 printed; 2 bad arguments or a `do`/`run` refusal; run: also 1, 3, 75 (above).
"""
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

AGENTS = ("claude", "grok", "agy")
PROVIDER = {"claude": "anthropic", "grok": "xai", "agy": "google"}
FILE_AGENT = {"claude": "claude", "grok": "grok", "agy": "antigravity"}
# SKILL.md, config: `providers` lists who may be called (default claude, grok); Antigravity, whose web search cannot
# be turned off, is called only with the line `web_search_ok: antigravity`, and is still listed when `providers` is set.
WEB_SEARCH = {"agy"}
import _journal  # noqa: E402
PREFIXES = _journal.JOURNAL_PREFIXES
# Nothing but an optional time stamp before the prefix, at column 0 (never any first word, never indentation:
# `log: unblocked: N1 — …` inside a gate_diagnostic is no approval).
LINE = re.compile(r"^(?:" + _journal.STAMP_PATTERN + r")?(" + _journal.PREFIX_PATTERN + r")" + _journal.AFTER_PATTERN
                  + r"\s*(.*)$")
STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\S*\s+")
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
# review.md §8: the check of one review answer (station 5; `do bundle` prints it filled for its run).
CHECK_TPL = ('python3 "$SKILL/scripts/check_review.py" check --answer "$EV/review-w<wave>-r<round>-<agent>.out" '
             '--run-dir "$W/io/review-<agent>" --diff "$W/io/diff.txt" --receipt "$G/receipt.txt" --spec '
             '"$W/io/spec.txt" --request "$W/io/request.txt" --plan "$ROOT/.aas/tasks/<slug>.plan.md" '
             '--signatures "$EV/signatures.txt" --derived-signatures "$EV/signatures-derived.txt" --prompt '
             '"$W/io/review-<agent>.prompt.md" --mechanical <the `mechanical` field of mech-score.json> --ev '
             '"$EV" --repo <your worktree> --base <base sha> --head <head sha> --journal "$ROOT/.aas/tasks/<slug>.md" '
             '--model <model>{stand}{prior} > '
             '"$EV/review-w<wave>-r<round>-<agent>.check.json"; echo "exit $?"')
WAIT_SCAN = ('python3 "$SKILL/scripts/run_logged.py" wait "$G/scan-{name}" --max 540 --total 1800 --idle 1200 '
             '--touch "$LOCK"')


TIERS = ("XS", "S", "M", "L")
MANIFESTS = {"package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lockb", "pyproject.toml",
             "Pipfile", "Pipfile.lock", "poetry.lock", "uv.lock", "setup.py", "setup.cfg", "Cargo.toml", "Cargo.lock",
             "go.mod", "go.sum", "Gemfile", "Gemfile.lock", "build.gradle", "build.gradle.kts", "settings.gradle",
             "settings.gradle.kts", "pom.xml", "libs.versions.toml", "Podfile", "Podfile.lock", "Package.swift",
             "Package.resolved", "pubspec.yaml", "pubspec.lock", "composer.json", "composer.lock", "mix.exs",
             "Cartfile", "deno.json", "environment.yml", "conanfile.txt", "vcpkg.json", "packages.config"}
REF_FIELD = re.compile(r"(?<![\w.-])request_ref=([^\s|;,]*)[,;]?(?:\s+sha256=([0-9a-fA-F]{64})\b)?")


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


SPLIT_LINE = re.compile(r"([a-z0-9][a-z0-9-]{0,39})(?: after ([a-z0-9][a-z0-9-]{0,39}))? — (.+)")


def split_subtasks(lines):
    """[(sub slug, prerequisite or None, title)] of the journal's `split:` lines, in order, each slug once."""
    out, seen = [], set()
    for prefix, text in lines:
        found = SPLIT_LINE.fullmatch(text.strip()) if prefix == "split" else None
        if found and found.group(1) not in seen:
            seen.add(found.group(1))
            out.append((found.group(1), found.group(2), found.group(3).strip()))
    return out


def subtask_state(tasks, sub):
    """The newest state of the subtask journal <tasks>/<sub>.md (`new` for a journal with no state line), or None when
    it is not written yet."""
    text = _journal.read_journal(os.path.join(tasks, f"{sub}.md"))
    if text is None:
        return None
    state = "new"
    for prefix, body in journal_pairs(text):
        found = re.search(r"(?:→|->)\s*([a-z_]+)", body) if prefix == "state" else None
        if found:
            state = found.group(1)
    return state


QUEUE_SLUG = re.compile(r"land-\d{8}-\d{4}")
# handover.md, Personal data on a public repo: the visibility read, before the first push and the first pii-scan
VISIBILITY_READ = ('python3 "$SKILL/scripts/run_logged.py" run --timeout 120 --touch "$LOCK" --out '
                   '"$EV/repo-visibility.json" --err "$EV/repo-visibility.err" -- gh repo view --json visibility')
# handover.md "The evidence branch" for tier XS's $EV/bundle (receipt, oracle, mutants, checks):
# a commit of a temporary index, the previous evidence commit as parent, never forced; prints the commit.
XS_EVIDENCE_PUSH = (
    '( I=$(mktemp -d "${TMPDIR:-/tmp}/aas-evidence.XXXXXX") && echo "evidence tmp $I"\n'
    'P=$(git -C "$ROOT" ls-remote origin refs/heads/aas-evidence/<slug> | cut -f1)\n'
    'GIT_INDEX_FILE="$I/index" git -C "$ROOT" --work-tree="$EV/bundle" add -A -f .\n'
    'T=$(GIT_INDEX_FILE="$I/index" git -C "$ROOT" write-tree)\n'
    'C=$(git -C "$ROOT" commit-tree "$T" ${P:+-p} ${P:+"$P"} -m "evidence for task/<slug> at <head sha> [skip ci]")\n'
    'echo "evidence of task/<slug> at <head sha> "\n'
    'git -C "$ROOT" push origin "${C}:refs/heads/aas-evidence/<slug>" && echo "evidence commit $C" ) '
    '> "$EV/evidence-push.txt" 2>&1; s=$?; cat "$EV/evidence-push.txt"; (exit $s)')


def split_parent(tasks, slug):
    """(root slug, title) of the journal in `tasks` whose `split:` line names `slug`, or None."""
    for path in sorted(glob.glob(os.path.join(glob.escape(tasks), "*.md"))):
        root = os.path.basename(path)[:-3]
        if root == slug or not SLUG.fullmatch(root) or root.endswith((".plan", ".plan.draft")):
            continue
        for sub, _, title in split_subtasks(journal_pairs(_journal.read_journal(path) or "")):
            if sub == slug:
                return root, title
    return None


def queue_end(tasks, slug):
    """The `land_item:` result of a queue's task once its end is known (handover.md, The queue journal): `merged
    <merge sha>` when its pr-merged.json says MERGED, `stopped — <why>` when it is blocked or its session ended
    after its handover: line (stopped at its PR); None while it runs."""
    ev = os.path.join(tasks, f"{slug}.evidence")
    merged = load_json(os.path.join(ev, "pr-merged.json"))
    if isinstance(merged, dict) and str(merged.get("state", "")).upper() == "MERGED":
        oid = str((merged.get("mergeCommit") or {}).get("oid") or "") if isinstance(merged.get("mergeCommit"), dict) \
            else ""
        return "merged " + (oid[:7] or "<merge sha>")
    text = _journal.read_journal(os.path.join(tasks, f"{slug}.md"))
    if text is None:
        return None
    pairs = journal_pairs(text)
    state = subtask_state(tasks, slug)
    sessions = [t for p, t in pairs if p == "session"]
    ended = bool(sessions) and not sessions[-1].startswith("start")
    handed = [i for i, (p, _) in enumerate(pairs) if p == "handover"]
    if state == "blocked" and ended:
        why = next((t for p, t in reversed(pairs) if p == "state" and "→ blocked" in t), "")
        reason = why.split("— ", 1)[1].strip() if "— " in why else ""
        if re.fullmatch(r"code of \S+ needs approval", reason):
            return "stopped — " + reason        # handover.md's `result=stopped — code of <author> …`
        return "stopped — blocked" + (f": {reason[:80]}" if reason else "")
    if handed and ended:
        dc = load_json(os.path.join(ev, "done-check.json")) or {}
        blockers = [str(b) for b in dc.get("merge_blockers") or []] if isinstance(dc, dict) else []
        return "stopped — " + (blockers[0][:100] if blockers else "<the report's line 3>")
    return None


def journal_pairs(text):
    """(prefix, text) of each journal entry, read as _journal.journal_entries reads them (split on "\n"
    only; an entry opens at column 0 with nothing but an optional time stamp before a known prefix). A stamped line
    of no known prefix is ("?", the line) (S1: only the request check reads it). A continuation line stays in the
    text only of `request:`, `steer:` and `unblocked:` (S1: `steer: land=merge` with a next line is no land steer);
    of any other entry only its first line is kept."""
    lines = _journal.lines_of(text)
    out = []
    for i, prefix, body in _journal.journal_entries(text, with_index=True):
        if not _journal.known(prefix):
            out.append(("?", lines[i].strip()))
        elif prefix in ("request", "steer", "unblocked"):
            out.append((prefix, body))
        else:
            out.append((prefix, body.split("\n")[0].strip()))
    return out


LAND_STEER = re.compile(r"\s*land\s*=\s*(merge|pr)\b")


def land_steer(steers):
    """`merge` or `pr` from the NEWEST `steer:` entry that opens with `land=merge|pr`
    (`^\\s*land\\s*=\\s*(merge|pr)\\b`), or None when no steer is a land steer. `steers` is [(index, text)] or
    [text] in journal order. Fails closed: a newest land steer that says merge but is not exactly the bare
    one-line `land=merge` (words or a second line after it, S1) is `pr`, never merge."""
    found = None
    for item in steers:
        text = item[1] if isinstance(item, tuple) else item
        m = LAND_STEER.match(str(text or ""))
        if m:
            found = (m.group(1), str(text))
    if not found:
        return None
    if found[0] == "merge" and not re.fullmatch(r"\s*land\s*=\s*merge\s*", found[1]):
        return "pr"
    return found[0]


def docs_only(kind, tier):
    """Kind docs at tier S, which check_plan.py and gate_receipt.py give only when every changed
    file is a safe doc: a docs-only task."""
    return kind == "docs" and tier == "S"


def adopted_tier(tier, adopted, docs):
    """handover.md: an adopted PR is planned at tier M or higher; a docs-only one stays tier S."""
    return "M" if adopted and tier in ("XS", "S") and not docs else tier


def needs_guards(kind, adopted, docs):
    """gate.md step 8, "Guards are shown to run": kind refactor or config, and an adopted PR not of kind behaviour;
    Not a docs-only adopted PR, which changes no production file and so has no mutant to kill."""
    return kind in ("refactor", "config") or (adopted and kind != "behaviour" and not docs)


def git(cwd, *args):
    try:
        done = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def tree_of(wt):
    """run_logged.py's TREE of the worktree `wt`: `git write-tree` of a temporary copy of its index after `git add -A`
    (tracked and untracked files, never ignored ones); None when it cannot be computed."""
    import tempfile
    if not wt or not os.path.isdir(wt):
        return None
    index = git(wt, "rev-parse", "--path-format=absolute", "--git-path", "index")
    top = git(wt, "rev-parse", "--show-toplevel")
    if not index or not top:
        return None
    handle, tmp = tempfile.mkstemp(prefix="next_step-index.")
    os.close(handle)
    try:
        if os.path.isfile(index):
            shutil.copyfile(index, tmp)
        else:
            os.remove(tmp)
        env = dict(os.environ, GIT_INDEX_FILE=tmp)
        add = subprocess.run(["git", "-C", top, "add", "-A"], capture_output=True, text=True, env=env, timeout=120)
        if add.returncode:
            return None
        done = subprocess.run(["git", "-C", top, "write-tree"], capture_output=True, text=True, env=env, timeout=120)
        return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        for path in (tmp, tmp + ".lock"):
            if os.path.isfile(path):
                os.remove(path)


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
        text = _journal.read_journal(self.journal_path)
        self.exists = text is not None
        self.lines = journal_pairs(text or "")
        self.config = {}
        for raw in (read(os.path.join(root, ".aas", "config")) or "").splitlines():
            key, sep, value = raw.partition(":")
            if sep and re.fullmatch(r"\s*[a-z_]+\s*", key):
                self.config.setdefault(key.strip(), value.strip())
        self.done, self.next, self.waiting = [], [], []
        self.resuming = None
        # `next_step.py run`: the steps it may execute (id of the step → how), the journal line of each J() command,
        # and the values its options give (--test, --source, --role, --dependants, --setup).
        self.marks, self.jlines, self.opts = {}, {}, {}
        self.state = self.spec = self.base = self.kind = self.author = self.head = self.short = None
        self.base_sha = self.fingerprint = self.g = self.receipt = self.w = None
        self.held = None                        # collect steps held so the gate's starts run together
        self.docs_only = False
        self.number, self.head_branch, self.pr_head, self.adopted = None, f"task/{slug}", None, None
        # reviewers.md, Changing the author: after the k-th `unblocked: takeover by <agent> — approved by <human>`
        # the new author starts from a clean branch `task/<slug>-r<k+1>` in the worktree `<slug>-r<k+1>`.
        takeovers = sum(1 for p, t in self.lines if p == "unblocked" and re.match(r"takeover by \S+ — approved by ", t))
        self.attempt = f"-r{takeovers + 1}" if takeovers else ""
        if self.attempt:
            self.head_branch = f"task/{slug}{self.attempt}"
            self.wt = self.wt + self.attempt
        # Default merge: every condition of `land: merge` still applies; `land: pr` (or an unknown value) stops at the PR.
        self.land = "merge" if self.config.get("land", "merge") == "merge" else "pr"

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
        cmd = f"printf '%s %s\\n' \"$(date -u +%Y-%m-%dT%H:%MZ)\" {q(line)} >> {q(self.journal_path)}"
        self.__dict__.setdefault("jlines", {})[cmd] = line
        return cmd

    def step(self, why, cmd=None, text=None):
        self.next.append({"why": why, "cmd": cmd, "text": text})

    def mark(self, **how):
        """`run` may execute the newest step: a command or journal line with nothing left to fill. how: done (a
        path: skip when it exists), check (output → problem or None), ok (exit codes that pass), judged (the check
        or receipt reads the run's exit: go on), oracle (an oracle wait), mutant (skip after a failed oracle), stop
        (stop after it: a needs_human stop), stop_on (an exit code that is a needs_human stop), again (read the
        files again after it), fn (done in-process instead: returns the journal lines to append), after (called
        once those lines are written), note (a remark: nothing to run)."""
        self.__dict__.setdefault("marks", {})[id(self.next[-1])] = how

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
        # The newest land steer wins, so `steer: land=pr` retracts an earlier land=merge (and
        # a config `land: merge`); land=merge counts only as the bare one-line form (FORMS, S1), else it is pr.
        steer = land_steer(self.all("steer"))
        if steer:
            self.land = steer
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
        self.docs_only = docs_only(self.kind, self.tier)
        self.tier = adopted_tier(self.tier, self.adopted is not None, self.docs_only)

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
            splits = [t for p, t in journal_pairs(_journal.read_journal(journal) or "") if p == "split"]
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
            if self.author not in PROVIDER:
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
            self.waiting.append({"what": "run", "dir": work, "pid": pid, "alive": run_logged.alive(pid, work),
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
        if QUEUE_SLUG.fullmatch(self.slug):
            # A landing queue's journal (handover.md, Landing open PRs).
            self.station, self.state, self.tier = "queue", "queue", None
            self.queue()
            return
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
        if state in ("running", "gating", "review") and (not self.session_open or dead or self.resumed()):
            self.dirty_tree_steps(not self.session_open or dead)
        if state == "done":
            self.station = 8
            self.done.append("state: done")
            return
        if state == "split" or (state != "blocked" and split_subtasks(self.lines)):
            # After T4's unblock[T4] and split: lines the root waits on its subtasks.
            self.station = "split"
            self.drive_split(state)
            return
        if state == "blocked":
            self.station = "blocked"
            back = blocked_from(self.lines)
            if back and back != "blocked" and (getattr(self, "resuming", None) or resumed_since_block(self.lines)):
                # SKILL.md, States: a resume goes back to the <from> of the newest `<from> → blocked` line.
                self.step(f"the stop is resumed: back to `{back}`, the state before blocked (SKILL.md, States; "
                          "plan_approved stands)", self.J(f"state: blocked → {back} — resumed"))
                self.step("then run next_step.py again for that state's station", None)
                return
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
                self.mark()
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
            changed = None if self.merged_pr() else self.request_changed_after_review()
            if self.merged_pr():
                self.station = 8
                self.station8()
            elif changed and changed.startswith("spec:") and not self.approved():
                self.station = 1
                self.step(f"the spec changed after review ({changed}) and the plan is no longer approved: plan again "
                          "(SKILL.md, States: a new spec: line that changes an AC or the scope)",
                          self.J("state: review → ready — the spec changed after review"))
                self.station1()
            elif changed and self.gate_passed():
                self.station = 5
                self.step(f"the request changed after review ({changed}): station 5 again on the same head "
                          "(SKILL.md, States: review → gating; the receipt of an unchanged head stands, no new gate)",
                          self.J("state: review → gating — the request changed after review"))
                self.station5()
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

    def resumed(self):
        """A later session that has done no work yet: an earlier `session: start`, and after the newest one only
        session, exited, unblocked, preflight, reviewer_down/up, steer and tmp lines."""
        starts = [i for i, t in self.all("session") if t.startswith("start")]
        return len(starts) > 1 and all(p in ("session", "exited", "unblocked", "preflight", "reviewer_down",
                                              "reviewer_up", "steer", "tmp") for p, _ in self.lines[starts[-1] + 1:])

    def green_on_head(self, tree=None):
        """Every red→green test of the plan has a run_logged log on this HEAD that ran exactly its cmd, exited 0
        and printed its name: a `run` log in $EV (`run_logged: head=`, `cmd=`, `… exit=0` lines) or a started run
        the register lists (its head, cmd and exit files). With `tree`, that run's TREE (`run_logged: tree=`, or
        <run>/tree) must be `tree` too: it ran on these very file contents."""
        def norm(cmd):
            try:
                return shlex.join(shlex.split(cmd))
            except ValueError:
                return cmd.strip()
        seen = []
        for path in glob.glob(os.path.join(glob.escape(self.ev), "*.log")):
            text = read(path) or ""
            head = re.search(r"(?m)^run_logged: head=(\S+)", text)
            cmd = re.search(r"(?m)^run_logged: cmd=(.*)$", text)
            ran_on = re.search(r"(?m)^run_logged: tree=(\S+)", text)
            if tree and not (ran_on and ran_on.group(1) == tree):
                continue
            if head and cmd and head.group(1) == self.head and re.search(r"(?m)^run_logged: start=\S+ elapsed=\d+ exit=0$",
                                                                         text):
                seen.append((norm(cmd.group(1)), text))
        for raw in (read(self.runs) or "").splitlines():
            work = " ".join(raw.split(" ")[1:-1])
            if tree and (read(os.path.join(work, "tree")) or "").strip() != tree:
                continue
            if (read(os.path.join(work, "head")) or "").strip() == self.head and \
                    (read(os.path.join(work, "exit")) or "").strip() == "0":
                seen.append((norm(read(os.path.join(work, "cmd")) or ""), read(os.path.join(work, "out.log")) or ""))
        tests = self.red_tests()
        return bool(tests and self.head) and all(any(c == norm(str(t.get("cmd") or "")) and str(t["name"]) in text
                                                     for c, text in seen) for t in tests)

    def dirty_tree_steps(self, fresh):
        """SKILL.md, Resuming step 5: the task worktree is dirty on resume. In running it is committed (its paths
        named) only when green_on_head(); otherwise, and always in gating or review, it is stashed and noted. In a
        session already started (not fresh) only a tree no edit of this session touched is the last session's."""
        try:
            raw = subprocess.run(["git", "-C", self.wt, "status", "--porcelain", "-z", "-uall"], capture_output=True,
                                 text=True, timeout=60).stdout if os.path.isdir(self.wt) else ""
        except (OSError, subprocess.TimeoutExpired):
            raw = ""
        fields, paths = raw.split("\0"), []
        while fields and fields[0]:
            entry = fields.pop(0)
            paths.append(entry[3:])
            if entry[:1] in "RC" and fields:
                paths.append(fields.pop(0))     # a rename's old path follows it
        stamp = None if fresh else (self.session_starts() or [(0, None)])[-1][1]
        if stamp:                               # this session's own edits are its work, not the last session's
            import calendar
            began = calendar.timegm(time.strptime(stamp, "%Y-%m-%dT%H:%M"))
            if any(os.path.exists(os.path.join(self.wt, p)) and os.path.getmtime(os.path.join(self.wt, p)) >= began
                   for p in paths):
                return
        if not paths:
            return
        tree = tree_of(self.wt)
        if self.state == "running" and tree and self.green_on_head(tree):
            self.step("resume: the worktree is dirty and a run_logged log on this HEAD and on this very tree shows "
                      "every red→green test of the plan green: commit those paths (SKILL.md, Resuming step 5)",
                      f"cd {q(self.wt)} && git add -A -- {' '.join(q(p) for p in paths)} && git commit -m "
                      f"{q('resume: the last session work')} -m {q('Task: ' + self.slug)}")
            self.mark()
            return
        name = f"aas {self.slug} resume {self.short}"
        self.step("resume: the worktree is dirty and " + ("not every red→green test of the plan is green on this HEAD "
                  "and this tree in a run_logged log" if self.state == "running" else f"the state is {self.state}, where a dirty "
                  "tree is never committed") + ": stash it, never drop it (SKILL.md, Resuming step 5)",
                  f"cd {q(self.wt)} && git stash push -u -m {q(name)}")
        self.mark()
        self.step("note the stash", self.J(f"stashed: {name} — {len(paths)} paths, state {self.state}"))
        self.mark()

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
        self.resuming = stop
        if stop:
            self.step(f"the last session stopped on {stop}: end that stop (SKILL.md, Resuming an unfinished task, step 1)"
                      + (" once the fault is gone" if stop == "infra" else ""),
                      self.J(f"unblocked: {stop} — resumed by <agent>"))

    def ended_at_pr(self):
        """A task that stopped at its open PR: state review, a handover: line for this head, the newest session line
        `end`, the lock released (absent), and the PR not merged. That is an ending, not a session to resume."""
        if self.state != "review" or not self.head or self.session_open or not self.all("session"):
            return False
        if not self.handover_for_head() or self.merged_pr():
            return False
        if self.lines_after_handover() and not (self.dc_after_journal() and self.handover_stands(self.done_check
                                                                                                 or {})):
            return False                        # a human answered after the handover: done_check reads it again
        try:
            import lock
            record, unreadable = lock.read_lock(self.lock)
            return lock.judge(self.lock, record, unreadable, [])[0] == "absent"
        except Exception:
            return False

    def session_starts(self):
        """(index, timestamp) of each `session: start` line, the timestamp as the journal writes it (or None)."""
        out, k = [], -1
        text = _journal.read_journal(self.journal_path) or ""
        lines = _journal.lines_of(text)
        for i, prefix, body in _journal.journal_entries(text, with_index=True):
            if not _journal.known(prefix):
                continue
            k += 1
            if prefix == "session" and body.startswith("start"):
                stamp = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d)(?::\d\d)?Z\s", lines[i])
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
        # unblock.md, infra: a T5 stop, `seats: none`, or no other agent callable writes no stop line, only the
        # newest state line `<from> → blocked — infra …`.
        # A needs_human: line written after that stop is a human's item: the stop waits for it, no resume offered.
        i, text = self.newest("state")
        if text and re.match(r"[a-z]+ → blocked — infra\b", text) and not self.after(i, "unblocked", "needs_human"):
            return "infra"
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
        parent = split_parent(self.tasks, self.slug)
        if parent:
            # A subtask a root's split: line names starts with `request: subtask of <root> — <title>`.
            self.step(f"a subtask of {parent[0]} (its split: line): the request line names the root and the title "
                      "(SKILL.md journal table; the root's request: line is this task's REQUEST_REF, station 0)",
                      self.J(f"request: subtask of {parent[0]} — {parent[1]}"))
        else:
            self.step("write the request verbatim, before anything else",
                      self.J("request: <the user's request, verbatim>"))
        self.step("take the task", self.J("state: new → ready — taken"))
        self.station0()

    def station0(self):
        if not self.newest("request")[1] and self.exists:
            self.step("write the request verbatim", self.J("request: <the user's request, verbatim>"))
        pre = load_json(os.path.join(self.ev, "preflight.json"))
        if pre is not None:
            self.done.append("preflight.json")
            journal = {t for _, t in self.lines}
            digest = config_digest(pre)
            for line in (pre.get("journal") if isinstance(pre, dict) else None) or []:
                kind, _, text = str(line).partition(": ")
                if kind == "preflight" and digest and re.match(r"\S+ confined=", text) and " config=" not in text:
                    text += f" config={digest}"         # the .aas/config pins this preflight ran under
                if kind in ("preflight", "reviewer_down") and text and text not in journal:
                    self.step(f"preflight's `{kind}:` line, as it printed it", self.J(f"{kind}: {text}"))
                    self.mark()
        else:
            if not os.path.isdir(self.ev):
                # The evidence directory stands before preflight, so a failed preflight still leaves its place.
                self.step("make the evidence directory $EV", self.fill('mkdir -p "$EV"'), None)
                self.mark(done=self.ev)
            earlier = sorted((p for p in glob.glob(os.path.join(glob.escape(os.path.join(self.root, ".aas", "tasks")),
                                                                "*.evidence", "preflight.json"))
                              if os.path.realpath(os.path.dirname(p)) != os.path.realpath(self.ev)),
                             key=os.path.getmtime)
            author = {"<your agent>": FILE_AGENT.get(self.author, self.author)} if self.author else None
            base = self.preflight_base()
            if earlier:                         # reviewers.md, Preflight: --reuse the newest of this repo's tasks
                self.step("preflight: sandbox, agents, seats, reusing the newest earlier preflight.json of this repo "
                          "(its results count only from this host, under 24 hours, same versions and policy); then "
                          "one `preflight:` journal line per agent (exit 3: its needs_human: line, a stop)",
                          self.fill('python3 "$SKILL/scripts/preflight.py" check --root "$ROOT" --author <your agent> '
                                    '--out "$EV/preflight.json"' + base + ' --reuse ' + q(earlier[-1]), author), None)
            else:
                self.cmd("preflight: sandbox, agents, seats; then one `preflight:` journal line per agent (exit 3: its "
                         "needs_human: line, a stop)",
                         'python3 "$SKILL/scripts/preflight.py" check --root "$ROOT" --author <your agent> '
                         '--out "$EV/preflight.json"' + base, "reviewers.md, Preflight", author)
            self.mark(stop_on=3, again=True)
        for agent in AGENTS:
            reason = self.excluded(agent)
            if reason and not any(t.split()[:1] == [FILE_AGENT[agent]] and reason in t for _, t in self.all("reviewer_down")):
                self.step(f"{FILE_AGENT[agent]} is excluded by .aas/config: never called nor seated (SKILL.md, \"Source "
                          "leaves the machine\")", self.J(f"reviewer_down: {FILE_AGENT[agent]} — {reason}"))
                self.mark()
        slow = self.slow_test_run()
        if slow and not any(re.match(r"set gate_total_minutes:", t) for _, t in self.all("needs_human")):
            # A suite near the cap is killed at the gate (a direct exit to needs_human);
            # ask a human to raise the cap now, before implementing, not after the gate's kill.
            run, took, limit = slow
            want = min(9999, max(limit + 10, int(-(-took * 1.25 // 10)) * 10))   # gate_receipt.raise_cap's rounding
            self.step(f"the newest run of this repo's test command {run} took {took} min, over 80% of "
                      f"gate_total_minutes ({limit} min): only a human edits .aas/config — ask now, before "
                      "implementing, not after the gate kills the run (unblock.md, timeout; the receipt's own "
                      "`set gate_total_minutes:` line)",
                      self.J(f"needs_human: set gate_total_minutes: {want} in .aas/config — the test command took "
                             f"{took} of {limit} minutes ({run}), over 80%"))
            self.mark()
        spec_json = os.path.join(self.ev, "spec.json")
        data = load_json(spec_json)
        if not isinstance(data, dict):
            self.step("fix the spec (SKILL.md station 0): write $EV/spec.json, one JSON object — work, kind, priority, "
                      "scope (list of paths), base (omit: the repo's default), bugfix (true|false), continuous_deploy "
                      "(`yes (<file>)` | `no (<workflow file>|none)`), request_refs ([{file, sha256}] for each cited "
                      "document saved as $EV/request-ref-<id>.txt), nfr, acs ([{text, trace}], an AC-NFR-<AREA> as "
                      "{id, text, trace|derived}), not_covered ([{sentence, why}]), non_goals, from ({scope|priority|"
                      "kind|base: the source sentence}; a field it leaves out is `default`), ci (the station-6 `CI:` "
                      "line text: `<job> runs <command> (<workflow file on base>:<line>)` | `none — <reason>`); a bug "
                      "fix also saves the failing command and its output as $EV/repro.txt (or writes `repro: not run "
                      "— <reason>`). `next_step.py do spec` writes the derived: and spec: lines from it, the config "
                      "pairs included", None)
            if not os.path.isfile(self.draft):
                self.step("then the plan contract (plan.md §2) as the draft $ROOT/.aas/tasks/<slug>.plan.draft.md, "
                          "for the ACs above", None)
            return
        scope = data.get("scope") if isinstance(data.get("scope"), list) else str(data.get("scope") or "").split(",")
        scope = [str(p).strip() for p in scope if str(p).strip()]
        if data.get("bugfix") in (True, "y", "yes") and not os.path.isfile(os.path.join(self.ev, "repro.txt")) \
                and not self.all("repro"):
            self.step("a bug fix: save the failing command and its output as $EV/repro.txt before the spec: line (or "
                      "write `repro: not run — <reason>`; SKILL.md station 0)", None)
        if not os.path.isfile(os.path.join(self.ev, "memory-selected.txt")) and scope:
            self.cmd("read repo memory for the scope, one --scope per scope path; save the output",
                     'python3 "$SKILL/scripts/memory.py" select "$ROOT/.aas/memory.md" '
                     + " ".join("--scope " + q(p) for p in scope) + ' > "$EV/memory-selected.txt"',
                     "handover.md, Repo memory (Read)")
            self.mark(done=os.path.join(self.ev, "memory-selected.txt"))
        self.step("write the derived: lines and the spec: line from $EV/spec.json (next_step.py do spec: the config "
                  "pairs from .aas/config, every line through do journal's checks)",
                  self.fill('python3 -B "$SKILL/scripts/next_step.py" do spec --root "$ROOT" --slug <slug> --json '
                            '"$EV/spec.json"'), None)
        self.mark(fn=lambda: self.spec_from(spec_json))

    def spec_from(self, path):
        """`run`'s do spec: the derived: lines still missing, then the spec: line (spec_lines)."""
        derived, spec = spec_lines(self, load_json(path))
        return derived + [spec]

    def preflight_base(self):
        """` --base <sha>` for preflight.py check (its relax-key pins compare .aas/config with that commit): the
        derived or default base as origin knows it; "" when it does not resolve or preflight takes no --base."""
        try:
            if '"--base"' not in (read(os.path.join(self.skill, "scripts", "preflight.py")) or ""):
                return ""
        except OSError:
            return ""
        found = [t for _, t in self.all("derived") if t.startswith("base = ")]
        branch = found[-1].split()[2] if found else (self.base or default_base(self.root))
        sha = git(self.root, "rev-parse", "--verify", "-q", f"origin/{branch}^{{commit}}") or \
            git(self.root, "rev-parse", "--verify", "-q", f"{branch}^{{commit}}")
        return f" --base {sha}" if sha else ""

    def slow_test_run(self):
        """(run, minutes, gate_total_minutes) when the newest run of some test command of
        this repo took more than 80% of gate_total_minutes (default 60), else None. Read from the run registers
        $ROOT/.aas/tasks/*.runs and the gate directories $ROOT/.aas/tasks/*.evidence/gate-*/: each run directory
        cmd-<n>[-r<k>] (base-cmd-<n> too) whose `role` is test and that has an `exit` (a run killed at the cap
        included); its time is the exit file's mtime minus `started`. Per command line the newest run counts."""
        minutes = str(self.config.get("gate_total_minutes") or "60").strip()
        limit = int(minutes) if minutes.isdigit() and int(minutes) > 0 else 60
        dirs = set(glob.glob(os.path.join(glob.escape(self.tasks), "*.evidence", "gate-*", "*")))
        for register in glob.glob(os.path.join(glob.escape(self.tasks), "*.runs")):
            for raw in (read(register) or "").splitlines():
                parts = raw.split(" ")
                if len(parts) >= 3 and parts[-1].isdigit():
                    dirs.add(" ".join(parts[1:-1]))
        newest = {}
        for run in dirs:
            if not re.fullmatch(r"(?:base-)?cmd-\d+(?:-r\d+)?", os.path.basename(run)):
                continue
            if (read(os.path.join(run, "role")) or "").strip() != "test":
                continue
            try:
                started = int((read(os.path.join(run, "started")) or "").strip())
                ended = os.path.getmtime(os.path.join(run, "exit"))
            except (OSError, ValueError):
                continue
            key = read(os.path.join(run, "cmdline")) or run
            if key not in newest or started > newest[key][0]:
                newest[key] = (started, max(0.0, ended - started), run)
        slow = [(took, run) for _, took, run in newest.values() if took > 0.8 * limit * 60]
        if not slow:
            return None
        took, run = max(slow)
        return os.path.relpath(run, self.root), max(1, int(round(took / 60))), limit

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

    def approvals_voided(self):
        """How many plan_approved: lines a later spec: or narrowed: line voided."""
        return sum(1 for i, _ in self.all("plan_approved") if self.after(i, "spec", "narrowed"))

    def wave_round(self):
        """(wave, round, the newest plan_round text of that wave or None)."""
        rounds = []
        for i, text in self.all("plan_round"):
            found = re.search(r"wave=(\d+)\s+round=(\d+)", text)
            if found:
                rounds.append((i, int(found.group(1)), int(found.group(2)), text))
        if not rounds:
            # Tier XS and S write no plan_round: line. A spec:/narrowed: line after a plan_approved: opens a new wave
            # all the same (SKILL.md, States: it clears plan_approved), so no file of the old wave is read again.
            return self.approvals_voided() + 1, 1, None
        i, wave, rnd, text = rounds[-1]
        if self.after(i, "spec", "narrowed"):
            return wave + 1, 1, None
        if "result=CONVERGED" in text:
            return wave, rnd, text
        return wave, rnd + 1, text

    def ran_low(self, name, sfx, check=None):
        """True when this seat's answer came from a call at --reasoning-effort low: its check says so
        (`effort: low`, or a reason naming low effort), or a run directory of the seat recorded `--reasoning-effort`
        `low` in its cmdline."""
        check = check if isinstance(check, dict) else {}
        if str(check.get("effort") or "").lower() == "low" or re.search(
                r"\blow\b.{0,20}\beffort\b|\beffort\b.{0,20}\blow\b", json.dumps(check, ensure_ascii=False), re.I):
            return True
        if not self.w:
            return False
        for cmdline in glob.glob(os.path.join(glob.escape(os.path.join(self.w, "io")),
                                              glob.escape(f"review-{name}{sfx}") + "*", "cmdline")):
            if "--reasoning-effort\nlow\n" in (read(cmdline) or "") + "\n":
                return True
        return False

    def budget_left(self, root_journal):
        """What budget.py says of the root task (its tier's active-minute limit: XS and S 120, M 180,
        L 360, unblock.md): {tier, steps, steps_limit, active_min, limit_min, wall_h, wall_limit_h, remaining, exit};
        {"error": …} when budget.py cannot tell. Read-only: budget.py writes nothing."""
        script = os.path.join(HERE, "budget.py")
        if not (root_journal and os.path.isfile(root_journal) and os.path.isfile(script)):
            return {"error": "no root journal or no budget.py"}
        try:
            done = subprocess.run([sys.executable, "-B", script, root_journal], capture_output=True, text=True,
                                  timeout=60)
        except (OSError, subprocess.TimeoutExpired) as err:
            return {"error": f"budget.py: {err}"}
        out = {"exit": done.returncode}
        for line in done.stdout.splitlines():
            found = re.match(r"budget: steps (\d+)/(\d+), active (\d+)/(\d+) min, wall (\d+)/(\d+) h$", line)
            if found:
                out.update(steps=int(found.group(1)), steps_limit=int(found.group(2)),
                           active_min=int(found.group(3)), limit_min=int(found.group(4)),
                           wall_h=int(found.group(5)), wall_limit_h=int(found.group(6)))
            if line.startswith("remaining: "):
                out["remaining"] = line[len("remaining: "):]
            found = re.match(r"tier (XS|S|M|L|unknown) ", line)
            if found:
                out["tier"] = found.group(1)
        if "active_min" not in out:
            out["error"] = (done.stderr.strip().splitlines() or ["budget.py printed no budget line"])[-1][:200]
        return out

    def active_areas(self):
        """The plan's active risk areas exactly as gate_receipt.py reads them (Gate.declared_areas:
        a list of names, `UI: <why>` strings or {area|name|id: …} entries, or a dict; an area answered N/A is not
        active). gate_receipt.py cannot be loaded: every area a value names in any shape counts as active, so
        --proof-not-needed is never offered for a UI task."""
        plan = self.plan_json if isinstance(self.plan_json, dict) else {}
        try:
            import types
            import gate_receipt
            active, _ = gate_receipt.Gate.declared_areas(types.SimpleNamespace(plan=plan, promoted=set()))
            return {str(a).upper() for a in active}
        except Exception:                       # noqa: BLE001  (cannot tell: every named area is active)
            raw = plan.get("risk_areas") or []
            words = json.dumps(raw, ensure_ascii=False).upper()
            return set(re.findall(r"[A-Z]+", words))

    def call_effort(self):
        """reviewers.md, effort by risk: high on tier L or M, or when the plan's areas include SEC, DATA or AUTH;
        medium on XS and S without them. Never low."""
        try:                                    # check_plan.effort_needed: the one rule its check enforces
            needed = __import__("check_plan").effort_needed
        except (ImportError, AttributeError):
            needed = None
        if self.tier not in ("XS", "S"):
            return "high"
        kept = self.plan_json
        if not isinstance(kept, dict):          # station 1: the challengers read the draft's areas
            self.plan_json = self.plan_contract(self.draft)
        try:
            if needed is not None and isinstance(self.plan_json, dict):
                return needed(self.plan_json, self.tier)
            areas = self.active_areas()
        finally:
            self.plan_json = kept
        return "high" if areas & EFFORT_AREAS else "medium"

    def plan_repo_args(self):
        """The --repo and --base of the station-1 selfcheck and check, written out so both read the
        same tree: the main checkout (the root above the journal, check_plan.py's default) and the ref check_plan.py
        would pick itself (origin/<base> when it resolves there, else <base>); no --base when neither resolves, so
        check_plan.py still names that error itself."""
        out = ' --repo "$ROOT"'
        if self.base:
            for ref in (f"origin/{self.base}", self.base):
                if git(self.root, "rev-parse", "--verify", "--quiet", ref + "^{commit}"):
                    return out + " --base " + q(ref)
        return out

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
        fresh = sc and sc.get("contract_sha256") in self.contract_hashes(self.draft) and \
            self.read_this_spec(sc)
        if not fresh:
            self.cmd(f"self-check the draft, wave {wave} round {rnd}",
                     'python3 "$SKILL/scripts/check_plan.py" selfcheck "$ROOT/.aas/tasks/<slug>.plan.draft.md" '
                     '--journal "$ROOT/.aas/tasks/<slug>.md"' + self.plan_repo_args()
                     + ' > "$EV/plan-selfcheck-w<wave>-r<round>.json"',
                     "plan.md §4", {"<wave>": wave, "<round>": rnd})
            self.mark(ok=(0, 1), again=True)        # 1: a FAIL, read next
            return
        failed = {f.get("item") for f in sc.get("failed_checks", []) if isinstance(f, dict)}
        if sc.get("diff_too_large") or "diff_too_large" in failed:
            # check_plan.py selfcheck exits 2 with diff_too_large — more than 20 production
            # files planned: never planned, never reviewed; T4 at once (no challenger call).
            err = next((str(e) for e in sc.get("errors") or [] if str(e).startswith("diff_too_large")),
                       "diff_too_large: the plan changes more than 20 production files")
            self.t4_steps(err, '"$EV/plan-selfcheck-w<wave>-r<round>.json"'.replace("<wave>", str(wave)).replace(
                "<round>", str(rnd)))
            return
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

    def read_this_spec(self, data):
        """A selfcheck or round file read the journal's newest `spec:`/`narrowed:` line (its `spec_mark`,
        check_plan.spec_mark); an older one is run again after a new spec: or narrowed: line. Cannot tell
        (check_plan not importable): False, so the step is printed again."""
        try:
            import check_plan
            mark = check_plan.spec_mark(check_plan.load_journal(self.journal_path))
        except Exception:                       # noqa: BLE001
            return False
        return isinstance(data, dict) and data.get("spec_mark") == mark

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
        self.mark(fn=self.make_call_dir)
        self.step("record it", self.J("tmp: <the path it printed>"))

    def make_call_dir(self):
        """`run`'s call directory: the command above done in-process; its `tmp:` line."""
        import tempfile
        w = os.path.realpath(tempfile.mkdtemp(prefix=f"aas-{self.slug}.", dir=os.environ.get("TMPDIR") or "/tmp"))
        for sub in ("a", "b", "io"):
            os.makedirs(os.path.join(w, sub), exist_ok=True)
        return [f"tmp: {w}"]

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
        base = (self.receipt or {}).get("base") if head else (
            self.base_sha or (git(self.root, "rev-parse", f"origin/{self.base}") if self.base else None))
        if self.checkout_ready(seat, base, self.diff_head() if head else None):
            self.done.append(f"seat {seat}'s checkout of {str(base)[:7]}" + (" with the head copy" if head else ""))
            return
        self.cleanup_checkouts(f"seat {seat}'s checkout path is taken by an earlier call: remove it first "
                               "(reviewers.md, After each call)", [seat])
        self.cmd(f"the checkout of seat {seat}: a clean copy of the base" + (" with the head copy" if head else ""),
                 body, "reviewers.md, Preparing a call", {"<base sha>": base, "<head sha>": self.diff_head()})
        self.mark()

    def checkout_ready(self, seat, base, head):
        """Seat's checkout stands as this call needs it: its file list, the base at `base`, and a head copy at `head`
        exactly when `head` is given (none otherwise); a checkout made for another call differs in one of these."""
        if not (self.w and base):
            return False
        where = os.path.join(self.w, seat, "base")
        copy = os.path.join(where, ".aas", "head")
        if not os.path.isfile(os.path.join(where, ".aas", "files.txt")) or not same_commit(
                git(where, "rev-parse", "HEAD"), base):
            return False
        if head is None:
            return not os.path.exists(copy)
        return os.path.isdir(copy) and same_commit(git(copy, "rev-parse", "HEAD"), head)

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

    def request_refs(self):
        """[(block name, path)] of the spec's `request_ref=<file> sha256=<hash>` files, in
        order: REQUEST_REF, REQUEST_REF_2, … (reviewers.md step 1). The file is found where check_plan.py looks: the
        path itself when absolute, else $EV/<file>, $EV/<base name>, $ROOT/<file>; one found nowhere stays as $EV/<file>
        (build_prompt.py then refuses the missing file)."""
        out = []
        for name, _ in REF_FIELD.findall(self.spec or ""):
            if not name:
                continue
            found = [name] if os.path.isabs(name) else [os.path.join(self.ev, name),
                                                       os.path.join(self.ev, os.path.basename(name)),
                                                       os.path.join(self.root, name)]
            path = next((p for p in found if os.path.isfile(p)), found[0])
            out.append(("REQUEST_REF" if not out else f"REQUEST_REF_{len(out) + 1}", path))
        return out

    def area_evidence_files(self):
        """The prod-<AREA>-<n>.log and prod-<AREA>-unavailable.log files the receipt's `area
        evidence:` line lists (check_review.py requires an AREA_EVIDENCE block naming each; as it does, a receipt
        with no such line is read whole); [] for `none required`."""
        path = (self.receipt or {}).get("path")
        text = read(path) if path else None
        line = next((l for l in (text or "").splitlines() if l.strip().startswith("area evidence:")), text or "")
        return list(dict.fromkeys(re.findall(r"\bprod-[A-Z]+-(?:\d+|unavailable)\.log\b", line)))

    def extra_blocks(self, station):
        """The ` --block NAME=<file>` flags that add to a build_prompt.py command: every REQUEST_REF (plan and
        review), and for a review the AREA_EVIDENCE block when the receipt lists area evidence."""
        flags = "".join(f" --block {name}={self.ref_arg(path)}" for name, path in self.request_refs())
        if station == "review" and self.area_evidence_files():
            flags += ' --block AREA_EVIDENCE="$W/io/area-evidence.txt"'
        return flags

    def with_blocks(self, command, station):
        """`command` (a build_prompt.py call whose agent and seat are already filled in) with extra_blocks()
        inserted before its --spill-dir (or --out), so no later replace touches a file path."""
        flags = self.extra_blocks(station)
        if not flags:
            return command
        at = " --spill-dir" if " --spill-dir" in command else " --out"
        head, _, tail = command.partition(at)
        return head + flags + at + tail

    def check_refs(self):
        """One ` --request-ref <file>` per REQUEST_REF block, for check_review.py check."""
        return "".join(f" --request-ref {self.ref_arg(path)}" for _, path in self.request_refs())

    def ref_arg(self, path):
        """A request_ref file as the command names it: "$EV/<name>" for a file in $EV (the usual
        $EV/request-ref-<id>.txt), else the path, shell-quoted."""
        rel = os.path.relpath(os.path.realpath(path), os.path.realpath(self.ev))
        if not rel.startswith(os.pardir) and not os.path.isabs(rel) and not UNSAFE_IN_QUOTES.search(rel):
            return f'"$EV/{rel}"'
        return q(path)

    def start_wait(self, station, agent, seat, suffix=""):
        """reviewers.md step 5 for one call (a re-ask: suffix `-retry`, the same agent in a new run directory)."""
        self.run_calls(station, [(agent, seat, suffix)])

    def run_calls(self, station, calls):
        """reviewers.md step 5: start every call through preflight.py wrap, then collect them, the read-only listing
        of step 4 before the first start and after the last wait. calls: [(agent, seat, suffix)]."""
        if not calls:
            return
        names = " and ".join(FILE_AGENT[a] for a, _, _ in calls)
        verdict = re.fullmatch(r"merge-r([1-9]\d*)", station)
        self.step("write $W/io/ro_state.sh, reviewers.md step 4's listing with the real paths written in (next_step.py "
                  "do ro-state; it refuses while a call is in flight)",
                  self.fill('python3 -B "$SKILL/scripts/next_step.py" do ro-state --root "$ROOT" --slug <slug>'
                            + (f" --verdict {verdict.group(1)}" if verdict else "")), None)
        self.mark()
        self.cmd(f"the read-only listing before the {names} call" + ("s" if len(calls) > 1 else ""),
                 'sh "$W/io/ro_state.sh" > "$W/io/ro-before.txt" 2>&1', "reviewers.md, step 4")
        self.mark()
        for agent, seat, suffix in calls:
            name = FILE_AGENT[agent]
            run = {"<station>-<agent A>": f"{station}-{name}{suffix}", "<station>": station, "<agent A>": name}
            why = (f"start {name} from its checkout, confined by preflight.py wrap, with its command of `The call "
                   "commands` ($P: its prompt copy in the checkout)"
                   + ("; start every agent before collecting any" if len(calls) > 1 else ""))
            bundle = load_json(os.path.join(self.w or "", "io", f"{station}-{name}{suffix}.bundle.json"))
            if isinstance(bundle, dict) and bundle.get("start"):
                # do bundle's own start command, as it printed it (the agent's command and its effort written in)
                self.step(why, bundle["start"], "reviewers.md, step 5")
                self.mark(done=bundle.get("run_dir"))
                continue
            self.cmd(why, 'cd "$W/a/base" && python3 "$SKILL/scripts/run_logged.py" start "$W/io/<station>-<agent A>" '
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
            self.mark(judged=True)              # the check reads the answer and the run's exit (TRANSPORT)
        self.cmd("the read-only listing after " + ("them" if len(calls) > 1 else "it")
                 + "; exit 0 and no output: nothing changed",
                 'sh "$W/io/ro_state.sh" > "$W/io/ro-after.txt" 2>&1\n'
                 'diff "$W/io/ro-before.txt" "$W/io/ro-after.txt"', "reviewers.md, After each call")
        self.mark(again=True)

    def bundle_step(self, name, station, seat=None, suffix="", k=None, no_tools=False):
        """next_step.py do bundle: check the prompt and its spilled blocks against the seat's checkout, copy it as $P
        (the same bytes as the copy above) and print the exact start and wait of reviewers.md step 5."""
        where = f" --round {k}" if k else f" --seat {seat}"
        self.step(f"check {name}'s prompt and its spilled blocks against its checkout and print the exact start "
                  "command, the agent's command filled in (next_step.py do bundle; it refuses a used run directory, "
                  "a missing or changed spilled block, an agent preflight did not show callable and confined)",
                  self.fill(f'python3 -B "$SKILL/scripts/next_step.py" do bundle --root "$ROOT" --slug <slug> '
                            f'--agent {name} --station {station}{where}' + (f" --suffix {suffix}" if suffix else "")
                            + (" --no-tools" if no_tools else "")), None)
        stem = f"merge-r{k}-{name}" if k else f"{station}-{name}"
        self.mark(done=os.path.join(self.w, "io", f"{stem}{suffix}.bundle.json") if self.w else None, again=True)

    def call_dirs(self):
        """Every call directory a `tmp:` line names (aas-<slug>.*), oldest first, the current $W last."""
        out = []
        for _, text in self.all("tmp"):
            path = (text.split() or [""])[0].rstrip("/")
            if re.search(r"/aas-" + re.escape(self.slug) + r"\.[^/]+$", path) and path not in out:
                out.append(path)
        if self.w and self.w in out:
            out.remove(self.w)
            out.append(self.w)
        return out

    def cleanup_checkouts(self, why, seats=None, every_call=False):
        """reviewers.md, After each call: `git worktree remove --force` for each head copy, then each checkout, then
        prune. Only the paths that exist are named; the text gives the command in words, so `text` is null.
        every_call (station 8): the checkouts of every call directory a tmp: line names, not only $W."""
        dirs = self.call_dirs() if every_call else ([self.w] if self.w else [])
        bases = []
        for w in dirs:
            names = seats
            if names is None:                   # every seat: a, b and each verdict round's v<k>
                names = sorted(n for n in os.listdir(w) if re.fullmatch(r"a|b|v[1-9]\d*", n)) \
                    if os.path.isdir(w) else []
            bases += [os.path.join(w, seat, "base") for seat in names]
        paths = [p for p in [os.path.join(b, ".aas", "head") for b in bases] + bases if os.path.isdir(p)]
        if not paths:
            return False
        self.step(why, "\n".join([f"git -C {q(self.root)} worktree remove --force {q(p)}" for p in paths]
                                 + [f"git -C {q(self.root)} worktree prune"]), None)
        self.mark()
        return True

    def decisions_text(self):
        n = len(self.all("decision"))
        return (f"DECISIONS holds the {n} decision: line(s) (big ones with the votes, small ones question and option), "
                "as build_prompt.py decisions-block printed them" if n else
                "the task has no decision: line, so decisions.txt holds the one word `none` (decisions-block prints it)")

    def request_spec_blocks(self):
        """reviewers.md step 1: REQUEST and SPEC are built from the journal by build_prompt.py, never typed."""
        self.cmd("the REQUEST block, built from the journal (request:, steer:, unblocked: lines)",
                 'python3 "$SKILL/scripts/build_prompt.py" request-block --journal "$ROOT/.aas/tasks/<slug>.md" > '
                 '"$W/io/request.txt"', "reviewers.md step 1")
        self.mark()
        self.cmd("the SPEC block: the newest spec: line",
                 'python3 "$SKILL/scripts/build_prompt.py" spec-block --journal "$ROOT/.aas/tasks/<slug>.md" > '
                 '"$W/io/spec.txt"', "reviewers.md step 1")
        self.mark()
        # check_review.py and done_check.py bind DECISIONS to build_prompt.decisions_block of the journal.
        self.step("the DECISIONS block, built from the journal's decision: lines (never typed): "
                  + self.decisions_text(),
                  self.fill('python3 "$SKILL/scripts/build_prompt.py" decisions-block --journal '
                            '"$ROOT/.aas/tasks/<slug>.md" > "$W/io/decisions.txt"'), None)
        self.mark()

    def challenge(self, wave, rnd, agents, sc):
        tag = f"w{wave}-r{rnd}"
        merged = load_json(os.path.join(self.ev, f"plan-round-{tag}.json"))
        if merged:
            self.done.append(f"plan-round-{tag}.json {merged.get('result')}")
            if not os.path.isfile(os.path.join(self.ev, f"plan-draft-{tag}.md")):
                self.step("copy the draft the challengers saw (plan.md §7)",
                          self.fill('cp "$ROOT/.aas/tasks/<slug>.plan.draft.md" "$EV/plan-draft-w<wave>-r<round>.md"',
                                    {"<wave>": wave, "<round>": rnd}), None)
                self.mark(done=os.path.join(self.ev, f"plan-draft-{tag}.md"))
            line = merged.get("plan_round_line")
            if line and not any(t.strip() == str(line).replace("plan_round:", "").strip() for _, t in
                                self.all("plan_round")):
                self.step("write the round's plan_round line verbatim",
                          self.J(str(line) if str(line).startswith("plan_round:") else f"plan_round: {line}"))
                self.mark()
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
        budget = sc.get("read_budget_round1") if rnd == 1 else \
            (load_json(os.path.join(self.ev, f"plan-round-w{wave}-r{rnd - 1}.json")) or {}).get("read_budget_next_round")
        seats = list(zip(agents[:2], "ab"))
        ph = {"<wave>": wave, "<round>": rnd, "<round-1>": rnd - 1}
        todo = [(a, s) for a, s in seats if not os.path.isfile(
            os.path.join(self.ev, f"plan-check-{tag}-{FILE_AGENT[a]}.json"))]
        # A MALFORMED (or TRANSPORT) first answer is asked for once more, as at station 5: the
        # same prompt in a new run directory `plan-<agent>-retry`, checked into plan-check-…-<agent>-retry.json, which
        # the merge then reads (plan.md §5; check_plan.py merge refuses a MALFORMED seat not yet asked again).
        retry, used = [], {}
        for a, s in seats:
            name = FILE_AGENT[a]
            first = load_json(os.path.join(self.ev, f"plan-check-{tag}-{name}.json"))
            again = os.path.join(self.ev, f"plan-check-{tag}-{name}-retry.json")
            if os.path.isfile(again):
                self.done.append(os.path.basename(again))
                used[a] = load_json(again) or {}
                used[a]["_sfx"] = "-retry"
            elif isinstance(first, dict) and first.get("verdict") in ("MALFORMED", "TRANSPORT"):
                retry.append((a, s, first.get("verdict")))
                used[a] = {"_sfx": "-retry"}
            elif isinstance(first, dict):
                self.done.append(f"plan-check-{tag}-{name}.json {first.get('verdict')}")

        if todo or retry:
            self.call_dir()
        calls = [(a, s) for a, s in todo if not os.path.isfile(os.path.join(self.ev, f"plan-{tag}-{FILE_AGENT[a]}.out"))]
        if calls:
            self.request_spec_blocks()
            prev = os.path.join(self.ev, f"plan-round-w{wave}-r{rnd - 1}.json") if rnd > 1 else None
            listing = ("import json,sys\nd=json.load(open(sys.argv[1]))\nfor i in d.get(sys.argv[2]) or []:\n"
                       " print('- '+(json.dumps(i,ensure_ascii=False) if isinstance(i,dict) else str(i)))")
            self.step("write the block PLAN (the draft, failed_checks, open issues) under $W/io/ (reviewers.md step 1, "
                      "the block table); DECISIONS is the decisions-block output above: " + self.decisions_text(),
                      self.fill('{ cat "$ROOT/.aas/tasks/<slug>.plan.draft.md"; printf \'\\n## failed_checks\\n\'; '
                                f'python3 -c {q(listing)} "$EV/plan-selfcheck-w<wave>-r<round>.json" failed_checks; '
                                "printf '\\n## open issues of the previous round\\n'; "
                                + (f'python3 -c {q(listing)} {q(prev)} open_issues; ' if prev else "echo none; ")
                                + '} > "$W/io/plan.txt"', ph), None)
            self.mark()
        for agent, seat in calls:
            name = FILE_AGENT[agent]
            self.checkout(seat, head=False)
            self.step(f"build {name}'s prompt and copy it to $W/{seat}/base/.aas/plan-{name}.prompt.md (reviewers.md "
                      f"step 1, 3; read budget {budget or 'read_budget_next_round of the round before'})",
                      self.fill(self.with_blocks(
                          f'python3 "$SKILL/scripts/build_prompt.py" --station plan --agent {name} '
                          f'--read-budget {budget or "<n>"} --selfcheck "$EV/plan-selfcheck-w<wave>-r<round>.json" '
                          f'--block REQUEST="$W/io/request.txt" --block SPEC="$W/io/spec.txt" '
                          f'--block DECISIONS="$W/io/decisions.txt" --block PLAN="$W/io/plan.txt" --spill-dir "$W/{seat}/base/.aas/blocks" --out '
                          f'"$W/io/plan-{name}.prompt.md" && cp "$W/io/plan-{name}.prompt.md" '
                          f'"$W/{seat}/base/.aas/plan-{name}.prompt.md"', "plan"), ph), None)
            self.mark()
            self.bundle_step(name, "plan", seat)
        self.run_calls("plan", [(a, s, "") for a, s in calls])
        for agent, seat in todo:
            name = FILE_AGENT[agent]
            if (agent, seat) in calls:
                self.step(f"copy {name}'s answer untouched",
                          self.fill(f'cp "$W/io/plan-{name}/out.log" "$EV/plan-w<wave>-r<round>-{name}.out"', ph), None)
                self.mark(done=os.path.join(self.ev, f"plan-{tag}-{name}.out"))
            self.plan_check(name, rnd, ph)
        for agent, seat in seats:               # every check before a new journal line (plan.md §5)
            name = FILE_AGENT[agent]
            if (agent, seat) in todo or os.path.isfile(os.path.join(self.ev, f"plan-check-{tag}-{name}.json")):
                self.call_line("challenge", name, "<CONVERGED|REVISE|NEEDS_DECISION|MALFORMED|TRANSPORT of the check>",
                               os.path.join(self.ev, f"plan-w{wave}-r{rnd}-{name}.out"), f"plan-{name}",
                               os.path.join(self.ev, f"plan-check-{tag}-{name}.json"))
            if os.path.isfile(os.path.join(self.ev, f"plan-check-{tag}-{name}-retry.json")):
                self.call_line("challenge", name, "<CONVERGED|REVISE|NEEDS_DECISION|MALFORMED|TRANSPORT of the check>",
                               os.path.join(self.ev, f"plan-w{wave}-r{rnd}-{name}-retry.out"), f"plan-{name}-retry",
                               os.path.join(self.ev, f"plan-check-{tag}-{name}-retry.json"))
        for agent, seat, verdict in retry:
            name = FILE_AGENT[agent]
            self.step(f"{name}'s answer is {verdict}: ask once more (plan.md §5; reviewers.md, When an agent cannot be "
                      "called) — the same prompt, a new run directory plan-" + name + "-retry; the merge reads the "
                      "-retry check", None)
            if not os.path.isfile(os.path.join(self.ev, f"plan-w{wave}-r{rnd}-{name}-retry.out")):
                self.bundle_step(name, "plan", seat, suffix="-retry")
                self.run_calls("plan", [(agent, seat, "-retry")])
                self.step(f"copy {name}'s second answer untouched beside the first",
                          self.fill(f'cp "$W/io/plan-{name}-retry/out.log" '
                                    f'"$EV/plan-w<wave>-r<round>-{name}-retry.out"', ph), None)
                self.mark(done=os.path.join(self.ev, f"plan-{tag}-{name}-retry.out"))
            self.plan_check(name, rnd, ph, "-retry")
            self.call_line("challenge", name, "<CONVERGED|REVISE|NEEDS_DECISION|MALFORMED|TRANSPORT of the check>",
                           os.path.join(self.ev, f"plan-w{wave}-r{rnd}-{name}-retry.out"), f"plan-{name}-retry",
                           os.path.join(self.ev, f"plan-check-{tag}-{name}-retry.json"))
        gone = [FILE_AGENT[a] for a, data in used.items() if data.get("verdict") == "TRANSPORT"]
        if gone:
            self.step(f"{', '.join(gone)} gave no answer twice (TRANSPORT): the seat is empty — reviewers.md, When an "
                      "agent cannot be called (the other provider where it may sit, a stand-in where allowed, else "
                      "blocked, reason infra); a transport failure is not a round (plan.md §7, type 6)", None)
            return
        names = [FILE_AGENT[a] + used.get(a, {}).get("_sfx", "") for a, _ in seats]
        merge = ('python3 "$SKILL/scripts/check_plan.py" merge --selfcheck "$EV/plan-selfcheck-w<wave>-r<round>.json" '
                 '--a "$EV/plan-check-w<wave>-r<round>-<agent a>.json"')
        merge += (' --b "$EV/plan-check-w<wave>-r<round>-<agent b>.json"' if len(names) > 1 else ' --single "<reason>"')
        merge += (' --previous "$EV/plan-round-w<wave>-r<round-1>.json"' if rnd > 1 else "")
        merge += ' > "$EV/plan-round-w<wave>-r<round>.json"'
        self.cmd("merge the round" + ("" if len(names) > 1 else " with one challenger (--single: the empty seat's "
                                                                "reason)"), merge, "plan.md §6",
                 dict(ph, **{"<agent a>": names[0], "<agent b>": names[1] if len(names) > 1 else None,
                             "<reason>": self.empty_reason([a for a, _ in seats])}))
        self.mark(again=True)
        self.step("copy the draft the challengers saw (plan.md §7: the next round's plan diff is diff -u of the two "
                  "newest copies)", self.fill('cp "$ROOT/.aas/tasks/<slug>.plan.draft.md" '
                                              '"$EV/plan-draft-w<wave>-r<round>.md"', ph), None)
        self.mark(done=os.path.join(self.ev, f"plan-draft-{tag}.md"))

    def plan_check(self, name, rnd, ph, sfx=""):
        """plan.md §5: check one challenger answer (sfx `-retry`: the second answer of a MALFORMED or TRANSPORT seat,
        its own run directory, into its own -retry check file)."""
        self.cmd(f"check {name}'s " + ("second " if sfx else "") + "answer"
                 + (" (--previous: the round before)" if rnd > 1 else ""),
                 'python3 "$SKILL/scripts/check_plan.py" check "$ROOT/.aas/tasks/<slug>.plan.draft.md" --journal '
                 '"$ROOT/.aas/tasks/<slug>.md" --answer "$EV/plan-w<wave>-r<round>-<agent>.out" --run-dir '
                 '"<its run_logged.py run directory>" --prompt "$W/io/plan-' + name + '.prompt.md"'
                 + self.plan_repo_args()
                 + (' --previous "$EV/plan-round-w<wave>-r<round-1>.json"' if rnd > 1 else "")
                 + ' > "$EV/plan-check-w<wave>-r<round>-<agent>.json"', "plan.md §5",
                 dict(ph, **{"<agent>": name + sfx, "<its run_logged.py run directory>":
                             f"{self.w}/io/plan-{name}{sfx}" if self.w else None}))
        self.mark(ok=(0, 1), again=True)        # 1: MALFORMED or TRANSPORT, asked once more below

    def empty_reason(self, seated):
        """The policy reason of the one empty seat (its reviewer_down: line's text, which check_plan merge --single
        looks up), or None when no seat or more than one is empty, or the seat is empty by an outage."""
        empty = [a for a in self.others() if a not in seated]
        return self.policy_reason(empty[0]) if len(empty) == 1 else None

    def approve(self, why):
        same = os.path.isfile(self.plan) and read(self.plan) == read(self.draft)
        if not same:
            self.step(f"save the converged contract as the plan ({why}); plan.md §8",
                      f"cp {q(self.draft)} {q(self.plan)}", None)
            self.mark()
        # The summary is the plan's own `summary` (one line), never the literal `<summary>`.
        summary = " ".join(str((self.plan_contract(self.draft) or {}).get("summary") or "").split())[:160]
        why = "write plan_approved with the plan's sha256" + ("" if summary else "; <summary>: one line of what the "
                                                              "plan does")
        if same and summary:                    # the saved plan's own sha256, written in
            self.step(why, self.J(f"plan_approved: {summary} sha256={sha256(self.plan)}"))
            self.mark(again=True)
        else:
            self.step(why, f"printf '%s plan_approved: %s sha256=%s\\n' \"$(date -u +%Y-%m-%dT%H:%MZ)\" "
                           f"{q(summary or '<summary>')} "
                           f"\"$(shasum -a 256 {q(self.plan)} | cut -d' ' -f1)\" >> {q(self.journal_path)}")
        self.cmd("check the approval (exit 0: approved)",
                 'python3 "$SKILL/scripts/check_plan.py" verify-approved --journal "$ROOT/.aas/tasks/<slug>.md" --plan '
                 '"$ROOT/.aas/tasks/<slug>.plan.md"', "plan.md §8")
        self.mark()

    # ---- stations 2 and 3 ---------------------------------------------------------------------
    def station2(self):
        if self.adopted is not None and not self.adopted_runs(quiet=True) and self.untrusted_code_steps():
            return                              # no code of an untrusted author runs before both lines
        if os.path.isdir(os.path.join(self.wt, ".git")) or os.path.isfile(os.path.join(self.wt, ".git")):
            # The worktree stands (a resumed session, a stop before the first commit): never add it again.
            self.done.append(f"worktree {self.wt} exists")
        elif self.adopted is not None:
            missing = self.adopted_runs()
            if not self.head_branch or missing:
                self.step("the PR's head branch and whose code it is come from those runs only (done_check.py reads "
                          "the run directories, never a JSON file with no run behind it): run them, then next_step.py "
                          "again", None)
                return
            self.cmd("an adopted PR works on its own head branch (SKILL.md station 2)",
                     'git -C "$ROOT" fetch origin && git -C "$ROOT" worktree add "$WT" -b <head branch> '
                     'origin/<head branch>', "SKILL.md station 2")
            self.cmd("copy the git-ignored local files (exit 2: needs_human; exit 3: worktree_files: lines)",
                     'python3 -B "$SKILL/scripts/worktree_files.py" copy "$ROOT" "$WT"', "SKILL.md station 2")
        elif git(self.root, "rev-parse", "--verify", "-q", f"refs/heads/{self.head_branch}"):
            self.cmd("the worktree is gone but its branch exists: add it back (no -b), then copy the local files "
                     "and install again", 'git worktree add "$WT" task/<slug>', "SKILL.md, Resuming step 4",
                     {"<slug>": self.slug + self.attempt}, cd=self.root)
            self.cmd("copy the git-ignored local files (exit 2: needs_human; exit 3: worktree_files: lines)",
                     'python3 -B "$SKILL/scripts/worktree_files.py" copy "$ROOT" "$WT"', "SKILL.md station 2")
        else:
            self.cmd("make the worktree and branch; copy the git-ignored local files (exit 2: needs_human; exit 3: "
                     "worktree_files: lines)",
                     'git fetch origin\ngit worktree add "$WT" -b task/<slug> origin/<base>\n'
                     'python3 -B "$SKILL/scripts/worktree_files.py" copy "$ROOT" "$WT"', "SKILL.md station 2",
                     {"<slug>": self.slug + self.attempt} if self.attempt else None, cd=self.root)
            self.mark(again=True)
            if self.attempt:
                self.done.append(f"a change of author: a clean branch {self.head_branch} off the base, no code of the "
                                 "old branch (reviewers.md, Changing the author)")
        manifests = self.manifests()
        if os.path.isdir(self.wt) and not manifests:
            self.done.append("no dependency manifest in the worktree: nothing to install (SKILL.md station 2)")
            return
        self.step("install the dependencies in the worktree: the stack's frozen command that runs no package scripts, "
                  "through run_logged.py run --clean-env (SKILL.md station 2; the form of gate.md step 8)"
                  + (f" — manifests: {', '.join(manifests[:6])}" if manifests else ""),
                  self.fill('(cd "$WT" && python3 "$SKILL/scripts/run_logged.py" run --timeout 1800 --clean-env --touch '
                            '"$LOCK" -- <the frozen install of SKILL.md station 2>)'), None)

    def manifests(self):
        """The tracked dependency manifests and lockfiles of the worktree (SKILL.md station 2's install reads them)."""
        names = (git(self.wt, "ls-files") or "") if os.path.isdir(self.wt) else ""
        return [p for p in names.splitlines() if os.path.basename(p) in MANIFESTS
                or re.fullmatch(r"requirements[\w.-]*\.txt", os.path.basename(p))]

    def untrusted_code_steps(self):
        """An adopted PR whose author is neither the gh user nor a bot of `trusted_authors:`
        (honoured only in the .aas/config preflight.py read) runs no code here (install, gate, oracle) before BOTH
        human lines: `unblocked: N<k> — approved by <human>` closing `needs_human: run code of PR #<n> by <author> —
        not a trusted author`, and `unblocked: run code of PR #<n> by <author> — approved by <human>`. The rule is
        done_check.adopted_pr's own (called here, so the two never disagree); when it is met this prints nothing
        and returns False. Otherwise it prints the needs_human line (once), both exact lines to obtain, and the stop
        (`→ blocked — code of <author> needs approval`, which the queue reads as `stopped — code of <author> needs
        approval`), and returns True. done_check cannot be loaded, or the author cannot be read: treated as
        untrusted (fail closed)."""
        n = re.fullmatch(r"pr-(\d+)", self.slug).group(1)
        login = (self.adopted or {}).get("author") if isinstance(self.adopted, dict) else None
        login = login.get("login") if isinstance(login, dict) else None
        try:
            import done_check as dc
            text = dc.read_journal(self.journal_path)
            journal = dc.journal_of(text)
            config = dc.config_of(self.journal_path, self.root)
            if dc.config_trust(self.journal_path, self.root, self.ev, self.root, None, None) is not None:
                config = {k: v for k, v in config.items() if k != "trusted_authors"}
            items = dc.adopted_pr(self.journal_path, journal, self.ev, config, self.root, self.g)
            numbered, _, _ = dc.needs_human_lines(journal)
            approval = dc.s1_predicate("is_approval")
        except Exception as err:                # noqa: BLE001  (cannot tell whose code it is: ask)
            items, numbered, journal = [f"done_check.py cannot judge the author ({err})"], [], []
            approval = lambda t: False          # noqa: E731
        if not items:
            self.done.append(f"PR #{n}'s code may run here (its author is the gh user, a trusted bot, or both "
                             "approval lines are in the journal)")
            return False
        who = login if isinstance(login, str) and login.strip() else "<author>"
        asked = re.compile(rf"^run code of PR #{n} by {re.escape(who)}(?:\s|$)", re.I)
        line = next((x for x in numbered if asked.match(x["text"])), None)
        direct = re.compile(rf"^run code of PR #{n} by {re.escape(who)} — ", re.I)
        has_direct = any(p == "unblocked" and direct.match(t) and approval(t) for p, t in journal)
        closed = bool(line and line["closed_by"] is not None and approval(line["closed_by"]))
        if closed and has_direct:
            # both lines exist but done_check does not count them (written after the code first ran): say so, never
            # loop on asking for them again; done_check keeps the item and the report stays NOT DONE.
            self.step(f"the code of PR #{n} ran before both approvals counted (done_check.py: {items[0][:200]}); the "
                      "report is NOT DONE on that item — say so in section 5 and go on", None)
            return False
        nid = line["id"] if line else f"N{len(numbered) + 1}"
        if not line:
            self.step(f"PR #{n} is by {who}, neither the gh user nor a bot of trusted_authors: (handover.md, Whose code "
                      "runs here): ask before any of its code runs (install, gate, oracle)",
                      self.J(f"needs_human: run code of PR #{n} by {who} — not a trusted author"))
        for text, held in ((f"unblocked: {nid} — approved by <human>",
                            closed),
                           (f"unblocked: run code of PR #{n} by {who} — approved by <human>", has_direct)):
            if not held:
                self.step(f"needs_human: obtain this line from a human (both lines are needed, one alone does not count "
                          f"— done_check.py); write it only with the human's name once they approve, "
                          f"{'the id of the line above' if not line else 'it closes ' + nid}", self.J(text))
        state = "running" if self.state in (None, "new", "ready") else self.state   # after `ready → running` (run())
        if state != "blocked":
            self.step("stop at this PR until the human answers; the queue goes on with its next PR (handover.md)",
                      self.J(f"state: {state} → blocked — code of {who} needs approval"))
        return True

    def adopted_runs(self, quiet=False):
        """handover.md, PR → task: the run_logged.py runs of `gh pr view <n> --json …,author` ($LEV/pr-<n>.run) and
        `gh api user` ($LEV/gh-user.run) in the queue's evidence directory $LEV, each collected and its out.log copied
        to $LEV/pr-<n>.json and $LEV/gh-user.json. Prints the steps of each one missing; returns how many are.
        quiet: count only, print and record nothing."""
        if quiet:
            n = re.fullmatch(r"pr-(\d+)", self.slug).group(1)
            levs = sorted(glob.glob(os.path.join(glob.escape(self.tasks), "land-*.evidence")))
            with_pr = [d for d in levs if os.path.isfile(os.path.join(d, f"pr-{n}.json"))]
            lev = (with_pr or levs or [None])[-1]
            return sum(1 for name in (f"pr-{n}", "gh-user")
                       if not (lev and os.path.isfile(os.path.join(lev, f"{name}.run", "exit"))
                               and os.path.isfile(os.path.join(lev, f"{name}.json"))))
        n = re.fullmatch(r"pr-(\d+)", self.slug).group(1)
        levs = sorted(glob.glob(os.path.join(glob.escape(self.tasks), "land-*.evidence")))
        with_pr = [d for d in levs if os.path.isfile(os.path.join(d, f"pr-{n}.json"))]
        lev = (with_pr or levs or [None])[-1]
        runs = ((f"pr-{n}", f"gh pr view {n} --json number,title,body,state,headRefName,headRefOid,baseRefName,"
                            "isCrossRepository,closingIssuesReferences,author", 120),
                ("gh-user", "gh api user", 120))
        missing = 0
        for name, gh, limit in runs:
            if lev and os.path.isfile(os.path.join(lev, f"{name}.run", "exit")) and \
                    os.path.isfile(os.path.join(lev, f"{name}.json")):
                self.done.append(f"{name}.run")
                continue
            missing += 1
            if lev:
                run, err, out = (q(os.path.join(lev, f"{name}{ext}")) for ext in (".run", ".err", ".json"))
                log = q(os.path.join(lev, f"{name}.run", "out.log"))
            else:
                run, err, out, log = (self.fill(f'"$ROOT/.aas/tasks/land-<YYYYMMDD-HHMM>.evidence/{name}{ext}"')
                                      for ext in (".run", ".err", ".json", ".run/out.log"))
            if not (lev and os.path.isdir(os.path.join(lev, f"{name}.run"))):     # a started run is only waited on
                self.step(f"{name}: `{gh}` through run_logged.py in the queue's evidence directory $LEV (handover.md, "
                          "PR → task)", f'python3 {q(os.path.join(self.skill, "scripts", "run_logged.py"))} start '
                                        f'{run} --err {err} -- {gh}', None)
            self.step("collect it (repeat while it exits 75), then copy its out.log beside it as the JSON the other "
                      "steps read", f'python3 {q(os.path.join(self.skill, "scripts", "run_logged.py"))} wait {run} '
                                    f'--max {limit} && cp {log} {out}', None)
        return missing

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
            self.mark()
        else:
            self.done.append("snapshot")
        if self.adopted is not None:
            # Its existing commits stand for station 3; the oracle proves the red tests red on the base.
            if not any(t.split()[:2] == ["adopted", self.head] for _, t in self.all("red_seen")):
                self.step("an adopted PR's commits stand for station 3 (handover.md, Landing open PRs); after a new "
                          "commit write the line again with the new head", self.J(f"red_seen: adopted {self.head}"))
                self.mark()
            else:
                self.done.append(f"red_seen adopted {self.head}")
            self.step("make the smallest fix, see each red test green, commit explicit paths with `Task: "
                      f"{self.slug}`, write root_cause: for a bug", None)
            self.step("go to the gate", self.J("state: running → gating — <head sha> committed"))
            return
        # Only this wave's red runs count (gate_receipt.py reads red_seen: after the newest plan_approved: too).
        seen = {t.split()[0] for _, _, t in self.after(i, "red_seen") if t.split()}
        since = self.line_time(i)
        red = []
        for test in self.red_tests():
            name = str(test["name"])
            safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)
            if name in seen:
                self.done.append(f"red_seen {name}")
                continue
            got = self.red_log(test, safe, since)
            if got:                             # the red run is logged: its line is written from the log
                self.step(f"record {name}'s red run before the first production commit (from "
                          f"$EV/red-{safe}.log: its head and exit)", self.J(f"red_seen: {name} {got[0]} exit {got[1]}"))
                self.mark()
                continue
            red.append(name)
            self.step(f"write the red test {name}, run the plan entry's cmd exactly, at the commit red_seen: will "
                      f"name, and see it red for the planned reason ({test.get('red_signal')}); SKILL.md station 3 "
                      "(`run` writes its red_seen: line from this log)",
                      f"cd {q(self.wt)} && python3 {q(os.path.join(self.skill, 'scripts', 'run_logged.py'))} run "
                      f"--clean-env --touch {q(self.lock)} -- {test.get('cmd') or '<cmd>'} > "
                      f"{q(os.path.join(self.ev, f'red-{safe}.log'))} 2>&1", None)
        fixed = not red and self.head and self.base_sha and self.head != self.base_sha and not self.dirty()
        bug = self.pairs.get("bugfix") == "y" and not self.after(i, "root_cause")
        if not fixed or bug:
            self.step("make the smallest fix, see each red test green, commit explicit paths with `Task: "
                      f"{self.slug}`" + (", write root_cause: (a bug fix)" if self.pairs.get("bugfix") == "y" else "")
                      + "; `run` then logs each red→green test green and goes to the gate", None)
            return
        self.done.append(f"fix committed on {self.short}")
        for test in self.red_tests():
            safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(test["name"]))
            self.step(f"see {test['name']} green, logged: a resume commits a dirty tree only when such logs on its "
                      "HEAD show every red→green test green (SKILL.md, Resuming step 5)",
                      f"cd {q(self.wt)} && python3 {q(os.path.join(self.skill, 'scripts', 'run_logged.py'))} run "
                      f"--clean-env --touch {q(self.lock)} -- {test.get('cmd') or '<cmd>'} > "
                      f"{q(os.path.join(self.ev, f'green-{safe}.log'))} 2>&1", None)
            self.mark()
        self.step("go to the gate", self.J(f"state: running → gating — {self.head} committed"))
        self.mark()

    def line_time(self, index):
        """The epoch of the journal entry at `index` (its minute stamp), or 0."""
        text = _journal.read_journal(self.journal_path) or ""
        lines = _journal.lines_of(text)
        k = -1
        for at, prefix, _ in _journal.journal_entries(text, with_index=True):
            if not _journal.known(prefix):
                continue
            k += 1
            if k == index:
                found = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d)", lines[at])
                if found:
                    import calendar
                    return calendar.timegm(time.strptime(found.group(1), "%Y-%m-%dT%H:%M"))
        return 0

    def red_log(self, test, safe, since):
        """(head, exit) of $EV/red-<test>.log when it is a run_logged.py run log of the plan entry's cmd written
        since the newest plan_approved: line, at a head in this worktree, with a non-zero exit; else None."""
        path = os.path.join(self.ev, f"red-{safe}.log")
        if not os.path.isfile(path) or os.path.getmtime(path) < since:
            return None
        text = read(path) or ""
        heads = re.findall(r"^run_logged: head=([0-9a-f]{7,40})\b", text, re.M)
        cmds = re.findall(r"^run_logged: cmd=(.*)$", text, re.M)
        codes = re.findall(r"^run_logged: start=\S+ elapsed=\d+ exit=(-?\d+)\s*$", text, re.M)
        if not (heads and cmds and codes) or int(codes[-1]) == 0:
            return None
        try:
            import gate_receipt
            argv = gate_receipt.command_argv
        except Exception:                       # noqa: BLE001
            argv = str.split
        cmd = re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), cmds[-1])
        if argv(cmd) != argv(str(test.get("cmd") or "")) or git(self.wt, "cat-file", "-e", heads[-1] + "^{commit}") is None:
            return None
        return heads[-1], int(codes[-1])

    def dirty(self):
        """The task worktree has a change git status shows (an untracked file included)."""
        out = git(self.wt, "status", "--porcelain") if os.path.isdir(self.wt) else None
        return out is None or bool(out.strip())

    # ---- stations 4 and 5 ---------------------------------------------------------------------
    def gate_passed(self):
        r = self.receipt
        return bool(r and (r.get("result") == "CLEAR" or (r.get("result") == "BLOCKED" and r.get("waiting_only"))))

    def gate_mode(self):
        # Under land: merge only a tier that can merge (M, L) needs the full run the merge checks; XS and S never merge.
        cfg_full = (self.land == "merge" and self.tier in ("M", "L")) or self.tier == "L" \
            or any(t.startswith("none") for _, t in self.all("CI"))
        return "full" if cfg_full else "scoped"

    def production_paths(self):
        return [str(p) for p in (self.plan_json or {}).get("production_paths") or [] if isinstance(p, str)]

    def deps_from(self):
        """` --deps-from "$WT"` for the oracle and both mutate modes once a `needs_human: run the
        install with package scripts …` line is closed by a human approval (is_approval on its newest closing): the
        oracle worktrees then link the dependency dirs the human installed in $WT (oracle.py records it on
        oracle.txt). Otherwise "" (the oracle installs with --setup, no package scripts). Numbering and the approval
        test are done_check's and build_prompt's; either missing: "" (no flag, the stricter run)."""
        try:
            import done_check
            lines, _, _ = done_check.needs_human_lines(self.lines)
            approval = done_check.s1_predicate("is_approval")
        except Exception:                       # noqa: BLE001
            return ""
        asked = re.compile(done_check.NEVER_AUTO["install"]) if isinstance(getattr(done_check, "NEVER_AUTO", None),
                                                                           dict) and "install" in done_check.NEVER_AUTO \
            else re.compile(r"run the install with package scripts\s")
        closed = any(asked.match(line["text"]) and line["closed_by"] is not None and approval(line["closed_by"])
                     for line in lines)
        return ' --deps-from "$WT"' if closed else ""

    def gate_commands(self):
        """Every command this gate is known to run: the approved plan's red→green and guard `cmd`s,
        each `gate_cmd:` line of .aas/config, and the cmdline of each run directory already in $G (cmd-<n>,
        base-cmd-<n>, dependants, a -r<k> rerun), as shell strings."""
        out = []
        for t in (self.plan_json or {}).get("red_green_tests") or []:
            if isinstance(t, dict) and isinstance(t.get("cmd"), str) and t["cmd"].strip():
                out.append(t["cmd"])
        for raw in (read(os.path.join(self.root, ".aas", "config")) or "").splitlines():
            found = re.match(r"^\s*gate_cmd\s*:\s*(\S.*?)\s*$", raw)
            if found:
                out.append(found.group(1).replace("`", ""))
        out += [c for _, _, _, c in self.gate_inputs().get("cmds") or []]
        if self.g:
            for path in sorted(glob.glob(os.path.join(glob.escape(self.g), "*", "cmdline"))):
                if re.fullmatch(r"(?:base-)?cmd-\d+(?:-r\d+)?|dependants(?:-r\d+)?",
                                os.path.basename(os.path.dirname(path))):
                    args = [re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), line)
                            for line in (read(path) or "").splitlines()]
                    if args:
                        out.append(" ".join(q(a) for a in args))
        return out

    def gate_files(self):
        """The repo scripts the gate commands run, by gate_receipt.py's own rule
        (Gate.script_paths: the executable of each shell segment, a script after sh/bash/python/node…, the Makefile
        of `make`), each a path on the base or HEAD of the worktree; sorted, [] when there is none. gate_receipt.py
        cannot be loaded: the Makefile when a command starts with make, and each path-like first word or script
        argument that exists in the worktree (the same shape, so --gate-file is never left out where it applies)."""
        revs = [r for r in (self.base_sha, self.head) if r]
        where = self.wt if os.path.isdir(self.wt) else self.root

        def exists(path, revs_=None):
            if not revs:
                return os.path.isfile(os.path.join(where, path))
            return any(subprocess.run(["git", "-C", where, "cat-file", "-e", f"{rev}:{path}"],
                                      capture_output=True).returncode == 0 for rev in (revs_ or revs))
        found = set()
        try:
            import types
            import gate_receipt
            probe = types.SimpleNamespace(exists=exists)
            for cmd in self.gate_commands():
                found |= gate_receipt.Gate.script_paths(probe, cmd)
        except Exception:                       # noqa: BLE001  (the same shape, read here)
            import shlex
            for cmd in self.gate_commands():
                try:
                    argv = shlex.split(cmd)
                except ValueError:
                    continue
                for seg in [argv] + [shlex.split(s) for s in re.split(r"&&|\|\||;|\|", cmd) if s.strip()][1:]:
                    seg = [a for a in seg if not re.match(r"^\w+=", a)] or seg
                    if seg and os.path.basename(seg[0]) in ("make", "gmake"):
                        found |= {m for m in ("GNUmakefile", "makefile", "Makefile") if exists(m)}
                    elif seg and len(seg) > 1 and os.path.basename(seg[0]) in ("sh", "bash", "python", "python3",
                                                                                 "node", "ruby", "perl"):
                        found |= {os.path.normpath(seg[1])} if exists(os.path.normpath(seg[1])) else set()
                    elif seg and "/" in seg[0] and exists(os.path.normpath(seg[0])):
                        found.add(os.path.normpath(seg[0]))
        return sorted(found)

    def receipt_needs_human(self):
        """receipt.json's asks when it belongs to this receipt.txt (its `receipt_sha256`), as (direct, handover)
        lists of `needs_human: …` lines: `direct_exit` stops the gate (a run killed at its cap: unblock.md, timeout),
        `handover` is written and the gate goes on (a pre-existing store fix). A receipt.json with only the combined
        `needs_human` list: a pre-existing store fix is a handover line, every other line a stop."""
        path = (self.receipt or {}).get("path")
        data = load_json(os.path.join(os.path.dirname(path), "receipt.json")) if path else None
        if not isinstance(data, dict):
            return [], []
        try:
            with open(path, "rb") as handle:
                if hashlib.sha256(handle.read()).hexdigest() != data.get("receipt_sha256"):
                    return [], []
        except OSError:
            return [], []

        def asks(value):
            return [x for x in value if isinstance(x, str) and x.startswith("needs_human: ")] \
                if isinstance(value, list) else []
        split = data.get("needs_human") if isinstance(data.get("needs_human"), dict) else data
        if "direct_exit" in split or "handover" in split:
            return asks(split.get("direct_exit")), asks(split.get("handover"))
        both = asks(data.get("needs_human"))
        handover = [x for x in both if x.startswith("needs_human: fix pre-existing store issue ")]
        return [x for x in both if x not in handover], handover

    def cap_kills(self):
        """The direct timeout exit of an oracle or mutation run of this gate (the newest rerun of each) killed at a
        cap: oracle.py's `timeout cap: <run> killed at <N>s — needs_human: <ask>` line, or exit 124 (its own cap or
        run_logged.py's --total): its needs_human: line, never the ladder (unblock.md)."""
        newest = {}
        for path in glob.glob(os.path.join(glob.escape(self.g or "/nonexistent"), "*", "cmdline")):
            name = os.path.basename(os.path.dirname(path))
            found = re.fullmatch(r"(oracle|mutation-(?:auto|AC-\d+))(?:-r(\d+))?", name)
            if found and int(found.group(2) or 1) >= newest.get(found.group(1), (0, ""))[0]:
                newest[found.group(1)] = (int(found.group(2) or 1), name)
        out = []
        for base, (_, name) in sorted(newest.items()):
            run = os.path.join(self.g, name)
            cap = re.findall(r"(?m)^timeout cap: (.+?) — (needs_human: \S.*?)\s*$", read(os.path.join(run, "out.log")) or "")
            if cap:                             # gate_receipt.py's direct_exit wording, so each line is written once
                out.append(f"{cap[-1][1]} — {cap[-1][0]}")
            elif "124" in ((read(os.path.join(run, "killed")) or "").strip(), (read(os.path.join(run, "exit")) or "").strip()):
                label = re.sub(r"^mutation-(AC-\d+)$", r"mutation run for \1", base)
                out.append(f"needs_human: raise the cap or split the suite — {label} was killed at the 3600 s wait cap "
                           "(exit 124)")
        return out

    def direct_stop(self, direct):
        """unblock.md, class `timeout`: a direct exit, never the ladder: each line once, then the stop."""
        asked = {t for _, t in self.all("needs_human")}
        for line in direct:
            if line[len("needs_human: "):] not in asked:
                self.step("the gate asks for a direct exit (unblock.md, timeout): write its line", self.J(line))
                self.mark()
        self.step("stop: only a human raises a cap or splits the suite; gate again once the line is closed",
                  None if self.state == "blocked" else self.J(f"state: {self.state or 'gating'} → blocked — needs_human"))
        if self.state != "blocked":
            self.mark(stop=direct[0])

    def receipt_steps(self):
        """Once the receipt is written: its gate: line (filled from it) and its handover needs_human lines, each
        once; returns the direct-exit lines (receipt.json, else this gate's cap kills)."""
        r = self.receipt
        if not any(same_commit((re.search(r"head=(\S+)", t) or [None, None])[1], self.head) for _, t in self.all("gate")):
            self.step("write the gate line, from the receipt",
                      self.J(f"gate: {r['result']} head={self.head} mode={r.get('mode') or self.gate_mode()} — receipt "
                             f"{r['path']}"))
            self.mark()
        direct, handover = self.receipt_needs_human()
        asked = {t for _, t in self.all("needs_human")}
        for line in handover:
            if line[len("needs_human: "):] not in asked:
                self.step("the receipt hands this to a human and the gate goes on (store.md §2): write its line",
                          self.J(line))
                self.mark()
        return direct or self.cap_kills()

    def earlier_gate(self):
        """The newest gate directory of this task other than this one with a receipt, or None."""
        ev = getattr(self, "ev", None)
        found = [(os.path.getmtime(p), os.path.dirname(p)) for p in
                 glob.glob(os.path.join(glob.escape(ev), "gate-*", "receipt.txt")) if os.path.dirname(p) != self.g] \
            if ev else []
        return max(found)[1] if found else None

    @staticmethod
    def newest_run(gate, base):
        """The newest run directory `<base>` or `<base>-r<k>` under gate, or None."""
        runs = [(int(m.group(1) or 1), d) for d in glob.glob(os.path.join(glob.escape(gate), base + "*"))
                for m in [re.fullmatch(re.escape(base) + r"(?:-r(\d+))?", os.path.basename(d))] if m]
        return max(runs)[1] if runs else None

    @staticmethod
    def run_command(run):
        """(role, source, command) of a run directory that ran with a clean environment, passed no variable and
        linked no path (its command shell-quoted from cmdline); else None."""
        env, home = (read(os.path.join(run, "env")) or "").strip(), (read(os.path.join(run, "home")) or "")
        argv = [re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), line)
                for line in (read(os.path.join(run, "cmdline")) or "").splitlines()]
        if env != "run_logged: env=clean passed=none" or not home.startswith("private allowed=none ") or not argv:
            return None
        return ((read(os.path.join(run, "role")) or "").strip() or None,
                (read(os.path.join(run, "source")) or "").strip() or None, " ".join(q(a) for a in argv))

    def gate_inputs(self):
        """What step 7 and 8 run, from `run`'s options, else from this task's earlier gate: {"cmds": [(n, role,
        source, command)], "dependants": command, "setup": command or "none"}; a value neither gives is absent.
        An earlier gate counts for the commands only with a clean environment and no passed variable; for the
        dependants only when the diff names the same files as the earlier gate's head."""
        out, opts = {}, getattr(self, "opts", {})
        prev = self.earlier_gate()
        if opts.get("--test"):
            out["cmds"] = [(1, opts.get("--role") or "test", opts["--source"], opts["--test"])]
        elif prev:
            cmds = []
            for n in sorted({int(m.group(1)) for d in glob.glob(os.path.join(glob.escape(prev), "cmd-*"))
                             for m in [re.fullmatch(r"cmd-(\d+)(?:-r\d+)?", os.path.basename(d))] if m}):
                got = self.run_command(self.newest_run(prev, f"cmd-{n}"))
                if not got or not got[0] or not got[1]:
                    cmds = []
                    break
                cmds.append((n,) + got)
            if cmds:
                out["cmds"] = cmds
        if opts.get("--dependants"):
            out["dependants"] = opts["--dependants"]
        elif prev and self.newest_run(prev, "dependants") and self.base_sha:
            old = Task.read_receipt(os.path.join(prev, "receipt.txt")) or {}
            got = self.run_command(self.newest_run(prev, "dependants"))
            names = [git(self.wt, "diff", "--name-only", self.base_sha, h) for h in (old.get("head"), self.head)]
            if got and old.get("head") and names[0] is not None and names[0] == names[1]:
                out["dependants"] = got[2]
        if opts.get("--setup"):
            out["setup"] = opts["--setup"]
        elif prev and os.path.isfile(os.path.join(prev, "ORACLE.json")):
            setup = (load_json(os.path.join(prev, "ORACLE.json")) or {}).get("setup")
            out["setup"] = setup if isinstance(setup, str) and setup.strip() else "none"
        return out

    def run_pair(self, why, name, command, text, wait_args, start_flags="", **how):
        """The start of one run directory $G/<name> (filled, the command written as given, --reuse: a finished run
        of the register with the same command, head, tree and environment is copied, nothing runs) and its collect
        step; both marked for `run` (the collect step judged: the receipt reads the run's exit). While
        self.held is a list the collect step waits there, so the starts before flush_waits() run together."""
        start = self.fill(f'python3 "$SKILL/scripts/run_logged.py" start "$G/{name}" --register "$RUNS" --reuse'
                          f'{start_flags} --clean-env --') + " " + command
        rundir = os.path.join(self.g, name) if self.g else None
        self.step(why, f"cd {q(self.wt)} && " + start, text)
        self.mark(done=rundir, **dict(how, again=False))

        def collect():
            self.cmd("collect it: repeat while it exits 75", f'python3 "$SKILL/scripts/run_logged.py" wait "$G/{name}" ' + wait_args + ' --touch "$LOCK"', text)
            self.mark(judged=True, rundir=rundir, **how)
        if self.held is not None:
            self.held.append(collect)
        else:
            collect()

    def flush_waits(self):
        """The collect steps held since the starts, in the order of the starts; then no more holding."""
        held, self.held = self.held or [], None
        for collect in held:
            collect()

    def concurrent_gate(self, deps):
        """gate.md step 7 and 8 started together: "both" (the gate commands, the oracle and the mutants), "after-gate"
        (with --deps-from the oracle worktrees link $WT's dependency dirs, so they start once the gate commands are
        collected) or "serial" (a device or a database: a .maestro test in the plan or ORACLE.json, a device runner, or
        the DATA area). The receipt counts the mutants only with red_green=proven, whenever they started."""
        texts = [json.dumps((self.plan_json or {}).get("red_green_tests") or [])]
        if self.g:
            texts.append(read(os.path.join(self.g, "ORACLE.json")) or "")
        if "DATA" in self.active_areas() or re.search(r"\.maestro|\bmaestro\b|\badb\b|\bsimctl\b|emulator",
                                                      " ".join(texts)):
            return "serial"
        return "after-gate" if deps else "both"

    def area_logs_missing(self, areas):
        """The areas with no $EV/prod-<AREA>-<n>.log newer than this gate's static.txt (gate_receipt.py ignores an
        older one); every area while static.txt is not written."""
        static = os.path.join(self.g or "", "static.txt")
        if not os.path.isfile(static):
            return list(areas)
        since = os.path.getmtime(static)
        return [a for a in areas if not any(os.path.getmtime(p) > since for p in glob.glob(
            os.path.join(glob.escape(self.ev), f"prod-{a}-*.log")))]

    def ac_patch_needed(self):
        """True unless $EV/mutation-auto.json is of this head and every red→green AC and every changed production
        file it lists has a killed mutant (gate.md step 8: only then is no mutation-AC-<n> patch needed)."""
        data = load_json(os.path.join(self.ev, "mutation-auto.json"))
        if not isinstance(data, dict) or not same_commit(data.get("head"), self.head):
            return True
        per_ac, per_file = data.get("per_ac") or {}, data.get("per_file") or {}
        acs = {str(t.get("ac_ref")) for t in self.red_tests()}
        return not per_file or any(not per_ac.get(a) for a in acs) or any(
            not isinstance(v, dict) or not v.get("killed") for v in per_file.values())

    def dep_steps(self):
        """gate.md step 7, Dependency audit: the DEP runs of gate_receipt.dep_commands for the manifests and
        lockfiles the diff changes, each a run_logged.py run --clean-env on HEAD in the worktree (step 10's form)
        into $EV/<log>, or the file it names written with its text; after this gate's static.txt (an older log is
        ignored), so a log newer than static.txt is not made again."""
        if not (self.wt and self.base_sha and os.path.isdir(self.wt)):
            return
        try:
            dep_commands = __import__("gate_receipt").dep_commands
        except (ImportError, AttributeError):
            return
        paths = (git(self.wt, "diff", "--name-only", self.base_sha, "HEAD") or "").splitlines()
        static = os.path.join(self.g or "", "static.txt")
        for entry in dep_commands(self.wt, paths) if paths else []:
            log = os.path.join(self.ev, entry["log"])
            if self.g and os.path.isfile(log) and os.path.isfile(static) and \
                    os.path.getmtime(log) > os.path.getmtime(static):
                self.done.append(f"{entry['log']} (this gate)")
                continue
            if entry.get("argv"):
                where = q(os.path.join(self.wt, entry.get("cwd") or ""))
                self.step(f"step 7: {entry.get('text')} (gate.md, Dependency audit; exit 127: no tool, a reason that "
                          "waits for a human)",
                          f"cd {where} && " + self.fill('python3 "$SKILL/scripts/run_logged.py" run --timeout 1800 '
                                                         '--idle 1200 --clean-env --touch "$LOCK" -- ')
                          + " ".join(q(a) for a in entry["argv"]) + f" > {q(log)} 2>&1", None)
                self.mark(judged=True)          # the receipt reads the log, its exit included
            else:
                text = str(entry.get("text") or "")
                self.step(f"step 7: {entry['log']}: {text}", f"printf '%s\\n' {q(text)} > {q(log)}", None)
                self.mark()

    def station4(self):
        if self.receipt and self.receipt.get("result"):
            self.done.append(f"receipt {self.receipt['result']} on {self.short}")
            direct = self.receipt_steps()
            if direct:
                self.direct_stop(direct)
                return
            b = self.budget()
            self.cmd("the budget of the root task, its subtasks included, and the failure's digest; exit 1: the budget "
                     "is spent, 3: the same failure 3 times in a row",
                     'python3 -B "$SKILL/scripts/budget.py" "$ROOT/.aas/tasks/<slug>.md" --gate-dir "$G"',
                     "unblock.md, Budget of a root task", {"<slug>": b["root"]})
            self.mark()
            self.step(f"the gate is {self.receipt['result']}: unblock.md (T1 classify), fix, commit, gate again",
                      None)
            if self.state == "gating":
                # Back to running for the fix (SKILL.md, States: gating → running), so the `running → gating` line
                # after the new commit is a move of the table.
                self.step("the fix is station 3's work: the state goes back to running first",
                          self.J(f"state: gating → running — gate {self.receipt['result']} on {self.short}"))
            return
        if self.cap_kills():                    # an oracle or mutation run killed at its cap: stop before the receipt
            self.direct_stop(self.cap_kills())
            return
        mode, prod = self.gate_mode(), self.production_paths()
        given = self.gate_inputs()
        pp = "".join(f" --production-path {q(p)}" for p in prod)
        areas = sorted(a for a in self.active_areas() if a != "UI")
        self.cmd("gate on a clean, committed tree: `git status --porcelain` must print nothing",
                 'cd "$WT"\nBASE=$(git -C "$WT" merge-base origin/<base> HEAD)\ngit status --porcelain\n'
                 'G="$EV/gate-$(git rev-parse --short HEAD)"\nmkdir -p "$G"', "gate.md, Before you start")
        self.mark(check="empty")
        self.cmd("step 1: the approved plan's self-check; it must PASS",
                 'python3 "$SKILL/scripts/check_plan.py" selfcheck "$ROOT/.aas/tasks/<slug>.plan.md" --journal '
                 '"$ROOT/.aas/tasks/<slug>.md" --repo "$ROOT" --base "$BASE"'
                 # as gate_receipt.py runs it; an adopted PR's head as a sha (HEAD of $ROOT is not it)
                 + (" --head <head sha>" if self.adopted is not None else ""), "gate.md step 1")
        self.mark()
        self.cmd("step 1: hidden files", "git ls-files -v | grep -E '^[a-zS] '", "gate.md step 1", cd=True)
        self.mark(ok=(0, 1), check="empty")
        self.cmd("step 2: what the diff touches", 'git diff --name-status -M "$BASE" HEAD', "gate.md step 2", cd=True)
        self.mark()
        # --journal lets DATA-002 read the task's expand_task: entries; gate_receipt.py runs static_check.py again
        # with the same journal, so a static.txt made without it would not match.
        self.cmd("step 3: static checks" + (" (--production-path from the plan)" if prod else "")
                 + "; --journal for DATA-002's expand_task: lines",
                 'python3 "$SKILL/scripts/static_check.py" "$BASE" HEAD --repo "$WT"' + pp
                 + ' --journal "$ROOT/.aas/tasks/<slug>.md" > "$G/static.txt"; '
                 'echo "exit $?" >> "$G/static.txt"', "gate.md step 3", cd=True)
        self.mark(done=os.path.join(self.g, "static.txt") if self.g else None)
        self.dep_steps()
        missing = self.area_logs_missing(areas) if areas and (self.all("gate") or self.all("audit_rework")) else []
        if missing:
            # gate_receipt.py ignores a prod-<AREA>-<n>.log older than this gate's static.txt (the receipt lists it as
            # `earlier gate's area logs (ignored)`; with only such logs the area is BLOCKED).
            self.step("after a rework the area evidence is written again: for " + ", ".join(missing) + ", fresh "
                      "$EV/prod-<AREA>-<n>.log files (production.md) after this gate's static checks (step 3); a "
                      "prod-<AREA>-<n>.log older than this gate's static.txt is ignored, and with only such logs the "
                      "area is `BLOCKED: prod: evidence missing`", None)
        for binary, start in SCANNERS:
            if shutil.which(binary):
                name = start.split('"$G/scan-')[1].split('"')[0]
                self.cmd(f"step 3: the secret scanner {name} (installed here)", start, "gate.md step 3", cd=True)
                self.mark(done=os.path.join(self.g, f"scan-{name}") if self.g else None)
                self.cmd(f"collect {name}: repeat while it exits 75", WAIT_SCAN.format(name=name), "gate.md step 3")
                self.mark(judged=True)
        # --gate-file only for the scripts this repo's gate commands are known to run (filled in), none at all when
        # there are none; a script missed here is still the receipt's `gate file not declared`.
        gate_files = self.gate_files()
        gf = "".join(f" --gate-file {q(p)}" for p in gate_files)
        self.cmd("step 4: locked files; " + (f"--gate-file for each script a gate command runs ({', '.join(gate_files)}: "
                                             "the plan's commands, gate_cmd: lines and this gate's cmd-<n> runs)"
                                             if gate_files else "no gate command runs a script of this repo as far "
                                             "as the plan, gate_cmd: lines and runs show (no --gate-file)")
                 + "; a step-7 command that runs another repo script (`make` → Makefile, `sh scripts/ci.sh`) adds "
                 "`--gate-file <path>` here and on the receipt (gate_receipt.py: `gate file not declared`)",
                 'python3 "$SKILL/scripts/locked_files.py" "$BASE" HEAD --repo "$WT"' + gf + pp
                 + ' > "$G/locked.txt"; echo "exit $?" >> "$G/locked.txt"', "gate.md step 4", cd=True)
        self.mark()
        store = ('{ echo \'$ store_check.py --repo . --scoped-base <base sha>\'; python3 "$SKILL/scripts/store_check.py" '
                 '--repo . --scoped-base "$BASE"; echo "exit $?"; } > "$G/store.txt" 2>&1')
        if mode == "full":
            store = store.replace(" --scoped-base <base sha>", "").replace(' --scoped-base "$BASE"', "")
        self.cmd(f"step 5: store rules ({mode} mode)", store, "gate.md step 5", cd=True)
        self.mark()
        ui = self.tier != "S" and "UI" in self.active_areas()
        self.step("step 6: proof (UI captures and measures, ui.md) when the plan has the area UI; step 7: each command "
                  "of the base's sources, one run directory $G/cmd-<n> each (the commands below, per command)", None)
        if not ui:
            self.mark(note=True)
        # gate.md step 8, "Guards are shown to run": kind refactor or config, and an adopted PR not of kind behaviour.
        guard = needs_guards(self.kind, self.adopted is not None, self.docs_only)
        together = self.concurrent_gate(self.deps_from())
        if together != "serial":
            self.held = []                      # every start first, then the collect steps (flush_waits)
        if self.tier != "S" and mode == "scoped":
            # gate.md step 7, "What tests of the changed area means": the dependant set runs as $G/dependants unless
            # the test command computes it itself; a scoped receipt without it is UNVERIFIED.
            why = ("step 7, scoped mode: the dependants of the changed code, unless the test command computes them "
                   "itself (--findRelatedTests, vitest related, nx affected, a ...[origin/<base>] filter); the "
                   "scoped test command must then run every test file its output names (gate.md, the per-stack "
                   "table; a command whose ||, ;, & or |& hides its exit code is UNVERIFIED)")
            if given.get("dependants"):
                self.run_pair(why, "dependants", given["dependants"], None, "--max 540 --total 3600 --idle 1200")
            else:
                self.step(why, self.fill('(cd "$WT" && python3 "$SKILL/scripts/run_logged.py" start "$G/dependants" '
                                         '--register "$RUNS" --reuse --clean-env -- <the stack\'s dependants '
                                         'command>)'), None)
                collect = lambda: self.step("collect it: repeat while it exits 75", self.fill(  # noqa: E731
                    'python3 "$SKILL/scripts/run_logged.py" wait "$G/dependants" --max 540 --total 3600 --idle 1200 '
                    '--touch "$LOCK"'), None)
                if self.held is not None:
                    self.held.append(collect)
                else:
                    collect()
            guards = {t["name"] for t in self.guard_tests()}
            files = sorted({str(t.get("test_path")) for t in (self.plan_json or {}).get("red_green_tests") or []
                            if isinstance(t, dict) and t.get("name") in guards and t.get("test_path")})
            if guards:
                self.step("the scoped test command also runs the plan's existing_unchanged and guard tests"
                          + (f" (their files: {', '.join(files)})" if files else "") + ", verbose enough to print "
                          "each passing test's name (pytest -v, python -m unittest -v, go test -v, jest --verbose), "
                          "or the receipt cannot find them green on HEAD (gate.md step 7)", None)
                self.mark(note=True)
        # Mode full has no docs fast path, so a tier S gate in mode full runs the suite too (gate_receipt.py:
        # `UNVERIFIED: no test command is configured for mode full` without it). Scoped tier S keeps no step 7.
        if self.tier != "S" or mode == "full":
            why = ("step 7: one command of the base (role and source: FILE:LINE, `standard` for the stack's default "
                   "runner, or `.aas/config:<n>` for a gate_cmd: line); kind refactor or config: the plan's "
                   "existing_unchanged tests in a verbose run that names each passing test (pytest -v, unittest -v, "
                   "go test -v, jest --verbose); the test count is the runner's summary or the run's JUnit XML report "
                   "inside its run directory (step 10's --junit), else TAP with a 1..<n> plan, else the human's "
                   "count_pattern: of .aas/config" + (
                       "; mode full: run each test and full-lint command exactly as its source line gives it, with "
                       "no path, filter or test selection (only verbose, cache-bust, no-color, report-file, coverage "
                       "or whole-tree flags), no NAME=value the source does not set, and no --pass-env of a variable "
                       "a runner reads options or a selection from (PYTEST_ADDOPTS, GOFLAGS, GTEST_FILTER, *_OPTS…) "
                       "nor of any variable the Makefile or other source file reads: a filtered run is not a full run "
                       "(UNVERIFIED); its source is a CI workflow's line (.github/workflows/*, .gitlab-ci.yml…), a "
                       "gate_cmd: line of .aas/config or `standard` (a Makefile, package.json or other target only "
                       "when the approved plan's test cmd is that very line with a selection after it); start it at "
                       "the worktree's top (cd \"$WT\", never a subdirectory); Go: `go test ./...`; optionally the "
                       "same command on a base worktree as $G/base-cmd-<n>, so the receipt compares the counts"
                       if mode == "full" else ""))
            # gate.md step 7: --total is gate_total_minutes × 60 (SKILL.md config, default 60).
            minutes = str(self.config.get("gate_total_minutes") or "60").strip()
            total = int(minutes) * 60 if minutes.isdigit() and int(minutes) > 0 else 3600
            for n, role, source, command in given.get("cmds") or []:
                self.run_pair(why, f"cmd-{n}", command, "gate.md step 7", f"--max 540 --total {total} --idle 1200",
                              f" --role {q(role)} --source {q(source)}")
            if not given.get("cmds"):
                self.cmd(why, 'python3 "$SKILL/scripts/run_logged.py" start "$G/cmd-1" --register "$RUNS" --reuse '
                         '--role <role> --source <FILE:LINE> --clean-env -- <command…>', "gate.md step 7", cd=True)
                collect = lambda: self.cmd(  # noqa: E731
                    "collect it: repeat while it exits 75", 'python3 "$SKILL/scripts/run_logged.py" wait  "$G/cmd-1" '
                    '--max 540 --total ' + str(total) + ' --idle 1200 --touch "$LOCK"', "gate.md step 7")
                if self.held is not None:
                    self.held.append(collect)
                else:
                    collect()
        if together == "after-gate":
            self.flush_waits()                  # --deps-from: the gate commands are collected first
            self.held = []
        if self.tier != "S" or guard:
            setup = given.get("setup")
            self.cmd("step 8: ORACLE.json from the approved plan (--setup: the frozen install of station 2)",
                     'python3 "$SKILL/scripts/check_plan.py" oracle-spec "$ROOT/.aas/tasks/<slug>.plan.md" --journal '
                     '"$ROOT/.aas/tasks/<slug>.md" --timeout 600' + (
                         "" if setup == "none" else " --setup " + (q(setup) if setup else '"<setup command>"'))
                     + ' > "$G/ORACLE.json.tmp" && mv "$G/ORACLE.json.tmp" "$G/ORACLE.json"', "gate.md step 8", cd=True)
            if setup:
                self.mark(done=os.path.join(self.g, "ORACLE.json") if self.g else None)
        # gate.md step 8: for kind refactor or config the oracle is not started (oracle-spec and mutate --auto --tests
        # only; the receipt says `oracle: skipped (no behaviour change claimed)`).
        deps = self.deps_from()
        if self.tier != "S" and self.kind not in ("refactor", "config"):
            compile_red = "warn" if self.config.get("oracle_compile_red") == "warn" else "block"
            # --rerun flaky only when this gate's mutation-auto of this head has a non-empty baseline_green, the
            # second green HEAD run the receipt then matches; otherwise the default second run (always)
            mutated = load_json(os.path.join(self.ev, "mutation-auto.json"))
            rerun = " --rerun flaky" if (
                (guard or self.tier == "L" or (self.tier in ("M", "XS") and self.kind == "behaviour"))
                and isinstance(mutated, dict) and same_commit(mutated.get("head"), self.head)
                and mutated.get("baseline_green")) else ""
            self.run_pair("step 8: the oracle", "oracle", self.fill(
                'python3 "$SKILL/scripts/oracle.py" "$BASE" --spec "$G/ORACLE.json" --compile-red ' + compile_red
                + rerun + deps), "gate.md step 8", "--max 540 --total 3600 --idle 900", oracle=True)
        if guard:
            guards = self.guard_tests()
            self.step("step 8: $G/guard-tests.json, the plan's guard and existing_unchanged tests as {name, cmd} with "
                      "the plan's cmd (a pinned characterization guard: the command of its char-<n>-head run); gate.md "
                      "step 8, Guards are shown to run" + ("" if guards else " — the plan names none: add a guard "
                                                           "(a characterization test) to the plan first"),
                      f"printf '%s\\n' {q(json.dumps(guards))} > {q(os.path.join(self.g, 'guard-tests.json'))}"
                      if guards and self.g else None)
            if guards and self.g:
                self.mark(done=os.path.join(self.g, "guard-tests.json"))
            self.run_pair("step 8: the mechanical mutants with the guard tests: every changed production file with a "
                          "mutant needs a kill (kind refactor or config, adopted PR)", "mutation-auto", self.fill(
                              'python3 "$SKILL/scripts/oracle.py" mutate --auto --base "$BASE" --spec "$G/ORACLE.json" '
                              '--tests "$G/guard-tests.json" --out "$EV/mutation-auto.json"' + deps), "gate.md step 8",
                          "--max 540 --total 3600 --idle 900", mutant=True)
        elif self.tier == "L" or (self.tier in ("M", "XS") and self.kind == "behaviour"):
            # gate.md step 8, Mutation check: tier XS of kind behaviour runs the same call and is held to the per-AC
            # rule of tier M and to the per-file rule.
            self.run_pair("step 8: the mechanical mutants, after red_green=proven (tier M behaviour, L; tier XS "
                          "behaviour too): every red→green AC kills a mutant, else its own killing mutation-AC-<n> "
                          "patch; tier XS behaviour also needs a kill in every changed production file that has a "
                          "mutant; kind behaviour: a changed production file with no mechanical mutant needs a killed "
                          "mutant in it or a killing AC patch that changes it, and a file whose added lines return a "
                          "value a killed return mutant or a killing patch that changes that return", "mutation-auto",
                          self.fill('python3 "$SKILL/scripts/oracle.py" mutate --auto --base "$BASE" --spec '
                                    '"$G/ORACLE.json" --out "$EV/mutation-auto.json"' + deps), "gate.md step 8",
                          "--max 540 --total 3600 --idle 900", mutant=True, again=True)
            self.flush_waits()
            self.step("step 8, only for an AC that killed no auto mutant, a changed production file with no mutant, "
                      "or a return value with no killed return mutant: write one mutation of a line this task added "
                      "or changed as $EV/mutation-AC-<n>.diff (git diff against HEAD) and run it, then its wait "
                      "(--max 540 --total 3600 --idle 900); it must exit 0 with `mutation: AC-<n> killed by <test>`",
                      self.fill('python3 "$SKILL/scripts/run_logged.py" start "$G/mutation-AC-<n>" --register "$RUNS" '
                                '--clean-env -- python3 "$SKILL/scripts/oracle.py" mutate --base "$BASE" --spec '
                                '"$G/ORACLE.json" --ac AC-<n> --patch "$EV/mutation-AC-<n>.diff"' + deps), "gate.md step 8")
            if not self.ac_patch_needed():
                self.mark(note=True)
        self.flush_waits()                      # every run collected before the receipt
        proof = self.tier != "S" and "UI" not in self.active_areas()
        self.cmd(f"step 10: the receipt ({mode} mode); the same --gate-file list as step 4; --source only "
                 "for a run directory that does not record its own (run_logged.py start --source, step 7), else "
                 "leave it out; --runs-register: every run the register lists must still exist" + (
                     "; --proof-not-needed \"no UI area\": the plan has no UI area (the receipt checks it)"
                     if proof else ""),
                 'python3 "$SKILL/scripts/gate_receipt.py" "$G" --repo "$WT" --base "$BASE" --journal '
                 '"$ROOT/.aas/tasks/<slug>.md" --plan "$ROOT/.aas/tasks/<slug>.plan.md" --mode <scoped|full> --runs "$G" '
                 + gf.lstrip(" ") + (" " if gf else "") +
                 '--runs-register "$RUNS"' + (' --proof-not-needed "no UI area"' if proof else ""),
                 "gate.md step 10", {"<scoped|full>": mode}, cd=True)
        self.mark(ok=(0, 1), again=True)                # 1: a receipt BLOCKED or UNVERIFIED, read next
        self.step("gate.md step 10's optional flags: only for a run directory that records no source of its own, "
                  "one `--source <FILE:LINE | standard | .aas/config:<n>>` per such source line; `--junit "
                  "cmd-<n>=<path>` for a test run whose count is its JUnit XML report inside its run directory "
                  "(written by that run; a failed case is BLOCKED); `--coverage \"<n>% of changed lines (<tool>)\"` "
                  "only when a coverage tool's own line in a cmd-<n> log gives that number (measured or nothing)",
                  "[--source <FILE:LINE | standard | .aas/config:<n>>]… [--junit cmd-<n>=<path>]… "
                  "[--coverage \"<n>% of changed lines (<tool>)\"]", None)
        self.mark(note=True)
        self.step("write the gate line", self.J(f"gate: <CLEAR|BLOCKED|UNVERIFIED> head={self.head} mode={mode} — "
                                                "<reason>"))

    def review_round(self):
        """(plan wave, review round): the first review is round 1, each rework after the approval adds one, and so
        does a request change after a review (S1: that review's answers stay as they are; the new one is a new
        round, so no evidence file is overwritten)."""
        wave = None
        for _, text in self.all("plan_round"):
            found = re.search(r"wave=(\d+)", text)
            if found:
                wave = int(found.group(1))
        if wave is None:                        # tier XS or S: the wave of the approved plan (wave_round)
            wave = self.approvals_voided() + 1
        i, _ = self.newest("plan_approved")
        rnd, reviewed = 1, False
        for _, prefix, text in self.after(i, *PREFIXES, "?"):
            if prefix == "audit_rework":
                rnd, reviewed = rnd + 1, False
            elif prefix == "review" or (prefix == "call" and text.startswith("review ")):
                reviewed = True
            elif reviewed and self.changes_request(prefix, text):
                rnd, reviewed = rnd + 1, False
        return wave, rnd

    @staticmethod
    def changes_request(prefix, text):
        """S1 (build_prompt.request_changing, shared with done_check.py): a `spec:` line, a `request:` line, a
        `steer:` other than `land=`, an `unblocked:` that is no approval or resume. Unknown: it changes it.
        A `root_cause:` line after a seat's review call makes that
        seat stale as well — the review is asked again in a new round, as the bug fix it is (ROOT-CAUSE)."""
        if prefix in ("spec", "narrowed", "root_cause"):
            return True
        try:
            import build_prompt
            if prefix == "?":                   # a stamped line next_step does not know: build_prompt decides
                return build_prompt.request_changing(text)
            return build_prompt.request_changing((prefix, text))
        except Exception:                       # noqa: BLE001  (cannot tell: treat it as a change, never as none)
            return prefix in ("request", "steer", "unblocked", "?")

    def review_start(self):
        """S1, the same rule as done_check.py: the line index where the newest review began, the EARLIEST of the
        seats' newest `call: review …` lines (of the newest wave and round their answer files name, when they name
        one); with no call line, the newest `review:` line; None before any review."""
        calls = []
        for i, text in self.all("call"):
            if not text.startswith("review "):
                continue
            parts = text.split()
            found = re.search(r"review-w(\d+)-r(\d+)-", text)
            calls.append((i, parts[1] if len(parts) > 1 else "", (int(found.group(1)), int(found.group(2)))
                          if found else None))
        if calls:
            named = [c[2] for c in calls if c[2] is not None]
            if named:
                calls = [c for c in calls if c[2] == max(named)]
            newest = {}
            for i, agent, _ in calls:
                newest[agent] = max(i, newest.get(agent, i))
            return min(newest.values())
        reviews = [i for i, _ in self.all("review")]
        return max(reviews) if reviews else None

    def request_changed_after_review(self):
        """S1: the first line after the newest review began (review_start) that changes the request the
        reviewers saw, as `<prefix>: <text>`; None when there is none or no review yet."""
        start = Task.review_start(self)
        if start is None:
            return None
        for _, prefix, text in self.after(start, *PREFIXES, "?"):
            if self.changes_request(prefix, text):
                return f"{prefix}: {text[:100]}"
        return None

    def station5(self):
        self.done.append(f"gate {self.receipt['result']} on {self.short}")
        self.receipt_steps()
        mech = load_json(os.path.join(self.ev, "mech-score.json"))
        light = self.tier in ("XS", "S")        # review.md §9: `effective` is read on M and L only (no mech score)
        if mech is None and not light:
            self.cmd("the mechanical score", 'python3 "$SKILL/scripts/mech_score.py" --static "$G/static.txt" '
                     '--receipt "$G/receipt.txt" > "$EV/mech-score.json"; echo "exit $?"', "review.md §2")
            self.mark()
        merged = self.merged
        if merged and not self.merged_current(merged, *self.review_round()):
            # A review-merged.json of an earlier round (its check files) is no result of this one.
            self.done.append("review-merged.json is of an earlier review round: not read")
            merged = None
        changed = self.request_changed_after_review()
        if changed and merged and same_commit(merged.get("head"), self.pr_head) and merged.get("diff") == self.bind_diff():
            self.step(f"the request changed after review ({changed}): the reviewers did not see it, so this review "
                      "does not count; review again in a new round (S1, done_check.py refuses it otherwise)", None)
            merged = None
        if merged and same_commit(merged.get("head"), self.pr_head) and merged.get("diff") == self.bind_diff():
            self.done.append(f"review-merged.json {merged.get('result')}")
            result = str(merged.get("result"))
            if result in PASSING or result == "REWORK":
                self.merged_lines(merged)
            if result in PASSING:
                self.step("the review passed on this diff: open the PR (station 6)",
                          self.J("state: gating → review — review " + result))
                self.mark()
            elif result == "REWORK" and any(str(n).startswith("spec drift after the one re-plan")
                                            for n in merged.get("needs_human") or []):
                # review.md §11: SPEC-DRIFT again after the one re-plan is a question for a human, not a re-plan
                self.step("SPEC-DRIFT again after the one re-plan: its needs_human: line above is the question; stop "
                          "(review.md §11; station 0 resumes with the answer)",
                          self.J("state: gating → blocked — needs_human"))
                self.mark(stop="needs_human: spec drift after the one re-plan (review-merged.json)")
            elif result == "REWORK":
                wave, rnd = self.review_round()
                copy = f"$EV/review-merged-w{wave}-r{rnd}.json"
                self.step("keep this round's result: the next round's --previous (review.md §10)",
                          self.fill(f'cp "$EV/review-merged.json" "{copy}"'), None)
                self.mark(done=self.fill(copy))
                last_review = max([i for i, _ in self.all("review")] or [-1])
                if self.after(last_review, "audit_rework"):
                    self.done.append("audit_rework: lines of this round")
                else:
                    self.step("number the findings sent to rework as this prints them, this round's file last "
                              "(review.md §11)", self.fill('python3 "$SKILL/scripts/check_review.py" prior-findings'
                                                           + self.previous_args(self.previous_files() + [copy])), None)
                    self.mark()
                    self.step("write them", self.J("audit_rework: F<n> <P0|P1|P2> <category> <path:line> <problem> …"))
                self.step("rework (review.md §11): fix, commit, gate again",
                          self.J("state: gating → running — review REWORK"))
                self.mark()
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
                self.mark(note=True)            # the steps below seat it
            elif why:
                alone = why
                self.step(f"seat b is empty by policy ({label}: {why}) and no stand-in may sit: the review runs with "
                          "one independent reviewer (reviewers.md, One independent reviewer); its PASS opens the PR "
                          "with `needs_human: review the diff — only <agent> reviewed it (<reason>)`", None)
                self.mark(note=True)            # the merge writes that needs_human: entry (merged_lines)
            elif other is None:
                self.step("seat b cannot be filled: every provider but one wrote this task (done_check.py's author "
                          "set) and no stand-in may sit; reviewers.md, Who may be called: stop and say so",
                          self.J("needs_human: review the diff — no second independent reviewer (every other provider "
                                 "wrote this task)"))
                self.step("then the stop", self.J(f"state: {self.state or 'gating'} → blocked — needs_human"))
                return
            else:
                self.step(f"{label} is down and no stand-in may sit: retry it (reviewers.md, When an agent cannot be "
                          "called); still down → state blocked, reason infra",
                          self.J(f"needs_human: restore {label}"))
                self.step("then, still down, the stop", self.J(f"state: {self.state or 'gating'} → blocked — infra"))
                return
        wave, rnd = self.review_round()
        if self.diff_too_large_step(wave, rnd):
            return
        if self.pairs.get("bugfix") == "y" and not self.all("root_cause"):
            # A bug fix writes its root_cause: line before the review call (ROOT-CAUSE reads it; one
            # written after a seat's call makes the seat stale and the review runs again).
            self.step("a bug fix (bugfix=y): write the underlying cause before any review call (SKILL.md journal "
                      "table; review.md ROOT-CAUSE)", self.J("root_cause: <the underlying cause>"))
        outside = self.files_outside_plan()
        if outside == []:
            self.done.append("every file of the diff is in the plan's files_to_change: no SCOPE-HARD item (review.md §2)")
        else:
            self.step("compare the diff with the plan's files_to_change and scope (review.md §2)"
                      + (f": not in the plan — {', '.join(outside[:8])}" if outside else "") + "; a SCOPE-HARD item "
                      "goes back to rework at once, without a reviewer", None)
        self.signatures_step()
        self.call_dir()
        if (self.receipt or {}).get("trial_of"):
            self.cmd("the numbered diff of the trial merge the receipt gated: its base and head (check_review.py "
                     "compares it with that range)", 'git -C "$WT" diff <receipt base> <receipt head> | python3 '
                     '"$SKILL/scripts/numbered_diff.py" > "$W/io/diff.txt"', "reviewers.md step 2")
        else:
            self.cmd("the numbered diff", 'git -C "$WT" diff <base sha from the gate receipt> HEAD | python3 '
                     '"$SKILL/scripts/numbered_diff.py" > "$W/io/diff.txt"', "reviewers.md step 2")
        self.mark()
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
        check_tpl = CHECK_TPL.replace(" --mechanical <the `mechanical` field of mech-score.json>", "") if light \
            else CHECK_TPL
        # From review round 2 on (review.md §8): the PRIOR_FINDINGS block, one --previous per rework, --prior-findings.
        prior = self.previous_files() if rnd > 1 else []                # a round from a request change has none
        sfx = f"-r{rnd}" if rnd > 1 else ""     # later rounds: their own run directories and prompts, nothing overwritten
        if sfx:
            build = build.replace('review-grok.prompt.md"', f'review-grok{sfx}.prompt.md"')
            check_tpl = check_tpl.replace('"$W/io/review-<agent>" ', f'"$W/io/review-<agent>{sfx}" ').replace(
                '"$W/io/review-<agent>.prompt.md"', f'"$W/io/review-<agent>{sfx}.prompt.md"')
        prior_flags = self.prior_flags(rnd)
        if prior:
            build = build.replace(' --block DIFF="$W/io/diff.txt"',
                                  ' --block DIFF="$W/io/diff.txt" --block PRIOR_FINDINGS="$W/io/prior-findings.txt"')
        refs = self.check_refs()                # one --request-ref per REQUEST_REF block sent
        checks, calls, todo, transport, failed = [], [], [], [], []
        for agent, seat in seats:
            name = FILE_AGENT[agent]
            check = os.path.join(self.ev, f"review-w{wave}-r{rnd}-{name}.check.json")
            cph = dict(ph, **{"<agent>": name, "<base sha>": (self.receipt or {}).get("base"),
                              "<head sha>": self.diff_head(), "<model>": "default"})
            stand = " --stand-in" if agent == standin else ""
            if os.path.isfile(check) and (load_json(check) or {}).get("verdict") is None:
                # check_review.py exit 2 (`"verdict": null` and its errors): no verdict, never merged.
                errors = (load_json(check) or {}).get("errors") or ["no verdict in the file"]
                failed.append((name, str(errors[0])[:240]))
                checks.append(name)
                continue
            if os.path.isfile(check):
                self.done.append(os.path.basename(check))
                self.call_line("review", name, "<the check verdict>", os.path.join(
                    self.ev, f"review-w{wave}-r{rnd}-{name}.out"), f"review-{name}{sfx}", check)
                retry = check.replace(".check.json", "-retry.check.json")
                if os.path.isfile(retry):
                    self.done.append(os.path.basename(retry))
                    self.call_line("review", name, "<the check verdict>", os.path.join(
                        self.ev, f"review-w{wave}-r{rnd}-{name}-retry.out"), f"review-{name}{sfx}-retry", retry)
                    checks.append(name + "-retry")
                elif str((load_json(check) or {}).get("verdict")) == "INCONCLUSIVE":
                    self.reask(name, agent, seat, build, check_tpl.format(stand=stand, prior=prior_flags + refs), cph,
                               sfx)
                    checks.append(name + "-retry")
                elif str((load_json(check) or {}).get("verdict")) == "TRANSPORT":
                    transport.append((name, self.ran_low(name, sfx, load_json(check))))
                    checks.append(name)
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
            self.mark(again=True)               # exit 2 with diff_too_large: T4, read next
            self.step("the block RECEIPT under $W/io/ (reviewers.md step 1, the table): $G/receipt.txt unchanged, then "
                      "ORACLE.json and oracle.txt each under a line with its name, every red_signal_amended: line, each "
                      "applied $EV/mutation-AC-<n>.diff with its receipt mutation: line; DECISIONS is the "
                      "decisions-block output above: " + self.decisions_text() + "; PLAN is the plan file itself, "
                      "unchanged; the read budget is review.md §4's, 12 plus 4 per changed file, at most 60: "
                      + (f"{budget} for this diff" if budget else "count the diff's files") + ". build_prompt.py refuses a review without REQUEST, SPEC, "
                      "PLAN, RECEIPT and DIFF" + (": tier XS too" if self.tier == "XS" else "")
                      + ("; REQUEST_REF: the spec's request_ref= file(s), unchanged" if refs else ""),
                      self.receipt_block_cmd(), None)
            self.mark()
            if self.area_evidence_files():
                # The AREA_EVIDENCE block of every prod-<AREA>-*.log the receipt lists, built, never
                # typed (a PROD-* answer may cite only a file this block sent).
                self.step("the AREA_EVIDENCE block: each prod-<AREA>-*.log the receipt's `area evidence:` line lists, "
                          "its name, command, exit code and last 100 lines numbered from 1 (reviewers.md step 1)",
                          self.fill('python3 "$SKILL/scripts/build_prompt.py" area-evidence-block --receipt '
                                    '"$G/receipt.txt" --ev "$EV" > "$W/io/area-evidence.txt"'), None)
                self.mark()
        if calls and prior:
            self.step(f"review round {rnd}: the PRIOR_FINDINGS block, printed by check_review.py from each rework's "
                      "result file, never typed (review.md §3)", self.fill(
                          'python3 "$SKILL/scripts/check_review.py" prior-findings' + self.previous_args(prior)
                          + ' > "$W/io/prior-findings.txt"'), None)
            self.mark()
        for agent, seat, name in calls:
            self.checkout(seat, head=True)
            agent_build = self.with_blocks(build.replace("grok", name).replace("$W/a/", f"$W/{seat}/"), "review")
            if not prior and not sfx:
                self.cmd(f"build {name}'s prompt", agent_build, "reviewers.md step 1")
            else:                               # the round's names, the PRIOR_FINDINGS block: `text` is null
                self.step(f"build {name}'s prompt (review round {rnd}: the prompt {name}{sfx}"
                          + (", with the PRIOR_FINDINGS block" if prior else "") + ")",
                          self.fill(agent_build), None)
            self.mark()
            self.step("copy it into its checkout: this is $P (reviewers.md step 3)",
                      self.fill(f'cp "$W/io/review-{name}{sfx}.prompt.md" '
                                f'"$W/{seat}/base/.aas/review-{name}{sfx}.prompt.md"'), None)
            self.mark()
            self.bundle_step(name, "review", seat, suffix=sfx)
        self.run_calls("review", [(a, s, sfx) for a, s, _ in calls])
        for agent, seat, name, cph, stand in todo:
            if (agent, seat, name) in calls:
                self.step(f"copy {name}'s answer untouched",
                          self.fill(f'cp "$W/io/review-{name}{sfx}/out.log" "$EV/review-w<wave>-r<round>-{name}.out"',
                                    ph), None)
                self.mark(done=os.path.join(self.ev, f"review-w{wave}-r{rnd}-{name}.out"))
            if not prior and not sfx:
                self.cmd(f"check {name}'s answer", check_tpl.format(stand=stand, prior=refs), "review.md §8", cph)
            else:                               # review.md §8 gives the round-2 flags in words: `text` is null
                self.step(f"check {name}'s answer (review round {rnd}: its run directory and prompt {name}{sfx}"
                          + ("; one --previous per audit_rework: line, --prior-findings" if prior else "")
                          + "; review.md §8)", self.fill(check_tpl.format(stand=stand, prior=prior_flags + refs), cph),
                          None)
            self.mark(again=True)
            self.call_line("review", name, "<the check verdict>",
                           os.path.join(self.ev, f"review-w{wave}-r{rnd}-{name}.out"), f"review-{name}{sfx}",
                           os.path.join(self.ev, f"review-w{wave}-r{rnd}-{name}.check.json"))
        for name, error in failed:
            self.step(f"{name}'s check exited 2 ({error}): it has no verdict and is never merged. Fix what it names and "
                      "check again; when the prompt lacked a block the check needs (REQUEST_REF, AREA_EVIDENCE), the "
                      "answer is of another prompt: keep it aside as `…-discarded.out` and call again with the prompt "
                      "above in a new run directory (review.md §8)", None)
        if failed:
            return
        if transport:
            # A TRANSPORT seat is empty, never merged; an answer at low effort is never a seat.
            for name, low in transport:
                if low:
                    self.step(f"{name} answered only at --reasoning-effort low: TRANSPORT, never a seat. Seat the "
                              "other provider where reviewers.md allows it (When an agent cannot be called; a stand-in "
                              "where The stand-in allows), in a new run directory; when none may sit, write this line, "
                              "state blocked, reason needs_human",
                              self.J(f"needs_human: review the diff — {name} answered only at low effort"))
                    # The stop's state line, printed (SKILL.md, States: any → blocked).
                    self.step("then the stop (when none may sit)",
                              self.J(f"state: {self.state or 'gating'} → blocked — needs_human"))
                else:
                    self.step(f"{name}'s answer is TRANSPORT (an empty answer, a timeout or a failed call): the seat is "
                              "empty — retry it at its normal effort (Grok: --reasoning-effort medium, never low) in a new run "
                              "directory (do bundle --suffix -retry), as reviewers.md, When an agent cannot be called, schedules; still down → "
                              f"the other provider where allowed, else `needs_human: restore {name}`", None)
            return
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
        self.mark(ok=(0, 1), again=True)
        self.step("write one review: line per reviewer",
                  self.J(f"review: <reviewer> <verdict> P0=<n> P1=<n> head={self.head} diff={self.bind_diff()}"))

    def files_outside_plan(self):
        """The files the reviewers' diff touches (both sides of a rename) that the plan's files_to_change does not
        name, sorted ([] when every one is named); None when the diff or the plan cannot be read."""
        base, head = (self.receipt or {}).get("base"), self.diff_head()
        entries = (self.plan_json or {}).get("files_to_change") if isinstance(self.plan_json, dict) else None
        names = git(self.wt, "diff", "--no-renames", "--name-only", base, head) if base and head and \
            os.path.isdir(self.wt) else None
        if names is None or not isinstance(entries, list):
            return None
        named = {e["path"].strip() for e in entries if isinstance(e, dict) and isinstance(e.get("path"), str)}
        return sorted({n for n in names.splitlines() if n.strip()} - named)

    def signatures_step(self):
        """review.md §3: $EV/signatures.txt is the plan's changed_signatures, one per line (`none` for none)."""
        value = (self.plan_json or {}).get("changed_signatures") if isinstance(self.plan_json, dict) else None
        path = os.path.join(self.ev, "signatures.txt")
        if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() and "\n" not in x for x in value):
            self.step("save the plan's changed_signatures as $EV/signatures.txt, one per line (review.md §3)", None)
            return
        want = "".join(" ".join(x.split()) + "\n" for x in value) or "none\n"
        if read(path) == want:
            self.done.append("$EV/signatures.txt")
            return
        self.step("save the plan's changed_signatures as $EV/signatures.txt (review.md §3)",
                  f"printf '%s\\n' {' '.join(q(line) for line in want.splitlines())} > {q(path)}", None)
        self.mark()

    def receipt_block_cmd(self):
        """The command that writes the RECEIPT block (reviewers.md step 1, the table) from its files and lines."""
        if not (self.g and self.w):
            return None
        parts = [f"cat {q(os.path.join(self.g, 'receipt.txt'))}"]
        for name in ("ORACLE.json", "oracle.txt"):
            path = os.path.join(self.g, name)
            if os.path.isfile(path):
                parts.append(f"echo {q('## ' + name)}; cat {q(path)}")
        amended = [f"red_signal_amended: {t}" for _, t in self.all("red_signal_amended")]
        if amended:
            parts.append("printf '%s\\n' " + " ".join(q(a) for a in amended))
        receipt = read(os.path.join(self.g, "receipt.txt")) or ""
        for diff in sorted(glob.glob(os.path.join(glob.escape(self.ev), "mutation-AC-*.diff"))):
            ac = re.match(r"mutation-(AC-[\w-]+)\.diff$", os.path.basename(diff)).group(1)
            lines = [l for l in receipt.splitlines() if l.startswith("mutation:") and re.search(
                r"\b" + re.escape(ac) + r"\b", l)]
            if not lines:
                continue                        # not applied by the gate: not part of the block
            parts.append(f"echo {q('## ' + os.path.basename(diff))}; cat {q(diff)}; printf '%s\\n' "
                         + " ".join(q(l) for l in lines))
        return "{ " + "; ".join(parts) + "; } > " + q(os.path.join(self.w, "io", "receipt.txt"))

    def merged_current(self, merged, wave, rnd):
        """review-merged.json is of this review round (wave, rnd): every check file its argv
        names is `review-w<wave>-r<rnd>-…`; with no such name, no check file of this round is newer than it."""
        names = re.findall(r"review-w(\d+)-r(\d+)-", json.dumps(merged.get("argv") or "", ensure_ascii=False))
        if names:
            return all((int(w), int(r)) == (wave, rnd) for w, r in names)
        path = os.path.join(self.ev, "review-merged.json")
        try:
            at = os.path.getmtime(path)
        except OSError:
            return False
        return not any(os.path.getmtime(p) > at for p in glob.glob(os.path.join(
            glob.escape(self.ev), f"review-w{wave}-r{rnd}-*.check.json")))

    def diff_too_large(self, wave, rnd):
        """The `diff_too_large: …` error that `check_review.py plan-lists` (into
        $W/io/plan-lists.txt) or a `check` of this round (its .check.json) wrote when it exited 2, else None. A
        plan-lists.txt older than the numbered diff beside it is of an earlier diff and is not read."""
        texts = []
        if self.w:
            lists, diff = os.path.join(self.w, "io", "plan-lists.txt"), os.path.join(self.w, "io", "diff.txt")
            if os.path.isfile(lists) and not (os.path.isfile(diff) and
                                              os.path.getmtime(diff) > os.path.getmtime(lists)):
                texts.append(load_json(lists))
        for path in sorted(glob.glob(os.path.join(glob.escape(self.ev), f"review-w{wave}-r{rnd}-*.check.json"))):
            texts.append(load_json(path))
        for data in texts:
            for err in (data.get("errors") if isinstance(data, dict) else None) or []:
                if str(err).startswith("diff_too_large"):
                    return str(err)
        return None

    def diff_too_large_step(self, wave, rnd):
        """unblock.md row 13: a diff with more than 20 changed production files is never reviewed — the class is
        `stuck: diff_too_large`, which skips T3 and goes to T4 (split), never a retry of the call."""
        err = self.diff_too_large(wave, rnd)
        if not err:
            return False
        self.t4_steps(err, "$W/io/plan-lists.txt")
        return True

    def subtask_of(self):
        """The root slug when this task is a subtask (its first `request:` line is `subtask of <root> — …`)."""
        b = self.budget()
        return b["root"] if b["root"] != self.slug else None

    def t4_steps(self, err, log):
        """`stuck: diff_too_large` (unblock.md row 13) skips T3 and goes to T4: the digest, the step's
        line `unblock[T4] stuck digest=<d>: diff_too_large — split the change`, then the `split:` lines; run() moves
        the task to `split` once they are written. A subtask does not split again (plan.md §9): T5."""
        self.step(f"{err[:200]} — the class is `stuck: diff_too_large` (unblock.md row 13): no review call and no "
                  "retry; it skips T3 and goes to T4, split the task", None)
        root = self.subtask_of()
        stepped = any(re.match(r"stuck digest=\S+: diff_too_large\b", t) for _, t in self.all("unblock[T4]")) or \
            any(p.startswith("unblock[T") and "diff_too_large" in t for p, t in self.lines)
        if not stepped:
            self.cmd("the unblock step's digest", 'python3 -B "$SKILL/scripts/budget.py" "$ROOT/.aas/tasks/<slug>.md" '
                     '--log ' + log, "unblock.md, Budget of a root task", {"<slug>": root or self.slug})
        if root:
            if not stepped:
                self.step(f"this task is a subtask of {root}: a subtask does not split again (plan.md §9) — T5, "
                          "`subtask depth limit reached` (unblock.md, T4)",
                          self.J("unblock[T5] stuck digest=<digest>: diff_too_large — subtask depth limit reached"))
            self.step("T5: the final decision (unblock.md, T5): vote between narrowing and stopping", None)
            return
        if not stepped:
            self.step("record the step, then split (unblock.md, T4)",
                      self.J("unblock[T4] stuck digest=<digest>: diff_too_large — split the change"))
        self.step("split into 2 to 4 subtasks with disjoint owned_paths (plan.md §9), one `split:` line each in this "
                  "root journal; no valid split → T5. Once they are written, the root goes to `split` and next_step.py "
                  "drives the first subtask",
                  self.J("split: <sub slug>[ after <sub slug>] — <title>"))

    def merged_lines(self, merged):
        """The journal lines a merged review result asks for, each until the journal has it: one `review:` line per
        reviewer of review-merged.json (the bare agent name, its verdict and counts, this head and diff), and every
        `needs_human:` entry the merge lists (a stand-in or one-independent PASS, STORE-EXT-PAY, …)."""
        head, diff = merged.get("head") or self.head, merged.get("diff") or self.bind_diff()
        written = [t for _, t in self.all("review")]
        for seat in merged.get("reviewers") or []:
            if not isinstance(seat, dict) or not seat.get("agent"):
                continue
            name = FILE_AGENT.get(seat["agent"], seat["agent"])
            if any(t.split()[:1] == [name] and f"diff={diff}" in t and same_commit(
                    (re.search(r"head=(\S+)", t) or [None, None])[1], head) for t in written):
                continue
            self.step(f"write {name}'s review: line (SKILL.md journal table; the values of review-merged.json)",
                      self.J(f"review: {name} {seat.get('verdict')} P0={seat.get('P0')} P1={seat.get('P1')} "
                             f"head={head} diff={diff}"))
            self.mark()
        asked = {t for _, t in self.all("needs_human")}
        for item in merged.get("needs_human") or []:
            text = str(item).strip()
            if text.startswith("needs_human: "):
                text = text[len("needs_human: "):]
            if text and text not in asked:
                self.step("write the needs_human: line the merge lists (review.md §10)", self.J(f"needs_human: {text}"))
                self.mark()

    def previous_files(self):
        """review.md §8: the result file of each audit_rework: line since plan_approved, in order: the copy
        $EV/review-merged-w<wave>-r<round>.json of the round it reworked, or for a merge verdict BLOCK (a MERGE-
        finding) $EV/merge-verdict-r<k>.json of the newest merge_verdict: BLOCK line before it."""
        wave, _ = self.review_round()
        i, _ = self.newest("plan_approved")
        out, rnd, reviewed, block = [], 1, False, "<k>"
        for _, prefix, text in self.after(i, *PREFIXES, "?"):
            if prefix == "merge_verdict" and text.startswith("BLOCK"):
                block = (re.search(r" r([1-9]\d*) head=", text) or [None, "<k>"])[1]
            if prefix == "audit_rework":
                out.append(f"$EV/merge-verdict-r{block}.json" if "MERGE-" in text else
                           f"$EV/review-merged-w{wave}-r{rnd}.json")
                rnd, reviewed = rnd + 1, False
            elif prefix == "review" or (prefix == "call" and text.startswith("review ")):
                reviewed = True
            elif reviewed and self.changes_request(prefix, text):
                rnd, reviewed = rnd + 1, False
        return out

    @staticmethod
    def previous_args(files):
        return "".join(f' --previous "{f}"' for f in files)

    def prior_flags(self, rnd):
        """The check flags of review round rnd: one --previous per rework, then --prior-findings; none in round 1."""
        files = self.previous_files() if rnd > 1 else []
        return self.previous_args(files) + ' --prior-findings "$W/io/prior-findings.txt"' if files else ""

    def reask(self, name, agent, seat, build, check_tpl, cph, sfx=""):
        """review.md §8, Inconclusive: the same prompt built again with a REASK block (the check file's `reask`
        text), the same agent in a new run directory `…-retry`, the answer `…-retry.out` checked with that prompt and
        --first the first check file. The text gives these changes in words, so `text` is null."""
        first = '"$EV/review-w<wave>-r<round>-<agent>.check.json"'
        self.step(f"{name}'s answer is INCONCLUSIVE: ask once more (review.md §8); its reask text as the REASK block",
                  self.fill('python3 -c \'import json, sys; print(json.load(open(sys.argv[1]))["reask"])\' '
                            + first + ' > "$W/io/reask-<agent>.txt"', cph), None)
        again = sfx + "-retry"
        self.step(f"build {name}'s prompt again: the same blocks plus REASK",
                  self.fill(self.with_blocks(build.replace("grok", name).replace("$W/a/", f"$W/{seat}/"), "review").replace(
                      ' --spill-dir', ' --block REASK="$W/io/reask-<agent>.txt" --spill-dir').replace(
                      f'review-{name}{sfx}.prompt.md"', f'review-{name}{again}.prompt.md"'), cph), None)
        self.step("copy it into its checkout: this is $P of the re-ask",
                  self.fill(f'cp "$W/io/review-{name}{again}.prompt.md" '
                            f'"$W/{seat}/base/.aas/review-{name}{again}.prompt.md"'), None)
        self.bundle_step(name, "review", seat, suffix=again)
        self.start_wait("review", agent, seat, again)
        self.step(f"copy {name}'s second answer untouched beside the first",
                  self.fill(f'cp "$W/io/review-{name}{again}/out.log" "$EV/review-w<wave>-r<round>-{name}-retry.out"',
                            cph), None)
        retry = check_tpl.replace('<agent>.out"', '<agent>-retry.out"').replace(
            f'"$W/io/review-<agent>{sfx}" ', f'"$W/io/review-<agent>{again}" ').replace(
            f'"$W/io/review-<agent>{sfx}.prompt.md"', f'"$W/io/review-<agent>{again}.prompt.md"').replace(
            ' > "$EV/review-w<wave>-r<round>-<agent>.check.json"',
            f' --first {first} > "$EV/review-w<wave>-r<round>-<agent>-retry.check.json"')
        self.step(f"check the re-ask with its own prompt and --first the first check (review.md §8)",
                  self.fill(retry, cph), None)
        self.call_line("review", name, "<the check verdict>",
                       os.path.join(self.ev, f"review-w{cph['<wave>']}-r{cph['<round>']}-{name}-retry.out"),
                       f"review-{name}{again}",
                       os.path.join(self.ev, f"review-w{cph['<wave>']}-r{cph['<round>']}-{name}-retry.check.json"))

    # ---- stations 6, 7, 8 -----------------------------------------------------------------------
    def head_moved(self):
        """At station 6 or 7 a HEAD with no passing receipt: every new commit goes back to the gate."""
        self.step("HEAD has no passing receipt of its own (a new commit since the gate): every new commit goes back "
                  "to the gate and the review of exactly that diff (SKILL.md, States)",
                  self.J(f"state: review → running — new commit {self.head}"))
        self.step("then the gate", self.J(f"state: running → gating — {self.head} committed"))

    def pr_view(self):
        """The pr-view read (handover.md, When DONE may be written): its reviews and comments are where done_check
        finds an approver naming N<k> on or after the head."""
        return "gh pr view <number> --json state,headRefOid,reviews,mergeable,body,comments"

    def gh_user_steps(self, text):
        """With `approvers:` in .aas/config: the session's gh user, which done_check never counts as an approver."""
        if self.config.get("approvers"):
            self.cmd("with approvers: read the session's gh user (done_check never counts its comments)",
                     'python3 "$SKILL/scripts/run_logged.py" start "$EV/gh-user.run" --err "$EV/gh-user.err" '
                     '--register "$RUNS" -- gh api user', text)
            self.mark(done=os.path.join(self.ev, "gh-user.run"))
            self.cmd("collect it", 'python3 "$SKILL/scripts/run_logged.py" wait "$EV/gh-user.run" --max 120 '
                     '--touch "$LOCK"', text)
            self.mark(judged=True)

    def forge(self, name, ext, timeout, gh, text):
        return ('python3 "$SKILL/scripts/run_logged.py" run --timeout ' + str(timeout) + ' --touch "$LOCK" --out '
                f'"$EV/{name}.{ext}" --err "$EV/{name}.err" -- {gh}', text)

    def station6(self):
        self.done.append("review passed")
        if self.base_moved():
            self.trial_merge_step()
        body = os.path.join(self.ev, "pr-body.md")
        if not os.path.isfile(body):
            if self.tier == "XS" and self.receipt:
                # handover.md, PR body: tier XS holds the whole receipt, its sha256 line and every decision: line;
                # the handover section joins it at station 7
                self.step("write the tier XS PR body as $EV/pr-body.md (handover.md, PR body): the gate receipt, the "
                          "line `receipt_sha256: <sha256 of $G/receipt.txt>`, every decision: line verbatim",
                          self.xs_body_cmd(), None)
                self.mark(done=body)
            else:
                self.step("write the PR body as $EV/pr-body.md (handover.md, PR body); keep the current body there",
                          None)
        else:
            self.done.append("$EV/pr-body.md")
        _, ci_text = self.ci_line()
        if not self.newest("CI")[1] and not ci_text:
            # Written by you once (what the base's CI runs); `run` writes it from $EV/spec.json's `ci` when given,
            # and `CI: running` when the wait below runs out.
            self.step("write the CI line (station 6): what the base's CI runs", self.J(
                "CI: <job> runs <command> (<workflow file on base>:<line>) | CI: none — <reason> | CI: running"))
        if "PERF" in self.active_areas() and not any(re.match(r"run load test\s+\S", t, re.I)
                                                     for _, t in self.all("needs_human")):
            # PERF active — the production-like load test is a human's to run (production.md
            # §5): a `load test: <what> — <where>` line in section 5 of the PR body and this open line (done_check).
            self.step("PERF is active: section 5 of $EV/pr-body.md says `load test: <what> — <where>`, and the load test "
                      "is handed to a human (production.md §5; done_check.py: `load test not run` until it is closed)",
                      self.J("needs_human: run load test <what> — <where>"))
        local = str(self.config.get("evidence") or "branch").strip() == "local"
        if self.tier == "XS" and not local:
            self.xs_evidence_steps()
        visibility = os.path.join(self.ev, "repo-visibility.json")
        if os.path.isfile(visibility):
            self.done.append("repo visibility read")
        else:
            self.step("before anything leaves (the first push, a comment): read the repo's visibility (handover.md, "
                      "Personal data on a public repo)", self.fill(VISIBILITY_READ), None)
            self.mark(again=True)
        vis = str((load_json(visibility) or {}).get("visibility", "")).upper() if os.path.isfile(visibility) else ""
        pushed = bool(self.number)
        # tier XS stages $EV/bundle above, so it is always scanned here; above XS the pieces come after the PR is open
        # (pieces_steps scans them before their push), so only a bundle already there is named
        bundle = not local if self.tier == "XS" else os.path.isdir(os.path.join(self.ev, "bundle"))
        if vis not in ("PRIVATE", "INTERNAL") and not pushed:
            self.step("not PRIVATE or INTERNAL (or not read yet): scan what would leave; exit 1 or 2: push and post "
                      "nothing, the task is `evidence: local` for this head (handover.md)",
                      self.fill('python3 -B "$SKILL/scripts/done_check.py" pii-scan --log "$EV/pii-scan.jsonl" '
                                + ('"$EV/bundle" ' if bundle else "") + '"$EV/pr-body.md"'), None)
            self.mark()
        if not pushed:
            # production.md §4: a push whose CI trigger would deploy is a human's (done_check.py push-check)
            self.step("before the first push: would a push of the task branch (or its PR) run a deploy job? exit 3: "
                      "its needs_human: line, a stop",
                      self.fill('python3 -B "$SKILL/scripts/done_check.py" push-check --root "$WT" --branch '
                                '<head branch>'), None)
            self.mark(stop_on=3)
        self.step("push the branch, never with force (SKILL.md station 6)",
                  f"cd {q(self.wt)} && " + self.fill("git push origin <head branch>"), None)
        self.mark()
        if not self.number:
            made = os.path.join(self.ev, "pr-create.txt")
            title = (self.spec or "").split(" kind=")[0].strip() or None
            self.step("open the PR with that body", self.fill(
                f'gh pr create --base {self.base or "<base>"} --head <head branch> --title "<title>" '
                '--body-file "$EV/pr-body.md" > "$EV/pr-create.txt" && cat "$EV/pr-create.txt"',
                {"<title>": title}), None)
            self.mark(done=made, again=True)
            url = re.search(r"https?://\S+/pull/([1-9]\d*)", read(made) or "")
            self.step("record it", self.J(f"pr: #{url.group(1)} {url.group(0)}" if url else "pr: #<n> <url>"))
            self.mark()
        if self.tier == "XS" and local:
            self.done.append("tier XS, evidence: local: nothing pushed; the report says `evidence branch: not pushed "
                             "(evidence: local)`")
        elif self.tier == "XS":
            # The XS evidence leaves the machine too, on aas-evidence/<slug>: after the
            # visibility read and, unless PRIVATE or INTERNAL, a pii-scan of $EV/bundle that exited 0.
            pushed_ev, tmp_dir = self.evidence_pushed()
            if pushed_ev:
                self.done.append(f"evidence commit {pushed_ev}")
            else:
                self.step("tier XS: push $EV/bundle (receipt.txt, oracle.txt, mutation-auto.json, the review check "
                          "files) to aas-evidence/<slug>, only after the scan above exited 0 or the repo is PRIVATE or "
                          "INTERNAL (exit 1 or 2: push nothing, `evidence branch: not pushed (PII scan: <n> hits)` and "
                          "its needs_human: line, handover.md); the report's Evidence line names `aas-evidence/<slug> "
                          "@ <the printed commit>`; write $I on a tmp: line", self.fill(XS_EVIDENCE_PUSH), None)
                self.mark(again=True)
            if tmp_dir and not any((t.split() or [""])[0].rstrip("/") == tmp_dir for _, t in self.all("tmp")):
                self.step("the evidence push's temporary index directory, for station 8's clean-up",
                          self.J(f"tmp: {tmp_dir}"))
                self.mark()
        elif not local:
            self.pieces_steps(vis)
        else:
            self.done.append("evidence: local: nothing pushed; the pieces stay in $EV/bundle/ and the report says "
                             "`evidence branch: not pushed (evidence: local)`")
        minutes = str(self.config.get("ci_wait_minutes") or "30").strip()      # SKILL.md, config: default 30
        total = str(int(minutes) * 60) if minutes.isdigit() and int(minutes) > 0 else "<ci_wait_minutes × 60>"
        self.step("wait for the PR's CI checks, at most ci_wait_minutes, through run_logged.py (SKILL.md station 6)",
                  self.fill('python3 "$SKILL/scripts/run_logged.py" start "$EV/ci-watch" --register "$RUNS" -- '
                            'gh pr checks <number> --watch'), None)
        self.mark(done=os.path.join(self.ev, "ci-watch"))
        self.step("collect it: repeat while it exits 75",
                  self.fill(f'python3 "$SKILL/scripts/run_logged.py" wait "$EV/ci-watch" --max 540 --total {total} '
                            '--touch "$LOCK"'), None)
        self.mark(judged=True)                  # the checks' states are ci-checks.json's, read by done_check
        for name, gh in (("ci-checks", "gh pr checks <number> --json name,state,workflow,link"),
                         ("pr-view", self.pr_view())):
            template, text = self.forge(name, "json", 120, gh, "handover.md, When DONE may be written")
            self.cmd(f"save what the forge says: $EV/{name}.json", template, text)
            self.mark(ok=(0, 8))                # gh pr checks exits 8 while a check is pending
        if not os.path.isdir(os.path.join(self.ev, "gh-user.run")):
            self.gh_user_steps("handover.md, When DONE may be written")
        line, _ = self.ci_line()
        if not self.newest("CI")[1] and line:
            self.step("write the CI line (station 6)", self.J(line))
            self.mark()

    def pieces_steps(self, vis):
        """Above tier XS, once the PR is open: pieces 1 to 8 of the tier staged and sanitised in $EV/bundle/, a
        pii-scan of the bundle unless the repo is PRIVATE or INTERNAL, and the push to aas-evidence/<slug>
        (handover.md, Evidence bundle)."""
        pushed_ev, tmp_dir = self.evidence_pushed()
        if pushed_ev:
            self.done.append(f"evidence commit {pushed_ev}")
        elif self.number:
            self.step("stage pieces 1 to 8 of the tier in $EV/bundle/ as <nn>-<name>.md, with the proof images under "
                      "proof/ (handover.md, Evidence bundle: the pieces; the originals are never edited)",
                      self.fill('python3 -B "$SKILL/scripts/next_step.py" do pieces --root "$ROOT" --slug <slug>'),
                      None)
            self.mark(fn=self.stage_pieces)
            self.step("sanitise each piece (handover.md, Evidence bundle): exit 2 → replace the value on that line "
                      "with [REDACTED] and check again; exit 3 → delete the marker line; record only file:line; a "
                      "piece that still fails is not pushed and is named in the report",
                      self.fill('for f in "$EV/bundle"/*.md; do python3 "$SKILL/scripts/build_prompt.py" --rules '
                                '/dev/null --block PIECE="$f" --out /dev/null; echo "$f exit $?"; done'), None)
            self.mark(check="sanitised")
            if vis not in ("PRIVATE", "INTERNAL"):
                self.step("not PRIVATE or INTERNAL: scan the bundle before it leaves; exit 1 or 2: push nothing, "
                          "`evidence branch: not pushed (PII scan: <n> hits)` and its needs_human: line (handover.md)",
                          self.fill('python3 -B "$SKILL/scripts/done_check.py" pii-scan --log "$EV/pii-scan.jsonl" '
                                    '"$EV/bundle"'), None)
                self.mark()
            self.step("push $EV/bundle to aas-evidence/<slug>, the previous evidence commit as parent, never forced "
                      "(handover.md, The evidence branch); write $I on a tmp: line", self.fill(XS_EVIDENCE_PUSH), None)
            self.mark(again=True)
        if tmp_dir and not any((t.split() or [""])[0].rstrip("/") == tmp_dir for _, t in self.all("tmp")):
            self.step("the evidence push's temporary index directory, for station 8's clean-up",
                      self.J(f"tmp: {tmp_dir}"))
            self.mark()

    def stage_pieces(self):
        """Write pieces 1 to 8 of the tier into $EV/bundle/ by handover.md's table (1, 2 whole; 3 to 8 cut at 60 KB):
        1 the receipt, 2 review-merged.json, 3 the vote-Q* files, 4 the plan with its sha256, 5 the journal tail,
        6 one line per proof image, 7 ORACLE.json and oracle.txt above tier S, 8 each answer file the merged review
        names with its check file. The proof images are copied under proof/. No journal line."""
        cap, bundle = 60 * 1024, os.path.join(self.ev, "bundle")
        os.makedirs(bundle, exist_ok=True)

        def cut(text):
            data = text.encode("utf-8", "replace")
            return text if len(data) <= cap else data[:cap].decode("utf-8", "ignore") + "\n...(truncated)\n"

        def put(name, text, whole=False):
            with open(os.path.join(bundle, name), "w", encoding="utf-8") as fh:
                fh.write(text if whole else cut(text))

        put("01-receipt.md", read(self.receipt["path"]) if self.receipt else "", True)
        put("02-review-merged.md", read(os.path.join(self.ev, "review-merged.json")) or "", True)
        for i, vote in enumerate(sorted(glob.glob(os.path.join(glob.escape(self.ev), "vote-Q*")))):
            put(f"03-vote-{i + 1}.md", read(vote) or "")
        plan = self.plan
        if os.path.isfile(plan):
            with open(plan, "rb") as fh:
                digest = hashlib.sha256(fh.read()).hexdigest()
            put("04-plan.md", (read(plan) or "") + f"\nsha256: {digest}\n")
        lines = (read(self.journal_path) or "").splitlines()
        keep = [l for l in lines if re.match(r"(request|spec|steer|decision|narrowed|needs_human|unblocked): ", l)]
        put("05-journal.md", "\n".join(keep + lines[-60:]) + "\n")
        images = sorted(glob.glob(os.path.join(glob.escape(self.ev), "proof", "*.png")))
        if images:
            os.makedirs(os.path.join(bundle, "proof"), exist_ok=True)
            rows = []
            for img in images:
                shutil.copyfile(img, os.path.join(bundle, "proof", os.path.basename(img)))
                with open(img, "rb") as fh:
                    data = fh.read()
                rows.append(f"{os.path.basename(img)} sha256={hashlib.sha256(data).hexdigest()} bytes={len(data)} "
                            f"proof/{os.path.basename(img)}")
            put("06-proof.md", "\n".join(rows) + "\n")
        if self.tier != "S" and self.g:
            put("07-oracle.md", (read(os.path.join(self.g, "ORACLE.json")) or "") + "\n"
                + (read(os.path.join(self.g, "oracle.txt")) or ""))
        merged = self.merged if isinstance(self.merged, dict) else {}
        answers = [(r.get("answer_file"), r.get("check_file")) for r in merged.get("reviewers") or []
                   if isinstance(r, dict) and r.get("answer_file")]
        answers += [(r.get("images_answer_file"), None) for r in merged.get("reviewers") or []
                    if isinstance(r, dict) and r.get("images_answer_file")]
        answers += [(a, None) for a in merged.get("adjudication_files") or [] if isinstance(a, str)]
        for answer, check in answers:
            name = os.path.basename(str(answer))
            put(f"08-{name[:-4] if name.endswith('.out') else name}.md",
                (read(os.path.join(self.ev, name)) or "") + "\n"
                + (read(os.path.join(self.ev, os.path.basename(str(check)))) or "" if check else ""))
        return []

    def xs_body_cmd(self, report=False):
        """The command that writes the tier XS PR body (handover.md, PR body) from the receipt and the journal, and
        with report=True the report under `## Handover (<its line 1>)`."""
        receipt, body = self.receipt["path"], os.path.join(self.ev, "pr-body.md")
        decisions = [f"decision: {t}" for _, t in self.all("decision")]
        parts = ["echo '```'", f"cat {q(receipt)}", "echo '```'",
                 f"printf 'receipt_sha256: %s\\n' \"$(shasum -a 256 {q(receipt)} | cut -d' ' -f1)\""]
        if decisions:
            parts.append("printf '%s\\n' " + " ".join(q(d) for d in decisions))
        if report:
            path = q(os.path.join(self.ev, "report.md"))
            parts += [f"printf '\\n## Handover (%s)\\n' \"$(head -n 1 {path})\"", f"cat {path}"]
        return "{ " + "; ".join(parts) + "; } > " + q(body + ".new") + " && mv " + q(body + ".new") + " " + q(body)

    def ci_line(self):
        """(the CI: line `run` writes, its text from $EV/spec.json's `ci`) — `CI: running` once the CI wait ran out
        (exit 124); (None, None) when neither is known."""
        code = None
        try:
            import run_logged
            code = run_logged.read_code(os.path.join(self.ev, "ci-watch", "exit"))
        except Exception:                       # noqa: BLE001
            pass
        text = (load_json(os.path.join(self.ev, "spec.json")) or {}).get("ci")
        text = " ".join(str(text).split()) if isinstance(text, str) and text.strip() else None
        if code == 124:
            return "CI: running", text
        return (f"CI: {text}" if text else None), text

    def evidence_pushed(self):
        """(the evidence commit, the temporary index directory) the XS evidence push printed into
        $EV/evidence-push.txt for this head; (None, dir or None) before it."""
        text = read(os.path.join(self.ev, "evidence-push.txt")) or ""
        found = re.findall(r"^evidence commit ([0-9a-f]{40})$", text, re.M)
        tmp = (re.findall(r"^evidence tmp (/\S+)$", text, re.M) or [None])[-1]
        stale = self.head and f"at {self.head} " not in (read(os.path.join(self.ev, "evidence-push.txt")) or "")
        return (found[-1] if found and not stale else None), tmp

    def xs_evidence_files(self):
        """The files of the tier XS evidence, as (source path, why) pairs, in this order: the
        receipt ($G/receipt.txt), the oracle output ($G/oracle.txt), $EV/mutation-auto.json and the check file of
        each seat review-merged.json counts (`reviewers[].check_file`; without them every review-*.check.json of
        $EV). Each is copied under its own file name into $EV/bundle/."""
        out = []
        if self.g:
            out += [(os.path.join(self.g, "receipt.txt"), "the gate receipt"),
                    (os.path.join(self.g, "oracle.txt"), "the oracle output")]
        out.append((os.path.join(self.ev, "mutation-auto.json"), "the mechanical mutants"))
        checks = [str(r.get("check_file")) for r in (self.merged or {}).get("reviewers") or []
                  if isinstance(r, dict) and r.get("check_file")] if isinstance(self.merged, dict) else []
        if not checks:
            checks = sorted(os.path.basename(p) for p in glob.glob(os.path.join(glob.escape(self.ev),
                                                                               "review-*.check.json")))
        out += [(os.path.join(self.ev, os.path.basename(c)), "a review check file") for c in checks]
        return out or [(os.path.join(self.ev, "review-<w>-<r>-<agent>.check.json"), "a review check file")]

    def xs_evidence_steps(self):
        """Build and sanitise the tier XS evidence in $EV/bundle/ before the visibility read and
        the pii-scan that come before any push."""
        files = self.xs_evidence_files()
        missing = [f"{os.path.basename(p)} ({why})" for p, why in files if not os.path.isfile(p)]
        self.step("tier XS evidence: copy the receipt, the oracle output, mutation-auto.json and the review check "
                  "files into $EV/bundle/ under their own names (the originals are never edited; no proof image, no "
                  "retro)" + (f" — not here yet: {', '.join(missing)} (done_check.py names a missing one as an item)"
                              if missing else ""),
                  self.fill('mkdir -p "$EV/bundle" && cp ' + " ".join(q(p) for p, _ in files) + ' "$EV/bundle/"'),
                  None)
        self.mark()
        self.step("sanitise each copy (handover.md, Evidence bundle): exit 2 → replace the value on that line with "
                  "[REDACTED] and check again; exit 3 → delete the marker line; record only file:line",
                  self.fill('for f in "$EV/bundle"/*; do python3 "$SKILL/scripts/build_prompt.py" --rules /dev/null '
                            '--block PIECE="$f" --out /dev/null; echo "$f exit $?"; done'), None)
        self.mark(check="sanitised")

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

    def done_check_cmd(self, why, verdicts=(), merged=True, forge=True):
        """done_check.py for this head. merged=False leaves out --merged (a task blocked or stopped before its review
        ended: handover.md, "A blocked task"); forge=False writes --no-forge (no PR yet)."""
        template = ('python3 "$SKILL/scripts/done_check.py" --journal "$ROOT/.aas/tasks/<slug>.md"'
                    + (' --merged "$EV/review-merged.json"' if merged else "")
                    + ' --receipt "$G/receipt.txt" --ev "$EV" --head <head sha> --fingerprint <sha256>'
                    + (' --ci-file "$EV/ci-checks.json" --pr-file "$EV/pr-view.json"' if forge
                       else ' --no-forge "blocked before its PR"')
                    + ' --repo "$ROOT"'
                    + "".join(f' --verdict "$EV/{os.path.basename(v)}"' for v in verdicts)
                    + ' > "$EV/done-check.json"; echo "exit $?"')
        self.cmd(why, template, "handover.md, When DONE may be written" + (", closing step 5" if verdicts else ""),
                 {"<sha256>": self.bind_diff(), "<head sha>": self.pr_head})
        self.mark(again=True)

    def handover_for_head(self):
        _, text = self.newest("handover")
        return bool(text and self.head and re.search(r"head=" + re.escape(self.head[:7]), text))

    def lines_after_handover(self):
        """The journal lines after the newest handover: line of this head that can change done_check's verdict (a
        human's unblocked: or steer:, a new needs_human:, narrowed: or decision:); [] without such a handover."""
        if not self.handover_for_head():
            return []
        i, _ = self.newest("handover")
        return self.after(i, *VERDICT_KINDS)

    def handover_stands(self, dc):
        """The newest handover: line of this head is still done_check's verdict: no verdict line follows it, or
        done-check.json, read again after them, gives the same token (handover.md, When DONE may be written)."""
        if not self.handover_for_head():
            return False
        if not self.lines_after_handover():
            return True
        _, text = self.newest("handover")
        token = dc.get("handover_token") if dc.get("handover_token") in ("DONE", "DONE_WITH_WATCH", "NOT DONE") \
            else "DONE_WITH_WATCH" if dc.get("report_first_line") == "DONE WITH WATCH" else dc.get("report")
        said = "NOT DONE" if str(text).startswith("NOT DONE") else str(text).split()[0] if text else None
        return token == said

    def dc_after_journal(self):
        """done-check.json read the newest line lines_after_handover() names: written a minute or more after that
        line's minute stamp, or after the journal's last change."""
        path = os.path.join(self.ev, "done-check.json")
        later = self.lines_after_handover()
        if not os.path.isfile(path):
            return False
        when = os.path.getmtime(path)
        return not later or when >= self.line_time(later[-1][0]) + 60 or when >= os.path.getmtime(self.journal_path)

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

    def report_steps(self):
        """Once the report is written, check it against its tier with report-check, bring
        the PR body on the forge in line with $EV/pr-body.md and save pr-view.json again (done_check compares the
        body on the forge with it; handover.md, closing step 3)."""
        if self.tier == "XS" and os.path.isfile(os.path.join(self.ev, "report.md")) and self.receipt:
            # handover.md, PR body: the tier XS body is the receipt part and the report under its handover heading
            self.step("bring the tier XS PR body in line: the receipt part, then `## Handover (<line 1 of the "
                      "report>)` and the report", self.xs_body_cmd(report=True), None)
            self.mark()
        self.cmd("closing step 3: check the report against its tier (exit 1: fix what its `problems` list, check "
                 "again)", 'python3 -B "$SKILL/scripts/done_check.py" report-check "$EV/report.md" --done-check '
                 '"$EV/done-check.json" --receipt "$G/receipt.txt" --journal "$ROOT/.aas/tasks/<slug>.md" --repo "$ROOT"',
                 "handover.md, closing step 3")
        self.mark()
        if self.number:
            visibility = os.path.join(self.ev, "repo-visibility.json")
            if not os.path.isfile(visibility):
                # With a forge a missing repo-visibility.json is a done_check item: read it first
                self.step("closing step 3: read the repo's visibility first (handover.md, Personal data on a public "
                          "repo; done_check.py holds a missing $EV/repo-visibility.json as an item)",
                          self.fill(VISIBILITY_READ), None)
                self.mark(again=True)
            vis = str((load_json(visibility) or {}).get("visibility", "")).upper() if os.path.isfile(visibility) \
                else ""
            if vis not in ("PRIVATE", "INTERNAL"):
                # The edited body (and a bundle that gained a piece) leaves the machine again: scanned
                # first on a repo not known private, recorded in $EV/pii-scan.jsonl (done_check reads that log)
                local = str(self.config.get("evidence") or "branch").strip() == "local"
                bundle = not local and (self.tier != "XS" or os.path.isdir(os.path.join(self.ev, "bundle")))
                self.step("closing step 3: the body changed since station 6's scan and the repo is not PRIVATE or "
                          "INTERNAL (or not read): scan it again first; exit 1 or 2: do not edit the PR body, fix the "
                          "data and scan again (handover.md, Personal data on a public repo)",
                          self.fill('python3 -B "$SKILL/scripts/done_check.py" pii-scan --log "$EV/pii-scan.jsonl" '
                                    + ('"$EV/bundle" ' if bundle else "") + '"$EV/pr-body.md"'), None)
                self.mark()
            self.cmd("closing step 3: bring the PR body on the forge in line with the report",
                     'gh pr edit <n> --body-file "$EV/pr-body.md"', "handover.md, closing step 3",
                     {"<n>": self.number})
            self.mark()
            template, text = self.forge("pr-view", "json", 120,
                                        self.pr_view(),
                                        "handover.md, closing step 3")
            self.cmd("then save pr-view.json again: done_check compares the body on the forge with $EV/pr-body.md",
                     template, text)
            self.mark()

    def station7(self):
        dc = self.done_check
        if self.number and self.approval_refresh():
            # handover.md, When DONE may be written: an approval counts only from the saved PR read (comments,
            # reviews), so a hand-off still open is read again from the forge before done_check
            template, text = self.forge("pr-view", "json", 120, self.pr_view(), "handover.md, When DONE may be written")
            self.cmd("a hand-off waits for a human approval: save the PR read again ($EV/pr-view.json with its "
                     "comments and reviews) before done_check", template, text)
            self.mark(again=True)
            if not os.path.isdir(os.path.join(self.ev, "gh-user.run")):
                self.gh_user_steps("handover.md, When DONE may be written")
        later = self.lines_after_handover()
        if not self.dc_current(dc) or not self.dc_after_journal():
            self.done_check_cmd("closing step 1: the missing and merge_blockers lists for this head and diff"
                                + (f" (again: {len(later)} journal line(s) after the handover, such as "
                                   f"`{later[-1][1]}:`, may change its verdict)" if later else ""))
            return
        self.done.append(f"done-check: {dc.get('report')}")
        stands = self.handover_stands(dc)
        # handover.md: the report's line 1 is done_check's `report_first_line` (DONE WITH WATCH when only the
        # post-merge watch is open); the handover: line follows `report`.
        first = dc.get("report_first_line") if dc.get("report_first_line") in ("DONE", "DONE WITH WATCH", "NOT DONE") \
            else (dc.get("report") or "<DONE|DONE WITH WATCH|NOT DONE>")
        why_first = f"; its first line: `{first}` (done-check.json report_first_line)"
        relaxed = (load_json(os.path.join(self.ev, "preflight.json")) or {}).get("config_relaxed")
        if relaxed:                             # report-check: section 5 names each relaxed key
            pairs = relaxed.items() if isinstance(relaxed, dict) else ((str(k), None) for k in relaxed)
            why_first += ("; section 5 has the line `relaxed by .aas/config: "
                          + ", ".join(f"{k}={v}" if v is not None else f"{k}=<value>" for k, v in pairs) + "`")
        merged = self.merged or {}
        if not stands:
            if self.receipt and self.receipt.get("result") == "CLEAR" and str(merged.get("result")) in PASSING \
                    and not os.path.isfile(os.path.join(self.ev, "report.md")):
                self.cmd("closing step 2: repo memory as pending lines, one call per new line, before the report "
                         "(none: nothing new to remember; handover.md, Repo "
                         "memory, Write)", 'python3 "$SKILL/scripts/memory.py" add "$ROOT/.aas/memory.md" --key '
                         '<kind>:<key> --scope \'<glob>\' --conf <n> --text \'<text>\' --pending <slug>',
                         "handover.md, Repo memory")
                self.mark(note=True)            # the agent's, done in the turn that writes the report
            if self.tier == "XS":
                self.done.append("tier XS: no retro, no numbered evidence piece (SKILL.md, Runbook per tier)")
                local = str(self.config.get("evidence") or "branch").strip() == "local"
                pushed_ev, _ = self.evidence_pushed()
                self.step("write the report ($EV/report.md) and print it (`run` brings the PR body in line); its "
                          "Evidence line names the XS evidence branch: " + (
                              "`evidence branch: not pushed (evidence: local)`" if local else
                              f"`evidence branch: aas-evidence/{self.slug} @ {pushed_ev or '<the evidence commit station 6 printed>'}`"
                              " (or `not pushed (<reason>)`)") + why_first, None)
                self.report_written()
            else:
                self.cmd("closing step 3: the retro", 'python3 "$SKILL/scripts/retro.py" "$ROOT/.aas/tasks/<slug>.md" '
                         '--out "$EV/retro.md"', "handover.md, closing step 3")
                self.mark(done=os.path.join(self.ev, "retro.md"))
                self.step("write the report ($EV/report.md), print it, bring the PR body in line, add piece 9"
                          + why_first, None)
                self.report_written()
            self.report_steps()
            # done-check.json's `handover_token` when it gives one, else from report_first_line / report
            token = dc.get("handover_token") if dc.get("handover_token") in ("DONE", "DONE_WITH_WATCH", "NOT DONE") \
                else "DONE_WITH_WATCH" if first == "DONE WITH WATCH" else (dc.get('report') or '<DONE|NOT DONE>')
            self.step("closing step 4: the handover line" + ("; DONE_WITH_WATCH: the task reaches `done` only after a "
                                                              "human closes the post-merge watch line"
                                                              if token == "DONE_WITH_WATCH" else ""),
                      self.J(f"handover: {token} head={self.head} "
                             f"diff={self.bind_diff()} report={os.path.join(self.ev, 'report.md')}"))
            if os.path.isfile(os.path.join(self.ev, "report.md")) and token in ("DONE", "DONE_WITH_WATCH", "NOT DONE"):
                self.mark()
        else:
            self.done.append("handover on this head")
        if self.land == "merge":
            self.merge_steps(dc)
            if any(s["cmd"] and "gh pr merge" in s["cmd"] for s in self.next):
                return
        if not stands:
            return                              # the session ends after the handover line, never before it
        who = self.session_who()
        line = f"session: end {who}" if who else "session: end <agent> <model>"
        self.step("closing step 6: end the session" + (" (land: pr — the task stops at the open PR)"
                                                        if self.land != "merge" else ""), self.J(line))
        if who:
            self.mark(fn=lambda: [line], after=self.release_lock)
        self.cmd("release the task lock", 'python3 -B "$SKILL/scripts/lock.py" release "$LOCK"',
                 "handover.md, closing step 6")
        self.mark(fn=lambda: self.release_lock() or [])

    def session_who(self):
        """`<agent> <model>` of the newest `session: start` line, or None."""
        found = [t.split()[1:3] for _, t in self.all("session") if t.startswith("start ") and len(t.split()) >= 3]
        return " ".join(found[-1]) if found else None

    def release_lock(self):
        """lock.py release, done in-process by `run` (its own process chain holds the lock)."""
        import lock
        record, unreadable = lock.read_lock(self.lock)
        word, reason, ours = lock.judge(self.lock, record, unreadable, lock.chain())
        if word == "absent":
            return None
        if not ours:
            raise Refuse(f"not released: {word} — {reason}")
        os.unlink(self.lock)
        return None

    def report_written(self):
        """The report step is done once $EV/report.md is newer than done-check.json (report-check judges it next)."""
        report, dc = os.path.join(self.ev, "report.md"), os.path.join(self.ev, "done-check.json")
        if os.path.isfile(report) and os.path.isfile(dc) and os.path.getmtime(report) >= os.path.getmtime(dc):
            self.mark(note=True)

    def approval_refresh(self):
        """An open needs_human: line waits for an approval and $EV/pr-view.json is older than this session's start
        (a human comments between sessions), or missing."""
        path = os.path.join(self.ev, "pr-view.json")
        if self.lines_after_handover() and os.path.isfile(path) and \
                os.path.getmtime(path) < os.path.getmtime(self.journal_path):
            return True                         # an approval written after the handover is read from the forge
        if not any(w.get("what") == "needs_human" for w in self.waiting):
            return False
        if not os.path.isfile(path):
            return True
        starts = [stamp for _, stamp in self.session_starts() if stamp]
        if not starts:
            return False
        import calendar
        return os.path.getmtime(path) < calendar.timegm(time.strptime(starts[-1], "%Y-%m-%dT%H:%M"))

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

    def merge_method(self):
        """The `gh pr merge` method flag from $EV/repo-merge.json and the base's convention (handover.md, The merge
        command): the one method the repo allows; else --merge when most of the last 20 first-parent commits of
        origin/<base> are merge commits and merges are allowed, else --squash, --merge, --rebase in that order of
        what is allowed. None before repo-merge.json is read or when it allows nothing."""
        data = load_json(os.path.join(self.ev, "repo-merge.json"))
        if not isinstance(data, dict):
            return None
        allowed = [m for m, key in (("squash", "squashMergeAllowed"), ("merge", "mergeCommitAllowed"),
                                    ("rebase", "rebaseMergeAllowed")) if data.get(key) is True]
        if len(allowed) <= 1:
            return f"--{allowed[0]}" if allowed else None
        parents = (git(self.root, "log", "--first-parent", "-20", "--format=%P", f"origin/{self.base}") or ""
                   ).splitlines() if self.base else []
        merges = sum(1 for p in parents if len(p.split()) > 1)
        if "merge" in allowed and parents and merges * 2 > len(parents):
            return "--merge"
        return f"--{allowed[0]}"

    def merge_steps(self, dc):
        blockers = [str(b) for b in dc.get("merge_blockers") or []]
        rounds = self.verdict_files()
        blocked = self.blocked_head(rounds) or next((b[:80] for b in blockers if b.startswith("BLOCK:")), None)
        if blocked:
            k = max(rounds) if rounds else self.verdict_rounds_used(rounds)
            self.step("number its findings as this prints them, the verdict file last (review.md §11)", self.fill(
                'python3 "$SKILL/scripts/check_review.py" prior-findings'
                + self.previous_args(self.previous_files() + [f"$EV/merge-verdict-r{k}.json"])), None)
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
            if self.handover_for_head():
                self.mark(note=True)            # the report already says it
            return
        if dc.get("merge_ok") is True:
            self.done.append(f"merge_ok on {self.pr_head}, diff {self.bind_diff()}, verdict {dc.get('merge_verdict')}")
            if self.base_moved():
                self.trial_merge_step()
                return
            self.cmd("closing step 5.4: merge only when the base has not moved: fetch", 'git -C "$ROOT" fetch origin',
                     "handover.md, closing step 5")
            self.mark()
            base = (self.receipt or {}).get("base")
            self.cmd(f"then origin/{self.base} must still be the receipt's base {base}; otherwise (exit 1) run "
                     "next_step.py again (the trial-merge route) and merge nothing",
                     'test "$(git -C "$ROOT" rev-parse origin/<base>)" = "<receipt base>"', "handover.md, closing step 5",
                     {"<receipt base>": base})
            self.mark(again=True)
            n = {"<n>": self.number}
            method = self.merge_method()
            delete = load_json(os.path.join(self.ev, "pr-children.json")) == []
            for why, name, ext, timeout, gh in (
                    ("the merge methods the repo allows", "repo-merge", "json", 120,
                     "gh repo view --json squashMergeAllowed,mergeCommitAllowed,rebaseMergeAllowed"),
                    ("open PRs stacked on this branch ([]: --delete-branch is allowed)", "pr-children", "json", 120,
                     "gh pr list --base <head branch> --state open --json number"),
                    ("merge, bound to this head: pick one method, by repo-merge.json and the base's convention"
                     + ("" if delete else "; add --delete-branch only when pr-children.json is [] and the branch is "
                                          "this repo's"),
                     "pr-merge", "out", 300, f"gh pr merge <n> {method or '--squash|--merge|--rebase'} "
                                             "--match-head-commit <head sha>" + (" --delete-branch" if delete else "")),
                    ("confirm it: `\"state\": \"MERGED\"` with a mergeCommit, else nothing landed", "pr-merged", "json",
                     120, "gh pr view <n> --json state,mergeCommit")):
                template, text = self.forge(name, ext, timeout, gh, "handover.md, The merge command")
                self.cmd(why, template, text, dict(n, **{"<head sha>": self.pr_head}))
                if name == "pr-merge":
                    self.mark(done=os.path.join(self.ev, "pr-merge.out"), again=True)
                else:
                    self.mark(again=True)
                if name == "repo-merge":
                    self.cmd("the base's convention", "git -C \"$ROOT\" log --first-parent -20 --format='%P | %s' "
                             "origin/<base>", "handover.md, The merge command")
                    self.mark()
            return
        k = max(rounds) if rounds else 0
        last = load_json(rounds[k]) if rounds else None
        if last is not None:
            read_file = str((dc.get("merge_verdict_read") or {}).get("file") or "")
            if not read_file or os.path.realpath(read_file) != os.path.realpath(rounds[k]) or \
                    os.path.getmtime(rounds[k]) > os.path.getmtime(os.path.join(self.ev, "done-check.json")):
                # Closing step 5.3 saves ci-checks.json and pr-view.json again first.
                for name, gh in (("ci-checks", "gh pr checks <number> --json name,state,workflow,link"),
                                 ("pr-view", self.pr_view())):
                    template, text = self.forge(name, "json", 120, gh, "handover.md, closing step 5")
                    self.cmd(f"closing step 5.3: save $EV/{name}.json again", template, text)
                self.done_check_cmd(f"closing step 5.3: done_check again with every verdict (round {k} is the newest)",
                                    [rounds[n] for n in sorted(rounds)])
                return
        if last is not None and same_commit(last.get("head"), self.pr_head) and \
                str(last.get("result")) == "MALFORMED" and not last.get("retry"):
            agent = str(last.get("agent") or "<agent>")
            self.cmd(f"the verdict of round {k} is MALFORMED: move it aside (never redirect onto the --first file) "
                     f"and ask {agent} once more", 'mv "$EV/merge-verdict-r<k>.json" "$EV/merge-verdict-r<k>-malformed.json"',
                     "reviewers.md, The merge verdict (MALFORMED)", {"<k>": k})
            self.bundle_step(agent, "merge", k=k, suffix="-retry", no_tools=agent == "claude")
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
        self.bundle_step(name, "merge", k=k, no_tools=agent == "claude")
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

    def call_line(self, role, name, result, answer, run, check=None):
        """reviewers.md, After each call, step 4: the call: line, naming the $EV answer file, with run= the run
        directory given to --run-dir (the real path under the `tmp:` directory $W). Each value is written in once its
        file holds it: the result from the check file's verdict, the nonce from do bundle's JSON, start and elapsed
        from the run directory (as `wait` prints them), the model `default` (the call names none)."""
        where = f"{self.w}/io/{run}" if self.w else f"<the tmp: path>/io/{run}"
        if any(t.split()[:2] == [role, name] and f"run={where} " in t + " " for _, t in self.all("call")):
            self.done.append(f"call: {role} {name} {run}")
            return
        nonce, start, elapsed = "<nonce>", "<iso>", "<s>"
        bundle = load_json(where + ".bundle.json") if self.w else None
        if isinstance(bundle, dict) and re.fullmatch(r"[0-9a-f]{16}", str(bundle.get("nonce"))):
            nonce = bundle["nonce"]
        try:
            began = int((read(os.path.join(where, "started")) or "").strip())
            ended = os.path.getmtime(os.path.join(where, "exit"))
            start = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(began))
            elapsed = str(max(0, int(round(ended - began))))
        except (OSError, ValueError):
            pass
        verdict = (load_json(check) or {}).get("verdict") if check else None
        if verdict and isinstance(verdict, str) and re.fullmatch(r"[A-Z_]+", verdict):
            result = verdict
        model = "default" if isinstance(bundle, dict) else "<model>"
        self.step(f"write the call: line of {name} (role {role}): run= is the --run-dir above, under the tmp: path; "
                  "start and elapsed from the run_logged: line of `wait`",
                  self.J(f"call: {role} {name} {model} {result} {answer} run={where} nonce={nonce} start={start} "
                         f"elapsed={elapsed}"))
        self.mark()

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
        self.cleanup_checkouts("remove every call's checkout (of every tmp: call directory), head copies first, then "
                               "prune, before the tmp: paths go", every_call=True)
        leftovers = [t.split()[0] for _, t in self.all("tmp") if t.split()]
        self.step("remove the directories of the leftover tmp: lines: " + (", ".join(leftovers) or "none"), None)
        self.step("look at the base's CI for the merged commit; red: unblock.md, Red base", None)
        still = self.open_needs_human() if self.exists else []
        watch = [line for line in still if WATCH_LINE.match(str(line.get("text") or ""))]
        if watch:
            # DONE_WITH_WATCH — the watch is handed to a human; `done` waits for its closing.
            ids = ", ".join(line["id"] for line in watch)
            self.step(f"not done yet: the post-merge watch {ids} is open — the state stays `review` until a human "
                      f"closes it (`unblocked: {ids} — approved by <human>`); then run next_step.py again "
                      "(`do journal state` refuses `→ done` before that)", None)
        elif still:
            self.step("not done yet: needs_human " + ", ".join(line["id"] for line in still) + " open — `done` "
                      "only when every needs_human line is closed (SKILL.md, States)", None)
        else:
            self.step("done, when the report is DONE and no needs_human line is open",
                      self.J("state: review → done — merged"))
        self.step("closing step 6: end the session", self.J("session: end <agent> <model>"))
        self.cmd("release the task lock", 'python3 -B "$SKILL/scripts/lock.py" release "$LOCK"',
                 "handover.md, closing step 6")

    def queue(self):
        """handover.md, Landing open PRs: the queue journal land-<YYYYMMDD-HHMM>.md. Its own lock ($LOCK, the queue's)
        and `session: start` come first (`do journal` writes no line without them), then `land_queue:`; one PR at a
        time in that order: its PR → task runs, its task driven by next_step.py on its slug, and once its end is known
        the `land_item:` line; after the last, the final queue report and the end of the session."""
        lev = self.ev
        if not self.exists or not self.session_open_queue():
            self.cmd("take the queue's lock: only its holder writes the queue journal (SKILL.md, Task lock)",
                     'python3 -B "$SKILL/scripts/lock.py" acquire "$LOCK" --agent <agent>', "SKILL.md, Task lock")
            self.step("start the session on the queue journal", self.J("session: start <agent> <model>"))
        queue = [int(n) for n in re.findall(r"#([1-9]\d*)", self.newest("land_queue")[1] or "")]
        if not queue:
            self.step("the user's order, a stacked PR after the PR it is based on (handover.md, The queue journal)",
                      self.J("land_queue: #<a> #<b> …"))
            return
        items = {}
        for _, text in self.all("land_item"):
            found = re.match(r"#([1-9]\d*) slug=(\S+) result=(\S+)", text)
            if found:
                items[int(found.group(1))] = (found.group(2), found.group(3), text)
        self.done.append(f"land_queue {' '.join('#%d' % n for n in queue)}; ended: "
                         + (", ".join(f"#{n} {items[n][1]}" for n in queue if n in items) or "none"))
        if not os.path.isfile(os.path.join(lev, "gh-user.json")):
            self.cmd("the gh user, through run_logged.py (done_check.py reads it only from this run directory)",
                     f'python3 "$SKILL/scripts/run_logged.py" start {q(os.path.join(lev, "gh-user.run"))} --err '
                     f'{q(os.path.join(lev, "gh-user.err"))} -- gh api user\n'
                     f'python3 "$SKILL/scripts/run_logged.py" wait {q(os.path.join(lev, "gh-user.run"))} --max 120\n'
                     f'cp {q(os.path.join(lev, "gh-user.run", "out.log"))} {q(os.path.join(lev, "gh-user.json"))}',
                     "handover.md, Landing open PRs (PR → task)")
        heads = {}
        for n in queue:
            data = load_json(os.path.join(lev, f"pr-{n}.json"))
            heads[n] = data if isinstance(data, dict) else None
        stopped = {str((heads.get(n) or {}).get("headRefName")) for n in queue if n in items
                   and items[n][1] in ("stopped", "skipped")}
        for n in queue:
            if n in items:
                continue
            pr = heads[n]
            if pr is None:
                run = os.path.join(lev, f"pr-{n}.run")
                self.cmd(f"PR #{n} → task: read the PR through run_logged.py, then copy its out.log",
                         f'python3 "$SKILL/scripts/run_logged.py" start {q(run)} --err '
                         f'{q(os.path.join(lev, f"pr-{n}.err"))} -- gh pr view {n} --json number,title,body,state,'
                         'headRefName,headRefOid,baseRefName,isCrossRepository,closingIssuesReferences,author\n'
                         f'python3 "$SKILL/scripts/run_logged.py" wait {q(run)} --max 120\n'
                         f'cp {q(os.path.join(run, "out.log"))} {q(os.path.join(lev, f"pr-{n}.json"))}',
                         "handover.md, Landing open PRs (PR → task)")
                return
            base = str(pr.get("baseRefName") or "")
            if base in stopped:
                parent = next(m for m in queue if str((heads.get(m) or {}).get("headRefName")) == base)
                self.step(f"#{n} is based on #{parent}, which stopped: it is skipped (handover.md, Order)",
                          self.J(f"land_item: #{n} slug=pr-{n} result=skipped — depends on #{parent}"))
                stopped.add(str(pr.get("headRefName")))
                continue
            if pr.get("isCrossRepository"):
                self.step(f"#{n}'s head is in a fork: not adopted (handover.md, A PR with no journal is adopted)",
                          self.J(f"needs_human: land #{n} — its head is in a fork"))
                self.step("and its item", self.J(f"land_item: #{n} slug=pr-{n} result=stopped — fork PR"))
                return
            head = str(pr.get("headRefName") or "")
            own = re.fullmatch(r"task/([a-z0-9][a-z0-9-]{0,39})", head)
            slug = own.group(1) if own and os.path.isfile(os.path.join(self.tasks, f"{own.group(1)}.md")) \
                else f"pr-{n}"
            end = queue_end(self.tasks, slug)
            if end:
                self.step(f"#{n}'s task {slug} has ended ({end}): its item in the queue journal",
                          self.J(f"land_item: #{n} slug={slug} result={end}"))
                return
            self.step(f"PR #{n} is next in the queue: its task {slug} runs to its end (merged, or stopped) before the "
                      "next PR starts (handover.md, Order); run next_step.py on it",
                      self.fill(f'python3 -B "$SKILL/scripts/next_step.py" --root "$ROOT" --slug {q(slug)}'), None)
            return
        self.step("the final queue report, after the last PR, in the language of report_lang, printed in full and "
                  "saved as report.md in the queue's evidence directory: one table row per PR (slug, result, verdict "
                  "log, CI, receipt), then every open needs_human: line of every task of the queue and of the queue "
                  "journal (handover.md, The final queue report)", None)
        self.step("end the session on the queue journal", self.J("session: end <agent> <model>"))
        self.cmd("release the queue's lock", 'python3 -B "$SKILL/scripts/lock.py" release "$LOCK"',
                 "handover.md, closing step 6")

    def session_open_queue(self):
        sessions = self.all("session")
        return bool(sessions) and sessions[-1][1].startswith("start")

    def drive_split(self, state):
        """The root task of a split. Not yet `split`: the unblock[T4] line (when missing) and the state
        line `<current> → split — <n> subtasks`. Then the first subtask (in split: order, its prerequisite first) that
        is not `done` is driven by next_step.py on its own slug; when every subtask is `done`, `split → done`."""
        subs = split_subtasks(self.lines)
        if state != "split":
            if not any(p == "unblock[T4]" for p, _ in self.lines):
                self.step("T4 is written before the split (unblock.md, T4)",
                          self.J("unblock[T4] stuck digest=<digest>: diff_too_large — split the change"))
            if len(subs) < 2:
                self.step(f"{len(subs)} split: line(s): a split has 2 to 4 subtasks (plan.md §9); write the rest",
                          self.J("split: <sub slug>[ after <sub slug>] — <title>"))
                return
            self.step(f"the root waits on its {len(subs)} subtasks (SKILL.md, States: any but done → split)",
                      self.J(f"state: {state} → split — {len(subs)} subtasks"))
        states = {sub: subtask_state(self.tasks, sub) for sub, _, _ in subs}
        self.facts_split = {sub: states[sub] or "not started" for sub, _, _ in subs}
        open_subs = [(sub, after, title) for sub, after, title in subs if states[sub] != "done"]
        if not open_subs:
            self.done.append("every subtask done: " + ", ".join(sub for sub, _, _ in subs))
            self.step("every subtask the split: lines name is done: the root is done (SKILL.md, States: split → done)",
                      self.J(f"state: split → done — {len(subs)} subtasks done"))
            return
        sub, after, title = open_subs[0]
        while after and states.get(after) not in (None, "done") and after != sub and \
                any(s == after for s, _, _ in open_subs):
            sub, after, title = next(x for x in open_subs if x[0] == after)
        self.done.append(f"subtasks done: {len(subs) - len(open_subs)}/{len(subs)}")
        started = states[sub] is not None
        self.step(f"drive subtask {sub} ({'state ' + states[sub] if started else 'not started'}): every station 1–7 "
                  "on its own journal, branch and PR (plan.md §9); its journal starts with "
                  f"`request: subtask of {self.slug} — {title}`; run next_step.py on it",
                  self.fill(f'python3 -B "$SKILL/scripts/next_step.py" --root "$ROOT" --slug {q(sub)}'), None)
        if after and states.get(after) != "done":
            self.step(f"{sub} depends on {after}: it starts from {after}'s head only once {after} has a CLEAR gate and "
                      "a PASS review (plan.md §9, stacked PR)", None)

    def blocked(self):
        i, text = self.newest("state")
        found = re.match(r"[a-z]+ → blocked(?: — (.*))?$", text or "")
        why = (found.group(1) or "").strip() if found else ""
        try:
            import build_prompt
            resume = build_prompt.is_resume
        except Exception:                       # noqa: BLE001  (cannot tell a resume: every line is the user's)
            resume = lambda t: False            # noqa: E731
        answered = [t for _, _, t in self.after(i, "unblocked") if not resume(t)]
        if self.adopted is not None and re.match(r"code of \S+ needs approval\b", why) and self.untrusted_code_steps():
            answered = []                       # back to ready only once both approval lines count
        if answered:
            # The user came back (`unblocked:` with their words or an approval): blocked → ready
            # (SKILL.md, States); words that change an AC or the scope void plan_approved (station 1 again).
            still = [line["id"] for line in self.open_needs_human()]
            self.step("the user unblocked it (" + answered[-1][:80] + "): back to ready (SKILL.md, States: blocked → "
                      "ready)" + (f"; still open: {', '.join(still)}" if still else ""),
                      self.J("state: blocked → ready — unblocked: " + " ".join(answered[-1].split())[:120]))
            self.step("then run next_step.py again for that state's station", None)
            return
        self.step("blocked: say what blocks it (the newest state line and the open needs_human lines); a later "
                  "`unblocked:` line or a resumed infra/quota/T3 stop brings it back to ready (SKILL.md)", None)
        # unblock.md "When stopping": a stop whose reason is not infra or budget_exceeded (nor
        # the T3 hand-off, which asks for its own fresh session) proposes a change of author to the human.
        asked = any(re.match(r"open \S+ and type ", t) for _, _, t in self.after(i, "needs_human"))
        if why and not re.match(r"(?:infra|budget_exceeded|T3 hand-off|quota|code of \S+ needs approval)\b", why) \
                and not asked:
            authors = self.author_providers() or {PROVIDER.get(self.author)}
            other = next((FILE_AGENT[a] for a in AGENTS if PROVIDER[a] not in authors and not self.excluded(a)),
                         "<agent>")
            self.step("propose a change of author (unblock.md, When stopping; reviewers.md, Changing the author)",
                      self.J(f'needs_human: open {other} and type "/auto-agent-skill continue task {self.slug}"'))
        if not self.newest("handover")[1] or self.newest("handover")[0] < (i or 0):
            # A blocked task still runs closing steps 1, 3, 4 and 6 (handover.md, "A blocked task"):
            # done_check without --merged when its review never ended, report-check, then the handover: line.
            if self.receipt:
                merged = isinstance(self.merged, dict) and self.merged_current(self.merged, *self.review_round())
                self.done_check_cmd("closing step 1 of a blocked task: the missing list"
                                    + ("" if merged else " (its review never ended: no --merged, the item `no "
                                       "review result`)"), merged=merged, forge=bool(self.number))
                self.step("closing step 3: write $EV/report.md, NOT DONE (line 1 from done-check.json "
                          "report_first_line; section 5 opens with `[blocked] <task title>: …` and `Tried: …`)", None)
                self.report_steps()
            self.step("a blocked task still writes the report and the handover line (handover.md, closing steps 3, "
                      "4, 6)", self.J("handover: NOT DONE head=<sha|none> diff=<fingerprint|none> report=<path>"))
        if self.session_open:
            self.step("closing step 6: end the session", self.J("session: end <agent> <model>"))
            self.cmd("release the task lock", 'python3 -B "$SKILL/scripts/lock.py" release "$LOCK"',
                     "handover.md, closing step 6")

    def independence(self):
        """The number of independent providers that may sit a seat (callable, confined, not the author's), 2, 1
        or 0, and why. preflight.json's `independence` (an int, or {"level", "why", "config_line"}) when it has one;
        the journal can only lower it (a reviewer_down: line): the lower of that and what next_step counts."""
        pre = load_json(os.path.join(self.ev, "preflight.json")) if self.exists else None
        given = (pre or {}).get("independence") if isinstance(pre, dict) else None
        level = why = line = None
        if isinstance(given, dict):
            level, why, line = given.get("level"), given.get("why"), given.get("config_line")
        elif isinstance(given, int) and not isinstance(given, bool):
            level = given
        if isinstance(pre, dict):
            # preflight.py writes `independence_why` and `independence_raise` (the .aas/config lines that raise it).
            if why is None and isinstance(pre.get("independence_why"), str):
                why = pre["independence_why"]
            raise_lines = pre.get("independence_raise")
            if line is None and isinstance(raise_lines, list) and raise_lines \
                    and all(isinstance(r, str) for r in raise_lines):
                line = "; ".join(raise_lines)
            if line is None and isinstance(pre.get("independence_config_line"), str):
                line = pre["independence_config_line"]
        counted = reasons = None
        if self.exists and self.author in PROVIDER:
            seated = self.callable_agents()
            counted = min(2, len(seated))
            reasons = []
            for agent in AGENTS:
                if agent in seated:
                    continue
                if PROVIDER[agent] in (self.author_providers() or {PROVIDER[self.author]}):
                    reasons.append(f"{FILE_AGENT[agent]}: the author's provider")
                else:
                    reasons.append(f"{FILE_AGENT[agent]}: {self.policy_reason(agent) or 'down or not confined'}")
            if line is None and counted < 2 and self.excluded("agy") == "web search not accepted (config)" \
                    and PROVIDER["agy"] not in (self.author_providers() or {PROVIDER[self.author]}):
                line = "add to .aas/config: web_search_ok: antigravity"
        known = [n for n in (level, counted) if isinstance(n, int)]
        if isinstance(level, int) and isinstance(counted, int) and counted < level and reasons:
            why = "; ".join(reasons) + (f" (preflight said {level}: {why})" if why else f" (preflight said {level})")
        return {"level": min(known) if known else None, "preflight": level, "counted": counted,
                "why": why or ("; ".join(reasons) if reasons else None), "config_line": line,
                "merge_eligible": bool(known) and min(known) >= 2}

    def checklist(self):
        """Where the task is in references/checklists.md: the tier's section and its first numbered step
        that names the current station (`station <n>`, or a range `stations <a>–<b>`)."""
        path = os.path.join(self.skill, "references", "checklists.md")
        out = {"file": path, "tier": self.tier, "station": self.station, "step": None, "text": None}
        text = read(path)
        if text is not None and self.station == 0:
            # START — station 0, every tier: the tier is not known yet.
            lines = text.splitlines()
            at = next((i for i, line in enumerate(lines) if line.startswith("**START")), None)
            if at is not None:
                first = next((line for line in lines[at + 1:] if re.match(r"\s*1\.\s", line)), lines[at])
                out.update(step=1, text=(lines[at].strip("*").split("**")[0] + ": " +
                                         re.sub(r"^\s*1\.\s+", "", first))[:240], block="START")
                return out
        if text is None or not self.tier or not isinstance(self.station, int):
            out["note"] = "no checklists.md" if text is None else "no tier or station yet"
            return out
        section = None
        for line in text.splitlines():
            if re.match(r"#+\s", line):
                section = re.search(r"(?<![A-Za-z])" + re.escape(self.tier) + r"(?![A-Za-z])", line) is not None
                continue
            found = re.match(r"\s*(\d+)\.\s+(.*)", line)
            if not (section and found):
                continue
            for a, b in re.findall(r"[Ss]tations?\s+(\d)(?:\s*(?:[–-]|to|and)\s*(\d))?", found.group(2)):
                if int(a) <= self.station <= int(b or a):
                    out.update(step=int(found.group(1)), text=found.group(2)[:240])
                    return out
        out["note"] = f"no step of tier {self.tier} names station {self.station}"
        return out

    def reads(self):
        """The `read:` pointers of this station's agent work (READS), conditions included."""
        st, keys = getattr(self, "station", None), []
        keys.append(st)
        if st == 1 and any("challenger" in (n.get("why") or "") or "plan-check" in (n.get("cmd") or "")
                           for n in self.next):
            keys.append((1, "challenge"))
        if st == 4 and self.plan_json and sorted(a for a in self.active_areas() if a != "UI"):
            keys.append((4, "areas"))
        if st == 4 and self.receipt and self.receipt.get("result") not in (None, "CLEAR"):
            keys.append((4, "failed"))
        if st == 5 and (any(p == "audit_rework" for p, _ in self.lines)
                        or str((getattr(self, "merged", None) or {}).get("result")) == "REWORK"):
            keys.append((5, "rework"))
        out = []
        for key in keys:
            for rel, heading in READS.get(key, []):
                if f"{rel}§{heading}" not in out:
                    out.append(f"{rel}§{heading}")
        return out

    def output(self):
        self.read_list = self.reads()
        return dict({"read": self.read_list}, **self.output_body())

    def output_body(self):
        facts = {"root": self.root, "slug": self.slug, "journal": self.journal_path, "plan": self.plan,
                 "draft": self.draft, "ev": self.ev, "lock": self.lock, "runs": self.runs, "worktree": self.wt}
        if self.station == "queue":             # a landing queue's journal: its PRs' tasks hold the facts
            facts["queue"] = [int(n) for n in re.findall(r"#([1-9]\d*)", self.newest("land_queue")[1] or "")]
            return {"state": self.state, "station": self.station, "tier": None, "land": "merge", "checklist": None,
                    "independence": None, "facts": facts, "done": self.done, "next": self.next,
                    "waiting": self.waiting}
        if self.exists:
            facts["budget"] = self.budget()
            facts["budget"]["left"] = self.budget_left(facts["budget"].get("root_journal"))
            facts.update({"base": self.base, "base_sha": self.base_sha, "head": self.head,
                          "fingerprint": self.fingerprint, "bound_diff": self.bind_diff(), "gate_dir": self.g,
                          "author": self.author, "kind": self.kind, "call_dir": self.w, "pr_number": self.number,
                          "head_branch": self.head_branch,
                          "report_first_line": (self.done_check or {}).get("report_first_line"),
                          "receipt": {k: v for k, v in (self.receipt or {}).items() if k != "text"} or None})
            if getattr(self, "facts_split", None):
                facts["split"] = self.facts_split   # each subtask's state (`not started` before its journal)
        return {"state": self.state, "station": self.station, "tier": self.tier, "land": self.land,
                "checklist": self.checklist(), "independence": self.independence(), "facts": facts,
                "done": self.done, "next": self.next, "waiting": self.waiting}


# ---- read pointers (`read: <file>§<heading>`) and the metrics line --------------------------------------------
# What each station's agent work reads: only these sections, never a whole reference. Keys: a station, or
# (station, condition) for a section read only when the condition holds (Task.reads).
READS = {
    0: [("SKILL.md", "0. Fix the spec (ready)")],
    1: [("references/plan.md", "2. The plan contract"), ("references/plan.md", "3. Tier — by rule, not by feel"),
        ("references/production.md", "1. Which areas apply")],
    (1, "challenge"): [("references/plan.md", "5. The challenge"), ("references/plan.md", "7. The rounds")],
    2: [("SKILL.md", "2. Worktree and branch")],
    3: [("SKILL.md", "3. Write (running)")],
    4: [("references/gate.md", "How the result is computed")],
    (4, "areas"): [("references/production.md", "2. Rules per area")],
    (4, "failed"): [("references/unblock.md", "T1 — Classify")],
    5: [("references/review.md", "2. Two things to do first, without spending a reviewer")],
    (5, "rework"): [("references/review.md", "11. Rework")],
    6: [("references/handover.md", "PR body")],
    7: [("references/handover.md", "Report template"), ("references/handover.md", "When `DONE` may be written")],
    8: [("references/handover.md", "Closing station 7, and station 8")],
    "blocked": [("references/unblock.md", "T2 to T5 — the next step by class")],
    "split": [("references/unblock.md", "T4 — Split"), ("references/plan.md", "9. Splitting a task")],
}


def doc_section(skill, rel, heading):
    """The text of `## <heading>` (any level) of the skill doc `rel`, to the next heading of the same or a higher
    level (_docs.section when it has it). Raises ValueError when the heading is missing."""
    path = os.path.join(skill, rel)
    try:
        import _docs
        section = getattr(_docs, "section", None)
    except Exception:                           # noqa: BLE001
        section = None
    if section:
        return section(path, heading)
    lines = (read(path) or "").split("\n")
    for i, line in enumerate(lines):
        found = re.match(r"(#{1,6}) (.+?)\s*$", line)
        if found and found.group(2) == heading:
            level, out = len(found.group(1)), [line]
            for nxt in lines[i + 1:]:
                deeper = re.match(r"(#{1,6}) ", nxt)
                if deeper and len(deeper.group(1)) <= level:
                    break
                out.append(nxt)
            return "\n".join(out) + "\n"
    raise ValueError(f"{rel} has no heading {heading!r}")


def read_bytes(skill, pointers):
    """The byte size of each pointed section, summed (a pointer that resolves nowhere counts 0)."""
    total = 0
    for pointer in pointers:
        rel, _, heading = pointer.partition("§")
        try:
            total += len(doc_section(skill, rel, heading).encode("utf-8"))
        except (ValueError, OSError):
            pass
    return total


def write_metrics(task, mode, began, executed=0, journal_auto=0):
    """One line of $ROOT/.aas/tasks/<slug>.metrics.jsonl per invocation (budget.py and retro.py read it); written only
    where the task folder stands, never fatal."""
    if not os.path.isdir(task.tasks):
        return
    pointers = getattr(task, "read_list", None) or []
    agent = [s for s in task.next if not task.marks.get(id(s)) or not s.get("cmd")]
    line = {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "station": getattr(task, "station", None),
            "mode": mode, "executed": executed,
            "agent_steps": len([s for s in agent if not (task.marks.get(id(s)) or {}).get("note")]),
            "journal_auto": journal_auto, "read": pointers, "read_bytes": read_bytes(task.skill, pointers),
            "secs": round(time.time() - began, 1)}
    try:
        with open(os.path.join(task.tasks, f"{task.slug}.metrics.jsonl"), "a", encoding="utf-8") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        pass


# ---- next_step.py do <action>: one step of the text done by a script, every check of that step kept ------------

class Refuse(Exception):
    pass


STATES = ("new", "ready", "running", "gating", "review", "done", "blocked", "split")
# SKILL.md, States and the journal: the straight line and the other moves; any state may go to ready or blocked.
MOVES = {("new", "ready"), ("ready", "running"), ("running", "gating"), ("gating", "review"), ("review", "done"),
         ("gating", "running"), ("review", "running"), ("review", "gating"), ("blocked", "ready"), ("split", "done")}
# Any state but `done` (and `split` itself) may go to `split` after T4's unblock[T4] and split: lines;
# `split → done` only when every subtask the split: lines name is done (check_line).
HEX = r"[0-9a-f]{7,64}"
WHO = r"(?:claude|grok|antigravity)"
# The journal forms of SKILL.md's table (and unblock.md's `unblock[T#]`), as each line's text must read after its
# prefix. A kind not here is refused; `request` and `gate_diagnostic` may run over several lines.
FORMS = {
    "session": r"(?:start|end) " + WHO + r" \S+(?: .+)?|end \(inferred\)",
    "state": r"[a-z]+ → [a-z]+ — .+",
    "request": r"(?s)\S.*",
    "preflight": WHO + r" confined=(?:yes|no) images=(?:yes|no) flags=(?:ok|missing\b.*?) env=clean(?: .+)?",
    "derived": r"(?:scope|priority|kind|base) = .+ — (?:from \".+\"|default)",
    "spec": r"\S.*",
    "plan_round": r"wave=[1-9]\d* round=[1-9]\d* open=\S+ verdict=\S+ result=(?:CONVERGED|NOT_CONVERGED|NEEDS_DECISION)"
                  r" deadlock=(?:none|[1-5])(?: .+)?",
    "plan_approved": r".+ sha256=[0-9a-f]{64}",
    "steer": r"land=(?:merge|pr)|(?!land=)\S.*",          # S1: the land steer is bare, one line, nothing after
    "snapshot": HEX,
    "gate": r"(?:CLEAR|BLOCKED|UNVERIFIED) head=" + HEX + r" mode=(?:scoped|full) — .+",
    "review": r"\S+ .+? P0=\d+ P1=\d+ head=" + HEX + r" diff=[0-9a-f]{64}",
    "call": r"\S+ " + WHO + r" \S+ .+ run=\S+(?: nonce=[0-9a-f]{16})? start=\S+ elapsed=\d+(?:\.\d+)?(?: — .+)?",
    "vote_self": r"Q[1-9]\d* " + WHO + r" \d+",
    "repro": r"not run — .+",
    "CI": r".+ runs .+ \(.+:\d+(?:-\d+)?\)|none — .+|running",
    "exited": r"\S+ (?:\d+|lost)|session — .+",
    "worktree_files": r"missing .+",
    "red_seen": r"adopted " + HEX + r"|.+ " + HEX + r" exit \d+",
    "rebased": HEX + r" -> " + HEX,
    "guard_pinned": r".+ " + HEX,
    "red_signal_amended": r".+ \| .+ → .+ \| .+",
    "tmp": r"/.*",
    "reviewer_down": WHO + r"(?: — .+)?",
    "reviewer_up": WHO + r"(?: .+)?",
    "root_cause": r"\S.*",
    "narrowed": r"dropped AC-\S+ — .+",
    "split": r"[a-z0-9][a-z0-9-]{0,39}(?: after [a-z0-9][a-z0-9-]{0,39})? — .+",
    "audit_rework": r"\S.*",
    # `unblock[T<n>] <class> digest=<12 hex|none>: <text>`, <class> one word of T1 (`stuck` for each
    # `stuck: <why>` class, whose <why> opens the text: `unblock[T4] stuck digest=<d>: diff_too_large — …`).
    "unblock": r"[a-z_]+ digest=(?:[0-9a-f]{12}|none): \S.{0,299}",
    "gate_diagnostic": r"(?s)\S.*",
    "ladder reset": r"\S.*",
    "no_change": r"\S.*",
    # budget.py's last line, the wall clock included when it prints it.
    "budget_exceeded": r".+ \(steps \d+/10, active \d+/\d+ min(?:, wall \d+/\d+ h)?\)",
    "decision": r"Q[1-9]\d* .+",
    "friction": r"(?:tool|rule|reviewer|env|wait) — .+ — cost \d+ min(?:, \d+ calls?)?(?: — fix: .+)?",
    "needs_human": r"\S.*",
    "unblocked": r"\S.*",
    "merge_verdict": r"(?:APPROVE_MERGE|BLOCK — .+) " + WHO + r" r[1-9]\d* head=" + HEX + r" file=\S+",
    "pr": r"#[1-9]\d* \S+",
    # A DONE WITH WATCH report is journaled as the one token DONE_WITH_WATCH, never as `DONE …`
    "handover": r"(?:DONE|DONE_WITH_WATCH|DONE WITH WATCH|NOT DONE) head=\S+ diff=\S+ report=\S+",
    "land_queue": r"#[1-9]\d*(?: #[1-9]\d*)*",
    "land_item": r"#[1-9]\d* slug=\S+ result=(?:merged \S+|stopped — .+|skipped — depends on #[1-9]\d*)",
    # The merged expand step of an expand/contract migration (static_check DATA-002 reads it):
    # `expand_task: <slug|PR #n> — <what it expanded>`; a slug must name a task of this repo whose state is done.
    "expand_task": r"(?:[a-z0-9][a-z0-9-]{0,39}|PR #[1-9]\d*) — \S.*",
    "stashed": r"aas [a-z0-9][a-z0-9-]{0,39} resume [0-9a-f]{7,40} — \d+ paths, state [a-z]+",
}
MULTILINE = ("request", "gate_diagnostic")
# production.md §5 / done_check.py WATCH: the needs_human line that hands the post-merge watch to a human (any line
# that opens `post-merge watch` counts here, so `done` waits for more lines, never fewer).
WATCH_LINE = re.compile(r"^\s*post-merge watch\b", re.I)
MACHINE_FIELDS = ("changes_ac", "widens_scope", "user_visible", "locked_path")


def opts_of(argv, names, flags=()):
    """{--name: value} of `argv` for the value options `names` and the bare flags `flags`; the rest, in order."""
    out, rest, i = {n: None for n in names}, [], 0
    out.update({f: False for f in flags})
    while i < len(argv):
        arg = argv[i]
        if arg in flags:
            out[arg] = True
            i += 1
        elif arg in names:
            if i + 1 >= len(argv) or out[arg] is not None:
                raise Refuse(f"{arg} needs one value, given once")
            out[arg] = argv[i + 1]
            i += 2
        else:
            rest.append(arg)
            i += 1
    return out, rest


def task_of(opts):
    root, slug = opts.get("--root"), opts.get("--slug")
    if not root or not slug:
        raise Refuse("--root ROOT and --slug SLUG are required")
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise Refuse(f"--root {root} is not a directory")
    if not SLUG.fullmatch(slug):
        raise Refuse(f"--slug {slug!r}: lower-case letters, digits and hyphens, at most 40")
    return Task(root, slug, os.path.abspath(opts.get("--skill") or os.path.dirname(HERE)))


def lock_is_mine(task):
    """SKILL.md, Task lock: only the session that holds the lock writes the task's journal."""
    try:
        import lock
        mine = lock.chain()
        record, unreadable = lock.read_lock(task.lock)
        word, reason, ours = lock.judge(task.lock, record, unreadable, mine)
    except Exception as err:                    # noqa: BLE001  (lock.py's BadInput: no chain, no ps)
        raise Refuse(f"cannot tell whose the task lock is ({err}): lock.py acquire exits 2 the same way")
    if not ours:
        raise Refuse(f"the task lock is not this session's ({word} — {reason}); take it first: "
                     f"python3 -B \"$SKILL/scripts/lock.py\" acquire {q(task.lock)} --agent <agent>")


def call_in_flight(w):
    """reviewers.md step 4: between the read-only listing before a call and the one after it, no journal line and
    no evidence file of the task is written. True while ro-before.txt is newer than ro-after.txt (or alone)."""
    if not w:
        return False
    before, after = os.path.join(w, "io", "ro-before.txt"), os.path.join(w, "io", "ro-after.txt")
    return os.path.isfile(before) and (not os.path.isfile(after) or os.path.getmtime(after) < os.path.getmtime(before))


def blocked_from(lines):
    """The <from> of the newest `state: <from> → blocked — …` line of (prefix, text) pairs, or None."""
    for prefix, text in reversed(lines):
        found = re.match(r"([a-z]+) → blocked\b", text) if prefix == "state" else None
        if found:
            return found.group(1)
    return None


def resumed_since_block(lines):
    """True when an `unblocked:` resume (build_prompt.is_resume) follows the newest `→ blocked` state line."""
    import build_prompt
    at = max((i for i, (p, t) in enumerate(lines) if p == "state" and re.match(r"[a-z]+ → blocked\b", t)),
             default=None)
    return at is not None and any(p == "unblocked" and build_prompt.is_resume(t) for p, t in lines[at + 1:])


def check_line(task, kind, text):
    """Refuse unless `<kind>: <text>` is a form SKILL.md defines and may come next in this journal."""
    import build_prompt
    import _secrets
    if kind not in FORMS and not re.fullmatch(r"unblock\[T[1-5]\]", kind):
        raise Refuse(f"unknown journal kind {kind!r}: one of {', '.join(sorted(FORMS))} or unblock[T<1-5>]")
    base = "unblock" if kind.startswith("unblock[") else kind
    if not _journal.breaks_only_on_newline(text):
        # \r, \x0b, \x0c, \x1c-\x1e, \x85, U+2028 and U+2029 split a line for str.splitlines() and for a
        # universal-newline open(): one such character would make a reader see a second, forged entry.
        raise Refuse(f"the `{kind}:` text holds a line break other than \"\\n\" "
                     f"({sorted(set(_journal.LINE_BREAKS.findall(text)) or ['?'])!r}); write plain lines")
    if "\n" in text and base not in MULTILINE:
        raise Refuse(f"a `{kind}:` line is one line")
    for extra in text.split("\n")[1:]:
        if _journal.JOURNAL_STAMP.match(extra) or _journal.opens_entry(extra):
            raise Refuse(f"a later line of this `{kind}:` text would be read as a journal line of its own: {extra[:60]!r}")
        smuggled = _journal.smuggled_prefix(extra)
        if smuggled:
            # A later line never holds a journal prefix with its colon anywhere, so no reader (one that
            # lets a word or indentation stand before the prefix included) reads it as an entry.
            raise Refuse(f"a later line of this `{kind}:` text holds the journal prefix {smuggled.group(0)!r}: "
                         f"{extra[:60]!r}; rephrase it (no `<prefix>:` after the first line)")
    if not re.fullmatch(FORMS[base], text.strip() if base not in MULTILINE else text):
        raise Refuse(f"`{kind}: {text[:80]}` is not the form SKILL.md writes for `{kind}:` ({FORMS[base]})")
    if len(text) > 300 and base in ("friction",):
        raise Refuse("a `friction:` line is at most 300 characters")
    # has_secret_value is sec_002 on free text plus the unquoted form anywhere (`password=hunter22`);
    # only the redaction marker `[REDACTED]` is not a value.
    if _secrets.has_credential(text) or _secrets.has_secret_value(text):
        raise Refuse("the line holds a credential or a secret-like value; a journal never does (SKILL.md, Secrets)")
    lines = task.lines
    if not task.exists:
        if not (kind == "session" and text.startswith("start ")):
            raise Refuse("a new journal starts with `session: start <agent> <model>` (SKILL.md station 0)")
        return
    if kind == "expand_task":
        named = text.split(" — ", 1)[0].strip()
        if not named.startswith("PR #"):
            if named == task.slug:
                raise Refuse("expand_task: names the task's own slug; it names the earlier, merged expand step")
            state = subtask_state(task.tasks, named)
            if state != "done":
                raise Refuse(f"expand_task: {named} names no task of this repo in state done ("
                             + ("no journal .aas/tasks/" + named + ".md" if state is None else f"its state is {state}")
                             + "); name its merged PR as `PR #<n>` instead")
    if kind == "request" and any(p == "request" for p, _ in lines):
        raise Refuse("the journal already has its `request:` line; it is never written twice or edited")
    if kind == "state":
        old, new = re.match(r"([a-z]+) → ([a-z]+)", text).groups()
        states = [re.search(r"(?:→|->)\s*([a-z_]+)", t) for p, t in lines if p == "state"]
        now = ([s.group(1) for s in states if s] or ["new"])[-1]
        if old not in STATES or new not in STATES:
            raise Refuse(f"states are {', '.join(STATES)}")
        if old != now:
            raise Refuse(f"the task is `{now}`, not `{old}`: a state line starts from the current state")
        back = blocked_from(lines) if old == "blocked" else None
        if old == "blocked" and new != "ready":
            # SKILL.md, States: `blocked` → the state before it, only after a resume of the stop that blocked it.
            if new != back or not resumed_since_block(lines):
                raise Refuse(f"`blocked → {new}`: a blocked task goes back to `{back or '?'}` (the <from> of the newest "
                             "`state: <from> → blocked` line) only after its `unblocked: quota|infra|t3 — resumed by "
                             "<agent>` line; else `blocked → ready` with the user's words")
        elif (old, new) not in MOVES and new not in ("ready", "blocked", "split"):
            raise Refuse(f"`{old} → {new}` is not a move of SKILL.md's state table")
    if kind == "spec":
        head = re.split(r"(?<!\S)(?:AC-\d+:|nfr:)", text, maxsplit=1)[0]
        # bugfix=y|n is required (done_check.py, check_review.py: a bug fix needs repro and ROOT-CAUSE).
        for key, pattern in (("kind", r"kind=(?:behaviour|refactor|config|docs)"), ("priority", r"priority=P[0-3]"),
                             ("scope", r"scope=\S+"), ("bugfix", r"bugfix=[yn]")):
            if not re.search(r"(?<!\S)" + pattern + r"(?!\S)", head):
                raise Refuse(f"the spec: line needs `{pattern}` before its first AC and nfr: (SKILL.md station 0; "
                             "gate_receipt.py exits 2 without kind, priority and scope; done_check.py needs bugfix=y|n)")
        if len(re.findall(r"(?<!\S)bugfix=", text)) != 1:
            raise Refuse("the spec: line carries `bugfix=y|n` exactly once")
    if kind == "state" and re.match(r"[a-z]+ → split\b", text):
        # `<current> → split` only after T4: its unblock[T4] line and 2 to 4 split: lines (plan.md §9);
        # a subtask does not split again; `done` never goes back.
        subs = split_subtasks(lines)
        if old == "done":
            raise Refuse("a done task is never split")
        if not any(p == "unblock[T4]" for p, _ in lines):
            raise Refuse("`→ split` comes after the `unblock[T4] stuck digest=<d>: … — split the change` line "
                         "(unblock.md, T4)")
        if not 2 <= len(subs) <= 4:
            raise Refuse(f"`→ split` needs 2 to 4 `split: <sub slug>[ after <sub slug>] — <title>` lines (plan.md §9); "
                         f"the journal has {len(subs)}")
        requests = [t for p, t in lines if p == "request"]
        if requests and re.match(r"subtask of\s", requests[0]):
            raise Refuse("a subtask does not split again (plan.md §9): T5, `subtask depth limit reached`")
    if kind == "state" and re.match(r"split → ", text) and not re.match(r"split → (?:done|blocked|ready)\b", text):
        raise Refuse("a split root goes only to done (every subtask done), blocked or ready")
    if kind == "state" and re.match(r"split → done\b", text):
        subs = split_subtasks(lines)
        undone = [sub for sub, _, _ in subs if subtask_state(task.tasks, sub) != "done"]
        if not subs or undone:
            raise Refuse("`split → done` only when every subtask the split: lines name is done; not done: "
                         + (", ".join(undone) or "no split: line"))
    if kind == "state" and re.match(r"[a-z]+ → done\b", text):
        # SKILL.md, States: `done` only when every needs_human line is closed; a DONE_WITH_WATCH
        # task reaches done only after a human closes its post-merge watch line.
        try:
            import done_check
            numbered, _, _ = done_check.needs_human_lines(lines)
        except Exception as err:                # noqa: BLE001  (cannot tell what is open: never done)
            raise Refuse(f"cannot number the needs_human lines (done_check.py: {err}); `→ done` is refused")
        still = [line for line in numbered if line["closed_by"] is None]
        watch = [line for line in still if WATCH_LINE.match(str(line["text"]))]
        if watch:
            ids = ", ".join(line["id"] for line in watch)
            raise Refuse(f"the post-merge watch {ids} is open (DONE_WITH_WATCH): the task reaches done only after a "
                         f"human closes it (`unblocked: {ids} — approved by <human>`)")
        if still:
            raise Refuse("needs_human " + ", ".join(line["id"] for line in still) + " still open: `done` only when "
                         "every needs_human line is closed (SKILL.md, States)")
    if kind == "handover":
        token = "DONE_WITH_WATCH" if text.startswith("DONE WITH WATCH ") else text.split()[0]
        try:
            import done_check
            numbered, _, _ = done_check.needs_human_lines(lines)
        except Exception:                       # noqa: BLE001
            numbered = None
        dc = load_json(os.path.join(task.ev, "done-check.json"))
        first = dc.get("report_first_line") if isinstance(dc, dict) else None
        if token == "DONE" and first == "DONE WITH WATCH":
            raise Refuse("done-check.json's report_first_line is DONE WITH WATCH: the handover token is "
                         "DONE_WITH_WATCH, never DONE (handover.md)")
        if token == "DONE_WITH_WATCH":
            if numbered is None:
                raise Refuse("cannot number the needs_human lines (done_check.py): DONE_WITH_WATCH is refused")
            if not any(line["closed_by"] is None and WATCH_LINE.match(str(line["text"])) for line in numbered):
                raise Refuse("DONE_WITH_WATCH needs an open `needs_human: post-merge watch of <signals> for "
                             "<duration>` line (production.md §5); with none, the handover is DONE or NOT DONE")
    if kind == "narrowed" and any(p == "narrowed" for p, _ in lines):
        raise Refuse("a task is narrowed once (SKILL.md journal table)")
    if kind == "decision":
        qid = text.split()[0]
        if any(p == "decision" and t.split()[:1] == [qid] for p, t in lines):
            raise Refuse(f"{qid} already has its decision: line; it is written once and never edited")
        klass = re.search(r"(?<!\S)class(?::\s*|=)(big|small)(?![\w])", text)
        if not klass:
            raise Refuse("a decision: line says `class=big|small` (or `class: big|small`)")
        fields = {f: re.search(r"(?<!\S)" + f + r"=([yn])(?!\S)", text) for f in MACHINE_FIELDS}
        missing = [f for f, m in fields.items() if not m]
        if missing:
            raise Refuse(f"a decision: line carries {', '.join(f + '=y|n' for f in MACHINE_FIELDS)}; missing: "
                         f"{', '.join(missing)}")
        if klass.group(1) == "small" and any(m.group(1) == "y" for m in fields.values()):
            raise Refuse("a decision with a `y` field is big: vote first (SKILL.md, How to vote)")
        if klass.group(1) == "big" and not any(p == "vote_self" and t.split()[:1] == [qid] for p, t in lines):
            raise Refuse(f"a big decision needs your `vote_self: {qid} …` line first, written before anyone is called")
    if kind == "vote_self":
        qid = text.split()[0]
        if any(p == "decision" and t.split()[:1] == [qid] for p, t in lines):
            raise Refuse(f"{qid} is decided already: vote_self comes before the calls and the decision: line")
    if kind == "unblocked":
        ids = re.match(r"(N[1-9]\d*(?:,\s*N[1-9]\d*)*) — ", text)
        count = sum(1 for p, _ in lines if p == "needs_human")
        for nid in re.findall(r"N([1-9]\d*)", ids.group(1)) if ids else []:
            if int(nid) > count:
                raise Refuse(f"N{nid} names no needs_human: line (the journal has {count})")
        import build_prompt
        if "approved by" in text and not build_prompt.is_approval(text):
            raise Refuse("an approval is exactly `N<k>[, N<k>…] — approved by <human>`, `run code of PR #<n> by "
                         "<author> — approved by <human>` or `takeover by <agent> — approved by <human>` (<human>: "
                         "1 to 4 names, nothing after); a human's answer is written without `approved by` (S1)")
        if re.match(r"(?:quota|infra|t3)\b", text) and "resumed by" in text and not build_prompt.is_resume(text):
            raise Refuse("a resume is exactly `quota|infra|t3 — resumed by claude|grok|antigravity`, nothing "
                         "after")
        resume = re.fullmatch(r"(quota|infra|t3) — resumed by \S+", text) if build_prompt.is_resume(text) else None
        stop = {"quota": "quota exhausted", "infra": "restore ", "t3": "T3 needs a fresh session"}
        if resume and not any(p == "needs_human" and stop[resume.group(1)] in t for p, t in lines):
            # unblock.md, infra: also valid when the newest `state:` line is `<from> → blocked — infra …` (a T5
            # stop, `seats: none`, or no other agent callable writes no stop line).
            states = [t for p, t in lines if p == "state"]
            infra_stop = resume.group(1) == "infra" and states and \
                re.match(r"[a-z]+ → blocked — infra\b", states[-1]) is not None
            if not infra_stop:
                raise Refuse(f"no `needs_human:` stop line of kind {resume.group(1)} to resume from" +
                             (" and the newest state: line is not `<from> → blocked — infra …`"
                              if resume.group(1) == "infra" else ""))


def do_journal(task, rest):
    """`do journal <kind> <text>`: check the line, then append it with the time in front."""
    if len(rest) != 2:
        raise Refuse("usage: next_step.py do journal --root ROOT --slug SLUG <kind> <text>")
    # A CRLF text (a paste) is written with "\n" only; any other line break is refused in check_line.
    kind, text = rest[0], rest[1].replace("\r\n", "\n").rstrip("\n")
    if kind == "handover" and text.startswith("DONE WITH WATCH "):
        # The report's line 1 `DONE WITH WATCH` is journaled as the one token DONE_WITH_WATCH, so no
        # reader takes its first word `DONE` for the handover.
        text = "DONE_WITH_WATCH " + text[len("DONE WITH WATCH "):]
    if task.exists:
        task.facts()
    check_line(task, kind, text)
    lock_is_mine(task)
    if call_in_flight(task.w if task.exists else None):
        raise Refuse("a call is in flight: ro-before.txt is newer than ro-after.txt; take the listing after the call "
                     "and compare it first (reviewers.md step 4: no journal line between the two)")
    sep = " " if kind.startswith("unblock[") else ": "
    line = f"{time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime())} {kind}{sep}{text}"
    old = _journal.read_journal(task.journal_path) or ""
    os.makedirs(os.path.dirname(task.journal_path), exist_ok=True)
    with open(task.journal_path, "a", encoding="utf-8") as handle:
        handle.write(("\n" if old and not old.endswith("\n") else "") + line + "\n")
    return {"appended": line, "journal": task.journal_path}


# SKILL.md, Repo configuration: the keys every spec: line records with the value in force, and their defaults.
SPEC_CONFIG = (("land", "merge"), ("standin", "allow"), ("oracle_compile_red", "block"), ("report_lang", "auto"),
               ("prod", "auto"), ("providers", "claude,grok"), ("web_search_ok", "none"), ("evidence", "branch"),
               ("ci_wait_minutes", "30"), ("gate_total_minutes", "60"), ("gate_home", "private"))
SPEC_FIELDS = ("work", "kind", "priority", "scope", "bugfix", "continuous_deploy", "acs")


def default_base(root):
    """SKILL.md station 0, Base branch: origin/HEAD without `origin/`, else main, then master, whichever exists."""
    head = git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if head and head.startswith("origin/"):
        return head[len("origin/"):]
    return next((b for b in ("main", "master") if git(root, "rev-parse", "--verify", "-q", f"refs/heads/{b}")
                 or git(root, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{b}")), "main")


# journal kinds that can change done_check's verdict after a handover: line (a human's approval or steer, a new
# hand-off, a narrowing, a decision)
VERDICT_KINDS = ("unblocked", "steer", "needs_human", "narrowed", "decision")


def config_digest(pre):
    """done_check.pins_digest of preflight.json's pins (`config_pins_first` when `config_base` is "untracked", else
    `config_pins`): the first 12 hex of the sha256 of the pins as sorted JSON; None without pins."""
    pins = None
    if isinstance(pre, dict):
        pins = pre.get("config_pins_first") if pre.get("config_base") == "untracked" else pre.get("config_pins")
    if pins is None:
        return None
    try:
        return __import__("done_check").pins_digest(pins)
    except (ImportError, AttributeError):
        return hashlib.sha256(json.dumps(pins, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def spec_lines(task, data):
    """The derived: lines still missing and the canonical spec: line (SKILL.md station 0) built from the JSON the
    agent wrote: {work, kind, priority, scope, base?, bugfix, continuous_deploy, request_refs?, nfr?, acs, not_covered?,
    non_goals?, from?}. `from` maps scope/priority/kind/base to the source sentence (absent: `default`)."""
    if not isinstance(data, dict):
        raise Refuse("the spec JSON is one object")
    missing = [f for f in SPEC_FIELDS if data.get(f) in (None, "", [])]
    if missing:
        raise Refuse(f"the spec JSON lacks {', '.join(missing)} (SKILL.md station 0)")
    one = {}
    for key in ("work", "kind", "priority", "base", "continuous_deploy", "nfr"):
        value = " ".join(str(data.get(key) or "").split())
        if "\n" in str(data.get(key) or "") or re.search(r"(?<!\S)[a-z_]+=\S", value if key == "work" else ""):
            raise Refuse(f"{key}: one line, no key=value pair in the work")
        one[key] = value
    scope = data["scope"] if isinstance(data["scope"], list) else str(data["scope"]).split(",")
    scope = ",".join(str(p).strip() for p in scope if str(p).strip())
    base = one["base"] or default_base(task.root)
    bugfix = {True: "y", False: "n", "y": "y", "n": "n", "yes": "y", "no": "n"}.get(data["bugfix"])
    if not bugfix:
        raise Refuse("bugfix: true or false (y or n)")
    author = FILE_AGENT.get(task.author, task.author) if task.author else None
    if not author:
        raise Refuse("no `session: start <agent>` line names the author")
    config = []
    for key, default in SPEC_CONFIG:
        value = task.config.get(key) or default
        config.append(f"{key}=" + re.sub(r"\s*,\s*", ",", str(value).strip()).replace(" ", "_"))
    land = land_steer(task.all("steer"))
    if land:
        config[0] = f"land={land}"
    parts = [f"{one['work']} kind={one['kind']} priority={one['priority']} scope={scope} base={base} "
             f"author={author} bugfix={bugfix}", " ".join(config), f"continuous_deploy={one['continuous_deploy']}"]
    for ref in data.get("request_refs") or []:
        name = ref.get("file") if isinstance(ref, dict) else str(ref)
        found = next((p for p in ([name] if os.path.isabs(name) else [os.path.join(task.ev, name),
                                                                      os.path.join(task.root, name)])
                      if os.path.isfile(p)), None)
        digest = (ref.get("sha256") if isinstance(ref, dict) else None) or (sha256(found) if found else None)
        if not digest:
            raise Refuse(f"request_ref {name}: no such file and no sha256")
        parts.append(f"request_ref={name} sha256={digest}")
    if one["nfr"]:
        parts.append(f"nfr: {one['nfr']}")

    def quoted(text, what):
        text = " ".join(str(text).split())
        if '"' in text or not text:
            raise Refuse(f"{what}: a non-empty sentence with no double quote")
        return text
    n = 0
    for ac in data["acs"]:
        if not isinstance(ac, dict) or not ac.get("text") or not (ac.get("trace") or ac.get("derived")):
            raise Refuse("each AC is {text, trace} (or {id: AC-NFR-<AREA>, text, derived})")
        if ac.get("id"):
            ident = str(ac["id"])
        else:
            n += 1
            ident = f"AC-{n}"
        tail = f'trace: "{quoted(ac["trace"], ident + " trace")}"' if ac.get("trace") else \
            f"derived: {' '.join(str(ac['derived']).split())}"
        parts.append(f"{ident}: {' '.join(str(ac['text']).split())} | {tail}")
    for item in data.get("not_covered") or []:
        if not isinstance(item, dict) or not item.get("why"):
            raise Refuse("each not_covered entry is {sentence, why}")
        parts.append(f'not covered: "{quoted(item.get("sentence"), "not_covered sentence")}" — '
                     f"{' '.join(str(item['why']).split())}")
    goals = data.get("non_goals")
    if goals:
        parts.append("non-goals: " + ("; ".join(" ".join(str(g).split()) for g in goals) if isinstance(goals, list)
                                      else " ".join(str(goals).split())))
    written = {t.split()[0] for _, t in task.all("derived") if t.split()}
    values = {"scope": scope, "priority": one["priority"], "kind": one["kind"], "base": base}
    sources = data.get("from") if isinstance(data.get("from"), dict) else {}
    derived = []
    for field in ("scope", "priority", "kind", "base"):
        if field not in written:
            src = sources.get(field)
            derived.append(f"derived: {field} = {values[field]} — " + (f'from "{quoted(src, field + " source")}"'
                                                                       if src else "default"))
    return derived, "spec: " + " ".join(parts)


def do_spec(task, opts):
    """`do spec --json FILE [--dry-run]`: build the derived: lines still missing and the canonical spec: line from
    the agent's JSON (spec_lines) and append each through do journal's checks; --dry-run prints them only."""
    path = opts.get("--json")
    if not path:
        raise Refuse("usage: next_step.py do spec --root ROOT --slug SLUG --json FILE [--dry-run]")
    if not task.exists:
        raise Refuse(f"no journal {task.journal_path}")
    task.facts()
    data = load_json(path)
    if data is None:
        raise Refuse(f"{path} is not readable JSON")
    derived, spec = spec_lines(task, data)
    if opts.get("--dry-run"):
        return {"lines": derived + [spec]}
    out = []
    for line in derived + [spec]:
        kind, _, text = line.partition(": ")
        out.append(do_journal(task_of({"--root": task.root, "--slug": task.slug, "--skill": task.skill}),
                              [kind, text])["appended"])
    return {"appended": out}


RO_STATE = """cd {root} || exit 1
echo "== files and evidence"
python3 -c 'import hashlib, os, sys; ps = sys.argv[2:] + sorted(os.path.join(t, f) for t, _, fs in os.walk(sys.argv[1]) for f in fs); [print(hashlib.sha256(open(p, "rb").read()).hexdigest() if os.path.isfile(p) else "missing", p) for p in ps]' \\
  {ev} .aas/config .aas/memory.md {journal} {lock}
echo "== refs";          git for-each-ref {head_ref} {base_ref} refs/stash
echo "== worktrees"      # this task's only: the main checkout, your worktree, the review and verdict checkouts, any path naming <slug>
git worktree list --porcelain | awk -v r={root} -v w={wt} -v a={a} -v b={b} -v v={v} -v s={slug} '
  BEGIN {{ RS = "" }}
  {{ split($0, l, "\\n"); p = substr(l[1], 10)
    if (p == r || p == w || p == a || p == b || index(p, v) == 1 || index(p, s)) print $0 "\\n" }}'
echo "== task worktree"; if [ -d {wt} ]; then git -C {wt} status --porcelain; else echo missing; fi
for c in {checkouts}; do echo "== checkout $c"
  if [ -d "$c" ]; then git -C "$c" rev-parse HEAD; git -C "$c" status --porcelain; else echo missing; fi; done
"""


def do_ro_state(task, opts):
    """`do ro-state [--verdict <k>]`: write $W/io/ro_state.sh, reviewers.md step 4's listing with the real paths."""
    if not task.exists:
        raise Refuse(f"no journal {task.journal_path}")
    task.facts()
    if not task.w or not os.path.isdir(os.path.join(task.w, "io")):
        raise Refuse("no `tmp:` line names the call directory $W with its io/ yet (reviewers.md, Preparing a call)")
    if not task.base:
        raise Refuse("the spec: line names no base=<branch>: the listing needs refs/heads/<base>")
    branch = (git(task.wt, "symbolic-ref", "--short", "-q", "HEAD") if os.path.isdir(task.wt) else None) \
        or task.head_branch
    if not branch:
        raise Refuse("the task's branch is unknown (an adopted PR without its pr-<n>.json)")
    k = opts.get("--verdict")
    if k is not None and not re.fullmatch(r"[1-9]\d*", k):
        raise Refuse("--verdict takes the verdict round <k>")
    w = task.w
    seats = [f"{w}/v{k}/base", f"{w}/v{k}/base/.aas/head"] if k else \
        [f"{w}/a/base", f"{w}/b/base", f"{w}/a/base/.aas/head", f"{w}/b/base/.aas/head"]
    tasks = ".aas/tasks/" + task.slug
    script = RO_STATE.format(root=q(task.root), ev=q(tasks + ".evidence"), journal=q(tasks + ".md"),
                             lock=q(tasks + ".lock"), head_ref=q("refs/heads/" + branch),
                             base_ref=q("refs/heads/" + task.base), wt=q(task.wt), a=q(f"{w}/a/base"),
                             b=q(f"{w}/b/base"), v=q(f"{w}/v"), slug=q(task.slug),
                             checkouts=" ".join(q(c) for c in seats))
    path = os.path.join(w, "io", "ro_state.sh")
    if call_in_flight(w) and read(path) != script:
        raise Refuse("a call is in flight (ro-before.txt is newer than ro-after.txt): compare with the script it "
                     "was taken with before writing another (reviewers.md, After each call, step 1)")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(script)
    return {"wrote": path, "before": f"sh {q(path)} > {q(os.path.join(w, 'io', 'ro-before.txt'))} 2>&1",
            "after": f"sh {q(path)} > {q(os.path.join(w, 'io', 'ro-after.txt'))} 2>&1 && diff "
                     f"{q(os.path.join(w, 'io', 'ro-before.txt'))} {q(os.path.join(w, 'io', 'ro-after.txt'))}"}


BUNDLE_STATIONS = re.compile(r"plan|review|adjudication|rebuttal|images|t3|vote-Q[1-9]\d*|merge")
GROK_NO_ASK = "ask_user_question,exit_plan_mode,enter_plan_mode"


EFFORT_AREAS = {"SEC", "DATA", "AUTH"}


def effort_flags(agent, effort):
    """The effort flag of one call (preflight.EFFORT_FLAG, the wrap's own table): none for Antigravity."""
    try:
        import preflight
        flag, allowed = getattr(preflight, "EFFORT_FLAG", None), getattr(preflight, "EFFORTS", None)
    except Exception:                           # noqa: BLE001
        flag = allowed = None
    flag = flag or {"claude": "--effort", "grok": "--reasoning-effort"}
    if effort not in (allowed or ("medium", "high")):
        raise Refuse(f"effort {effort!r}: medium or high only")
    if agent not in flag:
        return []
    name = flag[agent]
    return [name if isinstance(name, str) else name[0], effort]


def agent_command(agent, p, checkout, task, effort="medium", no_tools=False):
    """The read-only command of reviewers.md, "The call commands", with the real paths written in and the call's
    effort (Task.call_effort)."""
    if agent == "grok":
        home = os.path.expanduser("~")
        return ["grok", "--permission-mode", "plan", "--disallowed-tools", GROK_NO_ASK, "--no-subagents", "--no-memory",
                "--disable-web-search"] + effort_flags(agent, effort) + ["--deny", f"Read({home}/**)",
                "--deny", f"Read({task.root}/**)", "--deny", f"Read({task.wt}/**)", "--prompt-file", p]
    if agent == "antigravity":
        settings = json.dumps({"permissions": {"allow": [f"read_file({checkout}/**)"],
                                               "deny": ["command(*)", "write_file(*)", "mcp(*)", "read_url(*)"]}},
                              separators=(",", ":"))
        return ["agy", "--disable-slash-commands", "--mode", "plan", "--settings", settings, "--print-timeout", "900s",
                f"-p=Read the file {p} and follow it exactly. Output only what it asks for."]
    if no_tools:
        return ["claude", "-p", "--permission-mode", "plan", "--no-session-persistence", "--disable-slash-commands",
                "--safe-mode", "--restricted", "--tools", "", "--strict-mcp-config"] + effort_flags(agent, effort)
    return ["claude", "-p", "--permission-mode", "plan", "--no-session-persistence", "--disable-slash-commands",
            "--safe-mode", "--restricted", "--disallowedTools",
            "Edit,Write,NotebookEdit,WebFetch,WebSearch,Bash,Agent,AskUserQuestion,ExitPlanMode",
            "--strict-mcp-config"] + effort_flags(agent, effort)


def recorded_prompts(io_dir):
    """{path: {sha256, …}} of every prompt or stdin file a run under io_dir recorded (run_logged.py start)."""
    out = {}
    for name in ("prompt", "stdin"):
        for path in glob.glob(os.path.join(glob.escape(io_dir), "*", name)):
            for line in (read(path) or "").splitlines():
                sha, _, file = line.partition(" ")
                if file:
                    out.setdefault(os.path.realpath(file), set()).add(sha)
    return out


def do_bundle(task, opts):
    """`do bundle --agent <a> --station <s> --seat a|b [--round <k>] [--suffix -retry…] [--prompt FILE] [--no-tools]`
    (--low is refused): check the built prompt and its spilled blocks, copy it into the seat's checkout as $P (reviewers.md
    step 3) and print the exact start and wait commands of step 5."""
    import build_prompt
    agent = {"agy": "antigravity"}.get(opts.get("--agent"), opts.get("--agent"))
    station = opts.get("--station") or ""
    if agent not in ("claude", "grok", "antigravity"):
        raise Refuse("--agent is claude, grok or antigravity")
    if not BUNDLE_STATIONS.fullmatch(station):
        raise Refuse("--station is plan, review, adjudication, rebuttal, images, t3, vote-Q<n> or merge (a cross-challenger ruling is a vote: --station vote-Q<n>)")
    suffix = opts.get("--suffix") or ""
    if suffix and not re.fullmatch(r"-(?:retry\d*|r[1-9]\d*(?:-retry\d*)?)", suffix):
        raise Refuse("--suffix is -retry, -retry<n>, -r<n> or -r<n>-retry (reviewers.md step 5: a new run directory "
                     "per call; review round <n> ≥ 2 names its runs -r<n>)")
    if not task.exists:
        raise Refuse(f"no journal {task.journal_path}")
    task.facts()
    if not task.w:
        raise Refuse("no `tmp:` line names the call directory $W yet (reviewers.md, Preparing a call)")
    io_dir = os.path.join(task.w, "io")
    wave = rnd = None
    if station == "review":
        # Review round <n> ≥ 2 runs under its own names (-r<n>), so no run directory, prompt or answer of an earlier
        # round is used again; the answer and check file carry the same round.
        wave, rnd = task.review_round()
        named = re.match(r"-r([1-9]\d*)", suffix)
        if rnd > 1 and (not named or int(named.group(1)) != rnd):
            raise Refuse(f"this is review round {rnd}: its runs are named -r{rnd} (--suffix -r{rnd}, or -r{rnd}-retry "
                         "for a re-ask), so nothing of an earlier round is overwritten")
        if rnd == 1 and named:
            raise Refuse("this is review round 1: no -r<n> suffix (-retry for a re-ask)")
    if station == "merge":
        k = opts.get("--round")
        if not k or not re.fullmatch(r"[1-9]\d*", k):
            raise Refuse("--station merge needs --round <k>: its checkout is $W/v<k>/base")
        seat, stem, p_name = f"v{k}", f"merge-r{k}-{agent}", f"merge-{agent}.prompt.md"
    else:
        seat = opts.get("--seat")
        if seat not in ("a", "b"):
            raise Refuse("--seat a|b: the agent directory $W/a or $W/b whose checkout the call stands in")
        stem, p_name = f"{station}-{agent}", None
    checkout = os.path.join(task.w, seat, "base")
    if not os.path.isfile(os.path.join(checkout, ".aas", "files.txt")):
        raise Refuse(f"{checkout} is not a prepared checkout (no .aas/files.txt): reviewers.md, Preparing a call")
    head_copy = os.path.isdir(os.path.join(checkout, ".aas", "head"))
    if station in ("review", "merge") and not head_copy:
        raise Refuse(f"a {station} call reads the head copy {checkout}/.aas/head, which is missing")
    if station == "plan" and head_copy:
        raise Refuse("a challenge gets no head copy: remove the seat's head copy and checkout and build it again "
                     "(reviewers.md, After each call)")
    source = opts.get("--prompt") or next((c for c in (os.path.join(io_dir, f"{stem}{suffix}.prompt.md"),
                                                       os.path.join(io_dir, f"{stem}.prompt.md")) if os.path.isfile(c)),
                                          os.path.join(io_dir, f"{stem}.prompt.md"))
    if os.path.realpath(os.path.dirname(os.path.abspath(source))) != os.path.realpath(io_dir):
        raise Refuse(f"--prompt must be the file build_prompt.py --out wrote under {io_dir}")
    if not re.fullmatch(re.escape(stem) + r"(?:-[a-z0-9]+)*\.prompt\.md", os.path.basename(source)):
        raise Refuse(f"--prompt must be this call's own prompt, {stem}[-<suffix>].prompt.md (built with --agent "
                     f"{'agy' if agent == 'antigravity' else agent} for --station {station.split('-')[0]})")
    try:
        with open(source, "rb") as handle:
            data = handle.read()
        nonce, blocks, spilled = build_prompt.parse_prompt(data, root=checkout)
    except OSError as err:
        raise Refuse(f"cannot read the prompt {source}: {err.strerror}")
    except (ValueError, UnicodeDecodeError) as err:
        raise Refuse(f"{source} is not a prompt build_prompt.py wrote for this checkout: {err}")
    notes = {m.group(1): (m.group(2), int(m.group(3)), m.group(4)) for m in
             (build_prompt.SPILL_NOTE.match(line) for line in data.decode("utf-8").split("\n")) if m}
    for name, (rel, size, digest) in notes.items():
        with open(os.path.join(checkout, *rel.split("/")), "rb") as handle:
            raw = handle.read()
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
            raise Refuse(f"the spilled block {name} at {checkout}/{rel} is not the one the prompt names (size or "
                         "sha256): build the prompt again with this seat's --spill-dir")
    no_tools = bool(opts.get("--no-tools"))
    if no_tools and agent != "claude":
        raise Refuse("--no-tools is Claude's command with no tools only")
    if no_tools and spilled:
        raise Refuse("a call with no tools cannot read a spilled block: build with --no-tools, or use the read-only "
                     "Claude command (reviewers.md step 1)")
    effort = task.call_effort()
    if opts.get("--low"):
        # A Grok answer at --reasoning-effort low is TRANSPORT, never a seat (check_review.py), so a
        # call at low is never prepared. After a Grok timeout: retry at the normal effort in a new run directory, or
        # the other provider where reviewers.md allows it; else `needs_human: review the diff — grok answered only
        # at low effort`.
        raise Refuse("--low is refused: a Grok answer at --reasoning-effort low is TRANSPORT, never a seat. "
                     "After a Grok timeout retry it at medium in a new run directory (--suffix -retry), or seat the "
                     "other provider where reviewers.md allows it; else write `needs_human: review the diff — grok "
                     "answered only at low effort`")
    run = os.path.join(io_dir, stem + suffix)
    if os.path.exists(run):
        raise Refuse(f"{run} already holds a run: a run directory is used once (`start` exits 64); use a new "
                     "--suffix (-retry, -retry2, -r2)")
    if preflight_blocks(task, agent):
        raise Refuse(preflight_blocks(task, agent))
    p = os.path.join(checkout, ".aas", p_name or os.path.basename(source))
    if os.path.isfile(p):
        with open(p, "rb") as handle:
            same = handle.read() == data
        used = recorded_prompts(io_dir).get(os.path.realpath(p))
        if not same and used:
            raise Refuse(f"{p} was sent by an earlier run with other bytes; a prompt a run recorded is never replaced "
                         "(done_check.py re-checks every seat from it)")
    os.makedirs(os.path.join(checkout, ".aas", "blocks"), exist_ok=True)
    shutil.copyfile(source, p)
    extra = sorted(set(os.listdir(os.path.join(checkout, ".aas", "blocks"))) -
                   {rel.rsplit("/", 1)[-1] for rel, _, _ in notes.values()})
    lead = ["python3", os.path.join(task.skill, "scripts", "run_logged.py"), "start", run]
    if agent == "claude":
        lead += ["--stdin", p]                  # reviewers.md: the prompt on stdin, right after `start <dir>`
    lead += ["--err", run + ".err", "--register", task.runs, "--", "python3",
             os.path.join(task.skill, "scripts", "preflight.py"), "wrap", "--preflight",
             os.path.join(task.ev, "preflight.json"), "--agent", agent, "--dir", os.path.join(task.w, seat), "--"]
    start = f"cd {q(checkout)} && " + " ".join(q(a) for a in lead + agent_command(agent, p, checkout, task, effort,
                                                                                    no_tools))
    wait = " ".join(q(a) for a in ["python3", os.path.join(task.skill, "scripts", "run_logged.py"), "wait", run,
                                   "--max", "540", "--total", "900", "--idle", "960", "--touch", task.lock])
    out = {"prompt": source, "P": p, "nonce": nonce, "spilled": sorted(spilled), "run_dir": run,
           "blocks_not_in_prompt": extra, "start": start, "wait": wait,
           "answer": os.path.join(run, "out.log"),
           "note": "take the read-only listing before the first start (do ro-state, then its `before` command) and "
                   "after the last wait; repeat `wait` while it exits 75"}
    if station == "review":
        # review.md §8: the check of this answer, --journal included (the DECISIONS binding); this run's directory,
        # prompt, wave and round filled in, the answer and check file named for the same round as the run (-r<n>).
        # A stand-in seat adds --stand-in; from round 2 on, one --previous per rework and --prior-findings.
        retry = "-retry" if suffix.endswith("-retry") or re.search(r"-retry\d*$", suffix) else ""
        tpl = CHECK_TPL.replace(" --mechanical <the `mechanical` field of mech-score.json>", "") \
            if task.tier in ("XS", "S") else CHECK_TPL
        template = tpl.format(stand="", prior=task.prior_flags(int(rnd)) + task.check_refs()).replace(
            '--run-dir "$W/io/review-<agent>"', '--run-dir "<this run>"').replace(
            '--prompt "$W/io/review-<agent>.prompt.md"', '--prompt "<this prompt>"')
        if retry:
            template = template.replace('<agent>.out"', '<agent>-retry.out"').replace(
                ' > "$EV/review-w<wave>-r<round>-<agent>.check.json"',
                ' --first "$EV/review-w<wave>-r<round>-<agent>.check.json" > '
                '"$EV/review-w<wave>-r<round>-<agent>-retry.check.json"')
        mech = (load_json(os.path.join(task.ev, "mech-score.json")) or {}).get("mechanical")
        out["check"] = task.fill(template, {"<agent>": agent, "<this run>": run, "<this prompt>": source,
                                            "<wave>": wave, "<round>": rnd, "<model>": "default",
                                            "<the `mechanical` field of mech-score.json>": mech})
        out["answer_copy"] = os.path.join(task.ev, f"review-w{wave}-r{rnd}-{agent}{retry}.out")
    with open(run + ".bundle.json", "w", encoding="utf-8") as handle:    # `run` starts the call from it
        json.dump(out, handle, indent=1, ensure_ascii=False)
    return out


def preflight_blocks(task, agent):
    """Why preflight.json does not let this agent be called (wrap would refuse it too), or None."""
    pre = load_json(os.path.join(task.ev, "preflight.json"))
    if not isinstance(pre, dict):
        return f"no readable {task.ev}/preflight.json: run preflight.py check first (station 0)"
    if agent in (pre.get("excluded") or {}):
        return f"{agent} is left out in preflight.json ({pre['excluded'][agent]})"
    entry = (pre.get("providers") or {}).get(agent) or {}
    if entry.get("callable") is not True or entry.get("confined") != "yes":
        return f"preflight.json does not show {agent} callable and confined: it is never called (reviewers.md)"
    return None


RUN_OPTS = ("--test", "--source", "--role", "--dependants", "--setup")
# A value the agent still has to write in (`<model>`, `<the check verdict>`): `run` never executes such a step.
UNFILLED = re.compile(r"<[A-Za-z][^<>\n]{0,160}>")


def run_problem(check, out):
    """The problem a step's own output shows (`run`), or None."""
    if check == "empty" and out.strip():
        return "it printed " + out.strip().splitlines()[0][:120] + " (it must print nothing)"
    if check == "sanitised":
        bad = [line for line in out.splitlines() if re.search(r" exit [1-9]\d*$", line)]
        return bad and "a piece still holds a value: " + "; ".join(bad)[:200]
    return None


def do_run(argv):
    """`next_step.py run`: execute the steps the driver prints that are marked mechanical (nothing left to fill), in
    order; journal lines through do journal's checks, in-process steps (fn) in this process (the lock holder).
    It reads the files again after a journal line, the receipt or the mutants, and stops at the first step that is
    the agent's, a non-zero exit (a run the receipt judges excepted), a needs_human stop, or when --max seconds
    are spent (exit 75: call it again; a run started is never started twice, a finished output never redone)."""
    opts, rest = opts_of(argv, ("--root", "--slug", "--skill", "--max") + RUN_OPTS)
    if rest:
        raise Refuse(f"unexpected arguments {' '.join(rest)}")
    if bool(opts["--test"]) != bool(opts["--source"]) or (opts["--role"] and not opts["--test"]):
        raise Refuse("--test <command> goes with --source <FILE:LINE|standard|.aas/config:<n>> (and an optional "
                     "--role, default test): the step-7 command and where its text comes from")
    budget = float(opts["--max"] or 540)
    task = task_of(opts)
    if not task.exists:
        raise Refuse(f"no journal {task.journal_path}: station 0 is the agent's")
    lock_is_mine(task)
    began, ran, executed, skip_mutants, stopped, code = time.time(), [], set(), False, None, 0
    for _ in range(100):
        task = task_of(opts)
        task.opts = {k: v for k, v in opts.items() if k in RUN_OPTS and v}
        task.run()
        if call_in_flight(task.w):
            stopped, code = "refused: a call is in flight (reviewers.md step 4: nothing is written between the two "
            "listings)", 1
            break
        again, this_pass = False, 0
        for step in task.next:
            how, cmd = task.marks.get(id(step)), step.get("cmd")
            if how and how.get("note"):
                continue
            if how is None or not cmd or (not how.get("fn") and UNFILLED.search(task.jlines.get(cmd, cmd))):
                if this_pass:                   # its values may come from what just ran: read the files again
                    again = True
                    break
                stopped = "agent step: " + step["why"][:200]
                break
            if cmd in executed:
                continue
            executed.add(cmd)
            # after a failed oracle a mutant run not yet started is skipped; one already started is still collected
            started = how.get("rundir") and os.path.exists(how["rundir"])
            if (how.get("mutant") and skip_mutants and not started) or (how.get("done") and os.path.exists(how["done"])):
                continue
            this_pass += 1
            if how.get("fn"):                   # an in-process step: its journal lines go through do journal
                t0 = time.time()
                try:
                    lines = how["fn"]() or []
                    for line in lines:
                        kind, _, text = line.partition(": ")
                        do_journal(task_of(opts), [kind, text])
                    if how.get("after"):
                        how["after"]()
                except Refuse as why:
                    stopped, code = f"refused: {step['why'][:120]}: {why}"[:300], 1
                    break
                took = round(time.time() - t0, 1)
                ran.extend([{"why": step["why"], "journal": line, "exit": 0, "seconds": took} for line in lines]
                           or [{"why": step["why"], "cmd": cmd, "exit": 0, "seconds": took}])
                again = True
                break
            left = budget - (time.time() - began)
            if left < 30:
                stopped, code = f"time: {int(budget)} s spent; call run again (nothing is started twice)", 75
                break
            t0 = time.time()
            if cmd in task.jlines:
                kind, _, text = task.jlines[cmd].partition(": ")
                try:
                    do_journal(task_of(opts), [kind, text])
                except Refuse as why:
                    stopped, code = f"refused: {kind}: {why}"[:300], 1
                    break
                ran.append({"why": step["why"], "journal": task.jlines[cmd], "exit": 0})
                if how.get("stop"):
                    stopped, code = how["stop"], 3
                again = True
                break
            while True:                         # a collect step waits at most what is left of --max
                left = budget - (time.time() - began)
                done = subprocess.run(["/bin/sh", "-c", re.sub(r"--max \d+", f"--max {int(min(540, left - 15))}", cmd,
                                                                count=1) if how.get("judged") else cmd],
                                      cwd=task.root, capture_output=True, text=True)
                if done.returncode != 75 or not how.get("judged") or budget - (time.time() - began) < 30:
                    break
            out = done.stdout + done.stderr
            ran.append({"why": step["why"], "cmd": step["cmd"], "exit": done.returncode,
                        "seconds": round(time.time() - t0, 1), "tail": out.strip().splitlines()[-3:]})
            problem = run_problem(how.get("check"), done.stdout)
            if how.get("stop_on") is not None and done.returncode == how["stop_on"]:
                asks = [l for l in out.splitlines() if l.startswith("needs_human: ")]
                stopped, code = (asks[0] if asks else f"exit {done.returncode}: {step['why'][:120]}")[:300], 3
                try:                            # its needs_human: lines and the stop (SKILL.md, States: any → blocked)
                    for line in asks + ([f"state: {task.state or 'new'} → blocked — needs_human"] if asks else []):
                        if line[len("needs_human: "):] not in {t for _, t in task_of(opts).all("needs_human")}:
                            do_journal(task_of(opts), list(line.split(": ", 1)))
                            ran.append({"why": step["why"], "journal": line, "exit": 0})
                except Refuse as why:
                    stopped = f"{stopped} (refused: {why})"[:300]
            elif done.returncode == 75:
                stopped, code = "time: a run is still going; call run again to keep collecting it", 75
            elif how.get("judged") and done.returncode == 124 and (how.get("oracle") or how.get("mutant")):
                again = True                    # killed at a cap: read again, station 4 stops on its needs_human line
                break
            elif how.get("judged") and done.returncode and how.get("oracle"):
                skip_mutants = True             # mutants come after red_green=proven (gate.md step 8)
            elif problem or (done.returncode not in how.get("ok", (0,)) and not how.get("judged")):
                stopped, code = f"exit {done.returncode}: {step['why'][:120]}" + (f" — {problem}" if problem else ""), 1
            if stopped or how.get("again"):
                again = not stopped
                break
        if stopped or not again:
            break
    stopped = stopped or "nothing left to run"
    print(f"next_step run: {stopped}", file=sys.stderr)
    out = task.output()
    out.update({"stopped": stopped, "ran": ran, "seconds": round(time.time() - began, 1)})
    print(json.dumps(out, indent=1, ensure_ascii=False))
    write_metrics(task, "run", began, len(ran), sum(1 for r in ran if r.get("journal")))
    return code


def do_main(argv):
    """`next_step.py do <action> --root ROOT --slug SLUG …`: print one JSON object, exit 0; refused: exit 2."""
    if not argv:
        print("next_step: usage: next_step.py do journal|spec|pieces|ro-state|bundle --root ROOT --slug SLUG …", file=sys.stderr)
        return 2
    action, began, opts = argv[0], time.time(), {}
    try:
        if action == "journal":
            opts, rest = opts_of(argv[1:], ("--root", "--slug", "--skill"))
            out = do_journal(task_of(opts), rest)
        elif action == "ro-state":
            opts, rest = opts_of(argv[1:], ("--root", "--slug", "--skill", "--verdict"))
            if rest:
                raise Refuse(f"unexpected arguments {' '.join(rest)}")
            out = do_ro_state(task_of(opts), opts)
        elif action == "spec":
            opts, rest = opts_of(argv[1:], ("--root", "--slug", "--skill", "--json"), ("--dry-run",))
            if rest:
                raise Refuse(f"unexpected arguments {' '.join(rest)}")
            out = do_spec(task_of(opts), opts)
        elif action == "pieces":
            opts, rest = opts_of(argv[1:], ("--root", "--slug", "--skill"))
            if rest:
                raise Refuse(f"unexpected arguments {' '.join(rest)}")
            task = task_of(opts)
            task.run()
            task.stage_pieces()
            out = {"bundle": os.path.join(task.ev, "bundle"),
                   "pieces": sorted(os.listdir(os.path.join(task.ev, "bundle")))}
        elif action == "bundle":
            opts, rest = opts_of(argv[1:], ("--root", "--slug", "--skill", "--agent", "--station", "--seat", "--round",
                                            "--suffix", "--prompt"), ("--no-tools", "--low"))
            if rest:
                raise Refuse(f"unexpected arguments {' '.join(rest)}")
            out = do_bundle(task_of(opts), opts)
        else:
            raise Refuse(f"unknown action {action!r}: journal, spec, pieces, ro-state or bundle")
    except Refuse as why:
        print(f"refused: {why}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1, ensure_ascii=False))
    try:
        write_metrics(task_of(opts), "do", began, executed=1)
    except Refuse:
        pass
    return 0


def main(argv):
    if any(arg in ("-h", "--help") for arg in argv):
        print(__doc__)
        return 0
    if argv[:1] == ["do"]:
        return do_main(argv[1:])
    if argv[:1] == ["run"]:
        try:
            return do_run(argv[1:])
        except Refuse as why:
            print(f"refused: {why}", file=sys.stderr)
            return 2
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
    began = time.time()
    task = Task(root, args["--slug"], skill)
    task.run()
    print(json.dumps(task.output(), indent=1, ensure_ascii=False))
    write_metrics(task, "print", began)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
