import numpy as np
import pytest

from vinyl import spectrum
from vinyl.frame import N_BARS

SR = 44100
HOP = SR // 30


def tone(freq, seconds=0.5, amp=0.5, stereo=False):
    t = np.arange(int(SR * seconds)) / SR
    x = (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    return np.stack([x, x], 1) if stereo else x


def run(an, signal):
    lv = None
    for i in range(0, len(signal) - HOP + 1, HOP):
        lv = an.push(signal[i:i + HOP])
    return lv


def expected_band(freq):
    edges = np.geomspace(spectrum.FMIN, spectrum.FMAX, N_BARS + 1)
    return int(np.searchsorted(edges, freq) - 1)


@pytest.mark.parametrize("freq", [60, 250, 1000, 4000, 12000])
def test_pure_tone_peaks_in_right_bar(freq):
    an = spectrum.Analyzer(N_BARS, SR)
    lv = run(an, tone(freq))
    assert abs(int(np.argmax(lv)) - expected_band(freq)) <= 1


def test_stereo_same_as_mono():
    a = run(spectrum.Analyzer(N_BARS, SR), tone(500))
    b = run(spectrum.Analyzer(N_BARS, SR), tone(500, stereo=True))
    assert np.allclose(a, b, atol=1e-5)


def test_no_mirroring_high_bars_quiet_for_bass():
    lv = run(spectrum.Analyzer(N_BARS, SR), tone(80))
    assert lv[-10:].max() < 0.2  # a bass tone must not light the treble end


def test_silence_decays_to_zero():
    an = spectrum.Analyzer(N_BARS, SR)
    run(an, tone(1000))
    lv = run(an, np.zeros(SR, np.float32))
    assert lv.max() == 0


def test_every_band_has_bins():
    for a, b in spectrum.band_edges(N_BARS, SR):
        assert b > a
