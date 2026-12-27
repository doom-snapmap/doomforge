"""An Eternal idColor outside a particle stage (fxbuild.idcolor_linear / idcolor_srgb): which way each surface is
converted is in build_impacts and build_ribbons; the two curves and their numbers are checked here."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.effects import fxbuild as F


@pytest.mark.mounted
def test_build_ribbons_preserves_physical_trail_spacing_and_independent_noise():
    from mounts.sdk.doom2016.decls.keys2016 import Corpus
    from mounts.sdk.doom2016.units import UNITS_PER_METRE
    from mounts.sdk.local_paths import resolve_local_path
    from pathlib import Path

    source = parse('{edit={ribbonType="RIBBON_TRAIL"; lifespan=.1; material="trail"; '
                   'trailInfo={trailSpawnDistance=.3; trailSpawnDistanceFar=20; farDistance=50;} '
                   'turbulenceMagnitude={x=.191;} textureMode="TEXTURE_MODE_STRETCH";}}')
    written = []
    ctx = SimpleNamespace(src=SimpleNamespace(tree=lambda *_: source, has=lambda t, n: (t, n) == ("ribbon2", "test")),
                          names=SimpleNamespace(lasers=None), plan={"fx": [], "ribbons": ["test"]},
                          corpus=Corpus.build(Path(resolve_local_path("DOOM_INSTALL")), ["ribbon"]),
                          effects=SimpleNamespace(ribbon=lambda *_: "materials/trail"),
                          note=lambda *_: None, row=lambda *_: None, add=written.append,
                          drop=lambda *why: pytest.fail(str(why)))
    F.build_ribbons(ctx)
    out = written[0].root.get("edit")
    assert out.scalar("helix", "radius") == "-84005"
    for pair, axis, distance in (("distortion0", "x", .3), ("distortion0", "y", 20), ("distortion1", "x", 50)):
        assert float(out.scalar("helix", pair, axis)) == pytest.approx(distance * UNITS_PER_METRE)
    assert out.scalar("turbulence", "magnitude") == "-84001"
    assert out.scalar("duration") == "100" and not out.get("textureRepeat")


def test_unused_ribbon_material_stops_at_a_template_also_read_by_a_live_material():
    texts = {("ribbon2", "label"): '{ edit = { material = "orphan"; } }',
             ("material2", "orphan"): '{ inherit = "template"; }', ("material2", "template"): "{ }",
             ("material2", "live"): '{ inherit = "template"; }'}
    src = SimpleNamespace(rows=texts, text=lambda *key: texts[key], tree=lambda *key: parse(texts[key]),
                          has=lambda *key: key in texts)
    dropped = []
    F._unused_ribbon_materials(SimpleNamespace(src=src, drop=lambda *args: dropped.append(args[-2])), "label")
    assert dropped == ["material2/orphan"]


def test_the_two_curves_are_each_others_inverse_and_clamp():
    for x in (0.0, 0.001, 0.0031308, 0.04045, 0.15, 0.5, 0.584314, 0.9, 1.0):
        assert F.idcolor_srgb(F.idcolor_linear(x)) == pytest.approx(x, abs=1e-6)
        assert F.idcolor_linear(F.idcolor_srgb(x)) == pytest.approx(x, abs=1e-6)
    assert F.idcolor_srgb(-1.0) == 0.0 and F.idcolor_srgb(2.0) == 1.0


def test_the_numbers_the_two_rules_write():
    # an impact decal's emissive tint: Eternal holds the text's green 0.15 as 0.0196 (the scorch is red, not orange)
    assert F.idcolor_linear(0.15) == pytest.approx(0.019607, abs=1e-6)
    # a ribbon's alpha 0.5843, which 2016's ribbonblend decodes: written 0.7884 so it draws 0.5843 (as written, 0.30)
    assert F.idcolor_srgb(0.584314) == pytest.approx(0.788377, abs=1e-5)
    assert F.idcolor_linear(0.584314) == pytest.approx(0.300, abs=2e-3)


def test_impact_tints_keep_separate_diffuse_and_emissive_defaults():
    impact = parse('{ edit = { defaultEffect = { decalDiffuseTint = { g = 0.5; a = 0.25; } '
                   'decalEmmissiveTint = { r = 0.5; } } } }')
    out = []
    rules = SimpleNamespace(has=lambda *args, **kwargs: True, is_enum_value=lambda value: False)
    ctx = SimpleNamespace(plan={"impacts": ["test"]}, src=SimpleNamespace(has=lambda *a: True, tree=lambda *a: impact),
                          corpus=rules, row=lambda *a: None, add=out.append)
    F.build_impacts(ctx)
    surface = out[0].root.find("edit", "defaultEffect")
    assert [float(c.value) for c in surface.get("decalDiffuseTint").children] == pytest.approx([1, .21404114, 1, .25])
    assert [float(c.value) for c in surface.get("decalEmmissiveTint").children] == pytest.approx([.21404114, 0, 0, 1])


def test_surface_override_keeps_its_parent_surface_sound():
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_eternal.eternal.rules.effects.fxbuild import fill_slots

    tree = parse('{ edit = { defaultEffect = { sndImpact = "land"; } liquidEffect = { sndImpact = "water"; } '
                 'sludgeEffect = { particleImpact = { num = 0; } } } }').get("edit")
    fill_slots(tree)
    assert tree.scalar("sludgeEffect", "sndImpact") == '"water"'
    assert tree.scalar("sludgeEffect", "particleImpact", "num") == "0"


def test_empty_impact_table_does_not_duplicate_projectile_explosion():
    out = []
    rules = SimpleNamespace(has=lambda *a, **kw: True, is_enum_value=lambda value: False)
    src = SimpleNamespace(has=lambda *a: True, tree=lambda *a: parse("{}"))
    ctx = SimpleNamespace(plan={"impacts": ["empty"]}, src=src, corpus=rules, row=lambda *a: None, add=out.append)
    F.build_impacts(ctx)
    slots = out[0].root.get("edit").children
    assert len({slot.key for slot in slots}) == 27
    assert all(slot.is_block and not slot.children for slot in slots)
