"""A demon's decl plan read from its Eternal closure: what it fires, plays and spawns, by a reference walk.

The decl generator carries, by type, the Eternal decls a demon's attacks and effects need (``build.PLAN_KEYS``). A recipe
may list them (``decl_plan``); a recipe that does not gets this walk's answer, so a new demon's plan is read from its
own data instead of written by hand (R-DFA G1).

The walk starts at the demon's Eternal entityDef and follows every quoted name that is a decl of the closure, keyed on
Eternal's own data:

* **What the demon fires, plays and spawns, never what it receives.** A decl that describes how the demon takes hits
  is not followed (:data:`RECEIVER_TYPES`): its aim-assist table names every player weapon's damage, its shield the
  player projectiles it ignores, its damage-state graph and entity damage the player's damage collections.
* **An inherit parent is carried and only its own parent followed.** The child overrides what it fires; the parent's
  other names are its defaults (the base plasma projectile names the player's plasma damage) and the builders drop a
  name the mod does not carry (``core.transform``).
* **A weapon's melee projectiles are the player's** (``meleeProjectile*``: the punch and the D5 melee the AI weapon
  decls inherit from the player's rifle form). An AI demon's melee is its clip's damage event, read from its md6Def.
* **An effect decl's own items are not followed**: the effect stage carries what an item names (``fxbuild``).
* **The teleport-in is DOOM 2016's own**: the entityDef's ``spawnFXEntityDef`` is written by ``aibuild.build_spawn_fx``
  (borrowed, owner 2026-11-19), so its Eternal effect entity and effect are not planned.
* **The entityDef's impact tables are its footsteps** (``actorConstants.*ootstepEffectTable*``): the ragdoll table is
  read by the chassis for its sound, the ledge-grab tables have no 2016 AI key.
* **An entityDef is planned by its class** (through its inherit chain in the closure): a projectile class
  (``idProjectile*``) is a projectile entity, ``idEntityFx`` an effect entity; the demon itself, its parents, its sync
  entities (the sync stage's), gore entities (the gore stage's), weapon entities (2016's generic AI weapon entity
  replaces them) and lights are not planned.
* **Types are planned as the builders take them** (:data:`PLAN_TYPE`); a targeting decl a projectile entity names is
  ``targeting_extra``; the demon's own targeting is the chassis'.

"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Callable, Iterable

from mounts.sdk.core.decl.decltext import Node, unquote

#: Decl types that say how the demon RECEIVES hits or senses: never followed (see the module docstring).
RECEIVER_TYPES = frozenset({"targeting", "aicomponent_shield", "aidamagestategraph", "entitydamage",
                            "aidamagedeclcollection", "aicomponent_extendedsense", "aicomponent_positionawareness",
                            "gorebehavior", "aipaingraph", "twitchpain"})

#: The plan key of each Eternal type the builders carry by plan.
PLAN_TYPE = {"damage": "damage", "projectile": "projectiles", "ammo": "ammo", "weapon": "weapons", "fx": "fx",
             "ribbon2": "ribbons", "impacteffect": "impacts"}

#: Decl types the walk passes through without planning them (their own builders carry them, or they only name
#: what the demon fires).
THROUGH_TYPES = ("entitydef", "md6def", "aibehavior", "explosion", "gorecontainer", "statuseffect")

#: These decls retain a carried parent. Impact tables inline their inherited surfaces.
PARENT_PLANNED = frozenset({"damage", "projectile", "entitydef", "ammo", "weapon"})


def _impact_mappings(tree: Node | None) -> set[tuple[str, ...]]:
    """The paths of a behaviour's ``damageImpactMappings`` items that name both a damage decl and an impact table (the
    rows ``aibuild.build_behavior`` writes)."""
    out = set()
    dim = tree.find("edit", "damageImpactMappings") if tree is not None else None
    for c in (dim.children if dim is not None else []):
        if c.is_block and c.scalar("damageDecl") and c.scalar("impactEffect"):
            out.add(("edit", "damageImpactMappings", c.key))
    return out

PROJECTILE_CLASS = "idProjectile"
FX_CLASS = "idEntityFx"


def field_paths(node: Node, path: tuple[str, ...] = ()):
    """Decl fields with their exact list indices."""
    for c in node.children:
        p = path + (c.key,)
        yield p, c
        if c.is_block:
            yield from field_paths(c, p)


def _class_of(tree_of: Callable[[str, str], Node | None], name: str) -> tuple[str, list[str]]:
    """An entityDef's class through its inherit chain in the closure, and the chain."""
    chain, seen = [], set()
    while name and name not in seen:
        seen.add(name)
        tree = tree_of("entitydef", name)
        if tree is None:
            return "", chain
        cls = unquote(tree.scalar("class") or "")
        if cls:
            return cls, chain
        name = unquote(tree.scalar("inherit") or "")
        if name:
            chain.append(name)
    return "", chain


