"""Which docs are not safe docs (plan.md section 3; gate.md, the docs fast path): one definition, shared by
check_plan.py (safe_doc) and gate_receipt.py (embedded). A safe doc is a doc (DOC_EXT) that no code or build step
embeds or runs and that no agent reads as instructions. A doc that is not safe counts as code for the tier (never
tier S) and for the docs-only rule.

Not a safe doc, besides what each caller checks itself (a locked path, a test or asset directory, its file name in a
file that is not a doc):
- every doc, when the tree builds its docs as code: an mdBook (`book.toml`) or a Docusaurus site
  (`docusaurus.config.*`), or a file that is not a doc holds a RUN_ALL_LINES line (`sphinx.ext.doctest`,
  `--markdown-docs`, `--codeblocks`, an MDX compiler such as `@mdx-js`, `nextra`, `gatsby-plugin-mdx`);
- a doc whose file name matches a file-name pattern on an EMBED_LINES line anywhere in the tree (`doctest`,
  `--doctest-glob`, `testfile(`, `include_str!`, `go:embed`, `phmdoctest`, `mdsh`, `jupytext`, `mktestdocs`, …):
  `python -m doctest docs/*.md` makes every `*.md` unsafe, by its base name;
- an agent-instruction doc (agent_doc): SKILL.md, CLAUDE.md, AGENTS.md and the other agent files, `*.rules.md`,
  `*.prompt.md`, `*.instructions.md`, a doc under an agent directory (`.claude/`, `.cursor/`, `prompts/`, …), and
  every doc in or below a directory that holds a SKILL.md (a skill's references are its instructions).

section(path, heading) is the text of one heading's section of a skill doc (a `read: <file>§<heading>` pointer).

Python 3.9; no third-party module."""
import fnmatch
import os
import posixpath
import re

DOC_EXT = (".md", ".markdown", ".rst", ".adoc")
# `git grep -E` patterns (no \b: git's regex flavour differs by platform). A line that holds one names, by its file
# names and globs, docs that a code or build step embeds or runs.
EMBED_LINES = (r"doctest|testfile\(|include_str!|include_bytes!|go:embed|phmdoctest|mdsh|jupytext|mktestdocs|"
               r"markdown-docs|codeblocks|byexample|markdown-exec|cogapp|cog -[rcI]")
# a line of a file that is not a doc that runs or compiles every doc of the tree (no file name needed)
RUN_ALL_LINES = (r"sphinx\.ext\.doctest|--markdown-docs|--codeblocks|docusaurus|@mdx-js|@next/mdx|@astrojs/mdx|"
                 r"gatsby-plugin-mdx|nextra|mkdocs-jupyter|markdown-exec|mdsh")
# files whose presence makes the tree build every doc as code
SITE_FILES = re.compile(r"(?i)^(?:book\.toml|docusaurus\.config\.(?:js|cjs|mjs|ts|cts|mts))$")
# `git grep` pathspecs that leave docs out (the RUN_ALL_LINES search reads only files that are not docs)
NOT_DOCS = tuple(f":(exclude,glob,icase)**/*{e}" for e in DOC_EXT)
# file names and patterns the token scan reads on an EMBED_LINES line (as gate_receipt.py embedded() always has)
_TOKENS = re.compile(r"[\w./*?\-]*[*?][\w./*?\-]*|[\w./\-]+\.\w+")

AGENT_DOC_NAMES = frozenset({
    "skill.md", "claude.md", "claude.local.md", "agents.md", "agent.md", "gemini.md", "grok.md", "copilot-instructions.md",
    ".cursorrules", ".windsurfrules", ".clinerules"})
AGENT_DOC_SUFFIXES = (".rules.md", ".prompt.md", ".prompt", ".instructions.md", ".chatmode.md", ".agent.md", ".mdc")
AGENT_DOC_DIRS = frozenset({
    ".claude", ".agents", ".agent", ".gemini", ".codex", ".opencode", ".grok", ".cursor", ".windsurf", ".clinerules",
    ".continue", "prompts", "instructions", "chatmodes"})


