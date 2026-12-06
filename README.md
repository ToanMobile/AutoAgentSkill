# AAS (`v1.2.1`)

**Agent-as-Brain + External Hardened Verifier (~3,800 LoC, Python 3.9+ stdlib only).**

AAS eliminates 9-station theater, 44 journal prefixes, and 129k-line per-repo copies, replacing them with a ~150-line engineering skill and an independent, read-only verification court installed globally at `~/.aas/`.

---

## Why AAS?

| Approach | Core Model | Why It Wins / Fails |
| --- | --- | --- |
| **Hardcoded Rust State-Machine (`aaf`)** | Rigid deterministic workflow graph in Rust | Brittle when real builds, conflicts, or edge cases deviate from scripted transitions; high cost to adapt across stacks. |
| **Bureaucratic Harness (`aas v0.11.1`)** | ~39k LoC Python + 9 stations + 44 journal markers + 129k lines copied into 3 repo folders | Heavy token tax, honor-system checklists agents game, bloated maintenance surface, pollutes target repositories. |
| **AAS (`v1.2.1`)** | **Agent-as-Brain (~135-line skill) + External Court (~4,500 LoC stdlib, 161 tests)** | Lets frontier models reason freely to solve real engineering problems, while an isolated host court enforces immutable proofs (build, Red→Green oracle, blind cross-provider review, HMAC receipt). |

Zero third-party `pip` packages. Zero harness files copied into target repos.

---

## Architecture

```text
  SPEC.md (SHA-256 locked) + verify.toml
                    │
                    ▼
  ┌─────────────────────────────────────────────────────────────────────┐
  │ Outer Loop (afk_loop.py — Host Process: worktree, CoW, budget/locks)│
  └───────────────┬─────────────────────────────────────────▲───────────┘
                  │ Round 1..N (+ feedback.json on retry)   │ HMAC-SHA256
                  ▼                                         │ Signed Receipt
  ┌──────────────────────────────┐        ┌─────────────────┴───────────┐
  │ Author Agent (Claude / Grok) │        │ External Court (verify.py)  │
  │  • skills/aas/SKILL.md       │  git   │ 1. Spec SHA-256 + Diff Guard│
  │  • macOS Seatbelt author.sb  │  diff  │    & Mobile Policy Guard    │
  │  • PreToolUse guard_hook.py  ├───────►│ 2. Real Build + JUnit XML   │
  │  • Isolated worktree only    │        │    + Warm Red->Green Oracle │
  │  • No push / secrets / key   │        │ 3. Blind Cross-Provider     │
  └──────────────────────────────┘        │    Review (reviewer.sb +    │
                                          │    CONNECT proxy.py)        │
                                          └─────────────────────────────┘
                                                         │
                                     PASS ──► PR / Merge (per land_mode)
                                     FAIL ──► feedback.json ──► Next Round
```

---

## 6 Anti-Cheat Pillars

1. **Immutable Spec & HMAC-SHA256 Signed Receipts** (`config.py`, `receipt.py`)
   Locks `SPEC.md` by exact UTF-8 SHA-256 and signs every verdict with `~/.aas/.hmac_key` (`chmod 600`, unreadable inside `author.sb`). `afk_loop.py` refuses to land any branch without a valid signature and matching diff fingerprint.
2. **macOS Seatbelt Sandboxes & PreToolUse Hook** (`sandbox.py`, `author.sb`, `reviewer.sb`, `proxy.py`, `guard_hook.py`)
   Confines Author writes to the task worktree + isolated per-run tool caches; denies `~/.ssh`, `~/.aws`, `~/.gnupg`, `.env*`, keystores, `~/.aas/.hmac_key`, and sibling Claude profiles (anti-ban isolation); blocks `git push`, `--no-verify`, `fastlane`, `fastboot`, `open`, `osascript`, and `launchctl`; routes read-only reviewers through an SSRF-blocking HTTPS-only CONNECT proxy. *(Threat model: practical guardrails against accidental/shortcut AI agent mistakes on a solo dev Mac — not a kernel VM for hostile malware.)*
