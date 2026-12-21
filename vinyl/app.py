"""The render loop: audio block in -> bar levels -> frame -> display, 30 times a second.

The audio source paces the loop (one block per frame). With auto-ID on, Shazam lookups and cover
downloads run on autoid's worker thread; this loop only hands it audio and polls for a result.
"""
from __future__ import annotations

import logging
import time

from PIL import Image, ImageDraw

from . import cover, palette
from .frame import PeakHold, Style, compose
from .spectrum import Analyzer

log = logging.getLogger("vinyl")
FPS = 30


def placeholder_thumb() -> Image.Image:
    """A little record, shown when no cover is known yet."""
    im = Image.new("RGB", (32, 32))
    d = ImageDraw.Draw(im)
    d.ellipse((1, 1, 30, 30), fill=(28, 28, 30))
    d.ellipse((6, 6, 25, 25), outline=(45, 45, 48))
    d.ellipse((11, 11, 20, 20), fill=(180, 60, 50))
    d.point((15, 15), fill=(0, 0, 0))
    return im


def default_palette() -> palette.Palette:
    """Warm amber bars for the placeholder record."""
    return palette.Palette([], (255, 214, 170), (255, 140, 60), (255, 214, 170))


def _title_colour(p: palette.Palette) -> palette.RGB:
    # Lighter than the bars so it reads as text, but tinted by the album.
    return tuple(round(c + (255 - c) * 0.55) for c in p.bar_b)  # type: ignore[return-value]


class StripRenderer:
    """128x32 strip: cover thumbnail + palette bars (frame.compose)."""

    def __init__(self, style: Style | None = None, title_secs: float | None = None):
        self.style = style or Style()
        self.title_secs = 20.0 if title_secs is None else title_secs
        self.peaks = PeakHold() if self.style.peaks else None
        self.bands = self.style.analyzer_bands
        self.thumb_size = 32
        self.panel = "strip"
        self.has_album = False
        self.thumb, self.pal = placeholder_thumb(), default_palette()
        self.tcol = _title_colour(self.pal)
        self.title, self.title_t0, self.cover_t0 = None, 0.0, 0.0

    def set_art(self, thumb, pal, title, t: float) -> None:
        """thumb/pal None = placeholder record."""
        has_art = thumb is not None and pal is not None
        self.thumb, self.pal = (thumb, pal) if has_art else (placeholder_thumb(), default_palette())
        self.tcol = _title_colour(self.pal)
        self.title, self.title_t0, self.cover_t0 = title, t, t
        self.has_album = title is not None

    def clear(self, t: float) -> None:
        self.set_art(None, None, None, t)

    def render(self, levels, t: float, dt: float, playing: bool = True) -> Image.Image:
        show = self.title if (self.title and (self.title_secs <= 0 or t - self.title_t0 < self.title_secs)) else None
        pk = self.peaks.update(levels, dt) if self.peaks else None
        return compose(self.thumb, levels, self.pal.bar_a, self.pal.bar_b, show, self.tcol, t, style=self.style,
                       show_cover=self.style.cover_shown(t - self.cover_t0), peaks=pk)


class SquareRenderer:
    """64x64 stacked panels: the cover fills the screen, sparkle (or glow) on top, title for 4 s.
    What shows when nothing is playing (idle screen or dark) is IdleScreen's job."""

    XFADE = 0.6      # placeholder -> cover cross-fade, seconds

    def __init__(self, style=None, title_secs: float | None = None, seed=None):
        from dataclasses import replace
        from .square import SquareStyle, Sparkle
        self.style = style or SquareStyle()
        if title_secs is not None:
            self.style = replace(self.style, title_secs=title_secs)
        self.bands = 32
        self.thumb_size = 64
        self.panel = "square"
        self.sparkle = Sparkle(seed=seed)
        self.art = self._art(None)
        self.prev = None
        self.switch_t = -1e9
        self.title, self.title_t0 = None, 0.0
        self.has_album = False

    def _art(self, thumb):
        from .square import Art
        return Art(thumb if thumb is not None else placeholder_thumb(), self.style.art_brightness)

    def _current(self, t: float):
        from .square import Art
        if self.prev is None or t - self.switch_t >= self.XFADE:
            return self.art
        return Art.blend(self.prev, self.art, (t - self.switch_t) / self.XFADE)

    def set_art(self, thumb, pal, title, t: float) -> None:
        self.prev = self._current(t)
        self.art, self.switch_t = self._art(thumb), t
        self.title, self.title_t0 = title, t
        self.has_album = title is not None

    def clear(self, t: float) -> None:
        self.set_art(None, None, None, t)

    def render(self, levels, t: float, dt: float, playing: bool = True) -> Image.Image:
        from .square import compose as compose_square
        sp = self.sparkle.update(levels, dt)
        return compose_square(self._current(t), levels, sp, self.title, t - self.title_t0, t, 1.0, self.style)


