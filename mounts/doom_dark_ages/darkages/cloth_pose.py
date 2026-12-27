"""Skin cloth inputs and reconstruct multipart rig poses in Dark Ages model space."""

from dataclasses import dataclass

import numpy as np

from .read.cloth import bone_outputs


def _packed_vectors(vectors):
    packed = np.asarray([row["values"] for row in vectors], dtype=np.int32)
    exponent = (packed[:, 3].astype("<u4") << 16).view("<f4")
    return packed[:, :3] * (exponent * 65536.0)[:, None]


def _matrices(values):
    return np.asarray(values, dtype=float).reshape(-1, 4, 4).transpose(0, 2, 1)


def _indices(values, limit):
    indices = np.asarray(values, dtype=np.intp)
    if np.any(indices < 0) or np.any(indices >= limit):
        raise ValueError("Cloth index outside its declared buffer")
    return indices


@dataclass(frozen=True)
class ReferenceSkin:
    joints: np.ndarray
    offsets: np.ndarray
    positions: np.ndarray
    normals: np.ndarray
    indices: np.ndarray
    weights: np.ndarray

    @classmethod
    def read(cls, op, vertex_count, joint_count):
        deform = op["objectSpaceDeformer"]
        if (deform["partialWrite"] or deform["startVertexIndex"] != 0
                or deform["endVertexIndex"] != vertex_count - 1 or op["localUnpackedPNs"]):
            raise ValueError("Expected a complete packed cloth skin")
        joints = _indices(op["transformSubset"], joint_count)
        offsets = _matrices(op["boneFromSkinMeshTransforms"])
        if len(offsets) != len(joints):
            raise ValueError("Cloth skin palette and inverse bind counts differ")
        positions, normals = np.empty((2, vertex_count, 3))
        indices = np.zeros((vertex_count, 4), dtype=np.intp)
        weights = np.zeros((vertex_count, 4))
        visited = np.zeros(vertex_count, dtype=bool)
        names = ("fourBlendEntries", "threeBlendEntries", "twoBlendEntries", "oneBlendEntries")
        used = [0] * len(names)
        for control, pn in zip(deform["controlBytes"], op["localPNs"], strict=True):
            if not 0 <= control < len(names):
                raise ValueError(f"Unsupported cloth skin control byte {control}")
            count = 4 - control
            block = deform[names[control]][used[control]]
            used[control] += 1
            vertices = _indices(block["vertexIndices"], vertex_count)
            local = _indices(block["boneIndices"], len(joints)).reshape(16, count)
            blend = (np.ones((16, 1)) if count == 1 else
                     np.asarray(block["boneWeights"], dtype=float).reshape(16, count) / 255.0)
            if len(vertices) != 16 or not np.allclose(blend.sum(axis=1), 1):
                raise ValueError("Malformed cloth skin blend block")
            positions[vertices] = _packed_vectors(pn["localPosition"])
            normals[vertices] = _packed_vectors(pn["localNormal"])
            indices[vertices] = 0
            weights[vertices] = 0
            indices[vertices, :count] = local
            weights[vertices, :count] = blend
            visited[vertices] = True
        if not np.all(visited) or any(n != len(deform[key]) for n, key in zip(used, names)):
            raise ValueError("Cloth skin blend blocks do not cover their output")
        return cls(joints, offsets, positions, normals, indices, weights)

    def evaluate(self, pose):
        transforms = (np.asarray(pose)[self.joints] @ self.offsets)[self.indices]
        linear = transforms[:, :, :3, :3]
        points = (linear @ self.positions[:, None, :, None])[..., 0] + transforms[:, :, :3, 3]
        directions = (linear @ self.normals[:, None, :, None])[..., 0]
        return (points * self.weights[:, :, None]).sum(1), (directions * self.weights[:, :, None]).sum(1)


@dataclass(frozen=True)
class ClothNetwork:
    reference: ReferenceSkin
    simulation: dict
    configurations: list
    pin_particles: np.ndarray
    pin_vertices: np.ndarray
    output_joints: np.ndarray
    triangles: np.ndarray
    local_frames: np.ndarray
    axis: int

    def pin(self, particles, reference_positions):
        """Move the authored fixed particles in the caller's simulation buffer."""
        particles[self.pin_particles] = reference_positions[self.pin_vertices]

    def write_pose(self, pose, particles):
        """Write the simulated triangles' orthonormal joint matrices into the shared actor pose."""
        points = np.asarray(particles)
        if points.shape != (len(self.simulation["particleDatas"]), 3):
            raise ValueError("Cloth particle positions must match the simulation mesh")
        vertices = points[self.triangles]
        center = vertices.mean(axis=1)
        a, b = vertices[:, 0] - center, vertices[:, 1] - center
        bases = np.tile(np.eye(4), (len(center), 1, 1))
        bases[:, :3] = np.stack((a, b, np.cross(a, b), center), axis=2)
        frames = bases @ self.local_frames
        axis = self.axis
        first = frames[:, :3, axis].copy()
        second = np.cross(frames[:, :3, (axis + 2) % 3], first)
        third = np.cross(first, second)
        for offset, direction in enumerate((first, second, third)):
            length = np.linalg.norm(direction, axis=1, keepdims=True)
            frames[:, :3, (axis + offset) % 3] = np.divide(
                direction, length, out=np.zeros_like(direction), where=length != 0)
        pose[self.output_joints] = frames


