from struct import pack, pack_into, unpack_from

import pytest

from mounts.doom_dark_ages.darkages.read.skeleton import parse_skeleton


def skeleton_body() -> bytearray:
    padded = 8
    pose = 128
    inverse = pose + padded * 40 + padded * 4
    groups = inverse + (padded + 1) * 48
    map_offset = 8 + 2 * (padded + 1)
    size = groups + map_offset
    data = bytearray(size)
    pack_into("<6I10Hf", data, 0, size, groups, pose, inverse, 0, 0,
              2, padded, 48, 64, 80, 96, 1, 112, 0, map_offset, 1.0)
    pack_into("<2h", data, 48, -1, 0)
    for i, (translation, world) in enumerate((
        ((1, 0, 0), (1, 0, 0)), ((0, 2, 0), (1, 2, 0)),
    )):
        pack_into("<4f", data, pose + i * 16, 0, 0, 0, 1)
        pack_into("<3f", data, pose + padded * 16 + i * 12, 1, 1, 1)
        pack_into("<3f", data, pose + padded * 28 + i * 12, *translation)
        x, y, z = world
        pack_into("<12f", data, inverse + i * 48, 1, 0, 0, -x, 0, 1, 0, -y, 0, 0, 1, -z)
    pack_into("<2H", data, groups, 1, 1)
    data[groups + 10] = 255
    tail = bytearray()
    for value in [b"root", b"hand"] + [b""] * 6 + [b"brow"] + [b""] * 7:
        tail += pack("<I", len(value)) + value
    tail += pack("<8f", 0.5, 0, 0, 0, 0, 0, 0, 0)
    for value in (b"torso", b"characters/example"):
        tail += pack("<I", len(value)) + value
    return bytearray(pack("<I", size)) + data + tail


def test_reads_padded_joint_and_channel_names_and_bind_pose():
    rig = parse_skeleton(skeleton_body())
    assert rig.joint_names == ("root", "hand")
    assert rig.channel_names == ("brow",)
    assert rig.parents == (-1, 0)
    assert rig.translations == ((1, 0, 0), (0, 2, 0))
    assert rig.group_names == ("torso",)
    assert rig.model_names == ("characters/example",)
    assert rig.group_weights == (bytes([0, 255]),)
    assert rig.max_inverse_bind_error() == 0


def test_detects_bad_inverse_independently_from_local_pose():
    raw = skeleton_body()
    (inverse,) = unpack_from("<I", raw, 4 + 12)
    pack_into("<f", raw, 4 + inverse + 48 + 7 * 4, 0)
    assert parse_skeleton(raw).max_inverse_bind_error() == 2


@pytest.mark.parametrize(("offset", "fmt", "value", "message"), [
    (0, "<I", 2**31, "block size"),
    (4 + 8, "<I", 999999, "table layout"),
    (4 + 48 + 2, "<h", 1, "hierarchy"),
    (4 + 128, "<f", float("nan"), "nonfinite"),
])
def test_rejects_invalid_skeleton(offset, fmt, value, message):
    raw = skeleton_body()
    pack_into(fmt, raw, offset, value)
    with pytest.raises(ValueError, match=message):
        parse_skeleton(raw)


def test_rejects_truncated_model_name():
    with pytest.raises(ValueError, match="truncated skeleton name"):
        parse_skeleton(skeleton_body()[:-1])
