# Production standards — risk areas

A change that ships to a product with a very large user base must be correct under real conditions: large data, many client versions alive at once, rolling deploys, dependencies that fail halfway. Green tests on your machine say nothing about any of that.

This file splits those risks into **areas**. When the diff touches an area, that area's rules apply; an untouched area is skipped. When the repo sets `prod: always`, every area in §1 is listed in `risk_areas` for every task that changes code, and each one is answered in the plan and in the report with either its evidence or an explicit `N/A — <why>` (for example `MONEY: N/A — no payment, balance or quota code in the diff`). A bare omission is not an answer; reviewers check each `N/A` under `PROD-UNDECLARED`.

The areas are used in three places: the plan declares `risk_areas` (station 1), you follow the rules while writing (station 3), and reviewers ask the `PROD-*` questions (station 5).

## 1. Which areas apply

| Area | Applies when the plan or the diff touches |
|---|---|
| `DATA` | Migrations, DDL, ORM models, schemas; any format written to disk or sent through a queue (JSON, TOML, protobuf, SQLite); backfill scripts |
| `API` | Public routes, handlers, RPCs; OpenAPI, GraphQL or proto files; signatures of an SDK or exported library; schemas of events, webhooks, queue messages, job payloads, deep links |
| `PERF` | Code on a request path, a loop over user data, a render or frame path; a new or changed database query; caches; list loading |
| `RELY` | Outbound calls (HTTP, RPC, database, queue, file, child process); retries, timeouts, locks, threads, background jobs, consumers |
| `OBS` | A new endpoint, job, worker or error path; changes to logs, metrics, traces, alerts |
| `SEC` | Authentication, authorisation, sessions; parsing of external input; file paths; child processes; cryptography; secrets; webviews, intents, deep links; uploads |
| `PRIV` | Personal-data fields; logs, analytics or crash reports that carry user data; third-party SDKs; data export or deletion |
| `MONEY` | Payments, invoices, balances, quotas, reward points, purchase-receipt validation |
| `ROLLOUT` | A user-visible behaviour change on a live product; a risky internal change users never see directly — a rewritten query on a hot path, a change to a cache, a retry policy, a queue or its consumers, rate limiting, load shedding or routing; the contract between released clients and the server; feature flags; remote config |
| `DEP` | Adding or upgrading a dependency in a manifest (a version catalog such as `gradle/libs.versions.toml` included) or lockfile |
| `INFRA` | Infrastructure as code (Terraform, CloudFormation, Pulumi, Helm charts, Kubernetes manifests); Dockerfiles and container images; deploy pipeline definitions; runtime configuration (environment defaults, resource limits, autoscaling, network policy, IAM roles and policies) |
| `UI` | Screens, components, styles, interface assets. The rules are in `ui.md` |

When you are unsure whether an area applies, it applies. Challengers audit the declaration under `PLAN-PROD`; the gate recomputes the areas from the real diff's paths and from its changed lines — SQL or migration statements (`DATA`), a changed SQL query (`DATA` or `PERF`), route declarations (`API`), a removed or renamed field of a response type or serializer, or of an exported type, struct, class or interface in any production file (`API`, merge risk `cannot tell` unless the plan's `API` entry says `published: no — <why>`), a new outbound HTTP or gRPC call (`RELY`), a retry, backoff, timeout, deadline or circuit literal in a changed production line (`RELY`), a new metric or tracing-span call (`OBS`; a log call alone does not raise it), a metric-style increment (`counter`, `inc(`, `histogram`, `gauge`) or a new error branch in a request handler (`OBS`), each `cannot tell` when the match is ambiguous, payment SDK calls (`MONEY`), SwiftUI, Compose or Flutter views (`UI`) — and blocks on any it finds that `risk_areas` does not declare (`gate.md` step 2); reviewers catch a missed area with `PROD-UNDECLARED`.

Many `INFRA` and `DEP` files are also locked files (`gate.md` step 4). The lock tier applies on top of the area rules; an area never lowers a lock.

## 2. Rules per area

Each area has two parts: what you **must do**, and the **evidence** that goes into the report.

