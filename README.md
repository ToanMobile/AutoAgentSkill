# AutoAgentSkill

The working process of [AutoAgentFactory](https://github.com/ToanMobile/AutoAgentFactory) (aaf), packaged as a skill that an agent runs by hand. No `aaf` binary is needed.

Three agents rotate: **Claude Code**, **Grok CLI** and **Antigravity CLI**. The agent that takes the task is the author. The other two challenge the plan, review the code and vote on big decisions. The author never approves their own work.

Antigravity is opt-in: its web search cannot be switched off, so it is called only when `.aas/config` has `web_search_ok: antigravity`. Without that line the reviewers are Claude and Grok, so a task authored by one of them has a single independent reviewer: it can reach `DONE` after a human closes the review line, but `land: merge` never merges it. Preflight prints the task's independence level (`independence: 2|1|0`) and, below 2, the exact `.aas/config` line that would raise it.

**macOS only.** Reviewer calls run inside a `sandbox-exec` profile (read-only, no shell tools, no localhost, no network clients). On any other OS preflight stops at once with `needs_human: run this task on macOS`.

## The workflow

One task moves through nine stations and five states. This is the single-task workflow of aaf, with the engine's work done by the author and the engine's fences replaced by rules the author keeps.

<p align="center">
  <a href="docs/images/task-workflow.png"><img src="docs/images/task-workflow.png" alt="AutoAgentSkill single-task execution workflow: the six-stage pipeline, who does what among the three agents, the ten steps inside the gate, and the unblock ladder T1 to T5" width="100%"></a>
</p>

Click the diagram for the full-size image (a vector copy is at [`docs/images/task-workflow.svg`](docs/images/task-workflow.svg)). The six stages group the nine stations: Spec is station 0, Plan Debate is 1, Implementer is 2–3, Quality Gate is 4, Dual Review is 5, Landing is 6–8.

States: `ready` (stations 0–1) → `running` (2–3) → `gating` (4–5) → `review` (6–7) → `done`, plus `blocked`, and `split` for a task divided into subtasks (it is `done` when every subtask is). Every new commit sends the task back to the gate, and a review `PASS` is bound to the fingerprint of exactly one diff.

**Who does what on one task**

| Stage | Author (the agent you asked) | The other two agents | Deterministic (scripts and real commands) |
|---|---|---|---|
| Spec and plan | Writes the spec and the plan contract | Challenge the plan blind; vote on open questions | Tier by rule, self-check, convergence computed from their answers |
| Write | Red test first, then the smallest fix | — | Narrow test run |
| Gate | Runs each step, never judges it | — | Static checks, locked files, build · lint · test from the base, red→green oracle |
| Review | Checks every citation, merges the two answers | Two blind reviews on clean checkouts: yes/no checklist plus seven scores | Mechanical score, diff fingerprint |
| Land and report | PR, evidence bundle, report | One independent merge verdict (`APPROVE_MERGE` or `BLOCK`) before any merge | Trial merge, CI checks, merge risk read from the diff, repo memory |

**Inside the gate — 10 steps** (`references/gate.md`)

| # | Step | What it stops |
|---|---|---|
| 1 | Hidden files | Untracked or ignored files the result depends on |
| 2 | Change set | Changes outside the scope; a tier or risk area the plan did not declare |
| 3 | Static checks | Secrets, swallowed errors, skipped tests, lint suppressions on added lines |
| 4 | Locked files | Tests, CI, build and control files changed without approval |
| 5 | Mobile app | Store-compliance violations |
| 6 | UI evidence | A UI change with no captured and measured proof |
| 7 | Check commands | Build, lint and tests, taken from the base branch |
| 8 | Red → green oracle | A test that still passes with the production change reverted |
| 9 | Tree before and after | A tree that changed while the gate ran |
| 10 | Receipt | Result `CLEAR`, `BLOCKED` or `UNVERIFIED`, bound to one commit |

**The unblock ladder** (`references/unblock.md`)

| Step | Does |
|---|---|
| T1 · Classify | Names the failure class from the failing output; quota and infrastructure waits never burn a step |
| T2 · Fix in context | At most two attempts per failure digest |
| T3 · Fresh context | A new run that receives only the spec, the plan and the gate diagnostic |
| T4 · Split | Subtasks with disjoint files, each through every station |
| T5 · Vote | The three agents choose: narrow the task once, or stop at `blocked` |

## What the skill covers

| Station | Work | File |
|---|---|---|
| 0 | Fix the spec: work, scope, acceptance criteria, priority, change kind | `SKILL.md` |
| 1 | Challenged plan, deterministic self-check, computed convergence | `references/plan.md` |
| 2–3 | Own worktree, RED→GREEN tests, root-cause fix | `SKILL.md` |
| 4 | Gate | `references/gate.md` |
| 5 | Blind dual review, yes/no checklist, seven gold standards, adjudication | `references/review.md` |
| 6–8 | PR, waiting for CI, handover report, repo memory | `references/handover.md` |
| — | Unblock ladder T1–T5, budgets, repo freeze | `references/unblock.md` |
| — | How the three agents call each other read-only, votes, stand-in | `references/reviewers.md` |
| — | Production standards by risk area: data, API, performance, reliability, observability, security, personal data, money, rollout, dependencies, infrastructure | `references/production.md` |
| — | UI/UX: four screen states, accessibility, hit targets, tokens, capture and measurement after render; Maestro flows on a named device (`maestro --device <serial> test`) as E2E proof | `references/ui.md` |
| — | Mobile apps: store rules, fixes, six judgement checks | `references/store.md` |
| — | Helper scripts for the deterministic parts: preflight and the reviewer sandbox, task lock, plan self-check, static checks, locked files, store check, the one rule for safe docs (`_docs.py`), oracle and mutants, gate receipt, web UI measures (`ui_measure.mjs`), diff fingerprint, prompt builder, command runner, budget, the one journal reader (`_journal.py`), repo memory, reviewer-answer check, mechanical score, the DONE check with its report check and personal-data scan, the friction retro, the next-step driver | `scripts/` |
| — | The rules each reviewer receives, per station (plan, review, vote, adjudication, rebuttal, T3, images, merge), assembled by `build_prompt.py --station` | `templates/` |

**Merging open PRs.** Ask "merge #611 → #621" and the agent lands them one at a time: each PR (one it did not open is adopted as a task) is brought up to date with the base, gated, reviewed, waits for green CI, and gets an independent `APPROVE_MERGE` before `gh pr merge --match-head-commit`. `next_step.py` drives the queue (its own journal and lock, one `land_item:` line per PR, a final queue report). A `BLOCK` is fixed and asked again, never overruled; a PR on the no-auto-merge list stops for a human. Code from a PR by someone other than you (or a bot in `trusted_authors`) is not run until a human writes the `approved by` line. `.aas/config` is never edited.

`scripts/next_step.py` is the driver: run it at every station boundary and do what it prints. It reads the task's journal and evidence and prints the next commands exactly as the text writes them, the tier checklist step it is on, and the independence level. `next_step.py do journal|ro-state|bundle` writes a checked journal line, the reviewers' read-only state script, or a ready reviewer call. `references/checklists.md` lists each tier's commands in order on one page.

Every friction the agent meets (a refused command, a re-asked reviewer, a wait) is written to the task journal as a `friction:` line; `retro.py` sums them at station 7 and the report links the result.

The agent decides **everything itself** and does not stop to ask. Each choice is recorded and shown in the report under "Questions and decisions": the question, the options, who voted for what, what was chosen and why. Work only a human can do is listed under "Needs a human"; the agent finishes everything else.

The skill is written in English. The agent reports in the language of your request; set `report_lang: vi` in `.aas/config` to always get the report in Vietnamese.

## Requirements

- macOS (reviewer calls are confined with `sandbox-exec`; other systems are refused).
- `git`, `bash`, `python3` 3.9 or newer (the one macOS ships is enough).
- At least two of the three CLIs, logged in: `claude`, `grok`, `agy` (`agy` only with `web_search_ok: antigravity`). Reviews are fully independent only with three providers.
- `gh` if you want the agent to open pull requests.

## Install into a repository

```sh
git clone git@github.com:ToanMobile/AutoAgentSkill.git
cd /path/to/your-repo
/path/to/AutoAgentSkill/install.sh
```

The script copies the skill into three folders, so all three agents read the same copy:

```
.claude/skills/auto-agent-skill/     Claude Code, Grok
.agents/skills/auto-agent-skill/     Grok, Antigravity
.agent/skills/auto-agent-skill/      Antigravity (older layout)
```

Commit these folders so the whole team uses them.

**To update, run the same command again.** When the repository already has the skill, `install.sh` first pulls the newest version of the AutoAgentSkill checkout (`git pull --ff-only`; a failed pull is reported and the version that is there is used), then replaces every installed copy. Activation stays as the repository has it.

A copy you edited by hand is never overwritten: the script leaves it alone, says so and exits with code 3. `--force` replaces it, and moves your edited copy to a backup folder whose path it prints.

### Options

| Command | Effect |
|---|---|
| `install.sh --repo <path>` | Install into a repository other than the current directory |
| `install.sh --host claude,agents` | Write only some of the folders |
| `install.sh --no-activate` | Copy the skill only, and remove the rule and the hook an earlier run added. Without this option a new repo install also adds the always-on rule to `CLAUDE.md` and `AGENTS.md` (and `GEMINI.md` if it exists), and a Claude Code reminder hook to `.claude/settings.json` |
| `install.sh --global --activate` | A user-level install does not activate unless you ask: the rule and the hook would then apply to every repository on the machine |
| `install.sh --global` | Install into the user-level skill folders instead of a repository |
| `install.sh --global --link` | The same, as a symlink to this checkout: an edit here takes effect at once |
| `install.sh --no-pull` | Update from the checkout as it is, without pulling first |
| `install.sh --force` | Also replace (or, with `--uninstall`, remove) a copy that was edited by hand; the edited copy is kept in a backup folder |
| `install.sh --uninstall` | Remove exactly what the script added |
| `install.sh --dry-run` | Print what would happen, change nothing |

Exit codes: `0` done, `1` wrong option or environment, `3` a hand-edited copy was left alone.

## Activation

A repo install activates the skill, so you do not have to name it:

| Agent | What tells it | When |
|---|---|---|
| Claude Code | A `UserPromptSubmit` hook in `.claude/settings.json`, plus the rule block in `CLAUDE.md` | The hook fires on **every prompt**; the rule is loaded with every session |
| Antigravity, Grok | The rule block in `AGENTS.md` (and `GEMINI.md` if the repo has one) | Loaded as project instructions with every session. These CLIs have no per-prompt reminder hook; their hook files gate tool calls, and this installer does not touch them |

With `--no-activate` (and with `--global` unless you add `--activate`), an agent uses the skill only when the skill's description matches the request, or when you type `/auto-agent-skill`.

No layer can force a model absolutely: these make sure the model *is told*, not that it *obeys*.

## Per-repository configuration

The file `.aas/config` at the repository root. You create it; the agent only reads it.

```
land: pr                    # default: the agent stops at an open PR
land: merge                 # the agent merges when the report is DONE, the review is PASS on that exact diff, a full gate is CLEAR on the merged tree, a CI check shown to run the tests is green, both reviewers are independent, and an independent agent answered APPROVE_MERGE on that head; with no such CI it stops at the PR
standin: deny               # never use a same-provider stand-in reviewer (default: allow)
oracle_compile_red: warn    # count a new test that only fails to compile on the base as red, with a warning (default: block)
prod: always                # answer every production-standard area for every task with code (default: auto)
report_lang: vi             # write the handover report and PR body in Vietnamese; `en` for English (default: auto = the language of your request)
providers: claude, grok     # which providers may receive the request, the plan and the diff (default: claude, grok)
web_search_ok: antigravity  # allow Antigravity, whose web search cannot be switched off, so what it reads can leave in a search query (default: not allowed)
evidence: local             # keep proof images and the evidence bundle on this machine (default: branch = push them to `aas-evidence/<slug>` so a human can see them from the PR; on a public repo, or when visibility is unknown, only after `done_check.py pii-scan` finds no email, phone number or secret)
worktree_copy_files: local.properties, app/libs/*.aar   # gitignored local files copied (never linked) into each task worktree and the oracle's temporary worktrees
android_target_sdk_floor: 36  # the store check's minimum targetSdk (default: a dated value in store_check.py)
ci_wait_minutes: 30         # how long station 6 waits for the PR's CI checks before it writes `CI: running` (default: 30)
timing_sensitive_tests: *Benchmark*, test_latency_*   # tests whose failure may be retried (at most 3 runs, recorded on the receipt); a glob matches the full test id or its last part
gate_total_minutes: 90      # the longest a gate command (`cmd-*`) may run before it is killed (default: 60); a command killed at the cap stops with `needs_human: set gate_total_minutes: <n> in .aas/config`; oracle, mutation and CI waits are capped at 60 minutes
gate_cmd: make test         # a gate command the agent may run; commands are otherwise taken only from machine-readable files (package.json, Makefile, CI workflows, pyproject, …), never from prose such as README or CLAUDE.md; a full-mode gate takes only a CI workflow line, a gate_cmd line or the stack's standard runner
trusted_authors: dependabot[bot], renovate[bot]   # bots whose PRs the agent may run (gate, oracle, install) without a human's `approved by` line; anyone else's PR code needs one first; like continuous_deploy, it counts only while .aas/config is the file preflight recorded and the task's diff does not touch it
task_wall_hours: 12         # stop a task open longer than this wall-clock time (default and maximum: 24)
count_pattern: ^(\d+) tests? passed   # how the gate counts the tests of a run whose runner prints no summary it reads, writes no JUnit XML report and prints no TAP (the first group is the count; one line only)
continuous_deploy: no       # the base does not deploy on merge although it holds a PaaS or GitOps file (vercel.json, fly.toml, an Argo CD or Flux manifest…); without it such a base counts as `cannot tell` and a human merges; it counts only while .aas/config is the file preflight recorded and the task's diff does not touch it
gate_home: real             # run gate, oracle and install commands with your real HOME (default: private = a HOME holding only toolchain caches, never credential files)
perf_budget_pct: 5          # the one PERF threshold: the gate blocks, and reviewers raise P1, when the head is more than this many percent slower than the base (default: 10)
data_rehearsal_rows: 500000 # a migration rehearsed on a table with fewer rows is `lock: not measured at production volume` and a human merges (default: 100000)
coverage_cmd: npx diff-cover coverage.xml   # your changed-lines coverage command; with it (or diff-cover in CI) a gate with no changed-lines figure is UNVERIFIED (default: none, coverage is measured or nothing)
```

Even with `land: merge`, some tasks always stop at the PR for a human to merge: a migration on real data or rehearsed below production volume, money, authentication and authorisation, a new category of personal data, a breaking API change, infrastructure, a rollout without a default-off flag, a base that deploys continuously or whose deployment its files do not show, an irreversible big decision, a big decision that changes an acceptance criterion or user-visible behaviour (an unconfirmed reading of the request included), a performance change until a human runs its load test, a change whose post-merge watch is handed to a human, a review with one independent reviewer or a seat that answered only at low effort, a UI change whose images no independent reviewer could view, a store problem already in the base that the change does not touch (it is handed to its own task), and a tier XS or S task.

**Keep the machine awake while a task runs** (macOS: `caffeinate -i -s`, plugged in). A sleeping Mac breaks the reviewers' connections; closing the lid on battery sleeps regardless.

The `.aas/` folder also holds each task's journal, the converged plan, the untouched answer files of every challenge, review and vote, and the repo memory. It is added to `.git/info/exclude` and never enters git history.

## How it differs from aaf

The skill keeps the process and the rules of aaf. It lacks four things only a program can provide:

- **No sandbox for the author and no command hook.** The agent keeps the hard rules itself; only the reviewer calls are sandboxed.
- **No signed receipt.** The gate receipt is text; its value is that anyone can rerun the same commands on the same commit.
- **No background process.** No task queue and no 24/7 loop; one agent session works one task.
- **No proof that a human approved.** The agent runs with your credentials and writes the journal, so a human approval is a line it types. The guards catch an agent's mistakes and over-reach, not a malicious author; the report lists every approval with the request it closes, so you can check each one.

Because there is no sandbox, a few places here are **stricter** than aaf: git hooks, `.mcp.json` and `.npmrc` are human-only files, and an agent never starts another agent in write mode.

A per-change process does not replace what a product at very large scale also needs outside any single change: load and capacity testing, staged rollout infrastructure, on-call and incident response, security review by people, and compliance sign-off. The skill marks those points as human work instead of pretending to cover them.

## Layout

```
install.sh                      the installer
lib/                            the installer's handling of instruction and settings files
skills/auto-agent-skill/        the skill: SKILL.md, references/, templates/ and scripts/
tests/                          unit tests of the scripts and the installer (standard-library unittest)
.github/workflows/ci.yml        CI: compiles every script and runs the tests on Linux and macOS
VERSION
```

Run the tests with `python3 -B -m unittest discover -s tests -v`.
