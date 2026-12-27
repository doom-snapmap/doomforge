"""How a particle effect moves: each stage's flight by DOOM Eternal's simulation against the emitted DOOM 2016
stage's, and what the frames of a recording show of it.  The motion half of the picture instrument (picture.py).

The picture instrument judged a stage's colour, brightness and area and found nothing wrong with embers that flew
in straight lines where Eternal's swirl.  This module simulates both sides and compares them, so that fault is a
row in a table before anyone looks at the game.

**Eternal's flight (static; no game run).**  A NEW-system stage is born by the ``gpuparticleinitialize`` program's
commands (read): the spawn shape (box, sphere, cylinder and their surfaces, sizes in metres), ``offsetNEW``, the
velocity cone (a point (x, y) in the unit disc, m = (pitch + jaw) / 2: normalize(x sin m pitch, y sin m jaw,
cos m m) x speed), the velocity sphere (a random direction x radius x sqrt(u)) and ``velocityOffsetNEW``; every
scalar's variance is 1 + variance x (2u - 1) per particle.  It then moves by the simulation commands
(``rules/effects/motion.py``), integrated with the same arithmetic the product runs.  A stage that collides in
Eternal is flown on both sides over the surface the emitter sits on (a plane through its origin, normal along its z
axis: an impact's emitter faces out of the surface it hit, one at a demon's feet stands on the floor): Eternal's
side bounces by its own collision response, the port's by the product's when the emitted stage carries it, and
``below`` is the share of particles that pass under that surface; ``through`` says the port lets them through
where Eternal's stay over it.

**The port's flight.**  The emitted stage by DOOM 2016's origin function (0x1419B8080, read): the distribution, the
cone (polar angle (2u - 1) x angle, any azimuth), the speed parm by its calc type (PARAMETRIC_INTEGRATE, the
default: val0 -> val1 as a ramp over life, the same for every particle; INTEGRATE_MINMAX: a speed per particle),
``offset``, ``acceleration`` (acceleration x age: a constant velocity) and gravity as -gravity x age^2.  A stage that asks for Snapmap+'s simulated motion
(``doom2016/effects/particle_motion.py``) is then integrated from its birth place and launch velocity exactly as
the product does it.

**The numbers, per stage**, over the same count of particles on each side, each particle followed to its death or
to Eternal's mean life, whichever comes first: ``spread`` (RMS distance from the emitter there, metres), ``out``
(mean distance gained from the emitter's upright axis), ``rise`` (mean height gained), ``turn`` (mean angle
travelled about the axis, degrees), ``bend`` (path length over the straight line from birth, minus 1), ``speed``
(mean speed half way, m/s) and ``flat`` (the cloud seen from above: its narrow way over its wide way).  Verdicts: ``straight`` (Eternal's paths bend or turn and the
port's do not), ``wide`` / ``narrow`` (spread over 1.5 x / under 0.67 x), ``held`` / ``flung`` (the move out from
the axis), ``low`` / ``high`` (the rise), ``lopsided`` (the cloud is a line where Eternal's is round), ``fast`` /
``slow`` (speed), else ``agree``.

**The emitter's scale** (an fx item's size, ``--fx-scale``). Eternal scales the whole flight by it: the birth place,
and each step of the integrate (its last factor). DOOM 2016 scales the particle's whole place too (the fx item
update writes the size to the particle model's scale); the product's simulated motion takes it out of the launch
velocity it measures and scales its steps as Eternal does.

**The port's launch.** 2016 multiplies the direction's x, y and z by ``speed[0]``, ``speed[1]`` and ``speed[2]``,
each parm drawing its own numbers, and an axis the decl leaves out is 0. The first form of this module took the
speed as one number along the direction, and so did the converter, which wrote ``speed[0]`` alone: the embers moved
along the emitter's x axis only, the instrument said "agree", and the owner saw them turn without spreading.

**The frames (measured).**  The effect's pixels are those that rose over the frame before it.  Per frame: their
RMS distance from their own centre, as a fraction of the picture's height (``size``); ``directions``: which way
the streaks run, as the share of the gradient's energy in each of 12 bins of 15 degrees (0 = level, 90 = upright;
the structure tensor's orientation at each lit pixel); and ``swirl``: how far those directions are from pointing
at the cloud's centre (0 radial, 1 around it, 0.5 no order; it tells a swirl seen along its axis).  Size and
directions are predicted from each side's simulation through the recording's camera (``--eye``, ``--emitter``; 90
degrees across): a straight flight out of a cone keeps its streaks within the cone, Eternal's drag and vortex lay
them over, so the measured directions are nearer one prediction than the other (half the summed difference of the
shares, 0 the same, 1 disjoint), and a recording can be said to "travel straight where Eternal's curve" from its
frames alone.  When the two predictions are themselves under 0.15 apart the camera cannot tell them by direction
and the instrument says so.

**The frames' spread.** Per frame, the half-width of the lit, coloured pixels about the emitter's upright axis and
their mean height above the emitter, in metres at the emitter's distance, beside what each side's simulation
predicts for the particles alive at that age. The verdict says which flight the recording is nearer, and "the
particles do not spread as Eternal's do" when Eternal's cloud widens or rises over the window and the measured one
does not, or stays under two thirds of its width or height: a flight that turns about the axis without moving away
from it. The frames' directions are taken from the same pixels when the camera is given: over every lit pixel of
the window, a flash and its rays answer for the particles (the first form called a flat sheet of embers "as
Eternal's" that way).
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from mounts.sdk.core.decl.decltext import Node, num, unquote
from mounts.sdk.doom2016.effects import particle_motion as pm
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_eternal.eternal.rules.effects.motion import forces, modifiers, new_motion

STRAIGHT_BEND, STRAIGHT_TURN, WIDE, FAST = 0.03, 10.0, 1.5, 1.5
SAMPLES = 16
BINS = 12            # direction bins of 15 degrees
TELL = 0.15          # two direction predictions nearer than this cannot be told apart
MOVES = 0.2          # metres: a rise or a move out from the axis under this is none
SHARE = 0.2          # a frame is judged for spread when it holds this share of the fullest frame's particle pixels
BELOW = 0.05         # metres under the surface the emitter sits on that count as through it
THROUGH = 0.1        # the share of particles under that surface that is a fault when Eternal's stay over it


def apart(a, b) -> float:
    """How far two direction histograms are: half the summed difference of their shares."""
    return sum(abs(x - y) for x, y in zip(a, b)) / 2.0


# ------------------------------------------------------------------------------------------- Eternal's side
def _scalar(rng: random.Random, node: Node | None, key: str, default: float = 0.0) -> float:
    """One particle's value of a NEW scalar: its base times its random modifiers."""
    s = node.get(key) if node is not None else None
    if s is None:
        return default
    if not s.is_block:
        return num(s.value) or default
    v = num(s.scalar("baseValue")) if s.scalar("baseValue") is not None else default
    for cls, obj in modifiers(s):
        if cls == "idParticleScalarModifierVariance":
            v *= 1 + (num(obj.scalar("variance")) or 0.0) * (2 * rng.random() - 1)
        elif cls == "idParticleScalarModifierRandom":
            lo = (num(obj.scalar("min")) or 0.0) if obj.scalar("min") is not None else 0.0
            hi = num(obj.scalar("max")) if obj.scalar("max") is not None else 1.0
            v *= lo + ((1.0 if hi is None else hi) - lo) * rng.random()
    return v


