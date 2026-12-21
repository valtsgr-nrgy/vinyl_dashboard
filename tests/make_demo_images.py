"""Regenerate the README images from the real render loop, with made-up audio, covers and forecast.

    python tests/make_test_track.py tests/fixtures/test_track.wav
    python tests/make_fixtures.py
    python tests/make_demo_images.py            # writes docs/images/demo.gif, demo-square.gif, idle.png

A scripted stand-in for auto-ID drives one full side, so the GIFs show the whole cycle without Shazam:
idle clock -> needle drop (placeholder) -> album found (cover + title) -> playing -> arm lifted -> clock.
Only made-up material: the repo is public.
"""
import sys
import wave
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from vinyl import app, cover, idle, palette  # noqa: E402
from vinyl.autoid import Found  # noqa: E402
from vinyl.display import GifDisplay  # noqa: E402
from vinyl.frame import Style  # noqa: E402
from vinyl.ident import Album  # noqa: E402
from vinyl.preview import simulate  # noqa: E402

FPS = 30
TRACK = ROOT / "tests/fixtures/test_track.wav"
COVER = ROOT / "tests/fixtures/covers/3_saturated.png"
OUT = ROOT / "docs/images"
NOW = datetime(2026, 12, 18, 20, 45)          # a made-up Friday evening
# timeline in seconds (compressed: a real lookup takes ~25 s and the clear after a side ~20 s)
DROP, FOUND, LIFT, CLEAR, END = 2.0, 5.0, 17.0, 19.0, 22.0


class Script:
    """Stands in for autoid.AutoID: playing between DROP and LIFT, album at FOUND, cleared at CLEAR."""

    status = ""

    def __init__(self, found: Found):
        self.found, self.i = found, 0
        self.det = type("Det", (), {"state": "idle"})()

    @property
    def t(self):
        return self.i / FPS

    @property
    def playing(self):
        return DROP <= self.t < LIFT

    def feed(self, x):
        self.i += 1
        self.det.state = "playing" if self.playing else "idle"

    def poll(self):
        if self.i == int(FOUND * FPS):
            return self.found
        if self.i == int(CLEAR * FPS):
            return Found(None, None, None)
        return None

    def close(self):
        pass


class Source:
    """The test track between DROP and LIFT, silence around it."""

    def __init__(self, path: Path):
        with wave.open(str(path)) as w:
            self.sample_rate = w.getframerate()
            a = np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, w.getnchannels())
        music = (a.mean(1) / 32768).astype(np.float32)
        sr = self.sample_rate
        n = int(END * sr)
        self.audio = np.zeros(n, np.float32)
        s0, s1 = int(DROP * sr), int(LIFT * sr)
        self.audio[s0:s1] = np.tile(music, 3)[: s1 - s0]

    def blocks(self, hop):
        for i in range(0, len(self.audio) - hop + 1, hop):
            yield self.audio[i:i + hop]


class FixedWeather:
    def forecast(self):
        return idle.sample_days(NOW.date())


def found(size: int) -> Found:
    src = cover.load(COVER)
    return Found(Album("Placeholders", "Side A", "Side A", ""), cover.thumbnail(src, size), palette.build(src))


def cycle(view, path: Path) -> None:
    screen = app.IdleScreen(view.panel, weather=FixedWeather(), now=lambda: NOW)
    app.run(Source(TRACK), GifDisplay(str(path)), auto=Script(found(view.thumb_size)), renderer=view, idle=screen)
    print("wrote", path.relative_to(ROOT))


def main() -> None:
    for p in (TRACK, COVER):
        if not p.exists():
            raise SystemExit(f"missing {p.relative_to(ROOT)}: run make_test_track.py / make_fixtures.py first")
    OUT.mkdir(parents=True, exist_ok=True)
    cycle(app.StripRenderer(replace(Style(), intro_secs=5.0), title_secs=5.0), OUT / "demo.gif")
    cycle(app.SquareRenderer(seed=1), OUT / "demo-square.gif")
    days = idle.sample_days(NOW.date())
    strip = simulate(idle.render("strip", NOW, days), diffused=False, scale=5)
    square = simulate(idle.render("square", NOW, days), diffused=False, scale=5)
    gap = 30
    sheet = Image.new("RGB", (strip.width + gap + square.width, square.height), (20, 20, 22))
    sheet.paste(strip, (0, (square.height - strip.height) // 2))
    sheet.paste(square, (strip.width + gap, 0))
    sheet.save(OUT / "idle.png")
    print("wrote", (OUT / "idle.png").relative_to(ROOT))


if __name__ == "__main__":
    main()
