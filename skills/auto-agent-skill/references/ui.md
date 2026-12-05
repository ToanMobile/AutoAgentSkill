# UI/UX — the `UI` area

Applies when the plan or the diff touches a screen, a component, a style or an interface asset (mobile, web, Unity UI). It is used in the plan (`risk_areas`), while writing (station 3), in the gate's proof (`gate.md` step 6) and in review (the `UI-*` questions).

## 1. Before the first line of UI

- **Read the repo's design system:** `DESIGN.md`, `PRODUCT.md`, `MOBILE-DESIGN.md`, token files, the theme, and the two or three existing screens closest to the work. They beat any preference of yours.
- The repo has nothing and the task adds a new screen: write the colour palette, type scale, spacing rhythm and motion curves into a design file **first**, and put that file in the plan.
- **A brand-new screen** (one that does not exist on the base), whoever designed it, gets the journal line `needs_human: design review of <screen>`: the report is `NOT DONE` until the user closes it, and the task is never auto-merged. Agents can measure a screen; they do not sign off its design.
- **Pick the surface mode**, because it decides density and emphasis:

  | Mode | Examples | Priority |
  |---|---|---|
  | Persuade | Landing page, welcome screen, pricing | One clear point of view, strong type contrast, one decisive primary button |
  | Operate | Dashboard, list, settings, form | Fast scanning, the platform's familiar patterns, clarity over decoration |
  | Read | Documentation, article, log | Comfortable line length, type rhythm, skimmable |
  | Experience | Gallery, player | Content leads, the interface frame steps back |

- **Refine or redo.** The default is to refine: keep the existing identity, fix spacing, alignment, type and edge states. Redo only when the request says so; then replace the tokens cleanly and in a single direction, never a hybrid of two.
- Infer the product intent from the repo. Do not stop to ask about colours or fonts. Do not call a paid image-generation API.
- **Work in four passes, in this order:** (1) *shape* — consider the user flow, the visual hierarchy and the information density before coding; (2) *filter* — remove needless rules and frames, quieten noisy widgets, replace vague labels; (3) *harden* — try long translated strings, long numbers, narrow frames, dark mode, keyboard only; (4) *polish* — tighten alignment, spacing rhythm and type last.

## 2. The four states of every screen

A screen that shows data must have all four states. A missing state is missing work.

| State | Must have |
|---|---|
| Loading | A skeleton that matches the real layout, not a lone spinner |
| Empty | An explanation in context, and **one** primary next action |
| Error | A cause the user can understand, and a Retry button that really works |
| With data | Formatting for real data, correct truncation and wrapping, no clipped label |

## 3. Measurable standards

**Accessibility — required**

- Text contrast of at least 4.5:1; large text at least 3:1.
- Every control has a semantic label; images have alternative text.
- A sensible focus order, a visible focus ring, usable with the keyboard alone.
- Survives text scaled to 200% without breaking or clipping.
- Meaning is never carried by colour alone (states, charts).
- Respects the operating system's reduced-motion setting.

**Text scale and direction — required when the repo ships localisation files** (any mechanism of "Interface copy" below: `res/values*/strings.xml`, `*.lproj/*.strings`, `*.xcstrings`, `*.arb`, i18n JSON or YAML, gettext catalogues). Two more measures of §5, each on every screen the diff touches and judging the components the diff touches (on the web `--scope '<the touched component's root>'`; on Android and iOS the nodes inside the touched views), not the whole app:

- `text-scale`: the `clipping` measure again with text at 200%. Web: `ui_measure.mjs clipping --zoom 2` (the page laid out as at 200% browser zoom). Android: `adb -s <serial> shell settings put system font_scale 2.0`. iOS: Dynamic Type at its largest, `xcrun simctl ui <udid> content_size accessibility-extra-extra-extra-large`. Flutter: `MediaQuery` with `textScaler: TextScaler.linear(2.0)`. Desktop: the platform's largest text setting. Passes as `clipping` does: no overflow, nothing beyond the frame or covered, no text cut off.
- `rtl`, when the app also ships a right-to-left locale (`ar`, `fa`, `he`, `ur` …, or sets Android's `supportsRtl`): the `clipping` measure again in that locale. Web: `ui_measure.mjs clipping --dir rtl --locale <that locale>`. Android: that locale, or the pseudo-locale `ar-XB`. iOS: that locale (`-AppleLanguages "(<locale>)"` in the scheme's launch arguments). Flutter: `Directionality(textDirection: TextDirection.rtl)` around the screen in a widget test. Passes as `clipping` does; the right-to-left proof image (§5) shows the mirrored layout for the reviewers.