def _sphere(rng: random.Random) -> list:
    a, z = 2 * math.pi * rng.random(), 2 * rng.random() - 1
    k = math.sqrt(max(0.0, 1 - z * z))
    return [k * math.cos(a), k * math.sin(a), z]


def eternal_birth(st: Node, rng: random.Random) -> tuple[list, list, float]:
    """One particle of an Eternal NEW stage: (place, velocity, life), metres, in the emitter's axes."""
    sp = st.get("systemPropertiesNEW")
    life = _scalar(rng, sp, "lifeTime", 1.0)
    off = st.get("offsetNEW")
    p = [_scalar(rng, off, k) for k in ("offsetX", "offsetY", "offsetZ")]
    vel0 = [0.0, 0.0, 0.0]
    d = st.get("spawnDistributionNEW")
    if d is not None:
        kind = unquote(d.scalar("type") or "")
        sz = d.get("size")
        size = [_scalar(rng, sz, "size[%d]" % i) for i in range(3)]
        s = lambda: 2 * rng.random() - 1
        if kind == "PDIST_GPU_BOX":
            q = [s(), s(), s()]
        elif kind == "PDIST_GPU_BOX_SURFACE":
            q = [s(), s(), s()]
            face = rng.randrange(6)
            q[face % 3] = 1.0 if face < 3 else -1.0
        elif kind == "PDIST_GPU_SPHERE":
            k = math.sqrt(rng.random())
            q = [c * k for c in _sphere(rng)]
        elif kind == "PDIST_GPU_SPHERE_SURFACE":
            q = _sphere(rng)
            scale = num(d.scalar("velocityScale") or "0") or 0.0       # its own velocity: the offset x the scale
            vel0 = [q[i] * size[i] * scale for i in range(3)]
        elif kind == "PDIST_GPU_CYLINDER":
            a, r = s() * math.pi, s()
            q = [math.sin(a) * r, math.cos(a) * r, s()]
        elif kind == "PDIST_GPU_CYLINDER_SURFACE":
            a = s() * math.pi
            q = [math.sin(a), math.cos(a), s()]
        else:
            q = [0.0, 0.0, 0.0]
        p = [p[i] + q[i] * size[i] for i in range(3)]
    v = vel0
    cone = st.get("velocityConeNEW")
    if cone is not None and cone.get("speed") is not None:
        pitch = math.radians(_scalar(rng, cone, "pitchAngle"))
        jaw = math.radians(_scalar(rng, cone, "jawAngle"))
        speed = _scalar(rng, cone, "speed")
        m = max((pitch + jaw) / 2, 0.001)
        a, r = 2 * math.pi * rng.random(), math.sqrt(rng.random())
        dx, dy, dz = r * math.cos(a) * math.sin(m) * pitch, r * math.sin(a) * math.sin(m) * jaw, math.cos(m) * m
        n = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
        v = [dx / n * speed, dy / n * speed, dz / n * speed]
    sph = st.get("velocitySphereNEW")
    if sph is not None and sph.get("radius") is not None:
        k = _scalar(rng, sph, "radius") * math.sqrt(rng.random())
        v = [v[i] + c * k for i, c in enumerate(_sphere(rng))]
    vo = st.get("velocityOffsetNEW")
    if vo is not None:
        v = [v[i] + _scalar(rng, vo, k) for i, k in enumerate(("offsetX", "offsetY", "offsetZ"))]
    return p, v, life


# ---------------------------------------------------------------------------------------------- the port's side
def _parm(rng: random.Random, node: Node | None, default: float, calc: str, frac: float = 1.0) -> float:
    """One DOOM 2016 parm (0x1415E6280, read): GENERIC a value between val0 and val1; PARAMETRIC_EVAL val0 -> val1
    over life; PARAMETRIC_INTEGRATE that ramp's integral; INTEGRATE_MINMAX a value between them times the fraction
    of life; each times 1 + variance x (2u - 1)."""
    if node is None:
        return default if calc in ("PARTICLE_CALC_GENERIC", "PARTICLE_CALC_PARAMETRIC_EVAL") else default * frac
    v0 = num(node.scalar("val0") or "0") or 0.0
    v1 = num(node.scalar("val1") or "0") or 0.0
    var = num(node.scalar("variance") or "0") or 0.0
    calc = unquote(node.scalar("calcType") or "") or calc
    if calc == "PARTICLE_CALC_PARAMETRIC_EVAL":
        v = v0 + (v1 - v0) * frac
    elif calc == "PARTICLE_CALC_PARAMETRIC_INTEGRATE":
        v = ((v1 - v0) * frac * 0.5 + v0) * frac
    elif calc == "PARTICLE_CALC_PARAMETRIC_INTEGRATE_MINMAX":
        v = (v0 + (v1 - v0) * rng.random()) * frac
    else:
        v = v0 + (v1 - v0) * rng.random()
    return v * (1 + var * (2 * rng.random() - 1))


