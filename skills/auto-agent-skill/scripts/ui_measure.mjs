#!/usr/bin/env node
// The web measures of references/ui.md §5 (`contrast`, `hit-targets`, `keyboard`, `clipping`), taken on the page
// as the browser really rendered it. Self-contained: no dependency of its own; it drives the repo's own Playwright.
//
// Inside the repo's own Playwright script or test, on a page already brought to the state to measure:
//
//     import { measure } from '<skill>/scripts/ui_measure.mjs';
//     const failing = await measure(page, 'contrast', { scope: '#cart' });   // prints, last line `ui-measure: …`
//     // in a test runner: pass { exitCode: false } and assert failing.length === 0 after the line
//
// From the command line, for a page reachable by URL (Playwright resolved from the current directory, the repo):
//
//     node "$SKILL/scripts/ui_measure.mjs" <contrast|hit-targets|keyboard|clipping|text-scale> --url <url>
//          [--viewport 1440x900] [--zoom 2] [--color-scheme light|dark] [--dir rtl] [--locale <tag>]
//          [--scope <css selector>] [--wait-for <css selector>] [--settle <ms>]
//
// Every measure prints what it measured or what failed, one JSON line each, then as its last line
// `ui-measure: pass 0` or `ui-measure: fail <n>`, and sets exit code 1 on fail. The command line exits 2, with no
// `ui-measure:` line, when it cannot measure (no Playwright in the repo, a page that does not load, bad arguments):
// the gate then reads no line, which is BLOCKED (references/gate.md step 6).
//
// --scope (option `scope`): only the elements inside an element the selector matches are judged (the touched
// component; ui.md §3); the page-wide parts (horizontal overflow, the whole tab cycle, reduced motion) stay page-wide.
// A scope that matches nothing is a failure, never a silent pass.
// text-scale: the root font size doubled at the same viewport width (text-only 200%, ui.md §3), then the clipping
// measure; text that did not grow (fixed sizes) is listed, and no text growing at all fails. --zoom: the page laid
// out as at that browser zoom (CSS size divided by it, device scale factor set to it), an extra reflow shot.
// --dir rtl: <html dir="rtl"> after load (and after any reload), with --locale the app's right-to-left locale.
// keyboard checks reduced motion on the page as it is (no reload: a caller's modal or signed-in state stays); the
// command line, whose page is fresh, also reloads under reduced motion and applies --dir and --wait-for again.
//
// The functions named *InPage run inside the page (page.evaluate sends each one's source alone): each is
// self-contained, takes one plain argument and reaches into open shadow roots. Nothing here blurs, refocuses or
// clicks an element: focus moves only by the Tab key, so a popover that opens on focus behaves as it does for a
// keyboard user.

export const ITEMS = ['contrast', 'hit-targets', 'keyboard', 'clipping', 'text-scale'];

// ---------------------------------------------------------------------------------------------------------------
// In the page.

