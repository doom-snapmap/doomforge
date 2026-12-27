"""mounts.doom_eternal.eternal.rules.gore.graph.Reach: which Eternal wounds 2016 reaches, read from the wounds' own data, and the
signature gib's two forms (a gore entity spawned, or opened on the demon's own model), on synthetic decls."""
from __future__ import annotations

from mounts.sdk.core.decl import decltext as T
from mounts.sdk.core.decl.decltext import write
from mounts.doom_eternal.eternal.rules.gore import graph as G

W = {
    "arm": '''{ edit = { woundType = "GORETYPE_BIG_WOUND"; woundFlags = "WOUND_FLAGS_ALLOW_WHEN_ALIVE";
        damageRequirements = { woundHitGroup = "arm"; damageRange = { minRange = 300; } } } }''',
    "gib": '''{ edit = { woundType = "GORETYPE_FULL_BODY_GIBS"; woundFlags = "WOUND_FLAGS_ENABLE WOUND_FLAGS_FULLBODY_GIB";
        damageRequirements = { woundHitGroup = "head"; damageRange = { minRange = 100; maxRange = -1; } }
        visuals = { meshKits = { num = 1; item[0] = "head_gone"; } }
        weaponSpecificOverride = { num = 1; item[0] = { type = "PLAYER_WEAPON_BFG"; wound = "demo/gib_bfg"; } } } }''',
    "gib_bfg": '''{ edit = { woundType = "GORETYPE_BFG"; woundFlags = "WOUND_FLAGS_NON_DAMAGE_TRIGGERED"; } }''',
    "blade": '''{ edit = { woundType = "GORETYPE_FULL_BODY_GIBS"; woundFlags = "WOUND_FLAGS_FULLBODY_GIB";
        damageRequirements = { woundHitGroup = "head"; requiredWeaponType = "PLAYER_WEAPON_BALLISTA_DESTROYER"; } } }''',
    "frozen": '''{ edit = { damageRequirements = { woundHitGroup = "head"; }
        spawning = { spawnEntities = { num = 1; item[0] = { entityDef = "ai/demo_frozen"; } } } } }''',
    "frozen_look": '''{ edit = { woundType = "GORETYPE_FULL_BODY_GIBS"; woundFlags = "WOUND_FLAGS_ENABLED_BY_DEFAULT";
        visuals = { meshKits = { num = 1; item[0] = "ice"; } } } }''',
    "placeholder": '''{ edit = { woundFlags = "WOUND_FLAGS_ENABLED_BY_DEFAULT WOUND_FLAGS_ALLOW_WHEN_ALIVE"; } }''',
    "stab": '''{ edit = { woundFlags = "WOUND_FLAGS_NON_DAMAGE_TRIGGERED"; } }''',
}


def _trees():
    return {k: T.parse(v) for k, v in W.items()}


def test_each_unreachable_wound_is_named_by_its_own_data():
    r = G.Reach(_trees(), ["arm", "gib", "blade", "frozen", "placeholder", "stab"],
                {"ai/demo_frozen": ["frozen_look"]}, {"ai/demo_frozen": "md6def/demo_gore.md6"})
    assert r.why("arm") is None and r.why("gib") is None and r.why("stab") is None
    assert "weaponSpecificOverride" in r.why("gib_bfg")
    assert "PLAYER_WEAPON_BALLISTA_DESTROYER" in r.why("blade")
    assert "no woundType" in r.why("frozen")
    assert "spawned only by frozen" in r.why("frozen_look")
    assert "placeholder" in r.why("placeholder")


