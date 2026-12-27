"""Write supported Dark Ages particle stages and their projectile lifecycle bindings."""

from hashlib import sha256
import json
from math import ceil
from pathlib import PurePosixPath

import numpy as np
from PIL import Image

from mounts.sdk.core.decl.decltext import Node, quote, unquote, write
from mounts.doom_dark_ages.darkages import knot_ribbon, particle_births, particle_kinematics, particle_light, particle_ribbon, particle_stage, ribbon_path
from mounts.doom_dark_ages.darkages.particle_colour import rendering_stages
from mounts.doom_dark_ages.darkages.world_events import write_world_events
from mounts.doom_dark_ages.darkages.read.image import image_info, raw_mips, read_mip
from mounts.doom_dark_ages.darkages.read import pmodel
from mounts.doom_dark_ages.darkages.read.presentation import edit, items, leaves, stage_material, value
from mounts.sdk.doom2016.anim.vocab import enum_names
from mounts.sdk.doom2016.effects.materials import particle_base_lines, particle_program_lines
from mounts.sdk.doom2016.effects.particle_budget import split_over_budget
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.units import metres_to_units


def _store(folder, name, data):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf-8")


def _fixed(row, name, x):
    b = row.ensure(name)
    b.set("val0", f"{x:.8g}")
    b.set("val1", f"{x:.8g}")


def _range(row):
    base = float(row.scalar("baseValue", default="1")) if row else 1.
    low = high = base
    for modifier in items(row.get("modifiers") if row else None):
        kind, parms = unquote(modifier.scalar("className")), modifier.get("object")
        if kind == "idParticleScalarModifierVariance" and parms:
            v = float(parms.scalar("variance", default="0"))
            low, high = low * (1-v), high * (1+v)
        elif kind == "idParticleScalarModifierRandom":
            low *= float(parms.scalar("min", default="0")) if parms else 0.
            high *= float(parms.scalar("max", default="1")) if parms else 1.
    return low, high


def _timing(system, props):
    low, life = _range(props.get("lifeTime"))
    particle_life = system.ensure("particleLife")
    particle_life.set("val0", f"{max(0., low):.8g}")
    particle_life.set("val1", f"{max(0., life):.8g}")
    rate = float(props.scalar("cpuSpawnRate", "baseValue", default="1"))
    mode = unquote(props.scalar("spawnMode", default='"PSPAWN_MODE_RATE"'))
    emission = float(props.scalar("emissionTime", default="1"))
    dead = float(props.scalar("deadTime", default="0"))
    count = rate * emission if mode == "PSPAWN_MODE_RATE" else rate
    system.set("totalParticles", str(max(1, round(count))))
    system.set("cycles", props.scalar("cycles", default="0"))
    system.set("spawnBunching", "0" if mode == "PSPAWN_MODE_INSTANT" else "1")
    system.set("emissionTime", f"{emission:.8g}")
    for key in ("timeOffset", "curvature"):
        if scalar := props.scalar(key):
            system.set(key, scalar)


