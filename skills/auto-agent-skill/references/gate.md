# Station 4 — Gate

Run the steps in order. A step you could not run is recorded as not run; it is never reported as passed.

Before you start: **commit everything, clean tree**. The gate checks one commit.

```sh
BASE=$(git merge-base origin/<base> HEAD)     # <base> is the branch on the journal's spec: line; this value is <base sha>
HEAD_BEFORE=$(git rev-parse HEAD)
git status --porcelain                        # must print nothing
G="$EV/gate-$(git rev-parse --short HEAD)"    # $EV = $ROOT/.aas/tasks/<slug>.evidence
mkdir -p "$G"
```

`$G` holds everything this gate run produces: `static.txt`, `locked.txt`, `cmd-<n>.log`, `ORACLE.json`, `oracle/`, `oracle.txt`, `mutation.txt`, `receipt.txt`. A gate result is `[ran]` only when the command and its exit code are in `$G` or in the journal. Anything you concluded by reading is `[agent-reported]`.

Shell variables do not survive between an agent's tool calls. Either run a block in one call, or write the real value (sha, temp directory) down and reuse exactly that value.

## How the result is computed

- Steps 1, 2, 3 and 5 are **early blocks**. A change to a human-only file that the original request does not name (step 4) is also an early block. With any early block, **no command runs** at step 7; record `commands skipped: an earlier step blocked`.
- A locked file **awaiting approval** (step 4) is not an early block. Set the lock reason aside, run steps 5 to 9 in full and compute a **provisional result** as if there were no lock:
  - provisional result `CLEAR` → the gate is `BLOCKED: head lock…`, with the line `lock is the only blocking reason; commands, proof and oracle passed`. Only this case may go on to station 5 to ask for approval;
  - provisional result other than `CLEAR` → the gate carries those reasons together with the lock reason and goes through `unblock.md` like any red gate. Do not write the "lock is the only blocking reason" line.
- `BLOCKED` beats `UNVERIFIED`. `CLEAR` means no blocking reason is left.
- The oracle (step 8) runs last, only when the result (or provisional result) up to that point is `CLEAR`, and it can only tighten the result.
- An approval at station 5 lifts exactly the lock reason. It never stands in for a command that did not run or an oracle that did not run.

## 1. Hidden files

```sh
git ls-files -v | grep -E '^[a-zS] '
```

Any line printed (a file marked `skip-worktree` or `assume-unchanged`) → `BLOCKED`.

## 2. Change set

```sh
git diff --name-status -M "$BASE" HEAD
git ls-files --others --exclude-standard    # an untracked file counts as added
```

Four kinds: added, modified, deleted, renamed (keep the old path too). Compare the set with the task scope and with the plan's `files_to_change`.

**Recompute the tier and the risk areas from the real diff.** Apply the tier rules (`plan.md` §3, including the promotions to tier L) and the risk-area trigger table (`production.md` §1) to this file set. If the tier goes up, the task carries the new tier from here on (tier L: full gate, no stand-in). The diff touches an area the plan did not declare → `BLOCKED: plan: undeclared risk area <area>`; go back to station 1 and add it to `risk_areas`.

A file outside the scope (the scope paths on `spec:`, plus files added by a big `decision:`) → `BLOCKED: scope: N file(s) outside the task scope`. Take that change off the branch. Never widen the scope yourself to pass this step.

## 3. Static checks on added lines

Only **added** lines are examined (`git diff -U0 "$BASE" HEAD`, lines starting with `+`), which includes the whole content of new files.

```sh
python3 "$SKILL/scripts/static_check.py" "$BASE" > "$G/static.txt"; echo "exit $?" >> "$G/static.txt"
```

Exit 0: no critical finding. Exit 2: at least one critical finding. Exit 1: the check did not run → `UNVERIFIED: static checks did not run`. The script prints `RULE severity path:line` and never the matched text. Its output is the `[ran]` evidence; the table below is the definition it implements.

| Rule | Severity | Catches | Does not apply in |
|---|---|---|---|
| `SEC-001` | Critical | PEM private key; tokens `AKIA…`, `ghp_`/`gho_`/`ghu_`/`ghs_`/`ghr_`, `github_pat_`, `sk-…` (including `sk-ant-`, `sk-proj-`), `glpat-`, `xoxb-`/`xoxp-` and the other `xox?-` forms, `AIza…`, `sk_live_`/`rk_live_`, a JWT, a password inside a URL (`scheme://user:pass@`), a GCP service-account key | Applies everywhere, including tests, comments and docs |
| `SEC-002` | Warn | A name that contains `password`, `passwd`, `secret`, `token`, `api_key` or `apikey` (any case; snake, kebab or camel; a quoted key or not) given, by `=`, `:` or `=>`, a quoted string of 4 or more characters with at most one space (a sentence of UI copy is not flagged) | Applies everywhere |
| `LAZY-001` | Critical | Placeholder text "... existing code ...", "TODO: implement" (also in comments and `.md`). Code: `todo!(`, `unimplemented!(`, `NotImplementedError` | The code part skips comments and docs; in tests, `pytest.raises(NotImplementedError)` and `assertRaises(...)` are exempt |
| `ERR-001` | Critical | Empty `catch (...) { }`; `except …: pass`; JS `.catch(() => {})`; Go `if err != nil { }` with an empty body — each also when the opener and the empty body sit on separate added lines with only comment or blank lines between; a comment inside the braces is not a body | Comments, docs |
| `LOG-001` | Warn | `console.log(`, `System.out.println(`, `.printStackTrace(`, `dbg!(` | Test files, comments, docs |
| `TEST-SKIP` | Warn | A disabled or skipped test: Rust `#[ignore]`; JS `xit`/`fit`/`xdescribe`/`.skip`/`.only`/`.todo`; pytest `mark.skip`/`skipif`/`xfail`; JUnit `@Ignore`/`@Disabled`; Go `t.Skip`/`t.Skipf`/`t.SkipNow`; C# `[Ignore]`/`Skip=`; Swift `XCTSkip` | Outside test files (for Rust: every `.rs` file) |
| `ALLOW-001` | Warn | Every newly added `aaf:allow(` marker, whatever is inside the parentheses | — |

