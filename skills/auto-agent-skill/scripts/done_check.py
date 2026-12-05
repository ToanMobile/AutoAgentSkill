#!/usr/bin/env python3
"""Station 7: build the `missing` list that decides DONE or NOT DONE, and the
`merge_blockers` list that decides whether `land: merge` may merge.

Usage:
  done_check.py --journal FILE [--merged FILE] --receipt FILE --ev DIR
                --head SHA --fingerprint SHA256
                (--ci-file FILE --pr-file FILE | --no-forge REASON) [--repo DIR]
                [--ignore-review LOGIN=REASON]... [--bug] [--add ITEM]...
                [--verdict $EV/merge-verdict-r<k>.json]...
  done_check.py pii-scan [--log $EV/pii-scan.jsonl] PATH...
  done_check.py report-check REPORT --done-check FILE --receipt FILE [--journal FILE] [--repo DIR]
  done_check.py push-check --root ROOT --branch BRANCH

  --journal        the task journal ($ROOT/.aas/tasks/<slug>.md)
  --merged         $EV/review-merged.json (`check_review.py merge`); left out
                   only when the task stopped before its review ended
  --receipt        the gate receipt of the head reported ($G/receipt.txt),
                   with receipt.json beside it
  --ev             the evidence directory
  --head           the head reported (the PR head)
  --fingerprint    the first field diff_fingerprint.py prints for that head
  --ci-file        $EV/ci-checks.json (`gh pr checks <n> --json
                   name,state,workflow,link`): CI is green, red, running or none
  --pr-file        $EV/pr-view.json (`gh pr view <n> --json
                   state,headRefOid,reviews,mergeable,body,comments`)
  --ignore-review  LOGIN=REASON, honoured only when the run directory
                   $EV/collaborators-<login>/ shows permission read or none
  --repo           a checkout holding the receipt's base; default: the
                   checkout that holds the journal's .aas/
  --no-forge       no forge, no forge CLI or no PR: CI is none
  --bug            the task fixes a bug (also `bugfix=y`, or a root_cause: line)
  --add ITEM       an item only you can see: items are added, never removed
  --verdict FILE   the merge verdict of round k (check_review.py verdict)

Every condition the build checks is a row of the id table in
references/handover.md ("When DONE may be written"), and every entry of
`missing` and `merge_blockers` ends with its row's id, `[D-…]` or `[M-…]`.
The script reads; it never writes the journal. Journal entries are read by
scripts/_journal.py alone.

Prints one JSON object, saved as $EV/done-check.json: `report` (DONE or NOT
DONE), `report_first_line` (DONE WITH WATCH when every open needs_human line
is a post-merge watch), `handover_token`, `missing`, `merge_blockers`,
`merge_verdict` (APPROVE_MERGE, BLOCK, MALFORMED or none), `merge_ok` (true
only when both lists are empty and the verdict is APPROVE_MERGE), every
needs_human line with its id, `approvals` (each `unblocked:` line in the
approval form with the lines it closes), `approvers` (`approvers:` of
.aas/config), and what was read. Exit 0: `missing` is empty; 1: it is not;
2: usage error, or a file that cannot be read.

pii-scan prints `<file>:<line> <kind>` for each e-mail address, phone number
or credential in the text files of the paths (UTF-8/16/32, gzip; a file that
is neither text nor a real image exits 2); --log appends one JSON record per
scan, which the build reads. report-check checks $EV/report.md against its
tier, line 1 and section 7's Approvals lines (exit 0 ok, 1 problems, 2 usage).
push-check, before the first push of the task branch, prints `needs_human: push
of <branch> deploys via <file> — <event>` for each CI file of the task head a
push or its PR would run that deploys (exit 3; 0 none, 2 usage).
"""
import argparse
import contextlib
import datetime
import fnmatch
import glob
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata

sys.dont_write_bytecode = True                   # imports beside this script never leave a __pycache__ in the skill
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import locked_files  # noqa: E402  (the CI definition list, one place)

OWN_PREFIXES = ("state", "needs_human", "unblocked", "narrowed", "review", "vote_self", "decision", "repro",
                "root_cause", "red_signal_amended", "plan_approved", "handover", "CI", "call", "reviewer_down",
                "reviewer_up", "spec", "session", "tmp", "merge_verdict", "gate", "red_seen", "request", "plan_round")
import _journal  # noqa: E402  (the one entry reader of the scripts; no reader of done_check's own)


def read_journal(path):
    """The journal's text as stored (`_journal.read_journal`, newline="": a lone CR stays inside its line)."""
    text = _journal.read_journal(path)
    if text is None:
        raise BadInput(f"cannot read journal {path}")
    return text


def journal_of(text):
    """[(prefix, text)] of done_check's own prefixes, each entry whole: `_journal.journal_entries`, the
    one reader every script uses. An entry opens only at column 0 with nothing but an optional time stamp before a
    known prefix; any other line, a line that holds `unblocked:` after other words included, continues the entry
    above it. Lines are split on LF only. So a continuation line never forges an approval, a `needs_human:` or a
    `call:` line, and an approval or a resume must still be one line (is_approval reads the whole entry)."""
    return [(prefix, body) for prefix, body in _journal.journal_entries(text) if prefix in OWN_PREFIXES]


def journal_lines(text):
    """The journal's physical lines with their line ends, split on LF only, in the order and number
    `_journal.lines_of` counts them, so an index of `journal_entries(…, with_index=True)` is an index here."""
    parts = re.split(r"(?<=\n)", text)
    return parts[:-1] if parts and parts[-1] == "" else parts


PASSING = ("Consensus PASS", "PASS after adjudication")
TIER_S = "PASS (tier S, one reviewer)"
TIER_XS = "PASS (tier XS, one reviewer)"
ONE_INDEPENDENT = "PASS (one independent reviewer)"
# The one line that shows a check runs the test suite: `<job> runs <command> (<file>:<line>)`.
CI_RUNS = re.compile(r"^(?!(?:none|running)\b)(?P<job>\S.*?)\s+runs\s+(?P<cmd>\S.*?)\s+"
                     r"\((?P<file>\S[^()]*?):(?P<first>\d+)(?:-(?P<last>\d+))?\)$", re.I)
WAITING = re.compile(r"\b(lock and area evidence|area evidence|lock) (?:is|are) the only blocking reasons?\b")
RESUME = re.compile(r"^(quota|infra|t3)\b", re.I)     # the kind of a resume form (is_resume decides the form)


def s1_predicate(name):
    """build_prompt's predicate `name` (is_approval, is_resume), the one rule next_step uses too; a
    build_prompt without it gives a predicate that is always False, so nothing counts as an approval or resume."""
    try:
        sys.dont_write_bytecode = True
        import build_prompt                 # noqa: E402
        found = getattr(build_prompt, name, None)
    except Exception:                       # noqa: BLE001  (fail closed)
        found = None
    return found if callable(found) else (lambda text: False)
# The needs_human: line each resume form ends, and no other.
OWN_STOP = {"quota": re.compile(r"^quota exhausted\b", re.I), "infra": re.compile(r"^restore\s+\S", re.I),
            "t3": re.compile(r"^T3 needs a fresh session\b", re.I)}
BY_ID = re.compile(r"^(N\d+(?:\s*,\s*N\d+)*)\s+[—–-]+\s+(\S.*)$", re.S)     # an entry may span lines
# The needs_human: lines that carry a human approval.
APPROVAL = {"human_only": r"approve the diff of\s", "hard_lock": r"approve the locked-file diff\s",
            "one_reviewer": r"review the diff [—–-]+ only\s", "callers": r"audit the callers\s",
            "ui_images": r"view the proof images\s", "ext_pay": r"confirm the external payment link\s",
            "ui_measure": r"measure\s", "ui_measures": r"UI measures for\s",
            "sec": r"confirm SEC-00[12] false positive at\s"}
WATCH = re.compile(r"^post-merge watch of\s+\S.*\bfor\s+\S", re.I)   # the hand-over of the watch (WATCH_AREAS)
# the areas whose change is watched after the merge by a human; DATA only when the plan promoted it
WATCH_AREAS = ("OBS", "ROLLOUT", "MONEY", "PERF", "RELY")
PROMOTED = re.compile(r"\barea (DATA|API|ROLLOUT) \(the plan's entry says promoted\)")
# gate_receipt.py's DATA line when a migrated table held fewer rows than data_rehearsal_rows
NOT_AT_VOLUME = re.compile(r"\block: not measured at production volume\b")
# a store critical in a file the scoped diff does not touch; the ids are store_check.py's (AND-001 …)
STORE_PRE = re.compile(r"^store:[ \t]*pre-existing critical \(not this diff\):[ \t]*(.*)$", re.M)
STORE_ID = re.compile(r"\b[A-Z][A-Z0-9]*-\d{3}\b")
# personal data before anything is published on a public repo
PII_LOG = "pii-scan.jsonl"                  # `done_check.py pii-scan --log "$EV/pii-scan.jsonl" …` appends one record
PII_BODY_ASKED = re.compile(r"^check the (?:published )?PR body for personal data\b", re.I)
PII_BUNDLE_ASKED = re.compile(r"^check the evidence bundle for personal data\b", re.I)
# what a tier XS task stages in $EV/bundle/ for aas-evidence/<slug>, beside the seats' checks
XS_EVIDENCE = (("receipt.txt", "the gate receipt, $G/receipt.txt"), ("oracle.txt", "the oracle output, $G/oracle.txt"),
               ("mutation-auto.json", "the mechanical mutants, $EV/mutation-auto.json"))
# Other needs_human: lines that keep a change off auto-merge (production.md section 4).
NEVER_AUTO = {"install": r"run the install with package scripts\s", "legal": r"legal review for collecting\s",
              "design": r"design review of\s", "area_run": r"run (?:a dependency audit|.+ for [A-Z]+\b)"}
SEC_OK = re.compile(r"^\W*(SEC-00[12]|GUARD-001) confirmed by a human:\s*(\S+:\d+)\s*\((N\d+)\)", re.M)
AREAS = {"DATA", "API", "PERF", "RELY", "OBS", "SEC", "PRIV", "MONEY", "ROLLOUT", "DEP", "INFRA", "UI"}
ALWAYS_FLOOR = {"SEC", "MONEY", "DEP", "INFRA"}       # production.md section 2 may add to these, never remove
# The unconditional area lines of production.md section 4; SEC in every case (strict: authorisation is hard to
# rule out from a diff), DATA, API, ROLLOUT, RELY and OBS through the receipt's `merge risk:` line.
NO_AUTO_MERGE_AREAS = ("MONEY", "INFRA", "SEC")
MERGE_RISK_AREAS = ("SEC", "DATA", "API", "ROLLOUT", "RELY", "OBS")   # gate_receipt.py prints six
CONSUMER = re.compile(r"^confirm consumer\s+\S.*\bof\s+\S", re.I)     # plan.md external_consumers, one per consumer
# The merge verdict: check_review.py verdict's output, and what done_check recomputes from it.
VERDICT_FILE = re.compile(r"^merge-verdict-r(\d+)\.json$")
ASIDE_FILE = re.compile(r"^merge-verdict-r(\d+)-malformed\.json$")      # a MALFORMED set aside for the re-ask
ANSWER_FILE = re.compile(r"^merge-r(\d+)-[a-z]+(?:-retry)?(?:-discarded)?\.out$")
VERDICT_KEYS = {"result", "reasons", "agent", "provider", "head", "diff", "answer_sha256", "run_dir", "blockers"}
VERDICTS = ("APPROVE_MERGE", "BLOCK", "MALFORMED")
CHECKED = ("CI", "RECEIPT", "DIFF", "SECRETS", "NO_AUTO_MERGE", "SCOPE")
NO_VERDICT = "no independent merge verdict on this head"
# Agent -> provider; the agents are preflight.py's (its AGENTS table), `agy` is antigravity's CLI name.
PROVIDER_OF = {"claude": "anthropic", "grok": "xai", "antigravity": "google"}
AGENT_ALIAS = {"agy": "antigravity"}
DEPLOY_WORDS = re.compile(
    r"(?i)\b(?:deploy|publish|release)\w*"
    # commands that ship with no deploy word in them
    r"|\b(?:aws\s+s3\s+(?:sync|cp|mv)|gsutil\s+(?:-m\s+)?(?:cp|rsync)|az\s+storage\s+blob\s+(?:upload|sync)"
    r"|kubectl\s+(?:apply|replace|set\s+image|rollout)|helm\s+(?:upgrade|install)|terraform\s+apply|pulumi\s+up"
    r"|docker\s+(?:push|buildx\s+build\b[^\n]*--push)|gh-pages|ghp-import|twine\s+upload|vercel\s+[^\n]*--prod"
    r"|git\s+push\s+(?:heroku|dokku|production|prod)\b|rsync\s|scp\s|eb\s+(?:create|use|swap)|cap\s+production)")
UI_MEASURES = ("contrast", "labels", "hit-targets", "clipping", "keyboard")   # ui.md section 3, required items
# items gate_receipt.py adds to the `ui measures:` line when the HEAD tree ships localisation files
# (text-scale) or an RTL locale (rtl); when the line names one, it is held to the same rule as the five above
UI_MEASURES_OPTIONAL = ("text-scale", "rtl")
XS_ASKED = ("PLAN-TEST", "PLAN-COMPLETENESS")    # check_review.py's XS_ITEMS: the tier XS seat's plan items
CI_GREEN, CI_NEUTRAL = {"SUCCESS"}, {"SKIPPED", "NEUTRAL"}
CI_RUNNING = {"PENDING", "QUEUED", "IN_PROGRESS", "WAITING", "EXPECTED", "REQUESTED"}
VOTE_FILE = re.compile(r"^vote-(Q\d+)-w\d+-r(\d+)-(.+?)(-retry\d*|-discarded)?\.out$")
# SKILL.md's big-decision list, read off a decision's question and options (not its votes, why or reversible).
VERB_AC = r"(?i:drop|defer|narrow|rewrit|remov|chang|relax|replac|weaken|split)\w*"
# Process phrases only: `narrow the type`, `row locked` or `add a field to scope` is no big decision.
VERB_WIDEN = r"(?:widen|broaden|expand|extend|grow|enlarg)\w*"
VERB_ADD = r"(?:add|includ|bring|pull|mov|put)\w*"
OWNER = r"(?:the\s+|this\s+|its\s+|our\s+|their\s+)?(?:task|request|plan|change|PR|spec)?(?:'s)?\s*"
THING = r"(?:task|request|ACs?|AC-\d+|plan|spec|scope)"
VERB_SCOPE = r"(?:add|includ|widen|expand|pull|bring|move|put|reduc|cut|shrink|drop)\w*"   # a verb before `scope`
BIG_TEXT = (("an AC dropped, deferred, narrowed or changed",
             re.compile(rf"\bAC(?:-\d+|s)?\b.*\b{VERB_AC}|\b{VERB_AC}.*\bAC(?:-\d+|s)?\b")),
            ("the scope widened", re.compile(
                rf"(?i:\b{VERB_WIDEN}\s+{OWNER}scope\b|\bscope\s+(?:is\s+|was\s+|gets\s+|got\s+)?{VERB_WIDEN}"
                rf"|\b{VERB_ADD}\b.*?\b(?:to|into)\s+(?:the|this|its|our|their)\s+{OWNER}scope\b"
                rf"|\b{VERB_ADD}\b.*?\binto\s+scope\b|\boutside\s+(?:of\s+)?{OWNER}scope\b|\bscope=\S"
                # an auditor's phrasings, with a verb (`in this scope` alone is a variable's scope, no decision)
                rf"|\b{VERB_SCOPE}\s+(?:the\s+|this\s+)?scope\b"
                rf"|\b{VERB_SCOPE}\s+(?:\S+\s+){{1,5}}?(?:in|into|to|of|out\s+of)\s+(?:the\s+|this\s+)?scope\b"
                r"|\bbe\s+(?:in|out\s+of)\s+(?:the\s+|this\s+)?scope\b|\bout[- ]of[- ]scope\b)")),
            ("a locked path", re.compile(r"(?i:\blocked[ _-](?:files?|paths?|tests?|configs?)\b"
                                         r"|\b(?:hard|soft|human)(?:-only)?[- ]tier\b"
                                         r"|\b(?:is|are|was|were|it's|stays?)\s+locked\b|\(locked\)"
                                         r"|\bhuman[- ]only\s+(?:files?|paths?|tests?|configs?)\b|\bunlock\w*)")),
            ("an open question", re.compile(r"(?i:\bopen[ _]questions?\b)")),
            ("a plan-challenge deadlock", re.compile(
                r"(?i:\b(?:plan|challenge)[- ](?:challenge[- ])?deadlock|\bdeadlock\s+(?:type|of\s+the\s+plan)"
                r"|\bbreak(?:s|ing)?\s+(?:the\s+|a\s+)?deadlock)")),
            ("a proposed fix put to a vote", re.compile(
                r"(?i:\bapply(?:ing)?\s+the\s+fix\b.*\bkeep\s+the\s+plan\b|\bproposed[_ ]fix\b)")),
            ("a T5 step", re.compile(rf"\bT5\b|(?i:\bnarrow(?:s|ed|ing)?\s+(?:down\s+)?(?:the\s+|this\s+|its\s+)?{THING}\b"
                                     rf"|\b{THING}\s+(?:is\s+|was\s+|gets\s+)?narrowed\b"
                                     rf"|\b(?:reduc|cut|shrink|trim|limit)\w*\s+(?:down\s+)?(?:the\s+|this\s+|its\s+)?scope\b"
                                     rf"|\b{VERB_AC}\b.*?\brequirements?\b)")),
            ("two product readings", re.compile(
                # only a reading of the task: `spec interpretation`, `interpret the request`, not `header interpretation`
                r"(?i:\b(?:spec|request|requirement|AC|issue)s?\s+interpretations?\b"
                r"|\binterpret\w*\s+(?:the|this)\s+(?:spec|request|requirement|issue)s?\b|\bproduct readings?\b"
                r"|\b(?:two|2|both|other|second|another)\s+readings?\b|\breadings?\s+(?:of|\(\d)|\breads?\s+as\b)")),
            ("user-visible behaviour the request did not mention", re.compile(
                r"(?i:\buser[- ]visible\b|\bvisible to (?:the )?users?\b|\busers? (?:will )?(?:see|notice)s?\b"
                r"|\b(?:not|never) (?:mentioned|asked for|requested|in the request)\b"
                r"|\brequest (?:did not|does not|didn't|doesn't) (?:mention|ask|say)\b"
                r"|\bbeyond (?:what (?:was|is|we were|I was) (?:asked|requested)|the request)\b)")),
            ("pass-env, home-allow or allow-credential-env", re.compile(
                r"(?i:\bpass[-_ ]env\b|\bhome[-_ ]allow\b|\ballow[-_]credential[-_]env\b)")))
NOT_QUESTION = re.compile(r"^\s*(?:votes|chosen|why|reversible)\s*:", re.I)
# the machine fields of a `decision:` line (SKILL.md, "Full autonomy"); a `y`, or a field missing, makes it big
DECISION_FIELDS = ("changes_ac", "widens_scope", "user_visible", "locked_path")
# Only an exact machine token is stripped before BIG_TEXT reads the question: words glued to one stay and are read
MACHINE_WORD = re.compile(r"(?<![\w-])(?:(?:changes_ac|widens_scope|user_visible|locked_path)=[yn]|class\s*[:=]\s*"
                          r"(?:big|small))[,;]?(?=[\s|]|$)", re.I)


def big_reasons(text):
    """Why a `decision:` line (its text after the prefix) is big; empty when it is small. Big: `class: big` (or
    `class=big`); a machine field `y`, missing or not `y|n`; or its question or options read as SKILL.md's list
    (BIG_TEXT, a cross-check: it makes a line big even when every field says `n`)."""
    question = " | ".join(f for f in MACHINE_WORD.sub(" ", text).split("|") if not NOT_QUESTION.match(f))
    why = [what for what, pattern in BIG_TEXT if pattern.search(question)]
    classes = re.findall(r"(?<![\w-])class\s*[:=]\s*([^\s|]*)", text, re.I)
    if any(re.fullmatch(r"big[,;]?", c, re.I) for c in classes):
        why.append("class big")
    if any(not re.fullmatch(r"(?:big|small)[,;]?", c, re.I) for c in classes):
        why.append("class not big|small")
    if len(classes) > 1:
        why.append("class given twice")
    for field in DECISION_FIELDS:
        found = re.findall(rf"(?<![\w-]){field}=([^\s|]*)", text)
        value = found[0].rstrip(",;").lower() if len(found) == 1 else None
        if value == "y":
            why.append(f"{field}=y")
        elif value != "n":
            why.append(f"{field} " + ("missing" if not found else "not y|n" if len(found) == 1 else "given twice"))
    return why
PRODUCTION = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "references", "production.md")


class BadInput(Exception):
    pass


def read(path, what):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as err:
        raise BadInput(f"cannot read {what} {path}: {err.strerror}")


def load_json(path, what):
    try:
        return json.loads(read(path, what))
    except ValueError as err:
        raise BadInput(f"{what} {path} is not JSON: {err}")