class PortParticle:
    """One particle of an emitted 2016 stage: where the game's origin function puts it at an age (units, emitter
    axes), drawn once so every age sees the same random numbers. The direction's x, y and z are multiplied by the
    stage's speed[0], speed[1] and speed[2], each parm drawing its own numbers (0x1419B8080, read): an axis the
    decl leaves out does not move. The emitter's scale is not here: the game scales the whole place by it."""

    def __init__(self, st: Node, rng: random.Random):
        sp = st.get("systemProperties")
        self.life = _parm(rng, sp.get("particleLife") if sp is not None else None, 1.0, "PARTICLE_CALC_GENERIC")
        d = st.get("distribution")
        kind = unquote(d.scalar("type") or "") if d is not None else "PDIST_RECT"
        sz = d.get("size") if d is not None else None
        size = [_parm(rng, sz.get("size[%d]" % i) if sz is not None else None, 0.0, "PARTICLE_CALC_GENERIC") for i in range(3)]
        s = lambda: 2 * rng.random() - 1
        if kind in ("PDIST_CYLINDER", "PDIST_CYLINDER_SURFACE"):
            a = s() * 2 * math.pi
            q = [math.sin(a), math.cos(a), s()]
        elif kind in ("PDIST_SPHERE", "PDIST_SPHERE_SURFACE"):
            q = _sphere(rng)
        elif kind == "PDIST_RECT_SURFACE":
            q = [s(), s(), s()]
            face = rng.randrange(6)
            q[face % 3] = 1.0 if face < 3 else -1.0
        else:
            q = [s(), s(), s()]
        off = st.find("offset", "offset")
        o = [_parm(rng, off.get("offset[%d]" % i) if off is not None else None, 0.0, "PARTICLE_CALC_GENERIC") for i in range(3)]
        at = [q[i] * size[i] for i in range(3)]
        self.p0 = [at[i] + o[i] for i in range(3)]
        dr = st.get("direction")
        kind = unquote(dr.scalar("type") or "") if dr is not None else "PDIR_CONE"
        if kind == "PDIR_OUTWARD":
            # from the distribution's centre through the sample, before the offset; parms[0] is added to z (read)
            n = math.sqrt(sum(c * c for c in at)) or 1.0
            self.dir = [c / n for c in at]
            self.dir[2] += num(dr.scalar("parms", "parms[0]") or "0") or 0.0
        else:
            ang = num(dr.scalar("parms", "parms[0]") or "90") if dr is not None else 90.0
            pol, az = s() * math.radians(ang or 0.0), s() * math.pi
            self.dir = [math.cos(az) * math.sin(pol), math.sin(az) * math.sin(pol), math.cos(pol)]
        self.speeds = [st.find("speed", "speed", "speed[%d]" % i) for i in range(3)]
        acc = st.find("acceleration", "acceleration")       # GENERIC: acceleration x age, a constant velocity
        self.drift = [_parm(rng, acc.get("acceleration[%d]" % i) if acc is not None else None, 0.0, "PARTICLE_CALC_GENERIC") for i in range(3)]
        self.gravity = _parm(rng, st.find("gravity", "gravity"), 0.0, "PARTICLE_CALC_GENERIC")
        self.state = rng.getstate()

    def at(self, age: float) -> list:
        rng = random.Random()
        rng.setstate(self.state)
        frac = age / self.life if self.life > 1e-6 else 1.0
        out = []
        for i in range(3):
            dist = _parm(rng, self.speeds[i], 0.0, "PARTICLE_CALC_PARAMETRIC_INTEGRATE", frac) * self.life
            out.append(self.p0[i] + self.dir[i] * dist + self.drift[i] * age)
        out[2] -= self.gravity * age * age
        return out


@dataclass
class Flight:
    """The paths of one stage's particles, metres, emitter axes: per particle its places at SAMPLES + 1 even times
    over 0 .. its own span (its life, or ``span`` when it lives longer)."""
    span: float = 0.0
    paths: list = field(default_factory=list)
    spans: list = field(default_factory=list)
    names: list = field(default_factory=list)       # the forces at work
    floor: float | None = None                       # metres under the emitter of the surface it sits on (collision)

    def stats(self) -> dict:
        n = len(self.paths)
        if not n:
            return {}
        spread = rise = turn = bend = speed = out = 0.0
        turned = 0
        sxx = syy = sxy = 0.0
        for path, own in zip(self.paths, self.spans):
            dt = own / SAMPLES
            a, b, mid = path[0], path[-1], SAMPLES // 2
            spread += b[0] * b[0] + b[1] * b[1] + b[2] * b[2]
            rise += b[2] - a[2]
            out += math.hypot(b[0], b[1]) - math.hypot(a[0], a[1])
            sxx += b[0] * b[0]
            syy += b[1] * b[1]
            sxy += b[0] * b[1]
            length = sum(math.dist(path[i], path[i + 1]) for i in range(SAMPLES))
            chord = math.dist(a, b)
            if chord > 1e-6:
                bend += length / chord - 1
            speed += math.dist(path[mid], path[mid + 1]) / dt if dt else 0.0
            ang, ok = 0.0, True
            for i in range(SAMPLES):
                (x0, y0), (x1, y1) = path[i][:2], path[i + 1][:2]
                if x0 * x0 + y0 * y0 < 1e-8 or x1 * x1 + y1 * y1 < 1e-8:
                    ok = False
                    break
                ang += math.atan2(x0 * y1 - y0 * x1, x0 * x1 + y0 * y1)
            if ok:
                turn += math.degrees(ang)
                turned += 1
        # the cloud seen from above: its narrow way over its wide way (1 round, 0 a line)
        half, det = (sxx + syy) / 2, sxx * syy - sxy * sxy
        root = math.sqrt(max(half * half - det, 0.0))
        flat = math.sqrt(max(half - root, 0.0) / (half + root)) if half + root > 1e-12 else 1.0
        out_d = {"spread": math.sqrt(spread / n), "out": out / n, "rise": rise / n, "turn": turn / turned if turned else 0.0,
                 "bend": bend / n, "speed": speed / n, "flat": flat}
        if self.floor is not None:
            # the share of the particles that are under the surface the emitter sits on, at any sample of their flight
            out_d["below"] = sum(1 for path in self.paths if min(q[2] for q in path) < -self.floor - BELOW) / n
        return out_d


def floor_planes(floor: float | None, unit: float) -> tuple:
    """The surface the emitter sits on as the simulation's plane: ``floor`` metres under it, normal along the
    emitter's z axis (an impact's emitter is born on the surface it hit, facing out of it; one at a demon's feet
    stands on the floor)."""
    return () if floor is None else (((0.0, 0.0, 1.0), -floor * unit),)


