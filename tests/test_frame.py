from PIL import Image

from vinyl import frame
from vinyl.frame import CLASSIC


def _thumb():
    return Image.new("RGB", (32, 32), (10, 20, 30))


def test_size_and_thumb_position():
    img = frame.compose(_thumb(), [0.5] * frame.N_BARS, (255, 0, 0), (0, 0, 255), style=CLASSIC)
    assert img.size == (128, 32)
    assert img.getpixel((5, 5)) == (10, 20, 30)


def test_silence_is_dark():
    img = frame.compose(_thumb(), [0.0] * frame.N_BARS, (255, 0, 0), (0, 0, 255), style=CLASSIC)
    assert img.crop((frame.BAR_X0, 0, 128, 32)).getbbox() is None


def test_full_bars_reach_top_without_title_and_stop_below_title():
    full = [1.0] * frame.N_BARS
    no_title = frame.compose(_thumb(), full, (255, 0, 0), (255, 0, 0), style=CLASSIC)
    assert no_title.getpixel((frame.BAR_X0, 0)) == (255, 0, 0)
    with_title = frame.compose(_thumb(), full, (255, 0, 0), (255, 0, 0), title="x", title_color=(0, 255, 0), style=CLASSIC)
    assert with_title.getpixel((frame.BAR_X0, frame.TITLE_H)) == (0, 0, 0)  # gap row between title and bars


def test_gradient_runs_bass_to_treble():
    img = frame.compose(_thumb(), [1.0] * frame.N_BARS, (255, 0, 0), (0, 0, 255), style=CLASSIC)
    assert img.getpixel((frame.BAR_X0, 31)) == (255, 0, 0)
    assert img.getpixel((frame.BAR_X0 + (frame.N_BARS - 1) * frame.BAR_PITCH, 31)) == (0, 0, 255)


def test_long_title_scrolls():
    title = "a very long artist name - an even longer album title"
    a = frame.compose(_thumb(), [0] * frame.N_BARS, (1, 1, 1), (1, 1, 1), title=title, t=0, style=CLASSIC)
    b = frame.compose(_thumb(), [0] * frame.N_BARS, (1, 1, 1), (1, 1, 1), title=title, t=1, style=CLASSIC)
    assert a.tobytes() != b.tobytes()
    assert a.crop((0, 0, 32, 32)).tobytes() == b.crop((0, 0, 32, 32)).tobytes()  # thumb never overdrawn