def sha256(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def same_commit(a, b):
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    return len(a) >= 7 and len(b) >= 7 and (a.startswith(b) or b.startswith(a))


def always_areas():
    """The areas production.md section 2 marks as always requiring a run, plus the floor."""
    text = read(PRODUCTION, "production.md")
    section = re.search(r"^## 2\..*?(?=^## 3\.)", text, re.M | re.S)
    if not section:
        raise BadInput(f"{PRODUCTION} has no section 2")
    found = set()
    for row in re.findall(r"^\|(.+)\|\s*$", section.group(0), re.M):
        cells = [cell.strip() for cell in row.split("|")]
        if len(cells) >= 2 and cells[-1].lower().startswith("always"):
            found |= set(re.findall(r"`([A-Z]+)`", cells[0])) & AREAS
    return found | ALWAYS_FLOOR


def needs_human_lines(journal):
    """Number the needs_human: lines and find the unblocked: line that closes each. A line closed by its id again
    (after a newer review) counts from its newest closing; `closings` keeps every (index, text)."""
    lines, unknown, without_id = [], [], []
    for i, (prefix, text) in enumerate(journal):
        if prefix == "needs_human":
            lines.append({"id": f"N{len(lines) + 1}", "text": text, "at": i, "closed_by": None, "closed_at": None,
                          "closings": []})
        elif prefix == "unblocked":
            resume = RESUME.match(text) if s1_predicate("is_resume")(text) else None    # the exact form only
            by_id = BY_ID.match(text)
            if resume:
                for line in lines:
                    if line["closed_by"] is None and OWN_STOP[resume.group(1).lower()].match(line["text"]):
                        line["closed_by"], line["closed_at"] = text, i
                        line["closings"].append((i, text))
            elif by_id:
                named = {name.strip() for name in by_id.group(1).split(",")}
                known = {line["id"] for line in lines}
                unknown += sorted(named - known)
                for line in lines:
                    if line["id"] in named:            # the newest closing counts
                        line["closed_by"], line["closed_at"] = text, i
                        line["closings"].append((i, text))
            else:
                without_id.append(text)
    return lines, unknown, without_id


def run_elsewhere(ev, nh, journal):
    """{AREA: the needs_human line that shows its run was done elsewhere, or None} for every
    $EV/prod-<AREA>-unavailable.log. Run elsewhere: a closed `needs_human: run <what> for <AREA>` (DEP:
    `run a dependency audit …`) written after the newest `gate:` line, as a closed UI measure line is; never
    auto-merged."""
    gates_at = [i for i, (prefix, _) in enumerate(journal) if prefix == "gate"]
    out = {}
    for path in sorted(glob.glob(os.path.join(ev, "prod-*-unavailable.log"))):
        area = os.path.basename(path)[5:-16]
        if area not in AREAS:
            continue                                  # prod-DEP-licence-unavailable.log is DEP's (dep_problems)
        asked = re.compile(r"run a dependency audit\b" if area == "DEP" else rf"run .+ for {re.escape(area)}\b", re.I)
        done = [line for line in nh if asked.match(line["text"]) and line["closed_at"] is not None
                and line["at"] > (gates_at[-1] if gates_at else -1)]
        out[area] = done[-1] if done else None
    return out


WAIT_KINDS = ("secrets", "sast", "ui", "prod")


def waiting_sources(receipt, ev):
    """([(kind, name)], why not readable): what a WAIT_AREA receipt waits on. Read from its machine line `waiting:
    <kind> <name> · …` (gate_receipt.py, kinds secrets|sast|ui|prod); a receipt without that line (an older
    gate_receipt.py) gives the union of its `secret scanner:`/`sast:` tools `unavailable here`, its `ui measures:`
    items `=unavailable`, its `area evidence:` logs `prod-<AREA>-unavailable.log` and those logs in $EV."""
    line = re.search(r"^waiting:[ \t]*(.*)$", receipt, re.M)
    if line:
        out = []
        for part in (p.strip() for p in line.group(1).split("·")):
            found = re.fullmatch(r"(\S+)\s+(\S+)", part)
            if not found or found.group(1) not in WAIT_KINDS:
                return out, f"`waiting:` names `{part}`, not `<secrets|sast|ui|prod> <name>`"
            out.append((found.group(1), found.group(2)))
        return out, (None if out else "the `waiting:` line names nothing")
    out = []
    for kind, label in (("secrets", "secret scanner"), ("sast", "sast")):
        text = re.search(rf"^{label}:(.*)$", receipt, re.M)
        out += [(kind, tool) for tool in re.findall(r"(\S+) unavailable here", text.group(1) if text else "")]
    ui = re.search(r"^ui measures:(.*)$", receipt, re.M)
    out += [("ui", item) for item in re.findall(r"([a-z-]+)=unavailable\b", ui.group(1) if ui else "")]
    area = re.search(r"^area evidence:(.*)$", receipt, re.M)
    areas = set(re.findall(r"prod-([A-Z]+)-unavailable\.log", area.group(1) if area else ""))
    areas |= {os.path.basename(p)[5:-16] for p in glob.glob(os.path.join(ev, "prod-*-unavailable.log"))} & AREAS
    out += [("prod", a) for a in sorted(areas)]
    return out, (None if out else "the receipt has no `waiting:` line and names no source that waits")


def ci_from_file(path):
    """(state, checks) from `gh pr checks --json name,state,workflow,link`."""
    text = read(path, "CI checks file").strip()
    if not text:
        return "none", []
    try:
        checks = json.loads(text)
    except ValueError as err:
        raise BadInput(f"CI checks file {path} is not JSON: {err}")
    if not isinstance(checks, list) or not all(isinstance(c, dict) and isinstance(c.get("name"), str)
                                               and isinstance(c.get("state"), str) for c in checks):
        raise BadInput(f"{path} is not the output of `gh pr checks --json name,state,workflow,link`")
    states = [c["state"].upper() for c in checks]
    if any(s not in CI_GREEN | CI_NEUTRAL | CI_RUNNING for s in states):
        return "red", checks
    if any(s in CI_RUNNING for s in states):
        return "running", checks
    return ("green" if any(s in CI_GREEN for s in states) else "none"), checks


def open_change_requests(pr, ignore):
    """Logins whose latest deciding review is CHANGES_REQUESTED."""
    reviews = pr.get("reviews")
    if not isinstance(reviews, list):
        raise BadInput("the PR file has no `reviews` list")
    latest = {}
    order = sorted(range(len(reviews)), key=lambda i: (str(reviews[i].get("submittedAt") or "")
                                                       if isinstance(reviews[i], dict) else "", i))
    for i in order:
        review = reviews[i]
        login = ((review.get("author") or {}).get("login") if isinstance(review, dict) else None)
        state = review.get("state") if isinstance(review, dict) else None
        if not isinstance(login, str) or not login or not isinstance(state, str):
            raise BadInput(f"review {i + 1} of the PR file has no author login or state")
        if state.upper() in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[login.lower()] = (login, state.upper())
    return sorted(login for key, (login, state) in latest.items() if state == "CHANGES_REQUESTED" and key not in ignore)


YAML_KEY = re.compile(r"""^(\s*)(?:-\s+)?(['"]?)([A-Za-z0-9_.-]+)\2\s*:(?:\s+|$)(.*)$""")


def indent_of(line):
    return len(line) - len(line.lstrip(" "))


def yaml_value(raw):
    """A one-line plain or quoted YAML scalar: quotes removed, a plain scalar's ` #` comment dropped."""
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        body = raw[1:-1]
        return body.replace("''", "'") if raw[0] == "'" else body.replace('\\"', '"')
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def child_block(lines, at):
    """The index range (start, end) of the lines under line `at`: every later line that is blank, a comment, or more
    indented than it, up to the first that is not."""
    own, end = indent_of(lines[at]), at + 1
    while end < len(lines) and (not lines[end].strip() or lines[end].lstrip().startswith("#")
                                or indent_of(lines[end]) > own):
        end += 1
    return at + 1, end


def run_commands(lines, at, key_col):
    """The commands of a `run:` key on line `at` (0-based) whose key starts at column key_col: [(command, first,
    last)] with 1-based line numbers. A one-line value is one command; a `|` block gives one command per line (a line
    ending in `\\` joins the next); a `>` block is one folded command. None when the value cannot be read here."""
    value = YAML_KEY.match(lines[at]).group(4).strip()
    if value and value[0] not in "|>":
        if value[0] in "[{&*!" or (value[0] in "'\"" and (len(value) < 2 or value[-1] != value[0])):
            return None
        return [(yaml_value(value), at + 1, at + 1)]
    style = value[:1]
    body, end = [], at + 1
    while end < len(lines) and (not lines[end].strip() or indent_of(lines[end]) > key_col):
        body.append((end, lines[end]))
        end += 1
    while body and not body[-1][1].strip():
        body.pop()
    if not body:
        return None
    if style == ">":
        return [(" ".join(text.strip() for _, text in body if text.strip()), body[0][0] + 1, body[-1][0] + 1)]
    out, pending = [], None
    for i, text in body:
        part = text.strip()
        if pending:
            command, first = pending
            part, pending = command + " " + part, None
        else:
            first = i + 1
        if not part:
            continue
        if part.endswith("\\"):
            pending = (part[:-1].rstrip(), first)
            continue
        out.append((part, first, i + 1))
    if pending:
        out.append((pending[0], pending[1], body[-1][0] + 1))
    return out


# A `run:` script whose failure might not turn the step red, or that might skip the command: shell control flow, an
# early exit, a heredoc body, errexit switched off
SCRIPT_GUARD = re.compile(r"^(?:exit|return|if|then|else|elif|fi|case|esac|while|until|for|do|done|trap|set\s+\+\w*e)\b|"
                          r"^[({]|<<|\|\|\s*(?:true|:|exit)\b|;\s*(?:exit|true)\b")
# Step or job keys that can skip a step or keep its failure from failing the check
GUARD_KEYS = ("if", "continue-on-error", "shell")


def workflow_jobs(text):
    """{job id: {"name": its `name:` or None, "matrix": bool, "runs": [(run line, [(command, first, last)]), …]}} of a GitHub
    Actions workflow, read with a small indentation parser: the `run:` value of each item of each job's
    `steps:` list. A job whose steps cannot be read (a flow list, an anchor) has no runs."""
    lines = text.splitlines()
    top = next((i for i, l in enumerate(lines) if re.match(r"""^['"]?jobs['"]?\s*:\s*(?:#.*)?$""", l)), None)
    if top is None:
        return {}
    jobs, (start, end) = {}, child_block(lines, top)
    keys = [i for i in range(start, end) if lines[i].strip() and not lines[i].lstrip().startswith("#")]
    if not keys:
        return {}
    job_col = indent_of(lines[keys[0]])
    for i in keys:
        found = YAML_KEY.match(lines[i])
        if indent_of(lines[i]) != job_col or not found or lines[i].lstrip().startswith("-"):
            continue
        job = {"name": None, "matrix": False, "runs": [], "guard": None}
        jobs[found.group(3)] = job
        j0, j1 = child_block(lines, i)
        fields = [k for k in range(j0, j1) if lines[k].strip() and not lines[k].lstrip().startswith("#")]
        field_col = indent_of(lines[fields[0]]) if fields else None
        for k in fields:
            key = YAML_KEY.match(lines[k])
            if not key or indent_of(lines[k]) != field_col or lines[k].lstrip().startswith("-"):
                continue
            if key.group(3) == "name":
                job["name"] = yaml_value(key.group(4))
            elif key.group(3) in ("if", "continue-on-error"):
                job["guard"] = f"the job has `{key.group(3)}:` (line {k + 1})"
            elif key.group(3) == "defaults" and any(re.match(r"\s+shell\s*:", lines[m])
                                                    for m in range(*child_block(lines, k))):
                job["guard"] = f"the job sets a `shell:` default (line {k + 1})"
            elif key.group(3) == "strategy":
                job["matrix"] = any(re.match(r"\s+matrix\s*:", lines[m]) for m in range(*child_block(lines, k)))
            elif key.group(3) == "steps" and not key.group(4).split("#", 1)[0].strip():
                s0, s1 = child_block(lines, k)
                for m in range(s0, s1):
                    item = re.match(r"^(\s*)-\s+", lines[m])
                    if not item:
                        continue
                    col = len(item.group(0))                # the column of the item's keys
                    found_runs, guard = [], None
                    for n in range(m, child_block(lines, m)[1] if indent_of(lines[m]) < col else m + 1):
                        step = YAML_KEY.match(lines[n])
                        on_item = n == m or indent_of(lines[n]) == col
                        if step and on_item and step.group(3) in GUARD_KEYS:
                            guard = f"the step has `{step.group(3)}:` (line {n + 1})"
                        if step and on_item and step.group(3) == "run":
                            commands = run_commands(lines, n, col)
                            if commands:
                                found_runs.append((n + 1, commands))
                    for run_line, commands in found_runs:
                        why = guard or next((f"its script has `{c}` (line {a})" for c, a, _ in commands
                                             if len(commands) > 1 and SCRIPT_GUARD.search(c)), None)
                        job["runs"].append((run_line, commands, why))   # the `run:` line, its commands, why not
    return jobs


def ci_line_shown(ci_line, receipt, repo, checks):
    """None when the CI: line is verified, otherwise why not."""
    runs = CI_RUNS.match(ci_line or "")
    if not runs:
        return "the newest `CI:` journal line is not `CI: <job> runs <command> (<file>:<line>)`" if ci_line else \
            "no `CI: <job> runs <command> (<file>:<line>)` journal line"
    green = [c for c in checks if c["name"] == runs.group("job") and c["state"].upper() in CI_GREEN]
    if not green:
        return f"`{runs.group('job')}` of the `CI:` line is not a check of ci-checks.json that ended SUCCESS"
    if not locked_files.matches(runs.group("file"), getattr(locked_files, "CI", [])):
        return f"{runs.group('file')} of the `CI:` line is not a CI definition (locked_files.py, CI list)"
    if not repo:
        return "the `CI:` line is not verified: no --repo"
    base = re.search(r"^base:\s*([0-9a-f]{7,64})\b", receipt, re.M)
    if not base:
        return "the receipt has no `base: <sha>` to verify the `CI:` line against"
    shown = subprocess.run(["git", "-C", repo, "show", f"{base.group(1)}:{runs.group('file')}"],
                           capture_output=True, text=True, errors="replace")
    if shown.returncode != 0:
        return f"{runs.group('file')} is not in the receipt's base {base.group(1)}"
    first = int(runs.group("first"))
    last = int(runs.group("last") or first)
    where = f"{runs.group('file')}:{runs.group('first')}" + (f"-{runs.group('last')}" if runs.group("last") else "")
    if first < 1 or last < first:
        return f"{where}: not a line range"
    # the workflow is parsed; the cited lines lie inside a `run:` value of a step of the named job, and
    # the command is one whole command line of that script (or the whole one-line value), never a substring of it
    if not re.match(r"^\.github/workflows/[^/]+\.ya?ml$", runs.group("file")):
        return (f"{runs.group('file')} is not a GitHub Actions workflow (.github/workflows/<name>.yml): only a "
                "workflow's job steps can be read to show the check runs the suite")
    job = runs.group("job")
    jobs = workflow_jobs(shown.stdout)
    named = [spec for key, spec in jobs.items() if job in (key, spec["name"])
             or (spec["matrix"] and any(job.startswith(f"{n} (") and job.endswith(")") for n in (key, spec["name"]) if n))]
    if not named:
        return f"{runs.group('file')} on the base has no job `{job}` (its key or its `name:`) with readable steps"
    command = " ".join(runs.group("cmd").split())
    for spec in named:
        for key_line, script, guard in spec["runs"]:
            if not (key_line <= first and last <= script[-1][2]):
                continue
            if any(" ".join(cmd.split()) == command and first <= a and b <= last for cmd, a, b in script):
                guard = spec["guard"] or guard
                if guard:
                    return (f"{where}: `{runs.group('cmd')}` may not run, or its failure may not fail `{job}`: {guard} "
                            "(cite a plain step of a job without `if:`/`continue-on-error:`)")
                return None
            return (f"{where} lies in a `run:` step of `{job}` on the base, but `{runs.group('cmd')}` is not one whole "
                    "command line of it")
    return f"{where} on the base is not inside a `run:` value of a step of the job `{job}`"


def ignore_honoured(ev, login):
    """None when the run $EV/collaborators-<login>/ shows `read` or `none` for that login, otherwise why the review
    still counts. The run is `run_logged.py start` of `gh api repos/<o>/<r>/collaborators/<login>/permission`."""
    run = os.path.join(ev, f"collaborators-{login}")
    try:
        code = read(os.path.join(run, "exit"), "run exit").strip()
        cmdline = read(os.path.join(run, "cmdline"), "run cmdline").splitlines()
        answer = json.loads(read(os.path.join(run, "out.log"), "run output"))
    except (BadInput, ValueError):
        return f"no finished run collaborators-{login}/ (out.log, exit, cmdline) in the evidence directory"
    asked = re.compile(r"(?:/|^)repos/[^/\s]+/[^/\s]+/collaborators/" + re.escape(login) + r"/permission$", re.I)
    if code != "0" or [os.path.basename(a) for a in cmdline[:1]] + cmdline[1:2] != ["gh", "api"] or not any(asked.search(arg) for arg in cmdline[2:]):
        return f"collaborators-{login}/ is not a run of `gh api repos/<o>/<r>/collaborators/{login}/permission` that exited 0"
    user = answer.get("user") if isinstance(answer, dict) else None
    if not isinstance(user, dict) or str(user.get("login") or "").lower() != login.lower():
        return f"collaborators-{login}/out.log is not the permission of {login} (`user.login`)"
    if str(answer.get("permission")).lower() in ("read", "none"):
        return None
    return f"collaborators-{login}/out.log gives permission `{answer.get('permission')}`"


def vote_in(path, question, options):
    """(vote, most_conservative) of the one JSON vote on `question` in an answer file, or (None, why)."""
    text = read(path, "vote file")
    decoder, found = json.JSONDecoder(), []
    for start in [m.start() for m in re.finditer(r"\{", text)]:
        try:
            obj, _ = decoder.raw_decode(text, start)
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("question") == question:
            found.append(obj)
    if not found:
        return None, f"no JSON vote on {question}"
    picked = {json.dumps([obj.get("vote", obj.get("option")), obj.get("most_conservative")]) for obj in found}
    obj = found[-1]
    vote, conservative = obj.get("vote", obj.get("option")), obj.get("most_conservative")
    if len(picked) > 1 or ("vote" in obj and "option" in obj and obj["vote"] != obj["option"]):
        return None, f"more than one different vote on {question}"
    if not all(isinstance(n, int) and not isinstance(n, bool) and n in options for n in (vote, conservative)):
        return None, f"a vote or most_conservative not among the options {sorted(options)} (a 0 counts as missing)"
    return vote, conservative


VOTE_LEAK = re.compile(r"vote_self|\"vote\"\s*:|\bvotes?\s*:|\b(?:my|our|the author's) (?:vote|preference)\b|"
                       r"\bI (?:vote|prefer)\b", re.I)


def vote_run(path, agent, journal, excluded):
    """(why not, run dir): `path` is the out.log of the run its newest `call:` line names, a call of `agent` under a
    `tmp:` directory that exited 0 and runs that agent's own CLI under `preflight.py wrap`, an agent .aas/config
    allows (call_run, run_problems: the checks of a review seat)."""
    name = os.path.basename(path)
    calls = [text for prefix, text in journal if prefix == "call" and names(name, text)]
    run = re.search(r"(?:^|\s)run=(\S+)", calls[-1]) if calls else None
    if not run:
        return [f"no `call:` line names {name} with `run=<run dir>`"], None
    why = [w for w in [call_run(journal, run.group(1), name, agent)] if w]
    problems, cmdline = run_problems(run.group(1), hashlib.sha256(raw(path)).hexdigest(), agent, excluded)
    return why + problems, (run.group(1) if cmdline is not None else None)


def vote_prompt(run, name, question, agent, text, plans=()):
    """Why the one prompt the run recorded is not what `build_prompt.py --station vote --agent <agent>` writes for
    blocks rebuilt from the journal before the vote's `call:` line, or None: only blocks the vote station allows
    (build_prompt.station_allows); REQUEST (and SPEC and DECISIONS once the journal has a `spec:` line) equal to
    build_prompt's; a QUESTION that names the question and shows no vote; a PLAN whose sha256 is one of `plans` (the
    approved plan, or a draft a challenger checked); a spilled block read from the run's checkout (its `cwd`)."""
    digests = sorted(set(prompts_recorded(run)))
    if len(digests) != 1:
        return f"its run {run} records {'no' if not digests else 'more than one'} prompt"
    prompt, why = recorded_prompt(run, digests[0])
    if why:
        return why
    try:
        _, bp = review_tools()
        data = raw(prompt).decode("utf-8")
        cwd = os.path.join(run, "cwd")
        root = read(cwd, "the run's cwd").strip() if os.path.isfile(cwd) else None
        nonce, blocks, spilled = bp.parse_prompt(data, root=root)
        at = bp.call_index(text, answer=name)
        spec = any(p == "spec" for p, _ in bp.journal_entries(bp.journal_slice(text, at)))
        want = {"REQUEST": bp.request_block(text, at), "SPEC": bp.spec_block(text, at) if spec else None,
                "DECISIONS": bp.decisions_block(text, at)}
        problems = [f"block {n} is not sent with a vote" for n in blocks if not bp.station_allows("vote", n)]
        problems += [f"its {n} is not the journal's before the call" for n in want
                     if (n in blocks or n == "REQUEST" or spec) and blocks.get(n) != want[n]]
        if "PLAN" in blocks and not {hashlib.sha256((blocks["PLAN"] + end).encode("utf-8")).hexdigest()
                                     for end in ("\n", "")} & set(plans):
            problems.append("its PLAN is neither the approved plan nor a plan draft a challenger checked")
        ask = blocks.get("QUESTION") or ""
        if not re.search(rf"\b{re.escape(question)}\b", ask) or VOTE_LEAK.search(ask):
            problems.append(f"its QUESTION does not name {question}, or shows a vote")
        if not problems and bp.rebuild("vote", blocks, nonce, spilled, agent=agent) != data:
            problems.append("it is not what build_prompt.py --station vote writes for its blocks")
    except Exception as err:                    # noqa: BLE001  (a prompt that cannot be rebuilt binds nothing)
        problems = [f"it cannot be rebuilt ({type(err).__name__}: {str(err)[:120]})"]
    return f"its prompt {prompt}: " + "; ".join(problems) if problems else None


def vote_checked(path, agent, journal, excluded, text, question, plans=(), effort=None):
    """Why the vote file of `agent` does not count (empty: it counts): its run (vote_run), its effort (`effort`, the
    level the task needs, effort_problem) and its prompt."""
    why, run = vote_run(path, agent, journal, excluded)
    if run and not why:
        try:
            cmdline = read_run(run)[2]
        except BadInput as err:
            cmdline, why = [], why + [str(err)]
        why += [w for w in [effort and effort_problem(cmdline, agent, effort)] if w]
        prompt = vote_prompt(run, os.path.basename(path), question, agent, text, plans)
        why += [prompt] if prompt else []
    return why


def names(name, text):
    """True when a token of the journal line is the file `name` or a path ending in it (`$EV/<name>`)."""
    return any(os.path.basename(token) == name for token in text.split())


def raw(path):
    with open(path, "rb") as handle:
        return handle.read()


def call_run(journal, run_dir, answer, agent, role=None):
    """None when run_dir is the `run=` of the newest `call:` line (of `role`, when given) naming the answer file, that
    line names `agent`, and run_dir lies under a `tmp:` directory of the journal; else why not."""
    what = f"`call: {role} …` line" if role else "`call:` line"
    calls = [text for prefix, text in journal if prefix == "call" and names(answer, text)
             and (role is None or text.split()[0] == role)]
    run = re.search(r"(?:^|\s)run=(\S+)", calls[-1]) if calls else None
    if not run:
        return f"no {what} names {answer} with `run=<run dir>`"
    real = os.path.realpath(run_dir)
    if os.path.realpath(run.group(1)) != real:
        return f"the {what} of {answer} names run {run.group(1)}, not {run_dir}"
    words = calls[-1].split()
    if len(words) < 2 or agent_of(words[1]) != agent_of(agent):
        return f"the {what} of {answer} is not a call of {agent}"
    tmps = [os.path.realpath(text.split()[0]) for prefix, text in journal if prefix == "tmp" and text.split()]
    if not any(real.startswith(t.rstrip(os.sep) + os.sep) for t in tmps):
        return f"its run directory {run_dir} is not under a `tmp:` directory of the journal"
    return None


def prompts_recorded(run_dir):
    """The prompt hashes the run directory's `prompt` and `stdin` records (run_logged.py) hold."""
    recorded = []
    for name in ("prompt", "stdin"):
        try:
            recorded += [line.split()[0] for line in read(os.path.join(run_dir, name), "prompt record").splitlines()
                         if line.split()]
        except BadInput:
            pass
    return recorded


def prompt_bound(run_dir, digest, tool="check_review.py verdict"):
    """None when the run directory's `prompt` or `stdin` record (run_logged.py) holds digest, else why not."""
    if not re.fullmatch(r"[0-9a-f]{64}", str(digest or "")):
        return f"it has no `prompt_sha256`: {tool} ran without --prompt"
    return None if digest in prompts_recorded(run_dir) else \
        f"its `prompt_sha256` is not a prompt its run read ({run_dir}/prompt, /stdin)"


def read_run(run):
    """(out.log bytes, exit code text, cmdline list) of a run_logged.py run directory; BadInput when incomplete."""
    try:
        out = raw(os.path.join(run, "out.log"))
    except OSError:
        raise BadInput(f"its run directory {run or '(none)'} is gone or incomplete (out.log, exit, cmdline)")
    try:
        code = read(os.path.join(run, "exit"), "run exit").strip()
        cmdline = [re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), line)   # run_logged escapes
                   for line in read(os.path.join(run, "cmdline"), "run cmdline").split("\n") if line]
    except BadInput:
        raise BadInput(f"its run directory {run or '(none)'} is gone or incomplete (out.log, exit, cmdline)")
    return out, code, cmdline


def journal_checkout(journal_path):
    """The checkout whose .aas/tasks/ holds the journal (<root>/.aas/tasks/<slug>.md), when it is a git checkout."""
    tasks = os.path.dirname(os.path.abspath(journal_path))
    aas = os.path.dirname(tasks)
    if os.path.basename(tasks) != "tasks" or os.path.basename(aas) != ".aas":
        return None
    root = os.path.dirname(aas)
    found = subprocess.run(["git", "-C", root, "rev-parse", "--git-dir"], capture_output=True)
    return root if found.returncode == 0 else None


def config_path(journal_path, repo):
    """$ROOT/.aas/config ($ROOT from the journal's <root>/.aas/tasks/<slug>.md, else --repo), or None."""
    tasks = os.path.dirname(os.path.abspath(journal_path))
    aas = os.path.dirname(tasks)
    root = os.path.dirname(aas) if os.path.basename(tasks) == "tasks" and os.path.basename(aas) == ".aas" else repo
    return os.path.join(root, ".aas", "config") if root else None


def config_trust(journal_path, repo, ev, checkout, base, head):
    """None when the trust keys of .aas/config (`continuous_deploy: no`, `trusted_authors:`) may be honoured, else
    why not: the file must be the one preflight.py read at station 0 — its sha256 equal to
    `config_sha256` of $EV/preflight.json (null there: no file then, so none may exist now) — and it must not be
    in the diff base..head. Agents never edit .aas/config; a line written after the preflight is not a human's
    as far as the files show."""
    path = config_path(journal_path, repo)
    try:
        pre = json.loads(read(os.path.join(ev, "preflight.json"), "preflight.json"))
    except (BadInput, ValueError):
        return "no readable $EV/preflight.json records the sha256 of .aas/config (preflight.py check, station 0)"
    if not isinstance(pre, dict) or "config_sha256" not in pre:
        return "$EV/preflight.json records no `config_sha256` (run preflight.py check of this version)"
    now = sha256(path) if path and os.path.isfile(path) else None
    if now != pre.get("config_sha256"):
        return ".aas/config is not the file preflight.py read at station 0 (its sha256 differs from preflight.json's " \
               "`config_sha256`): a human re-runs preflight.py check after editing it"
    if base and head:
        changed, why = git_out(checkout, "diff", "--name-only", base, head, "--", ".aas/config")
        if changed is None:
            return f"whether the diff touches .aas/config cannot be read ({why})"
        if changed.strip():
            return ".aas/config is in the diff"
    return None


def pins_digest(pins):
    """The `config=<digest>` of the task's first `preflight:` journal line: the first 12 hex of sha256 over
    json.dumps(pins, sort_keys=True), pins being `config_pins_first` of preflight.json (`config_pins` when the base
    commits .aas/config)."""
    return hashlib.sha256(json.dumps(pins, sort_keys=True).encode()).hexdigest()[:12]


CONFIG_MARK = re.compile(r"(?<!\S)config=([0-9a-f]{12})(?!\S)")


def preflight_record(ev):
    """$EV/preflight.json as a dict, or None when it is missing or not a JSON object."""
    try:
        pre = json.loads(read(os.path.join(ev, "preflight.json"), "preflight.json"))
    except (BadInput, ValueError):
        return None
    return pre if isinstance(pre, dict) else None


def config_drift(journal_path, journal_text, repo, base, ev):
    """Items where a key of preflight.RELAX_KEYS (a key that can relax a check) is not the value the task may use,
    by preflight.relax_record, the rule preflight.py refuses on at station 0: a base that commits .aas/config, its
    copy there; else the pins of the task's first preflight, which $EV/preflight.json holds and the first
    `preflight:` journal line binds (`config=<pins_digest>`), so a new preflight.json cannot pin again. Fails
    closed: no base, no preflight.json or pins, no `config=` on the first line, or a preflight.py without it."""
    path = config_path(journal_path, repo)
    if not path:
        return []
    root = os.path.dirname(os.path.dirname(path))
    if not base:
        return [".aas/config cannot be compared with the base: the receipt has no `base: <sha>`"]
    pre = preflight_record(ev)
    if pre is None:
        return ["no readable $EV/preflight.json holds the pins of .aas/config (preflight.py check, station 0)"]
    try:
        import preflight                    # noqa: E402
        untracked = pre.get("config_base") == preflight.UNTRACKED
        pins = pre.get("config_pins_first") if untracked else pre.get("config_pins")
        if not isinstance(pins, dict):
            return ["$EV/preflight.json records no pins of .aas/config (run preflight.py check of this version)"]
        lines, _ = preflight.relax_record(root, base, dict(pre, root=root))   # its pins, whichever checkout it read
    except Exception as err:                # noqa: BLE001  (fail closed)
        return [f".aas/config cannot be compared with the base {base[:12]} ({type(err).__name__}: {str(err)[:120]})"]
    items = [re.sub(r"^needs_human:\s*", "", str(line)) for line in lines]
    marks = [CONFIG_MARK.search(text) for prefix, text in _journal.journal_entries(journal_text or "")
             if prefix == "preflight"]
    if not any(marks):
        items.append("no `preflight:` line of the journal carries `config=<digest>`: a task begun before the pins "
                     "were bound — re-run preflight on a new task")
    elif not marks[0]:
        items.append("the first `preflight:` line of the journal carries no `config=<digest>` of the pins")
    elif marks[0].group(1) != pins_digest(pins):
        items.append(f"the first `preflight:` line's config={marks[0].group(1)} is not {pins_digest(pins)}, the "
                     "digest of $EV/preflight.json's pins: pinned again after the task began")
    return items


def config_of(journal_path, repo):
    """The keys of $ROOT/.aas/config that decide who may receive the source: ($ROOT from the journal's
    <root>/.aas/tasks/<slug>.md, else --repo). No file: the defaults."""
    keys, path = {}, config_path(journal_path, repo)
    if path and os.path.isfile(path):
        for line in read(path, ".aas/config").splitlines():
            found = re.match(r"\s*([a-z_]+)\s*:\s*(.*?)\s*$", line)
            if found and not line.lstrip().startswith("#"):
                if found.group(1) == "providers" and "providers" in keys:
                    raise BadInput(f"{path} sets providers twice")
                keys.setdefault(found.group(1), found.group(2))
    return keys


def allowed_agents(config):
    """{agent: why it may not receive the source}: the agents of `providers` (default claude, grok, and antigravity
    only with `web_search_ok: antigravity`, whose web search cannot be turned off; SKILL.md, config)."""
    listed = [a.strip().lower() for a in config["providers"].split(",") if a.strip()] if "providers" in config else None
    search_ok = {a.strip().lower() for a in config.get("web_search_ok", "").split(",") if a.strip()}
    why = {}
    for agent in PROVIDER_OF:
        if listed is not None and agent not in listed:
            why[agent] = "not in providers (.aas/config)"
        elif agent == "antigravity" and "antigravity" not in search_ok:
            why[agent] = "web search not accepted (.aas/config has no `web_search_ok: antigravity`)"
    return why


def not_allowed(agent, excluded):
    """Why `agent` (any name agent_of reads) may not receive the task's source, or None."""
    name = agent_of(agent)
    return f"{name} received the task's source but may not: {excluded[name]}" if name in excluded else None


# What `check_review.py check` prints and merge copies onto each seat of review-merged.json.
CHECK_KEYS = {"verdict", "class", "agent", "provider", "answer_file", "answer_sha256", "P0", "P1", "P2", "scores",
              "llm_avg", "effective", "mechanical", "stand_in", "caller_coverage", "effort", "receipt_sha256",
              "needs_human", "irreversible", "ui_visual", "run_cmdline", "reject_kind"}
SEAT_COPY = ("agent", "provider", "model", "verdict", "class", "P0", "P1", "P2", "scores", "llm_avg", "answer_file",
             "answer_sha256", "images_answer_file", "images_answer_sha256", "run_cmdline")
# The shape of review-merged.json that the checks below read; anything else is not merge's output (exit 2).
MERGED_TYPES = {"reviewers": list, "needs_human": list, "reversible_no": list, "adjudication_files": list,
                "bound": dict, "effort": dict, "scores": dict, "effective": int, "mechanical": int}


def check_shape(merged, where):
    """Raise BadInput unless review-merged.json has the types merge writes."""
    for key, kind in MERGED_TYPES.items():
        value = merged.get(key)
        if value is not None and (not isinstance(value, kind) or isinstance(value, bool)):
            raise BadInput(f"{where}: `{key}` is not a {kind.__name__}: not the output of `check_review.py merge`")
    if not all(isinstance(seat, dict) for seat in merged["reviewers"] or []):
        raise BadInput(f"{where}: `reviewers` is not a list of objects")
    for scores in [merged.get("scores")] + [seat.get("scores") for seat in merged["reviewers"] or []]:
        if scores and not all(isinstance(n, int) and not isinstance(n, bool) for n in scores.values()):
            raise BadInput(f"{where}: a score is not a whole number")


def derived_pass(checks, merged, tier):
    """The PASS result merge derives from the seats' check files, and the seat whose score it takes.

    (None, None) when the check files support no PASS. The adjudication itself is not redone here (it needs the
    diff and a checkout); a PASS after adjudication is supported only when one well-formed P1 or score rejection
    met a PASS with no P0 on either side, and the adjudication answer is bound."""
    verdicts = [c["verdict"] for c in checks]
    stand_in = any(c["stand_in"] for c in checks)
    if tier in ("S", "XS"):
        ok = verdicts == ["PASS"] and not (tier == "XS" and stand_in)
        return (f"PASS (tier {tier}, one reviewer)", None) if ok else (None, None)
    if len(checks) == 1:
        ok = verdicts == ["PASS"] and not stand_in and str(merged.get("one_independent") or "").strip()
        return ("PASS (one independent reviewer)", checks[0]) if ok else (None, None)
    providers = [str(c["provider"] or "").lower() for c in checks]
    if "" in providers or providers[0] == providers[1]:
        return None, None
    if verdicts == ["PASS", "PASS"] and stand_in:
        # F3, as check_review.py merge: one seat is independent, its score is taken; both stand-ins: no result
        independent = [c for c in checks if not c["stand_in"]]
        if not independent:
            return None, None
        result, seat = "PASS (one independent reviewer)", independent[0]
    elif verdicts == ["PASS", "PASS"]:
        result, seat = "Consensus PASS", min(checks, key=lambda c: c["llm_avg"] if c["llm_avg"] is not None else 0)
    elif (sorted(verdicts) == ["PASS", "REJECT"] and not stand_in and not any(c["P0"] for c in checks)
          and all(c["class"] == "well_formed" and c["reject_kind"] in ("P1", "SCORE")
                  for c in checks if c["verdict"] == "REJECT") and merged.get("bound")):
        result, seat = "PASS after adjudication", next(c for c in checks if c["verdict"] == "PASS")
    else:
        return None, None
    coverage = [c["caller_coverage"] for c in checks]
    if "author_search" in coverage and "own" not in coverage:
        result = "PASS (one independent reviewer)"
    return result, seat


def approved_plan(journal_path, journal):
    """(plan dict or None, the plan file's path, the newest plan_approved: sha256 or None, why the plan is unreadable)."""
    path = os.path.splitext(os.path.abspath(journal_path))[0] + ".plan.md"     # $ROOT/.aas/tasks/<slug>.plan.md
    approved = [re.search(r"\bsha256=([0-9a-f]{64})\b", text) for prefix, text in journal if prefix == "plan_approved"]
    digest = approved[-1].group(1) if approved and approved[-1] else None
    try:
        text = raw(path).decode("utf-8", "replace")
    except OSError:
        return None, path, digest, f"the plan {path} is not readable"
    blocks = list(re.finditer(r"^```json[ \t]*\r?\n(.*?)^```[ \t]*$", text, re.M | re.S))
    try:
        plan = json.loads(blocks[0].group(1)) if len(blocks) == 1 else None
    except ValueError:
        plan = None
    if not isinstance(plan, dict):
        return None, path, digest, f"the plan {path} does not hold exactly one fenced json object"
    return plan, path, digest, None


def seat_inputs(checks, tier, plan_facts):
    """Items where a seat's check was not made from the approved plan and a verified diff: `diff_verified`
    true; `plan_sha256` = the approved plan on every tier; PLAN-OMISSION and DIFF-SCOPE among `ids_asked` on every
    tier, with PLAN-TEST and PLAN-COMPLETENESS on XS; on tiers M and L every changed_signatures entry
    of the plan among `signatures_required`."""
    plan, path, digest, why = plan_facts
    items = []
    for i, check in enumerate(checks):
        who = check.get("agent") or f"seat {i + 1}"
        if check.get("diff_verified") is not True:
            items.append(f"the check of {who} did not verify its numbered diff against the repo (`diff_verified` is not "
                         "true: check_review.py check --repo)")
        if why:                                # every tier, S included
            items.append(f"the check of {who} cannot be compared with the approved plan: {why}")
        elif not digest or sha256(path) != digest:
            items.append(f"the plan {os.path.basename(path)} is not the one the newest plan_approved: line hashes")
        elif check.get("plan_sha256") != digest:
            items.append(f"the check of {who} was made against another plan than the approved one (`plan_sha256`)")
        asked = set(map(str, check.get("ids_asked") or []))
        # the prompt carries PLAN on every tier, and these two are the plan-scope check of every tier
        for need in ("PLAN-OMISSION", "DIFF-SCOPE"):
            if need not in asked:
                items.append(f"the check of {who} did not ask {need} (`ids_asked`), required on tier {tier or '?'}")
        if tier == "XS":                       # the one XS reviewer answers check_review.XS_ITEMS from the plan
            for need in XS_ASKED:
                if need not in asked:
                    items.append(f"the check of {who} did not ask {need} (`ids_asked`), required on tier XS")
        if tier in ("S", "XS"):
            continue
        signatures = plan.get("changed_signatures") if isinstance(plan, dict) else None
        required = set(map(str, check.get("signatures_required") or []))
        left = [str(x) for x in signatures if str(x) not in required] if isinstance(signatures, list) else []
        if left:
            items.append(f"the check of {who} did not require caller searches for the plan's changed_signatures: "
                         + ", ".join(left[:5]))
    return items


def run_problems(run, digest, agent, excluded):
    """Why a reviewer run does not stand behind an answer of sha256 `digest`, recomputed as verdict_binding does: its
    out.log has that sha256, its `exit` is 0, its cmdline runs `preflight.py wrap --agent <agent> -- <its CLI>`, and
    the agent may receive the source. Returns (problems, cmdline or None)."""
    try:
        out, code, cmdline = read_run(run)
    except BadInput as err:
        return [str(err)], None
    why = []
    if hashlib.sha256(out).hexdigest() != digest:
        why.append(f"the out.log of {run} is not the answer its sha256 names")
    if code != "0":
        why.append(f"its run exited {code}, not 0")
    called = verdict_call(cmdline)
    if called is None or called != agent_of(agent):
        why.append(f"its run is not `preflight.py wrap --agent {agent} -- <its CLI>`")
    refused = not_allowed(called or agent, excluded)
    if refused:
        why.append(refused)
    return why, cmdline


def seat_runs(checks, journal, excluded=None):
    """Items where a seat's run directory is not the one its `call:` line names, under a `tmp:` directory,
    or does not stand behind its answer: out.log, exit 0, its cmdline that of the check, the agent's CLI
    under `wrap`, and a `prompt_sha256` the run read."""
    items = []
    for i, check in enumerate(checks):
        who, run = check.get("agent") or f"seat {i + 1}", str(check.get("run_dir") or "")
        why = call_run(journal, run, str(check.get("answer_file") or ""), str(check.get("agent") or "")) if run else \
            "its check names no `run_dir`"
        if why:
            items.append(f"the review of {who} is not bound to its call: {why}")
        if not run:
            continue
        problems, cmdline = run_problems(run, check.get("answer_sha256"), str(check.get("agent") or ""), excluded or {})
        if cmdline is not None and cmdline != check.get("run_cmdline"):
            problems.append("its run's cmdline is not the `run_cmdline` its check recorded")
        if cmdline is not None:
            unbound = prompt_bound(run, check.get("prompt_sha256"), "check_review.py check")
            if unbound:
                problems.append(unbound)
        # the image-only answer (reviewers.md, route 2): its own run, re-verified the same way
        images, images_run = check.get("images_answer_file"), str(check.get("images_run_dir") or "")
        if images and not images_run:
            problems.append(f"its image-only answer {images} names no `images_run_dir`")
        elif images:
            more, images_cmd = run_problems(images_run, check.get("images_answer_sha256"), str(check.get("agent") or ""),
                                            excluded or {})
            bound = call_run(journal, images_run, str(images), str(check.get("agent") or ""))
            more += [bound] if bound else []
            if images_cmd is not None and not prompts_recorded(images_run):
                more.append(f"its run {images_run} records no prompt")
            problems += [f"image-only answer {images}: {why}" for why in more]
        items += [f"the review of {who} does not count: {why}" for why in problems]
    return items


HIGH_EFFORT_AREAS = ("SEC", "DATA", "AUTH")


