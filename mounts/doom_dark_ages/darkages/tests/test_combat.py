from pathlib import Path
import subprocess

import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import chassis, combat, components
from mounts.doom_dark_ages.darkages.animation import _arguments
from mounts.doom_dark_ages.darkages.member import Member
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.interactions import bind_native_contact
from mounts.doom_dark_ages.darkages.parry import write_equipment_feedback
from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.snapmap.stock import StockText
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.units import metres_to_units
from mounts.sdk.local_paths import lua_env, resolve_local_path

pytestmark = pytest.mark.mounted


def test_native_contact_uses_registered_selector_without_donor_attacks():
    stock = StockText(StockIndex(resolve_local_path("DOOM_INSTALL")))
    host = stock.merged("entitydef/ai/demon/baron_base")
    selector = "syncdeath/playerdeath/baron/front_right_attack"
    with paths.work_directory() as folder:
        actor = parse("{edit={}}")
        assert not bind_native_contact(stock, host, actor, folder, {})
        assert not actor.find("edit", "aiEditable")
        for ref in (selector, "decls/syncinteractions/host/private"):
            result = bind_native_contact(stock, host, actor, folder, {selector:ref})
            graph = unquote(actor.scalar("edit","aiEditable","behaviors","attackGraph"))
            assert graph == result["graph"] and result["sync_hit"] == ref
            body = parse((folder / (graph + ".decl")).read_text()).get("edit")
            assert [(v.key, v.children[0].key, unquote(v.children[0].value)) for v in body.children] == [
                ("object", "syncHit", ref)]


