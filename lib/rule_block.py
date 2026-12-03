#!/usr/bin/env python3
"""Add, refresh or remove the marked AutoAgentSkill rule block in an instruction file.

Usage: rule_block.py <file> <add|remove> <begin marker> <end marker> <skill path>
"""
import os, re, sys
path, mode, begin, end, skill_path = sys.argv[1:6]
block = f"""{begin}
## AutoAgentSkill

Mọi yêu cầu thay đổi code ở đây (thêm tính năng, sửa lỗi, refactor, đổi cấu hình) đi theo skill `auto-agent-skill`: đọc `{skill_path}/SKILL.md` trước khi sửa file đầu tiên và làm đủ các trạm của nó. Bỏ qua khi người dùng chỉ hỏi, nhờ đọc hay giải thích code, hoặc nói rõ "sửa nhanh, không cần quy trình".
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
