"""Read what the running OS shows and plays, as JSON (opxy-dev state), through the dev mod's state request.

Copyright (c) 2026 Open-XY contributors, MIT (see LICENSE).

The dev mod reads the values where stock's own UI reads them (extension/stock.hpp names each address) and answers
request type 0xd2 in parts: [0, 0] the summary, [1, track] one track, [2, first] the open list's rows from first
(as many as fit in one answer). [3, track] has stock send the track's patch: the JSON its own SysEx 0x71 sends when
/yaffs2/op1.dev turned on the developer flag, in SysEx F0 00 20 76 21 72 parts of 7-bit packed text, the first
starting with the track's character before the JSON.

Tracks count from 1 as the OP-XY shows them: 1-8 the instrument tracks, 9-16 the auxiliary ones, FX I and FX II
being 15 and 16. Parameter values are the eight words stock keeps for a track's page controls (Q31: 2**31 is the
top of the range; the page shows 0-99 for most).
"""
import json

from .control import HEAD, frame, replies, REPLY_ROUTE, _sequence, ask
from .framing import unpack

STATE = 0xd2
SUMMARY, TRACK, LIST, PATCH = 0, 1, 2, 3
TRACKS, INSTRUMENT_TRACKS, FX_TRACKS = 16, 8, {'I': 15, 'II': 16}
PATCH_HEAD = HEAD[:5] + b'\x72'
PATCH_SECONDS = 3.0
# The controller on screen (stock's screen word): the ones Open-XY's docs and the controllers' own sources name, and
# the player page (KSeq), seen on the device.
SCREENS = {0: 'instrument', 1: 'auxiliary', 4: 'sample browser', 5: 'project', 7: 'mixer', 8: 'player', 9: 'list',
           13: 'bar', 25: 'preferences', 26: 'project preferences', 40: 'arrange', 41: 'song'}
INSTRUMENT_PAGES = ('engine', 'envelope', 'filter', 'lfo')  # M1..M4 on tracks 1-8
# From the SDK's context event, which the dev mod keeps: None before the first one.
TRANSPORT = (None, 'stopped', 'playing')


def _text(payload, at):
    n = payload[at]
    if at + 1 + n > len(payload):
        raise ValueError('Malformed state answer')
    return payload[at + 1:at + 1 + n].decode('latin-1'), at + 1 + n


def _check(payload, request, least):
    if payload is None:
        raise RuntimeError('No answer to the state request: the build needs the dev mod, and one that '
                           'knows its memory layout (see the README)')
    if payload[:2] != request[:2] or len(payload) < least:
        raise ValueError('Malformed state answer')


def decode_summary(payload):
    _check(payload, bytes([SUMMARY, 0]), 10)
    track, screen, instrument_page, aux_page, shift, playing, limit = payload[2:9]
    project, at = _text(payload, 9)
    if len(payload) != at + 5:
        raise ValueError('Malformed state answer')
    transport = TRANSPORT[payload[at]] if payload[at] < len(TRANSPORT) else None
    pattern = int.from_bytes(payload[at + 1:at + 5], 'little')
    page = instrument_page if screen == 0 else aux_page if screen == 1 else None
    return {
        'project': project,
        'track': track + 1,
        'screen': {'id': screen, 'name': SCREENS.get(screen),
                   'page': None if page is None else page + 1,
                   'page_name': INSTRUMENT_PAGES[page] if screen == 0 and page < 4 else None},
        'shift': bool(shift),
        'voices': {'playing': playing, 'limit': limit},
        'transport': transport,
        'pattern': f'{pattern:08x}' if transport else None,
    }


def decode_track(payload, track):
    _check(payload, bytes([TRACK, track - 1]), 5)
    kind, number = payload[2:4]
    name, at = _text(payload, 4)
    player = payload[at]
    player_name, at = _text(payload, at + 1)
    if len(payload) != at + 32:
        raise ValueError('Malformed state answer')
    values = [int.from_bytes(payload[at + 4 * i:at + 4 * i + 4], 'little', signed=True) for i in range(8)]
    # Stock keeps an engine and a player word for every track, but only tracks 1-8 play an engine through a player
    # and only the sends run an effect; the other auxiliary tracks leave theirs at a default.
    entry = {'track': track}
    if track <= INSTRUMENT_TRACKS:
        entry['engine'] = {'id': number, 'name': name or None}
        entry['player'] = {'type': player, 'name': player_name or None}
    elif kind:
        entry['effect'] = {'id': number, 'name': name or None}
    entry['values'] = values
    return entry


def decode_list(payload, first):
    _check(payload, bytes([LIST, first & 0xff]), 8)
    count, highlighted, echoed = (int.from_bytes(payload[i:i + 2], 'little') for i in (2, 4, 6))
    if echoed != first:
        raise ValueError('Malformed state answer')
    names, at = [], 8
    while at < len(payload):
        name, at = _text(payload, at)
        names.append(name)
    return count, highlighted, names


def read_list(request):
    """The open list's entries and the highlighted one, or None when no list is open."""
    count, highlighted, names = decode_list(request(bytes([LIST, 0, 0])), 0)
    while len(names) < count:
        first = len(names)
        _, _, more = decode_list(request(bytes([LIST, first & 0xff, first >> 8])), first)
        if not more:
            raise ValueError('Malformed state answer')
        names += more
    if not count:
        return None
    return {'entries': names[:count], 'selected': highlighted, 'entry': names[highlighted]}


def read_patch(ports, track, sleep, clock, seconds=PATCH_SECONDS):
    """Stock's patch JSON for a track (1-16), or None if it sent none in time."""
    ports.send(frame(STATE, bytes([PATCH, track - 1]), next(_sequence)))
    pending, parts, answered, deadline = bytearray(), [], False, clock() + seconds
    while clock() < deadline:
        message = ports.receive()
        if message is None:
            sleep(0.002)
            continue
        if message[:len(PATCH_HEAD)] == PATCH_HEAD and message[-1:] == b'\xf7':
            parts.append(unpack(message[len(PATCH_HEAD):-1]))
        else:
            answered |= any(route == REPLY_ROUTE and kind == STATE for route, kind, _ in replies(message, pending))
        patch = parse_patch(b''.join(parts))
        if answered and patch is not None:
            return patch
    if not answered:
        raise RuntimeError('No answer to the patch request: the build needs the dev mod, and one that '
                           'knows its memory layout (see the README)')
    return None


def parse_patch(text):
    """The JSON in stock's patch text (it starts after the track's character), or None while incomplete."""
    start = text.find(b'{')
    if start < 0:
        return None
    try:
        return json.loads(text[start:].decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None


def read_state(ports, sleep, clock, patches=False):
    """The whole state as one dict (JSON-ready)."""
    def request(payload):  # an answer to an earlier request, arriving late, starts differently
        return ask(ports, STATE, payload, sleep, clock, prefix=payload[:2])
    state = decode_summary(request(bytes([SUMMARY, 0])))
    state['list'] = read_list(request)
    state['tracks'] = [decode_track(request(bytes([TRACK, t - 1])), t) for t in range(1, TRACKS + 1)]
    state['fx'] = {name: state['tracks'][track - 1]['effect'] for name, track in FX_TRACKS.items()}
    if patches:
        for entry in state['tracks'][:INSTRUMENT_TRACKS]:
            entry['patch'] = read_patch(ports, entry['track'], sleep, clock)
    return state
