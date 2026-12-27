"""Emit private actors reached by source summon events, sharing inherited presentation."""

from mounts.sdk.core.decl.decltext import fmt, parse, quote, unquote, write
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import animation, chassis, effects, gibs, injury, rig, summon_charge
from mounts.doom_dark_ages.darkages.extract import actor_inheritance
from mounts.doom_dark_ages.darkages.projectiles import inherited, _save
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit, items
from mounts.sdk.doom2016.decls.build import block, kv
from mounts.sdk.doom2016.snapmap import stock as S
from mounts.sdk.doom2016.units import metres_to_units


def _art_key(edit, routes):
    shared = edit.copy()
    for group, field in (("aiConstants", "componentList"), ("aiEditable", "death")):
        if section := shared.get(group):
            if field == "death" and (death := section.get(field)):
                death.remove("explosionDecl")
            else:
                section.remove(field)
    # Charge animations and graph events can change the art of otherwise identical actors.
    cues = tuple((mode, route["animation"], tuple(map(tuple, route.get("entry_events", ()))))
                 for mode, route in sorted(routes.items()))
    return write(shared), cues


def _bind_death(target, source, twitch):
    for field in ("canBecomeInjured", "useDeathAnims"):
        if (value := source.scalar(field)) is not None:
            target.set(field, value)
    if (delay := source.scalar("death_removalDelayMS")) is not None:
        target.set("removeTime", delay)
    target.set("declTwitchPain", quote(twitch) if twitch and source.scalar("enableTwitchPain") != "false" else "NULL")


def _art(catalog, stock, directory, member, salt, chain, actor, model_name, source_death, routes):
    from mounts.doom_dark_ages.darkages import actor_lifecycle_fx
    from mounts.doom_dark_ages.darkages.playable import _write_body

    v = effects.read_presentation(catalog, chain[0])
    prefix = member.engine_prefix(salt)
    model, source_rig, surfaces, _, parts, groups = _write_body(catalog, model_name, directory, prefix, v, (), actor.entity_damage)
    skeleton = parts[0].skeleton if parts else source_rig
    lifecycle = actor_lifecycle_fx.schedules(catalog, v, routes)
    logic_events = {a["source"] for flows in lifecycle.values() for f in flows for a in f.get("sounds", ())}
    audio = effects.write_audio(catalog, v, directory, salt, member=member, logic_events=logic_events)
    sounds = {key:actor_lifecycle_fx.sound_actions(directory,flows,audio.sound_refs) for key,flows in lifecycle.items()}
    death = lifecycle.pop("death", ())
    fx = effects.write_presentation(catalog, v, directory, prefix, model, skeleton, surfaces, audio, lifecycle=lifecycle,
                                    wound_damage=groups.wound_damage, stock=stock)
    if death:
        cue, audit = actor_lifecycle_fx.death_effect(catalog, directory, death)
        if cue:
            fx.effect_cues["death"] = cue
        fx.receipt["death_effects"] = audit
    for key, actions in sounds.items():
        if actions:
            fx.effect_cues[key] = [*fx.effect_cues.get(key, ()), *actions]
    motion = animation.write_full_animation(catalog, model_name, directory, prefix, rig.skeleton_crc(skeleton),
        source_web=actor.animation_web, source_behavior=actor.behavior, entity_damage=actor.entity_damage,
        mesh_kits=effects.md6_gore_kits(v, surfaces),
        twitch_pain=actor.twitch_pain if source_death.scalar("enableTwitchPain") != "false" else None,
        parts=parts, surface_kits=surfaces.kits,
        presentation_commands={**audio.commands, **fx.commands},
        ragdoll_pose="animations/body_bind.md6anim" if fx.figure else "")
    motion["reduced_skin_vertices"] = rig.reduced_skin_vertices(surfaces)
    damage = injury.write_damage_groups(catalog, stock, directory, actor, model, v.wounds)
    return motion, fx, audio, damage, skeleton, source_rig


