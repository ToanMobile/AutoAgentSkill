#!/usr/bin/env bash
# AutoAgentSkill installer: copies the auto-agent-skill skill into a repository
# (or into the user-level skill folders) so Claude Code, Grok CLI and
# Antigravity CLI all load the same copy. Safe to re-run.
set -euo pipefail

NAME="auto-agent-skill"
SRC_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$SRC_ROOT/skills/$NAME"
STAMP=".aas-install"
MARK_BEGIN="<!-- auto-agent-skill:begin -->"
MARK_END="<!-- auto-agent-skill:end -->"
HOOK_MARK="auto-agent-skill-reminder"

REPO="" GLOBAL=0 LINK=0 ACTIVATE=0 FORCE=0 UNINSTALL=0 DRY=0 HOSTS="claude,agents,agent"

usage() {
  cat <<'EOF'
Usage: install.sh [options]

  (no option)        install into the git repository of the current directory
  --repo <path>      install into that repository instead
  --global           install into the user-level skill folders instead of a repo
  --host <list>      repo folders to write, comma-separated: claude, agents, agent
                     (default: claude,agents,agent)
  --link             symlink to this checkout instead of copying (stays in sync)
  --activate         also add the always-on rule to CLAUDE.md / AGENTS.md / GEMINI.md
                     and a Claude Code UserPromptSubmit reminder hook
  --uninstall        remove what this installer added
  --force            overwrite or remove a copy that was edited locally
  --dry-run          print what would happen, change nothing
  -h, --help         this text

Exit codes: 0 ok, 1 usage or environment error, 3 a locally edited copy was left alone.
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --repo) [ $# -ge 2 ] || { echo "error: --repo needs a path" >&2; exit 1; }; REPO="$2"; shift 2 ;;
    --host) [ $# -ge 2 ] || { echo "error: --host needs a list" >&2; exit 1; }; HOSTS="$2"; shift 2 ;;
    --global) GLOBAL=1; shift ;;
    --link) LINK=1; shift ;;
    --activate) ACTIVATE=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    --force) FORCE=1; shift ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "error: unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
done

[ -f "$SRC/SKILL.md" ] || { echo "error: skill source not found at $SRC" >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "error: python3 is required" >&2; exit 1; }

say() { printf '%s\n' "$*"; }
run() { if [ "$DRY" = 1 ]; then say "  (dry-run) $*"; else "$@"; fi; }

# Content hash of a skill folder, ignoring the install stamp.
tree_hash() {
  ( cd "$1" && find . -type f ! -name "$STAMP" ! -name '.DS_Store' ! -name '*.pyc' ! -path '*/__pycache__/*' -print0 | LC_ALL=C sort -z \
      | xargs -0 shasum -a 256 | shasum -a 256 | cut -d' ' -f1 )
}

SKIPPED=0

install_one() {
  local dest="$1" want have stamp
  want="$(tree_hash "$SRC")"
  if [ -L "$dest" ]; then
    if [ "$LINK" = 1 ] && [ "$(readlink "$dest")" = "$SRC" ]; then say "= $dest (link, up to date)"; return; fi
    run rm "$dest"
  elif [ -d "$dest" ]; then
    have="$(tree_hash "$dest")"
    stamp="$(cat "$dest/$STAMP" 2>/dev/null || true)"
    if [ "$LINK" = 0 ] && [ "$have" = "$want" ]; then say "= $dest (up to date)"; return; fi
    if [ "$have" != "$stamp" ] && [ "$FORCE" = 0 ]; then
      say "! $dest was edited locally; left alone (use --force to overwrite)"; SKIPPED=1; return
    fi
    run rm -rf "$dest"
  elif [ -e "$dest" ]; then
    say "! $dest exists and is not a folder; left alone"; SKIPPED=1; return
  fi
  run mkdir -p "$(dirname "$dest")"
  if [ "$LINK" = 1 ]; then
    run ln -s "$SRC" "$dest"; say "+ $dest -> $SRC"
  else
    run cp -R "$SRC" "$dest"
    # Caches and Finder files are not part of the skill.
    [ "$DRY" = 1 ] || { find "$dest" -type d -name '__pycache__' -prune -exec rm -rf {} + ; find "$dest" -type f \( -name '.DS_Store' -o -name '*.pyc' \) -delete; }
    [ "$DRY" = 1 ] || printf '%s\n' "$want" > "$dest/$STAMP"
    say "+ $dest"
  fi
}

