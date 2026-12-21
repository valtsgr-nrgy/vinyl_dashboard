"""3-day forecast from Open-Meteo (free, no API key) for the idle screen.

Fetched on a background thread every 30 min (the render loop never waits on the network) and saved
to data/weather.json, so a restart or a Wi-Fi drop still shows the last forecast. Uses only the
standard library (urllib), so no new dependency.

API: https://open-meteo.com/en/docs. Daily variables used: weather_code, temperature_2m_max.
weather_code is the WMO code; icon() folds it into the 5 icons the panels can draw.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

log = logging.getLogger("vinyl")
URL = "https://api.open-meteo.com/v1/forecast"
REFRESH_SECS = 30 * 60
RETRY_SECS = 5 * 60


@dataclass(frozen=True)
class Day:
    day: str          # ISO date, local to the location
    code: int         # WMO weather code
    high: float       # deg C

    @property
    def icon(self) -> str:
        return icon(self.code)


def icon(code: int) -> str:
    """WMO code -> sun | part | cloud | rain | storm. Snow (71-77, 85-86) is drawn as cloud:
    rare where this was built, and not worth a sixth icon at 10 px."""
    if code == 0:
        return "sun"
    if code in (1, 2):
        return "part"
    if 51 <= code <= 67 or 80 <= code <= 82:
        return "rain"
    if code >= 95:
        return "storm"
    return "cloud"                   # 3 overcast, 45/48 fog, snow


def url(lat: float, lon: float) -> str:
    q = {"latitude": f"{lat:.2f}", "longitude": f"{lon:.2f}", "daily": "weather_code,temperature_2m_max",
         "timezone": "auto", "forecast_days": 4}
    return f"{URL}?{urllib.parse.urlencode(q)}"


def parse(raw: dict) -> list[Day]:
    d = raw.get("daily") or {}
    days, codes, highs = d.get("time") or [], d.get("weather_code") or [], d.get("temperature_2m_max") or []
    out = []
    for day, code, high in zip(days, codes, highs):
        if day is None or code is None or high is None:
            continue
        out.append(Day(str(day), int(code), float(high)))
    return out


def fetch(lat: float, lon: float, timeout: float = 10.0) -> list[Day]:
    req = urllib.request.Request(url(lat, lon), headers={"User-Agent": "vinyl-dash"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return parse(json.load(r))


def upcoming(days: list[Day], today: date, n: int = 3) -> list[Day]:
    """The next n days after today (today's own forecast is mostly over by the evening)."""
    return [d for d in days if d.day > today.isoformat()][:n]


class Weather:
    """Background refresher. forecast() is instant: whatever was fetched (or loaded) last."""

    def __init__(self, lat: float, lon: float, path: Path | None = None, fetcher=None,
                 refresh_secs: float = REFRESH_SECS):
        self.lat, self.lon, self.path = lat, lon, path
        self.fetcher = fetcher or fetch
        self.refresh_secs = refresh_secs
        self._days: list[Day] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        if path and path.exists():
            try:
                self._days = [Day(**x) for x in json.loads(path.read_text())["days"]]
            except (OSError, ValueError, KeyError, TypeError) as e:
                log.warning("ignoring damaged %s: %s", path, e)

    def forecast(self) -> list[Day]:
        with self._lock:
            return list(self._days)

    def refresh(self) -> bool:
        try:
            days = self.fetcher(self.lat, self.lon)
        except Exception as e:           # network, HTTP, JSON: keep the last forecast
            log.info("weather: no update (%s), keeping the last forecast", e)
            return False
        if not days:
            return False
        with self._lock:
            self._days = days
        if self.path:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps({"saved": time.time(), "days": [asdict(d) for d in days]}))
            except OSError as e:
                log.warning("weather: couldn't save %s: %s", self.path, e)
        log.info("weather: %s", ", ".join(f"{d.day} {d.icon} {d.high:.0f}" for d in days))
        return True

    def start(self) -> "Weather":
        def loop():
            while not self._stop.is_set():
                ok = self.refresh()
                self._stop.wait(self.refresh_secs if ok else RETRY_SECS)
        self._thread = threading.Thread(target=loop, name="weather", daemon=True)
        self._thread.start()
        return self

    def close(self) -> None:
        self._stop.set()
