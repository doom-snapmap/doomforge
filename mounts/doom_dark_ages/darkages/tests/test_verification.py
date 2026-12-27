from mounts.sdk.core.decl.decltext import parse
from mounts.doom_dark_ages.darkages.verification import _projectile_bindings, _verify_throw_assets, verify


def test_a_child_death_particle_must_be_bound_to_its_own_trigger(tmp_path):
    (tmp_path / "body.decl").write_text("events {\n}\n")
    (tmp_path / "burst.decl").write_text('{ edit = { stages = { num = 1; item[0] = { stageName = "fire"; } } } }')
    emitter = tmp_path / "actor_fx.decl"
    particle = {"particle": "source/burst", "effect": "actor_fx", "condition": "FX_CINEMATIC_1",
                "stages": [{"stage": "fire", "status": "native-particle", "target_particle": "burst", "target_stages": 1}]}
    def check(trigger):
        emitter.write_text('{ edit = { editEvents = { num = 1; item[0] = { particleParms = { declPrt = "burst"; } '
                           'startCondition = { num = 1; item[0] = "' + trigger + '"; } } } } }')
        return verify(parse("{}"), tmp_path, {"model": "body", "clips": {}, "frame_commands": {}},
                      {"death_effects": [particle]}, {"source/burst": ["fire"]})["issues"]

    assert check("FX_CINEMATIC_2") == {"effect does not reference its cooked particle": [["source/burst", "burst"]]}
    assert check("FX_CINEMATIC_1") == {}
    particle["stages"].append(dict(particle["stages"][0], stage="extra"))
    assert check("FX_CINEMATIC_1")["particle stage absent from source"] == [["source/burst", "extra"]]


def test_each_source_release_and_grid_child_has_a_cooked_projectile():
    source = parse('{edit={animEvents={animEventMap={"hand"={eventMap={"fire"={'
                   'eventHandle="ae_throwProjectileFromTag"; args={num=1;item[0]={decl={projectile="carrier";}}}}}}}}}}')
    shots = {"flights": {}, "grids": {"carrier": {"gridSpaceAttributeTable": [{"projectileDecl": "child"}]}}}
    issues = {}
    _verify_throw_assets(source, {"hand"}, shots, issues)
    assert issues == {"source throw has no cooked projectile": [["hand", "carrier"]],
                      "source grid has a missing child projectile": [["carrier", "child"]]}
    shots["flights"] = {"carrier": {}, "child": {}}
    issues.clear()
    _verify_throw_assets(source, {"hand"}, shots, issues)
    assert not issues


def test_projectile_uses_the_recorded_body_model_and_impact_event(tmp_path):
    shot = tmp_path / "decls/projectile/shot.decl"
    shot.parent.mkdir(parents=True)
    shot.write_text('{edit={notHitscanInfo={entityDef="body";} fxDecl="burst";}}', encoding="utf-8")
    body = tmp_path / "body.decl"
    body.write_text('{edit={renderModelInfo={model="axe.lwo";}}}', encoding="utf-8")
    fx = tmp_path / "burst.decl"
    fx.write_text('{edit={editEvents={num=1;item[0]={particleParms={declPrt="sparks";}'
                  'startCondition={num=1;item[0]="FX_PROJECTILE_EXPLODE";}}}}}', encoding="utf-8")
    group = {"fx_decl": "burst", "render_model": {"target": "axe.lwo"}, "inputs": [
        {"phase": "impact", "stages": [{"target_particle": "sparks"}]}]}
    issues = {}
    _projectile_bindings(tmp_path, "shot", group, issues)
    assert set(issues) == {"projectile render mesh missing from output"}
    (tmp_path / "axe.bmodel").touch()
    issues.clear()
    _projectile_bindings(tmp_path, "shot", group, issues)
    assert not issues
    fx.write_text(fx.read_text().replace("EXPLODE", "LAUNCH"), encoding="utf-8")
    shot.write_text(shot.read_text().replace('"burst"', '"other"'), encoding="utf-8")
    body.write_text(body.read_text().replace("axe.lwo", "NULL"), encoding="utf-8")
    _projectile_bindings(tmp_path, "shot", group, issues)
    assert set(issues) == {"projectile particle bound to the wrong event", "projectile has a different effect",
                           "projectile has a different render model"}


def test_source_frame_cannot_disappear_or_dispatch_a_different_effect(tmp_path):
    source = parse('{ edit = { animEvents = { animEventMap = { "clip" = { eventMap = { '
                   '"event1" = { eventHandle = "ae_logicEvent"; } } } } } } }')
    target = tmp_path / "body.md6.decl"
    target.write_text('events {\nanim "a.md6anim" {\nevent "ae_notify" {\nframe 2\nrow 0\n'
                      'string "first"\n}\n}\n}\n', encoding="utf-8")
    (tmp_path / "a.bmd6anim").touch()
    row = {"id": "event1", "event": "ae_logicEvent", "target": "ae_notify",
           "target_frame": 2, "target_args": [["string", '"first"']]}
    motion = {"model": "body.md6", "clips": {"clip": "a.md6anim"}, "frame_commands": {"clip": [row]}}
    visual = {"logic_event_dispatch": [{"clip": "clip", "event_id": "event1", "receivers": [
        {"graph": "source", "source_nodes": [{"particle": "rubble"}]}]}]}
    def check():
        return verify(source, tmp_path, motion, visual, {"rubble": ["rock"]})
    partial = check()
    assert partial["frame_events"] == {"target_command_present": 1}
    assert partial["effects"]["missing_actions"] == 1
    route = visual["logic_event_dispatch"][0]
    expected = {("clip", "event1"): route["receivers"]}
    route["receivers"] = []
    erased = verify(source, tmp_path, motion, visual, {}, source_receivers=expected)
    assert erased["effects"]["unaccounted_events"] == 1
    assert erased["effects"]["missing_actions"] == 1
    route["receivers"] = expected["clip", "event1"]
    visual["actor_fx"] = [{"graph": "source", "particle": "rubble", "events": [["clip", "event1"]],
                          "stages": [{"stage": "rock", "status": "native-particle",
                                      "target_particle": "rubble", "target_stages": 1}]}]
    particle = tmp_path / "rubble.decl"
    particle.write_text('{edit = {stages = {num = 1; item[0] = {stageName = "rock";}}}}', encoding="utf-8")
    assert not check()["issues"]
    particle.write_text(particle.read_text().replace('"rock"', '"dust"'), encoding="utf-8")
    assert check()["effects"]["unaccounted_stages"] == 1
    visual["actor_fx"][0]["stages"].clear()
    assert check()["effects"]["unaccounted_stages"] == 1
    target.write_text(target.read_text().replace('"first"', '"different"'), encoding="utf-8")
    assert check()["frame_events"] == {"unaccounted": 1}
    motion["frame_commands"]["clip"].clear()
    assert "source event missing from conversion record" in check()["issues"]


