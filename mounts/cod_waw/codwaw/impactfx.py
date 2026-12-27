"""Convert the T4 bullet-surface dispatch, mark materials and global tracer."""

from dataclasses import replace
import csv
from functools import cache
from itertools import product
from pathlib import Path

import numpy as np
from PIL import Image

from mounts.cod_waw.codwaw.effects import _INCH, _array, _image_path, _is_distortion_material, _model, _particle, _particle_file, _shell, _sprite, _write
from mounts.cod_waw.codwaw.read.fx import weapon_effects
from mounts.cod_waw.codwaw.read.impact import SURFACES, bullet_impacts
from mounts.cod_waw.codwaw.read.iwi import parse_iwi
from mounts.cod_waw.codwaw.read.material import read_material
from mounts.sdk.core.decl.decltext import Node, quote, write
from mounts.sdk.doom2016.effects.materials import TAIL
from mounts.sdk.doom2016.image import decalatlas


# The target dispatches by material, including its own per-demon armor/flesh classes.
SURFACE_SLOTS = {
    "defaultEffect": "default", "metalEffect": "metal", "stoneEffect": "brick",
    "fleshEffect": "flesh_body_nonfatal", "woodEffect": "wood", "cardboardEffect": "paper",
    "liquidEffect": "water", "glassEffect": "glass", "plasticEffect": "plastic", "asphaltEffect": "asphalt",
    "dirtEffect": "dirt", "concreteEffect": "concrete", "foilageEffect": "foliage",
    "linoleumEffect": "plastic", "fabricEffect": "cloth", "rubberEffect": "rubber",
    "rockEffect": "rock", "steamPipeEffect": "metal", "waterPipeEffect": "metal",
    "armorEffect": "metal", "shieldEffect": "metal", "sludgeEffect": "mud", "bloodPoolEffect": "water",
    "mutantFleshEffect": "flesh_body_nonfatal", "thickPaddingEffect": "cushion",
    "ricketyMetal": "metal", "ricketyWood": "wood", "mancubusArmor": "metal",
    "mancubusFlesh": "flesh_body_nonfatal", "pinkyArmor": "metal", "pinkyFlesh": "flesh_body_nonfatal",
    "talismanArmor": "metal", "smmArmor": "metal", "smmFlesh": "flesh_body_nonfatal",
    "bloodReplacementEffect": "flesh_body_nonfatal", "forceFieldEffect": "default",
}


def impact_graph(weapon, zones):
    rows = bullet_impacts(zones, weapon.fields["impactType"])
    return rows, weapon_effects(zones, {n for row in rows.values() for n in row.values() if n})


@cache
def impact_sounds(roots, impact_class):
    names = set()
    for root in roots:
        for manifest in (Path(root) / "zone_source").glob("*.zone"):
            with manifest.open(encoding="utf-8-sig", newline="") as f:
                names.update(row[1] for row in csv.reader(f) if len(row) == 2 and row[0] == "sound")
    result = {}
    for event, prefix in (("normal", impact_class + "_"), ("exit", impact_class + "_exit_")):
        result[event] = {}
        for surface in SURFACES:
            alias = prefix + ("flesh" if surface.startswith("flesh_") else surface)
            result[event][surface] = alias if alias in names else None
    return result


def model_projection(roots, name):
    model = _model(roots, name)
    mats = {s.material for s in model.surfaces}
    if len(mats) == 1:
        mat = next(iter(mats))
        if "projected_decal" in read_material(roots, mat)["techniqueSet"]:
            return mat, float(np.ptp(model.positions, axis=0).max())
    return None


