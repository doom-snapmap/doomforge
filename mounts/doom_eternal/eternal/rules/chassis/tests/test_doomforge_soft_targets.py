from types import SimpleNamespace

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.chassis.aibuild import _inherit_headshot_scalars, _soft_targets
from mounts.doom_eternal.eternal.rules.chassis.core import Ctx, OutDecl


def test_headshot_table_is_inherited_only_when_every_override_loses_its_damage_filter():
    text = """{ edit = { damageGroups = { num = 1;
        item[0] = { groupName = "head"; damageGroupScalarInfo = { num = 2;
            item[0] = { damageDecl = "bolt"; }
            item[1] = { damageDecl = "bolt_upgraded"; damageScale = 1; }
        } }
    } } }"""
    for carried, raw, expected in ((False, text, False), (True, text, True),
                                   (False, text.replace('damageDecl = "bolt";', ''), True),
                                   (False, text.replace('"head"', '"chest"'), True)):
        ctx = Ctx(SimpleNamespace(has=lambda *_: True, tree=lambda *_: parse(raw)), None, None, set())
        ctx.names = SimpleNamespace(entity_damage="fixture")
        if carried:
            ctx.carry("damage", "bolt")
        tree = parse(raw)
        _inherit_headshot_scalars(ctx, tree, "entitydamage/fixture")
        assert (tree.find("edit", "damageGroups", "item[0]", "damageGroupScalarInfo") is not None) == expected
        assert bool(ctx.dropped) != expected


def test_static_weak_points_preserve_the_hit_amount_and_conditional_ones_explain_the_drop():
    damage = """{ inherit = "parent"; edit = { damageGroups = { num = 4;
        item[0] = { weakPoint = true; }
        item[1] = { weakPoint = true; }
        item[2] = { weakPoint = true; }
        item[3] = { weakPoint = false; }
    } } }"""
    source = {
        ("entitydamage", "fixture"): damage,
        ("entitydamage", "parent"): """{ edit = { damageGroups = { num = 4;
            item[0] = { groupName = "head"; }
            item[1] = { groupName = "cannon"; }
            item[2] = { groupName = "leg"; ignoreWeakPointDamages = { num = 1; item[0] = "fixture"; } }
            item[3] = { groupName = "arm"; }
        } } }""",
        ("gorewounds", "cut"): '{ inherit = "wound_template"; }',
        ("gorewounds", "wound_template"): '{ edit = { damageGroupWeakpointToDisable = "Cannon"; } }',
    }
    ctx = Ctx(SimpleNamespace(has=lambda t, n: (t, n) in source,
                              tree=lambda t, n: parse(source[t, n])), None, None, set())
    ctx.names = SimpleNamespace(entity_damage="fixture")
    ctx.out["gorewounds", "cut"] = OutDecl("gorewounds", "cut", parse("{}"), ["gorewounds/cut"])
    targets = _soft_targets(ctx, parse(damage), "entitydamage/fixture")
    assert targets == {"item[0]": "true", "item[3]": "false"}
    assert [(row["key"], row["eternal_key"]) for row in ctx.table] == [
        (f"edit.damageGroups.item[{i}].softTarget", f"edit.damageGroups.item[{i}].weakPoint") for i in (0, 3)]
    assert [(row["key"], row["reason"].split(";")[0]) for row in ctx.dropped] == [
        ("edit.damageGroups.item[1].weakPoint", "a wound disables this weak point for the affected actor"),
        ("edit.damageGroups.item[2].weakPoint", "this weak point excludes specific damage declarations")]
