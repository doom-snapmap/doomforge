"""Decode discreteAnimation2 v16 render ranges and collision geometry for individual fragments."""
from dataclasses import dataclass
import struct

import numpy as np

from mounts.sdk.core.decl.decltext import unquote
from .mesh import MeshSurface
from .presentation import edit
from .streams import read_chunk, stream_id


@dataclass
class Fragment:
    name: str
    sphere: tuple
    draws: list
    collision: np.ndarray


@dataclass
class FragmentModel:
    source: str
    pieces: list
    settings: object


def wound_fragments(catalog, wounds):
    names = {row["decl"] for wound in wounds.values() for row in (wound.get("destructibles") or {}).values()
             if isinstance(row, dict) and row.get("decl")}
    result = {}
    for name in sorted(names):
        settings = edit(catalog, "destructible", name)
        source = unquote(settings.scalar("discreteAnimation", default=""))
        asset = catalog.find("discreteanimation2", source)
        if not asset:
            raise ValueError(f"Missing destructible geometry {source} named by {name}")
        result[name] = FragmentModel(source, read_fragments(catalog, asset), settings)
    return result


class _Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def read(self, fmt):
        codec = struct.Struct("<" + fmt)
        if self.pos + codec.size > len(self.data):
            raise ValueError("Truncated Dark Ages destructible")
        values = codec.unpack_from(self.data, self.pos)
        self.pos += codec.size
        return values

    def count(self):
        return self.read("I")[0]

    def string(self):
        length = self.count()
        return self.read(f"{length}s")[0].decode()


def _positions(raw, info):
    return np.array(info[6:9]) + raw[:, :3] * (info[9] / 65535.0)


def read_fragments(catalog, asset):
    if asset.entry.resource_version != 16 or asset.entry.asset_type != "discreteanimation2":
        raise ValueError("Expected a version 16 Dark Ages discreteAnimation2")
    r = _Reader(catalog.body(asset))
    lods = r.count()
    if not 1 <= lods <= 5:
        raise ValueError("Unsupported destructible LOD count")
    r.string()
    r.read("I4f")
    count = r.count()
    pieces = []
    for _ in range(count):
        name = r.string()
        collision = [r.read("6I") for _ in range(r.count())]
        render = [r.read(f"{2 + 4*lods}I") for _ in range(r.count())]
        pieces.append((name, collision, render))
    spheres = [r.read("4f") for _ in pieces]
    materials = [r.string() for _ in range(r.count())]
    blocks = {}
    for block in range(r.count()):
        inline = r.count()
        if inline not in (0, 1):
            raise ValueError("Invalid destructible block storage")
        for level in range(1 if inline else lods):
            marker, nv, ni, _, _, _, fmt = r.read("i6I")
            if marker != -5 or fmt not in ((0x20020, 0x20) if inline else (0x102003c, 0x100803c)) or ni % 3:
                raise ValueError(f"Unknown destructible block layout {marker}/{fmt:#x}")
            start = r.pos
            if inline:
                r.pos += nv*(8 if fmt == 0x20 else 12) + ni*2
            info = r.read("16f")
            if level == 0:
                blocks[block] = (nv, ni, info, start if inline else None, fmt)
    table = [r.read("2I") for _ in range(r.count())]
    streams = [r.read("4I") for _ in range(lods)]
    mode, size, stored, offset = streams[0]
    if mode != 4 or offset or r.pos != len(r.data):
        raise ValueError("Invalid destructible stream table")
    stream = catalog.decoder(read_chunk(asset.archive.path.parent, stream_id(asset.entry.stream_hash, 4), stored), size, 2)
    if len(stream) != size:
        raise ValueError("Truncated destructible geometry")
    offset = 0
    draws = {}
    for material, block in table:
        nv, ni, info, inline, fmt = blocks[block]
        uv_float = fmt == 0x100803c
        index_offset = offset + nv*(28 if uv_float else 24)
        end = index_offset + ni*2
        if inline is not None or end > size:
            raise ValueError("Invalid destructible render block extent")
        raw = np.frombuffer(stream, "<u2", nv*4, offset).reshape(nv, 4)
        pos = _positions(raw, info)
        if not np.allclose(np.r_[pos.min(axis=0), pos.max(axis=0)], info[:6], rtol=0, atol=abs(info[9])/65535*2 + 1e-5):
            raise ValueError("Destructible positions disagree with the source bounds")
        dirs = np.frombuffer(stream, "u1", nv*8, offset + nv*8).reshape(nv, 8)
        uv = np.frombuffer(stream, "<f4" if uv_float else "<u2", nv*2, offset + nv*16).reshape(nv, 2)
        if not uv_float:
            uv = np.array(info[10:12]) + uv*(info[12]/65535)
        idx = np.frombuffer(stream, "<u2", ni, index_offset)
        draws[block] = materials[material], pos, dirs, uv, idx
        offset = (end + 7) & ~7
    if offset != size:
        raise ValueError("Destructible stream has unused geometry")
    result = []
    palette = {}
    for i, (name, coll, render) in enumerate(pieces):
        surfaces, collision = [], []
        for mat, block, first, _, n, _ in coll:
            nv, _, info, raw, fmt = blocks[block]
            if raw is None or first+n > nv:
                raise ValueError("Invalid destructible collision range")
            width = 4 if fmt == 0x20 else 6
            v = np.frombuffer(r.data, "<u2", width*n, raw+first*width*2).reshape(n, width)
            collision.append(_positions(v, info))
        for row in render:
            mat, block = row[:2]
            name_mat, pos, dirs, uv, idx = draws[block]
            first, total = row[2+lods], row[2+3*lods]
            if name_mat != materials[mat] or first+total > len(idx):
                raise ValueError("Invalid destructible triangle range")
            if not total:
                continue
            ids, local = np.unique(idx[first:first+total], return_inverse=True)
            local_piece = i - palette.setdefault(block, i)
            if ids.max() >= len(pos) or not (dirs[ids, 3] == local_piece).all():
                raise ValueError("Triangle references another destructible piece")
            nt = dirs[ids].astype(float)/127.5-1
            surfaces.append(MeshSurface(name, name_mat, pos[ids], nt[:, :3], uv[ids], local,
                                        dirs[ids, 3:4], np.ones((len(ids), 1)), nt[:, 4:7], dirs[ids, 7] & 128))
        result.append(Fragment(name, spheres[i], surfaces, np.concatenate(collision) if collision else np.empty((0, 3))))
    return result
