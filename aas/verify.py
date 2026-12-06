"""Unified external CLI verifier ('Independent Court') for AAS."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Sequence

from . import __version__
from .blind_review import CallProviderFn, ReviewResult, run_blind_review
from .config import RepoConfig, _main_repo_name, load_config, load_spec, resolve_repo_config, verify_spec_hash
from .evidence import validate_visual_evidence
from .guard import GitRunner, run_guard
from .mobile_guard import run_mobile_guard
from .oracle import RunCmdFn, run_warm_oracle
from .receipt import DEFAULT_HMAC_KEY_PATH, ensure_hmac_key, sign_receipt, write_receipt
from .sandbox import selftest_author_sandbox, selftest_reviewer_sandbox

__all__ = ["build_retry_feedback", "compact_oracle_stage", "main", "resolve_default_base_ref", "run_selftest", "verify_task"]


def resolve_default_base_ref(repo: str | Path) -> str:
    """Resolve a sensible diff base ref when --base is omitted (avoids empty HEAD..HEAD diffs)."""
    repo_path = Path(repo).expanduser().resolve()

    def _git_out(*args: str) -> str:
        res = subprocess.run(
            ["git", "-C", str(repo_path), *args],
            capture_output=True, text=True, errors="replace", timeout=15, check=False,
        )
        return res.stdout.strip() if res.returncode == 0 else ""

    head_sha = _git_out("rev-parse", "HEAD")
    for ref in ("main", "master", "origin/main", "origin/master"):
        mb = _git_out("merge-base", "HEAD", ref)
        if mb and mb != head_sha:
            return mb
    parent = _git_out("rev-parse", "HEAD~1")
    return parent or "HEAD"


def compact_oracle_stage(oracle_stage: dict[str, Any], *, max_files: int = 20) -> dict[str, Any]:
    """Keep exact JUnit counts and file_count while capping serialized XML path list to avoid 300KB+ receipts."""
    out = dict(oracle_stage)
    for key in ("head_junit", "red_junit"):
        junit = out.get(key)
        if isinstance(junit, dict):
            files = junit.get("files")
            if isinstance(files, list):
                compacted = dict(junit)
                compacted["file_count"] = int(junit.get("file_count") or len(files))
                compacted["files"] = files[:max_files]
                out[key] = compacted
    return out


def run_selftest(core_dir: str | Path | None = None) -> tuple[bool, dict[str, Any]]:
    """Run live macOS Seatbelt + Proxy 443 self-tests for Author and Reviewer sandboxes."""
    core_path = Path(core_dir).expanduser() if core_dir else None
    author_ok, author_details = selftest_author_sandbox(core_dir=core_path)
    reviewer_ok, reviewer_details = selftest_reviewer_sandbox()
    ok = bool(author_ok and reviewer_ok)
    report: dict[str, Any] = {
        "ok": ok,
        "author": {"ok": author_ok, "details": author_details},
        "reviewer": {"ok": reviewer_ok, "details": reviewer_details},
    }
    return ok, report


def _review_to_stage(res: ReviewResult) -> dict[str, Any]:
    data = asdict(res)
    flat_findings: list[dict[str, Any]] = []
    holdout_tests: list[str] = []
    for seat in res.seats:
        if seat.holdout_test:
            holdout_tests.append(seat.holdout_test)
        for finding in seat.findings:
            entry = asdict(finding)
            entry["provider"] = seat.provider
            flat_findings.append(entry)
    data["findings"] = flat_findings
    if holdout_tests:
        data["holdout_tests"] = holdout_tests
    return data


def build_retry_feedback(stages: dict[str, Any]) -> str:
    """Build concise, actionable retry feedback for the Author Agent's next round."""
    lines: list[str] = []
    spec = stages.get("spec") or {}
    if not spec.get("ok", True):
        lines.append(f"[SPEC] {spec.get('error') or 'SPEC.md hash mismatch — revert any edits to SPEC.md'}")

    for label in ("guard", "mobile_guard"):
        stage = stages.get(label) or {}
        for f in stage.get("findings") or []:
            if isinstance(f, dict) and f.get("severity") in ("P0", "P1"):
                loc = f"{f.get('path', '')}:{f.get('line', 0)}" if f.get("path") else ""
                lines.append(f"[{f.get('severity')}:{f.get('code')}] {loc} {f.get('message', '')}".strip())

    oracle = stages.get("oracle") or {}
    if not oracle.get("ok", True):
        errs = oracle.get("errors") or [f"oracle failed (red_proof={oracle.get('red_proof')})"]
        for err in errs:
            lines.append(f"[ORACLE] {err}")
        tail = str(oracle.get("stdout_tail") or "").strip()
        if tail:
            lines.append(f"[ORACLE_TAIL]\n{tail[-1200:]}")

    review = stages.get("blind_review") or {}
    if not review.get("ok", True):
        for err in review.get("errors") or []:
            lines.append(f"[REVIEW] {err}")
        if review.get("missing_acs"):
            lines.append("[REVIEW:MISSING_ACS] " + ", ".join(str(a) for a in review["missing_acs"]))
        if review.get("unchecked_files"):
            lines.append("[REVIEW:UNCHECKED_FILES] " + ", ".join(str(p) for p in review["unchecked_files"]))
        for f in review.get("findings") or []:
            if isinstance(f, dict) and f.get("severity") in ("P0", "P1"):
                fid = f.get("id", "F")
                loc = f.get("location") or f"{f.get('path', '')}:{f.get('line', 0)}"
                desc = f.get("description") or f.get("message") or ""
                fix = f" Fix: {f['fix']}" if f.get("fix") else ""
                lines.append(f"[REVIEW:{f.get('severity')}:{fid}] {loc} {desc}{fix}".strip())
        for ht in review.get("holdout_tests") or []:
            lines.append(f"[REVIEW:HOLDOUT_TEST] {ht}")

    visual = stages.get("visual_evidence") or {}
    if not visual.get("ok", True):
        for err in visual.get("errors") or []:
            lines.append(f"[VISUAL] {err}")

    return "\n".join(lines)


