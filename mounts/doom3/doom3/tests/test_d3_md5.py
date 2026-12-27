"""Independent corners and animation expectations for the Doom 3 MD5 reader."""

from pathlib import Path
import struct
from types import SimpleNamespace

import numpy as np
import pytest

from mounts.sdk.core.sources import SourceError
from mounts.doom3.doom3 import md5, poses, read
from mounts.doom3.doom3.source import SOURCE
from mounts.sdk.doom2016.anim import anim_tracks, player_clip
from mounts.sdk.doom2016.model import bmodel, skeleton_edit
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.weapon import spin
from mounts.sdk.doom2016.model.md6_codec import parse_mesh


_SKEL = "md6/mods/test/view.md6skl"
_MESH = """MD5Version 10
commandline "unit test"
numJoints 3
numMeshes 1
joints {
 "origin" -1 ( 0 0 0 ) ( 0 0 0 )
 "base" 0 ( 2 0 0 ) ( 0 0 -0.707106781 )
 "tip" 1 ( 2 1 0 ) ( 0 0 0 )
}
mesh {
 shader "test"
 numverts 3
 vert 0 ( 0 0 ) 2 1
 vert 1 ( 0 1 ) 0 2
 vert 2 ( 1 0 ) 3 1
 numtris 1
 tri 0 0 1 2
 numweights 4
 weight 0 1 .75 ( 1 0 0 )
 weight 1 2 .25 ( 0 0 0 )
 weight 2 1 1 ( 0 0 0 )
 weight 3 1 1 ( 0 -1 0 )
}
"""
_ANIM = """MD5Version 10
commandline ""
numFrames 2
numJoints 3
frameRate 24
numAnimatedComponents 3
hierarchy {
 "origin" -1 0 0
 "base" 0 33 0 // Tx Qz
 "tip" 1 2 2   // Ty
}
bounds {
 ( -2 -2 -1 ) ( 4 4 1 )
 ( -2 -2 -1 ) ( 4 4 1 )
}
baseframe {
 ( 0 0 0 ) ( 0 0 0 )
 ( 0 0 0 ) ( 0 0 0 )
 ( 1 0 0 ) ( 0 0 0.707106781 )
}
frame 0 { 2 -0.707106781 0 }
frame 1 { 4 0 1 }
"""


def test_md5_global_bind_conjugate_clockwise_corners_and_four_slot_encoding():
    m = md5.read_mesh(_MESH)
    assert m.materials == ["test"]
    output = md5.cook(m, _SKEL, {"test": "mods/test/m"}, view=False,
                      pickup_materials={"test": "mods/test/static"})
    target = parse_mesh(output.mesh)
    assert target.skeleton_name == _SKEL.encode()
    s = target.meshes[0]
    assert s.material == b"mods/test/m" and s.indices == struct.pack(">3H", 0, 1, 2)
    verts = np.frombuffer(s.verts, dtype="u1").reshape(-1, 48)
    points = np.frombuffer(s.verts, dtype=">f4").reshape(-1, 12)[:, :5]
    np.testing.assert_allclose(points[:, :3], np.array([(2, 0, 0), (2, 1, 0), (3, 0, 0)]) * 4/3, atol=1e-6)
    np.testing.assert_array_equal(points[:, 3:], [(0, 0), (0, 1), (1, 0)])
    np.testing.assert_allclose(verts[:, 20:23], [[128, 128, 255]] * 3, atol=1)
    assert verts[1, 28:30].tolist() == [1, 2] and verts[1, 27] == 128 | 64
    assert skeleton_edit.joint_table(output.skeleton) == [("origin", -1), ("base", 0), ("tip", 1)]
    local = skeleton_edit.bind_pose(output.skeleton)
    np.testing.assert_allclose(local[2][1], (4/3, 0, 0), atol=1e-6)
    pickup = bmodel.parse(output.static)
    assert pickup["material"] == b"mods/test/static"
    np.testing.assert_allclose(pickup["bmin"], -np.array(pickup["bmax"]), atol=1e-6)