What either measure finds outside the touched components is not this task's and is not judged (under `--scope`, the page's own overflow fails only when a scoped element lies beyond the frame, else it is printed as a note): list it under "Open gaps / not verified" with the log line. Their logs are `ui-measure-text-scale[-<screen>].log` and `ui-measure-rtl[-<screen>].log` (§5, "Labels on the numbers"), each ending with the `ui-measure:` line.

**Ergonomics — required**

- Hit targets of at least 48dp (Android), 44pt (iOS), 44px (web); at least 8px apart.
- Costly actions (send, pay, sign, approve): disabled at the first tap, show a processing state, and reject repeated taps for at least 1000 ms.
- The primary button is within thumb reach on mobile.
- The soft keyboard never covers the field being edited or the submit button. Content never slides under the notch, the system bars or outside the safe area.
- Back goes where the user expects; a bottom navigation bar has at most 5 items.

**Layout and motion**

- Reserve space for images and late-loading content so the layout does not jump (CLS below 0.1 on the web).
- Animate only `transform` and `opacity`.
- No unintended horizontal scrolling; no element overflows its container.
- Each screen has **one** visual anchor and one primary job.

**Forms and data**

- Labels are always visible; a placeholder never replaces a label.
- Errors are reported in place and everything the user typed is kept.

**Tokens, and avoiding the "machine-made" look**

<!-- rules:ui-banned -->
- Use semantic tokens (`surface`, `onSurface`, `primary`, `danger`…), never raw colours inside a component. Spacing rhythm 4/8/12/16/24/32.
- Do not use: flat grey `#808080`, the stock purple-to-blue gradient, cards nested in cards, an icon tile on every heading, emoji as interface icons, repeated card borders where type and whitespace do the job.
<!-- /rules:ui-banned -->

**Interface copy**

- Labels are short, start with a verb, and say exactly what will happen. No filler ("Welcome back").
- No placeholder text, no `localhost`, no lorem ipsum.
- **Localisation.** When the repo has a localisation mechanism (`strings.xml`, `.strings` or `.xcstrings`, ARB files, i18n JSON or YAML, gettext catalogues), every user-facing string the diff adds goes through it: a key in the resources, never a literal in a view. Add the key to every locale the app ships. A translation you cannot write with confidence is not guessed in silence: give the key the source-language text where the framework needs a value, and write one line per locale, `needs_human: translate <keys> — <locale>`. A repo with no such mechanism records `l10n: not applicable — <reason>`, with the search command that found none; that record goes into the `PROOF` block (`reviewers.md`).

**Edge cases it must survive**

- Strings 40% longer (translations), very long numbers, very long names.
- The narrowest frame the product supports; dark mode if the app has one; right-to-left if the app has it.

## 4. Per platform

- **Native mobile** (Compose, SwiftUI, Flutter, React Native): handle edge-to-edge with the system insets (`WindowInsets`, `safeAreaInsets`, `SafeArea`); avoid the keyboard; follow the platform's navigation patterns.
- **Web:** semantic HTML and landmarks; strict TypeScript, no `any` as an escape hatch; sanitise untrusted HTML and URLs; above-the-fold images have predeclared sizes to protect LCP; the console and network show no errors.
- **Unity UI:** use sprite atlases and 9-slice instead of stretched panels; press feedback (scale to 0.95); turn `raycastTarget` off on decorative elements; follow `Screen.safeArea`; every asset added, moved or renamed comes with its `.meta` file; the `.asmdef` graph has no cycle.

## 5. Capture and measure after rendering

This is the gate's proof (`gate.md` step 6) for a task with the `UI` area. Measure on the **screen as really rendered**, never by inference from the code.

<!-- rules:ui-images-required -->
**Minimum image set.** For each screen the diff touches (and, for each such screen that exists on the base, the same set again from a build of the base, each file named with `-before` before `.png`, so reviewers compare pairs):

- the with-data state;
- each loading, empty and error state that the diff adds or changes;
- on the narrowest supported frame. Web: also 1440×900 and 390×844;
- dark mode if the app has one; the keyboard open if the screen has an input; 200% text if the diff changes text layout;
- **one long-string capture** when the diff adds or changes text: the app's pseudo-locale when it has one (Android `en-XA`, an iOS scheme with a double-length or accented pseudo-language, a web pseudo-locale), otherwise the shipped locale with the longest strings, otherwise the same screen with its strings made 40% longer in a test fixture;
- **one right-to-left capture** when the app supports RTL (it ships an RTL locale, or sets `supportsRtl`): Android `ar-XB` or a shipped RTL locale, iOS a right-to-left pseudo-language or a shipped RTL locale, web `dir="rtl"` with a shipped RTL locale.
<!-- /rules:ui-images-required -->

A required state that cannot be staged in this environment gets the journal line `needs_human: capture <state> of <screen> — <why>`, the same line in the `PROOF` block, and a row in the report's "Open gaps / not verified" section. A required state with neither an image nor that line keeps the gate `BLOCKED` (`gate.md` step 6); a reason in prose does not stand in for the line. No image at all is `BLOCKED: proof required`.

