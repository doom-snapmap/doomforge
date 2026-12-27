"""Resolve an actor's presentation from its model, inherited settings and FX graphs."""

from collections import defaultdict
from dataclasses import dataclass
import json
import math

from mounts.sdk.core.decl.decltext import Node, parse, unquote, write
from mounts.doom_dark_ages.darkages.audio import write_audio
from mounts.doom_dark_ages.darkages.gore import gore_expected, gore_surfaces, md6_gore_kits, write_wounds
from mounts.doom_dark_ages.darkages.gibs import read_gibs, write_figures
from mounts.doom_dark_ages.darkages.fragments import WoundFragments
from mounts.doom_dark_ages.darkages.particles import actor_presentation, projectile_presentation
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.materials import body_materials
from mounts.doom_dark_ages.darkages.read import fxdispatch, logicfx
from mounts.doom_dark_ages.darkages.read.fragments import wound_fragments
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit, edit, items, leaves, stage_material, value
from mounts.sdk.doom2016.effects import burnaway
from mounts.sdk.doom2016.units import metres_to_units

PLACEHOLDER_FOOTSTEPS = {"play_md6_editor_footstep"}
_BURN_CACHE: dict[str, burnaway.StockBurnAway] = {}


def _stock_burnaway(stock):
    key = str(getattr(stock, "root", id(stock)))
    cached = _BURN_CACHE.get(key)
    if cached is None:
        cached = burnaway.stock(stock)
        _BURN_CACHE[key] = cached
    return cached


def inject_burnaway(folder, fx_path, stock):
    """Give actor and gore-body effects the shared three-condition burn-away."""
    dest = folder / (fx_path + ".decl")
    tree = parse(dest.read_text(encoding="utf-8")) if dest.is_file() else Node("", children=[])
    events = tree.ensure("edit").ensure("editEvents")
    events.children = [
        c for c in events.children
        if not (c.key.startswith("item[") and burnaway.fades(c)
                and burnaway.BURN_CONDITION not in burnaway._conditions(c, "startCondition"))
    ]
    burnaway.replace(events, _stock_burnaway(stock).body_items())
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(write(tree), encoding="utf-8", newline="\n")


def _vector(node, name, axes, defaults):
    return [float(node.scalar(name, axis, default=str(v))) for axis, v in zip(axes, defaults, strict=True)]


def tags(model):
    table = model.find("edit", "tagInfoList", "tags")
    entries = {}
    for row in table.children if table else ():
        if not row.is_block:
            continue
        name = unquote(row.scalar("tagName"))
        transform = row.get("tagData")
        if not transform or not transform.scalar("parentJoint") or name in entries:
            raise ValueError(f"Invalid model tag {name}")
        entries[name] = (unquote(transform.scalar("parentJoint")), _vector(transform, "trans", "xyz", (0, 0, 0)),
                         _vector(transform, "rot", "xyzw", (0, 0, 0, 1)))
    return entries


def md6_props(model, *, extra_tags=None, model_scale=1.0):
    """Write native DOOM 2016 prop tags in local joint space."""
    rows = tags(model)
    for name, transform in (extra_tags or {}).items():
        if name in rows and rows[name] != transform:
            raise ValueError(f"Conflicting attachment tag {name}")
        rows[name] = transform
    if not rows:
        return ""
    result = ['\t\tprop "_info" {']
    for name, (parent, trans, rot) in rows.items():
        if not all(map(math.isfinite, trans + rot)) or abs(sum(q * q for q in rot) - 1) > .001:
            raise ValueError(f"Invalid tag transform on {name}")
        pos = " ".join(f"{metres_to_units(x) * model_scale:.9g}" for x in trans)
        quat = " ".join(f"{x:.9g}" for x in rot)
        result.extend([f'\t\t\ttag {json.dumps(name)} {{', f'\t\t\t\ttrans ( {pos} )', f'\t\t\t\trot ( {quat} )',
                       f'\t\t\t\tparent {json.dumps(parent)}', '\t\t\t}'])
    return "\n".join([*result, '\t\t}', ''])


