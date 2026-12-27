"""Cook Dark Ages motions, their frame commands and the selected native animation nodes."""

import json
import math
from pathlib import PurePosixPath
import re
import struct

import numpy as np

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_dark_ages.darkages.extract import model_binding
from mounts.doom_dark_ages.darkages.read.animation import read_animation
from mounts.doom_dark_ages.darkages.read.skeleton import parse_skeleton
from mounts.doom_dark_ages.darkages.read.presentation import value as source_value
from mounts.sdk.doom2016.anim import vocab
from mounts.sdk.doom2016.anim.anim_r1 import encode_r1_to_2016, parse_container
from mounts.sdk.doom2016.anim.editor import editor_animweb, md6def_tail
from mounts.sdk.doom2016.anim.decltree import block, leaf, parse_text, q, unq, write
from mounts.sdk.doom2016.anim.web import declare_tag_scalars
from mounts.sdk.doom2016.units import UNITS_PER_METRE, metres_to_units
from mounts.doom_dark_ages.darkages.effects import md6_props, tags
from mounts.doom_dark_ages.darkages import render_parts, rig


def _asset(catalog, kind, path):
    asset = catalog.find(kind, path)
    if asset is None:
        raise ValueError(f"Missing Dark Ages {kind} {path}")
    return asset


def model_event_clips(model):
    events = model.find("edit", "animEvents", "animEventMap")
    return {unq(row.key) for row in events.children if row.get("eventMap")} if events else set()


def source_node_clips(catalog, source_web, nodes):
    """Resolve the selected source nodes through their modelIndex and modelSkinned alias map."""
    doc = parse_text(catalog.body(_asset(catalog, "animWeb", source_web)).decode("utf-8-sig"))
    return _node_clips(catalog, doc, [name.removeprefix(source_web.rstrip("/") + "/") for name in nodes])


def _node_clips(catalog, doc, nodes):
    subwebs = doc.find("subWebs")
    models = doc.find("props").find("modelInfos").children
    aliases = {}
    selected = {}
    for relative in sorted(nodes):
        sub, sep, state = relative.rpartition("/")
        subweb = subwebs.find("subWeb", sub)
        node = subweb.find("node", state) if sep and subweb else None
        trees = node.find("blendTrees").all("tree") if node else []
        if len(trees) == 0 and node and "AW_CF_PASSTHROUGH" in (node.find("props").value("customFlags") or "").split():
            selected[relative] = []
            continue
        if len(trees) != 1:
            raise ValueError(f"Expected one source animation tree on {relative}")
        tree = trees[0]
        items = tree.find("anims").all("alias")
        index = int(tree.value("modelIndex"))
        if not 0 <= index < len(models) or not items:
            raise ValueError(f"Invalid source animation model or aliases on {relative}")
        model = unq(models[index].key)
        if model not in aliases:
            source = parse(model_binding(catalog, model)[0].decode("utf-8-sig"))
            by_path = {}
            for alias in source.find("edit", "aliasMap").children:
                path, name = json.loads(alias.value), json.loads(alias.key)
                by_path.setdefault(path, []).append(name)
                if name != path:
                    by_path[name] = [name]
            aliases[model] = by_path
        resolved = []
        for item in items:
            clip = unq(item.value("name"))
            choices = aliases[model].get(clip, [])
            if len(choices) != 1:
                raise ValueError(f"Expected one mounted model alias for {clip}, found {choices}")
            resolved.append(choices[0])
        selected[relative] = resolved[0] if len(resolved) == 1 else resolved
    return selected


def _destination(name, edge):
    sub = unq(edge.value("toSubWeb") or q(name.rsplit("/", 1)[0]))
    return f"{sub}/{unq(edge.value('toState'))}"


def _edge_destinations(nodes):
    # A blank toState applies to the destination subweb. Stock demon webs use this for transitions.
    return set(nodes) | {name.rpartition("/")[0] + "/" for name in nodes}


def _movement_nodes(catalog, web, movement_graph, selected):
    graph = parse(catalog.body(_asset(catalog, "aiMovementGraph", movement_graph)).decode("utf-8-sig"))
    all_nodes = {f"{s.name}/{n.name}": n for s in web.find("subWebs").all("subWeb") for n in s.all("node")}
    hubs = {name.rsplit("/", 1)[0] for name in selected
            if "AW_CF_IDLE_CYCLE" in (all_nodes[name].find("props").value("customFlags") or "").split()}
    gaits = set()
    for group in graph.find("edit", "subGraphs").children:
        obj = group.get("object")
        if not obj:
            continue
        sub = json.loads(obj.scalar("subwebName", default='""'))
        subwebs = [sub] if sub else sorted(hubs)
        for item in obj.find("nodes").children:
            state = item.scalar("object", "stateName")
            if state and json.loads(state):
                for sub in subwebs:
                    name = f"{sub}/{json.loads(state)}"
                    if name not in all_nodes:
                        raise ValueError(f"Missing movement graph node {name}")
                    gaits.add(name)
    if not gaits:
        raise ValueError(f"No animation states resolved for movement graph {movement_graph}")
    # Start/turn/step transition nodes connect native gait requests to their source clips.
    linked = gaits | set(selected)
    for name, n in all_nodes.items():
        if not any(p.key.endswith("Transition") for p in n.find("props").children):
            continue
        if any(_destination(name, e) in linked for e in n.find("edges").all("edge")) and any(
                _destination(origin, edge) == name for origin in linked for edge in all_nodes[origin].find("edges").all("edge")):
            gaits.add(name)
    return _node_clips(catalog, web, gaits)


def cook_animation(catalog, source_path, target_skeleton_path, compatibility_word, *, asset=None, expected_skeleton=None,
                   inherited_rigs=None, joint_projection=None, model_scale=1.0):
    clip, mapping = _source_motion(catalog, source_path, asset, expected_skeleton, inherited_rigs)
    return _cook_motion(clip, target_skeleton_path, compatibility_word, mapping, joint_projection, model_scale=model_scale)


