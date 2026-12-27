"""mounts.sdk.doom2016.effects.particle_brightness: how bright DOOM 2016's own particle stages are by kind, and the rank
map that brings a source game's stage into that range (R-FX9)."""
from __future__ import annotations

from pathlib import Path

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.sdk.doom2016.effects import particle_brightness as PB


def _stage(gp0: float | None):
    gp = ("genericParm = { genericParm = { genericParm[0] = { val0 = %g; val1 = %g; } } }" % (gp0, gp0)
          if gp0 is not None else "")
    return parse("{ item[0] = { systemProperties = { material = \"x\"; } %s } }" % gp).get("item[0]")


def test_a_stage_gain_is_2016s_uber_particle_shading():
    emissive = "stageprogram\ttranssortblend\nemissive\t1.000000\nparticleuberparms3\t{ 1.0, 1.0, 1.0, 5.0 }\n"
    assert PB.gain(_stage(1.0), emissive) == (PB.UNLIT, 55.0)              # (1 + 10) x emissiveMult 5
    # the byte holds 0 to 1; a decl's 3 is drawn as 1
    assert PB.gain(_stage(3.0), emissive) == (PB.UNLIT, 55.0)
    # not emissive: the environment's particleMult
    plain = "stageprogram\ttranssortblend\n"
    assert PB.gain(_stage(0.0), plain, 0.15) == (PB.UNLIT, 0.15)
    # no uberparms3: the material's emissivemult
    assert PB.gain(_stage(None), "stageprogram\ttranssortblend\nemissive\t1\nemissivemult\t2\n") == (PB.UNLIT, 2.0)
    # lit: the light (taken as 1) plus 10 gp0
    assert PB.gain(_stage(0.5), "stageprogram\tparticlesHighQ\n") == (PB.LIT, 6.0)
    # an explosion or a liquid is tinted by its gradients; another program is not a particle shading
    assert PB.gain(_stage(1.0), "stageprogram\texplosionHighQ\n") is None
    assert PB.gain(_stage(1.0), "stageprogram\tliquidHighQ\n") is None
    assert PB.gain(_stage(1.0), "stageprogram\tdistortparticle\n") is None


def test_only_a_stage_that_gives_off_light_of_its_own_is_in_the_range():
    assert PB.glows("stageprogram\ttranssortblend\nemissive\t1.000000\n")
    assert not PB.glows("stageprogram\ttranssortblend\n")                 # shows the light falling on it
    assert not PB.glows("stageprogram\tparticlesHighQ\nemissive\t1\n")    # lit
    assert not PB.glows("stageprogram\texplosionHighQ\nemissive\t1\n")


def test_a_stage_kind_is_its_materials_folder():
    assert PB.kind("textures/effects/particles/sparks/spark_hot") == "sparks"
    assert PB.kind('"textures/effects/particles/fire/fire_jet"') == "fire"
    assert PB.kind("textures/effects/particles/default") == "misc"
    assert PB.kind("models/whatever") == "misc"


def test_the_rank_map_keeps_what_2016_reaches_and_brings_the_rest_into_its_range():
    source = [1.0, 10.0, 20.0, 50.0, 100.0, 1000.0, 10000.0]
    stock = [1.0, 12.0, 24.0, 40.0, 55.0, 80.0, 88.0]
    # at a rank where 2016 is as bright the source keeps its own number
    assert PB.rank_map(10.0, source, stock) == 10.0
    assert PB.rank_map(20.0, source, stock) == 20.0
    # past it, 2016's at that rank (mid-ranks: the sixth of seven sits between 2016's fifth and sixth); never past
    # 2016's brightest
    assert 55.0 < PB.rank_map(1000.0, source, stock) < 80.0
    assert 80.0 < PB.rank_map(10000.0, source, stock) <= 88.0
    assert PB.rank_map(1e9, source, stock) == pytest.approx(88.0)
    # monotone in the source's order
    vals = [PB.rank_map(v, source, stock) for v in (5, 50, 200, 2000, 20000)]
    assert vals == sorted(vals)
    # between two ranks, on a log scale
    assert 40.0 < PB.at_rank(0.6, stock) < 55.0
    assert PB.rank(20.0, source) == pytest.approx(2.5 / 7)


def _doom():
    from mounts.sdk.local_paths import resolve_local_path

    try:
        root = Path(resolve_local_path("DOOM_INSTALL"))
    except RuntimeError:
        return None
    return root if (root / "base" / "snap_gameresources.pindex").is_file() else None


@pytest.mark.mounted
def test_the_installed_games_sparks_are_drawn_at_88_at_most():
    root = _doom()
    if root is None:
        pytest.skip("needs the installed DOOM 2016 (DOOM_INSTALL)")
    from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex

    gains = PB.stock(StockIndex(root))
    sparks = gains["sparks"]
    assert len(sparks) > 500 and max(sparks) == pytest.approx(88.0)
    assert 16.0 <= sparks[len(sparks) // 2] <= 32.0
    assert {"fire", "smoke", "misc", "electric", "weapons"} <= set(gains)
