"""Contact damage, inherited target points, and missing armor variants."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.chassis.aibuild import _trace_alias, build_targeting
from mounts.doom_eternal.eternal.rules.model.kits import absent_armor


def test_charge_contact_reuses_the_authored_sprint_head_trace():
    edit = parse("""{
        autoSphereModelTraces = { num = 3;
            item[0] = { webNode = "web/run"; traceGroup = "push"; damageDecl = "force"; }
            item[1] = { webNode = "web/sprint"; traceGroup = "push"; damageDecl = "force"; }
            item[2] = { webNode = "web/sprint"; traceGroup = "face"; damageDecl = "hit"; }
        }
    }""")
    alias = {"from": "web/sprint", "to": "web/run", "group": "face"}
    traces = edit.get("autoSphereModelTraces")
    with pytest.raises(ValueError):
        _trace_alias(edit, dict(alias, to="web/walk"))
    with pytest.raises(ValueError):
        _trace_alias(edit, dict(alias, group="missing"))
    _trace_alias(edit, alias)
    assert traces.scalar("num") == "4"
    assert traces.scalar("item[2]", "webNode") == '"web/sprint"'
    assert traces.scalar("item[3]", "webNode") == '"web/run"'
    assert traces.scalar("item[3]", "traceGroup") == '"face"'
    assert traces.scalar("item[3]", "damageDecl") == '"hit"'
    with pytest.raises(ValueError):
        _trace_alias(edit, alias)


def test_target_points_retained_when_a_child_only_disables_lock_on(monkeypatch):
    trees = {
        "base": parse('{ inherit = "default/ai"; edit = { targetPoints = { num = 1; '
                      'item[0] = { tagName = "head"; } } } }'),
        "child": parse('{ inherit = "base"; edit = { lockable = false; } }'),
    }
    src = SimpleNamespace(tree=lambda t, name: trees[name], has=lambda t, name: name in trees)
    ctx = SimpleNamespace(src=src, recipe={}, names=SimpleNamespace(targeting="child"), add=Mock())
    def convert(ctx, tree, *args, origins):
        head = tree.find("edit", "targetPoints", "item[0]", "tagName")
        assert origins[head] == ("targeting/base", "edit.targetPoints.item[0].tagName", '"head"')
        assert origins[tree.find("edit", "lockable")][0] == "targeting/child"
        return tree

    monkeypatch.setattr("mounts.doom_eternal.eternal.rules.chassis.aibuild.transform", convert)
    build_targeting(ctx)
    out = ctx.add.call_args.args[0].root
    assert out.scalar("edit", "targetPoints", "item[0]", "tagName") == '"head"'
    assert out.scalar("edit", "lockable") == "false"


def test_missing_armor_must_match_the_damage_group_and_spawn_chance():
    actor = parse("""{
        edit = {
            aiEditable = { spawnSettings = { chanceMissingArmor = {
                num = 1; item[0] = { damageGroup = "head"; missingChance = 100; }
            } } }
            actorEditable = { entityDamageComponent = { entityDamage = "body"; } }
        }
    }""")
    damage = parse("""{ edit = { damageGroups = { num = 1;
        item[0] = { groupName = "head"; locationArmor = 0; hideMeshes = { num = 1; item[0] = "plate"; } }
    } } }""")
    def tree(kind, name):
        return {"unit": actor, "body": damage}[name]

    mapping = {"plate": ["slice"]}
    assert absent_armor(tree, "unit", mapping) == {"plate", "slice"}
    with pytest.raises(ValueError):
        absent_armor(tree, "unit", {"wrong": ["slice"]})
    group = damage.find("edit", "damageGroups", "item[0]")
    group.set("locationArmor", "300")
    with pytest.raises(ValueError):
        absent_armor(tree, "unit", mapping)
    group.set("locationArmor", "0")
    actor.find("edit", "aiEditable", "spawnSettings", "chanceMissingArmor", "item[0]").set("missingChance", "50")
    with pytest.raises(ValueError):
        absent_armor(tree, "unit", mapping)
