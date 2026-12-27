"""Read the streamed levels of detail of single- or multi-group v81 static models."""

from dataclasses import dataclass
import struct

import numpy as np

from .streams import read_chunk, stream_id


@dataclass(frozen=True)
class StaticSurface:
    name: str
    material: str
    positions: np.ndarray
    normals: np.ndarray
    uvs: np.ndarray
    indices: np.ndarray


_VALID_STATIC_FLAGS = {
    (0x3c, 0, 2, 1),
    (0x34, 0, 2, 1),
    (0x3c, 0, 2, 0x21),
    (0x3c, 0x80, 0, 1),
    (0x3c, 0, 2, 0x61),
    (0x3c, 0x80, 0, 9),
    (0x1d, 0x80, 0, 1),
    (0x1d, 0, 2, 1),
}


def lod0(catalog, asset):
    return lod(catalog, asset, 0)


def lod(catalog, asset, index):
    """Read one mounted v81 LOD. Negative indices count back from the coarsest authored LOD."""
    entry = asset.entry
    if entry.asset_type != "model" or entry.resource_version != 81:
        raise ValueError("Expected a version 81 static model")
    header = catalog.body(asset)
    levels, groups = struct.unpack_from("<II", header, 12)
    if not 1 <= levels <= 5 or groups < 1:
        raise ValueError(f"Unsupported v81 static model groups or LODs in {entry.name}")
    if index < 0:
        index += levels
    if not 0 <= index < levels:
        raise ValueError(f"LOD index {index} outside {levels} levels in {entry.name}")
    off = 24 + 4 * levels
    descs = []
    for group in range(groups):
        if off + 4 > len(header):
            raise ValueError(f"Unsupported v81 surface table in {entry.name}")
        (size,) = struct.unpack_from("<I", header, off)
        start = off + 4
        pos = start + size
        # The LOD count includes absent levels. A missing level stores just
        # its four-byte marker, otherwise this group has a full descriptor.
        end = len(header) - 16 * levels
        off = pos + 12
        if not size or off + 100 > end:
            raise ValueError(f"Unsupported v81 surface table in {entry.name}")
        desc = None
        for level in range(levels):
            if off + 4 > end:
                raise ValueError(f"Truncated LOD table in {entry.name}")
            missing, = struct.unpack_from("<I", header, off)
            if missing not in (0, 1) or (not level and missing):
                raise ValueError(f"Unexpected LOD {level} marker {missing} in {entry.name}")
            if level == index and not missing:
                desc = off
            off += 4 if missing else 100
            if off > end:
                raise ValueError(f"Truncated LOD descriptor in {entry.name}")
        if desc is None:
            continue
        material = header[start:pos].decode("utf-8")
        vertices, indices = struct.unpack_from("<II", header, desc + 8)
        flags = struct.unpack_from("<4B", header, desc + 28)
        values = np.array(struct.unpack_from("<13f", header, desc + 32))
        if flags not in _VALID_STATIC_FLAGS:
            raise ValueError(f"Unsupported static vertex layout in {entry.name}")
        descs.append((group, material, vertices, indices, flags, values))
    if not descs:
        return ()
    mode, decoded, stored, offset = struct.unpack_from("<4I", header, len(header) - 16 * (levels - index))
    if mode != 4 or (not index and offset):
        raise ValueError(f"Unsupported static vertex layout in {entry.name}")
    packed = read_chunk(asset.archive.path.parent, stream_id(entry.stream_hash, 4 - index), stored)
    data = catalog.decoder(packed, decoded, 2)
    surfaces = []
    cursor = 0
    for gi, material, vertices, indices, flags, values in descs:
        stride = 20 + (4 if flags[0] & 8 else 0) + (4 if (flags[1] & 0x80) or (flags[3] & 0x20) else 0)
        if flags[3] & 0x40:
            stride += 4
        if flags[3] & 8:
            stride += 8
        # Float3 positions occupy a separate eight-byte-aligned stream.
        float_positions = flags[0] == 0x1d
        normal_offset = ((vertices * 12 + 7) // 8 * 8) if float_positions else vertices * 8
        vertex_bytes = normal_offset + vertices * (stride - 8)
        chunk_bytes = (vertex_bytes + 2 * indices + 7) // 8 * 8
        if not indices or indices % 3 or not vertices or cursor + chunk_bytes > decoded:
            raise ValueError(f"Invalid static LOD extent in {entry.name}")
        if float_positions:
            positions = np.frombuffer(data, "<f4", vertices * 3, cursor).reshape(-1, 3).astype(np.float64)
            tol = 1e-3
        else:
            xyz = np.frombuffer(data, "<u2", vertices * 4, cursor).reshape(-1, 4)[:, :3]
            positions = values[6:9] + xyz * (values[9] / 65535)
            tol = max(abs(values[9]) / 65535 * 3, 1e-3)
        if not np.allclose(np.r_[positions.min(0), positions.max(0)], values[:6], atol=tol):
            raise ValueError(f"Decoded positions disagree with the source bounds of {entry.name}")
        normal = np.frombuffer(data, "u1", vertices * 8, cursor + normal_offset).reshape(-1, 8)[:, :3] / 127.5 - 1
        nlen = np.linalg.norm(normal, axis=1, keepdims=True)
        normal = np.divide(normal, nlen, out=np.zeros_like(normal), where=nlen > 0)
        uv = np.frombuffer(data, "<u2", vertices * 2, cursor + normal_offset + vertices * 8).reshape(-1, 2)
        faces = np.frombuffer(data, "<u2", indices, cursor + vertex_bytes)
        if faces.max() >= vertices:
            raise ValueError(f"Invalid static triangle index in {entry.name}")
        surf_name = entry.name if groups == 1 else f"{entry.name}:{gi}"
        surfaces.append(StaticSurface(surf_name, material, positions, normal, values[10:12] + uv * (values[12] / 65535), faces))
        cursor += chunk_bytes
    if cursor != decoded:
        raise ValueError(f"Invalid static LOD extent in {entry.name}")
    return tuple(surfaces)
