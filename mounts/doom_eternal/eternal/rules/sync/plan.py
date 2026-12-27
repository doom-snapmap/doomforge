"""A demon's sync data, read from its Eternal decls, and which of its kills the mod can play.

Read (DESIGN.md section 1.1; R-GK1 section 2.1): the Eternal entityDef's ``aiConstants.syncMelee`` names the sync
entities (``syncMeleeEntityDefs``) and the kills (``syncGroups[].syncInteractions``); the first-person sync entity is
the one with ``participants`` (the third-person one has only ``thirdPersonParticipants``); its ``animWeb`` holds one
node per kill and one blend tree per participant model (``modelInfos``).  Decl inheritance (``inherit``) is resolved
by merging the child's ``edit`` over the parent's, block by block (Eternal's interactions are a base kill plus a
demon's override; the sync entity inherits ``syncmelee/base``).

A kill is written as a playable state only when the trees DOOM 2016 needs are all there: the sync entity's own clip,
the player's clip and the target's own clip, each on a model the mod carries (or, for the player, the game's player
body) with a clip the mod carries.  A helper tree whose model or clip the mod does not carry is left out of the node
and listed.  Where the node gives the target no clip, a carried tree of a helper body of the demon (stand_ins: the
pre-cut kill model) plays in its place and the target gets a hold clip (doomforge.eternal.rules.sync.hold).  Checked
on one demon's seven kills (five playable: two on the demon's own model, three on its pre-cut model); grade: read.
"""

from __future__ import annotations

import dataclasses
import re
from typing import TYPE_CHECKING, Callable

from mounts.sdk.core.decl.decltext import Node, parse, unquote

if TYPE_CHECKING:
    from .observer import Cast

TextOf = Callable[[str, str], "str | None"]

#: Eternal's player body model -> DOOM 2016's: the model every stock 2016 sync web names for the player participant
#: (``player/tp_body.md6``, modelIndex 1 of animweb/zion/syncmelee/*; the real player body ``player/mp/tp_body_mp.md6``
#: matches it through its md6 parent chain, R-GK1 section 1.1). Read on 2016's sync webs.
GAME_MODELS = {"md6def/player/human/base/tp_body.md6": "player/tp_body.md6"}

#: Eternal's player entityDef name; DOOM 2016's player entityDef has the same name (participants match by ancestry)
PLAYER = "player"


def merge(parent: Node, child: Node) -> Node:
    """``child`` over ``parent``: a block merges key by key, a scalar replaces (lists keep their indices)."""
    out = parent.copy()
    for c in child.children or ():
        mine = out.get(c.key)
        if mine is not None:
            i = out.children.index(mine)
            out.children[i] = merge(mine, c) if (c.is_block and mine.is_block) else c.copy()
        else:
            out.children.append(c.copy())
    # a list the child sizes (``num``) ends there: a parent's members past it are not the child's (num = 0 empties)
    n = child.get("num")
    if n is not None and not n.is_block and n.value is not None and n.value.isdigit():
        own = {c.key for c in child.children or ()}
        out.children = [c for c in out.children if not (c.key.startswith("item[") and c.key.endswith("]")
                                                       and int(c.key[5:-1]) >= int(n.value) and c.key not in own)]
    return out


def resolved(text_of: TextOf, type_folder: str, name: str, chain: list[str] | None = None) -> Node | None:
    """The decl with its ``inherit`` chain merged in (``inherit`` itself removed); None when not in the closure.
    A parent missing from the closure ends the chain (``chain`` records the names read)."""
    text = text_of(type_folder, name)
    if text is None:
        return None
    if chain is not None:
        chain.append(name)
    tree = parse(text)
    parent = unquote(tree.scalar("inherit") or "")
    tree.remove("inherit")
    if parent:
        base = resolved(text_of, type_folder, parent, chain)
        if base is not None:
            return merge(base, tree)
    return tree


def items(node: Node | None) -> list[Node]:
    """The ``item[i]`` members of a list block, in index order."""
    if node is None or not node.is_block:
        return []
    rows = [c for c in node.children if c.key.startswith("item[")]
    return sorted(rows, key=lambda c: int(c.key[5:-1]))


@dataclasses.dataclass
class Tree:
    model_index: int
    model: str          # the Eternal md6Def the tree plays on (modelInfos)
    clip: str           # the Eternal clip
    wrap: str


@dataclasses.dataclass
class SyncNode:
    subweb: str
    state: str
    trees: list[Tree]

    @property
    def path(self) -> str:
        return f"{self.subweb}/{self.state}"


