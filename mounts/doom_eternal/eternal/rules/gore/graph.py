"""Eternal gorecontainer + gorewounds -> DOOM 2016 goreGraph + gorewounds.

How 2016 does it (build 13954591; the installed decls and the Vulkan
executable, .local/shared-ghidra/ty12-*): an idAI2 names one ``goreGraph``
(``edit.goreComponent.goreGraph``; idGoreComponent::Init at VK 0x1408ff0b0
reports a demon without one).  The graph holds the blood decals and pools,
the generic full-body-gib names and the gore effect decl, then subgraphs:
each is a full-body gib (``fullBodyGib``: enable, the damage it needs, hide
the model, spawn gore entities playing an alias, death animation, blood
pool, screen shake) plus nodes, one per wound decl (``areaWoundDecl``).  A
wound (``gorewounds``) opens when the attacker's gore type intersects its
``woundType`` (the mask test in idGoreComponent::DamageActivatesWound, VK
0x1408fc8e0) and its damage groups / hit-test group have taken the total it
needs; it then shows mesh kits, clips the model with spheres, sprays an
effect condition, pools blood and spawns breakables or entities
(CreateWound 0x1408fc6a0, ShowWound 0x1409021c0, CreateBreakables
0x1408fa1b0).

Eternal's container lists the same wounds; each Eternal wound names its
Eternal gore hit group (now a ``gore_<name>`` hit-test group on the demon's
own md6Def), a damage range, meshKits to show and to hide, a spray, the
destructibles (physics chunks) and per-material wound masks.
"""

from __future__ import annotations

import re

from mounts.doom_eternal.eternal.rules.chassis.core import PREFIX, block, kv, q
from mounts.sdk.core.decl.decltext import Node, fmt, num, unquote

from mounts.doom_eternal.eternal.read.gore import items, strings
from mounts.sdk.doom2016.units import UNITS_PER_METRE

GORE_HIT_PREFIX = "gore_"
# Eternal's woundFlags are carried as written. A generated Eternal wound decl writes no woundFlags when they are the
# class default 0x4001 (ENABLE, ACTIVATE_WITHOUT_ACTIVE_CHILDREN; constructor FUN_141620230): empty flags mean the
# wound does NOT open on the living demon, for every demon. The first ported demon's cannon (gun_severed_left) is
# such a wound: the living demon keeps its cannon (the owner's check of the game, 2026-11-13; work/G0R, work/G0R2 of campaign
# snapmap-plus-1-0); it opens only by Eternal's own routes (death).
# The demon's names: the goreGraph the chassis names is ``ai/<demon>`` (chassis names.gore_graph), the signature
# gore entity's graph ``ai/<demon>_corpse``, the wounds ``wounds/<demon>/<wound>`` (wound_dir); the signature
# entity is the one Eternal's main-body wound spawns (signature_entity) and the gore effect decl the container's.
SIG_ALIAS = "death/signature/signature_front"
SIG_SUBGRAPH = "signature_death"


def wound_dir(demon: str) -> str:
    """The folder of the demon's 2016 gorewounds decls."""
    return f"wounds/{demon}/"


def wound_key(name: str) -> str:
    return name.split("/", 1)[-1]


def model_wounds(containers: list[Node], model: str) -> set[str]:
    """Which source wounds can an event on this md6Def address?

    Stand-in models can have wounds the main model never had. Exclude their
    lists only on an exact model match. A missing owner keeps every candidate
    and a container without a model always counts as a possible source.
    """
    def key(path: str) -> str:
        return path.lower().removeprefix("md6def/")

    owners = [key(unquote(c.scalar("edit", "model") or "")) for c in containers]
    target = key(model)
    matched = bool(target) and target in owners
    return {wound_key(name) for c, owner in zip(containers, owners) if not matched or not owner or owner == target
            for name in strings(c.find("edit", "wounds"))}


def wound_folder(container: Node) -> str:
    names = strings(container.find("edit", "wounds"))
    return next((name.split("/", 1)[0] + "/" for name in names if "/" in name), "")


def wound_sources(g, container: Node) -> dict[str, str]:
    """Map the actor's wound names to exact archive declarations. An explicitly listed name owns its slot."""
    listed = strings(container.find("edit", "wounds"))
    folder = wound_folder(container)
    sources = {wound_key(n): n for n in g.names("gorewounds", folder)} if folder else {}
    for name in listed:
        key = wound_key(name)
        previous = sources.get(key)
        if previous and previous != name:
            if previous in listed:
                raise ValueError(f"wound node {key!r} names both {previous!r} and {name!r}")
            sources[previous] = previous
        sources[key] = name
    return sources


def spawned_entity(tree: Node | None) -> str:
    """The first entity a wound spawns (``spawning.spawnEntities``), "" when it spawns none."""
    for n in (_all(tree) if tree is not None else []):
        if not n.is_block and n.key == "entityDef":
            return unquote(n.value)
    return ""


def _all(node: Node):
    for c in node.children:
        yield c
        if c.is_block:
            yield from _all(c)

# Which Eternal wounds 2016 can reach on the demon, read from each wound's own data (Reach). Every Eternal wound is in
# exactly one row of the ledger: a damage wound the graph converts, an event wound (event_wounds, below), the
# signature full-body gib, or a wound 2016 cannot reach, with the data that says so.
WEAPON_SPECIFIC = ("weapon-specific gibs (another wound's weaponSpecificOverride names it for an Eternal player weapon): "
                   "2016's gore nodes are not weapon-specific; the graph hooks the gibs every weapon opens")
FULLBODY_FLAG = "WOUND_FLAGS_FULLBODY_GIB"
#: the parts of a wound decl that make it draw or do something; a wound with none of them is a placeholder
PLACEHOLDER_EMPTY = ("visuals", "woundMasks", "effects", "destructibles", "spawning", "damageRequirements")


