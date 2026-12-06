---
name: aas
description: High-signal engineering discipline for AAS v2.0.0 across any CLI/repo. Use for root-cause implementation, Red->Green TDD, visual evidence, and blind verification.
---

# AutoAgentSkill (`aas` v2.0.0)

1. **Isolated Worktree First:** Never edit on `main`/`master`/`release/*`. Run `aas wt new <slug>` and do all edits, tests, and commits inside `<repo>-wt/<slug>`.
2. **Concise SPEC:** If no `SPEC.md` exists, write acceptance criteria (`AC-1..AC-n`) to `/tmp/aas-spec-<slug>.md` (outside git).
3. **Behavioral Red → Green TDD:**
   - Reproduce bugs with a failing test first, then fix root cause cleanly.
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
