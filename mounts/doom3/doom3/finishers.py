"""Fit native 2016 co-op finishers to actors without id Tech 6 sync clips.

Keep the player's performance, camera, saw, independent observer track and
lethal event on their original clocks. The victim plays its own reaction
retimed to that clock. Never spawn the donor's cut body or name its wounds.
"""
from copy import deepcopy

from mounts.sdk.core.decl.decltext import quote, unquote, walk, write
from mounts.sdk.doom2016.anim import anim_tracks, decltree as web
from mounts.sdk.doom2016.decls import sync
from mounts.sdk.doom2016.decls.build import block, kv
from mounts.sdk.doom2016.model import skeleton_edit
from mounts.sdk.doom2016.snapmap.stock import items
from mounts.sdk.doom2016.weapon import view

CAST = "zion/syncmelee/zombie_coop"
# The stock co-op price list uses behavior monsterType, scaled by remaining
# health. Avoid BARON and HELLKNIGHT, which require the Hellknight component,
# REVENANT, whose spawn reads two extra entries (13954591 VK 0x4268e1),
# and MANCUBUS, which asks the gore graph for left_gun and right_gun.
FUEL_CLASSES = {
    1: "AI_MONSTER_GENERIC",
    3: "AI_MONSTER_CACODEMON",
    10: "AI_MONSTER_CYBERDEMON",
}
PERFORMANCES = {
    ("killedByPlayer", "kill_front_chest"): "syncdeath/playervsai/zombie/front_chest",
    ("killedByPlayer_chainsaw", "cut_down_head"): "syncdeath/playervsai/zombie/chainsaw/front_chest_coop",
}


def _reaction(clip, samples, skeleton, name):
    frames = len(anim_tracks.sample(clip))
    times = [round(i * (len(samples)-1) / (frames-1)) for i in range(frames)]
    rot, pos = [{joint: [samples[i][kind][joint] for i in times] for joint in samples[0][kind]}
                for kind in (0, 1)]
    shell = anim_tracks.retarget(clip, {}, name.encode(), skeleton_edit._parse(skeleton)["crc"])
    data = anim_tracks.rebuild(shell, rot, pos)
    return data[:8] + skeleton[4:8] + data[12:]


def _events(actor, source, path, replacement, ragdoll):
    donor = source.find("events").find("anim", path)
    safe = {"ae_kill", "ae_sound", "ae_soundWeapon", "ae_syncEnd", "ae_unbind", "ae_setControllerShake"}
    if ragdoll:
        safe.update(("ae_aFBeginSync", "ae_aFStart"))
    rows = [e for e in donor.all("event") if e.name in safe]
    if sum(e.name == "ae_kill" for e in rows) != 1:
        raise ValueError(f"Missing unique lethal frame for {path}")
    actor.find("events").children.append(web.block("anim", web.q(replacement), children=rows))
    actor.find("aliases").children.append(web.block("alias", children=[
        web.leaf("name", web.q(replacement)), web.block("flags"), web.leaf("anim", web.q(replacement))]))


def _actor_node(body, sub, name, tree):
    body.find("states").children.append(web.block("state", web.q(name)))
    tree = deepcopy(tree)
    tree.find("modelIndex").head[1] = "0"
    tree.find("blendEq").head[1] = web.q("anim0")
    body.find("subWebs").children.append(web.block("subWeb", web.q(sub), children=[
        web.block("props", children=[web.leaf("hub", 0)]),
        web.block("node", web.q(name), children=[web.block("props", children=[
            web.leaf("delta", "DELTA_DEFAULT")]), web.block("blendTrees", children=[tree]),
            web.block("edges")])]))


