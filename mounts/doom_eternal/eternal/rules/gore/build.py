"""Build a demon's gore, ragdoll and death decls into the decl generator's context.

Called by ``doomforge.eternal.rules.chassis.decls`` after the effect decls (so the gore
effect decl and its particles are carried through the same writers).  Adds:

* ``goreGraph`` ``ai/<demon>`` (wound nodes by region + the signature
  full-body subgraph) and ``ai/<demon>_corpse`` (the signature gore entity's);
* ``gorewounds`` ``wounds/<demon>/<wound>`` for every damage wound and the
  corpse's ``sig_death``;
* ``entityDef`` the signature gore entity (idGoreEntity: the signature death
  model playing ``death/signature/signature_front``), named as Eternal names it;
* one ``articulatedFigure`` decl (text grammar, written raw) per Eternal figure of
  the demon, on its model's own skeleton, and one for the signature model (the
  main figure's ragdoll on the signature model's skeleton, ``<main figure>_gore``);
* the wound blood blend images (Eternal ``*_blood``) as contributed images,
  with the material keys the virtual-texture material writer must add;
* wound effects on the gore graph's FX declaration and the conditions its wounds raise.
"""

from __future__ import annotations

import re
from pathlib import Path

from mounts.doom_eternal.eternal.rules.chassis.core import PREFIX, Ctx, OutDecl, block, kv, q
from mounts.sdk.core.decl.decltext import Node, norm, unquote

from mounts.doom_eternal.eternal.rules.gore import expected as X
from mounts.doom_eternal.eternal.rules.gore import graph as G
from mounts.doom_eternal.eternal.rules.gore.breakables import Breakables, size_wound_pools
from mounts.doom_eternal.eternal.rules.gore.destructibles import skeleton_bind
from mounts.doom_eternal.eternal.read.gore import EternalGore, items, strings
from mounts.doom_eternal.eternal.read.md6def import mesh_of
from mounts.doom_eternal.eternal.rules.gore.ragdoll import AF_TOKENS, af_tokens, build_af, parse_settings


def figures(g: EternalGore, main_figure: str, sig_md6def: str) -> dict:
    """The 2016 articulatedFigure decls: name -> (ragdoll key, skeleton key, md6Def it binds, the Eternal figure whose
    settings it takes). Every Eternal figure of the demon on its own model's skeleton, then the signature model's:
    the main figure's ragdoll and settings on the signature model's skeleton, named ``<main figure>_gore``."""
    out = {}
    for name, f in sorted(g.figures.items(), key=lambda kv: (kv[0] != main_figure, kv[0])):
        key, model = name, f["model"]
        if f.get("inherited"):
            if name != main_figure:
                continue
            if g.md6def_skeleton(model) != g.md6def_skeleton(g.main_md6def):
                raise ValueError(f"{name}: inherited figure binds a different skeleton")
            model = g.main_md6def
            key = _md6(model).removesuffix(".md6") + "_auto"
            if key in g.figures:
                raise ValueError(f"{name}: inherited figure collides with {key}")
        out[key] = (f["ragdoll"], g.md6def_skeleton(model), _md6(model), name)
        if name == main_figure and sig_md6def:
            out[key + "_gore"] = (f["ragdoll"], g.md6def_skeleton(sig_md6def), _md6(sig_md6def), name)
    return out


def _md6(md6def: str) -> str:
    return md6def[len("md6def/"):] if md6def.startswith("md6def/") else md6def


def _gore_entity_wounds(g: EternalGore, wound_trees: dict, models: dict | None = None) -> dict[str, list[str]]:
    """entityDef -> the leaves its gore container lists, for every idGoreEntity a wound of the demon spawns (the
    signature death models: graph.Reach); ``models``, when given, gets each entity's md6Def."""
    out = {}
    for tree in wound_trees.values():
        ent = G.spawned_entity(tree)
        if not ent or ent in out or not g.has_decl("entitydef", ent):
            continue
        e = g.decl("entitydef", ent)
        if unquote(e.scalar("class") or "") != "idGoreEntity":
            continue
        c = unquote(e.scalar("edit", "goreComponent", "goreContainer") or "")
        if models is not None:
            models[ent] = unquote(e.scalar("edit", "renderModelInfo", "model") or "")
        if c and g.has_decl("gorecontainer", c):
            names = strings(g.model_container(c).find("edit", "wounds"))
            out[ent] = [n if n in wound_trees else G.wound_key(n) for n in names]
    return out


def _hit_groups(wound: Node, gore_groups: dict, damage: dict, parents: dict) -> list[str]:
    """The 2016 damage groups a hit on the wound's Eternal gore hit group lands in (graph.damage_groups_of): the
    groups a full-body gib that opens it names; empty (any hit) when the hit group covers every damage group."""
    joints = gore_groups.get(unquote(wound.scalar("damageRequirements", "woundHitGroup") or ""), [])
    groups = G.damage_groups_of(joints, damage, parents)
    return [] if set(groups) >= set(damage) else groups


def _stock_end(ctx: Ctx, ent, entity: str, rows: list, what: str) -> None:
    """Give a gore body with an articulated figure the ``fadeAndRemoval`` most stock gore bodies with a figure write
    (doomforge.doom2016.effects.gorebody: the timer from the body's spawn), with a row naming Eternal's values. Every
    such body the converter writes ends so: a sync kill's body, a gib's remains, a cut body (R-AR4b; the manager's
    decision on R-GT1 Q4). The gate's death path checks it (doomforge.doom2016.checks.death)."""
    end = _body_end(ctx)
    edit = ent.find("edit")
    fade = edit.find("fadeAndRemoval")
    if fade is None:
        fade = block("fadeAndRemoval")
        edit.children.append(fade)
    before = {"fadeAfterMS": fade.scalar("fadeAfterMS"), "removeAfterMS": fade.scalar("removeAfterMS"),
              "fxCondition": fade.scalar("fxCondition")}
    rows.append({"helper" if what == "sync helper" else "body": entity, "changed": "fadeAndRemoval", "eternal": before,
                 "written": {"fadeAfterMS": end.fade_after_ms, "removeAfterMS": end.remove_after_ms,
                             "fxCondition": end.condition},
                 "why": "a gore body with a figure (%s) ends as DOOM 2016's own: this timer from its spawn (%d of the "
                        "%d stock gore bodies with a figure)" % (what, end.shared_by, end.bodies)})
    fade.set("fadeAfterMS", str(end.fade_after_ms))
    fade.set("removeAfterMS", str(end.remove_after_ms))
    fade.set("fxCondition", '"%s"' % end.condition)


