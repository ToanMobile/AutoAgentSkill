# AutoAgentSkill

The working process of [AutoAgentFactory](https://github.com/ToanMobile/AutoAgentFactory) (aaf), packaged as a skill that an agent runs by hand. No `aaf` binary is needed.

Three agents rotate: **Claude Code**, **Grok CLI** and **Antigravity CLI**. The agent that takes the task is the author. The other two challenge the plan, review the code and vote on big decisions. The author never approves their own work.

## The workflow

One task moves through nine stations and five states. This is the single-task workflow of aaf, with the engine's work done by the author and the engine's fences replaced by rules the author keeps.

<p align="center">
  <a href="docs/images/task-workflow.png"><img src="docs/images/task-workflow.png" alt="AutoAgentSkill single-task execution workflow: the six-stage pipeline, who does what among the three agents, the ten steps inside the gate, and the unblock ladder T1 to T5" width="100%"></a>
</p>

Click the diagram for the full-size image (a vector copy is at [`docs/images/task-workflow.svg`](docs/images/task-workflow.svg)). The six stages group the nine stations: Spec is station 0, Plan Debate is 1, Implementer is 2–3, Quality Gate is 4, Dual Review is 5, Landing is 6–8.

States: `ready` (stations 0–1) → `running` (2–3) → `gating` (4–5) → `review` (6–7) → `done`. Every new commit sends the task back to the gate, and a review `PASS` is bound to the fingerprint of exactly one diff.

**Who does what on one task**

| Stage | Author (the agent you asked) | The other two agents | Deterministic (scripts and real commands) |
|---|---|---|---|
| Spec and plan | Writes the spec and the plan contract | Challenge the plan blind; vote on open questions | Tier by rule, self-check, convergence computed from their answers |
| Write | Red test first, then the smallest fix | — | Narrow test run |
| Gate | Runs each step, never judges it | Pre-audit a locked-file change | Static checks, locked files, build · lint · test from the base, red→green oracle |
| Review | Checks every citation, merges the two answers | Two blind reviews on clean checkouts: yes/no checklist plus seven scores | Mechanical score, diff fingerprint |
| Land and report | PR, evidence bundle, report | — | Trial merge, CI checks, repo memory |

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
| — | UI/UX: four screen states, accessibility, hit targets, tokens, capture and measurement after render | `references/ui.md` |
| — | Mobile apps: store rules, fixes, four judgement checks | `references/store.md` |
| — | Helper scripts for the deterministic parts: static checks, locked files, oracle, diff fingerprint, prompt builder, command runner, repo memory | `scripts/` |

The agent decides **everything itself** and does not stop to ask. Each choice is recorded and shown in the report under "Questions and decisions": the question, the options, who voted for what, what was chosen and why. Work only a human can do is listed under "Needs a human"; the agent finishes everything else.

The skill is written in English. The agent reports in the language of your request; set `report_lang: vi` in `.aas/config` to always get the report in Vietnamese.

## Requirements

- `git`, `bash`, `python3`.
- At least two of the three CLIs, logged in: `claude`, `grok`, `agy`. Reviews are fully independent only with all three.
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

Commit these folders so the whole team uses them. Run the script again to update; a copy you edited by hand is not overwritten without `--force`.

### Options

| Command | Effect |
|---|---|
| `install.sh --repo <path>` | Install into a repository other than the current directory |
| `install.sh --host claude,agents` | Write only some of the folders |
| `install.sh --activate` | Also add the always-on rule to `CLAUDE.md` and `AGENTS.md` (and `GEMINI.md` if it exists), and a Claude Code reminder hook to `.claude/settings.json` |
| `install.sh --global` | Install into the user-level skill folders instead of a repository |
| `install.sh --global --link` | The same, as a symlink to this checkout: an edit here takes effect at once |
| `install.sh --uninstall` | Remove exactly what the script added |
| `install.sh --dry-run` | Print what would happen, change nothing |

Exit codes: `0` done, `1` wrong option or environment, `3` a hand-edited copy was left alone.

## Activation

Without `--activate`, an agent uses the skill when the skill's description matches the request, or when you type `/auto-agent-skill`. With `--activate`, every session is reminded that every code change follows the skill.

No layer can force a model absolutely: these make sure the model *is told*, not that it *obeys*.

## Per-repository configuration

The file `.aas/config` at the repository root. You create it; the agent only reads it.

```
land: pr                    # default: the agent stops at an open PR
land: merge                 # the agent merges when the report is DONE, the review is PASS on that exact diff, a full gate is CLEAR on the merged tree, CI is green and both reviewers are independent
standin: deny               # never use a same-provider stand-in reviewer (default: allow)
oracle_compile_red: block   # block the gate when a new test does not compile on the base (default: warn)
prod: always                # answer every production-standard area for every task with code (default: auto)
report_lang: vi             # write the handover report and PR body in Vietnamese; `en` for English (default: auto = the language of your request)
```

Even with `land: merge`, some tasks always stop at the PR for a human to merge: a migration on real data, money, authentication and authorisation, a new category of personal data, a breaking API change, infrastructure, a rollout without a default-off flag, a base that deploys continuously, an irreversible big decision, and a UI change whose images no independent reviewer could view.

The `.aas/` folder also holds each task's journal, the converged plan, the untouched answer files of every challenge, review and vote, and the repo memory. It is added to `.git/info/exclude` and never enters git history.

## How it differs from aaf

The skill keeps the process and the rules of aaf. It lacks three things only a program can provide:

- **No sandbox and no command hook.** The agent keeps the hard rules itself.
- **No signed receipt.** The gate receipt is text; its value is that anyone can rerun the same commands on the same commit.
- **No background process.** No task queue and no 24/7 loop; one agent session works one task.

Because there is no sandbox, a few places here are **stricter** than aaf: git hooks, `.mcp.json` and `.npmrc` are human-only files, and an agent never starts another agent in write mode.

A per-change process does not replace what a product at very large scale also needs outside any single change: load and capacity testing, staged rollout infrastructure, on-call and incident response, security review by people, and compliance sign-off. The skill marks those points as human work instead of pretending to cover them.

## Layout

```
install.sh                      the installer
lib/                            the installer's handling of instruction and settings files
skills/auto-agent-skill/        the skill: SKILL.md, references/ and scripts/
VERSION
```
