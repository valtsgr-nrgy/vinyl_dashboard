"""Turn audio blocks into bar heights (0..1), one value per bar, bass first.

Pipeline per frame:
  rolling window (FFT_SIZE samples) -> Hann window -> power spectrum (positive freqs only)
  -> group bins into log-spaced bands -> dB -> treble tilt -> auto-gain -> attack/decay smoothing
"""
from __future__ import annotations

import numpy as np

FFT_SIZE = 4096          # ~93 ms at 44.1 kHz; ~10.8 Hz per bin so bass bands aren't empty
FMIN, FMAX = 40.0, 16000.0
TILT_DB_PER_OCT = 3.0    # music has less energy up high; tilt so treble bars still move
RANGE_DB = 42.0          # dynamic range shown on the bars below the running peak
GATE_DBFS = -62.0        # below this overall level, treat as silence
PEAK_FALL_DB = 0.08      # how fast auto-gain relaxes per frame (~2.4 dB/s at 30 fps)
ATTACK, DECAY = 0.65, 0.07  # rise: move 65% toward target per frame; fall: max 0.07 per frame


def band_edges(n: int, sr: int, fft_size: int = FFT_SIZE) -> list[tuple[int, int]]:
    """Bin index ranges for n log-spaced bands. Every band gets at least one bin."""
    freqs = np.fft.rfftfreq(fft_size, 1 / sr)
    edges = np.geomspace(FMIN, min(FMAX, sr / 2 * 0.95), n + 1)
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        a = int(np.searchsorted(freqs, lo))
        b = int(np.searchsorted(freqs, hi))
        if b <= a:  # narrow bass band: take the single nearest bin
            a = int(np.argmin(np.abs(freqs - np.sqrt(lo * hi))))
            b = a + 1
        out.append((a, b))
    return out


def band_db(window: np.ndarray, edges: list[tuple[int, int]]) -> np.ndarray:
    """dB power per band for one (mono) window."""
    spec = np.abs(np.fft.rfft(window * np.hanning(len(window)))) ** 2
    p = np.array([spec[a:b].mean() for a, b in edges])
    return 10 * np.log10(p + 1e-12)


class Analyzer:
    def __init__(self, n_bands: int, sample_rate: int, fps: int = 30):
        self.n, self.sr = n_bands, sample_rate
        self.edges = band_edges(n_bands, sample_rate)
        self.buf = np.zeros(FFT_SIZE, np.float32)
        self.levels = np.zeros(n_bands)
        self.peak_db = -30.0
        centres = np.geomspace(FMIN, FMAX, n_bands)
        self.tilt = TILT_DB_PER_OCT * np.log2(centres / centres[0])
        self.fps = fps
        self.rms_dbfs = -120.0

    def push(self, block: np.ndarray) -> np.ndarray:
        """Feed one block of mono samples; returns the smoothed levels for this frame."""
        block = np.asarray(block, np.float32)
        if block.ndim == 2:
            block = block.mean(axis=1)
        k = len(block)
        if k >= FFT_SIZE:
            self.buf[:] = block[-FFT_SIZE:]
        else:
            self.buf = np.roll(self.buf, -k)
            self.buf[-k:] = block
        self.rms_dbfs = 20 * np.log10(np.sqrt(np.mean(block ** 2)) + 1e-9)

        if self.rms_dbfs < GATE_DBFS:
            target = np.zeros(self.n)
        else:
            db = band_db(self.buf, self.edges) + self.tilt
            top = float(db.max())
            # Auto-gain: jump up to new peaks, relax slowly so quiet passages fill out again.
            self.peak_db = top if top > self.peak_db else self.peak_db - PEAK_FALL_DB
            target = np.clip((db - (self.peak_db - RANGE_DB)) / RANGE_DB, 0.0, 1.0)

        up = target > self.levels
        self.levels[up] += (target[up] - self.levels[up]) * ATTACK
        self.levels[~up] = np.maximum(target[~up], self.levels[~up] - DECAY)
        return self.levels.copy()
