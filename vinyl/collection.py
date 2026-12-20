"""Records you own, from a plain text file (default: my-records.txt in the project folder).

    # one record per line: "Artist - Album" (album optional), lines starting with # are ignored
    boygenius - the record
    The Cranberries - Everybody Else Is Doing It, So Why Can't We?
    Madvillain

Used by auto-ID: if the first clip's artist is one you own, one clip is enough to switch the cover.
Matches by artists you don't own (the 2026-12-12 test returned Abbynoise and TTNG for an
And So I Watch You From Afar record) still need a second agreeing clip.
Later this could be filled from your Discogs collection instead of by hand.
"""
from __future__ import annotations

from pathlib import Path

from .ident import artist_key


def load(path: Path | str = "my-records.txt") -> dict[str, list[str]]:
    """{artist_key: [album, ...]}. Missing file = empty collection."""
    p = Path(path)
    owned: dict[str, list[str]] = {}
    if not p.exists():
        return owned
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        artist, _, album = line.partition(" - ")
        key = artist_key(artist)
        if key:
            owned.setdefault(key, [])
            if album.strip():
                owned[key].append(album.strip())
    return owned
