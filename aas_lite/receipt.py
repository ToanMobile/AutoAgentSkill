"""HMAC-SHA256 signed verification receipts for AAS-Lite Hardened."""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import secrets
import tempfile
from pathlib import Path
from typing import Any

DEFAULT_HMAC_KEY_PATH = Path.home() / ".aas-lite" / ".hmac_key"
HMAC_FIELD = "hmac_sha256"
KEY_BYTES = 32


def ensure_hmac_key(key_path: Path = DEFAULT_HMAC_KEY_PATH) -> bytes:
    """Load or atomically create a 32-byte HMAC secret with 0o600 permissions."""
    path = Path(key_path)
    if path.exists():
        data = path.read_bytes()
        if not data:
            raise ValueError(f"HMAC key file is empty: {path}")
        return data

    path.parent.mkdir(parents=True, exist_ok=True)
    secret = secrets.token_bytes(KEY_BYTES)
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        data = path.read_bytes()
        if not data:
            raise ValueError(f"HMAC key file is empty: {path}")
        return data

    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(secret)
    except BaseException:
        try:
            path.unlink()
        except OSError:
            pass
        raise
    return secret


def _canonical_bytes(payload: dict[str, Any]) -> bytes:
    """Serialize payload (excluding signature field) to canonical UTF-8 JSON bytes."""
    body = {k: v for k, v in payload.items() if k != HMAC_FIELD}
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _compute_hmac(payload: dict[str, Any], key: bytes) -> str:
    if not isinstance(key, (bytes, bytearray)) or len(key) == 0:
        raise ValueError("HMAC key must be non-empty bytes")
    return hmac.new(bytes(key), _canonical_bytes(payload), hashlib.sha256).hexdigest()


def sign_receipt(payload: dict[str, Any], key: bytes) -> dict[str, Any]:
    """Return a new dict containing payload plus an HMAC-SHA256 signature."""
    if not isinstance(payload, dict):
        raise TypeError("Receipt payload must be a dict")
    signed = copy.deepcopy(payload)
    signed.pop(HMAC_FIELD, None)
    signed[HMAC_FIELD] = _compute_hmac(signed, key)
    return signed


def verify_receipt(receipt: dict[str, Any], key: bytes) -> tuple[bool, str]:
    """Verify a receipt's HMAC-SHA256 signature in constant time."""
    if not isinstance(receipt, dict):
        return False, "receipt must be a JSON object"
    if not isinstance(key, (bytes, bytearray)) or len(key) == 0:
        return False, "invalid HMAC key"
    sig = receipt.get(HMAC_FIELD)
    if not isinstance(sig, str) or not sig:
        return False, f"missing {HMAC_FIELD} signature"
    try:
        expected = _compute_hmac(receipt, bytes(key))
    except (TypeError, ValueError) as exc:
        return False, f"corrupt receipt payload: {exc}"
    if not hmac.compare_digest(expected, sig):
        return False, "HMAC signature mismatch (tampered or wrong key)"
    return True, "ok"


def write_receipt(path: Path, payload: dict[str, Any], key: bytes) -> dict[str, Any]:
    """Sign payload and write the receipt atomically as formatted JSON."""
    target = Path(path)
    signed = sign_receipt(payload, key)
    encoded = json.dumps(signed, indent=2, sort_keys=True) + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".receipt-", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(encoded)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return signed


def load_and_verify(path: Path, key: bytes) -> tuple[bool, dict[str, Any] | None, str]:
    """Load a receipt JSON file from disk and verify its HMAC-SHA256 signature."""
    target = Path(path)
    if not target.exists():
        return False, None, f"receipt not found: {target}"
    try:
        raw = target.read_text(encoding="utf-8")
    except OSError as exc:
        return False, None, f"failed to read receipt: {exc}"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return False, None, f"corrupt receipt JSON: {exc}"
    if not isinstance(data, dict):
        return False, None, "corrupt receipt: root JSON value must be an object"
    ok, reason = verify_receipt(data, key)
    if not ok:
        return False, None, reason
    return True, data, "ok"
