"""Generate docs/images/task-workflow.svg for AutoAgentSkill, in the layout of aaf's diagram.

Usage: make_workflow_svg.py <out.svg>
"""
import sys
from xml.sax.saxutils import escape as esc

W = 1600
SANS = "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
INK, MUTED, LINE, PANEL = "#0f172a", "#52607a", "#dbe2ee", "#fafbfe"
BLUE, VIOLET, TEAL, ORANGE, PINK, GREEN, RED, AMBER, INDIGO = (
    "#2563eb", "#7c3aed", "#0891b2", "#d97706", "#db2777", "#059669", "#dc2626", "#b45309", "#4f46e5")
TINT = {BLUE: "#dbeafe", VIOLET: "#ede9fe", TEAL: "#cffafe", ORANGE: "#fef3c7", PINK: "#fce7f3",
        GREEN: "#d1fae5", RED: "#fee2e2", AMBER: "#fef3c7", INDIGO: "#e0e7ff", MUTED: "#e8edf5"}
out = []
add = out.append


def tw(s, size, bold=False):
    """Rough text width."""
    narrow = sum(1 for ch in s if ch in " .·,:;/|'il1()!→")
    return (len(s) - narrow) * size * (0.60 if bold else 0.555) + narrow * size * 0.31


def text(x, y, s, size=14, weight=400, fill=INK, anchor="start", family=SANS, spacing=None):
    extra = f' letter-spacing="{spacing}"' if spacing else ""
    add(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{extra}>{esc(s)}</text>')


def rect(x, y, w, h, fill, stroke=None, r=12, sw=1.5, dash=None):
    s = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
    d = f' stroke-dasharray="{dash}"' if dash else ""
    add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r}" fill="{fill}"{s}{d}/>')


def pill(x, y, s, color, size=11, h=22, pad=9, anchor="start", outline=False, dot=False, fill=None, ink=None, mono=False):
    bold = True
    w = (len(s) * size * 0.615 if mono else tw(s, size, bold)) + 2 * pad + (size + 2 if dot else 0)
    if anchor == "end":
        x -= w
    elif anchor == "middle":
        x -= w / 2
    rect(x, y, w, h, fill or (("#ffffff") if outline else TINT[color]), color if outline else None, h / 2, 1.4)
    tx = x + pad
    if dot:
        add(f'<circle cx="{tx + size * 0.38:.1f}" cy="{y + h / 2:.1f}" r="{size * 0.36:.1f}" fill="{color}"/>')
        tx += size + 2
    text(tx, y + h / 2 + size * 0.35, s, size, 700, ink or color, "start", MONO if mono else SANS)
    return w


