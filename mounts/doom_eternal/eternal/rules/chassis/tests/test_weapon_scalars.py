"""A source weapon can have zero, one or multiple corresponding host damage names."""
from unittest.mock import Mock

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.chassis.aibuild import _weapon_scalars


SOURCE = """{ edit = { damageGroups = { num = 1; item[0] = {
    groupName = "head";
    damageGroupScalarInfo = { num = 2;
        item[0] = { damageScale = 0.15; }
        item[1] = { damageDecl = "source/shot"; damageScale = 0.5; damageFlags = "FLAG"; }
    }
} } } }"""


def test_scalar_group_reindexes_expanded_rows_and_preserves_the_fallback():
    ctx = Mock()
    mapped = _weapon_scalars(ctx, "test", parse(SOURCE), {"source/shot": ["burst", "burst2"]})
    assert mapped.scalar("num") == "1" and mapped.scalar("item[0]", "groupName") == '"head"'
    table = mapped.find("item[0]", "damageGroupScalarInfo")
    assert table.scalar("num") == "3"
    assert table.scalar("item[0]", "damageScale") == "0.15"
    assert [table.scalar(f"item[{i}]", "damageDecl") for i in (1, 2)] == ['"burst"', '"burst2"']
    assert table.scalar("item[2]", "damageFlags") == '"FLAG"'
    assert table.scalar("item[2]", "damageScale") == "0.5"
    assert ctx.stock_ref.call_count == 2


def test_no_equivalent_requires_an_explicit_drop():
    ctx = Mock()
    mapped = _weapon_scalars(ctx, "test", parse(SOURCE), {"source/shot": []})
    assert mapped.scalar("item[0]", "damageGroupScalarInfo", "num") == "1"
    ctx.drop.assert_called_once()


@pytest.mark.parametrize("mapping", [{}, {"source/shot": ["a", "a"]}, {"source/shot": [], "other": []}])
def test_ambiguous_damage_aliases_fail(mapping):
    with pytest.raises(ValueError):
        _weapon_scalars(Mock(), "test", parse(SOURCE), mapping)


@pytest.mark.parametrize("group, head", [("head", True), ("chest", False)])
def test_peak_from_mitigation_collection_matches_source_and_limits_head_kill_flag(monkeypatch, group, head):
    from mounts.doom_eternal.eternal.rules.chassis import aibuild

    behavior = parse("""{ edit = { damageBehaviors = { damageMitigationInfo = {
        num = 1; item[0] = { damageScale = 5; damageCollection = "family"; }
    } } } }""")
    collection = parse('{ edit = { damageDecls = { num = 1; item[0] = "source/shot"; } } }')
    sources = {("aibehavior", "actor"): behavior, ("aidamagedeclcollection", "family"): collection}
    monkeypatch.setattr(aibuild, "_resolved", lambda ctx, kind, name: sources[(kind, name)])
    ctx = Mock()
    ctx.names.behavior = "actor"
    aliases = {"source/shot": ["burst", "mastery"]}
    peaks = aibuild._weapon_peaks(ctx, aliases)
    assert peaks == {"source/shot": 5}
    with pytest.raises(ValueError, match="expected distinct mapped weapon damage"):
        aibuild._weapon_peaks(ctx, {"source/shot": []})
    source = SOURCE.replace('"head"', f'"{group}"').replace('"FLAG";', '{ headShot = true; }')
    result = _weapon_scalars(ctx, "test", parse(source), aliases, peaks)
    table = result.find("item[0]", "damageGroupScalarInfo")
    assert table.scalar("item[0]", "damageScale") == "0.15"
    for i in range(1, 3):
        assert float(table.scalar(f"item[{i}]", "damageScale")) == 2.5
        assert (table.scalar(f"item[{i}]", "damageFlags", "headShot") == "true") == head

def test_armor_is_preserved_and_explicitly_cleared_groups_remain_empty():
    fields = "armoredDamageScale = 0.1; armorDamageScale = 2; damageScale = 0.15;"
    src = parse(SOURCE.replace("damageScale = 0.15;", fields))
    out = _weapon_scalars(Mock(), "test", src, {"source/shot": ["burst"]})
    row = out.find("item[0]", "damageGroupScalarInfo", "item[0]")
    assert row.scalar("armoredDamageScale") == "0.1"
    assert row.scalar("armorDamageScale") == "2"
    assert row.scalar("damageScale") == "0.15"
    src.find("edit", "damageGroups", "item[0]", "damageGroupScalarInfo").set("num", "0")
    out = _weapon_scalars(Mock(), "test", src, {})
    assert out.scalar("item[0]", "damageGroupScalarInfo", "num") == "0"
    assert out.find("item[0]", "damageGroupScalarInfo", "item[0]") is None