uninstall_one() {
  local dest="$1" have stamp
  if [ -L "$dest" ]; then run rm "$dest"; say "- $dest"; return; fi
  [ -d "$dest" ] || return 0
  have="$(tree_hash "$dest")"; stamp="$(cat "$dest/$STAMP" 2>/dev/null || true)"
  if [ "$have" != "$stamp" ] && [ "$FORCE" = 0 ]; then
    say "! $dest was edited locally; left alone (use --force to remove)"; SKIPPED=1; return
  fi
  run rm -rf "$dest"; say "- $dest"
  # Drop the folders this installer created, if nothing else lives in them.
  [ "$DRY" = 1 ] || { rmdir "$(dirname "$dest")" 2>/dev/null && rmdir "$(dirname "$(dirname "$dest")")" 2>/dev/null; } || true
}

# Add, refresh or remove the marked rule block in one instruction file.
rule_block() {
  local file="$1" mode="$2" skill_path="$3"
  [ "$DRY" = 1 ] && { say "  (dry-run) $mode rule block in $file"; return; }
  python3 "$SRC_ROOT/lib/rule_block.py" "$file" "$mode" "$MARK_BEGIN" "$MARK_END" "$skill_path"
  say "$( [ "$mode" = remove ] && echo '-' || echo '+' ) rule block: $file"
}

# Add or remove the Claude Code UserPromptSubmit reminder in a settings.json.
claude_hook() {
  local file="$1" mode="$2"
  [ "$DRY" = 1 ] && { say "  (dry-run) $mode reminder hook in $file"; return; }
  python3 "$SRC_ROOT/lib/claude_hook.py" "$file" "$mode" "$HOOK_MARK"
  say "$( [ "$mode" = remove ] && echo '-' || echo '+' ) reminder hook: $file"
}

DESTS=() RULE_FILES=() HOOK_FILE="" SKILL_HINT=""

if [ "$GLOBAL" = 1 ]; then
  [ -z "$REPO" ] || { echo "error: use either --global or --repo" >&2; exit 1; }
  CLAUDE_HOME="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
  DESTS+=("$CLAUDE_HOME/skills/$NAME")
  [ "$CLAUDE_HOME" = "$HOME/.claude" ] || [ ! -d "$HOME/.claude" ] || DESTS+=("$HOME/.claude/skills/$NAME")
  DESTS+=("$HOME/.agents/skills/$NAME")
  [ ! -d "$HOME/.gemini" ] || DESTS+=("$HOME/.gemini/config/skills/$NAME")
  RULE_FILES+=("$CLAUDE_HOME/CLAUDE.md")
  [ ! -d "$HOME/.gemini" ] || RULE_FILES+=("$HOME/.gemini/GEMINI.md")
  HOOK_FILE="$CLAUDE_HOME/settings.json"
  SKILL_HINT="~/.agents/skills/$NAME"
  say "Target: user-level skill folders"
else
  REPO="${REPO:-$PWD}"
  ROOT="$(git -C "$REPO" rev-parse --show-toplevel 2>/dev/null)" || { echo "error: $REPO is not inside a git repository" >&2; exit 1; }
  IFS=',' read -r -a HOST_LIST <<< "$HOSTS"
  for host in "${HOST_LIST[@]}"; do
    case "$host" in
      claude) DESTS+=("$ROOT/.claude/skills/$NAME") ;;
      agents) DESTS+=("$ROOT/.agents/skills/$NAME") ;;
      agent)  DESTS+=("$ROOT/.agent/skills/$NAME") ;;
      *) echo "error: unknown host '$host' (use claude, agents, agent)" >&2; exit 1 ;;
    esac
  done
  RULE_FILES+=("$ROOT/CLAUDE.md" "$ROOT/AGENTS.md")
  [ ! -f "$ROOT/GEMINI.md" ] || RULE_FILES+=("$ROOT/GEMINI.md")
  HOOK_FILE="$ROOT/.claude/settings.json"
  SKILL_HINT=".agents/skills/$NAME"
  case ",$HOSTS," in *,agents,*) ;; *) SKILL_HINT="${DESTS[0]#"$ROOT"/}" ;; esac
  say "Target: $ROOT"
fi

if [ "$UNINSTALL" = 1 ]; then
  for dest in "${DESTS[@]}"; do uninstall_one "$dest"; done
  for file in "${RULE_FILES[@]}"; do [ ! -f "$file" ] || rule_block "$file" remove "$SKILL_HINT"; done
  [ ! -f "$HOOK_FILE" ] || claude_hook "$HOOK_FILE" remove
else
  for dest in "${DESTS[@]}"; do install_one "$dest"; done
  if [ "$ACTIVATE" = 1 ]; then
    for file in "${RULE_FILES[@]}"; do rule_block "$file" add "$SKILL_HINT"; done
    claude_hook "$HOOK_FILE" add
  fi
fi

if [ "$SKIPPED" = 1 ]; then exit 3; fi
say "Done. Version $(cat "$SRC_ROOT/VERSION" 2>/dev/null || echo unknown)."
