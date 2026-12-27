"""Cook every mounted participant of a Dark Ages execution cast for the native sync player."""

from collections import defaultdict
from functools import lru_cache
from hashlib import sha256
import math
from pathlib import PurePosixPath

from mounts.sdk.core.decl.decltext import Node, parse, unquote, write as write_decl
from mounts.doom_dark_ages.darkages import animation, rig, sync_player, sync_visibility
from mounts.doom_dark_ages.darkages.effects import md6_props
from mounts.doom_dark_ages.darkages.extract import model_binding
from mounts.doom_dark_ages.darkages.read.animation import read_animation
from mounts.doom_dark_ages.darkages.read.presentation import edit
from mounts.doom_dark_ages.darkages.read.skeleton import parse_skeleton
from mounts.sdk.doom2016.anim import anim_tracks, vocab
from mounts.sdk.doom2016.anim.decltree import block, leaf, q, write
from mounts.sdk.doom2016.anim.editor import md6def_tail
from mounts.sdk.doom2016.decls.build import block as decl_block, kv
from mounts.sdk.doom2016.decls.tables import table_text
from mounts.sdk.doom2016.model import skeleton_edit
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.local_paths import resolve_local_path


CONDUCTOR_RIG = "md6/objects/syncentities/syncentity11/assets/mesh/syncentity11.md6skl"
PLAYER_EVENTS = "meshes/sync/player_events.md6"
OBSERVER_MODEL = "zion/characters/humans/mp_male/mp_uac_striker.md6"
OBSERVER_RIG = "md6/characters/humans/mp_male/assets/mesh/mp_uac_striker.md6skl"


def _source_events(model, clip):
    source = model.find("edit", "animEvents", "animEventMap", q(clip), "eventMap")
    rows = []
    for event in source.children if source else ():
        if not event.is_block:
            continue
        rows.append({"event": unquote(event.scalar("eventHandle")), "frame": float(event.scalar("details","frameNum",default="0")),
                     "row": int(event.scalar("details","row",default="0")), "args": animation._arguments(event),
                     "event_id": unquote(event.scalar("details","eventId",default='""')),
                     "enabled": "ANIM_EVENT_FLAG_DISABLED" not in (event.scalar("details","flags",default=""))
                                and not int(event.scalar("details","requiredConditions","num",default="0"))})
    return sorted(rows, key=lambda r: (r["frame"],r["row"]))


def sound_events(catalog, executions):
    models, seen, rows = {}, set(), []
    for ex in executions:
        for cast in ex["casts"]:
            for track in cast["tracks"]:
                model, clip = track["model"], track["clip"]
                if (model, clip) in seen or track.get("stand_in_hold"):
                    continue
                seen.add((model,clip))
                if model not in models:
                    models[model] = parse(model_binding(catalog, model)[0].decode("utf-8-sig"))
                for ev in _source_events(models[model], clip):
                    if ev["enabled"] and ev["event"].startswith("ae_sound"):
                        for kind, val in ev["args"]:
                            if kind == "soundevent":
                                rows.append({k:ev[k] for k in ("frame","event_id","event")} |
                                            {"source":unquote(val), "model":model, "clip":clip, "role":track["role"]})
    return rows


def helper_stem(model):
    return "sync/" + PurePosixPath(model).name + "_" + sha256(model.encode()).hexdigest()[:8]


def _helper_entity(track, models, stem=None):
    model = track["model"]
    copy = track.get("participant", {}).get("copyTargetGore") == "true" and models[model].get("separate_copy_entity")
    return "entities/" + (stem or helper_stem(model)) + ("_copy" if copy else "")


def _write(folder, name, data):
    dest = folder / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        dest.write_bytes(data)
    else:
        dest.write_text(data, encoding="utf-8")


