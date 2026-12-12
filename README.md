# opxy-dev

Developer mod for Open-XY on the OP-XY: screenshots, keys, notes, state and stats over USB, so a mod's whole device test loop runs with no hands.

It has two parts:

- the host command line `opxy-dev`, which drives a running OP-XY OS over its USB MIDI port: pick a track's synth engine,
  play a note, press keys, take a screenshot;
- the dev mod itself, an [Open-XY extension](https://github.com/etcetc000/open-xy/blob/staging/docs/extensions.md) in
  [`extension/`](extension), which answers the computer's requests on the device. Only `screenshot` needs it: `synth`,
  `note` and `key` use messages the stock OS already understands, so they work on any OP-XY running its OS (stock 1.2.1
  or an Open-XY build).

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

`python sdk.py test --extension ../opxy-dev/extension` runs its host tests. It needs an Open-XY SDK with the
`host_message` event: [trappar/open-xy](https://github.com/trappar/open-xy) `staging` until it reaches upstream.

## Commands

```sh
opxy-dev synth --track 1 --engine organ        # tracks 1-8; organ epiano prism hardsync dissolve axis wavetable simple
opxy-dev note --channel 1 --note 60 [--velocity 100] [--seconds 0.5]
opxy-dev key --key KSeq --key KStep3 [--seconds 0.1]
opxy-dev screenshot shot.png                    # needs the dev mod in the build
```

- `screenshot` saves what the OP-XY's screen shows as a 480 x 216 PNG, whatever page is up (stock or a mod's). It takes
  about a quarter of a second. The dev mod reads the frame the OS finished drawing last; audio and the UI keep running
  while it is read. Each request (te-serial type `0xd0`, payload: the first pixel as a little-endian `u32`) is answered
  with that index, the width and height (`u16` each) and up to 120 RGB565 pixels, row by row from the top left; the host
  keeps 16 requests in flight and asks again for any answer that is late. On a build without the dev mod the OS answers
  the ping but not the request, and it fails within 1.5 s.

- `synth` sends the stock OS's own SET_SYNTH_ENGINE (te-serial type `0xbe`, payload `[track index, engine number]`).
  Only the stock synth engines are accepted: the OS indexes its engine table without a bound check. The OS applies the
  change a moment after it is acknowledged (usually within a second) and saves it with the project, like a change made by hand.
- `note` sends a plain MIDI note on, waits `--seconds`, then a note off. The OS plays it on the track listening to that channel.
- `key` presses and releases keys by their stock names, in the order given (`KHelp`, `KTempo`, `KSynth`, `KDrum`,
  `KTape`, `KMixer`, `KTrack1..4`, `KEncClick1..4`, `KSound1..8`, `KSeq`, `KMic`, `KUsb`, `KBar`, `KF3`..`KE5`, `KRec`,
  `KPlay`, `KStop`, `KLeft`, `KRight`, `KShift`, `KStep1..16`; case does not matter and the leading `K` is optional). On
  the OP-XY, `KSynth` and `KDrum` open the instrument and auxiliary tracks, `KSound1..8` are the track keys and
  `KEncClick1` confirms a list. It switches on the OS's MIDI remote mode (SysEx `F0 00 20 76 21 70 01 F7`), sends
  control change `key + 5` on channel 1 with value 127 and then 0 for each key (the key's number in the stock key enum,
  `KHelp` 0 to `KStep16` 71), and switches remote mode off again so notes play afterwards. (The te-serial key message,
  type `0xbb`, queues the key without waking the OS.)

  **`key` needs the OS's developer marker:** an empty file `op1.dev` at the top of the OP-XY's storage, next to
  `os.ldr` (copy it over MTP, or `xyf-host put op1.dev /yaffs2/op1.dev` with XY Forever). The OS reads it once at start-up
  and honours remote mode only when it is there; without it the key messages reach the current track as plain MIDI
  control changes and no key is pressed. The marker also shows a small developer readout in the bottom-left corner of
  the screen, which screenshots include. Delete the file to turn it off.

The stock OS never acknowledges these messages, so every command first pings the OS (te-serial type `5`, answered with type `6`),
sends its messages, and pings again. `RECEIVED` is printed only once the closing ping is answered, which means the OS has
everything that was sent; otherwise the command fails after 3 s. The ping before also proves the link is up (on macOS the first
message after opening a port can be slow or lost).

## Known limits

- `screenshot` reads the screen in parts, so an animation that moves while it is read (about a quarter of a second)
  can show parts of two frames.
- On macOS, python-rtmidi sometimes aborts while creating its MIDI client (CoreMIDI error -304) when commands start in
  quick succession; run the command again.
- Add-ons for state and stats are planned in this repository.

## Licence

MIT. The framing and command code is ported from [Open-XY](https://github.com/etcetc000/open-xy) (Copyright Open-XY contributors); see LICENSE.