Evidence is `[ran]` only when it comes from a command run through `run_logged.py` whose output is saved in the evidence directory as `$EV/prod-<AREA>-<n>.log` (`<n>` counts from 1 per area: `prod-PERF-1.log`, `prod-PERF-2.log`). A log older than this gate's `static.txt` is ignored (the receipt lists it as `earlier gate's area logs (ignored)`), so after a rework write fresh logs for the new head. Anything else you say about an area is `[agent-reported]`.

**Evidence is a run, never a sentence.** Each active area needs its run; the gate blocks without one (`gate.md` step 10). When an area's condition in the **When** column does not hold, the plan answers it `N/A — <why>` instead of declaring it; an area the gate finds in the diff is answered by its run or by `prod-<AREA>-unavailable.log`:

| Area | The run that is required | When |
|---|---|---|
| `DATA` | The migration test: up, down, up again on data with edge rows, and the lock each statement takes, named from its SQL or the planner's output; the log first prints the engine and version it ran on, and `rows=<n>` per migrated table (DATA below); for a stored format, a test that reads data written by the old code | The diff holds a migration, DDL or a stored-format change |
| `API` | The contract test: old-style requests and responses, or an old-shape payload fed to the new consumer | The diff changes a contract that has callers |
| `PERF` | The before-and-after measurement, by the procedure under PERF below | The diff touches a hot path, a query or a cache |
| `RELY` | A fault-injection test: the dependency errors or times out | The diff adds or changes an outbound call, a retry, a job or a consumer |
| `OBS` | A test or captured output showing the new logs and metrics, with sensitive fields masked | The diff adds a path that logs, or changes logs or metrics |
| `SEC` | The tests for the refused cases | Always |
| `MONEY` | The repeated-call, concurrent-request and rounding tests | Always |
| `DEP` | The stack's audit tool; for a new dependency, also the stack's licence checker (DEP below) | Always |
| `INFRA` | The read-only planner or renderer | Always |
| `PRIV` | A test that each new personal-data field is covered by the account-deletion path and the data-export path | The diff adds a field that holds personal data |
| `ROLLOUT` | The tests run with the flag off (the old behaviour, unchanged) and with it on; without a flag mechanism, the rollback rehearsal: the tests run on the revert of the change (`git revert --no-commit` in a temporary worktree) | Always |
| `UI` | The captures and measurements of `ui.md`, checked by `gate.md` step 6 | — |

For `PERF`, `RELY` and `PRIV` the run is judged against the spec's `AC-NFR-<AREA>` target (`SKILL.md`, station 0).

**The production signal.** When `PERF`, `RELY` or `ROLLOUT` is active, the PR body's `## Operations` section names the SLO or metric that shows the changed path is healthy in production, with its target — `slo: <metric> <target>` (`slo: p99 of GET /cart ≤ 300 ms`, `slo: checkout 5xx rate < 0.5%`; the repo's SLO file or runbook when it has one, else the area's default below as a production metric) — and its `abort when: <metric> <threshold> for <duration>` is that metric past its threshold. The post-merge watch line (§5) carries the same threshold. Each run is written with the run command of `gate.md` step 10, which says how the receipt reads it.

**Defaults.** When `PERF`, `RELY`, `UI` or `DATA` is active and the spec says `nfr: none stated — production.md defaults`, these targets hold, and a run that misses one is a finding of that area:

- `PERF`: p50, p95 and p99 at most `perf_budget_pct` (`.aas/config`, default 10) percent slower than the base on the measured path (PERF below);
- `RELY`: every outbound call ends within its timeouts, and a failing dependency gives the degraded behaviour the plan states (RELY below);
- `DATA`: no statement takes a lock that blocks reads or writes of a large table, and a migration or backfill keeps replica lag within the limit the repo states (DATA below);
- `UI`: the measurable standards of `ui.md` §3.

The gate enforces this at step 10 (`gate.md`), and prose in the report never stands in for a missing file:

- **The run is possible on this machine and was not done** → the gate is `BLOCKED`, reason `prod: evidence missing for <AREA>`. Do the run.
- **The run is impossible on this machine** (the tool is not installed and may not be installed globally, the planner needs real credentials, no environment can carry the measurement) → save the failed attempt, command and output, as `$EV/prod-<AREA>-unavailable.log`. The gate computes a provisional result without that evidence; if the rest is `CLEAR`, stations 5 and 6 run and the PR is opened; write `needs_human: run <what> for <AREA>`, which a human closes, once the run is done elsewhere, with `unblocked: N<k> — approved by <human>` (`SKILL.md`, journal table); the report is `NOT DONE` and the task is **never auto-merged** (`unblock.md`, "Gate results that are not ladder cases"). "Too slow" or "not worth it" is not impossible.

The receipt lists every `prod-*` file with its sha256, and reviewers receive them in the block `AREA_EVIDENCE` (`reviewers.md`): per file the command, the exit code and the last 100 lines.

### DATA — data and schema

