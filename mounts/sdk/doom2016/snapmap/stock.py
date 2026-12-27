"""The SnapMap contract of DOOM 2016's own demons, read from the installed game.

SnapMap knows a demon through rows keyed on its spawn type (R-SM1 section 2): its Toybox row
(``snapeditorentitydef/demons/<x>_enc``), the placeable that row places, the encounter that placeable spawns, the
co-op entityDef the row builds, the conductor's ``aiTypeList`` and ``globalAIMods`` rows, its ``snapAIScore`` decl,
the encounter pickers that offer its single encounter, and the encounters SnapMap chooses for the author (the
director tables' and the group recipes') whose members name its type. :func:`read` gathers every stock demon's rows
from the game's own decls; :mod:`doomforge.doom2016.snapmap.contract` writes a demon's rows from a description, and
its test proves the writer on these 18 before a port is trusted to it.

Read on build 13954591's installed decls (``snap_gameresources`` and ``gameresources``); grade: read.
"""

from __future__ import annotations

import dataclasses
import math
import re
from functools import lru_cache

from mounts.sdk.core.decl.decltext import Node, parse, quote, unquote

DECLS = "generated/decls/"
ROWS = "snapeditorentitydef/demons/"
ROW_BASE = "demons/demon_base"
CONDUCTOR = "entitydef/ai/conductor/coop/snapmap_default"
SINGLE = "snappropertyinspector_whitelistencounterdecl/single_encounters_white_list_inspector"
LIST = "snappropertyinspector_whitelistencounterdecllist/single_encounters_white_list_list_inspector"
BOSS = "snappropertyinspector_whitelistencounterdecllist/boss_encounters_white_list_list_inspector"
GROUP = "snappropertyinspector_whitelistencounterdecl/group_encounters_white_list_inspector"
PICKERS = {"single": SINGLE, "list": LIST, "boss": BOSS}
INSPECTOR_RANGED = "snap_ai_spawn_behavior_enum_inspector_ranged"
INSPECTOR_MELEE = "snap_ai_spawn_behavior_enum_inspector_melee"

# spawnAIType_t, 13954591 (reference/enumvals_schema.json; the product's modregistry.c holds the same table)
SPAWN_FLAGS = {
    "SPAWN_AI_TYPE_ZOMBIE_SCIENTIST": 1 << 0, "SPAWN_AI_TYPE_ZOMBIE_SECURITY": 1 << 1, "SPAWN_AI_TYPE_IMP": 1 << 2,
    "SPAWN_AI_TYPE_HELL_SOLDIER": 1 << 3, "SPAWN_AI_TYPE_SHOTGUN_SOLDIER": 1 << 4, "SPAWN_AI_TYPE_BEAM_DEMON": 1 << 5,
    "SPAWN_AI_TYPE_HELL_KNIGHT": 1 << 6, "SPAWN_AI_TYPE_BARON": 1 << 7, "SPAWN_AI_TYPE_MANCUBUS": 1 << 8,
    "SPAWN_AI_TYPE_CYBER_MANCUBUS": 1 << 9, "SPAWN_AI_TYPE_ARCHVILE": 1 << 10, "SPAWN_AI_TYPE_REVENANT": 1 << 11,
    "SPAWN_AI_TYPE_CACODEMON": 1 << 12, "SPAWN_AI_TYPE_PINKY": 1 << 13, "SPAWN_AI_TYPE_SPECTRE": 1 << 14,
    "SPAWN_AI_TYPE_LOST_SOUL": 1 << 15, "SPAWN_AI_TYPE_ZOMBIE_WELDER": 1 << 16, "SPAWN_AI_TYPE_ANY_ZOMBIE": 1 << 17,
    "SPAWN_AI_TYPE_ZOMBIE_UNWILLING": 1 << 18, "SPAWN_AI_TYPE_ANY": 1 << 30,
}


class StockText:
    """Decl texts and inherit-merged trees of the installed game, by decl path below ``generated/decls/``."""

    def __init__(self, index):
        self.index = index

    def has(self, decl: str) -> bool:
        return self.index.has_path(DECLS + decl + ".decl")

    @lru_cache(maxsize=None)
    def text(self, decl: str) -> str:
        return self.index.read(DECLS + decl + ".decl").decode("utf-8", "replace")

    @lru_cache(maxsize=None)
    def tree(self, decl: str) -> Node:
        return parse(self.text(decl))

    def merged(self, decl: str) -> Node:
        """The decl's tree with its ``inherit`` chain applied (the parent first; a child's block merges into the
        parent's by key, a scalar replaces)."""
        folder = decl.split("/", 1)[0]
        own = self.tree(decl)
        parent = unquote(own.scalar("inherit"))
        if not parent or not self.has(f"{folder}/{parent}"):
            return own.copy()
        base = self.merged(f"{folder}/{parent}")
        _merge(base, own)
        return base

    def names(self, folder: str) -> list[str]:
        """Every decl name under ``generated/decls/<folder>/`` the game ships."""
        prefix = (DECLS + folder + "/").lower()
        out = {r.path[len(prefix):-5] for r in self.index.rows if r.path.lower().startswith(prefix) and
               r.path.lower().endswith(".decl")}
        return sorted(out)