def motion_asset(catalog, path, supplemental=None):
    source = catalog.find("anim", path)
    if source is None:
        if supplemental is None:
            supplemental = catalog.level_assets("anim", [path])
        source = supplemental.get(path.casefold())
    return source


def _source_motion(catalog, source_path, asset, expected_skeleton, inherited_rigs):
    source = asset or motion_asset(catalog, source_path)
    if source is None:
        raise ValueError(f"Missing Dark Ages anim {source_path}")
    if source.entry.resource_version != 31:
        raise ValueError(f"Unsupported Dark Ages animation version {source.entry.resource_version}")
    clip = read_animation(catalog, source)
    mapping = (inherited_rigs or {}).get(clip.skeleton)
    if expected_skeleton and expected_skeleton != clip.skeleton and mapping is None:
        raise ValueError(f"Clip requires another actor skeleton: {clip.skeleton}")
    skeleton = catalog.body(_asset(catalog, "skeleton", clip.skeleton))
    if len(skeleton) < 52 or struct.unpack_from("<I", skeleton, 24)[0] != clip.skeleton_id:
        raise ValueError(f"Animation was compiled for a different skeleton revision: {source_path}")
    if struct.unpack_from("<f", skeleton, 48)[0] != clip.scale and not _same_bind_units(clip, parse_skeleton(skeleton)):
        raise ValueError(f"Animation translations have unverified units for this skeleton: {source_path}")
    return clip, mapping


def _same_bind_units(clip, skeleton):
    joints = clip.joint_maps[2]
    if not joints or max(joints) >= len(skeleton.parents):
        return False
    stored = np.frombuffer(clip.constants, dtype="<f4", count=3 * len(joints), offset=clip.constant_offsets[2]).reshape(-1, 3)
    bind = np.asarray(skeleton.translations)[list(joints)]
    # Three independent local offsets distinguish the bind scale even if the clip's export scale differs.
    same = np.isclose(stored, bind, atol=1e-6, rtol=1e-6).all(axis=1)
    return bool(same.any() and np.linalg.matrix_rank(bind[same], tol=1e-5) == 3)


def _cook_motion(clip, target_skeleton_path, compatibility_word, mapping=None, joint_projection=None, *, model_scale=1.0):
    if mapping is not None and joint_projection is not None:
        mapping = tuple({j: target[k] for j, k in source.items() if k in target}
                        for source, target in zip(mapping, joint_projection, strict=True))
    elif joint_projection is not None:
        mapping = joint_projection
    if mapping is not None:
        clip = clip.project(*mapping)
    data = {"blob": clip.r1_blob(compatibility_word, "<"), "tb": clip.bounds,
            "nb": clip.local_bounds, "trailing": b"\0\0"}
    return encode_r1_to_2016(data, target_skeleton_path.encode("utf-8"), unit_scale=UNITS_PER_METRE * model_scale)


def _targets(salt, crc, parts):
    if not parts:
        return [("body", f"md6/mods/{salt}/body.md6skl", crc, None)]
    targets = []
    for i, part in enumerate(parts):
        name = render_parts.part_name(i)
        channels = {j: j for j in range(len(part.skeleton.channel_names))}
        targets.append((name, f"md6/mods/{salt}/{name}.md6skl", rig.skeleton_crc(part.skeleton), (part.joint_map, channels)))
    return targets


def _write_motion(mod_dir, alias, motion, mapping, targets, roles, *, model_scale=1.0):
    cooked = [(name, _cook_motion(motion, skeleton, crc, mapping, projection, model_scale=model_scale))
              for name, skeleton, crc, projection in targets]
    primary = f"animations/{alias}.md6anim"
    for i, (name, data) in enumerate(cooked):
        target = f"animations/{name}/{alias}.md6anim" if i else primary
        path = (mod_dir / target).with_suffix(".bmd6anim")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if i:
            roles[i - 1][primary] = target
    return primary, cooked[0][1]


def inherited_joint_map(parent, child):
    """An inherited clip can keep its keys when its joints have the same local bind pose."""
    target = {name: i for i, name in enumerate(child.joint_names)}
    joints = {}
    for i, name in enumerate(parent.joint_names):
        j = target.get(name)
        if (j is None or child.parents[j] != joints.get(parent.parents[i], -1) or parent.rotations[i] != child.rotations[j]
                or parent.translations[i] != child.translations[j] or parent.scales[i] != child.scales[j]):
            raise ValueError(f"Inherited animation joint {name} requires retargeting to a different bind pose")
        joints[i] = j
    channels = {name: i for i, name in enumerate(child.channel_names)}
    if any(name not in channels for name in parent.channel_names):
        raise ValueError("Inherited animation needs user channels missing from the child model")
    return joints, {i: channels[name] for i, name in enumerate(parent.channel_names)}


def _arguments(row):
    args = row.get("args")
    if not args:
        return []
    items = []
    for i in range(int(args.scalar("num"))):
        item = args.get(f"item[{i}]").children[0]
        if item.key == "decl":
            item = item.children[0]
        if item.key == "vec3" and item.is_block:
            value = "( " + " ".join(item.scalar(k, default="0") for k in "xyz") + " )"
        elif item.is_block:
            raise ValueError(f"Unrecognized nested animation argument {item.key}")
        else:
            value = item.value
        items.append((item.key, value))
    return items


