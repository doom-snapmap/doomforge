"""A DOOM Eternal demon's SnapMap contract: the facts its stand-in is chosen by, from its Eternal data, and its
description for the 2016 writer (``doomforge.doom2016.snapmap.contract``, which holds every row's rule).

Keyed on Eternal's own data, never on a demon's name (checked on the two ported demons' data; grade:
read for the decl fields, inferred for what they mean to SnapMap):

=============  ==========================================================================================================
boss           Eternal's encounter budget puts it at the top: its behaviour's ``monsterClass`` is
               ``AI_SIZE_CLASS_BOSS``, or the price Eternal's encounter populations give it (``actorpopulation``
               ``aiTypeDefAssignments[].pointValue``, "point value for this AI when spawning from a budget") is the
               highest of every demon they price outside that class. Its stand-in is a stock demon no SnapMap
               wave spawns, every other demon's one that waves spawn (the owner, 2026-11-19: the boss at the top of
               Eternal's roster, the rest of the superheavy tier as heavies; no port joins a wave itself, the owner
               2026-11-23). Read on the install (R-SM3): no Eternal
               field marks a boss
               within the superheavy class (``AI_SIZE_CLASS_SUPERHEAVY`` for five demons, its own "no bosses"
               population lists them all), so the cut is the price, Eternal's own measure of how much of an
               encounter a demon is: 100 at the top of the class, 64 to 91 for the other four, 150 and up for the
               boss class
               (an open question to the owner, R-SM3 Q1: Eternal's own boss class alone would let every superheavy
               join)
ranged         its starting inventory holds a weapon decl (``weapon/...``): it fights from range, so it can hold a
               position (the spawn-behaviour picker offers Defend, which the Enemy SDK's generic tier honours)
flying         no Eternal field read yet says so (no flying demon has been ported); the recipe states it
               (``snapmap.flying``) until one is
health         ``aiHealth.components.components[0].max`` (the port keeps Eternal's health; the stand-in nearest it)
text           the name and description of the codex entry its death adds (``aiConstants.aiDeathCodex``:
               ``headerName``, ``discoveredDescription``), in every language Eternal's string tables carry and DOOM
               2016 holds, with an optional English Toybox line under the recipe's ``string_keys.toybox``
=============  ==========================================================================================================

The recipe may name the stand-in instead (``snapmap.stands_in_for``: a stock demon's Toybox row or spawn flag), an
author's choice (ARCHITECTURE rule 5); the emit report records which.
"""

from __future__ import annotations

from dataclasses import replace
from functools import lru_cache

from mounts.sdk.core.decl.decltext import unquote
from mounts.sdk.core.decl.inherit import resolved
from mounts.sdk.doom2016.snapmap import contract as C
from mounts.sdk.doom2016.snapmap import stock as S

BOSS_CLASS = "AI_SIZE_CLASS_BOSS"


def chain(tree_of, decl_type: str, name: str) -> list:
    """A decl's inherit chain in Eternal's decls, nearest first, as trees (`tree_of(type, name)` -> tree or None)."""
    out, seen = [], set()
    while name and name not in seen:
        seen.add(name)
        t = tree_of(decl_type, name)
        if t is None:
            break
        out.append((name, t))
        name = unquote(t.scalar("inherit"))
    return out


def chassis_chain(tree_of, entity: str) -> list[str]:
    """The entity's inherit chain in Eternal's decls."""
    return [n for n, _t in chain(tree_of, "entitydef", entity)]


def _inherited(tree_of, decl_type: str, name: str, *path: str) -> str | None:
    """A scalar of a decl as its inherit chain gives it (the nearest decl that writes it)."""
    for _n, t in chain(tree_of, decl_type, name):
        v = t.scalar("edit", *path)
        if v is not None:
            return unquote(v)
    return None


def size_class(tree_of, entity: str) -> str | None:
    """The ``monsterClass`` of the behaviour decl an entityDef names (``aiEditable.behaviors.decl``)."""
    behavior = _inherited(tree_of, "entitydef", entity, "aiEditable", "behaviors", "decl")
    return _inherited(tree_of, "aibehavior", behavior, "monsterClass") if behavior else None


