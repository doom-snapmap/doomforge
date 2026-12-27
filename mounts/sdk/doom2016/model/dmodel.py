"""DOOM 2016 discreteAnimation model (``.dmodel``, breakable / gib model) codec.

Build 13954591 cooks a breakable's model (``breakable`` decl ``model``) as a
``generated/discreteanimation/<model path without extension>.dmodel``.  The
layout below was read from the executable (shared Ghidra service, Vulkan
13954591; evidence ``.local/shared-ghidra/ty13-*``) and proven by re-encoding
every installed ``.dmodel`` byte for byte (``tests/test_doomforge_dmodel_codec``).

File (multibyte scalars big-endian unless noted; reader VK 0x1419aac20)::

    u32  magic 0x02024d44
    u32  stamp                (cook timestamp, unix seconds)
    f32  radius               max over pieces of the bounds radius of the
                              piece's com-relative collision hull
    f32  bounds[6]            model bounds (min xyz, max xyz)
    u32  numPieces;  numPieces x 0x600 collision hull (idTraceModel, below)
    u32  numPieces;  numPieces x idStr hull material (LE u32 length + bytes)
    u32  numPieces;  numPieces x 0x30 transform (3x4 row-major; rotation is
                              identity, column 3 = the piece's centre of mass)
    u32  numSurfaces; per surface:
             idStr material; u32 firstPiece; u32 numPieces;
             u32 numVerts; u32 numIndices;
             numVerts x 0x30 idDrawVert; numIndices x u16
    u32  numRemaps;  per remap (one per piece; VK 0x1417bc9a0):
             idStr material; u32 hash; u32 surface; u32 firstVert; u32 lastVert
    u8   hasBaseCollision; [idStr baseCollision]

A vertex is the 2016 idDrawVert: pos f32x3 (piece-local, relative to the
piece's centre of mass), uv f32x2, normal u8x4, tangent u8x4 (bit 7 of the
fourth byte = bitangent sign), colour u8x4 = the piece index four times
(the piece is the vertex's joint), two zero u32 (virtual-texture fields), and
four u16 blend weights (0xffff, 0, 0, 0).

The 0x600 hull is the engine's idTraceModel (byte-swapped by VK
0x1402d3550, built by ``TrmFromSubModel`` VK 0x1415830f0)::

    0x000 f32 vx[32]   0x080 f32 vy[32]   0x100 f32 vz[32]      vertices
    0x180 f32 ex[32]   0x200 f32 ey[32]   0x280 f32 ez[32]      edge normals
    0x300 f32 nx[16]   0x340 f32 ny[16]   0x380 f32 nz[16]      polygon planes
    0x3c0 f32 d[16]                                             (n.x + d = 0)
    0x400 u8  polyEdges[16][16]   edge index | 0x80 when reversed; each row
                                  repeats its edges cyclically to 16 bytes
    0x500 u32 polyNumEdges[16]
    0x540 u16 edgeVerts[32][2]
    0x5c0 u32 type (10 = custom convex polytope)
    0x5c4 u32 numVerts   0x5c8 u32 numEdges   0x5cc u32 numPolys
    0x5d0 u32 maxPolyEdges
    0x5d4 f32 offset[3]  (bounds centre before the centre-of-mass shift)
    0x5e0 f32 bounds[6]
    0x5f8 f32 minAbsBound (smallest |bounds component| before the shift)
    0x5fc u8  isConvex; u8 pad[3]

Engine limits (``idDiscreteAnimationModelDataGenerator``, VK 0x141ace2d0):
at most 32 vertices, 32 edges, 16 polygons and 16 edges per polygon, at least
4 vertices, closed and convex.  Unused slots are zero.
"""

from __future__ import annotations

import dataclasses
import math
import struct
import zlib

import numpy as np

MAGIC = 0x02024D44
HULL_SIZE = 0x600
MAX_VERTS = 32
MAX_EDGES = 32
MAX_POLYS = 16
MAX_POLY_EDGES = 16
MIN_VERTS = 4
TRM_CUSTOM = 10
VERTEX_SIZE = 0x30
VERTEX_TAIL_WEIGHTS = (0xFFFF, 0, 0, 0)
F32 = np.float32