- **Expand → migrate → contract.** A schema change goes through three separately deployable steps: add the new shape (backward compatible), move code and data over, and only then remove the old shape. Each step deploys on its own and rolls back on its own. The removal step (dropping a column, dropping a table, a type change that loses data) is **its own task** and never ships with the code change. A migration in the diff that drops or renames a column or field (SQL `DROP COLUMN`, `RENAME COLUMN`, `ALTER … DROP`; Rails `remove_column`/`rename_column`; Django `RemoveField`/`RenameField`; a Prisma field removed) is the critical static finding `DATA-002` unless the journal names the merged expand step, `expand_task: <slug|PR #n> — <what it expanded>` (`SKILL.md`, journal table); otherwise only a human clears it: `needs_human: set aside DATA-002 at <path>:<line> — <why>`, closed in the approval form, then `gate_receipt.py --data002-set-aside <path>:<line>=N<k>`, and the receipt says `DATA-002 confirmed by a human: <path>:<line> (N<k>)` (`gate.md` step 3).
- **Old code and new code run on the same schema** at every moment: rolling deploys and old app versions always overlap with the new version for a while.
- **No long locks on large tables.** Add columns as nullable or with a default that does not rewrite the table; build indexes in the non-blocking way; backfill in batches, rate-limited, resumable from where it stopped. Never wrap a full-table rewrite in one transaction. Name the lock each statement takes from what will really run — the migration's SQL, the SQL an ORM generates for it (`sqlmigrate`, `migrate --dry-run`, `--sql`), or the planner's output — never from memory of how the database behaves.
- **Migrations have a way back** and a test: run up, run down, run up again, on data that includes edge rows (null, empty, duplicate, very long).
- **Stored formats are versioned.** A new reader reads old data; data written by new code does not break old code that meets it.
- **Replicas lag.** A read that must see a write just made (read-your-own-write after a create or a payment, a uniqueness check, a permission just granted) goes to the primary or waits for the replica to catch up; it never assumes a replica is current. A migration or backfill is paced so that replica lag stays inside the limit the repo or its runbook states; when none is stated, say so in "Open gaps" and write `replica lag: unknown` (below).
- **Tables that only grow need an end.** A new append-only table or stream (events, audit rows, logs, outbox, history) states its retention: a TTL, a partition-drop schedule or an archival job, and the index or partition key that makes deletion cheap. "Kept forever" is allowed only as a stated decision with the expected growth per day. Deleting or shortening retention of existing data is its own task.
- Run migrations only against a local or throwaway database (§5). Running one on a shared or production database is human work.
- **Production volume.** The migration log prints `rows=<n>` for each table it migrates; a migration's logs with no `rows=` at all are `UNVERIFIED`. A table under `data_rehearsal_rows` (`.aas/config`, default 100000) puts `lock: not measured at production volume` on the receipt and makes `DATA` merge risk `cannot tell`: the lock a statement takes on a small table says nothing about a large one.
- **The local engine is production's engine.** The migration run's log starts with the engine and version it ran on, printed by the database itself (`SELECT version();`, `SELECT sqlite_version();`, `mysql --version` of the server), and, when the repo states production's (a `docker-compose` image tag, a runbook, a Terraform `engine_version`), that version with its source. A different engine, or a different major version, is not evidence for production: save the run as `prod-DATA-unavailable.log` with both versions and write `needs_human: run the migration test for DATA on <engine> <version>`. Production's version not stated anywhere: say so in "Open gaps" and write `engine: unknown (local run: <engine> <version>)` (below).
- Evidence: the command and result of the migration test, with the engine and version and the lock of each statement; the answer to "if the code is rolled back to the previous version, is the newly written data still readable".
- **The PR body's `## Operations` section** (`$EV/pr-body.md`) has two labelled lines: `engine: <engine> <version> — <where production's version is stated>` and `replica lag: <the limit and its source, and the lag the run caused>`. A value whose first word is `unknown` is allowed in either, and makes `DATA` merge risk `cannot tell`: a human merges (`done_check.py` checks both labels).

### API — the contract with callers

- **Add, never break.** Add optional fields, add endpoints. Never remove, rename, retype or change the meaning of an existing field. Receivers ignore unknown fields. When an enum gains a value, old clients must cope with a value they do not know.
- A breaking change needs a new version of the endpoint and a deprecation path for the old one; that is a big decision.
- **Released clients live for a very long time.** The server must keep serving the old app versions still in use. Never rely on "everyone will update".
- **Asynchronous payloads are contracts too.** Events, webhooks, queue messages and job payloads follow the same add-only rule, in both directions: consumers still running the old code must accept the new payload, and the new code must accept every payload produced before the deploy (in-flight jobs, retries, delayed and dead-letter replays). Add fields as optional, never repurpose a field, and carry a payload version when the shape changes.
- Lists returned are **paginated and capped**. Incoming payloads have a size limit. Write endpoints take an idempotency key. A new public endpoint has a rate limit.
- **Consumers outside the repo.** When `API` or `DATA` is active and the diff changes a published contract (a proto, OpenAPI or GraphQL file, a public package, an event schema), the plan lists who consumes it in `external_consumers` (`plan.md` §2). Each consumer gets `needs_human: confirm consumer <x> of <contract>`, a merge blocker until a human closes it with `unblocked: N<k> — approved by <human>` (`done_check.py`).
- Evidence: a contract test showing that old-style requests and responses still work; for an asynchronous payload, a test that feeds a payload in the old shape to the new consumer.

### PERF — performance on the hot path

- State the complexity in terms of real data sizes. No `O(N²)` where a map or set solves it. No query inside a loop (N+1): batch or join.
- Every new query has an index that serves it; cite the index name or the execution plan.
- Never load a whole data set into memory: stream or paginate. No blocking I/O on the main thread or the UI thread.
- A cache has a lifetime, a way to refresh when the data changes, and protection against a **stampede**: when a hot key expires, one request recomputes it (singleflight, a lock or a lease) while the others wait for it or serve the stale value, and expiry times carry jitter so keys do not expire together.
- Clients: no endless re-rendering; virtualise long lists; images have predeclared sizes; track bundle size. Unity: no heap allocation in `Update`/`FixedUpdate`/`LateUpdate` (use the `NonAlloc` APIs with preallocated buffers, cache `WaitForSeconds`, use `StringBuilder` for the HUD, indexed `for` loops, no LINQ and no capturing lambdas; cache `Camera.main` and `GetComponent`; pool objects that spawn often).
- Evidence: **measure before and after by one procedure.** Build the base in a temporary worktree (`tmp:` line); after one warm-up, run base and head alternately at least five times each, each run over many operations, on the repo's benchmark data or at least 100 000 rows or items when there is none, and at the concurrency the path sees. Prefer deterministic counters — queries, allocations, rows read — to wall time. The command prints, for base and for head, `p50=`, `p95=` and `p99=` (a deterministic counter: `count=`), and `data_size=` or `concurrency=`; wall time alone adds a line `indicative`. A log without those numbers is `UNVERIFIED`, and an `indicative` one puts `PERF: indicative` on the receipt, which keeps the task off auto-merge (§4). **The gate compares the two sides** (`gate.md` step 10): the log gives `p95=` and `p99=` (or `count=`) per side as `base_p95=… head_p95=…` or on one line labelled `base` and one labelled `head`, each side the median of its values, else `UNVERIFIED`; a head more than `perf_budget_pct` (`.aas/config`, default **10**) percent above the base on p95, p99 or the count is `BLOCKED` unless `AC-NFR-PERF` accepts it (a bound the head meets, or an allowed regression it stays within: the receipt then says `PERF regression accepted: …`). Save it as `prod-PERF-<n>.log` and put the numbers in the report. Reviewers raise a P1 for a p50, p95 or p99 more than `perf_budget_pct` slower on a hot path, beyond what `AC-NFR-PERF` accepts: the one threshold of the gate and the review. **Capacity:** on a request path the log also prints, for base and head, the queries and the outbound calls one request makes (`queries_per_request=`, `calls_per_request=`, as `base_queries_per_request=…` or on the labelled lines; either missing for a side is `UNVERIFIED`), the receipt shows them as `PERF capacity (base → head): …`, and the report states both; more per request on head than on base is a P1 finding unless `AC-NFR-PERF` accepts it. A measurement on this machine is not a load test: section 5 of the report names the production-like load test still to run as `load test: <what> — <where>` (`done_check.py` looks for that line in `$EV/pr-body.md`), and the journal carries `needs_human: run load test <what> — <where>`, a merge blocker (`load test not run`) until a human closes it with an approval; the PR sentence alone never clears it.

### RELY — reliability

- Every outbound call has a **connect timeout and a read timeout**. Retries are capped, back off with jitter, and are used **only for idempotent operations**.
- When a dependency fails, the system degrades on purpose (a clear error, a fallback value, a circuit breaker); it does not hang and does not take the rest down with it.
- A consumer that processes a message twice causes no doubled effect; poison messages have a place to go; queues and pools are bounded.
- **Jobs survive a deploy.** A job enqueued by the old code is processed correctly by the new code, and a job enqueued by the new code does not crash a worker still running the old code during the rolling deploy.
- **Shut down gracefully.** A server, worker or consumer the diff adds or changes handles `SIGTERM`: it stops taking new requests or messages, finishes or hands back the in-flight ones within the platform's grace period, and only then exits. A job cut off midway is left retryable (not acknowledged, lease released), never half-applied. A rolling deploy sends `SIGTERM` to every instance, so this path runs on every release.
- Close streams, files, handles and connections on **every** path, including error paths. Cancel timers, listeners and tokens when the lifecycle ends.
- Concurrency: state who holds which lock, the lock order, and what happens when two requests change the same record at once.
- **Bounded load.** Every queue, pool, buffer and in-flight set has a bound. Past it the service **sheds load** (rejects early with a retryable error, `429` or `503` with `Retry-After`) or applies **backpressure** to its caller; it never queues without limit or slows every request down. State the bound and what a caller sees past it.
- **Rate limits.** A new public or costly endpoint has a limit: per user, key or tenant, the number and its window, and the response past it. A new caller of a rate-limited dependency stays under that dependency's limit and honours its `429` and `Retry-After`.
- **Several regions, several clocks.** Code that runs on more than one machine never orders events, expires data or checks a token by comparing the wall clocks of two machines: use the database's time, version numbers or a monotonic clock for durations, and allow a stated skew (seconds, not zero) on expiry and signed URLs. A record two regions can write at once has a stated conflict rule (one home region, or last writer wins on a named version field).
- Never swallow errors; no `unwrap()`/`expect()`/`!!` on a production path (`static_check.py` `ERR-UNWRAP`, `gate.md` step 3).
- Evidence: at least one fault-injection test (the dependency returns an error or times out) showing the degradation behaves as described.

### OBS — observable when it runs for real

- A new path has **structured** logs with a correlation id; no secrets, tokens, emails or personal data in logs.
- There are measurements for three questions: how many calls, how many errors, how long. Errors carry a distinguishable code and say what to do next.
- **Metric labels are bounded.** Every label takes its values from a fixed, small set (route template, status class, error code, region). Never a user id, request id, session id, email, raw URL or free text as a label. State the upper bound of each new label's values; an unbounded label is a P1 finding because it takes the metrics store down at scale.
- The PR body has an **operations** section: where to look to know this change is failing, and how to roll it back. When `OBS` or `ROLLOUT` is active, that `## Operations` section of the PR body (`$EV/pr-body.md`) also has the labelled lines `rollout stages: <the stages, e.g. flag on for staff → 1% → 10% → 100%, or one step>` and `abort when: <the measured threshold that stops or reverts it, e.g. 5xx rate of the path above 1% for 5 min>`, neither empty (`done_check.py` checks both labels).
- Evidence: the names of the logs and metrics added, with each new label and its bound; a test or output showing that sensitive fields are masked.

