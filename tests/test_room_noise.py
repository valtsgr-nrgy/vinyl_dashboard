"""False needle drops in a quiet room: levels from the 2026-12-21 laptop run, with no record playing."""
import numpy as np
from test_autoid import HOP, SR, FakeShazam, make, play, raw

# One block level (dBFS) per second, t = 1..108 s: a room around -67 with talking and knocks.
ROOM = [-63.5, -69.5, -67.3, -68.6, -68.9, -65.9, -69.6, -67.1, -68.4, -68.6, -68.3, -67.7, -70.4, -70.3, -69.9,
        -67.9, -69.7, -70.9, -61.0, -69.1, -67.2, -69.4, -67.0, -57.8, -56.8, -66.5, -59.7, -65.2, -68.9, -66.8,
        -67.8, -65.5, -67.9, -61.8, -46.3, -66.1, -68.1, -68.3, -69.4, -63.6, -66.5, -65.2, -61.7, -66.3, -36.9,
        -69.4, -68.6, -63.4, -66.8, -65.9, -67.7, -67.4, -70.4, -69.5, -68.8, -70.2, -63.3, -35.3, -32.2, -65.7,
        -68.2, -65.3, -64.9, -65.8, -66.2, -67.4, -66.2, -64.8, -66.3, -65.1, -65.4, -67.9, -67.1, -67.3, -67.3,
        -67.3, -66.8, -65.6, -66.1, -65.3, -67.8, -65.3, -66.8, -66.0, -66.6, -65.3, -66.7, -66.0, -64.9, -56.2,
        -38.1, -63.1, -55.5, -42.7, -44.4, -62.0, -60.4, -60.8, -65.4, -64.7, -65.9, -54.1, -65.8, -66.7, -64.7,
        -62.1, -60.0, -66.1]


def replay(a, levels):
    """Feed one level per second (interpolated) as a tone. Returns [(t, detector state, a.playing)] per block."""
    out = []
    n = np.arange(HOP)
    tone = np.sqrt(2) * np.sin(2 * np.pi * 440 * n / SR)
    for t in np.arange(0, len(levels) - 1, HOP / SR):
        db = np.interp(t, np.arange(len(levels)), levels)
        a.feed((10 ** (db / 20) * tone).astype(np.float32))
        a.poll()
        out.append((t + 1, a.det.state, a.playing))
    return out


def test_talking_in_a_quiet_room_keeps_the_clock_up():
    a = make(FakeShazam())
    out = replay(a, ROOM)
    assert any(state == "playing" for _, state, _ in out)     # the detector still reacts to the bursts...
    assert not any(playing for _, _, playing in out)          # ...but the clock never gives way


def test_false_start_ends_after_one_clip_without_a_lookup():
    sh = FakeShazam()
    a = make(sh)
    out = replay(a, ROOM[:85])                                # the first burst (t = 24-25 s)
    start = next(t for t, state, _ in out if state == "playing")
    end = next(t for t, state, _ in out if t > start and state == "idle")
    assert end - start < 15                                   # was 60 s
    assert sh.calls == 0                                      # was 1 or more: room sound sent to Shazam


def test_real_record_takes_over_and_is_identified():
    a = make(FakeShazam(raw("X"), raw("X")))
    play(a, 20, level=0.0006)                                 # the same quiet room, about -67 dBFS
    play(a, 8, level=0.03)
    assert a.det.state == "playing" and not a.playing         # not sure yet: clock still up
    play(a, 5, level=0.03)
    assert a.playing                                          # a full 10 s of music: record view
    play(a, 20, level=0.03)
    assert a.confirmed
    play(a, 15, level=0.0006)
    assert not a.playing and a.det.state == "idle"


def test_record_takes_over_while_lookups_are_paused():
    sh = FakeShazam(raw("X"))
    a = make(sh)
    a._cool_until = 1e9                                       # Shazam cooldown: no clips are recorded
    play(a, 5, level=0.0006)
    play(a, 15, level=0.03)
    assert a.playing and sh.calls == 0


def test_quiet_spell_after_a_match_does_not_end_the_side():
    a = make(FakeShazam(raw("X"), raw("X")))
    play(a, 20, level=0.0006)
    play(a, 16, level=0.03)                                   # first clip matched
    assert len(a.matches) == 1
    play(a, 4, level=0.0006)                                  # gap between tracks
    play(a, 20, level=0.03)
    assert a.confirmed and a.det.state == "playing"


def test_off_follows_the_rooms_usual_level_but_stays_under_on():
    from vinyl.detect import NeedleDrop
    rng = np.random.default_rng(3)
    d = NeedleDrop()
    for lv in np.repeat(rng.choice([-70.0, -66.0, -66.0], 60), 30):    # quiet moments well below the usual level
        d.update(float(lv), 1 / 30)
    assert d.floor + 3 < d.off <= d.on - 1
