"""opxy-dev pattern: the dev mod's pattern request (extension/pattern.hpp) from the command line."""
import contextlib
import io
import json
import unittest

from opxy_dev import control
from opxy_dev.framing import HEAD
from test_control import Clock, FakePorts, from_os, received


class FakeDevice(FakePorts):
    """A running OS with the dev mod and a project whose tracks have `counts` patterns, pattern 1 selected."""

    def __init__(self, counts, mod=True):
        super().__init__()
        self.counts, self.selected, self.requests, self.mod = counts, [0] * 16, [], mod

    def send(self, message):
        super().send(message)
        if not (self.mod and message[:6] == HEAD):
            return
        kind, payload = received(message)[2:]
        if kind != control.PATTERN:
            return
        self.requests.append(payload)
        track, wanted = payload
        ok = wanted != 0xff and wanted < self.counts[track]
        if ok:
            self.selected[track] = wanted
        self.inbox.append(from_os(0x12, control.PATTERN, bytes([track, ok, self.selected[track], self.counts[track]])))


class PatternTest(unittest.TestCase):
    def run_main(self, argv, ports):
        clock, out, err = Clock(), io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = control.main(argv, open_ports=lambda: ports, sleep=clock.sleep, clock=clock)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def test_select(self):
        device = FakeDevice([5] * 16)
        code, out, _ = self.run_main(['pattern', '--track', '3', '--pattern', '4'], device)
        self.assertEqual(code, 0)
        self.assertEqual(device.requests, [bytes([2, 3])])
        self.assertEqual(json.loads(out), {'track': 3, 'pattern': 4, 'patterns': 5})

    def test_read(self):
        device = FakeDevice([2] * 16)
        code, out, _ = self.run_main(['pattern', '--track', '16'], device)
        self.assertEqual(code, 0)
        self.assertEqual(device.requests, [bytes([15, 0xff])])
        self.assertEqual(json.loads(out), {'track': 16, 'pattern': 1, 'patterns': 2})

    def test_a_pattern_the_track_lacks(self):
        code, _, err = self.run_main(['pattern', '--track', '1', '--pattern', '3'], FakeDevice([2] * 16))
        self.assertEqual(code, 1)
        self.assertIn('track 1 has 2 patterns', err)

    def test_out_of_range(self):
        for argv in (['pattern', '--track', '0'], ['pattern', '--track', '17'], ['pattern', '--track', '1', '--pattern', '0']):
            code, _, err = self.run_main(argv, FakeDevice([2] * 16))
            self.assertEqual(code, 1)
            self.assertIn('--track is 1-16', err)

    def test_without_the_dev_mod(self):
        code, _, err = self.run_main(['pattern', '--track', '1'], FakeDevice([2] * 16, mod=False))
        self.assertEqual(code, 1)
        self.assertIn('needs the dev mod', err)


if __name__ == '__main__':
    unittest.main()
