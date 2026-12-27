"""Compare cloth and multipart poses with the mounted source rig."""

from types import SimpleNamespace

import numpy as np
import pytest

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import cloth_pose, gibs, render_parts
from mounts.doom_dark_ages.darkages.extract import model_binding
from mounts.doom_dark_ages.darkages.read.cloth import read_resource
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.source import SOURCE


def test_independent_physics_bodies_and_attached_render_parts():
    base = np.tile(np.eye(4), (5, 1, 1))
    base[:, 0, 3] = np.arange(5)
    parents = (-1, 0, 1, 2, 0)
    body = np.eye(4)
    body[:2, :2] = [[0, -1], [1, 0]]
    body[:3, 3] = (4, 5, 6)
    arm = np.eye(4)
    arm[:3, 3] = (-3, 0, 1)
    pose = cloth_pose.ragdoll_pose(parents, base, {1: body, 2: arm})
    np.testing.assert_array_equal(pose[[1, 2]], [body, arm])
    np.testing.assert_array_equal(pose[[0, 4]], base[[0, 4]])
    np.testing.assert_array_equal(pose[3, :3, 3], [-2, 0, 1])
    one, two = cloth_pose.part_poses(pose, [
        SimpleNamespace(joint_map={0: 1, 2: 0, 4: 2}), SimpleNamespace(joint_map={2: 1, 3: 0})])
    np.testing.assert_array_equal(one[0], two[1])


@pytest.mark.mounted
@pytest.mark.parametrize(("suffix", "scale"), [
    ("", 1.), ("$explicitscale=8.333333e-01,8.333333e-01,8.333333e-01", 5/6)])
def test_elemental_skinned_pins_and_deformed_pose(suffix, scale):
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog:
        definition, mesh = model_binding(catalog, "characters/painelemental/base/painelemental")
        skeleton, draws = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
        parts = render_parts.partition(skeleton, default_surfaces(draws, definition.decode()))
        model = parse(definition.decode())
        ragdoll = gibs.read_ragdoll(catalog, model)
        source = unquote(model.scalar("edit", "havokClothResource"))
        cloth, = read_resource(catalog.body(catalog.find("havokcloth", source + suffix)))["clothDatas"]
    world = np.tile(np.eye(4), (len(skeleton.parents), 1, 1))
    world[:, :3] = np.asarray(skeleton.inverse_bind).reshape(-1, 3, 4)
    world = np.linalg.inv(world)
    world[:, :3, 3] *= scale
    rigid = np.array([[0., -1, 0, .5], [1, 0, 0, -1], [0, 0, 1, 2], [0, 0, 0, 1]])
    body_joints = {name.casefold(): i for i, name in enumerate(skeleton.joint_names)}
    physical = {body_joints[name]: rigid @ world[body_joints[name]] for name, _, _ in ragdoll.bodies}
    post_ragdoll = cloth_pose.ragdoll_pose(skeleton.parents, world, physical)
    pose = world.copy()
    outputs = set()
    pins = 0
    for network in cloth_pose.compile_networks(cloth, "Simulate"):
        rest = np.array(network.simulation["simClothPoses"][0]["positions"])[:, :3]
        points, normals = network.reference.evaluate(world)
        local = next(c for c in network.simulation["staticConstraintSets"] if c["$type"] == "hclLocalRangeConstraintSet")
        ranges = local["localConstraints"] or local["localStiffnessConstraints"]
        vertices = dict(zip(network.pin_particles, network.pin_vertices, strict=True))
        vertices.update({r["particleIndex"]: r["referenceVertex"] for r in ranges})
        np.testing.assert_allclose(points[[vertices[i] for i in range(len(rest))]], rest, rtol=0, atol=8e-5)
        ref, moved_normals = network.reference.evaluate(post_ragdoll)
        np.testing.assert_allclose(ref, points @ rigid[:3, :3].T + rigid[:3, 3], atol=8e-5)
        np.testing.assert_allclose(moved_normals, normals @ rigid[:3, :3].T, atol=8e-5)
        particles = rest @ rigid[:3, :3].T + rigid[:3, 3]
        original = particles.copy()
        network.pin(particles, ref)
        np.testing.assert_array_equal(particles[network.pin_particles], ref[network.pin_vertices])
        network.write_pose(pose, original)
        np.testing.assert_allclose(pose[network.output_joints], rigid @ world[network.output_joints], atol=8e-6)
        particles[:, 1] += .04 * particles[:, 0] ** 2
        network.write_pose(pose, particles)
        axes = pose[network.output_joints, :3, :3]
        np.testing.assert_allclose(axes.transpose(0, 2, 1) @ axes, np.tile(np.eye(3), (len(axes), 1, 1)), atol=1e-10)
        np.testing.assert_allclose(np.linalg.det(axes), 1.)
        outputs.update(network.output_joints)
        pins += len(network.pin_particles)
    assert len(outputs) == 124 and pins == 29
    palettes = cloth_pose.part_poses(pose, parts)
    for part, palette in zip(parts, palettes, strict=True):
        for joint, local_index in part.joint_map.items():
            np.testing.assert_array_equal(palette[local_index], pose[joint])
