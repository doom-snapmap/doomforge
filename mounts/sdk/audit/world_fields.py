"""Independent admission and placement checks for BCM8, SND v11 and ambientsh.

R2, build 13954591. Stock bytes and authored bytes share structural checks.
Only stock may use the additional topology and field kinds seen in retail.
"""
from __future__ import annotations

import math
import struct

import numpy as np


def _require(test, message):
    if not test:
        raise ValueError(message)


class _Cursor:
    """Bounds first, including before NumPy views or variable-size unpacking."""

    def __init__(self, data):
        self.data = memoryview(data)
        self.offset = 0

    def span(self, size):
        end = self.offset + size
        if end > len(self.data):
            raise ValueError(f"Short field at byte {self.offset}, expected {size} bytes")
        view = self.data[self.offset:end]
        self.offset = end
        return view

    def read(self, fmt):
        record = struct.Struct(">" + fmt)
        return record.unpack(self.span(record.size))

    def finish(self):
        _require(self.offset == len(self.data), f"Trailing data at byte {self.offset}")


def _tree(links, root, *, limit):
    """Return leaf IDs. The input trees are single-parent, unlike merged KD trees."""
    visited = set()
    leaves = set()
    stack = [(root, 1)]
    while stack:
        i, depth = stack.pop()
        if i < root:
            leaves.add(i)
            continue
        _require(root <= i < len(links) and i not in visited and depth <= limit,
                 f"Invalid child, repeated node or depth at BSP node {i}")
        visited.add(i)
        stack.extend((child, depth + 1) for child in links[i])
    _require(len(visited) == len(links) - root, "BSP has unreachable nodes")
    return leaves


def _valid_bounds(bounds):
    return all(map(math.isfinite, bounds)) and all(a <= b for a, b in zip(bounds[:3], bounds[3:]))


