"""Walk-only AAS2 compiler for static module collision in game units.

R2 Navigation (build 13954591, both renderers) gives the three settings,
step and hull constraints and the measured standard door strip. Air is a
stack of clear spans per column. Rasterized supports approximate slopes by
short steps. Portal edges and their inward approaches stay exact.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import groupby
import math
from pathlib import Path
import re

import numpy as np

from mounts.sdk.doom2016.world.aas import augment
from mounts.sdk.doom2016.world.aas import codec as aas
from mounts.sdk.doom2016.world.aas import traversal_table as T
from mounts.sdk.core.checkout import local_input


_PITCH = 16  # at minFloorCos=.7 the rise across one sample is under maxStepHeight
_STEP = 18
_COLUMN = 65536  # packed (column number, signed-short height + bias)
_ROW = _COLUMN // _PITCH + 2


@dataclass(frozen=True)
class _Cell:
    x: int
    y: int
    z: int
    right: int
    top: int
    ledge: int = -1  # clockwise edge number, 0 is -X


def _profile(size):
    r, h = size // 2, 96 if size == 48 else 180
    words = [-r, -r, 0, r, r, h, 0, 0, 0, 0, -1, 1066, _STEP, 0, 0, 0, .7,
             80, 260, 150, 50, 0, 0, 1024, 32, 64, 1024, 64, 8, 64, 32, 80,
             0, 8, 256, 100, 100, 100, 200]
    out = aas.AasFile(major=3, minor=29,
                      settings=aas.AasSettings(1, f"aas_monster{size}", "aas", f"aas{size}", words))
    out.edges.append(aas.Edge(0, 0, 0))
    out.nodes.append(aas.Node(0, 0, 0, 0))
    out.areas.append(aas.Area(0, 0, 0, 0, 0, 0, 0, -1, -1, 0, 0, 0, 0, 0, 0, 0))
    out.areaBounds.append(aas.AreaBounds(1, 1, 1, -1, -1, -1))
    out.clusters.append(aas.Cluster(0, 0, 0, 0))
    out.portals.append(aas.Portal(0, 0, 0, 0, 0, 65535))
    out.cover.append(aas.Cover(*([0] * 7), 65535, 0, 0, 0, 0, 0, 0, 16383, 0))
    out.traversalPoints.append(aas.TraversalPoint(*([0] * 12), 65535, 0, 0, 65535, 65535, 0, 0, 0, 128, 0))
    out.hintNodes.append(aas.HintNode(*([0] * 10)))
    return out


def _wall_heights(walls, x, y, extent):
    """Clip the three edges of a vertical triangle to each sample column.

    Its XY projection is a line. Using the whole triangle's Z range at
    every hit turns the low end of a sloping stair side into a tall wall.
    The extrema of the clipped polygon lie on the original three edges.
    """
    a = walls
    d = np.roll(a, -1, axis=1)-a
    start = np.zeros(a.shape[:2])
    stop = np.ones(a.shape[:2])
    for axis, center in enumerate((x, y)):
        delta = center[:, None]-a[:, :, axis]
        step = d[:, :, axis]
        flat = step == 0
        safe = np.where(flat, 1, step)
        middle, spread = delta/safe, extent/abs(safe)
        start = np.maximum(start, np.where(flat, 0, middle-spread))
        stop = np.minimum(stop, np.where(flat, np.where(abs(delta) <= extent, 1, -1), middle+spread))
    keep = start <= stop+1.e-9
    z0 = a[:, :, 2]+start*d[:, :, 2]
    z1 = a[:, :, 2]+stop*d[:, :, 2]
    low = np.where(keep, np.minimum(z0, z1), np.inf).min(1)
    high = np.where(keep, np.maximum(z0, z1), -np.inf).max(1)
    return low, high


def _raster(triangles, *, floor, extent=None):
    """Vectorized triangle / column overlap and plane height interval.

    Support requires an actual hit at cell center. For blockers project the
    entire voxel footprint onto each edge normal, including vertical walls
    (which have zero projected area). Bound temporary arrays by sample count.
    """
    if not len(triangles):
        return
    t = np.asarray(triangles, dtype=np.float64)
    if t.ndim != 3 or t.shape[1:] != (3, 3) or not np.all(np.isfinite(t)):
        raise ValueError("AAS needs finite triangles in game units")
    if t.min() < -32768 or t.max() > 32767:
        raise ValueError("Recenter navigation geometry within signed-short bounds")
    normals = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    length = np.linalg.norm(normals, axis=1)
    keep = length > 1e-8
    if floor:
        keep &= normals[:, 2] >= .7 * length
    t, normals = t[keep], normals[keep]
    lo, hi = t.min(axis=1), t.max(axis=1)
    start = np.floor(lo[:, :2] / _PITCH).astype(np.int64)
    shape = np.floor(hi[:, :2] / _PITCH).astype(np.int64) - start + 1
    # A zero-thickness vertical wall still touches a full obstacle column.
    if extent is None:
        extent = 0.0 if floor else _PITCH / 2
    else:
        extent = float(extent)
    ends = np.cumsum(shape[:, 0] * shape[:, 1])
    for first in range(0, int(ends[-1]) if len(ends) else 0, 200_000):
        seq = np.arange(first, min(first + 200_000, ends[-1]), dtype=np.int64)
        i = np.searchsorted(ends, seq, side="right")
        offset = seq - ends[i] + shape[i, 0] * shape[i, 1]
        col = start[i, 0] + offset % shape[i, 0]
        row = start[i, 1] + offset // shape[i, 0]
        x, y = (col + .5) * _PITCH, (row + .5) * _PITCH
        valid = ((x <= hi[i, 0] + extent) & (x >= lo[i, 0] - extent) &
                 (y <= hi[i, 1] + extent) & (y >= lo[i, 1] - extent))
        forward = np.where(normals[i, 2] >= 0, 1, -1)
        for j in range(3):
            a, b = t[i, j - 1], t[i, j]
            dx, dy = (b[:, :2] - a[:, :2]).T
            side = (x - a[:, 0]) * dy - (y - a[:, 1]) * dx
            valid &= side * forward <= (abs(dx) + abs(dy)) * extent + 1e-6
        i = i[valid]
        nx, ny, nz = normals[i].T
        px, py, pz = t[i, 0].T
        with np.errstate(divide="ignore", invalid="ignore"):
            z = pz - ((x[valid] - px) * nx + (y[valid] - py) * ny) / nz
            spread = extent * (abs(nx) + abs(ny)) / abs(nz)
            low = np.where(nz == 0, lo[i, 2], np.maximum(lo[i, 2], z - spread))
            high = np.where(nz == 0, hi[i, 2], np.minimum(hi[i, 2], z + spread))
        key = ((row[valid] * _ROW + col[valid]) * _COLUMN)
        vertical = nz == 0
        if vertical.any():
            low[vertical], high[vertical] = _wall_heights(
                t[i[vertical]], x[valid][vertical], y[valid][vertical], extent)
            hit = ~vertical | (low <= high)
            key, low, high = key[hit], low[hit], high[hit]
        yield key, low, high


def _supports(bounds, floor, solids, radius, height, *, terrace=False):
    step_q = 6 if terrace else 1
    samples = [key + (np.rint(z / step_q).astype(np.int64) * step_q if step_q > 1 else np.rint(z).astype(np.int64))
               for key, z, _ in _raster(floor, floor=True)]
    if not samples:
        return []
    keys = np.unique(np.concatenate(samples))
    # Overlapping render seams can put several supports less than one
    # step apart at the same XY. Only the highest has free space above it.
    keys = keys[np.diff(keys, append=np.iinfo(np.int64).max // 2) >= height]
    # For each foot height find the highest blocker that starts below the head.
    # Because each column owns a whole signed-short range, a running maximum
    # can't leak a blocker from one column into a subsequent column.
    # Match exact hull radius clearance: wall_extent + steps * _PITCH == radius.
    steps = max(0, (int(radius) - 1) // _PITCH)
    wall_extent = float(radius - steps * _PITCH)
    spans = list(_raster(solids, floor=False, extent=wall_extent))
    if spans:
        lows = np.concatenate([key + np.floor(z).astype(np.int64) for key, z, _ in spans])
        highs = np.concatenate([key + np.ceil(z).astype(np.int64) for key, _, z in spans])
        order = lows.argsort()
        stop = np.searchsorted(lows[order], keys + height)
        highest = np.maximum.accumulate(highs[order])[np.maximum(0, stop - 1)]
        keys = keys[(stop == 0) | (highest <= keys + _STEP + step_q // 2)]

    # Erode *the union* of compatible spans using octagonal chamfer erosion
    # (alternating 4-neighbor cardinal and 8-neighbor steps) so 45-degree
    # hallways and curved staircases match Euclidean hull radius without sqrt(2)
    # square over-inflation, and scale diagonal step rise by sqrt(2).
    for step_idx in range(steps):
        if not len(keys):
            return []
        keep = np.ones(len(keys), dtype=bool)
        deltas = (1, _ROW) if (step_idx % 2 == 0 and steps > 1) else (1, _ROW - 1, _ROW, _ROW + 1)
        for delta in deltas:
            tol = _STEP if delta in (1, _ROW) else 24
            for sign in (-1, 1):
                target = keys + sign * delta * _COLUMN
                index = np.searchsorted(keys, target - tol)
                keep &= keys[np.minimum(index, len(keys) - 1)] <= target + tol
                keep &= index < len(keys)
        keys = keys[keep]

    cols, z = np.divmod(keys + 32768, _COLUMN)
    y, x = np.divmod(cols + _ROW // 2, _ROW)
    x = (x - _ROW // 2) * _PITCH
    y *= _PITCH
    z -= 32768
    inside = ((x >= bounds[0] + radius) & (x + _PITCH <= bounds[3] - radius) &
              (y >= bounds[1] + radius) & (y + _PITCH <= bounds[4] - radius) &
              (z >= bounds[2]) & (z + height <= bounds[5]))
    return sorted(zip(z[inside].tolist(), y[inside].tolist(), x[inside].tolist()))


def _rectangles(samples):
    """Coalesce horizontal runs of equal height, then equal runs across rows."""
    cells = []
    previous = {}
    for (z, y), points in groupby(samples, key=lambda p: p[:2]):
        runs = {}
        for _, run in groupby(enumerate(points), key=lambda p: p[1][2] - p[0] * _PITCH):
            xs = [pt[2] for _, pt in run]
            lo, hi = xs[0], xs[-1] + _PITCH
            key = (lo, hi, z)
            old = previous.get(key)
            if old is None or cells[old].top != y:
                old = len(cells)
                cells.append(_Cell(lo, y, z, hi, y + _PITCH))
            else:
                cells[old] = _Cell(lo, cells[old].y, z, hi, y + _PITCH)
            runs[key] = old
        previous = runs
    return cells


def _approaches(bounds, doors, solids, radius, height):
    """The standard frame is wider than its 384 clear width and 32 return."""
    strips = []
    triangles = np.asarray(solids).reshape(-1, 3, 3)
    mins, maxs = triangles.min(axis=1), triangles.max(axis=1)
    inward = 32 + radius
    lo = [math.ceil(bounds[i] + inward) for i in (0, 1)]
    hi = [math.floor(bounds[i+3] - inward) for i in (0, 1)]
    for door in doors:
        if len(door) != 6 or any(int(x) != x for x in door):
            raise ValueError("AAS door coordinates must be integral")
        axis = 0 if door[0] == door[3] else 1
        side = 1 - axis
        if (door[axis] != door[axis+3] or door[side+3] - door[side] != 512
                or door[5] - door[2] < height):
            raise ValueError("Expected a 512-wide standard doorway with headroom")
        z = int(door[2])
        mid = int(door[side]) + 256
        half = 192 - radius
        start, end = [0, 0], [0, 0]
        start[side], end[side] = mid - half, mid + half
        face = int(door[axis])
        if face == bounds[axis]:
            start[axis], end[axis] = face - radius, face + inward
            ledge = 3 if axis else 0
        elif face == bounds[axis + 3]:
            start[axis], end[axis] = face - inward, face + radius
            ledge = 1 if axis else 2
        else:
            raise ValueError("AAS doorway plane must be on a wall of the module")
        if start[side] < lo[side] or end[side] > hi[side]:
            raise ValueError("Doorway too close to the corner for a standard approach")
        opening = ((maxs[:, side] > mid - 192) & (mins[:, side] < mid + 192) &
                   (maxs[:, axis] > start[axis] - radius) & (mins[:, axis] < end[axis] + radius) &
                   (maxs[:, 2] > z + _STEP) & (mins[:, 2] < z + height))
        if opening.any():
            raise ValueError("Blocked AAS door approach")
        strips.append(_Cell(*start, z, *end, ledge))
    # The frame walls are already inset analytically by their return plus
    # the hull radius. Rasterizing them as well can move the inside edge
    # by one grid cell and leave an incomplete transverse seam.
    interior = ((maxs[:, 0] > lo[0] - radius) & (mins[:, 0] < hi[0] + radius) &
                (maxs[:, 1] > lo[1] - radius) & (mins[:, 1] < hi[1] + radius))
    return lo, hi, strips, triangles[interior]


def _cells(bounds, doors, floor, solids, radius, height):
    if doors:
        lo, hi, strips, solids = _approaches(bounds, doors, solids, radius, height)
    cells = _rectangles(_supports(bounds, floor, solids, radius, height, terrace=not doors))
    if doors:
        # Trim the sampled floor at the exact inside edge, preserving holes
        # and blocked space. No part except a strip may touch the next room.
        cells = [_Cell(max(c.x, lo[0]), max(c.y, lo[1]), c.z,
                       min(c.right, hi[0]), min(c.top, hi[1])) for c in cells]
        cells = [c for c in cells if c.right - c.x >= 3 and c.top - c.y >= 3]
        cells.extend(strips)
    if any(c.x < -32768 or c.y < -32768 or c.right > 32767 or c.top > 32767 for c in cells):
        raise ValueError("Recenter the module to accommodate the AAS door overhang")
    if not cells or len(cells) > 65535:
        raise ValueError(f"AAS has {len(cells)} clear areas for a {2 * radius} unit hull")
    return cells


def _sides(c):
    # axis, constant coordinate, transverse start and end, across-edge sign
    yield 0, c.x, c.y, c.top, -1
    yield 1, c.top, c.x, c.right, 1
    yield 0, c.right, c.y, c.top, 1
    yield 1, c.y, c.x, c.right, -1


def _point(axis, along, across, z):
    return (along, across, z) if axis == 0 else (across, along, z)


def _walk(out, a, b, axis, pos, lo, hi, za, zb):
    """Both directions, one unit inside each floor. Match the table's 5u inset."""
    mid = int((lo + hi) / 2)
    offsets = {mid}
    if hi - lo > 10:
        length = hi - lo - 10
        parts = max(1, math.ceil(length / 576))
        offsets.update(int(lo + 5 + k * length / parts) for k in range(parts + 1))
    for t in sorted(offsets):
        p = _point(axis, pos - 1, t, za)
        q = _point(axis, pos + 1, t, zb)
        for u, v, s, e in ((a, b, p, q), (b, a, q, p)):
            out.reachabilities.append(aas.Reachability(32, 5, u, v, 0, *s, *e, bytes(8), -1, -1))


