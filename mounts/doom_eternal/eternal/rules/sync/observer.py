"""The separate observer cast a source actor declares for its synchronized kills."""

from dataclasses import dataclass

from mounts.sdk.core.decl.decltext import Node as DeclNode, unquote
from mounts.sdk.doom2016.decls.build import block, kv, q
from mounts.sdk.doom2016.anim import naming
from mounts.doom_eternal.eternal.rules.animation.decltree import Node, parse_text, write, unq

PLAYER_SOURCE = "md6def/characters/humans/male/base/doom_marine_3p.md6"
PLAYER_GAME = "zion/characters/humans/mp_male/mp_uac_striker.md6"
PLAYER = "thirdPerson_instigator"
TARGET = "thirdPerson_target"
SYNC = "thirdPerson"
HELPER = "thirdPerson_helper"
SAW_SOURCE = "md6def/objects/weapons/melee/chainsaw_3p.md6"
SAW_GAME = "zion/objects/weapons/mp_weapons/mp_chainsaw.md6"
SAW_RIG = "md6/objects/weapons/melee/chainsaw/assets/mesh/chainsaw_3p.md6skl"
SAW_DEST = "md6/objects/weapons/melee/chainsaw/assets/mesh/chainsaw.md6skl"
FP_SAW_SOURCE = "md6def/objects/weapons/melee/chainsaw.md6"
FP_SAW_ROLE = "MP_helper"


@dataclass
class Cast:
    model: str
    player: DeclNode
    target: DeclNode
    saw: DeclNode | None
    nodes: dict
    fallback: str


MEMBER_FIELDS = ("attachJointName", "spawnAction", "showAction", "attachAction", "finishAction",
                 "clearWhenFinished", "animSetName", "type")


def _signature(member):
    return tuple(member.scalar(k) for k in MEMBER_FIELDS)


def read(plan, text_of):
    from .plan import items, model_lineage, resolved, web_nodes

    lineage = model_lineage(text_of, plan.target_model)
    combined = None
    owners = {}
    for name in plan.sync_entities:
        tree = resolved(text_of, "entitydef", name)
        edit = tree.get("edit") if tree else None
        if not edit:
            continue
        members = items(edit.get("thirdPersonParticipants"))
        targets = [m for m in members if unquote(m.scalar("type") or "") == "TARGET"]
        direct = any(unquote(m.scalar("entityDef") or "") == plan.eternal_entity for m in targets)
        # A variant can inherit the parent's observer cast. Only re-use
        # identical participant actions and an actual ancestor model slot.
        if not direct and (len(lineage) < 2 or len({_signature(m) for m in targets}) != 1):
            continue
        if unquote(edit.scalar("thirdPersonSyncEntityAnimSetName") or "") != SYNC:
            raise ValueError(f"{name}: unsupported observer conductor role")
        def member(role, entity):
            return next((m for m in members if unquote(m.scalar("animSetName") or "") == role
                         and unquote(m.scalar("entityDef") or "") == entity), None)
        player = member(PLAYER, "player")
        target = member(TARGET, plan.eternal_entity) if direct else targets[0]
        saw = member(HELPER, "objects/weapons/melee/chainsaw_3p")
        if not (player and target and unquote(target.scalar("type") or "") == "TARGET"
                and unquote(player.scalar("spawnAction") or "") == "SPAWN_NEVER"):
            raise ValueError(f"{name}: unsupported observer player or target cast")
        model = unquote(edit.scalar("renderModelInfo", "model") or "")
        model_text = text_of("md6def", model)
        init = parse_text(model_text).find("init") if model_text else None
        if model != plan.model and (not init or not init.find("inherit") or init.find("inherit").name != plan.model):
            raise ValueError(f"{name}: observer conductor model {model} does not inherit {plan.model}")
        web = unquote(edit.scalar("animWeb") or "")
        text = text_of("animweb", web)
        if not text:
            raise ValueError(f"{name}: missing authored observer web {web}")
        web_tree = parse_text(text)
        info = [(unq(i.head[0]), unq(i.head[1]) if len(i.head) > 1 else "") for i in
                web_tree.find("props").find("modelInfos").children]
        inherited = next((m for m in lineage if (m, TARGET) in info), None)
        if not direct and (inherited is None or unquote(target.scalar("animSetName") or "") != TARGET):
            continue
        requested = {m for m, role in info if role == PLAYER}
        if requested != {PLAYER_SOURCE}:
            raise ValueError(f"{name}: unsupported authored observer player model(s) {sorted(requested)}")
        simple = {(sub.name + "/" + node.name, int(t.value("modelIndex", "0")))
                  for sub in web_tree.find("subWebs").all("subWeb") for node in sub.all("node") if node.find("blendTrees")
                  for t in node.find("blendTrees").all("tree") if t.find("anims") and
                  len(t.find("anims").all("alias")) == 1 and unq(t.value("blendEq", "")) == "anim0 * scaledAnimRate"}
        models = {SYNC: model, PLAYER: PLAYER_SOURCE, TARGET: inherited or plan.target_model}
        if saw:
            models[HELPER] = SAW_SOURCE
        nodes = {}
        for path, node in web_nodes(text)[1].items():
            roles = {}
            for item in node.trees:
                source, role = info[item.model_index]
                if (models.get(role) == source and (path, item.model_index) in simple and item.wrap == "WRAP_CLAMP"
                        and item.clip.lower().endswith(".md6anim") and not item.clip.startswith("_")):
                    if role in roles:
                        roles[role] = None
                    else:
                        roles[role] = item.clip.lower()
            if all(roles.values()) and all(r in roles for r in (SYNC, PLAYER, TARGET)):
                nodes[path] = roles
        if nodes:
            fallback = unquote(edit.scalar("thirdPersonFallbackAnim") or "").removeprefix(web + "/")
            options = [n for n in nodes if n == fallback or n.rsplit("/", 1)[-1] == fallback]
            fallback = options[0] if len(options) == 1 else ""
            if combined is None:
                combined = Cast(model, player, target, saw, {}, fallback)
            elif (combined.model != model or _signature(combined.player) != _signature(player)
                  or _signature(combined.target) != _signature(target)
                  or (combined.saw and saw and _signature(combined.saw) != _signature(saw))
                  or (combined.fallback and fallback and combined.fallback != fallback)):
                raise ValueError(f"{name}: observer cast or fallback conflicts with {next(iter(owners.values()))}")
            combined.saw = combined.saw or saw
            combined.fallback = combined.fallback or fallback
            for path, roles in nodes.items():
                if path in combined.nodes and combined.nodes[path] != roles:
                    raise ValueError(f"{path}: conflicting observer tracks in {owners[path]} and {name}")
                combined.nodes[path] = roles
                owners.setdefault(path, name)
    return combined


