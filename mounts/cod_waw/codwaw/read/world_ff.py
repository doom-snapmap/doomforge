"""Retail PC T4 map streams (IWffu100 v387).

Layouts from OpenAssetTools T4_Assets.h, checked against SP and MP zones
and Unlinker 0.34.1's dependency-ordered asset census. The 32-bit stream
has no file padding. References are *one based* in an aligned arena,
not file positions. Block 4 (virtual) starts at 0x80000001. An asset
alias addresses a pointer slot, not the start of its target structure.

Use the shared ComWorld name to bracket the three typed streams. This
avoids interpreting unrelated weapons, animation and DSP payloads.
"""
from dataclasses import dataclass
from pathlib import Path
import re
import struct

import numpy as np

from . import fastfile

_INLINE = 0xffffffff
_INSERT = 0xfffffffe
_VIRTUAL = 0x80000001

_VERTEX = np.dtype([("xyz", "<3f"), ("sign", "<f"), ("bgra", "4u1"),
                    ("uv", "<2f"), ("light_uv", "<2f"), ("normal", "4u1"), ("tangent", "4u1")])
_SURFACE = np.dtype([("layer", "<i"), ("first", "<I"), ("count", "<H"), ("tris", "<H"),
                     ("start", "<I"), ("stream2", "<i"), ("material", "<I"),
                     ("lighting", "4u1"), ("bounds", "<6f")])
_DRAW = np.dtype([("cull", "<f"), ("origin", "<3f"), ("axis", "<f", (3, 3)),
                  ("scale", "<f"), ("model", "<I"), ("settings", "<8I")])
_LIGHT = np.dtype([("type", "B"), ("shadow", "B"), ("exponent", "B"), ("priority", "b"),
                   ("cull", "<h"), ("pad", "<h"), ("color", "<3f"), ("direction", "<3f"),
                   ("origin", "<3f"), ("radius", "<f"), ("outer", "<f"), ("inner", "<f"),
                   ("expanded", "<f"), ("rotation", "<f"), ("translation", "<f"), ("def", "<I")])
_BRUSH = np.dtype([("lo", "<3f"), ("contents", "<I"), ("hi", "<3f"), ("sides", "<I"),
                   ("planes", "<I"), ("axial", "<6h"), ("edges", "24u1"),
                   ("count", "<I"), ("points", "<I")])
_AABB = np.dtype([("center", "<3f"), ("material", "<H"), ("children", "<H"),
                  ("extent", "<3f"), ("index", "<I")])
_PART = np.dtype([("count", "B"), ("borders", "B"), ("pad", "<H"), ("start", "<I"),
                  ("nuinds", "<I"), ("fuind", "<I"), ("border", "<I")])
# GfxWorldVertex stream signature. Validate *every* vertex and the indexed
# bounding boxes afterwards. Texture bytes alone are never a valid match.
_VERTEX_RUN = re.compile(rb"(?:.{12}\0\0\x80[\x3f\xbf].{23}\x3f.{3}\x3f){16}", re.S)


def _check(ok, why):
    if not ok:
        raise ValueError(f"Invalid T4 world {why}")


def _slots(values, count, stride, label, base=None):
    refs = np.asarray(values, dtype=np.int64)
    base = int(refs.min()) if base is None else base
    index, rem = np.divmod(refs - base, stride)
    _check(base >= _VIRTUAL and base + count*stride <= _VIRTUAL + (1 << 29)
           and not rem.any() and (index >= 0).all() and (index < count).all(), label)
    return index


def unpack_vector(packed):
    """T4 PackedUnitVec stores three biased bytes and a shared scale."""
    data = packed.astype(np.float32)
    return (data[:, :3]-127) * ((data[:, 3:] + 192) / 32385)


@dataclass(frozen=True)
class ClipMap:
    kind: int
    planes: np.ndarray
    materials: np.ndarray
    brushes: np.ndarray
    brush_verts: np.ndarray
    side_planes: np.ndarray
    submodels: tuple
    triangles: np.ndarray
    contents: np.ndarray
    owners: np.ndarray
    props: np.ndarray


@dataclass(frozen=True)
class GfxWorld:
    vertices: np.ndarray
    indices: np.ndarray
    surfaces: np.ndarray
    models: np.ndarray
    materials: tuple[str, ...]
    draws: np.ndarray
    names: dict[int, str]
    probes: np.ndarray
    sky: str
    sky_surfaces: tuple[int, ...]
    layers: bytes
    lightmaps: tuple[tuple[np.ndarray, np.ndarray], ...] = ()


