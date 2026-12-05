#!/usr/bin/env python3
"""The friction retro of one task or many: what cost time, from the journals (SKILL.md, `friction:`).

Usage:
  retro.py <journal or directory of journals>... [--since YYYY-MM-DD] [--json] [--out FILE]

A journal is `$ROOT/.aas/tasks/<slug>.md`. A directory is read one level
deep: every `*.md` but the plans (`*.plan.md`, `*.plan.draft.md`, any
`*.plan*.md`); a file in it with no timed `request:` line is not a journal
and is skipped unread (a journal named on the command line must have one).

Items come from two sources, so a friction nobody wrote down still shows:
  written  each `friction: <kind> — <what> — cost <n> min[, <k> calls]
           [— fix: <suggestion>]` line (kind tool, rule, reviewer, env, wait;
           a line in another shape is kept as a `rule` item, cost 0, and stands
           for nothing derived);
  derived  from what the journal records:
           - a `call:` line whose result is MALFORMED, INCONCLUSIVE,
             NO_RESULT, TRANSPORT, transport_failure or discarded
             (`reviewer`, or `wait` for a transport failure; an answer
             discarded or kept as `-discarded.out` is `reviewer`), cost its
             `elapsed=` and 1 call; a `call:` whose evidence file is a
             `-retry` answer is a re-ask (`reviewer`);
           - a `gate:` line for a head that had a gate line before (`env`);
           - a `merge_verdict: BLOCK …` line: an independent merge verdict
             sent the PR back to rework (`reviewer`, handover.md);
           - a `state: … → blocked — <reason>` line (`env` for infra,
             `reviewer` for audit_rejected, `rule` otherwise);
           - every unblock[T2|T3|T4] step, parsed as budget.py parses it
             (`env` for infra, quota and flaky_test, `rule` otherwise).
A derived item is not counted again when a `friction:` line of the same kind
was written in the 30 minutes after it: that line stands for it.

Output: markdown (or JSON with --json): a first line
`Friction: <n> items, <m> min, <c> calls (<j> journals)`, then counts,
minutes and calls by kind and by the skill file or script an item names,
then the top 10 items by cost, each with the task slugs it occurred in.
When a journal has its `<slug>.metrics.jsonl` (next_step.py), a last
section "Per tier" totals them by the task's tier (budget.task_tier; `?`
before the tier is known): tasks, agent turns, read bytes, active and run
minutes, invocations, as `budget.py --stations` counts them per station
(JSON: `by_tier`).
Every output line passes through the credential list of _secrets.py and
the SEC-002 rule (_secrets.secret_spans: the value a secret-like name is given,
quoted or not); a hit becomes `[REDACTED]` (a text _secrets.has_secret_value
flags with no value span to cut out becomes `[REDACTED]` whole), and absolute
paths become `<path>`.
Tier XS writes no retro at station 7 (SKILL.md, the tier table); its
journal is still read when the user runs this over `.aas/tasks/`. Nothing is sent
anywhere: --out writes FILE (and prints the first line), otherwise the
retro goes to standard output.

Exit codes: 0 written; 2 bad input (no journal, an unreadable or unknown
path, a named journal with no `request:` line, a journal line that carries
a journal prefix but no readable time, or a timed prefix line that does
not start at column 0 (budget.py's parser, _journal's reader: it is never
dropped silently), a bad --since, an unwritable --out).
"""
import json
import math
import os
import re
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import budget  # noqa: E402  (journal parsing: one parser for both scripts)
from _secrets import CREDENTIALS  # noqa: E402
from memory import has_secret_value, secret_spans  # noqa: E402  (_secrets.py's free-text SEC-002 rule)

KINDS = ("tool", "rule", "reviewer", "env", "wait")
DASH = r"\s+(?:—|--|-)\s+"
FRICTION = re.compile(rf"^friction:\s*(?P<kind>[a-z]+){DASH}(?P<what>.+?){DASH}cost\s+(?P<min>\d+)\s*min"
                      rf"(?:,\s*(?P<calls>\d+)\s*calls?)?(?:{DASH}fix:\s*(?P<fix>.*))?\s*$")
