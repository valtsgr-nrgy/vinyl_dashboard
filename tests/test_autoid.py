from concurrent.futures import Future

import numpy as np
from PIL import Image

from vinyl import autoid
from vinyl.autoid import AutoID, Found, agree, artist_key
from vinyl.ident import Album
from vinyl.palette import Palette

SR = 8000          # small rate keeps the tests fast; the logic only counts samples
HOP = SR // 10


class InlineExecutor:
    """Runs work immediately on the calling thread, so tests are deterministic."""
    def submit(self, fn, *args):
        f = Future()
        f.set_result(fn(*args))
        return f

    def shutdown(self, **kw):
        pass


def raw(artist, track="t", album="a"):
    return {"track": {"title": track, "subtitle": artist, "key": "1",
                      "images": {"coverart": "https://example.test/c.jpg"},
                      "sections": [{"metadata": [{"title": "Album", "text": album}]}]}}


class FakeShazam:
    def __init__(self, *responses):
        self.responses, self.calls = list(responses), 0

    def recognise(self, wav):
        assert wav[:4] == b"RIFF"
        self.calls += 1
        return self.responses.pop(0) if self.responses else {}


def fake_fetch(album):
    return Found(album, Image.new("RGB", (32, 32), (200, 0, 0)),
                 Palette([], (200, 0, 0), (0, 0, 200), (255, 255, 255)))


def make(shazam, **kw):
    kw.setdefault("resolve", lambda a: a)   # no network in tests
    return AutoID(SR, recogniser=shazam, fetch=fake_fetch, executor=InlineExecutor(), **kw)


def play(a, secs, level=0.1):
    """Feed `secs` of tone (level 0.1 ≈ -23 dBFS) or silence (level 0); collect what poll() returns."""
    n = np.arange(HOP)
    found = []
    for _ in range(round(secs * SR / HOP)):
        a.feed((level * np.sin(2 * np.pi * 440 * n / SR)).astype(np.float32))
        f = a.poll()
        if f:
            found.append(f)
    return found


def test_artist_key_is_loose():
    assert artist_key("The Cranberries") == artist_key("cranberries")
    assert artist_key("Madvillain feat. MF DOOM") == artist_key("Madvillain")
    assert artist_key("Explosions In the Sky") == artist_key("Explosions in The Sky")


def test_agree_needs_two_of_the_same_artist():
    m = lambda art, alb="x": Album(art, "t", alb, "")
    assert agree([m("A")]) is None
    assert agree([m("A"), None, m("B")]) is None
    assert agree([m("A"), m("B"), m("A", "LP")]).album == "LP"
    assert agree([m("A", "LP"), m("A", "")]).album == "LP"   # prefer a match that names the album


def test_two_agreeing_clips_swap_the_cover():
    sh = FakeShazam(raw("Radiohead", "Everything In Its Right Place", "Kid A"),
                    raw("Radiohead", "Idioteque", "Kid A"))
    a = make(sh)
    assert play(a, 2, level=0) == []
    found = play(a, 30)
    assert len(found) == 1 and found[0].album.title_line == "Radiohead - Kid A"
    assert sh.calls == 2                       # stops sending clips once confirmed
    assert a.status.startswith("playing (floor")


def test_wrong_first_match_is_outvoted():
    sh = FakeShazam(raw("Abbynoise", "Momentum"), raw("And So I Watch You From Afar"),
                    raw("And So I Watch You From Afar"))
    a = make(sh)
    play(a, 2, level=0)
    found = play(a, 45)
    assert [f.album.artist for f in found] == ["And So I Watch You From Afar"]
    assert sh.calls == 3


def test_no_agreement_gives_up_and_signals_placeholder():
    sh = FakeShazam(raw("A"), {}, raw("B"), raw("C"), raw("D"))
    a = make(sh, max_clips=4)
    play(a, 2, level=0)
    found = play(a, 60)
    assert [f.album for f in found] == [None]  # once: "unknown record, drop the old cover"
    assert sh.calls == 4


def test_after_unknown_side_the_same_album_is_fetched_again():
    sh = FakeShazam(raw("X", album="L1"), raw("X", album="L1"), {}, {}, {}, {},
                    raw("X", album="L1"), raw("X", album="L1"))
    a = make(sh)
    play(a, 2, level=0)
    assert [f.album.album for f in play(a, 30)] == ["L1"]
    play(a, 14, level=0)
    assert [f.album for f in play(a, 60)] == [None]   # this side failed: placeholder
    play(a, 14, level=0)
    assert [f.album.album for f in play(a, 30)] == ["L1"]   # not "still L1": the strip shows the placeholder


