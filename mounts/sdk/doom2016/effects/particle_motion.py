"""Simulated motion for a DOOM 2016 CPU particle stage: Snapmap+'s particle-motion capability, as data.

DOOM 2016 places a CPU particle in closed form (birth place, straight flight, a uniform acceleration, gravity, a
custom path added on top; its origin function, VK 0x19B8080: read).  It has no term that turns a particle around
an axis, slows it by its own velocity or shakes it.  Snapmap+ integrates a particle's flight from its birth for a
stage that asks (the product's ``src/backend/particlemotion.h``): the stage writes ``vectorFieldGPU.repeat = true``
and its motion into the GPU blocks a CPU stage never reads.  None of the 9,834 CPU stages DOOM 2016 ships writes
``vectorFieldGPU`` (census of both resource containers, 2026-11-16).

This module is the 2016 side of that contract and knows no source game:

- ``Motion``: one stage's forces, lengths in world units, times in seconds.
- ``write(stage, motion)`` / ``read(stage)``: the decl keys (the table in ``particlemotion.h``).
- ``run(motion, frame, seed, age, life, p0, v0)``: the product's integrator, the same arithmetic as
  ``particlemotion_sim.c`` (change both together): all forces summed at a step's start, ``v += a dt``,
  ``p += (v - a dt / 2) dt``; the step is life / 96 held between 1/60 s and 0.05 s; a step's random numbers come
  from the particle's seed and the step's index.

**Collision with the scene.** A stage whose ``colorGPU.fadeColor.x`` (the collision's thickness, units) is over 0
collides with the planes the product finds for its emitter (``particlemotion_planes.c``: the surface under the
emitter and the one behind it, found by the engine's own trace on the game thread; ``run(..., planes=...)`` here).
Each step, after the forces are summed and before the integrate, DOOM Eternal's COLLISION_TEST, RESPONSE and KILL
(its ``gpuparticlesimulate`` commands 10, 11 and 12, read; the depth buffer's surface is the plane here): the place
one step ahead, ``q = p + v dt``, is behind a plane by less than the thickness (after ``depthOffset``) and the
particle is older than ``minimalLifeTime``: it steps back, ``p -= v dt``; its velocity is reflected and times the
elasticity, then loses ``(1 - restitution)`` of its part along the normal; with ``kill`` it dies when its depth
behind the plane is under ``penetrationThreshold`` and its speed under ``velocityThreshold``.  The keys:

  colorGPU.fadeColor        x thickness (units; over 0: the stage collides), y minimal life time (s),
                            z penetration threshold (units), w velocity threshold (units / s; 0: never killed)
  physicsGPU.elasticity     the reflected velocity's factor (the stage reset's 0.5, as Eternal's default)
  physicsGPU.restitution    the share of the normal part kept (the reset's 0.5, as Eternal's)
  systemPropertiesGPU.timeOffset   the depth offset (units)

**Children at their parent's place** (``Motion.family``, ``systemPropertiesGPU.emissionTime``): -1 marks a parent
stage, whose particles take the product's random numbers; 1000 + d a child of the stage d places away in the same
decl, each child particle k drawn where parent k mod the parent's count was at the child's birth (the product's
``particlemotion.h``; ``family_link`` below is its arithmetic). Both are written in world axes.

A CPU stage never reads these blocks (the stage reset writes fadeColor (0, 0, 0, 0) and timeOffset 0, VK
0x1418EDD30, read).  The product tests a particle against the scene in world axes, which the game builds only for a
stage whose flag bit 0x02 is set (the context builder VK 0x1419BA6F0, read). That bit is ``isTransparencySorted``,
which the game derives from the stage's material ("derived from material (this material requires surfaces to be
transparency sorted)", its reflection's help text, VK 0x1425C2690), not from the decl: R-GK5 wrote the key and read
the bit 0 at the detour, so it is not written. A stage in its model's axes is simulated in them, with the fx item's
scale the product takes from the context builder (``particlemotion.c``, R-GK5); it is drawn without collision.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, fields

from mounts.sdk.core.decl.decltext import Node, num
from mounts.sdk.doom2016.decls.build import block, kv

M32 = 0xFFFFFFFF


@dataclass
class Motion:
    accel: tuple = (0.0, 0.0, 0.0)            # world axes, units / s^2 (gravity included)
    wind: tuple = (0.0, 0.0, 0.0)             # the air's velocity, world axes, units / s
    wind_drag: float = 0.0                    # 1 / s
    vortex_axis: tuple = (0.0, 0.0, 0.0)      # emitter axes, not normalised
    vortex_falloff: float = 0.0               # units
    vortex_speed: float = 0.0                 # 1 / s
    vortex_drag: float = 0.0                  # 1 / s
    noise_speed: float = 0.0                  # the field's speed in time
    noise_scale: float = 0.0                  # 1 / units
    noise_drag: float = 0.0                   # 1 / s
    noise_strength: float = 0.0               # units / s
    brownian: float = 0.0                     # units / s^1.5
    stretch: float = 0.0                      # s / unit: an aimed quad's length x speed x this
    attract_kind: float = 0.0                 # 0 none, 1 point, 2 axis, 3 plane
    attract_strength: float = 0.0             # units / s^2
    attract_radius: float = 0.0               # units
    attract_at: tuple = (0.0, 0.0, 0.0)       # emitter axes
    emitter_drag0: float = 0.0                # 1 / s at birth
    emitter_drag1: float = 0.0                # 1 / s at death
    emitter_drag_radius: float = 0.0          # units
    launch: float = 0.0                       # units / s: a velocity in a random direction, this x sqrt(u), at birth
    launch_lo: float = 0.0                    # the launch velocity is multiplied by a number drawn between these two,
    launch_hi: float = 0.0                    # once per particle (both 0: as launched)
    collide_thickness: float = 0.0            # units: over 0, the particle collides with the scene's planes
    collide_min_life: float = 0.0             # s: younger particles pass through
    collide_penetration: float = 0.0          # units: killed at rest when this close behind the surface
    collide_speed: float = 0.0                # units / s: ... and slower than this (0: never killed)
    collide_elasticity: float = 0.5           # the reflected velocity's factor
    collide_restitution: float = 0.5          # the share of the normal part kept
    collide_offset: float = 0.0               # units: the depth offset
    family: float = 0.0                       # -1 a parent; 1000 + d a child of the stage d away (0: neither)
    uniform_volume: bool = False              # launch radius follows cbrt(u) inside a uniform volume
    cone_angles: tuple = (0., 0.)             # elliptical opening on the two horizontal axes, radians
    cone_speeds: tuple = (0., 0.)             # independent speed along the cone direction, units/s
    ball_scale: tuple = (1., 1.)              # independent multipliers on the launch radius
    cone_rotation: tuple | None = None        # emitter-local rotation of the cone, quaternion XYZW
    cone_angle_span: tuple = (0., 0.)         # independent variation above each minimum angle, radians
    parent_velocity: float = 0.0              # share of the parent's velocity at the child's birth
    normalized_curl: bool = False             # tagged screen quad, constant acceleration along a spatial curl field

    def collides(self) -> bool:
        return self.collide_thickness > 0

    def moves(self) -> bool:
        """Whether any force is on (a stage with none needs no simulation)."""
        return bool(any(self.accel) or self.wind_drag or self.vortex_drag or self.noise_drag or self.normalized_curl or self.brownian or self.launch or any(self.cone_speeds)
                    or self.launch_lo or self.launch_hi or self.collides()
                    or (self.attract_kind and self.attract_strength and self.attract_radius > 0)
                    or ((self.emitter_drag0 or self.emitter_drag1) and self.emitter_drag_radius > 0))


@dataclass
class Frame:
    """The emitter a particle belongs to: its origin and axes in the world."""
    origin: tuple = (0.0, 0.0, 0.0)
    x: tuple = (1.0, 0.0, 0.0)
    y: tuple = (0.0, 1.0, 0.0)
    z: tuple = (0.0, 0.0, 1.0)


def _g(x: float) -> str:
    text = "%.6f" % x
    text = text.rstrip("0").rstrip(".") if "." in text else text
    return "0" if text in ("-0", "") else text


def _vec(key: str, names: str, values) -> Node:
    return block(key, *[kv(n, _g(v)) for n, v in zip(names, values)])


def write_volume_birth(stage: Node) -> None:
    """Sample the interior of the native distribution's three semiaxes for each CPU particle."""
    if stage.scalar("distribution", "type") != '"PDIST_SPHERE"':
        raise ValueError("Volume births require a native sphere distribution")
    stage.ensure("colorGPU").set("initialOverbright", "-32766")


