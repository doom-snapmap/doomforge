"""A NEW stage's on-screen size clamp (``screenSizeNEW``) carried as DOOM 2016's ``distanceScale`` (R-FX9b): the
grenade's 17 m travel dots are Eternal's size for a dot drawn at most 20 pixels wide."""
from __future__ import annotations

import math

import pytest

from mounts.sdk.core.decl.decltext import num, parse
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.doom_eternal.eternal.rules.effects import fxbuild as F

# the Arachnotron grenade's travel stage `outward_sparks_new` (dot_noisy) as Eternal's decl writes it
DOTS = ('{ item[5] = { newSystem = true; systemPropertiesNEW = { material = "effect/misc/dot_noisy"; lifeTime = { '
        'baseValue = 0.1; } cpuSpawnRate = { baseValue = 500; } emissive = 1; } sizeNEW = { size = { baseValue = '
        '17.320507; } } SCREEN } }')


class _Ctx:
    def note(self, *a):
        pass

    def drop(self, *a):
        pass


def _rebuilt(screen: str):
    return F._rebuild_new(_Ctx(), parse(DOTS.replace("SCREEN", screen)).get("item[5]"), "p", "particle/p", {})


def test_a_dot_past_its_maximum_pixels_is_drawn_growing_with_distance():
    out = _rebuilt("screenSizeNEW = { minPixels = 6; maxPixels = 20; }")
    ds = out.get("distanceScale")
    assert ds is not None
    near, far = num(ds.scalar("nearDist")), num(ds.scalar("farDist"))
    assert (near, num(ds.scalar("nearScale")), num(ds.scalar("farScale"))) == (0.0, 0.0, 1.0)
    # under maxPixels from 17.32 x sqrt(3) x 1080 / (20 x 0.7854) m on
    assert far == pytest.approx(17.320507 * math.sqrt(3) * 1080 / (20 * 0.7854) * UNITS_PER_METRE, rel=1e-5)
    # at 10 m the dot is 17.32 m x 10 / 2063 = 8.4 cm wide: Eternal's 20 pixels
    width = 17.320507 * (10 * UNITS_PER_METRE / far)
    assert width == pytest.approx(0.084, abs=0.001)


def test_without_a_clamp_the_size_is_the_stages_own():
    assert _rebuilt("").get("distanceScale") is None
    assert _rebuilt("screenSizeNEW = { minPixels = 6; }").get("distanceScale") is None


def test_an_angle_drawn_over_many_turns_is_one_turn():
    # Eternal's icebomb debris: angle 360 x a random number up to 180 (0 .. 64,800 degrees): every direction alike
    st = parse('{ i = { newSystem = true; systemPropertiesNEW = { material = "effect/debris/x"; } rotationNEW = { '
               'angle = { baseValue = 360; modifiers = { num = 1; item[0] = { className = '
               '"idParticleScalarModifierRandom"; object = { max = 180; } } } } } } }').get("i")
    out = F._rebuild_new(_Ctx(), st, "p", "particle/p", None)
    slot = out.find("initialRotation", "initialAngle", "initialAngle[0]")
    assert (num(slot.scalar("val0")), num(slot.scalar("val1"))) == (0.0, 360.0)
    # a range under a turn is kept
    st = parse('{ i = { newSystem = true; systemPropertiesNEW = { material = "effect/debris/x"; } rotationNEW = { '
               'angle = { baseValue = 90; } } } }').get("i")
    slot = F._rebuild_new(_Ctx(), st, "p", "particle/p", None).find("initialRotation", "initialAngle", "initialAngle[0]")
    assert (num(slot.scalar("val0")), num(slot.scalar("val1"))) == (90.0, 90.0)


def test_a_steady_stream_keeps_eternals_rate_in_2016s_cycle():
    # 500 a second over Eternal's default 1 s window, each 0.1 s: 50 at a time, every 2016 cycle of one life
    out = _rebuilt("")
    sp = out.get("systemProperties")
    assert num(sp.scalar("totalParticles")) == 50 and num(sp.scalar("spawnBunching")) == 1
    assert sp.get("deadTime") is None
    # a window with a dead time after it: the dead time spread over the window's cycles, the average rate kept
    dead = parse(DOTS.replace("SCREEN", "").replace("emissive = 1;", "emissive = 1; deadTime = 1; cycles = 2;")).get("item[5]")
    sp = F._rebuild_new(_Ctx(), dead, "p", "particle/p", {}).get("systemProperties")
    assert num(sp.scalar("totalParticles")) == 50 and num(sp.scalar("cycles")) == 20
    assert num(sp.scalar("deadTime", "val0")) == pytest.approx(0.1)
