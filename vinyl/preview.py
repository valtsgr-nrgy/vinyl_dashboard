"""Contact sheet for judging covers before buying panels.

Each row: original cover | simulated LED strip (bare and diffused) | palette swatches.

    python -m vinyl.preview covers/ --out sheet.png
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import cover, frame, palette

S = 8                 # screen pixels per LED in the simulation
BG = (22, 22, 24)
EXTS = {".jpg", ".jpeg", ".png", ".webp", ".avif"}


def _led_mask(scale: int) -> np.ndarray:
    """Circular LED footprint inside one scale x scale cell, values 0..1."""
    yy, xx = np.mgrid[0:scale, 0:scale] + 0.5
    r = np.hypot(xx - scale / 2, yy - scale / 2)
    return np.clip((scale * 0.40 - r) * 1.5, 0, 1)


def simulate(fr: Image.Image, diffused: bool, scale: int = S) -> Image.Image:
    """Upscale a 128x32 frame to look like a lit HUB75 panel."""
    S = scale  # noqa: N806 (shadow the module default)
    a = np.asarray(fr, dtype=np.uint8)
    big = a.repeat(S, 0).repeat(S, 1).astype(np.float32)
    mask = np.tile(_led_mask(S), (fr.height, fr.width))[..., None]
    off = np.array([34, 34, 36], np.float32)  # unlit LEDs are faintly visible
    out = big * mask + off * mask * (big.sum(-1, keepdims=True) == 0) + np.array(BG) * (1 - mask)
    img = Image.fromarray(out.clip(0, 255).astype(np.uint8))
    if diffused:
        img = img.filter(ImageFilter.GaussianBlur(S * 0.55))
        img = Image.fromarray(np.clip(np.asarray(img, np.float32) * 1.35, 0, 255).astype(np.uint8))
    return img


def _font(size: int):
    for name in ("DejaVuSans.ttf", "Arial.ttf", "Helvetica.ttc"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def row(path: Path, seed: int) -> Image.Image:
    src = cover.load(path)
    pal = palette.build(src)
    thumb = cover.thumbnail(src)
    fr = frame.compose(thumb, frame.demo_levels(seed), pal.bar_a, pal.bar_b)

    strip_w, strip_h = 128 * S, 32 * S
    orig = src.resize((strip_h, strip_h), Image.Resampling.LANCZOS)
    sw_w = 300
    pad = 16
    W = pad + strip_h + pad + strip_w + pad + sw_w + pad
    H = pad + 22 + strip_h + 8 + strip_h + pad
    canvas = Image.new("RGB", (W, H), (245, 244, 240))
    d = ImageDraw.Draw(canvas)
    f, fs = _font(16), _font(13)

    d.text((pad, pad - 2), path.stem[:60], fill=(30, 30, 30), font=f)
    y0 = pad + 22
    canvas.paste(orig, (pad, y0))
    x1 = pad + strip_h + pad
    canvas.paste(simulate(fr, diffused=False), (x1, y0))
    canvas.paste(simulate(fr, diffused=True), (x1, y0 + strip_h + 8))
    d.text((x1 + 6, y0 + 4), "bare LEDs", fill=(200, 200, 200), font=fs)
    d.text((x1 + 6, y0 + strip_h + 12), "with diffuser", fill=(200, 200, 200), font=fs)

    # Swatches: extracted (with share) then chosen roles.
    x2 = x1 + strip_w + pad
    d.text((x2, y0), "extracted (share)", fill=(60, 60, 60), font=fs)
    for i, (rgb, share) in enumerate(pal.swatches[:8]):
        cx, cy = x2 + (i % 4) * 72, y0 + 20 + (i // 4) * 58
        d.rectangle((cx, cy, cx + 60, cy + 34), fill=rgb, outline=(180, 180, 180))
        d.text((cx, cy + 37), f"{share:.0%}", fill=(80, 80, 80), font=fs)
    ry = y0 + 150
    d.text((x2, ry), "LED roles", fill=(60, 60, 60), font=fs)
    for i, (name, rgb) in enumerate((("bar_a", pal.bar_a), ("bar_b", pal.bar_b), ("accent", pal.accent))):
        cx = x2 + i * 96
        d.rectangle((cx, ry + 20, cx + 80, ry + 60), fill=rgb, outline=(180, 180, 180))
        d.text((cx, ry + 64), name, fill=(80, 80, 80), font=fs)
    note = pal.fallback or "; ".join(pal.notes)
    if note:
        d.text((x2, ry + 92), ("FALLBACK: " if pal.fallback else "") + note[:70],
               fill=(170, 60, 30), font=fs)
    return canvas


def sheet(paths: list[Path], out: Path) -> None:
    rows = [row(p, i) for i, p in enumerate(paths)]
    W = max(r.width for r in rows)
    H = sum(r.height for r in rows)
    sheet_img = Image.new("RGB", (W, H), (245, 244, 240))
    y = 0
    for r in rows:
        sheet_img.paste(r, (0, y))
        y += r.height
    sheet_img.save(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", type=Path, help="image files or folders")
    ap.add_argument("--out", type=Path, default=Path("preview.png"))
    a = ap.parse_args()
    paths: list[Path] = []
    for p in a.inputs:
        paths += sorted(q for q in p.iterdir() if q.suffix.lower() in EXTS) if p.is_dir() else [p]
    if not paths:
        raise SystemExit("no images found")
    sheet(paths, a.out)
    print(f"wrote {a.out} ({len(paths)} covers)")


if __name__ == "__main__":
    main()