def _body_end(ctx: Ctx):
    """2016's own gore bodies' end timer, read once from the installed game (doomforge.doom2016.effects.gorebody)."""
    if not hasattr(ctx, "gore_body_end"):
        from mounts.sdk.doom2016.effects import gorebody

        ctx.gore_body_end = gorebody.stock(ctx.stock)
    return ctx.gore_body_end


def _variant_wounds(g: EternalGore, body: str, container: str) -> dict[str, str]:
    """Match a variant's whole wound table to the parent body a cut helper still names.

    Require identical ordered node names and an actual MD6 ancestor. A helper's
    own extra nodes (the cut and its sprays) retain their exact declarations.
    """
    ancestors = {name for name, _ in g.md6def_chain("md6def/" + body)[1:]}
    if not ancestors:
        return {}
    current = strings(g.model_container(container).find("edit", "wounds"))
    keys = [G.wound_key(n) for n in current]
    replacements = {}
    for name in g.names("gorecontainer"):
        other = g.model_container(name)
        if unquote(other.scalar("edit", "model") or "") not in ancestors:
            continue
        previous = strings(other.find("edit", "wounds"))
        if [G.wound_key(n) for n in previous] == keys:
            replacements.update(zip(previous, current, strict=True))
    return replacements


def _stand_ins(ctx: Ctx, g: EternalGore, sources: dict, wound_trees: dict) -> list[dict]:
    """The demon's sync helpers that are bodies of it the mod carries (doomforge.eternal.rules.sync.plan.stand_ins),
    each with its gore container's wounds and the event wounds its model's clips open."""
    import json

    from mounts.sdk.core import paths as Paths
    from mounts.doom_eternal.eternal.rules.sync import plan as SP

    text_of = lambda t, n: ctx.src.text(t, n) if ctx.src.has(t, n) else None
    plan = SP.read(text_of, ctx.names.eternal_entity)
    if plan is None:
        return []
    table = (getattr(ctx, "recipe", None) or {}).get("animlayer_table")
    path = Paths.resolve(table, ctx.demon) if table else None
    md6 = json.loads(path.read_text(encoding="utf-8")).get("md6def_sources", []) if path and path.is_file() else []
    from mounts.doom_eternal.eternal.rules.sync import finish as SF

    SF.with_models(plan, text_of)
    removals = SF.removals(plan, text_of("md6def", plan.model) if plan.model else None, text_of,
                           body_end=_body_end(ctx))
    out = []
    replacements = _variant_wounds(g, ctx.names.md6, ctx.names.gore_container)
    for s in SP.stand_ins(plan, text_of, set(md6)):
        if not g.has_decl("gorecontainer", s["container"]):
            continue
        c = g.model_container(s["container"])
        names = strings(c.find("edit", "wounds"))
        h_listed = []
        for name in names:
            key = G.wound_key(name)
            if key in sources and sources[key] != name:
                key = name
                if key in sources and sources[key] != name:
                    raise ValueError(f"wound node {key!r} names both {sources[key]!r} and {name!r}")
            # Keep loading the helper's authored declarations and their breakables.
            # Only the graph's lookup of its living damage nodes changes on a variant.
            h_listed.append(G.wound_key(replacements[name]) if name in replacements else key)
            if key not in wound_trees and g.has_decl("gorewounds", name):
                sources[key] = name
                wound_trees[key] = g.decl("gorewounds", name)
        helper_md6 = g.model_text(s["model"])
        named = G.event_names(helper_md6)
        evs = G.event_wounds(h_listed, wound_trees, named)
        tree = SP.resolved(text_of, "entitydef", s["entity"])
        # the mesh kits each listed wound hides when it opens (visuals.disableMeskKits: whole meshes, the armour
        # plates a kill's wound takes off, where the helper's md6Def has their Gore kit: graph.disabled_kits), and the
        # helper's mesh they are surfaces of
        kits = {}
        for full, leaf in zip(names, h_listed):
            if g.has_decl("gorewounds", full):
                hide = G.disabled_kits(g.decl("gorewounds", full), helper_md6)
                if hide:
                    kits[leaf] = hide
        mesh = mesh_of(g.md6def_chain(s["model"]))
        out.append(dict(s, listed=h_listed, named=named, events=evs, container_tree=c, tree=tree, removals=removals,
                        named_not_carried=sorted(n for n in named if n not in h_listed), kits=kits,
                        mesh=mesh))
    return out