def _native_args(name, args, damage_refs):
    """Translate only a registered game event with a matching target argument contract."""
    fmt = vocab.formats().get(name)
    if not fmt or not fmt.startswith("4") or len(fmt) - 1 != len(args):
        return None
    out = []
    for (kind, raw), spec in zip(args, fmt[1:]):
        if kind == "damage" and unq(raw) in damage_refs and spec == "d":
            out.append((kind, q(damage_refs[unq(raw)])))
            continue
        kind = {"str": "string"}.get(kind, kind)
        if not vocab.token_accepts(kind, spec) or vocab.is_decl_token(kind):
            return None
        if vocab.is_enum_token(kind):
            enum_val = unq(raw).strip()
            if not enum_val:
                if kind == "aiCollisionFlags_t":
                    enum_val = "AICF_NONE"
                else:
                    return None
            if not vocab.enum_value_known(enum_val, kind):
                return None
            raw = enum_val
        elif kind == "bool":
            raw = str(int(json.loads(raw)))
        elif kind == "vec3":
            if name not in {"ae_testBounds", "ae_aDC_TranslationMaxCorrectionPerFrame"}:
                return None
            raw = "( " + " ".join(f"{metres_to_units(float(v)):.9g}" for v in raw.strip("() ").split()) + " )"
        elif kind == "float" and name == "ae_testTraceToEnemyWithRadius":
            raw = f"{metres_to_units(float(raw)):.9g}"
        out.append((kind, raw))
    return out


def _presentation_command(commands, source, row):
    token = unq(row.scalar("details", "eventId", default=row.key))
    return commands.get((source, token)) or commands.get(token)


_JOINT_TAG_EVENTS = {"ae_jointKeyframe", "ae_animDeltaCorrectionGoal", "ae_animDeltaCorrectionGoal_new"}


def event_anchors(model, skeleton, model_tags):
    """Give tag-only animation events the first cached pose the source game reads."""
    joints = {n.casefold(): n for n in skeleton.joint_names}
    used = set(joints) | {"head"}
    selected = set()
    events = model.find("edit", "animEvents", "animEventMap")
    for clip in events.children if events else ():
        event_map = clip.get("eventMap")
        for event in event_map.children if event_map else ():
            if not event.is_block or not event.scalar("eventHandle"):
                continue
            if unq(event.scalar("eventHandle")) not in _JOINT_TAG_EVENTS:
                continue
            if "ANIM_EVENT_FLAG_DISABLED" in unq(event.scalar("details", "flags", default='""')).split() or event.scalar(
                    "details", "requiredConditions", "num", default="0") != "0":
                continue
            args = _arguments(event)
            if len(args) >= 2 and args[-2] == ("str", '""') and args[-1][0] == "str" and unq(args[-1][1]) in model_tags:
                selected.add(unq(args[-1][1]))
    names = {}
    for tag in sorted(selected):
        parent, trans, quat = model_tags[tag]
        if parent.casefold() not in joints:
            continue
        if not any(trans) and not any(quat[:3]) and quat[3]:
            names[tag] = joints[parent.casefold()]
            continue
        name = tag
        while name.casefold() in used:
            name = "_" + name
        used.add(name.casefold())
        names[tag] = name
    return names


def _event_joints(model, skeleton):
    from mounts.doom_dark_ages.darkages.reactions import array

    joints = {joint.casefold(): joint for joint in skeleton.joint_names}
    endpoints = dict(joints)
    for tag, (parent, _, _) in tags(model).items():
        if parent.casefold() in joints:
            endpoints.setdefault(tag.casefold(), joints[parent.casefold()])
    anchors = {}
    table = model.find("edit", "jointGroupCollection", "jointGroupsByType", "ptr")
    for col in table.children if table else ():
        for group in array(col):
            if group.scalar("type") not in ('"JOINTGROUP_TRAVERSAL"', '"JOINTGROUP_TARGETING"', '"JOINTGROUP_HITTEST"'):
                continue
            name = unq(group.scalar("groupName")).casefold()
            anchors.setdefault(name, set()).update(unq(j.value).casefold() for j in array(group.get("joints")))
    bounds = dict(joints)
    for name, bones in anchors.items():
        if len(bones) == 1 and (joint := joints.get(next(iter(bones)))):
            bounds.setdefault(name, joint)
    return {"ae_testBounds": (bounds, 2), "ae_launchLoopEnd": (endpoints, 1)}


def _frame_notify(frame, row, message):
    return block("event", q("ae_notify"), children=[
        leaf("frame", frame), leaf("row", row), leaf("locked", 0), leaf("string", q(message))])


