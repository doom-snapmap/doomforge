"""Build a playable actor from mounted Dark Ages data."""

import json

from mounts.sdk.core import cachefs, paths
from mounts.sdk.core.decl.decltext import parse, quote, unquote, write
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import animation, brain, chassis, combat, components, effects, injury, render_parts, rig
from mounts.doom_dark_ages.darkages.member import ROOT
from mounts.doom_dark_ages.darkages.emit import codex_portrait
from mounts.doom_dark_ages.darkages.projectiles import bind_sounds, inherited
from mounts.doom_dark_ages.darkages.reactions import joint_groups
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.interactions import bind_native_contact, read_executions
from mounts.doom_dark_ages.darkages.host_sync_assets import write_host_mode_assets
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit
from mounts.doom_dark_ages.darkages.sync_assets import sound_events
from mounts.doom_dark_ages.darkages.materials import write_body_materials
from mounts.doom_dark_ages.darkages.parry import write_equipment_feedback
from mounts.doom_dark_ages.darkages import sync_host
from mounts.doom_dark_ages.darkages.sync_assets import write_sync_assets
from mounts.doom_dark_ages.darkages.sync_wounds import transfer_caps
from mounts.doom_dark_ages.darkages.verification import record_preview, record_summoned, require_consistent, summary, verify_mounted
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.sdk.doom2016.modfolder import authoring, modjson
from mounts.sdk.doom2016.modfolder.preview import write_portrait
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.snapmap.stock import StockText, apply_field_of_view
from mounts.sdk.local_paths import resolve_local_path


def _damage_names(events):
    names = set()
    for row in events.children:
        if not row.is_block or "ANIM_EVENT_FLAG_DISABLED" in unquote(row.scalar("details", "flags", default='""')).split():
            continue
        for arg in brain._items(row.get("args")):
            value = unquote(arg.scalar("decl", "damage"))
            if value and value != "_emptyname":
                names.add(value)
    return names


def _projectile_names(events):
    names = set()
    for row in events.children:
        if not row.is_block or "ANIM_EVENT_FLAG_DISABLED" in unquote(row.scalar("details", "flags", default='""')).split():
            continue
        if unquote(row.scalar("eventHandle")) not in combat.FIRE_ARGUMENTS:
            continue
        for arg in brain._items(row.get("args")):
            value = unquote(arg.scalar("decl", "projectile"))
            if value and value not in ("NULL", "_emptyname"):
                names.add(value)
    return names


def _write_body(catalog, model_name, folder, salt, presentation, executions, entity_damage, *, model_scale=1.0):
    definition, mesh_name = model_binding(catalog, model_name)
    mesh = catalog.find("baseModel", mesh_name)
    if mesh is None:
        raise SourceError(f"Missing skinned mesh {mesh_name} for {model_name}")
    text = definition.decode("utf-8-sig")
    model = parse(text)
    skeleton, draws = load_rigged_lod0(catalog, mesh)
    model_tags = effects.tags(model)
    frame_anchors = animation.event_anchors(model, skeleton, model_tags)
    groups = joint_groups(model, inherited(catalog, "entityDamage", entity_damage), model_scale=model_scale)
    skeleton = rig.actor_skeleton(skeleton, model_tags, frame_anchors, groups.hit_anchors)
    surfaces = default_surfaces(draws, text)
    if presentation is not None:
        caps = transfer_caps(catalog, executions, presentation.wounds)
        surfaces = effects.gore_surfaces(presentation, draws, surfaces, catalog=catalog, extra_caps=caps)
    materials = write_body_materials(catalog, surfaces, folder, salt)
    meshes = folder / "meshes"
    parts = ()
    if len(skeleton.parents) > render_parts.MAX_PLAYBACK_JOINTS or len(surfaces) > 64:
        required = render_parts.actor_joints(catalog, model, skeleton, model_tags, frame_anchors, groups.hit_anchors)
        parts = render_parts.partition(skeleton, surfaces, actor_joints=required)
        render_parts.write_meshes(parts, meshes, salt, materials, scale=model_scale)
    else:
        body, bones = rig.build_skinned_model(surfaces, skeleton, materials, f"md6/mods/{salt}/body.md6skl", scale=model_scale)
        meshes.mkdir()
        (meshes / "body.bmd6model").write_bytes(body)
        (meshes / "body.bmd6skl").write_bytes(bones)
    return model, skeleton, surfaces, materials, parts, groups


