#!/usr/bin/env bash
# AutoAgentSkill installer: copies the auto-agent-skill skill into a repository
# (or into the user-level skill folders) so Claude Code, Grok CLI and
# Antigravity CLI all load the same copy. Running it again updates what an
# earlier run installed and never overwrites a copy that was edited by hand.
set -euo pipefail

NAME="auto-agent-skill"
ARGS=("$@")
SRC_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$SRC_ROOT/skills/$NAME"
STAMP=".aas-install"
MARK_BEGIN="<!-- auto-agent-skill:begin -->"
MARK_END="<!-- auto-agent-skill:end -->"
HOOK_MARK="auto-agent-skill-reminder"

REPO="" GLOBAL=0 LINK=0 ACTIVATE="" PULL=1 FORCE=0 UNINSTALL=0 DRY=0 HOSTS="claude,agents,agent"

usage() {
  cat <<'EOF'
Usage: install.sh [options]

  (no option)        install into the git repository of the current directory.
                     Already installed there: update it. The newest version of
                     this checkout is pulled first (git pull --ff-only), then every
                     installed copy is replaced; activation stays as the target has it
  --repo <path>      install into that repository instead
  --global           install into the user-level skill folders instead of a repo
  --host <list>      repo folders to write, comma-separated: claude, agents, agent
                     (default: claude,agents,agent)
  --link             symlink to this checkout instead of copying (stays in sync)
  --activate         add the always-on rule to CLAUDE.md / AGENTS.md / GEMINI.md and a
                     Claude Code UserPromptSubmit reminder hook, so every session is
                     told to follow the skill (default for a repo install)
  --no-activate      copy the skill only; the agent uses it when the request matches
                     its description or you type /auto-agent-skill (default with --global)
  --no-pull          update from this checkout as it is, without pulling
  --force            also replace or remove a copy that was edited by hand; the
                     edited copy is moved to a backup folder and its path is printed
  --uninstall        remove what this installer added
  --dry-run          print what would happen, change nothing
  -h, --help         this text

Exit codes: 0 ok, 1 usage or environment error, 3 a copy edited by hand was left alone.
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --repo) [ $# -ge 2 ] || { echo "error: --repo needs a path" >&2; exit 1; }; REPO="$2"; shift 2 ;;
    --host) [ $# -ge 2 ] || { echo "error: --host needs a list" >&2; exit 1; }; HOSTS="$2"; shift 2 ;;
    --global) GLOBAL=1; shift ;;
    --link) LINK=1; shift ;;
    --activate) ACTIVATE=1; shift ;;
    --no-activate) ACTIVATE=0; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    --no-pull) PULL=0; shift ;;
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

# SHA-256 in `<hex>  <name>` form: shasum (macOS, Perl) or sha256sum (coreutils, minimal Linux).
# Both print the same line, so a stamp written with one matches a hash taken with the other.
if command -v shasum >/dev/null 2>&1 && shasum -a 256 </dev/null >/dev/null 2>&1; then
  SHA256="shasum -a 256"
elif command -v sha256sum >/dev/null 2>&1; then
  SHA256="sha256sum"
else
  echo "error: shasum or sha256sum is required" >&2; exit 1
fi

# Content hash of a skill folder, ignoring the install stamp.
tree_hash() {
  # $SHA256 is unquoted on purpose: "shasum -a 256" is a command and its arguments.
  ( cd "$1" && find . -type f ! -name "$STAMP" ! -name '.DS_Store' ! -name '*.pyc' ! -path '*/__pycache__/*' -print0 | LC_ALL=C sort -z \
      | xargs -0 $SHA256 | $SHA256 | cut -d' ' -f1 )
}

SKIPPED=0

# Is this copy as the installer wrote it? A copy with other content was edited
# by hand (or was not written by this installer).
untouched() {
  [ "$(tree_hash "$1")" = "$(cat "$1/$STAMP" 2>/dev/null || true)" ]
}

# Remove one installed copy. A hand-edited one is moved to a backup folder, so
# --force never destroys work.
remove_one() {
  local dest="$1" keep
  if [ -L "$dest" ]; then run rm "$dest"; return; fi
  if ! untouched "$dest"; then
    if [ "$DRY" = 1 ]; then say "  (dry-run) move the hand-edited $dest to a backup folder"; return; fi
    keep="$(mktemp -d "${TMPDIR:-/tmp}/aas-edited.XXXXXX")"
    mv "$dest" "$keep/"
    say "! $dest was edited by hand; that copy is kept at $keep/$NAME"
    return
  fi
  run rm -rf "$dest"
}

