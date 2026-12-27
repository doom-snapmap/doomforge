"""The one writer of a demon's SnapMap rows, from a source-neutral description.

SnapMap treats a demon through rows keyed on its spawn type (R-SM1, R-SM2): a ported demon gets every one of them,
written by this module from two inputs only: the stock demon it stands in for (:func:`choose_standin`, from facts
any source game gives) and the demon's own identity and look. No demon is named here; every value is the stand-in's
own row or the demon's own data.

What a demon's author writes for it: nothing. Its source game's adapter fills :class:`Demon` from the source data;
the recipe may name the stand-in (``snapmap.stands_in_for``, a stock demon's Toybox row or spawn flag).

The rows, one rule each (``test_doomforge_snapmap_contract`` proves them on the 18 stock demons: the writer fed a
stock demon as its own stand-in, with no number of its own, writes that demon's rows as the game ships them):

=========================  ============================================================================================
conductor ``aiTypeList``    ``{ aiType = "<the stand-in's type> <the demon's number>"; entityDef = <its def> }``: the
                            product gives the number a spawn type of the demon's own per map and reads the stand-in's
                            words as the stock demon it stands in for (snapmap-plus ``modregistry.h``); they are never
                            served
conductor ``globalAIMods``  the stand-in's row (the first that meets its type, as the engine takes it) with the
                            demon's number, so the editor's Health and Damage Modifiers apply; none when the stand-in
                            has none
``snapAIScore``             none: the kill's score lookup is keyed by spawn type, and Snapmap+ answers a ported
                            type with its stand-in's decl (snapmap-plus ``kill_score.h``), as its Player Score field
encounter                   the stand-in's single encounter's member (archetype, counts) of the demon's number, with
                            the demon's own strings
placeable                   ``idPlaceableSnapAIEncounter`` spawning that encounter
Toybox row                  inherits the stand-in's row (its category, budget, sounds and placement come with it); the
                            demon's own name, icon, model, pose, box, fx and nav class, the spawn-behaviour property of
                            a ranged stock row (Defend) when the demon fights from range, else a melee row's, and a
                            sort just after the stand-in
entityDef deltas            what every stock co-op demon's own entityDef sets alike (:func:`coop_deltas`, read from
                            the 18), the stand-in's ``aiDeathStat`` (the owner, Q4) and the demon's codex entry
waves, director tables     none (the owner, 2026-11-23): a port joins no wave, director table or group recipe;
and group recipes           they stay as shipped and a port is placed by its single encounter. The conductor
                            edit is the two type rows above alone (the product's spawn-type registry,
                            snapmap-plus ``modregistry.h``, and the editor's Health and Damage Modifiers)
the editor's pickers        none: the product grows the Single, List and Miniboss pickers with every installed
                            demon's single encounter (the owner, Q2)
=========================  ============================================================================================

Grade: read (the stock decls of build 13954591); the product's per-map types and composition: snapmap-plus tests.
"""

from __future__ import annotations

import dataclasses
import math
import re

from mounts.sdk.core.decl.decltext import Node, fmt, parse, quote, unquote, write
from mounts.sdk.doom2016.decls.build import block, kv
from mounts.sdk.doom2016.snapmap import stock as S

# The game files a demon's rows edit (copies at the game's names; the product applies the edits per map,
# snapmap-plus "Derived edits").
DECLS_DIR = "generated/decls/"
CONDUCTOR_FILE = DECLS_DIR + "entitydef/ai/conductor/coop/snapmap_default.decl"

# A pack's authoring IDs identify the conductor rows the product classifies per map.
FIRST_BIT = 19

# The base every stock codex entry of a demon inherits.
CODEX_BASE = "codex/demons/base"

# Ground Toybox placement box bounds (TL2 D6: taller than 192 starts below the floor;
# widest nav-mesh class a demon walks on is NAVMESH_TYPE_128).
TOYBOX_MAX_XY = 128
TOYBOX_MAX_Z = 192


def cap_toybox_size(size) -> tuple[int, int, int]:
    """Cap a ground Toybox renderInfo.size box to DOOM 2016's placeable bounds."""
    x, y, z = (int(v) for v in size)
    return min(x, TOYBOX_MAX_XY), min(y, TOYBOX_MAX_XY), min(z, TOYBOX_MAX_Z)


def stock_chainsaw_overheat(st: S.StockText, entitydef: str) -> str | None:
    """Read aiConstants.combat.chainsawMSToOverheat from a stock demon's entityDef."""
    ent = st.merged(f"entitydef/{entitydef}").get("edit")
    return ent.scalar("aiConstants", "combat", "chainsawMSToOverheat") if ent is not None else None


