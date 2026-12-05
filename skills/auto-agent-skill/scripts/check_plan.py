#!/usr/bin/env python3
"""Station 1: check the plan contract, each challenger's answer and the round; write ORACLE.json.

Usage:
  check_plan.py selfcheck <plan> --journal <journal> [--repo <dir>] [--base <rev>] [--head <rev>]
  check_plan.py check <plan> --answer <file> --run-dir <dir> --prompt <file> --journal <journal>
                      [--previous <plan-round json>]
                      [--repo <dir>] [--base <rev>] [--no-search-tool --callers <file>] [--stand-in]
  check_plan.py merge --selfcheck <file> --a <check out> [--b <check out> | --single <reason>]
                      [--previous <plan-round json>]
  check_plan.py oracle-spec <plan> --journal <journal> [--ev <dir>] [--timeout <s>] [--setup <cmd>]
  check_plan.py verify-approved --journal <journal> --plan <plan> [--ev <dir>]

The plan file (`<slug>.plan.draft.md` while it is challenged, `<slug>.plan.md`
once approved) holds its fields in exactly one fenced ```json block; prose may
surround it. The journal is `<slug>.md`; from its path the script takes the
repository root (`<root>/.aas/tasks/<slug>.md`) and the evidence directory
(`<slug>.evidence/`). It reads these journal lines: `request:`, `steer:`,
the newest `spec:`, `derived:`, `state:`, `narrowed:`, `plan_round:`,
`plan_approved:`, `guard_pinned:`, `red_seen:`, `red_signal_amended:`,
`gate:`, `decision:`, `reviewer_down:`, `reviewer_up:`, `expand_task:`,
`needs_human:`, `unblocked:` (_journal.py's entry reader). The newest land
steer (`steer: land=merge|pr`; merge only as the bare one-line `land=merge`)
decides whether an adopted PR is under a landing request. The `spec:` line
(kind, priority, scope and base before the first AC, `request_ref=<file>
sha256=<hash>`, `AC-<n>: <text> | trace: "<verbatim sentence>"`,
`AC-NFR-<AREA>`, `not covered: "<sentence>" — <why>`, `nfr:`, `non-goals:`)
and the `derived:` lines are read as plan.md section 4 and SKILL.md station
0 give them.

selfcheck  plan.md section 4: every deterministic item, by name (`failed_checks`:
           {item, detail}), the predicted tier (section 3), the challengers
           needed, the round-1 read budget, the contract hash (sha256 of the
           JSON block without `dispositions` and `open_questions`) and the
           lists the report and the reviewers read (priority_words,
           context_sentences, conditional_context, foreign_request,
           for_human, red_signals, cmd_sources, spec_mark). --repo defaults
           to the root above the journal, --base to origin/<spec base>, else
           <spec base>; --head <rev> (an adopted PR) holds files_to_change to
           merge-base(base, rev)..rev. Exit 2 with `diff_too_large` when
           files_to_change holds more than 20 production files (the JSON is
           still printed). Save it as $EV/plan-selfcheck-w<wave>-r<round>.json.
check      one challenger answer, plan.md section 5. The answer file is named
           plan-w<wave>-r<round>-<agent>[-retry].out (claude, grok,
           antigravity or agy), byte for byte the out.log of
           --run-dir, a finished run_logged.py run of that agent's CLI through
           `preflight.py wrap … --`. --prompt is a prompt that run recorded,
           byte for byte what build_prompt.py --station plan writes for its
           blocks: REQUEST, SPEC and DECISIONS as build_prompt builds them
           from the journal before the seat's `call:` line, PLAN beginning
           with the plan file and naming every issue still open, each
           REQUEST_REF of the spec, a Read budget not under the round's
           (`prompt_sha256`). Else exit 2, as for a repo-root scope without
           tier L and its decision line. Verdicts: CONVERGED, REVISE,
           NEEDS_DECISION, MALFORMED, TRANSPORT (a run that exited non-zero,
           or an empty answer). --previous (from round 2) names the issues
           still open; --no-search-tool with --callers holds PLAN-COMPLETENESS
           to that file's commands and counts, each heading's git grep run
           again on the base (caller_count). A Claude or Grok run under
           effort_needed (high on M and L) is exit 2. Save it as
           $EV/plan-check-w<wave>-r<round>-<agent>[-retry].json.
merge      plan.md sections 6 and 7 on one or two check outputs and the
           selfcheck of the same plan: the round's result, conditions, open
           issues, deadlock type, next read budget and `plan_round_line` (the
           journal line, verbatim); save it as $EV/plan-round-w<k>-r<n>.json.
           It refuses a seat whose run no longer holds its answer or its
           `prompt_sha256`, a TRANSPORT seat, a MALFORMED one not asked again,
           a seat .aas/config takes out, two seats of one provider, a seat of
           an author's provider not checked with --stand-in, and a stand-in on
           tier L, P0, `standin: deny` or a --single round; round 1 when its
           selfcheck fails any item but `not-covered`. --single <reason>: the
           policy reason of a `reviewer_down:` line in force; the line ends
           `(one challenger) challengers=1 — <reason>`. A decision: line closes
           a promoted P2 only when its first class field is big.
oracle-spec
           prints ORACLE.json for gate step 8 from the approved plan (plan.md
           sections 2 and 8): each red->green test (name, ac_ref, test_path,
           cmd, red_signal as one valid `red_signal_amended:` line may replace
           it), unchanged_guards with `pinned_at` from `guard_pinned:`,
           production_paths, --timeout and --setup. It refuses (exit 2,
           nothing on stdout) a plan verify-approved does not approve, a
           red->green test without its `red_seen:` line and red log (an
           adopted PR's `red_seen: adopted <head sha>` aside), an amendment
           that breaks plan.md section 2, and a guard test with no pin.
verify-approved
           the approval part of oracle-spec, for every kind and tier: the
           plan's sha256 is on the newest plan_approved: line, no later line
           voided it, and a CONVERGED plan-round of its contract has its
           plan_round line in the journal before that approval (tier XS or
           S: a PASS selfcheck of the contract). Prints one JSON object
           {result APPROVED|NOT_APPROVED, reasons, plan_sha256, …}.

Exit codes:
  selfcheck    0 PASS, 1 FAIL (failed_checks lists the items), 2 bad input
  check        0 well formed, 1 MALFORMED or TRANSPORT, 2 bad input
  merge        0 a result was computed, 2 bad input
  oracle-spec  0 ORACLE.json printed, 2 refused or bad input
  verify-approved  0 approved, 1 not approved (an unreadable plan or journal
               included; the JSON says why), 2 bad arguments
"""
import argparse
import fnmatch
import glob
import hashlib
import json
import math
import os
import posixpath
import re
import shlex
import subprocess
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:  # one definition of each list: the locked files, the oracle's signals, the gate's path triggers
    import gate_receipt as GR
    import locked_files as LF
    import oracle as ORACLE
    _LOCK_LISTS = {name: getattr(LF, name) for name in ("SENSITIVE", "SCANNER", "HUMAN", "RUNNER", "MANIFEST", "AGENT")}
    _MATCHES, _IS_TEST = LF.matches, LF.is_test
    GENERIC_SIGNALS, COMPILE_RED = ORACLE.GENERIC_SIGNALS, ORACLE.COMPILE_RED
    AREA_WORDS, AREA_SUBSTR, AREA_GLOBS, UI_DIRS = GR.AREA_WORDS, GR.AREA_SUBSTR, GR.AREA_GLOBS, GR.UI_DIRS
    LOCKFILES, ALWAYS_PROMOTED = {n.lower() for n in GR.LOCKFILES}, set(GR.PROMOTE_L)
    UI_STATES = tuple(GR.UI_STATES)
    STANDARD_MANIFEST, MACHINE_SOURCE = GR.STANDARD_MANIFEST, GR.machine_source   # gate.md step 7
    import _docs as DOCS   # which docs are not safe docs, shared with gate_receipt.py embedded()
    DOCS.not_safe, DOCS.EMBED_LINES, DOCS.RUN_ALL_LINES, DOCS.NOT_DOCS, GR.is_production
except (ImportError, AttributeError) as _err:  # fail closed: the lists are the definition
    sys.stderr.write(f"check_plan.py: cannot load the locked-file, oracle, gate or safe-doc definitions: {_err}\n")
    sys.exit(2)

FIELDS = ["summary", "kind", "tier", "tier_reasons", "files_to_change", "invariants_and_edge_cases", "risk_areas",
          "red_green_tests", "unchanged_guards", "production_paths", "changed_signatures", "alternatives_rejected",
          "dispositions", "open_questions"]
OPTIONAL_FIELDS = ("external_consumers",)   # required when API or DATA is active (section 2)
NOT_CONTRACT = ("dispositions", "open_questions")
KINDS = ("behaviour", "refactor", "config", "docs")
TIERS = ("XS", "S", "M", "L")
AREAS = ("DATA", "API", "PERF", "RELY", "OBS", "SEC", "PRIV", "MONEY", "ROLLOUT", "DEP", "INFRA", "UI")
MAY_PROMOTE = {"DATA", "API", "ROLLOUT"}   # promoted only as the plan declares: real data, breaking, no flag-off
EDGES = ("empty", "bounds", "long-input", "symlink", "concurrency", "mid-failure")
# plan.md section 2, the edge table: an edge is required by the plan's kind (not on tier XS) or by an active area.
EDGE_NEEDS = {"empty": ({"behaviour"}, {"DATA", "API", "SEC", "PRIV", "UI"}),
              "bounds": ({"behaviour"}, {"DATA", "API", "PERF", "MONEY"}),
              "long-input": (set(), {"API", "SEC", "DATA", "OBS", "UI"}),
              "symlink": (set(), {"SEC"}),
              "concurrency": (set(), {"DATA", "RELY", "PERF", "MONEY"}),
              "mid-failure": (set(), {"DATA", "RELY", "MONEY", "PRIV", "ROLLOUT", "INFRA"})}
NFR_AREAS = ("PERF", "RELY", "PRIV")       # each active one needs an `AC-NFR-<AREA>:` target on the spec line
NFR_FIELD_AREAS = ("PERF", "RELY", "UI", "DATA")   # each active one needs the spec line's `nfr:` field
CONSUMER_AREAS = ("API", "DATA")            # each active one needs the plan's `external_consumers`
PROOF_SPEC = re.compile(r"^proof:[A-Za-z0-9._-]+$")   # a visual entry's test_path may name its proof capture
NA = re.compile(r"^\s*N/A\s*(?:—|--|-)\s*(\S.*)$", re.S)
OBLIGATION = re.compile(r"(?i)\b(add|fix|must|should|shall|when|if|ensure)\b")
OUT_OF_SCOPE = re.compile(r'^out of scope per\s+"(.+)"', re.S)
# plan.md section 4, `not-covered`: a sentence that only gives context. `when` and `if` are allowed in it; a request
# word, a leading verb that asks for a change, a question or an exclamation is not.
CONTEXT_WHY = re.compile(r"^context \((describes current behaviour|reproduction step|background|conditional)\)\s*$")
REQUEST_WORDS = re.compile(r"(?i)\b(must|should|shall|need|needs|needed|please|want|wants|wanted|make|add|fix|remove|"
                           r"change|support|allow|ensure|expect|expects|expected|supposed|has to|have to|are to|is to|"
                           r"required|require|requires|would|like|wish|hope|prefer|ideally|ought|goal|"
                           r"cần|phải|hãy|nên|muốn|vui lòng|làm ơn|thêm|sửa|xóa|xoá|đổi|cho phép|hỗ trợ)\b")
WHEN_IF = re.compile(r"(?i)\b(when|if)\b")   # on tiers M and L such a context sentence also needs a challenger's quote
CHANGE_VERBS = {"add", "fix", "make", "remove", "change", "support", "allow", "ensure", "update", "implement", "rename",
                "refactor", "replace", "prevent", "avoid", "stop", "handle", "reject", "validate", "return", "raise",
                "throw", "show", "display", "hide", "enable", "disable", "use", "let", "keep", "set", "move", "migrate",
                "convert", "document", "log", "expose", "limit", "restrict", "require", "improve", "optimize",
                "optimise", "increase", "decrease", "reduce", "bump", "upgrade", "downgrade", "delete", "drop",
                "include", "exclude", "accept", "sort", "filter", "cache", "retry", "warn", "notify", "redirect",
                "block", "write", "do", "don't", "never", "always", "try", "can", "could", "would", "will", "let's"}
# plan.md section 4, `not-covered`: a sentence that starts with one of these English imperative verbs (base form) is a
# request, never context. Stative and descriptive openers (be, is, was, has, seem, describe, appear, contain, know,
# mean, see, note…) and failure words (crash, fail, hang, freeze) are not on the list. A first word followed by `:` is
# a label, and a first word whose next word (or the one after a noun) is a copula, an auxiliary or a descriptive verb
# form (`Export is broken`, `Save button does nothing`, `Upload fails`) is a noun subject; neither is an imperative.
IMPERATIVE_VERBS = frozenset("""
accept access activate adapt adjust align analyse analyze animate annotate append apply approve archive arrange ask
assert assign attach audit authenticate authorize authorise backfill ban batch bind bookmark boost bring browse buffer
build bundle calculate call cancel cap capture catch center centre check choose clamp clarify classify clean clear click
clip clone close collapse collect combine commit compare compile complete compress compute configure confirm connect
consider consolidate copy correct count cover create crop cut debounce decode decouple deduplicate dedupe defer define
delay deliver deny deploy deprecate derive design detect determine disallow discard disconnect dismiss distinguish
download drag draw dump duplicate edit eliminate embed emit empty encode encrypt enforce enlarge enqueue enter escape
estimate evaluate execute exit expand expire explain export extend extract fetch fill finalize finalise find finish flag
flatten flip flush focus fold force fork format forward free gate generate get give go grant group guard guarantee hash
highlight hold honor honour ignore import indent index inform inject insert inspect install instrument integrate
introduce invalidate invert invoke isolate join jump kill label launch lift link list load localize localise lock lower
maintain map mark mask match maximize maximise measure merge minimize minimise mirror mock modify monitor mount mute name
narrow navigate normalize normalise obfuscate observe omit open order output override pack paginate parallelize parse
pass paste patch pause persist pick pin place play poll populate port post precompute prefetch prefill preload prepend
preserve press preview print prioritize prioritise process profile prompt propagate protect provide prune publish pull
purge push put query queue quote randomize rebuild recalculate receive recompute record recover redact redesign refresh
register reindex release reload remember render reopen reorder repair repeat rephrase reply report request reset resize
resolve respect restart restore resume retain reuse revert review revoke rewrite rotate round route run sanitize
sanitise save scale scan schedule scroll search secure select send separate serialize serialise serve settle share shift
shorten shrink shuffle shut sign simplify skip snap specify split squash stabilize stage standardize standardise start
stash store stream strip structure style submit subscribe substitute suggest sum summarize summarise suppress swap switch
sync synchronize synchronise tag take tap test throttle tighten toggle track transform translate trim trigger truncate
tune turn type unblock uncheck undo unify uninstall unlock unmount unpin unsubscribe unwrap upload verify view wait watch
wire wrap zip zoom email e-mail mail ping contact notify alert""".split()) | {v for v in CHANGE_VERBS if v.isalpha()}
COPULA_AUX = frozenset("""is are was were be been being am has have had does do did isn't aren't wasn't weren't hasn't
haven't hadn't doesn't don't didn't can't cannot couldn't won't wouldn't shouldn't may might seems seem seemed looks
appears gets got becomes became stays fails failed works worked crashes crashed breaks broke hangs hung freezes froze
returns returned shows showed throws threw takes took stops stopped""".split())
DETERMINERS = frozenset("""the a an this that these those it them all every each any some no my your our their his her
its me us him one both either""".split())
# Words skipped before the first word is read (`Also export …`, `Kindly, save …`), descriptive verb forms that make
# the word before them a noun subject (`Export runs nightly`, `Sign-in uses OAuth`), their plural forms after a plural
# noun (`Open source projects use …`), and the words after which a past form is a participle (`results returned by`)
LEAD_ADVERBS = frozenset("""also then just kindly additionally please pls plz simply now next finally lastly first
firstly second secondly third thirdly and or but so plus instead otherwise maybe perhaps quickly really definitely
absolutely optionally furthermore moreover afterwards again still thus therefore hence basically actually honestly
seriously urgently asap ok okay oh hey hi hello sir team guys""".split())
SUBJECT_VERBS = frozenset("""uses runs happens occurs exists depends relies belongs lives sits comes goes means contains
consists behaves refers lacks ignores opens closes skips produces creates generates misses loses arrives disappears
overflows flickers lags""".split())
PLURAL_VERBS = frozenset("""use run happen occur exist depend rely belong live sit come go mean contain consist behave
refer lack ignore open close skip produce create generate miss lose are were have do don't did didn't fail crash break
hang freeze work show return throw take stop seem look appear get become stay""".split())
PARTICIPLE_NEXT = frozenset(("by", "from", "via", "through"))
CLAUSE_END = re.compile(r"[,;:(—–]|\s-\s")
WORD_TOKEN = re.compile(r"[^\W\d_][\w'’-]*", re.U)
# plan.md section 4, the request prose: what is not a sentence of the request (an issue template's labels, attestation
# checklists, logs and stack traces) is left out before the sentences are split, with fenced code and HTML comments.
TEMPLATE_LABELS = frozenset((
    "steps to reproduce", "to reproduce", "reproduction steps", "repro steps", "steps to repro", "how to reproduce",
    "steps", "expected behavior", "expected behaviour", "expected result", "expected results", "expected",
    "actual behavior", "actual behaviour", "actual result", "actual results", "actual", "current behavior",
    "current behaviour", "describe the bug", "bug description", "description", "summary", "environment",
    "additional context", "additional information", "context", "screenshots", "screenshot", "logs", "log", "version",
    "versions", "desktop (please complete the following information)",
    "smartphone (please complete the following information)",
    "is your feature request related to a problem? please describe.",
    "is your feature request related to a problem? please describe", "describe the solution you'd like",
    "describe alternatives you've considered", "proposed solution", "alternatives", "motivation", "notes",
    "system info", "platform", "device", "os", "browser"))
REPRO_LABELS = frozenset({"steps to reproduce", "to reproduce", "reproduction steps", "repro steps", "steps to repro",
                          "how to reproduce"})
HEADING = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(.*?)[ \t#]*$")
ATTESTATION = re.compile(r"^\s*[-*+]\s*\[[ xX]\]\s*(?:I\b|I['’](?:ve|m|d)\b)")
LOG_LINE = re.compile(
    r"^\s*(?:Traceback \(most recent call last\):|File \"[^\"]*\", line \d+|at [\w$.<>/\[\]-]+\s*\(.*:\d+(?::\d+)?\)\s*$"
    r"|at [^\s()]+:\d+:\d+\s*$|\.\.\. \d+ more\s*$|#\d+\s+0x[0-9a-fA-F]+|goroutine \d+ \[|thread '[^']*' panicked at"
    r"|\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}|\[?\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\]?\s|[VDIWEF]/[\w.$-]+\s*\(\s*\d+\s*\):"
    r"|(?:DEBUG|INFO|WARN|WARNING|ERROR|FATAL|TRACE|CRITICAL)\b[:\]\s]|\[(?:DEBUG|INFO|WARN|WARNING|ERROR|FATAL|TRACE)\]"
    r"|(?:[A-Za-z_][\w$]*\.)*[A-Z][\w$]*(?:Error|Exception)(?::\s|\s*$)|\$ |>>> |E\s{2,}\S)")
# plan.md section 4: a request mostly in another language than English or Vietnamese (less than half of its words
# are ASCII or Vietnamese; each CJK, kana, Hangul, Thai, Lao, Khmer or Myanmar character counts as a word).
VI_LETTERS = set("àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
                 "ÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴĐ")
SCRIPT_WORD = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af"
                         r"\uf900-\ufaff]|[^\W_]+", re.U)
# M13 (plan.md section 4): a Latin-script sentence in Spanish, French, German, Portuguese, Italian, Indonesian or Dutch
# holds their function words (none of them an English word, a locale code or a file extension); English stopwords
# are counted against them
FOREIGN_FUNCTION = frozenset("""el la los las del una unos unas por para como con que este esta estos estas también pero porque cuando donde muy sobre
entre hasta desde lo se sus le les des du une est sont pour avec dans sur pas ne vous nous il elle ils qui ce cette
ces mais ou très merci der das den dem ein eine einen einem und ist sind nicht für auf bitte sie ich wir auch als
oder aber zu von im vom zum zur wenn dass noch uma da das na nos não são mais você obrigado obrigada lo gli della
dello delle degli nel nella nei che è sono uno alla alle anche questo questa perché grazie prego yang dan di ke dari
untuk dengan itu tidak akan bisa harus juga atau pada dalam saya kami kita mohon tolong sudah belum agar supaya jika
kalau het een niet voor zijn ook deze dit wordt worden maar bij naar alstublieft graag uit""".split())
FOREIGN_PHRASE = re.compile(r"(?i)\b(?:por favor|per favore|s'il vous pla[iî]t|bitte sch[öo]n|por gentileza)\b")
ENGLISH_STOP = frozenset("""the a an and or of to in on at for with from by is are was were be been it this that these
those as not no but if when then so we you i they he she my our your their its should must can will would please do
does did have has had there which what who all any some into out up about after before than also just only""".split())
VI_ONLY = set(ch for ch in VI_LETTERS if ord(ch) > 0xff)   # Vietnamese letters outside Latin-1 (ả, ạ, ă, đ, ơ, ư, …)
# Common Vietnamese function words as written without their marks (không, được, cho, của, nhưng, với,
# thêm, sửa, này, như, phải, cũng, nếu, thì, là, và, các, một); mostly_vietnamese counts them against ENGLISH_STOP
VI_FUNCTION = frozenset("""khong duoc cho cua nhung voi them sua nay nhu phai cung neu thi la va cac mot""".split())
FOR_HUMAN = re.compile(r"^for the human\b")
# review.md §"Severity" (plan.md section 6 points there): a P2 that states one of these defects is a mislabelled P1;
# nothing else promotes a P2 (check_review.py imports this through p2_promotes)
DEFECT_SIGNALS = (
    r"crash(?:es|ed|ing)?", r"panics?", r"segfaults?", r"hangs?", r"freez(?:es|ing)", r"froze", r"infinite loop",
    r"(?:unhandled |uncaught )?exceptions?(?! (?:of|to)\b)", r"tracebacks?", r"null (?:pointer|dereference)", r"TypeError",
    r"data loss", r"los(?:es?|ing|t) (?:the |user |their |its )?(?:data|records?|rows?|writes?|updates?)",
    r"corrupt(?:s|ed|ion|ing)?", r"wrong (?:results?|values?|outputs?|totals?|answers?|amounts?|counts?|prices?)",
    r"incorrect(?:ly)?", r"miscalculat\w*", r"off[- ]by[- ]one", r"regress(?:es|ed|ions?)",
    r"silently (?:fails?|ignores?|drops?|swallows?|discards?)", r"fails? silently", r"breaking change",
    r"breaks? (?:the |existing |every |all )?(?:build|callers?|clients?|compatibility|backward|tests?|API|contract)",
    r"security", r"vulnerab\w*", r"exploit\w*", r"injection", r"XSS", r"CSRF", r"SSRF", r"path traversal",
    r"auth(?:entication|orization)? bypass", r"privilege escalation", r"leak(?:s|ed|ing|age)?",
    r"race(?: condition)?s?", r"data races?", r"deadlocks?", r"WCAG", r"(?:insufficient|low|poor|failing) contrast",
    r"contrast (?:ratio |is )?(?:fails?|failures?|too low|below)", r"keyboard (?:traps?|failures?|"
    r"inaccessible|unreachable|users? cannot)", r"not (?:reachable|operable) (?:by|with|from) (?:the )?keyboard",
    r"AC-(?:\d+|NFR-[A-Z]+) (?:fails|failed|is (?:not met|unmet|broken|violated)|regresses|no longer holds)",
    r"(?:fails|breaks|violates|does not (?:meet|satisfy)|contradicts) AC-(?:\d+|NFR-[A-Z]+)",
    r"(?:oracle|red_signal) (?:never|cannot|can't|does not|would not) (?:fails?|go(?:es)? red|appears?)")
DEFECT = re.compile(r"(?i)(?<![\w/.-])(?:" + "|".join(DEFECT_SIGNALS) + r")(?![\w/-])")
# "no security impact", "not a data loss issue": a defect word that says the defect is absent
NO_DEFECT = re.compile(r"(?i)\b(?:no|not an?|without|zero)\s+(?:[\w-]+\s+){0,3}?(?:impact|issue|risk|concern|problem|"
                       r"implication|effect)s?\b")
# gate.md step 7: where a test `cmd` comes from: a machine-readable source of the repo, or the toolchain's default
CMD_SOURCE_FILES = re.compile(r"(?:^|/)(?:package\.json|deno\.jsonc?|[Mm]akefile|GNUmakefile|[Jj]ustfile|\.justfile|"
                              r"Taskfile(?:\.dist)?\.ya?ml|[^/]+\.mk|build\.gradle(?:\.kts)?|settings\.gradle(?:\.kts)?|pom\.xml|build\.sbt|"
                              r"pyproject\.toml|tox\.ini|noxfile\.py|setup\.cfg|pytest\.ini|Cargo\.toml|go\.mod|"
                              r"Package\.swift|Gemfile|Rakefile|composer\.json|mix\.exs|pubspec\.yaml|CMakeLists\.txt|"
                              r"meson\.build|[^/]+\.(?:csproj|fsproj|sln)|BUILD(?:\.bazel)?|MODULE\.bazel|WORKSPACE)$"
                              r"|(?:^|/)\.github/workflows/[^/]+\.ya?ml$|^\.gitlab-ci\.yml$|(?:^|/)\.circleci/config\.ya?ml$|"
                              r"^azure-pipelines\.yml$|^bitbucket-pipelines\.yml$|^\.aas/config$|^\.autofactory/config\.toml$")
CMD_DEFAULT = re.compile(r"^(?:\S+/)?(?:cargo|go|swift|pytest|py\.test|maestro|xcodebuild|flutter|dart|dotnet|mix|deno|"
                         r"mvnw?|sbt|ctest|bazel|bazelisk|rspec|phpunit)\b|^(?:\S+/)?(?:node|bun)\s+--?test\b|"
                         r"^(?:\S+/)?python[\d.]*\s+(?:-\S+\s+)*-m\s+(?:unittest|pytest)\b")