install_one() {
  local dest="$1" want again=""
  want="$(tree_hash "$SRC")"
  if [ -L "$dest" ]; then
    if [ "$LINK" = 1 ] && [ "$(readlink "$dest")" = "$SRC" ]; then say "= $dest (link, up to date)"; return; fi
    remove_one "$dest"; again=" (updated)"
  elif [ -d "$dest" ]; then
    if [ "$LINK" = 0 ] && [ "$(tree_hash "$dest")" = "$want" ]; then say "= $dest (up to date)"; return; fi
    if ! untouched "$dest" && [ "$FORCE" = 0 ]; then
      say "! $dest was edited by hand; left alone (--force replaces it and keeps your copy in a backup folder)"; SKIPPED=1; return
    fi
    remove_one "$dest"; again=" (updated)"
  elif [ -e "$dest" ]; then
    say "! $dest exists and is not a folder; left alone"; SKIPPED=1; return
  fi
  run mkdir -p "$(dirname "$dest")"
  if [ "$LINK" = 1 ]; then
    run ln -s "$SRC" "$dest"; say "+ $dest -> $SRC$again"
  else
    run cp -R "$SRC" "$dest"
    # Caches and Finder files are not part of the skill.
    [ "$DRY" = 1 ] || { find "$dest" -type d -name '__pycache__' -prune -exec rm -rf {} + ; find "$dest" -type f \( -name '.DS_Store' -o -name '*.pyc' \) -delete; }
    [ "$DRY" = 1 ] || printf '%s\n' "$want" > "$dest/$STAMP"
    say "+ $dest$again"
  fi
}

uninstall_one() {
  local dest="$1"
  [ -L "$dest" ] || [ -d "$dest" ] || return 0
  if [ ! -L "$dest" ] && ! untouched "$dest" && [ "$FORCE" = 0 ]; then
    say "! $dest was edited by hand; left alone (--force removes it and keeps your copy in a backup folder)"; SKIPPED=1; return
  fi
  remove_one "$dest"; say "- $dest"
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

INSTALLED=0
for dest in "${DESTS[@]}"; do if [ -e "$dest" ] || [ -L "$dest" ]; then INSTALLED=1; fi; done

# Already installed: this run is an update, so get the newest version of this
# checkout first. A pull that fails (no network, no upstream, local changes in
# the way) is not fatal: the version that is here gets installed.
if [ "$INSTALLED" = 1 ] && [ "$UNINSTALL" = 0 ] && [ "$PULL" = 1 ] && git -C "$SRC_ROOT" rev-parse --git-dir >/dev/null 2>&1; then
  if [ "$DRY" = 1 ]; then
    say "  (dry-run) git -C $SRC_ROOT pull --ff-only"
  else
    before="$(git -C "$SRC_ROOT" rev-parse HEAD 2>/dev/null || true)"
    if git -C "$SRC_ROOT" pull --ff-only --quiet 2>/dev/null; then
      if [ "$(git -C "$SRC_ROOT" rev-parse HEAD)" != "$before" ]; then
        say "Pulled a newer version of $SRC_ROOT."
        # This script may have changed too: run the new one.
        exec bash "$SRC_ROOT/install.sh" ${ARGS[@]+"${ARGS[@]}"} --no-pull
      fi
    else
      say "! could not pull a newer version (no network, no upstream, or local changes in the way); updating from this checkout as it is"
    fi
  fi
fi

# Activation when neither --activate nor --no-activate was given: an update keeps
# what the target has; a new repo install activates; a user-level install touches
# every repository on the machine, so there it stays opt-in.
if [ -z "$ACTIVATE" ]; then
  ACTIVATE=0
  if [ "$INSTALLED" = 1 ]; then
    for file in "${RULE_FILES[@]}"; do
      if [ -f "$file" ] && grep -qF "$MARK_BEGIN" "$file"; then ACTIVATE=1; fi
    done
    if [ -f "$HOOK_FILE" ] && grep -qF "$HOOK_MARK" "$HOOK_FILE"; then ACTIVATE=1; fi
  elif [ "$GLOBAL" = 0 ]; then
    ACTIVATE=1
  fi
fi

# What an earlier run added to the instruction files and the settings file.
deactivate() {
  local file
  for file in "${RULE_FILES[@]}"; do
    if [ -f "$file" ] && grep -qF "$MARK_BEGIN" "$file"; then rule_block "$file" remove "$SKILL_HINT"; fi
  done
  if [ -f "$HOOK_FILE" ] && grep -qF "$HOOK_MARK" "$HOOK_FILE"; then claude_hook "$HOOK_FILE" remove; fi
}

if [ "$UNINSTALL" = 1 ]; then
  for dest in "${DESTS[@]}"; do uninstall_one "$dest"; done
  deactivate
else
  for dest in "${DESTS[@]}"; do install_one "$dest"; done
  if [ "$ACTIVATE" = 1 ]; then
    for file in "${RULE_FILES[@]}"; do rule_block "$file" add "$SKILL_HINT"; done
    claude_hook "$HOOK_FILE" add
  else
    deactivate
    say "Not activated: the agent uses the skill only when the request matches it or you type /$NAME. Run again with --activate to tell every session."
  fi
fi

if [ "$SKIPPED" = 1 ]; then exit 3; fi
say "Done. Version $(cat "$SRC_ROOT/VERSION" 2>/dev/null || echo unknown)."
