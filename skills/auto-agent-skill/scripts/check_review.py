#!/usr/bin/env python3
"""Station 5: check one reviewer's answer, and merge two checked answers.

Usage:
  check_review.py check --answer FILE --run-dir DIR --diff NUMBERED_DIFF --receipt FILE --spec FILE --request FILE
                        [--mechanical N] --prompt FILE --plan FILE [--request-ref FILE]... [--signatures FILE]
                        --journal FILE [--derived-signatures FILE] [--callers FILE]
                        [--previous FILE ... --prior-findings FILE [--prior N]] [--proof-dir DIR]
                        [--images-answer FILE --images-run-dir DIR --images-prompt FILE] [--visual-mismatch REASON]
                        [--ev DIR] [--repo DIR [--base SHA] [--head SHA]] [--mobile] [--ext-pay-requested SENTENCE]
                        [--first FILE] [--agent NAME] [--provider NAME] [--model NAME] [--stand-in]
  check_review.py merge --a A.json [--b B.json] --head SHA --diff FINGERPRINT --receipt FILE --journal FILE
                        [--one-independent REASON]
                        [--adjudication FILE --adjudication-run-dir DIR --adjudication-prompt FILE
                         --numbered-diff FILE --repo DIR [--rebuttal FILE --rebuttal-run-dir DIR --rebuttal-prompt FILE]]
  check_review.py verdict --answer FILE --run-dir DIR --receipt FILE --head SHA --diff FINGERPRINT
                        --numbered-diff FILE --ci-file FILE --prompt FILE [--repo DIR] [--first FILE]
  check_review.py plan-lists --plan FILE --diff NUMBERED_DIFF [--signatures FILE] [--derived-signatures FILE]
  check_review.py prior-findings --previous FILE [--previous FILE ...]

`plan-lists` prints the review's PLAN_LISTS block (reviewers.md step 1): three
heading lines, `## Files the plan names that the diff does not touch` (the
`files_to_change` paths not marked `optional`), `## Files the diff touches
that the plan does not name` and `## Changed public signatures` (the plan's
`changed_signatures`, then each derived signature whose name the plan does
not list, marked `(derived)`), each followed by its entries (paths sorted) or
`none`, a blank line between. `check` with --plan requires the prompt's
PLAN_LISTS block to be exactly that text for its --plan, --diff,
--signatures and --derived-signatures, and refuses one without --plan.

`check` applies review.md section 8 to one answer file, fail closed, and prints
one JSON object. It decides nothing by taste: it only checks what the text
defines.
  - The answer is the untouched output of its call: --run-dir is the
    directory `run_logged.py start` wrote; its out.log must equal --answer
    byte for byte, and its `cmdline` is copied into the output. That call
    ran through `preflight.py wrap --agent <agent> … -- <CLI>`, the CLI
    that agent's (claude, grok, agy), else exit 2: `agent` and `provider`
    (anthropic, xai, google) are taken from it; --agent and --provider,
    if given, must agree. --answer is that run's copy in $EV, named
    `review-w<wave>-r<round>-<agent>[-retry].out`. A run that did not
    exit 0 is TRANSPORT (`run_exit`). `effort` is the reasoning effort that
    command line shows (`--reasoning-effort`/`--effort`; `default` without
    one); a value under `low` or unknown, or any effort on `agy`, is exit 2,
    and so is a Claude or Grok call (images included) under the task's
    effort, check_plan.effort_needed (`high` on M and L or with a SEC,
    DATA or AUTH area, else `medium`), `low` aside (below). --mechanical
    is required on M and L only (XS and S read no `effective`: null).
    An answer produced at `low` is never a seat (no call is made at low; a
    timeout is retried at medium): with no blocking finding it is TRANSPORT (`class` `low_effort`,
    never re-asked; `inconclusive` says to seat another provider where
    allowed, else `needs_human: review the diff — <agent> answered only at
    low effort`); with one it is a REJECT that is never re-asked and never
    adjudicated. An image-only answer at `low` cannot be used (exit 2).
    The output also carries `receipt_sha256`, which merge compares.
  - Bound inputs. --plan is required on every tier, S and XS included (the
    PLAN block is sent on every tier); the changed public signatures are the `changed_signatures`
    list of its one fenced ```json block (none, or no such field, is exit 2),
    and --signatures, when given, must hold the same list, one per line.
    With --repo, --diff must be byte for byte `git diff <receipt base>
    <receipt head> | numbered_diff.py`, --base the receipt's base and --head
    its head (or `trial merge of:`). --prompt (the prompt file
    build_prompt.py wrote) is required: its sha256 must be one the run
    recorded in `<run dir>/prompt` (any of its lines) or `<run dir>/stdin`,
    and it must hold, as build_prompt.py wrote them (inline, or spilled with
    the same sha256): --diff as its DIFF block, --spec as SPEC, --request as
    REQUEST, each --request-ref as a REQUEST_REF[_<n>] block (when the
    spec has `request_ref=<file> sha256=<hash>`, each such reference needs
    its own --request-ref, the file with that sha256 or a copy with that
    file's name, e.g. the redacted one under $W/io/; none given is exit 2),
    an AREA_EVIDENCE[_<n>] block naming each prod-<AREA>-*.log the receipt's
    `area evidence:` line lists (else exit 2), and a RECEIPT
    block that begins with --receipt; PLAN = --plan (the plan file,
    unchanged); PRIOR_FINDINGS = --prior-findings, exactly when --previous
    holds a finding. A spilled block must be, under the run's recorded `cwd`, the file
    `.aas/blocks/<NAME>.txt` with the size and sha256 its note gives. The
    output also records `request_sha256`, `spec_sha256`, `request_ref_sha256`
    (a list, one per --request-ref, in order) and `prior_findings_sha256`:
    each the sha256 of the block body sent (UTF-8, no trailing newline;
    build_prompt.prompt_block). done_check.py compares `request_sha256` and
    `spec_sha256` with build_prompt.request_block / spec_block of the
    journal, and `request_ref_sha256` with the REQUEST_REF bodies of the
    spec line's `request_ref=` files; this script itself only binds each
    --request-ref to the prompt and to the spec line (above). For a re-run by done_check.py it records the call: `argv`
    (its arguments as given), `inputs_sha256` ({each argument that names a
    file: its sha256}), `ext_pay_requested`, `prior_severity` and `previous`, `callers_file`
    and `callers_sha256`, `signatures_sha256`, `derived_signatures_sha256`,
    `proof_dir` and `mobile`. The prompt must also be, byte for byte, what
    build_prompt.rebuild writes for its blocks (station review, the seat's
    agent): rules changed by hand are exit 2. Its `Read budget:` must be at
    least review.md §4's for --diff (12 plus 4 per changed file, at most 60).
    PLAN_LISTS must be what `plan-lists` prints for those inputs (below). The output records
    `plan_sha256`, `diff_sha256`, `diff_verified`, `prompt_sha256` and
    `signatures_required`; merge refuses seats whose plan or diff differ, a
    seat checked without --repo, one without --plan, and one
    whose `prompt_sha256` is null or not recorded by its run.
  - DECISIONS. `decisions_sha256` is the sha256 of the prompt's DECISIONS
    block body (null when it has none), which done_check.py compares with
    build_prompt.decisions_block of the journal before the seat's `call:`
    line. --journal is required, and the script checks it itself: the block
    must be exactly build_prompt.decisions_block(<journal lines>, until=<the
    index of the NEWEST `call:` line naming this answer file or --run-dir, as
    build_prompt.call_index finds it>, or the whole journal when there is
    none yet), and --request and --spec must be build_prompt.request_block
    and spec_block of the same lines, else exit 2.
  - Citations: every line named exists (from 1, a range forward and inside
    the file with --repo); `base:` only for a file the diff modifies or
    deletes, checked on the base (--base, else the receipt's base). Each
    changed production file is looked for literally in the evidence, so a
    path with brackets, spaces or non-ASCII letters (C-quoted by git) can be
    cited as written. A citation token is read as written, then, when that
    is not a valid citation, once more without the punctuation of the prose
    around it (`(src/a.py:40)`, `"src/a.py:40".`; a leading `.` stays): the
    lines it names are checked the same way. A score is a whole number.
  - Which IDs must be answered: the fixed items (REVERSIBLE included); one
    `AC-n` per `AC-n:` of the SPEC file, one per line or the one-line
    `spec:` form (`AC-1: …; AC-2: …`), as check_plan.py reads them (none is exit 2
    unless the receipt says `tier: S`); `ORACLE-RED` when the receipt
    carries `behavioral_red_unproven`; `BEHAVIOUR-CHANGE` when the receipt's
    kind is refactor or config; `PLAN-OMISSION` and `DIFF-SCOPE` on every
    tier (every review prompt carries the approved plan as its PLAN
    block, tier XS and S included, and --plan is always given); `PLAN-TEST` and `PLAN-COMPLETENESS` on tier XS (a `yes`: a hunk
    line or `path:1`; a `no`: a hunk line); `ROOT-CAUSE` on a bug fix
    (`bugfix=y` on the SPEC, or a `root_cause:` entry anywhere in --journal; a
    `yes` and a `no` each a hunk line; on another task a `no` is listed in
    `ignored_items` and a `yes` counts); `PROD-UNDECLARED` always; each `PROD-*` item of an area on the
    receipt's `risk areas:` line (`PROD-<AREA>[-<suffix>]`, and
    PROD-SECRET-EXPOSED on every task); every `UI-*` item when
    that line names UI; the six `STORE-*` items when the receipt's `store:`
    line is not `not applicable` (or with --mobile; no `store:` line is
    exit 2). The PROD and UI item
    lists and the PROD severities (P0 only when the cell is exactly `P0`) are
    read from the tables of references/production.md and references/ui.md.
    An answer for a PROD, UI or STORE item of those tables that was not
    asked (an area the task does not have) is not an unknown ID: a `no` is
    listed in `ignored_items`; a `yes` is a finding at the item's severity.
    ROOT-CAUSE is required when the SPEC says `bugfix=y` or the journal
    holds a `root_cause:` entry anywhere (before or after the call; a
    `bugfix=` value other than y or n is exit 2); `merge` refuses a seat
    whose `call:` line a `root_cause:` entry follows (stale) and, on a bug
    fix, a seat not asked ROOT-CAUSE.
  - Citations: `path:line` or `path:start-end` must fall inside a hunk of the
    numbered diff. `base:path:line` (an unchanged line of a file the diff
    modifies, on the base) and `head:path:line` (a real line of a file at
    --head in --repo) count only beside a hunk citation. Items with their own
    evidence kind are checked by that kind: a `path:1` for an omission,
    `not located — <rule>`, a sentence quoted word for word from the request
    (--request and every --request-ref), `image:<file>`,
    `evidence:<file>:<line>` (a file on the receipt, in --ev and named in
    the AREA_EVIDENCE block(s) of the prompt sent (a file the reviewer
    was never sent is no evidence), the line within its 100-line excerpt;
    without --ev, such a citation or a receipt that lists a prod-*.log is
    exit 2), `plan:risk_areas` (PROD-ROLLOUT and
    PROD-PRIV only: the area's entry in the plan's JSON `risk_areas`).
  - A `no` needs a citation on: the P0 fixed items and `AC-n` (a hunk line);
    `SPEC-DRIFT` (`AC-1: "<sentence>"; AC-2: …`, one verbatim sentence per
    AC; on every tier also, for each `not covered: "<s>" — <reason>` entry
    of the SPEC file whatever its reason (check_plan.parse_spec),
    `not covered: "<s>"` (or `context: "<s>"`) quoted word for word:
    without it the `no` is not accepted);
    `PROD-*` (a hunk line, or `evidence:`; when a `prod-<AREA>-<n>.log`
    of the item's area is on the receipt, `evidence:` of that file is
    required); `UI-*` (a hunk line or `image:`).
  - REVERSIBLE `yes` (it must name `Q<n>`) is not a rework finding: it is
    listed in `irreversible`, and merge prints it in `reversible_no`.
  - With --ext-pay-requested (the request's sentence asking for the link,
    verbatim), a STORE-EXT-PAY `yes` is not a P1: it goes to `needs_human`.
    A STORE-DEMO `yes` (sign-in touched, no demo path shown) is never a P1
    either: it goes to `needs_human` as `provide a store demo account — …`.
  - --visual-mismatch REASON: the seat's UI-VISUAL `no` describes what the
    images do not show; the seat counts as `unable_to_view`. The script
    finds a mismatch itself too: a UI-VISUAL `no` must quote, for every
    image it names, one visible text of 3 characters or more in double
    quotes (else inconclusive); a quoted text that is not in that image's
    text rendering (`<image stem>.txt` in --proof-dir, case and spaces
    ignored), or an image with no rendering beside it, makes the seat
    `unable_to_view` with `visual_mismatch: auto — …`. A rendering that
    says `text rendering: none` is not compared.
  - Scores: G1..G7 once each, 0..100; under 100 needs a reason; under 95 needs
    a `path:line` in a hunk; exactly 100 needs the `path:line` examined.
    A receipt of tier S skips them (`no_scores`). Tier XS scores exactly G1,
    G3, G4 and G6, plus G2 and G5 when the diff changes a production file
    (`files_to_look_at`), by the same rules; a standard under 90, or a mean
    of those scored under 95, fails the reviewer (REJECT, `reject_kind` SCORE: with one
    reviewer nothing can adjudicate it), and `llm_avg` and `effective` stay
    null.
  - `issues`: objects, each with its own id (not a checklist or standard id),
    a severity P0|P1|P2, a description; a P0/P1 located inside a hunk. An
    issue and a checklist `yes` of the same category at the same start line
    are one finding (heaviest severity, the issue's description kept).
    A P2 whose description, proposed fix or category states a defect
    (check_plan.p2_promotes, DEFECT_SIGNALS: the plan convergence's own rule)
    is a P1 (`promoted_from: P2`, `promoted_by`), checked and adjudicated as
    one. So is a documentation PLAN-OMISSION (P2) whose evidence states one
    or names an AC id, the oracle or the red_signal.
  - Every changed production file is looked at: a passing answer must cite,
    somewhere in its evidence (answers, scores, issues, prior), one line of
    each production file the diff changes (gate_receipt.is_production with
    the plan's `production_paths`, of its old or its new path, so a file
    renamed out of production code counts; a file with no added or removed
    line aside), every one of them: more than 20 such files is exit 2 with
    `diff_too_large: split the change` (also from `plan-lists`, before any
    call), never a reviewer that looks at only some: a hunk line, or a real line of the file at --head (`path:line`
    or `head:path:line`) or on the base (`base:path:line`). Each file it
    does not cite is the missing item `<agent> did not look at <file>`: the
    answer is not a PASS (INCONCLUSIVE, then NO_RESULT). The output lists
    `files_to_look_at` and `not_looked_at`.
  - `caller_searches`: a passing answer must list one entry (signature,
    command, count) for every changed public signature of the plan (a line
    of --signatures that is the word `none` is the empty list), and for every signature of
    --derived-signatures ($EV/signatures-derived.txt, one per line, text
    after ` — ` or a tab ignored) whose name the plan does not list. A
    receipt whose `signatures: <n> derived` line has n > 0 needs that file,
    with n entries. `caller_coverage` is `none` (no
    signature), `author_search` with --callers (the seat was given the
    author's callers.txt; each command it reports must be the command of a
    `## <signature> — <command>` heading of that file) and, fail closed,
    when the list is missing, else `own`. An entry covers a line when the
    last identifier before `(` of both is the same (`Cart.add_item(x)` and
    `add_item`) and its command contains it.
  - PRIOR_FINDINGS (prior_severities, prior_list, previous_items): one
    --previous per `audit_rework:` entry since the newest `plan_approved:`
    (in $EV: `review-merged-w<w>-r<r>.json`, a copy of that round's merged
    result, or `merge-verdict-r<k>.json` for a BLOCK), each checked against
    the files that produced it. They give F1..Fn and each one's severity
    (never the author: --prior-severity is refused); --prior-findings must
    be what `prior-findings` prints for them, and the `prior` list must
    answer every F. An `UPHELD` (or unanswered) finding blocks at that
    severity: a P0 counts as a P0, a P1 as a P1. An upheld P2 counts as a
    P1: review.md lets no `UPHELD` entry pass. The `P0` and `P1` counts of
    the output include them; each such finding carries `original_severity`.
  - --images-answer FILE is the answer file of this reviewer's image-only
    call (reviewers.md, "Proof images", route 2), with its own
    --images-run-dir. It holds one JSON block with one `answers` entry,
    `UI-VISUAL`, and nothing else; that entry replaces the `UI-VISUAL` entry
    of --answer and is checked by the same rules. It must come from the same
    reviewer and round: a run of the same agent that exited 0, named
    `images-w<wave>-r<round>-<agent>[-retry].out`, whose prompt
    (--images-prompt, required) that run recorded (`images_prompt_sha256`), byte for
    byte what build_prompt.py --station images writes for its blocks. Its effort is
    `images_effort`; `effort` is `low` when either run was. An image-only
    answer that cannot be used is exit 2: run `check` without it, and the
    reviewer's own `UI-VISUAL` answer stands.

The output carries `answer_file` and `answer_sha256`, the sha256 of the
answer file's bytes as they are on disk (and `images_answer_file`,
`images_answer_sha256` and `images_run_dir` with --images-answer);
done_check.py compares them.

Verdicts: PASS, REJECT, INCONCLUSIVE (ask once more, sending `reask`),
NO_RESULT (an unsubstantiated pass: handle as a transport failure) and
TRANSPORT (no JSON block, or the run did not exit 0). The re-asked answer
is named `…-retry.out` and is checked with --first FILE, the check output
of the first answer: required for a `-retry` answer and refused for any
other; that first check must be of the same agent, wave and round, against
the same receipt, with verdict INCONCLUSIVE, and its answer file must sit
beside this one with the hash it recorded (else exit 2). On a re-asked
answer a malformed answer with blocking content becomes REJECT, its
findings marked `not located`; a second answer that dropped a blocking
finding of the first, or that no longer fails on score where the first did,
is discarded: the first result is kept, as a REJECT. The `irreversible` and
`needs_human` entries of the first answer are kept.

`merge` applies the table of review.md section 10 to two check outputs and
prints the content of review-merged.json. --journal is the task journal: a
seat whose provider (from its run) is that of an author (the newest `spec:`
line's `author=`, every `session: start <agent>`, each with or without a
time stamp, and preflight.json's `author`: done_check.py's own rule) is a
stand-in, and one not checked with --stand-in is exit 2; an author that
cannot be told is exit 2. Each seat's newest `call:` line must be in the
journal, with no line after it that changes what it reviewed (a newer
`spec:` or `narrowed:` line, or one build_prompt.request_changing accepts),
else exit 2: review again (the journal is read as whole entries,
build_prompt.journal_entries: a continuation line belongs to its entry). A
PASS, INCONCLUSIVE or NO_RESULT seat at `low` effort is exit 2, and a REJECT
at `low` effort makes the result REWORK, never an adjudication; an
adjudication or rebuttal run at `low` gave no answer. The output records `author_providers`,
`journal_sha256`, `one_independent_given`, and, as `check` does, `argv` (the
call's arguments as given) and `inputs_sha256` (the sha256 of each argument
that names a file), so done_check.py can run the same call again. --receipt is the receipt every seat
was checked against (its sha256 must match; recorded as `receipt_sha256`):
its tier and its `locked files:` line; --head must be its `head:` (or
`trial merge of:`) sha and --diff its `diff:` fingerprint, 64 hex. Each seat's
agent and provider are re-derived from its recorded command line (a check
file that names others is exit 2); "two providers" compares those. Each
`reviewers` entry carries `check_file`, `check_sha256`, `effort` and
`ignored_items`. A blocking finding that cannot be rebutted (a P0, ORACLE-RED,
BEHAVIOUR-CHANGE, SPEC-DRIFT, PROD-UNDECLARED, SCOPE-HARD, one citing a
hard-tier or human-only file of that line, a UI-VISUAL finding when the
passing seat did not view the images) makes the result REWORK at once;
otherwise `adjudicate` lists the exact `issue_id`s the adjudicator answers.
A REWORK holding a verified SPEC-DRIFT once the task's one re-plan is spent
(replan_used) adds its question to `needs_human` (review.md §11).
With --adjudication (and --rebuttal, the answers to its REBUTs; left out,
none is withdrawn) it computes which findings survive: a finding is removed
only by a REBUT with a verified citation followed by a WITHDRAW. Each file is
bound like a check answer: the out.log of its run directory byte for byte,
run by the CLI of the seat that must answer it (the adjudication by the
passing seat's, the rebuttal by the rejecting seat's), its copy in the
directory of --a ($EV) named `<adjudication|rebuttal>-w<wave>-r<round>-<agent>.out`,
else exit 2; a run that did not exit 0 gave no answer, so every finding survives. `bound`
records each file's sha256 and `effort` each run's effort. Each is bound to
its prompt too: --adjudication-prompt and --rebuttal-prompt (required with
their answer) must be prompts their runs recorded, each byte for byte what
build_prompt.py --station adjudication|rebuttal writes for its blocks; the
adjudication prompt holds --numbered-diff as its DIFF block and a FINDINGS
block naming every id of `adjudicate`; the rebuttal prompt holds a FINDINGS
block naming every id the adjudication REBUTs, each with that REBUT's
evidence. `bound_prompts` records each file's prompt sha256. The citation is
verified against --numbered-diff (the numbered diff the reviewers saw) and
--repo (a checkout that holds --head); both are required with
--adjudication. Every citation of the REBUT must be a line inside a hunk of
the diff, a real line of a file at --head (`path:line` or `head:path:line`),
or `image:<file>` naming an image the adjudicating reviewer itself viewed (a
`base:` citation counts only beside one of these); anything else, or no
citation, counts as CONCUR.
A tier S or XS receipt takes one seat (tier XS: not a stand-in, and checked
with --plan and the XS items and scores of `check`: a seat without them,
or without PLAN-OMISSION and DIFF-SCOPE, is exit 2); a PASS is `PASS (tier
S, one reviewer)` or `PASS (tier XS, one reviewer)`, with no merged score
(the XS seat's scores are in its `reviewers` entry). A REBUT of an adjudication may cite
`base:path:line` beside a hunk line: it is checked on the receipt's base.
--one-independent REASON (with --a only) is the review of reviewers.md,
"One independent reviewer": the other agent is excluded by policy and no
stand-in is allowed. A PASS becomes `PASS (one independent reviewer)`: it is
never auto-merged and never approves a hard-tier lock; when the report may
be DONE is the rule of handover.md (a human closes its `needs_human` entry).
Two PASS seats with a stand-in seated are `PASS (one independent reviewer)`
too, never `Consensus PASS` (reviewers.md, The stand-in): `needs_human` gets
`review the diff — only <independent agent> reviewed it (stand-in seated)`,
and the score is the independent seat's.
A passing result lists in `needs_human` the human work it still needs:
`review the diff — only <agent> reviewed it (<reason>)` with
--one-independent; `audit the callers of the changed public signatures — …`
when a seat's caller coverage is `author_search` and no seat's is `own` (two
such seats make the result `PASS (one independent reviewer)`); and each
seat's `needs_human` entry. `reversible_no` lists every `Q<n>` a seat
answered REVERSIBLE `yes` for.

`verdict` checks the independent merge verdict (handover.md, closing step 5)
and prints the content of $EV/merge-verdict-r<k>.json. The answer is
`merge-r<k>-<agent>[-retry].out` in $EV, the out.log of --run-dir byte for
byte, run through `preflight.py wrap` (agent and provider from it, as for
`check`); a `-retry` needs --first, the verdict output of the first answer
of that agent and round, which was MALFORMED and whose answer holds no
BLOCK. --diff must be the receipt's `diff:`, and --head the PR head: the
receipt's `trial merge of:` sha when it has one, else its `head:` (exit 2).
The numbered diff is always the receipt's base..head (with a trial merge, the
trial-merge commit); with --repo it must be byte for byte `git diff <base>
<head> | numbered_diff.py`. --prompt is required: its sha256 must be one the
run recorded, and it must hold the DIFF, RECEIPT and CI_CHECKS blocks of
--numbered-diff, --receipt and --ci-file, as build_prompt.py wrote them
(inline or spilled), and be byte for byte what build_prompt.py --station
merge writes for its blocks. The answer holds exactly one
JSON object {"verdict": "APPROVE_MERGE"|"BLOCK", "head", "diff", "checked":
[CI, RECEIPT, DIFF, SECRETS, NO_AUTO_MERGE, SCOPE], "blockers": [{"kind",
"location", "problem", "fix"}]}; a location is a `path:line` inside a hunk of
--numbered-diff, `ci:<name>` of a check in --ci-file (`gh pr checks --json
name,state,…`) or `receipt:<text>` found in the receipt. `result`:
  - BLOCK when any JSON object of the answer (found by decoding at every
    `{`, nested ones included) says BLOCK or lists a blocker, even malformed
    and even from a run that did not exit 0 (a BLOCK is never lost; an
    unverified blocker has `verified: false`);
  - APPROVE_MERGE only for one block saying APPROVE_MERGE with no blocker,
    `checked` exactly the six items once each, the --head and --diff echoed, from a run that
    exited 0 at an effort other than `low`;
  - MALFORMED otherwise (re-ask once with `-retry`, then the next agent as round k+1).

Exit codes, check: 0 the answer is well formed (PASS or REJECT); 1 it is
malformed or the run failed (the verdict says what to do); 2 bad input
(also any input file that cannot be read or parsed: never a traceback).
Exit codes, merge: 0 a result was computed; 2 bad input.
Exit codes, verdict: 0 a well-formed APPROVE_MERGE or BLOCK; 1 MALFORMED, or
a BLOCK with `reasons`; 2 bad input.
"""
import argparse
import hashlib
import html
import inspect
import json
import os
import re
import subprocess
import sys

