# Checklists — the commands of each tier, in order

`next_step.py` is the driver: run it at every station boundary and do what it prints. It prints these same commands with the paths, shas and fingerprint filled in, and the step of this page it is on. This page is the map for reading ahead; the station text of `SKILL.md` and the reference named on each step stays the rule, and a step that does not apply to the task (no UI, no `land: merge`) is skipped as that text says.

The variables are those of `SKILL.md` (`ROOT`, `SKILL`, `EV`, `LOCK`, `RUNS`), plus `WT` (station 2), `BASE` and `G` (gate, "Before you start") and `W` (the call directory, its `tmp:` line). `<…>` is a value to fill in. A command that exits 2 or 64 was called wrongly: fix the call, write a `friction:` line, run it again.

```sh
python3 -B "$SKILL/scripts/next_step.py" --root "$ROOT" --slug <slug>                         # the driver
python3 -B "$SKILL/scripts/next_step.py" do <helper> --root "$ROOT" --slug <slug> <args…>      # its helpers
```

Shell functions and variables do not survive between tool calls: write each command out in full, with the real values (`gate.md`, "Before you start").

## Shared blocks

**J — a journal line.** J `<prefix>: <text>` is `python3 -B "$SKILL/scripts/next_step.py" do journal --root "$ROOT" --slug <slug> <prefix> "<text>"` (the prefix without its colon): it checks the line against `SKILL.md`'s journal table and the journal so far, then appends it with the time; it refuses while a call is in flight. The same by hand: `printf '%s <prefix>: <text>\n' "$(date -u +%Y-%m-%dT%H:%MZ)" >> "$ROOT/.aas/tasks/<slug>.md"`.

**START — station 0, every tier** (`SKILL.md` station 0; the tier is not known yet):

1. `mkdir -p "$ROOT/.aas/tasks"`; `EXC="$(git rev-parse --path-format=absolute --git-common-dir)/info/exclude"; grep -qxF '.aas/' "$EXC" 2>/dev/null || echo '.aas/' >> "$EXC"`
2. `python3 -B "$SKILL/scripts/lock.py" acquire "$LOCK" --agent <agent>` (3: stop; 4: a stale lock was replaced)
3. J `session: start <agent> <model>`, J `request: <verbatim>`, J `state: new → ready — taken`
4. `python3 "$SKILL/scripts/preflight.py" check --root "$ROOT" --author <agent> --out "$EV/preflight.json" --reuse <the newest $ROOT/.aas/tasks/*.evidence/preflight.json>` (no earlier file: leave `--reuse` out). Exit 2 or 3: stop as station 0 says. J one `preflight:` line per agent and each `reviewer_down:` line it printed; print `seats:` and `independence:` to the user.
5. J `derived: scope|priority|kind|base = …` (four lines); a bug: `$EV/repro.txt`; a cited issue: `$EV/request-ref-<id>.txt`
6. `python3 "$SKILL/scripts/memory.py" select "$ROOT/.aas/memory.md" --scope <path> [--scope <path>]… > "$EV/memory-selected.txt"`
7. J `spec: …` (its form: the journal table)

**PLAN-SELF — the plan's self-check** (`plan.md` §4): write `$ROOT/.aas/tasks/<slug>.plan.draft.md`, then
`python3 "$SKILL/scripts/check_plan.py" selfcheck "$ROOT/.aas/tasks/<slug>.plan.draft.md" --journal "$ROOT/.aas/tasks/<slug>.md" > "$EV/plan-selfcheck-w<k>-r<n>.json"`. Its `tier:` is the predicted tier: go to that tier's page. After every new `spec:` or `narrowed:` line run it again (a new wave): a selfcheck or plan round older than the newest `spec:`/`narrowed:` line no longer approves, and `verify-approved` refuses it.

**APPROVE** (`plan.md` §8): `cp "$ROOT/.aas/tasks/<slug>.plan.draft.md" "$ROOT/.aas/tasks/<slug>.plan.md"`; J `plan_approved: <summary> sha256=<shasum -a 256 of the plan>`; `python3 "$SKILL/scripts/check_plan.py" verify-approved --journal "$ROOT/.aas/tasks/<slug>.md" --plan "$ROOT/.aas/tasks/<slug>.plan.md"` (exit 0).

**WORKTREE — station 2** (`SKILL.md` station 2):