def collides(st: Node) -> bool:
    """Whether an Eternal NEW stage collides with the scene (a hard collision with a response)."""
    m, _lost = new_motion(st, 1.0)
    return m.collides()


def eternal_flight(st: Node, count: int = 256, seed: int = 1, span: float | None = None, scale: float = 1.0,
                   floor: float | None = None) -> Flight:
    """Eternal's flight of one NEW stage, metres. ``scale`` is the emitter's (the fx item's size): the birth place is
    scaled whole (TO_WORLD_SPACE), the velocity is not, and each step moves the particle by velocity x step x scale
    (INTEGRATE's last factor, the largest of the emitter's three scales; read). With ``floor`` a colliding stage
    bounces on the surface the emitter sits on, by Eternal's own collision response (its depth test taken as that
    plane)."""
    rng = random.Random(seed)
    m, _lost = new_motion(st, 1.0)
    births = [eternal_birth(st, rng) for _ in range(count)]
    lives = [b[2] for b in births if b[2] > 0]
    out = Flight(span if span is not None else (sum(lives) / len(lives) if lives else 0.0), names=forces(m), floor=floor)
    fr = pm.Frame()
    planes = floor_planes(floor, 1.0)
    for k, (p0, v0, life) in enumerate(births):
        if life <= 0:
            continue                                    # Eternal ends it after one frame
        own = min(life, out.span)
        times = [own * i / SAMPLES for i in range(SAMPLES + 1)]
        out.paths.append(pm.path(m, fr, 0x9E3779B1 * (k + 1), life, [c * scale for c in p0], v0, times, scale, planes))
        out.spans.append(own)
    return out


def port_flight(st: Node, span: float, count: int = 256, seed: int = 2, scale: float = 1.0,
                floor: float | None = None) -> Flight:
    """The emitted stage's flight in metres. Without Snapmap+'s simulated motion the game's closed form stands,
    the whole place times the emitter's scale (the game's own: the fx item's size is the particle model's scale).
    With it the stage is integrated as the product does: from the game's scaled birth place and the launch velocity
    taken over 1/64 s with the scale taken out, times the launch speed factor, plus the launch ball, each step times
    the scale."""
    rng = random.Random(seed)
    m = pm.read(st)
    out = Flight(span, names=(forces(m) if m is not None else []), floor=floor)
    fr = pm.Frame()
    u = UNITS_PER_METRE
    planes = floor_planes(floor, u)
    for k in range(count):
        prt = PortParticle(st, rng)
        if prt.life <= 0:
            continue
        own = min(prt.life, span)
        times = [own * i / SAMPLES for i in range(SAMPLES + 1)]
        if m is None:
            path = [[c * scale for c in prt.at(t)] for t in times]
        else:
            dt = min(prt.life, 1.0 / 64.0)
            p0, p1 = prt.at(0.0), prt.at(dt)
            v0 = pm.launch_velocity(m, 0x9E3779B1 * (k + 1), [(p1[i] - p0[i]) / dt for i in range(3)])
            path = pm.path(m, fr, 0x9E3779B1 * (k + 1), prt.life, [c * scale for c in p0], v0, times, scale, planes)
        out.paths.append([[c / u for c in q] for q in path])
        out.spans.append(own)
    return out


@dataclass
class MotionRow:
    particle: str
    stage: int
    name: str = ""
    forces: list = field(default_factory=list)       # Eternal's
    carried: list = field(default_factory=list)      # the port's
    span: float = 0.0
    eternal: dict = field(default_factory=dict)
    port: dict = field(default_factory=dict)
    verdict: str = ""
    why: list = field(default_factory=list)


def judge(e: dict, p: dict) -> tuple[str, list]:
    why = []
    if not e or not p:
        return "agree", why
    bends = e["bend"] > STRAIGHT_BEND and p["bend"] < 0.3 * e["bend"]
    turns = abs(e["turn"]) > STRAIGHT_TURN and (abs(p["turn"]) < 0.5 * abs(e["turn"]) or p["turn"] * e["turn"] < 0)
    if bends or turns:
        why.append("straight: Eternal's paths turn %.0f degrees and bend %.2f, the port's %.0f and %.2f" % (
            e["turn"], e["bend"], p["turn"], p["bend"]))
    if e["spread"] > 1e-3:
        r = p["spread"] / e["spread"]
        if r > WIDE:
            why.append("wide: %.2f of Eternal's spread" % r)
        elif r < 1 / WIDE:
            why.append("narrow: %.2f of Eternal's spread" % r)
    # how far the particles move away from the emitter's axis, and how far they rise: a flight that only turns, or
    # that moves along one axis, keeps its spread and loses these
    for key, low, high in (("out", "held", "flung"), ("rise", "low", "high")):
        a, b = e[key], p[key]
        if abs(a) > MOVES and (a * b < 0 or abs(b) < abs(a) / WIDE):
            why.append("%s: %s %.2f m against Eternal's %.2f" % (low, "moves out from the axis" if key == "out" else "rises", b, a))
        elif abs(a) > MOVES and abs(b) > abs(a) * WIDE:
            why.append("%s: %s %.2f m against Eternal's %.2f" % (high, "moves out from the axis" if key == "out" else "rises", b, a))
        elif abs(a) <= MOVES and abs(b) > 3 * MOVES:
            why.append("%s: %s %.2f m against Eternal's %.2f" % (high, "moves out from the axis" if key == "out" else "rises", b, a))
    if e["flat"] > 0.05 and (p["flat"] < e["flat"] / 3 or p["flat"] > e["flat"] * 3):
        why.append("lopsided: the cloud's narrow way is %.2f of its wide way, Eternal's %.2f" % (p["flat"], e["flat"]))
    if e["speed"] > 1e-3:
        r = p["speed"] / e["speed"]
        if r > FAST:
            why.append("fast: %.2f of Eternal's speed" % r)
        elif r < 1 / FAST:
            why.append("slow: %.2f of Eternal's speed" % r)
    if "below" in e and "below" in p and p["below"] > max(THROUGH, 2 * e["below"]):
        # first: a spark shower that sinks through the floor is the fault the eye sees before any spread
        why.insert(0, "through: %.0f %% of the particles pass under the surface the emitter sits on, Eternal's %.0f %%"
                   % (100 * p["below"], 100 * e["below"]))
    return ("agree" if not why else why[0].split(":")[0]), why


