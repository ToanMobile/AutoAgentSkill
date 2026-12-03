# Mobile app — store compliance

Use this when the repo has an Android or iOS project and the diff touches `AndroidManifest.xml`, SDK levels in Gradle, `Info.plist`, `project.pbxproj`, `PrivacyInfo.xcprivacy`, Expo's `app.json`, permissions, sign-in, purchases or account code. A repo with no mobile app skips this and records `store: not applicable`.

There are two layers. The gate (step 5) catches what static reading can establish with certainty. The rest you judge yourself by reading the code and recording evidence. A `CLEAR` gate is necessary, not sufficient.

Uploading and submitting to a store is always human work (`SKILL.md`, Hard rules).

## 1. Working with gate findings

- Fix the **cause in the source file**. Do not edit a generated file, do not turn the scan off, do not lower the minimum `targetSdk` to get through.
- Gate again after every fix; the report states the status before and after.
- A finding you believe is wrong: put it in the report with file and line. Never drop it silently.
- **`unresolved` items** are values static reading cannot see (a Gradle variable, `$(VAR)` in a plist, `app.config.js`). Find the real value yourself in the build output or the merged manifest, then judge it by the same rule. Until it is resolved it still costs mechanical-score points.
- **What step 5 can and cannot know.** Step 5 runs before the gate's build (step 7) and reads the **tracked source files** only. It sees what the repo's own manifests, Gradle files, plists and sources say. It cannot see what appears only after a build: a permission, component or `exported` value that a library adds to the merged manifest, a placeholder the build fills in, a plist value that comes from a build setting, an API used inside a binary SDK. So:
  - when step 7 builds the app in this gate, run the Android rules once more on the merged manifest the build wrote (`find . -path '*/merged_manifests/*' -name AndroidManifest.xml`, newest variant of the release type) and append the command and its output to `$G/store.txt` under the heading `merged manifest:`. A finding there is a finding like any other, and it resolves the `unresolved` items it settles;
  - when the gate builds nothing, every `unresolved` item stays `unresolved — no build in this gate`, and the report's "Open gaps / not verified" section carries `store: merged manifest not checked`. Never read a `build/` directory left over from an earlier build: it belongs to another commit.
- A rule result is `[ran]` only when its detection command and output are in the gate evidence (`$G/store.txt`, `gate.md` step 5). A rule you checked only by reading is `[agent-reported]`.

## 2. Critical rules — blocking

| Code | Catches | How to fix |
|---|---|---|
| `AND-001` | `android:debuggable="true"` in the main or release manifest | Delete the attribute; the build type sets it. A debug-only tool moves to `src/debug/AndroidManifest.xml` |
| `AND-002` | A component with an `<intent-filter>` and no `android:exported` | Add it to every activity, service, receiver and provider with a filter: `true` only when another app must be able to start it (launcher, deep link, share target), otherwise `false`. An `exported` component must validate everything in the incoming intent |
| `AND-003` | `targetSdk` below what the store requires (currently 36 for new apps and updates; Wear OS and Automotive 35, TV and XR 34) | Raise it where it is defined, then **walk through the behaviour changes of every API level you crossed** and test on a device at the new level. Raising the number without testing trades one rejection for a batch of crashes. The floor moves every year: when the request or the repo memory gives a newer one, the higher number applies |
| `IOS-001` | An `NS…UsageDescription` that is empty or a placeholder | Write the purpose in the app's own terms: what is accessed and what for. Wrong: `TODO`, `Camera`. Right: "Scan the barcode on a parcel to add it to your shipping list". Fix every localisation. If the app does not use the resource, remove both the key and the code or SDK that asks for it |
| `IOS-002` | Use of a required-reason API with no `PrivacyInfo.xcprivacy` | Add the manifest to the app target and declare each category under `NSPrivacyAccessedAPITypes` with the reason code that matches the real use. Take the code from Apple's current list; do not invent one, and do not take the first one that compiles |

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

**Detection commands.** Run them from the root of the task worktree and save command and output to `$G/store.txt`. No output for a rule means no finding from static reading; a value hidden behind a variable is `unresolved`.

Every command is a `git grep`: it reads the **tracked** files of this commit and nothing else. Build output (`build/`, `.gradle/`, `DerivedData/`), installed packages (`node_modules/`, an untracked `Pods/`) and files left by an earlier build are never scanned, so a stale merged manifest cannot produce or hide a finding. The gate's tree is clean (the pre-check and step 9), so tracked files are the whole change.

```sh
# AND-001, AND-103, AND-101 — skip src/debug/
git grep -n -E 'android:(debuggable|allowBackup|usesCleartextTraffic)="true"' -- ':(glob)**/AndroidManifest.xml' ':(exclude,glob)**/src/debug/**'
# AND-002 — components that have an intent-filter: each must carry android:exported
git grep -n -E '<(activity|activity-alias|service|receiver|provider)([[:space:]]|>|$)|android:exported|<intent-filter' -- ':(glob)**/AndroidManifest.xml'
# AND-003
git grep -n -E 'targetSdk(Version)?[[:space:]]*[=(]?[[:space:]]*[0-9A-Za-z_.]+' -- ':(glob)**/*.gradle' ':(glob)**/*.gradle.kts' ':(glob)**/libs.versions.toml' ':(glob)**/app.json'
# AND-102
git grep -n -E 'READ_SMS|READ_CALL_LOG|MANAGE_EXTERNAL_STORAGE|REQUEST_INSTALL_PACKAGES|QUERY_ALL_PACKAGES|ACCESS_BACKGROUND_LOCATION' -- ':(glob)**/AndroidManifest.xml'
# IOS-001, IOS-102 — every usage-description key and the string on the next line
git grep -n -A1 -E 'NS[A-Za-z]+UsageDescription' -- ':(glob)**/Info.plist' ':(glob)**/*.strings' ':(glob)**/*.xcstrings' ':(glob)**/app.json'
# IOS-002, IOS-101 — required-reason APIs in use (candidates), then the privacy manifests that exist
git grep -n -E 'UserDefaults|[cC]reationDate|[mM]odificationDate|getattrlist|(^|[^A-Za-z0-9_])[fl]?stat(at)?[[:space:]]*\(|systemUptime|mach_absolute_time|[vV]olume(AvailableCapacity|TotalCapacity)|systemFreeSize|systemSize|NSFileSystem(Free)?Size|(^|[^A-Za-z0-9_])f?statv?fs[[:space:]]*\(|activeInputModes' -- '*.swift' '*.m' '*.mm' '*.h' '*.c' '*.cpp' '*.kt'
git ls-files | grep 'PrivacyInfo.xcprivacy'
```