class DModelError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


# ------------------------------------------------------------------ the hull
@dataclasses.dataclass
class TraceModel:
    type: int
    verts: list            # [(x, y, z)] python floats holding exact f32 values
    edge_normals: list     # [(x, y, z)], one per edge
    edges: list            # [(v0, v1)]
    planes: list           # [(nx, ny, nz, d)]
    polys: list            # [[edge byte, ...]] (index | 0x80 reversed)
    max_poly_edges: int
    offset: tuple
    bounds: tuple          # (minx, miny, minz, maxx, maxy, maxz)
    min_abs_bound: float
    is_convex: int
    pad: bytes = b"\0\0\0"

    def to_bytes(self) -> bytes:
        nv, ne, nf = len(self.verts), len(self.edges), len(self.planes)
        if not (nv <= MAX_VERTS and ne <= MAX_EDGES and nf <= MAX_POLYS and len(self.polys) == nf):
            raise DModelError("dmodel_hull_counts", f"{nv} verts, {ne} edges, {nf} polys")
        b = bytearray(HULL_SIZE)
        for i, v in enumerate(self.verts):
            for k in range(3):
                struct.pack_into(">f", b, 0x80 * k + 4 * i, v[k])
        for i, e in enumerate(self.edge_normals):
            for k in range(3):
                struct.pack_into(">f", b, 0x180 + 0x80 * k + 4 * i, e[k])
        for i, p in enumerate(self.planes):
            for k in range(4):
                struct.pack_into(">f", b, 0x300 + 0x40 * k + 4 * i, p[k])
        for i, row in enumerate(self.polys):
            if not 0 < len(row) <= MAX_POLY_EDGES:
                raise DModelError("dmodel_hull_poly", f"polygon {i} has {len(row)} edges")
            for j in range(16):
                b[0x400 + 16 * i + j] = row[j % len(row)]
            struct.pack_into(">I", b, 0x500 + 4 * i, len(row))
        for i, (a, c) in enumerate(self.edges):
            struct.pack_into(">HH", b, 0x540 + 4 * i, a, c)
        struct.pack_into(">5I", b, 0x5C0, self.type, nv, ne, nf, self.max_poly_edges)
        struct.pack_into(">3f", b, 0x5D4, *self.offset)
        struct.pack_into(">6f", b, 0x5E0, *self.bounds)
        struct.pack_into(">f", b, 0x5F8, self.min_abs_bound)
        b[0x5FC] = self.is_convex
        b[0x5FD:0x600] = self.pad
        return bytes(b)

    @classmethod
    def from_bytes(cls, b: bytes) -> "TraceModel":
        if len(b) != HULL_SIZE:
            raise DModelError("dmodel_hull_size", f"{len(b)} bytes")
        typ, nv, ne, nf, mpe = struct.unpack_from(">5I", b, 0x5C0)
        if nv > MAX_VERTS or ne > MAX_EDGES or nf > MAX_POLYS:
            raise DModelError("dmodel_hull_counts", f"{nv}/{ne}/{nf}")
        f = lambda o: struct.unpack_from(">f", b, o)[0]
        verts = [tuple(f(0x80 * k + 4 * i) for k in range(3)) for i in range(nv)]
        ens = [tuple(f(0x180 + 0x80 * k + 4 * i) for k in range(3)) for i in range(ne)]
        planes = [tuple(f(0x300 + 0x40 * k + 4 * i) for k in range(4)) for i in range(nf)]
        counts = [struct.unpack_from(">I", b, 0x500 + 4 * i)[0] for i in range(nf)]
        polys = [list(b[0x400 + 16 * i:0x400 + 16 * i + c]) for i, c in enumerate(counts)]
        edges = [struct.unpack_from(">HH", b, 0x540 + 4 * i) for i in range(ne)]
        tm = cls(typ, verts, ens, edges, planes, polys, mpe, struct.unpack_from(">3f", b, 0x5D4),
                 struct.unpack_from(">6f", b, 0x5E0), f(0x5F8), b[0x5FC], bytes(b[0x5FD:0x600]))
        if tm.to_bytes() != bytes(b):   # unused slots zero, rows cyclic: nothing left undecoded
            raise DModelError("dmodel_hull_residue", "the hull holds bytes outside the decoded fields")
        return tm


