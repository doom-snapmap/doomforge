"""Build the demon's animation layer (md6Def, animWeb, pain graph, twitch pain)
as salted templates, plus the root-displacement table and live-check tables.

    python -m doomforge.eternal.rules.animation.build --inventory <inventory.json> \
        [--out <animation layer folder>] [--work <work folder>]

Inputs: the full inventory written by ``doomforge.eternal.rules.model.convert`` (every
asset with its object-store body and converted output).  Outputs (gitignored,
they are converted game content):

  <out>/generated/decls/md6Def/mods/{{salt}}/characters/monsters/<demon>/base/<demon>.md6.decl
  <out>/generated/decls/md6Def/mods/{{salt}}/characters/monsters/<demon>/gore/...md6.decl
  <out>/generated/decls/animWeb/mods/{{salt}}/characters/monsters/<demon>.decl
  <out>/generated/decls/AIPainGraph/mods/{{salt}}/<demon>.decl
  <out>/generated/decls/twitchPain/mods/{{salt}}/<demon>.decl
  <out>/animlayer.manifest.json   names, token rules, references for the emitter

and into ``--work``: build-report.json, frame-events.json, root-motion.json,
LIVE-CHECKS.md.
"""
from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from pathlib import Path

from mounts.sdk.core import package
from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.anim import naming
from mounts.doom_eternal.eternal.read.md6def import md6_chain, md6_inherit
from mounts.doom_eternal.eternal.rules.animation.animweb import convert_animweb, node_index
from mounts.doom_eternal.eternal.rules.animation.pain_location import location_alias, source_locations
from mounts.doom_eternal.eternal.rules.animation.md6def import (
    NOTIFY_SCHEME, DeclNamer, convert_md6def, focus_tracking, inventory_slots, last_row_frame,
)
from mounts.doom_eternal.eternal.rules.animation.pain import convert_paingraph, convert_twitchpain, injured_state_tags_uniform, pain_strings
from mounts.doom_eternal.eternal.rules.animation.rootmotion import measure_clip
from mounts.doom_eternal.eternal.rules.animation.voiceover import convert_voiceover
from mounts.sdk.doom2016.anim.editor import editor_animweb, editor_md6def
from mounts.doom_eternal.eternal.rules.animation.table import AnimlayerTableError, Table, load_table

REPO = Path(__file__).resolve().parents[5]
from mounts.sdk.core import paths as P  # noqa: E402
TYPE_DIR = {"md6def": "md6Def", "animweb": "animWeb", "aipaingraph": "AIPainGraph", "twitchpain": "twitchPain",
            "aivoiceover": "aiVoiceOver"}


def _rel(p: str) -> Path:
    return P.object_file(p) if not os.path.isabs(p) else Path(p)


def load_inventory(path: Path) -> dict:
    inv = json.loads(path.read_text(encoding="utf-8"))
    anims, decls = {}, {}
    for a in inv["assets"]:
        if a["family"] == "anim" and a.get("convert_status") == "converted":
            anims[a["name"]] = {
                "src": str(_rel(a["body"]["object"])),
                "out": str(_rel(a["converted"][0]["path"])),
                "frames": a["verify"]["frames"],
                "rate": a["verify"]["frame_rate"],
                "skeleton": a["anim"]["skeleton"],
            }
        elif a["family"].startswith("decl/") and a.get("body"):
            name = a["name"]
            if name.startswith("generated/decls/"):
                name = name[len("generated/decls/"):]
            decls[name] = {"family": a["family"], "object": str(_rel(a["body"]["object"])), "scope": a.get("scope")}
    return {"anims": anims, "decls": decls}


def _read(p: str) -> str:
    return Path(p).read_text(encoding="utf-8", errors="replace")


def _write(out: Path, decl_type: str, decl_name: str, text: str) -> str:
    dst = out / "generated" / "decls" / TYPE_DIR[decl_type] / (decl_name + ".decl")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8", newline="\n")
    return str(dst.relative_to(out)).replace(os.sep, "/")


def _in_closure(decls, kind, value):
    """Animation tokens keep engine case. Inventory folders and decl names are lowercase."""
    path = value.lower() + ".decl"
    return path in decls or kind.lower() + "/" + path in decls


def _classify(index: dict) -> dict[str, list[str]]:
    clip_nodes = defaultdict(list)
    for nk, nv in index["nodes"].items():
        for a in nv["aliases"]:
            clip_nodes[a].append(nk)
    return clip_nodes


LOCO_SUBWEBS = {"rocket_combat", "rocket_relaxed", "evades", "traversal"}
ATTACK_SUBWEBS = {"stomp", "scythe", "shoot", "missile", "seeker", "melee"}


