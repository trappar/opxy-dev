"""Every stock address the dev mod names goes through its place() (extension/place.hpp), whose shifts are Open-XY's."""
import json
import os
from pathlib import Path
import re

import pytest

EXTENSION = Path(__file__).resolve().parents[1] / 'extension'
ADDRESS = re.compile(r'0x(8[4-9a-f][0-9a-f]{6})\b')


def code(name):
    return re.sub(r'/\*.*?\*/|//[^\n]*', '', (EXTENSION / name).read_text(), flags=re.S)


def moves():
    table = re.search(r'moves\[\] = \{(.*?)\};', code('place.hpp'), re.S)[1]
    return [tuple(int(x, 16) for x in row) for row in re.findall(r'\{(0x\w+), (0x\w+), (0x\w+)\}', table)]


def named():
    found = {int(a, 16) for a in ADDRESS.findall(code('extension.cpp'))}
    marks = re.search(r'marked_code = (0x\w+), marked_data = (0x\w+)', code('place.hpp'))
    return found | {int(a, 16) for a in marks.groups()}


def shift(ranges, address):
    return next((address - lo + to for lo, end, to in ranges if lo <= address < end), None)


def test_no_movable_address_skips_place():
    placed = re.compile(r'\b(?:function|data)<[^;]*?>\(' + ADDRESS.pattern + r'\)')
    source = code('extension.cpp')
    assert len(ADDRESS.findall(source)) == len(placed.findall(source)) > 10
    for path in EXTENSION.glob('*.hpp'):
        if path.name != 'place.hpp':
            assert not ADDRESS.search(code(path.name)), path.name
    assert all(shift(moves(), a) for a in named())


@pytest.mark.skipif('OPEN_XY' not in os.environ, reason='OPEN_XY: an Open-XY checkout to compare with')
def test_shifts_are_open_xys():
    layout = json.loads((Path(os.environ['OPEN_XY']) / 'profiles/opxy-1.2.1-full-memory.json').read_text())
    ranges = [tuple(int(x, 16) for x in row) for row in layout['ranges']]
    assert set(moves()) <= set(ranges)
    for address in named():
        assert shift(moves(), address) == shift(ranges, address), hex(address)
    # L2, where the dev mod reads its marks and some state, stays.
    assert all(lo >= 0x84000000 for lo, _end, _to in ranges)
