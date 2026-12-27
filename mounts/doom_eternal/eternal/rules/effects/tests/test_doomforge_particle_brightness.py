"""mounts.doom_eternal.eternal.rules.effects.brightness: a particle stage's brightness as DOOM Eternal draws it, and the rule that
brings a port's stage into DOOM 2016's range of its kind (R-FX9)."""
from __future__ import annotations

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.effects import brightness as BR
from mounts.doom_eternal.eternal.rules.effects import fxbuild as F

# the Arachnotron grenade explosion's sparks as Eternal's decl writes them (particle
# character/arachnotron/grenade_explode, item[7]): emissive 10, overbright 50, unlit, no light atlas
SPARKS = ('{ item[7] = { newSystem = true; systemPropertiesNEW = { material = "effect/spark/sparkler_pops"; '
          'lifeTime = { baseValue = 0.4; } cycles = 1; spawnMode = "PSPAWN_MODE_INSTANT"; cpuSpawnRate = { '
          'baseValue = 200; } emissionTime = 0.1; emissive = 10; } renderingNEW = { mode = "PRENDER_MODE_UNLIT"; } '
          'colorNEW = { color = { gradient = { num = 2; item[0] = { color = { g = 0.666666687; b = 0; } } '
          'item[1] = { color = { g = 0; b = 0; a = 0; } time = 1; } } } overbright = { baseValue = 50; } } '
          'sizeNEW = { size = { baseValue = 0.0692820325; } } } }')


def _stage(text: str, key: str):
    return parse(text).get(key)


def test_eternal_draws_both_brightness_terms_of_a_new_stage():
    st = _stage(SPARKS, "item[7]")
    assert BR.eternal_gain(st, 0) == pytest.approx(6050.0)                 # (1 + 10)^2 x 1 x 50
    atlas = _stage(SPARKS.replace('mode = "PRENDER_MODE_UNLIT";', 'mode = "PRENDER_MODE_UNLIT"; useLightAtlas = true;'),
                   "item[7]")
    assert BR.eternal_gain(atlas, 0) == pytest.approx(550.0)               # the atlas path multiplies once
    assert BR.eternal_gain(st, 1) == pytest.approx(6050.0)                 # lit: (Lv + k)(1 + k) o, L 1
    legacy = _stage('{ i = { systemProperties = { material = "effect/fire/x"; } rendering = { emissiveMultiplier = 2; '
                    '} genericParm = { genericParm = { genericParm[0] = { val0 = 0.5; val1 = 0.5; } } } } }', "i")
    assert BR.eternal_gain(legacy, 0) == pytest.approx(202.0)              # (1 + 200 x 0.5) x 2
    assert BR.eternal_gain(legacy, 1) == pytest.approx(101.0)


def test_a_stage_kind_is_its_eternal_folder_named_as_2016_names_it():
    assert BR.kind("effect/spark/sparkler_pops") == "sparks"
    assert BR.kind("effect/lightning/x") == "electric"
    assert BR.kind("effect/weapon/x") == "weapons"
    assert BR.kind("effect/fire/exp_m") == "fire"
    assert BR.kind("effect/misc/dot") == "misc"
    assert BR.kind("models/x") == "misc"


def _cal():
    # Eternal's sparks run far past 2016's; their fire agrees with 2016's
    eternal = {"sparks": [float(v) for v in range(10, 10010, 250)] + [6050.0] * 5,
               "fire": [float(v) for v in range(1, 61)]}
    stock = {"sparks": [16.0 + 72.0 * i / 39 for i in range(40)], "fire": [float(v) for v in range(1, 61)]}
    return BR.Calibration(eternal, stock)


class _Effects:
    PROGRAM_TEMPLATES = ("template/effect/cpu_particle", "template/effect/cpu_particle_light_atlas")

    def _merged(self, name):
        return "template/effect/cpu_particle", {}, None


class _Ctx:
    def __init__(self, cal):
        self.effects = _Effects()
        self.notes, self.table = [], []
        self.brightness_calibration = cal

    def note(self, subject, eternal, built):
        self.notes.append((subject, eternal, built))

    def drop(self, *a):
        pass


