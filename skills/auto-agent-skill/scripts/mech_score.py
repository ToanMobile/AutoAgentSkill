#!/usr/bin/env python3
"""Station 5: the mechanical score, computed from the gate's own files.

Usage: mech_score.py --static <static.txt> --receipt <receipt.txt>

`--static` is the saved output of static_check.py (gate step 3); `--receipt`
is the gate receipt (gate step 10). No model takes part. The receipt must be
the one gate_receipt.py wrote: `receipt.json` beside it holds its sha256 and,
among its sources, the sha256 of the static file.

The score is computed only on a receipt whose first line is `GATE CLEAR`, or
on a `GATE BLOCKED` receipt whose only reasons wait for someone else: it
carries the line `lock is the only blocking reason`, `area evidence is the
only blocking reason` or `lock and area evidence are the only blocking
reasons` (gate.md, "How the result is computed"). On any other receipt the
score is 0.

    100
    - 2 per Warn, at most 10     static-check Warns and store Warns
    - 1 per charged marker, at most 5
    - 3 per `unresolved` store item, at most 12

Every added `aaf:allow(` marker is one ALLOW-001 Warn (2 points). A marker
that validly turns off a Warn rule on its line (`suppresses=<RULE>`) costs
nothing more: the suppression costs exactly what the suppressed Warn would
have cost. A marker that suppresses nothing, has no reason, turns off a
Critical rule (LAZY-001, ERR-001, ERR-UNWRAP), or silences a SAST tool
(`suppresses=sast:<marker>`: nosec, nosemgrep, nolint, a security
@SuppressWarnings) is charged the extra point. `info` lines
(LOG-001 on an output call the base file already makes) cost nothing. A
store summary's `(<p> pre-existing)` counts Critical findings outside the
diff (store_check.py keeps them Critical in both modes): they are among its
criticals, never subtracted from the Warns; a count above the criticals is an
error.
Every summary on the `store:` line counts: the tracked files' and each
`merged manifest:` one.

A Critical finding on a scored receipt (CLEAR, or BLOCKED only on a lock or
area evidence) is an error, except a SEC-001 or
SEC-002 hit that the receipt names on a `SEC-00<n> confirmed by a human:
<path>:<line> (N<k>)` line, and a DATA-002 hit (a migration step that loses
or locks data) or a GUARD-001 hit (a removed guard) that a human set aside,
named on a `DATA-002|GUARD-001 confirmed by a human: <path>:<line> (N<k>)`
line. A DATA-002 that a merged expand step
clears is an `info` line of the static file (`expand=<slug|#n>`) and costs
nothing.
A store critical is counted only on a scored receipt (CLEAR, or BLOCKED only
on a lock or area evidence; on any other the score is 0 and usable, exit 0):
there it is an error, as a static critical is. In mode scoped a
pre-existing critical in a file the diff does not touch is not on the
`store:` line's counts but on its own line `store: pre-existing critical (not
this diff): <ids>` (a merge blocker of done_check, not a gate block); that
line is not read as a summary, and on a receipt not in mode scoped it is an
error.
A `store: did not run` line is read (an UNVERIFIED receipt's) and is an
error only on a scored receipt. A secret scanner that did not run is a
blocking reason of the receipt (gate.md step 3; area evidence a human runs,
so a waiting receipt may carry it), never a deduction here: a CLEAR receipt
whose `secret scanner:` line says `not run` is an error.

Prints one JSON object: `mechanical`, `computed`, `state`, `deductions`,
`counts`, `errors`. Save it as `$EV/mech-score.json`.

Exit codes: 0 the score is usable (including a 0 for the wrong gate state);
1 the two files disagree or cannot be parsed (`errors` says why, the score is
not usable); 2 usage error or unreadable file.
"""
import argparse
import hashlib
import json
import os
import re
import sys