def test_actor_fx_requires_evidence_that_the_selected_source_route_has_no_action(tmp_path):
    source = parse('{edit={animEvents={animEventMap={"clip"={eventMap={"one"={eventHandle="ae_startFX";}}}}}}}')
    (tmp_path / "body.md6.decl").write_text("events {\n}\n", encoding="utf-8")
    (tmp_path / "idle.bmd6anim").touch()
    row = {"id": "one", "event": "ae_startFX", "reason": "requires matching resource or component binding"}
    motion = {"model": "body.md6", "clips": {"clip": "idle.md6anim"}, "frame_commands": {"clip": [row]}}
    receiver = {"graph": "actor", "selectors_only": True, "source_nodes": [], "unresolved": []}
    record = {"clip": "clip", "event_id": "one", "condition": "FX_CINEMATIC_20", "receivers": [receiver]}
    visual = {"logic_event_dispatch": [record]}
    original = {("clip", "one"): [receiver]}
    assert verify(source, tmp_path, motion, visual, {}, source_receivers=original)["frame_events"] == {"no_default_actor_fx_action": 1}
    receiver["selectors_only"] = False
    assert verify(source, tmp_path, motion, visual, {}, source_receivers=original)["frame_events"] == {"unconverted": 1}
    assert verify(source, tmp_path, motion, visual, {})["frame_events"] == {"unconverted": 1}


def test_equipment_feedback_reaches_its_cooked_effect(tmp_path):
    (tmp_path / "body.decl").write_text("events {\n}\n", encoding="utf-8")
    emitter = tmp_path / "shield.decl"
    emitter.write_text('{edit = {fxEffect = "ring";}}', encoding="utf-8")
    ring = tmp_path / "ring.decl"
    ring.write_text('{edit = {editEvents = {num = 1; item[0] = {particleParms = {declPrt = "sparks";}}}}}',
                    encoding="utf-8")
    (tmp_path / "sparks.decl").write_text('{edit = {stages = {num = 1; item[0] = {stageName = "spark";}}}}',
                                          encoding="utf-8")
    target = {"particle": "defender/success", "emitter": "shield", "effect": "ring",
              "stages": [{"stage": "spark", "status": "native-particle", "target_particle": "sparks", "target_stages": 1}]}
    source = {"particle": "defender/success", "target": target}
    equipment = {"feedback": {"effect": "shield"}, "events": [{"baseline": source}]}
    motion = {"model": "body", "clips": {}, "frame_commands": {}}

    def check():
        return verify(parse("{}"), tmp_path, motion, {}, {"defender/success": ["spark"]}, equipment)["issues"]

    assert not check()
    ring.write_text(ring.read_text().replace('"sparks"', '"smoke"'), encoding="utf-8")
    assert "effect does not reference its cooked particle" in check()
    emitter.write_text('{edit = {fxEffect = "other";}}', encoding="utf-8")
    assert "emitter references a different effect" in check()
    del target["stages"][0]["target_particle"]
    assert "native stage has no target particle" in check()
    del source["target"]
    assert "missing equipment effect binding" in check()


def test_child_particle_approximation_marks_parent_as_incomplete():
    from mounts.doom_dark_ages.darkages.verification import has_differences, record_summoned, summary

    result = {"frame_events": {}, "effects": {}, "issues": {}, "visual_comparison": "unverified"}
    child = {"issues": {}, "effects": {"stages_with_conversion_limits": 1}}
    assert not has_differences(result)
    record_summoned(result, "summon/child", child)
    assert has_differences(result)
    assert result["issues"]["summoned actor conversion differences"] == ["summon/child"]
    assert "Summoned models checked: 1, with conversion differences: 1." in summary(result)


def test_missing_clip_reports_whether_its_source_body_exists(tmp_path):
    model = parse('{edit={animEvents={animEventMap={"idle"={eventMap={"e"={eventHandle="ae_notify";}}}}}}}')
    (tmp_path / "body.decl").write_text("events {\n}\n")
    motion = {"model": "body", "clips": {}, "frame_commands": {}}
    assert verify(model, tmp_path, motion, {}, {}, absent_clips={"idle"})["frame_events"] == {"clip_absent_from_source": 1}
    assert verify(model, tmp_path, motion, {}, {})["frame_events"] == {"clip_not_converted": 1}