def _tables(body, *, stock):
    _require(len(body) >= 112, "Short BCM8 area")
    tables = []
    counts = []
    end = 112
    for i, stride in enumerate((16, 2, 16, 16, 2, 4, 16, 16, 16)):
        n, start = struct.unpack_from(">II", body, 36 + 8*i)
        _require(end <= start <= len(body) and start % stride == 0
                 and n <= (len(body) - start) // stride, f"Invalid BCM8 table {i}")
        if not stock:
            _require(not any(body[end:start]), f"Nonzero BCM8 padding at table {i}")
        end = start + n * stride
        tables.append(body[start:end])
        counts.append(n)
    _require(end == len(body), "BCM8 area has trailing bytes")
    size = sum((counts[k] + 7) // 8 for k in (3, 5, 6, 7))
    scratch = (size + 15) & ~15
    _require(scratch <= 0x3a0 and counts[5] <= 0x4000, "BCM8 visited bitsets or edge index overflow")
    _require(0 < counts[0] <= 65536 and counts[1] <= 65536 and 0 < counts[2] <= 256
             and counts[4] <= 65536 and counts[8] <= 65536, "BCM8 directory count overflow")
    return tables, counts, scratch


def _references(nodes, refs, counts):
    # Internal nodes can also have polygon and brush runs. Require full coverage.
    children = []
    end = 0
    brushes = np.zeros(counts[1], dtype=bool)
    for axis, first, distance, pos, neg, npoly, nbrush in struct.iter_unpack(">hHf4H", nodes):
        _require(-1 <= axis <= 2 and math.isfinite(distance), "Invalid BCM8 inner plane")
        _require(first == end and first + npoly + nbrush <= counts[1], "Invalid BCM8 inner reference span")
        end = first + npoly + nbrush
        brushes[first + npoly:end] = True
        if axis == -1:
            _require(not (pos or neg), "BCM8 terminal has children")
            children.append(())
        else:
            children.append((pos, neg))
    _tree(children, 0, limit=128)
    _require(end == counts[1], "Unused BCM8 inner references")
    values = np.frombuffer(refs, ">u2")
    for ids, size in ((values[~brushes], counts[3]), (values[brushes], counts[7])):
        usage = np.bincount(ids)
        _require(len(usage) == size and usage.all(), "BCM8 reference out of range or primitive unreachable")


def _pick_hits(faces, xy):
    """Vertical pick line. Keep every level, including overlapping ramps."""
    a, b, c = faces.astype(np.float64).transpose(1, 0, 2)
    u, v = b - a, c - a
    dx, dy = (xy - a[:, :2]).T
    det = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    _require(np.all(det > 0), "Placement floor includes a reversed or vertical face")
    s = (dx * v[:, 1] - dy * v[:, 0]) / det
    t = (dy * u[:, 0] - dx * u[:, 1]) / det
    valid = (s >= -1e-8) & (t >= -1e-8) & (s + t <= 1 + 1e-8)
    z = a[:, 2] + s * u[:, 2] + t * v[:, 2]
    return z[valid]


def _rings(data, counts, bounds, *, stock, floor, flight):
    polygons, directed, edges, vertices, brushes, planes = data[3:]
    edge = np.frombuffer(edges, ">u2").reshape(-1, 2)
    xyz = np.frombuffer(vertices, ">f4").reshape(-1, 4)[:, :3]
    _require(len(xyz) and np.isfinite(xyz).all() and np.all(edge < len(xyz)), "Invalid BCM8 vertex or edge")
    if not stock:
        _require(tuple(xyz.min(0)) + tuple(xyz.max(0)) == bounds, "BCM8 leaf does not enclose its vertices")
        _require(not floor or not flight, "A placement floor cannot also be a flight volume")
        _require(bool(counts[7]) == flight and counts[3] > 0, "Unexpected BCM8 brush or polygon count")
    # An occasional stock contour has collapsed to a pair of opposed edges.
    # No newly authored closed face is allowed to degenerate in this way.
    fields = np.frombuffer(polygons, ">u2").reshape(-1, 8).astype(np.int32)
    sizes = fields[:, 6] & 255
    starts = fields[:, 7]
    _require(np.all(sizes >= (2 if stock else 3)) and np.array_equal(starts + sizes, sizes.cumsum())
             and sizes.sum() <= counts[4], "Invalid BCM8 contour edge run")
    records = np.frombuffer(directed, ">u2")[:sizes.sum()]
    _require(np.all((records & 0x3fff) < counts[5]), "Invalid BCM8 directed edge index")
    src = edge[records & 0x3fff, records >> 15]
    dst = edge[records & 0x3fff, 1 - (records >> 15)]
    following = np.roll(src, -1)
    following[starts + sizes - 1] = src[starts]
    _require(np.array_equal(following, dst), "Open BCM8 polygon loop")
    picks = 0
    if not stock:
        width = 4 if flight else 3
        _require(np.all(sizes == width) and len(records) + 4 == counts[4]
                 and not (records & 0x4000).any(), "Noncanonical BCM8 edge stream")
        faces = xyz[src].reshape(-1, width, 3)
        extents = np.column_stack((np.floor(faces.min(1)), np.ceil(faces.max(1))))
        packed = fields[:, :6].astype(np.int16)
        _require(np.array_equal(extents.clip(-32768, 32767), packed), "Invalid BCM8 polygon bounds")
        a, b, c = faces[:, :3].astype(np.float64).transpose(1, 0, 2)
        normals = np.cross(b - a, c - a)
        _require(np.any(normals != 0, axis=1).all(), "Degenerate BCM8 polygon")
        if floor:
            # Inspect a representative support in each leaf, comparing a ray
            # intersection to the triangle's barycentric height.
            sample = (a[0] + b[0] + c[0]) / 3
            hits = _pick_hits(faces, sample[:2])
            _require(np.any(np.abs(hits - sample[2]) < .01), "Placement floor pick missed")
            picks = 1
    material_ids = fields[:, 6] >> 8
    if counts[7]:
        rows = np.frombuffer(brushes, ">u2").reshape(-1, 8).astype(np.int32)
        coefficients = np.frombuffer(planes, ">f4").reshape(-1, 4)
        _require(np.all((rows[:, 6] & 255) >= 4) and np.all(rows[:, 7] + (rows[:, 6] & 255) <= counts[8])
                 and np.isfinite(coefficients).all(), "Invalid BCM8 convex brush")
        material_ids = np.append(material_ids, rows[:, 6] >> 8)
        if flight:
            _require(counts[3:] == [6, 28, 12, 8, 1, 6], "Invalid flight volume topology")
            if not stock:
                minimum, maximum = np.reshape(bounds, (2, 3))
                expected = np.r_[np.floor(minimum), np.ceil(maximum)].clip(-32768, 32767)
                _require(np.array_equal(rows[0, :6].astype(np.int16), expected), "Wrong flight brush bounds")
                _require(np.allclose(np.linalg.norm(coefficients[:, :3], axis=1), 1.0),
                         "Non-unit flight plane")
                _require(np.all((normals * (a - (minimum + maximum) / 2)).sum(1) > 0),
                         "Reversed flight volume face")
            distances = xyz @ coefficients[:, :3].T + coefficients[:, 3]
            _require((distances <= .01).all() and np.all((np.abs(distances) <= .01).sum(0) == 4)
                     and len(np.unique(coefficients[:, :3], axis=0)) == 6,
                     "Flight brush is not bounded by six outward planes")
    _require(len(material_ids) and np.all(material_ids < counts[2]), "Missing BCM8 material")
    materials = np.frombuffer(data[2], ">u4").reshape(-1, 4)
    if not stock:
        allowed = (0x4000,) if flight else (1,) if floor else (0x01, 0x08, 0x10, 0x18)
        _require(np.all(materials[:, 2] <= 41) and np.isin(materials[:, 0], allowed).all(),
                 "Unexpected BCM8 surface type or content bits")
    return int(np.bitwise_or.reduce(materials[material_ids, 0])), picks


def _outer_bounds(splits, boxes, index):
    """Reject an inverted split before trying to pick a floor in the wrong leaf."""
    if index < 0:
        return boxes[~index]
    axis, distance, pos, neg = splits[index]
    front = _outer_bounds(splits, boxes, pos)
    back = _outer_bounds(splits, boxes, neg)
    _require(front[axis] >= distance >= back[axis + 3], f"Wrong side of BCM8 split {index}")
    return [min(a, b) if j < 3 else max(a, b) for j, (a, b) in enumerate(zip(front, back))]


def check_collision(data, *, stock=False, floor=False, flight=False):
    """Audit outer BSP, each independent inner tree, actual faces and content union."""
    c = _Cursor(data)
    magic, _, _, sx, sy, sz, _, *header = c.read("4sII3fB6fI4B")
    bounds, mask = tuple(header[:6]), header[6]
    _require(magic == b"BCM8" and _valid_bounds(bounds) and (sx, sy, sz) == (1., 1., 1.), "Invalid BCM8 header")
    valid_mask = (mask == 0x4000) if flight else (mask == 1) if floor else ((mask & 1) == 1 and (mask & ~0x19) == 0)
    _require(not mask & 0x9400 and (stock or valid_mask), "Invalid BCM8 contents")
    if not stock:
        _require(data[24] == int(flight) and not any(header[7:]), "Unexpected BCM8 geometry profile")
    n, = c.read("I")
    tree = list(struct.iter_unpack(">ifii", c.span(n * 16)))
    _require(all(0 <= axis <= 2 and math.isfinite(distance) for axis, distance, _, _ in tree),
             "Invalid BCM8 outer split")
    areas, = c.read("I")
    _require(areas == n + 1 and (not n or _tree([q[2:] for q in tree], 0, limit=128) == set(range(-areas, 0))),
             "Invalid BCM8 area coverage")
    total = peak = polygons = brushes = picks = 0
    boxes = []
    for i in range(areas):
        length, start, *outer = c.read("II6f")
        _require(start == 32 and _valid_bounds(outer) and length >= 112, f"Invalid BCM8 area {i}")
        body = c.span(length)
        a, b, *inner = struct.unpack_from(">II6f", body)
        _require(a == b == length and inner == outer, f"Inconsistent BCM8 area {i} headers")
        tables, counts, scratch = _tables(body, stock=stock)
        _references(*tables[:2], counts)
        union, rays = _rings(tables, counts, tuple(outer), stock=stock, floor=floor, flight=flight)
        _require(union == struct.unpack_from(">I", body, 108)[0] and not union & 0x9400,
                 f"Incorrect or forbidden BCM8 material contents in area {i}")
        boxes.append(outer)
        total |= union
        peak = max(peak, scratch)
        polygons += counts[3]
        brushes += counts[7]
        picks += rays
    _require(c.read("4s")[0] == b"BCM8" and total == mask, "Invalid BCM8 trailer or model contents union")
    c.finish()
    _require(not flight or (mask == 0x4000 and brushes == 1), "Flight clip must contain one TRIGGER brush")
    _require(not floor or mask == 1 and polygons, "Placement floor must be solid")
    _require(tuple(_outer_bounds(tree, boxes, 0 if tree else -1)) == bounds,
             "BCM8 model bounds do not match area union")
    return dict(areas=areas, polygons=polygons, brushes=brushes, contents=mask, bounds=bounds,
                peak_scratch=peak, floor_pick_rays=picks,
                clipped_bounds=min(bounds) < -32768 or max(bounds) > 32767)


def _point_area(planes, nodes, point):
    child = 1
    while child > 0:
        plane, front, back = nodes[child]
        x, y, z, d = planes[plane]
        child = front if point[0]*x + point[1]*y + point[2]*z + d >= 0 else back
    return -child


def _post_merge(planes, nodes, areas, doors, witnesses):
    """Probe PostMerge with a facing second copy, rebasing both local roots.

    One copy has a wrapper with two references to its root. For a doorway,
    rotate the mate by 180 degrees around the common center in world XY.
    """
    if not len(doors):
        # A single placement still has a KD split. Both branches land on
        # the same module root after appending the wrapper and both dummies.
        _require(len(nodes) + 2 <= 32768 and len(areas) + 1 <= 4096, "SND wrapper overflow")
        def rebase(q):
            return q + 2 if q > 0 else q - 1 if q < 0 else 0

        merged_nodes = [(0, 0, 0), (0, 3, 3), (0, 0, 0)]
        merged_nodes.extend((p, rebase(f), rebase(b)) for p, f, b in nodes[1:])
        for point in witnesses:
            local = _point_area(planes, nodes, point)
            _require(_point_area(planes, merged_nodes, point) == local + 1, "Lost single placement in PostMerge")
        return 0
    _require(len(areas)*2 + 1 <= 4096 and len(nodes)*2 + 2 <= 32768,
             "A paired placement would overflow SND indices")
    for bounds in doors:
        _require(len(bounds) == 6 and _valid_bounds(bounds), "Bad acoustic doorway bounds")
        center = tuple((a+b)*.5 for a, b in zip(bounds[:3], bounds[3:]))
        axis = 0 if bounds[4]-bounds[1] >= bounds[3]-bounds[0] else 1
        _require(bounds[4-axis] > bounds[1-axis] and bounds[5] > bounds[2], "Degenerate doorway quad")
        normal = tuple(int(i == axis) for i in range(3))
        low, high = [tuple(v + sign*n for v, n in zip(center, normal)) for sign in (-.1, .1)]
        left, right = (_point_area(planes, nodes, q) for q in (low, high))
        _require(bool(left) != bool(right), f"Expected one occupied side at doorway {center}")
        merged_planes = [(*normal, -center[axis]), *planes]
        merged_nodes = [(0, 0, 0), None]
        roots = []
        merged_planes.extend((-x, -y, z, d + 2 * (x*center[0] + y*center[1]))
                             for x, y, z, d in planes)
        for i in range(2):
            nb, ab, pb = len(merged_nodes), 1 + i*len(areas), 1 + i*len(planes)
            roots.append(nb + 1)

            def child(q):
                return q + nb if q > 0 else q - ab if q < 0 else 0

            merged_nodes.append((0, 0, 0))
            merged_nodes.extend((p + pb, child(f), child(b)) for p, f, b in nodes[1:])
        merged_nodes[1] = (0, *reversed(roots)) if left else (0, *roots)
        sides = {_point_area(merged_planes, merged_nodes, q) for q in (low, high)}
        local = left or right
        _require(sides == {1+local, 1+len(areas)+local} and areas[local][0] < 128,
                 f"PostMerge cannot append acoustic face at {center}")
    return len(doors)


def _verify_face(ring, plane, center, face):
    _require(len(set(ring)) == len(ring), f"Repeated vertex in acoustic portal {face}")
    xyz = np.asarray(ring)
    normal = np.asarray(plane[:3])
    _require(np.all(np.abs(xyz @ normal + plane[3]) <= .01), f"Non-planar acoustic portal {face}")
    _require(tuple(xyz.mean(0).clip(-32768, 32767).astype(int)) == center,
             f"Bad acoustic portal center {face}")
    # Each directed edge must see every other corner on its right.
    for i, a in enumerate(xyz):
        b = xyz[(i+1) % len(ring)]
        others = np.delete(xyz, [i, (i+1) % len(ring)], axis=0)
        _require(np.all(np.cross(b - a, others - a) @ normal < -1e-6),
                 f"Nonconvex or reversed acoustic portal {face}")


def check_sound(data, *, stock=False, doors=(), witnesses=()):
    """Decode seven packed streams and validate every signed incidence and BSP side."""
    c = _Cursor(data)
    _require(c.read("4s")[0] == b"SND\x0b", "Expected SND v11")
    streams = []
    for fmt, lo, hi in (("4f", 1, 65536), ("3f", 1, 65536), ("i", 0, 65536),
                        ("HHHhh3h", 1, 32769), ("i", 0, 65536), ("4H", 2, 4096), ("Ihh", 2, 32768)):
        n, = c.read("I")
        _require(lo <= n <= hi, f"Bad acoustic stream {len(streams)} count {n}")
        record = struct.Struct(">" + fmt)
        streams.append(list(record.iter_unpack(c.span(record.size * n))))
    envs, door_count, magic = c.read("II4s")
    c.finish()
    _require(magic == b"SND\x0b" and 1 <= envs <= 65535 and door_count <= (65535 if stock else 0),
             "Bad SND trailer")
    planes, verts, indices, faces, refs, areas, nodes = streams
    _require(not any(verts[0] + faces[0] + areas[0] + nodes[0]), "Missing acoustic sentinel")
    _require(all(math.isfinite(q) for r in planes + verts for q in r)
             and all(abs(sum(q*q for q in p[:3]) - 1) <= 1e-4 for p in planes),
             "Invalid acoustic plane or coordinate")
    _require(all(p < len(planes) and min(a, b) > -len(areas) for p, a, b in nodes[1:]),
             "Invalid sound child or plane")
    leaves = _tree([row[1:] for row in nodes], 1, limit=len(nodes))
    _require(leaves - {0} == set(range(1-len(areas), 0)), "Unreachable acoustic area")
    signs = set()
    used = bytearray(len(refs))
    for area, (degree, first, kind, slot) in enumerate(areas[1:], 1):
        _require((kind == 0 and slot < envs) or (stock and (kind == 1 or kind == 2 and slot < door_count)),
                 f"Invalid environment slot in acoustic area {area}")
        _require(degree <= 128 and first+degree <= len(refs), f"Bad incidence span in area {area}")
        for index in range(first, first+degree):
            ref, = refs[index]
            _require(0 < abs(ref) < len(faces) and abs(faces[abs(ref)][3 + (ref < 0)]) == area
                     and ref not in signs and not used[index], f"Invalid signed acoustic face {ref} in area {area}")
            used[index] = 1
            signs.add(ref)
    _require(all(used) and len(signs) == 2*(len(faces)-1), "Incomplete acoustic face incidence")
    _require(all(0 < i < len(verts) for i, in indices), "Invalid acoustic vertex index")
    used = bytearray(len(indices))
    for i, (plane, count, first, front, back, x, y, z) in enumerate(faces[1:], 1):
        _require(plane < len(planes) and 3 <= count <= 32 and first+count <= len(indices)
                 and not any(used[first:first+count]), f"Bad acoustic portal {i} span")
        used[first:first+count] = bytes([1])*count
        _require(abs(front) != abs(back) and all(0 < abs(q) < len(areas)
                 and (q < 0) == bool(areas[abs(q)][2]) for q in (front, back)),
                 f"Bad acoustic portal {i} endpoints")
        ring = [verts[j] for j, in indices[first:first+count]]
        if not stock:
            _verify_face(ring, planes[plane], (x, y, z), i)
        mean = tuple(sum(axis)/count for axis in zip(*ring))
        pair = tuple(_point_area(planes, nodes, tuple(m + scale*q for m, q in zip(mean, planes[plane])))
                     for scale in (.1, -.1))
        _require(pair == (abs(front), abs(back)), f"Acoustic portal {i} sees {pair}, expected {front}/{back}")
    _require(all(used), "Unused acoustic vertex run")
    for point in witnesses:
        _require(len(point) == 3 and all(map(math.isfinite, point)) and _point_area(planes, nodes, point),
                 f"Acoustic witness {point} falls in void")
    joins = _post_merge(planes, nodes, areas, doors, witnesses)
    return dict(areas=len(areas)-1, portals=len(faces)-1, environments=envs, doors=door_count,
                nodes=len(nodes)-1, post_merge=joins, witnesses=len(witnesses))


def check_ambient(data, *, stock=False):
    """Check sample extent, finite binary16 coefficients, DAG reach and expanded cost."""
    c = _Cursor(data)
    magic, count, size = c.read("III")
    _require(magic == 0x21155702 and count and size, "Expected nonempty ambientsh")
    nodes = np.frombuffer(c.span(count*32), ">u4").reshape(-1, 8)
    samples = np.frombuffer(c.span(size*60), dtype=[("sh", ">f2", 27), ("pos", ">i2", 3)])
    c.finish()
    _require(np.isfinite(samples["sh"]).all(), "Nonfinite SH coefficient")
    unique = np.unique(samples["pos"], axis=0)
    if not stock:
        _require(len(unique) == size, "Duplicate ambient sample position")
    flag = 1 << 30
    tags = nodes >= flag
    ids = np.unique(nodes[tags] - flag)
    _require(len(ids) and ids[-1] < size and np.all(nodes[~tags] < count), "Bad ambient child")
    # Nine of the 232 stock modules have duplicate sample positions. In
    # those files only the first sample at a location can win a distance tie.
    _require(len(ids) == size or (stock and np.array_equal(np.unique(samples["pos"][ids], axis=0), unique)),
             "Unreachable ambient sample")
    # Completed subgraphs may have any number of parents. Count their work
    # at every occurrence, so even an eightfold shared chain is bounded.
    state = bytearray(count)
    heights, costs = [0]*count, [0]*count
    stack = [(0, False)]
    while stack:
        i, returning = stack.pop()
        if state[i] == 2:
            continue
        children = [q for q in nodes[i].tolist() if q < flag]
        if returning:
            state[i] = 2
            heights[i] = 1 + max((heights[q] for q in children), default=0)
            costs[i] = 1 + sum(costs[q] for q in children)
            _require(heights[i] <= 11 and costs[i]*32 <= 64*1024*1024, "Excessive ambient depth or expansion")
        else:
            _require(not state[i], f"Cycle in ambient node {i}")
            state[i] = 1
            stack.append((i, True))
            stack.extend((q, False) for q in children)
    _require(all(state), "Orphaned ambient node")
    peak = float(np.abs(samples["sh"]).max())
    _require(peak or stock, "All authored ambient coefficients are black")
    return dict(nodes=count, samples=size, depth=heights[0], expanded=costs[0], peak=peak)
