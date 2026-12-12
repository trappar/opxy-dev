"""Drive a running stock OP-XY OS over its USB MIDI port: pick a track's synth engine, play notes, press keys,
and (with the dev mod in the build) take a screenshot.

Copyright (c) 2026 Open-XY contributors, MIT (see LICENSE); ported from Open-XY tooling/os_control.py.

    opxy-dev synth --track 1 --engine organ
    opxy-dev note --channel 1 --note 60 [--velocity 100] [--seconds 0.5]
    opxy-dev key --key KSeq [--key KPlay ...] [--seconds 0.1]
    opxy-dev screenshot shot.png   (screen.py)

Requires python-rtmidi (a dependency of this package).

synth sends the stock 1.2.1 OS's own te-serial message SET_SYNTH_ENGINE (type 0xbe, payload [track index,
engine number]) on route 0x21, the route Open-XY's tools/benchmark.py verified, in Ferret's SysEx framing
(F0 00 20 76 21 66, COBS, CRC-8, 7-bit packing; the codec is tools/benchmark.py's). The OS's MIDI command handler
reads the type at frame byte 2 and passes the two payload bytes on unchecked: the engine number indexes the
OS's engine table without a bound, so only the stock synth engines below are ever sent. Each message carries a
new sequence number. note sends plain MIDI note on, then note off, on one channel; the OS plays it on the track
listening to that channel. Nothing here writes files; an engine change is project state, which the OS saves
like a change made by hand.

The OS never acknowledges these messages and keeps no state per sequence number. Its te-serial receiver hands frames
to the MIDI command handler in arrival order, the ping (type 5) included, and answers a ping with type 6 on route
0x12. So each command starts and ends with a ping and waits for each answer: the first proves the link is up before
anything that matters is sent, the last that everything sent before it has reached the handler. On macOS the first
message after opening a port took up to 0.45 s to arrive or was lost when ports were opened in quick succession, and
closing the port right after sending lost changes. The OS applies an engine change on its own worker after that,
usually within a second (no reply on USB says when).
"""
import argparse
import itertools
import re
import time

from .framing import HEAD, cobs, crc, pack, uncobs, unpack

ROUTE = 0x21  # The stock MIDI command handler's route (tools/benchmark.py VERIFIED_BENCHMARK_ROUTE)
SET_SYNTH_ENGINE = 0xbe
REMOTE = HEAD[:5] + b'\x70'  # SysEx F0 00 20 76 21 70 [1|0] F7: the OS's MIDI remote mode on or off
# The OS honours it only when it started with its developer marker, the file op1.dev at the top of its storage
# (/yaffs2/op1.dev): the GUI's start-up sets the flag (8c0b8634) that the remote-mode SysEx handler (8d576ee6) checks.
# Without the marker the control changes below reach the track as plain MIDI instead.
KEY_CC_OFFSET = 5  # In remote mode, control change number n >= 5 is key n - 5: value 127 presses, 0 releases
PING, PING_REPLY, REPLY_ROUTE = 5, 6, 0x12  # The OS answers on the reverse route
REPLY_SECONDS = 3.0  # Bound on waiting for the ping's answer
# The stock 1.2.1 synth engines and the numbers its start-up registers them under (also tooling/benchmark.py
# STOCK). Sample, drum and MIDI engines (sampler 2, drum 3, drumline 4, midi 29, multisampler 30) are left out.
SYNTH_ENGINES = {'organ': 6, 'epiano': 7, 'prism': 18, 'hardsync': 19, 'dissolve': 20, 'axis': 22,
                 'wavetable': 31, 'simple': 32}
# The stock 1.2.1 key enum, as its name table (0x840acac8) lists it and the UI's key switch (8c092628) numbers it:
# KHelp..KMixer 0..5, KTrack1..4 6..9, encoder clicks 10..13, KSound1..8 14..21, then these, KStep16 71; 72 is
# KeyCount. Remote mode passes key n - 5 on unchanged (8d58e3c0). On the OP-XY, KSynth and KDrum open the instrument
# and auxiliary tracks, KSound1..8 are the track keys and KEncClick1 confirms a list.
KEYS = {name: number for number, name in enumerate(
    ['KHelp', 'KTempo', 'KSynth', 'KDrum', 'KTape', 'KMixer'] + [f'KTrack{i}' for i in range(1, 5)]
    + [f'KEncClick{i}' for i in range(1, 5)] + [f'KSound{i}' for i in range(1, 9)]
    + ['KSeq', 'KMic', 'KUsb', 'KBar'] + ['KF3', 'KFs3', 'KG3', 'KGs3', 'KA3', 'KAs3', 'KB3', 'KC4', 'KCs4', 'KD4',
                                          'KDs4', 'KE4', 'KF4', 'KFs4', 'KG4', 'KGs4', 'KA4', 'KAs4', 'KB4', 'KC5',
                                          'KCs5', 'KD5', 'KDs5', 'KE5']
    + ['KRec', 'KPlay', 'KStop', 'KLeft', 'KRight', 'KShift'] + [f'KStep{i}' for i in range(1, 17)])}
