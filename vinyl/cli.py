"""Command line entry point: `vinyl run | preview | devices | identify`."""
from __future__ import annotations

import argparse
import logging
from pathlib import Path


def style_from_args(a):
    """--style preset, then any explicit look option on top."""
    from dataclasses import replace
    from .frame import STYLES
    style = STYLES[a.style]
    over = {k: v for k, v in {
        "layout": a.layout, "bar_width": a.bar_width, "bar_gap": a.bar_gap, "mirror": a.mirror,
        "gradient": a.gradient, "font": a.font, "peaks": a.peaks,
        "cover_brightness": a.cover_brightness, "intro_secs": a.intro_secs}.items() if v is not None}
    if over.get("bar_width") is not None and over["bar_width"] < 1:
        raise SystemExit("--bar-width must be at least 1")
    return replace(style, **over)


def renderer_from_args(a):
    """The view for --panel: StripRenderer (frame.Style options) or SquareRenderer (square options)."""
    from .app import SquareRenderer, StripRenderer
    if a.panel == "square":
        from .square import SquareStyle
        sq = SquareStyle(**{k: v for k, v in {
            "overlay": a.overlay, "art_brightness": a.art_brightness, "strength": a.strength}.items()
            if v is not None})
        return SquareRenderer(sq, a.title_secs)
    return StripRenderer(style_from_args(a), a.title_secs)


def parse_latlon(v: str | None):
    if not v:
        return None
    try:
        lat, lon = (float(x) for x in v.split(","))
    except ValueError:
        raise SystemExit(f"--weather wants LAT,LON in degrees, e.g. 51.51,-0.13 (got {v!r})") from None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise SystemExit(f"--weather {v}: latitude must be -90..90 and longitude -180..180")
    return lat, lon


def idle_from_args(a, panel: str):
    """IdleScreen (+ a started weather refresher) for run, or (None, None) without --auto-id."""
    if not a.auto_id:
        return None, None
    from .app import IdleScreen
    weather = None
    ll = parse_latlon(a.weather)
    if ll and a.idle == "clock":
        from .ident import DATA
        from .weather import Weather
        weather = Weather(*ll, path=DATA / "weather.json").start()
    return IdleScreen(panel, a.idle, weather, clock24=a.clock == "24"), weather


