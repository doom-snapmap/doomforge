"""A demon's decl plan read from its closure, with a retail Tyrant control."""
from __future__ import annotations

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.chassis import plan as PL

DECLS = {
    ("entitydef", "ai/demo"): '''{ inherit = "ai/default_demo"; edit = { fxDecl = "character/demo/demo";
        targetingDecl = "characters/demo";
        actorConstants = { footstepEffectTable = "impacteffect/footsteps/demo";
                           ledgeGrabEffectTable = "impacteffect/footsteps/other_demon"; }
        startingInventory = { num = 1; item[0] = { startSlot = "EQUIPPED"; inventoryDecl = "weapon/ai/demo/gun"; } }
        aiConstants = { syncMelee = { syncMeleeEntityDefs = { num = 1; item[0] = "syncmelee/demo"; } } }
        aiEditable = { spawnSettings = { spawnFXEntityDef = "fx/spawn_demo"; } } } }''',
    ("entitydef", "ai/default_demo"): '{ inherit = "ai/default"; }',
    ("entitydef", "ai/default"): '{ class = "idAI2"; }',
    ("entitydef", "syncmelee/demo"): '{ edit = { damage = "damage/melee/sync_kill_demo"; } }',
    ("entitydef", "fx/spawn_demo"): '{ inherit = "func/fx"; edit = { fxEffect = "character/generic/spawn_demo"; } }',
    ("entitydef", "func/fx"): '{ class = "idEntityFx"; }',
    ("entitydef", "projectile_ent/ai/demo/shot"): '''{ inherit = "projectile_ent/base/plasma";
        edit = { projectileDecl = "projectile/ai/demo/shot"; targetingDecl = "projectiles/fireball"; } }''',
    ("entitydef", "projectile_ent/base/plasma"): '''{ class = "idProjectile_Rocket";
        edit = { projectileDecl = "projectile/base/plasma"; } }''',
    ("weapon", "weapon/ai/demo/gun"): '''{ inherit = "weapon/ai/rifle"; edit = { initialAmmoDecl = "ammo/ai/demo/shot";
        weaponFX = "character/demo/gun"; meleeProjectile = "projectile/player/punch"; } }''',
    ("weapon", "weapon/ai/rifle"): '{ edit = { meleeProjectile = "projectile/player/punch"; } }',
    ("ammo", "ammo/ai/demo/shot"): '{ edit = { projectileDecl = "projectile/ai/demo/shot"; } }',
    ("projectile", "projectile/ai/demo/shot"): '''{ inherit = "projectile/base/plasma"; edit = {
        damageDecl = "damage/ai/demo/shot"; splashDamageDecl = "damage/ai/demo/shot_splash";
        notHitscanInfo = { entityDef = "projectile_ent/ai/demo/shot"; } } }''',
    ("projectile", "projectile/base/plasma"): '''{ edit = { damageDecl = "damage/firearm/plasma_rifle";
        fxDecl = "character/demo/plasma_trail"; } }''',
    ("projectile", "projectile/player/punch"): '{ edit = { damageDecl = "damage/player/punch"; } }',
    ("damage", "damage/ai/demo/shot"): '{ inherit = "damage/ai/range_base"; }',
    ("damage", "damage/ai/demo/shot_splash"): '{ }',
    ("damage", "damage/ai/range_base"): '{ }',
    ("damage", "damage/firearm/plasma_rifle"): '{ }',
    ("damage", "damage/player/punch"): '{ }',
    ("damage", "damage/melee/sync_kill_demo"): '{ }',
    ("fx", "character/demo/demo"): '{ edit = { item = "character/demo/other_fx"; } }',
    ("fx", "character/demo/gun"): '{ }',
    ("fx", "character/demo/plasma_trail"): '{ }',
    ("fx", "character/demo/other_fx"): '{ }',
    ("fx", "character/generic/spawn_demo"): '{ }',
    ("impacteffect", "impacteffect/footsteps/demo"): '{ inherit = "impacteffect/footsteps/ai_default"; }',
    ("impacteffect", "impacteffect/footsteps/ai_default"): '{ }',
    ("impacteffect", "impacteffect/footsteps/other_demon"): '{ }',
    ("targeting", "characters/demo"): '{ edit = { damage = "damage/firearm/plasma_rifle"; } }',
    ("targeting", "projectiles/fireball"): '{ inherit = "projectiles/base"; }',
    ("targeting", "projectiles/base"): '{ }',
}