TRACKS = 8  # Instrument tracks 1..8
PORT = re.compile(r'OP[\s_-]*XY', re.I)
_sequence = itertools.count(int(time.monotonic() * 1000))


def frame(kind, payload, sequence):
    """One te-serial message in its SysEx: [route, sequence, type, length, payload, CRC-8], COBS, 0, packed."""
    body = bytes([ROUTE, sequence & 0xff, kind, len(payload), *payload])
    return HEAD + pack(cobs(body + bytes([crc(body)])) + b'\x00') + b'\xf7'


def synth_message(track, engine, sequence):
    """SET_SYNTH_ENGINE for instrument track 1..8 and a stock synth engine name."""
    if not 1 <= track <= TRACKS:
        raise ValueError(f'Track must be 1 to {TRACKS}')
    if engine not in SYNTH_ENGINES:
        raise ValueError('Engine must be one of ' + ', '.join(sorted(SYNTH_ENGINES)))
    return frame(SET_SYNTH_ENGINE, bytes([track - 1, SYNTH_ENGINES[engine]]), sequence)


def remote_message(on):
    return REMOTE + bytes([1 if on else 0, 0xf7])


def key_messages(name, channel=1):
    """Press and release of one stock key, by name (case-insensitive, the leading K optional), as the OS's remote
    mode takes them. te-serial's own key message (type 0xbb) queues the key without waking the OS, so it can go
    unnoticed."""
    lookup = {key.lower(): number for key, number in KEYS.items()}
    number = lookup.get(name.lower(), lookup.get('k' + name.lower()))
    if number is None:
        raise ValueError(f'Unknown key {name!r}; keys are ' + ', '.join(KEYS))
    cc = bytes([0xb0 | channel - 1, number + KEY_CC_OFFSET])
    return cc + b'\x7f', cc + b'\x00'


def ping_message(sequence):
    return frame(PING, b'', sequence)


def replies(message, pending):
    """te-serial frames in one received SysEx: (route, type, payload). pending holds a frame split across messages."""
    if not (message[:len(HEAD)] == HEAD and message[-1:] == b'\xf7'):
        return []
    try:
        pending.extend(unpack(message[len(HEAD):-1]))
    except ValueError:
        return []
    frames = []
    while 0 in pending:
        end = pending.index(0)
        wire = bytes(pending[:end])
        del pending[:end + 1]
        try:
            body = uncobs(wire)
        except ValueError:
            continue
        if len(body) >= 5 and body[3] == len(body) - 5 and crc(body[:-1]) == body[-1]:
            frames.append((body[0], body[2], body[4:-1]))
    return frames


def note_messages(channel, note, velocity):
    """Plain MIDI note on and note off."""
    if not (1 <= channel <= 16 and 0 <= note <= 127 and 1 <= velocity <= 127):
        raise ValueError('Channel 1-16, note 0-127, velocity 1-127')
    return bytes([0x90 | channel - 1, note, velocity]), bytes([0x80 | channel - 1, note, 0])


class Ports:
    """The OP-XY's MIDI output and input, opened together."""

    def __init__(self):
        try:
            import rtmidi
        except ImportError:
            raise SystemExit('Install python-rtmidi: python -m pip install python-rtmidi')
        self.out, self.inp = rtmidi.MidiOut(), rtmidi.MidiIn()
        found = [[i for i, name in enumerate(x.get_ports()) if PORT.search(name)] for x in (self.out, self.inp)]
        if [len(x) for x in found] != [1, 1]:
            raise RuntimeError('Expected one OP-XY MIDI output and input (the OP-XY running its OS, connected over '
                               f'USB); found {self.out.get_ports()}, {self.inp.get_ports()}')
        self.inp.ignore_types(sysex=False, timing=True, active_sense=True)
        self.inp.open_port(found[1][0])
        self.out.open_port(found[0][0])

    def send(self, message):
        self.out.send_message(list(message))

    def receive(self):
        """The next received message, or None."""
        got = self.inp.get_message()
        return bytes(got[0]) if got else None

    def close(self):
        self.out.close_port()
        self.inp.close_port()


