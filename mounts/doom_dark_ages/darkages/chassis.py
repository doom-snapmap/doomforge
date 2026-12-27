"""Resolve a Dark Ages actor's compiled gameplay settings and write its SnapMap encounter."""

from dataclasses import dataclass
import json
import math

from mounts.sdk.core.decl.decltext import fmt, parse, quote, unquote, write
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.read.decls import decode_entity_def, decl_hash
from mounts.doom_dark_ages.darkages.positioning import actor_movement, movement_behavior, positioning, targeting
from mounts.doom_dark_ages.darkages.interactions import player_interactions
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit, edit as source_edit
from mounts.doom_dark_ages.darkages.rig import aim_joint
from mounts.sdk.doom2016.decls.build import block, kv
from mounts.sdk.doom2016.decls.movement import movement_graph
from mounts.sdk.doom2016.decls.typeinfo import enum_with
from mounts.sdk.doom2016.effects.teleport import TELEPORT_ENTITYDEF, teleport_size
from mounts.sdk.doom2016.snapmap import contract as C, flight, stock as S, traversal
from mounts.sdk.doom2016.units import metres_to_units


# Dark Ages player weapons, monster HP, gore thresholds, pain/daze buckets and
# reflected-to-AI damage run ~16x higher than DOOM 2016 SnapMap, while
# monster-to-player attack damage remains 1:1 on the 100-HP player scale.
HEALTH_SCALE = 1 / 16


def scale_health(value: float) -> float:
    return value * HEALTH_SCALE


def resolve_radius_joints(joints, skeleton, source_skeleton=None):
    """Map radiusDamageJoints onto joints present in the primary body skeleton."""
    if skeleton is None:
        return tuple(joints)
    present = set(skeleton.joint_names)
    source = source_skeleton or skeleton
    index = {name: i for i, name in enumerate(source.joint_names)}
    resolved = []
    for joint in joints:
        current = joint
        while current and current not in present:
            slot = index.get(current)
            if slot is None:
                current = None
                break
            parent = source.parents[slot]
            current = source.joint_names[parent] if parent >= 0 else None
        if current and current not in resolved:
            resolved.append(current)
    return tuple(resolved)


@dataclass(frozen=True)
class Actor:
    health: float
    starting_health: float
    clip_size: tuple[float, float, float]
    faction: str
    animation_web: str
    movement_graph: str
    attack_graph: str | None
    has_projectile_remaps: bool
    behavior: str
    entrance_node: str
    radius_joints: tuple[str, ...]
    entity_damage: str
    twitch_pain: str | None
    flight_component: str | None = None
    clip_offset: tuple[float, float, float] = (0.0, 0.0, 0.0)
    model_scale: float = 1.0


def uses_flight(movement):
    return (movement is not None and (unquote(movement.scalar("defaultNavMode")) == "FLIGHT"
                                     or unquote(movement.scalar("defaultMovementMode")) == flight.MODE))


def flight_component(catalog, component_list):
    components = source_edit(catalog, "aiComponentList", component_list)
    name = unquote(components.scalar("components", '"AICOMPONENT_FLIGHT"'))
    if not name or name == "NULL":
        raise SourceError(f"Source flight movement has no AICOMPONENT_FLIGHT in {component_list}.")
    return name