FIXED = {"TEST-BRANCH": "P0", "HARDCODED": "P0", "SECRET": "P0", "ASSERT": "P0", "GATE-CI": "P0",
         "STUB": "P1", "SPEC-DRIFT": "P1", "REVERSIBLE": "decision"}
# store.md §4 (rules:store-items, which the review prompt includes): six items. STORE-DEMO `yes` is human work (a
# store demo account), never a P1 to rework: it goes to needs_human, as done_check.py matches it.
STORE = ["STORE-ACCOUNT-DELETE", "STORE-SIWA", "STORE-EXT-PAY", "STORE-PLACEHOLDER", "STORE-IOS-002", "STORE-DEMO"]
STORE_DEMO_HUMAN = "provide a store demo account — STORE-DEMO at {}"
PROD_BUILTIN = {"PROD-DATA": "P1", "PROD-API": "P1", "PROD-PERF": "P1", "PROD-RELY": "P1", "PROD-OBS": "P1",
                "PROD-SEC": "P0", "PROD-PRIV": "P1", "PROD-MONEY": "P0", "PROD-ROLLOUT": "P1", "PROD-DEP": "P1",
                "PROD-INFRA": "P1", "PROD-DATA-LOSS": "P0", "PROD-SECRET-EXPOSED": "P0", "PROD-INFRA-DESTROY": "P0",
                "PROD-UNDECLARED": "P1"}
# Asked on every task, like PROD-UNDECLARED (production.md §3); its `no` needs the evidence of these areas' logs.
ALWAYS_ASKED = {"PROD-SECRET-EXPOSED"}
# The areas of an item; any other `PROD-<AREA>[-<suffix>]` item belongs to <AREA>.
ITEM_AREAS = {"PROD-SECRET-EXPOSED": {"OBS", "INFRA", "PRIV", "SEC"}}
PLAN_CITABLE = {"ROLLOUT", "PRIV"}                         # areas whose `no` may cite plan:risk_areas
UI_BUILTIN = ["UI-STATES", "UI-A11Y", "UI-ERGO", "UI-TOKENS", "UI-LAYOUT", "UI-COPY", "UI-L10N", "UI-VISUAL", "UI-PROOF"]
STANDARDS = ["G1", "G2", "G3", "G4", "G5", "G6", "G7"]
# A bug fix (`bugfix=y` on the spec, or a `root_cause:` line anywhere in the journal) is asked whether the diff patches a
# caller instead of the function the root cause names (review.md §5); answered on any other task, a `no` is set aside
ROOT_CAUSE = {"ROOT-CAUSE": "P1"}
# Tier XS: one reviewer, who also answers two plan items and scores G1, G3, G4 and G6, plus G2 and G5 when the diff
# changes a production file (review.md §5, §6)
XS_ITEMS = {"PLAN-TEST": "P1", "PLAN-COMPLETENESS": "P1"}
XS_STANDARDS = ["G1", "G3", "G4", "G6"]
XS_PRODUCTION = ["G2", "G5"]
XS_FLOOR = 90                                              # each XS standard at least 90 (review.md §9) ...
XS_MEAN = 95                                               # ... and their mean at least 95: nobody adjudicates it
PLAN_ITEMS = {"PLAN-OMISSION": "P1", "DIFF-SCOPE": "P1"}   # every tier (the PLAN block is always sent)
LOOK_CAP = 20                                              # review.md §3, §7: over 20 production files, diff_too_large
OMISSION = {"PLAN-OMISSION", "STUB", *XS_ITEMS}            # plus every AC-n
NOT_REBUTTABLE = {"ORACLE-RED", "BEHAVIOUR-CHANGE", "SPEC-DRIFT", "PROD-UNDECLARED"}
DOC_EXT = (".md", ".markdown", ".rst", ".adoc")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif")
CITE = re.compile(r"^(base:)?(\S+?):(\d+)(?:-(\d+))?(?:\s.*)?$", re.S)
# The punctuation a citation written in prose sits in, `(src/a.py:40)`, `"src/a.py:40".` or `[src/a.py:40],`. A
# leading `.` is never stripped (`./src/a.py`, `.github/ci.yml` are paths); a token is read as written first.
CITE_OPEN = "([{<\"'`\u201c\u2018,;:"
CITE_CLOSE = ")]}>\"'`\u201d\u2019.,;:"
ORDER = {"P0": 0, "P1": 1, "P2": 2}
PASSING = ("Consensus PASS", "PASS after adjudication", "PASS (tier S, one reviewer)", "PASS (tier XS, one reviewer)",
           "PASS (one independent reviewer)")
EXCERPT = 100                                              # AREA_EVIDENCE shows a file's last 100 lines, numbered from 1
EFFORTS = ("low", "medium", "high", "xhigh", "max")        # any other value is under low or unknown: refused
# An answer produced at `low` is transport, never a seat; no call is made at low (review.md §8)
LOW_EFFORT = "low"


def low_effort_note(agent):
    """What to do when a seat's only answer ran at low effort (review.md §8, reviewers.md "When an agent cannot be
    called")."""
    return (f"{agent} answered only at low effort: a low-effort answer is never a review seat (review.md §8); seat "
            "another provider where reviewers.md allows it (\"When an agent cannot be called\"), else write "
            f"`needs_human: review the diff — {agent} answered only at low effort`")
LOCK_ENTRY = re.compile(r"^(.+?) (\S+) ([0-9a-f]{4,}|-) — (hard tier|human-only tier|soft tier)\b")   # `-`: deleted


def item_areas(name):
    return ITEM_AREAS.get(name) or {name.split("-")[1]}


AGENT_CLI = {"claude": ("claude", "anthropic"), "grok": ("grok", "xai"), "antigravity": ("agy", "google")}
AGENT_NAMES = "|".join(AGENT_CLI)


def xs_standards(production_files):
    """The standards a tier XS reviewer scores: G2 and G5 too when the diff changes a production file."""
    return sorted(XS_STANDARDS + (XS_PRODUCTION if production_files else []), key=STANDARDS.index)


def call_of(cmdline):
    """(agent, the CLI's own arguments) of a recorded command line. Every reviewer call runs through
    `preflight.py wrap --agent <agent> … -- <CLI> …` (confinement and a clean environment); a command line that does
    not, or whose CLI is not that agent's, is exit 2."""
    for i, arg in enumerate(cmdline[:-1]):
        if os.path.basename(arg) == "preflight.py" and cmdline[i + 1] == "wrap":
            rest = cmdline[i + 2:]
            if "--" not in rest:
                raise BadInput("the recorded command line runs preflight.py wrap with no `--` before the CLI")
            own, cli = rest[:rest.index("--")], rest[rest.index("--") + 1:]
            agent = next((v.split("=", 1)[1] if v.startswith("--agent=") else own[k + 1] for k, v in enumerate(own)
                          if v.startswith("--agent=") or (v == "--agent" and k + 1 < len(own))), None)
            if agent not in AGENT_CLI or not cli or os.path.basename(cli[0]) != AGENT_CLI[agent][0]:
                raise BadInput(f"the recorded call runs {cli[0] if cli else 'nothing'} under preflight.py wrap --agent "
                               f"{agent}: the agent must be one of {', '.join(AGENT_CLI)} and the CLI its own")
            return agent, cli
    raise BadInput("the recorded call did not run through `preflight.py wrap` (reviewers.md, step 5): an unconfined "
                   "call is not a review")


def cli_args(cmdline):
    return call_of(cmdline)[1]


def cli_name(cmdline):
    return os.path.basename(cli_args(cmdline)[0])


def effort_of(cmdline):
    """The reasoning effort a call ran at, from its recorded command line (`default` without an effort flag).
    Fail closed: a value under `low` or unknown, or any effort flag on Antigravity (never lowered), is exit 2."""
    args, found = cli_args(cmdline), None
    for i, arg in enumerate(args):
        for flag in ("--reasoning-effort", "--effort"):
            if arg == flag and i + 1 < len(args):
                found = args[i + 1]
            elif arg.startswith(flag + "="):
                found = arg.split("=", 1)[1]
    if found is None:
        return "default"
    if cli_name(cmdline) == "agy":
        raise BadInput(f"the Antigravity call ran with effort {found!r}: its effort is never lowered (reviewers.md)")
    if found.strip().lower() not in EFFORTS:
        raise BadInput(f"the call ran with effort {found!r}: a reviewer call runs at medium; no call at low; a timeout "
                       "is retried at medium (reviewers.md)")
    return found.strip().lower()


def effort_rule(cmdline, tier, plan_text):
    """The call's effort is at least check_plan.effort_needed of the plan and the receipt's tier (`high` on M and L or
    with a SEC, DATA or AUTH area; `medium` on XS and S otherwise): check_plan.effort_short, one rule. Else exit 2."""
    rules = sibling("check_plan")
    if not (hasattr(rules, "effort_needed") and hasattr(rules, "effort_short")):
        raise BadInput("check_plan.py has no effort_needed/effort_short: the call's effort cannot be checked")
    blocks = PLAN_BLOCK.findall(plan_text or "")
    try:
        plan = json.loads(blocks[0]) if len(blocks) == 1 else None
    except ValueError:
        plan = None
    short = rules.effort_short(cli_name(cmdline), cli_args(cmdline)[1:], rules.effort_needed(plan, tier))
    if short:
        raise BadInput(short)


def locked_paths(receipt):
    """Hard-tier and human-only paths of the receipt's `locked files:` line. Fail closed: no line, or an entry that
    does not parse, is exit 2."""
    line = next((l.strip() for l in receipt.splitlines() if l.strip().startswith("locked files:")), None)
    if line is None:
        raise BadInput("the receipt has no `locked files:` line")
    value, paths = line[len("locked files:"):].strip(), set()
    if value == "none":
        return paths
    for entry in value.split(" · "):
        match = LOCK_ENTRY.match(entry.strip())
        if not match:
            raise BadInput(f"cannot read the locked-files entry {entry.strip()[:120]!r} of the receipt")
        if match.group(4) != "soft tier":
            paths.add(match.group(1))
    return paths


def cited_paths(location):
    """Every file path a citation field names (`base:`/`head:` prefixes dropped)."""
    return {path[2:] if path.startswith("./") else path
            for path in re.findall(r"(?:^|[\s;,`])(?:base:|head:)?([^\s;:,`]+):\d+", str(location))}


def start_of(location):
    """`path:line` of a location (the start of a range; `base:`/`head:` kept) so one finding cited two ways is one."""
    match = re.match(r"^((?:base:|head:)?\S+?:\d+)", str(location).strip().strip("`"))
    return match.group(1) if match else str(location).strip()


def bare_cite(token):
    """A citation token without the punctuation of the prose around it: leading `( [ { < " ' ` , ; :` and curly
    quotes, trailing `) ] } > " ' ` . , ; :` and curly quotes (`(src/a.py:40).` -> `src/a.py:40`). A leading `.` stays."""
    return str(token or "").strip().lstrip(CITE_OPEN).rstrip(CITE_CLOSE).strip()


class BadInput(Exception):
    pass


def read(path, what):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as err:
        raise BadInput(f"cannot read {what} {path}: {err.strerror}")


def read_bytes(path, what):
    """The file as it is on disk: what its sha256 is taken from (done_check.py hashes the same bytes)."""
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError as err:
        raise BadInput(f"cannot read {what} {path}: {err.strerror}")


def reference_items():
    """PROD and UI items from the reference tables; the built-in lists when the files are not there."""
    refs = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "references")
    prod, ui, source = dict(PROD_BUILTIN), list(UI_BUILTIN), "built-in"
    try:
        with open(os.path.join(refs, "production.md"), encoding="utf-8") as handle:
            rows = re.findall(r"^\| `(PROD-[A-Z]+(?:-[A-Z]+)*)` \|.*\|\s*([^|]*?)\s*\|\s*$", handle.read(), re.M)
        with open(os.path.join(refs, "ui.md"), encoding="utf-8") as handle:
            ui_rows = re.findall(r"^\| `(UI-[A-Z0-9]+)` \|", handle.read(), re.M)
        if rows and ui_rows:
            prod = {name: ("P0" if cell.strip() == "P0" else "P1") for name, cell in rows}
            prod.setdefault("PROD-UNDECLARED", "P1")
            ui, source = list(dict.fromkeys(ui_rows)), "references"
    except OSError:
        pass
    return prod, ui, source


# ---------------------------------------------------------------- the diff

def parse_diff(text):
    """Return {path: {"old": set, "new": set, "modified": bool}} keyed by old and new path."""
    files, record, old_no, new_no, old_path = {}, None, None, None, None
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            record, old_no, old_path = None, None, None
        elif old_no is None and line.startswith("--- "):
            old_path = header_path(line)
        elif old_no is None and line.startswith("+++ "):
            new_path = header_path(line)
            record = {"old": set(), "new": set(), "modified": bool(old_path and new_path),
                      "deleted": bool(old_path and not new_path)}
            for path in (old_path, new_path):
                if path:
                    files[path] = record
        elif line.startswith("@@"):
            match = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", line)
            if match and record is not None:
                old_no, new_no = int(match.group(1)), int(match.group(2))
        elif record is not None and old_no is not None:
            if len(line) >= 14 and line[6] == "|" and re.match(r"^ *(\d+|-)\|(\d+|-) *$", line[:13]):
                old, new = line[:6].strip(), line[7:13].strip()      # numbered_diff.py
                if old != "-":
                    record["old"].add(int(old))
                if new != "-":
                    record["new"].add(int(new))
            elif line.startswith("+"):
                record["new"].add(new_no)
                new_no += 1
            elif line.startswith("-"):
                record["old"].add(old_no)
                old_no += 1
            elif line.startswith(" "):
                record["old"].add(old_no)
                record["new"].add(new_no)
                old_no, new_no = old_no + 1, new_no + 1
    return files


def header_path(line):
    value = line[4:].split("\t")[0].strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        value = c_unquote(value[1:-1])
    if value == "/dev/null":
        return None
    return value[2:] if value[:2] in ("a/", "b/") else value


