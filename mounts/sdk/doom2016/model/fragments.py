"""Build DOOM 2016 discrete animation models for breakable pieces."""
from dataclasses import dataclass
import math

import numpy as np

from mounts.sdk.doom2016.model import dmodel as D
from mounts.sdk.doom2016.units import UNITS_PER_METRE


@dataclass
class Piece:
    name: str
    index: int
    material: str
    sphere: tuple
    verts: list
    indices: list
    collision: np.ndarray


def quat_matrix(q) -> np.ndarray:
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _pack_dir(v) -> bytes:
    return bytes(max(0, min(255, int(round((c + 1.0) * 127.5)))) for c in v)


def support_hull(points):
    """Enclose a high-detail collision mesh in twelve planes within the 2016 trace-model limits."""
    points = np.unique(points, axis=0)
    if len(points) <= 32:
        return points
    center = points.mean(axis=0)
    axes, lengths, _ = np.linalg.svd((points-center).T, full_matrices=False)
    ratio = (1 + math.sqrt(5)) / 2
    normals = []
    for axis in range(3):
        for a in (-1, 1):
            for b in (-ratio, ratio):
                local = np.roll([0., a, b], axis) / np.maximum(lengths, 1e-8)
                v = axes @ local
                normals.append(v / np.linalg.norm(v))
    offsets = np.max((points-center) @ np.asarray(normals).T, axis=0)
    return D._halfspace_polytope(normals, offsets) + center


def build_dmodel(pieces, A, materials, collision_materials, *, collision_source="source collision mesh"):
    """Build trace hulls and a render model from source-space rigid pieces and a tag rotation."""
    hulls, hmats, xfs, rows, pts_all = [], [], [], [], []
    piece_verts = []
    for p in pieces:
        render = np.array([v[0] for v in p.verts]) @ A.T * UNITS_PER_METRE
        coll = (p.collision @ A.T * UNITS_PER_METRE) if len(p.collision) >= 4 else render
        span = float(np.max(np.ptp(coll, axis=0)))
        tm, com, rep = D.piece_hull(coll, scale=max(span, 1.0))
        hulls.append(tm)
        hmats.append(collision_materials[p.name])
        xfs.append((1.0, 0.0, 0.0, com[0], 0.0, 1.0, 0.0, com[1], 0.0, 0.0, 1.0, com[2]))
        verts = []
        for (pos, uv, n, t, sign), r in zip(p.verts, render):
            nn, tt = A @ np.array(n), A @ np.array(t)
            nn /= max(np.linalg.norm(nn), 1e-9)
            tt /= max(np.linalg.norm(tt), 1e-9)
            verts.append(D.Vertex(tuple(float(r[k] - com[k]) for k in range(3)), uv, _pack_dir(nn) + b"\0",
                                  _pack_dir(tt) + bytes([sign]), bytes([p.index]) * 4))
        piece_verts.append(verts)
        pts_all.append(render)
        pts_all.append(np.array(tm.verts) + np.array(com))
        rows.append({"piece": p.name, "verts": len(verts), "tris": len(p.indices) // 3, "hull": rep,
                     "com": [round(c, 3) for c in com], "collision_source": collision_source
                     if len(p.collision) >= 4 else "render mesh"})
    # surfaces: contiguous runs of pieces with one material
    surfaces, remaps = [], []
    mats = [materials[p.material] for p in pieces]
    i = 0
    while i < len(pieces):
        j = i
        while j + 1 < len(pieces) and mats[j + 1] == mats[i]:
            j += 1
        name = mats[i]
        verts, idx = [], []
        for k in range(i, j + 1):
            first = len(verts)
            verts += piece_verts[k]
            idx += [first + x for x in pieces[k].indices]
            remaps.append(D.Remap(name, D.remap_hash(name), len(surfaces), first, len(verts) - 1))
        surfaces.append(D.Surface(name, i, j - i + 1, verts, idx))
        i = j + 1
    allp = np.vstack(pts_all)
    bounds = tuple(float(np.float32(x)) for x in list(allp.min(axis=0)) + list(allp.max(axis=0)))
    radius = max(D.bounds_radius(h.bounds) for h in hulls)
    m = D.DModel(0x5F5E1000, radius, bounds, hulls, hmats, xfs, surfaces, remaps, None)
    return m, {"piece_rows": rows, "surfaces": [(s.material.split("/", 2)[2], s.first_piece, s.num_pieces) for s in surfaces]}
