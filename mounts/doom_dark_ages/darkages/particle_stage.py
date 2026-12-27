"""Translate the authored colour, offsets, sizing and flipbook of a Dark Ages particle."""

from hashlib import sha256

import numpy as np

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages import particle_curve
from mounts.doom_dark_ages.darkages.read.presentation import items, value
from mounts.sdk.doom2016.anim.vocab import enum_names
from mounts.sdk.doom2016.units import metres_to_units


def soft_distance(stage):
    # The shader reads this per-system distance independently of the emitter transform.
    metres = float(stage.scalar("rendering", "softParticleAlphaScale", default="1"))
    return metres_to_units(abs(metres))


def screen_size(stage, mesh):
    """Return the source pixel interval for simple display-sized 2-D sprites."""
    screen = stage.get("screenSize")
    if mesh or not screen or stage.scalar("size", "mode") == '"PSIZE_MODE_3D"':
        return None
    align = unquote(stage.scalar("systemProperties", "alignment", default='""'))
    if align not in ("", "PALIGN_TYPE_VIEW", "PALIGN_TYPE_VELOCITY") or stage.find("size", "stretch"):
        return None
    minimum = float(screen.scalar("minPixels", default="0"))
    maximum = float(screen.scalar("maxPixels", default="0"))
    if 0 <= minimum <= maximum and maximum > 0 and np.isfinite(maximum):
        return minimum, maximum
    return None


def rgba(node):
    return np.array([float(node.scalar(k, default="1")) if node else 1. for k in "rgba"])


def colour_ramp(gradient):
    """Expand the eight packed source colours along the selected texture channel."""
    point_list = gradient.find("gradient", "points")
    points = items(point_list)
    channel = gradient.scalar("sourceChannel")
    if channel not in ('"PGRADIENT_MAP_MODE_VALUE"', '"PGRADIENT_MAP_MODE_ALPHA"'):
        raise ValueError("unsupported texture colour gradient channel")
    if ({p.key for p in gradient.children} - {"gradient", "sourceChannel"} or
            (gradient.get("gradient") and {p.key for p in gradient.get("gradient").children} - {"points"}) or
            any(p is None for p in points) or
            any({c.key for c in p.children} - {"t", "color"} for p in points)):
        raise ValueError("unsupported texture colour gradient controls")
    if not points:
        # The source uploader fills all eight entries with opaque white for an empty point list.
        return np.full((8, 8, 4), 255, dtype=np.uint8)
    times = np.array([float(p.scalar("t", default="0")) for p in points])
    colours = np.array([rgba(p.get("color")) for p in points])
    if (not np.isfinite(times).all() or not np.isfinite(colours).all() or
            np.any(np.diff(times) <= 0) or np.any((times < 0) | (times > 1))):
        raise ValueError("invalid texture colour gradient stops")
    stops = np.linspace(0, 1, 8)
    samples = np.stack([np.interp(stops, times, component) for component in colours.T], axis=1)
    row = np.floor(255 * samples.astype(np.float32).clip(0, 1) + .5).astype(np.uint8)
    if channel == '"PGRADIENT_MAP_MODE_ALPHA"':
        return np.repeat(row[:, None, :], 8, axis=1)
    return np.repeat(row[None, :, :], 8, axis=0)


def modifiers(node):
    for row in items(node.get("modifiers") if node else None):
        yield unquote(row.scalar("className")), row.get("object")


def green_erosion(stage):
    erosion = stage.find("color", "erosion")
    return bool(erosion and erosion.get("factor") and erosion.scalar("channel") in (None, '"PEROSION_CHANNEL_G"')
                and erosion.scalar("ramp") in (None, '"EASE_LINEAR"'))


