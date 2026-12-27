"""DOOM Eternal sync interactions as DOOM 2016 ``syncInteractions`` decls.

The two games' interaction decls have the same fields (R-GK1 section 2.1, Eternal reflection
``idDeclSyncInteraction``); each rule below is keyed on Eternal's data:

* **Lengths**: every field Eternal's reflection marks ``{{ units = m }}`` (``validation.minRadiusXY``, ``maxRadiusXY``,
  ``minRadiusZ``, ``maxRadiusZ``, ``totalDistanceError``, ``horizontalDistanceError``, ``verticalDistanceError``) is
  metres, 2016 units (doomforge.doom2016.units); angles and flags carry.
* **The stagger filter**: Eternal's own test accepts either stagger pain for any stagger word (Eternal
  ``0x1406EE3B0``, R-GK1 section 9); 2016's pairs ``STATE_1`` with ``PAIN_STAGGER`` and ``STATE_2`` with
  ``PAIN_STAGGER_VULNERABLE`` and passes on one matching word.  So a stagger word becomes both 2016 words.  Measured
  live (R-GK1 section 10): a stagger from real damage leaves the ported demon in ``PAIN_STAGGER`` although its row
  asks ``PAIN_STAGGER_VULNERABLE``.  Other filter words carry.
* **Inputs**: :data:`INPUTS_2016` gives 2016's input for an Eternal one 2016 lacks (``INPUT_QUICK_CHAINSAW`` ->
  ``INPUT_ATTACK2``, see there); any other input 2016 does not have is dropped, and a repeated one is kept once.
* **Inventory names** in ``requiredEquipt``, ``requiredNonEquipt``, ``requiredInUse``, ``requiredNotInUse`` and
  ``requiresAmmo.ammoType``: a name 2016 ships is kept; else :data:`INVENTORY_2016` gives 2016's own decls; else a
  negative requirement loses that item and a positive one makes the interaction not expressible.
* **Berserk** (``requiredBerserk``): ``requiredEquipt`` 2016's campaign fists, as every stock 2016 berserk
  interaction writes it (SnapMap's berserk fists inherit them, R-GK1 section 9).
* **Chainsaw** (``requiredEquipt`` an Eternal chainsaw): written twice as stock demons have it, once for the
  campaign chainsaw and once for the co-op one with ``defaultSyncPriority`` one more than the first (the stock
  ``*_chainsaw_coop`` form: none -> 1), the stagger words dropped (Eternal's chainsaw kills need no stagger).
* **A requirement 2016 cannot express** (a ``playerRequirements`` flag set true that no 2016 interaction writes:
  ``requiredCrucible``): the interaction is not written; the report says why.
* **Stats** (``syncStats``, ``syncUniqueStat``): names that are not 2016 ``gameStat_t`` constants are dropped.

Everything else carries as Eternal writes it; the decl generator's key gate then drops every key and enum word
build 13954591 does not write in a ``syncInteractions`` decl, and records each.  Checked on one demon's seven
interactions (and on the chainsaw kills' base decls for the doubling); grade: read.
"""

from __future__ import annotations

import dataclasses
from typing import Callable

from mounts.sdk.core.decl.decltext import Node, fmt, num, quote, unquote
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_eternal.eternal.rules.sync.plan import items
from mounts.doom_eternal.eternal.rules.sync.stagger import FILTER_FOR

#: Eternal inventory decl -> DOOM 2016's own (in order: the campaign one first). Read: Eternal's chainsaw kills
#: ``syncdeath/cut_front``/``cut_back``; 2016's stock interactions (front_chainsaw, *_coop, berserk/*).
INVENTORY_2016 = {
    "weapon/player/chainsaw": ("weapon/zion/player/sp/chainsaw", "weapon/player/coop/loadout/chainsaw_mp_base"),
    "ammo/player/fists_berserk": ("ammo/zion/player/sp/fists_berserk",),
}
#: Eternal input -> DOOM 2016's, for an Eternal input 2016 has no constant for.  ``INPUT_QUICK_CHAINSAW`` (Eternal's
#: dedicated chainsaw button) is 2016's ``INPUT_ATTACK2``: every Eternal chainsaw kill the ports carry writes
#: ``INPUT_ATTACK1 INPUT_QUICK_CHAINSAW`` (cut_front/cut_back, read) and all 46 stock 2016 playervsai chainsaw
#: interactions write ``INPUT_ATTACK1 INPUT_ATTACK2`` (the stock decls, counted; read), so the kill keeps its second
#: input where 2016 puts it (the melee key with the chainsaw in hand, as the stock chainsaw kills take it).  Before
#: this rule the input was dropped and the ports' chainsaw kills took the primary fire only.
INPUTS_2016 = {"INPUT_QUICK_CHAINSAW": "INPUT_ATTACK2"}
#: Eternal names whose 2016 counterparts are chainsaws (the doubling rule)
CHAINSAWS = frozenset({"weapon/player/chainsaw"})
#: the weapon every stock 2016 berserk interaction requires
BERSERK_FISTS = "weapon/zion/player/sp/fists"
STAGGER_WORDS = frozenset({"SYNCFILTER_STAGGER_STATE_1", "SYNCFILTER_STAGGER_STATE_2"})
LIST_REQUIREMENTS = ("requiredNonEquipt", "requiredInUse", "requiredNotInUse")
POSITIVE = ("requiredEquipt", "requiredInUse")


