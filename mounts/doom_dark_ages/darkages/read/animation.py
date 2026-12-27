"""Read version 31 Dark Ages clips and adapt their channel directories to R1."""

from dataclasses import dataclass, replace
from itertools import accumulate
from math import isfinite
import struct

from mounts.sdk.doom2016.anim.anim_r1 import FS_FIELDS
from mounts.sdk.doom2016.anim.anim_tracks import WIDTH, _rle
from .streams import read_chunk, stream_id


@dataclass(frozen=True)
class Animation:
    skeleton: str
    skeleton_id: int
    scale: float
    bounds: tuple
    local_bounds: tuple
    frames: int
    rate: int
    flags: int
    deltas: tuple
    joint_maps: tuple
    constants: bytes
    constant_offsets: tuple
    frame_table: bytes
    frame_sets: tuple

    def translate_joint(self, joint, bind, delta):
        """Apply one parent-space displacement without changing any relative motion.

        R1 separates constants, frame-set starts and sparse keys. A stationary
        root may have no stored translation at all, even on a cinematic rig.
        """
        def translated(buf, at):
            xyz = struct.unpack_from("<3f", buf, at)
            struct.pack_into("<3f", buf, at, *(v + d for v, d in zip(xyz, delta, strict=True)))

        constants = bytearray(self.constants)
        offsets = list(self.constant_offsets)
        maps = list(self.joint_maps)
        blocks = list(self.frame_sets)
        if joint in maps[2]:
            translated(constants, offsets[2] + maps[2].index(joint) * 12)
        elif joint in maps[6]:
            index = maps[6].index(joint)
            for i, block in enumerate(blocks):
                row = bytearray(block)
                header = struct.unpack_from("<19H", row)
                width = (header[18] + 7) // 8
                bits = header[10] + index * width
                first = int.from_bytes(row[header[10]:bits], "little").bit_count()
                count = int.from_bytes(row[bits:bits+width], "little").bit_count()
                if header[6] + (first + count)*12 > header[7]:
                    raise ValueError("Root keys exceed the translation channel")
                translated(row, header[2] + 12*index)
                for j in range(first, first + count):
                    translated(row, header[6] + 12*j)
                blocks[i] = bytes(row)
        else:
            values = constants[offsets[2]:offsets[2] + 12*len(maps[2])]
            maps[2] = tuple(sorted((*maps[2], joint)))
            at = maps[2].index(joint)*12
            values[at:at] = struct.pack("<3f", *bind)
            translated(values, at)
            values.extend(bytes(-len(values) % 16))
            constants[offsets[2]:offsets[3]] = values
            offsets[3] = offsets[2] + len(values)

        return replace(self, constants=bytes(constants), constant_offsets=tuple(offsets),
                       joint_maps=tuple(maps), frame_sets=tuple(blocks))

    def translate_root(self, joint, bind, delta):
        clip = self.translate_joint(joint, bind, delta)
        def moved(bounds):
            return tuple(x + delta[i % 3] for i, x in enumerate(bounds))
        return replace(clip, bounds=moved(self.bounds), local_bounds=moved(self.local_bounds))

    def project(self, joints, channels):
        """Copy the original keys onto a target rig before narrowing joint indices to bytes."""
        orders, maps = [], []
        for i, source in enumerate(self.joint_maps):
            target = channels if i % 4 == 3 else joints
            ordered = sorted((target[j], ordinal) for ordinal, j in enumerate(source) if j in target)
            mapped = tuple(j for j, _ in ordered)
            if len(set(mapped)) != len(mapped):
                raise ValueError("Two source tracks map to the same target joint or user channel")
            if any(j < 0 or j > 255 for j in mapped):
                raise ValueError("Target animation joint or user channel is outside the unsigned byte range")
            orders.append([ordinal for _, ordinal in ordered])
            maps.append(mapped)

        widths = tuple(WIDTH[c] for c in "RSTU")
        def pick(data, offset, size, order):
            return b"".join(data[offset + j * size:offset + (j + 1) * size] for j in order)

        def align(data):
            return data + bytes(-len(data) % 16)

        parts = [align(pick(self.constants, offset, width, order))
                 for offset, width, order in zip(self.constant_offsets, widths, orders[:4], strict=True)]
        offsets = tuple(accumulate((len(p) for p in parts[:-1]), initial=0))
        blocks = []
        for data in self.frame_sets:
            src = struct.unpack_from("<19H", data)
            start, span = src[17:19]
            size = (span + 7) // 8
            first, keys, bits = [], [], []
            for i, (width, order) in enumerate(zip(widths, orders[4:], strict=True)):
                masks = [data[src[8+i] + j*size:src[8+i] + (j+1)*size]
                         for j in range(len(self.joint_maps[4+i]))]
                ends = list(accumulate((int.from_bytes(mask, "big").bit_count() for mask in masks), initial=0))
                if src[4+i] + ends[-1] * width > src[5+i]:
                    raise ValueError("Source animation keys exceed their channel")
                first.append(align(pick(data, src[i], width, order)))
                keys.append(align(b"".join(data[src[4+i] + width*ends[j]:src[4+i] + width*ends[j+1]] for j in order)))
                bits.append(b"".join(masks[j] for j in order))
            payload = first + keys + bits
            at = list(accumulate((len(p) for p in payload), initial=48))
            body = align(bytes(48) + b"".join(payload) + bytes(7))
            blocks.append((at[:12], start, span, body))
        frames = []
        for i, (at, start, span, body) in enumerate(blocks):
            next_at = [len(body) + pos for pos in blocks[i+1][0][:4]] if i+1 < len(blocks) else at[:4]
            fields = [*at, *next_at, len(body), start, span]
            if max(fields) > 65535:
                raise ValueError("Projected animation exceeds the target frame-set address range")
            frames.append(struct.pack("<19H", *fields) + body[38:])
        return replace(self, joint_maps=tuple(maps), constant_offsets=offsets,
                       constants=b"".join(parts), frame_sets=tuple(frames))

    def r1_blob(self, compatibility_word, remap_endian):
        """Convert the run directories and retain the source frame-set payloads."""
        remap = bytearray(struct.pack(remap_endian + "2H", 1, compatibility_word))
        tables = bytearray()
        for joints in self.joint_maps:
            remap.extend(struct.pack(remap_endian + "H", 20 + len(tables)))
            tables.extend(_rle(joints))
        remap.extend(tables)
        remap.extend(bytes(-len(remap) % 16))
        const_r = 0x90 + len(remap)
        offsets = [const_r + value for value in self.constant_offsets]
        frame_table = const_r + len(self.constants)
        offset_table = frame_table + len(self.frame_table)
        first = (offset_table + 2 * (len(self.frame_sets) + 1) + 15) & ~15
        entries = [first // 16]
        for data in self.frame_sets:
            entries.append(entries[-1] + len(data) // 16)
        if entries[-1] > 65535:
            raise ValueError("Source animation exceeds the 2016 frame-set address range")
        header = bytearray(first)
        next_size, = struct.unpack_from("<H", self.frame_sets[0], 8)
        struct.pack_into("<I13H", header, 8, entries[-1] * 16, first, self.flags, self.frames,
                         self.rate, len(self.frame_sets), frame_table, offset_table,
                         *offsets, next_size, 0)
        struct.pack_into("<24f", header, 0x28, *self.deltas)
        header[0x90:const_r] = remap
        header[const_r:frame_table] = self.constants
        header[frame_table:offset_table] = self.frame_table
        struct.pack_into("<" + "H" * len(entries), header, offset_table, *entries)
        blocks = []
        for data in self.frame_sets:
            fields = list(struct.unpack_from("<19H", data))
            bit_offsets = fields[8:12] + [len(data)]
            record = (fields[18] + 7) // 8
            output = bytearray(data)
            cursor = bit_offsets[0]
            for channel, (start, end) in enumerate(zip(bit_offsets, bit_offsets[1:])):
                size = len(self.joint_maps[4 + channel]) * record
                if start + size > end:
                    raise ValueError("Truncated Dark Ages channel key bits")
                fields[8 + channel] = cursor
                output[cursor:cursor + size] = data[start:start + size]
                cursor += size
            output[cursor:] = bytes(len(data) - cursor)
            struct.pack_into("<19H", output, 0, *fields)
            output[38:48] = b"_FRAMESET_"
            blocks.append(output)
        return b"".join((header, *blocks))


def _joint_runs(blob, end):
    if blob[0x90] != 0:
        raise ValueError("Unsupported Dark Ages joint index width")
    offsets = struct.unpack_from("<8H", blob, 0x91)
    if offsets[0] != 17 or list(offsets) != sorted(offsets):
        raise ValueError("Invalid animation joint map offsets")
    result = []
    for offset, limit in zip(offsets, (*offsets[1:], end - 0x90)):
        at = 0x90 + offset
        stop = 0x90 + limit
        if not at + 2 <= stop <= end:
            raise ValueError("Truncated animation joint map")
        header, = struct.unpack_from("<H", blob, at)
        count = header & 0x7fff
        width = 2 if header & 0x8000 else 1
        at += 2
        joints = []
        last = -1
        while len(joints) < count and at + 1 + width <= stop:
            length = blob[at]
            joint = int.from_bytes(blob[at + 1:at + 1 + width], "little")
            if length == 0 or joint <= last or joint + length > 1 << (8 * width):
                raise ValueError("Invalid animation joint run")
            last = joint + length - 1
            joints.extend(range(joint, joint + length))
            at += 1 + width
        if len(joints) != count or any(blob[at:stop]):
            raise ValueError("Invalid animation joint count or padding")
        result.append(tuple(joints))
    return tuple(result)


def _stream_sets(tail, count, fetch):
    if len(tail) < 4:
        raise ValueError("Truncated animation stream directory")
    banks, sets = struct.unpack_from("<2H", tail)
    if not banks or sets != count or len(tail) != 4 + 16 * banks + 4 * sets:
        raise ValueError("Invalid animation stream directory")
    if fetch is None:
        raise ValueError("Animation requires its mounted frame-set streams")
    offsets = struct.unpack_from(f"<{sets}H", tail, 4 + 16 * banks)
    owners = struct.unpack_from(f"<{sets}H", tail, 4 + 16 * banks + 2 * sets)
    records = struct.iter_unpack("<IIIHH", tail[4:4 + 16 * banks])
    result = []
    stored_offset = 0
    for index, (size, stored, start, rows, mode) in enumerate(records):
        at = len(result)
        if (not rows or not size or not stored or mode != 4 or start != stored_offset
                or owners[at:at + rows] != (index,) * rows):
            raise ValueError("Invalid animation stream bank")
        starts = offsets[at:at + rows]
        ends = (*starts[1:], size)
        if starts[0] != 0 or any(left % 16 or right % 16 or left >= right for left, right in zip(starts, ends)):
            raise ValueError("Invalid streamed frame-set offsets")
        raw = fetch(index, stored, size)
        if len(raw) != size:
            raise ValueError("Truncated animation stream bank")
        result.extend(raw[left:right] for left, right in zip(starts, ends))
        stored_offset += stored
    if len(result) != count:
        raise ValueError("Animation stream banks do not cover all frame sets")
    return result


def read_animation(catalog, asset):
    def fetch(index, stored, size):
        base = catalog.mount.family("common")[0].parent
        key = stream_id(asset.entry.stream_hash, 0, index)
        return catalog.decoder(read_chunk(base, key, stored), size, 2)

    return parse_animation(catalog.body(asset), fetch)


def parse_animation(body, fetch=None):
    if len(body) < 60:
        raise ValueError("Truncated Dark Ages animation")
    name_size, = struct.unpack_from("<I", body)
    cursor = 4 + name_size
    if name_size == 0 or cursor + 56 + 0xa1 > len(body):
        raise ValueError("Invalid animation skeleton name or data length")
    skeleton = body[4:cursor].decode("utf-8")
    extra_name, *bounds, size = struct.unpack_from("<I12fI", body, cursor)
    blob = body[cursor + 56:cursor + 56 + size]
    tail = body[cursor + 56 + size:]
    if len(blob) != size or len(tail) < 2:
        raise ValueError("truncated Dark Ages animation payload")
    if extra_name:
        raise ValueError(f"Unsupported animation binding {extra_name}")
    if len(blob) < 0xa1 or not all(map(isfinite, bounds)):
        raise ValueError("Invalid animation header or bounds")
    total, first, flags, frames, rate, source_id, dest_id = struct.unpack_from("<I4H2I", blob)
    (count, frame_table, weights, offset_table, *offsets, next_size) = struct.unpack_from("<9H", blob, 20)
    scale, = struct.unpack_from("<f", blob, 44)
    deltas = struct.unpack_from("<24f", blob, 48)
    frame_table_end = weights or offset_table
    if (total != len(blob) or not frames or not rate or not count or source_id != dest_id
            or not isfinite(scale) or scale <= 0 or not all(map(isfinite, deltas))
            or not 0xa1 <= offsets[0] <= offsets[1] <= offsets[2] <= offsets[3] <= frame_table
            or not frame_table + frames <= frame_table_end <= offset_table <= first <= total
            or (weights and weights + frames > offset_table)):
        raise ValueError("Unsupported Dark Ages animation tables")
    stream_masks = False
    if tail == b"\0\0":
        if offset_table + 4 * (count + 1) > first:
            raise ValueError("Truncated animation frame-set directory")
        entries = [x * 16 for x in struct.unpack_from(f"<{count + 1}I", blob, offset_table)]
        if entries[0] != first or entries[-1] != total or any(a >= b for a, b in zip(entries, entries[1:])):
            raise ValueError("Invalid animation frame-set directory")
        if weights:
            raw_ft = blob[frame_table:frame_table + frames]
            n_res = min(raw_ft)
            if max(raw_ft) >= count:
                raise ValueError("Invalid resident dual-table animation frame table")
            blocks = [blob[start:end] for start, end in zip(entries[n_res:], entries[n_res + 1:])]
            frame_table_bytes = bytes(b - n_res for b in raw_ft) + bytes(-frames % 16)
        else:
            blocks = [blob[start:end] for start, end in zip(entries, entries[1:])]
            frame_table_bytes = blob[frame_table:offset_table]
    elif weights:
        # Cineractive clips pair resident fallback frame sets (indexed by `weights`, 0..n_res-1)
        # with streamed full-detail frame sets in `tail` (indexed by `frame_table`, n_res..count-1).
        if len(tail) < 4:
            raise ValueError("Truncated animation stream directory")
        _, stream_count = struct.unpack_from("<2H", tail)
        n_res = count - stream_count
        if n_res < 1 or stream_count < 1 or offset_table + 4 * (n_res + 1) > first:
            raise ValueError("Invalid mixed resident and streamed animation directory")
        stream_blocks = _stream_sets(tail, stream_count, fetch)
        if sum(len(b) for b in stream_blocks) + first <= 65535 * 16:
            blocks = stream_blocks
            stream_masks = True
            raw_ft = blob[frame_table:frame_table + frames]
            if min(raw_ft) < n_res or max(raw_ft) >= count:
                raise ValueError("Invalid mixed animation streamed frame table")
            frame_table_bytes = bytes(b - n_res for b in raw_ft) + bytes(-frames % 16)
        else:
            entries = [x * 16 for x in struct.unpack_from(f"<{n_res + 1}I", blob, offset_table)]
            if entries[0] != first or entries[-1] != total or any(a >= b for a, b in zip(entries, entries[1:])):
                raise ValueError("Invalid resident fallback frame-set directory")
            blocks = [blob[start:end] for start, end in zip(entries, entries[1:])]
            frame_table_bytes = blob[weights:offset_table]
    else:
        if first != total:
            raise ValueError("Unsupported mixed resident and streamed animation frames")
        blocks = _stream_sets(tail, count, fetch)
        stream_masks = True
        frame_table_bytes = blob[frame_table:offset_table]
    frame_sets = []
    last_frame = 0
    runs = _joint_runs(blob, offsets[0])
    for data in blocks:
        if len(data) < 48:
            raise ValueError("Truncated animation frame set")
        fields = dict(zip(FS_FIELDS, struct.unpack_from("<19H", data)))
        sizes = [fields[k] for k in FS_FIELDS[:12]] + [len(data)]
        if (fields["totalSize"] != len(data) or fields["frameStart"] != last_frame
                or not fields["frameRange"] or sizes[0] != 48 or sizes != sorted(sizes)
                or (not frame_sets and not weights and fields["rangeR"] != next_size)):
            raise ValueError("Invalid animation frame-set offsets or span")
        if stream_masks:
            # Stream banks contain runtime-endian mask words; resident resource masks are in disk order.
            data = bytearray(data)
            width = (fields["frameRange"] + 7) // 8
            for i,channel in enumerate("RSTU"):
                if flags & (0x800 if channel == "U" else 0x400):
                    start = fields[channel+"Bits"]
                    for j in range(len(runs[4+i])):
                        at = start + j*width
                        data[at:at+width] = data[at:at+width][::-1]
            data = bytes(data)
        frame_sets.append(data)
        last_frame += fields["frameRange"]
    if last_frame != frames:
        raise ValueError("Frame sets do not cover the declared animation")
    return Animation(skeleton, source_id, scale, tuple(bounds[:6]), tuple(bounds[6:]), frames, rate,
                     flags, deltas, runs, blob[offsets[0]:frame_table],
                     tuple(x - offsets[0] for x in offsets),
                     frame_table_bytes, tuple(frame_sets))
