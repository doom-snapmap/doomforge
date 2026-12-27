"""Bind source executions to the host's native stagger and player interactions."""

import math
from functools import cache
from hashlib import sha256
from struct import unpack_from

from mounts.sdk.core.decl.decltext import parse, quote, unquote, write
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.sdk.doom2016.anim import decltree as web
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.decls.build import block, kv
from mounts.sdk.doom2016.decls.sync import KILL_DAMAGE, helper, player, sync_block, target
from mounts.sdk.doom2016.snapmap.enemy_contract import add_stun_mappings
from mounts.sdk.doom2016.units import metres_to_units


def _walk(node):
    yield node
    for child in node.children or ():
        yield from _walk(child)


def _write(folder, name, tree):
    path = folder / (name + ".decl")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(write(tree), encoding="utf-8", newline="\n")


def _threat_tables(stock, config, disabled, folder, *, remaps=None, supported=frozenset()):
    config = config.copy()
    blocked = set(disabled or ()) | {"PAIN_DEATH"}
    remaps = dict(remaps or ())
    max_needed = 0.0
    for entry in items(config):
        name = unquote(entry.scalar("decl"))
        table = stock.merged("aithreatmanagement/" + name)
        edited = False
        for node in _walk(table):
            if node.get("num") is None:
                continue
            # A shorter inherited array can still have old item keys in its merged text.
            rows = items(node)
            kept = []
            for row in rows:
                if row is not None and node.key == "reactions":
                    reaction = unquote(row.scalar("reaction"))
                    if reaction in blocked:
                        edited = True
                        continue
                    if reaction in remaps:
                        row.set("reaction", quote(remaps[reaction]))
                        edited = True
                    if (need := row.scalar("totalDamageNeeded")) is not None:
                        max_needed = max(max_needed, float(need))
                kept.append(row)
            edited |= len(kept) != len(rows)
            node.children = [child for child in node.children if not child.key.startswith("item[")]
            node.set("num", str(len(kept)))
            for i, row in enumerate(kept):
                if row is not None:
                    row.key = f"item[{i}]"
                    node.children.append(row)
        edited |= add_stun_mappings(table, supported)
        if edited:
            reference = "decls/aithreatmanagement/" + name
            _write(folder, reference, table)
            entry.set("decl", quote(reference))
    return config, max_needed


def _held_stagger(path, context, cycles, nodes, motion_keys):
    parent = path.rsplit("/", 1)[0]
    destinations = {(edge.find("toSubWeb").name if edge.find("toSubWeb") else parent) + "/" + edge.find("toState").name
                    for edge in nodes[path].find("edges").all("edge") if edge.find("toState")}
    compatible = [c for c in cycles if set(c["context_flags"]) == set(context) and c.get("exit")
                  and c.get("release_destinations") and c["loop"] == parent + "/loop_stagger"]
    for cycle in compatible:
        if cycle["loop"] in destinations:
            return path, cycle
    keys = motion_keys(path)
    for cycle in compatible:
        entry = cycle["enter"]
        if keys and entry in nodes and motion_keys(entry) == keys:
            return entry, cycle
    return None


