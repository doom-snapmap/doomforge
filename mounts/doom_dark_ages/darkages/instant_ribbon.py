"""Write emitter-space instant ribbons as time-sampled DOOM 2016 particle trails."""

from hashlib import sha256
import math

import numpy as np

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages import particle_stage
from mounts.doom_dark_ages.darkages.read.image import image_info, raw_mips
from mounts.doom_dark_ages.darkages.read.presentation import edit, items, stage_material
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def _fixed(node, default):
    if node and node.get("modifiers"):
        raise ValueError("an animated parameter needs its own sampling clock")
    return float(node.scalar("baseValue", default=str(default))) if node else default


def _values(node, fraction, rng, default):
    result = np.full(len(fraction), float(node.scalar("baseValue", default=str(default))) if node else default)
    for kind, args in particle_stage.modifiers(node):
        def field(key, reset):
            return float(args.scalar(key, default=str(reset))) if args else reset
        if args and args.get("seedSource"):
            raise ValueError("unsupported shared random stream on the ribbon")
        clock = args.scalar("functionOf") if args else None
        if kind == "idParticleScalarModifierRandom" and clock is None:
            result *= rng.uniform(field("min", 0), field("max", 1))
        elif kind == "idParticleScalarModifierVariance" and clock is None:
            result *= 1 + rng.uniform(-1, 1)*field("variance", 0)
        elif kind == "idParticleScalarModifierLinearRamp" and clock == '"FUNCTION_OF_RIBBON_FRACTION"':
            result *= np.interp(fraction, (0., 1.), (field("initialValue", 0), field("finalValue", 1)))
        elif kind == "idParticleScalarModifierFadeInOut" and clock in ('"FUNCTION_OF_MODIFIER"', '"FUNCTION_OF_RIBBON_FRACTION"'):
            for length, progress in ((field("fadeIn", 0), fraction), (field("fadeOut", 0), 1-fraction)):
                if length:
                    result *= np.clip(progress/length, 0, 1)
        else:
            raise ValueError(f"unsupported ribbon modifier {kind} with clock {clock}")
    return result


def _path(stage, fraction, rng):
    xyz = np.zeros((len(fraction), 3))
    if noise := stage.get("ribbonNoise"):
        if noise.scalar("timing", "mode") != '"PTIME_FRAME_RIBBON_FRACTION"':
            raise ValueError("ribbon noise has no fixed longitudinal domain")
        freq = float(noise.scalar("frequency", default="1"))
        octaves = int(noise.scalar("octaves", default="1"))
        if not 0 < freq <= 16 or not 0 < octaves <= 6:
            raise ValueError("unsupported ribbon noise spectrum")
        gain = _values(noise.get("amplitude"), fraction, rng, 1.)
        persistence = _fixed(noise.get("persistenceNew"), .5)
        for j, axis in enumerate("xyz"):
            amplitude = _fixed(noise.get(axis+"Amplitude"), 1.)
            for octave in range(octaves):
                # Freeze one seeded sample of the authored spectrum at each knot.
                t = fraction * (freq * 2**octave)
                samples = rng.uniform(-1., 1., math.ceil(float(t[-1]))+2)
                i = t.astype(int)
                w = t-i
                w = w*w*(3-2*w)
                xyz[:,j] += gain * amplitude * persistence**octave * (samples[i]*(1-w)+samples[i+1]*w)
    for transform in items(stage.find("parmTransform", "postTransform")):
        op = unquote(transform.scalar("type"))
        coords = [_values(transform.get(k+"0"), fraction, rng, 1. if op.endswith("_SCALE") else 0.) for k in "xyz"]
        if op == "PPARM_TRANSFORM_TYPE_SCALE":
            xyz *= np.stack(coords, axis=1)
        elif op == "PPARM_TRANSFORM_TYPE_OFFSET":
            xyz += np.stack(coords, axis=1)
        elif op == "PPARM_TRANSFORM_TYPE_ROTATION":
            for axis, angle in enumerate(coords):
                a, b = (axis+1)%3, (axis+2)%3
                c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
                xyz[:,a], xyz[:,b] = xyz[:,a]*c-xyz[:,b]*s, xyz[:,a]*s+xyz[:,b]*c
        else:
            raise ValueError("unsupported ribbon transform " + op)
    for offset in items(stage.find("offsets", "offsets")):
        if offset.get("alignTo"):
            raise ValueError("unsupported ribbon offset frame")
        xyz += [_fixed(offset.get(axis), 0.) for axis in "xyz"]
    if not np.any(np.ptp(xyz, axis=0) > 1.e-5):
        raise ValueError("instant ribbon defines no spatial separation")
    return xyz