def confirm(ports, sleep, clock=time.monotonic):
    """Send a ping and wait for its answer: everything sent before it has reached the OS's command handler."""
    ports.send(ping_message(next(_sequence)))
    pending, deadline = bytearray(), clock() + REPLY_SECONDS
    while clock() < deadline:
        message = ports.receive()
        if message is None:
            sleep(0.002)
        elif (REPLY_ROUTE, PING_REPLY) in [(route, kind) for route, kind, _ in replies(message, pending)]:
            return
    raise RuntimeError(f'The OS did not answer within {REPLY_SECONDS:g} s; what was sent may not have arrived')


def take_screenshot(parser, args, open_ports, sleep, clock):
    from . import screen
    try:
        started = clock()
        ports = open_ports()
        try:
            confirm(ports, sleep, clock)
            width, height, pixels = screen.screenshot(ports, frame, _sequence, replies, sleep, clock)
        finally:
            ports.close()
        with open(args.out, 'wb') as out:
            out.write(screen.png(width, height, pixels))
    except (ValueError, RuntimeError, OSError) as error:
        parser.exit(1, 'FAIL: ' + str(error) + '\n')
    print(f'SAVED: {args.out} ({width}x{height}) in {clock() - started:.2f} s')
    return 0


def main(argv=None, open_ports=Ports, sleep=time.sleep, clock=time.monotonic):
    parser = argparse.ArgumentParser(prog='opxy-dev', description='Drive a running OP-XY OS over USB MIDI')
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('synth', help="Set an instrument track's synth engine on the running OS")
    p.add_argument('--track', type=int, required=True, help='instrument track 1-8')
    p.add_argument('--engine', required=True, choices=sorted(SYNTH_ENGINES))
    p = commands.add_parser('note', help='Play one note on the running OS over USB MIDI')
    p.add_argument('--channel', type=int, default=1, help='MIDI channel 1-16 (default 1)')
    p.add_argument('--note', type=int, default=60, help='MIDI note 0-127 (default 60)')
    p.add_argument('--velocity', type=int, default=100, help='1-127 (default 100)')
    p.add_argument('--seconds', type=float, default=0.5, help='time between note on and note off (default 0.5)')
    p = commands.add_parser('screenshot', help="Save the OP-XY's screen as a PNG (needs the dev mod in the build)")
    p.add_argument('out', help='PNG file to write')
    p = commands.add_parser('key', help='Press and release OP-XY keys on the running OS, in the order given')
    p.add_argument('--key', action='append', required=True, help='stock key name, e.g. KSeq, KPlay, KStep3, KTrack2')
    p.add_argument('--seconds', type=float, default=0.1, help='time between key events (default 0.1)')
    args = parser.parse_args(argv)
    if args.command == 'screenshot':
        return take_screenshot(parser, args, open_ports, sleep, clock)
    after = []
    try:
        if args.command == 'synth':
            messages = [synth_message(args.track, args.engine, next(_sequence))]
        elif args.command == 'note':
            messages = note_messages(args.channel, args.note, args.velocity)
        else:
            messages = [remote_message(True)] + [m for name in args.key for m in key_messages(name)]
            after = [remote_message(False)]  # Plain notes play again only once remote mode is off
        ports = open_ports()
        try:
            confirm(ports, sleep, clock)  # The link carries messages both ways before the first one that matters
            try:
                for index, message in enumerate(messages):
                    if index:
                        sleep(args.seconds)
                    ports.send(message)
            finally:
                for message in after:
                    ports.send(message)
            confirm(ports, sleep, clock)
        finally:
            ports.close()
    except (ValueError, RuntimeError, OSError) as error:
        parser.exit(1, 'FAIL: ' + str(error) + '\n')
    print({'synth': lambda: f'RECEIVED: track {args.track} engine {args.engine}',
           'note': lambda: f'RECEIVED: note {args.note} on channel {args.channel}, {args.seconds} s',
           'key': lambda: 'RECEIVED: keys ' + ', '.join(args.key)}[args.command]())
    return 0
