#!/usr/bin/env bash
# AAS global installer (~/.aas)
# Never copies 129k lines into target repos; optionally symlinks ONLY the tiny
# ~150-line skills/aas directory into ~/.claude/skills and ~/.agents/skills.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="${AAS_HOME:-$HOME/.aas}"
BIN_DIR="${AAS_BIN_DIR:-$HOME/.local/bin}"
BIN_PATH="$BIN_DIR/aas"
SKILL_LINKS=(
  "$HOME/.claude/skills/aas"
  "$HOME/.agents/skills/aas"
  "$HOME/.agent/skills/aas"
  "$HOME/.grok/skills/aas"
  "$HOME/.codex/skills/aas"
  "$HOME/.config/opencode/skills/aas"
)
GLOBAL_RULE_FILES=(
  "$HOME/.claude/CLAUDE.md"
  "$HOME/.gemini/GEMINI.md"
  "$HOME/.grok/AGENTS.md"
  "$HOME/.codex/AGENTS.md"
  "$HOME/.config/opencode/AGENTS.md"
)
WRITABLE=0 UNINSTALL=0 PURGE=0 SELFTEST=0 LINK_SKILL=0 CLEAN_LEGACY=0 NO_AUTO_ACTIVATE=0
REPOS=()

usage() {
  cat <<'EOF'
Usage: ./install.sh [--link-skill] [--no-auto-activate] [--writable] [--selftest] [--repo <path>]... [--clean-legacy] [--uninstall [--purge]] [-h]
  --link-skill        Symlink ONLY skills/aas globally into Claude, Antigravity, Grok, Codex & OpenCode + enable global auto-activate rule
  --no-auto-activate  With --link-skill: skip adding the global auto-activate block to CLAUDE.md / GEMINI.md / AGENTS.md
  --repo <path>       Optional: register custom overrides in ~/.aas/repos/<name>/ (auto-detect works without this)
  --clean-legacy      With --repo: remove legacy v0.11.1 auto-agent-skill copies and reminder hook from target repo
  --writable          Keep ~/.aas/aas writable (default: chmod -R a-w read-only)
  --selftest          Run verify.py selftest after installing
  --uninstall         Remove ~/.aas core, ~/.local/bin/aas, symlinks & auto-activate rules (preserves repos/ & metrics.jsonl unless --purge)
  --purge             With --uninstall: also delete ~/.aas/repos/, metrics.jsonl, and .hmac_key
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --writable)         WRITABLE=1 ;;
    --uninstall)        UNINSTALL=1 ;;
    --purge)            PURGE=1 ;;
    --selftest)         SELFTEST=1 ;;
    --link-skill)       LINK_SKILL=1 ;;
    --no-auto-activate) NO_AUTO_ACTIVATE=1 ;;
    --clean-legacy)     CLEAN_LEGACY=1 ;;
    --repo)             shift; [[ $# -gt 0 ]] || { echo "error: --repo requires a path" >&2; exit 2; }; REPOS+=("$1") ;;
    -h|--help)          usage; exit 0 ;;
    *)                  echo "error: unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

if [[ "$UNINSTALL" -eq 1 ]]; then
  for link in "${SKILL_LINKS[@]}"; do
    if [[ -L "$link" ]]; then
      target="$(readlink "$link" || true)"
      if [[ "$target" == "$INSTALL_DIR"* || "$target" == *"/skills/aas" ]]; then
        rm -f "$link" && echo "Removed symlink: $link"
      fi
    fi
  done
  python3 -B - "${GLOBAL_RULE_FILES[@]}" <<'PY'
import re, sys
from pathlib import Path
marker_re = re.compile(r"\n*<!-- aas-auto:start -->.*?<!-- aas-auto:end -->\n*", re.DOTALL)
for raw in sys.argv[1:]:
    p = Path(raw)
    if not p.is_file():
        continue
    text = p.read_text(encoding="utf-8")
    if "<!-- aas-auto:start -->" not in text:
        continue
    cleaned = marker_re.sub("\n", text).strip()
    if cleaned:
        p.write_text(cleaned + "\n", encoding="utf-8")
    else:
        p.unlink()
    print(f"Removed auto-activate rule from: {p}")