def read_actor(catalog, chain, *, require_attack_graph=True):
    assets = [catalog.find("entityDef", name) for name in chain]
    defs = [decode_entity_def(catalog.body(asset)) for asset in assets]

    def number(path):
        for actor in defs:
            value = actor.runtime_float(*path)
            if value is not None:
                if not math.isfinite(value) or value <= 0:
                    raise SourceError(f"Invalid {path} on {chain[0]}: {value}")
                return value
        raise SourceError(f"{chain[0]} has no compiled {path}")

    def reference(kind, path, *, optional=False):
        for asset, actor in zip(assets, defs):
            value = actor.runtime_reference_hash(*path)
            if value is None:
                continue
            if value == 0 and optional:
                return None
            matches = {r.name for r in asset.archive.dependencies_for(asset.entry)
                       if r.asset_type == kind and decl_hash(kind, r.name) == value}
            if len(matches) == 1:
                return matches.pop()
            raise SourceError(f"Unresolved {kind} at {path} on {asset.entry.name}")
        if optional:
            return None
        raise SourceError(f"Could not resolve {kind} at {path} on {chain[0]}")

    faction = next((v for actor in defs if (v := actor.runtime_string("factionName")) is not None), None)
    source_behavior = behavior = reference("aiBehavior", ("aiEditable", "behaviors", "decl"))
    graph = reference("attackgraph", ("aiEditable", "behaviors", "attackGraph"), optional=not require_attack_graph)
    web = movement = projectiles = None
    seen = set()
    while behavior:
        if behavior in seen:
            raise SourceError(f"Cyclic aiBehavior inheritance at {behavior}")
        seen.add(behavior)
        bdef = catalog.find("aiBehavior", behavior)
        if bdef is None:
            raise SourceError(f"Missing aiBehavior {behavior} on {chain[0]}")
        parms = parse(catalog.body(bdef).decode("utf-8-sig"))
        if web is None:
            web = unquote(parms.scalar("edit", "animation", "animWebs", "animWebs[0]"))
        if movement is None:
            movement = unquote(parms.scalar("edit", "movementBehaviors", "movementGraph"))
        if projectiles is None:
            projectiles = parms.scalar("edit", "declRemaps", "projectileRemaps", "num")
        behavior = unquote(parms.scalar("inherit"))
    if not faction or not web:
        raise SourceError(f"Missing faction or animation web on {chain[0]}")
    health = ("aiHealth", "components", 0)
    radius_joints = []
    for definition in reversed(defs):
        changes = definition.runtime_string_list("actorEditable", "radiusDamageJoints")
        if changes is None:
            continue
        count, slots = changes
        if count is not None:
            radius_joints = (radius_joints + [""] * count)[:count]
        for slot, value in slots.items():
            if slot >= len(radius_joints):
                raise SourceError(f"Invalid radiusDamageJoints index {slot} on {chain[0]}")
            radius_joints[slot] = value
    entrance = next((v for d in defs if (v := d.runtime_string("aiEditable", "spawnSettings", "entranceAnimPath")) is not None), "")
    if entrance and not entrance.startswith(web + "/"):
        raise SourceError(f"Entrance {entrance} is outside actor web {web}")
    health_groups = reference("entityDamage", ("actorEditable", "entityDamageComponent", "entityDamage"))
    movement_settings = source_edit(catalog, "aiBehavior", source_behavior).find("movement")
    air = None
    if uses_flight(movement_settings):
        air = flight_component(catalog, reference("aiComponentList", ("aiConstants", "componentList")))
    def offset_axis(axis):
        for actor in defs:
            value = actor.runtime_float("clipModelInfo", "offset", axis)
            if value is not None:
                if not math.isfinite(value):
                    raise SourceError(f"Invalid ('clipModelInfo', 'offset', {axis!r}) on {chain[0]}: {value}")
                return metres_to_units(value)
        return 0.0

    def scale_axis(axis):
        for actor in defs:
            value = actor.runtime_float("renderModelInfo", "scale", axis)
            if value is not None:
                if not math.isfinite(value) or value <= 0:
                    raise SourceError(f"Invalid ('renderModelInfo', 'scale', {axis!r}) on {chain[0]}: {value}")
                return value
        return 1.0

    scales = tuple(scale_axis(a) for a in "xyz")
    if max(scales) - min(scales) > 1e-4:
        raise SourceError(f"Non-uniform renderModelInfo.scale {scales} on {chain[0]} is not supported")

    return Actor(number((*health, "max", "defaultValue")), number((*health, "starting", "defaultValue")),
                 tuple(metres_to_units(number(("clipModelInfo", "size", a))) for a in "xyz"),
                 faction, web, movement, graph, int(projectiles or 0) > 0, source_behavior, entrance,
                 tuple(radius_joints), health_groups,
                 reference("twitchPain", ("aiEditable", "death", "declTwitchPain"), optional=True), air,
                 tuple(offset_axis(a) for a in "xyz"), scales[0])


def apply_clip_model(edit, actor):
    """Write CLIPMODEL_BOX size, plus offset + ignoreUnfixCollisionOffsetBug when shifted."""
    clip = edit.ensure("clipModelInfo")
    clip.set("type", quote("CLIPMODEL_BOX"))
    size = clip.ensure("size")
    for axis, units in zip("xyz", actor.clip_size, strict=True):
        size.set(axis, fmt(units))
    if any(abs(v) > 1e-6 for v in actor.clip_offset):
        off = clip.ensure("offset")
        for axis, units in zip("xyz", actor.clip_offset, strict=True):
            if abs(units) > 1e-6:
                off.set(axis, fmt(units))
        clip.set("ignoreUnfixCollisionOffsetBug", "true")


def _put(folder, path, tree):
    dest = folder / path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(write(tree), encoding="utf-8", newline="\n")