# the wound blood blend images (board part -> Eternal *_blood image): the demon's board, board.json "blood_blend"
# 2016's wound materials only ever write usewoundclip 0 (41 of 41 shipped): the stump (wound) material
# must not be cut by the clipping spheres that hide the broken surfaces around it.
BLOOD_KEYS = {"wounds": {"usewoundclip": "0.000000"}}
# Every body material of a model cut by its baked wound masks opts out of the sphere cut too: its wounds' clipping
# spheres are Eternal's hit spheres (where a hit must land), not a cut (G2).  The opt-out only reaches the depth
# pre-pass when the material names that pass's program (G7): a body that names none is drawn there by the engine's
# built-in wound pre-pass (preZDrawWound, chosen in VK 0x141A367E0 for a material without its own pre-pass) while the
# body's parm block, which keeps only parms its named programs read, holds no usewoundclip (read live), so the pass
# reads the renderparm default 1 and cuts the skin inside every sphere: holes past the kit, the room seen through
# the chest.  Naming prezdrawwound keeps usewoundclip 0 on the material and makes it the pass that reads it (the
# stock form: every one of the 41 stock materials writing usewoundclip 0 names its pre-pass, 12 of them this one).
# The shadow pass (shadowvmtrclipspheres) has no opt-out in 2016 and still cuts the shadow by the spheres.
CUT_MODEL_KEYS = {"zprepassprogram": "prezdrawwound", "usewoundclip": "0.000000"}
SHAKE = ("advancedScreenViewShake", "screenviewshake/sp/gibs/full_body_gibs")
RUMBLE = ("rumble", "sp/full_body_gibs")


def _decal(ctx: Ctx, name: str) -> str | None:
    """The demon's own decal for an Eternal blood decal (Eternal's images in the
    engine decal atlas, doomforge.eternal.rules.effects.effects.Effects.decal)."""
    return ctx.effects.decal(name)


_STRING_FIELD = re.compile(r"^\s*(?:idList\s*<\s*)?(?:idAtomicString|idStr|const char\s*\*)\b[^;]*?\s(\w+)\s*;", re.M)
_GORE_STRUCT = re.compile(r"^struct (idDeclGore\w*|goreSpawnerInfo_t|gibSprayDecal_t|gibBloodPoolDecal_t)\s*\{(.*?)^\};",
                          re.M | re.S)


def _string_leaves() -> frozenset[str]:
    """The gore decls' fields 2016's reflection types as strings (idAtomicString, idStr, or a list of them): a mesh
    kit, a joint, a body name. Their values are names the mod's own md6Def and skeleton define, never enum words, so
    an upper-case name (R-SO1: one demon's kits are ``GORE_CHEST_SOCK``) is not judged against 2016's enums.
    Read from reference/snaphak_info/idlib.h (the 2016 reflection dump)."""
    cached = getattr(_string_leaves, "_v", None)
    if cached is None:
        header = Path(__file__).resolve().parents[5] / "reference" / "snaphak_info" / "idlib.h"
        text = header.read_text(encoding="utf-8", errors="replace") if header.is_file() else ""
        cached = frozenset(f for m in _GORE_STRUCT.finditer(text) for f in _STRING_FIELD.findall(m.group(2)))
        _string_leaves._v = cached
    return cached


def check_gore_keys(ctx: Ctx, root: Node, t16: str) -> list[str]:
    """Every key path against the installed decls of the type; a goreGraph
    ``links.<node>`` key is the node's own name, so any shipped node name
    stands for it. A field 2016 types as a string holds a name (``_string_leaves``), not an enum word."""
    names = _string_leaves()
    corpus = ctx.corpus._paths(t16)
    # a spray names a condition of an fx decl (fxCondition_t); any condition 2016's fx decls start on is one
    fx_conditions = set(ctx.corpus.record("fx", "edit.editEvents.item[].startCondition.item[]")["enum"])
    linkless = {}
    for p, rec in corpus.items():
        parts = p.split(".")
        if "links" in parts:
            i = parts.index("links")
            if i + 1 < len(parts):
                parts[i + 1] = "*"
        linkless.setdefault(".".join(parts), rec)
    bad = []

    def visit(node: Node, prefix: tuple[str, ...]) -> None:
        for c in node.children:
            p = list(prefix + (norm(c.key),))
            if "links" in p and p.index("links") + 1 < len(p):
                p[p.index("links") + 1] = "*"
            path = ".".join(p)
            rec = linkless.get(path)
            if rec is None or not rec["block" if c.is_block else "scalar"]:
                bad.append(f"{t16} {path}")
            elif path.endswith("goreSpray.sprayFX") and unquote(c.value) not in fx_conditions:
                bad.append(f"{t16} {path} = {c.value} (not an fx condition)")
            elif (not c.is_block and ctx.corpus.is_enum_value(c.value) and not path.endswith("goreSpray.sprayFX")
                  and [k for k in p if k != "item[]"][-1] not in names
                  and not (path.endswith("allowedDirections.item[]") and G.direction_2016(c.value))
                  and not ctx.corpus.enum_ok(t16, path, c.value)):
                bad.append(f"{t16} {path} = {c.value}")
            if c.is_block:
                visit(c, tuple(p))

    visit(root, ())
    return bad


CINEMATIC = re.compile(r"\bFX_CINEMATIC_(?:MP_)?\d+\b")


def _free_conditions(main: Node, conds: set[str], named: str = "") -> list[str]:
    """2016's cinematic conditions that nothing of the demon names, in order. 2016 raises an FX_CINEMATIC_n only where
    something names it: a clip's ae_startFX / ae_stopFX, a wound's goreSpray.sprayFX, a script (read: 2016's own
    effects name them only in fx decls, clips and wounds; no engine code raises one by itself). So a condition is free
    when no event of the demon's own fx decl starts or stops it and it appears nowhere in ``named``: the text of every
    decl the emit has converted so far (every fx decl, every wound), the Eternal clips of the demon and of the bodies
    its kills play in its place, and its Eternal wounds."""
    used = set(CINEMATIC.findall(named))
    for ev in items(main.find("edit", "editEvents")):
        for key in ("startCondition", "stopCondition"):
            used |= {unquote(c.value) for c in (ev.get(key).children if ev.get(key) is not None else ())
                     if c.key.startswith("item[")}
    pool = [f"FX_CINEMATIC_{i}" for i in range(1, 41)] + [f"FX_CINEMATIC_MP_{i}" for i in range(1, 41)]
    return [c for c in pool if c in conds and c not in used]


