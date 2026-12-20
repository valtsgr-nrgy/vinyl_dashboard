"""Command line entry point: `vinyl run | preview | devices | identify`."""
from __future__ import annotations

import argparse
import logging
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser(prog="vinyl")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="animate the strip from an audio source")
    r.add_argument("--source", default="mic", help="mic[:device] | wav:<file> | alsa:<device> (default: mic)")
    r.add_argument("--display", default="emulator", help="emulator | matrix | gif:<file> (default: emulator)")
    r.add_argument("--cover", help="cover image to take the thumbnail and colours from")
    r.add_argument("--title", help='e.g. "boygenius – the record"')
    r.add_argument("--title-secs", type=float, default=20, help="show title for N s then hide; 0 = always")
    r.add_argument("--seconds", type=float, help="stop after N seconds")
    r.add_argument("--brightness", type=int, default=60, help="panel brightness 1-100")
    r.add_argument("-v", "--verbose", action="store_true", help="print levels every second")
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
            auto = AutoID(src.sample_rate, recogniser=rec, detector=NeedleDrop(cfg),
                          cooldown_secs=a.cooldown_mins * 60, budget=budget, owned=owned, idle_secs=a.idle_secs,
                          record_dir=DATA / "clips" if a.record_clips else None)
        try:
            run(src, open_display(a.display, a.brightness), a.cover, a.title, a.title_secs, a.seconds, auto,
                a.trace)
        except AudioStopped as e:
            raise SystemExit(f"stopped: {e}") from None   # exit code 1, so systemd can restart it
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
    elif a.cmd == "devices":
        import sounddevice as sd
        print(sd.query_devices())


if __name__ == "__main__":
    main()
