"""The death burn-away is DOOM 2016's (borrowed, docs/PLATFORM.md "Fidelity"): the rule that puts it in a port.

Keyed on DOOM Eternal's fx data, checked on two demons (the first ported demon's two fx decls, the second's one),
grade read: Eternal writes its burn-away as 2016 does, one fx group around the item that fades the body on
``FX_START_DEATH_2`` (``doomforge.doom2016.effects.burnaway.burn_away``). Carried as Eternal wrote it, the first demon
burnt with Eternal's fire and ember particles over Eternal's 1.6 s ramp and no burn sound (the owner, 2026-11-19: "it
makes no burn-away sound and looks a little different"), and the second faded its whole model out
(``FX_FADE_PARENT``) under the same particles instead of burning.

The rule, in two steps:

* the fx conversion (``fxbuild.prepare_fx``) does not carry Eternal's burn-away items (:func:`not_carried`), so
  nothing only they name (Eternal's burn particles) reaches the mod;
* once every decl is built (the owners are known), an fx decl that lost a burn-away and that an entityDef of the port
  names as its ``fxDecl`` (the demon itself, and the gore bodies a kill or a gib leaves: they burn by the same
  condition) gets the stock group with the shared death triggers and post-idle fallback
  (:func:`borrow`); one only a gore graph names gets none: no stock gore graph's fx decl has one (the body that burns
  is its entity's fx).

Nothing else changes: the engine raises the condition on 2016's own timing (``ai/default``'s death, the burn-away
start VK 0x140402B90 and its removal 1.5 s later); a gore body's clip row or ``fadeAndRemoval`` raises it as before.
"""

from __future__ import annotations

from mounts.sdk.core.decl.decltext import unquote
from mounts.sdk.doom2016.effects import burnaway as B
from mounts.doom_eternal.eternal.rules.chassis.core import PREFIX

WHY_REMOVED = ("Eternal's burn-away (its fade group on FX_START_DEATH_2): the death burn-away is borrowed from DOOM "
               "2016 (docs/PLATFORM.md)")
STOCK_REASON = "DOOM 2016's own death burn-away (doomforge.doom2016.effects.burnaway), borrowed"


def _owners(ctx) -> dict[str, set[str]]:
    """{fx name: the types of the port's decls that name it as their ``fxDecl``}."""
    out: dict[str, set[str]] = {}
    for (t16, _name), decl in ctx.out.items():
        if t16 == "fx":
            continue
        stack = [decl.root]
        while stack:
            node = stack.pop()
            for c in node.children or ():
                if c.is_block:
                    stack.append(c)
                elif c.key == "fxDecl":
                    ref = unquote(c.value) or ""
                    if ref.startswith(PREFIX):
                        out.setdefault(ref[len(PREFIX):], set()).add(t16)
    return out


def not_carried(ctx, name: str, src: str, events) -> list:
    """Eternal's burn-away items of the fx decl ``name`` (its ``editEvents``, Eternal form), recorded as dropped and
    remembered for :func:`borrow`; the caller leaves them out."""
    own = B.burn_away(events)
    if own:
        names = [unquote(i.scalar("name") or i.key) for i in own]
        ctx.__dict__.setdefault("burn_away_not_carried", {})[name] = names
        for event, label in zip(own, names):
            ctx.drop(name, "fx", f"edit.editEvents.{event.key} ({label})", B.BURN_CONDITION, src, WHY_REMOVED)
    return own


def borrow(ctx) -> dict:
    """Put 2016's burn-away in every body's fx decl that lost Eternal's. Returns the emit report's record."""
    owners = _owners(ctx)
    stock = None
    report = {"borrowed_from": None, "fx": {}}
    for name, removed in sorted(ctx.__dict__.get("burn_away_not_carried", {}).items()):
        decl = ctx.out.get(("fx", name))
        if decl is None:
            continue
        body = "entityDef" in owners.get(name, set())
        added = []
        if body:
            if stock is None:
                stock = B.stock(ctx.stock)
                ctx.burn_away_refs = [(t, ctx.stock_ref(t, n)) for t, n in stock.stock_names()]
                report["borrowed_from"] = {"fx": stock.fx, "items": stock.names(), "shared_by": stock.shared_by,
                                           "stock_demons": stock.demons}
            events = decl.root.find("edit", "editEvents")
            items = stock.body_items()
            _gone, added = B.replace(events, items)
            for a, item in zip(added, items, strict=True):
                ctx.row(name, "fx", f"edit.editEvents ({a})", B.BURN_CONDITION, stock.fx, f"edit.editEvents ({a})",
                        ", ".join(B._conditions(item, "startCondition")),
                        "DOOM 2016 burn-away with BFG and delayed post-idle coverage")
        report["fx"][name] = {"owner": "body" if body else "gore graph", "removed": removed, "added": added}
        ctx.note("death burn-away", f"{name}: {', '.join(removed)}",
                 f"DOOM 2016's ({', '.join(added)} from {stock.fx})" if body else
                 "none: a gore graph's fx decl carries no burn-away in 2016")
    return report


__all__ = ["STOCK_REASON", "WHY_REMOVED", "borrow", "not_carried"]
