"""Synthesise a 14 s stereo test track: kick + bass + chords + hi-hats, then 2 s of silence.

    python tests/make_test_track.py tests/fixtures/test_track.wav
"""
import sys
import wave

import numpy as np

SR = 44100
BPM = 112
beat = 60 / BPM
dur = 12.0
t = np.arange(int(SR * dur)) / SR
rng = np.random.default_rng(1)
mix = np.zeros_like(t)

# Kick: pitched-down sine thump on every beat (bass bars).
for b in np.arange(0, dur, beat):
    i = int(b * SR); n = int(0.25 * SR); tt = np.arange(n) / SR
    env = np.exp(-tt * 18)
    mix[i:i + n] += 0.9 * env[: len(mix) - i] * np.sin(2 * np.pi * (50 + 90 * np.exp(-tt * 30)) * tt)[: len(mix) - i]

# Bass line: root notes, two beats each.
roots = [55.0, 55.0, 73.4, 65.4, 49.0, 55.0]
for k, b in enumerate(np.arange(0, dur, 2 * beat)):
    i, n = int(b * SR), int(2 * beat * SR)
    seg = t[i:i + n] - b
    f = roots[k % len(roots)]
    mix[i:i + n] += 0.35 * np.exp(-seg * 1.5) * (np.sin(2 * np.pi * f * seg) + 0.4 * np.sin(4 * np.pi * f * seg))

# Chord pad: changes every bar (mid bars), soft attack.
chords = [[261.6, 329.6, 392.0], [220.0, 261.6, 329.6], [174.6, 220.0, 261.6], [196.0, 246.9, 293.7]]
for k, b in enumerate(np.arange(0, dur, 4 * beat)):
    i, n = int(b * SR), int(4 * beat * SR)
    seg = t[i:i + n] - b
    env = np.minimum(seg * 6, 1) * np.exp(-seg * 0.4)
    for f in chords[k % 4]:
        for h, a in ((1, 0.12), (2, 0.05), (3, 0.03), (5, 0.015)):
            mix[i:i + n] += a * env * np.sin(2 * np.pi * f * h * seg)

# Hi-hats: high-passed noise bursts on the off-beats (treble bars).
for b in np.arange(beat / 2, dur, beat):
    i, n = int(b * SR), int(0.06 * SR)
    noise = np.diff(rng.standard_normal(n + 1))          # crude high-pass
    mix[i:i + n] += 0.18 * noise * np.exp(-np.arange(n) / SR * 60)[: len(mix) - i]

mix = np.concatenate([mix / np.abs(mix).max() * 0.8, np.zeros(2 * SR)])
stereo = np.stack([mix, mix * 0.95], 1)
pcm = (stereo * 32767).astype("<i2")
out = sys.argv[1] if len(sys.argv) > 1 else "test_track.wav"
from pathlib import Path
Path(out).parent.mkdir(parents=True, exist_ok=True)
with wave.open(out, "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
print("wrote", out)