PY
  if [[ -f "$BIN_PATH" ]] && grep -q "AAS global CLI wrapper" "$BIN_PATH" 2>/dev/null; then
    rm -f "$BIN_PATH" && echo "Removed CLI: $BIN_PATH"
  fi
  if [[ -z "$INSTALL_DIR" || "$INSTALL_DIR" == "/" || "$INSTALL_DIR" == "$HOME" ]]; then
    echo "error: refusing to remove unsafe INSTALL_DIR='$INSTALL_DIR'" >&2; exit 1
  fi
  if [[ -d "$INSTALL_DIR" ]]; then
    chmod -R u+w "$INSTALL_DIR" 2>/dev/null || true
    if [[ "$PURGE" -eq 1 ]]; then
      rm -rf "$INSTALL_DIR"
      echo "Purged $INSTALL_DIR (including repos/, metrics.jsonl, and .hmac_key)"
    else
      rm -rf "$INSTALL_DIR/aas" "$INSTALL_DIR/skills" "$INSTALL_DIR/VERSION" "$INSTALL_DIR/verify.toml.example"
      echo "Removed AAS core from $INSTALL_DIR (kept repos/, metrics.jsonl, .hmac_key — pass --purge to delete all)"
    fi
  else
    echo "Nothing to remove: $INSTALL_DIR does not exist"
  fi
  exit 0
fi

if [[ ! -d "$SCRIPT_DIR/aas" || ! -f "$SCRIPT_DIR/skills/aas/SKILL.md" ]]; then
  echo "error: run install.sh from the AutoAgentSkill repository root" >&2; exit 1
fi

mkdir -p "$INSTALL_DIR/skills"
for sub in aas skills/aas; do
  if [[ -d "$INSTALL_DIR/$sub" ]]; then
    chmod -R u+w "$INSTALL_DIR/$sub" 2>/dev/null || true
    rm -rf "$INSTALL_DIR/$sub"
  fi
done

cp -R "$SCRIPT_DIR/aas" "$INSTALL_DIR/aas"
find "$INSTALL_DIR/aas" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
find "$INSTALL_DIR/aas" -type f -name "*.pyc" -delete 2>/dev/null || true
cp -R "$SCRIPT_DIR/skills/aas" "$INSTALL_DIR/skills/aas"
for f in VERSION verify.toml.example verify.py afk_loop.py; do
  [[ -f "$SCRIPT_DIR/$f" ]] && cp "$SCRIPT_DIR/$f" "$INSTALL_DIR/$f"
done

HMAC_KEY="$INSTALL_DIR/.hmac_key"
if [[ ! -f "$HMAC_KEY" ]]; then
  python3 -B -c '
import os, secrets, sys
p = sys.argv[1]
fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
try:
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "wb") as fh: fh.write(secrets.token_bytes(32))
except BaseException:
    try: os.unlink(p)
    except OSError: pass
    raise
' "$HMAC_KEY"
  echo "Created HMAC key: $HMAC_KEY (mode 600)"
else
  chmod 600 "$HMAC_KEY"
  echo "Kept existing HMAC key: $HMAC_KEY (mode 600)"
fi

if [[ "$WRITABLE" -eq 0 ]]; then
  chmod -R a-w "$INSTALL_DIR/aas"
  LOCK_STATUS="read-only (a-w)"
else
  LOCK_STATUS="writable (--writable)"
fi

if [[ "$LINK_SKILL" -eq 1 ]]; then
  for link in "${SKILL_LINKS[@]}"; do
    mkdir -p "$(dirname "$link")"
    if [[ -e "$link" && ! -L "$link" ]]; then
      echo "error: $link exists and is not a symlink; remove it manually first" >&2; exit 1
    fi
    ln -sfn "$INSTALL_DIR/skills/aas" "$link"
    echo "Linked skill: $link -> $INSTALL_DIR/skills/aas"
  done
  if [[ "$NO_AUTO_ACTIVATE" -eq 0 ]]; then
    python3 -B - "$INSTALL_DIR/skills/aas/SKILL.md" "${GLOBAL_RULE_FILES[@]}" <<'PY'
