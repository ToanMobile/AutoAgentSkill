# Checklists — the steps of each tier, in order

`next_step.py` is the driver: run it at every station boundary and do what it prints, reading only the `read:` sections it names. **`next_step.py run`** (R below) executes every step that needs no judgement, at every station: the mechanical journal lines, preflight, the worktree and frozen install, the self-check and approval, the gate and its receipt, the calls to the other agents through the preflight wrap with their checks, merges and `call:`/`review:`/`plan_round:` lines, `done_check.py push-check`, the push, the PR, CI, the evidence push, `done_check.py`, and the merge under `land: merge` with `merge_ok: true` (`SKILL.md` §"The driver"). It stops at a step for you, or at a failure with the step's exact command filled in; the rules of a step are in the reference its `read:` line names. A step that does not apply (no UI, no `land: merge`) is skipped as that text says.

The variables are those of `SKILL.md` (`ROOT`, `SKILL`, `EV`, `LOCK`, `RUNS`), plus `WT` (station 2), `BASE` and `G` (gate, "Before you start") and `W` (the call directory, its `tmp:` line). `<…>` is a value to fill in. A command that exits 2 or 64 was called wrongly: fix the call, write a `friction:` line, run it again. Shell functions and variables do not survive between tool calls: write each command in full, with the real values.

```sh
python3 -B "$SKILL/scripts/next_step.py" --root "$ROOT" --slug <slug>                         # the driver
python3 -B "$SKILL/scripts/next_step.py" run --root "$ROOT" --slug <slug> [--test <cmd> --source <FILE:LINE|standard|.aas/config:N>] [--dependants <cmd>] [--setup <cmd|none>]
python3 -B "$SKILL/scripts/next_step.py" do <helper> --root "$ROOT" --slug <slug> <args…>      # spec, journal, ro-state, bundle
```

`run` exits 0 when an agent step is next or nothing is left, 1 at a failure, 3 at a `needs_human` stop, 75 when its time is spent (call it again), 2 when refused.

## Happy path per tier

The steps of a task that meets no failure. What is not listed is R's.

### XS — happy path

1. J `request: <verbatim>`; R
2. The `derived:` lines that quote a sentence (`SKILL.md` §"0. Fix the spec (ready)"); the spec as JSON, then `python3 -B "$SKILL/scripts/next_step.py" do spec --root "$ROOT" --slug <slug> --json <file>`; R
3. The plan draft `$ROOT/.aas/tasks/<slug>.plan.draft.md` (`plan.md` §2); R (self-check `tier: XS`, APPROVE, worktree, install)
4. RED per test, the fix, green, commit; R (gate, oracle, mutants, receipt, the one review seat, its check)
5. At each stop for you: the PR body or the report (`handover.md` §"PR body", §"Report template"), a finding to fix (`review.md` §11), a `needs_human`; then R, until the `handover:` line
6. After a human merges: R (station 8)

### S — happy path (safe docs only)

