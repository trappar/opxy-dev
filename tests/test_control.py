"""opxy-dev synth/note/key: the bytes sent to a running OS, checked against the stock receiver's rules."""
import contextlib
import io
import unittest

from opxy_dev import control as os_control
from opxy_dev.framing import HEAD, cobs, crc, pack, unpack, uncobs


def received(message):
    """What the stock OS's te-serial receiver hands its MIDI command handler: route, sequence, type, payload."""
    assert message[:6] == HEAD and message[-1] == 0xf7 and all(x < 0x80 for x in message[6:-1])
    wire = unpack(message[6:-1])
    assert wire[-1] == 0 and 0 not in wire[:-1]
    body = uncobs(wire[:-1])
    assert crc(body[:-1]) == body[-1] and body[3] == len(body) - 5
    return body[0], body[1], body[2], body[4:-1]


def from_os(route, kind, payload, sequence=0, damage=0):
    """A te-serial frame as the OS sends it (damage: XORed into its CRC)."""
    body = bytes([route, sequence, kind, len(payload), *payload])
    return HEAD + pack(cobs(body + bytes([crc(body) ^ damage])) + b'\x00') + b'\xf7'


PONG = from_os(0x12, 6, b'\x40')


def kinds(sent):
    """What was sent: 'echo' for an echo, (type, payload) for another te-serial frame, else the bytes."""
    out = []
    for message in sent:
        if message[:6] != HEAD:
            out.append(message)
        else:
            kind, payload = received(message)[2:]
            out.append('echo' if kind == os_control.ECHO else (kind, payload))
    return out