def _merge(base: Node, own: Node) -> None:
    for child in own.children or ():
        if child.key == "inherit":
            continue
        have = base.get(child.key)
        if have is not None and have.is_block and child.is_block:
            _merge(have, child)
        elif have is not None:
            base.children[base.children.index(have)] = child.copy()
        else:
            base.children.append(child.copy())


def items(block: Node | None) -> list[Node]:
    """A ``num``/``item[i]`` list's items, in order."""
    if block is None:
        return []
    found = [(int(m.group(1)), c) for c in block.children or () if (m := re.fullmatch(r"item\[(\d+)\]", c.key))]
    return [c for _, c in sorted(found, key=lambda x: x[0])]


SCRIPTED_COMBAT_KEY = "smp_scripted_combat"
SCRIPTED_COMBAT_LAYER = "common"


def bind_scripted_combat(edit: Node, source_edit: Node, behavior: Node) -> None:
    """Opt this actor into native idle and search while its script owns combat."""
    behavior.set("aiFSMManagerDeclLayersConfig", quote(SCRIPTED_COMBAT_LAYER))
    path = ("aiEditable", "tempMemoryData")
    memory = edit.ensure("aiEditable").ensure("tempMemoryData")

    def active_rows(memory):
        rows = items(memory)
        return rows[:int(memory.scalar("num", default=str(len(rows))))] if memory else []

    rows = active_rows(memory)
    assigned = {r.scalar("key") for r in rows}
    rows.extend(r for r in active_rows(source_edit.find(*path)) if r.scalar("key") not in assigned)
    kept = [r.copy() for r in rows if unquote(r.scalar("key")) != SCRIPTED_COMBAT_KEY]
    kept.append(Node("", children=[Node("key", quote(SCRIPTED_COMBAT_KEY)), Node("value", "1")]))
    for i, row in enumerate(kept):
        row.key = f"item[{i}]"
    memory.children = [Node("num", str(len(kept))), *kept]


def apply_field_of_view(edit: Node, source_edit: Node, stock_actor: Node) -> tuple[str | None, str | None]:
    """Both source games express sight in degrees. DOOM 2016 stores the angle under value."""
    path = ("aiEditable", "perception", "fieldOfView")
    for origin, field in (("source", source_edit.find(*path)), ("stand-in", stock_actor.find("edit", *path))):
        if field is None:
            continue
        if field.children is None:
            field = Node("fieldOfView", children=[Node("value", value=field.value)])
        value = field.scalar("value")
        if len(field.children) != 1 or value is None or not math.isfinite(float(value)):
            raise ValueError(f"Unsupported {origin} AI field of view: expected one angle in degrees.")
        perception = edit.ensure("aiEditable").ensure("perception")
        perception.remove("fieldOfView")
        perception.children.append(field.copy())
        return origin, value
    return None, None


def flags_of(value: str | None) -> list[str]:
    return (unquote(value) or "").split()


def type_bits(value: str | None) -> int:
    bits = 0
    for w in flags_of(value):
        bits |= SPAWN_FLAGS.get(w, int(w) if w.isdigit() else 0)
    return bits


@dataclasses.dataclass
class StockDemon:
    """One stock SnapMap demon's rows, as the game ships them."""

    row: str                     # its Toybox row, demons/<x>_enc
    flag: str                    # its own spawnAIType_t name
    conductor_type: str          # its conductor row's aiType (a zombie's names ANY_ZOMBIE too)
    entitydef: str               # the co-op entityDef its row builds and the conductor lists
    placeable: str
    encounter: str               # the single encounter its placeable spawns
    toybox: dict                 # the row's own edit fields the contract writes (inherit-merged)
    score: dict | None           # its snapAIScore edit: baseScore, fallOffRate
    mods: dict | None            # its globalAIMods row (the first that meets its type; the fields besides aiType)
    pickers: list[str]           # the pickers that offer its single encounter: single, list, boss
    waves: list[str]             # the stock encounters SnapMap chooses with a member that spawns only its type
    in_waves: bool               # some encounter SnapMap chooses can spawn it (a member's mask meets its type)
    death_stat: str | None       # aiConstants.aiDeathStat of its entityDef (inherit chain)
    death_codex: str | None      # aiConstants.aiDeathCodex
    faction_name: str | None     # factionName of its entityDef: its node in the faction graph (inherit chain)
    faction: Node | None         # its entityDef's faction block (myFaction)
    health: float | None         # its health component's max
    ranged: bool                 # its row offers the ranged spawn-behaviour inspector (Defend)
    placeable_row: bool          # an author can place it from the Toybox (the Summoner's row cannot)
    spawn_behavior: Node | None  # its row's spawn-behaviour property (propertySheets item[0] properties item[4])