def _source_stagger(groups, available, damage, looped):
    """A donor without a pain graph still supplies the native glory-kill window."""
    from mounts.doom_dark_ages.darkages.animation import _destination
    from mounts.doom_dark_ages.darkages.reactions import _object

    def destinations(path):
        node = available.get(path)
        edges = node.find("edges") if node else None
        return {_destination(path, e) for e in edges.all("edge") if e.find("toState")} if edges else set()

    entries = {direction: f"stagger/stationary_{direction}_into" for direction in ("front", "back", "left", "right")}
    loop, exit_node = "stagger/loop_stagger", "stagger/out_stagger"
    if any(loop not in destinations(path) for path in entries.values()):
        omni = next((path for path in ("stagger/hands_front_into", *sorted(available))
                     if path.startswith("stagger/") and path not in (loop, exit_node) and loop in destinations(path)),
                    None)
        if omni:
            entries = {direction: omni for direction in ("front", "back", "left", "right")}
    existing = {unquote(g.scalar("object", "object", "painType")) for g in groups.children}
    added = set()
    for kind, field in (("PAIN_STAGGER", "staggerLength"), ("PAIN_STAGGER_VULNERABLE", "staggerLength_Vulnerable")):
        duration = int(damage.scalar(field) or 0)
        if duration <= 0 or kind in existing:
            continue
        if (any(loop not in destinations(path) for path in entries.values()) or exit_node not in destinations(loop)
                or not destinations(exit_node).intersection(available)):
            raise SourceError(f"{kind} requires directional stagger entries, a held loop and a release on the actor")
        name = kind.lower()
        group, _ = _object(groups, "subGraph", "idDeclAIPainSubGraph",
                           {"name": quote(name), "painType": quote(kind), "enabled": "true"})
        for motion in ("", "front"):
            node_name = name + ("_moving" if motion else "_stationary")
            _, node = _object(group.ensure("nodes"), "node", "idDeclAIPainNode",
                              {"name": quote(node_name), "enabled": "true", "motionDir": quote(motion),
                               "painFlags": quote("PAINFLAG_IGNORE_TAGS"), "ignoreAnimTranslation": "true",
                               "numDamageDirs": quote("DAMAGE_DIR_FRONT_BACK_LEFT_RIGHT")})
            anims = node.ensure("anims")
            anims.set("num", str(len(entries)))
            for i, (direction, path) in enumerate(entries.items()):
                row = anims.ensure(f"item[{i}]")
                row.set("webNode", quote("decls/animweb/body/" + path))
                row.set("damageDir", quote("DAMAGEDIR_" + direction.upper()))
                row.set("painFlags", quote("PAINFLAG_USE_LOOP_STAGGER"))
                row.set("animIndex", "-1")
                looped[path] = {"enter": path, "loop": loop, "exit": exit_node, "hold_ms": duration}
            group.ensure("links").ensure(node_name)
        added.update(entries.values())
    return added


