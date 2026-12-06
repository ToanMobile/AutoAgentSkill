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
import tempfile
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
_TEST_DIR_RE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|androidTest|testFixtures|spec|fixtures|mocks?)/",
    re.IGNORECASE,
)
_TEST_SUFFIX_RE = re.compile(r"(?:Test|Tests|Spec)\.[A-Za-z0-9]+$")
_UI_EXTS = frozenset({".tsx", ".jsx", ".vue", ".svelte", ".html", ".htm", ".css", ".scss", ".less", ".unity", ".prefab", ".uxml", ".uss"})
_ANDROID_UI_RES_RE = re.compile(
    r"(?:^|/)res/(?:(?:layout|drawable|menu|navigation|color|anim|animator)[^/]*/.*\.xml"
    r"|values[^/]*/.*(?:theme|style|color)[^/]*\.xml)$",
    re.IGNORECASE,
)
_UI_CLASS_RE = re.compile(
    r"(?:Screen|Route|Content|Layout|Container|Dialog|BottomSheet|Sheet|Modal|Popup|Overlay|Activity|Fragment|View|Widget|Card|Banner|Toolbar|TopBar|NavBar|Panel|Hud|HUD|Button|Theme)\.(?:kt|java|swift|cs)$"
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
        if not norm or _TEST_DIR_RE.search(norm) or _TEST_SUFFIX_RE.search(norm):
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


def _parse_and_check_png(data: bytes) -> tuple[int, int, bool, int] | None:
    """Validate PNG IHDR + chunk CRCs + real IDAT zlib scanlines + blank-image check (pure stdlib).

    Returns ``(width, height, is_blank, payload_bytes)`` or ``None`` if forged/corrupted.
    """
    if len(data) < 33 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    w, h, bit_depth, color_type, comp, filt, interlace = struct.unpack(">IIBBBBB", data[16:29])
    if w <= 0 or h <= 0 or comp != 0 or filt != 0 or interlace != 0 or color_type not in _PNG_CHANNELS or bit_depth not in (8, 16):
        return None

    # Walk PNG chunks, verify CRCs on IHDR/IDAT/IEND, and gather IDAT payload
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
        if ctype in (b"IHDR", b"IDAT", b"IEND"):
            expected_crc = struct.unpack(">I", data[data_end:data_end + 4])[0]
            actual_crc = zlib.crc32(data[pos + 4:data_end]) & 0xFFFFFFFF
            if expected_crc != actual_crc:
                return None
        if ctype == b"IDAT":
            idat_parts.append(data[pos + 8:data_end])
        elif ctype == b"IEND":
            saw_iend = True
            break
        pos = data_end + 4
    if not saw_iend or not idat_parts:
        return None

    idat_blob = b"".join(idat_parts)
    channels = _PNG_CHANNELS[color_type]
    bpp = max(1, (channels * bit_depth + 7) // 8)
    stride = 1 + (w * channels * bit_depth + 7) // 8
    expected = h * stride
    if expected > 128 * 1024 * 1024:
        return None

    try:
        dec = zlib.decompressobj()
        raw = dec.decompress(idat_blob, expected + 1)
        if not dec.eof or len(raw) != expected:
            return None
    except zlib.error:
        return None

    def _paeth(a: int, b: int, c: int) -> int:
        p = a + b - c
        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
        if pa <= pb and pa <= pc:
            return a
        return b if pb <= pc else c

    def _unfilter_row(ftype: int, row_bytes: bytes, prev_row: bytearray | None) -> bytearray:
        out = bytearray(row_bytes)
        n_row = len(out)
        if ftype == 0:
            return out
        if ftype == 1:  # Sub
            for i in range(bpp, n_row):
                out[i] = (out[i] + out[i - bpp]) & 0xFF
            return out
        if ftype == 2:  # Up
            if prev_row is not None:
                for i in range(n_row):
                    out[i] = (out[i] + prev_row[i]) & 0xFF
            return out
        if ftype == 3:  # Average
            for i in range(n_row):
                left = out[i - bpp] if i >= bpp else 0
                up = prev_row[i] if prev_row is not None else 0
                out[i] = (out[i] + ((left + up) >> 1)) & 0xFF
            return out
        if ftype == 4:  # Paeth
            for i in range(n_row):
                left = out[i - bpp] if i >= bpp else 0
                up = prev_row[i] if prev_row is not None else 0
                ul = prev_row[i - bpp] if (prev_row is not None and i >= bpp) else 0
                out[i] = (out[i] + _paeth(left, up, ul)) & 0xFF
            return out
        return out

    is_blank = False
    if h >= 2:
        # Decode ALL 5 PNG filter types sequentially (0..4) and verify pixel variance across rows
        # (catches solid-color PNGs even when encoded with filter 3/4 or uncompressed zlib level 0).
        prev: bytearray | None = None
        first_px: bytes | None = None
        all_uniform = True
        max_rows_to_scan = min(h, 256)
        for y in range(max_rows_to_scan):
            off = y * stride
            fy = raw[off]
            if fy > 4:
                return None
            recon = _unfilter_row(fy, raw[off + 1:off + stride], prev)
            if first_px is None:
                first_px = bytes(recon[:bpp])
            # Check pixel uniformity on sampled columns (fast even on 4K images)
            col_step = max(1, (len(recon) // bpp) // 64) * bpp
            for i in range(0, len(recon) - bpp + 1, col_step):
                if recon[i:i + bpp] != first_px:
                    all_uniform = False
                    break
            if not all_uniform:
                break
            prev = recon
        if all_uniform and h > max_rows_to_scan:
            # Continue checking downsampled rows through end of image if first 256 rows were uniform
            for y in range(max_rows_to_scan, h):
                off = y * stride
                fy = raw[off]
                if fy > 4:
                    return None
                recon = _unfilter_row(fy, raw[off + 1:off + stride], prev)
                if y % max(1, h // 32) == 0:
                    col_step = max(1, (len(recon) // bpp) // 64) * bpp
                    for i in range(0, len(recon) - bpp + 1, col_step):
                        if recon[i:i + bpp] != first_px:
                            all_uniform = False
                            break
                    if not all_uniform:
                        break
                prev = recon
        is_blank = all_uniform
    return (int(w), int(h), is_blank, len(idat_blob))


def _parse_png_dims(data: bytes) -> tuple[int, int] | None:
    parsed = _parse_and_check_png(data)
    return (parsed[0], parsed[1]) if parsed is not None else None


def _parse_jpeg_info(data: bytes) -> tuple[int, int, int] | None:
    """Validate JPEG SOF + SOS + EOI and return (width, height, entropy_scan_bytes)."""
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    n = len(data)
    dims: tuple[int, int] | None = None
    while i + 2 <= n:
        if data[i] != 0xFF:
            return None
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            return None
        marker = data[i]
        i += 1
        if marker == 0xD9:  # EOI before SOS -> no image scan data
            return None
        if marker in (0xD8, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if i + 2 > n:
            return None
        seg_len = struct.unpack(">H", data[i:i + 2])[0]
        if seg_len < 2 or i + seg_len > n:
            return None
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if seg_len >= 7:
                h, w = struct.unpack(">HH", data[i + 3:i + 7])
                if w > 0 and h > 0:
                    dims = (int(w), int(h))
        elif marker == 0xDA:  # Start of Scan (SOS)
            if dims is None:
                return None
            scan_start = i + seg_len
            eoi_pos = data.rfind(b"\xff\xd9", scan_start)
            if eoi_pos == -1 or eoi_pos <= scan_start:
                return None
            return (dims[0], dims[1], eoi_pos - scan_start)
        i += seg_len
    return None


def _parse_webp_info(data: bytes) -> tuple[int, int, int] | None:
    """Validate RIFF WebP length and require real VP8/VP8L bitstream chunk -> (width, height, payload_bytes)."""
    if len(data) < 30 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return None
    riff_size = struct.unpack("<I", data[4:8])[0]
    if riff_size + 8 > len(data):
        return None
    pos = 12
    end = riff_size + 8
    dims: tuple[int, int] | None = None
    bitstream_bytes = 0
    while pos + 8 <= end:
        ctype = data[pos:pos + 4]
        clen = struct.unpack("<I", data[pos + 4:pos + 8])[0]
        cend = pos + 8 + clen
        if cend > end:
            return None
        payload = data[pos + 8:cend]
        if ctype == b"VP8X" and len(payload) >= 10:
            w = 1 + int.from_bytes(payload[4:7], "little")
            h = 1 + int.from_bytes(payload[7:10], "little")
            dims = (w, h)
        elif ctype == b"VP8 " and len(payload) >= 10 and payload[3:6] == b"\x9d\x01\x2a":
            w = struct.unpack("<H", payload[6:8])[0] & 0x3FFF
            h = struct.unpack("<H", payload[8:10])[0] & 0x3FFF
            dims = dims or (int(w), int(h))
            bitstream_bytes += len(payload)
        elif ctype == b"VP8L" and len(payload) >= 5 and payload[0] == 0x2F:
            bits = struct.unpack("<I", payload[1:5])[0]
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            dims = dims or (int(w), int(h))
            bitstream_bytes += len(payload)
        pos = cend + (clen & 1)
    if dims is None or dims[0] <= 0 or dims[1] <= 0 or bitstream_bytes <= 0:
        return None
    return (dims[0], dims[1], bitstream_bytes)


def _check_raster_blank_via_sips(path: Path) -> bool | None:
    """On macOS, decode JPEG/WebP to a tiny 32x32 BMP via /usr/bin/sips and check pixel variance."""
    if not Path("/usr/bin/sips").is_file():
        return None
    tmp_bmp = Path(tempfile.mkstemp(prefix="aas-img-", suffix=".bmp")[1])
    try:
        res = subprocess.run(
            ["/usr/bin/sips", "-z", "32", "32", "-s", "format", "bmp", str(path), "--out", str(tmp_bmp)],
            capture_output=True, timeout=10, check=False,
        )
        if res.returncode != 0 or not tmp_bmp.is_file():
            return None
        raw = tmp_bmp.read_bytes()
        if len(raw) < 54 or raw[:2] != b"BM":
            return None
        px_off = struct.unpack("<I", raw[10:14])[0]
        bpp_bits = struct.unpack("<H", raw[28:30])[0]
        bpp = max(1, bpp_bits // 8)
        px = raw[px_off:]
        if len(px) < bpp * 4:
            return None
        samples = [px[i:i + min(3, bpp)] for i in range(0, len(px) - bpp + 1, bpp)]
        distinct = len(set(samples))
        if distinct <= 2:
            return True
        # Check channel range across sampled pixels (reject near-uniform solid fills with JPEG ringing)
        r_vals = [s[0] for s in samples]
        g_vals = [s[1] for s in samples] if len(samples[0]) > 1 else r_vals
        b_vals = [s[2] for s in samples] if len(samples[0]) > 2 else r_vals
        spread = max(max(r_vals) - min(r_vals), max(g_vals) - min(g_vals), max(b_vals) - min(b_vals))
        return spread <= 4
    except (OSError, subprocess.SubprocessError, struct.error):
        return None
    finally:
        tmp_bmp.unlink(missing_ok=True)


def parse_image_metadata(path: str | Path) -> dict[str, Any] | None:
    """Validate real image structure & parse width/height/payload_bytes/SHA-256 (pure stdlib)."""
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
    payload_bytes = 0
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        parsed_png = _parse_and_check_png(data)
        if parsed_png is not None:
            dims, fmt, is_blank, payload_bytes = (parsed_png[0], parsed_png[1]), "png", parsed_png[2], parsed_png[3]
    elif data[:2] == b"\xff\xd8":
        parsed_jpg = _parse_jpeg_info(data)
        if parsed_jpg is not None:
            dims, fmt, payload_bytes = (parsed_jpg[0], parsed_jpg[1]), "jpeg", parsed_jpg[2]
            sips_blank = _check_raster_blank_via_sips(p)
            if sips_blank is not None:
                is_blank = sips_blank
            else:
                # Portable fallback: ultra-low entropy scan (<0.05 bits/pixel on large image) indicates blank fill
                is_blank = (dims[0] * dims[1] >= 250_000) and ((payload_bytes * 8.0) / (dims[0] * dims[1]) < 0.05)
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        parsed_webp = _parse_webp_info(data)
        if parsed_webp is not None:
            dims, fmt, payload_bytes = (parsed_webp[0], parsed_webp[1]), "webp", parsed_webp[2]
            sips_blank = _check_raster_blank_via_sips(p)
            if sips_blank is not None:
                is_blank = sips_blank
    if dims is None or (ext and ext not in _IMAGE_EXTS):
        return None
    return {
        "path": str(p.resolve()),
        "format": fmt,
        "width": dims[0],
        "height": dims[1],
        "bytes": len(data),
        "payload_bytes": payload_bytes,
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
        if meta.get("payload_bytes", meta["bytes"]) < min_bytes:
            rejects.append(f"{cand.name}: image payload too small ({meta.get('payload_bytes', meta['bytes'])} bytes < {min_bytes} bytes — likely blank or padded)")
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