SCRIPT_CMD = re.compile(r"^(?:(?:ba|z)?sh|python[\d.]*|node|ruby|perl)?\s*(?:-\S+\s+)*(?:\./)?"
                        r"([\w.\-/]+\.(?:sh|py|js|mjs|cjs|ts|rb|pl))(?:\s|$)")
CMD_INFER = ((re.compile(r"^(?:npm|npx|yarn|pnpm|bun)\b"), ("package.json",)),
             (re.compile(r"^(?:g?make)\b"), ("Makefile", "makefile", "GNUmakefile")),
             (re.compile(r"^just\b"), ("justfile", "Justfile", ".justfile")),
             (re.compile(r"^task\b"), ("Taskfile.yml", "Taskfile.yaml")),
             (re.compile(r"^(?:\./)?gradlew?\b"), ("build.gradle", "build.gradle.kts", "settings.gradle",
                                                   "settings.gradle.kts")),
             (re.compile(r"^tox\b"), ("tox.ini",)), (re.compile(r"^nox\b"), ("noxfile.py",)),
             (re.compile(r"^(?:bundle|rake)\b"), ("Gemfile", "Rakefile")),
             (re.compile(r"^(?:composer|vendor/bin/)"), ("composer.json",)))
# plan.md section 2: a red_signal the oracle would class compile_red — its COMPILE_RED list, and the messages
# whose output line carries one of those (`cannot import name` comes with ImportError, `No module named` with
# ModuleNotFoundError, `invalid syntax` with SyntaxError, `Cannot find name` with error TS…, a Rust `cannot find
# value` with error[E…], Kotlin's `Unresolved reference`, Swift's `cannot find '…' in scope`)
SIGNAL_COMPILE_RED = [re.compile(p) for p in COMPILE_RED] + [re.compile(p, re.I) for p in (
    r"cannot import name", r"no module named", r"attempted relative import", r"invalid syntax", r"unexpected indent",
    r"unindent does not match", r"unexpected EOF while parsing", r"was never closed", r"unterminated string literal",
    r"cannot find name", r"has no exported member", r"does not provide an export named", r"module not found",
    r"failed to resolve", r"cannot find (?:value|function|type|struct|macro|crate|trait|module)\b",
    r"unresolved (?:import|reference)", r"cannot find '[^']*' in scope", r"no such module", r"package \S+ does not exist",
    r"imported and not used", r"could not resolve", r"is not a known (?:element|property)")]


def compile_signal(signal):
    """The red_signal is a compiler or import message (SIGNAL_COMPILE_RED): a test red for it is compile_red."""
    return any(p.search(signal) for p in SIGNAL_COMPILE_RED)


# M12, plan.md section 2: lines a test runner prints whatever the failure (or on a pass too); an amended red_signal is
# never quoted from one. ANSI colour codes are left out before any comparison of a red log.
RUNNER_BOILERPLATE = re.compile(
    r"^\s*(?:\S.*\s\.\.\.\s*(?:FAIL|FAILED|ERROR|ok|OK|PASS|PASSED|skipped\b.*|expected failure)\s*$"   # unittest -v echo
    r"|Ran \d+ tests? in\b|(?:FAILED|OK)\s*(?:\(.*\))?\s*$|(?:FAIL|ERROR):\s+\S+(?:\s+\(.*)?$"
    r"|[=\-_*#~.+<>|\s]{3,}$|[=_-]{3,}\s.*\s[=_-]{3,}$|\S+::\S+.*\b(?:PASSED|FAILED|ERROR|XFAIL|XPASS)\b"            # pytest
    r"|(?:FAILED|ERROR)\s+\S+::|short test summary info|\d+ (?:passed|failed|errors?)\b.*\bin [\d.]+s"
    r"|---\s+(?:FAIL|PASS):\s+\S+|(?:FAIL|ok)\s+\S+\s+[\d.]+s\s*$|(?:FAIL|PASS|ok)\s*$|exit status \d+\s*$"     # go
    r"|[✕✓×√✗✘]\s|Tests?:\s+\d+|Test Suites?:\s+\d+|Snapshots:\s+\d+|Time:\s+[\d.]+|Ran all test suites"  # jest
    r"|\d+ (?:passing|failing|pending)\b|test result: |running \d+ tests?|failures:\s*$|error: test failed"
    r"|Tests run: \d+|BUILD (?:FAILED|SUCCESSFUL)|Executed \d+ tests?|Test Suite '.*' (?:failed|passed)"
    r"|\[\s*(?:FAILED|PASSED|OK|RUN)\s*\]|make(?:\[\d+\])?: \*\*\*|npm (?:ERR!|error)|Process completed with exit code)",
    re.I)
FAILURE_MARKER = re.compile(
    r"(?i)assert|error|exception|expected|actual|\bgot\b|\bwant\b|\bbut was\b|!=|==|\bto (?:be|equal|match|"
    r"contain|have|throw)|mismatch|differ|not raised|not equal|panic|unexpected|should|toBe|toEqual|failed:|failure:")
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")


def plain(text):
    """The text without ANSI escape sequences (colours, cursor moves)."""
    return ANSI.sub("", text)


# plan.md section 3: words of a security hole, data loss, a money error or an outage; P2 or P3 fails on them
PRIORITY_WORDS = {
    "security": r"security|vulnerab\w*|exploit\w*|CVE-\d{4}-\d+|injection|XSS|CSRF|SSRF|privilege escalation|"
                r"auth\w* bypass|(?:credential|password|token|secret)s? (?:leak|expos)\w*|"
                r"other (?:users|tenants|customers)'s?|another (?:user|tenant|customer)'s|accepts? any password|"
                r"(?:token|link|session|password|key|cookie|credential)s? (?:\w+ )?never expire[sd]?|"
                r"bảo mật|lỗ hổng|rò rỉ",
    "data loss": r"data loss|(?:lose|loses|lost|losing) (?:\w+ ){0,2}data|data corruption|corrupt\w*|wipe[sd]?|"
                 r"delet\w* (?:\w+ ){0,2}(?:all|every)|overwrit\w*|mất dữ liệu|hỏng dữ liệu",
    "payment": r"payments?|billing|overcharg\w*|double[- ]charg\w*|charged twice|"
               r"charg\w* (?:\w+ ){0,3}(?:twice|again)|refunds?|thanh toán|hoàn tiền",
    "outage": r"outage|downtime|(?:site|service|server|app|api|production) (?:is |was )?down|"
              r"crash\w* (?:\w+ ){0,2}(?:on launch|on start(?:up)?|for all|for every)|sập|ngừng hoạt động",
}
PRIORITY_RE = {k: re.compile(r"(?i)(?<![\w./-])(?:" + v + r")(?![\w/-]|\.\w)") for k, v in PRIORITY_WORDS.items()}
STATED_PRIORITY = re.compile(r"(?i)\bP[0-3]\b|priorit|severity|ưu tiên")
POLICY_DOWN = ("not in providers", "file access not confined",   # reviewers.md: a seat empty by policy
               "web search not accepted")
ROOT_SCOPE = re.compile(r"^[./*]*$")
RED_SEEN = re.compile(r"^(.+?)\s+([0-9a-fA-F]{7,64})\s+exit\s+(-?\d+)\s*$", re.S)
ADOPTED = re.compile(r"^adopted\s+([0-9a-fA-F]{7,64})$")   # P1: an adopted PR's commits stand as station 3's
CHECK_IDS = ["PLAN-SPEC", "PLAN-SCOPE", "PLAN-SEC", "PLAN-TEST", "PLAN-ROLLBACK", "PLAN-FEASIBILITY",
             "PLAN-COMPLETENESS", "PLAN-PROD"]
SPEC_FIELDS = ("priority", "kind", "scope", "base")
DOC_EXT = (".md", ".markdown", ".rst", ".adoc")
NOT_SAFE_DIRS = {"res", "assets", "resources", "raw", "testdata", "fixtures", "golden", "snapshots", "schemas", "test",
                 "tests", "__tests__", "spec", "specs", "templates"}
RISK_WORDS = {"sandbox", "hook", "hooks", "auth", "security", "migration", "migrations", "schema", "lock"}
GUARD_CONDITION = "no behaviour change"
VAGUE_CONDITIONS = {"fails", "fail", "passes", "pass", "red", "green", "works", "it works", "it fails", "broken",
                    "fixed", "ok", "error", "test fails", "test passes"}
SEARCH_WORDS = re.compile(r"(?i)\b(git grep|grep|rg|ripgrep|ag|ack|searched|search|find)\b")
# what a documentation PLAN-OMISSION may not name and still be lowered to P2 (review.md §5)
AFFECTS = re.compile(r"\bAC-(?:\d+|NFR-[A-Z]+)\b|(?i:\boracle\b|\bred_signal\b)")
ANSWER_NAME = re.compile(r"^plan-w(\d+)-r(\d+)-([A-Za-z0-9_.]+?)(-retry)?\.out$")
QUESTION = re.compile(r"^\s*(Q\d+):\s*(.+?)\s*((?:\|\s*\(\d+\)\s*[^|]+)+)$", re.S)
ORDER = {"P0": 0, "P1": 1, "P2": 2}
LOOK_CAP = 20   # check_review.py LOOK_CAP: the most changed production files one review may be held to


class BadInput(Exception):
    pass


# ---------------------------------------------------------------- reading

def read_bytes(path, what):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError as err:
        raise BadInput(f"cannot read {what} {path}: {err.strerror}")


def read_text(path, what):
    return read_bytes(path, what).decode("utf-8", "replace")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def norm(text):
    return " ".join(str(text).split())


def load_plan(path):
    raw = read_bytes(path, "the plan")
    text = raw.decode("utf-8", "replace")
    blocks = list(re.finditer(r"^```json[ \t]*\r?\n(.*?)^```[ \t]*$", text, re.M | re.S))
    if len(blocks) != 1:
        raise BadInput(f"the plan {path} must hold exactly one fenced ```json block (found {len(blocks)})")
    try:
        plan = json.loads(blocks[0].group(1))
    except json.JSONDecodeError as err:  # name the place in the plan file, not in the block
        line = text.count("\n", 0, blocks[0].start(1)) + err.lineno
        raise BadInput(f"the plan's json block does not parse at {path} line {line} column {err.colno}: {err.msg}")
    if not isinstance(plan, dict):
        raise BadInput("the plan's json block must be one JSON object")
    return plan, raw