def stagger(stock, host, actor, folder, motion):
    """Use the donor's health window and play the imported actor's own stagger poses."""
    config = host.find("edit", "aiConstants", "threatManagementDecls")
    behavior_name = unquote(host.scalar("edit", "aiEditable", "behaviors", "decl"))
    damage = stock.merged("aibehavior/" + behavior_name).find("edit", "damageBehaviors")
    graph_name = unquote(damage.scalar("painGraph"))
    donor = stock.tree("aipaingraph/" + graph_name).find("edit", "subGraphs") if graph_name else None
    body_web = web.parse_text((folder / "decls/animweb/body.decl").read_text(encoding="utf-8"))
    available = {f"{group.name}/{node.name}": node for group in body_web.find("subWebs").all("subWeb")
                 for node in group.all("node")}
    cycles = motion.get("pain_selection", {}).get("cycles", {}).get("PAIN_DAZE", [])
    fallback = next((c["enter"] for c in cycles if not c["context_flags"]), None)
    graph_ref = motion.get("pain_graph") or "decls/aipaingraph/body"
    pain_path = folder / (graph_ref + ".decl")
    pain = parse(pain_path.read_text(encoding="utf-8")) if pain_path.exists() else block("")
    groups = pain.ensure("edit").ensure("subGraphs")
    existing = {g.scalar("object", "object", "painType") for g in groups.children}
    looped = {}
    nodes = set() if donor else _source_stagger(groups, available, damage, looped)
    short_poses = {}

    @cache
    def motion_keys(path):
        rows = []
        for tree in available[path].find("blendTrees").all("tree"):
            for alias in tree.find("anims").all("alias"):
                clip = web.unq(alias.value("name"))
                file = (folder / clip).with_suffix(".bmd6anim")
                if not file.is_file():
                    return ()
                blob = parse_container(file.read_bytes())["blob"]
                frames, hz = unpack_from(">HH", blob, 0x10)
                rows.append((sha256(blob).digest(), (frames - 1) * 1000 / hz))
        return tuple(rows)

    for group in donor.children if donor else ():
        kind = group.scalar("object", "object", "painType")
        if kind in existing or unquote(kind) not in ("PAIN_STAGGER", "PAIN_STAGGER_VULNERABLE"):
            continue
        target = group.copy()
        duration = int(damage.scalar("staggerLength_Vulnerable" if unquote(kind) == "PAIN_STAGGER_VULNERABLE"
                                    else "staggerLength") or 0)
        for row in _walk(target):
            node = row.get("webNode")
            if not node or not node.value:
                continue
            path = "/".join(unquote(node.value).split("/")[-2:])
            if path not in available:
                path = fallback
            if not path or path not in available:
                raise SourceError(f"No actor stagger pose for {node.value} in {graph_name}")
            # A source alias can point to the entry of a held stagger instead of a complete reaction.
            if duration and (keys := motion_keys(path)) and max(ms for _, ms in keys) < duration:
                flags = unquote(row.scalar("contextFlags") or '""').split()
                route = _held_stagger(path, flags, cycles, available, motion_keys)
                if route:
                    entry, c = route
                    looped[path] = {"enter": entry, "loop": c["loop"], "exit": c["exit"], "hold_ms": duration}
                    path = entry
                    pain_flags = unquote(row.scalar("painFlags") or '""').split()
                    if "PAINFLAG_USE_LOOP_STAGGER" not in pain_flags:
                        row.set("painFlags", quote(" ".join([*pain_flags, "PAINFLAG_USE_LOOP_STAGGER"])))
                else:
                    short_poses.setdefault(unquote(kind), {})[path] = {
                        "hold_ms": duration, "longest_clip_ms": round(max(ms for _, ms in keys)),
                        "reason": "no compatible source entry and release for the host stagger loop"}
            node.value = quote("decls/animweb/body/" + path)
            nodes.add(path)
        groups.children.append(target)
    _write(folder, graph_ref, pain)
    constants = actor.find("edit", "aiConstants")
    constants.remove("threatManagementDecls")
    supported = {unquote(g.scalar("object", "object", "painType")) for g in groups.children}
    disabled = set(motion.get("pain_selection", {}).get("disabled_pain_types", ())) - supported
    remaps = {"PAIN_STUN": "PAIN_STUN_LOOP"} if "PAIN_STUN" not in supported and "PAIN_STUN_LOOP" in supported else {}
    config, max_needed = _threat_tables(stock, config, disabled, folder, remaps=remaps, supported=supported)
    constants.children.append(config)
    pain_info = actor.find("edit", "actorConstants", "painInfo")
    if pain_info is not None and max_needed > 0:
        bucket = pain_info.scalar("bucketMaxValue")
        if bucket is not None and float(bucket) < max_needed:
            donor_bucket = float(host.scalar("edit", "actorConstants", "painInfo", "bucketMaxValue") or 0)
            pain_info.set("bucketMaxValue", f"{max(max_needed, donor_bucket):.9g}")
    reference = "decls/aibehavior/behavior"
    behavior = parse((folder / (reference + ".decl")).read_text(encoding="utf-8"))
    settings = behavior.get("edit").ensure("damageBehaviors")
    settings.set("painGraph", quote(graph_ref))
    for field in ("staggerLength", "staggerLength_Vulnerable", "canRetaliateFromStagger"):
        if (value := damage.scalar(field)) is not None:
            settings.set(field, value)
    _write(folder, reference, behavior)
    return {"threat_tables": [unquote(row.scalar("decl")) for row in items(config)], "looped_poses": looped,
            "unresolved_short_poses": short_poses,
            "source_poses": sorted(nodes), "vulnerable_ms": int(settings.scalar("staggerLength_Vulnerable") or 0)}


def _list(key, rows):
    return block(key, kv("num", len(rows)), *rows)