def _topology(out, cells):
    """Split T junctions, share coplanar edges and add reaches across clear steps."""
    sides = defaultdict(list)
    for i, cell in enumerate(cells, 1):
        for axis, pos, lo, hi, sign in _sides(cell):
            sides[axis, pos, sign].append((lo, hi, cell.z, i))
    vertices, edges = {}, {}
    neighbors = [set() for _ in range(len(cells) + 1)]

    def vertex(point):
        if point not in vertices:
            vertices[point] = len(out.vertices)
            out.vertices.append(aas.Vertex(*point))
        return vertices[point]

    for i, cell in enumerate(cells, 1):
        first = len(out.edgeIndex)
        for k, (axis, pos, lo, hi, sign) in enumerate(_sides(cell)):
            split = {lo, hi}
            for start, end, z, j in sides[axis, pos, -sign]:
                left, right = max(lo, start), min(hi, end)
                if right <= left or abs(cell.z - z) > _STEP:
                    continue
                split.update((left, right))
                if sign == 1 and right - left >= 3:
                    _walk(out, i, j, axis, pos, left, right, cell.z, z)
                    neighbors[i].add(j)
                    neighbors[j].add(i)
            ids = [vertex(_point(axis, pos, t, cell.z)) for t in sorted(split, reverse=k >= 2)]
            for a, b in zip(ids, ids[1:]):
                if (b, a) in edges:
                    idx = -edges[b, a]
                    out.edges[-idx].flags = 0xc00
                else:
                    idx = edges[a, b] = len(out.edges)
                    out.edges.append(aas.Edge(a, b, 0xc02 if k == cell.ledge else 0xc01))
                out.edgeIndex.append(aas.IndexEntry(idx))
        out.areas.append(aas.Area(8, 10, len(out.edgeIndex) - first, first, 0, 0, 0, -1, -1,
                                  0, 0, 0, 0, 0, 0, 0))
        out.areaBounds.append(aas.AreaBounds(cell.x, cell.y, cell.z, cell.right, cell.top, cell.z))
    out.relink_reachabilities()
    return neighbors


