"""BFG PC resource tables and binary MD5 / image readers.

Read against the eight Lost Mission maps. The container's strings use little
endian lengths, its directory and the model counts are big endian. MD5
positions and animated components are raw little endian floats.
"""
from dataclasses import dataclass
from pathlib import Path
import re
import struct
import zlib

import numpy as np
from PIL import Image

from .md5_read import Mesh, Motion, Surface, _quat
from .read import entities
from mounts.sdk.doom2016.model.rig2016 import qmul


def weapon_inventory(path):
    """File_Resource.cpp uses big-endian ranges but little-endian string lengths."""
    size = path.stat().st_size
    with path.open("rb") as stream:
        magic, offset, length = struct.unpack(">III", stream.read(12))
        if magic != 0xd000000d or offset < 12 or offset + length > size or length < 4:
            raise ValueError(f"Invalid BFG directory in {path.name}")
        stream.seek(offset)
        count, = struct.unpack(">I", stream.read(4))
        entries = []
        for _ in range(count):
            n, = struct.unpack("<I", stream.read(4))
            if n > offset + length - stream.tell() - 8:
                raise ValueError(f"Truncated BFG filename in {path.name}")
            name = stream.read(n).decode("latin1").lower()
            start, span = struct.unpack(">II", stream.read(8))
            if start + span > size:
                raise ValueError(f"Invalid BFG payload for {name}")
            if re.fullmatch(r"def/weapon_.*\.def", name):
                entries.append((name, start, span))
        if stream.tell() != offset + length:
            raise ValueError(f"BFG directory length mismatch in {path.name}")
        result = {}
        for name, start, span in entries:
            stream.seek(start)
            data = entities(stream.read(span).decode("latin1").replace("\r", ""))
            for key, fields in data.items():
                if key.startswith("weapon_"):
                    result[key] = fields
        return result


class Reader:
    def __init__(self, data):
        self.data = memoryview(data)
        self.pos = 0

    def take(self, n):
        end = self.pos + n
        if n < 0 or end > len(self.data):
            raise ValueError(f"BFG block exceeds file at {self.pos}")
        self.pos = end
        return self.data[end-n:end]

    def unpack(self, fmt):
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))

    def count(self):
        return self.unpack(">I")[0]

    def string(self):
        return bytes(self.take(self.unpack("<I")[0])).decode("ascii")

    def array(self, dtype, *shape):
        size = np.dtype(dtype).itemsize
        for n in shape:
            size *= n
        return np.frombuffer(self.take(size), dtype).reshape(shape)

    def done(self):
        if self.pos != len(self.data):
            raise ValueError(f"Unconsumed BFG data at {self.pos}")


@dataclass(frozen=True)
class Entry:
    filename: Path
    offset: int
    size: int

    def read(self):
        with self.filename.open("rb") as f:
            f.seek(self.offset)
            data = f.read(self.size)
        if len(data) != self.size:
            raise ValueError(f"Short BFG read from {self.filename.name}")
        return data

    @property
    def CRC(self):
        return zlib.crc32(self.read())


def directory(file: Path):
    with file.open("rb") as f:
        magic, offset, length = Reader(f.read(12)).unpack(">III")
        if magic != 0xD000000D or offset < 12 or offset + length > file.stat().st_size:
            raise ValueError(f"Invalid BFG resource header in {file.name}")
        f.seek(offset)
        r = Reader(f.read(length))
    entries = {}
    for _ in range(r.count()):
        name = r.string().replace("\\", "/").lower()
        start, size = r.unpack(">II")
        if start < 12 or start + size > offset:
            raise ValueError(f"Invalid BFG resource range for {name}")
        entries[name] = Entry(file, start, size)
    r.done()
    return entries


def lost_mission(install):
    base = Path(install) / "base"
    maps = sorted((base / "maps").glob("le_*.resources"))
    if not maps:
        raise FileNotFoundError("Set DOOM3_BFG_INSTALL to the BFG folder containing base/maps/le_*.resources.")
    index = {}
    for path in (base / "_common.resources", base / "_sound_pc.resources", *maps):
        index.update(directory(path))
    return index


def _joints(r, count, animated=False):
    names, parents, channels = [], [], []
    if not 1 <= count <= 248:
        raise ValueError("Invalid BFG joint count")
    for i in range(count):
        names.append(r.string())
        parent, = r.unpack(">i")
        if not (-1 == parent and i == 0 or 0 <= parent < i):
            raise ValueError("Invalid BFG joint parent")
        parents.append(parent)
        if animated:
            flags, start = r.unpack(">II")
            if flags >= 64:
                raise ValueError("Invalid BFG channel mask")
            for axis in range(6):
                if flags & (1 << axis):
                    channels.append((i, axis, start))
                    start += 1
    if len(set(map(str.casefold, names))) != count or r.count() != count:
        raise ValueError("Invalid BFG base pose")
    pose = np.empty((count, 7))
    for joint in pose:
        joint[3:] = r.unpack(">4f")
        joint[:3] = r.unpack("<3f")
    return names, parents, channels, pose