def c_unquote(text):
    """git's C-quoted path (core.quotePath): `\\ooo` octal bytes, `\\t`, `\\n`, `\\"`, `\\\\` -> the real UTF-8 path."""
    out, i, escapes = bytearray(), 0, {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            octal = re.match(r"[0-7]{3}", text[i + 1:i + 4])
            if octal:
                out.append(int(octal.group(0), 8) & 0xFF)
                i += 4
                continue
            if text[i + 1] in escapes:
                out.append(escapes[text[i + 1]])
                i += 2
                continue
        out += ch.encode("utf-8")
        i += 1
    return out.decode("utf-8", "replace")


class Context:
    def __init__(self, args):
        self.files = parse_diff(read(args.diff, "numbered diff"))
        if not self.files:
            raise BadInput(f"{args.diff} holds no diff (is it the numbered diff of the branch?)")
        self.receipt = read(args.receipt, "receipt") if args.receipt else ""      # `merge` has neither
        tier = re.search(r"\btier:\s*([A-Z]+)", self.receipt)
        self.tier = tier.group(1) if tier else None
        self.plan = read(args.plan, "plan") if args.plan else ""
        self.request = "\0".join(normal(read(path, "request")) for path in [args.request] + args.request_ref) if args.request else ""
        self.ev = args.ev
        self.need_ev = bool(args.receipt)        # `check`: an `evidence:` citation without --ev is exit 2
        if self.ev and not os.path.isdir(self.ev):
            raise BadInput(f"--ev {self.ev} is not a directory")
        self.repo, self.base, self.rev = args.repo, args.base, getattr(args, "head", None) or "HEAD"
        self.images, self.inactive = [], {}       # inactive: known items of areas the task does not have
        self.sent_evidence = None                 # `check`: the AREA_EVIDENCE text the prompt sent
        self.promotion, self.context = Promotion(), []     # P2 promotion; the not-covered sentences
        self.proof_dir = args.proof_dir
        if args.proof_dir:
            if not os.path.isdir(args.proof_dir):
                raise BadInput(f"--proof-dir {args.proof_dir} is not a directory")
            self.images = sorted(n for n in os.listdir(args.proof_dir) if n.lower().endswith(IMAGE_EXT))

    def classify(self, token):
        """One citation token -> (kind, detail). Kinds: hunk, base, head, file1, image, evidence, plan, notlocated, bad.
        A token is read as written; when that is `bad`, it is read once more without the punctuation around it
        (bare_cite: `(src/a.py:40)`, `"src/a.py:40".`), and that reading counts when it is not `bad`. Every line it names
        is still checked: only the brackets, quotes and trailing marks of prose are dropped."""
        first = self.classify_one(token)
        if first[0] != "bad":
            return first
        bare = bare_cite(token)
        if bare and bare != str(token).strip().strip("`").strip():
            second = self.classify_one(bare)
            if second[0] != "bad":
                return second
        return first

    def classify_one(self, token):
        token = token.strip().strip("`").strip()
        low = token.lower()
        if low.startswith("not located"):
            return "notlocated", token[len("not located"):].strip(" :—-")
        if low.startswith("head:"):
            if self.repo_line(token[5:]):
                return "head", start_of(token)
            return "bad", f"{token.split()[0]} is not a line of a file at the reviewed head"
        if low.startswith("plan:"):
            if re.match(r"^plan:\s*risk_areas\b", token, re.I) and self.plan_areas() is not None:
                return "plan", "risk_areas"
            return "bad", "plan: citations take the form plan:risk_areas, and the plan needs a JSON `risk_areas` field"
        if low.startswith("image:"):
            name = token[6:].strip().split(" ")[0].strip("—-,;")
            rest = token[6:].strip()[len(name):].strip(" —-:")
            return ("image", (os.path.basename(name), rest)) if os.path.basename(name) in self.images else ("bad", f"image {name} is not in the proof set")
        if low.startswith("evidence:"):
            match = re.match(r"^evidence:\s*([^\s:]+)(?::(\d+))?", token, re.I)
            if not match:
                return "bad", "evidence: needs a file name"
            name = os.path.basename(match.group(1))
            if not self.ev:
                if self.need_ev:
                    raise BadInput(f"the answer cites evidence:{name}: pass --ev, the evidence directory")
                return "bad", "an evidence: citation cannot be checked here"
            if name not in self.receipt:
                return "bad", f"evidence file {name} is not on the receipt"
            if self.sent_evidence is None or not names_file(self.sent_evidence, name):
                return "bad", (f"evidence file {name} was not in the AREA_EVIDENCE block of the prompt sent: a reviewer "
                               "cites only evidence it was given")
            if not os.path.isfile(os.path.join(self.ev, name)):
                return "bad", f"evidence file {name} is not in the evidence directory"
            if not match.group(2):
                return "bad", f"evidence:{name} needs a line number"
            with open(os.path.join(self.ev, name), "rb") as handle:
                lines = len(handle.read().splitlines())
            if not 1 <= int(match.group(2)) <= min(lines, EXCERPT):
                return "bad", f"evidence:{name}:{match.group(2)} is not a numbered line of its excerpt (1-{min(lines, EXCERPT)})"
            return "evidence", name
        match = CITE.match(token)
        if not match:
            return "bad", "not a path:line citation"
        path = match.group(2)[2:] if match.group(2).startswith("./") else match.group(2)
        return self.path_line(match.group(1), path, int(match.group(3)), int(match.group(4) or match.group(3)))

    def path_line(self, is_base, path, start, end):
        """A `[base:]path:start[-end]` citation -> (kind, detail): base, hunk, file1 or bad. Every line it names must
        exist: 1 <= start <= end, and with --repo end is within the file (on the base for base:, at the head or the
        base for a hunk line, which may be on either side)."""
        record = self.files.get(path)
        if not 1 <= start <= end:
            return "bad", f"{path}:{start}-{end} names no line (lines count from 1, a range runs forward)"
        if is_base:
            if not record or not (record["modified"] or record.get("deleted")):
                return "bad", f"base:{path} is not a file this diff modifies or deletes"
            if not (self.repo and self.base):
                return "bad", f"base:{path}:{start} cannot be checked: base: citations need --repo and the base"
            if end > (self.length(self.base, path) or 0):
                return "bad", f"base:{path}:{start} does not exist on the base"
            return "base", f"{path}:{start}"
        if record and any(n in record["old"] or n in record["new"] for n in range(start, min(end, start + 5000) + 1)):
            if self.repo and end > max(self.length(self.rev, path) or 0, self.length(self.base, path) or 0
                                       if self.base else 0):
                return "bad", f"{path}:{start}-{end} runs past the end of the file"
            return "hunk", f"{path}:{start}"
        if start == end == 1 and (record or (self.plan and path in self.plan) or self.in_repo(path)):
            return "file1", f"{path}:1"
        return "bad", f"{path}:{start} is outside the diff"

    def length(self, rev, path):
        """The number of lines of `path` at `rev` in --repo (None when it is not there); cached."""
        cache = self.__dict__.setdefault("_lengths", {})
        if (rev, path) not in cache:
            done = subprocess.run(["git", "-C", self.repo, "show", f"{rev}:{path}"], capture_output=True)
            data = done.stdout
            cache[(rev, path)] = (data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
                                  if done.returncode == 0 else None)
        return cache[(rev, path)]

    def plan_areas(self):
        """The plan's `risk_areas` field read from its JSON block: {AREA: text}, or None when there is none."""
        if not hasattr(self, "_areas"):
            self._areas = None
            for block in json_objects(self.plan, {"risk_areas"}):
                value, found = block["risk_areas"], {}
                for entry in value if isinstance(value, list) else [value] if isinstance(value, (dict, str)) else []:
                    if isinstance(entry, str):
                        match = re.match(r"^\s*([A-Z]{2,})\b", entry)
                        if match:
                            found[match.group(1)] = entry
                    elif isinstance(entry, dict):
                        named = [str(v) for k, v in entry.items() if k in ("area", "name", "id")]
                        if named:
                            found[named[0].strip().upper()] = json.dumps(entry)
                        elif entry is value:
                            found.update({str(k).upper(): json.dumps(v) for k, v in entry.items()})
                self._areas = found
                break
        return self._areas

    def in_repo(self, path):
        if not self.repo:
            return False
        return subprocess.run(["git", "-C", self.repo, "cat-file", "-e", f"{self.rev}:{path}"], capture_output=True).returncode == 0

    def repo_line(self, token):
        """Does `path:line` (or `path:start-end`) name real lines of a file at self.rev in the repo?"""
        match = CITE.match(token.strip().strip("`").strip())
        if not match or match.group(1) or not self.repo:
            return False
        path = match.group(2)[2:] if match.group(2).startswith("./") else match.group(2)
        return self.real_lines(path, int(match.group(3)), int(match.group(4) or match.group(3)))

    def real_lines(self, path, start, end):
        """Are start..end real lines of `path` at self.rev in --repo?"""
        return bool(self.repo) and 1 <= start <= end <= (self.length(self.rev, path) or 0)

    def tokens(self, evidence):
        return [t for t in re.split(r"[;\n]|,(?=\s*(?:base:|image:|evidence:|\S+:\d))", str(evidence or "")) if t.strip()]

    def cites(self, evidence):
        return [self.classify(t) for t in self.tokens(evidence)]

    def quoted(self, evidence):
        sentence = normal(str(evidence or "")).strip("\"'“”‘’ ")
        return len(sentence) >= 12 and sentence in self.request

    def rendering_mismatch(self, image, quotes):
        """Why the quoted texts of an image's description do not match its text rendering (ui.md §5), or None.
        No rendering beside the image: it cannot be checked, so it is not viewed. `text rendering: none`: not compared."""
        path = os.path.join(self.proof_dir or "", os.path.splitext(image)[0] + ".txt")
        if not os.path.isfile(path):
            return f"{image} has no text rendering {os.path.basename(path)} to check its description against"
        text = normal(html.unescape(read(path, "text rendering"))).lower()
        if text.startswith("text rendering: none"):
            return None
        absent = [q for q in quotes if normal(q).lower() not in text]
        return (f"image:{image} quotes {', '.join(json.dumps(q, ensure_ascii=False) for q in absent)}, not in "
                f"{os.path.basename(path)}") if absent else None

    def traces(self, evidence):
        """SPEC-DRIFT `no`: `AC-1: "<sentence>"; AC-2: "<sentence>"` -> the AC numbers whose sentence is verbatim in the request."""
        return {int(label[3:]) for label, text in drift_parts(evidence) if label.startswith("AC-") and self.quoted(text)}

    def context_quoted(self, evidence):
        """SPEC-DRIFT `no`: the sentences given as `not covered: "<sentence>"` (or `context: "<sentence>"`), whitespace
        normalised, each as written and without one enclosing pair of quotes. The caller compares them exactly with
        the SPEC's not-covered sentences, so a sentence that begins or ends with a quote, or a short one, can be quoted."""
        found = set()
        for label, text in drift_parts(evidence):
            if label == "context":
                found |= {normal(text), unquote_one(normal(text))}
        return found


def drift_parts(evidence):
    """The parts of a SPEC-DRIFT `no` evidence: [(label, text)], label `AC-<n>` or `context` (written `not covered:`
    or `context:`). An `AC-<n>:` opens a part anywhere; the other label only at the start or after a `;`, so a quoted
    sentence that holds the words is not cut. Each text runs to the next part, without the separators around it."""
    text = str(evidence or "")
    marks = sorted([(m.start(), m.end(), f"AC-{int(m.group(1))}") for m in re.finditer(r"\bAC-(\d+)\s*:", text)]
                   + [(m.start(1), m.end(), "context")
                      for m in re.finditer(r"(?:^|;)\s*(context|not\s+covered)\s*:", text, re.I)])
    parts = []
    for k, (start, end, label) in enumerate(marks):
        stop = marks[k + 1][0] if k + 1 < len(marks) else len(text)
        parts.append((label, text[end:stop].strip().rstrip(";,").strip()))
    return parts


def normal(text):
    return re.sub(r"\s+", " ", text).strip()


def unquote_one(text):
    """`text` without one enclosing pair of quotes ("…", “…”, '…', ‘…’), when it has one."""
    for left, right in (('"', '"'), ("“", "”"), ("'", "'"), ("‘", "’")):
        if len(text) >= 2 and text[0] == left and text[-1] == right:
            return text[1:-1].strip()
    return text


def quoted_texts(text):
    """The texts quoted in double quotes ("…" or “…”) in a description."""
    return [a or b for a, b in re.findall(r'"([^"\n]+)"|“([^”\n]+)”', str(text))]


# ---------------------------------------------------------------- the answer

def json_objects(text, keys, nested=False):
    """The JSON objects in the text that have one of `keys`, found by decoding at each `{` (a `{` in prose, such as
    "`fn main() {`", does not hide what follows). Top-level only: decoding goes on after an object found; with
    `nested`, every object at every `{` (the scan done_check.py uses for a verdict)."""
    decoder, blocks, i = json.JSONDecoder(), [], text.find("{")
    while i >= 0:
        try:
            value, end = decoder.raw_decode(text, i)
        except ValueError:
            i = text.find("{", i + 1)
            continue
        if isinstance(value, dict) and set(keys) & set(value):
            blocks.append(value)
        i = text.find("{", i + 1 if nested else end)
    return blocks


def json_blocks(text):
    """Every top-level JSON object in the text that looks like a review answer."""
    return json_objects(text, {"answers", "scores", "issues", "prior"})


def expected_ids(args, ctx, prod, ui):
    ids = dict(FIXED)
    # one `AC-n:` per line, or the one-line `spec:` form (`AC-1: … ; AC-2: …`), as check_plan.py reads them
    acs = sorted({int(n) for n in re.findall(r"(?:^|(?<=[\s|;]))AC-(\d+)\s*:", read(args.spec, "spec"))})
    if not acs and ctx.tier != "S":
        raise BadInput(f"{args.spec} has no `AC-n:` line (only a docs-only tier S task may have none)")
    ids.update({f"AC-{n}": "P1" for n in acs})
    ctx.acs = acs
    receipt = ctx.receipt
    if "behavioral_red_unproven" in receipt:
        ids["ORACLE-RED"] = "P1"
    kind = re.search(r"\bkind:\s*([a-z]+)", receipt)
    if kind and kind.group(1) in ("refactor", "config"):
        ids["BEHAVIOUR-CHANGE"] = "P1"
    if args.plan:                 # required on every tier (required_signatures: --plan is never absent)
        ids.update(PLAN_ITEMS)
    if bug_fix(args):
        ids.update(ROOT_CAUSE)
    if ctx.tier == "XS":
        ids.update(XS_ITEMS)
    ids["PROD-UNDECLARED"] = "P1"
    areas_line = next((l for l in receipt.splitlines() if l.strip().startswith("risk areas:")), None)
    if areas_line is None:
        raise BadInput("the receipt has no `risk areas:` line")
    areas = set(re.findall(r"\b[A-Z]{2,}\b", areas_line))
    ctx.areas = areas
    for name, severity in prod.items():
        if name != "PROD-UNDECLARED" and (name in ALWAYS_ASKED or item_areas(name) & areas):
            ids[name] = severity
    if "UI" in areas:
        ids.update({name: "P1" for name in ui})
    store_line = next((l for l in receipt.splitlines() if l.strip().startswith("store:")), None)
    if store_line is None:
        raise BadInput("the receipt has no `store:` line")
    if re.search(r"\bprod-[A-Z]+-(?:\d+|unavailable)\.log\b", receipt) and not args.ev:
        raise BadInput("the receipt lists area evidence (prod-*.log): pass --ev, the evidence directory")
    if args.mobile or "not applicable" not in store_line:        # a mobile receipt implies --mobile
        ids.update({name: "P1" for name in STORE})
    # known items of an area this task does not have: the prompt lists them all; an answer for one is not asked for
    known = {**prod, **{name: "P1" for name in ui}, **{name: "P1" for name in STORE}, **ROOT_CAUSE}
    ctx.inactive = {name: severity for name, severity in known.items() if name not in ids}
    return ids


BUGFIX_FIELD = re.compile(r"(?<![\w.-])bugfix\s*=\s*([^\s|;,]*)", re.I)


def bugfix_flag(spec_text, where="the SPEC"):
    """The spec line's `bugfix=y|n` field: True for y, False for n or no field (done_check.py makes a missing
    field an item). Fail closed: any other value (`bugfix=`, `bugfix=maybe`) is exit 2, and when the field is given
    more than once a single `y` decides."""
    values = [v.strip().lower() for v in BUGFIX_FIELD.findall(str(spec_text or ""))]
    bad = [v for v in values if v not in ("y", "n")]
    if bad:
        raise BadInput(f"{where} has `bugfix={bad[0]}`: the spec line's field is `bugfix=y` or `bugfix=n` (SKILL.md, "
                       "station 0)")
    return "y" in values


def bug_fix(args):
    """Is this task a bug fix for the seat's review? True when the SPEC sent (--spec, bound to the journal's
    spec_block before the seat's call) says `bugfix=y`, or when the journal (--journal) holds a non-empty
    `root_cause:` entry ANYWHERE (build_prompt.journal_entries; an entry written after the seat's `call:`
    line counts too, and `merge` then refuses that seat as stale). Fail closed: a journal that cannot be read, a
    build_prompt.py without journal_entries, or a `bugfix=` value other than y or n, is exit 2."""
    spec = getattr(args, "spec", None)
    if bugfix_flag(read(spec, "spec") if spec else "", f"--spec {spec}"):
        return True
    return journal_root_cause(args.journal)


def journal_root_cause(journal):
    """True when the journal holds a non-empty `root_cause:` entry anywhere (read as whole entries)."""
    entries = getattr(builder(), "journal_entries", None)
    if entries is None:
        raise BadInput("build_prompt.py has no journal_entries: the journal cannot be read (review.md §8)")
    return any(prefix == "root_cause" and text.strip() for prefix, text in entries(journal_text(journal)))


def check_answer(args, ctx, block, ids, problems, visual=None, raised=None):
    """Fill `problems` (the reasons the answer is inconclusive) and return the parsed facts.

    `visual` is the `UI-VISUAL` entry of the image-only answer, when there is one: it replaces this answer's own.
    `raised` maps F<n> to the severity that prior finding was raised at."""
    facts = {"yes": [], "findings": [], "upheld": [], "ui_visual": "n/a", "scores": {}, "images": [], "irreversible": [],
             "human": [], "ignored": [], "mismatch": None}
    seen = {}
    answers = block.get("answers")
    if not isinstance(answers, list):
        problems.append("`answers` is missing or not a list")
        answers = []
    for entry in answers:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            problems.append("an `answers` entry has no id")
            continue
        name, answer, evidence = entry["id"].strip(), str(entry.get("answer", "")).strip().lower(), entry.get("evidence", "")
        if name == "UI-VISUAL" and visual is not None:
            answer, evidence = str(visual.get("answer", "")).strip().lower(), visual.get("evidence", "")
        if name in seen:
            problems.append(f"{name}: answered twice")
            continue
        seen[name] = answer
        inactive = name not in ids and name in ctx.inactive
        if inactive and answer != "yes":
            facts["ignored"].append(name)     # an item of an area the task does not have: not asked, recorded
            continue
        if inactive:                          # a defect reported under it still counts (fail closed)
            ids = {**ids, name: ctx.inactive[name]}
        if name not in ids:
            problems.append(f"{name}: unknown ID")
            continue
        allowed = ("yes", "no", "unable_to_view") if name == "UI-VISUAL" else ("yes", "no")
        if answer not in allowed:
            problems.append(f"{name}: answer must be one of {', '.join(allowed)}")
            continue
        cites = ctx.cites(evidence)
        kinds = {kind for kind, _ in cites}
        located = next((detail for kind, detail in cites if kind in ("hunk", "file1")), None)
        if name == "REVERSIBLE":
            if answer == "yes":
                decision = re.search(r"\bQ\d+\b", str(evidence))
                if not decision:
                    problems.append("REVERSIBLE: a `yes` must name the big decision `Q<n>` and why its chosen option cannot be undone")
                facts["irreversible"].append({"decision": decision.group(0) if decision else "not located",
                                              "reason": str(evidence)[:600]})
            continue
        if name == "UI-VISUAL" and not inactive:
            named = [detail for kind, detail in cites if kind == "image"]
            facts["images"] = [image for image, _ in named]
            if args.visual_mismatch:
                if answer != "no":
                    raise BadInput(f"--visual-mismatch is for a UI-VISUAL `no`; this answer is `{answer}`")
                facts["ui_visual"], facts["images"] = "unable_to_view", []    # what it describes is not what the images show
                continue
            if answer == "unable_to_view":
                facts["ui_visual"] = "unable_to_view"
                continue
            facts["ui_visual"] = "viewed"
            if answer == "yes":
                ok = any(len(text) >= 8 for _, text in named)
                if not ok:
                    problems.append("UI-VISUAL: a `yes` needs `image:<file>` from the proof set with a description of the faulty region")
                facts["yes"].append(finding(name, ids[name], f"image:{named[0][0]}" if named else "not located", ok))
            else:
                missing = [image for image in ctx.images if image not in facts["images"]]
                if not ctx.images:
                    raise BadInput("the task has the UI area: pass --proof-dir with this commit's proof images")
                unquoted = [image for image, text in named if not any(len(q.strip()) >= 3 for q in quoted_texts(text))]
                if missing or any(len(text) < 8 for _, text in named):
                    problems.append("UI-VISUAL: a `no` must name every proof image with what is visible in it; missing: "
                                    + (", ".join(missing) or "a description"))
                    facts["ui_visual"] = "partial"
                elif unquoted:
                    problems.append("UI-VISUAL: a `no` must quote, for every image, one visible text of 3 characters or "
                                    "more in double quotes (`image:<file> — <screen>, <state>, \"<visible text>\"`); "
                                    "without one: " + ", ".join(unquoted))
                    facts["ui_visual"] = "partial"
                else:                         # the description must match the image's text rendering (ui.md §5, §6)
                    why = [r for r in (ctx.rendering_mismatch(image, quoted_texts(text)) for image, text in named) if r]
                    if why:
                        facts["ui_visual"], facts["images"] = "unable_to_view", []
                        facts["mismatch"] = "auto — " + "; ".join(why)
            continue
        omission = name in OMISSION or name.startswith("AC-")
        area = (name.startswith("PROD-") and name != "PROD-UNDECLARED") or name.startswith("UI-")
        if answer == "yes":
            if name == "SPEC-DRIFT":
                ok = ctx.quoted(evidence)
                where = "request"
                why = "a `yes` must quote one sentence of the request word for word"
            else:
                ok = "hunk" in kinds or (omission and "file1" in kinds) or \
                     (area and ("file1" in kinds or any(k == "notlocated" and len(d) >= 12 for k, d in cites)))
                where = located or "not located"
                why = "a `yes` needs evidence of the kind this item requires (" + bad_reasons(cites) + ")"
            if not ok:
                problems.append(f"{name}: {why}")
            severity, promoted = ids[name], None
            if name == "PLAN-OMISSION" and ok and all(d.split(":")[0].lower().endswith(DOC_EXT) for k, d in cites if k in ("hunk", "file1")):
                # a documentation omission is a P2, unless it names an AC, the oracle or the red_signal, or states
                # a defect (review.md §5, §7): then it is a P1 like any other promoted P2
                promoted = ctx.promotion.reason(evidence, omission=True)
                severity = "P1" if promoted else "P2"
            item = {**finding(name, severity, where if ok else "not located", ok), "evidence": str(evidence)[:600]}
            if promoted:
                item.update(promoted_from="P2", promoted_by=promoted)
            if name == "STORE-EXT-PAY" and args.ext_pay_requested:
                facts["human"].append(f"confirm the external payment link is permitted — STORE-EXT-PAY at {item['location']}")
            elif name == "STORE-DEMO":
                facts["human"].append(STORE_DEMO_HUMAN.format(item["location"]))
            else:
                facts["yes"].append(item)
        elif name == "SPEC-DRIFT":
            missing = [f"AC-{n}" for n in ctx.acs if n not in ctx.traces(evidence)]
            if missing:
                problems.append("SPEC-DRIFT: a `no` must quote, for every AC, the sentence of the request it traces to, "
                                f"word for word: `AC-1: \"<sentence>\"; AC-2: \"<sentence>\"` (missing or not verbatim: {', '.join(missing)})")
            unquoted = [s for s in ctx.context if s not in ctx.context_quoted(evidence)]
            if unquoted:                      # every tier, every not-covered sentence (review.md §7)
                problems.append("SPEC-DRIFT: a `no` must also quote, word for word, each `not covered:` sentence of "
                                "the SPEC block (a context sentence, `restates`, `out of scope per`, any reason): "
                                "`…; not covered: \"<sentence>\"` (missing: "
                                + "; ".join(json.dumps(s, ensure_ascii=False) for s in unquoted) + ")")
        elif name.startswith("AC-"):
            if "hunk" not in kinds:
                problems.append(f"{name}: a `no` must cite the diff line that implements it or the line of its test in the diff ({bad_reasons(cites)})")
        elif name.startswith("PROD-"):
            logs = {a for a in item_areas(name) & ctx.areas if re.search(rf"\bprod-{a}-\d+\.log\b", ctx.receipt)}
            cited = {d.split("-")[1] for k, d in cites if k == "evidence" and re.match(r"^prod-[A-Z]+-\d+\.log$", d)}
            planned = {a for a in item_areas(name) & PLAN_CITABLE if "plan" in kinds and len(ctx.plan_areas().get(a, "")) >= 20}
            if logs and not logs & cited:
                problems.append(f"{name}: a `no` must cite `evidence:prod-<AREA>-<n>.log:<line>` of {', '.join(sorted(logs))}, "
                                f"whose run is on the receipt ({bad_reasons(cites)})")
            elif not logs and not ("hunk" in kinds or "evidence" in kinds or planned):
                problems.append(f"{name}: a `no` must cite a diff line, `evidence:<file>:<line>` of the area evidence"
                                + (" or `plan:risk_areas` (its entry for the area)" if item_areas(name) & PLAN_CITABLE else "")
                                + f" ({bad_reasons(cites)})")
        elif FIXED.get(name) == "P0" or name in XS_ITEMS or name in ROOT_CAUSE:
            if "hunk" not in kinds:
                problems.append(f"{name}: a `no` must cite the diff line examined for it ({bad_reasons(cites)})")
        elif name.startswith("UI-"):
            if not ("hunk" in kinds or "image" in kinds):
                problems.append(f"{name}: a `no` must cite a diff line or `image:<file>` ({bad_reasons(cites)})")
    for name in ids:
        if name not in seen:
            problems.append(f"{name}: not answered")

    # issues
    issues = block.get("issues", [])
    if not isinstance(issues, list):
        problems.append("`issues` is not a list")
        issues = []
    misplaced = blocking = 0
    taken = set(seen) | set(STANDARDS)
    for entry in issues:
        if not isinstance(entry, dict):
            problems.append("an `issues` entry is not an object")
            continue
        name, severity = str(entry.get("id", "")).strip() or "R?", str(entry.get("severity", "")).strip().upper()
        category, location = str(entry.get("category", "")).strip(), str(entry.get("location", "")).strip()
        if name in taken or not str(entry.get("id", "")).strip():
            problems.append(f"{name}: an issue needs its own id (R1, R2, …), used once and not a checklist or standard id")
        taken.add(name)
        if severity not in ORDER:
            problems.append(f"{name}: severity must be P0, P1 or P2")
            severity = "P1"
        promoted = None
        if severity == "P2":                  # review.md §7: a P2 that states a defect is a mislabelled P1
            promoted = ctx.promotion.reason(str(entry.get("description", "")),
                                            proposed_fix=entry.get("proposed_fix"), category=category)
            severity = "P1" if promoted else severity
        if category == "STORE-EXT-PAY" and args.ext_pay_requested and severity != "P0":
            facts["human"].append(f"confirm the external payment link is permitted — STORE-EXT-PAY at {start_of(location)}")
            continue
        if category == "STORE-DEMO" and severity != "P0":
            facts["human"].append(STORE_DEMO_HUMAN.format(start_of(location)))
            continue
        if not str(entry.get("description", "")).strip():
            problems.append(f"{name}: no description")
        cites = ctx.cites(location)
        kinds = {kind for kind, _ in cites}
        loose = category in OMISSION or category.startswith(("AC-", "PROD-", "UI-"))
        ok = "hunk" in kinds or (loose and ("file1" in kinds or "notlocated" in kinds or "image" in kinds))
        if severity in ("P0", "P1"):
            blocking += 1
            if not ok:
                misplaced += 1
                problems.append(f"{name}: location {location or '(empty)'} is not inside a hunk of the diff ({bad_reasons(cites)})")
        facts["findings"].append({**finding(name, severity, location if ok else "not located", ok), "category": category,
                                  "description": str(entry.get("description", ""))[:600],
                                  **({"promoted_from": "P2", "promoted_by": promoted} if promoted else {})})
    if blocking and misplaced == blocking:
        problems.append("every blocking finding cites the wrong place")

    # prior findings
    if args.prior:
        prior = block.get("prior")
        answered = {}
        for entry in prior if isinstance(prior, list) else []:
            if isinstance(entry, dict):
                answered[str(entry.get("id", "")).strip()] = entry
        for n in range(1, args.prior + 1):
            name = f"F{n}"
            entry = answered.get(name)
            status = str(entry.get("status", "")).strip().upper() if entry else ""
            if status not in ("VERIFIED_FIXED", "UPHELD"):
                problems.append(f"{name}: not answered with VERIFIED_FIXED or UPHELD")
                facts["upheld"].append(upheld(name, raised[name], "not located", False))
                continue
            kinds = {kind for kind, _ in ctx.cites(entry.get("evidence", ""))}
            if status == "VERIFIED_FIXED":
                if "hunk" not in kinds:
                    problems.append(f"{name}: VERIFIED_FIXED must cite the diff line that fixes it")
            else:
                ok = bool(kinds & {"hunk", "file1", "notlocated", "image"}) or ctx.quoted(entry.get("evidence", ""))
                if not ok:
                    problems.append(f"{name}: UPHELD needs the evidence kind of the original item")
                facts["upheld"].append(upheld(name, raised[name], str(entry.get("evidence", "")) if ok else "not located", ok))

    # scores
    if args.standards:
        scores = block.get("scores")
        got = {}
        for entry in scores if isinstance(scores, list) else []:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("id", "")).strip()
            if name in got:
                problems.append(f"{name}: scored twice")
                continue
            got[name] = entry
        for name in got:
            if name not in args.standards:
                problems.append(f"{name}: not a standard scored on this tier (score exactly {', '.join(args.standards)})")
        for name in args.standards:
            entry = got.get(name)
            score = entry.get("score") if entry else None
            if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 100:
                problems.append(f"{name}: no score between 0 and 100")
                continue
            if isinstance(score, float) and not score.is_integer():
                problems.append(f"{name}: a score is a whole number from 0 to 100, not {score!r}")
                continue
            score = int(score)
            facts["scores"][name] = score
            reason = str(entry.get("deduction_reason", "")).strip()
            cited = [d for k, d in ctx.cites(entry.get("evidence", "")) if k == "hunk"]
            # A citation inside the reason's prose, its enclosing punctuation dropped (classify reads it bare too)
            cited += [d for piece in reason.split(";") for token in re.findall(r"\S+:\d+(?:-\d+)?", piece)
                      for k, d in [ctx.classify(token)] if k == "hunk"]
            if score < 100 and not reason:
                problems.append(f"{name}: a score under 100 needs a deduction reason")
            if score == 100 and not cited:
                problems.append(f"{name}: a score of 100 needs the path:line examined, inside a hunk")
            if score < 95 and not cited:
                problems.append(f"{name}: a score under 95 needs a path:line inside a hunk")
            if score < 95:
                facts["findings"].append({**finding(name, "score", cited[0] if cited else "not located", bool(cited)),
                                          "category": name, "description": reason[:600], "score": score})
    return facts


