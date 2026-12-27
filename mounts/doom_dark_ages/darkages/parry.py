"""Link source parry cues to the melee trace and returned damage that they admit."""

from hashlib import sha256
from math import isclose

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_dark_ages.darkages.projectiles import inherited


def reflected_damage(catalog):
    """Return mounted damage IDs carrying the source's reflected-projectile bit, including inherited IDs."""
    sources, parents = {}, {}
    for asset in catalog.decl_names():
        if not asset.startswith("damage/"):
            continue
        name = asset.removeprefix("damage/").removesuffix(".decl")
        row = parse(catalog.body(catalog.find("damage", name)).decode("utf-8-sig"))
        if (value := row.scalar("edit", "damageSource")) is not None:
            sources[name] = "DAMAGESRC_SHIELD_PARRY_PROJ" in unquote(value).split()
        elif parent := unquote(row.scalar("inherit")):
            parents[name] = parent
    for name, parent in parents.items():
        seen = {name}
        while parent not in sources and parent in parents:
            if parent in seen:
                raise ValueError(f"Cyclic damage inheritance for {name}")
            seen.add(parent)
            parent = parents[parent]
        sources[name] = sources.get(parent, False)
    return {name: True for name in sorted(sources) if sources[name]}


def equipment_presentation(catalog):
    """Resolve player-owned effect listeners independently of the attacking demon's frame events."""
    from mounts.doom_dark_ages.darkages.extract import actor_inheritance
    from mounts.doom_dark_ages.darkages.read import logicfx
    from mounts.doom_dark_ages.darkages.read.shieldfx import baseline
    from mounts.doom_dark_ages.darkages.read.presentation import actor_edit, items

    player = actor_edit(catalog, actor_inheritance(catalog, "player")[0])
    weapon = unquote(player.scalar("shieldWeapon") or "")
    if not weapon:
        return {}
    weapon_decl = inherited(catalog, "weapon", weapon)
    entity = unquote(weapon_decl.scalar("weaponEntityDef") or "")
    if not entity:
        return {}
    equipment = actor_edit(catalog, actor_inheritance(catalog, entity)[0])
    # Built-in code/game IDs from the installed source executable's event table.
    ids = {0x2778b6f1: "Player/Start Parry Window", 0x1c6c5bd5: "Player/On Parry Success"}
    receivers = []
    for row in items(equipment.get("logicFXList")):
        graph = unquote(row.scalar("decl") or "")
        if not graph or row.scalar("enabled", default="true") == "false":
            continue
        listener = logicfx.listener(catalog, graph)
        for ident, name in ids.items():
            event = "code/game", ident
            if event not in listener.events:
                continue
            record = {"name": name, "library": event[0], "id": ident, "graph": graph,
                      "reachable_particles": [p for k, p in listener.reaches(event) if k == "particle"]}
            if ident == 0x1c6c5bd5:
                record["baseline"] = baseline(catalog, graph, ident)
            receivers.append(record)
    return {"owner": "defending equipment", "weapon": weapon, "entity": entity, "events": receivers,
            "hands": unquote(player.scalar("handsModelDefault")), "hands_web": unquote(player.scalar("handsAnimWeb")),
            "hands_fov_scale": float(weapon_decl.scalar("handsFovScale", default="1")),
            "model": unquote(weapon_decl.scalar("handsModelMD6")), "socket": unquote(weapon_decl.scalar("thirdPersonAttachTag"))}