def _named_text(ctx: Ctx, wound_trees: dict, clips: list[str]) -> str:
    """Every name the demon's converted decls, its Eternal wounds and the given Eternal clip texts hold, as one text.
    A scan for names already taken, not a carry: it credits nothing to the coverage ledger (core.ledger.untracked)."""
    from mounts.sdk.core.decl.decltext import write
    from mounts.sdk.core.ledger import untracked

    parts = list(clips)
    with untracked():
        for od in list(ctx.out.values()):
            root = getattr(od, "root", None)
            if root is not None:
                parts.append(write(root))
        parts += [write(t) for t in wound_trees.values()]
    return "\n".join(parts)


def carry_wound_sprays(ctx: Ctx, rows: list, wound_trees: dict, gore_fx: str, conds: set[str],
                       clips: list[str] = ()) -> dict[str, str]:
    """Map the component's unsupported spray condition onto its gore graph (Eternal 25216728 0x140c56c70)."""
    main = ctx.out.get(("fx", gore_fx)) if gore_fx else None
    if main is None:
        return {}
    wanted = sorted({unquote(t.scalar("edit", "visuals", "goreSpray", "sprayFX") or "")
                     for t in wound_trees.values() if t.find("edit") is not None} - {""} - conds)
    if not wanted:
        return {}
    free = _free_conditions(main.root, conds, _named_text(ctx, wound_trees, list(clips)))
    renames: dict[str, str] = {}
    mev = main.root.find("edit", "editEvents")
    for cond in wanted:
        picked = _fx_events_on(ctx, gore_fx, cond)
        if not picked or not free:
            rows.append({"spray": cond, "dropped": f"{len(picked)} event(s)",
                         "why": "no event starts on it" if not picked else "no free 2016 cinematic condition left"})
            continue
        new = free.pop(0)
        renames[cond] = new
        _carry_events(ctx, picked, new, gore_fx, conds, mev)
        rows.append({"spray": cond, "as": new, "events": [unquote(e.scalar("name") or "") for _n, e in picked],
                     "from": sorted({n for n, _e in picked}),
                     "rule": "a wound's spray condition 2016 does not name, carried under a free cinematic condition"})
    return renames


def _fx_events_on(ctx: Ctx, name: str, cond: str) -> list[tuple[str, Node]]:
    """The events of the Eternal fx decl ``name`` that start on ``cond``: (decl name, event)."""
    if not name or not ctx.src.has("fx", name):
        return []
    picked = []
    for ev in items(ctx.src.tree("fx", name).find("edit", "editEvents")):
        sc = ev.get("startCondition")
        if cond in [unquote(c.value) for c in (sc.children if sc is not None else ()) if c.key.startswith("item[")]:
            picked.append((name, ev))
    return picked


def _carry_events(ctx: Ctx, picked: list[tuple[str, Node]], cond: str, target: str, conds: set[str], mev: Node) -> None:
    """Eternal fx events converted as the effects stage converts them and appended to the 2016 fx decl ``target``
    (its editEvents ``mev``), each started on ``cond`` and stopped by nothing."""
    from mounts.doom_eternal.eternal.rules.effects import fxbuild as FB

    evs = block("editEvents", kv("num", len(picked)))
    origins = {}
    for name, ev in picked:
        ev = ev.copy()
        origins.update(FB.source_fields(ev, f"fx/{name}", f"edit.editEvents.{ev.key}"))
        ev.get("startCondition").children = [kv("num", 1), kv("item[0]", q(cond))]
        stop = ev.get("stopCondition")
        if stop is not None:
            ev.children.remove(stop)
        evs.children.append(ev)
    tmp = Node("", children=[block("edit", evs)])
    src = f"fx/{picked[0][0]}"
    # Validate only this appended batch. Its temporary indices can overlap the target's existing actions.
    previous_rows, ctx.table = ctx.table, []
    try:
        FB._prepare_fx_rows(ctx, tmp, target, src, conds, origins, 0)
        conv = FB.transform(ctx, tmp, "fx", target, src, FB._fx_rules(ctx), FB._fx_resolver(ctx),
                            units="fx", origins=origins)
        added_rows = ctx.table
    finally:
        ctx.table = previous_rows
    n = int(mev.scalar("num"))
    added = items(conv.find("edit", "editEvents"))
    for row in added_rows:
        parts = row["key"].split(".", 3)
        if len(parts) >= 3 and parts[:2] == ["edit", "editEvents"] and parts[2].startswith("item["):
            parts[2] = f"item[{n + int(parts[2][5:-1])}]"
            row["key"] = ".".join(parts)
        ctx.table.append(row)
    for j, ev in enumerate(added):
        ev = ev.copy()
        ev.key = f"item[{n + j}]"
        mev.children.append(ev)
    mev.get("num").value = str(n + len(added))


