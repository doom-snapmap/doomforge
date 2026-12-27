"""Eternal little-endian md6skl to DOOM 2016 cooked md6skl conversion."""

from __future__ import annotations

import struct

from mounts.sdk.doom2016.model import md6_codec as M


from mounts.sdk.doom2016.units import UNITS_PER_METRE
ETERNAL_FIELDS = (
    "size",
    "numJoints",
    "numUserChannels",
    "parentTblCrc",
    "basePoseOffset",
    "inverseBasePoseOffset",
    "parentTblOffset",
    "lastChildTblOffset",
    "jointHandleTblOffset",
    "userChannelHandleTblOffset",
)


def _swap16(buffer: bytearray, offset: int, count: int) -> None:
    for index in range(count):
        position = offset + index * 2
        buffer[position], buffer[position + 1] = (
            buffer[position + 1],
            buffer[position],
        )


def _swap32(buffer: bytearray, offset: int, count: int) -> None:
    for index in range(count):
        position = offset + index * 4
        buffer[position:position + 4] = buffer[
            position:position + 4
        ][::-1]


def convert(source_bytes: bytes, *, scale: float = 1.0):
    """Return ``(cooked_bytes, census)`` for one Eternal skeleton."""

    (data_size,) = struct.unpack_from("<I", source_bytes, 0)
    blob = bytearray(source_bytes[4:4 + data_size])
    tail = source_bytes[4 + data_size:]

    values = {}
    offset = 0
    for field_name in ETERNAL_FIELDS:
        (values[field_name],) = struct.unpack_from("<H", blob, offset)
        offset += 2
    joint_weights = struct.unpack_from("<8H", blob, offset)
    offset += 16
    user_weights = struct.unpack_from("<8H", blob, offset)

    num_joints = values["numJoints"]
    num_channels = values["numUserChannels"]
    padded_joints = (num_joints + 7) & ~7
    padded_channels = (num_channels + 7) & ~7
    base_pose = values["basePoseOffset"]
    inverse_base_pose = values["inverseBasePoseOffset"]

    assert base_pose == 64, base_pose
    assert (
        values["parentTblOffset"] - base_pose
        == padded_joints * 0x28 + padded_channels * 4
    )
    assert len(blob) - inverse_base_pose == padded_joints * 48
    assert values["size"] == data_size == len(blob)

    # Some rigs store a counted joint index list (e.g. the two foot IK
    # joints) after the weights. The 2016 header has no pointer to it.
    # Keep the joints and all tracks. Only remove the validated index list
    # and realign the inverse matrices to the end of the weight tables.
    (index_offset,) = struct.unpack_from("<H", blob, offset + 16)
    if index_offset:
        weights_end = max(user_weights) + padded_channels
        if index_offset != weights_end or index_offset + 2 > inverse_base_pose:
            raise ValueError("unexpected skeleton joint index table offset")
        (count,) = struct.unpack_from("<H", blob, index_offset)
        end = index_offset + (count + 1) * 2
        if (end + 15) & ~15 != inverse_base_pose or any(blob[end:inverse_base_pose]):
            raise ValueError("unexpected skeleton joint index table length")
        indices = struct.unpack_from(f"<{count}H", blob, index_offset + 2)
        if any(j >= num_joints for j in indices):
            raise ValueError("joint index outside skeleton")
        aligned = (weights_end + 15) & ~15
        blob[weights_end:inverse_base_pose] = bytes(aligned - weights_end)
        values["inverseBasePoseOffset"] = inverse_base_pose = aligned
        values["size"] = len(blob)

    header = struct.pack(
        ">9H",
        values["size"],
        num_joints,
        num_channels,
        values["parentTblCrc"],
        values["basePoseOffset"],
        values["inverseBasePoseOffset"],
        values["parentTblOffset"],
        values["jointHandleTblOffset"],
        values["userChannelHandleTblOffset"],
    )
    header += struct.pack(">8H", *joint_weights)
    header += struct.pack(">8H", *user_weights)
    header += b"\x00" * 14
    assert len(header) == 64
    blob[0:64] = header

    unit_scale = UNITS_PER_METRE * scale
    translation_offset = base_pose + padded_joints * 0x1C
    for joint_index in range(padded_joints):
        x, y, z = struct.unpack_from(
            "<3f", blob, translation_offset + joint_index * 12
        )
        struct.pack_into(
            "<3f",
            blob,
            translation_offset + joint_index * 12,
            x * unit_scale,
            y * unit_scale,
            z * unit_scale,
        )
    for joint_index in range(padded_joints):
        matrix_offset = inverse_base_pose + joint_index * 48
        matrix = list(struct.unpack_from("<12f", blob, matrix_offset))
        for element in (3, 7, 11):
            matrix[element] *= unit_scale
        struct.pack_into("<12f", blob, matrix_offset, *matrix)

    _swap32(
        blob,
        base_pose,
        padded_joints * 10 + padded_channels,
    )
    _swap32(blob, inverse_base_pose, padded_joints * 12)
    _swap16(blob, values["parentTblOffset"], padded_joints)
    _swap16(blob, values["jointHandleTblOffset"], padded_joints)
    _swap16(
        blob,
        values["userChannelHandleTblOffset"],
        padded_channels,
    )

    names = []
    tail_offset = 0
    for _index in range(padded_joints + padded_channels):
        (length,) = struct.unpack_from("<I", tail, tail_offset)
        names.append(tail[tail_offset + 4:tail_offset + 4 + length])
        tail_offset += 4 + length
    channel_values = struct.unpack_from(
        "<%dI" % padded_channels, tail, tail_offset
    )
    assert tail_offset + padded_channels * 4 == len(tail), (
        "tail not fully accounted"
    )

    output = bytearray()
    output += M.MD6SKL_MAGIC
    output += struct.pack(">I", 0x5244B420)
    output += struct.pack(">I", len(blob))
    output += blob
    for name in names:
        output += struct.pack("<I", len(name)) + name
    output += struct.pack(">%dI" % padded_channels, *channel_values)
    output += M.MD6SKL_MAGIC
    return bytes(output), {
        "nj": num_joints,
        "nc": num_channels,
        "pj": padded_joints,
        "pc": padded_channels,
        "names": [name.decode() for name in names if name],
    }