def _decal(roots, iwd, folder, name):
    # MC and WC select model and world passes separately in T4. Identical bound image
    # sets produce one mark here, since the 2016 projector has one material per mark.
    data = read_material(roots, name)
    maps = {t["name"]: t["image"] for t in data["textures"] if "name" in t}
    ref = "materials/weapon_marks/" + _image_path(maps["colorMap"])
    if (folder / (ref + ".decl")).is_file():
        return ref
    def source(key):
        return parse_iwi(iwd.read("images/" + maps[key] + ".iwi")).rgba()
    albedo = source("colorMap").convert("RGBA")
    lines = []
    for key, slot in (("colorMap", "decaldiffusemap"), ("normalMap", "decalbumpmap"),
                      ("specularMap", "decalspecularmap")):
        if key not in maps or maps[key] == "$identitynormalmap":
            continue
        bitmap = albedo if key == "colorMap" else source(key).convert("RGBA")
        if key == "normalMap":
            # T4 DXT5nm writes tangent X in A and Y in G. The target atlas stores
            # tangent XYZ in RGB with a separate opacity mask in A.
            xy = np.asarray(bitmap, dtype=np.float32)[..., [3, 1]] / 127.5 - 1
            z = np.sqrt(np.maximum(0, 1 - np.square(xy).sum(axis=2, keepdims=True)))
            xyz = np.concatenate((xy, z), axis=2)
            xyz /= np.maximum(np.linalg.norm(xyz, axis=2, keepdims=True), 1e-8)
            bitmap = Image.fromarray(np.rint((xyz + 1) * 127.5).astype(np.uint8)).convert("RGBA")
            bitmap.putalpha(albedo.getchannel("A").resize(bitmap.size, Image.Resampling.BILINEAR))
        stem = "weapon_marks/" + _image_path(maps["colorMap"]) + "_" + slot
        body = decalatlas.cook(bitmap)
        _write(folder, "atlases/decals/" + stem + ".bimage", body)
        # SnapMap+'s image-need resolver also requires the ordinary image request.
        _write(folder, "images/" + stem + ".bimage", body)
        lines.append(f'{slot}\t"images/{stem}.tga"')
    _write(folder, ref + ".decl", "{\n" + "\n".join(lines) + "\n" + TAIL + "}\n")
    return ref


def _table(folder, ref, slots):
    from mounts.cod_waw.codwaw.effects import _node
    # Keep game-owned fire/steam hazard behavior through the stock parent.
    _write(folder, ref + ".decl", write(Node("", children=[Node("inherit", quote("default")), _node("edit", slots)])))


def hide_first_person_tracers(world_chance, first_person_chance):
    """The measured T4 single-player profile has separate owner and world draws."""
    return world_chance == .2 and first_person_chance == 0


def _contact_particle(stage, material, geometry, tint, radius):
    # The projectile's hit position is also its decal projection point.
    # Start every immediate child there, then let its velocity move it.
    stage = replace(stage, origin=(0.,) * len(stage.origin))
    return _particle(stage, material, geometry, tint=tint, model_radius=radius)