def contract_hash(plan):
    core = {k: v for k, v in plan.items() if k not in NOT_CONTRACT}
    return sha256(json.dumps(core, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def load_json(path, what):
    try:
        obj = json.loads(read_text(path, what))
    except ValueError as err:
        raise BadInput(f"{what} {path} is not JSON: {err}")
    if not isinstance(obj, dict):
        raise BadInput(f"{what} {path} must be a JSON object")
    return obj


# The journal's one prefix set and entry reader live in _journal.py, shared with build_prompt.py,
# next_step.py, done_check.py, check_review.py and budget.py, so no two scripts disagree on where an entry ends (an
# untimed `call:` or `needs_human:` line does not run into the `request:` or `decision:` above it). The fallback,
# for a copy of this script without _journal.py beside it, is the same set and the same reading.
try:
    import _journal as _JOURNAL
    JOURNAL_PREFIXES = tuple(_JOURNAL.JOURNAL_PREFIXES)
    _JOURNAL.journal_entries, _JOURNAL.known   # the reader this script calls
except (ImportError, AttributeError):
    _JOURNAL = None
    JOURNAL_PREFIXES = (
        "session", "state", "request", "preflight", "derived", "spec", "plan_round", "plan_approved", "steer",
        "snapshot", "gate", "review", "call", "vote_self", "repro", "CI", "exited", "worktree_files", "red_seen",
        "rebased", "guard_pinned", "red_signal_amended", "tmp", "reviewer_down", "reviewer_up", "root_cause",
        "narrowed", "split", "stashed", "audit_rework", "gate_diagnostic", "ladder reset", "no_change", "budget_exceeded",
        "decision", "friction", "needs_human", "unblocked", "merge_verdict", "pr", "handover", "land_queue",
        "land_item", "expand_task")
STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\S*\s+")
ENTRY = re.compile(r"^(?:\d{4}-\d{2}-\d{2}T\S*\s+)?(unblock\[T\d+\]|" + "|".join(
    re.escape(p) for p in sorted(JOURNAL_PREFIXES, key=len, reverse=True)) + r")(?:(?<=\])[ \t]*:?[ \t]?|:\s?)(.*)$")


DECISION_CLASS = re.compile(r"(?<!\S)class(?::\s*|=)(big|small)(?![\w])")   # next_step.py's `decision:` check


def big_decision(text):
    """A `decision:` line's text whose first class field is `big` (`class: big` or `class=big`)."""
    found = DECISION_CLASS.search(text or "")
    return bool(found) and found.group(1) == "big"


def load_journal(path):
    """Return the journal's entries of a known prefix, in order: [(index, prefix, text)], the index that of the
    entry's first line (from 0).

    A line that starts with neither a time stamp nor a known prefix continues the entry above it; a stamped line of
    no known prefix is no entry, and the lines that continue it are dropped with it (_journal.journal_entries).
    """
    text = read_text(path, "the journal")
    if _JOURNAL is not None:
        return [tuple(e) for e in _JOURNAL.journal_entries(text, with_index=True)
                if e[1] is not None and _JOURNAL.known(e[1])]
    entries, current = [], None
    for number, line in enumerate(text.splitlines()):
        found = ENTRY.match(line)
        if found:
            current = [number, found.group(1), found.group(2)]
            entries.append(current)
        elif STAMP.match(line):
            current = None
        elif current is not None:
            current[2] += "\n" + line
    return [(e[0], e[1], e[2].strip()) for e in entries]


def paths_from_journal(journal, repo=None, ev=None):
    jpath = os.path.abspath(journal)
    tasks = os.path.dirname(jpath)
    root = None
    if os.path.basename(tasks) == "tasks" and os.path.basename(os.path.dirname(tasks)) == ".aas":
        root = os.path.dirname(os.path.dirname(tasks))
    evidence = ev or (jpath[:-3] if jpath.endswith(".md") else jpath) + ".evidence"
    return (repo or root), evidence


def spec_mark(entries):
    """The newest `spec:` or `narrowed:` line of the journal — {"line": <its line number, from 1>, "prefix":
    …, "sha256": <hash of its text>} — or None. A selfcheck and a merged round record it; plan_approved: counts only
    a selfcheck or round whose mark is the journal's (approval())."""
    found = [e for e in entries if e[1] in ("spec", "narrowed")]
    if not found:
        return None
    return {"line": found[-1][0] + 1, "prefix": found[-1][1], "sha256": sha256(found[-1][2].strip().encode("utf-8"))}


def newest(entries, prefix):
    found = [e for e in entries if e[1] == prefix]
    return found[-1] if found else None


RESUME = re.compile(r"^\s*blocked\s*→\s*ready\b")
REPLAN_WORDS = re.compile(r"spec\s+chang|re-?plan|SPEC-DRIFT|narrow|steer", re.I)


def replans(state_text):
    """A `state: … → ready` line voids the plan approval unless it is a resume
    from `blocked` (quota, infra, T3, an unblock) whose reason names no re-plan."""
    if not re.search(r"→\s*ready\b", state_text):
        return False
    return not RESUME.search(state_text) or bool(REPLAN_WORDS.search(state_text))


# ---------------------------------------------------------------- the spec line

MARKER = re.compile(r"(?:^|(?<=[\s|;]))(AC-(\d+):|AC-NFR-([A-Z]+):|not covered:|non-goals:|nfr:)")


REQUEST_REF = re.compile(r"[|;]?\s*request_ref=([^\s|;,]+)[,;]?(?:\s+sha256=([0-9a-fA-F]{64})\b)?")
# One `key=value` pair of the line's metadata (author, configuration, continuous_deploy), with an optional
# `(<note>)`, e.g. `continuous_deploy=no (.github/workflows/ci.yml)` or `providers=claude, grok`.
META_PAIR = re.compile(r"(?:[|;,]\s*)*([A-Za-z_][\w.-]*)=[^\s|;,\"=]*(?:,\s*(?![A-Za-z_][\w.-]*=)[^\s|;,\"=]+)*"
                       r"(?:\s*\([^()]*\))?\s*")
NFR_NONE = re.compile(r"^none stated\s*(?:—|--|-)\s*production\.md defaults\.?$", re.I)
# an `nfr:` target: a comparison, a number and a unit (`p95 under 200 ms`, `error rate <= 0.1 %`), or a named policy
NFR_TARGET = re.compile(r"(?i)(?:<=?|>=?|≤|≥|=|\bunder\b|\bbelow\b|\bover\b|\babove\b|\bat most\b|\bat least\b|"
                        r"\bwithin\b)\s*\d+(?:[.,]\d+)?\s*(?:ms|µs|us|s|sec|seconds?|min|minutes?|h|%|rps|qps|req/s|"
                        r"MB|GB|KB|TB|users|rows|items|requests?|calls?|quer(?:y|ies))(?![A-Za-z])")


def meta_keys(text):
    """The keys of `text` when it is only separators and `key=value` pairs (possibly none), else None."""
    pos, keys = 0, []
    text = text.strip()
    while pos < len(text):
        sep = re.match(r"[|;,]\s*", text[pos:])
        if sep and sep.end():
            pos += sep.end()
            continue
        found = META_PAIR.match(text, pos)
        if not found or found.end() == pos:
            return None
        keys.append(found.group(1))
        pos = found.end()
    return keys


def strip_meta(seg):
    """Split a free-text segment into (text, keys of the trailing `key=value` metadata after it)."""
    for found in re.finditer(r"(?<=\s)[A-Za-z_][\w.-]*=", seg):
        keys = meta_keys(seg[found.start():])
        if keys:
            return seg[:found.start()].strip(), keys
    return seg, []


def closing_quote(text, start):
    """The index of the quote that closes the trace opened at `start`: the first later `"` after which only
    separators and `key=value` metadata come before the next marker or the end of the line (a trace may hold
    quotes and marker-like words of its own, never another `| trace:`)."""
    q = text.find('"', start + 1)
    while q != -1 and not re.search(r"\|\s*(?:trace|derived):", text[start:q]):
        nxt = MARKER.search(text, q + 1)
        if meta_keys(text[q + 1:nxt.start() if nxt else len(text)]) is not None:
            return q, nxt
        q = text.find('"', q + 1)
    return None, None


def parse_spec(text):
    raw = text
    refs = REQUEST_REF.findall(text)  # anywhere on the line: before, between or after the ACs
    text = REQUEST_REF.sub(" ", text)
    mark = MARKER.search(text)
    head = text[:mark.start()] if mark else text
    spec = {"raw": raw, "acs": [], "nfr": [], "not_covered": [], "non_goals": None, "nfr_field": [], "errors": [],
            "trailing_keys": []}
    for key in SPEC_FIELDS:
        tail = r"([^\s|;]+(?:\s*,\s*[^\s|;]+)*)" if key == "scope" else r"([^\s|;]+)"
        found = re.search(r"\b" + key + r"\s*[=:]\s*" + tail, head)
        spec[key] = found.group(1).strip("`,") if found else None
    raw_scope = [p.strip() for p in (spec["scope"] or "").split(",") if p.strip()]
    spec["root_scope"] = [p for p in raw_scope if ROOT_SCOPE.match(p)]
    spec["scope_paths"] = [p.rstrip("/") for p in raw_scope]
    spec["request_refs"] = [(name, digest) for name, digest in refs if digest]
    for name, digest in refs:
        if not digest:
            spec["errors"].append(f"request_ref={name} without `sha256=<64 hex>`")
    if "request_ref=" in text:
        spec["errors"].append("request_ref= with no file name")
    while mark:
        nxt = MARKER.search(text, mark.end())
        end = nxt.start() if nxt else len(text)
        seg = text[mark.end():end]
        if mark.group(1).startswith("AC-"):
            nfr = mark.group(3)
            ac = {"id": f"AC-NFR-{nfr}" if nfr else f"AC-{int(mark.group(2))}", "text": seg.strip(), "trace": None,
                  "derived": None}
            tr = re.search(r"\|\s*(trace|derived):\s*", seg)
            if tr:
                ac["text"] = seg[:tr.start()].strip()
                opening = mark.end() + tr.end()
                if tr.group(1) == "derived":
                    value, keys = strip_meta(seg[tr.end():].strip().rstrip("|;,").strip())
                    spec["trailing_keys"] += keys
                    ac["derived"] = value if nfr and value else None
                elif text[opening:opening + 1] == '"':
                    close, after = closing_quote(text, opening)
                    if close is not None:          # read to the closing quote; the trace may hold markers
                        ac["trace"] = text[opening + 1:close]
                        spec["trailing_keys"] += meta_keys(text[close + 1:after.start() if after else len(text)])
                        nxt = after
            (spec["nfr"] if nfr else spec["acs"]).append(dict(ac, area=nfr) if nfr else ac)
        else:
            seg, keys = strip_meta(seg.strip().rstrip("|;,").strip())
            seg = seg.rstrip("|;,").strip()
            spec["trailing_keys"] += keys
            if mark.group(1) == "not covered:":
                nc = re.match(r'^"(.*)"\s*(?:—|--|-)\s*(.+)$', seg, re.S)
                spec["not_covered"].append({"sentence": nc.group(1), "why": nc.group(2).strip()} if nc
                                           else {"sentence": None, "why": None, "raw": seg})
            elif mark.group(1) == "nfr:":
                spec["nfr_field"].append(seg)
            else:
                spec["non_goals"] = seg
        mark = nxt
    for key in sorted(set(spec["trailing_keys"]) & set(SPEC_FIELDS)):
        spec["errors"].append(f"`{key}=` after the first AC or `nfr:`: kind, priority, scope and base go before both")
    return spec


def sentences(text):
    parts = re.split(r"(?<=[.!?。！？])\s+|\n+", text)
    return [p.strip() for p in parts if re.search(r"\w", p or "")]


def overlaps(a, b):
    a, b = norm(a).rstrip(".!?。！？ "), norm(b).rstrip(".!?。！？ ")
    return bool(a) and bool(b) and (a in b or b in a)


# ---------------------------------------------------------------- the base

class Repo:
    def __init__(self, root, rev):
        if not root or not os.path.isdir(root):
            raise BadInput(f"no repository to check against (give --repo): {root!r}")
        self.root = root
        self.rev = rev
        out = self.git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
        if out is None:
            raise BadInput(f"cannot resolve the base {rev!r} in {root}")
        self.sha = out.decode().strip()
        self._exists = {}

    def git(self, *args):
        proc = subprocess.run(["git", "-C", self.root, *args], capture_output=True)
        return proc.stdout if proc.returncode == 0 else None

    def exists(self, path):
        if path not in self._exists:
            self._exists[path] = self.git("cat-file", "-e", f"{self.sha}:{path}") is not None
        return self._exists[path]

    def show(self, path):
        return self.git("show", f"{self.sha}:{path}") or b""

    def mentions(self, name):
        out = self.git("grep", "-l", "-F", "-e", name, self.sha, "--")
        if out is None:
            return []
        return [line.split(":", 1)[1] for line in out.decode("utf-8", "replace").splitlines() if ":" in line]

    def doc_facts(self):
        """What _docs.not_safe reads of this tree (as gate_receipt.py embedded() reads it): (its files, the
        EMBED_LINES lines, whether a file that is not a doc holds a RUN_ALL_LINES line)."""
        if not hasattr(self, "_doc_facts"):
            tree = (self.git("ls-tree", "-r", "--name-only", self.sha) or b"").decode("utf-8", "replace").splitlines()
            hits = (self.git("grep", "-h", "-I", "-E", DOCS.EMBED_LINES, self.sha, "--") or b"").decode(
                "utf-8", "replace")
            run_all = bool((self.git("grep", "-l", "-I", "-E", DOCS.RUN_ALL_LINES, self.sha, "--", ".",
                                     *DOCS.NOT_DOCS) or b"").strip())
            self._doc_facts = (tree, hits, run_all)
        return self._doc_facts


def open_repo(args, spec, root):
    repo = _open_base(args, spec, root)
    # safe_doc reads the head too (gate_receipt.py reads HEAD): --head when given, else the checkout's HEAD
    for rev in [getattr(args, "head", None) or "HEAD"]:
        try:
            other = Repo(root, rev)
        except BadInput:
            continue
        if other.sha != repo.sha:
            repo.also = [other]
    return repo


def _open_base(args, spec, root):
    if args.base:
        return Repo(root, args.base)
    base = spec.get("base")
    if not base:
        raise BadInput("the spec: line names no base= and no --base was given")
    for rev in (f"origin/{base}", base):
        try:
            return Repo(root, rev)
        except BadInput:
            continue
    raise BadInput(f"cannot resolve origin/{base} or {base} in {root}; give --base")


# ---------------------------------------------------------------- path rules

def words(path):
    return [w for w in re.split(r"[/._-]", path.lower()) if w]


def risk_word(path):
    ws = words(path)
    return any(w in RISK_WORDS for w in ws) or any(a == "merge" and b == "queue" for a, b in zip(ws, ws[1:]))


def locked_pattern(path):
    return any(_MATCHES(path, pats) for pats in _LOCK_LISTS.values())


def is_doc(path):
    return path.lower().endswith(DOC_EXT)


def path_areas(path):
    """The areas of production.md section 1 a path shows, by the gate's own path triggers (gate_receipt.py)."""
    lower, ws, name = path.lower(), set(words(path)), path.lower().rsplit("/", 1)[-1]
    found = {area for area, vocab in AREA_WORDS.items() if ws & vocab}
    found |= {area for area, subs in AREA_SUBSTR.items() if any(s in lower for s in subs)}
    found |= {area for area, globs in AREA_GLOBS.items() if any(fnmatch.fnmatch(name, g.lower()) for g in globs)}
    dirs = [p.lower() for p in path.split("/")[:-1]]
    if any(d in UI_DIRS or d.startswith(("layout-", "drawable-")) for d in dirs) and not _IS_TEST(path):
        found.add("UI")
    if _MATCHES(path, _LOCK_LISTS["MANIFEST"]) or name in LOCKFILES or name.endswith(".lock"):
        found.add("DEP")
    return found


def clean_path(p):
    """Relative, normalised (no `./`, `//`, trailing `/` or `..`), as locked_files.py and the gate require."""
    return isinstance(p, str) and p.strip() == p and p != "" and not p.startswith("/") and "\\" not in p \
        and ".." not in p.split("/") and p == posixpath.normpath(p)


# ---------------------------------------------------------------- selfcheck

class Checks:
    def __init__(self):
        self.failed = []

    def fail(self, item, detail):
        self.failed.append({"item": item, "detail": detail})


def as_list(value):
    return value if isinstance(value, list) else []


def obj_list(value):
    return [v for v in as_list(value) if isinstance(v, dict)]


def nonempty(value):
    return isinstance(value, str) and value.strip() != ""


def is_guard(test):
    """A guard entry whose file the task adds or changes (an `existing_unchanged` test is in neither list)."""
    return norm(test.get("red_condition", "")).lower().rstrip(".") == GUARD_CONDITION \
        and test.get("existing_unchanged") is not True


def is_red_green(test):
    return not test.get("existing_unchanged") and not test.get("visual") and not is_guard(test)


def na_reason_ok(text):
    found = NA.match(text) if isinstance(text, str) else None
    return bool(found) and len(re.findall(r"\w+", found.group(1))) >= 3


def parse_questions(plan):
    out, bad = {}, []
    for q in as_list(plan.get("open_questions")):
        found = QUESTION.match(q) if isinstance(q, str) else None
        if not found:
            bad.append(str(q)[:80])
            continue
        options = [int(n) for n in re.findall(r"\|\s*\((\d+)\)", found.group(3))]
        out[found.group(1)] = options
        if len(options) < 2:
            bad.append(found.group(1))
    return out, bad


# production.md, DATA: expand → migrate → contract. A migration that drops, renames, retypes or truncates a column,
# field or table is the contract step, its own task after a merged expand step. In a diff (--head) it is what
# static_check.py's DATA-002 finds (its check, read here); in a plan, before the code exists, the words of a DATA file's
# `responsibility` or of the DATA area's `how`: DROP_CODE (the code forms of DATA-002: DROP COLUMN/TABLE, RENAME,
# TRUNCATE, ALTER … TYPE, SET NOT NULL, Rails, Django, Alembic, Knex, Laravel forms) or DROP_WORDS (prose).
DROP_CODE = re.compile(r"(?i)\bdrop\s+column\b|\brename\s+column\b|\balter\s+table\b[^;]*?\bdrop\b|"
                       r"\b(?:remove|rename)_columns?\b|\b(?:Remove|Rename)Field\b|\b(?:drop|rename)_?column\b|"
                       r"\b(?:removeColumn|renameColumn|dropColumns?)\b|\balter_column\b[^)\n]*\bnew_column_name\b|"
                       r"\bdrop\s+table\b|\btruncate\b|\b(?:alter|modify)\s+column\b[^;\n]*\b(?:type|not\s+null)\b|"
                       r"\bset\s+not\s+null\b|\bchange_column(?:_null)?\b|\bdrop_?table\b|\bSchema::drop|"
                       r"\b(?:DeleteModel|DropTable)\b|\balter_column\b[^)\n]*\b(?:type_|nullable\s*=\s*False)")
DROP_WORDS = re.compile(r"(?i)\b(?:drop(?:s|ped|ping)?|remov(?:e|es|ed|ing)|renam(?:e|es|ed|ing)|delet(?:e|es|ed|ing)|"
                        r"truncat(?:e|es|ed|ing))\b(?:[^\w.;]+\w+){0,4}?[^\w.;]+(?:columns?|fields?|attributes?|tables?)\b|"
                        r"\b(?:columns?|fields?|attributes?|tables?)\b(?:[^\w.;]+\w+){0,3}?[^\w.;]+"
                        r"(?:drop(?:s|ped)?|remov(?:e|es|ed)|renam(?:e|es|ed)|delet(?:e|es|ed)|truncat(?:e|es|ed))\b|"
                        r"\b(?:chang|alter)\w*\b(?:[^\w.;]+\w+){0,4}?[^\w.;]+(?:type|not\s+null)\b")
# `expand_task: <slug|PR #n> — <what it expanded>` (its first line); the ref read as static_check.py's EXPAND_REF
EXPAND_TASK = re.compile(r"(?:PR\s*#([1-9]\d*)|#([1-9]\d*)|([a-z0-9][a-z0-9-]{0,39})) — \S.*")
# A human's set-aside of DATA-002 before any code, as gate_receipt.py reads one at the gate (`<path>:<line>` there)
SET_ASIDE = re.compile(r"set aside DATA-002 at (\S+?)(?::\d+)? — \S.*", re.I)
def prisma_removed_fields(diff_text):
    """Field names of a `*.prisma` diff's removed lines (`-  name  Type …`) that no added line declares again."""
    field = re.compile(r"^\s*([A-Za-z_]\w*)\s+[A-Za-z_]\w*(?:\[\])?\??(?:\s|$)")
    gone, back = set(), set()
    for line in diff_text.splitlines():
        if line.startswith(("---", "+++")) or not line[:1] in "+-":
            continue
        m = field.match(line[1:])
        if not m or m.group(1) in ("model", "enum", "type", "view", "generator", "datasource"):
            continue
        (gone if line[0] == "-" else back).add(m.group(1))
    return sorted(gone - back)


def static_check():
    """static_check.py beside this script, which holds the gate's rule for an expand step (expand_merged) and for the
    table and column names of a change (data_names); None when it cannot be imported (nothing is then cleared)."""
    try:
        import static_check as SC  # noqa: E402
        SC.expand_merged, SC.data_names  # noqa: B018  the two functions this script calls
    except (ImportError, AttributeError):
        return None
    return SC


def drop_names(text):
    """The table and column names a drop or rename names (static_check.data_names, prose words included)."""
    sc = static_check()
    try:
        return sorted(sc.data_names(text or "", prose=True)) if sc else []
    except (TypeError, ValueError, re.error):
        return []


def expand_merged(repo, text, names):
    """(ref, None) when static_check.expand_merged, the rule that clears DATA-002 at the gate, finds the `expand_task:`
    entry `text` merged on the base, its commit changing a migration or schema file, and the entry naming one of the
    table or column `names`; else (None, why not), also when static_check.py is missing or answers in another form."""
    sc = static_check()
    if sc is None:
        return None, "static_check.py beside check_plan.py has no expand_merged and data_names"
    try:
        shown, problem = sc.expand_merged(repo.sha, str(text or ""), list(names), repo=repo.root)
    except (TypeError, ValueError, AttributeError, OSError, subprocess.CalledProcessError) as err:
        return None, f"static_check.py expand_merged failed ({err})"
    if isinstance(shown, str) and shown and problem is None and names:
        return shown, None
    return None, f"{shown or str(text or '').split(chr(10))[0][:40]} {problem or 'names no table or column'}"


def set_aside_paths(entries):
    """{path: "N<k>"} for each `needs_human: set aside DATA-002 at <path>[:<line>] — <why>` (the k-th `needs_human:`
    entry) that an approval closes: `unblocked: N<k>[, N<k>…] — approved by <human>`, exactly build_prompt.is_approval's
    form. build_prompt.py missing: none (no set-aside is read without it)."""
    try:
        from build_prompt import is_approval  # noqa: E402
    except ImportError:
        return {}
    asked = [e[2] for e in entries if e[1] == "needs_human"]
    closed = set()
    for e in entries:
        if e[1] == "unblocked" and is_approval(e[2]):
            closed |= {int(k) for k in re.findall(r"N(\d+)", e[2].split(" — approved by", 1)[0])}
    out = {}
    for k, text in enumerate(asked, 1):
        m = SET_ASIDE.fullmatch(text.split("\n", 1)[0].strip())
        if m and k in closed:
            out.setdefault(m.group(1), f"N{k}")
    return out


def head_drop_hits(repo, start, head, paths):
    """{path: [(evidence, {table and column names})]} of the diff start..head (an adopted PR): one item per DATA-002
    finding of static_check.check (the gate's reading, each with its own names, as the gate clears each finding) and,
    for a DATA path with none, one for its added lines DROP_CODE matches or a Prisma field removed (names read from
    every added line of the file)."""
    out = {}
    sc = static_check()
    if sc is not None:
        sc.REPO = repo.root
        try:
            findings = sc.check(start, head)[0]
        except Exception:  # noqa: BLE001  the DROP_CODE reading below still runs (never fewer hits)
            findings = []
        for f in findings:
            if isinstance(f, dict) and f.get("rule") == "DATA-002" and f.get("path"):
                out.setdefault(f["path"], []).append((f"DATA-002 at {f['path']}:{f.get('line')}",
                                                      {str(n).lower() for n in f.get("names") or []}))
    for path in paths:
        text = (repo.git("diff", "--no-renames", "-U0", start, head, "--", path) or b"").decode("utf-8", "replace")
        added = [ln[1:] for ln in text.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
        hits = [ln.strip()[:80] for ln in added if DROP_CODE.search(ln)]
        if path.lower().endswith(".prisma"):
            hits += [f"Prisma field {name} removed" for name in prisma_removed_fields(text)]
        if hits and path not in out:
            out[path] = [(hits[0], set(drop_names("\n".join(added))))]
    return out


def expand_contract_problem(plan, entries, repo, head_hits=None):
    """None, or why the plan needs the merged expand step. A planned DATA file (not a test, not a doc) whose
    `responsibility` drops or renames a column or field (DROP_WORDS or DROP_CODE), an active DATA area whose `how` says
    so, or (--head) a diff line that does (head_drop_hits), is cleared only as the gate clears DATA-002: an
    `expand_task: <slug|PR #n> — <what it expanded>` journal line that static_check.expand_merged clears for the table
    or column that drop names (drop_names), or a human's closed set-aside (set_aside_paths) of its file (of every
    planned DATA file, for the DATA area). A vote never clears it."""
    data_files = [e.get("path") for e in obj_list(plan.get("files_to_change")) if clean_path(e.get("path"))
                  and "DATA" in path_areas(e["path"]) and not _IS_TEST(e["path"]) and not is_doc(e["path"])]
    found = []
    for e in obj_list(plan.get("files_to_change")):
        text = str(e.get("responsibility") or "")
        hit = e.get("path") in data_files and (DROP_CODE.search(text) or DROP_WORDS.search(text))
        if hit:
            found.append(([e["path"]], f"{e['path']}: its responsibility says {hit.group(0)!r}", text))
    for entry in obj_list(plan.get("risk_areas")):
        if entry.get("area") == "DATA" and not (isinstance(entry.get("how"), str) and NA.match(entry["how"])):
            text = str(entry.get("how") or "")
            hit = DROP_CODE.search(text) or DROP_WORDS.search(text)
            if hit:
                found.append((data_files, f"risk_areas DATA: its how says {hit.group(0)!r}", text))
    for path, items in sorted((head_hits or {}).items()):
        found += [([path], f"{path}: the diff holds {why!r}", sorted(names)) for why, names in items]
    expands = [e[2] for e in entries if e[1] == "expand_task"]
    aside = set_aside_paths(entries) if found else {}
    open_items, why_not = [], []
    for files, why, text in found:
        if files and set(files) <= set(aside):
            continue
        names = text if isinstance(text, list) else drop_names(text)
        tries = [expand_merged(repo, x, names) for x in expands]
        if not any(ref for ref, _ in tries):
            open_items.append(why)
            why_not += [f"{problem} (names read: {', '.join(names[:6]) or 'none; name them in the plan'})"
                        for _, problem in tries if problem]
    if not open_items:
        return None
    where = "; ".join(open_items[:3])
    unmerged = (" The journal's expand_task: lines clear none of it: " + "; ".join(dict.fromkeys(why_not))[:600] + "."
                if why_not else "")
    return (f"a migration drops, renames, retypes or truncates a column, field or table ({where}): that is the "
            "contract step of expand → migrate "
            "→ contract (production.md, DATA), its own task after a merged expand step. Write `expand_task: <slug|PR "
            "#n> — <what it expanded, naming the table or column>` for the merged expand step, or ask a human before "
            "any code: `needs_human: set aside DATA-002 at <path> — <why>` for each such file, closed by `unblocked: "
            "N<k> — approved by <human>`. A vote does not clear it: the gate's DATA-002 blocks the same way." + unmerged)


def risk_entries(plan):
    """Return (active areas, n/a areas, promoted areas, errors)."""
    value = plan.get("risk_areas")
    active, na, promoted, errors = set(), set(), set(), []
    if isinstance(value, str):
        if not re.match(r"^none\s*(?:—|--|-|:)\s*\S", value.strip()):
            errors.append("risk_areas as text must read `none — <why>`")
        return active, na, promoted, errors
    if not isinstance(value, list):
        return active, na, promoted, ["risk_areas must be a list or `none — <why>`"]
    for entry in value:
        area = entry.get("area") if isinstance(entry, dict) else None
        if area not in AREAS:
            errors.append(f"risk_areas entry {entry!r:.60}: `area` must be one of {', '.join(AREAS)}")
            continue
        if isinstance(entry.get("how"), str) and NA.match(entry["how"]):
            if not na_reason_ok(entry["how"]):
                errors.append(f"risk_areas {area}: `N/A — <why>` needs a reason of at least three words")
            na.add(area)
            continue
        if not (nonempty(entry.get("how")) and nonempty(entry.get("check"))):
            errors.append(f"risk_areas {area}: an active area needs `how` and `check` (or `how`: `N/A — <why>`)")
        active.add(area)
        if area == "ROLLOUT":   # the gate's `merge risk:` looks for this flag name in the diff (gate_receipt plan_flag)
            name = entry.get("flag")
            if name is not None and not (isinstance(name, str) and re.fullmatch(r"[\w.\-/]+", name.strip() or "-")
                                         and name.strip()):
                errors.append("risk_areas ROLLOUT: `flag` is the default-off flag's name (letters, digits, `._-/`)")
            elif name is None and entry.get("promoted") is not True:
                errors.append("risk_areas ROLLOUT: name the default-off flag as `\"flag\": \"<name>\"`, or say "
                              "`\"promoted\": true` (a rollout with no default-off flag, section 3)")
        if area == "SEC":   # production.md SEC: the threat note (asset, entry point, abuse, what stops it)
            threat = entry.get("threat")
            if not (nonempty(threat) and len(re.findall(r"\w+", threat)) >= 3 and len(threat.strip().splitlines()) <= 5):
                errors.append("risk_areas SEC: an active SEC area needs `\"threat\"`: which asset, which entry point, "
                              "which abuse, what stops it (at least three words, at most 5 lines)")
        if area == "UI":   # every touched screen and its states: the gate needs each one's proof and measures (ui.md)
            screens = entry.get("screens")
            if not isinstance(screens, list) or not screens:
                errors.append("risk_areas UI: an active UI area lists every touched screen and its states as "
                              "`\"screens\": [{\"screen\": \"<name>\", \"states\": [\"with-data\", …]}]` (a "
                              "non-empty list; any one-line name, states of " + ", ".join(UI_STATES) + ")")
            else:
                slug = getattr(GR, "screen_slug", None)    # ui.md §"How to capture": files and checks use this key
                if slug is None:
                    raise BadInput("gate_receipt.py has no screen_slug(name): the UI screens cannot be checked")
                seen_screens = {}
                for item in screens:
                    name = item.get("screen") if isinstance(item, dict) else None
                    states = item.get("states") if isinstance(item, dict) else None
                    key = slug(name) if isinstance(name, str) and name.strip() and "\n" not in name else ""
                    if not key or not (isinstance(states, list) and states and all(x in UI_STATES for x in states)):
                        errors.append(f"risk_areas UI: screens entry {item!r:.60} is not {{\"screen\": \"<one-line "
                                      "name>\", \"states\": [<" + "|".join(UI_STATES) + ">, …]}} with at least one "
                                      "state")
                    elif key.lower() in seen_screens:
                        errors.append(f"risk_areas UI: screen {name!r} is listed twice in `screens` (file key {key!r}, "
                                      f"as {seen_screens[key.lower()]!r})")
                    else:
                        seen_screens[key.lower()] = name
        if area == "API" and "published" in entry:   # gate_receipt: a removed field on an exported type
            published = entry.get("published")
            found = re.match(r"^(yes|no)\s*(?:—|--|-)\s*(\S.*)$", published.strip(), re.S) \
                if isinstance(published, str) else None
            if not found or len(re.findall(r"\w+", found.group(2))) < 3:
                errors.append("risk_areas API: `published` reads `yes — <why>` or `no — <why>` (is the changed "
                              "type on a contract outside this repo; a reason of at least three words)")
        if area == "UI" and "states" in entry:   # required-state images the gate adds (gate_receipt required_states)
            states = entry.get("states")
            if not isinstance(states, list) or not all(
                    isinstance(x, str) and x.rpartition(":")[0].strip() and x.rpartition(":")[2] in UI_STATES
                    for x in states):
                errors.append("risk_areas UI: `states` is a list of `<screen>:<state>`, state one of "
                              + ", ".join(UI_STATES))
        flag = entry.get("promoted")
        if area in ALWAYS_PROMOTED:
            promoted.add(area)
        elif area in MAY_PROMOTE:
            if not isinstance(flag, bool):
                errors.append(f"risk_areas {area}: `promoted` must be true or false (plan.md section 3)")
                promoted.add(area)  # fail closed
            elif flag:
                promoted.add(area)
    return active, na, promoted, errors


def compute_tier(plan, spec, repo, files, adds_only, active, promoted):
    """The tier by plan.md section 3 from the plan's own prediction, with the reasons; and the facts used."""
    priority = spec.get("priority")
    production = set(p for p in as_list(plan.get("production_paths")) if isinstance(p, str))
    test_files = [p for p in files if _IS_TEST(p) and p not in production]
    facts = {"high_risk": [], "locked": [], "unsafe_docs": [], "production_files": []}
    for p in files:
        existing_test = repo.exists(p) and p in test_files     # production_paths override the test heuristics
        marker = repo.exists(p) and LF.ALLOW_MARK in repo.show(p)
        hard = locked_pattern(p) or marker
        if hard or (existing_test and p not in adds_only) or risk_word(p):
            facts["high_risk"].append(p)
        if hard or existing_test:
            facts["locked"].append(p)
        if p not in test_files:
            facts["production_files"].append(p)
        if not safe_doc(p, repo, files):
            facts["unsafe_docs"].append(p)
    reasons = []
    if priority == "P0":
        reasons.append("priority P0")
    if len(files) > 5:
        reasons.append(f"{len(files)} files (more than 5)")
    if facts["high_risk"]:
        reasons.append("high-risk file: " + ", ".join(facts["high_risk"]))
    if promoted:
        reasons.append("promoted area: " + ", ".join(sorted(promoted)))
    if spec.get("root_scope"):
        reasons.append("scope is the repo root: " + ", ".join(spec["root_scope"]))
    if reasons:
        return "L", reasons, facts
    if files and not facts["unsafe_docs"]:
        return "S", ["every file is a safe doc"], facts
    soft_ok = all(p in adds_only and p in test_files and not locked_pattern(p) for p in facts["locked"])
    if (priority in ("P2", "P3") and plan.get("kind") in ("behaviour", "refactor") and not active and soft_ok
            and len(facts["production_files"]) <= 2):
        return "XS", ["P2/P3, behaviour or refactor, at most 2 production files, no active area, no locked file "
                      "but an existing test that only gains lines (the receipt decides on the real diff)"], facts
    return "M", ["not L, not S, not XS"], facts


def plan_tier(plan, spec, repo):
    """The predicted tier of plan.md section 3, for a caller that has not run the whole self-check."""
    files = [e.get("path") for e in obj_list(plan.get("files_to_change")) if clean_path(e.get("path"))]
    adds_only = {e.get("path") for e in obj_list(plan.get("files_to_change")) if e.get("adds_tests_only") is True}
    active, _, promoted, _ = risk_entries(plan)
    return compute_tier(plan, spec, repo, files, adds_only, active, promoted)[0]


def root_scope_problem(spec, tier, entries):
    """plan.md section 1: a root scope needs tier L and a `decision:` line naming `scope=<value>`."""
    for value in spec.get("root_scope") or []:
        named = any(re.search(r"\bscope\s*=\s*" + re.escape(value) + r"(?![\w/.*-])", e[2])
                    for e in entries if e[1] == "decision")
        if tier != "L" or not named:
            return (f"scope {value!r} is the repo root: allowed only on tier L with a decision: line naming "
                    f"`scope={value}` (tier {tier}, decision line {'found' if named else 'missing'})")
    return None


def safe_doc(path, repo, planned=()):
    """plan.md section 3, as gate_receipt.py decides it: a doc no code or build step embeds or runs and no agent
    reads as instructions (_docs.not_safe: SKILL.md, `*.rules.md`, a prompt file, a doc in a skill's directory, a
    doc a doctest, mdsh, jupytext or MDX build runs). `planned`: the plan's other files (a SKILL.md it adds)."""
    if not is_doc(path) or locked_pattern(path):
        return False
    if any(part.lower() in NOT_SAFE_DIRS for part in path.split("/")[:-1]):
        return False
    name = path.rsplit("/", 1)[-1]
    for tree in [repo] + list(getattr(repo, "also", [])):   # the base and the head: unsafe in either is unsafe
        paths, hits, run_all = tree.doc_facts()
        if DOCS.not_safe(path, paths, hits, run_all, planned):
            return False
        if any(not is_doc(hit) for hit in tree.mentions(name) if hit != path):
            return False
    return True


def named_in_request(path, request_text):
    """The request names the exact file, or a directory that holds it written with its slash (`config/`), as
    gate_receipt.py names_in_request() reads it."""
    parts = path.split("/")
    exact = r"(?<![\w./-])" + re.escape(path) + r"(?![\w./-])"
    dirs = [r"(?<![\w./-])" + re.escape("/".join(parts[:i]) + "/") for i in range(1, len(parts))]
    return any(re.search(p, request_text) for p in [exact] + dirs)


def challenger_citations(ev):
    """The PLAN-SPEC evidence and PLAN-SPEC issues of every well-formed challenger answer in $EV whose
    answer file still has the sha256 its check recorded; normalised, lower case."""
    texts = []
    for path in sorted(glob.glob(os.path.join(ev, "plan-check-w*-r*-*.json"))):
        try:
            out = load_json(path, "a check output")
            answer = read_bytes(str(out.get("answer_file")), "the answer")
        except BadInput:
            continue
        if out.get("tool") != "check_plan.py check" or out.get("verdict") in ("MALFORMED", "TRANSPORT") \
                or sha256(answer) != out.get("answer_sha256") or out.get("stand_in") or not run_bound(out):
            continue
        texts.append(str((out.get("plan_spec") or {}).get("evidence", "")))
        texts += [str(i.get("description", "")) for i in out.get("issues", []) + out.get("dropped", [])
                  if isinstance(i, dict) and i.get("category") == "PLAN-SPEC"]
    return [norm(t).lower() for t in texts]


def priority_confirmed(ev, priority):
    """A challenger confirmed the priority (plan.md section 4, a request in another language): a well-formed,
    run-bound check output of a seat that is not a stand-in, whose PLAN-SPEC passed with evidence naming
    `priority <P>` (or `<P> priority`)."""
    for path in sorted(glob.glob(os.path.join(ev, "plan-check-w*-r*-*.json"))):
        try:
            out = load_json(path, "a check output")
            answer = read_bytes(str(out.get("answer_file")), "the answer")
        except BadInput:
            continue
        if out.get("tool") != "check_plan.py check" or out.get("verdict") in ("MALFORMED", "TRANSPORT") \
                or sha256(answer) != out.get("answer_sha256") or out.get("stand_in") or not run_bound(out):
            continue
        item = out.get("plan_spec") or {}
        text = norm(item.get("evidence", ""))
        if item.get("pass") is True and re.search(r"(?i)\bpriority\W{0,3}" + priority + r"\b|\b" + priority
                                                  + r"\W{0,3}priority\b", text):
            return True
    return False


def manifest_problem(runner, repo, files):
    """None when `runner` is no stack default of gate_receipt.py's STANDARD_MANIFEST or its manifest is on the base;
    else what is missing (gate.md step 7, `--source standard`, which reads the base only: a manifest the
    plan only adds does not count; `python -m unittest` needs a .py file on the base, as the gate's does)."""
    words = runner.split()
    for prefix, manifests in STANDARD_MANIFEST:
        head = [os.path.basename(w) if i == 0 else w for i, w in enumerate(words[:len(prefix)])]
        if tuple(head) != tuple(os.path.basename(p) if i == 0 else p for i, p in enumerate(prefix)):
            continue
        if prefix == ("python", "-m") or prefix[0] == "python":
            continue
        tree = None
        for pattern in manifests:
            if "*" not in pattern and repo.exists(pattern):
                return None
            if "*" in pattern:
                if tree is None:
                    tree = (repo.git("ls-tree", "-r", "--name-only", repo.sha) or b"").decode("utf-8", "replace").split("\n")
                if any(fnmatch.fnmatch(posixpath.basename(f), pattern) for f in tree):
                    return None
        return f"the stack default {' '.join(prefix)} needs {' or '.join(manifests)} on the base"
    py = re.match(r"^(?:\S+/)?python[\d.]*\s+(?:-\S+\s+)*-m\s+(unittest|pytest)\b", runner)
    if py and py.group(1) == "unittest" and not any(
            p.endswith(".py") for p in (repo.git("ls-tree", "-r", "--name-only", repo.sha) or b"").decode(
                "utf-8", "replace").split("\n")):
        return "the stack default python -m unittest needs a .py file on the base"
    if py and py.group(1) == "pytest" and not any(repo.exists(n) for n in (
            "pyproject.toml", "setup.cfg", "tox.ini", "pytest.ini", "setup.py", "conftest.py")):
        return "the stack default python -m pytest needs pyproject.toml, setup.cfg, tox.ini, pytest.ini, setup.py or " \
               "conftest.py on the base"
    return None


def shell_operator(cmd):
    """The shell operator of a command outside quotes (`;`, `&&`, `||`, `|`, `&`) or a command substitution, else
    None: a test's cmd is one command that its source holds, nothing chained to it."""
    if "`" in cmd or "$(" in cmd:
        return "a command substitution"
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        for token in lex:
            if token in (";", "&&", "||", "|", "&", "|&", ";;", ";&", "&>>") or token.startswith(("&&", "||", ";")):
                return repr(token)
    except ValueError:
        return "an unbalanced quote"
    return None


def _tokens(runner):
    try:
        return shlex.split(runner)
    except ValueError:
        return runner.split()


def _strip_flags(tokens, valued):
    """(the tokens without flags, the directory a `--prefix`, `--cwd`, `--dir` or `-C` flag names, a `-f`/`--file`
    flag's file)."""
    out, where, given, skip = [], None, None, None
    for tok in tokens:
        if skip:
            if skip in ("-f", "--file", "--makefile"):
                given = tok
            else:
                where = tok
            skip = None
            continue
        if tok in valued:
            skip = tok
            continue
        flag = re.match(r"^(--prefix|--cwd|--dir|--directory|-C|--file|--makefile)=(.+)$", tok)
        if flag:
            if flag.group(1) in ("--file", "--makefile"):
                given = flag.group(2)
            else:
                where = flag.group(2)
            continue
        if tok.startswith("-") or re.match(r"^[A-Za-z_]\w*=", tok):
            continue
        out.append(tok)
    return out, where, given


def base_text(repo, path):
    return repo.show(path).decode("utf-8", "replace") if repo.exists(path) else None


def package_problem(runner, repo, path):
    """None when the package.json at `path` (on the base) holds what an npm, yarn, pnpm, bun or npx command runs:
    its `scripts` entry (`npm test` → `test`, `npm run <x>` → `<x>`), or for `npx <bin>` a dependency or script that
    names it; else why not."""
    tokens = _tokens(runner)
    tool = os.path.basename(tokens[0]) if tokens else ""
    rest, where, _ = _strip_flags(tokens[1:], {"--prefix", "--cwd", "--dir", "-C", "--filter", "-w", "--workspace",
                                                "-F", "--registry"})
    if where:
        path = posixpath.normpath(posixpath.join(where, "package.json"))
    text = base_text(repo, path)
    if text is None:
        return f"{path} is not on the base"
    try:
        data = json.loads(text)
    except ValueError:
        return f"{path} on the base is not JSON"
    scripts = data.get("scripts") if isinstance(data, dict) and isinstance(data.get("scripts"), dict) else {}
    deps = set()
    for key in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
        if isinstance(data, dict) and isinstance(data.get(key), dict):
            deps |= set(data[key])
    binary = None
    if tool == "npx":
        binary = rest[0] if rest else None
    elif rest and rest[0] in ("exec", "x", "dlx") or tool == "bunx":
        binary = (rest[1] if len(rest) > 1 else None) if tool != "bunx" else (rest[0] if rest else None)
    if binary is not None:
        if binary == "--" or not binary:
            return f"`{runner[:60]}` names no binary"
        name = re.sub(r"@[^/@]*$", "", binary)
        if name in deps or any(d.split("/")[-1] == name or d.split("/")[-1].startswith(name + "-") or
                               d == "@" + name + "/" + d.split("/")[-1] for d in deps) or \
                any(re.search(r"(?<![\w@/-])" + re.escape(name) + r"(?![\w-])", str(v)) for v in scripts.values()):
            return None
        return f"{path} on the base has no dependency or script for `{name}`"
    if not rest:
        return f"`{runner[:60]}` names no script of {path}"
    if rest[0] in ("run", "run-script", "rum", "urn"):
        script = rest[1] if len(rest) > 1 else None
    elif rest[0] in ("test", "t", "tst"):
        script = "test"
    elif tool in ("yarn", "pnpm", "bun") and rest[0] not in ("install", "add", "remove", "upgrade", "i", "ci"):
        script = rest[0]
    else:
        return f"`{tool} {rest[0]}` runs no script of {path}"
    if not script or script not in scripts:
        return f"{path} on the base has no `scripts.{script}`"
    return None


def make_problem(runner, repo, path, kind):
    """None when the Makefile, justfile or Taskfile at `path` (on the base) defines the target the command names
    (make with none: any target); else why not."""
    tokens = _tokens(runner)
    rest, where, given = _strip_flags(tokens[1:], {"-C", "--directory", "-f", "--file", "--makefile", "--dir", "-t",
                                                    "--taskfile"})
    if given:
        path = given
    if where:
        path = posixpath.normpath(posixpath.join(where, posixpath.basename(path)))
    text = base_text(repo, path)
    if text is None:
        return f"{path} is not on the base"
    target = rest[0] if rest else None
    if kind == "make":
        names = set()
        for found in re.finditer(r"(?m)^([^\s:#=\t][^:=#\n]*?)\s*::?(?!=)", text):
            names |= set(found.group(1).split())
        if target is None:
            return None if names - {".PHONY", ".DEFAULT_GOAL", ".SUFFIXES"} else f"{path} on the base has no target"
        if target in names or any("%" in n and fnmatch.fnmatchcase(target, n.replace("%", "*")) for n in names):
            return None
        return f"{path} on the base has no target `{target}`"
    if target is None:
        return None if (kind == "just" and re.search(r"(?m)^@?[A-Za-z_][\w-]*[^:\n]*:(?!=)", text)) or \
            (kind == "task" and re.search(r"(?m)^\s+[\"']?default[\"']?:", text)) else f"{path} names no default"
    pattern = (r"(?m)^@?" + re.escape(target) + r"(?:\s[^:\n]*)?:(?!=)" if kind == "just"
               else r"(?m)^\s+[\"']?" + re.escape(target) + r"[\"']?:")
    return None if re.search(pattern, text) else f"{path} on the base has no {'recipe' if kind == 'just' else 'task'} `{target}`"


def command_head(cmd, test):
    """The words of a command before the first flag (`-m <module>` kept) or the first word naming the test (its name
    or test_path), at most four, `python3` read as `python`: what a CI workflow or config line must hold."""
    stems = {str(test.get("name") or "")}
    path = str(test.get("test_path") or "")
    if path:
        stems |= {path, posixpath.splitext(path)[0].replace("/", "."), posixpath.basename(posixpath.splitext(path)[0])}
    head, argv = [], GR.command_argv(cmd)
    for i, tok in enumerate(argv):
        if any(st and st in tok for st in stems) or len(head) == 4 or (tok.startswith("-") and not (
                tok == "-m" and i + 1 < len(argv))):
            break
        head.append(re.sub(r"^(python|pip)[\d.]*$", r"\1", posixpath.basename(tok) if not head else tok))
    return head


def text_source_problem(cmd, test, repo, path):
    """None when the CI workflow or config file at `path` (on the base) holds the command (command_head), else why
    not."""
    text = base_text(repo, path)
    if text is None:
        return f"{path} is not on the base"
    head = command_head(cmd, test)
    if not head:
        return f"{cmd[:60]!r} names nothing before the test"
    flat = re.sub(r"\bpython[\d.]*\b", "python", " ".join(text.split()))
    if " ".join(head) in flat:
        return None
    return f"{path} on the base does not hold `{' '.join(head)}` (a `run:` line of the command)"


def script_problem(path, source, repo, files, text=None):
    """None when the declared source runs the repo script `path`: the script is clean, on the base or planned, and
    the source holds its path ON THE BASE, the version gate_receipt.py reads (a source the plan changes is
    read on the base too); else why not. `text`: the source's text when
    it is not a file of the base (the gate_cmd: lines of .aas/config)."""
    if not clean_path(path) or path.startswith(".aas/"):
        return f"{path} is not a clean path of the repo"
    if path not in files and not repo.exists(path):
        return f"the script {path} is neither on the base nor in files_to_change"
    text = base_text(repo, source) if text is None else text
    if text is None:
        return f"{source} is not on the base"
    if re.search(r"(?<![\w./-])(?:\./)?" + re.escape(path) + r"(?![\w/-])", text):
        return None
    return f"{source} on the base does not run {path} (no line of it holds that path)"


def content_problem(source, cmd, runner, test, repo, files):
    """None when the named source holds the command ON THE BASE, the version gate_receipt.py reads (a source the
    plan changes is read on the base as well); a source whose content
    this script does not read (pyproject.toml, gradle, …) passes on its presence on the base."""
    if not repo.exists(source):
        return f"{source} is not on the base"
    base = posixpath.basename(source)
    if base == "package.json":
        return package_problem(runner, repo, source)
    if base in ("Makefile", "makefile", "GNUmakefile") or base.endswith(".mk"):
        return make_problem(runner, repo, source, "make")
    if base in ("justfile", "Justfile", ".justfile"):
        return make_problem(runner, repo, source, "just")
    if re.fullmatch(r"Taskfile(?:\.dist)?\.ya?ml", base):
        return make_problem(runner, repo, source, "task")
    if re.search(r"(?:^|/)\.github/workflows/|\.gitlab-ci\.yml$|\.circleci/|azure-pipelines\.yml$|"
                 r"bitbucket-pipelines\.yml$|^\.aas/config$|^\.autofactory/config\.toml$", source):
        return text_source_problem(cmd, test, repo, source)
    return None


def aas_config_text(repo):
    """The main checkout's .aas/config (where gate_receipt.py's gate_cmd_lines() reads it: beside the git common
    dir), or None."""
    common = repo.git("rev-parse", "--path-format=absolute", "--git-common-dir")
    if common is None:
        return None
    path = os.path.join(os.path.dirname(os.path.normpath(common.decode().strip())), ".aas", "config")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def gate_cmd_problem(path, cmd, test, repo, files):
    """None when a `gate_cmd: <command>` line of the main checkout's .aas/config gives the test's command
    (a repo script: the line holds the script's path, script_problem; another command: the line holds its words up
    to the test, command_head, as for a CI workflow line); else why not."""
    text = aas_config_text(repo)
    if text is None:
        return ("there is no .aas/config in the main checkout: a human writes the `gate_cmd: <command>` line "
                "(`needs_human: the repo needs a test command`)")
    lines = [m.group(1) for m in (re.match(r"^\s*gate_cmd\s*:\s*(\S.*?)\s*$", ln) for ln in text.splitlines()) if m]
    if not lines:
        return ("it has no `gate_cmd: <command>` line; only a human writes one (`needs_human: the repo needs a test "
                "command`)")
    joined = "\n".join(lines)
    if path:
        problem = script_problem(path, ".aas/config", repo, files, text=joined)
        return problem and problem.replace(".aas/config on the base does not run", "no `gate_cmd:` line of it runs")
    head = command_head(cmd, test)
    if not head:
        return f"{cmd[:60]!r} names nothing before the test"
    flat = [re.sub(r"\bpython[\d.]*\b", "python", " ".join(ln.replace("`", "").split())) for ln in lines]
    if any(" ".join(head) in ln for ln in flat):
        return None
    return f"no `gate_cmd:` line holds `{' '.join(head)}`"


def cmd_source(test, repo, files):
    """(source, problem): where a test's `cmd` comes from (gate.md step 7, gate commands from machine-readable
    sources; one definition with gate_receipt.py). The cmd is one command: a shell operator (`;`, `&&`, `||`, `|`,
    `&`) or a command substitution outside quotes is refused. A declared `cmd_source` is a clean path ON THE BASE
    (one only in files_to_change is refused; `.aas/config` is the main checkout's, its `gate_cmd:` lines,
    gate_cmd_problem), that gate_receipt.py's machine_source() accepts (package.json, a Makefile, justfile,
    Taskfile, gradle build, pyproject.toml, tox.ini, noxfile.py, Cargo.toml, a CI workflow, .aas/config) or a stack
    manifest of its STANDARD_MANIFEST (pom.xml, Gemfile, pubspec.yaml, …), and on the base it holds the command
    (content_problem: the package.json script or dependency, the Makefile target, the justfile recipe, the Taskfile
    task, the CI workflow's or config's line); or `default`: a stack's own runner whose manifest is on the base
    (STANDARD_MANIFEST; `python -m unittest`, the standard library's, needs none), a toolchain runner with no entry
    there (maestro, node --test, deno, sbt, ctest, bazel). A repo script (`sh tests/run_one.sh`, `./run.sh`) is
    never `default` nor inferred: the declared source is the file that runs it and holds its path (script_problem).
    With none declared it is inferred the same way, from the base only; a command it cannot place is refused."""
    cmd = str(test.get("cmd") or "").strip()
    operator = shell_operator(cmd)
    if operator:
        return None, (f"{cmd[:60]!r} holds {operator}: a test's cmd is one command its source holds, nothing chained "
                      "to it (use the tool's own flag, such as `npm --prefix <dir> test` or `make -C <dir> <target>`)")
    runner = re.sub(r"^(?:env\s+)?(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*", "", cmd)
    script = SCRIPT_CMD.match(runner)
    # part e ruling: a repo script is never `default`; the machine-readable file that runs it is its source
    path = script.group(1) if script else None
    named = (f"name the machine-readable file that runs {path} as `cmd_source`: the Makefile target, the "
             f"package.json script or the CI workflow `run:` line that holds `{path}` (gate.md step 7)") if path else ""
    standard = bool(CMD_DEFAULT.match(runner)) and not path and not manifest_problem(runner, repo, files)
    declared = test.get("cmd_source")
    if declared is not None:
        if not nonempty(declared):
            return None, "`cmd_source` is empty: name the file the command comes from, or `default`"
        declared = declared.strip()
        if declared == "default":
            if standard:
                return "default", None
            if path:
                return None, f"`cmd_source: default` but {cmd[:60]!r} runs the repo script {path}, which is no default: {named}"
            why = manifest_problem(runner, repo, files) or (
                "cargo, go, swift, pytest, python -m unittest, maestro, xcodebuild, flutter, dotnet, mvn, …")
            return None, (f"`cmd_source: default` but {cmd[:60]!r} is not a toolchain's own runner with its manifest on "
                          f"the base ({why})")
        manifests = {m for _, names in STANDARD_MANIFEST for m in names}
        if not clean_path(declared) or not (MACHINE_SOURCE(declared) or CMD_SOURCE_FILES.search(declared) and any(
                fnmatch.fnmatch(posixpath.basename(declared), m) for m in manifests | {
                    "Rakefile", "deno.json", "deno.jsonc", "build.sbt", "CMakeLists.txt", "meson.build", "BUILD",
                    "BUILD.bazel", "MODULE.bazel", "WORKSPACE", "setup.cfg", "pytest.ini", "go.mod", "Package.swift",
                    "settings.gradle", "settings.gradle.kts"})):
            return None, (f"`cmd_source` {declared!r} is not a machine-readable source (package.json, Makefile, "
                          "justfile, Taskfile, gradle, pyproject.toml, tox.ini, noxfile.py, Cargo.toml, a CI workflow, "
                          ".aas/config, or a stack manifest such as pom.xml, Gemfile, pubspec.yaml); prose such as "
                          "README or CLAUDE.md is not one (gate.md step 7)")
        if declared == ".aas/config":
            # gate.md step 7: a human's `gate_cmd: <command>` line of the main checkout's .aas/config (never on the
            # base: .aas/ is never committed), cited at the gate as `--source .aas/config:<line>`
            problem = gate_cmd_problem(path, cmd, test, repo, files)
            if problem:
                return None, f"`cmd_source` .aas/config: {problem}"
            return declared, None
        if not repo.exists(declared):
            # gate_receipt.py reads a test's source on the base, never on the branch, so a source
            # that is new (or only in files_to_change) would pass here and fail late at the gate as UNVERIFIED
            where = ("is not on the base (it is only in files_to_change)" if declared in files
                     else "is neither on the base nor in files_to_change")
            return None, (f"`cmd_source` {declared} {where}: the gate reads a test's command "
                          "from its source on the base, never from the branch (gate.md step 7). Name `default` for "
                          "a stack's own runner whose manifest is on the base (the gate's `--source standard`), a "
                          "source on the base that already holds the command, or `.aas/config` once a human has "
                          "written a `gate_cmd: <command>` line there (`needs_human: the repo needs a test command`)")
        problem = script_problem(path, declared, repo, files) if path else content_problem(
            declared, cmd, runner, test, repo, files)
        if problem:
            return None, f"`cmd_source` {declared}: {problem}"
        return declared, None
    if standard:
        return "default", None
    if CMD_DEFAULT.match(runner):
        return None, f"{cmd[:60]!r}: {manifest_problem(runner, repo, files)}"
    if path:
        return None, f"{cmd[:60]!r} runs the repo script {path}, which is no default and cannot be inferred: {named}"
    for pattern, names in CMD_INFER:
        if pattern.match(runner):
            found = [n for n in names if repo.exists(n) and n not in files]
            if found:
                problem = content_problem(found[0], cmd, runner, test, repo, files)
                if problem:
                    return None, f"{cmd[:60]!r}: {problem}"
                return found[0], None
            return None, (f"{cmd[:60]!r} needs {' or '.join(names)} on the base, unchanged by the plan: name its "
                          "source as `cmd_source`")
    return None, (f"cannot tell where {cmd[:60]!r} comes from: name it as `cmd_source` (a machine-readable source of "
                  "the repo, or `default` for a toolchain's own runner)")


def is_proof_spec(test):
    """A visual entry whose test_path names its proof capture (`proof:<name>`) instead of a file."""
    return test.get("visual") is True and isinstance(test.get("test_path"), str) and bool(PROOF_SPEC.match(test["test_path"]))


def code_free(text):
    """The text with fenced code blocks and HTML comments left out (the priority words read this)."""
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    return re.sub(r"(?ms)^[ \t]*(```|~~~).*?^[ \t]*\1[^\n]*$", " ", text)


def label_of(line):
    """The issue-template label a line consists of (`## Steps to reproduce`, `**Expected behavior:**`,
    `Expected behavior:`), lower case, or None."""
    text = HEADING.match(line).group(1) if HEADING.match(line) else line
    text = re.sub(r"^[\s>*_]+|[\s*_]+$", "", text).strip()
    text = re.sub(r"[\s*_]*:[\s*_]*$", "", text).strip().lower()
    return text if text in TEMPLATE_LABELS else None


def asks(text):
    """The text reads as a request by its words alone: a request word, an obligation word, a leading verb that asks
    for a change or an imperative, a question or an exclamation."""
    return bool(REQUEST_WORDS.search(text) or OBLIGATION.search(text) or imperative_lead(text)
                or text.rstrip().endswith(("?", "!", "？", "！")))


def prose(text, logs=True):
    """The sentences' text of the request or a REQUEST_REF file (plan.md section 4): fenced code blocks, HTML
    comments, issue-template labels, headings that ask for nothing, attestation checklists (`- [ ] I have searched
    …`) and (`logs`, a REQUEST_REF file) log or stack-trace lines left out; a heading that asks for something stays,
    as its text."""
    kept = []
    for line in code_free(text).split("\n"):
        heading = HEADING.match(line)
        if label_of(line) or ATTESTATION.match(line) or (logs and LOG_LINE.match(line)):
            kept.append("")
        elif heading:
            kept.append(heading.group(1) if asks(heading.group(1)) else "")
        else:
            kept.append(line)
    return "\n".join(kept)


LIST_ITEM = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+\S")
REPRO_INLINE = re.compile(r"^[\s>*_#-]*(steps to reproduce|to reproduce|reproduction steps|repro steps|steps to repro|"
                          r"how to reproduce)[\s*_]*:[\s*_]*(\S.*)$", re.I)
EXPECTED_LABELS = frozenset(label for label in TEMPLATE_LABELS if label.startswith("expected"))
EXPECTED_INLINE = re.compile(r"^[\s>*_#-]*(expected(?:\s+(?:behaviou?r|results?|outcome))?)[\s*_]*:[\s*_]*(\S.*)$",
                             re.I)


def label_regions(text, labels, inline_re):
    """The text under one of `labels` (a label line, or `<label>: <text>` on one line), normalised: it runs to the
    next label or heading, or to the first blank line after its text unless a list item follows the blank line (the
    steps of a list); a paragraph after the list is not under the label."""
    regions, current, gap = [], None, False
    for line in code_free(text).split("\n"):
        label = label_of(line)
        inline = inline_re.match(line)
        if label or HEADING.match(line) or inline:
            if current:
                regions.append(norm(" ".join(current)))
            current, gap = ([] if (label in labels or inline) else None), False
            if inline:
                current.append(inline.group(2))
            continue
        if current is None:
            continue
        if not line.strip():
            gap = bool(current)
            continue
        if gap and not LIST_ITEM.match(line):
            regions.append(norm(" ".join(current)))
            current = None
            continue
        gap = False
        current.append(line)
    if current:
        regions.append(norm(" ".join(current)))
    return [r for r in regions if r]


def repro_regions(text):
    """The text under a `Steps to reproduce` label (label_regions): a sentence there is a reproduction step. A bare
    `Steps:` is no such label (a feature request lists its steps under it too)."""
    return label_regions(text, REPRO_LABELS, REPRO_INLINE)


def expected_regions(text):
    """The text under an `Expected …` label (`Expected behavior:`, `**Expected result**`): what the user expects is a
    request, never context."""
    return label_regions(text, EXPECTED_LABELS, EXPECTED_INLINE)


def mostly_foreign(text):
    """Less than half of the words are English or Vietnamese (ASCII or Vietnamese letters); each CJK, kana, Hangul,
    Thai, Lao, Khmer or Myanmar character counts as one word. Or (M13) a Latin-script text with no Vietnamese-only
    letter holds two or more function words of Spanish, French, German, Portuguese, Italian, Indonesian or Dutch
    (FOREIGN_FUNCTION; a Latin word with a letter neither ASCII nor Vietnamese, `ñ`, `ß`, `ü`, counts as one, and `por
    favor`, `s'il vous plaît` once more) and fewer English stopwords than those.
    No word: False."""
    text = unicodedata.normalize("NFC", text or "")   # NFD letters are Vietnamese letters too
    found = SCRIPT_WORD.findall(text)
    if not found:
        return False
    ours = sum(1 for w in found if all(ch.isascii() or ch in VI_LETTERS for ch in w))
    if 2 * ours < len(found):
        return True
    if any(ch in VI_ONLY for ch in text):
        return False
    lower = [w.lower() for w in found]
    hits = sum(1 for w in lower if w in FOREIGN_FUNCTION or all(ord(ch) < 0x250 for ch in w)
               and not all(ch.isascii() or ch in VI_LETTERS for ch in w)) \
        + len(FOREIGN_PHRASE.findall(text))
    return hits >= 2 and hits > sum(1 for w in lower if w in ENGLISH_STOP)


def mostly_vietnamese(text):
    """The sentence is Vietnamese (plan.md section 4). It is read in NFC (an NFD `ứ` is
    `ứ`); a word is a run of letters (a number is no word). Vietnamese when
    - at least half of its words carry a Vietnamese letter outside ASCII (`ả`, `ơ`, `đ`, `ê`, `ứ`), and one does; or
    - its Vietnamese words (those that carry such a letter, plus the unaccented function words of VI_FUNCTION:
      `khong`, `duoc`, `cho`, `cua`, …) outnumber its English stopwords (no English sentence structure), and it has
      two or more accented words, two or more such function words, or a letter only Vietnamese uses (VI_ONLY: `ạ`,
      `ă`, `đ`, `ơ`, `ư`, `ậ`, …): mixed Vietnamese and English (`Trang login load chậm.`) and Vietnamese written
      without most of its marks (`Cho trang chu tải nhanh.`).
    In that second test a run of capitalised words holding an accented one is a name and counts as one accented word,
    so an English sentence naming a Vietnamese person (`Please ask Nguyễn Văn Thành for the logs.`) stays English. Such a sentence is read as a request: the request words of the list cannot tell a
    Vietnamese requirement from its background."""
    text = unicodedata.normalize("NFC", text or "")
    words = [w for w in SCRIPT_WORD.findall(text) if not w.isdigit()]
    accented = sum(1 for w in words if any(ch in VI_LETTERS for ch in w))
    if accented and 2 * accented >= len(words):
        return True
    lower = [w.lower() for w in words]
    function = sum(1 for w in lower if w in VI_FUNCTION)
    english = sum(1 for w in lower if w in ENGLISH_STOP)
    marked = any(ch in VI_ONLY for ch in text)
    # a run of capitalised words holding an accented one is a name (`Nguyễn Văn Thành`): it counts as one word
    names, run = 0, []
    for w in words + [""]:
        if w[:1].isupper():
            run.append(w)
            continue
        if len(run) > 1 and any(ch in VI_LETTERS for x in run for ch in x):
            names += sum(1 for x in run if any(ch in VI_LETTERS for ch in x)) - 1
        run = []
    accented -= names
    return accented + function > english and (accented >= 2 or function >= 2 or marked)


SUBTASK = re.compile(r"^\s*subtask of\s+([A-Za-z0-9._-]+)\s+(?:—|--)\s+\S")
SPLIT = re.compile(r"^(?:\d{4}-\d{2}-\d{2}T\S*\s+)?split:\s*([A-Za-z0-9._-]+)\b", re.M)
COVERED_BY = re.compile(r"^covered by subtask\s+([A-Za-z0-9._-]+)\s*$")
RESTATES = re.compile(r'^restates\s+"(.+)"\s*$', re.S)
LANDING_WHY = re.compile(r"^the landing request \(steer\)\s*$")
# One rule with next_step.py: how the task lands is the NEWEST land steer, not
# any one of them (SKILL.md: the user retracts an auto-merge with `steer: land=pr`). A land steer is a `steer:` entry
# that starts `land=merge` or `land=pr` (spaces around `=` allowed); the newest one counts as merge only in the bare
# one-line form `land=merge` (spaces aside), anything else (`land=pr`, `land=merge` with words or a line after it)
# counts as pr.
LAND_STEER = re.compile(r"^\s*land\s*=\s*(?:merge|pr)\b")
LAND_MERGE_BARE = re.compile(r"\s*land\s*=\s*merge\s*")


def landing_steer(steer_texts):
    """True when the newest land steer of the journal's `steer:` texts (in journal order) is the bare `land=merge`."""
    newest = None
    for text in steer_texts:
        if LAND_STEER.match(str(text or "")):
            newest = str(text)
    return newest is not None and LAND_MERGE_BARE.fullmatch(newest) is not None


def restates_problem(sentence, other, sources, spec):
    """`not covered: "<s>" — restates "<t>"` (e.g. an issue title restating its body): t is verbatim in a source,
    a different sentence that an AC traces, and at least half the words of s (2+ letters or digits, any script)
    appear in t."""
    if not any(norm(other) in norm(src) for src in sources):
        return "the restated sentence is not verbatim in the request, a steer: line or REQUEST_REF"
    if overlaps(other, sentence) and norm(other) == norm(sentence):
        return "a sentence cannot restate itself"
    if not any(overlaps(other, a["trace"]) for a in spec["acs"] if a["trace"]):
        return "the restated sentence is traced by no AC"
    words = lambda text: re.findall(r"(?u)[^\W_]{2,}", text.lower())  # noqa: E731
    mine, theirs = words(sentence), words(other)
    shared = [w for w in mine if any(t.startswith(w) or w.startswith(t) for t in theirs)]
    if not mine or 2 * len(shared) < len(mine):
        return "fewer than half its words are in the restated sentence"
    return None


def split_siblings(request_text, journal):
    """A subtask journal (`request: subtask of <root> — <title>`, plan.md section 9): (root, its split: slugs other
    than this one, problem or None). Not a subtask: (None, set(), None)."""
    found = SUBTASK.match(request_text)
    if not found:
        return None, set(), None
    root, me = found.group(1), os.path.basename(os.path.abspath(journal or ""))[:-3]
    path = os.path.join(os.path.dirname(os.path.abspath(journal or "")), root + ".md")
    try:
        slugs = set(SPLIT.findall(read_text(path, "the root journal")))
    except BadInput:
        return root, set(), f"subtask of {root}: no root journal {path}"
    if me not in slugs:
        return root, slugs - {me}, f"subtask of {root}: the root journal has no `split: {me}` line"
    return root, slugs - {me}, None


def selfcheck(plan, raw, spec, entries, repo, ref_texts, ev, diff_files=None, journal=None, head_hits=None):
    c = Checks()
    request = newest(entries, "request")
    request_text = request[2] if request else ""
    root, siblings, sub_problem = split_siblings(request_text, journal)
    if sub_problem:
        c.fail("traces", sub_problem)
    if root and not spec["request_refs"]:
        c.fail("traces", f"subtask of {root}: the root's request: line is this task's REQUEST_REF "
               "(`request_ref=<file> sha256=<hash>` on the spec: line)")
    steer_texts = [e[2] for e in entries if e[1] == "steer"]
    # plan.md section 4: the landing request's words are on their own `steer:` line, the entry right after the bare
    # `steer: land=merge` line (the land steer carries no other words)
    landing_words = [b[2] for a, b in zip(entries, entries[1:]) if a[1] == "steer" and b[1] == "steer"
                     and re.fullmatch(r"\s*land\s*=\s*merge\s*", a[2]) and not re.match(r"^\s*land\s*=", b[2])]
    if len(raw) > 32 * 1024:
        c.fail("shape", f"the plan file is {len(raw)} bytes; at most 32 KiB")
    for f in FIELDS:
        if f not in plan:
            c.fail("shape", f"field `{f}` is missing")
    unknown = sorted(set(plan) - set(FIELDS) - set(OPTIONAL_FIELDS))
    if unknown:
        c.fail("shape", "unknown field(s): " + ", ".join(unknown))
    for f in ("files_to_change", "invariants_and_edge_cases", "red_green_tests", "unchanged_guards",
              "production_paths", "changed_signatures", "alternatives_rejected", "dispositions", "open_questions",
              "tier_reasons"):
        if f in plan and not isinstance(plan[f], list):
            c.fail("shape", f"`{f}` must be a JSON list")
    kind = plan.get("kind")
    if kind not in KINDS:
        c.fail("shape", f"`kind` must be one of {', '.join(KINDS)}")
    elif spec.get("kind") != kind:
        c.fail("shape", f"`kind` {kind} differs from the spec: line's kind={spec.get('kind')}")
    if plan.get("tier") not in TIERS:
        c.fail("shape", f"`tier` must be one of {', '.join(TIERS)}")
    if not nonempty(plan.get("summary")):
        c.fail("shape", "`summary` is empty")
    for sig in as_list(plan.get("changed_signatures")):
        if not nonempty(sig):
            c.fail("shape", "`changed_signatures` holds a non-string or empty entry ([] means none)")
    questions, bad_q = parse_questions(plan)
    for q in bad_q:
        c.fail("shape", f"open question not in the form `Q<n>: … | (1) … | (2) …`: {q}")

    files_entries = obj_list(plan.get("files_to_change"))
    if len(files_entries) != len(as_list(plan.get("files_to_change"))):
        c.fail("shape", "every files_to_change entry must be an object")
    files = [e.get("path") for e in files_entries]
    for e in files_entries:
        if not (nonempty(e.get("responsibility")) and nonempty(e.get("risk"))):
            c.fail("shape", f"files_to_change {e.get('path')!r}: needs `responsibility` and `risk`")
    adds_only = {e.get("path") for e in files_entries if e.get("adds_tests_only") is True}
    tests = obj_list(plan.get("red_green_tests"))
    guards = obj_list(plan.get("unchanged_guards"))
    production = as_list(plan.get("production_paths"))
    code_task = kind != "docs"

    # 1. clean paths
    all_paths = files + [t.get("test_path") for t in tests if not is_proof_spec(t)] + [g.get("path") for g in guards] \
        + production
    for p in all_paths:
        if not clean_path(p):
            c.fail("paths", f"not a clean relative path: {p!r}")
        elif p.startswith("proof:"):
            c.fail("paths", f"{p}: only a visual entry's test_path may be `proof:<name>` (name of A-Za-z0-9._-)")
    files = [p for p in files if clean_path(p)]
    # 2. there are files; an adopted PR's plan holds every file of the diff that exists (--head)
    if not files:
        c.fail("files", "files_to_change is empty")
    for p in diff_files or []:
        if p not in files:
            c.fail("files", f"{p} is in the diff of the PR head but not in files_to_change (an adopted PR's plan "
                   "describes the diff that exists, plan.md section 2)")
    # 3. no control, agent-configuration or sensitive file outside the request's own words
    edited = set(files) | {t.get("test_path") for t in tests if not t.get("existing_unchanged") and clean_path(
        t.get("test_path")) and not is_proof_spec(t)}
    for p in sorted(edited):
        named = named_in_request(p, request_text)
        if _MATCHES(p, _LOCK_LISTS["SENSITIVE"]):
            c.fail("locked", f"{p}: sensitive path — never planned; write needs_human (plan.md section 1)")
        elif _MATCHES(p, [".aas/**"]) or (_MATCHES(p, _LOCK_LISTS["HUMAN"]) and _MATCHES(p, _LOCK_LISTS["AGENT"])):
            c.fail("locked", f"{p}: .aas or an agent's hook or settings file — never planned")
        elif _MATCHES(p, _LOCK_LISTS["HUMAN"] + _LOCK_LISTS["SCANNER"]) and not named:
            c.fail("locked", f"{p}: control (human-only) file the request: line does not name")
        elif _MATCHES(p, _LOCK_LISTS["AGENT"]) and not named:
            c.fail("locked", f"{p}: agent configuration the request: line does not name")

    active, na, promoted, area_errors = risk_entries(plan)
    for err in area_errors:
        c.fail("risk-areas", err)
    tier, tier_reasons, facts = compute_tier(plan, spec, repo, files, adds_only, active, promoted)
    effective = "M" if tier == "XS" and plan.get("tier") == "M" else tier  # plan.md section 3: XS planned as M
    # plan.md section 3: an adopted PR (task pr-<n>) under a landing request is planned at tier M or higher
    # the newest land steer decides (landing_steer), not any `land=merge` line of the journal
    landing = bool(re.fullmatch(r"pr-\d+", os.path.basename(os.path.abspath(journal or ""))[:-3])) and \
        landing_steer(steer_texts)
    docs_s = kind == "docs" and tier == "S"
    # a docs-only adopted PR (kind docs, every file of its diff a safe doc, so tier S) stays tier S:
    # no promotion to M, which would ask two challengers for a plan with no AC (build_prompt.py refuses a plan
    # station without one). A diff that touches code is not tier S and is promoted.
    promote = landing and not docs_s
    if promote and tier in ("XS", "S"):
        effective = "M"
    acs = [a["id"] for a in spec["acs"]]
    names = {t.get("name") for t in tests if nonempty(t.get("name"))}

    # 4. ACs covered, 5. there is a test
    if not docs_s:
        for ac in acs:
            if not any(t.get("ac_ref") == ac for t in tests):
                c.fail("ac-covered", f"{ac} has no test whose ac_ref is exactly {ac}")
        if code_task and not tests:
            c.fail("has-test", "a task with code needs at least one entry in red_green_tests")
    for t in tests:
        if t.get("ac_ref") not in acs:
            c.fail("ac-covered", f"test {t.get('name')!r}: ac_ref {t.get('ac_ref')!r} is not an AC of the spec")
    # 6. red and green say something
    for t in tests:
        for key in ("red_condition", "green_condition"):
            value = norm(t.get(key, "")).lower().rstrip(".")
            if not value or value in VAGUE_CONDITIONS or (len(value.split()) < 3 and value != GUARD_CONDITION):
                c.fail("red-green", f"test {t.get('name')!r}: `{key}` says nothing specific: {t.get(key)!r}")
    red_green = [t for t in tests if is_red_green(t)]
    visual = [t for t in tests if t.get("visual")]
    for t in visual:
        if t.get("visual") is not True or t.get("existing_unchanged") or is_guard(t):
            c.fail("red-green", f"test {t.get('name')!r}: a visual entry is `\"visual\": true`, neither a guard nor "
                   "existing_unchanged")
    if visual and (kind != "behaviour" or "UI" not in active or red_green):
        c.fail("red-green", "visual entries are only for a visual-only behaviour plan with the UI area active and no "
               "red->green entry (the gate's --visual-pair stands in only for those, gate.md step 8); a change with "
               "logic proves it with red->green tests and its UI with the images of ui.md section 5")
    elif visual:
        for ac in acs:
            if not any(t.get("ac_ref") == ac for t in visual):
                c.fail("red-green", f"visual-only plan: {ac} has no visual entry (the gate needs its measurement)")
    if kind == "behaviour" and not red_green and not visual:
        c.fail("red-green", "a behaviour task needs at least one red->green entry (not existing_unchanged, not a guard)"
               " or, visual-only with the UI area active, visual entries")
    if kind in ("refactor", "config") and red_green:
        c.fail("red-green", f"a {kind} task has guard or existing_unchanged entries only: "
               + ", ".join(str(t.get("name")) for t in red_green))
    # 7. a test is a test
    if code_task:
        for t in tests:
            if isinstance(t.get("test_path"), str) and is_doc(t["test_path"]):
                c.fail("test-not-doc", f"test {t.get('name')!r}: test_path {t['test_path']} is documentation")
    # 8. risk areas declared
    hinted = {}
    for p in files:
        for area in path_areas(p):
            hinted.setdefault(area, []).append(p)
    for area, paths in sorted(hinted.items()):
        if area not in active:
            c.fail("risk-areas", f"{area} is shown by the path of {', '.join(paths)} (production.md section 1): declare "
                   "it active in risk_areas; the gate counts it active whatever the plan says")
    # 8b. published contracts: who outside the repo calls them (production.md section 4)
    consumers = plan.get("external_consumers")
    shown = active | set(hinted)          # an area the path of a planned file shows counts, declared or not
    need_consumers = sorted(shown & set(CONSUMER_AREAS))
    if consumers is not None or need_consumers:
        if isinstance(consumers, str):
            if not (re.match(r"^none\s*(?:—|--|-)\s*\S", consumers.strip())
                    and na_reason_ok(re.sub(r"^none", "N/A", consumers.strip()))):
                c.fail("external-consumers", "`external_consumers` as text must read `none — <why>` with a reason of "
                       "at least three words")
        elif not isinstance(consumers, list) or not consumers or not all(
                isinstance(e, dict) and nonempty(e.get("consumer")) and nonempty(e.get("contract")) for e in consumers):
            c.fail("external-consumers", ", ".join(need_consumers) + " active: "
                   "`external_consumers` is a non-empty list of {\"consumer\", \"contract\"} (each becomes a "
                   "`needs_human: confirm consumer <consumer> of <contract>` before the merge) or `none — <why>`"
                   if need_consumers else "`external_consumers` is a non-empty list of "
                   "{\"consumer\", \"contract\"} or `none — <why>`")
    # 8c. a migration that drops or renames a column or field names its merged expand step
    problem = expand_contract_problem(plan, entries, repo, head_hits)
    if problem:
        c.fail("expand-contract", problem)
    # 9. the oracle can run it
    c.cmd_sources = []
    for t in tests:
        label = t.get("name") or t.get("test_path")
        if not nonempty(t.get("name")):
            c.fail("oracle-ready", f"test {label!r}: no `name`")
        if not t.get("visual") and not nonempty(t.get("cmd")):
            c.fail("oracle-ready", f"test {label!r}: no `cmd`")
        elif nonempty(t.get("cmd")) and nonempty(t.get("name")):
            last = re.split(r"::|\.|/| › | > ", t["name"])[-1]
            if t["name"] not in t["cmd"] and last not in t["cmd"]:
                c.fail("oracle-ready", f"test {label!r}: `cmd` does not name the test")
        if nonempty(t.get("cmd")) or "cmd_source" in t:   # the command names where it comes from (gate.md)
            source, problem = cmd_source(t, repo, files)
            if problem:
                c.fail("oracle-ready", f"test {label!r}: {problem}")
            else:
                c.cmd_sources.append({"name": t.get("name"), "cmd_source": source})
        signal = t.get("red_signal")
        if is_red_green(t):
            if not nonempty(signal):
                c.fail("oracle-ready", f"test {label!r}: a red->green entry needs a `red_signal`")
            elif signal.strip().lower().rstrip(":!.") in GENERIC_SIGNALS or compile_signal(signal):
                c.fail("oracle-ready", f"test {label!r}: red_signal {signal!r} is generic or a compiler message (an "
                       "import or build failure: a test red for it is compile_red, which the oracle blocks)")
        elif signal not in (None, ""):
            c.fail("oracle-ready", f"test {label!r}: a guard, existing_unchanged or visual entry has no red_signal")
        if t.get("existing_unchanged") and isinstance(t.get("test_path"), str) and not repo.exists(t["test_path"]):
            c.fail("oracle-ready", f"test {label!r}: existing_unchanged but {t['test_path']} is not on the base")
        if t.get("existing_unchanged") and t.get("test_path") in files:
            c.fail("test-files", f"test {label!r}: existing_unchanged, but {t.get('test_path')} is in files_to_change")
    # 10. invariants cover the plan, 16. the edge list
    invariants = obj_list(plan.get("invariants_and_edge_cases"))
    covered = {}
    for inv in invariants:
        refs = inv.get("ref") if isinstance(inv.get("ref"), list) else [inv.get("ref")]
        test = inv.get("test")
        if not nonempty(inv.get("invariant")):
            c.fail("invariants", f"invariant {refs}: `invariant` is empty")
        na_test = isinstance(test, str) and NA.match(test)
        if na_test and not all(isinstance(r, str) and r.startswith("edge:") for r in refs):
            c.fail("invariants", f"invariant {refs}: only an edge may be `N/A — <why>`; an AC or area names a test")
        elif na_test and not na_reason_ok(test):
            c.fail("invariants", f"invariant {refs}: `N/A — <why>` needs a reason of at least three words")
        elif not na_test and test not in names:
            c.fail("invariants", f"invariant {refs}: test {test!r} is not a name in red_green_tests")
        for r in refs:
            covered.setdefault(r, []).append(test)
    if not docs_s:
        for ac in acs:
            if ac not in covered:
                c.fail("invariants", f"{ac} has no invariants_and_edge_cases entry")
        for area in sorted(active):
            if area not in covered:
                c.fail("invariants", f"risk area {area} has no invariants_and_edge_cases entry")
    if code_task:
        for edge in EDGES:
            kinds, areas = EDGE_NEEDS[edge]
            why = ([f"kind {kind}"] if kind in kinds else []) + sorted(active & areas)   # every tier, XS included
            if why and f"edge:{edge}" not in covered:
                c.fail("edges", f"edge:{edge} is required by {', '.join(why)} (plan.md section 2): add an "
                       "invariants_and_edge_cases entry with a test, or `N/A — <why>`")
    for r in covered:
        if isinstance(r, str) and r.startswith("edge:") and r[5:] not in EDGES:
            c.fail("edges", f"{r} is not an edge of the list: {', '.join(EDGES)}")
    # 11. every test file is accounted for
    guard_paths = {g.get("path") for g in guards}
    for g in guards:
        if not nonempty(g.get("reason")):
            c.fail("test-files", f"unchanged_guards {g.get('path')!r}: no `reason`")
        if g.get("path") not in files:
            c.fail("test-files", f"unchanged_guards {g.get('path')!r} is not in files_to_change")
    rg_paths = {t.get("test_path") for t in red_green}
    visual_paths = {t.get("test_path") for t in visual if not is_proof_spec(t)}
    prod_set = set(production)
    for p in files:
        if _IS_TEST(p) and p not in prod_set and p not in rg_paths | visual_paths and p not in guard_paths:
            c.fail("test-files", f"{p} is a test file in files_to_change, neither a red->green or visual test_path "
                   "nor in unchanged_guards")
    for p in sorted(x for x in visual_paths if clean_path(x)):
        if p not in files and not repo.exists(p):
            c.fail("test-files", f"visual entry's proof spec {p} is neither in files_to_change nor on the base "
                   "(or name the capture as `proof:<name>`)")
    for t in tests:
        if is_guard(t) and t.get("test_path") not in guard_paths:
            c.fail("test-files", f"guard test {t.get('name')!r}: its file {t.get('test_path')} is not in unchanged_guards "
                   "(an existing test the task does not touch is `\"existing_unchanged\": true` instead)")
        if (is_red_green(t) or is_guard(t)) and t.get("test_path") not in files:
            c.fail("test-files", f"test {t.get('name')!r}: test_path {t.get('test_path')} is not in files_to_change")
    for p in production:
        if p not in files:
            c.fail("test-files", f"production_paths {p} is not in files_to_change")
        if p in rg_paths or p in guard_paths:
            c.fail("test-files", f"{p} is both in production_paths and a test path")
    # 12. alternatives
    alternatives = obj_list(plan.get("alternatives_rejected"))
    good_alt = [a for a in alternatives if nonempty(a.get("design")) and nonempty(a.get("why_lost"))]
    if len(good_alt) != len(as_list(plan.get("alternatives_rejected"))):
        c.fail("alternatives", "each alternatives_rejected entry is {\"design\", \"why_lost\", \"decision\"}, all "
               "non-empty")
    decided = {m.group(1) for e in entries if e[1] == "decision" for m in [re.match(r"\s*(Q\d+)\b", e[2])] if m}
    for a in good_alt:                     # plan.md section 2: a rejected design is a choice, recorded and recounted
        qid = a.get("decision").strip() if isinstance(a.get("decision"), str) else ""
        if qid not in decided:
            c.fail("alternatives", f"alternatives_rejected {str(a.get('design'))[:60]!r}: `decision` names no "
                   f"`decision: Q<n> …` line of the journal ({qid or 'missing'})")
    if tier == "L" or plan.get("tier") == "L":
        if not good_alt:
            c.fail("alternatives", "a tier L plan needs at least one alternatives_rejected entry")
    # 13. tier by rule: the plan's tier is the predicted one; only XS may be planned as M (its line count is unknown)
    declared = plan.get("tier")
    if promote and declared in ("XS", "S"):
        c.fail("tier", f"tier {declared}: an adopted PR under a landing request (`steer: land=merge`) is planned at "
               "tier M or higher (plan.md section 3; a docs-only one, tier S, stays S)")
    elif declared in TIERS and declared != tier and not (tier in ("XS", "S") and declared == "M" and (
            tier == "XS" or promote)):
        c.fail("tier", f"tier {declared} is not the predicted tier {tier} ({'; '.join(tier_reasons)})")
    problem = root_scope_problem(spec, tier, entries)
    if problem:
        c.fail("scope", problem)
    # 14. traces (I8)
    if spec["errors"]:
        for err in spec["errors"]:
            c.fail("traces", err)
    if not acs and not docs_s:
        c.fail("traces", "the spec has no AC")
    if len(set(acs)) != len(acs):
        c.fail("traces", "an AC number is used twice on the spec: line")
    sources = [request_text] + steer_texts + ref_texts
    for ac in spec["acs"]:
        trace = ac["trace"]
        if trace is None:
            c.fail("traces", f"{ac['id']}: no `| trace: \"<verbatim sentence>\"`")
        elif not any(norm(trace) in norm(s) for s in sources):
            c.fail("traces", f"{ac['id']}: the trace is not verbatim in request:, a steer: line or REQUEST_REF: "
                   f"{trace[:80]!r}")
        elif len(norm(trace)) < 12 and not any(norm(trace).rstrip(".!?。！？ ") == norm(s).rstrip(".!?。！？ ")
                                               for src in sources for s in sentences(src)):
            c.fail("traces", f"{ac['id']}: the trace is a fragment shorter than 12 characters and not a whole sentence")
    # the non-functional targets: one AC-NFR-<AREA> per active PERF, RELY or PRIV area, none for another area
    nfr_seen = {}
    for nfr in spec["nfr"]:
        area = nfr["area"]
        if area not in NFR_AREAS or area not in active:
            c.fail("traces", f"{nfr['id']}: only an active {', '.join(NFR_AREAS)} area has an AC-NFR target")
        if area in nfr_seen:
            c.fail("traces", f"{nfr['id']} is written twice on the spec: line")
        nfr_seen[area] = nfr
        if not (re.search(r"\d", nfr["text"]) or re.search(r'(?i)\bpolicy\s+["`][^"`]+["`]', nfr["text"])):
            c.fail("traces", f"{nfr['id']}: the target needs a number or a named policy (`policy \"<name>\"`)")
        if nfr["trace"] is None and not nonempty(nfr["derived"]):
            c.fail("traces", f"{nfr['id']}: no `| trace: \"<verbatim sentence>\"` and no `| derived: <source>`")
        elif nfr["trace"] is not None and not any(norm(nfr["trace"]) in norm(s) for s in sources):
            c.fail("traces", f"{nfr['id']}: the trace is not verbatim in request:, a steer: line or REQUEST_REF")
    for area in NFR_AREAS:
        if area in active and area not in nfr_seen:
            c.fail("traces", f"risk area {area} is active: the spec: line needs `AC-NFR-{area}: <number or named "
                   "policy> | trace: \"…\"` (or `| derived: <source>`)")
    citations, context, for_human = None, [], []
    request_prose = "" if root else prose(request_text, logs=False)   # a subtask's request: line is not the user's
    ref_prose = [prose(r) for r in ref_texts]
    # plan.md section 4: a request mostly in another language than English or Vietnamese
    foreign = any(mostly_foreign(t) for t in [request_prose] + ref_prose
                  + [t for t in steer_texts if not re.fullmatch(r"\s*land\s*=\s*(?:merge|pr)\s*", t)])
    repro = [r for t in [request_text] + ref_texts for r in repro_regions(t)]
    expected = [r for t in [request_text] + ref_texts for r in expected_regions(t)]
    for nc in spec["not_covered"]:
        if nc["sentence"] is None:
            c.fail("traces", f"not covered entry is not `\"<sentence>\" — <why>`: {nc.get('raw', '')[:80]!r}")
            continue
        if not any(norm(nc["sentence"]) in norm(s) for s in sources):
            c.fail("traces", f"not covered sentence is not verbatim in the request: {nc['sentence'][:80]!r}")
            continue
        restated = RESTATES.match(nc["why"])
        if restated:
            problem = restates_problem(nc["sentence"], restated.group(1), sources, spec)
            if problem:
                c.fail("not-covered", f"`restates`: {problem}: {nc['sentence'][:80]!r}")
            continue
        if LANDING_WHY.match(nc["why"]):
            if not landing or not any(norm(nc["sentence"]) in norm(t) for t in landing_words):
                c.fail("not-covered", "`the landing request (steer)`: only in an adopted PR's task pr-<n>, for words of "
                       "the `steer:` line written right after its bare `steer: land=merge` line: "
                       f"{nc['sentence'][:80]!r}")
            continue
        sibling = COVERED_BY.match(nc["why"])
        if sibling:
            if sibling.group(1) not in siblings:
                c.fail("not-covered", f"`covered by subtask {sibling.group(1)}`: not a split sibling of this subtask "
                       f"(a `split:` line of the root journal, not this task): {nc['sentence'][:80]!r}")
            continue
        alien = foreign or mostly_foreign(nc["sentence"])
        bare = norm(nc["sentence"]).rstrip(".!?。！？ ")
        unlabelled = norm(LEAD_LABEL.sub("", nc["sentence"], count=1)).rstrip(".!?。！？ ")
        under = (lambda regions: any(bare in r or (unlabelled and unlabelled in r) for r in regions))
        hoped = under(expected)          # under an `Expected …` label: a request, never context
        in_repro = under(repro)          # under `Steps to reproduce`
        # a sentence mostly in Vietnamese, not a reproduction step, is a request on every tier: an AC traces
        # it, or it is settled as any request (`out of scope per`, a challenger's quote); never `context`
        viet = not alien and not in_repro and mostly_vietnamese(nc["sentence"])
        # tiers XS and S: no challenger reads the plan, so a `when`/`if` sentence outside `Steps to reproduce` is a
        # request: an AC traces it (or `restates` one), or it is listed `— for the human` (plan.md section 4)
        cond_ask = WHEN_IF.search(nc["sentence"]) if effective in ("XS", "S") and not in_repro else None
        if FOR_HUMAN.match(nc["why"]):
            if alien or cond_ask:
                for_human.append({"sentence": nc["sentence"], "why": nc["why"]})
            else:
                c.fail("not-covered", "`for the human`: only for a request mostly in a language other than English or "
                       f"Vietnamese, or a `when`/`if` sentence on tier XS or S: {nc['sentence'][:80]!r}")
            continue
        if cond_ask:
            c.fail("not-covered", f"tier {effective}, a sentence holding {cond_ask.group(1)!r} outside `Steps to "
                   "reproduce`: a request no challenger reads, traced by an AC or listed `— for the human`: "
                   f"{nc['sentence'][:80]!r}")
            continue
        label = CONTEXT_WHY.match(nc["why"])
        if label:
            quoted, cond = False, WHEN_IF.search(nc["sentence"])
            if cond and effective not in ("XS", "S"):
                if citations is None:
                    citations = challenger_citations(ev)
                key = norm(nc["sentence"]).rstrip(".!?。！？ ").lower()
                quoted = any(key in text and "context" in text for text in citations)
            problem = context_problem(nc["sentence"], effective, quoted, repro=in_repro, foreign=alien)
            if not problem and viet:
                problem = ("it is mostly Vietnamese and not under a `Steps to reproduce` label: a request on every "
                           "tier, traced by an AC (or `out of scope per`, or a challenger's quote), never context")
            if not problem and hoped:
                problem = "it is under an `Expected …` label: what the user expects is a request, never context"
            if not problem and label.group(1) == "conditional" and not cond:
                problem = "`conditional` is only for a sentence holding `when` or `if`"
            if problem:
                c.fail("not-covered", f"`context ({label.group(1)})`: {problem}; a sentence "
                       f"that asks for something is traced or settled as any other: {nc['sentence'][:80]!r}")
            else:
                context.append({"sentence": nc["sentence"], "why": nc["why"], "conditional": bool(cond)})
            continue
        verb = imperative_lead(nc["sentence"])
        obligation = OBLIGATION.search(nc["sentence"]) or REQUEST_WORDS.search(nc["sentence"])
        if not (obligation or verb or alien or hoped or viet):
            continue
        asked = repr(obligation.group(1)) if obligation else (f"the imperative {verb!r}" if verb else
                                                              "a request in another language" if alien else
                                                              "text under an `Expected …` label" if hoped else
                                                              "a sentence mostly in Vietnamese")
        per = OUT_OF_SCOPE.match(nc["why"])
        if alien and effective in ("XS", "S"):
            c.fail("not-covered", f"tier {effective}, a request mostly in a language other than English or "
                   "Vietnamese: every sentence is traced by an AC or listed `— for the human` (no challenger reads it):"
                   f" {nc['sentence'][:80]!r}")
            continue
        if per and not overlaps(per.group(1), nc["sentence"]) and any(
                norm(per.group(1)) in norm(s) for s in [request_text] + steer_texts):
            continue
        if citations is None:
            citations = challenger_citations(ev)
        key = norm(nc["sentence"]).rstrip(".!?。！？ ").lower()
        disposed = any(key in norm(d).lower() for d in as_list(plan.get("dispositions")) if isinstance(d, str))
        if not (disposed and any(key in text for text in citations)):
            c.fail("not-covered", f"not covered sentence asks for something ({asked}):"
                   f" its reason must start `out of scope per \"<another request or steer sentence>\"`, or a "
                   f"challenger's PLAN-SPEC item must quote it and `dispositions` record it: {nc['sentence'][:80]!r}")
    claimed = [a["trace"] for a in spec["acs"] + spec["nfr"] if a["trace"]] + [n["sentence"] for n in
                                                                                spec["not_covered"] if n["sentence"]]
    for sentence in sentences(request_prose):
        if not any(overlaps(sentence, cl) for cl in claimed):
            c.fail("traces", f"request sentence neither traced by an AC nor listed as not covered: {sentence[:80]!r}")
    for ref in ref_prose:                  # every REQUEST_REF file whose sha256 is on the spec: line
        for sentence in sentences(ref):
            if not any(overlaps(sentence, cl) for cl in claimed):
                c.fail("traces", f"REQUEST_REF sentence neither traced by an AC nor listed as not covered: "
                       f"{sentence[:80]!r}")
    c.foreign, c.for_human = foreign, for_human
    # the spec's `nfr:` field: required when PERF, RELY, UI or DATA is active
    for value in spec["nfr_field"]:
        if not (NFR_NONE.match(value) or NFR_TARGET.search(value) or re.search(r'(?i)\bpolicy\s+["`][^"`]+["`]', value)):
            c.fail("traces", f"`nfr: {value[:60]}`: give targets as a comparison, a number and a unit (`p95 under "
                   "200 ms`) or a named policy (`policy \"<name>\"`), or `nfr: none stated — production.md defaults`")
    if len(spec["nfr_field"]) > 1:
        c.fail("traces", "`nfr:` is written more than once on the spec: line")
    needs_nfr = sorted((active | set(hinted)) & set(NFR_FIELD_AREAS))
    if needs_nfr and not spec["nfr_field"]:
        c.fail("traces", f"risk area {', '.join(needs_nfr)} active: the spec: line needs `nfr: <targets>` or "
               "`nfr: none stated — production.md defaults`")
    # 15. one derived: line per spec field
    derived = {}
    for _, _, text in (e for e in entries if e[0] > (request[0] if request else -1) and e[1] == "derived"):
        found = re.match(r'^(\w+)\s*=\s*(.*?)\s+(?:—|--)\s+(?:from\s+"(.*)"|(default))\s*$', text.strip(), re.S)
        if not found:
            c.fail("derived", f"derived: line not in the form `<field> = <value> — from \"<sentence>\" | default`: "
                   f"{text[:80]!r}")
            continue
        derived[found.group(1)] = (found.group(2).strip(), found.group(3))
    for field in SPEC_FIELDS:
        value = spec.get(field)
        if not value:
            c.fail("derived", f"the spec: line has no {field}=")
            continue
        if field not in derived:
            c.fail("derived", f"{field}={value} has no derived: line")
            continue
        dvalue, source = derived[field]
        if same_value(field, dvalue, value, spec) is False:
            c.fail("derived", f"the newest derived: {field} = {dvalue} differs from the spec's {value}")
        if source is not None and not any(norm(source) in norm(s) for s in sources):
            c.fail("derived", f"derived: {field}: the source sentence is not verbatim in the request: {source[:80]!r}")
    # 17. priority (plan.md section 3): impact words in the user's words hold P2 or P3 to at least P1
    c.context, c.priority_words = context, []
    stated = derived.get("priority", (None, None))[1]
    stated = stated if stated is not None and STATED_PRIORITY.search(stated) else None
    if spec.get("priority") in ("P2", "P3") and kind != "docs":
        for text in [request_text] + steer_texts + [code_free(r) for r in ref_texts]:   # logs count here
            for impact, pattern in PRIORITY_RE.items():
                c.priority_words += [(impact, m.group(0)) for m in pattern.finditer(text)]
        c.priority_words = sorted(set(c.priority_words))
        if c.priority_words and not stated:
            c.fail("priority", f"priority={spec['priority']}, but the request holds "
                   + ", ".join(f"{impact} word {word!r}" for impact, word in c.priority_words[:4])
                   + ": a security hole, data loss, a money error or an outage is at least P1 (plan.md sections 1 "
                   "and 3), unless the user stated the priority (`derived: priority = … — from \"<their sentence "
                   "naming it>\"`)")
    # plan.md section 4: on a request mostly in another language, P2 or P3 only once a challenger confirms it
    if foreign and spec.get("priority") in ("P2", "P3") and kind != "docs" and not priority_confirmed(
            ev, spec["priority"]):
        c.fail("not-covered", f"priority={spec['priority']} on a request mostly in a language other than English or "
               "Vietnamese, whose impact words the self-check cannot read: at least P1, unless a challenger's passing "
               f"PLAN-SPEC evidence confirms `priority {spec['priority']}` (from round 2; tiers XS and S have none)")
    return c, tier, effective, tier_reasons, facts, active, questions


IMPERATIVE_LEAD = re.compile(r"^[\s\-*•>#\d.)(\"'`]*([^\W\d_][\w'’-]*)", re.U)
LEAD_LABEL = re.compile(r"^(?:[^\W\d_][\w'’-]*\s+){0,2}[^\W\d_][\w'’-]*\**\s*:\**\s*", re.U)
PAST_IRREGULAR = frozenset(("got", "took", "threw", "broke", "hung", "froze", "became", "showed"))


def lead_words(sentence):
    """(the first word as written, the lower-case words of its clause) after list markers, a label of up to three
    words (`Feature:`, `Note:`, `Expected:`) and leading adverbs or courtesy words (`Also`, `Then`, `Kindly,`,
    `Additionally,`); (None, []) when the sentence starts with no word. A hyphenated word is one word."""
    text = sentence
    for _ in range(12):
        before = text
        text = re.sub(r"^[\s\-*•>#\d.)(\"'`_]+", "", text)
        first = WORD_TOKEN.match(text)
        if first and first.group(0).lower().replace("’", "'") in CHANGE_VERBS:
            break                                   # `Fix: …` stays a request
        label = LEAD_LABEL.match(text)
        if label and not text[label.end():].strip():
            return None, []                         # a label alone (`Export:`)
        if label:
            text = text[label.end():]
        first = WORD_TOKEN.match(text)
        if first and first.group(0).lower().replace("’", "'") in LEAD_ADVERBS:
            text = text[first.end():].lstrip(" \t,!")
        if text == before:
            break
    first = WORD_TOKEN.match(text)
    if not first:
        return None, []
    clause = CLAUSE_END.split(text, maxsplit=1)[0]
    return first.group(0), [w.lower().replace("’", "'") for w in WORD_TOKEN.findall(clause)]


def imperative_lead(sentence):
    """The first word when the sentence starts with an English imperative (IMPERATIVE_VERBS, CHANGE_VERBS included),
    read after list markers, a label (`Feature: export …`) and leading adverbs or courtesy words (`Also save …`,
    `Kindly export …`), else None. A CHANGE_VERBS word always counts; another verb (or a hyphenated word with a verb
    part: `Sign-in`, `Re-render`) does not when it is the subject of a copula, an auxiliary or a descriptive verb form,
    up to three words on and before a determiner (`Export is broken`, `Save button does nothing`, `Export runs
    nightly`, `Test case 3 crashes`, `Open source projects use …`); a past form followed by `by`, `from`, `via` or
    `through` is a participle, not a verb (`Store results returned by the API …` is a request)."""
    first, words = lead_words(sentence)
    if not words:
        return None
    if words[0] in CHANGE_VERBS:
        return first
    parts = words[0].split("-")
    if not (words[0] in IMPERATIVE_VERBS or len(parts) > 1 and (parts[0] in IMPERATIVE_VERBS or parts[-1] in
                                                                  IMPERATIVE_VERBS | CHANGE_VERBS)):
        return None
    for i in range(1, min(len(words), 4)):
        word, after = words[i], (words[i + 1] if i + 1 < len(words) else "")
        if word in DETERMINERS:
            break
        if word in COPULA_AUX or word in SUBJECT_VERBS:
            if i >= 2 and after in PARTICIPLE_NEXT and (word.endswith("ed") or word in PAST_IRREGULAR):
                break
            return None
        if i >= 2 and word in PLURAL_VERBS and words[i - 1].endswith("s") and words[i - 1] not in DETERMINERS:
            return None
    return first


def context_problem(sentence, tier=None, quoted=False, repro=False, foreign=False):
    """Why a `not covered: "<s>" — context (…)` sentence is not context (None: it is): a request word, a leading
    verb that asks for a change, an imperative (a sentence under a `Steps to reproduce` label, `repro`, may start
    with one that is not a CHANGE_VERBS word), a question or an exclamation; any sentence of a request mostly in
    another language (`foreign`). `when` and `if`: on tiers XS and S only under `Steps to reproduce` (cmd_selfcheck
    refuses the rest first); on M and L (and an unknown tier) only once a challenger's PLAN-SPEC evidence quotes it
    as context (`quoted`)."""
    if foreign:
        return ("the request is mostly in a language other than English or Vietnamese: every sentence of it is a "
                "request (an AC, `out of scope per`, a challenger's quote, or `for the human`)")
    found = REQUEST_WORDS.search(sentence)
    if found:
        return f"it holds the request word {found.group(1)!r}"
    first, words = lead_words(sentence)
    if words and words[0] in CHANGE_VERBS:
        return f"it starts with the verb {first!r}"
    verb = imperative_lead(sentence)
    if verb and not repro:
        return f"it starts with the imperative {verb!r}, which asks for something"
    if sentence.rstrip().endswith(("?", "!", "？", "！")):
        return "it is a question or an exclamation"
    found = WHEN_IF.search(sentence)
    if found and tier not in ("XS", "S") and not quoted:
        return (f"it holds {found.group(1)!r}: on tier {tier or 'M or L'} a challenger's PLAN-SPEC evidence must quote "
                "it as context (from round 2)")
    return None


def conditional_context(spec_text):
    """The `not covered: "<s>" — context (…)` sentences of a spec: line that hold `when` or `if`. The reviewer's SPEC-DRIFT evidence quotes EVERY context sentence on
    every tier (review.md; check_review.py reads them with parse_spec and adds this subset)."""
    spec = parse_spec(spec_text) if isinstance(spec_text, str) else spec_text
    return [nc["sentence"] for nc in spec.get("not_covered", []) if nc.get("sentence") and nc.get("why")
            and CONTEXT_WHY.match(nc["why"]) and WHEN_IF.search(nc["sentence"])]


HYPHENS = {ord(ch): "-" for ch in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"}


def promotion_text(text):
    """A P2's text as the promotion rule reads it: any dash is `-`, a backslash path a slash path, a leading `./`
    gone; an AC id written `ac-2`, `AC 2`, `AC2`, `AC‑2` or `acceptance criterion 2` is `AC-2` (`ac nfr perf` is
    `AC-NFR-PERF`); `red signal` is `red_signal`."""
    text = str(text or "").translate(HYPHENS).replace("\\", "/")
    text = re.sub(r"(?<![\w./-])\./", "", text)
    text = re.sub(r"(?i)\bac[\s_-]*nfr[\s_-]*([a-z]+)\b", lambda m: "AC-NFR-" + m.group(1).upper(), text)
    text = re.sub(r"(?i)\b(?:ac|acceptance[\s-]+criteri(?:on|a))[\s_#-]*(\d+)\b", lambda m: f"AC-{int(m.group(1))}",
                  text)
    return re.sub(r"(?i)\bred[\s-]+signals?\b", "red_signal", text)


def p2_promotes(description, proposed_fix=None, category=None):
    """review.md §7 (plan.md section 6 points there): why an open P2 is a mislabelled, blocking P1 — its description,
    proposed_fix or category (promotion_text: `ac 2` is `AC-2`) states a defect of DEFECT_SIGNALS (a crash, data
    loss, a wrong result, a security hole, a race, `AC-2 fails`, a contrast or keyboard failure …) — or None. Naming
    a file, an AC id or a screen is not a defect; "no security impact" (NO_DEFECT) states none."""
    text = NO_DEFECT.sub(" ", promotion_text("\n".join(str(x) for x in (description, proposed_fix, category) if x)))
    found = DEFECT.search(text)
    return f"states a defect ({found.group(0)!r})" if found else None


def same_value(field, a, b, spec):
    if field == "scope":
        return {p.strip().rstrip("/") for p in re.split(r"[,\s]+", a) if p.strip()} == set(spec["scope_paths"])
    return a.strip("`").lower() == b.strip("`").lower()


def read_budget(tier, nfiles):
    if tier == "L":
        return min(30, 12 + 2 * nfiles)
    if tier == "M":
        return min(20, 6 + nfiles)
    return 0


def ref_texts_for(spec, root, ev):
    texts, errors = [], []
    for name, digest in spec["request_refs"]:
        candidates = [name] if os.path.isabs(name) else [os.path.join(ev, name), os.path.join(ev, os.path.basename(name))]
        if root and not os.path.isabs(name):
            candidates.append(os.path.join(root, name))
        path = next((p for p in candidates if os.path.isfile(p)), None)
        if path is None:
            errors.append(f"request_ref {name} not found (looked in {', '.join(candidates)})")
            continue
        data = read_bytes(path, "the request reference")
        if sha256(data) != digest.lower():
            errors.append(f"request_ref {name}: sha256 {sha256(data)} differs from the spec: line's {digest}")
            continue
        texts.append(data.decode("utf-8", "replace"))
    return texts, errors


def cmd_selfcheck(args):
    plan, raw = load_plan(args.plan)
    entries = load_journal(args.journal)
    spec_entry = newest(entries, "spec")
    if not spec_entry or not newest(entries, "request"):
        raise BadInput("the journal has no request: or no spec: line")
    spec = parse_spec(spec_entry[2])
    root, ev = paths_from_journal(args.journal, args.repo)
    repo = open_repo(args, spec, root)
    ref_texts, ref_errors = ref_texts_for(spec, root, ev)
    diff_files = None
    if args.head:                          # an adopted PR: the plan describes the diff that exists
        head = repo.git("rev-parse", "--verify", "--quiet", f"{args.head}^{{commit}}")
        start = repo.git("merge-base", repo.sha, head.decode().strip()) if head else None
        if not head or not start:
            raise BadInput(f"--head {args.head!r} is not a commit with a merge base with {repo.rev}")
        listed = repo.git("diff", "--name-only", "--no-renames", "-z", start.decode().strip(), head.decode().strip())
        diff_files = sorted(p for p in (listed or b"").decode("utf-8", "replace").split("\0") if p)
        head_hits = head_drop_hits(repo, start.decode().strip(), head.decode().strip(),
                                   [p for p in diff_files if "DATA" in path_areas(p) and not _IS_TEST(p)
                                    and not is_doc(p)])
    else:
        head_hits = None
    c, tier, effective, tier_reasons, facts, active, questions = selfcheck(plan, raw, spec, entries, repo, ref_texts,
                                                                          ev, diff_files, args.journal, head_hits)
    for err in ref_errors:
        c.fail("traces", err)
    files = [e.get("path") for e in obj_list(plan.get("files_to_change"))]
    out = {
        "tool": "check_plan.py selfcheck",
        "plan_file": os.path.abspath(args.plan),
        "plan_sha256": sha256(raw),
        "contract_sha256": contract_hash(plan),
        "base": repo.sha,
        "result": "FAIL" if c.failed else "PASS",
        "failed_checks": c.failed,
        "tier": f"{tier} (predicted)",
        "tier_reasons": tier_reasons,
        "declared_tier": plan.get("tier"),
        "high_risk_files": facts["high_risk"],
        "locked_files": facts["locked"],
        "challengers_needed": 0 if effective in ("XS", "S") else 2,
        "read_budget_round1": read_budget(effective, len(files)),
        "files": len(files),
        "files_to_change": [p for p in files if isinstance(p, str)],
        "acs": [a["id"] for a in spec["acs"]],
        "active_areas": sorted(active),
        "open_questions": sorted(questions),
        "changed_signatures": [s for s in as_list(plan.get("changed_signatures")) if isinstance(s, str)],
        "external_consumers": plan.get("external_consumers"),
        "nfr": spec["nfr_field"][0] if spec["nfr_field"] else None,
        "visual_only": bool(plan.get("kind") == "behaviour" and any(t.get("visual") for t in obj_list(
            plan.get("red_green_tests"))) and not any(is_red_green(t) for t in obj_list(plan.get("red_green_tests")))),
        "priority": spec.get("priority"),
        "priority_words": [{"impact": i, "word": w} for i, w in getattr(c, "priority_words", [])],
        "context_sentences": getattr(c, "context", []),   # not covered as context: the report lists them
        # on XS/S the reviewer's SPEC-DRIFT evidence quotes each of these as context (review.md)
        "conditional_context": [x["sentence"] for x in getattr(c, "context", []) if x.get("conditional")],
        "foreign_request": getattr(c, "foreign", False),   # mostly in another language than English or Vietnamese
        "for_human": getattr(c, "for_human", []),          # `not covered: "<s>" — for the human`: the report lists them
        "red_signals": [t.get("red_signal") for t in obj_list(plan.get("red_green_tests"))
                        if is_red_green(t) and nonempty(t.get("red_signal"))],
        "cmd_sources": getattr(c, "cmd_sources", []),      # where each test's cmd comes from (gate.md)
        "spec_mark": spec_mark(entries),                   # the spec: or narrowed: line this run read
    }
    if diff_files is not None:
        out["head_diff_files"] = diff_files
    # a plan whose production files_to_change exceed the 20 a reviewer can be held to look at
    # (check_review.py LOOK_CAP, review.md section 3) is never planned: exit 2 at station 1, the class
    # `stuck: diff_too_large` (unblock.md, T4: split), before any challenger call
    production = [p for p in out["files_to_change"] if clean_path(p) and GR.is_production(p, [
        x for x in as_list(plan.get("production_paths")) if isinstance(x, str)])]
    too_large = len(set(production)) > LOOK_CAP
    if too_large:
        err = (f"diff_too_large: split the change — the plan changes {len(set(production))} production files, more "
               f"than the {LOOK_CAP} a reviewer can be held to look at (review.md §3, §7): write `stuck: "
               "diff_too_large` and split the task (unblock.md, T4)")
        c.fail("diff_too_large", err)
        out.update({"result": "FAIL", "failed_checks": c.failed, "errors": [err], "diff_too_large": True,
                    "production_files": sorted(set(production))})
        sys.stderr.write(f"check_plan.py selfcheck: {err}\n")
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 2 if too_large else 1 if c.failed else 0


# ---------------------------------------------------------------- check (one challenger answer)

def json_objects(text):
    """Top-level JSON objects in the text, found with a string-aware brace scanner."""
    found, depth, start, in_string, escape = [], 0, None, False, False
    for i, ch in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"' and depth > 0:
            in_string = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(text[start:i + 1])
                except ValueError:
                    obj = None
                if isinstance(obj, dict):
                    found.append(obj)
    return found


def location_kind(loc, plan, spec, repo, files):
    """Return None when the location stands, else the reason the issue is dropped (plan.md section 6)."""
    if loc.startswith("plan:"):
        field = re.match(r"plan:([A-Za-z_]+)", loc)
        if field and field.group(1) in plan:
            return None
        return f"plan field {loc[5:]!r} does not exist"
    if loc.startswith("spec:"):
        name = loc[5:].strip()
        # an NFR acceptance criterion (`spec:AC-NFR-PERF`) and the `nfr:` field (`spec:nfr`) are spec
        # items too; an issue about them is kept, never dropped as a location that does not exist. The `nfr` field and
        # the target of each area that takes one (AC-NFR-PERF, -RELY, -PRIV) count even when the spec has none: the
        # issue may be that it is missing.
        if name in {a["id"] for a in spec["acs"] + spec["nfr"]} | {f"AC-NFR-{x}" for x in NFR_AREAS} or \
                name in SPEC_FIELDS + ("title", "request_ref", "non-goals", "not-covered", "nfr"):
            return None
        return f"spec item {name!r} does not exist"
    path = re.sub(r":\d+(?:-\d+)?$", "", loc.strip())
    if path in files or repo.exists(path):
        return None
    return f"{path} is neither on the base nor in the plan"


AGENT_CLI = {"claude": ("claude", "claude"), "grok": ("grok", "grok"), "antigravity": ("agy", "antigravity"),
             "agy": ("agy", "antigravity")}      # the agent in the answer's file name: (its CLI, its provider)


EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
HIGH_EFFORT_AREAS = frozenset({"SEC", "DATA", "AUTH"})


def effort_needed(plan, tier):
    """reviewers.md, "The call commands — read-only", Effort by risk: the least effort of a Claude or Grok challenger or reviewer call — `medium`
    on tier XS and S when the plan's active risk areas hold none of SEC, DATA, AUTH; `high` otherwise (an unknown
    tier or plan included). Antigravity keeps its default at every tier."""
    active = risk_entries(plan)[0] if isinstance(plan, dict) else {"SEC"}
    return "medium" if tier in ("XS", "S") and not active & HIGH_EFFORT_AREAS else "high"


def effort_short(cli, argv, needed):
    """Why the CLI call `argv` (after `preflight.py wrap … --`) runs under the effort `needed`, or None. Claude and
    Grok name it with a flag of preflight.EFFORT_FLAG (`--flag v` or `--flag=v`), at least once, and every
    `--effort` or `--reasoning-effort` occurrence meets `needed`; Antigravity names none."""
    found = []
    for i, arg in enumerate(argv):
        for flag in ("--reasoning-effort", "--effort"):
            if arg == flag:
                found.append((flag, argv[i + 1] if i + 1 < len(argv) else ""))
            elif arg.startswith(flag + "="):
                found.append((flag, arg.split("=", 1)[1]))
    name = os.path.basename(str(cli or ""))
    if name in ("agy", "antigravity"):
        return None if not found else f"the Antigravity call names effort {found[0][1]!r}: it keeps its default"
    try:
        flags = tuple(__import__("preflight").EFFORT_FLAG[name])
    except (ImportError, AttributeError, KeyError, TypeError):
        flags = {"claude": ("--effort",), "grok": ("--reasoning-effort", "--effort")}.get(name, ("--effort",))
    low = [v for _, v in found if v.strip().lower() not in EFFORT_LEVELS
           or EFFORT_LEVELS.index(v.strip().lower()) < EFFORT_LEVELS.index(needed)]
    if low or not any(f in flags for f, _ in found):
        return (f"the {name} call ran at effort {', '.join(v for _, v in found) or '(none named)'}: this task needs "
                f"`{flags[0]} {needed}` or more (reviewers.md, \"The call commands — read-only\", Effort by risk)")
    return None


def bind_run(run_dir, data, agent):
    """The answer is the untouched out.log of a finished run_logged.py run of that agent's CLI, called through
    `preflight.py wrap`. Returns (command line, exit code); bad input otherwise (exit 2)."""
    paths = {n: os.path.join(run_dir, n) for n in ("out.log", "exit", "cmdline")}
    if read_bytes(paths["out.log"], "the run's out.log") != data:
        raise BadInput(f"--answer is not byte for byte the out.log of {run_dir}: copy the answer untouched")
    code = read_text(paths["exit"], "the run's exit code").strip()
    if not re.fullmatch(r"-?\d+", code):
        raise BadInput(f"{run_dir} has no exit code yet: wait for the run to finish")
    cmdline = [re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), line)
               for line in read_text(paths["cmdline"], "the run's command line").split("\n") if line]
    wrap = next((i for i, a in enumerate(cmdline[:-1]) if os.path.basename(a) == "preflight.py"
                 and cmdline[i + 1] == "wrap"), None)
    if wrap is None or "--" not in cmdline[wrap:]:
        raise BadInput(f"{run_dir}: the call did not go through `preflight.py wrap … -- <cli>` (reviewers.md)")
    rest = cmdline[wrap + 2:]
    cli = cmdline[wrap + cmdline[wrap:].index("--") + 1:]
    want = AGENT_CLI.get(agent.lower())
    if want is None:
        raise BadInput(f"agent {agent!r} of the answer's file name is not one of {', '.join(AGENT_CLI)}")
    if not cli or os.path.basename(cli[0]) != want[0]:
        raise BadInput(f"{run_dir} ran {os.path.basename(cli[0]) if cli else 'nothing'!r}, not {want[0]!r}, the CLI of "
                       f"{agent}")
    named = [rest[i + 1] for i, a in enumerate(rest[:rest.index("--")]) if a == "--agent" and i + 1 < len(rest)]
    if any(n.lower() != want[1] for n in named):
        raise BadInput(f"{run_dir}: preflight.py wrap --agent {named[0]} is not {want[1]}")
    return cmdline, int(code)


def recorded_prompts(run_dir):
    """The prompt sha256s a run recorded: the first word of each line of `<run dir>/prompt` and `<run dir>/stdin`
    (run_logged.py), as check_review.py reads them."""
    found = []
    for name in ("prompt", "stdin"):
        path = os.path.join(run_dir, name)
        if os.path.isfile(path):
            found += [line.split()[0] for line in read_text(path, "the run's prompt record").splitlines() if line.split()]
    return found


def bind_prompt(args, plan, spec, tier, previous, agent):
    """plan.md section 5: --prompt is a prompt the run read (its sha256 recorded in `<run dir>/prompt` or `/stdin`),
    byte for byte what build_prompt.py --station plan --agent <agent> writes for its blocks, whose REQUEST, SPEC and
    DECISIONS are build_prompt's blocks of the journal before this seat's `call:` line (all of it before that line
    is written), whose PLAN block begins with the plan file and names every issue still open (--previous), with each
    REQUEST_REF of the spec, and whose `Read budget:` is not under the round's (read_budget, or the previous round's
    read_budget_next_round). Returns the prompt's sha256; bad input (exit 2) otherwise."""
    try:
        import build_prompt as bp  # noqa: E402
        helpers = (bp.parse_prompt, bp.rebuild, bp.read_budget_of, bp.prompt_block, bp.call_index, bp.request_block,
                   bp.spec_block, bp.decisions_block, bp.Refused)
    except (ImportError, AttributeError) as err:
        raise BadInput(f"build_prompt.py beside check_plan.py cannot rebuild a prompt ({err}): no answer is checked")
    data = read_bytes(args.prompt, "--prompt")
    digest = sha256(data)
    recorded = recorded_prompts(args.run_dir)
    if digest not in recorded:
        raise BadInput(f"--prompt {args.prompt} (sha256 {digest[:12]}…) is not a prompt {args.run_dir} read (recorded: "
                       f"{', '.join(h[:12] + '…' for h in recorded) or 'none'})")
    text = data.decode("utf-8", "replace")
    cwd = os.path.join(args.run_dir, "cwd")
    root = read_text(cwd, "the run's cwd").strip() if os.path.isfile(cwd) else None

    def body(name, source):
        try:
            return bp.prompt_block(name, source)[0]
        except bp.Refused as err:
            raise BadInput(f"build_prompt.py refuses the {name} block ({err})")
    try:
        nonce, blocks, spilled = bp.parse_prompt(text, root=root)
        budget = bp.read_budget_of(text)
        again = bp.rebuild("plan", blocks, nonce, spilled, agent=agent, read_budget=budget)
    except bp.Refused as err:
        raise BadInput(f"--prompt {args.prompt}: build_prompt.py --station plan refuses its blocks ({err})")
    except (ValueError, TypeError) as err:
        raise BadInput(f"--prompt {args.prompt} is not a prompt build_prompt.py wrote: {err}")
    if again != text:
        raise BadInput(f"--prompt {args.prompt} is not what build_prompt.py --station plan --agent {agent} writes for "
                       "its blocks: its rules or wording were changed; build it again and call again")
    lines = read_text(args.journal, "the journal")
    until = bp.call_index(lines, run=args.run_dir, answer=args.answer)
    want = {}
    try:
        want["REQUEST"] = bp.request_block(lines, until=until)
        want["SPEC"] = bp.spec_block(lines, until=until)
        decisions = bp.decisions_block(lines, until=until)
    except ValueError as err:
        raise BadInput(f"build_prompt.py refuses the journal before this seat's call: {err}")
    if decisions != "none" or "DECISIONS" in blocks:
        want["DECISIONS"] = decisions
    wrong = [n for n, t in want.items() if blocks.get(n) != body(n, t)]
    plan_text = read_text(args.plan, "the plan")
    held = blocks.get("PLAN")
    if held is None or not (held + "\n").startswith(body("PLAN", plan_text) + "\n"):
        wrong.append("PLAN (it begins with the plan file)")
    open_ids = [i.get("id") for i in as_list((previous or {}).get("open_issues")) if isinstance(i, dict)]
    lacking = [i for i in open_ids if not re.search(r"(?<![\w-])" + re.escape(str(i)) + r"(?![\w-])", held or "")]
    if lacking:
        wrong.append(f"PLAN (the open issues {', '.join(map(str, lacking))})")
    root_dir, ev = paths_from_journal(args.journal, args.repo)
    refs, errors = ref_texts_for(spec, root_dir, ev)
    if errors:
        raise BadInput("; ".join(errors))
    sent = [v for k, v in blocks.items() if re.fullmatch(r"REQUEST_REF(?:_\d+)?", k)]
    wrong += [f"REQUEST_REF {n}" for n, t in zip((r[0] for r in spec["request_refs"]), refs) if body("REQUEST_REF", t)
              not in sent]
    if wrong:
        raise BadInput(f"--prompt {args.prompt}: {', '.join(wrong)} not as build_prompt.py builds it for this task "
                       "(request-block, spec-block and decisions-block of the journal before this call, the plan "
                       "draft): build the prompt again from them and call again")
    # a challenged plan is tier M or L: a predicted XS or S is challenged only as M (plan.md section 3)
    need = previous.get("read_budget_next_round") if previous else read_budget(
        tier if tier in ("M", "L") else "M", len(obj_list(plan.get("files_to_change"))))
    if not isinstance(need, int) or budget is None or budget < need:
        raise BadInput(f"--prompt {args.prompt} gives `Read budget: {budget}`, under this round's {need} (plan.md "
                       f"section 5): build it again with --read-budget {need}")
    return digest


def run_bound(out):
    """A check output whose run directory still holds its answer byte for byte, from a run that exited 0, and still
    records the prompt the check bound (`prompt_sha256`)."""
    run_dir = out.get("run_dir")
    if not isinstance(run_dir, str) or out.get("run_exit") != 0:
        return False
    try:
        return sha256(read_bytes(os.path.join(run_dir, "out.log"), "out.log")) == out.get("answer_sha256") \
            and read_text(os.path.join(run_dir, "exit"), "exit").strip() == "0" \
            and re.fullmatch(r"[0-9a-f]{64}", str(out.get("prompt_sha256"))) is not None \
            and out["prompt_sha256"] in recorded_prompts(run_dir)
    except BadInput:
        return False


def parse_callers(path):
    text = read_text(path, "the callers file")
    heads = re.findall(r"^## (.+?) — (.+)$", text, re.M)
    counts = re.findall(r"^count: (\d+)\s*$", text, re.M)
    if not heads or len(heads) != len(counts):
        raise BadInput(f"{path}: every `## <signature> — <command>` heading needs its `count: <n>` line")
    return [(cmd.strip(), n) for (_, cmd), n in zip(heads, counts)]


def caller_count(repo, cmd):
    """The number of lines the callers-file heading `cmd` finds on the base (reviewers.md step 3's form
    `git grep [-n -w -F -i -E -I] -- '<pattern>'`, run on the base tree), or why it cannot be run again."""
    try:
        argv = shlex.split(cmd)
    except ValueError:
        argv = []
    flags, rest = argv[2:argv.index("--")] if "--" in argv else [], argv[argv.index("--") + 1:] if "--" in argv else []
    if argv[:2] != ["git", "grep"] or len(rest) != 1 or not set(flags) <= {"-n", "-w", "-F", "-i", "-E", "-I"}:
        return "it is not the `git grep [-n -w -F -i -E -I] -- '<pattern>'` form of reviewers.md step 3, which the check runs again"
    out = repo.git("grep", *flags, "-e", rest[0], repo.sha, "--")
    return len([x for x in (out or b"").decode("utf-8", "replace").splitlines() if x.strip()])


def cmd_check(args):
    plan, raw = load_plan(args.plan)
    entries = load_journal(args.journal)
    spec_entry = newest(entries, "spec")
    if not spec_entry:
        raise BadInput("the journal has no spec: line")
    spec = parse_spec(spec_entry[2])
    root, _ = paths_from_journal(args.journal, args.repo)
    repo = open_repo(args, spec, root)
    tier = plan_tier(plan, spec, repo)
    problem = root_scope_problem(spec, tier, entries)
    if problem:
        raise BadInput(problem + " (plan.md section 1)")
    name = ANSWER_NAME.match(os.path.basename(args.answer))
    if not name:
        raise BadInput("the answer file must be named plan-w<wave>-r<round>-<agent>[-retry].out")
    wave, rnd, agent, final = int(name.group(1)), int(name.group(2)), name.group(3), bool(name.group(4))
    if args.no_search_tool != bool(args.callers):
        raise BadInput("--no-search-tool and --callers go together")
    previous = load_json(args.previous, "the previous round") if args.previous else None
    if rnd > 1:
        if previous is None:
            raise BadInput("round 2 and later need --previous (the plan-round JSON of the round before)")
        if previous.get("wave") != wave or previous.get("round") != rnd - 1:
            raise BadInput(f"--previous is wave {previous.get('wave')} round {previous.get('round')}, "
                           f"not wave {wave} round {rnd - 1}")
    elif previous is not None:
        raise BadInput("round 1 has no --previous")
    answer_raw = read_bytes(args.answer, "the answer")
    run_cmdline, run_exit = bind_run(args.run_dir, answer_raw, agent)
    wrap = next(i for i, a in enumerate(run_cmdline[:-1]) if os.path.basename(a) == "preflight.py"
                and run_cmdline[i + 1] == "wrap")
    cli = run_cmdline[wrap + run_cmdline[wrap:].index("--") + 1:]       # as bind_run reads it
    short = effort_short(cli[0] if cli else "", cli[1:], effort_needed(plan, tier))
    if short:
        raise BadInput(short)
    prompt_sha = bind_prompt(args, plan, spec, tier, previous, agent)
    text = answer_raw.decode("utf-8", "replace")
    files = [e.get("path") for e in obj_list(plan.get("files_to_change"))]
    out = {"tool": "check_plan.py check", "answer_file": os.path.abspath(args.answer),
           "answer_sha256": sha256(answer_raw), "plan_sha256": sha256(raw), "contract_sha256": contract_hash(plan),
           "wave": wave, "round": rnd, "agent": agent, "final": final, "stand_in": bool(args.stand_in),
           "malformed": [], "notes": [], "checklist_failed": [], "issues": [], "dropped": [], "resolved": {},
           "votes": [], "raised_questions": [], "caller_search": "not_required",
           "run_dir": os.path.abspath(args.run_dir), "run_cmdline": run_cmdline, "run_exit": run_exit,
           "prompt_sha256": prompt_sha}
    objects = json_objects(text)
    if not text.strip() or run_exit != 0:
        out["verdict"] = "TRANSPORT"
        out["malformed"].append("empty answer" if run_exit == 0 else f"the run exited {run_exit}")
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 1
    if len(objects) != 1:
        out["verdict"] = "MALFORMED"
        out["malformed"].append("no JSON block: a question, a plan or prose instead of the answer" if not objects
                                else f"{len(objects)} JSON blocks; exactly one is required")
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 1
    ans = objects[0]
    bad = out["malformed"]
    declared = ans.get("verdict")
    if declared not in ("CONVERGED", "REVISE", "NEEDS_DECISION"):
        bad.append(f"verdict {declared!r} is not CONVERGED, REVISE or NEEDS_DECISION")
    acs = [a["id"] for a in spec["acs"]]
    required = ["PLAN-SPEC"] + [f"PLAN-{ac}" for ac in acs] + CHECK_IDS[1:]
    seen = {}
    checklist = ans.get("checklist")
    if not isinstance(checklist, list):
        bad.append("`checklist` is missing or not a list")
        checklist = []
    for item in checklist:
        iid = item.get("id") if isinstance(item, dict) else None
        if iid not in required:
            bad.append(f"checklist id {iid!r} is not one of the required IDs")
            continue
        if iid in seen:
            bad.append(f"checklist id {iid} answered twice")
            continue
        seen[iid] = item
        if not isinstance(item.get("pass"), bool):
            bad.append(f"{iid}: `pass` must be true or false")
        if not nonempty(item.get("evidence")):
            bad.append(f"{iid}: no evidence")
        if item.get("pass") is False:
            out["checklist_failed"].append(iid)
    for iid in required:
        if iid not in seen:
            bad.append(f"checklist id {iid} is missing")
    # proof of search on PLAN-COMPLETENESS
    signatures = [s for s in as_list(plan.get("changed_signatures")) if isinstance(s, str)]
    reopened = rnd == 1 or (previous or {}).get("completeness_reopened", True) \
        or signatures != (previous or {}).get("changed_signatures")
    comp = seen.get("PLAN-COMPLETENESS")
    evidence = str((comp or {}).get("evidence", ""))
    if comp and comp.get("pass") is True and reopened and "L" in (plan.get("tier"), tier):
        for e in obj_list(plan.get("files_to_change")):
            p = e.get("path")
            if not e.get("optional") and isinstance(p, str) and repo.exists(p) and p not in evidence:
                bad.append(f"PLAN-COMPLETENESS: tier L, the pass does not name the file read: {p}")
    if comp and comp.get("pass") is True and signatures and reopened:
        if args.callers:
            out["caller_search"] = "author_file"
            for cmd, count in parse_callers(args.callers):
                if cmd not in evidence or not re.search(r"\b" + count + r"\b", evidence):
                    bad.append(f"PLAN-COMPLETENESS: the pass does not cite `{cmd}` with its count {count}")
                found = caller_count(repo, cmd)      # the author's search, run again on the base
                if not isinstance(found, int) or str(found) != count:
                    bad.append(f"PLAN-COMPLETENESS: `{cmd}` counts {count} in the callers file, but "
                               + (f"{found} on the base {repo.sha[:12]}" if isinstance(found, int) else found))
        else:
            out["caller_search"] = "own"
            if not SEARCH_WORDS.search(evidence) or not re.search(r"\d", evidence):
                bad.append("PLAN-COMPLETENESS: a pass must cite the caller search it ran and the number of callers")
    spec_item = seen.get("PLAN-SPEC") or {}
    out["plan_spec"] = {"pass": spec_item.get("pass"), "evidence": str(spec_item.get("evidence", ""))}
    # issues
    issues = ans.get("issues", [])
    if not isinstance(issues, list):
        bad.append("`issues` must be a list")
        issues = []
    prev_open = {i["id"]: i for i in as_list((previous or {}).get("open_issues")) if isinstance(i, dict)}
    ids = set()
    for issue in issues:
        if not isinstance(issue, dict):
            bad.append("an issue is not an object")
            continue
        iid, sev, cat, loc = issue.get("id"), issue.get("severity"), issue.get("category"), issue.get("location")
        problems = []
        if not nonempty(iid) or iid in ids or iid in prev_open:
            problems.append(f"id {iid!r} is empty, repeated or an earlier issue's id")
        if sev not in ORDER:
            problems.append(f"severity {sev!r}")
        if cat not in required:
            problems.append(f"category {cat!r} is not a checklist ID")
        if not nonempty(loc):
            problems.append("no location")
        if not nonempty(issue.get("description")):
            problems.append("no description")
        if sev in ("P0", "P1") and not nonempty(issue.get("proposed_fix")):
            problems.append("a P0/P1 issue needs a proposed_fix")
        if problems:
            bad.append(f"issue {iid!r}: " + "; ".join(problems))
            continue
        ids.add(iid)
        kept = {k: issue.get(k) for k in ("id", "severity", "category", "location", "description", "proposed_fix")}
        kept["agent"] = agent
        reason = None if issue.get("missing") is True else location_kind(loc.strip(), plan, spec, repo, files)
        if reason:
            kept["dropped"] = reason
            out["dropped"].append(kept)
        else:
            out["issues"].append(kept)
    # earlier issues
    resolved = ans.get("resolved_from_previous", [])
    if not isinstance(resolved, list):
        bad.append("`resolved_from_previous` must be a list")
        resolved = []
    for r in resolved:
        rid = r.get("issue_id") if isinstance(r, dict) else None
        if rid not in prev_open:
            out["notes"].append(f"resolved_from_previous names {rid!r}, which is not an open earlier issue: ignored")
            continue
        if rid in out["resolved"]:
            bad.append(f"resolved_from_previous answers {rid} twice")
            continue
        if r.get("status") not in ("VERIFIED_FIXED", "WITHDRAWN", "UPHELD") or not nonempty(r.get("evidence")):
            bad.append(f"resolved_from_previous {rid}: status must be VERIFIED_FIXED, WITHDRAWN or UPHELD, with evidence")
            continue
        out["resolved"][rid] = r["status"]
    for rid in prev_open:
        out["resolved"].setdefault(rid, "LEFT_OUT")
    # votes
    questions, _ = parse_questions(plan)
    decisions = ans.get("decisions", [])
    if not isinstance(decisions, list):
        bad.append("`decisions` must be a list")
        decisions = []
    voted = set()
    for d in decisions:
        if not isinstance(d, dict):
            bad.append("a decisions entry is not an object")
            continue
        q = d.get("question")
        raised = QUESTION.match(q) if isinstance(q, str) else None
        if q in questions:
            qid, options = q, questions[q]
        elif raised and raised.group(1) not in questions:
            qid = raised.group(1)
            options = [int(n) for n in re.findall(r"\|\s*\((\d+)\)", raised.group(3))]
            out["raised_questions"].append(q)
        else:
            bad.append(f"decisions: question {str(q)[:60]!r} is neither an open question of the plan nor a new one "
                       "in the form `Q<n>: … | (1) … | (2) …`")
            continue
        vote, conservative = d.get("vote"), d.get("most_conservative")
        ok = isinstance(vote, int) and not isinstance(vote, bool) and (vote in options or (vote == 0 and nonempty(
            d.get("proposed"))))
        ok = ok and isinstance(conservative, int) and conservative in options
        ok = ok and nonempty(d.get("reason")) and nonempty(d.get("evidence")) and qid not in voted
        if not ok:
            bad.append(f"decisions {qid}: needs one vote among {options} (or 0 with `proposed`), most_conservative, "
                       "reason and evidence, once")
            continue
        voted.add(qid)
        out["votes"].append({"question": qid, "vote": vote, "most_conservative": conservative,
                             "proposed": d.get("proposed"), "counts": not args.stand_in})
    for q in questions:
        if q not in voted:
            bad.append(f"decisions: no vote on the plan's open question {q}")
    if declared == "NEEDS_DECISION" and not out["raised_questions"] and not questions:
        bad.append("NEEDS_DECISION with no question: raise it in `decisions` in the form of plan.md section 2")
    # effective verdict
    blocking_new = [i for i in out["issues"] if i["severity"] in ("P0", "P1")]
    upheld_blocking = [rid for rid, st in out["resolved"].items()
                       if st in ("UPHELD", "LEFT_OUT") and prev_open[rid].get("severity") in ("P0", "P1")]
    out["upheld_blocking"] = upheld_blocking
    if bad:
        out["verdict"] = "MALFORMED"
    elif declared == "NEEDS_DECISION" or out["raised_questions"]:
        out["verdict"] = "NEEDS_DECISION"
    elif declared == "CONVERGED" and (out["checklist_failed"] or blocking_new or upheld_blocking):
        out["verdict"] = "REVISE"
        out["notes"].append("declared CONVERGED with a failed item or a P0/P1 issue open: counts as REVISE")
    else:
        out["verdict"] = declared
    out["declared_verdict"] = declared
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 1 if out["verdict"] == "MALFORMED" else 0


# ---------------------------------------------------------------- merge (one round)

def loc_key(issue):
    loc = re.sub(r"\s+", "", str(issue.get("location", ""))).lstrip("./")
    loc = re.sub(r":(\d+)-\d+$", r":\1", loc)
    return issue.get("category"), loc


def task_journal(sc, flag):
    """The task journal beside the plan file the selfcheck read (`<slug>.plan[.draft].md` → `<slug>.md`)."""
    plan_file = str(sc.get("plan_file", ""))
    slug = re.sub(r"\.plan(?:\.draft)?\.md$", "", os.path.basename(plan_file))
    journal = os.path.join(os.path.dirname(plan_file), slug + ".md")
    if slug == os.path.basename(plan_file) or not os.path.isfile(journal):
        raise BadInput(f"{flag}: no task journal {journal} beside the plan file the selfcheck read")
    return journal


def seat_provider(seat):
    """The provider of the CLI the seat's recorded run called after `preflight.py wrap … --`, or None."""
    cmd = seat.get("run_cmdline")
    if not isinstance(cmd, list) or "--" not in cmd:
        return None
    cli = cmd[cmd.index("--") + 1:]
    return next((prov for c, prov in AGENT_CLI.values() if cli and os.path.basename(str(cli[0])) == c), None)


def author_providers(journal):
    """(providers of every author of the task: the spec line's `author=`, each `session: start <agent>` line and
    preflight.json's `author`; why they cannot be told, or None), as done_check.py authors() reads them."""
    entries = load_journal(journal)
    spec = newest(entries, "spec")
    found = re.search(r"\bauthor=([\w.-]+)", spec[2]) if spec else None
    words = [found.group(1)] if found else []
    words += [e[2].split()[1] for e in entries
              if e[1] == "session" and len(e[2].split()) > 1 and e[2].split()[0] == "start"]
    _, ev = paths_from_journal(journal)
    try:
        recorded = json.loads(read_text(os.path.join(ev, "preflight.json"), "preflight.json")).get("author")
        if recorded:
            words.append(str(recorded))
    except (BadInput, ValueError, AttributeError):
        pass
    if not words:
        return set(), "the author is not recorded (`author=` on the spec: line, or `session: start <agent>`)"
    provs = {next((p for a, (_, p) in AGENT_CLI.items() if w.lower() == a or w.lower().startswith(a + "-")), None)
             for w in words}
    if None in provs:
        return set(), f"the author's provider cannot be told from {', '.join(words)}"
    return provs, None


def excluded_by_config(journal):
    """{provider: why} for each agent `.aas/config` takes out (SKILL.md, config; reviewers.md, "Who may be called"):
    not in `providers` when that key is set, and antigravity without `web_search_ok: antigravity` (its web search
    cannot be turned off). No file: the defaults, so antigravity is out."""
    root, _ = paths_from_journal(journal)
    keys = {}
    try:
        text = read_text(os.path.join(root or "", ".aas", "config"), "the config")
    except BadInput:
        text = ""
    for line in text.splitlines():
        found = re.match(r"\s*([a-z_]+)\s*:\s*(.*?)\s*$", line)
        if found and not line.lstrip().startswith("#"):
            if found.group(1) in keys and found.group(1) in ("providers", "web_search_ok"):
                raise BadInput(f".aas/config sets {found.group(1)} twice")
            keys.setdefault(found.group(1), found.group(2))
    names = lambda v: {AGENT_CLI.get(a.strip().lower(), (None, a.strip().lower()))[1]  # noqa: E731
                       for a in v.split(",") if a.strip()}
    listed = names(keys["providers"]) if "providers" in keys else None
    search_ok = names(keys.get("web_search_ok", ""))
    why = {}
    for prov in ("claude", "grok", "antigravity"):
        if listed is not None and prov not in listed:
            why[prov] = "not in providers (.aas/config)"
        elif prov == "antigravity" and prov not in search_ok:
            why[prov] = "web search not accepted (.aas/config has no `web_search_ok: antigravity`)"
    return why


def standin_forbidden(sc, journal):
    """Why a stand-in seat may not sit in this round (tier L, P0, `standin: deny`), or None (reviewers.md)."""
    entries = load_journal(journal)
    spec = parse_spec(newest(entries, "spec")[2]) if newest(entries, "spec") else {}
    if "L" in (predicted_tier(sc), sc.get("declared_tier")):
        return "tier L"
    if "P0" in (sc.get("priority"), spec.get("priority")):
        return "priority P0"
    raw = (newest(entries, "spec") or (0, "", ""))[2]
    if re.search(r"\bstandin\s*=\s*deny\b", raw):
        return "standin=deny on the spec: line"
    root, _ = paths_from_journal(journal)
    try:
        config = read_text(os.path.join(root or "", ".aas", "config"), "the config")
    except BadInput:
        config = ""
    if re.search(r"(?m)^\s*standin\s*:\s*deny\b", config):
        return "standin: deny in .aas/config"
    return None


def empty_seat(sc, reason, sitting):
    """plan.md section 5: one challenger only for a seat left empty by policy; the reason is that of a
    `reviewer_down:` line of the task journal (beside the plan file the selfcheck read) that no `reviewer_up:`
    followed."""
    journal = task_journal(sc, "--single")
    down = {}
    for _, prefix, text in load_journal(journal):
        agent = (text.split() or [""])[0].lower()
        if prefix == "reviewer_down":
            down[agent] = norm(re.sub(r"^\S+\s*(?:—|--|-)?\s*", "", text, count=1)).lower()
        elif prefix == "reviewer_up":
            down.pop(agent, None)
    want = norm(reason).lower()
    if not want.startswith(POLICY_DOWN):
        raise BadInput(f"--single {reason!r}: one challenger only for a seat empty by policy ({', '.join(POLICY_DOWN)}); "
                       "an outage is a stand-in or blocked infra (reviewers.md)")
    match = [agent for agent, why in down.items() if want == why]
    if not match:
        raise BadInput(f"--single {reason!r}: no reviewer_down: line in force with that reason (plan.md section 5)")
    if str(sitting).lower() in match:
        raise BadInput(f"--single: the seat that answered ({sitting}) is the one recorded as down")


def predicted_tier(sc):
    return (str(sc.get("tier") or "").split() or [""])[0]


def cmd_merge(args):
    sc = load_json(args.selfcheck, "the selfcheck output")
    if sc.get("tool") != "check_plan.py selfcheck":
        raise BadInput("--selfcheck is not a check_plan.py selfcheck output")
    seats = []
    for flag, path in (("--a", args.a), ("--b", args.b)):
        if not path:
            continue
        seat = load_json(path, f"{flag} check output")
        if seat.get("tool") != "check_plan.py check":
            raise BadInput(f"{flag} is not a check_plan.py check output")
        seat["_file"], seat["_sha256"] = os.path.abspath(path), sha256(read_bytes(path, flag))
        if seat.get("verdict") != "TRANSPORT" and not run_bound(seat):
            raise BadInput(f"{flag}: {seat.get('agent')}'s answer is not bound to its run (check --run-dir and "
                           "--prompt; out.log unchanged, exit 0, its prompt_sha256 recorded by the run)")
        seats.append(seat)
    if args.b and args.single:
        raise BadInput("--single is for a round with one challenger: no --b")
    if not args.b and not nonempty(args.single):
        raise BadInput("one check output needs --single <reason>: the reason of the empty seat's reviewer_down: line")
    wave, rnd = seats[0].get("wave"), seats[0].get("round")
    for s in seats:
        if s.get("verdict") == "TRANSPORT":
            raise BadInput(f"{s.get('agent')}: a transport failure is not a round (plan.md section 7, type 6)")
        if s.get("verdict") == "MALFORMED" and not s.get("final"):
            raise BadInput(f"{s.get('agent')}: MALFORMED — ask once more and check the -retry answer first")
        if (s.get("wave"), s.get("round")) != (wave, rnd):
            raise BadInput("the check outputs are from different rounds")
        if s.get("contract_sha256") != sc.get("contract_sha256"):
            raise BadInput(f"{s.get('agent')}: checked another plan than the selfcheck (contract hash differs)")
    if len(seats) == 2 and seats[0].get("agent") == seats[1].get("agent"):
        raise BadInput("--a and --b are the same agent")
    # reviewers.md, "The stand-in": a seat is a stand-in when its run's provider is an author's, whatever it says
    journal = task_journal(sc, "merge")
    mark = sc.get("spec_mark")   # the round read the spec its selfcheck read; approval() compares it
    authors, why = author_providers(journal)
    if why:
        raise BadInput(f"merge: {why}; a seat cannot be told from a stand-in")
    providers, excluded = [], excluded_by_config(journal)
    for s in seats:
        prov = seat_provider(s)
        if prov is None:
            raise BadInput(f"{s.get('agent')}: the provider of its run cannot be told from run_cmdline (check it "
                           "again with this script)")
        if prov in excluded:
            raise BadInput(f"{s.get('agent')}: {prov} may not be called — {excluded[prov]}; its answer is no seat "
                           "(reviewers.md, \"Who may be called\")")
        if prov in authors and not s.get("stand_in"):
            raise BadInput(f"{s.get('agent')}: its run is {prov}, the author's provider: a stand-in, whatever its "
                           "answer says; check it again with --stand-in")
        s["_stand_in"] = bool(s.get("stand_in")) or prov in authors
        providers.append(prov)
    if len(set(providers)) != len(providers):
        raise BadInput(f"--a and --b ran the same provider ({providers[0]}): two seats need two providers")
    if any(s["_stand_in"] for s in seats):
        forbidden = "one challenger only (no stand-in)" if args.single else standin_forbidden(sc, journal)
        if forbidden:
            raise BadInput(f"a stand-in seat is not allowed here ({forbidden}): reviewers.md, \"The stand-in\"; with "
                           "no other provider the round is `blocked` (infra) or one independent challenger (policy)")
    previous = load_json(args.previous, "the previous round") if args.previous else None
    if rnd > 1 and (previous is None or previous.get("wave") != wave or previous.get("round") != rnd - 1):
        raise BadInput(f"round {rnd} needs --previous: the plan-round JSON of wave {wave} round {rnd - 1}")
    if rnd == 1 and previous is not None:
        raise BadInput("round 1 has no --previous")
    if args.single:
        empty_seat(sc, args.single, seats[0].get("agent"))
    early = sorted({f.get("item") for f in as_list(sc.get("failed_checks")) if isinstance(f, dict)} - {"not-covered"})
    if rnd == 1 and early:
        raise BadInput(f"round 1 went out on a selfcheck that fails {', '.join(early)}: fix the plan, selfcheck "
                       "PASS, then call round 1 again (plan.md section 4)")
    if sc.get("challengers_needed") != 2:
        raise BadInput(f"tier {sc.get('tier')}: no challenge (selfcheck only)")

    # earlier issues; a P2 made P1 (section 6) also closes when a big decision's `decision:` line names its id.
    # only a line whose class field says big, in either form (`class: big`, SKILL.md's, or
    # `class=big`; next_step.py's regex), and the first class field counts; a small one, or one with no class field,
    # never closes it, whatever else it says.
    earlier = [i for i in as_list((previous or {}).get("open_issues")) if isinstance(i, dict)]
    still_open, closed = [], []
    decided = " ".join(e[2] for e in load_journal(journal) if e[1] == "decision" and big_decision(e[2]))
    for issue in earlier:
        if issue.get("promoted_from") == "P2" and re.search(r"(?<![\w-])" + re.escape(str(issue.get("id"))) +
                                                            r"(?![\w-])", decided):
            closed.append({"id": issue["id"], "by": ["decision"]})
            continue
        states = []
        for s in seats:
            st = s.get("resolved", {}).get(issue["id"], "LEFT_OUT")
            states.append("UPHELD" if s.get("verdict") == "MALFORMED" else st)
        if states and all(st in ("VERIFIED_FIXED", "WITHDRAWN") for st in states):
            closed.append({"id": issue["id"], "by": states})
        else:
            still_open.append(dict(issue, status=states))
    # new issues
    planned = sc.get("files_to_change")
    if not isinstance(planned, list):
        raise BadInput("--selfcheck has no files_to_change list: run selfcheck again with this script")
    groups = {}
    for s in seats:
        for issue in s.get("issues", []):
            groups.setdefault(loc_key(issue), []).append(issue)
    new, promoted = [], []
    n = 0
    for key, items in groups.items():
        n += 1
        sev = min((i["severity"] for i in items), key=ORDER.get)
        agents = sorted({i.get("agent") for i in items})
        merged = {"id": f"R{rnd}-{n}", "severity": sev, "category": key[0], "location": items[0]["location"],
                  "description": " / ".join(dict.fromkeys(i["description"] for i in items)),
                  "proposed_fix": " / ".join(dict.fromkeys(i.get("proposed_fix") or "" for i in items if
                                                           i.get("proposed_fix"))),
                  "raised_by": agents, "seat_ids": [i["id"] for i in items]}
        why = next((w for w in (p2_promotes(i["description"], i.get("proposed_fix"), i.get("category"))
                                for i in items) if w), None) if sev == "P2" else None
        if why:
            merged["severity"], merged["promoted_from"], merged["promoted_because"] = "P1", "P2", why
            promoted.append(merged["id"])
        new.append(merged)
    open_issues = still_open + new
    blocking = [i for i in open_issues if i["severity"] in ("P0", "P1")]
    verdicts = {s.get("agent"): s.get("verdict") for s in seats}
    c1 = all(v != "NEEDS_DECISION" for v in verdicts.values())
    c2 = sc.get("result") == "PASS" and not any(s.get("checklist_failed") for s in seats)
    c3 = not blocking
    c4 = all(v == "CONVERGED" or (v == "REVISE" and not s.get("upheld_blocking")
                                  and all(i["severity"] == "P2" for i in s.get("issues", [])))
             for s, v in ((s, s.get("verdict")) for s in seats))
    c5 = all(v != "MALFORMED" for v in verdicts.values())
    conditions = {"no_needs_decision": c1, "no_failed_checks": c2, "no_open_p0_p1": c3,
                  "every_seat_converged_or_p2_only": c4, "no_malformed_seat": c5}
    if not c1:
        result = "NEEDS_DECISION"
    elif all(conditions.values()):
        result = "NEEDS_DECISION" if sc.get("open_questions") else "CONVERGED"
    else:
        result = "NOT_CONVERGED"
    # deadlock (plan.md section 7)
    history = as_list((previous or {}).get("history")) + [{
        "round": rnd, "p0p1": sorted([list(loc_key(i)) for i in blocking]), "count": len(blocking)}]
    deadlock = None
    if result != "CONVERGED":
        counts = [h["count"] for h in history]
        if result == "NEEDS_DECISION":
            deadlock = 1
        elif blocking and len(history) > 1 and counts[-1] >= counts[-2] and any(
                h["p0p1"] == history[-1]["p0p1"] for h in history[:-1]):
            deadlock = 2
        elif len(counts) >= 3 and counts[-1] > 0 and counts[-1] >= counts[-3]:
            deadlock = 3
        elif rnd >= 3 and not open_issues and sc.get("result") != "PASS":
            deadlock = 4
        elif rnd >= 3:
            deadlock = 5
    if result == "CONVERGED":
        nxt = "write plan_approved (plan.md section 8)"
    elif rnd >= 5:
        nxt = "round 5 without convergence: narrow (at least 2 ACs) or blocked (plan.md section 7)"
    elif deadlock:
        nxt = f"break the deadlock, type {deadlock} (plan.md section 7), then round {rnd + 1}"
    else:
        nxt = f"fix the plan for the open issues, then round {rnd + 1}"
    r1 = sc.get("read_budget_round1") or 0
    budget = max(8, math.ceil(r1 / 2))
    if sc.get("declared_tier") == "L" or predicted_tier(sc) == "L":
        cited = {re.sub(r":\d+(?:-\d+)?$", "", i["location"]) for i in open_issues
                 if not str(i["location"]).startswith(("plan:", "spec:"))}
        budget = max(budget, len(cited))
    searches = {s.get("caller_search") for s in seats}
    caller = "own" if "own" in searches else ("author_file_only" if "author_file" in searches else "not_required")
    reopened = any("PLAN-COMPLETENESS" in s.get("checklist_failed", []) for s in seats) or any(
        i["category"] == "PLAN-COMPLETENESS" for i in open_issues)
    labels = ",".join(f"{s.get('agent')}{'(stand-in)' if s['_stand_in'] else ''}:{s.get('verdict')}"
                      for s in seats)
    line = (f"plan_round: wave={wave} round={rnd} open={','.join(i['id'] for i in open_issues) or 'none'} "
            f"verdict={labels} result={result} deadlock={deadlock or 'none'}")
    if caller == "author_file_only":
        line += " callers=author-file"
    if args.single:
        # the round was checked by one challenger, and its line says so in words; the report
        # states it (handover.md). Every later reader keeps finding `challengers=1 — <reason>` at the end.
        line += f" (one challenger) challengers=1 — {args.single.strip()}"
    votes = {}
    for s in seats:
        for v in s.get("votes", []):
            votes.setdefault(v["question"], []).append(dict(v, agent=s.get("agent")))
    out = {
        "tool": "check_plan.py merge", "wave": wave, "round": rnd, "contract_sha256": sc.get("contract_sha256"),
        "selfcheck_sha256": sha256(read_bytes(args.selfcheck, "--selfcheck")),
        "challengers": len(seats), "one_challenger": bool(args.single),
        "seats": [{"agent": s.get("agent"), "verdict": s.get("verdict"), "stand_in": s["_stand_in"], "provider": seat_provider(s),
                   "check_file": s["_file"], "check_sha256": s["_sha256"]} for s in seats],
        "conditions": conditions, "result": result, "deadlock": deadlock, "next": nxt,
        "open_issues": open_issues, "p2_open": [i["id"] for i in open_issues if i["severity"] == "P2"],
        "closed": closed, "promoted_to_p1": promoted,
        "dropped": [d for s in seats for d in s.get("dropped", [])],
        "big_decision_candidates": [i["id"] for i in blocking if str(i["location"]).startswith("spec:")],
        "votes": votes, "raised_questions": [q for s in seats for q in s.get("raised_questions", [])],
        "caller_search": caller, "completeness_reopened": reopened,
        "changed_signatures": sc.get("changed_signatures", []),
        "read_budget_next_round": budget, "history": history, "plan_round_line": line,
        "spec_mark": mark,
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- oracle-spec

def red_log_path(ev, name):
    return os.path.join(ev, "red-" + re.sub(r"[^A-Za-z0-9._-]", "_", name) + ".log")


def amended_signal_problem(entry, new):
    """plan.md section 2: an amended red_signal is held to the plan's red_signal rules (not a generic word or a
    compiler message) and must not be printed by a passing run as well: not a part of the test's own name or
    command, which the runner prints either way."""
    if new.strip().lower().rstrip(":!.") in GENERIC_SIGNALS or compile_signal(plain(new)):
        return f"the new value {new!r} is generic or a compiler message (an import or build failure)"
    if not re.search(r"[^\W_]", plain(new)):
        return f"the new value {new!r} holds no letter or digit"
    if len(new.strip()) < 4:
        return f"the new value {new!r} is shorter than 4 characters"
    if new.strip() in str(entry.get("name") or "") or new.strip() in str(entry.get("cmd") or ""):
        return f"the new value {new!r} is part of the test's name or command, printed on a pass as well"
    return None


def red_log_cmd(ev, name, text):
    """The command that wrote the red log: its `run_logged: cmd=` line (a `run_logged.py run` log), or the cmdline of
    the run directory $EV/red-<test>[-r<k>]/ whose out.log it is byte for byte (`run_logged.py start`); else None."""
    cmds = re.findall(r"^run_logged: cmd=(.*)$", text, re.M)
    if cmds:
        return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), cmds[-1])
    safe = "red-" + re.sub(r"[^A-Za-z0-9._-]", "_", name)
    data = read_bytes(red_log_path(ev, name), "the red log")
    for run in sorted(glob.glob(os.path.join(glob.escape(ev), safe + "*")), reverse=True):
        if not (os.path.isdir(run) and re.fullmatch(re.escape(safe) + r"(?:-r\d+)?", os.path.basename(run))):
            continue
        try:
            if read_bytes(os.path.join(run, "out.log"), "a run's out.log") != data:
                continue
            lines = read_text(os.path.join(run, "cmdline"), "a run's cmdline").splitlines()
        except BadInput:
            continue
        args = [re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), line) for line in lines]
        return " ".join(shlex.quote(a) for a in args)
    return None