class Reach:
    """The reachability of a demon's Eternal wounds, keyed on Eternal's wound data (no wound name).

    ``wound_trees``: leaf -> the Eternal gorewounds tree of every wound in the demon's folder; ``listed``: the leaves
    its gore container lists; ``entity_wounds``: entityDef -> the leaves its own gore container lists, for the gore
    entities the wounds spawn (an idGoreEntity: the signature death model).

    * A wound another wound's ``weaponSpecificOverride`` names is that weapon's variant (2016's nodes have no weapon).
    * A wound whose ``damageRequirements.requiredWeaponType`` names a player weapon needs an Eternal weapon (the
      Destroyer Blade, PLAYER_WEAPON_BALLISTA_DESTROYER): no 2016 weapon is one.
    * A wound with a damage requirement and no ``woundType`` is never matched by a hit: both games open a damage
      wound only when the hit's gore type intersects its woundType (2016 VK 0x1408fc8e0); Eternal opens such a wound
      by its own code (the frozen death's).
    * A wound with no visuals, masks, effects, pieces or damage requirement draws nothing (a placeholder), unless it is
      WOUND_FLAGS_NON_DAMAGE_TRIGGERED (a name a clip opens).
    * The wound a gore entity shows from its spawn (WOUND_FLAGS_ENABLED_BY_DEFAULT, not in the demon's own list) is
      reached only through the wound that spawns the entity (the frozen corpse's look through the frozen gib).
    * The signature full-body gib (``main``) is the listed, reachable wound flagged WOUND_FLAGS_FULLBODY_GIB. It
      spawns a gore entity (``entity``: its signature death model, whose enabled-by-default wound is ``corpse``) or
      opens on the demon's own model (``entity`` "": its kits, spray and pieces are the wound's, and 2016's
      fullBodyGib opens it by enableWoundNodes, as the stock Baron's half-body gibs open theirs).

    Checked on 2 demons (the first's 28 listed wounds and its 2 gore entities', the second's 26 listed). Grade: read
    (the decls); the 2016 gore-type test read in the executable."""

    def __init__(self, wound_trees: dict, listed, entity_wounds: dict | None = None,
                 entity_models: dict | None = None):
        self.trees = wound_trees
        self.listed = list(listed)
        self.entity_wounds = entity_wounds or {}
        self.entity_models = entity_models or {}
        self.weapon_variants = set()
        for t in wound_trees.values():
            for it in items(t.find("edit", "weaponSpecificOverride")):
                w = unquote(it.scalar("wound") or "")
                if w:
                    self.weapon_variants.add(wound_key(w))
        self._why = {leaf: self._own(leaf) for leaf in wound_trees}
        self.main = next((leaf for leaf in self.listed if leaf in wound_trees and self._why.get(leaf) is None
                          and FULLBODY_FLAG in _flags(wound_trees[leaf])), "")
        self.entity = spawned_entity(wound_trees.get(self.main)) if self.main else ""
        # the wound a gore entity shows from its spawn (ENABLED_BY_DEFAULT: its look) is reached only through the wound
        # that spawns the entity; its other wounds keep their own routes (a kill's body opens them by its clips)
        for leaf, tree in wound_trees.items():
            ent = spawned_entity(tree)
            for w in self.entity_wounds.get(ent, ()):
                if (w in wound_trees and w not in self.listed and self._why.get(w) is None
                        and "WOUND_FLAGS_ENABLED_BY_DEFAULT" in _flags(wound_trees[w])
                        and self._why.get(leaf) is not None):
                    self._why[w] = f"a wound of the gore entity {ent}, spawned only by {leaf}: " + self._why[leaf]
        self.corpse = next((w for w in self.entity_wounds.get(self.entity, ())
                            if w in wound_trees and self._why.get(w) is None
                            and "WOUND_FLAGS_ENABLED_BY_DEFAULT" in _flags(wound_trees[w])), "")

    def _own(self, leaf: str):
        e = self.trees[leaf].find("edit")
        if leaf in self.weapon_variants:
            return WEAPON_SPECIFIC
        if e is None:
            return None
        weapon = unquote(e.scalar("damageRequirements", "requiredWeaponType") or "")
        if weapon:
            return f"needs the Eternal weapon {weapon} (damageRequirements.requiredWeaponType): no 2016 weapon is one"
        if e.find("damageRequirements") is not None and not unquote(e.scalar("woundType") or ""):
            return ("no woundType: no hit's gore type matches it (both games' gore-type test); Eternal opens it by "
                    "its own code")
        if all(e.find(k) is None for k in PLACEHOLDER_EMPTY) and EVENT_FLAG not in _flags(self.trees[leaf]):
            return "no visuals, masks, effects, pieces or damage requirement: a placeholder that draws nothing"
        return None

    def why(self, leaf: str):
        """Why 2016 cannot reach the wound, None when it can."""
        return self._why.get(leaf)

    @property
    def signature(self) -> set:
        """The wounds the signature subgraph and the gore entity's graph carry."""
        return {w for w in (self.main, self.corpse) if w}

    def gore_rig(self, leaf: str) -> bool:
        """A wound shown on the signature death model (its pieces fly from that model's tags): a wound of a gore entity
        on the model the signature gib spawns (``entity_models``: entityDef -> its md6Def), or a weapon variant the gib
        or one of those wounds names."""
        model = self.entity_models.get(self.entity)
        if not model:
            return False
        on = {w for e, ws in self.entity_wounds.items() if self.entity_models.get(e) == model for w in ws}
        if leaf in on:
            return True
        # the gib's weapon variants: shown on that model in the gib's place (the gib's or a model wound's override)
        return any(wound_key(unquote(it.scalar("wound") or "")) == leaf
                   for w in ({self.main} | {x for x in on if x not in self.listed}) if w in self.trees
                   for it in items(self.trees[w].find("edit", "weaponSpecificOverride")))


def _flags(tree: Node) -> list:
    e = tree.find("edit")
    return unquote(e.scalar("woundFlags") or "").split() if e is not None else []


# ------------------------------------------------------------------ wounds opened by name (the kills' wounds)
# Rule (keyed on Eternal's wound decls and the md6Def events of the model a container serves; grade: read for the
# data, inferred for the engine): a wound is opened by a clip's event, never by damage, when Eternal's decl says
# WOUND_FLAGS_NON_DAMAGE_TRIGGERED, or writes no flags and no damage requirement (the class default 0x4001 has no
# damage route either). It becomes a gore node of exactly the name the events carry
# (``ae_goreEnableByName "<name>"``) when an event of the container's model names it; a non-damage wound no event
# names (the Destroyer Blade sprays, opened by Eternal's weapon code) stays unreachable. DOOM 2016 writes such a
# wound ``WOUND_FLAGS_NON_DAMAGE_TRIGGERED`` (59 stock wounds; the Baron's kill clip opens ``head_loss`` ->
# wounds/baron/wound_neck, which writes only that flag, at frame 23 before its ae_kill at 38, so the flag does not
# keep a living demon's event wound shut). Checked on one demon (3 wounds on its own model, 7 on its pre-cut kill
# model).
EVENT_FLAG = "WOUND_FLAGS_NON_DAMAGE_TRIGGERED"
EVENT_GROUP = "event_group"
_GORE_EVENT = re.compile(r'event\s+"ae_goreEnableByName"\s*\{[^{}]*?string\s+"([^"]+)"', re.S)


