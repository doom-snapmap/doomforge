"""Eternal's baked wound masks -> named 2016 surfaces a wound hides.

How Eternal decides which skin goes when a wound opens (build 25216728): a wound decl names ``woundMasks``
(one mask image per body material), but no archive holds those images.  What ships is their bake: one
``binaryGoreContainer`` resource per ``gorecontainer`` decl (loader 0x141d27900)::

    idStr md6mesh; u32 lods; u32 wounds
    per wound (the container's ``wounds`` list order): f32 sphere x y z r (metres); u32 meshes;
        per mesh: u32 surface index of the md6mesh; u32 vertex count per lod
    then per wound / mesh / lod with a count: u16 vertex index [count]; u8 weight [count]

The render program ``applywound`` (a compute pass) copies an opened wound's weights into one byte per vertex of
the model (``globalwoundweights``), each nibble kept at its maximum over the opened wounds.  The wounded
permutation of the character programs reads the LOW nibble per vertex, interpolates it over the triangle and
discards the pixel where nibble / 15 > 0.5 (``characterprez$permutation=rpf_wounded``); the high nibble is the
blood around the hole.  So the skin a wound removes is the part of each listed surface where the interpolated
low nibble is above 7.5.

DOOM 2016 has no such mask.  Its model shows and hides whole meshes (one bit per mesh of a 64-bit mask, model
+0xEE8) and a wound decl can only show meshes; the product's ``ai:wound_hides`` hides named meshes when the
engine shows a wound.  This module cuts every masked surface along the 7.5 line of each wound that can open on
the model at run time and writes each cell (the triangles removed by one set of wounds) as its own surface,
named ``<surface>@<wound>[+<wound>...]``: a wound hides exactly the cells whose name carries it.  A wound that
is shown from the model's spawn (WOUND_FLAGS_ENABLED_BY_DEFAULT: the signature death model's) loses its cells
at conversion.
"""

from __future__ import annotations

import struct
from pathlib import Path

CUT = 7.5                    # the interpolated low nibble above which Eternal discards (0.5 x 15)
MAX_MESHES = 64              # the 2016 model's shown-mesh mask is 64 bits wide (VK 0x1415EFEC0)
RESOURCE_TYPE = "binaryGoreContainer"


def _unbound_constant_mask(masks, mesh_materials):
    """Empty placeholders on the two observed exports have no mapped surface.
    A constant colour alone cannot establish absence, especially a white mask.
    """
    from mounts.sdk.core.decl.decltext import unquote

    if not mesh_materials or masks is None or masks.scalar("num") != "1":
        return False
    row = masks.find("item[0]")
    if row is None:
        return False
    texture = unquote(row.scalar("woundTexture") or "").lower()
    material = unquote(row.scalar("baseMaterial") or "").lower()
    if not material:
        return texture == "textures/system/constant_color/white.tga"
    return (texture == "textures/system/constant_color/black_noalpha.tga"
            and material not in {name.lower() for name in mesh_materials})


def _empty_slot(row):
    return not row["meshes"] and row.get("sphere") == (0., 0., 0., 0.)


def _matching_children(names, baked):
    """Check the actual cut weights of every repeated child at the drawable LOD."""
    masks = {}
    matched = False
    for name, row in zip(names, baked, strict=True):
        if not row["meshes"]:
            continue
        mask = [(m["mesh"], indices, bytes(w & 15 for w in weights))
                for m in row["meshes"] for indices, weights in m["lods"][:1]]
        if name in masks:
            if masks[name] != mask:
                return False
            matched = True
        masks[name] = mask
    return matched