def _held_shield_view(catalog, equipment, offset):
    """Resolve the camera-relative shield socket at the end of the raised guard's entry."""
    from mounts.doom_dark_ages.darkages.animation import cook_animation
    from mounts.doom_dark_ages.darkages.effects import tags
    from mounts.doom_dark_ages.darkages.extract import model_binding
    from mounts.doom_dark_ages.darkages.read.animation import read_animation
    from mounts.doom_dark_ages.darkages.read.skeleton import parse_skeleton
    from mounts.doom_dark_ages.darkages.rig import skeleton_crc
    from mounts.sdk.doom2016.anim import anim_tracks, limbs
    from mounts.sdk.doom2016.anim.decltree import parse_text
    from mounts.sdk.doom2016.units import metres_to_units

    hands = parse(model_binding(catalog, equipment["hands"])[0].decode("utf-8-sig"))
    joint, trans, rot = tags(hands)["fx_shield"]
    if any(trans) or rot != [0., 0., 0., 1.]:
        raise ValueError("First-person shield socket needs its local tag transform")

    web = parse_text(catalog.body(catalog.find("animWeb", equipment["hands_web"])).decode("utf-8-sig"))
    models = web.find("props").find("modelInfos").children
    state = "shield_charge_buildup_idle"
    poses = {}
    for stance in web.find("subWebs").all("subWeb"):
        hold = stance.find("node", state)
        if not hold:
            continue
        pair = {}
        for tree in hold.find("blendTrees").all("tree"):
            model = unquote(models[int(tree.value("modelIndex"))].key)
            aliases = tree.find("anims").all("alias")
            if model in (equipment["hands"], equipment["model"]) and aliases:
                if len(aliases) != 1 or tree.value("blendEq") != '"anim0"':
                    raise ValueError(f"Ambiguous first-person guard animation in {stance.name}/{state}")
                pair[model] = unquote(aliases[0].value("name"))
        if equipment["model"] in pair:
            raised = stance.find("node", "shield_charge_buildup_into")
            if not raised or not any(unquote(e.value("toState")) == state for e in raised.find("edges").all("edge")):
                raise ValueError(f"No shield raise leads to the held pose in {stance.name}")
            poses[stance.name] = {"hands": pair[equipment["hands"]], "shield": pair[equipment["model"]]}
    if not poses:
        raise ValueError("No mounted first-person stance contains the raised shield")

    def pose(path):
        clip = read_animation(catalog, catalog.find("anim", path))
        sk = parse_skeleton(catalog.body(catalog.find("skeleton", clip.skeleton)))
        cooked = cook_animation(catalog, path, clip.skeleton, skeleton_crc(sk))
        rotations, translations = anim_tracks.sample(cooked)[0]
        local_rot = [rotations.get(j, q) for j, q in enumerate(sk.rotations)]
        local_pos = [translations.get(j, tuple(map(metres_to_units, t))) for j, t in enumerate(sk.translations)]
        pos, axis = limbs.model_pose(sk.parents, local_rot, local_pos)
        return {name: (p, q) for name, p, q in zip(sk.joint_names, pos, axis, strict=True)}

    view = None
    for stance, clips in poses.items():
        hand = pose(clips["hands"])
        eye, eye_rot = hand["camera"]
        socket, socket_rot = hand[joint]
        shield_origin, shield_rot = pose(clips["shield"])["origin"]
        center = limbs._rot(shield_rot, [metres_to_units(v) for v in offset])
        local = limbs._rot(socket_rot, [a + b for a, b in zip(shield_origin, center)])
        position = limbs._rot(limbs._conj(eye_rot), [s + d - e for s, d, e in zip(socket, local, eye)])
        forward = limbs._rot(limbs._conj(eye_rot), limbs._rot(socket_rot, limbs._rot(shield_rot, (1., 0., 0.))))
        candidate = {"position": list(position), "forward": list(forward)}
        if view and any(not isclose(a, b, abs_tol=.001) for key in view for a, b in zip(view[key], candidate[key])):
            raise ValueError(f"The held shield socket differs by weapon in {stance}")
        view = candidate
    return view, {"hands_model": equipment["hands"], "tag": "fx_shield", "joint": joint,
                  "camera_joint": "camera", "web": equipment["hands_web"], "state": state, "frame": 0, "poses": poses,
                  "hands_fov_scale": equipment["hands_fov_scale"],
                  "approximation": "A player-only contact uses the first frame of the raised hold. Its paired "
                                   "animations follow the shield raise and precede the charge attack. The world FX "
                                   "uses the current camera, the 2016 near-depth pass and the source socket forward. "
                                   "The original weapon projection, impact frame and rotation about forward are unknown."}


