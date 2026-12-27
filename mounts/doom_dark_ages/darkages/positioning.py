"""Build the actor's native firing positions and target points from its source declarations."""

from mounts.sdk.core.decl.decltext import fmt, quote, unquote
from mounts.doom_dark_ages.darkages.read.presentation import edit, items
from mounts.sdk.doom2016.decls import typeinfo
from mounts.sdk.doom2016.decls.build import block, kv
from mounts.sdk.doom2016.units import metres_to_units


def positioning(catalog, source):
    allowed = typeinfo.fields_of("aiPositioningParms_t")
    distances = {"minEnemyPathDistance", "minDistanceFromEnemy", "maxDistanceFromEnemy",
                 "minOptimalDistanceFromEnemy", "maxOptimalDistanceFromEnemy", "desiredFiringSolutionOffset",
                 "desiredFiringSolutionRadius", "desiredMeleeIntentRadius", "minDistanceFromCurrent"}
    masks = {"desiredFiringSolutionMonsterTypeFilter": typeinfo.enum_with("AI_MONSTER_GENERIC"),
             "defaultIntentType": typeinfo.enum_with("INTENT_MELEE")}
    for index, ref in enumerate(items(source.find("aiConstants", "positioningParms"))):
        name = unquote(ref.value)
        src = edit(catalog, "aiPositioningParms", name)
        cooked = block("edit")
        for field in ("dataName", "hangoutCooldownInSeconds"):
            if item := src.get(field):
                cooked.children.append(item.copy())
        data = cooked.ensure("data")
        omitted = []
        for item in src.get("data").children:
            key = item.key
            if key not in allowed or item.is_block:
                omitted.append(key)
                continue
            if key in distances:
                data.set(key, fmt(metres_to_units(float(item.value))))
            elif key in masks:
                words = unquote(item.value).split()
                valid = [w for w in words if w in masks[key]]
                omitted.extend(w for w in words if w not in valid)
                if valid:
                    data.set(key, quote(" ".join(valid)))
            else:
                data.children.append(item.copy())
        yield name, f"decls/aipositioningparms/position{index}", block("", cooked), omitted


def targeting(catalog, name, model_tags):
    src = edit(catalog, "targeting", name)
    accepted = typeinfo.enum_with("AIM_TARGET_TYPE_AIM_ASSIST")
    target = block("edit")
    for key in ("targetable", "lockable", "skipPVSCheck"):
        if value := src.get(key):
            target.children.append(value.copy())
    pts = target.ensure("targetPoints")
    converted, omitted = [], []
    for source in items(src.get("targetPoints")):
        tag = unquote(source.scalar("tagName"))
        modes = unquote(source.scalar("targetType", default='""')).split()
        kept = [w for w in modes if w in accepted]
        if tag not in model_tags or not kept:
            omitted.append({"tag": tag, "types": modes})
            continue
        row = block(f"item[{len(converted)}]", kv("targetType", quote(" ".join(kept))), source.get("tagName").copy())
        for key in ("maxDistance", "masAimDelta", "trace", "pointOffset", "validForMelee"):
            if value := source.get(key):
                row.children.append(value.copy())
        converted.append(row)
    pts.children = [kv("num", str(len(converted))), *converted]
    return block("", target), omitted


def _movement_fields(source, target, *, distances=(), angles=(), unchanged=()):
    if source is None:
        return
    for key in distances:
        if (v := source.scalar(key)) is not None:
            target.set(key, fmt(metres_to_units(float(v))))
    for key in angles:
        if (v := source.scalar(key)) is not None:
            target.ensure(key).set("value", v)
    for key in unchanged:
        if row := source.get(key):
            target.remove(key)
            target.children.append(row.copy())


def actor_movement(source, entity):
    target = entity.get("edit").ensure("aiConstants").ensure("movement")
    _movement_fields(source.get("movement"), target, distances=("decelRate", "accelRate"),
                     angles=("alignmentTolerance",),
                     unchanged=("allowStrafing", "bodyTurnRate", "moveTurnRate", "bodyTurnAccel", "moveTurnAccel"))
    speed = source.find("movement", "moveSpeed")
    if speed and unquote(source.scalar("movement", "defaultMovementMode")) == "AIMOVEMODE_AIR":
        _movement_fields(speed, target.ensure("moveSpeed"), distances=("minRange", "maxRange"))


def movement_behavior(source, target):
    params = source.get("movementBehaviors")
    _movement_fields(params, target, angles=("curvature_maxSprint", "curvature_maxRun"),
                     distances=("pathBoundsRadius", "pathBoundsDistance", "cornerCircleRadius", "curvature_lookAheadDist",
                                "maintain_runDistance", "maintain_sprintDistance", "inertia_speedApplicationDist",
                                "inertia_inertia", "inertia_normalizationSpeed"))
    table = params.get("walkStateTurnRateConfigs") if params else None
    if table:
        out = target.ensure("walkStateTurnRateConfigs")
        out.set("num", table.scalar("num"))
        for i, row in enumerate(items(table)):
            dest = out.ensure(f"item[{i}]")
            dest.children.append(row.get("walkStates").copy())
            _movement_fields(row.get("config"), dest.ensure("config"),
                             distances=("baseNormalizationSpeed", "maxDistForAnimMovement"),
                             unchanged=("moveTurnRate", "bodyTurnRate", "bodyTurnAccel", "moveTurnAccel"))
