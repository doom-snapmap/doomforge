"""The fx tag gate: every tag an fx item names must be an ``_info`` tag of the md6Def of the entity that owns the fx.

DOOM 2016 (R-M5-fx-editor-idle 1a, build 13954591): an fx item's tag name is looked up ONLY in the ``_info`` prop
group of the md6Def of the animator that owns the fx (``idFXManager::EnumerateTags``; an AI's own animator, a weapon
entity's, a projectile entity's).  Not the joint table, not another prop (a weapon attachment prop is not searched),
not a surface.  A name that is not found is not an error: the item starts at the entity origin (the feet), which is
how a muzzle flash or a chest light ends up on the floor.  This module finds those items before the mod ships.

Owners are read from the emitted decls:

* an entityDef that names the fx (``fxDecl``): its ``renderModelInfo.model`` md6Def (kind ``ai`` when the chassis is
  ``ai/default``, ``gore`` for an ``idGoreEntity``, ``other`` otherwise);
* a weapon: ``weaponFX`` on the first-person weapon model, ``thirdPersonWeaponFX`` on ``thirdPersonMD6``;
  AI weapons with only a third-person model use that model for both;
* a projectile (``fxDecl``): the md6Def of its ``notHitscanInfo.entityDef`` (kind ``projectile``);
* a gore graph or wound: the gore models' md6Defs (kind ``gore``; the item must resolve on at least one of them).

An item is checked on an owner only when something can start it there: the engine raises the weapon, projectile,
death and stun conditions itself (``ENGINE``); a ``FX_CINEMATIC*`` condition is raised only by an animation event of
the owner's md6Def (or by ``script_raised``, the conditions the script brain starts).
"""

from __future__ import annotations

import re

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_eternal.eternal.audit.fx import fx_items
from mounts.doom_eternal.eternal.audit.tags import info_tags

# conditions the engine raises by kind (anything FX_CINEMATIC* is event or script driven)
ENGINE = {
    "ai": lambda c: not c.startswith(("FX_CINEMATIC", "FX_WEAPON", "FX_PROJECTILE")),
    "gore": lambda c: c.startswith(("FX_START_DEATH", "FX_EXPLOSIVE", "FX_DESPAWN")),
    "weapon": lambda c: c.startswith("FX_WEAPON"),
    "projectile": lambda c: c.startswith("FX_PROJECTILE"),
    "other": lambda c: not c.startswith(("FX_CINEMATIC",)),
}
_COND = re.compile(r"\bFX_[A-Z0-9_]+\b")
# an md6 row that stops a condition raises nothing (``ae_stopFX``, ``ae_stopFX_Networked``, ``ae_itemStopFX``)
_STOP = re.compile(r'event\s+"ae_(?:item)?[sS]topFX\w*"\s*\{[^{}]*\}')


def raised(md6_text: str) -> set[str]:
    """The fx conditions an md6Def's rows can raise: every condition it names outside a stop row."""
    return set(_COND.findall(_STOP.sub("", md6_text or "")))


def _quoted_refs(text: str) -> set[str]:
    return set(re.findall(r'"([^"]+)"', text))


def _model(text: str) -> str | None:
    m = re.search(r"renderModelInfo\s*=\s*\{[^}]*?model\s*=\s*\"([^\"]+)\"", text, re.S)
    return m.group(1) if m else None


def entity_model(mod, text: str, depth: int = 0) -> str | None:
    """An entityDef's model, following ``inherit`` through the mod's own entityDefs."""
    m = _model(text)
    if m or depth > 6:
        return m
    inh = re.search(r'inherit\s*=\s*"([^"]+)"', text)
    parent = mod.text_of("entitydef", inh.group(1)) if inh else None
    return entity_model(mod, parent, depth + 1) if parent else None


def _kind(text: str) -> str:
    cls = re.search(r'class\s*=\s*"(\w+)"', text)
    if cls and cls.group(1) == "idGoreEntity":
        return "gore"
    inh = re.search(r'inherit\s*=\s*"([^"]+)"', text)
    if inh and inh.group(1) in ("ai/default", "ai/default_superheavy"):
        return "ai"
    return "other"


