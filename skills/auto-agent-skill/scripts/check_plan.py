#!/usr/bin/env python3
"""Station 1: check the plan contract, each challenger's answer and the round; write ORACLE.json.

Usage:
  check_plan.py selfcheck <plan> --journal <journal> [--repo <dir>] [--base <rev>]
  check_plan.py check <plan> --answer <file> --journal <journal> [--previous <plan-round json>]
                      [--repo <dir>] [--base <rev>] [--no-search-tool --callers <file>] [--stand-in]
  check_plan.py merge --selfcheck <file> --a <check out> [--b <check out> | --single <reason>]
                      [--previous <plan-round json>]
  check_plan.py oracle-spec <plan> --journal <journal> [--ev <dir>] [--timeout <s>] [--setup <cmd>]

The plan file (`<slug>.plan.draft.md` while it is challenged, `<slug>.plan.md`
once approved) holds its fields in exactly one fenced ```json block; prose may
surround it. The journal is `<slug>.md`; from its path the script takes the
repository root (`<root>/.aas/tasks/<slug>.md`) and the evidence directory
(`<slug>.evidence/`). It reads these journal lines: `request:`, `steer:`,
the newest `spec:`, `derived:`, `state:`, `narrowed:`, `plan_round:`,
`plan_approved:`, `guard_pinned:`, `red_signal_amended:`. The `spec:` line
carries `kind=… priority=P<n> scope=<path>,<path> base=<branch>` before its
first AC, `request_ref=<file> sha256=<hash>` anywhere on the line, then
`AC-<n>: <text> | trace: "<verbatim sentence>"` per AC, then
`not covered: "<sentence>" — <why>` for each sentence of the request no AC
traces, and `non-goals: …`. One `derived:` line per spec field (scope,
priority, kind, base) reads `derived: <field> = <value> — from "<source sentence>"` or
`derived: <field> = <value> — default`.

selfcheck  plan.md section 4: every deterministic item, by name. It also
           computes the tier by the rules of section 3 (the plan's `tier` may
           be stricter, never lighter), whether the task is a small task, the
           round-1 read budget and the contract hash (sha256 of the JSON block
           without `dispositions` and `open_questions`). Prints one JSON object
           (save it as $EV/plan-selfcheck-w<wave>-r<round>.json).
           --repo defaults to the root above the journal; --base defaults to
           origin/<spec base>, else <spec base>.
check      one challenger answer (plan.md section 5), fail closed. The answer
           file is named plan-w<wave>-r<round>-<agent>[-retry].out; a `-retry`
           answer is the re-asked one (final). Verdicts: CONVERGED, REVISE,
           NEEDS_DECISION (the effective verdict: a CONVERGED with a failed
           item, a P0/P1 issue or an upheld P0/P1 counts as REVISE), MALFORMED
           (a required ID, field, vote or proof of search missing, or no JSON
           block in a non-empty answer: ask once more; a final MALFORMED seat
           never converges) and TRANSPORT (empty answer). From round 2,
           --previous (the plan-round JSON of the round before) names the
           issues still open. --no-search-tool with --callers <callers.txt>:
           the PLAN-COMPLETENESS pass must cite each command and count of that
           file; the seat's caller search is then `author_file`, not its own.
           Prints one JSON object (save it as
           $EV/plan-check-w<wave>-r<round>-<agent>[-retry].json).
merge      plan.md sections 6 and 7 on one or two check outputs and the
           selfcheck of the same plan: drops, merges and promotes issues,
           closes earlier ones, applies the five convergence conditions,
           detects the deadlock type, computes the next round's read budget,
           and prints the JSON object to save as $EV/plan-round-w<k>-r<n>.json,
           whose `plan_round_line` is the journal line to write verbatim.
           --single <reason> when only one challenger sat (`small task` is
           accepted only when the selfcheck says small_task).
oracle-spec
           prints ORACLE.json for gate step 8 from the approved plan: one entry
           per red->green test (name, test_path, cmd, red_signal; the
           red_signal replaced only by one `red_signal_amended:` line written
           after the approval whose old value is the plan's), unchanged_guards
           with `pinned_at` from the newest `guard_pinned:` line of each guard
           test, production_paths, and --timeout / --setup when given. Refuses
           when the plan's sha256 is not the one on the newest `plan_approved:`
           line, when a `spec:` or `narrowed:` line or a re-plan `state: … →
           ready` line follows it (a `blocked → ready` resume whose reason
           names no spec change, re-plan, SPEC-DRIFT, narrowing or steer keeps
           the approval), when no plan-round JSON with result
           CONVERGED (tier XS or S: a PASS selfcheck) holds the plan's
           contract hash with its plan_round line in the journal, on a second
           amendment for one test, or a guard test with no pin.
           Nothing is printed on stdout when it refuses.

Exit codes:
  selfcheck    0 PASS, 1 FAIL (failed_checks lists the items), 2 bad input
  check        0 well formed, 1 MALFORMED or TRANSPORT, 2 bad input
  merge        0 a result was computed, 2 bad input
  oracle-spec  0 ORACLE.json printed, 2 refused or bad input
"""
import argparse
import fnmatch
import glob
import hashlib
import json
import math
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:  # one definition of each list: the locked files, the oracle's signals, the gate's path triggers
    import gate_receipt as GR
    import locked_files as LF
    import oracle as ORACLE
    _LOCK_LISTS = {name: getattr(LF, name) for name in ("SENSITIVE", "SCANNER", "HUMAN", "RUNNER", "MANIFEST", "AGENT")}
    _MATCHES, _IS_TEST = LF.matches, LF.is_test
    GENERIC_SIGNALS, COMPILE_RED = ORACLE.GENERIC_SIGNALS, ORACLE.COMPILE_RED
    AREA_WORDS, AREA_SUBSTR, AREA_GLOBS, UI_DIRS = GR.AREA_WORDS, GR.AREA_SUBSTR, GR.AREA_GLOBS, GR.UI_DIRS
    LOCKFILES, ALWAYS_PROMOTED = {n.lower() for n in GR.LOCKFILES}, set(GR.PROMOTE_L)
except (ImportError, AttributeError) as _err:  # fail closed: the lists are the definition
    sys.stderr.write(f"check_plan.py: cannot load the locked-file, oracle or gate definitions: {_err}\n")
    sys.exit(2)

FIELDS = ["summary", "kind", "tier", "tier_reasons", "files_to_change", "invariants_and_edge_cases", "risk_areas",
          "red_green_tests", "unchanged_guards", "production_paths", "changed_signatures", "alternatives_rejected",
          "dispositions", "open_questions"]
NOT_CONTRACT = ("dispositions", "open_questions")
KINDS = ("behaviour", "refactor", "config", "docs")
TIERS = ("XS", "S", "M", "L")
AREAS = ("DATA", "API", "PERF", "RELY", "OBS", "SEC", "PRIV", "MONEY", "ROLLOUT", "DEP", "INFRA", "UI")
MAY_PROMOTE = {"DATA", "API", "ROLLOUT"}   # promoted only as the plan declares: real data, breaking, no flag-off
EDGES = ("empty", "bounds", "long-input", "symlink", "concurrency", "mid-failure")
CHECK_IDS = ["PLAN-SPEC", "PLAN-SCOPE", "PLAN-SEC", "PLAN-TEST", "PLAN-ROLLBACK", "PLAN-FEASIBILITY",
             "PLAN-COMPLETENESS", "PLAN-PROD"]
SPEC_FIELDS = ("priority", "kind", "scope", "base")
DOC_EXT = (".md", ".markdown", ".rst", ".adoc")
NOT_SAFE_DIRS = {"res", "assets", "resources", "raw", "testdata", "fixtures", "golden", "snapshots", "schemas", "test",
                 "tests", "__tests__", "spec", "specs", "templates"}
RISK_WORDS = {"sandbox", "hook", "hooks", "auth", "security", "migration", "migrations", "schema", "lock"}
GUARD_CONDITION = "no behaviour change"
VAGUE_CONDITIONS = {"fails", "fail", "passes", "pass", "red", "green", "works", "it works", "it fails", "broken",
                    "fixed", "ok", "error", "test fails", "test passes"}
SEARCH_WORDS = re.compile(r"(?i)\b(git grep|grep|rg|ripgrep|ag|ack|searched|search|find)\b")
AFFECTS = re.compile(r"\bAC-\d+\b|(?i:\boracle\b|\bred_signal\b)")
ANSWER_NAME = re.compile(r"^plan-w(\d+)-r(\d+)-([A-Za-z0-9_.]+?)(-retry)?\.out$")
QUESTION = re.compile(r"^\s*(Q\d+):\s*(.+?)\s*((?:\|\s*\(\d+\)\s*[^|]+)+)$", re.S)
ORDER = {"P0": 0, "P1": 1, "P2": 2}