def is_doc(path):
    return str(path).lower().endswith(DOC_EXT)


def site_build(tree_paths):
    """The tree builds every doc as code: an mdBook or a Docusaurus site file anywhere in it."""
    return any(SITE_FILES.match(posixpath.basename(p)) for p in tree_paths)


def embed_patterns(hits):
    """The base-name patterns of the files that EMBED_LINES lines (git grep -h output) name."""
    return {posixpath.basename(t) for t in _TOKENS.findall(hits or "")} - {""}


def embedded_by(path, patterns):
    """The doc's base name matches one of the patterns (fnmatch, as both callers have always matched it)."""
    name = posixpath.basename(path)
    return any(fnmatch.fnmatch(name, p) for p in patterns if p)


def skill_dirs(paths):
    """The directories (lower case, "" for the root) that hold a SKILL.md, of any case."""
    return {posixpath.dirname(p).lower() for p in paths if posixpath.basename(p).lower() == "skill.md"}


def agent_doc(path, dirs=()):
    """An agent reads this doc as instructions: an agent file by name or suffix, a doc under an agent directory, or a
    doc in or below a directory of `dirs` (skill_dirs of the base, the head and the planned files)."""
    lower = str(path).lower()
    name, parts = posixpath.basename(lower), lower.split("/")[:-1]
    if name in AGENT_DOC_NAMES or name.endswith(AGENT_DOC_SUFFIXES):
        return True
    if any(part in AGENT_DOC_DIRS for part in parts):
        return True
    return any(d == "" or lower.startswith(d + "/") for d in dirs)


def not_safe(path, tree_paths, embed_hits, run_all_hit, planned=()):
    """Why the doc is not a safe doc by the rules of this module, or None. `tree_paths`: the files of the tree;
    `embed_hits`: `git grep -h -I -E EMBED_LINES <rev> --` output; `run_all_hit`: whether `git grep -l -I -E
    RUN_ALL_LINES <rev> -- . <NOT_DOCS>` found a file; `planned`: other paths of the change (a planned SKILL.md)."""
    if site_build(tree_paths):
        return "the tree builds every doc as code (book.toml or docusaurus.config.*)"
    if run_all_hit:
        return "a file that is not a doc runs or compiles every doc (doctest, MDX, …)"
    if embedded_by(path, embed_patterns(embed_hits)):
        return "a code or build step embeds or runs it"
    if agent_doc(path, skill_dirs(list(tree_paths) + list(planned))):
        return "an agent reads it as instructions"
    return None


SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.*?)[ \t#]*$")
_FENCE = re.compile(r"^[ \t]*(```|~~~)")


def section(path, heading):
    """The text of the section `heading` names in the Markdown file `path` (relative to the skill directory unless
    absolute): its heading line through the line before the next heading of the same or a higher level, outside
    fenced code. `heading` is the title as written (leading `#`s and a `§` ignored), or a number `N` naming the
    one heading titled `N. …`. LookupError when the file cannot be read, or no heading or more than one matches."""
    full = path if os.path.isabs(path) else os.path.join(SKILL_DIR, path)
    try:
        with open(full, encoding="utf-8") as handle:
            lines = handle.read().split("\n")
    except OSError as err:
        raise LookupError(f"{path}: cannot read it ({err.strerror})")
    want = heading.strip().lstrip("#§").strip()
    number = re.fullmatch(r"(\d+)\.?", want)
    heads, fenced = [], False
    for i, line in enumerate(lines):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        found = None if fenced else _HEADING.match(line)
        if found:
            heads.append((i, len(found.group(1)), found.group(2)))
    hits = [(i, level) for i, level, title in heads
            if title == want or (number and re.match(rf"{number.group(1)}\.\s", title))]
    if len(hits) != 1:
        raise LookupError(f"{path}: {'no' if not hits else len(hits)} heading{'' if len(hits) == 1 else 's'} "
                          f"match {heading!r}")
    start, level = hits[0]
    end = next((i for i, other, _ in heads if i > start and other <= level), len(lines))
    return "\n".join(lines[start:end]).rstrip("\n") + "\n"