### SEC — security and trust boundaries

- Every new endpoint checks **authentication and authorisation on the server**, down to the object: a user can read and change only their own resources.
- External input is validated at the boundary and **fails closed**. Queries are parameterised. Output is encoded for its context. CSRF is prevented. A user-supplied URL is never used to call into the internal network. Untrusted HTML and URLs are sanitised.
- File paths: normalise, block `..` and symlinks, never read an arbitrary path on the server. Child processes are run with an argument array, never a concatenated shell string.
- Secrets come from a secret store or environment variables, never from code; key files and private databases are readable by their owner only.
- Mobile: treat intents, deep links and data entering a webview as untrusted input.
- The plan carries a **threat note** of at most 5 lines — which asset, which entry point, which kind of abuse, what stops it — as the `threat` field of its `SEC` `risk_areas` entry (`plan.md` §2), which `check_plan.py selfcheck` requires non-empty.
- Evidence: tests for the refused cases (not logged in, wrong owner, malicious input).

### PRIV — personal data

- Collect as little as possible. No personal data in logs, analytics or crash reports.
- New data that belongs to a user must be **covered by the account-deletion path and the data-export path**.
- Encrypt in transit and at rest. A new third-party SDK: state what data it receives.
- A **new** category of personal data (location, contacts, biometrics, health, financial, children) needs a human legal review: write `needs_human: legal review for collecting <data category>`, closed by `unblocked: N<k> — approved by <human>`.
- Evidence: the list of personal-data fields the diff adds or touches, and where they go; for each new field, the deletion-and-export test of §2.