def _scroll_map(catalog, folder, stage, max_life):
    """Store source BC5 blocks shifted in U for eight frame-blended samples over the longest life."""
    from mounts.doom_dark_ages.darkages.particles import _source_image

    tex = stage.get("texture")
    if not tex or not tex.get("u") or set(n.key for n in tex.children) - {"u", "textureRepeat"}:
        raise ValueError("unsupported instant ribbon texture mapping")
    speed = _fixed(tex.find("u", "panSpeed"), 0.)
    mat = edit(catalog, "material2", stage_material(stage))
    path = unquote(mat.scalar("Parms", "particletexturemap", "filePath"))
    image = _source_image(catalog, path, "bc5")
    if not image or image_info(catalog, image)[2] != 25:
        raise ValueError("missing two-channel ribbon image")
    _, (width, height), _ = image_info(catalog, image)
    frames = 8
    if width*frames > 8192:
        raise ValueError("pan flipbook would exceed the supported image extent")
    key = sha256(f"{image.entry.name}/{speed:.9g}/{max_life:.9g}".encode()).hexdigest()[:16]
    ref = "images/presentation/ribbon_pan_" + key
    dest = folder/(ref+".bimage")
    if not dest.exists():
        out = bimage.Bimage(width=width*frames, height=height, fmt_block=bytes((25,0,0,0,5,0,0,0,0,0)))
        for _, (w,h), blocks in raw_mips(catalog, image, width):
            if w < 4:
                break
            cols = (w+3)//4
            data = np.frombuffer(blocks, np.uint8).reshape((h+3)//4, cols, 16)
            steps = [round(-speed*max_life*i*cols/(frames-1)) for i in range(frames)]
            samples = np.concatenate([np.roll(data, step, axis=1) for step in steps], axis=1)
            out.mips.append(bimage.BimageMip(len(out.mips), 0, w*frames, h, samples.tobytes()))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(bimage.serialize(out))
    return (ref+".tga", (frames, 1)), (frames-1)/max_life, image.entry.name, speed


def convert(catalog, folder, particle, name, stage, tables, scalars):
    from mounts.doom_dark_ages.darkages.particles import _fixed as set_range, _range, _stage

    props, ribbon = stage.get("systemProperties"), stage.get("ribbon")
    if ribbon.scalar("shape") == '"PRIBBON_SHAPE_POLYGON"':
        sides = int(ribbon.scalar("numPolygonSides", default="3"))
        faces = max(1, sides-int(ribbon.scalar("numExcludedPolygonSides", default="0")))
        if faces > 1:
            raise ValueError(f"ribbon requires {faces} of {sides} polygon faces per segment; the native particle trail draws one")
    elif int(ribbon.scalar("numCrossSections", default="1")) > 1:
        raise ValueError("the native particle trail cannot draw multiple crossing strips")
    modules = {row.key for row in stage.children} - {"estSpawnBounds", "systemProperties", "rendering", "emissive",
              "offsets", "spawnDistribution", "ribbon", "ribbonNoise", "color", "size", "texture", "parmTransform"}
    if modules:
        raise ValueError("unsupported instant ribbon modules: " + ", ".join(sorted(modules)))
    count = _fixed(props.get("cpuSpawnRate"), 1.)
    knots = int(ribbon.scalar("numKnots", default="0"))
    duration = float(props.scalar("emissionTime", default="1"))
    reveal = float(ribbon.scalar("maxRevealDuration", default="0"))
    life_span = _range(props.get("lifeTime"))
    if (props.scalar("space") != '"PSPACE_TYPE_EMITTER_SPACE"' or props.scalar("spawnMode") != '"PSPAWN_MODE_AMOUNT"'
            or ribbon.scalar("revealMode") != '"PRIBBON_REVEAL_MODE_DURATION"' or ribbon.get("ribbonLength")
            or not 2 <= knots <= 64 or not count.is_integer() or not 1 <= count <= 64 or duration <= 0.
            or not 0 < reveal <= min(life_span) or max(life_span) > duration):
        raise ValueError("unsupported spatial ribbon timing, length or emission frame")
    if stage.find("parmTransform", "preTransform") or not stage.find("parmTransform", "postTransform"):
        raise ValueError("instant ribbon needs a sampled post-transform path")
    if stage.find("ribbon", "branchingOptions") and ribbon.scalar("branchingOptions", "outAxis") != '"PAXIS_NONE"':
        raise ValueError("instant ribbon has active branches")
    if stage.get("spawnDistribution") and stage.scalar("spawnDistribution", "type") != '"PDIST_GPU_BOX"':
        raise ValueError("unsupported ribbon birth distribution")
    stages = []
    clock = float(props.scalar("timeOffset", default="0"))
    period = duration + float(props.scalar("deadTime", default="0"))
    fraction = np.linspace(0, 1, knots)
    scroll, frame_rate, source_image, speed = _scroll_map(catalog, folder, stage, max(life_span))
    source = stage.copy()
    source.remove("offsets")
    source.remove("parmTransform")
    if size := source.find("size", "size"):
        size.remove("modifiers")
    for modifier in items(source.find("color", "opacity", "modifiers")):
        arg = modifier.get("object")
        if arg and arg.scalar("functionOf") == '"FUNCTION_OF_RIBBON_TAIL_AGE"':
            arg.remove("functionOf")
    base, limits = _stage(catalog, source, name, folder, tables, scalars, texture=scroll)
    if not base:
        raise ValueError(limits)
    base.ensure("orientation").set("type", '"POR_TRAIL"')
    base.get("orientation").set("numTrails", str(knots-2))
    base.ensure("size").ensure("aspectRatio").set("val0", "1")
    base.find("size", "aspectRatio").set("val1", "1")
    tex = base.ensure("texAnimation")
    tex.set("type", '"PANIM_TYPE_CYLE_RATE"')
    tex.set("numColumns", str(scroll[1][0]))
    tex.set("useFrameBlending", "true")
    tex.set("startFrame", "0")
    set_range(tex, "rate", frame_rate)
    system = base.get("systemProperties")
    system.set("totalParticles", "1")
    system.set("spawnBunching", "0")
    widths = [obj for kind,obj in particle_stage.modifiers(stage.find("size","size")) if kind=="idParticleScalarModifierVariance"]
    width_variance = float(widths[0].scalar("variance")) if widths else 0.
    for i in range(int(count)):
        seed = int.from_bytes(sha256(f"{particle}/{name}/{i}".encode()).digest()[:8], "big")
        rng = np.random.default_rng(seed)
        life = rng.uniform(*life_span)
        xyz = _path(stage, fraction, rng)
        row = base.copy()
        row.set("stageName", '"'+(name if i==0 else f"{name}_{i}")+'"')
        row.get("orientation").set("segmentLength", f"{life:.9g}")
        sp = row.get("systemProperties")
        sp.set("timeOffset", f"{clock + duration*i/count:.9g}")
        set_range(sp, "particleLife", life)
        set_range(sp, "deadTime", period-life)
        width = _fixed(source.find("size","size"), .02)*rng.uniform(1-width_variance,1+width_variance)*UNITS_PER_METRE
        set_range(row.find("size","size"), "size[0]", width)
        ages = np.r_[fraction*reveal/life, 1.]
        for j in range(3):
            pos = np.r_[xyz[:,j], xyz[-1,j]]*UNITS_PER_METRE
            particle_stage._parameter(row.ensure("offset").ensure("offset").ensure(f"offset[{j}]"), ages, pos, tables, folder)
        stages.append(row)
    limits.update({"ribbon.path": "one fixed realization of the source spectrum per birth slot; native trail history samples the path with linear segments",
                   "ribbon.shading": "tint and erosion use particle age. The source's independent knot-width and opacity tapers are omitted",
                   "ribbon.pan": "eight frame-blended U phases over maximum lifespan, rounded to four source texels per mip"})
    return stages, {"source_controls": limits, "source_image": source_image, "pan_u": speed,
                    "knots": knots, "reveal_seconds": reveal, "life_seconds": list(life_span),
                    "source_renderer": "instant ribbon", "target_geometry": "POR_TRAIL"}