def _exchange(catalog, folder, salt, model_name, model, crc, actor, selection, parts=()):
    if not isinstance(selection, dict) or not all(isinstance(selection.get(k), str) and selection[k]
                                                 for k in ("subgraph", "node", "attack")):
        raise SourceError("A combat exchange needs a subgraph, node and attack.")
    attack = brain.read_attack(catalog, actor.attack_graph, selection["subgraph"], selection["node"], selection["attack"])
    web = actor.animation_web
    aliases = animation.source_node_clips(catalog, web, (attack.dest, attack.via))
    alias = aliases[attack.via.removeprefix(web + "/")]
    clip = model.scalar("edit", "aliasMap", quote(alias))
    events = model.find("edit", "animEvents", "animEventMap", clip, "eventMap") if clip else None
    names = _damage_names(events) if events else set()
    if len(names) != 1:
        raise SourceError(f"Expected one contact damage definition on {alias}, found {sorted(names)}")
    damage = names.pop()
    motion = animation.write_actor_animation(catalog, model_name, aliases, folder, salt, crc, source_web=web,
                movement_graph=actor.movement_graph, entrance_node=actor.entrance_node,
                damage_refs={damage: "decls/damage/melee"}, entity_damage=actor.entity_damage, parts=parts,
                model_scale=actor.model_scale)
    brain.emit_brain(folder, salt, attack, catalog=catalog, source_damage=damage)
    return {"selection": selection, "damage": damage, "animation": motion}


def _write_shield_fx(catalog, folder, plan, audio, member):
    shields = plan.component.get("shields")
    if not shields:
        return
    from mounts.sdk.core.decl.decltext import Node
    from mounts.doom_dark_ages.darkages import particles
    from mounts.doom_dark_ages.darkages.read.presentation import items

    def _emit_fx_entity(stem, particle_names, looping):
        rows = []
        for pname in particle_names:
            particles._particle(catalog, folder, pname, looping, 1.0, rows)
        if not rows:
            return None
        for row in rows:
            row.remove("startCondition")
            sc = row.ensure("startCondition")
            sc.set("num", "1")
            sc.set("item[0]", '"FX_NONE"')
            if looping:
                row.set("looping", "true")
        fx_path = f"effects/presentation/{stem}"
        fx_tree = Node("", children=[])
        table = fx_tree.ensure("edit").ensure("editEvents")
        table.set("num", str(len(rows)))
        for i, row in enumerate(rows):
            row.key = f"item[{i}]"
            table.children.append(row)
        dest_fx = folder / (fx_path + ".decl")
        dest_fx.parent.mkdir(parents=True, exist_ok=True)
        dest_fx.write_text(write(fx_tree), encoding="utf-8", newline="\n")
        ent_path = f"entities/fx/{stem}"
        ent = Node("", children=[Node("inherit", '"func/fx"')])
        ed = ent.ensure("edit")
        ed.set("fxDecl", quote(fx_path))
        ed.set("startOn", "true")
        dest_ent = folder / (ent_path + ".decl")
        dest_ent.parent.mkdir(parents=True, exist_ok=True)
        dest_ent.write_text(write(ent), encoding="utf-8", newline="\n")
        return member.asset(ent_path.removeprefix("entities/"))

    for sname, sdata in shields.items():
        for skey in ("on_sound", "fail_sound", "damage_sound"):
            src_cue = sdata.get(skey)
            if src_cue and src_cue in audio.sound_refs:
                sdata[skey + "_ref"] = member.flat(audio.sound_refs[src_cue].removeprefix("sounds/"))
        decl_name = sdata.get("decl")
        if not decl_name or not catalog.find("entityDef", decl_name):
            continue
        ent_edit = actor_edit(catalog, actor_inheritance(catalog, decl_name)[0])
        active_prts, despawn_prts = [], []
        for entry in items(ent_edit.get("logicFXList")):
            if not entry or entry.scalar("enabled", default="true") != "true":
                continue
            lfx_name = unquote(entry.scalar("decl", default='""'))
            asset = catalog.find("logicFX", lfx_name) if lfx_name else None
            if not asset:
                continue
            for dep in asset.archive.dependencies_for(asset.entry):
                if dep.asset_type == "particle":
                    if "despawn" in dep.name.lower():
                        despawn_prts.append(dep.name)
                    else:
                        active_prts.append(dep.name)
        safe = sname.replace("/", "_")
        if active_prts:
            sdata["fx_entity"] = _emit_fx_entity(f"shield_{safe}", sorted(set(active_prts)), True)
        if despawn_prts:
            sdata["despawn_entity"] = _emit_fx_entity(f"shield_{safe}_despawn", sorted(set(despawn_prts)), False)


