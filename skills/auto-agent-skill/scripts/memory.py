#!/usr/bin/env python3
"""Repo memory: pick the lines relevant to a task, add a line, merge a shared file, reinforce one, age the file.

Line format (one memory per line):
    - [<kind>:<key> | scope=<glob> | conf=<0-100> | <YYYY-MM-DD>] <text>

  memory.py select <memory.md> --scope PATH [PATH...] [--scope PATH...]... [--spec FILE] [--today YYYY-MM-DD]
      Print the 6 best lines for a task with those scope paths (`--scope a b`
      and `--scope a --scope b` are the same).
      Weight: exact or prefix match 3, glob match 2, `**` 1.
      Score = conf * weight + 5 * (spec keywords of 4+ letters found in the line, at most 4).
      Lines with effective conf < 40 or older than 90 days are ignored.

      A line loses 3 conf per 14 days without an update; that effective value
      is what is compared. Lines of kind `convention` are the user's and never age.

  memory.py add <memory.md> --key KIND:KEY --scope GLOB --conf N --text TEXT [--pending SLUG] [--today YYYY-MM-DD]
      Append one line stamped with today's date. A line with the same key is
      replaced (conf is not added up). Refused (exit 2): kind `convention`
      (only the user writes those), text over 512 bytes or with a line break,
      text that holds a credential (the list of _secrets.py, the same as the
      gate's SEC-001 and build_prompt.py's), or a secret-like name given a
      value (the gate's SEC-002 rule, `_secrets.sec_002`, in its quoted form
      and in its unquoted form anywhere in the text: `password=hunter22`,
      `api_key: abcd1234`).
      With --pending SLUG the line is stored as `pending:SLUG:KIND:KEY`: it
      belongs to a task whose change is not on the base yet, and `select`
      never returns it.

  memory.py merge <memory.md> --from FILE [--today YYYY-MM-DD]
      Add the memory lines of FILE (for example piece 10 of another task's
      evidence branch) that pass every check of `add`, plus: not `pending`
      (its change may not have landed), not `convention`, a date not after
      today, a key not seen earlier in FILE. A line whose key the local file
      already holds is kept local, never overwritten. Each merged line keeps
      its own conf and date. A refused line is named by its line number,
      never its text. Exit 2 when FILE cannot be read or any line was refused
      (the others are merged).

  memory.py promote <memory.md> --slug SLUG [--today YYYY-MM-DD]
      The task's change is on the base: turn each `pending:SLUG:KIND:KEY`
      line into `KIND:KEY` (replacing an older line with that key) and stamp
      today's date.

  memory.py drop <memory.md> --slug SLUG
      The task's pull request was closed without a merge: delete its pending lines.

  memory.py reinforce <memory.md> --key KIND:KEY [--today YYYY-MM-DD]
      Add 5 conf (capped at 100) to that line and stamp today's date.
      Use only for a line that this task's gate or review confirmed, and only
      once the task's change is on the base.

  memory.py prune <memory.md> [--today YYYY-MM-DD]
      Drop lines whose effective conf is under 20 or that are older than 90
      days, keep the 200 strongest. `convention` lines are always kept and do
      not count against the 200. Stored conf is not rewritten, so running
      prune twice changes nothing more.

Exit codes: 0 done, 1 usage error or key not found, 2 the line was refused
(merge: a line, or FILE), or a file cannot be read or written, or the memory
file has a line whose date is not a real date (nothing is changed).
"""
import argparse
import datetime
import fnmatch
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _secrets  # noqa: E402
from _secrets import has_credential  # noqa: E402

try:        # the one copy of the free-text SEC-002 rule (G2, _secrets.py): quoted and unquoted values anywhere
    from _secrets import has_secret_value, secret_spans  # noqa: E402,F401  (retro.py imports them from here too)