def _sync_tags(target):
    """idSyncAttack_TraceValidation::ScheduleCommonValidation requires sync_* tags in prop _info."""
    info = target.find("props").find("prop", "_info")
    existing = {c.name for c in info.all("tag")}
    for name, trans in (
        ("sync_front", "( 50 0 0 )"),
        ("sync_back", "( -50 0 0 )"),
        ("sync_left", "( 0 50 0 )"),
        ("sync_right", "( 0 -50 0 )"),
    ):
        if name not in existing:
            info.children.append(web.block("tag", web.q(name), children=[
                web.leaf("trans", trans),
                web.leaf("rot", "( 0 0 0 1 )"),
                web.leaf("parent", web.q("origin")),
            ]))


def targeting(stock, folder, actor):
    """The player's sync query needs explicit melee points on the target.

    ai/default only supplies aim assist. All of our MD6s expose these two
    tags, even when the source skeleton has no separate head joint.
    """
    path = "decls/targeting/doom3_expansion"
    if not (folder / (path + ".decl")).exists():
        target = stock.merged("targeting/characters/zombie").get("edit").copy()
        # Names belong to the actor. This declaration is shared by every rig.
        target.remove("targetDisplayName")
        body = target.find("targetPoints", "item[0]").copy()
        head = body.copy()
        head.key = "item[1]"
        head.set("tagName", quote("aimassist_head"))
        head.set("targetType", quote("AIM_TARGET_TYPE_SYNC_MELEE"))
        target.get("targetPoints").children = [kv("num", 2), body, head]
        view.write(folder, path + ".decl", write(block("", target)).encode())
    actor.set("targetingDecl", quote(path))


def blood(stock, folder, actor):
    """Supply co-op gore metadata without references to stock wound meshes."""
    path = "decls/goregraph/doom3_expansion"
    if not (folder / (path + ".decl")).exists():
        graph = stock.tree("goregraph/ai/zombie_scientist").copy()
        obj = graph.find("edit", "object")
        obj.remove("genericFullBodyGibNames")
        graph.find("edit", "subGraphs").children = []
        view.write(folder, path + ".decl", write(graph).encode())
    actor.ensure("goreComponent").set("goreGraph", quote(path))


def stagger(stock, folder, slug, behavior):
    """Bind both native stagger states to the imported actor's pain node."""
    graph = stock.tree("aipaingraph/baron").copy()
    groups = graph.find("edit", "subGraphs")
    groups.children = [g for g in groups.children if unquote(g.scalar("object", "object", "painType"))
                       in ("PAIN_STAGGER", "PAIN_STAGGER_VULNERABLE")]
    for _, field in walk(groups):
        if field.key == "webNode":
            field.value = quote(f"decls/animweb/{slug}/falter/pain")
    path = f"decls/aipaingraph/{slug}"
    view.write(folder, path + ".decl", write(graph).encode())
    behavior.ensure("damageBehaviors").set("painGraph", quote(path))