def event_names(md6def_text: str) -> dict[str, list[dict]]:
    """Every name an ``ae_goreEnableByName`` row of an Eternal md6Def opens -> [{clip, frame}] (the md6Def's own
    ``anim "<clip>"`` blocks, in order)."""
    out: dict[str, list[dict]] = {}
    for m in re.finditer(r'anim\s+"([^"]+)"\s*\{', md6def_text):
        depth, i = 1, m.end()
        while depth and i < len(md6def_text):
            depth += {"{": 1, "}": -1}.get(md6def_text[i], 0)
            i += 1
        body = md6def_text[m.end():i]
        for e in _GORE_EVENT.finditer(body):
            frame = re.search(r"frame\s+([-\d.]+)", e.group(0))
            out.setdefault(e.group(1), []).append({"clip": m.group(1),
                                                   "frame": float(frame.group(1)) if frame else None})
    return out


def disabled_kits(tree: Node | None, md6def_text: str) -> list[str]:
    """The kits a wound hides on a model: its ``visuals.disableMeskKits`` names that the model's md6Def has a Gore kit
    of. Eternal hides such a name through the Gore kit of that name (25216728 FUN_140c50310 -> FUN_1419cf3a0, group 2);
    a name the md6Def's Gore block does not carry hides nothing on that model (R-GV1: the first port's kill body lost
    its gun barrel, and its own body its belly cables, where Eternal keeps them). Read; checked on three demons."""
    e = tree.find("edit") if tree is not None else None
    if e is None:
        return []
    from mounts.doom_eternal.eternal.read.md6def import mesh_kits_text

    block = re.search(r"\bGore \d+ \{(.*?)\}", mesh_kits_text(md6def_text or ""), re.S)
    keys = set(re.findall(r'"([^"]+)" = "', block.group(1))) if block else set()
    return [k for k in strings(e.find("visuals", "disableMeskKits")) if k in keys]


def is_event_wound(tree: Node | None) -> bool:
    """The wound has no damage route in Eternal (see the rule above)."""
    e = tree.find("edit") if tree is not None else None
    if e is None:
        return False
    flags = unquote(e.scalar("woundFlags") or "").split()
    if "WOUND_FLAGS_ENABLED_BY_DEFAULT" in flags:
        return False
    if EVENT_FLAG in flags:
        return True
    return not flags and not unquote(e.scalar("damageRequirements", "woundHitGroup") or "")


def event_wounds(leaves, wound_trees: dict, named, reach: "Reach | None" = None) -> list[str]:
    """The leaves (in order) that are event wounds an event of the model names (``reach``: the wounds'
    reachability, by default read from ``wound_trees`` alone)."""
    reach = reach or Reach(wound_trees, leaves)
    return [leaf for leaf in leaves if leaf in named and reach.why(leaf) is None and leaf not in reach.signature
            and is_event_wound(wound_trees.get(leaf))]


def convert_event_wound(leaf: str, tree: Node, *, conditions: set[str], rows: list, sound=None,
                        breakables=None) -> Node:
    """One Eternal event wound -> 2016 gorewounds root: ``WOUND_FLAGS_NON_DAMAGE_TRIGGERED`` and Eternal's
    ``ALLOW_WHEN_ALIVE`` when written, the spray and the sound by the damage wounds' rules, no damage group, no hit
    sphere (nothing about it is a place a hit lands). Eternal's skin cut is the baked mask
    (doomforge.eternal.rules.gore.masks: its cells are hidden by the brain's wound table); its per-wound blood pool is
    not carried (blood pools are DOOM 2016's own, docs/PLATFORM.md "Fidelity"; the damage wounds carry none
    either)."""
    e = tree.find("edit")
    eflags = unquote(e.scalar("woundFlags") or "").split()
    flags = [f for f in eflags if f == "WOUND_FLAGS_ALLOW_WHEN_ALIVE"] + [EVENT_FLAG]
    edit = block("edit", kv("woundFlags", q(" ".join(flags))))
    _wound_sound(edit, leaf, e, sound, rows)
    vis = block("visuals")
    kits = strings(e.find("visuals", "meshKits"))
    if kits:
        vis.children.append(_list("meshKits", kits))
    spray = e.find("visuals", "goreSpray")
    if spray is not None:
        fx, tag = unquote(spray.scalar("sprayFX") or ""), unquote(spray.scalar("tagJoint") or "")
        gs = block("goreSpray")
        if fx and fx in conditions:
            gs.children.append(kv("sprayFX", q(fx)))
        elif fx:
            rows.append({"wound": leaf, "dropped": f"goreSpray.sprayFX {fx}", "why": "a condition 2016 never raises"})
        if tag:
            gs.children.append(kv("tagJoint", q(tag)))
        if gs.children:
            vis.children.append(gs)
    if vis.children:
        edit.children.append(vis)
    spawns = []
    for d in items(e.find("destructibles")):
        if breakables is None:
            rows.append({"wound": leaf, "dropped": f"destructible {unquote(d.scalar('decl'))}",
                         "why": "an event wound's pieces are converted only with a breakable converter"})
            continue
        spawns += breakables(unquote(d.scalar("decl")), unquote(d.scalar("fxTagName")), "main")
    if spawns:
        sb = block("spawnBreakables", kv("num", len(spawns)))
        for i, sp in enumerate(spawns):
            sb.children.append(block(f"item[{i}]", kv("fxTagJoint", q(sp["fxTagJoint"])),
                                     kv("entityDef", q(sp["entityDef"]))))
        edit.children.append(block("spawning", sb))
    edit.children.append(block("damageRequirements", kv("totalDamageRequiredToGore", 0),
                               kv("frameDamageRequiredToGore", 0)))
    if e.find("visuals", "bloodPool") is not None:
        rows.append({"wound": leaf, "dropped": "visuals.bloodPool",
                     "why": "blood pools are DOOM 2016's own (docs/PLATFORM.md, Fidelity)"})
    return Node("", children=[edit])