def _full_commands(model, source, target, frames, damage_refs, event_mapper, disabled_groups, presentation_commands, event_joints,
                   supplemental_cues=None, tag_anchors=None):
    entries = model.find("edit", "animEvents", "animEventMap", q(source), "eventMap")
    anim = block("anim", q(target))
    ledger = []
    schedule = []
    rows = [r for r in (entries.children if entries else ()) if r.is_block and r.scalar("eventHandle")]
    has_ragdoll_arm = any(unq(row.scalar("eventHandle")) == "ae_startRagdollOnNextDamage"
                         and "ANIM_EVENT_FLAG_DISABLED" not in unq(row.scalar("details", "flags", default='""')).split()
                         and row.scalar("details", "requiredConditions", "num", default="0") == "0" for row in rows)
    for row in rows:
        name = unq(row.scalar("eventHandle"))
        frame = float(row.scalar("details", "frameNum", default="0"))
        args = tuple(_arguments(row))
        flags = unq(row.scalar("details", "flags", default='""')).split()
        conditions = row.find("details", "requiredConditions")
        conditions = [unq(c.value) for c in conditions.children if c.key.startswith("item[")] if conditions else []
        reason = None
        target_name = name
        params = None
        extra_cues = ()
        if "ANIM_EVENT_FLAG_DISABLED" in flags:
            reason = "disabled in source"
        elif conditions:
            reason = "requires source event conditions"
        elif presentation := _presentation_command(presentation_commands, source, row):
            target_name, params = presentation
            if event_mapper and name == "ae_notifyLogic" and (extra := event_mapper(source, name, frame, args)) is not None:
                extra_cues = (extra,) if isinstance(extra, str) else tuple(extra)
        elif event_mapper and (cue := event_mapper(source, name, frame, args)) is not None:
            cues = (cue,) if isinstance(cue, str) else tuple(cue)
            target_name, params = "ae_notify", [("string", q(cues[0]))]
            extra_cues = cues[1:]
        elif name == "ae_enableRagdollSync" and not args:
            target_name, params = "ae_aFBeginSync", []
        elif name == "ae_startRagdollOnNextDamage" and not args:
            target_name, params = "ae_aFBeginSync", []
        elif name in ("ae_makeAttackCheck", "ae_animReleaseWaitHandle"):
            cue = "darkages:attack_check" if name == "ae_makeAttackCheck" else "darkages:release_wait"
            target_name, params = "ae_notify", [("string", q(cue))]
        elif "SphereModelTrace" in name and args and unq(args[0][1]) in disabled_groups:
            reason = "source joint group has incomplete radii"
        elif name == "ae_updateTrajectories":
            reason = "native handler requires a native throw query; the scripted source attack owns the throw"
        elif name.startswith(("ae_throwProjectile", "ae_gore", "ae_startFX", "ae_stopFX", "ae_sound", "ae_playAIVO")):
            reason = "requires matching resource or component binding"
        elif name == "ae_animDeltaCorrectionSetFlags" and len(args) == 2 and args[1][0] == "aiAnimDCFlagOp_t":
            mask = set(unq(args[0][1]).split())
            if unq(args[1][1]) != "DC_FLAGS_OP_TOGGLE":
                reason = "DOOM 2016 only toggles animation correction flags"
            elif not mask:
                reason = "source toggles an empty flag mask"
            elif ("DC_ROTATION_IGNORES_REMAINING_FRAMES" in mask) != ("DC_TRANSLATION_IGNORES_REMAINING_FRAMES" in mask):
                reason = "DOOM 2016 links the rotation and translation remaining-frame flags"
            else:
                params = _native_args(name, args[:1], damage_refs)
        elif name == "ae_animDeltaCorrection" and len(args) == 4 and args[-1][0] == "float":
            # The source applies end scale only when correcting toward a point.
            rotates_only = (args[0][0] == "aiAnimDCIdealPoint_t" and unq(args[0][1]) == "IDEALPOINT_NONE"
                            and args[1][0] == "aiAnimDCIdealDir_t" and unq(args[1][1]) != "IDEALDIR_NONE")
            if float(args[-1][1]) == 1 or rotates_only:
                params = _native_args(name, args[:3], damage_refs)
            else:
                reason = "DOOM 2016 has no translationEndScale argument for this non-default value"
        elif name == "ae_aDC_TranslationMinMaxCorrectionPerFrame" and len(args) == 2 and all(k == "vec3" for k, _ in args):
            minimum, maximum = (tuple(map(float, raw.strip("() ").split())) for _, raw in args)
            if len(maximum) == 3 and maximum[0] >= 0 and maximum[1:] == (0, 0) and minimum == (-maximum[0], 0, 0):
                target_name = "ae_aDC_TranslationMaxCorrectionPerFrame"
                params = _native_args(target_name, args[1:], damage_refs)
            else:
                reason = "DOOM 2016 applies the same forward correction limit in both directions"
        elif name in _JOINT_TAG_EVENTS and len(args) >= 2 and args[-2][0] == args[-1][0] == "str":
            joint, tag = (unq(raw) for _, raw in args[-2:])
            if joint or not tag:
                params = _native_args(name, args[:-1], damage_refs)
            elif resolved := (tag_anchors or {}).get(tag):
                params = _native_args(name, (*args[:-2], ("str", q(resolved))), damage_refs)
            else:
                reason = f"unresolved source animation tag {tag}"
        elif name == "ae_land" and args == (("footStepType_t", '"FOOTSTEP_INVALID"'),):
            params = _native_args(name, args[:-1], damage_refs)
        else:
            params = _native_args(name, args, damage_refs)
        if params is not None and target_name in event_joints:
            bindings, count = event_joints[target_name]
            for i in range(count):
                ref = unq(params[i][1])
                if not (bone := bindings.get(ref.casefold())):
                    reason, params = f"no unique skeleton joint for {ref}", None
                    break
                params[i] = (params[i][0], q(bone))
        destination_frame = min(max(0, frames - 2), max(0, math.floor(frame + .5)))
        record = {"id": unq(row.key), "event": name, "frame": frame, "args": args}
        if conditions:
            record["conditions"] = conditions
        if row.scalar("details", "alwaysExecute") == "true":
            record["always_execute_source"] = True
        if logic := row.find("details", "logicEventProperties"):
            record["logic_properties"] = source_value(logic)
        if params is None:
            record["reason"] = reason or "no matching native signature or resolved arguments"
        else:
            idx = row.scalar("details", "row", default="0")
            key = (destination_frame, frame, int(idx))
            event = block("event", q(target_name), children=[
                leaf("frame", destination_frame), leaf("row", idx), leaf("locked", int("ANIM_EVENT_FLAG_LOCKED" in flags)),
                *(leaf(k, v) for k, v in params)])
            if has_ragdoll_arm and target_name == "ae_startRagdoll":
                schedule.append((key, _frame_notify(destination_frame, idx, "snapmap+:cancel_ragdoll_on_damage")))
            schedule.append((key, event))
            for extra in extra_cues:
                schedule.append((key, _frame_notify(destination_frame, idx, extra)))
            if extra_cues:
                record["extra_notifies"] = list(extra_cues)
            record.update(target=target_name, target_frame=destination_frame, target_args=params)
            if name == "ae_startRagdollOnNextDamage" and target_name == "ae_aFBeginSync":
                schedule.append((key, _frame_notify(destination_frame, idx, "snapmap+:ragdoll_on_damage")))
                record["ragdoll_on_next_damage"] = True
            cue = (supplemental_cues or {}).get((source, frame, name))
            if cue and target_name != "ae_notify":
                schedule.append((key, _frame_notify(destination_frame, idx, cue)))
                record["supplemental_notify"] = cue
        ledger.append(record)
    anim.children = [event for _, event in sorted(schedule, key=lambda entry: entry[0])]
    return anim, ledger


