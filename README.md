# AutoAgentSkill (`aas` v2.1.2)

Lean, fail-closed verification & AFK harness for AI coding agents across macOS/Linux (Android, Unity 6, FinOS/Web, Python). Python 3.11+ stdlib only — zero external dependencies, strict anti-bloat LoC & AST locks (`≤ 2,000 LoC`, `≤ 1,450 AST` statements).

## Install

```bash
./install.sh --link-skill
```

Installs read-only core to `~/.aas/aas`, keeps `~/.aas/repos/` and `~/.aas/state/` writable, wires `~/.local/bin/aas` via an isolated `python3 -I -B` wrapper, and symlinks `skills/aas` across Claude Code, Codex, Antigravity, OpenCode, and Grok.

## Core Commands

- `aas init [--force]` — initialize `~/.aas/repos/<repo>/verify.toml`
- `aas wt new <slug> [--base <ref>]` / `aas wt list` / `aas wt clean <slug> [--force]` — isolated git worktrees with safe APFS `cp -cR` cache cloning and Unity 6 lock cleanup
- `aas snap [--serial <id>] <out.png>` — capture Android (`adb`) or iOS simulator (`xcrun simctl`) UI evidence
- `aas hook` — Claude Code `PreToolUse` guard (blocks direct writes on `main|master|release/*` and dangerous `git --force`/`--no-verify`)
- `aas verify --base <sha> [--spec <path>] [--evidence <dir>] [--red] [--panel|--single] [--afk] [--test-args "..."] [--vision-dir <dir>] [--notify] [--json]`
- `aas afk [--queue-dir <dir>] [--poll-only] [--once]` — sleep-by-default event inbox (`inbox/ → processing/ → done/ | needs-approval/ | blocked/`) with PR-only `gh pr create` and zero-daemon Telegram Remote Approval (`docs/afk-setup.md`)

## Verification Pipeline (`guard → tests → evidence → review`)

1. **Immutable Diff Guard (`aas/guard.py`):** Requires clean working tree, checks `base_sha..head_sha` for test skipping/tautologies, secrets on all files, `package.json` test-script tampering, protected paths, Android/iOS manifest/ATS regressions, Unity `.meta` 3-way invariants, and repo `custom_rules`.
2. **Test Oracle (`aas/tests.py`):** Runs repo `verify.toml` `test_cmd` with Gradle `--no-build-cache`, pre-unlinked fresh JUnit/NUnit XML validation, stdout+stderr parsing (`unittest`, `node:test`, `pytest`, Playwright, `pass_pattern`), persistent FinOS `cooldown_sec`, hashed baseline regression detection, and crash-safe `--red` verification.
3. **Visual Evidence (`aas/evidence.py`):** macOS `sips` `W,H ≥ 200` + 32-bit BGRA RGB blank-screen detection + `≤ 400 KB` JPEG step-down normalization for Vision.
4. **Hybrid Blind Review + Auto-Panel (`aas/review.py`):** Direct Anthropic / OpenAI / xAI HTTPS API (with Vision on Reviewer 1) or `$0` `claude -p` fallback with `~/.zshrc` profile mapping. Auto-scales from 1 to 2 reviewers on large diffs (`>250` lines or `>6` prod files), `high_risk_paths`/`finos_mode`, `--afk`, or `≥ 2 P2` findings. Exits `3` (`NEEDS_HUMAN_VISUAL`) when UI changed without Vision.

## Anti-Bloat Locks

`tests/test_loc_budget.py` fails closed on: tracked-file allowlist, exact per-file/total LoC and AST ceilings, line-compression / semicolon packing, a frozen 28-stdlib import allowlist (banning `importlib`, `eval`/`exec`, `sandbox-exec`, etc.), `verify.toml` self-protection, and required P0 regression tests. See `THREAT_MODEL.md`.