def build(inventory: Path, out: Path, work: Path, seeker: str = "script", table: Table | None = None,
          sync: dict | None = None) -> dict:
    """``seeker`` as ``doomforge.eternal.rules.chassis.decls --seeker`` (``script``: the
    clips' wave telegraph becomes a notify for the brain; ``native``: the
    clips launch 2016's wave).  ``table``: the demon's animlayer table
    (``doomforge.eternal.rules.animation.table``); without one nothing is built.
    ``sync``: the glory-kill side (doomforge.eternal.rules.sync): ``eternal_entity`` (the demon's Eternal
    entityDef), ``carried_skeletons`` (the recipe's), ``game_skeleton(name)`` and ``game_has(name)`` (the installed
    2016 game holds a skeleton / a resource of that name); without it no sync decl is written."""
    if table is None:
        raise AnimlayerTableError("the animation layer needs a demon table (doomforge/demons/<demon>/animation.json); none was given")
    inv = load_inventory(inventory)
    anims, decls = inv["anims"], inv["decls"]
    converted = set(anims)
    frames = {k: v["frames"] for k, v in anims.items()}
    # An inherited clip can name the ancestor's voice table even when this
    # actor ships a replacement. Rebind only recipe-selected ancestor names.
    aliases = table.get("inherited_voiceovers", ())
    if aliases and (table.get("voiceover", "") + ".decl" not in decls or
                    any(not name or "aivoiceover/" + name + ".decl" in decls for name in aliases)):
        raise AnimlayerTableError("inherited voice remap needs a carried actor table and absent ancestor tables")
    stem = table.need("decl_stem")
    namer = DeclNamer({k: v["scope"] for k, v in decls.items()},
                      voice_aliases={name: table.get("voiceover_stem", stem) for name in aliases})
    report: dict = {"inventory": str(inventory), "token": naming.SALT, "seeker": seeker, "outputs": {}}
    manifest: dict = {"token": naming.SALT, "rules": {
        "resource": "mods/{{salt}}/ + Eternal resource path",
        "decl": "mods/{{salt}}/ + Eternal decl name without its md6def/ or animweb/ type folder",
        "sound_event": "Eternal Wwise event name + _{{salt}}",
        "sound_decl": "mods/{{salt}}/ + Eternal Wwise event name (lower case) + _{{salt}}: the ae_sound operand, the bank lane's sound decl",
        "file": "<type folder>/<decl name>.decl under generated/decls; the {{salt}} folder is literal until the emitter substitutes it",
    }, "decls": [], "references": {}}

    # --- md6Defs ---------------------------------------------------------
    md6_sources = list(table.need("md6def_sources"))
    primary_md6 = table.need("primary_md6def")
    web_key = table.need("animweb")
    editor = table.need("editor")
    idle_clip = editor["idle_clip"]
    all_rows = []
    alias_to_clip = {}
    primary_kits = None
    def model_text(name):
        row = decls.get("md6def/" + name + ".decl")
        return _read(row["object"]) if row else None

    model_order = {}
    primary_chain = set()
    for declared in md6_sources:
        chain = md6_chain(model_text, declared)
        if chain:
            remaining = md6_inherit(chain[-1][1])
            if remaining:
                raise AnimlayerTableError(f"{declared} has an unresolved or cyclic parent {remaining}")
        for ancestor, text in reversed(chain):
            model_order.setdefault(ancestor, text)
            if declared == primary_md6:
                primary_chain.add(ancestor)
        if not chain:
            model_order[declared] = None

    carried = frozenset(n[len("md6def/"):] for n in model_order if n.startswith("md6def/"))
    web_src = decls.get("animweb/" + web_key + ".decl")
    if web_src is None:
        raise AnimlayerTableError(f"demon {table.demon!r}: animlayer table key 'animweb' names {web_key!r}, "
                                  "which the inventory does not hold")
    web_text_et = _read(web_src["object"])
    if scope := table.get("animweb_scope"):
        from mounts.doom_eternal.eternal.rules.animation.animweb import actor_web

        web_text_et = actor_web(web_text_et, primary_md6, scope)
        report["animweb_scope"] = scope
    elif len(primary_chain) > 1:
        from mounts.doom_eternal.eternal.rules.animation.animweb import inherited_actor_web

        web_text_et = inherited_actor_web(web_text_et, primary_md6, primary_chain - {primary_md6})
    def tree_of(kind, name):
        row = decls.get(f"{kind}/{name}.decl")
        return parse(_read(row["object"])) if row else None
    actor = sync["eternal_entity"] if sync else None
    if not actor and (package.DEMONS / table.demon / "package.json").is_file():
        actor = package.load(table.demon).source.get("entity")
    if actor:
        from mounts.sdk.core.decl import decltext as D
        from mounts.sdk.core.decl.inherit import resolved

        entity = resolved(tree_of, "entitydef", actor)
        behavior = D.unquote(entity.scalar("edit", "aiEditable", "behaviors", "decl") or "")
        if behavior and tree_of("aibehavior", behavior):
            remaps = resolved(tree_of, "aibehavior", behavior).find("edit", "declRemaps")
            for kind in ("damage", "projectile"):
                pairs = remaps.get(kind + "Remaps") if remaps else None
                for row in pairs.children if pairs else ():
                    src, dst = (D.unquote(row.scalar(key) or "") for key in ("sourceDecl", "targetDecl"))
                    if src and dst:
                        namer.remaps[(kind, src)] = dst
    zones = source_locations(tree_of, actor)
    manifest["damage_locations"] = {name: next(iter(values)) for name, values in zones.items() if len(values) == 1}
    from mounts.doom_eternal.eternal.rules.model.kits import entity_scale
    actor_scale = entity_scale(tree_of, actor) if actor else 1.0
    pain_location = location_alias((model_order[n] for n in primary_chain if model_order.get(n)), web_text_et, zones)
    missing_aliases = {}
    companions = table.get("companions", {})
    slots = inventory_slots(tree_of, actor) if actor else {}
    tracking = focus_tracking(tree_of, actor) if slots else {}
    source_models = {}
    for src_name, source_text in model_order.items():
        if source_text is None:
            if src_name == primary_md6 or src_name in companions:
                raise AnimlayerTableError(f"demon {table.demon!r}: animlayer table key 'primary_md6def' names "
                                          f"{src_name!r}, which the inventory does not hold")
            report["outputs"][src_name] = {"error": "not in inventory"}
            continue
        if (inherited := md6_inherit(source_text)) in source_models:
            from mounts.doom_eternal.eternal.rules.animation.inherited import inherit_events

            source_text = inherit_events(source_text, source_models[inherited])
        source_models[src_name] = source_text
        text, rep, rows = convert_md6def(source_text, converted, frames, namer,
                                         engine_tags=(table.need("engine_tags") if src_name == primary_md6
                                                     else (table.get("engine_tags_by_md6def") or {}).get(src_name, False)),
                                         seeker=seeker,
                                         carried_md6=carried,
                                         actor=src_name in primary_chain or src_name in companions,
                                         slots=slots if src_name in primary_chain else None,
                                         tracking=tracking if src_name in primary_chain else None,
                                         companion=src_name in companions,
                                         script_commands=frozenset(table.get("script_commands", ()))
                                         if src_name in primary_chain or src_name in companions else frozenset(),
                                         counter_sound=table.get("counter_sound") if src_name in primary_chain else None,
                                         pain_location=pain_location if src_name in primary_chain else None,
                                         surface_overrides=table.get("surface_overrides"),
                                         model_scale=actor_scale if src_name in primary_chain else 1.0)
        name = naming.decl(src_name)
        f = _write(out, "md6def", name, text)
        manifest["decls"].append({"type": "md6Def", "name": name, "file": f, "eternal": src_name})
        if src_name in primary_chain and rep.get("mesh_kits_text") is not None:
            primary_kits = rep.get("mesh_kits_text")
        report["outputs"][src_name] = {k: v for k, v in rep.items() if k not in ("alias_table", "mesh_kits_text")}
        report["outputs"][src_name]["file"] = f
        if src_name in primary_chain:
            alias_to_clip.update(rep["alias_table"]["kept"])
            for alias, _ in rep["alias_table"]["kept"]:
                missing_aliases.pop(alias, None)
            missing_aliases.update(rep["alias_table"]["dropped"])
        # each row knows its md6Def: two md6Defs can hold rows for one clip name, and only the playing model's fire
        all_rows.extend(dict(r, md6def=src_name) for r in rows)
    report["missing_clips"] = sorted(missing_aliases.values())
    report["missing_aliases"] = sorted(missing_aliases)

    # --- animWeb ---------------------------------------------------------
    web_text, web_rep = convert_animweb(web_text_et, converted, pain_location=pain_location)
    from mounts.doom_eternal.eternal.rules.animation.animweb import add_summon_recovery
    web_text = add_summon_recovery(web_text, all_rows)
    web_name = naming.decl(web_key)
    f = _write(out, "animweb", web_name, web_text)
    manifest["decls"].append({"type": "animWeb", "name": web_name, "file": f, "eternal": web_key})
    web_rep["file"] = f
    report["outputs"][web_key] = web_rep
    for model, key in companions.items():
        row = decls.get("animweb/" + key + ".decl")
        if model not in model_order or not row:
            raise AnimlayerTableError(f"Missing companion model or animation web: {model}, {key}")
        text, details = convert_animweb(_read(row["object"]), converted)
        idle = table.get("companion_idle", {}).get(model)
        if idle:
            if idle not in converted:
                raise AnimlayerTableError(f"Missing idle animation for companion {model}: {idle}")
            from mounts.sdk.doom2016.anim.decltree import parse_text, write

            web = parse_text(text)
            preview = parse_text(editor_animweb(idle, model.removeprefix("md6def/")))
            if not web.find("subWebs").find("subWeb", "editor"):
                for state in preview.find("states").all("state"):
                    if not web.find("states").find("state", state.name):
                        web.find("states").children.append(state)
                web.find("subWebs").children.append(preview.find("subWebs").find("subWeb", "editor"))
                text = write(web)
        name = naming.decl(key)
        f = _write(out, "animweb", name, text)
        manifest["decls"].append({"type": "animWeb", "name": name, "file": f, "eternal": key})
        report["outputs"][key] = {**details, "file": f}
    index_et = node_index(web_text_et)

    # --- pain ------------------------------------------------------------
    pain_key, twitch_key = table.need("pain_graph"), table.need("twitch_pain")
    pain_decl = decls.get(pain_key + ".decl")
    twitch_decl = decls.get(twitch_key + ".decl")
    for key, name, found in (("pain_graph", pain_key, pain_decl), ("twitch_pain", twitch_key, twitch_decl)):
        if found is None:
            raise AnimlayerTableError(f"demon {table.demon!r}: animlayer table key {key!r} names {name!r}, "
                                      "which the inventory does not hold")
    pg_text, pg_rep = convert_paingraph(_read(pain_decl["object"]), web_name,
                                        set(index_et["nodes"]), pain_strings(all_rows),
                                        interrupt_node=table.get("interrupt_node"))
    pg_name = naming.decl(stem)
    f = _write(out, "aipaingraph", pg_name, pg_text)
    manifest["decls"].append({"type": "AIPainGraph", "name": pg_name, "file": f, "eternal": pain_key})
    pg_rep["file"] = f
    pg_rep["stagger_injured_state_check"] = injured_state_tags_uniform(web_text_et, "stagger")
    report["outputs"][pain_key] = pg_rep
    tw_text, tw_rep = convert_twitchpain(_read(twitch_decl["object"]),
                                         alias_to_clip, converted)
    f = _write(out, "twitchpain", pg_name, tw_text)
    manifest["decls"].append({"type": "twitchPain", "name": pg_name, "file": f, "eternal": "twitchpain/" + stem})
    tw_rep["file"] = f
    report["outputs"]["twitchpain/" + stem] = tw_rep

    # --- the SnapMap editor's model and animWeb (the Toybox pose) ----------
    if idle_clip in converted:
        for t, nm, text in (("md6def", naming.PREFIX + editor["md6def"], editor_md6def(table.need("mesh"), idle_clip, primary_kits)),
                            ("animweb", naming.PREFIX + editor["animweb"], editor_animweb(idle_clip, editor["md6def"]))):
            f = _write(out, t, nm, text)
            manifest["decls"].append({"type": TYPE_DIR[t], "name": nm, "file": f, "eternal": idle_clip})
        report["outputs"]["editor"] = {"md6Def": naming.PREFIX + editor["md6def"], "animWeb": naming.PREFIX + editor["animweb"],
                                       "clip": idle_clip}
    else:
        report["outputs"]["editor"] = {"error": f"{idle_clip} not converted"}

    # --- voice-over (the decl every ae_playAIVO row names) ----------------
    vo_key = table.get("voiceover")
    vo = decls.get(vo_key + ".decl") if vo_key else None
    if vo is not None:
        vo_text, vo_rep = convert_voiceover(_read(vo["object"]))
        vo_name = naming.decl(table.get("voiceover_stem", stem))
        f = _write(out, "aivoiceover", vo_name, vo_text)
        manifest["decls"].append({"type": "aiVoiceOver", "name": vo_name, "file": f, "eternal": vo_key})
        vo_rep["file"] = f
        report["outputs"][vo_key] = vo_rep
    else:
        report["outputs"][vo_key or "voiceover"] = {"error": "not in inventory" if vo_key else "the table names no voiceover"}

    if sync is not None:
        manifest["sync"] = _sync_layer(out, decls, anims, frames, converted, namer, md6_sources, all_rows, sync, report,
                                       manifest, pain_text=_read(pain_decl["object"]), web_text=web_text_et)

    manifest["references"] = {
        "decl_and_sound_values": sorted(
            [{"kind": k, "eternal": v, "emitted": e, "in_closure": _in_closure(decls, k, v)}
             for (k, v), e in namer.seen.items()], key=lambda r: (r["kind"], r["eternal"])),
        "notify_scheme": {k: v[0] for k, v in NOTIFY_SCHEME.items()},
        "notify_messages": sorted({r["args"][0] for r in all_rows if r.get("command_2016") == "ae_notify"}),
    }

    # --- root motion -------------------------------------------------------
    clip_nodes = _classify(index_et)
    rm = {}
    for path, a in sorted(anims.items()):
        if path not in alias_to_clip.values() and path not in clip_nodes:
            continue
        m = measure_clip(a["out"], Path(a["src"]).read_bytes())
        nodes = clip_nodes.get(path, [])
        m["nodes"] = nodes
        m["delta"] = sorted({index_et["nodes"][n]["delta"] for n in nodes})
        m["wrap"] = sorted({w for n in nodes for al, w in zip(index_et["nodes"][n]["aliases"], index_et["nodes"][n]["wraps"]) if al == path})
        m["node_rates"] = {n: r for n in nodes for al, r in zip(index_et["nodes"][n]["aliases"], index_et["nodes"][n]["rates"]) if al == path}
        rm[path] = m
    report["root_motion"] = {
        "clips": len(rm),
        "max_eternal_vs_2016_in": max((m["eternal_vs_2016"] for m in rm.values()), default=0),
        "max_eternal_yaw_diff_deg": max((m["eternal_yaw_diff"] for m in rm.values()), default=0),
        "max_header_vs_track_in": max((m["header_vs_track"] for m in rm.values()), default=0),
    }

    work.mkdir(parents=True, exist_ok=True)
    (work / "frame-events.json").write_text(json.dumps(all_rows, indent=1), encoding="utf-8")
    (work / "root-motion.json").write_text(json.dumps(rm, indent=1), encoding="utf-8")
    (out / "animlayer.manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    (work / "build-report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    _live_checks(work, all_rows, rm, index_et, frames, {a["out"]: 0 for a in anims.values()}, anims)
    return report


def _sync_layer(out: Path, decls: dict, anims: dict, frames: dict, converted: set, namer, md6_sources, all_rows,
                sync: dict, report: dict, manifest: dict, pain_text: str = "", web_text: str = "") -> dict | None:
    """The sync model's md6Def, the player clips' carrier md6Def and the sync animWeb (doomforge.eternal.rules.sync.web),
    with the sync-clip events that act on a participant moved to the target's clip; returns the manifest's sync
    section (names, the per-kill rows for the test bench's table)."""
    from mounts.doom_eternal.eternal.rules.sync import plan as SP
    from mounts.doom_eternal.eternal.rules.sync import web as SW

    def text_of(t: str, n: str):
        d = decls.get(f"{t}/{n}.decl")
        return _read(d["object"]) if d else None

    plan = SP.read(text_of, sync["eternal_entity"])
    if plan is None:
        report["sync"] = {"error": "the entityDef names no sync entity with participants"}
        return None
    avail = SP.availability(plan, text_of, md6_sources, lambda c: (anims.get(c) or {}).get("skeleton", ""),
                            sync["carried_skeletons"], sync["game_skeleton"])
    status = SW.statuses(plan, avail, sync.get("interaction_rules"))
    from mounts.doom_eternal.eternal.rules.sync import observer
    obs = observer.supported(plan, {p for p, st in status.items() if st["playable"]},
                             lambda c: (anims.get(c) or {}).get("skeleton", ""), sync["game_skeleton"])
    # a node whose target plays no clip (a helper body in its place): the target's hold clip
    # (doomforge.eternal.rules.sync.hold), a copy of the demon's stagger loop under a name of its own
    from mounts.doom_eternal.eternal.rules.sync import hold as SH

    source = SH.source_clip(pain_text, web_text) if pain_text and web_text else None
    if source is not None and source not in converted:
        source = None
    holds = SH.apply(plan, status, source, avail.model_2016(plan, plan.target_model, naming.PREFIX) or "")
    for hold, src in holds.items():
        frames[hold] = frames[src]
    rates = {k: float(v.get("rate") or 30) for k, v in anims.items()}
    rates.update({hold: rates.get(src, 30.0) for hold, src in holds.items()})
    section: dict = {"eternal_entity": plan.entity, "web_eternal": plan.web}
    # the sync model's md6Def, without the events that act on a participant
    played = [t for st in status.values() if st["playable"] for t, _model in st["kept"]]
    sync_clips = {t.clip for t in played if t.model == plan.model}
    observer_syncs = {r[observer.SYNC] for r in obs.values()}
    sync_clips.update(observer_syncs)
    sync_clips.update(t.clip for n in plan.nodes.values() if n.state == "null" for t in n.trees if t.model == plan.model)
    text, removed = SW.split_participant_events(text_of("md6def", plan.model), sync_clips)
    if observer_syncs:
        from mounts.doom_eternal.eternal.rules.sync import body as PB
        child = text_of("md6def", plan.observer.model)
        if child and plan.observer.model != plan.model:
            adds = {c: PB.clip_events(child, c) for c in observer_syncs}
            text = PB.merged_text(text, {c: rs for c, rs in adds.items() if rs})
    from mounts.doom_eternal.eternal.rules.animation.md6def import convert_md6def

    # the sync model is no AI: its ragdoll rows are written as 2016's non-AI models answer them (convert_events actor);
    # it is no body either (idSyncEntity has no figure), so its clips run to their end (no ragdoll-last rule)
    md6_text, md6_rep, sync_rows = convert_md6def(text, converted & sync_clips, frames, namer, actor=False, body=False)
    ended = {r["clip"] for r in sync_rows if r.get("command_2016") == "ae_syncEnd"}
    if missing := sorted(observer_syncs - ended):
        # The stock multiplayer controller releases its cast at the end of its authored observer clip.
        md6_text = SW.add_events(md6_text, {c: [{"command": "ae_syncEnd", "frame_eternal": frames[c] - 1,
                                                "args": ["syncDelayType_t SYNC_DELAY_NONE", "float 0.000000"]}]
                                            for c in missing}, frames, in_order=True)
        section["observer_ends_from_clip"] = missing
    sync_rows = [dict(r, md6def=plan.model) for r in sync_rows]
    name = naming.PREFIX + plan.model_path(plan.model)
    f = _write(out, "md6def", name, md6_text)
    manifest["decls"].append({"type": "md6Def", "name": name, "file": f, "eternal": plan.model})
    section["model"] = name
    # the participant events of the playable kills, on the target's own clip
    adds, notes = SW.moves(plan, status, removed, all_rows, namer,
                           damage_ok=lambda d: f"damage/{d}.decl" in decls)
    section["hold_clips"] = holds
    target = naming.decl(plan.target_model)
    if adds:
        entry = next(e for e in manifest["decls"] if e["name"] == target)
        path = out / entry["file"]
        path.write_text(SW.add_events(path.read_text(encoding="utf-8"), adds, frames), encoding="utf-8", newline="\n")
    # every target kill clip: the kill after the ragdoll start (doomforge.eternal.rules.sync.web.kill_with_ragdoll)
    target_clips = {t.clip for st in status.values() if st["playable"] for t, _m in st["kept"]
                    if t.model == plan.target_model}
    entry = next((e for e in manifest["decls"] if e["name"] == target), None)
    if entry is not None and target_clips:
        path = out / entry["file"]
        moved_text, kill_notes = SW.kill_with_ragdoll(path.read_text(encoding="utf-8"), target_clips, frames)
        if kill_notes:
            path.write_text(moved_text, encoding="utf-8", newline="\n")
            notes = notes + [dict(n, kill=next((p for p, st in status.items() if st["playable"] and any(
                t.clip == n["clip"] for t, _m in st["kept"])), None)) for n in kill_notes]
    section["participant_events"] = notes
    # a helper Eternal deletes after the sync (finishAction delete-after-time): removed from its own clip at
    # Eternal's moment (doomforge.eternal.rules.sync.finish)
    from mounts.doom_eternal.eternal.rules.sync import finish as SF

    SF.with_models(plan, text_of)
    removals = SF.removals(plan, text_of("md6def", plan.model), text_of, body_end=sync.get("body_end"))
    playable = {p for p, st in status.items() if st["playable"]}
    helper_adds = SF.rows(removals, playable)
    section["helper_removals"] = [r for r in removals if r["node"] in playable]
    for model in sorted({r["model"] for r in section["helper_removals"]}):
        mine = {c: rs for c, rs in helper_adds.items()
                if any(r["clip"] == c and r["model"] == model for r in section["helper_removals"])}
        entry = next((e for e in manifest["decls"] if e["name"] == naming.decl(model)), None)
        if entry is None or not mine:
            continue
        path = out / entry["file"]
        path.write_text(SW.add_events(path.read_text(encoding="utf-8"), mine, frames, in_order=True),
                        encoding="utf-8", newline="\n")
    # the hidden target a helper stands in for goes with that helper (doomforge.eternal.rules.sync.finish)
    hidden_adds = SF.hidden_target_rows(section["helper_removals"], status, frames)
    section["hidden_target_removals"] = {c: [r["args"][0] for r in rs] for c, rs in hidden_adds.items()}
    if hidden_adds:
        entry = next((e for e in manifest["decls"] if e["name"] == target), None)
        if entry is not None:
            path = out / entry["file"]
            path.write_text(SW.add_events(path.read_text(encoding="utf-8"), hidden_adds, frames, in_order=True),
                            encoding="utf-8", newline="\n")
    # the player clips' carrier
    player_clips = {t.clip for t in played if t.model in SP.GAME_MODELS}
    carrier_rows: list[dict] = []
    player_md6 = next(iter(SP.GAME_MODELS))
    section["host_sounds"] = []
    section["sound_requests"] = []
    section["player_body"] = []
    if player_clips and text_of("md6def", player_md6):
        # the sound rows of the body the player wears, merged over the web model's blocks
        # (doomforge.eternal.rules.sync.body)
        web_body = text_of("md6def", player_md6)
        body_adds, section["player_body"], body_requests = _player_body_sounds(
            plan, sync, text_of, player_md6, player_clips)
        if body_adds:
            from mounts.doom_eternal.eternal.rules.sync import body as PB

            web_body = PB.merged_text(web_body, body_adds)
        c_text, carrier_rows, c_rep = SW.carrier(web_body, player_clips, frames, namer)
        carrier_rows = [dict(r, md6def=player_md6) for r in carrier_rows]
        if body_adds:
            carrier_rows = PB.annotate(carrier_rows, body_adds, player_md6)
        # the host's kill sounds (doomforge.eternal.rules.sync.sounds): rows at the player clip's start and release
        host_adds, section["host_sounds"], section["sound_requests"] = _host_sounds(
            plan, status, sync, text_of, web_body, player_clips, namer)
        section["sound_requests"] += [e for e in body_requests if e not in section["sound_requests"]]
        if host_adds:
            c_text = SW.add_events(c_text, host_adds, frames, in_order=True)
            carrier_rows += [{"clip": clip, "command": "ae_sound", "command_2016": "ae_sound",
                              "frame_eternal": r["frame_eternal"],
                              "frame_2016": min(int(r["frame_eternal"] + 0.5), last_row_frame(frames.get(clip, 10 ** 9))),
                              "args": r["args"], "eternal": r["eternal"], "md6def": player_md6, "host": True}
                             for clip, rs in host_adds.items() for r in rs]
        # the arm blade's attachment (doomforge.eternal.rules.sync.blade): its rows on the player's clips and the tag
        # info the host model is asked for, both in the carrier
        blade = sync.get("blade")
        if blade:
            from mounts.doom_eternal.eternal.rules.sync import blade as BL

            blade_adds = {clip: rs for clip, rs in blade["rows"].items() if clip in player_clips}
            if blade_adds:
                c_text = BL.add_props(SW.add_events(c_text, blade_adds, frames, in_order=True), blade["props"])
                carrier_rows += [{"clip": clip, "command": r["command"], "command_2016": r["command"],
                                  "frame_eternal": r["frame_eternal"],
                                  "frame_2016": min(int(r["frame_eternal"] + 0.5), last_row_frame(frames.get(clip, 10 ** 9))),
                                  "args": r["args"], "md6def": player_md6, "blade": True}
                                 for clip, rs in blade_adds.items() for r in rs]
            section["blade"] = dict(blade.get("report") or {}, clips=sorted(naming.resource(c) for c in blade_adds))
        # the player's release before its sync's end (doomforge.eternal.rules.sync.web.release_before_end): 2016 stops
        # the player's clip at the sync model's ae_syncEnd, so a release on that frame is never dispatched
        ends = SW.sync_ends(plan, sync_rows)
        c_text, release_notes = SW.release_before_end(c_text, {c: e for c, e in ends.items() if c in player_clips})
        section["release_before_end"] = release_notes
        for n in release_notes:
            for r in carrier_rows:
                if r["clip"] == n["clip"] and r["frame_2016"] >= n["sync_end"]:
                    r["frame_2016"] = n["to"]
                    r["before_sync_end"] = True
        c_name = naming.decl(player_md6)
        f = _write(out, "md6def", c_name, c_text)
        manifest["decls"].append({"type": "md6Def", "name": c_name, "file": f, "eternal": player_md6})
        section["carrier"] = c_name
        section["carrier_problems"] = c_rep["problems"]
    section["player_clips"] = sorted(naming.resource(c) for c in player_clips)
    # the sync web
    w_text, w_rep = SW.sync_web(plan, status, converted, sync["game_has"])
    fp_saw = observer.first_person_saw_nodes(
        plan, {n for n, st in status.items() if st["playable"]},
        lambda c: (anims.get(c) or {}).get("skeleton", ""),
        sync["game_skeleton"],
    )
    w_text = observer.add_first_person_saw_trees(w_text, fp_saw)
    w_text = observer.add_trees(w_text, obs, naming.PREFIX + plan.model_path(plan.model),
                                naming.decl(plan.target_model))
    if fp_saw:
        section["first_person_chainsaw_nodes"] = fp_saw
    if obs:
        section["observer_nodes"] = obs
    w_name = naming.decl(plan.web)
    f = _write(out, "animweb", w_name, w_text)
    manifest["decls"].append({"type": "animWeb", "name": w_name, "file": f, "eternal": plan.web})
    section["web"] = w_name
    section["web_report"] = w_rep
    added_rows = [{"clip": clip, "command": r["command"], "command_2016": r["command"], "frame_eternal": r["frame_eternal"],
                   "frame_2016": min(int(r["frame_eternal"] + 0.5), last_row_frame(frames.get(clip, 10 ** 9))), "args": r["args"],
                   "md6def": plan.target_model}
                  for clip, rs in adds.items() for r in rs]
    added_rows += [{"clip": r["clip"], "command": SF.EVENT, "command_2016": SF.EVENT, "frame_eternal": r["frame"],
                    "frame_2016": min(int(r["frame"] + 0.5), last_row_frame(frames.get(r["clip"], 10 ** 9))),
                    "args": ["float %.6f" % (r["delay_ms"] / 1000.0)], "md6def": r["model"]}
                   for r in section["helper_removals"] if r.get("ends") != "timer"]
    added_rows += [{"clip": clip, "command": SF.EVENT, "command_2016": SF.EVENT, "frame_eternal": r["frame_eternal"],
                    "frame_2016": min(int(r["frame_eternal"] + 0.5), last_row_frame(frames.get(clip, 10 ** 9))),
                    "args": r["args"], "md6def": plan.target_model}
                   for clip, rs in hidden_adds.items() for r in rs]
    from mounts.doom_eternal.eternal.rules.animation.inherited import participant_rows

    cast_rows = participant_rows(text_of, all_rows, {plan.target_model, *avail.stand_ins})
    section["kills"] = SW.kill_rows(plan, status, sync_rows + carrier_rows + cast_rows + added_rows, rates)
    section["model_problems"] = md6_rep["events"]["problems"]
    report["sync"] = {k: v for k, v in section.items() if k != "kills"}
    return section


def _with_install(text_of, sync: dict):
    """``text_of`` falling back to the installed game (``sync["eternal_decl"]``, ``<type>/<name>.decl`` -> text) for a
    decl outside the closure (the host entityDef, the body it wears and that body's md6Defs)."""
    fallback = sync.get("eternal_decl")

    def text(t: str, n: str):
        out = text_of(t, n)
        if out is None and fallback is not None:
            try:
                out = fallback(f"{t}/{n}.decl")
            except Exception:       # the install is absent or lacks the decl: left out
                out = None
        return out
    return text


def _player_body_sounds(plan, sync: dict, text_of, web_model: str, player_clips) -> tuple:
    """The sound rows of the body the host wears (doomforge.eternal.rules.sync.body): ({clip: rows}, notes, events
    to request). Without the host, its body, the md6Defs or the sound catalogue: no row and a note saying why."""
    from mounts.doom_eternal.eternal.rules.sync import body as PB
    from mounts.doom_eternal.eternal.rules.sync import plan as SP
    from mounts.doom_eternal.eternal.rules.sync import sounds as SN

    decl = _with_install(text_of, sync)
    host = SP.player_participant(plan)
    tree = SP.resolved(decl, "entitydef", (host or {}).get("entityDef") or SP.PLAYER)
    model, notes = PB.body_model(tree, lambda n: SP.resolved(decl, "entitydef", n))
    if model is None:
        return {}, notes, []
    chain = PB.md6_chain(lambda n: decl("md6def", n), model)
    notes.append({"result": "chain", "md6defs": [n for n, _t in chain]})
    adds, rows, requests = PB.chain_sound_rows(chain, web_model, player_clips, sync.get("sound_known"),
                                               SN.SOUND_EVENTS)
    return adds, notes + rows, requests


def _host_sounds(plan, status: dict, sync: dict, text_of, tp_body_text: str | None, player_clips, namer) -> tuple:
    """The host's kill sounds for the carrier (doomforge.eternal.rules.sync.sounds.host_rows), named for 2016.
    The host is the sync entity's player participant; its entityDef is read from the closure, else from the
    installed game through ``sync["eternal_decl"]`` (``<type>/<name>.decl`` -> text or None); ``sync["sound_known"]``
    says which events Eternal's catalogue has.  Without either, no row and a note saying why."""
    from mounts.doom_eternal.eternal.rules.sync import plan as SP
    from mounts.doom_eternal.eternal.rules.sync import sounds as SN

    host = SP.player_participant(plan)
    name = (host or {}).get("entityDef") or SP.PLAYER
    host_text = _with_install(text_of, sync)
    known = sync.get("sound_known")
    tree = SP.resolved(host_text, "entitydef", name)
    if tree is None or known is None:
        why = "the host entityDef %s is not readable" % name if tree is None else "no sound catalogue was given"
        return {}, [{"result": "none: " + why}], []
    parms = SN.host_sound_parms(tree)
    nodes = {}
    for path, st in status.items():
        if not st.get("playable") or plan.nodes[path].state == "null":
            continue
        clip = next((t.clip for t, _m in st["kept"] if t.clip in player_clips), None)
        nodes[path] = {"player_clip": clip}
    adds, notes, requests = SN.host_rows(nodes, SN.node_kinds(plan.interactions), parms, known,
                                         SN.release_frames(tp_body_text, player_clips))
    return SN.named_rows(adds, namer), notes, requests


def _fmt(v: float) -> str:
    return f"{v:.1f}"


def _node_rate(index: dict, node: str, clip: str) -> float:
    n = index["nodes"][node]
    for al, r in zip(n["aliases"], n["rates"]):
        if al == clip:
            return r
    return 1.0


def _by_rate(nodes, rate_of) -> dict:
    out = defaultdict(list)
    for n in nodes:
        out[rate_of(n)].append(n)
    return out


def _live_checks(work: Path, rows, rm, index, frames, _unused, anims):
    """LIVE-CHECKS.md.  Every time and speed is at the rate the clip really
    plays at through its node: the clip's own frame rate (30 fps) times the
    animWeb alias ``rate`` (TL1 D8: mortar_into, rate 1.5, fired its frames at
    frame / 45 s).  A clip reached through nodes of different rates gets one
    table (or row) per rate."""
    by_clip = defaultdict(list)
    for r in rows:
        by_clip[r["clip"]].append(r)
    clip_nodes = _classify(index)
    lines = ["# Animation layer: live checks for the integration lane (generated by "
             "mounts.doom_eternal.eternal.rules.animation.build)", "",
             "Frames are 2016 integer frames. A clip plays at its own rate (Eternal's clips: 30 fps) times the",
             "animWeb alias `rate` of the node that plays it (`rate`; 1 when the web gives none), so",
             "time = frame / (30 x rate). `Eternal` is the source frame before rounding; the 2016 row fires within",
             "half a frame of Eternal. Rates written as a scalar in a blend equation (`anim0 * falterRate`) are set",
             "by code at run time and are not included.", "",
             "## 1. Attack clips: frame-event timing", "",
             "For each clip played through its web node, confirm with the console frame-command trace (or the",
             "daemon's frame-command observer) that each row fires at the listed time after the node starts.", ""]
    attack = sorted(p for p, ns in clip_nodes.items() if any(n.split("/")[0] in ATTACK_SUBWEBS for n in ns))
    for p in attack:
        groups = _by_rate(clip_nodes[p], lambda n: _node_rate(index, n, p))
        for rate in sorted(groups):
            nf = frames.get(p) or 1
            lines.append(f"### {p.split('/motion/')[-1]}  (nodes: {', '.join(groups[rate])}; rate {rate:g}; "
                         f"{nf} frames, {(nf - 1) / (30 * rate):.2f} s)")
            lines.append("")
            lines.append("| frame | ms | Eternal frame | command | args |")
            lines.append("|---|---|---|---|---|")
            for r in sorted(by_clip.get(p, []), key=lambda r: (r["frame_2016"], r["row"])):
                if r["command_2016"] in ("ae_leftFoot", "ae_rightRearFoot", "ae_phaseMarker", "ae_animDeltaCorrection", "ae_animDeltaCorrectionEnd"):
                    continue
                ms = r["frame_2016"] * 1000 / (30 * rate)
                lines.append(f"| {r['frame_2016']} | {ms:.0f} | {r['frame_eternal']:.2f} | {r['command_2016']} | {' '.join(r.get('args', []))} |")
            lines.append("")
    lines += ["## 2. Locomotion clips: root displacement", "",
              "Play each node and measure the entity origin from node start to node end (or over whole loops for",
              "WRAP_REPEAT). Expected values are decoded from the converted clip's origin channel and agree with the",
              "Eternal source decode (metres x UNITS_PER_METRE, doomforge.doom2016.units) to the precision in build-report.json. x forward, y left, units.",
              "One loop of a WRAP_REPEAT clip lasts (frames - 1) / (30 x rate) s (`loop s`). Measure a loop speed over",
              "whole loops after the entry blend: the edge from idle blends over its `destDuration` (5 frames), during",
              "which the origin moves at about half speed, and a scripted request takes effect a frame later, so a",
              "window that starts at the request reads low (TL1: walk 476.5 units in 3.0 s from idle = 158.8 units/s; the",
              "blend and one frame account for about 19 units; over whole loops the walk is 221.0 units per 1.333 s =",
              "165.8 units/s).", "",
              "| clip | node(s) | delta | wrap | rate | frames | loop s | dx | dy | dz | yaw deg | speed units/s |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for p in sorted(rm):
        m = rm[p]
        if not any(n.split("/")[0] in LOCO_SUBWEBS for n in m["nodes"]):
            continue
        groups = _by_rate(m["nodes"], lambda n: m.get("node_rates", {}).get(n, 1.0))
        for rate in sorted(groups):
            dur = (m["frames"] - 1) / (30 * rate)
            lines.append(f"| {p.split('/motion/')[-1]} | {', '.join(groups[rate])} | {'/'.join(m['delta'])} | {'/'.join(m['wrap'])} | {rate:g} | {m['frames']} | {dur:.3f} | {_fmt(m['dx'])} | {_fmt(m['dy'])} | {_fmt(m['dz'])} | {_fmt(m['yaw_deg'])} | {_fmt(m['speed_in_s'] * rate)} |")
    lines += ["", "## 3. Attack clips that move the body (same measurement)", "",
              "| clip | node(s) | delta | rate | frames | s | dx | dy | yaw deg |", "|---|---|---|---|---|---|---|---|---|"]
    for p in sorted(rm):
        m = rm[p]
        if any(n.split("/")[0] in ATTACK_SUBWEBS for n in m["nodes"]) and (m["planar"] > 1 or abs(m["yaw_deg"]) > 1):
            groups = _by_rate(m["nodes"], lambda n: m.get("node_rates", {}).get(n, 1.0))
            for rate in sorted(groups):
                lines.append(f"| {p.split('/motion/')[-1]} | {', '.join(groups[rate])} | {'/'.join(m['delta'])} | {rate:g} | {m['frames']} | {(m['frames'] - 1) / (30 * rate):.2f} | {_fmt(m['dx'])} | {_fmt(m['dy'])} | {_fmt(m['yaw_deg'])} |")
    (work / "LIVE-CHECKS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None) -> int:
    from mounts.sdk.core.paths import output_arg

    ap = argparse.ArgumentParser()
    ap.add_argument("--inventory", type=Path, required=True)
    ap.add_argument("--table", type=Path, required=True,
                    help="the demon's animlayer table (doomforge/demons/<demon>/animation.json)")
    ap.add_argument("--out", type=output_arg, help="default .local/doomforge/cache/<demon>/animlayer")
    ap.add_argument("--work", type=output_arg, help="default .local/doomforge/cache/<demon>/animlayer-work")
    ap.add_argument("--seeker", choices=("script", "native"), default="script",
                    help="as doomforge.eternal.rules.chassis.decls --seeker (default script)")
    a = ap.parse_args(argv)
    table = load_table(a.table)
    rep = build(a.inventory, a.out or P.cache(table.demon) / "animlayer", a.work or P.cache(table.demon) / "animlayer-work",
                seeker=a.seeker, table=table)
    summary = {k: v for k, v in rep.items() if k in ("root_motion",)}
    summary["outputs"] = {k: v.get("file") for k, v in rep["outputs"].items()}
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
