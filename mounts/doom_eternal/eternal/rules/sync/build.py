"""The decl generator's glory-kill and stagger side (``doomforge.eternal.rules.chassis.decls`` calls :func:`build`).

Writes, through the generator's context (so the 2016 key gate checks every key): one ``syncInteractions`` decl per
playable Eternal interaction of the demon (doomforge.eternal.rules.sync.interactions), the sync entity's entityDef
(doomforge.eternal.rules.sync.entity), and leaves on ``ctx.sync`` what the entityDef's ``syncMelee`` block and the
threat table's stagger row need (doomforge.eternal.rules.chassis.aibuild) and the interaction side of the test
bench's table (``sync-expected.json`` beside the contribution).
"""

from __future__ import annotations

import json

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_eternal.eternal.rules.chassis.core import PREFIX, OutDecl, fix_lists, validate
from mounts.doom_eternal.eternal.rules.sync import entity as SE
from mounts.doom_eternal.eternal.rules.sync import interactions as SI
from mounts.doom_eternal.eternal.rules.sync import plan as SP
from mounts.doom_eternal.eternal.rules.sync import stagger as SS

SYNC_ROOT = "idDeclSyncInteraction"


def _is_length(path: str) -> bool:
    from mounts.doom_eternal.eternal.read import typeinfo

    u = typeinfo.unit_of(SYNC_ROOT, path)
    return u is not None and u.replace(" ", "") in typeinfo.LENGTH_UNITS


def _constant(name: str) -> bool:
    from mounts.sdk.doom2016.anim import vocab

    return name in vocab.enum_names()


def _compact(node) -> None:
    """A list the key gate took members from is renumbered and sized again (``syncStats`` after a stat no 2016
    interaction writes was dropped)."""
    for c in node.children or ():
        if c.is_block:
            _compact(c)
    n = node.get("num")
    members = [c for c in node.children or () if c.key.startswith("item[") and c.key.endswith("]")]
    if n is None or n.is_block or not (n.value or "").isdigit() or int(n.value) <= len(members):
        return
    if members and [int(c.key[5:-1]) for c in members] != list(range(len(members))):
        for i, c in enumerate(sorted(members, key=lambda c: int(c.key[5:-1]))):
            c.key = f"item[{i}]"
    n.value = str(len(members))