def verify_task(
    repo: str | Path,
    base_ref: str,
    spec_path: str | Path,
    *,
    config: RepoConfig | None = None,
    config_path: str | Path | None = None,
    expected_spec_sha: str | None = None,
    head_ref: str = "HEAD",
    skip_review: bool = False,
    prior_findings: Sequence[dict[str, Any]] | None = None,
    base_test_count: int | None = None,
    anti_flake: bool = True,
    evidence_paths: Sequence[str | Path] | None = None,
    require_visual_evidence: bool | None = None,
    allowed_protected: Sequence[str] | None = None,
    always_review: bool = False,
    core_dir: str | Path | None = None,
    hmac_key: bytes | None = None,
    hmac_key_path: str | Path = DEFAULT_HMAC_KEY_PATH,
    receipt_out: str | Path | None = None,
    git_runner: GitRunner | None = None,
    run_cmd_fn: RunCmdFn | None = None,
    call_provider_fn: CallProviderFn | None = None,
) -> dict[str, Any]:
    """Run all fail-closed verification stages and return an HMAC-SHA256 signed receipt."""
    repo_path, spec_file = Path(repo), Path(spec_path)
    cfg = config or resolve_repo_config(repo_path, config_path=config_path, core_dir=core_dir, base_ref=base_ref)
    prior = list(prior_findings or [])
    key = hmac_key if hmac_key is not None else ensure_hmac_key(Path(hmac_key_path))

    # Step 0: Immutable SPEC.md integrity check
    try:
        spec = load_spec(spec_file)
        spec_ok = True if not expected_spec_sha else verify_spec_hash(spec_file, expected_spec_sha)
        spec_stage: dict[str, Any] = {
            "ok": spec_ok, "sha256": spec.sha256,
            "expected_sha256": expected_spec_sha.strip().lower() if expected_spec_sha else None,
            "title": spec.title, "high_risk": spec.high_risk, "acs": [ac[0] for ac in spec.acs],
            "error": "" if spec_ok else "SPEC.md SHA-256 mismatch (tampered specification)",
        }
    except OSError as exc:
        spec = None
        spec_ok = False
        spec_stage = {"ok": False, "sha256": "", "expected_sha256": expected_spec_sha, "error": f"failed to read spec: {exc}"}

    # Step 1: Deterministic Diff Guard
    protected = [*cfg.protected_paths, *cfg.extra_protected_paths]
    allowed_prot = list(dict.fromkeys([*cfg.allowed_protected, *(allowed_protected or ())]))
    guard_res = run_guard(
        repo_path, base_ref, protected_paths=protected, prod_roots=cfg.prod_roots,
        test_roots=cfg.test_roots, allowed_protected=allowed_prot, head_ref=head_ref, git_runner=git_runner,
    )
    guard_stage = guard_res.to_dict()

    # Step 2: Mobile Policy Guard (auto-enabled for Android/iOS)
    mobile_res = run_mobile_guard(
        repo_path, base_ref, target_sdk_floor=cfg.android_target_sdk_floor,
        head_ref=head_ref, git_runner=git_runner,
    )
    mobile_stage = mobile_res.to_dict()

    # Step 3: Warm In-Place Red->Green Oracle (never execute untrusted tests when tree/path security guards failed)
    _ORACLE_BLOCKING_CODES = {"DIRTY-TREE", "SYMLINK-NEW", "LOCKED-PATH", "SENSITIVE-FILE"}
    blocked_guard_codes = sorted({f.code for f in guard_res.findings if f.code in _ORACLE_BLOCKING_CODES})
    if not spec_ok or blocked_guard_codes:
        reason = ", ".join(blocked_guard_codes) if blocked_guard_codes else "spec hash mismatch"
        oracle_stage: dict[str, Any] = {
            "ok": False, "red_proof": "skipped", "errors": [f"Skipped oracle: {reason}"],
            "stdout_tail": "", "head_junit": None, "red_junit": None, "base_test_count": base_test_count, "sabotage_applied": None,
        }
    elif not cfg.test_cmd and not cfg.build_cmd:
        oracle_stage = {
            "ok": False, "red_proof": "error", "errors": ["No test_cmd or build_cmd configured"],
            "stdout_tail": "", "head_junit": None, "red_junit": None, "base_test_count": base_test_count, "sabotage_applied": None,
        }
    else:
        oracle_res = run_warm_oracle(
            repo_path, base_ref, build_cmd=cfg.build_cmd, test_cmd=cfg.test_cmd,
            prod_files=guard_res.prod_files, test_files=guard_res.test_files,
            junit_globs=cfg.junit_xml_globs, targeted_test_cmd=cfg.targeted_test_cmd,
            base_test_count=base_test_count, max_skipped=cfg.max_skipped_tests,
            timeout_sec=cfg.round_timeout_sec,
            anti_flake=anti_flake,
            core_dir=Path(core_dir) if core_dir is not None else None,
            offline=cfg.oracle_offline,
            run_cmd_fn=run_cmd_fn,
        )
        oracle_stage = compact_oracle_stage(asdict(oracle_res))

    # Step 4: Blind Cross-Provider Review (short-circuit when deterministic gates already failed)
    upstream_ok = bool(spec_ok and guard_res.ok and mobile_res.ok and oracle_stage.get("ok"))
    if skip_review:
        review_stage: dict[str, Any] = {"ok": True, "skipped": True, "verdict": "SKIPPED", "findings": [], "errors": []}
    elif spec is None:
        review_stage = {"ok": False, "skipped": True, "verdict": "ERROR", "findings": [], "errors": ["Spec unreadable"]}
    elif not upstream_ok and not always_review:
        review_stage = {
            "ok": False, "skipped": True, "verdict": "SKIPPED_UPSTREAM_FAIL",
            "findings": [], "errors": ["Skipped blind review because spec/guard/mobile_guard/oracle failed"],
        }
    else:
        verify_summary = {
            "guard_ok": guard_res.ok,
            "mobile_ok": mobile_res.ok,
            "oracle_ok": bool(oracle_stage.get("ok")),
            "red_proof": oracle_stage.get("red_proof", "unknown"),
            "sabotage_applied": oracle_stage.get("sabotage_applied"),
            "changed_count": len(guard_res.changed_files),
            "prod_count": len(guard_res.prod_files),
            "test_count": len(guard_res.test_files),
        }
        try:
            review_res = run_blind_review(
                repo_path, base_ref, spec, guard_res.prod_files, verify_summary, cfg,
                head_ref=head_ref, prior_findings=prior or None, call_provider_fn=call_provider_fn,
            )
            review_stage = _review_to_stage(review_res)
        except Exception as exc:
            review_stage = {"ok": False, "verdict": "ERROR", "findings": [], "errors": [f"blind_review failed: {exc}"]}

    # Step 4.5: Gate D — Visual Acceptance Evidence (fail-closed on UI diffs)
    req_visual = cfg.require_visual_evidence if require_visual_evidence is None else bool(require_visual_evidence)
    if req_visual:
        visual_res = validate_visual_evidence(
            list(evidence_paths or ()),
            changed_files=guard_res.changed_files,
        )
        visual_stage = asdict(visual_res)
    else:
        visual_stage = {
            "ok": True, "skipped": bool(require_visual_evidence is False),
            "required": False, "status": "skipped" if require_visual_evidence is False else "not_required",
            "ui_files": [], "artifacts": [], "errors": [],
        }

    # Step 5: Fail-closed aggregate verdict, feedback, and HMAC-SHA256 receipt
    stages = {
        "spec": spec_stage, "guard": guard_stage, "mobile_guard": mobile_stage,
        "oracle": oracle_stage, "blind_review": review_stage, "visual_evidence": visual_stage,
    }
    overall_ok = all(bool(stages[k].get("ok")) for k in ("spec", "guard", "mobile_guard", "oracle", "blind_review", "visual_evidence"))
    all_findings = [*guard_stage.get("findings", []), *mobile_stage.get("findings", []), *review_stage.get("findings", [])]
    payload: dict[str, Any] = {
        "version": __version__,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "ok": overall_ok,
        "repo": str(repo_path),
        "base_ref": base_ref,
        "head_ref": head_ref,
        "diff_fingerprint": guard_res.diff_fingerprint,
        "spec_sha256": spec.sha256 if spec else "",
        "stages": stages,
        "findings": all_findings,
        "retry_feedback": "" if overall_ok else build_retry_feedback(stages),
    }
    return write_receipt(Path(receipt_out), payload, key) if receipt_out is not None else sign_receipt(payload, key)