**How to capture.** Use an emulator, a simulator or a headless browser first; a physical device only when it is one you are permitted to use. On Android every `adb` call names its device, `adb -s <serial>`: the one `gate.md` step 6 allows. Save every image in the evidence directory as `$EV/proof/ui-<screen>-<state>-<viewport>.png`, `<state>` one of `with-data`, `loading`, `empty`, `error`. `<screen>` is the file-safe key of the screen's name as the plan's `UI` entry lists it in `screens`: every run of characters other than letters, digits, `_` and `.` (`[\w.]`) becomes one `-`, with none at either end (`Settings/Profile` → `Settings-Profile`, `Sign in (modal)` → `Sign-in-modal`); the gate compares keys without regard to case. The same key names the per-screen measure logs (`ui-measure-<item>-<screen>.log`, §5) (the base build's twin ends in `-before.png`; the gate finds the required states by these names; the proof directory of `gate.md` step 6) and record its sha256 (`python3 -c 'import hashlib, sys; [print(hashlib.sha256(open(p, "rb").read()).hexdigest(), p) for p in sys.argv[1:]]' <files>`). The base build for the `-before` images runs in a temporary worktree of the base, never in your task worktree.

**Text rendering.** Beside each image save the same screen as text, `$EV/proof/ui-<screen>-<state>-<viewport>.txt`, captured in the same run: web, the ARIA snapshot (row `labels` below) followed by the name and box of every visible interactive element (the `{"target": …, "box": …}` lines `ui_measure.mjs hit-targets` prints); Android, the `uiautomator dump` of that state; iOS, `XCUIApplication().debugDescription` from an existing XCUITest. A platform with none (Unity) writes `text rendering: none — <platform>` in the file. It is sent to a reviewer whose preflight says `images=no` (`reviewers.md`), so the layout items are still reviewed independently, and `check_review.py` checks each reviewer's quoted visible text against it. An image with no rendering beside it counts as not viewed.

| Platform | Capture command |
|---|---|
| Web | The repo's own browser runner (Playwright, Cypress, Puppeteer): `page.setViewportSize(...)`, then `page.screenshot({path, fullPage: true})`; dark mode with `colorScheme: 'dark'` |
| Android | `adb -s <serial> exec-out screencap -p > "$EV/proof/ui-<…>.png"`; dark mode `adb -s <serial> shell cmd uimode night yes`; text scale `adb -s <serial> shell settings put system font_scale 2.0` |
| iOS simulator | `xcrun simctl io <udid> screenshot "$EV/proof/ui-<…>.png"`; dark mode `xcrun simctl ui <udid> appearance dark`; text scale `xcrun simctl ui <udid> content_size accessibility-extra-extra-extra-large`. `<udid>` is the simulator's UDID from `xcrun simctl list devices booted`, never `booted` (with several booted it picks any) and never a name; with an `.adb-allowlist` on the base it must be listed there (`gate.md` step 6, which blocks any other form) |
| Unity | An existing PlayMode test or editor method that calls `ScreenCapture.CaptureScreenshot`, run in batch mode; one heavy run at a time |

Put back every device setting you changed (night mode, font scale, appearance) before the station ends.

**Maestro flows (`.maestro/`).** Two phases, never mixed:

- **Writing a flow:** `maestro --device <id> mcp` or `callstack/agent-device` may drive a device the allowlist allows (`gate.md` step 6) to explore the screens; save what works as `.maestro/<flow>.yaml`.
- **At the gate and in CI:** only the saved flow runs, with the command of `gate.md` step 7. That run has no LLM in it (no `--analyze`, no `--api-key`, no `cloud`) and no key under `--clean-env`. The flow only brings the app to each state; the images and the measures still come from the commands of these tables.

Robolectric with Roborazzi (Compose on the JVM) is welcome for fast layout and snapshot tests. It does not replace the on-device images: Canvas, PDF and WebView screens above all need a real render on an emulator or through a Maestro flow.

**Every measure ends the same way.** The command or script of each item prints what failed, then, as its last line, `ui-measure: pass 0` or `ui-measure: fail <n>` (`<n>` the failing elements or pairs), and exits non-zero on `fail`. A tool that prints no such line (an axe run, an XCUITest audit, a `uiautomator dump`) is followed by a script that reads its output and prints the line. `gate_receipt.py` reads it from each `ui-measure-*.log`: `fail` or no line is `BLOCKED`.

**The web measures: `scripts/ui_measure.mjs`.** The skill ships them as one self-contained module with no dependency of its own: it drives the repo's own Playwright, never one it installs or fetches. Use it as it is; never copy its code into the repo or rewrite a measure inline. Run it through the gate's run command (`gate.md` step 6, its `ui-measure` run line), so its log is `[ran]`, in one of two ways:

```sh
# a screen reachable by URL (the app served by the repo's own dev or preview command); Playwright is found in the repo
node "$SKILL/scripts/ui_measure.mjs" <contrast|hit-targets|keyboard|clipping> --url <url> \
  [--viewport 390x844] [--color-scheme dark] [--zoom 2] [--dir rtl --locale <locale>] \
  [--scope '<css selector>'] [--wait-for '<css selector>'] [--settle <ms>]
```

```js
// a state only the repo's own test can reach (signed in, a dialog open): inside that test, on its page
import { measure } from '<the absolute path of $SKILL>/scripts/ui_measure.mjs';
const failing = await measure(page, 'keyboard', { exitCode: false });   // prints the lines, the `ui-measure:` line last
expect(failing).toEqual([]);
```

The command line prints one header line (`ui_measure: <item> url=… viewport=… zoom=… …`), then the measure's lines, and exits 0 on `pass 0`, 1 on `fail`, and 2 with no `ui-measure:` line when it cannot measure (no Playwright in the repo, a page that does not load, a bad argument): then the gate has no line (`BLOCKED`), so save that attempt as `ui-measure-<item>-unavailable.log` ("Labels on the numbers" below). `--scope` judges only the elements inside what the selector matches (the page-wide parts — horizontal overflow, the whole tab cycle, reduced motion — stay page-wide), and a selector that matches nothing fails; it is for the `text-scale` and `rtl` measures of §3, while the five required measures judge the whole screen. What each item measures is set out below the table.

**What to measure.** Use the tools the repo already has (Playwright, Cypress, Maestro, XCUITest, Compose tests, `uiautomator dump`, Flutter tests…). Do not add a dependency only to measure, and do not fetch an unpinned tool at run time for it. The stacks of the table: web (a headless browser; an Electron or Tauri app through Playwright), Android (an emulator, `adb -s <serial>`), iOS (a simulator, an XCUITest run by `xcodebuild test`), Flutter (`flutter test`, widget or `integration_test`; images from `flutter test --update-goldens` are proof images, not measures) and native desktop (the repo's UI tests over the platform's accessibility tree; macOS: XCUITest as for iOS). On Android and iOS, `maestro --device <id> hierarchy` is another source of nodes (`bounds`, `text`, `accessibilityText`) for `clipping` and `labels`, checked like the `uiautomator dump` nodes. The first four rows and `keyboard` are the required measures of §3, with `text-scale` and `rtl` where §3 requires them; the web measures and the static token check are specified below the table.

| Item | Measuring command | Passes when |
|---|---|---|
| `clipping`: horizontal overflow, clipping, covering | Web: `ui_measure.mjs clipping`: the page's horizontal overflow, and each visible interactive element against the viewport and whatever covers it (the notch inset, the keyboard, sticky bars). Android: `adb -s <serial> shell uiautomator dump /sdcard/ui.xml && adb -s <serial> pull /sdcard/ui.xml "$EV/"`, each node's `bounds` against `wm size`, the system bars and the keyboard. iOS: `performAccessibilityAudit(for: .textClipped)` and `element.frame` against the window. Flutter: no overflow exception (`tester.takeException()`) at the narrowest `tester.view.physicalSize`. Desktop: element frames against the window at its smallest supported size | Overflow is 0; no node beyond the frame; no interactive element is clipped or covered |
| `hit-targets`: size and spacing | Web: `ui_measure.mjs hit-targets`, which measures **visible** elements only (links inside running text excepted, WCAG 2.5.8) and reports both the targets under the size threshold and the pairs closer than 8 px. Android: `bounds` of every `clickable="true"` node in the `uiautomator dump` that is displayed (non-empty bounds, inside the screen), converted with `dp = px × 160 / density` (`adb -s <serial> shell wm density`); the gap between two nodes is computed from the same bounds. iOS: `performAccessibilityAudit(for: .hitRegion)`, or `element.frame` of each hittable element. Flutter: `meetsGuideline(androidTapTargetGuideline)` and `iOSTapTargetGuideline`. Desktop: element frames from the accessibility tree | Both lists are empty; thresholds of §3 (size, and 8 px apart) |
| `contrast` | Web: axe-core's `color-contrast` rule first, in whatever form the repo already has (`@axe-core/playwright`: `new AxeBuilder({ page }).withRules(['color-contrast']).analyze()`; `axe-core` injected with `page.addScriptTag`; `cypress-axe`, `jest-axe`), since it reads the stacking and the backgrounds as the browser paints them; only without it, `ui_measure.mjs contrast`, which composites opacity groups back to front. iOS: `performAccessibilityAudit(for: .contrast)`. Flutter: `meetsGuideline(textContrastGuideline)`. Android and desktop: the same formula on the token values the screen resolves to, read from the theme at run time (Android: or the Accessibility Test Framework's contrast check in an Espresso or Compose test) | Thresholds of §3 |
| `labels`: semantic labels | Web: the accessibility tree as an ARIA snapshot (Playwright: `await page.locator('body').ariaSnapshot()`; the older `page.accessibility.snapshot()` is gone from current Playwright, so do not call it) or axe rules `label`, `button-name`, `image-alt`, `link-name`. Use the call the repo's installed version offers; do not upgrade the runner to measure. Android: nodes in the `uiautomator dump` that are `clickable="true"` with empty `text` and `content-desc`. iOS: `performAccessibilityAudit(for: .sufficientElementDescription)`, or the `label` of each element. Flutter: `meetsGuideline(labeledTapTargetGuideline)`. Desktop: the names in the accessibility tree | No interactive element without a name |
| Layout shift (web) | `page.evaluate` a `PerformanceObserver` on `layout-shift` (`buffered: true`), sum `value` of entries without `hadRecentInput`, read 5 s after load | Below 0.1 |
| `keyboard`: tab order, focus, reduced motion | Web: `ui_measure.mjs keyboard`. Android: an emulator with a hardware keyboard, `adb -s <serial> shell input keyevent KEYCODE_TAB` per step, each followed by a `uiautomator dump` and its node with `focused="true"`. iOS: an XCUITest on a simulator with a hardware keyboard, `typeKey(.tab, modifierFlags: [])` per step and the element whose `hasFocus` is true. Flutter: `tester.sendKeyEvent(LogicalKeyboardKey.tab)` per step and `FocusManager.instance.primaryFocus`. Desktop: Tab through the accessibility tree's focused element. Reduced motion, where the setting can be switched here: web `page.emulateMedia({ reducedMotion: 'reduce' })`; Flutter `MediaQueryData(disableAnimations: true)`, then `pumpAndSettle` settles at once; Android the three animation scales at 0 (`adb -s <serial> shell settings put global animator_duration_scale 0`, `transition_animation_scale`, `window_animation_scale`, put back after) with a test that asserts the screen starts no animation | Every visible interactive element is reached by Tab, focus never sticks, each focused element looks different from itself unfocused (a visible focus indicator), no positive `tabindex`; under reduced motion nothing moves (an opacity fade may stay) |
| Tokens | Computed colour, font and spacing against the design system's token values. Statically, in a repo with a design-token file (`tokens.json`, `theme.ts`, `colors.xml`, `Color+….swift`, `tailwind.config.*`), `static_check.py` rule `UI-001` lists every hex colour and `px`/`dp` literal a changed UI file adds | No drift from the tokens. Each `UI-001 warn <path>:<line>` line is a warn, never a blocker (it costs the mechanical score 2 like any static-check warn): the report's "UI measurements" table lists it, and `UI-TOKENS` judges it. A deliberate literal carries `aaf:allow(UI-001) <reason>` on its line |
| Runtime errors | Web: `page.on('console')`, `page.on('pageerror')`, `page.on('requestfailed')` collected during the run. Android: `adb -s <serial> logcat -d -t <start time> *:E` filtered to the app's package. iOS: `xcrun simctl spawn <udid> log show --last 5m --predicate 'process == "<app>"'` | No new error |