def _derive(decls=DECLS):
    trees = {k: parse(v) for k, v in decls.items()}
    types = {t for t, _n in decls}
    return PL.derive(types, lambda t: [n for tt, n in decls if tt == t], lambda t, n: trees.get((t, n)),
                     "ai/demo", "characters/demo")


def test_summon_carries_its_body_effect_without_a_map_teleport():
    decls = dict(DECLS)
    decls["entitydef", "ai/demo"] = '{ edit = { behavior = "behaviors/owner"; } }'
    decls["aibehavior", "behaviors/owner"] = '{ edit = { customInfo = { friendlyToSpawn = "ai/child"; } } }'
    decls["entitydef", "ai/child"] = DECLS["entitydef", "ai/demo"]
    plan, _ = _derive(decls)
    assert "character/demo/demo" in plan["fx"]
    assert "fx/spawn_demo" not in plan["fx_ents"]


def test_directly_fired_parent_collects_its_own_overridden_references():
    decls = dict(DECLS)
    decls["entitydef", "ai/demo"] = '{ edit = { first = "projectile/ai/demo/shot"; second = "projectile/base/plasma"; } }'
    plan, why = _derive(decls)
    assert "damage/firearm/plasma_rifle" in plan["damage"]
    assert why["projectile", "projectile/base/plasma"] == "entitydef ai/demo edit.second"


def test_fx_group_and_name_labels_do_not_select_ribbons():
    decls = dict(DECLS)
    decls["fx", "character/demo/demo"] = '''{ edit = { editEvents = { item[0] = {
        group = "group_label"; name = "event_label"; ribbon2Decl = "actual_ribbon"; } } } }'''
    for name in ("group_label", "event_label", "actual_ribbon"):
        decls["ribbon2", name] = "{ }"
    plan, _ = _derive(decls)
    assert plan["ribbons"] == ["actual_ribbon"]


def test_the_name_scan_does_not_credit_a_field_or_a_text_fallback():
    from mounts.sdk.core.ledger import Ledger, observe, session, track

    ledger = Ledger("demo")

    def tree(k, n):
        if k == "md6def":
            raise ValueError("raw decl")
        return track(parse('{ tag = "marker"; }'), n)

    def text(k, n):
        observe("decl.text", n)
        return 'joint "marker"'

    with session(ledger):
        assert list(PL._scalars("weapon", "w", tree, text)) == [(("tag",), "marker")]
        assert list(PL._scalars("md6def", "m", tree, text)) == [(("#0", "joint"), "marker")]
    assert not ledger.observed


def test_the_walk_plans_what_the_demon_fires_and_plays():
    plan, why = _derive()
    assert plan["weapons"] == ["weapon/ai/demo/gun", "weapon/ai/rifle"]
    assert plan["ammo"] == ["ammo/ai/demo/shot"]
    assert plan["projectiles"] == ["projectile/ai/demo/shot", "projectile/base/plasma"]
    assert plan["projectile_ents"] == ["projectile_ent/ai/demo/shot", "projectile_ent/base/plasma"]
    assert set(plan["damage"]) == {"damage/ai/demo/shot", "damage/ai/range_base", "damage/ai/demo/shot_splash"}
    assert plan["fx_ents"] == []          # the teleport-in is DOOM 2016's own (aibuild.build_spawn_fx)
    assert set(plan["fx"]) == {"character/demo/demo", "character/demo/gun", "character/demo/plasma_trail"}
    assert plan["impacts"] == ["impacteffect/footsteps/demo"]
    assert plan["targeting_extra"] == ["projectiles/fireball", "projectiles/base"]
    assert why[("weapon", "weapon/ai/demo/gun")].startswith("entitydef ai/demo edit.startingInventory")


def test_the_walk_leaves_out_what_the_demon_receives_and_what_other_stages_carry():
    plan, _why = _derive()
    every = {n for v in plan.values() for n in v}
    # the parent's own damage is overridden by the child; the player's punch is the rifle form's melee
    assert "damage/firearm/plasma_rifle" not in every and "projectile/player/punch" not in every
    # The sync stage owns kill damage. Impact tables inline parent surfaces, and the engine supplies func/fx.
    assert "damage/melee/sync_kill_demo" not in every and "impacteffect/footsteps/other_demon" not in every
    assert "impacteffect/footsteps/ai_default" not in every and "func/fx" not in every
    # an effect's own items are the effect stage's
    assert "character/demo/other_fx" not in every


FIRST = "tyrant"