# ------------------------------------------------------------------ vertices
@dataclasses.dataclass
class Vertex:
    pos: tuple
    uv: tuple
    normal: bytes      # 4 bytes
    tangent: bytes     # 4 bytes
    color: bytes       # 4 bytes (piece index x4)
    vt: tuple = (0, 0)
    weights: tuple = VERTEX_TAIL_WEIGHTS

    def to_bytes(self) -> bytes:
        return (struct.pack(">3f2f", *self.pos, *self.uv) + self.normal + self.tangent + self.color
                + struct.pack(">2I4H", *self.vt, *self.weights))

    @classmethod
    def from_bytes(cls, b: bytes, o: int = 0) -> "Vertex":
        v = struct.unpack_from(">5f", b, o)
        return cls(v[:3], v[3:], bytes(b[o + 20:o + 24]), bytes(b[o + 24:o + 28]), bytes(b[o + 28:o + 32]),
                   struct.unpack_from(">2I", b, o + 32), struct.unpack_from(">4H", b, o + 40))


@dataclasses.dataclass
class Surface:
    material: str
    first_piece: int
    num_pieces: int
    verts: list
    indices: list


@dataclasses.dataclass
class Remap:
    material: str
    hash: int
    surface: int
    first_vert: int
    last_vert: int


@dataclasses.dataclass
class DModel:
    stamp: int
    radius: float
    bounds: tuple
    hulls: list
    hull_materials: list
    transforms: list    # 12-tuples
    surfaces: list
    remaps: list
    base_collision: str | None = None


def _idstr(b: bytes, o: int) -> tuple[str, int]:
    if o + 4 > len(b):
        raise DModelError("dmodel_truncated", f"string length at {o}")
    (n,) = struct.unpack_from("<I", b, o)
    if o + 4 + n > len(b):
        raise DModelError("dmodel_truncated", f"string at {o}")
    return b[o + 4:o + 4 + n].decode("latin-1"), o + 4 + n


def _wstr(s: str) -> bytes:
    raw = s.encode("latin-1")
    return struct.pack("<I", len(raw)) + raw


def parse(data: bytes) -> DModel:
    if len(data) < 40 or struct.unpack_from(">I", data, 0)[0] != MAGIC:
        raise DModelError("dmodel_magic", "not a discreteAnimation model")
    stamp = struct.unpack_from(">I", data, 4)[0]
    radius = struct.unpack_from(">f", data, 8)[0]
    bounds = struct.unpack_from(">6f", data, 12)
    o = 36

    def count(limit_each: int) -> int:
        nonlocal o
        (n,) = struct.unpack_from(">I", data, o)
        o += 4
        if n * limit_each > len(data) - o:
            raise DModelError("dmodel_count", f"count {n} at {o - 4}")
        return n

    nh = count(HULL_SIZE)
    hulls = [TraceModel.from_bytes(data[o + i * HULL_SIZE:o + (i + 1) * HULL_SIZE]) for i in range(nh)]
    o += nh * HULL_SIZE
    mats = []
    for _ in range(count(4)):
        m, o = _idstr(data, o)
        mats.append(m)
    xf = []
    for _ in range(count(0x30)):
        xf.append(struct.unpack_from(">12f", data, o))
        o += 0x30
    surfs = []
    for _ in range(count(20)):
        name, o = _idstr(data, o)
        fp, npc, nv, ni = struct.unpack_from(">4I", data, o)
        o += 16
        if nv * VERTEX_SIZE + ni * 2 > len(data) - o:
            raise DModelError("dmodel_truncated", "surface geometry")
        verts = [Vertex.from_bytes(data, o + i * VERTEX_SIZE) for i in range(nv)]
        o += nv * VERTEX_SIZE
        idx = list(struct.unpack_from(">%dH" % ni, data, o))
        o += ni * 2
        surfs.append(Surface(name, fp, npc, verts, idx))
    remaps = []
    for _ in range(count(20)):
        name, o = _idstr(data, o)
        remaps.append(Remap(name, *struct.unpack_from(">4I", data, o)))
        o += 16
    if o >= len(data):
        raise DModelError("dmodel_truncated", "base collision flag")
    flag = data[o]
    o += 1
    base = None
    if flag:
        base, o = _idstr(data, o)
    if o != len(data):
        raise DModelError("dmodel_trailing", f"{len(data) - o} bytes after the model")
    return DModel(stamp, radius, bounds, hulls, mats, xf, surfs, remaps, base)