def write_screen_size(stage: Node, minimum: float, maximum: float, depth_ratio: float, velocity_aligned: bool) -> None:
    """Ask the existing CPU vertex writer to clamp this view quad at the native render height."""
    if not 0 <= minimum <= maximum or maximum <= 0 or depth_ratio <= 0:
        raise ValueError("Invalid particle screen-size interval or aspect")
    stage.ensure("texAnimationGPU").set("startFrame", "-32767")
    colour = stage.ensure("colorGPU")
    colour.remove("finalColor")
    colour.children.append(_vec("finalColor", "xyzw", (minimum, maximum, depth_ratio, float(velocity_aligned))))


def write(stage: Node, m: Motion) -> None:
    """Write a stage's motion into its GPU blocks (replacing any the stage has)."""
    for key in ("vectorFieldGPU", "accelerationGPU", "velocityGPU", "distributionGPU", "geometryGPU", "physicsGPU",
                "systemPropertiesGPU", "colorGPU", "isTransparencySorted"):   # an old emit's sorted key goes too
        old = stage.get(key)
        if old is not None:
            stage.children.remove(old)
    pyr = ("pitch", "yaw", "roll")
    stage.children.append(block(
        "vectorFieldGPU",
        _vec("offset", "xyz", m.vortex_axis),
        _vec("initialRotation", pyr, (m.vortex_falloff, m.vortex_speed, m.vortex_drag)),
        _vec("initialRotationVariation", pyr, (m.noise_speed, m.noise_scale, -1. if m.normalized_curl else m.noise_drag)),
        _vec("rotationSpeed", pyr, (m.noise_strength, m.brownian, m.stretch)),
        _vec("rotationSpeedVariation", pyr, (m.attract_kind, m.attract_strength, m.attract_radius)),
        kv("tightness", _g(m.wind_drag)),
        kv("repeat", "true")))
    if m.uniform_volume:
        stage.get("vectorFieldGPU").set("strength", "0.333333333")
    if any(m.accel):
        stage.children.append(block("accelerationGPU", _vec("acceleration", "xyz", m.accel)))
    if any(m.wind):
        stage.children.append(block("velocityGPU", _vec("offset", "xyz", m.wind)))
    if any(m.attract_at):
        stage.children.append(block("distributionGPU", _vec("offset", "xyz", m.attract_at)))
    if m.emitter_drag0 or m.emitter_drag1:
        stage.children.append(block("geometryGPU", _vec("sizeVariation", "xy", (m.emitter_drag0, m.emitter_drag1))))
    if m.uniform_volume:
        geometry = stage.ensure("geometryGPU")
        geometry.children.extend((_vec("sizeInitial", "xy", m.cone_angles), _vec("sizeFinal", "xy", m.cone_speeds)))
        oriented = m.cone_rotation is not None
        stage.ensure("velocityGPU").children.append(_vec("scale", "xyz", (*m.ball_scale, -1. if oriented else 1.)))
        if oriented:
            stage.get("vectorFieldGPU").children.append(_vec("scale", "xyz", m.cone_rotation[:3]))
            stage.ensure("distributionGPU").children.append(_vec("scale", "xyz", (*m.cone_angle_span, m.cone_rotation[3])))
    physics = []
    if m.parent_velocity:
        physics += [kv("useCollisionDetecion", "true"), kv("mass", _g(m.parent_velocity))]
    if m.emitter_drag_radius:
        physics.append(kv("massVariation", _g(m.emitter_drag_radius)))
    if m.collides():
        physics += [kv("restitution", _g(m.collide_restitution)), kv("elasticity", _g(m.collide_elasticity))]
    if physics:
        stage.children.append(block("physicsGPU", *physics))
    system = []
    if m.launch or m.launch_lo or m.launch_hi:
        system.append(_vec("boundsExpansion", "xyz", (m.launch, m.launch_lo, m.launch_hi)))
    if m.collides() and m.collide_offset:
        system.append(kv("timeOffset", _g(m.collide_offset)))
    if m.family:
        system.append(kv("emissionTime", _g(m.family)))
    if system:
        stage.children.append(block("systemPropertiesGPU", *system))
    if m.collides():
        stage.children.append(block("colorGPU", _vec("fadeColor", "xyzw", (
            m.collide_thickness, m.collide_min_life, m.collide_penetration, m.collide_speed))))


