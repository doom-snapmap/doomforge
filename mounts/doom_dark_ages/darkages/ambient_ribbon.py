"""Map stationary emitter-space strands with absolute atlas cells to local FX ribbon paths."""

from hashlib import sha256
import json

import numpy as np
from PIL import Image

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages import particle_ribbon, particle_stage, projectile_ribbon
from mounts.doom_dark_ages.darkages.read.image import image_info, read_mips
from mounts.doom_dark_ages.darkages.read.presentation import edit, items, stage_material
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def matches(stage):
    return (stage.scalar("systemProperties", "immortal") == "true"
            and stage.scalar("systemProperties", "spawnMode") == '"PSPAWN_MODE_INSTANT"'
            and stage.scalar("systemProperties", "space") == '"PSPACE_TYPE_EMITTER_SPACE"'
            and stage.scalar("texture", "animation", "type") == '"PANIM_TYPE_ABSOLUTE"'
            and stage.find("offsets", "offsets") is not None)


def _values(node, fraction, default, scalars):
    """Sample the longitudinal envelope at native knots and use the mean of random multipliers."""
    value = np.full(fraction.size, float(node.scalar("baseValue", default=str(default))) if node else default)
    for kind, obj in particle_stage.modifiers(node):
        def number(field, default):
            return float(obj.scalar(field, default=str(default))) if obj else default

        if kind == "idParticleScalarModifierExternal" and obj and not obj.get("scalarType"):
            value *= scalars.get(unquote(obj.scalar("scalarName")), number("scalarDefault", 1))
        elif kind == "idParticleScalarModifierRandom" and (not obj or not obj.get("functionOf")):
            value *= (number("min", 0) + number("max", 1)) / 2
        elif (kind == "idParticleScalarModifierLinearRamp" and obj
              and obj.scalar("functionOf") == '"FUNCTION_OF_RIBBON_FRACTION"'):
            ease = particle_stage._ease(fraction, unquote(obj.scalar("easing", default='""')))
            if ease is None:
                raise ValueError("unsupported ambient ribbon ramp easing")
            value *= number("initialValue", 0) + (number("finalValue", 1) - number("initialValue", 0))*ease
        else:
            raise ValueError(f"unsupported ambient ribbon envelope {kind}")
    return value