def _commands(model, source, target, damage_refs, notify, locomotion, presentation_commands):
    entries = model.find("edit", "animEvents", "animEventMap", q(source), "eventMap")
    anim = block("anim", q(target))
    groups = set()
    skipped = []
    for row in entries.children if entries else ():
        if not row.is_block or not row.scalar("eventHandle"):
            continue
        name = json.loads(row.scalar("eventHandle"))
        frame = float(row.scalar("details", "frameNum", default="0"))
        if "ANIM_EVENT_FLAG_DISABLED" in unq(row.scalar("details", "flags", default='""')).split():
            skipped.append({"event": name, "frame": frame, "reason": "disabled in source"})
            continue
        if row.scalar("details", "requiredConditions", "num", default="0") != "0":
            skipped.append({"event": name, "frame": frame, "reason": "requires source event conditions"})
            continue
        idx = row.scalar("details", "row", default="0")
        args = _arguments(row)
        commands = []
        if locomotion and "SphereModelTrace" in name:
            skipped.append({"event": name, "frame": frame})
            continue
        presentation = _presentation_command(presentation_commands, source, row)
        if presentation:
            name, commands = presentation
        elif name in ("ae_startSphereModelTrace", "ae_startSphereModelTraceWithAutoStop"):
            keys = [k for k, _ in args]
            if keys not in (["str", "damage"], ["str", "damage", "bool"]):
                raise ValueError(f"Unsupported {name} arguments on {source}")
            group = json.loads(args[0][1])
            groups.add(group)
            damage = json.loads(args[1][1])
            damage_ref = damage_refs[damage] if damage_refs is not None else f"decls/damage/{PurePosixPath(damage).name}"
            commands = [("string", q(group)), ("damage", q(damage_ref))]
            if len(args) == 3:
                commands.append(("bool", str(int(json.loads(args[2][1])))))
        elif name in ("ae_endSphereModelTrace", "ae_leftFoot", "ae_rightFoot", "ae_setDefaultMoveMode"):
            if args:
                raise ValueError(f"Unexpected end trace arguments on {source}")
        elif name == "ae_jointKeyframe" and [k for k, _ in args] == ["jointKeyframeFlags_t", "str", "str"] and args[2][1] == q(""):
            commands = [("jointKeyframeFlags_t", unq(args[0][1])), ("string", args[1][1])]
        elif name == "ae_phaseMarker" and len(args) == 1 and args[0][0] == "animPhaseMarker_t" and unq(args[0][1]) in vocab.enum_names():
            commands = [("animPhaseMarker_t", unq(args[0][1]))]
        elif name in notify:
            commands = [("string", q(notify[name]))]
            name = "ae_notify"
        else:
            skipped.append({"event": name, "frame": frame})
            continue
        if not frame.is_integer() and not locomotion and not presentation:
            raise ValueError(f"The DOOM 2016 frame-command row {name} needs an integral frame, got {frame}")
        event = block("event", q(name))
        event.children = [leaf("frame", str(math.floor(frame + 0.5))), leaf("row", idx), leaf("locked", "0")]
        event.children.extend(leaf(k, v) for k, v in commands)
        anim.children.append(event)
    anim.children.sort(key=lambda row: (int(row.value("frame")), int(row.value("row"))))
    return anim, groups, skipped


def _editor_states(web, idle):
    if web.find("subWebs").find("subWeb", "editor"):
        return
    editor = parse_text(editor_animweb(idle, "meshes/body.md6", resource_prefix=""))
    states = web.find("states")
    for state in editor.find("states").children:
        if not states.find("state", state.name):
            states.children.append(state)
    web.find("subWebs").children.extend(editor.find("subWebs").children)