import re, sys
from pathlib import Path
skill_path = sys.argv[1]
home_str = str(Path.home())
display_path = skill_path.replace(home_str, "~", 1) if skill_path.startswith(home_str) else skill_path
block = (
    "<!-- aas-auto:start -->\n"
    "## Auto-Activate Skill `aas` (Global)\n"
    f"- Whenever the user requests a **code change** (implementing a `SPEC.md`, new feature, bugfix, or refactor) in any repository, read and follow the global `aas` skill (`{display_path}`) before editing the first file.\n"
    "- **Isolated Worktree First (MANDATORY):** Never edit code directly on `main`/`master`/`release/*` in the primary checkout (prevents polluting parallel sessions). Before the first edit, create an isolated worktree via `aas wt new <task-slug>` and do all edits, builds, tests, and verification inside `<repo>-wt/<task-slug>` (unless the user explicitly asks to edit in-place).\n"
    "- **Always Verify:** Before reporting completion in interactive sessions (outside AFK Seatbelt), run `aas verify --repo <worktree> --spec <spec-file> --base <base-sha>`. If the user did not provide a `SPEC.md`, write a concise spec (`AC-1..AC-n`) to `/tmp/aas-spec-<slug>.md` (outside git) first.\n"
    "- **Visual Acceptance Screenshots (MANDATORY for UI changes):** Whenever the diff touches UI/UX files, capture real success-state screenshots (mask secrets; Android: `aas snap /tmp/aas-evidence-<slug>/pass.png`, Web: Playwright/browser capture, Unity: PlayMode capture), pass `--evidence /tmp/aas-evidence-<slug>` to `aas verify`, and attach the screenshots in your final report to the user.\n"
    "- For pure questions, explanations, or read-only code reviews, ignore this rule.\n"
    "<!-- aas-auto:end -->"
)
marker_re = re.compile(r"<!-- aas-auto:start -->.*?<!-- aas-auto:end -->", re.DOTALL)
for raw in sys.argv[2:]:
    p = Path(raw)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        text = p.read_text(encoding="utf-8")
        new_text = marker_re.sub(block, text) if marker_re.search(text) else (text.rstrip() + ("\n\n" if text.strip() else "") + block + "\n")
    else:
        new_text = block + "\n"
    p.write_text(new_text, encoding="utf-8")
    print(f"Auto-activate rule synced: {p}")
PY
  fi
fi

mkdir -p "$BIN_DIR"
cat > "$BIN_PATH" <<EOF
#!/usr/bin/env bash
# AAS global CLI wrapper (CWD-safe: never imports repo-local ./aas shadowing \$AAS_HOME/aas)
set -euo pipefail
AAS_HOME="\${AAS_HOME:-$INSTALL_DIR}"
run_mod() {
  local mod="\$1"; shift
  exec python3 -B -c 'import os, runpy, sys; h = os.path.realpath(sys.argv[1]); mod = sys.argv[2]; cwd = os.path.realpath(os.getcwd()); sys.path[:] = [h] + [p for p in sys.path if p not in ("", ".") and os.path.realpath(p) != cwd]; sys.argv = [mod, *sys.argv[3:]]; runpy.run_module(mod, run_name="__main__")' "\$AAS_HOME" "\$mod" "\$@"
}
cmd="\${1:-help}"
shift || true
case "\$cmd" in
  wt)       run_mod aas.worktree "\$@" ;;
  snap)     run_mod aas.evidence "\$@" ;;
  verify)   run_mod aas.verify run "\$@" ;;
  selftest) run_mod aas.verify selftest "\$@" ;;
  run)      run_mod aas.afk_loop run "\$@" ;;
  report)   run_mod aas.afk_loop report "\$@" ;;
  version|-v|--version)
    ver="\$(tr -d '\\r\\n' < "\$AAS_HOME/VERSION" 2>/dev/null || echo '1.1.0')"
    echo "AAS v\$ver (\$AAS_HOME)"
    ;;
  help|-h|--help)
    cat <<'HELP'
Usage: aas <command> [args...]
  wt       new <slug> | list | clean <slug> | prune   (isolated worktree + APFS CoW)
  snap     [out.png] [--serial <id>] [--json]         (capture Android acceptance screenshot)
  verify   [--repo .] [--spec SPEC.md] [--base REF] [--evidence PATH] [--json]
  run      (--spec SPEC.md | --queue DIR) [--repo .] [--base HEAD] [--json]
  report   [--json]
  selftest [--json]
  version
HELP
    ;;
  *)
    echo "error: unknown aas command '\$cmd' (try: aas --help)" >&2
    exit 2
    ;;
esac
EOF
chmod 755 "$BIN_PATH"
echo "Installed CLI: $BIN_PATH"

VER="$(tr -d '\r\n' < "$INSTALL_DIR/VERSION" 2>/dev/null || echo '1.1.0')"
echo "Installed AAS v$VER into $INSTALL_DIR [$LOCK_STATUS]"

if [[ "${#REPOS[@]}" -gt 0 ]]; then
  for rpath in "${REPOS[@]}"; do
    rreal="$(cd "$rpath" 2>/dev/null && pwd -P)" || { echo "error: repo not found: $rpath" >&2; exit 1; }
    rname="$(basename "$rreal")"
    rcfg_dir="$INSTALL_DIR/repos/$rname"
    mkdir -p "$rcfg_dir/queue"
    python3 -B - "$rreal" "$rcfg_dir/verify.toml" "$CLEAN_LEGACY" <<'PY'
import json, os, shutil, sys
from pathlib import Path

repo = Path(sys.argv[1])
cfg_out = Path(sys.argv[2])
clean_legacy = sys.argv[3] == "1"

