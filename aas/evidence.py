"""Gate D — Visual Acceptance Evidence validator & Android screenshot helper (`aas snap`)."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import time
from typing import Any, Sequence
import zlib

__all__ = [
    "VisualEvidenceResult",
    "capture_android_screenshot",
    "detect_ui_files",
    "main",
    "parse_image_metadata",
    "validate_visual_evidence",
]

_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|androidTest|testFixtures|spec|fixtures|mocks?)/"
    r"|(?:Test|Tests|Spec)\.[A-Za-z0-9]+$",
    re.IGNORECASE,
)
_UI_EXTS = frozenset({".tsx", ".jsx", ".vue", ".svelte", ".html", ".htm", ".css", ".scss", ".less", ".unity", ".prefab", ".uxml", ".uss"})
_ANDROID_UI_RES_RE = re.compile(r"(?:^|/)res/(?:layout|drawable|menu|navigation|color|anim|animator)[^/]*/.*\.xml$", re.IGNORECASE)
_UI_CLASS_RE = re.compile(
    r"(?:Screen|Dialog|BottomSheet|Sheet|Modal|Popup|Overlay|Activity|Fragment|View|Widget|Card|Banner|Toolbar|TopBar|NavBar|Panel|Hud|HUD|Button|Theme)\.(?:kt|java|swift|cs)$"
)
_UI_DIR_CODE_RE = re.compile(r"(?:^|/)(?:ui|compose|screens?|dialogs?|views?|components?|widgets?|presentation|pages?)/.*\.(?:kt|java|swift|cs)$", re.IGNORECASE)


@dataclass
class VisualEvidenceResult:
    ok: bool
    required: bool
    status: str  # "not_required" | "pass" | "fail"
    ui_files: list[str] = field(default_factory=list)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def detect_ui_files(changed_files: Sequence[str]) -> list[str]:
    """Identify production UI files in a diff (excluding tests and AndroidManifest.xml)."""
    ui: list[str] = []
    for raw in changed_files:
        norm = str(raw).replace("\\", "/").lstrip("./")
        if not norm or _TEST_PATH_RE.search(norm):
            continue
        name = Path(norm).name
        if name.lower() == "androidmanifest.xml":
            continue
        ext = Path(norm).suffix.lower()
        if (
            ext in _UI_EXTS
            or _ANDROID_UI_RES_RE.search(norm)
            or _UI_CLASS_RE.search(name)
            or _UI_DIR_CODE_RE.search(norm)
        ):
            ui.append(norm)
    return ui


_PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def _parse_and_check_png(data: bytes) -> tuple[int, int, bool] | None:
    """Validate PNG IHDR + real IDAT zlib scanlines + blank-image check (pure stdlib).

    Returns ``(width, height, is_blank)`` or ``None`` if forged/corrupted.
    """
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    w, h, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", data[16:29])
    if w <= 0 or h <= 0 or comp != 0 or filt != 0 or color_type not in _PNG_CHANNELS or bit_depth not in (1, 2, 4, 8, 16):
        return None

    # Walk PNG chunks to gather IDAT payload and confirm IEND
    pos = 8
    n = len(data)
    idat_parts: list[bytes] = []
    saw_iend = False
    while pos + 12 <= n:
        clen = struct.unpack(">I", data[pos:pos + 4])[0]
        ctype = data[pos + 4:pos + 8]
        data_end = pos + 8 + clen
        if data_end + 4 > n:
            return None
        if ctype == b"IDAT":
            idat_parts.append(data[pos + 8:data_end])
        elif ctype == b"IEND":
            saw_iend = True
            break
        pos = data_end + 4
    if not saw_iend or not idat_parts:
        return None

    channels = _PNG_CHANNELS[color_type]
    bpp = max(1, (channels * bit_depth + 7) // 8)
    stride = 1 + (w * channels * bit_depth + 7) // 8
    expected = h * stride
    # Guard against decompression bombs (> 128 MB uncompressed)
    if interlace == 0 and expected > 128 * 1024 * 1024:
        return None

    try:
        dec = zlib.decompressobj()
        limit = (expected + 1) if interlace == 0 else (32 * 1024 * 1024)
        raw = dec.decompress(b"".join(idat_parts), limit)
        if not dec.eof:
            return None
    except zlib.error:
        return None

    if interlace == 0 and len(raw) != expected:
        return None

    is_blank = False
    if interlace == 0 and h >= 2 and bit_depth == 8:
        # Reconstruct row 0 (None or Sub filter) to check if row 0 is a single flat color
        f0 = raw[0]
        r0 = bytearray(raw[1:stride])
        if f0 == 1:  # Sub filter
            for i in range(bpp, len(r0)):
                r0[i] = (r0[i] + r0[i - bpp]) & 0xFF
        first_px = bytes(r0[:bpp])
        row0_uniform = all(r0[i:i + bpp] == first_px for i in range(0, len(r0), bpp))
        if row0_uniform:
            # Sample up to 32 rows across the image to see if every sampled row is identical to row 0
            step = max(1, h // 32)
            all_same = True
            for y in range(step, h, step):
                off = y * stride
                fy = raw[off]
                ry = raw[off + 1:off + stride]
                if fy == 2:  # Up filter: all-zero diff means exact copy of previous row
                    if any(ry):
                        all_same = False
                        break
                elif fy == 0:  # None filter
                    if ry != r0:
                        all_same = False
                        break
                else:
                    # Reconstruct Sub/Avg/Paeth or treat as non-uniform unless all zeros
                    if any(ry):
                        all_same = False
                        break
            is_blank = all_same
    return (int(w), int(h), is_blank)


def _parse_png_dims(data: bytes) -> tuple[int, int] | None:
    parsed = _parse_and_check_png(data)
    return (parsed[0], parsed[1]) if parsed is not None else None


def _parse_jpeg_dims(data: bytes) -> tuple[int, int] | None:
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    n = len(data)
    while i + 4 <= n:
        if data[i] != 0xFF:
            return None
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            return None
        marker = data[i]
        i += 1
        if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if i + 2 > n:
            return None
        seg_len = struct.unpack(">H", data[i:i + 2])[0]
        if seg_len < 2 or i + seg_len > n:
            return None
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if seg_len >= 7:
                h, w = struct.unpack(">HH", data[i + 3:i + 7])
                return (int(w), int(h)) if w > 0 and h > 0 else None
            return None
        i += seg_len
    return None


def _parse_webp_dims(data: bytes) -> tuple[int, int] | None:
    if len(data) < 30 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    chunk = data[12:16]
    if chunk == b"VP8X" and len(data) >= 30:
        w = 1 + int.from_bytes(data[24:27], "little")
        h = 1 + int.from_bytes(data[27:30], "little")
        return (w, h)
    if chunk == b"VP8 " and len(data) >= 30 and data[23:26] == b"\x9d\x01\x2a":
        w = struct.unpack("<H", data[26:28])[0] & 0x3FFF
        h = struct.unpack("<H", data[28:30])[0] & 0x3FFF
        return (int(w), int(h)) if w > 0 and h > 0 else None
    if chunk == b"VP8L" and len(data) >= 25 and data[20] == 0x2F:
        bits = struct.unpack("<I", data[21:25])[0]
        w = (bits & 0x3FFF) + 1
        h = ((bits >> 14) & 0x3FFF) + 1
        return (int(w), int(h))
    return None


def parse_image_metadata(path: str | Path) -> dict[str, Any] | None:
    """Validate real image magic bytes & parse width/height/size/SHA-256 (pure stdlib)."""
    p = Path(path)
    try:
        data = p.read_bytes()
        st = p.stat()
    except OSError:
        return None
    ext = p.suffix.lower()
    dims = None
    fmt = ""
    is_blank = False
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        parsed_png = _parse_and_check_png(data)
        if parsed_png is not None:
            dims, fmt, is_blank = (parsed_png[0], parsed_png[1]), "png", parsed_png[2]
    elif data[:2] == b"\xff\xd8":
        dims, fmt = _parse_jpeg_dims(data), "jpeg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        dims, fmt = _parse_webp_dims(data), "webp"
    if dims is None or (ext and ext not in _IMAGE_EXTS):
        return None
    return {
        "path": str(p.resolve()),
        "format": fmt,
        "width": dims[0],
        "height": dims[1],
        "bytes": len(data),
        "mtime": st.st_mtime,
        "sha256": hashlib.sha256(data).hexdigest(),
        "is_blank": is_blank,
    }


def _expand_evidence_paths(paths: Sequence[str | Path]) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for raw in paths:
        if not raw:
            continue
        p = Path(raw).expanduser()
        cands = sorted(f for f in p.rglob("*") if f.is_file() and f.suffix.lower() in _IMAGE_EXTS) if p.is_dir() else [p]
        for c in cands:
            try:
                rp = c.resolve()
            except OSError:
                rp = c
            if rp not in seen:
                seen.add(rp)
                found.append(c)
    return found


def validate_visual_evidence(
    evidence_paths: Sequence[str | Path],
    *,
    changed_files: Sequence[str],
    min_bytes: int = 5120,
    min_dim: int = 200,
    max_age_sec: float = 86400.0,
    required_override: bool | None = None,
    now_ts: float | None = None,
) -> VisualEvidenceResult:
    """Enforce fail-closed acceptance screenshot proof when UI files change."""
    ui_files = detect_ui_files(changed_files)
    required = bool(ui_files) if required_override is None else bool(required_override)
    if not required:
        return VisualEvidenceResult(ok=True, required=False, status="not_required", ui_files=ui_files)

    candidates = _expand_evidence_paths(evidence_paths)
    if not candidates:
        sample = ", ".join(ui_files[:5]) + (" ..." if len(ui_files) > 5 else "")
        return VisualEvidenceResult(
            ok=False, required=True, status="fail", ui_files=ui_files,
            errors=[
                f"Missing acceptance screenshot evidence for {len(ui_files)} UI file(s) ({sample}). "
                "Capture a real success-state screenshot (e.g. `aas snap /tmp/aas-evidence/pass.png`) "
                "and pass `--evidence /tmp/aas-evidence` to `aas verify`."
            ],
        )

    now = time.time() if now_ts is None else now_ts
    valid: list[dict[str, Any]] = []
    rejects: list[str] = []
    for cand in candidates:
        if not cand.is_file():
            rejects.append(f"{cand}: file not found")
            continue
        meta = parse_image_metadata(cand)
        if meta is None:
            rejects.append(f"{cand.name}: invalid or corrupted image header")
            continue
        if meta.get("is_blank"):
            rejects.append(f"{cand.name}: blank/single-color screenshot rejected")
            continue
        if meta["bytes"] < min_bytes:
            rejects.append(f"{cand.name}: too small ({meta['bytes']} bytes < {min_bytes} bytes — likely blank)")
            continue
        if meta["width"] < min_dim or meta["height"] < min_dim:
            rejects.append(f"{cand.name}: resolution {meta['width']}x{meta['height']} below {min_dim}x{min_dim}")
            continue
        if max_age_sec > 0 and (now - meta["mtime"]) > max_age_sec:
            age_h = round((now - meta["mtime"]) / 3600.0, 1)
            rejects.append(f"{cand.name}: stale screenshot ({age_h}h old > {max_age_sec/3600.0:.0f}h)")
            continue
        valid.append({k: meta[k] for k in ("path", "format", "width", "height", "bytes", "sha256")})

    if not valid:
        return VisualEvidenceResult(
            ok=False, required=True, status="fail", ui_files=ui_files,
            errors=[f"No valid acceptance screenshot found: {'; '.join(rejects[:5])}"],
        )
    return VisualEvidenceResult(ok=True, required=True, status="pass", ui_files=ui_files, artifacts=valid)


def capture_android_screenshot(out_path: str | Path, *, serial: str | None = None, timeout_sec: int = 20) -> dict[str, Any]:
    """Capture a live Android device/AVD screenshot via `adb exec-out screencap -p`."""
    adb = shutil.which("adb")
    if not adb:
        raise RuntimeError("adb not found on PATH")
    target = Path(out_path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    cmd = [adb]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(["exec-out", "screencap", "-p"])
    res = subprocess.run(cmd, capture_output=True, timeout=timeout_sec, check=False)
    if res.returncode != 0 or not res.stdout:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"adb screencap failed (exit {res.returncode}): {err or 'no device connected'}")
    # Validate PNG payload before writing to target so errors on stdout never leave a corrupt .png
    parsed = _parse_and_check_png(res.stdout)
    if parsed is None:
        raise RuntimeError(f"Captured output is not a valid PNG ({len(res.stdout)} bytes)")
    tmp_target = target.with_name(f".{target.name}.tmp.{time.time_ns()}")
    try:
        tmp_target.write_bytes(res.stdout)
        tmp_target.replace(target)
    except BaseException:
        tmp_target.unlink(missing_ok=True)
        raise
    meta = parse_image_metadata(target)
    if meta is None:
        target.unlink(missing_ok=True)
        raise RuntimeError(f"Captured output is not a valid PNG ({len(res.stdout)} bytes)")
    return {"ok": True, **{k: meta[k] for k in ("path", "format", "width", "height", "bytes", "sha256")}}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aas snap", description="Capture acceptance screenshot from connected Android device/AVD")
    parser.add_argument("out", nargs="?", default=None, help="Output PNG path (default: /tmp/aas-evidence/snap-<ts>.png)")
    parser.add_argument("--serial", default=None, help="adb device serial (optional)")
    parser.add_argument("--json", dest="as_json", action="store_true", help="Output JSON metadata")
    args = parser.parse_args(list(argv) if argv is not None else None)
    out = Path(args.out) if args.out else Path("/tmp/aas-evidence") / f"snap-{datetime.now().strftime('%Y%m%d-%H%M%S')}.png"
    try:
        info = capture_android_screenshot(out, serial=args.serial)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.as_json:
        print(json.dumps(info, indent=2, ensure_ascii=False))
    else:
        print(f"Saved screenshot: {info['path']} ({info['width']}x{info['height']}, {info['bytes']} bytes, sha256={info['sha256'][:12]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
