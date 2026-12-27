"""Eternal's emissive program as a 2016 distortedclouds material (doomforge.eternal.rules.effects.emissive): synthetic images only."""

from __future__ import annotations

import numpy as np

from mounts.doom_eternal.eternal.rules.effects import emissive as EM
from mounts.doom_eternal.eternal.rules.effects.effects import StockMaterials


def _smooth(h, w, seed):
    rng = np.random.default_rng(seed)
    y, x = np.meshgrid(np.arange(h) / h, np.arange(w) / w, indexing="ij")
    out = np.zeros((h, w, 4))
    for c in range(4):
        a = 0.5 + 0.0 * x
        for k in range(1, 4):
            a = a + 0.15 * np.sin(2 * np.pi * (k * x + rng.integers(0, 3) * y) + rng.random() * 6.28)
        out[..., c] = np.clip(a, 0, 1)
    return out


OPACITY = EM.Layer(_smooth(128, 128, 1), (1.0, 1.0), (1.0, 0.0))
FIRST = EM.Layer(_smooth(256, 256, 2), (1.0, 1.0), (-1.0, 0.0), (1.0, 0.0886, 0.0144), True)
EDGE = _smooth(128, 256, 3)


def _points(n=3000, span=7.0):
    rng = np.random.default_rng(5)
    return rng.random(n) * span, rng.random(n)


def _premultiplied(rgb, a):
    return rgb * a[:, None]


def test_degamma_inverse_undoes_the_programs_degamma():
    y = np.linspace(0.0, 1.0, 101)
    assert np.abs(EM.degamma_approx(EM.degamma_inverse(y)) - y).max() < 1e-4
    assert abs(float(EM.degamma_approx(1.0)) - 1.0) < 1e-6 and float(EM.degamma_approx(0.0)) == 0.0


def test_srgb_colours_are_linear_in_the_program():
    # the Tyrant blade's surfaceemissivecolor (1, 0.3294, 0.1255) and surfaceemissivecolor2 (1, 0.2471, 0)
    assert abs(EM.srgb_to_linear(0.329411775) - 0.0887) < 2e-4 and abs(EM.srgb_to_linear(0.125490189) - 0.0144) < 2e-4
    assert abs(EM.srgb_to_linear(0.247058839) - 0.0497) < 2e-4 and EM.srgb_to_linear(1.0) == 1.0


def test_one_tiled_mask_is_exact_at_any_time():
    """Colour and opacity move against each other at their own speeds: the two images carry both exactly."""

    b = EM.bake(OPACITY, FIRST, None, 10.0)
    assert b.period == (1, 1) and b.second_in is None
    assert b.color2 == (1.0, 1.0, 1.0, 1.0) and b.factor == 9.0            # rgb * (1 + 9 * white) = 10 * rgb
    assert b.matrix_speed == (1.0, 0.0) and b.scroll_speed == (-2.0, 0.0)  # opacity +1, colour -1 uv a second
    u, v = _points()
    for t in (0.0, 0.37, 2.2):
        er, ea = EM.eternal_output(OPACITY, FIRST, None, 10.0, u, v, t)
        pr, pa = b.output(u, v, t)
        assert np.abs(ea - pa).max() < 2e-3
        assert np.abs(_premultiplied(er, ea) - _premultiplied(pr, pa)).max() < 1e-2
        qr, qa = b.output(u, v, t, quantized=True)                          # the texels as eight bits
        assert np.abs(_premultiplied(er, ea) - _premultiplied(qr, qa)).max() < 0.08


def test_a_second_mask_at_the_first_ones_velocity_is_mixed_exactly():
    second = EM.Layer(EDGE, (1.0, 1.0), (-1.0, 0.0), (1.0, 0.0497, 0.0), True)
    b = EM.bake(OPACITY, FIRST, second, 10.0)
    assert b.second_in == "scroll" and b.notes == []
    u, v = _points()
    er, ea = EM.eternal_output(OPACITY, FIRST, second, 10.0, u, v, 1.1)
    pr, pa = b.output(u, v, 1.1)
    assert np.abs(_premultiplied(er, ea) - _premultiplied(pr, pa)).max() < 1e-2


