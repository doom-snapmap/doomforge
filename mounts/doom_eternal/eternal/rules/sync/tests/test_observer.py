from types import SimpleNamespace
import json
import pytest

from mounts.sdk.core.decl.decltext import parse, write
from mounts.doom_eternal.eternal.rules.animation.decltree import parse_text
from mounts.doom_eternal.eternal.rules.sync import observer


CTRL = '''{
    edit = {
        renderModelInfo = { model = "rig/alternate"; }
        animWeb = "web/alternate";
        thirdPersonSyncEntityAnimSetName = "thirdPerson";
        thirdPersonParticipants = {
            num = 2;
            item[0] = { entityDef = "player"; spawnAction = "SPAWN_NEVER"; animSetName = "thirdPerson_instigator"; }
            item[1] = { entityDef = "ai/example"; type = "TARGET"; animSetName = "thirdPerson_target"; }
        }
    }
}'''


def web():
    text = """{
props {
modelInfos {
"rig/alternate" "thirdPerson"
"md6def/characters/humans/male/base/doom_marine_3p.md6" "thirdPerson_instigator"
"rig/example" "thirdPerson_target"
}
}
subWebs {
subWeb "kill" {
node "above" {
blendTrees {
"""
    for i, clip in enumerate(("ctrl", "player", "actor")):
        text += f'''tree {{
modelIndex {i}
blendEq "anim0 * scaledAnimRate"
anims {{
alias {{
name "md6/{clip}.md6anim"
wrap WRAP_CLAMP
}}
}}
}}
'''
    return text + "}\n}\n}\n}\n}"


def inputs(ctrl=CTRL, text=None, second=None):
    plan = SimpleNamespace(sync_entities=["other", "alt", "second"], eternal_entity="ai/example",
                           model="rig/primary", target_model="rig/example")
    docs = {("entitydef", "alt"): ctrl, ("md6def", "rig/alternate"): '{\ninit {\ninherit "rig/primary"\n}\n}',
            ("animweb", "web/alternate"): text or web()}
    if second:
        docs["entitydef","second"] = CTRL.replace("web/alternate", "web/second")
        docs["animweb","web/second"] = second
    return plan, docs


def cast(ctrl=CTRL, text=None, second=None):
    plan, docs = inputs(ctrl, text, second)
    return observer.read(plan, lambda t,n: docs.get((t,n)))


def test_only_an_actor_owning_the_observer_cast_and_supported_full_body_is_written():
    assert cast(CTRL.replace('entityDef = "ai/example"', 'entityDef = "ai/another"')) is None
    assert cast(CTRL.replace("thirdPersonParticipants", "participants")) is None
    with pytest.raises(ValueError, match="unsupported authored observer player model"):
        cast(text=web().replace(observer.PLAYER_SOURCE, "rig/other-player"))
    assert cast(text=web().replace('"anim0 * scaledAnimRate"', '"anim[other]"')) is None
    result = cast()
    assert set(result.nodes) == {"kill/above"}
    source = SimpleNamespace(observer=result)
    assert not observer.supported(source, {"kill/above"}, lambda _: "rig/other", lambda _: True)
    assert not observer.supported(source, {"kill/above"}, lambda _: "source", lambda _: False)


def test_primary_cast_and_trees_survive_absent_and_present_observer():
    result = cast()
    ctrl = parse('{ edit = { participants = { num = 1; item[0] = { entityDef = "player"; } } } }')
    primary = write(ctrl)
    observer.add_cast(ctrl, result, "port/actor", "port/web", {})
    assert write(ctrl) == primary
    observer.add_cast(ctrl, result, "port/actor", "port/web", result.nodes)
    assert write(ctrl.find("edit", "participants")) == write(parse(primary).find("edit", "participants"))
    assert ctrl.scalar("edit", "thirdPersonParticipants", "item[1]", "entityDef") == '"port/actor"'
    primary_web = web().replace('"thirdPerson"', '""').replace('"thirdPerson_target"', '""')
    primary_web = primary_web.replace('"thirdPerson_instigator"', '""')
    assert observer.add_trees(primary_web, {}, "port/sync", "port/actor") == primary_web
    changed = observer.add_trees(primary_web, result.nodes, "port/sync", "port/actor")
    def trees(text):
        return parse_text(text).find("subWebs").find("subWeb").find("node").find("blendTrees").children
    assert trees(changed)[:3] == trees(primary_web)
    assert len(trees(changed)) == 6


