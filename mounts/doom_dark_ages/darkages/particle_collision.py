"""Translate source world collisions to the host's emitter-plane collision simulation."""

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages.read.presentation import items, value
from mounts.sdk.doom2016.units import metres_to_units


def apply(stage, motion, limits):
    collision = stage.get("collision")
    if not collision:
        return
    records = [row for row in items(collision.get("collisions")) if row and
               unquote(row.scalar("mode", default='"PCOLLISION_MODE_NONE"')) != "PCOLLISION_MODE_NONE"]
    if not records:
        return
    if len(records) != 1:
        limits["collision.collisions"] = [value(row) for row in records]
        return
    row = records[0]
    if (row.scalar("mode") != '"PCOLLISION_MODE_HARD_COLLISION"' or
            unquote(row.scalar("source", default='"PCOLLISION_SOURCE_WORLD"')) != "PCOLLISION_SOURCE_WORLD"):
        limits["collision.collisions"] = value(row)
        return

    # These are the reset values of the mounted collision record, separate from its legacy parent.
    def number(key, default):
        return float(row.scalar(key, default=str(default)))

    motion.collide_thickness = metres_to_units(number("thickness", 2))
    motion.collide_offset = metres_to_units(number("depthOffset", 0))
    motion.collide_min_life = number("minimalLifeTime", 0)
    motion.collide_elasticity = number("elasticity", .5)
    motion.collide_restitution = number("restitution", .5)
    if row.scalar("conditionalKill") == "true":
        motion.collide_penetration = metres_to_units(number("killPenetrationThreshold", .02))
        motion.collide_speed = metres_to_units(number("killVelocityThreshold", .141))
    limits["collision.world"] = "sampled surfaces under and behind the emitter"
    for key in ("friction", "angularMomentumDamping", "particleSizeFactor"):
        if extra := number(key, 0):
            limits["collision." + key] = extra
    if collision.get("squeeze"):
        limits["collision.squeeze"] = value(collision.get("squeeze"))