def _selector(source, donor_rows):
    eligible = source["eligibility"]
    validation = eligible["validation"]
    airborne = validation.get("validInstigatorStates") == "SYNC_PARTICIPANT_IN_AIR"
    for row in donor_rows:
        edit = row.get("edit")
        filters = (unquote(edit.scalar("syncFilter")) or "").split()
        if ("SYNCFILTER_DEATH_FROM_ABOVE" in filters) != airborne:
            continue
        req = edit.get("playerRequirements")
        if not req or req.scalar("requiredEquipt") or req.scalar("requiredBerserk") == "true":
            continue
        if not any(f.startswith("SYNCFILTER_STAGGER_STATE_") for f in filters):
            continue
        out = block("edit", edit.get("syncInputs").copy(), kv("syncFlags", quote("SYNCFLAG_INIT_PLAYER")))
        words = ["SYNCFILTER_STAGGER_STATE_1", "SYNCFILTER_STAGGER_STATE_2"]
        if airborne:
            words.append("SYNCFILTER_DEATH_FROM_ABOVE")
        out.set("syncFilter", quote(" ".join(words)))
        # Stock excludes the saw and Berserk from ordinary executions.
        required = out.ensure("playerRequirements")
        for key in ("requiredNonEquipt", "requiredNotInUse"):
            if (field := req.get(key)) is not None:
                required.children.append(field.copy())
        if quad := eligible.get("playerRequirements", {}).get("focalScreenQuadrants"):
            required.set("focalScreenQuadrants", quote(quad))
        bounds = out.ensure("validation")
        for key in ("validInstigatorStates", "commonSlideMove"):
            if value := validation.get(key):
                bounds.set(key, quote(value))
        # Aerial takes distinguished by source equipment share the host's DFA aiming window.
        for key in ("yawDeltaMax", "pitchDeltaMax"):
            value = edit.scalar("validation", key) if airborne else validation.get(key)
            if value is not None:
                bounds.set(key, value)
        if "padExtraRoom" in validation:
            bounds.set("padExtraRoom", validation["padExtraRoom"])
        for key in ("minRadiusXY", "maxRadiusXY", "minRadiusZ", "maxRadiusZ"):
            if key in validation:
                bounds.set(key, str(metres_to_units(float(validation[key]))))
            elif airborne and key == "minRadiusZ" and (value := edit.scalar("validation", key)):
                bounds.set(key, value)
        if edit.get("defaultSyncPriority"):
            out.set("defaultSyncPriority", edit.scalar("defaultSyncPriority"))
        stats = [stat.value for stat in items(edit.get("syncStats")) if unquote(stat.value).startswith("STAT_GLORY_KILL")]
        if stats:
            out.children.append(_list("syncStats", [kv(f"item[{i}]", stat) for i, stat in enumerate(stats)]))
        return out
    raise SourceError(f"No native player stagger interaction for {source['interaction']}")


def _tree(index, clip, wrap="WRAP_CLAMP"):
    alias = web.block("alias", children=[web.leaf("name", web.q(clip)), web.leaf("wrap", wrap)])
    return web.block("tree", children=[web.leaf("modelIndex", index), web.leaf("blendEq", '"anim0 * scaledAnimRate"'),
                                       web.block("anims", children=[alias])])


def _state(root, path, trees):
    sub, state = path.split("/", 1)
    states = root.find("states")
    if not states.find("state", state):
        states.children.append(web.block("state", web.q(state)))
    groups = root.find("subWebs")
    group = groups.find("subWeb", sub)
    if not group:
        group = web.block("subWeb", web.q(sub), children=[web.block("props", children=[web.leaf("hub", 0)])])
        groups.children.append(group)
    if group.find("node", state):
        raise SourceError(f"Duplicate sync animation {path}")
    group.children.append(web.block("node", web.q(state), children=[
        web.block("props", children=[web.leaf("delta", "DELTA_DEFAULT")]),
        web.block("blendTrees", children=trees), web.block("edges")]))


