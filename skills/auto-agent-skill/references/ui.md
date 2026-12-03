# UI/UX — the `UI` area

Applies when the plan or the diff touches a screen, a component, a style or an interface asset (mobile, web, Unity UI). It is used in the plan (`risk_areas`), while writing (station 3), in the gate's proof (`gate.md` step 6) and in review (the `UI-*` questions).

## 1. Before the first line of UI

- **Read the repo's design system:** `DESIGN.md`, `PRODUCT.md`, `MOBILE-DESIGN.md`, token files, the theme, and the two or three existing screens closest to the work. They beat any preference of yours.
- The repo has nothing and the task adds a new screen: write the colour palette, type scale, spacing rhythm and motion curves into a design file **first**, and put that file in the plan.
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

- Use semantic tokens (`surface`, `onSurface`, `primary`, `danger`…), never raw colours inside a component. Spacing rhythm 4/8/12/16/24/32.
- Do not use: flat grey `#808080`, the stock purple-to-blue gradient, cards nested in cards, an icon tile on every heading, emoji as interface icons, repeated card borders where type and whitespace do the job.

**Interface copy**

- Labels are short, start with a verb, and say exactly what will happen. No filler ("Welcome back").
- No placeholder text, no `localhost`, no lorem ipsum.

**Edge cases it must survive**

- Strings 40% longer (translations), very long numbers, very long names.
- The narrowest frame the product supports; dark mode if the app has one; right-to-left if the app has it.

## 4. Per platform

- **Native mobile** (Compose, SwiftUI, Flutter, React Native): handle edge-to-edge with the system insets (`WindowInsets`, `safeAreaInsets`, `SafeArea`); avoid the keyboard; follow the platform's navigation patterns.
- **Web:** semantic HTML and landmarks; strict TypeScript, no `any` as an escape hatch; sanitise untrusted HTML and URLs; above-the-fold images have predeclared sizes to protect LCP; the console and network show no errors.
- **Unity UI:** use sprite atlases and 9-slice instead of stretched panels; press feedback (scale to 0.95); turn `raycastTarget` off on decorative elements; follow `Screen.safeArea`; every asset added, moved or renamed comes with its `.meta` file; the `.asmdef` graph has no cycle.

## 5. Capture and measure after rendering

This is the gate's proof (`gate.md` step 6) for a task with the `UI` area. Measure on the **screen as really rendered**, never by inference from the code.

**Minimum image set.** For each screen the diff touches:

- the with-data state;
- each loading, empty and error state that the diff adds or changes;
- on the narrowest supported frame. Web: also 1440×900 and 390×844;
- dark mode if the app has one; the keyboard open if the screen has an input; 200% text if the diff changes text layout.

A state that cannot be staged in this environment goes into the report's "Open gaps / not verified" section with the reason. No image at all is `BLOCKED: proof required`.

**How to capture.** Use an emulator, a simulator or a headless browser first; a physical device only when it is one you are permitted to use. Save every image in the evidence directory as `$EV/proof/ui-<screen>-<state>-<viewport>.png` (the proof directory of `gate.md` step 6) and record its sha256 (`shasum -a 256`).

| Platform | Capture command |
|---|---|
| Web | The repo's own browser runner (Playwright, Cypress, Puppeteer): `page.setViewportSize(...)`, then `page.screenshot({path, fullPage: true})`; dark mode with `colorScheme: 'dark'` |
| Android | `adb exec-out screencap -p > "$EV/proof/ui-<…>.png"`; dark mode `adb shell cmd uimode night yes`; text scale `adb shell settings put system font_scale 2.0` |
| iOS simulator | `xcrun simctl io booted screenshot "$EV/proof/ui-<…>.png"`; dark mode `xcrun simctl ui booted appearance dark`; text scale `xcrun simctl ui booted content_size accessibility-extra-extra-extra-large` |
| Unity | An existing PlayMode test or editor method that calls `ScreenCapture.CaptureScreenshot`, run in batch mode; one heavy run at a time |

Put back every device setting you changed (night mode, font scale, appearance) before the station ends.

**What to measure.** Use the tools the repo already has (Playwright, Cypress, Maestro, XCUITest, Compose tests, `uiautomator dump`…). Do not add a dependency only to measure, and do not fetch an unpinned tool at run time for it.