def emit(m: DModel) -> bytes:
    n = len(m.hulls)
    if not (len(m.hull_materials) == len(m.transforms) == n):
        raise DModelError("dmodel_piece_tables", "hulls, hull materials and transforms differ in count")
    out = bytearray(struct.pack(">IIf6f", MAGIC, m.stamp, m.radius, *m.bounds))
    out += struct.pack(">I", n) + b"".join(h.to_bytes() for h in m.hulls)
    out += struct.pack(">I", n) + b"".join(_wstr(s) for s in m.hull_materials)
    out += struct.pack(">I", n) + b"".join(struct.pack(">12f", *x) for x in m.transforms)
    out += struct.pack(">I", len(m.surfaces))
    for s in m.surfaces:
        if s.indices and max(s.indices) >= len(s.verts):
            raise DModelError("dmodel_index", f"surface {s.material} index out of range")
        out += _wstr(s.material) + struct.pack(">4I", s.first_piece, s.num_pieces, len(s.verts), len(s.indices))
        out += b"".join(v.to_bytes() for v in s.verts)
        out += struct.pack(">%dH" % len(s.indices), *s.indices)
    out += struct.pack(">I", len(m.remaps))
    for r in m.remaps:
        out += _wstr(r.material) + struct.pack(">4I", r.hash, r.surface, r.first_vert, r.last_vert)
    if m.base_collision is None:
        out += b"\0"
    else:
        out += b"\1" + _wstr(m.base_collision)
    return bytes(out)


# ------------------------------------------------------------------ derived fields (the engine's arithmetic)
def _f(x) -> F32:
    return F32(x)


def engine_edge_normals(tm: TraceModel) -> list:
    """FUN_1402cd380 (type != 8): per polygon in order, the first polygon on an
    edge sets its normal; the second blends: (n + e) / (n.e + 1) when n.e >=
    -0.7 (float32, the engine's operand order).  The sharp branch (n.e < -0.7)
    uses a hardware reciprocal square root; it is reproduced to within one
    float32 step, not bit for bit."""

    with np.errstate(all="ignore"):
        en = [[F32(0), F32(0), F32(0)] for _ in tm.edges]
        for fi, row in enumerate(tm.polys):
            nx, ny, nz = (F32(tm.planes[fi][k]) for k in range(3))
            for byte in row:
                e = byte & 0x7F
                cx, cy, cz = en[e]
                if cx == 0 and cy == 0 and cz == 0:
                    en[e] = [nx, ny, nz]
                    continue
                dot = F32(F32(ny * cy) + F32(nx * cx)) + F32(nz * cz)
                if dot >= F32(-0.7):
                    s = F32(F32(1.0) / F32(dot + F32(1.0)))
                    en[e] = [F32(F32(nx + cx) * s), F32(F32(ny + cy) * s), F32(F32(nz + cz) * s)]
                else:
                    a = tm.edges[e][byte >> 7]
                    b = tm.edges[e][1 - (byte >> 7)]
                    va, vb = tm.verts[a], tm.verts[b]
                    dx, dy, dz = (F32(F32(vb[k]) - F32(va[k])) for k in range(3))
                    rx = F32(F32(dz * cy) - F32(dy * cz)) + F32(F32(-dz * ny) - F32(-dy * nz))
                    ry = F32(F32(dx * cz) - F32(dz * cx)) + F32(F32(-dx * nz) - F32(-dz * nx))
                    rz = F32(F32(dy * cx) - F32(dx * cy)) + F32(F32(-dy * nx) - F32(-dx * ny))
                    l2 = F32(F32(ry * ry) + F32(rx * rx)) + F32(rz * rz)
                    s = F32(F32(3.3333333) / F32(l2 / F32(math.sqrt(float(l2)))))
                    en[e] = [F32(rx * s), F32(ry * s), F32(rz * s)]
    return [tuple(float(c) for c in e) for e in en]


