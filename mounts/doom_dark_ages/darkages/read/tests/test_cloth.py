"""Verify the complete mounted Elemental cloth rig against both cooked scales and its independent skeleton."""
import numpy as np
import pytest

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages.extract import model_binding
from mounts.doom_dark_ages.darkages.read.cloth import bind_frames, read_resource
from mounts.doom_dark_ages.darkages.read.mesh import load_rigged_lod0
from mounts.doom_dark_ages.darkages.source import SOURCE


@pytest.mark.mounted
def test_elemental_cloth_operators_and_rest_skeleton():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog:
        definition, mesh = model_binding(catalog, "characters/painelemental/base/painelemental")
        skeleton, _ = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
        source = unquote(parse(definition.decode()).scalar("edit", "havokClothResource"))
        assert source
        for suffix, scale in (("", 1.), ("$explicitscale=8.333333e-01,8.333333e-01,8.333333e-01", 5/6)):
            container = read_resource(catalog.body(catalog.find("havokcloth", source + suffix)))
            assert not container["collidables"]
            cloth, = container["clothDatas"]
            state, = cloth["clothStateDatas"]
            assert state["operators"] == list(range(12))
            assert state["usedSimCloths"] == [0, 1, 2]
            assert cloth["transformSetDefinitions"][0]["numTransforms"] == len(skeleton.parents) == 428
            shapes = [(42, 6, 60, range(166, 208)), (107, 17, 120, range(208, 252)), (48, 6, 60, range(8, 46))]
            for i, (sim, (count, fixed, triangles, expected_bones)) in enumerate(zip(cloth["simClothDatas"], shapes, strict=True)):
                skin, move, solve, deform = cloth["operators"][4*i:4*i+4]
                assert [op["$type"] for op in (skin, move, solve, deform)] == [
                    "hclObjectSpaceSkinPNOperator", "hclMoveParticlesOperator", "hclSimulateOperator",
                    "hclSimpleMeshBoneDeformOperator"]
                assert move["simClothIndex"] == solve["simClothIndex"] == i
                assert move["refBufferIdx"] == skin["outputBufferIndex"]
                assert cloth["bufferDefinitions"][deform["inputBufferIdx"]]["subType"] == i
                assert set(sim["fixedParticles"]) == {p["particleIndex"] for p in move["vertexParticlePairs"]}
                assert len(sim["fixedParticles"]) == fixed
                particles = sim["particleDatas"]
                assert len(particles) == count and len(sim["triangleIndices"]) == 3*triangles
                assert set(sim["fixedParticles"]) == {j for j, p in enumerate(particles) if p["invMass"] == 0}
                assert sum(p["mass"] for p in particles) == pytest.approx(sim["totalMass"], rel=2e-6)
                for particle in particles:
                    assert particle["mass"] * particle["invMass"] == pytest.approx(float(particle["mass"] != 0))
                    assert particle["radius"] == 0 and particle["friction"] == .5
                assert not sim["perInstanceCollidables"] and not sim["landscapeCollisionEnabled"]
                assert set(sim["staticCollisionMasks"]) == {0} and sim["maxCollisionPairs"] == 0
                assert not sim["pinchDetectionEnabled"] and not sim["transferMotionEnabled"]
                stages = sim["staticConstraintSets"]
                config, = solve["simulateOpConfigs"]
                order = config["constraintExecution"]
                assert sorted(order) == [-1, *range(len(stages))]
                assert config["subSteps"] == config["numberOfSolveIterations"] == 1
                assert [stages[j]["$type"] for j in order[:-1]] == [
                    "hclLocalRangeConstraintSet", "hclCompressibleLinkConstraintSetMx" if i == 2 else "hclStandardLinkConstraintSetMx",
                    *(["hclBendStiffnessConstraintSetMx"] if i else []), "hclStretchLinkConstraintSetMx",
                    *(["hclVolumeConstraintMx"] if i else [])]
                constraints = stages[order[0]]
                ranges = constraints["localConstraints"] or constraints["localStiffnessConstraints"]
                assert {r["particleIndex"] for r in ranges} == set(range(count)) - set(sim["fixedParticles"])
                rest, = sim["simClothPoses"]
                positions = np.asarray(rest["positions"])[:, :3]
                for stage in stages:
                    for batch in stage.get("batches", []):
                        if "restLengths" in batch:
                            a, b = positions[batch["particlesA"]], positions[batch["particlesB"]]
                            distance = np.linalg.norm(a - b, axis=1)
                            np.testing.assert_allclose(batch.get("compressionLengths", batch["restLengths"]),
                                                       distance, rtol=8e-6)
                            if "compressionLengths" in batch:
                                np.testing.assert_allclose(batch["restLengths"], 2*distance, rtol=8e-6)
                        for key in ("particlesA", "particlesB", "particlesC", "particlesD"):
                            if key in batch:
                                assert max(batch[key]) < count
                    for name in ("frameBatchDatas", "applyBatchDatas"):
                        for batch in stage.get(name, []):
                            assert len(batch["frameVector"]) == len(batch["particleIndex"]) == 4
                            assert max(batch["particleIndex"]) < count
                frames = bind_frames(cloth, deform, rest)
                assert set(frames) == set(expected_bones)
                for bone, mat in frames.items():
                    inverse = np.asarray(skeleton.inverse_bind[bone]).reshape(3, 4)
                    world = np.linalg.inv(np.vstack([inverse, [0, 0, 0, 1]]))
                    world[:3, 3] *= scale
                    np.testing.assert_allclose(mat, world, atol=1e-5, rtol=0)


def test_invalid_cloth_resources_are_rejected():
    with pytest.raises(ValueError, match="length"):
        read_resource(bytes(28))
    data = bytearray(28)
    data[:4] = (24).to_bytes(4, "little")
    data[8:12] = b"TAG0"
    with pytest.raises(ValueError, match="revision"):
        read_resource(data)
