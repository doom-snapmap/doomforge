"""Every field of a demon's Eternal gore decls the port does not carry, dropped with its own reason (R-GV1).

The gore pass reads its Eternal wound and container decls tracked (doomforge.eternal.read.gore), so the coverage
ledger credits each field to the rule that carries it: the wound conversion (graph.convert_wound and
convert_event_wound: flags, type, threshold, hit group, kits, spray condition and tag, sound, pieces), the mask bake
(the emitter's gore stage: woundMasks), the kits a wound hides (build: disableMeskKits), the requested pain
(rules.gore.pains) and the rest. What no rule carries is dropped here, one reason per field, instead of sitting under
a package's blanket acceptance:

- **a wound the port does not convert** (no container of the demon lists it and no carried kill opens it, or 2016
  cannot reach it: graph.Reach): the whole decl, with the reason the conversion gives;
- **a field of a converted wound** 2016's wound has no use for, or that the platform borrows from DOOM 2016
  (docs/PLATFORM.md: blood colour and decals, the death burn-away): ``WOUND_DROPS``;
- **a field of a gore container**: 2016 has no gore container (its goreGraph holds the wounds and the fx decl the port
  writes from it): ``CONTAINER_DROPS``.

Keyed on Eternal's field names, never on a demon. A key both dropped here and read by a rule counts as carried.
"""

from __future__ import annotations

# (key, or the block whose every field it covers) -> why the port does not carry it, for a wound it converts
WOUND_DROPS = {
    "edit.damageRequirements.damageRange.maxRange":
        "Eternal's upper damage bound of a wound: DOOM 2016's wound has a lower threshold only "
        "(totalDamageRequiredToGore, carried from minRange)",
    "edit.visuals.bloodPool":
        "the wound's blood pool decal: blood colour and decals are borrowed from DOOM 2016 (docs/PLATFORM.md)",
    "edit.visuals.goreSpray.decalParms":
        "the spray's blood decals: blood colour and decals are borrowed from DOOM 2016 (docs/PLATFORM.md)",
    "edit.visuals.goreSpray.coneAngle":
        "the spray's decal throw (its cone): blood colour and decals are borrowed from DOOM 2016 (docs/PLATFORM.md)",
    "edit.visuals.goreSpray.dist":
        "the spray's decal throw (its reach): blood colour and decals are borrowed from DOOM 2016 (docs/PLATFORM.md)",
    "edit.visuals.goreSpray.sizeVariance":
        "the spray's decal size variance: blood colour and decals are borrowed from DOOM 2016 (docs/PLATFORM.md)",
    "edit.visuals.goreSpray.secondsBetweenSprays":
        "the spray's decal repeats (their interval): blood colour and decals are borrowed from DOOM 2016 "
        "(docs/PLATFORM.md)",
    "edit.visuals.goreSpray.totalTimeInSeconds":
        "the spray's decal repeats (their duration): blood colour and decals are borrowed from DOOM 2016 "
        "(docs/PLATFORM.md)",
    "edit.effects.fxToStop":
        "the condition a wound stops, FX_START_DEATH_2 on the ported demons: the death burn-away, borrowed from "
        "DOOM 2016 (docs/PLATFORM.md; build.carry_wound_starts)",
    "edit.visuals.clippingSphereTime":
        "the time Eternal's clipping spheres take to cut: DOOM 2016's wound has no such time, and the port cuts by "
        "the baked masks, its spheres only say where a hit lands",
    "edit.visuals.hideRenderModel":
        "Eternal hides the whole render model for this wound: the port hides the surfaces the baked masks cut "
        "(wound_hides) and shows the wound's kits, the same drawing",
    "edit.excludeWounds":
        "the wounds an open wound closes in Eternal: DOOM 2016's wound has no exclusions, so a wound it excludes can "
        "still open in the port (each kill opens Eternal's own set of wounds)",
    "edit.hitTestGroupsToSwap":
        "the hit-test groups Eternal swaps when the wound opens: DOOM 2016's wound swaps none, so the lost part's hit "
        "groups stay",
    "edit.weaponSpecificOverride.item[*].type":
        "the player weapon a wound override is for: DOOM 2016's wound has no per-weapon override; the port opens the "
        "wound the hit's gore type reaches (graph.Reach reads the override's wound)",
    "edit.weaponSpecificOverride.num":
        "the count of a wound's per-weapon overrides: DOOM 2016's wound has none (graph.Reach reads each override's "
        "wound)",
    "edit.bypassOldUnwrap":
        "Eternal's switch between its two wound mask unwraps: DOOM 2016 has no wound masks, the port cuts from the "
        "baked masks themselves (rules.gore.masks)",
    "edit.behaviorOverrides":
        "Eternal's weak-point gore behaviours for a wound (the player weapons' turret behaviours): DOOM 2016's "
        "weapons have none to swap, and a port changes no player weapon",
    "edit.overridePropertyFlags":
        "the size flags of Eternal's destructible override properties (the frozen look's ice shards): the frozen "
        "look is an Eternal weapon's (the ice bomb), which DOOM 2016 does not have",
    "edit.damageGroupWeakpointToDisable":
        "the wound clears this actor's weak-point group; 2016's softTarget flag is shared by every actor of its decl",
    "edit.highlightGroupToDisable":
        "the weak point's highlight group a wound clears: DOOM 2016 has no weak-point highlight",
    "edit.targetingGroupToDisable":
        "the auto-aim targeting group a wound clears: DOOM 2016's auto-aim has no targeting groups",
    "edit.damageRequirements.armorBasedWound":
        "Eternal's armour-based wound (it opens on armour damage): DOOM 2016's demons have no armour",
    "edit.destructibles.item[*].stat":
        "a player stat a destructible counts (weak points disabled): DOOM 2016 has no such stat",
    "edit.destructibles.item[*].requiredDamageForStat":
        "the weapon mod a destructible's stat needs: DOOM 2016 has no such stat",
    "edit.woundDamageUpgradeScalars":
        "player weapon upgrades' weak-point damage scale: DOOM 2016 has none of these upgrades",
    "edit.effects.screenShake":
        "the screen shake and controller rumble a wound starts in Eternal: DOOM 2016's wound starts none",
    "edit.requestedPainType":
        "the pain a wound requests: rules.gore.pains carries it when the wound opens on the living demon; this "
        "wound opens only on a dead body, or asks a death (PAIN_DEATH), which the damage gives",
    "edit.damageRequirements.damageRange.minRange":
        "the damage a wound needs, where the port opens the wound by an event (a kill's or the signature death's) "
        "and not by damage",
    "edit.damageRequirements.woundHitGroup":
        "the hit group a wound is struck on, where the port opens the wound by an event (a kill's or the signature "
        "death's) and not by a hit",
    "edit.contextFlagsToSet":
        "the AI context flag a wound sets in Eternal: DOOM 2016's wound sets none, the brain reads the wound itself "
        "(IsWoundActive, e:wounds_open)",
}

