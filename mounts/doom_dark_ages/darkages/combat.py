"""Read the actor's source attack graph, selected combat FSM layers and animation commands."""

from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
import re
from shutil import copyfile
import subprocess

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import Node, unquote, write
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.member import ROOT
from mounts.doom_dark_ages.darkages.brain import LuaFields, _decl, _items, _lua
from mounts.doom_dark_ages.darkages.read.decls import decl_hash, decode_entity_def
from mounts.doom_dark_ages.darkages import summons
from mounts.doom_dark_ages.darkages.projectiles import inherited, write_damage_projectiles
from mounts.sdk.doom2016.anim.decltree import parse_text as parse_animweb
from mounts.sdk.local_paths import lua_env
from mounts.sdk.doom2016.decls import decl_lua, fsm_lua


def _walk(node):
    yield node
    for child in node.children or ():
        yield from _walk(child)


def source_value(node):
    if node is None:
        return {}
    if not node.is_block:
        kind, value, _ = decl_lua.scalar(node.value)
        if kind == "num":
            return float(value) if any(c in value.lower() for c in ".e") else int(value)
        return value
    if node.get("num") is not None:
        count = int(node.scalar("num"))
        if all(node.get(f"item[{i}]") for i in range(count)):
            return [source_value(node.get(f"item[{i}]")) for i in range(count)]
        return {i + 1: source_value(v) for i in range(count) if (v := node.get(f"item[{i}]")) is not None}
    return {unquote(r.key): source_value(r) for r in node.children}


def _actor_ref(catalog, chain, kind, *path):
    for name in chain:
        asset = catalog.find("entityDef", name)
        value = decode_entity_def(catalog.body(asset)).runtime_reference_hash(*path)
        if value is None:
            continue
        refs = {r.name for r in asset.archive.dependencies_for(asset.entry)
                if r.asset_type == kind and decl_hash(kind, r.name) == value}
        if len(refs) != 1:
            raise SourceError(f"{name} has an unresolved {kind} at {path}.")
        return refs.pop()
    return None


def _daze_settings(catalog, chain):
    name = _actor_ref(catalog, chain, "aiDazeSettings", "aiEditable", "death", "dazeSettings")
    if not name:
        return {}
    settings = source_value(inherited(catalog, "aiDazeSettings", name))
    meter = settings.get("dazeMeterData", {})
    if not settings.get("enableDaze") or not meter.get("useDazeMeter"):
        return {}
    def damages(collection, seen=()):
        if collection in seen:
            raise SourceError(f"Cyclic daze damage collection {collection}")
        row = source_value(inherited(catalog, "aiDamageDeclCollection", collection))
        matches = set(row.get("damageDecls", ()))
        for child in row.get("childCollections", ()):
            matches.update(damages(child, (*seen, collection)))
        return matches
    autofill = {}
    for rule in meter.get("autoFillDamages", ()):
        for damage in sorted(damages(rule["damageDeclCollection"])):
            autofill.setdefault(damage, rule)
    from mounts.doom_dark_ages.darkages.chassis import scale_health
    for segment in meter.get("dazeMeterSegments", ()):
        for field in ("maxDamage", "decayRate"):
            if isinstance(segment.get(field), (int, float)):
                segment[field] = scale_health(segment[field])
    return {"decl": name, "duration": settings.get("dazeDuration", 3000),
            "extend": settings.get("activeDazeExtendDuration", -1), "meter": meter, "autofill": autofill}


def _layer_filter(tree, layers):
    def active(obj):
        mask = unquote(obj.scalar("layersMask", default="")).split()
        return not mask or not layers.isdisjoint(mask)

    def retain(array, accepted):
        if array is None:
            return
        for i, item in enumerate(accepted):
            item.key = f"item[{i}]"
        array.children = [Node("num", str(len(accepted))), *accepted]

    groups = tree.find("edit", "subGraphs")
    kept, states = [], set()
    for group in _items(groups):
        g = group.get("object")
        if not active(g):
            continue
        rows = g.get("nodes")
        selected = [r for r in _items(rows) if active(r.get("object"))]
        states.update(unquote(r.scalar("object", "name")) for r in selected)
        retain(rows, selected)
        kept.append(group)
    retain(groups, kept)
    links = tree.find("edit", "links")
    retain(links, [r for r in _items(links) if active(r.get("object"))
                   and all(unquote(r.scalar("object", key)) in states for key in ("startNode", "endNode"))])


def _layer_configs(tree):
    return {unquote(r.scalar("name")): unquote(r.scalar("layersMask", default="")).split()
            for r in _items(tree.find("edit", "layersConfigs"))}