SECRET = re.compile("|".join(f"(?:{p})" for p in CREDENTIALS))
ABS_PATH = re.compile(r"(?<![\w.~-])(?:/[^\s/:'\"()\[\],;]+){2,}/?")
MATCH_WINDOW = timedelta(minutes=30)
ROLE_FILE = {"plan": "plan.md", "ruling": "plan.md", "review": "review.md", "adjudication": "review.md",
             "rebuttal": "review.md", "images": "ui.md", "vote": "SKILL.md", "t3": "unblock.md",
             "merge": "handover.md", "verdict": "handover.md"}


class BadInput(Exception):
    pass


def skill_names():
    names = {"SKILL.md"}
    for sub, ext in (("references", ".md"), ("scripts", ".py")):
        folder = os.path.join(os.path.dirname(HERE), sub)
        if os.path.isdir(folder):
            names.update(n for n in os.listdir(folder) if n.endswith(ext))
    return names


NAMES = skill_names()
NAME_RE = re.compile(r"(?<![\w.-])(" + "|".join(re.escape(n) for n in sorted(NAMES, key=len, reverse=True)) + r")\b")


def redact_sec002(text):
    for start, end in reversed(secret_spans(text)):
        text = text[:start] + "[REDACTED]" + text[end:]
    return text


def values_left(text):
    return [(a, b) for a, b in secret_spans(text) if text[a:b] != "[REDACTED]"]


def clean(text):
    uncut = has_secret_value(text) and not secret_spans(text)    # flagged, but with no value span to cut out
    text = redact_sec002(SECRET.sub("[REDACTED]", text))
    if uncut or values_left(text):       # fail closed: the whole text goes
        return "[REDACTED]"
    return ABS_PATH.sub("<path>", text)