1. XS steps 1–3, with `tier: S` and no install
2. The docs change; commit with `Task: <slug>`; R (gate steps 1–6 and 11–12; in full mode the suite too, no oracle; the first agent of `reviewers.md`'s table as the one seat)
3. XS steps 5–6, with every evidence piece and the retro

### M — happy path

1. XS steps 1–3, with `tier: M`; R runs each challenge round (two seats); fix what the round result asks, or vote (`SKILL.md` §"How to vote"), until `CONVERGED`
2. XS steps 4–6, with two review seats, every evidence piece and the retro; under `land: merge`, R runs the merge verdict and the merge

### L — happy path

1. M steps 1–2, the gate in full mode, both seats independent, never a stand-in

## Shared blocks

**J — a journal line.** J `<prefix>: <text>` is `python3 -B "$SKILL/scripts/next_step.py" do journal --root "$ROOT" --slug <slug> <prefix> "<text>"` (the prefix without its colon): it checks the line against `SKILL.md`'s journal table and the journal so far, then appends it with the time; it refuses while a call is in flight. Every journal line is written this way or by R, never by hand (`SKILL.md` §"States and the journal").

**START — station 0, every tier** (`SKILL.md` §"0. Fix the spec (ready)"; the tier is not known yet):

1. J `request: <verbatim>`, then R: the task folder and `.aas/` in `info/exclude`, `lock.py acquire` (3: stop; 4: a stale lock was replaced), `session: start`, `state: new → ready — taken`, `preflight.py check --reuse` (exit 2 or 3: stop as station 0 says), its `preflight:` and `reviewer_down:` lines, `memory.py select` into `$EV/memory-selected.txt`
2. A bug: `$EV/repro.txt`; a cited issue: `$EV/request-ref-<id>.txt`; the `derived:` lines that quote a sentence
3. `do spec --json <file>` (the canonical `spec:` line; `bugfix=y|n` required)

**PLAN-SELF — the plan's self-check** (`plan.md` §4), run by R on the draft. Its `tier:` is the predicted tier: go to that tier's page. A migration in `files_to_change` that drops or renames a column or field: J `expand_task: <slug|PR #n> — <what it expanded>` naming the merged expand step and the table or column; or J `needs_human: set aside DATA-002 at <path> — <why>` closed by a forge-verified `unblocked: N<k> — approved by <name>`; no big decision or vote replaces it (`production.md` §"DATA — data and schema"). After every new `spec:` or `narrowed:` line it runs again (a new wave): an older selfcheck or plan round no longer approves, and `verify-approved` refuses it.

**RED — station 3, per red→green test** (`SKILL.md` §"3. Write (running)"): J `snapshot: <sha>`; write the test; `cd "$WT" && python3 "$SKILL/scripts/run_logged.py" run --clean-env --touch "$LOCK" -- <the plan entry's cmd> > "$EV/red-<test>.log" 2>&1`; J `red_seen: <test> <git rev-parse HEAD> exit <n>`; the fix; the same test green; commit explicit paths with `Task: <slug>`; J `root_cause: …` (`bugfix=y`, before the review call); J `state: running → gating — <sha> committed`.

**When R stops at a mechanical step** it prints that step's command, filled in, and the reference whose rule it follows: the gate `gate.md`, a call `reviewers.md` §"Preparing a call", a review `review.md`, the PR, CI and report `handover.md`. Run it by hand, then R again.

**GATE lines.** J `gate: <result> head=<sha> mode=<mode> — <reason>`. The receipt's `handover` lines are journaled even on `CLEAR`; its `direct_exit` lines stop the task (`blocked`, `unblock.md` row 9, no `budget.py`). Each `waiting: <kind> <name>` source → J its line: `secrets <tool>` → `needs_human: run <tool> for SECRETS`; `sast <tool>` → `needs_human: run <tool> for SAST`; `prod <AREA>` → `needs_human: run <what> for <AREA>` (`DEP`: `production.md` §"DEP — dependencies"); `ui <item>` → `needs_human: measure <item> on <screen> — <reason>` (a whole screen: `needs_human: UI measures for <screen> — <reason>`). `PERF` active → `needs_human: run load test <what> — <where>`; a store build whose diff touches sign-in → `needs_human: provide a store demo account — <app or screen>`; `store: pre-existing critical (not this diff): <ids>` → `needs_human: fix pre-existing store issue <id> in its own task` per id. Each closes only by a forge-verified approval written after the newest `gate:` line (`ui`: the newest `review:` line); an older one is written again for the same `N<k>`. Otherwise not `CLEAR`: `budget.py`, then `unblock.md`.

## Tier XS

1. (station 0) START
2. (station 1) PLAN-SELF; `tier: XS`, no challenger; APPROVE
3. (stations 2–3) WORKTREE; RED, for each red→green test
4. (station 4) the whole gate with oracle and mutants (`gate.md` §8)
5. (station 5) one seat, an independent agent, never a stand-in. A `PLAN-TEST` `yes` or finding → `state: gating → ready — tier XS PLAN-TEST failed`, back to PLAN-SELF with `tier: M`
6. (station 6) PR; the evidence branch with the XS files only (`handover.md` §"Evidence bundle")
7. (station 7) REPORT, no retro, no bundle piece; line 3 `Ready to merge — tier XS: a human clicks merge`
8. (station 8) DONE, after a human merges

## Tier S (safe docs only)

1. (station 0) START
2. (station 1) PLAN-SELF; `tier: S`, no challenger; APPROVE
3. (stations 2–3) WORKTREE, no install; the docs change
4. (station 4) gate steps 1–6 and 11–12 (full mode: the suite too, no oracle)
5. (station 5) one seat, the first agent of `reviewers.md`'s table
6. (station 6) PR, with every evidence piece
7. (station 7) REPORT with RETRO; line 3 `Ready to merge — tier S: a human clicks merge`
8. (station 8) DONE, after a human merges

## Tier M

1. (station 0) START
2. (station 1) PLAN-SELF; `tier: M`; challenge rounds, two seats (one only when a seat is empty by policy, `plan.md` §5), until `CONVERGED`; APPROVE
3. (stations 2–3) WORKTREE; RED
4. (station 4) the whole gate, oracle, mutation (`gate.md` §8)
5. (station 5) two seats; at independence 1 seat b is a stand-in where `reviewers.md` allows one (`PASS (one independent reviewer)`, a human reviews the diff, no auto-merge)
6. (station 6) PR, with every evidence piece
7. (station 7) REPORT with RETRO; under `land: merge` with every condition of that key, the merge verdict and the merge (`handover.md` §"Closing station 7, and station 8")
8. (station 8) DONE

## Tier L

1. (station 0) START
2. (station 1) PLAN-SELF; `tier: L`; challenge rounds as tier M; APPROVE
3. (stations 2–3) WORKTREE; RED
4. (station 4) the gate in full mode (every test and full-lint command as its source line gives it, `gate.md` §7), oracle, mutation
5. (station 5) two independent seats, never a stand-in; a seat empty by policy: one independent reviewer, a human reviews the diff
6. (station 6) PR, with every evidence piece
7. (station 7) REPORT with RETRO; the merge verdict and the merge as tier M
8. (station 8) DONE

## Every tier, on failure

- A red gate, a conflict, a CLI error: R runs `budget.py` on a red gate (another failure: `python3 -B "$SKILL/scripts/budget.py" "$ROOT/.aas/tasks/<slug>.md" --log <file>`), then `unblock.md` T1. Exit 1: J `budget_exceeded: <detail> (steps <a>/10, active <m>/<limit> min, wall <h>/<n> h)` with the numbers of its last line, and the `needs_human:` line it printed, then T5.
- `diff_too_large` (`check_plan.py selfcheck` exit 2 at station 1, or `check_review.py plan-lists`/`check` at station 5): J `unblock[T4] stuck digest=<digest>: diff_too_large — split the change`; J one `split: <sub slug>[ after <sub slug>] — <title>` per subtask; J `state: <current> → split — <n> subtasks`; then the driver, which drives the first subtask that is not `done` (`unblock.md` §"T4 — Split").
- Blocked before a PR or a review result (T5 stop, a direct exit): J `state: <current> → blocked — <reason>`; R runs `done_check.py --no-forge "blocked before its PR"` (no `--merged` while no review result exists); the `NOT DONE` report (`[blocked]` and `Tried:` lines, `unblock.md` §"T5 — The final decision, then the end"); R checks it and writes `handover: NOT DONE …`; a stop not for `infra` or `budget_exceeded`: J the change-of-author `needs_human:` line (`reviewers.md`). After the user's `unblocked:` line: J `state: blocked → ready — unblocked: <their words>`, then the driver.
- Queue mode ("merge #611 → #621"): the driver with `--slug land-<YYYYMMDD-HHMM>` takes the queue's own lock, writes `land_queue:`, drives each PR's task in order and its `land_item:` line, then the final queue report (`handover.md` §"Landing open PRs").
- T3 by a subagent: before the hand-off `T3BASE=$(git -C "$WT" rev-parse HEAD)`; before committing its work, `python3 -B "$SKILL/scripts/worktree_files.py" scope --plan "$ROOT/.aas/tasks/<slug>.plan.md" --repo "$WT" --base "$T3BASE"` must exit 0, each listed path reverted with `git restore --source="$T3BASE" --staged --worktree -- <path>` (`unblock.md` §"T3 — A new run with a clean context").
- Resuming: `python3 "$SKILL/scripts/run_logged.py" pending "$RUNS"` before any other git command (`SKILL.md` §"Resuming an unfinished task"), then the driver.