def build(ctx) -> dict:
    N = ctx.names
    text_of = lambda t, n: ctx.src.text(t, n) if ctx.src.has(t, n) else None
    out: dict = {"stagger": None, "interactions": [], "not_written": [], "entity": None}
    ctx.sync = out
    # the stagger rule, from the damage-state graph
    graph = SP.resolved(text_of, "aidamagestategraph", N.damage_state_graph) if N.damage_state_graph else None
    rule = SS.rule(graph) if graph is not None else None
    out["stagger"] = rule
    behavior = SP.resolved(text_of, "aibehavior", N.behavior)
    if rule is not None and behavior is not None:
        for key in ("staggerLength", "staggerLength_Vulnerable", "canRetaliateFromStagger"):
            v = behavior.scalar("edit", "damageBehaviors", key) or behavior.scalar("edit", key)
            if v is not None:
                rule[key] = unquote(v)
    plan = SP.read(text_of, N.eternal_entity)
    if plan is None:
        ctx.note("glory kills", "syncMelee (the demon's sync interactions)", "none: the entityDef names no sync entity")
        return out
    # what the mod carries (the same decision as the animation layer's and the model stage's)
    md6_sources = []
    table = getattr(ctx, "recipe", {}).get("animlayer_table")
    if table:
        from mounts.sdk.core import paths as P

        path = P.resolve(table, ctx.demon)
        if path.is_file():
            md6_sources = json.loads(path.read_text(encoding="utf-8")).get("md6def_sources", [])

    def clip_skeleton(clip: str) -> str:
        a = ctx.src.asset(clip)
        return ((a or {}).get("anim") or {}).get("skeleton", "")

    avail = SP.availability(plan, text_of, md6_sources, clip_skeleton, ctx.recipe.get("skeletons", []),
                            lambda s: ctx.stock.has_name(s, "skeleton"))
    status = {p: SP.node_status(plan, n, avail, PREFIX) for p, n in plan.nodes.items()}
    # the helper bodies the gore pass wrote (doomforge.eternal.rules.sync.plan.stand_ins: their entityDefs and graphs)
    bodies = [s for s in avail.stand_ins.values() if ("entityDef", s["entity"]) in ctx.out]
    for st in status.values():
        si = st.get("stand_in")
        if st["playable"] and si is not None and si.model not in {s["model"] for s in bodies}:
            st["playable"] = False
            st["reason"] = "the helper body that plays in the target's place was not written by the gore pass"
    rules = SI.Rules(stagger_reaction=(rule or {}).get("reaction"), is_length=_is_length,
                     has_2016=lambda n: ctx.stock.has_name(n),
                     corpus_has=lambda p: ctx.corpus.has("syncInteractions", p), constant=_constant)
    refs = []
    for name, tree in plan.interactions:
        nodes = SP.anim_nodes(tree)
        unplayable = [f"{n}: {status[n]['reason']}" if n in status else f"{n}: no such node in the sync web"
                      for n in nodes if n not in status or not status[n]["playable"]]
        written, why = SI.translate(tree, rules)
        if why or not nodes or unplayable:
            reasons = ([why] if why else []) + (unplayable or ([] if nodes else ["it names no animation"]))
            out["not_written"].append({"eternal": name, "nodes": nodes, "reason": "; ".join(reasons)})
            continue
        for w in written:
            out_name = name + w.suffix
            src = "syncinteractions/" + name
            for key, value, eternal, how in w.rows:
                ctx.row(out_name, "syncInteractions", key, value, src, key, eternal, how)
            validate(ctx, w.root, "syncInteractions", out_name, src)
            _compact(w.root)
            fix_lists(w.root)
            ctx.add(OutDecl("syncInteractions", out_name, w.root, [src], "a glory kill"))
            refs.append(PREFIX + out_name)
            out["interactions"].append({"eternal": name, "name": PREFIX + out_name, "nodes": nodes,
                                        **SI.summary(w.root)})
    out["refs"] = refs
    if not refs:
        ctx.note("glory kills", "syncMelee (the demon's sync interactions)",
                 "not set: none of its interactions can be played by the mod")
        return out
    # the sync entity
    cls = unquote(plan.edit.scalar("class") or "") or "idSyncEntity"
    sync_tree = SP.resolved(text_of, "entitydef", plan.entity)
    cls = unquote(sync_tree.scalar("class") or "") or cls
    ent_name = SE.bare(plan.entity, "")
    helpers = [{"participant": s["participant"], "entity": PREFIX + s["entity"]} for s in bodies]
    root, rows = SE.sync_entity(plan, PREFIX, PREFIX + N.entity, cls, helpers)
    from mounts.doom_eternal.eternal.rules.model import observer_rig
    from . import observer
    playable = {n for interaction in out["interactions"] for n in interaction["nodes"]}
    def extracted_rig(clip):
        asset = ctx.src.asset(clip)
        return clip_skeleton(clip) if asset and asset.get("status") == "extracted" and asset.get("body") else ""
    fp_saw = observer.first_person_saw_nodes(plan, playable, extracted_rig, lambda n: ctx.stock.has_name(n, "skeleton"))
    observer.add_first_person_saw_cast(root, plan, fp_saw)
    if plan.observer and ctx.stock.has_name(observer_rig.DEST, "skeleton"):
        obs = observer.supported(plan, playable, extracted_rig, lambda n: ctx.stock.has_name(n, "skeleton"))
        observer.add_cast(root, plan.observer, PREFIX + N.entity, PREFIX + SE.bare(plan.web, "animweb/"), obs)
    for key, value, eternal, how in rows:
        ctx.row(ent_name, "entityDef", key, value, "entitydef/" + plan.entity, key, eternal, how)
    validate(ctx, root, "entityDef", ent_name, "entitydef/" + plan.entity)
    fix_lists(root)
    ctx.add(OutDecl("entityDef", ent_name, root, ["entitydef/" + plan.entity], "the sync entity (glory kills)"))
    out["entity"] = PREFIX + ent_name
    out["participants"] = [{"index": 0, "entityDef": "player", "role": "player"},
                           {"index": 1, "entityDef": PREFIX + N.entity, "role": "target"}]
    out["participants"] += [{"index": 2 + i, "entityDef": h["entity"], "role": "helper",
                             "eternal": h["participant"].get("entityDef"), "stands_in_for": "target"}
                            for i, h in enumerate(helpers)]
    kept = {h["participant"].get("entityDef") for h in helpers}
    out["helpers_left_out"] = [{"eternal": p.get("entityDef"), "reason": "a helper the mod does not carry (its "
                                "kills are left out this pass, or its tree is left out of the node)"}
                               for p in plan.participants if p.get("type") == "HELPER" and p.get("entityDef") not in kept]
    ctx.note("glory kills", "syncMelee: %d interactions, sync entity %s" % (len(plan.interactions), plan.entity),
             "%d written (%s); %d not (sync-expected.json says why)"
             % (len(refs), ", ".join(r[len(PREFIX):] for r in refs), len(out["not_written"])))
    return out


__all__ = ["build"]