except ImportError:     # an older _secrets.py: the same rule, kept here only until it has them
    BARE_SECRET = re.compile(r"(?i)(?<![\w.-])(?P<key>[\w.-]*?" + _secrets.SECRET_WORD + r"[\w.-]*)[\"']?[ \t]*"
                             r"(?:=>|[:=])[ \t]*(?P<val>[^\s'\"`,;]{4,})")

    def secret_spans(text):
        """The (start, end) of every value a secret-like name is given in `text`: SEC-002's quoted form
        (`_secrets.sec_002`) and its unquoted form anywhere. Placeholders (`${X}`, `<token>`) are not values."""
        spans = []
        for m in _secrets.SEC_002.finditer(text):
            group = "dq" if m.group("dq") is not None else "sq"
            if _secrets.secret_name(m.group("key")) and _secrets.sec_002("", m.group(0)):
                spans.append(m.span(group))
        for m in BARE_SECRET.finditer(text):
            raw = m.group("val")
            value = raw.rstrip(".)]}")
            if any(v == "[REDACTED]" or v.lower() in _secrets.BARE_NOT_VALUE
                   or _secrets.SEC_002_PLACEHOLDER.fullmatch(v) for v in (raw, value)):
                continue
            if _secrets.secret_name(m.group("key")) and len(value) >= 4:
                spans.append((m.start("val"), m.start("val") + len(value)))
        return sorted(set(spans))

    def has_secret_value(text):
        return _secrets.sec_002("", text) or bool(secret_spans(text))

LINE = re.compile(r"^- \[(?P<key>[^|\]]+?)\s*\|\s*scope=(?P<scope>[^|\]]+?)\s*\|\s*conf=(?P<conf>\d+)\s*\|\s*(?P<date>\d{4}-\d{2}-\d{2})\]\s*(?P<text>.*)$")

def is_convention(item):
    return item["key"].strip().split(":", 1)[0] == "convention"


def is_pending(item):
    return item["key"].strip().startswith("pending:")


def load(path):
    entries, other = [], []
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except FileNotFoundError:
        return entries, other
    for number, line in enumerate(lines, 1):
        match = LINE.match(line)
        if match:
            item = match.groupdict()
            item["conf"] = int(item["conf"])
            try:
                item["date"] = datetime.date.fromisoformat(item["date"])
            except ValueError:
                raise ValueError(f"{path} line {number}: {item['date']} is not a date; fix or delete that line")
            entries.append(item)
        elif line.strip():
            other.append(line)
    return entries, other


def render(item):
    return f"- [{item['key']} | scope={item['scope']} | conf={item['conf']} | {item['date'].isoformat()}] {item['text']}"


