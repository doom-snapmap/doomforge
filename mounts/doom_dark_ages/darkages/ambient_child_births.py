"""Translate child births from continuous, bounded ambient parent populations."""

import math
from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages.read.presentation import items


def bind(stage, name, decl, stages):
    from mounts.doom_dark_ages.darkages.particles import _range

    prop = stage.get("systemProperties")
    if not prop or prop.get("opaqueMesh") or float(prop.scalar("cpuSpawnRate", "baseValue", default="0")):
        return None
    pool = int(prop.scalar("maxGpuSpawnedParticles", default="0"))
    if not pool:
        return None
    owners = []
    for inst in items(decl.get("instances")):
        if inst.scalar("type") != '"PARTICLE_STAGE_EMBEDDED"':
            continue
        parent = stages[int(inst.scalar("stageIndex"))]
        for link in items(parent.find("spawnChildren", "spawns")):
            if link and link.scalar("stage") and unquote(link.scalar("stage")) == name:
                owners.append((inst, parent, link))
    if len(owners) != 1:
        return None
    inst, parent, link = owners[0]
    pp = parent.get("systemProperties")
    if (
        not pp
        or pp.scalar("cycles", default="0") != "0"
        or pp.scalar("spawnMode", default='"PSPAWN_MODE_RATE"') != '"PSPAWN_MODE_RATE"'
        or pp.get("opaqueMesh")
        or pp.get("staticData")
        or not pp.get("cpuSpawnRate")
        or pp.find("cpuSpawnRate", "modifiers")
        or pp.find("lifeTime", "modifiers")
        or link.scalar("condition") != '"PSPAWN_CONDITION_RATE_IN_TIMESPAN"'
        or link.find("rate", "modifiers")
        or link.find("spawnChance", "modifiers")
        or stage.get("spawnChildren")
    ):
        return None
    # A spatially extended trajectory requires independently tracked moving parent positions.
    supported = {
        "estSpawnBounds",
        "systemProperties",
        "emissive",
        "rendering",
        "spawnDistribution",
        "offsets",
        "color",
        "size",
        "brownianMotion",
        "spawnChildren",
        "geometryBoundsFactor",
    }
    if any(c.key not in supported for c in parent.children):
        return None
    parent_rate = float(pp.scalar("cpuSpawnRate", "baseValue", default="0"))
    parent_life = float(pp.scalar("lifeTime", "baseValue", default="1"))
    unit = parent_life if link.scalar("normalizedTime") == "true" else 1.0
    delay = float(link.scalar("delay", default="0")) * unit
    window = min(parent_life - delay, float(link.scalar("duration", default="1")) * unit)
    rate = float(link.scalar("rate", "baseValue", default="1"))
    chance = max(0, min(1, float(link.scalar("spawnChance", "baseValue", default="1"))))
    if min(parent_rate, window, rate, chance) <= 0:
        return None
    low, high = _range(prop.get("lifeTime"))
    demand = parent_rate * window * rate * chance
    active = min(pool, max(1, round(demand * high)))
    result = stage.copy()
    system = result.get("systemProperties")
    # One continuously recycled native pool. A complete emission cycle lasts the
    # longest child lifetime. It therefore allocates exactly the approved slot count.
    for k, v in (
        ("cpuSpawnRate", str(active)),
        ("spawnMode", '"PSPAWN_MODE_AMOUNT"'),
        ("cycles", "0"),
        ("emissionTime", f"{high:.8g}"),
        ("deadTime", "0"),
        ("timeOffset", f"{delay + 1 / rate:.8g}"),
    ):
        if k == "cpuSpawnRate":
            system.remove(k)
            system.ensure(k).set("baseValue", v)
        else:
            system.set(k, v)
    for k in ("offsets", "spawnDistribution"):
        if not result.get(k) and parent.get(k):
            result.children.append(parent.get(k).copy())
    return result, dict(
        parent=unquote(inst.scalar("name")),
        particle_pool=pool,
        native_slots=active,
        source_births_per_second=demand,
        target_births_per_second=active / high,
        parent_window_s=window,
        child_life_s=[low, high],
        parent_life_s=parent_life,
        source_delay_s=delay,
        source_link_condition=unquote(link.scalar("condition")),
        limits="Native slots approximate the steady-state source population and random pool recycling. The original parent Brownian displacement, per-birth lineage and warm-up ramp are not reproduced.",
    )