def test_multiple_casts_preserve_disjoint_nodes_and_reject_conflicting_or_unsupported_roles():
    second = web().replace('node "above"', 'node "below"')
    assert set(cast(second=second).nodes) == {"kill/above", "kill/below"}
    assert set(cast(second=web()).nodes) == {"kill/above"}
    with pytest.raises(ValueError, match="conflicting observer tracks in alt and second"):
        cast(second=web().replace("md6/player.md6anim","md6/different.md6anim"))
    with pytest.raises(ValueError, match="second: unsupported authored observer player model"):
        cast(second=second.replace(observer.PLAYER_SOURCE,"rig/unknown"))


def test_gate_distinguishes_absent_unsupported_and_conflicting_authored_casts(tmp_path):
    from mounts.doom_eternal.eternal.audit.observer import assess
    (tmp_path / "mod.json").write_text(json.dumps({"snapmap-plus":{"salt":"abcdefgh"}}))
    expected = {"kills":[{"node":"kill/above"},{"node":"kill/below"}], "sync_entity":"port/sync"}
    def assess_source(ctrl=CTRL, second=None):
        _, docs = inputs(ctrl=ctrl, second=second)
        docs["entitydef","ai/example"] = '''{ edit = { renderModelInfo = { model = "rig/example"; }
          aiConstants = { syncMelee = { syncMeleeEntityDefs = { num = 2; item[0] = "alt"; item[1] = "second"; } } }
        } }'''
        src = SimpleNamespace(has=lambda t,n:(t,n) in docs, text=lambda t,n:docs[t,n])
        return assess(src,"ai/example",tmp_path,expected)
    assert assess_source(ctrl=CTRL.replace("thirdPersonParticipants","unused")) == (0,[])
    count, issues = assess_source(second=web().replace('node "above"', 'node "below"'))
    assert count == 2 and issues == ["missing emitted controller"]
    count, issues = assess_source(second=web().replace("md6/player.md6anim","md6/different.md6anim"))
    assert count == 1 and any("conflicting source tracks in alt and second" in i for i in issues)
    count, issues = assess_source(second=web().replace(observer.PLAYER_SOURCE,"rig/unknown"))
    assert count == 1 and any("unsupported authored observer player models" in i for i in issues)
    unused = web().replace('node "above"', 'node "not_playable"').replace(observer.PLAYER_SOURCE, "rig/unknown")
    assert assess_source(second=unused) == (1, ["missing emitted controller"])


def test_binary_writer_retargets_only_extracted_named_observer_assets():
    from mounts.doom_eternal.eternal.emit.stages.model import ModelStage
    from mounts.doom_eternal.eternal.rules.model import observer_rig
    stage = ModelStage()
    stage.recipe = {"skeletons":[], "meshes":[]}
    stage.step_turns_in_place = False
    stage._gore_bakes = lambda: {}
    stage.report, stage.excluded = {}, []
    stage.assets = [dict(name=name, family="anim", anim={"skeleton":observer_rig.SOURCE}, status=status)
                    for name,status in (("primary","extracted"),("external","extracted"),("absent","missing"),
                                        ("unrelated","extracted"))]
    stage._game_model_clips = lambda: ({"primary"},{"external":observer_rig.DEST,"absent":observer_rig.DEST})
    stage.stock = SimpleNamespace(has_name=lambda *args:True)
    calls = []
    stage._carry_on_game_skeleton = lambda asset,skeleton,dest="":calls.append((asset["name"],dest))
    stage._convert_binaries()
    assert calls == [("primary",""),("external",observer_rig.DEST)]
    assert {r["name"] for r in stage.excluded} == {"absent","unrelated"}