def _combat_manager(catalog, graph, layer):
    router = _decl(catalog, "aifsmmanager", "states/behaviors_combat")
    configs = _layer_configs(router)
    if layer not in configs:
        router = _decl(catalog, "aifsmmanager", "states/behaviors")
        configs = _layer_configs(router)
    mask = set(configs.get(layer, ()))
    _layer_filter(router, mask)
    roots = {root for group in _items(router.find("edit", "subGraphs"))
             for node in _items(group.find("object", "nodes"))
             if (root := unquote(node.scalar("object", "childFSMName"))) and root != "fsm_whitebox"}
    if len(roots) != 1:
        raise SourceError(f"Combat layer {layer!r} on {graph} selects {len(roots)} child FSMs.")
    root = roots.pop()
    matches = []
    for path in catalog.decl_names():
        if not path.startswith("aifsmmanager/states/aitypes/"):
            continue
        name = path.removeprefix("aifsmmanager/").removesuffix(".decl")
        body = catalog.body(catalog.find("aifsmmanager", name))
        if json.dumps(root).encode() not in body:
            continue
        tree = _decl(catalog, "aifsmmanager", name)
        configs = _layer_configs(tree)
        if layer in configs:
            _layer_filter(tree, set(configs[layer]))
            if any(unquote(g.scalar("object", "name")) == root for g in _items(tree.find("edit", "subGraphs"))):
                matches.append((name, tree, configs[layer]))
    if len(matches) > 1:
        # A variant archive can ship a second manager with the same subgraph.
        exact = [row for row in matches if row[0].rsplit("/", 1)[-1] == root.replace("_", "")]
        if len(exact) == 1:
            matches = exact
    if len(matches) != 1:
        raise SourceError(f"Expected one mounted combat FSM {root!r} for {layer!r} on {graph}, found {len(matches)}.")
    name, tree, active_layers = matches[0]
    for node in _walk(tree):
        if node.is_block and node.scalar("className") == '"idAISnippet_Shared_SetRandomTempKeySelector"':
            params = node.get("object")
            if count := params.scalar("chanceList", "num"):
                params.set("chanceCount", count)
    # SnapMap teams pit opposing-team demons and bots against each other on the primary combat states.
    # Strip playersOnly from Shared_SocialRelationAvailable transitions unless an enabled sibling splits on noPlayers.
    no_player_states = set()
    for link in _items(tree.find("edit", "links")):
        obj = link.get("object")
        if not obj or "DISABLED_TRANSITION" in (obj.scalar("debugFlags") or ""):
            continue
        tr = obj.get("transitionType")
        if tr and tr.scalar("className") == '"Shared_SocialRelationAvailable"' and tr.scalar("object", "noPlayers") == "true":
            no_player_states.add(unquote(obj.scalar("startNode")))
    for link in _items(tree.find("edit", "links")):
        obj = link.get("object")
        if not obj or unquote(obj.scalar("startNode")) in no_player_states:
            continue
        tr = obj.get("transitionType")
        if tr and tr.scalar("className") == '"Shared_SocialRelationAvailable"':
            params = tr.get("object")
            if params and params.scalar("playersOnly") == "true":
                params.remove("playersOnly")
    ranges = decl_lua.UnitRule(r"idAICondition_Shared_(DistanceToEnemy|EnemyInRangeAndAngle)",
                              r"(distanceRange|range)\.(minRange|maxRange)")
    social = decl_lua.UnitRule(r"Shared_SocialRelationAvailable", r"(minRange|maxRange)")
    module, report = fsm_lua.convert(write(tree), decl_name=name, root=root, runtime=True, source="Dark Ages",
                                     rules=(*decl_lua.FSM_UNIT_RULES, ranges, social))
    return tree, module, report, active_layers


FIRE_ARGUMENTS = {
    "ae_throwProjectile": (1, None),
    "ae_throwProjectileFromTag": (1, None),
    "ae_throwProjectileFromTagStoreInBB": (1, 3),
    "ae_throwProjectileFromTagToTarget": (3, None),
}


