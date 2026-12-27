"""Convert T4 XModel surfaces and bind poses into DOOM 2016 MD6 assets."""
from binascii import crc_hqx
from dataclasses import dataclass
import json
from pathlib import Path
import struct

import numpy as np

from mounts.cod_waw.codwaw.read.xmodel import read_xmodel
from mounts.sdk.doom2016.model import mesh, skeleton_edit
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.doom2016.model.md6_codec import serialize_mesh

UNITS_PER_INCH = 0.0254 * UNITS_PER_METRE


def load_model(dump, name, lod=0):
    """Resolve the exported LOD through its XModel descriptor."""
    root = Path(dump).resolve()
    if not name or "/" in name or "\\" in name or ":" in name:
        raise ValueError(f"invalid XModel asset name: {name!r}")
    descriptor = json.loads((root / "xmodel" / (name + ".json")).read_text(encoding="utf-8"))
    if descriptor.get("_game") != "t4" or descriptor.get("_type") != "xmodel":
        raise ValueError(f"{name} is not a T4 XModel")
    path = (root / descriptor["lods"][lod]["file"]).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() != ".xmodel_export":
        raise ValueError(f"{name} must have an XMODEL_EXPORT LOD inside the dump")
    return read_xmodel(path.read_text(encoding="utf-8"))


def _quaternion(m):
    # Symmetric quaternion eigenproblem. The principal eigenvector is xyzw.
    xx, xy, xz, yx, yy, yz, zx, zy, zz = m.flat
    k = [[xx-yy-zz, xy+yx, xz+zx, zy-yz],
         [xy+yx, yy-xx-zz, yz+zy, xz-zx],
         [xz+zx, yz+zy, zz-xx-yy, yx-xy],
         [zy-yz, xz-zx, yx-xy, xx+yy+zz]]
    return np.linalg.eigh(k)[1][:, -1]


def _normalize(rows):
    return rows / np.maximum(np.linalg.norm(rows, axis=1, keepdims=True), 1e-12)


def _tangents(positions, uv, normal, faces):
    """Recover a UV tangent basis per split corner, accumulating adjacent faces."""
    p = positions[faces]
    st = uv[faces]
    e1, e2 = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    d1, d2 = st[:, 1] - st[:, 0], st[:, 2] - st[:, 0]
    det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    inv = np.divide(1., det, where=abs(det) > 1e-12, out=np.zeros_like(det))[:, None]
    s = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) * inv
    t = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) * inv
    ts, bs = np.zeros_like(normal), np.zeros_like(normal)
    for k in range(3):
        np.add.at(ts, faces[:, k], s)
        np.add.at(bs, faces[:, k], t)
    ts -= normal * (ts * normal).sum(axis=1, keepdims=True)
    degenerate = np.linalg.norm(ts, axis=1) < 1e-8
    n = normal[degenerate]
    ts[degenerate] = np.cross(n, np.eye(3)[abs(n).argmin(axis=1)])
    ts = _normalize(ts)
    return ts, ((np.cross(normal, ts) * bs).sum(axis=1) >= 0).astype(np.uint8) * 128


def _skin(influences, base):
    weighted = sorted(((w, j + base) for j, w in influences if w > 0), reverse=True)
    if not weighted or len(weighted) > 4:
        raise ValueError("target skin needs one to four influences per vertex")
    weights, joints = map(list, zip(*weighted))
    joints.extend([joints[0]] * (4 - len(joints)))
    weights.extend([0.] * (4 - len(weights)))
    return joints, round(weights[1] * 254), (round(weights[2] * 45) << 4) | round(weights[3] * 60)


@dataclass(frozen=True)
class ModelAssets:
    mesh: bytes
    skeleton: bytes
    source_materials: tuple


# Interpolate both the IK targets and their weapon-space references under
# tag_view. Blending the separate shoulder and elbow locals describes an arc.
VIEW_ANCHORS = ("tag_weapon", "j_wrist_le", "j_wrist_ri")


