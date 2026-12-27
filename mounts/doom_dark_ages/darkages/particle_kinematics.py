"""Translate particle birth shapes, launch velocities and orientations into the 2016 stage."""

import json
import math

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages import particle_collision
from mounts.doom_dark_ages.darkages.particle_stage import modifiers, screen_size
from mounts.doom_dark_ages.darkages.read.presentation import value
from mounts.sdk.doom2016.effects import particle_motion
from mounts.sdk.doom2016.units import metres_to_units


_SHAPES = {"BOX": "RECT", "BOX_SURFACE": "RECT_SURFACE", "RECT_SURFACE": "RECT_SURFACE",
           "SPHERE": "SPHERE", "SPHERE_SURFACE": "SPHERE_SURFACE",
           "CYLINDER": "CYLINDER", "CYLINDER_SURFACE": "CYLINDER_SURFACE"}
_UNIT = metres_to_units(1.)


def _range(node, default, scalars, limits, key):
    base = float(node.scalar("baseValue", default=str(default))) if node else default
    low = high = base
    for kind, obj in modifiers(node):
        def num(name, reset):
            return float(obj.scalar(name, default=str(reset))) if obj else reset
        if obj and (obj.get("functionOf") or obj.get("seedSource")):
            limits[key + "." + kind] = value(obj)
            continue
        if kind == "idParticleScalarModifierVariance":
            d = num("variance", 0.)
            lower, upper = 1.-d, 1.+d
        elif kind == "idParticleScalarModifierRandom":
            lower, upper = num("min", 0.), num("max", 1.)
        elif kind == "idParticleScalarModifierExternal" and obj:
            lower = upper = scalars.get(unquote(obj.scalar("scalarName")), num("scalarDefault", 1.))
        else:
            limits[key + "." + kind] = value(obj) if obj else {}
            continue
        products = (lower*low, lower*high, upper*low, upper*high)
        low, high = min(products), max(products)
    return low, high


def _parm(block, name, span, scale=1.):
    slot = block.ensure(name)
    slot.set("val0", f"{span[0]*scale:.9g}")
    slot.set("val1", f"{span[1]*scale:.9g}")


def _cone_rotation(axis):
    # The source projects the sampled direction onto the three columns of its orthonormal basis.
    length = math.hypot(*axis)
    x, y, z = (v/length for v in axis)
    if z >= 0:
        w = math.sqrt((1+z)/2)
        return y/(2*w), -x/(2*w), 0., w
    q = math.sqrt((1-z)/2)
    return q, 0., x/(2*q), y/(2*q)


def _distribution(source, out, scalars, limits):
    dist = source.get("spawnDistribution")
    if not dist:
        return
    kind = unquote(dist.scalar("type", default='""')).removeprefix("PDIST_GPU_")
    if kind == "CIRCLE_SURFACE":
        radius = _range(dist.get("majorRadius"), 0., scalars, limits, "spawnDistribution.majorRadius")
        sizes = [radius, radius, (0., 0.)]
        host = "CYLINDER_SURFACE"
        if dist.get("minorRadius"):
            limits["spawnDistribution.minorRadius"] = value(dist.get("minorRadius"))
    elif kind in _SHAPES:
        host = _SHAPES[kind]
        sizes = [_range(dist.find("size", f"size[{i}]"), 0., scalars, limits, f"spawnDistribution.size[{i}]")
                 for i in range(3)]
    else:
        limits["spawnDistribution"] = value(dist)
        return
    target = out.ensure("distribution")
    target.set("type", json.dumps("PDIST_" + host))
    target.set("random", "true")
    for i, span in enumerate(sizes):
        _parm(target.ensure("size"), f"size[{i}]", span, _UNIT)
        if source.get("screenSize"):
            # Source estSpawnBounds can cover only the emitter even when the actual
            # screen-sized sprites are born hundreds of metres from that point.
            extent = max(abs(v) for v in span) * _UNIT
            axis = "xyz"[i]
            for index, sign in enumerate((-1., 1.)):
                corner = out.ensure("bounds").ensure("b").ensure(f"b[{index}]")
                previous = float(corner.scalar(axis, default="0"))
                corner.set(axis, f"{sign * max(previous * sign, extent):.9g}")
    for field in ("velocityScale", "topScale", "tangentSelection", "velocityZ", "orientToSurface"):
        if node := dist.get(field):
            limits["spawnDistribution." + field] = value(node)