def _ease(t, name):
    if name in ("", "EASE_LINEAR"):
        return t
    if name == "EASE_IN_CUBIC":
        return t**3
    if name == "EASE_OUT_CUBIC":
        return 1 - (1-t)**3
    if name == "EASE_IN_QUAD":
        return t*t
    if name == "EASE_OUT_QUAD":
        return 1 - (1-t)**2
    if name == "EASE_IN_SINE":
        return 1 - np.cos(t * np.pi / 2)
    if name == "EASE_OUT_SINE":
        return np.sin(t * np.pi / 2)
    if name == "EASE_IN_EXPO":
        return np.where(t == 0, 0., np.exp2(10*t - 10))
    if name == "EASE_OUT_EXPO":
        return np.where(t == 1, 1., 1 - np.exp2(-10*t))
    if name == "EASE_IN_QUART":
        return t**4
    if name == "EASE_OUT_QUART":
        return 1 - (1-t)**4
    if name == "EASE_IN_QUINT":
        return t**5
    if name == "EASE_OUT_QUINT":
        return 1 - (1-t)**5
    if name == "EASE_IN_OUT_CUBIC":
        return np.where(t < .5, 4*t**3, 1 - 4*(1-t)**3)
    if name == "EASE_IN_OUT_SMOOTH_STEP":
        return t*t*(3-2*t)
    if name == "EASE_IN_OUT_SMOOTHER_STEP":
        return t**3*(10 + t*(6*t-15))
    if name == "EASE_IN_OUT_SMOOTHEST_STEP":
        return t**4*(35+t*(-84+t*(70-20*t)))
    if name == "EASE_IN_BOUNCE":
        x = 1-t
        bounce = np.select([x < 1/2.75, x < 2/2.75, x < 2.5/2.75],
                           [7.5625*x*x, 7.5625*(x-1.5/2.75)**2+.75, 7.5625*(x-2.25/2.75)**2+.9375],
                           default=7.5625*(x-2.625/2.75)**2+.984375)
        return 1 - bounce
    return None


def _scalar(node, ages, default, scalars, limits, field, curves):
    base = float(node.scalar("baseValue", default=str(default))) if node else default
    result = np.full(len(ages), base, dtype=float)
    for kind, obj in modifiers(node):
        def number(key, default):
            return float(obj.scalar(key, default=str(default))) if obj else default
        if obj and obj.scalar("functionOf") not in (None, '"FUNCTION_OF_PARTICLE_FRACTION"', '"FUNCTION_OF_PARTICLE_LIFE_FRACTION"'):
            limits[field + "." + kind] = value(obj)
        elif kind == "idParticleScalarModifierCurve" and obj and unquote(obj.scalar("curve")) in curves:
            times, values = np.asarray(curves[unquote(obj.scalar("curve"))]).T
            result *= np.interp(ages, times, values) + number("offset", 0.)
        elif kind == "idParticleScalarModifierLinearRamp":
            mode = unquote(obj.scalar("easing", default='""')) if obj else ""
            fraction = _ease(ages, mode)
            if fraction is None:
                limits[field + ".easing"] = mode
                fraction = ages
            result *= number("initialValue", 0) * (1-fraction) + number("finalValue", 1) * fraction
        elif kind == "idParticleScalarModifierFadeInOut":
            for key, elapsed in (("In", ages), ("Out", 1-ages)):
                length = number("fade"+key, 0)
                if length > 0:
                    t = np.minimum(1., elapsed/length)
                    mode = unquote(obj.scalar("easing"+key, default='""'))
                    factor = _ease(t, mode)
                    if factor is None:
                        limits[field + ".easing" + key] = mode
                        factor = t
                    result *= factor
        elif kind == "idParticleScalarModifierExternal" and obj and not obj.get("scalarType"):
            result *= scalars.get(unquote(obj.scalar("scalarName")), number("scalarDefault", 1.))
        else:
            limits[field + "." + kind] = value(obj) if obj else {}
    return result


def _parameter(target, ages, values, tables, folder):
    start, end = float(values[0]), float(values[-1])
    if np.allclose(values, start*(1-ages) + end*ages, rtol=1e-7, atol=1e-8):
        target.set("val0", f"{start:.8g}")
        target.set("val1", f"{end:.8g}")
        if start != end:
            target.set("calcType", '"PARTICLE_CALC_PARAMETRIC_EVAL"')
        return
    # Linear table spans need only their endpoints. The host accepts up to 64 knots.
    knots = [0]
    for i in range(1, len(ages)-1):
        j = knots[-1]
        interp = values[j] + (values[i+1]-values[j]) * (ages[i]-ages[j]) / (ages[i+1]-ages[j])
        if abs(values[i] - interp) > 1e-8:
            knots.append(i)
    knots.append(len(ages)-1)
    if len(knots) > 64:
        # Products of authored curves can have more slope changes than one
        # native table. Spend the available knots at the largest residuals.
        knots = [0, len(ages) - 1]
        while len(knots) < 64:
            error = np.abs(values - np.interp(ages, ages[knots], values[knots]))
            worst = int(np.argmax(error))
            if error[worst] <= 1e-8:
                break
            knots.append(worst)
            knots.sort()
    points = ", ".join(f"{ages[i]:.8g}:{values[i]:.8g}" for i in knots)
    text = "{ clamp min 0 max 1 left 0 right 1 { " + points + " } }\n"
    name = "decls/table/presentation/" + sha256(text.encode()).hexdigest()[:16]
    if name not in tables:
        tables.append(name)
        dest = folder / (name + ".decl")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="ascii")
    target.set("val0", "1")
    target.set("val1", "0")
    target.set("tableIdx", str(tables.index(name)))
    target.set("calcType", '"PARTICLE_CALC_CURVE_GENERIC"')