def _ported(ctx, text: str, key: str):
    """The stage through build_particles' steps: the shading, the rebuild, the overbright, the packed brightness term,
    then the calibration."""
    st = _stage(text, key)
    shading = F.stage_shading(ctx, st)
    carry = {}
    out = F._rebuild_new(ctx, st, "p", "particle/p", carry)
    F._overbright(shading, carry.get("overbright"))
    F._new_generic_parms(out, shading)
    before = BR.port_gain(out, shading)
    F._calibrate_brightness(ctx, st, out, shading)
    return before, BR.port_gain(out, shading), shading


def test_a_stage_past_2016s_range_of_its_kind_is_drawn_inside_it():
    before, after, shading = _ported(_Ctx(_cal()), SPARKS, "item[7]")
    assert before == pytest.approx(6050.0)                   # what Eternal draws, carried as before
    assert after <= 88.0 and after > 16.0                    # inside 2016's sparks
    assert shading["emissive_mult"] == pytest.approx(50.0 * after / before)
    assert any("drawn at" in n for n in shading["notes"])


def test_a_stage_inside_2016s_range_keeps_eternals_number():
    dim = SPARKS.replace("overbright = { baseValue = 50; }", "overbright = { baseValue = 1; }").replace(
        "emissive = 10;", "emissive = 1;").replace("effect/spark/", "effect/fire/")
    before, after, shading = _ported(_Ctx(_cal()), dim, "item[7]")
    assert before == pytest.approx(4.0) and after == before and shading["emissive_mult"] == 1.0


def test_a_lit_stage_takes_the_factor_on_its_lit_scale_and_an_explosion_is_not_ranked():
    lit = SPARKS.replace('renderingNEW = { mode = "PRENDER_MODE_UNLIT"; }', "")
    before, after, shading = _ported(_Ctx(_cal()), lit, "item[7]")
    assert shading["mode"] == 1 and after <= 88.0 and shading["emissive_mult"] == 1.0
    expl = SPARKS.replace("PRENDER_MODE_UNLIT", "PRENDER_MODE_EXPLOSION")
    st = _stage(expl, "item[7]")
    shading = F.stage_shading(_Ctx(_cal()), st)
    assert BR.apply(_cal(), st, st, shading) is None


def test_without_the_installed_games_every_stage_keeps_eternals_number():
    before, after, _ = _ported(_Ctx(None), SPARKS, "item[7]")
    assert after == before == pytest.approx(6050.0)


def test_a_kind_either_game_has_few_of_is_ranked_among_every_stage():
    cal = BR.Calibration({"sparks": [1.0] * 40, "plasma": [5.0] * 3}, {"sparks": [1.0] * 40})
    assert cal.ranked_in("plasma")[0] == BR.ALL and cal.ranked_in("sparks")[0] == "sparks"


def _eternal():
    from pathlib import Path

    from mounts.sdk.local_paths import resolve_local_path

    try:
        root = Path(resolve_local_path("ETERNAL_INSTALL"))
    except RuntimeError:
        return None
    return root if (root / "base").is_dir() else None


@pytest.mark.mounted
def test_eternals_own_sparks_reach_far_past_2016s_and_agree_at_the_median(tmp_path):
    if _eternal() is None:
        pytest.skip("needs the installed DOOM Eternal (ETERNAL_INSTALL)")
    from mounts.doom_eternal.eternal.read.game import EternalGame

    doc = EternalGame(cache=tmp_path).table(BR.TABLE, BR.eternal_gains)
    sparks = doc["kinds"]["sparks"]
    assert len(sparks) > 1000
    assert 10.0 <= sparks[len(sparks) // 2] <= 60.0          # 2016's median spark is 24
    assert sparks[int(len(sparks) * 0.9)] > 300.0            # 2016's brightest is 88
    from mounts.sdk.doom2016.effects.particle_brightness import rank

    assert rank(6050.0, sparks) > 0.95                       # the grenade's sparks are among Eternal's brightest