def motion_rows(particle: str, eternal_tree: Node | None, port_tree: Node, count: int = 256, scale: float = 1.0,
                floor: float | None = 0.0) -> list[MotionRow]:
    """Every NEW-system stage of one particle that the emit carries, Eternal's flight against the port's. A stage
    that collides in Eternal is flown on both sides over the surface ``floor`` metres under the emitter (None: no
    surface), so a port that lets its particles through says ``through``."""
    est = eternal_tree.find("edit", "stages") if eternal_tree is not None else None
    enodes = {int(c.key[5:-1]): c for c in (est.children if est is not None else []) if c.is_block and c.key.startswith("item[")}
    rows = []
    pst = port_tree.find("edit", "stages")
    for st in (pst.children if pst is not None else []):
        if not (st.is_block and st.key.startswith("item[")):
            continue
        idx = int(st.key[5:-1])
        e = enodes.get(idx)
        if e is None or (e.scalar("newSystem") or "") != "true" or st.scalar("systemProperties", "isLight") == "true":
            continue
        if st.scalar("systemProperties", "staticData") is not None:
            continue                                    # a mesh per particle: its own builder, not judged
        fl = floor if floor is not None and collides(e) else None
        ef = eternal_flight(e, count, scale=scale, floor=fl)
        if not ef.paths or ef.span <= 0:
            continue
        pf = port_flight(st, ef.span, count, scale=scale, floor=fl)
        es, ps = ef.stats(), pf.stats()
        verdict, why = judge(es, ps)
        rnd = lambda d: {k: round(v, 3) for k, v in d.items()}
        rows.append(MotionRow(particle, idx, unquote(st.scalar("stageName") or ""), ef.names, pf.names,
                              round(ef.span, 3), rnd(es), rnd(ps), verdict, why))
    return rows