def write_flight(folder, catalog, actor, entity, web_name, *, name="decls/aicomponent_flight/flight", web_path=None):
    from mounts.sdk.doom2016.anim import decltree

    web = decltree.parse_text((web_path or (folder / (web_name + ".decl"))).read_text(encoding="utf-8"))
    nodes = {f"{actor.animation_web}/{sub.name}/{node.name}": f"{web_name}/{sub.name}/{node.name}"
             for sub in web.find("subWebs").all("subWeb") for node in sub.all("node")}
    source = source_edit(catalog, "aiComponent_Flight", actor.flight_component)
    cooked, unsupported = flight.component(source, nodes.get)
    _put(folder, name + ".decl", cooked)
    flight.bind(entity, name)
    return {"source": actor.flight_component, "component": name, "unsupported": unsupported}


def apply_actor_settings(catalog, chain, entity, skeleton, model_tags, folder, *, motion=None, executions=None):
    source = actor_edit(catalog, chain)
    edit = entity.get("edit")
    lengths = ("aiEditable.perception.obstaclePerceptionRadius", "aiEditable.perception.closePerceptionRadius",
               "aiEditable.movement.wanderRadius", "aiEditable.cover.coverRadius", "aiEditable.cover.maxEnemyCoverDistance")
    fields = ("aiEditable.perception.senseUpdatesOnNonEnemies", "aiEditable.movement.useTraversalClassA",
              "actorConstants.painInfo.decayDelay",
              "actorConstants.bulletPenetrationData.energyCostToPenetrate", "actorConstants.bulletPenetrationData.damageScaleToPenetrate",
              "aiEditable.death.canBecomeInjured", "aiConstants.syncMelee.msAfterAttackBeforeCanSync")
    scaled_damage = ("actorConstants.painInfo.bucketMaxValue", "actorConstants.painInfo.decayRate")
    copied = {"player_interactions": player_interactions(catalog, source, entity, folder, motion, executions)}
    for field in (*fields, *lengths, *scaled_damage):
        *parts, key = field.split(".")
        value = source.scalar(*parts, key)
        if value is None:
            continue
        dest = edit
        for part in parts:
            dest = dest.ensure(part)
        if field in lengths:
            result = fmt(metres_to_units(float(value)))
        elif field in scaled_damage:
            result = fmt(scale_health(float(value)))
        else:
            result = value
        dest.set(key, result)
        copied[field] = result
    for offset in ("eyeOffset", "crouchedEyeOffset"):
        raw = {axis: source.scalar("actorConstants", "perception", offset, axis) for axis in "xyz"}
        present = {axis: float(v) for axis, v in raw.items() if v is not None}
        if present and any(v != 0 for v in present.values()):
            dest = edit.ensure("actorConstants").ensure("perception").ensure(offset)
            for axis, v in present.items():
                result = fmt(metres_to_units(v))
                dest.set(axis, result)
                copied[f"actorConstants.perception.{offset}.{axis}"] = result
    joint = unquote(source.scalar("aiConstants", "defaultHitJoint"))
    if joint:
        if joint not in skeleton.joint_names:
            raise SourceError(f"Default hit joint {joint!r} is absent from {chain[0]}")
        edit.ensure("aiConstants").set("defaultHitJoint", quote(joint))
        copied["aiConstants.defaultHitJoint"] = joint
    body = aim_joint(skeleton, model_tags, "body") or joint
    targets = {"AIMPOINT_CENTER": body, "AIMPOINT_TORSO": body} if body else {}
    if head := aim_joint(skeleton, model_tags, "head"):
        targets["AIMPOINT_HEAD"] = head
    if targets:
        aim = edit.ensure("actorConstants").ensure("aimPointJoints")
        aim.children = [kv("num", str(len(targets)))]
        for i, (kind, name) in enumerate(targets.items()):
            aim.children.append(block(f"item[{i}]", kv("type", quote(kind)), kv("name", quote(name))))
        copied["actorConstants.aimPointJoints"] = targets
    positions = list(positioning(catalog, source))
    if positions:
        target = edit.ensure("aiConstants").ensure("positioningParms")
        target.children = [kv("num", str(len(positions)))]
        copied["positioning"] = {}
        for i, (name, path, decl, omitted) in enumerate(positions):
            _put(folder, path + ".decl", decl)
            target.set(f"item[{i}]", quote(path))
            copied["positioning"][name] = {"target": path, "unsupported": omitted}
    if name := unquote(source.scalar("targetingDecl")):
        decl, omitted = targeting(catalog, name, model_tags)
        _put(folder, "decls/targeting/body.decl", decl)
        edit.set("targetingDecl", quote("decls/targeting/body"))
        copied["targeting"] = {"source": name, "unsupported": omitted}
    return copied