def write_impacts(roots, weapon, folder, salt, zones, iwd, materials, sound_map, *, suppress_particles=False):
    rows, graph = impact_graph(weapon, zones)
    folder = Path(folder)
    roots = tuple(roots)
    @cache
    def sprite(name):
        return _sprite(roots, iwd, folder, name)
    @cache
    def model(name):
        return _shell(roots, folder, salt, name, materials)
    @cache
    def decal(name):
        return _decal(roots, iwd, folder, name)
    @cache
    def projected(name):
        return model_projection(roots, name)

    def flatten(name, delay=0, chain=()):
        if name in chain:
            raise ValueError(f"Recursive impact FX runner at {name}")
        for s in graph[name].stages:
            if s.group == "emission":
                continue   # T4 copies distance-triggered child elements into the parent's compiled FX.
            s = replace(s, delay=(s.delay[0] + delay, s.delay[1]))
            if s.kind == "runner":
                yield from flatten(s.asset, s.delay[0], (*chain, name))
            else:
                yield s

    converted, conditions = {}, []
    for name, effect in graph.items():
        for i, stage in enumerate(effect.stages):
            if stage.impact or stage.death or stage.emitted or stage.group == "emission":
                conditions.append({"effect": name, "stage": i, "group": stage.group, "impact": stage.impact,
                                   "death": stage.death, "emitted": stage.emitted})
        visuals, marks, sizes = [], [], []
        duration = 0
        for s in flatten(name):
            if s.kind == "decal":
                marks.extend(decal(a) for a in s.assets)
                sizes.append((s.visual[0][6] + .5 * s.visual[0][15]) * 2 * _INCH)
                continue
            choices = []
            for a in s.assets or (None,):
                tint = (1., 1., 1.)
                radius = 0.
                if s.kind == "model":
                    project = projected(a)
                    if project:
                        marks.append(decal(project[0]))
                        sizes.append(project[1] * (s.visual[0][8] + .5 * s.visual[0][17]) * _INCH)
                        continue
                    geometry, mat, radius = model(a)
                elif s.kind in ("light", "spotlight"):
                    geometry, mat = None, "lights/defaultpointlight"
                elif s.kind in ("billboard", "tail", "line", "cloud", "oriented", "trail"):
                    if not a or _is_distortion_material(roots, a):
                        continue
                    geometry = None
                    material = sprite(a)
                    mat, tint = material.ref, material.tint
                elif s.kind == "sound":
                    continue
                else:
                    continue
                choices.append(_contact_particle(s, mat, geometry, tint, radius))
            if choices:
                visuals.append(choices)
                after = (s.spawn[1] - 1) * s.spawn[0] if s.group == "loop" and s.spawn[1] != 0x7fffffff else 0
                duration = max(duration, sum(s.delay) + sum(s.life) + after)
        particles = []
        # particleImpact picks one decl. Each decl contains all independent stages;
        # enumerate choices only where a source stage itself picks among alternatives.
        # Cap combinatorial product explosion on complex multi-variant explosions.
        capped = [c[:2] for c in visuals] if len(visuals) > 4 else visuals
        for i, stages in enumerate(product(*capped) if capped else ()):
            if i >= 8:
                break
            ref = f"particles/weapon_hits/{name}_{i}"
            _particle_file(folder, ref, stages, max(50, duration))
            particles.append(ref)
        slot = {"particleImpact": _array(particles), "decalMaterial": _array(list(dict.fromkeys(marks)))}
        if sizes:
            slot["decalSize"] = sum(sizes) / len(sizes)
        converted[name] = slot

    references = {}
    impact_type = weapon.fields.get("impactType") or "none"
    sounds = impact_sounds(roots, impact_type)
    for event, mapping in rows.items():
        slots = {}
        for target, surface in SURFACE_SLOTS.items():
            fx = mapping[surface]
            slot = converted[fx] if fx and fx in converted else {"particleImpact": _array([]), "decalMaterial": _array([])}
            if suppress_particles:
                slot = {**slot, "particleImpact": _array([])}
            alias = sounds[event][surface]
            slots[target] = {**slot, "sndImpact": sound_map[alias] if alias and alias in sound_map else None, "sndImpact_local": None}
        suffix = "_decals" if suppress_particles else ""
        ref = f"decls/projectileimpacteffect/weapon_hits/{impact_type}_{event}{suffix}"
        _table(folder, ref, slots)
        references[event] = ref

    world_chance = .2
    first_person_chance = 0.
    tracer = _sprite(roots, iwd, folder, "gfx_tracer", tracer=True).ref
    tracer_info = {"tracerMtr": tracer, "tracerMtrFriendly": tracer, "tracerMtrQuad": tracer,
                   "tracers": 5, "doRandomTracers": True, "randomTracerType": "TRACERRANDOM_ASGROUP",
                   "tracerSpeed": 7500 * _INCH,
                   "tracerHeight": 4 * _INCH, "tracerLength": 160 * _INCH, "ribbonDecls": _array([])}
    fields = {"impactEffectTable": references["normal"], "impactEffectTableQuad": references["normal"],
              "ribbonEffect": False, "tracerInfo": tracer_info}
    coverage = {"impact_table": references["normal"], "impact_tables": references, "surface_slots": SURFACE_SLOTS,
                "source_impact_rows": rows, "source_impact_sounds": sounds, "impact_assets": converted,
                "conditional_stages": conditions,
                "tracer": {"material": tracer, "source_chance": world_chance,
                           "source_first_person_dvar": first_person_chance,
                           "hide_first_person": hide_first_person_tracers(world_chance, first_person_chance),
                           "target_world_draws_per_32768": 6554, "target_local_uses_world_chance": False,
                           "source_speed_inches_per_sec": 7500, "source_length_inches": 160, "source_width_inches": 4}}
    return fields, coverage
