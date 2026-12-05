# Checklists — the commands of each tier, in order

`next_step.py` is the driver: run it at every station boundary and do what it prints. It prints these same commands with the paths, shas and fingerprint filled in, and the step of this page it is on. This page is the map for reading ahead; the station text of `SKILL.md` and the reference named on each step stays the rule, and a step that does not apply to the task (no UI, no `land: merge`) is skipped as that text says.

The variables are those of `SKILL.md` (`ROOT`, `SKILL`, `EV`, `LOCK`, `RUNS`), plus `WT` (station 2), `BASE` and `G` (gate, "Before you start") and `W` (the call directory, its `tmp:` line). `<…>` is a value to fill in. A command that exits 2 or 64 was called wrongly: fix the call, write a `friction:` line, run it again.

```sh
python3 -B "$SKILL/scripts/next_step.py" --root "$ROOT" --slug <slug>                         # the driver
python3 -B "$SKILL/scripts/next_step.py" do <helper> --root "$ROOT" --slug <slug> <args…>      # its helpers
```

Shell functions and variables do not survive between tool calls: write each command out in full, with the real values (`gate.md`, "Before you start").

## Happy path per tier

The commands of a task that meets no failure, in order. Before each step run the driver, `python3 -B "$SKILL/scripts/next_step.py" --root "$ROOT" --slug <slug>`, and run what it prints: the same commands with every path, sha and flag filled in. Open a reference only when its output names one (a branch off this path); the blocks under "Shared blocks" hold each command in full.

### XS — happy path

1. START: `python3 -B "$SKILL/scripts/lock.py" acquire "$LOCK" --agent <agent>`; J `session: start <agent> <model>`; J `request: <verbatim>`; J `state: new → ready — taken`
2. `python3 "$SKILL/scripts/preflight.py" check --root "$ROOT" --author <agent> --out "$EV/preflight.json" --reuse <the newest earlier preflight.json>`; J its `preflight:` and `reviewer_down:` lines
3. J `derived:` (four lines); `python3 "$SKILL/scripts/memory.py" select "$ROOT/.aas/memory.md" --scope <path>` into `$EV/memory-selected.txt`; J `spec: …`
4. `python3 "$SKILL/scripts/check_plan.py" selfcheck "$ROOT/.aas/tasks/<slug>.plan.draft.md" --journal "$ROOT/.aas/tasks/<slug>.md" --repo "$ROOT" [--base <base ref>]` into `$EV/plan-selfcheck-w1-r1.json`: `tier: XS`
5. APPROVE: J `plan_approved: …`; `python3 "$SKILL/scripts/check_plan.py" verify-approved --journal "$ROOT/.aas/tasks/<slug>.md" --plan "$ROOT/.aas/tasks/<slug>.plan.md"`
6. WORKTREE: `git worktree add "$WT" -b task/<slug> origin/<base>`; `python3 -B "$SKILL/scripts/worktree_files.py" copy "$ROOT" "$WT"`; the frozen install (WORKTREE 3)
7. RED, per test: `python3 "$SKILL/scripts/run_logged.py" run --clean-env --touch "$LOCK" -- <the plan entry's cmd>` into `$EV/red-<test>.log`; J `red_seen: …`; the fix; green; commit with `Task: <slug>`
8. GATE 1–5: `python3 "$SKILL/scripts/static_check.py" "$BASE" HEAD --repo "$WT" --journal "$ROOT/.aas/tasks/<slug>.md"`; `python3 "$SKILL/scripts/locked_files.py" "$BASE" HEAD --repo "$WT"`; `python3 "$SKILL/scripts/store_check.py" --repo . --scoped-base "$BASE"`
9. GATE 7: `python3 "$SKILL/scripts/run_logged.py" start "$G/cmd-1" --register "$RUNS" --role <role> --source <FILE:LINE> --clean-env -- <command>`, then its `wait`
10. GATE 8–9: `python3 "$SKILL/scripts/check_plan.py" oracle-spec "$ROOT/.aas/tasks/<slug>.plan.md" --journal "$ROOT/.aas/tasks/<slug>.md" --timeout 600`; the oracle run `$G/oracle` (`oracle.py "$BASE" --spec "$G/ORACLE.json" --compile-red <block|warn>`), then its `wait`
11. MUTATE: `python3 "$SKILL/scripts/oracle.py" mutate --auto --base "$BASE" --spec "$G/ORACLE.json" --out "$EV/mutation-auto.json"` as the run `$G/mutation-auto`, then its `wait`; kind `behaviour`: every red→green AC kills an auto mutant, else `python3 "$SKILL/scripts/oracle.py" mutate --base "$BASE" --spec "$G/ORACLE.json" --ac AC-<n> --patch "$EV/mutation-AC-<n>.diff"` kills (also the patch for a file whose return or whose lines got no killed mutant: tier XS page, step 5)
12. GATE 11–12: `python3 "$SKILL/scripts/gate_receipt.py" "$G" --repo "$WT" --base "$BASE" --journal "$ROOT/.aas/tasks/<slug>.md" --plan "$ROOT/.aas/tasks/<slug>.plan.md" --mode scoped --runs "$G" --source <FILE:LINE> --runs-register "$RUNS"`; J `gate: CLEAR head=<sha> mode=scoped — …`
13. REVIEW 1–3: `python3 "$SKILL/scripts/mech_score.py" --static "$G/static.txt" --receipt "$G/receipt.txt"`; `python3 "$SKILL/scripts/numbered_diff.py"` on the diff; `python3 "$SKILL/scripts/check_review.py" plan-lists --plan "$ROOT/.aas/tasks/<slug>.plan.md" --diff "$W/io/diff.txt"`
14. One seat, an independent agent: `python3 -B "$SKILL/scripts/next_step.py" do bundle --root "$ROOT" --slug <slug> --agent <agent> --station review --seat a`, then the `start` and `wait` it prints (CALL 6–9)
15. REVIEW 5–6: `python3 "$SKILL/scripts/check_review.py" check --answer "$EV/review-w1-r1-<agent>.out" --run-dir "$W/io/review-<agent>" …`; `python3 "$SKILL/scripts/check_review.py" merge --a "$EV/review-w1-r1-<agent>.check.json" …`; J `review: …`
16. PR: the visibility read and, unless `PRIVATE` or `INTERNAL`, the PII scan of what will leave (PR); then `git push origin task/<slug>`; `gh pr create --base <base> --head task/<slug> --title "<title>" --body-file "$EV/pr-body.md"`; J `pr: #<n> <url>`; the XS evidence branch (Tier XS, step 7); the CI wait and its two files (PR); J `CI: …`
17. REPORT: `python3 "$SKILL/scripts/done_check.py" --journal "$ROOT/.aas/tasks/<slug>.md" --merged "$EV/review-merged.json" --receipt "$G/receipt.txt" --ev "$EV" …`; `$EV/report.md`; `python3 -B "$SKILL/scripts/done_check.py" report-check "$EV/report.md" --done-check "$EV/done-check.json" --receipt "$G/receipt.txt" --journal "$ROOT/.aas/tasks/<slug>.md" --repo "$ROOT"`; J `handover: DONE head=<sha> diff=<fingerprint> report=$EV/report.md`
18. J `session: end <agent> <model>`; `python3 -B "$SKILL/scripts/lock.py" release "$LOCK"`
19. After a human merges (DONE): `python3 "$SKILL/scripts/memory.py" promote "$ROOT/.aas/memory.md" --slug <slug>`; remove the worktree and branch

