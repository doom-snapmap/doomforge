"""The names a demon's converted decls take, read from its Eternal decls and its emit recipe.

Every name the chassis, gore, aim and effect builders write or read is one of these, so no builder names a demon:
the Eternal entityDef (the package's ``source.entity``) names its behaviour, damage, targeting, positioning,
components, figure, gore container, twitch pain, spawn effect and starting inventory; the behaviour names its pain,
damage-state, movement, animWeb and fkGraph decls; the wave-blast component names its explosion; the equipped
weapon names its md6Def. The 2016 names the mod chooses itself (entity, Toybox chain, strings) come from the recipe
(``entity``, ``string_keys``) and the demon's id.

A converted decl keeps its Eternal name where that name has no 2016 meaning (doomforge/ARCHITECTURE.md); the few
renamed ones say so below.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

from mounts.sdk.core.decl.decltext import Node, unquote


def _leaf(name: str) -> str:
    return name.rsplit("/", 1)[-1]


def member_behavior(demon: str, source: str) -> str:
    """Each package owns the native behavior its brain follows, even when its source is shared."""
    prefix = f"behaviors/{demon}/"
    return source if source.lower().startswith(prefix.lower()) else prefix + _leaf(source)


def _strip(name: str, prefix: str) -> str:
    return name[len(prefix):] if name.lower().startswith(prefix) else name


def _scalar(tree: Node | None, *path: str) -> str:
    if tree is None:
        return ""
    v = tree.scalar(*path)
    return unquote(v) if v is not None else ""


@dataclass(frozen=True)
class Names:
    demon: str                  # the demon's id (its folder under doomforge/demons/)
    eternal_entity: str         # the Eternal entityDef, e.g. ai/superheavy/<x>
    entity: str                 # the 2016 entityDef the recipe names (entity.entitydef)
    behavior: str               # aiEditable.behaviors.decl
    attack_graph: str           # aiEditable.behaviors.attackGraph
    damage_state_graph: str     # the behaviour's damageBehaviors.damageStateGraph (aidamagestategraph)
    threat: str                 # 2016 aiThreatManagement converted from the damage-state graph: threat/<its leaf>
    entity_damage: str          # actorEditable.entityDamageComponent.entityDamage
    movement: str               # the behaviour's movementBehaviors.movementGraph (aimovementgraph)
    waveblast: str              # the aicomponent/waveblast/... component decl ("" when none)
    lasers: str                 # the aicomponent/lasertargeter/... component decl ("" when none)
    positioning: str            # aiConstants.positioningParms.item[0]
    targeting: str              # targetingDecl
    explosion: str              # the wave-blast component's explosionDecl ("" when none)
    animweb: str                # the behaviour's animation.animWebs[0], without animweb/
    md6: str                    # renderModelInfo.model, without md6def/
    paingraph: str              # the behaviour's damageBehaviors.painGraph (aipaingraph)
    twitch: str                 # aiEditable.death.declTwitchPain, without twitchpain/
    fkgraph: str                # the behaviour's animation.fkGraph
    weapon_md6: str             # the equipped starting weapon's thirdPersonMD6, without md6def/ ("" when none)
    fx: str                     # fxDecl: the demon's own effect decl
    figure: str                 # afProperties.articulatedFigure
    gore_container: str         # goreComponent.goreContainer
    spawn_fx: str               # aiEditable.spawnSettings.spawnFXEntityDef
    codex: str                  # aiConstants.aiDeathCodex
    inventory: tuple = ()       # startingInventory, in order (the brain equips by index)
    weapon_slot: str = ""       # the equipped weapon's equipSlot (its inherit chain), "" when none says
    string_name: str = ""       # the recipe's string_keys.name
    string_desc: str = ""       # the recipe's string_keys.desc
    extra: dict = field(default_factory=dict)

    # ---- the 2016 names the mod chooses (no Eternal decl of the same meaning)
    @property
    def host_behavior(self) -> str:
        return member_behavior(self.demon, self.behavior)

    @property
    def gore_graph(self) -> str:
        """The goreGraph the entityDef names (doomforge.eternal.rules.gore.graph)."""
        return "ai/" + self.demon

    @property
    def tracking_prefix(self) -> str:
        """The trackingparms the aim graph writes (the stock names are trackingparms/<demon>/aim_default)."""
        return "trackingparms/" + self.demon + "/"

    @property
    def turn_prefix(self) -> str:
        """The aiTurnParms the behaviour's turnParms name."""
        return "aiturnparms/" + self.demon + "/"

    @property
    def ragdoll_sounds(self) -> str:
        """The 2016 impactSounds decl of the ragdoll (afProperties.sndBounceTable)."""
        return "ragdoll/" + self.demon

    @property
    def editor_md6(self) -> str:
        """The editor's model (doomforge.doom2016.anim.editor): the demon's animation table's (``editor.md6def``),
        else the md6Def with ``_snapeditor``."""
        return self.extra.get("editor", {}).get("md6def") or self.md6[:-len(".md6")] + "_snapeditor.md6"

    @property
    def editor_web(self) -> str:
        """The editor's animWeb (doomforge.doom2016.anim.editor): the animation table's, else the md6Def's name."""
        return (self.extra.get("editor", {}).get("animweb")
                or "snapmap/demons/" + _leaf(self.md6)[:-len(".md6")] + "_snapeditor")

    @property
    def name_tag(self) -> str:
        return "#str_" + self.string_name

    @property
    def desc_tag(self) -> str:
        return "#str_" + self.string_desc


