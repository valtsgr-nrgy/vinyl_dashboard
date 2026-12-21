"""Automatic identification while `vinyl run` plays.

    needle drop (detect.py) -> skip the lead-in -> 10 s clips -> Shazam on a worker thread
    -> two clips agree on the artist (one, if it's an artist in my-records.txt) -> album sanity check (album.py) -> fetch cover + palette (worker)
    -> app swaps it in

Why two clips: in the 2026-12-12 hit-rate test an obscure record came back as a *wrong* match,
not "no match". One clip can't tell those apart; two independent clips that agree almost always can.

Unconfirmed matches: if the second clip is held up (HTTP 429 cooldown or lookup budget) and the clips so
far name a single artist, that album is shown as tentative (title ends in "?") instead of hiding a
probably-right answer for minutes. The next clips confirm it, replace it, or drop it.

The render loop calls feed() and poll() once per frame. Both return immediately: anything slow
(network, image work) runs on the worker thread, so the bars never stall.
"""
from __future__ import annotations

import logging
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import partial

import numpy as np
from PIL import Image

from . import cover, palette
from .detect import NeedleDrop
from .ident import (CLIP_SECONDS, DATA, Album, RateLimited, ShazamRecogniser, artist_key,  # noqa: F401
                    download_cover, parse, save_clip, to_wav)

log = logging.getLogger("vinyl")
STALE_COVER_SECS = 30.0   # new side, lookups blocked: drop the last album's cover after this
MIN_LOOKUP_GAP = 12.0   # seconds between lookups: Shazam's responses ask for this (retryms: 12000)


@dataclass
class Found:
    album: Album | None                # None = nothing playing, or side not identified: show the placeholder
    thumb: Image.Image | None          # None if the cover couldn't be fetched: placeholder + title
    palette: palette.Palette | None
    tentative: bool = False            # one clip only, confirmation held up: may still be wrong


def album_key(a: Album) -> tuple[str, str]:
    return artist_key(a.artist), a.album.lower().strip()


def agree(matches: list[Album | None], need: int = 2, owned: dict | None = None) -> Album | None:
    """The first artist that `need` clips agree on (tracks may differ: a clip can span a track change).
    An artist in `owned` (collection.load) needs only one clip.
    Returns that artist's latest match that names an album, else its latest match."""
    groups: dict[str, list[Album]] = {}
    for m in matches:
        if m and m.artist:
            groups.setdefault(artist_key(m.artist), []).append(m)
    for key, g in groups.items():
        if len(g) >= need or (owned and key in owned):
            return next((m for m in reversed(g) if m.album), g[-1])
    return None


def only_candidate(matches: list[Album | None]) -> Album | None:
    """The latest match if every match so far names the same artist, else None."""
    hits = [m for m in matches if m and m.artist]
    return hits[-1] if len({artist_key(m.artist) for m in hits}) == 1 else None


def fetch_art(album: Album, size: int = cover.THUMB) -> Found:
    """Download the cover (once; reused from data/covers/ afterwards) and build thumbnail + palette.
    size: thumbnail edge in pixels (32 for the strip, 64 for the stacked square)."""
    if not album.cover_url:
        return Found(album, None, None)
    path = DATA / "covers" / f"{album.slug}.jpg"
    if path.exists():
        try:
            src = cover.load(path)
        except (OSError, SyntaxError):       # damaged file (Pillow raises either): fetch it again
            log.warning("cached cover %s is damaged: downloading it again", path.name)
            src = cover.load(download_cover(album.cover_url, path))
    else:
        src = cover.load(download_cover(album.cover_url, path))
    return Found(album, cover.thumbnail(src, size), palette.build(src))


HEARD_SECS = 10.0      # the clock stays up until this much of a side...
HEARD_SHARE = 0.9      # ...was above "on" for this share of the time: a record, not a voice or a knock