def _slice_z_spans(tris, normals, lo, hi, x0, x1, y0, y1):
    """Exact Z intervals [z_low, z_high] of triangles intersecting XY box [x0, x1] x [y0, y1]."""
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    ex, ey = 0.5 * (x1 - x0), 0.5 * (y1 - y0)
    mask = ((lo[:, 0] <= x1) & (hi[:, 0] >= x0) & (lo[:, 1] <= y1) & (hi[:, 1] >= y0))
    if not mask.any():
        return np.empty(0), np.empty(0)
    sub_t, sub_n = tris[mask], normals[mask]
    sub_lo, sub_hi = lo[mask], hi[mask]
    forward = np.where(sub_n[:, 2] >= 0, 1.0, -1.0)
    valid = np.ones(len(sub_t), dtype=bool)
    for j in range(3):
        a, b = sub_t[:, j - 1], sub_t[:, j]
        dx, dy = b[:, 0] - a[:, 0], b[:, 1] - a[:, 1]
        side = (cx - a[:, 0]) * dy - (cy - a[:, 1]) * dx
        valid &= side * forward <= abs(dy) * ex + abs(dx) * ey + 1.e-6
    if not valid.any():
        return np.empty(0), np.empty(0)
    sub_t, sub_n = sub_t[valid], sub_n[valid]
    sub_lo, sub_hi = sub_lo[valid], sub_hi[valid]
    nx, ny, nz = sub_n.T
    px, py, pz = sub_t[:, 0].T
    with np.errstate(divide="ignore", invalid="ignore"):
        z = pz - ((cx - px) * nx + (cy - py) * ny) / nz
        spread = (ex * abs(nx) + ey * abs(ny)) / abs(nz)
        z_low = np.where(nz == 0, sub_lo[:, 2], np.maximum(sub_lo[:, 2], z - spread))
        z_high = np.where(nz == 0, sub_hi[:, 2], np.minimum(sub_hi[:, 2], z + spread))
    vert = nz == 0
    if vert.any():
        vt = sub_t[vert]
        d = np.roll(vt, -1, axis=1) - vt
        s0 = np.zeros(vt.shape[:2])
        s1 = np.ones(vt.shape[:2])
        for ax, ctr, ext in ((0, cx, ex), (1, cy, ey)):
            delta = ctr - vt[:, :, ax]
            step = d[:, :, ax]
            flat = step == 0
            safe = np.where(flat, 1.0, step)
            mid, sp = delta / safe, ext / np.abs(safe)
            s0 = np.maximum(s0, np.where(flat, 0.0, mid - sp))
            s1 = np.minimum(s1, np.where(flat, np.where(np.abs(delta) <= ext, 1.0, -1.0), mid + sp))
        keep = s0 <= s1 + 1.e-9
        vz0 = vt[:, :, 2] + s0 * d[:, :, 2]
        vz1 = vt[:, :, 2] + s1 * d[:, :, 2]
        v_lo = np.where(keep, np.minimum(vz0, vz1), np.inf).min(1)
        v_hi = np.where(keep, np.maximum(vz0, vz1), -np.inf).max(1)
        z_low[vert], z_high[vert] = v_lo, v_hi
    hit = z_low <= z_high
    return z_low[hit], z_high[hit]


