# Station 4 — Gate

Run the steps in order. A step you could not run is recorded as not run; it is never reported as passed.

Before you start: **commit everything, clean tree**. The gate checks one commit.

```sh
cd "$WT"                                      # the task worktree: every gate command runs here, in every call
BASE=$(git -C "$WT" merge-base origin/<base> HEAD)   # <base> is the branch on the journal's spec: line; this value is <base sha>
                                              # a stacked subtask: BASE=<prerequisite head> until the prerequisite is on base
git status --porcelain                        # must print nothing
G="$EV/gate-$(git rev-parse --short HEAD)"    # $EV = $ROOT/.aas/tasks/<slug>.evidence; the name records HEAD (step 9)
mkdir -p "$G"
LOCK="$ROOT/.aas/tasks/<slug>.lock"            # the task lock; long commands keep its mtime fresh (--touch)
RUNS="$ROOT/.aas/tasks/<slug>.runs"            # register of detached commands (--register)
```

`$G` holds everything this gate run produces: `static.txt`, `locked.txt`, `store.txt`, `proof.txt`, `ORACLE.json`, one `run_logged.py start` directory per command (`scan-<tool>/`, `cmd-<n>/`, `dependants/`, `char-<n>/`, `oracle/`, `mutation-auto/`, `mutation-AC-<n>/`, `sast-<tool>/`; a command started again takes `-r2`, `-r3`: step 7), `guard-tests.json` (step 8), and the three files `gate_receipt.py` writes at step 10: `oracle.txt`, `receipt.txt`, `receipt.json`. A gate result is `[ran]` only when the command and its exit code are in `$G` or in the journal. Anything you concluded by reading is `[agent-reported]`. The proof images, measure logs, area logs and `*-unavailable.log` files the gate reads from `$EV` count only when written after this gate's `static.txt`.

Shell variables do not survive between an agent's tool calls. Either run a block in one call, or write the real value (sha, temp directory) down and reuse exactly that value.

## How the result is computed

`gate_receipt.py` (step 10) applies these rules to the files of `$G` and to git; you never type a result, a reason or a receipt line.

- Steps 1, 2, 3 and 5 are **early blocks**. A change to a human-only file that the original request does not name (step 4) is also an early block. With any early block, **no command runs** at step 7; the receipt says `commands skipped: an earlier step blocked`.
- A **reason that waits for someone else** is not an early block. There are two kinds: a locked file **awaiting approval** (step 4), and **evidence that cannot be produced on this machine**: area evidence (step 10; a dependency audit with no audit tool is the `DEP` case of it), a configured secret scanner or SAST tool that is not installed (step 3), the UI measures (step 6). Set the waiting reasons aside, run steps 5 to 9 in full and compute a **provisional result** as if they were not there:
  - provisional result `CLEAR` → the gate is `BLOCKED: <the waiting reason>` (`head lock…`, `prod: evidence unavailable for <AREA>`), with one line that names what waits: `lock is the only blocking reason; commands, proof and oracle passed`, `area evidence is the only blocking reason; …`, or `lock and area evidence are the only blocking reasons; …`. Only this case may go on to station 5. **This receipt is never rewritten after the review**: it keeps `GATE BLOCKED` and its "only blocking reason" line, and whether the lock was approved is read from `$EV/review-merged.json` (step 4, "What lifts a lock");
  - provisional result other than `CLEAR` → the gate carries those reasons together with the waiting reasons and goes through `unblock.md` like any red gate. Do not write the "only blocking reason" line.
- **What a waiting reason needs.** A hard-tier or soft-tier lock is lifted by the review (step 4). Three waiting reasons can only be lifted by a human; none of them climbs the unblock ladder. Review runs in full, the PR is opened, the report is `NOT DONE`, and the change is **never auto-merged**:
  - a human-only file the request names → `needs_human: approve the diff of <file> on the PR` (step 4);
  - a hard-tier lock whose review ended `PASS` only after adjudication, with a stand-in seated, or with one independent reviewer → `needs_human: approve the locked-file diff <paths> on the PR` (step 4);
  - evidence that cannot be produced here → `needs_human: run <what> for <AREA>`; for a missing audit tool, `needs_human: run a dependency audit for <manifest>` (step 10); `needs_human: run <tool> on the branch` (step 3, a scanner or a SAST tool); `needs_human: UI measures for <screen> — <reason>` (step 6).
- A **disputed `SEC-001` or `SEC-002` hit** (step 3) is the opposite case: nothing is provisional, the gate stays `BLOCKED`, and no PR is opened.
- `BLOCKED` beats `UNVERIFIED`. `CLEAR` means no blocking reason is left.
- The oracle (step 8) runs last, only when the result (or provisional result) up to that point is `CLEAR`, and it can only tighten the result.
- An approval at station 5 lifts exactly the lock reason. It never stands in for a command that did not run or an oracle that did not run, and it never lifts an area-evidence reason.

## 1. Hidden files

Run `check_plan.py selfcheck` on the approved plan (`plan.md` §4) right before this step; it must PASS. `gate_receipt.py` runs it again: a `FAIL` is `BLOCKED: plan: check_plan.py selfcheck FAIL (<items>)`. For an adopted PR (task `pr-<n>`) it passes `--head HEAD`, so every file of the diff it gates (`BASE..HEAD`; after a trial merge, the merged diff) must be in the plan's `files_to_change`; run your own self-check the same way. It also runs `check_plan.py verify-approved --journal <journal> --plan <plan> --ev "$EV"` for **every** kind and tier (the plan's sha256 is on the newest `plan_approved:` line, nothing voided it, and a `CONVERGED` plan round holds its contract; tier XS or S: a `PASS` self-check): anything but exit 0 is `UNVERIFIED: plan: approval not verified by check_plan.py verify-approved (…)`, and the receipt says `plan approval: verified` or `not verified`.

```sh
python3 "$SKILL/scripts/check_plan.py" selfcheck "$ROOT/.aas/tasks/<slug>.plan.md" --journal "$ROOT/.aas/tasks/<slug>.md"   # task pr-<n>: add --base "$BASE" --head HEAD
git ls-files -v | grep -E '^[a-zS] '
```

Any line printed (a file marked `skip-worktree` or `assume-unchanged`) → `BLOCKED: hidden files: N file(s) marked skip-worktree or assume-unchanged`.

## 2. Change set

```sh
git diff --name-status -M "$BASE" HEAD
```

Four kinds: added, modified, deleted, renamed (the old path counts too). Compare the set with the plan's `files_to_change` now; `gate_receipt.py` decides the rest of this step from the same diff and prints it on the receipt:

- **Scope.** A file outside the scope paths of the newest `spec:` line (`scope=`), and not added by a big `decision:` (pass it as `--scope-add <path>`; a `decision:` line with `class: big` must name it as a whole word; never the root, a glob or `..`) → `BLOCKED: scope: N file(s) outside the task scope`. Take that change off the branch. Never widen the scope yourself to pass this step. A root scope (`.`, `*`, `**`) is refused unless the tier is `L` and a `decision:` line holds `scope=<it>`.
- **Risk areas.** The active areas are the plan's `risk_areas` plus every area a changed path or an added production line triggers (`production.md` §1 as far as the diff shows it: path words such as `auth`, `migration`, `payment`, `cache`; files such as `*.sql`, `*.proto`, `*.tf`, `Dockerfile`, a manifest, version catalog or lockfile for `DEP`, `*.tsx` or a `layout/`, `views/`, `pages/`, `screens/` or `presentation/` path for `UI`; added lines with SQL DDL/DML or migration calls for `DATA`, route declarations for `API`, payment SDK calls for `MONEY`, SwiftUI, Compose or Flutter views for `UI`; added **or removed** lines with authentication or authorisation code for `SEC` (`authoriz…`/`authent…`, `permission`, role checks, `@PreAuthorize`, `@Secured`, `requireAuth`, `isAdmin`, `jwt`, `session`, `csrf`, password hashing, `canActivate`, auth middleware, an RLS `policy`); the receipt's `area triggers:` line names the path, or `<path>:<line> (content)`). A triggered area the plan does not declare active → `BLOCKED: plan: undeclared risk area <AREA> (<where>)`; go back to station 1 and declare it — a trigger cannot be answered `N/A`. Four more content triggers, each one small pattern on a production line (tests, docs and lockfiles are not read):

  | Trigger | Pattern (`gate_receipt.py`) | Area |
  |---|---|---|
  | A new outbound HTTP or gRPC client call (added line) | `requests`/`httpx`/`aiohttp`/`axios`/`got`/`ky`/`superagent`/`urllib3`/`reqwest`/`ureq` `.get(`, `.post(`… `.Session(`/`.Client(`; a bare `fetch(` or `axios(`; `urlopen(`; Go `http.Get(`/`Post(`/`NewRequest(`; `new OkHttpClient`/`RestTemplate`/`HttpClient`/`XMLHttpRequest`; `WebClient.create(`; `URLSession.shared`; `AF.request(`; `grpc.Dial(`/`NewClient(`/`insecure_channel(`/`secure_channel(`; `ManagedChannelBuilder`; `<x>pb.New<X>Client(`; `_pb2_grpc.<X>Stub(` | `RELY` |
  | A new metric or tracing call (added line; a log call alone is not one) | `metrics`/`statsd`/`meter`/`prometheus`/`prom`/`otel`/`opentelemetry`/`tracer`/`registry` `.` a counter, gauge, histogram, timer, summary, `increment`, `decrement`, `observe`, `record` or `start_span` call (an unbounded label can take a metrics store down) | `OBS` |
  | A SQL query (changed line) | On an added line: `SELECT … FROM` on one line, at a line start or just after a quote or `(`; an upper-case `SELECT <column>,` / `SELECT *` opening a line or a string (a query split over lines); a lower-case `select <x>` that opens a string; an upper-case `WHERE`, `JOIN`, `GROUP BY` or `ORDER BY` opening a line or a string. Or any added or removed line within 3 lines of a SQL keyword line (`SELECT`, `FROM`, `WHERE`, `JOIN`, `INSERT INTO`, `UPDATE`, `DELETE FROM`, `GROUP BY`, `ORDER BY`, `HAVING`, `UNION`, upper-case, opening a line or a string) in the head file (the base file, for a removed line): a changed `AND …` line inside a query counts | `PERF` **or** `DATA`: either one declared active answers it; neither → `undeclared risk area PERF (<path>:<line> (content: SQL query; PERF or DATA))` |
  | A removed or renamed field of a response type or serializer (removed line, not added back as it was) | a serialisation name on the line: Go `` json:"<name>" ``, `@JsonProperty`, `@SerializedName(`, `@SerialName(`, `@Json(name =`, `[JsonProperty(`/`[JsonPropertyName(`, `serde(rename =`, DRF `serializers.<X>Field(`, marshmallow `fields.<Type>(`; or a field declaration (`name: Type`, `Type name;`, Go `Name Type`) in a file named `*serializer(s).*`, `*response(s).*`, `*dto(s).*` or under a `serializers/`, `responses/`, `dto(s)/` directory | `API` |

  These raise the area exactly as a path would; none of them makes `ROLLOUT` `cannot tell` by itself.
- **Merge risk**, read from the diff, never declared. The receipt line `merge risk: SEC <r>; DATA <r>; API <r>; ROLLOUT <r>` (and `merge_risk` in `receipt.json`, `{"SEC": {"result": "found|none|cannot tell", "evidence": "…"}, …}`) gives each area `found <path>:<line> (<what>)`, `none` or `cannot tell`. It never blocks the gate; `done_check.py` makes every `found` or `cannot tell` a merge blocker (`production.md` §4):
  - `SEC`: `` found <path>:<line> (auth pattern `<match>`) `` at the first added or removed production line of the `SEC` patterns above (`removed line, ` before `auth` for a removed one); `SEC` active with no such line → `cannot tell`.
  - `DATA`: `found` for an added or changed migration file, or added SQL with `DROP`, `TRUNCATE`, `ALTER … DROP|RENAME`, `RENAME TABLE|COLUMN`, a `DELETE` or `UPDATE` with no `WHERE`, a `NOT NULL` column added with no default, or `fallbackToDestructiveMigration`. A `.sql` hunk is read statement by statement (split at `;`); any other file line by line.
  - `API`: `found` for a removed or renumbered field, `rpc` or `message` in a `.proto`; a removed path, property or enum value, or an added `required`, in an OpenAPI/Swagger file; a removed field in a GraphQL schema; a removed route; a removed or renamed exported symbol of a public package (a `package.json` without `"private": true`, a crate without `publish = false`, a Go module outside `internal/` and `main`, a Python project, a Swift `.library`, a Gradle or Maven build that publishes). An exported symbol removed where no manifest says whether its package is published → `cannot tell`.
  - `ROLLOUT` (only when `ROLLOUT` is active): the flag the plan's `ROLLOUT` entry names (`"flag": "<name>"`) is looked for on **added production lines with their comments taken out** (string literals stay: a flag is often a string key; test files and docs are not read). Then, from what follows each mention on its line (or, when the line only opens the entry — `<key>name</key>`, `name:`, `"name": {` — on the next three added lines of the same hunk, as in a plist, XML or YAML remote-config default): a default of `false`, `off`, `0` or `disabled` (after `=` but not `==`, `:`, `,`, `(`, `=>`, `??`, `||` or `default…`; `<false/>`, `<value>false</value>`) → `none`; a default of `true`, `on`, `1` or `enabled` anywhere → `found … defaults on at <path>:<line>`; the flag on no such line → `found the plan's flag <name> is not in the diff's added production code`; the flag there with no default to be seen (a bare `isEnabled("<name>")`, a default that lives on a server) → `cannot tell`; a line that mentions the flag and negates or compares (`!=`, `==`, `not `, `!` before the call, `is False`, `is not`, `?:`: `env('X', default='off') != 'off'` runs the new code by default) → `cannot tell`; a value given to the flag that is neither on nor off (`percent(100)`, a variable), or a rollout share above zero → `cannot tell`; the entry names no flag → `cannot tell`. `none` is left only for a literal off default with no such line; a default on anywhere stays `found`.