def _body_events(body, actor_web, cast, victim):
    from mounts.doom_dark_ages.darkages.sync_contract import _add_actor_node

    clip = victim["target_clip"]
    sub, state = cast["state"].split("/", 1)
    _add_actor_node(actor_web, sub, state, clip, victim.get("wrap", "WRAP_CLAMP"))
    events = body.find("events")
    anim = events.find("anim", clip)
    if anim is None:
        anim = web.block("anim", web.q(clip))
        events.children.append(anim)
    frames = int(cast["duration_frames"])
    player_track = next(t for t in cast["tracks"] if t["role"] == "INSTIGATOR")
    release = next(row["target_frame"] for row in player_track["source_events"]
                   if row.get("target_event") == "ae_releasePlayerFromSync")
    # The host credits the player while the sync still owns the victim.
    kill = min(cast["host_kill_frame"], release - 1)
    if kill < 0:
        raise SourceError(f"No credited kill frame before player release in {cast['state']}")
    cast["credited_kill_frame"] = kill
    actions = [("ae_kill", kill, [web.leaf("damage", web.q(KILL_DAMAGE))])]
    if cast.get("host_hide_frame") is not None:
        actions.append(("ae_hideRenderModel", cast["host_hide_frame"], []))
    for name, source_frame, parms in actions:
        frame = min(max(0, frames - 2), max(0, math.floor(source_frame + .5)))
        existing = anim.find("event", name)
        if existing:
            if int(existing.value("frame")) != frame:
                raise SourceError(f"Conflicting {name} frames on {clip}")
            continue
        row = 1 + max((int(e.value("row", "-1")) for e in anim.all("event")), default=-1)
        anim.children.append(web.block("event", web.q(name), children=[web.leaf("frame", frame),
                            web.leaf("row", row), web.leaf("locked", 0), *parms]))


def _victim_visuals(folder, actor_web, cast, victim):
    from mounts.doom_dark_ages.darkages.sync_contract import _add_actor_node
    models = actor_web.find("props").find("modelInfos").children
    sub, state = cast["state"].split("/", 1)
    for role in victim.get("visual_roles", ()):
        model, clip = role["model"], role["clip"]
        index, = [i for i, row in enumerate(models) if web.unq(row.key) == model]
        _add_actor_node(actor_web, sub, state, clip, victim.get("wrap", "WRAP_CLAMP"), index)
        path = folder / (model + ".decl")
        decl = web.parse_text(path.read_text(encoding="utf-8"))
        if not any(a.value("name") == web.q(clip) for a in decl.find("aliases").all("alias")):
            decl.find("aliases").children.append(web.block("alias", children=[
                web.leaf("name", web.q(clip)), web.leaf("anim", web.q(clip))]))
        if cast.get("host_hide_frame") is not None:
            events = decl.find("events")
            anim = events.find("anim", clip)
            if anim is None:
                anim = web.block("anim", web.q(clip))
                events.children.append(anim)
            hide = anim.find("event", "ae_hideRenderModel")
            frame = max(0, min(cast["duration_frames"] - 2, cast["host_hide_frame"]))
            if hide and int(hide.value("frame")) != frame:
                raise SourceError(f"Conflicting visibility frames for {model}/{clip}")
            if not hide:
                lane = 1 + max((int(e.value("row", "-1")) for e in anim.all("event")), default=-1)
                anim.children.append(web.block("event", web.q("ae_hideRenderModel"), children=[
                    web.leaf("frame", frame), web.leaf("row", lane), web.leaf("locked", 0)]))
        path.write_text(web.write(decl), encoding="utf-8")


def _helper_actions(member, track):
    source = track["participant"]
    supported = {
        "spawnAction": {"SPAWN_IF_NOT_REFERENCED", "SPAWN_IF_HAS_ANIMATION", "SPAWN_ALWAYS", "SPAWN_NEVER"},
        "showAction": {"SHOW_ALWAYS", "SHOW_DEFERRED", "SHOW_WITH_ANIM"},
        "attachAction": {"ATTACH_NO_BIND", "ATTACH_BIND", "ATTACH_SIMULATE_BIND"},
        "finishAction": {"FINISHACTION_LEAVE", "FINISHACTION_DELETE", "FINISHACTION_UNBIND", "FINISHACTION_UNBIND_AND_HIDE"},
        "clearWhenFinished": {"true", "false"},
    }
    for key, choices in supported.items():
        if key not in source:
            member.remove(key)
            continue
        value = source[key]
        if value not in choices:
            raise SourceError(f"Unconverted helper {key} {value} for {track['entity']}")
        member.set(key, value if key == "clearWhenFinished" else quote(value))