def deep_clean(value):
    """clean() on every string of a JSON structure, before json.dumps escapes its quotes."""
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, dict):
        return {clean(k) if isinstance(k, str) else k: deep_clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [deep_clean(v) for v in value]
    return value


def named_file(text, default):
    m = NAME_RE.search(text)
    return m.group(1) if m else default


def item(slug, stamp, kind, what, minutes, calls, source, default_file, fix=None):
    return {"task": slug, "time": stamp, "kind": kind, "what": what, "minutes": minutes, "calls": calls,
            "source": source, "file": named_file(what, default_file), "fix": fix}


def written_items(slug, entries):
    out = []
    for stamp, text in entries:
        if not text.startswith("friction:"):
            continue
        m = FRICTION.match(text)
        if m and m.group("kind") in KINDS:
            out.append(item(slug, stamp, m.group("kind"), m.group("what").strip(), int(m.group("min")),
                            int(m.group("calls") or 0), "written", "(none named)", m.group("fix")))
        else:
            out.append(item(slug, stamp, "rule", "friction line not in the format: " + text[9:].strip()[:200],
                            0, 0, "malformed", "SKILL.md"))
    return out


def derived_items(slug, entries):
    out, heads = [], set()
    for stamp, text in entries:
        if text.startswith("call:"):
            words = text[len("call:"):].split()
            if len(words) < 4:
                continue
            role, agent, result = words[0], words[1], words[3]
            evidence = next((w for w in words[4:] if re.search(r"\.(?:out|json)$", w)), "")
            elapsed = re.search(r"\belapsed=(\d+(?:\.\d+)?)\b", text)
            minutes = math.ceil(float(elapsed.group(1)) / 60) if elapsed else 0
            word = result.rstrip(":").upper()
            if word.startswith("DISCARDED") or "-discarded" in evidence:
                kind, what = "reviewer", f"{role} call to {agent}: answer discarded"
            elif word.startswith("TRANSPORT"):
                kind, what = "wait", f"{role} call to {agent}: transport failure"
            elif word in ("MALFORMED", "INCONCLUSIVE", "NO_RESULT"):
                kind, what = "reviewer", f"{role} call to {agent}: {word}"
            elif "-retry" in evidence:
                kind, what = "reviewer", f"{role} call to {agent}: re-ask"
            else:
                continue
            out.append(item(slug, stamp, kind, what, minutes, 1, "derived",
                            "reviewers.md" if kind == "wait" else ROLE_FILE.get(role, "reviewers.md")))
        elif text.startswith("gate:"):
            head = re.search(r"\bhead=(\S+)", text)
            if head and head.group(1) in heads:
                out.append(item(slug, stamp, "env", "gate run again on an unchanged head", 0, 0, "derived", "gate.md"))
            elif head:
                heads.add(head.group(1))
        elif text.startswith("merge_verdict:") and re.match(r"merge_verdict:\s*BLOCK\b", text):
            out.append(item(slug, stamp, "reviewer", "merge verdict BLOCK", 0, 0, "derived", "handover.md"))
        elif text.startswith("state:") and re.search(r"→\s*blocked\b|->\s*blocked\b", text):
            reason = re.search(r"\bblocked\b\s*(?:—|--|-)\s*(\S+)", text)
            why = reason.group(1).strip(",.;:") if reason else "no reason given"
            kind = "env" if why == "infra" else "reviewer" if why == "audit_rejected" else "rule"
            out.append(item(slug, stamp, kind, f"blocked: {why}", 0, 0, "derived", "unblock.md"))
    for stamp, text, rung, cls, _ in budget.unblock_steps(entries):
        kind = "env" if cls in ("infra", "quota", "flaky_test") else "rule"
        out.append(item(slug, stamp, kind, f"unblock[T{rung}] {cls or 'unclassified'}", 0, 0, "derived",
                        "unblock.md"))
    return out


def journal_items(path, required):
    try:        # split on "\n" only, as every other reader of the journal does
        lines = budget.read_journal(path)
    except budget.BadInput as err:
        raise BadInput(f"{path}: {err}")
    if not required and not any((m := budget.LINE.match(line)) and m.group(2).startswith("request:")
                                for line in lines):
        return None
    try:
        entries = budget.parse(lines)
    except budget.BadInput as err:
        raise BadInput(f"{path}: {err}")
    if not any(text.startswith("request:") for _, text in entries):
        if required:
            raise BadInput(f"{path} has no `request:` line: not a task journal")
        return None
    slug = os.path.basename(path)[:-3]
    written = written_items(slug, entries)
    kept = list(written)
    taken = set()
    for d in derived_items(slug, entries):
        match = next((i for i, w in enumerate(written) if i not in taken and w["source"] == "written"
                      and w["kind"] == d["kind"]
                      and d["time"] <= w["time"] <= d["time"] + MATCH_WINDOW), None)
        if match is None:
            kept.append(d)
        else:
            taken.add(match)
    return kept


def journals(args):
    found = []
    for arg in args:
        if os.path.isdir(arg):
            for name in sorted(os.listdir(arg)):
                full = os.path.join(arg, name)
                if name.endswith(".md") and not re.search(r"\.plan[^/]*\.md$", name) and os.path.isfile(full):
                    found.append((full, False))
        elif os.path.isfile(arg) and arg.endswith(".md"):
            found.append((arg, True))
        else:
            raise BadInput(f"{arg}: not a journal (`<slug>.md`) or a directory")
    return found


def tier_costs(path, now, table):
    """Add the metrics of the journal at `path` (budget.station_report) to `table` under its tier; no metrics file,
    nothing."""
    if not os.path.isfile(budget.metrics_path(path)):
        return
    _, costs, _ = budget.station_report(path, now)
    try:
        tier = budget.task_tier(path, budget.parse(budget.read_journal(path)))[0]
    except budget.BadInput:
        tier = None
    row = table.setdefault(tier or "?", {"tasks": 0, "turns": 0, "read_bytes": 0, "active": 0.0, "run": 0.0,
                                         "invocations": 0})
    row["tasks"] += 1
    for c in costs.values():
        for field in ("turns", "read_bytes", "active", "run", "invocations"):
            row[field] += c[field]


def by_tier(table):
    order = list(budget.TIERS) + ["?"]
    return [dict(tier=t, active_min=round(r["active"] / 60, 1), run_min=round(r["run"] / 60, 1),
                 **{k: r[k] for k in ("tasks", "turns", "read_bytes", "invocations")})
            for t, r in sorted(table.items(), key=lambda kv: order.index(kv[0]))]


def summarise(items, count):
    total_min = sum(i["minutes"] for i in items)
    total_calls = sum(i["calls"] for i in items)
    groups = {}
    for i in items:
        key = (i["kind"], i["file"], re.sub(r"\d+", "<n>", i["what"].lower()))
        g = groups.setdefault(key, {"kind": i["kind"], "file": i["file"], "what": i["what"], "count": 0,
                                    "minutes": 0, "calls": 0, "tasks": set(), "fix": None})
        g["count"] += 1
        g["minutes"] += i["minutes"]
        g["calls"] += i["calls"]
        g["tasks"].add(i["task"])
        g["fix"] = g["fix"] or i["fix"]
    top = sorted(groups.values(), key=lambda g: (-g["minutes"], -g["calls"], -g["count"], g["what"]))[:10]

    def by(field):
        table = {}
        for i in items:
            row = table.setdefault(i[field], [0, 0, 0])
            row[0] += 1
            row[1] += i["minutes"]
            row[2] += i["calls"]
        return sorted(table.items(), key=lambda kv: (-kv[1][1], -kv[1][0], kv[0]))

    return {"summary": f"Friction: {len(items)} items, {total_min} min, {total_calls} calls ({count} journals)",
            "by_kind": by("kind"), "by_file": by("file"),
            "top": [dict(g, tasks=sorted(g["tasks"])) for g in top],
            "written": sum(1 for i in items if i["source"] in ("written", "malformed")),
            "derived": sum(1 for i in items if i["source"] == "derived")}


def markdown(s):
    lines = [s["summary"], "",
             f"{s['written']} written as `friction:` lines, {s['derived']} derived from the journal with no "
             "`friction:` line for them.", "", "## By kind", "", "| Kind | Items | Minutes | Calls |", "|---|---|---|---|"]
    lines += [f"| {k} | {v[0]} | {v[1]} | {v[2]} |" for k, v in s["by_kind"]]
    lines += ["", "## By skill file or script", "", "| File | Items | Minutes | Calls |", "|---|---|---|---|"]
    lines += [f"| {k} | {v[0]} | {v[1]} | {v[2]} |" for k, v in s["by_file"]]
    lines += ["", "## Top 10 by cost", "", "| # | Kind | File | Item | Times | Minutes | Calls | Tasks |",
              "|---|---|---|---|---|---|---|---|"]
    for n, g in enumerate(s["top"], 1):
        what = g["what"].replace("|", "\\|") + (f" — fix: {g['fix']}".replace("|", "\\|") if g["fix"] else "")
        lines.append(f"| {n} | {g['kind']} | {g['file']} | {what} | {g['count']} | {g['minutes']} | {g['calls']} | "
                     f"{', '.join(g['tasks'])} |")
    if s.get("by_tier"):
        lines += ["", "## Per tier", "", "| Tier | Tasks | Turns | Read bytes | Active min | Run min | Invocations |",
                  "|---|---|---|---|---|---|---|"]
        lines += [f"| {r['tier']} | {r['tasks']} | {r['turns']} | {r['read_bytes']} | {r['active_min']} | "
                  f"{r['run_min']} | {r['invocations']} |" for r in s["by_tier"]]
    return "\n".join(clean(line) for line in lines) + "\n"


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    paths, since, as_json, out = [], None, False, None
    rest = list(argv)
    while rest:
        arg = rest.pop(0)
        if arg == "--since" and rest:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", rest[0]):
                raise BadInput(f"--since {rest[0]!r} is not YYYY-MM-DD")
            since = budget.when(rest.pop(0) + "T00:00Z")
        elif arg == "--json":
            as_json = True
        elif arg == "--out" and rest:
            out = rest.pop(0)
        elif arg.startswith("-"):
            raise BadInput(f"unexpected argument {arg}")
        else:
            paths.append(arg)
    if not paths:
        raise BadInput("name at least one journal or directory")
    items, count, tiers, now = [], 0, {}, datetime.now(timezone.utc)
    for path, required in journals(paths):
        found = journal_items(path, required)
        if found is None:
            continue
        count += 1
        items += [i for i in found if since is None or i["time"] >= since]
        tier_costs(path, now, tiers)
    if not count:
        raise BadInput("no task journal found")
    s = summarise(items, count)
    if tiers:
        s["by_tier"] = by_tier(tiers)
    if as_json:
        text = clean(json.dumps(deep_clean(dict(s, by_kind=dict(s["by_kind"]), by_file=dict(s["by_file"]))),
                                indent=1)) + "\n"
    else:
        text = markdown(s)
    if out:
        try:
            with open(out, "w", encoding="utf-8") as handle:
                handle.write(text)
        except OSError as err:
            raise BadInput(f"cannot write {out}: {err.strerror}")
        print(redact_sec002(SECRET.sub("[REDACTED]", f"{s['summary']} — {out}")))
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BadInput as err:
        print(f"retro.py: {err}", file=sys.stderr)
        sys.exit(2)