def carry_wound_starts(ctx: Ctx, rows: list, wound_trees: dict, target: str, conds: set[str],
                       clips: list[str] = ()) -> set[str]:
    """The effects a wound starts as it opens (``effects.fxToStart``), raised in 2016 by the wound's own spray (R-GV1).

    Eternal's wound activation starts each condition of its ``effects.fxToStart`` on the gore component's effects
    (FUN_140c56c70; read: the kill head wounds start FX_START_DEATH_SIGNATURE, the smoke out of the opened head).
    2016's wound raises exactly one condition, its ``goreSpray.sprayFX`` (346 stock wounds, no other start key). So the
    events that start on the component's fxToStart condition are converted into ``target`` (the gore graph's fxDecl,
    where 2016 raises the spray:
    R-LV1) started on the wound's spray condition; a wound without a spray condition 2016 names is given a free
    cinematic one, at its first destructible's tag. ``fxToStop`` is not carried: the one condition it names on the
    ported demons is FX_START_DEATH_2, the death burn-away, which is DOOM 2016's own (docs/PLATFORM.md). Checked on
    three demons; grade read. Returns the conditions it gave wounds (to add to ``conds``)."""
    main = ctx.out.get(("fx", target))
    if main is None:
        return set()
    mev = main.root.find("edit", "editEvents")
    given: set[str] = set()
    done: set[tuple[str, str]] = set()
    free = None
    for leaf, tree in sorted(wound_trees.items()):
        e = tree.find("edit")
        starts = strings(e.find("effects", "fxToStart")) if e is not None else []
        if not starts:
            continue
        picked = [(cond, event) for cond in starts for event in _fx_events_on(ctx, target, cond)]
        if not picked:
            continue
        spray = e.find("visuals", "goreSpray")
        own = unquote(spray.scalar("sprayFX") or "") if spray is not None else ""
        if own not in conds:
            if free is None:
                free = _free_conditions(main.root, conds | given, _named_text(ctx, wound_trees, list(clips)))
            if not free:
                rows.append({"wound": leaf, "dropped": f"effects.fxToStart {', '.join(starts)}",
                             "why": "no free 2016 cinematic condition left for the wound to raise"})
                continue
            own = free.pop(0)
            given.add(own)
            tag = next((unquote(d.scalar("fxTagName") or "") for d in items(e.find("destructibles"))
                        if d.scalar("fxTagName")), "")
            vis = e.find("visuals")
            if vis is None:
                vis = block("visuals")
                e.children.append(vis)
            if spray is None:
                spray = block("goreSpray")
                vis.children.append(spray)
                if tag:
                    spray.children.append(kv("tagJoint", q(tag)))
            node = spray.get("sprayFX")
            if node is None:
                spray.children.insert(0, kv("sprayFX", q(own)))
            else:
                node.value = q(own)
        todo = [(c, f) for c, f in picked if (c, own) not in done]
        if not todo:
            continue
        done |= {(c, own) for c, _f in todo}
        _carry_events(ctx, [f for _c, f in todo], own, target, conds | given, mev)
        rows.append({"wound": leaf, "starts": starts, "as": own,
                     "events": [unquote(f[1].scalar("name") or "") for _c, f in todo],
                     "rule": "a wound's fxToStart events, started on the wound's own spray condition"})
    return given


