"""13954591 ambientsh, measured against the R2 one, two and four-sample controls.

The local spatial field is a DAG. Mixed terminal records can be shared, but
every split must be allocated before descending in X/Y/Z octant order. Keep
the nearest-sample comparison exact even across the entire signed-short cube.
"""
from __future__ import annotations

import struct

import numpy as np


_TAG = 1 << 30
_CORNERS = (np.arange(8)[:, None] >> np.arange(3)) & 1


def _nearest(corners, samples):
    # d? = s? - 2 p.s + p?. Chunk the corner rows to bound the working set.
    # argmin keeps the lower input sample ID at an exact bisector.
    norm = np.einsum("ij,ij->i", samples, samples)
    limit = max(1, (1 << 20) // len(samples))
    ids = np.empty(len(corners), dtype=np.int64)
    for start in range(0, len(corners), limit):
        batch = corners[start:start + limit]
        score = (-2 * batch) @ samples.T
        score += norm
        ids[start:start + len(batch)] = score.argmin(1)
    delta = samples[ids] - corners
    return ids, np.einsum("ij,ij->i", delta, delta)


def _tree(positions):
    # Evaluate shared corners once per level. Keep the final DFS numbering
    # independent of the order in which the vectorized distance jobs run.
    levels = []
    side = 65536
    cells = np.full((1, 3), -32768, np.int64)
    while len(cells):
        xyz = cells[:, None, :] + _CORNERS * side
        keys = (xyz + 32768) @ np.array([1, 1 << 17, 1 << 34], np.int64)
        _, first, indices = np.unique(keys.ravel(), return_index=True, return_inverse=True)
        ids, distances = _nearest(xyz.reshape(-1, 3)[first], positions)
        lookup = indices.reshape(-1, 8)
        nearest = ids[lookup]
        split = ((side > 64) & (distances[lookup].min(1) < side * side)
                 & (nearest.max(1) != nearest.min(1)))
        levels.append((nearest | _TAG, split))
        side //= 2
        cells = (cells[split, None, :] + _CORNERS * side).reshape(-1, 3)

    nodes, terminal = [], {}
    cursors = [0] * len(levels)

    def visit(depth):
        row = cursors[depth]
        cursors[depth] += 1
        nearest, split = levels[depth]
        if split[row]:
            index = len(nodes)
            nodes.append(None)
            nodes[index] = tuple(visit(depth + 1) for _ in range(8))
            return index
        ids = sorted(set(nearest[row]))
        if len(ids) == 1:
            return ids[0]
        key = tuple(ids + [ids[-1]] * (8 - len(ids)))
        if key not in terminal:
            terminal[key] = len(nodes)
            nodes.append(key)
        return terminal[key]

    root = visit(0)
    if root & _TAG:
        nodes.append((root,) * 8)
    return nodes


def encode(positions, coefficients) -> bytes:
    """Write one positioned RGB triplet per real SH basis in band order."""
    xyz, rgb = np.asarray(positions), np.asarray(coefficients, np.float64)
    if xyz.ndim != 2 or xyz.shape[1] != 3 or not 0 < len(xyz) < _TAG or rgb.shape != (len(xyz), 27):
        raise ValueError("Expected N integer XYZ positions and N rows of 27 SH coefficients")
    if (not np.isfinite(xyz).all() or xyz.min() < -32768 or xyz.max() > 32767
            or np.any(xyz != np.rint(xyz)) or len(np.unique(xyz, axis=0)) != len(xyz)):
        raise ValueError("Ambient positions must be unique signed shorts")
    if not np.isfinite(rgb).all() or np.abs(rgb).max() > 65504:
        raise ValueError("Ambient coefficients must be finite binary16 values")
    nodes = _tree(xyz.astype(np.int64))
    samples = np.empty(len(xyz), dtype=[("rgb", ">f2", 27), ("xyz", ">i2", 3)])
    samples["rgb"], samples["xyz"] = rgb, xyz
    return (struct.pack(">III", 0x21155702, len(nodes), len(samples))
            + np.asarray(nodes, ">u4").tobytes() + samples.tobytes())