def red_log(ev, name, seen, signal, observed, adopted=None, cmd=None, old=None):
    """plan.md section 2: the red test was seen red in this wave, its log shows the red_signal in force,
    and an amendment quotes the failure line of that log exactly: the observed line is a part, case and spacing
    kept (ANSI colour codes left out of both), of one line of the log that is not run_logged.py's own header or exit
    line and not runner boilerplate (RUNNER_BOILERPLATE: the `… ... FAIL` echo line, `Ran N tests in`, a separator,
    `FAILED (failures=1)`, a `FAIL: <test> (` header, pytest's and go's status lines), that line carries an
    assertion or expected/actual marker (FAILURE_MARKER) or a word of the old red_signal, and the new red_signal is a
    part of it. An amended test's log was written by run_logged.py running the entry's own `cmd` (its `run_logged:
    cmd=` line, or the cmdline of the run directory it is the out.log of). An adopted PR's `red_seen: adopted <head
    sha>` stands for the tests with no line of their own: the oracle proves them red on the base (no red log unless
    amended)."""
    if name not in seen and adopted and observed is None:
        return
    if name not in seen and not adopted:
        raise BadInput(f"red->green test {name!r}: no `red_seen: {name} <sha> exit <n>` line since plan_approved:")
    if seen.get(name) == 0:
        raise BadInput(f"red->green test {name!r}: the newest red_seen: line says exit 0, not red")
    path = red_log_path(ev, name)
    try:
        text = read_text(path, "the red log")
    except BadInput:
        raise BadInput(f"red->green test {name!r}: no red log {path}")
    lines = [norm(line) for line in text.splitlines() if line.strip()]
    if not lines:
        raise BadInput(f"red->green test {name!r}: the red log {path} is empty")
    if signal not in text and plain(signal) not in plain(text):
        raise BadInput(f"red->green test {name!r}: the red log {path} does not contain the red_signal {signal!r}")
    if observed is None:
        return
    ran = red_log_cmd(ev, name, text)
    if ran is None:
        raise BadInput(f"red_signal_amended for {name}: {path} was not written by run_logged.py (no `run_logged: cmd=` "
                       f"line, and it is not the out.log of a run directory $EV/red-<test>/): an amendment quotes a "
                       "log of the test's own run")
    if cmd is not None and GR.command_argv(ran) != GR.command_argv(str(cmd)):
        raise BadInput(f"red_signal_amended for {name}: {path} ran `{ran[:120]}`, not the plan's cmd `{str(cmd)[:120]}`")
    quoted = plain(observed).strip()
    holding = [plain(line) for line in text.splitlines()
               if line.strip() and not re.match(r"^\s*run_logged(?:\.py)?:", plain(line)) and quoted
               and quoted in plain(line)]
    if not holding:
        raise BadInput(f"red_signal_amended for {name}: the observed line is not quoted exactly (case and spacing "
                       f"kept) from a failure line of {path} (run_logged.py's own lines do not count)")
    words = {w.lower() for w in re.findall(r"[^\W_]{4,}", plain(old or ""))}
    failure = [line for line in holding if not RUNNER_BOILERPLATE.match(line)
               and (FAILURE_MARKER.search(line) or words & {w.lower() for w in re.findall(r"[^\W_]{4,}", line)})]
    if not failure:
        raise BadInput(f"red_signal_amended for {name}: the observed line is runner boilerplate (a status, summary, "
                       "separator or `FAIL: <test>` header line, printed whatever the failure or on a pass too) or "
                       "carries no assertion, expected/actual marker or word of the old red_signal: quote the line "
                       "that says why the test failed")
    if signal not in observed and plain(signal) not in quoted:
        raise BadInput(f"red_signal_amended for {name}: the new red_signal is not a part of the observed line")