def _full(catalog, stock, folder, pack_salt, model_name, model, skeleton, surfaces, materials, actor, chain, entity, presentation, executions, member, plan, bindings, parts=(), *, shared_units=None, pack_folder=None, stock_actor=None):
    salt = member.engine_prefix(pack_salt)
    write_equipment_feedback(catalog, StockText(stock), folder, plan.coverage.get("parry_equipment_fx"))
    events = model.find("edit", "animEvents", "animEventMap")
    damage, anim_projectiles = set(), set()
    for clip in events.children if events else ():
        if rows := clip.get("eventMap"):
            damage.update(_damage_names(rows))
            anim_projectiles.update(_projectile_names(rows))
    children = plan.coverage.get("summoned_children", {})
    for profile in children.values():
        damage.update((profile["suicide"], profile["explosion_damage"]))
    all_projectiles = set(plan.projectiles) | anim_projectiles
    for remap in plan.remaps:
        if remap["sourceDecl"] in all_projectiles:
            all_projectiles.add(remap["targetDecl"])
    damage_refs, projectiles, shots = combat.write_damage_projectiles(catalog, folder, damage, sorted(all_projectiles), salt=salt)
    if children:
        from mounts.doom_dark_ages.darkages.summoned_actors import write_children
        plan.coverage["summoned_actors"] = write_children(
            catalog, stock, folder, pack_salt, member, children, damage_refs,
            shared_units=shared_units, pack_folder=pack_folder)
    components.install(catalog, folder, entity, plan, damage_refs)
    cast_audio = sound_events(catalog, executions)
    cues = {binding["source"] for fields in shots["sounds"].values() for binding in fields.values()}
    for sdata in (plan.component.get("shields") or {}).values():
        for skey in ("on_sound", "fail_sound", "damage_sound"):
            if sdata.get(skey):
                cues.add(sdata[skey])
    audio = effects.write_audio(catalog, presentation, folder, pack_salt, member=member, sync_events=cast_audio,
                                projectile_events=cues, damage_refs=damage_refs)
    bind_sounds(folder, shots, audio)
    _write_shield_fx(catalog, folder, plan, audio, member)
    visual = effects.write_presentation(catalog, presentation, folder, salt, model, skeleton, surfaces, audio,
                                        wound_damage=bindings.wound_damage, model_scale=actor.model_scale, stock=stock)
    folder.with_name(folder.name + ".gore-expected.json").write_text(
        json.dumps(visual.gore_expected, indent=2) + "\n", encoding="utf-8")
    if visual.gore_graph:
        entity.get("edit").ensure("goreComponent").set("goreGraph", quote(visual.gore_graph))
    from mounts.doom_dark_ages.darkages.gibs import bind_actor_figure
    bind_actor_figure(folder, entity.get("edit"), member.asset("actor"), visual.receipt["actor_ragdoll"])
    if visual.actor_fx:
        entity.get("edit").set("fxDecl", quote(visual.actor_fx))
    motion = animation.write_full_animation(catalog, model_name, folder, salt, rig.skeleton_crc(skeleton),
        source_web=actor.animation_web, mesh_kits=effects.md6_gore_kits(presentation, surfaces),
        parts=parts, surface_kits=surfaces.kits,
        source_behavior=actor.behavior, twitch_pain=actor.twitch_pain, damage_refs=damage_refs,
        event_mapper=plan.event_mapper, supplemental_cues=plan.parry_cues, requested_nodes=plan.animation_nodes,
        entity_damage=actor.entity_damage,
        presentation_commands={**audio.commands, **visual.commands},
        ragdoll_pose="animations/body_bind.md6anim" if visual.figure else "",
        model_scale=actor.model_scale)
    motion["reduced_skin_vertices"] = rig.reduced_skin_vertices(surfaces)
    wound_hides = {row["target"].removeprefix("decls/gorewounds/"): row["skin_hides"]
                   for row in visual.receipt["wounds"].values() if row.get("skin_hides")}
    wound_hit_groups = {row["target"].removeprefix("decls/gorewounds/"): row["disable_hit_groups"]
                        for row in visual.receipt["wounds"].values() if row.get("disable_hit_groups")}
    if parts:
        for part, receipt in zip(parts, motion["render_parts"], strict=True):
            receipt["wound_hides"] = render_parts.visible_groups(part, wound_hides)
            receipt["wound_masks"] = render_parts.wound_masks(receipt, visual.receipt["wounds"])
        wound_hides = motion["render_parts"][0]["wound_hides"]
        from mounts.doom_dark_ages.darkages import pose_assets
        program = pose_assets.write_program(catalog, folder, member.flat("body_pose_data"), model, parts)
        if program:
            pose_assets.write_actor_binding(folder, member, program)
            motion["simulated_pose"] = program
    behavior = combat.emit_combat(folder, salt, plan, projectile_refs=projectiles, damage_refs=damage_refs,
                                  projectile_report=shots, member=member, pain_selection=motion.get("pain_selection", {}),
                                  twitch_response=motion.get("twitch_selection", {}).get("damage_response"),
                                  effect_cues=visual.effect_cues,
                                  wound_hides=wound_hides, wound_hit_groups=wound_hit_groups)
    groups = injury.write_damage_groups(catalog, stock, folder, actor, model, presentation.wounds)
    verification = verify_mounted(catalog, model, folder, motion, visual.receipt,
                                  plan.coverage.get("parry_equipment_fx"), presentation, shots, source_surfaces=surfaces,
                                  model_scale=actor.model_scale)
    for name, child in plan.coverage.get("summoned_actors", {}).items():
        if "verification" in child:
            record_summoned(verification, name, child.pop("verification"))
    require_consistent(verification)
    editable = entity.find("edit", "actorEditable")
    editable.ensure("entityDamageComponent").set("entityDamage", quote("decls/entitydamage/body"))
    if motion.get("twitch_pain"):
        entity.find("edit", "aiEditable").ensure("death").set("declTwitchPain", quote(motion["twitch_pain"]))
    tile_path = folder / "editor/templates/encounter.decl"
    tile = parse(tile_path.read_text(encoding="utf-8"))
    effects.apply_audio(entity, tile, audio, stock_actor=stock_actor)
    if visual.actor_fx and not parts:
        tile.find("edit", "fxInfo").set("fxDecl", quote(visual.actor_fx))
    tile_path.write_text(write(tile), encoding="utf-8", newline="\n")
    settings = chassis.apply_actor_settings(catalog, chain, entity, skeleton, effects.tags(model),
                                            folder, motion=motion, executions=executions)
    if executions:
        from mounts.doom_dark_ages.darkages.wound_skin import CopiedSkin
        transfer = ({w["source"] for w in visual.receipt["wounds"].values() if w["status"] == "wound-geometry"},
                    CopiedSkin(surfaces.copy_skin_draws, surfaces.copy_skin_hides))
        settings["player_interactions"]["assets"] = write_sync_assets(catalog, folder, executions=executions,
                                                                      salt=salt, sound_refs=audio.sound_refs,
                                                                      material_refs=materials, wound_transfer=transfer)
    return {"animation": motion, "combat": behavior, "projectiles": shots, "damage_groups": groups,
            "materials": surfaces.tiles.receipt,
            "audio": audio.receipt, "presentation": visual.receipt, "verification": verification,
            "actor_settings": settings}, visual