def _cast(folder, reference, casts, body, actor_web, observer_template):
    infos = web.block("modelInfos")
    root = web.block(children=[web.block("props", children=[infos]), web.block("layers"),
                              web.block("states"), web.block("subWebs")])
    indexes = {}
    def index(model, tag):
        pair = model, tag
        if pair not in indexes:
            indexes[pair] = len(indexes)
            infos.children.append(web.leaf(web.q(model), web.q(tag)))
        return indexes[pair]

    first = casts[0]["tracks"]
    conductor = next(t["target_model"] for t in first if t["role"] == "CONDUCTOR")
    instigator = next(t for t in first if t["role"] == "INSTIGATOR")
    victim = next(t for t in first if t["role"] == "TARGET")
    parts = [player(instigator["attach_joint"]), target("entities/actor", victim["attach_joint"])]
    observer_roles = {unquote(part.scalar("type")) or "INSTIGATOR": part
                      for part in reversed(items(observer_template)) if part}
    observer_parts, observer_render_parts = [], []
    observer_members = set()
    observer_set = "thirdPerson"
    def observer_track(track):
        role = track["role"]
        if role == "CONDUCTOR":
            return observer_set
        native = observer_roles[role]
        tag = unquote(native.scalar("animSetName")) + track.get("anim_set", "")
        entity = {"INSTIGATOR": unquote(native.scalar("entityDef")), "TARGET": "entities/actor"}.get(
            role, track.get("target_entity"))
        if (entity, tag) not in observer_members:
            member = native.copy()
            if role == "HELPER":
                _helper_actions(member, track)
            group = observer_render_parts if track.get("render_companion") else observer_parts
            member.key = f"item[{len(group)}]"
            member.set("entityDef", quote(entity))
            member.set("attachJointName", quote(track["attach_joint"]))
            member.set("animSetName", quote(tag))
            group.append(member)
            observer_members.add((entity, tag))
        return tag

    helpers, render_members = {}, []
    null_trees = [_tree(index(conductor, ""), "_default.md6anim"),
                  _tree(index(conductor, observer_set), "_default.md6anim")]
    _state(root, "null/null", null_trees)
    for cast in casts:
        trees = []
        tracks = list(cast["tracks"])
        tracks.extend({**track, **part, "render_companion": True} for track in cast["tracks"]
                      for part in track.get("render_parts", ()))
        for track in tracks:
            model, clip = track["target_model"], track["target_clip"]
            tag = track.get("anim_set", "")
            if track["role"] == "HELPER":
                entity = track["target_entity"]
                key = entity, tag
                member = (track["attach_joint"], model, track["participant"])
                if key in helpers and helpers[key] != member:
                    raise SourceError(f"Conflicting sync helper attachment for {entity}")
                if key not in helpers:
                    group = render_members if track.get("render_companion") else parts
                    part = helper(f"item[{len(group)}]", entity, {"attachJointName": track["attach_joint"]})
                    _helper_actions(part, track)
                    if tag:
                        part.set("animSetName", quote(tag))
                    group.append(part)
                    helpers[key] = member
            trees.append(_tree(index(model, tag), clip, track.get("wrap", "WRAP_CLAMP")))
        for track in sorted(tracks, key=lambda t: ("INSTIGATOR", "TARGET", "CONDUCTOR", "HELPER").index(t["role"])):
            observer = track.get("observer", track)
            if track["role"] == "INSTIGATOR" and observer is track:
                raise SourceError(f"Missing observer player clip on {cast['state']}")
            tag = observer_track(track)
            trees.append(_tree(index(observer["target_model"], tag), observer["target_clip"], track.get("wrap", "WRAP_CLAMP")))
        _state(root, cast["state"], trees)
        victim = next(t for t in cast["tracks"] if t["role"] == "TARGET")
        _body_events(body, actor_web, cast, victim)
        if victim.get("visual_roles"):
            _victim_visuals(folder, actor_web, cast, victim)
        cast["actor_node"] = cast["state"]
    # Source events address their participants by index.
    for primary, companions in ((parts, render_members), (observer_parts, observer_render_parts)):
        for part in companions:
            part.key = f"item[{len(primary)}]"
            primary.append(part)
    web_ref = "decls/animweb/" + reference
    path = folder / (web_ref + ".decl")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(web.write(root), encoding="utf-8")
    edit = block("edit", block("renderModelInfo", kv("model", quote(conductor))),
                 kv("syncAnim", quote(web_ref + "/null/null")), kv("animWeb", quote(web_ref)),
                 _list("participants", parts), _list("thirdPersonParticipants", observer_parts),
                 kv("firstPersonModelOverride", quote(conductor)), kv("thirdPersonSyncEntityAnimSetName", quote(observer_set)),
                 kv("thirdPersonFallbackAnim", quote(web_ref + "/" + casts[0]["state"])))
    entity_ref = "entities/" + reference
    _write(folder, entity_ref, block("", kv("class", quote("idSyncEntity")), block("editorVars",
           kv("placeable", "false"), eq=False), edit))
    return entity_ref


