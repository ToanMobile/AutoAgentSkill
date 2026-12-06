from __future__ import annotations

import argparse, shutil, struct, subprocess, tempfile
from pathlib import Path
from typing import Any
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_STEP_DOWN = ((1568, 80), (1280, 65), (960, 50), (720, 40))


def _adb_online_serials() -> list[str]:
    if not shutil.which("adb"):
        return []
    res = subprocess.run(["adb", "devices"], capture_output=True, text=True, timeout=15)
    return [ln.split()[0] for ln in res.stdout.splitlines()[1:] if len(ln.split()) >= 2 and ln.split()[1] == "device"]


def snap_cli(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="aas snap")
    ap.add_argument("out", help="Output PNG path")
    ap.add_argument("--serial", default="")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    online = _adb_online_serials()
    serial = args.serial or (online[0] if len(online) == 1 else "")
    if not serial and len(online) > 1:
        print(f"Multiple adb devices online ({', '.join(online)}); pass --serial")
        return 2
    if serial:
        cmd = ["adb", "-s", serial, "exec-out", "screencap", "-p"]
        res = subprocess.run(cmd, capture_output=True, timeout=30) if shutil.which("adb") else None
        if not res or res.returncode != 0 or not res.stdout.startswith(b"\x89PNG"):
            print(f"adb screencap failed on {serial}")
            return 1
        out.write_bytes(res.stdout)
        return 0
    if shutil.which("xcrun"):
        res = subprocess.run(["xcrun", "simctl", "io", "booted", "screenshot", str(out)], capture_output=True, timeout=30)
        if res.returncode == 0 and out.is_file():
            return 0
    print("No online adb device or booted iOS simulator found")
    return 1


def _sips_dims(path: Path) -> tuple[int, int]:
    res = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(path)], capture_output=True, text=True, timeout=15)
    vals = {
        k.strip(): int(v.strip())
        for ln in (res.stdout.splitlines() if res.returncode == 0 else []) if ":" in ln
        for k, v in [ln.split(":", 1)] if v.strip().isdigit()
    }
    return vals.get("pixelWidth", 0), vals.get("pixelHeight", 0)


def check_image(path: Path) -> tuple[bool, str]:
    if not shutil.which("sips"):
        return False, "sips binary missing (fail-closed)"
    if not path.is_file() or path.stat().st_size < 1024:
        return False, f"missing or tiny image: {path.name}"
    w, h = _sips_dims(path)
    if w < 200 or h < 200:
        return False, f"image too small ({w}x{h} < 200x200): {path.name}"
    with tempfile.TemporaryDirectory(prefix="aas-bmp-") as tmp:
        bmp_path = Path(tmp) / "thumb.bmp"
        cmd = ["sips", "-z", "64", "64", "-s", "format", "bmp", str(path), "--out", str(bmp_path)]
        res = subprocess.run(cmd, capture_output=True, timeout=20)
        if res.returncode != 0 or not bmp_path.is_file():
            return False, f"sips bmp conversion failed: {path.name}"
        bmp = bmp_path.read_bytes()
    if len(bmp) < 54 or bmp[:2] != b"BM":
        return False, f"invalid BMP header: {path.name}"
    off, bpp = struct.unpack("<I", bmp[10:14])[0], struct.unpack("<H", bmp[28:30])[0] // 8
    if bpp not in (3, 4) or off >= len(bmp):
        return False, f"unsupported BMP bpp={bpp}: {path.name}"
    pix = bmp[off:]
    spread = max((max(pix[c::bpp]) - min(pix[c::bpp]) for c in range(3) if pix[c::bpp]), default=0)
    distinct = max((len(set(pix[c::bpp])) for c in range(3) if pix[c::bpp]), default=0)
    if spread < 12 and distinct < 8:
        return False, f"blank/solid screen (spread={spread}, distinct={distinct}): {path.name}"
    return True, f"ok ({w}x{h}, spread={spread})"


def normalize_for_vision(images: list[Path], out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jpegs: list[Path] = []
    for idx, src in enumerate(images[:4]):
        dst = out_dir / f"evidence_{idx}.jpg"
        dst.unlink(missing_ok=True)
        for max_dim, qual in _STEP_DOWN:
            cmd = ["sips", "-Z", str(max_dim), "-s", "format", "jpeg", "-s", "formatOptions", str(qual), str(src), "--out", str(dst)]
            res = subprocess.run(cmd, capture_output=True, timeout=20)
            if res.returncode == 0 and dst.is_file() and dst.stat().st_size <= 400_000:
                jpegs.append(dst)
                break
            dst.unlink(missing_ok=True)
    return jpegs


def verify_evidence(evidence_dir: Path | None, ui_files: list[str], vision_dir: Path | None = None) -> dict[str, Any]:
    required = bool(ui_files)
    entries = sorted(evidence_dir.iterdir()) if evidence_dir and evidence_dir.is_dir() else []
    imgs = [p for p in entries if p.is_file() and p.suffix.lower() in _IMAGE_EXTS]
    if not imgs:
        return {"ok": not required, "required": required, "jpegs": [], "errors": ["missing UI evidence"] if required else []}
    checks = [(img, *check_image(img)) for img in imgs]
    valid, errors = [i for i, ok, _ in checks if ok], [m for _, ok, m in checks if not ok]
    jpegs = normalize_for_vision(valid, vision_dir or Path(tempfile.mkdtemp(prefix="aas-v-"))) if valid and shutil.which("sips") else []
    if valid and len(jpegs) < min(len(valid), 4):
        errors.append("failed to normalize all screenshots <=400KB")
    return {"ok": not errors and (not required or bool(jpegs)), "required": required, "jpegs": [str(p) for p in jpegs], "errors": errors}
