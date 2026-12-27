"""The clip track writer and the skeleton editor, on made-up files (no game data).  That an unchanged rebuild of
every converted Tyrant clip and of every stock skeleton is byte-identical is measured against the local files by
the campaign's scripts (work/M11/tracktest.py, skltest.py)."""
from __future__ import annotations

import math
import random
import struct
from types import SimpleNamespace

import pytest

from mounts.sdk.doom2016.model import skeleton_edit as SE
from mounts.sdk.doom2016.anim.anim_frames import AnimationFrameError, dequant3
from mounts.sdk.doom2016.anim.anim_tracks import AnimTrackError, quant3, rebuild, retarget, sample
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.anim.framesets import _tracks, _value
from mounts.doom_eternal.eternal.rules.animation.tests.legrig_fixtures import biped, cooked_skeleton, empty_clip, quat


def angle(a, b):
    return math.degrees(2 * math.acos(min(1.0, abs(sum(x * y for x, y in zip(a, b))))))


def test_quant3_inverts_the_decoder():
    rnd = random.Random(3)
    for _ in range(500):
        q = [rnd.uniform(-1, 1) for _ in range(4)]
        n = math.sqrt(sum(c * c for c in q))
        q = [c / n for c in q]
        assert angle(q, dequant3(*quant3(q))[0]) < 0.02


@pytest.mark.parametrize("splits", [(), (7,), (5, 11)])
def test_an_unchanged_rebuild_is_identical(splits):
    clip = empty_clip(16, splits)
    assert rebuild(clip) == clip


@pytest.mark.parametrize("splits", [(), (7,), (5, 11)])
def test_added_tracks_decode_to_the_given_values(splits):
    frames = 16
    clip = empty_clip(frames, splits)
    rot = {3: [quat((0, 0, 1), 4.0 * f) for f in range(frames)], 5: [(0.0, 0.0, 0.0, 1.0)] * frames}
    trans = {3: [(0.5 * f, 3.0 if f < 8 else 4.0, -2.0) for f in range(frames)]}
    out = rebuild(clip, rot, trans)
    assert rebuild(out) == out                                    # the written clip is in the file's own layout
    got = sample(out)
    for f in range(frames):
        r, t = got[f]
        assert angle(r[3], rot[3][f]) < 0.02 and angle(r[5], rot[5][f]) < 0.02
        assert max(abs(a - b) for a, b in zip(t[3], trans[3][f])) < 1e-6
    # a second pass adds further joints behind the first ones
    more = rebuild(out, {9: [quat((1, 0, 0), 2.0 * f) for f in range(frames)]})
    r, _t = sample(more)[10]
    assert angle(r[9], quat((1, 0, 0), 20.0)) < 0.02 and angle(r[3], rot[3][10]) < 0.02


def test_a_constant_track_takes_no_keys():
    clip = empty_clip(16)
    moving = rebuild(clip, {2: [quat((0, 0, 1), f) for f in range(16)]})
    still = rebuild(clip, {2: [quat((0, 0, 1), 30)] * 16})
    assert len(still) < len(moving)
    assert all(angle(r[2], quat((0, 0, 1), 30)) < 0.02 for r, _t in sample(still))


def test_tracks_the_clip_cannot_take_are_refused():
    clip = rebuild(empty_clip(8), {4: [(0.0, 0.0, 0.0, 1.0)] * 8})
    with pytest.raises(AnimTrackError):
        rebuild(clip, {4: [(0.0, 0.0, 0.0, 1.0)] * 8})             # the joint has a track already
    with pytest.raises(AnimTrackError):
        rebuild(clip, {2: [(0.0, 0.0, 0.0, 1.0)] * 8})             # below the last animated joint
    with pytest.raises(AnimTrackError):
        rebuild(clip, {6: [(0.0, 0.0, 0.0, 1.0)] * 7})             # one value a frame


