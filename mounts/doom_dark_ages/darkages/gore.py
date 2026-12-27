"""Compile named Dark Ages wound kits into the target model's 64 visibility bits."""

from collections import defaultdict
from dataclasses import dataclass, replace
from functools import lru_cache
import json
from math import isqrt

import numpy as np

from mounts.sdk.doom2016.vt import mega2
from mounts.sdk.core.decl.decltext import Node, unquote, write
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.doom_dark_ages.darkages.read.wounds import cut_bounds
from mounts.doom_dark_ages.darkages import wound_skin
from mounts.sdk.doom2016.units import metres_to_units
from mounts.sdk.doom2016.anim.vocab import enum_names


CAP_MATERIAL = "__doomforge/wound_atlas"

@dataclass(frozen=True)
class Tile:
    left: int
    top: int
    width: int
    height: int
    repeat: tuple

    @property
    def span(self):
        return tuple((v * r + 2 * mega2.PAGE - 1) // mega2.PAGE * mega2.PAGE
                     for v, r in zip((self.width, self.height), self.repeat))


class GoreSurfaces(tuple):
    """Skinned draws and the material atlas used to combine each wound's submeshes."""

    def __new__(cls, draws, tiles, kits, default_draws):
        result = super().__new__(cls, draws)
        result.tiles = tiles
        result.kits = kits
        result.default_draws = default_draws
        return result


class AtlasOverflow(ValueError):
    """The packed rectangles exceed a single virtual texture square."""


def layout(sizes, repeat):
    names = sorted(sizes, key=lambda n: (-sizes[n][1] * repeat.get(n, (1, 1))[1], n))
    if not names:
        raise ValueError("Cannot lay out an empty material atlas")
    cols = isqrt(len(names) - 1) + 1
    result = {}
    top = 0
    for i in range(0, len(names), cols):
        left = height = 0
        for name in names[i:i+cols]:
            tile = result[name] = Tile(left, top, *sizes[name], tuple(map(int, repeat.get(name, (1, 1)))))
            w, h = tile.span
            left += w
            height = max(height, h)
        top += height
        if max(top, left) > mega2.SQ_TEXELS:
            raise AtlasOverflow("The material atlas exceeds one virtual texture square")
    return result


