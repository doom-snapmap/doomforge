"""2016's world-wide list of 1,024 sorted particle stages and a mod's weight on it (doomforge.doom2016.checks.sorted_stages).

Each synthetic case is one rule read in the engine (R-PS1): which routes sort a particle, how a stage counts, that one
stage counts once however many decls name it, and the gate's two comparisons with stock. The installed-game cases read
the stock baseline and the emitted ports, and skip plainly without them."""

from __future__ import annotations

from pathlib import Path

import pytest

from mounts.sdk.doom2016.checks import sorted_stages as SS


def stage(material: str | None = "materials/x", life: str = "1", name: str = "s") -> str:
    mat = f'material = "{material}";' if material else ""
    return f'item[0] = {{ stageName = "{name}"; systemProperties = {{ {mat} totalParticles = 4; ' \
           f'particleLife = {{ val0 = {life}; val1 = {life}; }} }} }}'


def particle(*stages: str) -> str:
    items = " ".join(s.replace("item[0]", f"item[{i}]", 1) for i, s in enumerate(stages))
    return f"{{ edit = {{ stages = {{ num = {len(stages)}; {items} }} }} }}"


def fx_event(prt: str, smoke: bool | None) -> str:
    flag = "" if smoke is None else f"useSmokeSystem = {'true' if smoke else 'false'};"
    return (f'{{ edit = {{ editEvents = {{ num = 1; item[0] = {{ name = "e"; '
            f'particleParms = {{ declPrt = "{prt}"; {flag} }} }} }} }} }}')


BREAKABLE = """{
\tmodel meshes/x.lwo
\ttrail {
\t\tparticleBounce\t\t%s
\t\tminBounceVelocity\t30
\t}
}
"""


def test_an_fx_particle_is_sorted_only_through_the_smoke_system():
    # both fx handlers branch on fxParticleParms_t.useSmokeSystem (+0x20d): set, the global model; else a model of its own
    base = {("particle", "p"): particle(stage(), stage(name="t"))}
    smoke = {**base, ("fx", "fx/a"): fx_event("p", True)}
    own = {**base, ("fx", "fx/a"): fx_event("p", False)}
    unset = {**base, ("fx", "fx/a"): fx_event("p", None)}
    assert SS.weight(smoke) == 2
    assert SS.weight(own) == 0 and SS.weight(unset) == 0
    assert SS.routes(own)["p"] == {(SS.OWN, "fx", "edit.editEvents.item[].particleParms.declPrt", "fx/a")}


def test_an_impact_particle_is_sorted_only_when_its_slot_sets_the_smoke_system():
    text = ('{ edit = { fleshEffect = { particleImpact = { num = 1; item[0] = "p"; } useSmokeSystem = %s; } '
            'metalEffect = { particleImpact = { num = 1; item[0] = "q"; } } } }')
    decls = {("particle", "p"): particle(stage()), ("particle", "q"): particle(stage(), stage(name="b")),
             ("projectileimpacteffect", "i"): text % "true"}
    assert set(SS.sorted_particles(decls)) == {"p"}
    decls[("projectileimpacteffect", "i")] = text % "false"
    assert SS.weight(decls) == 0


def test_a_breakables_particles_are_always_sorted_and_a_stage_counts_once_however_many_name_it():
    # the key is the stage's own address in its decl: two breakables and an fx event naming one particle share its slots
    decls = {("particle", "character/generic/spark"): particle(stage(), stage(name="b"), stage(name="c")),
             ("breakable", "breakable/a"): BREAKABLE % "particles/character/generic/spark",
             ("breakable", "breakable/b"): BREAKABLE % "mods/abc123/character/generic/spark",
             ("fx", "fx/x"): fx_event("mods/abc123/character/generic/spark", True)}
    assert SS.weight(decls) == 3
    via = SS.sorted_particles(decls)["character/generic/spark"]["via"]
    assert {r for _t, _k, r in via} == {"breakable/a", "breakable/b", "fx/x"}
    eff = SS.effects(decls)
    assert eff[("breakable", "breakable/a")] == {"character/generic/spark": 3}