@lru_cache(maxsize=None)
def encounter_prices(game) -> dict[str, tuple[int, str | None]]:
    """Eternal's encounter budget: every entityDef its populations price (``actorpopulation``, every decl), with the
    price and its size class. A demon priced twice keeps the higher price (read: every population that prices one
    demon gives it the same)."""
    tree_of = lambda t, n: game.tree(t, n) if n else None
    out: dict[str, tuple[int, str | None]] = {}
    for name in game.names("actorpopulation"):
        tree = game.tree("actorpopulation", name)
        for it in S.items(tree.find("edit", "aiTypeDefAssignments") if tree is not None else None):
            entity, price = unquote(it.scalar("entityDef")), it.scalar("pointValue")
            if entity and price is not None:
                p = int(float(price))
                if p > out.get(entity.lower(), (-1, None))[0]:
                    out[entity.lower()] = (p, size_class(tree_of, entity))
    return out


def boss(tree_of, entity: str, game=None) -> bool:
    """Whether the demon is its game's boss (the module's table: ``boss``). `tree_of` reads the demon's decls (its
    closure); `game` the installed game's shared tables (``doomforge.eternal.read.game``)."""
    if size_class(tree_of, entity) == BOSS_CLASS:
        return True
    if game is None:
        from mounts.doom_eternal.eternal.read.game import GAME as game
    prices = encounter_prices(game)
    top = max((p for p, cls in prices.values() if cls != BOSS_CLASS), default=None)
    own = next((prices[n.lower()][0] for n in chassis_chain(tree_of, entity) if n.lower() in prices), None)
    return own is not None and top is not None and own >= top


def facts(tree_of, entity: str, recipe: dict, game=None) -> C.Facts:
    """The demon's facts as its entityDef's inherit chain gives them (a fodder entityDef may leave its inventory and
    health to its base, as the third ported demon's does)."""
    edit = resolved(tree_of, "entitydef", entity).get("edit")
    inv = edit.find("startingInventory")
    weapons = [unquote(c.scalar("inventoryDecl")) or "" for c in (inv.children if inv is not None else ())
               if c.key.startswith("item[")]
    health = edit.scalar("aiHealth", "components", "components[0]", "max")
    return C.Facts(boss=boss(tree_of, entity, game),
                   flying=bool((recipe.get("snapmap") or {}).get("flying", False)),
                   ranged=any(w.startswith("weapon/") for w in weapons),
                   health=float(health) if health is not None else 0.0)


def standin(tree_of, entity: str, recipe: dict, demons: dict[str, S.StockDemon]) -> S.StockDemon:
    """The stock demon the demon stands in for: the recipe's choice, else the 2016 writer's rule on its facts over
    the stock demons an author can place (a hidden stock demon, the Summoner, is no one's stand-in)."""
    named = (recipe.get("snapmap") or {}).get("stands_in_for")
    if named:
        for d in demons.values():
            if named in (d.row, d.flag):
                return d
        raise ValueError(f"demon {recipe.get('demon')!r}: snapmap.stands_in_for is {named!r}, which is no stock "
                         f"SnapMap demon; write one of: {', '.join(sorted(d.row for d in demons.values()))}")
    placeable = {k: d for k, d in demons.items() if d.placeable_row}
    return C.choose_standin(facts(tree_of, entity, recipe), placeable)


def describe(tree_of, eternal_entity: str, recipe: dict, demons: dict[str, S.StockDemon], *, prefix: str,
             number: int, names=None, aas_name: str | None = None, size=(0, 0, 0)) -> C.Demon:
    """The demon's description for the 2016 writer. `prefix` is the mod's name prefix (``mods/<salt>/`` or the
    generator's token form); `names` the chassis names (the generator's) where the editor model, pose, fx and codex
    are known; `aas_name` the ``movement.aasName`` its entityDef walks."""
    e = recipe["entity"]
    f = facts(tree_of, eternal_entity, recipe)
    keys = recipe.get("string_keys") or {}
    return C.Demon(
        entitydef=prefix + e["entitydef"], placeable=prefix + e["placeable"], encounter=prefix + e["encounter"],
        name_tag=names.name_tag if names else "#str_" + keys.get("name", ""),
        desc_tag=names.desc_tag if names else "#str_" + keys.get("desc", ""),
        editor_model=prefix + names.editor_md6 if names else "", editor_web=prefix + names.editor_web if names else "",
        fx=prefix + names.fx if names else "", size=tuple(size), nav=C.nav_of(aas_name, f.flying), defend=f.ranged,
        standin=standin(tree_of, eternal_entity, recipe, demons), number=number, boss=f.boss,
        codex=prefix + names.codex if names and names.codex else None)


