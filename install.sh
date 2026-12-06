#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="${AAS_HOME:-$HOME/.aas}"
BIN_PATH="$HOME/.local/bin/aas"
LINK_SKILL=0
UNINSTALL=0
for arg in "$@"; do
  case "$arg" in
    --link-skill) LINK_SKILL=1 ;;
    --uninstall) UNINSTALL=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

SKILL_LINKS=(
  "$HOME/.agents/skills/aas"
  "$HOME/.claude/skills/aas"
  "$HOME/.codex/skills/aas"
  "$HOME/.gemini/antigravity/skills/aas"
  "$HOME/.config/opencode/skills/aas"
  "$HOME/.grok/skills/aas"
)
RULE_FILES=(
  "$HOME/.claude/CLAUDE.md"
  "$HOME/.gemini/GEMINI.md"
  "$HOME/.codex/AGENTS.md"
  "$HOME/.grok/GROK.md"
)

sync_rules() {
  python3 - "$1" "${RULE_FILES[@]}" <<'PY'
import re, sys
from pathlib import Path
mode = sys.argv[1]
block = (
    "<!-- aas-auto:start -->\n## Auto-Activate Skill `aas` (Global)\n"
    "- Read `~/.aas/skills/aas/SKILL.md` before code changes.\n"
    "- Work in `aas wt new <slug>`; verify via `aas verify --base <sha>`.\n"
    "<!-- aas-auto:end -->"
)
pat = re.compile(r"<!-- aas-auto:start -->[\s\S]*?<!-- aas-auto:end -->\n?")
for raw in sys.argv[2:]:
    p = Path(raw)
    if not p.exists() and mode == "remove":
        continue
    target = p.resolve() if p.is_symlink() else p
    target.parent.mkdir(parents=True, exist_ok=True)
    text = target.read_text(encoding="utf-8") if target.exists() else ""
    cleaned = pat.sub("", text).rstrip()
    out = (cleaned + ("\n\n" if cleaned else "") + block + "\n") if mode == "add" else (cleaned + ("\n" if cleaned else ""))
    target.write_text(out, encoding="utf-8")
PY
}

if [[ "$UNINSTALL" -eq 1 ]]; then
  rm -f "$BIN_PATH"
  for lnk in "${SKILL_LINKS[@]}"; do [[ -L "$lnk" ]] && rm -f "$lnk"; done
  sync_rules remove
  [[ -d "$INSTALL_DIR/aas" ]] && chmod -R u+w "$INSTALL_DIR/aas"
  rm -rf "$INSTALL_DIR/aas" "$INSTALL_DIR/skills"
  echo "Uninstalled AAS core (kept $INSTALL_DIR/repos and CLAUDE.md symlinks intact)."
  exit 0
fi

mkdir -p "$INSTALL_DIR" "$INSTALL_DIR/repos" "$INSTALL_DIR/state" "$(dirname "$BIN_PATH")"
[[ -d "$INSTALL_DIR/aas" ]] && chmod -R u+w "$INSTALL_DIR/aas"
rm -rf "$INSTALL_DIR/aas" "$INSTALL_DIR/skills"
cp -R "$SRC_DIR/aas" "$SRC_DIR/skills" "$SRC_DIR/VERSION" "$INSTALL_DIR/"
rm -rf "$INSTALL_DIR/aas/__pycache__" && chmod -R a-w "$INSTALL_DIR/aas"
cat > "$BIN_PATH" <<'SH'
#!/usr/bin/env bash
exec python3 -I -B -c 'import os,runpy,sys;sys.path.insert(0,os.path.realpath(sys.argv[1]));sys.argv=["aas",*sys.argv[2:]];runpy.run_module("aas.verify",run_name="__main__")' "${AAS_HOME:-$HOME/.aas}" "$@"
SH
chmod +x "$BIN_PATH"
if [[ "$LINK_SKILL" -eq 1 ]]; then
  for lnk in "${SKILL_LINKS[@]}"; do
    mkdir -p "$(dirname "$lnk")"
    [[ -d "$lnk" && ! -L "$lnk" ]] && continue
    ln -sfn "$INSTALL_DIR/skills/aas" "$lnk"
  done
  sync_rules add
fi
echo "Installed AAS v$(cat "$SRC_DIR/VERSION") -> $INSTALL_DIR ($BIN_PATH)"
