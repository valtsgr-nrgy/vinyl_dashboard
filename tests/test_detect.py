import numpy as np

from vinyl.detect import DetectorConfig, NeedleDrop

DT = 1 / 30
QUIET, MUSIC = -63.0, -40.0


def feed(d, dbfs, secs):
    """Feed a constant level; return [(time_into_this_segment, event), ...]."""
    out = []
    for i in range(round(secs / DT)):
        e = d.update(dbfs, DT)
        if e:
            out.append((round((i + 1) * DT, 2), e))
    return out


def test_needle_drop_after_start_secs():
    d = NeedleDrop()
    assert feed(d, QUIET, 5) == []
    ev = feed(d, MUSIC, 5)
    assert len(ev) == 1 and ev[0][1] == "start"
    assert 1.5 <= ev[0][0] <= 2.2          # start_secs plus a little smoothing lag
    assert d.state == "playing"


def test_short_bump_is_not_a_needle_drop():
    d = NeedleDrop()
    feed(d, QUIET, 3)
    assert feed(d, MUSIC, 0.8) == []       # a knock or a cough
    assert feed(d, QUIET, 5) == []
    assert d.state == "idle"


def test_gap_between_tracks_does_not_end_the_side():
    d = NeedleDrop()
    feed(d, QUIET, 2)
    feed(d, MUSIC, 30)
    assert feed(d, QUIET, 4) == []         # typical 2-4 s track gap
    assert feed(d, MUSIC, 30) == []        # no second "start"
    assert d.state == "playing"


def test_long_silence_ends_side_and_next_drop_fires_again():
    d = NeedleDrop()
    feed(d, QUIET, 2)
    feed(d, MUSIC, 20)
    ev = feed(d, QUIET, 15)
    assert [e for _, e in ev] == ["stop"] and 10 <= ev[0][0] <= 12.5
    ev = feed(d, MUSIC, 5)
    assert [e for _, e in ev] == ["start"]


def test_hysteresis_level_between_thresholds_keeps_state():
    d = NeedleDrop(DetectorConfig(adaptive=False, on_dbfs=-52, off_dbfs=-58))
    feed(d, QUIET, 2)
    feed(d, MUSIC, 5)
    assert feed(d, -55.0, 30) == []        # quiet passage: below "on" but above "off"
    assert d.state == "playing"


# ---- adaptive floor: levels shaped like the 2026-12-12 laptop runs ----

def noisy(d, mean, secs, spread=2.0, seed=0):
    """Feed a fluctuating level (room noise or music), like real per-block readings."""
    rng = np.random.default_rng(seed)
    out = []
    for i in range(round(secs / DT)):
        e = d.update(float(mean + rng.normal(0, spread)), DT)
        if e:
            out.append((round((i + 1) * DT, 2), e))
    return out


def test_noisy_room_learns_floor_and_still_ends_the_side():
    d = NeedleDrop()                                   # 2nd run: room about -56, music about -50
    assert noisy(d, -56, 20, seed=1) == []             # no false start from the room itself
    assert -58 < d.floor < -54
    assert [e for _, e in noisy(d, -48, 30, 3, seed=2)] == ["start"]
    ev = noisy(d, -56, 16, seed=3)                     # pause: back to room level
    assert [e for _, e in ev] == ["stop"] and ev[0][0] < 14
    # The fixed thresholds (-52/-58) never ended this side: the room sits above -58.
    f = NeedleDrop(DetectorConfig(adaptive=False))
    noisy(f, -56, 5, seed=1); noisy(f, -48, 30, 3, seed=2)
    assert noisy(f, -56, 30, seed=3) == []


def test_quiet_room_and_pi_line_in():
    d = NeedleDrop()
    noisy(d, -63, 10, seed=4)                          # 1st run: quiet room
    assert -65 < d.floor < -61
    d = NeedleDrop()
    noisy(d, -85, 30, 1, seed=5)                       # Pi line-in, needle up: near silence
    assert d.floor < -80
    assert [e for _, e in noisy(d, -30, 5, 4, seed=6)] == ["start"]
    assert [e for _, e in noisy(d, -85, 14, 1, seed=7)] == ["stop"]


def test_knock_during_the_gap_does_not_restart_it():
    d = NeedleDrop()
    noisy(d, -60, 5, seed=8)
    noisy(d, -40, 20, seed=9)
    ev = noisy(d, -60, 6, seed=10) + feed(d, -26, 0.4) + noisy(d, -60, 8, seed=11)  # bump at 6 s
    assert [e for _, e in ev] == ["stop"]
    assert d.state == "idle"


def test_quiet_music_with_dips_keeps_playing():
    d = NeedleDrop()
    noisy(d, -60, 5, seed=12)
    noisy(d, -45, 10, seed=13)
    for k in range(20):                                # 60 s: 2 s just above "off", 1 s at room level
        assert noisy(d, -54, 2, 1, seed=100 + k) == []
        assert noisy(d, -60, 1, 1, seed=200 + k) == []
    assert d.state == "playing"


def test_music_already_playing_at_launch():
    d = NeedleDrop()
    ev = noisy(d, -40, 5, seed=14)
    assert [e for _, e in ev] == ["start"]            # floor capped, so the music still counts
    assert d.floor < -52                              # starts capped at -55, drifts a little in 1.5 s


def test_floor_does_not_creep_up_during_music():
    d = NeedleDrop()
    noisy(d, -60, 5, seed=15)
    noisy(d, -40, 300, seed=16)                       # a whole side
    assert d.floor < -58


# ---- 2026-12-12 fixes: floor ratchet and music-relative "quiet" ----

def test_brief_quiet_dip_mid_side_does_not_drag_the_floor_down():
    d = NeedleDrop()
    noisy(d, -56, 10, seed=20)                         # room
    noisy(d, -45, 30, seed=21)                         # music
    noisy(d, -66, 3, 1, seed=22)                       # 3 s lull: gap between tracks + air-con off
    noisy(d, -45, 20, seed=23)
    assert d.floor > -57.5                             # old code: ~-62, so the room never read as quiet
    ev = noisy(d, -56, 16, seed=24)                    # music stops, room as before
    assert [e for _, e in ev] == ["stop"]


def test_room_louder_after_music_stops_still_ends_the_side():
    d = NeedleDrop()
    noisy(d, -56, 10, seed=25)                         # quiet room
    noisy(d, -35, 30, 3, seed=26)                      # music, like the laptop runs (-38..-31)
    assert d.music is not None and -37 < d.music < -33
    ev = noisy(d, -51, 16, seed=27)                    # music off, people chatting: 5 dB above the floor
    assert [e for _, e in ev] == ["stop"]              # old code: "off" = floor + 3, never quiet


def test_quiet_passage_inside_loud_music_keeps_playing():
    d = NeedleDrop()
    noisy(d, -60, 5, seed=28)
    noisy(d, -32, 40, 3, seed=29)                      # loud
    assert noisy(d, -44, 25, 2, seed=30) == []         # 12 dB quieter passage: still music
    assert d.state == "playing"


def test_sustained_quieter_room_mid_side_is_followed():
    d = NeedleDrop()
    noisy(d, -50, 10, seed=31)                         # noisy room, e.g. a fan
    noisy(d, -38, 20, seed=32)
    noisy(d, -62, 8, 1, seed=33)                       # long quiet: fan off and the side ended
    assert d.floor < -55                               # sustained, so the floor followed it down
