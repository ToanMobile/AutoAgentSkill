"""Shared by the scripts, not run on its own: the journal's one list of line prefixes and its one entry reader.

SKILL.md, "States and the journal": every journal line is `<UTC time> <prefix>: <text>`, except the unblock step
`<UTC time> unblock[T<n>] <class> digest=<digest>: <text>`. A line that starts with neither a time stamp nor a
known prefix continues the entry above it (a request written over several lines). Every script that splits a
journal into entries uses this module, so no two scripts disagree on where an entry ends:
build_prompt.py re-exports JOURNAL_PREFIXES, JOURNAL_STAMP, JOURNAL_ENTRY, journal_entries and entry_of under
their old names; next_step.py, done_check.py, check_plan.py, check_review.py and budget.py read the same set.

Names:
  JOURNAL_PREFIXES   every prefix written `<prefix>:` (plain words, `ladder reset` with its space; regex-safe)
  UNBLOCK_STEP       the unblock step's prefix `unblock[T<n>]` (no colon right after it), as a regex
  LINE_STARTS        every line start as budget.py lists them: `<prefix>:` for each prefix, then `unblock[T`
  PREFIX_PATTERN     a regex alternation (no anchors, no group) of every known prefix, the unblock step included
  JOURNAL_STAMP      ^<time stamp><space>
  ENTRY              ^[<stamp>]<known prefix>…: group(1) the prefix, group(2) the text (the unblock step's text
                     is what follows `]`: `<class> digest=<digest>: <text>`)
  JOURNAL_ENTRY      as ENTRY, but any lower-case word (or CI) is taken as a prefix (build_prompt's old regex)
  AFTER_PATTERN      what follows a prefix: `:` and one optional space, or after `unblock[T<n>]` spaces and an
                     optional `:` (for a caller that builds its own anchored regex with PREFIX_PATTERN)
  known(prefix)      True for a prefix of the set (an `unblock[T<n>]` included)
  opens_entry(line)  the JOURNAL_ENTRY match when the raw line (not stripped) opens an entry (stamped, or a known
                     prefix), else None
  entry_of(line)     (prefix, text) of one raw line (stamp optional) or of a (prefix, text) pair; (None, line)
                     for a line that is no entry
  journal_entries(journal, with_index=False)
                     [(prefix, text)] in journal order (text stripped, continuation lines joined with "\\n");
                     with_index=True: [(line index of the entry's first line, prefix, text)], the index as
                     lines_of(journal_text) counts. A stamped line with no prefix is an entry of prefix None.
  lines_of(text)     the journal's lines, split on "\\n" only (R8, round 9): a "\\r" right before a "\\n" is dropped
                     (a CRLF file), every other character stays in its line. For a text whose only line breaks are
                     "\\n" and "\\r\\n" this is exactly `text.splitlines()`.
  read_journal(path) the journal file's text, read with newline="" (no universal-newline translation: a lone "\\r"
                     stays inside its line), or None when it cannot be read.
  LINE_BREAKS        a regex of every character str.splitlines() breaks on except "\\n" (\\r \\x0b \\x0c \\x1c-\\x1e \\x85
                     U+2028 U+2029)
  breaks_only_on_newline(text)
                     True when "\\n" is the text's only line break: len(text.splitlines()) == text.count("\\n") + 1
                     and no LINE_BREAKS character (a lone "\\r" or one before "\\n" included); `do journal` writes no
                     other text, so no reader that splits on other breaks reads a second entry out of one line.
  smuggled_prefix(line)
                     the match of a known prefix followed by `:` (or the unblock step `unblock[T<n>]`) anywhere in a
                     line, after the line start or a character that is no word character or hyphen; None otherwise.
                     `do journal` refuses a continuation line (any line of a text after its first) that holds one.

R8 (round 9): an entry opens only at column 0, with nothing but an optional time stamp before the prefix; a reader
that let any first word (`log: unblocked: N1 — …`) or indentation in front of the prefix would read a forged entry
out of a continuation line. Every reader splits on "\\n" only (lines_of, read_journal).
"""
import re

JOURNAL_PREFIXES = (
    "session", "state", "request", "preflight", "derived", "spec", "plan_round", "plan_approved", "steer",
    "snapshot", "gate", "review", "call", "vote_self", "repro", "CI", "exited", "worktree_files", "red_seen",
    "rebased", "guard_pinned", "red_signal_amended", "tmp", "reviewer_down", "reviewer_up", "root_cause",
    "narrowed", "split", "audit_rework", "gate_diagnostic", "ladder reset", "no_change", "budget_exceeded",
    "decision", "friction", "needs_human", "unblocked", "merge_verdict", "pr", "handover", "land_queue",
    "land_item", "expand_task")