@pytest.mark.parametrize("last_child", [False, True])
def test_skeleton_edit_renames_and_appends(last_child):
    cooked = biped(last_child=last_child)
    assert SE.edit(cooked) == cooked
    table = SE.joint_table(cooked)
    assert table[3] == ("leg_upper_lf", 1) and len(table) == 11
    out = SE.edit(cooked, rename={"LEG_UPPER_LF": "leftupleg"}, add=[("rig_a", 0, 3), ("rig_b", 0, None)])
    after = SE.joint_table(out)
    assert after[3] == ("leftupleg", 1) and after[11:] == [("rig_a", 0), ("rig_b", 0)]
    assert SE.bind_pose(out)[:11] == SE.bind_pose(cooked) and SE.bind_pose(out)[11] == ((0, 0, 0, 1), (0, 0, 0))
    assert len(out) - len(cooked) == len("rig_a") + len("rig_b") - 3      # inside the padded slots: only the names grow
    # past the padded slots every table grows by eight slots and still reads back
    grown = SE.edit(cooked, add=[("extra_%d" % i, 0, None) for i in range(7)])
    assert [n for n, _p in SE.joint_table(grown)][11:] == ["extra_%d" % i for i in range(7)]
    assert SE.edit(grown) == grown and SE.bind_pose(grown)[:11] == SE.bind_pose(cooked)


def test_skeleton_edit_keeps_the_weights_of_the_joint_it_is_like():
    cooked = cooked_skeleton([("origin", -1, (0, 0, 0, 1), (0, 0, 0)), ("a", 0, (0, 0, 0, 1), (1, 0, 0)),
                              ("b", 1, (0, 0, 0, 1), (1, 0, 0))])
    out = SE.edit(cooked, add=[("like_a", 0, 1), ("like_b", 0, 2), ("alone", 0, None)])
    state = SE._parse(out)
    first, second = (state["weights"][o] for o in sorted(state["weights"]))
    assert list(first[:6]) == [255] * 6
    assert list(second[:6]) == [0, 255, 0, 255, 0, 0]


def test_skeleton_edit_refuses_a_taken_name():
    cooked = biped()
    with pytest.raises(SE.SkeletonEditError):
        SE.edit(cooked, add=[("HIPS", 0, None)])
    with pytest.raises(SE.SkeletonEditError):
        SE.edit(cooked, rename={"spine": "hips"})


def test_multiple_skeletons_use_the_named_skeleton_and_survive_an_unchanged_rebuild():
    directory = struct.pack(">19H", 2, 0x1234, 0x4321, *range(38, 54))
    from tools.re.md6_viewer import Anim

    clip = empty_clip(8, remap=directory + bytes(16))
    viewer = Anim(clip)
    assert viewer.boundaries == [0]
    assert not any(viewer.maps.values())
    assert rebuild(clip) == clip
    changed = rebuild(clip, {3: [quat((0, 0, 1), 10)] * 8})
    assert struct.unpack_from(">2H", parse_container(changed)["blob"], 0x90) == (1, 0x1234)
    assert all(3 in r for r, _ in sample(changed))
    moved = retarget(clip, {}, check=0x4321)
    assert struct.unpack_from(">2H", parse_container(moved)["blob"], 0x90) == (1, 0x4321)
    assert rebuild(moved) == moved


@pytest.mark.parametrize("remap", [bytes(32), struct.pack(">H", 2) + bytes(30), struct.pack(">H", 2) + bytes(50)])
def test_bad_remap_directory_is_rejected(remap):
    with pytest.raises(AnimationFrameError):
        sample(empty_clip(8, remap=remap))

def test_shortened_frameset_keeps_interpolated_pose_and_uses_next_set_at_overlap():
    # The first set has a masked target at frame 3 and reserves an extra
    # 16-byte block beyond the key. The directory starts set two at 3.
    data = bytearray(96)
    struct.pack_into(">3f", data, 16, 9, 6, 3)
    data[48] = 0x10
    struct.pack_into(">3f", data, 64, 12, 13, 14)
    first = dict(base=0, frameStart=0, frameRange=4, rangeR=16, rangeS=16, rangeT=16,
                 rangeU=48, RBits=48, firstT=0, TBits=48)
    second = dict(first, base=64, frameStart=3, frameRange=1, rangeU=16, RBits=16, TBits=16)
    anim = SimpleNamespace(maps=dict(animR=[], animS=[], animT=[1], animU=[]), fs=[first, second], b=data)
    times, values = _tracks(anim)[2][0]
    assert times == [0, 1, 2, 3]
    assert struct.unpack(">3f", _value("T", times, values, 2)) == (6, 4, 2)
    assert struct.unpack(">3f", _value("T", times, values, 3)) == (12, 13, 14)
    data[32] = 1
    with pytest.raises(ValueError, match="range array"):
        _tracks(anim)
