# tape

Tape deck TUI for band members: capture ideas without opening a DAW.

Songs → immutable takes. Hit `r` to record, `Enter` to play, and never overwrite an existing take.

![tape library with songs, takes, waveform, and numbered points](docs/library.svg)

## Install

```bash
cd ~/dev/tape
uv sync
```

Tests need the development extra:

```bash
uv sync --extra dev
```

## Run

```bash
uv run tape
```

Isolated storage (useful to try things without touching real takes):

```bash
TAPE_DIR=/tmp/tape-qa uv run tape
```

No hardware (synthetic backend, useful for demos and tests):

```bash
TAPE_AUDIO=fake uv run tape
```

## Keys

| Key | Action |
|---|---|
| `↑` `↓` | move selection |
| `Enter` | play / stop |
| `←` `→` | seek ±5 s |
| `Shift+←` `Shift+→` | seek ±30 s |
| `r` | record |
| `a` | analyze (peak / mean) |
| `n` | take label / song title |
| `d` | delete (with confirmation) |
| `o` | open folder |
| `e` | export a song (or the selected take) as a `.zip` |
| `i` | open the file picker and import a `.zip` |
| `c` | choose audio interface |
| `s` | filter |
| `1` `2` … `9` | set / move a point at the playhead |
| `0` | clear all points on the take |
| `f` | open regions (point pairs) and loop |
| `q` | quit |
| `esc` | close modal / clear filter / discard recording |

Recording screen:

| Key | Action |
|---|---|
| `space` | stop and save |
| `esc` | discard (asks for confirmation after 5 s) |
| `m` | toggle the click |
| `[` `]` | decrease / increase 1 BPM |

## Recording

`r` opens the new recording form:

- **Song**: pick an existing one or `＋ New song` and type the title.
- **Label**: optional (`doom riff`, `intro`, …).
- **Click**: optional. When enabled, **BPM** (quarter note), **time signature**
  (`4/4`, `3/4`, `2/4`, `6/8`, `4/8`, `12/8`), and **count-in** (`0`–`3` bars) appear.
- **Count-in**: with the click on, it plays one or more bars before recording
  starts. The count-in is not recorded.

Click, BPM, time signature, and count-in are saved as defaults for next time.
The click goes to the audio interface and is **never written to the take**.

If no interface is available, `r` is disabled (gray) and the status bar explains
how to configure one with `c`.

## Regions and loop

Mark up to nine points per take with `1`–`9` while listening; `0` clears them.
Press `f` to list every point pair, give regions names, and loop them.

![regions modal with named point pairs and durations](docs/regions.svg)

In the regions modal: `↑` `↓` choose, `enter` loops that region, `n` names it
(e.g. “Intro”), and `esc` closes. Names are saved per take and shown as
`Intro (1→2)`. `enter` in the library stops the loop.

## Sharing songs and takes

`e` exports the selected song (all its takes) or just the selected take to a
`.zip`. `i` opens a file picker (starting in the last used folder,
`~/Downloads`, or `exports/`) and merges imported takes into the song with the
same slug; if it does not exist, the song is created. In the picker: `↑↓` to
move, `enter` to open a folder or import the `.zip`, `esc` to close.

The bundle contains `manifest.json`, `song.json`, and `takes/take-NNN.{wav,json}`,
so it can be inspected or unpacked without tape. Region names, points, labels,
and metadata travel with each take.

- If an imported take already exists (same audio), it is skipped: re-importing
  the same bundle never duplicates anything.
- If its ID is taken by different audio, the take is renumbered to the next free
  ID and internal `loop_of` references are remapped.
- Audio is not compressed (PCM WAV gains nothing from deflate) and there is no
  server or bucket: the `.zip` is the transport.

## Storage

Default `~/Music/tape`:

```
~/Music/tape/
└─ takes/
   └─ obelisco/
      ├─ song.json
      ├─ take-001.wav
      ├─ take-001.json
      └─ take-002.wav
```

- Takes are immutable: `r` always creates the next ID.
- `take-001`, `take-002`… are never renumbered.
- Deleting `002` leaves `001, 003`; the next one is `004`.
- Song slugs and file names never change.
- Each take stores duration, sample rate, channels, bit depth, peak/mean dB,
  device, points (`flags`, up to 9 per take), and region names (`regions`, e.g.
  `"1→2": "Intro"`).
- Orphan `.tmp.wav` files from interrupted recordings are cleaned up at startup.

## Config

`~/.config/tape/config.toml` (Linux), or the `platformdirs` equivalent on
macOS/Windows.

```toml
[audio]
device = "BlackBox"      # substring match; empty = system default
backend = "real"         # "fake" for tests/demos
samplerate = 44100
channels = 2
bit_depth = 24

[storage]
dir = "~/Music/tape"

[recording]
max_seconds = 0          # 0 = no limit

[ui]
theme = "textual-dark"   # can also be changed with Ctrl+P → Change theme

[metronome]
enabled = false          # start the click automatically when recording
bpm = 120.0              # quarter note
beats = 4                # numerator
beat_unit = 4            # denominator (4 = quarter, 8 = eighth)
count_in = 1             # count-in bars (only with the click on)
```

Notes:

- Playback uses the same interface you record with when it has outputs;
  otherwise it falls back to the system default device.
- Click BPM is always the quarter note. In `4/8` at 90 BPM the click sounds every
  eighth (0.333 s) and accents every 4.
- The Textual theme is persisted in `[ui] theme`.
- Count-in only applies when the click is on; it never enters the WAV.

Environment overrides:

- `TAPE_DIR`
- `TAPE_DEVICE`
- `TAPE_AUDIO=fake`
- `TAPE_CONFIG`

## Tests

```bash
uv run pytest
```

Coverage includes models, storage, config, fake audio, analysis, metronome, and
the TUI through `Textual Pilot` (record, cancel, delete, filter, rename,
configure, create songs, click, device errors, regions, and transfer).

## Status

v1: library, playback with seek and region loops, points (1–9) per take,
recording with live level, analysis, labels, deletion, audio interface config,
filtering, song creation from the form, metronome with BPM/time signature and
count-in, persistent theme, playback through the interface, region names, and
song/take export/import as `.zip`.

v2: overdub (record on top of a looping region), tags, waveform zoom.

See [`SPEC.md`](SPEC.md) for user stories, acceptance criteria, and the data model.
