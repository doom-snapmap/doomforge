"""Translate finite bursts of children emitted by individual source particles."""

import math

from mounts.sdk.core.decl.decltext import quote, unquote
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.sdk.doom2016.effects.particle_budget import budget, DIVERSITY_STEP
from mounts.sdk.doom2016.effects.particle_motion import mark_family


def _schedule(link, parent, child, pool):
    rate_field = link.get("rate")
    if (link.scalar("condition") != '"PSPAWN_CONDITION_RATE_IN_TIMESPAN"' or not rate_field
            or any(n.key != "baseValue" for n in rate_field.children)):
        raise ValueError("child spawn condition or variable rate requires another schedule")
    delay = float(link.scalar("delay", default="0"))
    duration = float(link.scalar("duration", default="1"))
    rate = float(rate_field.scalar("baseValue", default="0"))
    window = min(duration, float(parent.scalar("particleLife", "val1")) - delay)
    count = int(parent.scalar("totalParticles"))
    if rate <= 0 or window <= 0 or count <= 0 or pool <= 0 or delay < 0:
        raise ValueError("child has no positive source birth window, capacity or rate")
    if float(child.scalar("systemProperties", "particleLife", "val0")) < window:
        raise ValueError("the child pool can recycle slots during the parent's burst")
    capacity = budget(child)
    if capacity is None or count > capacity:
        raise ValueError("simultaneous child births exceed the native particle stage capacity")
    offset = float(parent.scalar("timeOffset", default="0")) + delay
    ticks = min(math.floor(window * rate + 1e-6), math.ceil(pool / count))
    if not 0 < ticks <= 64:
        raise ValueError("child birth batches exceed the native stage range or have zero births")
    return rate, [(offset + (j + 1) / rate, min(count, pool - j * count)) for j in range(ticks)]


def emit(source, instances, table, pending, build):
    links = {}
    for instance in instances:
        if unquote(instance.scalar("type", default="")) != "PARTICLE_STAGE_EMBEDDED":
            continue
        stage = source[int(instance.scalar("stageIndex"))]
        for link in items(stage.find("spawnChildren", "spawns")):
            links.setdefault(unquote(link.scalar("stage")), []).append((unquote(instance.scalar("name")), link))
    for name, stage, record in pending:
        try:
            candidates = links.get(name, ())
            if len(candidates) != 1:
                raise ValueError("child requires exactly one source parent")
            parent_name, link = candidates[0]
            parents = [row for row in table.children if unquote(row.scalar("stageName", default="")) == parent_name]
            split = any(unquote(row.scalar("stageName", default="")).startswith(parent_name + "~") for row in table.children)
            if len(parents) != 1 or split or parent_name in links or stage.get("spawnChildren"):
                raise ValueError("child requires an independently emitted parent burst")
            parent = parents[0]
            props = parent.get("systemProperties")
            if (props.scalar("cycles") != "1" or props.scalar("spawnBunching") != "0"
                    or props.scalar("particleLife", "val0") != props.scalar("particleLife", "val1")):
                raise ValueError("child requires synchronous single-cycle parents of known lifetime")
            pool = int(stage.scalar("systemProperties", "maxGpuSpawnedParticles", default="0"))
            if (stage.scalar("systemProperties", "staticData") or stage.get("ribbon") or stage.get("light")
                    or any(n.key != "factor" for n in (stage.get("velocityInherit").children if stage.get("velocityInherit") else ()))):
                raise ValueError("child requires an ordinary sprite with scalar velocity inheritance")
            child, limits = build(stage, name)
            if child is None:
                raise ValueError(limits)
            rate, batches = _schedule(link, props, child, pool)
            start = len(table.children)
            p = int(parent.key[5:-1])
            if start + len(batches) - 1 - p > 64:
                raise ValueError("child birth schedule exceeds the native relative stage range")
            fraction = float(stage.scalar("velocityInherit", "factor", default="0"))
            copies = []
            for j, (birth, count) in enumerate(batches):
                index = start + j
                label = name if j == 0 else f"{name}_birth_{j + 1}"
                row = child.copy()
                row.key = f"item[{index}]"
                row.set("stageName", quote(label))
                clock = row.get("systemProperties")
                clock.set("totalParticles", str(count))
                clock.set("spawnBunching", "0")
                clock.set("cycles", "1")
                clock.set("timeOffset", f"{birth:.9g}")
                clock.set("diversity", str((j * DIVERSITY_STEP) & 0x7fff))
                mark_family(row, 1000 + p - index, fraction)
                table.children.append(row)
                copies.append(label)
            mark_family(parent, -1)
            record.clear()
            record.update(stage=name, status="native-particle", target_stage_names=copies, target_stages=len(batches),
                          source_controls=limits, parent_births=dict(parent=parent_name, rate=rate, pool=pool,
                          count=sum(n for _, n in batches), velocity_inherit=fraction))
        except ValueError as exc:
            record["reason"] = str(exc)