def _explosion(catalog, folder, profile, damage_refs, native, host):
    from mounts.doom_dark_ages.darkages.impact_fx import _decal_material
    source = inherited(catalog, "explosion", profile["explosion"])
    damage_ref = damage_refs[profile["explosion_damage"]]
    host_explosion = unquote(host.scalar("edit", "aiEditable", "death", "explosionDecl"))
    if host_explosion and native.has("explosion/" + host_explosion):
        host_damage = unquote(native.merged("explosion/" + host_explosion).scalar("edit", "explosionDamage"))
        if host_damage and native.has("damage/" + host_damage):
            damage = parse((folder / (damage_ref + ".decl")).read_text(encoding="utf-8"))
            if parent := native.tree("damage/" + host_damage).scalar("inherit"):
                damage.set("inherit", parent)
            gore = inherited(catalog, "damage", profile["explosion_damage"]).scalar("declGoreBehavior")
            if gore and native.has("gorebehavior/" + unquote(gore)):
                damage.find("edit", "damageParms").set("declGoreBehavior", gore)
            _save(folder, damage_ref, damage)
    emitter = unquote(source.scalar("fxEntityDef"))
    effect = unquote(inherited(catalog, "entityDef", emitter).scalar("fxEffect"))
    rows = items(inherited(catalog, "fx", effect).get("editEvents"))
    events, omitted = block("editEvents"), []
    for row in rows:
        kind = unquote(row.scalar("type"))
        if kind == "FX_DESTRUCTIBLE":
            conditions = [unquote(q.value) for q in items(row.get("startCondition"))]
            if (conditions == ["FX_BURN_1_START"] and source.scalar("numFires") == "0"
                    and float(source.scalar("fireDuration")) == 0):
                omitted.append({"source": unquote(row.scalar("destructibleParms", "destructible")),
                                "cause": "burn stage with zero fires and zero fire duration"})
                continue
            raise SourceError(f"Active explosion destructible requires a DOOM 2016 breakable binding: {effect}")
        if kind != "FX_DECAL":
            raise SourceError(f"Unhandled {kind} in summoned actor's source explosion {effect}")
        target = row.copy()
        for field in ("duration", "delayMin", "delayMax", "fadeOutTime", "fadeInTime"):
            if value := row.scalar(field):
                target.set(field, fmt(float(value) / 1000))
        parms = target.get("decalParms")
        material = unquote(parms.scalar("decalMtr"))
        parms.set("decalMtr", quote(_decal_material(catalog, folder, material)[0]))
        parms.set("depth", fmt(metres_to_units(float(parms.scalar("depth")))))
        target.set("size", fmt(metres_to_units(float(row.scalar("size")))))
        target.key = f"item[{len(events.children)}]"
        events.children.append(target)
    events.children.insert(0, kv("num", str(len(events.children))))
    fx_name, burner = "effects/summons/" + effect, "entities/summons/" + emitter
    _save(folder, fx_name, block("", block("edit", events)))
    _save(folder, burner, block("", kv("inherit", quote("func/fx")), block("edit", kv("fxEffect", quote(fx_name)))))
    explosion = "decls/explosion/" + profile["explosion"]
    edit = source.copy()
    edit.key = "edit"
    edit.set("fxEntityDef", quote(burner))
    edit.set("explosionDamage", quote(damage_ref))
    _save(folder, explosion, block("", edit))
    return explosion, {"source": profile["explosion"], "decl": explosion, "damage": profile["explosion_damage"],
                       "effect": effect, "emitter": burner, "inactive": omitted}