### MONEY — money and quotas

- Every operation that writes money is **idempotent**: calling it again never charges twice. Use a decimal type or integers in the smallest unit, never floating point.
- There is an audit trail for every balance change. Receipts and prices are validated **on the server**.
- Buttons that spend, send, sign or approve: disabled at the first tap, show a processing state, and reject repeated taps for at least 1000 ms.
- Evidence: a repeated-call test, a test with two concurrent requests, a rounding test.

### ROLLOUT — reaching users

- A risky behaviour change — user-visible, or internal on a hot path (a rewritten query, a cache, a retry policy, a queue, rate limiting, routing) — ships behind a **feature flag, default off**, when the repo has a flag mechanism. "Users cannot see it" does not make a change safe to ship without a switch. When it has none, the plan's `risk_areas` entry for `ROLLOUT` states the rollback steps, where the reviewers can read them, the PR body repeats them, and §2's revert run rehearses them. Either way the change is on the no-auto-merge list when there is no default-off flag (§4).
- The change does not depend on deploy order: it works while old and new servers run together, when an old client meets a new server, and the reverse.
- Never fold a migration, a code change and a flag flip into one step that cannot be rolled back.
- A released mobile build cannot be recalled: the risky part must be switchable from the server, and the server must tolerate the old app.
- Turning a flag on in a shared or production environment is human work (§5). You ship the flag off.
- Evidence: the flag name and its default value in the diff, and the runs with the flag off and on (§2); without a flag mechanism, the rollback steps written in the plan's `risk_areas` entry (the PR body repeats them under `## Operations`). The report's `## Operations` section states `rollout stages:` and `abort when:` (OBS above).

### DEP — dependencies

