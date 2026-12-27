"""How a DOOM Eternal NEW-system particle moves, as the forces of Snapmap+'s simulated motion.

Eternal simulates every NEW-system stage on the GPU: its command list builder (FUN_14192c2a0, 25216728) turns the
stage's blocks into commands for the ``gpuparticlesimulate`` program, which sums the forces at each frame's start
and integrates (``v += a dt``, ``p += (v - a dt / 2) dt``).  Read in the builder and in the program
(work/FXC, report R-FXC section 2); checked on the 146 NEW stages of one demon's closure (113 particle decls).

| Eternal block (emitted when)                  | command        | force                                                    |
|---|---|---|
| vortexGridNEW (drag != 0)                     | VORTEXGRID 1   | (factor x N(p x scale + t x speed) - v) x drag           |
| velocityFieldNEW (drag != 0)                  | VELOCITYFIELD 13 | (velocity - v) x drag                                  |
| attractorNEW (factor != 0)                    | ATTRACTOR 15-17 | factor x dir / (1 + d^2 / radius^2): point, axis, plane |
| accelerationNEW                               | ACCELERATION 7 | a (world axes)                                           |
| gravityNEW (gravity != 0)                     | ACCELERATION 7 | (0, 0, -gravity)                                         |
| brownianMotionNEW (factor != 0)               | BROWNIAN 9     | (u - 0.5) x 2 x factor / sqrt(dt) per axis, each frame   |
| vortexNEW (drag != 0)                         | VORTEX 2       | (velocity x axis x r / (1 + r^2 / falloff^2) - v) x drag |
| emitterDragNEW                                | EMITTER_DRAG 47 | (emitter's velocity - v) x drag / (1 + r^2 / radius^2)  |

Defaults are the stage reset's (FUN_141964320): vortex axis (0, 0, 1), falloff 10; vortex grid speed 0.8, scale 1,
factor 10; attractor radius 0.02, position (0, 0, 0.02).  Positions are metres and velocities m/s; the drags, the
vortex's angular speed and the grid's time speed carry no length.

DOOM 2016's CPU stage has none of these but a uniform acceleration and gravity (doom2016/effects/particle_motion.py),
so a stage that carries any is written with Snapmap+'s simulated motion, which is this same arithmetic.  Hard
collision with the scene is carried against the surfaces the product finds under and behind the emitter
(``collision`` below), where Eternal tests the screen's depth.  Not carried, each named in the emit report when a
stage has it: surface flow, the squeeze, collision with the height map, the plane constraint, an attractor on a game-supplied target, the emitter's own velocity in the emitter
drag (taken at rest), acceleration along the emitter's axes, and a modifier on a force's scalar other than the
emitter drag's linear ramp (the base value is used).
"""

from __future__ import annotations

import math

from mounts.sdk.core.decl.decltext import Node, num, unquote
from mounts.sdk.doom2016.effects.particle_motion import Motion

_ATTRACT = {"PATTRACT_TYPE_POINT": 1.0, "PATTRACT_TYPE_AXIS": 2.0, "PATTRACT_TYPE_PLANE": 3.0}


def _n(node: Node | None, key: str, default: float) -> float:
    if node is None:
        return default
    v = num(node.scalar(key)) if node.scalar(key) is not None else None
    return default if v is None else v


def _base(node: Node | None, key: str, default: float) -> float:
    """An idParticleScalar's base value."""
    s = node.get(key) if node is not None else None
    if s is None or not s.is_block:
        return default
    v = num(s.scalar("baseValue")) if s.scalar("baseValue") is not None else None
    return default if v is None else v


def modifiers(scalar: Node | None) -> list[tuple[str, Node]]:
    out = []
    mods = scalar.find("modifiers") if scalar is not None and scalar.is_block else None
    for m in (mods.children if mods else []):
        if m.is_block:
            out.append((unquote(m.scalar("className")) or "", m.get("object") or Node("object", children=[])))
    return out