def _load_prior_findings(raw: str | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    candidate = Path(raw)
    text = candidate.read_text(encoding="utf-8") if candidate.is_file() else raw
    parsed = json.loads(text)
    if not isinstance(parsed, list):
        raise ValueError("--prior-findings must decode to a JSON list")
    return [item for item in parsed if isinstance(item, dict)]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m aas.verify", description="AAS external verifier")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    st = sub.add_parser("selftest", help="Run live macOS Seatbelt + Proxy 443 sandbox self-tests")
    st.add_argument("--core-dir", default=None, help="Path to ~/.aas core directory")
    st.add_argument("--json", dest="as_json", action="store_true", help="Output JSON report")

    run = sub.add_parser("run", help="Run full verification pipeline and emit HMAC-signed receipt")
    run.add_argument("--repo", default=".", help="Target git worktree path (default: .)")
    run.add_argument("--base", default=None, help="Base commit SHA or ref (default: auto merge-base with main/master or HEAD~1)")
    run.add_argument("--head", default="HEAD", help="Head ref (default: HEAD)")
    run.add_argument("--spec", default="SPEC.md", help="Path to immutable SPEC.md (default: SPEC.md)")
    run.add_argument("--expected-spec-sha", default=None, help="Expected SHA-256 hex digest of SPEC.md")
    run.add_argument("--config", default=None, help="Path to verify.toml (default: auto-resolve / auto-detect)")
    run.add_argument("--receipt-out", default=None, help="Write HMAC-SHA256 signed receipt to path")
    run.add_argument("--hmac-key", default=str(DEFAULT_HMAC_KEY_PATH), help="Path to 32-byte HMAC key")
    run.add_argument("--skip-review", action="store_true", help="Skip blind cross-provider review stage")
    run.add_argument("--prior-findings", default=None, help="Prior findings JSON file path or JSON array string")
    run.add_argument("--base-test-count", type=int, default=None, help="Minimum expected JUnit test count")
    run.add_argument("--no-anti-flake", action="store_true", help="Disable second oracle anti-flake rerun")
    run.add_argument("--evidence", action="append", default=[], help="Acceptance screenshot file or directory (required on UI diffs; repeatable)")
    run.add_argument("--no-visual-check", action="store_true", help="Disable Gate D visual acceptance screenshot requirement")
    run.add_argument("--allow-protected", action="append", default=[], help="Explicitly allow edits to a protected path pattern (repeatable)")
    run.add_argument("--always-review", action="store_true", help="Run blind review even if deterministic gates failed")
    run.add_argument("--core-dir", default=None, help="Core dir for metrics.jsonl (default: $AAS_HOME or ~/.aas)")
    run.add_argument("--no-metrics", action="store_true", help="Skip appending verify summary to metrics.jsonl")
    run.add_argument("--json", dest="as_json", action="store_true", help="Print full signed receipt as JSON")
    return parser


def _append_verify_metric(core_dir: Path, signed: dict[str, Any], spec: str, elapsed_s: float) -> None:
    stages = signed.get("stages") or {}
    fail_stage = ""
    if not signed.get("ok"):
        for name in ("spec", "guard", "mobile_guard", "oracle", "blind_review", "visual_evidence"):
            if not (stages.get(name) or {}).get("ok", True):
                fail_stage = name
                break
    repo_raw = Path(str(signed.get("repo") or ".")).expanduser()
    try:
        repo_resolved = repo_raw.resolve()
    except OSError:
        repo_resolved = repo_raw
    repo_label = _main_repo_name(repo_resolved) or repo_resolved.name or "unknown"
    row = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": "verify",
        "repo": repo_label,
        "spec": str(spec),
        "ok": bool(signed.get("ok")),
        "status": "pass" if signed.get("ok") else "fail",
        "fail_stage": fail_stage,
        "findings_count": len(signed.get("findings") or []),
        "rounds": 1,
        "spent_usd": 0.0,
        "elapsed_s": round(elapsed_s, 2),
    }
    try:
        core_dir.mkdir(parents=True, exist_ok=True)
        with open(core_dir / "metrics.jsonl", "a", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                fh.flush()
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    if args.subcommand == "selftest":
        ok, report = run_selftest(core_dir=args.core_dir)
        if args.as_json:
            print(json.dumps(report, indent=2, sort_keys=True))
        else:
            for label in ("author", "reviewer"):
                print(f"[{label.upper()}] {'PASS' if report[label]['ok'] else 'FAIL'}")
                for line in report[label]["details"]:
                    print(f"  {line}")
        return 0 if ok else 1

    try:
        prior = _load_prior_findings(args.prior_findings)
    except (OSError, ValueError) as exc:
        print(f"error: invalid --prior-findings: {exc}", file=sys.stderr)
        return 2

    t0 = time.monotonic()
    eff_base = args.base if args.base else resolve_default_base_ref(args.repo)
    signed = verify_task(
        args.repo, eff_base, args.spec,
        config_path=args.config, expected_spec_sha=args.expected_spec_sha, head_ref=args.head,
        skip_review=args.skip_review, prior_findings=prior, base_test_count=args.base_test_count,
        anti_flake=not args.no_anti_flake,
        evidence_paths=args.evidence,
        require_visual_evidence=False if args.no_visual_check else None,
        allowed_protected=args.allow_protected,
        always_review=args.always_review,
        hmac_key_path=args.hmac_key, receipt_out=args.receipt_out,
    )
    if not args.no_metrics:
        core_root = Path(args.core_dir).expanduser() if args.core_dir else Path(os.environ.get("AAS_HOME") or (Path.home() / ".aas"))
        _append_verify_metric(core_root, signed, args.spec, time.monotonic() - t0)
    if args.as_json:
        print(json.dumps(signed, indent=2, sort_keys=True))
    else:
        skipped_notes = []
        if args.skip_review:
            skipped_notes.append("review skipped")
        if args.no_visual_check:
            skipped_notes.append("visual check disabled")
        partial = f" (PARTIAL: {', '.join(skipped_notes)})" if (signed["ok"] and skipped_notes) else ""
        status = f"PASS{partial}" if signed["ok"] else "FAIL"
        print(f"AAS Verify: {status} (fp={signed['diff_fingerprint'][:12] or 'none'})")
        if signed["retry_feedback"]:
            print(signed["retry_feedback"])
    return 0 if signed["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
