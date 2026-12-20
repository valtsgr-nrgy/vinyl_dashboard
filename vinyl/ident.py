"""Identify the record that's playing: 10 s clip -> Shazam -> album + cover -> palette.

ShazamIO is an unofficial, reverse-engineered client (`pip install shazamio`). Everything
Shazam-specific is in `ShazamRecogniser` and `parse`, so another service can replace it.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import re
import time
import unicodedata
import urllib.request
import wave
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from PIL import Image

CLIP_SECONDS = 10      # Shazam's signature covers ~12 s; longer clips reportedly fail
DATA = Path("data")


@dataclass
class Album:
    artist: str
    track: str
    album: str
    cover_url: str
    shazam_key: str = ""

    @property
    def slug(self) -> str:
        """File name for the cover. Distinct for names in any script, and for albums like "+" and "÷"."""
        name = self.album or self.track
        s = re.sub(r"[\W_]+", "-", fold(f"{self.artist}-{name}")).strip("-")
        s = s[:80].encode()[:200].decode(errors="ignore")     # file systems limit names to 255 bytes
        if not (alnum(self.artist) and alnum(name)):           # only symbols: tell them apart by checksum
            s = f"{s}-{zlib.crc32(f'{self.artist}/{name}'.encode()):08x}".strip("-")
        return s

    @property
    def title_line(self) -> str:
        return f"{self.artist} - {clean_album(self.album) if self.album else self.track}"


EDITION = re.compile(r"\s*[\(\[][^\)\]]*(remaster|deluxe|edition|anniversary|expanded|bonus|version)"
                     r"[^\)\]]*[\)\]]", re.I)


def clean_album(name: str) -> str:
    """"Everybody Else Is Doing It... (Remastered 2026)" -> without the edition tag, for the strip's title."""
    return EDITION.sub("", name).strip() or name


def fold(s: str) -> str:
    """Lower case without accents ('Beyoncé' -> 'beyonce'); other scripts (日本語, кино) are kept."""
    s = "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not "\u0300" <= c <= "\u036f")
    return unicodedata.normalize("NFC", s)


def alnum(s: str) -> str:
    """Letters and digits only, folded: the loose form used to compare names."""
    return "".join(c for c in fold(s) if c.isalnum())


def artist_key(name: str) -> str:
    """Loose artist identity: 'The Cranberries' == 'cranberries', 'X feat. Y' == 'X'."""
    s = re.split(r"\s+(?:feat\.?|ft\.?|featuring|&)\s+", name.lower())[0]
    s = re.sub(r"^the\s+", "", s)
    return alnum(s) or s.strip()     # a name made of symbols ("!!!") stands for itself


# ---------- audio ----------

def record_clip(source, seconds: float = CLIP_SECONDS) -> bytes:
    """Collect `seconds` of audio from a Source and return it as 16-bit mono WAV bytes."""
    hop = source.sample_rate // 10
    need = int(seconds * source.sample_rate)
    chunks, got = [], 0
    for block in source.blocks(hop):
        chunks.append(block)
        got += len(block)
        if got >= need:
            break
    return to_wav(np.concatenate(chunks)[:need], source.sample_rate)


def to_wav(x: np.ndarray, sample_rate: int) -> bytes:
    """Mono float samples (-1..1) -> 16-bit WAV file bytes, the format Shazam takes."""
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def clip_level_dbfs(wav_bytes: bytes) -> float:
    with wave.open(io.BytesIO(wav_bytes)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
    return float(20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9))


# ---------- Shazam ----------

class RateLimited(Exception):
    """Shazam answered HTTP 429: too many lookups recently. Back off for a few minutes."""