def _rumble(catalog, folder, names):
    motor_fields = ("rumbleLow", "rumbleHigh")
    assets = {n:edit(catalog,"rumble",n) for n in sorted(names)}
    curves = {unquote(v) for d in assets.values() for k in motor_fields if (v := d.scalar(k))}
    mounted = catalog.group_assets("core","table",curves)
    refs = {}
    for n in sorted(curves):
        path = "decls/table/sync/"+sha256(n.encode()).hexdigest()[:16]
        curve = catalog.find("table",n) or mounted.get(n)
        if not curve:
            raise ValueError(f"The source controller rumble needs a missing motor curve {n}")
        _write(folder,path+".decl",table_text(catalog.body(curve).decode("utf-8-sig")))
        refs[n] = path
    result = {}
    for n,d in assets.items():
        for key in motor_fields:
            if v := d.scalar(key):
                d.set(key,q(refs[unquote(v)]))
        path = "decls/rumble/sync/"+sha256(n.encode()).hexdigest()[:16]
        d.key = "edit"
        _write(folder,path+".decl",write_decl(Node("",children=[d])))
        result[n] = path
    return result


def _event_rows(source, target, frames, sound_refs, rumble_refs, commands=None):
    result = block("anim", q(target))
    extra_row = 1 + max((r["row"] for r in source), default=-1)
    for row in source:
        if not row["enabled"]:
            continue
        name, args = row["event"], row["args"]
        emitted = None
        if commands and row["event_id"] in commands:
            override = commands[row["event_id"]]
            emitted = [override] if override and isinstance(override[0], str) else override
        elif name == "ae_attachCameraWithShake":
            name, args = "ae_attachCamera", [("string",q("camera")), *args[2:]]
        elif name == "ae_finalAttackerPosition":
            args = [("string", args[0][1])]
        elif name == "ae_setControllerRumble":
            args = [("rumble", q(rumble_refs[unquote(args[0][1])]))]
        elif name.startswith("ae_sound"):
            if len(args) != 1 or args[0][0] != "soundevent" or unquote(args[0][1]) not in sound_refs:
                continue
            args = [("sound", q(sound_refs[unquote(args[0][1])]))]
        elif name not in ("ae_releasePlayerFromSync", "ae_setViewAnglesFromCamera", "ae_detachCamera", "ae_syncEnd",
                          "ae_hideRenderModel", "ae_showRenderModel"):
            continue
        if emitted is None:
            emitted = [(name, args)]
        f = min(frames-2,max(0,math.floor(row["frame"]+.5)))
        for i,(name,args) in enumerate(emitted):
            fmt = vocab.formats().get(name, "")
            if len(fmt) != len(args)+1 or not all(vocab.token_accepts(k, code) and (not vocab.is_enum_token(k)
                        or vocab.enum_value_known(unquote(v), k)) for (k,v),code in zip(args,fmt[1:])):
                raise ValueError(f"The DOOM 2016 frame command cannot accept {name} {args}")
            lane = row["row"] if i == 0 else extra_row
            if i:
                extra_row += 1
            event = block("event",q(name),children=[leaf("frame",f),leaf("row",lane),leaf("locked",0)])
            event.children.extend(leaf(k,unquote(v) if vocab.is_enum_token(k) else v) for k,v in args)
            result.children.append(event)
        if emitted:
            row.update(target_event=emitted[0][0], target_frame=f)
            if len(emitted)>1:
                row["target_events"] = [command for command,_ in emitted]
    return result


def _model_decl(init, events, aliases, props="", kits=""):
    return ("{\n\tinit {\n\t\t" + init + "\n\t}\n\tuserProps {\n\t}\n\tjointGroups {\n\t}\n"
            + write(events,1) + write(aliases,1) + md6def_tail(props=props,kits=kits) + "}\n")


def helper_tracks(casts):
    entities, clips, copy_models = {}, defaultdict(set), set()
    for cast in casts:
        for track in cast["tracks"]:
            if track["role"] != "HELPER" or track.get("stand_in_hold"):
                continue
            model = track["model"]
            if entities.setdefault(model, track["entity"]) != track["entity"]:
                raise ValueError(f"Different helper classes share {model} in the same cast")
            clips[model].add(track["clip"])
            if track.get("participant", {}).get("copyTargetGore") == "true":
                copy_models.add(model)
    return entities, clips, copy_models