# Region subgraphs (2016 graphs group nodes by body region; the grouping is
# editor layout and changes nothing at run time). A wound no region's names claim goes in BODY_GROUP.
REGIONS = (("head_group", ("head_",)), ("left_arm_group", ("gun_", "arm_upper_chunk_left")),
           ("right_arm_group", ("arm_lower_chunk_right", "arm_upper_chunk_right")),
           ("torso_group", ("abdomen", "back_", "chest_", "dingus")),
           ("legs_group", ("leg_", "foot_", "upper_leg", "lower_leg")))
BODY_GROUP = "body_group"


# ------------------------------------------------------------------ the md6Def joint groups
def eternal_joint_groups(md6def_text: str) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """(damageGroup -> joints, goreWoundHitGroup -> joints) of the Eternal md6Def."""
    damage: dict[str, list[str]] = {}
    gore: dict[str, list[str]] = {}
    cur, kind, depth = None, None, 0
    for raw in md6def_text.splitlines():
        line = raw.strip()
        m = re.match(r'^(damageGroup|goreWoundHitGroup)\s+"([^"]+)"\s*\{$', line)
        if m and depth == 2:
            kind, cur = m.group(1), m.group(2)
            (damage if kind == "damageGroup" else gore)[cur] = []
            depth += 1
            continue
        opens, closes = line.count("{"), line.count("}")
        if cur is not None and depth == 3 and line and not line.startswith("}") and opens == 0 and kind == "damageGroup":
            damage[cur].append(line.split()[0])
        if cur is not None and depth == 3 and opens == 1 and kind == "goreWoundHitGroup":
            gore[cur].append(line.split()[0])
        depth += opens - closes
        if depth < 3:
            cur, kind = None, None
    return damage, gore


def damage_groups_for(joints: list[str], damage: dict[str, list[str]]) -> list[str]:
    out = []
    for j in joints:
        for g, js in damage.items():
            if j.lower() in (x.lower() for x in js) and g not in out:
                out.append(g)
    return out


# ------------------------------------------------------------------ wounds
def _clip(spheres) -> Node:
    b = block("clippingSpheres", kv("num", len(spheres)))
    for i, (x, y, z, r) in enumerate(spheres):
        b.children.append(block(f"item[{i}]", kv("x", fmt(round(x, 4))), kv("y", fmt(round(y, 4))),
                                kv("z", fmt(round(z, 4))), kv("w", fmt(round(r, 4)))))
    return b


def _list(key: str, values) -> Node:
    b = block(key, kv("num", len(values)))
    b.children += [kv(f"item[{i}]", q(v)) for i, v in enumerate(values)]
    return b


def _wound_sound(edit: Node, leaf: str, e: Node, sound, rows: list) -> None:
    """Eternal ``effects.soundEvent`` -> 2016 ``soundToPlay`` (idDeclGoreWound +0x88; played when the wound opens:
    measured on the signature model's wound).  ``sound``: Eternal event -> the mod's sound decl, or None."""
    fx = e.find("effects")
    event = unquote(fx.scalar("soundEvent") or "") if fx is not None else ""
    if not event:
        return
    name = sound(event) if sound is not None else None
    if name:
        edit.children.append(kv("soundToPlay", q(name)))
    else:
        rows.append({"wound": leaf, "dropped": f"effects.soundEvent {event}",
                     "why": "the event is not in the demon's sound bank"})


def damage_groups_of(joints: list[str], damage: dict[str, list[str]], parents: dict[str, str] | None) -> list[str]:
    """The damage groups a hit on these joints lands in: each joint's own group, or for a joint no group lists (the
    first ported demon's horn) the group of its nearest ancestor that one lists (2016 resolves a hit to a hit-test group's joint
    and that joint's damage group; the horn is struck through the head's)."""
    out = []
    for j in joints:
        cur, seen = j, set()
        while cur and cur.lower() not in seen:
            seen.add(cur.lower())
            got = damage_groups_for([cur], damage)
            if got:
                out += [g for g in got if g not in out]
                break
            cur = (parents or {}).get(cur.lower())
    return out


def direction_2016(name: str) -> bool:
    """Is ``name`` one of 2016's damage directions (damageDirection_t, enumvals.hpp)? Stock wounds write six of the
    eight; the sides (DAMAGEDIR_LEFT, DAMAGEDIR_RIGHT) are the same enum, gated by the same code."""
    from mounts.sdk.doom2016.anim import vocab

    return vocab.enum_value_known(unquote(name) or "", "damageDirection_t") and (unquote(name) or "").startswith("DAMAGEDIR_")


def allowed_directions(leaf: str, dr: Node | None, rows: list) -> list[str]:
    """The directions a hit may come from for a wound to open: Eternal's ``damageRequirements.allowedDirections``,
    carried as they are.

    Both games gate a wound on them the same way, after the gore type and the distance and before the hit spheres: the
    hit's direction in the owner's frame, one of eight sectors, must be one the list names, or the list is empty
    (Eternal FUN_140c4f1e0 with FUN_140b2d100(axis, direction, 8); 2016's DamageActivatesWound VK 0x1408FC8E0 with
    VK 0x14074A640(axis, direction, 8) and goreDamageInfo_t.allowedDirections; read). The names are one enum
    (``DAMAGEDIR_*``, enumvals.hpp; 38 stock 2016 wounds write the list). Without the list every wound of a hit group
    opens on any hit that meets its threshold: the second ported demon's five face wounds opened on one hit (R-LV7's
    recordings re-read, R-AR4), where Eternal keeps the jaw and the mandibles to front and side hits. A direction 2016
    does not name is left out with a row. Checked on two demons; grade: read.

    The names carry over unchanged (R-AR4b, read): both enums are NONE 0, FRONT 1, BACK 2, LEFT 3, RIGHT 4, FRONTLEFT 5,
    FRONTRIGHT 6, BACKLEFT 7, BACKRIGHT 8 (2016's table VK 0x1434D45A8, Eternal's 0x144078D60), and both sector
    functions are the same code with the same thresholds: the hit's travel direction against the axis's forward row
    (along it is BACK) and its left row. Two inputs differ, neither in the decl: Eternal takes a living AI's own stored
    axis (FUN_1407C8D40) and flattens and normalises the direction; 2016 takes the owner's physics axis (idPhysics_AI
    +0x1AB0) and the damage's direction as passed (ai_damageFunctionParms_t.dir), past gore_minDistanceforDirectionCalc
    (100) only. The inspector's gore section evaluates 2016's gate and records both inputs for the live check."""
    out = []
    for d in strings(dr.find("allowedDirections")) if dr is not None else []:
        if direction_2016(d):
            out.append(d)
        else:
            rows.append({"wound": leaf, "dropped": f"allowedDirections {d}", "why": "no 2016 damage direction of that name"})
    return out


