# opxy-dev

Developer mod for Open-XY on the OP-XY: screenshots, keys, notes, state and stats over USB, so a mod's whole device test loop runs with no hands.

It has two parts:

- the host command line `opxy-dev`, which drives a running OP-XY OS over its USB MIDI port: pick a track's synth engine,
  play a note, press keys, take a screenshot, read the OS's state;
- the dev mod itself, an [Open-XY extension](https://github.com/etcetc000/open-xy/blob/staging/docs/extensions.md) in
  [`extension/`](extension), which answers the computer's requests on the device. `screenshot` and `state` need it, and
  `key` needs it or stock's developer marker (below); `synth` and `note` use messages the stock OS already understands,
  so they work on any OP-XY running its OS (stock 1.2.1 or an Open-XY build).

The dev mod builds on what the stock OS already has for its developers rather than redoing it: `key` uses stock's MIDI
remote mode, and `state --patches` stock's patch dump. The dev mod only switches them on without stock's developer
marker, and reads the UI state stock has no message for. It is written for stock OS 1.2.1 and names its addresses
(`extension/stock.hpp`).

Everything works with or without XY Forever installed.

## Install

Needs Python 3.11 or later and the OP-XY connected over USB, running its OS (not in file-transfer mode).

```sh
uv tool install git+https://github.com/trappar/opxy-dev     # or: pipx install git+https://github.com/trappar/opxy-dev
```

From a checkout: `uv sync`, then `uv run opxy-dev ...`. Tests: `uv run pytest`.

## Put the dev mod in your build

Build your firmware with Open-XY, adding the extension beside your machine (Open-XY's
[build guide](https://github.com/etcetc000/open-xy/blob/staging/docs/build.md)):

```sh
python sdk.py build --machine ../mymachine --extension ../opxy-dev/extension --stock-os "STOCK" --out ../builds/mine-001
```

`python sdk.py test --extension ../opxy-dev/extension` runs its host tests. The dev mod is an SDK 2.x extension and
uses the experimental `host_message` event (`"experimental": ["hostMessage"]` in `extension.json`). Until that event is
in Open-XY's own `staging`, build with the
[`pr/host-message`](https://github.com/trappar/open-xy/tree/pr/host-message) branch of trappar/open-xy.

Every command works with Open-XY's standard memory and with its experimental full memory (`--memory full`), which moves
the stock OS: the dev mod checks where the OS is before the first request that needs it (`extension/place.hpp`). In a
build that puts it anywhere else, the dev mod answers only `screenshot`: `state` and `pattern` fail, and `key` needs
`op1.dev`, as without the dev mod. `OPEN_XY=../open-xy uv run pytest` also compares the dev mod's addresses with that
Open-XY's full memory layout.

## Commands

```sh
opxy-dev synth --track 1 --engine organ        # tracks 1-8; organ epiano prism hardsync dissolve axis wavetable simple
opxy-dev note --channel 1 --note 60 [--velocity 100] [--seconds 0.5]
opxy-dev key --key KSeq --key KStep3 [--key KShift+KSound7] [--seconds 0.1]
opxy-dev screenshot shot.png                    # needs the dev mod in the build
opxy-dev state [--patches]                      # needs the dev mod in the build
opxy-dev pattern --track 1 [--pattern 2]         # needs the dev mod in the build
```

- `screenshot` saves what the OP-XY's screen shows as a 480 x 222 PNG, whatever page is up (stock or a mod's). It takes
  about a quarter of a second. The dev mod reads the frame the OS finished drawing last; audio and the UI keep running
  while it is read. Each request (te-serial type `0xd0`, payload: the first pixel as a little-endian `u32`) is answered
  with that index, the width and height (`u16` each) and up to 120 RGB565 pixels, row by row from the top left; the host
  keeps 16 requests in flight and asks again for any answer that is late. On a build without the dev mod the OS answers
  the echo but not the request, and it fails within 1.5 s.

- `synth` sends the stock OS's own SET_SYNTH_ENGINE (te-serial type `0xbe`, payload `[track index, engine number]`).
  Only the stock synth engines are accepted: the OS indexes its engine table without a bound check. The OS applies the
  change a moment after it is acknowledged (usually within a second) and saves it with the project, like a change made by hand.
- `note` sends a plain MIDI note on, waits `--seconds`, then a note off. The OS plays it on the track listening to that channel.
- `key` presses and releases keys by their stock names, in the order given (`KHelp`, `KTempo`, `KSynth`, `KDrum`,
  `KTape`, `KMixer`, `KTrack1..4`, `KEncClick1..4`, `KSound1..8`, `KSeq`, `KMic`, `KUsb`, `KBar`, `KF3`..`KE5`, `KRec`,
  `KPlay`, `KStop`, `KLeft`, `KRight`, `KShift`, `KStep1..16`; case does not matter and the leading `K` is optional). On
  the OP-XY, `KSynth` and `KDrum` open the instrument and auxiliary tracks, `KSound1..8` are the track keys and
  `KEncClick1` confirms a list. Keys held together are joined with `+`: `KShift+KSound7` holds Shift, presses and
  releases the key, then releases Shift (after `KDrum`, that opens FX I's effect list). It switches on the OS's MIDI
  remote mode for the USB port, sends control change `key + 5` on channel 1 with value 127 and then 0 for each key (the
  key's number in the stock key enum, `KHelp` 0 to `KStep16` 71), and switches remote mode off again so notes play
  afterwards. (The te-serial key message, type `0xbb`, queues the key without waking the OS.) Remote mode is the stock
  OS's own: in it the OS takes a port's MIDI as keys and knobs (control changes 1-4 turn the encoders). The dev mod
  switches it (request type `0xd1`, payload `[1|0]`, answered with the number of ports switched). Without the dev mod,
  `key` sends stock's own SysEx for it (`F0 00 20 76 21 70 01 F7`), which the OS honours only with its developer marker:
  an empty file `op1.dev` at the top of the OP-XY's storage, read once at start-up. The marker also shows a developer
  readout in the screen's bottom-left corner (frame times and voices) and makes the OS send the computer a track's patch
  with each switch; the dev mod needs none of that.

- `state` prints what the OS shows and plays as JSON, read from the objects stock's own UI reads:

  ```json
  {
    "project": "unnamed",
    "track": 15,
    "screen": {"id": 9, "name": "list", "page": null, "page_name": null},
    "shift": false,
    "voices": {"playing": 0, "limit": 24},
    "transport": "playing",
    "pattern": "850fe278",
    "list": {"entries": ["chorus", "delay", "dist", "lofi", "phaser", "reverb"], "selected": 2, "entry": "dist"},
    "tracks": [
      {"track": 1, "engine": {"id": 18, "name": "prism"}, "player": {"type": 2, "name": "arpeggio"},
       "values": [1094713344, 0, 0, 0, 0, 0, 0, 0]},
      {"track": 2, "engine": {"id": 6, "name": "organ"}, "player": {"type": 2, "name": "arpeggio"},
       "values": [871170048, 1159004160, 1769144320, 200933376, 0, 0, 0, 0]},
      ...
      {"track": 9, "values": [2147483647, 0, 0, 0, 0, 0, 0, 0]},
      ...
      {"track": 15, "effect": {"id": 14, "name": "dist"}, "values": [131072000, 2147418112, 1073741824, 2147418112, 0, 0, 0, 0]},
      {"track": 16, "effect": {"id": 5, "name": "reverb"}, "values": [1503238554, 0, 644245094, 2147483647, 0, 0, 0, 0]}
    ],
    "fx": {"I": {"id": 14, "name": "dist"}, "II": {"id": 5, "name": "reverb"}}
  }
  ```

  Tracks count from 1 as the OP-XY shows them (9-16 are the auxiliary tracks; FX I and FX II are 15 and 16), and so do
  pages (M1-M4; on tracks 1-8: engine, envelope, filter, LFO). `screen` is the controller on screen, named when it is
  known. `list` is the list stock's browser shows (FX I's effect list, for one), with the highlighted entry, else
  `null`. `values` are the eight words stock keeps for the track's page controls (Q31: 2147483647 is the top of a
  control's range). `voices` is what the developer readout shows as `v n/m`. `track`, `transport` and `pattern` come from the
  context event the SDK sends the dev mod with each change: `"playing"` or `"stopped"`, and the address of the pattern
  the context's track plays, as a hex token that changes when the pattern does (both `null` until the first event).
  Auxiliary tracks 9-14 have no engine or player of their own here. `--patches` adds each instrument track's `patch`: the JSON stock's own patch dump sends
  (what op1.dev's SysEx 0x71 asks for); it takes about half a second a track. The dev mod answers request type `0xd2` in
  parts: `[0, 0]` the summary, `[1, track]` one track, `[2, first]` the list's names from `first`, `[3, track]` the
  patch (stock sends it in SysEx `F0 00 20 76 21 72` parts).

- `pattern` selects a track's pattern in the current scene, through the same stock function the OS calls when it adds
  a pattern and selects it, so it works while the sequencer plays. Without `--pattern` it only reads. It prints the
  selected pattern and how many the track has, as JSON (`{"track": 1, "pattern": 2, "patterns": 5}`), and fails when
  the track has no such pattern. Request type `0xd3`, payload `[track 0-15, pattern 0-based or 0xff to read]`,
  answered with `[track, 1 selected or 0, the selected pattern, the track's pattern count]`.

The stock OS never acknowledges these messages, so every command first sends the OS an echo (te-serial type `1`,
answered with type `2` and the same payload), sends its messages, and sends an echo again. `RECEIVED` is printed only
once the closing echo is answered, which means the OS has everything that was sent; otherwise the command fails after 3
s. The echo before also proves the link is up. On macOS the first message after opening a port can be lost, and an
answer meant for the previous command can arrive in the next one, so each echo carries its own token and is sent again
with a new one every half second until one is answered.

## Known limits

- `screenshot` reads the screen in parts, so an animation that moves while it is read (about a quarter of a second)
  can show parts of two frames.
- On macOS, python-rtmidi sometimes aborts while creating its MIDI client (CoreMIDI error -304) when commands start in
  quick succession; run the command again.

## Licence

MIT. The framing and command code is ported from [Open-XY](https://github.com/etcetc000/open-xy) (Copyright Open-XY contributors); see LICENSE.