def _contiguous_runs(flags, start_coord, min_width):
    """Find contiguous True runs of width >= min_width along _PITCH slices."""
    runs = []
    run_start = None
    for idx, ok in enumerate(flags):
        if ok and run_start is None:
            run_start = idx
        elif not ok and run_start is not None:
            if (idx - run_start) * _PITCH >= min_width:
                runs.append((start_coord + run_start * _PITCH, start_coord + idx * _PITCH))
            run_start = None
    if run_start is not None and (len(flags) - run_start) * _PITCH >= min_width:
        runs.append((start_coord + run_start * _PITCH, start_coord + len(flags) * _PITCH))
    return runs


def _dedup_runs(runs, min_sep=192.0):
    """Keep distinct openings along a shared wall while coalescing fragmented sub-openings."""
    if len(runs) <= 1:
        return runs
    kept = []
    for lo, hi in sorted(runs, key=lambda r: -(r[1] - r[0])):
        mid = 0.5 * (lo + hi)
        if any(abs(mid - 0.5 * (klo + khi)) < min_sep for klo, khi in kept):
            continue
        kept.append((lo, hi))
    return sorted(kept)


def _within_walk_hops(ia, ib, neighbors, max_hops=5):
    if ia == ib:
        return True
    seen = {ia}
    frontier = [ia]
    for _ in range(max_hops):
        nxt = []
        for u in frontier:
            for v in neighbors[u]:
                if v == ib:
                    return True
                if v not in seen:
                    seen.add(v)
                    nxt.append(v)
        if not nxt:
            break
        frontier = nxt
    return False