def number_for(member: int) -> int:
    if member < 11:
        return 1 << (FIRST_BIT + member)
    # Fill the remaining mod bits first. The first 1,034 IDs share no bits with a stock type.
    ordinal = member - 10
    return (1 << 29) | ((ordinal & 1023) << FIRST_BIT) | (ordinal >> 10)


# A Toybox row's navigation class is the one its entity walks (``movement.aasName``); a flyer's row has none. Read on
# the 18 stock rows: 16 name their entity's class; two name a smaller one than their entity walks (2016's own
# choice for those rows, not a rule; the test lists them by that fact).
AAS_NAV = {"aas_monster48": "NAVMESH_TYPE_48", "aas_monster96": "NAVMESH_TYPE_96", "aas_monster128": "NAVMESH_TYPE_128"}


def nav_of(aas_name: str | None, flying: bool) -> str | None:
    return None if flying else AAS_NAV.get((unquote(aas_name) or "").lower())


@dataclasses.dataclass(frozen=True)
class Facts:
    """What a stand-in is chosen by, from any game's data."""

    boss: bool          # its game's top tier
    flying: bool        # it flies (no navigation class)
    ranged: bool        # it fights from range (it can hold a position and fight: Defend)
    health: float       # its health component's max


def stock_facts(d: S.StockDemon) -> Facts:
    """A stock demon's facts as its own rows state them: SnapMap's own top tier is the demon no wave can spawn; a
    flyer's row has no navigation class; a ranged demon's row offers Defend."""
    return Facts(boss=not d.in_waves, flying=d.toybox["navMeshType"] is None, ranged=d.ranged, health=d.health or 0.0)


def choose_standin(facts: Facts, demons: dict[str, S.StockDemon]) -> S.StockDemon:
    """The stock demon a demon stands in for: among the given stock demons of its tier (all of them when none is),
    the ones that move and attack as it does (flyers among flyers, ranged among ranged; relaxed in that order when
    none does), then the nearest health on a log scale (a ratio), then the lowest spawn bit. A stock demon's own
    facts give back a demon with the same facts (the four 150-health melee zombies are one class)."""
    pool = [d for d in demons.values() if stock_facts(d).boss == facts.boss] or list(demons.values())
    for want in ((facts.flying, facts.ranged), (facts.flying, None), (None, None)):
        hit = [d for d in pool if (want[0] is None or stock_facts(d).flying == want[0]) and
               (want[1] is None or stock_facts(d).ranged == want[1])]
        if hit:
            pool = hit
            break
    return min(pool, key=lambda d: (abs(math.log(max(facts.health, 1.0) / max(d.health or 1.0, 1.0))),
                                    S.SPAWN_FLAGS.get(d.flag, 0)))


@dataclasses.dataclass
class Demon:
    """One demon's SnapMap identity, filled by its source game's adapter. Names are as the mod writes them."""

    entitydef: str
    placeable: str
    encounter: str
    name_tag: str
    desc_tag: str
    editor_model: str
    editor_web: str
    fx: str
    size: tuple[int, int, int]
    nav: str | None              # NAVMESH_TYPE_48/96/128, None for a flyer
    defend: bool                 # it fights from range: the spawn-behaviour picker offers Defend
    standin: S.StockDemon
    number: int | None           # the demon's own number (number_for); None writes a stock demon's own rows
    boss: bool = False           # its game's top tier: it stays out of the waves and group recipes
    codex: str | None = None     # its codex entry (a codex decl the mod carries), or None


def _type(d: Demon) -> str:
    """The value the demon's own rows name its type with: its number, or (the stock form) the stand-in's flag."""
    return str(d.number) if d.number is not None else d.standin.flag


def conductor_row(d: Demon) -> Node:
    words = d.standin.conductor_type + (f" {d.number}" if d.number is not None else "")
    return block("item", kv("aiType", quote(words)), kv("entityDef", quote(d.entitydef)))


def mods_row(d: Demon) -> Node | None:
    if d.standin.mods is None:
        return None
    return block("item", kv("aiType", quote(_type(d))), *(kv(k, v) for k, v in d.standin.mods.items()))


def encounter(d: Demon, single: Node) -> Node:
    """The demon's single encounter: `single` (the stand-in's single encounter) with its member naming the demon's
    type and the demon's own strings."""
    member = S.items(single.find("edit", "memberList"))[0]
    item = block("item[0]", kv("memberType", quote(_type(d))),
                 *(c.copy() for c in member.children if c.key != "memberType"))
    return Node("", children=[block("edit", block("memberList", kv("num", 1), item),
                                    kv("displayStringId", quote(d.name_tag)),
                                    kv("descriptionStringId", quote(d.desc_tag)))])