def test_source_layers_clips_and_projectile_replay():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as catalog, paths.work_directory() as root:
        def plan(name):
            chain, *_ = actor_inheritance(catalog, name)
            return combat.read_combat(catalog, chain, chassis.read_actor(catalog, chain))

        knight = plan("ai/heavy/hellknight")
        assert knight.layers == ("common", "hellknight")
        assert knight.repertoire["enabled"] == 46
        assert sum(not row["via"] and bool(row["dest"]) for row in knight.repertoire["entries"]
                   if row["enabled"]) == 5
        baron = plan("ai/superheavy/baron")
        for owner, species, count in ((baron, "baron", 22), (knight, "hellknight", 0)):
            model, _ = model_binding(catalog, f"characters/{species}/base/{species}")
            owner.bind_throws(catalog, parse(model.decode()))
            assert len(owner.coverage.get("parry_windows", {})) == count
        shield = baron.coverage["parry_equipment_fx"]
        assert shield["weapon"] == "weapon/slayer/shield" and shield["entity"] == "weapon_ent/shield"
        by_event = {e["name"]: e for e in shield["events"]}
        success = by_event["Player/On Parry Success"]
        assert success["id"] == 0x1c6c5bd5 and success["graph"] == "weapon/shield_slayer/shield_parry"
        spark = "weapons/shield/shield_parry_success"
        assert spark in success["reachable_particles"] and spark + "_no_ring" in success["reachable_particles"]
        assert spark not in by_event["Player/Start Parry Window"]["reachable_particles"]
        assert "parry_equipment_fx" not in knight.coverage
        for owner, radius in ((baron, 8), (knight, 6)):
            entity = parse("{edit={}}")
            components.install(catalog, root, entity, owner, {})
            inventory = owner.coverage["mounted_components"]
            assert inventory["count"] == 10
            entries = inventory["entries"]
            wave = entries["AICOMPONENT_WAVEBLAST"]
            assert wave["slot"] == 15
            assert len({r["target"].split("/", 2)[2] for r in entries.values() if "target" in r}) == 5
            slots = entity.find("edit", "aiConstants", "components", "ptr")
            for row in entries.values():
                if "target" in row:
                    assert unquote(slots.scalar(f"ptr[{row['slot']}]", "componentDecl")) == row["target"]
            sphere = parse((root / (wave["target"] + ".decl")).read_text()).find(
                "edit", "sphereList", "item[0]", "sphereData")
            assert float(sphere.scalar("radius")) == pytest.approx(metres_to_units(radius))
            assert float(sphere.scalar("speed")) == pytest.approx(metres_to_units(40))
            assert sphere.get("wavefrontDamage") is None
            lead = wave["spheres"][0]["emitters"]["leadEmitter"]
            if owner is baron:
                assert not lead["graphs"] and unquote(sphere.scalar("leadEmitter")) == "func/fx"
            else:
                assert lead["graphs"] == ["ai/impstalker_clearout"]
            assert entries["AICOMPONENT_RAGDOLL_JUGGLE"]["slot"] is None
        assert baron.layers == ("baron",)
        assert (baron.manager["fsms"], baron.manager["states"], baron.manager["links"]) == (28, 218, 340)
        assert (baron.repertoire["authored"], baron.repertoire["enabled"]) == (58, 44)
        assert baron.repertoire["combos"]["first_right"] == ["second_left"]
        assert len(baron.remaps) == 6
        cmd = (("str", '"throw_king"'), ("projectile", '"projectile/ai/baron/projectile_king"'),
               ("str", '""'), ("str", '"kingProjectile"'), ("aimPoint_t", '"AIMPOINT_HEAD"'))
        cue = baron.event_mapper("throw", "ae_throwProjectileFromTagStoreInBB", 4.96468878, cmd)
        assert baron.event_mapper("throw", "ae_throwProjectileFromTagStoreInBB", 4.96468878, cmd) == cue
        folder = paths.io_path(root / "generated;mod")
        write_equipment_feedback(catalog, StockText(StockIndex(resolve_local_path("DOOM_INSTALL"))), folder, shield)
        source = success["baseline"]
        target = source["target"]
        assert source["tag"] == "shield_center" and source["cooldown"] == .3 and source["surface"] == "defender equipment"
        assert source["particle"] == "weapons/shield/shield_parry_success" and target["lifetime"] == 1.55
        assert target["emitter"].startswith("entities/") and shield["feedback"]["effect"] == target["emitter"]
        emitter = parse((folder / (target["emitter"] + ".decl")).read_text())
        assert unquote(emitter.scalar("edit", "fxEffect")) == target["effect"]
        native = parse((folder / (target["effect"] + ".decl")).read_text()).find("edit","editEvents")
        assert sum(r.scalar("type") == '"FX_LIGHT"' for r in native.children if r.is_block) == 2
        assert set(shield["feedback"]["joints"]) >= {"weapon_left", "lefthandattach"}
        assert shield["feedback"]["forward_offset"] == pytest.approx(-.0026 / .01905)
        anchor = source["first_person_placement"]
        assert (anchor["tag"], anchor["joint"], anchor["camera_joint"]) == ("fx_shield", "world_attach_part01_lf", "camera")
        assert anchor["web"] == "animweb/player/fp_hands" and anchor["state"] == "shield_charge_buildup_idle"
        assert set(anchor["poses"]) == {"reanimator", "stance_launcher_shield", "stance_plasma_shield",
                                      "stance_rail_spike_gun_shield", "stance_skullcrusher_shield", "stance_ss_shield"}
        assert all(pair["hands"].endswith("/shield_charge_cycle__doomslayer_1p.md6anim")
                   and pair["shield"].endswith("/shield_charge_cycle__shield_1p.md6anim")
                   for pair in anchor["poses"].values())
        assert anchor["hands_fov_scale"] == pytest.approx(.86)
        view = shield["feedback"]["view_pose"]
        assert view["position"] == pytest.approx([35.12531, 3.18305, -21.18582], abs=.0001)
        assert view["forward"] == pytest.approx([.900949, -.083359, .425842], abs=.00001)
        empty, = [r for r in target["stages"] if r["stage"] == "sonic_boom6"]
        empty_source = parse(empty["source_stage"])
        assert empty["source_material"] == empty_source.scalar("systemProperties", "material") == "NULL"
        assert empty_source.scalar("systemProperties", "cpuSpawnRate", "baseValue") == "1"
        assert empty_source.scalar("systemProperties", "lifeTime", "baseValue") == "1.5"
        drawn = {row["stage"] for row in target["stages"] if row["status"] == "native-particle"}
        assert {"sparks_", "lightning", "sonic_boom", "sonic_boom1", "sonic_boom2", "sonic_boom7"} == drawn
        assert set(anchor["gun_particle_stages"]) == drawn | {"sonic_boom6"}
        target_particle = next(r["target_particle"] for r in target["stages"] if r["stage"] == "sparks_")
        sprite_rows = parse((folder / (target_particle + ".decl")).read_text()).find("edit", "stages")
        counts = {unquote(r.scalar("stageName")): int(r.scalar("systemProperties", "totalParticles"))
                  for r in sprite_rows.children if r.is_block}
        assert all(r.scalar("systemProperties", "drawNear") == "true" for r in sprite_rows.children if r.is_block)
        stock = StockText(StockIndex(resolve_local_path("DOOM_INSTALL")))
        first_person = stock.tree("particle/player/demon/cacodemon/mp_cacodemon_idle_upper_1st")
        assert first_person.find("edit", "stages", "item[0]").scalar("systemProperties", "drawNear") == "true"
        assert counts == {"sparks_": 100, "sparks_~0": 100, "lightning": 30, "sonic_boom1": 1,
                          "sonic_boom": 1, "sonic_boom2": 1, "sonic_boom7": 1}
        pulse = next(r for r in native.children if r.is_block and r.scalar("name") == '"lights/gaus"')
        assert [float(pulse.scalar("color", k)) for k in "xyzw"] == pytest.approx([.351064265,1,.129564986,1])
        assert float(pulse.scalar("duration")) == .25 and float(pulse.scalar("lightParms","intensity")) == 7
        damage, shots, report = combat.write_damage_projectiles(catalog, folder, {"damage/ai/baron/melee",
                                                                                  "damage/ai/baron/groundsmash"},
                                                               baron.projectiles, salt="proof001")
        assert len(shots) == 14 and len(report["grids"]) == 7 and len(report["curves"]) == 11
        assert not knight.coverage["ranged_releases"]
        releases = baron.coverage["ranged_releases"]
        shot_routes = {node.removeprefix(baron.web + "/"): rows[0]["projectile"] for node, rows in releases.items()}
        assert all(len(rows) == 1 and rows[0]["projectile"] in shots for rows in releases.values())
        cursed = "projectile/ai/baron/cursed_fireball_grid_parent"
        def damage_parms(name):
            return parse((folder / (damage["damage/ai/" + name] + ".decl")).read_text()).find("edit", "damageParms")

        for name, amounts in {"baron/cursed_fireball_absorb": (0, 0), "baron/cursed_fireball": (40, 40),
                              "baron/projectile": (40, 40), "baron/projectile_absorb": (40, 40),
                              "baron/projectile_king": (50, 50), "baron/projectile_king_splash": (0, 25),
                              "baron/projectile_splash": (0, 0), "vagary/shmup_projectile": (35, 35)}.items():
            parms = damage_parms(name)
            assert tuple(float(parms.scalar(field)) for field in ("minDamage", "maxDamage")) == amounts
            assert parms.scalar("playerDamageScale") == ("0" if amounts == (0, 0) else "1")
        splash = damage_parms("baron/projectile_splash")
        for field in ("radius", "radiusInner"):
            assert float(splash.scalar(field)) == pytest.approx(metres_to_units(.019), abs=1e-6)
        assert float(splash.scalar("expansionSpeed")) == pytest.approx(metres_to_units(57.15))
        ground = damage_parms("baron/groundsmash")
        assert float(ground.scalar("radius")) == pytest.approx(metres_to_units(7))
        assert float(ground.scalar("radiusInner")) == pytest.approx(metres_to_units(9))
        for source in ("cursed_fireball", "cursed_fireball_b", "cursed_fireball_grid_parent", "projectile_absorb"):
            ref = "projectile/ai/baron/" + source
            in_metres = .8 if source == "projectile_absorb" else 1.
            native = parse((folder / (shots[ref] + ".decl")).read_text()).find("edit", "notHitscanInfo")
            assert float(native.scalar("physicsProperties", "playerClipRadius")) == pytest.approx(metres_to_units(in_metres))
            assert report["collision"][ref]["player_clip_radius"]["source_metres"] == pytest.approx(in_metres)
        native = parse((folder / (shots[cursed] + ".decl")).read_text()).get("edit")
        assert unquote(native.scalar("damageDecl")) == damage["damage/ai/baron/cursed_fireball_absorb"]
        assert report["grids"][cursed]["gridSpaceAttributeTable"][0]["explodeParentOnMyExplosion"]
        stock_visual = stock.tree("damage/damage/zion/firearm/mp/tesla_rocket_visual").find("edit", "damageParms")
        assert all(float(stock_visual.scalar(k)) == 0 for k in ("minDamage", "maxDamage", "playerDamageScale"))
        assert {node for node, shot in shot_routes.items() if shot == cursed} == {
            "hands_throw/lefthand", "hands_throw/righthand", "hands_throw/throw_left", "hands_throw/throw_right"}
        assert len(shot_routes) == 8
        assert {k.rsplit("/", 1)[-1] for k in shots if "cursed_fireball" in k} == {
            "cursed_fireball_grid_parent", "cursed_fireball", "cursed_fireball_b"}
        assert all(i["explodeParentOnMyExplosion"] for i in report["grids"][cursed]["gridSpaceAttributeTable"])
        presentation = report["presentation"]
        parent = presentation["projectile_ent/ai/baron/cursed_fireball_grid_parent"]
        assert [r["phase"] for r in parent["inputs"]] == ["travel", "impact"]
        assert parent["lights"][0]["source"]["radius"] == pytest.approx([4.37] * 3)
        assert parent["inputs"][1]["color"] == pytest.approx([0, .996378958, 0, 1])
        for suffix, angle, lateral in (("", "pitch", -.45), ("_b", "yaw", .45)):
            child = presentation["projectile_ent/ai/baron/cursed_fireball" + suffix]
            commands = parse((folder / (child["fx_decl"] + ".decl")).read_text()).find("edit", "editEvents")
            particle = next(r for r in commands.children if unquote(r.scalar("name")) == "character/baron/baron_chaos_child_01")
            assert float(particle.scalar("rotOffsetAngles", angle)) == pytest.approx(180)
            assert float(particle.scalar("offset", "y")) == pytest.approx(metres_to_units(lateral))
            assert particle.scalar("localOffset") == "true"
        for suffix, impact in (("absorb", "witch/parryable_projectile_impact"),
                               ("reflected", "hellknight/hellknight_impact_reflected")):
            projectile = presentation["projectile_ent/ai/baron/projectile_" + suffix]
            assert [(r["phase"], r["particle"]) for r in projectile["inputs"]] == [
                ("travel", "character/battleknight/axe_linear_projectile"),
                ("travel", "character/battleknight/axe_projectile_trail"), ("impact", "character/" + impact)]
        incoming = presentation["projectile_ent/ai/baron/projectile_absorb"]["render_model"]
        returned = presentation["projectile_ent/ai/baron/projectile_reflected"]["render_model"]
        assert incoming["hidden"] and incoming["material_remaps"][""] == "textures/common/nodraw"
        assert returned["source_model"] == "weapons/axe/base/axe"
        geometry = bmodel.parse_surfaces((folder / Path(returned["target"]).with_suffix(".bmodel")).read_bytes())
        assert sorted(s["ni"] // 3 for s in geometry["surfaces"]) == [164, 1376, 1706]
        for surface in geometry["surfaces"]:
            material = surface["material"].decode().removeprefix("mods/proof001/")
            assert (folder / "materials" / (material + ".decl")).is_file()
        blade = returned["materials"]["models/monsters/marauder/marauder_axe_blade"]
        assert blade["color"] == [0, 1, 0] and blade["gain"] == 30
        flight = parse((folder / (shots["projectile/ai/baron/projectile_reflected"] + ".decl")).read_text())
        entity = unquote(flight.scalar("edit", "notHitscanInfo", "entityDef"))
        assert unquote(parse((folder / (entity + ".decl")).read_text()).scalar("edit", "renderModelInfo", "model")) == returned["target"]
        assert len(presentation["projectile_ent/ai/cacodemon/bile_spread_shot"]["inputs"]) == 2
        sphere = presentation["projectile_ent/ai/cacodemon/bile_spread_shot"]["render_model"]
        assert sphere["triangles"] == 2208 and sphere["mesh"].endswith("blockout_sphere_a.lwo")
        draw, = bmodel.parse_surfaces((folder / Path(sphere["target"]).with_suffix(".bmodel")).read_bytes())["surfaces"]
        assert draw["ni"] == 6624 and draw["bmax"] == pytest.approx([metres_to_units(.5)] * 3)
        assert not presentation["projectile_ent/ai/baron/king_fireball_grid_parent"]["graphs"]
        event_map = parse(model_binding(catalog, "characters/baron/base/baron")[0].decode()).find("edit", "animEvents", "animEventMap")
        for route in releases.values():
            r = route[0]
            frames = event_map.find('"' + r["clip"] + '"', "eventMap")
            row = next(row for row in frames.children if unquote(row.scalar("eventHandle")) == r["command"] and
                       float(row.scalar("details", "frameNum", default="0")) == r["frame"])
            baron.event_mapper(r["clip"], r["command"], r["frame"], _arguments(row))
        assert report["unresolved_curves"] == []
        collision = report["collision"]
        carrier = collision["projectile/ai/baron/king_fireball_grid_parent"]
        ordinary = collision["projectile/ai/baron/projectile"]
        green = collision["projectile/ai/baron/projectile_absorb"]
        assert "CONTENTS_PROJECTILE" in carrier["source_shape_mask"].split()
        assert all("CONTENTS_PROJECTILE" not in row["source_shape_mask"].split() for row in (ordinary, green))
        assert green["canParry"] and not ordinary.get("canParry")
        assert baron.component["parry"]["maxValue"] == 750
        receipt = report["parry"]
        assert receipt["projectile_swaps"]["projectile/ai/baron/projectile_absorb"] == "projectile/ai/baron/projectile_reflected"
        assert receipt["credits"]["damage/ai/baron/melee_parried"]["parryMeterValue"] == 250
        assert receipt["credits"]["damage/ai/baron/projectile_reflected"]["parryMeterValue"] == 400
        assert receipt["reflected_damage"]["damage/ai/acolyte/fireball_reflected"]
        assert receipt["credits"]["damage/ai/acolyte/fireball_reflected"]["parryMeterValue"] == 500
        assert "damage/ai/acolyte/fireball_reflected" not in damage
        assert "damage/ai/baron/melee_parried" not in receipt["reflected_damage"]
        assert all("overrideDefaultClipMask" not in row["projectile_flags"] for row in collision.values())
        for path in shots.values():
            shot = parse((folder / (path + ".decl")).read_bytes().decode())
            entity = unquote(shot.scalar("edit", "notHitscanInfo", "entityDef"))
            assert entity.startswith("entities/") and (folder / (entity + ".decl")).is_file()
            body = parse((folder / (entity + ".decl")).read_text())
            assert unquote(body.scalar("edit", "projectileDecl")) == path
        dmg = parse((folder / (damage["damage/ai/baron/melee"] + ".decl")).read_bytes().decode())
        assert dmg.scalar("edit", "damageParms", "minDamage") == "45"
        assert any(v["fx_decl"] for v in report["presentation"].values())
        web = folder / "decls/animweb/body.decl"
        web.parent.mkdir(parents=True)
        web.write_bytes(catalog.body(catalog.find("animweb", baron.web)))
        with pytest.raises(SourceError, match="unbuilt projectile"):
            combat.emit_combat(folder, "proof001", baron,
                               projectile_refs={k:v for k,v in shots.items() if k != cursed}, damage_refs=damage)
        member = Member("second")
        combat.emit_combat(folder, "proof001", baron, projectile_refs=shots, damage_refs=damage,
                           projectile_report=report, member=member, wound_hit_groups={"wounds/armor": ["shell"]})
        data = (folder / "scripts/lib/combat_data.lua").read_text()
        assert '"second/wounds/armor"' in data and '"shell"' in data
        modules = [(folder / "scripts/lib" / name).read_text() for name in ("attack_graph.lua", "combat_fsm.lua")]
        for shot in shots:
            assert f'"{shot}"' not in data
            assert f'"{member.asset(shot)}"' in data
            assert all(f'"{shot}"' not in module for module in modules)
        combat.emit_combat(folder, "proof001", baron, projectile_refs=shots, damage_refs=damage,
                           projectile_report=report, wound_hit_groups={"wounds/armor": ["shell", "crest"]})
        env = lua_env()
        if not paths.lua_host().is_file() or not env.get("SNAPMAP_SDK_LUA"):
            pytest.skip("The behavior replay requires the Lua host and product SDK.")
        assert baron.coverage["fsm_dispatch"]["class_roles"] == 80
        ordinary = baron.coverage["fsm_dispatch"]["ordinary_encounter"]
        assert ordinary["unsupported"] == []
        assert {name.rsplit("_", 1)[-1] for name in ordinary["sites"]} == {
            "ShowRenderModel", "SetAutoShowVisualsDuringMovement"}
        assert sum(len(row["excluded"]) for row in ordinary["sites"].values()) == 4
        assert "transition Shared_LastAttackHit" not in baron.coverage["fsm_dispatch"]["unsupported"]
        host = paths.lua_host()
        script = Path(__file__).with_name("combat_replay.lua")
        # The probe accepts literal paths. The replay loads the same package from its working directory.
        r = subprocess.run([host, script, cue.rsplit(":", 1)[1]],
                           cwd=paths.resolved_path(folder / "scripts/lib"), env=env,
                           capture_output=True, text=True, timeout=12)
        assert r.returncode == 0, r.stderr + r.stdout
        r = subprocess.run([host, script, "", "shield"], cwd=paths.resolved_path(folder / "scripts/lib"),
                           env=env, capture_output=True, text=True, timeout=12)
        assert r.returncode == 0, r.stderr + r.stdout
        r = subprocess.run([host, script, "", "cursed"], cwd=paths.resolved_path(folder / "scripts/lib"),
                           env=env, capture_output=True, text=True, timeout=12)
        assert r.returncode == 0, r.stderr + r.stdout
        r = subprocess.run([host, script, "", "ledge"], cwd=paths.resolved_path(folder / "scripts/lib"),
                           env=env, capture_output=True, text=True, timeout=12)
        assert r.returncode == 0, r.stderr + r.stdout
        for args in (("detour",), ("facing",), ("flank", "232", "-109"), ("flank", "256", "122")):
            r = subprocess.run([host, script, "", *args], cwd=paths.resolved_path(folder / "scripts/lib"),
                               env=env, capture_output=True, text=True, timeout=12)
            assert r.returncode == 0, r.stderr + r.stdout
        for distance in (1200, 600, 200):
            r = subprocess.run([host, script, "", "pursuit", str(distance)],
                               cwd=paths.resolved_path(folder / "scripts/lib"), env=env,
                               capture_output=True, text=True, timeout=12)
            assert r.returncode == 0, r.stderr + r.stdout
        for actor, distance in ((baron, 675), (knight, 130)):
            target_folder = folder
            if actor is knight:
                target_folder = paths.io_path(root / "hellknight")
                web = target_folder / "decls/animweb/body.decl"
                web.parent.mkdir(parents=True)
                web.write_bytes(catalog.body(catalog.find("animweb", knight.web)))
                combat.emit_combat(target_folder, "proof001", knight, projectile_refs={}, damage_refs={})
            r = subprocess.run([host, script, "", "control", str(distance)],
                               cwd=paths.resolved_path(target_folder / "scripts/lib"), env=env,
                               capture_output=True, text=True, timeout=12)
            assert r.returncode == 0, r.stderr + r.stdout
