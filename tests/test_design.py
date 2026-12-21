"""2026-12-20 design: chunky bars, OKLCH gradient, pixel font, peak caps, intro/split/full layouts."""
import argparse
import colorsys

import numpy as np
from PIL import Image

from vinyl import app, colour, frame, pixelfont
from vinyl.frame import CLASSIC, PeakHold, Style

ORANGE, TEAL = (153, 46, 0), (79, 148, 153)   # two near-opposite hues: the hard case for a gradient


def _thumb(c=(10, 20, 30)):
    return Image.new("RGB", (32, 32), c)


def _sat(c):
    return colorsys.rgb_to_hsv(*(v / 255 for v in c))[1]


# ---- colour ----

def test_oklch_midpoint_stays_saturated_where_linear_goes_grey():
    lin = colour.lerp_linear(ORANGE, TEAL, 0.5)
    ok = colour.lerp_oklch(ORANGE, TEAL, 0.5)
    assert _sat(lin) < 0.35           # (116, 97, 76): muddy
    assert _sat(ok) > 0.6             # stays a real colour


def test_gradient_endpoints_and_length():
    g = colour.gradient(ORANGE, TEAL, 31, "oklch")
    assert len(g) == 31
    assert max(abs(a - b) for a, b in zip(g[0], ORANGE)) <= 1
    assert max(abs(a - b) for a, b in zip(g[-1], TEAL)) <= 1
    assert colour.gradient(ORANGE, TEAL, 5, "linear")[2] == colour.lerp_linear(ORANGE, TEAL, 0.5)


def test_grey_end_borrows_the_other_hue():
    mid = colour.lerp_oklch((200, 200, 200), (0, 120, 255), 0.5)
    h = colorsys.rgb_to_hsv(*(v / 255 for v in mid))[0]
    assert 0.5 < h < 0.7              # blue-ish, not some random hue via grey


# ---- pixel font ----

def test_font_folds_accents_and_marks_unknowns():
    assert pixelfont.normalise("Sigur Rós – Ágætis byrjun") == "SIGUR ROS - AGAETIS BYRJUN"
    assert pixelfont.normalise("Björk ☃") == "BJORK ?"


def test_font_strip_is_7_rows_and_measured():
    im = pixelfont.render("HI", (255, 0, 0))
    assert im.size == (5 + 1 + 3, 7)   # H (5) + space (1) + I (3)
    assert im.getpixel((0, 0)) == (255, 0, 0)


# ---- layout and bars ----

def test_new_split_layout_has_31_two_pixel_bars():
    s = Style(layout="split", peaks=False, cover_brightness=1.0)
    img = frame.compose(_thumb(), [1.0] * 43, (255, 0, 0), (255, 0, 0), style=s)
    assert s.n_bars(True) == 31
    row = [img.getpixel((x, 31)) for x in range(34, 128)]
    lit = [i for i, c in enumerate(row) if c != (0, 0, 0)]
    assert len(lit) == 62                          # 31 bars x 2 px
    assert img.getpixel((5, 5)) == (10, 20, 30)    # cover


def test_full_layout_uses_the_whole_width_and_no_cover():
    s = Style(layout="full", peaks=False)
    img = frame.compose(_thumb((200, 200, 200)), [1.0] * 43, (255, 0, 0), (0, 0, 255), style=s)
    assert img.getpixel((0, 31)) != (0, 0, 0)       # bars from the left edge
    assert img.getpixel((127, 31)) != (0, 0, 0)     # to the right edge
    assert img.getpixel((5, 5)) != (200, 200, 200)  # no cover


def test_cover_dimmed_so_bars_lead():
    img = frame.compose(_thumb((200, 100, 40)), [0] * 43, (1, 1, 1), (1, 1, 1), style=Style(layout="split"))
    assert img.getpixel((5, 5)) == (150, 75, 30)


def test_intro_layout_shows_cover_then_hands_over():
    s = Style(layout="intro", intro_secs=20)
    assert s.cover_shown(0) and s.cover_shown(19.9)
    assert not s.cover_shown(20.1)
    assert Style(layout="split").cover_shown(999) and not Style(layout="full").cover_shown(0)


def test_pixel_title_band_is_7_rows_plus_a_gap():
    s = Style(layout="split", peaks=False)
    img = frame.compose(_thumb(), [1.0] * 43, (255, 0, 0), (255, 0, 0), title="HI", title_color=(0, 255, 0), style=s)
    assert img.getpixel((34, 0)) == (0, 255, 0)            # title row (left column of the H)
    assert img.getpixel((35, 7)) == (0, 0, 0)              # gap row
    assert img.getpixel((35, 8)) == (255, 0, 0)            # bars reach row 8: 24 rows of bars


