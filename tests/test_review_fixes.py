"""Failures found in the 2026-12-20 code review: each test fails on the code before the fix."""
import io
import sys
import types

import numpy as np
import pytest
from PIL import Image
from test_autoid import Clock, FakeShazam, Scripted, make, play, raw, shown

from vinyl import app, audio, autoid, ident
from vinyl.album import resolve
from vinyl.autoid import AutoID, Found, agree
from vinyl.detect import NeedleDrop
from vinyl.ident import Album, artist_key
from vinyl.ratelimit import LookupBudget


# ---- crashes ----

def test_pi_display_keeps_root_so_data_stays_writable(monkeypatch):
    seen = {}

    class Matrix:
        def __init__(self, options):
            seen["o"] = options

        def CreateFrameCanvas(self):  # noqa: N802 (hzeller's API)
            return None
    monkeypatch.setitem(sys.modules, "rgbmatrix",
                        types.SimpleNamespace(RGBMatrix=Matrix, RGBMatrixOptions=types.SimpleNamespace))
    from vinyl.display import open_display
    open_display("matrix")
    assert seen["o"].drop_privileges is False


def test_unwritable_budget_file_does_not_stop_the_display(tmp_path):
    (tmp_path / "file").write_text("")
    budget = LookupBudget(tmp_path / "file" / "state.json", max_lookups=2)   # parent is a file: can't save
    a = make(FakeShazam(raw("X"), raw("X")), budget=budget)
    play(a, 2, level=0)
    assert shown(play(a, 30)) == [("X", False)]
    assert budget.wait_secs() > 0                         # still counted in memory


@pytest.mark.parametrize("answer", [
    {"track": {"title": "T", "subtitle": None}},
    {"track": {"title": "T", "subtitle": "A", "sections": [{"metadata": [{"title": "Album", "text": None}]}]}},
    {"track": "surprise"},
    ["not a dict"],
])
def test_odd_shazam_answers_are_not_fatal(answer):
    a = make(Scripted(answer, raw("X"), raw("X")))
    play(a, 2, level=0)
    assert shown(play(a, 45)) == [("X", False)]


def test_failed_clip_save_still_uses_the_answer(tmp_path):
    (tmp_path / "file").write_text("")
    a = make(FakeShazam(raw("X"), raw("X")), record_dir=tmp_path / "file" / "clips")
    play(a, 2, level=0)
    assert shown(play(a, 30)) == [("X", False)]


def test_silent_microphone_raises_instead_of_freezing(monkeypatch):
    class Stream:
        def __init__(self, callback, **kw):
            callback(np.zeros((10, 1), np.float32), 10, None, None)   # one block, then nothing

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass
    monkeypatch.setitem(sys.modules, "sounddevice", types.SimpleNamespace(InputStream=Stream))
    monkeypatch.setattr(audio, "MIC_STALL_SECS", 0.05)
    blocks = audio.MicSource().blocks(10)
    assert len(next(blocks)) == 10
    with pytest.raises(audio.AudioStopped):
        next(blocks)


# ---- wrong covers ----

class Frames:
    def __init__(self):
        self.last = None

    def push(self, im):
        self.last = im

    def close(self):
        pass


def test_missing_cover_shows_placeholder_not_the_old_album():
    class Auto:
        status = ""
        playing = True
        answers = [Found(Album("A", "t", "a", ""), Image.new("RGB", (32, 32), (0, 0, 250)), app.default_palette()),
                   Found(Album("B", "t", "b", ""), None, None)]

        def feed(self, x): pass
        def poll(self): return self.answers.pop(0) if self.answers else None
        def close(self): pass

    class Silence:
        sample_rate = 3000

        def blocks(self, hop):
            for _ in range(3):
                yield np.zeros(hop, np.float32)
    d = Frames()
    app.run(Silence(), d, auto=Auto())
    from vinyl.frame import Style, _cover   # the cover is drawn dimmed so the bars lead
    assert d.last.crop((0, 0, 32, 32)).tobytes() == _cover(app.placeholder_thumb(), Style().cover_brightness).tobytes()


def test_album_without_cover_is_retried_on_the_next_side():
    a = make(FakeShazam(*[raw("X")] * 4))
    good = a.fetch
    a.fetch = lambda al: (_ for _ in ()).throw(OSError("offline"))
    play(a, 2, level=0)
    assert play(a, 30)[0].thumb is None
    a.fetch = good
    play(a, 15, level=0)                                   # flip
    assert play(a, 30)[-1].thumb is not None


def test_old_cover_goes_when_the_new_side_cannot_be_looked_up():
    budget = LookupBudget(None, max_lookups=2, clock=Clock())
    a = make(FakeShazam(raw("X"), raw("X")), budget=budget)
    play(a, 2, level=0)
    play(a, 30)
    assert play(a, 15, level=0) == []                      # quick record change
    assert play(a, 25) == []                               # short wait: could still be side B
    assert shown(play(a, 60)) == [(None, False)]           # then the placeholder, once