@dataclasses.dataclass
class Plan:
    eternal_entity: str
    entity: str                       # the first-person sync entityDef (Eternal name)
    edit: Node                        # its resolved edit block
    participants: list[dict]          # scalar keys of each participant, in order, with "index"
    model: str                        # the sync entity's own model (Eternal md6Def)
    target_model: str                 # the demon's own model (its entityDef's renderModelInfo.model)
    web: str                          # the sync animWeb (Eternal decl name, with its animweb/ folder)
    web_text: str
    models: list[str]                 # modelInfos, by modelIndex
    nodes: dict[str, SyncNode]        # "subweb/state" -> node
    interactions: list[tuple[str, Node]]   # (Eternal name, resolved tree) in the entityDef's order
    groups: list[str]                 # syncGroupName of each group (one per interaction, in order)
    sync_entities: list[str]          # every syncMeleeEntityDefs entry
    observer: Cast | None = None

    def model_path(self, model: str) -> str:
        """The sync entity owns its model's converted event table; the mesh and skeleton keep their shared names."""
        if model == self.model:
            return self.entity.removeprefix("entitydef/") + "/" + model.rsplit("/", 1)[-1]
        return model.removeprefix("md6def/")


def _web_nodes(text: str) -> tuple[list[str], dict[str, SyncNode]]:
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq

    r = parse_text(text)
    mi = r.find("props").find("modelInfos")
    models = [unq(c.head[0]) for c in (mi.children if mi is not None else [])]
    nodes: dict[str, SyncNode] = {}
    for sw in r.find("subWebs").all("subWeb"):
        for n in sw.all("node"):
            trees = []
            bt = n.find("blendTrees")
            for t in (bt.all("tree") if bt else []):
                index = int(t.value("modelIndex", "0"))
                anims = t.find("anims")
                for a in (anims.all("alias") if anims else []):
                    trees.append(Tree(index, models[index] if index < len(models) else "", unq(a.find("name").head[1]),
                                      a.value("wrap") or ""))
            nodes[f"{sw.name}/{n.name}"] = SyncNode(sw.name, n.name, trees)
    return models, nodes


def web_nodes(text: str) -> tuple[list[str], dict[str, SyncNode]]:
    """(modelInfos, {"subweb/state": node}) of a sync animWeb's text, Eternal's or an emitted one (its clip names as
    written)."""
    return _web_nodes(text)


def model_lineage(text_of: TextOf, name: str) -> list[str]:
    """Only the inheriting models that retain this exact mesh can share an animation track."""
    from mounts.doom_eternal.eternal.read.md6def import md6_chain, mesh_of

    chain = md6_chain(lambda model: text_of("md6def", model), name)
    mesh = mesh_of(chain)
    if not mesh:
        return [name]
    return [model for i, (model, _) in enumerate(chain) if mesh_of(chain[i:]) == mesh]


def _bind_variants(plan: Plan, text_of: TextOf) -> None:
    """A shared web can name a parent body for a target or its cut helpers.

    Bind each role to its nearest model on the actual cast's inheritance
    chain. Keep third-person tracks separate even when their model is the
    same. A web with an explicit variant already has the correct slot.
    """
    from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text, unq

    lineage = model_lineage(text_of, plan.target_model)
    if len(lineage) < 2:
        return
    info = parse_text(plan.web_text).find("props").find("modelInfos").children
    slots = {i: model for i, model in enumerate(plan.models)
             if len(info[i].head) < 2 or not unq(info[i].head[1])}
    chosen = {}

    def bind(models):
        for model in models:
            indices = [i for i, value in slots.items() if value == model]
            if not indices:
                continue
            if len(indices) != 1 or chosen.setdefault(indices[0], models[0]) != models[0]:
                raise ValueError(f"{plan.web}: ambiguous inherited sync model {model}")
            break

    bind(lineage)
    for p in plan.participants:
        if p.get("type") != "HELPER" or not p.get("entityDef"):
            continue
        tree = resolved(text_of, "entitydef", p["entityDef"])
        if tree and tree.scalar("edit", "goreComponent", "goreContainer"):
            model = unquote(tree.scalar("edit", "renderModelInfo", "model") or "")
            if model:
                bind(model_lineage(text_of, model))
    for index, model in chosen.items():
        plan.models[index] = model
    for node in plan.nodes.values():
        for tree in node.trees:
            if tree.model_index in chosen:
                tree.model = chosen[tree.model_index]