def convert_wound(leaf: str, w: Node, *, damage: dict, gore_groups: dict, clip_spheres: dict,
                  conditions: set[str], rows: list, notes: list, breakables=None, sound=None,
                  hit_spheres: dict | None = None, parents: dict | None = None) -> Node:
    """One Eternal damage wound -> 2016 gorewounds root.

    Where a hit must land (G2). Eternal opens a wound on cumulative damage inside its goreWoundHitGroup spheres
    (FUN_140c52880). 2016's DamageActivatesWound (VK 0x1408FC8E0) opens a wound that lists damageGroups only on a
    hit inside one of its visuals.clippingSpheres (bind pose model space, radius + g_goreJointRadius), and a wound
    that lists none on any hit of any group. So every wound with a hit group writes the groups its joints are struck
    in (damageGroups) and the hit group's spheres as clipping spheres (``hit_spheres``: group -> [{centre, w}] from mounts.doom_eternal.eternal.rules.gore.expected, Eternal's radius + 0.05 m). The spheres do not cut the model: its body materials write
    usewoundclip 0 (the cut is the baked wound masks, doomforge.eternal.rules.gore.masks). No hitTestGroup is written: Eternal's
    gore hit groups are no hit-test groups (a gore_* hit-test group in the md6Def steals the hit from the damage zone
    and resolves it to a joint no damage group lists)."""
    e = w.find("edit")
    dr = e.find("damageRequirements")
    hit = unquote(dr.scalar("woundHitGroup"))
    need = num(dr.scalar("damageRange", "minRange")) if dr.find("damageRange") is not None else None
    wtype = [t for t in unquote(e.scalar("woundType") or "").split() if t not in ("GORETYPE_NONSKIPPABLE",
                                                                                  "GORETYPE_WEAK_POINT")]
    # The target has no separate hard-shell bit. Keep the local damage requirements and use
    # its high damage wound class, which the combat shotgun burst and its mastery both carry.
    host_types = {"GORETYPE_CRITICAL_HEADSHOT": "GORETYPE_HEAD_SHOT", "GORETYPE_STONESKIN": "GORETYPE_REALLY_BIG_WOUND"}
    wtype = [host_types.get(t, t) for t in wtype]
    eflags = unquote(e.scalar("woundFlags") or "").split()
    flags = [f for f in eflags if f == "WOUND_FLAGS_ALLOW_WHEN_ALIVE"]
    out = Node("", children=[])
    edit = block("edit")
    out.children.append(edit)
    if wtype:
        edit.children.append(kv("woundType", q(" ".join(wtype))))
    if flags:
        edit.children.append(kv("woundFlags", q(" ".join(flags))))
    _wound_sound(edit, leaf, e, sound, rows)
    vis = block("visuals")
    kits = strings(e.find("visuals", "meshKits"))
    if kits:
        vis.children.append(_list("meshKits", kits))
    hide = strings(e.find("visuals", "disableMeskKits"))
    spheres = [s for k in hide for s in clip_spheres.get(k, ())]
    hit_now = unquote(e.scalar("damageRequirements", "woundHitGroup") or "")
    spheres += [(s["centre"][0], s["centre"][1], s["centre"][2], s["w"]) for s in (hit_spheres or {}).get(hit_now, ())]
    if spheres:
        vis.children.append(_clip(spheres))
    spray = e.find("visuals", "goreSpray")
    if spray is not None:
        fx = unquote(spray.scalar("sprayFX"))
        tag = unquote(spray.scalar("tagJoint"))
        gs = block("goreSpray")
        if fx and fx in conditions:
            gs.children.append(kv("sprayFX", q(fx)))
        elif fx:
            rows.append({"wound": leaf, "dropped": f"goreSpray.sprayFX {fx}", "why": "a condition 2016 never raises"})
        if tag:
            gs.children.append(kv("tagJoint", q(tag)))
        if gs.children:
            vis.children.append(gs)
    if vis.children:
        edit.children.append(vis)
    # Eternal destructibles: the demon's own pieces as 2016 breakables (doomforge.eternal.rules.gore.breakables)
    spawns = []
    for d in items(e.find("destructibles")):
        decl, tag = unquote(d.scalar("decl")), unquote(d.scalar("fxTagName"))
        if breakables is None:
            rows.append({"wound": leaf, "dropped": f"destructible {decl}", "why": "no breakable converter given"})
            continue
        spawns += breakables(decl, tag, "main")
    if spawns:
        sb = block("spawnBreakables", kv("num", len(spawns)))
        for i, s in enumerate(spawns):
            sb.children.append(block(f"item[{i}]", kv("fxTagJoint", q(s["fxTagJoint"])),
                                     kv("entityDef", q(s["entityDef"]))))
        edit.children.append(block("spawning", sb))
    req = block("damageRequirements")
    joints = gore_groups.get(hit, [])
    groups = damage_groups_of(joints, damage, parents) if hit_spheres is not None else damage_groups_for(joints, damage)
    if groups:
        req.children.append(_list("damageGroups", groups))
    if hit in gore_groups and hit_spheres is None:
        req.children.append(kv("hitTestGroup", q(GORE_HIT_PREFIX + hit)))
    total = need if need is not None and need > 0 else 0
    req.children.append(kv("totalDamageRequiredToGore", fmt(total)))
    req.children.append(kv("frameDamageRequiredToGore", "0"))
    dirs = allowed_directions(leaf, dr, rows)
    if dirs:
        req.children.append(_list("allowedDirections", dirs))
    edit.children.append(req)
    for k in ("contextFlagsToSet", "requestedPainType"):
        if e.scalar(k):
            rows.append({"wound": leaf, "dropped": f"{k} {e.scalar(k)}",
                         "why": "no 2016 wound key; the brain applies it (TB1: falter and weapon switch)"})
    if items(e.find("woundMasks")):
        rows.append({"wound": leaf, "dropped": f"woundMasks ({len(items(e.find('woundMasks')))})",
                     "why": "the per-wound mask images are in no Eternal archive (TY1); 2016 wounds have no mask "
                            "key (the wound material's woundbloodblend carries the blood)"})
    return out