def effort_needed(tier, receipt, plan):
    """The reviewer and challenger effort the task needs (reviewers.md): `high` on tier M or L, any other tier
    unread, or when the receipt's `risk areas:` or the plan's active `risk_areas` hold SEC, DATA or AUTH; else
    (tier XS or S) `medium` at least."""
    line = re.search(r"^risk areas:\s*(.*)$", receipt, re.M)
    areas = set(re.findall(r"\b[A-Z]+\b", line.group(1))) if line else set()
    entries = plan.get("risk_areas") if isinstance(plan, dict) else None
    areas |= {str(e.get("area") or "").upper() for e in entries if isinstance(e, dict)
              and not str(e.get("how") or "").strip().upper().startswith("N/A")} if isinstance(entries, list) else set()
    return "medium" if tier in ("XS", "S") and not areas & set(HIGH_EFFORT_AREAS) else "high"


def effort_problem(cmdline, agent, need):
    """Why the run's command line is not at the effort `need` (effort_needed), or None: the agent's effort flag
    (preflight.EFFORT_FLAG; an agent with none keeps its default) given once, a level of preflight.EFFORTS, and `high`
    when `high` is needed. Never low."""
    try:
        import preflight                    # noqa: E402
        flags, levels = dict(preflight.EFFORT_FLAG).get(agent_of(agent)), tuple(preflight.EFFORTS)
        flags = (flags,) if isinstance(flags, str) else tuple(flags or ())
    except Exception as err:                # noqa: BLE001  (fail closed)
        return f"its effort cannot be checked (preflight.EFFORT_FLAG, EFFORTS: {type(err).__name__})"
    if not flags:
        return None
    flag, args = flags[0], [str(a) for a in cmdline or []]
    given = [args[i + 1] if a in flags and i + 1 < len(args) else a.partition("=")[2] for i, a in enumerate(args)
             if a in flags or a.partition("=")[0] in flags and "=" in a]
    if len(given) != 1 or given[0] not in levels or given[0] == "low":
        return (f"its run gives `{flag}` " + (f"as {', '.join(given)}" if given else "not at all")
                + f": one of {', '.join(l for l in levels if l != 'low')} is needed")
    if need == "high" and given[0] != "high":
        return f"its run is at `{flag} {given[0]}`; this task needs `high` (tier M or L, or SEC, DATA or AUTH)"
    return None


def seat_standins(checks, author_providers):
    """The agents of the seats whose provider, derived from the recorded run command line, is an author's: stand-ins,
    whatever their check file says."""
    found = []
    for check in checks:
        agent = verdict_call(check.get("run_cmdline") or []) if isinstance(check.get("run_cmdline"), list) else None
        if agent and PROVIDER_OF[agent] in author_providers:
            found.append(agent)
    return found


BOUND_FILE = re.compile(r"^(adjudication|rebuttal)-w\d+-r\d+-([a-z]+)(?:-retry)?\.out$")


def bound_runs(merged, journal, excluded):
    """Items where an adjudication or rebuttal answer of `bound` is not the out.log of the run its newest `call:` line
    names (exit 0, that agent's CLI under `wrap`, under a `tmp:` directory, with a recorded prompt)."""
    items, prompts = [], merged.get("bound_prompts") if isinstance(merged.get("bound_prompts"), dict) else {}
    for name, digest in sorted((merged.get("bound") or {}).items()):
        found = BOUND_FILE.match(str(name))
        if not found:
            items.append(f"the bound answer {name} is not named adjudication|rebuttal-w<wave>-r<round>-<agent>.out")
            continue
        agent = found.group(2)
        calls = [text for prefix, text in journal if prefix == "call" and names(name, text)]
        run = re.search(r"(?:^|\s)run=(\S+)", calls[-1]) if calls else None
        if not run:
            items.append(f"the bound answer {name} does not count: no `call:` line names it with `run=<run dir>`")
            continue
        problems, cmdline = run_problems(run.group(1), digest, agent, excluded)
        bound = call_run(journal, run.group(1), name, agent)
        problems += [bound] if bound else []
        if cmdline is not None:
            unbound = (prompt_bound(run.group(1), prompts.get(name), "check_review.py merge") if name in prompts else
                       None if prompts_recorded(run.group(1)) else f"its run {run.group(1)} records no prompt")
            problems += [unbound] if unbound else []
        items += [f"the bound answer {name} does not count: {why}" for why in problems]
    return items


def adjudication_holds(checks, merged, ev, receipt):
    """Items where a `PASS after adjudication` does not hold on re-check: every blocking finding of the
    rejecting seat is rebuttable (review.md section 10, check_review.rebuttable: never a P0, SPEC-DRIFT, ORACLE-RED,
    BEHAVIOUR-CHANGE, PROD-UNDECLARED, SCOPE-HARD or a hard-tier or human-only file) and has a REBUT with evidence in
    the passing seat's bound adjudication answer and a WITHDRAW in the rejecting seat's bound rebuttal answer."""
    try:
        import check_review                       # one rule for what can be rebutted, as merge applies it
    except Exception as err:                      # noqa: BLE001  (fail closed: no re-check, no PASS)
        return [f"PASS after adjudication cannot be re-checked: check_review.py does not load ({type(err).__name__})"]
    rejecting = [c for c in checks if c.get("verdict") == "REJECT"]
    passing = [c for c in checks if c.get("verdict") == "PASS"]
    if len(rejecting) != 1 or len(passing) != 1:
        return ["PASS after adjudication needs one rejecting and one passing seat"]
    rejecting, passing = rejecting[0], passing[0]
    try:
        locked = check_review.locked_paths(receipt)
    except check_review.BadInput as err:
        return [f"PASS after adjudication cannot be re-checked: {err}"]
    blocking = [f for f in rejecting.get("findings_verified") or [] if isinstance(f, dict) and f.get("severity") != "P2"]
    if not blocking:
        return [f"PASS after adjudication: the check of {rejecting.get('agent')} lists no blocking finding "
                "(`findings_verified`) to re-check"]
    answers = {}
    for role, seat in (("adjudication", passing), ("rebuttal", rejecting)):
        files = [n for n in (merged.get("bound") or {}) if (BOUND_FILE.match(str(n)) or [None] * 3)[1] == role
                 and agent_of(BOUND_FILE.match(n).group(2)) == agent_of(seat.get("agent"))]
        if len(files) != 1:
            answers[role] = {}
            continue
        try:
            answers[role] = check_review.json_any(raw(os.path.join(ev, files[0])).decode("utf-8", "replace")) or {}
        except OSError:
            answers[role] = {}
    rebuts = {str(e.get("issue_id")): e for e in answers["adjudication"].get("adjudication") or [] if isinstance(e, dict)}
    withdrawn = {str(e.get("issue_id")) for e in answers["rebuttal"].get("rebuttal_response") or []
                 if isinstance(e, dict) and str(e.get("decision", "")).upper() == "WITHDRAW"}
    items = []
    for finding in blocking:
        name, category = str(finding.get("id")), str(finding.get("category") or finding.get("id"))
        try:
            ok = check_review.rebuttable(dict(finding, id=name, severity=finding.get("severity")), passing, locked)
        except (KeyError, TypeError):
            ok = False
        rebut = rebuts.get(name, {})
        evidence = str(rebut.get("evidence", "")).strip()
        if not ok:
            items.append(f"PASS after adjudication: finding {name} ({category}) of {rejecting.get('agent')} cannot be "
                         "rebutted (review.md section 10)")
        elif (str(rebut.get("decision", "")).upper() != "REBUT" or not evidence
              or ("UI-VISUAL" in (name, category) and not evidence.lower().startswith("image:"))):
            items.append(f"PASS after adjudication: finding {name} of {rejecting.get('agent')} has no REBUT with "
                         f"evidence in the bound adjudication answer of {passing.get('agent')}")
        elif name not in withdrawn:
            items.append(f"PASS after adjudication: finding {name} of {rejecting.get('agent')} has no WITHDRAW in its "
                         "bound rebuttal answer")
    return items


RECHECK = "re-check: "      # the items of the in-process re-run of check_review.py; one prefix for all
# Keys of check_review's output that hold paths: a replay with the pinned files names other paths; the files'
# contents are compared through the sha256 keys (plan_sha256, diff_sha256, prompt_sha256, callers_sha256, …).
PATH_KEYS = {"argv", "inputs_sha256", "callers_file", "proof_dir"}


def review_tools():
    """(check_review, build_prompt) imported beside this script, without writing bytecode into the skill."""
    sys.dont_write_bytecode = True
    import check_review                     # noqa: E402  (the checker itself: one rule, never a copy of it)
    import build_prompt                     # noqa: E402  (the one REQUEST and SPEC builder)
    return check_review, build_prompt


def recorded_prompt(run_dir, digest):
    """The path of the prompt file the run recorded with sha256 `digest` (`<run dir>/prompt` or `/stdin`), when that
    file still exists with those bytes; else (None, why)."""
    lines = []
    for name in ("prompt", "stdin"):
        try:
            lines += read(os.path.join(run_dir, name), "prompt record").splitlines()
        except BadInput:
            pass
    paths = [line.split(None, 1)[1].strip() for line in lines
             if len(line.split(None, 1)) == 2 and line.split()[0] == digest]
    if not re.fullmatch(r"[0-9a-f]{64}", str(digest or "")) or not paths:
        return None, f"its run {run_dir} records no prompt of sha256 {str(digest or 'none')[:12]}"
    for path in paths:
        if os.path.isfile(path) and sha256(path) == digest:
            return path, None
    return None, f"the prompt file its run recorded ({paths[0]}) no longer exists with that sha256: it cannot be re-checked"


def call_json(tool, argv):
    """(exit code, parsed stdout or {}, stderr text) of check_review.main(argv), run in this process."""
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.main(argv)
    except (Exception, SystemExit) as exc:  # noqa: BLE001  (a crash or SystemExit is a failed re-check, never a pass)
        return 2, {}, f"{type(exc).__name__}: {exc}"
    try:
        parsed = json.loads(out.getvalue())
    except ValueError:
        parsed = {}
    return code, parsed if isinstance(parsed, dict) else {}, err.getvalue().strip()


def differing(fresh, saved):
    """The keys on which a re-run output and the saved one differ (every key of either)."""
    return sorted(k for k in set(fresh) | set(saved) if fresh.get(k) != saved.get(k))


class Recheck:
    """Re-runs `check_review.py check` for every seat and `merge` for the merged result, in process, from the files
    the task pins: the answer in $EV, the run directory, the gate receipt, the approved plan, REQUEST, SPEC
    and DECISIONS built by build_prompt from the journal prefix that ends at the seat's `call:` line (what that
    reviewer was sent), and the prompt file the run recorded. `checkout` is --repo, else the checkout that holds the
    journal's .aas/."""

    def __init__(self, args, journal, plan_facts, tier, checkout=None):
        self.args, self.journal, self.tier = args, journal, tier
        self.checkout = checkout
        self.plan_path, self.plan_digest = plan_facts[1], plan_facts[2]
        self.items, self.tmp = [], tempfile.mkdtemp(prefix="done-check-recheck-")
        self.diff = None
        self.text = read_journal(args.journal)
        self.lines = journal_lines(self.text)           # LF only, as _journal counts the entries' indices
        try:
            self.cr, self.bp = review_tools()
        except Exception as err:            # noqa: BLE001  (fail closed: no re-check, no seat counts)
            self.cr, self.bp = None, None
            self.why = f"check_review.py or build_prompt.py does not load ({type(err).__name__}: {err})"
            return
        self.why = None
        for name, build in (("REQUEST", self.bp.request_block), ("SPEC", self.bp.spec_block)):
            try:
                build(self.text)
            except ValueError as err:
                self.items.append(f"{RECHECK}the {name} block cannot be built from the journal: {err}")
        receipt = read(args.receipt, "receipt")
        base, head, _ = self.cr.receipt_range(receipt)
        if not checkout:
            self.why = ("done_check.py ran without --repo, and the journal is not under <checkout>/.aas/tasks/: the "
                        "numbered diff cannot be rebuilt")
        elif not base:
            self.why = "the receipt has no `base: <sha> head: <sha>` line"
        else:
            done = subprocess.run(["git", "-C", checkout, "diff", base, head], capture_output=True)
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "numbered_diff.py")
            numbered = subprocess.run([sys.executable, "-B", script], input=done.stdout, capture_output=True) \
                if done.returncode == 0 else None
            if numbered is None or numbered.returncode != 0:
                self.why = f"`git diff {base[:12]} {head[:12]} | numbered_diff.py` fails in the checkout {checkout}"
            else:
                self.diff = self.write("diff.txt", numbered.stdout)
        self.base, self.head = base, head

    def call_at(self, answer):
        """The index, in the journal's physical lines, of the newest `call:` entry naming the answer file, or None
        (the entries of `_journal.journal_entries`, never a line read on its own)."""
        found = None
        for i, prefix, text in _journal.journal_entries(self.text, with_index=True):
            if prefix == "call" and answer and names(answer, text):
                found = i
        return found

    def blocks_before(self, at):
        """({REQUEST, SPEC[, DECISIONS]}: body or None, [items]) built from the journal lines before index `at`: the
        blocks the reviewer called on that line was sent. DECISIONS only when build_prompt has decisions_block."""
        prefix, out, items = "".join(self.lines[:at]), {}, []
        builders = [("REQUEST", self.bp.request_block), ("SPEC", self.bp.spec_block)]
        if hasattr(self.bp, "decisions_block"):
            builders.append(("DECISIONS", self.bp.decisions_block))
        for name, build in builders:
            try:
                out[name] = build(prefix)
            except ValueError as err:
                out[name] = None
                items.append(f"the {name} block cannot be built from the journal before its `call:` line: {err}")
        return out, items

    def request_refs_sent(self, check, at, who):
        """items where the seat's `request_ref_sha256` is not the REQUEST_REF blocks the spec in
        force at its `call:` line names (`request_ref=<file> sha256=<hash>`): each saved file in $EV with that
        sha256, its block body (build_prompt.prompt_block) sent once, nothing else sent; a copy with a credential
        redacted counts when its `call:` line names each redacted line (reviewers.md)."""
        entries = _journal.journal_entries(self.text, with_index=True)
        specs = [text for i, prefix, text in entries if prefix == "spec" and i < at]
        note = next((text for i, prefix, text in entries if i == at), "")
        refs = request_refs(specs[-1]) if specs else []
        got = check.get("request_ref_sha256")
        if not refs and not got:
            return []
        if not isinstance(got, list) or not all(isinstance(g, str) for g in got):
            return [f"{RECHECK}the check of {who} records no `request_ref_sha256` list, and the spec names "
                    f"request_ref= {', '.join(n for n, _ in refs)}: check it with --request-ref"]
        items, left = [], list(got)
        copies = [v for k, v in enumerate(check.get("argv") or []) if k and (check["argv"][k - 1] == "--request-ref")] \
            + [a.split("=", 1)[1] for a in check.get("argv") or [] if str(a).startswith("--request-ref=")]
        root = journal_checkout(self.args.journal) or self.checkout
        for name, digest in refs:
            path = ref_path(name, self.args.ev, root)
            if not path:
                items.append(f"{RECHECK}the spec's request_ref={name} is not saved in $EV: the REQUEST_REF the seat "
                             f"of {who} had to be sent cannot be told")
                continue
            data = raw(path)
            if digest and hashlib.sha256(data).hexdigest() != digest:
                items.append(f"{RECHECK}{os.path.basename(path)} is not the file the spec's request_ref={name} "
                             "sha256= names: it changed after station 0")
                continue
            text = data.decode("utf-8", "replace")
            try:
                body = self.bp.prompt_block("REQUEST_REF", text)[0]
            except Exception:                  # noqa: BLE001  (a credential in it: only a redacted copy was sendable)
                body = None
            want = hashlib.sha256(body.encode("utf-8")).hexdigest() if body is not None else None
            if want in left:
                left.remove(want)
                continue
            copy = next((c for c in copies if os.path.isfile(c) and redacted_copy(
                text, raw(c).decode("utf-8", "replace"), note)), None)
            sent = None
            if copy:
                try:
                    sent = hashlib.sha256(self.bp.prompt_block("REQUEST_REF", raw(copy).decode(
                        "utf-8", "replace"))[0].encode("utf-8")).hexdigest()
                except Exception:              # noqa: BLE001
                    sent = None
            if sent in left:
                left.remove(sent)
                continue
            items.append(f"{RECHECK}the check of {who} was not sent the REQUEST_REF of the spec's request_ref={name} "
                         "(`request_ref_sha256` holds no sha256 of its block body): build and check again with "
                         f"--block REQUEST_REF=… and --request-ref {os.path.basename(path)}")
        if left:
            items.append(f"{RECHECK}the check of {who} was sent {len(left)} REQUEST_REF block(s) the spec's "
                         "request_ref= fields do not name")
        return items

    def previous(self, check, who):
        """Items where a seat's prior severities do not come from the earlier rounds: each `--previous` of its argv is
        a file of $EV (not review-merged.json) unchanged since the check (its `previous` sha256), and its
        `prior_severity` is what `check_review.prior_list` reads from them now; `--prior N` (N > 0) needs them."""
        argv = [str(a) for a in check.get("argv") or []]

        def values(flag):
            return [argv[k + 1] for k, a in enumerate(argv[:-1]) if a == flag] + \
                [a.split("=", 1)[1] for a in argv if a.startswith(flag + "=")]
        prior, files = (values("--prior") or ["0"])[-1], values("--previous")
        raised, lead = check.get("prior_severity") or {}, f"{RECHECK}the check of {who}"
        if prior == "0" and not files and not raised:
            return []
        if not files:
            return [f"{lead} has --prior {prior} or a `prior_severity` but no --previous <earlier result in $EV>: its "
                    "prior severities are not derived"]
        sent = {str(p.get("file")): p.get("sha256") for p in check.get("previous") or [] if isinstance(p, dict)}
        paths, items = [], []
        for path in files:
            name = os.path.basename(path)
            where = os.path.join(self.args.ev, name)
            if os.path.realpath(path) != os.path.realpath(where) or name == "review-merged.json" \
                    or not os.path.isfile(where):
                items.append(f"{lead}: --previous {name}: it is not an earlier result in $EV")
            elif sent.get(name) != sha256(where):
                items.append(f"{lead}: --previous {name}: not the file its `previous` sha256 names")
            paths.append(where)
        if items:
            return items
        try:
            found = {fid: severity for fid, severity, _ in self.cr.prior_list(paths)}
        except Exception as err:            # noqa: BLE001  (fail closed: what cannot be read derives nothing)
            return [f"{lead}: --previous {', '.join(files)}: {str(err)[:200] or type(err).__name__}"]
        if found != raised or prior not in ("0", str(len(found))):
            items.append(f"{lead}: its `prior_severity` {json.dumps(raised)[:200]} is not what --previous holds "
                         f"({json.dumps(found)[:200]})")
        return items

    def changed_after(self, checks):
        """Items for every line that changes the request written after the earliest seat's `call:` line: a `spec:`
        or `request:` line, or a line build_prompt.request_changing() accepts. An approval (`— approved by`), a resume
        (`unblocked: quota|infra|t3 — resumed by …`) and `steer: land=…` change nothing. Fails closed: without
        request_changing, a later `steer:` or `unblocked:` line is an item."""
        if self.bp is None:
            return []
        calls = [self.call_at(os.path.basename(str(c.get("answer_file") or ""))) for c in checks]
        calls = [at for at in calls if at is not None]
        if not calls:
            return []
        judge = getattr(self.bp, "request_changing", None)
        items = []
        for prefix, text in self.bp.journal_entries("".join(self.lines[min(calls):])):
            short = " ".join((f"{prefix}: {text}" if prefix else str(text)).split())[:160]
            if prefix in ("spec", "request", "narrowed"):     # checked here, as build_prompt says
                changed = True
            elif not callable(judge):
                changed = None if prefix in ("steer", "unblocked") else False
            else:
                try:
                    changed = bool(judge((prefix, text)))       # the entry, so a line over several lines is read whole
                except Exception:              # noqa: BLE001  (fail closed: a line it cannot judge changes the request)
                    changed = True
            if changed is None:
                items.append(f"the request may have changed after review ({short}): build_prompt.py has no "
                             "request_changing() to tell an approval or resume from a request: re-run station 5")
            elif changed:
                items.append(f"the request changed after review ({short}): re-run station 5"
                             + (" (an approval is written `unblocked: N<k> — approved by <human>`)"
                                if prefix == "unblocked" else ""))
        return items

    def write(self, name, data):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as handle:
            handle.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def done(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def replay(self, saved, pinned, what):
        """The recorded call `saved["argv"]` with each flag of `pinned` ({flag: path}; one value, or a list for a
        repeated flag) given the pinned file instead, every other file argument still the file it was (its sha256 in
        `inputs_sha256`), every other argument as given. Returns (argv, None) or (None, why)."""
        argv, hashes = saved.get("argv"), saved.get("inputs_sha256")
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv) \
                or not isinstance(hashes, dict):
            return None, f"{what} records no `argv` and `inputs_sha256`: check it again with this check_review.py"
        out, used, i = [argv[0]], {}, 1
        while i < len(argv):
            arg = argv[i]
            flag, eq, value = arg.partition("=") if arg.startswith("--") else (arg, "", None)
            if not eq:
                value = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith("--") else None
                i += 1 if value is None else 2
            else:
                i += 1
            if flag in pinned:
                given = pinned[flag]
                k = used.get(flag, 0)
                used[flag] = k + 1
                given = given[k] if isinstance(given, list) and k < len(given) else given
                if isinstance(given, list) or given is None:
                    return None, f"{what}: its argv gives {flag} more often than the task pins it"
                out += [flag, given]
                continue
            if value is not None and value in hashes:
                if not os.path.isfile(value) or sha256(value) != hashes[value]:
                    return None, f"{what}: the file {value} its call was given ({flag}) is gone or changed"
            out += [flag] if value is None else [flag, value]
        lacking = [f for f in pinned if f not in used and f not in ("--ev", "--repo")]
        if lacking:
            return None, f"{what}: its argv lacks {', '.join(sorted(lacking))}"
        return out, None

    def seat(self, check):
        """Items where `check` (a seat's check file) is not what check_review.py check prints for its recorded call,
        replayed with the inputs the task pins."""
        who = check.get("agent") or "a seat"
        if self.cr is None or self.why:
            return [f"{RECHECK}the check of {who} cannot be re-run: {self.why}"]
        items, pinned = [], {}
        # the blocks the seat was sent are built from the journal prefix that ends at its `call:` line, so an
        # approval, a resume or `steer: land=` written after it never changes them; a line that changes the request
        # after it is an item of its own (changed_after)
        answer = os.path.basename(str(check.get("answer_file") or ""))
        at = self.call_at(answer)
        if at is None:
            return [f"{RECHECK}the check of {who} cannot be re-run: no `call:` line names {answer or 'its answer'}, so "
                    "the REQUEST it was sent cannot be rebuilt"]
        blocks, why = self.blocks_before(at)
        items += [f"{RECHECK}the check of {who}: {w}" for w in why]
        # REQUEST, SPEC and DECISIONS sent are the journal's (the sha256 of the UTF-8 block body)
        for name, key in (("REQUEST", "request_sha256"), ("SPEC", "spec_sha256"), ("DECISIONS", "decisions_sha256")):
            if name == "DECISIONS" and key not in check:
                continue                    # a check_review.py that does not bind DECISIONS yet: its re-run says so
            if name not in blocks:
                items.append(f"{RECHECK}the check of {who} binds DECISIONS, but build_prompt.py has no "
                             "decisions_block() to rebuild it from the journal")
                continue
            body = blocks.get(name)
            if body is None:
                return items + [f"{RECHECK}the check of {who} cannot be re-run without the journal's {name} block"]
            if check.get(key) is None and name == "DECISIONS":
                items.append(f"{RECHECK}the check of {who} was sent no DECISIONS block (`decisions_sha256` is null): "
                             "every review prompt carries it, `none` while the journal has no `decision:` line")
            elif check.get(key) != hashlib.sha256(body.encode("utf-8")).hexdigest():
                items.append(f"{RECHECK}the check of {who} was sent another {name} than the journal gives (`{key}` "
                             f"is not the sha256 of build_prompt.py {name.lower()}-block of the journal before its "
                             "`call:` line)")
            if name != "DECISIONS":
                pinned[f"--{name.lower()}"] = self.write(f"{name.lower()}.txt", body + "\n")
        items += self.request_refs_sent(check, at, who)
        items += self.previous(check, who)
        if "--journal" in (check.get("argv") or []):
            # check_review.py check --journal reads the journal before the seat's `call:` line; the replay gets
            # the journal up to that line, so lines written after it (approvals, resumes, the handover) change nothing
            pinned["--journal"] = self.write("journal-prefix.md", "".join(self.lines[:at + 1]))
        run = str(check.get("run_dir") or "")
        prompt, why = recorded_prompt(run, check.get("prompt_sha256")) if run else (None, "its check names no run_dir")
        if why:
            return items + [f"{RECHECK}the check of {who} cannot be re-run: {why}"]
        pinned.update({"--answer": os.path.join(self.args.ev, os.path.basename(str(check.get("answer_file") or ""))),
                       "--run-dir": run, "--diff": self.diff, "--receipt": self.args.receipt, "--prompt": prompt,
                       "--repo": self.checkout, "--ev": self.args.ev})
        if check.get("plan_sha256") is not None:
            if check.get("plan_sha256") != self.plan_digest:
                return items + [f"{RECHECK}the check of {who} was not made against the approved plan"]
            pinned["--plan"] = self.plan_path
        if check.get("images_answer_file"):
            # the image-only answer is bound to its own prompt, recorded by its own run
            images_run = str(check.get("images_run_dir") or "")
            images_prompt, why = recorded_prompt(images_run, check.get("images_prompt_sha256")) if images_run else \
                (None, "its check names no images_run_dir")
            if why:
                return items + [f"{RECHECK}the image-only answer of {who} is not bound to its prompt: {why}"]
            pinned.update({"--images-answer": os.path.join(self.args.ev, os.path.basename(
                str(check["images_answer_file"]))), "--images-run-dir": images_run, "--images-prompt": images_prompt})
        argv, why = self.replay(check, pinned, f"the check of {who}")
        if why:
            return items + [f"{RECHECK}{why}"]
        if "--ev" not in argv:              # pinned flags the call may have left out: the re-run adds them
            argv += ["--ev", self.args.ev]
        if "--repo" not in argv:
            argv += ["--repo", self.checkout]
        code, fresh, err = call_json(self.cr, argv)
        if code == 2 or not fresh:
            return items + [f"{RECHECK}check_review.py check refuses the inputs of {who}'s seat: "
                            f"{(err or 'no output').splitlines()[-1][:300]}"]
        keys = differing({k: v for k, v in fresh.items() if k not in PATH_KEYS},
                         {k: v for k, v in check.items() if k not in PATH_KEYS})
        if keys:
            items.append(f"{RECHECK}the check file of {who} is not what check_review.py check prints for its answer, "
                         f"run, prompt, receipt, plan and the journal's REQUEST and SPEC (differs in: {', '.join(keys)})")
        return items

    def merge(self, merged, journal):
        """Items where review-merged.json is not what check_review.py merge prints for its recorded call, replayed on
        the seats' check files in $EV and the bound adjudication and rebuttal answers (their runs from their `call:`
        lines, their prompts recorded)."""
        if self.cr is None or self.why:
            return [f"{RECHECK}review-merged.json cannot be re-run: {self.why}"]
        files = [str(seat.get("check_file") or "") for seat in merged.get("reviewers") or []]
        if not files or len(files) > 2 or any(not f or "/" in f for f in files):
            return [f"{RECHECK}review-merged.json names no one or two seat check files"]
        journal_at = self.args.journal
        if merged.get("journal_sha256"):      # merge read the journal as it stood then; it only grew since
            prefix = journal_prefix(self.args.journal, str(merged["journal_sha256"]))
            if prefix is None:
                return [f"{RECHECK}review-merged.json's `journal_sha256` is no prefix of the journal: the journal "
                        "merge read was not this one, or it was edited, not only grown"]
            journal_at = self.write("journal-at-merge.md", prefix)
            # merge reads preflight.json beside its journal (<journal>.evidence/, the author's record): the copy
            # gets the task's own
            pre = os.path.join(self.args.ev, "preflight.json")
            if os.path.isfile(pre):
                os.makedirs(os.path.join(self.tmp, "journal-at-merge.evidence"), exist_ok=True)
                shutil.copyfile(pre, os.path.join(self.tmp, "journal-at-merge.evidence", "preflight.json"))
        pinned = {"--a": os.path.join(self.args.ev, files[0]), "--head": self.args.head,
                  "--diff": self.args.fingerprint, "--receipt": self.args.receipt, "--journal": journal_at}
        if len(files) == 2:
            pinned["--b"] = os.path.join(self.args.ev, files[1])
        prompts = merged.get("bound_prompts") if isinstance(merged.get("bound_prompts"), dict) else {}
        for name in sorted(merged.get("bound") or {}):
            found = BOUND_FILE.match(str(name))
            calls = [text for prefix, text in journal if prefix == "call" and names(str(name), text)]
            run = re.search(r"(?:^|\s)run=(\S+)", calls[-1]) if calls else None
            if not found or not run:
                return [f"{RECHECK}the bound answer {name} has no `call:` line with its run: merge cannot be re-run"]
            prompt, why = recorded_prompt(run.group(1), prompts.get(name))
            if why:
                return [f"{RECHECK}the bound answer {name} cannot be re-checked: {why}"]
            role = found.group(1)
            pinned.update({f"--{role}": os.path.join(self.args.ev, str(name)), f"--{role}-run-dir": run.group(1),
                           f"--{role}-prompt": prompt, "--numbered-diff": self.diff, "--repo": self.checkout})
        argv, why = self.replay(merged, pinned, "review-merged.json")
        if why:
            return [f"{RECHECK}{why}"]
        code, fresh, err = call_json(self.cr, argv)
        if code == 2 or not fresh:
            return [f"{RECHECK}check_review.py merge refuses the seats and bound answers of review-merged.json: "
                    f"{(err or 'no output').splitlines()[-1][:300]}"]
        # the journal grows after the merge (handover lines): its sha256 is not compared, the authors it gives are
        skip = PATH_KEYS | {"journal_sha256"}
        keys = differing({k: v for k, v in fresh.items() if k not in skip},
                         {k: v for k, v in merged.items() if k not in skip})
        return [f"{RECHECK}review-merged.json is not what check_review.py merge prints for its seats and bound answers "
                f"(differs in: {', '.join(keys)})"] if keys else []


