"""Cook emitter-space cross sections and open polygons for the host's strip renderer."""

from hashlib import sha256

from mounts.sdk.core.decl.decltext import Node, quote, unquote, write
from mounts.doom_dark_ages.darkages import particle_model_art
from mounts.doom_dark_ages.darkages.particle_stage import modifiers
from mounts.doom_dark_ages.darkages.read.presentation import items, stage_material
from mounts.sdk.doom2016.units import UNITS_PER_METRE


_EASING = {"LINEAR", "IN_QUAD", "OUT_QUAD", "IN_CUBIC", "OUT_CUBIC", "IN_SINE", "OUT_SINE", "IN_EXPO", "OUT_EXPO"}


def _curve(node, default):
    base = float(node.scalar("baseValue", default=str(default))) if node else default
    result = [base]
    for kind, obj in modifiers(node):
        def get(key, default):
            return unquote(obj.scalar(key, default=str(default))) if obj else default

        clock = get("functionOf", "FUNCTION_OF_PARTICLE_LIFE_FRACTION")
        if clock not in ("FUNCTION_OF_RIBBON_FRACTION", "FUNCTION_OF_PARTICLE_LIFE_FRACTION"):
            raise ValueError(f"unsupported spatial ribbon clock {clock}")
        clock = "length" if clock == "FUNCTION_OF_RIBBON_FRACTION" else "age"

        def ease(key):
            name = get(key, "EASE_LINEAR").removeprefix("EASE_")
            if name not in _EASING:
                raise ValueError(f"unsupported spatial ribbon easing {name}")
            return name
        if kind == "idParticleScalarModifierLinearRamp":
            result.append(["ramp", clock, float(get("initialValue", 0)), float(get("finalValue", 1)), ease("easing")])
        elif kind == "idParticleScalarModifierFadeInOut":
            result.append(["fade", clock, float(get("fadeIn", 0)), float(get("fadeOut", 0)), ease("easingIn"), ease("easingOut")])
        elif kind == "idParticleScalarModifierRandom" and not (obj and obj.get("seedSource")):
            result.append(["random", float(get("min", 0)), float(get("max", 1))])
        elif kind == "idParticleScalarModifierRemapModifier":
            result.append(["remap",float(get("min",0)),float(get("max",1))])
        else:
            raise ValueError(f"unsupported spatial ribbon modifier {kind}")
    return result


def _transforms(node):
    result = []
    for entry in items(node):
        if not entry:
            continue
        kind = unquote(entry.scalar("type")).removeprefix("PPARM_TRANSFORM_TYPE_").lower()
        if kind not in ("offset", "rotation") or any(c.key not in {"type", "x0", "y0", "z0"} for c in entry.children):
            raise ValueError("unsupported spatial ribbon transform")
        result.append([kind, *[_curve(entry.get(k+"0"), 0.) for k in "xyz"]])
    return result