3. **Deterministic Diff Guard & Mobile Policy Guard** (`guard.py`, `mobile_guard.py`, `diff_fingerprint.py`)
   Blocks `@Ignore`/`@Disabled`/`pytest.mark.skip`/`xit`, lint suppressions (`# noqa`, `eslint-disable`, `@SuppressWarnings`), empty `catch`/`except: pass`, deleted assertions, test-env backdoors, hardcoded secrets, edits to locked paths, and Android/iOS store-rejection traps (`debuggable=true`, missing `exported`, `targetSdk` floor, unsafe iOS ATS).
4. **Warm In-Place Red→Green Oracle & JUnit XML Enforcement** (`oracle.py`)
   Runs real build & test commands with cache-busting, verifies JUnit XML has zero failures/errors/skips and no drop below `base_test_count`, and proves tests catch bugs via baseline replay or 3-op mutation sabotage (`bool` / comparison / `return` flip on changed production lines).
5. **Blind Cross-Provider Code Review** (`blind_review.py`, `numbered_diff.py`)
   Sends `SPEC.md` and the exact numbered diff to a separate model provider (e.g., Grok reviewing Claude) with zero author transcript. Enforces **100% production-file coverage**, zero `P0`/`P1` defects, and an explicit `AC-1..AC-n` Coverage Matrix (`PASS` required on every AC).
6. **Host-Controlled Landing, Oscillation Guard & Cooldowns** (`afk_loop.py`)
   Authors cannot push, merge, or publish. The host verifies the receipt, hard-forces `land_mode = "pr"` whenever `finos_mode` or `no_auto_merge` is set, halts oscillating retry loops, enforces budget/wall-clock caps, and runs FIFO task queues with a circuit breaker.

---

## Quickstart

### 1. Global Install (once per machine)

```bash
./install.sh --link-skill --selftest
```

- Installs read-only core into `~/.aas/aas` (`chmod -R a-w`; pass `--writable` for local dev).
- Installs global CLI `~/.local/bin/aas` (`aas wt`, `aas snap`, `aas verify`, `aas run`, `aas report`, `aas selftest`, `aas version`) usable from any repository without per-repo installation.
- Creates `~/.aas/.hmac_key` (`chmod 600`) atomically without overwriting existing keys.
- `--link-skill` symlinks **only** the ~140-line `skills/aas` globally into Claude Code (`~/.claude/skills/aas`), Antigravity (`~/.agents/skills/aas`, `~/.agent/skills/aas`), Grok (`~/.grok/skills/aas`), Codex (`~/.codex/skills/aas`), and OpenCode (`~/.config/opencode/skills/aas`), and adds an idempotent `<!-- aas-auto:start -->` auto-activate rule to global instruction files (`~/.claude/CLAUDE.md`, `~/.gemini/GEMINI.md`, `~/.grok/AGENTS.md`, `~/.codex/AGENTS.md`, `~/.config/opencode/AGENTS.md`; pass `--no-auto-activate` to skip).
- Remove cleanly anytime with `./install.sh --uninstall`.

### 2. Run Verifier Self-Test

```bash
aas selftest
```

### 3. Worktree-First & Verify Any Repository Zero-Config (`aas wt`, `aas snap`, `aas verify`)

No per-repo installation or `verify.toml` required—`aas` isolates edits in a CoW worktree, auto-detects Android, Unity, Web/FinOS, Rust, and Python stacks (and honors custom overrides in `~/.aas/repos/<name>/verify.toml` if present):

```bash
cd /path/to/any-repo
aas wt new fix-popup-keyboard
# ... implement & test inside <repo>-wt/fix-popup-keyboard ...
# For UI diffs, capture success-state screenshot outside git:
aas snap /tmp/aas-evidence-fix-popup/pass.png
aas verify --repo ../any-repo-wt/fix-popup-keyboard \
  --spec /tmp/aas-spec-fix-popup.md --base main \
  --evidence /tmp/aas-evidence-fix-popup
```