def write_sync_assets(catalog, folder, *, executions, salt, sound_refs=None, helper_models=None, material_refs=None,
                      wound_transfer=None):
    """Update the original cast tracks with their target refs, including a silent observer performance."""
    stock = StockIndex(resolve_local_path("DOOM_INSTALL"))
    sound_refs = sound_refs or {}
    casts = [c for ex in executions for c in ex["casts"]]
    tracks = [t for c in casts for t in c["tracks"] if not t.get("stand_in_hold")]
    supplemental = catalog.level_assets("anim",{t["clip"] for t in tracks if not catalog.find("anim",t["clip"])})
    models = {n:parse(model_binding(catalog,n)[0].decode("utf-8-sig")) for n in {t["model"] for t in tracks}}
    by_clip = {(t["model"],t["clip"]):_source_events(models[t["model"]],t["clip"]) for t in tracks}
    @lru_cache(maxsize=None)
    def rate(clip):
        return read_animation(catalog,catalog.find("anim",clip) or supplemental[clip.casefold()]).rate
    switches = sync_visibility.cast_switches(catalog, executions, by_clip, rate)
    rumble_refs = _rumble(catalog,folder,{unquote(r["args"][0][1]) for rows in by_clip.values() for r in rows
                                        if r["enabled"] and r["event"]=="ae_setControllerRumble"})
    events, aliases = defaultdict(lambda:block("events")), defaultdict(lambda:block("aliases"))
    info = {}
    if helper_models is None:
        from mounts.doom_dark_ages.darkages.sync_models import write_helper_models
        helper_entities, clips, copy_models = helper_tracks(casts)
        helper_models = write_helper_models(catalog,folder,salt,set(helper_entities),material_refs=material_refs,
                                            helper_entities=helper_entities,helper_tracks=clips,switches=switches,
                                            copy_models=copy_models, wound_transfer=wound_transfer)
        for t in tracks:
            if (t["role"] == "HELPER" and helper_models[t["model"]].get("copied_wounds")
                    and t.get("participant", {}).get("copyTargetGore") != "true"):
                helper_models[t["model"]]["separate_copy_entity"] = True

    @lru_cache(maxsize=None)
    def skeleton(path):
        return parse_skeleton(catalog.body(catalog.find("skeleton",path)))

    for cast in casts:
        for t in cast["tracks"]:
            role, model, source = t["role"], t["model"], t["clip"]
            if role == "TARGET":
                t["target_model"] = "meshes/body.md6"
                continue
            key = (model,source)
            if key in info:
                t.update(info[key])
                if role == "HELPER":
                    t["target_entity"] = _helper_entity(t, helper_models)
                    t["render_parts"] = [{**part, "target_entity": _helper_entity(t, helper_models, part["stem"])}
                                         for part in t.get("render_parts", ())]
                continue
            asset = catalog.find("anim",source) or supplemental[source.lower()]
            src = read_animation(catalog,asset)
            sk = skeleton(src.skeleton)
            rows = by_clip[key]
            out = "animations/sync/" + sha256(source.encode()).hexdigest()[:16]
            clip = out + ".md6anim"
            record = {"duration_frames":src.frames, "frames_per_second":src.rate, "target_clip":clip, "source_events":rows}
            if role == "INSTIGATOR":
                data = animation.cook_animation(catalog,source,src.skeleton,rig.skeleton_crc(sk),asset=asset)
                camera = next(r for r in rows if r["enabled"] and r["event"]=="ae_attachCameraWithShake")
                camera_joint, shake = [unquote(v) for _,v in camera["args"][:2]]
                if sk.joint_names[sk.parents[sk.joint_names.index(shake)]] != camera_joint:
                    raise ValueError("The requested camera shake is not a child of the camera")
                observer, obs = sync_player.carry(data,sk,stock.read(OBSERVER_RIG),skeleton_name=OBSERVER_RIG)
                _write(folder,out+"_observer.bmd6anim",observer)
                record["observer"] = {"target_model":OBSERVER_MODEL,"target_clip":out+"_observer.md6anim","retarget":obs}
                data, record["retarget"] = sync_player.carry(data,sk,stock.read(sync_player.PLAYER_SKELETON),camera_joint=shake)
                model_ref = "player/tp_body.md6"
                event_ref = PLAYER_EVENTS
            elif role == "CONDUCTOR":
                dest = stock.read(CONDUCTOR_RIG)
                if tuple(skeleton_edit.joint_table(dest)) != tuple(zip(sk.joint_names,sk.parents)):
                    raise ValueError("Source conductor does not match the stock sync attachment table")
                data = animation.cook_animation(catalog,source,CONDUCTOR_RIG,skeleton_edit._parse(dest)["crc"],asset=asset)
                model_ref = event_ref = "meshes/sync/conductor.md6"
                cast["duration_frames"] = src.frames
                cast["host_kill_frame"] = next(round(r["frame"]) for r in rows if r["enabled"] and r["event"]=="ae_gloryKillDamage")
                cast["host_hide_frame"] = next((round(r["frame"]) for r in rows if r["enabled"] and
                                                r["event"]=="ae_hideParticipant_ByIndex" and r["args"]==[("int","1")]), None)
            elif role == "HELPER":
                if any(r["enabled"] and "meshkit" in r["event"].lower() for r in rows):
                    raise ValueError(f"Execution helper {model} changes its selected mesh kit in {source}")
                stem = helper_stem(model)
                palettes = helper_models[model].get("render_parts", ())
                def cook(part):
                    target = part["stem"] if part else stem
                    projection = None
                    if part:
                        projection = ({source: i for i, source in enumerate(part["joints"])},
                                      {i:i for i in range(len(sk.channel_names))})
                    return animation.cook_animation(catalog, source, f"md6/mods/{salt}/{target}.md6skl",
                        part["skeleton_crc"] if part else rig.skeleton_crc(sk), asset=asset,
                        expected_skeleton=src.skeleton, joint_projection=projection)
                data = cook(palettes[0] if palettes else None)
                for i, part in enumerate(palettes[1:], 1):
                    target = part["stem"]
                    part_model = "meshes/" + target + ".md6"
                    part_clip = f"{out}_part{i}.md6anim"
                    _write(folder, f"{out}_part{i}.bmd6anim", cook(part))
                    aliases[part_model].children.append(block("alias", children=[
                        leaf("name",q(part_clip)), leaf("anim",q(part_clip))]))
                    visible = [dict(r) for r in rows if r["event"] in
                               ("ae_goreEnableByName", "ae_hideRenderModel", "ae_showRenderModel")]
                    table = _event_rows(visible, part_clip, src.frames, {}, {}, part.get("event_commands"))
                    sync_visibility.add_events(table,source,src.frames,part.get("mesh_visibility"))
                    events[part_model].children.append(table)
                    record.setdefault("render_parts", []).append({"stem": target, "target_model":part_model,
                        "target_clip":part_clip, "target_entity":_helper_entity(t, helper_models, target)})
                model_ref = event_ref = "meshes/" + stem + ".md6"
                record["target_entity"] = _helper_entity(t, helper_models)
            else:
                raise ValueError(f"Unknown source execution role {role}")
            record["target_model"] = model_ref
            _write(folder,out+".bmd6anim",data)
            alias = block("alias", children=[leaf("name",q(clip)),leaf("anim",q(clip))])
            aliases[event_ref].children.append(alias)
            commands = helper_models[model].get("event_commands") if role=="HELPER" else None
            table = _event_rows(rows,clip,src.frames,sound_refs,rumble_refs,commands)
            if role=="HELPER":
                sync_visibility.add_events(table,source,src.frames,helper_models[model].get("mesh_visibility"))
            events[event_ref].children.append(table)
            info[key] = record
            t.update(record)
        if not any(t["role"]=="TARGET" for t in cast["tracks"]):
            conductor = next(t for t in cast["tracks"] if t["role"]=="CONDUCTOR")
            name = conductor["target_clip"].removesuffix(".md6anim")
            body = (folder / (name + ".bmd6anim")).read_bytes()
            actor = (folder/"meshes/body.bmd6skl").read_bytes()
            trackless = anim_tracks.retarget(body, {}, f"md6/mods/{salt}/body.md6skl".encode(),skeleton_edit._parse(actor)["crc"])
            _write(folder,name+"_hold.bmd6anim",trackless)
            cast["tracks"].append({"role":"TARGET", "stand_in_hold":True, "model":None,"clip":None,
                "anim_set":"", "attach_joint":"attach01","duration_frames":cast["duration_frames"], "wrap":conductor["wrap"],
                "target_model":"meshes/body.md6","target_clip":name+"_hold.md6anim"})
            for i, model in enumerate(cast.get("actor_render_models", ()), 1):
                stem = model.removeprefix("meshes/").removesuffix(".md6")
                rig_file = (folder / model).with_suffix(".bmd6skl")
                crc = skeleton_edit._parse(rig_file.read_bytes())["crc"]
                blank = anim_tracks.retarget(body, {}, f"md6/mods/{salt}/{stem}.md6skl".encode(), crc)
                path = f"{name}_hold_part{i}"
                _write(folder, path + ".bmd6anim", blank)
                cast["tracks"][-1].setdefault("visual_roles", []).append({"model":model, "clip":path+".md6anim"})
            if cast["host_hide_frame"] is None:
                cast["host_hide_frame"] = 0
    for m, table in events.items():
        props, kits = "", ""
        if m == PLAYER_EVENTS:
            init = 'inherit "player/mp/tp_body_mp.md6"'
        elif m == "meshes/sync/conductor.md6":
            init = f'mesh "{CONDUCTOR_RIG.removesuffix(".md6skl")}.md6mesh"'
        else:
            stem = m.removeprefix("meshes/").removesuffix(".md6")
            model, part = next((name, part) for name, info in helper_models.items()
                               for part in (info.get("render_parts") or [info]) if part.get("stem", helper_stem(name)) == stem)
            if helper_models[model].get("separate_copy_entity"):
                part["separate_copy_entity"] = True
            init = f'mesh "meshes/{stem}.md6mesh"'
            props = md6_props(models[model]) if stem == helper_stem(model) else ""
            kits = part.get("kits","")
            header = kv("class",q(part["entity_class"])) if part.get("entity_class") else kv("inherit",q("func/animated"))
            settings = decl_block("edit",decl_block("renderModelInfo",kv("model",q(m))))
            hidden = part.get("mesh_visibility",{}).get("initially_hidden")
            if hidden:
                field = settings.get("renderModelInfo").ensure("showHideMeshInfo").ensure("meshesToHide")
                field.set("num",str(len(hidden)))
                for i,name in enumerate(hidden):
                    field.set(f"item[{i}]",q(name))
            for field, value in part.get("entity_values",{}).items():
                settings.children.append(kv(field,q(value)))
            for field, values in part.get("entity_fields",{}).items():
                settings.children.append(decl_block(field,*(kv(k, str(v) if isinstance(v, (int, float)) else q(v)) for k,v in values.items())))
            if part.get("entity_class", "idAnimated") == "idAnimated" and settings.scalar("fxDecl"):
                settings.ensure("flags").set("forceFXThink", "true")
            if part.get("entity_class") == "idGoreEntity":
                if fx_ref := unquote(settings.scalar("fxDecl") or ""):
                    from mounts.doom_dark_ages.darkages.effects import inject_burnaway
                    inject_burnaway(folder, fx_ref, stock)
            _write(folder,"entities/"+stem+".decl",write_decl(decl_block("",header,settings)))
            if part.get("copied_wounds") or part.get("constraint_groups"):
                from mounts.doom_dark_ages.darkages.sync_wounds import write_copy
                write_copy(folder, stem, write_decl(decl_block("",header,settings)), part, scope=salt.partition("/")[2])
            if pose := part.get("ragdoll_pose"):
                from mounts.doom_dark_ages.darkages.gibs import bind_gravity
                scope = salt.partition("/")[2]
                definitions = [stem, stem + "_copy"] if part.get("separate_copy_entity") else [stem]
                bind_gravity(folder, scope + "/" if scope else "", definitions, part["ragdoll"]["gravity_factor"])
                aliases[m].children.append(block("alias",children=[leaf("name",q("misc/af_pose")),block("flags"),
                                                                  leaf("anim",q(pose))]))
        _write(folder,m+".decl",_model_decl(init,table,aliases[m],props,kits))
    for model, info in helper_models.items():
        if program := info.get("simulated_pose"):
            from mounts.doom_dark_ages.darkages.pose_assets import write_cast_binding
            scope = salt.partition("/")[2]
            prefix = scope + "/" if scope else ""
            defs = [[prefix + p["stem"]] for p in info["render_parts"]]
            if info.get("separate_copy_entity"):
                for names in defs:
                    names.append(names[0] + "_copy")
            write_cast_binding(folder, program, helper_stem(model), defs)
    return {"animation_events":PLAYER_EVENTS, "helper_models":helper_models, "rumble_refs":rumble_refs, "cast_count":len(casts)}