### S — happy path (safe docs only)

1. XS steps 1–6, with `tier: S` at step 4 and no install at step 6
2. The docs change; commit with `Task: <slug>`; J `state: running → gating — <sha> committed`
3. XS step 8 (GATE 1–5), then GATE 11–12 (`gate_receipt.py`, J `gate:`): no lint, tests, oracle or mutation (full mode has no docs fast path: GATE step 7 runs the suite)
4. XS steps 13–15 with the first agent of `reviewers.md`'s table as the one seat
5. XS step 16, with every evidence piece pushed to `aas-evidence/<slug>` and the bundle's summary comment on the PR (a missing bundle piece is a `done_check.py` item; the branch and the comment are checked by `report-check` from the report's `Evidence:` line)
6. REPORT with RETRO: `python3 "$SKILL/scripts/retro.py" "$ROOT/.aas/tasks/<slug>.md" --out "$EV/retro.md"`; then XS steps 17–19

### M — happy path

1. XS steps 1–4, with `tier: M` at step 4
2. CHALLENGE, two seats, until `CONVERGED`: per seat `python3 -B "$SKILL/scripts/next_step.py" do bundle --root "$ROOT" --slug <slug> --agent <agent> --station plan --seat <a|b>` and its `start`/`wait`; `python3 "$SKILL/scripts/check_plan.py" check "$ROOT/.aas/tasks/<slug>.plan.draft.md" --journal "$ROOT/.aas/tasks/<slug>.md" --answer <answer> --run-dir <run> --repo "$ROOT" [--base <base ref>]`; then `python3 "$SKILL/scripts/check_plan.py" merge --selfcheck <selfcheck> --a <check a> --b <check b>`; J `plan_round: …`
3. XS steps 5–12 (MUTATE: each red→green AC kills an auto mutant, else `python3 "$SKILL/scripts/oracle.py" mutate --base "$BASE" --spec "$G/ORACLE.json" --ac AC-<n> --patch "$EV/mutation-AC-<n>.diff"`)
4. XS steps 13–15 with two seats, `a` and `b`; `python3 "$SKILL/scripts/check_review.py" merge --a <check a> --b <check b> …`
5. XS step 16, with every evidence piece
6. REPORT with RETRO (S step 6), then XS steps 17–18
7. Under `land: merge`: per round `python3 -B "$SKILL/scripts/next_step.py" do bundle --root "$ROOT" --slug <slug> --agent <agent> --station merge --round <k>` and its `start`/`wait`; `python3 -B "$SKILL/scripts/check_review.py" verdict --answer "$EV/merge-r<k>-<agent>.out" --run-dir "$W/io/merge-r<k>-<agent>" …`; J `merge_verdict: …`; save `ci-checks.json` and `pr-view.json` again (PR), then XS step 17's `done_check.py` again with `--verdict "$EV/merge-verdict-r<k>.json"`; on `merge_ok: true` only, `gh pr merge <n> --squash|--merge|--rebase --match-head-commit <head sha>` through `run_logged.py run`
8. DONE (XS step 19)

### L — happy path

1. M steps 1–2, with `tier: L`
2. XS steps 5–11, then XS step 12 with `--mode full` and no `--scoped-base` at XS step 8
3. M steps 4–8, both seats independent, never a stand-in

## Shared blocks

**J — a journal line.** J `<prefix>: <text>` is `python3 -B "$SKILL/scripts/next_step.py" do journal --root "$ROOT" --slug <slug> <prefix> "<text>"` (the prefix without its colon): it checks the line against `SKILL.md`'s journal table and the journal so far, then appends it with the time; it refuses while a call is in flight. Every journal line is written this way, never by hand (`SKILL.md`, "States and the journal").

**START — station 0, every tier** (`SKILL.md` station 0; the tier is not known yet):