1. `git fetch origin && git worktree add "$WT" -b task/<slug> origin/<base>` (an adopted PR: its own head branch, `SKILL.md` station 2)
2. `python3 -B "$SKILL/scripts/worktree_files.py" copy "$ROOT" "$WT"` (2: `needs_human`; 3: J `worktree_files: missing <entry>`)
3. `(cd "$WT" && python3 "$SKILL/scripts/run_logged.py" run --timeout 1800 --clean-env --touch "$LOCK" -- <the frozen install with no package scripts>)`

**RED — station 3, per red→green test** (`SKILL.md` station 3): J `snapshot: <sha>`; write the test; `cd "$WT" && python3 "$SKILL/scripts/run_logged.py" run --clean-env --touch "$LOCK" -- <the plan entry's cmd> > "$EV/red-<test>.log" 2>&1`; J `red_seen: <test> <git rev-parse HEAD> exit <n>`; the fix; the same test green; commit explicit paths with `Task: <slug>`; J `root_cause: …` (a bug); J `state: running → gating — <sha> committed`.

**GATE — station 4** (`gate.md`; full mode for tier L, under `land: merge`, or after `CI: none`):

1. `cd "$WT"; BASE=$(git -C "$WT" merge-base origin/<base> HEAD); git status --porcelain` (must print nothing); `G="$EV/gate-$(git rev-parse --short HEAD)"; mkdir -p "$G"`
2. `python3 "$SKILL/scripts/check_plan.py" selfcheck "$ROOT/.aas/tasks/<slug>.plan.md" --journal "$ROOT/.aas/tasks/<slug>.md"`; `git ls-files -v | grep -E '^[a-zS] '` (step 1); `git diff --name-status -M "$BASE" HEAD` (step 2)
3. `python3 "$SKILL/scripts/static_check.py" "$BASE" HEAD --repo "$WT" [--production-path <p>]… > "$G/static.txt"; echo "exit $?" >> "$G/static.txt"`, and each secret scanner the base configures (step 3)
4. `python3 "$SKILL/scripts/locked_files.py" "$BASE" HEAD --repo "$WT" [--gate-file <script>]… [--production-path <p>]… > "$G/locked.txt"; echo "exit $?" >> "$G/locked.txt"`
5. `{ echo '$ store_check.py --repo . --scoped-base <base sha>'; python3 "$SKILL/scripts/store_check.py" --repo . --scoped-base "$BASE"; echo "exit $?"; } > "$G/store.txt" 2>&1` (full mode: no `--scoped-base` in either place)
6. UI only: the captures and measures of `ui.md` (step 6)
7. Scoped mode, when the test command does not compute the dependants itself (`gate.md` step 7, the per-stack table of the changed area's tests): first `python3 "$SKILL/scripts/run_logged.py" start "$G/dependants" --register "$RUNS" --clean-env -- <the stack's dependants command>` and its wait as below; the scoped test command then runs every test file its output names. Kind `refactor` or `config`: the plan's `existing_unchanged` tests run green on HEAD in a command verbose enough to print each test's name on a pass (pytest `-v`, unittest `-v`, `go test -v`, jest `--verbose`), or the receipt cannot find them. Per command of the base's sources: `python3 "$SKILL/scripts/run_logged.py" start "$G/cmd-<n>" --register "$RUNS" --role <role> --source <FILE:LINE | standard | .aas/config:<line>> --clean-env -- <command…>` (`standard`: the stack's default runner, its manifest on the base; `.aas/config:<line>`: a `gate_cmd:` line), then `python3 "$SKILL/scripts/run_logged.py" wait "$G/cmd-<n>" --max 540 --total <gate_total_minutes × 60, default 3600> --idle 1200 --touch "$LOCK"` until it is not 75
8. `python3 "$SKILL/scripts/check_plan.py" oracle-spec "$ROOT/.aas/tasks/<slug>.plan.md" --journal "$ROOT/.aas/tasks/<slug>.md" --timeout 600 --setup "<setup command>" > "$G/ORACLE.json.tmp" && mv "$G/ORACLE.json.tmp" "$G/ORACLE.json"`
9. Kind `behaviour`: `python3 "$SKILL/scripts/run_logged.py" start "$G/oracle" --register "$RUNS" --clean-env -- python3 "$SKILL/scripts/oracle.py" "$BASE" --spec "$G/ORACLE.json" --compile-red <block|warn>`, then `python3 "$SKILL/scripts/run_logged.py" wait "$G/oracle" --max 540 --total 3600 --idle 900 --touch "$LOCK"`
10. MUTATE (when the tier page asks): `python3 "$SKILL/scripts/run_logged.py" start "$G/mutation-auto" --register "$RUNS" --clean-env -- python3 "$SKILL/scripts/oracle.py" mutate --auto --base "$BASE" --spec "$G/ORACLE.json" [--tests "$G/guard-tests.json"] --out "$EV/mutation-auto.json"` (`--tests`: kind `refactor` or `config`, an adopted PR not of kind `behaviour`), then `python3 "$SKILL/scripts/run_logged.py" wait "$G/mutation-auto" --max 540 --total 3600 --idle 900 --touch "$LOCK"`; an AC with no killed auto mutant: `python3 "$SKILL/scripts/run_logged.py" start "$G/mutation-AC-<n>" --register "$RUNS" --clean-env -- python3 "$SKILL/scripts/oracle.py" mutate --base "$BASE" --spec "$G/ORACLE.json" --ac AC-<n> --patch "$EV/mutation-AC-<n>.diff"`, then `python3 "$SKILL/scripts/run_logged.py" wait "$G/mutation-AC-<n>" --max 540 --total 3600 --idle 900 --touch "$LOCK"` (`gate.md` step 8)
11. `python3 "$SKILL/scripts/gate_receipt.py" "$G" --repo "$WT" --base "$BASE" --journal "$ROOT/.aas/tasks/<slug>.md" --plan "$ROOT/.aas/tasks/<slug>.plan.md" --mode <scoped|full> --runs "$G" --source <FILE:LINE | standard | .aas/config:<line>>… (one per source line used) [--gate-file <path>]… --runs-register "$RUNS" [--proof-not-needed "<reason>"]`
12. J `gate: <result> head=<sha> mode=<mode> — <reason>`. A `waiting: <kind> <name> · …` line on the receipt: per source, J its `needs_human:` line — `secrets <tool>` → `needs_human: run <tool> for SECRETS`; `sast <tool>` → `needs_human: run <tool> for SAST`; `prod <AREA>` → `needs_human: run <what> for <AREA>` (`DEP`: `needs_human: run a dependency audit for <manifest>`); `ui <item>` → `needs_human: measure <item> on <screen> — <reason>` (all items of a screen: `needs_human: UI measures for <screen> — <reason>`). Each closes only as `unblocked: N<k> — approved by <human>`, written after the newest `gate:` line (secrets, sast, prod) or the newest `review:` line (ui); an older closing is written again for the same `N<k>` (`unblock.md`, "Gate results that are not ladder cases"). Not `CLEAR`: `python3 -B "$SKILL/scripts/budget.py" "$ROOT/.aas/tasks/<slug>.md" --gate-dir "$G"`, then `unblock.md`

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
`python3 "$SKILL/scripts/build_prompt.py" --station plan --agent <agent> --read-budget <n> --selfcheck "$EV/plan-selfcheck-w<k>-r<n>.json" --block REQUEST="$W/io/request.txt" --block SPEC="$W/io/spec.txt" --block DECISIONS="$W/io/decisions.txt" --block PLAN="$W/io/plan.txt" --spill-dir "$W/<s>/base/.aas/blocks" --out "$W/io/plan-<agent>.prompt.md"`, then
`python3 "$SKILL/scripts/check_plan.py" check "$ROOT/.aas/tasks/<slug>.plan.draft.md" --journal "$ROOT/.aas/tasks/<slug>.md" --answer "$EV/plan-w<k>-r<n>-<agent>.out" --run-dir "$W/io/plan-<agent>" [--previous "$EV/plan-round-w<k>-r<n-1>.json"] > "$EV/plan-check-w<k>-r<n>-<agent>.json"`; after both seats
`python3 "$SKILL/scripts/check_plan.py" merge --selfcheck "$EV/plan-selfcheck-w<k>-r<n>.json" --a "$EV/plan-check-w<k>-r<n>-<agent a>.json" (--b "$EV/plan-check-w<k>-r<n>-<agent b>.json" | --single "<reason>") [--previous "$EV/plan-round-w<k>-r<n-1>.json"] > "$EV/plan-round-w<k>-r<n>.json"`; `cp "$ROOT/.aas/tasks/<slug>.plan.draft.md" "$EV/plan-draft-w<k>-r<n>.md"`; J its `plan_round_line`. Not `CONVERGED`: fix, PLAN-SELF, next round.

**REVIEW — station 5** (`review.md`), per seat CALL with station `review` (the head copy included):

1. `python3 "$SKILL/scripts/mech_score.py" --static "$G/static.txt" --receipt "$G/receipt.txt" > "$EV/mech-score.json"`; `$EV/signatures.txt` (`review.md` §3)
2. `git -C "$WT" diff <receipt base> <receipt head> | python3 "$SKILL/scripts/numbered_diff.py" > "$W/io/diff.txt"`
3. `python3 "$SKILL/scripts/check_review.py" plan-lists --plan "$ROOT/.aas/tasks/<slug>.plan.md" --diff "$W/io/diff.txt" --signatures "$EV/signatures.txt" --derived-signatures "$EV/signatures-derived.txt" > "$W/io/plan-lists.txt"`; `$W/io/receipt.txt`: the `RECEIPT` block (`reviewers.md`, the table)
4. `python3 "$SKILL/scripts/build_prompt.py" --station review --agent <agent> --read-budget <12 + 4 per changed file, at most 60> --block REQUEST="$W/io/request.txt" --block SPEC="$W/io/spec.txt" --block DECISIONS="$W/io/decisions.txt" --block PLAN="$ROOT/.aas/tasks/<slug>.plan.md" --block PLAN_LISTS="$W/io/plan-lists.txt" --block RECEIPT="$W/io/receipt.txt" --block DIFF="$W/io/diff.txt" --spill-dir "$W/<s>/base/.aas/blocks" --out "$W/io/review-<agent>.prompt.md"` (round 2 on: `--block PRIOR_FINDINGS="$W/io/prior-findings.txt"`)
5. After the call: `python3 "$SKILL/scripts/check_review.py" check --answer "$EV/review-w<k>-r<n>-<agent>.out" --run-dir "$W/io/review-<agent>" --diff "$W/io/diff.txt" --receipt "$G/receipt.txt" --spec "$W/io/spec.txt" --request "$W/io/request.txt" --plan "$ROOT/.aas/tasks/<slug>.plan.md" --signatures "$EV/signatures.txt" --derived-signatures "$EV/signatures-derived.txt" --prompt "$W/io/review-<agent>.prompt.md" --journal "$ROOT/.aas/tasks/<slug>.md" --mechanical <mech-score.json's mechanical> --ev "$EV" --repo "$WT" --base <base sha> --head <head sha> --model <model> [--stand-in] > "$EV/review-w<k>-r<n>-<agent>.check.json"` (round 2 on: `--prior <n> --prior-findings "$W/io/prior-findings.txt" --prior-severity F<k>=<P0|P1|P2>`…)
6. `python3 "$SKILL/scripts/check_review.py" merge --a "$EV/review-w<k>-r<n>-<agent A>.check.json" [--b "$EV/review-w<k>-r<n>-<agent B>.check.json"] --head <head sha> --diff <the receipt's diff fingerprint> --receipt "$G/receipt.txt" --journal "$ROOT/.aas/tasks/<slug>.md" [--one-independent "<reason>"] > "$EV/review-merged.json"`; J one `review:` line per reviewer; a passing result: J `state: gating → review — review <result>`
7. A rejection: J `audit_rework: …`, fix, RED/GATE again (`review.md` §11). A line that changes the request after the review calls (the earliest of the seats' newest `call: review` lines): REVIEW again on the same head, no new gate (`SKILL.md` station 5).

**PR — station 6** (`SKILL.md` station 6): write the body (`handover.md`, "PR body"; tier XS too: `receipt_sha256: <sha256 of $G/receipt.txt>` and every `decision:` line verbatim) as `$EV/pr-body.md`; `git push origin task/<slug>`; `gh pr create --base <base> --head task/<slug> --title "<title>" --body-file "$EV/pr-body.md"`; J `pr: #<n> <url>`; before any evidence leaves (a push or a comment): `python3 "$SKILL/scripts/run_logged.py" run --timeout 120 --touch "$LOCK" --out "$EV/repo-visibility.json" --err "$EV/repo-visibility.err" -- gh repo view --json visibility`, and unless it says `PRIVATE` or `INTERNAL`, `python3 -B "$SKILL/scripts/done_check.py" pii-scan "$EV/bundle" "$EV/pr-body.md"` (exit 1 or 2: push and post nothing, `handover.md`, "Personal data on a public repo"); the tier's evidence pieces; `python3 "$SKILL/scripts/run_logged.py" start "$EV/ci-watch" --register "$RUNS" -- gh pr checks <n> --watch` and `python3 "$SKILL/scripts/run_logged.py" wait "$EV/ci-watch" --max 540 --total <ci_wait_minutes × 60> --touch "$LOCK"`; `python3 "$SKILL/scripts/run_logged.py" run --timeout 120 --touch "$LOCK" --out "$EV/ci-checks.json" --err "$EV/ci-checks.err" -- gh pr checks <n> --json name,state,workflow,link`; the same with `--out "$EV/pr-view.json" --err "$EV/pr-view.err" -- gh pr view <n> --json state,headRefOid,reviews,mergeable`; J `CI: …`.

**REPORT — station 7** (`handover.md`):

1. `python3 "$SKILL/scripts/done_check.py" --journal "$ROOT/.aas/tasks/<slug>.md" --merged "$EV/review-merged.json" --receipt "$G/receipt.txt" --ev "$EV" --head <head sha> --fingerprint <sha256> --ci-file "$EV/ci-checks.json" --pr-file "$EV/pr-view.json" --repo "$ROOT" > "$EV/done-check.json"; echo "exit $?"`
2. Per new lesson: `python3 "$SKILL/scripts/memory.py" add "$ROOT/.aas/memory.md" --key <kind>:<key> --scope '<glob>' --conf <n> --text '<text>' --pending <slug>`
3. RETRO (when the tier page asks): `python3 "$SKILL/scripts/retro.py" "$ROOT/.aas/tasks/<slug>.md" --out "$EV/retro.md"`
4. `$EV/report.md`: line 1 from `done-check.json` `report_first_line`, line 3 with the independence level; print it; J `handover: <DONE|NOT DONE> head=<sha> diff=<fingerprint> report=$EV/report.md`
5. J `session: end <agent> <model>`; `python3 -B "$SKILL/scripts/lock.py" release "$LOCK"`

**DONE — station 8** (`SKILL.md` station 8), once the change is on the base: `python3 "$SKILL/scripts/memory.py" promote "$ROOT/.aas/memory.md" --slug <slug>`; `python3 "$SKILL/scripts/memory.py" reinforce "$ROOT/.aas/memory.md" --key <key>` (each line the report's section 4 names); `python3 "$SKILL/scripts/memory.py" prune "$ROOT/.aas/memory.md"`; `git -C "$ROOT" worktree remove "$WT"`; `git -C "$ROOT" branch -D task/<slug>`; `git -C "$ROOT" worktree prune`; remove the call checkouts and the `tmp:` paths. A PR closed unmerged: `python3 "$SKILL/scripts/memory.py" drop "$ROOT/.aas/memory.md" --slug <slug>`.

## Tier XS

1. (station 0) START
2. (station 1) PLAN-SELF; `tier: XS`, no challenger; APPROVE
3. (station 2) WORKTREE
4. (station 3) RED, for each red→green test
5. (station 4) GATE, whole: steps 1–9, then MUTATE with no `--tests` for kind `behaviour` (with `--tests` for `refactor`): each changed production file needs a killed mutant, and in a `behaviour` change each file whose added lines return a value a killed return mutant, else a killing `mutation-AC-<n>` patch that changes that return; then steps 11–12
6. (station 5) REVIEW with one seat, an independent agent, never a stand-in; `merge --a` only. `PLAN-TEST` answered `yes` or a `PLAN-TEST` finding → J `state: gating → ready — tier XS PLAN-TEST failed`, back to PLAN-SELF with `tier: M` and the M page
7. (station 6) PR, with no evidence branch and no bundle
8. (station 7) REPORT, with no retro and no evidence piece; line 3 `Ready to merge — tier XS: a human clicks merge`
9. (station 8) DONE, after a human merges

## Tier S (safe docs only)

1. (station 0) START
2. (station 1) PLAN-SELF; `tier: S`, no challenger; APPROVE
3. (station 2) WORKTREE (no install needed for docs)
4. (station 3) The docs change; commit with `Task: <slug>`; J `state: running → gating — <sha> committed`
5. (station 4) GATE steps 1–6 and 11–12 only: no lint, tests, oracle or mutation
6. (station 5) REVIEW with one seat, the first agent of `reviewers.md`'s table; `merge --a` only
7. (station 6) PR, with every evidence piece
8. (station 7) REPORT with RETRO; line 3 `Ready to merge — tier S: a human clicks merge`
9. (station 8) DONE, after a human merges

## Tier M

1. (station 0) START
2. (station 1) PLAN-SELF; `tier: M`; CHALLENGE rounds, two seats (one with `--single` only when a seat is empty, `plan.md` §5), until `CONVERGED`; a big decision on the way: `SKILL.md`, "How to vote"; APPROVE
3. (station 2) WORKTREE
4. (station 3) RED, for each red→green test
5. (station 4) GATE, whole: steps 1–9, MUTATE (kind `behaviour`: each red→green AC kills an auto mutant, else its own `--patch`, and each file whose added lines return a value has a killed return mutant or a killing patch that changes that return; `refactor`, `config`, an adopted PR: `--tests`, a kill in each changed production file), steps 11–12
6. (station 5) REVIEW with two seats. At independence 1 seat b is a stand-in where `reviewers.md` allows one (`check … --stand-in`): two `PASS` seats are recorded as `PASS (one independent reviewer)`, a human reviews the diff, no auto-merge. Else `--one-independent "<reason>"`
7. (station 6) PR, with every evidence piece
8. (station 7) REPORT with RETRO
9. (station 7, closing step 5) Under `land: merge` with every condition of that key: the merge verdict and the merge (`handover.md`, closing step 5; `reviewers.md`, "The merge verdict"): CALL with station `merge-r<k>`, then `python3 -B "$SKILL/scripts/check_review.py" verdict --answer "$EV/merge-r<k>-<agent>.out" --run-dir "$W/io/merge-r<k>-<agent>" --receipt "$G/receipt.txt" --head <PR head> --diff <fingerprint> --numbered-diff "$EV/merge-diff-r<k>.txt" --ci-file "$EV/ci-checks.json" --prompt "$W/io/merge-r<k>-<agent>.prompt.md" --repo "$WT" > "$EV/merge-verdict-r<k>.json"`; J `merge_verdict: …`; REPORT step 1 again with `--verdict "$EV/merge-verdict-r<k>.json"`; only on `merge_ok: true`: `gh pr merge <n> --squash|--merge|--rebase --match-head-commit <head sha>` through `run_logged.py run`
10. (station 8) DONE

## Tier L

1. (station 0) START
2. (station 1) PLAN-SELF; `tier: L`; CHALLENGE rounds as tier M; APPROVE
3. (station 2) WORKTREE
4. (station 3) RED, for each red→green test
5. (station 4) GATE in full mode (`--mode full`, no `--scoped-base`): steps 1–9, MUTATE as tier M, steps 11–12
6. (station 5) REVIEW with two independent seats, never a stand-in; a seat empty by policy: `--one-independent "<reason>"`, a human reviews the diff
7. (station 6) PR, with every evidence piece
8. (station 7) REPORT with RETRO
9. (station 7, closing step 5) The merge verdict and the merge as tier M step 9
10. (station 8) DONE

## Every tier, on failure

- A red gate, a conflict, a CLI error: `python3 -B "$SKILL/scripts/budget.py" "$ROOT/.aas/tasks/<slug>.md" (--gate-dir "$G" | --log <file>)`, then `unblock.md` T1. Exit 1 (the budget, or the 24 h wall clock, is spent): J `budget_exceeded: …` and the `needs_human:` line it printed, then T5.
- T3 by a subagent: before the hand-off `T3BASE=$(git -C "$WT" rev-parse HEAD)`; before committing its work, `python3 -B "$SKILL/scripts/worktree_files.py" scope --plan "$ROOT/.aas/tasks/<slug>.plan.md" --repo "$WT" --base "$T3BASE"` must exit 0, each listed path reverted with `git restore --source="$T3BASE" --staged --worktree -- <path>` (`unblock.md`, T3).
- Resuming: `python3 "$SKILL/scripts/run_logged.py" pending "$RUNS"` before any other git command (`SKILL.md`, "Resuming an unfinished task"), then the driver.
