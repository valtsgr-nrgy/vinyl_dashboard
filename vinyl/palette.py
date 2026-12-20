"""Extract an LED-friendly palette from album art and assign display roles."""
from __future__ import annotations

import colorsys
from dataclasses import dataclass, field

from PIL import Image

RGB = tuple[int, int, int]

# LED tuning knobs (tune against real covers on real panels).
MIN_SAT = 0.22        # below this a colour reads as grey/white on LEDs
VALUE_FLOOR = 0.60    # dim colours nearly vanish on LEDs; lift them to at least this
SAT_GAIN = 1.25
MIN_HUE_GAP = 0.08    # 0..1 hue wheel; ~29 degrees
NEUTRAL: RGB = (255, 214, 170)  # warm white used when a cover has no usable colour


@dataclass
class Palette:
    swatches: list[tuple[RGB, float]]          # raw extracted colours with pixel share
    bar_a: RGB                                 # bass end of the bar gradient
    bar_b: RGB                                 # treble end
    accent: RGB                                # spare colour (title row, peaks)
    fallback: str = ""                         # why a fallback was used, if any
    notes: list[str] = field(default_factory=list)


def _hsv(c: RGB) -> tuple[float, float, float]:
    return colorsys.rgb_to_hsv(*(v / 255 for v in c))


def _rgb(h: float, s: float, v: float) -> RGB:
    r, g, b = colorsys.hsv_to_rgb(h, s, v)
    return (round(r * 255), round(g * 255), round(b * 255))


def led_boost(c: RGB) -> RGB:
    """Push saturation up and lift the value floor so the colour survives on LEDs."""
    h, s, v = _hsv(c)
    return _rgb(h, min(1.0, s * SAT_GAIN), max(v, VALUE_FLOOR))


def _hue_gap(a: float, b: float) -> float:
    d = abs(a - b) % 1.0
    return min(d, 1.0 - d)


def extract(img: Image.Image, k: int = 8) -> list[tuple[RGB, float]]:
    """Median-cut quantise a small copy; return colours sorted by pixel share."""
    small = img.convert("RGB").resize((96, 96), Image.Resampling.BOX)
    q = small.quantize(colors=k, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette()[: 3 * k]
    total = 96 * 96
    out = []
    for count, idx in sorted(q.getcolors(), reverse=True):
        rgb = tuple(pal[idx * 3: idx * 3 + 3])
        out.append((rgb, count / total))
    return out


def vivid(img: Image.Image, min_share: float = 0.01, bins: int = 24) -> list[tuple[RGB, float]]:
    """Find small-but-saturated areas (thin red lines, neon accents) that median-cut
    averages into grey. Hue histogram over vivid pixels only; mean RGB per busy bin."""
    import numpy as np
    small = img.convert("RGB").resize((160, 160), Image.Resampling.BILINEAR)
    hsv = np.asarray(small.convert("HSV"), dtype=np.int32).reshape(-1, 3)
    rgb = np.asarray(small, dtype=np.int32).reshape(-1, 3)
    m = (hsv[:, 1] > 115) & (hsv[:, 2] > 90)           # s > 0.45, v > 0.35
    total = len(hsv)
    idx = hsv[m, 0] * bins // 256
    out = []
    for b in range(bins):
        sel = idx == b
        share = sel.sum() / total
        if share >= min_share:
            out.append((tuple(int(v) for v in rgb[m][sel].mean(0)), float(share)))
    return out


def _neutral(sw: list[tuple[RGB, float]]) -> tuple[RGB, RGB]:
    """Colourless cover: monochrome bars tinted by the cover's own lightest and mid tones."""
    by_v = sorted(sw, key=lambda c: _hsv(c[0])[2])
    light = by_v[-1][0]
    h, s, _ = _hsv(light)
    return _rgb(h, min(s, 0.15), 1.0), _rgb(h, min(s, 0.15), 0.62)


def build(img: Image.Image) -> Palette:
    sw = extract(img)
    # Score = how colourful x how present. sqrt(share) so a small vivid accent still competes.
    scored = []
    for rgb, share in sw + vivid(img):
        h, s, v = _hsv(rgb)
        if s < MIN_SAT or v < 0.18:
            continue
        scored.append((s * v * share ** 0.5, h, rgb))
    scored.sort(reverse=True)

    if not scored:
        a, b = _neutral(sw)
        return Palette(sw, a, b, a, fallback="colourless cover: monochrome bars from its own tones")

    _, h_a, a = scored[0]
    b = next((rgb for _, h, rgb in scored[1:] if _hue_gap(h, h_a) >= MIN_HUE_GAP), None)
    notes = []
    if b is None:
        # Single-hue cover: make a gradient by shifting value/saturation of the same hue.
        hh, ss, _ = _hsv(a)
        b = _rgb(hh, max(0.35, ss * 0.55), 1.0)
        notes.append("single hue; bar_b derived from bar_a")
    accent = next((rgb for _, _, rgb in scored if rgb not in (a, b)), b)
    return Palette(sw, led_boost(a), led_boost(b), led_boost(accent), notes=notes)