class AutoID:
    def __init__(self, sample_rate: int, recogniser=None, detector: NeedleDrop | None = None,
                 skip_secs: float = 3.0, clip_secs: float = CLIP_SECONDS, max_clips: int = 4,
                 cooldown_secs: float = 180.0, fetch=fetch_art, resolve=None, executor=None,
                 budget=None, owned: dict | None = None, record_dir=None, idle_secs: float = 20.0):
        self.sr = sample_rate
        self.rec = recogniser or ShazamRecogniser()
        self.det = detector or NeedleDrop()
        self.skip_secs, self.clip_secs, self.max_clips = skip_secs, clip_secs, max_clips
        self._closing = False
        self.cooldown_secs = cooldown_secs   # pause after an HTTP 429 instead of burning clips
        self.t = 0.0                         # seconds of audio fed so far (our clock: no wall time)
        self._cool_until = 0.0
        self._clip_from = 0.0                # next clip may start recording at this time (lookup spacing)
        self.fetch = fetch
        self.budget = budget                 # ratelimit.LookupBudget: persisted across restarts (or None)
        self.owned = owned or {}             # collection.load(): owned artists need only one clip
        self.record_dir = record_dir         # save each clip + Shazam's answer (for ReplayRecogniser)
        if resolve is None:
            from .album import resolve
            resolve = partial(resolve, owned=self.owned)   # keep live albums / best-ofs you own
        self.resolve = resolve
        self._resolved: dict[tuple[str, str], tuple[str, str]] = {}  # Shazam's album -> corrected album
        self.pool = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="autoid")
        self.current: tuple[str, str] | None = None   # album now on the strip
        self.fetching: Future | None = None           # survives a reset: a confirmed album still gets shown
        self._unknown = False                          # tell the app once: back to the placeholder
        self.idle_secs = idle_secs                     # keep the cover this long after a side ends (flip time)
        self._clear_at: float | None = None
        self._reset(active=False)

    def _reset(self, active: bool) -> None:
        self.active = active                          # collecting clips for this side
        self.confirmed = False
        self.skip = int(self.skip_secs * self.sr)     # samples of lead-in still to skip
        self.buf: list[np.ndarray] = []
        self.got = 0
        self.block_db: list[float] = []               # level of each block in the clip being recorded
        self.tentative = False                        # an unconfirmed match was put up for this side
        self.heard = False                            # this side has sounded like sustained music
        self._loud: deque[tuple[float, bool]] = deque()   # (secs, above "on") over the last HEARD_SECS
        self.side_t = self.t                          # when this side started
        self.sent = 0
        self.pending: list[Future] = []               # replaced on reset, so stale results are ignored
        self.matches: list[Album | None] = []

    @property
    def playing(self) -> bool:
        """A record is on, as far as the display is concerned. Stricter than the detector's "playing", which
        only takes 1.5 s of sound, so talking in a quiet room doesn't take the clock down."""
        return self.det.state == "playing" and self.heard

    def _listen(self, dbfs: float, dt: float) -> None:
        if self.det.state != "playing" or self.heard:
            return
        self._loud.append((dt, dbfs > self.det.on))
        total = sum(d for d, _ in self._loud)
        while total - self._loud[0][0] >= HEARD_SECS:
            total -= self._loud.popleft()[0]
        if total >= HEARD_SECS - 1e-6:
            self.heard = sum(d for d, loud in self._loud if loud) >= HEARD_SHARE * total

    def _side_over(self) -> None:
        # Identified side: allow time to flip it. Otherwise (a knock that looked like a needle drop,
        # or a side we never confirmed) there's nothing worth keeping on screen.
        self._clear_at = self.t + (self.idle_secs if self.confirmed else 0.0)
        self._reset(active=False)

    @property
    def status(self) -> str:
        d = self.det
        levels = f"floor {d.floor:.0f}, on {d.on:.0f}, off {d.off:.0f}"
        if d.state == "warmup":
            return f"measuring the room ({levels})"
        if d.state == "idle":
            return f"waiting for music ({levels})"
        if self.active and not self.confirmed:
            wait = self._cool_until - self.t
            note = "; showing an unconfirmed match" if self.tentative else ""
            if wait > 0:
                return f"Shazam cooldown {int(wait) // 60}:{int(wait) % 60:02d}{note} ({levels})"
            if self.budget and self.budget.wait_secs() > 0:
                return f"{self.budget.describe()}{note} ({levels})"
            return f"identifying ({self.sent} clips sent, {len(self.matches)} back; {levels})"
        return f"playing ({levels})"

    # ---- called from the render loop ----

    def feed(self, block: np.ndarray) -> None:
        x = np.asarray(block, np.float32)
        self.t += len(x) / self.sr
        dbfs = 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9)
        event = self.det.update(float(dbfs), len(x) / self.sr)
        if event == "start":
            log.info("needle drop: listening for %.0f s clips", self.clip_secs)
            self._clear_at = None              # music again in time (side B): keep the cover for now
            self._reset(active=True)
        elif event == "stop":
            log.info("long silence: side over, waiting for the next needle drop")
            self._side_over()
        elif event == "noise":
            log.info("steady noise, not a record: learned the new room level (%.0f dBFS)", self.det.floor)
        self._listen(float(dbfs), len(x) / self.sr)
        if self._clear_at is not None and self.t >= self._clear_at:
            log.info("nothing playing: back to the placeholder")
            self._clear_at = None
            self.fetching = None
            self._unknown = True
        self._harvest()
        if self.active and not self.confirmed:
            self._collect(x, float(dbfs))

    def poll(self) -> Found | None:
        """A newly identified album with its art, once, when ready; otherwise None.
        Found(album=None, ...) means nothing is playing or the side couldn't be identified: drop the cover."""
        if self._unknown:
            self._unknown = False
            self.current = None
            return Found(None, None, None)
        f = self.fetching
        if f is None or not f.done():
            return None
        self.fetching = None
        found = f.result()
        # A tentative album isn't "current": confirming it must still refresh the strip (drops the "?").
        # Nor is one whose cover didn't load: side B should try again.
        self.current = None if found.tentative or found.thumb is None else album_key(found.album)
        return found

    def close(self) -> None:
        self._closing = True
        self.pool.shutdown(wait=False, cancel_futures=True)

    # ---- internals ----

    def _blocked(self) -> bool:
        """No lookup may go out now: cooling down after a 429 (this run or an earlier one) or over budget."""
        return self.t < self._cool_until or bool(self.budget and self.budget.wait_secs() > 0)

    def _collect(self, x: np.ndarray, dbfs: float) -> None:
        if self.sent >= self.max_clips:
            return
        if self._blocked():
            return                         # wait, then carry on with the clips left
        if self.pending:
            # One lookup in flight at a time: the next clip starts when the last answer is back.
            # A slow or throttled lookup can't build up a queue behind it.
            return
        if self.t - len(x) / self.sr < self._clip_from - 1e-6:   # self.t is the END of this block
            return
        if self.skip > 0:
            n = min(self.skip, len(x))
            self.skip -= n
            x = x[n:]
            if not len(x):
                return
        self.buf.append(x)
        self.got += len(x)
        self.block_db.append(dbfs)
        need = int(self.clip_secs * self.sr)
        if self.got >= need:
            audio = np.concatenate(self.buf)
            level = float(np.median(self.block_db))   # median: a knock or two doesn't make it music
            self.buf, self.got, self.block_db = [], 0, []
            if level < self.det.off:
                if not any(self.matches):      # nothing on this side was ever recognised: a false start
                    log.info("not a record: mostly room noise (%.0f dBFS), waiting for the next needle drop", level)
                    self.det.reject()
                    self._side_over()
                else:
                    log.info("clip skipped: mostly room noise (%.0f dBFS), recording another", level)
                return
            self.sent += 1
            self._clip_from = self.t + max(0.0, MIN_LOOKUP_GAP - self.clip_secs)
            if self.budget:
                self.budget.record()
            self.pending.append(self.pool.submit(self._recognise, to_wav(audio[:need], self.sr), self.sent))

    def _recognise(self, wav: bytes, n: int) -> Album | None:   # worker thread
        try:
            raw = self.rec.recognise(wav)
        except RateLimited:
            # Not this clip's fault: don't count it, pause lookups, retry with a fresh clip afterwards.
            # (Safe from this thread: the main thread only touches `sent` when nothing is pending.)
            self.sent -= 1
            self._cool_until = self.t + self.cooldown_secs
            if self.budget:
                self.budget.rate_limited()     # persisted, so a restart doesn't hit Shazam again
            if not self._closing:
                log.warning("Shazam rate limit (HTTP 429): pausing lookups for %.0f min", self.cooldown_secs / 60)
            return None
        except Exception as e:  # network, API change: count it as a miss
            if not self._closing:  # shutting down mid-lookup isn't worth a warning
                log.warning("clip %d: Shazam error: %s", n, e)
            return None
        # An exception here would surface in the render loop (Future.result) and stop the display.
        if self.record_dir:
            try:
                save_clip(self.record_dir, wav, raw)
            except OSError as e:
                log.warning("couldn't save clip: %s", e)
        try:
            m = parse(raw)
        except Exception as e:       # undocumented format: treat a surprise as a miss
            log.warning("clip %d: couldn't read Shazam's answer: %r", n, e)
            return None
        log.info("clip %d: %s", n, f"{m.artist} - {m.track} [{m.album or '?'}]" if m else "no match")
        return m

    def _fetch(self, album: Album, tentative: bool = False) -> Found:   # worker thread
        fixed = self.resolve(album)        # never raises; may swap a best-of/single for the original album
        self._resolved[album_key(album)] = album_key(fixed)
        album = fixed
        try:
            return replace(self.fetch(album), tentative=tentative)
        except Exception as e:
            log.warning("couldn't fetch cover for %s: %s", album.title_line, e)
            return Found(album, None, None, tentative)

    def _harvest(self) -> None:
        still = []
        for f in self.pending:   # one pass: a future finishing mid-loop must not be lost
            if f.done():
                self.matches.append(f.result())
            else:
                still.append(f)
        self.pending = still
        if not (self.active and not self.confirmed):
            return
        m = agree(self.matches, owned=self.owned)
        if m:
            self.confirmed = True
            if self._resolved.get(album_key(m), album_key(m)) == self.current:
                log.info("confirmed: still %s", m.title_line)
            else:
                log.info("confirmed: %s (fetching cover)", m.title_line)
                self.fetching = self.pool.submit(self._fetch, m)
        elif self.sent >= self.max_clips and not self.pending:
            # The old cover belongs to the previous record, so showing it would be wrong too.
            log.info("gave up after %d clips: no two agreed; showing the placeholder", self.sent)
            self.active = False
            self.det.unidentified = True       # if it's really just a louder room, let the detector adapt
            self.fetching = None               # a tentative cover still loading must not appear after this
            self._unknown = True
        elif not self.tentative and not self.pending and self._blocked():
            guess = only_candidate(self.matches)
            if not guess:
                # Quick record change: the last cover was kept for a flip, but nobody can check it now.
                if self.current and not self._unknown and self.t - self.side_t >= STALE_COVER_SECS:
                    log.info("can't identify this side yet: showing the placeholder")
                    self.fetching = None
                    self._unknown = True
            else:
                self.tentative = True
                if self._resolved.get(album_key(guess), album_key(guess)) != self.current:
                    log.info("unconfirmed: %s (one match; second clip is waiting for Shazam)", guess.title_line)
                    self.fetching = self.pool.submit(self._fetch, guess, True)