def merged_unsupported(merged, ev, receipt_sha, tier, standins=()):
    """Items where review-merged.json says what the seats' check files in the evidence directory do not support.
    `standins`: the agents whose seat is the author's provider, stand-ins whatever their check file says."""
    items, checks = [], []
    seats = merged["reviewers"] or []
    if not 1 <= len(seats) <= 2:
        return ["review-merged.json names no seat, or more than two"]
    for i, seat in enumerate(seats):
        who, name = seat.get("agent") or f"seat {i + 1}", str(seat.get("check_file") or "")
        path = os.path.join(ev, name)
        if not name or os.path.basename(name) != name or not os.path.isfile(path):
            return [f"the check file of {who} is not in the evidence directory: the merged result cannot be re-derived"]
        if "check_sha256" in seat and sha256(path) != seat["check_sha256"]:
            items.append(f"the check file {name} of {who} does not match its recorded sha256")
        try:
            check = json.loads(read(path, "check file"))
        except ValueError:
            check = None
        if not isinstance(check, dict) or not CHECK_KEYS <= set(check):
            return [f"{name} is not the output of `check_review.py check`: the merged result cannot be re-derived"]
        for key in SEAT_COPY:
            if seat.get(key) != check.get(key):
                items.append(f"review-merged.json gives {who} {key} {seat.get(key)!r}; its check file {name} says "
                             f"{check.get(key)!r}")
        if check["receipt_sha256"] != receipt_sha:
            items.append(f"{name} was checked against another receipt than --receipt")
        effort = (merged.get("effort") or {}).get("ab"[i])
        if effort != check["effort"]:
            items.append(f"review-merged.json gives {who} effort {effort!r}; its check file says {check['effort']!r}")
        checks.append(check)
    if items:
        return items
    if bool(merged.get("stand_in")) != any(c["stand_in"] for c in checks):
        items.append("review-merged.json's `stand_in` differs from the check files")
    if merged.get("mechanical") != checks[0]["mechanical"]:
        items.append("review-merged.json's mechanical score differs from the check files")
    viewers = [str(c["agent"] or f"seat {i + 1}") for i, c in enumerate(checks)
               if c["ui_visual"] == "viewed" and not c["stand_in"]]
    ui = "not applicable" if all(c["ui_visual"] == "n/a" for c in checks) else (", ".join(viewers) or "none")
    if merged.get("ui_images_viewed_by") != ui:
        items.append(f"review-merged.json says UI images viewed by {merged.get('ui_images_viewed_by')!r}; the check "
                     f"files say {ui!r}")
    irreversible = {str(item.get("decision")) for c in checks for item in c["irreversible"] if isinstance(item, dict)}
    if irreversible - set(map(str, merged.get("reversible_no") or [])):
        items.append("review-merged.json leaves out a big decision a reviewer called irreversible: "
                     + ", ".join(sorted(irreversible - set(map(str, merged.get("reversible_no") or [])))))
    result = merged["result"]
    if result not in PASSING + (TIER_S, TIER_XS, ONE_INDEPENDENT):
        return items
    expected, seat = derived_pass([dict(c, stand_in=True) if agent_of(c.get("agent")) in standins else c
                                   for c in checks], merged, tier)
    standin_sat = any(c["stand_in"] or agent_of(c.get("agent")) in standins for c in checks)
    if expected != result:
        return items + [f"review-merged.json says {result}; the seats' check files support "
                        f"{expected or 'no PASS'} ({', '.join(c['verdict'] for c in checks)})"]
    if seat is not None and (merged.get("scores") != seat["scores"] or merged.get("effective") != seat["effective"]):
        items.append("the score of review-merged.json is not the score of the seat merge takes it from")
    asked = [str(item) for item in merged.get("needs_human") or []]
    wanted = [str(item) for c in checks for item in c["needs_human"]]
    if result == ONE_INDEPENDENT:
        wanted.append("review the diff — only" if len(checks) == 1 or standin_sat else "audit the callers")
    for item in wanted:
        if not any(entry.startswith(item.split(" — ")[0]) for entry in asked):
            items.append(f"review-merged.json's `needs_human` leaves out what a check file asks a human: {item}")
    return items


SPEC_DRIFT_ASK = "spec drift after the one re-plan"     # check_review.py merge's question on a second SPEC-DRIFT
AREA_LOG = {"DEP": "prod-DEP-audit*.log"}         # an area whose run logs have their own name (gate.md, DEP)
DEP_ASKED = re.compile(r"^approve dependency change:\s*\S", re.I)
LICENCE_ASKED = re.compile(r"^licence review:\s*\S", re.I)


def area_logs(ev, area):
    """The run logs of an area in $EV: prod-<AREA>-<n>.log; DEP's scanner runs are prod-DEP-audit*.log."""
    return sorted(glob.glob(os.path.join(glob.escape(ev), AREA_LOG.get(area, f"prod-{area}-[0-9]*.log"))))


def dep_problems(ev, receipt_json, active, nh):
    """Items where DEP's evidence (gate.md, DEP) does not hold: `new_deps` of receipt.json is a list; with DEP on the
    receipt, a licence log (prod-DEP-licence*.log) or prod-DEP-licence-unavailable.log, and receipt.json's `dep`
    parsed from prod-DEP-audit.log (`scanner`, `high`, `critical`, `log`) with no high or critical advisory and
    `licence` `checked` (a licence log there) or `unavailable` (with a `needs_human: licence review: …` line); with
    only prod-DEP-unavailable.log the audit is a human's, run elsewhere, and only the licence half is read here."""
    if not isinstance(receipt_json, dict):
        return []                                       # D-RECEIPT says it
    items = [] if isinstance(receipt_json.get("new_deps"), list) else \
        ["receipt.json has no `new_deps` list: the receipt was not built by this gate_receipt.py; gate again"]
    if not active:
        return items
    logs = glob.glob(os.path.join(glob.escape(ev), "prod-DEP-licence*.log"))
    checked = [p for p in logs if not p.endswith("-unavailable.log")]
    unavailable = os.path.isfile(os.path.join(ev, "prod-DEP-licence-unavailable.log"))
    if not checked and not unavailable:
        items.append("area DEP: no licence check: neither $EV/prod-DEP-licence.log (a known licence tool) nor "
                     "$EV/prod-DEP-licence-unavailable.log (why it cannot run)")
    dep = receipt_json.get("dep")
    if not isinstance(dep, dict):
        return items + ["area DEP: receipt.json has no `dep` record (scanner, high, critical, licence, log): gate again"]
    counts = [dep.get(k) for k in ("high", "critical")]
    elsewhere = os.path.isfile(os.path.join(ev, "prod-DEP-unavailable.log")) and not area_logs(ev, "DEP")
    if elsewhere:
        pass                    # no scanner here: a human runs the audit elsewhere (run_elsewhere, D-ELSEWHERE)
    elif not isinstance(dep.get("scanner"), str) or not dep["scanner"].strip() or dep.get("log") != "prod-DEP-audit.log" \
            or not os.path.isfile(os.path.join(ev, "prod-DEP-audit.log")) \
            or not all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in counts):
        items.append("area DEP: receipt.json's `dep` holds no scan parsed from $EV/prod-DEP-audit.log (scanner, "
                     "high, critical, log): run a known JSON scanner with run_logged.py and gate again")
    elif sum(counts):
        items.append(f"area DEP: the scanner found {counts[0]} high and {counts[1]} critical advisories")
    licence = dep.get("licence")
    if licence not in ("checked", "unavailable") or (licence == "checked" and not checked) \
            or (licence == "unavailable" and not unavailable and not checked):
        items.append(f"area DEP: receipt.json's `dep.licence` is {licence!r}: a licence check is `checked` (a licence "
                     "log in $EV) or `unavailable` (a human reviews the licences); gate again")
    if licence == "unavailable" and not any(LICENCE_ASKED.match(line["text"]) for line in nh):
        items.append("area DEP: the licence check is unavailable, and no `needs_human: licence review: <reason>` line "
                     "hands it to a human")
    return items


def handover_asks(receipt_json, nh):
    """The `needs_human:` lines receipt.json hands over (`needs_human.handover`: a dependency change, a licence
    review, …) that no needs_human line of the journal says."""
    asks = ((receipt_json or {}).get("needs_human") or {}).get("handover") if isinstance(receipt_json, dict) else None
    said = {" ".join(line["text"].split()) for line in nh}
    return [str(a) for a in asks or [] if isinstance(asks, list)
            and " ".join(re.sub(r"^needs_human:\s*", "", str(a)).split()) not in said]


def merge_risk(receipt):
    """Merge blockers from the receipt's `merge risk:` line, which gate_receipt.py computes from the diff."""
    line = re.search(r"^merge risk:\s*(.*)$", receipt, re.M)
    if not line:
        return ["merge risk: the receipt has no `merge risk:` line (gate_receipt.py computes it from the diff)"]
    values = {}
    for part in line.group(1).split(";"):
        found = re.match(r"\s*([A-Z]+)\s+(\S.*?)\s*$", part)
        if found:
            values.setdefault(found.group(1), found.group(2))
    out = []
    for area in MERGE_RISK_AREAS:
        value = values.get(area)
        if value is None:
            out.append(f"merge risk {area}: not on the receipt's `merge risk:` line")
        elif value != "none":
            out.append(f"merge risk {area}: {value}")
    return out


def journal_prefix(path, digest):
    """The bytes of the prefix of the journal whose sha256 is `digest` (ending at a line end, or before its last
    newline), or None: what check_review.py merge read when it recorded `journal_sha256`."""
    data, running, size = raw(path), hashlib.sha256(), 0
    if running.hexdigest() == digest:
        return b""
    for line in data.splitlines(keepends=True):
        body = line.rstrip(b"\r\n")
        if len(body) != len(line):
            before = running.copy()
            before.update(body)
            if before.hexdigest() == digest:
                return data[:size + len(body)]
        running.update(line)
        size += len(line)
        if running.hexdigest() == digest:
            return data[:size]
    return None


def journal_grew_from(path, digest):
    """True when `digest` is the sha256 of a prefix of the journal that ends at a line end: it only grew."""
    data, running = raw(path), hashlib.sha256()
    if running.hexdigest() == digest:
        return True
    for line in data.splitlines(keepends=True):
        body = line.rstrip(b"\r\n")
        if len(body) != len(line):
            before = running.copy()
            before.update(body)
            if before.hexdigest() == digest:          # the gate read the journal before its last newline
                return True
        running.update(line)
        if running.hexdigest() == digest:
            return True
    return False


def sources_changed(sources, ev, journal):
    """Items for every file of receipt.json's `sources` that is gone or no longer has its sha256."""
    if not isinstance(sources, dict) or not all(isinstance(d, str) for d in sources.values()):
        return ["receipt.json has no `sources` map of sha256 values: it was not built by gate_receipt.py"]
    items, own = [], os.path.realpath(journal)
    for name, digest in sorted(sources.items()):
        path = name if os.path.isabs(name) else os.path.join(ev, name)
        if os.path.realpath(path) == own and os.path.isfile(path):
            if not journal_grew_from(path, digest):
                items.append(f"evidence changed after the gate: {name} (the journal is not the one the gate read, "
                             "with lines added after it)")
        elif not os.path.isfile(path) or sha256(path) != digest:
            items.append(f"evidence changed after the gate: {name}")
    return items


# the events that run a workflow on the base with no human in between. `push` honours its branch
# filters; `workflow_run` its `branches`/`branches-ignore` (of the run that triggers it); `merge_group` (the merge
# queue of the base), `schedule` and `repository_dispatch` (both run on the default branch, which the base may be)
# always count.
BASE_EVENTS = ("push", "merge_group", "workflow_run", "schedule", "repository_dispatch")
# an auto-deployer that needs no CI workflow: a PaaS that builds from the repo, or a GitOps controller.
PAAS_FILES = {"vercel.json": "Vercel", "netlify.toml": "Netlify", "wrangler.toml": "Cloudflare",
              "wrangler.json": "Cloudflare", "wrangler.jsonc": "Cloudflare", "fly.toml": "Fly.io",
              "render.yaml": "Render", "app.yaml": "App Engine", "app.yml": "App Engine", "heroku.yml": "Heroku",
              "railway.json": "Railway", "railway.toml": "Railway", "amplify.yml": "AWS Amplify",
              ".platform.app.yaml": "Platform.sh", "now.json": "Vercel"}
PROCFILE_PLATFORM = ("app.json", "runtime.txt", ".buildpacks", "project.toml", "heroku.yml", "manifest.yml")


UNREAD_ON = "on: (a form not read here)"     # an `on:` whose events cannot be read is taken to run (fail closed)


def on_events(text):
    """{event: [lines of its block]} of a GitHub workflow's `on:` (an inline `on: push` or `on: [a, b]` gives each
    event an empty block; a flow mapping `on: {…}` gives every event word it names an empty block); None when the
    workflow has no `on:` key. A YAML form not read here (a scalar or flow list on the next line, a sequence
    at the key's own column, an alias, a block that names no event) gives {UNREAD_ON: [None]}: it runs, never
    "no trigger"."""
    lines = text.splitlines()
    on = next((i for i, l in enumerate(lines) if re.match(r"""^['"]?on['"]?\s*:""", l)), None)
    if on is None:
        return None
    inline = lines[on].split(":", 1)[1].split("#", 1)[0].strip()
    if inline:
        if inline.startswith(("&", "*", "!", "|", ">")) or (inline.startswith("[") and not inline.endswith("]")) \
                or (inline.startswith("{") and not inline.endswith("}")):
            return {UNREAD_ON: [None]}
        return {w: [] for w in re.findall(r"[A-Za-z_]+", inline)} or {UNREAD_ON: [None]}
    block = []
    for l in lines[on + 1:]:
        if l.strip() and not l.startswith((" ", "\t", "#", "-")):
            break
        block.append(l)
    events, current, own = {}, None, None
    for l in block:
        if not l.strip() or l.strip().startswith("#"):
            continue
        indent = len(l) - len(l.lstrip())
        key = re.match(r"""^\s*['"]?([A-Za-z_]+)['"]?\s*:(.*)$""", l) or \
            re.match(r"""^\s*-\s*['"]?([A-Za-z_]+)['"]?\s*(?:#.*)?$""", l)
        if key and (own is None or indent <= own):
            own, current = indent, key.group(1)
            events[current] = []
            rest = key.group(2).split("#", 1)[0].strip() if key.re.groups > 1 else ""
            if rest and rest not in ("{}", "null", "~"):
                events[current].append(None)          # a flow mapping, an alias: not read here (counts)
        elif current is not None and indent > own:
            events[current].append(l)
        else:
            return {UNREAD_ON: [None]}               # `  [push]`, `  push`, anything else: not read here
    return events or {UNREAD_ON: [None]}


def branch_filters(body):
    """{branches|branches-ignore|tags|tags-ignore|paths|paths-ignore: [patterns]} of an event's block; None when a
    filter is written in a form not read here (a flow list over several lines, an alias, a tag)."""
    filters, key = {}, None
    for l in body:
        found = re.match(r"""^\s+['"]?(branches|branches-ignore|tags|tags-ignore|paths|paths-ignore)['"]?\s*:\s*(.*)$""", l)
        if found:
            key = found.group(1)
            value = found.group(2).split("#", 1)[0].strip()
            if value and (value.startswith(("&", "*", "!", "|", ">", "{")) or value.startswith("[") != value.endswith("]")):
                return None
            filters[key] = [v.strip(" '\"") for v in value.strip("[]").split(",") if v.strip(" '\"")] if value else []
            continue
        item = re.match(r"""^\s+-\s*['"]?([^'"#]+?)['"]?\s*(?:#.*)?$""", l)
        if item and key:
            if item.group(1).strip().startswith(("*", "&", "!")):
                return None
            filters[key].append(item.group(1).strip())
        elif l.strip() and not l.strip().startswith("#") and not re.match(r"""^\s+['"]?[A-Za-z_-]+['"]?\s*:""", l):
            return None                               # a continuation line of a flow list, or another form
    return filters


def base_triggers(path, text, base):
    """The events by which the CI definition runs on the base with no human in between (fail closed): `push` to the
    base (branch filters read), `merge_group`, `workflow_run` (unless its `branches` filter leaves the base out),
    `schedule`, `repository_dispatch`; an `on:` that cannot be read (UNREAD_ON). A CI definition other than a
    GitHub workflow runs on push by default."""
    if not path.startswith(".github/workflows/"):
        # A composite action runs only when a workflow calls it; any other CI system runs on push by default.
        return [] if (path.startswith(".github/") or os.path.basename(path) in ("action.yml", "action.yaml")) \
            else ["push"]
    events = on_events(text)
    if events is None:
        return []                                     # a workflow with no `on:` key is no workflow GitHub runs
    found = [UNREAD_ON] if UNREAD_ON in events else []
    for event in BASE_EVENTS:
        if event not in events:
            continue
        body = events[event]
        filters = branch_filters(body) if None not in body and base is not None else None
        if filters is None:
            found.append(event)                       # a flow mapping, a filter not read, no base branch: counts
            continue

        def hit(patterns):
            return any(fnmatch.fnmatchcase(base, p.replace("**", "*")) for p in patterns)
        if event in ("push", "workflow_run") and "branches" in filters:
            runs = hit(filters["branches"])
        elif event in ("push", "workflow_run") and "branches-ignore" in filters:
            runs = not hit(filters["branches-ignore"])
        elif event == "push":
            runs = not ("tags" in filters or "tags-ignore" in filters)   # only a tags filter: no branch push runs it
        else:
            runs = True
        if runs:
            found.append(event)
    return found


def push_to_base(path, text, base):
    """True unless the CI definition provably runs on no push to the base branch, nor on another event that runs on
    the base unattended (base_triggers; fail closed)."""
    return bool(base_triggers(path, text, base))


def deploy_markers(repo, base, paths):
    """[(path, platform)] of the base's files that deploy it with no CI workflow: a PaaS file, a Procfile with
    a platform file beside it, an Argo CD or Flux manifest."""
    found, names = [], set(paths)
    for path in paths:
        name = os.path.basename(path)
        if name in PAAS_FILES:
            found.append((path, PAAS_FILES[name]))
        elif name == "Procfile":
            near = [os.path.join(os.path.dirname(path), n) for n in PROCFILE_PLATFORM]
            beside = next((n for n in near if n in names), None)
            if beside:
                found.append((path, f"Procfile with {os.path.basename(beside)}"))
            elif re.search(r"^(?:web|release)\s*:", subprocess.run(
                    ["git", "-C", repo, "show", f"{base}:{path}"], capture_output=True, text=True,
                    errors="replace").stdout, re.M):
                found.append((path, "Procfile with a web or release process (Heroku-style: cannot tell)"))
    grep = subprocess.run(["git", "-C", repo, "grep", "-l", "-I", "-E",
                           r"^[[:space:]]*apiVersion:[[:space:]]*['\"]?([a-z.]*toolkit\.fluxcd\.io/|argoproj\.io/)", base, "--",
                           "*.yaml", "*.yml"], capture_output=True, text=True, errors="replace")
    if grep.returncode not in (0, 1):
        found.append(("(git grep)", f"the manifests of the base cannot be read: {grep.stderr.strip()[:80]}"))
    for line in grep.stdout.splitlines():
        path = line.split(":", 1)[1] if line.startswith(base + ":") else line
        found.append((path, "GitOps (Argo CD or Flux)"))
    return found


REUSABLE = re.compile(r"""^\s*(?:-\s*)?uses:\s*['"]?(\S+?/\.github/workflows/[^\s'"@]+\.ya?ml)(?:@\S*)?['"]?""", re.M)


def ships_from(path, text, base, paths, git, seen=None):
    """True when the CI definition deploys, publishes or releases (DEPLOY_WORDS), or calls a reusable workflow of the
    base that does (`uses: ./.github/workflows/<file>`, followed); a string (`cannot tell …`) when it calls one
    that cannot be read here (another repository's); False otherwise."""
    if DEPLOY_WORDS.search(text):
        return True
    seen = (seen or set()) | {path}
    for target in REUSABLE.findall(text):
        local = target[2:] if target.startswith("./") else None
        if local is None or local not in paths:
            return f"calls the reusable workflow {target[:80]}, which cannot be read here: cannot tell"
        if local not in seen:
            called = ships_from(local, git("show", f"{base}:{local}").stdout, base, paths, git, seen)
            if called:
                return called
    return False


def deploy_unconfirmed(spec, receipt, repo, config=None, config_why="not compared with the preflight record"):
    """None when `continuous_deploy=no (<file>|none)` holds against the base, otherwise why not."""
    cited = re.search(r"\bcontinuous_deploy=no\s*\(\s*([^()\s]+)\s*\)", spec)
    if not cited:
        return "the spec line says `continuous_deploy=no` without `(<workflow file>|none)`"
    if not repo:
        return "no --repo to read the base's CI definitions"
    sha = re.search(r"^base:\s*([0-9a-f]{7,64})\b", receipt, re.M)
    if not sha:
        return "the receipt has no `base: <sha>`"
    base, branch = sha.group(1), re.search(r"\bbase=(\S+)", spec)
    git = lambda *a: subprocess.run(["git", "-C", repo] + list(a), capture_output=True, text=True, errors="replace")
    if cited.group(1) != "none" and git("cat-file", "-e", f"{base}:{cited.group(1)}").returncode != 0:
        return f"{cited.group(1)} is not in the base {base[:12]}"
    listed = git("ls-tree", "-r", "--name-only", base)
    if listed.returncode != 0:
        return f"the base {base[:12]} is not in --repo {repo}"
    paths = listed.stdout.splitlines()
    for path in paths:
        if not locked_files.matches(path, getattr(locked_files, "CI", [])):
            continue
        text = git("show", f"{base}:{path}").stdout
        ships = ships_from(path, text, base, paths, git)
        events = base_triggers(path, text, branch.group(1) if branch else None) if ships else []
        if events:
            return (f"{path} on the base runs on " + ("a push to the base" if events == ["push"] else
                                                      "`" + "`, `".join(events) + "`")
                    + (" and deploys, publishes or releases" if ships is True else f" and {ships}"))
    # a PaaS or GitOps deployer needs no workflow; only the human-written `.aas/config` line rules it out
    markers = deploy_markers(repo, base, paths)
    said_no = str((config or {}).get("continuous_deploy", "")).strip().lower() == "no"
    if markers and not (said_no and config_why is None):
        return ("continuous_deploy: cannot tell (" + "; ".join(f"{p}: {w}" for p, w in markers[:3])
                + (f"; {len(markers) - 3} more" if len(markers) > 3 else "")
                + "): a human merges, unless a human writes `continuous_deploy: no` in .aas/config"
                # the line counts only in the .aas/config preflight.py read at station 0, unchanged since
                + (f" (its `continuous_deploy: no` does not count: {config_why})" if said_no else ""))
    return None


PUSH_EVENTS = ("push", "create", "pull_request", "pull_request_target", "workflow_run")   # what a branch push starts


def push_triggers(path, text, branch):
    """The events by which a CI definition runs when the task branch `branch` is pushed and its PR opened (fail
    closed): `push` or `create` with no branch filter or one matching the branch (a tags-only filter: no),
    `pull_request` and `pull_request_target` (any filter: the PR's base is not read here), `workflow_run` unless its
    `branches` filter leaves the branch out, an `on:` not read here. Another CI system runs on push by default."""
    if not path.startswith(".github/workflows/"):
        return [] if (path.startswith(".github/") or os.path.basename(path) in ("action.yml", "action.yaml")) \
            else ["push"]
    events = on_events(text)
    if events is None:
        return []
    found = [UNREAD_ON] if UNREAD_ON in events else []
    for event in PUSH_EVENTS:
        if event not in events:
            continue
        filters = branch_filters(events[event]) if None not in events[event] else None
        if filters is None or event.startswith("pull_request"):
            found.append(event)
            continue

        def hit(patterns):
            return any(fnmatch.fnmatchcase(branch, p.replace("**", "*")) for p in patterns)
        if "branches" in filters:
            runs = hit(filters["branches"])
        elif "branches-ignore" in filters:
            runs = not hit(filters["branches-ignore"])
        else:
            runs = event != "push" or not ("tags" in filters or "tags-ignore" in filters)
        if runs:
            found.append(event)
    return found


def push_check(argv):
    """`done_check.py push-check --root ROOT --branch BRANCH`: before the first push of the task branch, the CI files
    of ROOT's HEAD (the task head) that a push of BRANCH, or its pull request, would run (push_triggers) and that
    deploy, publish or release (ships_from, the deploy-word scan of continuous_deploy). Exit 0: none; 3: one line per
    hit, `needs_human: push of <branch> deploys via <file> — <event>`, and nothing is pushed; 2: usage error."""
    parser = argparse.ArgumentParser(prog="done_check.py push-check")
    parser.add_argument("--root", required=True, metavar="DIR")
    parser.add_argument("--branch", required=True, metavar="BRANCH")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 2
    git = lambda *a: subprocess.run(["git", "-C", args.root] + list(a), capture_output=True, text=True,
                                    errors="replace")
    if not args.branch.strip() or git("rev-parse", "--verify", "HEAD").returncode != 0:
        print(f"error: --root {args.root} is not a git checkout with a HEAD, or --branch is empty", file=sys.stderr)
        return 2
    listed = git("ls-tree", "-r", "--name-only", "HEAD")
    hits = [] if listed.returncode == 0 else [("(HEAD)", f"its files cannot be listed: {listed.stderr.strip()[:80]}")]
    paths = listed.stdout.splitlines()
    for path in paths:
        if not locked_files.matches(path, getattr(locked_files, "CI", [])):
            continue
        text = git("show", f"HEAD:{path}").stdout
        events = push_triggers(path, text, args.branch)
        ships = ships_from(path, text, "HEAD", paths, git) if events else False
        if ships:
            hits.append((path, ", ".join(events) + ("" if ships is True else f" ({ships})")))
    for path, event in hits:
        print(f"needs_human: push of {args.branch} deploys via {path} — {event}")
    return 3 if hits else 0


def agent_of(word):
    """The agent (a key of PROVIDER_OF) a journal or flag word names, or None."""
    word = AGENT_ALIAS.get(str(word or "").strip().lower(), str(word or "").strip().lower())
    return next((a for a in PROVIDER_OF if word == a or word.startswith(a + "-")), None)


def verdict_call(cmdline):
    """The agent of a recorded `preflight.py wrap --agent <agent> … -- <CLI> …` command line, or None."""
    import preflight                                  # its AGENTS table names each agent's CLI binary
    for i, arg in enumerate(cmdline[:-1]):
        if os.path.basename(arg) == "preflight.py" and cmdline[i + 1] == "wrap":
            rest = cmdline[i + 2:]
            if "--" not in rest:
                return None
            own, cli = rest[:rest.index("--")], rest[rest.index("--") + 1:]
            named = next((v.split("=", 1)[1] if v.startswith("--agent=") else own[k + 1] for k, v in enumerate(own)
                          if v.startswith("--agent=") or (v == "--agent" and k + 1 < len(own))), None)
            agent = agent_of(named)
            spec = preflight.AGENTS.get(agent) or {}
            return agent if cli and os.path.basename(cli[0]) == spec.get("binary") else None
    return None


def verdict_objects(text):
    """Every JSON object of an answer that carries a `verdict` key."""
    decoder, found = json.JSONDecoder(), []
    for start in [m.start() for m in re.finditer(r"\{", text)]:
        try:
            obj, _ = decoder.raw_decode(text, start)
        except ValueError:
            continue
        if isinstance(obj, dict) and "verdict" in obj:
            found.append(obj)
    return found


def authors(journal, specs, ev):
    """(providers of every author of the task, why the author cannot be told or None)."""
    words = []
    author = re.search(r"\bauthor=(\S+)", specs[-1]) if specs else None
    if author:
        words.append(author.group(1))
    words += [text.split()[1] for prefix, text in journal
              if prefix == "session" and len(text.split()) > 1 and text.split()[0] == "start"]
    try:
        recorded = json.loads(read(os.path.join(ev, "preflight.json"), "preflight.json")).get("author")
        if recorded:
            words.append(recorded)
    except (BadInput, ValueError, AttributeError):
        pass
    if not words:
        return set(), "the author is not recorded (`author=` on the spec line, or `session: start <agent>`)"
    unknown = sorted({w for w in words if agent_of(w) is None})
    if unknown:
        return set(), f"the author's provider cannot be told from {', '.join(unknown)}"
    return {PROVIDER_OF[agent_of(w)] for w in words}, None


def verdict_binding(args, journal, specs, k, data):
    """Why the verdict of round k does not count (empty: it counts), recomputed from its run and its answer."""
    result, named = data["result"], agent_of(data.get("agent"))
    why, run = [], str(data.get("run_dir") or "")
    try:
        out = raw(os.path.join(run, "out.log"))
        code = read(os.path.join(run, "exit"), "run exit").strip()
        cmdline = [re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), line)
                   for line in read(os.path.join(run, "cmdline"), "run cmdline").split("\n") if line]
    except (OSError, BadInput):
        return [f"its run directory {run or '(none)'} is gone or incomplete (out.log, exit, cmdline)"]
    digest = hashlib.sha256(out).hexdigest()
    if digest != data.get("answer_sha256"):
        why.append(f"the out.log of {run} does not have the verdict's answer_sha256")
    if code != "0":
        why.append(f"its run exited {code}, not 0")
    agent = verdict_call(cmdline)
    if agent is None or agent != named:
        why.append(f"its run is not `preflight.py wrap --agent {data.get('agent')} -- <its CLI>`")
    elif PROVIDER_OF[agent] != str(data.get("provider") or "").lower():
        why.append(f"the verdict names provider {data.get('provider')}; agent {agent} is {PROVIDER_OF[agent]}")
    refused = not_allowed(agent or named, getattr(args, "excluded", {}))
    if refused:
        why.append(refused)
    if any(re.fullmatch(r"--(?:reasoning-)?effort(?:=low)?", a) and (a.endswith("=low") or nxt == "low")
           for a, nxt in zip(cmdline, cmdline[1:] + [""])):
        why.append("its run was at low effort: a verdict is asked at medium or the agent's default")
    bound = call_run(journal, run, str(data.get("answer_file") or ""), str(data.get("agent") or ""), "merge")
    if bound:
        why.append(bound)
    files = [f"merge-r{k}-{a}{s}.out" for a in {named, "agy" if named == "antigravity" else named} if a
             for s in ("", "-retry")]
    if not any(os.path.isfile(os.path.join(args.ev, f)) and sha256(os.path.join(args.ev, f)) == digest for f in files):
        why.append(f"no answer file {' or '.join(sorted(files)) or 'merge-r<k>-<agent>.out'} in the evidence "
                   "directory with the bytes of its run")
    providers, unknown = authors(journal, specs, args.ev)
    if unknown:
        why.append(unknown)
    elif named and PROVIDER_OF[named] in providers:
        why.append(f"{named} is the author's provider ({PROVIDER_OF[named]}): the verdict must be independent")
    if result == "APPROVE_MERGE":
        if data.get("diff_verified") is not True:
            why.append("`diff_verified` is not true: check_review.py verdict ran without --repo")
        unbound = prompt_bound(run, data.get("prompt_sha256"))
        if unbound:
            why.append(unbound)
        if not same_commit(str(data.get("head") or ""), getattr(args, "pr_head", None) or ""):
            why.append(f"its head {data.get('head')} is not the PR head the receipt names ({getattr(args, 'pr_head', None)}"
                       ": its `trial merge of:` sha when present, else its `head:`)")
        objs = {json.dumps(o, sort_keys=True) for o in verdict_objects(out.decode("utf-8", errors="replace"))}
        obj = json.loads(objs.pop()) if len(objs) == 1 else None
        if obj is None:
            why.append("its answer does not hold exactly one verdict JSON object")
        elif (obj.get("verdict") != "APPROVE_MERGE" or obj.get("blockers") != [] or data["blockers"]
              or not isinstance(obj.get("checked"), list) or set(CHECKED) != set(map(str, obj["checked"]))
              or not same_commit(str(obj.get("head") or ""), args.head) or obj.get("diff") != args.fingerprint):
            why.append("its answer does not say APPROVE_MERGE with no blockers, `checked` exactly the six items, "
                       "this head and this diff")
    return why


def answer_blocks(path, fallback_head):
    """The BLOCK verdict objects of an answer (verdict BLOCK, or any blocker), each with its head: the object's own
    `head`, else fallback_head (the head of a verdict file of these bytes), else None (cannot tell)."""
    try:
        text = raw(path).decode("utf-8", errors="replace")
    except OSError:
        return []
    return [(str(o.get("head") or fallback_head or ""), o) for o in verdict_objects(text)
            if o.get("verdict") == "BLOCK" or (isinstance(o.get("blockers"), list) and o["blockers"])]