def test_a_stage_without_a_cpu_material_or_a_life_takes_no_slot():
    # the add (VK FUN_1415ea440) skips a stage whose systemProperties.material is null or whose particle life is 0
    decls = {("particle", "p"): particle(stage(), stage(material=None, name="gpu"), stage(life="0", name="dead")),
             ("breakable", "b"): BREAKABLE % "p"}
    assert SS.weight(decls) == 1


def test_an_fx_decl_key_that_shares_a_particles_name_is_not_a_particle_reference():
    # a projectile's fxDecl names the fx decl; Doomforge writes an fx and a particle under one name
    decls = {("particle", "character/x/grenade"): particle(stage()),
             ("projectile", "p"): '{ edit = { fxDecl = "character/x/grenade"; } }',
             ("entitydef", "e"): '{ edit = { smokeParticle = "character/x/grenade"; } }'}
    routes = SS.routes(decls)["character/x/grenade"]
    assert {(r, t) for r, t, _k, _ref in routes} == {(SS.SORTED, "entitydef")}


def test_a_stock_demons_kit_follows_its_inherit_chain_and_no_other_entitydef():
    decls = {("entitydef", "ai/x_coop"): '{ inherit = "ai/x"; edit = { syncMelee = "player/sync/x"; } }',
             ("entitydef", "ai/x"): '{ edit = { gore = "gorewounds/x"; } }',
             ("entitydef", "player/sync/x"): '{ edit = { fxDecl = "fx/player_only"; } }',
             ("gorewounds", "gorewounds/x"): '{ edit = { piece = "breakable/x"; other = "ai/y/attachments/a"; } }',
             ("entitydef", "ai/y/attachments/a"): '{ edit = { b = "breakable/y"; } }',
             ("breakable", "breakable/x"): BREAKABLE % "particles/p",
             ("breakable", "breakable/y"): BREAKABLE % "particles/q",
             ("fx", "fx/player_only"): fx_event("q", True),
             ("particle", "p"): particle(stage(), stage(name="b")),
             ("particle", "q"): particle(stage())}
    kit = SS.kit(decls, "ai/x_coop")
    assert ("breakable", "breakable/x") in kit and ("entitydef", "ai/x") in kit
    assert ("entitydef", "player/sync/x") not in kit and ("breakable", "breakable/y") not in kit
    assert SS.weight(kit) == 2


