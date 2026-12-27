"""mounts.doom_eternal.eternal.rules.gore.fields: every gore field no rule carries is dropped with its own reason."""

from __future__ import annotations

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.ledger import policy
from mounts.doom_eternal.eternal.rules.gore import fields as GF


class _Ctx:
    def __init__(self):
        self.dropped = []

    def drop(self, decl, t16, key, value, src, reason):
        self.dropped.append((src, key, reason))


_WOUND = parse("""{ edit = { woundFlags = "WOUND_FLAGS_ENABLE";
  damageRequirements = { damageRange = { minRange = 800; maxRange = -1; } }
  visuals = { goreSpray = { sprayFX = "FX_GORE_SPRAY_1"; coneAngle = 45; decalParms = { num = 1; item[0] = {
    decalMat = "textures/decals/blood"; } } } }
  destructibles = { num = 1; item[0] = { decl = "destructible/x"; stat = "STAT_X"; } }
  excludeWounds = { num = 1; item[0] = "demon/other"; } } }""")


def test_a_converted_wounds_uncarried_fields_are_dropped_each_with_its_reason():
    ctx = _Ctx()
    GF.account(ctx, {"gun": _WOUND}, "demon/", {"gun"}, {}, {})
    keys = {k: r for _s, k, r in ctx.dropped}
    assert "edit.damageRequirements.damageRange.maxRange" in keys
    assert "edit.visuals.goreSpray.coneAngle" in keys and "edit.visuals.goreSpray.decalParms" in keys
    assert "edit.destructibles.item[0].stat" in keys and "edit.excludeWounds" in keys
    # what a rule carries is not dropped here (a key a rule both reads and this drops counts as carried)
    assert not any(k.endswith(("sprayFX", "woundFlags")) or k == "edit.destructibles.item[0].decl"
                   for k in keys)
    assert all(s == "gorewounds/demon/gun" for s, _k, _r in ctx.dropped)
    # the decals are a borrow, the rest written deviations, none a gate (a gate leaves the item unhandled)
    assert policy.category(keys["edit.visuals.goreSpray.decalParms"]) == "borrow"
    assert all(policy.category(r) != "gate" for r in keys.values())


def test_a_wound_the_port_does_not_convert_is_dropped_whole_with_the_conversions_reason():
    ctx = _Ctx()
    GF.account(ctx, {"gun": _WOUND, "icy": _WOUND}, "demon/", {"gun"}, {"icy": "an Eternal weapon's look"}, {})
    whole = [(s, k, r) for s, k, r in ctx.dropped if s == "gorewounds/demon/icy"]
    assert whole == [("gorewounds/demon/icy", "", "a wound the port does not convert: an Eternal weapon's look")]


def test_a_containers_fields_2016_has_no_place_for_are_dropped():
    ctx = _Ctx()
    c = parse('{ edit = { model = "m"; confettiCheatCodeOverride = { fxDecl = "x"; } bloodPools = { num = 1; } } }')
    GF.account(ctx, {}, "demon/", set(), {}, {"ai/demon": c})
    keys = {k for _s, k, _r in ctx.dropped}
    assert keys == {"edit.confettiCheatCodeOverride", "edit.bloodPools"}


def test_cross_folder_wounds_keep_the_exact_source_name_for_drops():
    ctx = _Ctx()
    GF.account(ctx, {"skin": _WOUND, "arm": _WOUND}, {"skin": "skin", "arm": "variant/arm"}, set(), {}, {})
    assert {src for src, _, _ in ctx.dropped} == {"gorewounds/skin", "gorewounds/variant/arm"}
