"""Compare the mounted model's frame events with the finished DOOM 2016 model."""

from collections import Counter, defaultdict
import json
from pathlib import Path

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.doom_dark_ages.darkages.animation_assets import verify_phase_roles, verify_preview, verify_roles
from mounts.doom_dark_ages.darkages.read.presentation import edit, items
from mounts.sdk.doom2016.anim.decltree import parse_text


def require_consistent(result):
    errors = (
        "missing cooked animation", "source event missing from conversion record", "invalid animation model role",
        "invalid editor preview", "model exceeds verified native playback range",
        "claimed command missing from cooked frame", "source FX event has no dispatch record",
        "recorded FX receivers disagree with source graph", "missing equipment effect binding",
        "missing target effect resource", "emitter references a different effect",
        "mounted particle stage missing from conversion record", "particle stage absent from source",
        "native stage has no target particle", "animated model emitter disagrees with conversion record",
        "cooked particle stages disagree with conversion record", "effect does not reference its cooked particle",
        "missing model effect resource", "model effect instances disagree with conversion record",
        "projectile has a different effect", "projectile has a different render model",
        "projectile particle bound to the wrong event", "projectile missing its physical entity",
        "projectile render mesh missing from output",
        "source throw has no cooked projectile", "source grid has a missing child projectile",
        "projectile sound missing from its cooked declaration or package",
    )
    found = {key: result["issues"][key][:2] for key in errors if key in result["issues"]}
    if found:
        raise ValueError("The emitted actor disagrees with the source or its conversion record: " + str(found))


def _schedule(folder, motion):
    model = folder / (motion["model"] + ".decl")
    schedule = parse_text(model.read_text(encoding="utf-8")).find("events")
    if schedule is None:
        raise ValueError(f"Missing events section in {model.name}")
    return {anim.name: Counter((event.name, int(event.value("frame")), int(event.value("row")),
                                tuple((p.key, " ".join(p.head[1:])) for p in event.children
                                      if p.key not in ("frame", "row", "locked")))
                               for event in anim.all("event")) for anim in schedule.all("anim")}


def source_instances(catalog, actions):
    result = {}
    for name in sorted({action["particle"] for action in actions if action.get("particle")}):
        declaration = edit(catalog, "particle", name)
        result[name] = [unquote(row.scalar("name", default='"stage"')) for row in items(declaration.get("instances"))]
    return result


def _equipment_actions(equipment):
    return [event["baseline"] for event in (equipment or {}).get("events", ()) if "baseline" in event]


def model_files(stage):
    return {stage["target_model"], stage["target_material"] + ".decl", stage["target_image"],
            *(name + ".decl" for name in stage["target_tables"])}


def _effect_rows(folder, action):
    file = folder / ((action.get("effect") or "") + ".decl")
    if not file.is_file():
        return []
    rows = items(parse(file.read_text(encoding="utf-8")).find("edit", "editEvents"))
    condition = action.get("condition")
    if condition:
        rows = [row for row in rows if condition in {unquote(key.value) for key in items(row.get("startCondition"))}]
    return rows


def _model_instances(rows, stage):
    return sum(row.scalar("type") == '"FX_MODEL"' and unquote(row.scalar("group", default='""')) == stage["stage"]
               and unquote(row.scalar("modelParms", "modelName", default='""')) == stage["target_model_ref"]
               and unquote(row.scalar("modelParms", "customMaterial", default='""')) == stage["target_material"]
               for row in rows)


def _record_skin(result, motion, owner):
    issues = result["issues"]
    if "reduced_skin_vertices" not in motion:
        issues.setdefault("actor skin weights have not been measured", []).append(owner)
    elif reduced := motion["reduced_skin_vertices"]:
        surfaces = issues.setdefault("actor skin weights reduced to four influences", [])
        surfaces.extend((f"{owner}/{name}", count) for name, count in sorted(reduced.items()))