CRITICAL_RULES = {"LAZY-001", "ERR-001", "ERR-UNWRAP", "SEC-001", "SEC-002", "DATA-002", "GUARD-001"}
FINDING = re.compile(r"^([A-Z]+-[A-Z0-9]+|TEST-SKIP) (critical|warn|info) (\S.*?:\d+)(?: (suppresses|base|expand|removed)=(\S+))?$")
SUMMARY = re.compile(r"static checks:\s*(\d+) critical · (\d+) warn\b.*?suppressions:\s*(\d+)")
# A DATA-002 hit a human set aside (gate_receipt.py --data002-set-aside) is named the same way.
SEC_OK = re.compile(r"^(SEC-00[12]|DATA-002|GUARD-001) confirmed by a human:\s*(\S+:\d+)\s*\(N\d+\)")
# The receipt line of store criticals in files the diff does not touch (scoped mode only).
STORE_PRE = re.compile(r"^store: pre-existing critical \(not this diff\):\s*\S")
# One store summary; the receipt's `store:` line holds one for the tracked files and, when step 7 built the app,
# `· merged manifest: <summary>[; <summary>…]` (gate_receipt.py). Every summary counts.
STORE = re.compile(r"(\d+) critical · (\d+) warn(?: \((\d+) pre-existing\))?\s*· unresolved:\s*(\d+)")
GATE = re.compile(r"^GATE (CLEAR|BLOCKED|UNVERIFIED) — mode (scoped|full)\b")
WAITING = re.compile(r"\b(lock|area evidence|lock and area evidence) (is|are) the only blocking reasons?\b")


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError as err:
        print(f"error: cannot read {path}: {err.strerror}", file=sys.stderr)
        raise SystemExit(2)


def parse_static(text, errors):
    counts = {"critical": 0, "warn": 0, "info": 0, "markers": 0, "markers_charged": 0}
    summary = None
    for line in text.splitlines():
        line = line.strip()
        match = FINDING.match(line)
        if match:
            rule, severity, where, key, value = match.groups()
            counts[severity] += 1
            if severity == "critical":
                counts.setdefault("critical_at", []).append((rule, where))
            if rule == "ALLOW-001":
                counts["markers"] += 1
                if key != "suppresses" or value == "none" or value in CRITICAL_RULES or value.startswith("sast:"):
                    counts["markers_charged"] += 1
            continue
        found = SUMMARY.search(line)
        if found:
            summary = tuple(int(n) for n in found.groups())
    if summary is None:
        errors.append("static file: no `static checks:` summary line (did static_check.py run?)")
    elif summary != (counts["critical"], counts["warn"], counts["markers"]):
        errors.append(f"static file: summary {summary} does not match its own lines "
                      f"({counts['critical']}, {counts['warn']}, {counts['markers']})")
    return counts, summary