def variance_range(scalar: Node | None, base: float) -> tuple[float, float]:
    """The range of a NEW scalar per particle.

    ``idParticleScalarModifierVariance`` multiplies by ``1 + variance x (2u - 1)``, u uniform in [0, 1): the value
    runs base x (1 - variance) .. base x (1 + variance) (the modifier's GPU command 0x406 in both the initialise and
    the simulate programs: ``1 + f83(seed) x variance`` with f83 = 2u - 1; its CPU evaluation FUN_141961d20; read).
    ``idParticleScalarModifierRandom`` multiplies by a number drawn between its min and max (command 0x408:
    min + (max - min) x u, into the same register; read): base x min .. base x max.  The decl text leaves a
    default out: min 0, max 1 (inferred from the data: 36 of the 50 such modifiers of one demon's closure write only
    max, on a base of 1)."""
    for cls, obj in modifiers(scalar):
        if cls == "idParticleScalarModifierRandom":
            lo = num(obj.scalar("min")) if obj.scalar("min") is not None else 0.0
            hi = num(obj.scalar("max")) if obj.scalar("max") is not None else 1.0
            return base * (lo or 0.0), base * (1.0 if hi is None else hi)
        if cls == "idParticleScalarModifierVariance":
            v = num(obj.scalar("variance")) or 0.0
            return base * (1 - v), base * (1 + v)
    return base, base


def _mean_size(lo: float, hi: float) -> float:
    """The mean of |x| for x even over lo .. hi."""
    lo, hi = min(lo, hi), max(lo, hi)
    if lo >= 0 or hi <= 0 or hi == lo:
        return abs(lo + hi) / 2.0
    return (lo * lo + hi * hi) / (2.0 * (hi - lo))


def launch_speed(stage: Node) -> float:
    """The mean size of the velocity a NEW stage's particle is born with, m/s: Eternal adds every velocity block
    the stage has (the cone at its speed, a velocity sphere at radius x sqrt(u): two thirds of the radius on
    average, a sphere surface's offset x velocityScale, velocityOffsetNEW), taken here as the root of the summed
    squares of their mean sizes."""
    parts = []
    cone = stage.get("velocityConeNEW")
    if cone is not None and cone.get("speed") is not None:
        parts.append(_mean_size(*variance_range(cone.get("speed"), _base(cone, "speed", 0.0))))
    dist = stage.get("spawnDistributionNEW")
    if dist is not None and unquote(dist.scalar("type") or "") == "PDIST_GPU_SPHERE_SURFACE":
        scale = _n(dist, "velocityScale", 0.0)
        size = dist.find("size", "size[0]")
        if scale and size is not None:
            parts.append(_mean_size(*variance_range(size, _base(dist.get("size"), "size[0]", 0.0))) * abs(scale))
    sph = stage.get("velocitySphereNEW")
    if sph is not None and sph.get("radius") is not None:
        parts.append(2.0 * abs(_base(sph, "radius", 0.0)) / 3.0)
    off = stage.get("velocityOffsetNEW")
    if off is not None:
        parts.append(sum(_base(off, k, 0.0) ** 2 for k in ("offsetX", "offsetY", "offsetZ")) ** 0.5)
    return sum(v * v for v in parts) ** 0.5


def cone_angle(pitch: tuple[float, float], jaw: tuple[float, float]) -> float:
    """DOOM 2016's cone angle (degrees) with the mean polar angle of Eternal's velocity cone.

    Eternal (the initialise program's VEL_CONE, read): with pitch and jaw in radians, m = max((pitch + jaw) / 2,
    0.001) and a point (x, y) uniform in the unit disc, the direction is normalize(x sin(m) pitch, y sin(m) jaw,
    cos(m) m): densest at the axis, reaching m at the disc's rim.  DOOM 2016's PDIR_CONE spreads the polar angle
    evenly from 0 to its angle (the origin function: (2u - 1) x angle).  The two shapes differ; the angle is
    written so the mean polar angle is Eternal's (twice that mean), taken over the stage's pitch and jaw ranges on
    a fixed grid."""
    steps, total, count = 12, 0.0, 0
    for i in range(steps):
        p = math.radians(pitch[0] + (pitch[1] - pitch[0]) * (i + 0.5) / steps)
        for j in range(steps):
            w = math.radians(jaw[0] + (jaw[1] - jaw[0]) * (j + 0.5) / steps)
            m = max((p + w) / 2, 0.001)
            for a in range(8):
                ang = 2 * math.pi * (a + 0.5) / 8
                for k in range(6):
                    r = math.sqrt((k + 0.5) / 6)
                    x, y, z = r * math.cos(ang) * math.sin(m) * p, r * math.sin(ang) * math.sin(m) * w, math.cos(m) * m
                    total += math.atan2(math.hypot(x, y), z)
                    count += 1
    return math.degrees(2 * total / count)


