"""Maintained md6anim R1 codec and Eternal-to-DOOM-2016 transcoder.

The channel bitstreams are preserved verbatim. Typed regions are converted
from Eternal little endian to DOOM 2016 big endian, and translation data is
rescaled from meters to 2016 units.
"""

from __future__ import annotations

import struct

from mounts.sdk.doom2016.units import UNITS_PER_METRE

MAGIC = b"\x26\x02\x41\x4d"

# The decoder narrows the padded skeleton count to one byte before reading bone tracks.
JOINT_ALIGNMENT = 8
MAX_PLAYBACK_JOINTS = (0xff // JOINT_ALIGNMENT) * JOINT_ALIGNMENT


def require_playback_joints(count, model):
    if count < 1:
        raise ValueError(f"{model} has no joints to animate.")
    if count > MAX_PLAYBACK_JOINTS:
        raise ValueError(f"{model} needs {count} joints in one playback role. "
                         f"The stock DOOM 2016 R1 decoder can animate {MAX_PLAYBACK_JOINTS} joints per role.")


FS_FIELDS = [
    "firstR",
    "firstS",
    "firstT",
    "firstU",
    "rangeR",
    "rangeS",
    "rangeT",
    "rangeU",
    "RBits",
    "SBits",
    "TBits",
    "UBits",
    "nextR",
    "nextS",
    "nextT",
    "nextU",
    "totalSize",
    "frameStart",
    "frameRange",
]
HDR_U16 = [
    "size",
    "flags",
    "numFrames",
    "frameRate",
    "numFrameSets",
    "frameSetTblOffset",
    "frameSetOffsetTblOffset",
    "constROffset",
    "constSOffset",
    "constTOffset",
    "constUOffset",
    "nextSize",
    "jointWeightsOffset",
]


class R:
    """Small endian-aware primitive reader/writer used by the segment codec."""

    def __init__(self, endian):
        self.e = endian

    def u16(self, buffer, offset):
        return struct.unpack_from(self.e + "H", buffer, offset)[0]

    def u32(self, buffer, offset):
        return struct.unpack_from(self.e + "I", buffer, offset)[0]

    def u16a(self, buffer, offset, count):
        if not count:
            return []
        return list(
            struct.unpack_from(
                self.e + "%dH" % count, buffer, offset
            )
        )

    def f32a(self, buffer, offset, count):
        if not count:
            return []
        return list(
            struct.unpack_from(
                self.e + "%df" % count, buffer, offset
            )
        )

    def pk(self, kind, values):
        if kind == "raw":
            return bytes(values)
        code = {"u16": "H", "u32": "I", "f32": "f"}[kind]
        return struct.pack(
            self.e + "%d" % len(values) + code, *values
        )


def decompose_blob(blob, endian):
    """Split an R1 data blob into contiguous typed and raw segments."""

    reader = R(endian)
    segments = []
    position = [0]

    def emit(tag, kind, start, end, values):
        assert start == position[0], (
            "GAP/overlap at %s: 0x%x != pos 0x%x"
            % (tag, start, position[0])
        )
        segments.append([tag, kind, values])
        position[0] = end

    emit("hdr.secptr", "raw", 0, 8, blob[0:8])
    emit(
        "hdr.totalSize",
        "u32",
        8,
        0xC,
        [reader.u32(blob, 8)],
    )
    emit(
        "hdr.u16",
        "u16",
        0xC,
        0x26,
        reader.u16a(blob, 0xC, 13),
    )
    emit("hdr.pad0", "raw", 0x26, 0x28, blob[0x26:0x28])
    emit(
        "hdr.startDelta",
        "f32",
        0x28,
        0x58,
        reader.f32a(blob, 0x28, 12),
    )
    emit(
        "hdr.endDelta",
        "f32",
        0x58,
        0x88,
        reader.f32a(blob, 0x58, 12),
    )
    emit("hdr.pad1", "raw", 0x88, 0x90, blob[0x88:0x90])

    header = dict(
        zip(HDR_U16, reader.u16a(blob, 0xC, 13))
    )
    const_r = header["constROffset"]
    const_s = header["constSOffset"]
    const_t = header["constTOffset"]
    const_u = header["constUOffset"]
    joint_weights = header["jointWeightsOffset"]
    frameset_table = header["frameSetTblOffset"]
    offset_table = header["frameSetOffsetTblOffset"]
    frameset_count = header["numFrameSets"]
    const_u_end = (
        joint_weights if joint_weights else frameset_table
    )

    emit("remap", "raw", 0x90, const_r, blob[0x90:const_r])
    emit(
        "const.R",
        "u16",
        const_r,
        const_s,
        reader.u16a(blob, const_r, (const_s - const_r) // 2),
    )
    emit(
        "const.S",
        "f32",
        const_s,
        const_t,
        reader.f32a(blob, const_s, (const_t - const_s) // 4),
    )
    emit(
        "const.T",
        "f32",
        const_t,
        const_u,
        reader.f32a(blob, const_t, (const_u - const_t) // 4),
    )
    emit(
        "const.U",
        "f32",
        const_u,
        const_u_end,
        reader.f32a(
            blob, const_u, (const_u_end - const_u) // 4
        ),
    )
    emit(
        "frameSetTbl",
        "raw",
        const_u_end,
        offset_table,
        blob[const_u_end:offset_table],
    )
    table_end = offset_table + 2 * (frameset_count + 1)
    entries = reader.u16a(
        blob, offset_table, frameset_count + 1
    )
    emit(
        "frameSetOffTbl",
        "u16",
        offset_table,
        table_end,
        entries,
    )
    first_block = entries[0] * 0x10
    emit(
        "pad.preblock",
        "raw",
        table_end,
        first_block,
        blob[table_end:first_block],
    )

    for index in range(frameset_count):
        base = entries[index] * 0x10
        values = reader.u16a(blob, base, 19)
        frame = dict(zip(FS_FIELDS, values))
        emit(
            "fs%d.hdr" % index,
            "u16",
            base,
            base + 38,
            values,
        )
        emit(
            "fs%d.mark" % index,
            "raw",
            base + 38,
            base + 48,
            blob[base + 38:base + 48],
        )

        def segment(name, kind, start, end, width):
            absolute_start = base + start
            absolute_end = base + end
            if kind == "u16":
                data = reader.u16a(
                    blob,
                    absolute_start,
                    (end - start) // width,
                )
            elif kind == "f32":
                data = reader.f32a(
                    blob,
                    absolute_start,
                    (end - start) // width,
                )
            else:
                data = blob[absolute_start:absolute_end]
            emit(
                name,
                kind,
                absolute_start,
                absolute_end,
                data,
            )

        segment(
            "fs%d.firstR" % index,
            "u16",
            frame["firstR"],
            frame["firstS"],
            2,
        )
        segment(
            "fs%d.firstS" % index,
            "f32",
            frame["firstS"],
            frame["firstT"],
            4,
        )
        segment(
            "fs%d.firstT" % index,
            "f32",
            frame["firstT"],
            frame["firstU"],
            4,
        )
        segment(
            "fs%d.firstU" % index,
            "f32",
            frame["firstU"],
            frame["rangeR"],
            4,
        )
        segment(
            "fs%d.rangeR" % index,
            "u16",
            frame["rangeR"],
            frame["rangeS"],
            2,
        )
        segment(
            "fs%d.rangeS" % index,
            "f32",
            frame["rangeS"],
            frame["rangeT"],
            4,
        )
        segment(
            "fs%d.rangeT" % index,
            "f32",
            frame["rangeT"],
            frame["rangeU"],
            4,
        )
        segment(
            "fs%d.rangeU" % index,
            "f32",
            frame["rangeU"],
            frame["RBits"],
            4,
        )
        segment(
            "fs%d.RBits" % index,
            "raw",
            frame["RBits"],
            frame["SBits"],
            1,
        )
        segment(
            "fs%d.SBits" % index,
            "raw",
            frame["SBits"],
            frame["TBits"],
            1,
        )
        segment(
            "fs%d.TBits" % index,
            "raw",
            frame["TBits"],
            frame["UBits"],
            1,
        )
        segment(
            "fs%d.UBits" % index,
            "raw",
            frame["UBits"],
            frame["totalSize"],
            1,
        )

    assert position[0] == len(blob), (
        "uncovered: pos=0x%x len=0x%x"
        % (position[0], len(blob))
    )
    return segments


def recompose_blob(segments, endian):
    reader = R(endian)
    return b"".join(
        reader.pk(kind, values)
        for _tag, kind, values in segments
    )


def seg_get(segments, tag):
    for segment in segments:
        if segment[0] == tag:
            return segment
    return None


def parse_container(buffer):
    """Parse a DOOM 2016 big-endian md6anim container."""

    assert buffer[:4] == MAGIC
    offset = 4
    timestamp_anim = struct.unpack_from(">I", buffer, offset)[0]
    offset += 4
    timestamp_skel = struct.unpack_from(">I", buffer, offset)[0]
    offset += 4
    name_length = struct.unpack_from("<I", buffer, offset)[0]
    offset += 4
    skeleton = buffer[offset:offset + name_length]
    offset += name_length
    translation_bounds = struct.unpack_from(
        ">6h", buffer, offset
    )
    offset += 12
    normalized_bounds = struct.unpack_from(
        ">6h", buffer, offset
    )
    offset += 12
    total = struct.unpack_from(">I", buffer, offset)[0]
    offset += 4
    return {
        "ts_anim": timestamp_anim,
        "ts_skel": timestamp_skel,
        "skel": skeleton,
        "tb": translation_bounds,
        "nb": normalized_bounds,
        "total": total,
        "blob": buffer[offset:offset + total],
        "trailing": buffer[offset + total:],
    }


def serialize_2016(
    ts_anim,
    ts_skel,
    skel,
    tb,
    nb,
    blob,
    trailing=b"\x00\x00",
):
    output = bytearray(MAGIC)
    output += struct.pack(">I", ts_anim)
    output += struct.pack(">I", ts_skel)
    output += struct.pack("<I", len(skel)) + skel
    output += struct.pack(">6h", *tb)
    output += struct.pack(">6h", *nb)
    output += struct.pack(">I", len(blob)) + blob
    output += trailing
    return bytes(output)


def parse_eternal(buffer):
    """Parse a headerless Eternal little-endian md6anim container."""

    name_length = struct.unpack_from("<I", buffer, 0)[0]
    skeleton = buffer[4:4 + name_length]
    offset = 4 + name_length
    translation_bounds = struct.unpack_from(
        "<6f", buffer, offset
    )
    offset += 24
    normalized_bounds = struct.unpack_from("<6f", buffer, offset)
    offset += 24
    total = struct.unpack_from("<I", buffer, offset)[0]
    offset += 4
    return {
        "skel": skeleton,
        "tb": translation_bounds,
        "nb": normalized_bounds,
        "total": total,
        "blob": buffer[offset:offset + total],
        "trailing": buffer[offset + total:],
    }


def _reverse_records(raw, record_bytes):
    if record_bytes <= 1 or not raw:
        return raw
    count = len(raw) // record_bytes
    output = bytearray(raw)
    for index in range(count):
        start = index * record_bytes
        output[start:start + record_bytes] = output[
            start:start + record_bytes
        ][::-1]
    return bytes(output)


def encode_r1_to_2016(
    eternal,
    new_skel_name,
    ts_anim=0xFFFFFFFF,
    ts_skel=0xFFFFFFFF,
    reverse_bits=False,
    unit_scale=UNITS_PER_METRE,
):
    """Encode one little-endian, metre-space R1 animation as a 2016 container."""

    segments = decompose_blob(eternal["blob"], "<")
    header_segment = seg_get(segments, "hdr.u16")
    header = dict(zip(HDR_U16, header_segment[2]))
    frame_ranges = {}
    for index in range(header["numFrameSets"]):
        segment = seg_get(segments, "fs%d.hdr" % index)
        frame_ranges[index] = dict(
            zip(FS_FIELDS, segment[2])
        )["frameRange"]

    flags = header["flags"]
    reverse_rst = bool(flags & 0x400)
    reverse_u = bool(flags & 0x800)
    for segment in segments:
        tag, _kind, values = segment
        if tag == "remap":
            count = struct.unpack_from("<H", bytes(values))[0]
            words = 1 + 9 * count
            header_words = struct.unpack_from(f"<{words}H", bytes(values))
            segment[2] = struct.pack(f">{words}H", *header_words) + bytes(values[2 * words:])
        elif (
            tag == "const.T"
            or tag.endswith(".firstT")
            or tag.endswith(".rangeT")
        ):
            segment[2] = [value * unit_scale for value in values]
        elif tag in ("hdr.startDelta", "hdr.endDelta"):
            # Each delta is a joint transform: rotation quaternion [0..3],
            # scale [4..6] plus pad [7], translation [8..10] plus pad [11].
            # Only the translation is a length (metres -> units). Shipped
            # 2016 clips confirm the layout: cyberdemon walkforward ends at
            # [.., 220, 0, 0, 0] with its origin joint at x = 220 units on the
            # last frame; turn90left carries quaternion (0, 0, .707, .707).
            # Scaling [0..2] corrupted every turning clip's end rotation.
            segment[2] = [
                value * unit_scale if 8 <= index <= 10 else value
                for index, value in enumerate(values)
            ]
        elif reverse_bits and tag.endswith("Bits"):
            channel = tag[-5]
            if (
                channel in "RST" and reverse_rst
            ) or (channel == "U" and reverse_u):
                index = int(tag.split(".")[0][2:])
                record_bytes = (
                    frame_ranges[index] + 7
                ) >> 3
                segment[2] = list(
                    _reverse_records(
                        bytes(values), record_bytes
                    )
                )

    blob = recompose_blob(segments, ">")

    def short_bounds(bounds):
        return tuple(
            max(
                -32768,
                min(32767, int(round(value * unit_scale))),
            )
            for value in bounds
        )

    trailing = (
        eternal["trailing"]
        if len(eternal["trailing"]) == 2
        else b"\x00\x00"
    )
    from .framesets import native_framesets

    return native_framesets(serialize_2016(
        ts_anim,
        ts_skel,
        new_skel_name,
        short_bounds(eternal["tb"]),
        short_bounds(eternal["nb"]),
        blob,
        trailing,
    ))


convert_eternal_to_2016 = encode_r1_to_2016


def roundtrip(path, endian=">"):
    with open(path, "rb") as source:
        buffer = source.read()
    container = parse_container(buffer)
    segments = decompose_blob(container["blob"], endian)
    return (
        recompose_blob(segments, endian) == container["blob"],
        len(container["blob"]),
        len(segments),
    )