| Item | Measuring command | Passes when |
|---|---|---|
| Horizontal overflow | Web: `page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)`. Mobile: node bounds from the interface tree against the screen width | Result is 0; no node beyond the frame |
| Clipping, covering | Bounds of labels and buttons against the screen edges, the notch, the keyboard and sticky bars: web `getBoundingClientRect()` per interactive element; Android `adb shell uiautomator dump /sdcard/ui.xml && adb pull /sdcard/ui.xml "$EV/"` and read each `bounds` | No interactive element is clipped or covered |
| Hit targets | Web: `page.$$eval('a,button,input,select,textarea,[role=button],[tabindex]', els => els.map(e => { const r = e.getBoundingClientRect(); return [e.tagName, e.textContent.trim().slice(0, 30), r.width, r.height]; }).filter(x => x[2] < 44 || x[3] < 44))`. Android: `bounds` of every `clickable="true"` node in the `uiautomator dump`, converted with `dp = px × 160 / density` (`adb shell wm density`). iOS: `element.frame` in an existing XCUITest | The list of failing elements is empty; thresholds of §3 |
| Contrast | Web: `@axe-core/playwright` when the repo already has it (`new AxeBuilder({ page }).withRules(['color-contrast']).analyze()`); otherwise read `getComputedStyle(el).color` and the effective background colour and compute the WCAG ratio `(L1 + 0.05) / (L2 + 0.05)` with `L = 0.2126 R + 0.7152 G + 0.0722 B` on linearised channels. Mobile: the same formula on the token values the screen resolves to, read from the theme at run time | Thresholds of §3 |
| Layout shift (web) | `page.evaluate` a `PerformanceObserver` on `layout-shift` (`buffered: true`), sum `value` of entries without `hadRecentInput`, read 5 s after load | Below 0.1 |
| Tokens | Computed colour, font and spacing against the design system's token values | No drift from the tokens |
| Semantic labels | Web: the accessibility tree (`page.accessibility.snapshot()` or axe rules `label`, `button-name`, `image-alt`). Android: nodes in the `uiautomator dump` that are `clickable="true"` with empty `text` and `content-desc`. iOS: XCUITest `label` of each element | No interactive element without a name |
| Runtime errors | Web: `page.on('console')`, `page.on('pageerror')`, `page.on('requestfailed')` collected during the run. Android: `adb logcat -d -t <start time> *:E` filtered to the app's package. iOS: `xcrun simctl spawn booted log show --last 5m --predicate 'process == "<app>"'` | No new error |

**Labels on the numbers — strict.**

- A measurement is `[ran]` only when the measuring command and its log are in the evidence directory (`$EV/ui-measure-<item>.log`, with the exit code in the journal). The report's "Source" column names that file.
- A standard you had no command for is written `not measured`, with the reason. `not measured` on a required item of §3 for a touched screen goes into "Open gaps / not verified".
- A value you read off an image or estimated from the code is `[agent-reported]`, never `[ran]`, and never counts as the evidence this section asks for.

Put the results in the report's "UI measurements" table: device or viewport, failing element, measured value, source, the image's sha256.

**Keep the evidence honest.** Do not crop an image to hide a defect. Do not use a blank image, an old image, or an image from another commit. Do not lower a lint threshold or switch off a layout assertion to get through.

**What automation cannot show.** A dump of the accessibility tree proves a name exists; it does not prove what a screen reader says or in what order. A manual pass with a real screen reader (TalkBack, VoiceOver, NVDA) is human work:

- when an `AC` asks for screen-reader behaviour, or the diff adds a custom interactive control (not the platform's native one), a modal or focus trap, a live region, or a custom gesture: write `needs_human: screen-reader pass on <screen> — <what to check>`, and list it in the report's "Needs a human" section;
- for every other `UI` change: name the manual screen-reader pass in "Open gaps / not verified" as a follow-up. Never report it as done.

Images are stored in the task's evidence directory. When calling reviewers, copy them into `.aas/proof/` inside each agent's checkout (`reviewers.md`).

## 6. Questions for reviewers

Ask when `risk_areas` contains `UI`. These are **blocking items**, severity P1. The evidence is `file:line` in the diff; for `UI-VISUAL` it is `image:<file name>` with a description of the faulty region.

| ID | Question |
|---|---|
| `UI-STATES` | Does a data screen in the diff lack a loading, empty or error state; does the error state lack a retry path? |
| `UI-A11Y` | Does the diff add an interactive element without a semantic label, text colour that fails contrast, meaning carried by colour alone, or a broken focus order? |
| `UI-ERGO` | Does the diff have a hit target under the threshold, a costly action without repeated-tap protection, or content that slides under the safe area or is covered by the keyboard? |
| `UI-TOKENS` | Does the diff use raw colours, fonts or spacing instead of the design system's tokens, or fall into the patterns banned in §3? |
| `UI-LAYOUT` | Does the diff cause layout jumps, horizontal overflow, clipped text with long strings or narrow frames, or animate a property other than `transform` and `opacity`? |
| `UI-COPY` | Does the diff leave placeholder text, a vague label, or an error message that does not tell the user what to do? |
| `UI-VISUAL` | Open each proof image: is there any overflow, clipping, overlap, misalignment, hard-to-read text, or a state in the image that does not match the diff's change? |
| `UI-PROOF` | Does the image set lack a state or viewport required by §5 without the report giving a reason; or does the report label a UI number `[ran]` with no measuring log beside it? |

**`UI-VISUAL` has three answers: `yes`, `no`, `unable_to_view`.**

- A reviewer that cannot open the images answers `unable_to_view` and lists the files it could not open. It never answers `no` for an image it did not see.
- A reviewer that answers `yes` or `no` lists every image it opened as `image:<file name>` with one line saying what that image shows (the screen, the state, one visible text). You check each line against the image; a description that does not match the image makes the answer `unable_to_view` for that file.
- An image is **viewed** when at least one independent reviewer (a different provider from the author; a stand-in does not count) gave a `yes` or `no` that lists it with a matching description.
- A `UI-VISUAL` finding cannot be rebutted by an adjudicator who did not view the image (`review.md` §10).

When a required image of §5 was viewed by **no** independent reviewer:

1. try once more with the other calling route for images that `reviewers.md` gives for that agent;
2. still not viewed → write `needs_human: view the proof images <files> — no independent reviewer could open them`; the report is `NOT DONE`, its "Open gaps / not verified" section carries `UI-VISUAL: images not viewed by an independent reviewer`, and the task is never auto-merged (`production.md` §4), whatever `land` says.
