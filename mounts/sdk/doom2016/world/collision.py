"""BCM8 directed faces and convex flight volumes, read on build 13954591.

R2, Collision. Bounds are signed shorts but trace vertices are floats. Splits
must divide actual geometry, since a trace may only visit one child of the cut.
"""
from __future__ import annotations

import struct

import numpy as np


_MAGIC = b"BCM8"
_STRIDES = (16, 2, 16, 16, 2, 4, 16, 16, 16)
_SOLID = 1
_PLAYERCLIP = 0x08
_MONSTERCLIP = 0x10
_ACTORCLIP = _PLAYERCLIP | _MONSTERCLIP
_TRIGGER = 0x4000
_POLY = np.dtype([("bounds", ">i2", 6), ("material", "u1"), ("size", "u1"), ("start", ">u2")])


def _scratch(counts):
    # The four bit sets share one 16-byte clear, immediately before four pointers.
    return (sum((counts[i] + 7) // 8 for i in (3, 5, 6, 7)) + 15) & ~15


def _bounds(vertices):
    return (*vertices.min(axis=0), *vertices.max(axis=0))


def _records(minimum, maximum, size, materials=0):
    records = np.zeros(len(minimum), _POLY)
    records["bounds"][:, :3] = np.floor(minimum).clip(-32768, 32767)
    records["bounds"][:, 3:] = np.ceil(maximum).clip(-32768, 32767)
    records["material"] = materials
    records["size"] = size
    records["start"] = np.arange(len(records)) * size
    return records.tobytes()


def _leaf(points, edges, faces, directed, *, mat_masks=(_SOLID,), planes=()):
    """One terminal inner tree. All directory offsets start at body byte zero."""
    mat_masks = (_TRIGGER,) if len(planes) else tuple(int(m) for m in mat_masks)
    mask = 0
    for m in mat_masks:
        mask |= m
    bounds = _bounds(points)
    brushes = _records(points.min(0, keepdims=True), points.max(0, keepdims=True), len(planes)) if len(planes) else b""
    count = len(faces) // 16
    vertices = np.zeros((len(points), 4), ">f4")
    vertices[:, :3] = points
    # Like the stock box, repeat the last directed edge through the vector read pad.
    tables = (
        struct.pack(">hHf4H", -1, 0, 0, 0, 0, count, int(bool(brushes))),
        np.arange(count, dtype=">u2").tobytes() + (b"\0\0" if brushes else b""),
        b"".join(struct.pack(">4I", m, 0, 0, 0xffffff00) for m in mat_masks),
        faces,
        np.pad(directed, (0, 4), mode="edge").astype(">u2").tobytes(),
        np.asarray(edges, ">u2").tobytes(),
        vertices.tobytes(),
        brushes,
        np.asarray(planes, ">f4").tobytes(),
    )
    counts = [len(t) // s for t, s in zip(tables, _STRIDES, strict=True)]
    if _scratch(counts) > 0x3a0 or counts[5] > 0x4000:
        raise ValueError("BCM8 leaf exceeds trace scratch or edge range")
    body = bytearray(112)
    for index, (table, stride) in enumerate(zip(tables, _STRIDES, strict=True)):
        body.extend(bytes(-len(body) % stride))
        struct.pack_into(">II", body, 36 + 8 * index, counts[index], len(body))
        body.extend(table)
    struct.pack_into(">II6f", body, 0, len(body), len(body), *bounds)
    struct.pack_into(">I", body, 108, mask)
    return struct.pack(">II6f", len(body), 32, *bounds) + body


def _model(bounds, nodes, leaves, mask):
    return b"".join((
        struct.pack(">4sII3fB6fI4BI", _MAGIC, 0, 0, 1, 1, 1, int(mask == _TRIGGER),
                    *bounds, mask, 0, 0, 0, 0, len(nodes)),
        *(struct.pack(">ifii", *node) for node in nodes),
        struct.pack(">I", len(leaves)), *leaves, _MAGIC,
    ))


def box(bounds) -> bytes:
    """Encode the closed six-plane clip used by volume/flight entities."""
    bounds = np.asarray(bounds, np.float32)
    if bounds.shape != (6,) or not np.isfinite(bounds).all() or np.any(bounds[3:] <= bounds[:3]):
        raise ValueError("Flight volume requires finite bounds and positive extents")
    low, high = bounds.reshape(2, 3)
    points = np.where(np.arange(8)[:, None] & (1, 2, 4), high, low)
    edges = {}
    directed = []
    rings = []
    planes = []
    for axis in range(3):
        u, v = 1 << ((axis + 1) % 3), 1 << ((axis + 2) % 3)
        for side in (0, 1):
            x = side << axis
            ring = [x, x | u, x | u | v, x | v]
            if not side:
                ring.reverse()
            rings.append(points[ring])
            for a, b in zip(ring, ring[1:] + ring[:1]):
                if (b, a) in edges:
                    directed.append(0x8000 | edges[b, a])
                else:
                    directed.append(edges.setdefault((a, b), len(edges)))
            normal = np.eye(3)[axis] * (1 if side else -1)
            planes.append((*normal, low[axis] if not side else -high[axis]))
    faces = _records(np.min(rings, axis=1), np.max(rings, axis=1), 4)
    return _model(bounds, [], [_leaf(points, list(edges), faces, directed, planes=planes)], _TRIGGER)


def _nonempty(tris):
    a, b, c = tris.astype(np.float64).transpose(1, 0, 2)
    return tris[np.any(np.cross(b - a, c - a) != 0, axis=1)]


def _resolved_mask(tris):
    a, b, c = tris.astype(np.float64).transpose(1, 0, 2)
    normal = np.cross(b - a, c - a)
    length2 = np.maximum.reduce([np.einsum("ij,ij->i", d, d) for d in (b-a, c-b, a-c)])
    ulp = np.spacing(np.abs(tris).max(axis=(1, 2))).astype(np.float64)
    return np.einsum("ij,ij->i", normal, normal) > length2 * ulp**2


def _resolved(tris):
    """Discard slivers thinner than one vertex ULP after float32 rounding.

    Clipping an almost coplanar triangle to a split can create fragments
    whose winding flips or turns vertical when the intersections are stored.
    """
    return tris[_resolved_mask(tris)]


def _halves(tris, masks, axis, cut):
    side = tris[:, :, axis] - cut
    low, high = side.min(1), side.max(1)
    front_t, front_m = [tris[low >= 0]], [masks[low >= 0]]
    back_t, back_m = [tris[(low < 0) & (high <= 0)]], [masks[(low < 0) & (high <= 0)]]
    crossing = tris[(low < 0) & (high > 0)]
    crossing_m = masks[(low < 0) & (high > 0)]
    # Rotate the isolated corner to A, always preserving the original winding.
    # One half keeps a triangle, the other the two triangles of the clipped quad.
    positive = crossing[:, :, axis] > cut
    for sign, (near_t, near_m), (far_t, far_m) in (
        (True, (front_t, front_m), (back_t, back_m)),
        (False, (back_t, back_m), (front_t, front_m)),
    ):
        select = (positive == sign).sum(1) == 1
        if not select.any():
            continue
        start = (positive[select] == sign).argmax(1)
        ids = (start[:, None] + (0, 1, 2)) % 3
        a, b, c = crossing[select][np.arange(len(ids))[:, None], ids].transpose(1, 0, 2).astype(np.float64)
        sel_m = crossing_m[select]

        def intersection(end):
            delta = end - a
            p = a + delta * ((cut - a[:, axis]) / delta[:, axis])[:, None]
            p[:, axis] = cut
            p[end[:, axis] == cut] = end[end[:, axis] == cut]
            return p

        ab, ac = intersection(b), intersection(c)
        for cand, dst_t, dst_m in (
            (np.stack((a, ab, ac), axis=1).astype(np.float32), near_t, near_m),
            (np.stack((ab, b, c), axis=1).astype(np.float32), far_t, far_m),
            (np.stack((ab, c, ac), axis=1).astype(np.float32), far_t, far_m),
        ):
            keep = _resolved_mask(cand)
            if keep.any():
                dst_t.append(cand[keep])
                dst_m.append(sel_m[keep])
    return ((np.concatenate(front_t), np.concatenate(front_m)),
            (np.concatenate(back_t), np.concatenate(back_m)))


def _check_channel(arr) -> np.ndarray:
    tris = np.asarray(arr, dtype=np.float32)
    if tris.ndim != 3 or tris.shape[1:] != (3, 3) or not np.isfinite(tris).all():
        raise ValueError("Expected finite BCM8 triangles shaped N x 3 x 3")
    return _resolved(tris)


def encode(triangles, *, actor_clips=(), nav_clips=()) -> bytes:
    """Encode CCW trace faces across solid (0x01), actor-clip (0x18), and nav-clip (0x10) channels."""
    solids = _check_channel(triangles)
    if not len(solids):
        raise ValueError("No nondegenerate trace faces")
    parts_t = [solids]
    parts_m = [np.full(len(solids), _SOLID, dtype=np.uint32)]
    for extra, bitmask in ((actor_clips, _ACTORCLIP), (nav_clips, _MONSTERCLIP)):
        if len(extra):
            extra_tris = _check_channel(extra)
            if len(extra_tris):
                parts_t.append(extra_tris)
                parts_m.append(np.full(len(extra_tris), bitmask, dtype=np.uint32))
    tris = np.concatenate(parts_t) if len(parts_t) > 1 else solids
    masks = np.concatenate(parts_m) if len(parts_m) > 1 else parts_m[0]
    # Collapse cyclic copies only, prioritizing solid > actor_clip > nav_clip. Opposed faces block both sides.
    canonical = np.lexsort(tris.transpose(2, 0, 1)[::-1])[:, 0]
    ordered = tris[np.arange(len(tris))[:, None], (canonical[:, None] + (0, 1, 2)) % 3]
    ordered[ordered == 0] = 0
    keys = np.ascontiguousarray(ordered).reshape(-1, 9).view("V36").ravel()
    keep_idx = np.sort(np.unique(keys, return_index=True)[1])
    tris = tris[keep_idx]
    masks = masks[keep_idx]
    nodes, leaves = [], []
    leaf_masks = []

    def split(batch, batch_masks, depth):
        n = len(batch)
        # One independent triangle consumes three vertices, three edges and one polygon.
        if _scratch((1, n, 1, n, 3*n + 4, 3*n, 3*n, 0, 0)) <= 0x3a0:
            uniq, mat_ids = np.unique(batch_masks, return_inverse=True)
            faces = _records(batch.min(1), batch.max(1), 3, materials=mat_ids)
            run = np.arange(n * 3)
            edges = np.column_stack((run, run + np.tile([1, 1, -2], n)))
            leaves.append(_leaf(batch.reshape(-1, 3), edges, faces, run, mat_masks=uniq))
            leaf_masks.extend(int(m) for m in uniq)
            return -len(leaves)
        if depth >= 64:
            raise ValueError("BCM8 split exceeds 64 levels")
        low, high = np.reshape(_bounds(batch.reshape(-1, 3)), (2, 3))
        for axis in np.argsort(low - high):
            cut = np.float32((float(low[axis]) + float(high[axis])) * 0.5)
            if not low[axis] < cut < high[axis]:
                continue
            # Snap a nearly coincident split to the nearest source vertex.
            values = batch[:, :, axis].ravel()
            closest = values[np.abs(values - cut).argmin()]
            if low[axis] < closest < high[axis] and abs(closest - cut) <= 4 * abs(np.spacing(cut)):
                cut = closest
            (front, front_m), (back, back_m) = _halves(batch, batch_masks, axis, cut)
            if 0 < min(len(front), len(back)) and max(len(front), len(back)) < n:
                index = len(nodes)
                nodes.append(None)
                nodes[index] = (axis, cut, split(front, front_m, depth + 1), split(back, back_m, depth + 1))
                return index
        raise ValueError(f"Cannot separate {n} overlapping BCM8 triangles at {low}..{high}")

    split(tris, masks, 0)
    model_mask = 0
    for m in leaf_masks:
        model_mask |= m
    return _model(_bounds(tris.reshape(-1, 3)), nodes, leaves, model_mask)


def triangles(data: bytes, *, contents: int | None = None) -> np.ndarray:
    """Fan triangulate stock BCM8 polygon loops. Filter on any requested content bit.

    Stock splitters may leave two-edge contours, which have no support area.
    Preserve orientation. Unlike render faces, upward trace faces are CCW.
    """
    if len(data) < 69 or data[:4] != _MAGIC or data[-4:] != _MAGIC:
        raise ValueError("Expected BCM8 collision")
    offset = 61 + 16 * struct.unpack_from(">I", data, 57)[0]
    if offset + 4 > len(data) - 4:
        raise ValueError("Truncated BCM8 outer tree")
    areas, = struct.unpack_from(">I", data, offset)
    offset += 4
    result = []
    for _ in range(areas):
        if offset + 144 > len(data) - 4:
            raise ValueError("Short BCM8 leaf")
        size, head = struct.unpack_from(">II", data, offset)
        offset += head
        if head != 32 or size < 112 or offset + size > len(data) - 4:
            raise ValueError("Invalid BCM8 area span")
        body = memoryview(data)[offset:offset + size]
        offset += size

        def table(i, dtype, columns=1):
            count, pos = struct.unpack_from(">II", body, 36 + 8*i)
            if pos < 112 or pos + count * _STRIDES[i] > len(body):
                raise ValueError(f"Invalid collision table {i}")
            return np.frombuffer(body, dtype, count * columns, pos).reshape(count, columns)

        materials = table(2, ">u4", 4)[:, 0]
        faces = table(3, _POLY).ravel()
        directed = table(4, ">u2").ravel()
        edges = table(5, ">u2", 2)
        vertices = table(6, ">f4", 4)[:, :3]
        if np.any(faces["material"] >= len(materials)):
            raise ValueError("Missing collision material")
        if contents is not None:
            faces = faces[(materials[faces["material"]] & contents) != 0]
        faces = faces[faces["size"] >= 3]
        if not len(faces):
            continue
        counts = faces["size"].astype(int) - 2
        start = faces["start"].astype(int)
        if np.any(start + 2 + counts > len(directed)) or counts.sum() > len(directed):
            raise ValueError("Invalid polygon span")
        first = np.repeat(start, counts)
        middle = first + np.arange(len(first)) - np.repeat(counts.cumsum() - counts, counts) + 1
        refs = directed[np.column_stack((first, middle, middle + 1))]
        if np.any((refs & 0x3fff) >= len(edges)) or np.any(edges >= len(vertices)):
            raise ValueError("Invalid collision edge")
        result.append(vertices[edges[refs & 0x3fff, refs >> 15]])
    if offset != len(data) - 4:
        raise ValueError("Trailing collision data")
    return _nonempty(np.concatenate(result).astype(np.float32)) if result else np.empty((0, 3, 3), np.float32)