def write_equipment_feedback(catalog, stock, folder, equipment):
    from mounts.doom_dark_ages.darkages.effects import tags
    from mounts.doom_dark_ages.darkages.extract import model_binding
    from mounts.doom_dark_ages.darkages.impact_fx import write_world_effect
    from mounts.doom_dark_ages.darkages.read.presentation import edit, items
    from mounts.sdk.core.decl.decltext import write
    from mounts.sdk.doom2016.anim.decltree import parse_text
    from mounts.sdk.doom2016.units import metres_to_units

    if not equipment:
        return
    sources = [r["baseline"] for r in equipment["events"] if "baseline" in r]
    if not sources:
        return
    source, = sources
    model = parse(model_binding(catalog, equipment["model"])[0].decode("utf-8-sig"))
    parent, offset, rotation = tags(model)[source["tag"]]
    if parent != "origin" or any(offset[1:]) or rotation != [0., 0., 0., 1.]:
        raise ValueError(f"Shield anchor {source['tag']} needs a full authored local transform")
    view, source["first_person_placement"] = _held_shield_view(catalog, equipment, offset)
    joints = []
    for md6 in ("zion/characters/humans/mp_male/mp_uac_striker.md6", "player/tp_body.md6"):
        for prop in parse_text(stock.text("md6def/" + md6)).find("props").all("prop"):
            tag = prop.find("tag", equipment["socket"])
            if tag and tag.value("trans") == "( 0 0 0 )" and tag.value("rot") == "( 0 0 0 1 )":
                joint = unquote(tag.value("parent"))
                if joint != "origin" and joint not in joints:
                    joints.append(joint)
    if not joints:
        raise ValueError(f"No stock player attachment for equipment socket {equipment['socket']}")
    _, target = write_world_effect(catalog, folder, source)
    particle = edit(catalog, "particle", source["particle"])
    stages = items(particle.get("stages"))
    by_name = {unquote(i.scalar("name")): stages[int(i.scalar("stageIndex"))] for i in items(particle.get("instances"))
               if i.scalar("type") == '"PARTICLE_STAGE_EMBEDDED"' and i.scalar("stageIndex") is not None}
    source["first_person_placement"]["gun_particle_stages"] = [
        name for name, stage in by_name.items() if stage.scalar("rendering", "gunParticle") == "true"]
    for record in target["stages"]:
        stage = by_name.get(record["stage"])
        if (stage and stage.scalar("systemProperties", "material") == "NULL"
                and not stage.get("distribution") and not stage.scalar("systemProperties", "staticData")
                and record.get("reason") == "no surface material"):
            record.update(reason="The authored sprite explicitly binds NULL as its material. Its graph assigns the "
                                 "equipment as a spawn surface. The sprite declares no surface distribution or model.",
                          source_stage=write(stage), source_material="NULL")
    source["target"] = target
    equipment["feedback"] = {"effect": target["emitter"], "lifetime": target["lifetime"], "cooldown": source["cooldown"],
                             "tag": source["tag"], "joints": joints, "forward_offset": metres_to_units(offset[0]),
                             "view_pose": view}



def windows(catalog, model):
    from mounts.doom_dark_ages.darkages.animation import _arguments

    result, returns = {}, {}
    clips = model.find("edit", "animEvents", "animEventMap")
    for clip in clips.children if clips else ():
        rows = clip.get("eventMap")
        if not rows:
            continue
        events = []
        for row in rows.children:
            if ("ANIM_EVENT_FLAG_DISABLED" in unquote(row.scalar("details", "flags", default="")).split()
                    or row.scalar("details", "requiredConditions", "num", default="0") != "0"):
                continue
            event = unquote(row.scalar("eventHandle"))
            frame = float(row.scalar("details", "frameNum", default="0"))
            events.append((frame, event, row))
        openings = sorted(t for t, name, _ in events if name == "ae_parryWindowBegin")
        if not openings:
            continue
        traces, current = [], None
        for t, name, row in sorted(events, key=lambda x: x[0]):
            if name in ("ae_startSphereModelTrace", "ae_startSphereModelTraceWithAutoStop"):
                damage = next((unquote(v) for k, v in _arguments(row) if k == "damage"), None)
                current = (t, damage)
            elif name == "ae_endSphereModelTrace" and current:
                start, damage = current
                current = None
                traces.append((start, t, damage, name))
            elif name == "ae_radiusDamage":
                damage = next((unquote(v) for k, v in _arguments(row) if k == "damage"), None)
                traces.append((t, t, damage, name))
        eligible = []
        for start, end, damage, command in traces:
            if damage in (None, "_emptyname", "NULL"):
                continue
            if damage not in returns:
                decl = inherited(catalog, "damage", damage)
                returns[damage] = unquote(decl.scalar("parryDamageData", "directDamage"))
            if returns[damage] not in (None, "NULL", "_emptyname"):
                eligible.append((start, end, returns[damage], command))
        path = unquote(clip.key)
        for i, opening in enumerate(openings):
            next_open = openings[i+1] if i+1 < len(openings) else float("inf")
            valid = [row for row in eligible if row[1] >= opening and row[0] < next_open]
            if not valid:
                continue
            start, end, damage, command = min(valid)
            key = sha256(f"{path}/{opening}".encode()).hexdigest()[:16]
            result[key] = {"clip": path, "open": opening, "contact": start, "close": end, "damage": damage,
                           "close_command": command}
    return result