def finding(name, severity, location, verified):
    return {"id": name, "severity": severity, "location": location, "verified": verified}


def upheld(name, raised, location, verified):
    """An UPHELD prior finding blocks at the severity it was raised at; an upheld P2 blocks as a P1 (no UPHELD passes)."""
    return {**finding(name, "P0" if raised == "P0" else "P1", location, verified), "original_severity": raised}


def prior_severities(args):
    """{F<n>: severity} of the PRIOR_FINDINGS block, read from --previous, never from the author (review.md §3, §8).
    The journal's `audit_rework:` entries since the newest `plan_approved:` (before this seat's `call:` line) each need
    one --previous, in order; --prior-findings must be exactly what `prior-findings` prints for them (sent exactly when
    it holds a finding), and --prior, when given, their number. Anything else is exit 2."""
    if args.prior_severity:
        raise BadInput("--prior-severity is not read: each F<k>'s severity comes from --previous (review.md §8)")
    if args.prior < 0:
        raise BadInput("--prior takes the number of PRIOR_FINDINGS entries sent")
    bp = builder()
    lines = journal_lines(args.journal)
    entries = bp.journal_entries(bp.journal_slice(lines, bp.call_index(lines, run=args.run_dir, answer=args.answer)))
    rounds = 0
    for prefix, _ in entries:
        rounds = 0 if prefix == "plan_approved" else rounds + (prefix == "audit_rework")
    if len(args.previous) != rounds:
        raise BadInput(f"the journal has {rounds} `audit_rework:` line(s) since `plan_approved:`, and {len(args.previous)} "
                       "--previous: pass, in order, the result file of each such round ($EV/review-merged-w<wave>-"
                       "r<round>.json, or $EV/merge-verdict-r<k>.json for a merge verdict BLOCK)")
    folder = os.path.dirname(os.path.abspath(args.answer))
    for path in args.previous:
        if os.path.dirname(os.path.abspath(path)) != folder:
            raise BadInput(f"--previous {path}: pass the file in $EV ({folder}), beside the answer")
    found = prior_list(args.previous)
    if args.prior and args.prior != len(found):
        raise BadInput(f"--prior {args.prior}: --previous holds {len(found)} finding(s)")
    args.prior = len(found)
    if bool(found) != bool(args.prior_findings):
        raise BadInput("--prior-findings (the PRIOR_FINDINGS block file sent) goes with --previous exactly when its "
                       f"rounds hold a finding ({len(found)} here)")
    if found and read(args.prior_findings, "PRIOR_FINDINGS block file").rstrip("\n") != prior_text(found):
        raise BadInput(f"--prior-findings {args.prior_findings} is not what `check_review.py prior-findings` prints "
                       "for --previous: write the block with it, build the prompt again and call again")
    return {name: severity for name, severity, _ in found}


PREVIOUS_NAME = re.compile(r"^(review-merged-w\d+-r\d+|merge-verdict-r\d+)\.json$")


def prior_list(paths):
    """[(F<k>, severity, block line)]: the findings the rounds of `paths` sent to rework, in order, numbered from F1
    (review.md §11). A score finding is P0 under 70, else P1; an UPHELD F<k> of a later round is that earlier F."""
    out = []
    for path in paths:
        for item in previous_items(path):
            name = str(item.get("id", ""))
            if "original_severity" in item and re.fullmatch(r"F\d+", name):
                if int(name[1:]) > len(out):
                    raise BadInput(f"--previous {path}: {name} is upheld there but no earlier --previous raised it")
                continue
            severity = str(item.get("severity"))
            if severity == "score":
                score = item.get("score")
                severity = "P1" if isinstance(score, int) and not isinstance(score, bool) and score >= 70 else "P0"
            elif severity not in ORDER:
                raise BadInput(f"--previous {path}: finding {name} has severity {severity!r}")
            text = normal(str(item.get("description") or item.get("evidence") or ""))[:600]
            fid = f"F{len(out) + 1}"
            out.append((fid, severity, f"{fid} {severity} {item.get('category') or name} "
                                        f"{normal(str(item.get('location') or 'not located'))} — {text}"))
    return out


def prior_text(found):
    return "\n".join(line for _, _, line in found)


def previous_items(path):
    """The findings one earlier round sent to rework, checked against what produced them (exit 2 otherwise):
    a `review-merged-w<w>-r<r>.json` that ended REWORK, each of its `rework_findings` a finding of its seats' check
    files (beside it, with the sha256 it records), all of them when nothing was adjudicated and every P0 in any case;
    or a `merge-verdict-r<k>.json` that said BLOCK, its blockers read again from its answer file (beside it, same
    sha256): `MERGE-<kind>` at P0 for secret, security or an unknown kind, else P1; `ci:` and `receipt:` ones aside."""
    name, folder = os.path.basename(path), os.path.dirname(os.path.abspath(path))
    if not PREVIOUS_NAME.match(name):
        raise BadInput(f"--previous {path}: name it review-merged-w<wave>-r<round>.json (a copy of that round's "
                       "review-merged.json) or merge-verdict-r<k>.json")
    try:
        data = json.loads(read(path, "previous result"))
    except ValueError as err:
        raise BadInput(f"--previous {path} is not JSON: {err}")
    if not isinstance(data, dict):
        raise BadInput(f"--previous {path} is not a result object")

    def beside(record, field, what):
        named = os.path.join(folder, os.path.basename(str(record.get(field) or "")))
        if not record.get(field) or hashlib.sha256(read_bytes(named, what)).hexdigest() != record.get(
                field.replace("_file", "_sha256")):
            raise BadInput(f"--previous {path}: its {what} {record.get(field)} is not beside it with the sha256 it "
                           "records")
        return named
    if name.startswith("merge-verdict"):
        if data.get("result") != "BLOCK":
            raise BadInput(f"--previous {path}: a merge verdict sends findings to rework only when it says BLOCK")
        text = read_bytes(beside(data, "answer_file", "answer file"), "answer").decode("utf-8", "replace")
        items = []
        for block in json_objects(text, {"verdict", "blockers"}, nested=True):
            for entry in block.get("blockers") if isinstance(block.get("blockers"), list) else []:
                entry = entry if isinstance(entry, dict) else {"problem": str(entry)}
                location, kind = str(entry.get("location", "")).strip(), str(entry.get("kind", "")).strip().lower()
                if not location.lower().startswith(("ci:", "receipt:")):
                    items.append({"id": f"MERGE-{kind}", "category": f"MERGE-{kind or 'unknown'}", "location": location,
                                  "severity": "P1" if kind in BLOCKER_KINDS and kind not in ("secret", "security") else "P0",
                                  "description": entry.get("problem")})
        return items
    rework, seats = data.get("rework_findings"), data.get("reviewers")
    if (data.get("result") != "REWORK" or not isinstance(rework, list) or not isinstance(seats, list) or not seats
            or not all(isinstance(f, dict) for f in rework) or not all(isinstance(r, dict) for r in seats)):
        raise BadInput(f"--previous {path} is not the merged result of a review round that ended REWORK")
    pool = []
    for seat in seats:
        check = beside(seat, "check_file", "check file")
        try:
            items = json.loads(read(check, "check file")).get("findings_verified")
        except (ValueError, AttributeError):
            items = None
        if not isinstance(items, list) or not all(isinstance(f, dict) for f in items):
            raise BadInput(f"--previous {path}: {check} is not a check output")
        pool += items

    def key(item):
        return str(item.get("id")), str(item.get("severity")), start_of(item.get("location", ""))
    if not {key(f) for f in rework} <= {key(f) for f in pool}:
        raise BadInput(f"--previous {path}: a rework finding is not a finding of its seats' check files")
    # nothing adjudicated: every finding of the seats went to rework; else every P0 (a score under 70 too) did
    must = {key(f) for f in dedupe(pool) if not data.get("bound") or f.get("severity") == "P0"
            or (f.get("severity") == "score" and not (isinstance(f.get("score"), int) and f["score"] >= 70))}
    if must - {key(f) for f in rework}:
        raise BadInput(f"--previous {path}: its rework findings leave out a finding of its seats that cannot have "
                       "been adjudicated away")
    return rework


ANSWER_NAME = re.compile(rf"^(review|images)-w(\d+)-r(\d+)-({AGENT_NAMES})(-retry)?\.out$")


def answer_name(path, station, agent, run_dir):
    """(wave, round, retry) of an answer file named `<station>-w<wave>-r<round>-<agent>[-retry].out` (reviewers.md,
    "After each call", step 2), <agent> the one its run shows. Its copy in $EV, never the run's out.log. Else exit 2."""
    name = os.path.basename(path)
    match = ANSWER_NAME.match(name)
    if not match or match.group(1) != station or match.group(4) != agent:
        raise BadInput(f"{name}: the answer of this {agent} call is named {station}-w<wave>-r<round>-{agent}[-retry].out "
                       "(reviewers.md, \"After each call\", step 2)")
    if os.path.realpath(path) == os.path.realpath(os.path.join(run_dir, "out.log")):
        raise BadInput(f"{path} is the run's out.log: check the copy in $EV")
    return int(match.group(2)), int(match.group(3)), bool(match.group(5))


def images_entry(args, ids, agent, review):
    """The `UI-VISUAL` entry of the image-only answer, its file name, the sha256 of its bytes and the effort of its
    run. Fail closed: exit 2."""
    name = os.path.basename(args.images_answer)
    hint = "run `check` without --images-answer and the reviewer's own UI-VISUAL answer stands"
    if "UI-VISUAL" not in ids:
        raise BadInput("--images-answer is for a task with the UI area: the receipt's `risk areas:` line does not name UI")
    data = read_bytes(args.images_answer, "image-only answer")
    cmdline, code = run_record(args.images_run_dir, data, "--images-answer")
    if call_of(cmdline)[0] != agent:
        raise BadInput(f"{name} was answered by {call_of(cmdline)[0]}, not by {agent}: an image-only answer replaces only "
                       "its own reviewer's UI-VISUAL entry")
    if code != 0:
        raise BadInput(f"the image-only run {args.images_run_dir} exited {code}: it gave no answer; {hint}")
    if answer_name(args.images_answer, "images", agent, args.images_run_dir)[:2] != review[:2]:
        raise BadInput(f"{name} is not the image-only answer of {agent} for the wave and round of "
                       f"{os.path.basename(args.answer)}")
    blocks = json_blocks(data.decode("utf-8", "replace"))
    if len(blocks) != 1:
        raise BadInput(f"{name} holds {len(blocks) or 'no'} JSON block{'s' if len(blocks) > 1 else ''}, not one: {hint}")
    block = blocks[0]
    answers = block.get("answers")
    only = (isinstance(answers, list) and len(answers) == 1 and isinstance(answers[0], dict)
            and str(answers[0].get("id", "")).strip() == "UI-VISUAL")
    if not only or any(block.get(key) for key in ("scores", "issues", "prior", "caller_searches")):
        raise BadInput(f"{name} must hold exactly one `answers` entry, UI-VISUAL, and nothing else: {hint}")
    effort = effort_of(cmdline)
    if effort == LOW_EFFORT:      # a low-effort answer is transport, never a seat's answer
        raise BadInput(f"the image-only run {args.images_run_dir} ran at low effort: it is no answer (review.md §8); "
                       f"{hint}")
    effort_rule(cmdline, args.tier_read, args.plan_text)
    return answers[0], name, hashlib.sha256(data).hexdigest(), effort


def bad_reasons(cites):
    reasons = [detail for kind, detail in cites if kind == "bad"]
    if not reasons and any(kind == "base" for kind, _ in cites):
        reasons = ["a base: citation counts only beside a citation inside a hunk"]
    return "; ".join(reasons) if reasons else "no citation given"


PLAN_BLOCK = re.compile(r"^```json[ \t]*\r?\n(.*?)^```[ \t]*$", re.M | re.S)       # as check_plan.py reads it


def signature_lines(path, what):
    """The signatures of a file, one per line; `none` is the empty list; text after ` — ` or a tab is not part of one."""
    found = []
    for line in read(path, what).splitlines():
        value = re.split(r"\t| — ", line, maxsplit=1)[0].strip()
        if value and value.lower() != "none":
            found.append(normal(value))
    return found


def required_signatures(args, ctx):
    """The changed public signatures every passing seat must search for: the plan's `changed_signatures` (--signatures
    must hold the same list), plus each of --derived-signatures whose name the plan does not list. Fail closed: a plan
    is required on every tier, and a receipt that names derived signatures needs their file. Else exit 2."""
    if not args.plan:
        raise BadInput(f"--plan is required on every tier (this receipt: tier {ctx.tier or '(none)'}): the plan file "
                       "sent as the PLAN block, whose changed_signatures the reviewers search for (review.md §3, §8: "
                       "S and XS included)")
    planned = None
    if args.plan:
        blocks = PLAN_BLOCK.findall(ctx.plan)
        try:
            contract = json.loads(blocks[0]) if len(blocks) == 1 else None
        except ValueError:
            contract = None
        value = contract.get("changed_signatures") if isinstance(contract, dict) else None
        if not isinstance(value, list) or not all(isinstance(s, str) and s.strip() for s in value):
            raise BadInput(f"--plan {args.plan} has no `changed_signatures` list in one fenced ```json block "
                           "(plan.md §2: [] for none)")
        planned = [normal(s) for s in value]
    given = signature_lines(args.signatures, "signatures file") if args.signatures else None
    if planned is not None and given is not None and given != planned:
        raise BadInput(f"--signatures {args.signatures} is not the plan's changed_signatures "
                       f"({len(given)} lines, the plan lists {len(planned)}): save the plan's list, one per line")
    wanted = planned if planned is not None else given or []
    line = next((l.strip() for l in ctx.receipt.splitlines() if l.strip().startswith("signatures:")), None)
    count = re.match(r"^signatures:\s*(\d+)\s+derived\b", line) if line else None
    if line and not count:
        raise BadInput(f"cannot read the receipt's line {line[:120]!r} (`signatures: <n> derived, <m> not in plan`)")
    derived = signature_lines(args.derived_signatures, "derived signatures file") if args.derived_signatures else None
    if count and int(count.group(1)) and derived is None:
        raise BadInput(f"the receipt derives {count.group(1)} changed public signatures from the diff: pass "
                       "--derived-signatures \"$EV/signatures-derived.txt\"")
    if count and derived is not None and len(derived) != int(count.group(1)):
        raise BadInput(f"--derived-signatures {args.derived_signatures} holds {len(derived)} signatures; the receipt "
                       f"derived {count.group(1)}")
    names = {identifier(s) for s in wanted}
    for signature in derived or []:
        if identifier(signature) and identifier(signature) not in names:
            wanted.append(signature)
            names.add(identifier(signature))
    return wanted


def check_signatures(args, block, problems, wanted):
    """Check `caller_searches`; return the seat's caller coverage: `none` (no signature changed), `own` (it searched
    itself, whatever command it ran) or `author_search` (--callers: it was given the author's callers.txt; it has no
    search tool, so every search it reports must be the command of a heading of that file; also, fail closed, when
    the answer has no `caller_searches` list though signatures changed)."""
    headings = set()
    if args.callers:
        for heading in re.findall(r"^##[ \t]+(.+?)[ \t]*$", read(args.callers, "callers file"), re.M):
            headings |= {normal(heading), normal(heading.split(" — ", 1)[-1])}
        if wanted and not headings:
            raise BadInput(f"--callers {args.callers} has no `## <signature> — <command>` heading")
    searches = block.get("caller_searches")
    if not isinstance(searches, list):
        problems.append("`caller_searches` is missing: list one search (signature, command, count) per changed public signature, or an empty list when none changed")
        return "none" if not wanted else "author_search"
    done = []
    for entry in searches:
        if isinstance(entry, dict) and str(entry.get("command", "")).strip() and isinstance(entry.get("count"), int) and not isinstance(entry.get("count"), bool):
            command = normal(str(entry["command"]))
            done.append((str(entry.get("signature", "")), command))
            if args.callers and command not in headings:
                problems.append(f"caller_searches: `{command[:120]}` is not the command of a heading of the author's "
                                "callers file: report each search with the command its heading shows")
        else:
            problems.append("a `caller_searches` entry needs signature, command and an integer count")
    for name in wanted:
        key = identifier(name)
        if not key or not any(identifier(have) == key and key in command for have, command in done):
            problems.append(f"caller_searches: no search for {name} (an entry whose signature names `{key}` "
                            "and whose command searches for it)")
    return "none" if not wanted else "author_search" if args.callers else "own"


def identifier(signature):
    """The name a caller search looks for: the last identifier before `(` (`Cart.add_item(x)` -> `add_item`)."""
    head = str(signature).split("(", 1)[0]
    while re.search(r"<[^<>]*>", head):
        head = re.sub(r"<[^<>]*>", "", head)          # type parameters: `fn parse<T>(` -> parse
    found = re.findall(r"[A-Za-z_$][\w$]*", head)
    return found[-1] if found else ""


def dedupe(items):
    """One finding per (category, path:start line): the heaviest severity wins, a description is never lost."""
    merged = {}
    for item in items:
        key = (item.get("category") or item["id"], start_of(item["location"]))
        keep = merged.get(key)
        if keep is None:
            merged[key] = dict(item)
            continue
        heavy, light = (dict(item), keep) if ORDER.get(item["severity"], 9) < ORDER.get(keep["severity"], 9) else (keep, item)
        for field in ("description", "category"):
            if not heavy.get(field) and light.get(field):
                heavy[field] = light[field]
        merged[key] = heavy
    return list(merged.values())


def run_record(run_dir, data, flag):
    """The answer must be the untouched output of a finished run_logged.py run: its out.log byte for byte.
    Returns (the recorded command line, the run's exit code). Bad input: exit 2."""
    if not run_dir:
        raise BadInput(f"{flag} needs its run directory: the one run_logged.py start wrote")
    paths = {name: os.path.join(run_dir, name) for name in ("out.log", "exit", "cmdline")}
    if read_bytes(paths["out.log"], "run output") != data:
        raise BadInput(f"{flag} is not byte for byte the out.log of {run_dir}: copy the answer untouched")
    code = read(paths["exit"], "run exit code").strip()
    if not re.fullmatch(r"-?\d+", code):
        raise BadInput(f"{run_dir} has no exit code yet: wait for the run to finish")
    cmdline = [re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), line)    # run_logged.py escapes \\ and \n
               for line in read(paths["cmdline"], "run command line").split("\n") if line]
    if not cmdline:
        raise BadInput(f"{paths['cmdline']} is empty")
    return cmdline, int(code)


def first_check(args, agent, named):
    """The check output of the first answer, for a re-asked (`-retry`) answer; None for a first answer. A re-ask is
    only of the same agent, wave and round, after an INCONCLUSIVE first answer, against the same receipt; that first
    answer stays in $EV beside this one with the hash its check recorded. Anything else is exit 2."""
    if not named[2]:
        if args.first:
            raise BadInput(f"--first is for a re-asked answer, named review-w{named[0]}-r{named[1]}-{agent}-retry.out")
        return None
    if not args.first:
        raise BadInput(f"{os.path.basename(args.answer)} is a re-asked answer: pass --first, the check file of "
                       f"review-w{named[0]}-r{named[1]}-{agent}.out")
    try:
        first = json.loads(read(args.first, "first check output"))
    except ValueError as err:
        raise BadInput(f"--first {args.first} is not JSON: {err}")
    want = f"review-w{named[0]}-r{named[1]}-{agent}.out"
    if (not isinstance(first, dict) or not all(isinstance(first.get(key), list) for key in
            ("irreversible", "needs_human", "blocking_yes", "upheld", "findings_verified"))
            or not all(isinstance(first.get(key), int) and not isinstance(first.get(key), bool) for key in ("P0", "P1"))):
        raise BadInput(f"--first {args.first} is not the output of `check_review.py check`")
    if first.get("answer_file") != want or first.get("agent") != agent:
        raise BadInput(f"--first {args.first} checked {first.get('answer_file')}, not {want}: a re-ask is checked against "
                       "the first answer of the same agent, wave and round")
    if first.get("verdict") != "INCONCLUSIVE":
        raise BadInput(f"the first answer {want} was {first.get('verdict')}, not INCONCLUSIVE: only an inconclusive "
                       "answer is asked again (a PASS or REJECT stands; a transport failure is called again, not re-asked)")
    if first.get("receipt_sha256") != hashlib.sha256(read_bytes(args.receipt, "receipt")).hexdigest():
        raise BadInput(f"--first {args.first} was checked against another receipt")
    kept = os.path.join(os.path.dirname(os.path.abspath(args.answer)), want)
    if hashlib.sha256(read_bytes(kept, "first answer")).hexdigest() != first.get("answer_sha256"):
        raise BadInput(f"{kept} is not the answer --first {args.first} checked (sha256 differs): keep both files")
    return first


