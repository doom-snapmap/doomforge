"""DOOM 2016's death burn-away, and how an fx decl carries it.

Who starts it (read, 13954591): a dead AI's update (VK 0x1403D9880) calls its burn-away start (VK 0x140402B90, GL
0x140402070: the same body) once the burn time it replicates is due. That start raises ``FX_RESURRECT_STOP`` and
``FX_START_DEATH_2`` (condition 205) on the AI's own fx manager, lets the gore component burn its wounds (VK
0x1409027B0) and posts the entity's removal ``ai_death_removeMSAfterBurn`` ms later (default "1500", the cvar's
registration at VK and GL 0x1400FFFB0; the cvar's only reader is the start). So the burn-away is data: the items of
the body's ``fxDecl`` that start on
``FX_START_DEATH_2``. A gore body (an idGoreEntity: the bodies a sync kill or a gib leaves) raises the same condition
from its ``fadeAndRemoval`` or its clip (``ae_startFX``).

What the items are (read, the installed decls): every stock demon's fx decl writes its burn-away as one fx group, the
group of the item that fades the body on ``FX_START_DEATH_2`` (an ``FX_RENDERPARM`` ramp of ``deathfadeopacity``, the
stock skin programs' burn, or the Cacodemon's ``FX_FADE_PARENT``), holding the items that start on that condition
(``death_fade``, ``sound_burn_away`` playing ``play_imp_burn_away``, ``death_fire_light``, ``turn_off_glow``). 31 stock
creature fx decls have one by this rule, and it takes every item they start on the condition but the Spectre's own
``FADE_IN_DEATH`` reveal (a group of its own) and a Spider Mastermind pillar's destruction (no fade). DOOM Eternal's fx
decls grew from the same template and keep the form: the first ported demon's group (``death_Copy_Copy``) holds Eternal's
``death_fade`` ramp, ``turn_off_glow`` and its own ``burn_away_fire`` and ``burn_away_embers`` particles and no sound;
the second's (``death_Copy``) a ``FX_FADE_PARENT`` fade, Eternal's own burn sound and fire light, a glow off and
the same two particles.

Which one is 2016's (read): the stock demons do not all write the same set. :func:`stock` reads the fx decl of each
of the 18 stock SnapMap demons and takes the set most of them share, item for item: the Baron's, the Pinky's, the
three zombies' and the two Hellified Marines' (7 of 18; ``death_fade`` after 0.6 s over a 1 s ramp, the sound at
once, the fire light at 0.8 s). The Mancubus and the Cyber Mancubus start their fade at 2 s, which on the engine's
timing is after the body's removal at 1.5 s (inferred; not watched); the Cacodemon fades its model with its own fire
particles; the Lost Soul has none.

A gore graph's ``fxDecl`` carries no burn-away in 2016 (0 of the 9 fx decls the stock gore graphs name): the body
that burns is its entity's fx. Grade: read (data and engine); that the borrowed set draws and sounds as a stock demon's
does is for the live check.
"""

from __future__ import annotations

import dataclasses
from collections import Counter

from mounts.sdk.core.decl.decltext import Node, quote, unquote, write

#: the condition the engine's burn-away start raises on the body's fx (VK 0x140402B90, fxCondition_t 205)
BURN_CONDITION = "FX_START_DEATH_2"
BFG = "FX_START_DEATH_BFG"
POST_IDLE = "FX_START_DEATH_1"
FALLBACK_NAME = "post_idle_fade"
#: the render parm the stock skin programs burn by
FADE_PARM = "deathfadeopacity"
#: the fx item that fades its owner's model
FADE_OWNER = "FX_FADE_PARENT"
#: the engine's removal after the burn starts (``ai_death_removeMSAfterBurn``'s default, VK 0x1400FFFB0)
REMOVE_MS_AFTER_BURN = 1500


def _items(events: Node | None) -> list[Node]:
    return [c for c in (events.children if events is not None and events.is_block else []) if c.key.startswith("item[")]


def _conditions(item: Node, key: str) -> list[str]:
    lst = item.get(key)
    return [unquote(c.value) for c in (lst.children if lst is not None and lst.is_block else []) if c.key.startswith("item[")]


def _starts_burn(item: Node) -> bool:
    return BURN_CONDITION in _conditions(item, "startCondition")


def _set_conditions(item: Node, key: str, values: list[str]) -> None:
    block = item.ensure(key)
    block.children = [Node("num", str(len(values)))]
    for i, value in enumerate(values):
        block.set(f"item[{i}]", quote(value))


def fades(item: Node) -> bool:
    """The item fades its body away: a ``deathfadeopacity`` ramp, or the fx's fade of its owner's model
    (``FX_FADE_PARENT``)."""
    kind = unquote(item.scalar("type") or "")
    return kind == FADE_OWNER or (kind == "FX_RENDERPARM"
                                  and unquote(item.scalar("renderParmParms", "declRenderParm") or "") == FADE_PARM)


def fade_conditions(events: Node | None) -> set[str]:
    """The conditions that start an item fading the body in an fx decl's ``editEvents``."""
    return {c for i in _items(events) if fades(i) for c in _conditions(i, "startCondition")}


def _is_fade(item: Node) -> bool:
    return _starts_burn(item) and fades(item)