class IdleScreen:
    """What shows when no record is on (with auto-ID): the clock + 3-day forecast, or dark ("off").
    Takes over once the side has ended and auto-ID has cleared the album (--idle-secs); a needle
    drop hands back at once. Cross-fades both ways. Redrawn only when the minute or forecast changes."""

    TO_IDLE = 1.0     # alpha per second
    TO_MUSIC = 3.0

    def __init__(self, panel: str, mode: str = "clock", weather=None, clock24: bool = True, now=None):
        from datetime import datetime
        self.panel, self.mode, self.weather, self.clock24 = panel, mode, weather, clock24
        self.now = now or datetime.now
        self.size = (64, 64) if panel == "square" else (128, 32)
        self.alpha: float | None = None       # set on the first frame: no fade at start-up
        self._key = None
        self._img = None

    def image(self) -> Image.Image:
        if self.mode == "off":
            return Image.new("RGB", self.size)
        from . import idle
        from .weather import upcoming
        now = self.now()
        days = upcoming(self.weather.forecast(), now.date()) if self.weather else []
        key = (now.strftime("%Y%m%d%H%M"), tuple(days))
        if key != self._key:
            self._key, self._img = key, idle.render(self.panel, now, days, self.clock24)
        return self._img

    def mix(self, music: Image.Image | None, want_idle: bool, dt: float) -> Image.Image:
        if self.alpha is None:
            self.alpha = 1.0 if want_idle else 0.0
        elif want_idle:
            self.alpha = min(1.0, self.alpha + self.TO_IDLE * dt)
        else:
            self.alpha = max(0.0, self.alpha - self.TO_MUSIC * dt)
        if self.alpha <= 0:
            return music
        if self.alpha >= 1 or music is None:
            return self.image()
        return Image.blend(music, self.image(), self.alpha)


def run(source, display, cover_path: str | None = None, title: str | None = None,
        title_secs: float | None = None, seconds: float | None = None, auto=None, trace: str | None = None,
        style: Style | None = None, renderer=None, idle=None) -> None:
    """auto: an autoid.AutoID, or None for a fixed cover.
    trace: CSV path; one row per second with the level and the detector's floor / thresholds / state,
    so detection can be tuned on real numbers (laptop mic now, UCA202 line-in later).
    style: frame.Style for the strip; renderer: StripRenderer (default) or SquareRenderer.
    idle: IdleScreen shown when nothing is playing (needs auto-ID to know that); default with auto-ID =
    clock without weather."""
    view = renderer or StripRenderer(style, title_secs)
    if auto is not None and idle is None:
        idle = IdleScreen(view.panel)
    if auto is None:
        idle = None                       # no detector: no way to tell "nothing playing"
    if cover_path:
        src = cover.load(cover_path)
        view.set_art(cover.thumbnail(src, view.thumb_size), palette.build(src), title, 0.0)
    elif title:
        view.set_art(None, None, title, 0.0)
    hop = source.sample_rate // FPS
    dt = hop / source.sample_rate
    an = Analyzer(view.bands, source.sample_rate, FPS)

    log.info("running: %d Hz, hop %d, %s", source.sample_rate, hop, type(view).__name__)
    busy = 0.0  # time spent doing work (not waiting for audio) in the last second
    tracer = tfile = det = None
    if trace:
        import csv
        from .detect import NeedleDrop
        det = auto.det if auto else NeedleDrop()     # without auto-ID, run a detector just for the trace
        tfile = open(trace, "w", newline="")
        tracer = csv.writer(tfile)
        tracer.writerow(["t", "block_dbfs", "level", "floor", "on", "off", "music", "state"])
        log.info("tracing levels to %s", trace)
    try:
        for i, block in enumerate(source.blocks(hop)):
            w0 = time.perf_counter()
            t = i / FPS
            levels = an.push(block)
            if auto:
                auto.feed(block)
                found = auto.poll()
                if found and found.album is None:      # nothing playing, or couldn't identify this side
                    view.clear(t)
                elif found:
                    name = found.album.title_line + (" ?" if found.tentative else "")
                    log.info("now showing: %s", name)
                    # No cover: the old one belongs to another record, so the view uses the placeholder.
                    view.set_art(found.thumb, found.palette, name, t)
            if det is not None and not auto:
                det.update(an.rms_dbfs, dt)
            if tracer and i % FPS == FPS - 1:
                try:
                    tracer.writerow([f"{t:.1f}", f"{an.rms_dbfs:.1f}", f"{det.level or -120:.1f}",
                                     f"{det.floor:.1f}", f"{det.on:.1f}", f"{det.off:.1f}",
                                     f"{det.music:.1f}" if det.music else "", det.state])
                    tfile.flush()
                except OSError as e:      # disk full: keep the display running
                    log.warning("trace stopped: %s", e)
                    tracer = None
            d = getattr(auto, "det", None)
            playing = d.state == "playing" if d is not None else True
            music = view.render(levels, t, dt, playing)
            if idle is not None:
                music = idle.mix(music, not playing and not view.has_album, dt)
            display.push(music)
            busy += time.perf_counter() - w0
            if i % FPS == FPS - 1:
                # load = share of each 33 ms frame budget used; >100% means frames are being dropped
                log.debug("t=%5.1fs level %6.1f dBFS  load %3.0f%%%s", t, an.rms_dbfs, 100 * busy,
                          f"  [{auto.status}]" if auto else "")
                busy = 0.0
            if seconds and t >= seconds:
                break
    except KeyboardInterrupt:
        pass
    finally:
        if tfile:
            try:
                tfile.close()
            except OSError:
                pass                      # unwritten rows on a full disk: already reported
        if auto:
            auto.close()
        display.close()