def build(ctx: Ctx, inventory: Path, log=print) -> dict:
    g = EternalGore(inventory)
    N = ctx.names
    rows: list[dict] = []
    notes: list[dict] = []
    conds = set(ctx.corpus.record("fx", "edit.editEvents.item[].startCondition.item[]")["enum"])

    md6_text = g.model_text(N.md6)
    damage, gore_groups = G.eternal_joint_groups(md6_text)
    container = g.model_container(N.gore_container)
    # the container's parent (its inherit, ai_default on every ported demon): the decals and graph defaults it gives
    ai_default = g.decl("gorecontainer", unquote(container.scalar("inherit") or "") or "ai_default")
    sources = G.wound_sources(g, container)
    wound_trees = {key: g.decl("gorewounds", name) for key, name in sources.items()}
    listed = [G.wound_key(n) for n in strings(container.find("edit", "wounds"))]
    models: dict = {}
    reach = G.Reach(wound_trees, listed, _gore_entity_wounds(g, wound_trees, models), models)
    # the signature full-body gib, and the gore entity (signature death model) it spawns when it spawns one
    sig_entity = reach.entity
    sig_tree = g.decl("entitydef", sig_entity) if sig_entity else None
    sig_md6def = unquote(sig_tree.scalar("edit", "renderModelInfo", "model") or "") if sig_tree is not None else ""
    gore_fx = unquote(container.scalar("edit", "fxDecl") or "")
    af = figures(g, N.figure, sig_md6def)
    ctx.main_figure = next((name for name, (_, _, model, source) in af.items()
                            if model == N.md6 and source == N.figure), N.figure)
    gore_af = ctx.main_figure + "_gore"
    wound_dir = G.wound_dir(ctx.demon)

    hide = sorted({k for t in wound_trees.values() if t.find("edit") is not None
                   for k in strings(t.find("edit", "visuals", "disableMeskKits"))})
    # No clipping spheres fitted to the hidden kits.  A 2016 sphere cuts EVERY surface inside it whose material does
    # not opt out, so a sphere fitted to an armour piece or a cable bundle opened see-through holes in the skin around
    # it (M8). The surfaces a wound removes are hidden by name instead: the emitter cuts the model by Eternal's baked
    # wound masks (doomforge.eternal.rules.gore.masks) and the brain names each wound's meshes to the engine (ai:wound_hides). The
    # only spheres a wound carries are its hit spheres (below), and the body materials opt out of the cut
    # (usewoundclip 0, CUT_MODEL_KEYS): the spheres only say where a hit must land.
    spheres: dict = {}

    # where a hit must land: Eternal's wound hit spheres in the bind pose (doomforge.eternal.rules.gore.expected), written as the
    # wounds' clipping spheres (graph.convert_wound); a joint no damage group lists is struck through its ancestor's
    main_skeleton = g.md6def_skeleton("md6def/" + N.md6)
    # A variant may share its parent's figure. Keep the same skeleton and
    # bodies, but bind the figure to the selected model for the host lookup.
    if N.figure in af and af[N.figure][2] != N.md6:
        ragdoll, skeleton, bound, settings = af[N.figure]
        chain = g.md6def_chain("md6def/" + N.md6)
        if bound in {_md6(name) for name, _ in chain[1:]}:
            if skeleton != main_skeleton:
                raise ValueError(f"{N.figure}: inherited figure skeleton differs from {N.md6}")
            af[N.figure] = (ragdoll, skeleton, N.md6, settings)
    bind = skeleton_bind(g.body(g.skeleton_paths[main_skeleton]))
    skel = g.skeletons[main_skeleton]
    hit_spheres = {k: [X.bind_sphere(s, bind) for s in v] for k, v in X.hit_spheres(md6_text).items()}
    # Eternal opens a wound on damage inside its hit group's spheres, whatever shape the shot met; 2016 counts a hit for
    # a wound only when the shape it met is a joint of the wound's damage groups. A shot into the spheres meets one of
    # the hit-test shapes that overlap them, so each wound takes the groups of those joints too (R-SO1: the first
    # ported demon's chest wounds were reached only through the gut's small shapes; the chest's big one stood in front)
    shapes = [dict(X.bind_sphere(s, bind), joint=s["joint"].lower()) for k, v in X.hit_test_spheres(md6_text).items()
              if "damaged" not in k.lower() for s in v if s["joint"].lower() in bind]
    # (the wounds' own requirements only: a full-body gib has no spheres to bound it, so it keeps its hit group's joints)
    wound_groups = {k: list(dict.fromkeys(list(v) + X.struck_joints(hit_spheres.get(k, []), shapes)))
                    for k, v in gore_groups.items()}
    parents = {skel.names[i].lower(): skel.names[p] for i, p in enumerate(skel.parents) if p >= 0}
    br = Breakables(ctx, g, ctx.effects.assets, getattr(ctx, "salt", None), log=log, sig_md6def=sig_md6def)
    # the wounds the kills open by name (graph.event_wounds): on the demon's own model (its container's), and on each
    # body of the demon a sync kill plays in its place (doomforge.eternal.rules.sync.plan.stand_ins)
    main_model = unquote(container.scalar("edit", "model") or "") or "md6def/" + N.md6
    main_text = g.model_text(main_model)
    main_named = G.event_names(main_text)
    main_events = G.event_wounds(listed, wound_trees, main_named, reach)
    helpers = _stand_ins(ctx, g, sources, wound_trees)
    events = set(main_events) | {leaf for h in helpers for leaf in h["events"]}
    # sprays 2016 cannot name, carried under a free cinematic condition (the wounds then write the new name)
    clip_texts = [main_text] + [g.model_text(h["model"]) for h in helpers if h.get("model")]
    renames = carry_wound_sprays(ctx, rows, wound_trees, gore_fx, conds, clip_texts)
    for t in wound_trees.values():
        sp = t.find("edit", "visuals", "goreSpray") if t.find("edit") is not None else None
        node = sp.get("sprayFX") if sp is not None else None
        if node is not None and unquote(node.value) in renames:
            node.value = q(renames[unquote(node.value)])
    conds = conds | set(renames.values())
    conds |= carry_wound_starts(ctx, rows, wound_trees, gore_fx, conds, clip_texts)
    wounds, ledger = G.build_wounds(container, wound_trees, events=events, reach=reach, damage=damage,
                                    gore_groups=wound_groups,
                                    clip_spheres=spheres, conditions=conds, rows=rows, notes=notes,
                                    breakables=br.convert, sound=ctx.sound, hit_spheres=hit_spheres,
                                    parents=parents)
    for leaf, root in wounds.items():
        purpose = "a wound a kill clip opens by name" if leaf in events else "wound"
        if leaf in events and wound_trees[leaf].find("edit", "woundMasks"):
            # Mask cuts, when available, are recorded separately by the mesh
            # stage. The event decl itself has no place for these textures.
            ctx.drop(wound_dir + leaf, "gorewounds", "edit.woundMasks", None, f"gorewounds/{sources[leaf]}",
                     "2016 event wounds use pre-cut surfaces and mesh hides instead of runtime wound mask textures")
        ctx.add(OutDecl("gorewounds", wound_dir + leaf, root, [f"gorewounds/{sources[leaf]}"], purpose))

    # the graphs' splatters and pool are DOOM 2016's own (borrowed, owner 2026-11-16: doom2016.decls.blood); the
    # source's decals are converted only when the installed game gives none to read
    from mounts.sdk.doom2016.decls.blood import stock_gore_blood
    blood = stock_gore_blood(ctx.stock)
    decals = {}
    for it in [] if blood is not None else items(ai_default.find("edit", "damageSplatterDecals")) + [
            d for p in items(ai_default.find("edit", "bloodPools")) for d in items(p.find("decalParms"))]:
        name = unquote(it.scalar("decalMat"))
        decals[name] = _decal(ctx, name)
    main_body = wound_trees[reach.main].find("edit") if reach.main else None
    sig = None if main_body is None else {
           "entity": PREFIX + sig_entity if sig_entity else "",
           "wound_type": unquote(main_body.scalar("woundType")),
           "min": float(main_body.scalar("damageRequirements", "damageRange", "minRange")),
           # Eternal's -1 is no maximum, and so is a negative maximum to 2016's full body gib test (VK 0x1408F9120)
           "max": float(main_body.scalar("damageRequirements", "damageRange", "maxRange") or -1),
           "sound": ctx.sound(unquote(main_body.scalar("effects", "soundEvent"))),
           "shake": ctx.stock_ref(SHAKE[0], SHAKE[1]), "rumble": ctx.stock_ref(RUMBLE[0], RUMBLE[1])}
    if sig is not None:
        # a gib that spawns a signature death model spawns no destructible: its pieces belong to that model's own
        # wound (the corpse wound, below), which throws them from that model's tags. A gib that opens on the
        # demon's own model is a wound node (its kits, spray, pieces and sound: graph.Reach) the subgraph opens
        sig["breakables"] = []
        if not sig_entity:
            sig.update(sound=None, open_nodes=[reach.main],
                       groups=_hit_groups(main_body, gore_groups, damage, parents))
    # every other destructible Eternal gives the demon (the weapon-specific signature variants): converted,
    # spawned by nothing 2016 raises (see graph.NOT_REACHABLE)
    for leaf, tree in sorted(wound_trees.items()):
        e = tree.find("edit")
        for d in items(e.find("destructibles") if e is not None else None):
            rig = "gore" if reach.gore_rig(leaf) else "main"
            br.convert(unquote(d.scalar("decl")), unquote(d.scalar("fxTagName")), rig)
    gg = G.build_graph(wounds, wound_trees, ai_default, decals=decals, sig=sig,
                       wound_name=lambda leaf: PREFIX + wound_dir + leaf, gore_fx=gore_fx,
                       members=[leaf for leaf in wounds if leaf in listed], events=frozenset(main_events),
                       blood=blood)
    ctx.add(OutDecl("goreGraph", N.gore_graph, gg, ["gorecontainer/" + N.gore_container, "gorecontainer/ai_default"],
                    "the demon's gore graph"))

    if sig_entity:
        # the signature death model: its own graph, its wound shown at spawn (reach.corpse) and its entity
        corpse = N.gore_graph + "_corpse"
        corpse_container = unquote(sig_tree.scalar("edit", "goreComponent", "goreContainer") or "")
        sig_wound = G.convert_sig_wound(wound_trees[reach.corpse], conds, rows, sound=ctx.sound,
                                        breakables=br.convert, leaf=reach.corpse)
        ctx.add(OutDecl("gorewounds", wound_dir + reach.corpse, sig_wound, [f"gorewounds/{sources[reach.corpse]}"],
                        "the signature model's wound (shown at spawn)"))
        ctx.add(OutDecl("goreGraph", corpse, G.build_corpse_graph(PREFIX + wound_dir + reach.corpse, decals=decals,
                                                                  ai_default=ai_default, gore_fx=gore_fx,
                                                                  leaf=reach.corpse),
                        ["gorecontainer/" + corpse_container], "the signature model's gore graph"))
        sig_ent = G.build_sig_entity(PREFIX + af[gore_af][2], PREFIX + N.fx, PREFIX + corpse, PREFIX + gore_af,
                                     sig_tree)
        _stock_end(ctx, sig_ent, sig_entity, rows, "the signature death remains")
        ctx.add(OutDecl("entityDef", sig_entity, sig_ent, ["entitydef/" + sig_entity], "signature death model"))

    # the bodies of the demon a kill plays in its place: entityDef and gore graph (their wounds are written above)
    helper_report = []
    from mounts.doom_eternal.eternal.rules.sync import finish as SF

    for h in helpers:
        hgraph = "ai/" + h["container"].rsplit("/", 1)[-1]
        hfx = unquote(h["container_tree"].scalar("edit", "fxDecl") or "") or gore_fx
        damage_leaves = [leaf for leaf in h["listed"] if leaf in wounds and leaf not in events]
        ctx.add(OutDecl("goreGraph", hgraph,
                        G.build_helper_graph(damage_leaves, h["events"], wound_trees, ai_default, h["container_tree"],
                                             decals=decals, wound_name=lambda leaf: PREFIX + wound_dir + leaf,
                                             gore_fx=hfx, blood=blood),
                        ["gorecontainer/" + h["container"], "gorecontainer/ai_default"],
                        "the gore graph of the body a kill plays in the demon's place"))
        fx = h["fx"] if ("fx", h["fx"]) in ctx.out else N.fx
        figure = h["figure"] if h["figure"] in af else ""
        ent = G.build_sig_entity(PREFIX + _md6(h["model"]), PREFIX + fx, PREFIX + hgraph,
                                 PREFIX + figure if figure else "", h["tree"])
        if not figure:
            ent.find("edit").children = [c for c in ent.find("edit").children if c.key != "afProperties"]
        # a helper with a figure ends as 2016's own gore bodies end: their fadeAndRemoval, from the body's spawn
        # (doomforge.eternal.rules.sync.finish, doomforge.doom2016.effects.gorebody)
        if figure:
            _stock_end(ctx, ent, h["entity"], rows, "sync helper")
            end = _body_end(ctx)
            late_clip = [r["remove_ms"] for r in h["removals"] if r["entity"] == h["entity"] and r.get("ends") != "timer"
                         and r["remove_ms"] > end.fade_after_ms]
            if late_clip:
                rows.append({"helper": h["entity"], "degraded": "the clip removes the body at %d ms, after 2016's fade "
                                                                "starts at %d ms" % (max(late_clip), end.fade_after_ms)})
        fade = ent.find("edit", "fadeAndRemoval")
        # a helper without a figure that Eternal deletes after the sync: 2016's own fade must not restart its
        # burn-away before the clip removes it (doomforge.eternal.rules.sync.finish)
        late = None if figure else SF.fade_after(fade.scalar("fadeAfterMS") if fade is not None else None,
                                                 h["removals"], h["entity"])
        if fade is not None and late is not None and str(late) != (fade.scalar("fadeAfterMS") or ""):
            rows.append({"helper": h["entity"], "changed": "fadeAndRemoval.fadeAfterMS",
                         "eternal": fade.scalar("fadeAfterMS"), "written": late,
                         "why": "the sync helper is removed by its clip at %d ms (Eternal's delete after the "
                                "sync's end); 2016's fade would restart its burn-away first"
                                % max(r["remove_ms"] for r in h["removals"] if r["entity"] == h["entity"])})
            fade.set("fadeAfterMS", str(late))
        ctx.add(OutDecl("entityDef", h["entity"], ent, ["entitydef/" + h["entity"]],
                        "the body a kill plays in the demon's place (a sync helper)"))
        helper_report.append({"entity": h["entity"], "model": h["model"], "container": h["container"],
                              "graph": hgraph, "fx": fx, "figure": figure or None, "damage_wounds": damage_leaves,
                              "event_wounds": h["events"], "named_not_carried": h["named_not_carried"],
                              "mesh": h.get("mesh"), "kits": h.get("kits") or {}})

    # ragdolls
    raw = getattr(ctx, "raw_decls", None)
    if raw is None:
        raw = ctx.raw_decls = {}
    from mounts.doom_eternal.eternal.rules.model.kits import entity_scale
    actor_scale = entity_scale(lambda t, n: ctx.src.tree(t, n) if n and ctx.src.has(t, n) else None,
                               ctx.names.eternal_entity) if ctx.names.eternal_entity else 1.0
    af_report = {}
    for name, (rd, sk, md6, settings_of) in af.items():
        settings = parse_settings(g.body(f"generated/decls/articulatedfigure/{settings_of}.decl").decode())
        text, rep = build_af(g.ragdolls[rd], g.skeletons[sk], PREFIX + md6, settings,
                             scale=actor_scale if md6 == ctx.names.md6 else 1.0)
        if g.ragdolls[rd].untyped_radius:
            rep["untyped_radius"] = list(g.ragdolls[rd].untyped_radius)
            notes.append({"subject": "ragdoll", "figure": name, "degraded": (
                "bodies " + ", ".join(g.ragdolls[rd].untyped_radius) + " give no capsule radius in Eternal's ragdoll "
                "record: drawn at the figure's median radius")})
        for kind, toks in af_tokens(text).items():
            extra = toks - AF_TOKENS.get(kind, set())
            if extra:
                raise ValueError(f"articulatedFigure {name}: {kind} tokens {sorted(extra)} not read by 2016")
        raw[("articulatedFigure", name)] = text
        af_report[name] = {"eternal_ragdoll": rd, "skeleton": sk, "model": PREFIX + md6, **rep}

    # wound blood: the emitter writes woundbloodblend (the board layout's "blood" image, Eternal's
    # woundcapblood made the grey mask 2016's blends are) and BLOOD_KEYS on the board's wound materials
    blood = {part: {"eternal": path, "keys": dict(BLOOD_KEYS.get(part, {})),
                    "writer": f"mounts.doom_eternal.eternal.emit (doomforge/demons/{ctx.demon}/board.json blood)"}
             for part, path in (getattr(ctx, "recipe", None) or {}).get("gore", {}).get("blood_blend", {}).items()}

    size_wound_pools(ctx.out)
    bad = []
    for (t16, name), decl in ctx.out.items():
        if t16 in ("goreGraph", "gorewounds"):
            bad += [f"{name}: {b}" for b in check_gore_keys(ctx, decl.root, t16)]
    if bad:
        raise ValueError("gore keys build 13954591 does not write:\n  " + "\n  ".join(bad[:40]))

    # every field of the demon's Eternal gore decls no rule carries, dropped with its reason (rules.gore.fields): the
    # wounds the port converts are its gorewounds decls; a wound it does not, with the reason the conversion gives
    from mounts.doom_eternal.eternal.rules.gore import fields as GF

    ported = {leaf for leaf in wound_trees if ("gorewounds", wound_dir + leaf) in ctx.out}
    why_not = {r["wound"]: r.get("why") or r.get("disposition") for r in ledger if r.get("wound")}
    containers = {n: g.decl("gorecontainer", n) for n in g.names("gorecontainer")}
    GF.account(ctx, wound_trees, sources, ported, why_not, containers)

    # the expected wound table (doomforge.eternal.rules.gore.expected): Eternal's own rows, read beside the live trace
    expected = X.table(ctx.demon, N.gore_container, container, wound_trees, md6_text, bind, list(skel.names))
    expected["event_wounds"] = X.event_rows(N.gore_graph, main_events, main_named, wound_dir) + [
        r for h in helpers for r in X.event_rows("ai/" + h["container"].rsplit("/", 1)[-1], h["events"], h["named"],
                                                 wound_dir)]
    expected["helpers"] = [{"entity": r["entity"], "container": r["container"], "graph": r["graph"],
                            "wounds": r["damage_wounds"] + r["event_wounds"], "mesh": r["mesh"], "kits": r["kits"]}
                           for r in helper_report]
    from mounts.doom_eternal.eternal.rules.gore import owner_fx
    owners = [(N.eternal_entity, N.entity, N.gore_graph)]
    owners += [(h["entity"], h["entity"], h["graph"]) for h in helper_report]
    if sig_entity:
        owners.append((sig_entity, sig_entity, corpse))
    routes = owner_fx.carry(ctx, owners, wound_trees, wound_dir, conds, clip_texts)
    if routes:
        expected["owner_effects"] = routes
    report = {
        "expected": expected,
        "wounds": ledger, "wound_rows": rows, "notes": notes, "event_wounds": sorted(events),
        "helpers": helper_report,
        "clip_spheres": {k: [list(map(lambda x: round(x, 3), s)) for s in v] for k, v in spheres.items()},
        "gore_hit_groups": sorted(gore_groups), "ragdolls": af_report, "wound_blood": blood,
        "decals": decals, "signature": sig,
        "destructibles_not_built": sorted({r["dropped"].split(" ", 1)[1] for r in rows
                                           if r.get("dropped", "").startswith("destructible")}),
        "breakables": br.report,
    }
    log(f"gore: {len(wounds)} wound nodes, {len(ledger)} Eternal wounds classified, "
        f"{len(af)} articulated figures, {sum(len(v) for v in spheres.values())} clipping spheres")
    ctx.gore_figures = af
    report["_binaries"] = br.binaries
    report["_pending"] = br.pending
    return report


__all__ = ["build", "check_gore_keys", "CUT_MODEL_KEYS", "wound_name", "MAIN_AF", "GORE_AF", "AF"]