@dataclass(frozen=True)
class Map:
    name: str
    gfx: GfxWorld
    clip: ClipMap
    lights: np.ndarray
    entities: tuple[dict, ...]
    ambient_script: str


def _clip(b, start, end, kind, planes, models):
    h = struct.unpack_from("<83I", b, start)
    _check(h[2] == len(planes) and h[37] == models and h[45] == _INSERT, "clip header")
    pos = start + 332

    def take(count, dtype):
        nonlocal pos
        items = np.frombuffer(b, dtype, count, pos)
        pos += items.nbytes
        _check(pos <= end, "clip stream length")
        return items

    props = take(h[4], [("pad", "<I"), ("model", "<I"), ("origin", "<3f"),
                        ("inv_axis", "<9f"), ("bounds", "<6f")])
    mats = take(h[6], [("name", "S64"), ("flags", "<I"), ("contents", "<I")])
    sides = take(h[8], "<3I")
    side_planes = _slots(sides[:, 0], len(planes), 20, "brush plane", h[3])
    take(h[10], "u1")  # adjacent edges
    take(h[12], "<2I")  # nodes
    leaves = take(h[14], "<11I")
    take(h[18], "<H")  # shared leaf brushes precede the leaf nodes
    nodes = take(h[16], "<5I")
    inline = {}
    leaf_counts = nodes[:, 0] >> 16
    for i in np.flatnonzero((nodes[:, 2] == _INLINE) & (leaf_counts > 0) & (leaf_counts < 0x8000)):
        inline[i] = take(int(leaf_counts[i]), "<H")
    take(h[20], "<I")
    verts = take(h[22], "<3f")
    points = take(h[24], "<3f")
    take(h[26], "<H")  # partition unique indices
    indices = take(h[28], "<3H")
    _check(indices.max() < len(verts), "trace indices")
    take((3*h[28]+31)//32, "<I")
    take(h[31], "<7f")
    parts = take(h[33], _PART)
    trees = take(h[35], _AABB)
    cm = take(h[37], [("bounds", "<6f"), ("radius", "<f"), ("first", "<H"), ("count", "<H"),
                      ("contents", "<2I"), ("box", "<6f"), ("node", "<I"), ("cluster", "<I")])
    brushes = take(h[39], _BRUSH)
    if h[43]:
        take(h[41]*h[42], "u1")
    _check(pos == end and (leaves[:, 0] >> 16).sum() > 0, "clip end or leaves")
    _check(np.isfinite(points).all() and np.isfinite(verts).all(), "trace coordinates")
    for field, size, total in (("planes", "sides", len(sides)), ("points", "count", len(points))):
        counts = brushes[size].astype(np.int64)
        used = counts > 0
        offsets = _slots(brushes[field][used], total, 12, field)
        _check(counts.sum() == total and np.array_equal(offsets, (counts.cumsum()-counts)[used]),
               f"brush {field} spans")
    groups = []
    for cm_row in cm[1:]:
        node = int(cm_row["node"])
        if not node:
            groups.append(())
            continue
        # A split node can have an overlapping leaf immediately after it.
        pending, seen, ids = [node], set(), set()
        while pending:
            i = pending.pop()
            _check(0 < i < len(nodes) and i not in seen, "submodel brush tree")
            seen.add(i)
            count = int(nodes[i, 0]) >> 16
            if 0 < count < 0x8000:
                _check(i in inline, "submodel brush list")
                ids.update(map(int, inline[i]))
            else:
                if count:
                    pending.append(i+1)
                branches = int(nodes[i, 4])
                pending.extend((i+(branches & 65535), i+(branches >> 16)))
        groups.append(tuple(sorted(ids)))
    owned = {v for group in groups for v in group}
    _check(all(i < len(brushes) for i in owned), "submodel brush index")
    groups.insert(0, tuple(i for i in range(len(brushes)) if i not in owned))

    # Collision partitions are shared between BSP leaves. Material slots on
    # terminal AABBs determine contents. Unreferenced partitions are inert.
    terminal = trees["children"] == 0
    ids = trees["index"][terminal]
    material = trees["material"][terminal]
    _check(ids.max() < len(parts) and material.max() < len(mats), "collision AABB")
    flags = np.zeros(len(parts), np.uint32)
    flags[ids] = mats["contents"][material]
    _check(np.array_equal(flags[ids], mats["contents"][material]), "partition contents")
    owner = np.zeros(len(parts), np.int32)
    for i, sub in enumerate(cm[1:], 1):
        first = int(sub["first"])
        pending = list(range(first, first+int(sub["count"])))
        while pending:
            index = pending.pop()
            _check(index < len(trees), "submodel AABB index")
            node = trees[index]
            k, count = int(node["index"]), int(node["children"])
            if count:
                _check(k+count <= len(trees) and k > index, "submodel AABB children")
                pending.extend(range(k, k+count))
            else:
                owner[k] = i
    _check(np.array_equal(np.cumsum(parts["count"]), parts["start"]+parts["count"])
           and parts["count"].sum() == h[28], "partition ranges")
    return ClipMap(kind, planes, mats, brushes, points, side_planes, tuple(groups),
                   verts[indices[:, ::-1]], flags.repeat(parts["count"]), owner.repeat(parts["count"]), props)


def _model_names(ff, listing, refs):
    # The T4 directory is in the virtual block after the script string
    # vector and its bytes. The XFile and list headers live outside it.
    base = _VIRTUAL + ((ff.asset_data_offset-52+3) & ~3) - len(ff.assets)*8 + 4
    slots = _slots(refs, len(ff.assets), 8, "XModel alias", base)
    names = {}
    raw = [i for i, row in enumerate(listing) if row.startswith("rawfile, ")]
    # Unlinker includes indirect assets. Synchronize on the previous RawFile
    # boundary, since models embedded in WeaponDefs have no directory slot.
    for ref, slot in zip(refs, slots, strict=True):
        _check(ff.assets[slot][0] == 5, "XModel directory type")
        before = [i for i, (t, _) in enumerate(ff.assets[:slot]) if t == 32]
        start = before[-1]+1 if before else 0
        row = raw[len(before)-1]+1 if before else 0
        number = sum(t == 5 for t, _ in ff.assets[start:slot])
        models = [v[8:].lstrip(",") for v in listing[row:] if v.startswith("xmodel, ")]
        names[int(ref)] = models[number]
    return names


def _script(b, name):
    key = name.encode("ascii")+b"\0"
    pos = b.find(key)
    if pos < 12:
        return ""
    name_ref, size, ptr = struct.unpack_from("<III", b, pos-12)
    start = pos+len(key)
    _check(name_ref == ptr == _INLINE and b[start+size:start+size+1] == b"\0", "RawFile")
    return b[start:start+size].decode("latin-1")


def _gfx(ff, listing, g, end, name, primary_count, material_rows):
    b = ff.payload
    h = struct.unpack_from("<200I", b, g)
    _check(h[1] == h[5] == h[14] == _INLINE and h[59] == primary_count and
           h[4] % 3 == 0 and h[6] >= h[152] > 0, "GfxWorld header")
    pos = g+800+len(name)+1
    indices = np.frombuffer(b, "<H", h[4], pos)
    pos += indices.nbytes
    sky_surfaces = tuple(map(int, np.frombuffer(b, "<I", h[8], pos)))
    pos += 4*h[8]
    _check(h[10] == _INSERT and struct.unpack_from("<I", b, pos+32)[0] == _INLINE, "sky image")
    sky = b[pos+36:b.index(b"\0", pos+36)].decode("ascii")
    pos += 36+len(sky)+1+16
    if h[12] == _INLINE:
        pos = b.index(b"\0", pos)+1
    if h[54]:
        pos += 64  # GfxLight
    probes = np.frombuffer(b, [("origin", "<3f"), ("image", "<I")], h[61], pos)
    pos += probes.nbytes
    for i, probe in enumerate(probes):
        _check(probe["image"] == _INLINE and b.startswith(f"*reflection_probe{i}\0".encode(), pos+36),
               "reflection probe image")
        size, = struct.unpack_from("<I", b, pos+16)
        pos = b.index(b"\0", pos+36)+1+16+size
    pos += h[64]*32  # coronas
    planes = np.frombuffer(b, [("normal", "<3f"), ("dist", "<f"), ("flags", "<I")], h[2], pos)
    _check(np.allclose(np.linalg.norm(planes["normal"], axis=1), 1, atol=.001), "clip planes")
    pos += planes.nbytes
    outdoor_at = b.index(b"$outdoor\0", pos, end)
    lightmaps = []
    lm_idx = 0
    while True:
        p_tag = f"*lightmap{lm_idx}_primary\0".encode("ascii")
        p_at = b.find(p_tag, pos, outdoor_at)
        if p_at < 0:
            break
        p_end = p_at + len(p_tag)
        p_lvl, _, p_w, p_h, p_d, p_fmt, p_sz = struct.unpack_from("<BB3H2I", b, p_end)
        _check(p_lvl == 1 and p_d == 1 and p_fmt == 50 and p_sz == p_w * p_h, "primary lightmap")
        prim = np.frombuffer(b, "u1", p_sz, p_end + 16).reshape(p_h, p_w)
        s_tag = f"*lightmap{lm_idx}_secondary\0".encode("ascii")
        s_at = b.index(s_tag, p_end + 16 + p_sz, outdoor_at)
        s_end = s_at + len(s_tag)
        s_lvl, _, s_w, s_h, s_d, s_fmt, s_sz = struct.unpack_from("<BB3H2I", b, s_end)
        _check(s_lvl == 1 and s_d == 1 and s_fmt == 21 and s_sz == s_w * s_h * 4, "secondary lightmap")
        sec = np.frombuffer(b, "u1", s_sz, s_end + 16).reshape(s_h, s_w, 4)
        lightmaps.append((prim, sec))
        pos = s_end + 16 + s_sz
        lm_idx += 1

    # Optional inline models, LOD chains and water may follow DPVS. Locate
    # the first vertex window by the permutation directly before smodelInsts.
    prefix = 28*h[151]+2*h[152]
    suffix = 32*h[60]+h[6]*_SURFACE.itemsize+h[151]*_DRAW.itemsize
    pattern = re.compile(rb"(?=\0{4}.{4}..[^\0]\0.{4}\xff{4}...[\x80-\x9f])", re.S)
    for candidate in pattern.finditer(b, outdoor_at+prefix, end-suffix+24):
        order = np.frombuffer(b, "<H", h[152], candidate.start()-prefix)
        if np.array_equal(np.sort(order), np.arange(h[152])):
            surface_at = candidate.start()
            break
    else:
        raise ValueError("Invalid T4 world DPVS surface order")
    draw_at = surface_at+32*h[60]+h[6]*_SURFACE.itemsize
    draws = np.frombuffer(b, _DRAW, h[151], draw_at)
    _check(np.allclose(np.linalg.det(draws["axis"]), 1, atol=.002) and
           (draws["scale"] > 0).all() and np.isfinite(draws["origin"]).all(), "static placements")
    inline = np.flatnonzero(draws["model"] == _INLINE)
    refs = draws["model"]
    directory = _VIRTUAL+((ff.asset_data_offset-52+3) & ~3)
    names = _model_names(ff, listing, np.unique(refs[refs < directory]))
    if len(inline):
        # Give inline children distinct local handles outside the alias range.
        draws = draws.copy()
        children = [s[8:].lstrip(",") for s in material_rows if s.startswith("xmodel, ")]
        aliases = np.unique(refs[(refs >= directory) & (refs != _INLINE)])
        # Subsequent instances reuse the model pointer *within* the original
        # draw, hence the 92-byte stride between two inline pointer slots.
        _check(len(aliases) == len(inline) and np.array_equal(
            np.diff(aliases), np.diff(inline)*_DRAW.itemsize), "inline XModel slots")
        for i, alias, child in zip(inline, aliases, children, strict=True):
            draws["model"][i] = alias
            names[int(alias)] = child
    _check(set(draws["model"]) <= names.keys(), "unbound XModel")
    surfaces = np.frombuffer(b, _SURFACE, h[6], surface_at)

    # MaterialMemory owns an array of (Material*, bytes). Each serialized
    # inline material produces one Unlinker material, before the sun flares.
    materials = tuple(row[10:].removeprefix(",") for row in material_rows if row.startswith("material, "))[:h[99]]
    _check(len(materials) == h[99] and len(np.unique(surfaces["material"])) == h[99],
           "material memory count")
    aliases = np.unique(surfaces["material"][surfaces["material"] < directory])
    first = b.index(materials[len(aliases)].encode()+b"\0", pos, surface_at)-112
    memory = np.frombuffer(b, "<2I", h[99], first-h[99]*8)
    _check(np.array_equal(np.sort(memory[:, 0][memory[:, 0] != _INLINE]), aliases),
           "material memory aliases")
    # Explicit directory materials were loaded before the GfxWorld. The
    # remaining materials are emitted in inline slot order by the loader.
    pointers = surfaces["material"].copy()
    base = int(pointers[pointers >= directory].min())-8*int(np.argmax(memory[:, 0] == _INLINE))
    for alias in aliases:
        index = int(np.flatnonzero(memory[:, 0] == alias)[0])
        pointers[pointers == alias] = base+8*index
    slots = _slots(pointers, h[99], 8, "surface material", base)
    embedded = iter(materials[len(aliases):])
    external = dict(zip(aliases, materials[:len(aliases)], strict=True))
    materials = tuple(next(embedded) if p == _INLINE else external[p] for p in memory[:, 0])
    models = np.frombuffer(b, [("box", "<12f"), ("count", "<I"), ("first", "<I")],
                           h[90], first-h[99]*8-h[90]*56)
    _check(models[0]["count"] == h[152] and models["count"].sum() == h[6], "brush model surfaces")
    match = _VERTEX_RUN.search(b, first, surface_at)
    _check(match is not None, "vertex stream")
    vertices = np.frombuffer(b, _VERTEX, h[13], match.start())
    layer = match.start()+vertices.nbytes
    _check(layer+h[16] <= surface_at and (abs(vertices["sign"]) == 1).all() and
           np.isfinite(vertices["xyz"]).all() and np.isfinite(vertices["uv"]).all(), "GfxWorldVertex")
    sky_surfaces = tuple(int(order[i]) for i in sky_surfaces)
    ordered = surfaces[surfaces["start"].argsort()]
    _check(np.array_equal(ordered["start"]+ordered["tris"]*3, ordered["tris"].cumsum()*3)
           and surfaces["tris"].sum()*3 == h[4], "index coverage")
    for row in surfaces:
        start, first, count = map(int, (row["start"], row["first"], row["count"]))
        ix = indices[start:start+3*int(row["tris"])]
        _check(len(ix) and ix.max() < count and first+count <= len(vertices), "surface spans")
        xyz = vertices["xyz"][first:first+count][ix]
        lo, hi = row["bounds"].reshape(2, 3)
        _check((xyz.min(0) >= lo-.01).all() and (xyz.max(0) <= hi+.01).all(), "surface bounds")
    return GfxWorld(vertices, indices, surfaces, models, tuple(materials[i] for i in slots),
                    draws, names, probes["origin"], sky, sky_surfaces, b[layer:layer+h[16]],
                    tuple(lightmaps)), planes


def parse_world(ff, name, listing):
    b = ff.payload
    kinds = [kind for kind, _ in ff.assets]
    _check(kinds.count(11)+kinds.count(12) == 1 and kinds.count(17) == kinds.count(13) == 1,
           "map directory")
    kind = 11 if 11 in kinds else 12
    prefix = "mp/" if kind == 12 else ""
    path = "maps/"+prefix+name+".d3dbsp"
    label = path.encode("ascii")+b"\0"
    com = b.index(label, ff.asset_data_offset)
    ptr, used, count, light_ptr = struct.unpack_from("<4I", b, com-64)
    _check(ptr == light_ptr == _INLINE and used == 1 and count > 0, "ComWorld")
    lights = np.frombuffer(b, _LIGHT, count, com+len(label))
    g = b.index(name.encode()+b"\0", com+len(label))-800
    ref, = struct.unpack_from("<I", b, g)
    _check(_VIRTUAL <= ref < _VIRTUAL + ff.block_sizes[4], "map name reference")
    shared = struct.pack("<I", ref)
    game = b.index(shared, g+800)
    clip = b.index(shared, game+4)
    ents = b.index(shared+b"\xff"*4, clip+332)
    size, = struct.unpack_from("<I", b, ents+8)
    raw = b[ents+12:ents+12+size]
    _check(raw.startswith(b"{") and raw.endswith(b"\0"), "MapEnts")
    rows = tuple(dict(re.findall(r'"([^"]+)"\s+"([^"]*)"', body)) for body in
                 re.findall(r"\{([^{}]+)\}", raw.decode("latin-1")))
    _check(rows and rows[0].get("classname") == "worldspawn", "entity list")
    start = listing.index("comworld, "+path)
    stop = listing.index("gfxworld, "+path)
    gfx, planes = _gfx(ff, listing, g, game, name, count, listing[start:stop])
    collision = _clip(b, clip, ents, kind, planes, len(gfx.models))
    _check(set(collision.props["model"]) <= gfx.names.keys(), "collision model alias")
    return Map(name, gfx, collision, lights, rows, _script(b, f"clientscripts/{prefix}{name}_amb.csc"))


def read_world(install: Path, zone: Path):
    listing = fastfile._run(install, zone, ["--skip-obj", "--list"]).splitlines()
    return parse_world(fastfile.read_fastfile(zone), zone.stem, listing)
