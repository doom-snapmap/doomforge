import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from mounts.sdk.core import paths
from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.effects import read_presentation, tags
from mounts.doom_dark_ages.darkages.extract import model_binding
from mounts.doom_dark_ages.darkages.particles import actor_presentation
from mounts.doom_dark_ages.darkages.read import fxdispatch, logicfx
from mounts.doom_dark_ages.darkages.read.fxflow import Flow
from mounts.doom_dark_ages.darkages.source import SOURCE


@pytest.mark.mounted
def test_scalar_model_curves_require_a_matching_host_parameter():
    from mounts.doom_dark_ages.darkages.read.model_fx import _native_scalar
    from mounts.sdk.local_paths import resolve_local_path
    if not (Path(resolve_local_path("DOOM_INSTALL"))/"base/gameresources.pindex").is_file():
        pytest.skip("DOOM 2016 stock declaration index unavailable")
    assert _native_scalar("deathfadeopacity") and _native_scalar("smokebrightness")
    assert not _native_scalar("tiling") and not _native_scalar("no_such_render_parm")


@pytest.mark.mounted
def test_mounted_elemental_effects_follow_the_throw_and_five_summon_points():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog, paths.work_directory() as output:
        from mounts.doom_dark_ages.darkages.extract import model_binding
        presentation = read_presentation(catalog, "ai/superheavy/painelemental")
        model = parse(model_binding(catalog, presentation.model)[0].decode())
        _, commands, rows, cues = actor_presentation(catalog, output, presentation, tags(model))
        blood, = [r for r in rows if (r.get("decal") or {}).get("source", {}).get("material")
                  == "textures/decals/blood_splatter/blood_pool_01"]
        assert blood["position"] == [{"tag": "fx_eye_spray", "axis": a, "offset": 0} for a in "xyz"]
        assert blood["decal"]["source"]["size"] == [4, 4] and blood["lifetime"] == 10
        assert set(blood["decal"]["images"]) == {"decalalbedo", "decalnormal", "decalspecular"}
        clip, event = blood["events"][0]
        assert "/above_back_execute" in clip
        cue = json.loads(commands[clip, event][1][0][1]).rsplit(":", 1)[-1]
        assert any(a["op"] == "world" and a["effect"] == blood["emitter"] for a in cues[cue])
        checks = {"hand_swipe", "barrage_spawn_flash", "spit_lostsoul_spawn_flash", "parry_tell",
                  "flaming_hand", "rush_spawn_flash_fx", "large_roar_flames", "idle_steam_spawn"}
        converted = {r["particle"].rsplit("/",1)[-1] for r in rows if r.get("particle") and (r.get("condition") or r.get("emitter"))}
        assert checks <= converted
        mouths = {"idle_roar_flames", "spit_soul_flaming_mouth", "barrage_flaming_mouth",
                  "large_roar_flames_burst", "large_roar_flames"}
        directions = {"flame_stream_straight_" + side for side in ("up", "down", "left", "right")}
        playback = {}
        for particle in ("generic_blood_punch_face", "generic_blood_headshot_spray"):
            effect, = [r for r in rows if r.get("particle") == "character/generic/" + particle]
            drip, = [s for s in effect["stages"] if s["stage"] == "drip_l"]
            assert drip["status"] == "native-particle"
            native = parse((output/(drip["target_particle"]+".decl")).read_text())
            stage, = [n for n in native.find("edit","stages").children if n.scalar("stageName") == '"drip_l"']
            assert stage.scalar("systemProperties","staticData") == '"meshes/effect/model/concave_quad.lwo"'
            mat = unquote(stage.scalar("systemProperties","material"))
            assert "liquidhighq" in (output/(mat+".decl")).read_text()
        for name in mouths:
            action, = [r for r in rows if r.get("particle") == "character/pain_elemental/" + name]
            stages = {s["stage"]: s for s in action["stages"] if s["stage"] in directions}
            assert stages.keys() == directions
            for stage in stages.values():
                spec = stage["path"]
                assert stage["status"] == "animated-ribbon" and spec["kind"] == "spatial_strip"
                assert (spec["faces"],spec["polygon"]) == (1,False)
                assert (spec["knots"],spec["subdivisions"]) in ((3,4),(4,4))
                assert spec["noise"]["octaves"] == 4 and spec["atlas"] == [8,8,32]
                assert (output/(spec["emitter"]+".decl")).is_file()
            paths_for_emitter = [p for schedule in cues.values() for row in schedule for p in row.get("paths",())
                                 if p.get("kind") == "spatial_strip" and p.get("emitter") == next(iter(stages.values()))["path"]["emitter"]]
            assert any(p["tags"] == ["fx_mouth"] for p in paths_for_emitter)
            playback[name] = [dict(s["path"], tint=[1.]*4, tags=["fx_mouth"],
                                   graph_offset=[0.]*3,emitter="entities/strip") for s in stages.values()]
        formation, = [r for r in rows if r.get("particle") == "character/pain_elemental/rush_spawn_flash_fx"]
        portal = {s["stage"]:s for s in formation["stages"] if s["stage"] in ("back_flash_glow","eye_shape_portal_ribbon")}
        assert len(portal) == 2
        playback["portal"] = []
        for name, stage in portal.items():
            spec = stage["path"]
            assert stage["status"] == "animated-ribbon" and spec["orientation"] == "EMITTER"
            assert spec["subdivisions"] == spec["knots"] == 8 and spec["life"] == pytest.approx(.6)
            assert spec["delay"] == pytest.approx(.25 if name=="back_flash_glow" else .275)
            paths_for_stage = [p for schedule in cues.values() for a in schedule for p in a.get("paths",())
                               if p.get("emitter") == spec["emitter"] and p.get("orientation") == "EMITTER"]
            assert {p["tags"][0] for p in paths_for_stage} == {f"rush_lostsoul_{i}_Zup" for i in range(5)}
            for tag in sorted({p["tags"][0] for p in paths_for_stage}):
                p = next(p for p in paths_for_stage if p["tags"] == [tag])
                playback["portal"].append(dict(p, emitter="entities/"+name))
        arc_effect, = [r for r in rows if r.get("particle") == "character/pain_elemental/rush_spawn_arc_flash_fx"]
        arc, = [s for s in arc_effect["stages"] if s["stage"] == "arc_flash"]
        spec = arc["path"]
        assert arc["status"] == "animated-ribbon" and spec["orientation"] == "EMITTER"
        assert spec["rotation"] == [90.] and spec["subdivisions"] == spec["knots"] == 8
        assert (spec["delay"],spec["life"]) == pytest.approx((.145,.225))
        assert spec["atlas"] == pytest.approx([4,4,16/.225]) and spec["random_frame"]
        bindings = {p["tags"][0]:p for schedule in cues.values() for a in schedule for p in a.get("paths",())
                    if p.get("emitter") == spec["emitter"]}
        playback["arc"] = [dict(p,emitter="entities/arc_flash") for p in bindings.values()]
        assert set(bindings) == {f"rush_lostsoul_{i}" for i in range(5)}
        meshes = {s["stage"]:s for s in formation["stages"] if s["stage"] in ("portal_cloud_mesh","portal_tunnel_mesh_opening")}
        assert len(meshes) == 2 and len({s["target_model"] for s in meshes.values()}) == 1
        playback["models"] = []
        for name, stage in meshes.items():
            assert stage["status"] == "animated-model" and (stage["source_vertices"],stage["triangles"]) == (488,240)
            spec = stage["path"]
            for path in (stage["target_model"],stage["target_material"]+".decl",stage["target_image"],spec["emitter"]+".decl"):
                assert (output/path).is_file()
            assert "smatrix" in (output/(stage["target_material"]+".decl")).read_text()
            bindings = {p["tags"][0]:p for rows in cues.values() for a in rows for p in a.get("paths",())
                        if p.get("emitter") == spec["emitter"]}
            assert set(bindings) == {f"rush_lostsoul_{i}_Zup" for i in range(5)}
            playback["models"].extend(dict(p,emitter="entities/"+name) for p in bindings.values())
        from mounts.doom_dark_ages.darkages.brain import _lua
        despawn = [(clip, e) for clip, events in presentation.events.items() if clip.endswith("/despawn.md6anim")
                   for e in events if any(a.get("models") for a in e.get("particle_flows", ()))]
        (clip, event), = despawn
        assert event["frame"] == pytest.approx(15.9843998)
        cue = json.loads(commands[clip,event["id"]][1][0][1]).rsplit(":",1)[-1]
        playback["despawn"] = [a for a in cues[cue] if a["op"] == "model_curve"]
        assert [(a["from"], a["to"], a["milliseconds"], a["delay"]) for a in playback["despawn"] if a["field"]=="scale"] == [
                ([1.,1.,1.],[1.,1.,1.],0,0.), ([1.,1.,1.],[.5,.5,1.],75,.075)]
        fade, = [a for a in playback["despawn"] if a["field"] == "deathfadeopacity"]
        assert (fade["from"],fade["to"],fade["milliseconds"],fade["delay"]) == (0.,1.,1000,0.)
        assert all(any("skinned surface" in limit["reason"] for limit in receiver["unresolved"])
                   for receiver in event["receivers"] if receiver["source_nodes"])
        fixture = output/"mounted-strips.lua"
        fixture.write_text("return "+_lua(playback), encoding="utf-8")
        run = subprocess.run([paths.lua_host(),Path(__file__).with_name("spatial_strip.lua"),fixture],
                             capture_output=True,text=True,timeout=15)
        assert run.returncode == 0, run.stdout+run.stderr
        assert "579 attack frames" in run.stdout
        run = subprocess.run([paths.lua_host(),Path(__file__).with_name("model_fx.lua"),fixture],
                             capture_output=True,text=True,timeout=10)
        assert run.returncode == 0, run.stdout+run.stderr
        assert all("missing native slot" not in r.get("reason", "") for r in rows)
        paths_ = [p for schedule in cues.values() for a in schedule for p in a.get("paths", ())
                  if p.get("kind") == "emitter_target"]
        assert ["triple_tell_1", "triple_tell_2"] in [p["tags"] for p in paths_]
        assert {p["tags"][1] for p in paths_ if p["tags"][0] == ""} == {f"rush_lostsoul_{n}" for n in range(5)}
        for clip, events in presentation.events.items():
            for e in events:
                if e["handle"] != "ae_notifyLogic" or not e["enabled"]:
                    continue
                if e.get("particle_flows") and any(f["start"] for f in e["particle_flows"]):
                    assert (clip,e["id"]) in commands
                assert not any(r["unresolved"] for r in e.get("receivers", ()))


