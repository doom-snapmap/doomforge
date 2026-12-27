from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.chassis import shield


def fixture():
    docs = {("aicomponent_shield", "guard"): '''{
        edit = { shieldDefinitions = { num = 1; item[0] = {
            shieldExplodeDamage = "blast"; damageDecls = "incoming";
        } } }
    }''', ("damage", "blast"): '{ inherit = "radius_base"; }', ("damage", "radius_base"): "{}",
        ("damage", "incoming"): "{}"}
    return SimpleNamespace(
        recipe={"entity": {"shield_component": "guard"}, "non_inventory_damage": ["blast"]},
        plan={"damage": []}, plan_why={},
        src=SimpleNamespace(tree=lambda *key: parse(docs[key]), has=lambda *key: key in docs),
    )


def test_shield_blast_carries_damage_chain_without_player_filters():
    ctx = fixture()
    shield.plan_damage(ctx)
    shield.plan_damage(ctx)
    assert ctx.plan["damage"] == ["blast", "radius_base"]
    assert ctx.plan_why["damage blast"] == "aicomponent_shield guard shieldExplodeDamage"


def test_shield_blast_requires_non_inventory_damage():
    ctx = fixture()
    del ctx.recipe["non_inventory_damage"]
    with pytest.raises(ValueError, match="non_inventory_damage"):
        shield.plan_damage(ctx)


def test_actor_script_rebinds_the_unused_condition_on_particle_and_sound():
    from mounts.doom_eternal.eternal.rules.effects.fxbuild import _script_starts

    source = parse("""{ edit = { editEvents = {
        item[0] = { type = "FX_PARTICLE"; startCondition = { item[0] = "FX_OVERLOAD"; } }
        item[1] = { type = "FX_SOUND"; startCondition = { item[0] = "FX_OVERLOAD"; } }
        item[2] = { type = "FX_SOUND"; startCondition = { item[0] = "FX_BREAK"; } }
    } } }""")
    rows = []
    ctx = SimpleNamespace(recipe={"fx_script_starts": {"FX_OVERLOAD": "FX_TEST"}, "fx_script_raised": ["FX_TEST"]},
                          names=SimpleNamespace(fx="actor"), row=lambda *values: rows.append(values))
    supported = {"FX_TEST", "FX_BREAK"}
    _script_starts(ctx, source, "other", supported)
    assert not rows
    _script_starts(ctx, source, "actor", supported)
    assert len(rows) == 2
    events = source.find("edit", "editEvents")
    assert [ev.scalar("startCondition", "item[0]") for ev in events.children] == [
        '"FX_TEST"', '"FX_TEST"', '"FX_BREAK"']
    with pytest.raises(ValueError, match="already used"):
        _script_starts(ctx, source, "actor", supported)
    with pytest.raises(ValueError, match="invalid script FX binding"):
        _script_starts(ctx, source, "actor", {"FX_BREAK"})
    ctx.recipe["fx_script_starts"] = {"FX_UNKNOWN": "FX_FREE"}
    ctx.recipe["fx_script_raised"] = ["FX_FREE"]
    with pytest.raises(ValueError, match="no FX_UNKNOWN"):
        _script_starts(ctx, source, "actor", {"FX_FREE"})