def _web(web, node_clips, converted, omitted):
    subwebs = web.find("subWebs")
    nodes = {f"{s.name}/{n.name}": n for s in subwebs.all("subWeb") for n in s.all("node")}
    selected = set(node_clips)
    for name, clips in node_clips.items():
        if name not in nodes:
            raise ValueError(f"Missing Dark Ages animation node {name}")
        aliases = [unq(a.value("name")) for t in nodes[name].find("blendTrees").all("tree")
                   for a in t.find("anims").all("alias")]
        if aliases != clips:
            raise ValueError(f"Selected node {name} uses {aliases}, expected {clips}")
    start = nodes.get("code/idle")
    editor_idle = None
    if start:
        tree = start.find("blendTrees").find("tree")
        if tree and tree.find("anims") and tree.find("anims").find("alias"):
            idle = unq(tree.find("anims").find("alias").value("name"))
            if idle in converted:
                editor_idle = converted[idle]
                for name, node in nodes.items():
                    if node.name == "idle":
                        clips = [unq(a.value("name")) for t in node.find("blendTrees").all("tree")
                                 for a in t.find("anims").all("alias")]
                        if clips == [idle]:
                            selected.add(name)

    # Keep a source passthrough only on a return path between selected states.
    bridges = set()
    pending = list(selected)
    while pending:
        name = pending.pop()
        for edge in nodes[name].find("edges").all("edge"):
            dest = _destination(name, edge)
            if dest not in nodes or dest in selected or dest in bridges:
                continue
            flags = (nodes[dest].find("props").value("customFlags") or "").split()
            if "AW_CF_PASSTHROUGH" in flags:
                bridges.add(dest)
                pending.append(dest)
    while True:
        returns = {b for b in bridges if any(_destination(b, e) in selected for e in nodes[b].find("edges").all("edge"))}
        if not returns:
            break
        selected.update(returns)
        bridges -= returns

    destinations = _edge_destinations(selected)
    states = web.find("states")
    names = {s.rsplit("/", 1)[1] for s in selected}
    states.children = [block("state", q(s.name)) for s in states.all("state") if s.name in names]
    props = web.find("props")
    props.children = [c for c in props.children if c.key in vocab.ANIMWEB_PROPS_2016]
    for grid in props.all("gridSize"):
        grid.head[1] = str(int(float(grid.head[1])))
    props.find("modelInfos").children = [leaf(q("meshes/body.md6"), q(""))]
    scalars = set()
    web.find("layers").children = []
    for subweb in subwebs.all("subWeb"):
        keep = [subweb.find("props")]
        for node in subweb.all("node"):
            name = f"{subweb.name}/{node.name}"
            if name not in selected:
                continue
            for tree in node.find("blendTrees").all("tree"):
                expression = unq(tree.value("blendEq"))
                if not re.fullmatch(r"(?:anim0|anim\[\s*#?\w+\s*\]|blendy1\(\s*\w+,\s*anim\[\s*\d+,\s*\d+\s*\]\s*\))", expression):
                    raise ValueError(f"Unsupported animation blend for {name}")
                scalars.update(re.findall(r"\b[A-Za-z_]\w*\b", expression))
                for alias in tree.find("anims").all("alias"):
                    slot = alias.find("name")
                    slot.head[1] = q(converted[unq(slot.head[1])])
            flags = node.find("props").find("customFlags")
            if flags:
                flags.head[1:] = [flag for flag in flags.head[1:] if flag in vocab.AW_CF_2016]
                if "AW_CF_AUTO_SPHERE_MODEL_TRACE" in flags.head and any(
                        "SphereModelTrace" in e["event"] for clip in node_clips.get(name, []) for e in omitted[clip]):
                    flags.head.remove("AW_CF_AUTO_SPHERE_MODEL_TRACE")
            edges = node.find("edges")
            edges.children = [e for e in edges.all("edge") if _destination(name, e) in destinations]
            keep.append(node)
        subweb.children = keep
    subwebs.children = [s for s in subwebs.all("subWeb") if s.all("node")]
    web.find("scalars").children = [s for s in web.find("scalars").children if s.key in scalars]
    if editor_idle:
        _editor_states(web, editor_idle)
    return write(web)


def write_actor_animation(catalog, model_name, node_clips, mod_dir, salt, compatibility_word, *,
                          source_web, mesh="meshes/body.md6mesh", damage_refs=None, movement_graph=None,
                          entrance_node=None, presentation_commands=None, entity_damage=None, parts=(), model_scale=1.0):
    """Emit each selected source alias, its retained web transitions and its native contacts."""
    from mounts.doom_dark_ages.darkages.reactions import joint_groups

    model = parse(model_binding(catalog, model_name)[0].decode("utf-8-sig"))
    alias_map = model.find("edit", "aliasMap")
    if not alias_map:
        raise ValueError(f"No motion aliases on {model_name}")
    notify = {"ae_makeAttackCheck": "darkages:attack_check", "ae_animReleaseWaitHandle": "darkages:release_wait"}
    converted, nodes, groups, omitted = {}, {}, set(), {}
    model_events, aliases = block("events"), block("aliases")
    targets = _targets(salt, compatibility_word, parts)
    roles = [{} for _ in parts[1:]]
    source_doc = parse_text(catalog.body(_asset(catalog, "animWeb", source_web)).decode("utf-8-sig"))
    _resolve_web_aliases(source_doc, {unq(a.key): unq(a.value) for a in alias_map.children})
    movement = _movement_nodes(catalog, source_doc, movement_graph, node_clips) if movement_graph else {}
    if entrance_node:
        movement.update(_node_clips(catalog, source_doc, [entrance_node.removeprefix(source_web + "/")]))
    motions = {}
    for name, choices in {**movement, **node_clips}.items():
        nodes[name] = []
        for alias in [choices] if isinstance(choices, str) else choices:
            ref = alias_map.scalar(q(alias))
            if not ref:
                raise ValueError(f"No source clip for {alias} on {model_name}")
            source = json.loads(ref)
            nodes[name].append(source)
            motions[source] = (alias, motions.get(source, (None, True))[1] and name not in node_clips)
    for source, (alias, locomotion) in motions.items():
        path = PurePosixPath(alias)
        if path.is_absolute() or ".." in path.parts or "\\" in alias or ":" in alias:
            raise ValueError(f"Invalid source motion alias {alias}")
        motion, mapping = _source_motion(catalog, source, None, None, None)
        target, _ = _write_motion(mod_dir, alias, motion, mapping, targets, roles, model_scale=model_scale)
        converted[source] = target
        anim, used, skipped = _commands(model, source, target, damage_refs, notify, locomotion, presentation_commands or {})
        if anim.children:
            model_events.children.append(anim)
        groups.update(used)
        omitted[source] = skipped
        row = block("alias")
        flags = block("flags")
        flags.children.append(leaf("forceLoad"))
        row.children = [leaf("name", q(alias)), flags, leaf("anim", q(target))]
        aliases.children.append(row)
    web = _web(source_doc, nodes, converted, omitted)
    if parts:
        trees = parse_text(web)
        render_parts.write_roles(mod_dir, parts, roles, aliases, model_events, trees, {})
        web = write(trees)
    from mounts.doom_dark_ages.darkages.projectiles import inherited
    bindings = joint_groups(model, inherited(catalog, "entityDamage", entity_damage) if entity_damage else None,
                            model_scale=model_scale, root_joint=parts[0].skeleton.joint_names[0] if parts else None)
    md6 = ("{\n\tinit {\n" + f"\t\tmesh {q(mesh)}\n" + "\t\toffset ( 0 0 0 )\n\t\tcalcRefBoundsFromJoints 0\n\t}\n"
           + "\tuserProps {\n\t}\n\tjointGroups {\n" + bindings.text + "\n\t}\n"
           + write(model_events, 1) + write(aliases, 1)
           + md6def_tail(props=md6_props(model, extra_tags=render_parts.origin_tag(parts[0]) if parts else None, model_scale=model_scale)) + "}\n")
    for relative, text in (("meshes/body.md6.decl", md6), ("decls/animweb/body.decl", web)):
        out = mod_dir / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    return {"model": "meshes/body.md6", "web": "decls/animweb/body", "clips": converted, "omitted_events": omitted,
            "unmapped_joint_groups": bindings.unsupported, "hit_joint_anchors": bindings.hit_anchors,
            "source_damaged_hit_volumes": bindings.damaged_volumes}