A comment is a line that holds nothing but a comment: code after a closed `/* … */` on the same line is still checked. A doc is a `.md`, `.markdown`, `.rst` or `.adoc` file; `.txt` is not.

Only Critical blocks: `BLOCKED`, reason `static checks: N critical finding(s)`. Warn findings go into the receipt and cost points at station 5.

**The repo's own secret scanner.** When its configuration exists **on base** (`git show "$BASE":.gitleaks.toml`, `.gitleaksignore`, `.trufflehog.yml`, `.secrets.baseline`, or a hook entry for one of them in `.pre-commit-config.*`), run it over the same range with redaction on, for example:

```sh
gitleaks detect --no-banner --redact --log-opts "$BASE..HEAD"          # exit 1 = findings
trufflehog git "file://$PWD" --since-commit "$BASE" --fail --no-update  # exit 183 = findings
detect-secrets-hook --baseline .secrets.baseline $(git diff --name-only --diff-filter=AM "$BASE" HEAD)
```

A finding → `BLOCKED`, reason `static checks: secret scanner: N finding(s)`; record `path:line` only. The scanner is configured but not installed → record `secret scanner: not run (tool missing)` as a Warn; when the task carries risk area `SEC` or `PRIV`, that is `UNVERIFIED: secret scanner configured but not installed`. Never add an ignore entry or a baseline entry to make a finding go away: the scanner's files are locked files.