# The channel, field by field: each GPU key a stage with simulated motion writes, the ``Motion`` field it carries and
# that field's quantity in 2016's units (the table in the product's ``particlemotion.h``). These keys are 2016's own
# GPU-stage keys, which a CPU stage never reads, so what they hold on such a stage is the product's quantity, not the
# one 2016's GPU stages give the same name (an angle, a colour, a bounds expansion): a check that judges a stage's
# numbers by the stock values of their key judges these by this table instead (doomforge.doom2016.checks).
CHANNEL = {
    "vectorFieldGPU.offset.x": ("vortex_axis", "axis"), "vectorFieldGPU.offset.y": ("vortex_axis", "axis"),
    "vectorFieldGPU.offset.z": ("vortex_axis", "axis"),
    "vectorFieldGPU.initialRotation.pitch": ("vortex_falloff", "units"),
    "vectorFieldGPU.initialRotation.yaw": ("vortex_speed", "1/s"),
    "vectorFieldGPU.initialRotation.roll": ("vortex_drag", "1/s"),
    "vectorFieldGPU.initialRotationVariation.pitch": ("noise_speed", "factor"),
    "vectorFieldGPU.initialRotationVariation.yaw": ("noise_scale", "1/units"),
    "vectorFieldGPU.initialRotationVariation.roll": ("noise_drag", "1/s"),
    "vectorFieldGPU.rotationSpeed.pitch": ("noise_strength", "units/s"),
    "vectorFieldGPU.rotationSpeed.yaw": ("brownian", "units/s^1.5"),
    "vectorFieldGPU.rotationSpeed.roll": ("stretch", "s/units"),
    "vectorFieldGPU.rotationSpeedVariation.pitch": ("attract_kind", "kind"),
    "vectorFieldGPU.rotationSpeedVariation.yaw": ("attract_strength", "units/s^2"),
    "vectorFieldGPU.rotationSpeedVariation.roll": ("attract_radius", "units"),
    "vectorFieldGPU.tightness": ("wind_drag", "1/s"),
    "vectorFieldGPU.strength": ("uniform_volume", "radial exponent"),
    "geometryGPU.sizeInitial.x": ("cone_angles", "radians"), "geometryGPU.sizeInitial.y": ("cone_angles", "radians"),
    "geometryGPU.sizeFinal.x": ("cone_speeds", "units/s"), "geometryGPU.sizeFinal.y": ("cone_speeds", "units/s"),
    "velocityGPU.scale.x": ("ball_scale", "factor"), "velocityGPU.scale.y": ("ball_scale", "factor"),
    "velocityGPU.scale.z": ("cone_rotation", "opt-in"),
    "vectorFieldGPU.scale.x": ("cone_rotation", "quaternion"), "vectorFieldGPU.scale.y": ("cone_rotation", "quaternion"),
    "vectorFieldGPU.scale.z": ("cone_rotation", "quaternion"), "distributionGPU.scale.z": ("cone_rotation", "quaternion"),
    "distributionGPU.scale.x": ("cone_angle_span", "radians"), "distributionGPU.scale.y": ("cone_angle_span", "radians"),
    "accelerationGPU.acceleration.x": ("accel", "units/s^2"), "accelerationGPU.acceleration.y": ("accel", "units/s^2"),
    "accelerationGPU.acceleration.z": ("accel", "units/s^2"),
    "velocityGPU.offset.x": ("wind", "units/s"), "velocityGPU.offset.y": ("wind", "units/s"),
    "velocityGPU.offset.z": ("wind", "units/s"),
    "distributionGPU.offset.x": ("attract_at", "units"), "distributionGPU.offset.y": ("attract_at", "units"),
    "distributionGPU.offset.z": ("attract_at", "units"),
    "geometryGPU.sizeVariation.x": ("emitter_drag0", "1/s"), "geometryGPU.sizeVariation.y": ("emitter_drag1", "1/s"),
    "physicsGPU.massVariation": ("emitter_drag_radius", "units"),
    "physicsGPU.mass": ("parent_velocity", "factor"),
    "physicsGPU.useCollisionDetecion": ("parent_velocity", "opt-in"),
    "physicsGPU.restitution": ("collide_restitution", "factor"),
    "physicsGPU.elasticity": ("collide_elasticity", "factor"),
    "systemPropertiesGPU.boundsExpansion.x": ("launch", "units/s"),
    "systemPropertiesGPU.boundsExpansion.y": ("launch_lo", "factor"),
    "systemPropertiesGPU.boundsExpansion.z": ("launch_hi", "factor"),
    "systemPropertiesGPU.timeOffset": ("collide_offset", "units"),
    "systemPropertiesGPU.emissionTime": ("family", "link"),
    "colorGPU.fadeColor.x": ("collide_thickness", "units"), "colorGPU.fadeColor.y": ("collide_min_life", "s"),
    "colorGPU.fadeColor.z": ("collide_penetration", "units"), "colorGPU.fadeColor.w": ("collide_speed", "units/s"),
}