def merge_verdict(args, journal, specs):
    """(merge_verdict, merge blockers, what was read). A BLOCK on this head, whatever its diff, round or file, blocks
    the merge on this head for good (another agent cannot buy an approval; only a new head can). It is read from every
    merge-verdict-r*.json of $EV and of --verdict, from the run out.log of each, from every $EV/merge-r*-*.out, from
    the out.log of every `call: merge` line, and from every `merge_verdict: BLOCK … head=` line. An approval counts
    only from the newest round for this head and diff, with its binding recomputed."""
    canonical = {}
    for path in args.verdict:
        found = VERDICT_FILE.match(os.path.basename(path))
        if not found:
            raise BadInput(f"--verdict takes $EV/merge-verdict-r<k>.json (check_review.py verdict's output), not {path}")
        k = int(found.group(1))
        if k in canonical and os.path.realpath(canonical[k]) != os.path.realpath(path):
            raise BadInput(f"two --verdict files for round {k}")
        canonical[k] = path
    every = {os.path.realpath(p): p for p in list(args.verdict) + glob.glob(os.path.join(args.ev, "merge-verdict-r*.json"))}
    loaded, blockers, blocks = {}, [], []
    for real, path in sorted(every.items()):
        name = os.path.basename(path)
        try:
            data = json.loads(read(path, "merge verdict"))
        except (BadInput, ValueError):
            data = None
        if not isinstance(data, dict) or not VERDICT_KEYS <= set(data) or data.get("result") not in VERDICTS \
                or not isinstance(data.get("blockers"), list):
            if path in args.verdict:
                raise BadInput(f"{path} is not the output of `check_review.py verdict`")
            blockers.append(f"{name} in the evidence directory is not the output of `check_review.py verdict`")
            continue
        loaded[path] = data
        if not VERDICT_FILE.match(name) and not ASIDE_FILE.match(name):
            blockers.append(f"{name}: a verdict file is merge-verdict-r<k>.json, or merge-verdict-r<k>-malformed.json "
                            "for a MALFORMED set aside before its re-ask")
        if "-malformed" in name and data["result"] != "MALFORMED":
            blockers.append(f"{name} says {data['result']}, not MALFORMED: a renamed verdict must be a malformed one")
        if same_commit(str(data.get("head") or ""), args.head) and data["result"] == "BLOCK":
            problems = [b for b in data["blockers"] if isinstance(b, dict)] or [{"problem": "(no blocker given)"}]
            blocks += [f"BLOCK: {b.get('problem')} ({b.get('kind')} at {b.get('location')}; {name}, {data.get('agent')})"
                       for b in problems]
    # the answers themselves: a BLOCK stays a BLOCK when its verdict file says MALFORMED, or is gone
    head_of = {str(d.get("answer_sha256")): str(d.get("head") or "") for d in loaded.values()}
    answers = {os.path.realpath(os.path.join(str(d.get("run_dir") or ""), "out.log")): f"the run of {os.path.basename(p)}"
               for p, d in loaded.items() if d.get("run_dir")}
    answers.update({os.path.realpath(p): os.path.basename(p) for p in glob.glob(os.path.join(args.ev, "merge-r*-*.out"))})
    merge_calls = [text for prefix, text in journal if prefix == "call" and text.split()[:1] == ["merge"]]
    for text in merge_calls:
        run = re.search(r"(?:^|\s)run=(\S+)", text)
        if run:
            answers.setdefault(os.path.realpath(os.path.join(run.group(1), "out.log")), f"the run of `call: {text[:60]}`")
    scanned = {str(d.get("answer_sha256")) for d in loaded.values()     # a BLOCK its verdict file already gave
               if d["result"] == "BLOCK" and same_commit(str(d.get("head") or ""), args.head)}
    for real, label in sorted(answers.items(), key=lambda item: (not ANSWER_FILE.match(os.path.basename(item[0])), item)):
        try:
            digest = sha256(real)
        except OSError:
            continue
        for head, obj in ([] if digest in scanned else answer_blocks(real, head_of.get(digest))):
            if not head or same_commit(head, args.head):
                problems = [b for b in obj.get("blockers") or [] if isinstance(b, dict)] or [{"problem": "(no blocker given)"}]
                blocks += [f"BLOCK: {b.get('problem')} ({b.get('kind')} at {b.get('location')}; {label}"
                           + ("" if head else ", names no head") + ")" for b in problems]
        scanned.add(digest)
        if ANSWER_FILE.match(os.path.basename(real)) and "-discarded" not in os.path.basename(real) \
                and digest not in head_of:
            blockers.append(f"{label}: no verdict file of its bytes (`check_review.py verdict` into "
                            "$EV/merge-verdict-r<k>.json): an answer is never left unchecked")
    for text in merge_calls:
        words = text.split()
        if len(words) > 3 and re.match(r"(?:transport_failure|discarded)\b", words[3]):
            continue
        answer = next((w for w in words if ANSWER_FILE.match(os.path.basename(w))), None)
        if not answer or not os.path.isfile(os.path.join(args.ev, os.path.basename(answer))):
            blockers.append(f"`call: {text[:80]}`: its answer file {answer or 'merge-r<k>-<agent>.out'} is not in the "
                            "evidence directory")
    for prefix, text in journal:
        head = re.search(r"\bhead=(\S+)", text) if prefix == "merge_verdict" and text.startswith("BLOCK") else None
        if head and same_commit(head.group(1), args.head):
            blocks.append(f"BLOCK: {text} (journal `merge_verdict:` line)")
    blockers += list(dict.fromkeys(blocks))
    if not args.verdict:
        return ("BLOCK" if blocks else "none"), blockers + ([] if blocks else [NO_VERDICT]), None
    current = {k: p for k, p in canonical.items()
               if same_commit(str(loaded[p].get("head") or ""), args.head) and loaded[p].get("diff") == args.fingerprint}
    for path in glob.glob(os.path.join(args.ev, "merge-verdict-r*.json")):     # a newer round in $EV also counts
        found = VERDICT_FILE.match(os.path.basename(path))
        data = loaded.get(path)
        if found and data and same_commit(str(data.get("head") or ""), args.head) and data.get("diff") == args.fingerprint:
            k = int(found.group(1))
            if k not in current or os.path.realpath(current[k]) == os.path.realpath(path):
                current[k] = path
    if not current:
        k = max(canonical)
        data = loaded[canonical[k]]
        facts = {"round": k, "file": canonical[k], "agent": data.get("agent"), "result": data["result"]}
        return ("BLOCK" if blocks else "none"), blockers + ([] if blocks else [
            f"{NO_VERDICT}: round {k} is for head {data.get('head')} diff {str(data.get('diff'))[:12]}"]), facts
    k = max(current)
    data = loaded[current[k]]
    facts = {"round": k, "file": current[k], "agent": data.get("agent"), "provider": data.get("provider"),
             "result": data["result"], "blocks_this_head": len(set(blocks))}
    if blocks:
        return "BLOCK", blockers, facts
    why = verdict_binding(args, journal, specs, k, data)
    if why:
        return "none", blockers + [f"merge verdict r{k} does not count: {w}" for w in why], facts
    if data["result"] == "MALFORMED":
        reasons = "; ".join(map(str, data.get("reasons") or [])) or "malformed"
        return "MALFORMED", blockers + [f"merge verdict r{k} MALFORMED ({data.get('agent')}): {reasons} — re-ask once "
                                        "(-retry), then the next independent agent as round k+1"], facts
    return "APPROVE_MERGE", blockers, facts


OPS_ROLLOUT = ("rollout stages", "abort when")       # ROLLOUT or OBS active
OPS_DATA = ("engine", "replica lag")                # DATA active; `unknown` is merge risk `cannot tell`
OPS_SLO = ("slo", "abort when")                       # PERF, RELY or ROLLOUT active
WATCH_ABORT = re.compile(r"[—–-]\s*abort when\s+\S", re.I)  # the watch line carries the abort threshold
# A label value that says nothing: an item (and, on a DATA label, merge risk `cannot tell`)
OPS_PLACEHOLDER = re.compile(r"^(?:none|n/?a|tbd|tbc|todo|fixme|tba|-+|—|–|\?+|\.+|<[^>]*>|\[[^\]]*\]|x+)\W*$", re.I)
# A value that says the writer cannot tell: on a DATA label merge risk `cannot tell`, elsewhere an item
OPS_UNSURE = re.compile(r"^(?:unknown|not known|unsure|not sure|don'?t know|cannot tell|can'?t tell|unclear)\b", re.I)


def operations_section(body):
    """The text under the PR body's `## Operations` heading, up to the next `#`/`##` heading; None without it."""
    found = re.search(r"^##[ \t]+Operations[ \t]*$(.*?)(?=^#{1,2}[ \t]+\S|\Z)", body, re.M | re.S)
    return found.group(1) if found else None


SELFCHECK_FILE = re.compile(r"^plan-selfcheck-w(\d+)-r(\d+)\.json$")


def selfcheck_for_human(ev):
    """(the `for_human` entries of the newest $EV/plan-selfcheck-w<w>-r<r>.json, foreign_request, why it is unreadable).

    check_plan.py selfcheck lists there each `not covered: "<s>" — for the human` sentence: while any is
    listed, a human merges. No selfcheck file: ([], False, None) (the plan stations require it, not this check)."""
    found = []
    for path in glob.glob(os.path.join(glob.escape(ev), "plan-selfcheck-w*-r*.json")):
        name = SELFCHECK_FILE.match(os.path.basename(path))
        if name:
            found.append((int(name.group(1)), int(name.group(2)), path))
    if not found:
        return [], False, None
    path = max(found)[2]
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        return [], False, f"{os.path.basename(path)} is not readable JSON ({exc.__class__.__name__})"
    entries = data.get("for_human", []) if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return [], False, f"{os.path.basename(path)}: `for_human` is not a list"
    return entries, data.get("foreign_request") is True, None


def bot_name(login):
    """A login compared with `trusted_authors:`: lower case, without gh's `app/` prefix and a `[bot]` suffix."""
    name = str(login or "").strip().lower()
    name = name[4:] if name.startswith("app/") else name
    return name[:-5] if name.endswith("[bot]") else name


def gh_run(run_dir, wanted, what):
    """(the JSON printed by a run_logged.py run of `gh …`, None) or (None, why not): its `cmdline` is a gh command
    that `wanted(args)` accepts, `exit` is 0 and `out.log` is JSON."""
    if not run_dir or not os.path.isdir(run_dir):
        return None, f"no run directory of `{what}`"
    try:
        args = read(os.path.join(run_dir, "cmdline"), "cmdline").splitlines()
        code = read(os.path.join(run_dir, "exit"), "exit").strip()
        out = json.loads(read(os.path.join(run_dir, "out.log"), "out.log"))
    except (BadInput, ValueError) as exc:
        return None, f"{os.path.basename(run_dir)}: {str(exc)[:80] or exc.__class__.__name__}"
    if not args or os.path.basename(args[0]) != "gh" or not wanted(args):
        return None, f"{os.path.basename(run_dir)}/cmdline is not `{what}`"
    if code != "0":
        return None, f"{os.path.basename(run_dir)} exited {code or '(none)'}"
    return out, None


REQUEST_REF = re.compile(r"(?<![\w-])request_ref=([^\s|;,]+)[,;]?(?:\s+sha256=([0-9a-fA-F]{64})\b)?")
# the words of a request that reports a bug; `bugfix=n` beside one needs a `decision:` line on it
BUG_WORDS = re.compile(r"(?i)\b(?:fix(?:es|ed|ing)?|bug(?:s|gy)?|crash(?:es|ed|ing)?|errors?|broken|regressions?"
                       r"|does\s+not\s+work|doesn['’]t\s+work)\b"
                       r"|(?<!\w)(?:sửa\s+)?lỗi(?!\w)|(?<!\w)hỏng(?!\w)|(?<!\w)không\s+chạy(?!\w)")


def request_refs(spec):
    """[(file, sha256 or None)] of the `request_ref=<file> sha256=<hash>` fields of a `spec:` line's text."""
    return [(m.group(1), (m.group(2) or "").lower() or None) for m in REQUEST_REF.finditer(spec or "")]


def ref_path(name, ev, root):
    """The saved REQUEST_REF file a `request_ref=` names: in $EV (as named, or its base name), else under $ROOT."""
    if os.path.isabs(name):
        return name if os.path.isfile(name) else None
    for path in [os.path.join(ev, name), os.path.join(ev, os.path.basename(name))] + (
            [os.path.join(root, name)] if root else []):
        if os.path.isfile(path):
            return path
    return None


def bug_word(texts):
    """The first bug word (BUG_WORDS) of the texts, NFC-normalised, or None."""
    for text in texts:
        found = BUG_WORDS.search(unicodedata.normalize("NFC", str(text or "")))
        if found:
            return found.group(0)
    return None


def redacted_copy(original, copy, note):
    """True when `copy` is `original` with only some lines replaced by text holding `[REDACTED]`, each such line
    named on the call's line (`note`) as `redacted a credential in block REQUEST_REF… line <n>` (reviewers.md,
    "any other block"): the copy a seat was sent instead of a REQUEST_REF that held a credential."""
    a, b = original.rstrip("\n").split("\n"), copy.rstrip("\n").split("\n")
    if len(a) != len(b) or a == b:
        return False
    return all(x == y or ("[REDACTED]" in y and re.search(
        rf"redacted a credential in block REQUEST_REF\S* line {k}\b", note or "")) for k, (x, y) in enumerate(zip(a, b), 1))


def stamp_of(line):
    """The epoch seconds of a journal line's leading UTC time stamp (`2026-12-05T10:00Z`, `…T10:00:00+00:00`, a
    stamp with no zone is UTC), or None."""
    found = re.match(r"^(\d{4}-\d{2}-\d{2}T\S*)\s", str(line))
    if not found:
        return None
    text = found.group(1)
    text = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        when = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=datetime.timezone.utc)).timestamp()


def run_started(run_dir):
    """The `started` epoch run_logged.py start wrote in a run directory, or None."""
    try:
        return float(read(os.path.join(run_dir, "started"), "started").strip())
    except (BadInput, ValueError):
        return None


def first_run_after(since, places, register, skip):
    """(started, run directory) of the earliest run_logged.py run started after `since` (the install, the
    gate, the oracle, any command of this task), or None. Read from every run directory (a `started` and a
    `cmdline` file) at most two levels under each of `places` and from each directory of the register file; a run
    of `gh` (it runs no code of the PR), an agent's call through `preflight.py wrap` (sandboxed) and the run
    directories named in `skip` are not counted."""
    dirs = set()
    for place in places:
        if not place or not os.path.isdir(place):
            continue
        for d, subdirs, _ in os.walk(place):
            depth = os.path.relpath(d, place).count(os.sep) + (0 if d == place else 1)
            if depth >= 2:
                subdirs[:] = []
            dirs.add(os.path.abspath(d))
    if register and os.path.isfile(register):
        for line in read(register, "run register").splitlines():
            parts = line.split()
            if len(parts) >= 2:
                dirs.add(os.path.abspath(parts[1]))
    found = []
    for d in dirs:
        if os.path.basename(d) in skip or not os.path.isfile(os.path.join(d, "cmdline")):
            continue
        started = run_started(d)
        if started is None or (since is not None and started <= since):
            continue
        args = read(os.path.join(d, "cmdline"), "cmdline").splitlines()
        if not args or os.path.basename(args[0]) == "gh" or any(
                os.path.basename(a) == "preflight.py" and args[k + 1:k + 2] == ["wrap"] for k, a in enumerate(args)):
            continue
        found.append((started, d))
    return min(found) if found else None


def adopted_pr(journal_path, journal, ev, config, root, gate_dir=None):
    """Items for an adopted PR (task `pr-<n>`, handover.md "Landing open PRs"): its code runs here only when its
    author is the gh user or a bot listed in `.aas/config` `trusted_authors:` (honoured only in the .aas/config
    preflight.py read), or when a human approved it with BOTH lines: the
    `needs_human: run code of PR #<n> by <author> …` line closed in the approval form, and the line `unblocked: run
    code of PR #<n> by <author> — approved by <human>`. Both come before the first `gate:` or `red_seen:` line and
    carry time stamps before the start of the first run directory of the task after pr-<n>.run/ (the
    install, the gate, the oracle: first_run_after). The author is read from the run_logged.py run directory
    `pr-<n>.run/` (`cmdline` `gh pr view <n> … --json …,number,…,author…`, `exit` 0, `out.log` its JSON) in $EV,
    else in the newest queue evidence directory $ROOT/.aas/tasks/land-*.evidence/; the gh user from the run
    directory `gh-user.run/` (`gh api user`) beside it. A JSON file with no run behind it is never read (a hand-written gh-user.json once skipped the approval)."""
    adopted = re.fullmatch(r"pr-(\d+)\.md", os.path.basename(journal_path))
    if not adopted:
        return []
    n = adopted.group(1)
    dirs = [ev] + (sorted(glob.glob(os.path.join(root, ".aas", "tasks", "land-*.evidence")), reverse=True) if root else [])
    where = next((d for d in dirs if os.path.isdir(os.path.join(d, f"pr-{n}.run"))), None)

    def pr_view(args):
        fields = args[args.index("--json") + 1].split(",") if "--json" in args[:-1] else []
        return args[1:4] == ["pr", "view", n] and "author" in fields and "number" in fields

    data, why = gh_run(os.path.join(where, f"pr-{n}.run") if where else None, pr_view,
                       f"gh pr view {n} --json number,…,author")
    author = data.get("author") if isinstance(data, dict) else None
    login = author.get("login") if isinstance(author, dict) else None
    if why or not isinstance(login, str) or not login.strip() or str(data.get("number")) != n:
        return [f"adopted PR #{n}: no run of `gh pr view {n} --json number,…,author` (run_logged.py run directory "
                f"pr-{n}.run/ in the evidence directory or the queue's) that shows its `author`"
                + (f" ({why})" if why else "") + ": whose code ran here cannot be told"]
    user, _ = gh_run(os.path.join(where, "gh-user.run"), lambda args: args[1:] == ["api", "user"], "gh api user")
    user = user.get("login") if isinstance(user, dict) else None
    if isinstance(user, str) and user.strip().lower() == login.strip().lower():
        return []
    trusted = {bot_name(t) for t in re.split(r"[,\s]+", config.get("trusted_authors", "")) if t.strip()}
    if author.get("is_bot") is True and bot_name(login) in trusted:
        return []
    first_run = min([i for i, (prefix, _) in enumerate(journal) if prefix in ("gate", "red_seen")], default=len(journal))
    # the time stamp of each entry of `journal` (the same entries, in the same order: journal_of filters these)
    text = read_journal(journal_path)
    raw = _journal.lines_of(text)
    stamps = [stamp_of(raw[i]) if i < len(raw) else None
              for i, prefix, _ in _journal.journal_entries(text, with_index=True) if prefix in OWN_PREFIXES]
    ran = first_run_after(run_started(os.path.join(where, f"pr-{n}.run")), [ev, gate_dir],
                          re.sub(r"\.md$", ".runs", os.path.abspath(journal_path)), {f"pr-{n}.run", "gh-user.run"})

    def in_time(at):
        """The entry `at` comes before the first gate:/red_seen: line and, when a run of the task exists, carries a
        time stamp before that run's start."""
        if at >= first_run:
            return False
        if ran is None:
            return True
        when = stamps[at] if at < len(stamps) else None
        return when is not None and when < ran[0]

    form = re.compile(rf"^run code of PR #{n} by {re.escape(login)} — ", re.I)
    approval = s1_predicate("is_approval")        # the whole line exactly an approval form
    direct = any(prefix == "unblocked" and form.match(text) and approval(text) and in_time(at)
                 for at, (prefix, text) in enumerate(journal))
    asked = re.compile(rf"^run code of PR #{n} by {re.escape(login)}(?:\s|$)", re.I)
    by_id = any(asked.match(line["text"]) and approval(closing) and in_time(at)
                for line in needs_human_lines(journal)[0] for at, closing in line["closings"])
    if direct and by_id:
        return []
    lacking = [what for what, held in ((f"`needs_human: run code of PR #{n} by {login} — …` closed in the approval "
                                        "form (`unblocked: N<k> — approved by <human>`)", by_id),
                                       (f"`unblocked: run code of PR #{n} by {login} — approved by <human>`", direct))
               if not held]
    return [f"adopted PR #{n} by {login}: its code ran here (gate, oracle, install) without " + " and ".join(lacking)
            + " before the first `gate:` or `red_seen:` line"
            + (f" and before its first run ({os.path.basename(ran[1])}, by the lines' time stamps)" if ran else "")
            + " (the author is not the gh user nor a bot of `trusted_authors:`; both lines are needed)"]


# a store build whose diff touches sign-in needs a demo account for the store's reviewer, which only a
# human can set up (it lives in the store console, never in the diff): `needs_human: provide a store demo account …`
SIGN_IN_PATH = re.compile(r"(?i)sign[-_ ]?(?:in|up)|log[-_ ]?(?:in|on)|o?auth(?!or)|(?<![a-z])sso(?![a-z])|passkey"
                          r"|credential")
SIGN_IN_CODE = re.compile(r"GoogleSignIn|GIDSignIn|ASAuthorization|SignInWithApple|sign_in_with_apple|FirebaseAuth"
                          r"|firebase/auth|firebase_auth|signInWith|AuthenticationServices|LoginManager|AppAuth"
                          r"|androidx\.credentials|CredentialManager|Auth0|supabase\.auth|google[-_]sign[-_]?in"
                          r"|expo-auth-session|expo-apple-authentication|(?i:\b(?:sign[-_ ]?in|log[-_ ]?in)\s*\()")
DEMO_ASKED = re.compile(r"^provide a store demo account\b", re.I)
LOAD_TEST_ASKED = re.compile(r"^run load test\s+\S", re.I)
# a commit subject that is not finished work
UNFINISHED_SUBJECT = re.compile(r"^\s*(?:fixup!|squash!|amend!|\[?wip\]?(?![\w-]))", re.I)


def git_out(repo, *args):
    """(stdout, None) of `git -C repo …`, or (None, why not)."""
    if not repo:
        return None, "no checkout (--repo, or the checkout that holds the journal's .aas/)"
    done = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True, errors="replace")
    if done.returncode != 0:
        return None, f"`git {' '.join(args[:3])}` fails in {repo}: {(done.stderr or '').strip()[:100]}"
    return done.stdout, None


def receipt_base(receipt):
    found = re.search(r"^base:\s*([0-9a-f]{7,64})\b", receipt, re.M)
    return found.group(1) if found else None