def new_motion(stage: Node, unit: float) -> tuple[Motion, list[str]]:
    """The forces of one NEW-system stage as a ``Motion`` in lengths of ``unit`` per metre (the 2016 unit for the
    port, 1 for Eternal's own metres), and what the stage has that is not carried."""
    m, lost = Motion(), []

    def odd(block: Node | None, key: str, what: str) -> None:
        s = block.get(key) if block is not None else None
        if s is not None and s.is_block and modifiers(s):
            lost.append(what + " modifier (its base value is used)")

    acc = stage.get("accelerationNEW")
    a = [0.0, 0.0, 0.0]
    if acc is not None:
        vec = acc.get("acceleration")
        a = [_n(vec, c, 0.0) * unit for c in "xyz"]
        if (acc.scalar("alignWithEmitter") or "") == "true" and any(a):
            lost.append("acceleration along the emitter's axes (drawn along the world's)")
    g = _n(stage.get("gravityNEW"), "gravity", 0.0)
    a[2] -= g * unit
    m.accel = tuple(a)
    vf = stage.get("velocityFieldNEW")
    drag = _base(vf, "drag", 0.0)
    if drag:
        vec = vf.get("velocity")
        m.wind = tuple(_n(vec, c, 0.0) * unit for c in "xyz")
        m.wind_drag = drag
        odd(vf, "drag", "velocity field drag")
    vx = stage.get("vortexNEW")
    if vx is not None and _n(vx, "drag", 0.0):
        axis = vx.get("axis")
        m.vortex_axis = (_n(axis, "x", 0.0), _n(axis, "y", 0.0), _n(axis, "z", 1.0)) if axis is not None else (0.0, 0.0, 1.0)
        m.vortex_falloff = _n(vx, "falloff", 10.0) * unit
        m.vortex_speed = _n(vx, "velocity", 0.0)
        m.vortex_drag = _n(vx, "drag", 0.0)
    br = stage.get("brownianMotionNEW")
    if br is not None and _base(br, "factor", 0.0):
        m.brownian = _base(br, "factor", 0.0) * unit
        odd(br, "factor", "brownian factor")
    vg = stage.get("vortexGridNEW")
    if vg is not None and _base(vg, "drag", 0.0):
        m.noise_speed = _n(vg, "speed", 0.8)
        m.noise_scale = _base(vg, "scale", 1.0) / unit
        m.noise_drag = _base(vg, "drag", 0.0)
        m.noise_strength = _base(vg, "factor", 10.0) * unit
        for key in ("scale", "drag", "factor"):
            odd(vg, key, "vortex grid " + key)
    at = stage.get("attractorNEW")
    if at is not None and _n(at, "factor", 0.0):
        kind = unquote(at.scalar("type") or "")
        if kind in _ATTRACT:
            pos = at.get("position")
            p = (_n(pos, "x", 0.0), _n(pos, "y", 0.0), _n(pos, "z", 0.02)) if pos is not None else (0.0, 0.0, 0.02)
            m.attract_kind = _ATTRACT[kind]
            m.attract_strength = _n(at, "factor", 0.0) * unit
            m.attract_radius = _n(at, "radius", 0.02) * unit
            m.attract_at = tuple(c * unit for c in p) if kind == "PATTRACT_TYPE_POINT" else p
        elif kind:
            lost.append("attractor %s" % kind)
    ed = stage.get("emitterDragNEW")
    if ed is not None and (_base(ed, "drag", 0.0) or modifiers(ed.get("drag"))):
        d = _base(ed, "drag", 0.0)
        d0 = d1 = d
        for cls, obj in modifiers(ed.get("drag")):
            if cls == "idParticleScalarModifierLinearRamp" and obj.scalar("functionOf") is None:
                d0, d1 = d * (num(obj.scalar("initialValue") or "0") or 0.0), d * (num(obj.scalar("finalValue") or "0") or 0.0)
            else:
                lost.append("emitter drag %s (its base value is used)" % cls)
        m.emitter_drag0, m.emitter_drag1 = d0, d1
        m.emitter_drag_radius = _base(ed, "influenceRadius", 0.0) * unit
        if d0 or d1:
            lost.append("the emitter's own velocity in the emitter drag (taken at rest)")
    col = stage.get("collisionNEW")
    mode = unquote(col.scalar("collisionMode") or "") if col is not None else ""
    if mode == "PCOLLISION_MODE_HARD_COLLISION" and (col.scalar("collisionResponse") or "true") == "true":
        collision(m, col, unit)
        lost.append("collision with the scene's depth (drawn against the surfaces under and behind the emitter)")
    elif mode and mode != "PCOLLISION_MODE_NONE":
        lost.append("collision with the scene (%s)" % mode.replace("PCOLLISION_MODE_", "").lower())
    if col is not None and (col.scalar("collideWithHeightMap") or "") == "true":
        lost.append("collision with the height map")
    if col is not None and _n(col, "squeezeAmplitude", 0.0):
        lost.append("the squeeze on collision")
    pc = stage.get("planeConstraintNEW")
    if pc is not None and (pc.scalar("enabled") or "") == "true":
        lost.append("plane constraint")
    vi = stage.get("velocityInheritNEW")
    if vi is not None and _n(vi, "factor", 0.0):
        lost.append("the emitter's velocity inherited at birth (x %g)" % _n(vi, "factor", 0.0))
    return m, lost


