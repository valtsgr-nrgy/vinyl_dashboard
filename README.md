# vinyl-dash

An LED strip for your turntable: a 32x32 pixel version of the album cover, and a live visualiser in that
album's colours. Put a record on and it works out what's playing.

![The strip with a made-up cover, title and moving bars](docs/images/demo.gif)

*Simulated LEDs, test audio and a made-up cover.*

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
| `--title-secs 0` | keep the title showing all the time (default: hide after 20 s) |
| `--display gif:out.gif --seconds 15` | record an animated GIF instead of opening the emulator |
| `--brightness 40` | panel brightness, 1–100 (matters on real panels) |
| `vinyl preview covers/ --out sheet.png` | contact sheet: how covers look as 32x32 LEDs |

## Privacy and other services

With `--auto-id`, 10-second clips from your input are sent to Shazam through
[ShazamIO](https://github.com/shazamio/ShazamIO), an **unofficial** client that could stop working at any
time. With a microphone, that includes anything said nearby. Artist and track names are sometimes sent to
Apple's iTunes search. Covers are downloaded for your own display and stay in `data/`, which git ignores.

## Licence

[MIT](LICENSE). On the Pi you install the panel driver,
[rpi-rgb-led-matrix](https://github.com/hzeller/rpi-rgb-led-matrix), separately. It has its own licence,
the GPL v2 or later.

Not affiliated with Petru Design, whose Petru Sync inspired the look.