def test_one_lookup_per_side_until_long_silence():
    sh = FakeShazam(raw("X", album="L1"), raw("X", album="L1"), raw("Y", album="L2"), raw("Y", album="L2"))
    a = make(sh)
    play(a, 2, level=0)
    assert len(play(a, 30)) == 1
    play(a, 3, level=0)                        # gap between tracks: same side
    play(a, 30)
    assert sh.calls == 2
    play(a, 14, level=0)                       # side over
    found = play(a, 30)
    assert [f.album.artist for f in found] == ["Y"] and sh.calls == 4


def test_same_album_again_does_not_refetch():
    sh = FakeShazam(*[raw("X", album="L1")] * 4)
    a = make(sh)
    play(a, 2, level=0)
    assert len(play(a, 30)) == 1
    play(a, 14, level=0)
    assert play(a, 30) == []                   # flipped the record: same album, keep it


def test_shazam_error_counts_as_a_miss():
    class Broken:
        def recognise(self, wav):
            raise ConnectionError("offline")
    a = make(Broken(), max_clips=2)
    play(a, 2, level=0)
    assert [f.album for f in play(a, 30)] == [None]   # no crash; counts as unidentified


def test_fetch_art_reuses_downloaded_cover(tmp_path, monkeypatch):
    monkeypatch.setattr(autoid, "DATA", tmp_path)
    (tmp_path / "covers").mkdir()
    alb = Album("X", "t", "L", "https://example.test/c.jpg")
    Image.new("RGB", (300, 300), (30, 120, 200)).save(tmp_path / "covers" / f"{alb.slug}.jpg")
    monkeypatch.setattr(autoid, "download_cover", lambda *a: (_ for _ in ()).throw(AssertionError("no network")))
    f = autoid.fetch_art(alb)
    assert f.thumb.size == (32, 32) and f.palette is not None


class HeldExecutor(InlineExecutor):
    """Lookups stay unfinished until release(): simulates a slow or rate-limited Shazam."""
    def __init__(self):
        self.held = []

    def submit(self, fn, *args):
        f = Future()
        self.held.append((f, fn, args))
        return f

    def release(self):
        for f, fn, args in self.held:
            if not f.done():
                f.set_result(fn(*args))


def test_only_one_lookup_in_flight():
    sh = FakeShazam(raw("X"), raw("X"))
    ex = HeldExecutor()
    a = AutoID(SR, recogniser=sh, fetch=fake_fetch, executor=ex, resolve=lambda a: a)
    play(a, 2, level=0)
    play(a, 60)                                # Shazam "hangs" for a whole minute
    assert len(ex.held) == 1                   # no queue of clips behind the slow one
    ex.release()
    play(a, 0.2)
    assert len(play(a, 15)) == 0 and len(ex.held) == 2   # next clip only after the answer came back
    ex.release()                               # clip 2 agrees -> fetch is submitted (held too)
    play(a, 0.2)
    ex.release()
    assert len(play(a, 0.2)) == 1


def test_album_check_runs_before_fetch_and_flips_stay_put():
    from dataclasses import replace
    best_of = raw("The Cranberries", "Dreams", "Stars: The Best Of The Cranberries 1992-2002")
    sh = FakeShazam(*[best_of] * 4)
    fix = lambda al: replace(al, album="Everybody Else Is Doing It, So Why Can't We?")
    a = make(sh, resolve=fix)
    play(a, 2, level=0)
    found = play(a, 30)
    assert [f.album.album for f in found] == ["Everybody Else Is Doing It, So Why Can't We?"]
    play(a, 14, level=0)                       # flip the record: Shazam says "best of" again
    assert play(a, 30) == []                   # recognised as the album already showing, no refetch


