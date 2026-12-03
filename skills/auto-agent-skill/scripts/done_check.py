#!/usr/bin/env python3
"""Station 7: build the `missing` list that decides DONE or NOT DONE, and the
`merge_blockers` list that decides whether `land: merge` may merge.

Usage:
  done_check.py --journal FILE --merged FILE --receipt FILE --ev DIR
                --head SHA --fingerprint SHA256
                (--ci-file FILE --pr-file FILE [--repo DIR] | --no-forge REASON)
                [--ignore-review LOGIN=REASON]... [--tier-s | --tier-xs]
                [--bug] [--add ITEM]...

  --journal        the task journal ($ROOT/.aas/tasks/<slug>.md)
  --merged         $EV/review-merged.json, as `check_review.py merge` printed it
  --receipt        the gate receipt of the head being reported ($G/receipt.txt);
                   receipt.json beside it must hold its sha256
                   (`gate_receipt.py`), or an item is added
  --ev             the evidence directory
  --head           the head being reported (the PR head)
  --fingerprint    what diff_fingerprint.py prints for that head, first field
  --ci-file        $EV/ci-checks.json: `gh pr checks <n> --json
                   name,state,workflow,link`, saved through run_logged.py. The
                   CI state is derived from it: `green` (every check finished,
                   at least one SUCCESS, the rest SKIPPED or NEUTRAL), `red`
                   (one failed, was cancelled or has an unknown state),
                   `running` (one has not finished), `none` (no check ran;
                   an empty file is `none`)
  --pr-file        $EV/pr-view.json: `gh pr view <n> --json
                   state,headRefOid,reviews,mergeable`. Its `headRefOid` must
                   be --head. The latest APPROVED, CHANGES_REQUESTED or
                   DISMISSED review of each author decides; each latest
                   CHANGES_REQUESTED adds an item
  --ignore-review  LOGIN=REASON: an account whose feedback does not count
                   (review.md section 12). Listed in the output
  --repo           a checkout that holds the receipt's base commit. The
                   newest `CI:` journal line counts only in the form
                   `CI: <job> runs <command> (<file>:<line>[-<line>])`, when
                   `git show <receipt base>:<file>` holds <command> on that
                   line and <job> is a check of --ci-file that ended SUCCESS.
                   Without --repo it never counts
  --no-forge       no forge, no forge CLI, or no PR: CI is `none`. Refused
                   when the evidence directory holds ci-checks.json or
                   pr-view.json
  --tier-s         a docs-only task: one reviewer, no scores. Accepted only
                   when the receipt's `diff:` line says `tier: S`; the same
                   holds for the merged result `PASS (tier S, one reviewer)`
  --tier-xs        tier XS: one independent reviewer, no scores. Accepted
                   only when the receipt says `tier: XS`; the same holds for
                   `PASS (tier XS, one reviewer)`
  --bug            the task fixes a bug (also assumed when the journal has
                   a `root_cause:` line)
  --add ITEM       an item only you can see. Items can be added, never removed.

The script reads; it never writes the journal.

needs_human ids. The k-th `needs_human:` line of the journal is `N<k>`. It is
closed by a later `unblocked: N<k>[, N<k>…] — <the user's words>` naming it.
An `unblocked:` line without an id closes no line. A resume line closes only
the line of its own stop: `unblocked: quota — resumed by …` closes
`needs_human: quota exhausted …`, `unblocked: infra — resumed by …` closes
`needs_human: restore <agent>`, `unblocked: t3 — resumed by …` closes
`needs_human: T3 needs a fresh session …`.

Human approvals. These items are satisfied once their `needs_human:` line is
closed by id, by an `unblocked:` line written after the newest `review:`
line: a human-only locked file (`approve the diff of …`), a hard-tier lock
below a consensus (`approve the locked-file diff …`), one independent
reviewer (`review the diff — only …`, or `audit the callers …`), UI images
nobody could view (`view the proof images …`), a required UI measure that
could not be taken (`measure <item> …`), and each entry of the merged
result's `needs_human` list (a requested external payment link among them):
its `needs_human:` line begins with the entry's text up to its first ` — `. A disputed SEC-001 hit is approved
on the receipt: each line `SEC-001 confirmed by a human: <path>:<line>
(N<k>)` needs N<k> to be a closed `confirm SEC-001 false positive at
<path>:<line>`. Each approval is a merge blocker, and so is a `needs_human:`
line to run an install with package scripts, a legal or design review, or an
area run.

The receipt is never rewritten after the review (gate.md step 4). A receipt
that says `GATE BLOCKED` with the line `lock is the only blocking reason`
counts as the CLEAR receipt of its head when the merged review grants the
approval its locked files need: soft tier, any PASS; hard tier, `Consensus
PASS` with no stand-in, or the human approval; human-only tier, the human
approval (the receipt may write `human-only tier` or `human tier`). A
receipt that waits for area evidence never counts as CLEAR.

Risk areas, read from the receipt's `risk areas:` line: an active area that
production.md section 2 marks `Always` needs a `prod-<AREA>-<n>.log`; `PERF`
needs a `load test:` line in $EV/pr-body.md (section 5); `UI` needs
`ui-measure-<item>*.log` for contrast, labels, hit-targets and clipping.

Every reviewer's answer file, and its image-only answer file when the merged
result names one, must be in the evidence directory with exactly the bytes
whose sha256 the merged result recorded.

Votes on a big decision Q<n>: a `vote-Q<n>-…` file (not `-discarded`), or a
counted vote on Q<n> in a `plan-check-w*-r*-<agent>.json` that check_plan.py
wrote (not a stand-in, verdict CONVERGED, REVISE or NEEDS_DECISION) whose
answer file is in the evidence directory with its `answer_sha256`. Such an
in-round vote counts when the first `call:` line naming the answer file comes
after the newest `vote_self: Q<n>` line and before the decision; before the
first `vote_self:` line it is an item.

Prints one JSON object: `report` (DONE or NOT DONE), `missing`,
`merge_blockers`, every needs_human line with its id, and what was read.
Save it as `$EV/done-check.json`.

Exit codes: 0 the missing list is empty (DONE); 1 at least one item (NOT
DONE); 2 usage error, or a file that cannot be read or parsed.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys

LINE = re.compile(r"^(?:\S+\s+)?(state|needs_human|unblocked|narrowed|review|vote_self|decision|repro|root_cause|"
                  r"red_signal_amended|handover|CI|call|reviewer_down|spec):\s*(.*)$")
PASSING = ("Consensus PASS", "PASS after adjudication")
TIER_S = "PASS (tier S, one reviewer)"
TIER_XS = "PASS (tier XS, one reviewer)"
ONE_INDEPENDENT = "PASS (one independent reviewer)"
# The one line that shows a check runs the test suite: `<job> runs <command> (<file>:<line>)`.
CI_RUNS = re.compile(r"^(?!(?:none|running)\b)(?P<job>\S.*?)\s+runs\s+(?P<cmd>\S.*?)\s+"
                     r"\((?P<file>\S[^()]*?):(?P<first>\d+)(?:-(?P<last>\d+))?\)$", re.I)
WAITING = re.compile(r"\b(lock and area evidence|area evidence|lock) (?:is|are) the only blocking reasons?\b")
RESUME = re.compile(r"^(quota|infra|t3)\b", re.I)     # any line that starts so is a resume form, never the user's words
# The needs_human: line each resume form ends, and no other.
OWN_STOP = {"quota": re.compile(r"^quota exhausted\b", re.I), "infra": re.compile(r"^restore\s+\S", re.I),
            "t3": re.compile(r"^T3 needs a fresh session\b", re.I)}
BY_ID = re.compile(r"^(N\d+(?:\s*,\s*N\d+)*)\s+[—–-]+\s+(\S.*)$")
# The needs_human: lines that carry a human approval.
APPROVAL = {"human_only": r"approve the diff of\s", "hard_lock": r"approve the locked-file diff\s",
            "one_reviewer": r"review the diff [—–-]+ only\s", "callers": r"audit the callers\s",
            "ui_images": r"view the proof images\s", "ext_pay": r"confirm the external payment link\s",
            "ui_measure": r"measure\s", "sec001": r"confirm SEC-001 false positive at\s"}
# Other needs_human: lines that keep a change off auto-merge (production.md section 4).
NEVER_AUTO = {"install": r"run the install with package scripts\s", "legal": r"legal review for collecting\s",
              "design": r"design review of\s", "area_run": r"run (?:a dependency audit|.+ for [A-Z]+\b)"}
SEC001_OK = re.compile(r"^\W*SEC-001 confirmed by a human:\s*(\S+:\d+)\s*\((N\d+)\)", re.M)
AREAS = {"DATA", "API", "PERF", "RELY", "OBS", "SEC", "PRIV", "MONEY", "ROLLOUT", "DEP", "INFRA", "UI"}
ALWAYS_FLOOR = {"SEC", "MONEY", "DEP", "INFRA"}       # production.md section 2 may add to these, never remove
NO_AUTO_MERGE_AREAS = ("MONEY", "INFRA")              # the unconditional area lines of production.md section 4
UI_MEASURES = ("contrast", "labels", "hit-targets", "clipping")   # ui.md section 3, required items
CI_GREEN, CI_NEUTRAL = {"SUCCESS"}, {"SKIPPED", "NEUTRAL"}
CI_RUNNING = {"PENDING", "QUEUED", "IN_PROGRESS", "WAITING", "EXPECTED", "REQUESTED"}
VOTE_FILE = re.compile(r"^vote-(Q\d+)-w\d+-r(\d+)-(.+?)(-retry|-discarded)?\.out$")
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
    """Number the needs_human: lines and find the unblocked: line that closes each."""
    lines, unknown, without_id = [], [], []
    for i, (prefix, text) in enumerate(journal):
        if prefix == "needs_human":
            lines.append({"id": f"N{len(lines) + 1}", "text": text, "at": i, "closed_by": None, "closed_at": None})
        elif prefix == "unblocked":
            resume, by_id = RESUME.match(text), BY_ID.match(text)
            if resume:
                for line in lines:
                    if line["closed_by"] is None and OWN_STOP[resume.group(1).lower()].match(line["text"]):
                        line["closed_by"], line["closed_at"] = text, i
            elif by_id:
                named = {name.strip() for name in by_id.group(1).split(",")}
                known = {line["id"] for line in lines}
                unknown += sorted(named - known)
                for line in lines:
                    if line["id"] in named and line["closed_by"] is None:
                        line["closed_by"], line["closed_at"] = text, i
            else:
                without_id.append(text)
    return lines, unknown, without_id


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


def ci_line_shown(ci_line, receipt, repo, checks):
    """None when the CI: line is verified, otherwise why not."""
    runs = CI_RUNS.match(ci_line or "")
    if not runs:
        return "the newest `CI:` journal line is not `CI: <job> runs <command> (<file>:<line>)`" if ci_line else \
            "no `CI: <job> runs <command> (<file>:<line>)` journal line"
    if not any(c["name"] == runs.group("job") and c["state"].upper() in CI_GREEN for c in checks):
        return f"`{runs.group('job')}` of the `CI:` line is not a check of ci-checks.json that ended SUCCESS"
    if not repo:
        return "the `CI:` line is not verified: no --repo"
    base = re.search(r"^base:\s*([0-9a-f]{7,40})\b", receipt, re.M)
    if not base:
        return "the receipt has no `base: <sha>` to verify the `CI:` line against"
    shown = subprocess.run(["git", "-C", repo, "show", f"{base.group(1)}:{runs.group('file')}"],
                           capture_output=True, text=True, errors="replace")
    if shown.returncode != 0:
        return f"{runs.group('file')} is not in the receipt's base {base.group(1)}"
    first = int(runs.group("first"))
    last = int(runs.group("last") or first)
    cited = " ".join(" ".join(shown.stdout.splitlines()[max(first, 1) - 1:last]).split())
    if first < 1 or last < first or " ".join(runs.group("cmd").split()) not in cited:
        return f"{runs.group('file')}:{runs.group('first')} on the base does not hold `{runs.group('cmd')}`"
    return None


def build(args):
    missing = list(args.add)
    blockers = []
    journal = [(m.group(1), m.group(2).strip()) for m in map(LINE.match, read(args.journal, "journal").splitlines()) if m]
    receipt = read(args.receipt, "receipt")
    merged = load_json(args.merged, "merged review result")
    if not isinstance(merged, dict) or "result" not in merged or "reviewers" not in merged:
        raise BadInput(f"{args.merged} is not the output of `check_review.py merge`")
    if not os.path.isdir(args.ev):
        raise BadInput(f"--ev {args.ev} is not a directory")
    if not re.fullmatch(r"[0-9a-f]{64}", args.fingerprint):
        raise BadInput("--fingerprint takes the 64-character value diff_fingerprint.py prints")
    ignore = {}
    for entry in args.ignore_review:
        login, _, reason = entry.partition("=")
        if not login.strip() or not reason.strip():
            raise BadInput(f"--ignore-review takes LOGIN=REASON, not {entry!r}")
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

    # state
    states = [re.search(r"(?:→|->)\s*([a-z_]+)", text) for prefix, text in journal if prefix == "state"]
    state = states[-1].group(1) if states and states[-1] else None
    if state not in ("review", "done"):
        missing.append(f"state is {state or 'unknown'}, not review or done")

    # needs_human, and the human approvals among them
    nh, unknown_ids, without_id = needs_human_lines(journal)
    for line in nh:
        if line["closed_by"] is None:
            missing.append(f"needs_human open: {line['id']}: {line['text']}")
    reviews_at = [i for i, (prefix, _) in enumerate(journal) if prefix == "review"]
    last_review = reviews_at[-1] if reviews_at else len(journal)

    def of_kind(kind, more=""):
        return [line for line in nh if re.match(APPROVAL[kind] + more, line["text"], re.I)]

    def approved(kind, more=""):
        return any(line["closed_at"] is not None and line["closed_at"] > last_review for line in of_kind(kind, more))

    for kind in APPROVAL:
        for line in of_kind(kind):
            blockers.append(f"human approval {line['id']}: {line['text']}")
    for pattern in NEVER_AUTO.values():
        for line in nh:
            if re.match(pattern, line["text"], re.I):
                blockers.append(("install ran package scripts: " if pattern == NEVER_AUTO["install"] else
                                 "a human step on this change ") + f"{line['id']}: {line['text']}")

    if any(prefix == "narrowed" for prefix, _ in journal):
        missing.append("an AC was dropped or narrowed (a narrowed: line)")

    # receipt.json, written by gate_receipt.py with the receipt
    receipt_json_path = os.path.join(os.path.dirname(os.path.abspath(args.receipt)), "receipt.json")
    declared = None
    try:
        receipt_json = json.loads(read(receipt_json_path, "receipt.json"))
    except (BadInput, ValueError):
        receipt_json = None
    if not isinstance(receipt_json, dict):
        missing.append(f"{receipt_json_path} is missing or not JSON: the receipt was not built by gate_receipt.py")
    elif receipt_json.get("receipt_sha256") != sha256(args.receipt):
        missing.append("receipt.json does not hold the sha256 of this receipt: it was edited, or is of another receipt")
    else:
        declared = receipt_json.get("declared")

    # gate
    gate = re.search(r"^GATE (\w+) — mode (scoped|full)", receipt, re.M)
    if not gate:
        raise BadInput(f"{args.receipt} has no `GATE <result> — mode <scoped|full>` line")
    result, mode = gate.groups()
    one_seat = TIER_S if args.tier_s else TIER_XS if args.tier_xs else None
    passed = merged["result"] in PASSING + (ONE_INDEPENDENT,) or (one_seat is not None and merged["result"] == one_seat)
    # locked_files.py prints the tier word `human`; the receipt template writes `human-only tier`. Both are human-only.
    tiers = {"human-only" if tier.startswith("human") else tier
             for tier in re.findall(r"\b(human(?:-only)?|hard|soft)[- ]tier\b", receipt)}
    receipt_tier = re.search(r"^diff:.*\btier:\s*([A-Za-z]+)", receipt, re.M)
    receipt_tier = receipt_tier.group(1) if receipt_tier else None
    hard_below = "hard" in tiers and (merged["result"] != "Consensus PASS" or merged.get("stand_in"))
    human_ok, hard_ok = approved("human_only"), approved("hard_lock")
    waiting = WAITING.search(receipt) if result == "BLOCKED" else None
    counts_as_clear = False
    if result == "CLEAR":
        counts_as_clear = True
    elif not waiting:
        missing.append(f"gate is {result}, not CLEAR")
    else:
        if "area evidence" in waiting.group(1):
            missing.append("gate is BLOCKED: area evidence that cannot be produced here waits for a human")
        if "lock" in waiting.group(1).split():
            if not tiers:
                missing.append("gate is BLOCKED on a lock, but the receipt's `locked files:` line names no tier")
            elif not passed:
                missing.append("gate is BLOCKED: the locked files wait for a review PASS")
            elif ("human-only" in tiers and not human_ok) or (hard_below and not hard_ok):
                pass        # the lock items below say it
            elif waiting.group(1) == "lock":
                counts_as_clear = True
    for where, nid in SEC001_OK.findall(receipt):
        line = next((line for line in nh if line["id"] == nid), None)
        if not line or line["closed_by"] is None or not re.fullmatch(
                APPROVAL["sec001"] + re.escape(where) + r"\b.*", line["text"], re.I):
            missing.append(f"the receipt's SEC-001 confirmation of {where} names {nid}, which is not a closed "
                           f"`needs_human: confirm SEC-001 false positive at {where}` line")
    receipt_head = re.search(r"\bhead:\s*([0-9a-f]{7,40})", receipt)
    trial = re.search(r"^trial merge of:\s*([0-9a-f]{7,40})", receipt, re.M)
    if receipt_head and same_commit(receipt_head.group(1), args.head):
        pass
    elif trial and same_commit(trial.group(1), args.head) and mode == "full":
        pass
    else:
        missing.append("the gate receipt is not for the head being reported "
                       "(nor a full-mode trial-merge receipt that names it)")
    receipt_diff = re.search(r"^diff:\s*([0-9a-f]{64})", receipt, re.M)
    if not receipt_diff or receipt_diff.group(1) != args.fingerprint:
        missing.append("the diff fingerprint on the gate receipt differs from the current one")
    if not (counts_as_clear and mode == "full"):
        blockers.append("the receipt is not a full-mode CLEAR receipt (of the merged tree when the base has moved)")

    # forge: CI and the PR
    ci_lines = [text for prefix, text in journal if prefix == "CI"]
    changes, checks, pr = [], [], None
    if args.no_forge is not None:
        ci, why_not_shown = "none", f"no forge ({args.no_forge.strip()})"
        blockers.append(f"no pull request to merge: {args.no_forge.strip()}")
    else:
        ci, checks = ci_from_file(args.ci_file)
        pr = load_json(args.pr_file, "PR file")
        if not isinstance(pr, dict) or not all(key in pr for key in ("state", "headRefOid", "reviews", "mergeable")):
            raise BadInput(f"{args.pr_file} is not the output of `gh pr view --json state,headRefOid,reviews,mergeable`")
        if args.repo and subprocess.run(["git", "-C", args.repo, "rev-parse", "--git-dir"],
                                        capture_output=True).returncode != 0:
            raise BadInput(f"--repo {args.repo} is not a git checkout")
        why_not_shown = ("no CI check" if ci == "none" else
                         ci_line_shown(ci_lines[-1] if ci_lines else None, receipt, args.repo, checks))
        if not same_commit(str(pr["headRefOid"]), args.head):
            missing.append(f"the PR head on the forge is {pr['headRefOid']}, not the head being reported")
        if str(pr["state"]).upper() == "CLOSED":
            missing.append("the PR is closed without a merge")
        if str(pr["state"]).upper() == "OPEN" and str(pr["mergeable"]).upper() != "MERGEABLE":
            blockers.append(f"the PR is not mergeable as the forge shows it ({pr['mergeable']})")
        changes = open_change_requests(pr, ignore)
        for login in changes:
            missing.append(f"an open `changes requested` review by {login} on the PR")
    if why_not_shown:
        blockers.append(f"no CI check is shown to run the test suite: {why_not_shown}")
        if mode != "full":
            missing.append(f"{why_not_shown}: nothing shows that a CI check runs the test suite, and the receipt is "
                           "scoped: a full-mode CLEAR receipt is needed")
    if ci in ("red", "running"):
        missing.append(f"CI: {ci}")

    # review
    seats = merged.get("reviewers") or []
    for tier, label, flag in (("S", TIER_S, args.tier_s), ("XS", TIER_XS, args.tier_xs)):
        if (flag or merged["result"] == label) and receipt_tier != tier:
            missing.append(f"a tier {tier} review (one reviewer, no scores), but the receipt's `diff:` line "
                           + (f"says `tier: {receipt_tier}`" if receipt_tier else "carries no `tier:`")
                           + ": the full review is needed")
    if receipt_tier == "XS":
        blockers.append("tier XS")
    if one_seat:
        blockers.append(f"one reviewer: {one_seat}")
        if merged["result"] != one_seat and merged["result"] not in PASSING:
            missing.append(f"merged review result is {merged['result']}")
        if args.tier_xs and merged.get("stand_in"):
            missing.append("tier XS needs one independent reviewer, and a stand-in sat")
    else:
        if merged["result"] == ONE_INDEPENDENT:
            blockers.append("one reviewer: " + ONE_INDEPENDENT)
            if not (approved("one_reviewer") or approved("callers")):
                who = (seats[0].get("agent") if seats else None) or "one reviewer"
                missing.append(f"only one independent reviewer ({who}) reviewed the diff: a human reviews it on the PR "
                               "and closes `needs_human: review the diff — only …` by its id")
        elif merged["result"] not in PASSING:
            missing.append(f"merged review result is {merged['result']}")
        providers = {str(seat.get("provider") or "").lower() for seat in seats}
        if merged["result"] != ONE_INDEPENDENT and (len(seats) < 2 or len(providers) < 2 or "" in providers):
            missing.append("fewer than 2 review seats, or both seats from the same provider")
        scores = merged.get("scores") or {}
        effective = merged.get("effective")
        if not isinstance(effective, int) or len(scores) != 7:
            missing.append("the score of the merged result is missing")
        elif effective < 95 or min(scores.values()) < 90:
            missing.append(f"score: effective {effective}, lowest standard {min(scores.values())} (needs 95 and 90)")
    asked = merged.get("needs_human") or []
    if not isinstance(asked, list):
        raise BadInput(f"{args.merged}: `needs_human` is not a list")
    for what in map(str, asked):
        blockers.append(f"the review asks a human: {what}")
        head = what.split(" — ")[0].strip()
        if not any(line["text"].startswith(head) and line["closed_at"] is not None and line["closed_at"] > last_review
                   for line in nh):
            missing.append(f"the merged review asks a human: a `needs_human: {head} …` line, closed by its id")
    if merged.get("stand_in"):
        blockers.append("a stand-in was seated (same_account)")
    reversible_no = merged.get("reversible_no") or []
    for question in (reversible_no if isinstance(reversible_no, list) else [reversible_no]):
        blockers.append(f"big decision {question} is not reversible (a reviewer's REVERSIBLE yes)")
    if merged.get("diff") != args.fingerprint or not same_commit(merged.get("head"), args.head):
        missing.append("the merged review result is not bound to the current head and diff fingerprint")
    newest = {}
    for prefix, text in journal:
        if prefix == "review":
            parts = text.split()
            found = re.search(r"\bdiff=([0-9a-f]{64})", text)
            if parts:
                newest[parts[0].lower()] = found.group(1) if found else None
    for seat in seats:
        name = str(seat.get("agent") or "").lower()
        if newest.get(name) != args.fingerprint:
            missing.append(f"the newest review: line of {seat.get('agent') or 'a reviewer'} does not carry the current diff fingerprint")

    # the files behind the lines
    def need(name, what, digest=None):
        path = os.path.join(args.ev, name) if name else None
        if not name or not os.path.isfile(path):
            missing.append(f"{what} is not in the evidence directory ({name or 'no name'})")
        elif digest and sha256(path) != digest:
            missing.append(f"{what} {name} does not match its recorded sha256")

    for seat in seats:
        need(seat.get("answer_file"), f"the answer file of {seat.get('agent')}", seat.get("answer_sha256"))
        if seat.get("images_answer_file") or seat.get("images_answer_sha256"):
            need(seat.get("images_answer_file"), f"the image-only answer file of {seat.get('agent')}",
                 seat.get("images_answer_sha256") or "missing")
        need(seat.get("check_file"), f"the check_review.py output for {seat.get('agent')}")
    for name in merged.get("adjudication_files") or []:
        need(name, "an adjudication answer")
    mech_path = os.path.join(args.ev, "mech-score.json")
    if not os.path.isfile(mech_path):
        missing.append("mech-score.json (the mech_score.py output) is not in the evidence directory")
    else:
        try:
            mech = json.loads(read(mech_path, "mechanical score"))
        except ValueError:
            mech = {}
        if not isinstance(mech, dict) or not mech.get("computed") or mech.get("mechanical") != merged.get("mechanical"):
            missing.append("mech-score.json does not match the mechanical score of the merged result")

    # UI images, locks
    if merged.get("ui_images_viewed_by") == "none" and not approved("ui_images"):
        missing.append("UI proof images were viewed by no independent reviewer: a human views them and closes "
                       "`needs_human: view the proof images …` by its id")
    if ("human-only" in tiers or "awaiting human approval" in receipt) and not human_ok:
        missing.append("a human-only locked file awaits human approval on the PR "
                       "(`needs_human: approve the diff of …`, closed by its id)")
    if hard_below and not hard_ok:
        missing.append("a hard-tier locked file needs a consensus PASS of two independent reviewers; a human approves "
                       "the locked-file diff on the PR (`needs_human: approve the locked-file diff …`, closed by its id)")

    # risk areas on the receipt
    areas_line = re.search(r"^risk areas:\s*(.*)$", receipt, re.M)
    areas = sorted(set(re.findall(r"\b[A-Z]+\b", areas_line.group(1))) & AREAS) if areas_line else []
    if not areas_line:
        missing.append("the receipt has no `risk areas:` line")
    for area in areas:
        numbered = glob.glob(os.path.join(args.ev, f"prod-{area}-[0-9]*.log"))
        unavailable = os.path.isfile(os.path.join(args.ev, f"prod-{area}-unavailable.log"))
        if area in production_always and not numbered and not unavailable:
            missing.append(f"area {area} is active and always requires a run (production.md §2): "
                           f"no prod-{area}-<n>.log in the evidence directory")
        if area in NO_AUTO_MERGE_AREAS:
            blockers.append(f"area {area} (production.md §4)")
    for path in sorted(glob.glob(os.path.join(args.ev, "prod-*-unavailable.log"))):
        area = os.path.basename(path)[5:-16]
        if not glob.glob(os.path.join(args.ev, f"prod-{area}-[0-9]*.log")):
            missing.append(f"area {area}: the required run could not be done here (prod-{area}-unavailable.log)")
    if "PERF" in areas:
        body = os.path.join(args.ev, "pr-body.md")
        if not os.path.isfile(body) or not re.search(r"^\W*load test:\s*\S", read(body, "PR body"), re.M | re.I):
            missing.append("area PERF: section 5 of $EV/pr-body.md has no `load test: <what> — <where>` line naming "
                           "the production-like load test still to run")
    if "UI" in areas:
        for item in UI_MEASURES:
            if not glob.glob(os.path.join(args.ev, f"ui-measure-{item}*.log")) and not approved("ui_measure", re.escape(item)):
                missing.append(f"area UI: no ui-measure-{item}*.log for a required measure of ui.md §3, and no closed "
                               f"`needs_human: measure {item} …`")
    specs = [text for prefix, text in journal if prefix == "spec"]
    deploy = re.search(r"\bcontinuous_deploy=(yes|no)\b", specs[-1]) if specs else None
    if not deploy or deploy.group(1) == "yes":
        blockers.append("the base deploys continuously" if deploy else
                        "continuous_deploy is not recorded on the newest spec: line (undecided counts as yes)")

    # decisions and votes
    vote_selfs = {}
    for i, (prefix, text) in enumerate(journal):
        parts = text.split()
        if prefix == "vote_self" and len(parts) >= 3 and re.fullmatch(r"Q\d+", parts[0]):
            vote_selfs.setdefault(parts[0], []).append((i, parts[1], parts[2].strip("()")))
    files = {}
    for path in glob.glob(os.path.join(args.ev, "vote-Q*")):
        found = VOTE_FILE.match(os.path.basename(path))
        if found and found.group(4) != "-discarded":
            files.setdefault((found.group(1), int(found.group(2))), set()).add(found.group(3).lower())
    in_round = {}
    for path in sorted(glob.glob(os.path.join(args.ev, "plan-check-w*-r*-*.json"))):
        try:
            with open(path, encoding="utf-8") as handle:
                check = json.load(handle)
            answer = os.path.join(args.ev, os.path.basename(str(check.get("answer_file") or "")))
            if (check.get("tool") != "check_plan.py check" or check.get("stand_in") is not False
                    or check.get("verdict") not in ("CONVERGED", "REVISE", "NEEDS_DECISION")
                    or not os.path.isfile(answer) or sha256(answer) != check.get("answer_sha256")):
                continue
            for vote in check.get("votes") or []:
                if isinstance(vote, dict) and vote.get("counts") is True and isinstance(check.get("agent"), str):
                    in_round.setdefault(str(vote.get("question")), []).append(
                        (check["agent"].lower(), os.path.basename(answer)))
        except (OSError, ValueError, AttributeError):
            continue
    decided = set()
    for at, (prefix, text) in enumerate(journal):
        if prefix != "decision":
            continue
        if re.search(r"reversible:\s*no\b", text, re.I):
            blockers.append(f"an irreversible decision: {text.split('|')[0].strip()}")
        if not re.search(r"class:\s*big", text):
            continue
        question = re.search(r"\bQ\d+\b", text.split("|")[0])
        if not question:
            missing.append("a big decision: line has no question id (Q<n>)")
            continue
        name = question.group(0)
        decided.add(name)
        own = vote_selfs.get(name, [])
        if not own:
            missing.append(f"big decision {name} has no vote_self: line written before the votes")
            continue
        if len(own) > 2:
            missing.append(f"big decision {name} has {len(own)} vote_self: lines; one re-vote is allowed")
        for k, (i, _, _) in enumerate(own, 1):
            calls = [j for j, (p, t) in enumerate(journal) if p == "call" and f"vote-{name}-" in t and f"-r{k}-" in t]
            if calls and calls[0] < i:
                missing.append(f"big decision {name}: a call of vote round {k} comes before its vote_self: line")
        if own[-1][0] > at:
            missing.append(f"big decision {name}: the decision: line comes before the vote_self: line")
        author, option = own[-1][1], own[-1][2]
        shown = re.search(r"votes:[^|]*?\b" + re.escape(author) + r"\s*\((\d+)\)", text, re.I)
        if not shown or shown.group(1) != option:
            missing.append(f"big decision {name}: the author's option on the decision: line differs from vote_self:")
        voters = files.get((name, len(own)), set())
        others = voters - {author.lower()}
        for agent, answer in in_round.get(name, []):
            calls = [j for j, (p, t) in enumerate(journal) if p == "call" and answer in t]
            if calls and calls[0] < own[0][0]:
                missing.append(f"big decision {name}: the in-round vote of {agent} was called before its vote_self: line")
            elif calls and own[-1][0] < calls[0] < at and agent != author.lower():
                others.add(agent)
        if author.lower() not in voters:
            missing.append(f"big decision {name} has no vote file of {author} for vote round {len(own)}")
        if len(others) == 1:
            down = any(p == "reviewer_down" and j < at and t.split() and t.split()[0].lower() not in others | {author.lower()}
                       for j, (p, t) in enumerate(journal))
            failed = any(p == "call" and j < at and f"vote-{name}-" in t and "transport_failure" in t
                         for j, (p, t) in enumerate(journal))
            if not (down or failed):
                missing.append(f"big decision {name} has one other agent's vote ({', '.join(sorted(others))}) and no "
                               "recorded reason the third is missing (reviewer_down: line or a failed vote call)")
        elif not others:
            missing.append(f"big decision {name} has no vote file of another agent")
    for name in vote_selfs:
        if name not in decided:
            missing.append(f"{name} has a vote_self: line but no big decision: line")

    # bug needs an observed failure; a red signal is amended at most once per test
    if args.bug or any(prefix == "root_cause" for prefix, _ in journal):
        has_file = os.path.isfile(os.path.join(args.ev, "repro.txt")) and os.path.getsize(os.path.join(args.ev, "repro.txt")) > 0
        if not has_file and not any(prefix == "repro" and text.lower().startswith("not run") for prefix, text in journal):
            missing.append("a bug fix without an observed failure: no repro.txt and no `repro: not run — <reason>` line")
    amended = [text.split("|")[0].strip() for prefix, text in journal if prefix == "red_signal_amended"]
    for test in sorted({t for t in amended if amended.count(t) > 1}):
        missing.append(f"red_signal amended more than once for {test}: the task goes back to the plan")

    if missing:
        blockers.insert(0, "the report is NOT DONE")
    return {"report": "NOT DONE" if missing else "DONE", "missing": missing, "merge_blockers": blockers,
            "head": args.head, "diff": args.fingerprint, "state": state, "gate": f"{result} ({mode})",
            "gate_counts_as_clear": counts_as_clear, "locked_tiers": sorted(tiers), "risk_areas": areas,
            "ci": ci, "ci_checks": [{"name": c["name"], "state": c["state"]} for c in checks],
            "pr_state": pr.get("state") if pr else None, "changes_requested_by": changes,
            "reviews_ignored": [{"login": login, "reason": reason} for login, reason in sorted(ignore.items())],
            "merged_result": merged["result"], "receipt_declared": declared,
            "needs_human": [{"id": line["id"], "text": line["text"], "closed_by": line["closed_by"]} for line in nh],
            "needs_human_open": [f"{line['id']}: {line['text']}" for line in nh if line["closed_by"] is None],
            "unblocked_unknown_ids": unknown_ids, "unblocked_without_id": without_id,
            "red_signal_amended": amended}


def main(argv):
    parser = argparse.ArgumentParser(prog="done_check.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    for flag in ("--journal", "--merged", "--receipt"):
        parser.add_argument(flag, required=True, metavar="FILE")
    parser.add_argument("--ev", required=True, metavar="DIR")
    parser.add_argument("--head", required=True, metavar="SHA")
    parser.add_argument("--fingerprint", required=True, metavar="SHA256")
    parser.add_argument("--ci-file", metavar="FILE")
    parser.add_argument("--pr-file", metavar="FILE")
    parser.add_argument("--no-forge", metavar="REASON")
    parser.add_argument("--repo", metavar="DIR")
    parser.add_argument("--ignore-review", action="append", default=[], metavar="LOGIN=REASON")
    tier = parser.add_mutually_exclusive_group()
    tier.add_argument("--tier-s", action="store_true")
    tier.add_argument("--tier-xs", action="store_true")
    parser.add_argument("--bug", action="store_true")
    parser.add_argument("--add", action="append", default=[], metavar="ITEM")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 2
    try:
        out = build(args)
    except BadInput as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 1 if out["missing"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