def arrow(points, color, dash=None, sw=2.4):
    d = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in points)
    da = f' stroke-dasharray="{dash}"' if dash else ""
    add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}" stroke-linejoin="round"{da} marker-end="url(#a{color[1:]})"/>')


def panel(x, y, w, h, label):
    rect(x, y, w, h, PANEL, LINE, 18, 1.5)
    text(x + 24, y + 38, label, 14.5, 800, INK, spacing="1.5")


# ------------------------------------------------------------------ frame + header
H = 1464
add(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">')
add('<title id="t">AutoAgentSkill — Single-Task Execution Workflow</title>')
add('<desc id="d">Six-stage pipeline, who does what among the three agents, the ten steps inside the quality gate, and the unblock ladder T1 to T5.</desc>')
add("<defs>")
for color in (BLUE, VIOLET, TEAL, ORANGE, PINK, GREEN, RED, MUTED):
    add(f'<marker id="a{color[1:]}" viewBox="0 0 10 10" refX="8.6" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="{color}"/></marker>')
add("</defs>")
rect(0, 0, W, H, "#f3f5fa", None, 0)
rect(20, 20, W - 40, H - 40, "#ffffff", LINE, 26, 1.5)

text(52, 68, "AUTONOMOUS TASK WORKFLOW · END-TO-END STATIONS & AGENT ROLES", 13.5, 800, BLUE, spacing="2.2")
text(52, 110, "Single-Task Execution Workflow", 35, 800)
text(52, 140, "Deterministic script steps (0 AI) kept apart from the 1–3 agent stages · Worktree, Text Receipt, Blind Dual Review & T1–T5 Self-Healing", 15.5, 400, MUTED)

chips = [("Ready", BLUE), ("Running", TEAL), ("Gating", ORANGE), ("Review", VIOLET), ("Done", GREEN)]
cw = sum(tw(n, 14.5, True) + 30 for n, _ in chips) + 4 * 30 + 28
cx0 = W - 52 - cw
rect(cx0, 62, cw, 52, "#f8fafc", LINE, 16, 1.5)
x = cx0 + 14
for i, (name, color) in enumerate(chips):
    x += pill(x, 73, name, color, 14.5, 30, 15, outline=True, fill=TINT[color])
    if i < len(chips) - 1:
        text(x + 15, 94, "→", 16, 700, MUTED, "middle")
        x += 30
add(f'<line x1="52" y1="160" x2="{W - 52}" y2="160" stroke="{LINE}" stroke-width="1.5"/>')

# ------------------------------------------------------------------ pipeline
PX, PY, PW, PH = 44, 178, W - 88, 548
panel(PX, PY, PW, PH, "END-TO-END 6-STAGE PIPELINE")
x = PX + PW - 24
for label, color in [("0 AI (Scripts · Real Tests · Git)", GREEN), ("Other two agents (Challenge · Review · Vote)", INDIGO), ("Author (Spec · Plan · Code · Fix)", ORANGE)]:
    w = pill(x, PY + 17, label, color, 13, 30, 13, "end", outline=True, dot=True, ink=color)
    x -= w + 12

BW, BH = 212, 172
BX = [PX + 22 + i * ((PW - 44 - BW) / 5) for i in range(6)]
BY = PY + 108
SY, SH = BY + BH + 40, 66
stages = [
    ("01", "1 AI · SPEC", "Spec", "Request · Scope · AC-1..N", "Ready", [("Derived, never asked", ORANGE, True)], BLUE),
    ("02", "3 AI · PLAN", "Plan Debate", "Author ⇄ 2 Challengers", "Contract · Tier S / M / L", [("1 Author", ORANGE, False), ("2 Challengers", INDIGO, False)], VIOLET),
    ("03", "1 AI · CODE", "Implementer", "Writes code + unit tests", "Worktree · RED → GREEN", [("1 Author per task", ORANGE, True)], TEAL),
    ("04", "0 AI · REAL TESTS", "Quality Gate", "Lint · Build · Test · Oracle", "Gating · Text Receipt", [("Scripts run tests (0 AI)", GREEN, True)], ORANGE),
    ("05", "2 AI · REVIEW", "Dual Review", "7 Golden · Blind · 2 Seats", "Checklist · Score Gate", [("Reviewer A", INDIGO, False), ("Reviewer B", INDIGO, False)], PINK),
    ("06", "0 AI · GIT / PR", "Landing", "branch · PR · auto-merge", "Review / Done", [("PR · CI · handover", GREEN, True)], GREEN),
]
subs = [None,
        ("Plan Approval", "computed, never self-declared", VIOLET),
        ("Journal & Resume", "lock · session · snapshot", TEAL),
        ("Head-Lock Pre-Audit", "human / hard / soft tiers", ORANGE),
        ("Auto-Rework Loop", "cap 3 · score-plateau guard", PINK),
        ("Handover Report", "DONE / NOT DONE · evidence", GREEN)]

# tier S skip, above stage 02
sk = "Skip (Tier S: safe docs only → no challenge)"
skw = tw(sk, 13, True) + 30
skx = BX[1] + BW / 2 - skw / 2
arrow([(BX[0] + BW / 2 + 30, BY - 4), (skx - 4, PY + 76)], BLUE, "6 5", 1.8)
arrow([(skx + skw + 4, PY + 76), (BX[2] + BW / 2 - 30, BY - 6)], BLUE, "6 5", 1.8)
rect(skx, PY + 62, skw, 28, TINT[BLUE], BLUE, 14, 1.4)
text(skx + skw / 2, PY + 81, sk, 13, 700, BLUE, "middle")

for i, (num, role, title, l1, l2, tags, color) in enumerate(stages):
    x = BX[i]
    rect(x, BY, BW, BH, "#ffffff", color, 14, 2)
    add(f'<path d="M {x + 14:.1f} {BY:.1f} L {x + BW - 14:.1f} {BY:.1f}" stroke="{color}" stroke-width="5" stroke-linecap="round"/>')
    pill(x + 12, BY + 18, num, color, 12.5, 24, 9, mono=True)
    pill(x + BW - 12, BY + 18, role, color, 10.5, 24, 9, "end", outline=True, fill=TINT[color])
    text(x + 14, BY + 78, title, 22, 800)
    text(x + 14, BY + 102, l1, 14, 400, MUTED)
    text(x + 14, BY + 124, l2, 14, 700, color)
    tx = x + 12
    for label, tcolor, dot in tags:
        tx += pill(tx, BY + 138, label, tcolor, 11, 22, 8, dot=dot, outline=True, fill=TINT[tcolor]) + 6
    if i < 5:
        arrow([(x + BW + 5, BY + BH / 2), (BX[i + 1] - 7, BY + BH / 2)], color)
    if subs[i]:
        st, sd, sc = subs[i]
        arrow([(x + BW / 2, BY + BH + 4), (x + BW / 2, SY - 6)], sc, None, 2)
        rect(x, SY, BW, SH, "#ffffff", sc, 12, 1.4)
        text(x + 14, SY + 28, st, 15.5, 800)
        text(x + 14, SY + 49, sd, 12.5, 600 if i == 3 else 400, sc if i == 3 else MUTED)

# auto-rework: review sub-box back to the implementer
RY = SY + SH + 24
gx = BX[2] - 22
arrow([(BX[4] + BW / 2, SY + SH + 3), (BX[4] + BW / 2, RY), (gx, RY), (gx, BY + BH + 20), (BX[2] + 26, BY + BH + 20), (BX[2] + 26, BY + BH + 6)], PINK, "7 6", 2)
rl = "Auto-Rework → Author fixes"
rw = tw(rl, 13, True) + 34
rx = (BX[2] + BX[3]) / 2 + BW + 16 - rw / 2
rect(rx, RY - 14, rw, 28, "#fff5fa", PINK, 14, 1.4)
text(rx + rw / 2, RY + 5, rl, 13, 700, PINK, "middle")

# ladder + blocked
LY, LH = RY + 34, 88
LX, LX2 = BX[2] - 70, BX[4] + BW
rect(LX, LY, LX2 - LX, LH, "#fffbeb", ORANGE, 14, 2)
text(LX + 22, LY + 38, "Unblock Ladder (T1 → T2 → T3 → T4 → T5)", 20, 800, AMBER)
pill(LX2 - 18, LY + 18, "SELF-HEALING", ORANGE, 11.5, 26, 12, "end", outline=True, fill=TINT[ORANGE])
text(LX + 22, LY + 66, "T1: classify (rules) · T2: fix in context · T3: fresh-context retry · T4: subtask split · T5: 3-agent blind vote", 14, 400, "#3f4a5e")
rect(BX[5], LY, BW, LH, "#fef2f2", RED, 14, 2)
text(BX[5] + 18, LY + 38, "Blocked / Freeze", 20, 800, RED)
text(BX[5] + 18, LY + 66, "Budget · needs_human", 13.5, 400, RED)
arrow([(LX2 + 4, LY + LH / 2), (BX[5] - 7, LY + LH / 2)], RED)
text((LX2 + BX[5]) / 2, LY + LH / 2 - 10, "T5", 13, 800, RED, "middle")
# failures drop into the ladder
for i in (2, 3):
    vx = BX[i] + BW + 16
    arrow([(BX[i] + BW + 1, BY + BH - 30), (vx, BY + BH - 30), (vx, LY - 7)], RED, None, 2)
vx = BX[5] - 16
arrow([(BX[5] - 1, BY + BH - 30), (vx, BY + BH - 30), (vx, RY + 6), (LX2 - 40, RY + 6), (LX2 - 40, LY - 7)], RED, "7 6", 2)
# ladder back to the start of the line
bx = BX[0] + 70
arrow([(LX - 3, LY + LH / 2), (bx, LY + LH / 2), (bx, BY + BH + 7)], BLUE, None, 2.4)
text((bx + LX) / 2 + 6, LY + LH / 2 - 12, "T2 / T3 / T4 → new commit, re-plan or subtasks", 13.5, 700, BLUE, "middle")

# ------------------------------------------------------------------ who does what
QY, QH = PY + PH + 18, 214
panel(PX, QY, PW, QH, "WHO DOES WHAT ON 1 TASK? — EXAMPLE: CLAUDE WRITES")
note = [("Happy path: ", 700), ("up to 5 AI turns", 800), (" (2 Plan + 1 Code + 2 Review) · ", 400), ("0 AI runs tests", 800), (" (scripts run the real suite)", 400)]
nx = PX + PW - 24 - sum(tw(s, 13.5, wt >= 700) for s, wt in note)
add(f'<text x="{nx:.1f}" y="{QY + 38}" font-family="{SANS}" font-size="13.5" fill="{INK}">' + "".join(f'<tspan font-weight="{wt}">{esc(s)}</tspan>' for s, wt in note) + "</text>")
KW = (PW - 44 - 4 * 16) / 5
cards = [
    ("1. Planning", "3 AI", VIOLET, [("Claude: Author", ORANGE), ("Grok + Antigravity", INDIGO)],
     ["Read-only. Two blind challengers;", "tier XS and tier S (safe docs", "only) skip the challenge."]),
    ("2. Code & Tests", "1 AI", TEAL, [("Claude: Implementer", ORANGE)],
     ["One task, one worktree, one branch.", "Red test first, smallest fix, root", "cause. Hard rules replace a sandbox."]),
    ("3. Gate & Tests", "0 AI", GREEN, [("Scripts run real commands", GREEN)],
     ["Lint, build and tests from the base", "+ RED→GREEN oracle + proof image.", "Locked files need an approval."]),
    ("4. Cross-Review", "2 AI", PINK, [("Grok #1", INDIGO), ("Antigravity #2", INDIGO)],
     ["Blind, each in a clean base checkout.", "7 Golden Standards: average ≥ 95,", "each ≥ 90. PASS bound to the diff."]),
    ("5. Land & Handover", "0 AI", GREEN, [("git + gh + CI", GREEN)],
     ["Trial merge, PR, CI checks, then a", "DONE / NOT DONE report with the", "evidence bundle and repo memory."]),
]
for i, (title, count, color, tags, lines) in enumerate(cards):
    x, y = PX + 22 + i * (KW + 16), QY + 58
    rect(x, y, KW, 138, "#ffffff", LINE, 12, 1.5)
    text(x + 14, y + 30, title, 16.5, 800)
    pill(x + KW - 12, y + 12, count, color, 11.5, 24, 10, "end", outline=True, fill=TINT[color], mono=True)
    tx = x + 12
    for label, tcolor in tags:
        tx += pill(tx, y + 44, label, tcolor, 11, 22, 8, outline=True, fill=TINT[tcolor]) + 6
    for j, line in enumerate(lines):
        text(x + 14, y + 88 + j * 18, line, 13, 400, MUTED)

# ------------------------------------------------------------------ inside the gate
GY, GH = QY + QH + 18, 446
GW = 906
panel(PX, GY, GW, GH, "INSIDE QUALITY GATE (10-STEP VERIFICATION)")
pill(PX + GW - 22, GY + 18, "0 AI · 100% REAL COMMANDS", GREEN, 11.5, 26, 12, "end", outline=True, fill=TINT[GREEN], mono=True)
text(PX + 24, GY + 62, "No model judges a step · the text receipt binds the result to exactly one commit and one diff fingerprint", 13.5, 400, MUTED)
SW, SHT, SG = (GW - 44 - 4 * 12) / 5, 130, 12
steps = [("01", "Hidden Files", ["skip-worktree and", "assume-unchanged", "flags block the gate"], BLUE),
         ("02", "Change Set", ["scope check; tier and", "risk areas recomputed", "from the real diff"], TEAL),
         ("03", "Static Checks", ["secrets, empty catch,", "skipped tests, allow", "markers (Crit / Warn)"], VIOLET),
         ("04", "Locked Files", ["tests, CI, manifests:", "human / hard / soft", "approval tiers"], PINK),
         ("05", "Mobile Store", ["manifest and privacy", "rules; a Critical", "finding blocks"], INDIGO),
         ("06", "UI Proof", ["real capture of this", "commit, measured", "after render"], ORANGE),
         ("07", "Commands", ["lint, build, tests;", "command text taken", "from the base"], RED),
         ("08", "RED → GREEN", ["red without the fix,", "green with it, per", "test and by name"], GREEN),
         ("09", "Tree Check", ["same HEAD and a", "clean tree, before", "and after"], TEAL),
         ("10", "Receipt", ["commands, exit codes,", "diff fingerprint,", "mechanical score"], BLUE)]
for i, (num, title, lines, color) in enumerate(steps):
    x = PX + 22 + (i % 5) * (SW + SG)
    y = GY + 80 + (i // 5) * (SHT + SG)
    rect(x, y, SW, SHT, "#ffffff", LINE, 12, 1.5)
    add(f'<path d="M {x + 12:.1f} {y:.1f} L {x + SW - 12:.1f} {y:.1f}" stroke="{color}" stroke-width="4" stroke-linecap="round"/>')
    text(x + 13, y + 34, num, 13.5, 700, color, family=MONO)
    text(x + 38, y + 34, title, 15, 800)
    for j, line in enumerate(lines):
        text(x + 13, y + 60 + j * 19, line, 13, 400, MUTED)
ry = GY + 80 + 2 * (SHT + SG) + 4
rw3 = (GW - 44 - 2 * 12) / 3
for i, (word, rest, color, fill) in enumerate([("CLEAR", "Dual Review → Landing", GREEN, "#ecfdf5"), ("BLOCKED", "Fix or Unblock Ladder", RED, "#fef2f2"), ("UNVERIFIED", "Never counts as a pass", AMBER, "#fffbeb")]):
    x = PX + 22 + i * (rw3 + 12)
    rect(x, ry, rw3, 50, fill, color, 12, 1.5)
    text(x + 16, ry + 31, word, 14, 700, color, family=MONO, spacing="1")
    text(x + 16 + len(word) * 9.6 + 14, ry + 31, rest, 14, 500, INK)

# ------------------------------------------------------------------ ladder detail
UX, UW = PX + GW + 16, PW - GW - 16
panel(UX, GY, UW, GH, "UNBLOCK LADDER (T1 → T5)")
pill(UX + UW - 22, GY + 18, "T1: RULES · T2–T4: 1 AI · T5: 3 AI", VIOLET, 11, 26, 11, "end", outline=True, fill=TINT[VIOLET], mono=True)
text(UX + 24, GY + 62, "Classifier → failure digest → budget check (quota and infra never burn a step)", 13.5, 400, MUTED)
rungs = [("T1 · CLASSIFY", "0 AI · first matching rule", "Name the Failure", "15 classes: quota, infra, conflict, flaky, gate…", BLUE),
         ("T2 · FIX IN CONTEXT", "1 AI · 2 tries per digest", "Deterministic Recovery", "Conflict → rebase · flaky → rerun · infra → retry", TEAL),
         ("T3 · FRESH CONTEXT", "1 AI · clean session", "Clean Retry + Diagnostics", "Spec, plan and gate_diagnostic only", INDIGO),
         ("T4 · DECOMPOSE", "1 AI · 2–4 subtasks", "Atomic Subtask Split", "Disjoint files, one level deep, stacked PRs", ORANGE),
         ("T5 · VOTE", "3 AI · blind 2-of-3", "Narrow Once, or Stop", "Drop the stuck ACs once, else Blocked", RED)]
RH, RG = 50, 6
for i, (code, sub, title, desc, color) in enumerate(rungs):
    x, y = UX + 22, GY + 80 + i * (RH + RG)
    rect(x, y, UW - 44, RH, "#ffffff", LINE, 11, 1.5)
    add(f'<path d="M {x + 3:.1f} {y + 9:.1f} L {x + 3:.1f} {y + RH - 9:.1f}" stroke="{color}" stroke-width="5" stroke-linecap="round"/>')
    text(x + 18, y + 22, code, 12.5, 800, color, spacing="0.8")
    text(x + 18, y + 40, sub, 12, 400, MUTED)
    text(x + 208, y + 22, title, 14.5, 800)
    text(x + 208, y + 40, desc, 12.5, 400, MUTED)
sy = ry
rect(UX + 22, sy, UW - 44, 50, "#ffffff", LINE, 11, 1.5)
add(f'<text x="{UX + 38:.1f}" y="{sy + 21}" font-family="{SANS}" font-size="12.5" fill="{MUTED}"><tspan font-weight="800" fill="{INK}">Safety invariants: </tspan>the ladder never weakens a test, lowers a threshold,</text>')
text(UX + 38, sy + 39, "skips a gate step or swaps a reviewer. Only the user's words reset it.", 12.5, 400, MUTED)

add("</svg>")
bottom = GY + GH + 22 + 20
assert abs(bottom - H) <= 12, (bottom, H)
open(sys.argv[1], "w", encoding="utf-8").write("\n".join(out) + "\n")
print(sys.argv[1], "bottom", bottom, "H", H)
