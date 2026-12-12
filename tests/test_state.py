"""opxy-dev state: the dev mod's state answers (as extension/state.hpp writes them) decoded to JSON."""
import contextlib
import io
import json
import unittest

from opxy_dev import control, state
from opxy_dev.framing import HEAD, pack
from test_control import Clock, FakePorts, from_os, received


def text(name):
    return bytes([len(name)]) + name.encode()


class FakeDevice(FakePorts):
    """A running OS with the dev mod: answers pings and state requests from its fields."""

    def __init__(self, rows=(), highlighted=0, patch=None, answer=True):
        super().__init__(answer=answer)
        self.rows, self.highlighted, self.patch, self.requests = list(rows), highlighted, patch, []

    def send(self, message):
        super().send(message)
        if not (self.answer and message[:6] == HEAD):
            return
        kind, payload = received(message)[2:]
        if kind != state.STATE:
            return
        self.requests.append(payload)
        what = payload[0]
        if what == state.SUMMARY:
            body = bytes([2, 9 if self.rows else 0, 1, 0, 0, 3, 24]) + text('workspace') + bytes([2]) + \
                (0x84a01234).to_bytes(4, 'little')
        elif what == state.TRACK:
            track = payload[1]
            effect = track >= 14
            name = ('reverb' if track == 14 else 'delay') if effect else 'prism' if track == 0 else ''
            body = bytes([effect, 5 if track == 14 else 18]) + text(name) + bytes([2 if track == 0 else 0])
            body += text('arpeggio' if track == 0 else '') + b''.join(
                (v - 1 if v == 7 else v * 100).to_bytes(4, 'little', signed=True) for v in range(8))
        elif what == state.LIST:
            first = payload[1] | payload[2] << 8
            body = b''.join(x.to_bytes(2, 'little') for x in (len(self.rows), self.highlighted, first))
            for row in self.rows[first:first + 3]:  # three per answer here
                body += text(row)
        else:
            body = b'\x01'
            if self.patch is not None:
                data = str(payload[1]).encode() + json.dumps(self.patch, indent=1).encode()
                for i in range(0, len(data), 40):
                    self.inbox.append(state.PATCH_HEAD + pack(data[i:i + 40]) + b'\xf7')
        self.inbox.append(from_os(0x12, state.STATE, payload[:2] + body))


class StateTest(unittest.TestCase):
    def run_main(self, argv, ports):
        clock, out = Clock(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                code = control.main(argv, open_ports=lambda: ports, sleep=clock.sleep, clock=clock)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def test_state_without_a_list(self):
        code, out = self.run_main(['state'], FakeDevice())
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual({k: result[k] for k in ('project', 'track', 'screen', 'shift', 'voices', 'transport',
                                                 'pattern', 'list')}, {
            'project': 'workspace', 'track': 3,
            'screen': {'id': 0, 'name': 'instrument', 'page': 2, 'page_name': 'envelope'},
            'shift': False, 'voices': {'playing': 3, 'limit': 24}, 'transport': 'playing', 'pattern': '84a01234',
            'list': None})
        self.assertEqual(len(result['tracks']), 16)
        self.assertEqual(result['tracks'][0], {'track': 1, 'engine': {'id': 18, 'name': 'prism'},
                                               'player': {'type': 2, 'name': 'arpeggio'},
                                               'values': [0, 100, 200, 300, 400, 500, 600, 6]})
        self.assertEqual(result['tracks'][1]['engine'], {'id': 18, 'name': None})
        self.assertEqual(result['tracks'][1]['player'], {'type': 0, 'name': None})
        self.assertEqual(result['fx'], {'I': {'id': 5, 'name': 'reverb'}, 'II': {'id': 18, 'name': 'delay'}})
        self.assertEqual(sorted(result['tracks'][8]), ['track', 'values'])  # an auxiliary track's are unused
        self.assertEqual(sorted(result['tracks'][14]), ['effect', 'track', 'values'])
        self.assertNotIn('patch', result['tracks'][0])

    def test_state_with_a_list_over_several_answers(self):
        rows = ['chorus', 'delay', 'dist', 'lofi', 'phaser', 'reverb', 'a seventh']
        ports = FakeDevice(rows, highlighted=3)
        code, out = self.run_main(['state'], ports)
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual(result['screen']['name'], 'list')
        self.assertEqual(result['list'], {'entries': rows, 'selected': 3, 'entry': 'lofi'})
        self.assertEqual([p for p in ports.requests if p[0] == state.LIST],
                         [bytes([2, 0, 0]), bytes([2, 3, 0]), bytes([2, 6, 0])])

    def test_patches(self):
        patch = {'engine': {'params': [1, 2]}, 'type': 'prism', 'version': 4}
        code, out = self.run_main(['state', '--patches'], FakeDevice(patch=patch))
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual([t.get('patch') for t in result['tracks']], [patch] * 8 + [None] * 8)

    def test_without_the_dev_mod(self):
        ports = FakePorts()
        code, _ = self.run_main(['state'], ports)
        self.assertEqual(code, 1)
        self.assertTrue(ports.closed)

    def test_malformed_answers(self):
        with self.assertRaises(ValueError):
            state.decode_summary(bytes([0, 0, 1, 2, 3, 4, 5, 6, 7, 9]) + b'abc')  # name runs past the end
        with self.assertRaises(ValueError):
            state.decode_summary(bytes([0, 0, 1, 2, 3, 4, 5, 6, 7, 3]) + b'abc' + bytes([1]))  # transport cut short
        self.assertIsNone(state.decode_summary(bytes([0, 0, 1, 2, 3, 4, 5, 6, 7, 0, 0, 0, 0, 0, 0]))['pattern'])
        with self.assertRaises(ValueError):
            state.decode_track(bytes([1, 4, 0, 1, 0, 0, 0]), 1)  # an answer for another track
        with self.assertRaises(ValueError):
            state.decode_list(bytes([2, 0, 0, 0, 0, 0, 5, 0]), 0)  # from another first row
        self.assertIsNone(state.parse_patch(b'1{"type": "pri'))
        self.assertEqual(state.parse_patch(b'12{"a": 1}\n'), {'a': 1})


if __name__ == '__main__':
    unittest.main()