def eligible(cast, playable, clip_ok):
    if not cast:
        return {}
    return {n: roles for n, roles in cast.nodes.items() if n in playable and all(clip_ok(c) for c in roles.values())}


def supported(plan, playable, skeleton_of, recipient_has):
    from mounts.doom_eternal.eternal.rules.model import observer_rig
    if not plan.observer or not recipient_has(observer_rig.DEST):
        return {}
    return {n: roles for n, roles in eligible(plan.observer, playable, skeleton_of).items()
            if skeleton_of(roles[PLAYER]).lower() == observer_rig.SOURCE
            and (HELPER not in roles or (skeleton_of(roles[HELPER]).lower() == SAW_RIG and recipient_has(SAW_DEST)))}


def add_cast(root, cast, target, web, nodes):
    if not nodes:
        return
    edit = root.get("edit")
    members_to_write = [(cast.player, "player/mp"), (cast.target, target)]
    if any(HELPER in r for r in nodes.values()):
        members_to_write.append((cast.saw, "gore/player/mp_chainsaw"))
    members = block("thirdPersonParticipants", kv("num", len(members_to_write)))
    for i, (member, decl) in enumerate(members_to_write):
        row = block(f"item[{i}]", kv("entityDef", q(decl)))
        for key in MEMBER_FIELDS:
            source = member.get(key)
            if source:
                row.children.append(source.copy())
        if member is cast.saw:
            row.set("finishAction", q("FINISHACTION_DELETE"))
            row.set("customSkinItem", q("weapon/player/coop/loadout/chainsaw_mp_base"))
            row.set("applyWeaponCustomization", "true")
        members.children.append(row)
    edit.children.extend([members, kv("thirdPersonSyncEntityAnimSetName", q(SYNC))])
    if cast.fallback in nodes:
        edit.children.append(kv("thirdPersonFallbackAnim", q(web + "/" + cast.fallback)))