@pytest.mark.mounted
def test_mounted_parry_geometry_and_source_guards():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as catalog, paths.work_directory() as output:
        p = read_presentation(catalog, "ai/superheavy/baron")
        clip = next(k for k in p.events if k.endswith("/meleeforward_150_right.md6anim"))
        event = next(r for r in p.events[clip] if r["enabled"] and r.get("logic", {}).get("name") == "parryable_attack_start")
        flow, = event["particle_flows"]
        assert not flow["omitted"]
        helix, hands, lights = ([a for a in flow["start"] if term in a["particle"]]
                               for term in ("helix_", "attack_hand", "attack_light"))
        assert len(helix) == len(hands) == 2 and len(lights) == 4
        assert all(a["delay"] == 0 and a["duration"] == .75 and a["scalars"]["helix_radius"] == pytest.approx(1.2)
                   and len(next(iter(a["curves"].values()))) == 5 for a in helix)
        assert all(a["delay"] == .3 and a["duration"] == .5 for a in hands)
        assert all(a["delay"] == .3 and a["duration"] == .75 for a in lights)
        gate = hands[0]["guard"][0]["pain"]
        assert gate["onlyFromEnemies"] and gate["acceptAnyGreaterThan"] and not gate["requireAll"]
        assert gate["types"] == dict.fromkeys(("PAIN_FALTER", "PAIN_DAZE", "PAIN_STUN_LOOP", "PAIN_FALTER_LIGHT"), .5)
        assert all(a["guard"][1]["wounds"] == [] for a in hands)
        model = parse(model_binding(catalog, p.model)[0].decode())
        fx, commands, receipt, cues = actor_presentation(catalog, output, p, tags(model))
        swipe = next(r for r in p.events[clip] if r["enabled"] and r["handle"] == "ae_notifyLogic")
        assert swipe["frame"] == 1 and swipe["logic"]["properties"] == {"notification": "attack_parriable"}
        receiver, = swipe["receivers"]
        assert receiver["graph"] == "ai/baron" and not receiver["unresolved"]
        notify_flow, = swipe["particle_flows"]
        arm, = notify_flow["start"]
        assert not notify_flow["omitted"] and not notify_flow["stop"] and not arm["guard"]
        assert arm["tags"] == ["fx_fire_wrist_l", "fx_fire_wrist_r", "fx_hand_left", "fx_hand_right"]
        assert arm["color"] == pytest.approx([.010960035, 1, .037651114, .691])
        assert arm["delay"] == 0 and arm["duration"] == .4 and arm["fade_out"] == .35
        notify, arguments = commands[clip, swipe["id"]]
        assert notify == "ae_notify"
        launch, = cues[json.loads(arguments[0][1]).rsplit(":", 1)[-1]]
        assert launch["op"] == "start" and launch["delay"] == 0 and launch["lifetime"] == .75
        arm_rows = parse((output / (fx + ".decl")).read_text()).find("edit", "editEvents")
        arm_rows = [r for r in arm_rows.children if r.is_block and
                    unquote(r.scalar("startCondition", "item[0]")) == launch["slot"]]
        for tag in arm["tags"]:
            attached = [r for r in arm_rows if unquote(r.scalar("tagNames", "item[0]")) == tag]
            assert {unquote(r.scalar("name")) for r in attached} == {"swipe1", "swipe2", "light", arm["particle"]}
            assert all(unquote(r.scalar("stopCondition", "item[0]")) == launch["slot"] for r in attached)
            for row in attached:
                if row.scalar("type") != '"FX_RIBBON"':
                    continue
                assert row.get("color") is None
                decl = parse((output / (unquote(row.scalar("ribbonParms", "declRibbon")) + ".decl")).read_text())
                assert float(row.scalar("duration")) == pytest.approx(.75)
                assert float(row.scalar("fadeOutTime")) == pytest.approx(.35)
                assert float(decl.scalar("edit", "helix", "distortion1", "y")) == 400
                assert float(decl.scalar("edit", "helix", "waveOffset")) == -750
                assert not decl.get("edit").get("helix").get("velocity")
                material = (output / (unquote(decl.scalar("edit", "material")) + ".decl")).read_text()
                assert "lengthfade\t{ 1, 0 }" in material and "lifefade\t" in material
                line = next(line for line in material.splitlines() if line.startswith("color2\t"))
                r, g, b, a = map(float, line.split("{")[1].split("}")[0].split(","))
                assert [r/g, 1., b/g, a] == pytest.approx(arm["color"])
        assert len(arm_rows) == 16
        throws = [a for rows in p.events.values() for event in rows for a in event.get("particles", ())
                  if a.get("particle") == arm["particle"]]
        assert len(throws) == 11 and all(a["fade_out_easing"] == "EASE_OUT_QUAD" for a in throws)
        throw = next(v for v in receipt if v.get("source_node") == throws[0]["source_node"] and v.get("condition"))
        for stage in [s for s in throw["stages"] if s["status"] == "native-ribbon"]:
            ribbon = parse((output / (stage["declaration"] + ".decl")).read_text())
            assert float(ribbon.scalar("edit", "helix", "velocity")) == 11
            assert float(ribbon.scalar("edit", "helix", "waveOffset")) == -1050
        baron = fxdispatch.Graph.read(catalog, receiver["graph"])
        reader = Flow(baron, [], {})
        actor_receiver, = baron.receivers("code/game", 0x20bae1fa)
        red, = reader.resolve(actor_receiver, {0x237a88e8: "attack_unparriable"}, ())["start"]
        assert red["particle"] == arm["particle"] and red["handle"] != arm["handle"]
        assert red["color"] == pytest.approx([1, .010960035, .037651114, .882353])
        assert not reader.resolve(actor_receiver, {0x237a88e8: "unrelated"}, ())["start"]
        impacts = [(clip, row) for clip, events in p.events.items() for row in events
                   if row["enabled"] and any("position" in a for a in row.get("particles", ()))]
        ground = [(k, r) for k, r in impacts if "/groundpound_" in k]
        leaps = [(k, r) for k, r in impacts if "leapattack" in k]
        assert len(ground) == 4 and len(leaps) == 8
        for k, row in [*ground, *leaps]:
            out = json.loads(commands[k, row["id"]][1][0][1]).rsplit(":", 1)[-1]
            world = [a for a in cues[out] if a["op"] == "world"]
            node = next(receiver for receiver in row["receivers"] if receiver["source_nodes"])
            assert not node["unresolved"] and node["graph"] == "ai/baron"
            assert len(world) == sum(s["operation"] == "particle" for s in node["source_nodes"])
            for action in world:
                assert action["position"][-1] == {"axis": "z", "offset": pytest.approx(-.25 / .01905)}
                assert action["effect"].startswith("entities/") and (output / (action["effect"] + ".decl")).is_file()
        baseline = next(r for k, r in ground if k.endswith("/groundpound_150_single.md6anim"))
        huge = next(r for k, r in leaps if k.endswith("/idle_leapattack4.md6anim") and r["frame"] > 0)
        for batch, size in ((baseline, 3.), (huge, 6.)):
            first, second = batch["particles"]
            assert first["position"][:2] == [{"tag": "pound_damage", "axis": a, "offset": 0.} for a in "xy"]
            assert first["decal"]["size"] == [size, size] and first["decal"]["normal"] == [0, 0, 1]
            assert first["decal"]["emissive"]["b"] == 0 and first["decal"]["emissive"]["a"] == 1
            assert "decal" not in second
        assert huge["particles"][0]["velocity"] == [1., 1., 1.]
        assert "epic_green" in huge["particles"][0]["particle"] and huge["particles"][1]["particle"].endswith("/baron_waveblast")
        windup = next(r for k, r in leaps if k.endswith("/idle_leapattack4.md6anim") and r["frame"] == 0)
        assert len(windup["particles"]) == 1 and all("tag" not in a for a in windup["particles"][0]["position"])
        right = next(r for k, r in leaps if k.endswith("/charge_leapattack3.md6anim"))
        assert right["particles"][0]["position"][0]["tag"] == "pound_damage_right"
        handle, args = commands[clip, event["id"]]
        assert handle == "ae_notify"
        cue = json.loads(args[0][1]).rsplit(":", 1)[-1]
        conditions = {a["slot"] for a in cues[cue]}
        assert len(conditions) >= 6
        visible_hands = {x["condition"] for x in receipt if x.get("particle", "").startswith("character/generic/parry_attack_")
                         and x.get("condition")}
        assert len(visible_hands) == 6 and all(a["delay"] == .3 for a in cues[cue] if a["slot"] in visible_hands)
        fxrows = parse((output / (fx + ".decl")).read_text()).find("edit", "editEvents")
        native = [r for r in fxrows.children if r.is_block]
        for r in native:
            assert r.scalar("restart", default="false") == r.scalar("looping", default="false") == "false"
            assert r.scalar("startCondition", "item[0]") == r.scalar("stopCondition", "item[0]")
        for action in [*hands, *lights]:
            match = next(v for v in receipt if v.get("handle") == action["handle"])
            row = next(r for r in native if unquote(r.scalar("startCondition", "item[0]")) == match["condition"])
            assert unquote(row.scalar("tagNames", "item[0]")) == action["tags"][0]
            assert float(row.scalar("duration")) == pytest.approx(action["duration"] + .15)
            assert float(row.scalar("fadeOutTime")) == pytest.approx(.15)
            if action in lights:
                assert float(row.scalar("lightParms", "radius", "x")) == pytest.approx(7.2 / .01905)
                assert float(row.scalar("offset", "y", default="0")) == pytest.approx(action["offset"][1] / .01905)
        burst = next(r for r in native if r.scalar("lightParms", "intensity") == "100")
        assert float(burst.scalar("duration")) == pytest.approx(.35)
        assert burst.scalar("rotationType") == '"FX_ROT_EXPLICIT_ANGLES"'
        assert float(burst.scalar("offset", "z")) == pytest.approx(-2 / .01905)
        assert float(burst.scalar("fadeOutTime")) == 0
        assert "0:100, 1:0" in (output / (unquote(burst.scalar("lightParms", "intensityTable")) + ".decl")).read_text()
        assert conditions - {a["slot"] for a in cues[cue] if a.get("paths")} <= {
            json.loads(i.scalar("startCondition", "item[0]")) for i in fxrows.children if i.is_block}
        paths_in_cue = [a for a in cues[cue] if a.get("paths")]
        assert len(paths_in_cue) == 4
        strands = [a for a in paths_in_cue if a["paths"][0].get("kind") == "particle_knots"]
        assert len(strands) == 2
        original = tags(model)
        for action in strands:
            assert action["duration"] == .5 and action["lifetime"] == .65
            assert [p["strand"] for p in action["paths"]] == [0, 1]
            first, second = action["paths"]
            assert len({original[tag][0] for tag in first["tags"]}) == 1
            assert first["tags"] == second["tags"] and first["tags"][0] in {a["tags"][0] for a in hands}
            assert (output / (first["emitter"] + ".decl")).is_file()
            tag0, tag1, tag2 = (original[t] for t in first["tags"])
            a, b, c = (np.asarray(tag[1]) for tag in (tag0, tag1, tag2))
            x = (b-a)/np.linalg.norm(b-a)
            z = np.cross(x, c-a)
            z /= np.linalg.norm(z)
            q = np.asarray(tag0[2])
            offset = np.array([0., .08, .7])
            posed = offset + 2*np.cross(q[:3], np.cross(q[:3], offset) + q[3]*offset)
            np.testing.assert_allclose(np.column_stack([x,np.cross(z,x),z]) @ first["offset"], posed/.01905, atol=1.e-5)
        for action in (a for a in paths_in_cue if a not in strands):
            assert action["duration"] == .75 and action["lifetime"] == .9
            assert len(action["paths"]) == 2
            fast, slow = action["paths"]
            assert len(fast["tags"]) == 5 and slow["tags"] == fast["tags"]
            assert fast["knots"] == 15 and slow["rate"] == 15 and fast["subdivisions"] == slow["subdivisions"] == 9
            assert abs(fast["turns"]) == pytest.approx(1.7)
            assert fast["radius"] == pytest.approx(.35*1.2/.01905) and len(fast["radius_curve"]) == 4
            for stage in action["paths"]:
                emitter = parse((output / (stage["emitter"] + ".decl")).read_text())
                assert emitter.scalar("edit", "startOff") == "false"
                ref = json.loads(emitter.scalar("edit", "declRibbon"))
                ribbon = parse((output / (ref + ".decl")).read_text())
                assert (output / (json.loads(ribbon.scalar("edit", "material")) + ".decl")).is_file()
        assert all(x["stages"] for x in receipt if x.get("graph") == flow["graph"] and "handle" in x)

        knight = read_presentation(catalog, "ai/heavy/hellknight")
        name = flow["graph"]
        graph = fxdispatch.Graph.read(catalog, name)
        settings = next(r["settings"][name.replace("/", "_")] for r in knight.effects if r["name"] == name)
        variables = logicfx._rows(logicfx._edit(catalog, catalog.find("logicFX", name)), "variables")
        reader = Flow(graph, variables, settings)
        receiver = next(n for n in graph.nodes if fxdispatch._number(reader.obj(n), "event", "id") == event["logic"]["id"])
        pin = next(ap for a, ap, b, bp in graph.links if a == receiver and reader.kind(b, "Switch") and bp == 2)
        control = reader.resolve(receiver, {pin: 0x5f78f0cb}, knight.wounds)
        left = next(a for a in control["start"] if a["particle"].endswith("attack_hand_left"))
        assert left["guard"][1]["wounds"] == ["gore_lf_arm_upper_severed_base"]
        assert left["offset"] == pytest.approx([0., .1, -.75])
        end = reader.resolve(receiver, {pin: 0xa80d8afd}, knight.wounds)
        assert not end["start"] and {a["handle"] for a in end["stop"]} >= {a["handle"] for a in control["start"]}


def test_conditional_fx_runtime():
    host = paths.lua_host()
    if not host.is_file():
        pytest.skip("Lua host unavailable")
    result = subprocess.run([host, Path(__file__).with_name("fxflow.lua")],
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
