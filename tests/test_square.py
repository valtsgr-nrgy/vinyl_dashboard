"""The stacked 64x64 view: square.compose, Sparkle, SquareRenderer, panel options, CLI."""
import argparse
import types

import numpy as np
from PIL import Image

from vinyl import app, square
from vinyl.display import GifDisplay, matrix_options
from vinyl.square import Art, Sparkle, SquareStyle, compose

RED = (200, 40, 40)
GREY = (200, 200, 200)


def art(color=RED, size=64):
    return Art(Image.new("RGB", (size, size), color))


def test_cover_fills_screen_dimmed():
    im = compose(art(), [0] * 32)
    assert im.size == (64, 64)
    assert im.getpixel((0, 0)) == im.getpixel((63, 63)) == (140, 28, 28)   # 70% everywhere


def test_small_thumb_is_scaled_up_not_padded():
    im = compose(art(size=32), [0] * 32)
    assert im.getpixel((63, 63)) == (140, 28, 28)


def test_sparkle_only_lifts_and_pale_pixels_react_less():
    sp = np.zeros((64, 64), np.float32)
    sp[10, 10] = 1.0
    red = compose(art(RED), [0] * 32, sp)
    grey = compose(art(GREY), [0] * 32, sp)
    base_red, base_grey = red.getpixel((0, 0)), grey.getpixel((0, 0))
    assert sum(red.getpixel((10, 10))) > sum(base_red)
    lift_red = sum(red.getpixel((10, 10))) - sum(base_red)
    lift_grey = sum(grey.getpixel((10, 10))) - sum(base_grey)
    assert lift_grey < lift_red                       # weight 0.4 vs 1.0 (grey lifts toward a higher cap)
    assert red.getpixel((11, 10)) == base_red         # neighbours untouched


def test_overlay_none_ignores_sparkle():
    sp = np.ones((64, 64), np.float32)
    assert compose(art(), [1] * 32, sp, style=SquareStyle(overlay="none")).getpixel((5, 5)) == (140, 28, 28)


def test_glow_follows_bass():
    quiet = compose(art(), [0] * 32, style=SquareStyle(overlay="glow"))
    loud = compose(art(), [1] * 4 + [0] * 28, style=SquareStyle(overlay="glow"))
    assert sum(loud.getpixel((5, 5))) > sum(quiet.getpixel((5, 5)))


def test_sparkle_needs_treble_and_decays():
    s = Sparkle(seed=1)
    bass_only = [1.0] * 10 + [0.0] * 22
    assert s.update(bass_only, 1 / 30).sum() == 0          # bass doesn't sparkle
    v = s.update([0.0] * 10 + [1.0] * 22, 1 / 30)
    assert v.sum() > 20                                     # ~90 new twinkles at full treble
    for _ in range(30):
        v = s.update([0.0] * 32, 1 / 30)
    assert v.max() < 0.01                                   # faded within a second


def test_title_shows_then_fades_and_darkens_strip():
    a = art()
    on = compose(a, [0] * 32, title="Kid A", title_since=1.0)
    off = compose(a, [0] * 32, title="Kid A", title_since=6.0)       # 4 s + 1 s fade done
    plain = compose(a, [0] * 32)
    assert on.crop((0, 54, 64, 64)).tobytes() != plain.crop((0, 54, 64, 64)).tobytes()
    assert sum(on.getpixel((0, 63))) < sum(plain.getpixel((0, 63)))  # strip darkened
    assert off.tobytes() == plain.tobytes()
    assert on.crop((0, 0, 64, 54)).tobytes() == plain.crop((0, 0, 64, 54)).tobytes()   # art above untouched


def test_long_title_scrolls():
    a = art()
    t0 = compose(a, [0] * 32, title="Placeholders - Side A", t=0.0)
    t1 = compose(a, [0] * 32, title="Placeholders - Side A", t=1.0)
    assert t0.tobytes() != t1.tobytes()


