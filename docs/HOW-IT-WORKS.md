# How it works

```
audio ─┬─ spectrum.py ── bar heights ──────────────┐
       │                                           ├─ frame.py ── display.py ── panels or emulator
       └─ detect.py ── needle drop ── autoid.py ───┘
                                        └─ background thread: Shazam, album check, cover, colours
```

`app.py` runs the loop at 30 frames a second, paced by the audio. Nothing slow may run in it: lookups,
downloads and image work happen on `autoid.py`'s background thread, and a failure there must never stop
the display.

| File | Job |
|---|---|
| `app.py`, `cli.py` | the render loop and the `vinyl` command. The loop hands each frame to a renderer (`StripRenderer` or `SquareRenderer`); `IdleScreen` cross-fades to the clock when nothing is playing |
| `audio.py` | audio in: WAV file, laptop microphone, or `arecord` on the Pi |
| `spectrum.py` | sound to bar heights (43 at full width; narrower layouts resample) |
| `detect.py` | needle-drop and end-of-side detection, from levels alone |
| `autoid.py` | clips, lookups and deciding when a match can be trusted |
| `ident.py` | Shazam client, cover download, and the `vinyl identify` test |
| `album.py` | swaps a best-of or single for the original album |
| `ratelimit.py` | lookup budget, remembered across restarts |
| `collection.py` | reads `my-records.txt` |
| `cover.py`, `palette.py` | cover to 32x32 thumbnail and LED-friendly colours |
| `frame.py` | draws one 128x32 frame from a `Style` (layout, bar size, gradient, font, peak caps). Pure, so it's easy to test |
| `colour.py` | OKLCH gradients: the colour between two album colours stays vivid instead of going grey |
| `pixelfont.py` | a hand-drawn 5x7 uppercase font that stays crisp on LEDs |
| `idle.py` | the idle screen: time, date and 3-day forecast for the strip or the square. Pure |
| `weather.py` | Open-Meteo forecast on a background thread every 30 min, cached in `data/weather.json` |
| `square.py` | the stacked 64x64 look: cover full screen, treble sparkle or bass glow, title that fades. Pure, like `frame.py` |
| `display.py` | emulator, real panels or GIF; strip (128x32) or square (64x64, U-mapper) |
| `preview.py` | the `vinyl preview` contact sheet |

![Made-up covers as they would look on the strip](images/covers.png)

## Identifying a record

**Album check:** Shazam often names a best-of, a single or a live album instead of the record you're
playing (for example The Cranberries' "Dreams" coming back as *Stars: The Best Of*). When the album
looks like one of those, vinyl-dash looks the track up in Apple's public iTunes catalogue search and
uses the earliest full studio album by that artist containing the track, with its cover. If nothing
better turns up, it keeps Shazam's answer. `vinyl identify` uses the same check. If you own a live album or
best-of, list it with its album name in `my-records.txt` and it's left alone.

Expect about 25–30 s from needle drop to the new cover. `-v` shows the state every second, with the
levels it's using: `waiting for music (floor -56, on -50, off -53)`, `identifying…`, `playing`.

**It learns the room.** For the first second it measures the noise floor, then keeps tracking it
whenever nothing is playing (a low percentile of the last 45 s, so a passing car doesn't move it).
Music = floor + 6 dB. Silence = floor + 3 dB, or the room's median level + 4 dB if that's higher (always
below the music level). While a record plays, silence also means "15 dB below this
side's typical level", so a room that got louder after the music stopped (people chatting) still counts
as silence, while a quiet passage in the music doesn't. During music the floor only drops if the room
stays quieter for 5 s or more. So it copes with a noisy room on the laptop mic and with the near-silent
line-in on the Pi without any settings.

**False starts.** A burst of talking can look like a needle drop. Two checks catch it: the clock stays up until
90% of the last 10 s was above the music level, and a clip that is mostly room noise ends the side at once
without a lookup, unless Shazam already recognised something on it.

If the room gets louder for good (air conditioning) and that's mistaken for a record, it gives up after 4 clips,
then learns the new level after about a minute of steady noise.
To force fixed levels instead: `--on-dbfs -52` (silence is then 6 dB lower). `--gap-secs 12` sets the
side-over window.

**A `?` after the title** means one clip matched but Shazam is refusing the second (see below). The
album is probably right but unconfirmed: the next clips confirm it, replace it, or go back to the
placeholder. Add the artist to `my-records.txt` and one clip is enough.

**Shazam rate limits.** Shazam is used through an unofficial client and starts refusing (HTTP 429)
after a handful of lookups in a few minutes. Normal listening uses 1–4 lookups per side, far below
that; back-to-back testing can hit it. Two protections, both **remembered across restarts** in
`data/shazam_state.json`:
- a budget of **6 lookups per 10 minutes** (`--max-lookups`, `--budget-mins`): when it's used up, the
  status shows `Shazam budget 6/10 min: next lookup in 3:12` and clips wait;
- on a 429, lookups pause for 3 minutes (`--cooldown-mins`), and the refused clip doesn't count towards the 4.

**Records you own: faster, fewer lookups.** List them in `my-records.txt`, one per line,
`Artist - Album` (the album is optional). When the first clip names an artist on that list, one clip is
enough: the cover changes ~12 s sooner and it uses half the lookups. Matches by artists you don't own
still need a second agreeing clip (that's what catches confident wrong matches).

**Developing without spending lookups.** `--record-clips` saves every clip and Shazam's answer in
`data/clips/`. Later, `--replay data/clips` answers from those recordings instead of calling Shazam.

**Tuning detection.** `--trace levels.csv` writes one row per second: level, floor, on/off thresholds,
the side's music level, and state. Run it for a side (needle drop → music → lift the arm) to tune the
thresholds on real numbers.

## Test Shazam on your records (hit-rate check)

```bash
vinyl identify
```

For each record: type what's on (for the log), play it near the mic, and wait about 10 s.
It prints the match, downloads the cover, opens a preview of how the strip would look, and asks
whether it got it right. Type `q` to finish and see the hit rate. Everything is saved in `data/`:
`identify_log.csv` (results), `covers/` (downloaded art), `identify/` (previews).

Tip: start a few seconds into a track, not in the lead-in groove, and try a couple of obscure pressings.

## Ideas for later

- Calendar on the idle screen (next event, as a second page or only when one is close)
- Night dimming on a schedule
- Brightness by time of day
- Filling `my-records.txt` from a Discogs collection
- Wider bars, if the diffuser blurs them together