def _full_native(catalog, stock, folder, pack_salt, model_name, model, skeleton, surfaces, materials, actor, chain, entity, host, source_edit, presentation, member, bindings, parts=()):
    from pathlib import Path
    from shutil import copyfile
    from mounts.doom_dark_ages.darkages import actor_lifecycle_fx, gibs, summon_charge, summoned_actors, summons
    from mounts.doom_dark_ages.darkages.brain import LuaFields, _lua
    from mounts.doom_dark_ages.darkages.verification import verify_summoned
    from mounts.sdk.doom2016.decls.build import block

    salt = member.engine_prefix(pack_salt)
    native = StockText(stock)
    profile = summons.child_profile(catalog, chain[0])
    source_death = source_edit.find("aiEditable", "death") or block("death")
    comp = inherited(catalog, "aicomponent_lostsoul", profile["component"])
    defused = [unquote(r.value) for r in summoned_actors.items(comp.find("defusedConfig", "damageTypes"))]
    damage_refs, _, shots = combat.write_damage_projectiles(
        catalog, folder, {profile["suicide"], profile["explosion_damage"], *defused}, (), salt=salt)
    lifecycle = actor_lifecycle_fx.schedules(catalog, presentation, profile["flight"])
    logic_events = {a["source"] for flows in lifecycle.values() for f in flows for a in f.get("sounds", ())}
    audio = effects.write_audio(catalog, presentation, folder, pack_salt, member=member,
                                logic_events=logic_events, damage_refs=damage_refs)
    sounds = {key: actor_lifecycle_fx.sound_actions(folder, flows, audio.sound_refs) for key, flows in lifecycle.items()}
    death_flow = lifecycle.pop("death", ())
    visual = effects.write_presentation(catalog, presentation, folder, salt, model, skeleton, surfaces, audio,
                                        lifecycle=lifecycle, wound_damage=bindings.wound_damage, model_scale=actor.model_scale,
                                        stock=stock)
    if death_flow:
        cue, audit = actor_lifecycle_fx.death_effect(catalog, folder, death_flow)
        if cue:
            visual.effect_cues["death"] = cue
        visual.receipt["death_effects"] = audit
    for key, actions in sounds.items():
        if actions:
            visual.effect_cues[key] = [*visual.effect_cues.get(key, ()), *actions]
    folder.with_name(folder.name + ".gore-expected.json").write_text(
        json.dumps(visual.gore_expected, indent=2) + "\n", encoding="utf-8")
    edit = entity.get("edit")
    if visual.gore_graph:
        edit.ensure("goreComponent").set("goreGraph", quote(visual.gore_graph))
    gibs.bind_actor_figure(folder, edit, member.asset("actor"), visual.receipt["actor_ragdoll"])
    if visual.actor_fx:
        edit.set("fxDecl", quote(visual.actor_fx))
    motion = animation.write_full_animation(
        catalog, model_name, folder, salt, rig.skeleton_crc(skeleton),
        source_web=actor.animation_web, mesh_kits=effects.md6_gore_kits(presentation, surfaces),
        parts=parts, surface_kits=surfaces.kits, source_behavior=actor.behavior,
        twitch_pain=actor.twitch_pain if source_death.scalar("enableTwitchPain") != "false" else None,
        damage_refs=damage_refs, entity_damage=actor.entity_damage,
        presentation_commands={**audio.commands, **visual.commands},
        ragdoll_pose="animations/body_bind.md6anim" if visual.figure else "",
        model_scale=actor.model_scale)
    summon_charge.bind_web(folder, motion, summon_charge.stock_path(native), profile["flight"])
    motion["reduced_skin_vertices"] = rig.reduced_skin_vertices(surfaces)
    groups = injury.write_damage_groups(catalog, stock, folder, actor, model, presentation.wounds)
    verification = verify_summoned(catalog, chain[0], folder, motion, visual.receipt)
    require_consistent(verification)
    edit.ensure("actorEditable").ensure("entityDamageComponent").set("entityDamage", quote("decls/entitydamage/body"))
    summoned_actors._bind_death(edit.ensure("aiEditable").ensure("death"), source_death, motion.get("twitch_pain"))
    if hit_joint := unquote(source_edit.scalar("aiConstants", "defaultHitJoint")):
        if hit_joint not in skeleton.joint_names:
            raise SourceError(f"Default hit joint {hit_joint!r} is absent from {chain[0]}")
        edit.ensure("aiConstants").set("defaultHitJoint", quote(hit_joint))
    if source_edit.scalar("lootDropComponent", "lootDropDataDecl") == "NULL":
        loot = edit.ensure("lootDropComponent")
        loot.set("maxDroppedItems", "0")
        loot.ensure("droppableItems").set("num", "0")
        edit.set("dropRandomLoot", "false")
    explosion, death_info = summoned_actors._explosion(catalog, folder, profile, damage_refs, native, host)
    edit.ensure("aiEditable").ensure("death").set("explosionDecl", quote(explosion))
    soul_info = summoned_actors._soul_component(catalog, folder, profile, damage_refs, native, host, entity)
    tile_path = folder / "editor/templates/encounter.decl"
    tile = parse(tile_path.read_text(encoding="utf-8"))
    effects.apply_audio(entity, tile, audio, stock_actor=host)
    if visual.actor_fx and not parts:
        tile.find("edit", "fxInfo").set("fxDecl", quote(visual.actor_fx))
    tile_path.write_text(write(tile), encoding="utf-8", newline="\n")
    # Standalone native-combat lifecycle script (no-op if a summoner already owns the entity).
    lib = folder / "scripts/lib"
    lib.mkdir(parents=True, exist_ok=True)
    shared_lua = Path(__file__).resolve().parents[2] / "doom_eternal/eternal/lua"
    copyfile(shared_lua / "units.lua", lib / "units.lua")
    for mod_name in ("darkages_fx", "darkages_model_fx", "darkages_summons"):
        copyfile(Path(__file__).with_name("lua") / (mod_name + ".lua"), lib / (mod_name + ".lua"))
    cues = member.values(visual.effect_cues)
    for actions in cues.values():
        for action in actions:
            for guard in [*action.get("guard", []), *action.get("wound_stops", [])]:
                if "wounds" in guard:
                    guard["wounds"] = [member.asset(w) for w in guard["wounds"]]
    payload = LuaFields(flight=profile["flight"], radius=profile["radius"], follow_radius=profile["follow_radius"],
                        charge_offset=profile["charge_offset"], effect_cues=cues)
    (lib / "native_lifecycle_data.lua").write_text("return " + _lua(payload) + "\n", encoding="utf-8")
    entry = (
        'api = 1\n'
        f'owns("entities/{member.asset("actor")}")\n'
        f'local profile = require({_lua(member.flat("native_lifecycle_data"))})\n'
        'local model_fx = require("darkages_model_fx")\n'
        'local env = { now = now, after = after, play = render.play_effect, stop = render.stop_effect,\n'
        '              model_program = model_fx }\n'
        f'require("darkages_summons").bind_standalone({_lua(member.asset("actor"))}, profile, env)\n'
    )
    (folder / "scripts/native_lifecycle.lua").write_text(entry, encoding="utf-8")
    return {"animation": motion, "combat": {"mode": "native", "layer": profile["layer"], "death": death_info,
                                            "component": soul_info},
            "projectiles": shots, "damage_groups": groups, "materials": surfaces.tiles.receipt,
            "audio": audio.receipt, "presentation": visual.receipt, "verification": verification,
            "actor_settings": {"native_profile": profile}}, visual, {
        "member": member, "model": model_name,
        "art_key": summoned_actors._art_key(source_edit, profile["flight"]),
        "actor": actor, "motion": motion, "fx": visual, "audio": audio, "damage": groups,
        "skeleton": skeleton, "profile": profile, "death": death_info, "component": soul_info,
    }