def _emitter_angles(stage, ages, sample, controls):
    from mounts.doom_dark_ages.darkages.particles import _angle_basis
    from mounts.doom_dark_ages.darkages.particle_transform import euler_track

    props = stage.get("systemProperties")
    if (not props or props.scalar("alignment") != '"PALIGN_TYPE_EMITTER"' or props.scalar("space") != '"PSPACE_TYPE_EMITTER_SPACE"'
            or props.scalar("randomRoll") == "true" or any(stage.get(k) for k in
                ("axisRotation", "axisRotation2", "worldSpaceRotation", "viewSpaceRotation", "simulatedAngularMomentum"))):
        return None
    local = np.tile(np.eye(3), (len(ages), 1, 1))
    for name in ("rotation", "rotation2"):
        row = stage.get(name)
        if not row:
            continue
        if (row.scalar("type") != '"PROT_TYPE_EULER"' or float(row.scalar("rotationSpeed", "baseValue", default="0"))
                or row.find("rotationSpeed", "modifiers") or any(n.get("baseQualities") for n in row.children if n.is_block)
                or any(kind != "idParticleScalarModifierLinearRamp" or
                       obj and obj.scalar("functionOf") not in (None, '"FUNCTION_OF_PARTICLE_FRACTION"')
                       for axis in ("pitch", "yaw", "angle") for kind, obj in modifiers(row.get(axis)))):
            if name == "rotation":
                return None
            controls[name] = value(row)
            break
        angles = [sample(name + "." + axis, 0.) for axis in ("pitch", "yaw", "angle")]
        local = np.array([_angle_basis(v) for v in zip(*angles)]) @ local
    # Emitter alignment contributes a Y half-turn. The source vertex stage then inverts the result.
    half_turn = np.diag([-1., 1., -1.])
    pitch, yaw, roll = euler_track(half_turn @ local.transpose(0, 2, 1) @ half_turn)
    return roll, pitch, yaw


def emission_factor(stage, scale, tint):
    strength = float(stage.scalar("systemProperties", "emissive", default="1"))
    factor = 1 + strength * scale * tint
    return factor if stage.scalar("rendering", "useLightAtlas") == "true" else factor * factor


def _fixed_view_z_scale(source):
    """Both authored scale operations act on the same quad axis in the cache and vertex programs."""
    if (source.scalar("systemProperties", "alignment") != '"PALIGN_TYPE_VIEW_EMITTER_Z"'
            or source.get("rotation") or source.get("ribbon")):
        return None
    factors = [source.find("size", key) for key in ("stretch", "alignmentStretch")]
    if any(not field or field.get("modifiers") for field in factors):
        return None
    scale = float(factors[0].scalar("baseValue", default="1")) * float(factors[1].scalar("baseValue", default="1"))
    return scale if scale > 0 else None


def _mean_random(node):
    """Average a uniform draw that the native stage cannot share across all births of one emitter."""
    factors = []
    for kind, obj in modifiers(node):
        if kind == "idParticleScalarModifierRandom":
            lo = float(obj.scalar("min", default="0")) if obj else 0
            hi = float(obj.scalar("max", default="1")) if obj else 1
            factors.append((lo + hi) / 2)
    return float(np.prod(factors))