`git grep` exits 1 when nothing matches: that is "no finding", not an error. The `IOS-002` line lists **candidates**: `creationDate` on your own model object is not a file timestamp. For each hit, read the line and decide whether it is the API of the table (a file attribute, a URL resource value, a C call); record the hits you set aside and why in `$G/store.txt`. A hit you cannot decide counts as a use. A third-party SDK that ships as a binary is not covered by this scan: its own privacy manifest is the SDK vendor's, and whether it has one is listed under `unresolved`.

## 3. Warn rules — not blocking, but each needs a recorded decision

| Code | Catches | What to do |
|---|---|---|
| `AND-101` | `usesCleartextTraffic="true"` with no `networkSecurityConfig` | Use HTTPS. When one host truly needs HTTP, allow only that host in the network security config |
| `AND-102` | A sensitive permission: `READ_SMS`, `READ_CALL_LOG`, `MANAGE_EXTERNAL_STORAGE`, `REQUEST_INSTALL_PACKAGES`, `QUERY_ALL_PACKAGES`, `ACCESS_BACKGROUND_LOCATION` | Prefer the narrower alternative (SMS Retriever, the photo picker, `<queries>`, foreground location). If it stays, the user must declare it in the Play Console: write `needs_human:`. Look at the merged manifest too, because a library can add permissions by itself |
| `AND-103` | `allowBackup="true"` | Set it to `false`, or keep it and exclude secrets with backup rules |
| `IOS-101` | A privacy manifest exists but lacks the category for an API in use | Add the category with the real reason |
| `IOS-102` | A purpose string shorter than 10 characters | Rewrite it as for `IOS-001` |

Each Warn you keep gets a `decision:` line in the journal: keep or fix, and why.

## 4. Four checks you must judge yourself

The gate cannot decide these. For each: search, read the code path, then record `applies / does not apply`, the evidence (file and line, or the screen you reached), and the conclusion. "Not found" must come with the search command you ran. Store policy changes: when a conclusion rests on an exception or a regional programme, quote the current policy text to the user instead of trusting memory.

Both reviewers answer the matching `STORE-*` question at station 5 (`review.md` §5: `STORE-ACCOUNT-DELETE`, `STORE-SIWA`, `STORE-EXT-PAY`, `STORE-PLACEHOLDER`). A confirmed violation there is a blocking P1 finding; a regional-payment question is `needs_human`, never an agent's call.

**Account deletion.** Applies when the app has sign-up, or the first sign-in creates an account.

- You need to see: a reachable entry in settings (not a hidden URL); the client call and the server endpoint that **really delete**, not merely deactivate; revocation of third-party tokens (a Sign in with Apple token must be revoked on deletion); what is retained and why.
- It fails when: the only path is "email support"; the button only signs out or deactivates; an account created in the app can only be deleted on the web.

**Sign in with Apple (iOS).** Applies when the iOS app offers Google, Facebook or a similar third-party sign-in for its primary account.

- You need to see: the provider list on the sign-in screen and in the SDK configuration; the entitlement and the Sign in with Apple button on the same screen, as prominent as the others; handling of the private relay email and of the name that is returned only on the first sign-in.
- Does not apply when the app uses only its own account system, or falls under an exception of the current guidelines; confirm the exception against the current text.

**Payments.** Applies when the app unlocks something after payment, or shows prices or plans.

- Digital goods, subscriptions and features used inside the app are sold through the store's payment system. Physical goods and services used outside the app use other means.
- You need to see: every purchase entry point and which SDK completes it; every web checkout page, payment-gateway SDK, link or wording that sends the user elsewhere to pay for digital goods; a restore-purchases button; terms and price shown before the purchase.
- External purchase links and alternative billing exist only inside regional programmes. Do not assume you qualify: report the release countries and what you found, and write `needs_human:`.

**Placeholder and unfinished content.**

- Look for: `lorem ipsum`, `TODO`, `Coming soon`, sample data in release screens and strings; the template's default icon, splash and app name; dead buttons, empty screens; 404 links; a debug menu, test accounts or staging endpoints reachable in the release build.
- An app that requires sign-in needs a demo account for the store reviewer. Report whether one exists; never commit its password.

## 5. In the report

End the "New-bug risk" section with a short table: store status before and after; each rule code fixed (file, line); each Warn and the decision; each `unresolved` value and how it was resolved; the four judgement checks with conclusion and evidence. Mark each row `[ran]` or `[agent-reported]`.

Work that needs a human is listed separately under "Needs a human": console declarations, the demo account, regional payment decisions.
