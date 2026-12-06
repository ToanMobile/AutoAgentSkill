# AAS v2.0.0 Threat Model & Scope Boundary

## In-Scope (Protected by Mechanical Gates)
1. **Accidental / lazy AI shortcuts (Author cheating):**
   - Skipping tests (`.only`, `fit`, `pytest.skip`, `@Disabled`, `[Ignore`, `{ skip: true`, etc.), tautology assertions, deleting assertions, or tampering with test runners / `package.json` `scripts`.
   - Modifying `protected_paths` (including `tests/test_loc_budget.py`, `THREAT_MODEL.md`, `verify.toml`), symlinks (`120000`), or gitlinks (`160000`).
   - Empty `catch`/`except`, lint suppression, hardcoded secrets (`SEC-001` on all files), prod changes without tests, broken Unity `.meta` pairs, or Android/iOS cleartext/ATS regressions.
   - Fake green tests (stale JUnit XML, Gradle `UP-TO-DATE`, Unity `total="0"`/`inconclusive`/`Failed:*`, silent exit-0 runners, compile errors masquerading as `--red`).
   - Fake/blank UI evidence screenshots or `$0` review claiming green UI without Vision (`Exit 3 NEEDS_HUMAN_VISUAL`).
   - Direct edits on `main`/`master`/`release/*` or spamming FinOS LIVE endpoints (`cooldown_sec`).
2. **Anti-Bloat Governance:**
   - Hard LoC ceilings (`<= 1,750` P1 / `<= 2,000` P2), AST statement ceilings (`<= 1,250` P1 / `<= 1,450` P2), 28-stdlib import allowlist, tracked-file allowlist, and frozen 3-stack baseline (Android, Unity, FinOS/Web — any future stack adds `+0 LoC` in core via `verify.toml`).

## Out-of-Scope (Closed Immediately — 0 LoC Patches)
- **Hostile malware running under the same macOS UID as the user** (kernel/Seatbelt SBPL hardening, local proxy MITM, HMAC receipts, SQLite tamper logs).
- Overnight AFK host isolation is achieved at the OS layer via a separate macOS user (`aas-afk`) and PR-only GitHub review (`gh pr create`), never via in-process sandbox theatre.