class ShazamRecogniser:
    def __init__(self, timeout: float = 20.0):
        # Belt and braces: a lookup never takes longer than this (network trouble, a slow server).
        self.timeout = timeout

    @staticmethod
    def _client():
        """shazamio's default retries 429s up to 20 times with up to 60 s backoff, hiding the rate
        limit for minutes. Retry server errors briefly, but let a 429 through at once."""
        try:
            from aiohttp_retry import ExponentialRetry
            from shazamio.client import HTTPClient
        except ImportError:   # other shazamio versions: fall back to its defaults
            return None
        return HTTPClient(retry_options=ExponentialRetry(attempts=3, max_timeout=5,
                                                         statuses={500, 502, 503, 504}))

    def recognise(self, wav_bytes: bytes) -> dict:
        from shazamio import Shazam  # optional dependency

        async def go():
            client = self._client()
            shazam = Shazam(http_client=client) if client else Shazam()
            try:
                if hasattr(shazam, "__aenter__"):        # newer versions: async context manager
                    async with shazam as s:
                        return await s.recognize(wav_bytes)
                return await shazam.recognize(wav_bytes)  # older versions
            finally:
                if client:
                    await client.close()                  # we made it, so we close it

        async def bounded():
            try:
                return await asyncio.wait_for(go(), self.timeout)
            except TimeoutError:
                raise TimeoutError(f"no answer in {self.timeout:.0f} s") from None
            except Exception as e:
                if type(e).__name__ == "RateLimited" or "429" in str(e) or "rate limit" in str(e).lower():
                    raise RateLimited("Shazam says too many requests (HTTP 429)") from None
                raise

        return asyncio.run(bounded())