def bind(stock, host, actor, folder, executions):
    """Group identical host input conditions so every matching source take is playable."""
    native = host.find("edit", "aiConstants", "syncMelee", "syncGroups")
    donors = [stock.merged("syncinteractions/" + unquote(ref.value))
              for group in items(native) for ref in items(group.get("syncInteractions")) if ref]
    body_path, web_path = folder / "meshes/body.md6.decl", folder / "decls/animweb/body.decl"
    body = web.parse_text(body_path.read_text(encoding="utf-8"))
    actor_web = web.parse_text(web_path.read_text(encoding="utf-8"))
    selectors, casts = {}, {}
    bindings = None
    for row in executions:
        if len(row["casts"]) != 1:
            raise SourceError(f"Expected one cast for {row['interaction']}")
        cast = row["casts"][0]
        roles = {t["role"]: t for t in cast["tracks"] if t["role"] != "HELPER"}
        pair = (roles["CONDUCTOR"]["target_model"], roles["INSTIGATOR"]["attach_joint"], roles["TARGET"]["attach_joint"])
        if bindings is not None and pair != bindings:
            raise SourceError(f"Conflicting forward conductor or participant anchors on {cast['entity']}")
        bindings = pair
        if cast["state"] in casts and casts[cast["state"]]["tracks"] != cast["tracks"]:
            raise SourceError(f"Conflicting actor execution state {cast['state']}")
        casts[cast["state"]] = cast
        edit = _selector(row, donors)
        group = selectors.setdefault(write(edit), (edit, []))[1]
        if cast["state"] not in group:
            group.append(cast["state"])
    donor_casts = items(host.find("edit", "aiConstants", "syncMelee", "syncMeleeEntityDefs"))
    observer = next((model for ref in donor_casts if ref and (model := stock.merged(
        "entitydef/" + unquote(ref.value)).find("edit", "thirdPersonParticipants"))), None)
    if not observer:
        raise SourceError("The SnapMap donor has no third-person execution cast")
    entities = [_cast(folder, "sync/cast0", list(casts.values()), body, actor_web, observer)] if casts else []
    refs = []
    for edit, states in selectors.values():
        rows = []
        for i, path in enumerate(states):
            sub, state = path.split("/", 1)
            rows.append(block(f"item[{i}]", kv("subwebName", quote(sub)), kv("stateName", quote(state))))
        edit.ensure("animations").children.append(_list("anims", rows))
        ref = "decls/syncinteractions/execute_" + str(len(refs))
        _write(folder, ref, block("", edit))
        refs.append(ref)
    if not entities:
        raise SourceError("Execution registration needs a cast")
    for path, tree in ((body_path, body), (web_path, actor_web)):
        path.write_text(web.write(tree), encoding="utf-8")
    return {"casts": entities, "interactions": refs, "states": len(casts)}


def register(actor, entities, refs, *, host=None):
    registration = sync_block(entities, refs)
    sync = actor.find("edit", "aiConstants").ensure("syncMelee")
    donor = host.find("edit","aiConstants","syncMelee") if host else None
    if donor:
        for key in ("alwaysAllowChainsawGloryKill","alwaysAllowChainsawGloryKillWithCVar",
                    "msAfterAttackBeforeCanSync","randomizeSlideMoveOrder","aimAssistDef"):
            field = donor.get(key)
            if field is not None and sync.get(key) is None:
                sync.children.append(field.copy())
    for field in registration.children:
        sync.remove(field.key)
        sync.children.append(field)
