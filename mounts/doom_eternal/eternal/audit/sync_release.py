"""Compare the release and end on the native participants selected for each of an actor's sync performances."""
from functools import cache

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.decl.inherit import effective_items, resolved
from mounts.doom_eternal.eternal.audit.events import parse_events
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq
from mounts.doom_eternal.eternal.rules.sync.observer import PLAYER_GAME
from mounts.doom_eternal.eternal.rules.sync.plan import GAME_MODELS, web_nodes
from mounts.doom_eternal.eternal.rules.sync.web import RELEASE, SYNC_END


def assess(decls, actor, sync):
    prefix = actor.split("/", 2)
    namespace = "/".join(prefix[:2]) + "/" if len(prefix) == 3 and prefix[0] == "mods" else ""

    def text(kind, name):
        return decls.get((kind, name.removeprefix(namespace)), "")

    @cache
    def entity(kind, name):
        if not name.startswith(namespace):
            return None
        data = text(kind, name)
        return parse(data) if data else None

    @cache
    def events(model):
        return parse_events(text("md6def", model))

    def frames(model, clip, event):
        return [r["frame"] for r in events(model).get(clip, ()) if r["name"] == event and not r["disabled"]]

    owner = resolved(entity, "entitydef", actor)
    if owner is None:
        return 0, [f"missing sync owner {actor}"]
    refs = {unquote(row.value) for row in effective_items(owner.find("edit", "aiConstants", "syncMelee", "syncMeleeEntityDefs"))}
    kills = sync.get("kills", ())
    playable = {kill["node"] for kill in kills}
    expected = {kill["node"] for kill in kills if kill.get("player_release_frame") is not None}
    released = set()
    issues, checked = [], 0
    if selected := sync.get("sync_entity"):
        if selected not in refs:
            return 0, [f"{actor} does not select {selected}"]
        refs = {selected}
    if not playable:
        return 0, []
    for ref in sorted(refs):
        controller = resolved(entity, "entitydef", ref)
        edit = controller.get("edit") if controller else None
        if not edit:
            issues.append(f"missing sync controller {ref}")
            continue
        web = unquote(edit.scalar("animWeb") or "")
        source = text("animweb", web)
        model = unquote(edit.scalar("renderModelInfo", "model") or "")
        if not source or not text("md6def", model):
            issues.append(f"{ref}: missing sync web {web} or conductor model {model}")
            continue
        props = parse_text(source).find("props")
        infos = props.find("modelInfos") if props else None
        if infos is None:
            issues.append(f"{web}: missing modelInfos")
            continue
        sets = [unq(item.head[1]) if len(item.head) > 1 else "" for item in infos.children]
        _, nodes = web_nodes(source)
        for cast, field, player, player_models, event_model in (
            ("participants", "syncEntityAnimSetName", "player", set(GAME_MODELS.values()), sync.get("carrier")),
            ("thirdPersonParticipants", "thirdPersonSyncEntityAnimSetName", "player/mp", {PLAYER_GAME}, None),
        ):
            conductor_set = unquote(edit.scalar(field) or "")
            player_sets = {unquote(row.scalar("animSetName") or "") for row in effective_items(edit.get(cast))
                           if unquote(row.scalar("entityDef") or "") == player}
            if not player_sets:
                continue
            for path, node in nodes.items():
                if path not in playable:
                    continue
                tracks = [(tr, sets[tr.model_index]) for tr in node.trees if 0 <= tr.model_index < len(sets) and
                          tr.clip and tr.clip.lower() not in ("_default", "_default.md6anim")]
                bodies = [tr for tr, aset in tracks if tr.model in player_models and aset in player_sets]
                if not bodies:
                    continue
                conductors = [frames(model, tr.clip, SYNC_END) for tr, aset in tracks
                              if tr.model == model and aset == conductor_set]
                releases = [min(row) for tr in bodies if (row := frames(event_model or tr.model, tr.clip, RELEASE))]
                if not releases and cast == "participants":
                    continue
                if cast == "participants":
                    released.add(path)
                checked += 1
                where = f"{ref} {cast} {path}"
                if not conductors or not all(conductors):
                    issues.append(f"{where}: no conductor end")
                elif releases:
                    end = min(min(times) for times in conductors)
                    if max(releases) >= end:
                        issues.append(f"{where} release {max(releases):g} end {end:g}")
    issues.extend(f"{actor} {path}: expected player release missing" for path in sorted(expected - released))
    return checked, issues