def _all_nodes(web):
    return {f"{sub.name}/{n.name}": n for sub in web.find("subWebs").all("subWeb") for n in sub.all("node")}


def _tree_paths(node):
    return [unq(a.value("name")) for t in node.find("blendTrees").all("tree") for a in t.find("anims").all("alias")]


def _resolve_web_aliases(web, by_alias):
    for node in _all_nodes(web).values():
        for tree in node.find("blendTrees").all("tree"):
            if tree.value("modelIndex") == "0":
                for row in tree.find("anims").all("alias"):
                    field = row.find("name")
                    name = unq(field.head[1])
                    if name in by_alias:
                        field.head[1] = q(by_alias[name])


def _full_web(web, model_name, converted, inherited_models=()):
    manifest = {"missing_nodes": {}, "disabled_flags": {}, "adapted_expressions": {}, "removed_edges": []}
    props = web.find("props")
    props.children = [c for c in props.children if c.key in vocab.ANIMWEB_PROPS_2016]
    models = props.find("modelInfos")
    if len(models.children) != 1 or unq(models.children[0].key) not in (model_name, *inherited_models):
        raise ValueError(f"Source animation web requires multiple or different actors: {[m.key for m in models.children]}")
    models.children = [leaf(q("meshes/body.md6"), q(""))]
    if grid := props.find("gridSize"):
        grid.head[1] = str(round(float(grid.head[1])))
    nodes = _all_nodes(web)
    for name, node in nodes.items():
        missing = sorted(set(_tree_paths(node)) - converted.keys())
        if missing:
            manifest["missing_nodes"][name] = missing
    selected = nodes.keys() - manifest["missing_nodes"].keys()
    destinations = _edge_destinations(selected)
    for sub in web.find("subWebs").all("subWeb"):
        sub.children = [n for n in sub.children if n.key != "node" or f"{sub.name}/{n.name}" in selected]
        for node in sub.all("node"):
            name = f"{sub.name}/{node.name}"
            p = node.find("props")
            if flags := p.find("customFlags"):
                extras = [f for f in flags.head[1:] if f not in vocab.AW_CF_2016]
                if extras:
                    manifest["disabled_flags"][name] = extras
                    flags.head = [f for f in flags.head if f not in extras]
                if len(flags.head) == 1:
                    p.children.remove(flags)
            p.children = [c for c in p.children if c.key in vocab.ANIMWEB_NODE_PROPS_2016]
            for tree in node.find("blendTrees").all("tree"):
                if tree.value("modelIndex") != "0":
                    raise ValueError(f"Missing model index on {name}")
                eq = tree.find("blendEq")
                original = unq(eq.head[1])
                adapted = re.sub(r"\s*\*\s*(?:falterRate|summonRate)\b", "", original)
                if "deathIndex" in original:
                    groups = [g.name for g in tree.all("tagGroup")]
                    if set(groups) == {"type", "direction", "part", "startingInjury", "source"}:
                        groups = ["type", "part", "direction", "startingInjury", "source"]
                    if not groups:
                        raise ValueError(f"Death index on {name} has no tags to match")
                    inner = groups[-1]
                    for group in groups[-2:0:-1]:
                        inner = f"{group}, Filter( {inner} )"
                    adapted = f"Best( {groups[0]}, Filter( {inner} ) )" if len(groups) > 1 else f"Best( {inner} )"
                    for g in tree.all("tagGroup"):
                        for tag in g.all("tag"):
                            if tag.name == "not_injured":
                                tag.head[1] = q("notinjured")
                    for a in tree.find("anims").all("alias"):
                        if tags := a.find("tags"):
                            tags.head = ["notinjured" if t == "not_injured" else t for t in tags.head]
                if adapted != original:
                    manifest["adapted_expressions"][name] = [original, adapted]
                    eq.head[1] = q(adapted)
                for a in tree.find("anims").all("alias"):
                    path = a.find("name")
                    path.head[1] = q(converted[unq(path.head[1])])
            edges = node.find("edges")
            for e in edges.all("edge"):
                dest = _destination(name, e)
                if dest not in destinations:
                    manifest["removed_edges"].append([name, dest])
                    edges.children.remove(e)
    for state in web.find("states").all("state"):
        state.block = True
    declare_tag_scalars(web)
    for idle_node in ("code/idle", "hands_combat/idle_risen", "hands_combat/idle"):
        if idle_node in selected:
            poses = _tree_paths(nodes[idle_node])
            if len(poses) == 1:
                _editor_states(web, poses[0])
                break
    return manifest