def report(d: C.Demon, f: C.Facts, recipe: dict) -> dict:
    """What the emit report says of the demon's SnapMap contract."""
    out = {"stands_in_for": d.standin.row, "spawn_flag": d.standin.flag, "conductor_type": d.standin.conductor_type,
           "chosen_by": "recipe" if (recipe.get("snapmap") or {}).get("stands_in_for") else "rule",
           "facts": {"boss": f.boss, "flying": f.flying, "ranged": f.ranged, "health": f.health},
           "number": d.number, "kill_stat": d.standin.death_stat, "score": d.standin.score}
    if recipe.get("scripts"):
        out.update(native_layer=S.SCRIPTED_COMBAT_LAYER, scripted_combat_key=S.SCRIPTED_COMBAT_KEY)
    return out


# Eternal's string tables (``strings/<stem>.blang``) by language code, as DOOM 2016's are named
# (``doomforge.doom2016.strings``): the stems both games share, and Eternal's two Chinese tables by script (DOOM 2016's
# ``chinese`` is Traditional). A code DOOM 2016 has no table for is not written.
ETERNAL_LANGUAGES = {
    "english": "en", "french": "fr", "german": "de", "italian": "it", "spanish": "es", "latin_spanish": "es-419",
    "portuguese": "pt", "polish": "pl", "russian": "ru", "japanese": "ja", "traditional_chinese": "zh-Hant",
    "simplified_chinese": "zh-Hans", "korean": "ko",
}


def codex_text_keys(tree_of, entity: str) -> tuple[str, str] | None:
    """The ``#str_`` keys of the name and description of the codex entry the demon's death adds in Eternal
    (``aiConstants.aiDeathCodex``: ``headerName``, ``discoveredDescription``), or None when it names none."""
    codex = _inherited(tree_of, "entitydef", entity, "aiConstants", "aiDeathCodex")
    if not codex:
        return None
    name = _inherited(tree_of, "codex", codex, "headerName")
    desc = _inherited(tree_of, "codex", codex, "discoveredDescription")
    return (name, desc) if name and desc else None


def strings(tree_of, entity: str, recipe: dict, game=None) -> dict[str, dict[str, str]]:
    """The demon's Toybox and codex text (its recipe's ``string_keys`` name and desc), per language code: the text of
    its Eternal codex entry in every language Eternal ships and DOOM 2016 holds (the owner, 2026-11-19).
    A demon whose Eternal data names no codex text keeps its recipe's ``strings`` (English)."""
    from mounts.sdk.doom2016.strings import DEFAULT, LANGUAGES

    k = recipe["string_keys"]
    own = {DEFAULT: {k["name"]: recipe["strings"][k["name"]], k["desc"]: recipe["strings"][k["desc"]]}}
    keys = codex_text_keys(tree_of, entity)
    out: dict[str, dict[str, str]] = {}
    if keys:
        if game is None:
            from mounts.doom_eternal.eternal.read.game import GAME as game
        for stem in game.languages():
            code = ETERNAL_LANGUAGES.get(stem)
            if code not in LANGUAGES:
                continue
            name, desc = game.text(keys[0], stem), game.text(keys[1], stem)
            if name and desc:
                out[code] = {k["name"]: name, k["desc"]: desc}
    if DEFAULT not in out:
        out = own
    if toybox := k.get("toybox"):
        if toybox in (k["name"], k["desc"]) or not recipe["strings"].get(toybox, "").strip():
            raise ValueError("string_keys.toybox requires its own nonempty string")
        for code, row in out.items():
            # Keep the existing localized description where the recipe supplies only English.
            row[toybox] = recipe["strings"][toybox] if code == DEFAULT else row[k["desc"]]
    return out


def _editor_demon(d: C.Demon, recipe: dict) -> C.Demon:
    """Only the encounter and its editor row take the short description."""
    key = recipe.get("string_keys", {}).get("toybox")
    return replace(d, desc_tag="#str_" + key) if key else d


