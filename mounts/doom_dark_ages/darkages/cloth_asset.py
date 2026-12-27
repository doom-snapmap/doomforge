"""Cook a packed Dark Ages cloth state for the native shared-pose solver."""

import struct

import numpy as np

from .cloth_pose import compile_networks


def _constraints(stage):
    names = {"particlesA": "particleA", "particlesB": "particleB", "particlesC": "particleC",
             "particlesD": "particleD", "restLengths": "restLength", "compressionLengths": "compressionLength",
             "stiffnesses": "stiffness", "stiffnessesA": "stiffnessA", "stiffnessesB": "stiffnessB",
             "bendStiffnesses": "bendStiffness", "restCurvatures": "restCurvature"}
    for letter in "ABCD":
        names["weights" + letter] = "weight" + letter
        names["invMasses" + letter] = "invMass" + letter
    for batch in stage["batches"]:
        columns = {names[k]: v for k, v in batch.items() if k != "$type"}
        rows = [dict(zip(columns, row, strict=True)) for row in zip(*columns.values(), strict=True)]
        # Simultaneous SIMD lanes can share fixed particles but must have independent writes.
        touched, written = set(), set()
        for row in rows:
            reads = {row["particle" + k] for k in "ABCD" if "particle" + k in row}
            if "invMassA" in row:
                writes = {row["particle" + k] for k in "ABCD" if row["invMass" + k] * row["weight" + k]}
            elif "stiffnessA" in row:
                writes = {row["particle" + k] for k in "AB" if row["stiffness" + k]}
            else:
                writes = {row["particleB"]} if row["stiffness"] else set()
            if reads & written or writes & touched:
                raise ValueError("Cloth SIMD batch has interacting lanes")
            touched.update(reads)
            written.update(writes)
        yield from rows
    yield from stage["singles"]


def _stage(stage):
    data = bytearray()
    def put(fmt, *values):
        data.extend(struct.pack("<" + fmt, *values))

    kind = stage["$type"]
    if kind in ("hclStandardLinkConstraintSetMx", "hclStretchLinkConstraintSetMx", "hclCompressibleLinkConstraintSetMx"):
        rows = list(_constraints(stage))
        put("3I", 1, len(rows), 0)
        for row in rows:
            rest = row["restLength"]
            if "stiffness" in row:
                low, a, b = 0., 0., -row["stiffness"]
            else:
                low, a, b = row.get("compressionLength", rest), row["stiffnessA"], row["stiffnessB"]
            put("2I4f", row["particleA"], row["particleB"], low, rest, a, b)
    elif kind == "hclLocalRangeConstraintSet":
        if stage["shapeType"] != 0 or stage["localCapsuleConstraints"] or stage["localCapsuleStiffnessConstraints"]:
            raise ValueError("Unsupported cloth range shape")
        rows = stage["localConstraints"] or stage["localStiffnessConstraints"]
        put("3I", 2, len(rows), int(stage["applyNormalComponent"]))
        for row in rows:
            put("2I4f", row["particleIndex"], row["referenceVertex"], row["shapeRadius"],
                row["minNormalDistance"], row["maxNormalDistance"], stage["stiffness"] * row.get("stiffness", 1))
    elif kind == "hclBendStiffnessConstraintSetMx":
        if not stage["useRestPoseConfig"]:
            raise ValueError("Unsupported cloth bend configuration")
        rows = list(_constraints(stage))
        put("3I", 3, len(rows), 0)
        for row in rows:
            put("4I11f", *(row[prefix + k] for prefix in ("particle", "weight", "invMass") for k in "ABCD"),
                row["restCurvature"], row["bendStiffness"], stage["maxRestPoseHeightSq"] if stage["clampBendStiffness"] else -1.)
    elif kind == "hclVolumeConstraintMx":
        frames, apply = stage["frameBatchDatas"], stage["applyBatchDatas"]
        put("3I", 4, 4 * len(frames), 4 * len(apply))
        for batches, field in ((frames, "weight"), (apply, "stiffness")):
            for batch in batches:
                for i, vector, weight in zip(batch["particleIndex"], batch["frameVector"], batch[field], strict=True):
                    put("I4f", i, *vector[:3], weight)
    else:
        raise ValueError(f"Unsupported cloth constraint {kind}")
    return data