- **Changed public symbols.** The receipt derives the top-level declarations the diff adds, removes or changes (`export`, `pub fn`/`pub struct`…, `public`/`open`, top-level `def`, `class`, Go `func`/`type` with a capital, Kotlin `fun`/`class`/`interface`) into `$EV/signatures-derived.txt`, one `<name> — <added|removed|changed> <path>:<line>` per line, and prints `signatures: <n> derived, <m> not in plan` (`<m>`: removed or changed ones that the plan's `changed_signatures` does not name). The reviewers search the callers of the plan's list and of this file (`check_review.py --derived-signatures`, `review.md` §4).
- **Tier**, by `plan.md` §3 on the real diff: `L`, `XS`, `S` or `M`, with its reasons on the `tier reasons:` line. The tier on the receipt is the task's tier from here on; what it changes in this gate is the tier table of `SKILL.md`. A plan that said `S` or `XS` while the diff gives another tier → `BLOCKED: tier: the plan says <T>, the diff gives <T>`; back to station 1. A plan of `M` is never lowered: a diff that alone gives `S` or `XS` stays `M`.

## 3. Static checks on added lines

Only **added** lines are examined (`git diff -U0 "$BASE" HEAD`, lines starting with `+`), which includes the whole content of new files.

```sh
python3 "$SKILL/scripts/static_check.py" "$BASE" HEAD --repo "$WT" [--production-path <path>]… > "$G/static.txt"; echo "exit $?" >> "$G/static.txt"
```

Pass one `--production-path` per entry of the plan's `production_paths`; the output's first line, `production paths: <paths|none>`, records the list, and `gate_receipt.py` refuses a `static.txt` made with another list. Exit 0: no critical finding. Exit 2: at least one critical finding. Exit 1: the check did not run → `UNVERIFIED: static checks did not run`. The script prints `RULE severity path:line` and never the matched text. Its output is the `[ran]` evidence; the table below is the definition it implements.

| Rule | Severity | Catches | Does not apply in |
|---|---|---|---|
| `SEC-001` | Critical | PEM private key; tokens `AKIA…`, `ghp_`/`gho_`/`ghu_`/`ghs_`/`ghr_`, `github_pat_`, `sk-…` (including `sk-ant-`, `sk-proj-`), `glpat-`, `xoxb-`/`xoxp-` and the other `xox?-` forms, `AIza…`, `sk_live_`/`rk_live_`, a JWT, a password inside a URL (`scheme://user:pass@`; not flagged when the password part is entirely one placeholder: `${...}`, `$NAME`, `{...}`, `{{...}}`, `%s`, `%(name)s`, `<...>`), a GCP service-account key | Applies everywhere, including tests, comments and docs |
| `SEC-002` | Critical; in a test file too, unless every matched value is a fixture placeholder (`_secrets.is_placeholder`: `example`, `dummy`, `test`, `fake`, `changeme`, `xxx…`, `***`, `<…>`, `${…}`), then Warn | A name that contains `password`, `passwd`, `secret`, `token`, `api_key` or `apikey` (any case; snake, kebab or camel; a quoted key or not) given, by `=`, `:` or `=>`, a quoted string of 4 or more characters with at most one space (a sentence of UI copy is not flagged; nor is a value that is entirely one placeholder: `${...}`, `$NAME`, `{...}`, `{{...}}`, `%s`, `%(name)s`, `<...>`) | Applies everywhere, comments and docs included; no marker turns off a Critical one |
| `LAZY-001` | Critical | Placeholder text "... existing code ...", "TODO: implement" (also in comments and `.md`). Code: `todo!(`, `unimplemented!(`, `NotImplementedError` | The code part skips comments and docs; in tests, `pytest.raises(NotImplementedError)` and `assertRaises(...)` are exempt |
| `ERR-001` | Critical | Empty `catch (...) { }`; `except …: pass`; JS `.catch(() => {})`; Go `if err != nil { }` with an empty body — each also when the opener and the empty body sit on separate added lines with only comment or blank lines between; a comment inside the braces is not a body | Comments, docs |
| `ERR-UNWRAP` | Critical | Added production line forcing a value out: Rust `.unwrap()`/`.expect(`, Kotlin `!!`, Swift `try!`/`as!`/an implicitly unwrapped `Type!` after `:`, TypeScript non-null `!.`; strings and comments are not read | Test files, a Rust `#[cfg(test)]` module, comments, docs |
| `LOG-001` | Warn | `console.log(`, `System.out.println(`, `.printStackTrace(`, `dbg!(` | Test files, comments, docs. `console.log(` and `System.out.println(` are reported as `info` (no points) when the base version of the same file already makes that call — the program's own output channel; the line shows `base=<line>`. A new file gets no such exemption, and `.printStackTrace(` and `dbg!(` never do |
| `TEST-SKIP` | Warn | A disabled or skipped test: Rust `#[ignore]`; JS `xit`/`fit`/`xdescribe`/`.skip`/`.only`/`.todo`; pytest `mark.skip`/`skipif`/`xfail`; JUnit `@Ignore`/`@Disabled`; Go `t.Skip`/`t.Skipf`/`t.SkipNow`; C# `[Ignore]`/`Skip=`; Swift `XCTSkip` | Outside test files (for Rust: every `.rs` file) |
| `ALLOW-001` | Warn | Every newly added `aaf:allow(` marker, whatever is inside the parentheses. Each line ends with `suppresses=<RULE>` or `suppresses=none`, which `mech_score.py` reads (`review.md` §2) | — |

A comment is a line that holds nothing but a comment: code after a closed `/* … */` on the same line is still checked. A doc is a `.md`, `.markdown`, `.rst` or `.adoc` file; `.txt` is not.

Only Critical blocks: `BLOCKED`, reason `static checks: N critical finding(s)`. Warn findings go into the receipt and cost points at station 5.

**A `SEC-001` or `SEC-002` hit you believe is a false positive.** No agent may clear it: not you, not a reviewer, not a vote, and there is no marker for it. If the value can be written another way that is still correct (read it from the environment, use a placeholder), do that and gate again. Otherwise the gate stays `BLOCKED`; write `needs_human: confirm <RULE> false positive at <path>:<line>`; the task ends `NOT DONE` without entering the unblock ladder (`unblock.md`, direct exits). Once the human closes that line by its id (`unblocked: N<k> — …`), gate again with `--sec001-confirmed <path>:<line>=N<k>` (`--sec002-confirmed` for `SEC-002`): `gate_receipt.py` checks the journal, writes one line per confirmed hit, `<RULE> confirmed by a human: <path>:<line> (N<k>)`, and does not count that hit as blocking; `done_check.py` checks that `N<k>` is that closed line. A secret scanner that reports the same value still blocks. **Do not push the branch and do not open a PR:** if the hit is real, the secret must not leave the machine.

**Secret scanners.** Whenever `gitleaks` or `trufflehog` is installed, run it over the same range with redaction on, **whether or not the repo configures it**; `detect-secrets-hook` runs when the base configures it (`.secrets.baseline`). Each runs in its own directory, one at a time: `start` it, then `wait` on it until it ends before the next one starts:

```sh
python3 "$SKILL/scripts/run_logged.py" start "$G/scan-gitleaks" --register "$RUNS" --clean-env -- gitleaks detect --no-banner --redact --log-opts "$BASE..HEAD"            # exit 1 = findings
python3 "$SKILL/scripts/run_logged.py" wait "$G/scan-gitleaks" --max 540 --total 1800 --idle 1200 --touch "$LOCK"
python3 "$SKILL/scripts/run_logged.py" start "$G/scan-trufflehog" --register "$RUNS" --clean-env -- trufflehog git "file://$PWD" --since-commit "$BASE" --fail --no-update   # exit 183 = findings
python3 "$SKILL/scripts/run_logged.py" wait "$G/scan-trufflehog" --max 540 --total 1800 --idle 1200 --touch "$LOCK"
python3 "$SKILL/scripts/run_logged.py" start "$G/scan-detect-secrets" --register "$RUNS" --clean-env -- sh -c 'detect-secrets-hook --baseline .secrets.baseline $(git diff --name-only --diff-filter=AM "$0" HEAD)' "$BASE"
python3 "$SKILL/scripts/run_logged.py" wait "$G/scan-detect-secrets" --max 540 --total 1800 --idle 1200 --touch "$LOCK"
```

A finding → `BLOCKED: static checks: secret scanner: <tool> reported findings`; never copy a matched value anywhere. Only the command above counts (gitleaks may add `--report-path`, `--report-format`, `-v`; trufflehog `--json`, `--no-verification`); another subcommand, range or option is not counted → `UNVERIFIED`, or `BLOCKED` for a configured scanner. An installed scanner with no run directory → `UNVERIFIED`; one the base configures (its file, or a hook entry in `.pre-commit-config.*`) → `BLOCKED: secret scan: <tool> configured but not run`. A configured scanner that is not installed here is not installed by you: save the failed attempt as `$EV/scan-<tool>-unavailable.log` and write `needs_human: run <tool> on the branch`; the reason `secret scan: <tool> unavailable here` waits for a human ("How the result is computed"). Never add an ignore entry or a baseline entry to make a finding go away: the scanner's files are locked files.

**SAST.** Run each of these that is installed (never install one), over the changed production files only, each in `$G/sast-<tool>` through `run_logged.py start … --clean-env`, one at a time like the scanners:

| Tool | When | Command (`<files>`: the changed production files it reads) | Findings |
|---|---|---|---|
| `semgrep` | Only with the repo's own config on the base, `.semgrep.yml` or `.semgrep/` (registry rules download; never used) | `semgrep scan --config "$G/sast-config/.semgrep.yml" --error --severity ERROR --metrics off <files>` | exit 1 |
| `bandit` | Python files in the diff | `bandit -q --severity-level high <files>` (never `-r`), plus `-c "$G/sast-config/<bandit.yml or pyproject.toml>"` or `--ini "$G/sast-config/.bandit"` when the base has that config | exit 1 |
| `gosec` | Go files in the diff | `gosec -quiet -severity high ./<dir>/...` for each changed package, plus `-conf "$G/sast-config/<.gosec.json or .gosec.yml>"` when the base has it | exit 1 |
| `brakeman` | A Rails app (`rails` in the base's `Gemfile`, `config/application.rb`) with Ruby or view files in the diff | `brakeman -q --no-pager -w3 --only-files <files>`, plus `-c "$G/sast-config/config/brakeman.yml"` and `-i "$G/sast-config/config/brakeman.ignore"` for each the base has | exit 3 |

**Configs come from the base**, never from the branch: copy each one the base has into `$G/sast-config/` under the same path before the run (`mkdir -p "$G/sast-config" && git archive "$BASE" .semgrep.yml | tar -x -C "$G/sast-config"`, the same for `.semgrep/` or the tool's file). The receipt checks that every config flag names such a copy, byte for byte the base's file, and that a config the base has is passed; else the run is not counted. Brakeman reads `config/brakeman.*` on its own, so a branch that changes one needs the base's copy passed; with none on the base the run is not counted. A branch that changes a SAST configuration or ignore file changes a human-only locked file (step 4).

A finding (high or critical, in a changed file: there is no base comparison, so a finding the file already had counts too) → `BLOCKED: sast: <tool> reported a high or critical finding`; an earlier run's finding stands. A tool the base configures (its file above, `[tool.bandit]` in `pyproject.toml`, a `.pre-commit-config.*` hook, `gosec` in `.golangci.*`) that did not run → `BLOCKED: sast: <tool> configured but not run`; configured but not installed here → save the attempt as `$EV/sast-<tool>-unavailable.log`, a reason that waits for a human (`needs_human: run <tool> on the branch`). Installed, applicable and not run → `UNVERIFIED`. Another command, or one that skips a changed file → not counted. The receipt prints `sast: <tool> exit <n> · …`, or `sast: none installed`.

**Skipped by every rule except `SEC-001`:** directories `target`, `build`, `node_modules`, `dist`, `.gradle`, `Pods`, and every `*.lock` and lockfile (`package-lock.json`, `pnpm-lock.yaml`, `yarn.lock`, `go.sum`, `Package.resolved`, `Cargo.lock`, `Gemfile.lock`, `poetry.lock`, `composer.lock`, `Podfile.lock`) — a registry URL with a password in a lockfile is still a secret. **Skipped entirely:** binary files.

**A test file** is one that sits under `tests`, `test`, `__tests__`, `androidTest`, `integrationTest`, `spec`, `e2e`, `.maestro` (a Maestro flow; the workspace config `.maestro/config.y*ml` is runner configuration, not a test); or is named `test_*`, or contains `_test.`, `.test.`, `.spec.`; or whose name ends in `Test`, `Tests`, `Spec`; or sits under a test-data directory `testdata`, `fixtures`, `golden`, `goldens`, `snapshots`, `__snapshots__`. Step 4 and the oracle use this same definition, and all three take the plan's `production_paths` as exceptions: `static_check.py` and `locked_files.py` with one `--production-path <path>` per entry, the oracle from `ORACLE.json` (step 8).

**Suppression marker:** `aaf:allow(<RULE>) <reason>` written on the line itself turns off exactly that rule on exactly that line, and only when a reason follows it in the same comment. `SEC-001`, and a Critical `SEC-002` (any file whose value is not a fixture placeholder), cannot be suppressed; `ERR-UNWRAP` can, like `ERR-001`. Every added marker is reported as `ALLOW-001` and counted in `suppressions`, whether or not it suppressed anything. **A file that carries the marker becomes a locked file** (step 4), so adding a marker means going through approval.

## 4. Locked files

A locked file decides what "correct" means, or decides what the agent is allowed to do.

This step examines the **committed diff**. The journal, plan, evidence and memory under `.aas/` are your working files and live outside git; they never appear in a diff. A diff with a `.aas/…` path means something was committed by mistake.

```sh
python3 "$SKILL/scripts/locked_files.py" "$BASE" HEAD --repo "$WT" --gate-file <script 1> --gate-file <script 2> [--production-path <path>]… > "$G/locked.txt"; echo "exit $?" >> "$G/locked.txt"
```

Pass one `--gate-file` for **every** file the gate commands of step 7 rely on (see "Always locked" below); resolve the commands first, then run this step. `locked_files.py` exits 0 with no locked change, 3 with locked changes, 1 when it did not run (`UNVERIFIED: locked-file check did not run`; an empty diff included: the wrong directory). It prints one line per locked change, `<tier> <status> <path> <blob hash> — <reason>`; a sensitive path is printed as `human <status> <path> <blob hash> — sensitive path`. A `--gate-file` path is taken relative to `$WT`, then to the repo root, and may be a directory; a path that exists on neither base nor HEAD makes the script exit 1. The script's output is the `[ran]` evidence and the lock fingerprint; the tables below are the definition. Pass one `--production-path` per entry of the plan's `production_paths`; the script prints each back as `production path: <path>`, and `gate_receipt.py` refuses a `locked.txt` made with another list.

| Group | Patterns |
|---|---|
| Existing tests | Every test file and test-data file by the definition of step 3 (`tests/`, `test/`, `__tests__/`, `androidTest/`, `integrationTest/`, `spec/`, `e2e/`, `.maestro/` flows; `test_*`, `*_test.*`, `*.test.*`, `*.spec.*`, `*Test`, `*Tests`, `*Spec`; `testdata/`, `fixtures/`, `golden/`, `goldens/`, `snapshots/`, `__snapshots__/`) |
| Test, build, lint and format configuration | `jest.config.*`, `vitest.config.*`, `pytest.ini`, `conftest.py`, `tox.ini`, `setup.cfg`, `noxfile.py`, `.coveragerc`, `.maestro/config.y*ml`, `phpunit.xml*`, `karma.conf.*`, `playwright.config.*`, `cypress.config.*`, `tsconfig*.json`, `gradlew`, `settings.gradle*`, `gradle/wrapper/**`, `gradle.properties`, `buildSrc/**`, `Makefile`, `GNUmakefile`, `Taskfile.y*ml`, `justfile`, `.justfile`, `Dockerfile*`, `docker-compose*.y*ml`; lint, format and type checks: `eslint.config.*`, `.eslintrc*`, `.golangci.*`, `.flake8`, `ruff.toml`, `.ruff.toml`, `mypy.ini`, `.mypy.ini`, `pylintrc`, `.pylintrc`, `.rubocop.yml`, `clippy.toml`, `.clippy.toml`, `rustfmt.toml`, `.rustfmt.toml`, `biome.json`, `biome.jsonc`, `.prettierrc*`, `prettier.config.*`, `.stylelintrc*`, `stylelint.config.*`, `.swiftlint.yml`, `.swiftformat`, `detekt*.yml`, `checkstyle*.xml`; toolchain and bundler: `.cargo/config`, `.cargo/config.toml`, `rust-toolchain*`, `babel.config.*`, `.babelrc*`, `vite.config.*`, `webpack.config.*`, `rollup.config.*` |
| Manifests | `Cargo.toml`, `package.json`, `build.rs`, `build.gradle*`, `pyproject.toml`, `requirements*.txt`, `setup.py`, `go.mod`, `Podfile`, `Package.swift`, `pom.xml`, `Gemfile`, `composer.json`, `pubspec.yaml`, `*.csproj`, version catalogs `*.versions.toml` (`gradle/libs.versions.toml`) |
| Control | `.github/workflows/**`, `.github/actions/**`, `action.yml`, `action.yaml`, `.gitlab-ci.yml`, `.circleci/**`, `Jenkinsfile`, `azure-pipelines.yml`, `bitbucket-pipelines.yml`, `.buildkite/**`, `.autofactory/**`, `.aas/**`, `.adb-allowlist`, `.adb-denylist`, `.gitattributes`, `.gitmodules`, `.npmrc`, `CODEOWNERS`, `.envrc`, `.vscode/tasks.json`; hook runners (`.husky/**`, `.githooks/**`, `.pre-commit-config.*`, `lefthook*.y*ml`, `.lefthook*.y*ml`, `.lintstagedrc*`, `lint-staged.config.*`, `.overcommit.yml`); dependency bots (`.github/dependabot.y*ml`, `renovate.json*`, `.renovaterc*`); secret-scanner configuration (`.gitleaks.toml`, `.gitleaksignore`, `.trufflehog.yml`, `.trufflehog.yaml`, `.secrets.baseline`); SAST configuration and ignore files (`.semgrep.y*ml`, `.semgrep/**`, `.semgrepignore`, `.bandit`, `bandit.y*ml`, `.bandit.y*ml`, `.gosec*`, `config/brakeman.yml`, `config/brakeman.ignore`) |
| Agent configuration | The one list of files an agent CLI loads as instructions, printed by `locked_files.py --print-agent-paths` (the review checkouts of `reviewers.md` leave out this list and the sensitive paths: `--print-checkout-excludes`): `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `AGENT.md`, `GEMINI.md`, `GROK.md`, `.cursorrules`, `.windsurfrules`, `.clinerules`, `.github/copilot-instructions.md`, `.github/instructions/**`, `.aider.conf.yml`, `.mcp.json`, and the directories `.claude/`, `.agents/`, `.agent/`, `.gemini/`, `.codex/`, `.opencode/`, `.grok/`, `.cursor/`, `.windsurf/`, `.clinerules/`, `.continue/` |
| Sensitive paths | `.env*`, `*.pem`, `*.p12`, `*.jks`, `*.keystore`, `id_rsa*`, `credentials*.json`, `**/secrets/**`, provisioning profiles (`*.mobileprovision`, `*.provisionprofile`), `google-services.json`, `GoogleService-Info.plist` |

Every pattern matches at **any depth** of the tree (`pkg/.claude/settings.json`, `sub/.mcp.json`) and, except for the test definition, without regard to letter case (`makefile`, `Key.PEM`). A sensitive path wins over the test group: `tests/.env.test` is human-only.

**Which operations are locked:**

- **Modify, delete:** locked when the path matches any pattern.
- **Add:** locked only when the path matches a pattern that is **not in the test group**. Adding a new test file is free. Adding a sensitive path is locked.
- **Rename:** locked when the old path is locked (moving a locked file elsewhere), or the new path matches a non-test pattern.
- Also: every changed file whose content on base or on HEAD carries an `aaf:allow(` marker.
- **Always locked, whatever the file name:**
  - a file that becomes or stops being a **symlink** or a **submodule**: `git diff --raw "$BASE" HEAD` shows mode `120000` or `160000` on the old or the new side;
  - **a file the gate commands rely on**: a script file a command of step 7 executes, named in its command string or run by it directly (an argument such as `tests` or `.` in `-s tests -t .` is not one) (`Makefile` when the command is `make test`, `scripts/ci.sh` when the command calls it). Editing that file is editing the scale itself.

**Three approval tiers:**

| Tier | Contains | Who approves |
|---|---|---|
| Human-only | `.autofactory/**`, `.aas/**`; CI definitions (`.github/workflows/**`, `.github/actions/**`, `action.yml`, `action.yaml`, `.gitlab-ci.yml`, `.circleci/**`, `Jenkinsfile`, `azure-pipelines.yml`, `bitbucket-pipelines.yml`, `.buildkite/**`); agent hook and settings files (`.claude/settings*.json`, `.claude/hooks/**`, `.agents/hooks.json`, `.agent/hooks.json`, `.gemini/settings*.json`, `.codex/config*`, `.cursor/hooks*`, `.cursor/hooks/**`, `.grok/config*`, `.grok/settings*`, `.grok/sandbox.toml`, `.grok/requirements.toml`, `.grok/hooks*`, `.grok/hooks/**`, `.grok/plugins/**` and equivalents); `CODEOWNERS` (who must approve), `.envrc` and `.vscode/tasks.json` (commands a tool runs on its own); hook runners and dependency bots (the Control row above); secret-scanner configuration (`.gitleaks.toml`, `.gitleaksignore`, `.trufflehog.y*ml`, `.secrets.baseline`) and SAST configuration and ignore files (the Control row: a weaker rule set or ignore entry silences the scan for every later change); `.mcp.json`, `.npmrc`, `.gitattributes`, `.gitmodules`, `.adb-allowlist`, `.adb-denylist`; every sensitive path; every script named by a gate command; symlinks, submodules, nested repos | **No agent can approve**, and two reviewer `PASS` verdicts are not enough. See "Human-only files" below |
| Hard | Every other locked file that is not purely a test: manifests, runner configuration, agent instructions (`CLAUDE.md`, `AGENTS.md`, skills), files carrying an allow marker; an existing test whose changed or removed lines hold an assertion or declare a test (`existing test, assertion or test case changed or removed at base line(s) <n>, …`) | A **consensus PASS** from two reviewers whose provider differs from yours, at station 5. A `PASS` reached through adjudication is not enough; a `PASS` with a stand-in seated is not enough; a `PASS` of one independent reviewer is not enough |
| Soft | Existing test files whose change touches no assertion and no test declaration. The script's line ends with `existing test, additions only` or `existing test, lines changed or removed` (a statement added inside an existing function, class or fixture counts as changed: `lines added inside an existing body after base line(s) <n>; counts as lines changed or removed`); `plan.md` §3 reads that difference for the tier | Any review `PASS` at station 5 (`review.md` §10) |

A manifest stays in the hard tier even when a gate command reads it (`package.json` for `npm test`, `Cargo.toml` for `cargo test`): the command text that the gate runs comes from the base (step 7), so the branch cannot redefine it. A **script** the command executes (`scripts/ci.sh`, a `Makefile` target's recipe) runs from the tree under test, which is why it is human-only.

**Fingerprint of the locked changes:** the lines in `$G/locked.txt` — `(tier, status, path, blob hash)` for every locked file changed — are the lock fingerprint. An approval is valid for exactly that set of lines. One more byte changed in any locked file, or one locked file added or dropped, and the approval is void.

**Human-only files** come in two cases:

- **The original request does not name the file** → you do not edit it. If you already did, take the change off the branch, write `needs_human:`, and do the rest of the task. Leaving it on the branch is an early block: `BLOCKED: head lock: human-only file changed`.
- **The `request:` line names that exact file or directory** (the user's own words, not the words of an issue, a comment or another agent) → you may edit exactly that file. The lock waits for a **human**: reason `head lock: human approval required for <file>`, handled as a lock awaiting approval under "How the result is computed". Review still runs in full. The PR is opened but is **never auto-merged**; write `needs_human: approve the diff of <file> on the PR`, and the report is `NOT DONE`.
- `.aas/**` and agent hook and settings files always follow the first case, even when the request names them.
- A **sensitive path** also always follows the first case: you never add, change, delete or overwrite one, even when the request names it (`SKILL.md`, Hard rules). Write `needs_human: <add | change> <path> — sensitive file` and do the rest of the task.

**A hard-tier or soft-tier locked file not yet approved** → reason `head lock: N locked file(s) changed without approval`, handled under "How the result is computed".

**What lifts a lock.** When the merged review result (`$EV/review-merged.json`, `review.md` §10) reaches the level in the table above, on exactly that lock fingerprint and that diff fingerprint, the lock reason is lifted. Nothing is written back to the receipt: at step 10 the review has not happened, so its lock line says `awaiting review`, and the receipt stays as it was written. From then on the receipt with `lock is the only blocking reason` **counts as the `CLEAR` receipt of that head** wherever this skill asks for a `CLEAR` gate or a `CLEAR` receipt (the report, the PR, the merge conditions, a prerequisite subtask, the ladder reset of `unblock.md`, repo memory); `done_check.py` applies exactly this rule; a human-only file, or a hard-tier lock below a consensus, counts only once its `needs_human: approve …` line is closed by its id after the newest `review:` line, and area evidence that is unavailable never counts.

**A hard-tier lock and a `PASS` below a consensus.** The review passed, but not at the level the hard tier asks for — `PASS after adjudication`, a `PASS` with a stand-in seated (`reviewers.md`), or `PASS (one independent reviewer)` — and there is no finding left to fix. Do not ask the reviewers again and do not enter the unblock ladder. The lock now waits for a human. Open the PR, write `needs_human: approve the locked-file diff <paths> on the PR`; the report is `NOT DONE` (`done_check.py` lists the item) and the change is **never auto-merged**. A `REWORK` is not this case: fix the findings and review again.

## 5. Mobile app

Run this when `store_check.py`'s `mobile_kind` finds a mobile app in the repo. How to detect each rule, how to fix it, how to resolve `unresolved` items and the four judgement checks (account deletion, Sign in with Apple, payments, placeholder content) are in `store.md`. Only Critical blocks (`store compliance: N critical finding(s)`). A Critical finding on a line the diff does not add is marked `[pre-existing]` in scoped mode and **stays Critical**: it is counted, exits 2 and blocks in both modes. Never fix it silently in this task; `store.md` §2 ("A pre-existing critical finding") says what to do: a separate task merged into the base first, or the user widens this task, and until then `needs_human: store <CODE> at <path>:<line> is pre-existing — …`.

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

```sh
{ echo '$ store_check.py --repo . --scoped-base <base sha>'; python3 "$SKILL/scripts/store_check.py" --repo . --scoped-base "$BASE"; echo "exit $?"; } > "$G/store.txt" 2>&1     # full mode: no --scoped-base
```

It reads tracked files only and ends with the line `store: <c> critical · <w> warn[ (<p> pre-existing)] · unresolved: <u>` (`store: not applicable` for a repo in which `mobile_kind` finds no mobile app, `store.md`); a value it cannot see is `unresolved`. Exit 2 with that line is a critical finding, exit 2 without it a failed run. When step 7 builds the app, run it once more with step 5's own flags and `--merged-manifest <file>` and append command, output and `exit` line under `merged manifest:` (`store.md` §1); the receipt reads each run up to its `exit` line; with no build, `unresolved` items stay `unresolved — no build in this gate`. A repo with a mobile project and no `store.txt` → `UNVERIFIED: store checks did not run`.

## 6. UI evidence (proof)

Needed when the change touches the interface or an on-device flow. At this step you only **decide whether it is needed**. The images are captured **after** the commands of step 7 pass; if proof is needed then and is missing or invalid → `BLOCKED: proof required`.

An image is valid when all of these hold:

- it is captured from the app **actually running**, built from **exactly the commit under gate**: on a device or emulator, or, for a web surface, in a headless browser loading a local server that serves that build;
- it is a PNG of at least 8192 bytes and 100×100 px, not blank and not a single colour, written after this gate's `static.txt` (move images of an earlier gate out of `$EV/proof/`);
- an Android device or emulator is named in the base's `.adb-allowlist` and not in its `.adb-denylist` (the AVD name as well as the serial; each list is read line by line, cut at `#`: a commented-out device is not listed, and an allowlist of comments only counts as none). **No `.adb-allowlist` on base → no device capture at all**: write `needs_human: name an allowed device in .adb-allowlist`, never fall back to whatever is attached. Every `adb` call in `proof.txt` carries `-s <serial>`;
- when the test scenario has assertions, every assertion passes.

Capture sources, one per platform. Record the exact command in `$G/proof.txt`:

| Surface | Capture |
|---|---|
| Web | The repo's own, pinned browser runner: `node_modules/.bin/playwright screenshot --viewport-size=390,844 --full-page http://127.0.0.1:<port>/<route> "$EV/proof/<name>.png"` (the same as `npx --no-install playwright …`; never a bare `npx playwright`, which may download an unpinned copy at run time), or a browser already installed on the machine: `chrome --headless=new --window-size=390,844 --screenshot="$EV/proof/<name>.png" http://127.0.0.1:<port>/<route>`. Neither is available → no usable browser (last paragraph of this step). The server is local and serves the build of the commit under gate; never a shared or deployed environment |
| Android | `adb -s <serial> exec-out screencap -p > "$EV/proof/<name>.png"` after installing the build of this commit |
| iOS simulator | `xcrun simctl io booted screenshot "$EV/proof/<name>.png"` after installing the build of this commit |
| Maestro (Android, iOS) | A flow's `takeScreenshot` writing into `$EV/proof/`, run as in step 7; the images are proof images on the same terms |
| Unity | A play-mode test or editor method that calls `ScreenCapture.CaptureScreenshot("<path>")`, run with `Unity -batchmode -runTests -testPlatform PlayMode` (graphics on; `-nographics` renders nothing) |
| Other (desktop, TUI) | The platform's own capture of the running app, same rules |

`gate_receipt.py` checks every PNG in `$EV/proof/` against these rules and the devices of `proof.txt` and of every run directory's command against the two lists, and prints size, dimensions and sha256 of each image on the receipt. A device is named by `adb -s <serial>` (any other adb call that reaches a device, `-d`, `-e` and `-t` included, blocks) or by each id of `maestro --device <id>[,<id>…]` (alias `--udid`, before or after the subcommand; an iOS simulator UDID too). A `maestro` call that drives a device without `--device` → `BLOCKED: device: maestro without --device`; one with `--analyze`, `--api-key`, `--api-url`, or `maestro cloud`/`login` → `BLOCKED: maestro: <it> sends data out`, checked first, whatever else the call holds (`maestro cloud -v` too). `-h`, `--help`, `-v` and `--version` drive no device only with no subcommand (`maestro --version`), and `-h`/`--help` after a subcommand only with no flow path (`maestro test --help`); `maestro test flow.yaml -v` is a device call. Save images in the task's evidence directory (`$EV/proof/`), **not** in the worktree: a stray file in the worktree fails step 9. A task with risk area `UI` captures the state set and takes the measurements of `ui.md` §5, and names its images `ui-<screen>-<state>-<viewport>.png` in that same directory. For each such screen that exists on the base it also captures the same set from a build of the base in a temporary worktree, named with `-before` before `.png`, and saves beside every image its text rendering `.txt` (`ui.md` §5). A `-before` image is valid when it comes from the base build; every other rule of validity applies to it. Each required measure of `ui.md` §3 is a log written like area evidence (step 10), `$EV/ui-measure-<item>[-<screen>].log`; the receipt prints `ui measures: <item>=ok|fail|unverified|unavailable|missing …`. A measure with no log → `BLOCKED: ui: measure missing for <item>`; a log without the snippet's last line `ui-measure: pass` (none, or `ui-measure: fail <n>`) → `BLOCKED`; a log of a run that did not exit 0 in a clean environment, or older than this gate → `UNVERIFIED`; when nothing here can take it, `$EV/ui-measure-unavailable.log` makes it wait for a human (`ui.md` §5). Maestro is used only when it is already installed, never installed at gate time.

**Required states.** Each screen captured as `ui-<screen>-<state>-<viewport>.png` (`<state>`: `with-data`, `loading`, `empty`, `error`) needs its `with-data` image, plus each `loading`, `empty` or `error` state that the added lines of a file whose path names that screen show (a loading flag, spinner or skeleton; an empty view; an error view, `onError` or retry), plus each `"<screen>:<state>"` of the plan's `UI` entry `states` list. A missing one → `BLOCKED: ui: required state image missing: ui-<screen>-<state>-<viewport>.png`, unless the journal holds `needs_human: capture <state> of <screen> — <why>` for a state that cannot be staged here. With `UI` active and no image named that way → `BLOCKED`. These are the floor the script can see; `UI-PROOF` (`ui.md` §6) still judges the full minimum set.

Do not capture a docs or help page, a framework's default error page or a design mock-up. The product's **own** error state is a different thing: it is a required capture whenever `ui.md` names it (each loading, empty and error state the diff adds or changes). When no image is needed, pass `--proof-not-needed "<reason>"` to `gate_receipt.py`; it is refused when the area `UI` is active, and a tier S docs task needs none.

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
- Pass the line each command came from to `gate_receipt.py` as `--source <file>:<line>`, one per line used, read at the base. Every command must begin with that line's command, or with the standard invocation of the script or target the line defines (`npm test` for a `"test":` script, `make test` for a `test:` target); arguments may follow (a scoped test selection, the verbose flag of a `-r2` rerun). A scoped selection is therefore added after the source's command; when that command cannot take one (a whole-suite line such as `… discover -s tests`), run it whole, or use a source line whose command takes a selection. Otherwise `UNVERIFIED: command <role> (<dir>): not the command of a --source line read at the base`. Every repo script a command runs directly is a `--gate-file` for step 4; the receipt checks that each one was given.

| Mode | Runs, in order | Used when |
|---|---|---|
| scoped | lint → tests of the changed area | Default |
| full | lint → full lint → build → the whole suite | Tier L; before merging into base; before a release; and before a report may say `DONE` when the PR has no CI check that runs the test suite (`handover.md`). A check counts as running the suite only when the journal holds `CI: <job> runs <command> (<workflow file on base>:<line>)`; otherwise the journal says `CI: none — <reason>` and a scoped receipt is not enough |

**What "tests of the changed area" means, per stack.** Scoped mode always runs every test in the plan's `red_green_tests`, plus the tests of everything that depends on the changed code. The command that computes that dependant set runs as `$G/dependants` (`cargo tree -i <crate> -e normal`, `go list -f '{{.ImportPath}} {{.Imports}}' ./...`, `git grep -l -w <module> -- <test dirs>`), unless the test command computes it itself (`--findRelatedTests`, `vitest related`, `nx affected`, a `...[origin/<base>]` filter); the receipt prints the scoped test command and that command, and a scoped receipt without either is `UNVERIFIED`, as is a `dependants` command whose `||`, `;`, `&` or `|&` hides its exit code. Every test file the `dependants` output names must be run by the scoped test command: the command names the file, its module (`tests.test_x`, `tests/test_x`) or a directory or package that holds it (`tests`, `./pkg/...`); otherwise `UNVERIFIED: scoped mode: the dependants output names <n> test file(s) the scoped test command does not run (…): run full mode`. When the dependants cannot be computed for the stack, scoped mode **is** full mode.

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

- **Stop at the first command that fails.** Reasons: `command <role> (<dir>) failed (exit N)`, `… timed out after <n> min` (`124`), `… timed out` (a second `125`), `… was killed by a signal`.
- Limits, one rule: `gate_total_minutes` of `.aas/config` caps each **`cmd-*`** command and nothing else (default 30; a human sets it), passed as `wait --total <minutes × 60>`; 20 minutes without output counts as hung (`--idle 1200`). A `cmd-*` run waited with a larger `--total`, or that ran longer than that limit without being killed → `UNVERIFIED: … gate_total_minutes`. The **oracle, mutation and CI-watch** waits are capped at **3600 s** (`--total 3600`, step 8 and "CI-only runs"), whatever `gate_total_minutes` says: a larger `--total`, or such a run that lasted longer without being killed → `UNVERIFIED: <run>: … the 3600 s cap of oracle, mutation and CI-watch waits`; an oracle or mutation run killed at that cap (exit `124`) is shown as `timeout` (`UNVERIFIED: oracle: timeout — …`, `oracle: mutation-auto timeout — …`), never as a red or a survived mutant. An unchanged full suite that times out is class `timeout` in `unblock.md`: one rerun, then `needs_human: raise gate_total_minutes`.
- Take the real exit code. No `|| true`, no result reused from an earlier run.
- **How to run.** Every gate command runs in its own run directory, even a short one: `gate_receipt.py` reads its command line, exit code, duration and environment there (`cmdline`, `exit`, `started`, `env`), and a command run any other way does not count. Start it, then wait until it ends:

  ```sh
  python3 "$SKILL/scripts/run_logged.py" start "$G/cmd-1" --register "$RUNS" --role test --source Makefile:1 --clean-env -- <command…>
  python3 "$SKILL/scripts/run_logged.py" wait  "$G/cmd-1" --max 540 --total 1800 --idle 1200 --touch "$LOCK"     # repeat while it exits 75
  ```

  Number the commands in the order they run (`cmd-1`, `cmd-2`…) and give each its role (`lint`, `full-lint`, `build`, `test`, `format`) and the source line its text came from **when you start it**: `--role` and `--source` of `run_logged.py start`, which it writes into the run directory. `gate_receipt.py --runs "$G"` reads them there, and each command must then come from its own recorded source. The older flags of the receipt (`--role cmd-1=lint`, `--source <file>:<line>`) still work; one that says otherwise than a run directory, or a run directory that records a source no `--source` flag names, is `UNVERIFIED`. A run directory is used once: `start` exits 64 and starts nothing when `<dir>` already holds a run. A run started with a wrong `--source` (or `--role`) is never edited, renamed or deleted: move past it under the rules for earlier runs below, by starting the command again in the next directory (`$G/cmd-<n>-r<k>`) with the right flag, and keep the wrong run where it is. The receipt reads the command's source from its newest run. An earlier run that recorded another source is excused only when it exited `0` and a later `-r<k>` run of the same command, on the same head (this receipt's, by each run's `head` file), records the corrected source: the receipt lists it as `source corrected: <earlier run> (exit 0, --source <old>) → <later run> (--source <new>)`. An earlier run with another source that failed (any non-zero exit, or none) or that ran on another head stays `UNVERIFIED: --runs: the runs of cmd-<n> record different sources`, so a failure is never hidden behind a source change. A run that records another role is not excused this way: it stays `UNVERIFIED` on this head. A run directory that is gone while the register lists it is `UNVERIFIED` too (`--runs-register`, step 10). A command started again — the one verbose rerun after a `125`, a gate that runs again on the same commit, a redo on resume — takes a new directory: `$G/cmd-2-r2`, `$G/cmd-2-r3`, never a fourth, with the same command text. The receipt reads the newest run, but an earlier failure stands unless that run left no result (`127`, no exit code), was the first `125`, or failed only in tests that its `out.log` names and that all match the `timing_sensitive_tests` globs of `.aas/config` (`SKILL.md`): then the receipt prints `retried: cmd-<n> ×<k> — <tests> (timing_sensitive_tests; load <x>)`, which the reviewers see (`<x>`: the 1-minute load average in the failed run's `load` file, which `run_logged.py start` writes, else its `load average:` log line, else `not recorded`). Otherwise `BLOCKED: tests: cmd-<n> failed, then passed on retry — <tests> not in timing_sensitive_tests (unblock.md T1 flaky)`. The oracle's runs never get this rule: an earlier `oracle` run that exited 2 or 3 stands (`BLOCKED`), as does an earlier secret-scanner finding; an earlier `oracle` run with any other non-zero exit (or none), and any earlier `mutation-auto` run, stays visible as `UNVERIFIED`: it counts as UNVERIFIED unless the head changed (each run directory records its `head`).

  **Clean environment.** `--clean-env` gives the command only PATH, HOME, the user and locale variables, CI and the toolchain locations (`run_logged.py --help` lists them): no cloud profile, token, `KUBECONFIG` or `DATABASE_URL` of yours reaches the branch's code. It always sets `MAESTRO_CLI_NO_ANALYTICS=1` and passes `MAESTRO_DRIVER_STARTUP_TIMEOUT`; any `MAESTRO_CLOUD_*` name is refused by `--pass-env` like a credential. A variable the tests need is added with `--pass-env NAME` (repeatable). A name that looks like a credential or a shared target (`KEY`, `TOKEN`, `SECRET`, `PASSWORD`, `AUTH`, `AWS_`, `_URL`, `_DSN`…) is refused with `64` unless `--allow-credential-env` is added too, which you do only after a big `decision:` (voted, `SKILL.md`) whose text holds `pass_env=<NAME> target=local`. Every gate, oracle, setup, install and evidence command runs this way; the receipt prints the names each command was passed, and a run with no clean-environment record is `UNVERIFIED`, a credential-like name without that `decision:` line `BLOCKED`.

  **Private HOME.** `--clean-env` also sets HOME to a private directory, `$TMPDIR/aas-home-<uid>/<key>` (reused between runs, never inside the run directory), that links only the toolchain and cache paths that exist under your real HOME (Gradle, Maven, Cargo, rustup, Go modules, the npm, pip, yarn and pnpm caches, the Android SDK, `Library/Developer`, `Library/Caches`…; `run_logged.py --help` lists them) and a copy of `.gradle/gradle.properties` without its credential lines. Credential files are never in it: `.npmrc`, `.netrc`, `.aws`, `.ssh`, `.docker`, `.config/gh`, `.git-credentials`, `.pypirc`, `.gem/credentials`, `.kube`. So the install, the gate commands and the oracle read the shared caches but not your logins. That is the file boundary: a program that reads the account database (a JVM's `user.home`, `ssh`) or an absolute path still reaches the real files. One more path is linked with `--home-allow <relpath>`; a credential path needs `--allow-credential-env` too, after a big `decision:` holding `home_allow=<relpath>`. Each run directory records its HOME in its text file `home`: line 1 `private allowed=<x|none> credential=<x|none> missing=<x|none>` (paths joined by `,`), then `path: <dir>`; or `real (gate_home: real in <file>)` or `real (inherited environment)`; the receipt prints `home: private[, allowed: …]`. A gate command that ran with the real HOME → `UNVERIFIED`, unless a human set `gate_home: real` in `.aas/config` (then `home: real (gate_home: real)`); a credential path linked without that `decision:` → `BLOCKED`.

  `--touch "$LOCK"` keeps the task lock's mtime fresh while the command runs, which is what a session on another host reads (`SKILL.md`, "Task lock"); on this host `lock.py` checks the processes, not the mtime. `--register "$RUNS"` records the detached command, so a session that resumes after yours died can find it with `run_logged.py pending "$RUNS"` and collect it instead of starting a second copy. Pass `--touch "$LOCK"` on every `run` and every `wait`, and `--register "$RUNS"` on every `start`: `start` returns at once and has nothing to refresh.

  `wait` exits with the command's code when it has finished, `75` while it is still running (call `wait` again; **75 is never a pass**), `124` when it ran past the total limit (timed out), `125` when it printed nothing for the idle limit. A first `125` is run **once** more, in `-r2`, with the runner's own verbose or progress flag added (`--verbose`, `-v`, `--info`, `--console=plain`, `-- --nocapture`…): that flag is the only change allowed to the command text. A second `125` → timed out (hung). `127` means the command could not be executed, or a started command vanished without an exit code (never read as still running); `128+N` means it was killed by signal N; `64` means `run_logged.py` itself was called wrongly and the command did not run: fix the call. A command with shell operators is passed as `-- sh -c '<command>'`. `start`/`wait` is the **one sanctioned exception** to the "no background" hard rule: one command at a time, you keep calling `wait` until it ends, and you never end your turn while it runs.
- **A command that exits 0 after running 0 tests has verified nothing** → `UNVERIFIED: command test (<dir>) ran 0 tests`. `gate_receipt.py` reads the count from the runner's own summary in `out.log` (pytest, unittest, jest, vitest, mocha, cargo, `go test -v`, xcodebuild, `swift test`, flutter and dart, dotnet, Maven, Gradle, rspec, phpunit, ExUnit, ctest, bun, TAP, Maestro, or a JUnit XML report the command prints); a log with no count → `UNVERIFIED: tests: no count in <cmd-n>/out.log`: make the runner print its summary. The count must be above 0, and a test command that exits 0 while its log reports a failed test → `BLOCKED`. That each test of `red_green_tests` ran by name is the oracle's proof (step 8), not this step's; each `existing_unchanged` or guard test of the plan, in every kind, must be named (its full id or its last part) in the log of a green test command or `char-<n>-head` run, else `UNVERIFIED`. When the repo has `.maestro/` and `maestro` is installed, the mobile end-to-end command is `maestro --device <id> test <flow> --format junit --output "$G/cmd-<n>/maestro-junit.xml"`: the receipt counts the report's test cases that were not skipped when the file sits in that run directory (elsewhere → `UNVERIFIED`; a `<failure>` in it → `BLOCKED`), else the total of Maestro's `<k>/<n> Flows Passed` (or `Failed`) summary.
- None of the three sources yields a test command → use **the stack's standard runner** (`cargo test`, `npm test`, `pytest`, `go test ./...`, `./gradlew test`, `xcodebuild test`…), pass `--source standard` and write a `decision:`. That command must **really run** the tests in the plan's `red_green_tests`.
- Still no command that can run the tests → `UNVERIFIED: no test command is configured for mode X`. `UNVERIFIED` is not a pass and cannot be lifted by a choice of yours: write `needs_human: the repo needs a test command`, and the report is `NOT DONE`.
- **Formatter:** run it only on changed files that are not locked and not agent configuration. If it edits anything outside those files, undo that.
- **Dependency audit.** When the diff adds or upgrades a dependency (risk area `DEP`, `production.md`), the gate also runs the stack's audit tool in either mode: `cargo audit` or `cargo deny check advisories`, `npm audit --audit-level=high` (or `pnpm audit`, `yarn npm audit`), `pip-audit`, `govulncheck ./...`, `bundle audit`, `osv-scanner --lockfile <lockfile>`, saved as `$EV/prod-DEP-<n>.log` in the form of step 10. When it exits non-zero, count the high or critical advisories in packages the diff adds or upgrades and pass `--dep-advisories <N>`; above 0 → `BLOCKED: dep: N high/critical advisory(ies)`. **No audit tool is installed for the stack** → do not install one globally. Save the failed attempt (the command and `command not found`) as `$EV/prod-DEP-unavailable.log`; the reason is `prod: evidence unavailable for DEP (no audit tool for <stack>)`, a reason that waits for a human under "How the result is computed": go on with the remaining steps, and write `needs_human: run a dependency audit for <manifest>`. It is not a failure to climb the ladder with, and a note in the report does not replace the audit.
- **Installs run no package scripts.** Every dependency install the gate needs (and the oracle's `setup`, step 8) uses the commands of `SKILL.md` station 2, inside the worktree, through `run_logged.py run --clean-env`. Never a global or user-wide install. A package that cannot be tested without its scripts is installed by a human (`needs_human: run the install with package scripts in <worktree> — <package> cannot be tested without them`, `SKILL.md` station 2), and that task is never auto-merged.
- **Never against a shared environment.** Gate commands run against local resources only: a local database, a local server, an emulator. A command that would reach a shared, staging or production environment is not run (`SKILL.md`, Hard rules); record it as not run.
- **CI-only runs.** A check that only the repo's CI can run (a device farm, recorded goldens on the CI image) may run there, on a workflow that exists on the base unchanged in the diff, has `workflow_dispatch`, has no job with `environment:`, and has no step that deploys, publishes, releases, signs or uploads to a store, and no `secrets.` other than `GITHUB_TOKEN`. Its token is read-only: a top-level `permissions:` of `read-all`, `{}` or keys of `read`/`none`, and no job that asks for `write` (no top-level `permissions:` → `UNVERIFIED`: the repo default is unknown here). A local action or reusable workflow it uses (`uses: ./…`) must be on the base, unchanged in the diff, and pass the same checks. `gate_receipt.py` reads all of that from `git show <base>:<file>`. Push the branch first (`git push origin <head branch>`, never forced), and only when steps 1–5 had no early block.

  ```sh
  gh workflow run <file> --ref task/<slug>
  gh run list --workflow <file> --branch task/<slug> --event workflow_dispatch --json databaseId,headSha -L 5   # the run whose headSha is the pushed head
  python3 "$SKILL/scripts/run_logged.py" start "$EV/ci-run-<id>-watch" --register "$RUNS" -- gh run watch <id> --exit-status
  python3 "$SKILL/scripts/run_logged.py" wait "$EV/ci-run-<id>-watch" --max 540 --total 3600 --idle 1800 --touch "$LOCK"   # repeat while it exits 75
  gh run view <id> --json databaseId,headSha,conclusion,workflowName,path,url,event > "$EV/ci-run-<id>.json"
  gh run download <id> -D "$EV/ci-run-<id>/"
  ```

  Pass `--ci-run "$EV/ci-run-<id>.json"` to `gate_receipt.py`: the receipt prints `ci run: <workflow> #<id> success on <sha>[, <n> files committed from its artifact]`, and the report labels that evidence `[ran-ci #<id>]`. The run's `headSha` must be HEAD. Files the run produced (recorded goldens) are committed in **one** new commit that holds only files of the downloaded artifact, each test or golden data (`locked_files.py`'s test definition; never production code); then `headSha` may be that commit's parent, and every file of the commit must be byte for byte a file of `$EV/ci-run-<id>/`. A workflow outside those rules → `BLOCKED`; a conclusion other than `success` → `BLOCKED`; another head, event or a file not from the artifact → `UNVERIFIED`.

**Fast path for docs:** only for **tier S** on the real diff — **every** file in the change set is a safe doc that nothing embeds (`plan.md` §3; `gate_receipt.py` treats a doc as embedded when its file name appears in a file that is not a doc, the tree has a `book.toml`, or an `include_str!`, `go:embed` or doctest line names a pattern that matches it): skip lint, tests and the oracle; with no command run directory the receipt says `docs_fast_path: skipped lint and tests for N doc file(s)`. Steps 1 to 6 still run. A docs task that is not tier S (a P0 docs task is tier L) takes the full gate; a receipt that is not tier S with no test command is `UNVERIFIED`.

## 8. Red → green oracle

The question: take the fix away, and does each new test turn red, for the reason the plan gave? Run this when the result (or provisional result) so far is `CLEAR`.

The oracle depends on the **kind of change** on the `spec:` line:

| `kind` | Oracle |
|---|---|
| `behaviour` | Runs in full as described below. This is the default |
| `refactor`, `config` | No test can turn red on the base, because behaviour does not change. Instead, the plan lists the `existing_unchanged` tests that cover the code touched; the gate runs them **green on HEAD**, and the receipt finds each one's name (step 7); the receipt says `oracle: skipped (no behaviour change claimed)`. With neither an `existing_unchanged` test nor a pinned characterization test → `UNVERIFIED`. Those tests must also kill a mechanical mutant in every changed production file ("Guards are shown to run", end of this step). When no existing test covers that code, follow "Characterization tests" below. Both reviewers also answer the blocking question `BEHAVIOUR-CHANGE` (`review.md` §5) |
| `docs` | Skipped, under the fast path for docs of step 7 |

For kind `refactor` or `config` the oracle (`$G/oracle`, "Run" below) is **not started**: only `check_plan.py oracle-spec` and `oracle.py mutate --auto --tests "$G/guard-tests.json"` ("Guards are shown to run") run, and the receipt stays `oracle: skipped (no behaviour change claimed)`.

Declaring `refactor` or `config` for a change that does alter behaviour is a false declaration made to dodge the oracle. Challengers check this at `PLAN-SPEC`, reviewers at `BEHAVIOUR-CHANGE`.

**Splitting the change set.** Tests: test files (step 3), and data files under `testdata`, `fixtures`, `golden`, `goldens`, `snapshots`, `__snapshots__`. Not counted as production: lockfiles, `LICENSE`, `CHANGELOG`, `.gitignore`, docs (`.md`, `.markdown`, `.rst`, `.adoc`; a `.txt` file is production). Lockfiles are put back to base on the reverted tree, but a lockfile-only change is not a production change. Everything else is production. A changed production file whose path the test definition would take for a test (`PodSpec.java`, `src/snapshots/manager.py`, `internal/spec/parser.go`) is listed in the plan's `production_paths`; the oracle then treats it as production and puts it back to base.

- No production change and no test in the spec → `oracle: skipped (no production changes)`.
- The spec lists tests, yet no production file and no lockfile was put back → `BLOCKED: oracle: tests listed but no production file was put back to base`. A production file is being read as a test: list it in `production_paths` (a plan change, checked by the challengers). A lockfile-only change with a test listed runs normally, because lockfiles are put back.
- A production change with **no test change** → `BLOCKED: oracle: no test changes detected for production diff`. A changed `#[cfg(test)] mod … { … }` block in a modified Rust file counts as a test change. A newly added `.rs` file is removed on the reverted tree, so its inline tests do not count: put at least one test where it survives the revert. The only exception is the visual-only change below.

**The oracle spec comes from the approved plan, never typed:**

```sh
python3 "$SKILL/scripts/check_plan.py" oracle-spec "$ROOT/.aas/tasks/<slug>.plan.md" --journal "$ROOT/.aas/tasks/<slug>.md" \
  --timeout 600 --setup "<setup command>" > "$G/ORACLE.json.tmp" && mv "$G/ORACLE.json.tmp" "$G/ORACLE.json"
```

It prints one entry per red→green test of `red_green_tests` (`name`, `ac_ref`, `test_path`, `cmd`, `red_signal` copied unchanged), `unchanged_guards` with each guard's `pinned_at` from its newest `guard_pinned: <path> <commit>` journal line ("Characterization tests"), and `production_paths`. Exit 2 prints nothing, so no `ORACLE.json` is written (the plan changed after approval, the approval was voided, no converged round (for tier XS or S, no `PASS` self-check) holds this contract, a second or wrong `red_signal_amended:`, a red→green test without its `red_seen:` evidence, a guard test without `guard_pinned:`); fix what its message names. `gate_receipt.py` runs it again: a refusal is `BLOCKED: oracle spec refused — <its message>`, and an `ORACLE.json` whose `tests`, `unchanged_guards` or `production_paths` differ is `BLOCKED: oracle: ORACLE.json `<key>` differs from check_plan.py oracle-spec`. It looks like this:

```json
{"timeout": 600,
 "setup": "uv sync --frozen --no-build",
 "tests": [{"name": "test_rejects_expired", "ac_ref": "AC-1",
            "test_path": "tests/test_auth.py",
            "cmd": ".venv/bin/pytest tests/test_auth.py::test_rejects_expired -v",
            "red_signal": "assert 401 == 200"}],
 "unchanged_guards": [{"path": "tests/test_legacy_login.py", "reason": "guard test for AC-3",
                       "pinned_at": "<sha of the commit that added it>"}],
 "production_paths": []}
```

- `cmd` runs **exactly one** changed test, by name, with the narrowest command the runner allows.
- `name` is the test's own name as the runner prints it (`test_rejects_expired`, `tests::adds`). The script looks for it, case-sensitively, in the red run and in the green run, so `cmd` must be verbose enough to print it on a pass too (pytest `-v`, unittest `-v`, go `-v`, jest `--verbose`, PHPUnit `--debug`, whose default printer names no passing test).
- `ac_ref` is the AC the test proves, copied from the plan; `oracle.py mutate` runs the tests of one AC by it.
- `test_path` is the file that holds the test, as in the plan. It must be a file this diff adds or modifies; otherwise the script exits 1.
- `setup` (`--setup`) is optional. The oracle's two worktrees hold tracked files only: no `node_modules`, no virtual environment, no build cache. The files of the `worktree_copy_files` key of `.aas/config` (`SKILL.md`) are copied into both worktrees before `setup`; a refused copy is `BLOCKED: oracle: worktree_copy_files refused — <reason>`. When the tests need installed dependencies, give one `setup` command; it runs once in each worktree, right before that worktree's phase of tests (reverted first, HEAD only after the reverted phase holds), under the same timeout. It installs **only inside that worktree** (a `.venv`, `node_modules`, `target`), from the lockfile, with the switch that runs no package scripts (step 7, "Installs run no package scripts"), and `cmd` uses what it installed (`.venv/bin/pytest`). A global or user-wide install is forbidden: `pip install -e .` into the active interpreter would leave both trees importing the same code and turn a real red into a false "vacuous test". A background process started by `setup` does not survive it.
- `timeout` (`--timeout`) is the limit in seconds for each single run of `setup` or of a `cmd`.
- `red_signal` is the literal fragment of the failing output that the plan's `red_condition` predicts: the assertion message, the expected-versus-actual pair, the error type. **The plan fixes it, before any fix exists**, and it is copied here unchanged (`plan.md` §2). The one way it may differ from the plan: at station 3 the test failed for the planned reason but its output did not contain the planned text, and you wrote `red_signal_amended: <test> | <old> → <new> | <observed line>` in the journal **before any production change was committed** (and before this wave's first `gate:` line, its `<observed line>` a line of the red log; its `<new>` must still contain the plan's red_condition (`plan.md` §2)); then `oracle-spec` uses the amended value, both reviewers see that line in the `RECEIPT` block and judge it under `SPEC-DRIFT`, and a second amendment for the same test sends the task back to the plan. A signal first chosen at the gate, from whatever the oracle printed, proves nothing.
- **Test first.** Each red→green test needs, in this wave (after the newest `plan_approved:`), a `red_seen: <test> <sha> exit <n>` line with a non-zero exit at a commit between the base and HEAD, and a non-empty `$EV/red-<test>.log` (characters outside `A-Za-z0-9._-` written `_`), both from station 3 (`SKILL.md`). `gate_receipt.py` checks them; a gap → `BLOCKED: oracle: …` naming it.
  - **The log is bound to its run.** `red-<test>.log` is byte for byte the `out.log` of a run directory `$EV/red-<test>/` (`run_logged.py start`, then `wait`, then copy its `out.log`), or a `run_logged.py run … > "$EV/red-<test>.log" 2>&1` log that holds that run's own `run_logged: head=`, `run_logged: cmd=` and exit lines. Its command is the plan entry's `cmd`, its head the `red_seen:` commit, its exit the `red_seen:` exit; otherwise `BLOCKED`.
  - **Trial merge.** With `--trial-merge-of <PR head>`, the `red_seen:` commit must be an ancestor of the PR head and not an ancestor of `merge-base(<base>, <PR head>)` (it may be that merge-base itself).
  - **A rebase before the push** moves the commit: write `rebased: <old sha> -> <new sha>` in the journal (after the `red_seen:` line); the receipt follows these lines and requires the new commit in `<base>..HEAD`, while the run must still record the old one.
  - **An adopted PR** (`handover.md`, "Landing open PRs") writes `red_seen: adopted <head sha>` instead; it stands for every red→green test with no line of its own and needs no red log. It counts only when the oracle proves red on the base for every one of them (`red_green=proven`) and `<sha>` is the head being gated (with `--trial-merge-of`, the PR head). After every new commit on the adopted branch, write a new `red_seen: adopted <new head>` line; the newest counts. The receipt then says `test-first: not shown (adopted PR)`.
- **Every changed test file is accounted for.** Each test file the diff adds or modifies, and each modified Rust file whose inline test module changed, must be the `test_path` of an entry or be listed in `unchanged_guards` with a reason (a guard test, a shared helper, test data). The script checks this: `BLOCKED: oracle: test file not covered <path>`. A guard test carries `pinned_at`, the commit that added it, taken from its `guard_pinned:` journal line (it is not a plan field: the commit does not exist when the plan is frozen); the script compares that blob with HEAD's: `BLOCKED: oracle: guard test changed after it was pinned <path>`. Inside those files the script lists every test the diff adds or changes (`oracle: changed test <path>: <name>`) and blocks one that no entry with that `test_path` names and whose file is not in `unchanged_guards`: `BLOCKED: oracle: changed test <name> is not in the plan (<path>)`. It reads test definitions in Python, Go, Rust, Java, Kotlin, Groovy, Scala, Swift, C#, C++ (gtest), JavaScript/TypeScript, Dart, Ruby, Elixir and PHP; for another file type, a file not in `unchanged_guards` passes only when every hunk of its diff (the changed lines and git's hunk heading) names a test of an entry with that `test_path`; otherwise `UNVERIFIED: oracle: inconclusive (test names are not read in <path> at line <n>: a hunk there names no test of the spec)`.
- `ORACLE.json` and `$G/oracle.txt` go to the reviewers inside the `RECEIPT` block (`reviewers.md`) and into the evidence bundle (`handover.md`).

**Run:**

```sh
python3 "$SKILL/scripts/run_logged.py" start "$G/oracle" --register "$RUNS" --clean-env -- \
  python3 "$SKILL/scripts/oracle.py" "$BASE" --spec "$G/ORACLE.json" --compile-red <block|warn>
python3 "$SKILL/scripts/run_logged.py" wait "$G/oracle" --max 540 --total 3600 --idle 900 --touch "$LOCK"     # repeat while it exits 75
```

`gate_receipt.py` counts only this call of this skill's `oracle.py`, with this base, spec and `--compile-red` (`--head HEAD`, `--pass-env` and `--allow-credential-env` may be added); any other run → `UNVERIFIED`, and the oracle is not counted. The same holds for the mutation call below, which counts only after `red_green=proven`.

The oracle runs `setup` and every `cmd` in that clean environment itself (its first line: `oracle: env=clean passed=<names|none>`). A variable the tests need is passed with `--pass-env NAME` to **both** `run_logged.py` and `oracle.py`; a credential-like one also needs `--allow-credential-env` on both, after the `decision:` line of step 7.

One test can take three runs of up to `timeout` seconds each, so the oracle is started and collected with `run_logged.py` like any long gate command (step 7). The script prints each line as it happens: one before and one after every `setup` and test run, and one every 60 seconds while a command is still running. A healthy oracle therefore never meets the idle limit, however slow its tests; `125` here means the oracle itself hung. The exit code `wait` returns is the oracle's; its output is in `$G/oracle/` (`$G/oracle-r2/` when the oracle is started a second time on this commit). `gate_receipt.py` reads the newest run and writes its lines, without the `…` progress lines, to `$G/oracle.txt`.

`--compile-red` takes the value of the repo's `oracle_compile_red` key (`SKILL.md`); the default is `block`, and `warn` only when a human set the key to `warn`. A run without the flag runs as `block`, `oracle.py`'s own default; pass it anyway. The script makes two temporary worktrees of HEAD once and reuses them for every test: in one, every changed **production** file is put back to its base state (content, mode and symlink; modified or deleted → as on base; added → removed; lockfiles go back too; test files stay as on HEAD); the other is untouched. It runs in two phases, never interleaved: `setup` (if given) on the reverted tree, then for every test `cmd` on the reverted tree twice; only when that whole phase holds, `setup` on the HEAD tree, then every test's `cmd` on the HEAD tree. A setup that installs into something both trees share (an emulator app, a local database or port) therefore never replaces the build under test, and a BLOCKED or UNVERIFIED in the reverted phase ends the run before `setup` on HEAD. For a modified Rust file it takes the base content and replaces its `#[cfg(test)] mod … { … }` blocks with HEAD's: only whole, brace-balanced test modules come from HEAD, while a `#[cfg(test)]` on anything else (an import, a helper function, `mod tests;`) stays as on base, so no production code of HEAD leaks into the reverted tree. A HEAD test that needs a new `#[cfg(test)]` helper outside its module then fails to compile on the reverted tree (compile red): keep test helpers inside the test module. The temporary worktrees are removed on every exit, including SIGTERM and SIGINT; what a SIGKILL leaves behind is swept by the next run. Do not redo any of this by hand.

**What it reports, test by test:**

| Seen | Class | Gate result |
|---|---|---|
| `setup` fails or times out | Inconclusive | `UNVERIFIED: oracle: inconclusive (setup failed on <reverted\|HEAD> tree: <exit N\|timeout>)` |
| Timed out on the reverted tree | Inconclusive | `UNVERIFIED: oracle: inconclusive (timeout on reverted tree)` |
| Killed by a signal on the reverted tree | Inconclusive | `UNVERIFIED: oracle: inconclusive (killed by a signal on reverted tree)`. A killed run is never a red |
| The runner output does not contain `name`, on either tree | Inconclusive | `UNVERIFIED: oracle: inconclusive (<name> not found in the runner output)` |
| A red run on the reverted tree whose output names the test but holds no line marking it failed (run 1 or run 2) | Inconclusive | `UNVERIFIED: oracle: inconclusive (<name> not shown failing in the runner output of run <n>)` |
| The command failed on the reverted tree, but its output names the test as **passed** (another test failed the command) | **Vacuous** | `BLOCKED: oracle: vacuous test — <name> passed after reverting production changes (another test failed the command)` |
| The command ran 0 tests, on either tree, with no compile or import error | Inconclusive | `UNVERIFIED: oracle: inconclusive (0 tests ran for <name>)`. An exit 0 with nothing run is never "proven" |
| Tests listed, but no production file and no lockfile was put back | Misread paths | `BLOCKED: oracle: tests listed but no production file was put back to base` |
| A changed test file is neither a `test_path` nor in `unchanged_guards` | Not covered | `BLOCKED: oracle: test file not covered <path>` |
| A `test_path` file changes outside every test (a helper, fixture, `setUp`, module level) and is not in `unchanged_guards` | Inconclusive | `UNVERIFIED: oracle: inconclusive (a change outside every test — …)` |
| A test the diff adds or changes is named by no entry for its file, and its file is not in `unchanged_guards` | Not in the plan | `BLOCKED: oracle: changed test <name> is not in the plan (<path>)` |
| The `worktree_copy_files` copy into a temporary worktree is refused | Copy refused | `BLOCKED: oracle: worktree_copy_files refused — <reason>` |
| A guard's content on HEAD differs from its content at `pinned_at` | Guard changed | `BLOCKED: oracle: guard test changed after it was pinned <path>` |
| Exit 0 on the reverted tree | **Vacuous** | `BLOCKED: oracle: vacuous test — <name> still passes after reverting production changes` |
| A non-zero exit with a compile error (`error[E`, `error TS`, `cannot find symbol`, an import or syntax error…), even when the runner then reports 0 tests collected; an exit 0 is never compile red | CompileRed | By the repo's `oracle_compile_red` key. `block` (default): `BLOCKED: oracle: compile_red — the changed tests do not build against the base`. `warn` (set by a human): not blocking, record `warning: oracle: compile_red; behavioral_red_unproven` |
| Red, but the output does not contain `red_signal` | **Wrong reason** | `BLOCKED: oracle: red_reason_mismatch — <name> fails for a reason the plan did not state` |
| Red with `red_signal`, then **green on the second run** of the same tree, or red there for another reason | **Flaky** | `BLOCKED: oracle: changed test is flaky — <name> failed on base once, then passed on rerun` (or `… failed on base for a different reason on rerun`) |
| Red with `red_signal` twice, then not green on HEAD | Inconclusive | `UNVERIFIED: oracle: inconclusive (<name> is not green on HEAD: …)` |
| Red with `red_signal` on the reverted tree, green on HEAD, for **every** test | **Proven** | `oracle: red_green=proven` |

Script exit codes: `0` proven, skipped or the compile-red warning; `2` `BLOCKED`; `3` `UNVERIFIED`; `1` the oracle did not run (usage error, an invalid `ORACLE.json`, a credential-like `--pass-env` without `--allow-credential-env`, a git error, or interrupted by a signal) → `UNVERIFIED: oracle did not run`. The script refuses (exit 1) a spec entry without `name`, `test_path`, `cmd` and `red_signal`; a `red_signal` that is a generic word (`FAILED`, `Error`, `panic`); a `test_path` or a `production_paths` entry that this diff does not add or modify; an `unchanged_guards` entry without `path` and `reason`, or whose file is not on HEAD.

- **Attribution is per test.** The two trees differ only in the production change, each test runs alone, and it must fail by name for the stated reason. One proven test does not cover a vacuous one next to it: any single vacuous test blocks the gate.
- **A flaky test of your own is a red gate, not a flake to rerun.** It goes through `unblock.md` as `gate_failed` with the instruction "make the test deterministic" (fixed seed, no real clock, no network, no order dependence). It is never classified `flaky_test`.
- `behavioral_red_unproven` obliges **both** reviewers at station 5 to answer the extra question `ORACLE-RED`; a `yes` there cannot be adjudicated away. How to avoid it: add at least one test that **compiles on the base** (it calls only code that existed before the change) and is red there. For a new, additive module, wire it into an entry point that already exists on base (CLI, public function, route) and test through that entry point; then the red is a behavioural red.

**Guard tests in a `behaviour` task.** A new test whose `red_condition` is `no behaviour change` (the regression AC: "existing behaviour is not broken") is green before and after by design. It is not in the `tests` list of `ORACLE.json`; its file is listed in `unchanged_guards` with `pinned_at`, and it follows "Characterization tests". It never counts as the red test a behaviour AC needs: a `behaviour` task whose spec has no entry at all → `BLOCKED: oracle: no test changes detected for production diff`.

**Characterization tests** (for `refactor`, `config`, and guard tests). When no existing test covers the code touched, write a test that pins down the current behaviour **before** you change anything, and commit it on its own. It must be green on the base and green on HEAD, and it must really run:

```sh
C=$(mktemp -d "${TMPDIR:-/tmp}/aas-char.XXXXXX")/wt       # write this path on a tmp: journal line
git worktree add --detach "$C" <sha of the characterization commit>    # base + the test only
python3 "$SKILL/scripts/worktree_files.py" copy "$ROOT" "$C"            # the gitignored local files (exit 2: stop, fix the config)
(cd "$C" && python3 "$SKILL/scripts/run_logged.py" run --timeout 1800 --clean-env --touch "$LOCK" -- <the frozen install of SKILL.md station 2>)
(cd "$C" && python3 "$SKILL/scripts/run_logged.py" start "$G/char-1" --register "$RUNS" --clean-env -- <command for that test>)
python3 "$SKILL/scripts/run_logged.py" wait "$G/char-1" --max 540 --total 1800 --idle 1200 --touch "$LOCK"    # then remove the worktree
git worktree remove --force "$C"
```

Then the same command on HEAD as `$G/char-1-head`. That command starts with the test runner of a `--source` line (step 7) or of a plan entry — its program, leading options and subcommand (`python3 -B -m unittest`, `npm test`) — followed by the selection of that test, with no shell operator; any other → `UNVERIFIED`. Each run must exit 0, its runner must report more than 0 tests, and both logs must name each pinned guard (its plan `name`, else its path, module or file stem): the receipt checks all three, and a pinned guard without such a green pair is `UNVERIFIED`. Red on the base → the test does not describe current behaviour: fix the test, not the code.

**The proof belongs to one exact content of the test.** Step 4 does not protect it: a test file the branch itself added is not a locked file. So pin it: when you commit the test, write the journal line `guard_pinned: <test path> <sha of the characterization commit>`. At every gate `gate_receipt.py` compares that commit's blob of the file with HEAD's and writes both in `$G/oracle.txt`; different → `BLOCKED: oracle: characterization test changed after it was proven <path>`. The test changed after its proof, so the proof is void: run the base proof again for the new content (the worktree above, with the new test file copied in), commit nothing else with it, and write a new `guard_pinned:` line for the commit that holds that content (the newest line for a path is the one that counts). In a `behaviour` task the same check is done by the script, through `pinned_at` in `unchanged_guards`.

**Visual-only change.** When every changed production file is presentation only (style sheet, layout or markup resource, asset, string resource) and no logic that a unit test could assert changes, the plan declares the `red_green_tests` entries as `visual`, and the oracle is a capture pair instead of a test run:

1. **Before:** build the base in a temporary worktree, run it locally, capture each screen and state the AC names with the step 6 command; take the measurements of `ui.md` §5.
2. **After:** the same screens, states, viewport and device, from the build of HEAD.
3. Each AC's measurement must differ between the two in the way the AC states, and the two images' hashes must differ. Pass each pair as `--visual-pair <before>=<after>` (paths under `$EV`) and write one line per AC in `$G/visual.txt`: `AC-<n>: <measurement> before <value> after <value>`. A plan that also has a red→green test that is not `visual` → `BLOCKED`: the oracle must run it. A visual entry's `test_path` is `proof:<name>` or a capture script (`plan.md` §2); `proof:<name>` binds the entry to the pair `proof/<name>-before.png=proof/<name>.png` (`$EV/proof/`), and that pair missing from the flags → `UNVERIFIED: oracle: visual entry <test> needs --visual-pair proof/<name>-before.png=proof/<name>.png`. A plan whose entries are all `visual` with no `--visual-pair` → `UNVERIFIED: oracle: visual-only plan needs --visual-pair`; a `--visual-pair` when the plan has no `visual` entry → `BLOCKED: oracle: --visual-pair given, but the plan has no visual entry`. The receipt checks the images, their hashes and that every AC has a line, and copies all of it into `$G/oracle.txt`; the reviewers judge whether the change is the one the AC states.

A capture that cannot be produced → `UNVERIFIED: oracle: visual before-capture missing (<path>)` (or `after-capture`). Two identical images → `BLOCKED: oracle: visual change not observable (<before> and <after> are identical)`. An AC with no line → `UNVERIFIED: oracle: visual measurement missing for AC-<n>`; a line whose two values are the same → `BLOCKED: oracle: visual change not observable for AC-<n>`. Both reviewers answer `UI-VISUAL` on the pair (`ui.md` §6). A diff that mixes presentation with logic is not visual-only: the logic needs a red test.

**Mutation check.** Tier M of kind `behaviour` and tier L (P0 included): **every** AC with a red→green test in `ORACLE.json` (guard-only and visual-only ACs have none). After `red_green=proven`, first run the mechanical mutants, with the same `--pass-env` names as the oracle:

```sh
python3 "$SKILL/scripts/run_logged.py" start "$G/mutation-auto" --register "$RUNS" --clean-env -- \
  python3 "$SKILL/scripts/oracle.py" mutate --auto --base "$BASE" --spec "$G/ORACLE.json" --out "$EV/mutation-auto.json"
python3 "$SKILL/scripts/run_logged.py" wait "$G/mutation-auto" --max 540 --total 3600 --idle 900 --touch "$LOCK"     # repeat while it exits 75
```

It makes up to 12 mutants (more when more than 12 production files have a mutable line: one each, so the cap is max(12, those files)) from the task's added production lines (`==`↔`!=`, `<`↔`<=`, `>`↔`>=`, `&&`↔`||`, `true`↔`false`, a leading `!` or `not ` removed, an integer in a comparison ±1, the binary operators `* -> /`, `+ -> -` and `- -> +`, and `return <expr> -> None/nil/null` when the whole expression is on one line (Python, Ruby, Elixir, Lua, JS/TS, PHP, Java, Kotlin, C#, Dart, Groovy and Scala; never Go, Rust, C, C++ or Swift); a deletion-only hunk gets its deleted lines put back), spread over the files, and runs every AC's tests against each. It runs in one temporary worktree of HEAD, `setup` once: every red→green AC's tests on the unmutated HEAD, then on each mutant, so it costs setup + (1 + mutants) × all AC tests. After each mutant the file is put back and `git status --porcelain` must match the unmutated state (else inconclusive, exit 3). So `setup` must not install a copy of the code (a non-editable install, a prebuilt bundle) and each `cmd` must build what it tests; otherwise every mutant survives. The receipt counts the kills from the run's own `out.log` (one `mutant <i>/<n> <file>:<line> <op>: killed by AC-x | survived | inconclusive` line per mutant), and reads `$EV/mutation-auto.json` (written after this gate's `static.txt`, for this base and head, whose sha256 is the log's last line `mutation: auto json sha256 <hex>` and whose mutants agree with those lines) and prints `mutation: auto <k>/<n> killed; AC-1 <k1>, AC-2 <k2>[; patch AC-<n> killed]`. An AC that killed no auto mutant needs the author's patch: one mutation of the production line that implements it, as a unified diff against HEAD in `$EV/mutation-AC-<n>.diff` (`git diff` output: invert the condition, drop the guard, return early — replace lines this task added or changed, nothing else. A fix that only deletes lines: the patch may put back exactly the deleted lines where they were (no other hunk that removes no line is accepted)); the reviewers see each patch:

```sh
python3 "$SKILL/scripts/run_logged.py" start "$G/mutation-AC-<n>" --register "$RUNS" --clean-env -- \
  python3 "$SKILL/scripts/oracle.py" mutate --base "$BASE" --spec "$G/ORACLE.json" --ac AC-<n> --patch "$EV/mutation-AC-<n>.diff"
python3 "$SKILL/scripts/run_logged.py" wait "$G/mutation-AC-<n>" --max 540 --total 3600 --idle 900 --touch "$LOCK"     # repeat while it exits 75
```

The script applies the patch in a temporary worktree of HEAD and refuses (exit 2) one that touches a test file, a doc or lockfile (a file of the plan's `production_paths` is production whatever its extension), a file or line this task did not add or change, or that does not build: write another mutation. A test command that runs Gradle without `--rerun-tasks` or `--no-build-cache`, or Bazel without `--nocache_test_results`, may replay the unmutated result from the build cache, so instead of `survived` it is inconclusive (exit 3) and names the flag: add it to that test's `cmd` in the plan. Then it runs that AC's tests in the oracle's clean environment. Only exit 0 with `mutation: AC-<n> killed by <test>`, from this skill's `oracle.py mutate` with that `--ac` and patch, counts. Exit 1, survived → `BLOCKED: oracle: mutation survived — the test for AC-<n> still passes`, and a rerun on this commit does not wipe it: strengthen the assertion, never weaken the mutation. Any other run → `UNVERIFIED`. An AC that killed no auto mutant and has no killing patch run → `UNVERIFIED: oracle: mutation check missing for AC-<n>…`; a `mutation-auto` run that is not that exact call, did not exit 0, or whose JSON is stale or for another head is not counted (`UNVERIFIED`).

**Guards are shown to run.** Kind `refactor` or `config`, and every adopted PR (task `pr-<n>`), at any tier: a green guard suite proves nothing if it never executes the changed lines. So `oracle.py mutate --auto` runs here too, and **every changed production file that has a mechanical mutant** (`oracle.py`'s own candidates: the operators above, a re-insert of deleted lines) needs at least one of its mutants killed. A `refactor` or `config` task has no red→green test: write `ORACLE.json` with `oracle-spec` as above (its `tests` list is empty) and give the guard tests as `$G/guard-tests.json`, a JSON list of `{"name": …, "cmd": …}`, each an `existing_unchanged` or guard entry of the plan with the plan's `cmd`, or a pinned characterization guard with the command of its `char-<n>-head` run:

```sh
python3 "$SKILL/scripts/run_logged.py" start "$G/mutation-auto" --register "$RUNS" --clean-env -- \
  python3 "$SKILL/scripts/oracle.py" mutate --auto --base "$BASE" --spec "$G/ORACLE.json" --tests "$G/guard-tests.json" --out "$EV/mutation-auto.json"
python3 "$SKILL/scripts/run_logged.py" wait "$G/mutation-auto" --max 540 --total 3600 --idle 900 --touch "$LOCK"     # repeat while it exits 75
```

An adopted PR of kind `behaviour` uses the ordinary call of the mutation check, after `red_green=proven`; one run serves both checks. The run prints one line per changed production file, `mutation file: <path> killed=<k> survived=<s> inconclusive=<i>` (`per_file` in its JSON); the receipt checks those lines against the `mutant <i>/<n>` lines and the JSON and prints `mutation files: <path> <k>/<n> killed · …`. `UNVERIFIED`: a file with a mutant and no kill (every mutant survived or was inconclusive, or none ran), a file with no `mutation file:` line, no `mutation-auto` run, or a `--tests` file that is not `$G/guard-tests.json`, names a test that is neither the plan's nor a pinned guard, gives another `cmd` than the plan's, or differs from the names on the run's `oracle: guard tests (--tests): …` line. A diff whose production lines give no mutant → `mutation files: none needed`. A real survivor means the guards do not cover that line: add a guard (a characterization test, above), never weaken the mutation.

## 9. Tree before and after

`gate_receipt.py` checks that HEAD is still the commit `$G` was named after and that `git status --porcelain` prints nothing. Otherwise → `UNVERIFIED: tree changed during gate`.

## 10. Receipt

**Area evidence comes first.** The table in `production.md` §2 says which active risk areas require a run, and when (the `PERF` measurement, the `DATA` migration up/down/up, the `INFRA` planner, the `DEP` audit…; `UI` has none here, its evidence is step 6). Each run writes one numbered log, its output and the runner's own lines together:

```sh
python3 "$SKILL/scripts/run_logged.py" run --timeout 1800 --idle 1200 --clean-env --touch "$LOCK" -- <command> > "$EV/prod-<AREA>-<n>.log" 2>&1
```

The log then holds the `run_logged: env=…` line and ends with `run_logged: … exit=<code>`, which the receipt reads; a log without that line is `UNVERIFIED`, a non-zero exit (other than the `DEP` audit, step 7) `BLOCKED: prod: evidence run failed for <AREA>`. A test already in `red_green_tests` counts when it is run once more this way. Every active area but `UI` requires a run; no flag skips one. A log counts only when written after this gate's `static.txt`, and a credential-like passed name needs the `decision:` line of step 7. A `PERF` log must carry the numbers `production.md` §2, PERF, names, else `UNVERIFIED`; one that says `indicative` puts `PERF: indicative` on the receipt, which keeps the task off auto-merge.

| Found for the area | Result |
|---|---|
| At least one numbered `prod-<AREA>-<n>.log` with its exit line | Listed on the receipt with its sha256 and exit code |
| Nothing, and the run is possible on this machine | `BLOCKED`, reason `prod: evidence missing for <AREA>`. Do the run; this is an ordinary red gate |
| `prod-<AREA>-unavailable.log` only: the run is impossible here (the tool or the environment is missing) and that file holds the failed attempt, command and output | Reason `prod: evidence unavailable for <AREA>`, a reason that waits for a human ("How the result is computed"): provisional result, stations 5 and 6 run, `needs_human: run <what> for <AREA>`, report `NOT DONE`, never auto-merged |

This holds for every area, `PERF` and `OBS` included. The receipt never says `CLEAR` while an active area that requires a run has no file, and a sentence in the report never stands in for one. "Too slow" or "not worth it" is not "impossible". Reviewers receive these files in the `AREA_EVIDENCE` block (`reviewers.md`).

**Changed-line coverage.** When the base already configures a coverage tool (`coverage`/`pytest-cov`, jest or vitest `--coverage`, `c8`, `cargo llvm-cov`, JaCoCo, `go test -cover`…), run the scoped tests once with it and record the share of added production lines the tests executed (the tool's own changed-lines report, or `diff-cover` when it is installed). Pass it as `--coverage "<n>% of changed lines (<tool>)"`; without it the receipt says `coverage: not measured`. The number is information for the reviewers: it is never estimated, and by itself it never blocks. **A limit, said plainly:** `gate_receipt.py` does not run the coverage tool or check the number, and no tier requires a coverage floor; the receipt prints it `(declared)`. What stands in for it is the red→green oracle per AC, the mutants every AC must kill (step 8) and the dependants check of scoped mode (step 7).

Then write the receipt. `gate_receipt.py` computes everything above from `$G`, `$EV` and git (the diff fingerprint the review will be bound to included); what only you know goes in as flags and is printed `(declared)`:

```sh
python3 "$SKILL/scripts/gate_receipt.py" "$G" --repo "$WT" --base "$BASE" --journal "$ROOT/.aas/tasks/<slug>.md" \
  --plan "$ROOT/.aas/tasks/<slug>.plan.md" --mode <scoped|full> --runs "$G" [--gate-file <path>]… \
  --runs-register "$RUNS" [--proof-not-needed "<reason>"]
```

`--runs "$G"` takes each command's role and source from its run directory (step 7). `--runs-register "$RUNS"` reads the register that every `start --register "$RUNS"` wrote: each `$G/<name>` it lists must still exist, else `UNVERIFIED: runs register: $G/<name> was started … but its run directory is gone` (a deleted failed `cmd-1` leaves that trace). Add only what applies: `--proof-not-needed "<reason>"`, `--scope-add <path>`, `--dep-advisories <N>`, `--visual-pair <before>=<after>`, `--coverage "<text>"`, `--trial-merge-of <PR head sha>`, `--ci-run "$EV/ci-run-<id>.json"`, `--sec001-confirmed <path>:<line>=N<k>`, `--sec002-confirmed <path>:<line>=N<k>`. The long form without `--runs` (`--source "<file>:<line>"… --role cmd-1=lint --role cmd-2=test`) still works.

Exit 0: `GATE CLEAR`. Exit 1: `BLOCKED` or `UNVERIFIED`, the reasons are on the receipt. Exit 2: bad input (a `spec:` line without `kind=`, `priority=` or `scope=`, a run directory with no role, in a `--role` flag or its `role` file…): nothing is written and an earlier `receipt.txt`, `receipt.json` and `oracle.txt` in `$G` are removed; fix the call. It writes `$G/receipt.txt`, `$G/oracle.txt` and `$G/receipt.json` (the receipt's sha256, the sha256 of every file it read, every declared value, and `merge_risk`); `mech_score.py` and `done_check.py` refuse a receipt that does not match its `receipt.json`. Paste the whole receipt into the report and the PR body. It never holds the text of a line a `SEC-*` rule or a scanner matched, only `file:line`.

```
GATE <CLEAR|BLOCKED|UNVERIFIED> — mode <scoped|full>
base: <sha>    head: <sha>    (clean tree before and after)
diff: <fingerprint> (<N> paths)    tier: <XS|S|M|L>    kind: <behaviour|refactor|config|docs>
tier reasons: <the rules of plan.md §3 that decided it>
trial merge of: <PR head sha> onto <base sha>
plan approval: verified (check_plan.py verify-approved)  |  not verified (exit <n>)
commands (text from <file>:<line>, … at <base sha>):
  lint      cmd-1: <command>   exit 0   12s   env clean, passed none
  test      cmd-2: <command>   exit 0   48s   (37 tests)   env clean, passed none
scoped tests: <test command> · dependants from: <command> exit 0
home: private[, allowed: <paths>]  |  real (gate_home: real)  |  real (<run dirs>)
ci run: <workflow> #<id> success on <sha>[, <n> files committed from its artifact]
scope: every file in scope  |  <N> file(s) outside the scope (<paths>)
risk areas: <active areas | none> — recomputed from the diff: <same | + AREA>
area triggers: <area> <path> · …
merge risk: SEC <found <path>:<line> (<what>)|none|cannot tell>; DATA <…>; API <…>; ROLLOUT <…>
signatures: <n> derived, <m> not in plan[ (<names>)]
static checks: 0 critical · 1 warn (LOG-001 src/x.ts:14) · suppressions: 0
[<SEC-001|SEC-002> confirmed by a human: <path>:<line> (N<k>)]   one line per hit of step 3
secret scanner: gitleaks exit 0 · trufflehog exit 0  |  <tool> configured, not run  |  <tool> unavailable here (awaiting a human)  |  not configured, none installed
sast: bandit exit 0 · semgrep exit 1 (findings)  |  <tool> configured, not run  |  none installed  |  not applicable
locked files: none  |  <path> M <blob> — hard tier (<reason>) — awaiting review · <path> A <blob> — human-only tier (<reason>) — awaiting human approval
gate files (declared): <paths>
store: not applicable  |  0 critical · 1 warn · unresolved: 0 [· merged manifest: 0 critical · 0 warn · unresolved: 0]  |  1 critical · 0 warn (1 pre-existing) · unresolved: 0
dep audit: not applicable  |  prod-DEP-1.log exit 0  |  unavailable (no audit tool) — awaiting a human  |  missing
area evidence: none required  |  prod-PERF-1.log sha256 <…> exit 0 · prod-INFRA-unavailable.log sha256 <…> (awaiting a human)  |  missing for <AREA>
PERF: indicative (<log names>)
coverage: <n>% of changed lines (<tool>) (declared)  |  not measured
proof: not needed — <reason> (declared)  |  <image> (sha256 <…>, <W>×<H>, <bytes> bytes) · devices: <serial>
ui measures: contrast=<ok|fail|unverified|unavailable|missing> labels=<…> hit-targets=<…> clipping=<…>
oracle: red_green=proven (<N> tests)  |  compile_red; behavioral_red_unproven  |  visual red_green (<N> pair(s))  |  skipped (<reason>)  |  not run — an earlier step blocked
oracle spec: ORACLE.json sha256 <…> · unchanged_guards: <N> · production_paths: <N> · red_signal_amended: none | <test>
test-first: not shown (adopted PR)
mutation: not required  |  auto <k>/<n> killed; AC-1 <k1>, AC-2 <k2>[; patch AC-2 killed]  |  not run — the oracle is not proven
mutation files: <path> <k>/<n> killed · …  |  none needed (no changed production line has a mutant)  |  not run — <why>  |  auto not run
evidence: <path of $G>
<lock is the only blocking reason | area evidence is … | lock and area evidence are the only blocking reasons>; commands, proof and oracle passed
reasons (when not CLEAR):
  - <BLOCKED|UNVERIFIED>: <one reason per line, the exact string from the steps above>
```

The `merge risk:` line's patterns are those of step 2, "Merge risk" (`production.md` §4 makes each `found` or `cannot tell` a merge blocker).

A line that does not apply is left out (`trial merge of:` without `--trial-merge-of`, `scoped tests:` in full mode, `home:` with no run directory, `ci run:` without `--ci-run`, `area triggers:` with none, `gate files` with none, `PERF:` unless a log says `indicative`, `ui measures:` without `UI`, `test-first:` unless an adopted PR, `mutation files:` unless kind `refactor` or `config` or an adopted PR, the waiting line unless the only reasons wait for someone else).

The `risk areas:` line names only the **active** areas, written with the names of `production.md` §1 (`PERF`, `DATA`, `UI`, …): those the diff touches, whether the plan declared them or the recomputation of step 2 added them; `none` when there is none. Under `prod: always` an area answered `N/A — <why>` is not written on this line (it stays in the plan and in the report's "Risk areas" table), because `check_review.py` asks the reviewers every item of every area this line names; an area a path triggers cannot be answered `N/A` (step 2).

The `locked files:` line is one line: one entry per locked file, joined by ` · `, each naming its tier. It never names an approver, because the receipt is written before the review and is not rewritten after it (step 4, "What lifts a lock"). `done_check.py` reads the receipt's `human-only tier` (`locked_files.py` prints the tier as `human`).

A second gate on **the same commit, the same base, and the same or a lower mode** reuses the earlier receipt without rerunning, when it is `CLEAR` or counts as `CLEAR` by step 4. Any difference means running again from the top, with new run directories (`cmd-<n>-r2`, `oracle-r2`), because `start` never reuses one.

## Before entering base

When the base has moved since the gate → trial-merge, then gate again on the merged tree:

```sh
git fetch origin
M=$(mktemp -d "${TMPDIR:-/tmp}/aas-merge.XXXXXX")/wt      # write this path on a tmp: journal line
git worktree add --detach "$M" origin/<base>
cd "$M" && git merge --no-ff -m "trial merge" <task branch>
BASE=$(git rev-parse origin/<base>)     # the gate on this tree examines the diff BASE..HEAD
```

The trial merge commit lives only in the temporary worktree: do not push it, and remove the worktree when the gate is done. On this tree the receipt's base is `origin/<base>` and its head the merge commit, so every diff of this gate — and of the review that follows it — is **receipt base..receipt head** (`git diff <receipt base> <receipt head>`), never the branch's own `merge-base..HEAD`. Pass `--trial-merge-of <PR head sha>` to `gate_receipt.py`: it checks that HEAD merges `BASE` and that commit and adds the line `trial merge of: <PR head sha> onto <origin/base sha>`; with an unchanged diff fingerprint that receipt is the `CLEAR` receipt of the PR head (`done_check.py` reads the line).

A conflict → `merge_conflict`, handled by `unblock.md`. A clean merge → run a **full** gate on this tree with the commands taken from the **base's** configuration, not the branch's: read the command sources with `git show origin/<base>:<config file>` **before** merging, and use exactly those commands.

When the merge is clean and the branch's diff fingerprint is unchanged, the review `PASS` still holds. When anything had to change on the branch to make it mergeable, the diff has changed: gate again and review again (`review.md` §3).

## Several subtasks

Each subtask passes its own gate and its own review (`unblock.md`, T4; `plan.md` §9). In addition, after the last subtask has passed, merge the subtask branches into one integration tree and run one full-mode gate on it. Red → split in half, gate each half, repeat until one red task is left. Both halves green but the combination red → mark the second half: `fails only in combination with: <id>`. A subtask branch that conflicts with the integration tree is gated on its own.

A subtask stacked on a prerequisite (`plan.md` §9) uses the prerequisite's head as its `<base sha>` until the prerequisite is on base. After that, trial-merge and gate it against `origin/<base>` as in "Before entering base".

**A stacked PR after its parent was squash-merged.** The squash commit on the base holds the parent's changes under a new sha, so the child's history no longer shares them:

1. Retarget the child PR to the base (`gh pr edit <child> --base <base>`) if GitHub has not already.
2. In the child's worktree run `git merge origin/<base>`; never rebase a pushed branch.
3. A conflict in a hunk the squash commit already holds takes the `origin/<base>` side only when the child's own diff (old parent head..child head) does not touch that hunk. Any other conflict is `merge_conflict` (`unblock.md`).
4. Compare the diff fingerprint of `<base>..HEAD` with the child's previous one. Equal → its review `PASS` holds, and a full gate still runs on the merged tree. Changed → gate and review again (`review.md` §3).

## Without `gh`, or with a non-GitHub remote

The gate itself needs only `git` and the repo's own tools; nothing above changes. What changes is around it:

- **Station 6.** Push the branch as usual. Open the change request with the host's own CLI when it is installed and logged in (`glab mr create`, `az repos pr create`, `bb pr create`…). No such CLI → stop at the pushed branch, save the PR body to `$EV/pr-body.md`, write `needs_human: open the pull request from branch task/<slug>`; the report is `NOT DONE`.
- **CI.** Read the checks with the host's CLI (`glab ci status`, …). When the checks cannot be read at all, treat the change as having **no CI that runs the test suite**: the gate must be a full-mode `CLEAR`, and the journal and the report record `CI: none — <reason>` (`not readable — no gh`, `non-GitHub remote`). The same holds when checks exist but none can be shown to run the tests: a check counts only with the line `CI: <job> runs <command> (<workflow file on base>:<line>)`.
- **`land: merge`.** Without a readable CI state and a mergeable-state check there is no auto-merge: stop at the open change request.
- **No remote at all.** Use the local base branch in place of `origin/<base>` in every command of this file; station 6 stops at the committed branch (`SKILL.md`, station 2).
