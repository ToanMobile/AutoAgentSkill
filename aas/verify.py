from __future__ import annotations

import argparse, json, sys
from pathlib import Path
from typing import Any

from . import __version__
from ._util import notify_telegram, resolve_commit, run_git
from .config import init_cli, load_config
from .evidence import snap_cli, verify_evidence
from .guard import run_guard
from .guard_hook import hook_cli
from .review import run_review
from .tests import run_tests
from .worktree import wt_cli


class _JsonParser(argparse.ArgumentParser):
    def __init__(self, as_json: bool, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._as_json = as_json

    def error(self, message: str) -> Any:
        if self._as_json:
            err = {"verdict": "ERROR", "exit_code": 2, "head_sha": "", "evidence_jpegs": [], "summary": message, "gates": {}}
            print(json.dumps(err))
            raise SystemExit(2)
        super().error(message)


def _auto_paths(repo: Path, spec: str, evidence: str) -> tuple[Path | None, Path | None]:
    branch = run_git(repo, ["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
    slug = branch[4:] if branch.startswith("aas/") else ""
    spec_fb = repo / "SPEC.md" if (repo / "SPEC.md").is_file() else (Path(f"/tmp/aas-spec-{slug}.md") if slug else None)
    spec_p = Path(spec) if spec else spec_fb
    ev_cand = Path(f"/tmp/aas-evidence-{slug}") if slug else None
    ev_p = Path(evidence) if evidence else (ev_cand if ev_cand and ev_cand.exists() else None)
    return spec_p, ev_p


def _emit(payload: dict[str, Any], as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload, indent=2))
    elif payload["verdict"] == "PRINT":
        print(payload["gates"]["review"].get("packet", ""))
    else:
        print(f"AAS {payload['verdict']} (exit {payload['exit_code']}): {payload['summary']}")
        if payload["exit_code"] == 3 and payload["evidence_jpegs"]:
            print("Human visual check required:", ", ".join(payload["evidence_jpegs"]))
    return int(payload["exit_code"])


def _err(summary: str, head_sha: str, as_json: bool) -> int:
    return _emit({"verdict": "ERROR", "exit_code": 2, "head_sha": head_sha, "evidence_jpegs": [], "summary": summary, "gates": {}}, as_json)


def _run_verify(argv: list[str]) -> int:
    as_json = "--json" in argv
    ap = _JsonParser(as_json, prog="aas verify")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--base", default="main")
    ap.add_argument("--spec", default="")
    ap.add_argument("--evidence", default="")
    ap.add_argument("--vision-dir", default="")
    ap.add_argument("--red", action="store_true")
    ap.add_argument("--test-args", default="")
    ap.add_argument("--afk", action="store_true")
    ap.add_argument("--notify", action="store_true")
    ap.add_argument("--print", dest="print_only", action="store_true")
    ap.add_argument("--json", dest="as_json", action="store_true")
    grp = ap.add_mutually_exclusive_group()
    grp.add_argument("--panel", action="store_true")
    grp.add_argument("--single", action="store_true")
    args = ap.parse_args(argv)
    as_json = args.as_json
    repo, head_sha = Path(args.repo).resolve(), ""
    try:
        if run_git(repo, ["status", "--porcelain"]).stdout.strip():
            return _err("DIRTY-TREE: commit changes first", head_sha, as_json)
        base_sha = resolve_commit(repo, args.base)
        head_sha = resolve_commit(repo, "HEAD")
        cfg, cfg_src = load_config(repo, base_sha)
        spec_p, ev_p = _auto_paths(repo, args.spec, args.evidence)
    except Exception as exc:
        return _err(str(exc), head_sha, as_json)
    if not spec_p or not spec_p.is_file():
        return _err("Missing --spec file", head_sha, as_json)
    try:
        spec_text = spec_p.read_text(encoding="utf-8")
        guard_res = run_guard(repo, base_sha, head_sha, cfg)
        tests_res = {"ok": True, "tests": 0, "skipped": True} if args.print_only else run_tests(
            repo, base_sha, head_sha, cfg, guard_res, red=args.red, test_args=args.test_args
        )
        vdir = Path(args.vision_dir) if args.vision_dir else None
        ev_res = verify_evidence(ev_p, guard_res["ui_files"], vision_dir=vdir)
        jpegs = [Path(p) for p in ev_res["jpegs"]]
        rev_res = run_review(
            repo, base_sha, head_sha, spec_text, cfg, guard_res, jpegs,
            panel=args.panel, single=args.single, afk=args.afk, print_only=args.print_only,
        )
    except Exception as exc:
        return _err(f"Runtime error: {type(exc).__name__}: {exc}", head_sha, as_json)
    gates = {"config": cfg_src, "guard": guard_res, "tests": tests_res, "evidence": ev_res, "review": rev_res}
    if args.print_only:
        code, verdict = (0, "PRINT") if rev_res["ok"] else (1, "REJECT")
    else:
        hard_ok = guard_res["ok"] and tests_res["ok"] and ev_res["ok"] and rev_res["ok"]
        if not hard_ok:
            code, verdict = 1, "REJECT"
        elif ev_res["required"] and len(jpegs) >= 1 and rev_res.get("vision") == "SKIPPED":
            code, verdict = 3, "NEEDS_HUMAN_VISUAL"
        else:
            code, verdict = 0, "PASS"
    summary = f"guard={guard_res['ok']} tests={tests_res['ok']}({tests_res.get('tests', 0)}) ev={ev_res['ok']} rev={rev_res['verdict']}"
    payload = {
        "verdict": verdict, "exit_code": code, "head_sha": head_sha,
        "evidence_jpegs": ev_res["jpegs"], "summary": summary, "gates": gates,
    }
    if args.notify and not args.print_only:
        notify_telegram(f"AAS {verdict} [{repo.name}@{head_sha[:8]}]: {summary}")
    return _emit(payload, as_json)


def main(argv: list[str] | None = None) -> int:
    av = list(sys.argv[1:] if argv is None else argv)
    if av and av[0] in ("-v", "--version"):
        print(f"aas {__version__}")
        return 0
    if av and av[0] == "init":
        return init_cli(av[1:])
    if av and av[0] == "wt":
        return wt_cli(av[1:])
    if av and av[0] == "snap":
        return snap_cli(av[1:])
    if av and av[0] == "hook":
        return hook_cli(av[1:])
    if av and av[0] == "afk":
        try:
            from . import afk  # type: ignore[attr-defined]
            return int(afk.afk_cli(av[1:]))
        except ImportError:
            print("aas afk is scheduled for v2.1.0")
            return 2
    if av and av[0] == "verify":
        av = av[1:]
    return _run_verify(av)


if __name__ == "__main__":
    raise SystemExit(main())
