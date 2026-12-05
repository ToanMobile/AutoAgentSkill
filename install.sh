#!/usr/bin/env bash
# AAS-Lite Hardened global installer (~/.aas-lite)
# Never copies 129k lines into target repos; optionally symlinks ONLY the tiny
# ~150-line skills/aas-lite directory into ~/.claude/skills and ~/.agents/skills.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="${AAS_LITE_HOME:-$HOME/.aas-lite}"
SKILL_LINKS=("$HOME/.claude/skills/aas-lite" "$HOME/.agents/skills/aas-lite" "$HOME/.agent/skills/aas-lite")
WRITABLE=0 UNINSTALL=0 SELFTEST=0 LINK_SKILL=0 CLEAN_LEGACY=0
REPOS=()

usage() {
  cat <<'EOF'
Usage: ./install.sh [--link-skill] [--writable] [--selftest] [--repo <path>]... [--clean-legacy] [--uninstall] [-h]
  --link-skill    Symlink ONLY skills/aas-lite into ~/.claude/skills, ~/.agents/skills & ~/.agent/skills
  --repo <path>   Register a repository in ~/.aas-lite/repos/<name>/ (verify.toml + queue/, outside author scope)
  --clean-legacy  With --repo: remove legacy v0.11.1 auto-agent-skill copies and reminder hook from target repo
  --writable      Keep ~/.aas-lite/aas_lite writable (default: chmod -R a-w read-only)
  --selftest      Run verify.py selftest after installing
  --uninstall     Remove ~/.aas-lite and aas-lite skill symlinks
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --writable)     WRITABLE=1 ;;
    --uninstall)    UNINSTALL=1 ;;
    --selftest)     SELFTEST=1 ;;
    --link-skill)   LINK_SKILL=1 ;;
    --clean-legacy) CLEAN_LEGACY=1 ;;
    --repo)         shift; [[ $# -gt 0 ]] || { echo "error: --repo requires a path" >&2; exit 2; }; REPOS+=("$1") ;;
    -h|--help)      usage; exit 0 ;;
    *)              echo "error: unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

if [[ "$UNINSTALL" -eq 1 ]]; then
  for link in "${SKILL_LINKS[@]}"; do
    if [[ -L "$link" ]]; then
      target="$(readlink "$link" || true)"
      if [[ "$target" == "$INSTALL_DIR"* || "$target" == *"/skills/aas-lite" ]]; then
        rm -f "$link" && echo "Removed symlink: $link"
      fi
    fi
  done
  if [[ -z "$INSTALL_DIR" || "$INSTALL_DIR" == "/" || "$INSTALL_DIR" == "$HOME" ]]; then
    echo "error: refusing to remove unsafe INSTALL_DIR='$INSTALL_DIR'" >&2; exit 1
  fi
  if [[ -d "$INSTALL_DIR" ]]; then
    chmod -R u+w "$INSTALL_DIR" 2>/dev/null || true
    rm -rf "$INSTALL_DIR"
    echo "Removed $INSTALL_DIR"
  else
    echo "Nothing to remove: $INSTALL_DIR does not exist"
  fi
  exit 0
fi

if [[ ! -d "$SCRIPT_DIR/aas_lite" || ! -f "$SCRIPT_DIR/skills/aas-lite/SKILL.md" ]]; then
  echo "error: run install.sh from the AutoAgentSkill-lite repository root" >&2; exit 1
fi

mkdir -p "$INSTALL_DIR/skills"
for sub in aas_lite skills/aas-lite; do
  if [[ -d "$INSTALL_DIR/$sub" ]]; then
    chmod -R u+w "$INSTALL_DIR/$sub" 2>/dev/null || true
    rm -rf "$INSTALL_DIR/$sub"
  fi
done

cp -R "$SCRIPT_DIR/aas_lite" "$INSTALL_DIR/aas_lite"
find "$INSTALL_DIR/aas_lite" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
find "$INSTALL_DIR/aas_lite" -type f -name "*.pyc" -delete 2>/dev/null || true
cp -R "$SCRIPT_DIR/skills/aas-lite" "$INSTALL_DIR/skills/aas-lite"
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
  chmod -R a-w "$INSTALL_DIR/aas_lite"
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
    ln -sfn "$INSTALL_DIR/skills/aas-lite" "$link"
    echo "Linked skill: $link -> $INSTALL_DIR/skills/aas-lite"
  done
fi

VER="$(tr -d '\r\n' < "$INSTALL_DIR/VERSION" 2>/dev/null || echo '1.0.0')"
echo "Installed AAS-Lite Hardened v$VER into $INSTALL_DIR [$LOCK_STATUS]"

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
    cow_dirs = [".gradle", "local.properties", "build", ".claude/settings.local.json"]
    if (repo / "CarConnect" / "gradlew").is_file():
        cow_dirs.extend(["CarConnect/local.properties", "CarConnect/.gradle", "CarConnect/build", "CarConnect/app/build", "CarConnect/app/libs", "shared/build"])
    test_cmd = ["./gradlew", "testDebugUnitTest", "--rerun", "--no-daemon"] if (repo / "gradlew").is_file() else []
    junit_globs = ["**/build/test-results/**/*.xml"]
    heavy = True
    finos = False
elif (repo / "package.json").is_file() or "finos" in str(repo).lower():
    stack = "web"
    prod_roots = ["src/", "app/"]
    test_roots = ["tests/", "__tests__/"]
    cow_dirs = ["node_modules", ".claude/settings.local.json"]
    test_cmd = ["npm", "test"] if (repo / "package.json").is_file() else []
    junit_globs = ["test-results/*.xml"]
    heavy = False
    finos = "finos" in str(repo).lower()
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
        f'# AAS-Lite Hardened v1.0.0 immutable repo config for {repo.name}',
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
  if [[ -f "$INSTALL_DIR/aas_lite/verify.py" ]]; then
    PYTHONPATH="$INSTALL_DIR" python3 -B -m aas_lite.verify selftest
  elif [[ -f "$INSTALL_DIR/verify.py" ]]; then
    PYTHONPATH="$INSTALL_DIR" python3 -B "$INSTALL_DIR/verify.py" selftest
  else
    PYTHONPATH="$INSTALL_DIR" python3 -B -c "from aas_lite.sandbox import run_sandbox_selftests; ok, msgs = run_sandbox_selftests(); print('\n'.join(msgs)); raise SystemExit(0 if ok else 1)"
  fi
fi