def placeable(d: Demon) -> Node:
    return Node("", children=[kv("class", quote("idPlaceableSnapAIEncounter")),
                              block("editorVars", kv("placeable", "false"), eq=False),
                              block("edit", kv("encounterToSpawn", quote(d.encounter)))])


def spawn_behavior(defend: bool, demons: dict[str, S.StockDemon]) -> Node:
    """The spawn-behaviour property as a ranged stock row has it (its inspector offers Defend), or as a melee row has
    it: its inspector and description both, whichever row the demon's own inherits."""
    rows = sorted((d for d in demons.values() if d.ranged == defend and d.spawn_behavior is not None),
                  key=lambda d: S.SPAWN_FLAGS.get(d.flag, 0))
    own = rows[0].spawn_behavior if rows else None
    return block("item[4]", *(c.copy() for c in (own.children if own is not None else ())
                              if c.key in ("inspector", "descriptionTag")))


def placement_arrow(size: Node, override: Node | None) -> Node:
    """Keep the stand-in's native placement arrow when the imported hover box changes."""
    if override and any(float(c.value) for c in override.children):
        return override.copy()
    # On both renderers an all-zero arrow scales in XY by 4% of the larger horizontal extent.
    horizontal = max(1.0, max(float(size.scalar(axis, default="0")) for axis in "xy") * .04)
    return block("arrowSize", kv("x", fmt(horizontal)), kv("y", fmt(horizontal)), kv("z", 1))


def toybox_row(d: Demon, demons: dict[str, S.StockDemon], icon: str | None = None) -> Node:
    """The Toybox row: the stand-in's row, then the demon's own fields in the order every stock row writes them."""
    sort = d.standin.toybox["sortPriority"]
    edit = block("edit",
                 *([kv("navMeshType", quote(d.nav))] if d.nav else []),
                 *([kv("previewImage", quote(icon))] if icon else []),
                 kv("displayNameTag", quote(d.name_tag)),
                 kv("displayDescriptionTag", quote(d.desc_tag)),
                 *([kv("sortPriority", int(sort.value) + (1 if d.number is not None else 0))] if sort is not None
                   else []),
                 kv("entityDef", quote(d.placeable)),
                 block("renderInfo", kv("renderModelName", quote(d.editor_model)), kv("alwaysDrawBounds", "false"),
                       kv("alwaysDrawLabel", "false"),
                       block("size", kv("x", d.size[0]), kv("y", d.size[1]), kv("z", d.size[2]))),
                 block("eventInfo", kv("animWebDecl", quote(d.editor_web))),
                 block("fxInfo", kv("fxDecl", quote(d.fx) if d.fx else "NULL")),
                 block("propertySheets", block("item[0]", block("properties", spawn_behavior(d.defend, demons)))),
                 block("buildGameRefEntityDefs", kv("num", 1), kv("item[0]", quote(d.entitydef))))
    if d.number is not None:
        stock = d.standin.toybox
        edit.get("renderInfo").children.append(placement_arrow(stock["renderInfo.size"], stock["renderInfo.arrowSize"]))
    return Node("", children=[kv("inherit", quote(d.standin.row)), edit])


def coop_deltas(st: S.StockText, demons: dict[str, S.StockDemon]) -> list[tuple[tuple[str, ...], Node]]:
    """The fields every stock co-op demon's own entityDef sets to one value (read from the 18 co-op entityDefs, no
    field named here): their paths below ``edit`` and the value (R-SM1 finding 7)."""
    own = [st.tree(f"entitydef/{d.entitydef}").get("edit") for d in demons.values()]
    if not own or any(e is None for e in own):
        return []

    def same(path):
        nodes = [e.find(*path) for e in own]
        if any(n is None for n in nodes):
            return None
        text = write(Node("", children=[nodes[0]]))
        return nodes[0] if all(write(Node("", children=[n])) == text for n in nodes[1:]) else None

    out = []
    for child in own[0].children or ():
        n = same((child.key,))
        if n is not None:
            out.append(((child.key,), n.copy()))
        elif child.is_block:
            for sub in child.children or ():
                m = same((child.key, sub.key))
                if m is not None:
                    out.append(((child.key, sub.key), m.copy()))
    return out