def test_the_tyrant_walk_carries_its_owned_decls_and_skips_the_unreferenced_telegraph():
    from mounts.sdk.core import paths as P, package
    from mounts.doom_eternal.eternal.read.decls import EternalDecls

    inv = P.sources(FIRST) / "inventory.json"
    if not inv.is_file():
        pytest.skip(f"the first demon's extracted closure is not here ({inv})")
    src = EternalDecls(inv)
    ent = package.load(FIRST).source["entity"]
    tree = lambda t, n: src.tree(t, n) if n and src.has(t, n) else None
    plan, _why = PL.derive({t for t, _n in src.rows}, lambda t: [n for tt, n in src.rows if tt == t], tree, ent,
                           tree("entitydef", ent).scalar("edit", "targetingDecl").strip('"'),
                           lambda t, n: src.text(t, n) if n and src.has(t, n) else None)
    assert {k: len(names) for k, names in plan.items()} == {
        "damage": 19, "projectiles": 6, "projectile_ents": 6, "ammo": 4, "weapons": 4, "fx_ents": 6,
        "fx": 11, "ribbons": 3, "impacts": 7, "targeting_extra": 2,
    }
    assert "ai/superheavy/tyrant/seeker_telegraph" not in plan["fx_ents"]

def test_hurt_effect_carries_its_damage_and_volume_at_host_scale():
    from types import SimpleNamespace

    from mounts.doom_eternal.eternal.rules.chassis import build
    from mounts.doom_eternal.eternal.rules.chassis.core import Ctx, PREFIX, length, transform
    from mounts.doom_eternal.eternal.rules.effects.fxbuild import FX_RULES

    decls = dict(DECLS)
    decls["fx", "character/demo/demo"] = """{ edit = { editEvents = { num = 1;
        item[0] = { type = "FX_HURT_TRIGGER"; hurtTriggerParms = {
          triggerDef = "trigger/demo"; periodMS = 100; velocity = { z = 20; }
          damageDecl = "damage/demo"; } } } } }"""
    decls["entitydef", "trigger/demo"] = """{ class = "idTrigger_Hurt"; edit = {
        clipModelInfo = { size = { x = 0.624; } offset = { z = 0.624; } }
        damageDecl = "damage/demo"; wait = 0.05; } }"""
    decls["damage", "damage/demo"] = "{}"
    plan, _ = _derive(decls)
    assert "damage/demo" in plan["damage"] and plan["fx_ents"] == ["trigger/demo"]
    src = SimpleNamespace(tree=lambda t, n: parse(decls[t, n]))
    corpus = SimpleNamespace(has=lambda *a, **kw: True, is_enum_value=lambda v: False)
    ctx = Ctx(src, corpus, None, set())
    ctx.plan = plan
    ctx.carry("entitydef", "trigger/demo")
    ctx.carry("damage", "damage/demo")
    build.build_fx_entities(ctx)
    trigger = ctx.out["entityDef", "trigger/demo"].root
    assert trigger.scalar("edit", "clipModelInfo", "size", "x") == length("0.624")
    assert trigger.scalar("edit", "clipModelInfo", "offset", "z") == length("0.624")
    assert trigger.scalar("edit", "wait") == "0.05"
    assert trigger.scalar("edit", "damageDecl") == f'"{PREFIX}damage/demo"'
    fx = transform(ctx, src.tree("fx", "character/demo/demo"), "fx", "demo", "fixture", FX_RULES,
                   build.resolver(ctx))
    parms = fx.find("edit", "editEvents", "item[0]", "hurtTriggerParms")
    assert parms.scalar("triggerDef") == f'"{PREFIX}trigger/demo"'
    assert parms.scalar("velocity", "z") == length("20")
    assert parms.scalar("periodMS") == "100"


def test_damage_status_follows_the_periodic_payload_only():
    decls = dict(DECLS)
    decls["damage", "damage/ai/demo/shot"] = (
        '{ edit = { damageParms = { statusEffectInfo = { damageStatusEffect = "statuseffect/ai/demo"; } } } }')
    decls["statuseffect", "statuseffect/ai/demo"] = (
        '{ edit = { dotData = { damage = "damage/ai/demo/tick"; } extra = "damage/player/punch"; } }')
    decls["damage", "damage/ai/demo/tick"] = '{ }'
    plan, _ = _derive(decls)
    assert "damage/ai/demo/tick" in plan["damage"]
    assert "damage/player/punch" not in plan["damage"]