def test_fade_to_black():
    assert compose(art(), [0] * 32, fade=0).getbbox() is None
    half = compose(art(), [0] * 32, fade=0.5).getpixel((0, 0))
    assert half == (70, 14, 14)


def test_blend_cross_fades():
    a, b = art(RED), art((40, 40, 200))
    mid = compose(Art.blend(a, b, 0.5), [0] * 32).getpixel((0, 0))
    assert mid == (84, 28, 84)


def test_renderer_placeholder_then_cross_fade_to_cover():
    r = app.SquareRenderer(seed=0)
    dt, quiet = 1 / 30, [0.0] * 32
    assert r.render(quiet, 0.0, dt).getbbox() is not None                       # placeholder record
    assert not r.has_album
    r.set_art(Image.new("RGB", (64, 64), RED), None, "Kid A", 1.0)
    assert r.has_album
    mid = r.render(quiet, 1.3, dt).getpixel((5, 5))
    assert mid != (140, 28, 28)                                                 # still cross-fading
    assert r.render(quiet, 2.0, dt).getpixel((5, 5)) == (140, 28, 28)           # done
    r.clear(3.0)
    assert not r.has_album


class _Opts:
    pass


def test_matrix_options_square_uses_u_mapper_on_the_pi():
    o = matrix_options(_Opts(), "rgbmatrix", 50, "square")
    assert (o.rows, o.cols, o.chain_length) == (32, 64, 2)
    assert o.pixel_mapper_config == "U-mapper"


def test_matrix_options_square_in_emulator_is_one_64x64_panel():
    o = matrix_options(_Opts(), "RGBMatrixEmulator", 50, "square")
    assert (o.rows, o.cols, o.chain_length) == (64, 64, 1)
    assert not hasattr(o, "pixel_mapper_config")


def test_matrix_options_strip_unchanged():
    o = matrix_options(_Opts(), "rgbmatrix", 50, "strip")
    assert (o.rows, o.cols, o.chain_length) == (32, 64, 2)
    assert not hasattr(o, "pixel_mapper_config")


class _Src:
    sample_rate = 44100

    def __init__(self, n):
        self.n = n

    def blocks(self, hop):
        rng = np.random.default_rng(0)
        for _ in range(self.n):
            yield (0.2 * rng.standard_normal(hop)).astype(np.float32)


def test_app_square_end_to_end_to_gif(tmp_path):
    p = tmp_path / "c.png"
    Image.new("RGB", (300, 300), (20, 160, 60)).save(p)
    out = tmp_path / "sq.gif"
    app.run(_Src(60), GifDisplay(str(out)), str(p), "Kid A", None,
            renderer=app.SquareRenderer(seed=0, title_secs=1.0))
    g = Image.open(out)
    assert g.n_frames == 30 and g.size == (256, 256)        # 64 px x scale 4


def test_cli_renderer_choice():
    from vinyl.cli import renderer_from_args
    ns = argparse.Namespace(panel="square", overlay="glow", art_brightness=0.6, strength=None,
                            title_secs=None, auto_id=True)
    r = renderer_from_args(ns)
    assert isinstance(r, app.SquareRenderer)
    assert r.style == SquareStyle(overlay="glow", art_brightness=0.6, title_secs=4.0)
    assert r.thumb_size == 64


def test_fetch_art_thumbnail_size(tmp_path, monkeypatch):
    from vinyl import autoid
    from vinyl.ident import Album
    monkeypatch.setattr(autoid, "DATA", tmp_path)
    (tmp_path / "covers").mkdir()
    a = Album(artist="Radiohead", track="Idioteque", album="Kid A", cover_url="http://x/c.jpg")
    Image.new("RGB", (300, 300), RED).save(tmp_path / "covers" / f"{a.slug}.jpg")
    assert autoid.fetch_art(a, size=64).thumb.size == (64, 64)
    assert autoid.fetch_art(a).thumb.size == (32, 32)