def _fixed_cell(catalog, folder, stage):
    from mounts.doom_dark_ages.darkages.particles import _source_image

    material = edit(catalog, "material2", stage_material(stage))
    if material.scalar("Passes", "MATERIALPASS_BLEND", "prog") != '"uberparticles"':
        raise ValueError("a fixed ribbon cell requires a particle blend material")
    path = unquote(material.scalar("Parms", "particletexturemap", "filePath"))
    src = _source_image(catalog, path, "bc5")
    if not src or image_info(catalog, src)[2] != 25:
        raise ValueError("a fixed ribbon cell requires a mounted luminance/coverage image")
    atlas = stage.find("texture", "animation")
    cols, rows, frame = [int(atlas.scalar(key, default=reset)) for key, reset in
                         (("numColumns","1"), ("numRows","1"), ("startFrame","0"))]
    if min(cols, rows) < 1 or not 0 <= frame < cols*rows:
        raise ValueError("invalid absolute ribbon atlas frame")
    rotation = unquote(stage.scalar("texture", "rotation", default='""'))
    # Dark Ages opcode 7 swaps U/V for either quarter turn; CW also complements both axes.
    orientations = {"": None, "PTEXTURE_ROTATE_90_CCW": Image.Transpose.TRANSPOSE,
                    "PTEXTURE_ROTATE_90_CW": Image.Transpose.TRANSVERSE}
    if rotation not in orientations:
        raise ValueError("unsupported fixed ribbon texture rotation " + rotation)
    key = sha256(json.dumps([src.entry.name, cols, rows, frame, rotation]).encode()).hexdigest()[:16]
    ref = "images/presentation/ribbon_cell_" + key
    target = folder / (ref + ".bimage")
    if not target.is_file():
        _, dims, _ = image_info(catalog, src)
        cooked = None
        for mip in read_mips(catalog, src, max(dims)):
            w, h = mip.width // cols, mip.height // rows
            if min(w,h) < 4:
                break
            if (w*cols, h*rows) != mip.size:
                raise ValueError("ribbon atlas has fractional cell dimensions")
            x, y = (frame % cols) * w, (frame // cols) * h
            cell = mip.crop((x, y, x+w, y+h))
            if orientations[rotation] is not None:
                cell = cell.transpose(orientations[rotation])
            lum, alpha, _ = cell.split()
            rgba = Image.merge("RGBA", (lum, lum, lum, alpha))
            if cooked is None:
                cooked = bimage.Bimage(width=rgba.width, height=rgba.height,
                    fmt_block=bytes([bimage.FMT_BC3,0,0,0,5,0,0,0,1,0]))
            cooked.mips.append(bimage.BimageMip(len(cooked.mips), 0, *cell.size, rgba.tobytes("bcn", 3)))
        if cooked is None:
            raise ValueError("ribbon atlas has no mounted complete BC block per cell")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(bimage.serialize(cooked))
    flip = 0
    for index, axis in enumerate("uv"):
        value = stage.scalar("texture", axis, "flip")
        if value in ('"PTEXTURE_FLIP_RANDOM_EMITTER"', '"PTEXTURE_FLIP_RANDOM"'):
            flip |= 1 << (1 - index if rotation else index)
        elif value is not None:
            raise ValueError("unsupported fixed ribbon texture flip " + value)
    return ref, src.entry.name, [cols, rows, frame], rotation, flip


def emit(catalog, folder, stage, scale, scalars):
    from mounts.doom_dark_ages.darkages.particles import _store

    knots = int(stage.scalar("ribbon", "numKnots", default="1"))
    if not 2 <= knots <= 128 or int(stage.scalar("ribbon","numCrossSections",default="1")) != 1:
        raise ValueError("invalid stationary ribbon strip topology")
    u = np.linspace(0., 1., knots)
    unit = scale * UNITS_PER_METRE
    count = _values(stage.find("systemProperties","cpuSpawnRate"), u, 0., scalars)
    if not np.all(count == 1):
        raise ValueError("stationary single-path ribbon requires one birth")
    points = np.zeros((knots, 3))
    offsets = items(stage.find("offsets", "offsets"))
    frames = {o.scalar("alignTo") for o in offsets}
    if len(frames) != 1 or not frames <= {None, '"POFFSET_ALIGN_TO_WORLD"'}:
        raise ValueError("mixed ambient ribbon offset frames")
    for offset in offsets:
        points += np.stack([_values(offset.get(k), u, 0., scalars) for k in "xyz"], axis=1) * unit
    if not np.any(np.ptp(points, axis=0) > 0.):
        raise ValueError("the stationary ribbon has no separated knots")
    width = _values(stage.find("size","size"), u, 1., scalars) * unit / 2
    noise = stage.get("ribbonNoise")
    if not noise or noise.scalar("monoAmplitude") != "true" or noise.scalar("timing","mode"):
        raise ValueError("stationary ribbon requires scalar, time-driven noise")
    amp = _values(noise.get("amplitude"), u, 1., scalars) * unit / 2
    speed = _values(noise.find("timing","param"), u, 1., scalars)
    if not np.all(speed == speed[0]):
        raise ValueError("stationary ribbon knots use different noise clocks")
    frequency = float(noise.scalar("frequency", default="1"))
    octaves = int(noise.scalar("octaves", default="1"))
    if frequency <= 0 or not 1 <= octaves <= 16:
        raise ValueError("invalid stationary ribbon noise spectrum")
    data = {axis: points[:, i].tolist() for i, axis in enumerate("xyz")}
    data.update(width=width.tolist(), amplitude=amp.tolist(),
                config=[1, 1, 1., frequency, octaves, speed[0], 0., -2., -1.])
    image, source, atlas, rotation, flip = _fixed_cell(catalog, folder, stage)
    _, material, limits = particle_ribbon.convert(stage, image+".tga", scale, False, scalars)
    material_id = "materials/presentation/ribbon_" + sha256(material.encode()).hexdigest()[:16]
    _store(folder, material_id+".decl", material)
    key = sha256(json.dumps([data, material_id, flip], sort_keys=True).encode()).hexdigest()[:16]
    ref, target, tables = projectile_ribbon._write_segment(folder, data, "presentation/path_"+key,
        material_id, None, flip << 1, None, 1.)
    return ref, dict(status="native-ribbon", declaration=ref, target_material=target, target_tables=tables,
        source_image=source, target_image=image+".bimage", atlas=atlas, rotation=rotation, samples=knots,
        width_units=(width*2).tolist(), centers_units=points.tolist(), noise_half_amplitude_units=amp.tolist(),
        noise_frequency=frequency, noise_speed=speed[0], world_aligned=frames == {'"POFFSET_ALIGN_TO_WORLD"'},
        source_controls=limits, motion_limits="Source random parameter gains use their mean. The host uses "
        "transverse seeded noise and omits separate particle orbit and axial post-transform movement.")
