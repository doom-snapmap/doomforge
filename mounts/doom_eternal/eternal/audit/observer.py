"""Check a ported observer performance using its source cast and actual engine requests."""

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.decl.inherit import effective_items, resolved
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.modfolder.authoring import EngineView
from mounts.sdk.doom2016.modfolder.names import NameMap
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq
from mounts.doom_eternal.eternal.rules.sync.plan import web_nodes
from mounts.doom_eternal.eternal.rules.model.observer_rig import DEST
from mounts.doom_eternal.eternal.rules.sync.observer import PLAYER, PLAYER_SOURCE, PLAYER_GAME, TARGET, SYNC
from mounts.doom_eternal.eternal.rules.sync.observer import HELPER, SAW_SOURCE, SAW_GAME, SAW_DEST


def role_tracks(text):
    info = [(unq(r.head[0]), unq(r.head[1]) if len(r.head) > 1 else "")
            for r in parse_text(text).find("props").find("modelInfos").children]
    return {name: {(info[t.model_index][1], info[t.model_index][0]): t.clip.lower()
                   for t in node.trees if t.clip and t.clip.lower() not in {"_default", "_default.md6anim"}}
            for name, node in web_nodes(text)[1].items()}


def assess(src, actor, mod, expected):
    view = EngineView(mod)
    names = NameMap(view.salt)
    source = lambda t, n: src.text(t, n) if src.has(t, n) else None
    def source_tree(kind, name):
        text = source(kind, name)
        return parse(text) if text else None

    def emitted(kind, name):
        if not name or not name.startswith(names.prefix):
            return None
        text = view.text(names.decl_path(kind, name))
        return parse(text) if text else None

    ent = resolved(source_tree, "entitydef", actor)
    defs = effective_items(ent.find("edit", "aiConstants", "syncMelee", "syncMeleeEntityDefs"))
    paths = {k["node"] for k in expected["kills"]}
    needed = {}
    owners = {}
    issues = []
    cast_signatures = {}
    for row in defs:
        controller = resolved(source_tree, "entitydef", unquote(row.value))
        if controller is None:
            continue
        edit = controller.get("edit")
        source_cast = effective_items(edit.get("thirdPersonParticipants"))
        if not any(unquote(m.scalar("entityDef") or "") == actor and
                   unquote(m.scalar("type") or "") == "TARGET" for m in source_cast):
            continue
        web = source("animweb", unquote(edit.scalar("animWeb") or ""))
        if not web:
            return 0, ["source observer web unavailable"]
        tracks_by_node = {n: tracks for n, tracks in role_tracks(web).items() if n in paths
                          and any(role == PLAYER for role, _ in tracks)}
        if not tracks_by_node:
            continue
        controller_name = unquote(row.value)
        conductor = unquote(edit.scalar("renderModelInfo", "model") or "")
        old = cast_signatures.setdefault(SYNC, (conductor, controller_name))
        if old[0] != conductor:
            issues.append(f"{SYNC}: source cast differs between {old[1]} and {controller_name}")
        for role, decl in ((PLAYER, "player"), (TARGET, actor)):
            for member in source_cast:
                if unquote(member.scalar("entityDef") or "") != decl or unquote(member.scalar("animSetName") or "") != role:
                    continue
                signature = tuple(member.scalar(k) for k in ("attachJointName", "spawnAction", "showAction",
                                  "attachAction", "finishAction", "clearWhenFinished", "type"))
                old = cast_signatures.setdefault(role, (signature, controller_name))
                if old[0] != signature:
                    issues.append(f"{role}: source cast differs between {old[1]} and {controller_name}")
        for node, tracks in tracks_by_node.items():
            requested = {m for role, m in tracks if role == PLAYER}
            if requested != {PLAYER_SOURCE}:
                issues.append(f"{controller_name} {node}: unsupported authored observer player models {sorted(requested)}")
            roles = {role: tracks.get((role, model)) for role, model in
                     ((PLAYER, PLAYER_SOURCE), (TARGET, unquote(ent.scalar("edit", "renderModelInfo", "model"))),
                      (SYNC, unquote(edit.scalar("renderModelInfo", "model"))))}
            if (HELPER, SAW_SOURCE) in tracks:
                roles[HELPER] = tracks[HELPER, SAW_SOURCE]
            if node in needed and roles != needed[node]:
                issues.append(f"{node}: conflicting source tracks in {owners[node]} and {controller_name}")
            else:
                needed[node] = roles
                owners.setdefault(node, controller_name)
    if not needed:
        return 0, issues
    ctrl = resolved(emitted, "entitydef", expected["sync_entity"])
    edit = ctrl.get("edit") if ctrl else None
    if not edit:
        return len(needed), issues + ["missing emitted controller"]
    cast = effective_items(edit.get("thirdPersonParticipants"))
    def has(role, entity, key, value):
        return any(unquote(m.scalar("animSetName") or "") == role and unquote(m.scalar("entityDef") or "") == entity
                   and unquote(m.scalar(key) or "") == value for m in cast)
    if not has(PLAYER, "player/mp", "spawnAction", "SPAWN_NEVER"):
        issues.append("missing multiplayer player cast")
    if not has(TARGET, expected["entity_def"], "type", "TARGET"):
        issues.append("missing actor's target cast")
    if any(HELPER in rs for rs in needed.values()) and not has(HELPER, "gore/player/mp_chainsaw", "type", "HELPER"):
        issues.append("missing multiplayer chainsaw cast")
    if unquote(edit.scalar("thirdPersonSyncEntityAnimSetName") or "") != SYNC:
        issues.append("missing conductor animation set")
    web = view.text(names.decl_path("animweb", unquote(edit.scalar("animWeb") or "")))
    target = resolved(emitted, "entitydef", expected["entity_def"])
    if not web or not target:
        return len(needed), issues + ["missing emitted web or actor"]
    target_model = unquote(target.scalar("edit", "renderModelInfo", "model") or "")
    conductor_model = unquote(edit.scalar("renderModelInfo", "model") or "")
    model = view.text(names.decl_path("md6def", conductor_model))
    events = parse_text(model).find("events") if model else None
    actual = role_tracks(web)
    for n, src_clips in needed.items():
        models = {PLAYER: PLAYER_GAME, TARGET: target_model, SYNC: conductor_model, HELPER: SAW_GAME}
        for role in src_clips:
            mdl = models[role]
            wanted = src_clips[role]
            got = actual.get(n, {}).get((role, mdl))
            if not wanted or got != names.salted(wanted).lower():
                issues.append(f"{n}: missing source {role} track on {mdl}")
                continue
            path = view.path(names.anim_path(wanted))
            if not path:
                issues.append(f"{n}: missing cooked {role} clip")
            elif role == PLAYER:
                data = parse_container(path.read_bytes())
                if data["skel"].decode() != DEST or int.from_bytes(data["blob"][0x92:0x94], "big") != 39673:
                    issues.append(f"{n}: player clip does not fit the multiplayer skeleton")
            elif role == HELPER:
                if parse_container(path.read_bytes())["skel"].decode() != SAW_DEST:
                    issues.append(f"{n}: helper clip does not fit the multiplayer chainsaw")
            elif role == SYNC:
                event = events.find("anim", got) if events else None
                if not event or not event.find("event", "ae_syncEnd"):
                    issues.append(f"{n}: observer conductor has no end")
    return len(needed), issues