- Before adding: can the standard library or code already in the repo do it.
- A new dependency must be: still maintained, licensed compatibly with the repo, version-pinned and present in the lockfile, and free of known critical or high vulnerabilities in the pinned version.
- Run the stack's audit tool (`cargo audit`, `npm audit`, `pip-audit`, `govulncheck`, `osv-scanner`…) and record the exit code; save the output as `$EV/prod-DEP-<n>.log`. A **new** dependency also gets the stack's licence checker (`cargo deny check licenses`, `license-checker --production --summary` when installed (never fetched with `npx`), `pip-licenses`, `go-licenses report`), saved as its own `prod-DEP-<n>.log`; a licence the repo's licence or its policy file does not allow means the dependency is not added. No licence checker on this machine: save the attempt as `$EV/prod-DEP-licence-unavailable.log` and write `needs_human: run a licence check for DEP-licence — <dependency>` (the form `done_check.py` pairs with that log); that line keeps the task `NOT DONE` until a human closes it, and the task is never auto-merged. An advisory of critical or high severity against the version you add means that version is not added: pick a fixed version or another approach.
- **No audit tool on this machine is not a note, it is missing evidence.** Do not install a tool globally to get it. Save the failed attempt as `$EV/prod-DEP-unavailable.log` and write `needs_human: run a dependency audit for <manifest>`. This is not a failure to climb the ladder with: the gate computes a provisional result without the audit, and if the rest is `CLEAR` the review runs and the PR is opened; the report is `NOT DONE` and the change is never auto-merged (`gate.md` step 10; `unblock.md`, "Gate results that are not ladder cases"). Finish every other part of the task.
- Installing never runs a package's lifecycle scripts (`SKILL.md`, station 2). A dependency that cannot be tested without them is installed by a human (`needs_human:`), and that task is never auto-merged (`done_check.py` lists it in `merge_blockers`).
- Lockfiles are produced by the package manager, never edited by hand (`handover.md`, Commits).
- Clients: state the increase in package size.
- A manifest is a hard-tier locked file, so this change needs a consensus `PASS` from two independent reviewers (`gate.md` step 4).

### INFRA — infrastructure and runtime configuration

- **You never apply.** No `terraform apply`, `pulumi up`, `kubectl apply`, `helm upgrade`, image push or pipeline trigger from the agent. You change the definition; a human, or the repo's own pipeline after a human merges, applies it (§5).
- **Show what will change.** Run the read-only planner when it works without credentials to a shared environment (`terraform validate`, `terraform plan` against a local or mocked backend, `helm template`, `kubectl diff --server-side=false` or `kubectl apply --dry-run=client`, `docker build` for a changed Dockerfile) and save the output. When the planner needs real credentials, do not obtain them: run what does work offline (`validate`, `template`, a client-side dry run), save the refused attempt as `$EV/prod-INFRA-unavailable.log`, and write `needs_human: run <plan command> for INFRA` (§2, "The run is impossible on this machine").
- **No secrets in images, state, manifests or build arguments.** Secrets are referenced from a secret store. No credential in a `Dockerfile` `ENV` or `ARG`, in a values file, or in committed state.
- **Least privilege.** A new role, policy, service account or network rule grants the narrowest action and resource that works: no wildcard action on a wildcard resource, no `0.0.0.0/0` ingress unless the service is meant to be public, containers do not run as root and are not privileged without a stated reason.
- **Every workload has resource limits and health checks**: CPU and memory requests and limits, readiness and liveness probes, and a timeout on startup. Images are pinned by version or digest, never `latest`.
- **There is a rollback path**: the previous definition can be re-applied, the change does not destroy or replace a stateful resource (database, volume, bucket, queue) unless the plan says so and a human approves, and the PR body's operations section names the rollback step.
- Evidence: the plan or diff output of the tool (`$EV/prod-INFRA-<n>.log`), with the count of resources added, changed and destroyed; the list of new permissions and network openings.

## 3. Questions for reviewers

Ask the questions of the areas on the receipt's `risk areas:` line: each ID belongs to the area its second word names (`PROD-DATA-LOSS` to `DATA`; `PROD-SECRET-EXPOSED`: below). `PROD-UNDECLARED` and `PROD-SECRET-EXPOSED` are asked on every task. You check each answer the way `review.md` §7 requires for every checklist answer.

<!-- rules:prod-items -->
The `PROD-*` items are **blocking items**: `yes` means the defect is present and cites `file:line` in the diff (or `<file>:1` for an omission); `no` means the rule is met and cites the line that shows it. When a `prod-<AREA>-<n>.log` of the item's area is on the receipt, a `no` cites a line of it, `evidence:prod-<AREA>-<n>.log:<line>`. `PROD-SECRET-EXPOSED` belongs to `OBS`, `INFRA`, `PRIV` and `SEC`: when a log of any of them is on the receipt, its `no` cites a line of one of those logs. `PROD-ROLLOUT` and `PROD-PRIV` may also cite `plan:risk_areas`. With `prod-<AREA>-unavailable.log`, or no evidence at all for a required run, you cannot answer `no` on the part that run would have shown.