def run_check(args):
    prod, ui, source = reference_items()
    ctx = Context(args)
    # every changed production file is looked at; over 20 the change is too large to review (exit 2)
    required = files_to_look_at(read(args.diff, "numbered diff"), ctx.plan)
    ids = expected_ids(args, ctx, prod, ui)
    raised = prior_severities(args)
    wanted = required_signatures(args, ctx)
    base, head, trial = receipt_range(ctx.receipt)
    if args.base and args.base != base:
        raise BadInput(f"--base {args.base} is not the receipt's base ({base or 'none'})")
    if args.head and args.head not in (head, trial):
        raise BadInput(f"--head {args.head} is not the receipt's head ({head or 'none'}) nor its `trial merge of:` commit")
    if args.repo:
        verify_numbered_diff(args.repo, ctx.receipt, args.diff, "--diff")
        # a citation is checked against the reviewed range itself: the receipt's base and head (or trial merge)
        ctx.base = ctx.base or base
        ctx.rev = args.head or head or ctx.rev
    tier = ctx.tier
    # the tier table of SKILL.md: no scores on tier S; G1, G3, G4 and G6 on tier XS (and G2, G5 when the diff
    # changes production code); G1-G7 above
    args.standards = [] if tier == "S" else xs_standards(required) if tier == "XS" else STANDARDS
    args.no_scores = not args.standards
    if args.mechanical is None and tier not in ("XS", "S"):    # review.md §9: `effective` is read on M and L only
        raise BadInput(f"tier {tier}: --mechanical (mech_score.py's `mechanical`) is required")
    if args.visual_mismatch is not None and ("UI-VISUAL" not in ids or len(args.visual_mismatch.strip()) < 8):
        raise BadInput("--visual-mismatch takes what the image shows instead, and is for a task with the UI area")
    if args.ext_pay_requested is not None and ("STORE-EXT-PAY" not in ids or not ctx.quoted(args.ext_pay_requested)):
        raise BadInput("--ext-pay-requested takes the request's sentence asking for the link, word for word, on a mobile task")
    if (args.images_run_dir or args.images_prompt) and not args.images_answer:
        raise BadInput("--images-run-dir and --images-prompt go with --images-answer")
    if args.images_answer and not args.images_prompt:
        raise BadInput("--images-answer needs --images-prompt, the prompt build_prompt.py --station images wrote for "
                       "that call: the image-only answer is bound to what it was sent, as the review is")
    request_refs_given(args)                 # a spec with request_ref= is reviewed with its REQUEST_REF
    data = read_bytes(args.answer, "answer")
    run, run_code = run_record(args.run_dir, data, "--answer")
    prompt_sha = verify_prompt(args.run_dir, args.prompt)
    agent = call_of(run)[0]
    sent = review_prompt(args, agent)
    ctx.sent_evidence = area_evidence_sent(sent, ctx.receipt, args.prompt)      # what the reviewer was sent
    # the DECISIONS block sent, bound to the journal's decision: lines before this call (review.md §8); the
    # REQUEST and SPEC sent, bound to the same prefix of the same journal (a journal of another task does not fit)
    decisions = sent.get("DECISIONS")
    expected = journal_expected(args)
    if decisions != expected["DECISIONS"]:
        raise BadInput(f"--prompt {args.prompt}: its DECISIONS block is "
                       f"{'missing' if decisions is None else 'not'}"
                       f"{'' if decisions is None else ' what build_prompt.decisions_block gives'} for the journal's "
                       "`decision:` lines before this call: build the block from the journal, build the prompt "
                       "again and call again")
    for name, flag in (("REQUEST", "--request"), ("SPEC", "--spec")):
        if body_sha(name, getattr(args, name.lower())) != hashlib.sha256(expected[name].encode("utf-8")).hexdigest():
            raise BadInput(f"{flag} {getattr(args, name.lower())} is not the {name} block build_prompt.py gives for "
                           f"--journal {args.journal} before this seat's `call:` line ({name.lower()}_block): pass "
                           "this task's journal, or build the prompt again from it and call again")
    ctx.context = context_sentences(read(args.spec, "spec"))       # every tier
    provider = AGENT_CLI[agent][1]
    for flag, given, derived in (("--agent", args.agent, agent), ("--provider", args.provider, provider)):
        if given is not None and given.strip().lower() != derived:
            raise BadInput(f"{flag} {given} disagrees with the recorded call ({derived}, from `preflight.py wrap --agent`): "
                           "the agent and provider are read from the run, never from a flag")
    named = answer_name(args.answer, "review", agent, args.run_dir)
    first = first_check(args, agent, named)
    effort = effort_of(run)
    if effort != LOW_EFFORT:     # reviewers.md, effort by risk (a low answer is transport, below)
        effort_rule(run, tier, ctx.plan)
    args.tier_read, args.plan_text = tier, ctx.plan
    visual = images_file = images_sha = images_effort = images_prompt_sha = None
    if args.images_answer:
        visual, images_file, images_sha, images_effort = images_entry(args, ids, agent, named)
        images_prompt_sha = verify_prompt(args.images_run_dir, args.images_prompt)
        rebuilt_prompt(args.images_prompt, args.images_run_dir, "--images-prompt", "images", agent)
    raw = data.decode("utf-8", "replace")
    out = {"verdict": "TRANSPORT", "reject_kind": None, "class": "transport", "agent": agent, "provider": provider,
           "model": args.model, "stand_in": bool(args.stand_in), "answer_file": os.path.basename(args.answer),
           "answer_sha256": hashlib.sha256(data).hexdigest(), "images_answer_file": images_file,
           "images_answer_sha256": images_sha,
           "images_run_dir": os.path.abspath(args.images_run_dir) if args.images_answer and args.images_run_dir else None,
           "images_prompt_sha256": images_prompt_sha,
           "ids_asked": sorted(ids),
           "ids_source": source, "P0": 0, "P1": 0, "P2": 0, "blocking_yes": [], "upheld": [], "scores": {},
           "llm_avg": None, "mechanical": args.mechanical, "effective": None, "score_pass": None, "ui_visual": "n/a",
           "images_cited": [], "findings_verified": [], "inconclusive": [], "reask": "", "errors": [],
           "tier": tier, "no_scores": bool(args.no_scores), "run_dir": os.path.abspath(args.run_dir), "run_cmdline": run,
           "run_exit": run_code, "images_effort": images_effort,
           # the seat's effort: `low` when either of its runs was (the one Grok retry), a merge blocker downstream
           "effort": "low" if "low" in (effort, images_effort) else effort, "receipt_sha256": hashlib.sha256(read_bytes(args.receipt, "receipt")).hexdigest(),
           "caller_coverage": None, "irreversible": [], "needs_human": [], "ignored_items": [],
           "visual_mismatch": args.visual_mismatch,
           # what this seat was bound to: merge refuses two seats that differ; done_check can recompute each
           "plan_sha256": hashlib.sha256(read_bytes(args.plan, "plan")).hexdigest() if args.plan else None,
           "diff_sha256": hashlib.sha256(read_bytes(args.diff, "numbered diff")).hexdigest(),
           "diff_verified": bool(args.repo), "prompt_sha256": prompt_sha, "signatures_required": wanted,
           # the REQUEST, SPEC and REQUEST_REF blocks sent: done_check compares them with the blocks the journal gives
           # each the sha256 of the block body as sent (UTF-8, build_prompt.prompt_block: no trailing newline), the
           # same bytes as build_prompt.request_block / spec_block give from the journal
           "request_sha256": body_sha("REQUEST", args.request),
           "spec_sha256": body_sha("SPEC", args.spec),
           "request_ref_sha256": [body_sha("REQUEST_REF", ref) for ref in args.request_ref],
           # the DECISIONS block body as sent (null: none was), compared by done_check.py with decisions_block
           "decisions_sha256": hashlib.sha256(decisions.encode("utf-8")).hexdigest() if decisions is not None else None,
           "files_to_look_at": [], "not_looked_at": [],
           "prior_findings_sha256": body_sha("PRIOR_FINDINGS", args.prior_findings) if args.prior_findings else None,
           # the call itself, so done_check.py can run it again as it was made: argv as given, every file
           # it names by sha256, and the flags it cannot infer
           **call_inputs(args),
           "ext_pay_requested": args.ext_pay_requested, "prior_severity": raised,
           "previous": [{"file": os.path.basename(path), "sha256": file_sha(path, "previous result")}
                        for path in args.previous],
           "callers_file": os.path.abspath(args.callers) if args.callers else None,
           "callers_sha256": file_sha(args.callers, "callers file"),
           "signatures_sha256": file_sha(args.signatures, "signatures file"),
           "derived_signatures_sha256": file_sha(args.derived_signatures, "derived signatures file"),
           "proof_dir": os.path.abspath(args.proof_dir) if args.proof_dir else None, "mobile": bool(args.mobile)}
    blocks = json_blocks(raw)
    if run_code != 0 or not blocks:
        out["inconclusive"] = [f"the run exited {run_code}" if run_code != 0 else "no JSON block in the answer"]
        return out, 1
    problems = []
    if len(blocks) > 1:
        problems.append("more than one JSON block")
    facts = check_answer(args, ctx, blocks[0], ids, problems, visual, raised)
    if visual is not None and any(text.startswith("UI-VISUAL:") for text in problems):
        problems.append(f"the UI-VISUAL entry checked is the one of the image-only answer {images_file}")

    findings = dedupe(facts["yes"] + [f for f in facts["findings"] if f["severity"] != "score"])
    for level in ORDER:                       # an UPHELD prior finding counts at the severity it blocks at
        out[level] = sum(1 for f in findings + facts["upheld"] if f["severity"] == level)
    out["blocking_yes"] = [f["id"] for f in facts["yes"]]
    out["upheld"] = [f["id"] for f in facts["upheld"]]
    out["ui_visual"], out["images_cited"] = facts["ui_visual"], facts["images"]
    out["irreversible"], out["needs_human"] = facts["irreversible"], facts["human"]
    out["ignored_items"] = facts["ignored"]
    if facts["mismatch"] and not args.visual_mismatch:
        out["visual_mismatch"] = facts["mismatch"]         # found by the script: the seat counts as unable_to_view

    score_fail = False
    if args.standards == STANDARDS and len(facts["scores"]) == 7:
        out["scores"] = facts["scores"]
        out["llm_avg"] = sum(facts["scores"].values()) // 7
        out["effective"] = min(args.mechanical, out["llm_avg"])
        out["score_pass"] = out["effective"] >= 95 and min(facts["scores"].values()) >= 90
        score_fail = not out["score_pass"]
    xs_low_mean = False
    if tier == "XS" and args.standards and len(facts["scores"]) == len(args.standards):
        # tier XS (review.md §9): each standard scored at least 90 and their mean (exact, not rounded) at least 95
        out["scores"] = facts["scores"]
        xs_low_mean = sum(facts["scores"].values()) < XS_MEAN * len(args.standards)
        out["score_pass"] = min(facts["scores"].values()) >= XS_FLOOR and not xs_low_mean
        score_fail = not out["score_pass"]
    low_avg = (out["llm_avg"] is not None and out["llm_avg"] < 95) or xs_low_mean
    floor = XS_FLOOR if tier == "XS" else 90
    score_findings = [f for f in facts["findings"] if f["severity"] == "score" and (f["score"] < floor or low_avg)]
    out["findings_verified"] = findings + facts["upheld"] + (score_findings if score_fail else [])

    substantive = bool(out["blocking_yes"] or out["P0"] or out["P1"] or out["upheld"] or score_fail)
    signature_problems = []
    out["caller_coverage"] = check_signatures(args, blocks[0], signature_problems, wanted)
    # a passing answer cites one line of every changed production file (review.md §7; `required`, above)
    seen = looked_at(ctx, blocks[0], required)
    out["files_to_look_at"] = [path for path, _ in required]
    out["not_looked_at"] = [path for path, names in required if not names & seen]
    if not substantive:
        problems += signature_problems
        problems += [f"{agent} did not look at {path}: cite one of its lines in your evidence (a line inside its hunk "
                     "as `path:line`, or a real line of the file as `head:path:line`)" for path in out["not_looked_at"]]
    if first is not None:
        for key in ("irreversible", "needs_human"):          # a second answer never takes these back
            out[key] += [item for item in first[key] if item not in out[key]]
        dropped = [name for name in first.get("blocking_yes", []) + first.get("upheld", []) if name not in out["blocking_yes"] + out["upheld"]]
        first_blocking = first.get("P0", 0) + first.get("P1", 0)
        score_turned = first.get("score_pass") is False and not score_fail      # failed on score, now does not
        if dropped or first_blocking > out["P0"] + out["P1"] or score_turned:
            first["second_answer_discarded"] = ("it turned a blocking finding of the first answer into a pass" if dropped
                                                or first_blocking > out["P0"] + out["P1"]
                                                else "the first answer fails on score and the second does not")
            first["inconclusive"] = first.get("inconclusive", [])
            first["verdict"], first["class"] = "REJECT", "malformed_substantive"
            first["reject_kind"] = ("P0" if first.get("P0") else
                                    "P1" if first.get("P1") or first.get("blocking_yes") or first.get("upheld") else "SCORE")
            for item in first.get("findings_verified", []):
                if not item.get("verified"):
                    item["location"], item["verified"] = "not located", True
            first["irreversible"], first["needs_human"] = out["irreversible"], out["needs_human"]
            return first, 1
    final = first is not None
    out["inconclusive"] = problems
    kind = "P0" if out["P0"] else "P1" if (out["P1"] or out["blocking_yes"] or out["upheld"]) else "SCORE" if score_fail else None
    if out["effort"] == LOW_EFFORT and not substantive:
        # An answer produced at low effort is transport, never a seat: it cannot pass, and it is not asked again
        out["verdict"], out["class"], out["reject_kind"] = "TRANSPORT", "low_effort", None
        out["inconclusive"] = problems + [low_effort_note(agent)]
        return out, 1
    if not problems:
        out["verdict"], out["class"], out["reject_kind"] = ("REJECT" if substantive else "PASS"), "well_formed", kind
        return out, 0
    if out["effort"] == LOW_EFFORT:
        final = True              # never re-asked at low effort; its blocking findings stand (fail closed)
    if not final:
        out["verdict"], out["class"] = "INCONCLUSIVE", "ask_again"
        out["reask"] = ("Your answer could not be accepted as it stands:\n- " + "\n- ".join(problems) +
                        "\nSend the whole JSON block again. Do not change any substantive finding, do not turn any "
                        "blocking finding into a pass; for an item you are not sure is `no`, answer `yes` with a citation.")
    elif substantive:
        out["verdict"], out["class"], out["reject_kind"] = "REJECT", "malformed_substantive", kind
        for item in out["findings_verified"]:
            if not item["verified"]:
                item["location"], item["verified"] = "not located", True
    else:
        out["verdict"], out["class"] = "NO_RESULT", "unsubstantiated_pass"
    return out, 1


# ---------------------------------------------------------------- merge

def rebuttal_cited(ctx, evidence):
    """Is a REBUT's citation verified? Every citation in it must be a line inside a hunk of the diff, a real line
    of a file at the reviewed head, or an image the adjudicating reviewer itself viewed; and there is at least one."""
    good = 0
    for token in ctx.tokens(evidence):
        kind, _ = ctx.classify(token)
        if kind == "base":
            continue                      # as in `check`: it counts only beside a verified citation
        if kind not in ("hunk", "head", "image") and not ctx.repo_line(token):
            return False
        good += 1
    return good > 0


def rebuttable(item, passing, locked):
    """Can this blocking finding be rebutted at all? Only a P1 or a score deduction can: a P0 never is, nor a severity
    this script does not know, nor the items of NOT_REBUTTABLE, SCOPE-HARD, a finding in a locked file, or a UI-VISUAL
    finding when the adjudicator did not view the images."""
    name, category = item["id"], item.get("category") or item["id"]
    return not (item["severity"] not in ("P1", "score") or category in NOT_REBUTTABLE or name in NOT_REBUTTABLE
                or category.startswith("SCOPE-HARD") or name.startswith("SCOPE-HARD")
                or (cited_paths(item.get("location", "")) | cited_paths(item.get("evidence", ""))) & locked
                or ("UI-VISUAL" in (name, category) and passing.get("ui_visual") != "viewed"))


def survivors(rejecting, passing, adjudication, rebuttal, locked, ctx):
    """Findings of the rejecting reviewer that survive the two adjudication steps."""
    viewed = passing.get("ui_visual") == "viewed"
    ctx.images = [str(name) for name in passing.get("images_cited") or []] if viewed else []
    decisions = {str(e.get("issue_id")): e for e in adjudication.get("adjudication", []) if isinstance(e, dict)}
    answers = {str(e.get("issue_id")): e for e in rebuttal.get("rebuttal_response", []) if isinstance(e, dict)}
    left = []
    for item in rejecting["findings_verified"]:
        if item["severity"] == "P2":
            continue                      # a P2 never blocks; it is recorded, not adjudicated
        name, category = item["id"], item.get("category") or item["id"]
        rebut = decisions.get(name, {})
        evidence = str(rebut.get("evidence", ""))
        fixed = not rebuttable(item, passing, locked)
        if "UI-VISUAL" in (name, category) and not evidence.strip().lower().startswith("image:"):
            fixed = True                  # a UI-VISUAL rebuttal cites the image it viewed
        removed = (not fixed and str(rebut.get("decision", "")).upper() == "REBUT" and rebuttal_cited(ctx, evidence)
                   and str(answers.get(name, {}).get("decision", "")).upper() == "WITHDRAW")
        if not removed:
            left.append(item)
    return left


SEAT_KEYS = {"verdict", "findings_verified", "caller_coverage", "tier", "no_scores", "effort", "receipt_sha256",
             "run_cmdline", "agent", "provider", "P0", "P1", "P2", "blocking_yes", "upheld", "needs_human", "irreversible",
             "plan_sha256", "diff_sha256", "files_to_look_at", "not_looked_at", "decisions_sha256"}


def load_seat(path):
    """A check output, its fields of the right types, its agent and provider those of its recorded run. Else exit 2."""
    seat = json.loads(read(path, "check output"))
    if (not isinstance(seat, dict) or not SEAT_KEYS <= set(seat) or not isinstance(seat["run_cmdline"], list)
            or not all(isinstance(seat[key], list) for key in ("findings_verified", "blocking_yes", "upheld",
                                                                "needs_human", "irreversible"))
            or not all(isinstance(item, dict) and {"id", "severity", "location"} <= set(item)
                       for item in seat["findings_verified"])
            or not all(isinstance(item, dict) and "decision" in item for item in seat["irreversible"])):
        raise BadInput(f"{path} is not the JSON printed by `check_review.py check` (of this version)")
    agent = call_of([str(arg) for arg in seat["run_cmdline"]])[0]
    if (seat["agent"], seat["provider"]) != (agent, AGENT_CLI[agent][1]):
        raise BadInput(f"{path} names {seat['agent']}/{seat['provider']}, but its recorded call is {agent}'s: "
                       "the agent and provider are those of the run")
    # the effort is the run's; a low-effort answer is never a passing or pending seat
    if effort_of([str(arg) for arg in seat["run_cmdline"]]) == LOW_EFFORT and seat["effort"] != LOW_EFFORT:
        raise BadInput(f"{path} records effort {seat['effort']!r}, but its recorded call ran at low effort")
    if seat["effort"] == LOW_EFFORT and seat["verdict"] in ("PASS", "INCONCLUSIVE", "NO_RESULT"):
        raise BadInput(f"{path} is a {seat['verdict']} at low effort: a low-effort answer is transport, never a seat "
                       "(review.md §8): check it again with this check_review.py")
    return seat


def author_providers(journal):
    """(the providers of every author of this task, why they cannot be told or None), by done_check.py's own rule
    (its LINE and authors(): one rule, never a copy): the newest `spec:` line's `author=`, every `session: start
    <agent>` line, each with or without a time stamp, and `author` of the evidence directory's preflight.json
    (`<journal without .md>.evidence/`)."""
    sys.dont_write_bytecode = True
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        import done_check
        text = journal_text(journal)
        if hasattr(done_check, "journal_of"):           # done_check's own reader (_journal.journal_entries)
            entries = done_check.journal_of(text)
        else:
            entries = [(m.group(1), m.group(2).strip()) for m in map(done_check.LINE.match, text.split("\n")) if m]
        specs = [body for prefix, body in entries if prefix == "spec"]
        ev = (journal[:-3] if journal.endswith(".md") else journal) + ".evidence"
        providers, why = done_check.authors(entries, specs, ev)
    except BadInput:
        raise
    except Exception as err:                    # noqa: BLE001  (fail closed: no author rule, no merge)
        raise BadInput(f"cannot apply done_check.py's author rule ({type(err).__name__}: {err})")
    return set(providers), why


def receipt_commit(receipt, head, diff):
    """`--head` and `--diff` must be the receipt's: `head:` (or `trial merge of:`) and the `diff:` fingerprint."""
    if not re.fullmatch(r"[0-9a-f]{64}", diff or ""):
        raise BadInput(f"--diff {diff!r} is not a 64-hex fingerprint: pass only the first field diff_fingerprint.py "
                       "prints (`| cut -d' ' -f1`)")
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", head or ""):
        raise BadInput(f"--head {head!r} is not a full commit sha")
    heads = set(re.findall(r"^\s*base:\s*\S+\s+head:\s*([0-9a-f]{40,64})\b", receipt, re.M))
    heads |= set(re.findall(r"^\s*trial merge of:\s*([0-9a-f]{40,64})\b", receipt, re.M))
    prints = set(re.findall(r"^\s*diff:\s*([0-9a-f]{64})\b", receipt, re.M))
    if head not in heads:
        raise BadInput(f"--head {head} is not the head the receipt was written for ({', '.join(sorted(heads)) or 'none'}):"
                       " review and merge the head the gate passed")
    if prints != {diff}:
        raise BadInput(f"--diff {diff} is not the receipt's diff fingerprint ({', '.join(sorted(prints)) or 'none'})")


def receipt_range(receipt):
    """(base, head, trial-merge-of or None) of the receipt's `base: … head: …` line. None for a side it lacks."""
    match = re.search(r"^\s*base:\s*([0-9a-f]{40,64})\s+head:\s*([0-9a-f]{40,64})\b", receipt, re.M)
    trial = re.search(r"^\s*trial merge of:\s*([0-9a-f]{40,64})\b", receipt, re.M)
    return (match.group(1) if match else None, match.group(2) if match else None, trial.group(1) if trial else None)


def verify_numbered_diff(repo, receipt, path, flag):
    """The numbered diff must be byte for byte what the reviewers were sent: `git diff <receipt base> <receipt head> |
    numbered_diff.py` (reviewers.md, "Preparing a call"), run in --repo. Else exit 2."""
    base, head, _ = receipt_range(receipt)
    if not base:
        raise BadInput("the receipt has no `base: <sha> head: <sha>` line: the diff cannot be checked against --repo")
    done = subprocess.run(["git", "-C", repo, "diff", base, head], capture_output=True)
    if done.returncode != 0:
        raise BadInput(f"--repo {repo} cannot show `git diff {base[:12]} {head[:12]}` (the receipt's base and head): "
                       f"{done.stderr.decode('utf-8', 'replace').strip()[:200]}")
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "numbered_diff.py")
    numbered = subprocess.run([sys.executable, "-B", script], input=done.stdout, capture_output=True)
    if numbered.returncode != 0:
        raise BadInput(f"numbered_diff.py failed: {numbered.stderr.decode('utf-8', 'replace').strip()[:200]}")
    if read_bytes(path, flag) != numbered.stdout:
        raise BadInput(f"{flag} {path} is not `git diff {base[:12]} {head[:12]} | numbered_diff.py` (the receipt's base "
                       "and head, in --repo): send and check the whole diff the gate passed")


def recorded_prompts(run_dir):
    """The prompt sha256s a run recorded (`<run dir>/prompt`, one `<sha256> <path>` per line, and `<run dir>/stdin`);
    none is exit 2."""
    recorded = []
    for name in ("prompt", "stdin"):
        path = os.path.join(str(run_dir or ""), name)
        if run_dir and os.path.isfile(path):
            recorded += [line.split()[0] for line in read(path, "recorded prompt hash").splitlines() if line.split()]
    if not recorded:
        raise BadInput(f"{run_dir} records no prompt hash (`prompt` or `stdin`): the run cannot be bound to a prompt")
    return recorded


def verify_prompt(run_dir, prompt):
    """--prompt: the prompt file build_prompt.py wrote must be one the run read; run_logged.py records one
    `<sha256> <path>` line per prompt file in `<run dir>/prompt` (and the --stdin file in `<run dir>/stdin`).
    Returns that sha256. Else exit 2."""
    digest = hashlib.sha256(read_bytes(prompt, "prompt file")).hexdigest()
    recorded = recorded_prompts(run_dir)
    if digest not in recorded:
        raise BadInput(f"--prompt {prompt} (sha256 {digest[:12]}…) is not a prompt the run read (recorded: "
                       f"{', '.join(h[:12] + '…' for h in recorded)}): check against the built prompt")
    return digest