def build(ctx, recipe: dict, number: int) -> dict:
    """The decl generator's side (``doomforge.eternal.rules.chassis.decls``): the demon's placeable, Toybox row,
    encounter and codex entry as mod decls, and its entityDef's SnapMap deltas (the generator built the
    entityDef first). The conductor's rows and the waves' members are game-file edits the emitter composes
    (``eternal/emit/stages/snapmap.py``). Returns the emit report's ``snapmap`` record."""
    from mounts.doom_eternal.eternal.rules.chassis import size as SZ
    from mounts.doom_eternal.eternal.rules.chassis.aibuild import toybox_size
    from mounts.doom_eternal.eternal.rules.chassis.core import PREFIX, OutDecl

    N = ctx.names
    e = recipe["entity"]
    tree_of = lambda t, n: ctx.src.tree(t, n) if n and ctx.src.has(t, n) else None
    st = S.StockText(ctx.stock)
    demons = S.read(ctx.stock)
    entity = ctx.out[("entityDef", N.entity)].root
    aas = entity.scalar("edit", "aiConstants", "movement", "aasName")
    size = toybox_size(SZ.entity_size(e, lambda n: ctx.src.text("entitydef", n) if ctx.src.has("entitydef", n) else None,
                                      N.eternal_entity)[0])
    d = describe(tree_of, N.eternal_entity, recipe, demons, prefix=PREFIX, number=number, names=N, aas_name=aas,
                 size=size)
    single = st.tree(f"snapaiencounter/{d.standin.encounter}")
    ctx.stock_ref("snapEditorEntityDef", d.standin.row)
    editor = _editor_demon(d, recipe)
    decls = [("entityDef", e["placeable"], C.placeable(d), "the Toybox placeable"),
             ("snapEditorEntityDef", e["toybox"], C.toybox_row(editor, demons), "the Toybox row"),
             ("snapAIEncounter", e["encounter"], C.encounter(editor, single), "the encounter")]
    # no snapAIScore of the demon's own: the kill's score lookup is keyed by spawn type and Snapmap+ answers a ported
    # type there with its stand-in's (snapmap-plus kill_score.h, R-SO1: vk 0x1408904D0 / gl 0x14088F400), as its
    # Player Score field; a decl of its own would never be read
    if d.codex:
        decls.append(("codex", N.codex, C.codex(d), "the codex entry"))
        ctx.stock_ref("codex", C.CODEX_BASE)
    for t16, name, root, purpose in decls:
        ctx.add(OutDecl(t16, name, root, [], purpose))
        ctx.row(name, t16, "(decl)", "", "", "", None,
                f"the SnapMap contract (doomforge.doom2016.snapmap.contract): stands in for {d.standin.row}")
    C.apply_deltas(entity.get("edit"), C.entity_deltas(d, st, demons))
    stock_actor = st.merged("entitydef/" + d.standin.entitydef)
    source_edit = resolved(tree_of, "entitydef", N.eternal_entity).get("edit")
    origin, fov = S.apply_field_of_view(entity.get("edit"), source_edit, stock_actor)
    if origin:
        field = "edit.aiEditable.perception.fieldOfView.value"
        ctx.row(N.entity, "entityDef", field, fov, "entitydef/" + N.eternal_entity if origin == "source" else "",
                field if origin == "source" else "", fov if origin == "source" else None,
                f"native sight angle in degrees from the {origin}")
    if recipe.get("scripts"):
        behavior = ctx.out[("aiBehavior", N.host_behavior)].root.get("edit")
        S.bind_scripted_combat(entity.get("edit"), source_edit, behavior)
        ctx.row(N.host_behavior, "aiBehavior", "edit.aiFSMManagerDeclLayersConfig",
                behavior.scalar("aiFSMManagerDeclLayersConfig"), "", "", None, "the shared scripted enemy layer")
        ctx.row(N.entity, "entityDef", "edit.aiEditable.tempMemoryData", S.SCRIPTED_COMBAT_KEY, "", "", None,
                "selects native idle and search while the script owns combat")
    for path, node in C.entity_deltas(d, st, demons):
        ctx.row(N.entity, "entityDef", "edit." + ".".join(path), write_value(node), "", "", None,
                "the SnapMap contract: what every stock co-op demon sets, the stand-in's kill stat, the codex entry")
    return report(d, facts(tree_of, N.eternal_entity, recipe), recipe)


def write_value(node) -> str:
    from mounts.sdk.core.decl.decltext import Node, write

    return node.value if not node.is_block else write(Node("", children=[node.copy()])).strip()


__all__ = ["facts", "boss", "size_class", "encounter_prices", "standin", "describe", "report", "build", "chassis_chain",
           "strings", "codex_text_keys", "ETERNAL_LANGUAGES", "BOSS_CLASS"]