def _cycle_rows(row, source):
    system = row.get("systemProperties")
    life = float(system.scalar("particleLife", "val1"))
    cycle = float(system.scalar("emissionTime")) + float(source.scalar("deadTime", default="0"))
    if cycle <= 0:
        yield row
        return
    count = int(system.scalar("cycles"))
    # A target stage reuses its particles after their longest life. Interleave overlapping source cycles.
    phases = max(1, ceil(round(life / cycle, 7)))
    if count > 0:
        phases = min(phases, count)
    offset = float(system.scalar("timeOffset", default="0"))
    for phase in range(phases):
        current = row.copy() if phases > 1 else row
        slot = current.get("systemProperties")
        if phase:
            slot.set("timeOffset", f"{offset + phase * cycle:.8g}")
        if count:
            slot.set("cycles", str((count - 1 - phase) // phases + 1))
        if (rest := phases*cycle - life) > 0:
            _fixed(slot, "deadTime", rest)
        yield current


def _hold_single_particle(stage, row, window):
    """Keep a fixed emitter-space particle alive for its owning action."""
    props = stage.get("systemProperties")
    if not window or props.scalar("immortal") != "true" or props.scalar("space") != '"PSPACE_TYPE_EMITTER_SPACE"':
        return False
    if props.scalar("expireAtEndOfCycle") == "true" or props.scalar("spawnMode") not in (
            None, '"PSPAWN_MODE_RATE"', '"PSPAWN_MODE_INSTANT"', '"PSPAWN_MODE_AMOUNT"'):
        return False
    count = float(props.scalar("cpuSpawnRate", "baseValue", default="0"))
    if props.scalar("spawnMode") in (None, '"PSPAWN_MODE_RATE"'):
        count *= float(props.scalar("emissionTime", default="1"))
    if count != 1 or float(props.scalar("emissionVariance", default="0")):
        return False
    # A longer native lifetime is exact only when source properties do not use normalized age.
    fixed = {"geometryBoundsFactor", "estSpawnBounds", "systemProperties", "rendering", "emissive",
             "offsets", "pivot", "color", "rotation", "rotation2", "size", "texture"}
    if (any(part.key not in fixed for part in stage.children) or stage.find("color", "color", "colorGradient")
            or any("modifiers" in path for path, _ in leaves(stage))
            or any(float(stage.scalar(kind, "rotationSpeed", "baseValue", default="0")) for kind in ("rotation", "rotation2"))
            or stage.get("texture") and stage.find("texture", "animation") and
            stage.scalar("texture", "animation", "type") != '"PANIM_TYPE_CYLE_RATE"'):
        return False
    span = window - float(props.scalar("timeOffset", default="0"))
    if span <= 0:
        return False
    system = row.get("systemProperties")
    system.set("cycles", "1")
    system.set("spawnBunching", "0")
    _fixed(system, "particleLife", span)
    return True


def _source_image(catalog, path, fmt=""):
    path = path.casefold()
    prefixes = (path + "$",) if PurePosixPath(path).suffix else (path + "$", path + ".tga$")
    choices = [a for (k, n), a in catalog.assets.items() if k == "image" and n.startswith(prefixes)
               and "mtlkind=particle" in n.split("$")[1:]]
    matches = [a for a in choices if fmt and fmt in a.entry.name.casefold().split("$")[1:]]
    return matches[0] if len(matches) == 1 else choices[0] if len(choices) == 1 else None


def write_colour_ramp(folder, gradient):
    pixels = particle_stage.colour_ramp(gradient).reshape(64, 4)
    stem = "images/presentation/ramp_" + sha256(pixels.tobytes()).hexdigest()[:16]
    dest = folder / (stem + ".bimage")
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(bimage.serialize(bimage.cook(pixels, 8, 8, fmt=bimage.FMT_RGBA8, min_dim=8)))
    return stem + ".tga"


def _texture_map(catalog, parms, folder, ribbon=False, liquid=False, raw=False, slot="particletexturemap"):
    path = unquote(parms.scalar(slot, "filePath", default=""))
    fmt = unquote(parms.scalar(slot, "options", "format", default="")).casefold().removeprefix("fmt_")
    image = _source_image(catalog, path, fmt)
    if image is None:
        return None
    suffix = "_" + sha256(image.entry.name.encode()).hexdigest()[:8]
    _, mounted, fmt = image_info(catalog, image)
    if not ribbon and fmt == 11:
        suffix += "_bc3"
    if raw and fmt == 23:
        suffix += "_bc7"
    name = "presentation/" + path.removesuffix(".tga") + suffix + ("_ribbon" if ribbon else "_liquid" if liquid else "")
    image_out = folder / ("images/" + name + ".bimage")
    if not image_out.is_file():
        image_out.parent.mkdir(parents=True, exist_ok=True)
        if liquid and fmt != 25:
            return None
        if not ribbon and (fmt in (11, 25) or raw and fmt == 23):
            # Both samplers read these unorm blocks directly.
            cooked = bimage.Bimage(width=mounted[0], height=mounted[1], fmt_block=bytes([fmt,0,0,0,5,0,0,0,0,0]))
            for _, size, data in raw_mips(catalog, image, max(mounted)):
                cooked.mips.append(bimage.BimageMip(len(cooked.mips), 0, *size, data))
                if max(size) <= 4:
                    break
            image_out.write_bytes(bimage.serialize(cooked))
            return "images/" + name + ".tga"
        source = read_mip(catalog, image, max(mounted)).convert("RGBA")
        if ribbon:
            # The source particle texture stores luminance and opacity in red and green.
            lum, alpha = source.getchannel("R"), source.getchannel("G")
            source = Image.merge("RGBA", (lum, lum, lum, alpha))
        cooked = bimage.cook(list(source.get_flattened_data()), *source.size)
        image_out.write_bytes(bimage.serialize(cooked))
    return "images/" + name + ".tga"


def _texture(catalog, material, stage, folder, peak, limits, texture=None, coverage=None):
    decl = edit(catalog, "material2", material)
    parms = decl.get("Parms")
    distortion = unquote(decl.scalar("Passes", "MATERIALPASS_DISTORTION", "prog", default="")).casefold()
    blend = unquote(decl.scalar("Passes", "MATERIALPASS_BLEND", "prog", default="")).casefold()
    if parms is None or (blend != "uberparticles" and distortion != "gpuparticlerenderdistortion"):
        return None
    liquid = stage.scalar("rendering", "mode") == '"PRENDER_MODE_LIQUID"'
    image = texture[0] if texture else _texture_map(catalog, parms, folder, liquid=liquid)
    if image is None:
        return None
    dims = parms.get("texanimdims")
    grid = tuple(float(dims.scalar(k, default="0")) for k in "xy") if dims else None
    if anim := stage.find("texture", "animation"):
        grid = tuple(float(anim.scalar(k, default="1")) for k in ("numColumns", "numRows"))
    if texture:
        grid = texture[1]
    mode = {"PRENDER_MODE_UNLIT": 0, "PRENDER_MODE_LIT": 1, "PRENDER_MODE_EXPLOSION": 4}.get(
        unquote(stage.scalar("rendering", "mode", default='"PRENDER_MODE_UNLIT"')))
    colourramp = None
    erosion = particle_stage.green_erosion(stage)
    if gradient := stage.find("color", "colorGradient"):
        if mode == 0 and not liquid and distortion != "gpuparticlerenderdistortion":
            try:
                colourramp = write_colour_ramp(folder, gradient)
            except ValueError as exc:
                limits["color.colorGradient"] = str(exc)
        else:
            limits["color.colorGradient"] = "texture colour gradient requires unlit sprite shading"
    if distortion == "gpuparticlerenderdistortion":
        strength = float(stage.scalar("rendering", "intensity", default="1"))
        lines = ["type\tdistortion", f"strength\t{strength:.9g}", *particle_base_lines(image, grid)]
    elif liquid:
        lines = ["stageprogram\tliquidhighq", "constantspec\t0.17", "constantsmoothness\t0.97",
                 *particle_base_lines(image, grid)]
    elif mode is None:
        return None
    else:
        def distance(field):
            return metres_to_units(float(stage.scalar("rendering", field, default="0")))
        glow = float(stage.scalar("rendering", "emissiveMultiplier", default="1"))
        soft_distance = particle_stage.soft_distance(stage)
        lines = particle_program_lines(image, mode, glow*peak if mode == 0 else glow, 0,
            distance("depthOffsetScale"), distance("nearFadeBeginDistance"), distance("nearFadeEndDistance"),
            soft_distance, (1, 1, 1), (1, 1, 1), None, grid,
            lit_scale=peak if mode == 1 else 1., erosion=erosion, colourramp=colourramp,
            colourrampspace="srgb" if colourramp else "linear")
        if soft_distance == 0:
            # An explicit zero selects the source's hard intersection in the world-distance shader.
            lines.append("softdistance\t0")
        if coverage is not None:
            lines.append(f"coverage\t{{ {coverage:.9g}, {float(stage.scalar('rendering', 'alphaFade', default='1')):.9g} }}")
        view_angle_fade = float(stage.scalar("rendering", "viewAngleFade", default="1"))
        if 0. <= view_angle_fade < 1.:
            lines.append(f"viewanglefade\t{view_angle_fade:.9g}")
    text = "{\n" + "\n".join(lines) + "\n}\n"
    target = "materials/presentation/" + material + "_" + sha256(text.encode()).hexdigest()[:8]
    _store(folder, target + ".decl", text)
    return target


def _bounds(out, source):
    if source is None:
        return
    for i in range(2):
        corner = source.get(f"b[{i}]")
        if corner:
            target = out.ensure("bounds").ensure("b").ensure(f"b[{i}]")
            for axis in "xyz":
                target.set(axis, str(metres_to_units(float(corner.scalar(axis, default="0")))))


def _include_screen_spawn_bounds(system, stages):
    """Include the translated screen-sprite spawn volume in the native system cull box."""
    for stage in items(stages):
        if stage.scalar("texAnimationGPU", "startFrame") != "-32767":
            continue
        for index, combine in enumerate((min, max)):
            corner = stage.find("bounds", "b", f"b[{index}]")
            if corner is None:
                continue
            destination = system.ensure("bounds").ensure("b").ensure(f"b[{index}]")
            for axis in "xyz":
                value = corner.scalar(axis)
                if value is None:
                    continue
                previous = destination.scalar(axis)
                if previous is None or combine(float(previous), float(value)) != float(previous):
                    destination.set(axis, value)


def _stage(catalog, stage, name, folder, tables, scalars, *, texture=None, opaque_art=None):
    props = stage.get("systemProperties")
    if props is None:
        return None, "no stage system properties"
    mat = stage_material(stage)
    if not opaque_art and (not mat or not catalog.find("material2", mat)):
        return None, "no surface material"
    static = unquote(props.scalar("staticData", default=""))
    mesh = opaque_art["mesh"] if opaque_art else None
    if not mesh and static and static != "NULL":
        asset = catalog.find("staticParticleModel", static)
        if not asset or asset.entry.resource_version != 4:
            return None, "missing or unsupported static particle mesh"
        stem = str(PurePosixPath(static).with_suffix(""))
        if len(f"generated/mods/12345678/{stem}.pmodel") > 80:
            stem = "particle/" + sha256(static.encode()).hexdigest()[:16]
        mesh = "meshes/" + stem
        path = folder / (mesh + ".pmodel")
        if not path.is_file():
            try:
                data, _ = pmodel.cook(catalog.body(asset))
            except pmodel.StaticModelError as exc:
                return None, str(exc)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    out = Node("", children=[])
    out.set("stageName", json.dumps(name))
    _bounds(out, stage.find("estSpawnBounds", "b"))
    system = out.ensure("systemProperties")
    if stage.scalar("rendering", "gunParticle") == "true":
        # Shipped first-person bite, mouth and screen particles use the near render depth range.
        system.set("drawNear", "true")
    if mesh:
        system.set("staticData", json.dumps(mesh + ".lwo"))
        anim = stage.find("texture", "animation")
        if anim and any(int(anim.scalar(k, default="1")) > 1 for k in ("numColumns", "numRows")):
            # The product uses the game's quad frame selection for animated mesh UVs.
            out.ensure("texAnimationGPU").set("startFrame", "-32768")
            out.ensure("texAnimation").set("useFrameBlending", anim.scalar("useFrameBlending", default="true"))
    _timing(system, props)
    unlit = stage.scalar("rendering", "mode") == '"PRENDER_MODE_UNLIT"'
    peak, coverage, limits = particle_stage.attributes(stage, out, mesh, tables, folder, scalars, catalog, unlit=unlit)
    opaque = unquote(props.scalar("opaqueMesh", default='""'))
    if not opaque_art and opaque not in ("", "NULL"):
        limits["opaqueMesh"] = {"mesh": opaque, "material_override": unquote(props.scalar("opaqueMaterialOverride")),
                                "target": "source particle material", "material": mat}
    target = opaque_art["material"] if opaque_art else _texture(
        catalog, mat, stage, folder, peak, limits, texture, coverage if unlit else None)
    if not target:
        return None, "material requires a separate shader or image adapter"
    system.set("material", json.dumps(target))
    particle_kinematics.apply(stage, out, mesh, scalars, limits)
    if stage.scalar("rendering", "mode") == '"PRENDER_MODE_LIQUID"':
        if absorption := stage.find("rendering", "absorptionColor"):
            limits["rendering.absorptionColor"] = value(absorption)
    return out, limits


def _conditions(row, active, *, set_transform=True):
    if active:
        names = ("FX_PROJECTILE_LAUNCH",)
        ends = ("FX_PROJECTILE_EXPLODE", "FX_PROJECTILE_STOP")
        row.set("looping", "true")
    else:
        names, ends = ("FX_PROJECTILE_EXPLODE",), ()
    for field, vals in (("startCondition", names), ("stopCondition", ends)):
        block = row.ensure(field)
        block.set("num", str(len(vals)))
        for i, v in enumerate(vals):
            block.set(f"item[{i}]", json.dumps(v))
    if set_transform:
        row.set("originType", '"FX_ORG_TRACK_POS"' if active else '"FX_ORG_START_POS"')
        row.set("rotationType", '"FX_ROT_TRACK_AXIS"' if active else '"FX_ROT_START_AXIS"')


def _fx_delay(row, stage):
    delay = stage.scalar("systemProperties", "timeOffset")
    if delay and float(delay) != 0:
        for axis in "xy":
            row.ensure("delay").set(axis, delay)


def _ribbon_stage(catalog, folder, name, stage, active, scale, scalars, curves, posed_points, width_ramp, tint, owner_timing,
                  target_tags=None):
    props = stage.get("systemProperties")
    ribbon = stage.get("ribbon")
    path_spec = ribbon_path.emitter_target(stage) if target_tags else None
    if spline := stage.get("parmSplinePath"):
        path_spec = ribbon_path.recipe(catalog, stage, curves or {}, scalars, scale)
        if not path_spec:
            names = [unquote(c.scalar("curve", "name", default='""')) for c in items(spline.get("curves"))]
            return None, {"status": "source-only", "reason": "missing or unsupported animated curve", "curves": names}
    if stage.get("velocitySphere"):
        if not posed_points:
            return None, {"status": "source-only", "reason": "moving knots require an active pose-bound graph action"}
        try:
            path_spec = knot_ribbon.recipe(stage, scale)
        except ValueError as exc:
            return None, {"status": "source-only", "reason": str(exc)}
    linked = knot_ribbon.linked_duration(stage)
    if not path_spec and (ribbon.scalar("activationMode") == '"PRIBBON_KNOT_ACTIVATION_INSTANT"' or ribbon.get("ribbonLength") and not linked):
        return None, {"status": "source-only", "reason": "source creates a spatial path at once; the target samples a moving tag"}
    mat = stage_material(stage)
    material = edit(catalog, "material2", mat) if catalog.find("material2", mat) else None
    if not material or not material.get("Parms"):
        return None, {"status": "source-only", "reason": "ribbon has no material parameters"}
    blend = unquote(material.scalar("Passes", "MATERIALPASS_BLEND", "prog", default='""')).lower()
    distortion = unquote(material.scalar("Passes", "MATERIALPASS_DISTORTION", "prog", default='""')).lower()
    if blend != "uberparticles" and distortion != "gpuparticlerenderdistortion":
        return None, {"status": "source-only", "reason": "ribbon uses an unsupported material program"}
    warp = distortion == "gpuparticlerenderdistortion"
    moving_knots = path_spec and path_spec.get("kind") == "particle_knots"
    if path_spec and not warp:
        image = knot_ribbon.texture(catalog, material.get("Parms"), stage, folder)
    else:
        image = _texture_map(catalog, material.get("Parms"), folder, ribbon=not warp)
    if not image:
        return None, {"status": "source-only", "reason": "ribbon image binding is missing or ambiguous"}
    decl, text, limits = particle_ribbon.convert(stage, image, scale, warp, scalars, linked=linked, tint=tint)
    mode = unquote(ribbon.scalar("activationMode", default='"PRIBBON_KNOT_ACTIVATION_DELAYED"'))
    owner_window = None
    if not path_spec and mode == "PRIBBON_KNOT_ACTIVATION_DELAYED" and ribbon.scalar("revealMode") == '"PRIBBON_REVEAL_MODE_DURATION"':
        from mounts.sdk.doom2016.effects.ribbons import trail_sampling
        knots = int(ribbon.scalar("numKnots", default="1"))
        reveal = float(ribbon.scalar("maxRevealDuration", default="0"))
        subdivisions = int(ribbon.scalar("subDivisions", default="1")) if ribbon.scalar("catmullRomSmoothing") == "true" else 1
        if knots > 1 and reveal > 0:
            if owner_timing:
                hold, fade, easing = owner_timing
                hold -= float(props.scalar("timeOffset", default="0"))
                if hold >= 0 and hold + fade > 0:
                    owner_window = (hold * 1000, (hold + fade) * 1000)
            decl.get("edit").children.extend(trail_sampling("reveal", reveal * 1000, knots, max(1, subdivisions),
                                                           owner_window if not warp else None,
                                                           owner_timing[2] if owner_timing else None))
            limits["knot_sampling"] = {"knots": knots, "reveal_seconds": reveal, "subdivisions": max(1, subdivisions)}
            if owner_window:
                limits["knot_sampling"]["owner_fade_ms"] = list(owner_window)
                if easing and easing != "EASE_OUT_QUAD":
                    limits["owner_fade_easing"] = {"source": easing, "target": "linear"}
                if warp:
                    limits["distortion_owner_alpha"] = "the host distortion shader couples opacity to width"
                else:
                    # The mask reads owner opacity on X and the existing knot age on Y.
                    text = text.removesuffix("}\n") + "lengthfade\t{ 1, 0 }\n}\n"
    if linked:
        limits["linked_cycles"] = {"knots_per_second": float(ribbon.scalar("knotsPerSecond", default="2")),
                                   "target_sampling": "native moving emitter updates"}
    if path_spec:
        # Every redraw creates new nodes. The source effect clock supplies their visible colour and fade.
        decl.get("edit").set("textureTangentStretch", "true")
        drop = {"colour", "deathcolour", "lifefade"}
        if path_spec.get("kind") == "emitter_target":
            limits["emitter_target"] = {"geometry": "authored attachment endpoints and reveal on the host",
                                        "remaining": "Dark Ages ribbon noise, branching and per-strip variation"}
        if moving_knots:
            drop.add("color2")
        lines = [line for line in text.splitlines() if line.split("\t", 1)[0] not in drop]
        if moving_knots:
            alpha = float(stage.scalar("color", "opacity", "baseValue", default="1")) * tint[3]
            gain = path_spec["gain"]
            rgba = [gain*v for v in tint[:3]] + [alpha]
            lines[-1:-1] = ["color2\t{ " + ", ".join(f"{v:.8g}" for v in rgba) + " }"]
        else:
            lines[-1:-1] = ["colour\t{ 1, 1, 1, 1 }", "deathcolour\t{ 1, 1, 1, 1 }",
                            "lengthfade\t{ %g, %g }" % tuple(path_spec["taper"])]
        text = "\n".join(lines) + "\n"
        if moving_knots:
            limits["ribbonNoise"] = value(stage.get("ribbonNoise")) if stage.get("ribbonNoise") else {}
            limits["material"] = "original rotated RG image at peak erosion; per-knot width, erosion over age and age UV differ"
            limits["random"] = "independent emitter-space velocities with the source spherical distribution"
    mat_path = "materials/presentation/ribbon_" + sha256(text.encode()).hexdigest()[:16]
    _store(folder, mat_path + ".decl", text)
    decl.get("edit").set("material", json.dumps(mat_path))
    width = {}
    if (width_ramp and linked and not path_spec and active and scale > 0 and
            props.scalar("cycles") != "1" and not float(props.scalar("timeOffset", default="0"))):
        from mounts.sdk.doom2016.effects.ribbons import width_envelope
        start, end, first, last = width_ramp
        decl.get("edit").children.append(width_envelope(start, end, first / scale, last / scale))
        width["width_envelope"] = {"time_ms": [start, end], "absolute_scale": [first, last]}
    text = write(decl)
    path = "decls/ribbon/presentation/" + sha256(text.encode()).hexdigest()[:16]
    _store(folder, path + ".decl", text)
    if path_spec:
        emitter = "entities/presentation/ribbon_" + path.rsplit("/", 1)[-1]
        entity = Node("", children=[])
        entity.set("inherit", '"func/ribbonemitter"')
        entity.ensure("edit").set("declRibbon", json.dumps(path))
        entity.get("edit").set("startOff", "false")
        _store(folder, emitter + ".decl", write(entity))
        return None, {"status": "animated-ribbon", "declaration": path, "path": {**path_spec, "emitter": emitter},
                      "source_controls": limits}
    output = Node("", children=[])
    output.set("name", json.dumps(name))
    output.set("type", '"FX_RIBBON"')
    _conditions(output, active)
    _fx_delay(output, stage)
    if owner_window:
        # All knots are allocated together and continue revealing during the owner's fade.
        output.set("duration", str(owner_window[1] / 1000))
    elif not active or props.scalar("cycles") == "1":
        output.set("duration", props.scalar("emissionTime", default="1"))
    output.ensure("ribbonParms").set("declRibbon", json.dumps(path))
    return output, {"status": "native-ribbon", "declaration": path, "source_controls": limits, **width}


def _particle(catalog, folder, particle, active, scale, rows, *, continuous_only=False, scalars=None, curves=None, model_effects=False,
              model_basis=None, posed_points=False, width_ramp=None, instance_color=None, owner_timing=None, target_tags=None):
    first_row = len(rows)
    decl = edit(catalog, "particle", particle)
    source = rendering_stages(decl)
    children = {unquote(spawn.scalar("stage", default='""')) for st in source
                for spawn in items(st.find("spawnChildren", "spawns"))}
    result = Node("", children=[])
    table = result.ensure("edit").ensure("stages")
    count = 0
    report = []
    pending = []
    family_records = {}
    if continuous_only and decl.get("emitterCurves"):
        from mounts.doom_dark_ages.darkages import ambient_model_family
        family_rows, family_records = ambient_model_family.emit(catalog, folder, decl, source, particle, scale)
        rows.extend(family_rows)
    tables = []
    scalars = scalars or {}
    window = sum(owner_timing[:2]) if owner_timing and owner_timing[0] > 0 else 0
    held = False
    for inst in items(decl.get("instances")):
        name = unquote(inst.scalar("name", default='"stage"'))
        if unquote(inst.scalar("type", default="")) != "PARTICLE_STAGE_EMBEDDED":
            report.append({"stage": name, "status": "external stage"})
            continue
        i = int(inst.scalar("stageIndex", default="-1"))
        if not 0 <= i < len(source):
            raise ValueError(f"Invalid stage index on {particle}: {i}")
        st = source[i]
        if name in family_records:
            report.append(family_records[name])
            continue
        follower = None
        if continuous_only and st.get("ribbon"):
            from mounts.doom_dark_ages.darkages import ambient_families
            bound = ambient_families.bind(name, st, decl, source)
            if bound:
                st, follower = bound
        recurring = None
        if continuous_only and name in children and not follower:
            from mounts.doom_dark_ages.darkages import ambient_child_births
            family = ambient_child_births.bind(st, name, decl, source)
            if family:
                st, recurring = family
        if continuous_only and int(st.scalar("systemProperties", "cycles", default="0")) != 0:
            report.append({"stage": name, "status": "filtered", "reason": "finite emission cycles"})
            continue
        rate = st.find("systemProperties", "cpuSpawnRate")
        if (rate is None or not rate.get("modifiers") and float(rate.scalar("baseValue",default="0")) == 0
                and not any(float(q.scalar("baseValue",default="0")) > 0 for q in items(rate.get("baseQualities")))):
            if name in children or int(st.scalar("systemProperties","maxGpuSpawnedParticles",default="0")) > 0:
                record = {"stage":name, "status":"source-only", "reason":"GPU births require a source parent"}
                report.append(record)
                if name in children:
                    pending.append((name, st, record))
            else:
                report.append({"stage":name,"status":"source-inactive","reason":"zero CPU births and no parent spawn"})
            continue
        source_mesh = unquote(st.scalar("systemProperties", "opaqueMesh", default='""'))
        mesh_limit = None
        if continuous_only and source_mesh not in ("", "NULL"):
            from mounts.doom_dark_ages.darkages import opaque_particles
            try:
                if st.scalar("systemProperties", "immortal") == "true" and not st.get("parmCustomPath"):
                    models, record = opaque_particles.stationary(catalog, folder, name, st, scale)
                elif st.scalar("parmCustomPath", "type") == '"PPATH_HELIX"':
                    models, record = opaque_particles.emit(catalog, folder, particle, name, st, scale)
                else:
                    models = []
                    mesh_limit = "The mesh requires a moving particle simulation outside the emitter-local helix"
            except ValueError as exc:
                models = []
                mesh_limit = str(exc)
            if models:
                rows.extend(models)
                report.append(record)
                continue
            if not st.get("parmCustomPath") and not st.get("parmSplinePath"):
                from mounts.doom_dark_ages.darkages import ambient_mesh_particles
                try:
                    births, record = ambient_mesh_particles.emit(catalog, folder, particle, name, st, tables, scalars)
                except ValueError as exc:
                    mesh_limit = str(exc)
                else:
                    for birth in births:
                        birth.key = f"item[{count}]"
                        table.children.append(birth)
                        count += 1
                    report.append(record)
                    continue
        if (posed_points and st.scalar("systemProperties","staticData") and st.scalar("systemProperties","immortal") != "true"
                and st.scalar("size","mode") == '"PSIZE_MODE_3D"'
                and st.scalar("rendering","mode") == '"PRENDER_MODE_UNLIT"'
                and st.scalar("systemProperties","space") == '"PSPACE_TYPE_EMITTER_SPACE"'
                and st.scalar("systemProperties","alignment") == '"PALIGN_TYPE_EMITTER"'):
            from mounts.doom_dark_ages.darkages import spatial_model
            try:
                model = spatial_model.emit(catalog, folder, st, scale)
            except ValueError as exc:
                model = {"status":"source-only", "reason":str(exc)}
            report.append({"stage":name, **model})
            continue
        if model_effects and st.scalar("systemProperties", "staticData"):
            from mounts.doom_dark_ages.darkages.particle_model_art import world_model
            alternative = world_model(catalog, folder, particle, name, st, scale, scalars,
                                      active_projectile=active or (posed_points and st.scalar("systemProperties", "immortal") == "true"),
                                      model_basis=model_basis, owner_window=window)
            if alternative is not None:
                models, record = alternative
                for model in models:
                    _conditions(model, active, set_transform=False)
                rows.extend(models)
                report.append(record)
                continue
        if continuous_only and st.get("parmSplinePath") and st.get("ribbon"):
            from mounts.doom_dark_ages.darkages import ambient_spline_strip
            strip = ambient_spline_strip.emit(catalog, folder, decl, st, name, tables, scale, scalars)
            if strip:
                stages, evidence = strip
                for stage in stages:
                    stage.key = f"item[{count}]"
                    count += 1
                    table.children.append(stage)
                report.append(evidence)
                continue
        bound_target = target_tags and ribbon_path.emitter_target(st)
        if st.scalar("ribbon", "activationMode") == '"PRIBBON_KNOT_ACTIVATION_INSTANT"' and not st.get("parmSplinePath") and not bound_target:
            from mounts.doom_dark_ages.darkages import ambient_ribbon, instant_ribbon
            try:
                if continuous_only and ambient_ribbon.matches(st):
                    reference, record = ambient_ribbon.emit(catalog, folder, st, scale, scalars)
                    row = Node("", children=[])
                    row.set("name", quote(name))
                    row.set("type", '"FX_RIBBON"')
                    row.ensure("ribbonParms").set("declRibbon", quote(reference))
                    if record["world_aligned"]:
                        row.set("rotationType", '"FX_ROT_EXPLICIT_ANGLES"')
                    rows.append(row)
                    report.append({"stage": name, **record})
                    continue
                if (active or posed_points) and st.scalar("ribbon","orientationType")=='"PRIBBON_ORIENT_TYPE_RIBBON_TO_VIEWER"':
                    from mounts.doom_dark_ages.darkages import projectile_ribbon
                    try:
                        references, record=projectile_ribbon.emit(catalog,folder,st,scale)
                    except ValueError:
                        if st.scalar("systemProperties","immortal") == "true":
                            raise
                        references = []
                    for i, reference in enumerate(references):
                        row=Node("",children=[])
                        row.set("name",quote(name if not i else f"{name}_{i}"))
                        row.set("type",'"FX_RIBBON"')
                        row.ensure("ribbonParms").set("declRibbon",quote(reference))
                        if record["life"]:
                            row.set("duration",str(record["life"]))
                        _conditions(row,True)
                        if record["life"] or posed_points:
                            row.remove("looping")
                        rows.append(row)
                    if references:
                        report.append({"stage":name,**record})
                        continue
                if posed_points and st.scalar("ribbon","orientationType") in ('"PRIBBON_ORIENT_TYPE_RIBBON_TO_DIRECTION"','"PRIBBON_ORIENT_TYPE_EMITTER"'):
                    from mounts.doom_dark_ages.darkages import spatial_strip
                    report.append({"stage": name, **spatial_strip.emit(catalog, folder, st, scale)})
                    continue
                trail_rows, record = instant_ribbon.convert(catalog, folder, particle, name, st, tables, scalars)
            except ValueError as exc:
                report.append({"stage": name, "status": "source-only", "reason": str(exc)})
                continue
            for row in trail_rows:
                row.key = f"item[{count}]"
                count += 1
                table.children.append(row)
            report.append({"stage": name, "status": "native-particle", "target_stages": len(trail_rows),
                           "target_stage_names": [unquote(row.scalar("stageName")) for row in trail_rows], **record})
            continue
        # An independently moving particle leaves its own trail. A ribbon on
        # the stationary ambient entity would sample the same position forever.
        ribbon = st.get("ribbon")
        moving_trail = (continuous_only and ribbon and st.get("velocity")
                        and ribbon.scalar("activationMode") in
                        (None, '"PRIBBON_KNOT_ACTIVATION_DELAYED"', '"PRIBBON_KNOT_ACTIVATION_BREADCRUMBS"')
                        and ribbon.scalar("revealMode") == '"PRIBBON_REVEAL_MODE_DURATION"'
                        and float(ribbon.scalar("maxRevealDuration", default="0")) > 0
                        and int(ribbon.scalar("numKnots", default="1")) >= 2)
        # Linked cycles derive their knot count from their period. Other modes use numKnots directly.
        if (int(st.scalar("ribbon","numKnots",default="1")) > 1 or
                st.scalar("ribbon","activationMode") == '"PRIBBON_KNOT_ACTIVATION_LINK_CYCLES"') and not moving_trail:
            output, record = _ribbon_stage(catalog, folder, name, st, active, scale, scalars, curves, posed_points,
                                           width_ramp, instance_color if instance_color is not None else (1.,)*4, owner_timing, target_tags)
            if output:
                rows.append(output)
            report.append({"stage": name, **record})
            continue
        if st.scalar("light", "isLight") == "true":
            output = Node("", children=[])
            output.set("name", json.dumps(name))
            output.set("type", '"FX_LIGHT"')
            _conditions(output, active)
            _fx_delay(output, st)
            evidence = {"stage": name, "status": "native-light"}
            evidence["source_controls"] = particle_light.configure(catalog, st, scale, folder, output, evidence=evidence)
            rows.append(output)
            report.append(evidence)
            continue
        row, why = _stage(catalog, st, name, folder, tables, scalars)
        if row is None:
            record = {"stage": name, "status": "source-only", "reason": why}
            if source_mesh not in ("", "NULL"):
                record.update(source_mesh=source_mesh, source_material_override=unquote(
                    st.scalar("systemProperties", "opaqueMaterialOverride")),
                    source_modules=[child.key for child in st.children])
                if mesh_limit:
                    record["mesh_limit"] = mesh_limit
            report.append(record)
        else:
            if recurring:
                why["recurring_child"] = recurring
                if moving_trail:
                    from mounts.doom_dark_ages.darkages import ambient_families
                    ambient_families.trajectory(catalog, st, row, recurring, tables, folder)
            if mesh_limit:
                why["opaqueMesh"]["limit"] = mesh_limit
            if moving_trail:
                knots = int(ribbon.scalar("numKnots"))
                duration = float(ribbon.scalar("maxRevealDuration"))
                orientation = row.ensure("orientation")
                orientation.set("type", '"POR_TRAIL"')
                orientation.set("numTrails", str(knots - 2))
                orientation.set("segmentLength", f"{duration / (knots - 1):.9g}")
                if follower:
                    ambient_families.trajectory(catalog, st, row, follower, tables, folder)
                    why["follower"] = follower
                why["ribbon"] = {"target": "particle trail", "knots": knots, "seconds": duration,
                                 "source_geometry": value(ribbon)}
                if st.get("vortexGrid"):
                    why["vortexGrid"] = value(st.get("vortexGrid"))
            if _hold_single_particle(st, row, window):
                held = True
                why.pop("systemProperties.immortal", None)
            phases = Node("stages", children=list(_cycle_rows(row, st.get("systemProperties"))))
            for index, phase in enumerate(phases.children, count):
                phase.key = f"item[{index}]"
            split_over_budget(phases)
            for phase in phases.children:
                phase.key = f"item[{count}]"
                count += 1
                table.children.append(phase)
            report.append({"stage": name, "status": "native-particle", "target_stages": len(phases.children),
                           "target_stage_names": [unquote(phase.scalar("stageName")) for phase in phases.children],
                           "source_controls": why, "source_modules": [q.key for q in st.children]})
    if pending:
        def build(child, name):
            return _stage(catalog, child, name, folder, tables, scalars)
        particle_births.emit(source, items(decl.get("instances")), table, pending, build)
        count = len(table.children)
    if count:
        # The renderer culls the complete particle system before visiting its stages.
        _bounds(result.get("edit"), decl.find("estSpawnbounds", "b"))
        for record in report:
            if art := record.get("opaque_particle"):
                block = result.get("edit").ensure("bounds").ensure("b")
                for j, corner in enumerate(art["trajectory_bounds"]):
                    current = block.ensure(f"b[{j}]")
                    for ch, value_ in zip("xyz", corner):
                        prior = float(current.scalar(ch, default=str(value_)))
                        current.set(ch, f"{(min if j == 0 else max)(prior, value_):.9g}")
        if (duration := decl.scalar("maxSystemDuration")) is not None:
            if held and int(duration) > 0:
                duration = str(max(int(duration), ceil(window * 1000)))
            result.get("edit").set("maxSystemDuration", duration)
        if tables:
            decl_tables = result.get("edit").ensure("tableDecls")
            decl_tables.set("num", str(len(tables)))
            for i, item in enumerate(tables):
                decl_tables.set(f"item[{i}]", json.dumps(item))
        table.set("num", str(count))
        _include_screen_spawn_bounds(result.get("edit"), table)
        table.children.insert(0, table.remove("num"))
        path = "particles/presentation/" + particle
        if scalars:
            path += "_" + sha256(json.dumps(scalars, sort_keys=True).encode()).hexdigest()[:12]
        contents = write(result)
        if held:
            path = "particles/presentation/held_" + sha256(contents.encode()).hexdigest()[:16]
        _store(folder, path + ".decl", contents)
        for record in report:
            if record["status"] == "native-particle":
                record["target_particle"] = path
        output = Node("", children=[])
        output.set("name", json.dumps(particle))
        output.set("type", '"FX_PARTICLE"')
        _conditions(output, active)
        output.set("size", str(scale))
        output.ensure("particleParms").set("declPrt", json.dumps(path))
        rows.append(output)
    if instance_color is not None:
        for row in rows[first_row:]:
            if row.scalar("type") != '"FX_RIBBON"':
                color = row.ensure("color")
                for axis, gain in zip("xyzw", instance_color, strict=True):
                    color.set(axis, str(float(color.scalar(axis, default="1")) * gain))
    return report


def _angle_basis(angles):
    pitch, yaw, roll = np.radians(angles)
    cp, cy, cr = np.cos((pitch, yaw, roll))
    sp, sy, sr = np.sin((pitch, yaw, roll))
    return np.array([[cy*cp, cy*sp*sr-sy*cr, cy*sp*cr+sy*sr],
                     [sy*cp, sy*sp*sr+cy*cr, sy*sp*cr-cy*sr], [-sp, cp*sr, cp*cr]])


def _projectile_transform(row, action):
    angles = ("pitch", "yaw", "roll")
    parent = action["rotation"]
    basis = _angle_basis(parent)
    # Explicit-angle lights have world-aligned offsets; emitter-aligned stages inherit the projectile's frame.
    if row.scalar("rotationType") == '"FX_ROT_EXPLICIT_ANGLES"':
        if any(action["offset"]):
            return "cannot compose local projectile translation and world-aligned stage offset"
        return
    offset = np.array([float(row.scalar("offset", k, default="0")) for k in "xyz"])
    combined = basis @ offset + [metres_to_units(v) for v in action["offset"]]
    if any(offset) or any(combined):
        for axis, val in zip("xyz", combined):
            row.ensure("offset").set(axis, f"{val:.9g}")
        if row.scalar("type") != '"FX_MODEL"':
            row.set("localOffset", "true")
    # The model writer has already expressed its rotation tables in the projectile graph's basis.
    baked_rotation = row.scalar("type") == '"FX_MODEL"' and row.scalar("rotationType") == '"FX_ROT_EXPLICIT_TABLES_LOCAL"'
    if any(parent) and not baked_rotation:
        local = [float(row.scalar("rotOffsetAngles", k, default="0")) for k in angles]
        if any(local):
            r = basis @ _angle_basis(local)
            xy = np.hypot(r[0,0], r[1,0])
            y = np.arctan2(r[1,0],r[0,0]) if xy > 1e-7 else np.arctan2(-r[0,1],r[1,1])
            roll = np.arctan2(r[2,1],r[2,2]) if xy > 1e-7 else 0.
            parent = np.degrees((np.arctan2(-r[2,0],xy), y, roll))
        for key, angle in zip(angles, parent):
            row.ensure("rotOffsetAngles").set(key, f"{angle:.9g}")


def _width_ramp(action):
    curves = [u for u in action.get("updates", ()) if u.get("property") == "SCALE"]
    if len(curves) == 1:
        curve = curves[0]
        low, high = curve["input"]
        start, end = curve["output"]
        if 0 <= low < high <= 1 and min(start, end) >= 0 and curve["duration_ms"] > 0:
            return low * curve["duration_ms"], high * curve["duration_ms"], start, end


def _projectile_size(catalog, folder, actor, action, rows, stages, omitted):
    from mounts.doom_dark_ages.darkages.particle_model_art import _table

    curves = [u for u in action.get("updates", ()) if u.get("property") == "SCALE"]
    if not curves:
        return
    ref = unquote(actor.scalar("projectileDecl", default=""))
    projectile = edit(catalog, "projectile", ref) if ref and catalog.find("projectile", ref) else None
    life = float(projectile.scalar("notHitscanInfo", "grenadeInfo", "maxDetonationDelay", default="0")) if projectile else 0
    if action["phase"] != "travel" or len(curves) != 1 or life <= 0 or curves[0]["duration_ms"] <= 0:
        omitted.append({"node": action["node"], "reason": "size ramp has no finite projectile clock"})
        return
    curve = curves[0]
    span = curve["duration_ms"]
    low, high = curve["input"]
    start, end = curve["output"]
    times = sorted({0., life, *(t for t in (low * span, high * span, span) if 0 < t < life)})
    knots = [(t/life, float(np.interp(min(t/span, 1.), (low, high), (start, end)))) for t in times]
    for row in rows:
        ribbon = unquote(row.scalar("ribbonParms", "declRibbon", default='""'))
        if ribbon and any(s.get("declaration") == ribbon and s.get("width_envelope") for s in stages):
            row.remove("looping")
            row.set("duration", f"{life/1000.:.9g}")
            continue
        if (row.scalar("type") != '"FX_PARTICLE"' or row.get("sizeTable") or row.get("duration")
                or float(row.scalar("delay", "x", default="0")) != 0
                or float(row.scalar("delay", "y", default="0")) != 0):
            omitted.append({"node": curve["node"], "stage": unquote(row.scalar("name")),
                            "reason": "source system scale needs composition with this action's own transform"})
            continue
        # The source sets an absolute system scale. Keep the last value until detonation or collision.
        table = _table(folder, knots)
        row.remove("looping")
        row.set("size", "1")
        row.set("sizeTable", json.dumps(table))
        row.set("duration", f"{life/1000.:.9g}")
        curve.update(target_table=table, target_duration_ms=life, target_scale_floor=0.0001)


def ambient(catalog, folder, name, particles, scale, *, offset=(0., 0., 0.), angles=(0., 0., 0.)):
    """Write a looping effect shared by the editor preview and the placed object."""
    rows, inputs = [], []
    for particle in particles:
        start = len(rows)
        audit = _particle(catalog, folder, particle, False, scale, rows, continuous_only=True)
        if len(rows) == start:
            raise ValueError(f"{name}: no supported ambient stages for {particle}: {audit}")
        inputs.append({"particle": particle, "stages": audit})
    decl = Node("", children=[])
    table = decl.ensure("edit").ensure("editEvents")
    table.set("num", str(len(rows)))
    for i, row in enumerate(rows):
        row.key = f"item[{i}]"
        row.set("looping", "true")
        row.set("originType", '"FX_ORG_TRACK_POS"')
        if any(angles):
            problem = _projectile_transform(row, {"rotation": angles, "offset": (0., 0., 0.)})
            if problem:
                raise ValueError(f"Cannot orient ambient attachment {name}: {problem}")
            row.set("localOffset", "true")
        if any(offset):
            local = row.ensure("offset")
            for axis, amount in zip("xyz", offset, strict=True):
                value = float(local.scalar(axis, default="0")) + metres_to_units(amount * scale)
                local.set(axis, f"{value:.9g}")
        if row.scalar("rotationType") not in ('"FX_ROT_EXPLICIT_ANGLES"', '"FX_ROT_EXPLICIT_TABLES_LOCAL"'):
            row.set("rotationType", '"FX_ROT_TRACK_AXIS"')
        for field in ("startCondition", "stopCondition"):
            row.remove(field)
        start = row.ensure("startCondition")
        start.set("num", "1")
        start.set("item[0]", '"FX_NONE"')
        row.ensure("stopCondition").set("num", "0")
        table.children.append(row)
    _store(folder, f"effects/{name}.decl", write(decl))
    return inputs


def projectile_presentation(catalog, folder, source_entity_name, source_entity_effective_edit, target_entity_edit, *, salt=None, projectile_fx=None):
    """Translate the mounted projectile graph's launch and impact particle bindings."""
    from mounts.doom_dark_ages.darkages.impact_fx import _light
    from mounts.doom_dark_ages.darkages.read.projectilefx import actions
    from mounts.doom_dark_ages.darkages import legacy_fx, projectile_shake

    result, records, graphs, lights, shakes = [], [], [], [], []
    actor = source_entity_effective_edit
    if actor.get("edit"):
        actor = actor.get("edit")
    for entry in items(actor.get("logicFXList")):
        if not entry or entry.scalar("enabled", default="true") != "true":
            continue
        name = unquote(entry.scalar("decl", default=""))
        declared, omitted = actions(catalog, name, entry, actor=actor)
        graphs.append({"graph": name, "operations": declared, "untranslated": omitted})
        for action in declared:
            if "remap" in action or "render_parms" in action or "inactive" in action:
                continue
            active = action["phase"] == "travel"
            if not active and action["phase"] != "impact":
                omitted.append({"node": action["node"], "reason": "target projectile has no matching " + action["phase"] + " event"})
                continue
            if "shake" in action:
                if active:
                    omitted.append({"node": action["node"], "reason": "shake requires a one-shot trigger"})
                    continue
                try:
                    row, proof = projectile_shake.cook(catalog, folder, action["shake"])
                except ValueError as exc:
                    omitted.append({"node": action["node"], "reason": str(exc)})
                    continue
                _conditions(row, False)
                result.append(row)
                shakes.append({"graph": name, **proof})
                continue
            if "light" in action:
                row, proof = _light(catalog, {**action["light"], "duration": 0, "fade_out": 0})
                _conditions(row, active)
                row.remove("duration")
                result.append(row)
                lights.append({"graph":name, "node":action["node"], **proof})
                continue
            particle = action["particle"]
            if len(set(action["scale"])) != 1:
                omitted.append({"node": action["node"], "reason": "target particle needs uniform scale"})
                continue
            rows = []
            stages = _particle(catalog, folder, particle, active, action["scale"][0], rows, model_effects=True,
                               model_basis=_angle_basis(action["rotation"]), width_ramp=_width_ramp(action),
                               instance_color=action["color"])
            _projectile_size(catalog, folder, actor, action, rows, stages, omitted)
            for row in rows:
                for key, field in (("fade_in", "fadeInTime"), ("fade_out", "fadeOutTime")):
                    if action.get(key):
                        row.set(field, str(action[key]))
                if reason := _projectile_transform(row, action):
                    omitted.append({"node": action["node"], "stage": unquote(row.scalar("name")), "reason": reason})
            result.extend(rows)
            records.append({"graph": name, **action, "stages": stages})
    if projectile_fx and projectile_fx != "NULL" and catalog.find("fx", projectile_fx):
        for source_row in items(edit(catalog, "fx", projectile_fx).get("editEvents")):
            if not source_row or source_row.scalar("enabled") == "false":
                continue
            kind = unquote(source_row.scalar("type", default='""'))
            rows, audit = legacy_fx.convert(catalog, folder, source_row)
            if not rows:
                continue
            result.extend(rows)
            if kind == "FX_PARTICLE":
                starts = legacy_fx.conditions(source_row, "startCondition")
                phase = "impact" if "FX_PROJECTILE_EXPLODE" in starts and "FX_PROJECTILE_LAUNCH" not in starts else "travel"
                records.append({"graph": projectile_fx, "phase": phase,
                                "particle": unquote(source_row.scalar("particleParms", "declPrt")),
                                "stages": audit})
            elif kind == "FX_LIGHT":
                lights.append({"graph": projectile_fx, "stages": audit})
    path = None
    if result:
        path = "effects/presentation/" + source_entity_name
        fx = Node("", children=[])
        table = fx.ensure("edit").ensure("editEvents")
        table.set("num", str(len(result)))
        for i, row in enumerate(result):
            row.key = f"item[{i}]"
            table.children.append(row)
        _store(folder, path + ".decl", write(fx))
    return {"fx_decl": path, "inputs": records, "graphs": graphs, "lights": lights, "shakes": shakes}


def actor_presentation(catalog, folder, presentation, tags, *, lifecycle=None):
    """Bind event-selected particles to the actor's native condition slots and source tags."""
    groups, used = {}, set()
    for clip, rows in presentation.events.items():
        for row in rows:
            if not row["enabled"]:
                continue
            used.update(arg["fxCondition_t"] for arg in row["arguments"] if "fxCondition_t" in arg)
            actions = [a for a in row.get("particles", ()) if "tags" in a and set(a["tags"]) <= tags.keys()
                       and len(set(a["scale"])) == 1 and a["duration"] > 0]
            if actions:
                key = json.dumps(actions, sort_keys=True)
                groups.setdefault(key, []).append((clip, row["id"]))
    available = sorted(n for n in enum_names() if n.startswith("FX_CINEMATIC_") and n not in used)
    table, commands, receipt, cues = [], {}, [], {}

    def native(action, condition, posed_points=False):
        particle_rows = []
        opts = {"scalars": action["scalars"]} if action.get("scalars") else {}
        if action.get("curves"):
            opts["curves"] = action["curves"]
        audit = _particle(catalog, folder, action["particle"], False, action["scale"][0], particle_rows,
                          posed_points=posed_points, model_effects=posed_points, model_basis=_angle_basis(action.get("rotation", (0., 0., 0.))),
                          instance_color=action["color"],
                          owner_timing=(action["duration"], action["fade_out"], action.get("fade_out_easing")),
                          target_tags=action.get("target_tags"), **opts)
        rows = []
        for original in particle_rows:
            for tag in action["tags"] or [None]:
                entry = original.copy()
                if tag:
                    entry.ensure("tagNames").set("num", "1")
                    entry.ensure("tagNames").set("item[0]", json.dumps(tag))
                for field in ("startCondition", "stopCondition"):
                    entry.remove(field)
                    conditions = entry.ensure(field)
                    conditions.set("num", "1")
                    conditions.set("item[0]", json.dumps(condition))
                entry.set("originType", '"FX_ORG_TRACK_POS"')
                if entry.scalar("rotationType") != '"FX_ROT_EXPLICIT_ANGLES"':
                    entry.set("rotationType", '"FX_ROT_TRACK_AXIS"')
                if any(action.get("offset", ())):
                    if entry.scalar("rotationType") == '"FX_ROT_EXPLICIT_ANGLES"':
                        audit.append({"stage": unquote(entry.scalar("name")), "tag": tag, "status": "source-only",
                                      "source_controls": {"additional_local_offset": action["offset"]}})
                    else:
                        for axis, amount in zip("xyz", action["offset"], strict=True):
                            offset = entry.ensure("offset")
                            offset.set(axis, str(float(offset.scalar(axis, default="0")) + metres_to_units(amount)))
                remaining = action["duration"] - float(entry.scalar("delay", "x", default="0"))
                if remaining <= 0:
                    continue
                end = remaining + action["fade_out"]
                duration = min(end, float(entry.scalar("duration", default=str(end))))
                entry.set("duration", str(duration))
                entry.set("fadeInTime", str(action["fade_in"]))
                entry.set("fadeOutTime", str(max(0., duration - remaining)))
                rows.append(entry)
        return rows, audit

    for key, events in sorted(groups.items()):
        if not available:
            receipt.append({"events": events, "reason": "no free native condition"})
            continue
        condition = available[-1]
        rows = []
        for action in json.loads(key):
            native_rows, audit = native(action, condition)
            receipt.append({"events": events, "condition": condition, **action, "stages": audit})
            rows.extend(native_rows)
        if rows:
            available.pop()
            table.extend(rows)
            commands.update((idx, ("ae_startFX", [("fxCondition_t", condition)])) for idx in events)
    conditional = {}
    for name, flows in (lifecycle or {}).items():
        if flows:
            conditional.setdefault(json.dumps(flows, sort_keys=True), []).append(("", name))
    for clip, events in presentation.events.items():
        for row in events:
            flows = row.get("particle_flows")
            if row["enabled"] and flows:
                conditional.setdefault(json.dumps(flows, sort_keys=True), []).append((clip, row["id"]))
    handles, paths, attachments = {}, {}, {}
    occurrences = {}
    for key, events in conditional.items():
        for flow in json.loads(key):
            for action in flow["start"]:
                occurrences.setdefault((flow["graph"], action["handle"]), []).extend(events)
    for key, events in sorted(conditional.items()):
        for flow in json.loads(key):
            for action in flow["start"]:
                identity = flow["graph"], action["handle"]
                if identity in handles:
                    continue
                handles[identity] = None
                if set(action["tags"]) - tags.keys() or len(set(action["scale"])) != 1:
                    receipt.append({"graph": identity[0], **action, "reason": "missing tag or uniform scale"})
                    continue
                condition = available[-1] if available else None
                rows, audit = native(action if condition else dict(action, tags=[]), condition or "FX_NONE", posed_points=True)
                token = sha256(json.dumps(identity).encode()).hexdigest()[:16]
                slot = condition if condition and rows else ("attached_" if rows else "ribbon_") + token
                path_specs = []
                for s in audit:
                    if s["status"] not in ("animated-ribbon","animated-model"):
                        continue
                    try:
                        bound = knot_ribbon.bind(s["path"], action, tags)
                    except ValueError as exc:
                        s.update(status="source-only", reason=str(exc))
                        continue
                    if s["path"].get("kind") == "particle_knots":
                        s["attachments"] = [spec["tags"][0] for spec in bound]
                    path_specs.extend(bound)
                if path_specs:
                    if any(set(spec["tags"]) - {""} - tags.keys() for spec in path_specs):
                        raise ValueError(f"Missing animated ribbon tags for {identity}")
                    handles[identity] = slot
                    paths[slot] = path_specs
                record = {"graph": identity[0], "events": occurrences[identity], **action,
                          "stages": audit, "condition": condition if rows else None}
                receipt.append(record)
                if rows:
                    handles[identity] = slot
                    if condition:
                        available.pop()
                        table.extend(rows)
                    else:
                        from mounts.doom_dark_ages.darkages.impact_fx import write_emitter
                        _, record["effect"], record["emitter"] = write_emitter(folder, rows, "attached")
                        attachments[slot] = {"effect": record["emitter"], "tags": action["tags"]}
    for key, events in sorted(conditional.items()):
        schedule = []
        for flow in json.loads(key):
            for action in flow.get("models", ()):
                schedule.append({"op": "model_curve", **{k: action[k] for k in ("field", "from", "to", "milliseconds", "delay", "guard")}})
                receipt.append({"events": events, "graph": flow["graph"], "model": action})
            for op in ("start", "stop"):
                for action in flow[op]:
                    if slot := handles.get((flow["graph"], action["handle"])):
                        schedule.append({"op": op, "slot": slot, "delay": action["delay"], "guard": action["guard"],
                                         "lifetime": action.get("duration", 0) + action.get("fade_out", 0),
                                         **({"attached": attachments[slot]} if slot in attachments and op == "start" else {}),
                                         **({"paths": paths[slot], "duration": action["duration"]} if slot in paths and op == "start" else {}),
                                         **({"wound_stops": action["wound_stops"]} if action.get("wound_stops") else {})})
            if flow["omitted"]:
                receipt.append({"events": events, "graph": flow["graph"], "omitted": flow["omitted"]})
        if schedule:
            for idx in events:
                actions = schedule
                if idx in commands:
                    extra = commands.pop(idx)[1][0][1]
                    actions = [*schedule, {"op": "start", "slot": extra, "guard": [], "delay": 0, "lifetime": 0}]
                cue = sha256(json.dumps(actions, sort_keys=True).encode()).hexdigest()[:16]
                cues[cue] = actions
                commands[idx] = ("ae_notify", [("string", json.dumps("darkages:effect:" + cue))])
    write_world_events(catalog, folder, presentation, tags, commands, cues, receipt)
    if not table:
        return None, commands, receipt, cues
    path = "effects/presentation/actor"
    decl = Node("", children=[])
    target = decl.ensure("edit").ensure("editEvents")
    target.set("num", str(len(table)))
    for i, row in enumerate(table):
        row.key = f"item[{i}]"
        target.children.append(row)
    _store(folder, path + ".decl", write(decl))
    for action in receipt:
        if action.get("condition") and "stages" in action and not action.get("effect"):
            action["effect"] = path
    return path, commands, receipt, cues
