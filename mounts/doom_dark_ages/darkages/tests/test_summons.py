from collections import Counter
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import chassis, combat, summons
from mounts.doom_dark_ages.darkages.animation import _arguments
from mounts.doom_dark_ages.darkages.animation_assets import verify_roles
from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.doom_dark_ages.darkages.member import Member, MemberView
from mounts.doom_dark_ages.darkages.pack import join_children, join_member_assets
from mounts.doom_dark_ages.darkages.summoned_actors import _art_key, write_children
from mounts.sdk.doom2016.model.bmodel import parse_surfaces
from mounts.sdk.doom2016.anim.decltree import parse_text as parse_web
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.units import metres_to_units
from mounts.sdk.local_paths import resolve_local_path

pytestmark = pytest.mark.mounted


def test_child_art_is_shared_only_for_matching_animations_and_graph_events():
    actor = parse("{}")
    route = {"animation": "combat/rush", "entry_events": [["fx", 7]]}
    original = _art_key(actor, {"rush": route})
    assert original == _art_key(actor, {"rush": dict(route, speed=2)})
    assert original != _art_key(actor, {"rush": dict(route, animation="combat/spit")})
    assert original != _art_key(actor, {"rush": dict(route, entry_events=[["fx", 8]])})


@pytest.mark.parametrize(("references", "delay", "guard", "reason"), [
    ({}, 0, [], "no converted sound declaration"),
    ({"cue": "sounds/cue"}, .5, [], "delay=0.5"),
    ({"cue": "sounds/cue"}, 0, [{"wounds": ["jaw"]}], "jaw"),
])
def test_required_lifecycle_sound_reports_untranslated_action(tmp_path, references, delay, guard, reason):
    from mounts.doom_dark_ages.darkages.actor_lifecycle_fx import sound_actions

    flow = {"graph": "fx/creature", "sounds": [{"source": "cue", "world": False, "delay": delay, "guard": guard}]}
    with pytest.raises(ValueError, match=f"Sound cue in logicFX fx/creature.*{reason}"):
        sound_actions(tmp_path, [flow], references)


