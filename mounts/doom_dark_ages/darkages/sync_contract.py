"""Read each participant of an execution and expose available victim motions on the actor."""

from functools import lru_cache

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages.extract import actor_inheritance
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit, items, value
from mounts.sdk.doom2016.anim.decltree import block, leaf, parse_text, q, unq, write


def read_casts(catalog, source, executions):
    if not executions:
        return
    by_state = {}
    for row in executions:
        for state in row["animation_states"]:
            by_state.setdefault((state["subwebName"], state["stateName"]), []).append(row)
        row["casts"] = []
    @lru_cache(maxsize=None)
    def entity(name):
        return actor_edit(catalog, actor_inheritance(catalog, name)[0])

    missing = {}
    for item in items(source.find("aiConstants", "syncMelee", "syncMeleeEntityDefs")):
        if not item or not item.value:
            continue
        cast_name = unquote(item.value)
        cast = entity(cast_name)
        web_name = unquote(cast.scalar("animWeb"))
        if not web_name:
            continue
        source_web = parse_text(catalog.body(catalog.find("animweb", web_name)).decode("utf-8-sig"))
        models = source_web.find("props").find("modelInfos").children
        roles = {(unquote(cast.scalar("renderModelInfo", "model")), ""): ("CONDUCTOR", cast_name, "", None)}
        for part in items(cast.get("participants")):
            if not part:
                continue
            name = unquote(part.scalar("entityDef"))
            if not name:
                continue
            role = unquote(part.scalar("type")) or (
                "HELPER" if unquote(part.scalar("spawnAction")) in ("SPAWN_IF_HAS_ANIMATION", "SPAWN_ALWAYS")
                else "INSTIGATOR")
            model = entity(name)
            if role == "INSTIGATOR" and (view_body := unquote(model.scalar("thirdPersonBodyDefault"))):
                model = entity(view_body)
            roles[(unquote(model.scalar("renderModelInfo", "model")), unquote(part.scalar("animSetName")) or "")] = (
                role, name, unquote(part.scalar("attachJointName")) or "", part)
        for (sub, state), records in by_state.items():
            source_sub = source_web.find("subWebs").find("subWeb", sub)
            node = source_sub.find("node", state) if source_sub else None
            if not node:
                continue
            tracks = []
            for tree in node.find("blendTrees").all("tree"):
                model_info = models[int(tree.value("modelIndex"))]
                model, anim_set = unq(model_info.key), model_info.name or ""
                role, participant, joint, part = roles.get((model, anim_set), ("UNRESOLVED", None, "", None))
                for alias in tree.find("anims").all("alias"):
                    clip = unq(alias.value("name"))
                    if clip != "_default.md6anim":
                        track = {"role": role, "entity": participant, "model": model, "clip": clip,
                                 "anim_set": anim_set, "attach_joint": joint,
                                 "mounted": catalog.find("anim", clip) is not None,
                                 "wrap": alias.value("wrap", "WRAP_CLAMP")}
                        if role == "HELPER":
                            track["participant"] = value(part)
                        if not track["mounted"]:
                            missing.setdefault(clip.casefold(), []).append(track)
                        tracks.append(track)
            for row in records:
                row["casts"].append({"entity": cast_name, "web": web_name, "state": f"{sub}/{state}",
                                     "tracks": tracks, "actor_node": None,
                                     "third_person_participants": len(items(cast.get("thirdPersonParticipants")))})
    if missing:
        for name in catalog.level_assets("anim", missing):
            for track in missing[name]:
                track["mounted"] = True

def bind_victim_tracks(source, executions, folder, motion):
    if not folder or not motion or not executions:
        return
    output = folder / "decls/animweb/body.decl"
    web = parse_text(output.read_text(encoding="utf-8"))
    body = unquote(source.scalar("renderModelInfo", "model"))
    clips = motion.get("clips", {})
    added = False
    for row in executions:
        for cast in row["casts"]:
            companions = [p for p in motion.get("render_parts", ()) if p["model"] != "meshes/body.md6"]
            if companions:
                cast["actor_render_models"] = [p["model"] for p in companions]
            matches = [r for r in cast["tracks"] if r["role"] == "TARGET" and r["model"] == body]
            if len(matches) == 1 and (target := clips.get(matches[0]["clip"])):
                victim = matches[0]
                sub, state = cast["state"].split("/", 1)
                _add_actor_node(web, sub, state, target, victim["wrap"])
                victim["target_clip"] = target
                if companions:
                    victim["visual_roles"] = [{"model": p["model"], "clip": p["clips"][victim["clip"]]}
                                              for p in companions]
                cast["actor_node"] = cast["state"]
                added = True
    if added:
        output.write_text(write(web), encoding="utf-8")


def _add_actor_node(web, sub, state, target, wrap, model_index=0):
    states, subwebs = web.find("states"), web.find("subWebs")
    if not states.find("state", state):
        states.children.append(block("state", q(state)))
    group = subwebs.find("subWeb", sub)
    if not group:
        group = block("subWeb", q(sub), children=[block("props", children=[leaf("hub", "0")])])
        subwebs.children.append(group)
    existing = group.find("node", state)
    if existing:
        trees = [t for t in existing.find("blendTrees").all("tree") if int(t.value("modelIndex", "0")) == model_index]
        if trees and (len(trees) != 1 or trees[0].find("anims").find("alias").value("name") != q(target)):
            raise ValueError(f"Conflicting execution track on actor node {sub}/{state}")
        if trees:
            return
    alias = block("alias", children=[leaf("name", q(target)), leaf("wrap", wrap)])
    tree = block("tree", children=[leaf("modelIndex", str(model_index)), leaf("blendEq", q("anim0")),
                                   block("anims", children=[alias])])
    if existing:
        existing.find("blendTrees").children.append(tree)
        return
    group.children.append(block("node", q(state), children=[block("props", children=[leaf("delta", "DELTA_DEFAULT")]),
                          block("blendTrees", children=[tree]), block("edges")]))