def save(path, other, entries):
    """Write through a temporary file so an interrupted run never leaves half a memory file."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write("\n".join(other + [render(item) for item in entries]) + "\n")
    os.replace(tmp, path)


def effective(item, now):
    """(conf after ageing, age in days); a user's convention never ages."""
    if is_convention(item):
        return item["conf"], 0
    age = (now - item["date"]).days
    return item["conf"] - 3 * (age // 14), age


def weight(scope, paths):
    best = 0
    for path in paths:
        path = os.path.normpath(path.strip()).replace(os.sep, "/").strip("/")
        if path in ("", "."):
            best = max(best, 1)      # the whole repo: every line is in scope, at the lowest weight
            continue
        stem = scope.rstrip("*").rstrip("/")
        if scope == "**":
            best = max(best, 1)
        elif stem and (path == stem or path.startswith(stem + "/") or stem.startswith(path + "/")):
            best = max(best, 3)
        elif fnmatch.fnmatchcase(path, scope) or fnmatch.fnmatchcase(path + "/x", scope):
            best = max(best, 2)
    return best


def cmd_select(args):
    if not os.path.exists(args.memory):
        print("memory: no memory file yet; 0 line(s) selected")
        return 0
    entries, _ = load(args.memory)
    words = set()
    if args.spec:
        words = {w.lower() for w in re.findall(r"\w{4,}", open(args.spec, encoding="utf-8").read())}
    scored = []
    for item in entries:
        if is_pending(item):
            continue
        conf, age = effective(item, args.today)
        if conf < 40 or age > 90:
            continue
        w = weight(item["scope"], args.scope)
        if not w:
            continue
        hits = len({x.lower() for x in re.findall(r"\w{4,}", item["text"])} & words)
        scored.append((conf * w + 5 * min(hits, 4), item))
    scored.sort(key=lambda pair: (-pair[0], pair[1]["key"]))
    for score, item in scored[:6]:
        print(f"{score:>4}  {render(item)}")
    print(f"memory: {min(len(scored), 6)} of {len(entries)} line(s) selected")
    return 0


def add_problem(key, scope, conf, text, pending=None):
    """Why `add` refuses this line, or None."""
    if not re.fullmatch(r"[A-Za-z_]+:[^|\]\s]+", key):
        return "the key must look like kind:key, without spaces, `|` or `]`"
    if key.split(":", 1)[0] == "convention":
        return "only the user writes `convention` lines"
    if key.split(":", 1)[0] == "pending":
        return "`pending` is not a kind; pass --pending SLUG"
    if pending is not None and not re.fullmatch(r"[A-Za-z0-9._-]+", pending):
        return "the slug may hold only letters, digits, `.`, `_` and `-`"
    if "|" in scope or "]" in scope or not scope.strip():
        return "the scope must be one glob without `|` or `]`"
    if not 0 <= conf <= 100:
        return "conf must be between 0 and 100"
    if "\n" in text or "\r" in text or not text.strip():
        return "the text must be one non-empty line"
    if len(text.encode("utf-8")) > 512:
        return "the text is over 512 bytes"
    if has_credential(text) or has_credential(key) or has_credential(scope):
        return "the line looks like it holds a credential"
    if has_secret_value(text) or has_secret_value(key) or has_secret_value(scope):
        return "the line gives a secret-like name a value (SEC-002)"
    return None


def cmd_add(args):
    key = args.key.strip()
    problem = add_problem(key, args.scope, args.conf, args.text, args.pending)
    if problem:
        print(f"memory: refused — {problem}", file=sys.stderr)
        return 2
    if args.pending is not None:
        key = f"pending:{args.pending}:{key}"
    entries, other = load(args.memory)
    replaced = any(item["key"].strip() == key for item in entries)
    entries = [item for item in entries if item["key"].strip() != key]
    entries.append({"key": key, "scope": args.scope.strip(), "conf": args.conf, "date": args.today, "text": args.text.strip()})
    save(args.memory, other, entries)
    print(f"memory: {'replaced' if replaced else 'added'} {key}")
    return 0


def cmd_merge(args):
    try:
        with open(args.source, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except (OSError, UnicodeDecodeError) as err:
        print(f"memory: refused — cannot read {args.source}: {getattr(err, 'strerror', None) or err}", file=sys.stderr)
        return 2
    entries, other = load(args.memory)
    local = {item["key"].strip() for item in entries}
    seen, merged, kept, refused = set(), 0, 0, []
    for number, line in enumerate(lines, 1):
        match = LINE.match(line)
        if not match:
            if line.lstrip().startswith("- ["):
                refused.append((number, "not in the memory line format"))
            continue
        item = match.groupdict()
        key, item["conf"] = item["key"].strip(), int(item["conf"])
        try:
            item["date"] = datetime.date.fromisoformat(item["date"])
        except ValueError:
            refused.append((number, "not a date"))
            continue
        problem = add_problem(key, item["scope"], item["conf"], item["text"])
        if problem is None and item["date"] > args.today:
            problem = "dated after today"
        if problem is None and key in seen:
            problem = "a key seen earlier in the file"
        seen.add(key)
        if problem:
            refused.append((number, problem))
        elif key in local:
            kept += 1
        else:
            entries.append({"key": key, "scope": item["scope"].strip(), "conf": item["conf"], "date": item["date"],
                            "text": item["text"].strip()})
            local.add(key)
            merged += 1
    if merged:
        save(args.memory, other, entries)
    for number, problem in refused:
        print(f"memory: refused line {number} of {args.source} — {problem}", file=sys.stderr)
    print(f"memory: merged {merged} · kept local {kept} · refused {len(refused)}")
    return 2 if refused else 0


def cmd_reinforce(args):
    if not os.path.exists(args.memory):
        print(f"memory: no memory file at {args.memory}", file=sys.stderr)
        return 1
    entries, other = load(args.memory)
    found = False
    for item in entries:
        if item["key"].strip() == args.key.strip():
            item["conf"] = min(100, item["conf"] + 5)
            item["date"] = args.today
            found = True
    if not found:
        print(f"memory: no line with key {args.key}", file=sys.stderr)
        return 1
    save(args.memory, other, entries)
    print(f"memory: reinforced {args.key}")
    return 0


def cmd_promote(args):
    entries, other = load(args.memory)
    prefix = f"pending:{args.slug}:"
    mine = [item for item in entries if item["key"].strip().startswith(prefix)]
    if mine:
        final = {item["key"].strip()[len(prefix):] for item in mine}
        entries = [item for item in entries if item["key"].strip() not in final]
        for item in entries:
            if item["key"].strip().startswith(prefix):
                item["key"] = item["key"].strip()[len(prefix):]
                item["date"] = args.today
        save(args.memory, other, entries)
    print(f"memory: promoted {len(mine)} line(s) of {args.slug}")
    return 0


def cmd_drop(args):
    entries, other = load(args.memory)
    prefix = f"pending:{args.slug}:"
    kept = [item for item in entries if not item["key"].strip().startswith(prefix)]
    if len(kept) != len(entries):
        save(args.memory, other, kept)
    print(f"memory: dropped {len(entries) - len(kept)} pending line(s) of {args.slug}")
    return 0


def cmd_prune(args):
    if not os.path.exists(args.memory):
        print("memory: no memory file yet; nothing to prune")
        return 0
    entries, other = load(args.memory)
    conventions = [item for item in entries if is_convention(item)]
    kept = []
    for item in entries:
        if is_convention(item):
            continue
        conf, age = effective(item, args.today)
        if conf >= 20 and age <= 90:
            kept.append((conf, item))
    kept.sort(key=lambda pair: -pair[0])
    kept = conventions + [item for _, item in kept[:200]]
    save(args.memory, other, kept)
    print(f"memory: kept {len(kept)} of {len(entries)} line(s)")
    return 0


def main(argv):
    parser = argparse.ArgumentParser(prog="memory.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(name, func):
        p = sub.add_parser(name)
        p.add_argument("memory", help="path of the memory file, e.g. $ROOT/.aas/memory.md")
        p.add_argument("--today", type=datetime.date.fromisoformat, default=datetime.date.today(), help="YYYY-MM-DD (for tests)")
        p.set_defaults(func=func)
        return p

    p = common("select", cmd_select)
    p.add_argument("--scope", nargs="+", action="extend", required=True, metavar="PATH",
                   help="the scope paths of the task: `--scope a b` or `--scope a --scope b`")
    p.add_argument("--spec", help="a file holding the request and the spec, for keyword matching")
    p = common("add", cmd_add)
    p.add_argument("--key", required=True)
    p.add_argument("--scope", required=True)
    p.add_argument("--conf", type=int, required=True)
    p.add_argument("--text", required=True)
    p.add_argument("--pending", metavar="SLUG", help="store the line as pending for this task until its change is on the base")
    p = common("merge", cmd_merge)
    p.add_argument("--from", dest="source", required=True, metavar="FILE",
                   help="a memory file to merge, e.g. piece 10 of another task's evidence branch")
    for name, func in (("promote", cmd_promote), ("drop", cmd_drop)):
        p = common(name, func)
        p.add_argument("--slug", required=True)
    p = common("reinforce", cmd_reinforce)
    p.add_argument("--key", required=True)
    common("prune", cmd_prune)
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 0 if stop.code == 0 else 1
    try:
        return args.func(args)
    except (OSError, ValueError) as err:   # UnicodeDecodeError is a ValueError
        where = f"{err.filename}: {err.strerror}" if isinstance(err, OSError) and err.filename else str(err)
        print(f"memory: refused — {where}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
