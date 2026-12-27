"""The target header has no pointer to the optional post-weight joint list."""

import struct

import pytest

from mounts.sdk.doom2016.model import skeleton_edit
from mounts.doom_eternal.eternal.rules.model import skeleton


def _source(*indices):
    joints = 8
    parent = 64 + joints * 40
    handles = parent + joints * 4
    weights = handles + joints * 2
    end = weights + joints * 2
    inv = end + (16 if indices else 0)
    size = inv + joints * 48
    blob = bytearray(size)
    struct.pack_into("<10H", blob, 0, size, 3, 0, 42, 64, inv, parent, parent + joints * 2, handles, weights)
    struct.pack_into("<16H", blob, 20, weights, weights + joints, *([end] * 14))
    if indices:
        struct.pack_into("<H", blob, 52, end)
        struct.pack_into("<H", blob, end, len(indices))
        for i, index in enumerate(indices):
            struct.pack_into("<H", blob, end + 2 + 2 * i, index)
    struct.pack_into("<3h", blob, parent, -1, 0, 0)
    struct.pack_into("<4f", blob, inv + 48, 1., 0., 0., 2.)
    names = [b"root", b"left", b"right"] + [b""] * 5
    return struct.pack("<I", size) + blob + b"".join(struct.pack("<I", len(n)) + n for n in names)


def test_extra_indices_preserve_joints_and_inverse_matrices():
    raw, _ = skeleton.convert(_source(1, 2))
    assert raw == skeleton.convert(_source())[0]
    assert skeleton_edit.joint_table(raw) == [("root", -1), ("left", 0), ("right", 0)]


def test_extra_indices_cannot_name_padding():
    with pytest.raises(ValueError, match="joint index outside skeleton"):
        skeleton.convert(_source(1, 3))