def convert_model(model, skeleton_path, materials, *, hands=None, attach="tag_weapon", knife=None):
    """Cook one world model, or a first-person gun attached to the source hands.

    All component geometry and inverse binds inhabit the same model-space
    rest pose, so moving the attachment joint also moves the gun geometry.
    """
    parts = [(model, np.eye(4), -1)]
    if hands is not None:
        parent = hands.names.index(attach)
        parts = [(hands, np.eye(4), -1), (model, hands.bind[parent], parent)]
        if knife is not None:
            parent = hands.names.index("tag_knife_attach")
            parts.append((knife, hands.bind[parent], parent))

    names, parents, world_bind, surfaces, material_of = [], [], [], [], {}
    for part_index, (source, attachment, attach_parent) in enumerate(parts):
        base = len(names)
        names.extend(source.names)
        parents.extend(
            (attach_parent if attach_parent >= 0 else (-1 if base + i == 0 else 0)) if p < 0 else base + p
            for i, p in enumerate(source.parents)
        )
        transforms = attachment @ source.bind
        transforms[:, :3, 3] *= UNITS_PER_INCH
        world_bind.extend(transforms)
        if source is hands:
            for joint in VIEW_ANCHORS:
                if joint in names and names.index(joint):
                    parents[names.index(joint)] = 0
            continue  # Retain the attachment hierarchy, never its player surfaces.
        skin = [_skin(weights, base) for weights in source.weights]
        for surface in source.surfaces:
            name = f"part{part_index}_{surface.name}"
            material_of[name] = materials[surface.material].encode("utf-8")
            v = [corner[0] for corner in surface.vertices]
            pos = (source.positions[v] @ attachment[:3,:3].T + attachment[:3,3]) * UNITS_PER_INCH
            normal = _normalize(np.array([corner[1] for corner in surface.vertices]) @ attachment[:3,:3].T)
            uv = np.array([corner[2] for corner in surface.vertices])
            tangents, signs = _tangents(pos, uv, normal, surface.triangles)
            low = min(min(skin[i][0]) for i in v) & ~15
            high = max(max(skin[i][0]) for i in v)
            vertices = []
            for j, i in enumerate(v):
                joints, w1, w23 = skin[i]
                vertices.append((pos[j], uv[j], normal[j], tangents[j], int(signs[j]) | w1,
                                 bytes(n - low for n in joints), w23))
            surfaces.append(dict(name=name, verts=vertices, idx=surface.triangles.flatten(),
                                 target_joint_window=(low, high - low + 1)))

    if knife is not None and "melee_impact" not in names:
        # The source blade carries a contact/FX joint. An identity child gives
        # the DOOM hand trace its native joint name and follows the blade pose.
        parent = names.index("tag_knife_fx") if "tag_knife_fx" in knife.names else names.index(knife.names[0])
        names.append("melee_impact")
        parents.append(parent)
        world_bind.append(world_bind[parent].copy())
    if len(set(names)) != len(names) or len(names) > 248:
        raise ValueError("combined skeleton must have unique names and fit the MD6 joint remap")
    world = np.array(world_bind)
    inverse = np.linalg.inv(world)
    local = np.array([inverse[parent] @ m if parent >= 0 else m for m, parent in zip(world, parents)])
    scales = np.linalg.norm(local[:, :3, :3], axis=1)
    rotations = [_quaternion(m / scale) for m, scale in zip(local[:, :3,:3], scales)]
    check = crc_hqx(struct.pack(f">{len(parents)}h", *parents), 0xffff)
    skel = skeleton_edit.build(names, parents, rotations, scales, local[:, :3, 3],
                               inverse[:, :3, :].reshape(-1,12), check)
    result, _ = mesh.build_2016(surfaces, skeleton_path.encode("utf-8"), b"", real_bindings=True,
                                num_skl_joints=len(names), material_of=material_of)
    return ModelAssets(serialize_mesh(result), skel,
                       tuple(sorted({s.material for source, _, _ in parts if source is not hands for s in source.surfaces})))