def save_clip(folder, wav_bytes: bytes, raw: dict) -> Path:
    """Keep a clip and Shazam's answer side by side (data/clips/<time>.wav + .json) for replay."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    stem = folder / time.strftime("%Y%m%d-%H%M%S")
    n = 0
    while stem.with_suffix(".json").exists():     # several clips in one second
        n += 1
        stem = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{n}"
    stem.with_suffix(".wav").write_bytes(wav_bytes)
    stem.with_suffix(".json").write_text(json.dumps(raw or {}, indent=1))
    return stem


class ReplayRecogniser:
    """Answers from recorded Shazam responses, in order, instead of calling Shazam.
    For development: work on detection / cover swapping without spending any lookups.
    After the last recording it answers "no match"."""

    def __init__(self, folder):
        self.files = sorted(Path(folder).glob("*.json"))
        if not self.files:
            raise SystemExit(f"no recorded answers (*.json) in {folder}: run with --record-clips first")
        self.i = 0

    def recognise(self, wav_bytes: bytes) -> dict:
        if self.i >= len(self.files):
            return {}
        raw = json.loads(self.files[self.i].read_text())
        self.i += 1
        return raw


def parse(raw: dict) -> Album | None:
    """Pull artist / track / album / cover out of a raw Shazam response. None = no match."""
    track = (raw or {}).get("track")
    if not track:
        return None
    album = ""
    for section in track.get("sections", []) or []:
        for item in section.get("metadata", []) or []:
            if str(item.get("title", "")).lower() == "album":
                album = item.get("text") or ""
    images = track.get("images", {}) or {}
    cover = images.get("coverarthq") or images.get("coverart") or ""
    return Album(artist=(track.get("subtitle") or "").strip(), track=(track.get("title") or "").strip(),
                 album=album.strip(), cover_url=cover, shazam_key=str(track.get("key", "")))


def download_cover(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Ask for a larger image where the CDN encodes the size in the path (e.g. .../400x400cc.jpg).
    url = re.sub(r"/\d{2,4}x\d{2,4}(cc|bb)?\.(jpg|png)$", r"/1000x1000\1.\2", url)
    req = urllib.request.Request(url, headers={"User-Agent": "vinyl-dash/0.1"})
    tmp = dest.with_name(dest.name + ".part")
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            tmp.write_bytes(r.read())
        with Image.open(tmp) as im:
            im.load()                # raises if it's cut short or not an image (e.g. an error page)
        tmp.replace(dest)            # only a complete, readable cover gets the final name
    finally:
        tmp.unlink(missing_ok=True)
    return dest


# ---------- the test session ----------

def save_preview(cover_path: Path, out: Path) -> None:
    """One simulated-LED frame with this cover, its palette and demo bars."""
    from . import cover, frame, palette
    from .preview import simulate
    src = cover.load(cover_path)
    pal = palette.build(src)
    fr = frame.compose(cover.thumbnail(src), frame.demo_levels(), pal.bar_a, pal.bar_b)
    out.parent.mkdir(parents=True, exist_ok=True)
    simulate(fr, diffused=False, scale=6).save(out)


def session(source, recogniser=None, ask=input, retries: int = 1, open_preview: bool = True,
            budget=None, sleep=time.sleep) -> None:
    """Interactive hit-rate test: identify records one after another and log the results."""
    import subprocess
    import sys

    from .ratelimit import LookupBudget
    recogniser = recogniser or ShazamRecogniser()
    budget = budget or LookupBudget(DATA / "shazam_state.json")
    log_path = DATA / "identify_log.csv"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    new = not log_path.exists()
    hits = misses = wrong = 0
    with log_path.open("a", newline="") as fh:
        log = csv.writer(fh)
        if new:
            log.writerow(["time", "you_said", "result", "artist", "track", "album", "level_dbfs", "cover"])
        while True:
            said = ask("\nWhat record is on? (Enter to skip, q to quit): ").strip()
            if said.lower() == "q":
                break
            album, level = None, -120.0
            for attempt in range(1 + retries):
                print(f"  listening for {CLIP_SECONDS} s…" + (" (retry)" if attempt else ""))
                clip = record_clip(source)
                level = clip_level_dbfs(clip)
                if level < -60:  # laptop mic in a room measured -60..-30 dBFS
                    print(f"  too quiet ({level:.0f} dBFS): is music playing near the mic?")
                wait = budget.wait_secs()
                if wait > 0:
                    print(f"  {budget.describe()}: waiting…")
                    sleep(wait)
                budget.record()
                try:
                    raw = recogniser.recognise(clip)
                except RateLimited as e:
                    budget.rate_limited()
                    print(f"  {e}: pausing lookups for {budget.cooldown_secs / 60:.0f} min (remembered across restarts)")
                    raw = {}
                except Exception as e:  # network, API change…
                    print(f"  Shazam error: {e}")
                    raw = {}
                album = parse(raw)
                if album:
                    break
                (DATA / "identify_raw").mkdir(parents=True, exist_ok=True)
                (DATA / "identify_raw" / f"{int(time.time())}.json").write_text(json.dumps(raw, indent=1))

            if not album:
                misses += 1
                print("  ✗ no match")
                log.writerow([time.strftime("%F %T"), said, "no_match", "", "", "", f"{level:.1f}", ""])
                fh.flush()
                continue

            print(f"  ✓ {album.artist} — {album.track}" + (f"  [album: {album.album}]" if album.album else ""))
            from . import collection
            from .album import resolve
            album = resolve(album, owned=collection.load())   # logs "album check: ..." when it corrects a single / best-of
            cover_path = None
            if album.cover_url:
                try:
                    cover_path = download_cover(album.cover_url, DATA / "covers" / f"{album.slug}.jpg")
                    prev = DATA / "identify" / f"{album.slug}.png"
                    save_preview(cover_path, prev)
                    print(f"  cover → {cover_path}\n  preview → {prev}")
                    if open_preview and sys.platform == "darwin":
                        subprocess.run(["open", str(prev)], check=False)
                except Exception as e:
                    print(f"  couldn't fetch cover: {e}")
            correct = ask("  Is that the right record? [y/n]: ").strip().lower().startswith("y")
            hits += correct
            wrong += not correct
            log.writerow([time.strftime("%F %T"), said, "hit" if correct else "wrong",
                          album.artist, album.track, album.album, f"{level:.1f}", cover_path or ""])
            fh.flush()
            if cover_path:
                print(f'  try it: vinyl run --source mic --cover "{cover_path}" --title "{album.title_line}"')

    total = hits + misses + wrong
    if total:
        print(f"\n{hits}/{total} correct ({100 * hits / total:.0f}%), {wrong} wrong, {misses} no match. "
              f"Log: {log_path}")