def engine_convex(tm: TraceModel) -> int:
    """FUN_1402d3b40: convex unless a vertex lies more than 0.01 in front of a plane."""
    for (nx, ny, nz, d) in tm.planes:
        for (x, y, z) in tm.verts:
            v = F32(F32(F32(F32(y) * F32(ny)) + F32(F32(x) * F32(nx))) + F32(F32(z) * F32(nz))) + F32(d)
            if v > F32(0.01):
                return 0
    return 1


def bounds_radius(b) -> float:
    """FUN_140287410: length of the farthest bounds corner from the origin."""
    return math.sqrt(sum(max(abs(b[k]), abs(b[k + 3])) ** 2 for k in range(3)))


def remap_hash(material: str) -> int:
    """The remap's first word (material->+0x44 at cook time; the loader does not
    read it: VK 0x1417bc9a0 stores it, VK 0x1417bdc20 never consults it).  New
    models write a CRC-32 of the name, as the static-model codec does."""
    return zlib.crc32(material.encode("latin-1")) & 0xFFFFFFFF


# ------------------------------------------------------------------ hull construction
def _cross3(a, b):
    """Two known float64 triples in the inner loop of the hull fit."""
    return np.array((a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]))


def _hull_faces(points: np.ndarray, eps: float):
    """Exact convex hull (incremental, float64): list of (normal, d, vertex ids)
    with coplanar triangles merged into polygons."""
    pts = np.asarray(points, dtype=np.float64)
    n = len(pts)
    if n < 4:
        raise DModelError("dmodel_hull_degenerate", "fewer than 4 points")
    # initial tetrahedron
    i0 = int(np.argmin(pts[:, 0]))
    i1 = int(np.argmax(np.linalg.norm(pts - pts[i0], axis=1)))
    d01 = pts[i1] - pts[i0]
    c = np.linalg.norm(np.cross(pts - pts[i0], d01), axis=1)
    i2 = int(np.argmax(c))
    nrm = np.cross(d01, pts[i2] - pts[i0])
    vol = (pts - pts[i0]) @ nrm
    i3 = int(np.argmax(np.abs(vol)))
    if abs(vol[i3]) < eps * max(1.0, np.linalg.norm(nrm)):
        raise DModelError("dmodel_hull_degenerate", "points are coplanar")
    faces = []
    tet = [i0, i1, i2, i3]
    centroid = pts[tet].mean(axis=0)

    def mk(a, b, c_):
        nn = _cross3(pts[b] - pts[a], pts[c_] - pts[a])
        if np.dot(nn, pts[a] - centroid) < 0:
            b, c_ = c_, b
            nn = -nn
        L = np.linalg.norm(nn)
        return (a, b, c_, nn / L, float(np.dot(nn / L, pts[a])))

    for tri in ((i0, i1, i2), (i0, i1, i3), (i0, i2, i3), (i1, i2, i3)):
        faces.append(mk(*tri))
    for p in range(n):
        if p in tet:
            continue
        vis = [f for f in faces if np.dot(f[3], pts[p]) - f[4] > eps]
        if not vis:
            continue
        horizon = {}
        for f in vis:
            for e in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
                if (e[1], e[0]) in horizon:
                    del horizon[(e[1], e[0])]
                else:
                    horizon[e] = True
        faces = [f for f in faces if f not in vis]
        for (a, b) in horizon:
            faces.append(mk(a, b, p))
    return pts, faces