_QUOTED = re.compile(r'(\w+)\s*(?:=\s*)?"([^"\n]+)"')


def _scalars(t: str, n: str, tree_of, text_of):
    """(key path, name) of every quoted scalar of a decl: from its tree, else (a decl the brace grammar does not read,
    an md6Def) from its text with the word before each string as its key. A reference scan gets no conversion credit."""
    from mounts.sdk.core.ledger import untracked

    with untracked():
        try:
            tree = tree_of(t, n)
        except ValueError:
            text = text_of(t, n) if text_of is not None else None
            found = [((f"#{i}", m.group(1)), m.group(2)) for i, m in enumerate(_QUOTED.finditer(text or ""))]
        else:
            found = [] if tree is None else [(path, unquote(node.value)) for path, node in field_paths(tree)
                                             if not node.is_block and node.value and node.value.startswith('"')]
    yield from found


def derive(types: Iterable[str], names_of: Callable[[str], Iterable[str]],
           tree_of: Callable[[str, str], Node | None], eternal_entity: str,
           own_targeting: str = "", text_of: Callable[[str, str], str | None] | None = None) -> tuple[dict, dict]:
    """The decl plan of the demon whose Eternal entityDef is ``eternal_entity``.

    ``types``: the closure's decl type folders; ``names_of(type)``: its decl names of that type; ``tree_of(type,
    name)``: the parsed decl (None when absent); ``text_of``: its text (for a decl the brace grammar does not read).
    Returns (plan, why): ``plan`` has every key of ``build.PLAN_KEYS`` in walk order; ``why[(type, name)]`` is the
    decl and key that named it."""
    index: dict[str, list[str]] = defaultdict(list)
    for t in types:
        t = t.lower()
        if t in RECEIVER_TYPES or (t not in PLAN_TYPE and t not in THROUGH_TYPES and not t.startswith("aicomponent")):
            continue
        for n in names_of(t):
            index[n].append(t)
    own_parents = set(_class_of(tree_of, eternal_entity)[1])
    why: dict[tuple[str, str], str] = {}
    order: list[tuple[str, str]] = []
    as_parent: set[tuple[str, str]] = set()      # reached only as an inherit parent

    def resolved(t: str, n: str) -> dict[tuple[str, ...], str]:
        """The decl's quoted scalars through its inherit chain, the child's value winning at a path."""
        out: dict[tuple[str, ...], str] = {}
        seen = set()
        while n and (t, n) not in seen:
            seen.add((t, n))
            parent = ""
            for path, text in _scalars(t, n, tree_of, text_of):
                if path == ("inherit",):
                    parent = text
                elif path not in out:
                    out[path] = text
            n = parent
        return out

    def own_parent(t: str, n: str) -> str:
        for path, text in _scalars(t, n, tree_of, text_of):
            if path == ("inherit",):
                return text
        return ""

    def visit(t: str, n: str, via: str, parent_only: bool) -> None:
        if (t, n) in why:
            if parent_only or (t, n) not in as_parent:
                return
            # A directly used parent fires its own shot as well as supplying defaults to its child.
            as_parent.remove((t, n))
        else:
            order.append((t, n))
        why[(t, n)] = via
        if parent_only:
            as_parent.add((t, n))
        if t == "entitydef" and n in own_parents:
            return
        parent = own_parent(t, n)
        if parent and t in PARENT_PLANNED:
            for tt in index.get(parent, ()):
                if tt == t:
                    visit(t, parent, f"{t} {n} inherit", True)
        if parent_only:
            return                            # a parent's own names reach the walk through its children
        root = t == "entitydef" and n == eternal_entity
        mappings = _impact_mappings(tree_of(t, n)) if t == "aibehavior" else None
        for path, text in resolved(t, n).items():
            key = path[-1]
            if t == "statuseffect" and path != ("edit", "dotData", "damage"):
                # The target's HUD and equipment rules are script-side. Only
                # the periodic damage payload is a native damage declaration.
                continue
            if t == "fx" and key in ("group", "name"):
                continue                      # FX editor labels may have the name of an unrelated asset
            if t == "weapon" and key.lower().startswith("melee"):
                continue
            if root and "syncMelee" in path:
                continue                      # the glory kills' entities and interactions: the sync stage's
            if key == "spawnFXEntityDef" and (root or (t == "entitydef" and via.endswith(".friendlyToSpawn"))):
                # Placed actors use the SnapMap teleport. The summon rule extracts
                # its own arrival particles from this same field for a direct spawn.
                continue
            if t == "gorecontainer" and path != ("edit", "fxDecl"):
                continue                      # its wounds are the gore stage's; the cheat-code confetti is not carried
            if mappings is not None and "damageImpactMappings" in path and path[:-1] not in mappings:
                continue                      # a mapping with no impact table: the behaviour builder writes none
            for cand in (text, text[len("md6def/"):] if text.startswith("md6def/") else None):
                for tt in (index.get(cand, ()) if cand else ()):
                    if root and tt == "impacteffect" and "ootstepEffectTable" not in key:
                        continue
                    if tt == "statuseffect" and (t != "damage" or key != "damageStatusEffect"):
                        continue
                    if t == "fx" and tt == "fx":
                        continue
                    visit(tt, cand, f"{t} {n} {'.'.join(path)}", False)

    visit("entitydef", eternal_entity, "root", False)

    plan = {k: [] for k in ("damage", "projectiles", "projectile_ents", "ammo", "weapons", "fx_ents", "fx",
                            "ribbons", "impacts", "targeting_extra")}
    for t, n in order:
        if t in PLAN_TYPE:
            plan[PLAN_TYPE[t]].append(n)
        elif t == "entitydef" and n != eternal_entity and n not in own_parents:
            cls, _chain = _class_of(tree_of, n)
            if cls.startswith(PROJECTILE_CLASS):
                plan["projectile_ents"].append(n)
            elif cls == "idTrigger_Hurt":
                # A hurt action needs its volume entity as well as its damage.
                # Include the trigger's own parent when the volume is inherited.
                plan["fx_ents"].append(n)
            elif cls == FX_CLASS and (t, n) not in as_parent:
                # an effect entity the demon spawns; one reached only as a parent is the engine's base, which the
                # effect entity builder writes as 2016's own func/fx
                plan["fx_ents"].append(n)
    # a targeting decl a projectile entity names (its own, a parent entity's too): the projectile's aim target, with
    # its inherit chain in the closure (the targeting builder renames a parent the mod carries); the demon's own
    # targeting is the chassis'
    for n in plan["projectile_ents"]:
        tree = tree_of("entitydef", n)
        tg = unquote(tree.scalar("edit", "targetingDecl") or "") if tree is not None else ""
        via = f"entitydef {n} edit.targetingDecl"
        while tg and tg != own_targeting and tg not in plan["targeting_extra"] and tree_of("targeting", tg) is not None:
            plan["targeting_extra"].append(tg)
            why[("targeting", tg)] = via
            via = f"targeting {tg} inherit"
            tg = unquote(tree_of("targeting", tg).scalar("inherit") or "")
    return plan, why


__all__ = ["derive", "RECEIVER_TYPES", "PLAN_TYPE"]
