import struct
from types import SimpleNamespace

import numpy as np
import pytest

from mounts.doom_dark_ages.darkages.read.mesh import _influences
from mounts.doom_dark_ages.darkages.read.skeleton import parse_skeleton
from mounts.doom_dark_ages.darkages.read.tests.test_skeleton import skeleton_body
from mounts.doom_dark_ages.darkages.rig import actor_skeleton, aim_joint, build_skinned_model, reduced_skin_vertices, skeleton_crc, target_influences
from mounts.sdk.doom2016.model import skeleton_edit
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.doom2016.model.md6_codec import parse_mesh


@pytest.mark.parametrize("count,tail,nw,tw,expected", [
    (1, [], 9, 128, []),
    (2, [2, 1, 64, 0], 0, 128, [64/255]),
    (3, [2, 1, 3, 64], 0, 128, [64/255, 0]),
    (4, [2, 1, 3, 7], 0x42, 169, [41/254, 4/45, 2/60]),
    (5, [2, 1, 3, 7, 5, 68, 31, 17], 0, 128, [68/255, 31/255, 17/255, 0]),
    (6, [2, 1, 3, 7, 5, 6, 64, 36], 0x21, 141, [64/255, 36/255, 13/254, 2/75, 1/89]),
    (7, [2, 1, 3, 7, 5, 6, 0, 64, 36, 12, 6, 5], 0, 128, [64/255, 36/255, 12/255, 6/255, 5/255, 0]),
    (8, [2, 1, 3, 7, 5, 6, 0, 8, 64, 36, 12, 6], 0x21, 132,
     [64/255, 36/255, 12/255, 6/255, 4/254, 2/104, 1/120]),
])
def test_source_shader_weight_branches(count, tail, nw, tw, expected):
    ids, weights = _influences(count, np.array([tail], dtype=np.uint8), np.array([nw]), np.array([tw]))
    assert ids[0].tolist() == ([nw] if count == 1 else tail[:count])
    np.testing.assert_allclose(weights[0], [1-sum(expected), *expected])


def test_four_weight_projection_combines_repeated_joints():
    joints = np.array([[9, 3, 1, 9, 6, 6]], dtype=np.uint16)
    weights = np.array([[0.38, 0.25, 0.17, 0.08, 0.07, 0.05]])
    ids, w1, nw = target_influences(joints, weights, np.zeros((1, 3)), ((), (), ()))
    assert ids[0].tolist() == [9, 3, 1, 6]
    decoded = [w1[0]/254, (nw[0] >> 4)/45, (nw[0] & 15)/60]
    np.testing.assert_allclose(decoded, [.25, .17, .12], atol=.012)


@pytest.mark.parametrize("handedness", [0, 128])
def test_rigid_vertices_use_only_their_source_joint_even_after_the_shader_unpacks_handedness(handedness):
    joints = np.array([[4, 9, 8, 7], [6, 4, 6, 2]])
    weights = np.array([[1., 0., 0., 0.], [.4, 0., .6, 0.]])
    ids, tangent, normal = target_influences(joints, weights, np.zeros((2, 3)), ((), (), ()))
    np.testing.assert_array_equal(ids, [[4]*4, [6]*4])
    np.testing.assert_array_equal(normal, 0)
    byte = (tangent | handedness) / 255. * 255.1
    w1 = (byte - np.floor(byte / 128.) * 128.) / 254.
    if handedness:
        assert np.all(w1 > 0)
    positions = np.arange(10.) ** 2
    result = positions[ids[:,0]] * (1-w1) + positions[ids[:,1]] * w1
    np.testing.assert_allclose(result, positions[[4,6]], atol=1e-12)


def test_reduction_report_counts_only_indexed_vertices_with_distinct_positive_joints():
    ids = np.array([[0, 1, 2, 3, 4], [0, 1, 2, 3, 3], [0, 1, 2, 3, 4],
                    [0, 1, 2, 3, 4]])
    weights = np.full(ids.shape, .2)
    weights[2] = (.25, .25, .25, .25, 0.)
    draw = SimpleNamespace(name="skin", joints=ids, weights=weights, indices=[0, 1, 2, 2, 1, 0])
    assert reduced_skin_vertices([draw]) == {"skin": 1}


def test_stock_head_joint_follows_the_source_aim_anchor():
    source = parse_skeleton(skeleton_body())
    tags = {"aimassist_HEAD": ("hand", (0, 0, 0), (0, 0, 0, 1))}
    rig = actor_skeleton(source, tags)
    assert rig.joint_names == (*source.joint_names, "head")
    assert rig.parents == (*source.parents, 1)
    assert rig.translations[-1] == (0, 0, 0)
    assert rig.inverse_bind[-1] == source.inverse_bind[1]
    assert all(r[-1] == r[1] for r in rig.group_weights)
    assert rig.max_inverse_bind_error() == source.max_inverse_bind_error()
    assert aim_joint(rig, tags, "head") == "head"
    assert actor_skeleton(rig, tags) is rig
    assert actor_skeleton(source, {}) is source
    with pytest.raises(ValueError, match="missing joint"):
        actor_skeleton(source, {"aimassist_head": ("missing", (), ())})