def _add_row(tree, name, row):
    array = tree.find("edit", name)
    items = S.items(array)
    if array is None or array.scalar("num") != str(len(items)):
        raise ValueError(f"Stock conductor has an invalid {name} list")
    row.key = f"item[{len(items)}]"
    array.children.append(row)
    array.set("num", str(len(items) + 1))


def _stationary_movement_graph():
    """Minimal valid 1-subgraph MOVE_NODE_NOOP movementGraph for stationary actors (avoids NULL subGraph[0] crash)."""
    settings = block("object", kv("className", '"idDeclAIMovementSubGraph"'),
                     block("object", kv("name", '"subgraph_root"'),
                           block("position", kv("x", "0"), kv("y", "0")),
                           kv("subwebName", '""'), kv("walkState", '"WALKSTATE_MAX"'),
                           kv("enabled", "true"), kv("checkDist", "false"), kv("maxWalkStateDist", "0")))
    node = block("object", kv("className", '"idDeclAIMovementNode"'),
                 block("object", kv("name", '"root"'),
                       block("position", kv("x", "0"), kv("y", "0")),
                       kv("internalOnly", "false"), kv("stateName", '""'),
                       kv("nodeFlags", '"MOVE_NODE_NOOP"'), kv("enabled", "true")))
    return block("", block("edit", block("subGraphs", block("subGraph", settings, block("nodes", block("node", node))))))


def write_behavior(folder, catalog, actor, entity, pain_graph=None, *, source_editable, traversal_type=None,
                   native_behavior=None):
    if actor.movement_graph:
        asset = catalog.find("aiMovementGraph", actor.movement_graph)
        if asset is None:
            raise SourceError(f"Missing aiMovementGraph {actor.movement_graph}")
        edit = parse(catalog.body(asset).decode("utf-8-sig")).get("edit")
        _put(folder, "decls/aimovementgraph/movement.decl", movement_graph(edit))
    else:
        _put(folder, "decls/aimovementgraph/movement.decl", _stationary_movement_graph())
    behavior = block("", kv("inherit", quote(native_behavior or "behaviors/zion/default")),
                     block("edit", block("movementBehaviors", kv("movementGraph", quote("decls/aimovementgraph/movement")))))
    if not native_behavior:
        S.bind_scripted_combat(entity.get("edit"), source_editable, behavior.get("edit"))
    source = source_edit(catalog, "aiBehavior", actor.behavior)
    source_type = unquote(source.scalar("monsterType"))
    supported = source_type in enum_with("AI_MONSTER_GENERIC")
    # Never borrow a stock monsterType (e.g. AI_MONSTER_BARON/HELLKNIGHT) onto an
    # actor that lacks that stock demon's C++ components: FUN_1404b7aa0 (VK 0x4b7de4)
    # tests (monsterType & 0x10200) and dereferences idAI2+0x2cd18 (idAIComponent_Hellknight).
    target_type = source_type if supported else "AI_MONSTER_GENERIC"
    if supported:
        behavior.get("edit").set("monsterType", quote(source_type))
    if traversal_type:
        settings = behavior.get("edit").ensure("traversalBehaviors")
        settings.set("traversalMonsterType", quote(traversal_type))
        if traversal_type != traversal.NONE:
            settings.set("traversalSubwebName", quote(traversal.SUBWEB))
    actor_movement(source, entity)
    movement_behavior(source, behavior.find("edit", "movementBehaviors"))
    if pain_graph:
        behavior.get("edit").ensure("damageBehaviors").set("painGraph", quote(pain_graph))
    _put(folder, "decls/aibehavior/behavior.decl", behavior)
    return {"source_behavior": actor.behavior, "source_monster_type": source_type,
            "native_layer": unquote(behavior.scalar("edit", "aiFSMManagerDeclLayersConfig")),
            "scripted_combat_key": None if native_behavior else S.SCRIPTED_COMBAT_KEY,
            "target_monster_type": target_type,
            "matched_source_type": supported}


