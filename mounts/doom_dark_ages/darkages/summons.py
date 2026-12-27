"""Compile actor-producing animation events separately from projectile releases."""

from hashlib import sha256
import json

from mounts.sdk.core.decl.decltext import unquote
from mounts.sdk.core.sources import SourceError
from mounts.sdk.doom2016.units import metres_to_units


EVENTS = {
    "ae_spawnLostSoul": ("orbit", ("entityDef",)),
    "ae_throwLostSoulSpawn": ("hold", ("entityDef", "str", "bool")),
    "ae_throwLostSoulThrow": ("throw", ("str",)),
    "ae_spitLostSoul": ("spit", ("entityDef", "str")),
    "ae_lostSoulSpawnFinished": ("spawn_finished", ()),
    "ae_rushLostSoulFinished": ("rush_finished", ()),
}


def compile_event(events, clip, command, frame, arguments):
    if command not in EVENTS:
        return None
    action, types = EVENTS[command]
    if tuple(kind for kind, _ in arguments) != types:
        raise SourceError(f"Unexpected {command} arguments on {clip} at frame {frame}.")
    args = [unquote(raw) for _, raw in arguments]
    row = {"action": action}
    for kind, value in zip(types, args):
        if kind == "entityDef":
            if not value or value == "_emptyname":
                raise SourceError(f"Missing summoned actor on {clip} at frame {frame}.")
            row["actor"] = value
        elif kind == "str":
            if not value:
                raise SourceError(f"Missing summon tag on {clip} at frame {frame}.")
            row["tag"] = value
        elif kind == "bool":
            if value not in ("true", "false"):
                raise SourceError(f"Invalid {command} flag on {clip} at frame {frame}.")
            row["tag_axis"] = value == "true"
    key = sha256(json.dumps([clip, frame, command, args]).encode()).hexdigest()[:16]
    row.update(clip=clip, frame=frame, command=command)
    if key in events and events[key] != row:
        raise SourceError(f"Colliding summon event at {clip} frame {frame}.")
    events[key] = row
    return "darkages:summon:" + key


def actor_paths(events):
    result = {}
    for actor in sorted({r["actor"] for r in events.values() if "actor" in r}):
        path = "entities/summons/" + actor.rsplit("/", 1)[-1]
        if path in result.values():
            raise SourceError(f"Distinct summoned actors resolve to {path}.")
        result[actor] = path
    return result