@dataclass
class CombatPlan:
    graph: str
    web: str
    manager: dict
    layers: tuple
    graph_module: str
    fsm_module: str
    repertoire: dict
    animation_nodes: tuple
    projectiles: tuple
    remaps: list
    behavior: str
    actions: dict
    component: dict
    tokens: dict
    component_list: str | None = None
    component_sources: dict = field(default_factory=dict)
    throw_nodes: set = field(default_factory=set)
    throw_clips: dict = field(default_factory=dict)
    throw_cues: dict = field(default_factory=dict)
    events: dict = field(default_factory=dict)
    coverage: dict = field(default_factory=dict)
    parry_cues: dict = field(default_factory=dict)
    summon_events: dict = field(default_factory=dict)
    logic_projectiles: dict = field(default_factory=dict)
    component_projectiles: dict = field(default_factory=dict)

    @property
    def fights_from_range(self):
        return bool(self.projectiles or self.coverage.get("summoned_children"))

    def bind_throws(self, catalog, model):
        from mounts.doom_dark_ages.darkages.animation import _arguments, source_node_clips
        from mounts.doom_dark_ages.darkages.aim import actor_throw, linear_throws
        from mounts.doom_dark_ages.darkages.effects import tags
        from mounts.doom_dark_ages.darkages.parry import equipment_presentation, windows
        if self.component.get("parry"):
            self.coverage["parry_windows"] = windows(catalog, model)
            self.coverage["parry_equipment_fx"] = equipment_presentation(catalog)
            for key, row in self.coverage["parry_windows"].items():
                self.parry_cues[row["clip"], row["open"], "ae_parryWindowBegin"] = "darkages:guard:" + key
                self.parry_cues[row["clip"], row["close"], row["close_command"]] = "darkages:guard_end:" + key
        aliases = source_node_clips(catalog, self.web, self.animation_nodes)
        releases = {}
        events = model.find("edit", "animEvents", "animEventMap")
        if events and "aicomponent_painelemental" in self.component:
            children = set()
            for clip in events.children:
                rows = clip.get("eventMap")
                for row in rows.children if rows else ():
                    flags = unquote(row.scalar("details", "flags", default=""))
                    if ("ANIM_EVENT_FLAG_DISABLED" not in flags.split()
                            and unquote(row.scalar("eventHandle")) in summons.EVENTS):
                        children.update(unquote(v) for kind, v in _arguments(row) if kind == "entityDef")
            self.coverage["summoned_children"] = {n: summons.child_profile(catalog, n) for n in sorted(children)}
        model_tags = tags(model) if self.coverage.get("summoned_children") else {}
        for node, names in aliases.items():
            for index, alias in enumerate([names] if isinstance(names, str) else names):
                clip = unquote(model.scalar("edit", "aliasMap", json.dumps(alias)))
                if not clip:
                    raise SourceError(f"Throw node {node} has no mounted clip for {alias}.")
                full_node = self.web + "/" + node
                if full_node in self.throw_nodes:
                    self.throw_clips.setdefault(clip, set()).add(full_node)
                rows = events.find(json.dumps(clip), "eventMap") if events else None
                if model_tags and full_node in self.throw_nodes and rows:
                    if pose := actor_throw(catalog, clip, model_tags, rows):
                        self.component.setdefault("throw_variants", {}).setdefault(full_node, []).append(dict(pose, index=index))
                for row in rows.children if rows else ():
                    name = unquote(row.scalar("eventHandle"))
                    is_logic_fire = name == "ae_notifyLogic" and bool(self.logic_projectiles)
                    is_comp_fire = name in self.component_projectiles
                    if (name not in FIRE_ARGUMENTS and not is_logic_fire and not is_comp_fire) or "ANIM_EVENT_FLAG_DISABLED" in unquote(
                            row.scalar("details", "flags", default="")).split():
                        continue
                    if _items(row.find("details", "requiredConditions")):
                        continue
                    if is_comp_fire:
                        args = _arguments(row)
                        tag = unquote(args[0][1]) if args and args[0][0] == "str" else ""
                        if tag:
                            releases.setdefault(full_node, []).append({
                                "clip": clip, "frame": float(row.scalar("details", "frameNum", default="0")),
                                "command": name, "tag": tag, "projectile": self.component_projectiles[name],
                            })
                        continue
                    if is_logic_fire:
                        args = _arguments(row)
                        if args and args[0][0] == "str":
                            notify = unquote(args[0][1])
                            for launch in self.logic_projectiles.get(notify, ()):
                                releases.setdefault(full_node, []).append({
                                    "clip": clip, "frame": float(row.scalar("details", "frameNum", default="0")),
                                    "command": name, "notify": notify, "tag": launch["tag"],
                                    "projectile": launch["projectile"],
                                })
                        continue
                    slot = FIRE_ARGUMENTS[name][0]
                    args = _arguments(row)
                    if len(args) <= slot or args[slot][0] != "projectile":
                        raise SourceError(f"Invalid projectile argument on {node}/{name}")
                    shot = unquote(args[slot][1])
                    if shot and shot != "_emptyname":
                        releases.setdefault(full_node, []).append({"clip": clip, "frame": float(row.scalar(
                            "details", "frameNum", default="0")), "command": name, "tag": unquote(args[0][1]), "projectile": shot})
        self.coverage["ranged_releases"] = releases
        seeds = set(self.projectiles) | {r["projectile"] for rows in releases.values() for r in rows}
        self.projectiles = tuple(sorted(seeds | {r["targetDecl"] for r in self.remaps if r["sourceDecl"] in seeds}))
        if "throw_variants" in self.component:
            self.component["linear_throws"] = linear_throws(catalog, self.projectiles)

    def event_mapper(self, clip, name, frame, args):
        if cue := summons.compile_event(self.summon_events, clip, name, frame, args):
            return cue
        if name == "ae_parryWindowBegin":
            return self.parry_cues.get((clip, frame, name))
        if name in ("ae_sphereBlastTelegraph", "ae_waveBlast", "ae_waveBlastTelegraph"):
            self.coverage.setdefault("waveblast_frames", []).append({
                "clip": clip, "frame": frame, "command": name, "arguments": [unquote(v) for _, v in args]})
        if name == "ae_animReleaseWaitHandle" and clip in self.throw_clips:
            key = sha256(clip.encode()).hexdigest()[:16]
            self.throw_cues.setdefault(clip, []).append((frame, "release", key))
            return "darkages:release_wait:" + key
        if name == "ae_notifyLogic" and self.logic_projectiles and args and args[0][0] == "str":
            notify = unquote(args[0][1])
            launches = self.logic_projectiles.get(notify)
            if not launches:
                return None
            cues = []
            for launch in launches:
                data = {"command": name, "tag": launch["tag"], "projectile": launch["projectile"], "args": [notify]}
                key = sha256(json.dumps([clip, frame, data], sort_keys=True).encode()).hexdigest()[:16]
                if key in self.events and self.events[key] != data:
                    raise SourceError(f"Colliding animation event keys on {clip}.")
                self.events[key] = data
                if clip in self.throw_clips:
                    self.throw_cues.setdefault(clip, []).append((frame, "fire", key))
                cues.append("darkages:fire:" + key)
            return cues[0] if len(cues) == 1 else tuple(cues)
        if name in self.component_projectiles:
            values = [unquote(value) for _, value in args]
            if not values or not values[0]:
                return None
            data = {"command": name, "tag": values[0], "projectile": self.component_projectiles[name], "args": values}
            key = sha256(json.dumps([clip, frame, data], sort_keys=True).encode()).hexdigest()[:16]
            if key in self.events and self.events[key] != data:
                raise SourceError(f"Colliding animation event keys on {clip}.")
            self.events[key] = data
            if clip in self.throw_clips:
                self.throw_cues.setdefault(clip, []).append((frame, "fire", key))
            return "darkages:fire:" + key
        if name not in FIRE_ARGUMENTS:
            return None
        projectile, store = FIRE_ARGUMENTS[name]
        values = [unquote(value) for _, value in args]
        if len(values) <= projectile or not values or not values[0] or not values[projectile]:
            raise SourceError(f"{clip} has malformed {name} at frame {frame}.")
        if store is not None and len(values) <= store:
            raise SourceError(f"{clip} has no blackboard slot for {name}.")
        data = {"command": name, "tag": values[0], "projectile": values[projectile], "args": values}
        if store is not None:
            data["store"] = values[store]
        key = sha256(json.dumps([clip, frame, data], sort_keys=True).encode()).hexdigest()[:16]
        if key in self.events and self.events[key] != data:
            raise SourceError(f"Colliding animation event keys on {clip}.")
        self.events[key] = data
        if clip in self.throw_clips:
            self.throw_cues.setdefault(clip, []).append((frame, "fire", key))
        return "darkages:fire:" + key

    def report(self):
        return {"attack_graph": self.graph, "behavior": self.behavior, "manager": self.manager,
                "layers": list(self.layers), "attacks": self.repertoire, "combat_requests": self.actions,
                "projectiles": list(self.projectiles), "projectile_remaps": self.remaps,
                "animation_nodes": list(self.animation_nodes), "fire_commands": self.events,
                "daze": self.component.get("daze", {}), "coverage": self.coverage}