def test_long_title_never_overdraws_the_cover():
    s = Style(layout="split")
    t = "a very long artist name - an even longer album title"
    a = frame.compose(_thumb(), [0] * 43, (1, 1, 1), (1, 1, 1), title=t, style=s, t=0)
    b = frame.compose(_thumb(), [0] * 43, (1, 1, 1), (1, 1, 1), title=t, style=s, t=3)
    assert a.tobytes() != b.tobytes()
    assert a.crop((0, 0, 34, 32)).tobytes() == b.crop((0, 0, 34, 32)).tobytes()


def test_mirror_is_symmetric_about_the_centre():
    s = Style(layout="full", mirror=True, peaks=False)
    img = frame.compose(_thumb(), [0.5] * 43, (255, 0, 0), (255, 0, 0), style=s)
    col = [img.getpixel((0, y)) != (0, 0, 0) for y in range(32)]
    assert col == col[::-1] and sum(col) == 16


def test_peak_caps_sit_above_the_bar_in_a_lighter_tint():
    s = Style(layout="full")
    img = frame.compose(_thumb(), [0.25] * 43, (200, 0, 0), (200, 0, 0), style=s, peaks=[0.75] * 43)
    assert img.getpixel((0, 31)) == (200, 0, 0)                          # bar
    assert img.getpixel((0, 32 - 24)) == colour.tint((200, 0, 0), 0.5)   # cap at 75% of 32 rows
    assert img.getpixel((0, 20)) == (0, 0, 0)                            # gap between bar top and cap


def test_any_level_count_is_resampled():
    for n in (1, 10, 43, 64):
        frame.compose(_thumb(), [0.5] * n, (1, 1, 1), (1, 1, 1), style=Style())


def test_classic_preset_is_the_original_geometry():
    assert CLASSIC.n_bars(True) == frame.N_BARS == 47 and CLASSIC.pitch == 2 and CLASSIC.title_rows == 11


# ---- peak hold ----

def test_peaks_hold_then_fall():
    p = PeakHold(hold_secs=0.3, fall_per_sec=1.0)
    p.update([0.9], 0.1)
    assert p.update([0.1], 0.1)[0] == 0.9          # holding
    v = p.update([0.1], 0.25)[0]                    # hold runs out during this frame: starts falling
    assert 0.6 < v < 0.9
    for _ in range(20):
        v = p.update([0.1], 0.1)[0]
    assert v == 0.1                                 # never below the bar


# ---- CLI and app ----

def _args(**kw):
    base = dict(style="new", layout=None, bar_width=None, bar_gap=None, mirror=None, gradient=None, font=None,
                peaks=None, cover_brightness=None, intro_secs=None)
    base.update(kw)
    return argparse.Namespace(**base)


def test_style_from_args_preset_and_overrides():
    from vinyl.cli import style_from_args
    assert style_from_args(_args()) == Style()
    s = style_from_args(_args(style="classic", mirror=True, layout="full"))
    assert s.bar_width == 1 and s.mirror and s.layout == "full" and s.font == "smooth"


class _Src:
    sample_rate = 3000

    def __init__(self, n):
        self.n = n

    def blocks(self, hop):
        rng = np.random.default_rng(0)
        for _ in range(self.n):
            yield (0.2 * rng.standard_normal(hop)).astype(np.float32)


class _Disp:
    def __init__(self):
        self.frames = []

    def push(self, img):
        self.frames.append(img.copy())

    def close(self):
        pass


def test_app_intro_layout_hands_cover_over_to_full_width(tmp_path):
    p = tmp_path / "c.png"
    Image.new("RGB", (300, 300), (20, 160, 60)).save(p)
    d = _Disp()
    app.run(_Src(90), d, str(p), None, 20, None, style=Style(layout="intro", intro_secs=1.0))
    early, late = d.frames[5], d.frames[-1]                 # t = 0.17 s and 3 s
    assert early.getpixel((5, 5)) != (0, 0, 0)              # cover showing
    assert early.getpixel((32, 31)) == (0, 0, 0)            # gap column beside the cover
    assert late.getpixel((5, 5)) != early.getpixel((5, 5))  # cover gone: bars or dark there now