1. `mkdir -p "$ROOT/.aas/tasks"`; `EXC="$(git rev-parse --path-format=absolute --git-common-dir)/info/exclude"; grep -qxF '.aas/' "$EXC" 2>/dev/null || echo '.aas/' >> "$EXC"`
2. `python3 -B "$SKILL/scripts/lock.py" acquire "$LOCK" --agent <agent>` (3: stop; 4: a stale lock was replaced)
3. J `session: start <agent> <model>`, J `request: <verbatim>`, J `state: new → ready — taken`
4. `python3 "$SKILL/scripts/preflight.py" check --root "$ROOT" --author <agent> --out "$EV/preflight.json" --reuse <the newest $ROOT/.aas/tasks/*.evidence/preflight.json>` (no earlier file: leave `--reuse` out). Exit 2 or 3: stop as station 0 says. J one `preflight:` line per agent and each `reviewer_down:` line it printed; print `seats:` and `independence:` to the user.
5. J `derived: scope|priority|kind|base = …` (four lines); a bug: `$EV/repro.txt`; a cited issue: `$EV/request-ref-<id>.txt`
6. `python3 "$SKILL/scripts/memory.py" select "$ROOT/.aas/memory.md" --scope <path> [--scope <path>]… > "$EV/memory-selected.txt"`
7. J `spec: …` (its form: the journal table; `bugfix=y|n` is required, `y` for a bug fix)

**PLAN-SELF — the plan's self-check** (`plan.md` §4): write `$ROOT/.aas/tasks/<slug>.plan.draft.md`, then
`python3 "$SKILL/scripts/check_plan.py" selfcheck "$ROOT/.aas/tasks/<slug>.plan.draft.md" --journal "$ROOT/.aas/tasks/<slug>.md" --repo "$ROOT" [--base <base ref>] > "$EV/plan-selfcheck-w<k>-r<n>.json"` (`<base ref>`: `origin/<base>` when it resolves, else `<base>`; the same `--repo` and `--base` on every `check` of the wave). Its `tier:` is the predicted tier: go to that tier's page. A migration in `files_to_change` that drops or renames a column or field: J `expand_task: <slug|PR #n> — <what it expanded>` naming the merged expand step, or a big decision (`production.md`, DATA). After every new `spec:` or `narrowed:` line run it again (a new wave): a selfcheck or plan round older than the newest `spec:`/`narrowed:` line no longer approves, and `verify-approved` refuses it.

**APPROVE** (`plan.md` §8): `cp "$ROOT/.aas/tasks/<slug>.plan.draft.md" "$ROOT/.aas/tasks/<slug>.plan.md"`; J `plan_approved: <summary> sha256=<shasum -a 256 of the plan>`; `python3 "$SKILL/scripts/check_plan.py" verify-approved --journal "$ROOT/.aas/tasks/<slug>.md" --plan "$ROOT/.aas/tasks/<slug>.plan.md"` (exit 0).

**WORKTREE — station 2** (`SKILL.md` station 2):

1. `git fetch origin && git worktree add "$WT" -b task/<slug> origin/<base>` (an adopted PR: its own head branch, `SKILL.md` station 2)
2. `python3 -B "$SKILL/scripts/worktree_files.py" copy "$ROOT" "$WT"` (2: `needs_human`; 3: J `worktree_files: missing <entry>`)
3. `(cd "$WT" && python3 "$SKILL/scripts/run_logged.py" run --timeout 1800 --clean-env --touch "$LOCK" -- <the frozen install with no package scripts>)`

**RED — station 3, per red→green test** (`SKILL.md` station 3): J `snapshot: <sha>`; write the test; `cd "$WT" && python3 "$SKILL/scripts/run_logged.py" run --clean-env --touch "$LOCK" -- <the plan entry's cmd> > "$EV/red-<test>.log" 2>&1`; J `red_seen: <test> <git rev-parse HEAD> exit <n>`; the fix; the same test green; commit explicit paths with `Task: <slug>`; J `root_cause: …` (`bugfix=y`, before the review call); J `state: running → gating — <sha> committed`.

**GATE — station 4** (`gate.md`; full mode for tier L, under `land: merge`, or after `CI: none`):