# Exactly the prefixes of SKILL.md's journal table (`unblock[T#]` apart, below). build_prompt's old list also had
# `lock`, which no rule or script writes as a journal line: an unstamped `lock: …` line continues the entry above it
# (inside a request it stays the user's words). R8 (round 10): `expand_task: <slug|PR #n> — <what it expanded>`, the
# merged expand step of an expand/contract migration that drops or renames a column (static_check DATA-002).
UNBLOCK_STEP_START = "unblock[T"
UNBLOCK_STEP = re.compile(r"unblock\[T(\d+)\]")
LINE_STARTS = tuple(p + ":" for p in JOURNAL_PREFIXES) + (UNBLOCK_STEP_START,)

STAMP_PATTERN = r"\d{4}-\d{2}-\d{2}T\S*\s+"
JOURNAL_STAMP = re.compile("^" + STAMP_PATTERN)
_WORDS = "|".join(re.escape(p) for p in sorted(JOURNAL_PREFIXES, key=len, reverse=True))
PREFIX_PATTERN = r"(?:unblock\[T\d+\]|" + _WORDS + ")"
# After the prefix: `:` and one optional space; after the unblock step's `]`, spaces and an optional `:`.
AFTER_PATTERN = r"(?:(?<=\])[ \t]*:?[ \t]?|:\s?)"
ENTRY = re.compile(r"^(?:" + STAMP_PATTERN + r")?(" + PREFIX_PATTERN + r")" + AFTER_PATTERN + r"(.*)$")
JOURNAL_ENTRY = re.compile(r"^(?:" + STAMP_PATTERN + r")?(unblock\[T\d+\]|ladder reset|[a-z_]+|CI)" + AFTER_PATTERN
                           + r"(.*)$")


def known(prefix):
    """True when `prefix` (without its colon) is one of the journal table's prefixes, `unblock[T<n>]` included."""
    prefix = str(prefix or "")
    return prefix in JOURNAL_PREFIXES or UNBLOCK_STEP.fullmatch(prefix) is not None


def opens_entry(line):
    """The JOURNAL_ENTRY match of a raw line that opens an entry: stamped, or with a known prefix. None otherwise."""
    found = JOURNAL_ENTRY.match(line)
    if found and (JOURNAL_STAMP.match(line) or known(found.group(1))):
        return found
    return None


def entry_of(line):
    """(prefix, text) of one journal line: a raw line (with or without its time stamp), or a (prefix, text) pair
    as done_check.py and next_step.py keep them. (None, line) for a line that is no journal entry."""
    if isinstance(line, (tuple, list)) and len(line) == 2:
        return (str(line[0]) if line[0] is not None else None), str(line[1] or "").strip()
    found = opens_entry(str(line).strip())
    if found:
        return found.group(1), found.group(2).strip()
    return None, str(line)


# R8 (round 9): every character str.splitlines() breaks a line on, "\n" aside.
LINE_BREAKS = re.compile("[\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")
SMUGGLED_PREFIX = re.compile(r"(?<![\w-])(?:unblock\[T\d+\]|(?:" + _WORDS + r")[ \t]*:)")


def lines_of(text):
    """The journal's lines, split on LF only; a CR right before an LF (a CRLF file) is dropped. A lone CR, U+2028
    and the other characters str.splitlines() breaks on stay inside their line (R8)."""
    text = str(text or "")
    if not text:
        return []
    parts = text.split("\n")
    if parts[-1] == "":
        parts.pop()
    return [part[:-1] if part.endswith("\r") else part for part in parts]


def read_journal(path):
    """The journal file's text as stored (newline="": a lone CR is not turned into a line break), or None."""
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as handle:
            return handle.read()
    except OSError:
        return None


def breaks_only_on_newline(text):
    """True when LF is the text's only line break (R8): str.splitlines() finds no more lines than LF makes and the
    text holds no other line-break character (a CR, even one before an LF, included)."""
    text = str(text)
    return len(text.splitlines()) == text.count("\n") + 1 and not LINE_BREAKS.search(text)


def smuggled_prefix(line):
    """The match of a known prefix and its `:` (or an `unblock[T<n>]`) anywhere in `line` after its start or a
    character that is neither a word character nor a hyphen; None when there is none (R8: a continuation line)."""
    return SMUGGLED_PREFIX.search(str(line))


def journal_entries(journal, with_index=False):
    """The journal's entries in order (see the module text). `journal` is the journal text or a list of its lines.
    A line that starts with a time stamp, or with a known prefix, opens an entry; any other line continues the
    entry above it; a line before the first entry is dropped. Lines are split on "\n" only (lines_of)."""
    if isinstance(journal, str):
        text = journal
    else:
        text = "\n".join(str(x).rstrip("\n") for x in journal)
    entries = []
    for i, line in enumerate(lines_of(text)):
        found = opens_entry(line)
        if found:
            entries.append([i, found.group(1), found.group(2)])
        elif JOURNAL_STAMP.match(line):
            entries.append([i, None, line])
        elif entries:
            entries[-1][2] += "\n" + line
    if with_index:
        return [(i, prefix, body.strip()) for i, prefix, body in entries]
    return [(prefix, body.strip()) for _, prefix, body in entries]
