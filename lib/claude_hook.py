#!/usr/bin/env python3
"""Add or remove the AutoAgentSkill UserPromptSubmit reminder in a Claude Code settings file.

Usage: claude_hook.py <settings file> <add|remove> <marker>
Every other key and hook in the file is kept as it is.
"""
import json, os, sys
path, mode, mark = sys.argv[1:4]
reminder = ("[" + mark + "] Nếu prompt này yêu cầu THAY ĐỔI CODE (thêm tính năng, sửa lỗi, refactor, đổi cấu hình): "
            "làm theo skill auto-agent-skill, đọc SKILL.md của nó trước khi sửa file đầu tiên. "
            "Nếu chỉ hỏi, đọc hay giải thích code thì bỏ qua dòng này.")
command = "printf '%s\\n' '" + reminder + "'"
data = {}
if os.path.exists(path):
    raw = open(path, encoding="utf-8").read()
    if raw.strip():
        try:
            data = json.loads(raw)
        except ValueError as err:
            sys.exit(f"error: {path} is not valid JSON ({err}); hook not changed")
if not isinstance(data, dict):
    sys.exit(f"error: {path} is not a JSON object; hook not changed")
hooks = data.get("hooks") if isinstance(data.get("hooks"), dict) else {}
groups = hooks.get("UserPromptSubmit") if isinstance(hooks.get("UserPromptSubmit"), list) else []
kept = []
for group in groups:
    inner = [h for h in group.get("hooks", []) if mark not in str(h.get("command", ""))] if isinstance(group, dict) else None
    if inner is None:
        kept.append(group)
    elif inner:
        kept.append({**group, "hooks": inner})
if mode == "add":
    kept.append({"hooks": [{"type": "command", "command": command}]})
if kept:
    hooks["UserPromptSubmit"] = kept
else:
    hooks.pop("UserPromptSubmit", None)
if hooks:
    data["hooks"] = hooks
else:
    data.pop("hooks", None)
if mode == "remove" and not os.path.exists(path):
    sys.exit(0)
os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
open(path, "w", encoding="utf-8").write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