def commit_hygiene(repo, base, head, slug, exclude=None, base_branch=None):
    """Items for the task's own commits, every commit of `git log base..head` (both parents of a merge are
    walked, and the merge commit itself is read too), minus what `exclude` (an adopted PR's head when it was taken
    over) and `origin/<base_branch>` (the base as this checkout knows it: a merge of the base brings its commits,
    which are not the task's) already hold: each carries the trailer `Task: <slug>` in its last paragraph, and no
    subject starts `WIP`, `fixup!`, `squash!` or `amend!` (handover.md, "Commits")."""
    if not base:
        return ["commit hygiene: the receipt has no `base: <sha>`, so the task's commits cannot be read"]
    span = ["log", "--format=%H%x00%B%x1e", f"{base}..{head}"]
    known = []
    if base_branch and git_out(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{base_branch}")[0]:
        known.append(f"^refs/remotes/origin/{base_branch}")
    out, why = git_out(repo, *(span + known + ([f"^{exclude}"] if exclude else [])))
    if out is None and exclude:            # the adopted PR's old head is not here: every commit is read
        out, why = git_out(repo, *(span + known))
    if out is None:
        return [f"commit hygiene: the task's commits cannot be read ({why})"]
    items = []
    trailer = re.compile(rf"^task:[ \t]*{re.escape(slug)}[ \t]*$", re.I | re.M)
    for record in out.split("\x1e"):
        sha, _, message = record.strip("\n").partition("\x00")
        if not sha.strip():
            continue
        message = message.strip()
        subject = message.splitlines()[0] if message else ""
        paragraphs = re.split(r"\n[ \t]*\n", message) if message else []
        if UNFINISHED_SUBJECT.match(subject):
            items.append(f"commit {sha.strip()[:12]} is not finished work (`{subject[:60]}`): a fix is a new, "
                         "finished commit (handover.md, \"Commits\")")
        if len(paragraphs) < 2 or not trailer.search(paragraphs[-1]):     # git reads trailers after the subject only
            items.append(f"commit {sha.strip()[:12]} (`{subject[:60]}`) has no trailer `Task: {slug}` in its last "
                         "paragraph (handover.md, \"Commits\"; a merge commit too)")
    return items


def touches_sign_in(repo, base, head):
    """(the first sign-in path or line of the diff base..head, or None; why it cannot be read, or None)."""
    if not base or not head:
        return None, "the receipt names no base and head"
    names, why = git_out(repo, "diff", "--name-only", base, head)
    if names is None:
        return None, why
    hit = next((n for n in names.splitlines() if SIGN_IN_PATH.search(n)), None)
    if hit:
        return hit, None
    patch, why = git_out(repo, "diff", "-U0", base, head)
    if patch is None:
        return None, why
    current = None
    for line in patch.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("+") and SIGN_IN_CODE.search(line):
            return f"{current}: {line[1:].strip()[:60]}", None
    return None, None


def one_challenger(journal_text):
    """The reason of the newest converged `plan_round:` line when it says `(one challenger) challengers=1 — <reason>`
    (check_plan.py merge --single), else None."""
    rounds = [text for prefix, text in _journal.journal_entries(journal_text)
              if prefix == "plan_round" and "result=CONVERGED" in text]
    if not rounds or "(one challenger)" not in rounds[-1]:
        return None
    return rounds[-1].split("challengers=1", 1)[-1].lstrip(" —–-") or "one challenger"


REPORT_TITLES = {
    "en": {1: "What was done", 2: "Old bugs kept out", 3: "New-bug risk", 4: "Source safety",
           5: "Open gaps / not verified", 6: "Questions and decisions", 7: "Needs a human"},
    "vi": {1: "Đã làm gì", 2: "Chặn lỗi cũ", 3: "Rủi ro lỗi mới", 4: "An toàn mã nguồn", 5: "Khoảng hở / chưa kiểm",
           6: "Câu hỏi và quyết định", 7: "Cần người"}}
REPORT_FIRST_VI = {"DONE": "XONG", "DONE WITH WATCH": "XONG, CÒN THEO DÕI", "NOT DONE": "CHƯA XONG"}
NEXT_STEP = {"en": ("next step:", ("Handed over (done)", "Ready to merge"), ("Needs fixing:", "Needs a human:")),
             "vi": ("bước tiếp:", ("Đã bàn giao (done)", "Sẵn sàng merge"), ("Cần sửa:", "Cần người:"))}
VI_ACCENTED = set("àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ")
SAME_ACCOUNT = "same_account — no independent auditor yet"


def vietnamese(texts):
    """True when the request is written in Vietnamese: at least two of its words carry a Vietnamese
    letter with a mark, and one of those letters lies outside Latin-1 (so `café résumé` is not Vietnamese)."""
    text = unicodedata.normalize("NFC", " ".join(str(t or "") for t in texts)).lower()
    words = [w for w in re.findall(r"[^\W\d_]+", text) if any(ch in VI_ACCENTED for ch in w)]
    return len(words) >= 2 and any(ord(ch) > 0xff for w in words for ch in w)


def report_language(config, journal):
    """`vi` or `en` when the report's titles are fixed (handover.md, "Report language": `report_lang: vi|en`, or
    `auto` — the default — with a request in Vietnamese); None when any language may be used (auto, another)."""
    key = str((config or {}).get("report_lang", "auto")).strip().lower() or "auto"
    if key in ("vi", "en"):
        return key
    requests = [text for prefix, text in journal if prefix == "request"]
    return "vi" if key == "auto" and vietnamese(requests) else None


def outside_fences(lines):
    """[(index, line)] of the lines that are not inside a ``` or ~~~ fenced block (the fence lines left out)."""
    out, fence = [], None
    for i, line in enumerate(lines):
        mark = re.match(r"^\s*(```+|~~~+)", line)
        if mark:
            if fence is None:
                fence = mark.group(1)[0] * 3
            elif mark.group(1).startswith(fence):
                fence = None
            continue
        if fence is None:
            out.append((i, line))
    return out


def report_problems(path, tier, first_line=None, one_seat=None, lang=None, blocked=False, standin=False,
                    slug=None, repo=None, approvals=None, approvers=None, relaxed=None):
    """What $EV/report.md lacks of the handover report of its tier (handover.md, "Report template"): line 1
    `DONE`, `DONE WITH WATCH` or `NOT DONE` (`— <translation>` allowed; under `vi` the template's), equal to
    `first_line` when given; line 2 with the `same_account` badge when a stand-in sat (`standin`); line 3 with
    `gate:`, `CI:`, `independence:` and the next step (`next step:`, `bước tiếp:` under `vi`) in a form of the list
    that fits line 1; the sections as `## <n>. <title>` headings outside code fences, in order (tier XS: 5,
    6, 7; every other tier: 1 to 7), with the template's titles under `lang` en or vi; a blocked
    task's section 5 starting with `[blocked] …` and `Tried: …` (minor 10); the `Merged result:` line (not on XS)
    and the `Evidence:` line (`Kết quả gộp:`, `Bằng chứng:` under vi), which above tier XS names the bundle, and on
    every tier the evidence branch (tier XS too; `aas-evidence/<slug> @ <sha>` must be a commit of
    `repo` when it is given); with `approvals` (done-check.json's list), section 7's Approvals lines; with
    `relaxed` (`config_relaxed` of preflight.json), a line `relaxed by .aas/config: <key>=<value>, …` naming each."""
    if not os.path.isfile(path):
        return [f"{os.path.basename(path)} is not in the evidence directory (closing step 3 writes it)"]
    try:
        text = read(path, "report")
    except BadInput as err:
        return [str(err)]
    lines = [unicodedata.normalize("NFC", line) for line in text.splitlines()]
    free = outside_fences(lines)
    body = "\n".join(line for _, line in free)
    problems = []
    head = re.match(r"^\s*(DONE WITH WATCH|NOT DONE|DONE)(?:\s+[—–-]\s+(\S.*?))?\s*$", lines[0] if lines else "")
    if not head:
        problems.append("line 1 is not `DONE`, `DONE WITH WATCH` or `NOT DONE`")
    else:
        if first_line and head.group(1) != first_line:
            problems.append(f"line 1 says `{head.group(1)}`, and done_check gives `{first_line}`: write the report again")
        if lang == "vi" and (head.group(2) or "") != REPORT_FIRST_VI[head.group(1)]:
            problems.append(f"line 1 under report_lang vi is `{head.group(1)} — {REPORT_FIRST_VI[head.group(1)]}`")
    if standin and SAME_ACCOUNT not in (lines[1] if len(lines) > 1 else ""):
        problems.append(f"line 2 has no badge `{SAME_ACCOUNT}`: a stand-in sat (handover.md, Line 2)")
    third = lines[2] if len(lines) > 2 else ""
    for label in ("gate:", "CI:", "independence:"):
        if label not in third:
            problems.append(f"line 3 has no `{label}`")
    forms = [NEXT_STEP[lang]] if lang else list(NEXT_STEP.values())
    step = next(((form, third.split(form[0], 1)[1].strip()) for form in forms if form[0] in third), None)
    if step is None:
        problems.append("line 3 has no next step (`" + "` or `".join(f[0] for f in forms) + " <…>`)")
    else:
        form, value = step
        if not value.startswith(form[1] + form[2]):
            problems.append(f"line 3: the next step `{value[:40]}` is none of the list (handover.md, Line 3)")
        elif head and head.group(1) == "NOT DONE" and not value.startswith(form[2]):
            problems.append(f"line 3: a NOT DONE report's next step is `{form[2][0]} …` or `{form[2][1]} …`")
        elif head and head.group(1) == "DONE" and not value.startswith(form[1]):
            problems.append(f"line 3: a DONE report's next step is `{form[1][0]}` or `{form[1][1]} …`")
    wanted = (5, 6, 7) if tier == "XS" else (1, 2, 3, 4, 5, 6, 7)
    headings = [(i, re.match(r"^##\s+(\d)\.\s+(\S.*?)\s*$", line)) for i, line in free]
    headings = [(i, int(m.group(1)), m.group(2)) for i, m in headings if m]
    at = {}
    for n in wanted:
        found = next(((i, title) for i, k, title in headings if k == n), None)
        if found is None:
            problems.append(f"section {n} is missing (a heading `## {n}. <title>` outside a code fence)")
            continue
        at[n] = found[0]
        if lang and found[1].casefold() != REPORT_TITLES[lang][n].casefold():
            problems.append(f"section {n} is titled `{found[1][:40]}`, not `{REPORT_TITLES[lang][n]}` (report_lang "
                            f"{lang}, handover.md \"Report language\")")
    shown = [at[n] for n in wanted if n in at]
    if shown != sorted(shown):
        problems.append("the numbered sections are not in order")
    if blocked and 5 in at:
        after = [line.strip() for i, line in free if i > at[5] and line.strip()][:2]
        if len(after) < 2 or not after[0].startswith("[blocked] ") or not after[1].startswith("Tried:"):
            problems.append("section 5 of a blocked task starts with `[blocked] <task title>: …` and `Tried: …` "
                            "(unblock.md)")
    merged_label = {"en": ("Merged result",), "vi": ("Kết quả gộp",)}.get(lang, ("Merged result", "Kết quả gộp"))
    evidence_label = {"en": ("Evidence",), "vi": ("Bằng chứng",)}.get(lang, ("Evidence", "Bằng chứng"))
    if tier != "XS" and not re.search(rf"^\s*(?:{'|'.join(merged_label)}):", body, re.M):
        problems.append(f"no `{merged_label[0]}:` line (the dual-review record)")
    evidence = re.search(rf"^\s*(?:{'|'.join(evidence_label)}):(.*)$", body, re.M)
    if not evidence:
        problems.append(f"no `{evidence_label[0]}:` line")
    else:
        # above tier XS the bundle and the evidence branch are pieces of the tier (SKILL.md, Runbook per tier);
        # tier XS has the evidence branch too (receipt, oracle, mutants, review checks)
        said = evidence.group(1)
        bundle = re.search(r"(?:bundle|gói bằng chứng):\s*([^·]*)", said)
        branch = re.search(r"evidence branch:\s*([^·]*)", said)
        if tier == "XS":
            pass
        elif not bundle or not bundle.group(1).strip() or bundle.group(1).strip().startswith("none"):
            problems.append("the Evidence line names no bundle (`bundle: posted to PR #<n> (<k> comments)` or "
                            "`bundle: saved at <path> — not posted (<reason>)`): the bundle is a piece of the tier")
        elif lang != "vi" and not re.match(r"(?:posted to PR #\d+|saved at \S)", bundle.group(1).strip()):
            problems.append("the Evidence line's bundle is neither `posted to PR #<n> …` nor `saved at <path> …`")
        value = branch.group(1).strip() if branch else ""
        pushed = re.match(r"aas-evidence/(\S+)\s+@\s+([0-9a-f]{7,64})\b", value)
        if not branch or not (pushed or re.match(r"not pushed\s*\(\S", value)):
            problems.append("the Evidence line names no evidence branch (`evidence branch: aas-evidence/<slug> @ "
                            "<sha>` or `evidence branch: not pushed (<reason>)`): it is a piece of every tier, tier "
                            "XS included (handover.md, \"Evidence bundle\")")
        elif pushed and slug and pushed.group(1) != slug:
            problems.append(f"the evidence branch aas-evidence/{pushed.group(1)} is not this task's (aas-evidence/{slug})")
        elif pushed and repo and subprocess.run(["git", "-C", repo, "cat-file", "-e", pushed.group(2) + "^{commit}"],
                                                capture_output=True).returncode != 0:
            problems.append(f"the evidence commit {pushed.group(2)[:12]} is not in the checkout: the bundle was not "
                            "committed with its temporary index (handover.md, \"The evidence branch\")")
    if one_seat and not re.search(r"plan checked by one challenger", text, re.I):
        problems.append(f"the plan converged with one challenger ({one_seat[:60]}), and no line `plan: plan checked "
                        "by one challenger — <reason>` says so")
    if approvals is not None and 7 in at:
        problems += approvals_shown(free, at[7], approvals, lang, approvers)
    if relaxed:
        said = " ".join(" ".join(line.split()) for line in text.splitlines()
                        if line.strip().startswith("relaxed by .aas/config:"))
        left = [k for k, v in sorted(relaxed.items()) if f"{k}={' '.join(str(v).split())}" not in said]
        if left:
            problems.append("no line `relaxed by .aas/config: <key>=<value>, …` names " + ", ".join(
                f"{k}={' '.join(str(relaxed[k]).split())}" for k in left) + " (config_relaxed of preflight.json)")
    return problems


APPROVALS_LABEL = {"en": ("Approvals",), "vi": ("Phê duyệt",)}
UNVERIFIED = "unverified (no approvers: configured)"
FORGE_APPROVAL = "needs a forge-verified approval (approvers: in .aas/config)"


def approvers_of(config, ev):
    """The logins of `approvers:` in .aas/config and in $EV/preflight.json's `approvers`, lower case."""
    names = re.split(r"[,\s]+", config.get("approvers", ""))
    try:
        recorded = json.loads(read(os.path.join(ev, "preflight.json"), "preflight.json")).get("approvers")
    except (BadInput, ValueError, AttributeError):
        recorded = None
    names += [str(n) for n in recorded] if isinstance(recorded, list) else []
    return sorted({n.strip().lower() for n in names if n.strip()})


def approver_problems(nh, approvers, trust_why, pr, ev, head, checkout):
    """An item for each closed needs_human line (a hand-off to a human; a resume form's own stop aside) that no
    approver confirmed on the forge: it counts only when it was closed in the approval form and pr-view.json shows a
    review or comment by one of `approvers:` (honoured .aas/config), not the session's gh user ($EV/gh-user.run,
    `gh api user`; a comment's `viewerDidAuthor`), that names its N<k> and was made on the head (a review's commit)
    or after the head's commit time. With no `approvers:` no hand-off is closed."""
    approval, resume = s1_predicate("is_approval"), s1_predicate("is_resume")
    handed = [line for line in nh if line["closed_by"] is not None and not resume(line["closed_by"])]
    if not handed:
        return []

    def item(line, why):
        return f"{line['id']} {line['text'][:80]} — {FORGE_APPROVAL}" + (f": {why}" if why else "")
    if not approvers:
        return [item(line, "") for line in handed]
    if trust_why:
        return [item(line, f"`approvers:` cannot be honoured ({trust_why})") for line in handed]
    user, _ = gh_run(os.path.join(ev, "gh-user.run"), lambda a: a[1:] == ["api", "user"], "gh api user")
    user = str(user.get("login") or "").lower() if isinstance(user, dict) else None
    stamp, _ = git_out(checkout, "show", "-s", "--format=%ct", head)
    since = int(stamp) if stamp and stamp.strip().isdigit() else None
    said = []
    for kind, key in (("review", "submittedAt"), ("comment", "createdAt")):
        for entry in (pr or {}).get(kind + "s") or []:
            if not isinstance(entry, dict):
                continue
            login = str((entry.get("author") or {}).get("login") or "").lower()
            other = entry.get("viewerDidAuthor") is not True and (login != user if user else
                                                                  entry.get("viewerDidAuthor") is False)
            try:
                at = datetime.datetime.strptime(str(entry.get(key)), "%Y-%m-%dT%H:%M:%SZ").replace(
                    tzinfo=datetime.timezone.utc).timestamp()
            except ValueError:
                at = None
            on_head = (kind == "review" and same_commit(str((entry.get("commit") or {}).get("oid") or ""), head)) \
                or (since is not None and at is not None and at >= since)
            if login in approvers and other and on_head:
                said.append(str(entry.get("body") or ""))
    lacking = "" if not pr else " (pr-view.json has no `comments`: save it with `--json …,reviews,comments`)" \
        if "comments" not in pr else ""
    items = []
    for line in handed:
        if not approval(line["closed_by"]):
            items.append(item(line, "it was closed by a line that is not the approval form "
                                    "`unblocked: N<k> — approved by <human>`"))
        elif not any(re.search(rf"(?<![\w]){line['id']}(?!\d)", body) for body in said):
            items.append(item(line, f"no review or comment on the PR by {', '.join(approvers)} (not the session's gh "
                                    f"user) names {line['id']} on or after head {head[:12]}"
                              + ("" if pr else " (no PR read)") + lacking))
    return items


def flat(text):
    """Text compared with a report line: NFC, whitespace runs as one space."""
    return " ".join(unicodedata.normalize("NFC", str(text)).split())


def approvals_shown(free, start, approvals, lang, approvers=None):
    """section 7 of the report holds an `Approvals:` line (`Phê duyệt:` under vi) and, for each
    approval of done-check.json's `approvals`, one line that carries the approval line verbatim and, for each
    needs_human line it closes, `N<k> needs_human: <its text>` (whitespace normalised). An approval is a journal line
    the agent can write as well as a human: the report puts each one in front of the user (handover.md, "Human
    approvals")."""
    end = next((i for i, line in free if i > start and re.match(r"^\s*#", line)), None)
    section = [flat(line) for i, line in free if i > start and (end is None or i < end)]
    labels = APPROVALS_LABEL.get(lang, APPROVALS_LABEL["en"] + APPROVALS_LABEL["vi"])
    problems = []
    if not any(re.match(rf"(?:{'|'.join(labels)}):", line) for line in section):
        problems.append(f"section 7 has no `{labels[0]}:` line (`{labels[0]}: none` when the journal has no approval; "
                        "handover.md, \"Report template\")")
    elif approvals and not approvers and not any(re.match(rf"(?:{'|'.join(labels)}):.*{re.escape(UNVERIFIED)}", line)
                                                 for line in section):
        problems.append(f"section 7's `{labels[0]}:` line does not say `{UNVERIFIED}`: no approval was checked "
                        "against the PR")
    for entry in approvals if isinstance(approvals, list) else []:
        if not isinstance(entry, dict):
            continue
        closes = [c for c in entry.get("closes") or [] if isinstance(c, dict)]
        wanted = [flat(entry.get("line") or "")] + [flat(f"{c.get('id')} needs_human: {c.get('needs_human')}")
                                                    for c in closes]
        if not any(all(w in line for w in wanted) for line in section):
            problems.append(f"section 7's `{labels[0]}:` lines do not show `{flat(entry.get('line'))[:90]}`"
                            + (" with " + ", ".join(f"`{c.get('id')} needs_human: …`" for c in closes)
                               if closes else "") + " on one line (handover.md, \"Report template\")")
    return problems


BUNDLE_PIECES = ((1, "the gate receipt"), (2, "the merged review result"), (3, "the votes of every big decision"),
                 (4, "the plan contract"), (5, "the journal tail"), (6, "the proof images"), (7, "the oracle"),
                 (8, "the raw reviewer answers"))


def bundle_missing(ev, tier, votes, images):
    """the pieces 1 to 8 of the evidence bundle a tier above XS has in $EV/bundle/ (`<nn>-<name>.md`,
    handover.md "Evidence bundle") by closing step 1: always 1, 2, 4, 5 and 8; 7 (the oracle) above tier S; 3 when a
    big decision was voted (`votes`); 6 when there are proof images (`images`)."""
    if tier == "XS":
        return []
    items = []
    for n, what in BUNDLE_PIECES:
        if (n == 3 and not votes) or (n == 6 and not images) or (n == 7 and tier == "S"):
            continue
        if not glob.glob(os.path.join(glob.escape(ev), "bundle", f"{n:02d}-*")):
            items.append(f"evidence bundle: piece {n} ({what}) is not in $EV/bundle/ as {n:02d}-<name>.md "
                         "(handover.md, \"Evidence bundle\"; SKILL.md, Runbook per tier: all pieces)")
    return items


def same_or_redacted(original, copy):
    """True when the bytes `copy` are `original`, or `original` with some lines redacted (the sanitised copy of
    handover.md, "Every piece is sanitised"), line count kept: a line may differ only when _secrets finds a secret
    or personal data on the original line (pii_hits, has_secret_value), and the copy keeps every other part of it,
    each redacted span written `[REDACTED]`. A _secrets.py that does not load allows no redaction."""
    if original == copy:
        return True
    a, b = original.rstrip(b"\n").split(b"\n"), copy.rstrip(b"\n").split(b"\n")
    if len(a) != len(b):
        return False
    try:
        import _secrets
        secret = lambda line: bool(_secrets.pii_hits(line) or _secrets.has_secret_value(line))
    except (ImportError, AttributeError):
        return False
    for x, y in zip(a, b):
        if x == y:
            continue
        old, new = x.decode("utf-8", "replace"), y.decode("utf-8", "replace")
        kept = new.split("[REDACTED]")
        if len(kept) < 2 or not secret(old) or not re.fullmatch(".+?".join(map(re.escape, kept)), old, re.S):
            return False
    return True


def xs_evidence_missing(ev, receipt_path, check_files):
    """a tier XS task stages in $EV/bundle/ what its evidence branch aas-evidence/<slug>
    holds: receipt.txt ($G/receipt.txt), oracle.txt ($G/oracle.txt), mutation-auto.json ($EV/mutation-auto.json)
    and the check file of each review seat ($EV/<name>.check.json), each a copy of its original or that copy with
    lines redacted. Proof images and the retro stay local. An item per file that is missing or differs."""
    g = os.path.dirname(os.path.abspath(receipt_path))
    wanted = [(name, what, os.path.join(g if name != "mutation-auto.json" else ev, name)) for name, what in XS_EVIDENCE]
    wanted[0] = (wanted[0][0], wanted[0][1], receipt_path)
    wanted += [(name, f"the review check file $EV/{name}", os.path.join(ev, name)) for name in check_files
               if name and "/" not in name]
    items = []
    for name, what, source in wanted:
        copy = os.path.join(ev, "bundle", name)
        if not os.path.isfile(source):
            items.append(f"tier XS evidence: {what} is missing, so $EV/bundle/{name} cannot be staged for "
                         "aas-evidence/<slug> (handover.md, \"Evidence bundle\")")
        elif not os.path.isfile(copy):
            items.append(f"tier XS evidence: $EV/bundle/{name} is missing ({what}): copy it there, sanitise it and "
                         "push the bundle to aas-evidence/<slug> (handover.md, \"Evidence bundle\")")
        elif not same_or_redacted(raw(source), raw(copy)):
            items.append(f"tier XS evidence: $EV/bundle/{name} is not {what} (only lines that hold [REDACTED] may "
                         "differ): copy it again")
    return items


def approvals_of(journal, nh):
    """every `unblocked:` entry of the journal that is exactly an approval form
    (build_prompt.is_approval), in order: {"line": "unblocked: <text>", "closes": [{"id", "needs_human"}] of the
    needs_human lines written before it that it names, "unknown_ids": the ids it names that no earlier line has}. A
    direct approval (`run code of PR #<n> by <author> — …`, `takeover by <agent> — …`) closes none."""
    approval = s1_predicate("is_approval")
    out = []
    for i, (prefix, text) in enumerate(journal):
        if prefix != "unblocked" or not approval(text):
            continue
        named = BY_ID.match(text)
        ids = [n.strip() for n in named.group(1).split(",")] if named else []
        known = {line["id"]: line for line in nh if line["at"] < i}
        out.append({"line": f"unblocked: {text}",
                    "closes": [{"id": n, "needs_human": known[n]["text"]} for n in ids if n in known],
                    "unknown_ids": [n for n in ids if n not in known]})
    return out


def stamp_window(line):
    """(start, end) in epoch seconds of what a journal line's time stamp can mean, at its precision (`T10:00Z`: a
    minute, `T10:00:05Z`: a second), or None without a stamp."""
    start = stamp_of(line)
    if start is None:
        return None
    found = re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}(:\d{2})?(:\d{2})?", str(line))
    width = 1 if found and found.group(2) else 60 if found and found.group(1) else 3600
    return start, start + width


def pii_records(ev):
    """The records `done_check.py pii-scan --log "$EV/pii-scan.jsonl"` appended, one JSON object per line; a line
    that is not such a record is skipped."""
    path = os.path.join(ev, PII_LOG)
    out = []
    if not os.path.isfile(path):
        return out
    for line in read(path, "pii-scan log").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if (isinstance(record, dict) and record.get("tool") == "done_check.py pii-scan"
                and isinstance(record.get("time"), (int, float)) and isinstance(record.get("files"), list)):
            out.append(record)
    return out


def scanned_clean(record):
    """[(name, sha256)] of the files a pii-scan record read as text with no hit."""
    return [(f.get("name"), f.get("sha256")) for f in record.get("files") or []
            if isinstance(f, dict) and f.get("readable") is True and f.get("hits") == 0
            and isinstance(f.get("sha256"), str)]


def pii_problems(ev, journal_path, journal_text, nh, config, forge):
    """personal data before anything is published. $EV/repo-visibility.json (`gh repo view --json
    visibility`, through run_logged.py) must exist when there is a forge; a repo that is not PRIVATE or INTERNAL, or
    whose visibility cannot be read, is public. On a public repo: (1) a pii-scan record (`--log`) that read a
    `pr-body.md` with no hit was written before the PR was opened (the first `pr:` line, at its time stamp's
    precision), unless the task adopted someone's PR; (2) $EV/pr-body.md as it is now was scanned clean (it is the
    body on the forge); (3) unless `evidence: local`, every file of $EV/bundle/ as it is now was scanned clean.
    A human's `needs_human: check the published PR body for personal data — …` ends (1) and (2), `needs_human: check
    the evidence bundle for personal data — …` ends (3), each closed in the approval form."""
    items = []
    vis_path = os.path.join(ev, "repo-visibility.json")
    if not os.path.isfile(vis_path):
        if not forge:
            return items
        items.append("PII: $EV/repo-visibility.json is missing: read the repo's visibility before the first push "
                     "(`gh repo view --json visibility` through run_logged.py; handover.md, \"Personal data on a "
                     "public repo\"); until it is read the repo counts as public")
        visibility = "not read"
    else:
        try:
            data = json.loads(read(vis_path, "repo visibility"))
        except (BadInput, ValueError):
            data = None
        visibility = str(data.get("visibility") or "").upper() if isinstance(data, dict) else ""
        if visibility in ("PRIVATE", "INTERNAL"):
            return items
        visibility = visibility or "not readable"
    approval = s1_predicate("is_approval")

    def approved(pattern):
        return any(pattern.match(line["text"]) and line["closed_by"] is not None and approval(line["closed_by"])
                   for line in nh)
    records = pii_records(ev)
    clean = {sha for record in records for _, sha in scanned_clean(record)}
    body_ok, bundle_ok = approved(PII_BODY_ASKED), approved(PII_BUNDLE_ASKED)
    fix_body = ("or a human checks the published body: `needs_human: check the published PR body for personal data "
                "— <PR url>`, closed in the approval form")
    if forge and not body_ok and not re.fullmatch(r"pr-\d+\.md", os.path.basename(journal_path)):
        raw_lines = _journal.lines_of(journal_text)
        opened = next((i for i, prefix, _ in _journal.journal_entries(journal_text, with_index=True)
                       if prefix == "pr"), None)
        window = stamp_window(raw_lines[opened]) if opened is not None and opened < len(raw_lines) else None
        if opened is None:
            items.append(f"PII: the repo is public ({visibility}) and the journal has no `pr: #<n> <url>` line: "
                         f"whether the PR body was scanned before the PR was opened cannot be told; {fix_body}")
        elif window is None:
            items.append(f"PII: the repo is public ({visibility}) and the `pr:` line has no time stamp: whether the "
                         f"PR body was scanned before the PR was opened cannot be told; {fix_body}")
        elif not any(record["time"] < window[1] and any(name == "pr-body.md" for name, _ in scanned_clean(record))
                     for record in records):
            items.append(f"PII: the repo is public ({visibility}) and no clean `done_check.py pii-scan --log "
                         f"\"$EV/{PII_LOG}\"` of pr-body.md came before the PR was opened (the `pr:` line): the "
                         f"visibility read and the scan come before `git push` and `gh pr create`; {fix_body}")
    body = os.path.join(ev, "pr-body.md")
    if forge and not body_ok and os.path.isfile(body) and sha256(body) not in clean:
        items.append(f"PII: the repo is public ({visibility}) and $EV/pr-body.md as it is now was not scanned clean: "
                     f"run `done_check.py pii-scan --log \"$EV/{PII_LOG}\" \"$EV/pr-body.md\"` before `gh pr edit`; "
                     f"{fix_body}")
    bundle = os.path.join(ev, "bundle")
    if os.path.isdir(bundle) and not bundle_ok and str(config.get("evidence", "")).strip().lower() != "local":
        files = sorted(os.path.relpath(os.path.join(d, f), bundle) for d, _, names in os.walk(bundle) for f in names)
        unscanned = [f for f in files if sha256(os.path.join(bundle, f)) not in clean]
        if unscanned:
            items.append(f"PII: the repo is public ({visibility}) and {len(unscanned)} file(s) of $EV/bundle/ as they "
                         f"are now were not scanned clean ({', '.join(unscanned[:5])}"
                         + (", …" if len(unscanned) > 5 else "") + f"): run `done_check.py pii-scan --log "
                         f"\"$EV/{PII_LOG}\" \"$EV/bundle\"` before the push, or a human checks them: `needs_human: "
                         "check the evidence bundle for personal data — <file>:<line> (<kind>), …`, closed in the "
                         "approval form (the evidence then stays local)")
    return items


def report_check(argv):
    """`done_check.py report-check REPORT --done-check FILE` (closing step 3, before the handover: line): the
    report against the tier and line 1 of the done-check output; prints one JSON object; exit 0 when it has
    everything, 1 otherwise, 2 on a usage error."""
    parser = argparse.ArgumentParser(prog="done_check.py report-check")
    parser.add_argument("report")
    parser.add_argument("--done-check", required=True)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--journal", help="the task journal: a plan that converged with one challenger is stated, "
                        "the report language (report_lang, the request) and a blocked task are read from it")
    parser.add_argument("--repo", help="the checkout that holds the evidence commit the Evidence line names")
    args = parser.parse_args(argv)
    try:
        dc = load_json(args.done_check, "done-check output")
        tier = re.search(r"^diff:.*\btier:\s*([A-Za-z]+)", read(args.receipt, "receipt"), re.M)
        text = read_journal(args.journal) if args.journal else None
        single = one_challenger(text) if text is not None else None
        journal = journal_of(text) if text is not None else []
        lang = report_language(config_of(args.journal, args.repo), journal) if text is not None else None
    except BadInput as err:
        print(f"done_check.py report-check: {err}", file=sys.stderr)
        return 2
    first = dc.get("report_first_line") if isinstance(dc, dict) else None
    if first not in ("DONE", "DONE WITH WATCH", "NOT DONE"):
        print("done_check.py report-check: the done-check output has no report_first_line", file=sys.stderr)
        return 2
    approvals = dc.get("approvals")
    if not isinstance(approvals, list):         # an older done-check.json; never read as "none"
        print("done_check.py report-check: the done-check output has no `approvals` list: run done_check.py again",
              file=sys.stderr)
        return 2
    states = [re.search(r"(?:→|->)\s*([a-z_]+)", t) for p, t in journal if p == "state"]
    blocked = bool(states and states[-1] and states[-1].group(1) == "blocked")
    standin = any(str(b).startswith(("a stand-in was seated", "one reviewer: PASS (one independent reviewer) (a stand-in"))
                  for b in dc.get("merge_blockers") or [])
    slug = re.sub(r"\.md$", "", os.path.basename(args.journal)) if args.journal else None
    problems = report_problems(args.report, tier.group(1) if tier else None, first, single, lang, blocked, standin,
                               slug, args.repo or (journal_checkout(args.journal) if args.journal else None),
                               approvals, dc.get("approvers") or [], dc.get("config_relaxed")
                               if isinstance(dc.get("config_relaxed"), dict) else None)
    print(json.dumps({"report": args.report, "tier": tier.group(1) if tier else None, "first_line": first,
                      "problems": problems, "ok": not problems}, indent=2))
    return 0 if not problems else 1


def same_body(a, b):
    """The PR body on the forge and $EV/pr-body.md say the same, whitespace normalised."""
    return " ".join(str(a).replace("\r\n", "\n").split()) == " ".join(str(b).replace("\r\n", "\n").split())


def adopted_head(journal_path, ev, root):
    """The head of an adopted PR (task `pr-<n>`) when it was taken over: `headRefOid` of the run directory
    pr-<n>.run/ (handover.md, "PR → task"); its commits are the PR author's, not the task's. None otherwise."""
    adopted = re.fullmatch(r"pr-(\d+)\.md", os.path.basename(journal_path))
    if not adopted:
        return None
    n = adopted.group(1)
    dirs = [ev] + (sorted(glob.glob(os.path.join(root, ".aas", "tasks", "land-*.evidence")), reverse=True) if root else [])
    where = next((d for d in dirs if os.path.isdir(os.path.join(d, f"pr-{n}.run"))), None)
    data, _ = gh_run(os.path.join(where, f"pr-{n}.run") if where else None,
                     lambda a: a[1:4] == ["pr", "view", n], f"gh pr view {n}")
    oid = data.get("headRefOid") if isinstance(data, dict) else None
    return oid if isinstance(oid, str) and re.fullmatch(r"[0-9a-f]{7,64}", oid) else None


RULING = re.compile(r"^\s*(Q\d+) ruling on \S+\s*$")
RULING_OPTIONS = re.compile(r"^\s*options\s*:\s*\(1\)\s*UPHELD\s+\(2\)\s*NOT_AN_ISSUE\s*$", re.I)


def ruling_vote(path, question):
    """The ruler's answer (plan.md §7): `"vote": 2` (NOT_AN_ISSUE) with an `evidence`, given once; anything else —
    `1`, a `0`, no evidence, a number not listed, two different votes, no JSON vote — is UPHELD (1)."""
    text, decoder, found = read(path, "vote file"), json.JSONDecoder(), []
    for start in [m.start() for m in re.finditer(r"\{", text)]:
        try:
            obj, _ = decoder.raw_decode(text, start)
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("question") == question:
            found.append(obj)
    votes = {json.dumps(obj.get("vote")) for obj in found}
    obj = found[-1] if found else {}
    return 2 if len(votes) == 1 and obj.get("vote") == 2 and not isinstance(obj.get("vote"), bool) \
        and isinstance(obj.get("evidence"), str) and obj["evidence"].strip() else 1


def ruling_problems(name, text, fields, files, vote_selfs, author_providers, checked):
    """[(id, item)] where `decision: Q<n> ruling on <issue id> | class: small | …` (plan.md §7) does not hold: no
    `vote_self:` (the author is a party), options `(1) UPHELD (2) NOT_AN_ISSUE`, exactly one round-1 vote file of an
    agent that is not the author's provider (the ruler) that counts (`checked(path, agent)`: run, effort, prompt),
    `votes:` showing it and `chosen:` its vote (ruling_vote)."""
    who, out = f"ruling {name}", []
    if vote_selfs.get(name):
        out.append(("D-DECISION", f"{who} has a vote_self: line: the author is a party to a ruling, not a voter"))
    if not any(RULING_OPTIONS.match(f) for f in fields):
        out.append(("D-DECISION", f"{who}: its options are not `(1) UPHELD (2) NOT_AN_ISSUE`"))
    seats = [(agent, path) for (q, r, agent), path in sorted(files.items()) if q == name]
    rulers = [(agent, path) for agent, path in seats if PROVIDER_OF.get(agent_of(agent)) not in author_providers]
    if len(rulers) != len(seats) or len(rulers) != 1 or any(f"-r1-" not in os.path.basename(p) for _, p in rulers):
        return out + [("D-VOTE", f"{who} needs exactly one round-1 vote file, of the other challenger (not the "
                                 f"author's provider); found {', '.join(os.path.basename(p) for _, p in seats) or 'none'}")]
    agent, path = rulers[0]
    why = checked(path, agent)
    if why:
        return out + [("D-VOTE", f"{who}: the vote of {agent} does not count: {'; '.join(why)}")]
    vote = ruling_vote(path, name)
    votes_field = " ".join(f for f in fields if re.match(r"\s*votes\s*:", f, re.I))
    shown = re.search(r"\b" + re.escape(agent) + r"\s*\((\d+)\)", votes_field, re.I)
    chosen = re.search(r"chosen:\s*\(?(\d+)\)?", text)
    if not shown or int(shown.group(1)) != vote:
        out.append(("D-VOTE", f"{who}: `votes:` does not show {agent} ({vote})"))
    if not chosen or int(chosen.group(1)) != vote:
        out.append(("D-VOTE", f"{who}: the ruler's vote is ({vote}); the decision: line chose "
                              + (f"({chosen.group(1)})" if chosen else "nothing")))
    return out


def winner(votes):
    """The option 2 voters chose, else the most_conservative 2 voters named, else None (undecided)."""
    for index in (0, 1):
        picks = [vote[index] for vote in votes]
        shared = sorted({n for n in picks if picks.count(n) >= 2})
        if shared:
            return shared[0]
    return None


class Items(list):
    """`missing` or `merge_blockers`: each entry ends with `[<id>]`, its row in handover.md's table of ids."""

    def add(self, ident, *texts):
        self.extend(f"{text} [{ident}]" for text in texts)