def _rotation(source, out, mesh, scalars, limits):
    rotation = source.get("rotation")
    if not rotation or out.scalar("orientation", "type") == '"POR_XYZ"':
        return
    euler = rotation.scalar("type") == '"PROT_TYPE_EULER"'
    native = out.ensure("initialRotation").ensure("initialAngle")
    if mesh and euler:
        for i, axis in enumerate(("angle", "pitch", "yaw")):
            if field := rotation.get(axis):
                _parm(native, f"initialAngle[{i}]", _range(field, 0., scalars, limits, "rotation." + axis))
                limits.pop("rotation." + axis, None)
    elif angle := rotation.get("angle"):
        axis = [float(rotation.scalar("axis", k, default="0")) for k in "xyz"]
        if not mesh or sum(v != 0. for v in axis) == 1:
            i = next((i for i,v in enumerate(axis) if v), 0) if mesh else 0
            sign = -1. if mesh and axis[i] < 0 else 1.
            _parm(native, f"initialAngle[{i}]", _range(angle, 0., scalars, limits, "rotation.angle"), sign)
        else:
            limits["rotation.axisAngle"] = value(rotation)
    if rotation.get("rotationSpeed"):
        limits["rotation.rotationSpeed"] = value(rotation.get("rotationSpeed"))