# Detect stack
if (repo / "Assets").is_dir() and (repo / "ProjectSettings").is_dir():
    stack = "unity"
    prod_roots = ["Assets/"]
    test_roots = ["Assets/Tests/", "Assets/Editor/Tests/"]
    cow_dirs = ["Library", ".claude/settings.local.json"]
    test_cmd = []
    junit_globs = ["test-results/*.xml"]
    heavy = True
    finos = False
elif (repo / "gradlew").is_file() or any(repo.glob("*/gradlew")):
    stack = "android"
    prod_roots = ["app/src/main/", "core/", "feature/", "shared/src/"]
    test_roots = ["app/src/test/", "src/test/"]
    cow_dirs = [".gradle", "local.properties", ".claude/settings.local.json"]
    if (repo / "CarConnect" / "gradlew").is_file():
        cow_dirs.extend(["CarConnect/local.properties", "CarConnect/.gradle", "CarConnect/app/libs"])
    nested_gradles = sorted(repo.glob("*/gradlew"))
    if (repo / "gradlew").is_file():
        test_cmd = ["./gradlew", "testDebugUnitTest", "--rerun", "--no-daemon"]
    elif nested_gradles:
        sub = nested_gradles[0].parent.name
        test_cmd = [f"./{sub}/gradlew", "-p", sub, "testDebugUnitTest", "--rerun", "--no-daemon"]
    else:
        test_cmd = []
    junit_globs = ["**/build/test-results/**/*.xml"]
    heavy = True
    finos = False
elif (repo / "package.json").is_file() or any("finos" in p.lower() for p in repo.parts):
    stack = "web"
    prod_roots = ["src/", "app/"]
    test_roots = ["tests/", "__tests__/"]
    cow_dirs = ["node_modules", ".claude/settings.local.json"]
    test_cmd = ["npm", "test"] if (repo / "package.json").is_file() else []
    junit_globs = []
    heavy = False
    finos = any("finos" in p.lower() for p in repo.parts)
else:
    stack = "auto"
    prod_roots = ["src/"]
    test_roots = ["tests/"]
    cow_dirs = [".claude/settings.local.json"]
    test_cmd = []
    junit_globs = []
    heavy = False
    finos = False

if not cfg_out.exists():
    toml_lines = [
        f'# AAS v1.1.0 immutable repo config for {repo.name}',
        f'# Stored outside author write scope: {cfg_out}',
        f'stack = "{stack}"',
        f'land_mode = "pr"',
        f'finos_mode = {"true" if finos else "false"}',
        f'heavy_build = {"true" if heavy else "false"}',
        f'providers = ["claude", "grok"]',
        f'author_provider = "claude"',
        f'reviewer_timeout_sec = 480',
        f'reviewer_retry_malformed = true',
        f'reviewer_fallback = true',
        f'max_skipped_tests = 0',
        f'prod_roots = {json.dumps(prod_roots)}',
        f'test_roots = {json.dumps(test_roots)}',
        f'cow_dirs = {json.dumps(cow_dirs)}',
        f'test_cmd = {json.dumps(test_cmd)}',
        f'junit_xml_globs = {json.dumps(junit_globs)}',
        "",
    ]
    cfg_out.write_text("\n".join(toml_lines), encoding="utf-8")
    print(f"Registered repo [{stack}]: {repo.name} -> {cfg_out}")
else:
    print(f"Kept existing repo config: {cfg_out}")

if clean_legacy:
    removed = []
    for rel in (".claude/skills/auto-agent-skill", ".agents/skills/auto-agent-skill", ".agent/skills/auto-agent-skill"):
        p = repo / rel
        if p.exists() or p.is_symlink():
            shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink()
            removed.append(rel)
    settings_p = repo / ".claude" / "settings.json"
    if settings_p.is_file():
        try:
            data = json.loads(settings_p.read_text(encoding="utf-8"))
            ups = (data.get("hooks") or {}).get("UserPromptSubmit")
            if isinstance(ups, list):
                new_ups = [
                    item for item in ups
                    if "auto-agent-skill-reminder" not in json.dumps(item)
                ]
                if len(new_ups) != len(ups):
                    if new_ups:
                        data["hooks"]["UserPromptSubmit"] = new_ups
                    else:
                        data["hooks"].pop("UserPromptSubmit", None)
                        if not data["hooks"]:
                            data.pop("hooks", None)
                    settings_p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    removed.append(".claude/settings.json[auto-agent-skill-reminder]")
        except (OSError, ValueError):
            pass
    if removed:
        print(f"  Cleaned legacy v0.11.1 in {repo.name}: {', '.join(removed)}")
PY
  done
fi

if [[ "$SELFTEST" -eq 1 ]]; then
  echo "Running verifier selftest..."
  "$BIN_PATH" selftest
fi