**What `ui_measure.mjs` measures on the web.**

- `hit-targets`: every visible `a`, `button`, `input`, `select`, `textarea`, `[role=button]` and `[tabindex]` element; one that is not rendered (zero size, `display: none`, `visibility: hidden`) is skipped, so a hidden input is not a small target. A link inside running text — an `<a>` laid out `inline` whose parent has text of its own beside it — is exempt from both size and spacing (WCAG 2.5.8, the inline exception) and counted on the line `inline links skipped …`. It reports every target under 44 px and every pair of targets closer than 8 px that do not contain each other (a negative gap is an overlap). Both lists must be empty: there is no pair to excuse in the report. A link styled as a button or set apart (`display: block`, `inline-block`, `flex`, alone in its parent) is a target and must meet both thresholds.
- `clipping`: the page's horizontal overflow (under `--scope`, only when an element of the scope lies beyond the frame); each visible target beyond the frame's width, or covered at its centre by another element (a sticky bar, an overlay; its own label does not count); and text cut off by its own box (overflow `hidden` or `clip` with neither an ellipsis nor a line clamp).
- `contrast`: the formula below.
- `keyboard`: the tab order and the focus indicator, then reduced motion (below).

**The contrast formula.** For each of the two colours, take the 8-bit channels `R`, `G`, `B` and linearise each one: `c = channel / 255`; if `c ≤ 0.04045` then `c / 12.92`, else `((c + 0.055) / 1.055) ^ 2.4`. Then `L = 0.2126 R + 0.7152 G + 0.0722 B` on the linearised values, and the ratio is `(L1 + 0.05) / (L2 + 0.05)` with `L1` the lighter colour. A ratio computed on raw channel values is wrong and is not evidence. A colour with alpha is first blended over the colour behind it. On the web, CSS `opacity` makes a group: the element and everything inside it are painted, then mixed with what is behind the group at that opacity. So the two colours are composited back to front, from the canvas to the element, each ancestor's background painted over what is behind it and each ancestor's group mixed in at its own opacity, the text being the last layer inside the innermost group; multiplying opacities onto every layer instead counts a nested group twice. Behind the outermost layer is the page's canvas: the background of the root element or the body when one is opaque, else the `Canvas` colour of the page's `color-scheme` (dark for a dark page), never an assumed white. The measurement log holds, per pair: both colours, the six linearised values, `L1`, `L2` and the ratio. On the web without axe, `ui_measure.mjs contrast` does it for every visible element with its own text (large text: at least 24 px, or 18.66 px and bold; an element inside a group of opacity 0 is not visible and is skipped), each pair judged on the unrounded ratio. It reads every colour through one 1×1 canvas, made once per page: the browser paints the computed colour into it and the script reads the pixel back, so any colour the browser can paint is read the same way (`rgb(0 0 0 / 50%)`, `oklch()`, `lab()`, `color(display-p3 …)`, a system colour), never parsed from its text; a colour it cannot read is a failure. It sees only the backgrounds of the element and its ancestors: one painted by another element behind it (a positioned sibling, an overlay) is not seen, another reason to prefer axe. Text over a background image or a gradient is **not measured, never a pass**: its colours say nothing of what is painted behind it, so it is listed as `contrast: not measured (drawn over <image|gradient>): "<text>"` and fails the measure as `["contrast not measured", "<text>", "(drawn over <image|gradient>)"]`, never judged on the fallback colour (the limit below).