@pytest.mark.mounted
@pytest.mark.parametrize("actor", ["ai/superheavy/baron", "ai/heavy/hellknight"])
def test_mounted_head_joint_is_shared_by_the_cooked_mesh_skeleton_and_idle(actor):
    from mounts.sdk.core.decl.decltext import parse
    from mounts.sdk.core.sources import SourceError
    from mounts.doom_dark_ages.darkages.animation import cook_animation, event_anchors
    from mounts.doom_dark_ages.darkages.effects import tags
    from mounts.doom_dark_ages.darkages.extract import actor_inheritance, model_binding
    from mounts.doom_dark_ages.darkages.read.mesh import load_rigged_lod0
    from mounts.doom_dark_ages.darkages.source import SOURCE
    from mounts.sdk.doom2016.anim.anim_r1 import parse_container

    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open() as catalog:
        _, name, _, _ = actor_inheritance(catalog, actor)
        definition, mesh = model_binding(catalog, name)
        model = parse(definition.decode("utf-8-sig"))
        source, draws = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
        anchors = tags(model)
        bindings = event_anchors(model, source, anchors)
        skeleton = actor_skeleton(source, anchors, bindings)
        target = "md6/mods/test/body.md6skl"
        mesh, bones = build_skinned_model(draws[:1], skeleton, {draws[0].material: "mods/test/body"}, target)
        nodes = skeleton_edit.joint_table(bones)
        count = len(source.joint_names)
        assert nodes[:count] == list(zip(source.joint_names, source.parents))
        assert nodes[count] == ("head", source.joint_names.index(anchors["aimassist_head"][0]))
        assert 0 < len(bindings) and len(nodes) <= 256
        if actor == "ai/superheavy/baron":
            assert bindings["gap_closer_attack_tag"] == "gap_closer_attack_tag"
        else:
            assert bindings["melee_axe"] == "axe_part01_md"
            assert bindings["weapon_axe_head"] == "weapon_axe_head"
        decoded = skeleton_edit._parse(bones)
        for tag, binding in bindings.items():
            parent, trans, quat = anchors[tag]
            if binding != parent:
                idx = skeleton.joint_names.index(binding)
                assert nodes[idx] == (binding, source.joint_names.index(parent))
                assert struct.unpack(">3f", decoded["trans"][idx]) == pytest.approx(np.array(trans) * UNITS_PER_METRE)
                assert struct.unpack(">4f", decoded["quat"][idx]) == pytest.approx(quat)
        cooked = parse_mesh(mesh)
        assert cooked.skeleton_name.decode() == target
        assert len(cooked.joint_remap) == (len(nodes) + 7) & ~7
        draw = cooked.meshes[0]
        base_mesh, _ = build_skinned_model(draws[:1], actor_skeleton(source, anchors), {draws[0].material: "mods/test/body"}, target)
        assert draw.verts == parse_mesh(base_mesh).meshes[0].verts
        assert draw.joint_offset + draw.num_joints <= len(nodes)
        assert skeleton.max_inverse_bind_error() == source.max_inverse_bind_error()
        alias = model.scalar("edit", "aliasMap", '"combat/idle"').strip('"')
        clip = parse_container(cook_animation(catalog, alias, target, skeleton_crc(skeleton)))
        assert int.from_bytes(clip["blob"][0x92:0x94], "big") == skeleton_edit._parse(bones)["crc"]


def test_at_a_joint_origin_merging_into_its_parent_keeps_a_distant_limb_weight():
    parents = (-1, 0, 0, 0, 0)
    centers = np.array([[0, 0, 0], [0, 0, 0], [1, 0, 0], [2, 0, 0], [3, 0, 0]])
    ancestors = np.diag(np.arange(5))
    ids, _, _ = target_influences(np.array([[0, 1, 2, 3, 4]]), np.array([[.35, .25, .2, .15, .05]]),
                                  np.zeros((1, 3)), (parents, centers, ancestors))
    assert 4 in ids[0]
    assert len(set(ids[0]) & {0, 1}) == 1


def test_target_pair_preserves_skeleton_groups_vertex_bindings_and_units():
    rig = parse_skeleton(skeleton_body())
    draw = SimpleNamespace(name="hand", material="source_skin", positions=np.eye(3), uvs=np.zeros((3, 2)),
                           indices=np.array([0, 1, 2]), joints=np.tile([1, 0], (3, 1)),
                           weights=np.tile([.75, .25], (3, 1)), normals=np.tile([0, 0, 1], (3, 1)),
                           tangents=np.tile([1, 0, 0], (3, 1)), tangent_sign=np.array([128, 0, 128], dtype=np.uint8))
    mesh, skl = build_skinned_model((draw,), rig, {"source_skin":"mods/example/skin"}, "md6/mods/example/body.md6skl")
    target = parse_mesh(mesh)
    assert target.skeleton_name == b"md6/mods/example/body.md6skl"
    assert target.meshes[0].material == b"mods/example/skin"
    rows = np.frombuffer(target.meshes[0].verts, dtype="u1").reshape(-1, 48)
    assert rows[:,28:32].tolist() == [[1, 0, 1, 1]] * 3
    assert rows[:,27].tolist() == [192, 64, 192]
    decoded = skeleton_edit._parse(skl)
    assert skeleton_edit.joint_table(skl) == [("root", -1), ("hand", 0)]
    assert decoded["crc"] == skeleton_crc(rig)
    assert decoded["weights"][decoded["jw"][2]][:2] == bytes([0, 255])
    assert struct.unpack(">3f", decoded["trans"][1]) == pytest.approx((0, 2*UNITS_PER_METRE, 0))
    assert struct.unpack(">12f", decoded["inverse"][1])[7] == pytest.approx(-2*UNITS_PER_METRE)
    assert skeleton_edit.edit(skl) == skl
