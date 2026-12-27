"""What a living wound does to DOOM 2016's injury system: the damage groups a demon must survive losing.

DOOM 2016 (build 13954591, Vulkan; read): when a wound shows on a living AI (idGoreComponent::ShowWound VK 0x1409021C0
calls the owner's vtable +0x908, idAI2 VK 0x1403FE810), the AI updates its injury for each damage group the wound
names (VK 0x140405270). The group's gore level is the highest of its shown and pending wounds' types: LIMBLOSS
GORELEVEL_DISMEMBERED (5), REALLY_BIG_WOUND 4, BIG_WOUND 3, SMALL_WOUND 2. The group's ``goreLevelInfo`` rows of its
entityDamage decl (``damageGroupGoreLevelInfo_t``: goreLevel, causesInjury, triggerNonInjuryPain, causesDeath) say
what each level does; a group with no row at all kills the AI at level 5: ``Damage(behaviour damageBehaviors.
bleedOutDamageDecl, health x 100)`` ("AI is forcibly killed due to injured state shouldDie flag"). That is the
249,422 bleed-out R-LV6 watched when one rocket opened a ported demon's limb-loss wound while it lived.

DOOM Eternal keeps a demon alive through such a wound: a wound written ``WOUND_FLAGS_ALLOW_WHEN_ALIVE`` is one its
gore container opens on the living demon, and its brain reacts to it (``Shared_IsWoundActive``). So each damage
group of a living limb-loss wound gets one row, ``GORELEVEL_DISMEMBERED`` with ``causesDeath = false``: the form of
2016's own Cacodemon arms and legs (``entitydamage/zion/ai/cacodemon/base``: LIMBLOSS wounds allowed alive, a
DISMEMBERED row per group, the demon lives on). A level below 5 has no row and kills nothing either way.

Keyed on the 2016 wounds the gore stage converted from Eternal's (``woundType`` and ``woundFlags`` carried from
Eternal's decl, ``damageRequirements.damageGroups`` from its hit group). Checked on two demons: one limb-loss wound
allowed alive on the second (its cannon), none on the first. Grade: read (2016's code and data); the live check is
the next live owner's.
"""

from __future__ import annotations

from mounts.sdk.core.decl.decltext import Node, unquote

LIMBLOSS = "GORETYPE_LIMBLOSS"
ALIVE = "WOUND_FLAGS_ALLOW_WHEN_ALIVE"
DISMEMBERED = "GORELEVEL_DISMEMBERED"


def _words(node: Node | None, *path: str) -> set[str]:
    v = node.scalar(*path) if node is not None else None
    return set(unquote(v).split()) if v else set()


def survived_groups(wounds: list[Node]) -> list[str]:
    """The damage groups of the living limb-loss wounds among ``wounds`` (2016 gorewounds roots), in first-seen
    order: each must carry a DISMEMBERED gore level that does not kill."""
    out: list[str] = []
    for root in wounds:
        e = root.get("edit")
        if e is None or LIMBLOSS not in _words(e, "woundType") or ALIVE not in _words(e, "woundFlags"):
            continue
        groups = e.find("damageRequirements", "damageGroups")
        for c in (groups.children if groups is not None else []):
            if c.key.startswith("item[") and not c.is_block:
                g = unquote(c.value)
                if g and g not in out:
                    out.append(g)
    return out