**A limit, said plainly: contrast is never measured from pixels.** Every route above reads colours: computed styles, an audit of the accessibility tree, or the theme's tokens (Android and desktop). Text drawn over an image or a gradient, a colour a canvas, a WebView or a custom-drawn view paints, and anti-aliasing are not measured. For those the proof image is the only evidence: the reviewers judge them under `UI-VISUAL`, and the report's "Open gaps / not verified" section names each such text as `contrast: not measured (drawn over <image|gradient|canvas>)`. A web contrast run whose only failures are `contrast not measured` rows cannot be taken here: fix every other failing row first (a `contrast` or `colour not read` row is a defect, never set aside this way), then save that run's output as `$EV/ui-measure-contrast-unavailable.log` (no `ui-measure-contrast[-<screen>].log` beside it) and write `needs_human: measure contrast on <screen> — text drawn over <image|gradient>: "<text>"`. The gate then shows `contrast=unavailable`, the report stays `NOT DONE` and the change is never auto-merged until a human closes that line ("Labels on the numbers").

**The web keyboard measure** (`ui_measure.mjs keyboard`). It lists every visible, enabled, focusable element, presses Tab once more than there are of them, and prints the focused element at each step (`tab <n>: …`, or `(none)` when focus left the page). Focus moves only by the Tab key: nothing is blurred, refocused or clicked, and no attribute is written into the DOM (the targets are kept in the script's own `WeakMap`), so a popover that opens on focus behaves as it does for a keyboard user. Each focused element's look — its outline when one is drawn in a colour that is not fully transparent, the box shadows that can be seen (one of a fully transparent colour, or with no offset, blur or spread, counts as none), background and border colour, its own and its `::before` and `::after` — is compared with its look once the next Tab has taken focus away, running transitions let finish first; the alpha of each colour is read through a 1×1 canvas, as for contrast, and a colour it cannot read counts as unseen. It fails an element Tab never reaches, focus that sticks, a focused element that looks the same as unfocused (an outline colour with no outline drawn, `outline: 2px solid transparent` and a transparent or zero-size shadow are no change), one whose look could not be compared because focus never left it, and a positive `tabindex`. Then it reloads the page with reduced motion and fails every running animation or transition that moves something (`transform`, `translate`, `rotate`, `scale`, a position, `inset`, a margin, an offset; an opacity fade may stay), and puts the setting back.

A screen with no interactive element passes the tab part with nothing to reach. On a platform where neither Tab nor the reduced-motion setting can be driven here, that part is not passed in silence: save the attempt as `$EV/ui-measure-keyboard-unavailable.log` and write `needs_human: measure keyboard on <screen> — <what could not be driven>` (`gate.md` step 6).

**Android, from the `uiautomator dump`.** The dump itself prints no verdict; this script reads it for `hit-targets` or `labels` (a node counts as labelled when it or a node inside it has `text` or `content-desc`, as TalkBack reads it):

```sh
python3 - "$EV/ui.xml" "$(adb -s <serial> shell wm density | grep -o '[0-9]*$')" hit-targets <<'EOF'
import re, sys, xml.etree.ElementTree as ET
dump, density, item = sys.argv[1], int(sys.argv[2]), sys.argv[3]
box = lambda n: [int(v) for v in re.findall(r"-?\d+", n.get("bounds", ""))]
nodes = [n for n in ET.parse(dump).iter("node") if n.get("clickable") == "true" and len(box(n)) == 4
         and box(n)[2] > box(n)[0] and box(n)[3] > box(n)[1]]
dp, name = lambda px: px * 160 / density, lambda n: n.get("resource-id") or n.get("class")
fail = []
if item == "labels":
    fail = [name(n) for n in nodes if not any(m.get("text") or m.get("content-desc") for m in n.iter("node"))]
else:
    fail = [("small", name(n), dp(b[2] - b[0]), dp(b[3] - b[1])) for n in nodes for b in [box(n)]
            if dp(b[2] - b[0]) < 48 or dp(b[3] - b[1]) < 48]
    for i, a in enumerate(nodes):
        for c in nodes[i + 1:]:
            if a in c.iter("node") or c in a.iter("node"):
                continue
            x, y = box(a), box(c)
            gap = dp(max(x[0] - y[2], y[0] - x[2], x[1] - y[3], y[1] - x[3]))
            if gap < 8:
                fail.append(("close", name(a), name(c), gap))
for f in fail:
    print(f)
print("ui-measure: %s %d" % ("fail" if fail else "pass", len(fail)))
sys.exit(1 if fail else 0)
EOF
```

**Labels on the numbers — strict.**

- A measurement is `[ran]` only when its command ran during this gate through the run command of `gate.md` step 6, with its output in `$EV/ui-measure-<item>[-<screen>].log`. For the required measures of §3 `<item>` is exactly `contrast`, `labels`, `hit-targets`, `clipping` or `keyboard` (`ui-measure-contrast-cart.log`), and `text-scale` and `rtl` where §3 requires them. When the plan's `UI` entry lists two or more `screens`, each listed screen needs its own log of every item, `ui-measure-<item>-<screen>.log` with `<screen>` the screen's file-safe key (any run of characters other than `[\w.]` becomes `-`, as for the images above); with one screen listed, `ui-measure-<item>.log` serves it (`gate.md` step 6). The keyboard measure is no exception: `$EV/ui-measure-keyboard[-<screen>].log`, the tab order and reduced-motion output of `ui_measure.mjs keyboard` (or the platform's route), ending `ui-measure: pass 0` or `ui-measure: fail <n>`. An unavailable log stands for every screen of its item: `$EV/ui-measure-<item>-unavailable.log` for one item, `$EV/ui-measure-unavailable.log` for all five; a log of a measure that did run is still read beside it. `gate_receipt.py` checks each log (run_logged's `exit=0` and `env=clean` lines, written after the gate started, and the last `ui-measure:` line, which must say `pass`) and writes `ui measures: <item>=ok|…` on the receipt; `done_check.py` reads that line. The report's "Source" column names the log.
- **Nothing here can take a measure** (no browser, emulator, simulator or display on this machine, or the repo has no runner for its stack): save the failed attempt, command and output, as `$EV/ui-measure-unavailable.log` and write `needs_human: UI measures for <screen> — <reason>` (one item only: save it as `$EV/ui-measure-<item>-unavailable.log` and write `needs_human: measure <item> on <screen> — <reason>`). The gate shows `<item>=unavailable`, the review runs, the report stays `NOT DONE` and the task is never auto-merged until a human closes that line by its id (`done_check.py`). A standard of §3 outside the five is written `not measured`, with the reason.
- A value you read off an image or estimated from the code is `[agent-reported]`, never `[ran]`, and never counts as the evidence this section asks for.

Put the results in the report's "UI measurements" table: device or viewport, failing element, measured value, source, the image's sha256.

**Keep the evidence honest.** Do not crop an image to hide a defect. Do not use a blank image, an old image, or an image from another commit. Do not lower a lint threshold or switch off a layout assertion to get through.

**What automation cannot show.** A dump of the accessibility tree proves a name exists; it does not prove what a screen reader says or in what order. A manual pass with a real screen reader (TalkBack, VoiceOver, NVDA) is human work:

- when an `AC` asks for screen-reader behaviour, or the diff adds a custom interactive control (not the platform's native one), a modal or focus trap, a live region, or a custom gesture: write `needs_human: screen-reader pass on <screen> — <what to check>`, and list it in the report's "Needs a human" section;
- for every other `UI` change: name the manual screen-reader pass in "Open gaps / not verified" as a follow-up. Never report it as done.

Images are stored in the task's evidence directory. When calling reviewers, copy them into `.aas/proof/` inside each agent's checkout (`reviewers.md`).

## 6. Questions for reviewers

Ask when the receipt's `risk areas:` line names `UI`.

<!-- rules:ui-items -->
These are **blocking items**, severity P1. The evidence is `file:line` in the diff; for `UI-VISUAL` it is `image:<file name>` with a description of the faulty region.

| ID | Question |
|---|---|
| `UI-STATES` | Does a data screen in the diff lack a loading, empty or error state; does the error state lack a retry path? |
| `UI-A11Y` | Does the diff add an interactive element without a semantic label, text colour that fails contrast, meaning carried by colour alone, or a broken focus order? |
| `UI-ERGO` | Does the diff have a hit target under the threshold, a costly action without repeated-tap protection, or content that slides under the safe area or is covered by the keyboard? |
| `UI-TOKENS` | Does the diff use raw colours, fonts or spacing instead of the design system's tokens, or use a pattern from the "Do not use" list above? |
| `UI-LAYOUT` | Does the diff cause layout jumps, horizontal overflow, clipped text with long strings or narrow frames, or animate a property other than `transform` and `opacity`? |
| `UI-COPY` | Does the diff leave placeholder text, a vague label, or an error message that does not tell the user what to do? |
| `UI-L10N` | In a repo that has a localisation mechanism: does the diff add a user-facing string as a literal outside it, or add a key that is missing from a shipped locale with no `needs_human: translate <keys> — <locale>` line for that locale? (A repo with none, which the `l10n: not applicable — <reason>` record in the `PROOF` block shows: answer `no`, citing a diff line that adds the string.) |
| `UI-VISUAL` | Open each proof image: is there any overflow, clipping, overlap, misalignment, hard-to-read text, a state in the image that does not match the diff's change, or a difference from its `-before` image that the diff does not explain? |
| `UI-PROOF` | Does the image set in the `PROOF` block lack a state or viewport required by the minimum image set above, or the `-before` image of a screen that exists on the base, with no `needs_human: capture <state> of <screen> — <why>` line for it in that block; or does its measurement table label a UI number `[ran]` with no measuring log named beside it or listed on the receipt? |

<!-- /rules:ui-items -->

**`UI-VISUAL` has three answers: `yes`, `no`, `unable_to_view`.**

- A reviewer that cannot open the images answers `unable_to_view` and lists the files it could not open. It never answers `no` for an image it did not see. A reviewer whose preflight says `images=no` gets the text renderings of §5 instead and answers the other `UI-*` items from them; its `UI-VISUAL` is `unable_to_view`.
- A reviewer that answers `yes` or `no` lists every image it opened as `image:<file name>` with one line saying what that image shows (the screen, the state, one visible text). You check each line against the image.
  - **A `no`** whose description does not match the image proves nothing; that reviewer then counts as `unable_to_view` for every image. `check_review.py check` records it by itself when the quoted visible text is not in the image's text rendering (`visual_mismatch: auto — …`, `review.md` §8); an unquoted description makes the `no` inconclusive. `--visual-mismatch "<what the image shows>"` remains for a screen whose rendering is `text rendering: none` and for a mismatch you see yourself.
  - **A `yes` is never downgraded by you.** You may not turn a reported defect into `unable_to_view`, however doubtful its description looks. Ask that reviewer once more, with the image-only call of `reviewers.md` (route 2). Record its answer with `check_review.py check --images-answer` (`reviewers.md`); without that the review's own `UI-VISUAL` entry stands. If the answer is still `yes`, the finding stands and the verdict is `REWORK`; if it is now `no` with a matching description, it is a `no`.
- **When your own CLI cannot open an image**, you cannot check a description against it. Say so in the `call:` line of that review, after its fields: `— author could not open <files>`, and let the reviewers check each other: an image then counts as viewed only when **both** independent reviewers list it and their two descriptions agree on the screen, the state and one visible text. Where they disagree, ask both once more by route 2; still no agreement → the image was not viewed. With a stand-in in one seat there is nobody to cross-check, and the image was not viewed.
- An image is **viewed** when at least one independent reviewer (a different provider from the author; a stand-in does not count) gave a `yes` or `no` that lists it with a matching description.
- A `UI-VISUAL` finding cannot be rebutted by an adjudicator who did not view the image (`review.md` §10).

When a required image of §5 was viewed by **no** independent reviewer:

1. try once more with the other calling route for images that `reviewers.md` gives for that agent (a route-2 answer is recorded with `check --images-answer`, then `merge` is run again);
2. still not viewed → write `needs_human: view the proof images <files> — no independent reviewer could open them`; the report is `NOT DONE`, its "Open gaps / not verified" section carries `UI-VISUAL: images not viewed by an independent reviewer`, and the task is never auto-merged (`production.md` §4), whatever `land` says.