def _traversals(out, cells, solids, radius, height, size, neighbors):
    """Emit baked native SnapMap AAS traversals across climbable ledges and waist-high openings."""
    tris = np.asarray(solids, dtype=np.float64).reshape(-1, 3, 3)
    if not len(tris) or len(cells) < 2:
        return
    # The traversal library opens its default path lazily. Linked checkouts
    # share the ignored reference dump with the primary checkout.
    if not Path(T.DECL_PATH).is_file():
        T.DECL_PATH = str(local_input(Path(T.DECL_PATH).relative_to(T.REPO)))
    normals = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    keep = np.linalg.norm(normals, axis=1) > 1.e-8
    tris, normals = tris[keep], normals[keep]
    t_lo, t_hi = tris.min(axis=1), tris.max(axis=1)

    demons = tuple(m for m in T.MONSTERS if size == 48 or m.key not in ("zombie", "hellified_soldier"))
    steps = max(0, (int(radius) - 1) // _PITCH)
    min_aperture = 68.0 if size == 48 else (115.0 if size == 96 else 145.0)
    min_run_width = max(32, int(size) - 16)
    crossings = []

    def pt_i(axis, along, across, z):
        al, ac, zi = int(round(along)), int(round(across)), int(round(z))
        return (al, ac, zi) if axis == 0 else (ac, al, zi)

    def resolves(pt, area_id):
        return augment.point_area(out, pt[0], pt[1], pt[2] + 2) == area_id

    # Pre-bucket triangles into 256-unit XY tiles so corridor queries never scan the whole map's triangle array.
    tri_grid = defaultdict(list)
    tx0_all = (t_lo[:, 0].astype(np.int64)) // 256
    tx1_all = (t_hi[:, 0].astype(np.int64)) // 256
    ty0_all = (t_lo[:, 1].astype(np.int64)) // 256
    ty1_all = (t_hi[:, 1].astype(np.int64)) // 256
    for ti in range(len(tris)):
        for tx in range(int(tx0_all[ti]), int(tx1_all[ti]) + 1):
            for ty in range(int(ty0_all[ti]), int(ty1_all[ti]) + 1):
                tri_grid[tx, ty].append(ti)

    # Index cells by (b_min // 64, transverse // 256) and skip strips narrower than min_run_width.
    max_gap = 2 * int(radius) + 96
    for axis in (0, 1):
        grid = defaultdict(list)
        for ib, cb in enumerate(cells, 1):
            b_lo, b_hi = (cb.y, cb.top) if axis == 0 else (cb.x, cb.right)
            if b_hi - b_lo < min_run_width:
                continue
            b_min = cb.x if axis == 0 else cb.y
            bx = b_min // 64
            for by in range(b_lo // 256, b_hi // 256 + 1):
                grid[bx, by].append((ib, cb))
        for ia, ca in enumerate(cells, 1):
            a_lo, a_hi = (ca.y, ca.top) if axis == 0 else (ca.x, ca.right)
            if a_hi - a_lo < min_run_width:
                continue
            a_min, a_max = (ca.x, ca.right) if axis == 0 else (ca.y, ca.top)
            seen_ib = set()
            candidates = []
            for bx in range(a_max // 64, (a_max + max_gap) // 64 + 1):
                for by in range(a_lo // 256, a_hi // 256 + 1):
                    for ib, cb in grid.get((bx, by), ()):
                        if ib not in seen_ib:
                            seen_ib.add(ib)
                            candidates.append((ib, cb))
            for ib, cb in candidates:
                if ia == ib or ib in neighbors[ia]:
                    continue
                b_min, b_max = (cb.x, cb.right) if axis == 0 else (cb.y, cb.top)
                gap = b_min - a_max
                if gap < 0 or gap > max_gap:
                    continue
                b_lo, b_hi = (cb.y, cb.top) if axis == 0 else (cb.x, cb.right)
                left, right = max(a_lo, b_lo), min(a_hi, b_hi)
                if right - left < min_run_width:
                    continue

                dz = cb.z - ca.z
                if not ((_STEP < abs(dz) <= 384 and gap <= 2 * radius + 48)
                        or (abs(dz) <= 48 and gap >= max(16, int(radius)))):
                    continue
                if _within_walk_hops(ia, ib, neighbors, max_hops=10):
                    continue
                pair_weight = min((ca.right - ca.x) * (ca.top - ca.y), (cb.right - cb.x) * (cb.top - cb.y))
                # Gather corridor triangles from overlapped 256-unit XY tiles.
                c_x0, c_x1 = (a_max - 2.0, b_min + 2.0) if axis == 0 else (left, right)
                c_y0, c_y1 = (left, right) if axis == 0 else (a_max - 2.0, b_min + 2.0)
                c_z0 = min(ca.z, cb.z) - 2.0
                c_z1 = max(ca.z, cb.z) + height + 16.0
                cand_tris = set()
                for tx in range(int(math.floor(c_x0)) // 256, int(math.floor(c_x1)) // 256 + 1):
                    for ty in range(int(math.floor(c_y0)) // 256, int(math.floor(c_y1)) // 256 + 1):
                        cand_tris.update(tri_grid.get((tx, ty), ()))
                if cand_tris:
                    t_idx = np.fromiter(cand_tris, dtype=np.int64, count=len(cand_tris))
                    cl = t_lo[t_idx]
                    ch = t_hi[t_idx]
                    cmask = ((cl[:, 0] <= c_x1) & (ch[:, 0] >= c_x0)
                             & (cl[:, 1] <= c_y1) & (ch[:, 1] >= c_y0)
                             & (cl[:, 2] <= c_z1) & (ch[:, 2] >= c_z0))
                    t_idx = t_idx[cmask]
                    sub_t, sub_n = tris[t_idx], normals[t_idx]
                    sub_lo, sub_hi = cl[cmask], ch[cmask]
                else:
                    sub_t = np.empty((0, 3, 3))
                    sub_n = sub_lo = sub_hi = np.empty((0, 3))

                n_slices = max(1, (right - left) // _PITCH)
                # Case 1: Ledge climb / drop (_STEP < |dz| <= 384).
                if _STEP < abs(dz) <= 384 and gap <= 2 * radius + 48:
                    low_i, low_c, high_i, high_c, sgn_to_low = (
                        (ia, ca, ib, cb, -1) if dz > 0 else (ib, cb, ia, ca, 1)
                    )
                    drop = float(abs(dz))
                    clear_flags = []
                    for s_idx in range(n_slices):
                        t0 = left + s_idx * _PITCH + 0.5
                        t1 = min(right, left + (s_idx + 1) * _PITCH) - 0.5
                        if t1 <= t0:
                            clear_flags.append(False)
                            continue
                        sx0, sx1 = (a_max - 2.0, b_min + 2.0) if axis == 0 else (t0, t1)
                        sy0, sy1 = (t0, t1) if axis == 0 else (a_max - 2.0, b_min + 2.0)
                        zl, zh = _slice_z_spans(sub_t, sub_n, sub_lo, sub_hi, sx0, sx1, sy0, sy1)
                        blocked_head = ((zh > high_c.z + _STEP) & (zl < high_c.z + height)).any()
                        clear_flags.append(not blocked_head)
                    for run_lo, run_hi in _dedup_runs(_contiguous_runs(clear_flags, left, min_run_width)):
                        mid_t = 0.5 * (run_lo + run_hi)
                        high_min, high_max = (high_c.x, high_c.right) if axis == 0 else (high_c.y, high_c.top)
                        low_min, low_max = (low_c.x, low_c.right) if axis == 0 else (low_c.y, low_c.top)
                        high_edge = high_min if sgn_to_low == -1 else high_max
                        low_edge = low_max if sgn_to_low == -1 else low_min
                        lip = high_edge + sgn_to_low * (steps * _PITCH)
                        inner_along = high_edge - sgn_to_low * min(4.0, max(1.0, 0.25 * (high_max - high_min)))
                        inner_pt = pt_i(axis, inner_along, mid_t, high_c.z)
                        if not resolves(inner_pt, high_i):
                            continue
                        up_specs, down_specs = [], []
                        for family, is_up, bucket in (("LEDGE_UP", True, up_specs), ("LEDGE_DOWN", False, down_specs)):
                            for mon in demons:
                                dist, _ratio, _why = T.select_distance(mon, family, drop)
                                if dist is None:
                                    continue
                                anim = T.animation(mon, family, dist)
                                if anim is None:
                                    continue
                                tt, prov = T.travel_time(mon, family, dist, anim)
                                if prov == "unknown" or tt <= 0:
                                    continue
                                want_outer = lip + sgn_to_low * abs(anim.offset_x)
                                if sgn_to_low == -1:
                                    outer_along = min(low_edge - 1.0, max(low_min + 2.0, want_outer))
                                else:
                                    outer_along = max(low_edge + 1.0, min(low_max - 2.0, want_outer))
                                outer_pt = pt_i(axis, outer_along, mid_t, low_c.z)
                                if not resolves(outer_pt, low_i):
                                    continue
                                start, end = (outer_pt, inner_pt) if is_up else (inner_pt, outer_pt)
                                d = -sgn_to_low if is_up else sgn_to_low
                                dxy = (float(d), 0.0) if axis == 0 else (0.0, float(d))
                                bucket.append(dict(
                                    demon=mon.key, family=family, anim=anim.path,
                                    travel_time=tt, travel_flags=mon.travel_flags, d30=mon.d30,
                                    from_area=low_i if is_up else high_i,
                                    to_area=high_i if is_up else low_i,
                                    start=start, end=end, dir=dxy,
                                ))
                        if up_specs and down_specs:
                            crossings.append((pair_weight * (run_hi - run_lo), low_i, high_i, up_specs + down_specs))

                # Case 2: Waist-high window-sill / barrier vault (|dz| <= 48, LEAP_ACROSS).
                elif abs(dz) <= 48 and gap >= max(16, int(radius)):
                    base_z = float(max(ca.z, cb.z))
                    vault_flags = []
                    for s_idx in range(n_slices):
                        t0 = left + s_idx * _PITCH + 0.5
                        t1 = min(right, left + (s_idx + 1) * _PITCH) - 0.5
                        if t1 <= t0:
                            vault_flags.append(False)
                            continue
                        sx0, sx1 = (a_max - 2.0, b_min + 2.0) if axis == 0 else (t0, t1)
                        sy0, sy1 = (t0, t1) if axis == 0 else (a_max - 2.0, b_min + 2.0)
                        zl, zh = _slice_z_spans(sub_t, sub_n, sub_lo, sub_hi, sx0, sx1, sy0, sy1)
                        if not len(zl):
                            vault_flags.append(False)
                            continue
                        low_obs = (zh > base_z + _STEP) & (zl <= base_z + 84.0)
                        if not low_obs.any():
                            vault_flags.append(False)
                            continue
                        sill_top = float(zh[low_obs].max())
                        if sill_top > base_z + 84.0:
                            vault_flags.append(False)
                            continue
                        upper_obs = zh > sill_top + 1.0
                        lintel_bot = float(np.maximum(sill_top, zl[upper_obs]).min()) if upper_obs.any() else (base_z + 512.0)
                        vault_flags.append(lintel_bot - sill_top >= min_aperture)
                    for run_lo, run_hi in _dedup_runs(_contiguous_runs(vault_flags, left, int(size))):
                        mid_t = 0.5 * (run_lo + run_hi)
                        lip_a = a_max + radius
                        lip_b = b_min - radius
                        fwd_specs, rev_specs = [], []
                        for is_fwd, src_i, dst_i, sz, ez, bucket in (
                            (True, ia, ib, ca.z, cb.z, fwd_specs),
                            (False, ib, ia, cb.z, ca.z, rev_specs),
                        ):
                            for mon in demons:
                                # Target at least the shipped 150u horizontal leap envelope where room space allows.
                                nom_off = 32.0
                                anim64 = T.animation(mon, "LEAP_ACROSS", 64)
                                if anim64 is not None:
                                    nom_off = max(24.0, abs(anim64.offset_x))
                                if is_fwd:
                                    s_al = min(a_max - 2.0, max(a_min + 2.0, lip_a - max(nom_off, 40.0)))
                                    min_land = max(b_min + 2.0, s_al + 152.0)
                                    e_al = max(b_min + 2.0, min(b_max - 2.0, min_land))
                                else:
                                    s_al = max(b_min + 2.0, min(b_max - 2.0, lip_b + max(nom_off, 40.0)))
                                    max_land = min(a_max - 2.0, s_al - 152.0)
                                    e_al = min(a_max - 2.0, max(a_min + 2.0, max_land))
                                s_pt = pt_i(axis, s_al, mid_t, sz)
                                e_pt = pt_i(axis, e_al, mid_t, ez)
                                if not (resolves(s_pt, src_i) and resolves(e_pt, dst_i)):
                                    continue
                                span = max(64.0, float(abs(e_pt[axis] - s_pt[axis])))
                                cands = T.available(mon, "LEAP_ACROSS")
                                if not cands:
                                    continue
                                dist = min(cands, key=lambda q: (abs(q - span), q))
                                if span / float(dist) > 3.5:
                                    continue
                                anim = T.animation(mon, "LEAP_ACROSS", dist)
                                if anim is None:
                                    continue
                                tt, prov = T.travel_time(mon, "LEAP_ACROSS", dist, anim)
                                if prov == "unknown" or tt <= 0:
                                    continue
                                d = 1.0 if is_fwd else -1.0
                                dxy = (d, 0.0) if axis == 0 else (0.0, d)
                                bucket.append(dict(
                                    demon=mon.key, family="LEAP_ACROSS", anim=anim.path,
                                    travel_time=tt, travel_flags=mon.travel_flags, d30=mon.d30,
                                    from_area=src_i, to_area=dst_i,
                                    start=s_pt, end=e_pt, dir=dxy,
                                ))
                        if fwd_specs and rev_specs:
                            crossings.append((pair_weight * (run_hi - run_lo), ia, ib, fwd_specs + rev_specs))

    if not crossings:
        return

    # Prioritize major room/courtyard crossings, enforce DOOM 2016's hard 256-reachabilities-per-area
    # runtime cap (with margin for runtime merge links), and stay well below Area.first_trav_point's u16 limit.
    max_area_reach = 224
    area_out = Counter(r.from_area for r in out.reachabilities)
    area_in = Counter(r.to_area for r in out.reachabilities)
    crossings.sort(key=lambda item: -item[0])
    specs = []
    reciprocated = []
    for _w, u, v, group in crossings:
        if len(specs) + len(group) > 4096:
            continue
        add_out = Counter(s["from_area"] for s in group)
        add_in = Counter(s["to_area"] for s in group)
        if (any(area_out[a] + n > max_area_reach for a, n in add_out.items())
                or any(area_in[a] + n > max_area_reach for a, n in add_in.items())):
            continue
        area_out.update(add_out)
        area_in.update(add_in)
        specs.extend(group)
        reciprocated.append((u, v))

    if not specs:
        return

    for u, v in reciprocated:
        neighbors[u].add(v)
        neighbors[v].add(u)

    specs.sort(key=lambda s: (s["from_area"], s["to_area"], s["family"], s["demon"]))
    anim_index = {}
    for s in specs:
        if s["anim"] not in anim_index:
            raw_anim = s["anim"].encode("ascii")
            if len(raw_anim) >= 128:
                raise ValueError(f"Traversal animation name exceeds 127 bytes: {s['anim']}")
            anim_index[s["anim"]] = len(out.traversalAnimNames)
            out.traversalAnimNames.append(aas.Name128(raw_anim.ljust(128, b"\0")))

    base = len(out.reachabilities)
    for k, s in enumerate(specs):
        sx, sy, sz = s["start"]
        ex, ey, ez = s["end"]
        out.reachabilities.append(aas.Reachability(
            s["travel_flags"], s["travel_time"], s["from_area"], s["to_area"],
            0, sx, sy, sz, ex, ey, ez, bytes(8), -1, -1,
        ))
        dx, dy = s["dir"]
        out.traversalPoints.append(aas.TraversalPoint(
            float(sx), float(sy), float(sz),
            float(ex), float(ey), float(ez),
            aas._u16(int(round(dx * T.DIR_UNIT))),
            aas._u16(int(round(dy * T.DIR_UNIT))),
            0, 0, 0, 0,
            anim_index[s["anim"]], 0,
            base + k,
            T.TP_W2C, T.TP_W2E, s["d30"],
            s["from_area"], s["to_area"],
            T.TP_W38, T.TP_W3A,
        ))

    for j, tp in enumerate(out.traversalPoints):
        if j == 0:
            continue
        area = out.areas[tp.w34]
        if area.num_trav_point == 0:
            area.first_trav_point = j
        area.num_trav_point += 1
    out.relink_reachabilities()


def _clusters(out, cells, neighbors):
    # Each connected component is one cluster. An isolated ledge does not
    # become reachable by inventing a reverse jump or falling link.
    for i in range(1, len(out.areas)):
        if out.areas[i].cluster:
            continue
        cluster = len(out.clusters)
        if cluster >= 32768:
            raise ValueError("AAS cluster index exceeds signed 16 bits")
        stack, count = [i], 0
        while stack:
            j = stack.pop()
            area = out.areas[j]
            if not area.cluster:
                area.cluster, area.cluster_area_num = cluster, count
                count += 1
                stack.extend(sorted(neighbors[j]))
        out.clusters.append(aas.Cluster(count, count, 0, 0))

    exits = [i for i, c in enumerate(cells, 1) if c.ledge >= 0]
    if (any(not neighbors[i] for i in exits)
            or len({out.areas[i].cluster for i in exits}) > 1):
        raise ValueError("AAS door approaches do not share a traversable floor")


def _tree(out, cells, height):
    """Median XY cuts over rectangles, then the vertical intervals of a column."""
    lookup = {}

    def reserve(axis, value):
        normal = [0, 0, 0]
        normal[axis] = 1
        key = (*normal, -value)
        if key not in lookup:
            lookup[key] = len(out.planes)
            out.planes.append(aas.Plane(*key))
        node = aas.Node(lookup[key], int(axis == 2), 0, 0)
        out.nodes.append(node)
        return node

    def build(indices, depth):
        if depth > 120:
            raise ValueError("AAS tree leaves no depth for placement")
        base = len(out.nodes)
        if len(indices) == 1:
            i = indices[0]
            cell = cells[i - 1]
            for axis, sign, value in ((0, 1, cell.x), (0, -1, cell.right),
                                      (1, 1, cell.y), (1, -1, cell.top),
                                      (2, 1, cell.z - 9.6), (2, -1, cell.z + height)):
                # Match the split convention (lo, hi]. On a shared edge
                # the branch with the lower coordinates owns equality.
                node = reserve(axis, value)
                if sign > 0:
                    node.child0 = len(out.nodes)
                else:
                    node.child1 = len(out.nodes)
            out.nodes[-1].child1 = -i
            return base
        best = None
        coords = [boxes[i] for i in indices]
        for axis in (0, 1, 2):
            # Prefer exact separations. If a long rectangle straddles a
            # cut, reference the same area in both branches.
            faces = sorted({p[axis] for p in coords} | {p[axis+3] for p in coords})
            if len(faces) < 3:
                continue
            for value in dict.fromkeys((faces[len(faces) // 2], faces[1], faces[-2])):
                pos = [i for i in indices if boxes[i][axis+3] > value]
                neg = [i for i in indices if boxes[i][axis] < value]
                large = max(len(pos), len(neg))
                if large == len(indices):
                    continue
                score = large + len(pos) + len(neg)
                if best is None or score < best[0]:
                    best = score, axis, value, pos, neg
        if best is None:
            raise ValueError("Overlapping floor slabs in AAS")
        _, axis, value, pos, neg = best
        node = reserve(axis, value)
        node.child0 = build(pos, depth + 1)
        node.child1 = build(neg, depth + 1)
        return base

    boxes = [None] + [(c.x, c.y, c.z - 9.6, c.right, c.top, c.z + height - 9.6) for c in cells]
    build(list(range(1, len(boxes))), 1)
    out.trees.append(aas.Tree(0, 0, 1, 1, 1, len(boxes)))


def _pvs(out):
    """Conservative obstacle neighborhood. Include every vertically stacked layer.

    Tiles overestimate the 1024-unit influence radius. Encode their unions
    with seven literal bits per byte and the engine's 6/14-bit skip tokens.
    """
    def tiles(box, pad=0):
        for x in range((box.minx-pad)//256, (box.maxx+pad)//256 + 1):
            for y in range((box.miny-pad)//256, (box.maxy+pad)//256 + 1):
                yield x, y

    def zeros(match):
        bits = len(match[0])*7
        encoded = bytearray()
        while bits:
            n = min(16384, bits) - 1
            if n < 64:
                encoded.append(128 | n)
            else:
                encoded.extend((192 | (n & 63), n >> 6))
            bits -= n + 1
        return bytes(encoded)

    masks = defaultdict(int)
    for i, box in enumerate(out.areaBounds[1:], 1):
        bit = 1 << (i + i//7)
        for key in tiles(box):
            masks[key] |= bit
    radius = int(out.settings["obstaclePVSRadius"])
    tokens = [aas.ObstaclePvsByte(i) for i in range(256)]
    width = (len(out.areas) + 6)//7
    encoded_cache = {}
    for area, box in zip(out.areas[1:], out.areaBounds[1:], strict=True):
        area.first_obstacle_pvs = len(out.obstaclePVS)
        window = ((box.minx - radius) // 256, (box.maxx + radius) // 256,
                  (box.miny - radius) // 256, (box.maxy + radius) // 256)
        chunk = encoded_cache.get(window)
        if chunk is None:
            mask = 0
            for x in range(window[0], window[1] + 1):
                for y in range(window[2], window[3] + 1):
                    mask |= masks.get((x, y), 0)
            row = mask.to_bytes(width, "little")
            # The final literal may contain padding bits, so never skip it.
            encoded = re.sub(rb"\x00{3,}", zeros, row[:-1]) + row[-1:]
            chunk = tuple(tokens[b] for b in encoded)
            encoded_cache[window] = chunk
        out.obstaclePVS.extend(chunk)


def encode(size, bounds, doors, floor, solids) -> bytes:
    """Build one class of static walk navigation from upward supports and solids."""
    if size not in (48, 96, 128):
        raise ValueError(f"Unknown monster hull {size}")
    if len(bounds) != 6 or any(not -32768 <= x <= 32767 for x in bounds):
        raise ValueError("AAS requires finite signed-short module bounds")
    out = _profile(size)
    radius = out.settings["bbox_maxx"]
    height = out.settings["bbox_maxz"]
    # Stock monster96/monster128 physics boxes stand 96..136 units tall (Hellknight/Pinky 96..110, Baron 120,
    # Talisman Guard 128) while the AAS settings header declares 180; clear 128u human doorways without header drift.
    clearance = 96 if size == 48 else (height if doors else 128)
    cells = _cells(bounds, doors, floor, solids, radius, clearance)
    neighbors = _topology(out, cells)
    _tree(out, cells, clearance)
    _traversals(out, cells, solids, radius, clearance, size, neighbors)
    _clusters(out, cells, neighbors)
    _pvs(out)
    return aas.write_binary(out)
