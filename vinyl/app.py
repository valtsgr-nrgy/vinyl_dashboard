"""The render loop: audio block in -> bar levels -> frame -> display, 30 times a second.

The audio source paces the loop (one block per frame). With auto-ID on, Shazam lookups and cover
downloads run on autoid's worker thread; this loop only hands it audio and polls for a result.
"""
from __future__ import annotations

import logging
import time

from PIL import Image, ImageDraw

from . import cover, palette
from .frame import N_BARS, compose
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


def run(source, display, cover_path: str | None = None, title: str | None = None,
        title_secs: float = 20.0, seconds: float | None = None, auto=None, trace: str | None = None) -> None:
    """auto: an autoid.AutoID, or None for a fixed cover.
    trace: CSV path; one row per second with the level and the detector's floor / thresholds / state,
    so detection can be tuned on real numbers (laptop mic now, UCA202 line-in later)."""
    if cover_path:
        src = cover.load(cover_path)
        thumb, pal = cover.thumbnail(src), palette.build(src)
    else:
        thumb, pal = placeholder_thumb(), default_palette()
    tcol = _title_colour(pal)
    hop = source.sample_rate // FPS
    an = Analyzer(N_BARS, source.sample_rate, FPS)

    log.info("running: %d Hz, hop %d, bars %s -> %s", source.sample_rate, hop, pal.bar_a, pal.bar_b)
    busy = 0.0  # time spent doing work (not waiting for audio) in the last second
    title_t0 = 0.0  # when the current title started showing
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
                if found and found.album is None:      # couldn't identify this side
                    thumb, pal, title = placeholder_thumb(), default_palette(), None
                    tcol = _title_colour(pal)
                elif found:
                    name = found.album.title_line + (" ?" if found.tentative else "")
                    log.info("now showing: %s", name)
                    # No cover: the old one belongs to another record, so use the placeholder.
                    has_art = found.thumb is not None and found.palette is not None
                    thumb, pal = (found.thumb, found.palette) if has_art else (placeholder_thumb(), default_palette())
                    tcol = _title_colour(pal)
                    title, title_t0 = name, t
            if det is not None and not auto:
                det.update(an.rms_dbfs, hop / source.sample_rate)
            if tracer and i % FPS == FPS - 1:
                try:
                    tracer.writerow([f"{t:.1f}", f"{an.rms_dbfs:.1f}", f"{det.level or -120:.1f}",
                                     f"{det.floor:.1f}", f"{det.on:.1f}", f"{det.off:.1f}",
                                     f"{det.music:.1f}" if det.music else "", det.state])
                    tfile.flush()
                except OSError as e:      # disk full: keep the display running
                    log.warning("trace stopped: %s", e)
                    tracer = None
            show = title if (title and (title_secs <= 0 or t - title_t0 < title_secs)) else None
            display.push(compose(thumb, levels, pal.bar_a, pal.bar_b, show, tcol, t))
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
