"""opxy-dev screenshot: the OP-XY's screen as a PNG, read over USB MIDI from the dev mod (extension/).

The dev mod answers a screen request (te-serial type 0xd0, payload [first pixel: u32]) with
[first: u32][width: u16][height: u16] and the RGB565 pixels from that index, row by row from the top left,
as many as fit in one message. The host keeps a few requests in flight and asks again for any answer that
does not come back in time.
"""
import struct
import zlib

SCREEN = 0xd0
WINDOW = 16           # requests in flight
RETRY_SECONDS = 0.5   # ask again for an answer that has not come back by then
FIRST_SECONDS = 1.5   # no first answer by then: the build has no dev mod (the OS ignores the request)
SECONDS = 10.0        # bound on the whole screenshot (it takes about a quarter of a second)


def request(first, sequence, frame):
    return frame(SCREEN, struct.pack('<I', first), sequence)


def answer(payload):
    """(first, width, height, pixels) of one screen answer, or None if it is malformed."""
    if len(payload) < 8 or len(payload) % 2:
        return None
    first, width, height = struct.unpack_from('<IHH', payload)
    return first, width, height, payload[8:]


def png(width, height, rgb565):
    """A PNG of row-major little-endian RGB565 pixels."""
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for (v,) in struct.iter_unpack('<H', rgb565[2 * width * y:2 * width * (y + 1)]):
            rows += bytes(((v >> 11) << 3 | v >> 13, (v >> 5 & 63) << 2 | (v >> 9 & 3), (v & 31) << 3 | (v >> 2 & 7)))

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(bytes(rows), 6)) + chunk(b'IEND', b''))


def screenshot(ports, frame, sequence, replies, sleep, clock):
    """The screen's pixels: (width, height, row-major RGB565 bytes). Raises RuntimeError on timeout.
    Confirm the OS answers (ping) first, so that silence here means no dev mod."""
    started = clock()
    deadline = started + SECONDS
    pending = bytearray()
    got, asked = {}, {}   # first pixel -> its pixel bytes; first pixel -> when it was last asked for
    size = per = None     # (width, height); pixels per answer
    todo = [0]
    while True:
        now = clock()
        if per is None and now - started > FIRST_SECONDS:
            raise RuntimeError("The OS answers but not the screen request: the dev mod isn't in this build")
        if now > deadline:
            raise RuntimeError(f'The screen did not arrive within {SECONDS:g} s')
        for first in [f for f, t in asked.items() if now - t > RETRY_SECONDS]:
            del asked[first]
            todo.insert(0, first)
        while todo and len(asked) < (WINDOW if per else 1):
            first = todo.pop(0)
            ports.send(request(first, next(sequence), frame))
            asked[first] = now
        message = ports.receive()
        if message is None:
            sleep(0.001)
            continue
        for route, kind, payload in replies(message, pending):
            parsed = answer(payload) if kind == SCREEN else None
            if not parsed or parsed[0] not in asked:
                continue
            first, width, height, pixels = parsed
            del asked[first]
            got[first] = pixels
            if per is None:
                if not pixels:
                    raise RuntimeError('The dev mod sent an empty screen')
                size, per = (width, height), len(pixels) // 2
                todo = list(range(per, width * height, per))
        if per and not todo and not asked:
            width, height = size
            data = b''.join(got[f] for f in range(0, width * height, per))
            if len(data) != 2 * width * height:
                raise RuntimeError('The screen arrived incomplete')
            return width, height, data
