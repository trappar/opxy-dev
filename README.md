# opxy-dev

Developer mod for Open-XY on the OP-XY: screenshots, keys, notes, state and stats over USB, so a mod's whole device test loop runs with no hands.

This first piece is the host command line `opxy-dev`. It drives a running OP-XY OS over its USB MIDI port: pick a track's synth engine, play a note, press keys. It uses messages the stock OS already understands, so it works on any OP-XY that is running its OS (stock 1.2.1 or an Open-XY build) and needs no firmware change. It works with or without XY Forever installed.

## Install

Needs Python 3.11 or later and the OP-XY connected over USB, running its OS (not in file-transfer mode).

```sh
uv tool install git+https://github.com/trappar/opxy-dev     # or: pipx install git+https://github.com/trappar/opxy-dev
```

From a checkout: `uv sync`, then `uv run opxy-dev ...`. Tests: `uv run pytest`.

## Commands

```sh
opxy-dev synth --track 1 --engine organ        # tracks 1-8; organ epiano prism hardsync dissolve axis wavetable simple
opxy-dev note --channel 1 --note 60 [--velocity 100] [--seconds 0.5]
opxy-dev key --key KSeq --key KStep3 [--seconds 0.1]
```

- `synth` sends the stock OS's own SET_SYNTH_ENGINE (te-serial type `0xbe`, payload `[track index, engine number]`).
  Only the stock synth engines are accepted: the OS indexes its engine table without a bound check. The OS applies the
  change a moment after it is acknowledged (usually within a second) and saves it with the project, like a change made by hand.
- `note` sends a plain MIDI note on, waits `--seconds`, then a note off. The OS plays it on the track listening to that channel.
- `key` presses and releases keys by their stock names, in the order given (`KTrack1..4`, `KEncClick1..4`, `KSound1..8`,
  `KSeq`, `KMic`, `KUsb`, `KBar`, `KF3`..`KE5`, `KRec`, `KPlay`, `KStop`, `KLeft`, `KRight`, `KShift`, `KStep1..16`; case
  does not matter and the leading `K` is optional). It switches on the OS's MIDI remote mode (SysEx `F0 00 20 76 21 70 01 F7`),
  sends control change `key + 5` on channel 1 with value 127 and then 0 for each key, and switches remote mode off again so
  notes play afterwards. (The te-serial key message, type `0xbb`, queues the key without waking the OS.)

The stock OS never acknowledges these messages, so every command first pings the OS (te-serial type `5`, answered with type `6`),
sends its messages, and pings again. `RECEIVED` is printed only once the closing ping is answered, which means the OS has
everything that was sent; otherwise the command fails after 3 s. The ping before also proves the link is up (on macOS the first
message after opening a port can be slow or lost).

## Known limits

- Keys: the commands are acknowledged by the OS, but the page a key leads to is not read back over USB; check by ear or by eye.
- Add-ons for screenshots, state and stats are planned in this repository.

## Licence

MIT. The framing and command code is ported from [Open-XY](https://github.com/etcetc000/open-xy) (Copyright Open-XY contributors); see LICENSE.