def run_merge(args):
    a = load_seat(args.a)
    b = load_seat(args.b) if args.b else None
    seats = [a] + ([b] if b else [])
    receipt = read_bytes(args.receipt, "receipt")
    receipt_sha = hashlib.sha256(receipt).hexdigest()
    if any(seat["receipt_sha256"] != receipt_sha for seat in seats):
        raise BadInput(f"a seat was checked against another receipt than --receipt {args.receipt}")
    receipt = receipt.decode("utf-8", "replace")
    receipt_commit(receipt, args.head, args.diff)
    if b is not None and os.path.realpath(args.a) == os.path.realpath(args.b):
        raise BadInput("--a and --b are the same check file")
    for key, what in (("diff_sha256", "numbered diff"), ("plan_sha256", "plan")):
        if len({seat[key] for seat in seats}) > 1:
            raise BadInput(f"the two seats were checked against different {what}s: both review the same {what}")
    if any(seat.get("diff_verified") is not True for seat in seats):
        raise BadInput("a seat was checked without --repo: check it again with --repo, so its diff is the receipt's "
                       "base..head")
    tier_of = re.search(r"\btier:\s*([A-Z]+)", receipt)
    if any(seat["plan_sha256"] is None for seat in seats):
        raise BadInput("a seat was checked without --plan (required on every tier, S included): check it again with "
                       "--plan")
    if (tier_of.group(1) if tier_of else None) == "XS" and any(
            not set(XS_ITEMS) <= set(map(str, seat.get("ids_asked") or [])) for seat in seats):
        raise BadInput(f"the tier XS seat was not asked {', '.join(XS_ITEMS)}: check it again with this check_review.py")
    for seat in seats:
        want = xs_standards(seat.get("files_to_look_at"))
        if ((tier_of.group(1) if tier_of else None) == "XS" and seat["verdict"] == "PASS"
                and sorted(map(str, seat.get("scores") or {})) != want):
            raise BadInput(f"the tier XS seat passed without exactly the scores {', '.join(want)} (review.md §6): "
                           "check it again with this check_review.py")
    if any(not set(PLAN_ITEMS) <= set(map(str, seat.get("ids_asked") or [])) for seat in seats):
        raise BadInput(f"a seat was not asked {', '.join(PLAN_ITEMS)} (every tier: review.md §5): check it again with "
                       "this check_review.py")
    providers, why = author_providers(args.journal)
    if why:
        raise BadInput(f"--journal {args.journal}: {why}: a seat cannot be compared with the author")
    for seat, path in zip(seats, [args.a, args.b]):
        stale = stale_seat(args.journal, seat)
        if stale:
            raise BadInput(f"{path}: {stale}")
    # on a bug fix (the newest spec says bugfix=y, or the journal holds a root_cause: entry) every seat was asked
    # ROOT-CAUSE; a check file made without it (an older check_review.py) is checked again
    spec_of = getattr(builder(), "spec_block", None)
    if spec_of is None:
        raise BadInput("build_prompt.py has no spec_block: the journal's spec cannot be read (review.md §8)")
    try:
        newest_spec = spec_of(journal_text(args.journal))
    except (ValueError, TypeError):
        newest_spec = ""                   # no spec: line: the root_cause: rule still holds
    if bugfix_flag(newest_spec, "the journal's newest spec: line") or journal_root_cause(args.journal):
        for seat, path in zip(seats, [args.a, args.b]):
            if "ROOT-CAUSE" not in set(map(str, seat.get("ids_asked") or [])):
                raise BadInput(f"{path}: this task is a bug fix (bugfix=y or a root_cause: line) and that seat was not "
                               "asked ROOT-CAUSE: check it again with this check_review.py")
    for seat, path in zip(seats, [args.a, args.b]):
        # a seat of an author's provider is a stand-in, whatever its check says (reviewers.md, The stand-in)
        if seat["provider"] in providers and not seat.get("stand_in"):
            raise BadInput(f"{path}: {seat['agent']} ({seat['provider']}) is the provider of an author of this task "
                           f"({', '.join(sorted(providers))}): that seat is a stand-in; check it again with --stand-in "
                           "(reviewers.md, The stand-in), or seat another provider")
    for seat, path in zip(seats, [args.a, args.b]):
        # review.md §7: a PASS seat looked at every changed production file (check never passes one that did not)
        if seat["verdict"] == "PASS" and seat["not_looked_at"]:
            raise BadInput(f"{path} is a PASS that did not look at {', '.join(map(str, seat['not_looked_at']))}: "
                           "check it again with this check_review.py")
        # the prompt the seat answered (review.md §8): recorded by its own run, never null
        if not re.fullmatch(r"[0-9a-f]{64}", str(seat.get("prompt_sha256") or "")):
            raise BadInput(f"{path} was checked without --prompt (`prompt_sha256` is null): check it again with --prompt, "
                           "the prompt build_prompt.py wrote for that call")
        if seat["prompt_sha256"] not in recorded_prompts(seat.get("run_dir")):
            raise BadInput(f"{path}: its `prompt_sha256` is not a prompt its run ({seat.get('run_dir')}) recorded")
    if args.numbered_diff:
        if hashlib.sha256(read_bytes(args.numbered_diff, "numbered diff")).hexdigest() != a["diff_sha256"]:
            raise BadInput(f"--numbered-diff {args.numbered_diff} is not the diff the seats were checked against")
        if args.repo:
            verify_numbered_diff(args.repo, receipt, args.numbered_diff, "--numbered-diff")
    tier = re.search(r"\btier:\s*([A-Z]+)", receipt)
    tier = tier.group(1) if tier else None
    locked = locked_paths(receipt)
    ctx, bound, extra_effort = None, {}, {}
    bound_prompts, prompts = {}, {}
    for flag in ("adjudication", "rebuttal"):
        for extra in ("run_dir", "prompt"):
            if getattr(args, f"{flag}_{extra}") and not getattr(args, flag):
                raise BadInput(f"--{flag}-{extra.replace('_', '-')} goes with --{flag}")
        if getattr(args, flag) and not getattr(args, f"{flag}_prompt"):
            raise BadInput(f"--{flag} needs --{flag}-prompt, the prompt build_prompt.py --station {flag} wrote for "
                           "that call: the answer is bound to what it was sent")
    if args.rebuttal and not args.adjudication:
        raise BadInput("--rebuttal answers an adjudication: it needs --adjudication")
    if args.adjudication:
        if not (args.numbered_diff and args.repo):
            raise BadInput("--adjudication needs --numbered-diff FILE (the numbered diff the reviewers saw) and --repo DIR "
                           "(a checkout that holds --head): a rebuttal's citation is verified against them")
        if subprocess.run(["git", "-C", args.repo, "cat-file", "-e", f"{args.head}^{{commit}}"], capture_output=True).returncode != 0:
            raise BadInput(f"--repo {args.repo} is not a git checkout that holds the commit --head {args.head}")
        # a REBUT may cite `base:path:line` beside a hunk line (review.md §7, §11): it is checked on the
        # receipt's base, the base the reviewers were sent
        ctx = Context(argparse.Namespace(diff=args.numbered_diff, receipt=None, plan=None, request=None, ev=None,
                                         repo=args.repo, base=receipt_range(receipt)[0], proof_dir=None))
        ctx.rev = args.head
        answers, ev = {}, os.path.dirname(os.path.realpath(args.a))
        for flag in ("adjudication", "rebuttal"):
            path = getattr(args, flag)
            if path:
                data = read_bytes(path, f"{flag} answer")
                run_dir = getattr(args, f"{flag}_run_dir")
                cmdline, code = run_record(run_dir, data, f"--{flag}")
                name = os.path.basename(path)
                # done_check rechecks each bound file by its name in $EV, the directory of the check files
                if (os.path.dirname(os.path.realpath(path)) != ev or name in bound
                        or not re.fullmatch(rf"{flag}-w\d+-r\d+-{call_of(cmdline)[0]}(-retry)?\.out", name)):
                    raise BadInput(f"--{flag} {path}: pass its copy in $EV ({ev}), the directory of --a, named "
                                   f"{flag}-w<wave>-r<round>-{call_of(cmdline)[0]}.out, never a run's out.log")
                extra_effort[flag] = effort_of(cmdline)
                bound[name] = hashlib.sha256(data).hexdigest()
                prompt = getattr(args, f"{flag}_prompt")
                bound_prompts[name] = verify_prompt(run_dir, prompt)
                prompts[flag] = (prompt, rebuilt_prompt(prompt, run_dir, f"--{flag}-prompt", flag, call_of(cmdline)[0]))
                # a run that did not exit 0, or ran at low effort (transport, never an answer), gave no answer:
                # every finding it would have removed survives
                answers[flag] = (cli_name(cmdline), (json_any(data.decode("utf-8", "replace")) or {})
                                 if code == 0 and extra_effort[flag] != LOW_EFFORT else {})
    stand_in = any(seat.get("stand_in") for seat in seats)
    result, note, rework, score_of, adjudicate, stand_in_pass = None, "", [], None, [], None
    by = {seat.get("agent") or f"seat {i + 1}": seat for i, seat in enumerate(seats)}

    def rejected(seat):
        return seat["verdict"] == "REJECT"

    def no_answer(seat):
        return seat["verdict"] in ("TRANSPORT", "NO_RESULT")

    def pending(seat):
        """The note for a seat with no result: a low-effort answer says what to do instead."""
        if seat.get("class") == "low_effort":
            return low_effort_note(seat.get("agent") or "the reviewer")
        return f"{seat['verdict']}: handle by reviewers.md"

    if tier in ("S", "XS"):
        if b is not None or args.one_independent is not None:
            raise BadInput(f"a tier {tier} receipt takes one reviewer (--a only, without --one-independent)")
        if tier == "XS" and a.get("stand_in"):
            raise BadInput("tier XS takes an independent reviewer, not a stand-in")
        result = f"PASS (tier {tier}, one reviewer)" if a["verdict"] == "PASS" else "No result yet" if a["verdict"] != "REJECT" else "REWORK"
        note = "" if result != "No result yet" else pending(a)
    elif args.one_independent is not None:
        if b is not None:
            raise BadInput("--one-independent takes one reviewer (--a only)")
        if not args.one_independent.strip():
            raise BadInput("--one-independent takes the reason the other seat is empty")
        if a.get("stand_in"):
            raise BadInput("--one-independent takes an independent reviewer, not a stand-in")
        if a["verdict"] == "PASS":
            result, score_of = "PASS (one independent reviewer)", a
            note = f"one independent reviewer ({args.one_independent.strip()}): a human reviews the diff on the PR; never auto-merge"
        elif rejected(a):
            result, note = "REWORK", "the one independent reviewer rejects"
        elif a["verdict"] == "INCONCLUSIVE":
            result, note = "No result yet", "ask the reviewer once more (its `reask` text), then check with --first"
        else:
            result, note = "No result yet", pending(a)
    elif b is None:
        raise BadInput("a full review needs two seats: pass --b (or --one-independent REASON when policy leaves one "
                       "reviewer); only a tier S or XS receipt takes one seat")
    elif any(seat["verdict"] == "INCONCLUSIVE" for seat in seats):
        result, note = "No result yet", "ask the inconclusive reviewer once more (its `reask` text), then check with --first"
    elif any(rejected(seat) and seat.get("class") == "malformed_substantive" for seat in seats):
        result, note = "REWORK", "a malformed but substantive rejection"
    elif any(no_answer(seat) for seat in seats):
        other = [seat for seat in seats if not no_answer(seat)]
        if other and rejected(other[0]) and (other[0]["P0"] or other[0]["P1"] or other[0]["blocking_yes"] or other[0]["upheld"]):
            result, note = "REWORK", "one reviewer gave no result, the other has a P0/P1"
        else:
            low = [seat for seat in seats if seat.get("class") == "low_effort"]
            result, note = "No result yet", (pending(low[0]) if low else
                                             "a reviewer gave no result: handle it by reviewers.md")
    elif a["provider"] == b["provider"]:                  # derived from each run (load_seat), never from a flag
        result, note = "No result yet", "the two seats are not from two different providers"
    elif all(seat["verdict"] == "PASS" for seat in seats) and stand_in:
        # one seat is independent (reviewers.md, The stand-in): never Consensus PASS, never auto-merged
        independent = [seat for seat in seats if not seat.get("stand_in")]
        if not independent:
            result, note = "No result yet", "both seats are stand-ins: no independent reviewer"
        else:
            result, score_of, stand_in_pass = "PASS (one independent reviewer)", independent[0], independent[0]
            note = "a stand-in is seated: a human reviews the diff on the PR; never auto-merge"
    elif all(seat["verdict"] == "PASS" for seat in seats):
        result = "Consensus PASS"
        score_of = min(seats, key=lambda seat: seat["llm_avg"] if seat["llm_avg"] is not None else 0)
    elif stand_in:
        result, note = "REWORK", "a stand-in is seated: no adjudication"
    elif any(rejected(seat) and seat.get("effort") == LOW_EFFORT for seat in seats):
        # a low-effort answer is never a seat: its rejection is not argued away by an adjudication
        result, note = "REWORK", "a rejection at low effort: its findings are not adjudicated"
    elif all(rejected(seat) for seat in seats) or any(seat["P0"] for seat in seats):
        result, note = "REWORK", "a P0, or both reviewers reject"
    else:
        rejecting = a if rejected(a) else b
        passing = b if rejecting is a else a
        blocking = [f for f in rejecting["findings_verified"] if f["severity"] != "P2"]
        adjudicate = [f["id"] for f in blocking if rebuttable(f, passing, locked)]
        if len(adjudicate) < len(blocking):
            result, note = "REWORK", "a finding that cannot be rebutted: " + ", ".join(
                f["id"] for f in blocking if f["id"] not in adjudicate)
            adjudicate = []
        elif rejecting["reject_kind"] == "P1":
            result = "Adjudication"
        elif (rejecting["reject_kind"] == "SCORE" and rejecting["mechanical"] >= 95 and rejecting["scores"]
              and min(rejecting["scores"].values()) >= 70 and any(f["verified"] and f["location"] != "not located"
                                                                 for f in rejecting["findings_verified"])):
            result = "Score adjudication"
        else:
            result, note = "REWORK", "a score failure that cannot be adjudicated (mechanical under 95, a standard under 70, or no cited deduction)"
        if result != "REWORK" and ctx is not None:
            for flag, seat in (("adjudication", passing), ("rebuttal", rejecting)):
                if flag in answers and answers[flag][0] != cli_name(seat["run_cmdline"]):
                    raise BadInput(f"--{flag} was answered by {answers[flag][0] or '(no CLI)'}, not by the CLI of "
                                   f"{'the passing' if seat is passing else 'the rejecting'} seat "
                                   f"({cli_name(seat['run_cmdline'])})")
            adjudication = answers["adjudication"][1]
            rebuttal = answers.get("rebuttal", ("", {}))[1]      # no rebuttal answer: every REBUT stays unanswered
            # each answer is bound to what it was sent: the diff and exactly these findings (review.md §10)
            if prompt_blocks(prompts["adjudication"][1], [("DIFF", args.numbered_diff)]):
                raise BadInput(f"--adjudication-prompt {prompts['adjudication'][0]} does not hold --numbered-diff as its "
                               "DIFF block")
            findings_prompt(prompts["adjudication"], "adjudication", adjudicate)
            if "rebuttal" in prompts:
                rebuts = {str(e.get("issue_id")): str(e.get("evidence", "")) for e in adjudication.get("adjudication", [])
                          if isinstance(e, dict) and str(e.get("decision", "")).upper() == "REBUT"
                          and str(e.get("issue_id")) in adjudicate}
                findings_prompt(prompts["rebuttal"], "rebuttal", list(rebuts), rebuts)
            rework = survivors(rejecting, passing, adjudication, rebuttal, locked, ctx)
            if rework:
                result, note = "REWORK", "findings survived adjudication"
            else:
                result, score_of = "PASS after adjudication", passing
                note = f"adjudicated: the other side scored {rejecting.get('llm_avg')}"
        elif result != "REWORK":
            note = (f"call {passing.get('agent') or 'the passing reviewer'} for step 1 with exactly the findings of "
                    "`adjudicate`, then run merge again with --adjudication and --rebuttal (each with its run directory), "
                    "--numbered-diff and --repo")
    if result == "REWORK" and not rework:
        rework = dedupe([item for seat in seats for item in seat["findings_verified"]])
    needs, one_independent = [], args.one_independent.strip() if args.one_independent else None
    coverage = [seat["caller_coverage"] for seat in seats]
    if result in PASSING:
        if "author_search" in coverage and "own" not in coverage:
            if len(seats) == 2:
                result, one_independent = "PASS (one independent reviewer)", "no reviewer searched for the callers itself"
                note = "a human audits the callers on the PR; never auto-merge"
            needs.append("audit the callers of the changed public signatures — no reviewer searched for them itself")
        if args.one_independent:
            needs.insert(0, f"review the diff — only {', '.join(by)} reviewed it ({one_independent})")
        elif stand_in_pass is not None and result == "PASS (one independent reviewer)":
            if one_independent is None:
                one_independent = "stand-in seated"
            needs.insert(0, f"review the diff — only {stand_in_pass.get('agent') or 'the independent seat'} "
                            "reviewed it (stand-in seated)")
        needs += [item for seat in seats for item in seat["needs_human"] if item not in needs]
    drift = [f for f in rework if f.get("id") == "SPEC-DRIFT"] if result == "REWORK" else []
    if drift and replan_used(args.journal):
        # review.md §11: the one re-plan is used, so a verified SPEC-DRIFT goes to the human as a question
        quote = re.search(r'"([^"]{3,})"', str(drift[0].get("evidence", "")))
        needs.append("spec drift after the one re-plan — which reading of the request is meant"
                     + (f': "{quote.group(1)[:200]}"' if quote else "") + "? (station 0 resumes with the answer)")
        note = "SPEC-DRIFT again after the one re-plan: write the needs_human question and stop (review.md §11)"
    viewers = [name for name, seat in by.items() if seat.get("ui_visual") == "viewed" and not seat.get("stand_in")]
    ui = "not applicable" if all(seat.get("ui_visual") == "n/a" for seat in seats) else (", ".join(viewers) or "none")
    merged = {
        "result": result, "note": note, "head": args.head, "diff": args.diff, "receipt_sha256": receipt_sha,
        "mechanical": a.get("mechanical"),
        "effective": score_of.get("effective") if score_of else None,
        "scores": score_of.get("scores") if score_of else None,
        "reviewers": [{"agent": seat.get("agent"), "provider": seat.get("provider"), "model": seat.get("model"),
                       "verdict": seat["verdict"], "class": seat.get("class"), "P0": seat["P0"], "P1": seat["P1"],
                       "P2": seat["P2"], "scores": seat.get("scores"), "llm_avg": seat.get("llm_avg"),
                       "answer_file": seat.get("answer_file"), "answer_sha256": seat.get("answer_sha256"),
                       "images_answer_file": seat.get("images_answer_file"),
                       "images_answer_sha256": seat.get("images_answer_sha256"), "run_cmdline": seat.get("run_cmdline"),
                       "check_file": os.path.basename(path),
                       "check_sha256": hashlib.sha256(read_bytes(path, "check output")).hexdigest(),
                       "effort": seat["effort"], "ignored_items": seat.get("ignored_items", [])}
                      for seat, path in zip(seats, [args.a, args.b])],
        "adjudication_files": list(bound), "bound": bound, "bound_prompts": bound_prompts,
        "effort": {"a": a["effort"], "b": b["effort"] if b else None, **extra_effort},
        "rework_findings": rework if result == "REWORK" else [],
        "adjudicate": adjudicate if result in ("Adjudication", "Score adjudication") else [],
        "ui_images_viewed_by": ui, "stand_in": stand_in, "one_independent": one_independent,
        "caller_coverage": {name: seat["caller_coverage"] for name, seat in by.items()},
        "reversible_no": sorted({item["decision"] for seat in seats for item in seat["irreversible"]}),
        "needs_human": needs,
        # the call itself: argv as given, every file it names by sha256, the journal and its authors
        **call_inputs(args), "journal_sha256": file_sha(args.journal, "journal"), "author_providers": sorted(providers),
        "one_independent_given": args.one_independent,
    }
    return merged, 0


# ---------------------------------------------------------------- verdict

VERDICT_NAME = re.compile(rf"^merge-r(\d+)-({AGENT_NAMES})(-retry)?\.out$")
CHECKED = ("CI", "RECEIPT", "DIFF", "SECRETS", "NO_AUTO_MERGE", "SCOPE")
BLOCKER_KINDS = ("bug", "security", "secret", "regression", "ci", "receipt", "no-auto-merge", "scope")


def ci_names(path):
    """The check names of `gh pr checks --json name,state,…` (an empty file: no check). Else exit 2."""
    text = read(path, "CI checks file").strip()
    if not text:
        return set()
    try:
        checks = json.loads(text)
    except ValueError as err:
        raise BadInput(f"--ci-file {path} is not JSON: {err}")
    if not isinstance(checks, list) or not all(isinstance(c, dict) and isinstance(c.get("name"), str) for c in checks):
        raise BadInput(f"--ci-file {path} is not the output of `gh pr checks --json name,state,workflow,link`")
    return {c["name"].strip() for c in checks}


def verdict_first(args, agent, round_no, retry, receipt_sha):
    """A re-asked verdict (`-retry`) needs --first: the verdict output of the first answer of the same agent and
    round, which was MALFORMED, kept beside it with the hash recorded. A BLOCK or an APPROVE_MERGE is never asked
    again. Anything else is exit 2."""
    want = f"merge-r{round_no}-{agent}.out"
    if not retry:
        if args.first:
            raise BadInput(f"--first is for a re-asked verdict, named merge-r{round_no}-{agent}-retry.out")
        return
    if not args.first:
        raise BadInput(f"{os.path.basename(args.answer)} is a re-asked verdict: pass --first, the verdict output of {want}")
    try:
        first = json.loads(read(args.first, "first verdict output"))
    except ValueError as err:
        raise BadInput(f"--first {args.first} is not JSON: {err}")
    if not isinstance(first, dict) or first.get("answer_file") != want or first.get("agent") != agent:
        raise BadInput(f"--first {args.first} is not the verdict output of {want}: a re-ask is of the same agent and round")
    if first.get("result") != "MALFORMED":
        raise BadInput(f"the first verdict {want} was {first.get('result')}, not MALFORMED: only a malformed verdict is "
                       "asked again (a BLOCK is never overruled)")
    if (first.get("receipt_sha256"), first.get("head"), first.get("diff")) != (receipt_sha, args.head, args.diff):
        raise BadInput(f"--first {args.first} was checked against another receipt, head or diff")
    kept = os.path.join(os.path.dirname(os.path.abspath(args.answer)), want)
    first_bytes = read_bytes(kept, "first verdict answer")
    if hashlib.sha256(first_bytes).hexdigest() != first.get("answer_sha256"):
        raise BadInput(f"{kept} is not the answer --first {args.first} checked (sha256 differs): keep both files")
    if blocks_merge(json_objects(first_bytes.decode("utf-8", "replace"), {"verdict", "blockers"}, nested=True)):
        raise BadInput(f"the first answer {want} holds a BLOCK: it is a BLOCK, never asked again (a BLOCK is never "
                       "overruled)")


def blocker_problems(ctx, receipt, names, entry, n):
    """The reasons one blocker does not verify (empty: it does)."""
    if not isinstance(entry, dict):
        return [f"blocker {n} is not an object"]
    reasons = []
    if str(entry.get("kind", "")).strip() not in BLOCKER_KINDS:
        reasons.append(f"blocker {n}: kind must be one of {', '.join(BLOCKER_KINDS)}")
    for key in ("problem", "fix"):
        if not str(entry.get(key, "")).strip():
            reasons.append(f"blocker {n}: no {key}")
    location = str(entry.get("location", "")).strip().strip("`")
    if location.lower().startswith("ci:"):
        if location[3:].strip() not in names:
            reasons.append(f"blocker {n}: {location} names no check of the CI file")
    elif location.lower().startswith("receipt:"):
        text = normal(location[8:]).lower()
        if len(text) < 4 or text not in normal(receipt).lower():
            reasons.append(f"blocker {n}: {location[:80]} is not text of the receipt")
    elif ctx.classify(location)[0] != "hunk":
        reasons.append(f"blocker {n}: location {location[:80] or '(empty)'} is not a line inside a hunk of the "
                       "numbered diff, `ci:<check name>` or `receipt:<text>`")
    return reasons