def collision(m: Motion, col: Node, unit: float) -> None:
    """DOOM Eternal's hard collision (``collisionNEW``, mode PCOLLISION_MODE_HARD_COLLISION) as the product's.

    The builder FUN_14192c2a0 (25216728, read) emits COLLISION_TEST 10 {minimalLifeTime, thickness, depthOffset}
    when the mode is HARD, COLLISION_RESPONSE 11 {elasticity, restitution, squeeze} when ``collisionResponse`` is
    set, and COLLISION_KILL 12 {penetrationThreshold, velocityThreshold} when ``kill`` is set; the simulate program
    tests the place one step ahead against the screen's depth, reflects the velocity on the depth's normal and
    kills a particle at rest on the surface (report R-FXD section 1).  Defaults are the stage reset's
    (FUN_141964320, read): thickness 2 m, elasticity and restitution 0.5, kill true, penetrationThreshold 0.02 m,
    velocityThreshold 0.1407 m/s, depthOffset and minimalLifeTime 0.  Checked on the 56 colliding stages of one
    demon's closure (all HARD; 3 with flowDrag, unused in that mode)."""
    m.collide_thickness = _n(col, "thickness", 2.0) * unit
    m.collide_offset = _n(col, "depthOffset", 0.0) * unit
    m.collide_min_life = _n(col, "minimalLifeTime", 0.0)
    m.collide_elasticity = _n(col, "elasticity", 0.5)
    m.collide_restitution = _n(col, "restitution", 0.5)
    if (col.scalar("kill") or "true") == "true":
        m.collide_penetration = _n(col, "penetrationThreshold", 0.02) * unit
        m.collide_speed = _n(col, "velocityThreshold", 0.1407) * unit
    else:
        m.collide_penetration = m.collide_speed = 0.0


def forces(m: Motion) -> list[str]:
    """The names of the forces a motion has, for the emit report and the audit."""
    out = []
    if m.vortex_drag:
        out.append("vortex")
    if m.noise_drag:
        out.append("vortex grid")
    if m.wind_drag:
        out.append("drag")
    if m.brownian:
        out.append("brownian")
    if m.attract_kind and m.attract_strength:
        out.append("attractor")
    if m.emitter_drag0 or m.emitter_drag1:
        out.append("emitter drag")
    if any(m.accel):
        out.append("acceleration")
    if m.collides():
        out.append("collision")
    return out
