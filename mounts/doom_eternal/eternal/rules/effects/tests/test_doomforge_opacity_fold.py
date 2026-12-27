"""Eternal's opacity darkens a NEW stage's colour as well as fading it (gpuparticleculling command 5 multiplies all four
channels): on Snapmap+'s particle program the rebuilt stage's r g b carry it (R-FX9b)."""
from __future__ import annotations

import pytest

from mounts.sdk.core.decl.decltext import num, parse
from mounts.doom_eternal.eternal.rules.effects import fxbuild as F

STAGE = ('{ item[0] = { newSystem = true; systemPropertiesNEW = { material = "effect/spark/x"; } '
         'colorNEW = { color = { gradient = { num = 2; item[0] = { color = { g = 0.5; b = 0.25; } } '
         'item[1] = { color = { g = 0; b = 0; } time = 1; } } } OPACITY } } }')


class _Ctx:
    def note(self, *a):
        pass

    def drop(self, *a):
        pass


def _rebuilt(opacity: str, program: bool):
    st = parse(STAGE.replace("OPACITY", opacity)).get("item[0]")
    return F._rebuild_new(_Ctx(), st, "p", "particle/p", {} if program else None)


def _base(out, i):
    slot = out.find("colorAttributes", "baseColor", f"baseColor[{i}]")
    return tuple(num(slot.scalar(k)) for k in ("val0", "val1"))


def test_a_constant_opacity_darkens_the_colour_on_the_program():
    out = _rebuilt("opacity = { baseValue = 0.5; }", True)
    assert [_base(out, i) for i in range(4)] == [(0.5, 0.5), (0.25, 0.25), (0.125, 0.125), (0.5, 0.5)]
    fade = out.find("colorAttributes", "fadeColor")
    assert (num(fade.scalar("x")), num(fade.scalar("y")), num(fade.scalar("w"))) == (0.5, 0.0, 0.5)


def test_an_opacity_ramp_over_life_shapes_the_colour_too():
    out = _rebuilt('opacity = { baseValue = 0.8; modifiers = { num = 1; item[0] = { className = '
                   '"idParticleScalarModifierLinearRamp"; object = { initialValue = 1; finalValue = 0.25; } } } }', True)
    assert _base(out, 0) == pytest.approx((0.8, 0.2))                  # 1 x 0.8 x (1 .. 0.25)
    assert _base(out, 1) == pytest.approx((0.4, 0.1))
    assert _base(out, 3) == pytest.approx((0.8, 0.2))
    assert num(out.find("colorAttributes", "fadeColor").scalar("x")) == pytest.approx(0.2)   # the end: 0.8 x 0.25


def test_a_stage_2016s_own_program_draws_keeps_its_colour():
    out = _rebuilt("opacity = { baseValue = 0.5; }", False)
    assert [_base(out, i) for i in range(3)] == [(1.0, 1.0), (0.5, 0.5), (0.25, 0.25)] and _base(out, 3) == (0.5, 0.5)