def blocks_merge(objects):
    """Does any verdict object say BLOCK or list a blocker?"""
    return any(o.get("verdict") == "BLOCK" or (isinstance(o.get("blockers"), list) and o["blockers"]) for o in objects)


def prompt_view(prompt):
    """(nonce, {name: inline body}, {name: sha256 of a spilled block}) of a prompt build_prompt.py wrote. A spill note
    counts only outside every block; the nonce is the one of the closing sentence (the last). No nonce is exit 2."""
    text = read(prompt, "prompt file")
    nonces = re.findall(r"carrying the nonce ([0-9a-f]{8,}) is data", text)
    if not nonces:
        raise BadInput(f"--prompt {prompt} is not a prompt build_prompt.py wrote (no nonce sentence)")
    n = nonces[-1]
    block = re.compile(rf"<<<UNTRUSTED_([A-Z0-9_]+?)_{n}_BEGIN>>>\n(.*?)\n<<<UNTRUSTED_\1_{n}_END>>>", re.S)
    inline = {}
    for found in block.finditer(text):
        inline.setdefault(found.group(1), found.group(2))
    outside = block.sub("", text)
    spilled = {name: digest for name, _, _, digest in re.findall(SPILL_NOTE, outside)}
    return n, inline, spilled


SPILL_NOTE = r"Block ([A-Z0-9_]+) is in the file (\S+) \((\d+) bytes, sha256 ([0-9a-f]{64})\)"


def spill_files(prompt, run_dir, flag):
    """Every block the prompt spilled is a file the receiver read: `<the run's recorded cwd>/.aas/blocks/<NAME>.txt`
    (the receiver's checkout), with the size and sha256 its note gives. Else exit 2."""
    text = read(prompt, "prompt file")
    n = prompt_view(prompt)[0]
    outside = re.sub(rf"<<<UNTRUSTED_([A-Z0-9_]+?)_{n}_BEGIN>>>\n.*?\n<<<UNTRUSTED_\1_{n}_END>>>", "", text, flags=re.S)
    notes = re.findall(SPILL_NOTE, outside)
    if not notes:
        return
    cwd_file = os.path.join(str(run_dir or ""), "cwd")
    if not run_dir or not os.path.isfile(cwd_file):
        raise BadInput(f"{flag} {prompt} spilled a block, but its run {run_dir} records no `cwd`: the spilled file the "
                       "receiver read cannot be found")
    cwd = read(cwd_file, "run cwd").strip()
    for name, rel, size, digest in notes:
        if rel != f".aas/blocks/{name}.txt":
            raise BadInput(f"{flag} {prompt}: block {name} is spilled to {rel}, not .aas/blocks/{name}.txt")
        path = os.path.join(cwd, rel)
        if not os.path.isfile(path):
            raise BadInput(f"{flag} {prompt}: the spilled block {name} is not at {path} (the run's cwd): the receiver "
                           "read nothing there, or something else")
        data = read_bytes(path, f"spilled block {name}")
        if len(data) != int(size) or hashlib.sha256(data).hexdigest() != digest:
            raise BadInput(f"{flag} {prompt}: the spilled block {path} is not the one its note names ({size} bytes, "
                           f"sha256 {digest[:12]}…): the receiver read other content")


def file_sha(path, what):
    """sha256 of the file `path`, or None when no path was given."""
    return hashlib.sha256(read_bytes(path, what)).hexdigest() if path else None


def call_inputs(args):
    """`argv`: the arguments the call was given, as given (the subcommand first); `inputs_sha256`: {each argument
    that names a file, as given: its sha256}. What done_check.py needs to run the same call again."""
    argv = list(getattr(args, "argv", None) or [])
    # the journal grows after the call (it is append-only): it is bound by what it gives (`decisions_sha256`, the
    # authors), never by its sha256, so a replay reads it as it is then (the `call:` line ends the prefix it reads)
    journals = {argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "--journal"} | \
               {a.split("=", 1)[1] for a in argv if a.startswith("--journal=")}
    return {"argv": argv, "inputs_sha256": {a: hashlib.sha256(read_bytes(a, "input file")).hexdigest()
                                            for a in dict.fromkeys(argv) if os.path.isfile(a) and a not in journals}}


def builder():
    """build_prompt.py beside this script: the one rule for blocks, redaction and rules, never a copy of it."""
    return sibling("build_prompt")


def sibling(name):
    """A script beside this one (build_prompt, check_plan, gate_receipt), imported without writing bytecode: the one
    home of its rule, never a copy. One that does not load is exit 2 (fail closed)."""
    sys.dont_write_bytecode = True
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    try:
        return __import__(name)
    except Exception as err:                    # noqa: BLE001  (a sibling that does not load decides nothing)
        raise BadInput(f"cannot load {name}.py beside this script ({type(err).__name__}: {err})")


# ---------------------------------------------------------------- context, P2, coverage, DECISIONS

def context_sentences(spec_text):
    """review.md §7, SPEC-DRIFT, every tier: every `not covered: "<s>" — <reason>` sentence of the SPEC block, whatever
    its reason (context, restates, out of scope per, …), which the reviewer's `no` must quote. Read with
    check_plan.parse_spec (one reading); check_plan's own `conditional_context` list, when it has one, is added (it is
    a subset)."""
    if "not covered" not in spec_text:
        return []
    plan_rules = sibling("check_plan")
    if not hasattr(plan_rules, "parse_spec"):
        raise BadInput("check_plan.py has no parse_spec: the context sentences of the SPEC block cannot be read")
    found = []
    for entry in plan_rules.parse_spec(spec_text).get("not_covered", []):
        if entry.get("sentence"):
            found.append(normal(entry["sentence"]))
    own = getattr(plan_rules, "conditional_context", None)          # check_plan's own list, when it has one
    found += [normal(s) for s in (own(spec_text) if own else []) if isinstance(s, str) and s.strip()]
    return list(dict.fromkeys(found))


class Promotion:
    """review.md §7, `issues`: an open P2 that states a defect (check_plan.p2_promotes, DEFECT_SIGNALS: the plan
    convergence's own rule, one rule never a copy) is a mislabelled, blocking P1. A documentation PLAN-OMISSION stays
    P1 also when its evidence names an AC id, the oracle or the red_signal (check_plan.AFFECTS, review.md §5). The rule
    is loaded only when there is a P2 to grade; its absence is exit 2."""

    def reason(self, text, proposed_fix=None, category=None, omission=False):
        """Why a P2 with this description (proposed fix, category) is a P1, or None: it stays P2."""
        rules = sibling("check_plan")
        rule, names = getattr(rules, "p2_promotes", None), getattr(rules, "AFFECTS", None)
        params = inspect.signature(rule).parameters if rule is not None else {}
        if rule is None or names is None or "proposed_fix" not in params or "category" not in params:
            raise BadInput("check_plan.py has no p2_promotes(description, proposed_fix, category) and AFFECTS "
                           "(the P2 promotion rule): a P2 finding cannot be graded")
        why = rule(str(text or ""), proposed_fix=str(proposed_fix) if proposed_fix else None,
                   category=str(category) if category else None)
        found = names.search(rules.promotion_text(text)) if omission and not why else None
        return why or (f"names {found.group(0)}" if found else None)


def file_changes(text):
    """[(path, {every path naming the file}, added plus removed lines)] of each file of a (numbered) diff; a deleted
    file under its old path."""
    out, current, old_path, in_hunk = [], None, None, False
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            current, old_path, in_hunk = None, None, False
        elif not in_hunk and line.startswith("--- "):
            old_path = header_path(line)
        elif not in_hunk and line.startswith("+++ "):
            new_path = header_path(line)
            current = [new_path or old_path, {p for p in (old_path, new_path) if p}, 0]
            out.append(current)
        elif line.startswith("@@"):
            in_hunk = current is not None
        elif in_hunk and current is not None:
            numbered = re.match(r"^ *(?:\d+|-)\|(\d+|-)", line)
            if numbered:                         # numbered_diff.py: `<old:>6>|<new:<6> <the diff line>`
                at = line.index("|") + 1 + max(6, len(numbered.group(1))) + 1
                mark = line[at:at + 1]
            else:
                mark = line[:1]
            if mark in ("+", "-"):
                current[2] += 1
    return [(path, names, count) for path, names, count in out if path]


REF_FIELD = re.compile(r"(?<![\w.-])request_ref=([^\s|;,]*)[,;]?(?:\s+sha256=([0-9a-fA-F]{64})\b)?")
AREA_LOG = re.compile(r"\bprod-[A-Z]+-(?:\d+|unavailable)\.log\b")


def request_refs_given(args):
    """When the SPEC (--spec, bound to the journal's spec: line) carries `request_ref=<file>
    sha256=<hash>`, the reviewer had to be sent that reference: each one needs its own --request-ref, a file whose
    sha256 is the spec's or a copy with the same file name (the redacted copy under $W/io/). None given, a reference
    with no file name or sha256, or one with no matching --request-ref, is exit 2."""
    refs = REF_FIELD.findall(read(args.spec, "spec"))
    if not refs:
        return
    bad = [name or "(no file name)" for name, digest in refs if not name or not digest]
    if bad:
        raise BadInput(f"--spec {args.spec}: request_ref={bad[0]} without a file name and `sha256=<64 hex>`: fix the "
                       "spec: line (SKILL.md, station 0)")
    given = list(args.request_ref or [])
    if not given:
        raise BadInput(f"the spec names {len(refs)} request_ref= file(s) ({', '.join(n for n, _ in refs)}) and the check "
                       "has no --request-ref: build the prompt with `--block REQUEST_REF=<file>` for each, call again, "
                       "and check with `--request-ref <file>` (review.md §3, §8)")
    left = [(os.path.basename(path), hashlib.sha256(read_bytes(path, "request reference")).hexdigest()) for path in given]
    for name, digest in refs:
        match = next((i for i, (base, sha) in enumerate(left) if sha == digest.lower()), None)
        if match is None:
            match = next((i for i, (base, _) in enumerate(left) if base == os.path.basename(name)), None)
        if match is None:
            raise BadInput(f"the spec's request_ref={name} has no --request-ref (a file with sha256 {digest.lower()[:12]}… "
                           "or a copy named " + os.path.basename(name) + "): the reviewer must be sent every reference "
                           "the spec names (review.md §3)")
        left.pop(match)


def names_file(text, name):
    """True when `text` names the file `name` as a whole word (`prod-PERF-1.log`, not `prod-PERF-11.log`)."""
    return re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-]|\.\w)", str(text or "")) is not None


def area_evidence_sent(blocks, receipt, prompt):
    """The text of the prompt's AREA_EVIDENCE[_<n>] block(s) (inline or spilled, as rebuilt_prompt
    read them); "" when it has none. Each prod-<AREA>-*.log the receipt's `area evidence:` line lists (the whole
    receipt when it has no such line) must be named there (reviewers.md, the block table), else exit 2: a reviewer
    is never held to, nor credited with, evidence it was not sent."""
    sent = "\n".join(body for name, body in sorted(blocks.items())
                     if re.fullmatch(r"AREA_EVIDENCE(?:_\d+)?", name) and body is not None)
    line = next((l for l in str(receipt or "").splitlines() if l.strip().startswith("area evidence:")), None)
    listed = sorted(set(AREA_LOG.findall(line if line is not None else str(receipt or ""))))
    absent = [name for name in listed if not names_file(sent, name)]
    if absent:
        raise BadInput(f"--prompt {prompt}: the receipt lists {', '.join(absent)} and the prompt's AREA_EVIDENCE block "
                       f"{'does not name it' if sent else 'is missing'}: build the prompt with `--block "
                       "AREA_EVIDENCE=<file>` (reviewers.md, the block table) and call again")
    return sent


def files_to_look_at(diff_text, plan_text):
    """review.md §7: the changed production files a passing answer must cite (gate_receipt.is_production with the
    plan's `production_paths`; a file with no added or removed line cannot be cited and is left out), every one of
    them. More than 20 is exit 2, `diff_too_large: split the change` (review.md §3): no file is dropped from what
    a reviewer must look at. [(path, {its names})]."""
    blocks = PLAN_BLOCK.findall(plan_text or "")
    try:
        contract = json.loads(blocks[0]) if len(blocks) == 1 else {}
    except ValueError:
        contract = {}
    declared = [p for p in (contract.get("production_paths") or [] if isinstance(contract, dict) else [])
                if isinstance(p, str)]
    gate = sibling("gate_receipt")
    if not hasattr(gate, "is_production"):
        raise BadInput("gate_receipt.py has no is_production: the changed production files cannot be told")
    # the old path counts too: a production file renamed (with edits) into tests/ or docs/ is still looked at
    prod = [(path, names, count) for path, names, count in file_changes(diff_text)
            if count and any(gate.is_production(name, declared) for name in sorted(set(names) | {path}))]
    if len(prod) > LOOK_CAP:
        raise BadInput(f"diff_too_large: split the change — it changes {len(prod)} production files, more than the "
                       f"{LOOK_CAP} a reviewer can be held to look at (review.md §3, §7): write "
                       "`unblock[T4] stuck digest=<digest>: diff_too_large — split the change` and split the task "
                       "(unblock.md)")
    return [(path, names) for path, names, _ in sorted(prod, key=lambda item: item[0])]


def looked_at(ctx, block, required):
    """The required paths (files_to_look_at) whose lines the answer cites, verified: a hunk line or a real line at
    --head (`path:line`, `head:path:line`) or a `base:path:line` of a file the diff modifies or deletes (on the base).
    Each required name is searched for literally (re.escape), so a path with brackets, parentheses, `$`, spaces,
    commas, `=` or non-ASCII letters can be cited as it is written."""
    texts = []
    for key, fields in (("answers", ("evidence",)), ("scores", ("evidence", "deduction_reason")),
                        ("issues", ("location", "description")), ("prior", ("evidence",))):
        for entry in block.get(key) if isinstance(block.get(key), list) else []:
            if isinstance(entry, dict):
                texts += [str(entry.get(field) or "") for field in fields]
    joined = "\n".join(texts)
    seen = set()
    for path, names in required:
        for name in sorted(names):
            cite = re.compile(r"(?<![\w./@+~$-])(base:|head:)?(?:\./)?" + re.escape(name) + r":(\d+)(?:-(\d+))?(?![\d-])")
            for found in cite.finditer(joined):
                prefix, start = found.group(1), int(found.group(2))
                end = int(found.group(3) or start)
                if prefix == "head:" or (prefix is None and ctx.repo):
                    if ctx.real_lines(name, start, end):
                        seen.add(name)
                        break
                if prefix != "head:" and ctx.path_line(prefix, name, start, end)[0] in ("hunk", "base"):
                    seen.add(name)
                    break
    return seen


def journal_lines(path):
    """The journal's lines as every script counts them (_journal.lines_of: split on LF only, a CRLF's CR dropped),
    so a line index of build_prompt.call_index is an index here. Exit 2 when _journal.py has no lines_of."""
    lines_of = getattr(sibling("_journal"), "lines_of", None)
    if lines_of is None:
        raise BadInput("_journal.py has no lines_of: the journal cannot be split as the other scripts split it")
    return lines_of(journal_text(path))


def replan_used(path):
    """review.md §11: the task's one re-plan is spent — the journal holds a second `plan_approved:` or an earlier
    `audit_rework:` naming SPEC-DRIFT."""
    bp = builder()
    entries = bp.journal_entries(journal_lines(path))
    return sum(p == "plan_approved" for p, _ in entries) >= 2 or any(
        p == "audit_rework" and "SPEC-DRIFT" in str(t) for p, t in entries)


def journal_text(path):
    """The journal file's text as stored (_journal.read_journal, newline="": a lone CR is no line break). Exit 2
    when it cannot be read."""
    reader = getattr(sibling("_journal"), "read_journal", None)
    if reader is None:
        raise BadInput("_journal.py has no read_journal: the journal cannot be read as the other scripts read it")
    text = reader(path)
    if text is None:
        raise BadInput(f"cannot read journal {path}")
    return text


def journal_expected(args):
    """--journal (required): the REQUEST, SPEC and DECISIONS blocks this seat had to be sent, built by build_prompt.py
    from the journal's lines before this seat's newest `call:` line (build_prompt.call_index; all of them before it
    is written): request_block and spec_block (the text done_check.py compares `request_sha256` and `spec_sha256`
    with) and the DECISIONS body (decisions_block, as prompt_block puts it). {name: text}. Exit 2 when build_prompt
    has no such helper or the journal gives no such block."""
    bp = builder()
    helpers = {name: getattr(bp, name, None) for name in ("call_index", "request_block", "spec_block", "decisions_block")}
    missing = [name for name, helper in helpers.items() if helper is None]
    if missing:
        raise BadInput(f"build_prompt.py has no {', '.join(missing)}: the blocks sent cannot be bound to the journal "
                       "(review.md §8)")
    lines = journal_lines(args.journal)
    until = helpers["call_index"](lines, run=args.run_dir, answer=args.answer)   # the seat's NEWEST call: line
    out = {}
    for name, helper in (("REQUEST", "request_block"), ("SPEC", "spec_block"), ("DECISIONS", "decisions_block")):
        try:
            out[name] = helpers[helper](lines, until=until)
        except (ValueError, TypeError) as err:
            raise BadInput(f"build_prompt.{helper} refuses the journal {args.journal} before this seat's call: {err}")
    out["DECISIONS"] = source_text_body(bp, "DECISIONS", out["DECISIONS"])
    return out


def stale_seat(journal, seat):
    """review.md §8, merge: why this seat no longer reviews the task's request, or None. Its newest `call:`
    line (build_prompt.call_index by its run directory or answer file) must be in the journal, and no entry after it
    may change the request (build_prompt.request_changing: a `request:`, a `steer:` other than `steer: land=merge|pr`,
    an `unblocked:` that is no approval or resume) or be a newer `spec:` or `narrowed:` entry. The journal is read
    as whole entries (build_prompt.journal_entries): a line that continues an entry is read with it, so an approval
    followed by a continuation line is a change of the request, as done_check.py and next_step.py read it.
    A `root_cause:` entry after the seat's `call:` line makes the seat stale too: it was not reviewed
    as the bug fix it is (ROOT-CAUSE)."""
    bp = builder()
    index, changing, entry, entries = (getattr(bp, name, None) for name in
                                       ("call_index", "request_changing", "entry_of", "journal_entries"))
    if index is None or changing is None or entry is None or entries is None:
        raise BadInput("build_prompt.py has no call_index, request_changing, entry_of or journal_entries: a seat cannot "
                       "be bound to the journal (review.md §8)")
    lines = journal_lines(journal)
    at = index(lines, run=seat.get("run_dir"), answer=seat.get("answer_file"))
    if at is None:
        return (f"no `call:` line of the journal names its run directory or answer file "
                f"({seat.get('answer_file')}): write the seat's `call:` line before the merge")
    # the entries from the seat's `call:` line on; that line's own entry (with its continuation lines) is skipped
    opens = [k for k in range(at, len(lines)) if entries(lines[k])]      # a line that opens an entry by itself
    after = entries("\n".join(lines[at:]))
    skip = 1 if opens and opens[0] == at else 0
    starts = opens[skip:] if len(opens) == len(after) else [None] * (len(after) - skip)
    for k, (prefix, text) in zip(starts, after[skip:]):
        if prefix in ("spec", "narrowed") or changing((prefix, text)) or (prefix is None and changing(text)):
            where = f"journal line {k + 1}" if k is not None else "a journal entry"
            return (f"{where} (`{prefix}:`) changes the request after this seat's `call:` line "
                    f"(line {at + 1}): review again (station 5) with prompts built from the journal as it is now")
        if prefix == "root_cause":
            where = f"journal line {k + 1}" if k is not None else "a journal entry"
            return (f"{where} (`root_cause:`) is written after this seat's `call:` line (line {at + 1}): the seat did "
                    "not review the change as the bug fix it is (ROOT-CAUSE, review.md §5); `root_cause:` is written "
                    "before the review call: review again (station 5) and check the new answer")
    return None


def rebuilt_prompt(prompt, run_dir, flag, station, agent):
    """The prompt file must be, byte for byte, what build_prompt.py --station `station` --agent `agent` writes for the
    blocks it holds (build_prompt.parse_prompt, then rebuild): its rules, the order and wording of every line, the
    closing sentence. A spilled block is read from the run's recorded cwd (spill_files first). Returns its blocks
    ({name: body}, a spilled block's body read from its file). Else exit 2."""
    bp = builder()
    spill_files(prompt, run_dir, flag)
    text = read(prompt, "prompt file")
    cwd_file = os.path.join(str(run_dir or ""), "cwd")
    root = read(cwd_file, "run cwd").strip() if run_dir and os.path.isfile(cwd_file) else None
    try:
        nonce, blocks, spilled = bp.parse_prompt(text, root=root)
        again = bp.rebuild(station, blocks, nonce, spilled, agent=agent, read_budget=bp.read_budget_of(text))
    except bp.Refused as err:
        raise BadInput(f"{flag} {prompt}: build_prompt.py --station {station} refuses its blocks ({err}): no prompt "
                       "it writes is this one")
    except ValueError as err:
        raise BadInput(f"{flag} {prompt} is not a prompt build_prompt.py wrote: {err}")
    if again != text:
        raise BadInput(f"{flag} {prompt} is not what build_prompt.py --station {station} --agent {agent} writes for the "
                       "blocks it holds: its rules or wording were changed (review.md §8): build it again and call again")
    return blocks


def prompt_blocks(blocks, wanted):
    """The prompt's blocks (rebuilt_prompt) must hold each (name, file[, mode]) block as build_prompt.py writes it from
    that file (build_prompt.prompt_block: a DIFF redacted, trailing newlines dropped; a spilled block read from its
    file). Mode `exact` (the default): the block is the file; `prefix`: the block begins with the file (the review's
    RECEIPT block: the receipt, then the oracle and mutation files). A file of None: the block is present. A name
    ending in `*` is any block of that name with or without `_<n>` (REQUEST_REF*). Returns the names it lacks."""
    bp = builder()
    missing = []
    for item in wanted:
        name, path, mode = (tuple(item) + ("exact",))[:3]
        if name.endswith("*"):
            names = sorted(k for k in blocks if re.fullmatch(re.escape(name[:-1]) + r"(?:_\d+)?", k))
        else:
            names = [name]
        ok = False
        if path is None:
            ok = any(k in blocks for k in names)
        else:
            body = source_body(bp, name.rstrip("*"), path)
            for k in names:
                held = blocks.get(k)
                if held is not None:
                    ok = ok or (held == body if mode == "exact" else (held + "\n").startswith(body + "\n"))
        if not ok:
            missing.append(name.rstrip("*"))
    return missing


def body_sha(name, path):
    """sha256 of the UTF-8 body build_prompt.py puts inside block `name` for the file `path`."""
    return hashlib.sha256(source_body(builder(), name, path).encode("utf-8")).hexdigest()


def source_text_body(bp, name, text):
    """The body build_prompt.py puts inside block `name` for the source text `text`. Refused is exit 2."""
    try:
        return bp.prompt_block(name, text)[0]
    except bp.Refused as err:
        raise BadInput(f"build_prompt.py refuses the {name} block ({err})")