def baseline(kit: int = 20) -> SS.Baseline:
    from mounts.sdk.doom2016.checks.stock_population import _summary

    gibs = [1.0] * 80 + [2.0] * 40 + [3.0] * 15 + [6.0] * 3          # 138 stock breakables, the heaviest 6
    fx = [float(1 + i % 9) for i in range(130)]
    pops = {"breakable": dict(_summary(gibs), heaviest="breakable/gibs/a"), "fx": dict(_summary(fx), heaviest="fx/a"),
            SS.ANY_KIND: dict(_summary(gibs + fx), heaviest="fx/a")}
    return SS.Baseline(whole_game=400, decls=180, kits={"SPAWN_AI_TYPE_A": kit, "SPAWN_AI_TYPE_B": kit // 2},
                       effects=pops)


def test_the_gate_judges_each_effect_as_the_stock_checks_judge_a_number_and_the_mod_by_the_heaviest_kit():
    four = particle(*(stage(name=f"s{i}") for i in range(4)))
    decls = {("particle", "p"): four, ("particle", "q"): four,
             ("breakable", "breakable/a"): BREAKABLE % "p", ("breakable", "breakable/b"): BREAKABLE % "q"}
    row = SS.check(decls, baseline(kit=20))
    assert row["weight"] == 8 and row["pass"] and not row["effects"]
    assert row["headroom"] == 624 and row["fit"] == 78
    # an effect of 8 against stock's heaviest 6: inside the stock checks' range rule (under twice the largest)
    decls[("breakable", "breakable/a")] = BREAKABLE % "p" + BREAKABLE % "q"
    assert SS.check(decls, baseline(kit=20))["pass"]
    # an effect far past every stock one of its kind fails, though the mod is light enough
    many = particle(*(stage(name=f"m{i}") for i in range(30)))
    heavy = {("particle", "m"): many, ("breakable", "breakable/x"): BREAKABLE % "m"}
    row = SS.check(heavy, baseline(kit=40))
    assert not row["pass"] and [(f["effect"], f["far"]) for f in row["effects"]] == [("breakable breakable/x", True)]
    assert "FAR" in SS.text(row)
    # a mod heavier than the heaviest stock demon's kit fails, though each effect is in stock's range
    row = SS.check(decls, baseline(kit=7))
    assert not row["pass"] and not any(f["far"] for f in row["effects"])
    assert "FAIL" in SS.text(row).splitlines()[0]


def test_a_kind_stock_never_sorts_or_sorts_too_rarely_to_judge_is_judged_against_every_stock_effect():
    from mounts.sdk.doom2016.checks.stock_population import _summary

    b = baseline()
    assert b.population("projectileimpacteffect")["n"] == 268 and b.population("breakable")["max"] == 6
    b.effects["aibehavior"] = dict(_summary([7.0, 7.0, 7.0]), heaviest="behaviors/x")       # 3 < MIN_N
    assert b.population("aibehavior")["n"] == 268


def test_a_pack_is_weighed_against_one_stock_kit_per_demon_it_carries():
    four = particle(*(stage(name=f"s{i}") for i in range(4)))
    decls = {("particle", "p"): four, ("particle", "q"): four,
             ("breakable", "breakable/a"): BREAKABLE % "p", ("breakable", "breakable/b"): BREAKABLE % "q"}
    assert not SS.check(decls, baseline(kit=7))["pass"]
    decls[("snapeditorentitydef", "demons/a")] = decls[("snapeditorentitydef", "demons/b")] = "{ }"
    row = SS.check(decls, baseline(kit=7))
    assert row["demons"] == 2 and row["budget"] == 14 and row["pass"]


def test_a_decl_in_another_grammar_counts_every_particle_it_names_as_sorted():
    decls = {("particle", "p"): particle(stage()), ("articulatedfigure", "af"): 'body "x" { prt particles/p ( }'}
    assert SS.routes(decls)["p"] == {(SS.SORTED, "articulatedfigure", SS.UNPARSED, "af")}


def _doom():
    from mounts.sdk.local_paths import resolve_local_path

    try:
        root = Path(resolve_local_path("DOOM_INSTALL"))
    except RuntimeError:
        return None
    return root if (root / "base" / "snap_gameresources.pindex").is_file() else None


@pytest.mark.mounted
def test_the_installed_games_stock_baseline_fits_the_limit():
    root = _doom()
    if root is None:
        pytest.skip("needs the installed DOOM 2016 (DOOM_INSTALL)")
    b = SS.Baseline.build(root)
    # the whole stock game, every sorted stage live at once, fits 2016's list; each SnapMap demon's kit is part of it
    assert 300 < b.whole_game < SS.MAX_SORTED_PARTICLE_STAGES
    assert len(b.kits) == 18 and all(0 < w <= b.whole_game for w in b.kits.values())
    assert {"fx", "breakable", "entitydef"} <= set(b.effects)


PACKAGES = sorted(p.parent.name for p in (Path(__file__).resolve().parents[4] / "doom_eternal" / "packages" / "demons").glob("*/package.json"))


@pytest.mark.parametrize("demon", PACKAGES)
def test_an_emitted_port_weighs_on_the_list_as_a_stock_demon_does(demon):
    from mounts.sdk.core import paths as P
    from mounts.doom_eternal.eternal.ledger.collect import emitted_from_mod

    root, mod = _doom(), P.mods(demon)
    if root is None or not (mod / "particles").is_dir():
        pytest.skip(f"needs the installed DOOM 2016 and an emitted {demon} under $DOOMFORGE_HOME/mods")
    decls, _scripts, _salt = emitted_from_mod(mod)
    row = SS.check(decls, SS.Baseline.load_or_build(root, P.shared_cache() / SS.CACHE_NAME))
    assert row["pass"], SS.text(row)
