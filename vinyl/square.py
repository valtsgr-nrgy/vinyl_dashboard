"""The stacked-panel look: two 64x32 panels stacked into a 64x64 square, the cover fills the screen.

    cover    the whole screen, dimmed to `art_brightness` (0.7) so the music has room to lift it
    overlay  sparkle (default): treble makes random pixels flash to a brighter version of their own
             colour and fade over ~0.15 s. Pale/grey pixels react less, so white borders don't flare.
             glow: the whole cover brightens with the bass. none: the cover only.
    title    5x7 pixel font on a darkened bottom strip, shown `title_secs` (4 s) then faded over 1 s;
             centred if it fits, scrolling if not
    fade     0..1 for the whole picture (arm lifted -> dark)

compose() is pure (all inputs passed in) so it can be tested with fixed frames, like frame.compose.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image

from . import pixelfont

SIZE = 64
TITLE_ROWS = 10           # bottom strip: 1 dark row, 7 text rows, 2 spare
TITLE_FADE = 1.0          # seconds to fade the title out
TITLE_PX_PER_S = 14       # scroll speed for titles wider than the screen
TITLE_GAP = 24
TITLE_COLOR = (240, 236, 228)
TREBLE_FROM = 0.55        # sparkle listens to the top 45% of the analyser bands


@dataclass(frozen=True)
class SquareStyle:
    overlay: str = "sparkle"          # sparkle | glow | none
    art_brightness: float = 0.70
    strength: float = 1.0             # scales the overlay (bare LEDs may want more, a quiet room less)
    title_secs: float = 4.0           # 0 = always


class Art:
    """A cover prepared for the square: base (dimmed), lit (the 'brighter same colour') and
    reaction weight per pixel (0.4 for grey/white up to 1.0 for fully saturated)."""

    def __init__(self, thumb: Image.Image, brightness: float = 0.70):
        a = np.asarray(thumb.convert("RGB").resize((SIZE, SIZE), Image.NEAREST), np.float32)
        mx, mn = a.max(2), a.min(2)
        sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1.0), 0.0)[..., None]
        self.base = a * brightness
        self.lit = np.clip(a * 1.15 + 45, 0, 255)
        self.weight = 0.4 + 0.6 * sat

    @classmethod
    def blend(cls, a: "Art", b: "Art", x: float) -> "Art":
        """Cross-fade a -> b (x = 0..1), for placeholder -> cover."""
        out = cls.__new__(cls)
        for k in ("base", "lit", "weight"):
            setattr(out, k, getattr(a, k) * (1 - x) + getattr(b, k) * x)
        return out


class Sparkle:
    """Twinkle state. New twinkles per second = treble energy x rate; each fades with time constant tau.
    Time-based (dt), so it looks the same at any frame rate. rng injectable for tests."""

    def __init__(self, rate: float = 2700.0, tau: float = 0.15, seed: int | None = None):
        self.rate, self.tau = rate, tau
        self.rng = np.random.default_rng(seed)
        self.v = np.zeros((SIZE, SIZE), np.float32)

    def update(self, levels, dt: float) -> np.ndarray:
        self.v *= np.float32(np.exp(-dt / self.tau))
        lv = np.asarray(levels, np.float32)
        treble = float(lv[int(len(lv) * TREBLE_FROM):].mean()) if len(lv) else 0.0
        n = int(self.rng.poisson(max(0.0, treble) * self.rate * dt))
        if n:
            self.v[self.rng.integers(0, SIZE, n), self.rng.integers(0, SIZE, n)] = 1.0
        return self.v


def bass(levels) -> float:
    lv = np.asarray(levels, np.float32)
    return float(lv[: max(1, len(lv) // 6)].mean()) if len(lv) else 0.0


@lru_cache(maxsize=16)
def _glyphs(text: str) -> np.ndarray:
    return np.asarray(pixelfont.render(pixelfont.normalise(text), TITLE_COLOR).convert("RGB"), np.float32)


def title_alpha(since: float, title_secs: float) -> float:
    if title_secs <= 0:
        return 1.0
    if since < title_secs:
        return 1.0
    return max(0.0, 1.0 - (since - title_secs) / TITLE_FADE)


def _draw_title(out: np.ndarray, text: str, a: float, t: float) -> None:
    y0 = SIZE - TITLE_ROWS
    out[y0:] *= 1 - 0.7 * a                       # darken the strip behind the text
    g = _glyphs(text)
    w = g.shape[1]
    if w <= SIZE - 4:
        xs = [(SIZE - w) // 2]
    else:
        period = w + TITLE_GAP
        off = int(t * TITLE_PX_PER_S) % period
        xs = [2 - off, 2 - off + period]
    mask = g.sum(2, keepdims=True) > 0
    for x in xs:
        a0, a1 = max(0, x), min(SIZE, x + w)
        if a0 >= a1:
            continue
        src, m = g[:, a0 - x:a1 - x], mask[:, a0 - x:a1 - x]
        reg = out[y0 + 2:y0 + 9, a0:a1]
        out[y0 + 2:y0 + 9, a0:a1] = np.where(m, reg * (1 - a) + src * a, reg)


def compose(art: Art, levels, sparkle: np.ndarray | None = None, title: str | None = None,
            title_since: float = 0.0, t: float = 0.0, fade: float = 1.0,
            style: SquareStyle | None = None) -> Image.Image:
    """levels: analyser bands 0..1 (bass first). sparkle: Sparkle.update()'s array (sparkle overlay).
    title_since: seconds since the title appeared. t: seconds, drives scrolling."""
    style = style or SquareStyle()
    if fade <= 0:
        return Image.new("RGB", (SIZE, SIZE))
    k = 0.0
    if style.overlay == "sparkle" and sparkle is not None:
        k = sparkle[..., None]
    elif style.overlay == "glow":
        k = min(1.0, bass(levels) * 0.9)
    k = np.clip(np.asarray(k, np.float32) * style.strength, 0, 1)
    out = art.base + (art.lit - art.base) * k * art.weight
    if title:
        a = title_alpha(title_since, style.title_secs)
        if a > 0:
            _draw_title(out, title, a, t)
    if fade < 1:
        out = out * fade
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))
