"""Audio sources. Each yields mono float32 blocks in -1..1, one block per video frame.

    wav:<path>     a file, paced in real time (laptop testing; loops by default)
    mic[:<device>] laptop microphone via sounddevice (needs `pip install sounddevice`)
    alsa:<device>  the Pi + UCA202 via `arecord` (no Python audio library needed)
"""
from __future__ import annotations

import queue
import subprocess
import time
import wave
from collections.abc import Iterator
from typing import Protocol

import numpy as np

SAMPLE_RATE = 44100
MIC_START_SECS = 15.0   # wait this long for the first block (macOS may be asking for permission)
MIC_STALL_SECS = 3.0    # ...and this long between blocks after that


class AudioStopped(RuntimeError):
    """The input stopped delivering audio (unplugged, taken by another app, no permission)."""


class Source(Protocol):
    sample_rate: int

    def blocks(self, hop: int) -> Iterator[np.ndarray]: ...


def to_mono(x: np.ndarray) -> np.ndarray:
    """Average the channels. (Treating interleaved L/R as one signal is a classic bug.)"""
    return x.mean(axis=1) if x.ndim == 2 else x


def pcm16_to_float(raw: bytes, channels: int) -> np.ndarray:
    a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    return a.reshape(-1, channels) if channels > 1 else a


class WavSource:
    def __init__(self, path: str, loop: bool = True, realtime: bool = True):
        with wave.open(path, "rb") as w:
            if w.getsampwidth() != 2:
                raise ValueError("WAV must be 16-bit PCM")
            self.sample_rate = w.getframerate()
            self._data = to_mono(pcm16_to_float(w.readframes(w.getnframes()), w.getnchannels()))
        self.loop, self.realtime = loop, realtime

    def blocks(self, hop: int) -> Iterator[np.ndarray]:
        t0, n, pos = time.monotonic(), 0, 0
        while True:
            if pos + hop > len(self._data):
                if not self.loop:
                    return
                pos = 0
            yield self._data[pos: pos + hop]
            pos += hop
            n += 1
            if self.realtime:  # sleep until this block "should" have arrived
                delay = t0 + n * hop / self.sample_rate - time.monotonic()
                if delay > 0:
                    time.sleep(delay)


class MicSource:
    """Laptop microphone. sounddevice calls us from its own thread; we hand blocks over via a queue."""

    def __init__(self, device: str | int | None = None, sample_rate: int = SAMPLE_RATE):
        import sounddevice as sd  # optional dependency, laptop only
        self._sd, self.device, self.sample_rate = sd, device, sample_rate

    def blocks(self, hop: int) -> Iterator[np.ndarray]:
        q: queue.Queue[np.ndarray] = queue.Queue(maxsize=32)

        def cb(indata, frames, t, status):  # runs on the audio thread: do as little as possible
            try:
                q.put_nowait(to_mono(indata.copy()))
            except queue.Full:
                pass  # renderer fell behind; dropping a block is better than stalling audio

        with self._sd.InputStream(device=self.device, channels=1, samplerate=self.sample_rate,
                                  blocksize=hop, dtype="float32", callback=cb):
            wait = MIC_START_SECS
            while True:
                try:
                    block = q.get(timeout=wait)
                except queue.Empty:
                    raise AudioStopped(f"no audio from the microphone for {wait:.0f} s: is it still "
                                       "connected, and allowed in your privacy settings?") from None
                wait = MIC_STALL_SECS
                yield block


class ArecordSource:
    """Raspberry Pi capture from the UCA202 using ALSA's arecord (stereo 16-bit)."""

    def __init__(self, device: str = "hw:1,0", sample_rate: int = SAMPLE_RATE):
        self.device, self.sample_rate = device, sample_rate

    def blocks(self, hop: int) -> Iterator[np.ndarray]:
        cmd = ["arecord", "-q", "-D", self.device, "-f", "S16_LE", "-c", "2",
               "-r", str(self.sample_rate), "-t", "raw"]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE) as p:
            need = hop * 2 * 2  # samples x channels x bytes
            while True:
                raw = p.stdout.read(need)
                if len(raw) < need:
                    raise AudioStopped(f"arecord stopped (device {self.device})")
                yield to_mono(pcm16_to_float(raw, 2))


def open_source(spec: str) -> Source:
    kind, _, arg = spec.partition(":")
    if kind == "wav":
        return WavSource(arg)
    if kind == "mic":
        return MicSource(int(arg) if arg.isdigit() else (arg or None))
    if kind == "alsa":
        return ArecordSource(arg or "hw:1,0")
    raise SystemExit(f"unknown source '{spec}' (use wav:<file>, mic[:<device>], alsa:<device>)")
