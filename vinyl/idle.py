"""The idle screen: time, date and a 3-day forecast, for the strip and the square.

    strip  (128x32): time (2x pixel font) + date on the left | TUE WED THU, icon, high on the right
    square (64x64) : time + date on top, the 3 days below
    no forecast yet: time + date only, centred

Pure: render() takes the time and the forecast, so it can be tested with fixed values.
Temperatures are coloured from cool blue (8 deg and below) to warm orange (33 and above).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw

from . import pixelfont
from .weather import Day

TIME_COL = (180, 178, 172)
DIM = (110, 110, 115)
RULE = (40, 40, 44)
SUN, CLOUD, DARK_CLOUD, RAIN, BOLT = (255, 196, 40), (190, 195, 205), (120, 125, 135), (70, 140, 255), (255, 220, 80)
_DAYS = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


@lru_cache(maxsize=64)
def _text(s: str, col, scale: int = 1) -> Image.Image:
    im = pixelfont.render(pixelfont.normalise(s), col).convert("RGB")
    return im.resize((im.width * scale, im.height * scale), Image.NEAREST) if scale > 1 else im


def _paste(c: Image.Image, im: Image.Image, x: int, y: int) -> None:
    c.paste(im, (x, y), im.convert("L").point(lambda v: 255 if v else 0))


def _deg(d: ImageDraw.ImageDraw, x: int, y: int, col) -> None:
    d.point([(x + 1, y), (x, y + 1), (x + 2, y + 1), (x + 1, y + 2)], fill=col)


def temp_colour(t: float):
    a = float(np.clip((t - 8) / 25, 0, 1))
    return tuple(int(round(c0 * (1 - a) + c1 * a)) for c0, c1 in zip((110, 170, 255), (255, 150, 60)))


def _temp(c, d, t: float, x: int, y: int) -> None:
    col = temp_colour(t)
    im = _text(str(int(round(t))), col)
    _paste(c, im, x, y)
    _deg(d, x + im.width + 1, y, col)


def _temp_width(t: float) -> int:
    return _text(str(int(round(t))), (255, 255, 255)).width + 4


def draw_icon(d: ImageDraw.ImageDraw, kind: str, x: int, y: int, s: int = 10) -> None:
    """sun | part | cloud | rain | storm, in an s x s box."""
    if kind in ("sun", "part"):
        r = s // 4
        off = 2 if kind == "part" else 0
        cx, cy = x + s // 2 - off, y + s // 2 - off
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=SUN)
        for dx, dy in [(0, -1), (0, 1), (-1, 0), (1, 0), (-1, -1), (1, 1), (-1, 1), (1, -1)]:
            k = r + 2
            d.point((cx + dx * k, cy + dy * k), fill=SUN)
    if kind in ("part", "cloud", "rain", "storm"):
        col = CLOUD if kind in ("part", "cloud") else DARK_CLOUD
        oy = y + (s // 3 if kind == "part" else s // 6)
        d.ellipse((x + 1, oy + s // 4, x + s // 2, oy + s * 2 // 3), fill=col)
        d.ellipse((x + s // 4, oy, x + s * 3 // 4, oy + s // 2 + 1), fill=col)
        d.rectangle((x + 2, oy + s // 3, x + s - 2, oy + s * 2 // 3), fill=col)
    if kind == "rain":
        for i in range(3):
            px = x + 2 + i * (s // 3)
            d.line((px, y + s - 3, px - 1, y + s - 1), fill=RAIN)
    if kind == "storm":
        mx = x + s // 2
        d.line([(mx + 1, y + s - 4), (mx - 1, y + s - 2), (mx + 1, y + s - 2), (mx - 1, y + s)], fill=BOLT)


def clock_text(now: datetime, clock24: bool = True) -> str:
    if clock24:
        return now.strftime("%H:%M")
    h = now.hour % 12 or 12
    return f"{h}:{now.minute:02d}"


def date_text(now: datetime) -> str:
    return f"{_DAYS[now.weekday()]} {now.day}"


def _day_name(iso: str) -> str:
    return _DAYS[date.fromisoformat(iso).weekday()]


def _forecast_column(c, d, day: Day, x: int, y_name: int, y_icon: int, y_temp: int, w: int = 20) -> None:
    name = _text(_day_name(day.day), DIM)
    _paste(c, name, x + (w - name.width) // 2, y_name)
    draw_icon(d, day.icon, x + (w - 10) // 2, y_icon, 10)
    tw = _temp_width(day.high)
    _temp(c, d, day.high, x + (w - tw) // 2, y_temp)


def render(panel: str, now: datetime, days: list[Day] | None = None, clock24: bool = True) -> Image.Image:
    """days: the next days to show (weather.upcoming()); None or [] = time and date only."""
    days = list(days or [])[:3]
    t_im, d_im = _text(clock_text(now, clock24), TIME_COL, 2), _text(date_text(now), DIM)
    if panel == "square":
        c = Image.new("RGB", (64, 64))
        d = ImageDraw.Draw(c)
        if not days:
            _paste(c, t_im, (64 - t_im.width) // 2, 20)
            _paste(c, d_im, (64 - d_im.width) // 2, 38)
            return c
        _paste(c, t_im, (64 - t_im.width) // 2, 3)
        _paste(c, d_im, (64 - d_im.width) // 2, 20)
        for i, day in enumerate(days):
            _forecast_column(c, d, day, 1 + i * 21, 31, 41, 54)
        return c
    c = Image.new("RGB", (128, 32))
    d = ImageDraw.Draw(c)
    if not days:
        _paste(c, t_im, (128 - t_im.width) // 2, 2)
        _paste(c, d_im, (128 - d_im.width) // 2, 23)
        return c
    # rows: day names 2-8, icons 11-20, temps 23-29 (2 px margins); time top = 2, date row = temps row
    _paste(c, t_im, 2 + (60 - t_im.width) // 2, 2)
    _paste(c, d_im, 2 + (60 - d_im.width) // 2, 23)
    d.line((64, 4, 64, 27), fill=RULE)
    for i, day in enumerate(days):
        _forecast_column(c, d, day, 66 + i * 21, 2, 11, 23)
    return c


def sample_days(today: date) -> list[Day]:
    """Made-up forecast for previews and tests."""
    return [Day((today + timedelta(days=i + 1)).isoformat(), code, high)
            for i, (code, high) in enumerate([(0, 29), (61, 19), (3, 22)])]