def test_md5_sparse_channels_and_visual_offset_survive_host_origin_consumption():
    m = md5.read_mesh(_MESH)
    offset = (1, -2, 3)
    raw, count, fps = md5.clip(m, _ANIM, _SKEL, view=True, offset=offset)
    assert (count, fps) == (2, 24)
    first, last = anim_tracks.sample(raw)
    for (r, t), expected in [(first, (3, -1, 3)), (last, (6, -1, 3))]:
        assert t[0] == [0, 0, 0]
        tip = quat_matrix(r[1]) @ t[2] + t[1]
        np.testing.assert_allclose(tip, np.array(expected) * 4/3, atol=.001)
    output = md5.cook(m, _SKEL, {"test": "mods/test/m"}, view=True, offset=offset, idle=_ANIM)
    assert output.static is None
    profile = player_clip.profile_from_bmd6skl(output.skeleton, _SKEL.encode())
    player_clip.verify_player_clip(raw, profile)
    for i, (q, t) in enumerate(skeleton_edit.bind_pose(output.skeleton)):
        np.testing.assert_allclose(t, first[1][i], atol=1e-6)
        np.testing.assert_allclose(quat_matrix(q), quat_matrix(first[0][i]), atol=.001)


def test_pose_check_detects_camera_offset_even_with_valid_clip_and_skeleton(tmp_path):
    rig = md5.read_mesh(_MESH)
    offset = (1, -2, 3)
    output = md5.cook(rig, _SKEL, {"test": "mods/test/m"}, view=True, offset=offset, idle=_ANIM)
    (tmp_path / "view.bmd6model").write_bytes(output.mesh)
    (tmp_path / "view.bmd6skl").write_bytes(output.skeleton)
    weapon = SimpleNamespace(kind="bullet", view=read.Model("mesh", offset, {}))
    mount = SimpleNamespace(text={"mesh": _MESH, "shoot": _ANIM}.__getitem__)
    states = {"shoot": {"path": "shoot", "clip": "actions/shoot.md6anim"}}

    def compare_with_shift(shift):
        raw, _, _ = md5.clip(rig, _ANIM, _SKEL, view=True, offset=shift)
        (tmp_path / "shoot.bmd6anim").write_bytes(raw)
        return poses.compare(mount, weapon, tmp_path, tmp_path, states)

    assert compare_with_shift(offset)["max_error"] < .01
    shifted = compare_with_shift((2, -2, 3))
    assert shifted["frames"] == 2 and shifted["max_error"] > poses.ERROR_LIMIT
    assert shifted["max_error"] == pytest.approx(4 / 3, abs=.01)


def _check_local_points(model, output):
    # A bind point unpacked through every participating inverse must recover
    # every independent MD5 weight offset, even when a fifth weight was
    # folded away from the runtime palette.
    skeleton = skeleton_edit._parse(output.skeleton)
    inverse = np.array([struct.unpack(">12f", row) for row in skeleton["inverse"]]).reshape(-1, 3, 4)
    for surface, geometry in zip(model.surfaces, parse_mesh(output.mesh).meshes, strict=True):
        source = surface.indices.ravel()
        target = np.frombuffer(geometry.indices, ">u2")
        xyz = np.frombuffer(geometry.verts, ">f4").reshape(-1, 12)[target, :3]
        points = np.column_stack((xyz, np.ones(len(xyz))))
        offsets = np.einsum("nvij,nj->nvi", inverse[surface.joints[source]], points)
        np.testing.assert_allclose(offsets, surface.offsets[source] * 4/3, atol=.0001, rtol=0)


def test_skin_bind_is_reconstructed_from_local_weight_points():
    # Both joints address the same triangle in different local frames.
    # The exported display pose does not make the corners coincide.
    mesh = _MESH.split("numverts")[0] + """numverts 3
        vert 0 ( 0 0 ) 0 2
        vert 1 ( 0 1 ) 2 2
        vert 2 ( 1 0 ) 4 2
        numtris 1
        tri 0 0 1 2
        numweights 6
        weight 0 1 .6 ( 0 0 0 )
        weight 1 2 .4 ( 1 -2 0 )
        weight 2 1 .6 ( 0 1 0 )
        weight 3 2 .4 ( 2 -2 0 )
        weight 4 1 .6 ( 1 0 0 )
        weight 5 2 .4 ( 1 -3 0 )
    }"""
    model = md5.read_mesh(mesh)
    output = md5.cook(model, _SKEL, {"test": "mods/test/m"}, view=True, idle=_ANIM)
    _check_local_points(model, output)


