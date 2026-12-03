#!/usr/bin/env python3
"""Add, refresh or remove the marked AutoAgentSkill rule block in an instruction file.

Usage: rule_block.py <file> <add|remove> <begin marker> <end marker> <skill path>
"""
import os, re, sys
path, mode, begin, end, skill_path = sys.argv[1:6]
block = f"""{begin}
## AutoAgentSkill

Every request here that changes code (a feature, a bug fix, a refactor, a configuration change) follows the `auto-agent-skill` skill: read `{skill_path}/SKILL.md` before you edit the first file and go through every station it describes. Skip this when the user only asks a question, asks you to read or explain code, or says "quick fix, no process".
{end}
"""
text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
pattern = re.compile(re.escape(begin) + r".*?" + re.escape(end) + r"\n?", re.S)
stripped = pattern.sub("", text)
if mode == "remove":
    if not stripped.strip():
        # The file held nothing but our block: it was ours, so it goes.
        if os.path.exists(path) and pattern.search(text):
            os.remove(path)
        sys.exit(0)
    new = stripped.rstrip("\n") + "\n"
else:
    new = (stripped.rstrip("\n") + "\n\n" if stripped.strip() else "") + block
if new != text:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    open(path, "w", encoding="utf-8").write(new)