def _wrapped(draw, tile):
    ids = draw.indices.reshape(-1, 3)
    uv = draw.uvs[ids]
    origin = np.floor(uv.min(axis=1)).astype(int)
    rows = np.column_stack((ids.ravel(), np.repeat(origin, 3, axis=0)))
    keys, indices = np.unique(rows, axis=0, return_inverse=True)
    selected = keys[:, 0]
    uv = ((draw.uvs[selected] - keys[:, 1:]) * [tile.width, tile.height]
          + [tile.left + mega2.PAGE // 2, tile.top + mega2.PAGE // 2]) / mega2.SQ_TEXELS
    return replace(draw, indices=indices.astype(np.uint32), uvs=uv,
                   **{k: getattr(draw, k)[selected] for k in ("positions", "normals", "joints", "weights",
                                                             "tangents", "tangent_sign")})


def merge_cap_draws(name, batch, tiles):
    return _merge_draws(name, [_wrapped(d, tiles[d.material]) for d in batch], CAP_MATERIAL)


def _merge_draws(name, parts, material):
    indices = []
    offset = 0
    for d in parts:
        indices.append(d.indices + offset)
        offset += len(d.positions)
    width = max(d.joints.shape[1] for d in parts)
    def combine(key):
        values = [getattr(d, key) for d in parts]
        if key in ("weights", "joints"):
            values = [np.pad(a, ((0, 0), (0, width - a.shape[1]))) for a in values]
        return np.concatenate(values)
    if offset > 65535:
        raise ValueError(f"Wound kit {name} exceeds the 2016 16-bit vertex index")
    return replace(parts[0], name=name, material=material, indices=np.concatenate(indices),
                   **{key: combine(key) for key in ("positions", "normals", "joints", "weights",
                                                    "tangents", "tangent_sign", "uvs")})


def cap_repeat(draws):
    repeat = {}
    for draw in draws:
        uv = draw.uvs[draw.indices.reshape(-1, 3)]
        extent = (uv.max(axis=1) - np.floor(uv.min(axis=1))).max(axis=0)
        repeat[draw.material] = np.maximum(np.ceil(extent).astype(int), repeat.get(draw.material, (1, 1)))
    return repeat


def _skin_batches(presentation, pieces, hides, source_faces, material_key):
    switches = defaultdict(set)
    for category, kits in presentation.kits.items():
        for kit, names in kits.items():
            for name in names:
                switches[name].add((category, kit))
    for wound, definition in presentation.wounds.items():
        for name in _values(definition.get("visuals", {}).get("disableMeskKits")):
            switches[name].add(("disable", wound))
    hidden = defaultdict(set)
    for kit, names in hides.items():
        for name in names:
            hidden[name].add(kit)
    groups = defaultdict(list)
    for draw in pieces:
        name = source_faces[draw.name][0]
        signature = frozenset(switches[name] | switches[name.split("$")[0]]), frozenset(hidden[draw.name])
        groups[signature, material_key(draw.material)].append(draw)
    return list(groups.values())


def _vertex_batches(draws):
    batch, vertices = [], 0
    for draw in draws:
        if batch and vertices + len(draw.positions) > 65535:
            yield batch
            batch, vertices = [], 0
        batch.append(draw)
        vertices += len(draw.positions)
    if batch:
        yield batch


def _pack_skin(batches, tiles, source_faces):
    result, renamed, provenance, materials = [], {}, {}, {}
    separated = []
    for batch in batches:
        # A packed draw has one UV transform for its RGB emission image.
        sampling = defaultdict(list)
        for draw in batch:
            rgb = tiles.rgb_images.get(draw.material)
            sampling[(rgb, tiles[draw.material]) if rgb else tiles.lights.get(draw.material)].append(draw)
        separated.extend(sampling.values())
    for members in separated:
        names = tuple(sorted({d.material for d in members}))
        if len(names) > 1:
            shader = "__doomforge/skin_atlas_" + str(len(materials))
            materials[shader] = names
            prepared = [_wrapped(d, tiles[d.material]) for d in members]
        else:
            shader, prepared = names[0], members
        for batch in _vertex_batches(prepared):
            if len(batch) == 1 and len(names) == 1:
                draw = batch[0]
            else:
                draw = _merge_draws(batch[0].name, batch, shader)
            result.append(draw)
            provenance[draw.name] = [(source_faces[d.name], d.material) for d in batch]
            renamed.update((d.name, draw.name) for d in batch)
    return result, renamed, provenance, materials


def gore_surfaces(presentation, draws, intact, *, catalog, extra_caps=()):
    from mounts.doom_dark_ages.darkages.materials import atlas, skin_shader
    base = {d.name for d in intact}
    sources = presentation.kits.get(2, {})
    by_member = defaultdict(list)
    for name, members in sources.items():
        for member in members:
            by_member[member].append(name)
    groups = defaultdict(list)
    for d in draws:
        if d.name in base:
            continue
        kits = set(by_member.get(d.name, ())) | set(by_member.get(d.name.split("$")[0], ()))
        if not kits:
            continue
        groups[tuple(sorted(kits))].append(d)
    direct = list(intact) + [d for gib in presentation.gibs.values() for d in gib.draws]
    caps = [d for batch in groups.values() for d in batch]
    opening = {k for wound in presentation.wounds.values()
               if _types(wound) and wound.get("damageRequirements", {}).get("woundHitGroup")
               and "WOUND_FLAGS_NON_DAMAGE_TRIGGERED" not in wound.get("woundFlags", "").split()
               for k in _values(wound.get("visuals", {}).get("meshKits"))}
    initial = defaultdict(list)
    for d in intact:
        keys = set(by_member.get(d.name, ())) | set(by_member.get(d.name.split("$")[0], ()))
        if keys & opening:
            initial[tuple(sorted(keys))].append(d)
    initial_names = {d.name for group in initial.values() for d in group}
    caps.extend(d for group in initial.values() for d in group)
    fragments = [d for model in presentation.fragments.values() for piece in model.pieces for d in piece.draws]
    packed = [*caps, *fragments, *extra_caps]
    has_caps = bool(packed)
    kit_draws = {key: [d for members, group in groups.items() if key in members for d in group]
                 for key in opening}
    source_faces = {}
    result, hides, rims, origin_parts = wound_skin.cut([d for d in intact if d.name not in initial_names],
                                                {k: ds for k, ds in kit_draws.items() if ds}, source_faces=source_faces)
    compact = len(result) + len(initial) + len(groups) > 64
    batches = []
    if compact:
        batches = _skin_batches(presentation, result, hides, source_faces, lambda name: name)
        if sum(1 for members in batches for _ in _vertex_batches(members)) + len(initial) + len(groups) > 64:
            shader_key = lru_cache(None)(lambda name: skin_shader(catalog, name))
            batches = _skin_batches(presentation, result, hides, source_faces, shader_key)
            for members in batches:
                if len({d.material for d in members}) > 1:
                    packed.extend(members)
    tiles = atlas(catalog, direct, packed, cap_repeat(packed))
    copy_draws, copy_hides = list(result), hides
    packed_materials, provenance = {}, {}
    if compact:
        result, renamed, provenance, packed_materials = _pack_skin(batches, tiles, source_faces)
        hides = {kit: list(dict.fromkeys(renamed[n] for n in names)) for kit, names in hides.items()}
        origin_parts = {src: list(dict.fromkeys(renamed[n] for n in names)) for src, names in origin_parts.items()}
    for i, group in enumerate(initial.values()):
        name = f"wound_default_{i}"
        result.append(merge_cap_draws(name, group, tiles))
        copy_draws.extend(group if compact else [result[-1]])
        if compact:
            provenance[name] = [((d.name, range(len(d.indices) // 3)), d.material) for d in group]
        for draw in group:
            origin_parts[draw.name] = [name]
    skin_names = {s.name for s in result}
    target = {k: [] for k in sources}
    for i, (keys, members) in enumerate(sorted(groups.items())):
        name = f"wound_cap_{i}"
        result.append(merge_cap_draws(name, members, tiles))
        if compact:
            provenance[name] = [((d.name, range(len(d.indices) // 3)), d.material) for d in members]
        for key in keys:
            target[key].append(name)
    surfaces = GoreSurfaces(result, tiles, target, skin_names)
    surfaces.source_defaults = base
    surfaces.copy_skin_draws, surfaces.copy_skin_hides = copy_draws, copy_hides
    surfaces.packed_skin_materials, surfaces.draw_provenance = packed_materials, provenance
    surfaces.skin_hides = hides
    surfaces.skin_rims = rims
    surfaces.skin_parts = origin_parts
    surfaces.has_packed_caps = has_caps
    surfaces.gib_materials = {d.material for gib in presentation.gibs.values() for d in gib.draws} - {d.material for d in intact}
    return surfaces


def md6_gore_kits(presentation, surfaces):
    return md6_mesh_kits(surfaces.kits)


def md6_mesh_kits(kits):
    rows = [f'\t\t\t{json.dumps(k)} = {json.dumps(" ".join(v))}' for k, v in kits.items() if v]
    if not rows:
        return ""
    return "\n".join(["\tmeshKits {", "\t\tHeads 0 {", "\t\t}", "\t\tGear 0 {", "\t\t}",
                      f"\t\tGore {len(rows)} {{", *rows, "\t\t}", "\t\tDoor 0 {", "\t\t}",
                      "\t\tMelee_Highlight 0 {", "\t\t}", "\t}", ""])


def _list(parent, field, names):
    out = parent.ensure(field)
    out.set("num", str(len(names)))
    for i, name in enumerate(names):
        out.set(f"item[{i}]", json.dumps(name))


def _values(table):
    return [table.get(f"item[{i}]") for i in range(int(table.get("num", 0)))] if table else []


def _groups(model, skeleton):
    table = model.find("edit", "jointGroupCollection", "jointGroupsByType", "ptr")
    if table is None:
        return {}, {}
    bones = {name: i for i, name in enumerate(skeleton.joint_names)}
    inverse = np.asarray(skeleton.inverse_bind).reshape(-1, 3, 4)
    damage, hit = {}, {}
    for column in table.children:
        for row in items(column):
            if not row:
                continue
            kind = unquote(row.scalar("type", default='"JOINTGROUP_DAMAGE"'))
            name = unquote(row.scalar("groupName"))
            joints = [unquote(j.value) for j in items(row.get("joints"))]
            if kind == "JOINTGROUP_DAMAGE":
                damage[name] = joints
            if kind != "JOINTGROUP_GORE":
                continue
            points = []
            for i, bone in enumerate(joints):
                off = row.find("jointOffsets", f"item[{i}]")
                r = float(row.scalar("jointScalars", f"item[{i}]", default="0"))
                if bone not in bones or r <= 0:
                    continue
                xyz = np.array([float(off.scalar(k, default="0")) if off else 0 for k in "xyz"])
                matrix = inverse[bones[bone]]
                center = np.linalg.solve(matrix[:3, :3], xyz - matrix[:, 3])
                points.append({"joint": bone, "offset_m": xyz.tolist(), "radius_m": r, "centre_m": center.tolist()})
            hit[name] = (joints, points)
    return damage, hit


def _types(wound):
    result = []
    for kind in wound.get("woundType", "").split():
        if kind in enum_names():
            result.append(kind)
        elif kind == "GORETYPE_LIMBLOSS_LEGS":
            result.append("GORETYPE_LIMBLOSS")
        elif kind == "GORETYPE_CRITICAL_HEADSHOT":
            result.append("GORETYPE_HEAD_SHOT")
        elif kind.startswith("GORETYPE_HBG_UPPER_"):
            result.append("GORETYPE_HALF_BODY_GIBS_UPPER")
        elif kind.startswith("GORETYPE_HBG_LOWER_"):
            result.append("GORETYPE_HALF_BODY_GIBS_LOWER")
    return result


def _spawn_entities(parent, original, gibs):
    table = parent.ensure("spawnEntities")
    table.set("num", str(len(original)))
    for i, src in enumerate(original):
        row = table.ensure(f"item[{i}]")
        row.set("autoSpawn", "true")
        row.set("spawnedEntityImpulseBehavior", '"SPAWNED_IMPULSE_WITH_DAMAGE"')
        row.set("fxTagJoint", json.dumps(src.get("fxTagJoint", "")))
        row.set("directionScale", "1")
        row.set("falloff", "0.1")
        row.set("entityDef", json.dumps(gibs[src["entityDef"]]["target"]))
        row.set("aliasRef", '"ragdoll"')


def wound_graph(group_name):
    graph = Node("", children=[])
    edit = graph.ensure("edit")
    edit.ensure("object")
    edit.ensure("layersConfigs").ensure("Gore_Body")
    group = edit.ensure("subGraphs").ensure("subGraph")
    obj = group.ensure("object")
    obj.set("className", '"idDeclGoreSubGraph"')
    core = obj.ensure("object")
    core.set("name", json.dumps(group_name))
    core.ensure("fullBodyGib").set("enable", "false")
    return graph, group.ensure("nodes"), group.ensure("links")


def wound_node(nodes, links, key, path, without_children):
    node = Node("node", children=[])
    nodes.children.append(node)
    obj = node.ensure("object")
    obj.set("className", '"idDeclGoreNode"')
    entry = obj.ensure("object")
    entry.set("name", json.dumps(key))
    entry.set("internalOnly", "false")
    entry.set("areaWoundDecl", json.dumps(path))
    entry.set("activateWithoutActiveChildren", str(without_children).lower())
    links.ensure(key)


def write_wounds(catalog, p, folder, model, skeleton, surfaces, audio, gibs, fragments, wound_damage=None, *, model_scale=1.0):
    if not p.wounds:
        return None, {}
    damage, hits = _groups(model, skeleton)
    source_mesh = unquote(model.scalar("edit", "model"))
    bounds = cut_bounds(catalog, p.gore["name"], source_mesh)
    graph, nodes, links = wound_graph("body")
    edit = graph.get("edit")
    ledger = {}
    fbg_names = []
    for source, wound in p.wounds.items():
        key = source.rsplit("/", 1)[-1]
        req = wound.get("damageRequirements", {})
        visual = wound.get("visuals", {})
        kits = [k for k in _values(visual.get("meshKits")) if surfaces.kits.get(k)]
        flags = wound.get("woundFlags", "").split()
        types = _types(wound)
        hit = req.get("woundHitGroup")
        threshold = req.get("damageRange", {})
        row = {"source": source, "mesh_kits": kits, "gore_types": types, "source_types": wound.get("woundType", "").split(),
               "hit_group": hit, "threshold": threshold,
               "flags": flags, "gib_entities": [s.get("entityDef") for s in _values(wound.get("spawning", {}).get("spawnEntities"))],
               "physical_pieces": [s.get("decl") for s in _values(wound.get("destructibles"))],
               "excluded_wounds": _values(wound.get("excludeWounds")), "source_fields": sorted(wound)}
        ledger[key] = row
        changes = {field: _values(wound[field]) for field in
                   ("hitTestGroupsToDisable", "hitTestGroupsToEnable", "hitTestGroupsToSwap") if field in wound}
        if changes:
            row["unsupported_hit_volume_changes"] = changes
        original = _values(wound.get("spawning", {}).get("spawnEntities"))
        destructibles = _values(wound.get("destructibles"))
        can_spawn = all(v.get("entityDef") in gibs for v in original) and bool(original or destructibles)
        if ("WOUND_FLAGS_FULLBODY_GIB" in flags and "requiredDamageDeclCollection" not in req and can_spawn
                and any(k == "GORETYPE_FULL_BODY_GIBS" or k.startswith("GORETYPE_FBG_")
                        for k in wound.get("woundType", "").split())):
            sub = Node("subGraph", children=[])
            edit.get("subGraphs").children.append(sub)
            wrapper = sub.ensure("object")
            wrapper.set("className", '"idDeclGoreSubGraph"')
            data = wrapper.ensure("object")
            data.set("name", json.dumps(key))
            full = data.ensure("fullBodyGib")
            full.set("enable", "true")
            full.set("chanceOfOccurrence", "1")
            full.set("hideRenderModel", visual.get("hideRenderModel", "false"))
            dr = full.ensure("damageRequirements")
            row["gore_types"] = ["GORETYPE_FULL_BODY_GIBS"]
            dr.set("woundType", json.dumps(" ".join(row["gore_types"])))
            from mounts.doom_dark_ages.darkages.chassis import scale_health
            min_dmg = float(threshold.get("minRange", 0))
            max_dmg = float(threshold.get("maxRange", -1))
            dr.set("minTotalDamageRequired", str(scale_health(min_dmg) if min_dmg > 0 else min_dmg))
            dr.set("maxTotalDamageRequired", str(scale_health(max_dmg) if max_dmg >= 0 else max_dmg))
            if original:
                _spawn_entities(full, original, gibs)
            row["breakables"] = [x["target"] for x in fragments.bind(full, destructibles)]
            if cue := wound.get("effects", {}).get("soundEvent"):
                if cue in audio.receipt.get("events", ()):
                    full.set("soundEvent", json.dumps("sounds/" + cue))
            sub.ensure("nodes")
            sub.ensure("links")
            fbg_names.append(key)
            _list(edit.get("object"), "genericFullBodyGibNames", fbg_names)
            row.update(status="full-body-gib", target=key, source_spawns=original,
                       source_frame_damage=req.get("frameDamageRequiredToGore", "0"))
            continue
        if not kits or not types or not hit or hit not in hits or not threshold or "requiredDamageDeclCollection" in req:
            row["status"] = "source-only"
            continue
        if "WOUND_FLAGS_NON_DAMAGE_TRIGGERED" in flags or "WOUND_FLAGS_FULLBODY_GIB" in flags:
            row["status"] = "source-only"
            continue
        joints, source_spheres = hits[hit]
        points = [[*sp["centre_m"], sp["radius_m"]] for sp in source_spheres]
        damage_names = [n for n, ls in damage.items() if set(joints) & set(ls)]
        if wound_damage:
            # A hit on the same moving sphere may now report its authored damage zone.
            extras = {zone for n in damage_names for zone in wound_damage.get(n, ())}
            damage_names.extend(sorted(extras.difference(damage_names)))
        if not damage_names or not points:
            row["status"] = "source-only"
            continue
        if float(threshold.get("maxRange", -1)) >= 0:
            row["status"] = "bounded-source-damage"
            continue
        if key in bounds and bounds[key][3] > 0:
            points = [bounds[key]]
            row["clip_source"] = "binaryGoreContainer"
        else:
            row["clip_source"] = "jointGroupCollection"
        decl = Node("", children=[])
        content = decl.ensure("edit")
        content.set("woundType", json.dumps(" ".join(types)))
        if "WOUND_FLAGS_ALLOW_WHEN_ALIVE" in flags:
            content.set("woundFlags", '"WOUND_FLAGS_ALLOW_WHEN_ALIVE"')
        if cue := wound.get("effects", {}).get("soundEvent"):
            if cue in audio.receipt.get("events", ()):
                content.set("soundToPlay", json.dumps("sounds/" + cue))
        if can_spawn:
            _spawn_entities(content.ensure("spawning"), original, gibs)
            row["source_spawns"] = original
        if debris := _values(wound.get("destructibles")):
            row["breakables"] = [x["target"] for x in fragments.bind(content.ensure("spawning"), debris)]
        cap = content.ensure("visuals")
        _list(cap, "meshKits", kits)
        spheres = cap.ensure("clippingSpheres")
        spheres.set("num", str(len(points)))
        for i, vals in enumerate(points):
            for axis, v in zip("xyzw", vals, strict=True):
                spheres.ensure(f"item[{i}]").set(axis, f"{metres_to_units(v) * model_scale:.7g}")
        requirements = content.ensure("damageRequirements")
        _list(requirements, "damageGroups", damage_names)
        from mounts.doom_dark_ages.darkages.chassis import scale_health
        requirements.set("totalDamageRequiredToGore", str(scale_health(float(threshold.get("minRange", 0)))))
        requirements.set("frameDamageRequiredToGore", str(scale_health(float(req.get("frameDamageRequiredToGore", 0)))))
        path = "decls/gorewounds/" + key
        file = folder / (path + ".decl")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(write(decl), encoding="utf-8")
        wound_node(nodes, links, key, path, "WOUND_FLAGS_ACTIVATE_WITHOUT_ACTIVE_CHILDREN" in flags)
        row.update(status="wound-geometry", target=path, damage_groups=damage_names)
        if disabled := changes.pop("hitTestGroupsToDisable", []):
            row["disable_hit_groups"] = disabled
            if not changes:
                row.pop("unsupported_hit_volume_changes", None)
        explicit = _values(visual.get("disableMeskKits"))
        explicit_names = {member for k in explicit for member in p.kits.get(2, {}).get(k, [k])}
        row["skin_hides"] = sorted({name for k in kits for name in surfaces.skin_hides.get(k, ())}
                                   | {part for n, parts in surfaces.skin_parts.items()
                                      if n in explicit_names or n.split("$")[0] in explicit_names for part in parts})
        row["skin_rims"] = {k: surfaces.skin_rims[k] for k in kits if k in surfaces.skin_rims}
        row["source_spheres"] = source_spheres
        row["target_spheres"] = []
        for x, y, z, r in points:
            centre = np.array([x, y, z])
            nearest = min(source_spheres, key=lambda s: np.linalg.norm(s["centre_m"] - centre))
            joint = nearest["joint"]
            matrix = np.asarray(skeleton.inverse_bind[skeleton.joint_names.index(joint)]).reshape(3, 4)
            row["target_spheres"].append({"joint": joint, "offset_m": (matrix @ [x, y, z, 1.0]).tolist(),
                "centre": [metres_to_units(v) * model_scale for v in centre], "radius_m": r * model_scale,
                "w": metres_to_units(r) * model_scale, "radius": metres_to_units(r) * model_scale + 5.0})
    if not nodes.children and not fbg_names:
        return None, ledger
    path = "decls/goregraph/body"
    file = folder / (path + ".decl")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(write(graph), encoding="utf-8")
    return path, ledger


def _face_ranges(indices):
    if isinstance(indices, range):
        return [[indices.start, indices.stop]]
    return [[int(group[0]), int(group[-1]) + 1] for group in np.split(indices, np.flatnonzero(np.diff(indices) != 1) + 1)]


def gore_expected(presentation, salt, skeleton, surfaces, wounds):
    from mounts.doom_dark_ages.darkages.chassis import scale_health
    rows = []
    for i, (key, audit) in enumerate(wounds.items()):
        wound = presentation.wounds[audit["source"]]
        req = wound.get("damageRequirements", {})
        alive = "WOUND_FLAGS_ALLOW_WHEN_ALIVE" in audit["flags"]
        target = audit.get("target") if audit["status"] == "wound-geometry" else None
        pieces = [{"decl": v.get("decl"), "tag": v.get("fxTagName", "")} for v in _values(wound.get("destructibles"))]
        rows.append({"index": i, "wound": key, "alive": alive, "flags": audit["flags"], "types": audit["gore_types"],
                     "source_types": audit["source_types"],
                     "threshold": scale_health(float(req["damageRange"]["minRange"])) if req.get("damageRange", {}).get("minRange") else None,
                     "hit_group": audit["hit_group"], "spheres": audit.get("target_spheres", []),
                     "source_spheres": audit.get("source_spheres", []), "shows": audit["mesh_kits"],
                     "hides": _values(wound.get("visuals", {}).get("disableMeskKits")), "pieces": pieces,
                     "excludes": audit["excluded_wounds"], "sound": wound.get("effects", {}).get("soundEvent"),
                     "skin_cut": audit.get("skin_hides", []), "context": wound.get("contextFlagsToSet", "").split(),
                     "pain": wound.get("requestedPainType"), "weapon": req.get("requiredWeaponType"),
                     "port": {"decl": f"mods/{salt}/{key}" if target else None, "hidden_meshes": audit.get("skin_hides", [])}})
    result = {"schema": "doomforge.gore.expected.v1", "demon": presentation.actor, "container": presentation.gore.get("name"),
            "entity_def": f"mods/{salt}/actor", "salt": salt.partition("/")[0], "joints": list(skeleton.joint_names),
            "surfaces": [s.name for s in surfaces], "living": [r["wound"] for r in rows if r["alive"]], "wounds": rows}
    if surfaces.draw_provenance:
        result["surface_sources"] = {
            name: [{"draw": source, "material": mat, "triangle_ranges": _face_ranges(faces)}
                   for (source, faces), mat in rows] for name, rows in surfaces.draw_provenance.items()}
    return result
