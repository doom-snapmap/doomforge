"""The Enemy kind: what an enemy is made of, and every surface of DOOM 2016 it has to meet.

FACETS are the parts of a package of kind "enemy". SURFACES is the checklist: each thing the
engine or SnapMap's editor does with a demon, who answers it for a ported demon, and how far that
is proven. ``who``:

    engine   DOOM 2016 does it itself, because the demon spawns through the stock paths (its
             Toybox row inherits demons/demon_base, so it is an idPlaceableSnapAIEncounter)
    emit     the emit pipeline writes the decls or assets that make it work
    lua      the script SDK Snapmap+ ships does it at run time (enemy, enemy_snapmap,
             enemy_locomotion: the product's src/sdk/lua), with the mod's Eternal layer on top
    brain    the demon's converted FSM and its classes decide it

``proof``: live (measured in the game: the probe's numbers, enemy_probe.lua, or a capture), offline
(tests only), stated (follows from the engine's code as read, not yet seen), partial (measured and
found short; the note says how), open (not done). "It ran without a script error" is not live: the
first ported demon's brain ran clean for weeks while its rockets left from its feet. A surface is live only when
the audit (python -m doomforge.eternal.audit) shows its source rows emitted and the probe shows the numbers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from mounts.sdk.core.package import REPO, Package


FACETS = {
    "identity": "name, description, strings, AI type, monster type, score, budget",
    "body": "models, skeletons, materials, virtual textures on the mod's own board",
    "motion": "animation clips, the animWeb, turns, traversals, IK, locomotion modes",
    "voice": "sound bank, sound events, voice-over",
    "combat": "weapons, projectiles, damage, beams and lasers, melee, components, weak points",
    "reactions": "pain, twitch, stagger, glory kills, death, gore wounds, gibs, ragdoll",
    "mind": "the combat FSM, its classes, positioning, targeting, tokens, perception",
    "editor": "the Toybox row, icon, description, properties, inputs and outputs",
}

# locomotion modes a package may name under facets.motion.locomotion
LOCOMOTION = {
    "ground": ("lua", "live", "the engine's own navigation (move_to, path_points); what every 2016 demon uses"),
    "perch": ("lua", "open", "discrete spots on walls and ceilings reached by a traversal clip, held by the "
                             "script; DOOM Eternal's hangouts (enemy_locomotion.lua)"),
    "fly": ("engine", "offline", "Dark Ages air movement and flight parameters bind to the native 2016 flyer"),
}


@dataclass(frozen=True)
class Surface:
    area: str
    name: str
    who: str
    proof: str
    note: str = ""


SURFACES = (
    # ---- the editor: Toybox and the placed object
    Surface("editor", "Toybox row under the mod's category", "emit", "live"),
    Surface("editor", "Toybox icon", "emit", "open", "rendered from the live game per tile"),
    Surface("editor", "Toybox description", "emit", "open"),
    Surface("editor", "object in the editor (model, selection, Object mode)", "emit", "partial",
            "the preview draws the wound layer on the undamaged body (2026-11-11 capture)"),
    Surface("editor", "demon budget and module limits", "engine", "stated"),
    # ---- properties of demons/demon_base
    Surface("property", "displayName", "engine", "stated"),
    Surface("property", "hideOnStart", "engine", "stated", "the spawn request carries it"),
    Surface("property", "teleportSpawn", "engine", "live", "entrance held in state 1, revealed in state 2"),
    Surface("property", "encounterMods.healthMod", "engine", "live", "half max health at spawn on both encounter routes"),
    Surface("property", "encounterMods.damageMod", "engine", "live", "0.25 to 2.0 scales scripted melee and projectile splash eightfold"),
    Surface("property", "spawnBehavior", "lua", "live", "hunt and Defend live, ambush offline"),
    Surface("property", "gameTeam", "lua", "live", "the engine sets the demon's team; the SDK picks enemies by it"),
    Surface("property", "conductorManaged", "engine", "stated"),
    Surface("property", "onlyDieFromGK", "engine", "live", "false permits lethal damage from an opposing AI"),
    Surface("property", "staggerEnabled", "engine", "live", "enabled at spawn, disabled by action"),
    Surface("property", "staggerPercentageOverride", "engine", "stated"),
    # ---- SnapMap outputs of the placed demon
    Surface("output", "On Spawned (listener/ai/spawned)", "engine", "live"),
    Surface("output", "On Killed (listener/ai/killed)", "engine", "live"),
    Surface("output", "On Damaged (listener/ai/damaged)", "engine", "live"),
    Surface("output", "On Health Percentage Reached", "engine", "live"),
    # ---- SnapMap inputs
    Surface("input", "Hide / Show", "engine", "live", "movement and attacks suspend until Show"),
    Surface("input", "Follow Path", "engine", "live", "native approach followed by scripted combat control"),
    Surface("input", "Teleport To", "lua", "live", "Defend pursues from the new anchor after displacement"),
    Surface("input", "Remove", "engine", "stated"),
    Surface("input", "Set POI / Remove POI", "engine", "stated"),
    Surface("input", "Hurt (action/player/hurt)", "engine", "stated"),
    Surface("input", "Heal (action/ai/heal)", "engine", "stated"),
    Surface("input", "Apply Buff", "engine", "live", "health retains the deficit, damage reaches the target feedback ring"),
    Surface("input", "Set Stagger Enabled / Disabled", "engine", "live", "disable transition observed"),
    # ---- other SnapMap logic that meets demons
    Surface("logic", "Spawn Encounter / conductor spawning the demon", "emit", "live", "single-actor encounter node and placement"),
    Surface("logic", "AI filters and iterators (by type, by team)", "emit", "stated",
            "a spawn type of its own per map (the SnapMap contract's conductor row; the product assigns it)"),
    Surface("logic", "Script node input and output", "lua", "live"),
    Surface("logic", "any SnapMap event heard or fired by script", "lua", "live", "on.signal, e:signal"),
    # ---- the engine's AI
    Surface("ai", "spawn through the engine's encounter path", "engine", "live"),
    Surface("ai", "navigation on the ground", "engine", "live", "move_to, path_points, find_position"),
    Surface("ai", "perception and enemy choice", "lua", "live", "the engine gives a script-driven demon no enemy"),
    Surface("ai", "decision making", "brain", "live"),
    Surface("ai", "target loss and reacquisition", "lua", "live", "native behavior handoff and return to ExecuteDoomscript"),
    Surface("ai", "Defend leash", "lua", "live", "512 units for a travel goal and attack root motion on clear ground"),
    Surface("ai", "equipment hologram senses", "engine", "live", "no decoy entry in either list in the sampled co-op arenas"),
    Surface("ai", "turning on the spot with the source clips", "lua", "partial",
            "probe 2026-11-11: fires with its enemy 45 to 72 degrees off its facing"),
    Surface("ai", "upper-body and weapon aim (the source fkGraph, focus tags)", "emit", "open",
            "no fkGraph emitted; 41 of 54 aim rows dropped (audit)"),
    Surface("ai", "walls and ceilings", "lua", "open", "perch locomotion"),
    Surface("ai", "flight", "engine", "offline", "source flight component and airborne Toybox placement"),
    Surface("ai", "attack tokens shared by the map's demons", "brain", "offline"),
    # ---- combat
    Surface("combat", "projectiles fired from tags, steered", "lua", "partial",
            "probe 2026-11-11: every launch starts at the demon's origin and is then placed on the tag"),
    Surface("combat", "effects on model tags (blade, muzzle flash, feet, wounds)", "emit", "partial",
            "audit: the blade model is dropped and two tags the fx name are not defined"),
    Surface("combat", "beams and lasers", "lua", "live"),
    Surface("combat", "melee", "brain", "live"),
    Surface("combat", "damage, radius damage, explosions", "lua", "live"),
    Surface("combat", "weak points and weapon loss", "lua", "offline", "cannon break not reached live"),
    # ---- reactions
    Surface("reaction", "pain reactions through the engine's pain cycle", "engine", "live",
            "held twitch, stun loop and stagger vulnerable on both renderers"),
    Surface("reaction", "co-op BFG tendril", "lua", "live", "arc damage, stun and BFG death fade"),
    Surface("reaction", "stagger and glory kill", "engine", "open", "sync-melee clips emitted, not seen live"),
    Surface("reaction", "death through the engine's dying cycle", "engine", "live",
            "measured fade and retirement of persistent bodies, immediate explosion for the Lost Soul"),
    Surface("reaction", "summon retirement", "lua", "live", "Elemental child can fight independently after parent death"),
    Surface("reaction", "gore wounds and gibs", "emit", "partial", "wound decls emitted; gore chunk meshes warn at load"),
    Surface("reaction", "ragdoll and body", "emit", "open", "not seen live"),
    # ---- look and sound
    Surface("look", "model, skeleton, animation", "emit", "partial",
            "skeleton and tags equal the source; 109 clips and 310 of their events are not emitted (audit)"),
    Surface("look", "particles as the source draws them", "emit", "partial",
            "66 stages rebuilt from core values; size, colour and motion curves dropped (audit)"),
    Surface("look", "lit textures from the mod's own board, stock demon shader", "emit", "live"),
    Surface("sound", "sound bank and events", "emit", "open", "emitted, not heard"),
)


def surfaces(area: str | None = None) -> list[Surface]:
    return [s for s in SURFACES if area is None or s.area == area]


# ---- the brain: which classes a graph names and which the SDK implements ---------------------

# ---- checking a package -------------------------------------------------------------------------

def check(pkg: Package, *, read_source: bool = True) -> dict:
    """What the workbench can verify about an enemy package. Returns
    {"problems": [sentences], "facets": {name: status}, "brain_gap": {...} | None,
     "locomotion": [(mode, who, proof)]}; a problem is something stated that is not so."""
    from mounts.sdk.core import sources
    problems: list[str] = []
    if pkg.target.get("game") not in sources.TARGETS:
        problems.append(f"target.game is {pkg.target.get('game')}; the workbench ports to {', '.join(sources.TARGETS)}.")
    try:
        game = sources.source(pkg.source["game"])
    except sources.SourceError as e:
        problems.append(str(e))
        game = None
    for name in pkg.facets:
        if name not in FACETS:
            problems.append(f"facets.{name} is not a facet of an enemy; the facets are {', '.join(FACETS)}.")
    facets = {name: (pkg.facets[name].status if name in pkg.facets else "open") for name in FACETS}
    for name, facet in pkg.facets.items():
        for key in ("recipe", "closure", "plan", "sound", "entry", "spec"):
            ref = facet.get(key)
            if isinstance(ref, str) and facet.status == "ported" and not pkg.resolve(ref).exists():
                problems.append(f"facets.{name}.{key} names {ref}, which does not exist.")
    locomotion = []
    motion = pkg.facet("motion")
    for mode in (motion.get("locomotion", ["ground"]) if motion else []):
        if mode not in LOCOMOTION:
            problems.append(f"facets.motion.locomotion names {mode}; the modes are {', '.join(LOCOMOTION)}.")
        else:
            locomotion.append((mode, LOCOMOTION[mode][0], LOCOMOTION[mode][1]))
    gap = None
    mind = pkg.facet("mind")
    if mind and mind.get("graph") and read_source and game is not None:
        try:
            gap = game.brain_gap(game.read_decl(mind.get("graph")), decl_name=Path(mind.get("graph")).stem,
                                 spec=pkg.resolve(mind.get("spec")) if mind.get("spec") else None)
        except sources.SourceError as e:
            problems.append(f"facets.mind.graph: {e}")
        if gap and mind.status == "ported":
            count = sum(len(v) for v in gap.values())
            problems.append(f"facets.mind says ported, but its graph names {count} class(es) "
                            "the source game's behaviour library does not implement.")
    return {"problems": problems, "facets": facets, "brain_gap": gap, "locomotion": locomotion}


# ---- the Weapon kind: facets, surfaces, and validation -----------------------------------------

WEAPON_FACETS = {
    "identity": "name, description, strings, weapon selection group, weapon family",
    "view_model": "first-person weapon mesh, skeleton, materials, textures, tags, submesh visibility",
    "world_model": "third-person weapon mesh, skeleton, body kits, pickup static model",
    "motion": "first-person weapon clips, hands clips retargeted onto 2016, two-model hands subweb",
    "fire_modes": "primary and secondary fire decls, flat mod variants, charge, heat, burst, spin",
    "projectiles": "ammo decls, projectile decls and entities, damage decls, hitscan tracers, casings",
    "voice": "sound bank, sound events, Wwise switch flattening",
    "hud": "weapon and mod icons, reticle decls and styles",
    "pickup": "propitem, pickup entityDef, Toybox row, editor weapon-picker row",
}

WEAPON_SURFACES = (
    # ---- hands binding and first-person animation (G1)
    Surface("hands_prop", "1P weapon prop on hands md6Def (right_hand / righthandattach)", "emit", "offline",
            "carrier md6Def listed in gameplay/carriers.json attachment_tags"),
    Surface("hands_subweb", "two-model 1P hands animWeb subweb fragment", "emit", "offline",
            "decls/hands_subweb/<subweb>.decl listed in gameplay/carriers.json hands_subwebs"),
    Surface("hands_subweb", "hands clips retargeted onto 2016 hands skeleton", "emit", "offline",
            "model index 0 retargeted via rules/model/retarget.py"),
    Surface("hands_subweb", "weapon clips and frame events on model index 1", "emit", "offline",
            "weapon md6Def events carried; missing source clips degraded cleanly"),
    # ---- pickup and editor picker
    Surface("pickup_row", "propitem decl binding pickup to weapon decl", "emit", "offline",
            "inventoryDecl points at the mod's flat weapon decl"),
    Surface("pickup_row", "pickup entityDef and spawner with world/pickup model", "emit", "offline",
            "useableComponentDecl -> propitem -> weapon decl"),
    Surface("pickup_row", "Toybox weapon tile (snapEditorEntityDef)", "emit", "offline",
            "inherits weapons/weapon_base with preview icon and display strings"),
    Surface("picker_row", "editor weapon-picker row (weapon_inspector.decl)", "emit", "offline",
            "appended to descriptionList, validInventoryItems, and displayNames"),
    # ---- fire modes, projectiles, mesh, HUD, audio
    Surface("fire", "primary and secondary fire modes as flat 2016 weapon decls", "emit", "offline",
            "upgrade/perk chains flattened into secondaryFireDecl variants"),
    Surface("fire", "projectiles, ammo pools, damage decls, and shell casings", "emit", "offline",
            "player-side builders keep sharedAmmoPoolDecl, heatInfo, and spinny parms"),
    Surface("mesh", "per-mod 1P and 3P surface visibility (showHideMeshInfo)", "emit", "offline",
            "translated from Eternal showHideMeshInfo[3rd] and 3P Body kits"),
    Surface("hud", "weapon and mod HUD icon materials and reticle decls", "emit", "offline",
            "guiblend icon materials and mapped 2016 reticle styles"),
    Surface("sound", "sound bank with Wwise switch flattening and player cues", "emit", "offline",
            "deterministic player/default branch selection recorded in sound report"),
)


def weapon_surfaces(area: str | None = None) -> list[Surface]:
    return [s for s in WEAPON_SURFACES if area is None or s.area == area]


def check_weapon(pkg: Package, *, read_source: bool = True) -> dict:
    """What the workbench can verify about a weapon package. Returns
    {"problems": [sentences], "facets": {name: status}, "brain_gap": None, "locomotion": []}."""
    from mounts.sdk.core import sources
    problems: list[str] = []
    if pkg.target.get("game") not in sources.TARGETS:
        problems.append(f"target.game is {pkg.target.get('game')}; the workbench ports to {', '.join(sources.TARGETS)}.")
    try:
        sources.source(pkg.source["game"])
    except sources.SourceError as e:
        problems.append(str(e))
    for name in pkg.facets:
        if name not in WEAPON_FACETS:
            problems.append(f"facets.{name} is not a facet of a weapon; the facets are {', '.join(WEAPON_FACETS)}.")
    facets = {name: (pkg.facets[name].status if name in pkg.facets else "open") for name in WEAPON_FACETS}
    for name, facet in pkg.facets.items():
        for key in ("recipe", "closure", "plan", "sound", "entry", "spec"):
            ref = facet.get(key)
            if isinstance(ref, str) and facet.status == "ported" and not pkg.resolve(ref).exists():
                problems.append(f"facets.{name}.{key} names {ref}, which does not exist.")
    return {"problems": problems, "facets": facets, "brain_gap": None, "locomotion": []}


@dataclass(frozen=True)
class KindSpec:
    """One package kind: its facets, target-game surface checklist, and validator."""
    name: str
    FACETS: dict[str, str]
    SURFACES: tuple[Surface, ...]
    surfaces: object
    check: object


ENEMY_KIND = KindSpec("enemy", FACETS, SURFACES, surfaces, check)
WEAPON_KIND = KindSpec("weapon", WEAPON_FACETS, WEAPON_SURFACES, weapon_surfaces, check_weapon)
KINDS: dict[str, KindSpec] = {
    "enemy": ENEMY_KIND,
    "weapon": WEAPON_KIND,
}


def get_kind(name: str) -> KindSpec | None:
    return KINDS.get(name)
