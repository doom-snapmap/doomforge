"""Resolve the emitting particle for an ambient follower ribbon."""

import numpy as np

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages import particle_stage
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_dark_ages.darkages.read.presentation import items


def bind(name, stage, decl, source):
    ribbon = stage.get("ribbon")
    if (
        not ribbon
        or stage.get("velocity")
        or ribbon.scalar("activationMode")
        not in (None, '"PRIBBON_KNOT_ACTIVATION_DELAYED"', '"PRIBBON_KNOT_ACTIVATION_BREADCRUMBS"')
        or ribbon.scalar("revealMode") != '"PRIBBON_REVEAL_MODE_DURATION"'
        or int(ribbon.scalar("numKnots", default="1")) < 2
    ):
        return None
    owners = []
    for inst in items(decl.get("instances")):
        if inst.scalar("type") != '"PARTICLE_STAGE_EMBEDDED"':
            continue
        parent = source[int(inst.scalar("stageIndex"))]
        for link in items(parent.find("spawnChildren", "spawns")):
            if (
                unquote(link.scalar("stage", default='""')) == name
                and link.scalar("condition") == '"PSPAWN_CONDITION_ON_BIRTH"'
                and float(link.scalar("rate", "baseValue", default="1")) == 1
                and link.find("spawnChance", "modifiers") is None
                and float(link.scalar("spawnChance", "baseValue", default="1")) >= 1
                and float(link.scalar("delay", default="0")) == 0
            ):
                owners.append((unquote(inst.scalar("name")), parent, link))
    if len(owners) != 1:
        return None
    label, parent, link = owners[0]
    props = parent.get("systemProperties")
    if (
        not parent.get("velocity")
        or not props
        or not props.get("cpuSpawnRate")
        or float(props.scalar("cpuSpawnRate", "baseValue", default="0")) <= 0
    ):
        return None
    # Native trail histories are per simulated particle. Give each visible ribbon its
    # parent's birth location and evolving motion, retaining the child's own size,
    # colour, particle life, material and knot count.
    out = stage.copy()
    clock = out.get("systemProperties")
    for key in ("cpuSpawnRate", "spawnMode", "cycles", "emissionTime", "deadTime", "timeOffset", "space"):
        if child := props.get(key):
            clock.remove(key)
            clock.children.append(child.copy())
    motion = (
        "spawnDistribution",
        "velocity",
        "velocityOffset",
        "velocityCone",
        "orbit",
        "acceleration",
        "drag",
        "attractor",
        "attractor2",
        "gravity",
        "brownianMotion",
        "parmCustomPath",
    )
    for key in motion:
        if field := parent.get(key):
            out.remove(key)
            out.children.append(field.copy())
    existing = out.find("offsets", "offsets")
    if offsets := parent.find("offsets", "offsets"):
        merged = out.ensure("offsets").ensure("offsets")
        entries = [x.copy() for x in items(offsets) if x] + (
            [x.copy() for x in items(existing) if x] if existing else []
        )
        merged.children = []
        merged.set("num", str(len(entries)))
        for index, item in enumerate(entries):
            item.key = f"item[{index}]"
            merged.children.append(item)
    if bound := decl.get("estSpawnbounds"):
        out.remove("estSpawnBounds")
        enlarged = bound.copy()
        enlarged.key = "estSpawnBounds"
        out.children.append(enlarged)
    return out, dict(
        parent=label,
        condition="ON_BIRTH",
        knots=int(ribbon.scalar("numKnots")),
        parent_life_s=float(props.scalar("lifeTime", "baseValue", default="1")),
        source_cpu_rate=props.scalar("cpuSpawnRate", "baseValue"),
        source_motion=[k for k in motion if parent.get(k)],
        source_link_chance=link.scalar("spawnChance", "baseValue", default="1"),
        limit="Native per-particle history uses the translated parent movement, width and texture. Source random motion samples repeat each cycle. Point attractors, source knot interpolation, polygon cross section and longitudinal flow mapping can differ.",
    )


def trajectory(catalog, source, row, receipt, tables, folder):
    """Sample the parent motion that the native straight-flight parameters cannot carry."""
    from mounts.doom_dark_ages.darkages.ambient_model_family import LocalPaths

    acc = source.get("acceleration")
    orbits = [o for o in items(source.find("orbit", "orbits")) if o]
    if not orbits and not acc:
        return
    calculator = LocalPaths(catalog, source, receipt["parent"] + "/" + row.scalar("stageName"))
    ages = np.linspace(0, 1, 257)
    life = float(row.scalar("systemProperties", "particleLife", "val0"))
    parent_age = np.minimum(1, ages * life / receipt["parent_life_s"])
    time = life * ages
    positions = np.zeros((len(ages), 3))
    # Keep acceleration that the CPU writer already handled. A random age curve
    # produces no native motion there and must be integrated for this follower.
    if acc and not row.get("accelerationGPU"):
        acceleration = calculator.vector(acc, ("x", "y", "z"), parent_age)
        dt = life / (len(ages) - 1)
        velocity = np.vstack((np.zeros(3), np.cumsum((acceleration[1:] + acceleration[:-1]) * dt / 2, axis=0)))
        positions[1:] += np.cumsum((velocity[1:] + velocity[:-1]) * dt / 2, axis=0)
    for orbit in orbits:
        if set(n.key for n in orbit.children) - {"alignToEmitter", "speed", "radius"}:
            receipt.setdefault("source_only_motion", []).append("orbit with additional transform controls")
            continue
        speed = calculator.scalar(orbit.get("speed"), parent_age)
        radius = calculator.scalar(orbit.get("radius"), parent_age)
        phase = np.r_[0, np.cumsum((speed[1:] + speed[:-1]) / 2 * np.diff(time))]
        positions[:, 0] += radius * np.cos(phase)
        positions[:, 1] += radius * np.sin(phase)
    baked = []
    for axis, component in enumerate(positions.T):
        if not np.any(component):
            continue
        name = f"offset[{axis}]"
        slots = row.ensure("offset").ensure("offset")
        old = slots.get(name)
        if old and old.get("tableIdx"):
            receipt.setdefault("source_only_motion", []).append(
                "motion on an already table-driven axis " + str(axis)
            )
            continue
        base = np.zeros_like(ages)
        if old:
            v = float(old.scalar("val0", default="0"))
            base = (1 - ages) * v + ages * float(old.scalar("val1", default=str(v)))
            slots.remove(name)
        particle_stage._parameter(slots.ensure(name), ages, base + component * UNITS_PER_METRE, tables, folder)
        baked.append(axis)
    receipt["sampled_motion_axes"] = baked
    receipt["sampled_motion_range_metres"] = np.ptp(positions, axis=0).tolist()
