"""Lines of sight through a skinned model drawn one-sided: what a ray meets, front-on and from behind.

Both games draw a demon's body one-sided (DOOM Eternal: no character render program carries the two-sided state bit
0x8000 and no character material2 writes MATERIAL_TWOSIDED, R-GV1; DOOM 2016: the same for the port's materials,
R-G7). So a line of sight shows the room through a body exactly when it meets no drawn triangle front-on; when it also
meets a drawn triangle from behind, it has passed inside the body's shell: the eye sees through a hole in the mesh.

Source-neutral numpy: a :class:`Scene` holds every triangle of a model once in a uniform grid, and each question
selects the triangles drawn for it. Used by the gore cap rule (doomforge.eternal.rules.gore.caps) and the openings
gate (doomforge.doom2016.checks.openings)."""

from __future__ import annotations

import math

import numpy as np

CELL = 8.0          # grid cell edge (units); a demon's triangles are a few units across
REACH = 900.0       # how far a line of sight is followed past its origin (units)


def oriented(tris: np.ndarray, vertex_normals: np.ndarray) -> np.ndarray:
    """Each triangle's geometric normal turned to the side its vertex normals face (the drawn side)."""
    fn = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    return fn * np.sign((fn * vertex_normals).sum(1, keepdims=True) + 1e-12)


class Scene:
    """Triangles (n, 3, 3) and their drawn-side normals (n, 3), in a uniform grid of CELL units."""

    def __init__(self, tris: np.ndarray, normals: np.ndarray):
        self.t = np.asarray(tris, dtype=np.float64)
        self.n = np.asarray(normals, dtype=np.float64)
        self.lo = self.t.min(axis=(0, 1)) - CELL if len(self.t) else np.zeros(3)
        self.dims = np.zeros(3, np.int64)
        self.keys = np.zeros(0, np.int64)
        self.start = np.zeros(1, np.int64)
        self.members = np.zeros(0, np.int64)
        if not len(self.t):
            return
        a = np.floor((self.t.min(1) - self.lo) / CELL).astype(np.int64)
        b = np.floor((self.t.max(1) - self.lo) / CELL).astype(np.int64)
        self.dims = b.max(0) + 3
        keys, members = [], []
        span = b - a + 1
        for dx in range(int(span[:, 0].max())):
            for dy in range(int(span[:, 1].max())):
                for dz in range(int(span[:, 2].max())):
                    sel = (dx < span[:, 0]) & (dy < span[:, 1]) & (dz < span[:, 2])
                    c = a[sel] + np.array([dx, dy, dz])
                    keys.append(self._encode(c))
                    members.append(np.nonzero(sel)[0])
        keys = np.concatenate(keys)
        members = np.concatenate(members)
        order = np.argsort(keys, kind="stable")
        keys, members = keys[order], members[order]
        self.keys, first = np.unique(keys, return_index=True)
        self.start = np.append(first, len(keys))
        self.members = members

    def _encode(self, c: np.ndarray) -> np.ndarray:
        c = np.clip(c, 0, self.dims - 1)
        return (c[..., 0] * self.dims[1] + c[..., 1]) * self.dims[2] + c[..., 2]

    _OFFSETS = np.array([(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1)])

    def _candidates(self, o: np.ndarray, d: np.ndarray) -> np.ndarray:
        steps = np.arange(0.0, REACH, CELL * 0.5)
        cells = np.floor((o[None] + steps[:, None] * d[None] - self.lo) / CELL).astype(np.int64)
        inside = ((cells >= -1) & (cells <= self.dims)).all(1)
        cells = cells[inside]
        if not len(cells):
            return np.zeros(0, np.int64)
        near = (cells[:, None, :] + self._OFFSETS[None]).reshape(-1, 3)
        near = near[((near >= 0) & (near < self.dims)).all(1)]
        k = np.unique(self._encode(near))
        pos = np.searchsorted(self.keys, k)
        ok = pos < len(self.keys)
        pos, k = pos[ok], k[ok]
        pos = pos[self.keys[pos] == k]
        if not len(pos):
            return np.zeros(0, np.int64)
        lens = self.start[pos + 1] - self.start[pos]
        idx = np.repeat(self.start[pos], lens) + (np.arange(lens.sum()) - np.repeat(np.cumsum(lens) - lens, lens))
        return np.unique(self.members[idx])

    def meets(self, origins: np.ndarray, dirs: np.ndarray, drawn: np.ndarray, weights: np.ndarray | None = None,
              cut: float = 7.5) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Per ray: (meets a drawn triangle front-on, meets one from behind, the nearest front-on triangle or -1).

        ``drawn``: bool per triangle. ``weights``: per triangle corner a cut weight (n, 3); a triangle is discarded
        where its weight interpolated at the hit is above ``cut`` (DOOM Eternal's wounded pre-pass discards that pixel)."""
        n = len(origins)
        front = np.zeros(n, bool)
        back = np.zeros(n, bool)
        first = np.full(n, -1, np.int64)
        for i in range(n):
            o, d = origins[i], dirs[i]
            idx = self._candidates(o, d)
            idx = idx[drawn[idx]] if len(idx) else idx
            if not len(idx):
                continue
            tri = self.t[idx]
            a = tri[:, 0]
            e1 = tri[:, 1] - a
            e2 = tri[:, 2] - a
            pv = np.cross(d, e2)
            det = (e1 * pv).sum(1)
            ok = np.abs(det) > 1e-9
            inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
            tv = o - a
            u = (tv * pv).sum(1) * inv
            qv = np.cross(tv, e1)
            v = (qv @ d) * inv
            t = (e2 * qv).sum(1) * inv
            hit = ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-4)
            if weights is not None:
                w = weights[idx]
                hit &= (1 - u - v) * w[:, 0] + u * w[:, 1] + v * w[:, 2] <= cut
            facing = (self.n[idx] @ d) < 0
            fh = hit & facing
            if fh.any():
                front[i] = True
                first[i] = idx[fh][np.argmin(t[fh])]
            back[i] = bool((hit & ~facing).any())
        return front, back, first