def verify_mounted(catalog, model, folder, motion, visual, equipment, presentation, projectiles, *,
                   source_surfaces=None, executions=(), model_scale=1.0):
    from mounts.sdk.core.decl.decltext import write
    from mounts.doom_dark_ages.darkages.animation import _asset, model_event_clips
    from mounts.doom_dark_ages.darkages.gore import gore_surfaces
    from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0, skeleton_name
    from mounts.doom_dark_ages.darkages.read.skeleton import parse_skeleton
    from mounts.doom_dark_ages.darkages.sync_wounds import transfer_caps

    projectile_fx = [{**action, "effect": group["fx_decl"]} for group in projectiles["presentation"].values()
                     for action in group["inputs"]]
    death = [row for row in visual.get("death_effects", ()) if "stages" in row]
    sources = [*visual["actor_fx"], *death, *_equipment_actions(equipment), *projectile_fx]
    receivers = {(clip, row["id"]): row.get("receivers", []) for clip, rows in presentation.events.items()
                 for row in rows if row["enabled"] and (row["handle"] in ("ae_logicEvent", "ae_notifyLogic") or
                                                        row["handle"].startswith(("ae_startFX", "ae_stopFX")))}
    uncooked = model_event_clips(model) - motion["clips"].keys()
    additional = catalog.level_assets("anim", uncooked)
    absent = {clip for clip in uncooked if not catalog.find("anim", clip) and clip.casefold() not in additional}
    result = verify(model, folder, motion, visual, source_instances(catalog, sources), equipment, receivers, projectile_fx,
                    absent_clips=absent)
    _record_skin(result, motion, motion["model"])
    try:
        mesh = _asset(catalog, "baseModel", unquote(model.scalar("edit", "model")))
        rig_name = skeleton_name(catalog.body(mesh))
        if source_surfaces is None:
            source_rig, draws = load_rigged_lod0(catalog, mesh)
            caps = transfer_caps(catalog, executions, presentation.wounds)
            source_surfaces = gore_surfaces(presentation, draws, default_surfaces(draws, write(model)),
                                            catalog=catalog, extra_caps=caps)
        else:
            source_rig = parse_skeleton(catalog.body(_asset(catalog, "skeleton", rig_name)))
        result["animation_roles"] = verify_roles(folder, motion, source_rig, source_surfaces, model_scale=model_scale)
        result["source_skeleton"] = {"name": rig_name, "joints_verified": len(source_rig.joint_names)}
        result["source_geometry"] = {"surfaces": len(source_surfaces),
                                     "triangles": sum(len(draw.indices) // 3 for draw in source_surfaces)}
        multi_phase = verify_phase_roles(folder, motion)
        if multi_phase:
            result["animation_role_phases"] = multi_phase
            result["issues"]["native attachment phase clock required"] = sorted(multi_phase)
    except (KeyError, OSError, ValueError) as exc:
        result["issues"]["invalid animation model role"] = [str(exc)]
    _verify_throw_assets(model, motion["clips"], projectiles, result["issues"])
    from mounts.doom_dark_ages.darkages.projectiles import inherited
    for name in projectiles["flights"]:
        source = inherited(catalog, "projectile", name)
        entity = unquote(source.scalar("notHitscanInfo", "entityDef"))
        if entity:
            _projectile_bindings(folder, name, projectiles["presentation"][entity], result["issues"],
                                 projectiles.get("sounds", {}).get(name, {}))
    for entity, group in projectiles["presentation"].items():
        for graph in group["graphs"]:
            for entry in graph["untranslated"]:
                result["issues"].setdefault("untranslated projectile graph operation", []).append(
                    [entity, graph["graph"], entry])
        if reason := group["render_model"].get("unsupported"):
            result["issues"].setdefault("unconverted projectile render model", []).append([entity, reason])
    return result


def _verify_throw_assets(model, clips, projectiles, issues):
    from mounts.doom_dark_ages.darkages.animation import _arguments
    from mounts.doom_dark_ages.darkages.combat import FIRE_ARGUMENTS
    shots = projectiles["flights"]
    table = model.find("edit", "animEvents", "animEventMap")
    for anim in table.children if table else ():
        clip = unquote(anim.key)
        events = anim.get("eventMap")
        if clip not in clips or events is None:
            continue
        for row in events.children:
            if not row.is_block or not row.scalar("eventHandle"):
                continue
            command = unquote(row.scalar("eventHandle"))
            flags = unquote(row.scalar("details", "flags", default="")).split()
            if command not in FIRE_ARGUMENTS or "ANIM_EVENT_FLAG_DISABLED" in flags:
                continue
            for kind, value in _arguments(row):
                name = unquote(value)
                if kind == "projectile" and name not in ("", "NULL", "_emptyname") and name not in shots:
                    issues.setdefault("source throw has no cooked projectile", []).append([clip, name])
    for parent, grid in projectiles["grids"].items():
        for cell in grid["gridSpaceAttributeTable"]:
            name = cell.get("projectileDecl")
            if name and name != "NULL" and name not in shots:
                issues.setdefault("source grid has a missing child projectile", []).append([parent, name])


def _projectile_bindings(folder, name, group, issues, sounds=None):
    def decl(path):
        file = folder / (path + ".decl")
        return parse(file.read_text(encoding="utf-8")).get("edit") if file.is_file() else None

    shot = decl("decls/projectile/" + name)
    body_ref = unquote(shot.scalar("notHitscanInfo", "entityDef")) if shot else None
    body = decl(body_ref) if body_ref else None
    if not body:
        issues.setdefault("projectile missing its physical entity", []).append([name, body_ref])
        return
    for field, binding in (sounds or {}).items():
        if target := binding.get("target"):
            if unquote(shot.scalar(*field.split("/"))) != target or not (folder / (target + ".decl")).is_file():
                issues.setdefault("projectile sound missing from its cooked declaration or package", []).append([name, field, target])
    fx = group["fx_decl"] or "NULL"
    if unquote(shot.scalar("fxDecl")) != fx:
        issues.setdefault("projectile has a different effect", []).append([name, fx])
    model = group["render_model"].get("target") or "NULL"
    if unquote(body.scalar("renderModelInfo", "model")) != model:
        issues.setdefault("projectile has a different render model", []).append([name, model])
    elif model != "NULL" and not (folder / model).with_suffix(".bmodel").is_file():
        issues.setdefault("projectile render mesh missing from output", []).append([name, model])
    effect = decl(fx) if group["fx_decl"] else None
    phases = defaultdict(set)
    for row in items(effect.get("editEvents") if effect else None):
        particle = unquote(row.scalar("particleParms", "declPrt"))
        if particle:
            phases[particle].update(unquote(c.value) for c in items(row.get("startCondition")))
    for action in group["inputs"]:
        condition = {"travel": "FX_PROJECTILE_LAUNCH", "impact": "FX_PROJECTILE_EXPLODE"}[action["phase"]]
        for particle in {s["target_particle"] for s in action["stages"] if s.get("target_particle")}:
            if condition not in phases[particle]:
                issues.setdefault("projectile particle bound to the wrong event", []).append([name, particle, condition])


def verify(model, folder, motion, visual, instances, equipment=None, source_receivers=None, projectile_fx=(), *, absent_clips=()):
    scheduled = _schedule(folder, motion)
    converted = motion["clips"]
    ledger = {clip: {row.get("id"): row for row in rows} for clip, rows in motion["frame_commands"].items()}
    dispatch = {(row["clip"], row["event_id"]): row for row in visual.get("logic_event_dispatch", ())}
    native_fx = defaultdict(list)
    for action in (*visual.get("actor_fx", ()), *visual.get("logic_fx_constraints", ())):
        for clip, event in action.get("events", ()):
            native_fx[clip, event].append(action)
    totals, visual_totals = Counter(), Counter()
    requested = {clip for clips in motion.get("requested_nodes", {}).values() for clip in clips}
    problems, particle_files = defaultdict(list), {}

    def issue(reason, clip, event):
        problems[reason].append([clip, event])

    source_events = model.find("edit", "animEvents", "animEventMap")
    for source in source_events.children if source_events else ():
        clip = unquote(source.key)
        target = converted.get(clip)
        if target and not (folder / target).with_suffix(".bmd6anim").is_file():
            issue("missing cooked animation", clip, target)
        for original in source.get("eventMap").children:
            if not original.is_block or not original.scalar("eventHandle"):
                continue
            event = unquote(original.key)
            if "ANIM_EVENT_FLAG_DISABLED" in unquote(original.scalar("details", "flags", default="")).split():
                totals["disabled_in_source"] += 1
                continue
            if target is None:
                if clip in absent_clips:
                    totals["clip_absent_from_source"] += 1
                    issue("animation clip absent from enabled source archives", clip, event)
                else:
                    totals["clip_not_converted"] += 1
                    issue("source clip not converted", clip, event)
                continue
            row = ledger.get(clip, {}).get(event)
            if not row or row["event"] != unquote(original.scalar("eventHandle")):
                totals["unaccounted"] += 1
                issue("source event missing from conversion record", clip, event)
                continue
            present = False
            if "target" in row:
                key = (row["target"], row["target_frame"], int(original.scalar("details", "row", default="0")),
                       tuple(tuple(pair) for pair in row.get("target_args", ())))
                actual = scheduled.get(target)
                if actual and actual[key] > 0:
                    actual[key] -= 1
                    present = True
                    totals["target_command_present"] += 1
                else:
                    totals["unaccounted"] += 1
                    issue("claimed command missing from cooked frame", clip, event)
            elif (row["event"] in ("ae_startFX", "ae_stopFX") and (clip, event) in (source_receivers or {})
                  and dispatch.get((clip, event), {}).get("condition") and (clip, event) not in native_fx
                  and all(r.get("selectors_only") and not r["source_nodes"] and not r["unresolved"]
                          for r in source_receivers[clip, event])):
                # The default source game disables its old FX manager. Only actor logic can act on this condition.
                totals["no_default_actor_fx_action"] += 1
            else:
                totals["unconverted"] += 1
                issue(row.get("reason", "source event has no target"), clip, event)
            if row["event"] not in ("ae_logicEvent", "ae_notifyLogic") and not row["event"].startswith(("ae_startFX", "ae_stopFX")):
                continue
            route = dispatch.get((clip, event))
            if route is None:
                visual_totals["unaccounted_events"] += 1
                issue("source FX event has no dispatch record", clip, event)
                continue
            actions = native_fx.get((clip, event), ())
            receivers = route.get("receivers", [])
            if source_receivers is not None:
                original_receivers = source_receivers.get((clip, event))
                if json.dumps(original_receivers, sort_keys=True) != json.dumps(receivers, sort_keys=True):
                    issue("recorded FX receivers disagree with source graph", clip, event)
                    visual_totals["unaccounted_events"] += 1
                receivers = original_receivers or []
            for receiver in receivers:
                if receiver.get("source_nodes") and not present:
                    issue("selected FX event has no cooked frame command", clip, event)
                    visual_totals["missing_commands"] += 1
                for reason in receiver.get("unresolved", ()):
                    issue("unresolved FX route: " + str(reason.get("reason", reason) if isinstance(reason, dict) else reason),
                          clip, event)
                    visual_totals["unresolved_routes"] += 1
                for node in receiver.get("source_nodes", ()):
                    matches = [a for a in actions if a.get("graph") == receiver["graph"]]
                    if node.get("operation") == "model":
                        expected = {k: v for k, v in node.items() if k != "operation"}
                        if not any(a.get("model") == expected for a in matches):
                            issue("selected model animation has no matching target action", clip, event)
                            visual_totals["missing_actions"] += 1
                        continue
                    if node.get("operation") == "decal":
                        material = node.get("material")
                        if not any((a.get("decal") or {}).get("source", {}).get("material") == material for a in matches):
                            issue("selected decal has no target action: " + str(material), clip, event)
                            visual_totals["missing_actions"] += 1
                        continue
                    particle = node.get("particle")
                    if not particle:
                        continue
                    if not any(a.get("particle") == particle and (not node.get("node") or
                               str(a.get("source_node", a.get("handle"))) == str(node["node"])) for a in matches):
                        issue("selected particle has no target action: " + particle, clip, event)
                        visual_totals["missing_actions"] += 1

    death = [row for row in visual.get("death_effects", ()) if "stages" in row]
    for row in (*visual.get("death_effects", ()), *visual.get("logic_fx_constraints", ())):
        if row.get("reason") or row.get("omitted"):
            issue("unconverted actor effect operation", row.get("graph"), row)
    assets = [*visual.get("actor_fx", ()), *death, *projectile_fx]
    stages_by_use = defaultdict(Counter)
    asset_use = {id(a): ("graph_requested_clips" if any(clip in requested for clip,_ in a.get("events", ()))
                         else "other_cooked_clips") for a in visual.get("actor_fx", ())}
    asset_use.update({id(a): "projectile" for a in projectile_fx})
    for source in _equipment_actions(equipment):
        target = source.get("target", {})
        if (target.get("particle") != source.get("particle") or not target.get("emitter") or
                (equipment.get("feedback") or {}).get("effect") != target["emitter"]):
            issue("missing equipment effect binding", equipment.get("weapon", ""), source.get("particle", ""))
            visual_totals["missing_resources"] += 1
        if target:
            assets.append(target)
    asset_use.update((id(row), "actor_death") for row in death)
    for action in assets:
        asset = action.get("particle", action.get("effect", ""))
        for field in ("effect", "emitter"):
            ref = action.get(field)
            if ref and not (folder / (ref + ".decl")).is_file():
                issue("missing target effect resource", asset, ref)
                visual_totals["missing_resources"] += 1
        if emitter := action.get("emitter"):
            file = folder / (emitter + ".decl")
            if file.is_file():
                bound = parse(file.read_text(encoding="utf-8")).scalar("edit", "fxEffect")
                if not bound or unquote(bound) != action.get("effect"):
                    issue("emitter references a different effect", asset, emitter)
                    visual_totals["missing_resources"] += 1
        recorded = Counter(stage.get("stage") for stage in action["stages"])
        mounted = Counter(instances.get(asset, ()))
        for name, count in (mounted - recorded).items():
            visual_totals["unaccounted_stages"] += count
            issue("mounted particle stage missing from conversion record", asset, name)
        if asset in instances:
            for name, count in (recorded - mounted).items():
                visual_totals["unaccounted_stages"] += count
                issue("particle stage absent from source", asset, name)
        effect_rows = _effect_rows(folder, action) if action.get("effect") else []
        target_stages = defaultdict(Counter)
        for stage in action["stages"]:
            status = stage.get("status", "")
            group = asset_use.get(id(action), "equipment")
            stages_by_use[group][status] += 1
            if status == "source-inactive":
                visual_totals["inactive_source_stages"] += 1
                continue
            if status in ("native-model", "animated-model"):
                for missing in sorted(name for name in model_files(stage) if not (folder/name).is_file()):
                    issue("missing model effect resource", asset, missing)
                    visual_totals["missing_resources"] += 1
                if status == "animated-model":
                    entity = folder / (stage["path"]["emitter"]+".decl")
                    render = parse(entity.read_text(encoding="utf-8")).find("edit","renderModelInfo") if entity.is_file() else None
                    if (not render or unquote(render.scalar("customMaterial")) != stage["target_material"] or
                            unquote(render.scalar("model")) != stage["target_model"].removesuffix(".bmodel")+".lwo"):
                        issue("animated model emitter disagrees with conversion record", asset, stage["stage"])
                        visual_totals["missing_resources"] += 1
                elif _model_instances(effect_rows, stage) != stage["target_instances"] * (
                        max(1, len(action.get("tags", ()))) if action.get("condition") else 1):
                    issue("model effect instances disagree with conversion record", asset, stage["stage"])
                    visual_totals["missing_resources"] += 1
            if status == "native-particle" and stage.get("target_particle"):
                names = stage.get("target_stage_names")
                if names is None:
                    target_stages[stage["target_particle"]][stage["stage"]] += stage["target_stages"]
                elif len(names) != stage["target_stages"]:
                    issue("cooked particle stages disagree with conversion record", asset, stage["stage"])
                    visual_totals["unaccounted_stages"] += 1
                else:
                    target_stages[stage["target_particle"]].update(names)
            elif status == "native-particle":
                issue("native stage has no target particle", asset, stage["stage"])
                visual_totals["unaccounted_stages"] += 1
            if status not in ("native-particle", "native-light", "native-ribbon", "animated-ribbon", "native-model", "animated-model"):
                visual_totals["unconverted_stages"] += 1
                issue("unconverted particle stage", asset, stage.get("stage", ""))
            elif stage.get("source_controls"):
                visual_totals["stages_with_conversion_limits"] += 1
            else:
                visual_totals["emitted_stages"] += 1
        for path, names in target_stages.items():
            if path not in particle_files:
                file = folder / (path + ".decl")
                actual = Counter()
                if file.is_file():
                    decl = parse(file.read_text(encoding="utf-8"))
                    actual.update(unquote(s.scalar("stageName", default='""')) for s in items(decl.find("edit", "stages")))
                particle_files[path] = actual
            if names != particle_files[path]:
                visual_totals["unaccounted_stages"] += 1
                issue("cooked particle stages disagree with conversion record", asset, path)
        if target_stages and action.get("effect"):
            references = {unquote(r.scalar("particleParms", "declPrt")) for r in effect_rows
                          if r.scalar("particleParms", "declPrt")}
            for missing in target_stages.keys() - references:
                issue("effect does not reference its cooked particle", asset, missing)
                visual_totals["missing_resources"] += 1
    route_classes = defaultdict(Counter)
    for reason, entries in problems.items():
        if not reason.startswith(("unresolved FX route:", "selected particle", "selected FX event", "selected decal")):
            continue
        for clip, _ in entries:
            route_classes["graph_requested_clips" if clip in requested else "other_cooked_clips"][reason] += 1
    return {"scope": "Actor animation events, their visual effects, projectile and equipment effects",
            "effect_routes_by_clip": {key: dict(value) for key, value in route_classes.items()},
            "effect_stages_by_use": {key: dict(value) for key, value in stages_by_use.items()},
            "visual_comparison": "unverified", "frame_events": dict(totals), "effects": dict(visual_totals),
            "issues": dict(sorted(problems.items()))}


def record_preview(catalog, model, folder, motion, result):
    preview = motion.get("editor_preview", {})
    result["editor_preview"] = verify_preview(catalog, model, folder, preview)
    if limits := preview.get("effects", {}).get("limits"):
        result["issues"]["editor effect controls without a native equivalent"] = limits


def verify_summoned(catalog, actor, folder, motion, visual):
    from mounts.doom_dark_ages.darkages.effects import read_presentation
    from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding

    _, model, _, _ = actor_inheritance(catalog, actor)
    source = parse(model_binding(catalog, model)[0].decode("utf-8-sig"))
    return verify_mounted(catalog, source, folder, motion, visual, None, read_presentation(catalog, actor),
                          {"presentation": {}, "flights": {}, "grids": {}})


def has_differences(result):
    return bool(result["issues"] or result["effects"].get("stages_with_conversion_limits"))


def record_summoned(result, actor, checked):
    result.setdefault("summoned_actors", {})[actor] = checked
    if has_differences(checked):
        result["issues"].setdefault("summoned actor conversion differences", []).append(actor)


def summary(result):
    events = result["frame_events"]
    absent = events.get("clip_absent_from_source", 0)
    archive_summary = f"{absent} events reference clips absent from the enabled source archives. " if absent else ""
    uncooked = events.get("clip_not_converted", 0)
    if uncooked:
        archive_summary += f"{uncooked} events belong to clips without a target animation. "
    effects = result["effects"]
    open_routes = sum(effects.get(key, 0) for key in
                      ("unresolved_routes", "unaccounted_events", "missing_actions", "missing_commands", "missing_resources"))
    rig = result.get("source_skeleton")
    skeleton_summary = ""
    if rig:
        count = len(result["animation_roles"])
        skeleton_summary = (f"Skeleton: {rig['joints_verified']} source joints verified across "
                            f"{count} gameplay {'model' if count == 1 else 'models'}. ")
    children = result.get("summoned_actors", {})
    child_summary = ""
    if children:
        child_summary = (f"Summoned models checked: {len(children)}, "
                         f"with conversion differences: {sum(has_differences(row) for row in children.values())}. ")
    editor = result.get("editor_preview")
    reduced = result["issues"].get("actor skin weights reduced to four influences", ())
    skin_summary = f"Skin: {sum(n for _, n in reduced)} vertices with reduced influences. " if reduced else ""
    over = result["issues"].get("model exceeds verified native playback range", ())
    playback_summary = "Native animation capacity exceeded by " + ", ".join(f"{model} ({count} joints)" for model, count in over) + ". " if over else ""
    preview_summary = ""
    if editor:
        limits = result["issues"].get("editor effect controls without a native equivalent", ())
        preview_summary = f"Toybox: {editor['frames']} source frames verified, {len(limits)} effect conversion differences. "
    elif "invalid editor preview" in result["issues"]:
        preview_summary = "Toybox: cooked preview failed source verification. "
    return (f"{preview_summary}{skeleton_summary}{playback_summary}{skin_summary}{child_summary}Actor frame events: {events.get('target_command_present', 0)} found in cooked clips, "
            f"{events.get('no_default_actor_fx_action', 0)} with no default source actor FX action, "
            f"{events.get('unconverted', 0)} without a direct target command, {events.get('unaccounted', 0)} unaccounted. "
            f"{archive_summary}FX: {open_routes} unresolved route observations, "
            f"{effects.get('unconverted_stages', 0) + effects.get('unaccounted_stages', 0)} missing stage observations, "
            f"{effects.get('stages_with_conversion_limits', 0)} stages with conversion limits. "
            f"Projectile FX: {len(result['issues'].get('untranslated projectile graph operation', ()))} unconverted graph operations, "
            f"{len(result['issues'].get('unconverted projectile render model', ()))} unconverted render models. "
            f"Visual parity: {result['visual_comparison']}.")


def check(pkg, folder):
    from mounts.doom_dark_ages.darkages.effects import read_presentation
    from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
    from mounts.doom_dark_ages.darkages.interactions import read_executions
    from mounts.doom_dark_ages.darkages.read.presentation import actor_edit
    from mounts.doom_dark_ages.darkages.source import SOURCE
    from mounts.sdk.doom2016.modfolder import modjson

    folder = Path(folder)
    receipt_file = folder.with_name(folder.name + ".emit.json")
    if not receipt_file.is_file():
        raise ValueError(f"No conversion report for {pkg.name}. Run doomforge emit {pkg.id} before verification.")
    receipt = json.loads(receipt_file.read_bytes())
    member = None
    if isinstance(receipt, dict) and "members" in receipt:
        member = pkg.id
        members = receipt["members"]
        receipt = members.get(member) if isinstance(members, dict) else None
    salt = modjson.folder_salt(modjson.read_existing(folder))
    if not isinstance(receipt, dict) or not salt or receipt.get("actor") != pkg.source["entity"] or receipt.get("salt") != salt:
        raise ValueError("The selected mod and conversion report do not identify the requested actor.")
    if "verification" not in receipt:
        raise ValueError("Rebuild this development mod to record source event identities for verification.")
    is_native = isinstance(receipt.get("combat"), dict) and receipt["combat"].get("mode") == "native"
    if (not all(isinstance(receipt.get(key), dict) for key in ("animation", "presentation", "combat", "projectiles"))
            or (not is_native and not isinstance(receipt["combat"].get("coverage"), dict))):
        raise ValueError(f"The conversion report for {pkg.name} is incomplete. Rebuild the mod before verification.")
    from mounts.doom_dark_ages.darkages.member import Member, MemberView
    scope = receipt.get("scope", "")
    if scope and scope != member:
        raise ValueError(f"The asset namespace does not match {pkg.name}.")
    view = MemberView(folder, Member(scope)) if scope else folder
    with SOURCE.open_package(pkg) as catalog:
        chain, model, _, _ = actor_inheritance(catalog, pkg.source["entity"])
        source = parse(model_binding(catalog, model)[0].decode("utf-8-sig"))
        visual = receipt["presentation"]
        if is_native:
            result = verify_summoned(catalog, pkg.source["entity"], view, receipt["animation"], visual)
        else:
            coverage = receipt["combat"]["coverage"]
            equipment = coverage.get("parry_equipment_fx")
            presentation = read_presentation(catalog, pkg.source["entity"])
            result = verify_mounted(catalog, source, view, receipt["animation"], visual, equipment,
                                    presentation, receipt["projectiles"],
                                    executions=read_executions(catalog, actor_edit(catalog, chain)))
        if receipt["animation"].get("render_parts") or receipt["animation"].get("editor_preview"):
            try:
                record_preview(catalog, source, view, receipt["animation"], result)
            except (AttributeError, KeyError, OSError, ValueError) as exc:
                result["issues"]["invalid editor preview"] = [str(exc)]
        children = (receipt["combat"].get("coverage") or {}).get("summoned_actors", {})
        owners = {child["shared_art"] for child in children.values() if "animation" in child}
        for actor, child in children.items():
            if child["shared_art"] not in owners:
                result["issues"].setdefault("missing summoned actor conversion record", []).append(actor)
            if "animation" not in child:
                continue
            child_view = MemberView(folder, Member(scope).child(child["shared_art"]))
            checked = verify_summoned(catalog, actor, child_view, child["animation"], child["presentation"])
            record_summoned(result, actor, checked)
    from mounts.sdk.doom2016.snapmap import traversal
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
    from mounts.sdk.local_paths import resolve_local_path
    try:
        result["traversal"] = traversal.verify(StockIndex(resolve_local_path("DOOM_INSTALL")), view,
                                              "entities/actor.decl", "editor/templates/encounter.decl",
                                              receipt.get("traversal"))
    except (KeyError, OSError, ValueError) as exc:
        result["issues"]["traversal"] = [str(exc)]
    native_ok = True
    if member is None:
        from mounts.sdk.doom2016.checks import native_gate
        native = native_gate.run(folder)
        result["native_2016"] = {"ok": native["ok"], "counts": native["counts"], "failures": native["failures"]}
        print(native_gate.summary(native))
        native_ok = native["ok"]
    suffix = f".{member}.verification.json" if member else ".verification.json"
    destination = folder.with_name(folder.name + suffix)
    from mounts.sdk.core.cachefs import atomic_write_text
    atomic_write_text(destination, json.dumps(result, indent=2) + "\n")
    print(summary(result))
    print(f"Detailed verification: {destination}")
    return 1 if not native_ok else int(has_differences(result))
