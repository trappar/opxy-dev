"""te-serial framing: CRC-8, COBS and 7-bit packing, as in Open-XY's tools/benchmark.py.

Copyright (c) 2026 Open-XY contributors, MIT (see LICENSE). Taken from Open-XY.
"""
TABLE = bytes.fromhex('ead496a8122c6e507f41033d87b9fbc5a59bd9e75d63211f300e4c72c8f6b48a744a08368cb2f0cee1df9da31927655b3b054779c3fdbf81ae90d2ec56682a14b38dcff14b75370926185a64dee0a29cfcc280be043a78466957152b91afedd32d13516fd5eba997b886c4fa407e3c02625c1e209aa4e6d8f7c98bb50f31734d5866241aa09edce2cdf3b18f350b497717296b55efd193ad82bcfec07a440638c6f8ba843e00427c536d2f11ab95d7e989b7f5cb714f0d331c22605ee4da98a6013f7d43f9c785bb94aae8d66c52102e4e70320cb688caf4dbe5a799231d5f619fa1e3dd67591b250a347648f2cc8eb0d0eeac922816546a457b3907bd83c1ff')
HEAD = bytes.fromhex('f00020762166')  # F0 00 20 76 21 66: Ferret's SysEx framing


def crc(b):
    c = 0
    for x in b:
        c = TABLE[c ^ x]
    return c


def cobs(b):
    out = bytearray()
    part = bytearray()
    for x in b:
        if not x:
            out.append(len(part) + 1)
            out.extend(part)
            part.clear()
        else:
            part.append(x)
            if len(part) == 254:
                out.append(255)
                out.extend(part)
                part.clear()
    out.append(len(part) + 1)
    out.extend(part)
    return bytes(out)


def uncobs(b):
    out = bytearray()
    i = 0
    while i < len(b):
        n = b[i]
        i += 1
        if not n or i + n - 1 > len(b):
            raise ValueError('bad COBS')
        out.extend(b[i:i + n - 1])
        i += n - 1
        if n < 255 and i < len(b):
            out.append(0)
    return bytes(out)


def pack(b):
    out = bytearray()
    for i in range(0, len(b), 7):
        g = b[i:i + 7]
        out.append(sum((x >> 7 << j for j, x in enumerate(g))))
        out.extend((x & 127 for x in g))
    return bytes(out)


def unpack(b):
    if any((x > 127 for x in b)):
        raise ValueError('non7bit')
    out = bytearray()
    for i in range(0, len(b), 8):
        mask = b[i]
        g = b[i + 1:i + 8]
        if mask >> len(g):
            raise ValueError('invalid mask')
        out.extend((x | (mask >> j & 1) << 7 for j, x in enumerate(g)))
    return bytes(out)
