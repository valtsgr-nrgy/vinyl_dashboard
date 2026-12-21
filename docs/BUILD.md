# Build guide

> **Not yet built by the author.** The software has been tested on a Mac with its microphone and an
> on-screen emulator. Everything about the Pi and the panels below comes from the makers' documentation
> and has not been tried with this project. If you build one, please [open an issue](https://github.com/valtsgr-nrgy/vinyl_dashboard/issues) with what you find.

## Parts

| Part | Notes |
|---|---|
| Raspberry Pi 4 (2 GB is plenty), its power supply, microSD card | The panel driver also supports the Pi 5, but this project's settings are for the Pi 4. Use 64-bit Raspberry Pi OS Lite |
| Adafruit RGB Matrix Bonnet | Plugs onto the Pi. No soldering for these panels |
| 2 × 64x32 HUB75 LED panels, P2.5 (2.5 mm pitch) | Chained to make 128x32, about 320 × 80 mm. Not NeoPixels |
| 5 V power supply for the panels, 4 A or more | See [Power](#power) |
| USB audio input with line-in, e.g. Behringer UCA202 | The Pi has no audio input |
| 3.5 mm splitter (1 male to 2 female) and a 3.5 mm to RCA cable | Sends the turntable to both the speakers and the Pi |
| A stand or frame | The author's build uses the panels bare, with no diffuser in front |

You also need a turntable with a **line** output. This was designed around an Audio-Technica AT-LP60XBT,
which has a built-in preamp with a PHONO/LINE switch. A turntable with only a phono output needs a
separate phono preamp.

### Power

Adafruit's rule is 0.12 A per column of LEDs with everything white, which is about 15 A for 128 columns.
This project lights far less: the cover's brightness is capped and the bars use every second column.
A 4 A supply should do at `--brightness 40`. Choose 10 A if you want it brighter. Power the panels from
their own supply, not from the Pi.

The square option (below) lights the whole cover, not just bars: at full brightness that averages about
a third of full white, roughly 5 A. Use a 10 A supply for the square, or keep `--brightness` at 40 or below
on a 4 A one.

### Square option: stack the panels

The same two panels can be stacked into a 64x64 square (about 160 × 160 mm) and run with
`vinyl run --panel square`: the cover fills the screen and treble sparkles over it. The driver's `U-mapper`
folds the chain in half, so the wiring is the same as above, but **panel 2 goes under panel 1, rotated
180 degrees** (its arrows point the other way). That also keeps the ribbon between them short. If the
bottom half comes out upside down or swapped, rotate panel 2 or try `U-mapper;Rotate:180` in
`vinyl/display.py`. Untested on real panels so far.

## Wiring

```
turntable (LINE) ── splitter ─┬─ amplifier / powered speakers
                              └─ UCA202 line in ── USB ── Pi

5 V supply ── bonnet (on the Pi) ── ribbon ── panel 1 IN   panel 1 OUT ── ribbon ── panel 2 IN
```

1. Switch everything off and unplug it.
2. Push the bonnet onto the Pi's 40-pin header.
3. Connect the ribbon cable from the bonnet to **IN** on panel 1, then **OUT** on panel 1 to **IN** on
   panel 2. The arrows printed on the panels point from IN to OUT.
4. Connect the panels' power leads to the bonnet's screw terminals: **red to +, black to −**. Check this
   twice, because reversed power can destroy a panel.
5. Set the turntable to **LINE** and connect the audio as above.
6. Plug in the Pi's supply, then the 5 V panel supply into the bonnet.

## Pi setup

### 1. Install the system packages

```bash
sudo apt-get update
sudo apt-get install -y git python3-venv python3-dev cython3 build-essential alsa-utils
```

### 2. Turn off the Pi's own sound

The panels need the same timer. USB audio isn't affected.

```bash
echo "blacklist snd_bcm2835" | sudo tee /etc/modprobe.d/blacklist-rgb-matrix.conf
sudo update-initramfs -u
sudo reboot
```

After the restart, `lsmod | grep snd_bcm2835` should print nothing.

### 3. Install vinyl-dash

```bash
git clone https://github.com/valtsgr-nrgy/vinyl_dashboard.git ~/vinyl-dash
cd ~/vinyl-dash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[id,dev]"
pytest
```

### 4. Install the panel driver

With the same environment active:

```bash
git clone https://github.com/hzeller/rpi-rgb-led-matrix ~/rpi-rgb-led-matrix
pip install ~/rpi-rgb-led-matrix
```

### 5. Test the panels

```bash
python tests/make_test_track.py tests/fixtures/test_track.wav
sudo .venv/bin/vinyl run --source wav:tests/fixtures/test_track.wav --display matrix --brightness 30 -v
```

You should see a small record on the left and moving bars on the right. `sudo` is needed because the
driver controls the panel timing directly.

### 6. Test the audio

```bash
arecord -l
```

The UCA202 usually appears as `CODEC`. Use the name shown in place of `CODEC` below. Put a record on:

```bash
sudo .venv/bin/vinyl run --source alsa:plughw:CARD=CODEC --display matrix --brightness 40 --auto-id -v
```

The level should jump by tens of dB when the needle drops.

### 7. Start it automatically

Edit the folder and sound card name in [`deploy/vinyl-dash.service`](../deploy/vinyl-dash.service), then:

```bash
sudo cp deploy/vinyl-dash.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now vinyl-dash
```

To see its messages: `journalctl -u vinyl-dash -f`

**It runs as root**, including the parts that use the internet, so that it can drive the panels, save
covers and read the sound card. Use a Pi that does only this job.

## Troubleshooting

| Problem | Try |
|---|---|
| Nothing on the panels | Is the 5 V supply in? Is the ribbon in IN, not OUT? |
| Only one panel works | Check the ribbon from panel 1 OUT to panel 2 IN |
| Flicker or stray pixels | Raise `gpio_slowdown` in `vinyl/display.py`. The driver's README also describes a one-wire fix between GPIO 4 and 18; then change `hardware_mapping` to `adafruit-hat-pwm` |
| Scrambled picture | Some panels need other driver settings: see the [driver's README](https://github.com/hzeller/rpi-rgb-led-matrix) |
| `arecord stopped` | Check the name with `arecord -l`, and that nothing else is using the sound card |
| Hum in the speakers | Possibly a ground loop: try an isolator on the cable to the USB audio input |
| Records aren't detected | Run with `--trace levels.csv` and compare `level` with `on` and `off` |

## Sources

- [Panel driver: rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix)
- [Adafruit RGB Matrix Bonnet guide](https://learn.adafruit.com/adafruit-rgb-matrix-bonnet-for-raspberry-pi)