def attributes(source, target, mesh, tables, folder, scalars, catalog, *, unlit=False):
    controls = {}
    gradient = [pt for pt in items(source.find("color", "color", "colorGradient", "points")) if pt]
    stops = [float(pt.scalar("t", default="0")) for pt in gradient]
    times = set(stops)
    curves = {}
    def collect(node):
        if node.scalar("className") == '"idParticleScalarModifierCurve"':
            obj = node.get("object")
            name = unquote(obj.scalar("curve")) if obj and obj.get("curve") else ""
            if name and name not in curves and obj.scalar("functionOf") in (None, '"FUNCTION_OF_PARTICLE_FRACTION"'):
                try:
                    curves[name] = particle_curve.points(catalog, name)
                    times.update(t for t, v in curves[name])
                except ValueError:
                    pass
        for child in node.children or ():
            if child.is_block:
                collect(child)
    collect(source)
    for field in (("opacity",), ("overbright",), ("erosion", "factor")):
        for kind, obj in modifiers(source.find("color", *field)):
            if kind == "idParticleScalarModifierFadeInOut" and obj:
                times.update((float(obj.scalar("fadeIn", default="0")), 1-float(obj.scalar("fadeOut", default="0"))))
    ages = np.unique([*np.linspace(0., 1., 33), *(t for t in times if 0 < t < 1)])
    def sample(field, default=1.):
        return _scalar(source.find(*field.split(".")), ages, default, scalars, controls, field, curves)
    base = rgba(source.find("color", "color", "initialColor"))
    opacity, over = sample("color.opacity"), sample("color.overbright")
    view_z = None if mesh else _fixed_view_z_scale(source)
    if view_z is not None:
        over *= _mean_random(source.find("color", "overbright"))
    rgb = np.multiply.outer(over * opacity, base[:3])
    points = [rgba(pt.get("color")) for pt in gradient]
    if points:
        rgb *= np.array([np.interp(ages, stops, np.asarray(points)[:, i]) for i in range(3)]).T
    alpha = base[3] * opacity * (np.interp(ages, stops, np.asarray(points)[:, 3]) if points else 1.)
    if unlit:
        emissive = rgba(source.find("emissive", "color", "initialColor"))[:3]
        colours = items(source.find("emissive", "color", "colorGradient", "points"))
        if colours:
            times_e = [float(p.scalar("t", default="0")) for p in colours]
            rgb_e = np.array([rgba(p.get("color"))[:3] for p in colours])
            emissive = emissive * np.array([np.interp(ages, times_e, channel) for channel in rgb_e.T]).T
        rgb *= emission_factor(source, sample("emissive.scale")[:, None], emissive)
    peak = max(1., float(np.max(rgb if unlit else over)))
    coverage_scale = max(1., float(np.max(alpha))) if unlit else 1.
    ca = target.ensure("colorAttributes")
    ca.set("fadeInFraction", "0")
    ca.set("fadeOutFraction", "0")
    colors = ca.ensure("baseColor")
    for i, channel in enumerate((*rgb.T / peak, alpha / coverage_scale)):
        _parameter(colors.ensure(f"baseColor[{i}]"), ages, channel, tables, folder)
    if soft := source.scalar("rendering", "softParticleAlphaScale"):
        # Source zero means a hard intersection. Stock tangent.w multiplies coverage and
        # also introduces a 127-unit near fade below one, even in the custom fragment program.
        ca.set("softParticleAlphaScale", "1" if float(soft) == 0 else soft)
    if camera := source.scalar("rendering", "cameraOffset"):
        target.get("systemProperties").set("cameraOffset", f"{metres_to_units(float(camera)):.8g}")
    offsets = [o for o in items(source.find("offsets", "offsets")) if o]
    for axis, ch in enumerate("xyz"):
        if not any(o.get(ch) for o in offsets):
            continue
        components = [_scalar(o.get(ch), ages, 0., scalars, controls, "offsets."+ch, curves) for o in offsets]
        _parameter(target.ensure("offset").ensure("offset").ensure(f"offset[{axis}]"), ages,
                   metres_to_units(1.) * sum(components), tables, folder)
    sizes = target.ensure("size").ensure("size")
    unit = 1. if mesh else metres_to_units(1.)
    native_angles = _emitter_angles(source, ages, sample, controls)
    represented_stretch = False
    if source.scalar("size", "mode") == '"PSIZE_MODE_3D"':
        for axis in range(3):
            size = sample(f"size.size3D.size3D[{axis}]") * unit
            if axis == 2 and mesh and native_angles is not None:
                size = -size
            _parameter(sizes.ensure(f"size[{axis}]"), ages, size, tables, folder)
    else:
        size = sample("size.size", .02) * unit
        if screen_size(source, mesh) is not None and view_z is None:
            # The native table already carries normalized-age size. Its amplitude must
            # include the source birth range before a per-particle pixel clamp is applied.
            size *= _mean_random(source.find("size", "size"))
        if view_z is not None:
            # The native sprite takes an S half-width and a T/S aspect. The source
            # samples size/stretch at birth and scales S again by alignmentStretch.
            size *= _mean_random(source.find("size", "size")) * view_z
            _parameter(target.ensure("size").ensure("aspectRatio"), ages, np.full_like(ages, 1/view_z), tables, folder)
        if native_angles is not None:
            stretch = sample("size.stretch")
            if mesh:
                for axis, values in enumerate((size * stretch, size, -size)):
                    _parameter(sizes.ensure(f"size[{axis}]"), ages, values, tables, folder)
                represented_stretch = True
            elif np.all(stretch > 0):
                # The source stretches S. The native sprite takes S half-width and T/S aspect.
                size *= stretch
                _parameter(target.ensure("size").ensure("aspectRatio"), ages, 1/stretch, tables, folder)
                represented_stretch = True
        if not mesh or native_angles is None:
            _parameter(sizes.ensure("size[0]"), ages, size, tables, folder)
    if gravity := source.scalar("gravity", "gravity"):
        gravity_block = target.ensure("gravity")
        gravity_block.set("world", "true")
        # 2016's position equation adds g*t*t; the source uses acceleration.
        _parameter(gravity_block.ensure("gravity"), ages, np.full(len(ages), metres_to_units(float(gravity))*.5), tables, folder)
    space = source.scalar("systemProperties", "space")
    if space in ('"PSPACE_TYPE_WORLD_SPACE"', '"PSPACE_TYPE_EMITTER_SPACE"'):
        target.ensure("emissionSpace").set("emitWorldSpace", "true" if space == '"PSPACE_TYPE_WORLD_SPACE"' else "false")
    for field, kp in (("textureFlipS", ("u", "flip")), ("textureFlipT", ("v", "flip")), ("textureRotate", ("rotation",))):
        if (raw := source.scalar("texture", *kp)) and unquote(raw) in enum_names():
            target.get("systemProperties").set(field, raw)
    if animation := source.find("texture", "animation"):
        tex = target.ensure("texAnimation")
        for field in ("type", "numColumns", "numRows", "startFrame", "useRandomRow", "useFrameBlending"):
            if (raw := animation.scalar(field)) and (field != "type" or unquote(raw) in enum_names()):
                tex.set(field, raw)
        if animation.get("rate"):
            _parameter(tex.ensure("rate"), ages, sample("texture.animation.rate"), tables, folder)
    for field in ("color.overbrightHDR", "color.erosion", "emissive", "pivot",
                  "size.alignmentStretch", "size.stretch", "rotation.yaw", "rotation.pitch", "rotation.roll"):
        if row := source.find(*field.split(".")):
            controls[field] = value(row)
    if green_erosion(source):
        slot = target.ensure("genericParm").ensure("genericParm").ensure("genericParm[1]")
        _parameter(slot, ages, sample("color.erosion.factor"), tables, folder)
        controls.pop("color.erosion", None)
    alignment = source.scalar("systemProperties", "alignment")
    if native_angles is not None:
        target.ensure("orientation").set("type", '"POR_XYZ"')
        fields = target.ensure("initialRotation").ensure("initialAngle")
        for i, angles in enumerate(native_angles):
            _parameter(fields.ensure(f"initialAngle[{i}]"), ages, angles, tables, folder)
        for field in ("rotation.yaw", "rotation.pitch", "rotation.roll"):
            controls.pop(field, None)
        if represented_stretch:
            controls.pop("size.stretch", None)
    elif view_z is not None:
        target.ensure("orientation").set("type", '"POR_VIEW_Z"')
        # The shipped upright bounce-pad glow explicitly disables random initial roll.
        angle = target.ensure("initialRotation").ensure("initialAngle").ensure("initialAngle[0]")
        angle.set("val0", "0")
        angle.set("val1", "0")
        controls.pop("size.alignmentStretch", None)
        controls.pop("size.stretch", None)
        controls["view_emitter_z"] = {"width_scale":view_z, "birth_random":"uniform mean"}
    elif alignment and unquote(alignment) != "PALIGN_TYPE_CAMERA":
        controls["systemProperties.alignment"] = unquote(alignment)
    if source.scalar("systemProperties", "immortal") == "true":
        controls["systemProperties.immortal"] = True
    return peak, coverage_scale, controls
