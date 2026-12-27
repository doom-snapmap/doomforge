"""Small fixtures for the two character blend passes and direct-spawn effects."""

from types import SimpleNamespace

import numpy as np

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.animation.md6grammar import _translate_joint_group_tokens
from mounts.doom_eternal.eternal.rules.board import blend
from mounts.doom_eternal.eternal.rules.chassis import aibuild, summon_fx


def test_blend_pass_not_the_editor_name_selects_the_shader():
    for prog, expected in (("ghost", "ghost"), ("emissive", "emissive"), ("glass", None)):
        view = parse('{ edit = { Passes = { MATERIALPASS_BLEND = { prog = "' + prog + '"; } } } }')
        assert blend.program(view) == expected
    assert not blend.program(None)


def test_two_sided_card_keeps_animation_address_and_does_not_double_existing_back_faces():
    mesh = {"name": "card", "idx": (0, 1, 2, 2, 1, 3, 0, 0, 0), "nf": 3}
    blend.back_faces(mesh)
    assert mesh == {"name": "card", "idx": (0, 1, 2, 2, 1, 3, 0, 0, 0, 0, 2, 1, 2, 3, 1), "nf": 5}
    blend.back_faces(mesh)
    assert mesh["nf"] == 5


def test_initial_visibility_keeps_toggle_targets():
    edit = parse('''{ renderModelInfo = { showHideMeshInfo = {
                    meshesToHide = { num = 1; item[0] = "trail"; }
                    meshesToShow = { num = 1; item[0] = "blade"; }
                    bodyKit = "Default"; } } }''')
    render = aibuild.actor_render(edit, "rig")
    assert render.scalar("showHideMeshInfo", "meshesToHide", "item[0]") == '"trail"'
    assert render.scalar("showHideMeshInfo", "meshesToShow", "item[0]") == '"blade"'
    assert render.find("showHideMeshInfo", "bodyKit") is None
    assert not aibuild.actor_render(parse("{}"), "rig").get("showHideMeshInfo")


def test_entity_tint_matches_model_and_supplies_the_missing_red_default():
    src = SimpleNamespace(
        has=lambda *args: True, text=lambda t, n: '{ init { mesh "' + n + '.mesh" } }',
        tree=lambda t, n: parse('{ edit = { renderModelInfo = { model = "' + n +
                                 '"; color = { g = 0.45; b = 0.18; } } } }'))
    assert blend.model_tint(src, ["a", "b"], {"a.mesh"}) == (1., .45, .18)
    assert blend.model_tint(src, ["a", "b"], {"other.mesh"}) == (1., 1., 1.)


def test_sparse_bloom_is_a_highlight_and_dark_diffuse_keeps_body_light():
    mask = np.zeros((1, 2, 4))
    mask[0, 1, :3] = 1
    pixels = blend.ghost_pixels(np.zeros((2, 4, 4)), mask, [.8, .1, .01], [1, .2, .02], [1, .45, .18], .5)
    assert np.allclose(pixels[0, 0], [.5, .225, .09, .5])
    assert np.allclose(pixels[1, -1], [1, .2, .02, 1.])
    assert pixels[0, 0, 0] * 7 * pixels[0, 0, 3] > 1


def test_flamed_is_character_contact_and_mixed_groups_do_not_get_whole_actor_impacts():
    hit = 'hitTestGroup "chest" {\n args {\n surfType Flamed\n }\n}\n'
    assert summon_fx.all_flamed(hit)
    assert not summon_fx.all_flamed(hit + 'hitTestGroup "arm" { args { surfType Metal } }')
    assert not summon_fx.all_flamed("")
    text, counts = _translate_joint_group_tokens(hit)
    assert "surfType" not in text and counts == {"omit:Flamed": 1}


def test_direct_arrival_reuses_both_phases_only_once(monkeypatch):
    source = parse('{ edit = { fxEffect = "entry"; } }')
    items = []
    for i, condition in enumerate(["FX_SPAWN_START", "FX_TELEPORT_ENTER", "FX_SUMMON_START", "FX_SPAWN_START"]):
        enabled = 'enabled = false;' if i == 3 else ''
        items.append(f'item[{i}] = {{ type = "FX_PARTICLE"; {enabled} duration = 750; '
                     f'startCondition = {{ num = 1; item[0] = "{condition}"; }} '
                     f'particleParms = {{ declPrt = "phase{i}"; }} }}')
    effect = "{ edit = { editEvents = { num = 4; " + "\n".join(items) + " } } }"
    ctx = SimpleNamespace(src=SimpleNamespace(tree=lambda *a: source),
                          effects=SimpleNamespace(assets=SimpleNamespace(decl_text=lambda *a: effect)))
    monkeypatch.setattr(summon_fx, "_burst", lambda ctx, name, source, rows: rows)
    rows = summon_fx._spawn(ctx, "test")
    assert [r.scalar("particleParms", "declPrt") for r in rows] == ['"phase0"', '"phase1"']
    assert all(r.scalar("startCondition", "item[0]") == '"FX_NONE"' and r.scalar("duration") == "750"
               for r in rows)


def test_impact_keeps_the_source_particle_and_missing_tint_components(monkeypatch):
    table = '''{ edit = { flaming = { particleImpact = { num = 1; item[0] = "hot_sparks"; }
               particleColorTint = { g = 0.247; b = 0.13; } } } }'''
    ctx = SimpleNamespace(effects=SimpleNamespace(assets=SimpleNamespace(decl_text=lambda *a: table)))
    monkeypatch.setattr(summon_fx, "_burst", lambda ctx, name, source, rows: rows)
    row, = summon_fx._impact(ctx, "test")
    assert row.scalar("particleParms", "declPrt") == '"hot_sparks"'
    assert [row.scalar("color", k) for k in "xyzw"] == ["1", "0.247", "0.13", "1"]