def add_trees(text, nodes, sync_model, target_model):
    if not nodes:
        return text
    root = parse_text(text)
    info = root.find("props").find("modelInfos").children
    indexes = {}
    models = {SYNC: sync_model, PLAYER: PLAYER_GAME, TARGET: target_model}
    if any(HELPER in r for r in nodes.values()):
        models[HELPER] = SAW_GAME
    for role, model in models.items():
        match = next((i for i, m in enumerate(info) if m.head == [q(model), q(role)]), None)
        if match is None:
            match = len(info)
            info.append(Node([q(model), q(role)]))
        indexes[role] = match
    for sub in root.find("subWebs").all("subWeb"):
        for node in sub.all("node"):
            roles = nodes.get(sub.name + "/" + node.name)
            if not roles:
                continue
            trees = node.find("blendTrees")
            for t in list(trees.all("tree")):
                i = int(t.value("modelIndex", "0"))
                if i in indexes.values():
                    trees.children.remove(t)
            for role in roles:
                alias = Node(["alias"], True, [Node(["name", q(naming.resource(roles[role]))]),
                                               Node(["wrap", "WRAP_CLAMP"])])
                trees.children.append(Node(["tree"], True, [
                    Node(["modelIndex", str(indexes[role])]),
                    Node(["blendEq", q("anim0 * scaledAnimRate")]),
                    Node(["anims"], True, [alias])]))
    return write(root)


def first_person_saw_nodes(plan, playable, skeleton_of, recipient_has) -> dict[str, str]:
    """Playable first-person chainsaw nodes whose Eternal 1P chainsaw clip retargets onto 2016's chainsaw skeleton."""
    if not recipient_has(SAW_DEST):
        return {}
    out: dict[str, str] = {}
    for path in playable:
        node = plan.nodes.get(path)
        if not node:
            continue
        for t in node.trees:
            if t.model == FP_SAW_SOURCE and t.clip.lower().endswith(".md6anim"):
                if skeleton_of(t.clip.lower()).lower() in (SAW_DEST, SAW_RIG):
                    out[path] = t.clip.lower()
                    break
    return out


def add_first_person_saw_cast(root, plan, fp_saw_nodes: dict[str, str]) -> None:
    """Append DOOM 2016 SnapMap's first-person MP chainsaw helper (zion/syncmelee/*_coop form) to participants."""
    if not fp_saw_nodes:
        return
    parts = root.find("edit", "participants")
    if parts is None:
        return
    from .plan import items
    existing = items(parts)
    if any(unquote(r.scalar("entityDef") or "") in ("gore/player/chainsaw", "gore/player/mp_chainsaw") for r in existing):
        return
    src_row = next((p for p in plan.participants if "chainsaw" in (p.get("entityDef") or "").lower()), {})
    joint = src_row.get("attachJointName") or "attach02"
    idx = len(existing)
    row = block(
        f"item[{idx}]",
        kv("entityDef", q("gore/player/mp_chainsaw")),
        kv("attachJointName", q(joint)),
        kv("customSkinItem", q("weapon/player/coop/loadout/chainsaw_mp_base")),
        kv("spawnAction", q("SPAWN_IF_HAS_ANIMATION")),
        kv("showAction", q("SHOW_WITH_ANIM")),
        kv("finishAction", q("FINISHACTION_DELETE")),
        kv("clearWhenFinished", "true"),
        kv("disableAdaptiveTick", "true"),
        kv("type", q("HELPER")),
        kv("applyWeaponCustomization", "true"),
        kv("animSetName", q(FP_SAW_ROLE)),
    )
    parts.set("num", str(idx + 1))
    parts.children.append(row)


def add_first_person_saw_trees(text: str, fp_saw_nodes: dict[str, str]) -> str:
    """Wire the first-person MP_helper chainsaw model and clips onto each playable chainsaw node."""
    if not fp_saw_nodes:
        return text
    root = parse_text(text)
    info = root.find("props").find("modelInfos").children
    idx = next((i for i, m in enumerate(info) if m.head == [q(SAW_GAME), q(FP_SAW_ROLE)]), None)
    if idx is None:
        idx = len(info)
        info.append(Node([q(SAW_GAME), q(FP_SAW_ROLE)]))
    for sub in root.find("subWebs").all("subWeb"):
        for node in sub.all("node"):
            clip = fp_saw_nodes.get(sub.name + "/" + node.name)
            if not clip:
                continue
            trees = node.find("blendTrees")
            for t in list(trees.all("tree")):
                if int(t.value("modelIndex", "-1")) == idx:
                    trees.children.remove(t)
            alias = Node(["alias"], True, [Node(["name", q(naming.resource(clip))]),
                                           Node(["wrap", "WRAP_CLAMP"])])
            trees.children.append(Node(["tree"], True, [
                Node(["modelIndex", str(idx)]),
                Node(["blendEq", q("anim0 * scaledAnimRate")]),
                Node(["anims"], True, [alias])]))
    return write(root)