def test_render_loop_shows_placeholder_when_side_unidentified():
    from vinyl import app

    class Src:
        sample_rate = SR
        def blocks(self, hop):
            n = np.arange(hop)
            while True:
                yield (0.1 * np.sin(2 * np.pi * 440 * n / SR)).astype(np.float32)

    class Disp:
        def __init__(self):
            self.frames = []
        def push(self, img):
            self.frames.append(img.copy())
        def close(self):
            pass

    class Unknown:                              # first poll says "couldn't identify"
        def __init__(self):
            self.sent = False
        def feed(self, block):
            pass
        def poll(self):
            if not self.sent:
                self.sent = True
                return Found(None, None, None)
        def close(self):
            pass
        status = "playing"
        playing = True

    cover_img = Image.new("RGB", (300, 300), (20, 160, 60))
    import tempfile, os
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "c.png")
        cover_img.save(path)
        disp = Disp()
        app.run(Src(), disp, path, "Old - Record", 20, 0.5, Unknown())
    thumb = disp.frames[-1].crop((0, 0, 32, 32))
    from vinyl.frame import Style, _cover   # the cover is drawn dimmed so the bars lead
    assert thumb.tobytes() == _cover(app.placeholder_thumb(), Style().cover_brightness).tobytes()


def test_rate_limit_pauses_lookups_and_does_not_use_up_clips():
    from vinyl.ident import RateLimited

    class Limited:
        def __init__(self):
            self.calls = 0
        def recognise(self, wav):
            self.calls += 1
            if self.calls == 2:
                raise RateLimited("429")
            return raw("X", album="L1")

    sh = Limited()
    a = make(sh, max_clips=2, cooldown_secs=60)
    play(a, 2, level=0)
    found = play(a, 30)                        # clip 1 ok, clip 2 refused -> cooldown
    assert [(f.album.album, f.tentative) for f in found] == [("L1", True)]   # shown, marked unconfirmed
    assert sh.calls == 2 and "cooldown" in a.status
    assert play(a, 25) == []                   # still cooling down: no lookups
    assert sh.calls == 2
    found = play(a, 50)                        # after 60 s: the refused clip is retried, 2 agree
    assert [(f.album.album, f.tentative) for f in found] == [("L1", False)] and sh.calls == 3


def test_status_shows_floor_and_thresholds():
    a = make(FakeShazam())
    play(a, 3, level=0.001)                    # quiet room, about -63 dBFS
    assert a.status.startswith("waiting for music (floor -6")


# ---- 2026-12-12: lookup budget, owned records, record/replay ----

class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def test_budget_blocks_lookups_and_a_restart_respects_it(tmp_path):
    from vinyl.ratelimit import LookupBudget
    clock, path = Clock(), tmp_path / "shazam_state.json"
    sh = FakeShazam(raw("X"), raw("Y"), raw("Z"), raw("W"))
    a = make(sh, budget=LookupBudget(path, max_lookups=2, window_secs=600, clock=clock))
    play(a, 2, level=0)
    play(a, 60)                                # would send 4 clips; budget allows 2
    assert sh.calls == 2
    assert "budget 2/10 min" in a.status

    sh2 = FakeShazam(raw("X"), raw("X"))       # restart: fresh AutoID, same state file
    b = make(sh2, budget=LookupBudget(path, max_lookups=2, window_secs=600, clock=clock))
    play(b, 2, level=0)
    play(b, 30)
    assert sh2.calls == 0                      # still over budget
    clock.t += 601
    found = play(b, 30)
    assert sh2.calls == 2 and [f.album.artist for f in found] == ["X"]


def test_rate_limit_is_persisted(tmp_path):
    from vinyl.ident import RateLimited
    from vinyl.ratelimit import LookupBudget

    class Limited:
        calls = 0
        def recognise(self, wav):
            self.calls += 1
            raise RateLimited("429")
    clock, path = Clock(), tmp_path / "shazam_state.json"
    a = make(Limited(), budget=LookupBudget(path, cooldown_secs=180, clock=clock))
    play(a, 2, level=0)
    play(a, 15)
    assert LookupBudget(path, clock=clock).wait_secs() > 170   # a restart would wait too


def test_owned_artist_needs_only_one_clip():
    sh = FakeShazam(raw("Radiohead", "Everything In Its Right Place", "Kid A"), raw("Radiohead"))
    a = make(sh, owned={artist_key("Radiohead"): ["Kid A"]})
    play(a, 2, level=0)
    found = play(a, 30)
    assert [f.album.artist for f in found] == ["Radiohead"]
    assert sh.calls == 1                       # half the lookups, ~12 s sooner


def test_unowned_wrong_match_still_needs_a_second_clip():
    sh = FakeShazam(raw("Abbynoise"), raw("And So I Watch You From Afar"))
    a = make(sh, owned={artist_key("And So I Watch You From Afar"): []})
    play(a, 2, level=0)
    found = play(a, 30)
    assert [f.album.artist for f in found] == ["And So I Watch You From Afar"]
    assert sh.calls == 2                       # Abbynoise alone was not trusted