def rays_at(tris: np.ndarray, normals: np.ndarray, limit: int = 300, tilt_deg: float = 35.0,
            distance: float = 400.0, seed: int = 7) -> tuple[np.ndarray, np.ndarray]:
    """Lines of sight at the given triangles' centroids from their own drawn side: straight on and tilted four ways.
    At most ``limit`` triangles, chosen by a fixed seed (the same rays every run)."""
    if len(tris) == 0:
        return np.zeros((0, 3)), np.zeros((0, 3))
    pick = np.random.default_rng(seed).choice(len(tris), size=min(limit, len(tris)), replace=False)
    pick.sort()
    c = tris[pick].mean(1)
    nn = normals[pick]
    ln = np.linalg.norm(nn, axis=1)
    keep = ln > 1e-9
    c, nn = c[keep], nn[keep] / ln[keep, None]
    side = np.cross(nn, np.array([0.0, 0.0, 1.0]))
    flat = np.linalg.norm(side, axis=1) < 1e-6
    side[flat] = np.cross(nn[flat], np.array([1.0, 0.0, 0.0]))
    side /= np.linalg.norm(side, axis=1, keepdims=True)
    up = np.cross(nn, side)
    cs, sn = math.cos(math.radians(tilt_deg)), math.sin(math.radians(tilt_deg))
    origins, dirs = [], []
    for tilt in (None, side, -side, up, -up):
        dv = -nn if tilt is None else -(nn * cs + tilt * sn)
        origins.append(c - dv * distance)
        dirs.append(dv)
    return np.concatenate(origins), np.concatenate(dirs)


__all__ = ["Scene", "oriented", "rays_at"]