### 4. Run Autonomous Multi-Round Loop (`aas run`)

```bash
cd /path/to/any-repo
aas run --spec SPEC.md --base main
# Or process a FIFO queue of specs:
aas run --queue ./queue --base main
# View cost & pass-rate telemetry:
aas report
```

Creates an isolated git worktree (with APFS Copy-on-Write caches for `Library`, `.gradle`, `node_modules`, `Pods`), iterates up to `max_rounds` using structured `feedback.json`, and lands only after a valid HMAC-signed PASS receipt.

---

## Stack Presets (`verify.toml`)

Copy `verify.toml.example` to `verify.toml` at your repo root and enable your stack preset:

- **Android (Gradle + Kotlin/Java)**: `stack = "android"`, `./gradlew assembleDebug --no-daemon`, `./gradlew testDebugUnitTest --no-daemon`, JUnit `**/build/test-results/**/TEST-*.xml`, CoW `.gradle`, `android_target_sdk_floor = 35`, `heavy_build = true`.
- **Unity 3D (Batch EditMode/PlayMode)**: `stack = "unity"`, `Unity -batchmode -nographics -runTests -testPlatform EditMode -testResults TestResults.xml`, protected `ProjectSettings/ProjectVersion.txt` & `Packages/manifest.json`, CoW `Library`, `heavy_build = true`.
- **Web / FinOS (Strict PR & Cooldown)**: `stack = "web"`, `npm run build`, `npm test`, targeted `node test_runner.mjs --tests={test}`, CoW `node_modules`, `finos_mode = true`, `land_mode = "pr"`, `cooldown_sec = 15`.

---

## Repository Layout

| Path | Role |
| --- | --- |
| `aas/config.py`, `receipt.py` | Stdlib TOML/spec parser (SHA-256 + ACs) and HMAC-SHA256 signed receipts |
| `aas/sandbox.py`, `proxy.py`, `guard_hook.py` | Seatbelt builders (`author.sb`, `reviewer.sb`), CONNECT proxy, PreToolUse hook |
| `aas/guard.py`, `mobile_guard.py`, `diff_fingerprint.py` | Deterministic Diff Guard, Android/iOS Policy Guard, canonical diff fingerprint |
| `aas/oracle.py`, `numbered_diff.py` | Warm Red→Green Oracle, JUnit XML parser, 3-op sabotage, numbered diffs |
| `aas/verify.py`, `afk_loop.py` | External verification court CLI and multi-round AFK outer loop + queue |
| `skills/aas/SKILL.md` | ~150-line Agent-as-Brain skill (symlinked globally, never copied into repos) |
| `install.sh`, `verify.toml.example` | Global read-only installer and stack configuration template |

---

## Running Tests

```bash
python3 -B -m unittest discover -s tests -v
```

Requires only macOS/POSIX + Python 3.9+ standard library (`-B` avoids writing `__pycache__` into read-only installs).

### Key `verify.toml` Knobs

- `[stack]`: `stack`, `build_cmd`, `test_cmd`, `targeted_test_cmd`, `junit_xml_globs`, `heavy_build`, `android_target_sdk_floor`.
- `[paths]`: `prod_roots`, `test_roots`, `protected_paths`, `extra_protected_paths`, `cow_dirs`.
- `[policy]`: `land_mode` (`"pr"` or `"merge"`), `finos_mode`, `no_auto_merge`, `web_search_ok`, `cooldown_sec`.
- `[agents]`: `providers`, `author_provider`, `max_rounds`, `max_turns_per_round`, `max_budget_usd`, `round_timeout_sec`, `reviewer_timeout_sec`.

### Local Development Note

To edit modules inside `~/.aas/aas` directly during development, install with `./install.sh --writable`. Before unattended AFK runs, re-lock with `./install.sh` so the core harness is read-only (`chmod -R a-w`) and protected by macOS Seatbelt.
