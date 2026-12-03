#!/usr/bin/env python3
"""Station 7: build the `missing` list that decides DONE or NOT DONE.

Usage:
  done_check.py --journal FILE --merged FILE --receipt FILE --ev DIR
                --head SHA --fingerprint SHA256 --ci green|red|running|none
                --changes-requested N [--tier-s] [--bug] [--add ITEM]...

  --journal            the task journal ($ROOT/.aas/tasks/<slug>.md)
  --merged             $EV/review-merged.json, as `check_review.py merge` printed it
  --receipt            the gate receipt of the head being reported
  --ev                 the evidence directory
  --head               the head being reported (the PR head)
  --fingerprint        what diff_fingerprint.py prints for that head, first field
  --ci                 the state of the PR's checks; `none` when there are no
                       checks, they cannot be read, or there is no PR. A check
                       counts as running the test suite only when the newest
                       `CI:` line of the journal has the form
                       `CI: <job> runs <command> (<file>:<line>)`, the
                       parenthesis with its line number included; a line
                       that starts with `none` or `running` never counts,
                       and neither does an older line. Without it a scoped
                       receipt is not enough
  --changes-requested  open `changes requested` reviews from accounts whose
                       feedback counts (review.md section 12); 0 when none
  --tier-s             a docs-only task: one reviewer, no scores. Accepted
                       only when the receipt's `diff:` line says `tier: S`;
                       the same holds for the merged result
                       `PASS (tier S, one reviewer)`
  --bug                the task fixes a bug (also assumed when the journal has
                       a `root_cause:` line)
  --add ITEM           an item only you can see (a proof scenario that needs a
                       human eye, an AC deferred by a decision). Items can be
                       added, never removed.

The script reads; it never writes the journal. Each condition of
handover.md, "When DONE may be written", that can be read from these files is
checked here. A `needs_human:` line counts as closed when a later
`unblocked:` line carries the user's words; the output shows which line
closed which, so you can add the item back with --add when the user's words
do not cover it. A resume line closes only the line of its own stop:
`unblocked: quota — resumed by …` closes `needs_human: quota exhausted …`,
`unblocked: infra — resumed by …` closes `needs_human: restore <agent>`,
`unblocked: t3 — resumed by …` closes `needs_human: T3 needs a fresh
session …`; it never closes another line.

The receipt is never rewritten after the review (gate.md step 4). A receipt
that says `GATE BLOCKED` with the line `lock is the only blocking reason`
counts as the CLEAR receipt of its head when the merged review grants the
approval its locked files need: soft tier, any PASS; hard tier, `Consensus
PASS` with no stand-in; human-only tier, never (the receipt may write it
`human-only tier` or, as locked_files.py prints the word, `human tier`). A
receipt that waits for area evidence never counts as CLEAR.

Every reviewer's answer file, and its image-only answer file when the merged
result names one (`images_answer_file`), must be in the evidence directory
with exactly the bytes whose sha256 the merged result recorded.

Prints one JSON object: `report` (DONE or NOT DONE), `missing`, the
needs_human pairing and what was read. Save it as `$EV/done-check.json`.

Exit codes: 0 the list is empty (DONE); 1 at least one item (NOT DONE);
2 usage error, or a file that cannot be read or parsed.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys

LINE = re.compile(r"^(?:\S+\s+)?(state|needs_human|unblocked|narrowed|review|vote_self|decision|repro|root_cause|"
                  r"red_signal_amended|handover|CI):\s*(.*)$")
PASSING = ("Consensus PASS", "PASS after adjudication")
TIER_S = "PASS (tier S, one reviewer)"
ONE_INDEPENDENT = "PASS (one independent reviewer)"
# The one line that shows a check runs the test suite: `<job> runs <command> (<file>:<line>)`.
CI_RUNS = re.compile(r"^(?!(?:none|running)\b)\S.*?\sruns\s+\S.*\(\S[^()]*:\d+(?:-\d+)?\)$", re.I)
WAITING = re.compile(r"\b(lock and area evidence|area evidence|lock) (?:is|are) the only blocking reasons?\b")
RESUME = re.compile(r"^(quota|infra|t3)\b", re.I)     # any line that starts so is a resume form, never the user's words
# The needs_human: line each resume form ends, and no other.
OWN_STOP = {"quota": re.compile(r"^quota exhausted\b", re.I), "infra": re.compile(r"^restore\s+\S", re.I),
            "t3": re.compile(r"^T3 needs a fresh session\b", re.I)}


def closes(unblocked, needs_human):
    """Does this `unblocked:` text close this `needs_human:` text?"""
    resume = RESUME.match(unblocked)
    if not resume:
        return True                                   # the user's words
    return bool(OWN_STOP[resume.group(1).lower()].match(needs_human))


class BadInput(Exception):
    pass


def read(path, what):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as err:
        raise BadInput(f"cannot read {what} {path}: {err.strerror}")


def sha256(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def same_commit(a, b):
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    return len(a) >= 7 and len(b) >= 7 and (a.startswith(b) or b.startswith(a))


def build(args):
    missing = list(args.add)
    journal = [(m.group(1), m.group(2).strip()) for m in map(LINE.match, read(args.journal, "journal").splitlines()) if m]
    receipt = read(args.receipt, "receipt")
    try:
        merged = json.loads(read(args.merged, "merged review result"))
    except ValueError as err:
        raise BadInput(f"{args.merged} is not JSON: {err}")
    if not isinstance(merged, dict) or "result" not in merged or "reviewers" not in merged:
        raise BadInput(f"{args.merged} is not the output of `check_review.py merge`")
    if not os.path.isdir(args.ev):
        raise BadInput(f"--ev {args.ev} is not a directory")
    if not re.fullmatch(r"[0-9a-f]{64}", args.fingerprint):
        raise BadInput("--fingerprint takes the 64-character value diff_fingerprint.py prints")

    # state
    states = [re.search(r"(?:→|->)\s*([a-z_]+)", text) for prefix, text in journal if prefix == "state"]
    state = states[-1].group(1) if states and states[-1] else None
    if state not in ("review", "done"):
        missing.append(f"state is {state or 'unknown'}, not review or done")

    # needs_human
    opened, closed = [], []
    for i, (prefix, text) in enumerate(journal):
        if prefix != "needs_human":
            continue
        later = next((t for p, t in journal[i + 1:] if p == "unblocked" and closes(t, text)), None)
        if later is None:
            opened.append(text)
            missing.append(f"needs_human open: {text}")
        else:
            closed.append({"needs_human": text, "closed_by": later})

    if any(prefix == "narrowed" for prefix, _ in journal):
        missing.append("an AC was dropped or narrowed (a narrowed: line)")

    # gate
    gate = re.search(r"^GATE (\w+) — mode (scoped|full)", receipt, re.M)
    if not gate:
        raise BadInput(f"{args.receipt} has no `GATE <result> — mode <scoped|full>` line")
    result, mode = gate.groups()
    passed = merged["result"] in PASSING + (ONE_INDEPENDENT,) or (args.tier_s and merged["result"] == TIER_S)
    # locked_files.py prints the tier word `human`; the receipt template writes `human-only tier`. Both are human-only.
    tiers = {"human-only" if tier.startswith("human") else tier
             for tier in re.findall(r"\b(human(?:-only)?|hard|soft)[- ]tier\b", receipt)}
    receipt_tier = re.search(r"^diff:.*\btier:\s*([A-Za-z]+)", receipt, re.M)
    receipt_tier = receipt_tier.group(1) if receipt_tier else None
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
            elif "human-only" in tiers:
                pass        # the human-only item below says it
            elif not passed:
                missing.append("gate is BLOCKED: the locked files wait for a review PASS")
            elif "hard" in tiers and (merged["result"] != "Consensus PASS" or merged.get("stand_in")):
                pass        # the hard-tier item below says it
            elif waiting.group(1) == "lock":
                counts_as_clear = True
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

    # CI
    ci_lines = [text for prefix, text in journal if prefix == "CI"]
    shown = bool(ci_lines) and bool(CI_RUNS.match(ci_lines[-1]))          # the newest line decides, never an older one
    if mode != "full" and (args.ci == "none" or not shown):
        why = ("no CI check" if args.ci == "none" else
               "the newest `CI:` journal line is not `CI: <job> runs <command> (<file>:<line>)`, so nothing shows that a check"
               if ci_lines else "no `CI: <job> runs <command> (<file>:<line>)` journal line shows that a check")
        missing.append(f"{why} runs the test suite and the receipt is scoped: a full-mode CLEAR receipt is needed")
    if args.ci in ("red", "running"):
        missing.append(f"CI: {args.ci}")
    if args.changes_requested:
        missing.append(f"{args.changes_requested} open `changes requested` review(s) on the PR")

    # review
    seats = merged.get("reviewers") or []
    if (args.tier_s or merged["result"] == TIER_S) and receipt_tier != "S":
        missing.append("a tier S review (one reviewer, no scores), but the receipt's `diff:` line "
                       + (f"says `tier: {receipt_tier}`" if receipt_tier else "carries no `tier:`") + ": the full review is needed")
    if args.tier_s:
        if merged["result"] != TIER_S and merged["result"] not in PASSING:
            missing.append(f"merged review result is {merged['result']}")
    else:
        if merged["result"] == ONE_INDEPENDENT:
            who = (seats[0].get("agent") if seats else None) or "one reviewer"
            missing.append(f"only one independent reviewer ({who}) reviewed the diff: a human reviews it on the PR")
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
        if not mech.get("computed") or mech.get("mechanical") != merged.get("mechanical"):
            missing.append("mech-score.json does not match the mechanical score of the merged result")

    # UI images, locks
    if merged.get("ui_images_viewed_by") == "none":
        missing.append("UI proof images were viewed by no independent reviewer")
    if "human-only" in tiers or "awaiting human approval" in receipt:
        missing.append("a human-only locked file awaits human approval on the PR")
    if "hard" in tiers and (merged["result"] != "Consensus PASS" or merged.get("stand_in")):
        missing.append("a hard-tier locked file needs a consensus PASS of two independent reviewers; "
                       "a human approves the locked-file diff on the PR")

    # area evidence that could not be produced here
    for path in sorted(glob.glob(os.path.join(args.ev, "prod-*-unavailable.log"))):
        area = os.path.basename(path)[5:-16]
        if not glob.glob(os.path.join(args.ev, f"prod-{area}-[0-9]*.log")):
            missing.append(f"area {area}: the required run could not be done here (prod-{area}-unavailable.log)")

    # decisions and votes
    votes = {}
    for prefix, text in journal:
        if prefix == "vote_self":
            parts = text.split()
            if len(parts) >= 3 and re.fullmatch(r"Q\d+", parts[0]):
                votes[parts[0]] = (parts[1], parts[2].strip("()"))
    decided = set()
    for prefix, text in journal:
        if prefix != "decision" or not re.search(r"class:\s*big", text):
            continue
        question = re.search(r"\bQ\d+\b", text.split("|")[0])
        if not question:
            missing.append("a big decision: line has no question id (Q<n>)")
            continue
        name = question.group(0)
        decided.add(name)
        if not glob.glob(os.path.join(args.ev, f"vote-{name}-*")):
            missing.append(f"big decision {name} has no vote file in the evidence directory")
        if name not in votes:
            missing.append(f"big decision {name} has no vote_self: line written before the votes")
        else:
            agent, option = votes[name]
            shown = re.search(r"votes:[^|]*?\b" + re.escape(agent) + r"\s*\((\d+)\)", text, re.I)
            if not shown or shown.group(1) != option:
                missing.append(f"big decision {name}: the author's option on the decision: line differs from vote_self:")
    for name in votes:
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

    return {"report": "NOT DONE" if missing else "DONE", "missing": missing, "head": args.head, "diff": args.fingerprint,
            "state": state, "gate": f"{result} ({mode})", "gate_counts_as_clear": counts_as_clear,
            "locked_tiers": sorted(tiers), "ci": args.ci, "merged_result": merged["result"],
            "needs_human_open": opened, "needs_human_closed": closed,
            "red_signal_amended": amended}


def main(argv):
    parser = argparse.ArgumentParser(prog="done_check.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    for flag in ("--journal", "--merged", "--receipt"):
        parser.add_argument(flag, required=True, metavar="FILE")
    parser.add_argument("--ev", required=True, metavar="DIR")
    parser.add_argument("--head", required=True, metavar="SHA")
    parser.add_argument("--fingerprint", required=True, metavar="SHA256")
    parser.add_argument("--ci", required=True, choices=["green", "red", "running", "none"])
    parser.add_argument("--changes-requested", required=True, type=int, metavar="N")
    parser.add_argument("--tier-s", action="store_true")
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