def write_full_animation(catalog, model_name, mod_dir, salt, compatibility_word, *, source_web, source_behavior,
                         mesh="meshes/body.md6mesh", damage_refs=None, event_mapper=None, twitch_pain=None, pain_fsm=None,
                         presentation_commands=None, requested_nodes=(), entity_damage=None, mesh_kits="", ragdoll_pose="",
                         supplemental_cues=None, parts=(), surface_kits=None, model_scale=1.0):
    """Write all compatible actor motions and web branches and account for unresolved source data."""
    from mounts.doom_dark_ages.darkages.reactions import joint_groups, write_reactions
    from mounts.doom_dark_ages.darkages.projectiles import inherited

    model = parse(model_binding(catalog, model_name)[0].decode("utf-8-sig"))
    web = parse_text(catalog.body(_asset(catalog, "animWeb", source_web)).decode("utf-8-sig"))
    by_alias = {unq(a.key): unq(a.value) for a in model.find("edit", "aliasMap").children}
    _resolve_web_aliases(web, by_alias)
    by_source = {}
    for alias, source in by_alias.items():
        by_source.setdefault(source, []).append(alias)
    web_uses = {name: _tree_paths(node) for name, node in _all_nodes(web).items()}
    for paths in web_uses.values():
        for source in paths:
            by_source.setdefault(source, [])
    web_only = [source for source, aliases in by_source.items() if not aliases]
    event_only = sorted(model_event_clips(model) - by_source.keys())
    for source in event_only:
        by_source[source] = []
    supplemental = catalog.level_assets("anim", by_source)
    from mounts.doom_dark_ages.darkages.read.mesh import skeleton_name

    def model_rig(name):
        mesh = model_binding(catalog, name)[1]
        return skeleton_name(catalog.body(_asset(catalog, "baseModel", mesh)))

    base_rig = model_rig(model_name)
    skeleton = parse_skeleton(catalog.body(_asset(catalog, "skeleton", base_rig)))
    ancestors, inherited_rigs = [], {}
    path = model_name
    while path:
        path = unq(parse(catalog.body(_asset(catalog, "modelSkinned", path)).decode("utf-8-sig")).scalar("inherit") or '""')
        if path:
            ancestors.append(path)
            parent_rig = model_rig(path)
            if parent_rig != base_rig:
                parent = parse_skeleton(catalog.body(_asset(catalog, "skeleton", parent_rig)))
                inherited_rigs[parent_rig] = inherited_joint_map(parent, skeleton)
    event_joints = _event_joints(model, skeleton)
    tag_anchors = event_anchors(model, skeleton, tags(model))
    targets = _targets(salt, compatibility_word, parts)
    bindings = joint_groups(model, inherited(catalog, "entityDamage", entity_damage) if entity_damage else None,
                            model_scale=model_scale, root_joint=skeleton.joint_names[0])
    aliases, events = block("aliases"), block("events")
    converted, missing, ledger, additional = {}, {}, {}, {}
    roles = [{} for _ in parts[1:]]
    for source, names in sorted(by_source.items()):
        alias = min(names) if names else "web/" + source.removeprefix("md6/").removesuffix(".md6anim")
        path = PurePosixPath(alias)
        if path.is_absolute() or ".." in path.parts or ":" in alias or "\\" in alias:
            raise ValueError(f"Invalid source clip alias {alias}")
        asset = motion_asset(catalog, source, supplemental)
        if not asset:
            missing[source] = "no enabled body in the installed resource groups"
            continue
        if source.casefold() in supplemental:
            additional[source] = asset.archive.path.name
        try:
            motion, mapping = _source_motion(catalog, source, asset, base_rig, inherited_rigs)
            target, cooked = _write_motion(mod_dir, alias, motion, mapping, targets, roles, model_scale=model_scale)
        except ValueError as exc:
            missing[source] = str(exc)
            continue
        converted[source] = target
        for name in names:
            if ragdoll_pose and name == "misc/af_pose":
                continue
            aliases.children.append(block("alias", children=[leaf("name", q(name)), block("flags"), leaf("anim", q(target))]))
        frames = struct.unpack_from(">H", parse_container(cooked)["blob"], 0x10)[0]
        anim, ledger[source] = _full_commands(model, source, target, frames, damage_refs or {}, event_mapper,
                                             bindings.unsupported.get("TRACE_MISSING_RADII", []), presentation_commands or {}, event_joints,
                                             supplemental_cues, tag_anchors)
        if anim.children:
            events.children.append(anim)
    if ragdoll_pose:
        aliases.children.append(block("alias", children=[leaf("name", q("misc/af_pose")), block("flags"),
                                                         leaf("anim", q(ragdoll_pose))]))
    web_report = _full_web(web, model_name, converted, ancestors)
    render_receipt = []
    if parts:
        mesh_kits = render_parts.write_roles(mod_dir, parts, roles, aliases, events, web, surface_kits or {})
        render_receipt = render_parts.describe(parts, surface_kits or {})
        render_receipt[0]["clips"] = converted
        for part, paths in zip(render_receipt[1:], roles, strict=True):
            part["clips"] = {source: paths[path] for source, path in converted.items()}
    for relative, text in [
        ("decls/animweb/body.decl", write(web)),
        ("meshes/body.md6.decl", "{\n\tinit {\n" + f"\t\tmesh {q(mesh)}\n"
         + "\t\toffset ( 0 0 0 )\n\t\tcalcRefBoundsFromJoints 0\n\t}\n\tuserProps {\n\t}\n\tjointGroups {\n"
         + bindings.text + "\t}\n" + write(events, 1) + write(aliases, 1)
         + md6def_tail(props=md6_props(model, extra_tags=render_parts.origin_tag(parts[0]) if parts else None, model_scale=model_scale),
                       kits=mesh_kits) + "}\n")]:
        path = mod_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    reactions = write_reactions(catalog, source_behavior, source_web, _all_nodes(web), mod_dir,
                                {a for a, p in by_alias.items() if p in converted}, twitch_pain, pain_fsm,
                                twitch_groups=bindings.twitch_groups)
    return {"model": "meshes/body.md6", "web": "decls/animweb/body", "clips": converted, "unavailable": missing,
            "model_aliases": by_alias, "shared_web_only": web_only, "event_only_clips": event_only,
            "web_clip_slots": web_uses, "requested_nodes": {n: web_uses.get(n.removeprefix(source_web + "/")) for n in requested_nodes},
            "web_conversion": web_report, "level_archives": additional,
            **({"render_parts": render_receipt} if parts else {}),
            "unmapped_joint_groups": bindings.unsupported, "hit_joint_anchors": bindings.hit_anchors,
            "source_damaged_hit_volumes": bindings.damaged_volumes,
            "frame_commands": ledger, **reactions}