def channel_paths(stage: Node) -> dict[str, tuple[str, str]]:
    """The keys below ``stage`` that carry the product's motion (``CHANNEL``), with what they carry; empty for a stage
    that does not ask for simulated motion (a GPU stage, or one without ``vectorFieldGPU.repeat``), whose GPU keys are
    2016's own."""
    return dict(CHANNEL) if read(stage) is not None else {}


def _f(stage: Node, *path) -> float:
    cur = stage
    for p in path[:-1]:
        cur = cur.get(p) if cur is not None and cur.is_block else None
    if cur is None or not cur.is_block:
        return 0.0
    return num(cur.scalar(path[-1]) or "0") or 0.0


def read(stage: Node) -> Motion | None:
    """The motion a stage asks for, as the product reads it; None when it does not ask."""
    if (stage.scalar("gpuStage") or "") == "true" or (stage.scalar("vectorFieldGPU", "repeat") or "") != "true":
        return None
    v = lambda *path, names="xyz": tuple(_f(stage, *path, n) for n in names)
    pyr = ("pitch", "yaw", "roll")
    f, s, d = v("vectorFieldGPU", "initialRotation", names=pyr)
    ns, nc, nd = v("vectorFieldGPU", "initialRotationVariation", names=pyr)
    curl = nd == -1. and _f(stage, "texAnimationGPU", "startFrame") == -32767.
    nstr, brown, stretch = v("vectorFieldGPU", "rotationSpeed", names=pyr)
    ak, astr, arad = v("vectorFieldGPU", "rotationSpeedVariation", names=pyr)
    e0, e1 = v("geometryGPU", "sizeVariation", names="xy")
    ct, cl, cp, cs = v("colorGPU", "fadeColor", names="xyzw")
    phys = stage.get("physicsGPU")
    el = _f(stage, "physicsGPU", "elasticity") if phys is not None and phys.get("elasticity") is not None else 0.5
    rs = _f(stage, "physicsGPU", "restitution") if phys is not None and phys.get("restitution") is not None else 0.5
    volume = math.isclose(_f(stage, "vectorFieldGPU", "strength"), 1/3, rel_tol=1e-7)
    oriented = volume and _f(stage, "velocityGPU", "scale", "z") == -1.
    return Motion(v("accelerationGPU", "acceleration"), v("velocityGPU", "offset"), _f(stage, "vectorFieldGPU", "tightness"),
                  v("vectorFieldGPU", "offset"), f, s, d, ns, nc, 0. if curl else nd, nstr, brown, stretch, ak, astr, arad,
                  v("distributionGPU", "offset"), e0, e1, _f(stage, "physicsGPU", "massVariation"),
                  *v("systemPropertiesGPU", "boundsExpansion"),
                  collide_thickness=ct, collide_min_life=cl, collide_penetration=cp, collide_speed=cs,
                  collide_elasticity=el, collide_restitution=rs,
                  collide_offset=_f(stage, "systemPropertiesGPU", "timeOffset"),
                  family=_f(stage, "systemPropertiesGPU", "emissionTime"),
                  parent_velocity=_f(stage, "physicsGPU", "mass") if stage.scalar("physicsGPU", "useCollisionDetecion") == "true" else 0.,
                  uniform_volume=volume, normalized_curl=curl,
                  cone_angles=v("geometryGPU", "sizeInitial", names="xy") if volume else (0., 0.),
                  cone_speeds=v("geometryGPU", "sizeFinal", names="xy") if volume else (0., 0.),
                  ball_scale=v("velocityGPU", "scale", names="xy") if volume else (1., 1.),
                  cone_rotation=(*v("vectorFieldGPU", "scale"), _f(stage, "distributionGPU", "scale", "z")) if oriented else None,
                  cone_angle_span=v("distributionGPU", "scale", names="xy") if oriented else (0., 0.))


