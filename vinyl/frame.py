"""Compose a 128x32 frame: 32x32 cover on the left, palette-coloured bars on the right,
optionally a scrolling title row above the bars.

Pure function of its inputs (including time `t`) so it can be golden-image tested.
"""
from __future__ import annotations

from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from .palette import RGB

W, H = 128, 32
BAR_X0 = 34          # 32 px thumb + 2 px gap
BAR_PITCH = 2        # 1 px bar, 1 px gap
BAR_WIDTH = 1
N_BARS = (W - BAR_X0) // BAR_PITCH  # 47
TITLE_H = 11         # rows used by the title band (9 px font incl. descenders)
TITLE_PX_PER_S = 22  # scroll speed
TITLE_GAP = 24       # blank pixels between repeats of a scrolling title


def _lerp(a: RGB, b: RGB, t: float) -> RGB:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))  # type: ignore[return-value]


@lru_cache(maxsize=1)
def _font():
    return ImageFont.load_default(size=9)  # Pillow's built-in Aileron; needs FreeType (standard wheels have it)


_PLAIN = str.maketrans({"–": "-", "—": "-", "‘": "'", "’": "'", "“": '"', "”": '"', "…": "..."})


@lru_cache(maxsize=32)
def _title_strip(text: str, color: RGB) -> Image.Image:
    """Render the title once into a 1-row-high strip (crisp: no anti-aliasing on LEDs)."""
    text = text.translate(_PLAIN)  # the tiny font lacks typographic dashes/quotes
    f = _font()
    w = int(ImageDraw.Draw(Image.new("1", (1, 1))).textlength(text, font=f)) + 1
    im = Image.new("RGB", (w, TITLE_H))
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    d.text((0, -1), text, fill=color, font=f)
    return im


def compose(thumb: Image.Image, levels, bar_a: RGB, bar_b: RGB,
            title: str | None = None, title_color: RGB = (255, 255, 255), t: float = 0.0) -> Image.Image:
    """levels: N_BARS values in 0..1, bass first. t: seconds, drives title scrolling."""
    assert len(levels) == N_BARS, f"need {N_BARS} levels, got {len(levels)}"
    frame = Image.new("RGB", (W, H))
    frame.paste(thumb.resize((32, 32)), (0, 0))

    bar_h = H
    if title:
        strip = _title_strip(title, title_color)
        area = W - BAR_X0
        if strip.width <= area:
            frame.paste(strip, (BAR_X0, 0))
        else:
            period = strip.width + TITLE_GAP
            off = int(t * TITLE_PX_PER_S) % period
            frame.paste(strip, (BAR_X0 - off, 0))
            frame.paste(strip, (BAR_X0 - off + period, 0))
            frame.paste(thumb.resize((32, 32)), (0, 0))      # re-cover anything that scrolled left
            frame.paste((0, 0, 0), (32, 0, BAR_X0, TITLE_H))   # keep the 2 px gap dark
        bar_h = H - TITLE_H - 1

    px = frame.load()
    for i, lvl in enumerate(levels):
        x = BAR_X0 + i * BAR_PITCH
        c = _lerp(bar_a, bar_b, i / (N_BARS - 1))
        if lvl <= 0:
            continue  # silence: dark, not a 1 px baseline
        h = max(1, min(bar_h, round(float(lvl) * bar_h)))
        for y in range(H - h, H):
            for dx in range(BAR_WIDTH):
                px[x + dx, y] = c
    return frame


def demo_levels(seed: int = 0) -> list[float]:
    """A plausible, deterministic music-like spectrum for previews (bass-heavy, a few peaks)."""
    import math
    import random
    rnd = random.Random(seed)
    out = []
    for i in range(N_BARS):
        t = i / (N_BARS - 1)
        base = 0.85 - 0.55 * t
        bumps = 0.18 * math.sin(i * 0.55 + seed) + 0.12 * math.sin(i * 0.21 + 2 * seed)
        out.append(max(0.04, min(1.0, base + bumps + rnd.uniform(-0.08, 0.08))))
    return out