def row_names(st: StockText) -> list[str]:
    return [f"demons/{n}" for n in st.names("snapeditorentitydef/demons") if f"demons/{n}" != ROW_BASE]


def chosen_encounters(st: StockText) -> list[str]:
    """The encounters SnapMap chooses for the author: every director table's entries and the group picker's
    recipes (never a single encounter an author picks by name, nor a Toybox placeable's)."""
    out: set[str] = set()
    for t in st.names("snapaiencountertable"):
        tree = st.tree(f"snapaiencountertable/{t}")
        for it in items(tree.find("edit", "weightedEncounterTable")):
            name = unquote(it.scalar("encounter"))
            if name:
                out.add(name.lower())
    for it in items(st.tree(GROUP).find("edit", "validEncounters")):
        out.add((unquote(it.value) or "").lower())
    return sorted(n for n in out if n and st.has(f"snapaiencounter/{n}"))


def read(index) -> dict[str, StockDemon]:
    """Every stock SnapMap demon's rows, by its spawn-type flag."""
    st = StockText(index)
    conductor = st.merged(CONDUCTOR)
    flag_of_def: dict[str, str] = {}
    for it in items(conductor.find("edit", "aiTypeList")):
        flag_of_def[(unquote(it.scalar("entityDef")) or "").lower()] = unquote(it.scalar("aiType")) or ""
    mods = [(type_bits(it.scalar("aiType")), {c.key: c.value for c in it.children if c.key != "aiType"})
            for it in items(conductor.find("edit", "globalAIMods"))]
    scores = []          # (mask, score), in the game's decl order: the engine takes the first that meets a type
    for name in st.names("snapaiscore"):
        e = st.tree(f"snapaiscore/{name}").get("edit")
        if e is not None and e.scalar("aiType"):
            scores.append((type_bits(e.scalar("aiType")),
                           {"name": name, "baseScore": e.scalar("baseScore"), "fallOffRate": e.scalar("fallOffRate")}))
    picker_sets = {k: {(unquote(it.value) or "").lower() for it in items(st.tree(p).find("edit", "validEncounters"))}
                   for k, p in PICKERS.items()}
    chosen = chosen_encounters(st)
    members = {n: [type_bits(m.scalar("memberType")) for m in items(st.tree(f"snapaiencounter/{n}").find(
        "edit", "memberList"))] for n in chosen}
    out: dict[str, StockDemon] = {}
    for row in row_names(st):
        tb = st.merged(f"snapeditorentitydef/{row}").get("edit")
        own = st.tree(f"snapeditorentitydef/{row}").get("edit")
        placeable = unquote(own.scalar("entityDef"))
        built = unquote(own.scalar("buildGameRefEntityDefs", "item[0]"))
        enc = unquote(st.tree(f"entitydef/{placeable}").scalar("edit", "encounterToSpawn"))
        ctype = flag_of_def.get((built or "").lower(), "")
        flag = flags_of(quote(ctype))[0] if ctype else ""
        bit, cbits = SPAWN_FLAGS.get(flag, 0), type_bits(quote(ctype))
        ent = st.merged(f"entitydef/{built}").get("edit")
        inspector = unquote(tb.scalar("propertySheets", "item[0]", "properties", "item[4]", "inspector"))
        health = ent.scalar("aiHealth", "components", "components[0]", "max") if ent is not None else None
        out[flag] = StockDemon(
            row=row, flag=flag, conductor_type=ctype, entitydef=built, placeable=placeable, encounter=enc,
            toybox={k: tb.find(*k.split(".")) for k in ("navMeshType", "sortPriority", "renderInfo.size", "renderInfo.arrowSize",
                                                        "eventInfo.selectedEvent.sound", "eventInfo.placedEvent.sound",
                                                        "placementFlags", "flags")},
            score=next((s for m, s in scores if m & bit), None), mods=next((r for m, r in mods if m & cbits), None),
            pickers=[k for k, s in picker_sets.items() if (enc or "").lower() in s],
            waves=[n for n in chosen if any(m and not m & ~cbits for m in members[n])],
            in_waves=any(m & cbits for n in chosen for m in members[n]),
            death_stat=unquote(ent.scalar("aiConstants", "aiDeathStat")) if ent is not None else None,
            death_codex=unquote(ent.scalar("aiConstants", "aiDeathCodex")) if ent is not None else None,
            faction_name=unquote(ent.scalar("factionName")) if ent is not None else None,
            faction=ent.find("faction") if ent is not None else None,
            health=float(health) if health is not None else None,
            ranged=inspector == INSPECTOR_RANGED,
            placeable_row=(unquote(tb.scalar("flags", "placeable")) or "true") != "false",
            spawn_behavior=tb.find("propertySheets", "item[0]", "properties", "item[4]"),
        )
    return out


__all__ = ["StockDemon", "StockText", "SPAWN_FLAGS", "PICKERS", "CONDUCTOR", "read", "chosen_encounters", "items",
           "type_bits", "flags_of", "row_names", "INSPECTOR_RANGED", "INSPECTOR_MELEE"]