def test_spin_joint_completes_one_turn_at_source_speed():
    raw, count, fps = md5.clip(md5.read_mesh(_MESH), _ANIM, _SKEL, view=True, spin=("tip", 60 * 60 / 7))
    assert (count - 1) / fps == pytest.approx(.7)
    assert spin.is_full_turn(raw)
    r, t = anim_tracks.sample(raw)[0]
    assert set(r) == {0, 2} and set(t) == {0}
    np.testing.assert_allclose(quat_matrix(r[2]), np.eye(3), atol=.001)


def test_hold_uses_source_pose_at_custom_duration():
    m = md5.read_mesh(_MESH)
    raw, count, fps = md5.clip(m, _ANIM, _SKEL, view=True, hold=(8, 60))
    assert (count, fps) == (8, 60)
    frames = anim_tracks.sample(raw)
    assert len(frames) == count and all(frame == frames[0] for frame in frames)
    np.testing.assert_allclose(frames[0][1][1], (8/3, 0, 0))


@pytest.mark.parametrize("wrong", [
    _MESH.replace("10", "7"), _MESH.replace('"tip" 1', '"tip" 2'),
    _MESH.replace("2 1 1 (", "2 8 1 ("), _MESH.replace("tri 0 0 1 2", "tri 0 0 1 3"),
    _MESH.replace("weight 1 2 .25", "weight 1 2 .15"), _MESH[:110],
])
def test_reject_invalid_mesh(wrong):
    with pytest.raises(ValueError):
        md5.read_mesh(wrong)


def test_reject_wrong_animation_and_overlapping_channels():
    model = md5.read_mesh(_MESH)
    with pytest.raises(ValueError, match="different joint"):
        md5.clip(model, _ANIM.replace('"tip"', '"heel"'), _SKEL, view=True)
    with pytest.raises(ValueError, match="overlapping"):
        md5.clip(model, _ANIM.replace('"tip" 1 2 2', '"tip" 1 2 1'), _SKEL, view=True)


@pytest.mark.mounted
def test_base_weapon_meshes_and_all_sibling_clips_decode_together():
    try:
        install = SOURCE.locate()
    except SourceError as e:
        pytest.skip(str(e))
    tested, clips = set(), set()
    with read.Mount(install) as mount:
        for path in mount.names:
            if not path.startswith("def/weapon_") or path.endswith("pda.def"):
                continue
            weapon = read.weapon(mount, Path(path).stem)
            for view, model in [(True, weapon.view), (False, weapon.world)]:
                if model is None:
                    continue
                source = md5.read_mesh(mount.text(model.mesh))
                kwargs = dict(view=view, offset=model.offset)
                idle = mount.text(model.first("idle").path)
                output = md5.cook(source, _SKEL, {s: "mods/test/a" for s in source.materials}, idle=idle, **kwargs)
                _check_local_points(source, output)
                profile = player_clip.profile_from_bmd6skl(output.skeleton, _SKEL.encode())
                target = parse_mesh(output.mesh)
                assert len(target.meshes) == len(source.materials)
                for src, draw in zip(source.surfaces, target.meshes, strict=True):
                    assert len(draw.indices) == 2 * src.indices.size
                    data = np.frombuffer(draw.verts, dtype="u1").reshape(-1, 48)
                    assert np.max(data[:, 28:32]) < draw.num_joints
                    for start in (20, 24):
                        axes = data[:, start:start+3] / 127.5 - 1
                        np.testing.assert_allclose(np.linalg.norm(axes, axis=1), 1, atol=.008)
                tested.add(model.mesh)
                directory = model.mesh.rsplit("/", 1)[0] + "/"
                for anim in mount.names:
                    if anim.startswith(directory) and anim.endswith(".md5anim"):
                        body, count, fps = md5.clip(source, mount.text(anim), _SKEL, **kwargs)
                        verified = player_clip.verify_player_clip(body, profile)
                        assert (verified["num_frames"], verified["frame_rate"]) == (count, fps)
                        clips.add(anim)
    assert (len(tested), len(clips)) == (23, 101)
