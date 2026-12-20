"""Load album art and turn it into a 32x32 LED thumbnail."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageEnhance, ImageStat

THUMB = 32
MAX_MEAN_LUMA = 120  # ~47% average; tune on real panels


def trim_border(img: Image.Image, tol: int = 18) -> Image.Image:
    """Remove flat padding (white/black letterboxing) that matches the corner colour."""
    bg = Image.new("RGB", img.size, img.getpixel((0, 0)))
    diff = ImageChops.difference(img, bg).convert("L").point(lambda v: 255 if v > tol else 0)
    box = diff.getbbox()
    if not box:
        return img
    bw, bh = box[2] - box[0], box[3] - box[1]
    # Only trim when it's clearly padding, not a cover whose corner just happens to match.
    if bw * bh >= 0.97 * img.width * img.height or min(bw, bh) < 0.5 * min(img.size):
        return img
    return img.crop(box)


def load(path: str | Path) -> Image.Image:
    """Open an image, trim flat padding, and centre-crop it to a square RGB image."""
    img = trim_border(Image.open(path).convert("RGB"))
    w, h = img.size
    s = min(w, h)
    left, top = (w - s) // 2, (h - s) // 2
    return img.crop((left, top, left + s, top + s))


def thumbnail(img: Image.Image, size: int = THUMB, boost: bool = True) -> Image.Image:
    """Downscale with area averaging (BOX), then optionally lift contrast/saturation.

    BOX averages every source pixel into its target pixel, which keeps colour
    fidelity; LANCZOS ringing looks noisy at 32 px. The boost compensates for
    detail lost when averaging and for LEDs looking flatter than a screen.
    """
    # Two-step: a cheap reduce first so BOX on huge images stays fast.
    small = img.reduce(max(1, img.width // (size * 8))) if img.width > size * 8 else img
    thumb = small.resize((size, size), Image.Resampling.BOX)
    if boost:
        thumb = ImageEnhance.Contrast(thumb).enhance(1.25)
        thumb = ImageEnhance.Color(thumb).enhance(1.3)
    # Cap average brightness: a pale cover would otherwise be a glaring, power-hungry block
    # that outshines the bars. Mean luma 0..255; scale down only when above the cap.
    mean = sum(ImageStat.Stat(thumb.convert("L")).mean) or 1
    if mean > MAX_MEAN_LUMA:
        thumb = ImageEnhance.Brightness(thumb).enhance(MAX_MEAN_LUMA / mean)
    return thumb