def _merge_polys(pts, faces, ang_eps=1e-5, d_eps=1e-3):
    """Merge edge-adjacent hull triangles lying in one plane into polygons
    (ordered loops, counter-clockwise from outside).  A group whose boundary
    is not one simple loop stays as triangles."""
    n = len(faces)
    parent = list(range(n))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    owner = {}
    for i, f in enumerate(faces):
        for e in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            owner[e] = i
    for i, f in enumerate(faces):
        for e in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            j = owner.get((e[1], e[0]))
            if j is None:
                continue
            a, b = root(i), root(j)
            if a != b and np.dot(faces[i][3], faces[j][3]) > 1 - ang_eps and abs(faces[i][4] - faces[j][4]) < d_eps:
                parent[a] = b
    groups = {}
    for i in range(n):
        groups.setdefault(root(i), []).append(faces[i])
    polys = []
    for tris in groups.values():
        edges = {}
        for f in tris:
            for e in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
                if (e[1], e[0]) in edges:
                    del edges[(e[1], e[0])]
                else:
                    edges[e] = True
        nxt = {}
        simple = True
        for a, b in edges:
            if a in nxt:
                simple = False
            nxt[a] = b
        loop = []
        if simple and nxt:
            start = next(iter(nxt))
            loop = [start]
            while nxt.get(loop[-1]) != start:
                if loop[-1] not in nxt or len(loop) > len(nxt):
                    simple = False
                    break
                loop.append(nxt[loop[-1]])
            simple = simple and len(loop) == len(nxt)
        if not simple:
            for f in tris:
                polys.append((f[3], f[4], [f[0], f[1], f[2]]))
            continue
        clean = loop
        nn = np.sum([f[3] * np.linalg.norm(_cross3(pts[f[1]] - pts[f[0]], pts[f[2]] - pts[f[0]])) for f in tris], axis=0)
        nn /= np.linalg.norm(nn)
        polys.append((nn, float(np.max(pts[clean] @ nn)), clean))
    # drop a vertex only where every polygon through it runs straight through it
    def straight(loop, i):
        a, v, b = pts[loop[i - 1]], pts[loop[i]], pts[loop[(i + 1) % len(loop)]]
        return np.linalg.norm(_cross3(v - a, b - v)) <= 1e-7 * max(1.0, np.linalg.norm(b - a)) ** 2
    seen, keep = {}, set()
    for _n, _d, loop in polys:
        for i, v in enumerate(loop):
            seen[v] = True
            if not straight(loop, i):
                keep.add(v)
    # Intersecting near-coincident support planes can leave a tiny face
    # whose corners pass the straight-edge tolerance on every neighbour.
    # Keep that face intact, including the same indices on adjacent faces.
    for _n, _d, loop in polys:
        if sum(v in keep for v in loop) < 3:
            keep.update(loop)
    return [(n_, d_, [v for v in loop if v in keep]) for n_, d_, loop in polys]


def _halfspace_polytope(normals, ds, eps=1e-6):
    """Vertices and polygons of the intersection of n.x <= d (bounded)."""
    from itertools import combinations

    # Each candidate adds one plane. Solve its triples together, retaining the
    # old enumeration and merge order (the hull uses the first matching vertex).
    triples = np.array(list(combinations(range(len(normals)), 3)), dtype=np.intp)
    if not len(triples):
        return np.array([])
    planes, offsets = np.asarray(normals), np.asarray(ds)
    matrices = planes[triples]
    valid = np.abs(np.linalg.det(matrices)) >= 1e-9
    solutions = np.linalg.solve(matrices[valid], offsets[triples[valid], None])[..., 0]
    verts = []
    for x in solutions[np.all(solutions @ planes.T <= offsets + eps, axis=1)]:
        if not any(np.linalg.norm(x - v) < 1e-5 for v in verts):
            verts.append(x)
    return np.array(verts)