def test_observer_gate_follows_the_emitted_actors_and_controllers_parents(tmp_path):
    from mounts.sdk.doom2016.anim.anim_r1 import serialize_2016
    from mounts.sdk.doom2016.modfolder.names import NameMap
    from mounts.doom_eternal.eternal.audit.observer import assess
    from mounts.doom_eternal.eternal.rules.model.observer_rig import DEST

    _, docs = inputs()
    docs["entitydef", "ai/example"] = '''{ edit = { renderModelInfo = { model = "rig/example"; }
        aiConstants = { syncMelee = { syncMeleeEntityDefs = { num = 1; item[0] = "alt"; } } } } }'''
    source = SimpleNamespace(has=lambda t, n: (t, n) in docs, text=lambda t, n: docs[t, n])
    names = NameMap("abcdefgh")
    (tmp_path / "mod.json").write_text(json.dumps({"snapmap-plus": {"salt": names.salt}}))

    def asset(request, data):
        path = tmp_path / "assets" / request
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode() if isinstance(data, str) else data)

    def entity(name, body):
        asset(names.decl_path("entitydef", name), body)

    actor, controller = names.salted("ai/example"), names.salted("alt")
    entity("ai/example", '{ inherit = "' + names.salted("parents/actor") + '"; }')
    entity("parents/actor", '{ edit = { renderModelInfo = { model = "' + names.salted("rig/example") + '"; } } }')
    child = '{ inherit = "' + names.salted("parents/cast") + '";'
    entity("alt", child + " }")
    body = CTRL.replace('"player"', '"player/mp"').replace('"ai/example"', f'"{actor}"')
    for name in ("web/alternate", "rig/alternate"):
        body = body.replace(name, names.salted(name))
    entity("parents/cast", body)
    text = web().replace(observer.PLAYER_SOURCE, observer.PLAYER_GAME)
    for name in ("rig/alternate", "rig/example", "md6/ctrl.md6anim", "md6/player.md6anim", "md6/actor.md6anim"):
        text = text.replace(name, names.salted(name))
    asset(names.decl_path("animweb", "web/alternate"), text)
    asset(names.decl_path("md6def", "rig/alternate"), '{\nevents {\nanim "' + names.salted("md6/ctrl.md6anim")
          + '" {\nevent "ae_syncEnd" {\nframe 41\n}\n}\n}\n}')
    clip = serialize_2016(0, 0, DEST.encode(), [0] * 6, [0] * 6, bytes(0x92) + (39673).to_bytes(2, "big"))
    for track in ("ctrl", "player", "actor"):
        asset(names.anim_path(f"md6/{track}.md6anim"), clip)
    expected = {"kills": [{"node": "kill/above"}], "entity_def": actor, "sync_entity": controller}
    assert assess(source, "ai/example", tmp_path, expected) == (1, [])
    entity("alt", child + ' edit = { thirdPersonParticipants = { num = 0; } } }')
    assert "missing multiplayer player cast" in assess(source, "ai/example", tmp_path, expected)[1]


def test_first_person_chainsaw_cast_and_trees_wire_mp_helper():
    plan = SimpleNamespace(
        nodes={
            "chainsaw/front": SimpleNamespace(
                trees=[
                    SimpleNamespace(model="rig/primary", clip="md6/ctrl_saw.md6anim"),
                    SimpleNamespace(model=observer.FP_SAW_SOURCE, clip="md6/cut_front_chainsaw.md6anim"),
                ]
            )
        },
        participants=[{"entityDef": "gore/player/chainsaw", "attachJointName": "attach02"}],
    )
    nodes = observer.first_person_saw_nodes(
        plan,
        {"chainsaw/front"},
        lambda c: observer.SAW_RIG if "chainsaw" in c else "other",
        lambda d: d == observer.SAW_DEST,
    )
    assert nodes == {"chainsaw/front": "md6/cut_front_chainsaw.md6anim"}

    ctrl = parse('{ edit = { participants = { num = 1; item[0] = { entityDef = "player"; } } } }')
    observer.add_first_person_saw_cast(ctrl, plan, {})
    assert ctrl.scalar("edit", "participants", "num") == "1"
    observer.add_first_person_saw_cast(ctrl, plan, nodes)
    assert ctrl.scalar("edit", "participants", "num") == "2"
    assert ctrl.scalar("edit", "participants", "item[1]", "entityDef") == '"gore/player/mp_chainsaw"'
    assert ctrl.scalar("edit", "participants", "item[1]", "animSetName") == '"MP_helper"'

    fp_web = """{
props {
modelInfos {
"rig/primary" ""
}
}
subWebs {
subWeb "chainsaw" {
node "front" {
blendTrees {
tree {
modelIndex 0
blendEq "anim0 * scaledAnimRate"
anims {
alias {
name "md6/ctrl_saw.md6anim"
wrap WRAP_CLAMP
}
}
}
}
}
}
}
}"""
    out_web = observer.add_first_person_saw_trees(fp_web, nodes)
    assert f'"{observer.SAW_GAME}" "{observer.FP_SAW_ROLE}"' in out_web
    assert "cut_front_chainsaw.md6anim" in out_web