def test_a_second_mask_at_the_opacity_masks_velocity_rides_the_still_image():
    """The Tyrant's blade: tiling 0.8 and speed 0.8 is one uv a second, the opacity mask's own; five units hold four
    repeats.  Its colour is a factor on the first layer: exact where it is absent, close where it is present."""

    second = EM.Layer(EDGE * np.array([1, 1, 1, 0.25]), (0.8, 1.0), (0.8, 0.0), (1.0, 0.0497, 0.0), False)
    b = EM.bake(OPACITY, FIRST, second, 10.0)
    assert b.period == (5, 1) and b.second_in == "still"
    assert b.matrix_speed == (0.2, 0.0) and abs(b.scroll_speed[0] + 0.4) < 1e-9
    assert b.color2[0] == EM.EPS and b.factor > 10.0 / EM.EPS - 1.0        # the gain moved into the factor
    assert b.scroll.shape[1] == 4 * b.scroll.shape[0]                      # five units on the next power of two
    u, v = _points()
    for t in (0.0, 0.9):
        er, ea = EM.eternal_output(OPACITY, FIRST, second, 10.0, u, v, t)
        pr, pa = b.output(u, v, t)
        assert np.abs(ea - pa).max() < 2e-3                                 # the opacity is exact
        pe, pp = _premultiplied(er, ea), _premultiplied(pr, pa)
        assert abs(pe.mean() - pp.mean()) < 0.03 * pe.mean()                # the light as a whole
        assert np.abs(pe - pp).mean() < 0.08 * pe.mean()
    # where the second mask is absent the first layer comes through exactly
    absent = EM.Layer(EDGE * np.array([1, 1, 1, 0.0]), (0.8, 1.0), (0.8, 0.0), (1.0, 0.0497, 0.0), False)
    b0 = EM.bake(OPACITY, FIRST, absent, 10.0)
    er, ea = EM.eternal_output(OPACITY, FIRST, absent, 10.0, u, v, 0.5)
    pr, pa = b0.output(u, v, 0.5)
    assert np.abs(_premultiplied(er, ea) - _premultiplied(pr, pa)).max() < 1e-2


def test_a_second_mask_with_a_velocity_of_its_own_is_drawn_with_the_first_and_said():
    second = EM.Layer(EDGE, (1.0, 1.0), (0.3, 0.0), (1.0, 0.0497, 0.0), False)
    b = EM.bake(OPACITY, FIRST, second, 10.0)
    assert b.second_in == "scroll" and any("two moving images" in n for n in b.notes)
    u, v = _points()
    er, ea = EM.eternal_output(OPACITY, FIRST, second, 10.0, u, v, 0.0)     # at time zero the picture is Eternal's
    pr, pa = b.output(u, v, 0.0)
    assert np.abs(_premultiplied(er, ea) - _premultiplied(pr, pa)).max() < 1e-2


def test_material_lines_carry_the_blend_the_scale_the_scrolls_and_the_flow():
    second = EM.Layer(EDGE, (0.8, 1.0), (0.8, 0.0), (1.0, 0.0497, 0.0), False)
    b = EM.bake(OPACITY, FIRST, second, 10.0)
    lines = EM.material_lines(b, "s.tga", "m.tga", "f.tga", flow_tiling=(1.0, 1.0), flow_speed=(0.0, -1.0),
                              flow_strength=(0.08, 0.05))
    assert lines[0] == "stageprogram\tdistortedclouds"
    assert "transmap\ts.tga" in lines and "transmap1\tm.tga" in lines and "flowvariation\tf.tga" in lines
    # flow strength over the program's 0.025, in texture coordinates of a five unit image; the colour image's own scroll
    assert "tiling\t{ 0.640000, 2.000000, -0.400000, 0.000000 }" in lines
    assert "tiling2\t{ 1.000000, 1.000000, 0.000000, -1.000000 }" in lines
    assert "stagesortadjust\t{ 180.000000, 0.000000, 0.000000, 0.000000 }" in lines     # 470 + 180 = sortTrans
    # color2 is an srgba render parm in 2016: the linear 1/256 the program must get is written as its sRGB value
    assert "color2\t{ 0.049669, 0.049669, 0.049669, 1.000000 }" in lines
    assert abs(EM.srgb_to_linear(EM.linear_to_srgb(EM.EPS)) - EM.EPS) < 1e-9 and EM.linear_to_srgb(0.002) == 0.002 * 12.92
    assert "smatrix\t{ 0.200000, 0.000000, 0.000000, 0.000000 }" in lines
    assert lines[-2:] == ["temp1\t0.200000", "smatrix.w\ttime * temp1"]
    assert not any(line.startswith("color\t") for line in lines)            # the fx item's fade has no reader
    # one unit, nothing moving: no texture matrix lines at all
    still = EM.bake(EM.Layer(OPACITY.image), EM.Layer(FIRST.image, colour=FIRST.colour), None, 2.0)
    plain = EM.material_lines(still, "s.tga", "m.tga", "f.tga")
    assert not any(line.startswith(("smatrix", "tmatrix", "temp")) for line in plain)
    assert "factor\t1.000000" in plain


def test_the_key_check_knows_distortedclouds_by_its_installed_sky_materials():
    stock = StockMaterials.__new__(StockMaterials)
    stock.keys = {"basicadd": {"stageprogram": 1, "transmap": 1}}             # the census has no sky material
    b = EM.bake(OPACITY, FIRST, EM.Layer(EDGE, (0.8, 1.0), (0.8, 0.0), (1.0, 0.0497, 0.0), False), 10.0)
    text = "{\n" + "\n".join(EM.material_lines(b, "s.tga", "m.tga", "f.tga")) + "\n}\n"
    assert stock.check(text) == []
    bad = stock.check(text.replace("flowvariation\t", "bumpmap\t"))
    assert len(bad) == 1 and "bumpmap" in bad[0]