def _polytope_volume(pts, polys):
    c = pts.mean(axis=0)
    vol = 0.0
    for n, d, loop in polys:
        for i in range(1, len(loop) - 1):
            a, b, cc = pts[loop[0]] - c, pts[loop[i]] - c, pts[loop[i + 1]] - c
            vol += abs(np.dot(a, _cross3(b, cc))) / 6.0
    return vol


def _counts(polys):
    ne = sum(len(p[2]) for p in polys) // 2
    nv = len({v for p in polys for v in p[2]})
    return nv, ne, len(polys), max(len(p[2]) for p in polys)


def convex_polytope(points, *, scale: float = 1.0):
    """A closed convex polytope containing ``points`` within the engine limits.

    The exact hull when it fits (32 vertices, 32 edges, 16 polygons, 16 edges
    a polygon); otherwise the tightest intersection of supporting planes
    picked greedily from the hull's own face planes (largest removed volume
    first), starting from the six axis planes.  Every input point stays
    inside.  Returns (vertices float64 Nx3, polygons [(normal, d, loop)])."""

    eps = 1e-7 * scale
    pts, faces = _hull_faces(points, eps)
    polys = _merge_polys(pts, faces, d_eps=1e-4 * scale)
    used = sorted({v for p in polys for v in p[2]})
    nv, ne, nf, mpe = _counts(polys)
    if nv <= MAX_VERTS and ne <= MAX_EDGES and nf <= MAX_POLYS and mpe <= MAX_POLY_EDGES:
        remap = {v: i for i, v in enumerate(used)}
        return pts[used], [(n, d, [remap[v] for v in loop]) for n, d, loop in polys]
    hp = pts[used]
    cands = [(n, d) for n, d, _ in polys]
    axes = [np.array(a, dtype=np.float64) for a in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))]
    chosen = [(a, float(np.max(hp @ a))) for a in axes]

    def build(planes):
        V = _halfspace_polytope([p[0] for p in planes], [p[1] for p in planes])
        _p, fs = _hull_faces(V, eps)
        return V, _merge_polys(V, fs, d_eps=1e-4 * scale)

    V, P = build(chosen)
    vol = _polytope_volume(V, P)
    while True:
        best = None
        for c in cands:
            if any(np.dot(c[0], q[0]) > 1 - 1e-6 for q in chosen):
                continue
            try:
                V2, P2 = build(chosen + [c])
            except DModelError:
                continue
            nv2, ne2, nf2, mpe2 = _counts(P2)
            if nv2 > MAX_VERTS or ne2 > MAX_EDGES or nf2 > MAX_POLYS or mpe2 > MAX_POLY_EDGES:
                continue
            v2 = _polytope_volume(V2, P2)
            if best is None or v2 < best[0]:
                best = (v2, c, V2, P2)
        if best is None or best[0] >= vol - 1e-9 * max(vol, 1.0):
            break
        vol, c, V, P = best
        chosen.append(c)
    # drop planes that carry no polygon (redundant) by rebuilding from the polytope itself
    return V, P