def write_actor(catalog, stock, pkg, folder, salt, *, exchange=False, member=ROOT, shared_units=None, pack_folder=None):
    chain, model_name, _, codex = actor_inheritance(catalog, pkg.source["entity"])
    actor = chassis.read_actor(catalog, chain, require_attack_graph=False)
    if exchange and not actor.attack_graph:
        raise SourceError(f"{chain[0]} has no attack graph for a combat exchange.")
    presentation = None if exchange else effects.read_presentation(catalog, chain[0])
    source_edit = actor_edit(catalog, chain)
    executions = () if exchange else read_executions(catalog, source_edit)
    model, source_rig, surfaces, materials, parts, groups = _write_body(
        catalog, model_name, folder, member.engine_prefix(salt), presentation, executions, actor.entity_damage,
        model_scale=actor.model_scale)
    skeleton = parts[0].skeleton if parts else source_rig
    icon_path = pkg.path.parent / "toybox_icon.png"
    if not icon_path.is_file():
        from mounts.sdk.core import paths as P
        local_icon = P.home() / "icons" / "demons" / pkg.id / "toybox_icon.png"
        if local_icon.is_file():
            icon_path = local_icon
    if icon_path.is_file():
        from PIL import Image
        with Image.open(icon_path) as im:
            portrait = im.convert("RGBA")
    else:
        portrait = codex_portrait(catalog, codex)
    if portrait is not None:
        write_portrait(folder, portrait)
    from mounts.sdk.doom2016.snapmap import traversal
    navigation = None
    if not exchange and not actor.flight_component:
        source_behavior = chassis.source_edit(catalog, "aiBehavior", actor.behavior)
        source_type = unquote(source_behavior.scalar("traversalBehaviors", "traversalMonsterType"))
        navigation = traversal.profile(stock, actor.clip_size, source_type)
    ranged = actor.has_projectile_remaps
    plan = None
    if not exchange and actor.attack_graph:
        plan = combat.read_combat(catalog, chain, actor)
        plan.bind_throws(catalog, model)
        ranged = plan.fights_from_range
    entity, donor_name, host = chassis.write_encounter(folder, stock, actor, portrait=portrait is not None, ranged=ranged,
                                                      name=pkg.name, description=pkg.description,
                                                      navigation=navigation, member_number=member.ordinal,
                                                      skeleton=skeleton, source_skeleton=source_rig)
    shared_record = None
    if exchange:
        visual = None
        report = _exchange(catalog, folder, salt, model_name, model, rig.skeleton_crc(skeleton),
                           actor, pkg.source.get("combat_exchange"), parts)
        meta = {"name": f"{pkg.name} (Combat Exchange)", "description": f"Playable {pkg.name} attack study."}
    elif plan is None:
        report, visual, shared_record = _full_native(
            catalog, stock, folder, salt, model_name, model, skeleton, surfaces, materials,
            actor, chain, entity, host, source_edit, presentation, member, groups, parts)
        shared_record["source_rig"] = source_rig
        meta = {"name": pkg.name, "description": pkg.description}
    else:
        report, visual = _full(catalog, stock, folder, salt, model_name, model, skeleton, surfaces, materials,
                               actor, chain, entity, presentation, executions, member, plan, groups, parts,
                               shared_units=shared_units, pack_folder=pack_folder, stock_actor=host)
        meta = {"name": pkg.name, "description": pkg.description}
    if parts:
        masks = [role["wound_masks"] for role in report["animation"].get("render_parts", ())]
        render_parts.bind_roles(folder, member, parts, role_masks=masks)
    if parts or (not exchange and actor.flight_component):
        tile_path = folder / "editor/templates/encounter.decl"
        tile = parse(tile_path.read_text(encoding="utf-8"))
        from mounts.doom_dark_ages.darkages import render_preview
        report["animation"]["editor_preview"] = render_preview.write(
            catalog, folder, member.engine_prefix(salt), model, source_rig, surfaces, materials, tile,
            flying_actor=source_edit if actor.flight_component else None, presentation=(presentation, visual) if visual else None,
            model_scale=actor.model_scale)
        tile_path.write_text(write(tile), encoding="utf-8", newline="\n")
        if not exchange:
            record_preview(catalog, model, folder, report["animation"], report["verification"])
    if actor.flight_component:
        report["flight"] = chassis.write_flight(folder, catalog, actor, entity, report["animation"]["web"])
        report["traversal"] = {"mode": "flight", "profile": traversal.NONE, "monster": traversal.NONE,
                               "aas": unquote(entity.scalar("edit", "aiConstants", "movement", "aasName")),
                               "selectors": {}, "unsupported": {}}
    elif navigation and navigation.monster != traversal.NONE:
        from mounts.sdk.doom2016.anim import decltree
        file = folder / (report["animation"]["web"] + ".decl")
        web = decltree.parse_text(file.read_text(encoding="utf-8"))
        model_file = folder / (report["animation"]["model"] + ".decl")
        md = decltree.parse_text(model_file.read_text(encoding="utf-8"))
        def clip_path(name):
            return (folder / name).with_suffix(".bmd6anim")
        def write_clip(name, body):
            path = clip_path(name)
            if path.exists():
                if path.read_bytes() != body:
                    raise ValueError(f"Different animation already exists at {name}")
                return
            path.write_bytes(body)
        bindings = traversal.bind(stock, navigation.monster, web, lambda clip: clip_path(clip).read_bytes(), md,
                                  write_clip)
        file.write_text(decltree.write(web), encoding="utf-8")
        model_file.write_text(decltree.write(md), encoding="utf-8")
        report["traversal"] = dict(profile=navigation.monster,
                                   monster=navigation.monster if bindings["selectors"] else traversal.NONE,
                                   aas=navigation.aas, **bindings)
    elif navigation:
        report["traversal"] = dict(profile=traversal.NONE, monster=traversal.NONE, aas=navigation.aas,
                                   selectors={}, unsupported={})
    native_behavior = unquote(host.scalar("edit", "aiEditable", "behaviors", "decl")) if not exchange and plan is None else None
    report["behavior_identity"] = chassis.write_behavior(folder, catalog, actor, entity, report["animation"].get("pain_graph"),
                                                        source_editable=source_edit,
                                                        traversal_type=report.get("traversal", {}).get("monster"),
                                                        native_behavior=native_behavior)
    if shared_record is not None and shared_units is not None:
        shared_record["flight"] = report.get("flight")
        shared_units[chain[0]] = shared_record
    origin, fov = apply_field_of_view(entity.get("edit"), source_edit, host)
    if origin:
        report["behavior_identity"]["field_of_view"] = {"origin": origin, "degrees": float(fov)}
    interactions = report.get("actor_settings", {}).get("player_interactions", {})
    if interactions.get("executions"):
        native = StockText(stock)
        interactions["native"] = sync_host.bind(native, host, entity, folder, interactions["executions"])
        equipment = write_host_mode_assets(native, folder, member.engine_prefix(salt), donor_entity=donor_name,
                    helper_models=interactions["assets"]["helper_models"], presentation=report["presentation"],
                    execution_fit=pkg.target.get("execution_fit"), forward_cast=interactions["native"]["casts"][0])
        sync_host.register(entity, [*interactions["native"]["casts"], *equipment["casts"]],
                           [*interactions["native"]["interactions"], *equipment["interactions"]],
                           host=host if equipment["interactions"] else None)
        interactions["host_equipment"] = equipment
        interactions["native_contact"] = bind_native_contact(native, host, entity, folder, equipment["selector_refs"])
        interactions["stagger"] = sync_host.stagger(native, host, entity, folder, report["animation"])
        meta["animation_events"] = [interactions["assets"]["animation_events"]]
    (folder / "entities/actor.decl").write_text(write(entity), encoding="utf-8")
    for file in folder.rglob("*"):
        path = file.relative_to(folder)
        # Local pyramid proofs do not have engine request names.
        if file.is_file() and path.as_posix() != "mod.json" and path.parts[0] not in {"editor", ".build"}:
            authoring.engine_request(salt, path.as_posix())
    report.update(actor=chain[0], graph=actor.attack_graph, health=chassis.scale_health(actor.health),
                  source_health=actor.health, model_scale=actor.model_scale, salt=salt)
    return meta, report


def emit_actor(adapter, pkg, destination, *, exchange=False):
    destination = paths.output_path(destination)
    stock = StockIndex(resolve_local_path("DOOM_INSTALL"))
    suffix = ".exchange.json" if exchange else ".emit.json"
    sidecars = (suffix,) if exchange else (suffix, ".gore-expected.json")
    with adapter.open_package(pkg) as catalog, cachefs.build_directory(destination, "mod.json", sidecars=sidecars) as folder:
        old = modjson.read_existing(destination)
        salt = modjson.folder_salt(old) or modjson.new_salt(modjson.store_salts())
        meta, report = write_actor(catalog, stock, pkg, folder, salt, exchange=exchange)
        from mounts.doom_dark_ages.darkages.pack import join_children
        join_children(folder, folder, ROOT, stock)
        modjson.write_sources(folder, meta, salt)
        folder.with_name(folder.name + suffix).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if not exchange:
        print(summary(report["verification"]))
    return salt


def emit_exchange(adapter, pkg, destination):
    return emit_actor(adapter, pkg, destination, exchange=True)