def test_non_latin_names_stay_distinct():
    a, b = Album("宇多田ヒカル", "x", "初恋", ""), Album("椎名林檎", "y", "無罪モラトリアム", "")
    assert agree([a, b]) is None and agree([a, a]) is a
    assert a.slug and b.slug and a.slug != b.slug
    assert artist_key("Кино") != artist_key("Аквариум")
    assert artist_key("が") != artist_key("か")
    assert artist_key("Beyoncé") == artist_key("Beyonce")
    assert artist_key("!!!") != artist_key("+/-")
    assert Album("Ed Sheeran", "t", "+", "").slug != Album("Ed Sheeran", "t", "÷", "").slug
    assert len((Album("名" * 300, "t", "名" * 300, "").slug + ".jpg.part").encode()) <= 255


def test_owned_live_album_and_best_of_are_kept():
    hit = {"kind": "song", "trackName": "About a Girl", "artistName": "Nirvana", "collectionName": "Bleach",
           "trackCount": 13, "releaseDate": "1989", "artworkUrl100": "https://x.test/100x100bb.jpg"}
    live = Album("Nirvana", "About a Girl", "MTV Unplugged In New York (Live)", "u")
    find = lambda term: [hit]
    owned = {artist_key("Nirvana"): ["MTV Unplugged in New York", "Bleach"]}
    assert resolve(live, search=find, owned=owned) is live
    assert resolve(live, search=find).album == "Bleach"    # not owned: corrected as before
    single = Album("Nirvana", "About a Girl", "Bleach - Single", "u")
    assert resolve(single, search=find, owned=owned).album == "Bleach"


def test_autoid_passes_owned_albums_to_the_album_check(monkeypatch):
    searched = []
    monkeypatch.setattr("vinyl.album.search", lambda t: searched.append(t) or [])
    a = AutoID(8000, recogniser=object(), owned={"nirvana": ["MTV Unplugged in New York"]})
    live = Album("Nirvana", "t", "MTV Unplugged In New York (Live)", "u")
    assert a.resolve(live) is live and searched == []
    a.close()


def _jpeg():
    b = io.BytesIO()
    Image.effect_noise((200, 200), 60).convert("RGB").save(b, "JPEG")
    return b.getvalue()


@pytest.mark.parametrize("body", [b"<html>error</html>", _jpeg()[:3000]])
def test_bad_download_is_not_cached(tmp_path, monkeypatch, body):
    monkeypatch.setattr(ident.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(body))
    with pytest.raises(OSError):
        ident.download_cover("https://x.test/c.jpg", tmp_path / "c.jpg")
    assert list(tmp_path.iterdir()) == []


def test_damaged_cached_cover_is_downloaded_again(tmp_path, monkeypatch):
    monkeypatch.setattr(autoid, "DATA", tmp_path)
    monkeypatch.setattr(ident.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(_jpeg()))
    al = Album("X", "t", "a", "https://x.test/c.jpg")
    (tmp_path / "covers").mkdir()
    (tmp_path / "covers" / f"{al.slug}.jpg").write_bytes(_jpeg()[:3000])
    assert autoid.fetch_art(al).thumb.size == (32, 32)


# ---- missed records ----

def test_record_is_found_after_the_room_gets_louder_for_good():
    a = make(Scripted({}, {}, {}, {}, raw("X"), raw("X")))
    play(a, 20, level=0.001)                               # room about -63 dBFS
    assert shown(play(a, 120, level=0.004)) == [(None, False)]   # air-con, +12 dB: four misses
    assert a.det.state == "idle"
    assert shown(play(a, 40, level=0.1)) == [("X", False)]


def _feed(d, levels):
    return [e for lv in levels for _ in range(30) if (e := d.update(lv, 1 / 30))]


def test_unidentified_music_is_not_mistaken_for_noise():
    rng = np.random.default_rng(1)
    music = np.clip(-40 + np.cumsum(rng.normal(0, 2, 900)) % 12 - 6, -50, -30)   # 15 min, moving level
    d = NeedleDrop()
    _feed(d, [-60] * 20)
    assert _feed(d, music[:60]) == ["start"]
    d.unidentified = True
    assert _feed(d, music[60:]) == []                      # no repeated starts = no wasted lookups
    assert _feed(d, [-60] * 15) == ["stop"]


def test_steady_level_on_an_identified_side_is_left_alone():
    d = NeedleDrop()
    _feed(d, [-60] * 20)
    assert _feed(d, [-40] * 300) == ["start"] and d.state == "playing"