def trace_model_from_polytope(V, P) -> TraceModel:
    """The engine's TrmFromSubModel + its derived fields, from a convex polytope
    (vertex array, polygons with outward normals and counter-clockwise loops
    seen from outside)."""
    verts = [tuple(float(F32(c)) for c in v) for v in V]
    edges, emap, polys, planes = [], {}, [], []
    for n, d, loop in P:
        row = []
        for i in range(len(loop)):
            a, b = loop[i], loop[(i + 1) % len(loop)]
            if (b, a) in emap:
                row.append(emap[(b, a)] | 0x80)
            else:
                emap[(a, b)] = len(edges)
                row.append(len(edges))
                edges.append((a, b))
        polys.append(row)
        nf = [float(F32(c)) for c in n]
        planes.append((nf[0], nf[1], nf[2], float(F32(-d))))
    mn = tuple(min(v[k] for v in verts) for k in range(3))
    mx = tuple(max(v[k] for v in verts) for k in range(3))
    b = mn + mx
    tm = TraceModel(TRM_CUSTOM, verts, [], edges, planes, polys, max(len(r) for r in polys),
                    tuple(float(F32(F32(F32(mx[k]) + F32(mn[k])) * F32(0.5))) for k in range(3)), b,
                    float(min(abs(c) for c in b)), 1)
    uses = {}
    for row in polys:
        for b_ in row:
            uses[b_ & 0x7F] = uses.get(b_ & 0x7F, 0) + 1
    if any(uses.get(i, 0) != 2 for i in range(len(edges))) or any(len(r) < 3 for r in polys):
        raise DModelError("dmodel_hull_open", "the polytope is not a closed hull")
    tm.edge_normals = engine_edge_normals(tm)
    tm.is_convex = engine_convex(tm)
    if len(verts) < MIN_VERTS or len(edges) > MAX_EDGES or len(verts) > MAX_VERTS or len(planes) > MAX_POLYS:
        raise DModelError("dmodel_hull_limits", f"{len(verts)} verts {len(edges)} edges {len(planes)} polys")
    return tm


def mass_properties(V, P) -> tuple[float, np.ndarray]:
    """Volume and centre of mass of a uniform convex polytope (float64)."""
    c0 = V.mean(axis=0)
    vol, acc = 0.0, np.zeros(3)
    for n, d, loop in P:
        for i in range(1, len(loop) - 1):
            a, b, c = V[loop[0]], V[loop[i]], V[loop[i + 1]]
            v6 = abs(np.dot(a - c0, np.cross(b - c0, c - c0)))
            vol += v6 / 6.0
            acc += v6 / 6.0 * (a + b + c + c0) / 4.0
    return vol, acc / vol


def translate(tm: TraceModel, t) -> None:
    """FUN_1402d3c20 (float32): move the hull by t (vertices, plane distances,
    offset and bounds; the edge normals and minAbsBound are unchanged)."""
    tx, ty, tz = (F32(c) for c in t)
    tm.verts = [(float(F32(v[0]) + tx), float(F32(v[1]) + ty), float(F32(v[2]) + tz)) for v in tm.verts]
    tm.planes = [(p[0], p[1], p[2], float(F32(p[3]) - F32(F32(F32(F32(p[0]) * tx) + F32(F32(p[1]) * ty))
                                                         + F32(F32(p[2]) * tz)))) for p in tm.planes]
    tm.offset = tuple(float(F32(tm.offset[k]) + (tx, ty, tz)[k]) for k in range(3))
    tm.bounds = tuple(float(F32(tm.bounds[k]) + (tx, ty, tz)[k % 3]) for k in range(6))


def piece_hull(points, *, scale: float = 1.0) -> tuple[TraceModel, tuple, dict]:
    """Collision hull of one piece from its mesh points (model space, units):
    (com-relative TraceModel, centre of mass, report)."""
    V, P = convex_polytope(points, scale=scale)
    tm = trace_model_from_polytope(V, P)
    vol, com = mass_properties(V, P)
    com32 = tuple(float(F32(c)) for c in com)
    translate(tm, tuple(-c for c in com32))
    inside = max(float(np.max(np.asarray(points) @ np.array(n) - d)) for n, d, _ in P)
    return tm, com32, {"verts": len(tm.verts), "edges": len(tm.edges), "polys": len(tm.planes),
                       "volume": vol, "max_outside": inside}


__all__ = ["DModel", "TraceModel", "Vertex", "Surface", "Remap", "DModelError", "parse", "emit",
           "engine_edge_normals", "engine_convex", "bounds_radius", "remap_hash", "convex_polytope",
           "trace_model_from_polytope", "mass_properties", "translate", "piece_hull",
           "MAX_VERTS", "MAX_EDGES", "MAX_POLYS", "MAX_POLY_EDGES", "MIN_VERTS", "TRM_CUSTOM"]
