from dataclasses import replace

import numpy as np
import pytest

from mounts.cod_waw.codwaw import melee
from mounts.cod_waw.codwaw.read.xanim import Track, XAnim
from mounts.cod_waw.codwaw.weapon_models import _event_block, _md6


def test_source_melee_has_finite_states_continuous_poses_and_one_copy_of_each_note():
    move = Track((0, 19), np.array([[0., 0., 0.], [19., 0., 0.]]))
    turn = Track((0, 19), np.array([[0., 0., 0., 1.], [0., 0., 1., 0.]]))
    action = XAnim(20, 30, False, 1, {"joint": turn}, {"joint": move},
                   (("windup", 1), ("contact", 2), ("withdraw", 16)), None)
    parts = list(melee.phases(action, 0.05, 0.50))
    assert [n for n, _ in parts] == ["melee_into", "melee", "melee_out"]
    assert [(p.frame_count - 1) / p.fps for _, p in parts] == [0.05, 0.10, 0.35]
    assert [n for _, p in parts for n, _ in p.notes] == ["windup", "contact", "withdraw"]
    for (_, a), (_, b) in zip(parts, parts[1:]):
        np.testing.assert_allclose(a.translations["joint"].values[-1], b.translations["joint"].values[0])
        np.testing.assert_allclose(a.rotations["joint"].values[-1], b.rotations["joint"].values[0])
    sprint = dict(melee.phases(replace(action, notes=()), 0.15, 1.0))
    assert sprint["melee_into"].frame_count == 10 and sprint["melee_out"].frame_count == 46
    with pytest.raises(ValueError):
        list(melee.phases(action, 0.6, 0.5))


def test_melee_trace_and_all_stock_exit_guards_survive_the_two_model_web():
    start = _event_block("strike", melee.hands_events("melee"))
    assert 'string "right_hand"' in start and 'string "melee_impact"' in start
    assert 'event "ae_handsStartJointMeleeTrace"' in start
    knife = _event_block("strike", melee.hands_events("melee", weapon_endpoint=True))
    assert 'event "ae_handsStartMeleeTraceTag"' in knife
    assert 'string "right_hand"' in knife and 'string "melee_trace"' in knife
    assert "ae_handsStartJointMeleeTrace" not in knife
    model = _md6("fixture.md6mesh", fx_joints=("melee_impact",), contact=("tag_view", 80.))
    assert 'tag "melee_trace" {\n\t\t\t\ttrans ( 80 0 0 )' in model and 'parent "tag_view"' in model
    assert 'prop "_info"' in model and 'tag "melee_impact"' in model and 'parent "melee_impact"' in model
    recovery = _event_block("recover", melee.hands_events("melee_out"))
    for event in ("ae_handsEndMeleeTrace", "ae_stopMeleeLunge", "ae_zoomInhibitOff", "ae_setInterruptible"):
        assert f'event "{event}"' in recovery
    for tree in melee.selected_trees(("slash_hands", "slash"), ("stick_hands", "stick")):
        assert tree.blend_eq == "anim[meleeSelect]"
        assert [a.wrap for a in tree.anims] == ["WRAP_CLAMP"] * 3
        assert tree.anims[0].clip == tree.anims[2].clip and tree.anims[1].clip != tree.anims[0].clip

def test_forward_melee_reach_is_inherited_from_the_projectile():
    data = {
        "generated/decls/weapon/family.decl": b'{edit={meleeProjectile="coop/strike";maxRange=999;}}',
        "generated/decls/projectile/coop/strike.decl": b'{inherit="base/strike";edit={}}',
        "generated/decls/projectile/base/strike.decl": b'{edit={maxRange=73;}}',
    }
    class Stock:
        has_path = staticmethod(data.__contains__)
        read = staticmethod(data.__getitem__)

    assert melee.native_reach(Stock(), "family") == 73
    with pytest.raises(ValueError, match="native melee projectile maxRange"):
        melee.native_reach(Stock(), "missing")