def _soul_component(catalog, folder, profile, damage_refs, native, host, entity):
    from mounts.doom_dark_ages.darkages.components import _slots

    slot = f"ptr[{_slots()['AICOMPONENT_LOSTSOUL']}]"
    field = ("aiConstants", "components", "ptr", slot)
    donor = unquote(host.scalar("edit", *field, "componentDecl"))
    if not donor or not native.has("aicomponent_lostsoul/" + donor):
        raise SourceError("The target chassis has no native Lost Soul component.")
    source = inherited(catalog, "aicomponent_lostsoul", profile["component"])
    target = block("edit", kv("suicideDecl", quote(damage_refs[profile["suicide"]])))
    stock_damage = unquote(native.merged("aicomponent_lostsoul/" + donor).scalar("edit", "suicideDecl"))
    if not stock_damage or not native.has("damage/" + stock_damage):
        raise SourceError(f"The native component {donor} has no configured suicide damage.")
    suicide = damage_refs[profile["suicide"]]
    damage = parse((folder / (suicide + ".decl")).read_text(encoding="utf-8"))
    damage.set("inherit", quote(stock_damage))
    _save(folder, suicide, damage)
    adjustment = target.ensure("chargeDestinationOffset")
    for axis, amount in profile["charge_offset"].items():
        adjustment.set(axis, fmt(amount))
    if distance := source.scalar("maxDistanceToCharge"):
        target.set("minDistanceToCharge", fmt(metres_to_units(float(distance))))
    if tag := source.get("impulseTagName"):
        target.children.append(tag.copy())
    defused = source.get("defusedConfig")
    rows = [unquote(r.value) for r in items(defused.get("damageTypes"))]
    if any(name not in damage_refs for name in rows):
        raise SourceError(f"Unknown defusing damage on {profile['component']}: {rows}")
    dst = target.ensure("defusedConfig")
    dst.set("gibGoreName", defused.scalar("gibGoreName", default='""'))
    dst.ensure("damageTypes").set("num", str(len(rows)))
    for i, name in enumerate(rows):
        dst.get("damageTypes").set(f"item[{i}]", quote(damage_refs[name]))
    delayed = source.get("delayedExplosionConfig")
    for field_name in ("shootAngle", "impulseDuration", "detonationDelayAfterImpulse", "maxSpeed", "acceleration"):
        if value := delayed.scalar(field_name):
            if field_name in ("maxSpeed", "acceleration"):
                target.ensure("delayedExplosionConfig").set(field_name, fmt(metres_to_units(float(value))))
            else:
                target.ensure("delayedExplosionConfig").ensure(field_name).set("value", value)
    name = "decls/aicomponent_lostsoul/" + profile["component"]
    _save(folder, name, block("", kv("inherit", quote(donor)), target))
    segment = entity.get("edit")
    for key in field:
        segment = segment.ensure(key)
    segment.set("componentDecl", quote(name))
    return {"source": profile["component"], "native": name, "defused_by": rows,
            "delayed_weapon_damages": "native co-op weapon declarations from " + donor}