def entity_deltas(d: Demon, st: S.StockText, demons: dict[str, S.StockDemon]) -> list[tuple[tuple[str, ...], Node]]:
    """What the demon's entityDef sets for SnapMap: the co-op deltas, the stand-in's faction, its kill stat, its codex
    entry.

    The faction is the stand-in's (R-TG1, read on 13954591): DOOM 2016 relates two AIs, and an AI and a player, by
    the faction name an actor carries (entity +0x4EC0: its entityDef's ``factionName``, replaced by ``team_<n>_demon``
    when SnapMap gives it a team), through the faction graph (``ai/coop`` in co-op); a demon's senses rebuild those
    relations every think (UpdateRelations VK 0x1404AA490). A ported demon without one inherits ``ai/default``'s
    ``enemy``: hostile to players, but outside the demon-to-demon links its stand-in has (who infights with whom).
    The spawn type is not read on that path."""
    out = coop_deltas(st, demons)
    if d.standin.faction_name:
        out.append((("factionName",), kv("factionName", quote(d.standin.faction_name))))
    if d.standin.faction is not None:
        out.append((("faction",), d.standin.faction.copy()))
    if d.standin.death_stat:
        out.append((("aiConstants", "aiDeathStat"), kv("aiDeathStat", quote(d.standin.death_stat))))
    if d.codex:
        out.append((("aiConstants", "aiDeathCodex"), kv("aiDeathCodex", quote(d.codex))))
    return out


def codex(d: Demon) -> Node:
    """The demon's codex entry (2016's form: a ``codex/demons/base`` heir naming its strings and its kill stat), so a
    kill adds an entry instead of a NULL one (R-R1)."""
    return Node("", children=[kv("inherit", quote(CODEX_BASE)), block(
        "edit", kv("headerString", quote(d.name_tag)), kv("discoveredDisplayString", quote(d.name_tag)),
        kv("descriptionString", quote(d.desc_tag)),
        *([block("monsterTemplateData", kv("killsStat", quote(d.standin.death_stat)))] if d.standin.death_stat
          else []))])


def borrowed(index) -> dict[str, str]:
    """The game's names a demon's SnapMap rows name (SnapMap's own conventions every stock demon follows, borrowed
    as DOOM 2016's drops, kill score and highlight are, PLATFORM Fidelity): every name in the co-op deltas, the stock
    Toybox rows a row inherits, the codex entries' base. Each with its reason."""
    st, demons = S.StockText(index), S.read(index)
    out = {d.row: "a stock SnapMap demon's Toybox row a ported demon's row inherits (its stand-in's)"
           for d in demons.values()}
    out[CODEX_BASE] = "the base every stock codex entry of a demon inherits"
    for _path, node in coop_deltas(st, demons):
        text = write(Node("", children=[node]))
        for name in re.findall(r'"([^"\s]+)"', text):
            out[name] = "what every stock SnapMap demon's co-op entityDef names (the co-op drops, outline, tracking)"
    for d in demons.values():
        if d.faction_name:
            out.setdefault(d.faction_name, "a stock SnapMap demon's faction name, which a port takes from its stand-in so "
                                           "2016's faction graph relates it as the stand-in (R-TG1)")
        if d.faction is not None:
            for name in re.findall(r'"([^"\s]+)"', write(Node("", children=[d.faction]))):
                out.setdefault(name, "a stock SnapMap demon's faction decl, which a port takes from its stand-in (R-TG1)")
        if d.spawn_behavior is not None:
            for name in re.findall(r'"([^"\s]+)"', write(Node("", children=[d.spawn_behavior]))):
                out.setdefault(name, "the spawn-behaviour picker a stock SnapMap demon's row names (its Defend or not)")
    return out


def apply_deltas(edit: Node, deltas: list[tuple[tuple[str, ...], Node]]) -> None:
    """Set each delta into an entityDef's ``edit`` block (the parent blocks made where missing)."""
    for path, node in deltas:
        box = edit
        for key in path[:-1]:
            box = box.ensure(key)
        have = box.get(path[-1])
        if have is not None:
            box.children[box.children.index(have)] = node.copy()
        else:
            box.children.append(node.copy())


__all__ = ["Demon", "Facts", "FIRST_BIT", "number_for", "nav_of", "AAS_NAV", "CONDUCTOR_FILE", "choose_standin", "stock_facts",
           "conductor_row", "mods_row", "encounter", "placeable", "spawn_behavior", "toybox_row",
           "coop_deltas", "DECLS_DIR", "entity_deltas", "codex", "borrowed", "CODEX_BASE", "apply_deltas"]
