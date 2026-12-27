"""One physical piece with two independently quantized render draws."""

import struct

import pytest

from mounts.doom_eternal.eternal.rules.gore.destructibles import DestructibleError, parse_da2


def split_body():
    def string(s):
        return struct.pack("<I", len(s)) + s

    body = struct.pack("<I", 1) + string(b"piece") + struct.pack("<8I", 0, 0, 0, 99, 0, 0, 0, 0)
    body += bytes(16) + struct.pack("<I", 1) + string(b"skin") + struct.pack("<I", 2)
    for x in (0, 5):
        body += struct.pack("<IIiIII", 0, 0, -2, 3, 3, 0x2003C)
        body += struct.pack("<16f", *([0]*6 + [x, 0, 0, 1] + [0]*6))
    body += struct.pack("<IiIIiIIiI", 2, -1, 0, 0, -1, 0, 1, -1, 1)
    body += struct.pack("<HHII9I", 0, 0, 0, 0, 0, 0, 0, 0, 0, 48, 96, 120, 144) + bytes(16)
    return body, bytearray(144) + struct.pack("<6H", 0, 1, 2, 0, 2, 1)


def test_two_draws_keep_one_body_and_rebase_local_triangles():
    piece, = parse_da2(*split_body())
    assert piece.indices == [0, 1, 2, 3, 5, 4]
    assert [v[0][0] for v in piece.verts] == [0, 0, 0, 5, 5, 5]


@pytest.mark.parametrize(("offset", "error"), [(132, "joint"), (136, "vertex joint"), (150, "index")])
def test_bad_joint_or_local_index_is_rejected(offset, error):
    body, stream = split_body()
    stream[offset] = 3
    with pytest.raises(DestructibleError, match=error):
        parse_da2(body, stream)


def test_material_batched_draws_read_stream_in_block_order():
    def header(name):
        return struct.pack("<I", 1) + name + struct.pack("<8I", 0, 0, 0, 99, 0, 0, 0, 0)

    body = struct.pack("<I", 2) + header(b"a") + header(b"b") + bytes(32)
    body += struct.pack("<II", 2, 4) + b"skin" + struct.pack("<I", 5) + b"metal" + struct.pack("<I", 2)
    other, stream = split_body()
    # Reuse two separately quantized blocks and mark the second as joint 1.
    body += other[-(176 + 100):-100]
    stream[132:144:4] = bytes([1, 1, 1])
    tail = other[-68:]
    draws = struct.pack("<IiIIiIIi", 2, -1, 0, 1, -1, 1, 0, -1)
    a, b = parse_da2(body + draws + tail, stream)
    assert (a.material, b.material) == ("metal", "skin")
    assert (a.verts[0][0][0], b.verts[0][0][0]) == (0, 5)
    duplicate = struct.pack("<IiIIiIIi", 2, -1, 0, 1, -1, 1, 1, -1)
    with pytest.raises(DestructibleError, match="exactly once"):
        parse_da2(body + duplicate + tail, stream)