def owners(mod) -> dict[str, list[dict]]:
    """fx ref -> its owners ``{kind, decl, md6 (a ref or None)}``."""
    fx_refs = set(mod.refs("fx"))
    out: dict[str, list[dict]] = {r: [] for r in fx_refs}
    md6_refs = set(mod.refs("md6def"))
    gore_md6 = sorted(r for r in md6_refs if "/gore/" in r)
    graph_models = {}
    for entity in mod.refs("entitydef"):
        text = mod.text_of("entitydef", entity) or ""
        for graph in re.findall(r'\bgoreGraph\s*=\s*"([^"]+)"', text):
            # A living weak point plays its effects on the intact body.
            # Other actors' cut models cannot start its animation events.
            graph_models.setdefault(graph, set()).add(entity_model(mod, text))

    def add(fx_ref, kind, decl, md6):
        row = {"kind": kind, "decl": decl, "md6": md6}
        if row not in out[fx_ref]:
            out[fx_ref].append(row)

    for t in ("entitydef", "weapon", "projectile", "goregraph", "gorewounds", "breakable"):
        for ref in mod.refs(t):
            text = mod.text_of(t, ref) or ""
            named = [r for r in _quoted_refs(text) if r in fx_refs]
            if not named:
                continue
            if t == "weapon":
                edit = parse(text).find("edit")
                if edit is None:
                    continue
                world = unquote(edit.scalar("thirdPersonMD6"))
                view = unquote(edit.scalar("handsModelMD6")) or unquote(edit.scalar("upgradeModel")) or world
                for field, model in (("weaponFX", view), ("thirdPersonWeaponFX", world)):
                    fx = unquote(edit.scalar(field))
                    if fx in fx_refs:
                        add(fx, "weapon", f"weapon {ref}", model)
                continue
            for fx_ref in named:
                if t == "entitydef":
                    add(fx_ref, _kind(text), f"entitydef {ref}", entity_model(mod, text))
                elif t == "projectile":
                    m = re.search(r'entityDef\s*=\s*"([^"]+)"', text)
                    ent = mod.text_of("entitydef", m.group(1)) if m else None
                    add(fx_ref, "projectile", f"projectile {ref}", entity_model(mod, ent or ""))
                elif t == "goregraph" and ref in graph_models:
                    for model in sorted(graph_models[ref], key=str):
                        add(fx_ref, "gore", f"{t} {ref}", model)
                else:
                    for g in gore_md6 or [None]:
                        add(fx_ref, "gore", f"{t} {ref}", g)
    return out


def script_starts(emitter):
    """Actor FX remaps are raised on that entity. Other script starts keep the global check."""
    raised = set(emitter.recipe.get("fx_script_raised", ()))
    scoped = set(emitter.recipe.get("fx_script_starts", {}).values())
    owners = {}
    if scoped:
        actor = emitter.names.salted(emitter.recipe["entity"]["entitydef"])
        owners = dict.fromkeys(scoped, "entitydef " + actor)
    return dict(script_raised=raised, script_owners=owners)


def failures(mod, script_raised: set[str] = frozenset(), *, script_owners=None) -> list[dict]:
    """Rows ``{fx, item, tag, owner, kind, md6, why}`` for every item/tag an owner's md6Def lacks."""
    md6_info = {r: set(info_tags(mod.text_of("md6def", r) or "")) for r in mod.refs("md6def")}
    md6_raised = {r: raised(mod.text_of("md6def", r) or "") for r in mod.refs("md6def")}
    bad: list[dict] = []
    scoped = script_owners or {}
    pending = set(scoped)
    for fx_ref, own in owners(mod).items():
        items = fx_items(mod.text_of("fx", fx_ref) or "")
        if scoped:
            for owner in own:
                for item in items:
                    pending.difference_update(c for c in item["start"]
                                              if c in script_raised and scoped.get(c) == owner["decl"])
        its = [i for i in items if i["tags"]]
        if not its:
            continue
        gore_owners = [o for o in own if o["kind"] == "gore"]
        for o in own:
            if o["kind"] == "gore" and o is not gore_owners[0]:
                continue       # the gore models are one owner set; checked once below
            group = [x for x in own if x["kind"] == "gore"] if o["kind"] == "gore" else [o]
            mds = [x["md6"] for x in group if x["md6"] in md6_info]
            for it in its:
                conds = set(it["start"])
                live = any(ENGINE[o["kind"]](c)
                           or (c in script_raised and (c not in scoped or scoped[c] == o["decl"]))
                           or any(c in md6_raised[m] for m in mds)
                           for c in conds) if conds else True
                if not live:
                    continue
                for tag in it["tags"]:
                    if any(tag in md6_info[m] for m in mds):
                        continue
                    bad.append({"fx": fx_ref, "item": it["name"], "tag": tag, "owner": o["decl"], "kind": o["kind"],
                                "md6": [x["md6"] for x in group] if o["kind"] == "gore" else o["md6"],
                                "start": sorted(conds),
                                "why": "the owner has no md6Def" if not mds else
                                       "not an _info tag of the owner's md6Def: the item would start at the entity origin"})
    if pending:
        raise ValueError(f"script FX start absent on its actor: {sorted(pending)}")
    return bad


def render(rows: list[dict]) -> str:
    return "\n".join(f"  {r['fx']}:{r['item']} tag {r['tag']!r} ({r['owner']}, md6 {r['md6']}): {r['why']}" for r in rows)