def install(stock, folder, slug, actor, reaction, skeleton_name, ragdoll):
    """Return declaration dependencies for the actor's script entry."""
    blood(stock, folder, actor)
    targeting(stock, folder, actor)
    cast = stock.merged("entitydef/" + CAST).get("edit").copy()
    source = unquote(cast.scalar("animWeb"))
    root = web.parse_text(stock.text("animweb/" + source))
    donor = unquote(stock.merged("entitydef/ai/zombie/scientist_coop").scalar("edit", "renderModelInfo", "model"))
    model = web.parse_text(stock.text("md6def/" + donor))
    actor_model = f"meshes/{slug}/body.md6"
    entity = f"entities/{slug}"
    anim_web = f"decls/animweb/{slug}"
    sync_web = f"decls/animweb/sync/{slug}"
    sync_entity = f"entities/sync/{slug}"
    target = web.parse_text((folder / (actor_model+".decl")).read_text())
    _sync_tags(target)
    body = web.parse_text((folder / (anim_web+".decl")).read_text())
    skeleton = (folder / f"meshes/{slug}/body.bmd6skl").read_bytes()
    samples = anim_tracks.sample((folder / reaction.replace(".md6anim", ".bmd6anim")).read_bytes())
    states = set(PERFORMANCES) | {("null", "null")}
    table = root.find("states")
    table.children = [r for r in table.children if r.name in {name for _, name in states}]
    groups = root.find("subWebs")
    groups.children = [g for g in groups.children if g.name in {sub for sub, _ in states}]
    models = root.find("props").find("modelInfos")
    used = []
    for group in groups.children:
        group.children = [n for n in group.children if n.key != "node" or (group.name, n.name) in states]
        for node in group.all("node"):
            trees = node.find("blendTrees")
            keep = []
            for tree in trees.all("tree"):
                index = int(tree.value("modelIndex"))
                slot = models.children[index]
                src = web.unq(slot.key)
                if src == donor:
                    alias = tree.find("anims").find("alias")
                    path = web.unq(alias.value("name"))
                    camera = "observer" if slot.name else "player"
                    stem = f"animations/{slug}/sync_{node.name}_{camera}"
                    data = _reaction(stock.index.read(path), samples, skeleton, skeleton_name)
                    view.write(folder, stem+".bmd6anim", data)
                    alias.find("name").head[1] = web.q(stem+".md6anim")
                    _events(target, model, path, stem+".md6anim", ragdoll)
                    if not slot.name:
                        _actor_node(body, group.name, node.name, tree)
                elif "/monsters/" in src:
                    continue
                if index not in used:
                    used.append(index)
                tree.find("modelIndex").head[1] = str(used.index(index))
                keep.append(tree)
            trees.children = keep
    models.children = [models.children[i] for i in used]
    for slot in models.children:
        if web.unq(slot.key) == donor:
            slot.head[0] = web.q(actor_model)
    for key in ("participants", "thirdPersonParticipants"):
        parts = cast.get(key)
        rows = [p for p in items(parts) if unquote(p.scalar("type")) != "HELPER"
                or unquote(p.scalar("entityDef")) == "gore/player/mp_chainsaw"]
        for i, p in enumerate(rows):
            p.key = f"item[{i}]"
            if unquote(p.scalar("type")) == "TARGET":
                p.set("entityDef", quote(entity))
        parts.children = [kv("num", len(rows)), *rows]
    for key in ("syncAnim", "animWeb", "thirdPersonFallbackAnim"):
        cast.set(key, cast.scalar(key).replace(source, sync_web))
    refs = []
    for (sub, state), name in PERFORMANCES.items():
        selector = stock.merged("syncinteractions/" + name).get("edit").copy()
        anims = selector.find("animations", "anims")
        choice, = [a for a in items(anims) if unquote(a.scalar("stateName")) == state]
        choice.key = "item[0]"
        anims.children = [kv("num", 1), choice]
        validation = selector.ensure("validation")
        validation.set("yawDeltaMax", "180")
        validation.set("pitchDeltaMax", "90")
        validation.set("maxRadiusXY", "240")
        validation.set("validTargetStates", quote("SYNC_PARTICIPANT_ON_GROUND SYNC_PARTICIPANT_IN_AIR"))
        if sub == "killedByPlayer":
            selector.set("syncFilter", quote("SYNCFILTER_STAGGER_STATE_1 SYNCFILTER_STAGGER_STATE_2"))
        selector.children = [c for c in selector.children if c.key not in ("syncStats", "syncUniqueStat")]
        requirements = selector.get("playerRequirements")
        requirements.children = [c for c in requirements.children if c.key not in ("focalScreenQuadrants", "damageGroupNames")]
        ref = f"decls/syncinteractions/{slug}/{state}"
        view.write(folder, ref+".decl", write(block("", selector)).encode())
        refs.append(ref)
    registration = sync.sync_block(sync_entity, refs)
    registration.set("alwaysAllowChainsawGloryKillWithCVar", "true")
    actor.ensure("aiConstants").children.append(registration)
    for name, tree in ((actor_model, target), (anim_web, body), (sync_web, root)):
        view.write(folder, name+".decl", web.write(tree).encode())
    view.write(folder, sync_entity+".decl", write(block("", kv("class", quote("idSyncEntity")), cast)).encode())
    return [sync_entity, sync_web, *refs]