# ------------------------------------------------------------------------------------------------ the integrator
def step_of(life: float) -> float:
    h = life / 96.0
    if not h >= 1.0 / 60.0:
        h = 1.0 / 60.0
    return min(h, 0.05)


def _mix(x: int) -> int:
    x &= M32
    x ^= x >> 16
    x = (x * 0x7FEB352D) & M32
    x ^= x >> 15
    x = (x * 0x846CA68B) & M32
    x ^= x >> 16
    return x


def uniform(seed: int, step: int, axis: int) -> float:
    """The product's random number in [0, 1) for a particle's seed, a step and an axis."""
    return (_mix((seed & M32) ^ _mix((step * 3 + axis + 0x9E3779B9) & M32)) >> 8) / 16777216.0


def launch_velocity(m: Motion, seed: int, v0, frame: Frame | None = None) -> list:
    """A particle's launch velocity with the stage's launch ball added (the product's ``sh_motion_launch``)."""
    v = list(v0)
    if m.launch_lo or m.launch_hi:
        s = m.launch_lo + (m.launch_hi - m.launch_lo) * uniform(seed, 0x7FFFFFFE, 0)
        v = [c * s for c in v]
    if m.uniform_volume and any(m.cone_speeds):
        pitch, yaw = m.cone_angles
        if m.cone_rotation is not None:
            pitch += m.cone_angle_span[0] * uniform(seed, 0x7FFFFFFB, 0)
            yaw += m.cone_angle_span[1] * uniform(seed, 0x7FFFFFFB, 1)
        angle = max((pitch + yaw)/2, .001)
        azimuth = 2*math.pi*uniform(seed, 0x7FFFFFFD, 0)
        disc = math.sqrt(uniform(seed, 0x7FFFFFFD, 1))*math.sin(angle)
        direction = (disc*math.cos(azimuth)*pitch, disc*math.sin(azimuth)*yaw, angle*math.cos(angle))
        if m.cone_rotation is not None:
            x, y, z, w = m.cone_rotation
            a, b, c = direction
            u, v1, t = 2*(y*c-z*b), 2*(z*a-x*c), 2*(x*b-y*a)
            direction = (a+w*u+y*t-z*v1, b+w*v1+z*u-x*t, c+w*t+x*v1-y*u)
            if frame is not None:
                direction = _world(frame, direction)
        speed = m.cone_speeds[0] + (m.cone_speeds[1]-m.cone_speeds[0])*uniform(seed, 0x7FFFFFFD, 2)
        if norm := math.hypot(*direction):
            v = [base + d*speed/norm for base, d in zip(v, direction)]
    if m.launch:
        a = 2 * math.pi * uniform(seed, 0x7FFFFFFF, 0)
        z = 2 * uniform(seed, 0x7FFFFFFF, 1) - 1
        k = math.sqrt(1 - z * z)
        u = uniform(seed, 0x7FFFFFFF, 2)
        s = m.launch * (math.cbrt(u) if m.uniform_volume else math.sqrt(u))
        if m.uniform_volume and any(m.ball_scale):
            s *= m.ball_scale[0] + (m.ball_scale[1]-m.ball_scale[0])*uniform(seed, 0x7FFFFFFC, 0)
        v = [v[0] + k * math.cos(a) * s, v[1] + k * math.sin(a) * s, v[2] + z * s]
    return v


