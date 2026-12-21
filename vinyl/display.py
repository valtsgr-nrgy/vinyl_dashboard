"""Where frames go.

    emulator   RGBMatrixEmulator in your browser (laptop; `pip install RGBMatrixEmulator`)
    panel      strip (128x32, side by side) or square (64x64, the same two panels stacked)
    matrix     real HUB75 panels via hzeller's rgbmatrix (Pi only)
    gif:<path> record a simulated-LED animated GIF (headless testing, sharing)

`emulator` and `matrix` share the same API on purpose: code tested in the emulator runs on the Pi.
"""
from __future__ import annotations

from PIL import Image

from .frame import H, W


PANELS = {"strip": (128, 32), "square": (64, 64)}


def matrix_options(o, module: str, brightness: int, panel: str = "strip"):
    """Fill an RGBMatrixOptions. Both layouts are the same two 64x32 panels on one chain:
    strip = side by side (128x32); square = stacked, folded with hzeller's U-mapper (64x64).
    For the U-mapper the second panel is mounted rotated 180 degrees (its arrows point the other way),
    which also keeps the ribbon between the panels short. If the bottom half shows upside down or
    swapped, try pixel_mapper_config = "U-mapper;Rotate:180" or flip that panel."""
    o.rows, o.cols, o.chain_length, o.parallel = 32, 64, 2, 1   # two 64x32 panels chained
    if panel == "square":
        if module == "rgbmatrix":
            o.pixel_mapper_config = "U-mapper"
        else:   # the emulator has no real wiring to fold: just show a 64x64 panel
            o.rows, o.cols, o.chain_length = 64, 64, 1
    o.brightness = brightness
    return o


class _RGBMatrixDisplay:
    def __init__(self, module: str, brightness: int, panel: str = "strip"):
        mod = __import__(module, fromlist=["RGBMatrix", "RGBMatrixOptions"])
        o = matrix_options(mod.RGBMatrixOptions(), module, brightness, panel)
        if module == "rgbmatrix":
            o.hardware_mapping = "adafruit-hat"   # Adafruit bonnet; "adafruit-hat-pwm" after the jumper mod
            o.gpio_slowdown = 4                   # Pi 4 is too fast for most panels without this
            # The driver needs root. By default it then switches to the "daemon" user, which can't write
            # data/ in your home folder or open the sound card, so stay root.
            o.drop_privileges = False
        self.matrix = mod.RGBMatrix(options=o)
        self.canvas = self.matrix.CreateFrameCanvas()

    def push(self, img: Image.Image) -> None:
        self.canvas.SetImage(img.convert("RGB"))
        self.canvas = self.matrix.SwapOnVSync(self.canvas)   # double-buffered: no tearing

    def close(self) -> None:
        self.matrix.Clear()


class GifDisplay:
    def __init__(self, path: str, every: int = 2, scale: int = 4):
        self.path, self.every, self.scale = path, every, scale
        self.frames: list[Image.Image] = []
        self.n = 0

    def push(self, img: Image.Image) -> None:
        if self.n % self.every == 0:
            self.frames.append(img.copy())
        self.n += 1

    def close(self) -> None:
        from .preview import simulate
        sim = [simulate(f, diffused=False, scale=self.scale) for f in self.frames]
        sim[0].save(self.path, save_all=True, append_images=sim[1:],
                    duration=round(1000 * self.every / 30), loop=0)


def open_display(spec: str, brightness: int = 60, panel: str = "strip"):
    if panel not in PANELS:
        raise SystemExit(f"unknown panel '{panel}' (use strip or square)")
    kind, _, arg = spec.partition(":")
    if kind == "emulator":
        return _RGBMatrixDisplay("RGBMatrixEmulator", brightness, panel)
    if kind == "matrix":
        return _RGBMatrixDisplay("rgbmatrix", brightness, panel)
    if kind == "gif":
        return GifDisplay(arg or "vinyl.gif")
    raise SystemExit(f"unknown display '{spec}' (use emulator, matrix, gif:<file>)")


assert (W, H) == (128, 32)