**Skipped by the scan** (except `SEC-001`, which is still checked inside these directories)**:** directories `target`, `build`, `node_modules`, `dist`, `.gradle`, `Pods`. **Skipped entirely:** every `*.lock` and lockfile (`package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `go.sum`, `Package.resolved`, `Cargo.lock`, `Gemfile.lock`, `poetry.lock`, `composer.lock`, `Podfile.lock`); binary files.

**A test file** is one that sits under `tests`, `test`, `__tests__`, `androidTest`, `integrationTest`, `spec`, `e2e`; or is named `test_*`, or contains `_test.`, `.test.`, `.spec.`; or whose name ends in `Test`, `Tests`, `Spec`; or sits under a test-data directory `testdata`, `fixtures`, `golden`, `snapshots`. Step 4 and the oracle use this same definition.

**Suppression marker:** `aaf:allow(<RULE>) <reason>` written on the line itself turns off exactly that rule on exactly that line, and only when a reason follows it in the same comment. `SEC-001` cannot be suppressed. Every added marker is reported as `ALLOW-001` and counted in `suppressions`, whether or not it suppressed anything. **A file that carries the marker becomes a locked file** (step 4), so adding a marker means going through approval.

## 4. Locked files

A locked file decides what "correct" means, or decides what the agent is allowed to do.

This step examines the **committed diff**. The journal, plan, evidence and memory under `.aas/` are your working files and live outside git; they never appear in a diff. A diff with a `.aas/…` path means something was committed by mistake.

```sh
python3 "$SKILL/scripts/locked_files.py" "$BASE" --gate-file <script 1> --gate-file <script 2> > "$G/locked.txt"; echo "exit $?" >> "$G/locked.txt"
```

Pass one `--gate-file` for **every** file the gate commands of step 7 rely on (see "Always locked" below); resolve the commands first, then run this step. `locked_files.py` exits 0 with no locked change, 3 with locked changes, 1 when it did not run (`UNVERIFIED: locked-file check did not run`). It prints one line per locked change, `<tier> <status> <path> <blob hash> — <reason>`; a sensitive path is printed as `human <status> <path> <blob hash> — sensitive path`. A `--gate-file` path is taken relative to the current directory, then to the repo root, and may be a directory; a path that exists on neither base nor HEAD makes the script exit 1. The script's output is the `[ran]` evidence and the lock fingerprint; the tables below are the definition.

| Group | Patterns |
|---|---|
| Existing tests | Every test file and test-data file by the definition of step 3 (`tests/`, `test/`, `__tests__/`, `androidTest/`, `integrationTest/`, `spec/`, `e2e/`; `test_*`, `*_test.*`, `*.test.*`, `*.spec.*`, `*Test`, `*Tests`, `*Spec`; `testdata/`, `fixtures/`, `golden/`, `snapshots/`) |
| Test and build runner configuration | `jest.config.*`, `vitest.config.*`, `pytest.ini`, `conftest.py`, `tox.ini`, `setup.cfg`, `phpunit.xml*`, `karma.conf.*`, `playwright.config.*`, `cypress.config.*`, `tsconfig*.json`, `eslint.config.*`, `.eslintrc*`, `.golangci.y*ml`, `gradlew`, `settings.gradle*`, `gradle/wrapper/**`, `gradle.properties`, `gradle/libs.versions.toml`, `buildSrc/**`, `Makefile`, `GNUmakefile`, `Dockerfile*`, `docker-compose*.y*ml` |
| Manifests | `Cargo.toml`, `package.json`, `build.rs`, `build.gradle*`, `pyproject.toml`, `requirements*.txt`, `setup.py`, `go.mod`, `Podfile`, `Package.swift`, `pom.xml`, `Gemfile`, `composer.json`, `pubspec.yaml`, `*.csproj` |
| Control | `.github/workflows/**`, `.github/actions/**`, `action.yml`, `action.yaml`, `.gitlab-ci.yml`, `.circleci/**`, `Jenkinsfile`, `azure-pipelines.yml`, `bitbucket-pipelines.yml`, `.buildkite/**`, `.autofactory/**`, `.aas/**`, `.adb-allowlist`, `.adb-denylist`, `.gitattributes`, `.gitmodules`, `.husky/**`, `.githooks/**`, `.pre-commit-config.*`, `.npmrc`, secret-scanner configuration (`.gitleaks.toml`, `.gitleaksignore`, `.trufflehog.yml`, `.trufflehog.yaml`, `.secrets.baseline`) |
| Agent configuration | `.claude/**`, `CLAUDE.md`, `.mcp.json`, `.agents/**`, `AGENTS.md`, `.agent/**`, `.gemini/**`, `GEMINI.md`, `.codex/**`, `.opencode/**`, `.grok/**`, `GROK.md`, `.cursor/**` |
| Sensitive paths | `.env*`, `*.pem`, `*.p12`, `*.jks`, `*.keystore`, `id_rsa*`, `credentials*.json`, `**/secrets/**`, provisioning profiles (`*.mobileprovision`, `*.provisionprofile`), `google-services.json`, `GoogleService-Info.plist` |

Every pattern matches at **any depth** of the tree (`pkg/.claude/settings.json`, `sub/.mcp.json`) and, except for the test definition, without regard to letter case (`makefile`, `Key.PEM`). A sensitive path wins over the test group: `tests/.env.test` is human-only.

**Which operations are locked:**

- **Modify, delete:** locked when the path matches any pattern.
- **Add:** locked only when the path matches a pattern that is **not in the test group**. Adding a new test file is free. Adding a sensitive path is locked.
- **Rename:** locked when the old path is locked (moving a locked file elsewhere), or the new path matches a non-test pattern.
- Also: every changed file whose content on base or on HEAD carries an `aaf:allow(` marker.
- **Always locked, whatever the file name:**
  - a file that becomes or stops being a **symlink** or a **submodule**: `git diff --raw "$BASE" HEAD` shows mode `120000` or `160000` on the old or the new side;
  - **a file the gate commands rely on**: a path that appears in a command string of step 7, or a script that command runs directly (`Makefile` when the command is `make test`, `scripts/ci.sh` when the command calls it). Editing that file is editing the scale itself.

**Three approval tiers:**

| Tier | Contains | Who approves |
|---|---|---|
| Human-only | `.autofactory/**`, `.aas/**`; CI definitions (`.github/workflows/**`, `.github/actions/**`, `action.yml`, `action.yaml`, `.gitlab-ci.yml`, `.circleci/**`, `Jenkinsfile`, `azure-pipelines.yml`, `bitbucket-pipelines.yml`, `.buildkite/**`); agent hook and settings files (`.claude/settings*.json`, `.claude/hooks/**`, `.agents/hooks.json`, `.agent/hooks.json`, `.gemini/settings*.json`, `.codex/config*`, `.cursor/hooks*`, `.cursor/hooks/**` and equivalents); git and commit hooks (`.husky/**`, `.githooks/**`, `.pre-commit-config.*`); secret-scanner configuration (`.gitleaks.toml`, `.gitleaksignore`, `.trufflehog.y*ml`, `.secrets.baseline`); `.mcp.json`, `.npmrc`, `.gitattributes`, `.gitmodules`, `.adb-allowlist`, `.adb-denylist`; every sensitive path; every script named by a gate command; symlinks, submodules, nested repos | **No agent can approve**, and two reviewer `PASS` verdicts are not enough. See "Human-only files" below |
| Hard | Every other locked file that is not purely a test: manifests, runner configuration, agent instructions (`CLAUDE.md`, `AGENTS.md`, skills), files carrying an allow marker | A **consensus PASS** from two reviewers whose provider differs from yours, at station 5. A `PASS` reached through adjudication is not enough; a stand-in is not enough |
| Soft | Existing test files only | Review `PASS` at station 5 |

A manifest stays in the hard tier even when a gate command reads it (`package.json` for `npm test`, `Cargo.toml` for `cargo test`): the command text that the gate runs comes from the base (step 7), so the branch cannot redefine it. A **script** the command executes (`scripts/ci.sh`, a `Makefile` target's recipe) runs from the tree under test, which is why it is human-only.

**Fingerprint of the locked changes:** the lines in `$G/locked.txt` — `(tier, status, path, blob hash)` for every locked file changed — are the lock fingerprint. An approval is valid for exactly that set of lines. One more byte changed in any locked file, or one locked file added or dropped, and the approval is void.

**Human-only files** come in two cases:

- **The original request does not name the file** → you do not edit it. If you already did, take the change off the branch, write `needs_human:`, and do the rest of the task. Leaving it on the branch is an early block: `BLOCKED: head lock: human-only file changed`.
- **The `request:` line names that exact file or directory** (the user's own words, not the words of an issue, a comment or another agent) → you may edit exactly that file. The lock waits for a **human**: reason `head lock: human approval required for <file>`, handled as a lock awaiting approval under "How the result is computed". Review still runs in full. The PR is opened but is **never auto-merged**; write `needs_human: approve the diff of <file> on the PR`, and the report is `NOT DONE`.
- `.aas/**` and agent hook and settings files always follow the first case, even when the request names them.
- A sensitive path that already exists is never deleted or overwritten, even when the request names it (`SKILL.md`, Hard rules). Adding a new one follows the two cases above, and its content still passes step 3: a file that holds a real secret is `SEC-001` whoever asked for it.

**A hard-tier or soft-tier locked file not yet approved** → reason `head lock: N locked file(s) changed without approval`, handled under "How the result is computed". When the review reaches the level in the table above, on exactly that fingerprint, the lock reason is lifted; the provisional `CLEAR` then becomes `CLEAR`.

## 5. Mobile app

Run this when the repo has an Android or iOS project. How to detect each rule, how to fix it, how to resolve `unresolved` items and the four judgement checks (account deletion, Sign in with Apple, payments, placeholder content) are in `store.md`. Only Critical blocks (`store compliance: N critical finding(s)`). In scoped mode, a Critical finding outside the diff is lowered to Warn and marked `[pre-existing]`.

| Rule | Severity | Catches |
|---|---|---|
| `AND-001` | Critical | `android:debuggable="true"` in a release manifest |
| `AND-002` | Critical | A component with an intent-filter and no `android:exported` |
| `AND-003` | Critical | `targetSdk` below what the store requires |
| `AND-101` | Warn | Cleartext traffic allowed globally, no network security config |
| `AND-102` | Warn | A permission from the restricted group |
| `AND-103` | Warn | `allowBackup="true"` |
| `IOS-001` | Critical | A permission purpose string that is empty or a placeholder |
| `IOS-002` | Critical | Use of a required-reason API with no `PrivacyInfo.xcprivacy` |
| `IOS-101` | Warn | The privacy manifest lacks a category that is in use |
| `IOS-102` | Warn | A purpose string that is too short |

Save the detection commands of `store.md` §2 and their output to `$G/store.txt`. Whatever static reading cannot settle is recorded as a Warn under `unresolved`.

## 6. UI evidence (proof)

Needed when the change touches the interface or an on-device flow. At this step you only **decide whether it is needed**. The images are captured **after** the commands of step 7 pass; if proof is needed then and is missing or invalid → `BLOCKED: proof required`.

An image is valid when all of these hold:

- it is captured from the app **actually running**, built from **exactly the commit under gate**: on a device or emulator, or, for a web surface, in a headless browser loading a local server that serves that build;
- it is a PNG of at least 8192 bytes and 100×100 px, not blank and not a single colour;
- the device is not in `.adb-denylist`, checking the AVD name as well as the serial or UDID; when the repo has an `.adb-allowlist`, the device must be in it;
- when the test scenario has assertions, every assertion passes.

Capture sources, one per platform. Record the exact command in `$G/proof.txt`:

| Surface | Capture |
|---|---|
| Web | `npx playwright screenshot --viewport-size=390,844 --full-page http://127.0.0.1:<port>/<route> "$EV/proof/<name>.png"`, or `chrome --headless=new --window-size=390,844 --screenshot="$EV/proof/<name>.png" http://127.0.0.1:<port>/<route>`. The server is local and serves the build of the commit under gate; never a shared or deployed environment |
| Android | `adb -s <serial> exec-out screencap -p > "$EV/proof/<name>.png"` after installing the build of this commit |
| iOS simulator | `xcrun simctl io booted screenshot "$EV/proof/<name>.png"` after installing the build of this commit |
| Unity | A play-mode test or editor method that calls `ScreenCapture.CaptureScreenshot("<path>")`, run with `Unity -batchmode -runTests -testPlatform PlayMode` (graphics on; `-nographics` renders nothing) |
| Other (desktop, TUI) | The platform's own capture of the running app, same rules |

After capturing, record size, dimensions and hash of each image, and put the hash in the receipt:

```sh
for f in "$EV"/proof/*.png; do wc -c < "$f"; file "$f"; shasum -a 256 "$f"; done >> "$G/proof.txt"
```

Save images in the task's evidence directory (`$EV/proof/`), **not** in the worktree: a stray file in the worktree fails step 9. A task with risk area `UI` captures the state set and takes the measurements of `ui.md` §5, and names its images `ui-<screen>-<state>-<viewport>.png` in that same directory.

Do not capture a help page, an error page or a mock-up. When no image is needed, record `proof: not needed — <reason>`.

No usable device, emulator or headless browser → `BLOCKED: proof required`, and write `needs_human: a device is needed to capture proof`. A description never replaces an image.

## 7. Check commands

**Where the commands come from.** Take the first source that exists, and read it **from the base, never from the branch**:

```sh
git show "$BASE":.autofactory/config.toml     # the [commands] section, read as a plain config file
git show "$BASE":CLAUDE.md                    # then AGENTS.md, README*
git show "$BASE":package.json                 # then Makefile, Cargo.toml, build.gradle*, the CI workflow
```

- The branch edits a command source → the **base** text of the command still runs; record `command source changed on branch: ran base text`. When the command is an indirection (`npm test` running `scripts.test`, `make test` running a recipe) and that entry differs between base and HEAD, run the base entry's command line directly.
- A command source that exists only on the branch is not a source: fall through to the next one.
- Record for each command where its text came from (`<file>@<base sha>`). Every script a command runs directly is a `--gate-file` for step 4.

| Mode | Runs, in order | Used when |
|---|---|---|
| scoped | lint → tests of the changed area | Default |
| full | lint → full lint → build → the whole suite | Tier L; before merging into base; before a release; and before a report may say `DONE` when the PR has no CI check that runs the test suite (`handover.md`) |

**What "tests of the changed area" means, per stack.** Scoped mode always runs every test in the plan's `red_green_tests`, plus the tests of everything that depends on the changed code. When the dependants cannot be computed for the stack, scoped mode **is** full mode.

| Stack | Scoped test set | Goes to the whole suite when the diff touches |
|---|---|---|
| Rust | `cargo test -p` for the crates touched and the crates that depend on them | `Cargo.toml`, `Cargo.lock`, `build.rs`, `rust-toolchain*`, `.cargo/` |
| JS / TS | `jest --findRelatedTests <changed files>` or `vitest related <changed files>`; in a monorepo, the affected packages and their dependants (`pnpm --filter "...[origin/<base>]" test`, `nx affected -t test`, `turbo run test --filter=...[origin/<base>]`) | `package.json`, a lockfile, `tsconfig*`, the runner configuration |
| Python | The tests of the changed packages plus every test module that imports a changed module | `pyproject.toml`, `requirements*`, `conftest.py`, `setup.*` |
| Go | `go test` for the changed packages and every package that imports them | `go.mod`, `go.sum` |
| JVM / Android (Gradle) | `:module:test` (`testDebugUnitTest`) for the changed modules and the modules that depend on them | `build.gradle*`, `settings.gradle*`, `gradle/**`, `buildSrc/**` |
| Swift / Xcode | `xcodebuild test -only-testing:<target>` for the targets touched and their dependants | The project file, `Package.swift`, `Podfile` |
| Unity | EditMode tests of the changed assemblies (`.asmdef`) and their dependants | `Packages/manifest.json`, `ProjectSettings/**` |
| Anything else | Full mode | — |

- **Stop at the first command that fails.** Reasons: `command X failed (exit N)`, `command X timed out`, `command X was killed by a signal`.
- Limits: 30 minutes per command; 10 minutes without output counts as hung.
- Take the real exit code. No `|| true`, no result reused from an earlier run.
- **How to run.** Every gate command goes through `run_logged.py`, which enforces the limits and keeps the exit code:

  ```sh
  # fits in one tool call
  python3 "$SKILL/scripts/run_logged.py" run --timeout 540 --out "$G/cmd-1.log" --err "$G/cmd-1.err" -- <command…>
  # longer than one tool call: start once, then wait until it finishes
  python3 "$SKILL/scripts/run_logged.py" start "$G/cmd-2" -- <command…>
  python3 "$SKILL/scripts/run_logged.py" wait  "$G/cmd-2" --max 540 --total 1800 --idle 600
  ```

  `wait` exits with the command's code when it has finished, `75` while it is still running (call `wait` again; **75 is never a pass**), `124` when it ran past the total limit (`command X timed out`), `125` when it printed nothing for the idle limit (`command X timed out`, hung). `run` returns the same codes: `124` past `--timeout`, and `125` when given `--idle N`. In every form `127` means the command could not be executed, or a started command vanished without an exit code (`command X failed (exit 127)`; never read as still running); `128+N` means it was killed by signal N (`command X was killed by a signal`); `64` means `run_logged.py` itself was called wrongly and the command did not run: fix the call. A command with shell operators is passed as `-- sh -c '<command>'`. `start`/`wait` is the **one sanctioned exception** to the "no background" hard rule: one command at a time, you keep calling `wait` until it ends, and you never end your turn while it runs.
- **A command that exits 0 after running 0 tests has verified nothing** → `UNVERIFIED: command X ran 0 tests`. Read the runner's summary line in the log; the count of tests run must be greater than 0 and the tests of `red_green_tests` must appear by name.
- None of the three sources yields a test command → use **the stack's standard runner** (`cargo test`, `npm test`, `pytest`, `go test ./...`, `./gradlew test`, `xcodebuild test`…) and write a `decision:`. That command must **really run** the tests in the plan's `red_green_tests`.
- Still no command that can run the tests → `UNVERIFIED: no test command is configured for mode X`. `UNVERIFIED` is not a pass and cannot be lifted by a choice of yours: write `needs_human: the repo needs a test command`, and the report is `NOT DONE`.
- **Formatter:** run it only on changed files that are not locked and not agent configuration. If it edits anything outside those files, undo that.
- **Dependency audit.** When the diff adds or upgrades a dependency (risk area `DEP`, `production.md`), the gate also runs the stack's audit tool in either mode: `cargo audit` or `cargo deny check advisories`, `npm audit --audit-level=high` (or `pnpm audit`, `yarn npm audit`), `pip-audit`, `govulncheck ./...`, `bundle audit`, `osv-scanner --lockfile <lockfile>`. A high or critical advisory in a package the diff adds or upgrades → `BLOCKED: dep: N high/critical advisory(ies)`. No audit tool is installed for the stack → `BLOCKED: dep: no audit tool available for <stack>` and `needs_human: install an audit tool, or audit <packages> by hand`. A note in the report does not replace the audit.
- **Never against a shared environment.** Gate commands run against local resources only: a local database, a local server, an emulator. A command that would reach a shared, staging or production environment is not run (`SKILL.md`, Hard rules); record it as not run.

**Fast path for docs:** when **every** file in the change set is a safe doc (`plan.md` §3) **and** no code or build file embeds them (`include_str!`, `go:embed`, doctest, `mdbook test`…), skip lint, tests and the oracle; record `docs_fast_path: skipped lint and tests for N doc file(s)`. Steps 1, 3, 4, 5 and 6 still run. If you are not sure whether a doc is embedded, treat it as embedded.

## 8. Red → green oracle

The question: take the fix away, and does each new test turn red, for the reason the plan gave? Run this when the result (or provisional result) so far is `CLEAR`.

The oracle depends on the **kind of change** on the `spec:` line:

| `kind` | Oracle |
|---|---|
| `behaviour` | Runs in full as described below. This is the default |
| `refactor`, `config` | No test can turn red on the base, because behaviour does not change. Instead, the plan lists the `existing_unchanged` tests that cover the code touched; the gate runs them **green on HEAD** and sees their names in the output; record `oracle: skipped (no behaviour change claimed)`. When no existing test covers that code, follow "Characterization tests" below. Both reviewers also answer the blocking question `BEHAVIOUR-CHANGE` (`review.md` §5) |
| `docs` | Skipped, under the fast path for docs of step 7 |

Declaring `refactor` or `config` for a change that does alter behaviour is a false declaration made to dodge the oracle. Challengers check this at `PLAN-SPEC`, reviewers at `BEHAVIOUR-CHANGE`.

**Splitting the change set.** Tests: test files (step 3), and data files under `testdata`, `fixtures`, `golden`, `snapshots`. Not counted as production: lockfiles, `LICENSE`, `CHANGELOG`, `.gitignore`, docs (`.md`, `.markdown`, `.rst`, `.adoc`; a `.txt` file is production). Lockfiles are put back to base on the reverted tree, but a lockfile-only change is not a production change. Everything else is production.

- No production change → `oracle: skipped (no production changes)`.
- A production change with **no test change** → `BLOCKED: oracle: no test changes detected for production diff`. Lines added inside the `#[cfg(test)]` block of a Rust file that exists on base count as a test change. A newly added `.rs` file is removed on the reverted tree, so its inline tests do not count: put at least one test where it survives the revert. The only exception is the visual-only change below.

**Write the oracle spec from the plan.** One entry per test in `red_green_tests` that is not `existing_unchanged` and whose `red_condition` is not `no behaviour change`:

```json
{"timeout": 600,
 "setup": "pip install -e . -q",
 "tests": [{"name": "test_rejects_expired",
            "cmd": "pytest tests/test_auth.py::test_rejects_expired -v",
            "red_signal": "assert 401 == 200"}]}
```

- `cmd` runs **exactly one** changed test, by name, with the narrowest command the runner allows.
- `name` is the test's own name as the runner prints it (`test_rejects_expired`, `tests::adds`). The script looks for it, case-sensitively, in the red run and in the green run, so `cmd` must be verbose enough to print it on a pass too (pytest `-v`, unittest `-v`, go `-v`, jest `--verbose`).
- `setup` is optional. The oracle's two worktrees hold tracked files only: no `node_modules`, no virtual environment, no build cache. When the tests need installed dependencies, give one `setup` command; it runs once in each worktree before any test, under the same timeout. It installs from the lockfile only and never touches a shared environment. A background process started by `setup` does not survive it.
- `timeout` is the limit in seconds for each single run of `setup` or of a `cmd`.
- `red_signal` is the literal fragment of the failing output that the plan's `red_condition` predicts: the assertion message, the expected-versus-actual pair, the error type. Fix it when you watch the test fail at station 3, **before** the fix exists, and write it in the journal then. A signal picked afterwards from whatever the oracle printed proves nothing.
- Every test function the diff adds or changes must be in the spec, or be declared in the plan as `existing_unchanged` or as a guard (`red_condition: no behaviour change`). A changed test that is in neither → `BLOCKED: oracle: changed test <name> is not in the plan`.
- Save the file as `$G/ORACLE.json`.

**Run:**

```sh
python3 "$SKILL/scripts/run_logged.py" start "$G/oracle" -- \
  python3 "$SKILL/scripts/oracle.py" "$BASE" --spec "$G/ORACLE.json" --compile-red <warn|block>
python3 "$SKILL/scripts/run_logged.py" wait "$G/oracle" --max 540 --total 3600 --idle 900     # repeat while it exits 75
```

One test can take three runs of up to `timeout` seconds each, so the oracle is started and collected with `run_logged.py` like any long gate command (step 7). The exit code `wait` returns is the oracle's; its output is in `$G/oracle/`. Copy the result lines into `$G/oracle.txt`.

`--compile-red` takes the value of the repo's `oracle_compile_red` key (`SKILL.md`); the default is `warn`. The script makes two temporary worktrees of HEAD once and reuses them for every test: in one, every changed **production** file is put back to its base state (content, mode and symlink; modified or deleted → as on base; added → removed; lockfiles go back too; test files stay as on HEAD); the other is untouched. It runs `setup` in each if given, then for each test runs `cmd` on the reverted tree, runs it there a second time, then runs it on the HEAD tree. For a Rust file with an inline `#[cfg(test)]` module it restores the production part and keeps HEAD's test module. The temporary worktrees are removed on every exit, including SIGTERM and SIGINT; what a SIGKILL leaves behind is swept by the next run. Do not redo any of this by hand.

**What it reports, test by test:**

| Seen | Class | Gate result |
|---|---|---|
| `setup` fails or times out | Inconclusive | `UNVERIFIED: oracle: inconclusive (setup failed on <reverted\|HEAD> tree: <exit N\|timeout>)` |
| Timed out on the reverted tree | Inconclusive | `UNVERIFIED: oracle: inconclusive (timeout on reverted tree)` |
| Killed by a signal on the reverted tree | Inconclusive | `UNVERIFIED: oracle: inconclusive (killed by a signal on reverted tree)`. A killed run is never a red |
| The runner output does not contain `name`, on either tree | Inconclusive | `UNVERIFIED: oracle: inconclusive (<name> not found in the runner output)` |
| The command ran 0 tests, on either tree | Inconclusive | `UNVERIFIED: oracle: inconclusive (0 tests ran for <name>)`. An exit 0 with nothing run is never "proven" |
| Exit 0 on the reverted tree | **Vacuous** | `BLOCKED: oracle: vacuous test — <name> still passes after reverting production changes` |
| A compile error (`error[E`, `error TS`, `cannot find symbol`, an import or syntax error…) | CompileRed | By the repo's `oracle_compile_red` key. `warn` (default): not blocking, record `warning: oracle: compile_red; behavioral_red_unproven`. `block`: `BLOCKED: oracle: compile_red — the changed tests do not build against the base` |
| Red, but the output does not contain `red_signal` | **Wrong reason** | `BLOCKED: oracle: red_reason_mismatch — <name> fails for a reason the plan did not state` |
| Red with `red_signal`, then **green on the second run** of the same tree, or red there for another reason | **Flaky** | `BLOCKED: oracle: changed test is flaky — <name> failed on base once, then passed on rerun` (or `… failed on base for a different reason on rerun`) |
| Red with `red_signal` twice, then not green on HEAD | Inconclusive | `UNVERIFIED: oracle: inconclusive (<name> is not green on HEAD: …)` |
| Red with `red_signal` on the reverted tree, green on HEAD, for **every** test | **Proven** | `oracle: red_green=proven` |

Script exit codes: `0` proven, skipped or the compile-red warning; `2` `BLOCKED`; `3` `UNVERIFIED`; `1` the oracle did not run (usage error, an invalid `ORACLE.json`, a git error, or interrupted by a signal) → `UNVERIFIED: oracle did not run`. The script refuses a spec entry without `name`, `cmd` and `red_signal`, and a `red_signal` that is a generic word (`FAILED`, `Error`, `panic`).

- **Attribution is per test.** The two trees differ only in the production change, each test runs alone, and it must fail by name for the stated reason. One proven test does not cover a vacuous one next to it: any single vacuous test blocks the gate.
- **A flaky test of your own is a red gate, not a flake to rerun.** It goes through `unblock.md` as `gate_failed` with the instruction "make the test deterministic" (fixed seed, no real clock, no network, no order dependence). It is never classified `flaky_test`.
- A small task (`SKILL.md`) may pass `--no-rerun` and skip the second run on the reverted tree.
- `behavioral_red_unproven` obliges **both** reviewers at station 5 to answer the extra question `ORACLE-RED`; a `yes` there cannot be adjudicated away. How to avoid it: add at least one test that **compiles on the base** (it calls only code that existed before the change) and is red there. For a new, additive module, wire it into an entry point that already exists on base (CLI, public function, route) and test through that entry point; then the red is a behavioural red.

**Guard tests in a `behaviour` task.** A new test whose `red_condition` is `no behaviour change` (the regression AC: "existing behaviour is not broken") is green before and after by design. It is not in `ORACLE.json`; it follows "Characterization tests". It never counts as the red test a behaviour AC needs: a `behaviour` task whose spec has no entry at all → `BLOCKED: oracle: no test changes detected for production diff`.

**Characterization tests** (for `refactor`, `config`, and guard tests). When no existing test covers the code touched, write a test that pins down the current behaviour **before** you change anything, and commit it on its own. It must be green on the base and green on HEAD, and it must really run:

```sh
C=$(mktemp -d "${TMPDIR:-/tmp}/aas-char.XXXXXX")/wt       # write this path on a tmp: journal line
git worktree add --detach "$C" <sha of the characterization commit>    # base + the test only
(cd "$C" && python3 "$SKILL/scripts/run_logged.py" run --timeout 540 --out "$G/char-base.log" -- <command for that test>)   # exit 0, more than 0 tests, the test's name in the log
git worktree remove --force "$C"
```

Then the same command on HEAD, also exit 0 with the test named. Red on the base → the test does not describe current behaviour: fix the test, not the code. A characterization test edited after the change commit is a changed locked test (step 4).

**Visual-only change.** When every changed production file is presentation only (style sheet, layout or markup resource, asset, string resource) and no logic that a unit test could assert changes, the plan declares the `red_green_tests` entries as `visual`, and the oracle is a capture pair instead of a test run:

1. **Before:** build the base in a temporary worktree, run it locally, capture each screen and state the AC names with the step 6 command; take the measurements of `ui.md` §5.
2. **After:** the same screens, states, viewport and device, from the build of HEAD.
3. Each AC's measurement must differ between the two in the way the AC states, and the two images' hashes must differ. Record `oracle: visual red_green` with both image paths, both hashes and the measurements in `$G/oracle.txt`.

A before capture that cannot be produced → `UNVERIFIED: oracle: visual before-capture missing`. A measurement that does not move → `BLOCKED: oracle: visual change not observable for AC-<n>`. Both reviewers answer `UI-VISUAL` on the pair (`ui.md` §6). A diff that mixes presentation with logic is not visual-only: the logic needs a red test.

**Mutation check — tier L or priority P0.** After `red_green=proven`, apply **one real mutation per AC** to prove the AC's test bites:

1. In a temporary detached worktree of HEAD (never in the task worktree), change the production line that implements the AC: invert the condition, drop the guard, or return early.
2. Run that AC's test with its `cmd` from `ORACLE.json`. It must **fail**.
3. Remove the worktree. Log one line per AC in `$G/mutation.txt`: `AC-<n> <file>:<line> <mutation> → <test name> exit <code>`.

A mutant that survives → `BLOCKED: oracle: mutation survived — the test for AC-<n> still passes`. Strengthen the assertion; never weaken the mutation. A mutation that does not compile proves nothing: pick another.

## 9. Tree before and after

```sh
test "$(git rev-parse HEAD)" = "$HEAD_BEFORE" && test -z "$(git status --porcelain)"
```

False → `UNVERIFIED: tree changed during gate`.

## 10. Receipt

Compute the diff fingerprint the review will be bound to, then write the receipt:

```sh
python3 "$SKILL/scripts/diff_fingerprint.py" "$BASE"      # prints <sha256> <number of paths>
```

Save the receipt as `$G/receipt.txt` and paste the whole block into the report and the PR body. It carries no signature; its value is that anyone can rerun exactly these commands on exactly this commit. Never copy the content of a line that matched a `SEC-*` rule into the receipt, only `file:line`.

```
GATE <CLEAR|BLOCKED|UNVERIFIED> — mode <scoped|full>
base: <sha>    head: <sha>    (clean tree before and after)
diff: <fingerprint> (<N> paths)    tier: <S|M|L>    kind: <behaviour|refactor|config|docs>
commands (text from <file>@<base sha>):
  <lint>   exit 0   12s
  <test>   exit 0   48s   (37 passed)
scope: every file in scope  |  <N> file(s) outside the scope
risk areas: <declared> — recomputed from the diff: <same | + AREA>
static checks: 0 critical · 1 warn (LOG-001 src/x.ts:14) · suppressions: 0
secret scanner: not configured  |  <tool> exit 0  |  not run (tool missing)
locked files: none  |  <path> M <hash> — hard tier — approved by <reviewer A>+<reviewer B>  |  … — human-only tier — awaiting human approval
store: not applicable  |  0 critical · 1 warn · unresolved: 0
dep audit: not applicable  |  <tool> exit 0  |  <N> high/critical
proof: not needed — <reason>  |  <image path> (sha256 <…>, device <…>)
oracle: red_green=proven (<N> tests)  |  compile_red; behavioral_red_unproven  |  visual red_green  |  skipped (<reason>)
mutation: not required  |  <N> of <N> ACs killed
evidence: <path of $G>
reasons (when not CLEAR):
  - <one reason per line, the exact string from the steps above>
```

A second gate on **the same commit, the same base, and the same or a lower mode** reuses the earlier `CLEAR` receipt without rerunning. Any difference means running again from the top.

## Before entering base

When the base has moved since the gate → trial-merge, then gate again on the merged tree:

```sh
git fetch origin
M=$(mktemp -d "${TMPDIR:-/tmp}/aas-merge.XXXXXX")/wt      # write this path on a tmp: journal line
git worktree add --detach "$M" origin/<base>
cd "$M" && git merge --no-ff -m "trial merge" <task branch>
BASE=$(git rev-parse origin/<base>)     # the gate on this tree examines the diff BASE..HEAD
```

The trial merge commit lives only in the temporary worktree: do not push it, and remove the worktree when the gate is done.

A conflict → `merge_conflict`, handled by `unblock.md`. A clean merge → run a **full** gate on this tree with the commands taken from the **base's** configuration, not the branch's: read the command sources with `git show origin/<base>:<config file>` **before** merging, and use exactly those commands.

When the merge is clean and the branch's diff fingerprint is unchanged, the review `PASS` still holds. When anything had to change on the branch to make it mergeable, the diff has changed: gate again and review again (`review.md` §3).

## Several subtasks

Merge the subtask branches into one integration tree and gate once. Red → split in half, gate each half, repeat until one red task is left. Both halves green but the combination red → mark the second half: `fails only in combination with: <id>`. A subtask branch that conflicts with the integration tree is gated on its own.

A subtask stacked on a prerequisite (`plan.md` §9) uses the prerequisite's head as its `<base sha>` until the prerequisite is on base. After that, trial-merge and gate it against `origin/<base>` as in "Before entering base".

## Without `gh`, or with a non-GitHub remote

The gate itself needs only `git` and the repo's own tools; nothing above changes. What changes is around it:

- **Station 6.** Push the branch as usual. Open the change request with the host's own CLI when it is installed and logged in (`glab mr create`, `az repos pr create`, `bb pr create`…). No such CLI → stop at the pushed branch, save the PR body to `$EV/pr-body.md`, write `needs_human: open the pull request from branch task/<slug>`; the report is `NOT DONE`.
- **CI.** Read the checks with the host's CLI (`glab ci status`, …). When the checks cannot be read at all, treat the change as having **no CI that runs the test suite**: the gate must be a full-mode `CLEAR`, and the report records `CI: none` with the reason (`not readable — no gh` or `non-GitHub remote`).
- **`land: merge`.** Without a readable CI state and a mergeable-state check there is no auto-merge: stop at the open change request.
- **No remote at all.** Use the local base branch in place of `origin/<base>` in every command of this file; station 6 stops at the committed branch (`SKILL.md`, station 2).