def from_eternal(demon: str, eternal_entity: str, recipe: dict, entity: Node, behavior: Node,
                 waveblast: Node | None = None, weapon: Node | None = None) -> Names:
    """The names of a demon from its Eternal entityDef tree, its behaviour tree, and (when it has them) its
    wave-blast component and equipped weapon trees. ``recipe`` is the demon's emit recipe."""
    e = entity.get("edit") if entity.get("edit") is not None else entity
    b = behavior.get("edit") if behavior.get("edit") is not None else behavior
    comps = [unquote(c.scalar("componentDecl")) for c in
             (e.find("aiConstants", "components", "ptr").children if e.find("aiConstants", "components", "ptr") else [])
             if c.is_block and c.scalar("componentDecl")]

    def comp(prefix: str) -> str:
        return next((c for c in comps if c.startswith(prefix)), "")

    inv = []
    for item in (c for c in (e.find("startingInventory").children if e.find("startingInventory") else [])
                 if c.key.startswith("item[")):
        inv.append(unquote(item.scalar("inventoryDecl")))
    wave = waveblast.get("edit") if waveblast is not None and waveblast.get("edit") is not None else waveblast
    explosion = ""
    for n in (_walk(wave) if wave is not None else []):
        if n.key == "explosionDecl" and not n.is_block:
            explosion = unquote(n.value)
            break
    dsg = _scalar(b, "damageBehaviors", "damageStateGraph")
    keys = recipe.get("string_keys") or {}
    return Names(
        demon=demon,
        eternal_entity=eternal_entity,
        entity=recipe["entity"]["entitydef"],
        behavior=_scalar(e, "aiEditable", "behaviors", "decl"),
        attack_graph=_scalar(e, "aiEditable", "behaviors", "attackGraph"),
        damage_state_graph=dsg,
        threat="threat/" + _leaf(dsg) if dsg else "",
        entity_damage=_scalar(e, "actorEditable", "entityDamageComponent", "entityDamage"),
        movement=_scalar(b, "movementBehaviors", "movementGraph"),
        waveblast=comp("aicomponent/waveblast/"),
        lasers=comp("aicomponent/lasertargeter/"),
        positioning=_scalar(e, "aiConstants", "positioningParms", "item[0]"),
        targeting=_scalar(e, "targetingDecl"),
        explosion=explosion,
        animweb=_strip(_scalar(b, "animation", "animWebs", "animWebs[0]"), "animweb/"),
        md6=_strip(_scalar(e, "renderModelInfo", "model"), "md6def/"),
        paingraph=_scalar(b, "damageBehaviors", "painGraph"),
        twitch=_strip(_scalar(e, "aiEditable", "death", "declTwitchPain"), "twitchpain/"),
        fkgraph=_scalar(b, "animation", "fkGraph"),
        weapon_md6=_strip(_scalar(weapon.get("edit") if weapon is not None and weapon.get("edit") is not None
                                  else weapon, "thirdPersonMD6"), "md6def/") if weapon is not None else "",
        fx=_scalar(e, "fxDecl"),
        figure=_scalar(e, "afProperties", "articulatedFigure"),
        gore_container=_scalar(e, "goreComponent", "goreContainer"),
        spawn_fx=_scalar(e, "aiEditable", "spawnSettings", "spawnFXEntityDef"),
        codex=_scalar(e, "aiConstants", "aiDeathCodex"),
        inventory=tuple(inv),
        string_name=keys.get("name", ""),
        string_desc=keys.get("desc", ""),
    )


