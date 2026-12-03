# Mobile app — store compliance

Use this when the repo has an Android or iOS project and the diff touches `AndroidManifest.xml`, SDK levels in Gradle, `Info.plist`, `project.pbxproj`, `PrivacyInfo.xcprivacy`, Expo's `app.json`, permissions, sign-in, purchases or account code. A repo with no mobile app skips this and records `store: not applicable`.

There are two layers. The gate (step 5) catches what static reading can establish with certainty. The rest you judge yourself by reading the code and recording evidence. A `CLEAR` gate is necessary, not sufficient.

Uploading and submitting to a store is always human work (`SKILL.md`, Hard rules).

## 1. Working with gate findings

- Fix the **cause in the source file**. Do not edit a generated file, do not turn the scan off, do not lower the minimum `targetSdk` to get through.
- Gate again after every fix; the report states the status before and after.
- A finding you believe is wrong: put it in the report with file and line. Never drop it silently.
- **`unresolved` items** are values static reading cannot see (a Gradle variable, `$(VAR)` in a plist, `app.config.js`). Find the real value yourself in the build output or the merged manifest, then judge it by the same rule. Until it is resolved it still costs mechanical-score points.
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
| `fileModificationDate`, `contentModificationDateKey`, `creationDateKey` | `NSPrivacyAccessedAPICategoryFileTimestamp` |
| `systemUptime`, `mach_absolute_time` | `NSPrivacyAccessedAPICategorySystemBootTime` |
| `volumeAvailableCapacity…`, `systemFreeSize` | `NSPrivacyAccessedAPICategoryDiskSpace` |
| `activeInputModes` | `NSPrivacyAccessedAPICategoryActiveKeyboards` |

Kotlin Multiplatform counts too: code under `src/iosMain/` (and `appleMain`, `iosArm64Main`…) calls the same APIs through `platform.*`.

**Detection commands.** Run them from the repo root and save command and output to `$G/store.txt`. No output for a rule means no finding from static reading; a value hidden behind a variable is `unresolved`.

```sh
# AND-001, AND-103, AND-101 — skip src/debug/
grep -rnE 'android:(debuggable|allowBackup|usesCleartextTraffic)="true"' --include=AndroidManifest.xml . | grep -v '/src/debug/'
# AND-002 — components that have an intent-filter: each must carry android:exported
grep -rnE '<(activity|activity-alias|service|receiver|provider)\b|android:exported|<intent-filter' --include=AndroidManifest.xml .
# AND-003
grep -rnE 'targetSdk(Version)?\s*[=(]?\s*[0-9A-Za-z_.]+' --include='*.gradle' --include='*.gradle.kts' --include='libs.versions.toml' --include='app.json' .
# AND-102
grep -rnE 'READ_SMS|READ_CALL_LOG|MANAGE_EXTERNAL_STORAGE|REQUEST_INSTALL_PACKAGES|QUERY_ALL_PACKAGES|ACCESS_BACKGROUND_LOCATION' --include=AndroidManifest.xml .
# IOS-001, IOS-102 — every usage-description key and the string on the next line
grep -rnE -A1 'NS[A-Za-z]+UsageDescription' --include=Info.plist --include='*.strings' --include=app.json .
# IOS-002, IOS-101 — required-reason APIs in use, then the privacy manifests that exist
grep -rnE 'UserDefaults|fileModificationDate|contentModificationDateKey|creationDateKey|systemUptime|mach_absolute_time|volumeAvailableCapacity|systemFreeSize|activeInputModes' --include='*.swift' --include='*.m' --include='*.mm' --include='*.kt' .
git ls-files | grep 'PrivacyInfo.xcprivacy'
```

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