def check_summon_publication(root, pack, member, children, effects):
    cli = Path(resolve_local_path("SNAPHAK_PRODUCT_ROOT")) / "tests/obj/unit_cli.exe"
    if not cli.is_file():
        return
    mod, out = root / "slice-mod", root / "slice-output"
    parent = member.asset("actor")
    paths_by_name = {"entities/actor.decl", f"entities/{parent}.decl", *children}
    files = {path: '{ class = "idEntity"; edit = { } }' for path in paths_by_name}
    files.update({path:(pack / path).read_text() for path in effects})
    dependencies = set()
    for path in effects:
        if not path.startswith("entities/"):
            continue
        decl = parse(files[path])
        if ref := decl.scalar("edit","fxEffect"):
            fx = unquote(ref)+".decl"
            files[fx] = '{ edit = { editEvents = { num = 0; } } }'
            dependencies.add(fx)
        if ref := decl.scalar("edit","soundShader"):
            sound = unquote(ref)+".decl"
            files[sound] = (pack / sound).read_text()
            dependencies.add(sound)
    decoys = {"entities/actor.decl", "decls/aibehavior/behavior.decl", "decls/codex/actor.decl"}
    files.update({path: "{ edit = { } }" for path in decoys if path.startswith("decls/")})
    data_path = "scripts/lib/" + member.flat("combat_data.lua")
    shutil.copytree(pack / "scripts", mod / "scripts")
    files["mod.json"] = json.dumps({"name": "Summon fixture", "snapmap-plus": {"format": 2, "salt": "abc12345"}})
    for name, data in files.items():
        path = mod / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")
    for bank in (pack/"sounds").glob("*.bnk"):
        (mod/"sounds").mkdir(exist_ok=True)
        shutil.copyfile(bank,mod/"sounds"/bank.name)
    names = [f"mods/abc12345/{p}" for p in (parent, "actor")]
    result = subprocess.run([cli, f"mod={mod}", f"out={out}", "doom=" + str(resolve_local_path("DOOM_INSTALL")),
                             "names=" + ",".join(names)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    units = {}
    for line in result.stdout.splitlines():
        if line.startswith("unit "):
            name, digest, *_ = line[5:].split("\t")
            units[name] = {r["path"] for r in json.loads((out / "units" / (digest + ".json")).read_bytes())["files"]}
    assert data_path in units[names[0]]
    assert children <= units[names[0]]
    assert effects | dependencies <= units[names[0]] and (effects | dependencies).isdisjoint(units[names[1]])
    assert decoys.isdisjoint(units[names[0]])
    assert "entities/actor.decl" in units[names[1]] and children.isdisjoint(units[names[1]])


def test_mounted_actor_releases_and_child_graphs():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as catalog:
        group = "game/dlc/m17_ice_hell/m17_ice_hell"
        name = "characters/painelemental/base/painelemental"
        asset = catalog.find("modelskinned", name) or catalog.group_assets(group, "modelskinned", [name])[name]
        model = parse(catalog.body(asset).decode())
        events = {}
        for clip in model.find("edit", "animEvents", "animEventMap").children:
            rows = clip.get("eventMap")
            for row in rows.children if rows else ():
                command = unquote(row.scalar("eventHandle"))
                frame = float(row.scalar("details", "frameNum", default="0"))
                summons.compile_event(events, unquote(clip.key), command, frame, tuple(_arguments(row)))
        assert Counter(r["action"] for r in events.values()) == {
            "orbit": 2, "hold": 6, "throw": 6, "spit": 4, "spawn_finished": 2, "rush_finished": 3}
        assert {r["frame"] for r in events.values() if r["action"] == "spit"} == {22}
        assert {r["tag_axis"] for r in events.values() if r["action"] == "hold"} == {True, False}
        assert set(summons.actor_paths(events).values()) == {"entities/summons/lostsoul_pain", "entities/summons/lostsoul_pain_spit"}
        for root, layer in (("painelemental_combat", "painelemental"),
                            ("lostsoul_pain_elemental_combat", "lostsoul_pain_elemental"),
                            ("baron_combat", "baron"), ("hellknightcombat", "hellknight")):
            _, module, _, _ = combat._combat_manager(catalog, layer, layer)
            assert f'M.root = "{root}"' in module
        for actor in summons.actor_paths(events):
            p = summons.child_profile(catalog, actor)
            assert p["suicide"] == "damage/ai/lostsoul/suicide"
            assert p["flight"]["spit"]["charge"]["trackingDuration"] == pytest.approx(.1)
            assert p["flight"]["throw"]["charge"]["trackingDuration"] == pytest.approx(.8)
            assert p["flight"]["rush"]["charge"]["maxSpeed"] == 35
            assert all(route["charge"]["flightThink"] is False for route in p["flight"].values())
            assert all(route["charge"]["levelOutSeconds"] == pytest.approx(.35) for route in p["flight"].values())
            assert {mode for mode, route in p["flight"].items() if route["approach"]["requiresClearRoute"]} == {"rush", "throw"}
            assert {route["animation"] for route in p["flight"].values()} == {"hands_combat/sprint"}
            assert p["explosion_damage"] == ("damage/ai/lostsoul/spit_explosion" if actor.endswith("_spit")
                                             else "damage/ai/lostsoul/proj_explosion")


def test_summoned_actor_lifecycle():
    runner = paths.lua_host()
    if not runner.is_file():
        pytest.skip("Doomforge Lua host is unavailable")
    root = Path(__file__).resolve().parents[1]
    sdk = Path(resolve_local_path("SNAPHAK_PRODUCT_ROOT")) / "src/sdk/lua"
    r = subprocess.run([runner, root / "tests/summon_replay.lua", root / "lua", root.parent / "eternal/lua", sdk],
                       capture_output=True, text=True, timeout=10)
    assert r.returncode == 0, r.stderr + r.stdout


@pytest.mark.slow
def test_mounted_parent_registers_children_and_preserves_their_art_and_damage():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    from mounts.doom_dark_ages.darkages.audio import DECODER_MISSING, decoder_available

    if not decoder_available():
        pytest.skip(DECODER_MISSING)
    stock = StockIndex(resolve_local_path("DOOM_INSTALL"))
    member = Member("cosmic-elemental")
    source_names = ["ai/fodder/lostsoul_pain", "ai/fodder/lostsoul_pain_spit"]
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog, paths.work_directory() as root:
        staging, pack = root / "parent", root / "pack"
        staging.mkdir()
        chain, model_name, *_ = actor_inheritance(catalog, "ai/superheavy/painelemental")
        plan = combat.read_combat(catalog, chain, chassis.read_actor(catalog, chain))
        model = parse(model_binding(catalog, model_name)[0].decode())
        plan.bind_throws(catalog, model)
        for clip in model.find("edit", "animEvents", "animEventMap").children:
            events = clip.get("eventMap")
            for event in events.children if events else ():
                if "ANIM_EVENT_FLAG_DISABLED" in unquote(event.scalar("details", "flags", default="")).split():
                    continue
                plan.event_mapper(unquote(clip.key), unquote(event.scalar("eventHandle")),
                                  float(event.scalar("details", "frameNum", default="0")), tuple(_arguments(event)))
        profiles = plan.coverage["summoned_children"]
        assert set(profiles) == set(source_names)
        damage = {p[key] for p in profiles.values() for key in ("suicide", "explosion_damage")}
        refs, shots, report = combat.write_damage_projectiles(catalog, staging, damage, plan.projectiles,
                                                             salt=member.engine_prefix("abc12345"))
        receipt = write_children(catalog, stock, staging, "abc12345", member, profiles, refs)
        plan.coverage["summoned_actors"] = receipt
        web = staging / "decls/animweb/body.decl"
        web.parent.mkdir(parents=True, exist_ok=True)
        web.write_bytes(catalog.body(catalog.find("animweb", plan.web)))
        combat.emit_combat(staging, "abc12345", plan, projectile_refs=shots, damage_refs=refs,
                           projectile_report=report, member=member)
        metadata = (staging / "scripts/lib/combat_data.lua").read_text(encoding="utf-8")
        assert 'actor = "ai/fodder/lostsoul_pain"' in metadata and '["actor"]' not in metadata
        assert 'behaviors/lostsoul/pain_elemental_projectile' not in metadata
        sdk = Path(resolve_local_path("SNAPHAK_PRODUCT_ROOT")) / "src/sdk/lua"
        graph = staging / "scripts/lib/attack_graph.lua"
        original = graph.read_text(encoding="utf-8")
        actual = "idAICondition_Shared_AIInRangeOnLeftSide"
        assert actual in original
        graph.write_text(original.replace(actual, "idAICondition_SyntheticMissing"), encoding="utf-8")
        inspect = Path(combat.__file__).with_name("inspect_combat.lua")
        result = subprocess.run([paths.lua_host(), inspect, paths.resolved_path(graph.parent), sdk],
                                check=True, capture_output=True, text=True, timeout=10)
        assert "site\tcondition idAICondition_SyntheticMissing\tpossible\tattack_graph/" in result.stdout
        graph.write_text(original, encoding="utf-8")
        join_member_assets(staging, pack, member, stock)
        join_children(staging, pack, member, stock)
        child_fx = {a[k]+".decl" for child in receipt.values() for actions in child["effect_cues"].values()
                    for a in actions for k in ("effect","sound") if k in a}
        check_summon_publication(root, pack, member, {member.author(child["entity"]) + ".decl" for child in receipt.values()}, child_fx)
        assert len(plan.summon_events) == 23
        assert plan.events and all(e["command"] == "ae_notifyLogic" and e["projectile"] == "projectile/ai/painelemental/skull_parryable"
                                   for e in plan.events.values())
        assert set(shots) == {
            "projectile/ai/painelemental/lostsoul_linear",
            "projectile/ai/painelemental/skull_parryable",
            "projectile/ai/painelemental/skull_reflected",
        }
        assert plan.repertoire["enabled"] == 40
        assert all((pack / (member.author(path) + ".decl")).is_file() for path in shots.values())
        physical = report["presentation"]["projectile_ent/ai/painelemental/lostsoul_linear"]
        projectile = physical["render_model"]
        assert "projectile_ent/ai/painelemental/skull_parryable" in report["presentation"]
        assert "eye" in {v["source_program"] for v in projectile["materials"].values()}
        mesh = pack / Path(member.author(projectile["target"])).with_suffix(".bmodel")
        for draw in parse_surfaces(mesh.read_bytes())["surfaces"]:
            name = draw["material"].decode().removeprefix("mods/abc12345/")
            assert (pack / "materials" / (name + ".decl")).is_file()
        lua = Path(__file__).with_name("mounted_summon_pack.lua")
        subprocess.run([paths.lua_host(), lua, paths.resolved_path(pack), sdk, member.flat("darkages_combat"),
                        member.flat("combat_data"), member.asset("actor")], check=True, timeout=10)
        ordinary = plan.coverage["fsm_dispatch"]["ordinary_encounter"]["unsupported"]
        assert ordinary == []
        assert {r["shared_art"] for r in receipt.values()} == {"lostsoul_pain"}
        motion = receipt[source_names[0]]["animation"]
        child_web = pack / (member.child("lostsoul_pain").author(motion["web"]) + ".decl")
        group = parse_web(child_web.read_text()).find("subWebs").find("subWeb", "hands_combat")
        for host_state, original in (("charge_into", "charge_intro"), ("idle_openmouth", "sprint")):
            assert group.find("node", host_state).find("blendTrees") == group.find("node", original).find("blendTrees")
        assert '"idle_openmouth"' in [edge.value("toState") for edge in group.find("node", "charge_into").find("edges").all("edge")]
        assert verify_roles(MemberView(pack, member.child("lostsoul_pain")), motion) == motion["verified_roles"]
        assert motion["verified_roles"] == {"meshes/body.md6": 22}
        slots = dict(motion["web_clip_slots"])
        slots["hands_combat/sprint"] = next(v for n, v in slots.items()
                                            if n not in motion["web_conversion"]["missing_nodes"]
                                            and v and v != slots["hands_combat/sprint"])
        with pytest.raises(ValueError, match="hands_combat/sprint selects different clips"):
            verify_roles(MemberView(pack, member.child("lostsoul_pain")), dict(motion, web_clip_slots=slots))
        assert len(list(pack.rglob("body.bmd6model"))) == 1
        for src in source_names:
            r = receipt[src]
            cues = r["effect_cues"]
            assert cues["spawn"] == cues["rush"] and "spit" not in cues and "throw" not in cues
            assert len([action for action in cues["spawn"] if action["op"] == "start"]) == 3
            charge = next(a["sound"] for a in cues["spawn"] if a["op"] == "sound")
            stop = next(a["sound"] for a in cues["death"] if a["op"] == "sound")
            assert charge.endswith("play_ai_tad_lost_soul_slayer_charge")
            assert stop.endswith("stop_ai_tad_lost_soul_slayer_charge")
            speaker = next(a["effect"] for a in cues["death"] if a["op"] == "world_sound")
            sound = parse((pack / (speaker + ".decl")).read_text())
            assert unquote(sound.scalar("class")) == "idSpeaker"
            assert unquote(sound.scalar("edit","soundShader")).endswith("play_ai_tad_lost_soul_slayer_explosion")
            assert sound.scalar("edit", "waitForTrigger") == "true"
            assert sound.scalar("edit", "dontStopSounds", "num") == "1"
            assert sound.scalar("edit", "dontStopSounds", "item[0]") == sound.scalar("edit", "soundShader")
            world = next(a for a in cues["death"] if a["op"] == "world")
            assert world["lifetime"] == pytest.approx(1.5)
            assert world["position"] == [{"axis": axis, "offset": 0.} for axis in "xyz"]
            assert (pack / (world["effect"] + ".decl")).is_file()
            if art := r.get("presentation"):
                stages = {row["particle"].rsplit("/",1)[-1]: row["stages"]
                          for row in [*art["actor_fx"], *art["death_effects"]] if "particle" in row}
                expected = {"pe_alert_state": 11, "pe_angry_state": 15, "pe_attack_state": 15, "pe_explosion": 11}
                for effect, active in expected.items():
                    assert len([s for s in stages[effect] if s["status"].startswith("native-")]) == active
                long = [s for s in stages["pe_attack_state"] if s.get("samples")==133]
                assert len(long) == 3 and all(len(s["declarations"])==2 for s in long)
                bursts = [s["life"] for s in stages["pe_alert_state"] if s["status"] == "native-ribbon"]
                assert sorted(bursts) == [1.,1.,1.25]
            path = pack / (member.author(r["entity"]) + ".decl")
            actor = parse(path.read_text()).get("edit")
            actor_fx = pack / (unquote(actor.scalar("fxDecl")) + ".decl")
            effects = parse(actor_fx.read_text()).find("edit", "editEvents")
            crowns = [entry for entry in effects.children if entry.scalar("type") == '"FX_MODEL"'
                      and entry.scalar("customRenderParm") == '"gpuparticletexanimparms0"']
            assert sorted((float(entry.scalar("duration")), float(entry.scalar("fadeOutTime")))
                          for entry in crowns) == [(3., 1.), (20., 0.)]
            for entry in crowns:
                for clock in ("customTable1", "customTable2"):
                    assert (pack / (unquote(entry.scalar(clock)) + ".decl")).is_file()
            assert r["native_combat_layer"] == "lostsoul" and "smp_scripted_combat" not in path.read_text()
            behavior = unquote(actor.scalar("aiEditable", "behaviors", "decl"))
            assert parse((pack / (behavior + ".decl")).read_text()).scalar("inherit") == '"behaviors/zion/lostsoul/default"'
            assert actor.scalar("afProperties", "articulatedFigure") == "NULL"
            death = actor.find("aiEditable", "death")
            assert all(death.scalar(key) == "false" for key in ("enableRagdollOnDeath", "useDeathAnims", "canBecomeInjured"))
            assert death.scalar("declTwitchPain") == "NULL" and death.scalar("removeTime") == "2500"
            assert actor.scalar("aiHealth", "components", "components[0]", "max") == "137.5"
            assert actor.scalar("aiConstants", "defaultHitJoint") == '"origin"'
            assert actor.scalar("lootDropComponent", "droppableItems", "num") == "0"
            name = unquote(actor.scalar("aiEditable", "death", "explosionDecl"))
            explosion = parse((pack / (name + ".decl")).read_text()).get("edit")
            damage_ref = unquote(explosion.scalar("explosionDamage"))
            assert damage_ref == member.author(refs[profiles[src]["explosion_damage"]])
            damage = parse((pack / (damage_ref + ".decl")).read_text())
            assert damage.scalar("inherit") == '"damage/zion/ai/explosion_base"'
            parms = damage.find("edit", "damageParms")
            assert parms.scalar("declGoreBehavior") == '"gorebehavior/throwable/grenade"'
            assert (int(parms.scalar("minDamage")), int(parms.scalar("maxDamage"))) == (
                (35, 35) if src.endswith("_spit") else (20, 30))
            assert float(parms.scalar("radius")) == pytest.approx(metres_to_units(4))
            assert float(parms.scalar("radiusInner")) == pytest.approx(metres_to_units(2.5))
            assert parms.scalar("expansionSpeed") == "-1"
            assert (pack / (unquote(explosion.scalar("fxEntityDef")) + ".decl")).is_file()
            slots = actor.find("aiConstants", "components", "ptr")
            flight = unquote(slots.scalar("ptr[23]", "componentDecl"))
            assert (pack / (flight + ".decl")).is_file()
            component = unquote(slots.scalar("ptr[22]", "componentDecl"))
            native = parse((pack / (component + ".decl")).read_text()).get("edit")
            suicide = unquote(native.scalar("suicideDecl"))
            suicide_decl = parse((pack / (suicide + ".decl")).read_text())
            assert unquote(suicide_decl.scalar("inherit")) == "damage/zion/ai/lostsoul/suicide"
            assert float(native.scalar("chargeDestinationOffset", "z")) == pytest.approx(20)
            for charge in profiles[src]["flight"].values():
                assert charge["charge"]["explosionRadius"] == pytest.approx(1.905)
                assert charge["charge"]["arrivalRadius"] == pytest.approx(.9525)
            assert float(native.scalar("minDistanceToCharge")) == pytest.approx(metres_to_units(100))
            assert unquote(native.scalar("suicideDecl")) == member.author(refs[profiles[src]["suicide"]])
            assert unquote(native.scalar("defusedConfig", "damageTypes", "item[0]")) == member.author(
                refs[profiles[source_names[1]]["explosion_damage"]])
