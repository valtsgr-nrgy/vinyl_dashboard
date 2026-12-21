# vinyl-dash

An LED strip for your turntable: a 32x32 pixel version of the album cover, and a live visualiser in that
album's colours. Put a record on and it works out what's playing.

![One side on the strip: clock, needle drop, cover and title, full-width bars, clock again](docs/images/demo.gif)

*One side on the strip: the clock, a needle drop, the cover and title, bars across the full width, then the
clock again. Simulated LEDs, test audio, a made-up cover and forecast; timings shortened.*

**Status:** works on a laptop with a microphone and an on-screen emulator. The Raspberry Pi and LED panel
code is written but **has not been tested on real hardware**. Contributions from anyone who builds it are
very welcome.

| I want to… | Go to |
|---|---|
| Try it on my laptop, no hardware needed | [Try it](#try-it-on-your-laptop) |
| Build the real thing | [Build guide](docs/BUILD.md): parts, wiring, Pi setup |
| Understand or change the code | [How it works](docs/HOW-IT-WORKS.md) |

## Try it on your laptop

You need Python 3.11 or later, on macOS or Linux.

```bash
git clone https://github.com/valtsgr-nrgy/vinyl_dashboard.git vinyl-dash
cd vinyl-dash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[laptop,id,dev]"
pytest
```

**With a record and your microphone:**

```bash
vinyl run --source mic --auto-id -v
```

**Without a microphone,** using a generated test track and covers:

```bash
python tests/make_test_track.py tests/fixtures/test_track.wav
python tests/make_fixtures.py
vinyl run --source wav:tests/fixtures/test_track.wav --cover tests/fixtures/covers/3_saturated.png --title "Test - Track"
```

The emulator opens at **http://localhost:8888**. Press Ctrl+C to stop. On macOS, allow your terminal to
use the microphone when asked, or later in System Settings → Privacy & Security → Microphone.

The images in this README come from `python tests/make_demo_images.py` (after the two commands above),
which runs the real render loop on the test track with a scripted stand-in for auto-ID.

## Records you own

```bash
cp my-records.example.txt my-records.txt
```

List your records in `my-records.txt`. Their covers appear about 12 s sooner, with half the lookups, and
live albums and best-ofs keep their own cover.

## Automatic mode: detect the record and swap the cover

```bash
vinyl run --source mic --auto-id -v
```

Start it, then put a record on. What happens:

1. **Needle drop:** about 1.5 s of music after silence. A knock or a cough doesn't count.
   If the clip turns out to be mostly room noise, it isn't sent and the wait for a needle drop starts again.
2. It skips 3 s of lead-in, records a 10 s clip and asks Shazam, without pausing the bars.
3. A second clip follows. The cover, colours and title change only when **two clips agree on the
   artist**. One clip on its own can return a confident wrong match. After 4 clips with no agreement,
   it shows the placeholder record (the previous album's cover would be wrong).
4. Gaps between tracks don't trigger a new lookup. About **11 s of silence** ends the side (out of
   any 12 s, up to 2 s of noise such as a knock is allowed), and the next needle drop identifies again.
   Flipping to side B of the same album keeps the cover.
5. When a side ends, the cover stays for another **20 s** (`--idle-secs`) so you can flip the record,
   then the strip goes back to the placeholder.

More on each step: [How it works](docs/HOW-IT-WORKS.md).

## Useful options

| Option | What it does |
|---|---|
| `--panel square` | the same two panels **stacked** into a 64x64 square: the cover fills the screen, treble sparkles over it, title for 4 s (see below) |
| `--title-secs 0` | keep the title showing all the time (default: hide after 20 s on the strip, 4 s on the square) |
| `--layout intro\|split\|full` | `intro` (default): cover and title for 20 s, then bars across the full width. `split`: cover always. `full`: bars only |
| `--mirror` | bars grow up and down from a centre line |
| `--bar-width 2 --bar-gap 1` | bar size in LEDs (default 2 and 1: chunky bars survive a diffuser better) |
| `--gradient oklch\|linear` | `oklch` (default) keeps the colours vivid between the album's two colours |
| `--font pixel\|smooth`, `--no-peaks` | title font; turn off the peak caps |
| `--style classic` | the original look (thin bars, smooth font, cover always shown), to compare |
| `--display gif:out.gif --seconds 15` | record an animated GIF instead of opening the emulator |
| `--brightness 40` | panel brightness, 1–100 (matters on real panels) |
| `vinyl preview covers/ --out sheet.png` | contact sheet: how covers look as 32x32 LEDs |

### Square option (`--panel square`)

<img src="docs/images/demo-square.gif" width="256" alt="The same side on the square: the cover fills the screen and treble sparkles over it">

Stack the two 64x32 panels instead of putting them side by side, and the cover fills a 64x64 screen
(about 16 x 16 cm). The music doesn't draw bars: treble makes random pixels flash to a brighter version
of their own colour (`--overlay sparkle`, the default), or the whole cover brightens with the bass
(`--overlay glow`). Pale and grey parts of a cover react less, so white borders don't flare.

```bash
vinyl run --panel square --source mic --cover cover.jpg --title "Radiohead - Kid A"
vinyl run --panel square --source mic --auto-id          # clock until a record plays, and again after a side
```

| Option | What it does |
|---|---|
| `--overlay sparkle\|glow\|none` | what the music does to the cover |
| `--strength 1.5` | stronger overlay (bare LEDs in a bright room) |
| `--art-brightness 0.7` | the cover's brightness, leaving room for the music to lift it |

On the Pi, the driver folds the two chained panels into a square with hzeller's `U-mapper`: mount the
second panel rotated 180 degrees under the first. If the bottom half comes out upside down or swapped,
flip that panel (or try `U-mapper;Rotate:180` in `display.py`). The emulator just shows one 64x64 panel.

### Idle screen (clock and weather)

![The idle screen on the strip and the square: time, date and a 3-day forecast](docs/images/idle.png)

With `--auto-id`, once a side has ended and the cover has been cleared (`--idle-secs`, default 20 s),
the panel shows the time, the date and, if you give a location, a 3-day forecast (day, icon, high).
The clock gives way once it has heard about 10 s of steady music, so talking or a knock doesn't hide it. The same screen is drawn for the strip and the square.

```bash
vinyl run --source mic --auto-id --weather 51.51,-0.13          # your latitude,longitude
vinyl idle --panel strip --out idle.png                         # draw it once to check (made-up forecast)
vinyl idle --panel square --weather 51.51,-0.13 --out idle.png  # with the real forecast
```

| Option | What it does |
|---|---|
| `--weather LAT,LON` | forecast location; without it the idle screen shows time and date only |
| `--clock 12` | 12-hour time (default 24) |
| `--idle off` | dark instead of the clock |

The forecast comes from [Open-Meteo](https://open-meteo.com) (free, no API key), refreshed every 30 minutes
on a background thread and saved to `data/weather.json`, so the last forecast survives a restart or a
Wi-Fi drop.

## Privacy and other services

With `--auto-id`, 10-second clips from your input are sent to Shazam through
[ShazamIO](https://github.com/shazamio/ShazamIO), an **unofficial** client that could stop working at any
time. With a microphone, that includes anything said nearby. Artist and track names are sometimes sent to
Apple's iTunes search. Covers are downloaded for your own display and stay in `data/`, which git ignores.
With `--weather`, your coordinates (rounded to about 1 km) go to Open-Meteo every 30 minutes.

## Licence

[MIT](LICENSE). On the Pi you install the panel driver,
[rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix), separately. It has its own licence,
the GPL v2 or later.

Not affiliated with Petru Design, whose Petru Sync inspired the look.