def compile_networks(cloth, state):
    """Compile the source state's skin, fixed-particle, simulation and joint-output bindings."""
    selected, = [entry for entry in cloth["clothStateDatas"] if entry["name"] == state]
    ops = [cloth["operators"][i] for i in selected["operators"]]
    result = []
    for skin, move, simulate, deform in zip(*[iter(ops)] * 4, strict=True):
        expected = ("hclObjectSpaceSkinPNOperator", "hclMoveParticlesOperator",
                    "hclSimulateOperator", "hclSimpleMeshBoneDeformOperator")
        if tuple(op["$type"] for op in (skin, move, simulate, deform)) != expected:
            raise ValueError("Unsupported cloth operator chain")
        buffer = cloth["bufferDefinitions"][deform["inputBufferIdx"]]
        if (buffer["subType"] != simulate["simClothIndex"] or buffer["subType"] != move["simClothIndex"]
                or move["refBufferIdx"] != skin["outputBufferIndex"]
                or skin["transformSetIndex"] != deform["outputTransformSetIdx"]):
            raise ValueError("Cloth operators reference different buffers or rigs")
        if deform["boneAxis"] not in (0, 2):
            raise ValueError(f"Unsupported cloth bone alignment axis {deform['boneAxis']}")
        rig = cloth["transformSetDefinitions"][skin["transformSetIndex"]]
        refs = cloth["bufferDefinitions"][skin["outputBufferIndex"]]["numVertices"]
        sim = cloth["simClothDatas"][buffer["subType"]]
        pairs = move["vertexParticlePairs"]
        pins = _indices([p["particleIndex"] for p in pairs], len(sim["particleDatas"]))
        pin_vertices = _indices([p["vertexIndex"] for p in pairs], refs)
        if sorted(pins) != sorted(sim["fixedParticles"]):
            raise ValueError("Cloth pin map disagrees with the simulation's fixed particles")
        bones, _, triangles, local = zip(*bone_outputs(cloth, deform), strict=True)
        if len(set(bones)) != len(bones):
            raise ValueError("Cloth deformer writes a joint more than once")
        result.append(ClothNetwork(ReferenceSkin.read(skin, refs, rig["numTransforms"]),
                                   sim, simulate["simulateOpConfigs"], pins, pin_vertices, np.array(bones),
                                   np.array(triangles), _matrices(local), deform["boneAxis"]))
    return tuple(result)


def ragdoll_pose(parents, animated_pose, simulated_joints):
    """Keep each animated joint's offset from its nearest simulated ancestor in model space."""
    pose = np.array(animated_pose, dtype=float, copy=True)
    if pose.shape != (len(parents), 4, 4):
        raise ValueError("Expected one model-space matrix per joint")
    if not simulated_joints:
        return pose
    indices = _indices(list(simulated_joints), len(pose))
    delta = np.asarray(list(simulated_joints.values())) @ np.linalg.inv(pose[indices])
    bodies = {joint: index for index, joint in enumerate(indices)}
    owner = np.full(len(pose), -1, dtype=np.intp)
    for joint, parent in enumerate(parents):
        if parent < -1 or parent >= joint:
            raise ValueError("Expected parents before their children in the source rig")
        owner[joint] = bodies.get(joint, owner[parent] if parent >= 0 else -1)
    driven = owner >= 0
    pose[driven] = delta[owner[driven]] @ pose[driven]
    return pose


def part_poses(pose, parts):
    """Gather every render palette from the same final actor-space joint matrices."""
    result = []
    for part in parts:
        order = sorted(part.joint_map, key=part.joint_map.__getitem__)
        if [part.joint_map[j] for j in order] != list(range(len(order))):
            raise ValueError("Render part has a discontinuous joint palette")
        result.append(np.asarray(pose)[_indices(order, len(pose))])
    return tuple(result)
