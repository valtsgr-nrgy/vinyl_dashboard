"""A Shazam lookup budget that survives restarts.

Shazam's limits are unpublished (ShazamIO is unofficial). In testing, bursts of album switching
got HTTP 429s, and because the cooldown only lived in memory, restarting `vinyl run` hit Shazam
again straight away. This keeps recent lookup times and any cooldown in data/shazam_state.json.

Thread-safe: the render loop asks `wait_secs()` / calls `record()`; the worker thread may call
`rate_limited()`.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

log = logging.getLogger("vinyl")


class LookupBudget:
    def __init__(self, path: Path | str | None, max_lookups: int = 6, window_secs: float = 600.0,
                 cooldown_secs: float = 180.0, clock=time.time):
        self.path = Path(path) if path else None    # None = in memory only (tests)
        self.max_lookups, self.window_secs, self.cooldown_secs = max_lookups, window_secs, cooldown_secs
        self.clock = clock
        self._lock = threading.Lock()
        self.lookups: list[float] = []
        self.cooldown_until = 0.0
        self._save_failed = False
        self._load()

    def _load(self) -> None:
        if not (self.path and self.path.exists()):
            return
        try:
            s = json.loads(self.path.read_text())
            self.lookups = [float(t) for t in s.get("lookups", [])]
            self.cooldown_until = float(s.get("cooldown_until", 0.0))
        except (OSError, ValueError, TypeError, AttributeError):
            pass   # an unreadable or corrupt file just means a fresh budget

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"lookups": self.lookups, "cooldown_until": self.cooldown_until}))
            tmp.replace(self.path)   # atomic: a crash mid-write can't leave half a file
            self._save_failed = False
        except OSError as e:         # full or read-only disk: never stop the display for this
            if not self._save_failed:
                log.warning("can't save %s (%s): the lookup budget won't survive a restart", self.path, e)
            self._save_failed = True

    def _prune(self, now: float) -> None:
        self.lookups = [t for t in self.lookups if now - t < self.window_secs]

    def wait_secs(self) -> float:
        """0 if a lookup may go now, else how long until one may."""
        with self._lock:
            now = self.clock()
            self._prune(now)
            wait = max(0.0, self.cooldown_until - now)
            if len(self.lookups) >= self.max_lookups:
                wait = max(wait, self.lookups[0] + self.window_secs - now)
            return wait

    def record(self) -> None:
        """A lookup was just sent."""
        with self._lock:
            now = self.clock()
            self._prune(now)
            self.lookups.append(now)
            self._save()

    def rate_limited(self) -> None:
        """Shazam answered 429: pause all lookups for cooldown_secs (persisted)."""
        with self._lock:
            self.cooldown_until = max(self.cooldown_until, self.clock() + self.cooldown_secs)
            self._save()

    def describe(self) -> str:
        w = self.wait_secs()
        if w <= 0:
            return ""
        why = "cooldown after 429" if self.cooldown_until > self.clock() else \
              f"budget {self.max_lookups}/{self.window_secs / 60:.0f} min"
        return f"Shazam {why}: next lookup in {int(w) // 60}:{int(w) % 60:02d}"
