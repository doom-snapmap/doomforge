"""How the Eternal ledger reads a rule's drop: a key gate, a borrow from DOOM 2016, or a rule's written deviation.

Every drop the Eternal rules record names its reason in a sentence (``Ctx.drop``, the md6Def report). The ledger
does not keep a list of items; it only sorts those sentences:

- **gate**: the drop of a mechanical gate, not a rule's decision. The 2016 key gate (``rules/chassis/core.validate``:
  "no 2016 <type> decl writes this key", "2016 writes no such value at this key", "flag words 2016 does not have")
  and a reference to content the closure does not carry ("names Eternal content this mod does not carry"). A gate
  drop leaves the item unhandled unless another rule carries it (the brain reading the value is the usual case).
- **borrow**: a host convention docs/PLATFORM.md names (``BORROWS``): the drop must cite it.
- **deviation**: every other written reason (a rule's sentence, e.g. "multiplayer only"): a written deviation.

``NOT_THE_ENEMY`` names the Eternal decl types that are the game's progression and menus, not the enemy (PLATFORM:
"Fidelity is for what makes the enemy itself"); ``BORROWED_TYPES`` those PLATFORM borrows from DOOM 2016 whole.
Both are keyed on Eternal decl types, never on a demon.
"""

from __future__ import annotations

import re

from mounts.sdk.core.ledger import BORROW, DEVIATION, GATE

GATE_REASONS = (
    re.compile(r"^no 2016 \S+ decl writes this key"),
    re.compile(r"^2016 writes no such value at this key"),
    re.compile(r"^flag words 2016 does not have"),
    re.compile(r"^names Eternal content this mod does not carry"),
    re.compile(r"^no 2016 key$"),
)

# PLATFORM "Fidelity": what is borrowed from DOOM 2016, and the words a rule's drop reason uses for it
BORROWS = {
    "burn-away": re.compile(r"burn[- ]?away|FX_START_DEATH_2|forceStartBurnFade", re.I),
    "radial blur": re.compile(r"radial blur|RADIAL_BLUR", re.I),
    "teleport-in": re.compile(r"teleport", re.I),
    "blood colour and decals": re.compile(r"\bblood\b|splatter|decal", re.I),
    "drops, score, difficulty, demon budget": re.compile(r"\bloot|\bdrops? on a kill|kill score|scoring|difficulty", re.I),
    "the search": re.compile(r"\bsearch\b", re.I),
    "leg and foot solve": re.compile(r"\bleg (?:and foot )?(?:ik|solve|rig)\b", re.I),
    "wetness, crucible, radial blur": re.compile(r"wetness|crucible", re.I),
}
_BORROWED = re.compile(r"borrowed from DOOM 2016|\(borrowed\)|borrowed\b", re.I)

NOT_THE_ENEMY = {
    "tutorialevent": "the campaign's tutorial prompts",
    "warehouseitem": "the campaign's unlock store",
    "demoncard": "the campaign's codex cards (the SnapMap contract reads the codex decl itself)",
    "upgrade": "the player's upgrades",
    "gamemutator": "the campaign's mutators",
    "hint": "the campaign's loading hints",
    "tooltip": "the menus' tooltips",
    "gameitem": "the campaign's inventory items",
    "invasionsettings": "the campaign's demon invasion (multiplayer)",
    "inventoryitem": "the player's inventory",
}
# For weapon packages, upgrade / perk / perkgroups / weaponreticle are in scope (read by rules/weapon/variants.py).
NOT_THE_WEAPON = {
    k: v for k, v in NOT_THE_ENEMY.items() if k not in ("upgrade", "gameitem", "inventoryitem")
}
BORROWED_TYPES = {
    "scoringitem_demon": "kill score (docs/PLATFORM.md: borrowed from DOOM 2016)",
    "lootdropcomponent": "drops on a kill (docs/PLATFORM.md: borrowed from DOOM 2016)",
}


# Fields Eternal's decl editor keeps for itself, keyed on Eternal's own field names (inferred from their place: each
# sits beside the field the game reads): a particle value's ``editCalcType`` beside its ``calcType``; a graph node's
# ``position`` on the editor's canvas. Not the enemy's data: dropped as a written deviation.
EDITOR_ONLY = {"editCalcType": "the particle editor's view of a value (its calcType is the field the game reads)"}
GRAPH_TYPES = {"attackgraph", "factiongraph", "aimovementgraph", "aidamagestategraph", "aipaingraph", "fkgraph",
               "goregraph", "aivignettegraph"}

# Source component fields carried into the package's Lua table without a native or scripted consumer.
_COMPONENT_DROPS = {
    "edit.electricGridInfo.gridDamage": "the converted state machine has no electric-grid action to apply this damage",
    "edit.grenadeLauncherInfo.grenadeEntityDef": "the throw state selects the projectile and its clip event launches it; the separate component selection is unused",
    "edit.plasmaMineDecelDistance": "the converted plasma slug uses the projectile decl's flight speed; the prototype's mine deceleration is not reproduced",
    "edit.plasmaMineMinSpeed": "the converted plasma slug uses the projectile decl's flight speed; the prototype's mine speed floor is not reproduced",
    "edit.plasmaMineDecls": "the weapon's ammo selects its projectile; the prototype's separate mine registry is not reproduced",
    "edit.plasmaPingSound": "the prototype's warning ping is not triggered by 2016's projectile or the converted state machine",
}


def unread_component(source: str, key: str, value: str | None) -> str | None:
    if not source.startswith("aicomponent_"):
        return None
    if key == "edit.laserPinpoint_flickers" and value == "0":
        return "the source disables pinpoint flicker; the 2016 targeter draws a steady ribbon"
    for path, reason in _COMPONENT_DROPS.items():
        if key == path or key.startswith(path + "."):
            return reason
    return None


def editor_only(decl_type: str, key: str) -> str | None:
    """Why a field is Eternal's editor's own, or None."""
    parts = key.split(".")
    leaf = parts[-1]
    if leaf in EDITOR_ONLY:
        return EDITOR_ONLY[leaf]
    if decl_type in GRAPH_TYPES and "position" in parts[:-1] and leaf in ("x", "y"):
        return "a graph node's place on Eternal's editor canvas"
    return None


def category(reason: str) -> str:
    """gate, borrow or deviation for a rule's drop reason."""
    text = reason or ""
    if any(rx.search(text) for rx in GATE_REASONS):
        return GATE
    if _BORROWED.search(text) or any(BORROWS[b].search(text) for b in ("burn-away", "radial blur", "teleport-in")):
        return BORROW
    return DEVIATION


__all__ = ["GATE_REASONS", "BORROWS", "NOT_THE_ENEMY", "BORROWED_TYPES", "EDITOR_ONLY", "editor_only", "category"]
