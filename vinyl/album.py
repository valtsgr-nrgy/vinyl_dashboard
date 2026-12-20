"""Album sanity check: make sure the album is the record on the platter.

Shazam matches the *track* well but often names the wrong release for it: a best-of
(The Cranberries "Dreams" -> "Stars: The Best Of"), a single ("... - Single"), a live set.
That would put the wrong cover on the strip. When the album looks like one of those, look the
track up in the iTunes Search API (Apple's public catalogue search: free, no key; Shazam's covers
come from the same catalogue) and take the earliest full album that contains it:

  - same track title (ignoring "(Remastered 2009)" and the like) by the same artist
  - not a single/EP/best-of/live release, and at least MIN_TRACKS tracks
  - the artist's own album; a various-artists album (soundtrack) only if Shazam hinted at it,
    e.g. "Blood In Your Eyes (from GTAVI: The Album)"
  - earliest release date wins, so the original beats remasters and re-recordings

Only artist and track names are sent. Pure parts (looks_off, pick) are separate from the network call.
"""
from __future__ import annotations

import json
import logging
import re
import urllib.parse
import urllib.request
from dataclasses import replace

from .ident import Album, alnum, artist_key, clean_album  # noqa: F401

log = logging.getLogger("vinyl")

SEARCH_URL = "https://itunes.apple.com/search"
MIN_TRACKS = 5
SUSPECT = re.compile(
    r"\b(best of|greatest hits|the very best|the collection|the essential|essentials|anthology|"
    r"retrospective|the singles|hits\b|live at|live in|live from|in concert|unplugged|karaoke|"
    r"remixes|remixed|playlist:)"
    r"|\((live|remix(es)?)\)"
    r"|[-–]\s*(single|ep)\s*$",
    re.I,
)


_key = alnum


def norm_title(s: str) -> str:
    """'Dreams (Remastered 2002)' == 'Dreams'; 'Song - 2011 Remaster' == 'Song'; feat. dropped."""
    full = s
    s = re.sub(r"[\(\[][^\)\]]*[\)\]]", "", s)                 # bracketed extras
    s = re.sub(r"\s[-–]\s.*$", "", s)                         # " - Remastered", " - Live"
    s = re.split(r"\s(feat\.?|ft\.?)\s", s, flags=re.I)[0]
    return _key(s) or _key(full) or full.strip().lower()     # never empty: "()" must not equal "+"


def from_hint(*texts: str) -> str:
    """'(from GTAVI: The Album)' -> 'GTAVI: The Album' (soundtracks)."""
    for t in texts:
        m = re.search(r"\(from (?:the )?[\"“]?(.+?)[\"”]?\)", t or "", re.I)
        if m:
            return m.group(1)
    return ""


def looks_off(a: Album) -> bool:
    """True when Shazam's album is missing or looks like a single / best-of / live release."""
    return not a.album or bool(SUSPECT.search(a.album)) or bool(from_hint(a.album))


def is_owned(a: Album, owned: dict[str, list[str]] | None) -> bool:
    """True when Shazam's album is one you listed in my-records.txt (so a live album or best-of you own
    is kept). A shorter title counts: "Stars: The Best Of" matches "Stars: The Best Of The Cranberries"."""
    if not a.album or re.search(r"[-–]\s*(single|ep)\s*$", a.album, re.I):
        return False                       # a title-track single isn't the LP of the same name
    got = norm_title(a.album)
    mine = [norm_title(x) for x in (owned or {}).get(artist_key(a.artist), [])]
    return any(got == m or (len(m) >= 4 and got.startswith(m)) for m in mine)


def big_cover(url: str) -> str:
    """iTunes gives .../100x100bb.jpg; the CDN serves other sizes from the same path."""
    return re.sub(r"/\d{2,4}x\d{2,4}(bb|cc)?\.(jpg|png)$", r"/1000x1000bb.\2", url)


def pick(results: list[dict], a: Album) -> Album | None:
    """Choose the original album for this track from iTunes song results. None = nothing better."""
    want_artist, want_track = artist_key(a.artist), norm_title(a.track)
    hint = _key(from_hint(a.track, a.album))
    best = None
    for r in results:
        if r.get("kind") != "song":
            continue
        if norm_title(r.get("trackName", "")) != want_track:
            continue
        if artist_key(r.get("artistName", "")) != want_artist:
            continue
        coll = r.get("collectionName", "")
        if SUSPECT.search(coll) or r.get("trackCount", 0) < MIN_TRACKS:
            continue
        various = artist_key(r.get("collectionArtistName") or r.get("artistName", "")) != want_artist
        hinted = bool(hint) and hint in _key(coll)
        if various and not hinted:
            continue                       # someone else's compilation
        rank = (not hinted, various, r.get("releaseDate", "9999"))
        if best is None or rank < best[0]:
            best = (rank, r)
    if not best:
        return None
    r = best[1]
    return replace(a, album=clean_album(r["collectionName"]), cover_url=big_cover(r.get("artworkUrl100", "")) or a.cover_url)


def search(term: str, limit: int = 50) -> list[dict]:
    q = urllib.parse.urlencode({"term": term, "media": "music", "entity": "song", "limit": limit})
    req = urllib.request.Request(f"{SEARCH_URL}?{q}", headers={"User-Agent": "vinyl-dash/0.1"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r).get("results", [])


def resolve(a: Album, search=None, owned: dict[str, list[str]] | None = None) -> Album:
    """Return `a`, or a corrected copy whose album and cover are the original record's.
    Never raises: on any problem it keeps Shazam's answer."""
    if not looks_off(a) or is_owned(a, owned):
        return a
    search = search or globals()["search"]   # looked up per call, so tests can block the network
    track = re.sub(r"[\(\[][^\)\]]*[\)\]]", "", a.track).strip()
    terms = [f"{a.artist} {track}"]
    if from_hint(a.track, a.album):
        terms.append(f"{from_hint(a.track, a.album)} {track}")
    for term in terms:
        try:
            better = pick(search(term), a)
        except Exception as e:   # offline, rate limited, odd JSON
            log.warning("album check failed (%s); keeping %r", e, a.album)
            return a
        if better:
            log.info("album check: %r -> %r", a.album, better.album)
            return better
    log.info("album check: nothing better than %r", a.album)
    return a