1. `cd "$WT"; BASE=$(git -C "$WT" merge-base origin/<base> HEAD); git status --porcelain` (must print nothing); `G="$EV/gate-$(git rev-parse --short HEAD)"; mkdir -p "$G"`
2. `python3 "$SKILL/scripts/check_plan.py" selfcheck "$ROOT/.aas/tasks/<slug>.plan.md" --journal "$ROOT/.aas/tasks/<slug>.md" --repo "$ROOT" --base "$BASE" [--head <head sha>]` (`--head`: an adopted PR's head); `git ls-files -v | grep -E '^[a-zS] '` (step 1); `git diff --name-status -M "$BASE" HEAD` (step 2)
3. `python3 "$SKILL/scripts/static_check.py" "$BASE" HEAD --repo "$WT" --journal "$ROOT/.aas/tasks/<slug>.md" [--production-path <p>]… > "$G/static.txt"; echo "exit $?" >> "$G/static.txt"`, and each secret scanner the base configures (step 3); `DATA-002 critical <path>:<line>` with no merged `expand_task:` and you think it a false alarm: J `needs_human: set aside DATA-002 at <path>:<line> — <why>`
4. `python3 "$SKILL/scripts/locked_files.py" "$BASE" HEAD --repo "$WT" [--gate-file <script>]… [--production-path <p>]… > "$G/locked.txt"; echo "exit $?" >> "$G/locked.txt"`
5. `{ echo '$ store_check.py --repo . --scoped-base <base sha>'; python3 "$SKILL/scripts/store_check.py" --repo . --scoped-base "$BASE"; echo "exit $?"; } > "$G/store.txt" 2>&1` (full mode: no `--scoped-base` in either place)
6. UI only: the captures and measures of `ui.md` (step 6)
7. Scoped mode, when the test command does not compute the dependants itself (`gate.md` step 7, the per-stack table of the changed area's tests): first `python3 "$SKILL/scripts/run_logged.py" start "$G/dependants" --register "$RUNS" --clean-env -- <the stack's dependants command>` and its wait as below; the scoped test command then runs every test file its output names. Kind `refactor` or `config`: the plan's `existing_unchanged` tests run green on HEAD in a command verbose enough to print each test's name on a pass (pytest `-v`, unittest `-v`, `go test -v`, jest `--verbose`), or the receipt cannot find them. Per command of the base's sources: `python3 "$SKILL/scripts/run_logged.py" start "$G/cmd-<n>" --register "$RUNS" --role <role> --source <FILE:LINE | standard | .aas/config:<line>> --clean-env -- <command…>` (`standard`: the stack's default runner, its manifest on the base; `.aas/config:<line>`: a `gate_cmd:` line), then `python3 "$SKILL/scripts/run_logged.py" wait "$G/cmd-<n>" --max 540 --total <gate_total_minutes × 60, default 3600> --idle 1200 --touch "$LOCK"` until it is not 75. Full mode: each `test` and `full-lint` command comes from a CI workflow line, a `gate_cmd:` line or `standard` (a Makefile or `package.json` target only when the plan's `cmd_source` names it; a `cmd_source` must exist on the base, `check_plan.py` refuses a new one), starts at the worktree's top (`go test ./...`, cargo `--workspace`), and is its source line's command as written, adding only verbose, cache-bust, no-color, report-file, coverage or whole-tree words (no path, `-k`, `--tests`, `--filter`, `-run`, no `NAME=value` the source does not set, no Make variable that selects) and no `--pass-env` of a variable that carries runner options or a selection (`PYTEST_ADDOPTS`, `GOFLAGS`, `GTEST_FILTER`, `*_OPTS`…), else `UNVERIFIED` (`gate.md` step 7). Optional: the same command on a base worktree as `$G/base-cmd-<n>`; the head then may not run fewer tests (`(<n> tests; base <m>)`). The test count comes from the runner's summary or a JUnit XML report the run writes inside its run directory, with no DOCTYPE or entity (`--junit cmd-<n>=<path>` at step 11; a failed case in it is `BLOCKED`), else TAP lines with a `1..<n>` plan, else the human's `count_pattern:` of `.aas/config`; no count is `UNVERIFIED`
8. `python3 "$SKILL/scripts/check_plan.py" oracle-spec "$ROOT/.aas/tasks/<slug>.plan.md" --journal "$ROOT/.aas/tasks/<slug>.md" --timeout 600 --setup "<setup command>" > "$G/ORACLE.json.tmp" && mv "$G/ORACLE.json.tmp" "$G/ORACLE.json"`
9. Kind `behaviour`: `python3 "$SKILL/scripts/run_logged.py" start "$G/oracle" --register "$RUNS" --clean-env -- python3 "$SKILL/scripts/oracle.py" "$BASE" --spec "$G/ORACLE.json" --compile-red <block|warn> [--deps-from "$WT"]`, then `python3 "$SKILL/scripts/run_logged.py" wait "$G/oracle" --max 540 --total 3600 --idle 900 --touch "$LOCK"` (`--deps-from "$WT"`, here and on both `mutate` calls, only after a human approved the install with package scripts, `SKILL.md` station 2)
10. MUTATE (when the tier page asks): `python3 "$SKILL/scripts/run_logged.py" start "$G/mutation-auto" --register "$RUNS" --clean-env -- python3 "$SKILL/scripts/oracle.py" mutate --auto --base "$BASE" --spec "$G/ORACLE.json" [--tests "$G/guard-tests.json"] --out "$EV/mutation-auto.json" [--deps-from "$WT"]` (`--tests`: kind `refactor` or `config`, an adopted PR not of kind `behaviour`), then `python3 "$SKILL/scripts/run_logged.py" wait "$G/mutation-auto" --max 540 --total 3600 --idle 900 --touch "$LOCK"`; an AC with no killed auto mutant: `python3 "$SKILL/scripts/run_logged.py" start "$G/mutation-AC-<n>" --register "$RUNS" --clean-env -- python3 "$SKILL/scripts/oracle.py" mutate --base "$BASE" --spec "$G/ORACLE.json" --ac AC-<n> --patch "$EV/mutation-AC-<n>.diff" [--deps-from "$WT"]`, then `python3 "$SKILL/scripts/run_logged.py" wait "$G/mutation-AC-<n>" --max 540 --total 3600 --idle 900 --touch "$LOCK"` (`gate.md` step 8)
11. `python3 "$SKILL/scripts/gate_receipt.py" "$G" --repo "$WT" --base "$BASE" --journal "$ROOT/.aas/tasks/<slug>.md" --plan "$ROOT/.aas/tasks/<slug>.plan.md" --mode <scoped|full> --runs "$G" --source <FILE:LINE | standard | .aas/config:<line>>… (one per source line used) [--gate-file <path>]… --runs-register "$RUNS" [--proof-not-needed "<reason>"] [--junit cmd-<n>=<path>]… [--coverage "<n>%"] [--data002-set-aside <path>:<line>=N<k>]…` (`--coverage` only from a coverage tool's own line in a `cmd-<n>` log: measured or nothing, never a floor; the receipt prints it `of changed lines` only from a changed-lines report such as diff-cover, else `of all lines (whole run)`; when the base configures a changed-lines tool — diff-cover in CI or `coverage_cmd:` in `.aas/config` — a missing changed-lines figure is `UNVERIFIED`: run it as a `cmd-<n>` (`--source .aas/config:<line>` for `coverage_cmd:`) and pass `--coverage "<n>% of changed lines"`, `gate.md` step 10; `--data002-set-aside` only for a `set aside DATA-002` line closed in the approval form)
12. J `gate: <result> head=<sha> mode=<mode> — <reason>`. A `waiting: <kind> <name> · …` line on the receipt: per source, J its `needs_human:` line — `secrets <tool>` → `needs_human: run <tool> for SECRETS`; `sast <tool>` → `needs_human: run <tool> for SAST`; `prod <AREA>` → `needs_human: run <what> for <AREA>` (`DEP`: `needs_human: run a dependency audit for <manifest>`); `ui <item>` → `needs_human: measure <item> on <screen> — <reason>` (all items of a screen: `needs_human: UI measures for <screen> — <reason>`). The `PERF` area active: J `needs_human: run load test <what> — <where>` (`production.md`; `load test not run` blocks the merge until it is closed). A store build whose diff touches sign-in (`STORE-DEMO`, `store.md` §4), whether or not it shows a demo path: J `needs_human: provide a store demo account — <app or screen>`. A receipt line `store: pre-existing critical (not this diff): <ids>` (scoped mode: a merge blocker, not a gate block): J `needs_human: fix pre-existing store issue <id> in its own task` per id. Each closes only as `unblocked: N<k> — approved by <human>`, written after the newest `gate:` line (secrets, sast, prod, load test, store demo account) or the newest `review:` line (ui), never by any other closing; an older closing is written again for the same `N<k>` (`unblock.md`, "Gate results that are not ladder cases"). Not `CLEAR`: `python3 -B "$SKILL/scripts/budget.py" "$ROOT/.aas/tasks/<slug>.md" --gate-dir "$G"`, then `unblock.md`

**CALL — one call to another agent** (`reviewers.md`, "Preparing a call", steps 1–5 and "After each call"):

1. Once per task: `W=$(cd "$(mktemp -d "${TMPDIR:-/tmp}/aas-<slug>.XXXXXX")" && pwd -P); mkdir -p "$W/a" "$W/b" "$W/io"`; J `tmp: <the path>`
2. The seat's checkout (`<s>` is `a` or `b`; the head copy only for a review): `{ echo .; python3 "$SKILL/scripts/locked_files.py" --print-checkout-excludes; } > "$W/io/checkout-paths.txt"`; `git -C "$ROOT" worktree add --no-checkout --detach "$W/<s>/base" <base sha>`; `git -C "$W/<s>/base" checkout -q <base sha> --pathspec-from-file="$W/io/checkout-paths.txt"`; `mkdir -p "$W/<s>/base/.aas" && git -C "$W/<s>/base" ls-files > "$W/<s>/base/.aas/files.txt"`; review: `git -C "$ROOT" worktree add --no-checkout --detach "$W/<s>/base/.aas/head" <head sha>`; `git -C "$W/<s>/base/.aas/head" checkout -q <head sha> --pathspec-from-file="$W/io/checkout-paths.txt"`
3. The blocks: `python3 "$SKILL/scripts/build_prompt.py" request-block --journal "$ROOT/.aas/tasks/<slug>.md" > "$W/io/request.txt"`; `python3 "$SKILL/scripts/build_prompt.py" spec-block --journal "$ROOT/.aas/tasks/<slug>.md" > "$W/io/spec.txt"`; `python3 "$SKILL/scripts/build_prompt.py" decisions-block --journal "$ROOT/.aas/tasks/<slug>.md" > "$W/io/decisions.txt"`; the station's other blocks (`reviewers.md` step 1, the table)
4. The prompt (the station's command below, with `--out "$W/io/<station>-<agent>.prompt.md"`), then `cp "$W/io/<station>-<agent>.prompt.md" "$W/<s>/base/.aas/<station>-<agent>.prompt.md"`; or `python3 -B "$SKILL/scripts/next_step.py" do bundle --root "$ROOT" --slug <slug> --agent <agent> --station <station> --seat <s>` (a merge verdict: `--round <k>`), which checks the prompt and the checkout, makes the copy and prints the exact `start` and `wait` of steps 6 and 7
5. `python3 -B "$SKILL/scripts/next_step.py" do ro-state --root "$ROOT" --slug <slug>` (writes `$W/io/ro_state.sh`, step 4), then `sh "$W/io/ro_state.sh" > "$W/io/ro-before.txt" 2>&1`
6. `cd "$W/<s>/base" && python3 "$SKILL/scripts/run_logged.py" start "$W/io/<station>-<agent>" --err "$W/io/<station>-<agent>.err" --register "$RUNS" -- python3 "$SKILL/scripts/preflight.py" wrap --preflight "$EV/preflight.json" --agent <agent> --dir "$W/<s>" -- <the agent's command, reviewers.md "The call commands">` — start every seat before collecting any
7. `python3 "$SKILL/scripts/run_logged.py" wait "$W/io/<station>-<agent>" --max 540 --total 900 --idle 960 --touch "$LOCK"` until it is not 75, alternating between seats
8. `sh "$W/io/ro_state.sh" > "$W/io/ro-after.txt" 2>&1; diff "$W/io/ro-before.txt" "$W/io/ro-after.txt"` (no output)
9. `cp "$W/io/<station>-<agent>/out.log" "$EV/<station>-w<k>-r<n>-<agent>.out"`; the station's check below; J `call: <role> <agent> <model> <result> <evidence file> run=$W/io/<station>-<agent> nonce=<nonce> start=<iso> elapsed=<s>`

**CHALLENGE — one plan round** (`plan.md` §5–§7), per seat CALL with station `plan` and the prompt
`python3 "$SKILL/scripts/build_prompt.py" --station plan --agent <agent> --read-budget <n> --selfcheck "$EV/plan-selfcheck-w<k>-r<n>.json" --block REQUEST="$W/io/request.txt" [--block REQUEST_REF="$EV/request-ref-<id>.txt"]… --block SPEC="$W/io/spec.txt" --block DECISIONS="$W/io/decisions.txt" --block PLAN="$W/io/plan.txt" --spill-dir "$W/<s>/base/.aas/blocks" --out "$W/io/plan-<agent>.prompt.md"`, then
`python3 "$SKILL/scripts/check_plan.py" check "$ROOT/.aas/tasks/<slug>.plan.draft.md" --journal "$ROOT/.aas/tasks/<slug>.md" --answer "$EV/plan-w<k>-r<n>-<agent>.out" --run-dir "$W/io/plan-<agent>" --repo "$ROOT" [--base <base ref>] [--previous "$EV/plan-round-w<k>-r<n-1>.json"] > "$EV/plan-check-w<k>-r<n>-<agent>.json"`; after both seats
`python3 "$SKILL/scripts/check_plan.py" merge --selfcheck "$EV/plan-selfcheck-w<k>-r<n>.json" --a "$EV/plan-check-w<k>-r<n>-<agent a>.json" (--b "$EV/plan-check-w<k>-r<n>-<agent b>.json" | --single "<reason>") [--previous "$EV/plan-round-w<k>-r<n-1>.json"] > "$EV/plan-round-w<k>-r<n>.json"`; `cp "$ROOT/.aas/tasks/<slug>.plan.draft.md" "$EV/plan-draft-w<k>-r<n>.md"`; J its `plan_round_line`. Not `CONVERGED`: fix, PLAN-SELF, next round.

**REVIEW — station 5** (`review.md`), per seat CALL with station `review` (the head copy included):

1. `python3 "$SKILL/scripts/mech_score.py" --static "$G/static.txt" --receipt "$G/receipt.txt" > "$EV/mech-score.json"`; `$EV/signatures.txt` (`review.md` §3)
2. `git -C "$WT" diff <receipt base> <receipt head> | python3 "$SKILL/scripts/numbered_diff.py" > "$W/io/diff.txt"`
3. `python3 "$SKILL/scripts/check_review.py" plan-lists --plan "$ROOT/.aas/tasks/<slug>.plan.md" --diff "$W/io/diff.txt" --signatures "$EV/signatures.txt" --derived-signatures "$EV/signatures-derived.txt" > "$W/io/plan-lists.txt"`; `$W/io/receipt.txt`: the `RECEIPT` block (`reviewers.md`, the table)
4. `python3 "$SKILL/scripts/build_prompt.py" --station review --agent <agent> --read-budget <12 + 4 per changed file, at most 60> --block REQUEST="$W/io/request.txt" --block SPEC="$W/io/spec.txt" --block DECISIONS="$W/io/decisions.txt" --block PLAN="$ROOT/.aas/tasks/<slug>.plan.md" --block PLAN_LISTS="$W/io/plan-lists.txt" --block RECEIPT="$W/io/receipt.txt" --block DIFF="$W/io/diff.txt" [--block REQUEST_REF="$EV/request-ref-<id>.txt"] [--block REQUEST_REF_2=…]… [--block AREA_EVIDENCE="$W/io/area-evidence.txt"] --spill-dir "$W/<s>/base/.aas/blocks" --out "$W/io/review-<agent>.prompt.md"` (`REQUEST_REF`: each file of the spec's `request_ref=`; `AREA_EVIDENCE`: an active risk area's evidence, `python3 "$SKILL/scripts/build_prompt.py" area-evidence-block --receipt "$G/receipt.txt" --ev "$EV" > "$W/io/area-evidence.txt"` — an `evidence:` citation counts only for a file this block sent; round 2 on: `--block PRIOR_FINDINGS="$W/io/prior-findings.txt"`)
5. After the call: `python3 "$SKILL/scripts/check_review.py" check --answer "$EV/review-w<k>-r<n>-<agent>.out" --run-dir "$W/io/review-<agent>" --diff "$W/io/diff.txt" --receipt "$G/receipt.txt" --spec "$W/io/spec.txt" --request "$W/io/request.txt" [--request-ref "$EV/request-ref-<id>.txt"]… --plan "$ROOT/.aas/tasks/<slug>.plan.md" --signatures "$EV/signatures.txt" --derived-signatures "$EV/signatures-derived.txt" --prompt "$W/io/review-<agent>.prompt.md" --journal "$ROOT/.aas/tasks/<slug>.md" --mechanical <mech-score.json's mechanical> --ev "$EV" --repo "$WT" --base <base sha> --head <head sha> --model <model> [--stand-in] > "$EV/review-w<k>-r<n>-<agent>.check.json"` (round 2 on: `--prior <n> --prior-findings "$W/io/prior-findings.txt" --prior-severity F<k>=<P0|P1|P2>`…)
6. `python3 "$SKILL/scripts/check_review.py" merge --a "$EV/review-w<k>-r<n>-<agent A>.check.json" [--b "$EV/review-w<k>-r<n>-<agent B>.check.json"] --head <head sha> --diff <the receipt's diff fingerprint> --receipt "$G/receipt.txt" --journal "$ROOT/.aas/tasks/<slug>.md" [--one-independent "<reason>"] > "$EV/review-merged.json"`; J one `review:` line per reviewer; a passing result: J `state: gating → review — review <result>`
7. A rejection: J `audit_rework: …`, fix, RED/GATE again (`review.md` §11). A line that changes the request after the review calls (the earliest of the seats' newest `call: review` lines): REVIEW again on the same head, no new gate (`SKILL.md` station 5).

**PR — station 6** (`SKILL.md` station 6), in this order: write the body (`handover.md`, "PR body"; tier XS too: `receipt_sha256: <sha256 of $G/receipt.txt>` and every `decision:` line verbatim) as `$EV/pr-body.md`; `python3 "$SKILL/scripts/run_logged.py" run --timeout 120 --touch "$LOCK" --out "$EV/repo-visibility.json" --err "$EV/repo-visibility.err" -- gh repo view --json visibility`, and unless it says `PRIVATE` or `INTERNAL`, `python3 -B "$SKILL/scripts/done_check.py" pii-scan --log "$EV/pii-scan.jsonl" "$EV/bundle" "$EV/pr-body.md"` (no visibility file counts as public; exit 1 or 2: push and post nothing, `handover.md`, "Personal data on a public repo"); only then `git push origin task/<slug>`; `gh pr create --base <base> --head task/<slug> --title "<title>" --body-file "$EV/pr-body.md"`; J `pr: #<n> <url>`; the tier's evidence pieces; `python3 "$SKILL/scripts/run_logged.py" start "$EV/ci-watch" --register "$RUNS" -- gh pr checks <n> --watch` and `python3 "$SKILL/scripts/run_logged.py" wait "$EV/ci-watch" --max 540 --total <ci_wait_minutes × 60> --touch "$LOCK"`; `python3 "$SKILL/scripts/run_logged.py" run --timeout 120 --touch "$LOCK" --out "$EV/ci-checks.json" --err "$EV/ci-checks.err" -- gh pr checks <n> --json name,state,workflow,link`; the same with `--out "$EV/pr-view.json" --err "$EV/pr-view.err" -- gh pr view <n> --json state,headRefOid,reviews,mergeable,body`; J `CI: …`.

**REPORT — station 7** (`handover.md`):

1. `python3 "$SKILL/scripts/done_check.py" --journal "$ROOT/.aas/tasks/<slug>.md" --merged "$EV/review-merged.json" --receipt "$G/receipt.txt" --ev "$EV" --head <head sha> --fingerprint <sha256> --ci-file "$EV/ci-checks.json" --pr-file "$EV/pr-view.json" --repo "$ROOT" > "$EV/done-check.json"; echo "exit $?"`
2. Per new lesson: `python3 "$SKILL/scripts/memory.py" add "$ROOT/.aas/memory.md" --key <kind>:<key> --scope '<glob>' --conf <n> --text '<text>' --pending <slug>`
3. RETRO (when the tier page asks): `python3 "$SKILL/scripts/retro.py" "$ROOT/.aas/tasks/<slug>.md" --out "$EV/retro.md"`
4. `$EV/report.md`: line 1 from `done-check.json` `report_first_line`, line 3 with the independence level, and in section 1 `plan: plan checked by one challenger — <reason>` when the converged `plan_round:` line says `(one challenger)`; `python3 -B "$SKILL/scripts/done_check.py" report-check "$EV/report.md" --done-check "$EV/done-check.json" --receipt "$G/receipt.txt" --journal "$ROOT/.aas/tasks/<slug>.md" --repo "$ROOT"` (exit 1: fix what its `problems` list); section 7 carries the `Approvals:` lines (`Approvals: none` when there are none); print it; unless the repo is `PRIVATE` or `INTERNAL`, the PR block's pii-scan again (with `--log`); `gh pr edit <n> --body-file "$EV/pr-body.md"`, then save `pr-view.json` again (the PR block's command); J `handover: <DONE|DONE_WITH_WATCH|NOT DONE> head=<sha> diff=<fingerprint> report=$EV/report.md` (`handover_token` of `done-check.json`: `DONE_WITH_WATCH` when line 1 is `DONE WITH WATCH`)
5. J `session: end <agent> <model>`; `python3 -B "$SKILL/scripts/lock.py" release "$LOCK"`

**DONE — station 8** (`SKILL.md` station 8), once the change is on the base and no `needs_human:` line is open (after `DONE_WITH_WATCH`: once a human closed the post-merge watch line): `python3 "$SKILL/scripts/memory.py" promote "$ROOT/.aas/memory.md" --slug <slug>`; `python3 "$SKILL/scripts/memory.py" reinforce "$ROOT/.aas/memory.md" --key <key>` (each line the report's section 4 names); `python3 "$SKILL/scripts/memory.py" prune "$ROOT/.aas/memory.md"`; `git -C "$ROOT" worktree remove "$WT"`; `git -C "$ROOT" branch -D task/<slug>`; `git -C "$ROOT" worktree prune`; remove the call checkouts and the `tmp:` paths. A PR closed unmerged: `python3 "$SKILL/scripts/memory.py" drop "$ROOT/.aas/memory.md" --slug <slug>`.

## Tier XS

1. (station 0) START
2. (station 1) PLAN-SELF; `tier: XS`, no challenger; APPROVE
3. (station 2) WORKTREE
4. (station 3) RED, for each red→green test
5. (station 4) GATE, whole: steps 1–9, then MUTATE with no `--tests` for kind `behaviour` (with `--tests` for `refactor`): each changed production file that has a mutant needs a killed one; in a `behaviour` change also every red→green AC kills an auto mutant, else its own killing `mutation-AC-<n>` patch, each file whose added lines return a value a killed return mutant, else a killing patch that changes that return, and each changed production file with no mechanical mutant a killed mutant or a killing AC patch that changes it; then steps 11–12
6. (station 5) REVIEW with one seat, an independent agent, never a stand-in; `merge --a` only. `PLAN-TEST` answered `yes` or a `PLAN-TEST` finding → J `state: gating → ready — tier XS PLAN-TEST failed`, back to PLAN-SELF with `tier: M` and the M page
7. (station 6) PR, with the evidence branch `aas-evidence/<slug>` holding only `receipt.txt`, `oracle.txt`, `mutation-auto.json` and the review check files (after the PII scan on a public repo), no bundle and no images
8. (station 7) REPORT, with no retro and no bundle piece; line 3 `Ready to merge — tier XS: a human clicks merge`; last the `Evidence:` line, which names `aas-evidence/<slug>` (`… · evidence branch: aas-evidence/<slug> @ <sha>`, or `not pushed (<reason>)`, `handover.md`)
9. (station 8) DONE, after a human merges

## Tier S (safe docs only)

1. (station 0) START
2. (station 1) PLAN-SELF; `tier: S`, no challenger; APPROVE
3. (station 2) WORKTREE (no install needed for docs)
4. (station 3) The docs change; commit with `Task: <slug>`; J `state: running → gating — <sha> committed`
5. (station 4) GATE steps 1–6 and 11–12 only: no lint, tests, oracle or mutation (full mode: the test suite runs too, step 7; no oracle)
6. (station 5) REVIEW with one seat, the first agent of `reviewers.md`'s table; `merge --a` only
7. (station 6) PR, with every evidence piece: the evidence branch, the bundle and its summary comment (S step 5)
8. (station 7) REPORT with RETRO; line 3 `Ready to merge — tier S: a human clicks merge`
9. (station 8) DONE, after a human merges

## Tier M

1. (station 0) START
2. (station 1) PLAN-SELF; `tier: M`; CHALLENGE rounds, two seats (one with `--single` only when a seat is empty by policy, `plan.md` §5), until `CONVERGED`; a big decision on the way: `SKILL.md`, "How to vote"; APPROVE
3. (station 2) WORKTREE
4. (station 3) RED, for each red→green test
5. (station 4) GATE, whole: steps 1–9, MUTATE (kind `behaviour`: each red→green AC kills an auto mutant, else its own `--patch`, each file whose added lines return a value has a killed return mutant or a killing patch that changes that return, and each changed production file with no mechanical mutant a killed mutant or a killing AC patch that changes it; `refactor`, `config`, an adopted PR: `--tests`, a kill in each changed production file), steps 11–12
6. (station 5) REVIEW with two seats. At independence 1 seat b is a stand-in where `reviewers.md` allows one (`check … --stand-in`): two `PASS` seats are recorded as `PASS (one independent reviewer)`, a human reviews the diff, no auto-merge. Else `--one-independent "<reason>"`
7. (station 6) PR, with every evidence piece
8. (station 7) REPORT with RETRO
9. (station 7, closing step 5) Under `land: merge` with every condition of that key: the merge verdict and the merge (`handover.md`, closing step 5; `reviewers.md`, "The merge verdict"): CALL with station `merge-r<k>`, then `python3 -B "$SKILL/scripts/check_review.py" verdict --answer "$EV/merge-r<k>-<agent>.out" --run-dir "$W/io/merge-r<k>-<agent>" --receipt "$G/receipt.txt" --head <PR head> --diff <fingerprint> --numbered-diff "$EV/merge-diff-r<k>.txt" --ci-file "$EV/ci-checks.json" --prompt "$W/io/merge-r<k>-<agent>.prompt.md" --repo "$WT" > "$EV/merge-verdict-r<k>.json"`; J `merge_verdict: …`; save `ci-checks.json` and `pr-view.json` again (PR), then REPORT step 1 again with `--verdict "$EV/merge-verdict-r<k>.json"`; only on `merge_ok: true`: `gh pr merge <n> --squash|--merge|--rebase --match-head-commit <head sha>` through `run_logged.py run`
10. (station 8) DONE

## Tier L

1. (station 0) START
2. (station 1) PLAN-SELF; `tier: L`; CHALLENGE rounds as tier M; APPROVE
3. (station 2) WORKTREE
4. (station 3) RED, for each red→green test
5. (station 4) GATE in full mode (`--mode full`, no `--scoped-base`; every test and full-lint command as its source line gives it, GATE step 7): steps 1–9, MUTATE as tier M, steps 11–12
6. (station 5) REVIEW with two independent seats, never a stand-in; a seat empty by policy: `--one-independent "<reason>"`, a human reviews the diff
7. (station 6) PR, with every evidence piece
8. (station 7) REPORT with RETRO
9. (station 7, closing step 5) The merge verdict and the merge as tier M step 9
10. (station 8) DONE

## Every tier, on failure

- A red gate, a conflict, a CLI error: `python3 -B "$SKILL/scripts/budget.py" "$ROOT/.aas/tasks/<slug>.md" (--gate-dir "$G" | --log <file>)`, then `unblock.md` T1. Exit 1 (the steps, the active minutes or the wall clock — `task_wall_hours`, at most 24 h — is spent): J `budget_exceeded: <detail> (steps <a>/10, active <m>/<limit> min, wall <h>/<n> h)` with the numbers of its last line, and the `needs_human:` line it printed, then T5.
- `diff_too_large` (`check_plan.py selfcheck` exit 2 at station 1: more than 20 production files in `files_to_change`; or `check_review.py plan-lists`/`check` at station 5): J `unblock[T4] stuck digest=<digest>: diff_too_large — split the change`; J one `split: <sub slug>[ after <sub slug>] — <title>` per subtask; J `state: <current> → split — <n> subtasks`; then the driver, which drives the first subtask that is not `done`. The root's `state: split → done — <n> subtasks done` comes only when every subtask is `done`; a subtask that is too large again: J `unblock[T5] stuck digest=<digest>: diff_too_large — subtask depth limit reached` (`unblock.md`, T4).
- Blocked before a PR or a review result (T5 stop, a direct exit): J `state: <current> → blocked — <reason>`; `python3 -B "$SKILL/scripts/done_check.py" --journal "$ROOT/.aas/tasks/<slug>.md" --receipt "$G/receipt.txt" --ev "$EV" --head <head sha> --fingerprint <sha256> --no-forge "blocked before its PR" --repo "$ROOT" > "$EV/done-check.json"` (no `--merged` while no review result exists); the `NOT DONE` report (`[blocked]` and `Tried:` lines, `unblock.md` T5); `python3 -B "$SKILL/scripts/done_check.py" report-check "$EV/report.md" --done-check "$EV/done-check.json" --receipt "$G/receipt.txt" --journal "$ROOT/.aas/tasks/<slug>.md" --repo "$ROOT"`; J `handover: NOT DONE head=<sha> diff=<fingerprint> report=$EV/report.md`; a stop not for `infra` or `budget_exceeded`: J the change-of-author `needs_human:` line (`reviewers.md`). After the user's `unblocked:` line: J `state: blocked → ready — unblocked: <their words>`, then the driver.
- Queue mode ("merge #611 → #621"): the driver with `--slug land-<YYYYMMDD-HHMM>` takes the queue's own lock, writes `land_queue:`, drives each PR's task in order and its `land_item:` line, then the final queue report (`handover.md`, "Landing open PRs").
- T3 by a subagent: before the hand-off `T3BASE=$(git -C "$WT" rev-parse HEAD)`; before committing its work, `python3 -B "$SKILL/scripts/worktree_files.py" scope --plan "$ROOT/.aas/tasks/<slug>.plan.md" --repo "$WT" --base "$T3BASE"` must exit 0, each listed path reverted with `git restore --source="$T3BASE" --staged --worktree -- <path>` (`unblock.md`, T3).
- Resuming: `python3 "$SKILL/scripts/run_logged.py" pending "$RUNS"` before any other git command (`SKILL.md`, "Resuming an unfinished task"), then the driver.
