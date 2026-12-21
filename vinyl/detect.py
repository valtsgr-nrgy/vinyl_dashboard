"""Needle-drop detection from the input level alone. Pure: no audio, no clocks, just numbers in.

    idle --(smoothed level above "on" for start_secs)--> playing        emits "start"
    playing --(below "off" for gap_secs)--> idle                        emits "stop"

Thresholds follow the room (adaptive, the default):
    the detector keeps a running estimate of the noise floor, i.e. the level when nothing plays,
    and sets  on = floor + 6 dB,  off = floor + 3 dB, or the room's median + 4 dB if that's higher
    (always at least 1 dB under "on"). The floor is the room's quietest moments; its normal level can
    sit 3 dB above that, and then a false start took a minute to end (laptop run, 2026-12-21).

    Idle: the floor tracks a low percentile of the last ~45 s, so it follows a louder or quieter room
    but a momentary dip (a car passing, the air-con cycling off) barely moves it.
    Playing: the floor never rises (music would drag it up) and only falls when the level stays below
    it for floor_hold_secs. Before 2026-12-12 it fell towards any quieter moment within ~3 s, so one
    dip mid-side could pull "off" below the room's normal level and the side never ended (laptop test).

    While playing, "quiet" is also relative to the music: off = max(the above, music - 15 dB), where
    music is this side's median level. On the Pi's line-in (music ~-20, lifted needle ~-80) that puts
    "off" far above the noise; on a laptop mic it lets a room that got louder after the music stopped
    (people talking, a dishwasher) still count as quiet. A quiet passage within the music stays above it.

    One setting then works for a noisy room on the laptop mic (floor about -56) and for the Pi's
    line-in, where a lifted needle is close to electrical silence.

    A room that gets louder for good (air conditioning) looks like a needle drop and then never ends.
    So once the caller says the side couldn't be identified (`unidentified = True`), a level that hardly
    moves for steady_secs is taken as the new room noise: back to idle, emits "noise".
    Music moves around more than that.

The gap between tracks on a side is a few seconds, so gap_secs is set longer than that:
one "start" per side, which is what keeps Shazam lookups to one per side. The side is over when
the last gap_secs were quiet for all but bump_secs: a knock on the console or a cough doesn't restart
the count, while music that keeps coming back (even quiet music with dips) never adds up to it.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np


@dataclass
class DetectorConfig:
    adaptive: bool = True
    on_margin_db: float = 6.0       # adaptive: music = this far above the floor
    off_margin_db: float = 3.0      # adaptive: quiet = within this of the floor
    room_margin_db: float = 4.0     # ...or within this of the room's median level
    min_hysteresis_db: float = 1.0  # ...but "off" stays at least this far below "on"
    floor_cap_dbfs: float = -55.0   # starting floor is at most this, in case music is already playing
    floor_rise_secs: float = 20.0   # idle: floor follows a louder room up, slowly
    floor_fall_secs: float = 3.0    # floor follows a quieter level down at this rate (see hold below)
    floor_window_secs: float = 45.0  # idle: floor target = low percentile of this much history
    floor_percentile: float = 10.0
    floor_hold_secs: float = 5.0    # playing: a quieter level must last this long before the floor follows
    music_rel_db: float = 15.0      # playing: quiet = at least this far below the side's median level
    music_min_secs: float = 5.0     # ...once this much music has been heard
    music_window_secs: float = 120.0
    sample_secs: float = 0.25       # history sampling interval for the percentile / median
    warmup_secs: float = 1.0        # measure the room this long before detecting anything
    on_dbfs: float = -52.0          # fixed thresholds, used when adaptive=False
    off_dbfs: float = -58.0
    start_secs: float = 1.5         # music must last this long
    gap_secs: float = 12.0          # quiet longer than this = side over / arm lifted
    bump_secs: float = 2.0          # this much sound is allowed inside a quiet gap (a 0.4 s knock reads
                                    # as ~1.4 s after smoothing), so a side ends after ~10-11 s of quiet
    steady_secs: float = 60.0       # unidentified side: this long with the median...
    steady_db: float = 2.0          # ...this close to the 10th percentile is noise, not music
    smooth_secs: float = 0.5        # level averaging, so single quiet frames inside music don't count


class NeedleDrop:
    def __init__(self, cfg: DetectorConfig | None = None):
        self.cfg = cfg or DetectorConfig()
        c = self.cfg
        self.state = "warmup" if c.adaptive else "idle"
        self.level: float | None = None   # smoothed dBFS
        self.floor = c.off_dbfs - c.off_margin_db
        self.room = self.floor            # the room's typical (median) level, learned while idle
        self.music: float | None = None   # median level of this side so far (adaptive, playing)
        self._warm = 0.0                  # seconds of warm-up done
        self._warm_sum = 0.0
        self._above = 0.0                 # idle: seconds continuously above "on"
        self._below = 0.0                 # playing: seconds continuously below the floor
        self._win: deque[tuple[float, bool]] = deque()   # playing: (dt, quiet) over the last gap_secs
        self._win_t = 0.0
        self._win_quiet = 0.0
        self._sample_acc = 0.0
        self.unidentified = False         # set by the caller when nobody could name this side
        self._recent: deque[float] = deque(maxlen=max(2, round(c.steady_secs / c.sample_secs)))
        self._idle_hist: deque[float] = deque(maxlen=max(1, round(c.floor_window_secs / c.sample_secs)))
        self._music_hist: deque[float] = deque(maxlen=max(1, round(c.music_window_secs / c.sample_secs)))

    @property
    def on(self) -> float:
        return self.floor + self.cfg.on_margin_db if self.cfg.adaptive else self.cfg.on_dbfs

    @property
    def off(self) -> float:
        c = self.cfg
        if not c.adaptive:
            return c.off_dbfs
        base = self._quiet
        if self.state == "playing" and self.music is not None:
            return max(base, self.music - c.music_rel_db)
        return base

    @property
    def _quiet(self) -> float:
        """Adaptive "quiet" level from the room alone, before the music-relative part."""
        c = self.cfg
        return min(self.on - c.min_hysteresis_db,
                   max(self.floor + c.off_margin_db, self.room + c.room_margin_db))

    def reject(self) -> None:
        """The caller listened and it was the room, not a record: back to idle without waiting for gap_secs."""
        self.state, self._above, self.music = "idle", 0.0, None

    def _sample(self, lv: float) -> None:
        """Every sample_secs: keep history for the idle floor percentile and the side's music median."""
        c = self.cfg
        self._recent.append(lv)
        if self.state == "idle":
            self._idle_hist.append(lv)
        elif self.state == "playing" and lv > self._quiet:   # gaps don't count as music
            self._music_hist.append(lv)
            if len(self._music_hist) * c.sample_secs >= c.music_min_secs:
                self.music = float(np.median(self._music_hist))

    def _steady_noise(self) -> bool:
        """An unidentified "side" whose level hardly moves: adopt it as the room's floor."""
        if not (self.cfg.adaptive and self.unidentified and self.state == "playing"
                and len(self._recent) == self._recent.maxlen):
            return False
        # Only the quieter half counts: voices and knocks on top of a hum don't make it music.
        lo, mid = np.percentile(self._recent, (10, 50))
        if mid - lo > self.cfg.steady_db:
            return False
        self.state, self.floor, self._above, self.music = "idle", float(mid), 0.0, None
        self.room = self.floor
        self._idle_hist.clear()            # the quieter room before this no longer applies
        return True

    def update(self, block_dbfs: float, dt: float) -> str | None:
        """Feed one block's level and its duration in seconds. Returns "start", "stop", "noise" or None."""
        c = self.cfg
        x = max(block_dbfs, -120.0)
        # Average in dB, not power: power averaging lets one loud bump linger ~1.5 s and fake a start.
        self.level = x if self.level is None else self.level + min(1.0, dt / c.smooth_secs) * (x - self.level)
        lv = self.level

        if self.state == "warmup":
            self._warm += dt
            self._warm_sum += lv * dt
            if self._warm >= c.warmup_secs:
                self.floor = self.room = min(self._warm_sum / self._warm, c.floor_cap_dbfs)
                self.state = "idle"
            return None

        self._sample_acc += dt
        if self._sample_acc >= c.sample_secs:
            self._sample_acc -= c.sample_secs
            self._sample(lv)
            if self._steady_noise():
                return "noise"

        if c.adaptive:
            if self.state == "idle":
                # Follow a low percentile of recent history, not each momentary dip.
                target, mid = (map(float, np.percentile(self._idle_hist, (c.floor_percentile, 50)))
                               if self._idle_hist else (lv, lv))
                tc = c.floor_fall_secs if target < self.floor else c.floor_rise_secs
                self.floor += min(1.0, dt / tc) * (target - self.floor)
                tc = c.floor_fall_secs if mid < self.room else c.floor_rise_secs
                self.room += min(1.0, dt / tc) * (mid - self.room)
            else:
                # Playing: never up; down only after a sustained quieter level.
                self._below = self._below + dt if lv < self.floor else 0.0
                if self._below >= c.floor_hold_secs:
                    drop = min(1.0, dt / c.floor_fall_secs) * (lv - self.floor)
                    self.floor += drop
                    self.room += drop

        if self.state == "idle":
            self._above = self._above + dt if lv > self.on else 0.0
            if self._above >= c.start_secs:
                self.state = "playing"
                self._win.clear()
                self._win_t = self._win_quiet = 0.0
                self._below = 0.0
                self._music_hist.clear()
                self.music = None
                self.unidentified = False
                self._recent.clear()
                return "start"
        else:
            quiet = lv < self.off
            self._win.append((dt, quiet))
            self._win_t += dt
            self._win_quiet += dt if quiet else 0.0
            while self._win and self._win_t - self._win[0][0] >= c.gap_secs:
                d, q = self._win.popleft()
                self._win_t -= d
                self._win_quiet -= d if q else 0.0
            if self._win_t >= c.gap_secs - 1e-6 and self._win_quiet >= c.gap_secs - c.bump_secs - 1e-6:
                self.state, self._above = "idle", 0.0
                return "stop"
        return None
