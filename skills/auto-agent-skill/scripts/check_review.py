#!/usr/bin/env python3
"""Station 5: check one reviewer's answer, and merge two checked answers.

Usage:
  check_review.py check --answer FILE --diff NUMBERED_DIFF --receipt FILE --spec FILE --request FILE
                        --mechanical N [--plan FILE] [--signatures FILE]
                        [--prior N --prior-severity F<n>=P0|P1|P2 ...] [--proof-dir DIR] [--images-answer FILE]
                        [--ev DIR] [--repo DIR --base SHA] [--mobile] [--no-scores] [--final | --first FILE]
                        [--agent NAME] [--provider NAME] [--model NAME] [--stand-in]
  check_review.py merge --a A.json [--b B.json] --head SHA --diff FINGERPRINT [--tier-s | --one-independent REASON]
                        [--adjudication FILE --rebuttal FILE --numbered-diff FILE --repo DIR] [--locked-path PATH]...

`check` applies review.md section 8 to one answer file, fail closed, and prints
one JSON object. It decides nothing by taste: it only checks what the text
defines.
  - Which IDs must be answered: the fixed blocking items; one `AC-n` per
    `AC-n:` line of the SPEC file; `ORACLE-RED` when the receipt carries
    `behavioral_red_unproven`; `BEHAVIOUR-CHANGE` when the receipt's kind is
    refactor or config; `PLAN-OMISSION` and `DIFF-SCOPE` when --plan is given;
    `PROD-UNDECLARED` always; `PROD-<AREA>` for each area on the receipt's
    `risk areas:` line; every `UI-*` item when that line names UI; the four
    `STORE-*` items when the receipt's `store:` line is not `not applicable`
    (or with --mobile). The PROD and UI item lists are read from the tables of
    references/production.md and references/ui.md.
  - Citations: `path:line` or `path:start-end` must fall inside a hunk of the
    numbered diff. `base:path:line` (an unchanged line of a file the diff
    modifies) is accepted only beside a hunk citation. Items with their own
    evidence kind are checked by that kind: a `path:1` for an omission,
    `not located — <rule>`, a sentence quoted word for word from the request,
    `image:<file>`, `evidence:<file>:<line>`.
  - Scores: G1..G7 once each, 0..100; under 100 needs a reason; under 95 needs
    a `path:line` in a hunk; exactly 100 needs the `path:line` examined.
  - `caller_searches`: a passing answer must list one entry (signature,
    command, count) for every line of the --signatures file. A line that is
    the word `none` is the empty list.
  - With --prior N the `prior` list must answer F1..FN, and every one of
    them needs its original severity: --prior-severity F<n>=P0|P1|P2, once
    per finding. An `UPHELD` (or unanswered) finding blocks at that
    severity: a P0 counts as a P0, a P1 as a P1. An upheld P2 counts as a
    P1: review.md lets no `UPHELD` entry pass. The `P0` and `P1` counts of
    the output include them; each such finding carries `original_severity`.
  - --images-answer FILE is the answer file of this reviewer's image-only
    call (reviewers.md, "Proof images", route 2). It holds one JSON block
    with one `answers` entry, `UI-VISUAL`, and nothing else; that entry
    replaces the `UI-VISUAL` entry of --answer and is checked by the same
    rules. Nothing else in the review changes. It must come from the same
    reviewer and round: --answer is named
    `review-w<wave>-r<round>-<agent>[-retry].out`, the image-only answer
    `images-w<wave>-r<round>-<agent>[-retry].out`, and <agent> is --agent.
    An image-only answer that cannot be used is exit 2: run `check` without
    it, and the reviewer's own `UI-VISUAL` answer stands.

The output carries `answer_file` and `answer_sha256`, the sha256 of the
answer file's bytes as they are on disk (and `images_answer_file`,
`images_answer_sha256` with --images-answer); done_check.py compares them.

Verdicts: PASS, REJECT, INCONCLUSIVE (ask once more, sending `reask`),
NO_RESULT (an unsubstantiated pass: handle as a transport failure) and
TRANSPORT (no JSON block). --final says this answer is already the re-asked
one: a malformed answer with blocking content becomes REJECT, its findings
marked `not located`. --first FILE (the check output of the first answer)
implies --final and discards a second answer that dropped a blocking finding
of the first, or that no longer fails on score where the first did: the
first result is kept, as a REJECT.

`merge` applies the table of review.md section 10 to two check outputs and
prints the content of review-merged.json. With --adjudication and --rebuttal
(the two answer files of the adjudication) it computes which findings
survive: a finding is removed only by a REBUT with a verified citation
followed by a WITHDRAW. The citation is verified against --numbered-diff
(the numbered diff the reviewers saw) and --repo (a checkout that holds
--head); both are required with --adjudication. Every citation of the REBUT
must be a line inside a hunk of the diff, a real line of a file at --head,
or `image:<file>` naming an image the adjudicating reviewer itself viewed
(a `base:` citation counts only beside one of these); anything else, or no
citation, counts as CONCUR. A `UI-VISUAL` finding is rebutted only by a
reviewer whose own `ui_visual` is `viewed`, citing `image:<file>`. Only a
P1 and a score deduction can be rebutted at all.
--one-independent REASON (with --a only) is the review of reviewers.md,
"One independent reviewer": the other agent is excluded by policy and no
stand-in is allowed. A PASS becomes `PASS (one independent reviewer)`, which
never makes a report DONE and never approves a hard-tier lock.

Exit codes, check: 0 the answer is well formed (PASS or REJECT); 1 it is
malformed (the verdict says what to do); 2 bad input.
Exit codes, merge: 0 a result was computed; 2 bad input.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

FIXED = {"TEST-BRANCH": "P0", "HARDCODED": "P0", "SECRET": "P0", "ASSERT": "P0", "GATE-CI": "P0",
         "STUB": "P1", "SPEC-DRIFT": "P1"}
STORE = ["STORE-ACCOUNT-DELETE", "STORE-SIWA", "STORE-EXT-PAY", "STORE-PLACEHOLDER"]
PROD_BUILTIN = {"PROD-DATA": "P1", "PROD-API": "P1", "PROD-PERF": "P1", "PROD-RELY": "P1", "PROD-OBS": "P1",
                "PROD-SEC": "P0", "PROD-PRIV": "P1", "PROD-MONEY": "P0", "PROD-ROLLOUT": "P1", "PROD-DEP": "P1",
                "PROD-INFRA": "P1", "PROD-UNDECLARED": "P1"}
UI_BUILTIN = ["UI-STATES", "UI-A11Y", "UI-ERGO", "UI-TOKENS", "UI-LAYOUT", "UI-COPY", "UI-L10N", "UI-VISUAL", "UI-PROOF"]
STANDARDS = ["G1", "G2", "G3", "G4", "G5", "G6", "G7"]
OMISSION = {"PLAN-OMISSION", "STUB"}                       # plus every AC-n
NOT_REBUTTABLE = {"ORACLE-RED", "BEHAVIOUR-CHANGE", "SPEC-DRIFT", "PROD-UNDECLARED"}
DOC_EXT = (".md", ".markdown", ".rst", ".adoc")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif")
CITE = re.compile(r"^(base:)?(\S+?):(\d+)(?:-(\d+))?(?:\s.*)?$", re.S)
ORDER = {"P0": 0, "P1": 1, "P2": 2}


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
            rows = re.findall(r"^\| `(PROD-[A-Z]+)` \|.*\|\s*([^|]*?)\s*\|\s*$", handle.read(), re.M)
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
            record = {"old": set(), "new": set(), "modified": bool(old_path and new_path)}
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
    value = line[4:].split("\t")[0].strip().strip('"')
    if value == "/dev/null":
        return None
    return value[2:] if value[:2] in ("a/", "b/") else value


class Context:
    def __init__(self, args):
        self.files = parse_diff(read(args.diff, "numbered diff"))
        if not self.files:
            raise BadInput(f"{args.diff} holds no diff (is it the numbered diff of the branch?)")
        self.receipt = read(args.receipt, "receipt") if args.receipt else ""      # `merge` has neither
        self.plan = read(args.plan, "plan") if args.plan else ""
        self.request = normal(read(args.request, "request")) if args.request else ""
        self.ev = args.ev
        self.repo, self.base, self.rev = args.repo, args.base, "HEAD"
        self.images = []
        if args.proof_dir:
            if not os.path.isdir(args.proof_dir):
                raise BadInput(f"--proof-dir {args.proof_dir} is not a directory")
            self.images = sorted(n for n in os.listdir(args.proof_dir) if n.lower().endswith(IMAGE_EXT))

    def classify(self, token):
        """One citation token -> (kind, detail). Kinds: hunk, base, file1, image, evidence, notlocated, bad."""
        token = token.strip().strip("`").strip()
        low = token.lower()
        if low.startswith("not located"):
            return "notlocated", token[len("not located"):].strip(" :—-")
        if low.startswith("image:"):
            name = token[6:].strip().split(" ")[0].strip("—-,;")
            rest = token[6:].strip()[len(name):].strip(" —-:")
            return ("image", (os.path.basename(name), rest)) if os.path.basename(name) in self.images else ("bad", f"image {name} is not in the proof set")
        if low.startswith("evidence:"):
            match = re.match(r"^evidence:\s*([^\s:]+)(?::(\d+))?", token, re.I)
            if not match:
                return "bad", "evidence: needs a file name"
            name = os.path.basename(match.group(1))
            if name not in self.receipt:
                return "bad", f"evidence file {name} is not on the receipt"
            if self.ev and not os.path.isfile(os.path.join(self.ev, name)):
                return "bad", f"evidence file {name} is not in the evidence directory"
            if not match.group(2):
                return "bad", f"evidence:{name} needs a line number"
            return "evidence", name
        match = CITE.match(token)
        if not match:
            return "bad", "not a path:line citation"
        is_base, path, start, end = match.group(1), match.group(2)[2:] if match.group(2).startswith("./") else match.group(2), int(match.group(3)), int(match.group(4) or match.group(3))
        record = self.files.get(path)
        if is_base:
            if not record or not record["modified"]:
                return "bad", f"base:{path} is not a file this diff modifies"
            if self.repo and self.base:
                done = subprocess.run(["git", "-C", self.repo, "show", f"{self.base}:{path}"], capture_output=True)
                if done.returncode != 0 or start > done.stdout.count(b"\n") + 1:
                    return "bad", f"base:{path}:{start} does not exist on the base"
            return "base", f"{path}:{start}"
        if record and any(n in record["old"] or n in record["new"] for n in range(start, min(end, start + 5000) + 1)):
            return "hunk", f"{path}:{start}"
        if start == 1 and (record or (self.plan and path in self.plan) or self.in_repo(path)):
            return "file1", f"{path}:1"
        if self.plan and path in self.plan:
            return "planfile", f"{path}:{start}"
        return "bad", f"{path}:{start} is outside the diff"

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
        start, end = int(match.group(3)), int(match.group(4) or match.group(3))
        done = subprocess.run(["git", "-C", self.repo, "show", f"{self.rev}:{path}"], capture_output=True)
        lines = done.stdout.count(b"\n") + (1 if done.stdout and not done.stdout.endswith(b"\n") else 0)
        return done.returncode == 0 and 1 <= start <= end <= lines

    def tokens(self, evidence):
        return [t for t in re.split(r"[;\n]|,(?=\s*(?:base:|image:|evidence:|\S+:\d))", str(evidence or "")) if t.strip()]

    def cites(self, evidence):
        return [self.classify(t) for t in self.tokens(evidence)]

    def quoted(self, evidence):
        sentence = normal(str(evidence or "")).strip("\"'“”‘’ ")
        return len(sentence) >= 12 and sentence in self.request


def normal(text):
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------- the answer

def json_blocks(text):
    """Every top-level JSON object in the text that looks like a review answer."""
    blocks, depth, start, in_string, escape = [], 0, None, False, False
    for i, ch in enumerate(text):
        if in_string:
            escape = (ch == "\\") and not escape
            if ch == '"' and not escape:
                in_string = False
            continue
        if ch == '"' and depth:
            in_string, escape = True, False
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                try:
                    value = json.loads(text[start:i + 1])
                except ValueError:
                    continue
                if isinstance(value, dict) and {"answers", "scores", "issues", "prior"} & set(value):
                    blocks.append(value)
    return blocks


def expected_ids(args, ctx, prod, ui):
    ids = dict(FIXED)
    acs = sorted({int(n) for n in re.findall(r"^\s*AC-(\d+)\s*:", read(args.spec, "spec"), re.M)})
    if not acs:
        raise BadInput(f"{args.spec} has no `AC-n:` line")
    ids.update({f"AC-{n}": "P1" for n in acs})
    receipt = ctx.receipt
    if "behavioral_red_unproven" in receipt:
        ids["ORACLE-RED"] = "P1"
    kind = re.search(r"\bkind:\s*([a-z]+)", receipt)
    if kind and kind.group(1) in ("refactor", "config"):
        ids["BEHAVIOUR-CHANGE"] = "P1"
    if args.plan:
        ids.update({"PLAN-OMISSION": "P1", "DIFF-SCOPE": "P1"})
    ids["PROD-UNDECLARED"] = "P1"
    areas_line = next((l for l in receipt.splitlines() if l.strip().startswith("risk areas:")), None)
    if areas_line is None:
        raise BadInput("the receipt has no `risk areas:` line")
    areas = set(re.findall(r"\b[A-Z]{2,}\b", areas_line))
    for name, severity in prod.items():
        if name != "PROD-UNDECLARED" and name[5:] in areas:
            ids[name] = severity
    if "UI" in areas:
        ids.update({name: "P1" for name in ui})
    store_line = next((l for l in receipt.splitlines() if l.strip().startswith("store:")), "")
    if args.mobile or (store_line and "not applicable" not in store_line):
        ids.update({name: "P1" for name in STORE})
    return ids


def check_answer(args, ctx, block, ids, problems, visual=None, raised=None):
    """Fill `problems` (the reasons the answer is inconclusive) and return the parsed facts.

    `visual` is the `UI-VISUAL` entry of the image-only answer, when there is one: it replaces this answer's own.
    `raised` maps F<n> to the severity that prior finding was raised at."""
    facts = {"yes": [], "findings": [], "upheld": [], "ui_visual": "n/a", "scores": {}, "images": []}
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
        if name == "UI-VISUAL":
            named = [detail for kind, detail in cites if kind == "image"]
            facts["images"] = [image for image, _ in named]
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
                if missing or any(len(text) < 8 for _, text in named):
                    problems.append("UI-VISUAL: a `no` must name every proof image with what is visible in it; missing: "
                                    + (", ".join(missing) or "a description"))
                    facts["ui_visual"] = "partial"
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
            severity = ids[name]
            if name == "PLAN-OMISSION" and ok and all(d.split(":")[0].lower().endswith(DOC_EXT) for k, d in cites if k in ("hunk", "file1")):
                severity = "P2"
            facts["yes"].append(finding(name, severity, where if ok else "not located", ok))
        elif name == "SPEC-DRIFT":
            if not ctx.quoted(evidence):
                problems.append("SPEC-DRIFT: a `no` must quote one sentence of the request word for word")
        elif name.startswith("AC-"):
            if not ("hunk" in kinds or "planfile" in kinds or ("file1" in kinds and ctx.plan)):
                problems.append(f"{name}: a `no` must cite the diff line that implements it or the plan's test for it ({bad_reasons(cites)})")
        elif name.startswith("PROD-"):
            if not ("hunk" in kinds or "evidence" in kinds):
                problems.append(f"{name}: a `no` must cite a diff line or `evidence:<file>:<line>` of the area evidence ({bad_reasons(cites)})")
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
    for entry in issues:
        if not isinstance(entry, dict):
            problems.append("an `issues` entry is not an object")
            continue
        name, severity = str(entry.get("id", "")).strip() or "R?", str(entry.get("severity", "")).strip().upper()
        category, location = str(entry.get("category", "")).strip(), str(entry.get("location", "")).strip()
        if severity not in ORDER:
            problems.append(f"{name}: severity must be P0, P1 or P2")
            severity = "P1"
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
                                  "description": str(entry.get("description", ""))[:600]})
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
    if not args.no_scores:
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
            if name not in STANDARDS:
                problems.append(f"{name}: unknown standard")
        for name in STANDARDS:
            entry = got.get(name)
            score = entry.get("score") if entry else None
            if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 100:
                problems.append(f"{name}: no score between 0 and 100")
                continue
            score = int(score)
            facts["scores"][name] = score
            reason = str(entry.get("deduction_reason", "")).strip()
            cited = [d for k, d in ctx.cites(entry.get("evidence", "")) if k == "hunk"]
            cited += [d for token in re.findall(r"\S+:\d+(?:-\d+)?", reason) for k, d in [ctx.classify(token)] if k == "hunk"]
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
    """{F<n>: severity} for F1..FN from --prior-severity; every prior finding needs exactly one."""
    if args.prior < 0:
        raise BadInput("--prior takes the number of PRIOR_FINDINGS entries sent")
    found = {}
    for item in args.prior_severity:
        match = re.fullmatch(r"F0*(\d+)=(P[012])", item.strip(), re.I)
        if not match:
            raise BadInput(f"--prior-severity {item}: write F<n>=P0, F<n>=P1 or F<n>=P2")
        name, severity = f"F{match.group(1)}", match.group(2).upper()
        if found.get(name, severity) != severity:
            raise BadInput(f"--prior-severity gives {name} two severities")
        found[name] = severity
    wanted = [f"F{n}" for n in range(1, args.prior + 1)]
    missing = [name for name in wanted if name not in found]
    if missing:
        raise BadInput(f"--prior {args.prior} needs the original severity of every prior finding: "
                       f"add --prior-severity <F>=P0|P1|P2 for {', '.join(missing)}")
    extra = [name for name in found if name not in wanted]
    if extra:
        raise BadInput(f"--prior-severity names {', '.join(extra)}, outside F1..F{args.prior} of --prior {args.prior}")
    return found


ANSWER_NAME = re.compile(r"^(review|images)-w(\d+)-r(\d+)-(.+?)(?:-retry)?\.out$", re.I)


def images_entry(args, ids):
    """The `UI-VISUAL` entry of the image-only answer, its file name and the sha256 of its bytes. Fail closed: exit 2."""
    name = os.path.basename(args.images_answer)
    hint = "run `check` without --images-answer and the reviewer's own UI-VISUAL answer stands"
    if "UI-VISUAL" not in ids:
        raise BadInput("--images-answer is for a task with the UI area: the receipt's `risk areas:` line does not name UI")
    review, images = ANSWER_NAME.match(os.path.basename(args.answer)), ANSWER_NAME.match(name)
    if not args.agent or not review or review.group(1).lower() != "review" or not images or images.group(1).lower() != "images":
        raise BadInput("--images-answer needs --agent, an --answer named review-w<wave>-r<round>-<agent>[-retry].out and an "
                       "image-only answer named images-w<wave>-r<round>-<agent>[-retry].out")
    if (images.group(4).lower() != args.agent.lower() or review.group(4).lower() != args.agent.lower()
            or (int(images.group(2)), int(images.group(3))) != (int(review.group(2)), int(review.group(3)))):
        raise BadInput(f"{name} is not the image-only answer of {args.agent} for the wave and round of "
                       f"{os.path.basename(args.answer)}: an image-only answer replaces only its own reviewer's UI-VISUAL entry")
    data = read_bytes(args.images_answer, "image-only answer")
    blocks = json_blocks(data.decode("utf-8", "replace"))
    if len(blocks) != 1:
        raise BadInput(f"{name} holds {len(blocks) or 'no'} JSON block{'s' if len(blocks) > 1 else ''}, not one: {hint}")
    block = blocks[0]
    answers = block.get("answers")
    only = (isinstance(answers, list) and len(answers) == 1 and isinstance(answers[0], dict)
            and str(answers[0].get("id", "")).strip() == "UI-VISUAL")
    if not only or any(block.get(key) for key in ("scores", "issues", "prior", "caller_searches")):
        raise BadInput(f"{name} must hold exactly one `answers` entry, UI-VISUAL, and nothing else: {hint}")
    return answers[0], name, hashlib.sha256(data).hexdigest()


def bad_reasons(cites):
    reasons = [detail for kind, detail in cites if kind == "bad"]
    if not reasons and any(kind == "base" for kind, _ in cites):
        reasons = ["a base: citation counts only beside a citation inside a hunk"]
    return "; ".join(reasons) if reasons else "no citation given"


def check_signatures(args, block, problems):
    wanted = [line.strip() for line in read(args.signatures, "signatures file").splitlines()
              if line.strip() and line.strip().lower() != "none"] if args.signatures else []      # `none` is the empty list
    searches = block.get("caller_searches")
    if not isinstance(searches, list):
        problems.append("`caller_searches` is missing: list one search (signature, command, count) per changed public signature, or an empty list when none changed")
        return
    done = []
    for entry in searches:
        if isinstance(entry, dict) and str(entry.get("command", "")).strip() and isinstance(entry.get("count"), int) and not isinstance(entry.get("count"), bool):
            done.append(str(entry.get("signature", "")))
        else:
            problems.append("a `caller_searches` entry needs signature, command and an integer count")
    for name in wanted:
        if not any(name in have or (have and have in name) for have in done):
            problems.append(f"caller_searches: no search for {name}")


def run_check(args):
    prod, ui, source = reference_items()
    ctx = Context(args)
    ids = expected_ids(args, ctx, prod, ui)
    raised = prior_severities(args)
    visual, images_file, images_sha = images_entry(args, ids) if args.images_answer else (None, None, None)
    data = read_bytes(args.answer, "answer")
    raw = data.decode("utf-8", "replace")
    out = {"verdict": "TRANSPORT", "reject_kind": None, "class": "transport", "agent": args.agent, "provider": args.provider,
           "model": args.model, "stand_in": bool(args.stand_in), "answer_file": os.path.basename(args.answer),
           "answer_sha256": hashlib.sha256(data).hexdigest(), "images_answer_file": images_file,
           "images_answer_sha256": images_sha, "ids_asked": sorted(ids),
           "ids_source": source, "P0": 0, "P1": 0, "P2": 0, "blocking_yes": [], "upheld": [], "scores": {},
           "llm_avg": None, "mechanical": args.mechanical, "effective": None, "score_pass": None, "ui_visual": "n/a",
           "images_cited": [], "findings_verified": [], "inconclusive": [], "reask": "", "errors": []}
    blocks = json_blocks(raw)
    if not blocks:
        out["inconclusive"] = ["no JSON block in the answer"]
        return out, 1
    problems = []
    if len(blocks) > 1:
        problems.append("more than one JSON block")
    facts = check_answer(args, ctx, blocks[0], ids, problems, visual, raised)
    if visual is not None and any(text.startswith("UI-VISUAL:") for text in problems):
        problems.append(f"the UI-VISUAL entry checked is the one of the image-only answer {images_file}")

    merged = {}
    for item in facts["yes"] + [f for f in facts["findings"] if f["severity"] != "score"]:
        key = (item.get("category") or item["id"], item["location"])
        keep = merged.get(key)
        if keep is None or ORDER.get(item["severity"], 9) < ORDER.get(keep["severity"], 9):
            merged[key] = {**(keep or {}), **item} if keep else item
    findings = list(merged.values())
    for level in ORDER:                       # an UPHELD prior finding counts at the severity it blocks at
        out[level] = sum(1 for f in findings + facts["upheld"] if f["severity"] == level)
    out["blocking_yes"] = [f["id"] for f in facts["yes"]]
    out["upheld"] = [f["id"] for f in facts["upheld"]]
    out["ui_visual"], out["images_cited"] = facts["ui_visual"], facts["images"]

    score_fail = False
    if not args.no_scores and len(facts["scores"]) == 7:
        out["scores"] = facts["scores"]
        out["llm_avg"] = sum(facts["scores"].values()) // 7
        out["effective"] = min(args.mechanical, out["llm_avg"])
        out["score_pass"] = out["effective"] >= 95 and min(facts["scores"].values()) >= 90
        score_fail = not out["score_pass"]
    low_avg = out["llm_avg"] is not None and out["llm_avg"] < 95
    score_findings = [f for f in facts["findings"] if f["severity"] == "score" and (f["score"] < 90 or low_avg)]
    out["findings_verified"] = findings + facts["upheld"] + (score_findings if score_fail else [])

    substantive = bool(out["blocking_yes"] or out["P0"] or out["P1"] or out["upheld"] or score_fail)
    if not substantive:
        check_signatures(args, blocks[0], problems)
    first = None
    if args.first:
        first = json.loads(read(args.first, "first check output"))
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
            return first, 1
    final = bool(args.final or args.first)
    out["inconclusive"] = problems
    kind = "P0" if out["P0"] else "P1" if (out["P1"] or out["blocking_yes"] or out["upheld"]) else "SCORE" if score_fail else None
    if not problems:
        out["verdict"], out["class"], out["reject_kind"] = ("REJECT" if substantive else "PASS"), "well_formed", kind
        return out, 0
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
        if kind not in ("hunk", "image") and not ctx.repo_line(token):
            return False
        good += 1
    return good > 0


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
        path = str(item.get("location", "")).split(":")[0]
        # Only a P1 or a score deduction can be rebutted: a P0 never is, and neither is a severity this script does not know.
        fixed = (item["severity"] not in ("P1", "score") or category in NOT_REBUTTABLE or name in NOT_REBUTTABLE
                 or category.startswith("SCOPE-HARD") or name.startswith("SCOPE-HARD") or path in locked)
        rebut = decisions.get(name, {})
        evidence = str(rebut.get("evidence", ""))
        if "UI-VISUAL" in (name, category) and not (viewed and evidence.strip().lower().startswith("image:")):
            fixed = True                  # the adjudicator did not view the image
        removed = (not fixed and str(rebut.get("decision", "")).upper() == "REBUT" and rebuttal_cited(ctx, evidence)
                   and str(answers.get(name, {}).get("decision", "")).upper() == "WITHDRAW")
        if not removed:
            left.append(item)
    return left


def run_merge(args):
    a = json.loads(read(args.a, "check output"))
    b = json.loads(read(args.b, "check output")) if args.b else None
    seats = [a] + ([b] if b else [])
    for seat in seats:
        if "verdict" not in seat or "findings_verified" not in seat:
            raise BadInput("--a and --b take the JSON printed by `check_review.py check`")
    ctx = None
    if args.adjudication or args.rebuttal:
        if not (args.adjudication and args.rebuttal):
            raise BadInput("--adjudication and --rebuttal go together (a missing rebuttal answer: pass an empty JSON object file)")
        if not (args.numbered_diff and args.repo):
            raise BadInput("--adjudication needs --numbered-diff FILE (the numbered diff the reviewers saw) and --repo DIR "
                           "(a checkout that holds --head): a rebuttal's citation is verified against them")
        if subprocess.run(["git", "-C", args.repo, "cat-file", "-e", f"{args.head}^{{commit}}"], capture_output=True).returncode != 0:
            raise BadInput(f"--repo {args.repo} is not a git checkout that holds the commit --head {args.head}")
        ctx = Context(argparse.Namespace(diff=args.numbered_diff, receipt=None, plan=None, request=None, ev=None,
                                         repo=args.repo, base=None, proof_dir=None))
        ctx.rev = args.head
    stand_in = any(seat.get("stand_in") for seat in seats)
    result, note, rework, score_of = None, "", [], None
    by = {seat.get("agent") or f"seat {i + 1}": seat for i, seat in enumerate(seats)}

    def rejected(seat):
        return seat["verdict"] == "REJECT"

    def no_answer(seat):
        return seat["verdict"] in ("TRANSPORT", "NO_RESULT")

    if args.tier_s:
        if b is not None:
            raise BadInput("--tier-s takes one reviewer (--a only)")
        result = "PASS (tier S, one reviewer)" if a["verdict"] == "PASS" else "No result yet" if a["verdict"] != "REJECT" else "REWORK"
        note = "" if result != "No result yet" else f"{a['verdict']}: handle by reviewers.md"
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
            result, note = "No result yet", f"{a['verdict']}: handle by reviewers.md"
    elif b is None:
        raise BadInput("a full review needs two seats: pass --b (or --tier-s for a docs-only task, "
                       "or --one-independent REASON when policy leaves one reviewer)")
    elif any(seat["verdict"] == "INCONCLUSIVE" for seat in seats):
        result, note = "No result yet", "ask the inconclusive reviewer once more (its `reask` text), then check with --first"
    elif any(rejected(seat) and seat.get("class") == "malformed_substantive" for seat in seats):
        result, note = "REWORK", "a malformed but substantive rejection"
    elif any(no_answer(seat) for seat in seats):
        other = [seat for seat in seats if not no_answer(seat)]
        if other and rejected(other[0]) and (other[0]["P0"] or other[0]["P1"] or other[0]["blocking_yes"] or other[0]["upheld"]):
            result, note = "REWORK", "one reviewer gave no result, the other has a P0/P1"
        else:
            result, note = "No result yet", "a reviewer gave no result: handle it by reviewers.md"
    elif not a.get("provider") or not b.get("provider") or a["provider"].lower() == b["provider"].lower():
        result, note = "No result yet", "the two seats are not from two different providers"
    elif all(seat["verdict"] == "PASS" for seat in seats):
        result = "Consensus PASS"
        score_of = min(seats, key=lambda seat: seat["llm_avg"] if seat["llm_avg"] is not None else 0)
    elif stand_in:
        result, note = "REWORK", "a stand-in is seated: no adjudication"
    elif all(rejected(seat) for seat in seats) or any(seat["P0"] for seat in seats):
        result, note = "REWORK", "a P0, or both reviewers reject"
    else:
        rejecting = a if rejected(a) else b
        passing = b if rejecting is a else a
        if rejecting["reject_kind"] == "P1":
            result = "Adjudication"
        elif (rejecting["reject_kind"] == "SCORE" and rejecting["mechanical"] >= 95 and rejecting["scores"]
              and min(rejecting["scores"].values()) >= 70 and any(f["verified"] and f["location"] != "not located"
                                                                 for f in rejecting["findings_verified"])):
            result = "Score adjudication"
        else:
            result, note = "REWORK", "a score failure that cannot be adjudicated (mechanical under 95, a standard under 70, or no cited deduction)"
        if result != "REWORK" and ctx is not None:
            adjudication = (json_any(read(args.adjudication, "adjudication answer")) or {})
            rebuttal = (json_any(read(args.rebuttal, "rebuttal answer")) or {})
            rework = survivors(rejecting, passing, adjudication, rebuttal, set(args.locked_path), ctx)
            if rework:
                result, note = "REWORK", "findings survived adjudication"
            else:
                result, score_of = "PASS after adjudication", passing
                note = f"adjudicated: the other side scored {rejecting.get('llm_avg')}"
        elif result != "REWORK":
            note = (f"call {passing.get('agent') or 'the passing reviewer'} for step 1, then run merge again with "
                    "--adjudication, --rebuttal, --numbered-diff and --repo")
    if result == "REWORK" and not rework:
        seen = {}
        for seat in seats:
            for item in seat["findings_verified"]:
                key = (item.get("category") or item["id"], item["location"])
                if key not in seen or ORDER.get(item["severity"], 9) < ORDER.get(seen[key]["severity"], 9):
                    seen[key] = item
        rework = list(seen.values())
    viewers = [name for name, seat in by.items() if seat.get("ui_visual") == "viewed" and not seat.get("stand_in")]
    ui = "not applicable" if all(seat.get("ui_visual") == "n/a" for seat in seats) else (", ".join(viewers) or "none")
    merged = {
        "result": result, "note": note, "head": args.head, "diff": args.diff,
        "mechanical": a.get("mechanical"),
        "effective": score_of.get("effective") if score_of else None,
        "scores": score_of.get("scores") if score_of else None,
        "reviewers": [{"agent": seat.get("agent"), "provider": seat.get("provider"), "model": seat.get("model"),
                       "verdict": seat["verdict"], "class": seat.get("class"), "P0": seat["P0"], "P1": seat["P1"],
                       "P2": seat["P2"], "scores": seat.get("scores"), "llm_avg": seat.get("llm_avg"),
                       "answer_file": seat.get("answer_file"), "answer_sha256": seat.get("answer_sha256"),
                       "images_answer_file": seat.get("images_answer_file"),
                       "images_answer_sha256": seat.get("images_answer_sha256"),
                       "check_file": os.path.basename(path)} for seat, path in zip(seats, [args.a, args.b])],
        "adjudication_files": [os.path.basename(p) for p in (args.adjudication, args.rebuttal) if p],
        "rework_findings": rework if result == "REWORK" else [],
        "ui_images_viewed_by": ui, "stand_in": stand_in,
        "one_independent": args.one_independent.strip() if args.one_independent else None,
    }
    return merged, 0


def json_any(text):
    depth, start = 0, None
    for i, ch in enumerate(text):
        if ch == "{":
            start = i if depth == 0 else start
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                try:
                    value = json.loads(text[start:i + 1])
                except ValueError:
                    continue
                if isinstance(value, dict) and ({"adjudication", "rebuttal_response"} & set(value)):
                    return value
    return None


def main(argv):
    parser = argparse.ArgumentParser(prog="check_review.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command")
    check = sub.add_parser("check", help="check one reviewer's answer file")
    for flag, text in (("--answer", "the reviewer's untouched answer file"), ("--diff", "the numbered diff sent as the DIFF block"),
                       ("--receipt", "the gate receipt"), ("--spec", "the SPEC block file (one `AC-n:` line per AC)"),
                       ("--request", "the REQUEST block file (request, steer and unblocked lines)")):
        check.add_argument(flag, required=True, metavar="FILE", help=text)
    check.add_argument("--mechanical", required=True, type=int, metavar="N", help="the `mechanical` value mech_score.py printed")
    check.add_argument("--plan", metavar="FILE", help="the converged plan contract")
    check.add_argument("--signatures", metavar="FILE", help="the plan's changed public signatures, one per line")
    check.add_argument("--prior", type=int, default=0, metavar="N", help="number of PRIOR_FINDINGS entries sent (F1..FN)")
    check.add_argument("--prior-severity", action="append", default=[], metavar="F<n>=P0|P1|P2",
                       help="the severity prior finding F<n> was raised at; required once for each of F1..FN")
    check.add_argument("--proof-dir", metavar="DIR", help="this commit's proof images (required for the UI area)")
    check.add_argument("--images-answer", metavar="FILE",
                       help="the answer file of this reviewer's image-only call: it replaces only the UI-VISUAL entry")
    check.add_argument("--ev", metavar="DIR", help="the evidence directory, to check `evidence:<file>` citations")
    check.add_argument("--repo", metavar="DIR", help="a checkout, to verify `base:` citations and `path:1` omissions")
    check.add_argument("--base", metavar="SHA")
    check.add_argument("--mobile", action="store_true", help="ask the four STORE items")
    check.add_argument("--no-scores", action="store_true", help="tier S, docs only: the scoring part is skipped")
    check.add_argument("--final", action="store_true", help="this is the re-asked answer: no further re-ask")
    check.add_argument("--first", metavar="FILE", help="check output of the first answer (implies --final)")
    check.add_argument("--agent"), check.add_argument("--provider"), check.add_argument("--model")
    check.add_argument("--stand-in", action="store_true")
    merge = sub.add_parser("merge", help="merge two check outputs by the table of review.md section 10")
    merge.add_argument("--a", required=True, metavar="FILE")
    merge.add_argument("--b", metavar="FILE")
    merge.add_argument("--head", required=True, metavar="SHA")
    merge.add_argument("--diff", required=True, metavar="FINGERPRINT")
    merge.add_argument("--tier-s", action="store_true")
    merge.add_argument("--one-independent", metavar="REASON",
                       help="one reviewer only: the other agent is excluded by policy and no stand-in is allowed")
    merge.add_argument("--adjudication", metavar="FILE")
    merge.add_argument("--rebuttal", metavar="FILE")
    merge.add_argument("--numbered-diff", metavar="FILE",
                       help="the numbered diff the reviewers saw; required with --adjudication, to verify a rebuttal's citation")
    merge.add_argument("--repo", metavar="DIR", help="a checkout that holds --head; required with --adjudication")
    merge.add_argument("--locked-path", action="append", default=[], metavar="PATH",
                       help="a hard-tier or human-only locked file: a finding inside it cannot be rebutted")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 2
    if not args.command:
        parser.print_usage(sys.stderr)
        return 2
    try:
        out, code = run_check(args) if args.command == "check" else run_merge(args)
    except BadInput as err:
        print(json.dumps({"verdict": None, "errors": [str(err)]}))
        print(f"error: {err}", file=sys.stderr)
        return 2
    except ValueError as err:
        print(f"error: not JSON: {err}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