def _attachment_slots(model, catalog):
    result = []
    table = model.find("edit", "slots", "slotList")
    for slot in table.children if table else ():
        if not (choices := slot.get("items")):
            continue
        for choice in choices.children:
            path = unquote(choice.scalar("model", default=""))
            result.append({"slot": unquote(slot.key), "item": unquote(choice.key), "model": path,
                           "slot_transform": value(slot.get("attachDef")), "item_transform": value(choice.get("attachDef")),
                           "mounted": any(catalog.find(k, path) for k in ("modelSkinned", "baseModel", "model"))})
    return result


def _kits(model):
    result = {}
    node = model.find("edit", "meshKitGroups")
    for group in node.children if node else ():
        idx = int(group.key.removeprefix("meshKitGroups[").removesuffix("]"))
        result[idx] = {unquote(row.key): [unquote(m.value) for m in items(row.get("meshNames"))] for row in group.children}
    return result


def _wounds(catalog, actor):
    container = unquote(actor.scalar("goreComponent", "goreContainer", default=""))
    if not container:
        return {}, {}
    gore = edit(catalog, "gorecontainer", container)
    wounds = {}
    for row in items(gore.get("wounds")):
        name = unquote(row.value)
        wound = edit(catalog, "gorewounds", name)
        wounds[name] = value(wound)
    return {"name": container, "fields": value(gore)}, wounds


@dataclass
class Presentation:
    actor: str
    model: str
    slots: list
    events: dict
    actor_sounds: dict
    death_sounds: list
    effects: list
    conditions: dict
    listeners: dict
    particles: dict
    gore: dict
    wounds: dict
    kits: dict
    references: dict
    gibs: dict
    fragments: dict

    def receipt(self):
        return {key: val for key, val in vars(self).items() if key not in ("gibs", "fragments")}


def _event_ref(node):
    ref = node.get("event")
    return {"library": unquote(ref.scalar("decl")).removeprefix("idDeclLogicLibrary:"),
            "id": int(ref.scalar("id")), "name": unquote(ref.scalar("string")).rsplit(":", 1)[-1],
            "properties": value(node.get("properties")) if node.get("properties") else {}}


def _events(model):
    result = defaultdict(list)
    table = model.find("edit", "animEvents", "animEventMap")
    for clip in table.children if table else ():
        path = unquote(clip.key)
        for row in clip.get("eventMap").children:
            handle = unquote(row.scalar("eventHandle", default="")) or ""
            if not (handle.startswith(("ae_sound", "ae_gore", "ae_startFX", "ae_stopFX", "ae_playAI", "ae_logicEvent"))
                    or handle == "ae_notifyLogic" or any(word in handle.casefold() for word in ("attach", "model", "meshkit", "slot", "particle"))):
                continue
            flags = unquote(row.scalar("details", "flags", default="")).split()
            args = [value(arg) for arg in items(row.get("args"))]
            event = {"id": unquote(row.key), "handle": handle, "frame": float(row.scalar("details", "frameNum", default="0")),
                     "row": int(row.scalar("details", "row", default="0")), "arguments": args,
                     "enabled": "ANIM_EVENT_FLAG_DISABLED" not in flags}
            if ref := row.find("details", "logicEventProperties"):
                event["logic"] = _event_ref(ref)
            elif handle == "ae_notifyLogic":
                library, ident = fxdispatch.NOTIFY
                event["logic"] = {"library": library, "id": ident, "name": handle,
                                  "properties": {"notification": args[0].get("str", "") if args else ""}}
            result[path].append(event)
    return dict(result)


