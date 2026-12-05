# Mobile app — store compliance

Use this whenever the repo has a mobile app. **The gate runs `store_check.py` on every such repo, whatever the diff touches** (`gate.md` step 5), and requires its output; `store_check.py` decides which repo is one (`mobile_kind`: Flutter, Expo, Kotlin Multiplatform with an iOS source set, Android, iOS). Fixing findings and the judgement checks of §4 are this task's work when the diff touches a store surface (§1) or permissions, sign-in, purchases or account code. In scoped mode a critical finding already in the base, in a file the diff does not touch and with no store surface touched, does not block the gate: it is listed as `pre-existing critical (not this diff)`, blocks the merge and goes to a task of its own (§2, "A pre-existing critical finding"); in full mode every critical finding blocks. A repo with no mobile app skips this and records `store: not applicable`. An `app.json` is Expo only with an `"expo"` key or an `expo` dependency in `package.json`: a Heroku or web `app.json` is not a mobile app.

There are two layers. The gate (step 5) catches what static reading can establish with certainty. The rest you judge yourself by reading the code and recording evidence. A `CLEAR` gate is necessary, not sufficient.

Uploading and submitting to a store is always human work (`SKILL.md`, Hard rules).

## 1. Working with gate findings

- **Store surfaces** (`STORE_SURFACE` in `store_check.py`): `AndroidManifest.xml`, a Gradle file (`*.gradle`, `*.gradle.kts`), `gradle.properties`, a version catalog (`libs.versions.toml`), `Info.plist`, `project.pbxproj`, an `.xcconfig`, `PrivacyInfo.xcprivacy`, an `.entitlements` file, Expo's `app.json` and `app.config.*`. A diff that touches one of them owns every store finding: in scoped mode each pre-existing critical one then blocks the gate like the diff's own.
- Fix the **cause in the source file**. Do not edit a generated file, do not turn the scan off, do not lower the minimum `targetSdk` to get through.
- Gate again after every fix; the report states the status before and after.
- A finding you believe is wrong: put it in the report with file and line. Never drop it silently.
- **`unresolved` items** are values static reading cannot see (a Gradle variable, `$(VAR)` in a plist, a value `app.config.js` computes instead of writing it as a quoted literal). Find the real value yourself in the build output or the merged manifest, then judge it by the same rule. Until it is resolved it still costs mechanical-score points.
- **What step 5 can and cannot know.** Step 5 runs before the gate's build (step 7) and reads the **tracked source files** only. It sees what the repo's own manifests, Gradle files, plists and sources say. It cannot see what appears only after a build: a permission, component or `exported` value that a library adds to the merged manifest, a placeholder the build fills in, a plist value that comes from a build setting, an API used inside a binary SDK. So:
  - when step 7 builds the app in this gate, run `store_check.py` once more, with step 5's own flags, on the merged manifest the build wrote (`<file>`: `find . -path '*/merged_manifests/*' -name AndroidManifest.xml`, newest variant of the release type), and append the run with its `exit` line:

    ```sh
    { echo 'merged manifest:'; echo '$ store_check.py --repo . --scoped-base <base sha> --merged-manifest <file>'; python3 "$SKILL/scripts/store_check.py" --repo . --scoped-base "$BASE" --merged-manifest "<file>"; echo "exit $?"; } >> "$G/store.txt" 2>&1     # full mode: no --scoped-base
    ```

    This run reports the merged manifest's findings only and counts none of the tracked files' (the first run of step 5 did), so the receipt, which appends its summary, counts nothing twice. A finding in the merged manifest is a finding like any other, and it resolves the `unresolved` items it settles. A critical one is marked `[pre-existing: same as a tracked line]` when it is the very finding of a tracked manifest line the diff does not add; it still counts and blocks. A warn or unresolved finding that a tracked manifest already has is printed with `[same as a tracked line <path>:<line>]` and not counted again; a critical one is always counted;
  - when the gate builds nothing, every `unresolved` item stays `unresolved — no build in this gate`, and the report's "Open gaps / not verified" section carries `store: merged manifest not checked`. Never read a `build/` directory left over from an earlier build: it belongs to another commit.
- A rule result is `[ran]` only when `store_check.py`'s command and output are in the gate evidence (`$G/store.txt`, `gate.md` step 5). A rule you checked only by reading is `[agent-reported]`.

## 2. Critical rules — blocking

| Code | Catches | How to fix |
|---|---|---|
| `AND-001` | `android:debuggable="true"` in the main or release manifest | Delete the attribute; the build type sets it. A debug-only tool moves to `src/debug/AndroidManifest.xml` |
| `AND-002` | A component with an `<intent-filter>` and no `android:exported` | Add it to every activity, service, receiver and provider with a filter: `true` only when another app must be able to start it (launcher, deep link, share target), otherwise `false`. An `exported` component must validate everything in the incoming intent |
| `AND-003` | `targetSdk` below the floor (a Gradle file, `gradle.properties`, a version catalog, Expo's `app.json` or `app.config.*`): the key `android_target_sdk_floor: <n>` of `.aas/config`, which the user keeps current, else the dated default of `store_check.py` (36 for phone apps, as read on 2026-12-03; Google Play then asked 35 for Wear OS and Automotive and 34 for TV and XR, so a repo of those sets the key). The output's `floor:` line names the source | Raise it where it is defined, then **walk through the behaviour changes of every API level you crossed** and test on a device at the new level. Raising the number without testing trades one rejection for a batch of crashes. The floor moves every year: when the request or the repo memory names a higher one than the output's `floor:` line, the higher number applies; tell the user to update the key |
| `IOS-001` | An `NS…UsageDescription` that is empty or a placeholder (an `Info.plist`, a `.strings` file, a build setting, Expo's `app.json` or `app.config.*`) | Write the purpose in the app's own terms: what is accessed and what for. Wrong: `TODO`, `Camera`. Right: "Scan the barcode on a parcel to add it to your shipping list". Fix every localisation. If the app does not use the resource, remove both the key and the code or SDK that asks for it |
| `IOS-003` | A third-party binary SDK with no privacy manifest of its own: a tracked `.xcframework` (any slice holding a framework or library) or `.framework` with no `PrivacyInfo.xcprivacy` inside it, a static library (`.a`) with none beside it or in a `.bundle` beside it, a `Package.swift` `.binaryTarget` fetched from a URL or whose path holds no tracked file, a podspec's `vendored_frameworks` / `vendored_libraries` that match no tracked file (the binary comes at `pod install`). Test and build directories are skipped | Update the SDK to a release that ships its privacy manifest (Apple rejects listed SDKs without one), or replace it. When the binary does carry one that the repo cannot show (a URL target, a pod fetched at install), a human checks it: `needs_human: set aside IOS-003 at <path>:<line> — <why>`, closed in the approval form, then `--set-aside` as for `IOS-002` (below); nothing else clears it |
| `IOS-002` | Use of a required-reason API with no `PrivacyInfo.xcprivacy` of the app target | Add the manifest to the app target and declare each category under `NSPrivacyAccessedAPITypes` with the reason code that matches the real use. Take the code from Apple's current list; do not invent one, and do not take the first one that compiles |

API categories for `IOS-002`:

| API seen in the code | Category |
|---|---|
| `UserDefaults`, `NSUserDefaults` | `NSPrivacyAccessedAPICategoryUserDefaults` |
| `creationDate`, `modificationDate`, `fileModificationDate`, `contentModificationDateKey`, `creationDateKey`, `getattrlist`, `getattrlistbulk`, `fgetattrlist`, `getattrlistat`, `stat`, `fstat`, `fstatat`, `lstat` | `NSPrivacyAccessedAPICategoryFileTimestamp` |
| `systemUptime`, `mach_absolute_time` | `NSPrivacyAccessedAPICategorySystemBootTime` |
| `volumeAvailableCapacityKey`, `volumeAvailableCapacityForImportantUsageKey`, `volumeAvailableCapacityForOpportunisticUsageKey`, `volumeTotalCapacityKey`, `systemFreeSize`, `systemSize`, `statfs`, `statvfs`, `fstatfs`, `fstatvfs`, `getattrlist`, `fgetattrlist`, `getattrlistat` | `NSPrivacyAccessedAPICategoryDiskSpace` |
| `activeInputModes` | `NSPrivacyAccessedAPICategoryActiveKeyboards` |

The API names are Apple's list as read on 2026-12-03 from the reference page of `NSPrivacyAccessedAPIType`. The Objective-C spellings of the same APIs count too (`NSFileCreationDate`, `NSFileModificationDate`, `NSURLContentModificationDateKey`, `NSURLCreationDateKey`, `NSFileSystemFreeSize`, `NSFileSystemSize`, `NSURLVolumeAvailableCapacityKey`…); that mapping is ours, not quoted from Apple. Apple changes the list: when a build upload or the repo memory names an API that is missing here, the newer list applies, and a name you are unsure of is checked against Apple's page, never against memory. A wrapper such as `CACurrentMediaTime` or `Date()` is not on the list as read; do not declare a reason for an API the list does not name.

Kotlin Multiplatform counts too: code under `src/iosMain/` (and `appleMain`, `iosArm64Main`…) calls the same APIs through `platform.*`.

**Detection: `store_check.py`.** Run it from the root of the task worktree and save command and output to `$G/store.txt`:

```sh
python3 "$SKILL/scripts/store_check.py" --repo . [--scoped-base <base sha>] [--set-aside "<path>:<line>=N<k>"… --journal "$ROOT/.aas/tasks/<slug>.md"]
```

It applies every rule of this section and of §3 to the **tracked** files of this commit and nothing else. Manifests and plists are **parsed**, not pattern-matched: `AndroidManifest.xml` with the XML parser (a commented-out tag is no finding, and any prefix an `xmlns` declaration binds to the Android namespace counts; a DTD entity declaration is refused), `Info.plist` and `PrivacyInfo.xcprivacy` with `plistlib`, XML or binary. A file that does not parse is `AND-000` or `IOS-000` `unresolved` and is then read by pattern with its comments left out, never skipped. A privacy manifest counts only when it is the **app target's**: in the directory of an application's `Info.plist` — `CFBundlePackageType` `APPL`, or no literal package type and no `NSExtension` (or `EXAppExtensionAttributes`); a widget's, an extension's or a framework's `Info.plist` is not one, nor one that does not parse — or of a tracked `INFOPLIST_FILE` a `project.pbxproj` names that is one, or the folder named after the `.xcodeproj`, or below it; never in a vendored, built or test directory (`Pods/`, `Carthage/`, `SourcePackages/`, `vendor/`, `node_modules/`, `build/`, a `.framework`, `.xcframework`, `.bundle` or `.appex`, a `*Tests/` folder). For code inside an app directory, only the manifests of that same app directory count (the innermost app directory holding each): another target's manifest never covers it. Code outside every app directory (a shared folder) is covered by any app manifest. One that does not count is printed `privacy manifest not the app target's, not counted: <path>`; a library's manifest is the library's, not the app's. Build output (`build/`, `.gradle/`, `DerivedData/`), installed packages (`node_modules/`, an untracked `Pods/`) and files left by an earlier build are never read, so a stale merged manifest cannot produce or hide a finding; the gate's tree is clean (the pre-check and step 9), so tracked files are the whole change. It prints one line per finding (`<CODE> critical|warn|unresolved <path>:<line> <text>`), then the line the receipt copies, `store: <c> critical · <w> warn[ (<p> pre-existing)] · unresolved: <u>[ · pre-existing critical (not this diff): <ids>]`, and exits 2 on a critical finding that blocks (or bad input), 0 otherwise. A value behind a variable is `unresolved`. `--scoped-base` calls a critical finding on a line the diff does not add (for `IOS-003`, in a bundle or library the diff does not touch) pre-existing. It blocks, marked `[pre-existing]` and counted in `<c>` and `(<p> pre-existing)`, when the diff touches its file or any store surface (§1); otherwise it is marked `[pre-existing, not this diff]`, is not counted, and its id (`<CODE> <path>:<line>`, ids joined by `, `) is listed in the summary's last part. The touched files are those `git diff --name-only --no-renames <base> HEAD` lists, plus each `--changed <path>` and each line of `--diff-paths <file>`. `--json <file>` writes the findings with `pre_existing`, `file_touched`, `touched` (its file or a store surface) and `blocks`. Without `--scoped-base` (full mode) every critical finding blocks. The diff is read with `core.quotePath=false` and file headers told apart from hunk lines (`static_check.py`'s parser), so an unusual path cannot hide an added line.

**A pre-existing critical finding** is a store rejection waiting in the base, whoever wrote it. Never fix it silently in this task: the file is not in the plan.

- **Not this diff** (scoped mode; it is in a file the diff does not touch and the diff touches no store surface): the gate does not block on it. The receipt prints `store: pre-existing critical (not this diff): <ids>`; `done_check.py` makes it a merge blocker, so the task is never auto-merged while it stands; write one `needs_human: fix pre-existing store issue <id> in its own task` line per id (`<id>` as the summary prints it, `<CODE> <path>:<line>`). This task goes on to its PR.
- **Touched** (the diff touches its file or a store surface), or **full mode**: it blocks the gate. Either the user widens the task to fix it (a `steer:` line, then the plan takes the file, `plan.md` §7), or it is fixed in a separate task merged into the base first, after which this task rebases and gates again. Until one of the two is chosen, write `needs_human: store <CODE> at <path>:<line> is pre-existing — fix it in a separate task first, or widen this task to fix it`; the task is `blocked`, reason `needs_human`.

The `IOS-002` hits are **candidates**: `creationDate` on your own model object is not a file timestamp. For each hit, read the line and decide whether it is the API of the table (a file attribute, a URL resource value, a C call). One you judge is not goes to a human: write `needs_human: set aside IOS-002 at <path>:<line> — <why>`; once the user approves it, closed in the approval form `unblocked: N<k> — approved by <human>` (`SKILL.md`, journal table; any other wording is the user's words and part of the request), pass `--set-aside "<path>:<line>=N<k>"` with `--journal`, and the output prints `IOS-002 set-aside <path>:<line> (N<k>)` for the reviewers. The script reads the journal with the skill's one journal reader (`_journal.py`: an entry opens only at the start of a line, so a continuation line forges nothing) and takes an `unblocked:` entry as closing only when the whole entry is that approval form (`build_prompt.is_approval`); it refuses (exit 2) an id that is not such a closed line naming that code and place. Until then, and for a hit you cannot decide, it counts as a use. The code scan reads code only: comments and string literals are blanked first (`static_check.code_only`, a `/* … */` comment over several lines included), and test files (`_paths.is_test`: a test directory, `*Tests.swift`, `*Spec.swift` …) are skipped, since they do not ship. **An API named in a string** — a string literal whose whole text is a name of the table above or its Objective-C spelling (`"NSFileCreationDate"` as a dictionary key, `NSClassFromString("NSUserDefaults")`, `dlsym(…, "mach_absolute_time")`) — is printed `IOS-002 unresolved <path>:<line> "<name>" in a string (<category>)` when no manifest of the app target declares that category: it costs points like any `unresolved` item, and the reviewers judge it under `STORE-IOS-002` (§4). It is set aside the same way as a code hit. A name assembled at run time from pieces is still not seen: read such code yourself. Kotlin is scanned only under the iOS source sets named above. The code scan does not read inside a third-party binary SDK: whether the SDK carries its own privacy manifest is `IOS-003` (§2), critical until the SDK ships one the repo shows or a human sets it aside.

## 3. Warn rules — not blocking, but each needs a recorded decision

| Code | Catches | What to do |
|---|---|---|
| `AND-101` | `usesCleartextTraffic="true"` with no `networkSecurityConfig` | Use HTTPS. When one host truly needs HTTP, allow only that host in the network security config |
| `AND-102` | A sensitive permission: `READ_SMS`, `READ_CALL_LOG`, `MANAGE_EXTERNAL_STORAGE`, `REQUEST_INSTALL_PACKAGES`, `QUERY_ALL_PACKAGES`, `ACCESS_BACKGROUND_LOCATION` | Prefer the narrower alternative (SMS Retriever, the photo picker, `<queries>`, foreground location). If it stays, the user must declare it in the Play Console: write `needs_human:`. Look at the merged manifest too, because a library can add permissions by itself |
| `AND-103` | `allowBackup="true"` | Set it to `false`, or keep it and exclude secrets with backup rules |
| `IOS-101` | A privacy manifest exists but lacks the category for an API in use | Add the category with the real reason |
| `IOS-102` | A purpose string shorter than 10 characters | Rewrite it as for `IOS-001` |

Each Warn you keep gets a `decision:` line in the journal: keep or fix, and why.

## 4. Checks you must judge yourself

The gate cannot decide these. For each: search, read the code path, then record `applies / does not apply`, the evidence (file and line, or the screen you reached), and the conclusion. "Not found" must come with the search command you ran. Store policy changes: when a conclusion rests on an exception or a regional programme, quote the current policy text to the user instead of trusting memory.

<!-- rules:store-items -->
Both reviewers answer the matching `STORE-*` question at station 5 (`review.md` §5: `STORE-ACCOUNT-DELETE`, `STORE-SIWA`, `STORE-EXT-PAY`, `STORE-PLACEHOLDER`, `STORE-IOS-002`, `STORE-DEMO`). A confirmed violation there is a blocking P1 finding; a regional-payment question and a missing demo account are `needs_human`, never an agent's call.

**Account deletion.** Applies when the app has sign-up, or the first sign-in creates an account.

- You need to see: a reachable entry in settings (not a hidden URL); the client call and the server endpoint that **really delete**, not merely deactivate; revocation of third-party tokens (a Sign in with Apple token must be revoked on deletion); what is retained and why.
- It fails when: the only path is "email support"; the button only signs out or deactivates; an account created in the app can only be deleted on the web.

**Sign in with Apple (iOS).** Applies when the iOS app offers Google, Facebook or a similar third-party sign-in for its primary account.

- You need to see: the provider list on the sign-in screen and in the SDK configuration; the entitlement and the Sign in with Apple button on the same screen, as prominent as the others; handling of the private relay email and of the name that is returned only on the first sign-in.
- Does not apply when the app uses only its own account system, or falls under an exception of the current guidelines; confirm the exception against the current text.

**Payments.** Applies when the app unlocks something after payment, or shows prices or plans.

- Digital goods, subscriptions and features used inside the app are sold through the store's payment system. Physical goods and services used outside the app use other means.
- You need to see: every purchase entry point and which SDK completes it; every web checkout page, payment-gateway SDK, link or wording that sends the user elsewhere to pay for digital goods; a restore-purchases button; terms and price shown before the purchase.
- External purchase links and alternative billing exist only inside regional programmes. Do not assume the app qualifies: a link or wording that sends the user elsewhere to pay for digital goods is a `yes` on `STORE-EXT-PAY`.

**Placeholder and unfinished content.**

- Look for: `lorem ipsum`, `TODO`, `Coming soon`, sample data in release screens and strings; the template's default icon, splash and app name; dead buttons, empty screens; 404 links; a debug menu, test accounts or staging endpoints reachable in the release build.
- An app that requires sign-in needs a demo account for the store reviewer (below).

**Required-reason APIs named in a string (`STORE-IOS-002`).** Applies to iOS code (and Kotlin under the iOS source sets) the diff adds or changes.

- You need to see: each required-reason API of the `IOS-002` table (§2) the changed code reaches, also when it names it only in a string — a dictionary key, a selector, `NSClassFromString`, `dlsym`, `value(forKey:)` — and, for each, the category declared with a reason code in the app target's own `PrivacyInfo.xcprivacy`.
- It fails (`yes`, P1) when: the diff reaches such an API, in code or through a string, and the app target's manifest does not declare its category; a library's, a widget's or another target's manifest does not count for the app's own code.

**A demo account for the store reviewer (`STORE-DEMO`).** Applies whenever the diff touches sign-in: a sign-in or sign-up screen, an authentication flow, a login call or its configuration, changed or added in any way.

- You need to see: a way for the store reviewer to get past sign-in that the diff shows — a demo mode, or the review notes the diff adds naming where the demo account is kept (never its credentials in the repo).
- It is a `yes` when the diff touches sign-in and shows no such path. A `yes` is not code to rework: providing an account is human work, so the author hands it to a human (`review.md` §8), and the task is never auto-merged until a human has provided it.

<!-- /rules:store-items -->

For a regional programme, report the release countries and write `needs_human:`. For sign-in, report whether a demo account exists. **Whenever the diff touches sign-in** in a store build (the receipt's `store:` line is not `not applicable`), write `needs_human: provide a store demo account — <app or screen>`, also when the diff shows a demo mode or review notes: only a human can see that the store console holds a working account. `done_check.py` reads the diff, not the reviewers' answer: without that line it is an item, and the merge blocker `store demo account not provided` stays until a human closes the line in the approval form, `unblocked: N<k> — approved by <human>`, after the newest `gate:` line (as the load-test line). No other closing clears it: not your own words, a resume, nor the line written as done. Never commit the account's password.

## 5. In the report

End the "New-bug risk" section with a short table: store status before and after; each rule code fixed (file, line); each Warn and the decision; each `unresolved` value and how it was resolved; each judgement check of §4 with conclusion and evidence. Mark each row `[ran]` or `[agent-reported]`.

Work that needs a human is listed separately under "Needs a human": console declarations, the demo account, regional payment decisions.
