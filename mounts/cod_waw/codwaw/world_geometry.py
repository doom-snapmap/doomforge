"""Translate T4 render and trace geometry in the source's Z-up frame."""
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache
import json
import re

import cv2
import numpy as np

from mounts.sdk.core.world import Surface
from mounts.sdk.core.world_geometry import box_surfaces, clip, traces
from .read.material import read_material
from .read.world_ff import unpack_vector
from .read.xmodel import read_xmodel

SOLID = 1
PLAYERCLIP = 0x10000
MONSTERCLIP = 0x20000


def _clockwise(points, faces, normals):
    a, b, c = points[faces].astype(float).transpose(1, 0, 2)
    geometric = np.cross(c-a, b-a)
    dot = (geometric*normals[faces].sum(1)).sum(1)
    result = faces.copy()
    result[dot < 0] = faces[dot < 0, ::-1]
    return result[np.any(geometric != 0, axis=1)]


def _remap_1d(img, px, py):
    out = np.empty((len(px), *img.shape[2:]), dtype=img.dtype)
    for k in range(0, len(px), 16384):
        res = cv2.remap(img, px[k:k+16384], py[k:k+16384], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        out[k:k+16384] = res[:, 0] if img.ndim == 3 else res[:, 0]
    return out


def _sample_lightmap(prim, sec, light_uv, normals, plight, lights, amb_floor, sky_diff):
    """Evaluate T4's dual-slice secondary lightmap plus primary directional sun/moon shadow."""
    uv = np.clip(np.asarray(light_uv, dtype=np.float32), 0.0, 1.0)
    sh, sw = sec.shape[:2]
    half_h = sh * 0.5
    px_x = (uv[:, 0] * sw - 0.5).astype(np.float32)[:, None]
    py_top = np.clip(uv[:, 1] * half_h - 0.5, 0.0, half_h - 1.0).astype(np.float32)[:, None]
    py_bot = np.clip(half_h + uv[:, 1] * half_h - 0.5, half_h, sh - 1.0).astype(np.float32)[:, None]
    s1 = _remap_1d(sec, px_x, py_top).astype(np.float32) / 255.0
    s0 = _remap_1d(sec, px_x, py_bot).astype(np.float32) / 255.0
    dx = s1[:, 3] * 4.08 - 2.08
    dy = s0[:, 3] * 4.064516 - 2.064516
    nz = np.clip(np.power(2.0, -(dx * dx + dy * dy)) * 0.6 + 0.4, 0.0, 1.0)[:, None]
    # T4 binds *lightmap_secondary linearly (SRGBTexture=FALSE) into the linear HDR lighting sum.
    lit = (s1[:, [2, 1, 0]] + s0[:, [2, 1, 0]] * nz) * 1.12
    if lights is not None and 0 < plight < len(lights) and int(lights[plight]["type"]) == 1:
        ph, pw = prim.shape[:2]
        p_x = (uv[:, 0] * pw - 0.5).astype(np.float32)[:, None]
        p_y = (uv[:, 1] * ph - 0.5).astype(np.float32)[:, None]
        vis = (_remap_1d(prim, p_x, p_y).astype(np.float32) / 255.0)[:, None]
        sun_dir = -lights[plight]["direction"].astype(np.float32)
        sun_dir /= max(1.e-8, float(np.linalg.norm(sun_dir)))
        ndotl = np.maximum(0.0, normals @ sun_dir)[:, None]
        lit = lit + vis * ndotl * (lights[plight]["color"].astype(np.float32) * 0.85)
        if sky_diff is not None:
            lit = lit + vis * ((0.5 + 0.5 * normals[:, 2:3]) * (sky_diff * 0.45))
    if amb_floor is not None:
        lit = np.maximum(lit, np.maximum(amb_floor * 0.65, 0.022))
    return np.clip(lit, 0.0, 4.0).astype(np.float32)


def bsp(gfx, paint=None, *, lights=None, spawn=None):
    """T4 draws share large vertex windows. Compact only the referenced corners."""
    normals = unpack_vector(gfx.vertices["normal"])
    tangents = unpack_vector(gfx.vertices["tangent"])
    amb_floor = sky_diff = None
    if spawn is not None:
        c_raw = [float(x) for x in spawn.get("_color", "0.5 0.5 0.5").split()]
        amb_floor = np.asarray(c_raw, dtype=np.float32) * float(spawn.get("ambient", 0.08))
        sd_raw = [float(x) for x in spawn.get("sundiffusecolor", "0 0 0").split()]
        sky_diff = np.asarray(sd_raw, dtype=np.float32) * float(spawn.get("diffusefraction", 0.0))
    draws = []
    for name, row in zip(gfx.materials, gfx.surfaces, strict=True):
        start = int(row["start"])
        ids, faces = np.unique(gfx.indices[start:start+int(row["tris"])*3], return_inverse=True)
        ids = ids.astype(int)+int(row["first"])
        v = gfx.vertices[ids]
        n_surf = normals[ids]
        faces = _clockwise(v["xyz"], faces.reshape(-1, 3), n_surf)
        lm_idx = int(row["lighting"][0])
        plight = int(row["lighting"][2])
        irrad = None
        if gfx.lightmaps and 0 <= lm_idx < len(gfx.lightmaps):
            prim, sec = gfx.lightmaps[lm_idx]
            irrad = _sample_lightmap(prim, sec, v["light_uv"], n_surf, plight, lights, amb_floor, sky_diff)
        elif amb_floor is not None:
            irrad = np.broadcast_to(np.maximum(amb_floor * 0.5, 0.01), (len(ids), 3)).astype(np.float32).copy()
        draws.append(Surface(name, v["xyz"], v["uv"], faces, n_surf, tangents[ids],
                             v["bgra"][:, [2, 1, 0, 3]], tangent_signs=v["sign"], irradiance=irrad))
    if paint is not None:
        paint(gfx, draws)
    return tuple(tuple(draws[int(m["first"]):int(m["first"])+int(m["count"])]) for m in gfx.models)


def rotation(angles):
    pitch, yaw, roll = np.deg2rad(angles)
    cp, cy, cr = np.cos((pitch, yaw, roll))
    sp, sy, sr = np.sin((pitch, yaw, roll))
    return np.array(((cp*cy, cp*sy, -sp), (sr*sp*cy-cr*sy, sr*sp*sy+cr*cy, sr*cp),
                     (cr*sp*cy+sr*sy, cr*sp*sy-sr*cy, cr*cp)))


def place(draws, origin, axis, scale=1.):
    for s in draws:
        yield replace(s, positions=(s.positions @ axis)*scale+origin, normals=s.normals @ axis,
                      tangents=None if s.tangents is None else s.tangents @ axis)


def model_reader(roots):
    """Read authored rendering LODs and the collision LOD for traces."""
    @lru_cache(None)
    def _spec(name):
        if not re.fullmatch(r"[\w.-]+", name):
            raise ValueError(f"Invalid T4 model name {name!r}")
        path = next((p for p in roots if (p/f"xmodel/{name}.json").is_file()), None)
        if not path:
            raise FileNotFoundError(f"Missing XModel {name}")
        return path, json.loads((path/f"xmodel/{name}.json").read_bytes())

    @lru_cache(None)
    def load(name, collision=False, lod=0):
        path, spec = _spec(name)
        chosen = spec.get("collLod", 0) if collision else min(max(0, int(lod)), len(spec["lods"]) - 1)
        if collision and not chosen:
            return load(name, False, 0)
        file = (path/spec["lods"][chosen]["file"]).resolve()
        if not file.is_relative_to(path.resolve()):
            raise ValueError(f"Invalid XModel LOD path for {name}")
        data = read_xmodel(file.read_text(encoding="utf8"))
        draws = []
        for surface in data.surfaces:
            if not collision and read_material(roots, surface.material).get("techniqueSet") == "mc_objective":
                continue
            ids, normals, uv, colors = zip(*surface.vertices)
            xyz = data.positions[list(ids)].astype("f")
            normals = np.asarray(normals, "f")
            faces = _clockwise(xyz, surface.triangles, normals)
            if len(faces):
                draws.append(Surface(surface.material, xyz, np.asarray(uv, "f"), faces, normals,
                                     colors=np.frombuffer(b"".join(colors), "u1").reshape(-1, 4)))
        return tuple(draws)

    def lods(name):
        _, spec = _spec(name)
        return tuple(float(row["distance"]) for row in spec["lods"])

    load.lods = lods
    return load


def offset_decal(surface, distance=.15):
    if surface.normals is None or not len(surface.positions):
        return surface
    n = surface.normals.astype(np.float32)
    unit = n / np.maximum(1.e-8, np.linalg.norm(n, axis=1, keepdims=True))
    return replace(surface, positions=(surface.positions + unit * distance).astype(np.float32))


def sky_dome(material: str, center, radius: float = 5400.0, rings: int = 20, sectors: int = 36) -> Surface:
    """Watertight inward-facing sky sphere well inside DOOM 2016 Play mode's 8192 far clip plane."""
    ctr = np.asarray(center, dtype=np.float32)
    pts, nrms, uvs = [], [], []
    for r in range(rings + 1):
        v = r / rings
        phi = np.pi * v
        sin_p, cos_p = np.sin(phi), np.cos(phi)
        for s in range(sectors + 1):
            u = s / sectors
            theta = 2.0 * np.pi * u
            d = np.array([sin_p * np.cos(theta), sin_p * np.sin(theta), cos_p], dtype=np.float32)
            pts.append(ctr + d * radius)
            nrms.append(-d)
            uvs.append([u, v])
    positions = np.asarray(pts, dtype=np.float32)
    normals = np.asarray(nrms, dtype=np.float32)
    uv = np.asarray(uvs, dtype=np.float32)
    stride = sectors + 1
    tris = []
    for r in range(rings):
        for s in range(sectors):
            i0 = r * stride + s
            i1 = i0 + 1
            i2 = i0 + stride
            i3 = i2 + 1
            if r > 0:
                tris.append([i0, i2, i1])
            if r < rings - 1:
                tris.append([i1, i2, i3])
    faces = _clockwise(positions, np.asarray(tris, dtype=np.int32), normals)
    return Surface(material, positions, uv, faces, normals)


def trim_vista(surface: Surface, center, max_radius: float) -> Surface | None:
    """Cull distant exterior vista triangles beyond the sky dome radius."""
    ctr = np.asarray(center, dtype=np.float32)
    d2 = np.sum((surface.positions - ctr) ** 2, axis=1)
    keep_faces = (d2[surface.faces] <= max_radius * max_radius).all(axis=1)
    if keep_faces.all():
        return surface
    if not keep_faces.any():
        return None
    kept = surface.faces[keep_faces]
    uniq, inv = np.unique(kept.ravel(), return_inverse=True)
    new_faces = inv.reshape(-1, 3).astype(surface.faces.dtype)
    def sub(arr):
        return None if arr is None else arr[uniq]
    return Surface(
        surface.material,
        surface.positions[uniq],
        surface.uv[uniq],
        new_faces,
        normals=sub(surface.normals),
        tangents=sub(surface.tangents),
        colors=sub(surface.colors),
        auxiliary=sub(surface.auxiliary),
        patches=surface.patches,
        tangent_signs=sub(surface.tangent_signs),
        irradiance=sub(surface.irradiance),
    )


def merge(draws, scale):
    """Batch by material and input streams before the writer splits 16-bit draws."""
    groups = defaultdict(list)
    for s in draws:
        groups[s.material, s.tangents is not None, s.irradiance is not None].append(s)
    for (name, tangents, has_irrad), group in groups.items():
        def join(key):
            return np.concatenate([getattr(s, key) for s in group])
        base = np.cumsum([0]+[len(s.positions) for s in group[:-1]])
        indices = np.concatenate([s.faces+i for i, s in zip(base, group, strict=True)])
        yield Surface(name, join("positions")*scale, join("uv"), indices, join("normals"),
                      join("tangents") if tangents else None, join("colors"),
                      tangent_signs=join("tangent_signs") if tangents else None,
                      irradiance=join("irradiance") if has_irrad else None)


def brush_faces(cm):
    """Use T4's own half-space intersections (brushVerts), including bevels.

    Intersect each plane with the pre-clipped convex set, sort its ring in
    an outward frame, and fan CCW. Axial limits may touch only a corner.
    """
    result = []
    start = side = 0
    for b in cm.brushes:
        stop, end = start+int(b["count"]), side+int(b["sides"])
        points = cm.brush_verts[start:stop].astype(float)
        oblique = cm.planes[cm.side_planes[side:end]]
        normal = np.vstack((-np.eye(3), np.eye(3), oblique["normal"]))
        dist = np.r_[-b["lo"], b["hi"], oblique["dist"]]
        start, side = stop, end
        if not len(points) and not len(oblique):
            result.append(traces(box_surfaces("clip", (*b["lo"], *b["hi"]))))
            continue
        rings = abs(normal @ points.T-dist[:, None]) < .02
        unique = set()
        faces = []
        for j in np.flatnonzero(rings.sum(1) >= 3):
            indices = tuple(np.flatnonzero(rings[j]))
            if indices in unique:
                continue
            unique.add(indices)
            p = points[list(indices)]
            delta = p-p.mean(0)
            u = delta[np.linalg.norm(delta, axis=1).argmax()]
            v = np.cross(normal[j], u)
            order = np.arctan2(delta @ v, delta @ u).argsort()
            faces.extend([indices[order[0]], indices[a], indices[c]] for a, c in zip(order[1:], order[2:]))
        result.append(points[faces].reshape(-1, 3, 3))
    return result


def model_clip(cm, faces, index, mask):
    parts = [faces[i] for i in cm.submodels[index] if cm.brushes[i]["contents"] & mask]
    parts.append(cm.triangles[(cm.owners == index) & (cm.contents & mask != 0)])
    return np.concatenate(parts)


def model_clip_channels(cm, faces, index, *, include_playerclip=True):
    """Split submodel collision into bullet-solid (0x01), shoot-through actor-clip (0x18), and AI-only nav-clip (0x10)."""
    solids, actor_clips, nav_clips = [], [], []
    both_mask = PLAYERCLIP | MONSTERCLIP
    for i in cm.submodels[index]:
        c = int(cm.brushes[i]["contents"])
        if c & SOLID:
            solids.append(faces[i])
        elif (c & both_mask) == both_mask or (include_playerclip and (c & PLAYERCLIP)):
            actor_clips.append(faces[i])
        elif c & MONSTERCLIP:
            nav_clips.append(faces[i])
    owned = cm.owners == index
    t_solid = owned & ((cm.contents & SOLID) != 0)
    if t_solid.any():
        solids.append(cm.triangles[t_solid])
    if include_playerclip:
        t_actor = owned & ((cm.contents & SOLID) == 0) & ((cm.contents & PLAYERCLIP) != 0)
    else:
        t_actor = owned & ((cm.contents & SOLID) == 0) & ((cm.contents & both_mask) == both_mask)
    if t_actor.any():
        actor_clips.append(cm.triangles[t_actor])
    t_nav = owned & ((cm.contents & (SOLID | PLAYERCLIP)) == 0) & ((cm.contents & MONSTERCLIP) != 0)
    if t_nav.any():
        nav_clips.append(cm.triangles[t_nav])
    empty = np.empty((0, 3, 3), dtype=np.float64)
    return (
        np.concatenate(solids) if solids else empty,
        np.concatenate(actor_clips) if actor_clips else empty,
        np.concatenate(nav_clips) if nav_clips else empty,
    )


def clip_bounds(tris, bounds):
    if not len(tris):
        return np.empty((0, 3, 3), dtype=np.float64)
    return clip(tris, bounds) if bounds else tris


def static_clip(world, load, bounds):
    """Only cStaticModel placements participate. Their axis is inverse-scaled."""
    for row in world.clip.props:
        lo, hi = row["bounds"].reshape(2, 3)
        if bounds and ((lo > bounds[3:]).any() or (hi < bounds[:3]).any()):
            continue
        axis = np.linalg.inv(row["inv_axis"].reshape(3, 3))
        draws = load(world.gfx.names[row["model"]], True)
        yield traces(draws) @ axis + row["origin"]


def perimeter(solids, bounds):
    if bounds:
        solids = clip(solids, bounds)
        caps = traces(box_surfaces("clip", bounds, inside=True))
        solids = np.concatenate((solids, caps))
    return solids
