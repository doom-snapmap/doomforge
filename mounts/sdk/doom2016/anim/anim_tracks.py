"""Add joint tracks to a DOOM 2016 md6anim container.

The R1 transcoder (:mod:`doomforge.doom2016.anim.anim_r1`) carries Eternal's channel
streams verbatim, so a clip has exactly the tracks Eternal gave it.  A 2016
skeleton can need joints Eternal's does not have (the leg rig's target and pole
joints, :mod:`doomforge.doom2016.model.rig2016`); this module writes animated rotation,
scale and translation tracks for such joints into an existing clip.

Layout facts used (measured over the demon's 287 clips, and the rebuild of an
unchanged clip is byte-identical, :func:`rebuild`):

* the joint maps (eight run-length lists at blob 0x90: constant R/S/T/U, then
  animated R/S/T/U) list joints ascending; a new joint with a higher index than
  every joint of its map is the map's last ordinal, so its data is appended;
* every typed array of the header block and of a frame set starts on a 16-byte
  boundary; the four bit regions of a frame set follow each other unpadded and
  the frame set ends on the first 16-byte boundary at least seven bytes past
  the last bit record;
* a frame set's ``first`` arrays hold each animated joint's value at the set's
  first frame; a bit record (``(frameRange + 7) >> 3`` bytes per joint, most
  significant bit first) marks the frames 1..frameRange-1 that carry a key; the
  keys lie in the ``range`` arrays joint after joint; the value at
  ``frameRange`` is the next set's first value;
* ``nextR..nextU`` of a frame set are the next set's first-array offsets from
  this set's base (``totalSize + first*``), or the set's own for the last set;
  the header's ``nextSize`` is the offset of a set's first range array.

Rotations are smallest-three quaternions (:func:`quant3` inverts
:func:`doomforge.doom2016.anim.anim_frames.dequant3`); translations are floats in the
clip's units (2016 units in a 2016 clip).
"""

from __future__ import annotations

import math
import struct
from typing import Mapping, Sequence

from mounts.sdk.doom2016.anim.anim_frames import QO, QS, AnimBlob, dequant3
from mounts.sdk.doom2016.anim.anim_r1 import FS_FIELDS, HDR_U16, decompose_blob, parse_container, serialize_2016

MAP_KEYS = ("constR", "constS", "constT", "constU", "animR", "animS", "animT", "animU")
ALIGN = 16
TAIL = 7            # a frame set ends at least seven bytes past its last bit record


class AnimTrackError(ValueError):
    """The clip cannot take the requested tracks."""


def quant3(q: Sequence[float]) -> tuple[int, int, int]:
    """The three 16-bit words of a smallest-three quaternion (x, y, z, w)."""
    n = math.sqrt(sum(c * c for c in q)) or 1.0
    q = [c / n for c in q]
    drop = max(range(4), key=lambda i: abs(q[i]))
    if q[drop] < 0:
        q = [-c for c in q]
    index = (3 - drop) & 3
    words = []
    for k in range(3):
        c = q[(k - index) & 3]
        words.append(max(0, min(0x7FFF, int(round((c + QO) / QS)))))
    words[0] |= (index & 1) << 15
    words[1] |= (index >> 1) << 15
    return words[0], words[1], words[2]


def _rle(joints: Sequence[int]) -> bytes:
    """One joint map: the count, then (run length, first joint) pairs.

    DOOM 2016's R1 decoder uses bit 7 (0x80) of the run-length byte as a
    sentinel-fill opcode (no start-joint byte follows), so each contiguous
    joint run holds at most 127 joints.
    """
    if len(joints) > 255 or any(j > 255 for j in joints):
        raise AnimTrackError("a joint map holds at most 255 joints with indices below 256")
    out = bytearray([len(joints)])
    i = 0
    while i < len(joints):
        j = i
        while j + 1 < len(joints) and joints[j + 1] == joints[j] + 1 and (j - i + 1) < 127:
            j += 1
        out += bytes([j - i + 1, joints[i]])
        i = j + 1
    return bytes(out)


def _pad(data: bytes) -> bytes:
    return data + b"\x00" * (-len(data) % ALIGN)


def _keys(values: Sequence, start: int, frame_range: int, last: bool) -> list[int]:
    """Frames 1..frame_range-1 of a set that need a key: a frame whose value equals both neighbours'
    is left to the interpolation (the value at ``frame_range`` is the next set's first value)."""
    keep = []
    for p in range(1, frame_range):
        here, before = values[start + p], values[start + p - 1]
        if p + 1 < frame_range or not last:
            after = values[start + p + 1]
        else:
            after = here                                   # the last frame holds
        if here != before or here != after:
            keep.append(p)
    return keep