def read_presentation(catalog, actor_name):
    chain, model_name, _, _ = actor_inheritance(catalog, actor_name)
    actor = actor_edit(catalog, chain)
    model = parse(model_binding(catalog, model_name)[0].decode("utf-8-sig"))
    events = _events(model)
    slots = _attachment_slots(model, catalog)
    gore, wounds = _wounds(catalog, actor)
    graphs, sources, conditions = {}, [], {}
    for i, row in enumerate(items(actor.get("logicFXList"))):
        name = unquote(row.scalar("decl", default="")) if row else ""
        if not name:
            continue
        enabled = row.scalar("enabled", default="true") == "true"
        sources.append({"slot": i, "name": name, "enabled": enabled, "settings": value(row)})
        if enabled:
            graphs[name] = logicfx.listener(catalog, name)
    for direction in ("start", "stop"):
        decl = unquote(actor.scalar(direction + "FXConditionLogicEvents", default=""))
        if not decl:
            continue
        table = edit(catalog, "fxconditionlogicevents", decl).get("conditions")
        conditions[direction] = {unquote(r.key): [_event_ref(item) for item in items(r)] for r in table.children}
    event_keys = set()
    inputs = {}
    dispatches = []
    for clip in events.values():
        for event in clip:
            if not event["enabled"]:
                continue
            refs = [event["logic"]] if "logic" in event else []
            if event["handle"].startswith(("ae_startFX", "ae_stopFX")) and event["arguments"]:
                cond = event["arguments"][0].get("fxCondition_t")
                mode = "start" if event["handle"].startswith("ae_start") else "stop"
                refs.extend(conditions.get(mode, {}).get(cond, ()))
            event_keys.update((r["library"], r["id"], r["name"]) for r in refs)
            keys = []
            for ref in refs:
                key = json.dumps(ref, sort_keys=True)
                inputs[key] = ref
                keys.append(key)
            if keys:
                dispatches.append((event, keys))
    libraries = {lib: logicfx.library(catalog, lib) for lib in {lib for lib, ident, _ in event_keys
                                                                if (lib, ident) != fxdispatch.NOTIFY}}
    listeners = {}
    for lib, event_id, label in sorted(event_keys):
        if (lib, event_id) != fxdispatch.NOTIFY and libraries[lib].get(event_id) != label:
            raise ValueError(f"{lib}:{label} does not match its compiled event identity")
        key = lib, event_id
        listeners[f"{lib}:{label}"] = {n: g.reaches(key) for n, g in graphs.items() if key in g.events}
    refs = {n: sorted(g.source_assets) for n, g in graphs.items()}
    graph_settings = {r["name"]: r["settings"].get(r["name"].replace("/", "_"), {}) for r in sources if r["enabled"]}
    inventory = {}
    actions = fxdispatch.bindings(catalog, graphs, inputs, settings=graph_settings, wounds=wounds, inventory=inventory)
    for row, keys in dispatches:
        row["receivers"] = [item for key in keys for item in inventory[key]]
        if resolved := [a for key in keys for a in actions.get(key, ((), ()))[0]]:
            row["particles"] = resolved
        if branches := [a for key in keys for a in actions.get(key, ((), ()))[1]]:
            row["particle_flows"] = branches
    particles = {path for row in refs.values() for kind, path in row if kind == "particle"}
    for row in sources:
        if row["enabled"]:
            particles.update(path for _, path in leaves(actor.get("logicFXList").get(f"item[{row['slot']}]"))
                             if "/" in path and catalog.find("particle", path))
    particle_rows = {}
    for path in sorted(particles):
        decl = edit(catalog, "particle", path)
        stages = items(decl.get("stages"))
        particle_rows[path] = {"instances": [value(i) for i in items(decl.get("instances"))],
                               "stages": [{"fields": [k.key for k in stage.children],
                                           "material": stage_material(stage)}
                                          for stage in stages]}
    sounds = {"/".join(p): s for p, s in leaves(actor) if s.startswith(("play_", "stop_"))}
    death_sounds = [value(row) for row in items(actor.find("aiEditable", "death", "deathSounds")) if row]
    return Presentation(actor_name, model_name, slots, events, sounds, death_sounds, sources, conditions, listeners, particle_rows,
                        gore, wounds, _kits(model), refs, read_gibs(catalog, wounds), wound_fragments(catalog, wounds))


