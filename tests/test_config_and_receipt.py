"""Unit tests for aas_lite.config and aas_lite.receipt."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from aas_lite.config import (
    RepoConfig,
    SpecDoc,
    load_config,
    load_spec,
    parse_toml,
    verify_spec_hash,
)
from aas_lite.receipt import (
    HMAC_FIELD,
    KEY_BYTES,
    ensure_hmac_key,
    load_and_verify,
    sign_receipt,
    verify_receipt,
    write_receipt,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_TOML = REPO_ROOT / "verify.toml.example"


class TestConfig(unittest.TestCase):
    def test_parse_toml_and_load_config_on_example(self) -> None:
        self.assertTrue(EXAMPLE_TOML.exists(), f"Missing {EXAMPLE_TOML}")
        raw = parse_toml(EXAMPLE_TOML.read_text(encoding="utf-8"))
        self.assertEqual(raw["stack"], "auto")
        self.assertEqual(
            raw["test_cmd"],
            ["python3", "-m", "unittest", "discover", "-s", "tests"],
        )
        self.assertEqual(
            raw["protected_paths"],
            [
                ".github/",
                "verify.toml",
                "keystore.properties",
                "local.properties",
                "google-services.json",
            ],
        )
        self.assertEqual(raw["max_budget_usd"], 4.0)
        self.assertIs(raw["finos_mode"], False)

        cfg = load_config(EXAMPLE_TOML)
        self.assertIsInstance(cfg, RepoConfig)
        self.assertEqual(cfg.stack, "auto")
        self.assertEqual(cfg.build_cmd, [])
        self.assertEqual(
            cfg.test_cmd,
            ["python3", "-m", "unittest", "discover", "-s", "tests"],
        )
        self.assertEqual(cfg.targeted_test_cmd, "python3 -m unittest {test}")
        self.assertEqual(cfg.junit_xml_globs, ["**/TEST-*.xml", "**/junit*.xml"])
        self.assertEqual(cfg.prod_roots, ["src/", "app/src/main/", "Assets/"])
        self.assertEqual(
            cfg.test_roots,
            ["tests/", "test/", "app/src/test/", "Assets/Tests/"],
        )
        self.assertEqual(cfg.cow_dirs, ["Library", ".gradle", "node_modules", "Pods"])
        self.assertEqual(cfg.land_mode, "pr")
        self.assertFalse(cfg.finos_mode)
        self.assertFalse(cfg.no_auto_merge)
        self.assertFalse(cfg.web_search_ok)
        self.assertEqual(cfg.providers, ["claude", "grok"])
        self.assertEqual(cfg.author_provider, "claude")
        self.assertEqual(cfg.max_rounds, 3)
        self.assertEqual(cfg.max_turns_per_round, 40)
        self.assertEqual(cfg.max_budget_usd, 4.0)
        self.assertEqual(cfg.round_timeout_sec, 720)
        self.assertEqual(cfg.reviewer_timeout_sec, 360)
        self.assertFalse(cfg.heavy_build)
        self.assertEqual(cfg.android_target_sdk_floor, 35)
        self.assertEqual(cfg.cooldown_sec, 0)

    def test_parse_toml_features_and_errors(self) -> None:
        text = """
        # leading comment
        [section]
        str_double = "hello\\nworld # not a comment"  # inline comment
        str_single = 'literal\\nstring'
        flag_true = true
        flag_false = false
        count = 1_000
        ratio = 2.5
        items = [
            "a",
            "b,c",
        ]
        """
        parsed = parse_toml(text)
        self.assertEqual(parsed["str_double"], "hello\nworld # not a comment")
        self.assertEqual(parsed["str_single"], r"literal\nstring")
        self.assertIs(parsed["flag_true"], True)
        self.assertIs(parsed["flag_false"], False)
        self.assertEqual(parsed["count"], 1000)
        self.assertAlmostEqual(parsed["ratio"], 2.5)
        self.assertEqual(parsed["items"], ["a", "b,c"])

        with self.assertRaises(ValueError):
            parse_toml("not_a_valid_line")
        with self.assertRaises(ValueError):
            parse_toml('arr = ["unclosed"')
        with self.assertRaises(ValueError):
            parse_toml("bad = maybe")

    def test_load_config_defaults_when_none_or_missing(self) -> None:
        default_none = load_config(None)
        self.assertEqual(default_none, RepoConfig())
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does-not-exist.toml"
            self.assertEqual(load_config(missing), RepoConfig())

    def test_finos_mode_and_no_auto_merge_force_pr(self) -> None:
        cfg_direct = RepoConfig(finos_mode=True, land_mode="merge")
        self.assertEqual(cfg_direct.land_mode, "pr")

        cfg_no_merge = RepoConfig(no_auto_merge=True, land_mode="merge")
        self.assertEqual(cfg_no_merge.land_mode, "pr")

        cfg_merge_ok = RepoConfig(finos_mode=False, no_auto_merge=False, land_mode="merge")
        self.assertEqual(cfg_merge_ok.land_mode, "merge")

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "verify.toml"
            p.write_text(
                'stack = "web"\nfinos_mode = true\nland_mode = "merge"\nmax_budget_usd = 5\nunknown_key = "ignored"\n',
                encoding="utf-8",
            )
            loaded = load_config(p)
            self.assertEqual(loaded.stack, "web")
            self.assertTrue(loaded.finos_mode)
            self.assertEqual(loaded.land_mode, "pr")
            self.assertIsInstance(loaded.max_budget_usd, float)
            self.assertEqual(loaded.max_budget_usd, 5.0)

    def test_invalid_stack_and_land_mode_raise(self) -> None:
        with self.assertRaises(ValueError):
            RepoConfig(stack="cobol")
        with self.assertRaises(ValueError):
            RepoConfig(land_mode="rebase")

        with tempfile.TemporaryDirectory() as tmp:
            bad_stack = Path(tmp) / "bad_stack.toml"
            bad_stack.write_text('stack = "unknown_stack"\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(bad_stack)

            bad_land = Path(tmp) / "bad_land.toml"
            bad_land.write_text('land_mode = "direct_push"\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(bad_land)


class TestSpec(unittest.TestCase):
    def test_load_spec_numbered_acs(self) -> None:
        content = (
            "# Feature: Export CSV\n\n"
            "AC-1: Export button downloads valid UTF-8 CSV\n"
            "- [ ] AC-2: Empty table exports header row only\n"
            "- [x] **AC-3**: Filenames include ISO date\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "spec.md"
            p.write_text(content, encoding="utf-8")
            spec = load_spec(p)
            self.assertIsInstance(spec, SpecDoc)
            self.assertEqual(spec.path, p)
            self.assertEqual(spec.title, "Feature: Export CSV")
            self.assertEqual(
                spec.acs,
                [
                    ("AC-1", "Export button downloads valid UTF-8 CSV"),
                    ("AC-2", "Empty table exports header row only"),
                    ("AC-3", "Filenames include ISO date"),
                ],
            )
            self.assertFalse(spec.high_risk)

    def test_load_spec_bulleted_acs_under_heading(self) -> None:
        content = (
            "# Button Polish\n\n"
            "## Summary\n"
            "- Not an AC bullet\n\n"
            "## Acceptance Criteria\n"
            "- Hover state changes border color\n"
            "- [ ] Focus ring meets contrast guidelines\n"
            "1. Keyboard Enter activates the button\n\n"
            "## Out of Scope\n"
            "- Redesigning the navbar\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "spec.md"
            p.write_text(content, encoding="utf-8")
            spec = load_spec(p)
            self.assertEqual(spec.title, "Button Polish")
            self.assertEqual(
                spec.acs,
                [
                    ("AC-1", "Hover state changes border color"),
                    ("AC-2", "Focus ring meets contrast guidelines"),
                    ("AC-3", "Keyboard Enter activates the button"),
                ],
            )
            self.assertFalse(spec.high_risk)

    def test_spec_sha256_stability_and_tamper_detection(self) -> None:
        content = "# Release Notes\n\nAC-1: Display version string\n"
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "spec.md"
            p.write_text(content, encoding="utf-8")
            spec1 = load_spec(p)
            spec2 = load_spec(p)

            expected = hashlib.sha256(content.encode("utf-8")).hexdigest()
            self.assertEqual(spec1.sha256, expected)
            self.assertEqual(spec1.sha256, spec2.sha256)
            self.assertTrue(verify_spec_hash(p, spec1.sha256))
            self.assertTrue(verify_spec_hash(p, spec1.sha256.upper() + " \n"))

            # 1-byte tamper
            raw = bytearray(p.read_bytes())
            raw[-2] = ord("X") if raw[-2] != ord("X") else ord("Y")
            p.write_bytes(bytes(raw))
            self.assertFalse(verify_spec_hash(p, spec1.sha256))

            # Missing file returns False
            p.unlink()
            self.assertFalse(verify_spec_hash(p, spec1.sha256))

    def test_high_risk_detection(self) -> None:
        risky_samples = [
            "Add OAuth authentication flow",
            "Tighten security headers",
            "Process payment webhook",
            "Transfer money between accounts",
            "Add database migration for ledger",
            "Update user schema columns",
            "Enable FinOS audit trail",
            "Switch toggle to LIVE mode",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, text in enumerate(risky_samples):
                p = Path(tmp) / f"risky_{idx}.md"
                p.write_text(f"# Task {idx}\n\nAC-1: {text}\n", encoding="utf-8")
                with self.subTest(sample=text):
                    self.assertTrue(load_spec(p).high_risk)

            benign = Path(tmp) / "benign.md"
            benign.write_text(
                "# Tooltip Fix\n\nAC-1: Adjust padding on help tooltip\n",
                encoding="utf-8",
            )
            self.assertFalse(load_spec(benign).high_risk)


class TestReceipt(unittest.TestCase):
    def test_ensure_hmac_key_perms_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            key_path = Path(tmp) / "nested" / "dir" / ".hmac_key"
            key1 = ensure_hmac_key(key_path)
            self.assertEqual(len(key1), KEY_BYTES)
            self.assertTrue(key_path.exists())
            mode = stat.S_IMODE(key_path.stat().st_mode)
            self.assertEqual(mode, 0o600)

            key2 = ensure_hmac_key(key_path)
            self.assertEqual(key1, key2)

            # Empty existing key file raises ValueError
            empty_key = Path(tmp) / "empty.key"
            empty_key.write_bytes(b"")
            with self.assertRaises(ValueError):
                ensure_hmac_key(empty_key)

    def test_sign_and_verify_receipt(self) -> None:
        key = b"k" * 32
        wrong_key = b"w" * 32
        payload = {
            "ok": True,
            "diff_fingerprint": "a" * 64,
            "spec_sha256": "b" * 64,
            "round": 1,
        }

        signed = sign_receipt(payload, key)
        self.assertNotIn(HMAC_FIELD, payload)  # input not mutated
        self.assertIn(HMAC_FIELD, signed)
        self.assertEqual(len(signed[HMAC_FIELD]), 64)

        ok, reason = verify_receipt(signed, key)
        self.assertTrue(ok, reason)
        self.assertEqual(reason, "ok")

        # Tamper with `ok`
        tampered_ok = dict(signed, ok=False)
        ok_res, reason = verify_receipt(tampered_ok, key)
        self.assertFalse(ok_res)
        self.assertIn("mismatch", reason.lower())

        # Tamper with `diff_fingerprint`
        tampered_fp = dict(signed, diff_fingerprint="c" * 64)
        ok_res, _ = verify_receipt(tampered_fp, key)
        self.assertFalse(ok_res)

        # Missing hmac field
        missing_sig = {k: v for k, v in signed.items() if k != HMAC_FIELD}
        ok_res, reason = verify_receipt(missing_sig, key)
        self.assertFalse(ok_res)
        self.assertIn("missing", reason.lower())

        # Empty hmac field
        empty_sig = dict(signed, **{HMAC_FIELD: ""})
        ok_res, _ = verify_receipt(empty_sig, key)
        self.assertFalse(ok_res)

        # Wrong key
        ok_res, reason = verify_receipt(signed, wrong_key)
        self.assertFalse(ok_res)
        self.assertIn("mismatch", reason.lower())

        # Invalid key / payload types
        self.assertFalse(verify_receipt(signed, b"")[0])
        self.assertFalse(verify_receipt("not-a-dict", key)[0])  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            sign_receipt("not-a-dict", key)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            sign_receipt(payload, b"")

    def test_write_receipt_and_load_and_verify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            key = ensure_hmac_key(Path(tmp) / ".hmac_key")
            receipt_path = Path(tmp) / "out" / "verify_receipt.json"
            payload = {
                "ok": True,
                "diff_fingerprint": "1234abcd" * 8,
                "checks": {"guard": "pass", "tests": "pass"},
            }

            written = write_receipt(receipt_path, payload, key)
            self.assertTrue(receipt_path.exists())

            ok, data, reason = load_and_verify(receipt_path, key)
            self.assertTrue(ok, reason)
            self.assertEqual(data, written)
            self.assertEqual(reason, "ok")

            # Wrong key fails
            ok, data, _ = load_and_verify(receipt_path, b"x" * 32)
            self.assertFalse(ok)
            self.assertIsNone(data)

            # Disk tamper fails
            tampered = json.loads(receipt_path.read_text(encoding="utf-8"))
            tampered["ok"] = False
            receipt_path.write_text(json.dumps(tampered), encoding="utf-8")
            ok, data, _ = load_and_verify(receipt_path, key)
            self.assertFalse(ok)
            self.assertIsNone(data)

            # Corrupt JSON fails
            receipt_path.write_text("{not valid json", encoding="utf-8")
            ok, data, reason = load_and_verify(receipt_path, key)
            self.assertFalse(ok)
            self.assertIsNone(data)
            self.assertIn("corrupt", reason.lower())

            # Non-object JSON fails
            receipt_path.write_text("[1, 2, 3]", encoding="utf-8")
            ok, data, _ = load_and_verify(receipt_path, key)
            self.assertFalse(ok)
            self.assertIsNone(data)

            # Missing file fails
            missing = Path(tmp) / "missing.json"
            ok, data, reason = load_and_verify(missing, key)
            self.assertFalse(ok)
            self.assertIsNone(data)
            self.assertIn("not found", reason.lower())


if __name__ == "__main__":
    unittest.main()
