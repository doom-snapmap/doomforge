from types import SimpleNamespace

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.chassis.aibuild import _bind_inherited_graphs
from mounts.doom_eternal.eternal.rules.chassis.core import Ctx, PREFIX
from mounts.doom_eternal.eternal.treatment import behavior_graphs


def test_fast_order_uses_requested_sprint_node_only():
    import pytest

    from mounts.sdk.doom2016.decls.movement import movement_graph
    from mounts.doom_eternal.eternal.rules.chassis.aibuild import _running_state

    graph = parse('''{ subGraphs = {
      item[0] = { object = { name = "slow"; walkState = "WALKSTATE_RUNNING"; nodes = {
        item[0] = { object = { name = "step"; nodeFlags = "MOVE_NODE_DEFAULT"; stateName = "step"; } }
      } } }
      item[1] = { object = { name = "fast"; walkState = "WALKSTATE_SPRINTING"; nodes = {
        item[0] = { object = { name = "dash"; nodeFlags = "MOVE_NODE_DEFAULT"; stateName = "dash"; } }
      } } }
    } }''')
    root = movement_graph(graph)
    assert _running_state(root, "WALKSTATE_SPRINTING") == '"dash"'
    changed = root.find("edit", "subGraphs", "subGraph", "nodes", "node", "object", "object")
    assert changed.scalar("stateName") == '"dash"'
    assert changed.scalar("name") == '"step"'
    with pytest.raises(ValueError):
        _running_state(root, "unknown")


def test_disabled_aim_link_stays_disabled():
    from mounts.sdk.doom2016.decls.movement import movement_graph

    graph = parse('''{ subGraphs = { item[0] = { object = { name = "chase"; nodes = {
      item[0] = { object = { name = "fast"; nodeFlags = "MOVE_NODE_DEFAULT"; } }
      item[1] = { object = { name = "aim"; nodeFlags = "MOVE_NODE_MODIFIED"; } }
    } } } } links = { item[0] = { object = { name = "fast_to_aim"; startNode = "fast";
      endNode = "aim"; enabled = false; rejectReason = "MOVEREJECT_AIM"; } } } }''')
    link = movement_graph(graph).find("edit", "subGraphs", "subGraph", "links", "fast", "link")
    assert link.scalar("object", "object", "enabled") == "false"


def test_packages_that_inherit_the_same_behavior_keep_distinct_emitted_references():
    from mounts.doom_eternal.eternal.rules.chassis import build, names

    source = {
        ("entitydef", "base"): '{ edit = { aiEditable = { behaviors = { decl = "behaviors/first/combat"; } } } }',
        ("entitydef", "actors/first"): '{ inherit = "base"; }',
        ("entitydef", "actors/second"): '{ inherit = "base"; }',
        ("aibehavior", "behaviors/first/combat"): '{ edit = {} }',
    }

    def tree(kind, name):
        return parse(source[kind, name]) if (kind, name) in source else None

    for package, expected in (("first", "behaviors/first/combat"), ("second", "behaviors/second/combat")):
        ctx = Ctx(None, None, None, set())
        actor = "actors/" + package
        ctx.names = names.read(package, {"entity": {"entitydef": actor}}, tree, actor)
        ctx.plan = dict.fromkeys(("damage", "projectiles", "projectile_ents", "fx_ents", "ammo", "weapons", "fx",
                                  "ribbons", "impacts", "targeting_extra"), [])
        build.plan(ctx)
        assert ctx.names.behavior == "behaviors/first/combat"
        assert ctx.names.host_behavior == expected
        assert ctx.carried_ref(("aibehavior",), ctx.names.behavior) == PREFIX + expected


def test_binding_the_graphs_from_an_ancestor_preserves_sibling_settings_and_explicit_empty_overrides():
    source = {
        "child": '{ inherit = "base"; edit = { movementBehaviors = { runMoveMin = 1; } } }',
        "base": '{ edit = { movementBehaviors = { movementGraph = "march"; } damageBehaviors = { painGraph = "hurt"; } } }',
    }
    ctx = Ctx(SimpleNamespace(has=lambda t,n: n in source, tree=lambda t,n: parse(source[n])), None, None, set())
    ctx.names = SimpleNamespace(behavior="child", host_behavior="behaviors/example/child")
    edit = parse(source["child"]).get("edit")
    _bind_inherited_graphs(ctx, edit)
    assert edit.scalar("movementBehaviors", "movementGraph") == f'"{PREFIX}march"'
    assert edit.scalar("damageBehaviors", "painGraph") == f'"{PREFIX}hurt"'
    assert edit.scalar("movementBehaviors", "runMoveMin") == "1"
    assert [r["eternal_decl"] for r in ctx.table] == ["aibehavior/base", "aibehavior/base"]
    source["child"] = '{ inherit = "base"; edit = { movementBehaviors = { movementGraph = ""; } } }'
    edit = parse(source["child"]).get("edit")
    _bind_inherited_graphs(ctx, edit)
    assert edit.scalar("movementBehaviors", "movementGraph") == '""'
    assert edit.scalar("damageBehaviors", "painGraph") == f'"{PREFIX}hurt"'


def test_an_unbound_graph_and_a_reference_to_another_members_graph_both_fail():
    pre = "mods/abcd1234/"
    report = {"names":{"entitydef":pre+"actor"}, "salt":"abcd1234"}
    actor = '{ edit = { aiEditable = { behaviors = { decl = "mods/abcd1234/native"; } } } }'
    source = parse('{ edit = { movementBehaviors = { movementGraph = "march"; } damageBehaviors = { painGraph = "hurt"; } } }')
    graph = '{ edit = { subGraphs = { subGraph = { nodes = { node = {} } } } } }'
    decls = {("entitydef","actor"):actor, ("aimovementgraph","march"):graph, ("aipaingraph","hurt"):graph}
    for movement, pain, expected in (("other","hurt",[False,True]),("march","hurt",[True,True]),("march","",[True,False])):
        decls["aibehavior","native"] = ('{ edit = { movementBehaviors = { movementGraph = "'+pre+movement+
            '"; } damageBehaviors = { painGraph = "'+(pre+pain if pain else "")+'"; } } }')
        rows = []
        behavior_graphs(rows,decls,report,source)
        assert [r["ok"] for r in rows] == expected
    del decls["aimovementgraph","march"]
    rows = []
    behavior_graphs(rows,decls,report,source)
    assert not rows[0]["ok"]