def approval(plan, raw, entries, ev):
    """plan.md section 8: (problem or None, approved entry, the file that converged it). The plan is approved when
    its sha256 is the one on the newest `plan_approved:` line, no later line voided that approval, and a
    plan-round JSON with result CONVERGED holds its contract hash with its plan_round line in the journal before
    the approval (tier XS or S: a PASS selfcheck of this contract)."""
    approved = newest(entries, "plan_approved")
    if not approved:
        return "the journal has no plan_approved: line", None, None
    for e in (e for e in entries if e[0] > approved[0]):
        if e[1] in ("spec", "narrowed"):
            return f"a {e[1]}: line is newer than plan_approved: — the approval is void (plan.md section 7)", approved, None
        if e[1] == "state" and replans(e[2]):
            return (f"`state: {e[2].strip()}` is a re-plan newer than plan_approved: — the approval is void "
                    "(plan.md section 7)"), approved, None
    found = re.search(r"sha256=([0-9a-fA-F]{64})", approved[2])
    if not found:
        return "the plan_approved: line carries no sha256=<hash>", approved, None
    if found.group(1).lower() != sha256(raw):
        return (f"the plan's sha256 {sha256(raw)} is not the approved {found.group(1)}: the plan changed "
                "after approval"), approved, None
    chash = contract_hash(plan)
    mark, stale = spec_mark(entries), []
    journal_rounds = {e[2].strip() for e in entries if e[1] == "plan_round" and e[0] < approved[0]}
    for path in sorted(glob.glob(os.path.join(ev, "plan-round-w*-r*.json"))):
        try:
            rd = load_json(path, "a plan-round file")
        except BadInput:
            continue
        line = str(rd.get("plan_round_line", ""))
        if (rd.get("result") == "CONVERGED" and rd.get("contract_sha256") == chash
                and line.split("plan_round:", 1)[-1].strip() in journal_rounds):
            if rd.get("spec_mark") != mark:
                stale.append(os.path.basename(path))
                continue
            return None, approved, path
    if plan.get("tier") in ("XS", "S"):
        for path in sorted(glob.glob(os.path.join(ev, "plan-selfcheck-w*-r*.json"))):
            try:
                sc = load_json(path, "a selfcheck file")
            except BadInput:
                continue
            if sc.get("result") == "PASS" and sc.get("contract_sha256") == chash and \
                    predicted_tier(sc) in ("XS", "S"):
                if sc.get("spec_mark") != mark:
                    stale.append(os.path.basename(path))
                    continue
                return None, approved, path
    older = (f"; {', '.join(stale)} read an older spec than the newest {mark['prefix'] if mark else 'spec'}: line "
             f"(line {mark['line'] if mark else '?'}) — run it again on this spec") if stale else ""
    return (f"no plan-round-w*-r*.json in {ev} with result CONVERGED for this contract and its plan_round "
            "line in the journal before plan_approved: (tier XS or S: no PASS selfcheck of this contract)"
            + older), approved, None