// Contrast of every visible element with its own text: the formula of ui.md §5, colours composited back to front
// from the page's canvas through each ancestor's background and opacity group. Colours are read through one 1×1
// canvas, hoisted, so any colour the browser can paint is read the same way (rgb(0 0 0 / 50%), oklch(), lab(),
// color(display-p3 …), a system colour): the pixel it paints, 8-bit sRGB, and its alpha.
export function contrastInPage(arg) {
  const scope = (arg && arg.scope) || '';
  // every element of the page, open shadow roots included (document order, a shadow tree after its host)
  const deep = (sel, root) => { const out = []; const walk = r => { for (const e of r.querySelectorAll('*')) {
    if (e.matches(sel)) out.push(e); if (e.shadowRoot) walk(e.shadowRoot); } }; walk(root || document); return out; };
  const up = x => x.assignedSlot || x.parentElement || (x.getRootNode && x.getRootNode().host) || null;
  const inScope = e => { if (!scope) return true; for (let x = e; x; x = up(x)) if (x.matches && x.matches(scope)) return true;
    return false; };
  if (scope && !deep(scope).length) return { error: 'scope matches no element: ' + scope };
  const cv = document.createElement('canvas');
  cv.width = 1;
  cv.height = 1;
  const ctx = cv.getContext('2d', { willReadFrequently: true });
  const memo = new Map();
  const rgba = s => {                    // [r, g, b, alpha] or null when the browser does not read it as a colour
    if (memo.has(s)) return memo.get(s);
    let v = null;
    ctx.fillStyle = '#010203'; ctx.fillStyle = s; const a = ctx.fillStyle;
    ctx.fillStyle = '#fefdfc'; ctx.fillStyle = s; const b = ctx.fillStyle;
    if (!(a === '#010203' && b === '#fefdfc')) {        // both sentinels kept: not a colour
      ctx.clearRect(0, 0, 1, 1);
      ctx.fillRect(0, 0, 1, 1);
      const d = ctx.getImageData(0, 0, 1, 1).data;
      v = [d[0], d[1], d[2], d[3] / 255];
    }
    memo.set(s, v);
    return v;
  };
  const lin = c => (c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  const L = c => 0.2126 * lin(c[0]) + 0.7152 * lin(c[1]) + 0.0722 * lin(c[2]);
  const over = (f, b) => [0, 1, 2].map(i => f[i] * f[3] + b[i] * (1 - f[3]));   // a colour over the one behind
  const mix = (b, g, o) => [0, 1, 2].map(i => b[i] + o * (g[i] - b[i]));          // an opacity group over its backdrop
  const unread = [];
  const col = (s, what) => { const c = rgba(s); if (!c) { unread.push(what + ' ' + s); return [0, 0, 0, 0]; } return c; };
  // The page's canvas, read once: the root's or the body's opaque background, else the Canvas system colour of the
  // page's color-scheme (dark for a dark page), never an assumed white.
  let base = null;
  for (const x of [document.documentElement, document.body]) {
    if (!x) continue;
    const c = rgba(getComputedStyle(x).backgroundColor);
    if (c && c[3] === 1) { base = c.slice(0, 3); break; }
  }
  if (!base) {
    const probe = document.createElement('div');
    probe.style.cssText = 'position:absolute;width:0;height:0;background:Canvas';
    document.documentElement.append(probe);
    const c = rgba(getComputedStyle(probe).backgroundColor);
    probe.remove();
    base = c && c[3] === 1 ? c.slice(0, 3) : null;
    if (!base) return { error: 'the page canvas colour could not be read' };
  }
  const style = new Map();
  const cs = x => { if (!style.has(x)) style.set(x, getComputedStyle(x)); return style.get(x); };
  const chain = e => { const c = []; for (let x = e; x; x = up(x)) c.unshift(x); return c; };  // outermost first
  // back to front: x's background over b, then what is inside x, then x's group mixed in at its opacity
  const paint = (c, k, b, fc) => {
    if (k === c.length) return fc ? over(fc, b) : b;
    const s = cs(c[k]);
    return mix(b, paint(c, k + 1, over(col(s.backgroundColor, 'background'), b), fc), +s.opacity);
  };
  const ownText = e => [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
  const out = [];
  for (const e of deep('*', document.body)) {
    if (!ownText(e) || !inScope(e) || !e.getClientRects().length || cs(e).visibility === 'hidden') continue;
    const c = chain(e);
    if (!c.every(x => +cs(x).opacity > 0)) continue;   // inside a group of opacity 0: not visible
    unread.length = 0;
    const s = cs(e);
    const f = paint(c, 0, base, col(s.color, 'text'));
    const b = paint(c, 0, base, null);
    const [L1, L2] = [L(f), L(b)].sort((x, y) => y - x);
    const px = parseFloat(s.fontSize), weight = parseInt(s.fontWeight, 10) || 400;
    const ratio = (L1 + 0.05) / (L2 + 0.05), least = px >= 24 || (px >= 18.66 && weight >= 700) ? 3 : 4.5;
    const image = c.find(x => cs(x).backgroundImage && cs(x).backgroundImage !== 'none');
    const row = { text: e.textContent.trim().slice(0, 40), fg: f.map(v => +v.toFixed(2)), bg: b.map(v => +v.toFixed(2)),
                  lin: [...f, ...b].map(v => +lin(v).toFixed(5)), L1: +L1.toFixed(5), L2: +L2.toFixed(5),
                  ratio: +ratio.toFixed(3), min: least, below: ratio < least };   // judged unrounded
    if (unread.length) row.unread = unread.slice();
    if (image) row.note = 'contrast: not measured (drawn over ' + (/gradient\(/.test(cs(image).backgroundImage) ? 'gradient' : 'image') + ')';
    out.push(row);
  }
  return { pairs: out };
}

// Size and spacing of every visible target; a link inside running text is exempt (WCAG 2.5.8 inline exception).
export function hitTargetsInPage(arg) {
  const scope = (arg && arg.scope) || '';
  const min = (arg && arg.min) || 44, gapMin = (arg && arg.gap) || 8;
  // every element of the page, open shadow roots included (document order, a shadow tree after its host)
  const deep = (sel, root) => { const out = []; const walk = r => { for (const e of r.querySelectorAll('*')) {
    if (e.matches(sel)) out.push(e); if (e.shadowRoot) walk(e.shadowRoot); } }; walk(root || document); return out; };
  const up = x => x.assignedSlot || x.parentElement || (x.getRootNode && x.getRootNode().host) || null;
  const inScope = e => { if (!scope) return true; for (let x = e; x; x = up(x)) if (x.matches && x.matches(scope)) return true;
    return false; };
  if (scope && !deep(scope).length) return { error: 'scope matches no element: ' + scope };
  // controls by tag or ARIA role, and any other element in the tab order (a negative tabindex is a focus target for
  // scripts, not a control: skipped unless it is a control by tag or role)
  const ctl = 'a,button,input,select,textarea,summary,[role=button],[role=link],[role=tab],[role=menuitem],' +
    '[role=checkbox],[role=switch],[role=radio],[role=option]';
  const els = deep(ctl + ',[tabindex]').filter(e => e.matches(ctl) || e.tabIndex >= 0);
  const inProse = x => x.e.tagName === 'A' && x.s.display === 'inline' && x.e.parentElement &&
    [...x.e.parentElement.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
  const shown = els.map(e => ({ e, r: e.getBoundingClientRect(), s: getComputedStyle(e) }))
    .filter(x => x.r.width > 0 && x.r.height > 0 && x.s.display !== 'none' && x.s.visibility !== 'hidden');
  const v = shown.filter(x => !inProse(x));
  const holds = (a, b) => { for (let x = b; x; x = up(x)) if (x === a) return true; return false; };
  const name = x => (x.e.tagName + ' ' + (x.e.getAttribute('aria-label') || x.e.textContent || '').trim()).slice(0, 40);
  const small = v.filter(x => inScope(x.e) && (x.r.width < min || x.r.height < min))
    .map(x => [name(x), +x.r.width.toFixed(1), +x.r.height.toFixed(1)]);
  const close = [];
  for (let i = 0; i < v.length; i++) for (let j = i + 1; j < v.length; j++) {
    if (!inScope(v[i].e) && !inScope(v[j].e)) continue;
    if (holds(v[i].e, v[j].e) || holds(v[j].e, v[i].e)) continue;
    const a = v[i].r, b = v[j].r;
    const gap = Math.max(a.left - b.right, b.left - a.right, a.top - b.bottom, b.top - a.bottom);
    if (gap < gapMin) close.push([name(v[i]), name(v[j]), +gap.toFixed(1)]);
  }
  const list = v.filter(x => inScope(x.e)).map(x => [name(x), +x.r.left.toFixed(1), +x.r.top.toFixed(1), +x.r.width.toFixed(1), +x.r.height.toFixed(1)]);
  return { skipped: shown.length - v.length, measured: list.length, list, small, close };
}

// Horizontal overflow of the page; each visible target beyond the frame or covered at its centre (a sticky bar, a
// notch inset, an overlay); text cut off by its own box (overflow hidden or clip, no ellipsis or line clamp).
// With a scope, the page's overflow is judged through the scoped elements: any of them, target or not, beyond the
// frame fails; overflow that none of them causes is reported (`note`), not judged.
export function clippingInPage(arg) {
  const scope = (arg && arg.scope) || '';
  // every element of the page, open shadow roots included (document order, a shadow tree after its host)
  const deep = (sel, root) => { const out = []; const walk = r => { for (const e of r.querySelectorAll('*')) {
    if (e.matches(sel)) out.push(e); if (e.shadowRoot) walk(e.shadowRoot); } }; walk(root || document); return out; };
  const up = x => x.assignedSlot || x.parentElement || (x.getRootNode && x.getRootNode().host) || null;
  const inScope = e => { if (!scope) return true; for (let x = e; x; x = up(x)) if (x.matches && x.matches(scope)) return true;
    return false; };
  if (scope && !deep(scope).length) return { error: 'scope matches no element: ' + scope };
  const de = document.documentElement, vw = de.clientWidth, vh = window.innerHeight;
  const name = e => (e.tagName + ' ' + (e.getAttribute('aria-label') || e.textContent || '').trim()).slice(0, 40);
  const visible = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden'; };
  const owns = (a, b) => { for (let x = b; x; x = up(x)) if (x === a) return true; return false; };
  const failing = [], notes = [];
  const overflow = de.scrollWidth - de.clientWidth;
  const beyond = e => { const r = e.getBoundingClientRect(); return r.left < -0.5 || r.right > vw + 0.5; };
  const box = e => { const r = e.getBoundingClientRect(); return [+r.left.toFixed(1), +r.right.toFixed(1), vw]; };
  if (overflow > 0 && !scope) failing.push(['horizontal overflow', overflow]);
  else if (overflow > 0) {
    const out = deep('*', document.body).filter(e => inScope(e) && visible(e) && beyond(e));
    if (out.length) failing.push(['horizontal overflow', overflow, 'from ' + out.map(name).slice(0, 5).join('; ')]);
    else notes.push('page overflow ' + overflow + ' px, from no element of the scope: not judged here');
  }
  for (const e of deep('a,button,input,select,textarea,summary,[role=button],[tabindex]')) {
    if (!inScope(e) || !visible(e)) continue;
    const r = e.getBoundingClientRect();
    if (beyond(e)) { failing.push(['beyond the frame', name(e), ...box(e)]); continue; }
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    if (cy < 0 || cy >= vh || getComputedStyle(e).pointerEvents === 'none') continue;
    let hit = document.elementFromPoint(cx, cy);            // into open shadow roots: the element really hit
    for (let h; hit && hit.shadowRoot && (h = hit.shadowRoot.elementFromPoint(cx, cy)) && h !== hit;) hit = h;
    const label = hit && hit.closest && hit.closest('label');
    if (!hit || !(owns(e, hit) || (label && label.control === e)))
      failing.push(['covered', name(e), hit ? name(hit) : '(nothing)']);
  }
  for (const e of deep('*', document.body)) {
    if (!inScope(e) || !visible(e) || ![...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue;
    const s = getComputedStyle(e), cut = v => v === 'hidden' || v === 'clip';
    const clamp = s.webkitLineClamp && s.webkitLineClamp !== 'none';
    if (cut(s.overflowX) && e.scrollWidth > e.clientWidth + 1 && s.textOverflow !== 'ellipsis')
      failing.push(['text clipped', name(e), e.scrollWidth, e.clientWidth]);
    else if (cut(s.overflowY) && e.scrollHeight > e.clientHeight + 1 && !clamp)
      failing.push(['text clipped', name(e), e.scrollHeight, e.clientHeight]);
  }
  return { failing, notes };
}

// The tab targets: every visible, enabled, focusable element. Kept in a WeakMap of the page's own (no attribute is
// written into the DOM); the element focused at this moment is remembered too, so its unfocused look is read once
// the first Tab has moved focus on.
export function keyboardTargetsInPage(arg) {
  const scope = (arg && arg.scope) || '';
  // every element of the page, open shadow roots included (document order, a shadow tree after its host)
  const deep = (sel, root) => { const out = []; const walk = r => { for (const e of r.querySelectorAll('*')) {
    if (e.matches(sel)) out.push(e); if (e.shadowRoot) walk(e.shadowRoot); } }; walk(root || document); return out; };
  const up = x => x.assignedSlot || x.parentElement || (x.getRootNode && x.getRootNode().host) || null;
  const inScope = e => { if (!scope) return true; for (let x = e; x; x = up(x)) if (x.matches && x.matches(scope)) return true;
    return false; };
  if (scope && !deep(scope).length) return { error: 'scope matches no element: ' + scope };
  const sel = 'a[href],button,input,select,textarea,summary,[tabindex],[contenteditable]';
  const targets = deep(sel).filter(e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden' && !e.disabled && e.tabIndex >= 0; });
  let a = document.activeElement;
  while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
  const st = { ids: new WeakMap(), prev: a && a !== document.body && a !== document.documentElement ? a : null };
  targets.forEach((e, i) => st.ids.set(e, i));
  globalThis[Symbol.for('aas-ui-measure')] = st;
  return { targets: targets.map(e => ({ el: e.outerHTML.slice(0, 60), scoped: inScope(e) })) };
}

// One step after a Tab press: the focused element and its look, and the look of the element focused before, now
// unfocused (focus left it by the Tab, nothing blurred it). Running transitions of both are let finish (at most 1 s).
export async function keyboardStepInPage() {
  const st = globalThis[Symbol.for('aas-ui-measure')];
  if (!st) return { error: 'keyboardTargetsInPage did not run in this page' };
  let a = document.activeElement;
  while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
  const cur = a && a !== document.body && a !== document.documentElement ? a : null;
  const settle = async x => {
    if (!x || !x.getAnimations) return;
    const runs = x.getAnimations({ subtree: true }).filter(n => n.playState === 'running');
    if (runs.length) await Promise.race([Promise.all(runs.map(n => n.finished.catch(() => null))),
                                         new Promise(r => setTimeout(r, 1000))]);
  };
  await settle(cur);
  if (st.prev && st.prev !== cur) await settle(st.prev);
  // what can show focus: the outline (only when one is drawn in a colour that is not fully transparent), the box
  // shadows that can be seen (a shadow of a transparent colour, or with no offset, blur or spread, is none),
  // background and border colour, of the element and of its ::before and ::after when they are rendered
  if (!st.alpha) {                       // a colour's alpha as the browser paints it (one 1×1 canvas, made once)
    const cv = document.createElement('canvas');
    cv.width = 1;
    cv.height = 1;
    const ctx = cv.getContext('2d', { willReadFrequently: true });
    const memo = new Map();
    st.alpha = c => {                    // 0 also for a colour the canvas does not read: never counted as seen
      if (memo.has(c)) return memo.get(c);
      let v = 0;
      ctx.fillStyle = '#010203'; ctx.fillStyle = c; const x = ctx.fillStyle;
      ctx.fillStyle = '#fefdfc'; ctx.fillStyle = c; const y = ctx.fillStyle;
      if (!(x === '#010203' && y === '#fefdfc')) {
        ctx.clearRect(0, 0, 1, 1);
        ctx.fillRect(0, 0, 1, 1);
        v = ctx.getImageData(0, 0, 1, 1).data[3];
      }
      memo.set(c, v);
      return v;
    };
  }
  const split = v => { const out = []; let depth = 0, cur = '';      // top-level commas only (not inside rgb(…))
    for (const ch of v) { if (ch === '(') depth++; if (ch === ')') depth--;
      if (ch === ',' && !depth) { out.push(cur.trim()); cur = ''; } else cur += ch; }
    if (cur.trim()) out.push(cur.trim()); return out; };
  const FN = /(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\([^()]*\)/gi;
  const colourOf = sh => {               // a shadow's colour: its colour function, hex or keyword (else currentcolor)
    const f = sh.match(FN) || sh.match(/#[0-9a-f]{3,8}\b/i);
    if (f) return f[0];
    const word = sh.split(/\s+/).find(w => w && !/^inset$/i.test(w) && !/^-?[\d.]+[a-z%]*$/i.test(w));
    return word || 'currentcolor';
  };
  const lengthsOf = sh => sh.replace(FN, ' ').split(/\s+/).filter(w => /^-?[\d.]+[a-z%]*$/i.test(w)).map(parseFloat);
  const seenShadow = v => (!v || v === 'none' ? 'none'
    : split(v).filter(sh => lengthsOf(sh).some(n => n !== 0) && st.alpha(colourOf(sh)) > 0).join(', ') || 'none');
  const one = s => [s.outlineStyle === 'none' || parseFloat(s.outlineWidth) === 0 || !st.alpha(s.outlineColor) ? 'no outline'
                      : [s.outlineStyle, s.outlineWidth, s.outlineColor, s.outlineOffset].join(' '),
                    seenShadow(s.boxShadow), s.backgroundColor, s.borderColor].join('|');
  const look = x => [one(getComputedStyle(x))].concat(['::before', '::after'].map(p => {
    const s = getComputedStyle(x, p);
    return s.content && s.content !== 'none' && s.content !== 'normal' ? p + ' ' + one(s) : p + ' none'; })).join(' || ');
  const id = x => (x && st.ids.has(x) ? String(st.ids.get(x)) : x ? 'el:' + x.outerHTML.slice(0, 60) : null);
  const step = { key: id(cur), el: cur ? cur.outerHTML.slice(0, 60) : null, tabindex: cur ? cur.tabIndex : null,
                 on: cur ? look(cur) : null, prevKey: null, prevOff: null };
  if (st.prev && st.prev !== cur) { step.prevKey = id(st.prev); step.prevOff = look(st.prev); }
  st.prev = cur;
  return step;
}

// Running animations and transitions that move something (under reduced motion).
export function movingInPage() {
  const meta = new Set(['offset', 'computedOffset', 'easing', 'composite']);     // keyframe fields, not properties
  const moves = k => Object.keys(k).some(p => !meta.has(p) &&
    /^(transform|translate|rotate|scale|left|top|right|bottom|inset|margin|offset)/i.test(p));
  return document.getAnimations().filter(a => a.playState === 'running' && a.effect && a.effect.getKeyframes &&
      a.effect.getKeyframes().some(moves))
    .map(a => (a.animationName || a.transitionProperty || 'animation') + ' on ' +
      ((a.effect.target && a.effect.target.outerHTML) || '').slice(0, 50));
}

// text-scale: the root font size times `factor` (inline, !important) at the same viewport width, and which text
// grew; `restore` puts the root's own inline font size back.
export function textScaleInPage(arg) {
  const key = Symbol.for('aas-ui-measure-text'), de = document.documentElement;
  if (arg && arg.restore) {
    const st = globalThis[key];
    if (st) { de.style.setProperty('font-size', st.value, st.priority); delete globalThis[key]; }
    return {};
  }
  const scope = (arg && arg.scope) || '', factor = (arg && arg.factor) || 2;
  const deep = (sel, root) => { const out = []; const walk = r => { for (const e of r.querySelectorAll('*')) {
    if (e.matches(sel)) out.push(e); if (e.shadowRoot) walk(e.shadowRoot); } }; walk(root || document); return out; };
  const up = x => x.assignedSlot || x.parentElement || (x.getRootNode && x.getRootNode().host) || null;
  const inScope = e => { if (!scope) return true; for (let x = e; x; x = up(x)) if (x.matches && x.matches(scope)) return true;
    return false; };
  if (scope && !deep(scope).length) return { error: 'scope matches no element: ' + scope };
  const texts = deep('*', document.body).filter(e => inScope(e) && e.getClientRects().length &&
    [...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()));
  const size = e => parseFloat(getComputedStyle(e).fontSize);
  const before = texts.map(size), root = size(de);
  if (!globalThis[key])
    globalThis[key] = { value: de.style.getPropertyValue('font-size'), priority: de.style.getPropertyPriority('font-size') };
  de.style.setProperty('font-size', root * factor + 'px', 'important');
  const fixed = texts.filter((e, i) => size(e) < before[i] * (1 + (factor - 1) * 0.75))
    .map(e => (e.tagName + ' ' + e.textContent.trim()).slice(0, 40));
  return { root: [root, size(de)], texts: texts.length, grew: texts.length - fixed.length, fixed: fixed.slice(0, 10),
           fixedCount: fixed.length };
}

// ---------------------------------------------------------------------------------------------------------------
// In node (or any caller holding a Playwright page).

// The end of every measure: what failed, one JSON line each, then the line the gate reads, and the exit code.
export function report(failing, opts = {}) {
  const log = opts.log || (l => console.log(l));
  for (const f of failing) log(JSON.stringify(f));
  log(`ui-measure: ${failing.length ? 'fail' : 'pass'} ${failing.length}`);
  if (failing.length && opts.exitCode !== false && typeof process !== 'undefined') process.exitCode = 1;
  return failing;
}

async function keyboard(page, scope, log, settleMs, reload) {
  const t = await page.evaluate(keyboardTargetsInPage, { scope });
  if (t.error) return [['scope', t.error]];
  const targets = t.targets, steps = [];
  for (let i = 0; i <= targets.length; i++) {      // once more than there are targets: the cycle closes
    await page.keyboard.press('Tab');
    steps.push(await page.evaluate(keyboardStepInPage));
  }
  const on = new Map(), off = new Map(), els = new Map();
  const note = s => {
    if (s.error) throw new Error(s.error);
    if (s.key !== null && !on.has(s.key)) { on.set(s.key, s.on); els.set(s.key, s.el); }
    if (s.prevKey !== null) off.set(s.prevKey, s.prevOff);
  };
  steps.forEach(note);
  const last = steps[steps.length - 1];
  if (last && last.key !== null && !off.has(last.key)) {    // its unfocused look: one Tab more, measured only for that
    await page.keyboard.press('Tab');
    note(await page.evaluate(keyboardStepInPage));
  }
  steps.forEach((s, i) => log(`tab ${i + 1}: ${s.key !== null ? s.el : '(none)'}`));
  const failing = [];
  const reached = new Set(steps.filter(s => s.key !== null).map(s => s.key));
  targets.forEach((x, i) => { if (x.scoped && !reached.has(String(i))) failing.push(['not reached by Tab', x.el]); });
  const judged = new Set();                        // focus wraps round: each element is judged once
  steps.forEach((s, i) => {
    if (s.key !== null && i && steps[i - 1].key === s.key && targets.length > 1) failing.push(['focus stuck', s.el]);
    if (s.key === null || judged.has(s.key)) return;
    judged.add(s.key);
    const idx = /^\d+$/.test(s.key) ? +s.key : -1;
    if (idx >= 0 && !targets[idx].scoped) return;
    if (!off.has(s.key)) failing.push(['no visible focus (focus never left it, so it was not compared)', s.el]);
    else if (on.get(s.key) === off.get(s.key)) failing.push(['no visible focus', s.el]);
    if (s.tabindex > 0) failing.push(['tabindex above 0', s.el]);
  });
  // reduced motion on the page as it is (no reload); with `reload` (the command line) once more from a fresh load
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const moving = new Set();
  try {
    for (const fresh of reload ? [false, true] : [false]) {
      if (fresh) await reload();
      await page.waitForTimeout(Math.max(1000, settleMs || 0));
      (await page.evaluate(movingInPage)).forEach(m => moving.add(m));
      log(`reduced motion: checked ${fresh ? 'after a reload' : 'in place'}`);
    }
  } finally {
    await page.emulateMedia({ reducedMotion: null });
  }
  moving.forEach(m => failing.push(['moves under reduced motion', m]));
  return failing;
}

// One measure on a Playwright page: prints and returns the failing list (empty on pass).
// opts: scope (CSS selector of the touched component), log (a function taking one line; default console.log),
// exitCode (false: leave process.exitCode alone, for a test runner), settle (ms to let the page settle), reload (an
// async function that reloads the page and brings it back to the state measured; never called without it).
export async function measure(page, item, opts = {}) {
  const log = opts.log || (l => console.log(l));
  const scope = opts.scope || '';
  let failing;
  if (item === 'contrast') {
    const r = await page.evaluate(contrastInPage, { scope });
    if (r.error) failing = [['contrast', r.error]];
    else {
      r.pairs.forEach(p => log(JSON.stringify(p)));
      r.pairs.filter(p => p.note).forEach(p => log(`${p.note}: ${JSON.stringify(p.text)}`));
      // text over a background image or gradient is not measured, never a pass: its colours alone say nothing of
      // what is painted behind it (ui.md §5, the limit)
      failing = r.pairs.filter(p => p.unread || p.note || p.below)
        .map(p => (p.unread ? ['colour not read', p.text, p.unread]
                   : p.note ? ['contrast not measured', p.text, p.note.replace(/^contrast: not measured /, '')]
                   : ['contrast', p.text, p.ratio, p.min]));
    }
  } else if (item === 'hit-targets') {
    const r = await page.evaluate(hitTargetsInPage, { scope });
    if (r.error) failing = [['hit-targets', r.error]];
    else {
      log(`inline links skipped (WCAG 2.5.8 inline exception): ${r.skipped}`);
      r.list.forEach(t => log(JSON.stringify({ target: t[0], box: t.slice(1) })));   // name, left, top, width, height
      log(`targets measured: ${r.measured}`);
      failing = [...r.small.map(s => ['small', ...s]), ...r.close.map(c => ['close', ...c])];
    }
  } else if (item === 'clipping') {
    const r = await page.evaluate(clippingInPage, { scope });
    if (!r.error) r.notes.forEach(n => log(n));
    failing = r.error ? [['clipping', r.error]] : r.failing;
  } else if (item === 'keyboard') {
    failing = await keyboard(page, scope, log, opts.settle, opts.reload);
  } else if (item === 'text-scale') {
    const t = await page.evaluate(textScaleInPage, { scope, factor: 2 });
    if (t.error) failing = [['text-scale', t.error]];
    else {
      try {
        log(`text-scale: root font size ${t.root[0]}px -> ${t.root[1]}px at the same viewport width; text grew in ` +
            `${t.grew} of ${t.texts} elements`);
        if (t.fixedCount) log(`text-scale: did not grow (fixed sizes): ${t.fixedCount}: ${t.fixed.join('; ')}`);
        await page.waitForTimeout(Math.max(300, opts.settle || 0));
        const r = await page.evaluate(clippingInPage, { scope });
        if (!r.error) r.notes.forEach(n => log(n));
        failing = r.error ? [['clipping', r.error]] : r.failing;
        if (!t.grew) failing.push(['text-scale', 'no text grew: 200% text was not shown']);
      } finally {
        await page.evaluate(textScaleInPage, { restore: true });
      }
    }
  } else {
    throw new Error(`unknown item ${JSON.stringify(item)}: one of ${ITEMS.join(', ')}`);
  }
  return report(failing, { log, exitCode: opts.exitCode });
}

// ---------------------------------------------------------------------------------------------------------------
// The command line.

const USAGE = 'usage: ui_measure.mjs <' + ITEMS.join('|') + '> --url <url> [--viewport WxH] [--zoom <n>] ' +
  '[--color-scheme light|dark] [--dir rtl|ltr] [--locale <tag>] [--scope <css>] [--wait-for <css>] [--settle <ms>]';

export function parseArgs(argv) {
  const o = { item: argv[0], viewport: '1440x900', zoom: 1, settle: 500 };
  const keys = { '--url': 'url', '--viewport': 'viewport', '--zoom': 'zoom', '--color-scheme': 'colorScheme',
                 '--dir': 'dir', '--locale': 'locale', '--scope': 'scope', '--wait-for': 'waitFor', '--settle': 'settle' };
  if (!ITEMS.includes(o.item)) throw new Error(USAGE);
  for (let i = 1; i < argv.length; i += 2) {
    const k = keys[argv[i]];
    if (!k || i + 1 >= argv.length) throw new Error(`bad argument ${JSON.stringify(argv[i])}\n${USAGE}`);
    o[k] = argv[i + 1];
  }
  if (!o.url) throw new Error('--url is required\n' + USAGE);
  const m = /^(\d+)x(\d+)$/.exec(o.viewport);
  o.zoom = Number(o.zoom);
  o.settle = Number(o.settle);
  if (!m || !(o.zoom >= 1 && o.zoom <= 4) || !(o.settle >= 0)) throw new Error('bad --viewport, --zoom or --settle\n' + USAGE);
  if (o.colorScheme && !['light', 'dark'].includes(o.colorScheme)) throw new Error('bad --color-scheme\n' + USAGE);
  if (o.dir && !['rtl', 'ltr'].includes(o.dir)) throw new Error('bad --dir\n' + USAGE);
  o.width = Math.round(+m[1] / o.zoom);
  o.height = Math.round(+m[2] / o.zoom);
  return o;
}

async function playwright() {
  const { createRequire } = await import('node:module');
  const { pathToFileURL } = await import('node:url');
  const req = createRequire(process.cwd() + '/');
  for (const name of ['playwright', '@playwright/test', 'playwright-core']) {
    try { return await import(pathToFileURL(req.resolve(name)).href); } catch (e) { /* the next one */ }
  }
  return null;
}

export async function main(argv) {
  let o;
  try { o = parseArgs(argv); } catch (e) { console.error('ui_measure: ' + e.message); return 2; }
  const pw = await playwright();
  const chromium = pw && (pw.chromium || (pw.default && pw.default.chromium));
  if (!chromium) {
    console.error(`ui_measure: no Playwright installed in ${process.cwd()} (the repo's own runner; none is fetched): ` +
                  'measure inside the repo\'s own test instead, or save the attempt as ui-measure-<item>-unavailable.log');
    return 2;
  }
  let browser;
  try {
    browser = await chromium.launch({ headless: true });
    const ctx = await browser.newContext({ viewport: { width: o.width, height: o.height }, deviceScaleFactor: o.zoom,
                                           colorScheme: o.colorScheme, locale: o.locale });
    const page = await ctx.newPage();
    const ready = async () => {             // after the load and after any reload: the same state measured
      if (o.dir) await page.evaluate(d => { document.documentElement.dir = d; }, o.dir);
      if (o.waitFor) await page.waitForSelector(o.waitFor, { state: 'visible' });
      await page.waitForTimeout(o.settle);
    };
    const res = await page.goto(o.url, { waitUntil: 'load' });
    if (res && !res.ok()) throw new Error(`the page answered ${res.status()}`);
    await ready();
    console.log(`ui_measure: ${o.item} url=${o.url} viewport=${o.width}x${o.height} zoom=${o.zoom}` +
                ` color-scheme=${o.colorScheme || 'default'} dir=${o.dir || 'page'} locale=${o.locale || 'default'}` +
                ` scope=${o.scope || 'page'}`);
    const reload = async () => { await page.reload({ waitUntil: 'load' }); await ready(); };
    const failing = await measure(page, o.item, { scope: o.scope, settle: o.settle, exitCode: false, reload });
    return failing.length ? 1 : 0;
  } catch (e) {
    console.error('ui_measure: could not measure: ' + (e && e.message ? e.message.split('\n')[0] : e));
    return 2;
  } finally {
    if (browser) await browser.close().catch(() => null);
  }
}

if (typeof process !== 'undefined' && process.versions && process.versions.node && process.argv && process.argv[1]) {
  const { pathToFileURL } = await import('node:url');
  const { realpathSync } = await import('node:fs');
  let self = '';
  try { self = pathToFileURL(realpathSync(process.argv[1])).href; } catch (e) { self = ''; }
  if (import.meta.url === self) process.exitCode = await main(process.argv.slice(2));
}