def read_combat(catalog, actor_chain, actor):
    graph = _decl(catalog, "attackgraph", actor.attack_graph)
    behavior_name = _actor_ref(catalog, actor_chain, "aiBehavior", "aiEditable", "behaviors", "decl")
    behavior = inherited(catalog, "aiBehavior", behavior_name)
    layer = unquote(behavior.scalar("aiFSMManagerDeclLayersConfig"))
    tree, fsm_module, manager, layers = _combat_manager(catalog, actor.attack_graph, layer)
    hit_windows = [float(row.scalar("secondsInPast", default="0")) for node in _walk(tree)
                   if node.key == "requiredDamages" for row in _items(node)]
    manager["damage_history_seconds"] = max(hit_windows, default=0)
    remaps = [source_value(r) for r in _items(behavior.find("declRemaps", "projectileRemaps"))]
    anims, shots = set(), set()
    rows, groups, nodes, links, validators, flags = [], {}, {}, {}, Counter(), Counter()
    for bucket in _items(graph.find("edit", "subGraphs")):
        group = bucket.get("object")
        name = unquote(group.scalar("name"))
        groups[name] = {"enabled": group.scalar("enabled") != "false",
                        "proxies": [unquote(r.value) for r in _items(group.get("proxySubgraphNames"))]}
        for container in _items(group.get("nodes")):
            node = container.get("object")
            node_name = unquote(node.scalar("name"))
            nodes[node_name] = {"group": name, "enabled": node.scalar("enabled") != "false"}
            for leaf in _items(node.get("attackList")):
                into, via, dest = (unquote(leaf.scalar(k)) for k in ("intoNode", "viaNode", "destNode"))
                if not into and not via and not dest:
                    raise SourceError(f"{actor.attack_graph}/{name}/{node_name} has no animation route.")
                enabled = groups[name]["enabled"] and nodes[node_name]["enabled"] and leaf.scalar("enabled") != "false"
                entry = {"group": name, "node": node_name, "name": unquote(leaf.scalar("attackName")),
                         "into": into, "via": via, "dest": dest, "enabled": enabled}
                rows.append(entry)
                if enabled:
                    anims.update(n for n in (into, via, dest) if n)
                    if shot := unquote(leaf.scalar("projDecl")):
                        shots.add(shot)
                    for level in (group, node, leaf):
                        validators.update(unquote(level.scalar("validationCriteria", "validatorTypes", default="")).split())
                        flags.update(unquote(level.scalar("flags", default="")).split())
    for r in _items(graph.find("edit", "links")):
        links.setdefault(unquote(r.scalar("object", "startNode")), []).append(unquote(r.scalar("object", "endNode")))
    for source, targets in links.items():
        if source not in nodes or any(t not in nodes for t in targets):
            raise SourceError(f"Unresolved attack-node link on {source} in {actor.attack_graph}.")
    actions = {}
    throw_nodes = set()
    for node in _walk(tree):
        if node.key in ("transitionType", "stateType") and (cl := unquote(node.scalar("className"))):
            p = node.get("object")
            if p is None:
                continue
            if name := unquote(p.scalar("throwAnim")):
                anims.add(name)
                throw_nodes.add(name)
            if shot := unquote(p.scalar("projectileDecl")):
                shots.add(shot)
            if cl in ("Shared_ShouldAttack", "Shared_CanThrowProjectile"):
                key = unquote(p.scalar("categoryName", default='"default"'))
                actions.setdefault(cl, Counter())[key] += 1
    for r in remaps:
        if r["sourceDecl"] in shots:
            shots.add(r["targetDecl"])
    vertical = decl_lua.UnitRule(".*", r"(.*\.)?distanceRange_Vertical\.(minRange|maxRange)")
    graph_module, _ = fsm_lua.convert_raw(write(graph), decl_name=actor.attack_graph, source="Dark Ages",
                                         rules=(*decl_lua.ATTACKGRAPH_UNIT_RULES, vertical))
    repertoire = {"groups": groups, "nodes": nodes, "combos": links, "entries": rows,
                  "authored": len(rows), "enabled": sum(r["enabled"] for r in rows),
                  "validators": dict(validators), "flags": dict(flags)}
    component = {}
    bucket = behavior.get("parryMeterBucketSettings")
    if bucket and float(bucket.scalar("maxValue", default="0")) > 0:
        component["parry"] = source_value(bucket)
    daze = _daze_settings(catalog, actor_chain)
    if daze:
        component["daze"] = daze
    component_list = _actor_ref(catalog, actor_chain, "aiComponentList", "aiConstants", "componentList")
    sources = {}
    component_projectiles = {}
    if component_list:
        cl = inherited(catalog, "aiComponentList", component_list)
        for item in cl.get("components").children:
            key, ref = unquote(item.key), unquote(item.value)
            if ref and ref != "NULL":
                kind = "aicomponent_" + key.removeprefix("AICOMPONENT_").replace("_", "").lower()
                sources[key] = {"decl": ref, "type": kind}
                if key == "AICOMPONENT_FLIGHT":
                    source = inherited(catalog, kind, ref)
                    component["flight_offsets"] = {group: float(source.scalar(group, "flyingZOffset", default="0"))
                                                   for group in ("flightParms", "fastFlightParms")}
                if key in ("AICOMPONENT_HELLKNIGHT", "AICOMPONENT_PAIN_ELEMENTAL"):
                    component[kind] = source_value(inherited(catalog, kind, ref))
                    if key == "AICOMPONENT_PAIN_ELEMENTAL":
                        component[kind]["actor_radius"] = sum((dim * .5)**2 for dim in actor.clip_size) ** .5
                if key == "AICOMPONENT_CACODEMON":
                    caco = source_value(inherited(catalog, kind, ref))
                    levels = caco.get("attackLevels") or []
                    if levels and isinstance(levels, list) and levels[0].get("projectileType"):
                        comp_shot = levels[0]["projectileType"]
                        shots.add(comp_shot)
                        component_projectiles["ae_cacodemonBileAttack"] = comp_shot
                if key == "AICOMPONENT_SHIELD":
                    shield_src = source_value(inherited(catalog, kind, ref))
                    defs = {}
                    for srow in shield_src.get("shieldDefinitions") or ():
                        if sname := srow.get("name"):
                            defs[sname] = {
                                "decl": srow.get("shieldDecl", ""),
                                "on_sound": srow.get("shieldOnSound", ""),
                                "damage_sound": srow.get("shieldDamageSound", ""),
                                "fail_sound": srow.get("shieldFailSound", ""),
                            }
                    if defs:
                        component["shields"] = defs
    globals_ = _decl(catalog, "aiglobalsettings", "default")
    if "idAISnippet_Shared_SelectNewPredictionOffset" in manager["vocabulary"]["snippets"]:
        from mounts.doom_dark_ages.darkages.aim import prediction
        component["prediction"] = prediction(catalog, source_value(globals_.get("edit")), actor_chain)
    tokens = {unquote(r.scalar("tokenType")): source_value(r) for r in _items(globals_.find("edit", "tokenDatum"))}
    from mounts.doom_dark_ages.darkages.read.logicentity import notify_projectiles, wall_barrages
    logic_projectiles = notify_projectiles(catalog, actor_chain)
    barrages = wall_barrages(catalog, actor_chain)
    if barrages:
        component["wall_barrages"] = barrages
        for b in barrages.values():
            for key in ("projectile_a", "projectile_b", "projectile_a_final", "projectile_b_final"):
                if b.get(key):
                    shots.add(b[key])
    for r in remaps:
        if r["sourceDecl"] in shots:
            shots.add(r["targetDecl"])
    return CombatPlan(actor.attack_graph, actor.animation_web, manager, tuple(layers), graph_module, fsm_module,
                      repertoire, tuple(sorted(anims)), tuple(sorted(shots)), remaps, behavior_name,
                      {k: dict(v) for k, v in actions.items()}, component, tokens, component_list, sources, throw_nodes,
                      logic_projectiles=logic_projectiles, component_projectiles=component_projectiles)