| ID | Question | Severity |
|---|---|---|
| `PROD-DATA` | Does the diff contain a schema or data step that cannot be rolled back, breaks code that is running, holds a long lock on a large table, ships the removal step together with the code change, reads from a replica what it must read from the primary, or adds a table that only grows with no stated retention? | P1 |
| `PROD-DATA-LOSS` | Can the diff lose or corrupt stored data: a destructive or lossy schema or data step, a type change that truncates, a backfill that overwrites with no way back, a stored format that old or new code misreads? | P0 |
| `PROD-API` | Does the diff break the contract with an existing client, caller or consumer, including the payload of an event, queue message or job that old code or in-flight work still uses; is there an uncapped list, a write endpoint without idempotency, or a new public endpoint with no rate limit (cite the route and the limiter, or `<file>:1` for its absence)? | P1 |
| `PROD-PERF` | Does the diff add an N+1, an `O(N²)` over user data, a query without an index, an unbounded load, blocking I/O on the main thread, a hot cache key with no stampede protection, or lack before-and-after numbers on a hot path? | P1 |
| `PROD-RELY` | Does the diff have an outbound call without a timeout, a retry on a non-idempotent operation, a resource left open on an error path, a swallowed error, a job that old and new workers cannot both process during a deploy, a server, worker or consumer that drops in-flight work on `SIGTERM`, an unbounded queue or pool with no load shedding or backpressure, a new costly endpoint with no rate limit, or an order, expiry or token check that compares the clocks of two machines? | P1 |
| `PROD-OBS` | Does the new path lack the logs, measurements or error codes needed to know it is failing in production; does a metric carry an unbounded label? | P1 |
| `PROD-SECRET-EXPOSED` | Does the diff put a secret or personal data where others can read it: a log, metric, trace, error, response, image, manifest, state file or build argument? | P0 |
| `PROD-SEC` | Does the diff lack an authentication or per-object authorisation check, trust external input, concatenate strings into a query or a shell, or open a path to read arbitrary files? | P0 |
| `PROD-PRIV` | Does the diff collect, log or send personal data it does not need, or leave the deletion and export paths uncovered? | P1 |
| `PROD-MONEY` | Does the diff have a money operation that is not idempotent, use floating point for money, trust a price or receipt from the client, or lack an audit trail? | P0 |
| `PROD-ROLLOUT` | Does the change require every client or every server to update at once, or lack both an off switch and rollback steps — including a risky internal change on a hot path (query, cache, retry, queue, rate limiting, routing) shipped with no switch? | P1 |
| `PROD-DEP` | Does a new dependency lack a pinned version, have an incompatible licence, appear unmaintained, have a known critical or high vulnerability, or come with no audit output at all? | P1 |
| `PROD-INFRA` | Does the diff grant wildcard or public access that the task does not need; add a workload without resource limits or health checks; or come with no plan or diff output? | P1 |
| `PROD-INFRA-DESTROY` | Does the diff destroy or replace a stateful resource (database, volume, bucket, queue)? | P0 |
| `PROD-UNDECLARED` | Does the diff touch a risk area (data, API, performance, reliability, observability, security, personal data, money, rollout, dependencies, infrastructure, UI) that `risk_areas` does not declare, or, under `prod: always`, answer an area `N/A` when the diff does touch it? | P1 |
<!-- /rules:prod-items -->

`PROD-UNDECLARED` cannot be rebutted in adjudication (`review.md` §10).

## 4. The no-auto-merge list

Even when the repo sets `land: merge`, a task that matches any line below **stops at the PR**, exactly as under `land: pr`. This is not work that needs a human to do it for you: the third line of the report reads `Ready to merge — area <name>: a human clicks merge`.

- `DATA` with a migration that runs on real data, whose `engine:` or `replica lag:` is `unknown`, or whose lock was `not measured at production volume` (DATA above);
- `MONEY`;
- `SEC`, whenever it is active (strict: no script tells an authentication change from other security code for certain);
- `PRIV` with a new category of personal data (this one also carries the `needs_human: legal review …` line of §2, so its report is `NOT DONE` until a human closes that line);
- `API` with a breaking change;
- `INFRA`;
- `ROLLOUT` without a default-off flag;
- `PERF` measured only indicatively (`PERF: indicative` on the receipt, §2);
- any change on a base that deploys continuously, or one where that is not confirmed;
- an irreversible big decision (a `decision:` line with `class: big` and `reversible: no`).

**Detected from the diff, not declared.** The conditional lines above are not taken from the plan's word. `gate_receipt.py` prints `merge risk: SEC <..>; DATA <..>; API <..>; ROLLOUT <..>; RELY <..>; OBS <..>`, each area `found <evidence path:line>`, `none` or `cannot tell` (the patterns: `gate.md` step 2, "Merge risk"). `found` or `cannot tell` for any area is a merge blocker, `merge risk <AREA>: <evidence>` (`done_check.py`); so is an area the plan marks `"promoted": true`, and `SEC` whenever it is active.

**Does the base deploy continuously?** Read the base's pipeline definitions (`git show origin/<base>:<file>` for `.github/workflows/*`, `.gitlab-ci.yml`, `Jenkinsfile`, `bitbucket-pipelines.yml`, `azure-pipelines.yml` and the like). A job that runs on push or merge to `<base>` and deploys, releases or publishes to an environment users reach means yes. Record it on the `spec:` line as `continuous_deploy=yes (<file>)` or `continuous_deploy=no (<workflow file>|none)`. When the files do not let you decide, the answer is yes. `done_check.py --repo` checks a `no`: the cited file exists on the base, and no workflow on the base pairs an on-push-to-base trigger with a deploy, publish or release step; A base that deploys through no workflow — a PaaS file (`vercel.json`, `netlify.toml`, `fly.toml`, `render.yaml`, `app.yaml`, `heroku.yml`…), a `Procfile` with a platform file beside it, an Argo CD or Flux manifest — is `continuous_deploy: cannot tell` unless the human-written `.aas/config` holds `continuous_deploy: no`; otherwise the merge blocker `continuous_deploy unconfirmed`.

