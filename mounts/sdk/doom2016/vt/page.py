"""Stored virtual-texture pages (DOOM 2016 build 13954591): the 16-byte header and plane streams.

Header (lengths big-endian): q0 q1 q2 flags | len p0 | len p1 | len p2 | len p3 | len extra |
absent flags | constant cover byte. Streams follow in the order p0, p1, p2, extra, p3, cover.
Planes (product docs/vt-baker.md, confirmed by decoding stock pages):
  0: albedo R, G, B | normal X       1: specular R, G, B | normal Y
  2: 0, 255, cover (255 without a cover bitmap) | power
"""
import struct

import numpy as np

from mounts.sdk.doom2016.vt import hdp

HEADER = 16
FLAG_COVER_BITS = 0x08
FLAG_P3_LZ4 = 0x04
ABSENT_P0, ABSENT_P1, ABSENT_P2 = 0x01, 0x02, 0x04
ABSENT_EXTRA, ABSENT_COVER_CONST, ABSENT_P3, LIGHTMAP = 0x10, 0x20, 0x40, 0x80
STOCK_ABSENT = ABSENT_COVER_CONST | ABSENT_P3     # 0x60: 99 percent of stock pages
MAX_STREAM = 0xFFFF


def parse(page):
    """-> dict with q, flags, lengths, absent, cover byte, and the stream slices."""
    if len(page) < HEADER:
        raise ValueError("page shorter than its header")
    q = tuple(page[0:3])
    flags = page[3]
    l0, l1, l2, l3, lx = struct.unpack(">5H", page[4:14])
    absent, cover = page[14], page[15]
    pos = HEADER
    streams = {}
    for name, n in (("p0", l0), ("p1", l1), ("p2", l2), ("extra", lx), ("p3", l3)):
        streams[name] = page[pos:pos + n]
        pos += n
    if flags & FLAG_COVER_BITS and not absent & ABSENT_COVER_CONST:
        streams["cover"] = page[pos:pos + 0x800]
        pos += 0x800
    return {"q": q, "flags": flags, "lengths": (l0, l1, l2, l3, lx), "absent": absent,
            "cover_byte": cover, "streams": streams, "size": pos}


def build(p0, p1, p2, q=hdp.QUALITY):
    """Three plane streams -> stored page, as stock pages are written (no plane 3, no cover)."""
    for s in (p0, p1, p2):
        if len(s) > MAX_STREAM:
            raise ValueError("plane stream of %d bytes exceeds 65535" % len(s))
    head = bytes([q, q, q, FLAG_P3_LZ4]) + struct.pack(">5H", len(p0), len(p1), len(p2), 0, 0)
    head += bytes([STOCK_ABSENT, 0xFF])
    return head + p0 + p1 + p2


def with_cover(stored, mask):
    """Set a 128-square binary coverage map using the engine's cover bit order."""
    bits = np.packbits(np.asarray(mask, dtype=bool).reshape(128, 128), bitorder="little").tobytes()
    existing = stored[3] & FLAG_COVER_BITS
    if not existing and bits == b"\xff" * 0x800:
        return stored
    header = bytearray(stored[:HEADER])
    if existing and not header[14] & ABSENT_COVER_CONST:
        stored = stored[:-0x800]
    header[3] |= FLAG_COVER_BITS
    if bits == bits[:1] * 0x800:
        header[14] |= ABSENT_COVER_CONST
        header[15], bits = bits[0], b""
        if header[15] == 0xff:
            header[3] &= ~FLAG_COVER_BITS
    else:
        header[14] &= ~ABSENT_COVER_CONST
    return bytes(header) + stored[HEADER:] + bits


def planes_to_page(planes, q=hdp.QUALITY):
    """planes: uint8 array (3, 128, 128, 4) -> stored page."""
    streams = [hdp.encode(np.ascontiguousarray(planes[i], np.uint8).tobytes(), q=q) for i in range(3)]
    return build(*streams, q=q)


def check(page):
    """Structural checks of product docs/vt-baker.md Validation item 2. Returns a list of problems."""
    out = []
    try:
        h = parse(page)
    except ValueError as e:
        return [str(e)]
    if h["absent"] & LIGHTMAP:
        out.append("absent flag 0x80 (lightmap mode) set")
    if h["size"] != len(page):
        out.append("stored size %d != 16 + streams (+ cover) = %d" % (len(page), h["size"]))
    for i, n in enumerate(h["lengths"][:3]):
        if (h["absent"] >> i) & 1 and n:
            out.append("plane %d marked absent but has %d bytes" % (i, n))
        if not (h["absent"] >> i) & 1 and not n:
            out.append("plane %d present with no bytes" % i)
    if h["absent"] & ABSENT_P3 and h["lengths"][3]:
        out.append("plane 3 marked absent but has bytes")
    return out


def decode(stored):
    """Own page decoder: stored page -> uint8 (5, 128, 128, 4) laid out as Mega2PageDecode's output.

    Planes 0 to 2 through hdp.decode (exact bitstream parse, approximate reconstruction), the
    cover rule of the engine (plane 2 channel 2 = 255 without a cover bitmap, else the bitmap or
    the constant byte), absent planes zero. Plane 3 (colour mask) and the lightmap mode are not
    decoded (zero); stock mega2 pages carry neither."""
    h = parse(stored)
    out = np.zeros((5, 128, 128, 4), np.uint8)
    for k in range(3):
        if not (h["absent"] >> k) & 1 and h["lengths"][k]:
            out[k] = np.frombuffer(hdp.decode(h["streams"]["p%d" % k]), np.uint8).reshape(128, 128, 4)
    if not h["flags"] & FLAG_COVER_BITS:
        out[2, ..., 2] = 255
    else:
        if h["absent"] & ABSENT_COVER_CONST:
            bits = bytes([h["cover_byte"]]) * 0x800
        else:
            bits = h["streams"]["cover"]
        b = np.unpackbits(np.frombuffer(bits, np.uint8), bitorder="little")[:0x4000]
        out[2, ..., 2] = (b.reshape(128, 128) * 255).astype(np.uint8)
    return out