def apply(source, out, mesh, scalars, limits):
    _distribution(source, out, scalars, limits)
    _rotation(source, out, mesh, scalars, limits)
    motion = particle_motion.Motion()
    for key in ("velocity", "velocityOffset"):
        velocity = source.get(key)
        if not velocity:
            continue
        for i, axis in enumerate("XYZ"):
            if field := velocity.get("offset"+axis):
                span = _range(field, 0., scalars, limits, key+".offset"+axis)
                slots = out.ensure("acceleration").ensure("acceleration")
                slot = f"acceleration[{i}]"
                if slots.get(slot):
                    limits[key+".offset"+axis] = value(field)
                else:
                    _parm(slots, slot, span, _UNIT)
        if velocity.get("alignWithEmitter") and any(velocity.get("offset"+k) for k in "XYZ"):
            limits[key+".alignWithEmitter"] = value(velocity.get("alignWithEmitter"))
    if cone := source.get("velocityCone"):
        speed = _range(cone.get("speed"), 0., scalars, limits, "velocityCone.speed")
        angles = [_range(cone.get(k), 0., scalars, limits, "velocityCone."+k) for k in ("pitchAngle", "yawAngle")]
        axis = tuple(float(cone.scalar("axis", k, default=str(d))) for k,d in zip("xyz", (0.,0.,1.)))
        if not mesh and math.hypot(*axis) > 0 and cone.scalar("alignToEmitter") != "true":
            motion.uniform_volume = True
            motion.cone_speeds = tuple(s*_UNIT for s in speed)
            motion.cone_angles = tuple(math.radians(a) for a,b in angles)
            if axis != (0.,0.,1.) or any(a != b for a,b in angles):
                motion.cone_rotation = _cone_rotation(axis)
                motion.cone_angle_span = tuple(math.radians(b-a) for a,b in angles)
        else:
            limits["velocityCone"] = value(cone)
    if sphere := source.get("velocitySphere"):
        span = _range(sphere.get("radius"), 0., scalars, limits, "velocitySphere.radius")
        ref = max(abs(span[0]), abs(span[1]))
        if not mesh and ref:
            motion.uniform_volume = True
            motion.launch = ref*_UNIT
            motion.ball_scale = tuple(v/ref for v in span)
        elif ref:
            limits["velocitySphere"] = value(sphere)
    if field := source.get("velocityField"):
        # The old drag field remains serialized even when the source wind module is disabled.
        limits["velocityField"] = value(field)
    if acc := source.get("acceleration"):
        spans = [_range(acc.get(k), 0., scalars, limits, "acceleration."+k) for k in "xyz"]
        if all(a==b for a,b in spans) and acc.scalar("alignWithEmitter") != "true":
            motion.accel = tuple(a*_UNIT for a,b in spans)
        else:
            limits["acceleration"] = value(acc)
    particle_collision.apply(source, motion, limits)
    align = unquote(source.scalar("systemProperties", "alignment", default='""'))
    pixels = screen_size(source, mesh)
    if source.get("screenSize") and pixels is None:
        limits["screenSize"] = value(source.get("screenSize"))
    if pixels and align == "PALIGN_TYPE_VELOCITY":
        # An unaccelerated stock aimed builder emits a degenerate strip. The tagged
        # writer receives a complete view quad, then turns it along its simulated velocity.
        out.ensure("orientation").set("type", '"POR_VIEW"')
        limits.pop("systemProperties.alignment", None)
    elif align in ("PALIGN_TYPE_VELOCITY", "PALIGN_TYPE_VELOCITY_STRETCH") and not mesh:
        orient = out.ensure("orientation")
        orient.set("type", '"POR_AIMED"')
        width = float(source.scalar("size", "size", "baseValue", default=".02"))
        # The aimed builder requires a nonzero segment. Its short axis carries the native size over life.
        orient.set("segmentLength", f"{width*_UNIT:.9g}")
        if align.endswith("_STRETCH"):
            stretch = float(source.scalar("size", "stretch", "baseValue", default="1"))
            aligned = source.find("size", "alignmentStretch")
            alignment_scale = float(aligned.scalar("baseValue", default="1")) if aligned else 1.
            # The source vertex shader scales the aligned axis again after stretching it by speed.
            motion.stretch = stretch * alignment_scale * 50 / _UNIT
            if alignment_scale > 0 and aligned and not aligned.get("modifiers"):
                limits.pop("size.alignmentStretch", None)
        limits.pop("systemProperties.alignment", None)
        if source.find("size", "stretch") and not source.find("size", "stretch", "modifiers"):
            limits.pop("size.stretch", None)
    curl = source.get("curlNoise")
    if pixels and curl and {p.key for p in curl.children} <= {"force", "frequency"}:
        force = _range(curl.get("force"), 0., scalars, limits, "curlNoise.force")
        frequency = _range(curl.get("frequency"), 1., scalars, limits, "curlNoise.frequency")
        if force[0] == force[1] and force[0] and frequency[0] == frequency[1] and frequency[0] > 0:
            motion.normalized_curl = True
            motion.noise_strength = force[0] * _UNIT
            motion.noise_scale = .02 * frequency[0] / _UNIT
            limits["curlNoise.field"] = "Normalized source force and frequency; procedural host vortex field"
    if mesh and motion.moves():
        limits["mesh.motion"] = "2016 simulates CPU quads; the native static mesh uses its authored birth shape and gravity"
    elif motion.moves() or motion.stretch:
        gravity = float(source.scalar("gravity", "gravity", default="0"))
        out.remove("gravity")
        motion.accel = (motion.accel[0], motion.accel[1], motion.accel[2] - gravity*_UNIT)
        particle_motion.write(out, motion)
    if source.scalar("spawnDistribution", "type") == '"PDIST_GPU_SPHERE"':
        # The native CPU sphere draws a unit direction. The source also samples
        # an independent cube-root radius, including for unequal or random axes.
        particle_motion.write_volume_birth(out)
    if pixels:
        particle_motion.write_screen_size(out, *pixels, 1., align == "PALIGN_TYPE_VELOCITY")
    for key in ("curlNoise", "drag", "velocityLimit", "parmTransform"):
        if key == "curlNoise" and motion.normalized_curl:
            continue
        if node := source.get(key):
            limits[key] = value(node)