def recipe(stage, scale):
    rb, props = stage.get("ribbon"), stage.get("systemProperties")
    shape = unquote(rb.scalar("shape", default='"PRIBBON_SHAPE_CROSS_SECTION"'))
    polygon = shape == "PRIBBON_SHAPE_POLYGON"
    if not polygon and shape != "PRIBBON_SHAPE_CROSS_SECTION":
        raise ValueError(f"unsupported ribbon shape {shape}")
    sides = int(rb.scalar("numPolygonSides",default="3") if polygon else rb.scalar("numCrossSections",default="1"))
    faces = max(1,sides-int(rb.scalar("numExcludedPolygonSides",default="0"))) if polygon else sides
    knots = int(rb.scalar("numKnots", default="1"))
    sub = int(rb.scalar("subDivisions", default="1"))
    orientation = unquote(rb.scalar("orientationType",default='""'))
    if (rb.scalar("activationMode") != '"PRIBBON_KNOT_ACTIVATION_INSTANT"' or
            orientation not in ("PRIBBON_ORIENT_TYPE_RIBBON_TO_DIRECTION", "PRIBBON_ORIENT_TYPE_EMITTER") or
            props.scalar("space") != '"PSPACE_TYPE_EMITTER_SPACE"' or not (3 if polygon else 1) <= sides <= 16 or not 1 <= faces <= sides or
            not 2 <= knots <= 128 or not 1 <= sub <= 16 or (knots-1)*sub >= 128):
        raise ValueError("unsupported spatial ribbon frame or topology")
    if {c.key for c in rb.children} - {"numKnots", "activationMode", "numPolygonSides", "numExcludedPolygonSides",
                                       "shape", "numCrossSections", "orientationType", "subDivisions", "catmullRomSmoothing", "angleOffset", "orientationDirection"}:
        raise ValueError("unsupported spatial ribbon topology controls")
    if {c.key for c in stage.children} - {"estSpawnBounds", "systemProperties", "rendering", "emissive", "ribbon", "ribbonNoise",
                                          "color", "rotation", "size", "texture", "parmTransform", "offsets", "velocity"}:
        raise ValueError("unsupported spatial ribbon motion modules")
    orient = orientation.removeprefix("PRIBBON_ORIENT_TYPE_")
    rotation = stage.get("rotation")
    # Dark Ages skips the generic particle alignment command for multi-knot ribbons.
    if rotation and (rotation.scalar("type") != '"PROT_TYPE_EULER"' or
                     {c.key for c in rotation.children} - {"type","pitch","yaw","roll"}):
        raise ValueError("unsupported source ribbon orientation animation")
    tex = stage.get("texture")
    if (not tex or tex.scalar("rotation") not in (None,'"PTEXTURE_ROTATE_90_CW"') or
            tex.scalar("animation", "type") not in (None,'"PANIM_TYPE_SINGLE_CYCLE"','"PANIM_TYPE_CYLE_RATE"') or
            tex.scalar("animation", "startFrameType") not in (None,'"PSTART_FRAME_RANDOM_PER_PARTICLE"')):
        raise ValueError("unsupported spatial ribbon atlas mapping")
    cols, rows = [int(tex.scalar("animation", f, default="1")) for f in ("numColumns", "numRows")]
    rate = _curve(tex.find("animation", "rate"), 0.)
    single_cycle = tex.scalar("animation", "type") != '"PANIM_TYPE_CYLE_RATE"'
    if not 1 <= cols*rows <= 256 or len(rate) != 1 or not single_cycle and rate[0] <= 0 and cols*rows != 1:
        raise ValueError("unsupported spatial ribbon atlas clock")
    size = stage.get("size")
    if size.scalar("mode") not in (None, '"PSIZE_MODE_2D"') or size.get("aspectRatio"):
        raise ValueError("spatial ribbon requires a uniform source diameter")
    noise = stage.get("ribbonNoise")
    if noise and noise.scalar("timing", "mode") != '"PTIME_FRAME_RIBBON_FRACTION"':
        raise ValueError("unsupported spatial ribbon noise frame")
    offsets = []
    for row in items(stage.find("offsets", "offsets")):
        if not row:
            continue
        if {c.key for c in row.children} - set("xyz"):
            raise ValueError("spatial ribbon offset references another frame")
        offsets.append([_curve(row.get(k), 0.) for k in "xyz"])
    velocity = stage.get("velocity")
    if velocity and (velocity.scalar("alignWithEmitter") != "true" or
                     {c.key for c in velocity.children} - {"alignWithEmitter", "offsetX", "offsetY", "offsetZ"}):
        raise ValueError("unsupported spatial ribbon velocity frame")
    mode = unquote(props.scalar("spawnMode", default='"PSPAWN_MODE_RATE"')).removeprefix("PSPAWN_MODE_")
    life = _curve(props.get("lifeTime"), 1.)
    amount = _curve(props.get("cpuSpawnRate"), 0.)
    if mode not in ("INSTANT", "RATE", "AMOUNT") or len(life) != 1 or life[0] <= 0 or len(amount) != 1:
        raise ValueError("unsupported spatial ribbon birth schedule")
    frame_rate = cols*rows/life[0] if single_cycle and cols*rows > 1 else rate[0]
    flips = [tex.scalar(axis,"flip") == '"PTEXTURE_FLIP_RANDOM"' for axis in "uv"]
    if tex.scalar("rotation") == '"PTEXTURE_ROTATE_90_CW"':
        flips.reverse()
    reverse_u = particle_model_art.blends_strip_frames(stage, (cols, rows)) and tex.scalar("rotation") == '"PTEXTURE_ROTATE_90_CW"'
    return {"kind": "spatial_strip", "polygon": polygon, "sides": sides, "faces": faces, "knots": knots,
            "orientation":orient, "euler":[_curve(rotation.get(k) if rotation else None,0.) for k in ("roll","pitch","yaw")],
            "subdivisions": sub if rb.scalar("catmullRomSmoothing") == "true" else 1,
            "diameter": _curve(size.get("size"), 1.), "rotation": _curve(rb.get("angleOffset"), 0.),
            "direction": [float(rb.scalar("orientationDirection", k, default=str(v))) for k,v in zip("xyz", (0,0,1))],
            "opacity": _curve(stage.find("color", "opacity"), 1.),
            "emissive": _curve(stage.find("emissive", "scale"), 1.),
            "pre": _transforms(stage.find("parmTransform", "preTransform")), "post": _transforms(stage.find("parmTransform", "postTransform")),
            "offsets": offsets, "velocity": [_curve(velocity.get("offset"+k) if velocity else None, 0.) for k in "XYZ"],
            "life": life[0], "birth": mode, "amount": amount[0], "cycles": int(props.scalar("cycles", default="0")),
            "emission": float(props.scalar("emissionTime", default="1")), "delay": float(props.scalar("timeOffset", default="0")),
            "units": scale*UNITS_PER_METRE, "atlas": [cols,rows,frame_rate], "single_cycle": single_cycle and cols*rows > 1,
            "frame_blending": particle_model_art.blends_strip_frames(stage, (cols, rows)), "reverse_u": reverse_u, "flip_u": flips[0],
            "flip_v": flips[1], "random_frame":tex.scalar("animation","startFrameType") == '"PSTART_FRAME_RANDOM_PER_PARTICLE"',
            "noise": {"frequency": float(noise.scalar("frequency", default="1")), "octaves": int(noise.scalar("octaves", default="1")),
                      "amplitude": _curve(noise.get("amplitude"),1.), "x": _curve(noise.get("xAmplitude"),1.),
                      "y": _curve(noise.get("yAmplitude"),1.), "length_rate": float(noise.scalar("timeScaleLength",default="0")),
                      "noise_rate": float(noise.scalar("timeScaleNoise",default="0")),
                      "persistence": _curve(noise.get("persistenceNew"),.5), "lacunarity": _curve(noise.get("lacunarityNew"),2.)} if noise else False}