def build_wounds(container: Node, wound_trees: dict[str, Node], events=frozenset(), reach: "Reach | None" = None,
                 **kw) -> tuple[dict[str, Node], list[dict]]:
    """``events``: the event wounds (event_wounds) of the demon's containers, converted by convert_event_wound;
    ``reach``: the wounds' reachability (Reach)."""
    ledger = []
    out = {}
    listed = [wound_key(s) for s in strings(container.find("edit", "wounds"))]
    reach = reach or Reach(wound_trees, listed)
    for leaf, tree in sorted(wound_trees.items()):
        if leaf in events:
            # a kill's wound throws its pieces as a damage wound does (R-GV1: the head-shell pieces of a kill that
            # blows the head open were left out, so the opening showed and nothing flew)
            out[leaf] = convert_event_wound(leaf, tree, conditions=kw["conditions"], rows=kw["rows"],
                                            sound=kw.get("sound"), breakables=kw.get("breakables"))
            ledger.append({"wound": leaf, "disposition": "event wound", "in_container": leaf in listed,
                           "why": "opened by a clip's ae_goreEnableByName, never by damage"})
            continue
        if reach.why(leaf) is not None:
            ledger.append({"wound": leaf, "disposition": "not reachable", "why": reach.why(leaf)})
            continue
        if leaf == reach.main and not reach.entity:
            # the gib opens on the demon's own model: its node is opened by the signature subgraph alone
            out[leaf] = convert_event_wound(leaf, tree, conditions=kw["conditions"], rows=kw["rows"],
                                            sound=kw.get("sound"), breakables=kw.get("breakables"))
            ledger.append({"wound": leaf, "disposition": "signature death",
                           "why": "the graph's signature full-body subgraph opens it on the demon's own model "
                                  "(fullBodyGib.enableWoundNodes)"})
            continue
        if leaf in reach.signature:
            ledger.append({"wound": leaf, "disposition": "signature death",
                           "why": "the graph's signature full-body subgraph (main body) and the gore entity's "
                                  "own graph (corpse)"})
            continue
        if leaf not in listed:
            ledger.append({"wound": leaf, "disposition": "not reachable",
                           "why": "not in the demon's gorecontainer (Eternal never opens it on the demon)"})
            continue
        e = tree.find("edit")
        if e is None or e.find("damageRequirements") is None:
            ledger.append({"wound": leaf, "disposition": "not reachable", "why": "no damage requirement"})
            continue
        out[leaf] = convert_wound(leaf, tree, **kw)
        ledger.append({"wound": leaf, "disposition": "wound node", "in_container": leaf in listed})
    return out, ledger


# ------------------------------------------------------------------ the graph
def _fbg(enable: bool, *, wound_type: str = "GORETYPE_FULL_BODY_GIBS GORETYPE_EXPLOSIVE", groups=(),
         min_total: float = 130, max_total: float = 1000, hide: bool = True, spawn: list[Node] | None = None,
         pool: Node | None = None, sound: str | None = None, shake: str | None = None,
         rumble: str | None = None, breakables: list | None = None, open_nodes: list | None = None) -> Node:
    spawn = spawn or []
    se = block("spawnEntities", kv("num", len(spawn)))
    se.children += spawn
    return block("fullBodyGib",
                 kv("enable", "true" if enable else "false"),
                 block("screenShake", kv("magnitude", 0),
                       block("maxAngles", kv("pitch", "0.2"), kv("yaw", "0.2"), kv("roll", "0.2")),
                       block("maxOffset", kv("x", "0.2"), kv("y", "0.2"), kv("z", "0.2")),
                       kv("viewShakeDecl", "NULL"), kv("advancedShakeDecl", q(shake) if shake else "NULL")),
                 kv("viewShakeStartDistance", 0), kv("viewShakeDistance", -1),
                 kv("controllerRumbleDecl", q(rumble) if rumble else "NULL"),
                 kv("chanceOfOccurrence", 1),
                 block("damageRequirements", kv("woundType", q(wound_type)), _list("damageGroups", list(groups)),
                       kv("minTotalDamageRequired", fmt(min_total)), kv("maxTotalDamageRequired", fmt(max_total)),
                       block("allowedDirections", kv("num", 0))),
                 kv("hideRenderModel", "true" if hide else "false"),
                 _spawn_breakables(breakables or []),
                 se,
                 pool if pool is not None else block("bloodPool", kv("tagJoint", '""'), kv("sizeVariance", 0),
                                                     kv("dist", 25), block("decalParms", kv("num", 0))),
                 _list("enableWoundNodes", list(open_nodes or [])),
                 kv("deathAnim", '""'),
                 kv("soundEvent", q(sound) if sound else "NULL"),
                 kv("allowInstantGib", "false"))


def _spawn_breakables(spawns: list) -> Node:
    """fullBodyGib.spawnBreakables in the shipped form (gg Baron full_body)."""
    b = block("spawnBreakables", kv("num", len(spawns)))
    for i, s in enumerate(spawns):
        b.children.append(block(f"item[{i}]", kv("autoSpawn", "true"),
                                kv("spawnedEntityImpulseBehavior", q("SPAWNED_IMPULSE_WITH_DAMAGE")),
                                kv("fxTagJoint", q(s["fxTagJoint"])), kv("directionScale", 1), kv("falloff", "0.1"),
                                kv("entityDef", q(s["entityDef"])), kv("aliasRef", '""')))
    return b


def _node(name: str, wound: str, x: int, y: int, without_children: bool) -> Node:
    return block("node", block("object", kv("className", q("idDeclGoreNode")),
                               block("object", kv("name", q(name)), block("position", kv("x", x), kv("y", y)),
                                     kv("internalOnly", "false"), kv("areaWoundDecl", q(wound)),
                                     block("weaponSpecific", kv("num", 0)),
                                     kv("activateWithoutActiveChildren", "true" if without_children else "false"))))


def _subgraph(name: str, x: int, y: int, fbg: Node, nodes: list[Node]) -> Node:
    links = block("links")
    for n in nodes:
        links.children.append(block(unquote(n.find("object", "object", "name").value)))
    return block("subGraph", block("object", kv("className", q("idDeclGoreSubGraph")),
                                   block("object", kv("name", q(name)), block("position", kv("x", x), kv("y", y)),
                                         fbg)),
                 block("nodes", *nodes), links)


def _pool(tag: str, size: float, dist: float, mat: str, life: int = 5000, decal: Node | None = None,
          variance: str = "0.2") -> Node:
    item = decal.copy() if decal is not None else block(
        "item[0]", kv("decalMat", q(mat)), block("size", kv("x", fmt(size)), kv("y", fmt(size))),
        kv("lifetime", life), kv("fadeInEndTime", 3000), block("opacityParms", kv("w", "0.5")))
    return block("bloodPool", kv("tagJoint", q(tag)), kv("sizeVariance", variance), kv("dist", fmt(dist)),
                 block("decalParms", kv("num", 1), item))


