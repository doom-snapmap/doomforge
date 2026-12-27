"""The stagger (glory-kill window) row of DOOM 2016's threat table, from Eternal's damage-state graph.

Rule (keyed on the graph's own data): the node whose pain action is ``PAIN_STAGGER_VULNERABLE`` (else
``PAIN_STAGGER``) is the stagger; the SDPS entry of a link into it whose ``bucketType`` is that reaction, with a
``prerequisiteHealthFraction`` and no explicit weapon or collection filter,
gives the health fraction; the node's ``minReEnterSeconds`` is the retrigger time (2016's ``minRetriggerTime`` is in
milliseconds); the pain action's ``onRecovery_healthFraction`` and the bucket action's ``clearThisBucket`` /
``clearAllBuckets`` carry.  Written as DOOM 2016 writes it: ``threat/default``'s default-mapping row 0
(``reaction PAIN_STAGGER_VULNERABLE; onRecovery_healthFraction 0.5; clearThisBucket; clearAllBuckets``) with the
demon's ``prerequisiteHealthFraction`` and ``minRetriggerTime`` (``threat/baron``: 0.085 and 10000).

Eternal's node also asks that the attacker be a player type (``AI_MONSTER_PLAYER_SLAYER`` and the PvP demons): the
Slayer is the player, so the condition holds for every hit a 2016 player lands, and 2016's table has no attacker
condition.  Checked on one demon's graph (one stagger node, entry 0.05, 10 s, recovery 0.5); grade: read.  The
stagger lengths (``staggerLength``, ``staggerLength_Vulnerable``) and ``canRetaliateFromStagger`` are behaviour keys
2016 writes under the same names; the behaviour transform copies them (doomforge.eternal.rules.chassis.aibuild).
"""

from __future__ import annotations

from mounts.sdk.core.decl.decltext import Node, fmt, num, unquote
from mounts.doom_eternal.eternal.rules.sync.plan import items

REACTIONS = ("PAIN_STAGGER_VULNERABLE", "PAIN_STAGGER")


def _obj(item: Node) -> Node:
    return item.get("object") if item.get("object") is not None else item


def rule(graph: Node) -> dict | None:
    """The stagger rule of a damage-state graph (its decl tree), or None when it has no stagger node."""
    e = graph.get("edit") if graph.get("edit") is not None else graph
    found = {}
    for sg in items(e.get("subGraphs")):
        for n in items(_obj(sg).get("nodes")):
            o = _obj(n)
            for a in items(o.get("actions")):
                ao = _obj(a)
                reaction = unquote(ao.scalar("reaction") or "")
                if unquote(a.scalar("className") or "") == "idAIDamageState_StateAction_Pain" and reaction in REACTIONS:
                    found.setdefault(reaction, o)
    reaction = next((r for r in REACTIONS if r in found), None)
    if reaction is None:
        return None
    node = found[reaction]
    name = unquote(node.scalar("name") or "")
    out = {"node": name, "reaction": reaction, "clearThisBucket": False, "clearAllBuckets": False}
    for a in items(node.get("actions")):
        ao, cls = _obj(a), unquote(a.scalar("className") or "")
        if cls == "idAIDamageState_StateAction_Pain" and unquote(ao.scalar("reaction") or "") == reaction:
            if ao.scalar("onRecovery_healthFraction") is not None:
                out["onRecovery_healthFraction"] = ao.scalar("onRecovery_healthFraction")
        elif cls == "idAIDamageState_StateAction_Buckets" and unquote(ao.scalar("painType") or reaction) == reaction:
            out["clearThisBucket"] = (ao.scalar("clearThisBucket") or "false") == "true"
            out["clearAllBuckets"] = (ao.scalar("clearAllBuckets") or "false") == "true"
    seconds = num(node.scalar("minReEnterSeconds", "value"))
    if seconds is not None:
        out["minRetriggerTime_ms"] = int(round(seconds * 1000))
    for link in items(e.get("links")):
        lo = _obj(link)
        if unquote(lo.scalar("endNode") or "") != name:
            continue
        for cond in items(lo.get("conditions")):
            if unquote(cond.scalar("className") or "") != "idAIDamageState_LinkCondition_SDPS":
                continue
            for entry in items(_obj(cond).get("entries")):
                if unquote(entry.scalar("bucketType") or "") != reaction:
                    continue
                # This row goes into the default table and every weapon mapping.
                # A threshold restricted to one weapon cannot be used globally.
                if items(entry.get("damageCollections")) or items(entry.get("damageDecls")):
                    continue
                if entry.scalar("prerequisiteHealthFraction") is not None and "prerequisiteHealthFraction" not in out:
                    out["prerequisiteHealthFraction"] = entry.scalar("prerequisiteHealthFraction")
                    out["link"] = unquote(lo.scalar("name") or "")
    return out


def threat_row(r: dict, key: str = "item[0]") -> Node:
    """The 2016 reaction row (``threat/default`` row 0's form with the demon's values)."""
    from mounts.sdk.doom2016.decls.build import block, kv, q

    b = block(key)
    if r.get("prerequisiteHealthFraction") is not None:
        b.children.append(kv("prerequisiteHealthFraction", fmt(float(r["prerequisiteHealthFraction"]))))
    if r.get("minRetriggerTime_ms") is not None:
        b.children.append(block("minRetriggerTime", kv("value", r["minRetriggerTime_ms"])))
    b.children.append(kv("reaction", q(r["reaction"])))
    if r.get("onRecovery_healthFraction") is not None:
        b.children.append(kv("onRecovery_healthFraction", fmt(float(r["onRecovery_healthFraction"]))))
    if r.get("clearThisBucket"):
        b.children.append(kv("clearThisBucket", "true"))
    if r.get("clearAllBuckets"):
        b.children.append(kv("clearAllBuckets", "true"))
    return b


#: the 2016 sync filter word that matches each stagger reaction (2016's target-side test, R-GK1 section 1.1:
#: STATE_1 against PAIN_STAGGER, STATE_2 against PAIN_STAGGER_VULNERABLE)
FILTER_FOR = {"PAIN_STAGGER": "SYNCFILTER_STAGGER_STATE_1", "PAIN_STAGGER_VULNERABLE": "SYNCFILTER_STAGGER_STATE_2"}

__all__ = ["FILTER_FOR", "REACTIONS", "rule", "threat_row"]