def _bits(positions: Sequence[int], record_bytes: int) -> bytes:
    record = bytearray(record_bytes)
    for p in positions:
        record[p >> 3] |= 0x80 >> (p & 7)
    return bytes(record)


def rebuild(body: bytes, rotations: Mapping[int, Sequence[Sequence[float]]] | None = None,
            translations: Mapping[int, Sequence[Sequence[float]]] | None = None, *,
            scales: Mapping[int, Sequence[Sequence[float]]] | None = None) -> bytes:
    """``body`` (a 2016 md6anim container) with an animated rotation track for every joint of
    ``rotations`` ({joint: one quaternion per frame}) and an animated translation track for every
    joint of ``translations``. Local ``scales`` and translations each take one (x, y, z) per frame.
    With no new tracks, the container is
    rebuilt unchanged (byte-identical: the layout rules this module writes by are the file's own)."""
    rotations = dict(rotations or {})
    translations = dict(translations or {})
    scales = dict(scales or {})
    container = parse_container(body)
    blob = container["blob"]
    anim = AnimBlob(blob, ">")
    segs = {tag: (kind, values) for tag, kind, values in decompose_blob(blob, ">")}
    header = dict(zip(HDR_U16, segs["hdr.u16"][1]))
    frames = header["numFrames"]
    if header["jointWeightsOffset"]:
        raise AnimTrackError("a clip with a joint weight table is not supported")
    for name, tracks, key in (("rotation", rotations, "R"), ("translation", translations, "T"), ("scale", scales, "S")):
        taken = set(anim.maps["const" + key]) | set(anim.maps["anim" + key])
        top = max(anim.maps["anim" + key], default=-1)
        for joint, values in tracks.items():
            if joint in taken:
                raise AnimTrackError(f"joint {joint} already has a {name} track")
            if joint <= top:
                raise AnimTrackError(f"joint {joint} lies below the clip's last animated {name} joint {top}")
            if len(values) != frames:
                raise AnimTrackError(f"joint {joint}: {len(values)} {name} values for {frames} frames")
    new_r, new_t = sorted(rotations), sorted(translations)
    rq = {j: [quant3(q) for q in rotations[j]] for j in new_r}
    tv = {j: [tuple(struct.unpack(">3f", struct.pack(">3f", *v))) for v in translations[j]] for j in new_t}
    sv = {j: [struct.unpack(">3f", struct.pack(">3f", *v)) for v in scales[j]] for j in sorted(scales)}

    # ---- the header block: the joint maps grow, everything behind them moves by whole 16-byte steps
    maps = {k: list(anim.maps[k]) for k in MAP_KEYS}
    maps["animR"] += new_r
    maps["animS"] += list(sv)
    maps["animT"] += new_t
    remap_old = bytes(segs["remap"][1])
    remap = bytearray(struct.pack(">H", 1) + remap_old[2:4])
    offset = 4 + 16
    tables = b""
    for k in MAP_KEYS:
        remap += struct.pack(">H", offset + len(tables))
        tables += _rle(maps[k])
    remap = _pad(b"\x00" * 0x90 + bytes(remap) + tables)[0x90:]
    # An unchanged shared clip retains every skeleton's map. Edited tracks
    # address only the primary skeleton, as do the retargeted tracks below.
    if not new_r and not new_t and not sv and struct.unpack_from(">H", remap_old)[0] > 1:
        remap = remap_old
    if not new_r and not new_t and not sv and remap != remap_old:
        raise AnimTrackError("the clip's joint maps are not in the layout this module writes")

    def raw(tag: str) -> bytes:
        kind, values = segs[tag]
        if kind == "raw":
            return bytes(values)
        code = {"u16": "H", "u32": "I", "f32": "f"}[kind]
        return struct.pack(">%d%s" % (len(values), code), *values)

    const_r = 0x90 + len(remap)
    const_s = const_r + len(raw("const.R"))
    const_t = const_s + len(raw("const.S"))
    const_u = const_t + len(raw("const.T"))
    set_table = const_u + len(raw("const.U"))
    offset_table = set_table + len(raw("frameSetTbl"))
    count = header["numFrameSets"]
    table_end = offset_table + 2 * (count + 1)
    old_end = header["frameSetOffsetTblOffset"] + 2 * (count + 1)
    first_block = table_end + (-table_end % ALIGN) + (header["size"] - (old_end + (-old_end % ALIGN)))

    # ---- the frame sets
    sets = []
    for i in range(count):
        f = dict(zip(FS_FIELDS, segs["fs%d.hdr" % i][1]))
        start, span, last = f["frameStart"], f["frameRange"], i == count - 1
        record = (span + 7) >> 3
        def extend(channel, incoming, form):
            width = struct.calcsize(form)
            old_count = len(anim.maps["anim" + channel])
            bits = raw(f"fs{i}.{channel}Bits")
            keys = sum(1 for j in range(old_count) for p in range(1, span)
                       if bits[j * record + (p >> 3)] & (0x80 >> (p & 7)))
            initial = raw(f"fs{i}.first{channel}")[:old_count * width]
            keyed = raw(f"fs{i}.range{channel}")[:keys * width]
            for track in incoming.values():
                keep = _keys(track, start, span, last)
                initial += struct.pack(form, *track[start])
                keyed += b"".join(struct.pack(form, *track[start + p]) for p in keep)
                bits += _bits(keep, record)
            return _pad(initial), _pad(keyed), bits

        first_r, range_r, bits_r = extend("R", rq, ">3H")
        first_s, range_s, bits_s = extend("S", sv, ">3f")
        first_t, range_t, bits_t = extend("T", tv, ">3f")
        parts = [first_r, first_s, first_t, raw("fs%d.firstU" % i),
                 range_r, range_s, range_t, raw("fs%d.rangeU" % i)]
        bits = bits_r + bits_s + bits_t
        # the U bit region runs to the set's end: its records (none without animated user channels), then
        # the padding to the 16-byte boundary
        u_bits = raw("fs%d.UBits" % i)[: len(anim.maps["animU"]) * record]
        offsets, at = [], 48
        for part in parts:
            offsets.append(at)
            at += len(part)
        r_bits_at = at
        s_bits_at = r_bits_at + len(bits_r)
        t_bits_at = s_bits_at + len(bits_s)
        u_bits_at = t_bits_at + len(bits_t)
        total = u_bits_at + len(u_bits) + TAIL
        total += -total % ALIGN
        body_i = b"".join(parts) + bits + u_bits
        body_i += b"\x00" * (total - 48 - len(body_i))
        sets.append({"offsets": offsets, "bits": (r_bits_at, s_bits_at, t_bits_at, u_bits_at), "total": total,
                     "start": start, "span": span, "mark": raw("fs%d.mark" % i), "body": body_i})
    out_sets = b""
    entries = [first_block // ALIGN]
    for i, s in enumerate(sets):
        first = s["offsets"][:4]
        nxt = first if i == count - 1 else [s["total"] + o for o in first]
        fields = s["offsets"] + list(s["bits"]) + nxt + [s["total"], s["start"], s["span"]]
        if max(fields) > 0xFFFF:
            raise AnimTrackError("a frame set grows past 65535 bytes")
        out_sets += struct.pack(">19H", *fields) + s["mark"] + s["body"]
        entries.append(entries[-1] + s["total"] // ALIGN)
    if max(entries) > 0xFFFF:
        raise AnimTrackError("the clip grows past the frame set offset table's range")

    header.update(size=first_block, frameSetTblOffset=set_table, frameSetOffsetTblOffset=offset_table,
                  constROffset=const_r, constSOffset=const_s, constTOffset=const_t, constUOffset=const_u,
                  nextSize=sets[0]["offsets"][4])
    head = (raw("hdr.secptr") + b"\x00\x00\x00\x00" + struct.pack(">13H", *(header[k] for k in HDR_U16)) + raw("hdr.pad0")
            + raw("hdr.startDelta") + raw("hdr.endDelta") + raw("hdr.pad1") + remap + raw("const.R") + raw("const.S")
            + raw("const.T") + raw("const.U") + raw("frameSetTbl") + struct.pack(">%dH" % (count + 1), *entries))
    head += b"\x00" * (first_block - len(head))
    new_blob = bytearray(head + out_sets)
    struct.pack_into(">I", new_blob, 8, len(new_blob))
    from .framesets import native_framesets

    result = serialize_2016(container["ts_anim"], container["ts_skel"], container["skel"], container["tb"],
                            container["nb"], bytes(new_blob), container["trailing"])
    return native_framesets(result) if rotations or translations or scales else result


#: bytes per joint of a constant or first value, and of a key, per channel (rotation: three u16 words; scale and
#: translation: three f32; user channel: one f32)
WIDTH = {"R": 6, "S": 12, "T": 12, "U": 4}


def retarget(body: bytes, joint_map: Mapping[int, int], skeleton: bytes | None = None,
             check: int | None = None, *, channels: str = "RSTU") -> bytes:
    """``body`` (a 2016 md6anim container) with its tracks moved to other joint indices: the track of joint ``j`` is
    the track of joint ``joint_map[j]`` of the clip written; a joint ``joint_map`` does not name loses its tracks
    (the skeleton it plays on has no such joint).  The values (constants, first values, keys and key bits) are the
    clip's own, byte for byte; only the joint maps, the order of each joint's data and the layout behind them
    change, by the rules :func:`rebuild` writes by.  ``skeleton``: the skeleton name the container carries;
    ``check``: the skeleton's parent-table check word (the engine compares the clip's with the skeleton's).

    By default every channel is carried. A rig that recomputes rotations and translations can retain the original
    scale and user channels with channels="SU". A joint weight table or two tracks mapped to one joint are refused."""
    container = parse_container(body)
    blob = container["blob"]
    anim = AnimBlob(blob, ">")
    segs = {tag: (kind, values) for tag, kind, values in decompose_blob(blob, ">")}
    header = dict(zip(HDR_U16, segs["hdr.u16"][1]))
    if header["jointWeightsOffset"]:
        raise AnimTrackError("a clip with a joint weight table is not supported")

    def raw(tag: str) -> bytes:
        kind, values = segs[tag]
        if kind == "raw":
            return bytes(values)
        code = {"u16": "H", "u32": "I", "f32": "f"}[kind]
        return struct.pack(">%d%s" % (len(values), code), *values)

    order: dict[str, list[tuple[int, int]]] = {}
    for k in MAP_KEYS:
        rows = sorted((joint_map[j], i) for i, j in enumerate(anim.maps[k]) if j in joint_map and k[-1] in channels)
        if len({new for new, _old in rows}) != len(rows):
            raise AnimTrackError(f"two joints of the {k} map go to one joint")
        order[k] = rows

    # ---- the header block: the remap words, the joint maps, the constant tables
    remap_old = bytes(segs["remap"][1])
    remap = bytearray(struct.pack(">H", 1) + remap_old[2:4])
    if check is not None:
        struct.pack_into(">H", remap, 2, check)
    offset = 4 + 16
    tables = b""
    for k in MAP_KEYS:
        remap += struct.pack(">H", offset + len(tables))
        tables += _rle([new for new, _old in order[k]])
    remap = _pad(b"\x00" * 0x90 + bytes(remap) + tables)[0x90:]

    def pick(data: bytes, width: int, rows: list[tuple[int, int]]) -> bytes:
        return b"".join(data[i * width:(i + 1) * width] for _new, i in rows)

    consts = {c: _pad(pick(raw("const." + c), WIDTH[c], order["const" + c])) for c in "RSTU"}
    const_r = 0x90 + len(remap)
    const_s = const_r + len(consts["R"])
    const_t = const_s + len(consts["S"])
    const_u = const_t + len(consts["T"])
    set_table = const_u + len(consts["U"])
    offset_table = set_table + len(raw("frameSetTbl"))
    count = header["numFrameSets"]
    table_end = offset_table + 2 * (count + 1)
    old_end = header["frameSetOffsetTblOffset"] + 2 * (count + 1)
    first_block = table_end + (-table_end % ALIGN) + (header["size"] - (old_end + (-old_end % ALIGN)))

    # ---- the frame sets: each animated joint's first value, keys and key bits, in the new joint order
    sets = []
    for i in range(count):
        f = dict(zip(FS_FIELDS, segs["fs%d.hdr" % i][1]))
        start, span = f["frameStart"], f["frameRange"]
        record = (span + 7) >> 3
        out: dict[str, tuple[bytes, bytes, bytes]] = {}
        for c in "RSTU":
            n = len(anim.maps["anim" + c])
            w = WIDTH[c]
            bits = raw("fs%d.%sBits" % (i, c))[: n * record]
            counts = [sum(1 for p in range(1, span) if bits[j * record + (p >> 3)] & (0x80 >> (p & 7)))
                      for j in range(n)]
            starts = [sum(counts[:j]) for j in range(n)]
            first, keys = raw("fs%d.first%s" % (i, c)), raw("fs%d.range%s" % (i, c))
            out[c] = (pick(first, w, order["anim" + c]),
                      b"".join(keys[starts[j] * w:(starts[j] + counts[j]) * w] for _new, j in order["anim" + c]),
                      b"".join(bits[j * record:(j + 1) * record] for _new, j in order["anim" + c]))
        for c in "SU":
            if not anim.maps["anim" + c] and (raw("fs%d.first%s" % (i, c)) or raw("fs%d.range%s" % (i, c))):
                raise AnimTrackError(f"frame set {i} holds {c} data without animated joints")
        parts = [_pad(out[c][0]) for c in "RSTU"] + [_pad(out[c][1]) for c in "RSTU"]
        offsets, at = [], 48
        for part in parts:
            offsets.append(at)
            at += len(part)
        r_bits_at = at
        s_bits_at = r_bits_at + len(out["R"][2])
        t_bits_at = s_bits_at + len(out["S"][2])
        u_bits_at = t_bits_at + len(out["T"][2])
        total = u_bits_at + len(out["U"][2]) + TAIL
        total += -total % ALIGN
        body_i = b"".join(parts) + b"".join(out[c][2] for c in "RSTU")
        body_i += b"\x00" * (total - 48 - len(body_i))
        sets.append({"offsets": offsets, "bits": (r_bits_at, s_bits_at, t_bits_at, u_bits_at), "total": total,
                     "start": start, "span": span, "mark": raw("fs%d.mark" % i), "body": body_i})
    out_sets = b""
    entries = [first_block // ALIGN]
    for i, s in enumerate(sets):
        first = s["offsets"][:4]
        nxt = first if i == count - 1 else [s["total"] + o for o in first]
        fields = s["offsets"] + list(s["bits"]) + nxt + [s["total"], s["start"], s["span"]]
        if max(fields) > 0xFFFF:
            raise AnimTrackError("a frame set grows past 65535 bytes")
        out_sets += struct.pack(">19H", *fields) + s["mark"] + s["body"]
        entries.append(entries[-1] + s["total"] // ALIGN)
    if max(entries) > 0xFFFF:
        raise AnimTrackError("the clip grows past the frame set offset table's range")

    header.update(size=first_block, frameSetTblOffset=set_table, frameSetOffsetTblOffset=offset_table,
                  constROffset=const_r, constSOffset=const_s, constTOffset=const_t, constUOffset=const_u,
                  nextSize=sets[0]["offsets"][4])
    head = (raw("hdr.secptr") + b"\x00\x00\x00\x00" + struct.pack(">13H", *(header[k] for k in HDR_U16)) + raw("hdr.pad0")
            + raw("hdr.startDelta") + raw("hdr.endDelta") + raw("hdr.pad1") + remap + consts["R"] + consts["S"]
            + consts["T"] + consts["U"] + raw("frameSetTbl") + struct.pack(">%dH" % (count + 1), *entries))
    head += b"\x00" * (first_block - len(head))
    new_blob = bytearray(head + out_sets)
    struct.pack_into(">I", new_blob, 8, len(new_blob))
    return serialize_2016(container["ts_anim"], container["ts_skel"],
                          container["skel"] if skeleton is None else skeleton, container["tb"],
                          container["nb"], bytes(new_blob), container["trailing"])


def sample(body: bytes) -> list[tuple[dict[int, list[float]], dict[int, list[float]]]]:
    """Every frame of a 2016 clip as ({joint: quaternion}, {joint: translation}), constants included."""
    from mounts.sdk.doom2016.anim.anim_frames import decode_frame

    blob = AnimBlob(parse_container(body)["blob"], ">")
    const_r = {j: dequant3(*blob.constR[3 * i:3 * i + 3])[0] for i, j in enumerate(blob.maps["constR"])}
    const_t = {j: list(blob.constT[3 * i:3 * i + 3]) for i, j in enumerate(blob.maps["constT"])}
    out = []
    for frame in range(blob.h["numFrames"]):
        r, t = decode_frame(blob, frame, "msb_stored", "contiguous")
        rr = dict(const_r)
        rr.update(r)
        tt = dict(const_t)
        tt.update(t)
        out.append((rr, tt))
    return out


__all__ = ["AnimTrackError", "quant3", "rebuild", "retarget", "sample"]