def write_encounter(folder, index, actor, *, portrait, name, ranged, description=None, navigation=None, member_number=0,
                    skeleton=None, source_skeleton=None):
    all_demons = S.read(index)
    faction = actor.faction.casefold().replace("_", "")
    placeable = [d for d in all_demons.values() if d.placeable_row]
    hosts = [d for d in placeable if C.stock_facts(d).flying] if actor.flight_component else placeable
    relatives = [d for d in hosts
                 if d.faction_name and d.faction_name.casefold().replace("_", "") == faction]
    if not relatives:
        relatives = list(hosts)
    if not relatives:
        raise SourceError(f"No stock SnapMap host available for {actor.faction!r}")
    # The host supplies its faction, navigation and SnapMap conventions to the new spawn type.
    target_health = scale_health(actor.health)
    donor = min(relatives, key=lambda d: (abs(math.log(target_health / d.health)), S.SPAWN_FLAGS[d.flag]))
    st = S.StockText(index)
    stock_actor = st.merged("entitydef/" + donor.entitydef)
    aas = quote(navigation.aas) if navigation else stock_actor.scalar("edit", "aiConstants", "movement", "aasName")
    box = tuple(math.ceil(n) for n in actor.clip_size)
    if not actor.flight_component:
        box = C.cap_toybox_size(box)
    d = C.Demon("entities/actor", "entities/encounter", "decls/snapaiencounter/single",
                "#str_actor_name", "#str_actor_desc", "meshes/body.md6", "decls/animweb/body",
                "", box, C.nav_of(aas, bool(actor.flight_component) or not aas), ranged,
                donor, C.number_for(member_number), codex="decls/codex/actor")
    edit = block("edit")
    C.apply_deltas(edit, C.entity_deltas(d, st, all_demons))
    edit.set("npcName", quote(d.name_tag))
    edit.ensure("renderModelInfo").set("model", quote(d.editor_model))
    radius_joints = resolve_radius_joints(actor.radius_joints, skeleton, source_skeleton)
    radius = edit.ensure("actorEditable").ensure("radiusDamageJoints")
    radius.set("num", str(len(radius_joints)))
    for slot, joint in enumerate(radius_joints):
        radius.set(f"item[{slot}]", quote(joint))
    apply_clip_model(edit, actor)
    health = edit.ensure("aiHealth").ensure("components").ensure("components[0]")
    health.set("max", fmt(target_health))
    health.set("starting", fmt(scale_health(actor.starting_health)))
    constants = edit.ensure("aiConstants")
    if cs := stock_actor.scalar("edit", "aiConstants", "combat", "chainsawMSToOverheat"):
        constants.ensure("combat").set("chainsawMSToOverheat", cs)
    if aas:
        constants.ensure("movement").set("aasName", aas)
    constants.ensure("animation").ensure("animWebs").set("animWebs[0]", quote(d.editor_web))
    editable = edit.ensure("aiEditable")
    editable.ensure("behaviors").set("decl", quote("decls/aibehavior/behavior"))
    editable.ensure("spawnSettings").set("spawnFXEntityDef", quote("entities/spawn_fx"))
    if actor.entrance_node:
        node = actor.entrance_node.removeprefix(actor.animation_web + "/")
        editable.ensure("spawnSettings").set("entranceAnimPath", quote(f"decls/animweb/body/{node}"))
    _put(folder, "entities/spawn_fx.decl", block("", kv("inherit", quote(TELEPORT_ENTITYDEF)),
         block("edit", kv("fxSizeScalar", fmt(teleport_size(actor.clip_size[2]))))))
    _put(folder, "entities/encounter.decl", C.placeable(d))
    _put(folder, "decls/snapaiencounter/single.decl", C.encounter(d, st.merged("snapaiencounter/" + donor.encounter)))
    _put(folder, "decls/codex/actor.decl", C.codex(d))
    conductor = st.tree(S.CONDUCTOR).copy()
    _add_row(conductor, "aiTypeList", C.conductor_row(d))
    mods = C.mods_row(d)
    if mods is not None:
        _add_row(conductor, "globalAIMods", mods)
    _put(folder, "native/" + C.CONDUCTOR_FILE, conductor)
    tile = C.toybox_row(d, all_demons, "materials/portrait" if portrait else None)
    _put(folder, "editor/templates/encounter.decl", tile)
    tab = unquote(st.merged("snapeditorentitydef/" + donor.row).scalar("edit", "categoryNameTag"))
    (folder / "editor/toybox.json").write_text(json.dumps({"tiles": {"encounter": {
        "entity": d.placeable, "template": "editor/templates/encounter.decl", "tab": tab,
    }}}, indent=2) + "\n", encoding="utf-8")
    (folder / "editor/strings.json").write_text(
        json.dumps({"actor_name": name, "actor_desc": (description or f"{name} combat encounter.").strip()}, indent=2) + "\n",
        encoding="utf-8",
    )
    return block("", kv("inherit", quote("ai/default")), kv("class", quote("idAI2")), edit), donor.entitydef, stock_actor