def _walk(node: Node):
    for c in node.children:
        yield c
        if c.is_block:
            yield from _walk(c)


def read(demon: str, recipe: dict, tree, eternal_entity: str | None = None) -> Names:
    """The names of ``demon`` with ``tree(type folder, name) -> Node | None`` reading its Eternal decls (the decl
    generator's EternalDecls, or any reader of the demon's inventory). The Eternal entityDef is the package's
    ``source.entity`` unless given."""
    if eternal_entity is None:
        from mounts.sdk.core import package

        eternal_entity = package.load(demon).source["entity"]
    from mounts.sdk.core.decl.inherit import resolved

    # the entityDef and its behaviour as their inherit chains give them (an entityDef may name its model, behaviour,
    # inventory and gore container only in its base, as the third ported demon's does)
    entity = resolved(tree, "entitydef", eternal_entity)
    if entity is None:
        raise ValueError(f"demon {demon!r}: its Eternal entityDef {eternal_entity} is not in its closure")
    e = entity.get("edit") if entity.get("edit") is not None else entity
    behavior = resolved(tree, "aibehavior", _scalar(e, "aiEditable", "behaviors", "decl"))
    if behavior is None:
        raise ValueError(f"demon {demon!r}: the behaviour its entityDef names is not in its closure")
    comps = [unquote(c.scalar("componentDecl")) for c in
             (e.find("aiConstants", "components", "ptr").children if e.find("aiConstants", "components", "ptr") else [])
             if c.is_block and c.scalar("componentDecl")]
    wave = next((c for c in comps if c.startswith("aicomponent/waveblast/")), "")
    weapon = equipped(entity)
    names = from_eternal(demon, eternal_entity, recipe, entity, behavior,
                         tree("aicomponent_waveblast", wave) if wave else None,
                         tree("weapon", weapon) if weapon else None)
    slot, seen, name = "", set(), weapon
    while name and name not in seen and not slot:
        seen.add(name)
        w = tree("weapon", name)
        if w is None:
            break
        slot = _scalar(w.get("edit") if w.get("edit") is not None else w, "equipSlot")
        name = _scalar(w, "inherit")
    editor = {}
    twitch = names.twitch
    paingraph = names.paingraph
    attachment = names.weapon_md6
    table = recipe.get("animlayer_table")
    if table:
        from mounts.sdk.core import paths as P
        import json

        path = P.resolve(table, demon)
        if path.is_file():
            layer = json.loads(path.read_text(encoding="utf-8"))
            editor = layer.get("editor") or {}
            if weapon and not attachment:
                base = resolved(tree, "weapon", weapon)
                model = _scalar(base, "edit", "thirdPersonMD6") if base else ""
                if model and model in layer.get("md6def_sources", ()):
                    attachment = _strip(model, "md6def/")
            # animation.build writes twitchPain under the actor's decl_stem.
            # An unrelated decl may already own the source basename.
            if layer.get("twitch_pain") and layer.get("decl_stem"):
                twitch = layer["decl_stem"]
            if paingraph and layer.get("pain_graph") == "aipaingraph/" + paingraph and layer.get("decl_stem"):
                paingraph = layer["decl_stem"]
    return dataclasses.replace(names, weapon_slot=slot, weapon_md6=attachment, twitch=twitch, paingraph=paingraph,
                               extra={"editor": editor, "source_twitch": names.twitch})


def equipped(entity: Node) -> str:
    """The starting weapon the entityDef equips (startSlot EQUIPPED), else its first."""
    e = entity.get("edit") if entity.get("edit") is not None else entity
    items = [c for c in (e.find("startingInventory").children if e.find("startingInventory") else [])
             if c.key.startswith("item[")]
    for item in items:
        if unquote(item.scalar("startSlot") or "") == "EQUIPPED":
            return unquote(item.scalar("inventoryDecl"))
    return unquote(items[0].scalar("inventoryDecl")) if items else ""