def main(argv):
    parser = argparse.ArgumentParser(prog="mech_score.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--static", required=True, metavar="FILE", help="saved output of static_check.py")
    parser.add_argument("--receipt", required=True, metavar="FILE", help="the gate receipt")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 2
    static_text, receipt = read(args.static), read(args.receipt)
    errors = []
    binding = os.path.join(os.path.dirname(os.path.abspath(args.receipt)), "receipt.json")
    try:
        with open(binding, encoding="utf-8") as handle:
            bound = json.load(handle)
        with open(args.receipt, "rb") as handle:
            receipt_hash = hashlib.sha256(handle.read()).hexdigest()
        with open(args.static, "rb") as handle:
            static_hash = hashlib.sha256(handle.read()).hexdigest()
        if bound.get("receipt_sha256") != receipt_hash:
            errors.append("receipt.json: the receipt is not the one gate_receipt.py wrote (sha256 differs)")
        if static_hash not in (bound.get("sources") or {}).values():
            errors.append("receipt.json: the static file is not among the receipt's sources")
    except (OSError, ValueError, AttributeError) as err:
        errors.append(f"receipt.json beside the receipt cannot be read ({err.__class__.__name__}): "
                      "write the receipt with gate_receipt.py")
    counts, summary = parse_static(static_text, errors)

    lines = [line.strip() for line in receipt.splitlines()]
    gate = next((GATE.match(line) for line in lines if GATE.match(line)), None)
    if not gate:
        errors.append("receipt: no `GATE <result> — mode <scoped|full>` line")
    on_receipt = next((SUMMARY.search(line) for line in lines if line.startswith("static checks:")), None)
    if not on_receipt:
        errors.append("receipt: no `static checks:` line")
    elif summary is not None and tuple(int(n) for n in on_receipt.groups()) != summary:
        errors.append("receipt: its `static checks:` numbers differ from the static file")

    store_line = next((line for line in lines if line.startswith("store:") and not line.startswith("store: pre-existing ")),
                      None)
    store = {"warn": 0, "pre_existing": 0, "unresolved": 0, "critical": 0}
    if store_line is None:
        errors.append("receipt: no `store:` line")
    else:
        head, _, merged = store_line[len("store:"):].partition(" · merged manifest: ")
        parts = [head.strip()] + ([p.strip() for p in merged.split(";")] if merged else [])
        for part in parts:
            match = STORE.fullmatch(part)
            if part == "not applicable":
                continue
            if re.fullmatch(r"did not run(?: \(exit \S+\))?", part):
                store["did_not_run"] = True     # an UNVERIFIED receipt's line; on a CLEAR one an error (below)
                continue
            if not match:
                errors.append(f"receipt: cannot read the `store:` line ({part!r})")
                continue
            store["critical"] += int(match.group(1))
            if int(match.group(3) or 0) > int(match.group(1)):
                errors.append(f"receipt: the store line counts more pre-existing findings than critical ones ({part!r}); "
                              "pre-existing findings are criticals")
            store["warn"] += int(match.group(2))
            store["pre_existing"] += int(match.group(3) or 0)
            store["unresolved"] += int(match.group(4))

    state = "other"
    if gate:
        if gate.group(1) == "CLEAR":
            state = "CLEAR"
        elif gate.group(1) == "BLOCKED" and any(WAITING.search(line) for line in lines):
            state = "waiting"
    # A store critical is an error only on a scored receipt (CLEAR, or BLOCKED only on a lock or area
    # evidence: it can hold no other blocking reason), like a static one; on any other receipt the score is 0 and
    # usable (exit 0). In mode scoped a critical in a file the diff does not touch is left out of the `store:`
    # counts and named on `store: pre-existing critical (not this diff): <ids>` (gate_receipt.py).
    scored = state in ("CLEAR", "waiting")
    says = "says CLEAR" if state == "CLEAR" else "says lock or area evidence is the only blocking reason"
    if scored and store.get("did_not_run"):
        errors.append(f"receipt: the store checks did not run but the receipt {says}")
    if scored and store["critical"]:
        errors.append("receipt: the store line has a critical finding; the gate cannot be CLEAR"
                      if state == "CLEAR" else f"receipt: the store line has a critical finding but the receipt {says}")
    if any(map(STORE_PRE.match, lines)) and (not gate or gate.group(2) != "scoped"):
        errors.append("receipt: a `store: pre-existing critical (not this diff)` line on a receipt not in mode scoped")
    # A SEC-001 or SEC-002 hit a human confirmed as a false positive (gate.md step 3), and a DATA-002 hit a human
    # set aside, are named on the receipt.
    confirmed = {m.groups() for m in map(SEC_OK.match, lines) if m}
    unconfirmed = [f for f in counts.pop("critical_at", []) if f not in confirmed]
    if scored and unconfirmed:
        errors.append(f"static file has a critical finding but the receipt {says}")
    # A scanner that did not run is handed over as area evidence (`needs_human: run <tool> for SECRETS`): a waiting
    # receipt may carry it; a CLEAR one may not.
    if state == "CLEAR" and any(line.startswith("secret scanner:") and "not run" in line for line in lines):
        errors.append("receipt: a secret scanner did not run but the receipt says CLEAR")

    store_warn = store["warn"]                 # pre-existing findings are criticals (store_check.py), never Warns
    warns = counts["warn"] + store_warn
    deductions = {
        "warn": min(10, 2 * warns),
        "markers": min(5, counts["markers_charged"]),
        "unresolved": min(12, 3 * store["unresolved"]),
    }
    computed = state in ("CLEAR", "waiting") and not errors
    mechanical = 100 - sum(deductions.values()) if computed else 0
    print(json.dumps({
        "mechanical": mechanical, "computed": computed, "state": state, "deductions": deductions,
        "counts": {"static_warn": counts["warn"], "store_warn": store_warn, "info": counts["info"],
                   "markers": counts["markers"], "markers_charged": counts["markers_charged"],
                   "unresolved": store["unresolved"]},
        "errors": errors,
    }, indent=1))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