def build_graph(wounds: dict[str, Node], wound_trees: dict[str, Node], ai_default: Node, *, decals: dict,
                sig: dict | None, wound_name, gore_fx: str, members=None, events=frozenset(),
                blood: dict | None = None) -> Node:
    """The demon's goreGraph.  ``decals``: Eternal decal material -> 2016
    name (or absent); ``sig``: the signature subgraph's inputs; ``wound_name``:
    leaf -> the wounds decl name written into ``areaWoundDecl``; ``gore_fx``: the container's effect decl;
    ``members``: the wounds the graph names (default every one of ``wounds``), ``events`` among them by their own
    subgraph (region_subgraphs); ``blood``: DOOM 2016's splatters and pool decal
    (doom2016.decls.blood.stock_gore_blood), else the source's own decals through ``decals``."""
    e = ai_default.find("edit")
    obj = block("object")
    pool = items(e.find("bloodPools"))[0]
    pd = items(pool.find("decalParms"))[0]
    pool_dist = num(pool.scalar("dist")) * UNITS_PER_METRE
    if blood is not None:
        # DOOM 2016's own splatters and pool decal (borrowed, owner 2026-11-16; doom2016.decls.blood): where the
        # pool lies on the body (its joint and distance) stays the source's
        obj.children.append(blood["splatters"].copy())
        pool_decal = blood["pool_decal"].copy()
        pool_mat = unquote(pool_decal.scalar("decalMat"))
        pool_size = num(pool_decal.scalar("size", "x"))
        variance = blood.get("size_variance") or "0.2"
    else:
        splats = []
        for it in items(e.find("damageSplatterDecals")):
            mat = decals.get(unquote(it.scalar("decalMat")))
            if not mat:
                continue
            sx, sy = num(it.scalar("size", "x")) * UNITS_PER_METRE, num(it.scalar("size", "y")) * UNITS_PER_METRE
            splats.append(block(f"item[{len(splats)}]", kv("decalMat", q(mat)),
                                block("size", kv("x", fmt(round(sx, 3))), kv("y", fmt(round(sy, 3)))),
                                kv("isPersistent", "false"), block("opacityParms", kv("w", "0.5"))))
        obj.children.append(block("damageSplatterDecals", kv("num", len(splats)), *splats))
        pool_mat = decals[unquote(pd.scalar("decalMat"))]
        pool_size = num(pd.scalar("size", "x")) * UNITS_PER_METRE
        variance = "0.2"
        pool_decal = block("item[0]", kv("decalMat", q(pool_mat)),
                           block("size", kv("x", fmt(round(pool_size, 3))), kv("y", fmt(round(pool_size, 3)))),
                           kv("lifetime", 5000), kv("fadeInEndTime", 3000), block("opacityParms", kv("w", "0.5")))
    obj.children.append(block("bloodPools", kv("num", 1),
                              block("item[0]", kv("tagJoint", q("fx_blood_pool")), kv("sizeVariance", variance),
                                    kv("dist", fmt(round(pool_dist, 3))),
                                    block("decalParms", kv("num", 1), pool_decal))))
    if sig is not None:
        obj.children.append(_list("genericFullBodyGibNames", [SIG_SUBGRAPH]))
    # Containers without a shared spray declaration can still have blood
    # pools, wound models and breakables. A bare namespace is no FX name.
    if gore_fx:
        obj.children.append(kv("fxDecl", q(PREFIX + gore_fx)))
    root = Node("", children=[block("edit", obj, block("layersConfigs", block("Gore_Body")), block("subGraphs"))])
    subs = root.find("edit", "subGraphs")
    members = list(wounds) if members is None else list(members)
    region, event_sub = region_subgraphs([l for l in members if l not in events], wound_trees, wound_name,
                                         [l for l in members if l in events])
    subs.children += region
    if sig is None:
        # Clip-driven wounds also exist on bodies with no signature death.
        subs.children += event_sub
        return root
    # the signature death model the gib spawns; with none (the gib opens on the demon's own model) the subgraph
    # opens the gib's wound node and keeps the model, as the stock Baron's half-body gibs (enableWoundNodes)
    spawn = block("item[0]", kv("autoSpawn", "true"), kv("spawnedEntityImpulseBehavior", q("SPAWNED_IMPULSE_WITH_DAMAGE")),
                  kv("fxTagJoint", q("origin")), kv("directionScale", 1), kv("falloff", "0.1"),
                  kv("entityDef", q(sig["entity"])), kv("aliasRef", q(SIG_ALIAS))) if sig.get("entity") else None
    subs.children.append(_subgraph(SIG_SUBGRAPH, -176, -176,
                                   _fbg(True, wound_type=sig["wound_type"], min_total=sig["min"],
                                        max_total=sig.get("max", -1), groups=sig.get("groups") or (),
                                        hide=spawn is not None, open_nodes=sig.get("open_nodes"),
                                        spawn=[spawn] if spawn is not None else [], pool=_pool("fx_blood_pool", pool_size, pool_dist, pool_mat,
                                                  decal=pool_decal if blood is not None else None, variance=variance),
                                        sound=sig.get("sound"), shake=sig.get("shake"), rumble=sig.get("rumble"),
                                        breakables=sig.get("breakables")),
                                   []))
    subs.children += event_sub          # after the signature subgraph: the existing subgraphs keep their places
    return root


def region_subgraphs(leaves, wound_trees: dict, wound_name, events=()) -> tuple[list[Node], list[Node]]:
    """(the region subgraphs of the damage wounds ``leaves``, the event wounds' own subgraph): one node per wound,
    named as the wound (the name an event opens), its ``areaWoundDecl`` the wound's 2016 decl."""
    def node(i: int, leaf: str) -> Node:
        ef = unquote(wound_trees[leaf].find("edit").scalar("woundFlags") or "")
        return _node(leaf, wound_name(leaf), 0, -48 * (i + 1), "WOUND_FLAGS_ACTIVATE_WITHOUT_ACTIVE_CHILDREN" in ef)

    subs, x = [], 0
    for name, prefixes in REGIONS:
        nodes = [node(i, leaf) for i, leaf in enumerate(sorted(l for l in leaves if l.startswith(prefixes)))]
        if nodes:
            subs.append(_subgraph(name, x, 240, _fbg(False), nodes))
            x += 160
    placed = {unquote(n.find("object", "object", "areaWoundDecl").value) for s in subs for n in s.find("nodes").children}
    rest = [node(i, leaf) for i, leaf in enumerate(sorted(l for l in leaves if wound_name(l) not in placed))]
    if rest:
        subs.append(_subgraph(BODY_GROUP, x, 240, _fbg(False), rest))
        x += 160
    ev = [node(i, leaf) for i, leaf in enumerate(sorted(events))]
    return subs, ([_subgraph(EVENT_GROUP, x, 240, _fbg(False), ev)] if ev else [])