@dataclasses.dataclass
class Rules:
    stagger_reaction: str | None                 # the demon's stagger reaction (None: the graph has none)
    is_length: Callable[[str], bool]             # an edit path (validation.minRadiusXY) Eternal marks metres
    has_2016: Callable[[str], bool]              # 2016 ships an inventory decl of this name
    corpus_has: Callable[[str], bool]            # a 2016 syncInteractions decl writes this key path (edit.x.y)
    constant: Callable[[str], bool]              # a DOOM 2016 enum constant name (enumvals)


@dataclasses.dataclass
class Written:
    suffix: str          # "" or "_coop"
    root: Node
    rows: list[tuple[str, str, str, str]]        # (key, value, eternal value, rule)


def _inv(name: str, r: Rules) -> tuple[str, ...] | None:
    if name in INVENTORY_2016:
        return INVENTORY_2016[name]
    if r.has_2016(name):
        return (name,)
    return None


def _list_block(key: str, values: list[str]) -> Node:
    from mounts.sdk.doom2016.decls.build import block, kv

    return block(key, kv("num", len(values)), *[kv(f"item[{i}]", quote(v)) for i, v in enumerate(values)])


def translate(tree: Node, r: Rules) -> tuple[list[Written], str | None]:
    """The 2016 decls of one resolved Eternal interaction, or ([], why it is not expressible)."""
    root = tree.copy()
    root.remove("inherit")
    e = root.get("edit")
    if e is None:
        return [], "the interaction has no edit block"
    rows: list[tuple[str, str, str, str]] = []
    pr = e.get("playerRequirements")

    # requirements 2016 cannot express
    for c in (pr.children if pr is not None else []):
        if not c.is_block and c.key.startswith("required") and unquote(c.value) == "true" \
                and not r.corpus_has(f"edit.playerRequirements.{c.key}"):
            return [], f"playerRequirements.{c.key}: DOOM 2016 has no such requirement (no 2016 interaction writes it)"

    # inputs
    inputs = e.find("syncInputs", "ptr")
    if inputs is not None:
        kept = [c for c in sorted((c for c in inputs.children if c.key.startswith("ptr[")), key=lambda c: int(c.key[4:-1]))]
        words = []
        for c in kept:
            w = unquote(c.value)
            mapped = w if r.constant(w) else INPUTS_2016.get(w)
            if mapped is None or not r.constant(mapped):
                rows.append((f"edit.syncInputs.ptr.{c.key}", "", c.value, "dropped: no DOOM 2016 input of this name"))
            elif mapped not in words:
                words.append(mapped)
                if mapped != w:
                    rows.append((f"edit.syncInputs.ptr.{c.key}", quote(mapped), c.value, "input -> 2016's"))
        inputs.children = [Node(f"ptr[{i}]", quote(w)) for i, w in enumerate(words)]

    # inventory names
    chainsaw: tuple[str, ...] | None = None
    if pr is not None:
        eq = pr.get("requiredEquipt")
        if eq is not None and not eq.is_block and unquote(eq.value):
            name = unquote(eq.value)
            mapped = _inv(name, r)
            if mapped is None:
                return [], f"playerRequirements.requiredEquipt {name}: no DOOM 2016 counterpart"
            if name in CHAINSAWS:
                chainsaw = mapped
            eq.value = quote(mapped[0])
            rows.append(("edit.playerRequirements.requiredEquipt", eq.value, quote(name), "inventory name -> 2016's"))
        for key in LIST_REQUIREMENTS:
            lst = pr.get(key)
            if lst is None or not lst.is_block:
                continue
            out: list[str] = []
            for it in items(lst):
                name = unquote(it.value)
                mapped = _inv(name, r)
                if mapped is None:
                    if key in POSITIVE:
                        return [], f"playerRequirements.{key} {name}: no DOOM 2016 counterpart"
                    rows.append((f"edit.playerRequirements.{key}.{it.key}", "", it.value,
                                 "dropped: no DOOM 2016 counterpart"))
                    continue
                for m in mapped:
                    if m not in out:
                        out.append(m)
            new = _list_block(key, out)
            pr.children[pr.children.index(lst)] = new
            rows.append((f"edit.playerRequirements.{key}", ", ".join(out), "", "inventory names -> 2016's"))
        if unquote(pr.scalar("requiredBerserk") or "") == "true" and pr.get("requiredEquipt") is None:
            pr.children.append(Node("requiredEquipt", quote(BERSERK_FISTS)))
            rows.append(("edit.playerRequirements.requiredEquipt", quote(BERSERK_FISTS), "",
                         "berserk: 2016's fists, as every stock berserk interaction"))
    ammo = e.find("requiresAmmo", "ammoType")
    if ammo is not None and unquote(ammo.value):
        name = unquote(ammo.value)
        mapped = _inv(name, r)
        if mapped is None:
            return [], f"requiresAmmo.ammoType {name}: no DOOM 2016 counterpart"
        ammo.value = quote(mapped[0])
        rows.append(("edit.requiresAmmo.ammoType", ammo.value, quote(name), "inventory name -> 2016's"))

    # the stagger filter
    flt = e.get("syncFilter")
    if flt is not None and not flt.is_block:
        words = (unquote(flt.value) or "").split()
        out_words = []
        for w in words:
            if w in STAGGER_WORDS:
                if chainsaw is not None:
                    continue
                # Eternal's test passes a stagger filter on either stagger pain; 2016's passes on one matching
                # word, so both words together are Eternal's test (measured: a stagger from real damage leaves a
                # ported demon in PAIN_STAGGER although its row asks PAIN_STAGGER_VULNERABLE)
                for both in sorted(STAGGER_WORDS):
                    if both not in out_words:
                        out_words.append(both)
                continue
            out_words.append(w)
        new = " ".join(out_words)
        if new != unquote(flt.value):
            rows.append(("edit.syncFilter", quote(new), flt.value,
                         "both 2016 stagger words: Eternal accepts either stagger pain"
                         if chainsaw is None else "chainsaw: no stagger filter"))
        flt.value = quote(new)

    # lengths
    val = e.get("validation")
    for c in (val.children if val is not None else []):
        if not c.is_block and num(c.value) is not None and r.is_length(f"validation.{c.key}"):
            old = c.value
            c.value = fmt(float(old) * UNITS_PER_METRE)
            rows.append((f"edit.validation.{c.key}", c.value, old, "metres -> units (x%.4f)" % UNITS_PER_METRE))

    # stats
    stats = e.get("syncStats")
    if stats is not None and stats.is_block:
        names = [unquote(it.value) for it in items(stats)]
        keep = [n for n in names if r.constant(n)]
        for n in names:
            if n not in keep:
                rows.append(("edit.syncStats", "", quote(n), "dropped: not a DOOM 2016 gameStat_t"))
        e.children[e.children.index(stats)] = _list_block("syncStats", keep)
    us = e.get("syncUniqueStat")
    if us is not None and not us.is_block and unquote(us.value) and not r.constant(unquote(us.value)):
        e.children.remove(us)
        rows.append(("edit.syncUniqueStat", "", us.value, "dropped: not a DOOM 2016 gameStat_t"))

    written = [Written("", root, rows)]
    if chainsaw is not None and len(chainsaw) > 1:
        for i, weapon in enumerate(chainsaw[1:], start=1):
            copy = root.copy()
            ce = copy.get("edit")
            ce.find("playerRequirements").set("requiredEquipt", quote(weapon))
            prio = int(num(ce.scalar("defaultSyncPriority") or "0") or 0) + i
            ce.set("defaultSyncPriority", str(prio))
            written.append(Written("_coop" if i == 1 else f"_coop{i}", copy,
                                   [("edit.playerRequirements.requiredEquipt", quote(weapon), "",
                                     "chainsaw: the co-op chainsaw (stock *_chainsaw_coop form)"),
                                    ("edit.defaultSyncPriority", str(prio), "",
                                     "chainsaw co-op copy: one more than the campaign one (stock: none -> 1)")]))
    return written, None


def summary(root: Node) -> dict:
    """The fields the test bench's table lists for a written interaction."""
    e = root.get("edit")
    val = e.get("validation")
    return {
        "filter": unquote(e.scalar("syncFilter") or ""),
        "inputs": [unquote(c.value) for c in (e.find("syncInputs", "ptr").children
                                              if e.find("syncInputs", "ptr") is not None else [])],
        "priority": int(num(e.scalar("defaultSyncPriority") or "0") or 0),
        "validation": {c.key: (num(c.value) if num(c.value) is not None else unquote(c.value))
                       for c in (val.children if val is not None else []) if not c.is_block},
        "requiredEquipt": unquote(e.scalar("playerRequirements", "requiredEquipt") or "") or None,
        "requiredBerserk": unquote(e.scalar("playerRequirements", "requiredBerserk") or "") == "true",
        "ammo": unquote(e.scalar("requiresAmmo", "ammoType") or "") or None,
    }


__all__ = ["BERSERK_FISTS", "CHAINSAWS", "INPUTS_2016", "INVENTORY_2016", "Rules", "Written", "summary", "translate"]
