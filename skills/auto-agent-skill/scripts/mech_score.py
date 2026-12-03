#!/usr/bin/env python3
"""Station 5: the mechanical score, computed from the gate's own files.

Usage: mech_score.py --static <static.txt> --receipt <receipt.txt>

`--static` is the saved output of static_check.py (gate step 3); `--receipt`
is the gate receipt (gate step 10). No model takes part.

The score is computed only on a receipt whose first line is `GATE CLEAR`, or
on a `GATE BLOCKED` receipt whose only reasons wait for someone else: it
carries the line `lock is the only blocking reason`, `area evidence is the
only blocking reason` or `lock and area evidence are the only blocking
reasons` (gate.md, "How the result is computed"). On any other receipt the
score is 0.

    100
    - 2 per Warn, at most 10     static-check Warns, store Warns, and a secret
                                 scanner that is configured but did not run
    - 1 per charged marker, at most 5
    - 3 per `unresolved` store item, at most 12

Every added `aaf:allow(` marker is one ALLOW-001 Warn (2 points). A marker
that validly turns off a Warn rule on its line (`suppresses=<RULE>`) costs
nothing more: the suppression costs exactly what the suppressed Warn would
have cost. A marker that suppresses nothing, has no reason, or turns off a
Critical rule (LAZY-001, ERR-001) is charged the extra point. `info` lines
(LOG-001 on an output call the base file already makes) cost nothing. In
scoped mode, store Warns the receipt marks `pre-existing` are not counted.

Prints one JSON object: `mechanical`, `computed`, `state`, `deductions`,
`counts`, `errors`. Save it as `$EV/mech-score.json`.

Exit codes: 0 the score is usable (including a 0 for the wrong gate state);
1 the two files disagree or cannot be parsed (`errors` says why, the score is
not usable); 2 usage error or unreadable file.
"""
import argparse
import json
import re
import sys

CRITICAL_RULES = {"LAZY-001", "ERR-001", "SEC-001"}
FINDING = re.compile(r"^([A-Z]+-[A-Z0-9]+|TEST-SKIP) (critical|warn|info) (\S.*?:\d+)(?: (suppresses|base)=(\S+))?$")
SUMMARY = re.compile(r"static checks:\s*(\d+) critical · (\d+) warn\b.*?suppressions:\s*(\d+)")
STORE = re.compile(r"^store:\s*(\d+) critical · (\d+) warn(?: \((\d+) pre-existing\))?\s*· unresolved:\s*(\d+)")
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
            rule, severity, _, key, value = match.groups()
            counts[severity] += 1
            if rule == "ALLOW-001":
                counts["markers"] += 1
                if key != "suppresses" or value == "none" or value in CRITICAL_RULES:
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

    store_line = next((line for line in lines if line.startswith("store:")), None)
    store = {"warn": 0, "pre_existing": 0, "unresolved": 0}
    if store_line is None:
        errors.append("receipt: no `store:` line")
    elif "not applicable" not in store_line:
        match = STORE.match(store_line)
        if not match:
            errors.append("receipt: cannot read the `store:` line")
        else:
            if int(match.group(1)):
                errors.append("receipt: the store line has a critical finding; the gate cannot be CLEAR")
            store = {"warn": int(match.group(2)), "pre_existing": int(match.group(3) or 0),
                     "unresolved": int(match.group(4))}
    scanner_missing = any(line.startswith("secret scanner:") and "not run" in line for line in lines)

    state = "other"
    if gate:
        if gate.group(1) == "CLEAR":
            state = "CLEAR"
        elif gate.group(1) == "BLOCKED" and any(WAITING.search(line) for line in lines):
            state = "waiting"
    if state == "CLEAR" and counts["critical"]:
        errors.append("static file has a critical finding but the receipt says CLEAR")

    scoped = bool(gate) and gate.group(2) == "scoped"
    store_warn = max(0, store["warn"] - (store["pre_existing"] if scoped else 0))
    warns = counts["warn"] + store_warn + (1 if scanner_missing else 0)
    deductions = {
        "warn": min(10, 2 * warns),
        "markers": min(5, counts["markers_charged"]),
        "unresolved": min(12, 3 * store["unresolved"]),
    }
    computed = state in ("CLEAR", "waiting") and not errors
    mechanical = 100 - sum(deductions.values()) if computed else 0
    print(json.dumps({
        "mechanical": mechanical, "computed": computed, "state": state, "deductions": deductions,
        "counts": {"static_warn": counts["warn"], "store_warn": store_warn, "scanner_not_run": int(scanner_missing),
                   "info": counts["info"], "markers": counts["markers"], "markers_charged": counts["markers_charged"],
                   "unresolved": store["unresolved"]},
        "errors": errors,
    }, indent=1))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