def apply_audio(actor_tree, tile_tree, audio, *, stock_actor=None):
    """Install checked sound references into a native actor and its SnapMap editor row."""
    target = actor_tree.get("edit")
    has_footsteps = False
    for key, cue in audio.actor_fields.items():
        if key not in ("actorConstants/actorSounds/sndFootsteps", "aiEditable/ambient/sndAmbient",
                       "aiEditable/ambient/sndAmbientEnd"):
            continue
        if key == "actorConstants/actorSounds/sndFootsteps" and cue.rsplit("/", 1)[-1] in PLACEHOLDER_FOOTSTEPS:
            continue
        *keys, field = key.split("/")
        row = target
        for k in keys:
            row = row.ensure(k)
        row.set(field, json.dumps(cue))
        if key == "actorConstants/actorSounds/sndFootsteps":
            has_footsteps = True
    if not has_footsteps and stock_actor is not None:
        fallback = stock_actor.scalar("edit", "actorConstants", "actorSounds", "sndFootsteps")
        if fallback and fallback != "NULL":
            target.ensure("actorConstants").ensure("actorSounds").set("sndFootsteps", fallback)
    if audio.death_sounds:
        row = target.ensure("aiEditable").ensure("death").ensure("deathSounds")
        row.children.clear()
        row.set("num", str(len(audio.death_sounds)))
        for i, fields in enumerate(audio.death_sounds):
            item = row.ensure(f"item[{i}]")
            for field, ref in fields.items():
                item.set(field, json.dumps(ref))
    events = tile_tree.get("edit").ensure("eventInfo")
    for key, cue in audio.editor.items():
        events.ensure(key).set("sound", json.dumps(cue))


@dataclass
class Output:
    receipt: dict
    commands: dict
    gore_graph: str | None
    figure: str | None
    gore_expected: dict
    actor_fx: str | None
    effect_cues: dict


def write_presentation(catalog, p, folder, salt, model, skeleton, surfaces, audio, *, lifecycle=None, wound_damage=None, model_scale=1.0, stock=None):
    mats = body_materials(surfaces.tiles, salt)
    gibs, figure = write_figures(catalog, p, folder, salt, mats, model, skeleton, model_scale=model_scale)
    sockets = tags(model)
    fragments = WoundFragments(p.fragments, folder, salt, sockets, skeleton, surfaces.tiles, audio.receipt["events"])
    graph, wounds = write_wounds(catalog, p, folder, model, skeleton, surfaces, audio, gibs, fragments, wound_damage, model_scale=model_scale)
    actor_fx, commands, actor_effects, cues = actor_presentation(catalog, folder, p, sockets, lifecycle=lifecycle)
    if stock is not None:
        actor_fx = actor_fx or "effects/presentation/actor"
        inject_burnaway(folder, actor_fx, stock)
    for name in lifecycle or {}:
        if cue := commands.pop(("", name), None):
            reference = unquote(cue[1][0][1]).removeprefix("darkages:effect:")
            cues[name] = cues[reference]
    for clip, rows in p.events.items():
        for row in rows:
            if not row["enabled"] or row["handle"] != "ae_goreEnableByName":
                continue
            name = row["arguments"][0].get("str") if row["arguments"] else None
            if wounded := wounds.get(name):
                if wounded.get("status") == "wound-geometry" and wounded.get("target"):
                    commands[clip, row["id"]] = (row["handle"], [("string", json.dumps(name))])
    dispatch = []
    for clip, rows in p.events.items():
        for row in rows:
            if not row["enabled"] or not (row["handle"].startswith(("ae_startFX", "ae_stopFX")) or "logic" in row):
                continue
            event = {"clip": clip, "event_id": row["id"], "frame": row["frame"], "handle": row["handle"],
                     "receivers": row.get("receivers", [])}
            if row.get("logic"):
                event["logic"] = row["logic"]
            elif row["arguments"]:
                event["condition"] = row["arguments"][0].get("fxCondition_t")
            if target := commands.get((clip, row["id"])):
                event["command"] = target
            dispatch.append(event)
    return Output({"gore_graph": graph, "wounds": wounds, "gib_entities": gibs, "actor_ragdoll": figure,
                   "source_slots": p.slots, "breakable_models": list(fragments.receipt.values()),
                   "gore_draws": len(surfaces) - len(surfaces.default_draws), "native_draws": len(surfaces),
                   "source_logic_fx": p.effects, "logic_event_reachability": p.listeners, "logic_event_dispatch": dispatch,
                   "source_particle_assets": p.particles, "actor_fx": [r for r in actor_effects if "stages" in r],
                   "logic_fx_constraints": [r for r in actor_effects if "stages" not in r]}, commands, graph,
                  figure["target"] if figure else None, gore_expected(p, salt, skeleton, surfaces, wounds), actor_fx, cues)