def cmd_verify_approved(args):
    """Exit 0 when the plan is the approved one (plan.md section 8), else 1; one JSON object either way."""
    out = {"tool": "check_plan.py verify-approved", "plan_file": os.path.abspath(args.plan),
           "journal": os.path.abspath(args.journal), "result": "NOT_APPROVED", "reasons": []}
    try:
        plan, raw = load_plan(args.plan)
        entries = load_journal(args.journal)
        _, ev = paths_from_journal(args.journal, None, args.ev)
        out.update({"plan_sha256": sha256(raw), "contract_sha256": contract_hash(plan), "kind": plan.get("kind"),
                    "tier": plan.get("tier"), "ev": os.path.abspath(ev)})
        problem, approved, by = approval(plan, raw, entries, ev)
        out["plan_approved"] = approved[2].strip() if approved else None
        if problem:
            out["reasons"].append(problem)
        else:
            out.update({"result": "APPROVED", "approved_by": os.path.abspath(by)})
    except BadInput as err:
        out["reasons"].append(str(err))
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0 if out["result"] == "APPROVED" else 1


def cmd_oracle_spec(args):
    plan, raw = load_plan(args.plan)
    entries = load_journal(args.journal)
    _, ev = paths_from_journal(args.journal, None, args.ev)
    problem, approved, _ = approval(plan, raw, entries, ev)
    if problem:
        raise BadInput(problem)
    after = [e for e in entries if e[0] > approved[0]]
    first_gate = next((e[0] for e in after if e[1] == "gate"), None)
    amended = {}
    for index, _, text in (e for e in after if e[1] == "red_signal_amended"):
        parts = text.split(" | ")
        if len(parts) < 3 or " → " not in " | ".join(parts[1:-1]):
            raise BadInput(f"red_signal_amended: line not in the form `<test> | <old> → <new> | <observed line>`: "
                           f"{text[:80]!r}")
        test, observed = parts[0].strip(), parts[-1]
        old, new = " | ".join(parts[1:-1]).split(" → ", 1)
        if test in amended:
            raise BadInput(f"a second red_signal_amended for {test}: back to the plan for a new wave (plan.md section 2)")
        if first_gate is not None and index > first_gate:
            raise BadInput(f"red_signal_amended for {test} is written after this wave's first gate: line (plan.md "
                           "section 2)")
        amended[test] = (old.strip(), new.strip(), observed)
    seen, adopted = {}, None
    for _, _, text in (e for e in after if e[1] == "red_seen"):
        found = ADOPTED.match(text.strip())
        if found:
            slug = os.path.basename(os.path.abspath(args.journal))[:-3]
            if not re.fullmatch(r"pr-\d+", slug):
                raise BadInput(f"`red_seen: adopted <sha>` is only for an adopted PR's task pr-<n>, not {slug!r} "
                               "(plan.md section 2)")
            adopted = found.group(1)
            continue
        found = RED_SEEN.match(text.strip())
        if not found:
            raise BadInput(f"red_seen: line not in the form `<test> <sha> exit <n>`: {text[:80]!r}")
        seen[found.group(1).strip()] = int(found.group(3))
    pins = {}
    for _, _, text in (e for e in entries if e[1] == "guard_pinned"):
        found = re.match(r"^(\S+)\s+([0-9a-fA-F]{7,64})\s*$", text.strip())
        if not found:
            raise BadInput(f"guard_pinned: line not in the form `<path> <commit>`: {text[:80]!r}")
        pins[found.group(1)] = found.group(2)
    tests = []
    names = set()
    for t in obj_list(plan.get("red_green_tests")):
        if not is_red_green(t):
            continue
        entry = {k: t.get(k) for k in ("name", "ac_ref", "test_path", "cmd", "red_signal")}
        if not all(nonempty(v) for v in entry.values()):
            raise BadInput(f"red->green test {t.get('name')!r} lacks name, ac_ref, test_path, cmd or red_signal")
        names.add(entry["name"])
        if entry["name"] in amended:
            old, new, observed = amended[entry["name"]]
            if old != entry["red_signal"]:
                raise BadInput(f"red_signal_amended for {entry['name']}: old value {old!r} is not the plan's "
                               f"{entry['red_signal']!r}")
            if not new or (new not in observed and plain(new) not in plain(observed)):
                raise BadInput(f"red_signal_amended for {entry['name']}: the new value is not in the observed line")
            problem = amended_signal_problem(entry, new)
            if problem:
                raise BadInput(f"red_signal_amended for {entry['name']}: {problem}: back to the plan for a new wave "
                               "(plan.md section 2)")
            entry["red_signal"] = new
        red_log(ev, entry["name"], seen, entry["red_signal"], amended.get(entry["name"], (0, 0, None))[2], adopted,
                cmd=entry["cmd"], old=amended.get(entry["name"], (None,))[0])
        tests.append(entry)
    for test in amended:
        if test not in names:
            raise BadInput(f"red_signal_amended names {test!r}, which is not a red->green test of the plan")
    guard_tests = {t.get("test_path") for t in obj_list(plan.get("red_green_tests")) if is_guard(t)}
    guards = []
    for g in obj_list(plan.get("unchanged_guards")):
        entry = {"path": g.get("path"), "reason": g.get("reason")}
        if entry["path"] in pins:
            entry["pinned_at"] = pins[entry["path"]]
        elif entry["path"] in guard_tests:
            raise BadInput(f"guard test {entry['path']} has no guard_pinned: line (gate.md step 8)")
        guards.append(entry)
    spec = {}
    if args.timeout is not None:
        if args.timeout <= 0:
            raise BadInput("--timeout must be a positive number of seconds")
        spec["timeout"] = args.timeout
    if args.setup is not None:
        if not args.setup.strip():
            raise BadInput("--setup must be a command")
        spec["setup"] = args.setup
    spec.update({"tests": tests, "unchanged_guards": guards,
                 "production_paths": [p for p in as_list(plan.get("production_paths")) if isinstance(p, str)]})
    print(json.dumps(spec, indent=1, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- main

def main(argv):
    parser = argparse.ArgumentParser(prog="check_plan.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("selfcheck")
    p.add_argument("plan")
    p.add_argument("--journal", required=True)
    p.add_argument("--repo")
    p.add_argument("--base")
    p.add_argument("--head")
    p = sub.add_parser("check")
    p.add_argument("plan")
    p.add_argument("--answer", required=True)
    p.add_argument("--run-dir", required=True)
    p.add_argument("--prompt", required=True)
    p.add_argument("--journal", required=True)
    p.add_argument("--previous")
    p.add_argument("--repo")
    p.add_argument("--base")
    p.add_argument("--no-search-tool", action="store_true")
    p.add_argument("--callers")
    p.add_argument("--stand-in", action="store_true")
    p = sub.add_parser("merge")
    p.add_argument("--selfcheck", required=True)
    p.add_argument("--a", required=True)
    p.add_argument("--b")
    p.add_argument("--single")
    p.add_argument("--previous")
    p = sub.add_parser("oracle-spec")
    p.add_argument("plan")
    p.add_argument("--journal", required=True)
    p.add_argument("--ev")
    p.add_argument("--timeout", type=int)
    p.add_argument("--setup")
    p = sub.add_parser("verify-approved")
    p.add_argument("--journal", required=True)
    p.add_argument("--plan", required=True)
    p.add_argument("--ev")
    try:
        args = parser.parse_args(argv)
    except SystemExit as err:
        return 0 if err.code == 0 else 2
    try:
        return {"selfcheck": cmd_selfcheck, "check": cmd_check, "merge": cmd_merge, "oracle-spec": cmd_oracle_spec,
                "verify-approved": cmd_verify_approved}[args.command](args)
    except BadInput as err:
        sys.stderr.write(f"check_plan.py {args.command}: {err}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
