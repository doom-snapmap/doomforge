"""Map indexed surfaces and their skin weights onto DOOM 2016's MD6 palette."""

from binascii import crc_hqx
import struct

import numpy as np

from mounts.sdk.doom2016.model import mesh
from mounts.sdk.doom2016.model.md6_codec import serialize_mesh


def skeleton_crc(skeleton):
    """One target compatibility word for a converted hierarchy and all its clips."""
    return crc_hqx(struct.pack(f">{len(skeleton.parents)}h", *skeleton.parents), 0xffff)


def hierarchy(parents, inverse_bind):
    common = np.zeros((len(parents), len(parents)), dtype=np.intp)
    for joint, parent in enumerate(parents[1:], 1):
        common[joint, :joint] = common[parent, :joint]
        common[:joint, joint] = common[joint, :joint]
        common[joint, joint] = joint
    inverse = np.asarray(inverse_bind).reshape(-1, 3, 4)
    centers = np.linalg.solve(inverse[:, :, :3], -inverse[:, :, 3:])[:, :, 0]
    return parents, centers, common


def _reduce(joints, weights, positions, hierarchy):
    parents, centers, common = hierarchy
    active = np.flatnonzero((weights > 0).sum(1) > 4)
    count = joints.shape[1]
    for start in range(0, len(active), 2048):
        batch = active[start:start + 2048]
        ids = joints[batch]
        w = weights[batch]
        # A rotation moves the vertex in proportion to its distance from that joint.
        path = np.sum((positions[batch, None] - centers) ** 2, axis=2)
        for j, parent in enumerate(parents[1:], 1):
            path[:, j] += path[:, parent]
        rows = np.arange(len(batch))
        length = path[rows[:, None], ids]
        ancestor = common[ids[:, :, None], ids[:, None, :]]
        distance = np.maximum(0, length[:, :, None] + length[:, None, :] - 2 * path[rows[:, None, None], ancestor])
        distance[:, np.arange(count), np.arange(count)] = np.inf
        for _ in range(count - 4):
            live = (w > 0).sum(1) > 4
            if not live.any():
                break
            cost = np.where(w[:, :, None] > 0, w[:, :, None], 1.0) ** 2 * distance
            cost[(w[:, :, None] == 0) | (w[:, None, :] == 0)] = np.inf
            pair = cost.reshape(len(batch), -1).argmin(1)[live]
            remove, keep = np.divmod(pair, count)
            w[rows[live], keep] += w[rows[live], remove]
            w[rows[live], remove] = 0
        weights[batch] = w


def _merge_duplicate_weights(joints, weights):
    merged = weights.copy()
    for i in range(1, joints.shape[1]):
        for j in range(i):
            same = joints[:, j] == joints[:, i]
            merged[same, j] += merged[same, i]
            merged[same, i] = 0
    return merged


def reduced_skin_vertices(draws):
    """Count indexed vertices that need more distinct skin drivers than MD6 can store."""
    by_surface = {}
    for draw in draws:
        if draw.joints.shape[1] <= 4:
            continue
        used = np.unique(draw.indices)
        merged = _merge_duplicate_weights(draw.joints[used], draw.weights[used])
        count = int(np.count_nonzero((merged > 0).sum(axis=1) > 4))
        if count:
            by_surface[draw.name] = by_surface.get(draw.name, 0) + count
    return by_surface


def target_influences(joints, weights, positions, hierarchy):
    """Merge source influences on nearby bone branches and pack the four target slots."""
    if joints.ndim != 2 or joints.shape != weights.shape or not joints.shape[1]:
        raise ValueError("expected a joint index for each source weight")
    if np.any(weights < -1e-7) or not np.isfinite(weights).all() or not np.allclose(weights.sum(1), 1):
        raise ValueError("invalid source skin weights")
    if np.any(joints > 255):
        raise ValueError("joint outside the 2016 mesh palette")
    merged = _merge_duplicate_weights(joints, weights)
    _reduce(joints, merged, positions, hierarchy)
    order = np.argsort(-merged, axis=1, kind="stable")[:, :4]
    selected = np.take_along_axis(merged, order, axis=1)
    ids = np.take_along_axis(joints, order, axis=1)
    selected /= selected.sum(1)[:, None]
    if ids.shape[1] < 4:
        missing = 4 - ids.shape[1]
        ids = np.concatenate((ids, np.repeat(ids[:, :1], missing, axis=1)), axis=1)
        selected = np.pad(selected, ((0, 0), (0, missing)))
    # The shader's 255.1 unpack gives a signed tangent a small second weight even on a rigid vertex.
    rigid = selected[:, 1] == 0
    ids[rigid] = ids[rigid, :1]
    w1, w2, w3 = np.rint(selected[:, 1:] * (254, 45, 60)).astype(np.uint8).T
    return ids.astype(np.uint8), w1, (w2 << 4) | w3


def build_mesh(surfaces, parents, inverse_bind, materials, skeleton_name, *, unit_scale):
    """Return a cooked MD6 mesh. Positions and inverse binds must use the same source unit."""
    if not surfaces:
        raise ValueError("a skinned model needs at least one draw surface")
    if len(parents) > 256:
        raise ValueError("the 2016 mesh writer cannot address this skeleton with its byte joint remap")
    rows = []
    material_of = {}
    tree = hierarchy(parents, inverse_bind)
    for draw in surfaces:
        if draw.joints.max() >= len(parents):
            raise ValueError(f"skin joint outside skeleton in {draw.name}")
        ids, tangent_w, normal_w = target_influences(draw.joints, draw.weights, draw.positions, tree)
        # Native draws start on a 16-joint boundary and request exactly their local palette extent.
        first = int(ids.min()) & ~15
        count = int(ids.max()) - first + 1
        ids -= first
        target_material = materials[draw.material]
        material_of[draw.name] = target_material.encode("utf-8")
        verts = zip(draw.positions * unit_scale, draw.uvs, draw.normals, draw.tangents,
                    tangent_w | draw.tangent_sign, (row.tobytes() for row in ids), normal_w, strict=True)
        rows.append({"name": draw.name, "verts": verts, "idx": draw.indices, "target_joint_window": (first, count)})
    result, _ = mesh.build_2016(rows, skeleton_name.encode("utf-8"), b"", real_bindings=True,
                                num_skl_joints=len(parents), material_of=material_of)
    return serialize_mesh(result)