def expanded_rows(bake, names, read_wound, *, mesh_materials=None):
    """Try the parent / direct child order for a container with extra rows.

    The two observed tables have one slot per occurrence, even for a child
    that is also a top-level wound. A count match alone is insufficient.
    Cross-check every populated row against its own mask declaration.
    """
    from mounts.doom_eternal.eternal.read.gore import strings

    rows, padding = [], []
    baked = bake["wounds"]
    for name in names:
        wound = read_wound(name)
        if wound is None:
            return None
        rows.append(name)
        children = strings(wound.find("edit", "childWounds"))
        rows.extend(children)
        # A self-referencing placeholder can occupy one additional empty
        # slot. Never recurse along it or consume a real wound as padding.
        if children == [name] and _unbound_constant_mask(wound.find("edit", "woundMasks"), mesh_materials):
            i = len(rows)
            if i < len(baked) and all(_empty_slot(r) for r in baked[i - 2:i + 1]):
                padding.append(i)
    if len(rows) + 1 == len(baked) and len(padding) == 1:
        i = padding[0]
        rows.insert(i, rows[i - 1])
        if not _matching_children(rows, baked):
            return None
    if len(rows) != len(baked):
        return None
    # Some exports keep masks for an earlier mesh alongside the current
    # material set. Accept those empty rows only if the material bindings
    # predict every occupied and every empty row in this particular bake.
    from mounts.sdk.core.decl.decltext import unquote
    from mounts.doom_eternal.eternal.read.gore import items

    surfaces = {m.lower() for m in mesh_materials or ()}
    need_bindings = False
    matches = True
    populated = False
    for name, row in zip(rows, bake["wounds"]):
        wound = read_wound(name)
        if wound is None:
            return None
        masks = wound.find("edit", "woundMasks")
        if row["meshes"]:
            if masks is None:
                return None
            populated = True
        if masks is not None and not _unbound_constant_mask(masks, mesh_materials):
            if not row["meshes"]:
                # A leading or terminal zero sphere with no vertices cannot
                # cut adjacent skin or shift another row. Require independent
                # agreement on the repeated children, even for white masks.
                if ((row is baked[0] or row is baked[-1]) and _empty_slot(row) and masks.scalar("num") == "1"
                        and unquote(masks.scalar("item[0]", "woundTexture") or "") ==
                        "textures/system/constant_color/white.tga" and _matching_children(rows, baked)):
                    continue
                need_bindings = True
            base = {unquote(m.scalar("baseMaterial") or "").lower() for m in items(masks)}
            if not base or "" in base or bool(base & surfaces) != bool(row["meshes"]):
                matches = False
    if need_bindings and not (populated and matches):
        return None
    return rows


class MaskError(ValueError):
    pass


def parse(data: bytes) -> dict:
    o = 0
    (n,) = struct.unpack_from("<I", data, o)
    o += 4
    mesh = data[o:o + n].decode("utf-8")
    o += n
    lods, wounds = struct.unpack_from("<II", data, o)
    o += 8
    rows = []
    for _ in range(wounds):
        sphere = struct.unpack_from("<4f", data, o)
        o += 16
        (nm,) = struct.unpack_from("<I", data, o)
        o += 4
        ms = []
        for _m in range(nm):
            (mi,) = struct.unpack_from("<I", data, o)
            o += 4
            counts = struct.unpack_from("<%dI" % lods, data, o)
            o += 4 * lods
            ms.append({"mesh": mi, "counts": counts, "lods": []})
        rows.append({"sphere": sphere, "meshes": ms})
    for w in rows:
        for m in w["meshes"]:
            for c in m["counts"]:
                if c:
                    idx = struct.unpack_from("<%dH" % c, data, o)
                    o += 2 * c
                    val = data[o:o + c]
                    o += c
                    m["lods"].append((idx, val))
                else:
                    m["lods"].append(((), b""))
    if o != len(data):
        raise MaskError(f"binaryGoreContainer for {mesh}: {len(data) - o} bytes after the last list")
    return {"mesh": mesh, "lods": lods, "wounds": rows}


