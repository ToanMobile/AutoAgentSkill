---
name: aas
description: High-signal engineering discipline for AAS v2.1.2 across any CLI/repo. Use for root-cause implementation, Red->Green TDD, visual evidence, blind verification, and AFK inbox runs.
---

# AutoAgentSkill (`aas` v2.1.2)

1. **Isolated Worktree First:** Never edit on `main`/`master`/`release/*`. Run `aas wt new <slug>` and do all edits, tests, and commits inside `<repo>-wt/<slug>`.
2. **Concise SPEC:** If no `SPEC.md` exists, write acceptance criteria (`AC-1..AC-n`) to `/tmp/aas-spec-<slug>.md` (outside git).
3. **Behavioral Red → Green TDD:**
   - Reproduce bugs with a failing test first, then fix root cause cleanly.
   - For behavioral prod edits (exempt docs/refactor-only), add ≥1 negative/fault-injection test covering the riskiest branch (I/O error, path/type mismatch, empty/malformed input, held lock, or repeated call).
   - Never skip tests (`.only`, `fit`, `pytest.skip`, `@Disabled`, `[Ignore`), add tautologies, or edit `protected_paths`.
4. **Visual Evidence (UI changes):**
   - Capture real success-state screenshots (mask secrets):
     - Android/iOS: `aas snap /tmp/aas-evidence-<slug>/pass.png`
     - Web/Unity: save Playwright or PlayMode PNGs (`≥200×200`) into `/tmp/aas-evidence-<slug>/`.
5. **Commit & Verify Before Reporting:**
   - Commit inside the worktree (clean working tree required).
   - Run `aas verify --base <base-sha>` (add `--red` for bugfixes; `--panel` for extra audit; `--test-args "--tests=KTL_02"` for targeted FinOS suites).
   - Exit codes: `0` PASS · `1` REJECT · `2` usage/config/dirty tree · `3` `NEEDS_HUMAN_VISUAL` (inspect printed screenshots before merging).
6. **Never auto-push or auto-merge** unless the user explicitly asks.
7. **Hard Guard & AFK:** `aas hook` enforces worktree-first & safe git via Claude `PreToolUse`; `aas afk` runs overnight inbox tasks (`~/.aas/afk/inbox/*.md`) with Telegram approval.
8. **Risk-Tiered Deep Audit & Stop Rule:** Normal tasks stop at `aas verify` PASS (never default to 5 agents). High-risk work (auth, payment, eSign, daemon/bridge, release, `high_risk_paths`) runs 2–3 read-only full-file subagents over changed files + 1-hop callers, max 2 rounds: stop when 0 repro-backed P0/P1 remain; escalate to human if P0/P1 stay open after round 2.