def test_the_signature_gib_on_the_demons_own_model_is_a_wound_node_its_subgraph_opens():
    trees = _trees()
    r = G.Reach(trees, ["arm", "gib"])
    assert r.main == "gib" and r.entity == "" and r.signature == {"gib"}
    rows: list = []
    container = T.parse('{ edit = { wounds = { num = 2; item[0] = "demo/arm"; item[1] = "demo/gib"; } } }')
    wounds, ledger = G.build_wounds(container, trees, reach=r, damage={"arm": ["arm_j"], "head": ["head_j"]},
                                    gore_groups={"arm": ["arm_j"], "head": ["head_j"]}, clip_spheres={},
                                    conditions={"FX_GORE_SPRAY_1"}, rows=rows, notes=[], sound=None)
    assert set(wounds) == {"arm", "gib"}
    gib = write(wounds["gib"])
    assert "WOUND_FLAGS_NON_DAMAGE_TRIGGERED" in gib and "head_gone" in gib      # opened only by the gib, with its kits
    assert {w["wound"]: w["disposition"] for w in ledger}["gib"] == "signature death"


def test_the_signature_gib_that_spawns_a_model_keeps_its_corpse_wound_and_rig():
    trees = _trees()
    trees["gib"] = T.parse(W["gib"].replace(
        'visuals', 'spawning = { spawnEntities = { num = 1; item[0] = { entityDef = "ai/demo_corpse"; } } } visuals'))
    trees["corpse"] = T.parse('{ edit = { woundType = "GORETYPE_FULL_BODY_GIBS"; '
                              'woundFlags = "WOUND_FLAGS_ENABLED_BY_DEFAULT"; '
                              'visuals = { meshKits = { num = 1; item[0] = "remains"; } } } }')
    r = G.Reach(trees, ["arm", "gib"], {"ai/demo_corpse": ["arm", "corpse"]}, {"ai/demo_corpse": "md6def/g.md6"})
    assert r.entity == "ai/demo_corpse" and r.corpse == "corpse" and r.signature == {"gib", "corpse"}
    assert r.gore_rig("corpse") and r.gore_rig("gib_bfg") and not r.gore_rig("stab")


def test_non_signature_body_keeps_its_clip_driven_wounds():
    default = T.parse('''{ edit = { bloodPools = { num = 1; item[0] = {
        dist = 1; decalParms = { num = 1; item[0] = { decalMat = "pool"; size = { x = 1; } } }
    } } } }''')
    wounds = {k: T.parse(W[k]) for k in ("arm", "stab")}
    root = G.build_graph(wounds, wounds, default, decals={"pool": "blood"}, sig=None, wound_name=lambda k: "wounds/" + k,
                         gore_fx="fx", events={"stab"})
    assert root.find("edit", "object", "genericFullBodyGibNames") is None
    assert root.scalar("edit", "object", "fxDecl") == f'"{G.PREFIX}fx"'
    empty = G.build_graph(wounds, wounds, default, decals={"pool": "blood"}, sig=None,
                          wound_name=lambda k: "wounds/" + k, gore_fx="", events={"stab"})
    corpse = G.build_corpse_graph("wounds/gib", decals={}, ai_default=default, gore_fx="", leaf="gib")
    for graph in (empty, corpse):
        assert graph.find("edit", "object", "fxDecl") is None
        assert graph.find("edit", "subGraphs").children
    text = write(root.find("edit", "subGraphs"))
    for k in wounds:
        assert text.count(f'areaWoundDecl = "wounds/{k}"') == 1


def test_overlapping_wounds_reserve_every_shared_spawn_and_keep_the_minimum():
    from mounts.doom_eternal.eternal.rules.chassis.core import PREFIX, OutDecl
    from mounts.doom_eternal.eternal.rules.gore.breakables import entity_def, size_wound_pools

    out = {("entityDef", key): OutDecl("entityDef", key, entity_def(key, 2000), [])
           for key in ("a", "b")}
    for i, key in enumerate("aaaaab"):
        root = T.parse('{ edit = { spawning = { spawnBreakables = { num = 1; item[0] = { entityDef = "'
                       + PREFIX + key + '"; } } } } }')
        out["gorewounds", str(i)] = OutDecl("gorewounds", str(i), root, [])
    size_wound_pools(out)
    assert out["entityDef", "a"].root.scalar("poolCount") == "5"
    assert out["entityDef", "b"].root.scalar("poolCount") == "3"
