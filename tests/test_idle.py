"""Idle screen: weather parsing and caching, the drawing, and the hand-over in the render loop."""
import json
from datetime import date, datetime

import numpy as np
import pytest
from PIL import Image

from vinyl import app, idle, weather
from vinyl.weather import Day, Weather

NOW = datetime(2026, 12, 21, 13, 5)          # a Monday
RAW = {"daily": {"time": ["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"],
                 "weather_code": [2, 0, 63, 95], "temperature_2m_max": [24.4, 29.0, 18.6, 22.1]}}


def test_parse_and_icons():
    days = weather.parse(RAW)
    assert [d.icon for d in days] == ["part", "sun", "rain", "storm"]
    assert days[1] == Day("2026-12-22", 0, 29.0)
    assert weather.parse({}) == []
    assert weather.parse({"daily": {"time": ["x"], "weather_code": [None], "temperature_2m_max": [1]}}) == []


@pytest.mark.parametrize("code,kind", [(0, "sun"), (1, "part"), (3, "cloud"), (45, "cloud"), (53, "rain"),
                                       (81, "rain"), (73, "cloud"), (96, "storm")])
def test_icon_mapping(code, kind):
    assert weather.icon(code) == kind


def test_url_asks_for_daily_code_and_high():
    u = weather.url(-34.6037, -58.3816)
    assert "latitude=-34.60" in u and "longitude=-58.38" in u
    assert "daily=weather_code%2Ctemperature_2m_max" in u and "timezone=auto" in u


def test_upcoming_skips_today():
    days = weather.parse(RAW)
    assert [d.day for d in weather.upcoming(days, date(2026, 12, 21))] == ["2026-12-22", "2026-12-23", "2026-12-24"]
    assert len(weather.upcoming(days, date(2026, 12, 23))) == 1


def test_weather_saves_loads_and_keeps_last_on_error(tmp_path):
    path = tmp_path / "weather.json"
    w = Weather(1, 2, path, fetcher=lambda la, lo: weather.parse(RAW))
    assert w.refresh() and len(w.forecast()) == 4
    assert json.loads(path.read_text())["days"][0]["code"] == 2

    def broken(la, lo):
        raise OSError("no network")
    w2 = Weather(1, 2, path, fetcher=broken)          # restart, offline: last forecast from disk
    assert len(w2.forecast()) == 4
    assert not w2.refresh() and len(w2.forecast()) == 4


def test_damaged_cache_is_ignored(tmp_path):
    p = tmp_path / "weather.json"
    p.write_text("{not json")
    assert Weather(1, 2, p, fetcher=lambda a, b: []).forecast() == []


def test_clock_and_date_text():
    assert idle.clock_text(NOW) == "13:05"
    assert idle.clock_text(NOW, clock24=False) == "1:05"
    assert idle.clock_text(datetime(2026, 1, 1, 0, 7), clock24=False) == "12:07"
    assert idle.date_text(NOW) == "MON 21"


def test_strip_layout_margins_and_halves():
    im = idle.render("strip", NOW, idle.sample_days(NOW.date()))
    assert im.size == (128, 32)
    a = np.asarray(im).sum(2)
    rows = np.nonzero(a.any(1))[0]
    assert rows.min() >= 2 and rows.max() <= 29                  # 2 px margin top and bottom
    assert a[:, 66:].any() and a[:, :62].any()                    # forecast right, clock left


def test_square_layout():
    im = idle.render("square", NOW, idle.sample_days(NOW.date()))
    assert im.size == (64, 64)
    a = np.asarray(im).sum(2)
    assert a[:20].any() and a[31:].any()


def test_no_forecast_centres_time():
    im = idle.render("strip", NOW, [])
    box = im.getbbox()
    assert abs((box[0] + box[2]) / 2 - 64) <= 2


def test_temperature_colours_run_cool_to_warm():
    cold, hot = idle.temp_colour(5), idle.temp_colour(35)
    assert cold[2] > cold[0] and hot[0] > hot[2]


def test_idle_screen_fades_and_caches():
    clock = {"now": NOW}
    s = app.IdleScreen("strip", now=lambda: clock["now"])
    music = Image.new("RGB", (128, 32), (200, 0, 0))
    first = s.mix(music, True, 1 / 30)                      # start-up while idle: no fade in
    assert first.getpixel((0, 0)) == (0, 0, 0)
    assert s.image() is s.image()                           # same minute: not redrawn
    out = s.mix(music, False, 0.1)                          # needle drop: fades to music quickly
    assert 0 < s.alpha < 1 and out.getpixel((0, 0))[0] > 0
    for _ in range(10):
        out = s.mix(music, False, 0.1)
    assert out is music
    clock["now"] = datetime(2026, 12, 21, 13, 6)
    assert s.image().tobytes() != idle.render("strip", NOW).tobytes()


def test_idle_off_is_dark():
    s = app.IdleScreen("square", mode="off")
    assert s.mix(None, True, 0.1).getbbox() is None
    assert s.image().size == (64, 64)


class _Det:
    def __init__(self):
        self.state = "idle"


class _Auto:
    """Scripted auto-ID: needle drop at frame 10, album at 20, arm lift at 60, cleared at 80."""

    status = ""

    def __init__(self):
        self.det, self.i = _Det(), 0

    @property
    def playing(self):
        return self.det.state == "playing"

    def feed(self, x):
        self.i += 1
        self.det.state = "playing" if 10 <= self.i < 60 else "idle"

    def poll(self):
        from vinyl.autoid import Found
        from vinyl.ident import Album
        if self.i == 20:
            return Found(Album("Radiohead", "Idioteque", "Kid A", ""), Image.new("RGB", (64, 64), (200, 40, 40)),
                         app.default_palette())
        if self.i == 80:
            return Found(None, None, None)
        return None

    def close(self):
        pass


class _Src:
    sample_rate = 3000

    def blocks(self, hop):
        for _ in range(130):
            yield np.zeros(hop, np.float32)


class _Disp:
    def __init__(self):
        self.frames = []

    def push(self, im):
        self.frames.append(im.copy())

    def close(self):
        pass


@pytest.mark.parametrize("panel", ["strip", "square"])
def test_loop_idle_music_idle(panel):
    view = app.SquareRenderer(seed=0) if panel == "square" else app.StripRenderer()
    scr = app.IdleScreen(panel, now=lambda: NOW)
    d = _Disp()
    app.run(_Src(), d, auto=_Auto(), renderer=view, idle=scr)
    idle_img = idle.render(panel, NOW).tobytes()
    f = d.frames
    assert f[5].tobytes() == idle_img                  # before the needle drop: clock
    assert f[50].tobytes() != idle_img                 # playing: the record
    assert f[75].tobytes() != idle_img                 # arm lifted, album still up
    assert f[-1].tobytes() == idle_img                 # cleared + 1 s fade: clock again


def test_cli_latlon():
    from vinyl.cli import parse_latlon
    assert parse_latlon("-34.60,-58.38") == (-34.60, -58.38)
    assert parse_latlon(None) is None
    with pytest.raises(SystemExit):
        parse_latlon("london")
    with pytest.raises(SystemExit):
        parse_latlon("100,0")