def build(args):
    missing, blockers = Items(), Items()
    missing.add("D-ADD", *args.add)
    journal_text = read_journal(args.journal)
    journal = journal_of(journal_text)                 # _journal.journal_entries, continuation lines included
    receipt = read(args.receipt, "receipt")
    reviewed = args.merged is not None
    if reviewed:
        merged = load_json(args.merged, "merged review result")
        if not isinstance(merged, dict) or "result" not in merged or "reviewers" not in merged:
            raise BadInput(f"{args.merged} is not the output of `check_review.py merge`")
        check_shape(merged, args.merged)
    else:
        # a task blocked or stopped before its review ended has no review-merged.json; the report is
        # NOT DONE by this one item, and nothing below claims a review result it does not have
        merged = {"result": "No result yet", "reviewers": [], "effort": {}, "bound": {}, "needs_human": [],
                  "scores": {}, "reversible_no": []}
        missing.add("D-NO-REVIEW", "no review result: done_check.py ran without --merged (no review-merged.json: the task "
                       "stopped before station 5 ended)")
    if not os.path.isdir(args.ev):
        raise BadInput(f"--ev {args.ev} is not a directory")
    if not re.fullmatch(r"[0-9a-f]{64}", args.fingerprint):
        raise BadInput("--fingerprint takes the 64-character value diff_fingerprint.py prints")
    ignore, not_ignored = {}, []
    for entry in args.ignore_review:
        login, _, reason = entry.partition("=")
        if not login.strip() or not reason.strip() or "/" in login or login.strip().startswith("."):
            raise BadInput(f"--ignore-review takes LOGIN=REASON, not {entry!r}")
        refused = ignore_honoured(args.ev, login.strip())
        if refused:
            not_ignored.append({"login": login.strip(), "reason": reason.strip(), "still_counts": refused})
        else:
            ignore[login.strip().lower()] = reason.strip()
    if args.no_forge is not None:
        if not args.no_forge.strip():
            raise BadInput("--no-forge takes the reason there is no forge or no PR")
        if args.ci_file or args.pr_file:
            raise BadInput("--no-forge goes without --ci-file and --pr-file")
        if any(os.path.exists(os.path.join(args.ev, name)) for name in ("ci-checks.json", "pr-view.json")):
            raise BadInput("the evidence directory holds ci-checks.json or pr-view.json: pass --ci-file and --pr-file")
    elif not (args.ci_file and args.pr_file):
        raise BadInput("pass --ci-file and --pr-file (the saved forge output), or --no-forge REASON")
    production_always = always_areas()
    resolved = args.repo or journal_checkout(args.journal)    # --repo, else the checkout of the journal's .aas/
    config = config_of(args.journal, args.repo)
    args.excluded = allowed_agents(config)            # who may receive the source (antigravity is opt-in)
    receipt_text = read(args.receipt, "receipt")
    head_of = re.search(r"\bhead:\s*([0-9a-f]{7,64})", receipt_text)
    # `continuous_deploy: no` and `trusted_authors:` count only in the .aas/config preflight.py read
    trust_why = config_trust(args.journal, args.repo, args.ev, resolved, receipt_base(receipt_text),
                             head_of.group(1) if head_of else args.head)
    missing.add("D-CONFIG", *config_drift(args.journal, journal_text, args.repo, receipt_base(receipt_text), args.ev))
    relaxed = (preflight_record(args.ev) or {}).get("config_relaxed")
    specs = [text for prefix, text in journal if prefix == "spec"]
    # the seats' check files, and the seats that are the author's provider: stand-ins whatever they say
    seats = merged.get("reviewers") or []
    seat_checks = []
    for seat in seats:
        name = str(seat.get("check_file") or "")
        try:
            loaded = json.loads(read(os.path.join(args.ev, name), "check file")) if name and "/" not in name else None
        except (BadInput, ValueError):
            loaded = None
        if isinstance(loaded, dict):
            seat_checks.append(loaded)
    author_providers, author_unknown = authors(journal, specs, args.ev)
    standins = [] if author_unknown else seat_standins(seat_checks, author_providers)
    any_standin = bool(merged.get("stand_in")) or bool(standins)

    # state
    states = [re.search(r"(?:→|->)\s*([a-z_]+)", text) for prefix, text in journal if prefix == "state"]
    state = states[-1].group(1) if states and states[-1] else None
    if state not in ("review", "done"):
        missing.add("D-STATE", f"state is {state or 'unknown'}, not review or done")

    # needs_human, and the human approvals among them
    nh, unknown_ids, without_id = needs_human_lines(journal)
    for line in nh:
        if WATCH.match(line["text"]):
            blockers.add("M-WATCH", f"post-merge watch handed to a human {line['id']}: {line['text']}")
        elif line["closed_by"] is None:
            missing.add("D-OPEN", f"needs_human open: {line['id']}: {line['text']}")
            if CONSUMER.match(line["text"]):
                blockers.add("M-CONSUMER", f"external consumer not confirmed {line['id']}: {line['text']}")
    reviews_at = [i for i, (prefix, _) in enumerate(journal) if prefix == "review"]
    last_review = reviews_at[-1] if reviews_at else len(journal)
    approvals = approvals_of(journal, nh)          # each approval line, shown in the report's section 7

    def of_kind(kind, more=""):
        return [line for line in nh if re.match(APPROVAL[kind] + more, line["text"], re.I)]

    def approved(kind, more=""):
        return any(line["closed_at"] is not None and line["closed_at"] > last_review for line in of_kind(kind, more))

    for kind in APPROVAL:
        for line in of_kind(kind):
            blockers.add("M-APPROVAL", f"human approval {line['id']}: {line['text']}")
    for pattern in NEVER_AUTO.values():
        for line in nh:
            if re.match(pattern, line["text"], re.I):
                blockers.add("M-HUMAN-STEP", ("install ran package scripts: " if pattern == NEVER_AUTO["install"] else
                                 "a human step on this change ") + f"{line['id']}: {line['text']}")

    if any(prefix == "narrowed" for prefix, _ in journal):
        missing.add("D-NARROWED", "an AC was dropped or narrowed (a narrowed: line)")

    # receipt.json, written by gate_receipt.py with the receipt
    receipt_json_path = os.path.join(os.path.dirname(os.path.abspath(args.receipt)), "receipt.json")
    declared = None
    try:
        receipt_json = json.loads(read(receipt_json_path, "receipt.json"))
    except (BadInput, ValueError):
        receipt_json = None
    if not isinstance(receipt_json, dict):
        missing.add("D-RECEIPT", f"{receipt_json_path} is missing or not JSON: the receipt was not built by gate_receipt.py")
    elif receipt_json.get("receipt_sha256") != sha256(args.receipt):
        missing.add("D-RECEIPT", "receipt.json does not hold the sha256 of this receipt: it was edited, or is of another receipt")
    else:
        declared = receipt_json.get("declared")
    if isinstance(receipt_json, dict):
        missing.add("D-RECEIPT", *sources_changed(receipt_json.get("sources"), args.ev, args.journal))

    # gate
    gate = re.search(r"^GATE (\w+) — mode (scoped|full)", receipt, re.M)
    if not gate:
        raise BadInput(f"{args.receipt} has no `GATE <result> — mode <scoped|full>` line")
    result, mode = gate.groups()
    receipt_tier = re.search(r"^diff:.*\btier:\s*([A-Za-z]+)", receipt, re.M)
    receipt_tier = receipt_tier.group(1) if receipt_tier else None
    one_seat = {"S": TIER_S, "XS": TIER_XS}.get(receipt_tier)
    passed = merged["result"] in PASSING + (ONE_INDEPENDENT,) or (one_seat is not None and merged["result"] == one_seat)
    # locked_files.py prints the tier word `human`; the receipt template writes `human-only tier`. Both are human-only.
    tiers = {"human-only" if tier.startswith("human") else tier
             for tier in re.findall(r"\b(human(?:-only)?|hard|soft)[- ]tier\b", receipt)}
    hard_below = "hard" in tiers and (merged["result"] != "Consensus PASS" or any_standin)
    human_ok, hard_ok = approved("human_only"), approved("hard_lock")
    waiting = WAITING.search(receipt) if result == "BLOCKED" else None
    elsewhere = run_elsewhere(args.ev, nh, journal)
    counts_as_clear = False
    if result == "CLEAR":
        counts_as_clear = True
    elif not waiting:
        missing.add("D-GATE", f"gate is {result}, not CLEAR")
    else:
        # WAIT_AREA: the item stays until every source of the receipt's `waiting:` line has its own closed approval
        # even then the receipt never counts as CLEAR, so the change is never auto-merged
        if "area evidence" in waiting.group(1):
            sources, unreadable = waiting_sources(receipt, args.ev)
            after_gate = max([i for i, (prefix, _) in enumerate(journal) if prefix == "gate"], default=-1)

            def ran_elsewhere(pattern):
                return any(re.match(pattern, line["text"], re.I) and line["closed_at"] is not None
                           and line["at"] > after_gate for line in nh)
            closing = {
                "secrets": lambda t: (rf"run {re.escape(t)} (?:for SECRETS|on the branch)\b",
                                      f"needs_human: run {t} for SECRETS"),
                "sast": lambda t: (rf"run {re.escape(t)} (?:for SAST|on the branch)\b", f"needs_human: run {t} for SAST"),
                "prod": lambda a: (r"run a dependency audit\b" if a == "DEP" else rf"run .+ for {re.escape(a)}\b",
                                   f"needs_human: run <what> for {a}"),
            }
            still = []
            for kind, name in sources:
                if kind == "ui":
                    if not (approved("ui_measure", re.escape(name)) or approved("ui_measures")):
                        still.append(f"ui {name} (`needs_human: measure {name} on <screen> — …` or `UI measures for "
                                     "<screen> — …`, closed after the newest `review:` line)")
                elif not ran_elsewhere(closing[kind](name)[0]):
                    still.append(f"{kind} {name} (`{closing[kind](name)[1]}`, closed after the newest `gate:` line)")
            if unreadable or still:
                missing.add("D-GATE-WAIT", "gate is BLOCKED: evidence that cannot be produced here waits for a human: "
                               + ("; ".join(still) if still else unreadable)
                               + (f" ({unreadable})" if unreadable and still else "")
                               + " — each closed by its id in the approval form")
        if "lock" in waiting.group(1).split():
            if not tiers:
                missing.add("D-GATE-LOCK", "gate is BLOCKED on a lock, but the receipt's `locked files:` line names no tier")
            elif not passed:
                missing.add("D-GATE-LOCK", "gate is BLOCKED: the locked files wait for a review PASS")
            elif ("human-only" in tiers and not human_ok) or (hard_below and not hard_ok):
                pass        # the lock items below say it
            elif waiting.group(1) == "lock":
                counts_as_clear = True
    for rule, where, nid in SEC_OK.findall(receipt):
        line = next((line for line in nh if line["id"] == nid), None)
        # a SEC set-aside has its own form; a GUARD-001 set-aside's line names the rule and the place
        named = re.fullmatch(f"confirm {rule} false positive at\\s" + re.escape(where) + r"\b.*", line["text"], re.I) \
            if line and rule.startswith("SEC") else line and re.search(
                rf"(?<![\w-]){rule}(?![\w-]).*?(?<!\S){re.escape(where)}(?!\d)", line["text"])
        if not line or line["closed_by"] is None or not named:
            missing.add("D-SEC-CONFIRM", f"the receipt's {rule} confirmation of {where} names {nid}, which is not a closed "
                           + (f"`needs_human: confirm {rule} false positive at {where}` line" if rule.startswith("SEC")
                              else f"`needs_human:` line naming {rule} at {where}"))
    receipt_head = re.search(r"\bhead:\s*([0-9a-f]{7,64})", receipt)
    trial = re.search(r"^trial merge of:\s*([0-9a-f]{7,64})", receipt, re.M)
    args.pr_head = (trial or receipt_head).group(1) if (trial or receipt_head) else None   # the verdict's head echo
    if receipt_head and same_commit(receipt_head.group(1), args.head):
        pass
    elif trial and same_commit(trial.group(1), args.head) and mode == "full":
        pass
    else:
        missing.add("D-HEAD", "the gate receipt is not for the head being reported "
                       "(nor a full-mode trial-merge receipt that names it)")
    receipt_diff = re.search(r"^diff:\s*([0-9a-f]{64})", receipt, re.M)
    if not receipt_diff or receipt_diff.group(1) != args.fingerprint:
        missing.add("D-HEAD", "the diff fingerprint on the gate receipt differs from the current one")
    if not (counts_as_clear and mode == "full"):
        blockers.add("M-FULL-CLEAR", "the receipt is not a full-mode CLEAR receipt (of the merged tree when the base has moved)")

    # forge: CI and the PR
    ci_lines = [text for prefix, text in journal if prefix == "CI"]
    changes, checks, pr = [], [], None
    checkout = resolved
    if args.no_forge is not None:
        ci, why_not_shown = "none", f"no forge ({args.no_forge.strip()})"
        blockers.add("M-NO-PR", f"no pull request to merge: {args.no_forge.strip()}")
        repo = checkout = resolved
        remotes = subprocess.run(["git", "-C", repo, "remote"], capture_output=True, text=True) if repo else None
        if remotes is None or remotes.returncode != 0:
            raise BadInput("--no-forge: pass --repo, the checkout, so the script can see whether it has a remote")
        if remotes.stdout.split() and not any(re.match(r"open the pull request\b", line["text"], re.I) for line in nh):
            missing.add("D-NO-PR", f"--no-forge, but the repo has a remote ({', '.join(remotes.stdout.split())}): no "
                           "`needs_human: open the pull request from branch task/<slug>` line")
    else:
        ci, checks = ci_from_file(args.ci_file)
        pr = load_json(args.pr_file, "PR file")
        if not isinstance(pr, dict) or not all(key in pr for key in ("state", "headRefOid", "reviews", "mergeable")):
            raise BadInput(f"{args.pr_file} is not the output of `gh pr view --json "
                           "state,headRefOid,reviews,mergeable,body,comments`")
        if args.repo and subprocess.run(["git", "-C", args.repo, "rev-parse", "--git-dir"],
                                        capture_output=True).returncode != 0:
            raise BadInput(f"--repo {args.repo} is not a git checkout")
        why_not_shown = ("no CI check" if ci == "none" else
                         ci_line_shown(ci_lines[-1] if ci_lines else None, receipt, resolved, checks))
        if not same_commit(str(pr["headRefOid"]), args.head):
            missing.add("D-PR", f"the PR head on the forge is {pr['headRefOid']}, not the head being reported")
        if str(pr["state"]).upper() == "CLOSED":
            missing.add("D-PR", "the PR is closed without a merge")
        if str(pr["state"]).upper() == "OPEN" and str(pr["mergeable"]).upper() != "MERGEABLE":
            blockers.add("M-MERGEABLE", f"the PR is not mergeable as the forge shows it ({pr['mergeable']})")
        changes = open_change_requests(pr, ignore)
        for login in changes:
            missing.add("D-CHANGES", f"an open `changes requested` review by {login} on the PR")
        # the body published on the forge is the body kept as evidence
        body_path = os.path.join(args.ev, "pr-body.md")
        if not isinstance(pr.get("body"), str):
            missing.add("D-PR-BODY", "PR body on the forge not read: save pr-view.json with `gh pr view <n> --json "
                           "state,headRefOid,reviews,mergeable,body,comments` (handover.md, \"When DONE may be written\")")
        elif not os.path.isfile(body_path):
            missing.add("D-PR-BODY", "$EV/pr-body.md is missing: the PR body is kept there (handover.md, \"PR body\")")
        elif not same_body(pr["body"], read(body_path, "PR body")):
            missing.add("D-PR-BODY", "the PR body on the forge (pr-view.json `body`) differs from $EV/pr-body.md: run `gh pr edit "
                           "<n> --body-file \"$EV/pr-body.md\"`, save pr-view.json again, run done_check.py again")
    approvers = approvers_of(config, args.ev)
    missing.add("D-APPROVER", *approver_problems(nh, approvers, trust_why, pr, args.ev, args.head, resolved))
    # on a public repo the visibility read and a clean PII scan come before anything is published
    missing.add("D-PII", *pii_problems(args.ev, args.journal, journal_text, nh, config, args.no_forge is None))
    if why_not_shown:
        blockers.add("M-CI", f"no CI check is shown to run the test suite: {why_not_shown}")
        if mode != "full":
            missing.add("D-CI-SHOWN", f"{why_not_shown}: nothing shows that a CI check runs the test suite, and the receipt is "
                           "scoped: a full-mode CLEAR receipt is needed")
    if ci in ("red", "running"):
        missing.add("D-CI", f"CI: {ci}")

    # review
    plan_facts = approved_plan(args.journal, journal)
    effort_need = effort_needed(receipt_tier, receipt, plan_facts[0])
    for check in seat_checks:
        why = effort_problem(check.get("run_cmdline"), str(check.get("agent") or ""), effort_need) \
            if isinstance(check.get("run_cmdline"), list) else "its check records no `run_cmdline`"
        if why:
            missing.add("D-EFFORT", f"the review of {check.get('agent') or 'a seat'} does not count: {why}")
    if reviewed:
        missing.add("D-MERGED", *merged_unsupported(merged, args.ev, sha256(args.receipt), receipt_tier, standins))
        missing.add("D-SEAT-INPUTS", *seat_inputs(seat_checks, receipt_tier, plan_facts))
        missing.add("D-SEAT-RUN", *seat_runs(seat_checks, journal, args.excluded))
        missing.add("D-SEAT-RUN", *bound_runs(merged, journal, args.excluded))
        # every seat's check, and the merged result, re-run in process from the pinned inputs
        recheck = Recheck(args, journal, plan_facts, receipt_tier, resolved)
        try:
            missing.add("D-RECHECK", *recheck.items)
            if len(seat_checks) != len(merged.get("reviewers") or []):
                missing.add("D-RECHECK", f"{RECHECK}a seat of review-merged.json has no readable check file in $EV")
            for check in seat_checks:
                missing.add("D-RECHECK", *recheck.seat(check))
            missing.add("D-RECHECK", *recheck.merge(merged, journal))
            missing.add("D-REQUEST-CHANGED", *list(dict.fromkeys(recheck.changed_after(seat_checks))))  # the request changed after review
        finally:
            recheck.done()
    if merged["result"] == "PASS after adjudication" and len(seat_checks) == 2:
        missing.add("D-ADJUDICATION", *adjudication_holds(seat_checks, merged, args.ev, receipt))
    # every seat against the author: a seat of the author's provider is a stand-in
    priority = re.search(r"\bpriority=(P\d)\b", specs[-1]) if specs else None
    strict = [why for why, holds in ((f"tier {receipt_tier}", receipt_tier in ("XS", "L")),
                                     ("priority P0", bool(priority and priority.group(1) == "P0")),
                                     ("standin: deny", config.get("standin", "").strip().lower() == "deny")) if holds]
    if author_unknown:
        missing.add("D-AUTHOR", f"the review seats cannot be checked against the author: {author_unknown}")
    for agent in standins:
        blockers.add("M-STANDIN", f"a stand-in was seated: {agent} is the author's provider ({PROVIDER_OF[agent]})")
        if strict:
            missing.add("D-STANDIN", f"a stand-in sat ({agent} is the author's provider, {PROVIDER_OF[agent]}), and "
                           f"{' and '.join(strict)} allows none (reviewers.md, \"The stand-in\")")
    # a merge needs two independent reviewers whose provider differs from the author's; with the default
    # providers that takes `web_search_ok: antigravity` (handover.md, line 3)
    independent = sorted({PROVIDER_OF[a] for a in PROVIDER_OF if a not in args.excluded}
                         - set(author_providers or ()))
    if not author_unknown and len(independent) < 2:
        why = ("web_search_ok not set" if "antigravity" in args.excluded
               and "web_search_ok" in args.excluded["antigravity"] else
               "providers in .aas/config" if any("providers" in w for w in args.excluded.values())
               else "the author's provider")
        blockers.add("M-ONE-PROVIDER", f"one independent provider ({why}): a human clicks merge")
    # an adopted PR's code ran here only with its author trusted, or a human's approval first
    missing.add("D-ADOPTED", *adopted_pr(args.journal, journal, args.ev, config if trust_why is None else
                          {k: v for k, v in config.items() if k != "trusted_authors"}, resolved,
                          os.path.dirname(os.path.abspath(args.receipt))))
    # the task's own commits carry `Task: <slug>` and none is unfinished work
    slug = re.sub(r"\.md$", "", os.path.basename(args.journal))
    spec_branch = re.search(r"\bbase=(\S+)", specs[-1]) if specs else None
    missing.add("D-COMMITS", *commit_hygiene(resolved, receipt_base(receipt), args.head, slug,
                              adopted_head(args.journal, args.ev, journal_checkout(args.journal) or resolved),
                              spec_branch.group(1) if spec_branch else None))
    # above tier XS the evidence bundle's pieces 1 to 8 are in $EV/bundle/ by closing step 1
    missing.add("D-BUNDLE", *bundle_missing(args.ev, receipt_tier, glob.glob(os.path.join(glob.escape(args.ev), "vote-Q*")),
                              glob.glob(os.path.join(glob.escape(args.ev), "proof", "*.png"))))
    # plan.md external_consumers: each consumer of a published contract needs its own confirmation line
    consumers = plan_facts[0].get("external_consumers") if isinstance(plan_facts[0], dict) else None
    for entry in consumers if isinstance(consumers, list) else []:
        if not isinstance(entry, dict):
            continue
        want = f"confirm consumer {entry.get('consumer')} of {entry.get('contract')}"
        if not any(line["text"].lower().startswith(want.lower()) for line in nh):
            blockers.add("M-CONSUMER", f"external consumer not confirmed: no `needs_human: {want}` line (plan.md external_consumers)")
    for tier, label in (("S", TIER_S), ("XS", TIER_XS)):
        if merged["result"] == label and receipt_tier != tier:
            missing.add("D-TIER", f"a tier {tier} review (one reviewer, no scores), but the receipt's `diff:` line "
                           + (f"says `tier: {receipt_tier}`" if receipt_tier else "carries no `tier:`")
                           + ": the full review is needed")
    if receipt_tier == "XS":
        blockers.add("M-TIER", "tier XS")
        # a tier XS reviewer that found the plan's test does not tell right from wrong sends the task
        # back to station 1 as tier M: no XS review after it counts
        # every `call: review` answer of the journal has its check file in $EV (a PLAN-TEST answer whose
        # check file was never written, or deleted, hid it); an answer with no text says nothing
        for prefix, text in journal:
            words = text.split() if prefix == "call" else []
            answer = next((w for w in words[4:] if "=" not in w), None) if words[:1] == ["review"] else None
            if not answer:
                continue
            stem = re.sub(r"\.out$", "", os.path.basename(answer))
            run = re.search(r"(?:^|\s)run=(\S+)", text)
            said = any(os.path.isfile(f) and raw(f).strip() for f in
                       [os.path.join(args.ev, os.path.basename(answer)), answer]
                       + ([os.path.join(run.group(1), "out.log")] if run else []))
            if said and not os.path.isfile(os.path.join(args.ev, stem + ".check.json")):
                missing.add("D-XS-PLAN-TEST", f"tier XS: the review answer {os.path.basename(answer)} has no check file "
                               f"$EV/{stem}.check.json (check_review.py check): its PLAN-TEST cannot be read")
        for path in sorted(glob.glob(os.path.join(args.ev, "*.check.json"))):
            try:
                seen = json.loads(read(path, "check file"))
            except (BadInput, ValueError):
                missing.add("D-XS-PLAN-TEST", f"tier XS: {os.path.basename(path)} is not readable JSON: its PLAN-TEST cannot be read")
                continue
            if isinstance(seen, dict) and str(seen.get("tier") or "") == "XS" and (
                    "PLAN-TEST" in (seen.get("blocking_yes") or [])
                    or any(isinstance(f, dict) and "PLAN-TEST" in (f.get("id"), f.get("category"))
                           for f in seen.get("findings_verified") or [])):
                missing.add("D-XS-PLAN-TEST", f"a tier XS reviewer found PLAN-TEST ({os.path.basename(path)}): the task goes back to "
                               "station 1 as tier M (SKILL.md, tier table)")
        # tier XS stages receipt, oracle, mutants and the review checks for its evidence branch
        missing.add("D-XS-EVIDENCE", *xs_evidence_missing(args.ev, args.receipt, [str(seat.get("check_file") or "") for seat in seats]))
        # the PR body carries the receipt's sha256 and the decision lines (the record beside the evidence branch)
        if args.no_forge is None:
            body_path = os.path.join(args.ev, "pr-body.md")
            body = read(body_path, "PR body") if os.path.isfile(body_path) else ""
            if sha256(args.receipt) not in body:
                missing.add("D-XS-BODY", "tier XS: $EV/pr-body.md does not carry `receipt_sha256: <sha256 of the receipt>` "
                               "(the PR body carries it beside the evidence branch aas-evidence/<slug>)")
            for prefix, text in journal:
                if prefix == "decision" and " ".join(text.split()) not in " ".join(body.split()):
                    missing.add("D-XS-BODY", f"tier XS: $EV/pr-body.md does not carry the decision line `decision: {text[:80]}`")
    if receipt_tier == "S":
        blockers.add("M-TIER", "tier S")                     # `Ready to merge — tier S: a human clicks merge`
    if one_seat:
        # the entry names the seat's result only when the merged result is that PASS
        blockers.add("M-ONE-REVIEWER", f"one reviewer: {one_seat}" if merged["result"] == one_seat else
                        f"one reviewer (tier {receipt_tier}): no PASS yet ({merged['result']})")
        if reviewed and merged["result"] != one_seat and merged["result"] not in PASSING:
            missing.add("D-RESULT", f"merged review result is {merged['result']}")
        if receipt_tier == "XS" and merged.get("stand_in"):
            missing.add("D-STANDIN", "tier XS needs one independent reviewer, and a stand-in sat")
    else:
        if merged["result"] == ONE_INDEPENDENT:
            blockers.add("M-ONE-REVIEWER", "one reviewer: " + ONE_INDEPENDENT)
            if not (approved("one_reviewer") or approved("callers") and not any_standin):     # a stand-in -> the diff
                who = (seats[0].get("agent") if seats else None) or "one reviewer"
                missing.add("D-ONE-REVIEWER", f"only one independent reviewer ({who}) reviewed the diff: a human reviews it on the PR "
                               "and closes `needs_human: review the diff — only …` by its id")
        elif merged["result"] not in PASSING:
            drift = [str(q) for q in merged.get("needs_human") or [] if str(q).startswith(SPEC_DRIFT_ASK)]
            if reviewed and drift and merged["result"] == "REWORK":     # review.md section 11: a stop, not a rework
                missing.add("D-RESULT", f"merged review result is REWORK on a SPEC-DRIFT after the one re-plan: write "
                                        f"`needs_human: {drift[0]}` and stop (state: blocked)")
            elif reviewed:
                missing.add("D-RESULT", f"merged review result is {merged['result']}")
        elif any_standin:                      # a stand-in sat beside one independent reviewer
            blockers.add("M-ONE-REVIEWER", "one reviewer: " + ONE_INDEPENDENT + " (a stand-in sat)")
            if not approved("one_reviewer"):
                missing.add("D-ONE-REVIEWER", "a stand-in sat, so only one independent reviewer reviewed the diff: a human reviews it "
                               "on the PR and closes `needs_human: review the diff — only …` by its id")
        providers = {str(seat.get("provider") or "").lower() for seat in seats}
        if reviewed and merged["result"] != ONE_INDEPENDENT and (len(seats) < 2 or len(providers) < 2
                                                                 or "" in providers):
            missing.add("D-SEATS", "fewer than 2 review seats, or both seats from the same provider")
        scores = merged.get("scores") or {}
        effective = merged.get("effective")
        if not reviewed:
            pass
        elif not isinstance(effective, int) or len(scores) != 7:
            missing.add("D-SCORE", "the score of the merged result is missing")
        elif effective < 95 or min(scores.values()) < 90:
            missing.add("D-SCORE", f"score: effective {effective}, lowest standard {min(scores.values())} (needs 95 and 90)")
    asked = merged.get("needs_human") or []
    if not isinstance(asked, list):
        raise BadInput(f"{args.merged}: `needs_human` is not a list")
    for what in map(str, asked):
        blockers.add("M-REVIEW-ASKS", f"the review asks a human: {what}")
        head = what.split(" — ")[0].strip()
        if not any(line["text"].startswith(head) and line["closed_at"] is not None and line["closed_at"] > last_review
                   for line in nh):
            missing.add("D-REVIEW-ASKS", f"the merged review asks a human: a `needs_human: {head} …` line, closed by its id")
    if merged.get("stand_in"):
        blockers.add("M-STANDIN", "a stand-in was seated (same_account)")
    effort = merged.get("effort")
    if not isinstance(effort, dict):
        blockers.add("M-EFFORT", "the merged result records no reviewer `effort`")
    else:
        for seat, value in sorted(effort.items()):
            if str(value).lower() == "low":
                blockers.add("M-EFFORT", f"reviewer effort low (retry): {seat}")
                # an answer at effort low is a transport failure, never a review seat; only
                # a human's review of the diff (`needs_human: review the diff — …`, approved after the review) ends it
                if not any(re.match(r"review the diff\b", line["text"], re.I) and line["closed_at"] is not None
                           and line["closed_at"] > last_review and s1_predicate("is_approval")(line["closed_by"])
                           for line in nh):
                    missing.add("D-EFFORT-LOW", f"the review seat {seat} answered at effort low: a transport failure, not a seat; "
                                   "retry the other provider, else `needs_human: review the diff — grok answered only "
                                   "at low effort` (reviewers.md)")
    reversible_no = merged.get("reversible_no") or []
    for question in (reversible_no if isinstance(reversible_no, list) else [reversible_no]):
        blockers.add("M-IRREVERSIBLE", f"big decision {question} is not reversible (a reviewer's REVERSIBLE yes)")
    if reviewed and (merged.get("diff") != args.fingerprint or not same_commit(merged.get("head"), args.head)):
        missing.add("D-BINDING", "the merged review result is not bound to the current head and diff fingerprint")
    newest = {}
    for prefix, text in journal:
        if prefix == "review":
            parts = text.split()
            found = re.search(r"\bdiff=([0-9a-f]{64})", text)
            if parts:                          # `<agent>` or a stand-in's `<agent>(stand-in)`
                newest[re.sub(r"\(stand-in\)$", "", parts[0].lower())] = found.group(1) if found else None
    for seat in seats:
        name = str(seat.get("agent") or "").lower()
        if newest.get(name) != args.fingerprint:
            missing.add("D-BINDING", f"the newest review: line of {seat.get('agent') or 'a reviewer'} does not carry the current diff fingerprint")

    # the files behind the lines
    def need(name, what, digest=None):
        path = os.path.join(args.ev, name) if name else None
        if not name or not os.path.isfile(path):
            missing.add("D-FILES", f"{what} is not in the evidence directory ({name or 'no name'})")
        elif digest and sha256(path) != digest:
            missing.add("D-FILES", f"{what} {name} does not match its recorded sha256")

    for seat in seats:
        need(seat.get("answer_file"), f"the answer file of {seat.get('agent')}", seat.get("answer_sha256"))
        if seat.get("images_answer_file") or seat.get("images_answer_sha256"):
            need(seat.get("images_answer_file"), f"the image-only answer file of {seat.get('agent')}",
                 seat.get("images_answer_sha256") or "missing")
        need(seat.get("check_file"), f"the check_review.py output for {seat.get('agent')}")
    bound = merged.get("bound") or {}
    if not isinstance(bound, dict):
        raise BadInput(f"{args.merged}: `bound` is not an object")
    for name, digest in sorted(bound.items()):
        need(name if os.path.basename(name) == name else None, "a bound adjudication or rebuttal answer",
             str(digest or "missing"))
    for name in merged.get("adjudication_files") or []:
        if name not in bound:
            missing.add("D-FILES", f"the adjudication or rebuttal answer {name} is not bound to its run (`bound` of the merged result)")
    mech_path = os.path.join(args.ev, "mech-score.json")
    if not reviewed or receipt_tier in ("XS", "S"):
        pass                    # tiers XS and S compute no `effective` (review.md §9): no mechanical score is read
    elif not os.path.isfile(mech_path):
        missing.add("D-MECH", "mech-score.json (the mech_score.py output) is not in the evidence directory")
    else:
        try:
            mech = json.loads(read(mech_path, "mechanical score"))
        except ValueError:
            mech = {}
        if not isinstance(mech, dict) or not mech.get("computed") or mech.get("mechanical") != merged.get("mechanical"):
            missing.add("D-MECH", "mech-score.json does not match the mechanical score of the merged result")

    # UI images, locks
    true_viewers = [c for c in seat_checks if c.get("ui_visual") == "viewed" and not c.get("stand_in")
                    and agent_of(c.get("agent")) not in standins]       # a stand-in is no independent viewer
    if (merged.get("ui_images_viewed_by") == "none" or (merged.get("ui_images_viewed_by") not in (None, "not applicable")
                                                         and not true_viewers)) and not approved("ui_images"):
        missing.add("D-UI-IMAGES", "UI proof images were viewed by no independent reviewer: a human views them and closes "
                       "`needs_human: view the proof images …` by its id")
    if ("human-only" in tiers or "awaiting human approval" in receipt) and not human_ok:
        missing.add("D-LOCK", "a human-only locked file awaits human approval on the PR "
                       "(`needs_human: approve the diff of …`, closed by its id)")
    if hard_below and not hard_ok:
        missing.add("D-LOCK", "a hard-tier locked file needs a consensus PASS of two independent reviewers; a human approves "
                       "the locked-file diff on the PR (`needs_human: approve the locked-file diff …`, closed by its id)")

    # risk areas on the receipt
    areas_line = re.search(r"^risk areas:\s*(.*)$", receipt, re.M)
    areas = sorted(set(re.findall(r"\b[A-Z]+\b", areas_line.group(1))) & AREAS) if areas_line else []
    if not areas_line:
        missing.add("D-AREA-RUN", "the receipt has no `risk areas:` line")
    for area in areas:
        numbered = area_logs(args.ev, area)
        unavailable = os.path.isfile(os.path.join(args.ev, f"prod-{area}-unavailable.log"))
        # Every area on the receipt needs its run (production.md §2); UI's evidence is the receipt's measures line.
        if area != "UI" and not numbered and not unavailable:
            missing.add("D-AREA-RUN", f"area {area} is on the receipt and " + ("always requires a run" if area in production_always
                                                                     else "needs its run") +
                           f" (production.md §2): no {AREA_LOG.get(area, f'prod-{area}-<n>.log')} or "
                           f"prod-{area}-unavailable.log in the evidence directory")
        if area in NO_AUTO_MERGE_AREAS:
            blockers.add("M-AREA", f"area {area} (production.md §4)")
    reasons = re.search(r"^tier reasons:(.*)$", receipt, re.M)
    promoted = sorted(set(PROMOTED.findall(reasons.group(1) if reasons else "")))
    for area in promoted:
        blockers.add("M-AREA", f"area {area}, promoted by the plan (production.md §4)")
    # DEP: the scanner's parsed log and the licence check (gate.md), and a new dependency or major bump (I3)
    missing.add("D-DEP", *dep_problems(args.ev, receipt_json, "DEP" in areas, nh))
    new_deps = receipt_json.get("new_deps") if isinstance(receipt_json, dict) else None
    if isinstance(new_deps, list) and new_deps:
        listed = "; ".join(map(str, new_deps))
        blockers.add("M-DEP", f"new dependency or major bump: {listed[:200]}: a human merges")
        if not any(DEP_ASKED.match(line["text"]) for line in nh):
            missing.add("D-APPROVER", f"no `needs_human: approve dependency change: {listed[:120]}` line — "
                                      f"{FORGE_APPROVAL}")
    for ask in handover_asks(receipt_json, nh):
        missing.add("D-APPROVER", f"the receipt hands `{ask[:120]}` to a human, and no journal line says it — "
                                  f"{FORGE_APPROVAL}")
    for line in nh:
        if LICENCE_ASKED.match(line["text"]):
            blockers.add("M-HUMAN-STEP", f"a human step on this change {line['id']}: {line['text']}")
    blockers.add("M-RISK", *merge_risk(receipt))
    # a migration rehearsed on fewer rows than data_rehearsal_rows says nothing of the production lock
    if NOT_AT_VOLUME.search(receipt) and not any(b.startswith("merge risk DATA: cannot tell") for b in blockers):
        blockers.add("M-RISK", "merge risk DATA: cannot tell (lock: not measured at production volume): a human merges")
    # a store critical the scoped diff does not touch is no gate BLOCK, but never auto-merged, and a
    # human takes it on as its own task (`needs_human: fix pre-existing store issue <id> in its own task`)
    for found in STORE_PRE.finditer(receipt):
        # each id as gate_receipt.py prints it, `<CODE> <path>:<line>`, joined by `, `
        ids = list(dict.fromkeys(i.strip() for i in re.split(r",\s+", found.group(1).strip()) if i.strip()))
        blockers.add("M-STORE-PRE", f"store: pre-existing critical (not this diff): {', '.join(ids)[:200]}: a human merges")
        unread = [i for i in ids if not STORE_ID.match(i)]
        if not ids or unread:
            missing.add("D-STORE-PRE", f"store: the receipt's pre-existing critical line names no store_check id "
                           f"(`{(', '.join(unread) or found.group(1).strip())[:80]}`): gate again")
        for sid in ids:
            if sid not in unread and not any(
                    re.match(rf"fix pre-existing store issue {re.escape(sid)} in its own task(?:\s|$)", line["text"])
                    for line in nh):
                missing.add("D-STORE-PRE", f"store: pre-existing critical {sid} (not this diff): no `needs_human: fix pre-existing "
                               f"store issue {sid} in its own task` line hands it to a human (store.md, gate.md)")
    # the areas whose change a human watches after the merge, DATA only when promoted
    watched = sorted((set(areas) & set(WATCH_AREAS)) | ({"DATA"} & set(promoted) & set(areas)))
    for_human, _foreign, unreadable = selfcheck_for_human(args.ev)        # a request sentence for the human
    if unreadable:
        blockers.add("M-FOR-HUMAN", f"for the human: {unreadable}: a human merges")
    for entry in for_human:
        sentence = str(entry.get("sentence") if isinstance(entry, dict) else entry)
        blockers.add("M-FOR-HUMAN", f'for the human: "{sentence[:80]}": a human merges')
    if re.search(r"^\W*PERF: indicative\b", receipt, re.M):
        blockers.add("M-PERF", "PERF: indicative (production.md §5)")
    watches = [line for line in nh if WATCH.match(line["text"]) and line["closed_by"] is None]   # the open hand-over
    if watched and watches and not any(WATCH_ABORT.search(line["text"]) for line in watches):
        # the watch is handed over with the threshold that stops it (production.md §5)
        missing.add("D-WATCH", f"the post-merge watch line ({', '.join(line['id'] for line in watches)}) names no threshold: "
                       "write it as `needs_human: post-merge watch of <signals> for <duration> — abort when <metric> "
                       "<threshold>`, the threshold of `abort when:` in the PR body's `## Operations` section")
    if watched and not any(WATCH.match(line["text"]) for line in nh):
        missing.add("D-WATCH", f"area {' and '.join(watched)}: no `needs_human: post-merge watch "
                       "of <signals> for <duration>` line hands the watch after the merge to a human")
    for area, done_elsewhere in sorted(elsewhere.items()):
        if area_logs(args.ev, area):
            continue
        blockers.add("M-ELSEWHERE", f"area {area}: the required run could not be done here (prod-{area}-unavailable.log)"
                        + (f"; a human ran it elsewhere ({done_elsewhere['id']})" if done_elsewhere else ""))
        if not done_elsewhere:
            missing.add("D-ELSEWHERE", f"area {area}: the required run could not be done here (prod-{area}-unavailable.log), and "
                           f"no closed `needs_human: run <what> for {area}` line written after the newest `gate:` line")
    if "PERF" in areas:
        body = os.path.join(args.ev, "pr-body.md")
        if not os.path.isfile(body) or not re.search(r"^\W*load test:\s*\S", read(body, "PR body"), re.M | re.I):
            missing.add("D-LOAD-TEST", "area PERF: section 5 of $EV/pr-body.md has no `load test: <what> — <where>` line naming "
                           "the production-like load test still to run")
        # the load test is a human's to run before the merge; the PR's sentence never clears it
        asked = [line for line in nh if LOAD_TEST_ASKED.match(line["text"])]
        after_gate = max([i for i, (prefix, _) in enumerate(journal) if prefix == "gate"], default=-1)
        approval = s1_predicate("is_approval")
        ran = [line for line in asked if line["closed_at"] is not None and line["closed_at"] > after_gate
               and approval(line["closed_by"])]
        if not asked:
            missing.add("D-LOAD-TEST", "area PERF: no `needs_human: run load test <what> — <where>` line: the production-like "
                           "load test is a human's to run (production.md §5)")
        if not ran:
            blockers.add("M-LOAD-TEST", "load test not run" + (f" ({', '.join(line['id'] for line in asked)}: closed in the "
                                                   "approval form after the newest `gate:` line ends it)"
                                                   if asked else ""))
    # the labelled lines of the PR body's `## Operations` section; an `unknown` DATA value is a
    # merge risk nobody can tell, so a human merges
    labels = {}
    for area, wanted in (("ROLLOUT", OPS_ROLLOUT), ("OBS", OPS_ROLLOUT), ("DATA", OPS_DATA), ("PERF", OPS_SLO),
                         ("RELY", OPS_SLO), ("ROLLOUT", OPS_SLO)):
        for label in wanted if area in areas else ():
            if area not in labels.setdefault(label, []):
                labels[label].append(area)
    if labels:
        body = os.path.join(args.ev, "pr-body.md")
        ops = operations_section(read(body, "PR body")) if os.path.isfile(body) else None
        for label, need in labels.items():
            value = re.search(rf"^\W*{re.escape(label)}:[ \t]*(\S.*?)\s*$", ops or "", re.M | re.I)
            said = value.group(1).strip() if value else ""
            empty = not said or OPS_PLACEHOLDER.match(said)
            unsure = bool(said) and OPS_UNSURE.match(said)
            if empty or unsure and label not in OPS_DATA:
                missing.add("D-OPS", f"area {' and '.join(need)}: the `## Operations` section of $EV/pr-body.md has no "
                               f"`{label}:` line with a real value" + (f" (`{said[:40]}`)" if said else "")
                               + " (handover.md, \"PR body\")")
            if label in OPS_DATA and said and (empty or unsure):
                blockers.add("M-RISK", f"merge risk DATA: cannot tell ({label}: {said[:80]}): a human merges")
    if "UI" in areas:
        measured = re.search(r"^ui measures:(.*)$", receipt, re.M)
        named = re.findall(r"([a-z-]+)=(\S*)", measured.group(1)) if measured else []
        values = dict(named)
        for item in UI_MEASURES + UI_MEASURES_OPTIONAL:
            if sum(1 for key, _ in named if key == item) > 1:
                values[item] = "(given twice)"
        for item in UI_MEASURES + tuple(i for i in UI_MEASURES_OPTIONAL if i in values):
            if values.get(item) != "ok" and not (approved("ui_measure", re.escape(item)) or approved("ui_measures")):
                missing.add("D-UI-MEASURE", f"area UI: the receipt's `ui measures:` line gives {item}="
                               f"{values.get(item, '(absent)')}, not ok (ui.md §3), and no closed "
                               f"`needs_human: measure {item} …` or `needs_human: UI measures for …`")
    # a store build whose diff touches sign-in needs the store reviewer's demo account (a human's)
    store = re.search(r"^store:(?![ \t]*pre-existing critical\b)[ \t]*(.*)$", receipt, re.M)   # its own line
    if (store and not store.group(1).strip().lower().startswith("not applicable")) or STORE_PRE.search(receipt):
        base_sha, head_sha = receipt_base(receipt), (receipt_head.group(1) if receipt_head else args.head)
        sign_in, unreadable = touches_sign_in(resolved, base_sha, head_sha)
        demo = [line for line in nh if DEMO_ASKED.match(line["text"])]
        if unreadable:
            missing.add("D-STORE-DEMO", f"store: whether the diff touches sign-in cannot be read ({unreadable})")
        elif sign_in and not demo:
            missing.add("D-STORE-DEMO", f"store: the diff touches sign-in ({sign_in}) and no `needs_human: provide a store demo "
                           "account — <where the store reviewer finds it>` line (store.md; the account lives in the "
                           "store console, never in the diff)")
        # only a human's approval clears it, as the load test: a demo line closed in the approval
        # form (build_prompt.is_approval) after the newest `gate:` line; the agent's own words never do
        gate_at = max([i for i, (prefix, _) in enumerate(journal) if prefix == "gate"], default=-1)
        given = s1_predicate("is_approval")
        if (sign_in or unreadable) and not any(at > gate_at and given(closing)
                                               for line in demo for at, closing in line["closings"]):
            blockers.add("M-STORE-DEMO", "store demo account not provided" + (f" ({', '.join(l['id'] for l in demo)}: closed in "
                                                                  "the approval form after the newest `gate:` line "
                                                                  "ends it)" if demo else ""))
    deploy = re.search(r"\bcontinuous_deploy=(yes|no)\b", specs[-1]) if specs else None
    if not deploy or deploy.group(1) == "yes":
        blockers.add("M-DEPLOY", "the base deploys continuously" if deploy else
                        "continuous_deploy is not recorded on the newest spec: line (undecided counts as yes)")
    else:
        why = deploy_unconfirmed(specs[-1], receipt, checkout, config, trust_why)
        if why:
            blockers.add("M-DEPLOY", f"continuous_deploy unconfirmed: {why}")

    # decisions and votes
    vote_selfs = {}
    for i, (prefix, text) in enumerate(journal):
        parts = text.split()
        if prefix == "vote_self" and len(parts) >= 3 and re.fullmatch(r"Q\d+", parts[0]):
            vote_selfs.setdefault(parts[0], []).append((i, parts[1].lower(), parts[2].strip("()")))
    files = {}      # (Q<n>, round, agent) -> path; a re-asked answer (-retry) replaces the first
    for path in sorted(glob.glob(os.path.join(args.ev, "vote-Q*"))):
        found = VOTE_FILE.match(os.path.basename(path))
        key = (found.group(1), int(found.group(2)), found.group(3).lower()) if found else None
        if found and found.group(4) != "-discarded" and (key not in files or found.group(4)):
            files[key] = path
    in_round = {}
    for path in sorted(glob.glob(os.path.join(args.ev, "plan-check-w*-r*-*.json"))):
        # every plan-check seat, counted or not, sent the plan and the source to its agent: the config must allow it
        named = re.match(r"^plan-check-w\d+-r\d+-(.+?)(?:-retry\d*)?\.json$", os.path.basename(path))
        try:
            seat = json.loads(read(path, "plan check"))
        except (BadInput, ValueError):
            seat = None
        for who in {agent_of(str(w)) for w in ((seat or {}).get("agent") if isinstance(seat, dict) else None,
                                                 named.group(1) if named else None) if w}:
            refused = not_allowed(who, args.excluded)
            if refused:
                missing.add("D-PLAN-SEAT", f"plan-check seat {os.path.basename(path)}: {refused}")
        try:
            check = json.loads(read(path, "plan check"))
            answer = os.path.join(args.ev, os.path.basename(str(check.get("answer_file") or "")))
            if (check.get("tool") != "check_plan.py check" or check.get("stand_in") is not False
                    or check.get("verdict") not in ("CONVERGED", "REVISE", "NEEDS_DECISION")
                    or not os.path.isfile(answer) or sha256(answer) != check.get("answer_sha256")):
                continue
            raised = {m.group(1) for q in check.get("raised_questions") or [] if isinstance(q, str)
                      for m in [re.match(r"\s*(Q\d+)\s*:", q)] if m}
            for vote in check.get("votes") or []:
                if isinstance(vote, dict) and vote.get("counts") is True and isinstance(check.get("agent"), str):
                    in_round.setdefault(str(vote.get("question")), []).append(
                        (check["agent"].lower(), answer, vote.get("vote"), vote.get("most_conservative"),
                         str(vote.get("question")) in raised, check.get("prompt_sha256")))
        except (BadInput, ValueError, AttributeError):
            continue
    # a PLAN sent with a vote is the approved plan or a draft a challenger checked (by sha256)
    plans = {m.group(1) for prefix, text in journal if prefix == "plan_approved"
             for m in [re.search(r"\bsha256=([0-9a-f]{64})\b", text)] if m}
    for path in glob.glob(os.path.join(glob.escape(args.ev), "plan-check-w*-r*-*.json")):
        try:
            plans.add(str(json.loads(read(path, "plan check")).get("plan_sha256")))
        except (BadInput, ValueError, AttributeError):
            continue
    decided = set()
    for at, (prefix, text) in enumerate(journal):
        if prefix != "decision":
            continue
        fields = text.split("|")
        if re.search(r"reversible:\s*no\b", text, re.I):
            blockers.add("M-IRREVERSIBLE", f"an irreversible decision: {fields[0].strip()}")
        # a decision that changes what the user sees or an AC is the human's to merge, voted or not;
        # a field that is missing, given twice or not exactly y|n cannot be told from y (fail closed)
        for field in ("user_visible", "changes_ac"):
            values = [v.rstrip(",;").lower() for v in re.findall(rf"(?<![\w-]){field}=([^\s|]*)", text)]
            if values != ["n"]:
                blockers.add("M-DECISION", f"a decision with {field}=" + (values[0] if len(values) == 1 else
                                                               "missing" if not values else "given twice")
                                + f": {fields[0].strip()[:80]}: a human merges")
        reasons = big_reasons(text)
        reads_big = [why for why in reasons if why != "class big"]
        ruling = RULING.match(fields[0])
        if ruling and re.search(r"(?<![\w-])class\s*[:=]\s*small\b", text, re.I) \
                and not set(reasons) - {what for what, _ in BIG_TEXT}:
            # a cross-challenger ruling (plan.md §7): one ruler's vote, no vote_self:, its own form; its question
            # quotes the issue, so BIG_TEXT does not make it big
            decided.add(ruling.group(1))
            for ident, why in ruling_problems(ruling.group(1), text, fields, files, vote_selfs, author_providers,
                                              lambda path, agent: vote_checked(path, agent, journal, args.excluded,
                                                                               journal_text, ruling.group(1), plans,
                                                                               effort_need)):
                missing.add(ident, why)
            continue
        if not reasons:
            continue
        question = re.search(r"\bQ\d+\b", fields[0])
        if not question:
            missing.add("D-DECISION", "a big decision: line has no question id (Q<n>)")
            continue
        name = question.group(0)
        who = f"big decision {name}" + ("" if "class big" in reasons else
                                         f" (it reads as big: {', '.join(reads_big)})")
        decided.add(name)
        own = vote_selfs.get(name, [])
        if not own:
            missing.add("D-DECISION", f"{who} has no vote_self: line written before the votes")
            continue
        if len(own) > 2:
            missing.add("D-DECISION", f"{who} has {len(own)} vote_self: lines; one re-vote is allowed")
        for k, (i, _, _) in enumerate(own, 1):
            calls = [j for j, (p, t) in enumerate(journal) if p == "call" and f"vote-{name}-" in t and f"-r{k}-" in t]
            if calls and calls[0] < i:
                missing.add("D-DECISION", f"{who}: a call of vote round {k} comes before its vote_self: line")
        if own[-1][0] > at:
            missing.add("D-DECISION", f"{who}: the decision: line comes before the vote_self: line")
        author, option, rnd = own[-1][1], own[-1][2], len(own)
        options = {int(n) for f in fields if re.match(r"\s*options\s*:", f, re.I) for n in re.findall(r"\((\d+)\)", f)}
        votes_field = " ".join(f for f in fields if re.match(r"\s*votes\s*:", f, re.I))
        counted, failed = {}, set()
        mine = files.get((name, rnd, author))
        if not mine:
            missing.add("D-VOTE", f"{who} has no vote file of {author} for vote round {rnd}")
        else:
            vote, conservative = vote_in(mine, name, options)
            if vote is None or str(vote) != option:
                missing.add("D-VOTE", f"{who}: your vote file {os.path.basename(mine)} does not hold the vote "
                               f"({option}) of your vote_self: line" + (f": {conservative}" if vote is None else ""))
            else:
                counted[author] = (vote, conservative)
        for (q, r, agent), path in sorted(files.items()):
            if q != name or r != rnd or agent == author:
                continue
            why = "; ".join(vote_checked(path, agent, journal, args.excluded, journal_text, name, plans, effort_need))
            vote, conservative = (None, None) if why else vote_in(path, name, options)
            if why:
                missing.add("D-VOTE", f"{who}: the vote of {agent} does not count: {why}")
            elif vote is None:
                failed.add(agent)       # a vote that is not a vote is missing, with its reason on file
            else:
                counted[agent] = (vote, conservative)
        for agent, answer, vote, conservative, raised, digest in in_round.get(name, []):
            calls = [j for j, (p, t) in enumerate(journal) if p == "call" and names(os.path.basename(answer), t)]
            early = bool(calls) and calls[0] < own[0][0]
            # The challenger that raised Q<n> in its answer was called before any vote_self: Q<n> could exist: its
            # own in-round vote is exempt from the order, for the first vote round only; no other call is.
            if early and not raised:
                missing.add("D-VOTE", f"{who}: the in-round vote of {agent} was called before its vote_self: line")
            elif (calls and calls[0] < at and agent != author and agent not in counted
                  and ((early and len(own) == 1) or own[-1][0] < calls[0])):
                why, run = vote_run(answer, agent, journal, args.excluded)
                why += [w for w in [run and prompt_bound(run, digest, "check_plan.py check")] if w]
                why += [w for w in [run and effort_problem(read_run(run)[2], agent, effort_need)] if w]
                why = "; ".join(why)
                if why:
                    missing.add("D-VOTE", f"{who}: the in-round vote of {agent} does not count: {why}")
                elif vote in options and conservative in options:
                    counted[agent] = (vote, conservative)
                else:
                    failed.add(agent)
        others = set(counted) - {author}
        if len(others) == 1:
            # a reviewer_down: line excuses the missing third vote only when no reviewer_up: of that agent
            # follows it before the vote (the newest call of the deciding round, else the decision line)
            round_calls = [j for j, (p, t) in enumerate(journal)
                           if p == "call" and j < at and f"vote-{name}-" in t and f"-r{rnd}-" in t]
            vote_at = round_calls[-1] if round_calls else at

            def down_still(j, t):
                agent = agent_of(t.split()[0]) if t.split() else None
                return agent is not None and not any(
                    p == "reviewer_up" and j < k < vote_at and u.split() and agent_of(u.split()[0]) == agent
                    for k, (p, u) in enumerate(journal))
            # the agent is read through agent_of (aliases) before it is compared: `reviewer_down: agy` names
            # antigravity, and a down line of an agent that voted, or of the author, excuses nothing
            voted = {agent_of(a) or a for a in others | {author}}
            down = any(p == "reviewer_down" and j < at and t.split() and agent_of(t.split()[0]) is not None
                       and agent_of(t.split()[0]) not in voted and down_still(j, t) for j, (p, t) in enumerate(journal))
            call_failed = any(p == "call" and j < at and f"vote-{name}-" in t and "transport_failure" in t
                              for j, (p, t) in enumerate(journal))
            if not (down or call_failed or failed - others - {author}):
                missing.add("D-VOTE", f"{who} has one other agent's vote ({', '.join(sorted(others))}) and no "
                               "recorded reason the third is missing (reviewer_down: line or a failed vote call)")
        elif not others:
            missing.add("D-VOTE", f"{who} has no counted vote of another agent")
        if author not in counted or not others:
            continue
        for agent, (vote, _) in sorted(counted.items()):
            shown = re.search(r"\b" + re.escape(agent) + r"\s*\((\d+)\)", votes_field, re.I)
            if not shown or int(shown.group(1)) != vote:
                missing.add("D-VOTE", f"{who}: `votes:` on the decision: line does not show {agent} ({vote})")
        best, chosen = winner(list(counted.values())), re.search(r"chosen:\s*\(?(\d+)\)?", text)
        if best is None:
            if not any(re.match(rf"decide {name}\b", line["text"], re.I) for line in nh):
                missing.add("D-VOTE", f"{who} is undecided by the votes: it needs a `needs_human: decide {name} — …` line")
        elif not chosen or int(chosen.group(1)) != best:
            missing.add("D-VOTE", f"{who}: the votes give ({best}); the decision: line chose "
                           + (f"({chosen.group(1)})" if chosen else "nothing"))
    for name in vote_selfs:
        if name not in decided:
            missing.add("D-DECISION", f"{name} has a vote_self: line but no big decision: line")

    # the spec says whether the task fixes a bug, `bugfix=y|n`, exactly once; `n` beside a bug
    # word of the request or its REQUEST_REF needs a `decision:` line that names bugfix (the reading is recorded)
    fields = [v.rstrip(",;|").lower() for v in re.findall(r"(?<![\w-])bugfix=([^\s|]*)", specs[-1])] if specs else []
    if not fields:
        missing.add("D-BUGFIX", "spec: add bugfix=y|n to the spec: line (does the task fix a bug? SKILL.md, the spec: line)")
    elif fields not in (["y"], ["n"]):
        missing.add("D-BUGFIX", f"spec: bugfix= must be given once, exactly y or n (it is {', '.join(fields)[:40]})")
    elif fields == ["n"]:
        refs = [ref_path(name, args.ev, journal_checkout(args.journal) or resolved)
                for name, _ in request_refs(specs[-1])]
        word = bug_word([text for prefix, text in journal if prefix == "request"]
                        + [raw(path).decode("utf-8", "replace") for path in refs if path])
        if word and not any(prefix == "decision" and re.search(r"(?<![\w-])bugfix\b", text, re.I)
                            for prefix, text in journal):
            missing.add("D-BUGFIX", f"the spec says bugfix=n, but the request or its REQUEST_REF says `{word}`: a bug fix is "
                           "bugfix=y (repro.txt, the root cause), or a `decision:` line that names bugfix records why "
                           "it is not one")
    # bug needs an observed failure; a red signal is amended at most once per test, counted in the newest plan wave
    if args.bug or fields == ["y"] or any(prefix == "root_cause" for prefix, _ in journal):
        has_file = os.path.isfile(os.path.join(args.ev, "repro.txt")) and os.path.getsize(os.path.join(args.ev, "repro.txt")) > 0
        if not has_file and not any(prefix == "repro" and text.lower().startswith("not run") for prefix, text in journal):
            missing.add("D-REPRO", "a bug fix without an observed failure: no repro.txt and no `repro: not run — <reason>` line")
    wave = max([i for i, (prefix, _) in enumerate(journal) if prefix == "plan_approved"], default=-1)
    amended = [text.split("|")[0].strip() for i, (prefix, text) in enumerate(journal)
               if prefix == "red_signal_amended" and i > wave]
    for test in sorted({t for t in amended if amended.count(t) > 1}):
        missing.add("D-RED-SIGNAL", f"red_signal amended more than once for {test} in this plan wave: the task goes back to the plan")

    # the independent merge verdict, the last gate before the merge command
    verdict, verdict_blockers, verdict_facts = merge_verdict(args, journal, specs)
    for entry in verdict_blockers:
        blockers.add("M-BLOCK" if entry.startswith("BLOCK:") else "M-VERDICT", entry)

    # the state `done` waits for the closing of every needs_human line, the post-merge watch too
    if state == "done" and any(line["closed_by"] is None and WATCH.match(line["text"]) for line in nh):
        missing.add("D-DONE-WATCH", "state is done while the post-merge watch is open ("
                       + ", ".join(line["id"] for line in nh if line["closed_by"] is None and WATCH.match(line["text"]))
                       + "): a human closes it first (handover.md, station 8)")
    if missing:
        blockers.insert(0, "the report is NOT DONE [M-NOT-DONE]")
    # The report's first line: an open post-merge watch, the only open line a DONE report can have, is
    # handed to a human but not done, so it reads DONE WITH WATCH.
    # DONE WITH WATCH only when every open needs_human line is a watch line; any other open line is NOT DONE.
    still_open = [line for line in nh if line["closed_by"] is None]
    watching = bool(still_open) and all(WATCH.match(line["text"]) for line in still_open)
    first_line = ("NOT DONE" if missing or (still_open and not watching) else "DONE WITH WATCH" if watching
                  else "DONE")
    # closing step 5.3 (`--verdict`) runs after the report is written: a merge needs $EV/report.md
    # with every part of its tier and line 1 as done_check gives it
    if args.verdict:
        for problem in report_problems(os.path.join(args.ev, "report.md"), receipt_tier, first_line,
                                       one_challenger(journal_text), report_language(config, journal),
                                       state == "blocked", any_standin, slug, resolved, approvals, approvers,
                                       relaxed if isinstance(relaxed, dict) else None):
            blockers.add("M-REPORT", f"report: {problem}")
    return {"report": "NOT DONE" if missing else "DONE", "report_first_line": first_line,
            # the `handover:` line's token: DONE_WITH_WATCH keeps a later session from reading a held watch as done
            "handover_token": "DONE_WITH_WATCH" if first_line == "DONE WITH WATCH" else
            ("NOT DONE" if missing else "DONE"),
            "missing": missing, "merge_blockers": blockers,
            "merge_verdict": verdict, "merge_ok": not missing and not blockers and verdict == "APPROVE_MERGE",
            "merge_verdict_read": verdict_facts,
            "head": args.head, "diff": args.fingerprint, "state": state, "gate": f"{result} ({mode})",
            "gate_counts_as_clear": counts_as_clear, "locked_tiers": sorted(tiers), "risk_areas": areas,
            "ci": ci, "ci_checks": [{"name": c["name"], "state": c["state"]} for c in checks],
            "pr_state": pr.get("state") if pr else None, "changes_requested_by": changes,
            "reviews_ignored": [{"login": login, "reason": reason} for login, reason in sorted(ignore.items())],
            "reviews_not_ignored": not_ignored,
            "merged_result": merged["result"], "receipt_declared": declared,
            "needs_human": [{"id": line["id"], "text": line["text"], "closed_by": line["closed_by"]} for line in nh],
            "needs_human_open": [f"{line['id']}: {line['text']}" for line in nh if line["closed_by"] is None],
            "unblocked_unknown_ids": unknown_ids, "unblocked_without_id": without_id, "approvals": approvals,
            "approvers": approvers, "config_relaxed": relaxed if isinstance(relaxed, dict) else None,
            "red_signal_amended": amended}