def load(name: str, cache: Path, install: str | None = None) -> bytes | None:
    """The container's bake: from the workspace cache, else from the Eternal install (then cached).  None when
    the install has none (a demon without baked masks)."""
    path = Path(cache) / (name.replace("/", "__") + ".bgc")
    if path.is_file():
        return path.read_bytes()
    if install is None:
        from mounts.sdk.local_paths import resolve_local_path
        install = resolve_local_path("ETERNAL_INSTALL")
    from mounts.doom_eternal.eternal.read.archives import EternalInstall
    inst = EternalInstall(install)
    copy = inst.best((RESOURCE_TYPE, name))
    if copy is None:
        return None
    body = inst.read(copy)
    from mounts.sdk.core.cachefs import atomic_write_bytes

    atomic_write_bytes(path, body)          # a cache other emits read at once: never half written (R-RF1)
    return body


def _lerp(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _unit(v):
    l = sum(x * x for x in v) ** 0.5
    return tuple(x / l for x in v) if l > 1e-9 else v


def weights(v) -> tuple[bytes, list[float]]:
    """A decoded vertex's four joints and weights as both games' skinning vertex programs unpack them: tangent.w
    & 0x7f / 254 on the second joint, normal.w >> 4 / 45 on the third, normal.w & 15 / 60 on the fourth, the rest on
    the first (bit 7 of tangent.w is the bitangent sign, not a weight)."""
    w1, w2, w3 = (v[4] & 0x7F) / 254.0, (v[6] >> 4) / 45.0, (v[6] & 15) / 60.0
    return bytes(v[5]), [1.0 - w1 - w2 - w3, w1, w2, w3]


def _blend_binding(va, vb, t) -> tuple[int, bytes, int]:
    """The binding of the point at t on the edge va..vb: both ends' joints with weights (1 - t) and t, the four
    largest kept and renormalised, packed as the vertex stores them (tangent.w with the nearer end's bitangent sign,
    the joint bytes, normal.w).  Eternal cuts per pixel on the skinned triangle, so the cut's point there is the blend
    of the two skinned ends; skinning the new vertex with the blended binding puts it within t (1 - t) |A_a - A_b|
    |b - a| of that point (A: each end's blended joint matrix), where one end's binding put it up to 4 units off in a
    combat pose (G7)."""
    acc: dict[int, float] = {}
    for v, f in ((va, 1.0 - t), (vb, t)):
        js, ws = weights(v)
        for j, w in zip(js, ws):
            if w > 1e-9:
                acc[j] = acc.get(j, 0.0) + f * w
    top = sorted(acc.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
    total = sum(w for _j, w in top)
    js = [j for j, _w in top]
    ws = [w / total for _j, w in top]
    while len(js) < 4:            # an unused slot names the first joint with no weight (a rigid vertex's form)
        js.append(js[0])
        ws.append(0.0)
    # sorted largest first, so w1 <= 1/2, w2 <= 1/3, w3 <= 1/4: each fits its field; the first joint takes the rest
    q1, q2, q3 = min(127, round(ws[1] * 254)), min(15, round(ws[2] * 45)), min(15, round(ws[3] * 60))
    near = va if t < 0.5 else vb
    return (near[4] & 0x80) | q1, bytes(js), (q2 << 4) | q3


def _mix(va, vb, t):
    """A vertex on the edge va..vb: position, uv, normal and tangent between the two and the two ends' skin bindings
    blended (both triangles that share the edge get the same vertex, so no seam opens when the model moves)."""
    tw, joints, nw = _blend_binding(va, vb, t)
    return (_lerp(va[0], vb[0], t), _lerp(va[1], vb[1], t), _unit(_lerp(va[2], vb[2], t)),
            _unit(_lerp(va[3], vb[3], t)), tw, joints, nw)


def split_surface(mesh: dict, weights: dict[str, list[float]]) -> tuple[list[dict], dict]:
    """Cut one decoded surface (``name``, ``verts``, ``idx``) along the CUT line of each wound in ``weights``
    (wound -> low nibble per vertex, 0 where the wound does not list the vertex).  Returns the surfaces (the
    intact rest first under the surface's own name, then one per cell, largest first) and the cell table
    {surface name: [wounds]}."""
    verts = list(mesh["verts"])
    lo = {w: list(a) for w, a in weights.items()}
    order = list(weights)
    tris = [(tuple(mesh["idx"][i:i + 3]), frozenset()) for i in range(0, len(mesh["idx"]), 3)]
    for w in order:
        a = lo[w]
        made: dict[tuple[int, int], int] = {}

        def cross(i: int, j: int) -> int:
            key = (i, j) if i < j else (j, i)
            k = made.get(key)
            if k is None:
                p, q = key
                t = (a[p] - CUT) / (a[p] - a[q])
                k = len(verts)
                verts.append(_mix(verts[p], verts[q], t))
                for name, col in lo.items():
                    col.append(CUT if name == w else col[p] + (col[q] - col[p]) * t)
                made[key] = k
            return k

        out = []
        for (i, j, k), sig in tris:
            inside = [a[i] > CUT, a[j] > CUT, a[k] > CUT]
            n = sum(inside)
            if n == 0:
                out.append(((i, j, k), sig))
            elif n == 3:
                out.append(((i, j, k), sig | {w}))
            else:
                # rotate so that the lone vertex (inside when n == 1, outside when n == 2) comes first
                v = [i, j, k]
                lone = inside.index(True) if n == 1 else inside.index(False)
                p, q, r = v[lone], v[(lone + 1) % 3], v[(lone + 2) % 3]
                pq, pr = cross(p, q), cross(p, r)
                tip_sig = sig | {w} if n == 1 else sig
                base_sig = sig if n == 1 else sig | {w}
                out.append(((p, pq, pr), tip_sig))
                out.append(((pq, q, r), base_sig))
                out.append(((pq, r, pr), base_sig))
        tris = out
    groups: dict[frozenset, list] = {}
    for t, sig in tris:
        groups.setdefault(sig, []).append(t)
    rest = groups.pop(frozenset(), [])

    def build(name: str, faces: list) -> dict:
        remap: dict[int, int] = {}
        vs, idx = [], []
        for f in faces:
            for v in f:
                k = remap.get(v)
                if k is None:
                    k = remap[v] = len(vs)
                    vs.append(verts[v])
                idx.append(k)
        if len(vs) > 65535:
            raise MaskError(f"{name}: more than 65,535 vertices after the cut")
        return {"name": name, "verts": vs, "idx": tuple(idx), "nf": len(faces)}

    surfaces = []
    cells: dict[str, list[str]] = {}
    if rest:
        surfaces.append(build(mesh["name"], rest))
    for sig, faces in sorted(groups.items(), key=lambda kv: (-len(kv[1]), sorted(kv[0]))):
        names = [w for w in order if w in sig]
        name = mesh["name"] + "@" + "+".join(names)
        surfaces.append(build(name, faces))
        cells[name] = names
    return surfaces, cells


def cut_vertices(bake: dict, index: int) -> int:
    """The vertices (LOD 0) the bake row of the container's wound ``index`` takes past the cut (low nibble > 7.5):
    0 for a wound that removes no skin (a default wound that only flags the model, the pre-cut kill model's
    ``bogus_wound``). Keyed on the bake; checked on one demon's three containers (R-GK4)."""
    if not 0 <= index < len(bake["wounds"]):
        return 0
    return sum(1 for m in bake["wounds"][index]["meshes"] for b in m["lods"][0][1] if (b & 15) > CUT)


def split(meshes: list[dict], bindings: dict, bake: dict, wound_names: list[str], *, live: set[str],
          removed: set[str] = frozenset(), protected: set[str] | None = None) -> tuple[list[dict], dict, dict]:
    """Apply a container's bake to the decoded surfaces of the md6mesh it names.

    ``wound_names``: the container's wounds in list order (leaf names).  ``live``: the wounds that can open on
    the model at run time: their cells become surfaces.  ``removed``: wounds shown from the model's spawn: their
    cells are left out of the mesh.  Returns (surfaces, bindings, report); report["hides"] is
    {wound: [surface names it hides]}."""
    if len(bake["wounds"]) != len(wound_names):
        raise MaskError(f"the bake lists {len(bake['wounds'])} wounds, the container {len(wound_names)}")
    per_surface: dict[int, dict[str, list[float]]] = {}
    for wi, row in enumerate(bake["wounds"]):
        leaf = wound_names[wi]
        if leaf not in live and leaf not in removed:
            continue
        for m in row["meshes"]:
            idx, val = m["lods"][0]
            if not idx:
                continue
            si = m["mesh"]
            if si >= len(meshes) or max(idx) >= len(meshes[si]["verts"]):
                raise MaskError(f"wound {leaf}: surface {si} of the bake is not surface {si} of the decoded mesh")
            col = per_surface.setdefault(si, {}).setdefault(leaf, [0.0] * len(meshes[si]["verts"]))
            for v, b in zip(idx, val):
                col[v] = max(col[v], float(b & 15))
    out, out_bind, hides, cut_tris, gone = [], {}, {}, {}, {}
    for si, mesh in enumerate(meshes):
        cols = {w: c for w, c in per_surface.get(si, {}).items() if max(c) > CUT}
        if not cols:
            out.append(mesh)
            out_bind[mesh["name"]] = bindings[mesh["name"]]
            continue
        surfaces, cells = split_surface(mesh, cols)
        for s in surfaces:
            wounds = cells.get(s["name"], [])
            if any(w in removed for w in wounds):
                gone[s["name"]] = s["nf"]
                continue
            out.append(s)
            out_bind[s["name"]] = bindings[mesh["name"]]
            for w in wounds:
                hides.setdefault(w, []).append(s["name"])
                cut_tris[w] = cut_tris.get(w, 0) + s["nf"]
    out, out_bind, merged = fit(out, out_bind, MAX_MESHES, protected=protected)
    if merged:
        hides = {}
        for s in out:
            for w in cell_wounds(s["name"]):
                hides.setdefault(w, []).append(s["name"])
    # A whole kit covered by a single cell keeps the name its md6Def addresses.
    # The hide table retains the wound membership that the suffix encoded.
    if protected:
        for mesh in out:
            cell = mesh["name"]
            base = cell.partition("@")[0]
            if base.lower() in protected and base not in out_bind:
                siblings = [s for s in out if s["name"].partition("@")[0] == base]
                if len(siblings) == 1:
                    mesh["name"] = base
                    out_bind[base] = out_bind.pop(cell)
                    for row in hides.values():
                        if cell in row:
                            row[row.index(cell)] = base
    report = {"mesh": bake["mesh"], "surfaces_before": len(meshes), "surfaces_after": len(out),
              "hides": {w: sorted(v) for w, v in sorted(hides.items())}, "triangles_cut": cut_tris,
              "removed_at_conversion": gone}
    if merged:
        report["merged"] = merged
    return out, out_bind, report


def cell_wounds(name: str) -> list[str]:
    """The wounds a surface's name says hide it (``<surface>@<wound>[+<wound>...]``; several bakes of one mesh
    append one ``@`` part each)."""
    out: list[str] = []
    for part in name.split("@")[1:]:
        out += [w for w in part.split("+") if w and w not in out]
    return out


def fit(surfaces: list[dict], bindings: dict, limit: int = MAX_MESHES, *,
        protected: set[str] | None = None) -> tuple[list[dict], dict, list[dict]]:
    """A cut model brought within the 2016 model's ``limit`` separately shown surfaces, without refusing it.

    The limit is the engine's (a 64-bit shown-mesh mask), not Eternal's: a demon with many wounds on few surfaces
    cuts into more cells than 2016 can hide one by one.  The cells that matter least are folded into a neighbour
    until the model fits, by one fixed order: the cell to fold is the one whose fold leaves the fewest triangles
    wrong (triangles x the wounds that no longer hide them), and it goes into the cell of the same source surface
    (same material) whose wounds are the largest subset of its own, else into the surface's intact rest.  A fold
    only ever keeps skin a wound should have removed (a slightly smaller hole); it never removes skin where no
    wound opened, which would show through the model.  Returns (surfaces, bindings, the folds made).

    Keyed on the bake's own cells; no demon data.  Checked on two demons (one fits without a fold, one needs
    folds).  Grade: read (the limit), inferred (which error shows least)."""
    if len(surfaces) <= limit:
        return surfaces, bindings, []
    surfaces = list(surfaces)
    merged: list[dict] = []

    def base(name: str) -> str:
        return name.split("@", 1)[0]

    # An uncut model can already exceed the host mask. When the caller resolved
    # the model's named surfaces, combine anonymous draws with identical material
    # and visibility before considering any lossy wound folds. A split surface
    # still belongs to the kit that names its original draw.
    if protected is not None:
        groups = {}
        keep = []
        bindings = dict(bindings)
        remaining = len(surfaces)
        for surface in surfaces:
            name = surface["name"]
            source = base(name).lower()
            if remaining <= limit or source in protected or source.split("$")[0] in protected:
                keep.append(surface)
                continue
            key = (bindings[name], tuple(sorted(cell_wounds(name))))
            slot = groups.get(key)
            if slot is None or len(keep[slot]["verts"]) + len(surface["verts"]) > 65535:
                groups[key] = len(keep)
                keep.append(surface)
                continue
            original = keep[slot]
            offset = len(original["verts"])
            keep[slot] = {**original, "verts": list(original["verts"]) + list(surface["verts"]),
                          "idx": tuple(original["idx"]) + tuple(i + offset for i in surface["idx"]),
                          "nf": original["nf"] + surface["nf"]}
            del bindings[name]
            remaining -= 1
            merged.append({"cell": name, "into": original["name"], "triangles": surface["nf"],
                           "wounds_no_longer_hiding": []})
        surfaces = keep

    while len(surfaces) > limit:
        best = None
        for ci, c in enumerate(surfaces):
            cw = cell_wounds(c["name"])
            if not cw:
                continue
            for di, d in enumerate(surfaces):
                if di == ci or base(d["name"]) != base(c["name"]) or bindings[d["name"]] != bindings[c["name"]]:
                    continue
                dw = cell_wounds(d["name"])
                if not set(dw) < set(cw) or len(d["verts"]) + len(c["verts"]) > 65535:
                    continue
                cost = (c["nf"] * (len(cw) - len(dw)), c["nf"], c["name"], -len(dw), d["name"])
                if best is None or cost < best[0]:
                    best = (cost, ci, di)
        if best is None:
            # no cell has a neighbour to fold into (every surface is cut whole): the smallest cell becomes plain skin
            cells = [(s["nf"], s["name"], i) for i, s in enumerate(surfaces) if cell_wounds(s["name"])]
            if not cells:
                break                      # the uncut model itself has more surfaces than the limit: nothing to fold
            _nf, name, ci = min(cells)
            c = surfaces[ci]
            plain = base(name)
            if any(s["name"] == plain for s in surfaces):
                break
            bindings = dict(bindings)
            bindings[plain] = bindings.pop(name)
            surfaces[ci] = dict(c, name=plain)
            merged.append({"cell": name, "into": plain, "triangles": c["nf"], "wounds_no_longer_hiding": cell_wounds(name)})
            continue
        _cost, ci, di = best
        c, d = surfaces[ci], surfaces[di]
        off = len(d["verts"])
        surfaces[di] = {"name": d["name"], "verts": list(d["verts"]) + list(c["verts"]),
                        "idx": tuple(d["idx"]) + tuple(i + off for i in c["idx"]), "nf": d["nf"] + c["nf"]}
        merged.append({"cell": c["name"], "into": d["name"], "triangles": c["nf"],
                       "wounds_no_longer_hiding": [w for w in cell_wounds(c["name"]) if w not in cell_wounds(d["name"])]})
        bindings = {k: v for k, v in bindings.items() if k != c["name"]}
        del surfaces[ci]
    return surfaces, bindings, merged


__all__ = ["parse", "load", "split", "split_surface", "fit", "cell_wounds", "CUT", "MAX_MESHES", "MaskError"]