def _scope_projectile_module(text, names):
    if not names:
        return text
    literals = {_lua(source): _lua(target) for source, target in names.items()}
    return re.sub(r'"(?:[^"\\]|\\.)*"', lambda token: literals.get(token[0], token[0]), text)


def _scope_projectile_names(value, names):
    if isinstance(value, dict):
        return {names.get(key, key): _scope_projectile_names(item, names) for key, item in value.items()}
    if isinstance(value, list):
        return [_scope_projectile_names(item, names) for item in value]
    return names.get(value, value) if isinstance(value, str) else value


def flight_bank_scalars(web):
    scalars = web.find("scalars")
    declared = {name for name in ("flightRollLeft", "flightRollRight") if scalars and scalars.find(name)}
    used = set()
    for sub in web.find("subWebs").all("subWeb"):
        for node in sub.all("node"):
            for tree in node.find("blendTrees").all("tree"):
                used.update(re.findall(r"\bflightRoll(?:Left|Right)\b", tree.value("blendEq", "")))
    return sorted(declared & used)


def emit_combat(folder, salt, plan, *, projectile_refs, damage_refs, projectile_report=None, member=ROOT, pain_selection=None, twitch_response=None, effect_cues=None,
                wound_hides=None, wound_hit_groups=None):
    """Bind the compiled manager, graph and active throw frames to the salted actor."""
    folder = Path(folder)
    lib = folder / "scripts/lib"
    lib.mkdir(parents=True, exist_ok=True)
    shared = Path(__file__).resolve().parents[2] / "doom_eternal/eternal/lua"
    for module in ("adapter_product", "eternal_predict", "eternal_classes", "eternal_attacks", "fsm", "units"):
        copyfile(shared / (module + ".lua"), lib / (module + ".lua"))
    for module in ("darkages_combat", "darkages_grid", "darkages_daze", "darkages_fx", "darkages_ribbon", "darkages_knots", "darkages_strip", "darkages_parry"):
        copyfile(Path(__file__).with_name("lua") / (module + ".lua"), lib / (module + ".lua"))
    modules = {"graph": member.flat("combat_fsm"), "attacks": member.flat("attack_graph")}
    presentation_sets = [effect_cues or {}, *(child.get("effect_cues", {}) for child in plan.coverage.get("summoned_actors", {}).values())]
    optional = {"summons": bool(plan.summon_events), "flight": "flight_offsets" in plan.component,
                "aim": "prediction" in plan.component or "throw_variants" in plan.component,
                "model_fx": any(a.get("op") == "model_curve" for cues in presentation_sets for actions in cues.values() for a in actions)}
    if optional["model_fx"]:
        copyfile(Path(__file__).with_name("lua") / "render_companions.lua", lib / "render_companions.lua")
    for feature, enabled in optional.items():
        if enabled:
            module = "darkages_" + feature
            copyfile(Path(__file__).with_name("lua") / (module + ".lua"), lib / (module + ".lua"))
            modules[feature] = module
    shot_names = {name: member.asset(name) for name in projectile_refs} if member.scope else {}
    for name, module in (("attack_graph", plan.graph_module), ("combat_fsm", plan.fsm_module)):
        (lib / (name + ".lua")).write_text(_scope_projectile_module(module, shot_names), encoding="utf-8")
    web = parse_animweb((folder / "decls/animweb/body.decl").read_text(encoding="utf-8"))
    components = dict(plan.component)
    if "flight_offsets" in components:
        if bank := flight_bank_scalars(web):
            components["flight_bank_scalars"] = bank
    flags = {f"{plan.web}/{w.name}/{n.name}": n.find("props").value("customFlags", "")
             for w in web.find("subWebs").all("subWeb") for n in w.all("node") if n.find("props")}
    excluded = [a for a in plan.animation_nodes if a not in flags]
    if excluded:
        raise SourceError(f"The target web is missing {len(excluded)} combat nodes, including {excluded[0]}.")
    shots = {k: member.asset(v.removeprefix("decls/projectile/")) for k, v in projectile_refs.items()}
    for node, releases in plan.coverage.get("ranged_releases", {}).items():
        for release in releases:
            if release["projectile"] not in shots:
                raise SourceError(f"{node} releases an unbuilt projectile {release['projectile']} on frame {release['frame']}")
    tokens = {}
    for name, source in plan.tokens.items():
        if not name:
            continue
        rows = [{"difficulty": v.get("enemyAggressionDifficultyValue", 0), "max": v.get("maxSimultaneousUsers", 1),
                 "cooldown": v.get("secondsBetweenUses", 0)} for v in source.get("difficultyDatum", [])]
        tokens[name] = sorted(rows, key=lambda r: r["difficulty"])
    live_shots = {k: projectile_report.get(k, {}) for k in ("grids", "curves", "flights")} if projectile_report else {}
    if projectile_report:
        live_shots["fire_sounds"] = {shot: member.flat(binding["target"].removeprefix("sounds/"))
                                    for shot, fields in projectile_report.get("sounds", {}).items()
                                    if (binding := fields.get("fireSound")) and binding.get("target")}
    cycles = {}
    for reaction, rows in (pain_selection or {}).get("cycles", {}).items():
        if reaction != "PAIN_DAZE" or not plan.component.get("daze"):
            continue
        routes = [{k: row[k] for k in ("enter", "loop", "exit", "release_destinations", "context_flags", "set_context_flags")}
                  for row in rows if row.get("exit") and row.get("release_destinations")]
        if routes:
            cycles[reaction] = routes
    gates = {}
    for clip, nodes in sorted(plan.throw_clips.items()):
        if cues := plan.throw_cues.get(clip):
            frame, kind, key = max(cues)
            for node in sorted(nodes):
                gates.setdefault(node, {})[key] = {"clip": clip, "frame": frame, "kind": kind}
    plan.coverage["throw_completion_frames"] = gates
    from mounts.doom_dark_ages.darkages.chassis import scale_health
    scaled_twitch = [[scale_health(row[0]), *row[1:]] if isinstance(row[0], (int, float)) else row
                     for row in (twitch_response or ())]
    data = {"web": plan.web, "flags": flags, "throw_gates": gates, "blend": float(web.find("props").value("defaultBlendDuration", 0)),
            "shots": shots, "events": plan.events, "remaps": plan.remaps, "links": plan.repertoire["combos"],
            "tokens": tokens, "components": components, "hit_window": plan.manager["damage_history_seconds"],
            "twitch_response": scaled_twitch,
            "projectile_data": live_shots, "pain_cycles": cycles, "effect_cues": effect_cues or {}, "wound_hides": wound_hides or {},
            "wound_hit_groups": {member.asset(k): v for k, v in (wound_hit_groups or {}).items()},
            "parry": {field: {member.asset(k): v for k, v in table.items()}
                      for field, table in (projectile_report or {}).get("parry", {}).items()
                      if field in ("credits", "reflected_damage")},
            "reflected_hit_on_enter": (pain_selection or {}).get("reflected_hit_on_enter", {}),
            "parry_windows": {key: row["damage"] for key, row in plan.coverage.get("parry_windows", {}).items()}}
    if shield := plan.coverage.get("parry_equipment_fx", {}).get("feedback"):
        data["parry_feedback"] = shield
    if plan.summon_events:
        actor_refs = summons.actor_paths(plan.summon_events)
        releases = {key: LuaFields((k, v) for k, v in event.items() if k in ("action", "actor", "tag", "tag_axis"))
                    for key, event in plan.summon_events.items()}
        data["summons"] = {"events": releases,
                           "profiles": {a: LuaFields(flight=p["flight"], radius=p["radius"], follow_radius=p["follow_radius"],
                                                     charge_offset=p["charge_offset"],
                                                     effect_cues=plan.coverage["summoned_actors"][a]["effect_cues"])
                                        for a, p in plan.coverage["summoned_children"].items() if a in actor_refs},
                           "parent_radius": plan.component["aicomponent_painelemental"]["actor_radius"],
                           "tags": plan.component["aicomponent_painelemental"]["spawnTags"]}
        plan.coverage["actor_summons"] = {"events": plan.summon_events, "entities": actor_refs}
    if member.scope:
        for field in ("shots", "events", "remaps", "projectile_data", "components"):
            data[field] = _scope_projectile_names(data[field], shot_names)
        data["parry_windows"] = {k: member.asset(v) for k, v in data["parry_windows"].items()}
        data["wound_hides"] = {member.asset(k): v for k, v in data["wound_hides"].items()}
        data["effect_cues"] = member.values(data["effect_cues"])
        for actions in data["effect_cues"].values():
            for action in actions:
                for guard in [*action.get("guard", []), *action.get("wound_stops", [])]:
                    if "wounds" in guard:
                        guard["wounds"] = [member.asset(w) for w in guard["wounds"]]
        if "parry_feedback" in data:
            data["parry_feedback"] = member.values(data["parry_feedback"])
    (lib / "combat_data.lua").write_text("return " + _lua(data) + "\n", encoding="utf-8")
    options = ", ".join(f"{key}=require({_lua(module)})" for key, module in modules.items())
    entry = 'api = 1\nlocal data = require(' + _lua(member.flat("combat_data")) + ')\n'
    if plan.summon_events:
        # A literal actor name in the entry attaches the script to a directly placed child as well.
        resolved = {
            a: plan.coverage.get("summoned_actors", {}).get(a, {}).get("qualified_entity") or member.values(ref)
            for a, ref in actor_refs.items()
        }
        entry += 'data.summons.entities = ' + _lua(resolved) + '\n'
    entry += f'require("darkages_combat").bind({_lua(member.asset("actor"))}, data, {{{options}}})\n'
    (folder / "scripts/darkages_combat.lua").write_text(entry, encoding="utf-8")
    host = paths.lua_host()
    env = lua_env()
    if host.is_file() and env.get("SNAPMAP_SDK_LUA"):
        check = subprocess.run([host, Path(__file__).with_name("inspect_combat.lua"), paths.resolved_path(lib),
                                paths.resolved_path(env["SNAPMAP_SDK_LUA"])],
                               capture_output=True, env=env, timeout=15, text=True)
        if check.returncode:
            raise SourceError("Compiled Dark Ages combat modules failed to load: " + check.stderr.strip())
        missing, sites, total = [], {}, None
        for line in check.stdout.splitlines():
            fields = line.split("\t")
            if fields[0] == "class_roles":
                total = int(fields[1])
            elif fields[0] == "missing":
                missing.append(fields[1])
            elif fields[0] == "site":
                _, cls, status, path = fields
                sites.setdefault(cls, {}).setdefault(status, []).append(path)
            else:
                raise SourceError(f"Unexpected combat coverage result: {line}")
        ordinary_missing = [name for name in missing if not sites.get(name) or sites[name].get("possible")]
        if total is None:
            raise SourceError("The combat inspector returned no class count.")
        plan.coverage["fsm_dispatch"] = {"class_roles": total, "loaded": total - len(missing), "unsupported": missing,
                                         "ordinary_encounter": {"unsupported": ordinary_missing, "sites": sites}}
    else:
        plan.coverage["fsm_dispatch"] = {"status": "unmeasured", "reason": "Lua host or product SDK unavailable"}
    plan.coverage["projectile_curve_refs"] = (projectile_report or {}).get("unresolved_curves", [])
    plan.coverage["simulation_limits"] = {
        "selection": ["Dark Ages campaign encounter group assignment and volumes",
                      "radial and per-AI token cooldowns",
                      "source animation-event prediction, target lead and navigation clamps"],
        "contact": ["player shield collision, reflected flight and pushback",
                    "attack attribution for delayed contacts where the native damage callback omits the inflictor"],
        "daze": ["per-actor Dark Ages POI rendering and difficulty-specific stimulus scaling"],
        "projectiles": ["native grid-cell spacing and source table interpolation"],
    }
    if "flight_offsets" in plan.component:
        plan.coverage["simulation_limits"]["flight"] = [
            "Target-on-nav projects the authored hover point into the actor's compatible DOOM 2016 flight volumes.",
            "Bounds visibility uses the native swept radius and filtering uses the selected SnapMap enemy.",
            "The per-state visibility history begins when the source decision first evaluates the target.",
        ]
    return plan.report()
