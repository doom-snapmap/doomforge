from types import SimpleNamespace

import pytest

from mounts.doom_eternal.eternal.rules.animation.inherited import inherit_events, participant_rows
from mounts.doom_eternal.eternal.rules.sync import plan
from mounts.doom_eternal.eternal.rules.sync.tests.test_observer import inputs
from mounts.doom_eternal.eternal.rules.sync.observer import read


def fixture():
    docs = {
        ("md6def", "actor"): '{\ninit {\ninherit "middle"\n}\n}',
        ("md6def", "middle"): '{\ninit {\ninherit "body"\n}\n}',
        ("md6def", "body"): '{\ninit {\nmesh "shared.md6mesh"\n}\n}',
        ("md6def", "cut"): '{\ninit {\ninherit "cutparent"\n}\n}',
        ("md6def", "cutparent"): '{\ninit {\nmesh "shared_cut.md6mesh"\n}\n}',
        ("entitydef", "helper"): '''{ edit = {
            renderModelInfo = { model = "cut"; }
            goreComponent = { goreContainer = "cuts"; }
        }}''',
    }
    web = '''{
props {
modelInfos {
"body" ""
"body" "thirdPerson_target"
"cutparent" ""
}
}
}'''
    node = plan.SyncNode("kill", "front", [plan.Tree(i, model, "clip", "WRAP_CLAMP")
                                          for i, model in enumerate(["body", "body", "cutparent"])])
    cast = SimpleNamespace(web="web", web_text=web, target_model="actor", nodes={node.path: node},
                           models=["body", "body", "cutparent"],
                           participants=[{"type": "HELPER", "entityDef": "helper"}])
    return cast, docs, node


def test_inherited_target_and_helpers_keep_observer_separate():
    cast, docs, node = fixture()
    plan._bind_variants(cast, lambda t, n: docs.get((t, n)))
    assert cast.models == ["actor", "body", "cut"]
    assert [tree.model for tree in node.trees] == cast.models


def test_inherited_mesh_change_is_not_a_track_match():
    cast, docs, node = fixture()
    docs["md6def", "actor"] = '{\ninit {\ninherit "body"\nmesh "other.md6mesh"\n}\n}'
    plan._bind_variants(cast, lambda t, n: docs.get((t, n)))
    assert node.trees[0].model == "body"


def test_duplicate_slot_fails():
    cast, docs, _ = fixture()
    cast.web_text = cast.web_text.replace("thirdPerson_target", "")
    with pytest.raises(ValueError, match="ambiguous"):
        plan._bind_variants(cast, lambda t, n: docs.get((t, n)))


def test_inherited_observer_needs_matching_source_track():
    cast, docs = inputs()
    cast.eternal_entity, cast.target_model = "ai/variant", "rig/variant"
    docs["md6def", "rig/variant"] = '{\ninit {\ninherit "rig/example"\n}\n}'
    docs["md6def", "rig/example"] = '{\ninit {\nmesh "body.md6mesh"\n}\n}'
    assert "kill/above" in read(cast, lambda t, n: docs.get((t, n))).nodes
    docs["md6def", "rig/variant"] = '{\ninit {\ninherit "rig/other"\n}\n}'
    assert read(cast, lambda t, n: docs.get((t, n))) is None


def test_sync_edits_keep_parent_clip_and_child_override():
    child = '''{
init {
inherit "body"
}
events {
anim "charge" {
event "child" {
}
}
}
}'''
    parent = '''{
events {
anim "charge" {
event "parent" {
}
}
anim "kill" {
event "ae_goreEnableByName" {
}
}
}
}'''
    out = inherit_events(child, parent)
    assert 'inherit "body"' in out
    assert 'event "child"' in out and 'event "parent"' not in out
    assert 'event "ae_goreEnableByName"' in out

def test_report_uses_nearest_inherited_clip_without_changing_source_rows():
    _, docs, _ = fixture()
    rows = [{"md6def": actor, "clip": clip} for actor, clip in
            [("body", "hit"), ("middle", "hit"), ("body", "turn"), ("actor", "turn")]]
    effective = participant_rows(lambda t, n: docs.get((t, n)), rows, {"actor"})
    assert len(rows) == 4
    assert effective == rows + [{"md6def": "actor", "clip": "hit"}]
