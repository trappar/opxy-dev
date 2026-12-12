"""opxy-dev screenshot against a fake dev mod: requests in flight, a lost answer asked for again, the PNG."""
import itertools
import struct
import unittest
import zlib

from opxy_dev import control, screen
from test_control import Clock, from_os, received

WIDTH, HEIGHT = 480, 216
PIXELS = [(i * 37 + 11) & 0xffff for i in range(WIDTH * HEIGHT)]


class FakeDevMod:
    """Answers pings and screen requests as the dev mod does; drops the answers listed in lose once."""

    def __init__(self, lose=()):
        self.inbox, self.lose, self.requests, self.closed = [], set(lose), [], False

    def send(self, message):
        route, _, kind, payload = received(message)
        if kind == control.ECHO:
            self.inbox.append(from_os(0x12, control.ECHO_REPLY, payload))
        elif kind == screen.SCREEN:
            (first,) = struct.unpack('<I', payload)
            self.requests.append(first)
            if first in self.lose:
                self.lose.discard(first)
                return
            count = max(0, min(120, WIDTH * HEIGHT - first))
            body = struct.pack('<IHH', first, WIDTH, HEIGHT) + struct.pack(f'<{count}H', *PIXELS[first:first + count])
            self.inbox += [from_os(0x12, screen.SCREEN, b'x'), from_os(0x12, screen.SCREEN, body)]

    def receive(self):
        return self.inbox.pop(0) if self.inbox else None

    def close(self):
        self.closed = True


def decode_png(data):
    """Width, height and RGB rows of the PNGs screen.png writes (filter 0 only)."""
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    width, height = struct.unpack('>II', data[16:24])
    idat = data[data.index(b'IDAT') + 4:data.index(b'IEND') - 8]
    raw = zlib.decompress(idat)
    rows = [raw[y * (3 * width + 1):(y + 1) * (3 * width + 1)] for y in range(height)]
    assert all(r[0] == 0 for r in rows)
    return width, height, [r[1:] for r in rows]


class ScreenTest(unittest.TestCase):
    def take(self, device):
        clock = Clock()
        return screen.screenshot(device, control.frame, itertools.count(), control.replies, clock.sleep, clock)

    def test_whole_screen_with_a_lost_answer(self):
        device = FakeDevMod(lose={120 * 50})
        width, height, data = self.take(device)
        self.assertEqual((width, height), (WIDTH, HEIGHT))
        self.assertEqual(list(struct.unpack(f'<{WIDTH * HEIGHT}H', data)), PIXELS)
        self.assertEqual(device.requests.count(120 * 50), 2)  # asked again after the timeout
        self.assertEqual(len(device.requests), -(-WIDTH * HEIGHT // 120) + 1)

    def test_no_dev_mod_fails_fast(self):
        class NoDevMod(FakeDevMod):  # the OS ignores the screen request
            def send(self, message):
                if received(message)[2] != screen.SCREEN:
                    super().send(message)
        device, clock = NoDevMod(), Clock()
        with self.assertRaisesRegex(RuntimeError, "dev mod isn't in this build"):
            screen.screenshot(device, control.frame, itertools.count(), control.replies, clock.sleep, clock)
        self.assertLess(clock(), 2)
        self.assertEqual(device.requests, [])

    def test_answers_that_stop_coming_time_out(self):
        class Stalls(FakeDevMod):  # answers the first request, then nothing
            def send(self, message):
                if not self.requests:
                    super().send(message)
                else:
                    self.requests.append(None)
        clock = Clock()
        with self.assertRaisesRegex(RuntimeError, 'did not arrive'):
            screen.screenshot(Stalls(), control.frame, itertools.count(), control.replies, clock.sleep, clock)
        self.assertGreater(clock(), screen.FIRST_SECONDS)

    def test_png_colours(self):
        data = screen.png(2, 1, struct.pack('<2H', 0xffff, 0xf800))
        self.assertEqual(decode_png(data), (2, 1, [bytes([255, 255, 255, 255, 0, 0])]))

    def test_command_writes_the_png(self):
        import contextlib, io, tempfile, os
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, 'shot.png')
            clock = Clock()
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                self.assertEqual(control.main(['screenshot', out], open_ports=FakeDevMod, sleep=clock.sleep, clock=clock), 0)
            self.assertIn('SAVED', printed.getvalue())
            width, height, rows = decode_png(open(out, 'rb').read())
            self.assertEqual((width, height, len(rows[0])), (WIDTH, HEIGHT, 3 * WIDTH))


if __name__ == '__main__':
    unittest.main()