def table(rows: list[MotionRow]) -> str:
    out = ["| particle | stage | Eternal's forces | carried | over (s) | spread E / port (m) | out from the axis (m) | rise (m) | "
           "turn (deg) | bend | speed (m/s) | verdict |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        e, p = r.eternal, r.port
        out.append("| %s | %d %s | %s | %s | %g | %.2f / %.2f | %.2f / %.2f | %.2f / %.2f | %.0f / %.0f | %.2f / %.2f | %.1f / %.1f | %s |" % (
            r.particle.split("/")[-1], r.stage, r.name, ", ".join(r.forces) or "none", ", ".join(r.carried) or "none",
            r.span, e["spread"], p["spread"], e["out"], p["out"], e["rise"], p["rise"], e["turn"], p["turn"],
            e["bend"], p["bend"], e["speed"], p["speed"], "; ".join(r.why) if r.why else "agree"))
    return "\n".join(out)


# ---------------------------------------------------------------------------------------------------- the frames
def swirl_of(lum, mask) -> tuple[float, float, tuple]:
    """(swirl, size, centre) of one frame's effect pixels (see the module text). ``lum`` is the picture's luminance
    (rows x columns), ``mask`` the effect's pixels."""
    return frame_motion(lum, mask)[:3]


def frame_motion(lum, mask) -> tuple[float, float, tuple, list]:
    """(swirl, size, centre, directions) of one frame's effect pixels; directions is the energy in each of BINS
    bins of the streaks' direction, 0 = level, counter-clockwise with the picture's up (not yet shares)."""
    import numpy as np
    ys, xs = np.nonzero(mask)
    if len(xs) < 30:
        return float("nan"), 0.0, (0.0, 0.0), [0.0] * BINS
    w = lum[ys, xs]
    cx, cy = float((xs * w).sum() / w.sum()), float((ys * w).sum() / w.sum())
    size = float(np.sqrt((((xs - cx) ** 2 + (ys - cy) ** 2) * w).sum() / w.sum())) / lum.shape[0]
    gy, gx = np.gradient(lum)
    # a streak's direction is across its gradient; smooth the tensor a little so one streak gives one direction
    jxx, jyy, jxy = gx * gx, gy * gy, gx * gy
    k = np.ones(5) / 5.0
    for arr in (jxx, jyy, jxy):
        arr[:] = np.apply_along_axis(lambda r: np.convolve(r, k, "same"), 1, arr)
        arr[:] = np.apply_along_axis(lambda c: np.convolve(c, k, "same"), 0, arr)
    theta = 0.5 * np.arctan2(2 * jxy[ys, xs], jxx[ys, xs] - jyy[ys, xs]) + math.pi / 2     # the streak's direction
    energy = jxx[ys, xs] + jyy[ys, xs]
    rx, ry = xs - cx, ys - cy
    rn = np.hypot(rx, ry)
    ok = (rn > 3) & (energy > 0)
    # the picture's rows run down: a direction theta in (x right, y down) is pi - theta with y up
    idx = np.minimum((((math.pi - theta) % math.pi) / math.pi * BINS).astype(int), BINS - 1)
    dirs = [float(energy[idx == b].sum()) for b in range(BINS)]
    if ok.sum() < 30:
        return float("nan"), size, (cx, cy), dirs
    cross = (np.cos(theta[ok]) * ry[ok] - np.sin(theta[ok]) * rx[ok]) / rn[ok]
    return float((cross * cross * energy[ok]).sum() / energy[ok].sum()), size, (cx, cy), dirs


def measure_frames(seq, events: list[dict], begin: str, start_ms: float, span_ms: float, rise: float = 0.08,
                   hud_rows: float = 0.86) -> dict:
    """The effect's motion over a recording's window: per frame its swirl and size."""
    import bisect
    import json
    import numpy as np
    from PIL import Image
    t0 = next(e["t"] for e in events if e.get("kind") == "fx.begin" and e.get("name") == begin)
    ck = json.loads((seq / "clock.json").read_text(encoding="utf-8"))["clock"]
    wall = [c[0] for c in ck]

    def game_ms(w):
        i = min(max(bisect.bisect_left(wall, w), 1), len(wall) - 1)
        (w0, g0), (w1, g1) = ck[i - 1], ck[i]
        return g0 + (w - w0) * (g1 - g0) / max(1, w1 - w0)

    files = sorted(f for f in seq.iterdir() if f.suffix == ".jpg")
    ts = [game_ms(int(f.stem[1:])) - t0 for f in files]
    pre = [i for i, t in enumerate(ts) if -600 < t < -50][-3:]
    if not pre:
        raise SystemExit("no frame before the effect in %s" % seq)
    load = lambda f: np.asarray(Image.open(f).convert("RGB"), float) / 255
    ref = np.mean([load(files[i]) for i in pre], axis=0)
    rows_n = int(ref.shape[0] * hud_rows)
    ref = ref[:rows_n]
    frames, total = [], [0.0] * BINS
    for i, t in enumerate(ts):
        if not start_ms <= t <= start_ms + span_ms:
            continue
        a = load(files[i])[:rows_n]
        lum = a @ np.array([0.2126, 0.7152, 0.0722])
        sw, size, centre, dirs = frame_motion(lum, (a - ref).max(-1) > rise)
        total = [x + y for x, y in zip(total, dirs)]
        frames.append({"t": round(t), "swirl": None if sw != sw else round(sw, 3), "size": round(size, 4),
                       "centre": [round(c, 1) for c in centre]})
    good = [f["swirl"] for f in frames if f["swirl"] is not None]
    energy = sum(total)
    return {"frames": frames, "swirl_mean": round(sum(good) / len(good), 3) if good else None,
            "size_peak": max([f["size"] for f in frames], default=0.0),
            "directions": [round(v / energy, 3) for v in total] if energy else None}


def _world(q, axis):
    """A place in the emitter's axes as a world offset; ``axis`` is the emitter's x, y and z in the world (nine
    numbers, as the inspector's fx.item prints them), None when they are the world's."""
    if axis is None:
        return q
    return [q[0] * axis[0] + q[1] * axis[3] + q[2] * axis[6], q[0] * axis[1] + q[1] * axis[4] + q[2] * axis[7],
            q[0] * axis[2] + q[1] * axis[5] + q[2] * axis[8]]


def predicted(flight: Flight, eye, emitter, age: float, axis=None) -> dict:
    """The swirl and the size a flight would show at ``age`` seconds from a camera at ``eye`` looking at the
    emitter (world metres; 90 degrees across, a 16:9 picture)."""
    fwd = [emitter[i] - eye[i] for i in range(3)]
    n = math.sqrt(sum(c * c for c in fwd)) or 1.0
    fwd = [c / n for c in fwd]
    right = [fwd[1], -fwd[0], 0.0]
    rn = math.hypot(right[0], right[1]) or 1.0
    right = [c / rn for c in right]
    up = [right[1] * fwd[2] - right[2] * fwd[1], right[2] * fwd[0] - right[0] * fwd[2], right[0] * fwd[1] - right[1] * fwd[0]]

    def screen(q):
        q = _world(q, axis)
        d = [emitter[i] + q[i] - eye[i] for i in range(3)]
        z = sum(d[i] * fwd[i] for i in range(3))
        if z <= 0.05:
            return None
        return (sum(d[i] * right[i] for i in range(3)) / z * (16 / 9) * 0.5625, sum(d[i] * up[i] for i in range(3)) / z * 0.5)

    if flight.span <= 0:
        return {}
    pts, dirs, hist = [], [], [0.0] * BINS
    for path, own in zip(flight.paths, flight.spans):
        if own <= age or own <= 0:
            continue                                    # dead by then (or followed no further)
        i = min(max(int(age / own * SAMPLES), 0), SAMPLES - 1)
        a, b = screen(path[i]), screen(path[i + 1])
        if a is None or b is None:
            continue
        pts.append(a)
        dirs.append((b[0] - a[0], b[1] - a[1]))
        if math.hypot(*dirs[-1]) > 1e-9:
            hist[min(int((math.atan2(dirs[-1][1], dirs[-1][0]) % math.pi) / math.pi * BINS), BINS - 1)] += 1
    if len(pts) < 8:
        return {}
    cx, cy = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    size = math.sqrt(sum((p[0] - cx) ** 2 + (p[1] - cy) ** 2 for p in pts) / len(pts))
    num_, den = 0.0, 0.0
    for (x, y), (dx, dy) in zip(pts, dirs):
        rx, ry, dn = x - cx, y - cy, math.hypot(dx, dy)
        rr = math.hypot(rx, ry)
        if rr < 1e-6 or dn < 1e-9:
            continue
        c = (dx * ry - dy * rx) / (dn * rr)
        num_ += c * c
        den += 1
    share = sum(hist) or 1.0
    return {"swirl": round(num_ / den, 3) if den else None, "size": round(size, 4),
            "directions": [round(v / share, 3) for v in hist]}


def frames_verdict(measured: dict, eternal: dict, port: dict) -> str:
    """What a recording's directions say against the two predictions (see the module text)."""
    got, e, p = measured.get("directions"), eternal.get("directions"), port.get("directions")
    if not got or not e or not p:
        return "no directions to compare (too few lit pixels, or no particle alive at that age)"
    between, to_e, to_p = apart(e, p), apart(got, e), apart(got, p)
    said = "directions: %.2f from Eternal's flight, %.2f from the emitted stage's (the two are %.2f apart)" % (to_e, to_p, between)
    if between < TELL:
        return said + ": this camera cannot tell the two flights apart by direction"
    even = [1.0 / BINS] * BINS
    if apart(got, even) < TELL and apart(e, even) < TELL:
        return said + (": the measured directions are even, as dots too small to show a direction are and as Eternal's "
                       "flight is from here; they do not tell, the spread does")
    if to_e <= to_p:
        return said + ": the particles move as Eternal's do"
    return said + ": the particles do not move as Eternal's do (they travel as the emitted stage's closed form says)"


# ------------------------------------------------------------------------------------- the frames: the spread
def _camera(eye, emitter, yaw=None):
    """A level camera's forward and right, and the emitter's depth along forward. ``yaw`` in degrees as the game
    prints it (forward = cos, sin); None faces the emitter's axis."""
    if yaw is None:
        fwd = [emitter[0] - eye[0], emitter[1] - eye[1], 0.0]
        n = math.hypot(fwd[0], fwd[1]) or 1.0
        fwd = [c / n for c in fwd]
    else:
        fwd = [math.cos(math.radians(yaw)), math.sin(math.radians(yaw)), 0.0]
    depth = sum((emitter[i] - eye[i]) * fwd[i] for i in range(3))
    return fwd, [fwd[1], -fwd[0], 0.0], depth


def frames_spread(seq, events: list[dict], begin: str, start_ms: float, span_ms: float, eye, emitter, yaw=None,
                  rise: float = 0.08, spot: float = 0.05, saturation: float = 0.4, flash: float = 0.08,
                  hud_rows: float = 0.86, reach: float = 6.0, colour=None, like: float = 0.93) -> list[dict]:
    """The particles' spread in a recording, per frame: the half-width of the particles about the emitter's upright
    axis and their mean height above the emitter, in metres at the emitter's distance (a picture 90 degrees across;
    ``eye`` and ``emitter`` in metres, ``yaw`` the camera's). The particles are the small bright coloured spots: a
    pixel that rose over the still room (the per-pixel median of the whole recording), is coloured, and stands
    ``spot`` over its own neighbourhood (a 9 pixel box), which leaves out smoke, glow and the room's reflection.
    Only pixels within ``reach`` metres of the emitter are looked at (the weapon and the HUD move too), and with
    ``colour`` (the stage's own, from Eternal's data) only pixels whose colour points the same way (cosine over
    ``like``): a demon standing in the effect is not the effect. A frame where the risen pixels cover more than
    ``flash`` of the picture is a flash and is not measured."""
    import bisect
    import json
    import numpy as np
    from PIL import Image, ImageFilter
    t0 = next(e["t"] for e in events if e.get("kind") == "fx.begin" and e.get("name") == begin)
    ck = json.loads((seq / "clock.json").read_text(encoding="utf-8"))["clock"]
    wall = [c[0] for c in ck]

    def game_ms(w):
        i = min(max(bisect.bisect_left(wall, w), 1), len(wall) - 1)
        (w0, g0), (w1, g1) = ck[i - 1], ck[i]
        return g0 + (w - w0) * (g1 - g0) / max(1, w1 - w0)

    files = sorted(f for f in seq.iterdir() if f.suffix == ".jpg")
    ts = [game_ms(int(f.stem[1:])) - t0 for f in files]
    still = files[::max(1, len(files) // 40)]
    ref = np.median(np.stack([np.asarray(Image.open(f).convert("RGB")) for f in still]), axis=0) / 255.0
    h, w = ref.shape[:2]
    rows_n = int(h * hud_rows)
    fwd, right, dist = _camera(eye, emitter, yaw)
    if dist <= 0:
        raise SystemExit("the emitter is behind the camera")
    per_px = 2.0 * dist / w                                   # metres a pixel at the emitter's distance
    ex = w / 2 + sum((emitter[i] - eye[i]) * right[i] for i in range(3)) / per_px
    ey = h / 2 - (emitter[2] - eye[2]) / per_px
    yy, xx = np.mgrid[0:rows_n, 0:w]
    roi = (np.abs(xx - ex) * per_px <= reach) & (np.abs(ey - yy) * per_px <= reach)
    tint = None
    if colour is not None:
        tint = np.asarray(colour, float) / (math.sqrt(sum(c * c for c in colour)) or 1.0)
    out = []
    for i, t in enumerate(ts):
        if not start_ms <= t <= start_ms + span_ms:
            continue
        im = Image.open(files[i]).convert("RGB")
        a = np.asarray(im, float)[:rows_n] / 255
        near = np.asarray(im.filter(ImageFilter.BoxBlur(4)), float)[:rows_n] / 255
        mx, mn = a.max(-1), a.min(-1)
        sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
        risen = (a - ref[:rows_n]).max(-1) > rise
        row = {"t": round(t)}
        if risen.mean() > flash:
            row.update(pixels=0, flash=True)
            out.append(row)
            continue
        m = risen & roi & (sat >= saturation) & ((mx - near.max(-1)) > spot)
        if tint is not None:
            m &= (a @ tint) / np.maximum(np.sqrt((a * a).sum(-1)), 1e-6) >= like
        ys, xs = np.nonzero(m)
        row["pixels"] = int(len(xs))
        if len(xs) >= 20:
            row["width"] = round(float(np.sqrt(((xs - ex) ** 2).mean())) * per_px, 3)
            row["height"] = round(float((ey - ys).mean()) * per_px, 3)
            row["side"] = round(float((xs - ex).mean()) * per_px, 3)
            row["energy"] = frame_motion(a @ np.array([0.2126, 0.7152, 0.0722]), m)[3]
        out.append(row)
    return out


def predicted_spread(flight: Flight, eye, emitter, age: float, yaw=None, axis=None) -> dict:
    """The same two numbers a flight would show at ``age`` seconds through that camera: the half-width about the
    emitter's axis (across the view) and the mean height, metres, over the particles alive then."""
    fwd, right, _ = _camera(eye, emitter, yaw)
    xs, zs = [], []
    for path, own in zip(flight.paths, flight.spans):
        if own <= age or own <= 0:
            continue
        f = age / own * SAMPLES
        i = min(int(f), SAMPLES - 1)
        k = f - i
        q = _world([path[i][c] + (path[i + 1][c] - path[i][c]) * k for c in range(3)], axis)
        xs.append(q[0] * right[0] + q[1] * right[1])
        zs.append(q[2])
    if len(xs) < 8:
        return {}
    return {"width": round(math.sqrt(sum(x * x for x in xs) / len(xs)), 3), "height": round(sum(zs) / len(zs), 3),
            "alive": len(xs)}


def spread_verdict(frames: list[dict], eternal: Flight, port: Flight, eye, emitter, yaw=None, delay: float = 0.0,
                   axis=None) -> dict:
    """A recording's spread against the two simulations: per frame the measured half-width and height beside each
    prediction, and what they say. "turns but does not spread" is the verdict when Eternal's cloud widens or rises
    over the window and the measured one does neither."""
    rows, total = [], [0.0] * BINS
    most = max((f.get("pixels", 0) for f in frames), default=0)
    for f in frames:
        if "width" not in f or f["pixels"] < SHARE * most:
            continue                                        # too few particles left to tell from the picture's noise
        age = f["t"] / 1000.0 - delay                       # the stage's own delay after the effect begins
        if age < 0:
            continue
        e, p = predicted_spread(eternal, eye, emitter, age, yaw, axis), predicted_spread(port, eye, emitter, age, yaw, axis)
        if e and p:
            rows.append({"t": f["t"], "width": f["width"], "height": f["height"], "eternal": e, "port": p})
            if f.get("energy"):
                total = [x + y for x, y in zip(total, f["energy"])]
    energy = sum(total)
    directions = [round(v / energy, 3) for v in total] if energy else None
    if len(rows) < 2:
        return {"rows": rows, "directions": directions, "verdict": "too few frames with lit particles to judge the spread"}
    err = lambda key, side: math.sqrt(sum((r[key] - r[side][key]) ** 2 for r in rows) / len(rows))
    to_e = math.hypot(err("width", "eternal"), err("height", "eternal"))
    to_p = math.hypot(err("width", "port"), err("height", "port"))
    first, last = rows[0], rows[-1]
    grow = lambda r0, r1, key: r1[key] - r0[key]
    said = "spread: the frames are %.2f m (RMS) from Eternal's flight and %.2f m from the emitted stage's" % (to_e, to_p)
    e_w, e_h = grow(first["eternal"], last["eternal"], "width"), grow(first["eternal"], last["eternal"], "height")
    m_w, m_h = grow(first, last, "width"), grow(first, last, "height")
    said += "; over %d to %d ms the half-width goes %+.2f m and the height %+.2f m, Eternal's %+.2f and %+.2f" % (
        first["t"], last["t"], m_w, m_h, e_w, e_h)
    mean = lambda key, side=None: sum((r[side][key] if side else r[key]) for r in rows) / len(rows)
    w_m, h_m, w_e, h_e = mean("width"), mean("height"), mean("width", "eternal"), mean("height", "eternal")
    said += "; mean half-width %.2f m and height %.2f m, Eternal's %.2f and %.2f" % (w_m, h_m, w_e, h_e)
    flat = (e_w > MOVES and m_w < e_w / WIDE) or (abs(e_h) > MOVES and (m_h * e_h < 0 or abs(m_h) < abs(e_h) / WIDE))
    small = (w_e > MOVES and w_m < w_e / WIDE) or (h_e > MOVES and h_m < h_e / WIDE)
    if (flat or small) and to_e > MOVES:
        said += ": the particles do not spread as Eternal's do"
    elif to_e <= to_p or to_e < MOVES:
        said += ": the particles spread as Eternal's do"
    else:
        said += ": nearer the emitted stage's flight than Eternal's"
    return {"rows": rows, "directions": directions, "to_eternal": round(to_e, 3), "to_port": round(to_p, 3), "verdict": said}


def trace_flight(lines, count: int, life: float) -> list[dict]:
    """The live flight of one simulated stage as the product drew it: Snapmap+'s ``sh_particles trace N`` lines
    (``PARTICLES: trace key=value ...``, its backend log) of the stage whose particle count and longest life are
    these. Each particle: its age (s), and its drawn place relative to the emitter in the emitter's axes, metres
    (the place the detour moved the quad to: the game's own frame read off the context, the fx item's scale
    included). Read from the game, not from pixels: the frames' colour test cannot tell a small additive particle
    over a bright wall from the stage's smoke at 20 m (R-GK5)."""
    out = []
    for line in lines:
        at = line.find("PARTICLES: trace ")
        if at < 0 or "trace context" in line:
            continue
        kv = dict(x.split("=", 1) for x in line[at + len("PARTICLES: trace "):].split() if "=" in x)
        try:
            if int(kv["count"]) != count or abs(float(kv["maxlife"]) - life) > 1e-3:
                continue
            vec = lambda k: [float(v) for v in kv[k].split(",")]
            o, x, y, z, p = vec("origin"), vec("x"), vec("y"), vec("z"), vec("p")
        except (KeyError, ValueError):
            continue
        d = [p[i] - o[i] for i in range(3)]
        q = [sum(d[i] * a[i] for i in range(3)) / UNITS_PER_METRE for a in (x, y, z)]
        out.append({"age": float(kv["age"]), "q": q})
    return out


def trace_spread_verdict(rows: list[dict], eternal: Flight, port: Flight, eye, emitter, yaw=None, axis=None,
                         bin_s: float = 0.05, least: int = 20, tolerance: float = 0.35, relative: float = 0.15,
                         until: float | None = None) -> dict:
    """The traced flight (trace_flight) through the recording's camera, per age bin of ``bin_s`` seconds with at least
    ``least`` particles: the half-width about the emitter's axis across the view and the mean height (predicted_spread's
    two numbers), beside Eternal's flight and the emitted stage's at the bin's middle age. It agrees with Eternal's
    when every bin up to ``until`` seconds is within ``tolerance`` metres or ``relative`` of Eternal's value of it in
    both (the frames' window; a later bin is printed, not judged)."""
    fwd, right, _ = _camera(eye, emitter, yaw)
    bins: dict[int, list] = {}
    for r in rows:
        bins.setdefault(int(r["age"] / bin_s), []).append(r["q"])
    out, ok = [], True
    for b in sorted(bins):
        qs = bins[b]
        if len(qs) < least:
            continue
        age = (b + 0.5) * bin_s
        ws = [_world(q, axis) for q in qs]
        xs = [w[0] * right[0] + w[1] * right[1] for w in ws]
        row = {"age": round(age, 3), "n": len(qs), "width": round(math.sqrt(sum(v * v for v in xs) / len(xs)), 3),
               "height": round(sum(w[2] for w in ws) / len(ws), 3),
               "eternal": predicted_spread(eternal, eye, emitter, age, yaw, axis),
               "port": predicted_spread(port, eye, emitter, age, yaw, axis)}
        e = row["eternal"]
        if e and (until is None or age <= until):
            near = lambda m, x: abs(m - x) <= max(tolerance, relative * abs(x))
            row["agrees"] = near(row["width"], e["width"]) and near(row["height"], e["height"])
            ok = ok and row["agrees"]
        out.append(row)
    if not out:
        return {"rows": [], "verdict": "no traced particles of the stage"}
    return {"rows": out, "verdict": "the traced particles fly as Eternal's do" if ok and any("agrees" in r for r in out)
            else "the traced particles do not fly as Eternal's do"}