def _fract(x: float) -> float:
    return x - math.floor(x)


def noise(q) -> tuple:
    """DOOM Eternal's vortex noise (its simulation program's cell function), which the product evaluates."""
    c = [math.floor(v) for v in q]
    f = [q[i] - c[i] - 0.5 for i in range(3)]
    p = [_fract(c[0] * 0.1031), _fract(c[1] * 0.1030), _fract(c[2] * 0.0973)]
    d = p[0] * (p[1] + 19.19) + p[1] * (p[0] + 19.19) + p[2] * (p[2] + 19.19)
    p = [v + d for v in p]
    g = [(_fract((p[0] + p[1]) * p[2]) - 0.5) * 2, (_fract((p[0] + p[2]) * p[1]) - 0.5) * 2,
         (_fract((p[1] + p[2]) * p[0]) - 0.5) * 2]
    len2 = f[0] * f[0] + f[1] * f[1] + f[2] * f[2]
    w = 1.56668 * (1 - len2) ** 3 if len2 <= 1.0 else 0.0
    return ((g[1] * f[2] - g[2] * f[1]) * w, (g[2] * f[0] - g[0] * f[2]) * w, (g[0] * f[1] - g[1] * f[0]) * w)


def _world(fr: Frame, l) -> list:
    return [fr.x[i] * l[0] + fr.y[i] * l[1] + fr.z[i] * l[2] for i in range(3)]


def scale_of(factors) -> float:
    """The emitter's scale from the lengths of the three axes the game's origin function applies, which carry it
    (``sh_motion_scale``): the largest, 1 when they are not a scale."""
    s = max(factors)
    return s if 0.001 < s < 1000.0 else 1.0


