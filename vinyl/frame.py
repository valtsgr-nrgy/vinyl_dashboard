"""Compose a 128x32 frame: album cover, palette-coloured bars, optional scrolling title.

Pure function of its inputs (including time `t`) so it can be golden-image tested. The look is set by a
`Style` (see below). Two presets:

    Style()   the 2026-12-20 design: 2 px bars + 1 px gap, OKLCH gradient, 5x7 pixel font in an 8-row band,
              peak caps, cover dimmed to 75%, "intro" layout (cover + title first, then full-width bars).
    CLASSIC   the original look: 1 px bars on a 2 px pitch, linear gradient, smooth 9 px font in 11 rows.

Why (design critique, 2026-12-20): behind the diffuser 1 px bars smear into the gaps and lose about half
their brightness; a linear RGB blend between two album colours goes grey in the middle; the cover repeats
the real sleeve just above the strip, so it's most useful as an intro ("recognised!"), not all the time.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from . import colour, pixelfont
from .palette import RGB

W, H = 128, 32
COVER = 32           # cover thumbnail is COVER x COVER at x=0
COVER_GAP = 2        # dark columns between cover and bars
TITLE_PX_PER_S = 22  # scroll speed
TITLE_GAP = 24       # blank pixels between repeats of a scrolling title
PEAK_TINT = 0.5      # peak caps: the bar's colour, halfway to white

# The original geometry, kept for CLASSIC and for the spectrum tests' band count.
BAR_X0 = COVER + COVER_GAP          # 34
BAR_PITCH = 2
BAR_WIDTH = 1
N_BARS = (W - BAR_X0 + 1) // BAR_PITCH   # 47
TITLE_H = 11


@dataclass(frozen=True)
class Style:
    layout: str = "intro"          # intro (cover first, then full width) | split (always cover) | full (never)
    bar_width: int = 2
    bar_gap: int = 1
    mirror: bool = False           # bars grow both ways from a centre line
    gradient: str = "oklch"        # oklch | linear
    font: str = "pixel"            # pixel (5x7, 8-row band) | smooth (Pillow 9 px, 11-row band)
    peaks: bool = True             # caps that hold at the peak, then fall
    cover_brightness: float = 0.75  # the cover is static: dim it so the moving bars lead
    intro_secs: float = 20.0       # intro layout: how long the cover shows after an album appears

    @property
    def pitch(self) -> int:
        return self.bar_width + self.bar_gap

    def bar_area(self, show_cover: bool) -> tuple[int, int]:
        x0 = COVER + COVER_GAP if show_cover else 0
        return x0, W - x0

    def n_bars(self, show_cover: bool) -> int:
        _, width = self.bar_area(show_cover)
        return max(1, (width + self.bar_gap) // self.pitch)

    @property
    def analyzer_bands(self) -> int:
        """Analyse at the full-width bar count; narrower layouts resample, so switching needs no re-analysis."""
        return self.n_bars(show_cover=False)

    @property
    def title_rows(self) -> int:
        return pixelfont.HEIGHT if self.font == "pixel" else TITLE_H

    def cover_shown(self, since_album: float) -> bool:
        if self.layout == "split":
            return True
        if self.layout == "full":
            return False
        return since_album < self.intro_secs


CLASSIC = Style(layout="split", bar_width=1, bar_gap=1, gradient="linear", font="smooth", peaks=False,
                cover_brightness=1.0)
STYLES = {"new": Style(), "classic": CLASSIC}


@lru_cache(maxsize=1)
def _smooth_font():
    return ImageFont.load_default(size=9)  # Pillow's built-in Aileron; needs FreeType (standard wheels have it)


_PLAIN = str.maketrans({"–": "-", "—": "-", "‘": "'", "’": "'", "“": '"', "”": '"', "…": "..."})


@lru_cache(maxsize=32)
def _smooth_strip(text: str, color: RGB) -> Image.Image:
    text = text.translate(_PLAIN)  # the tiny font lacks typographic dashes/quotes
    f = _smooth_font()
    w = int(ImageDraw.Draw(Image.new("1", (1, 1))).textlength(text, font=f)) + 1
    im = Image.new("RGB", (w, TITLE_H))
    d = ImageDraw.Draw(im)
    d.fontmode = "1"
    d.text((0, -1), text, fill=color, font=f)
    return im


def _title_strip(text: str, color: RGB, font: str) -> Image.Image:
    return pixelfont.render(text, color) if font == "pixel" else _smooth_strip(text, color)


def _resample(values, n: int) -> np.ndarray:
    v = np.asarray(values, float)
    if len(v) == n:
        return v
    if len(v) == 1:
        return np.full(n, v[0])
    return np.interp(np.linspace(0, len(v) - 1, n), np.arange(len(v)), v)


@lru_cache(maxsize=16)
def _dimmed(thumb_bytes: bytes, factor: float) -> Image.Image:
    im = Image.frombytes("RGB", (COVER, COVER), thumb_bytes)
    return ImageEnhance.Brightness(im).enhance(factor)


def _cover(thumb: Image.Image, factor: float) -> Image.Image:
    t = thumb.convert("RGB").resize((COVER, COVER))
    return t if factor >= 1 else _dimmed(t.tobytes(), factor)


def compose(thumb: Image.Image, levels, bar_a: RGB, bar_b: RGB,
            title: str | None = None, title_color: RGB = (255, 255, 255), t: float = 0.0,
            style: Style | None = None, show_cover: bool | None = None, peaks=None) -> Image.Image:
    """levels (and peaks): bar heights 0..1, bass first, any count (resampled to the layout's bar count).
    t: seconds, drives title scrolling. show_cover: None = whatever the style's layout does at its start."""
    style = style or Style()
    if show_cover is None:
        show_cover = style.layout != "full"
    frame = Image.new("RGB", (W, H))
    if show_cover:
        frame.paste(_cover(thumb, style.cover_brightness), (0, 0))

    x0, width = style.bar_area(show_cover)
    top = 0
    if title:
        rows = style.title_rows
        strip = _title_strip(title, title_color, style.font)
        if strip.width <= width:
            frame.paste(strip, (x0, 0))
        else:
            band = Image.new("RGB", (width, rows))
            period = strip.width + TITLE_GAP
            off = int(t * TITLE_PX_PER_S) % period
            band.paste(strip, (-off, 0))
            band.paste(strip, (period - off, 0))
            frame.paste(band, (x0, 0))     # drawn into its own band: never spills over the cover
        top = rows + 1                      # one dark row between title and bars

    n = style.n_bars(show_cover)
    lv = np.clip(_resample(levels, n), 0, 1)
    pk = np.clip(_resample(peaks, n), 0, 1) if (peaks is not None and style.peaks) else None
    span = n * style.pitch - style.bar_gap
    bx0 = x0 + (width - span) // 2          # centre the bars in their area
    cols = colour.gradient(tuple(bar_a), tuple(bar_b), n, style.gradient)
    region = H - top
    px = frame.load()

    def put(x, y, c):
        for dx in range(style.bar_width):
            px[x + dx, y] = c

    for i in range(n):
        x = bx0 + i * style.pitch
        c = cols[i]
        cap = colour.tint(c, PEAK_TINT)
        if style.mirror:
            half_max = region // 2
            mid = top + half_max
            half = round(float(lv[i]) * half_max)
            for y in range(mid - half, mid + half):
                put(x, y, c)
            if pk is not None and pk[i] > 0:
                ph = max(half + 1, round(float(pk[i]) * half_max))
                if mid - ph >= top:
                    put(x, mid - ph, cap)
                    put(x, mid + ph - 1, cap)
            continue
        if lv[i] > 0:                       # silence: dark, not a 1 px baseline
            h = max(1, min(region, round(float(lv[i]) * region)))
            for y in range(H - h, H):
                put(x, y, c)
        else:
            h = 0
        if pk is not None and pk[i] > 0:
            py = H - max(h + 1, round(float(pk[i]) * region))
            if py >= top:
                put(x, py, cap)
    return frame


class PeakHold:
    """Peak caps: jump to each new peak, hold briefly, then fall. The only stateful part of drawing, so it
    lives here and the app updates it once per frame; compose() stays pure."""

    def __init__(self, hold_secs: float = 0.25, fall_per_sec: float = 1.6):  # settle within ~0.6 s of a hit
        self.hold_secs, self.fall = hold_secs, fall_per_sec
        self.peak: np.ndarray | None = None
        self.timer: np.ndarray | None = None

    def update(self, levels, dt: float) -> np.ndarray:
        lv = np.asarray(levels, float)
        if self.peak is None or len(self.peak) != len(lv):
            self.peak, self.timer = lv.copy(), np.full(len(lv), self.hold_secs)
            return self.peak.copy()
        up = lv >= self.peak
        self.peak[up] = lv[up]
        self.timer[up] = self.hold_secs
        self.timer[~up] -= dt
        falling = (~up) & (self.timer <= 0)
        self.peak[falling] = np.maximum(lv[falling], self.peak[falling] - self.fall * dt)
        return self.peak.copy()


def demo_levels(seed: int = 0, n: int = N_BARS) -> list[float]:
    """A plausible, deterministic music-like spectrum for previews (bass-heavy, a few peaks)."""
    import math
    import random
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        t = i / (n - 1)
        base = 0.85 - 0.55 * t
        k = i * 47 / n                     # same shape whatever the count
        bumps = 0.18 * math.sin(k * 0.55 + seed) + 0.12 * math.sin(k * 0.21 + 2 * seed)
        out.append(max(0.04, min(1.0, base + bumps + rnd.uniform(-0.08, 0.08))))
    return out