def child_profile(catalog, name):
    from mounts.doom_dark_ages.darkages.combat import _actor_ref, _combat_manager, _items
    from mounts.doom_dark_ages.darkages.extract import actor_inheritance
    from mounts.doom_dark_ages.darkages.projectiles import inherited
    from mounts.doom_dark_ages.darkages.read.presentation import actor_edit

    chain, *_ = actor_inheritance(catalog, name)
    actor = actor_edit(catalog, chain)
    behavior = _actor_ref(catalog, chain, "aiBehavior", "aiEditable", "behaviors", "decl")
    layer = unquote(inherited(catalog, "aiBehavior", behavior).scalar("aiFSMManagerDeclLayersConfig"))
    tree, _, _, _ = _combat_manager(catalog, name, layer)
    graphs = {unquote(g.scalar("object", "name")): [r.get("object") for r in _items(g.find("object", "nodes"))]
              for g in _items(tree.find("edit", "subGraphs"))}
    require_clear_route = set()
    for link in _items(tree.find("edit", "links")):
        edge = link.get("object")
        if (unquote(edge.scalar("transitionType", "className")) != "LS_IsChargePathOpen"
                or "DISABLED_TRANSITION" in (edge.scalar("debugFlags") or "")):
            continue
        for guard in _items(edge.find("transitionType", "object", "requiredConditions")):
            if unquote(guard.scalar("className")) == "idAICondition_Shared_HasFlightTraversalsAhead":
                if guard.scalar("object", "invertLogic") != "true":
                    raise SourceError(f"An unhandled charge requires a traversal ahead on {name}.")
                require_clear_route.add(unquote(edge.scalar("startNode")))
    classes = {}
    for states in graphs.values():
        for state in states:
            args = state.find("stateType", "object")
            if not args:
                continue
            if args.scalar("memoryEntityOffsetKeyName") and args.scalar("arrivalRadius"):
                classes["follow_radius"] = metres_to_units(float(args.scalar("arrivalRadius")))
            group = unquote(state.scalar("childFSMName"))
            for gate in _items(args.get("requiredConditions")):
                key = unquote(gate.scalar("object", "keyName"))
                if group and key in ("lostsoul_throw", "lostsoul_spit", "lostsoul_charge_target"):
                    classes[key] = group
    routes = {}
    for mode, key in (("throw", "lostsoul_throw"), ("spit", "lostsoul_spit"), ("rush", "lostsoul_charge_target")):
        pending, seen = [classes[key]], set()
        recipe = {}
        while pending:
            group = pending.pop()
            if group in seen:
                continue
            seen.add(group)
            for state in graphs[group]:
                if sub := unquote(state.scalar("childFSMName")):
                    pending.append(sub)
                kind = unquote(state.scalar("stateType", "className"))
                args = state.find("stateType", "object")
                if kind == "idShared_ExecuteChildFSM" and args:
                    for snippet in _items(args.get("onEnterSnippets")):
                        if snippet.scalar("className") == '"idAISnippet_Shared_LogicEvent"':
                            event = snippet.find("object", "logicEventProperties", "event")
                            if event is not None:
                                recipe.setdefault("entry_events", []).append(
                                    [unquote(event.scalar("decl")).removeprefix("idDeclLogicLibrary:"), int(event.scalar("id"))])
                if kind == "idLostSoulCombat_ChargeAttackMoveV2":
                    recipe["charge"] = {k: float(args.scalar(k)) for k in (
                        "maxSpeed", "acceleration", "trackingDuration", "trackingAngle",
                        "facingBasedTrackingDelay", "maxStuckTime")}
                    # The native state constructor supplies these two distances when a graph omits them.
                    for k, default in (("arrivalRadius", 0.9525), ("explosionRadius", 1.905)):
                        recipe["charge"][k] = float(args.scalar(k, default=str(default)))
                    for snippet in _items(args.get("onEnterSnippets")):
                        action = unquote(snippet.scalar("className"))
                        if action == "idAISnippet_Shared_SetFlightComponentThink":
                            recipe["charge"]["flightThink"] = snippet.scalar("object", "enable", default="true") == "true"
                        elif action == "idAISnippet_Shared_SetFlightLevelOut":
                            recipe["charge"]["levelOutSeconds"] = float(snippet.scalar("object", "duration", default="0")) / 1000
                elif kind == "idShared_MoveChargeStraightLine":
                    recipe["approach"] = {"arrival": float(args.scalar("arrivalRadius")),
                                          "tracking": float(args.scalar("trackingDuration", default="0")),
                                          "requiresClearRoute": unquote(state.scalar("name")) in require_clear_route}
                elif kind == "idShared_FlyAlongSpline":
                    recipe["spline_stuck"] = float(args.scalar("maxStuckTime"))
                elif kind == "idShared_Animation" and args.scalar("destinationNode"):
                    dest = unquote(args.scalar("destinationNode"))
                    node = "/".join(dest.rsplit("/", 2)[-2:])
                    if unquote(args.scalar("force")) != "true" or recipe.get("animation", node) != node:
                        raise SourceError(f"Unsupported {mode} animation sequence on {name}: {dest}")
                    recipe["animation"] = node
        if not {"charge", "approach", "spline_stuck", "animation"} <= recipe.keys():
            raise SourceError(f"Incomplete {mode} flight in {name} combat layer {layer}")
        routes[mode] = recipe
    size = actor.find("clipModelInfo", "size")
    radius = sum((metres_to_units(float(size.scalar(a))) * .5)**2 for a in "xyz") ** .5
    component_list = _actor_ref(catalog, chain, "aiComponentList", "aiConstants", "componentList")
    component = unquote(inherited(catalog, "aiComponentList", component_list).scalar("components", '"AICOMPONENT_LOSTSOUL"'))
    soul = inherited(catalog, "aicomponent_lostsoul", component)
    suicide = unquote(soul.scalar("suicideDecl"))
    target_offset = {k: metres_to_units(float(soul.scalar("chargeDestinationOffset", k, default=str(default))))
                     for k, default in (("x", 0), ("y", 0), ("z", 0.381))}
    explosion = unquote(actor.scalar("aiEditable", "death", "explosionDecl"))
    return {"behavior": behavior, "layer": layer, "component": component, "flight": routes, "radius": radius,
            "charge_offset": target_offset,
            "follow_radius": classes["follow_radius"], "suicide": suicide, "explosion": explosion,
            "explosion_damage": unquote(inherited(catalog, "explosion", explosion).scalar("explosionDamage"))}