def main() -> None:
    ap = argparse.ArgumentParser(prog="vinyl")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="animate the strip from an audio source")
    r.add_argument("--source", default="mic", help="mic[:device] | wav:<file> | alsa:<device> (default: mic)")
    r.add_argument("--display", default="emulator", help="emulator | matrix | gif:<file> (default: emulator)")
    r.add_argument("--cover", help="cover image to take the thumbnail and colours from")
    r.add_argument("--title", help='e.g. "Radiohead - Kid A"')
    r.add_argument("--title-secs", type=float,
                   help="show title for N s then hide; 0 = always (default: strip 20, square 4)")
    r.add_argument("--panel", choices=["strip", "square"], default="strip",
                   help="strip: two 64x32 panels side by side (128x32, default); "
                        "square: the same panels stacked (64x64), cover fills the screen")
    r.add_argument("--seconds", type=float, help="stop after N seconds")
    r.add_argument("--brightness", type=int, default=60, help="panel brightness 1-100")
    r.add_argument("-v", "--verbose", action="store_true", help="print levels every second")
    look = r.add_argument_group("look (compare designs; defaults = the 2026-12-20 design)")
    look.add_argument("--style", choices=["new", "classic"], default="new",
                      help="preset: new (default) or classic (1 px bars, linear gradient, smooth font, "
                           "cover always shown). Options below override the preset.")
    look.add_argument("--layout", choices=["intro", "split", "full"],
                      help="intro: cover + title first, then full-width bars; split: cover always; full: never")
    look.add_argument("--bar-width", type=int, help="bar width in pixels (new: 2, classic: 1)")
    look.add_argument("--bar-gap", type=int, help="gap between bars in pixels (default 1)")
    look.add_argument("--mirror", action=argparse.BooleanOptionalAction, default=None,
                      help="bars grow both ways from a centre line")
    look.add_argument("--gradient", choices=["oklch", "linear"],
                      help="oklch keeps colours vivid between the two album colours; linear can go grey")
    look.add_argument("--font", choices=["pixel", "smooth"], help="pixel: 5x7 caps in 8 rows; smooth: 9 px in 11")
    look.add_argument("--peaks", action=argparse.BooleanOptionalAction, default=None,
                      help="peak caps that hold, then fall")
    look.add_argument("--cover-brightness", type=float, help="0-1; the static cover, dimmed so bars lead")
    look.add_argument("--intro-secs", type=float, help="intro layout: seconds the cover shows (default 20)")
    idl = r.add_argument_group("idle screen (with --auto-id, once a side has ended)")
    idl.add_argument("--idle", choices=["clock", "off"], default="clock",
                     help="clock (default): time, date and, with --weather, a 3-day forecast; off: dark")
    idl.add_argument("--weather", metavar="LAT,LON",
                     help="forecast location, e.g. 51.51,-0.13 (Open-Meteo, no key, refreshed every 30 min)")
    idl.add_argument("--clock", choices=["24", "12"], default="24", help="24-hour (default) or 12-hour time")
    sq = r.add_argument_group("square look (--panel square)")
    sq.add_argument("--overlay", choices=["sparkle", "glow", "none"],
                    help="sparkle (default): treble twinkles over the cover; glow: cover brightens with "
                         "the bass; none: cover only")
    sq.add_argument("--art-brightness", type=float, help="0-1; the cover, dimmed so the music can lift it (0.7)")
    sq.add_argument("--strength", type=float, help="overlay strength multiplier (default 1.0)")
    r.add_argument("--auto-id", action="store_true",
                   help="detect needle drops, identify via Shazam (2 clips must agree), swap the cover")
    r.add_argument("--on-dbfs", type=float,
                   help="fixed level that counts as music (off = on - 6). Default: adaptive, "
                        "learned from the room (floor + 6 dB)")
    r.add_argument("--gap-secs", type=float, default=12.0,
                   help="silence longer than this ends a side (default 12)")
    r.add_argument("--idle-secs", type=float, default=20.0,
                   help="with --auto-id: keep the cover this long after a side ends, then clear it (default 20)")
    r.add_argument("--cooldown-mins", type=float, default=3.0,
                   help="pause Shazam lookups this long after a rate limit (HTTP 429), default 3")
    r.add_argument("--max-lookups", type=int, default=6,
                   help="Shazam budget: at most this many lookups per --budget-mins (default 6), "
                        "remembered across restarts in data/shazam_state.json")
    r.add_argument("--budget-mins", type=float, default=10.0, help="Shazam budget window (default 10)")
    r.add_argument("--records", default="my-records.txt",
                   help="your records, 'Artist - Album' per line: owned artists need only one clip "
                        "(default my-records.txt; missing file = always two clips)")
    r.add_argument("--record-clips", action="store_true",
                   help="save each clip + Shazam's answer to data/clips/ (for --replay)")
    r.add_argument("--replay", metavar="DIR",
                   help="answer from recorded Shazam responses in DIR instead of calling Shazam")
    r.add_argument("--trace", metavar="CSV",
                   help="log level, floor, thresholds and state once a second (for tuning detection)")

    p = sub.add_parser("preview", help="contact sheet of covers as they'd look on the strip")
    p.add_argument("inputs", nargs="+", type=Path)
    p.add_argument("--out", type=Path, default=Path("preview.png"))

    sub.add_parser("devices", help="list audio input devices (laptop mic)")

    ip = sub.add_parser("idle", help="draw the idle screen once to a PNG (check layout and weather)")
    ip.add_argument("--panel", choices=["strip", "square"], default="strip")
    ip.add_argument("--weather", metavar="LAT,LON", help="fetch a real forecast; without it, a made-up one")
    ip.add_argument("--clock", choices=["24", "12"], default="24")
    ip.add_argument("--out", type=Path, default=Path("idle.png"))

    i = sub.add_parser("identify", help="hit-rate test: identify records via Shazam, fetch covers, log results")
    i.add_argument("--source", default="mic", help="mic[:device] | wav:<file> | alsa:<device> (default: mic)")
    i.add_argument("--retries", type=int, default=1, help="extra attempts with a fresh clip when no match")
    i.add_argument("--no-open", action="store_true", help="don't open the preview image after each match")

    a = ap.parse_args()
    # Other libraries (shazamio, asyncio, Pillow) only show warnings; -v makes just our own logs chattier.
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    logging.getLogger("vinyl").setLevel(logging.DEBUG if getattr(a, "verbose", False) else logging.INFO)

    if a.cmd == "run":
        from .app import run
        from .audio import AudioStopped, open_source
        from .display import open_display
        src = open_source(a.source)
        auto = None
        if a.auto_id:
            from .autoid import AutoID
            from .detect import DetectorConfig, NeedleDrop
            if a.on_dbfs is None:
                cfg = DetectorConfig(gap_secs=a.gap_secs)
            else:
                cfg = DetectorConfig(adaptive=False, on_dbfs=a.on_dbfs, off_dbfs=a.on_dbfs - 6,
                                     gap_secs=a.gap_secs)
            from . import collection
            from .ident import DATA, ReplayRecogniser
            from .ratelimit import LookupBudget
            if a.replay:
                rec, budget = ReplayRecogniser(a.replay), None      # no network: no budget needed
            else:
                rec = None
                budget = LookupBudget(DATA / "shazam_state.json", a.max_lookups, a.budget_mins * 60,
                                      a.cooldown_mins * 60)
            owned = collection.load(a.records)
            if owned:
                logging.getLogger("vinyl").info("%d artists in %s: one clip is enough for those",
                                                len(owned), a.records)
            from functools import partial
            from .autoid import fetch_art
            auto = AutoID(src.sample_rate, recogniser=rec, detector=NeedleDrop(cfg),
                          fetch=partial(fetch_art, size=64 if a.panel == "square" else 32),
                          cooldown_secs=a.cooldown_mins * 60, budget=budget, owned=owned, idle_secs=a.idle_secs,
                          record_dir=DATA / "clips" if a.record_clips else None)
        idle, weather = idle_from_args(a, a.panel)
        try:
            run(src, open_display(a.display, a.brightness, a.panel), a.cover, a.title, a.title_secs, a.seconds,
                auto, a.trace, renderer=renderer_from_args(a), idle=idle)
        except AudioStopped as e:
            raise SystemExit(f"stopped: {e}") from None   # exit code 1, so systemd can restart it
        finally:
            if weather:
                weather.close()
    elif a.cmd == "preview":
        from .preview import EXTS, sheet
        paths: list[Path] = []
        for q in a.inputs:
            paths += sorted(x for x in q.iterdir() if x.suffix.lower() in EXTS) if q.is_dir() else [q]
        sheet(paths, a.out)
        print(f"wrote {a.out}")
    elif a.cmd == "identify":
        from .audio import open_source
        from .ident import session
        session(open_source(a.source), retries=a.retries, open_preview=not a.no_open)
    elif a.cmd == "idle":
        from datetime import datetime
        from . import idle
        from .preview import simulate
        from .weather import fetch, upcoming
        now = datetime.now()
        ll = parse_latlon(a.weather)
        days = upcoming(fetch(*ll), now.date()) if ll else idle.sample_days(now.date())
        im = idle.render(a.panel, now, days, a.clock == "24")
        simulate(im, diffused=False, scale=6).save(a.out)
        print(f"wrote {a.out}" + ("" if ll else " (made-up forecast; add --weather LAT,LON for a real one)"))
    elif a.cmd == "devices":
        import sounddevice as sd
        print(sd.query_devices())


if __name__ == "__main__":
    main()