`SEC`, `PRIV`, `MONEY` and `INFRA` are also promoted to tier L whenever active, and `DATA`, `API` and `ROLLOUT` when the plan marks the case above as promoted (`plan.md` §3); a base that deploys continuously and an irreversible big decision do not change the tier.

Tier L asks for no human sign-off of the design before code: that would end full autonomy, and the PR and this list are where a human decides.

**Auto-merge needs independent CI.** Apart from the list, `land: merge` merges only on a full-mode `CLEAR` receipt of the tree being merged and when at least one CI check that runs the test suite finished green on the PR head, shown by a `CI: <job> runs <command> (<workflow file on base>:<line>)` line (`SKILL.md`, station 6). A gate you ran on your own machine is your own word; reviewers do not run tests. With no checks, checks that cannot be read, or no check that can be shown to run the tests (`CI: none`), the task stops at the PR and the third line of the report reads `Ready to merge — no independent CI: a human clicks merge`. This too is a normal ending, not `NOT DONE`.

**Other stops at the PR**, each defined where it arises and none of them ever auto-merged:

- tier XS and tier S (`SKILL.md`, the tier table);
- a task with `OBS`, `ROLLOUT`, `MONEY`, promoted `DATA`, `PERF` or `RELY` active, whose post-merge watch is handed to a human (§5);
- a review with a seat that answered only at low effort: that answer is never a seat (`review.md` §8). With no blocking finding it is a transport failure, and the review is not a `PASS` until another provider or a human reviews the diff; with a blocking finding it is a `REJECT`, and the review is `REWORK` (never adjudicated);
- a big decision with `user_visible=y` or `changes_ac=y`, an assumption about the product a human has not confirmed (`SKILL.md`, "Full autonomy" and station 0);
- `PERF` active, until a human closes `needs_human: run load test <what> — <where>` (PERF above);
- evidence of a risk area that could not be produced on this machine (§2), a hard-tier lock passed only after adjudication, with a stand-in seated or with one independent reviewer, a human-only file awaiting approval (`gate.md` step 4): these are `NOT DONE` with a `needs_human:` line (`unblock.md`, "Gate results that are not ladder cases");
- a `UI` change whose required images no independent reviewer could view (`ui.md` §6): `NOT DONE` with `needs_human: view the proof images <files> — no independent reviewer could open them`;
- a review that ran with one independent reviewer because the other seat was empty by policy (`reviewers.md`): `needs_human: review the diff — only <agent> reviewed it (<reason>)`, `NOT DONE` until a human closes it (`handover.md`, "When `DONE` may be written");
- a published contract whose `external_consumers` are not confirmed (API above): `needs_human: confirm consumer <x> of <contract>`;
- no `APPROVE_MERGE` from an independent agent on the head being merged, or a `BLOCK` the rework loop could not fix (`handover.md`, closing step 5): `Ready to merge — BLOCK: <problem>: a human decides`, or `no independent merge verdict: a human clicks merge`.

## 5. Work that lies outside a task

**Never run anything against a shared environment.** Tests, migrations, scripts, seed and backfill jobs, flag flips and infrastructure commands run only against a local or throwaway environment that this task created: a local database, a container, an emulator, a mocked backend. A staging, preview, shared development or production environment is never a target, even when credentials for it are present on the machine and even when it is the only way to get evidence. If a command's target is not clearly local (a connection string, a kube context, a cloud profile, a `--remote` flag), do not run it.

A single task cannot prove everything a large product needs. The work below belongs to people and to the operations system. Do not pretend to have done it; when the change needs it, write **the exact work to do** in the report's "Open gaps / not verified" section:

- deploying; running a migration or backfill on a shared or production database; turning a feature flag or remote config on or off in a shared or production environment; applying infrastructure changes;
- load testing on a production-like environment; capacity estimates;
- setting alert thresholds and service-level objectives;
- releasing to a fraction of users and watching the measurements meanwhile;
- penetration testing; legal and privacy review;
- incident handling and on-call.

An AC that **demands** one of these is `needs_human:` for that AC.

**The watch after merge.** When any of `OBS`, `ROLLOUT`, `MONEY`, `PERF`, `RELY` or a promoted `DATA` is active, hand the watch over with `needs_human: post-merge watch of <signals> for <duration> — abort when <metric> <threshold>`: the signals are the changed path's error rate and alerts (`OBS`), the rollout's health measures (`ROLLOUT`), the `slo:` metric of an active `PERF` or `RELY` (§2, "The production signal"), failed or doubled charges and balance mismatches (`MONEY`), and the migration's errors, lock waits and replica lag (`DATA`); the threshold is the one of `abort when:`; the duration is the soak time the repo or its runbook states, else 24 hours. `done_check.py` requires this line whenever the receipt shows any of these areas. It does not hold the report at `NOT DONE`, it is always a merge blocker, and the report lists it with its id in section 7. The human who kept the watch closes it with `unblocked: N<k> — approved by <human>`.