def write_children(catalog, stock, folder, salt, member, profiles, damage_refs, *, shared_units=None, pack_folder=None):
    from mounts.doom_dark_ages.darkages.pack import child_staging
    from mounts.doom_dark_ages.darkages.summons import actor_paths
    from mounts.doom_dark_ages.darkages.verification import require_consistent, verify_summoned

    names = actor_paths({k: {"actor": k} for k in profiles})
    donors = S.read(stock).values()
    native = S.StockText(stock)
    charge_path = summon_charge.stock_path(native)
    art, report = {}, {}
    shared_units = shared_units or {}
    for name in sorted(profiles):
        chain, model_name, _, _ = actor_inheritance(catalog, name)
        source = actor_edit(catalog, chain)
        source_death = source.find("aiEditable", "death") or block("death")
        actor = chassis.read_actor(catalog, chain, require_attack_graph=False)
        faction = actor.faction.casefold().replace("_", "")
        hosts = [d for d in donors if d.faction_name and d.faction_name.casefold().replace("_", "") == faction]
        if len(hosts) != 1 or not actor.flight_component:
            raise SourceError(f"Unknown native flying summon chassis for {name} ({actor.faction}).")
        donor = hosts[0].entitydef
        host = native.merged("entitydef/" + donor)
        behavior = unquote(host.scalar("edit", "aiEditable", "behaviors", "decl"))
        layer = unquote(native.merged("aibehavior/" + behavior).scalar("edit", "aiFSMManagerDeclLayersConfig"))
        if layer != "lostsoul":
            raise SourceError(f"The flying summon chassis {donor} has no native Lost Soul combat layer.")
        stem = name.rsplit("/", 1)[-1]
        profile = profiles[name]
        key = (model_name, _art_key(source, profile["flight"]))
        shared_match = next(
            ((anc, shared_units[anc]) for anc in chain
             if anc in shared_units and (shared_units[anc]["model"], shared_units[anc]["art_key"]) == key),
            None,
        )
        if shared_match is not None and pack_folder is not None:
            anc, unit = shared_match
            art_member = unit["member"]
            scaled_hp = chassis.scale_health(actor.health)
            cues = art_member.values(unit["fx"].effect_cues)
            for actions in cues.values():
                for action in actions:
                    for guard in [*action.get("guard", []), *action.get("wound_stops", [])]:
                        if "wounds" in guard:
                            guard["wounds"] = [art_member.asset(w) for w in guard["wounds"]]
            if name == anc:
                qualified_entity = art_member.author("entities/actor")
                report[name] = {"entity": names[name], "qualified_entity": qualified_entity,
                                "inherited_from": art_member.scope, "donor": donor, "model": model_name,
                                "shared_art": art_member.scope, "health": scaled_hp, "source_health": actor.health,
                                "native_combat_layer": layer, "flight": unit["flight"], "death": unit["death"],
                                "component": unit["component"], "effect_cues": cues}
                continue
            # Inherit directly from the standalone demon unit and write only the differing flight/component decls.
            variant_stage = child_staging(folder, "shared_" + stem)
            body = block("", kv("inherit", quote("entities/actor")), block("edit", block("aiConstants")))
            web_file = pack_folder / art_member.author(unit["motion"]["web"] + ".decl")
            flight = unit["flight"]
            if actor.flight_component != unit["actor"].flight_component:
                flight = chassis.write_flight(variant_stage, catalog, actor, body, unit["motion"]["web"],
                                              name="decls/aicomponent_flight/" + actor.flight_component,
                                              web_path=web_file)
            death = unit["death"]
            soul = unit["component"]
            if profile["explosion"] != unit["profile"]["explosion"] or profile["explosion_damage"] != unit["profile"]["explosion_damage"]:
                for d_key in (profile["explosion_damage"], profile["suicide"]):
                    ref = damage_refs.get(d_key)
                    if ref and (folder / (ref + ".decl")).is_file() and not (variant_stage / (ref + ".decl")).is_file():
                        dest_d = variant_stage / (ref + ".decl")
                        dest_d.parent.mkdir(parents=True, exist_ok=True)
                        dest_d.write_text((folder / (ref + ".decl")).read_text(encoding="utf-8"), encoding="utf-8")
                explosion, death = _explosion(catalog, variant_stage, profile, damage_refs, native, host)
                body.find("edit").ensure("aiEditable").ensure("death").set("explosionDecl", quote(explosion))
            if profile["component"] != unit["profile"]["component"] or profile["charge_offset"] != unit["profile"]["charge_offset"]:
                for d_key in (profile["explosion_damage"], profile["suicide"]):
                    ref = damage_refs.get(d_key)
                    if ref and (folder / (ref + ".decl")).is_file() and not (variant_stage / (ref + ".decl")).is_file():
                        dest_d = variant_stage / (ref + ".decl")
                        dest_d.parent.mkdir(parents=True, exist_ok=True)
                        dest_d.write_text((folder / (ref + ".decl")).read_text(encoding="utf-8"), encoding="utf-8")
                soul = _soul_component(catalog, variant_stage, profile, damage_refs, native, host, body)
            _save(variant_stage, names[name], body)
            for rel_path in variant_stage.rglob("*"):
                if not rel_path.is_file():
                    continue
                rel = rel_path.relative_to(variant_stage).as_posix()
                dest = pack_folder / art_member.author(rel)
                dest.parent.mkdir(parents=True, exist_ok=True)
                if rel_path.suffix == ".decl":
                    dest.write_text(art_member.text(rel_path.read_text(encoding="utf-8"), ()), encoding="utf-8", newline="\n")
                elif not dest.exists():
                    rel_path.replace(dest)
            # Remove variant_stage so join_children does not re-join it under the summoner's namespace.
            for rel_path in sorted(variant_stage.rglob("*"), reverse=True):
                if rel_path.is_file():
                    rel_path.unlink()
                else:
                    rel_path.rmdir()
            variant_stage.rmdir()
            qualified_entity = art_member.author(names[name])
            report[name] = {"entity": names[name], "qualified_entity": qualified_entity,
                            "inherited_from": art_member.scope, "donor": donor, "model": model_name,
                            "shared_art": art_member.scope, "health": scaled_hp, "source_health": actor.health,
                            "native_combat_layer": layer, "flight": flight, "death": death,
                            "component": soul, "effect_cues": cues}
            continue
        checked = None
        if key not in art:
            stage = child_staging(folder, stem)
            motion, fx, audio, damage, skeleton, source_rig = _art(catalog, stock, stage, member.child(stem), salt, chain, actor, model_name,
                                                                   source_death, profiles[name]["flight"])
            summon_charge.bind_web(stage, motion, charge_path, profiles[name]["flight"])
            checked = verify_summoned(catalog, name, stage, motion, fx.receipt)
            require_consistent(checked)
            motion["verified_roles"] = checked["animation_roles"]
            art[key] = stem, stage, motion, fx, audio, damage, skeleton, source_rig
        scope, stage, motion, fx, audio, damage, skeleton, source_rig = art[key]
        if parts := motion.get("render_parts"):
            from mounts.doom_dark_ages.darkages import render_parts
            masks = [render_parts.wound_masks(part, fx.receipt["wounds"]) for part in parts]
            render_parts.bind_roles(stage, member.child(scope), parts, actor=names[name].removeprefix("entities/"),
                                    actor_member=member, role_masks=masks)
        profile = profiles[name]
        available = motion["web_clip_slots"].keys() - motion["web_conversion"]["missing_nodes"].keys()
        for route in profile["flight"].values():
            if route["animation"] not in available:
                raise SourceError(f"{name} cannot play its charge animation {route['animation']}.")
        body = block("", kv("inherit", quote(donor)), block("edit"))
        edit = body.get("edit")
        edit.ensure("renderModelInfo").set("model", quote("meshes/body.md6"))
        constants = edit.ensure("aiConstants")
        constants.ensure("animation").ensure("animWebs").set("animWebs[0]", quote(motion["web"]))
        if hit_joint := unquote(source.scalar("aiConstants", "defaultHitJoint")):
            if hit_joint not in skeleton.joint_names:
                raise SourceError(f"Default hit joint {hit_joint!r} is absent from {name}")
            constants.set("defaultHitJoint", quote(hit_joint))
        health = edit.ensure("aiHealth").ensure("components").ensure("components[0]")
        scaled_hp = chassis.scale_health(actor.health)
        health.set("max", fmt(scaled_hp))
        health.set("starting", fmt(chassis.scale_health(actor.starting_health)))
        chassis.apply_clip_model(edit, actor)
        editable = edit.ensure("actorEditable")
        editable.ensure("entityDamageComponent").set("entityDamage", quote("decls/entitydamage/body"))
        radius_joints = chassis.resolve_radius_joints(actor.radius_joints, skeleton, source_rig)
        joints = editable.ensure("radiusDamageJoints")
        joints.set("num", str(len(radius_joints)))
        for i, joint in enumerate(radius_joints):
            joints.set(f"item[{i}]", quote(joint))
        ai = edit.ensure("aiEditable")
        ai.ensure("behaviors").set("decl", quote("decls/aibehavior/behavior"))
        if fx.gore_graph:
            edit.ensure("goreComponent").set("goreGraph", quote(fx.gore_graph))
        gibs.bind_actor_figure(stage, edit, member.asset(names[name].removeprefix("entities/")), fx.receipt["actor_ragdoll"])
        if fx.actor_fx:
            edit.set("fxDecl", quote(fx.actor_fx))
        _bind_death(ai.ensure("death"), source_death, motion.get("twitch_pain"))
        if source.scalar("lootDropComponent", "lootDropDataDecl") == "NULL":
            loot = edit.ensure("lootDropComponent")
            loot.set("maxDroppedItems", "0")
            loot.ensure("droppableItems").set("num", "0")
            edit.set("dropRandomLoot", "false")
        effects.apply_audio(body, block("", block("edit")), audio, stock_actor=host)
        chassis.write_behavior(stage, catalog, actor, body, motion.get("pain_graph"), source_editable=source,
                               native_behavior=behavior)
        flight = chassis.write_flight(stage, catalog, actor, body, motion["web"],
                                     name="decls/aicomponent_flight/" + actor.flight_component)
        S.apply_field_of_view(edit, source, host)
        # The parent owns this declaration, while its model and sound bank belong to the child.
        body = parse(member.local_text(member.child(scope).text(write(body), ())))
        explosion, death = _explosion(catalog, folder, profile, damage_refs, native, host)
        body.find("edit", "aiEditable").ensure("death").set("explosionDecl", quote(explosion))
        soul = _soul_component(catalog, folder, profile, damage_refs, native, host, body)
        _save(folder, names[name], body)
        cues = member.child(scope).values(fx.effect_cues)
        for actions in cues.values():
            for action in actions:
                for guard in [*action.get("guard", []), *action.get("wound_stops", [])]:
                    if "wounds" in guard:
                        guard["wounds"] = [member.child(scope).asset(w) for w in guard["wounds"]]
        report[name] = {"entity": names[name], "donor": donor, "model": model_name, "shared_art": scope,
                        "health": scaled_hp, "source_health": actor.health, "native_combat_layer": layer,
                        "flight": flight, "death": death, "component": soul,
                        "effect_cues": cues}
        if checked is not None:
            report[name].update(animation=motion, damage_groups=damage, presentation=fx.receipt, audio=audio.receipt,
                                verification=checked)
    return report
