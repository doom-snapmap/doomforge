"""DOOM 2016 decl trees: the type folders, the executable's own key and enum facts the key gate holds a decl to, and the small tree builders (split from the Eternal decl translation, DFC; moved verbatim)."""

from __future__ import annotations

from mounts.sdk.core.decl.decltext import Node, fmt, norm, num, quote, unquote, write


# 2016 decl type -> its folder under generated/decls (as the installed index spells it)
TYPE_FOLDER = {
    "aiEvent": "aievent", "actorModifier": "actormodifier",
    "entityDef": "entitydef", "damage": "damage", "projectile": "projectile", "weapon": "weapon",
    "ammo": "ammo", "fx": "fx", "particle": "particle", "ribbon": "ribbon", "aiBehavior": "aibehavior",
    "aiThreatManagement": "aithreatmanagement", "entityDamage": "entitydamage",
    "snapEditorEntityDef": "snapeditorentitydef", "snapAIEncounter": "snapaiencounter",
    "snapAIScore": "snapaiscore", "explosion": "explosion",
    "projectileImpactEffect": "projectileimpacteffect", "aiComponent_WaveBlast": "aicomponent_waveblast",
    "aiComponent_LaserTargeter": "aicomponent_lasertargeter", "aiMovementGraph": "aimovementgraph",
    "targeting": "targeting", "aiPositioningParms": "aipositioningparms",
    "goreGraph": "goregraph", "gorewounds": "gorewounds", "articulatedFigure": "articulatedfigure",
    "breakable": "breakable", "table": "table",
    "fkGraph": "fkgraph", "trackingParms": "trackingparms", "aiTurnParms": "aiturnparms", "codex": "codex",
    "impactSounds": "impactsounds", "syncInteractions": "syncinteractions",
}


# Enum words the installed decls never write at a key but the executable's enum
# tables hold and its code accepts (TY10, .local/shared-ghidra/ty10-*): the
# aiMonsterType_t name table at Vulkan 0x1434d73a0 (AI_MONSTER_GENERIC = 1, the
# value idAI2 reports with no behaviour decl) and traversalMonsterType_t
# TRAVERSALMONSTERTYPE_NONE = 11 (TraversalMonsterTypeToTraversalFlags returns no
# traversal flags for it without error, Vulkan 0x1403640f0).
EXE_ENUMS = {
    ("aiBehavior", "edit.monsterType"): {"AI_MONSTER_GENERIC"},
    ("aiBehavior", "edit.traversalBehaviors.traversalMonsterType"): {"TRAVERSALMONSTERTYPE_NONE"},
    ("aiBehavior", "edit.weaponSlot"): {"EQUIP_LEFT_HAND"},
    # idDeclInventory.holsterSlot is equipSlot_t (idlib.h, 26421).
    # The left hip is slot 5 in 2016's enumvals.hpp, absent from stock weapon examples.
    ("weapon", "edit.holsterSlot"): {"EQUIP_HOLSTER_HIP_LEFT"},
}


# Keys no installed decl writes that the executable's type info declares and its code reads:
# idDeclAIBehavior.weaponSlot (equipSlot_t at +300; SCF2: the AI think fires only from that hand,
# decl constructor default the right hand, Vulkan 0x1406D1E17).
EXE_KEYS = {("aiBehavior", "edit.weaponSlot"), ("aiBehavior", "edit.traversalBehaviors.traversalSubwebName")}
# idAIEditable.tempMemoryData is an idList<stringIntegerTuple_t>. Its reflected int value defaults to zero.
EXE_KEYS.add(("entityDef", "edit.aiEditable.tempMemoryData.item[].value"))
# SDPSReaction_t.stimulusScale (float at +8, reference/idlib_schema.json; idlib.h line 39500): no installed threat
# decl writes it, and the damage fill reads it (VK FUN_1406E05A0 under the 2016 Damage_Calculate 0x1403FB1D0: the
# first row of the hit decl's mapping whose need is below the stagger bucket gives the scale; R-GAPS-B gap 1)
EXE_KEYS |= {("aiThreatManagement", f"edit.{_m}.table.reactions.item[].stimulusScale")
             for _m in ("defaultMapping", "mappings.item[]")}


# SDPSReaction_t.onRecovery_healthFraction (float at +64, idlib.h line 39526) in a damage decl's mapping table: the
# installed threat decls write it in default tables only, the mapping tables hold the same row type
# (idSDPSMapping.table is an idSDPSTable of SDPSReaction_t) and the engine takes it from the row of whichever
# table judged the hit: the chosen row's +0x40 goes to the pending pain record (VK write at 0x140404D21), SetPain
# copies it and EndPain 0x140749F80 sets the health at the stagger's end (read, R-GK2). Live before: a stagger
# from a hit judged by a mapping table left the health where it was; after: back to the fraction.
EXE_KEYS |= {("aiThreatManagement", "edit.mappings.item[].table.reactions.item[].onRecovery_healthFraction")}



def fix_lists(node: Node) -> None:
    """``num`` of each list >= highest item index + 1 (sparse Eternal lists keep their indices)."""

    for child in node.children or ():
        if child.is_block:
            fix_lists(child)
    items = [c for c in node.children or () if c.key.startswith("item[") and c.key.endswith("]")]
    n = node.get("num")
    if items and n is not None and not n.is_block:
        top = max(int(c.key[5:-1]) for c in items) + 1
        n.value = str(max(top, int(num(n.value) or 0)))


def block(key: str, *children: Node, eq: bool = True) -> Node:
    return Node(key, children=list(children), eq=eq)


def kv(key: str, value) -> Node:
    return Node(key, str(value))


def q(text: str) -> str:
    return quote(text)