def emit(catalog, folder, stage, scale):
    spec = recipe(stage, scale)
    distance = float(stage.scalar("rendering", "cameraOffset", default="0"))
    if distance:
        spec["camera_distance"] = distance * UNITS_PER_METRE
    emission = spec["emissive"]
    low = high = 1.
    for term in emission[1:]:
        if term[0] == "remap":
            low, high = sorted(term[1] + (term[2]-term[1])*v for v in (low,high))
        else:
            endpoints = term[2:4] if term[0] == "ramp" else term[1:3] if term[0] == "random" else (0.,1.)
            bounds = [v*x for v in (low,high) for x in endpoints]
            low, high = min(bounds), max(bounds)
    spec["gain"] = max(1., emission[0]*low, emission[0]*high)
    mat, image, source, _ = particle_model_art._material(catalog, folder, stage_material(stage), stage, "",
                                                         strip_atlas=spec["atlas"][:2], strip_gain=spec["gain"])
    decl = Node("", children=[])
    out = decl.ensure("edit")
    out.set("material", quote(mat))
    out.set("duration", "100")
    out.set("textureRepeat", "false")
    out.set("minNodeDistance","0")
    out.set("nodeSubdivision","0")
    for k in "xyzw":
        out.ensure("color").set(k,"1")
    key = sha256(write(decl).encode()).hexdigest()[:16]
    ribbon = "decls/ribbon/presentation/" + key
    emitter = "entities/presentation/ribbon_" + key
    from mounts.doom_dark_ages.darkages.particles import _store
    _store(folder, ribbon+".decl", write(decl))
    entity = Node("", children=[])
    entity.set("inherit", '"func/ribbonemitter"')
    entity.ensure("edit").set("declRibbon", quote(ribbon))
    entity.get("edit").set("startOff", "false")
    _store(folder, emitter+".decl", write(entity))
    from mounts.doom_dark_ages.darkages.read.presentation import value
    limits = {"shading": "The host strip uses the source colour gradient, opacity and soft intersection distance with DOOM 2016 exposure."}
    if spec["noise"]:
        limits["noise"] = "The source spatial hash and octave spectrum use a per-birth seed. RNG order and precision differ."
    rendering = stage.get("rendering")
    for field in ("viewAngleFade",):
        if rendering and rendering.get(field):
            limits[field] = value(rendering.get(field))
    if overrides := stage.find("systemProperties","cpuSpawnRate","baseQualities"):
        limits["source_quality_overrides"] = value(overrides)
    return {"status":"animated-ribbon", "declaration":ribbon, "source_image":source, "target_image":image,
            "path":dict(spec,emitter=emitter), "source_controls":limits}
