"""Colour maths for LED gradients.

A straight RGB blend between two album colours often passes through grey: an orange -> teal pair
goes through (116, 97, 76), a muddy brown, right in the middle of the strip. Blending in OKLCH instead
(perceptual lightness, chroma, hue) keeps the colour saturated and takes the hue the short way round the
wheel: orange -> amber -> green -> teal. OKLab: https://bottosson.github.io/posts/oklab/
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np

RGB = tuple[int, int, int]

_M1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                [0.2119034982, 0.6806995451, 0.1073969566],
                [0.0883024619, 0.2817188376, 0.6299787005]])
_M2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                [1.9779984951, -2.4285922050, 0.4505937099],
                [0.0259040371, 0.7827717662, -0.8086757660]])
_M1i, _M2i = np.linalg.inv(_M1), np.linalg.inv(_M2)


def _to_linear(c: np.ndarray) -> np.ndarray:
    c = c / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _to_srgb(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0.0, 1.0)            # out-of-gamut blends are clipped, not wrapped
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055) * 255.0


def to_oklch(rgb: RGB) -> tuple[float, float, float]:
    L, a, b = _M2 @ np.cbrt(_M1 @ _to_linear(np.asarray(rgb, float)))
    return float(L), float(np.hypot(a, b)), float(np.arctan2(b, a))


def from_oklch(L: float, C: float, h: float) -> RGB:
    lms = _M2i @ np.array([L, C * np.cos(h), C * np.sin(h)])
    rgb = _to_srgb(_M1i @ (lms ** 3))
    return tuple(int(round(v)) for v in rgb)  # type: ignore[return-value]


def lerp_linear(a: RGB, b: RGB, t: float) -> RGB:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))  # type: ignore[return-value]


def lerp_oklch(a: RGB, b: RGB, t: float) -> RGB:
    if a == b:
        return a
    La, Ca, ha = to_oklch(a)
    Lb, Cb, hb = to_oklch(b)
    if Ca < 0.02:          # a grey end has no meaningful hue: borrow the other end's
        ha = hb
    if Cb < 0.02:
        hb = ha
    dh = (hb - ha + np.pi) % (2 * np.pi) - np.pi   # short way round the wheel
    return from_oklch(La + (Lb - La) * t, Ca + (Cb - Ca) * t, ha + dh * t)


@lru_cache(maxsize=64)
def gradient(a: RGB, b: RGB, n: int, mode: str = "oklch") -> tuple[RGB, ...]:
    """n colours from a to b inclusive. Cached: a palette only changes when the record does."""
    f = lerp_oklch if mode == "oklch" else lerp_linear
    if n == 1:
        return (a,)
    return tuple(f(a, b, i / (n - 1)) for i in range(n))


def tint(c: RGB, amount: float) -> RGB:
    """Blend towards white (amount 0..1): a lighter version of the same colour, e.g. for peak caps."""
    return tuple(round(v + (255 - v) * amount) for v in c)  # type: ignore[return-value]