def test_record_then_replay_without_network(tmp_path):
    from vinyl.ident import ReplayRecogniser
    sh = FakeShazam(raw("X", album="L1"), raw("X", album="L1"))
    a = make(sh, record_dir=tmp_path / "clips")
    play(a, 2, level=0)
    play(a, 30)
    assert len(list((tmp_path / "clips").glob("*.wav"))) == 2
    assert len(list((tmp_path / "clips").glob("*.json"))) == 2

    b = make(ReplayRecogniser(tmp_path / "clips"))
    play(b, 2, level=0)
    found = play(b, 30)
    assert [f.album.album for f in found] == ["L1"]


# ---- 2026-12-20: right match hidden behind a 429 (Manchester Orchestra run) ----

class Scripted:
    """Answers in order; "429" raises RateLimited."""
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def recognise(self, wav):
        from vinyl.ident import RateLimited
        self.calls += 1
        r = self.answers.pop(0) if self.answers else {}
        if r == "429":
            raise RateLimited("429")
        return r


def shown(found):
    return [(f.album and f.album.artist, f.tentative) for f in found]


def test_single_match_is_shown_when_429_blocks_the_second_clip():
    a = make(Scripted({}, {}, raw("Manchester Orchestra"), "429", raw("Manchester Orchestra")), cooldown_secs=60)
    play(a, 2, level=0)
    assert shown(play(a, 60)) == [("Manchester Orchestra", True)]
    assert "unconfirmed" in a.status
    assert shown(play(a, 70)) == [("Manchester Orchestra", False)]


def test_wrong_tentative_match_is_replaced_or_dropped():
    a = make(Scripted(raw("TTNG"), "429", raw("ASIWYFA"), raw("ASIWYFA")), cooldown_secs=30)
    play(a, 2, level=0)
    assert shown(play(a, 90)) == [("TTNG", True), ("ASIWYFA", False)]

    a = make(Scripted(raw("TTNG"), "429", {}, {}, {}), cooldown_secs=30)
    play(a, 2, level=0)
    assert shown(play(a, 110)) == [("TTNG", True), (None, False)]   # gave up: placeholder


def test_conflicting_matches_are_not_shown_while_blocked():
    a = make(Scripted(raw("A"), raw("B"), "429"), cooldown_secs=60)
    play(a, 2, level=0)
    assert play(a, 60) == []


def test_room_noise_clip_is_not_sent():
    sh = Scripted(raw("X"), raw("X"))
    a = make(sh)
    play(a, 5, level=0.001)                    # room, about -63 dBFS
    play(a, 2, level=0.1)                      # knocks look like a needle drop...
    play(a, 8, level=0.001)
    play(a, 6, level=0.1)                      # ...then the music really starts
    assert sh.calls == 0                       # the mostly-noise clip was thrown away
    assert shown(play(a, 30)) == [("X", False)] and sh.calls == 2


def test_lookups_are_at_least_12_s_apart():
    times = []
    sh = Scripted(raw("A"), raw("B"), raw("C"), raw("D"))
    a = make(sh)
    send = sh.recognise
    sh.recognise = lambda wav: times.append(a.t) or send(wav)
    play(a, 2, level=0)
    play(a, 60)
    assert len(times) == 4 and min(np.diff(times)) >= 12 - 1e-6


# ---- 2026-12-20: cover stayed up while "waiting for music" ----

def test_cover_clears_after_the_side_ends_then_shows_again():
    sh = Scripted(*[raw("X", album="L1")] * 4)
    a = make(sh, idle_secs=20)
    play(a, 2, level=0)
    assert shown(play(a, 30)) == [("X", False)]
    assert play(a, 25, level=0) == []          # ~11 s to call the side over + flip time: still showing
    assert shown(play(a, 10, level=0)) == [(None, False)]
    assert play(a, 60, level=0) == []          # cleared once, not repeatedly
    assert shown(play(a, 30)) == [("X", False)]    # same record again: shown again


def test_false_needle_drop_does_not_keep_the_old_cover():
    a = make(Scripted(*[raw("X", album="L1")] * 2), idle_secs=20)
    play(a, 2, level=0)
    play(a, 30)
    assert play(a, 15, level=0) == []          # side over, inside the flip time
    assert play(a, 2) == []                    # knocks: looks like a needle drop
    assert shown(play(a, 15, level=0)) == [(None, False)]   # quiet again: cleared without a second wait