class FakePorts:
    """The OP-XY's ports; the OS answers each echo unless answer is False (lose: how many to lose first). With ports
    (the number the dev mod finds to switch), a dev mod answers the remote request and remote records each switch."""

    def __init__(self, answer=True, ports=None, lose=0):
        self.sent, self.inbox, self.closed, self.answer, self.ports, self.remote = [], [], False, answer, ports, []
        self.lose = lose

    def send(self, message):
        self.sent.append(bytes(message))
        if not (self.answer and message[:6] == HEAD):
            return
        kind, payload = received(message)[2:]
        if kind == os_control.ECHO and self.lose:
            self.lose -= 1
        elif kind == os_control.ECHO:
            # Before the answer: a note, a damaged answer, another type, a ping's answer and an earlier echo's.
            self.inbox += [bytes([0x90, 1, 1]), from_os(0x12, 2, payload, damage=1), from_os(0x12, 10, b'x'), PONG,
                           from_os(0x12, 2, b'earlier!'), from_os(0x12, 2, payload)]
        elif kind == os_control.REMOTE_REQUEST and self.ports is not None:
            self.inbox.append(from_os(0x12, os_control.REMOTE_REQUEST, bytes([self.ports])))
            self.remote.append(payload[0])

    def receive(self):
        return self.inbox.pop(0) if self.inbox else None

    def close(self):
        self.closed = True


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class OsControlTest(unittest.TestCase):
    def test_synth_message(self):
        # The exact bytes the OS took as "track 1: organ" on a device (stock 1.2.1).
        self.assertEqual(os_control.synth_message(1, 'organ', 0).hex(), 'f00020762166080221033e020306012200f7')
        for track in range(1, 9):
            for name, number in os_control.SYNTH_ENGINES.items():
                self.assertEqual(received(os_control.synth_message(track, name, 300)),
                                 (0x21, 300 & 0xff, 0xbe, bytes([track - 1, number])))

    def test_synth_refuses_what_stock_does_not_check(self):
        for track, engine in [(0, 'organ'), (9, 'organ'), (1, 'sampler'), (1, 'none'), (1, 'Organ')]:
            with self.assertRaises(ValueError):
                os_control.synth_message(track, engine, 0)

    def test_note_messages(self):
        self.assertEqual(os_control.note_messages(1, 60, 100), (bytes([0x90, 60, 100]), bytes([0x80, 60, 0])))
        self.assertEqual(os_control.note_messages(16, 127, 1)[0], bytes([0x9f, 127, 1]))
        for args in [(0, 60, 100), (17, 60, 100), (1, 128, 100), (1, 60, 0)]:
            with self.assertRaises(ValueError):
                os_control.note_messages(*args)

    def test_key_messages(self):
        # The stock enum (name table 0x840acac8): KHelp 0 .. KMixer 5 come first, so KTrack1 is 6, KC4 33,
        # KShift 55, KStep16 71, and 72 is KeyCount.
        self.assertEqual({k: os_control.KEYS[k] for k in ('KHelp', 'KDrum', 'KMixer', 'KTrack1', 'KEncClick1',
                                                           'KEncClick4', 'KSound1', 'KSound7', 'KSeq', 'KC4', 'KRec',
                                                           'KPlay', 'KShift', 'KStep1', 'KStep16')},
                         dict(KHelp=0, KDrum=3, KMixer=5, KTrack1=6, KEncClick1=10, KEncClick4=13, KSound1=14,
                              KSound7=20, KSeq=22, KC4=33, KRec=50, KPlay=51, KShift=55, KStep1=56, KStep16=71))
        self.assertEqual(sorted(os_control.KEYS.values()), list(range(72)))
        self.assertEqual(os_control.key_messages('play'), (bytes([0xb0, 56, 127]), bytes([0xb0, 56, 0])))
        self.assertEqual(os_control.key_messages('KStep16', 3), (bytes([0xb2, 76, 127]), bytes([0xb2, 76, 0])))
        self.assertEqual(os_control.remote_message(True).hex(), 'f000207621' + '7001f7')
        self.assertEqual(os_control.remote_message(False).hex(), 'f000207621' + '7000f7')
        with self.assertRaises(ValueError):
            os_control.key_messages('KNope')

    def test_key_command_switches_remote_mode_through_the_dev_mod(self):
        code, ports, waits = self.run_main(['key', '--key', 'KSeq', '--key', 'step3', '--seconds', '0.2'],
                                           FakePorts(ports=1))
        self.assertEqual(code, 0)
        remote = os_control.REMOTE_REQUEST
        self.assertEqual(kinds(ports.sent), ['echo', (remote, b'\x01'), bytes([0xb0, 27, 127]), bytes([0xb0, 27, 0]),
                                             bytes([0xb0, 63, 127]), bytes([0xb0, 63, 0]), (remote, b'\x00'), 'echo'])
        self.assertEqual(ports.remote, [1, 0])  # no stock SysEx: it needs op1.dev and makes the OS send a patch
        self.assertEqual(waits.count(0.2), 3)
        code, ports, _ = self.run_main(['key', '--key', 'KSeq', '--key', 'nope'])
        self.assertEqual((code, ports.sent), (1, []))

    def test_chords(self):
        shift, sound7 = os_control.key_messages('KShift'), os_control.key_messages('KSound7')
        self.assertEqual(os_control.chord_messages('KShift+KSound7'), [shift[0], sound7[0], sound7[1], shift[1]])
        self.assertEqual(os_control.chord_messages('play'), list(os_control.key_messages('play')))
        code, ports, waits = self.run_main(['key', '--key', 'shift+sound7', '--key', 'KPlay'], FakePorts(ports=1))
        self.assertEqual(code, 0)
        self.assertEqual(kinds(ports.sent)[2:8], [shift[0], sound7[0], sound7[1], shift[1], *os_control.key_messages('KPlay')])
        for bad in ('KShift+', 'KShift+KNope'):
            with self.assertRaises(ValueError):
                os_control.chord_messages(bad)

    def test_key_command_fails_when_the_dev_mod_finds_no_port(self):
        code, ports, _ = self.run_main(['key', '--key', 'KPlay'], FakePorts(ports=0))
        self.assertEqual(code, 1)
        self.assertNotIn(bytes([0xb0, 56, 127]), ports.sent)
        self.assertTrue(ports.closed)

    def test_key_command_without_the_dev_mod(self):
        # The OS ignores the request: stock's SysEx is sent instead (it works on an OS started with op1.dev), and the
        # dev mod is asked only once.
        code, ports, waits = self.run_main(['key', '--key', 'KPlay'])
        self.assertEqual(code, 0)
        self.assertEqual(kinds(ports.sent), ['echo', (os_control.REMOTE_REQUEST, b'\x01'), os_control.remote_message(True),
                                             bytes([0xb0, 56, 127]), bytes([0xb0, 56, 0]),
                                             os_control.remote_message(False), 'echo'])
        self.assertLessEqual(sum(waits), os_control.ANSWER_SECONDS + 0.1)

    def run_main(self, argv, ports=None):
        ports, clock, waits = ports or FakePorts(), Clock(), []
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                code = os_control.main(argv, open_ports=lambda: ports, sleep=lambda s: (waits.append(s), clock.sleep(s)),
                                       clock=clock)
            except SystemExit as e:
                code = e.code
        return code, ports, waits

    def test_commands_end_with_a_ping_and_wait_for_its_answer(self):
        code, ports, _ = self.run_main(['synth', '--track', '2', '--engine', 'simple'])
        self.assertEqual(code, 0)
        self.assertEqual(kinds(ports.sent), ['echo', (0xbe, bytes([1, 32])), 'echo'])
        self.assertTrue(ports.closed)
        code, ports, waits = self.run_main(['note', '--channel', '3', '--note', '64', '--seconds', '1.5'])
        self.assertEqual(ports.sent[1:3], [bytes([0x92, 64, 100]), bytes([0x82, 64, 0])])
        self.assertEqual([kinds(ports.sent)[i] for i in (0, 3)], ['echo', 'echo'])
        self.assertEqual(waits, [1.5])

    def test_a_lost_echo_is_sent_again(self):
        code, ports, waits = self.run_main(['synth', '--track', '2', '--engine', 'simple'], FakePorts(lose=2))
        self.assertEqual(code, 0)
        self.assertEqual(kinds(ports.sent), ['echo', 'echo', 'echo', (0xbe, bytes([1, 32])), 'echo'])
        tokens = [received(x)[3] for x in ports.sent if received(x)[2] == os_control.ECHO]
        self.assertEqual(len(set(tokens)), 4)  # an answer to an earlier echo never stands for a later one
        self.assertLess(sum(waits), 2 * os_control.RESEND_SECONDS + 0.1)

    def test_no_answer_fails_within_the_bound(self):
        code, ports, waits = self.run_main(['synth', '--track', '1', '--engine', 'organ'], FakePorts(answer=False))
        self.assertEqual(code, 1)
        self.assertTrue(ports.closed)
        self.assertEqual(set(kinds(ports.sent)), {'echo'})  # nothing that matters is sent over a link that does not answer
        self.assertLessEqual(sum(waits), os_control.REPLY_SECONDS + 0.01)

    def test_replies(self):
        pending = bytearray()
        self.assertEqual(os_control.replies(PONG, pending), [(0x12, 6, b'\x40')])
        self.assertEqual(os_control.replies(bytes([0x90, 60, 1]), pending), [])
        self.assertEqual(os_control.replies(from_os(0x12, 6, b'\x40', damage=1), pending), [])
        split = PONG[6:-1]
        self.assertEqual(os_control.replies(HEAD + split[:8] + b'\xf7', pending), [])  # a frame split across messages
        self.assertEqual(os_control.replies(HEAD + split[8:] + b'\xf7', pending), [(0x12, 6, b'\x40')])

    def test_new_sequence_each_message(self):
        first, second = (received(os_control.synth_message(1, 'prism', next(os_control._sequence)))[1] for _ in '12')
        self.assertNotEqual(first, second)

    def test_bad_values_send_nothing(self):
        code, ports, _ = self.run_main(['note', '--channel', '17'])
        self.assertEqual((code, ports.sent), (1, []))


if __name__ == '__main__':
    unittest.main()