class BadInput(Exception):
    pass


# ---------------------------------------------------------------- reading

def read_bytes(path, what):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError as err:
        raise BadInput(f"cannot read {what} {path}: {err.strerror}")


def read_text(path, what):
    return read_bytes(path, what).decode("utf-8", "replace")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def norm(text):
    return " ".join(str(text).split())


def load_plan(path):
    raw = read_bytes(path, "the plan")
    text = raw.decode("utf-8", "replace")
    blocks = re.findall(r"^```json[ \t]*\r?\n(.*?)^```[ \t]*$", text, re.M | re.S)
    if len(blocks) != 1:
        raise BadInput(f"the plan {path} must hold exactly one fenced ```json block (found {len(blocks)})")
    try:
        plan = json.loads(blocks[0])
    except ValueError as err:
        raise BadInput(f"the plan's json block does not parse: {err}")
    if not isinstance(plan, dict):
        raise BadInput("the plan's json block must be one JSON object")
    return plan, raw


def contract_hash(plan):
    core = {k: v for k, v in plan.items() if k not in NOT_CONTRACT}
    return sha256(json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def load_json(path, what):
    try:
        obj = json.loads(read_text(path, what))
    except ValueError as err:
        raise BadInput(f"{what} {path} is not JSON: {err}")
    if not isinstance(obj, dict):
        raise BadInput(f"{what} {path} must be a JSON object")
    return obj


JOURNAL_PREFIXES = ("request", "spec", "plan_approved", "plan_round", "guard_pinned", "red_signal_amended", "derived",
                    "state", "steer", "narrowed")
STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\S*\s+")
ENTRY = re.compile(r"^(?:\d{4}-\d{2}-\d{2}T\S*\s+)?(" + "|".join(JOURNAL_PREFIXES) + r"):\s?(.*)$")


def load_journal(path):
    """Return the entries of the prefixes this script reads, in order: [(index, prefix, text)].

    A line that starts with neither a time stamp nor a known prefix continues the entry above it.
    """
    entries, current = [], None
    for number, line in enumerate(read_text(path, "the journal").splitlines()):
        found = ENTRY.match(line)
        if found:
            current = [number, found.group(1), found.group(2)]
            entries.append(current)
        elif STAMP.match(line):
            current = None
        elif current is not None:
            current[2] += "\n" + line
    return [tuple(e) for e in entries]


def paths_from_journal(journal, repo=None, ev=None):
    jpath = os.path.abspath(journal)
    tasks = os.path.dirname(jpath)
    root = None
    if os.path.basename(tasks) == "tasks" and os.path.basename(os.path.dirname(tasks)) == ".aas":
        root = os.path.dirname(os.path.dirname(tasks))
    evidence = ev or (jpath[:-3] if jpath.endswith(".md") else jpath) + ".evidence"
    return (repo or root), evidence


def newest(entries, prefix):
    found = [e for e in entries if e[1] == prefix]
    return found[-1] if found else None


RESUME = re.compile(r"^\s*blocked\s*→\s*ready\b")
REPLAN_WORDS = re.compile(r"spec\s+chang|re-?plan|SPEC-DRIFT|narrow|steer", re.I)


def replans(state_text):
    """A `state: … → ready` line voids the plan approval unless it is a resume
    from `blocked` (quota, infra, T3, an unblock) whose reason names no re-plan."""
    if not re.search(r"→\s*ready\b", state_text):
        return False
    return not RESUME.search(state_text) or bool(REPLAN_WORDS.search(state_text))


# ---------------------------------------------------------------- the spec line

MARKER = re.compile(r"(?:^|(?<=[\s|;]))(AC-(\d+):|not covered:|non-goals:)")


REQUEST_REF = re.compile(r"[|;]?\s*request_ref=([^\s|;,]+)[,;]?(?:\s+sha256=([0-9a-fA-F]{64})\b)?")


def parse_spec(text):
    raw = text
    refs = REQUEST_REF.findall(text)  # anywhere on the line: before, between or after the ACs
    text = REQUEST_REF.sub(" ", text)
    marks = list(MARKER.finditer(text))
    head = text[:marks[0].start()] if marks else text
    spec = {"raw": raw, "acs": [], "not_covered": [], "non_goals": None, "errors": []}
    for key in SPEC_FIELDS:
        tail = r"([^\s|;]+(?:\s*,\s*[^\s|;]+)*)" if key == "scope" else r"([^\s|;]+)"
        found = re.search(r"\b" + key + r"\s*[=:]\s*" + tail, head)
        spec[key] = found.group(1).strip("`,") if found else None
    spec["scope_paths"] = [p.strip().rstrip("/") for p in (spec["scope"] or "").split(",") if p.strip()]
    spec["request_refs"] = [(name, digest) for name, digest in refs if digest]
    for name, digest in refs:
        if not digest:
            spec["errors"].append(f"request_ref={name} without `sha256=<64 hex>`")
    if "request_ref=" in text:
        spec["errors"].append("request_ref= with no file name")
    for i, mark in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        seg = text[mark.end():end].strip().rstrip("|;,").strip()
        if mark.group(1).startswith("AC-"):
            ac = {"id": f"AC-{int(mark.group(2))}", "text": seg, "trace": None}
            tr = re.search(r"\|\s*trace:\s*(.*)$", seg, re.S)
            if tr:
                ac["text"] = seg[:tr.start()].strip()
                value = tr.group(1).strip().rstrip("|;,").strip()
                if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
                    ac["trace"] = value[1:-1]
            spec["acs"].append(ac)
        elif mark.group(1) == "not covered:":
            nc = re.match(r'^"(.*)"\s*(?:—|--|-)\s*(.+)$', seg, re.S)
            spec["not_covered"].append({"sentence": nc.group(1), "why": nc.group(2).strip()} if nc
                                       else {"sentence": None, "why": None, "raw": seg})
        else:
            spec["non_goals"] = seg
    return spec


def sentences(text):
    parts = re.split(r"(?<=[.!?。！？])\s+|\n+", text)
    return [p.strip() for p in parts if re.search(r"\w", p or "")]


def overlaps(a, b):
    a, b = norm(a).rstrip(".!?。！？ "), norm(b).rstrip(".!?。！？ ")
    return bool(a) and bool(b) and (a in b or b in a)


# ---------------------------------------------------------------- the base

class Repo:
    def __init__(self, root, rev):
        if not root or not os.path.isdir(root):
            raise BadInput(f"no repository to check against (give --repo): {root!r}")
        self.root = root
        self.rev = rev
        out = self.git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
        if out is None:
            raise BadInput(f"cannot resolve the base {rev!r} in {root}")
        self.sha = out.decode().strip()
        self._exists = {}

    def git(self, *args):
        proc = subprocess.run(["git", "-C", self.root, *args], capture_output=True)
        return proc.stdout if proc.returncode == 0 else None

    def exists(self, path):
        if path not in self._exists:
            self._exists[path] = self.git("cat-file", "-e", f"{self.sha}:{path}") is not None
        return self._exists[path]

    def show(self, path):
        return self.git("show", f"{self.sha}:{path}") or b""

    def mentions(self, name):
        out = self.git("grep", "-l", "-F", "-e", name, self.sha, "--")
        if out is None:
            return []
        return [line.split(":", 1)[1] for line in out.decode("utf-8", "replace").splitlines() if ":" in line]


def open_repo(args, spec, root):
    if args.base:
        return Repo(root, args.base)
    base = spec.get("base")
    if not base:
        raise BadInput("the spec: line names no base= and no --base was given")
    for rev in (f"origin/{base}", base):
        try:
            return Repo(root, rev)
        except BadInput:
            continue
    raise BadInput(f"cannot resolve origin/{base} or {base} in {root}; give --base")


# ---------------------------------------------------------------- path rules

def words(path):
    return [w for w in re.split(r"[/._-]", path.lower()) if w]


def risk_word(path):
    ws = words(path)
    return any(w in RISK_WORDS for w in ws) or any(a == "merge" and b == "queue" for a, b in zip(ws, ws[1:]))


def locked_pattern(path):
    return any(_MATCHES(path, pats) for pats in _LOCK_LISTS.values())


def is_doc(path):
    return path.lower().endswith(DOC_EXT)


def path_areas(path):
    """The areas of production.md section 1 a path shows, by the gate's own path triggers (gate_receipt.py)."""
    lower, ws, name = path.lower(), set(words(path)), path.lower().rsplit("/", 1)[-1]
    found = {area for area, vocab in AREA_WORDS.items() if ws & vocab}
    found |= {area for area, subs in AREA_SUBSTR.items() if any(s in lower for s in subs)}
    found |= {area for area, globs in AREA_GLOBS.items() if any(fnmatch.fnmatch(name, g.lower()) for g in globs)}
    dirs = [p.lower() for p in path.split("/")[:-1]]
    if any(d in UI_DIRS or d.startswith(("layout-", "drawable-")) for d in dirs) and not _IS_TEST(path):
        found.add("UI")
    if _MATCHES(path, _LOCK_LISTS["MANIFEST"]) or name in LOCKFILES or name.endswith(".lock"):
        found.add("DEP")
    return found


def clean_path(p):
    return isinstance(p, str) and p.strip() == p and p != "" and not p.startswith("/") and "\\" not in p \
        and ".." not in p.split("/")


# ---------------------------------------------------------------- selfcheck

class Checks:
    def __init__(self):
        self.failed = []

    def fail(self, item, detail):
        self.failed.append({"item": item, "detail": detail})


def as_list(value):
    return value if isinstance(value, list) else []


def obj_list(value):
    return [v for v in as_list(value) if isinstance(v, dict)]


def nonempty(value):
    return isinstance(value, str) and value.strip() != ""


def is_guard(test):
    return norm(test.get("red_condition", "")).lower().rstrip(".") == GUARD_CONDITION


def is_red_green(test):
    return not test.get("existing_unchanged") and not test.get("visual") and not is_guard(test)


def parse_questions(plan):
    out, bad = {}, []
    for q in as_list(plan.get("open_questions")):
        found = QUESTION.match(q) if isinstance(q, str) else None
        if not found:
            bad.append(str(q)[:80])
            continue
        options = [int(n) for n in re.findall(r"\|\s*\((\d+)\)", found.group(3))]
        out[found.group(1)] = options
        if len(options) < 2:
            bad.append(found.group(1))
    return out, bad


def risk_entries(plan):
    """Return (active areas, n/a areas, promoted areas, errors)."""
    value = plan.get("risk_areas")
    active, na, promoted, errors = set(), set(), set(), []
    if isinstance(value, str):
        if not re.match(r"^none\s*(?:—|--|-|:)\s*\S", value.strip()):
            errors.append("risk_areas as text must read `none — <why>`")
        return active, na, promoted, errors
    if not isinstance(value, list):
        return active, na, promoted, ["risk_areas must be a list or `none — <why>`"]
    for entry in value:
        area = entry.get("area") if isinstance(entry, dict) else None
        if area not in AREAS:
            errors.append(f"risk_areas entry {entry!r:.60}: `area` must be one of {', '.join(AREAS)}")
            continue
        if isinstance(entry.get("how"), str) and re.match(r"^\s*N/A\s*(?:—|--|-)\s*\S", entry["how"]):
            na.add(area)
            continue
        if not (nonempty(entry.get("how")) and nonempty(entry.get("check"))):
            errors.append(f"risk_areas {area}: an active area needs `how` and `check` (or `how`: `N/A — <why>`)")
        active.add(area)
        flag = entry.get("promoted")
        if area in ALWAYS_PROMOTED:
            promoted.add(area)
        elif area in MAY_PROMOTE:
            if not isinstance(flag, bool):
                errors.append(f"risk_areas {area}: `promoted` must be true or false (plan.md section 3)")
                promoted.add(area)  # fail closed
            elif flag:
                promoted.add(area)
    return active, na, promoted, errors


def compute_tier(plan, spec, repo, files, adds_only, active, promoted):
    """The tier by plan.md section 3 from the plan's own prediction, with the reasons; and the facts used."""
    priority = spec.get("priority")
    test_files = [p for p in files if _IS_TEST(p) and p not in set(as_list(plan.get("production_paths")))]
    facts = {"high_risk": [], "locked": [], "unsafe_docs": [], "production_files": []}
    for p in files:
        existing_test = repo.exists(p) and _IS_TEST(p)
        marker = repo.exists(p) and LF.ALLOW_MARK in repo.show(p)
        hard = locked_pattern(p) or marker
        if hard or (existing_test and p not in adds_only) or risk_word(p):
            facts["high_risk"].append(p)
        if hard or existing_test:
            facts["locked"].append(p)
        if p not in test_files:
            facts["production_files"].append(p)
        if not safe_doc(p, repo):
            facts["unsafe_docs"].append(p)
    reasons = []
    if priority == "P0":
        reasons.append("priority P0")
    if len(files) > 5:
        reasons.append(f"{len(files)} files (more than 5)")
    if facts["high_risk"]:
        reasons.append("high-risk file: " + ", ".join(facts["high_risk"]))
    if promoted:
        reasons.append("promoted area: " + ", ".join(sorted(promoted)))
    if reasons:
        return "L", reasons, facts
    if files and not facts["unsafe_docs"]:
        return "S", ["every file is a safe doc"], facts
    soft_ok = all(p in adds_only and _IS_TEST(p) and not locked_pattern(p) for p in facts["locked"])
    if (priority in ("P2", "P3") and plan.get("kind") in ("behaviour", "refactor") and not active and soft_ok
            and len(facts["production_files"]) <= 2):
        return "XS", ["P2/P3, behaviour or refactor, at most 2 production files, no active area, no locked file "
                      "but an existing test that only gains lines (the receipt decides on the real diff)"], facts
    return "M", ["not L, not S, not XS"], facts


def safe_doc(path, repo):
    if not is_doc(path) or locked_pattern(path):
        return False
    if any(part.lower() in NOT_SAFE_DIRS for part in path.split("/")[:-1]):
        return False
    name = path.rsplit("/", 1)[-1]
    return not any(not is_doc(hit) for hit in repo.mentions(name) if hit != path)


def selfcheck(plan, raw, spec, entries, repo, ref_texts):
    c = Checks()
    request = newest(entries, "request")
    request_text = request[2] if request else ""
    steer_texts = [e[2] for e in entries if e[1] == "steer"]
    if len(raw) > 32 * 1024:
        c.fail("shape", f"the plan file is {len(raw)} bytes; at most 32 KiB")
    for f in FIELDS:
        if f not in plan:
            c.fail("shape", f"field `{f}` is missing")
    unknown = sorted(set(plan) - set(FIELDS))
    if unknown:
        c.fail("shape", "unknown field(s): " + ", ".join(unknown))
    for f in ("files_to_change", "invariants_and_edge_cases", "red_green_tests", "unchanged_guards",
              "production_paths", "changed_signatures", "alternatives_rejected", "dispositions", "open_questions",
              "tier_reasons"):
        if f in plan and not isinstance(plan[f], list):
            c.fail("shape", f"`{f}` must be a JSON list")
    kind = plan.get("kind")
    if kind not in KINDS:
        c.fail("shape", f"`kind` must be one of {', '.join(KINDS)}")
    elif spec.get("kind") != kind:
        c.fail("shape", f"`kind` {kind} differs from the spec: line's kind={spec.get('kind')}")
    if plan.get("tier") not in TIERS:
        c.fail("shape", f"`tier` must be one of {', '.join(TIERS)}")
    if not nonempty(plan.get("summary")):
        c.fail("shape", "`summary` is empty")
    for sig in as_list(plan.get("changed_signatures")):
        if not nonempty(sig):
            c.fail("shape", "`changed_signatures` holds a non-string or empty entry ([] means none)")
    questions, bad_q = parse_questions(plan)
    for q in bad_q:
        c.fail("shape", f"open question not in the form `Q<n>: … | (1) … | (2) …`: {q}")

    files_entries = obj_list(plan.get("files_to_change"))
    if len(files_entries) != len(as_list(plan.get("files_to_change"))):
        c.fail("shape", "every files_to_change entry must be an object")
    files = [e.get("path") for e in files_entries]
    for e in files_entries:
        if not (nonempty(e.get("responsibility")) and nonempty(e.get("risk"))):
            c.fail("shape", f"files_to_change {e.get('path')!r}: needs `responsibility` and `risk`")
    adds_only = {e.get("path") for e in files_entries if e.get("adds_tests_only") is True}
    tests = obj_list(plan.get("red_green_tests"))
    guards = obj_list(plan.get("unchanged_guards"))
    production = as_list(plan.get("production_paths"))
    code_task = kind != "docs"

    # 1. clean paths
    all_paths = files + [t.get("test_path") for t in tests] + [g.get("path") for g in guards] + production
    for p in all_paths:
        if not clean_path(p):
            c.fail("paths", f"not a clean relative path: {p!r}")
    files = [p for p in files if clean_path(p)]
    # 2. there are files
    if not files:
        c.fail("files", "files_to_change is empty")
    # 3. no control, agent-configuration or sensitive file outside the request's own words
    edited = set(files) | {t.get("test_path") for t in tests if not t.get("existing_unchanged") and clean_path(
        t.get("test_path"))}
    for p in sorted(edited):
        named = re.search(r"(?<![\w./-])" + re.escape(p) + r"(?![\w/-])", request_text) is not None
        if _MATCHES(p, _LOCK_LISTS["SENSITIVE"]):
            c.fail("locked", f"{p}: sensitive path — never planned; write needs_human (plan.md section 1)")
        elif _MATCHES(p, [".aas/**"]) or (_MATCHES(p, _LOCK_LISTS["HUMAN"]) and _MATCHES(p, _LOCK_LISTS["AGENT"])):
            c.fail("locked", f"{p}: .aas or an agent's hook or settings file — never planned")
        elif _MATCHES(p, _LOCK_LISTS["HUMAN"] + _LOCK_LISTS["SCANNER"]) and not named:
            c.fail("locked", f"{p}: control (human-only) file the request: line does not name")
        elif _MATCHES(p, _LOCK_LISTS["AGENT"]) and not named:
            c.fail("locked", f"{p}: agent configuration the request: line does not name")

    active, na, promoted, area_errors = risk_entries(plan)
    for err in area_errors:
        c.fail("risk-areas", err)
    tier, tier_reasons, facts = compute_tier(plan, spec, repo, files, adds_only, active, promoted)
    docs_s = kind == "docs" and tier == "S"
    acs = [a["id"] for a in spec["acs"]]
    names = {t.get("name") for t in tests if nonempty(t.get("name"))}

    # 4. ACs covered, 5. there is a test
    if not docs_s:
        for ac in acs:
            if not any(t.get("ac_ref") == ac for t in tests):
                c.fail("ac-covered", f"{ac} has no test whose ac_ref is exactly {ac}")
        if code_task and not tests:
            c.fail("has-test", "a task with code needs at least one entry in red_green_tests")
    for t in tests:
        if t.get("ac_ref") not in acs:
            c.fail("ac-covered", f"test {t.get('name')!r}: ac_ref {t.get('ac_ref')!r} is not an AC of the spec")
    # 6. red and green say something
    for t in tests:
        for key in ("red_condition", "green_condition"):
            value = norm(t.get(key, "")).lower().rstrip(".")
            if not value or value in VAGUE_CONDITIONS or (len(value.split()) < 3 and value != GUARD_CONDITION):
                c.fail("red-green", f"test {t.get('name')!r}: `{key}` says nothing specific: {t.get(key)!r}")
    red_green = [t for t in tests if is_red_green(t)]
    if kind == "behaviour" and not red_green:
        c.fail("red-green", "a behaviour task needs at least one red->green entry (not existing_unchanged, not a guard)")
    if kind in ("refactor", "config") and red_green:
        c.fail("red-green", f"a {kind} task has guard or existing_unchanged entries only: "
               + ", ".join(str(t.get("name")) for t in red_green))
    # 7. a test is a test
    if code_task:
        for t in tests:
            if isinstance(t.get("test_path"), str) and is_doc(t["test_path"]):
                c.fail("test-not-doc", f"test {t.get('name')!r}: test_path {t['test_path']} is documentation")
    # 8. risk areas declared
    hinted = {}
    for p in files:
        for area in path_areas(p):
            hinted.setdefault(area, []).append(p)
    for area, paths in sorted(hinted.items()):
        if area not in active:
            c.fail("risk-areas", f"{area} is shown by the path of {', '.join(paths)} (production.md section 1): declare "
                   "it active in risk_areas; the gate counts it active whatever the plan says")
    # 9. the oracle can run it
    for t in tests:
        label = t.get("name") or t.get("test_path")
        if not nonempty(t.get("name")):
            c.fail("oracle-ready", f"test {label!r}: no `name`")
        if not t.get("visual") and not nonempty(t.get("cmd")):
            c.fail("oracle-ready", f"test {label!r}: no `cmd`")
        elif nonempty(t.get("cmd")) and nonempty(t.get("name")):
            last = re.split(r"::|\.|/| › | > ", t["name"])[-1]
            if t["name"] not in t["cmd"] and last not in t["cmd"]:
                c.fail("oracle-ready", f"test {label!r}: `cmd` does not name the test")
        signal = t.get("red_signal")
        if is_red_green(t):
            if not nonempty(signal):
                c.fail("oracle-ready", f"test {label!r}: a red->green entry needs a `red_signal`")
            elif signal.strip().lower().rstrip(":!.") in GENERIC_SIGNALS or any(re.search(p, signal) for p in COMPILE_RED):
                c.fail("oracle-ready", f"test {label!r}: red_signal {signal!r} is generic or a compiler message")
        elif signal not in (None, ""):
            c.fail("oracle-ready", f"test {label!r}: a guard, existing_unchanged or visual entry has no red_signal")
        if t.get("existing_unchanged") and isinstance(t.get("test_path"), str) and not repo.exists(t["test_path"]):
            c.fail("oracle-ready", f"test {label!r}: existing_unchanged but {t['test_path']} is not on the base")
    # 10. invariants cover the plan, 16. the edge list
    invariants = obj_list(plan.get("invariants_and_edge_cases"))
    covered = {}
    for inv in invariants:
        refs = inv.get("ref") if isinstance(inv.get("ref"), list) else [inv.get("ref")]
        test = inv.get("test")
        if not nonempty(inv.get("invariant")):
            c.fail("invariants", f"invariant {refs}: `invariant` is empty")
        na_test = isinstance(test, str) and re.match(r"^N/A\s*(?:—|--|-)\s*\S", test)
        if na_test and not all(isinstance(r, str) and r.startswith("edge:") for r in refs):
            c.fail("invariants", f"invariant {refs}: only an edge may be `N/A — <why>`; an AC or area names a test")
        elif not na_test and test not in names:
            c.fail("invariants", f"invariant {refs}: test {test!r} is not a name in red_green_tests")
        for r in refs:
            covered.setdefault(r, []).append(test)
    if not docs_s:
        for ac in acs:
            if ac not in covered:
                c.fail("invariants", f"{ac} has no invariants_and_edge_cases entry")
        for area in sorted(active):
            if area not in covered:
                c.fail("invariants", f"risk area {area} has no invariants_and_edge_cases entry")
    if code_task:
        for edge in EDGES:
            if f"edge:{edge}" not in covered:
                c.fail("edges", f"edge:{edge} has no invariants_and_edge_cases entry (a test, or `N/A — <why>`)")
    for r in covered:
        if isinstance(r, str) and r.startswith("edge:") and r[5:] not in EDGES:
            c.fail("edges", f"{r} is not an edge of the list: {', '.join(EDGES)}")
    # 11. every test file is accounted for
    guard_paths = {g.get("path") for g in guards}
    for g in guards:
        if not nonempty(g.get("reason")):
            c.fail("test-files", f"unchanged_guards {g.get('path')!r}: no `reason`")
        if g.get("path") not in files:
            c.fail("test-files", f"unchanged_guards {g.get('path')!r} is not in files_to_change")
    rg_paths = {t.get("test_path") for t in red_green}
    prod_set = set(production)
    for p in files:
        if _IS_TEST(p) and p not in prod_set and p not in rg_paths and p not in guard_paths:
            c.fail("test-files", f"{p} is a test file in files_to_change, neither a red->green test_path nor in "
                   "unchanged_guards")
    for t in tests:
        if is_guard(t) and t.get("test_path") not in guard_paths:
            c.fail("test-files", f"guard test {t.get('name')!r}: its file {t.get('test_path')} is not in unchanged_guards")
        if (is_red_green(t) or is_guard(t)) and t.get("test_path") not in files:
            c.fail("test-files", f"test {t.get('name')!r}: test_path {t.get('test_path')} is not in files_to_change")
    for p in production:
        if p not in files:
            c.fail("test-files", f"production_paths {p} is not in files_to_change")
        if p in rg_paths or p in guard_paths:
            c.fail("test-files", f"{p} is both in production_paths and a test path")
    # 12. alternatives
    alternatives = obj_list(plan.get("alternatives_rejected"))
    good_alt = [a for a in alternatives if nonempty(a.get("design")) and nonempty(a.get("why_lost"))]
    if len(good_alt) != len(as_list(plan.get("alternatives_rejected"))):
        c.fail("alternatives", "each alternatives_rejected entry is {\"design\", \"why_lost\"}, both non-empty")
    if tier == "L" or plan.get("tier") == "L":
        if not good_alt:
            c.fail("alternatives", "a tier L plan needs at least one alternatives_rejected entry")
    # 13. tier by rule
    declared = plan.get("tier")
    allowed = {"L": {"L"}, "M": {"M", "L"}, "S": {"S", "M", "L"}, "XS": {"XS", "M", "L"}}[tier]
    if declared in TIERS and declared not in allowed:
        c.fail("tier", f"tier {declared} is lighter than the rules give: {tier} ({'; '.join(tier_reasons)})")
    # 14. traces (I8)
    if spec["errors"]:
        for err in spec["errors"]:
            c.fail("traces", err)
    if not acs and not docs_s:
        c.fail("traces", "the spec has no AC")
    if len(set(acs)) != len(acs):
        c.fail("traces", "an AC number is used twice on the spec: line")
    sources = [request_text] + steer_texts + ref_texts
    for ac in spec["acs"]:
        trace = ac["trace"]
        if trace is None:
            c.fail("traces", f"{ac['id']}: no `| trace: \"<verbatim sentence>\"`")
        elif not any(norm(trace) in norm(s) for s in sources):
            c.fail("traces", f"{ac['id']}: the trace is not verbatim in request:, a steer: line or REQUEST_REF: "
                   f"{trace[:80]!r}")
        elif len(norm(trace)) < 12 and not any(norm(trace).rstrip(".!?。！？ ") == norm(s).rstrip(".!?。！？ ")
                                               for src in sources for s in sentences(src)):
            c.fail("traces", f"{ac['id']}: the trace is a fragment shorter than 12 characters and not a whole sentence")
    for nc in spec["not_covered"]:
        if nc["sentence"] is None:
            c.fail("traces", f"not covered entry is not `\"<sentence>\" — <why>`: {nc.get('raw', '')[:80]!r}")
        elif not any(norm(nc["sentence"]) in norm(s) for s in sources):
            c.fail("traces", f"not covered sentence is not verbatim in the request: {nc['sentence'][:80]!r}")
    claimed = [a["trace"] for a in spec["acs"] if a["trace"]] + [n["sentence"] for n in spec["not_covered"]
                                                                  if n["sentence"]]
    for sentence in sentences(request_text):
        if not any(overlaps(sentence, cl) for cl in claimed):
            c.fail("traces", f"request sentence neither traced by an AC nor listed as not covered: {sentence[:80]!r}")
    # 15. one derived: line per spec field
    derived = {}
    for _, _, text in (e for e in entries if e[0] > (request[0] if request else -1) and e[1] == "derived"):
        found = re.match(r'^(\w+)\s*=\s*(.*?)\s+(?:—|--)\s+(?:from\s+"(.*)"|(default))\s*$', text.strip(), re.S)
        if not found:
            c.fail("derived", f"derived: line not in the form `<field> = <value> — from \"<sentence>\" | default`: "
                   f"{text[:80]!r}")
            continue
        derived[found.group(1)] = (found.group(2).strip(), found.group(3))
    for field in SPEC_FIELDS:
        value = spec.get(field)
        if not value:
            c.fail("derived", f"the spec: line has no {field}=")
            continue
        if field not in derived:
            c.fail("derived", f"{field}={value} has no derived: line")
            continue
        dvalue, source = derived[field]
        if same_value(field, dvalue, value, spec) is False:
            c.fail("derived", f"the newest derived: {field} = {dvalue} differs from the spec's {value}")
        if source is not None and not any(norm(source) in norm(s) for s in sources):
            c.fail("derived", f"derived: {field}: the source sentence is not verbatim in the request: {source[:80]!r}")
    return c, tier, tier_reasons, facts, active, questions


def same_value(field, a, b, spec):
    if field == "scope":
        return {p.strip().rstrip("/") for p in re.split(r"[,\s]+", a) if p.strip()} == set(spec["scope_paths"])
    return a.strip("`").lower() == b.strip("`").lower()


def read_budget(tier, nfiles):
    if tier == "L":
        return min(30, 12 + 2 * nfiles)
    if tier == "M":
        return min(20, 6 + nfiles)
    return 0


def ref_texts_for(spec, root, ev):
    texts, errors = [], []
    for name, digest in spec["request_refs"]:
        candidates = [name] if os.path.isabs(name) else [os.path.join(ev, name), os.path.join(ev, os.path.basename(name))]
        if root and not os.path.isabs(name):
            candidates.append(os.path.join(root, name))
        path = next((p for p in candidates if os.path.isfile(p)), None)
        if path is None:
            errors.append(f"request_ref {name} not found (looked in {', '.join(candidates)})")
            continue
        data = read_bytes(path, "the request reference")
        if sha256(data) != digest.lower():
            errors.append(f"request_ref {name}: sha256 {sha256(data)} differs from the spec: line's {digest}")
            continue
        texts.append(data.decode("utf-8", "replace"))
    return texts, errors


def cmd_selfcheck(args):
    plan, raw = load_plan(args.plan)
    entries = load_journal(args.journal)
    spec_entry = newest(entries, "spec")
    if not spec_entry or not newest(entries, "request"):
        raise BadInput("the journal has no request: or no spec: line")
    spec = parse_spec(spec_entry[2])
    root, ev = paths_from_journal(args.journal, args.repo)
    repo = open_repo(args, spec, root)
    ref_texts, ref_errors = ref_texts_for(spec, root, ev)
    c, tier, tier_reasons, facts, active, questions = selfcheck(plan, raw, spec, entries, repo, ref_texts)
    for err in ref_errors:
        c.fail("traces", err)
    files = [e.get("path") for e in obj_list(plan.get("files_to_change"))]
    declared = plan.get("tier") if plan.get("tier") in TIERS else tier
    effective = max(declared, tier, key=lambda t: {"XS": 0, "S": 0, "M": 1, "L": 2}[t])
    small = (spec.get("priority") in ("P2", "P3") and effective != "L" and len(spec["acs"]) <= 2
             and len(spec["scope_paths"]) <= 2 and len(files) <= 2 and not facts["locked"]
             and not facts["high_risk"] and not questions and not active)
    out = {
        "tool": "check_plan.py selfcheck",
        "plan_file": os.path.abspath(args.plan),
        "plan_sha256": sha256(raw),
        "contract_sha256": contract_hash(plan),
        "base": repo.sha,
        "result": "FAIL" if c.failed else "PASS",
        "failed_checks": c.failed,
        "declared_tier": plan.get("tier"),
        "computed_tier": tier,
        "tier_reasons": tier_reasons,
        "high_risk_files": facts["high_risk"],
        "locked_files": facts["locked"],
        "small_task": bool(small),
        "challengers_needed": 0 if effective in ("XS", "S") else (1 if small else 2),
        "read_budget_round1": read_budget(effective, len(files)),
        "files": len(files),
        "acs": [a["id"] for a in spec["acs"]],
        "active_areas": sorted(active),
        "open_questions": sorted(questions),
        "changed_signatures": [s for s in as_list(plan.get("changed_signatures")) if isinstance(s, str)],
        "priority": spec.get("priority"),
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 1 if c.failed else 0


# ---------------------------------------------------------------- check (one challenger answer)

def json_objects(text):
    """Top-level JSON objects in the text, found with a string-aware brace scanner."""
    found, depth, start, in_string, escape = [], 0, None, False, False
    for i, ch in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"' and depth > 0:
            in_string = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(text[start:i + 1])
                except ValueError:
                    obj = None
                if isinstance(obj, dict):
                    found.append(obj)
    return found


def location_kind(loc, plan, spec, repo, files):
    """Return None when the location stands, else the reason the issue is dropped (plan.md section 6)."""
    if loc.startswith("plan:"):
        field = re.match(r"plan:([A-Za-z_]+)", loc)
        if field and field.group(1) in plan:
            return None
        return f"plan field {loc[5:]!r} does not exist"
    if loc.startswith("spec:"):
        name = loc[5:].strip()
        if name in {a["id"] for a in spec["acs"]} or name in SPEC_FIELDS + ("title", "request_ref", "non-goals",
                                                                            "not-covered"):
            return None
        return f"spec item {name!r} does not exist"
    path = re.sub(r":\d+(?:-\d+)?$", "", loc.strip())
    if path in files or repo.exists(path):
        return None
    return f"{path} is neither on the base nor in the plan"


def parse_callers(path):
    text = read_text(path, "the callers file")
    heads = re.findall(r"^## (.+?) — (.+)$", text, re.M)
    counts = re.findall(r"^count: (\d+)\s*$", text, re.M)
    if not heads or len(heads) != len(counts):
        raise BadInput(f"{path}: every `## <signature> — <command>` heading needs its `count: <n>` line")
    return [(cmd.strip(), n) for (_, cmd), n in zip(heads, counts)]


def cmd_check(args):
    plan, raw = load_plan(args.plan)
    entries = load_journal(args.journal)
    spec_entry = newest(entries, "spec")
    if not spec_entry:
        raise BadInput("the journal has no spec: line")
    spec = parse_spec(spec_entry[2])
    root, _ = paths_from_journal(args.journal, args.repo)
    repo = open_repo(args, spec, root)
    name = ANSWER_NAME.match(os.path.basename(args.answer))
    if not name:
        raise BadInput("the answer file must be named plan-w<wave>-r<round>-<agent>[-retry].out")
    wave, rnd, agent, final = int(name.group(1)), int(name.group(2)), name.group(3), bool(name.group(4))
    if args.no_search_tool != bool(args.callers):
        raise BadInput("--no-search-tool and --callers go together")
    previous = load_json(args.previous, "the previous round") if args.previous else None
    if rnd > 1:
        if previous is None:
            raise BadInput("round 2 and later need --previous (the plan-round JSON of the round before)")
        if previous.get("wave") != wave or previous.get("round") != rnd - 1:
            raise BadInput(f"--previous is wave {previous.get('wave')} round {previous.get('round')}, "
                           f"not wave {wave} round {rnd - 1}")
    elif previous is not None:
        raise BadInput("round 1 has no --previous")
    answer_raw = read_bytes(args.answer, "the answer")
    text = answer_raw.decode("utf-8", "replace")
    files = [e.get("path") for e in obj_list(plan.get("files_to_change"))]
    out = {"tool": "check_plan.py check", "answer_file": os.path.abspath(args.answer),
           "answer_sha256": sha256(answer_raw), "plan_sha256": sha256(raw), "contract_sha256": contract_hash(plan),
           "wave": wave, "round": rnd, "agent": agent, "final": final, "stand_in": bool(args.stand_in),
           "malformed": [], "notes": [], "checklist_failed": [], "issues": [], "dropped": [], "resolved": {},
           "votes": [], "raised_questions": [], "caller_search": "not_required"}
    objects = json_objects(text)
    if not text.strip():
        out["verdict"] = "TRANSPORT"
        out["malformed"].append("empty answer")
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 1
    if len(objects) != 1:
        out["verdict"] = "MALFORMED"
        out["malformed"].append("no JSON block: a question, a plan or prose instead of the answer" if not objects
                                else f"{len(objects)} JSON blocks; exactly one is required")
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 1
    ans = objects[0]
    bad = out["malformed"]
    declared = ans.get("verdict")
    if declared not in ("CONVERGED", "REVISE", "NEEDS_DECISION"):
        bad.append(f"verdict {declared!r} is not CONVERGED, REVISE or NEEDS_DECISION")
    acs = [a["id"] for a in spec["acs"]]
    required = ["PLAN-SPEC"] + [f"PLAN-{ac}" for ac in acs] + CHECK_IDS[1:]
    seen = {}
    checklist = ans.get("checklist")
    if not isinstance(checklist, list):
        bad.append("`checklist` is missing or not a list")
        checklist = []
    for item in checklist:
        iid = item.get("id") if isinstance(item, dict) else None
        if iid not in required:
            bad.append(f"checklist id {iid!r} is not one of the required IDs")
            continue
        if iid in seen:
            bad.append(f"checklist id {iid} answered twice")
            continue
        seen[iid] = item
        if not isinstance(item.get("pass"), bool):
            bad.append(f"{iid}: `pass` must be true or false")
        if not nonempty(item.get("evidence")):
            bad.append(f"{iid}: no evidence")
        if item.get("pass") is False:
            out["checklist_failed"].append(iid)
    for iid in required:
        if iid not in seen:
            bad.append(f"checklist id {iid} is missing")
    # proof of search on PLAN-COMPLETENESS
    signatures = [s for s in as_list(plan.get("changed_signatures")) if isinstance(s, str)]
    reopened = rnd == 1 or (previous or {}).get("completeness_reopened", True) \
        or signatures != (previous or {}).get("changed_signatures")
    comp = seen.get("PLAN-COMPLETENESS")
    if comp and comp.get("pass") is True and signatures and reopened:
        evidence = str(comp.get("evidence", ""))
        if args.callers:
            out["caller_search"] = "author_file"
            for cmd, count in parse_callers(args.callers):
                if cmd not in evidence or not re.search(r"\b" + count + r"\b", evidence):
                    bad.append(f"PLAN-COMPLETENESS: the pass does not cite `{cmd}` with its count {count}")
        else:
            out["caller_search"] = "own"
            if not SEARCH_WORDS.search(evidence) or not re.search(r"\d", evidence):
                bad.append("PLAN-COMPLETENESS: a pass must cite the caller search it ran and the number of callers")
        if plan.get("tier") == "L":
            for e in obj_list(plan.get("files_to_change")):
                p = e.get("path")
                if not e.get("optional") and isinstance(p, str) and repo.exists(p) and p not in evidence:
                    bad.append(f"PLAN-COMPLETENESS: tier L, the pass does not name the file read: {p}")
    # issues
    issues = ans.get("issues", [])
    if not isinstance(issues, list):
        bad.append("`issues` must be a list")
        issues = []
    prev_open = {i["id"]: i for i in as_list((previous or {}).get("open_issues")) if isinstance(i, dict)}
    ids = set()
    for issue in issues:
        if not isinstance(issue, dict):
            bad.append("an issue is not an object")
            continue
        iid, sev, cat, loc = issue.get("id"), issue.get("severity"), issue.get("category"), issue.get("location")
        problems = []
        if not nonempty(iid) or iid in ids or iid in prev_open:
            problems.append(f"id {iid!r} is empty, repeated or an earlier issue's id")
        if sev not in ORDER:
            problems.append(f"severity {sev!r}")
        if cat not in required:
            problems.append(f"category {cat!r} is not a checklist ID")
        if not nonempty(loc):
            problems.append("no location")
        if not nonempty(issue.get("description")):
            problems.append("no description")
        if sev in ("P0", "P1") and not nonempty(issue.get("proposed_fix")):
            problems.append("a P0/P1 issue needs a proposed_fix")
        if problems:
            bad.append(f"issue {iid!r}: " + "; ".join(problems))
            continue
        ids.add(iid)
        kept = {k: issue.get(k) for k in ("id", "severity", "category", "location", "description", "proposed_fix")}
        kept["agent"] = agent
        reason = None if issue.get("missing") is True else location_kind(loc.strip(), plan, spec, repo, files)
        if reason:
            kept["dropped"] = reason
            out["dropped"].append(kept)
        else:
            out["issues"].append(kept)
    # earlier issues
    resolved = ans.get("resolved_from_previous", [])
    if not isinstance(resolved, list):
        bad.append("`resolved_from_previous` must be a list")
        resolved = []
    for r in resolved:
        rid = r.get("issue_id") if isinstance(r, dict) else None
        if rid not in prev_open:
            out["notes"].append(f"resolved_from_previous names {rid!r}, which is not an open earlier issue: ignored")
            continue
        if rid in out["resolved"]:
            bad.append(f"resolved_from_previous answers {rid} twice")
            continue
        if r.get("status") not in ("VERIFIED_FIXED", "WITHDRAWN", "UPHELD") or not nonempty(r.get("evidence")):
            bad.append(f"resolved_from_previous {rid}: status must be VERIFIED_FIXED, WITHDRAWN or UPHELD, with evidence")
            continue
        out["resolved"][rid] = r["status"]
    for rid in prev_open:
        out["resolved"].setdefault(rid, "LEFT_OUT")
    # votes
    questions, _ = parse_questions(plan)
    decisions = ans.get("decisions", [])
    if not isinstance(decisions, list):
        bad.append("`decisions` must be a list")
        decisions = []
    voted = set()
    for d in decisions:
        if not isinstance(d, dict):
            bad.append("a decisions entry is not an object")
            continue
        q = d.get("question")
        raised = QUESTION.match(q) if isinstance(q, str) else None
        if q in questions:
            qid, options = q, questions[q]
        elif raised and raised.group(1) not in questions:
            qid = raised.group(1)
            options = [int(n) for n in re.findall(r"\|\s*\((\d+)\)", raised.group(3))]
            out["raised_questions"].append(q)
        else:
            bad.append(f"decisions: question {str(q)[:60]!r} is neither an open question of the plan nor a new one "
                       "in the form `Q<n>: … | (1) … | (2) …`")
            continue
        vote, conservative = d.get("vote"), d.get("most_conservative")
        ok = isinstance(vote, int) and not isinstance(vote, bool) and (vote in options or (vote == 0 and nonempty(
            d.get("proposed"))))
        ok = ok and isinstance(conservative, int) and conservative in options
        ok = ok and nonempty(d.get("reason")) and nonempty(d.get("evidence")) and qid not in voted
        if not ok:
            bad.append(f"decisions {qid}: needs one vote among {options} (or 0 with `proposed`), most_conservative, "
                       "reason and evidence, once")
            continue
        voted.add(qid)
        out["votes"].append({"question": qid, "vote": vote, "most_conservative": conservative,
                             "proposed": d.get("proposed"), "counts": not args.stand_in})
    for q in questions:
        if q not in voted:
            bad.append(f"decisions: no vote on the plan's open question {q}")
    if declared == "NEEDS_DECISION" and not out["raised_questions"] and not questions:
        bad.append("NEEDS_DECISION with no question: raise it in `decisions` in the form of plan.md section 2")
    # effective verdict
    blocking_new = [i for i in out["issues"] if i["severity"] in ("P0", "P1")]
    upheld_blocking = [rid for rid, st in out["resolved"].items()
                       if st in ("UPHELD", "LEFT_OUT") and prev_open[rid].get("severity") in ("P0", "P1")]
    out["upheld_blocking"] = upheld_blocking
    if bad:
        out["verdict"] = "MALFORMED"
    elif declared == "NEEDS_DECISION" or out["raised_questions"]:
        out["verdict"] = "NEEDS_DECISION"
    elif declared == "CONVERGED" and (out["checklist_failed"] or blocking_new or upheld_blocking):
        out["verdict"] = "REVISE"
        out["notes"].append("declared CONVERGED with a failed item or a P0/P1 issue open: counts as REVISE")
    else:
        out["verdict"] = declared
    out["declared_verdict"] = declared
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 1 if out["verdict"] == "MALFORMED" else 0


# ---------------------------------------------------------------- merge (one round)

def loc_key(issue):
    loc = re.sub(r"\s+", "", str(issue.get("location", ""))).lstrip("./")
    loc = re.sub(r":(\d+)-\d+$", r":\1", loc)
    return issue.get("category"), loc


def cmd_merge(args):
    sc = load_json(args.selfcheck, "the selfcheck output")
    if sc.get("tool") != "check_plan.py selfcheck":
        raise BadInput("--selfcheck is not a check_plan.py selfcheck output")
    seats = []
    for flag, path in (("--a", args.a), ("--b", args.b)):
        if not path:
            continue
        seat = load_json(path, f"{flag} check output")
        if seat.get("tool") != "check_plan.py check":
            raise BadInput(f"{flag} is not a check_plan.py check output")
        seat["_file"], seat["_sha256"] = os.path.abspath(path), sha256(read_bytes(path, flag))
        seats.append(seat)
    if args.b and args.single:
        raise BadInput("--single is for a round with one challenger: no --b")
    if not args.b and not nonempty(args.single):
        raise BadInput("one check output needs --single <reason> (`small task`, or the reviewer_down reason)")
    wave, rnd = seats[0].get("wave"), seats[0].get("round")
    for s in seats:
        if s.get("verdict") == "TRANSPORT":
            raise BadInput(f"{s.get('agent')}: a transport failure is not a round (plan.md section 7, type 6)")
        if s.get("verdict") == "MALFORMED" and not s.get("final"):
            raise BadInput(f"{s.get('agent')}: MALFORMED — ask once more and check the -retry answer first")
        if (s.get("wave"), s.get("round")) != (wave, rnd):
            raise BadInput("the check outputs are from different rounds")
        if s.get("contract_sha256") != sc.get("contract_sha256"):
            raise BadInput(f"{s.get('agent')}: checked another plan than the selfcheck (contract hash differs)")
    if len(seats) == 2 and seats[0].get("agent") == seats[1].get("agent"):
        raise BadInput("--a and --b are the same agent")
    previous = load_json(args.previous, "the previous round") if args.previous else None
    if rnd > 1 and (previous is None or previous.get("wave") != wave or previous.get("round") != rnd - 1):
        raise BadInput(f"round {rnd} needs --previous: the plan-round JSON of wave {wave} round {rnd - 1}")
    if rnd == 1 and previous is not None:
        raise BadInput("round 1 has no --previous")
    if args.single and args.single.strip().lower() == "small task":
        if not sc.get("small_task"):
            raise BadInput("--single 'small task' but the selfcheck says small_task: false (plan.md section 5)")
        if previous and len(previous.get("seats", [])) == 2:
            raise BadInput("a task that has used two challengers keeps two to the end")
    if sc.get("challengers_needed") == 0:
        raise BadInput(f"tier {sc.get('declared_tier')}: no challenge (selfcheck only)")

    # earlier issues
    earlier = [i for i in as_list((previous or {}).get("open_issues")) if isinstance(i, dict)]
    still_open, closed = [], []
    for issue in earlier:
        states = []
        for s in seats:
            st = s.get("resolved", {}).get(issue["id"], "LEFT_OUT")
            states.append("UPHELD" if s.get("verdict") == "MALFORMED" else st)
        if states and all(st in ("VERIFIED_FIXED", "WITHDRAWN") for st in states):
            closed.append({"id": issue["id"], "by": states})
        else:
            still_open.append(dict(issue, status=states))
    # new issues
    groups = {}
    for s in seats:
        for issue in s.get("issues", []):
            groups.setdefault(loc_key(issue), []).append(issue)
    new, promoted = [], []
    n = 0
    for key, items in groups.items():
        n += 1
        sev = min((i["severity"] for i in items), key=ORDER.get)
        agents = sorted({i.get("agent") for i in items})
        merged = {"id": f"R{rnd}-{n}", "severity": sev, "category": key[0], "location": items[0]["location"],
                  "description": " / ".join(dict.fromkeys(i["description"] for i in items)),
                  "proposed_fix": " / ".join(dict.fromkeys(i.get("proposed_fix") or "" for i in items if
                                                           i.get("proposed_fix"))),
                  "raised_by": agents, "seat_ids": [i["id"] for i in items]}
        if sev == "P2" and len(agents) >= 2 and any(AFFECTS.search(i["description"]) for i in items):
            merged["severity"], merged["promoted_from"] = "P1", "P2"
            promoted.append(merged["id"])
        new.append(merged)
    open_issues = still_open + new
    blocking = [i for i in open_issues if i["severity"] in ("P0", "P1")]
    verdicts = {s.get("agent"): s.get("verdict") for s in seats}
    c1 = all(v != "NEEDS_DECISION" for v in verdicts.values())
    c2 = sc.get("result") == "PASS" and not any(s.get("checklist_failed") for s in seats)
    c3 = not blocking
    c4 = all(v == "CONVERGED" or (v == "REVISE" and not s.get("upheld_blocking")
                                  and all(i["severity"] == "P2" for i in s.get("issues", [])))
             for s, v in ((s, s.get("verdict")) for s in seats))
    c5 = all(v != "MALFORMED" for v in verdicts.values())
    conditions = {"no_needs_decision": c1, "no_failed_checks": c2, "no_open_p0_p1": c3,
                  "every_seat_converged_or_p2_only": c4, "no_malformed_seat": c5}
    if not c1:
        result = "NEEDS_DECISION"
    elif all(conditions.values()):
        result = "NEEDS_DECISION" if sc.get("open_questions") else "CONVERGED"
    else:
        result = "NOT_CONVERGED"
    # deadlock (plan.md section 7)
    history = as_list((previous or {}).get("history")) + [{
        "round": rnd, "p0p1": sorted([list(loc_key(i)) for i in blocking]), "count": len(blocking)}]
    deadlock = None
    if result != "CONVERGED":
        counts = [h["count"] for h in history]
        if result == "NEEDS_DECISION":
            deadlock = 1
        elif blocking and len(history) > 1 and counts[-1] >= counts[-2] and any(
                h["p0p1"] == history[-1]["p0p1"] for h in history[:-1]):
            deadlock = 2
        elif len(counts) >= 3 and counts[-1] > 0 and counts[-1] >= counts[-3]:
            deadlock = 3
        elif rnd >= 3 and not open_issues and sc.get("result") != "PASS":
            deadlock = 4
        elif rnd >= 3:
            deadlock = 5
    if result == "CONVERGED":
        nxt = "write plan_approved (plan.md section 8)"
    elif rnd >= 5:
        nxt = "round 5 without convergence: narrow (at least 2 ACs) or blocked (plan.md section 7)"
    elif deadlock:
        nxt = f"break the deadlock, type {deadlock} (plan.md section 7), then round {rnd + 1}"
    else:
        nxt = f"fix the plan for the open issues, then round {rnd + 1}"
    r1 = sc.get("read_budget_round1") or 0
    budget = max(8, math.ceil(r1 / 2))
    if sc.get("declared_tier") == "L" or sc.get("computed_tier") == "L":
        cited = {re.sub(r":\d+(?:-\d+)?$", "", i["location"]) for i in open_issues
                 if not str(i["location"]).startswith(("plan:", "spec:"))}
        budget = max(budget, len(cited))
    searches = {s.get("caller_search") for s in seats}
    caller = "own" if "own" in searches else ("author_file_only" if "author_file" in searches else "not_required")
    reopened = any("PLAN-COMPLETENESS" in s.get("checklist_failed", []) for s in seats) or any(
        i["category"] == "PLAN-COMPLETENESS" for i in open_issues)
    labels = ",".join(f"{s.get('agent')}{'(stand-in)' if s.get('stand_in') else ''}:{s.get('verdict')}"
                      for s in seats)
    line = (f"plan_round: wave={wave} round={rnd} open={','.join(i['id'] for i in open_issues) or 'none'} "
            f"verdict={labels} result={result} deadlock={deadlock or 'none'}")
    if caller == "author_file_only":
        line += " callers=author-file"
    if args.single:
        line += f" challengers=1 — {args.single.strip()}"
    votes = {}
    for s in seats:
        for v in s.get("votes", []):
            votes.setdefault(v["question"], []).append(dict(v, agent=s.get("agent")))
    out = {
        "tool": "check_plan.py merge", "wave": wave, "round": rnd, "contract_sha256": sc.get("contract_sha256"),
        "selfcheck_sha256": sha256(read_bytes(args.selfcheck, "--selfcheck")),
        "seats": [{"agent": s.get("agent"), "verdict": s.get("verdict"), "stand_in": s.get("stand_in"),
                   "check_file": s["_file"], "check_sha256": s["_sha256"]} for s in seats],
        "conditions": conditions, "result": result, "deadlock": deadlock, "next": nxt,
        "open_issues": open_issues, "p2_open": [i["id"] for i in open_issues if i["severity"] == "P2"],
        "closed": closed, "promoted_to_p1": promoted,
        "dropped": [d for s in seats for d in s.get("dropped", [])],
        "big_decision_candidates": [i["id"] for i in blocking if str(i["location"]).startswith("spec:")],
        "votes": votes, "raised_questions": [q for s in seats for q in s.get("raised_questions", [])],
        "caller_search": caller, "completeness_reopened": reopened,
        "changed_signatures": sc.get("changed_signatures", []),
        "read_budget_next_round": budget, "history": history, "plan_round_line": line,
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- oracle-spec

def cmd_oracle_spec(args):
    plan, raw = load_plan(args.plan)
    entries = load_journal(args.journal)
    _, ev = paths_from_journal(args.journal, None, args.ev)
    approved = newest(entries, "plan_approved")
    if not approved:
        raise BadInput("the journal has no plan_approved: line")
    for e in (e for e in entries if e[0] > approved[0]):
        if e[1] in ("spec", "narrowed"):
            raise BadInput(f"a {e[1]}: line is newer than plan_approved: — the approval is void (plan.md section 7)")
        if e[1] == "state" and replans(e[2]):
            raise BadInput(f"`state: {e[2].strip()}` is a re-plan newer than plan_approved: — the approval is void "
                           "(plan.md section 7)")
    found = re.search(r"sha256=([0-9a-fA-F]{64})", approved[2])
    if not found:
        raise BadInput("the plan_approved: line carries no sha256=<hash>")
    if found.group(1).lower() != sha256(raw):
        raise BadInput(f"the plan's sha256 {sha256(raw)} is not the approved {found.group(1)}: the plan changed "
                       "after approval")
    chash = contract_hash(plan)
    journal_rounds = {e[2].strip() for e in entries if e[1] == "plan_round"}
    ok = False
    for path in sorted(glob.glob(os.path.join(ev, "plan-round-w*-r*.json"))):
        try:
            rd = load_json(path, "a plan-round file")
        except BadInput:
            continue
        line = str(rd.get("plan_round_line", ""))
        if (rd.get("result") == "CONVERGED" and rd.get("contract_sha256") == chash
                and line.split("plan_round:", 1)[-1].strip() in journal_rounds):
            ok = True
    if not ok and plan.get("tier") in ("XS", "S"):
        for path in sorted(glob.glob(os.path.join(ev, "plan-selfcheck-w*-r*.json"))):
            try:
                sc = load_json(path, "a selfcheck file")
            except BadInput:
                continue
            if sc.get("result") == "PASS" and sc.get("contract_sha256") == chash and \
                    sc.get("computed_tier") in ("XS", "S"):
                ok = True
    if not ok:
        raise BadInput(f"no plan-round-w*-r*.json in {ev} with result CONVERGED for this contract and its plan_round "
                       "line in the journal (tier XS or S: no PASS selfcheck of this contract)")
    after = [e for e in entries if e[0] > approved[0]]
    amended = {}
    for _, _, text in (e for e in after if e[1] == "red_signal_amended"):
        parts = text.split(" | ")
        if len(parts) < 3 or " → " not in " | ".join(parts[1:-1]):
            raise BadInput(f"red_signal_amended: line not in the form `<test> | <old> → <new> | <observed line>`: "
                           f"{text[:80]!r}")
        test, observed = parts[0].strip(), parts[-1]
        old, new = " | ".join(parts[1:-1]).split(" → ", 1)
        if test in amended:
            raise BadInput(f"a second red_signal_amended for {test}: back to the plan for a new wave (plan.md section 2)")
        amended[test] = (old.strip(), new.strip(), observed)
    pins = {}
    for _, _, text in (e for e in entries if e[1] == "guard_pinned"):
        found = re.match(r"^(\S+)\s+([0-9a-fA-F]{7,40})\s*$", text.strip())
        if not found:
            raise BadInput(f"guard_pinned: line not in the form `<path> <commit>`: {text[:80]!r}")
        pins[found.group(1)] = found.group(2)
    tests = []
    names = set()
    for t in obj_list(plan.get("red_green_tests")):
        if not is_red_green(t):
            continue
        entry = {k: t.get(k) for k in ("name", "test_path", "cmd", "red_signal")}
        if not all(nonempty(v) for v in entry.values()):
            raise BadInput(f"red->green test {t.get('name')!r} lacks name, test_path, cmd or red_signal")
        names.add(entry["name"])
        if entry["name"] in amended:
            old, new, observed = amended[entry["name"]]
            if old != entry["red_signal"]:
                raise BadInput(f"red_signal_amended for {entry['name']}: old value {old!r} is not the plan's "
                               f"{entry['red_signal']!r}")
            if not new or new not in observed:
                raise BadInput(f"red_signal_amended for {entry['name']}: the new value is not in the observed line")
            entry["red_signal"] = new
        tests.append(entry)
    for test in amended:
        if test not in names:
            raise BadInput(f"red_signal_amended names {test!r}, which is not a red->green test of the plan")
    guard_tests = {t.get("test_path") for t in obj_list(plan.get("red_green_tests")) if is_guard(t)}
    guards = []
    for g in obj_list(plan.get("unchanged_guards")):
        entry = {"path": g.get("path"), "reason": g.get("reason")}
        if entry["path"] in pins:
            entry["pinned_at"] = pins[entry["path"]]
        elif entry["path"] in guard_tests:
            raise BadInput(f"guard test {entry['path']} has no guard_pinned: line (gate.md step 8)")
        guards.append(entry)
    spec = {}
    if args.timeout is not None:
        if args.timeout <= 0:
            raise BadInput("--timeout must be a positive number of seconds")
        spec["timeout"] = args.timeout
    if args.setup is not None:
        if not args.setup.strip():
            raise BadInput("--setup must be a command")
        spec["setup"] = args.setup
    spec.update({"tests": tests, "unchanged_guards": guards,
                 "production_paths": [p for p in as_list(plan.get("production_paths")) if isinstance(p, str)]})
    print(json.dumps(spec, indent=1, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- main

def main(argv):
    parser = argparse.ArgumentParser(prog="check_plan.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("selfcheck")
    p.add_argument("plan")
    p.add_argument("--journal", required=True)
    p.add_argument("--repo")
    p.add_argument("--base")
    p = sub.add_parser("check")
    p.add_argument("plan")
    p.add_argument("--answer", required=True)
    p.add_argument("--journal", required=True)
    p.add_argument("--previous")
    p.add_argument("--repo")
    p.add_argument("--base")
    p.add_argument("--no-search-tool", action="store_true")
    p.add_argument("--callers")
    p.add_argument("--stand-in", action="store_true")
    p = sub.add_parser("merge")
    p.add_argument("--selfcheck", required=True)
    p.add_argument("--a", required=True)
    p.add_argument("--b")
    p.add_argument("--single")
    p.add_argument("--previous")
    p = sub.add_parser("oracle-spec")
    p.add_argument("plan")
    p.add_argument("--journal", required=True)
    p.add_argument("--ev")
    p.add_argument("--timeout", type=int)
    p.add_argument("--setup")
    try:
        args = parser.parse_args(argv)
    except SystemExit as err:
        return 0 if err.code == 0 else 2
    try:
        return {"selfcheck": cmd_selfcheck, "check": cmd_check, "merge": cmd_merge,
                "oracle-spec": cmd_oracle_spec}[args.command](args)
    except BadInput as err:
        sys.stderr.write(f"check_plan.py {args.command}: {err}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