def build_helper_graph(leaves, events, wound_trees: dict, ai_default: Node, container: Node, *, decals: dict,
                       wound_name, gore_fx: str, blood: dict | None = None) -> Node:
    """The goreGraph of a model a sync kill plays in the demon's place (its gore container's): the demon's blood
    decals and the container's blood pools (its own over ``ai_default``'s, as Eternal inherits them), the
    container's effect decl, and one node per wound of the container the port carries (``leaves``: damage wounds,
    by region; ``events``: the event wounds the model's clips open), each named as its wound. No full-body gib:
    the container names none (Eternal's kill model dies by its clip's ragdoll)."""
    root = build_graph({}, wound_trees, _merged_pools(ai_default, container), decals=decals, sig=None,
                       wound_name=wound_name, gore_fx=gore_fx, members=[], events=frozenset(), blood=blood)
    subs = root.find("edit", "subGraphs")
    region, event_sub = region_subgraphs(list(leaves), wound_trees, wound_name, list(events))
    subs.children = region + event_sub
    return root


def _merged_pools(ai_default: Node, container: Node) -> Node:
    """``ai_default`` with the container's ``bloodPools`` items merged over its own (Eternal's inherit)."""
    out = ai_default.copy()
    mine = container.find("edit", "bloodPools")
    if mine is None:
        return out

    def merge(a: Node, b: Node) -> None:
        for c in b.children or ():
            have = a.get(c.key)
            if have is not None and have.is_block and c.is_block:
                merge(have, c)
            elif have is not None:
                a.children[a.children.index(have)] = c.copy()
            else:
                a.children.append(c.copy())

    merge(out.find("edit", "bloodPools"), mine)
    return out


def build_corpse_graph(sig_wound: str, *, decals: dict, ai_default: Node, gore_fx: str,
                       leaf: str) -> Node:
    """The signature gore entity's own graph: its one wound (node ``leaf``), shown at spawn."""
    obj = block("object", block("damageSplatterDecals", kv("num", 0)))
    if gore_fx:
        obj.children.append(kv("fxDecl", q(PREFIX + gore_fx)))
    root = Node("", children=[block("edit", obj,
                                    block("layersConfigs", block("Gore_Body")), block("subGraphs"))])
    root.find("edit", "subGraphs").children.append(
        _subgraph("corpse_group", 0, 240, _fbg(False), [_node(leaf, sig_wound, 0, -48, True)]))
    return root


def convert_sig_wound(tree: Node, conditions: set[str], rows: list, sound=None, breakables=None,
                      leaf: str = "") -> Node:
    """Eternal ``sig_death`` (enabled by default on the gore model) -> 2016.

    The wound's destructibles are its own: 2016's ShowWound spawns a wound's
    ``spawning.spawnBreakables`` (VK 0x1409021c0 calls CreateBreakables at 0x140902781) at
    tags of the wound owner's md6Def, so the signature pieces fly from the signature
    model when its wound opens at spawn, as Eternal's do from the same tags."""
    e = tree.find("edit")
    vis = block("visuals", _list("meshKits", strings(e.find("visuals", "meshKits"))))
    spray = e.find("visuals", "goreSpray")
    if spray is not None:
        gs = block("goreSpray")
        fx = unquote(spray.scalar("sprayFX"))
        if fx in conditions:
            gs.children.append(kv("sprayFX", q(fx)))
        gs.children.append(kv("tagJoint", q(unquote(spray.scalar("tagJoint")))))
        vis.children.append(gs)
    spawns = []
    for d in items(e.find("destructibles")):
        if breakables is None:
            rows.append({"wound": leaf, "dropped": f"destructible {unquote(d.scalar('decl'))}",
                         "why": "no breakable converter given"})
            continue
        spawns += breakables(unquote(d.scalar("decl")), unquote(d.scalar("fxTagName")), "gore")
    edit = block("edit", kv("woundType", q("GORETYPE_FULL_BODY_GIBS")),
                 kv("woundFlags", q("WOUND_FLAGS_ENABLED_BY_DEFAULT")))
    _wound_sound(edit, leaf, e, sound, rows)
    edit.children.append(vis)
    if spawns:
        sb = block("spawnBreakables", kv("num", len(spawns)))
        for i, s in enumerate(spawns):
            sb.children.append(block(f"item[{i}]", kv("fxTagJoint", q(s["fxTagJoint"])),
                                     kv("entityDef", q(s["entityDef"]))))
        edit.children.append(block("spawning", sb))
    edit.children.append(block("damageRequirements", kv("totalDamageRequiredToGore", 0),
                               kv("frameDamageRequiredToGore", 0)))
    return Node("", children=[edit])


def build_sig_entity(model: str, fx: str, graph: str, af: str, eternal: Node) -> Node:
    """Eternal's signature gore entity (idGoreEntity) in 2016 form."""
    e = eternal.find("edit")
    # Some articulated helpers omit both timers. The caller applies the
    # stock body lifetime after it determines whether the figure is carried.
    timers = [kv(key, value) for key in ("fadeAfterMS", "removeAfterMS")
              if (value := e.scalar("fadeAndRemoval", key)) is not None]
    fade = [block("fadeAndRemoval", *timers)] if timers else []
    ev = block("editorVars", kv("placeable", "false"), eq=False)
    return Node("", children=[
        kv("class", q("idGoreEntity")), ev,
        block("edit", block("renderModelInfo", kv("model", q(model))), kv("fxDecl", q(fx)),
              block("afProperties", kv("articulatedFigure", q(af))),
              block("goreComponent", kv("goreGraph", q(graph))),
              *fade)])


__all__ = ["eternal_joint_groups", "damage_groups_for", "damage_groups_of", "build_wounds", "build_graph", "build_corpse_graph",
           "convert_sig_wound", "build_sig_entity", "wound_dir", "wound_folder",
           "Reach", "spawned_entity", "SIG_SUBGRAPH", "GORE_HIT_PREFIX"]