def burn_away(events: Node | None) -> list[Node]:
    """The items of an fx decl's ``editEvents`` that are its burn-away: those that start on the burn condition and
    share an fx group with an item that fades the body on it (:func:`_is_fade`). An fx decl with no such fade has
    none."""
    items = _items(events)
    groups = {unquote(i.scalar("group") or "") for i in items if _is_fade(i)}
    if not groups:
        return []
    return [i for i in items if unquote(i.scalar("group") or "") in groups and
            (_starts_burn(i) or (unquote(i.scalar("name") or "") == FALLBACK_NAME and fades(i)))]


def renumber(events: Node) -> None:
    """``item[n]`` keys in order and ``num`` = their count."""
    items = _items(events)
    for i, item in enumerate(items):
        item.key = f"item[{i}]"
    n = events.get("num")
    if n is None:
        events.children.insert(0, Node("num", str(len(items))))
    else:
        n.value = str(len(items))


def replace(events: Node, borrowed: list[Node] | None) -> tuple[list[str], list[str]]:
    """Take the fx decl's own burn-away out of ``events`` and put ``borrowed`` (copies) in its place, at the end;
    ``None`` removes only. Returns (names removed, names added)."""
    own = burn_away(events)
    removed = [unquote(i.scalar("name") or i.key) for i in own]
    events.children = [c for c in events.children if all(c is not i for i in own)]
    added = []
    for item in borrowed or ():
        events.children.append(item.copy())
        added.append(unquote(item.scalar("name") or ""))
    renumber(events)
    return removed, added


@dataclasses.dataclass
class StockBurnAway:
    """2016's burn-away: the items (in the stock decl's order) and where they come from."""

    items: list[Node]
    fx: str                      # the first stock fx decl that writes them
    shared_by: list[str]         # the stock SnapMap demons (Toybox rows) whose fx decl writes exactly these
    demons: int                  # how many stock SnapMap demons were read

    def names(self) -> list[str]:
        return [unquote(i.scalar("name") or "") for i in self.items]

    def body_items(self) -> list[Node]:
        """Adapt the stock group for all three native death paths (Waves 2 and 3).

        BFG can bypass the second condition. An ordinary death can send only the
        first. Give the latter its three-second post-idle, cancelling the pending
        ramp if either fast path fires. Never change the cached stock sample.
        """
        items = [item.copy() for item in self.items]
        for item in items:
            starts = _conditions(item, "startCondition")
            if BFG not in starts:
                _set_conditions(item, "startCondition", [*starts, BFG])
        fade, = [item for item in items if fades(item) and unquote(item.scalar("type")) == "FX_RENDERPARM"]
        fade.set("fadeInTime", "0.95")
        delayed = fade.copy()
        delayed.set("name", quote(FALLBACK_NAME))
        delayed.set("duration", "20")
        for axis in "xy":
            fade.ensure("delay").set(axis, "0.1")
            delayed.ensure("delay").set(axis, "3.1")
        _set_conditions(delayed, "startCondition", [POST_IDLE])
        _set_conditions(delayed, "stopCondition", [BURN_CONDITION, BFG])
        return [*items, delayed]

    def stock_names(self) -> list[tuple[str, str]]:
        """The installed-game decls the items name: (type, name)."""
        out = []
        for i in self.items:
            snd = unquote(i.scalar("soundParms", "sound") or "")
            if snd:
                out.append(("sound", snd))
            mtr = unquote(i.scalar("lightParms", "lightMtr") or "")
            if mtr:
                out.append(("material", mtr))
            parm = unquote(i.scalar("renderParmParms", "declRenderParm") or "")
            if parm:
                out.append(("renderParm", parm))
        return out


def stock(index) -> StockBurnAway:
    """2016's burn-away read from the installed game (``index``: the stock decl index): the burn-away set (by
    :func:`burn_away`) most of the stock SnapMap demons' fx decls write, item for item."""
    from mounts.sdk.doom2016.snapmap import stock as S

    st = S.StockText(index)
    demons = S.read(index)
    sets: dict[tuple[str, ...], list[tuple[str, str, list[Node]]]] = {}
    for flag in sorted(demons):
        d = demons[flag]
        edit = st.merged(f"entitydef/{d.entitydef}").get("edit")
        fx = unquote(edit.scalar("fxDecl") or "") if edit is not None else ""
        if not fx or not st.has(f"fx/{fx}"):
            continue
        items = burn_away(st.tree(f"fx/{fx}").find("edit", "editEvents"))
        if not items:
            continue
        key = tuple(write(i) for i in items)
        sets.setdefault(key, []).append((d.row, fx, items))
    if not sets:
        raise ValueError("no stock SnapMap demon's fx decl has a burn-away: the installed game's decls were not read")
    count = Counter({k: len(v) for k, v in sets.items()})
    best = max(sets, key=lambda k: (count[k], k))
    rows = sets[best]
    return StockBurnAway(items=[i.copy() for i in rows[0][2]], fx=rows[0][1], shared_by=[r[0] for r in rows],
                         demons=len(demons))


__all__ = ["BURN_CONDITION", "FADE_OWNER", "FADE_PARM", "REMOVE_MS_AFTER_BURN", "StockBurnAway", "burn_away",
           "fade_conditions", "fades", "renumber", "replace", "stock"]