def animation(data):
    r = Reader(data)
    magic, _, frames, fps, _, count, components, bounds_count = r.unpack(">4sQ6I")
    if magic != b"BMDe" or frames != bounds_count or not frames or not fps or components > 6*count:
        raise ValueError("Invalid BFG animation header")
    bounds = r.array(">f4", frames, 2, 3).astype(float)
    if r.count() != count:
        raise ValueError("BFG animation hierarchy size mismatch")
    names, parents, channels, base = _joints(r, count, True)
    if sorted(c for _, _, c in channels) != list(range(components)):
        raise ValueError("Invalid BFG animated components")
    # BFG keeps a padding float at the end of the component stream.
    length = r.count()
    if length != frames * components:
        raise ValueError("Invalid BFG component count")
    values = r.array("<f4", length)[:frames*components].reshape(frames, components)
    r.take(16)  # padding float, totalDelta
    r.done()
    pose = np.repeat(base[None, :, :6], frames, axis=0)
    for joint, axis, channel in channels:
        pose[:, joint, axis] = values[:, channel]
    return Motion(names, parents, _quat(pose[:, :, 3:]), pose[:, :, :3], bounds, fps)


def mesh(data):
    r = Reader(data)
    if r.take(4) != b"BRMl":
        raise ValueError("Invalid BFG render model")
    r.take(48)
    r.string()
    r.take(9)
    if r.take(4) != b"5DMj":
        raise ValueError("Expected BFG MD5 mesh")
    count = r.count()
    names, parents, _, base = _joints(r, count)
    padded = r.count()
    if padded not in (count, count + (count % 2)):
        raise ValueError("Invalid BFG inverse bind count")
    inverse = r.array(">f4", padded, 3, 4)[:count].astype(float)
    rotations = base[:, 3:].copy()
    rotations[:, :3] *= -1
    for i in range(1, count):
        rotations[i] = qmul(rotations[parents[i]], rotations[i])
    positions = -np.einsum("nij,ni->nj", inverse[:, :, :3], inverse[:, :, 3])
    surfaces = []
    for _ in range(r.count()):
        material = r.string().lower()
        verts, tris, used = r.unpack(">III")
        r.take(used + 4)  # distance bound and list of weighted joints
        src, out, indices, mirrored, duplicates, edges = r.unpack(">6I")
        if src != verts or indices != tris * 3 or out != src + mirrored or not out or not indices:
            raise ValueError(f"Invalid BFG surface counts for {material}")
        raw = r.array("u1", out, 32)
        xyz = raw[:, :12].copy().view(">f4").astype(float)
        uv = raw[:, 12:16].copy().view(">f2").astype(float)
        joints = raw[:, 24:28].astype(int)
        weights = raw[:, 28:32].astype(float) / 255
        faces = r.array(">u2", tris, 3).astype(int)
        if faces.max() >= out or joints.max() >= count or not np.allclose(weights.sum(axis=1), 1):
            raise ValueError(f"Invalid BFG skinning or triangles for {material}")
        transforms = inverse[joints]
        offsets = np.einsum("nvij,nj->nvi", transforms[:, :, :, :3], xyz) + transforms[:, :, :, 3]
        surfaces.append(Surface(material, uv, faces, joints, weights, offsets))
        r.take(indices*2 + mirrored*4 + duplicates*8 + edges*8)
        if r.count():
            raise ValueError("Unsupported BFG dominant triangle data")
    r.done()
    if not surfaces:
        raise ValueError("Empty BFG mesh")
    return Mesh(names, parents, rotations, positions, surfaces)


def image(data, *, normal=False):
    """Decode the top BC1/BC3 mip of a 2D BFG image, including YCoCg and DXT5nm."""
    r = Reader(data)
    _, magic, kind, fmt, color, width, height, levels = r.unpack(">Q4s6I")
    if (magic != b"\nMIB" or kind != 1 or fmt not in (7, 8) or color not in (0, 1, 2)
            or not width or not height or not 1 <= levels <= max(width, height).bit_length()):
        raise ValueError("Unsupported BFG 2D image")
    for level in range(levels):
        mip, face, w, h, size = r.unpack(">5I")
        if ((mip, face, w, h) != (level, 0, max(width >> level, 1), max(height >> level, 1))
                or size != ((w+3)//4) * ((h+3)//4) * (8 if fmt == 7 else 16)):
            raise ValueError("Invalid BFG mip")
        block = r.take(size)
        if level == 0:
            top = Image.frombytes("RGBA", (w, h), bytes(block), "bcn", (1 if fmt == 7 else 3,))
    r.done()
    if not color and not normal:
        return top
    red, green, blue, alpha = np.asarray(top, dtype=np.float32).transpose(2, 0, 1)
    if color == 2:
        scale = 1 + blue / 8
        co, cg = (red - 128) / scale, (green - 128) / scale
        rgb = (alpha + co - cg, alpha + cg, alpha - co - cg)
    else:
        # CFM_NORMAL_DXT5 uses AG. Plain two-channel normals keep X in R.
        x = alpha if color == 1 else red
        z = np.sqrt(np.maximum(0, 127**2 - (x-128)**2 - (green-128)**2))
        rgb = (x, green, np.rint(z) + 128)
    return Image.fromarray(np.clip(np.stack(rgb, axis=-1), 0, 255).astype("uint8")).convert("RGBA")