def has_force(m: Motion) -> bool:
    """Whether any force depends on the particle's place or velocity (without one the flight is a closed form)."""
    return bool(m.noise_drag or m.wind_drag or m.brownian or m.vortex_drag
                or (m.attract_kind >= 0.5 and m.attract_strength and m.attract_radius > 0)
                or ((m.emitter_drag0 or m.emitter_drag1) and m.emitter_drag_radius > 0))


def collide(m: Motion, planes, t: float, dt: float, scale: float, p: list, v: list) -> bool:
    """DOOM Eternal's COLLISION_TEST, RESPONSE and KILL against the first plane the next step would cross (a plane is
    ``(n, d)``: unit normal n, the open side n.x >= d). Changes p and v in place; True when the particle dies."""
    if not m.collides() or not planes or t < m.collide_min_life:
        return False
    for n, d in planes:
        q = [p[i] + v[i] * dt * scale for i in range(3)]
        s = n[0] * q[0] + n[1] * q[1] + n[2] * q[2] - d + m.collide_offset
        if not (s < 0.0 and s > -m.collide_thickness):
            continue
        for i in range(3):
            p[i] -= v[i] * dt * scale
        k = 2.0 * (v[0] * n[0] + v[1] * n[1] + v[2] * n[2])
        r = [(v[i] - k * n[i]) * m.collide_elasticity for i in range(3)]
        k = (1.0 - m.collide_restitution) * (r[0] * n[0] + r[1] * n[1] + r[2] * n[2])
        for i in range(3):
            v[i] = r[i] - n[i] * k
        return (m.collide_speed > 0 and -s < m.collide_penetration
                and v[0] * v[0] + v[1] * v[1] + v[2] * v[2] < m.collide_speed * m.collide_speed)
    return False


def _one(m: Motion, fr: Frame, seed: int, index: int, t: float, dt: float, life: float, p: list, v: list,
         scale: float = 1.0, planes=()) -> bool:
    a = list(m.accel)
    r = [p[i] - fr.origin[i] for i in range(3)]
    if m.normalized_curl:
        n = noise([v * m.noise_scale for v in p])
        length = math.hypot(*n)
        if length > 1.e-8:
            for i in range(3):
                a[i] += m.noise_strength * n[i] / length
    elif m.noise_drag:
        n = noise([p[i] * m.noise_scale + t * m.noise_speed for i in range(3)])
        for i in range(3):
            a[i] += (n[i] * m.noise_strength - v[i]) * m.noise_drag
    if m.wind_drag:
        for i in range(3):
            a[i] += (m.wind[i] - v[i]) * m.wind_drag
    if m.attract_kind >= 0.5 and m.attract_strength and m.attract_radius > 0:
        w = _world(fr, m.attract_at)
        if m.attract_kind < 1.5:
            d = [fr.origin[i] + w[i] - p[i] for i in range(3)]
        else:
            k = r[0] * w[0] + r[1] * w[1] + r[2] * w[2]
            d = [w[i] * k - r[i] for i in range(3)] if m.attract_kind < 2.5 else [-w[i] * k for i in range(3)]
        d2 = d[0] * d[0] + d[1] * d[1] + d[2] * d[2]
        k = m.attract_strength / (1 + d2 / (m.attract_radius * m.attract_radius)) / (math.sqrt(d2) + 1e-5)
        for i in range(3):
            a[i] += d[i] * k
    if m.brownian:
        k = m.brownian / math.sqrt(max(dt, 0.0001)) * 2
        for i in range(3):
            a[i] += (uniform(seed, index, i) - 0.5) * k
    if m.vortex_drag:
        w = _world(fr, m.vortex_axis)
        d2 = r[0] * r[0] + r[1] * r[1] + r[2] * r[2]
        k = m.vortex_speed / (1 + d2 / (m.vortex_falloff * m.vortex_falloff)) if m.vortex_falloff else 0.0
        n = [(w[1] * r[2] - w[2] * r[1]) * k, (w[2] * r[0] - w[0] * r[2]) * k, (w[0] * r[1] - w[1] * r[0]) * k]
        for i in range(3):
            a[i] += (n[i] - v[i]) * m.vortex_drag
    if (m.emitter_drag0 or m.emitter_drag1) and m.emitter_drag_radius > 0:
        x = min(t / life, 1.0) if life > 0 else 1.0
        d2 = r[0] * r[0] + r[1] * r[1] + r[2] * r[2]
        k = (m.emitter_drag0 + (m.emitter_drag1 - m.emitter_drag0) * x) / (1 + d2 / (m.emitter_drag_radius ** 2))
        for i in range(3):
            a[i] -= v[i] * k
    dead = collide(m, planes, t, dt, scale, p, v)
    for i in range(3):
        v[i] += a[i] * dt
        p[i] += (v[i] - a[i] * dt * 0.5) * dt * scale
    return dead