def cook(cloth, state, *, actor_palette=None):
    networks = compile_networks(cloth, state)
    if len(cloth["transformSetDefinitions"]) != 1:
        raise ValueError("Native cloth requires one shared actor rig")
    local_count = cloth["transformSetDefinitions"][0]["numTransforms"]
    size, joints = actor_palette if actor_palette is not None else (local_count, range(local_count))
    bound = [j for j in joints if j is not None]
    if (len(joints) != local_count or len(set(bound)) != len(bound) or
            any(j < 0 or j >= size for j in bound)):
        raise ValueError("Invalid cloth-to-actor joint palette")
    data = bytearray(struct.pack("<4s3I", b"DFCL", 2, size, len(networks)))
    for net in networks:
        sim = net.simulation
        config, = net.configurations
        if config["subSteps"] != 1 or config["numberOfSolveIterations"] != 1:
            raise ValueError("Cloth runtime requires a single authored substep and solve iteration")
        if (sim["perInstanceCollidables"] or any(sim["staticCollisionMasks"]) or sim["landscapeCollisionEnabled"]
                or sim["transferMotionEnabled"] or sim["pinchDetectionEnabled"] or sim["actions"]):
            raise ValueError("Cloth network requires additional source simulation operators")
        schedule = config["constraintExecution"]
        if any(not -1 <= i < len(sim["staticConstraintSets"]) for i in schedule):
            raise ValueError("Cloth schedule references an unknown stage")
        stages = [sim["staticConstraintSets"][i] for i in schedule if i >= 0]
        rest, = sim["simClothPoses"]
        info = sim["simulationInfo"]
        ref = net.reference
        aero = sim["aerodynamicsData"]
        indices = sim["triangleIndices"]
        count = len(sim["particleDatas"])
        if len(indices) % 3 or len(sim["triangleFlips"]) != (len(indices)//3 + 7)//8:
            raise ValueError("Cloth triangle winding data is incomplete")
        if not sim["doNormals"] or aero["numParticles"] != count:
            raise ValueError("Cloth wind requires the simulation mesh and its particle factors")
        def factors(kind):
            if aero["useConstant" + kind + "Factor"]:
                return [aero["constantParticle" + kind + "Factor"]] * count
            return aero["perParticle" + kind + "Factor"]
        data.extend(struct.pack("<7I5f", count, len(ref.positions), len(net.output_joints),
                                len(net.pin_particles), len(stages), net.axis, len(indices)//3,
                                *info["gravity"][:3], info["globalDampingPerSecond"], aero["surfaceDensity"]))
        for point, particle, drag, lift in zip(rest["positions"], sim["particleDatas"], factors("Drag"), factors("Lift"), strict=True):
            data.extend(struct.pack("<7f", *point[:3], particle["mass"], particle["invMass"], drag, lift))
        for face in range(len(indices)//3):
            a, b, c = indices[3*face:3*face+3]
            if sim["triangleFlips"][face//8] & (0x80 >> (face%8)):
                b, c = c, b
            data.extend(struct.pack("<3I", a, b, c))
        for p, n, indices, weights in zip(ref.positions, ref.normals, ref.indices, ref.weights, strict=True):
            for index, weight in zip(indices, weights, strict=True):
                bind = ref.offsets[index]
                local = ref.joints[index]
                joint = joints[local]
                if joint is None and weight != 0:
                    raise ValueError(f"Cloth input transform {local} has no matching actor bind frame")
                data.extend(struct.pack("<I7f", joint if joint is not None else 0, weight, *(bind[:3, :3] @ p + bind[:3, 3]),
                                        *(bind[:3, :3] @ n)))
        for particle, vertex in zip(net.pin_particles, net.pin_vertices, strict=True):
            data.extend(struct.pack("<2I", particle, vertex))
        for bone, triangle, matrix in zip(net.output_joints, net.triangles, net.local_frames, strict=True):
            if joints[bone] is None:
                raise ValueError(f"Cloth output transform {bone} has no matching actor bind frame")
            if not np.allclose(matrix[3], (0, 0, 0, 1), rtol=0, atol=1e-6):
                raise ValueError("Cloth expects an affine triangle-to-bone offset")
            data.extend(struct.pack("<4I13f", joints[bone], *triangle, *matrix[:3].flat, matrix[3, 3]))
        for stage in stages:
            data.extend(_stage(stage))
    return bytes(data)