def pii_scan(paths):
    """`done_check.py pii-scan [--log FILE] PATH…` (handover.md, "Evidence bundle"): every text file of the paths
    (a directory is walked) is read with _secrets.pii_hits; prints `<file>:<line> <kind>` per hit, never the value.
    Images are not read (an image with personal data is never pushed: handover.md); UTF-16/32 with a BOM and gzip are
    decoded. Exit 0 no hit, 1 a hit, 2 a path that is missing, a file that cannot be read as text (no hit found), a
    log that cannot be written, or a _secrets.py without pii_hits.

    --log FILE (`$EV/pii-scan.jsonl`): one JSON line is appended per scan, {"tool": "done_check.py
    pii-scan", "time": <epoch seconds>, "exit": <code>, "files": [{"path", "name", "sha256", "readable", "hits"}]}:
    the build of done_check reads it to tell what was scanned clean, in which form (sha256), and when."""
    log = None
    if "--log" in paths:
        at = paths.index("--log")
        if at + 1 >= len(paths) or paths[at + 1].startswith("--"):
            print("error: --log takes the file the scan record is appended to ($EV/pii-scan.jsonl)", file=sys.stderr)
            return 2
        log, paths = paths[at + 1], paths[:at] + paths[at + 2:]
    started = datetime.datetime.now(datetime.timezone.utc).timestamp()
    code, files = pii_scan_files(paths)
    if log is not None:
        record = {"tool": "done_check.py pii-scan", "time": started, "exit": code, "files": files}
        try:
            with open(log, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as err:
            print(f"error: cannot append the scan record to {log}: {err.strerror}: nothing may be pushed",
                  file=sys.stderr)
            return 2
    return code


def pii_scan_files(paths):
    """(exit code, [{"path", "name", "sha256", "readable", "hits"}] of the files read) of pii_scan."""
    try:
        import _secrets
        hits_of = _secrets.pii_hits
    except (ImportError, AttributeError) as err:
        print(f"error: _secrets.py has no pii_hits ({type(err).__name__}): nothing may be pushed", file=sys.stderr)
        return 2, []
    if not paths:
        print("error: pii-scan takes the bundle directory and any other file to scan", file=sys.stderr)
        return 2, []
    files = []
    for path in paths:
        if os.path.isdir(path):
            files += sorted(os.path.join(d, f) for d, _, names in os.walk(path) for f in names)
        elif os.path.isfile(path):
            files.append(path)
        else:
            print(f"error: {path} does not exist", file=sys.stderr)
            return 2, []
    found, unread, records = 0, [], []
    for path in files:
        data = raw(path)
        text = pii_text(data, path)
        record = {"path": os.path.abspath(path), "name": os.path.basename(path),
                  "sha256": hashlib.sha256(data).hexdigest(), "readable": text is not None, "hits": 0}
        records.append(record)
        if text is None:
            unread.append(path)
            print(f"{path}: cannot be read as text (not a real image, not UTF-8/16/32, not gzip of text): "
                  "it is not pushed until a human checks it", file=sys.stderr)
            continue
        for number, kind in hits_of(text):
            print(f"{path}:{number} {kind}")
            found += 1
            record["hits"] += 1
    print(f"{found} hit(s) in {len(files)} file(s)" + (f", {len(unread)} unreadable" if unread else ""), file=sys.stderr)
    return (1 if found else 2 if unread else 0), records


IMAGE_MAGIC = {".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
               ".gif": (b"GIF87a", b"GIF89a"), ".webp": (b"RIFF",)}


def pii_text(data, path, depth=0):
    """The text pii-scan reads from a file: "" for a real image (its extension and its magic bytes agree), the
    decoded text of UTF-8 or a UTF-16/32 file with its BOM, the text inside a gzip file; None when it cannot be read
    (any other binary: the caller exits 2)."""
    ext = os.path.splitext(path.lower())[1]
    if ext in IMAGE_MAGIC and data.startswith(IMAGE_MAGIC[ext]) and (ext != ".webp" or data[8:12] == b"WEBP"):
        return ""
    if data[:2] == b"\x1f\x8b" and depth == 0:
        try:
            return pii_text(gzip.decompress(data), path[:-3] if path.lower().endswith(".gz") else path, 1)
        except (OSError, EOFError, ValueError):
            return None
    for bom, codec in ((b"\xff\xfe\x00\x00", "utf-32"), (b"\x00\x00\xfe\xff", "utf-32"), (b"\xff\xfe", "utf-16"),
                       (b"\xfe\xff", "utf-16")):
        if data.startswith(bom):
            try:
                return data.decode(codec)
            except UnicodeDecodeError:
                return None
    if b"\0" in data:
        return None
    return data.decode("utf-8", "replace")


def main(argv):
    if argv[:1] == ["pii-scan"]:
        return pii_scan(argv[1:])
    if argv[:1] == ["push-check"]:
        return push_check(argv[1:])
    if argv[:1] == ["report-check"]:
        try:
            return report_check(argv[1:])
        except SystemExit as stop:
            return 0 if stop.code == 0 else 2
    parser = argparse.ArgumentParser(prog="done_check.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    for flag in ("--journal", "--receipt"):
        parser.add_argument(flag, required=True, metavar="FILE")
    parser.add_argument("--merged", metavar="FILE")     # absent only before a review result exists
    parser.add_argument("--ev", required=True, metavar="DIR")
    parser.add_argument("--head", required=True, metavar="SHA")
    parser.add_argument("--fingerprint", required=True, metavar="SHA256")
    parser.add_argument("--ci-file", metavar="FILE")
    parser.add_argument("--pr-file", metavar="FILE")
    parser.add_argument("--no-forge", metavar="REASON")
    parser.add_argument("--repo", metavar="DIR")
    parser.add_argument("--ignore-review", action="append", default=[], metavar="LOGIN=REASON")
    parser.add_argument("--bug", action="store_true")
    parser.add_argument("--add", action="append", default=[], metavar="ITEM")
    parser.add_argument("--verdict", action="append", default=[], metavar="FILE")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 2
    try:
        out = build(args)
    except BadInput as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as err:
        print(f"error: an input file has an unexpected shape ({type(err).__name__}: {err})", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 1 if out["missing"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