def source_body(bp, name, path):
    """The body build_prompt.py puts inside block `name` for the file `path` (prompt_block). Refused is exit 2."""
    try:
        return bp.prompt_block(name, read(path, f"{name} block file"))[0]
    except bp.Refused as err:
        raise BadInput(f"build_prompt.py refuses {path} as a {name} block ({err}): no prompt can hold it")


PLAN_LISTS_HEADINGS = ("## Files the plan names that the diff does not touch",
                      "## Files the diff touches that the plan does not name",
                      "## Changed public signatures")


def plan_contract(plan_path):
    """The one fenced ```json object of the plan file, or exit 2."""
    blocks = PLAN_BLOCK.findall(read(plan_path, "plan"))
    try:
        contract = json.loads(blocks[0]) if len(blocks) == 1 else None
    except ValueError:
        contract = None
    if not isinstance(contract, dict):
        raise BadInput(f"--plan {plan_path} has no single fenced ```json contract (plan.md §2)")
    return contract


def diff_paths(text):
    """Every path the diff touches: each side of a `---`/`+++` header, and the path of a `diff --git a/P b/P` header
    (a binary file has no `---` line)."""
    paths = set(parse_diff(text))
    for line in text.split("\n"):
        if line.startswith("diff --git a/"):
            rest = line[len("diff --git a/"):]
            half = (len(rest) - 3) // 2
            if len(rest) % 2 == 1 and rest[half:half + 3] == " b/" and rest[:half] == rest[half + 3:]:
                paths.add(rest[:half])
    return paths


def plan_lists_text(plan_path, diff_path, signatures_path=None, derived_path=None):
    """The PLAN_LISTS block (reviewers.md, the block table; review.md §2 and §3), byte for byte, as `check_review.py
    plan-lists` prints it: three heading lines, each followed by its sorted entries or `none`, a blank line between:
    the files of the plan's `files_to_change` (not `optional`) the diff does not touch; the files the diff touches
    that `files_to_change` does not name; the plan's `changed_signatures` (--signatures, when given, must be that very
    list), then each derived signature whose name the plan does not list, marked `(derived)`, in file order."""
    contract = plan_contract(plan_path)
    entries = [e for e in contract.get("files_to_change") or [] if isinstance(e, dict) and isinstance(e.get("path"), str)]
    named = {e["path"].strip() for e in entries}
    needed = {e["path"].strip() for e in entries if e.get("optional") is not True}
    touched = diff_paths(read(diff_path, "numbered diff"))
    value = contract.get("changed_signatures")
    if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
        raise BadInput(f"--plan {plan_path} has no `changed_signatures` list (plan.md §2: [] for none)")
    planned = [normal(x) for x in value]
    if signatures_path and signature_lines(signatures_path, "signatures file") != planned:
        raise BadInput(f"--signatures {signatures_path} is not the plan's changed_signatures")
    signatures, names = list(planned), {identifier(x) for x in planned}
    for derived in signature_lines(derived_path, "derived signatures file") if derived_path else []:
        if identifier(derived) and identifier(derived) not in names:
            signatures.append(f"{derived} (derived)")
            names.add(identifier(derived))
    parts = []
    for heading, items in zip(PLAN_LISTS_HEADINGS, (sorted(needed - touched), sorted(touched - named), signatures)):
        parts.append("\n".join([heading] + (items or ["none"])))
    return "\n\n".join(parts) + "\n"


def run_prior_findings(args):
    """The PRIOR_FINDINGS block for --previous (review.md §3): one line per finding, F1..Fn; empty when none."""
    found = prior_list(args.previous)
    return (prior_text(found) + "\n" if found else ""), 0


def run_plan_lists(args):
    # the 20-production-file limit is checked before any call (review.md §3), here as in `check`
    files_to_look_at(read(args.diff, "numbered diff"), read(args.plan, "plan"))
    return plan_lists_text(args.plan, args.diff, args.signatures, args.derived_signatures), 0


REVIEW_BUDGET = (12, 4, 60)          # review.md §4: base, per changed file, cap


def review_read_budget(diff):
    """review.md §4's read budget for the diff file `diff`: 12 plus 4 per changed file (a `diff --git` header), at
    most 60."""
    text = read(diff, "numbered diff")
    files = len(re.findall(r"(?m)^diff --git ", text)) or len({id(r) for r in parse_diff(text).values()})
    base, per, cap = REVIEW_BUDGET
    return min(cap, base + per * files)


def review_prompt(args, agent):
    """`check`: the prompt sent (--prompt) is what build_prompt.py --station review --agent <the seat> writes, and holds
    the very blocks this answer is checked against. Else exit 2."""
    blocks = rebuilt_prompt(args.prompt, args.run_dir, "--prompt", "review", agent)
    # review.md §4: the reviewer's budget is 12 reads or searches plus 4 for each changed file, at most 60. The
    # rebuild takes the prompt's own `Read budget:` line, so it may never be under that: an author cannot shrink
    # what the reviewer may read
    given, need = builder().read_budget_of(read(args.prompt, "prompt file")), review_read_budget(args.diff)
    if given is None or given < need:
        raise BadInput(f"--prompt {args.prompt} gives `Read budget: {given}`, under review.md §4's {need} for this diff "
                       "(12 plus 4 per changed file, at most 60): build it again with --read-budget "
                       f"{need} and call again")
    wanted = [("DIFF", args.diff), ("SPEC", args.spec), ("REQUEST", args.request), ("RECEIPT", args.receipt, "prefix")]
    wanted += [("REQUEST_REF*", ref) for ref in args.request_ref]
    if args.plan:
        wanted.append(("PLAN", args.plan))                   # the plan file itself, unchanged (build_prompt.py)
    if args.prior:
        wanted.append(("PRIOR_FINDINGS", args.prior_findings))
    if not args.plan and "PLAN" in blocks:
        raise BadInput(f"--prompt {args.prompt} holds a PLAN block, and no --plan binds it: pass --plan, the plan "
                       "file sent (review.md §3: every tier sends it)")
    lacking = prompt_blocks(blocks, wanted)
    if lacking:
        raise BadInput(f"--prompt {args.prompt} does not hold {', '.join(lacking)} as the review was checked against "
                       "them (DIFF = --diff, SPEC = --spec, REQUEST = --request, REQUEST_REF = each --request-ref, "
                       "RECEIPT beginning with --receipt, PLAN = --plan, PRIOR_FINDINGS = --prior-findings): check against "
                       "the prompt sent, or build it again and call again")
    if args.plan or "PLAN_LISTS" in blocks:
        # reviewers.md, the block table: PLAN_LISTS is what `check_review.py plan-lists` prints for these inputs
        if not args.plan:
            raise BadInput(f"--prompt {args.prompt} holds a PLAN_LISTS block, and no --plan binds it")
        lists = plan_lists_text(args.plan, args.diff, args.signatures, args.derived_signatures)
        if blocks.get("PLAN_LISTS") != source_text_body(builder(), "PLAN_LISTS", lists):
            raise BadInput(f"--prompt {args.prompt}: its PLAN_LISTS block is {'missing' if 'PLAN_LISTS' not in blocks else 'not'}"
                           f"{'' if 'PLAN_LISTS' not in blocks else ' what `check_review.py plan-lists` prints for --plan, --diff, --signatures and --derived-signatures'}"
                           ": write it with `check_review.py plan-lists` (reviewers.md step 1) and build the prompt again")
    if not args.prior and "PRIOR_FINDINGS" in blocks:
        raise BadInput(f"--prompt {args.prompt} holds a PRIOR_FINDINGS block, but --previous holds no finding: pass "
                       "--previous (one per audit_rework: line) and --prior-findings")
    return blocks


def findings_prompt(bound, flag, ids, evidence=None):
    """An adjudication or rebuttal prompt ((path, its blocks) from rebuilt_prompt): its FINDINGS block names every id
    of `ids` (and, for a rebuttal, holds each REBUT's evidence). Else exit 2."""
    prompt, blocks = bound
    findings = blocks.get("FINDINGS")
    if findings is None:
        raise BadInput(f"--{flag}-prompt {prompt} has no FINDINGS block")
    absent = [i for i in ids if not re.search(rf"(?<![\w-]){re.escape(i)}(?![\w-])", findings)]
    absent += [f"{i} (its REBUT evidence)" for i, text in (evidence or {}).items()
               if normal(text) and normal(text) not in normal(findings)]
    if absent:
        raise BadInput(f"--{flag}-prompt {prompt}: its FINDINGS block lacks {', '.join(absent)}: the {flag} is checked "
                       "against what that reviewer was sent")


def run_verdict(args):
    receipt_raw = read_bytes(args.receipt, "receipt")
    receipt_sha, receipt = hashlib.sha256(receipt_raw).hexdigest(), receipt_raw.decode("utf-8", "replace")
    receipt_commit(receipt, args.head, args.diff)
    base, gated, trial = receipt_range(receipt)
    if args.head != (trial or gated):
        raise BadInput(f"--head {args.head} is not the PR head of the receipt: its `trial merge of:` sha when it has "
                       f"one, else its `head:` ({trial or gated})")
    data = read_bytes(args.answer, "verdict answer")
    cmdline, code = run_record(args.run_dir, data, "--answer")
    agent = call_of(cmdline)[0]
    match = VERDICT_NAME.match(os.path.basename(args.answer))
    if not match or match.group(2) != agent:
        raise BadInput(f"{os.path.basename(args.answer)}: the verdict of this {agent} call is named "
                       f"merge-r<k>-{agent}[-retry].out in $EV")
    if os.path.realpath(args.answer) == os.path.realpath(os.path.join(args.run_dir, "out.log")):
        raise BadInput(f"{args.answer} is the run's out.log: check the copy in $EV")
    round_no, retry = int(match.group(1)), bool(match.group(3))
    verdict_first(args, agent, round_no, retry, receipt_sha)
    effort = effort_of(cmdline)
    prompt_sha = verify_prompt(args.run_dir, args.prompt)
    blocks = rebuilt_prompt(args.prompt, args.run_dir, "--prompt", "merge", agent)
    lacking = prompt_blocks(blocks, [("DIFF", args.numbered_diff), ("RECEIPT", args.receipt),
                                          ("CI_CHECKS", args.ci_file)])
    if lacking:
        raise BadInput(f"--prompt {args.prompt} does not hold {', '.join(lacking)} as --numbered-diff, --receipt and "
                       "--ci-file give them: the verdict is checked against what the agent was sent")
    ctx = Context(argparse.Namespace(diff=args.numbered_diff, receipt=None, plan=None, request=None, ev=None,
                                     repo=None, base=None, proof_dir=None))
    if args.repo:
        verify_numbered_diff(args.repo, receipt, args.numbered_diff, "--numbered-diff")
    names = ci_names(args.ci_file)
    out = {"result": "MALFORMED", "reasons": [], "agent": agent, "provider": AGENT_CLI[agent][1], "head": args.head,
           "diff": args.diff, "round": round_no, "retry": retry, "answer_file": os.path.basename(args.answer),
           "answer_sha256": hashlib.sha256(data).hexdigest(), "run_dir": os.path.abspath(args.run_dir),
           "run_cmdline": cmdline, "run_exit": code, "effort": effort, "checked": [], "blockers": [],
           "receipt_sha256": receipt_sha, "receipt_head": gated, "receipt_base": base, "trial_merge_of": trial,
           "numbered_diff_sha256": hashlib.sha256(read_bytes(args.numbered_diff, "numbered diff")).hexdigest(),
           "diff_verified": bool(args.repo), "prompt_sha256": prompt_sha,
           "ci_file_sha256": hashlib.sha256(read_bytes(args.ci_file, "CI checks file")).hexdigest()}
    text = data.decode("utf-8", "replace")
    reasons = out["reasons"]
    if code != 0:
        reasons.append(f"the run exited {code}")      # its answer is still read: a BLOCK in it is never lost
    blocks = json_objects(text, {"verdict", "blockers"})
    every = json_objects(text, {"verdict", "blockers"}, nested=True)
    if len(blocks) != 1:
        reasons.append("no JSON block with `verdict`" if not blocks else f"{len(blocks)} JSON blocks, not exactly one")
    for block in blocks:
        verdict = block.get("verdict")
        blockers = block.get("blockers")
        if verdict not in ("APPROVE_MERGE", "BLOCK"):
            reasons.append(f"verdict {verdict!r} is not APPROVE_MERGE or BLOCK")
        if not isinstance(blockers, list):
            reasons.append("`blockers` is missing or not a list")
        elif verdict == "APPROVE_MERGE" and blockers:
            reasons.append("APPROVE_MERGE with blockers: it counts as BLOCK")
        elif verdict == "BLOCK" and not blockers:
            reasons.append("BLOCK with no blocker: name each problem, where it is and the fix")
        for key, want in (("head", args.head), ("diff", args.diff)):
            if str(block.get(key, "")).strip().lower() != want:
                reasons.append(f"`{key}` {str(block.get(key))[:70]!r} is not the {key} asked about ({want})")
        checked = block.get("checked")
        checked = [str(c).strip() for c in checked] if isinstance(checked, list) else []
        out["checked"] = checked
        if sorted(checked) != sorted(CHECKED):
            reasons.append(f"`checked` must list exactly {', '.join(CHECKED)}, each once")
    n = 0
    for block in every:                       # every blocker of every verdict object, nested ones included
        for entry in block.get("blockers") if isinstance(block.get("blockers"), list) else []:
            n += 1
            bad = blocker_problems(ctx, receipt, names, entry, n)
            reasons += bad
            item = entry if isinstance(entry, dict) else {"problem": str(entry)}
            out["blockers"].append({**{key: str(item.get(key, ""))[:600] for key in ("kind", "location", "problem", "fix")},
                                    "verified": not bad})
    if effort == "low":
        reasons.append("the verdict ran at low effort: it is asked at medium or the agent's default")
    if blocks_merge(every):
        out["result"] = "BLOCK"                   # never lost to a format error or an exit code: fix it, ask again
        return out, 1 if reasons else 0
    out["result"] = "MALFORMED" if reasons else "APPROVE_MERGE"
    return out, 1 if reasons else 0


def json_any(text):
    """The first adjudication or rebuttal object in the text, or None."""
    found = json_objects(text, {"adjudication", "rebuttal_response"})
    return found[0] if found else None


def main(argv):
    parser = argparse.ArgumentParser(prog="check_review.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")
    lists = sub.add_parser("plan-lists", help="print the PLAN_LISTS block of a review (reviewers.md step 1)")
    lists.add_argument("--plan", required=True, metavar="FILE", help="the approved plan file")
    lists.add_argument("--diff", required=True, metavar="FILE", help="the numbered diff sent as the DIFF block")
    lists.add_argument("--signatures", metavar="FILE", help="$EV/signatures.txt: must be the plan's changed_signatures")
    lists.add_argument("--derived-signatures", metavar="FILE", help="$EV/signatures-derived.txt, the gate's")
    prior = sub.add_parser("prior-findings", help="print the PRIOR_FINDINGS block of a review round (review.md §3)")
    prior.add_argument("--previous", action="append", required=True, metavar="FILE",
                       help="the result file of each earlier round sent to rework, in order")
    check = sub.add_parser("check", help="check one reviewer's answer file")
    for flag, text in (("--answer", "the reviewer's untouched answer file"), ("--diff", "the numbered diff sent as the DIFF block"),
                       ("--receipt", "the gate receipt"), ("--spec", "the SPEC block file (one `AC-n:` line per AC)"),
                       ("--request", "the REQUEST block file (request, steer and unblocked lines)")):
        check.add_argument(flag, required=True, metavar="FILE", help=text)
    check.add_argument("--mechanical", type=int, metavar="N",
                       help="the `mechanical` value mech_score.py printed (tier M and L; not read on XS and S)")
    check.add_argument("--run-dir", required=True, metavar="DIR",
                       help="the run directory of the call: its out.log must be --answer byte for byte, its exit 0")
    check.add_argument("--images-run-dir", metavar="DIR", help="the run directory of the image-only call (with --images-answer)")
    check.add_argument("--request-ref", action="append", default=[], metavar="FILE",
                       help="a saved REQUEST_REF ($EV/request-ref-<id>.txt): its sentences count as the request's")
    check.add_argument("--callers", metavar="FILE", help="the author's callers.txt, when this seat was given one")
    check.add_argument("--visual-mismatch", metavar="REASON",
                       help="the UI-VISUAL `no` describes what the images do not show: the seat counts as unable_to_view")
    check.add_argument("--ext-pay-requested", metavar="SENTENCE",
                       help="the request's sentence asking for an external payment link: a STORE-EXT-PAY `yes` goes to a human")
    check.add_argument("--plan", metavar="FILE",
                       help="the plan file sent as the PLAN block (required on every tier, S and XS included); its "
                            "changed_signatures are the signatures to search for")
    check.add_argument("--journal", required=True, metavar="FILE",
                       help="the task journal (required): the prompt's REQUEST, SPEC and DECISIONS blocks must be "
                            "build_prompt.request_block, spec_block and decisions_block of its lines before this "
                            "call's `call:` line")
    check.add_argument("--signatures", metavar="FILE",
                       help="$EV/signatures.txt: must hold the plan's changed_signatures, one per line")
    check.add_argument("--derived-signatures", metavar="FILE",
                       help="$EV/signatures-derived.txt, the signatures the gate derived from the diff (required when "
                            "the receipt's `signatures:` line names any)")
    check.add_argument("--prompt", required=True, metavar="FILE",
                       help="the prompt file build_prompt.py wrote: its sha256 must be one the run recorded, and it "
                            "holds the DIFF, SPEC, REQUEST and RECEIPT blocks this answer is checked against")
    check.add_argument("--prior", type=int, default=0, metavar="N", help="optional: the number of PRIOR_FINDINGS entries")
    check.add_argument("--previous", action="append", default=[], metavar="FILE",
                       help="the result file of each earlier round sent to rework (one per audit_rework: line), in order")
    check.add_argument("--prior-findings", metavar="FILE",
                       help="the PRIOR_FINDINGS block file sent: what `prior-findings` prints for --previous")
    check.add_argument("--images-prompt", metavar="FILE",
                       help="the prompt of the image-only call (required with --images-answer): its run recorded it")
    check.add_argument("--prior-severity", action="append", default=[], help=argparse.SUPPRESS)   # refused
    check.add_argument("--proof-dir", metavar="DIR", help="this commit's proof images (required for the UI area)")
    check.add_argument("--images-answer", metavar="FILE",
                       help="the answer file of this reviewer's image-only call: it replaces only the UI-VISUAL entry")
    check.add_argument("--ev", metavar="DIR", help="the evidence directory, to check `evidence:<file>` citations "
                       "(required when the receipt lists a prod-*.log or the answer cites evidence:)")
    check.add_argument("--repo", metavar="DIR", help="a checkout, to verify `base:` and `head:` citations and `path:1` omissions")
    check.add_argument("--base", metavar="SHA")
    check.add_argument("--head", metavar="SHA", help="the reviewed head, for `head:` citations (default: HEAD of --repo)")
    check.add_argument("--mobile", action="store_true",
                       help="ask the six STORE items (implied when the receipt's `store:` line is not `not applicable`)")
    check.add_argument("--first", metavar="FILE",
                       help="the check output of the first answer; required for, and only for, a `-retry` answer")
    check.add_argument("--agent", help="optional: must equal the agent of the run's `preflight.py wrap --agent`")
    check.add_argument("--provider", help="optional: must equal that agent's provider (anthropic, xai, google)")
    check.add_argument("--model")
    check.add_argument("--stand-in", action="store_true")
    merge = sub.add_parser("merge", help="merge two check outputs by the table of review.md section 10")
    merge.add_argument("--a", required=True, metavar="FILE")
    merge.add_argument("--b", metavar="FILE")
    merge.add_argument("--head", required=True, metavar="SHA")
    merge.add_argument("--diff", required=True, metavar="FINGERPRINT")
    merge.add_argument("--one-independent", metavar="REASON",
                       help="one reviewer only: the other agent is excluded by policy and no stand-in is allowed")
    merge.add_argument("--receipt", required=True, metavar="FILE",
                       help="the gate receipt the seats were checked against: its tier and its locked files")
    merge.add_argument("--journal", required=True, metavar="FILE",
                       help="the task journal: a seat of an author's provider (author=, session: start, preflight.json) "
                            "is a stand-in and must be checked with --stand-in")
    merge.add_argument("--adjudication", metavar="FILE", help="the adjudicating (passing) reviewer's answer file")
    merge.add_argument("--adjudication-run-dir", metavar="DIR", help="its run directory: out.log is --adjudication byte for byte")
    merge.add_argument("--rebuttal", metavar="FILE", help="the rejecting reviewer's rebuttal response (left out: none)")
    merge.add_argument("--rebuttal-run-dir", metavar="DIR", help="its run directory: out.log is --rebuttal byte for byte")
    merge.add_argument("--adjudication-prompt", metavar="FILE",
                       help="the prompt build_prompt.py --station adjudication wrote for that call (required with --adjudication)")
    merge.add_argument("--rebuttal-prompt", metavar="FILE",
                       help="the prompt build_prompt.py --station rebuttal wrote for that call (required with --rebuttal)")
    merge.add_argument("--numbered-diff", metavar="FILE",
                       help="the numbered diff the reviewers saw; required with --adjudication, to verify a rebuttal's citation")
    merge.add_argument("--repo", metavar="DIR", help="a checkout that holds --head; required with --adjudication")
    verdict = sub.add_parser("verdict", help="check the independent merge verdict (handover.md, closing step 5)")
    for flag, text in (("--answer", "$EV/merge-r<k>-<agent>[-retry].out, the untouched answer"),
                       ("--run-dir", "its run directory: out.log is --answer byte for byte, exit 0"),
                       ("--receipt", "the full-mode gate receipt of the PR head (or its trial merge)"),
                       ("--head", "the PR head sha: the receipt's head (or `trial merge of:`)"),
                       ("--diff", "the 64-hex diff fingerprint: the receipt's `diff:`"),
                       ("--numbered-diff", "the numbered diff sent as the DIFF block"),
                       ("--ci-file", "$EV/ci-checks.json, sent as the CI_CHECKS block")):
        verdict.add_argument(flag, required=True, help=text)
    verdict.add_argument("--repo", metavar="DIR", help="a checkout holding the receipt's base and head: --numbered-diff "
                         "must be their numbered diff")
    verdict.add_argument("--prompt", required=True, metavar="FILE",
                         help="the prompt file build_prompt.py wrote for the call: the run recorded its sha256, and it "
                              "holds the DIFF, RECEIPT and CI_CHECKS blocks of --numbered-diff, --receipt, --ci-file")
    verdict.add_argument("--first", metavar="FILE", help="the verdict output of the first answer; required for, and only "
                         "for, a `-retry` answer")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 2
    if not args.command:
        parser.print_usage(sys.stderr)
        return 2
    args.argv = list(argv)
    try:
        out, code = {"check": run_check, "merge": run_merge, "verdict": run_verdict,
                     "plan-lists": run_plan_lists, "prior-findings": run_prior_findings}[args.command](args)
    except BadInput as err:
        print(json.dumps({"verdict": None, "errors": [str(err)]}))
        print(f"error: {err}", file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as err:     # malformed input, never a crash
        print(json.dumps({"verdict": None, "errors": [f"{type(err).__name__}: {err}"]}))
        print(f"error: bad input ({type(err).__name__}: {err})", file=sys.stderr)
        return 2
    if isinstance(out, str):                    # plan-lists, prior-findings: the block text itself
        sys.stdout.write(out)
        return code
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