def _stepped(m: Motion, planes) -> bool:
    return has_force(m) or (m.collides() and bool(planes))


def run_ex(m: Motion, fr: Frame, seed: int, age: float, life: float, p0, v0, scale: float = 1.0,
           planes=()) -> tuple[list, list, bool]:
    """``run`` with the scene's planes; also whether the particle has died on a surface (its place and velocity
    are then those it died with)."""
    p, v = list(p0), list(v0)
    if not age > 0:
        return p, v, False
    if not _stepped(m, planes):
        return ([p[i] + (v[i] * age + m.accel[i] * age * age * 0.5) * scale for i in range(3)],
                [v[i] + m.accel[i] * age for i in range(3)], False)
    h = step_of(life)
    n = min(int(age / h), 4096)
    t = 0.0
    for i in range(n):
        if _one(m, fr, seed, i, t, h, life, p, v, scale, planes):
            return p, v, True
        t += h
    if age - t > 1e-6 and _one(m, fr, seed, n, t, age - t, life, p, v, scale, planes):
        return p, v, True
    return p, v, False


def run(m: Motion, fr: Frame, seed: int, age: float, life: float, p0, v0, scale: float = 1.0,
        planes=()) -> tuple[list, list]:
    """Where a particle born at p0 with velocity v0 is after ``age`` seconds, and its velocity there. ``scale`` is
    the emitter's: the forces see the scaled places, the velocity stays in the stage's units, each step moves the
    particle by velocity x step x scale (DOOM Eternal's INTEGRATE, whose last factor is the emitter's scale).
    ``planes`` are the scene's surfaces a colliding stage bounces on (module text)."""
    p, v, _dead = run_ex(m, fr, seed, age, life, p0, v0, scale, planes)
    return p, v


def path(m: Motion, fr: Frame, seed: int, life: float, p0, v0, times, scale: float = 1.0, planes=()) -> list:
    """The particle's place at each of ``times`` (ascending, seconds): one pass, the same places ``run`` gives. A
    particle that dies on a surface stays where it died."""
    if not _stepped(m, planes):
        return [run(m, fr, seed, age, life, p0, v0, scale)[0] for age in times]
    h = step_of(life)
    p, v, t, done, out, dead = list(p0), list(v0), 0.0, 0, [], False
    for age in times:
        n = min(int(age / h), 4096) if age > 0 else 0
        while done < n and not dead:
            dead = _one(m, fr, seed, done, t, h, life, p, v, scale, planes)
            t += h
            done += 1
        q, w = list(p), list(v)
        if not dead and age > 0 and age - t > 1e-6:
            _one(m, fr, seed, done, t, age - t, life, q, w, scale, planes)
        out.append(q)
    return out


# ---------------------------------------------------------------------------------------- parents and children
def mark_family(stage: Node, family: float, parent_velocity: float = 0.) -> None:
    motion = read(stage)
    if motion is None:
        # Native gravity contributes -g*t?. The simulated stage uses acceleration.
        motion = Motion()
        gravity = stage.remove("gravity")
        if gravity:
            motion.accel = (0., 0., -2. * (num(gravity.scalar("gravity", "val0")) or 0.))
    motion.family = family
    motion.parent_velocity = parent_velocity
    write(stage, motion)


def birth_ms(bunching: float, bunch_time: float, i: int, n: int) -> int:
    """Particle i's birth after its stage's cycle starts, ms: i x (int)(spawnBunching x bunchTime x 1000) / count,
    in whole numbers (the per-stage job, VK 0x1419B1400; read)."""
    window = int(bunching * bunch_time * 1000.0)
    return (i * window) // n if n > 0 else 0


def family_link(child: dict, parent: dict, k: int) -> tuple[int, float] | None:
    """Child particle k: its parent's index and the parent's age at the child's birth (s), from the two stages'
    count, spawnBunching, bunchTime and timeOffset (``sh_family_link``). None when a count is 0."""
    nc, np_ = int(child["count"]), int(parent["count"])
    if nc <= 0 or np_ <= 0 or k < 0:
        return None
    k %= nc
    p = k % np_
    ms = (birth_ms(child["bunching"], child["bunch_time"], k, nc) - birth_ms(parent["bunching"], parent["bunch_time"], p, np_)
          + int(child["time_offset"] * 1000.0) - int(parent["time_offset"] * 1000.0))
    return p, ms * 0.001