# (key or block) -> why, for a gore container's field
CONTAINER_DROPS = {
    "edit.bloodPools":
        "a blood pool decal of a container no graph of the port takes (a graph takes its container's pools merged "
        "over ai_default's: graph._merged_pools): blood colour and decals are borrowed from DOOM 2016 "
        "(docs/PLATFORM.md)",
    "edit.damageSplatterDecals":
        "a damage splatter decal of a container no graph of the port takes: blood colour and decals are borrowed "
        "from DOOM 2016 (docs/PLATFORM.md)",
    "edit.confettiCheatCodeOverride":
        "Eternal's cheat-code confetti gibs: a campaign cheat DOOM 2016 does not have",
    "edit.overrideProperties":
        "Eternal's destructible override properties (the frozen look's ice shards): the frozen look is an Eternal "
        "weapon's (the ice bomb), which DOOM 2016 does not have",
    "edit.signatureDeaths":
        "the state Eternal's signature death plays on the container's model: DOOM 2016 has no gore container; the "
        "port carries the signature wound and its gore entity (build: the signature subgraph)",
    "edit.fxDecl":
        "the effects decl of a container no graph of the port is built from (a gore entity's or another variant's "
        "own container): each graph of the port takes the fx decl of the container it is built from",
    "inherit":
        "the parent of a container no graph of the port is built from (a gore entity's or another variant's own "
        "container)",
    "edit.wounds":
        "the wound list of a container no graph of the port is built from (a gore entity's or another variant's own "
        "container): each graph of the port lists the wounds of the container it is built from",
    "edit.useOldUnwrap":
        "Eternal's switch between its two wound mask unwraps: DOOM 2016 has no wound masks, the port cuts from the "
        "baked masks themselves (rules.gore.masks)",
    "edit.meshKits":
        "the container's own mesh kits: DOOM 2016 has no gore container; the md6Def's kits are the model's "
        "(rules.model.kits)",
    "edit.skeletonModel":
        "the container's skeleton model: DOOM 2016 has no gore container; the model's skeleton is its md6Def's",
}


def _paths(tree, key: str) -> list[str]:
    """The tree's concrete key paths the key names (``item[*]`` stands for each item: ``item[0]``, ``item[1]``...)."""
    parts = key.split(".")
    out: list[str] = []

    def walk(node, i, path):
        if i == len(parts):
            out.append(".".join(path))
            return
        want = parts[i]
        for c in node.children or []:
            if c.key == want or (want == "item[*]" and c.key.startswith("item[")):
                walk(c, i + 1, path + [c.key])

    walk(tree, 0, [])
    return out


def account(ctx, wound_trees: dict, folder: str | dict[str, str], ported: set, why_not: dict, containers: dict) -> int:
    """Record each omitted field against its source declaration and return the count.
    Wound source names come from the container or a caller's shared folder."""
    from mounts.sdk.core.ledger import untracked

    sources = {name: folder + name for name in wound_trees} if isinstance(folder, str) else folder
    n = 0
    with untracked():           # looking for a key is not carrying it
        for leaf, tree in sorted(wound_trees.items()):
            src = f"gorewounds/{sources[leaf]}"
            if leaf not in ported:
                reason = why_not.get(leaf) or "no gore container of the demon lists the wound and no carried kill opens it"
                ctx.drop("", "gorewounds", "", None, src, f"a wound the port does not convert: {reason}")
                n += 1
                continue
            for key, reason in WOUND_DROPS.items():
                for path in _paths(tree, key):
                    ctx.drop("", "gorewounds", path, None, src, reason)
                    n += 1
        for name, tree in sorted(containers.items()):
            src = f"gorecontainer/{name}"
            for key, reason in CONTAINER_DROPS.items():
                for path in _paths(tree, key):
                    ctx.drop("", "gorecontainer", path, None, src, reason)
                    n += 1
    return n
