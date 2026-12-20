"""Generate original, made-up test covers covering palette edge cases."""
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).parent / "fixtures" / "covers"
OUT.mkdir(parents=True, exist_ok=True)
N = 600


def dark():
    im = Image.new("RGB", (N, N), (12, 12, 14)); d = ImageDraw.Draw(im)
    d.ellipse((380, 90, 480, 190), fill=(200, 30, 40))
    for y in range(430, 520, 22):
        d.rectangle((70, y, 70 + (y * 7) % 260 + 120, y + 8), fill=(230, 230, 230))
    return im


def beige():
    im = Image.new("RGB", (N, N), (232, 222, 200)); d = ImageDraw.Draw(im)
    d.rectangle((60, 60, 540, 64), fill=(30, 30, 30))
    for y in (480, 505): d.rectangle((60, y, 330, y + 10), fill=(40, 40, 40))
    return im


def saturated():
    im = Image.new("RGB", (N, N), (20, 33, 61)); d = ImageDraw.Draw(im)
    d.rectangle((60, 330, 540, 510), fill=(252, 163, 17))
    d.rectangle((180, 120, 420, 340), fill=(232, 93, 4))
    d.rectangle((0, 520, N, N), fill=(42, 157, 143))
    return im


def single_hue():
    y = np.linspace(0, 1, N)[:, None]
    a = np.stack([20 + 40 * y, 60 + 80 * y, 120 + 120 * y], -1) * np.ones((1, N, 1))
    return Image.fromarray(a.astype(np.uint8))


def busy():
    rng = np.random.default_rng(3)
    a = rng.random((12, 12, 3))
    im = Image.fromarray((a * 255).astype(np.uint8)).resize((N, N), Image.Resampling.BICUBIC)
    im = im.filter(ImageFilter.GaussianBlur(6))
    d = ImageDraw.Draw(im)
    for i in range(40):
        x, y = rng.integers(0, N, 2); r = int(rng.integers(5, 30))
        d.ellipse((x - r, y - r, x + r, y + r), fill=tuple(int(v) for v in rng.integers(0, 255, 3)))
    return im


for name, fn in [("1_dark", dark), ("2_beige", beige), ("3_saturated", saturated),
                 ("4_single_hue", single_hue), ("5_busy", busy)]:
    fn().save(OUT / f"{name}.png")
print("fixtures in", OUT)