def read(text_of: TextOf, eternal_entity: str) -> Plan | None:
    """The demon's sync plan, or None when its entityDef names no sync entity with participants."""
    entity = resolved(text_of, "entitydef", eternal_entity)
    if entity is None:
        return None
    sm = entity.find("edit", "aiConstants", "syncMelee")
    if sm is None:
        return None
    defs = [unquote(c.value) for c in items(sm.get("syncMeleeEntityDefs"))]
    chosen = None
    for name in defs:
        tree = resolved(text_of, "entitydef", name)
        if tree is not None and tree.find("edit", "participants") is not None:
            chosen = (name, tree)
            break
    if chosen is None:
        return None
    name, tree = chosen
    edit = tree.get("edit")
    web = unquote(edit.scalar("animWeb") or "")
    web_text = text_of("animweb", web) if web else None
    if not web_text:
        return None
    # The source web can capitalize a role suffix that the archive and
    # md6Def spell in lowercase. Both planning and rewriting use this text.
    web_text = re.sub(r'"md6/[^"\r\n]+\.md6anim"', lambda m: m[0].lower(), web_text, flags=re.I)
    models, nodes = _web_nodes(web_text)
    participants = []
    for i, p in enumerate(items(edit.get("participants"))):
        row = {c.key: unquote(c.value) for c in p.children if not c.is_block}
        row["index"] = i
        participants.append(row)
    interactions, groups = [], []
    for g in items(sm.get("syncGroups")):
        for it in items(g.get("syncInteractions")):
            iname = unquote(it.value)
            t = resolved(text_of, "syncinteractions", iname)
            if t is not None:
                interactions.append((iname, t))
                groups.append(unquote(g.scalar("syncGroupName") or ""))
    plan = Plan(eternal_entity=eternal_entity, entity=name, edit=edit, participants=participants,
                model=unquote(edit.scalar("renderModelInfo", "model") or ""),
                target_model=unquote(entity.scalar("edit", "renderModelInfo", "model") or ""),
                web=web, web_text=web_text, models=models, nodes=nodes, interactions=interactions, groups=groups,
                sync_entities=defs)
    from . import observer
    _bind_variants(plan, text_of)
    plan.observer = observer.read(plan, text_of)
    return plan


# ------------------------------------------------------------------ what the mod can play
@dataclasses.dataclass
class Availability:
    """What the mod carries: ``md6defs`` (Eternal md6Def names it writes as its own), ``clip_ok`` (an Eternal clip
    the mod carries: its skeleton is the mod's or a game skeleton of the same name)."""
    md6defs: frozenset
    clip_ok: Callable[[str], bool]
    stand_ins: dict = dataclasses.field(default_factory=dict)    # helper model -> its stand_ins() row

    def model_2016(self, plan: Plan, eternal_model: str, token_prefix: str) -> str | None:
        """The carried model's output name, the stock player model, or None."""
        if eternal_model in self.md6defs:
            return token_prefix + plan.model_path(eternal_model)
        return GAME_MODELS.get(eternal_model)


def availability(plan: Plan, text_of: TextOf, md6def_sources, clip_skeleton: Callable[[str], str],
                 carried_skeletons, game_skeleton: Callable[[str], bool]) -> Availability:
    """What the mod carries, the same way in every stage that asks: the animation table's md6Defs plus the sync
    entity's model (its Eternal md6Def converted by doomforge.eternal.rules.sync.web); a clip on a skeleton the mod
    carries, or a clip the web plays on a game model whose skeleton the game ships under the same name
    (doomforge.eternal.rules.model.retarget)."""
    md6 = set(md6def_sources)
    if plan.model and text_of("md6def", plan.model) is not None:
        md6.add(plan.model)
    carried = {s.lower() for s in carried_skeletons}
    game_clips = game_model_clips(plan)

    def clip_ok(clip: str) -> bool:
        skeleton = clip_skeleton(clip) or ""
        if skeleton.lower() in carried:
            return True
        return clip in game_clips and bool(skeleton) and game_skeleton(skeleton)

    return Availability(frozenset(md6), clip_ok, {s["model"]: s for s in stand_ins(plan, text_of, md6)})


def stand_ins(plan: Plan, text_of: TextOf, md6defs) -> list[dict]:
    """The sync entity's ``HELPER`` participants that are a body of the demon the mod can write: the entityDef is in
    the closure, its model is an md6Def the mod carries and it names a gore container (Eternal's pre-cut kill model:
    ``idGoreEntity``, ``goreComponent.goreContainer``, played in the target's place where a node gives the target no
    clip). Rows: participant (scalar keys, index), entity, model, container, figure, fx, cls. Keyed on Eternal's sync
    entityDef and the helper's entityDef; checked on one demon (5 participants, 1 such helper); grade: read."""
    out = []
    for p in plan.participants:
        if p.get("type") != "HELPER" or not p.get("entityDef"):
            continue
        tree = resolved(text_of, "entitydef", p["entityDef"])
        if tree is None:
            continue
        model = unquote(tree.scalar("edit", "renderModelInfo", "model") or "")
        container = unquote(tree.scalar("edit", "goreComponent", "goreContainer") or "")
        if not model or model not in md6defs or not container:
            continue
        out.append({"participant": p, "entity": p["entityDef"], "model": model, "container": container,
                    "figure": unquote(tree.scalar("edit", "afProperties", "articulatedFigure") or ""),
                    "fx": unquote(tree.scalar("edit", "fxDecl") or ""), "cls": unquote(tree.scalar("class") or "")})
    return out


def node_status(plan: Plan, node: SyncNode, avail: Availability, token_prefix: str) -> dict:
    """{playable, reason, kept: [(Tree, 2016 model)], dropped: [(Tree, reason)]} for one kill node."""
    kept, dropped = [], []
    for t in node.trees:
        model = avail.model_2016(plan, t.model, token_prefix)
        if model is None:
            dropped.append((t, f"the mod carries no model for {t.model}"))
        elif not avail.clip_ok(t.clip):
            dropped.append((t, f"the mod does not carry the clip {t.clip}"))
        else:
            kept.append((t, model))
    have = {t.model for t, _m in kept}
    need = [(plan.model, "the sync entity's own clip"), (plan.target_model, "the target's own clip")]
    need += [(m, "the player's clip") for m in GAME_MODELS]
    missing = []
    stand_in = None
    for model, what in need:
        if model in have:
            continue
        if model == plan.target_model and not any(t.model == model for t in node.trees):
            # the target plays no clip of its own: a helper body of the demon plays in its place (Eternal hides the
            # target from the sync clip); DOOM 2016 hides and kills the target from its own clip, so the target gets
            # a hold clip (doomforge.eternal.rules.sync.hold) when such a helper's tree is carried
            stand_in = next((t for t, _m in kept if t.model in avail.stand_ins), None)
            if stand_in is None:
                missing.append("the target plays no clip of its own in this node and no helper body the mod carries "
                               "plays in its place")
        else:
            missing.append(f"{what} is not carried")
    return {"playable": not missing, "reason": "; ".join(missing), "kept": kept, "dropped": dropped,
            "stand_in": stand_in}


_KILL_DAMAGE = re.compile(r'event\s+"(?:ae_gloryKillDamage|ae_kill)"\s*\{[^{}]*?damage\s+"([^"]+)"', re.S)


def kill_damage_decls(plan: Plan, text_of: TextOf) -> list[str]:
    """The damage decls the kills name (``ae_gloryKillDamage`` on the sync model's clips, ``ae_kill`` on the target's
    model), in order: the decl generator writes each the closure holds, so a kill event the converter moves names a
    decl of the mod (Eternal's ``damage/melee/sync_kill_berserk`` once the closure seeds it)."""
    clips = {t.clip for n in plan.nodes.values() for t in n.trees}
    out: list[str] = []
    for model in (plan.model, plan.target_model):
        text = (text_of("md6def", model) or "") if model else ""
        for m in re.finditer(r'anim\s+"([^"]+)"\s*\{', text):
            if m.group(1) not in clips:
                continue
            depth, i = 1, m.end()
            while depth and i < len(text):
                depth += {"{": 1, "}": -1}.get(text[i], 0)
                i += 1
            for name in _KILL_DAMAGE.findall(text[m.end():i]):
                if name and name not in out:
                    out.append(name)
    return out


def unwritten_nodes(plan: Plan, rules) -> dict[str, str]:
    """The web nodes no interaction the decl generator writes plays ({node: why}), by the same translation
    (doomforge.eternal.rules.sync.interactions.translate with ``rules``): the animation layer makes no clip or node
    for them. A node one written interaction plays is not listed."""
    from mounts.doom_eternal.eternal.rules.sync.interactions import translate

    why: dict[str, str] = {}
    written: set[str] = set()
    for _name, tree in plan.interactions:
        _w, reason = translate(tree, rules)
        for node in anim_nodes(tree):
            if reason:
                why.setdefault(node, reason)
            else:
                written.add(node)
    return {n: r for n, r in why.items() if n not in written}


def target_participant(plan: Plan) -> dict | None:
    return next((p for p in plan.participants if p.get("type") == "TARGET"), None)


def player_participant(plan: Plan) -> dict | None:
    return next((p for p in plan.participants if p.get("entityDef") == PLAYER), None)


def game_model_clips(plan: Plan) -> set[str]:
    """The clips the sync web plays on a game model (the player's): carried onto the game's skeleton by name."""
    return {t.clip for n in plan.nodes.values() for t in n.trees if t.model in GAME_MODELS}


def anim_nodes(tree: Node) -> list[str]:
    """The web nodes (``subweb/state``) an interaction plays."""
    out = []
    for a in items(tree.find("edit", "animations", "anims")):
        out.append(f"{unquote(a.scalar('subwebName') or '')}/{unquote(a.scalar('stateName') or '')}")
    return out


__all__ = ["Availability", "GAME_MODELS", "availability", "PLAYER", "Plan", "SyncNode", "Tree", "anim_nodes", "game_model_clips",
           "items", "kill_damage_decls", "merge", "node_status", "player_participant", "read", "resolved", "stand_ins", "target_participant",
           "unwritten_nodes"]
