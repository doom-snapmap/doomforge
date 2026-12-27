"""Doom 3 weapon rigs in SnapMap's camera and weapon attachment spaces.

The MD5 conventions are read in the id-Software/DOOM-3 GPL source. All 23 base
weapon rigs use a stationary, unweighted origin in their clips. The engine adds
the modelDef offset at this origin (neo/game/anim/Anim_Blend.cpp, CreateFrame).
Bake it into the first generation of driven joints so that consuming root motion
on the target leaves the placement intact.
"""

from dataclasses import dataclass, replace
from itertools import combinations
import math

import numpy as np

from mounts.doom3.doom3.md5_read import Mesh, Motion, read_anim, read_mesh
from mounts.sdk.doom2016.anim.player_clip import SkeletonProfile, build_player_clip
from mounts.sdk.doom2016.model import bmodel, skeleton_edit, skin
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.model.rig2016 import qmul
from mounts.sdk.doom2016.units import UNITS_PER_METRE
from mounts.sdk.doom2016.model.md6_codec import pack_vertex, serialize_mesh


# DOOM_TO_METERS, neo/sound/sound.h. Both rigs face +X, left +Y, up +Z.
SCALE = 0.0254 * UNITS_PER_METRE


def _model_pose(parents, rotations, positions):
    r, t = rotations.copy(), positions.copy()
    for i, p in enumerate(parents[1:], 1):
        t[i] = quat_matrix(r[p]) @ t[i] + t[p]
        r[i] = qmul(r[p], r[i])
    return r, t


def _local_pose(model):
    r, t = model.rotations.copy(), model.positions.copy()
    for i, p in enumerate(model.parents[1:], 1):
        inv = model.rotations[p] * (-1, -1, -1, 1)
        t[i] = quat_matrix(inv) @ (model.positions[i] - model.positions[p])
        r[i] = qmul(inv, model.rotations[i])
    return r, t


def world_mount(player_anim_text: str, joint_attach: str):
    """Infer a grip from the source player's aim pose or idle when aim is absent.

    idWeapon::InitWorldModel binds at joint_attach. MD5 weapon axes differ even
    between the two long guns. Keep that joint's rotation and displacement from
    the palm of the source player, using the target's weapon joint as grip.
    """
    a = read_anim(player_anim_text)
    r, t = _model_pose(a.parents, a.rotations[0], a.positions[0])
    names = [s.lower() for s in a.joints]
    joint = names.index(joint_attach.lower())
    palm = (t[names.index("rhand1")] + t[names.index("rfings1")]) / 2
    return r[joint], t[joint] - palm


def _placed(model, motion, offset, mount):
    if model.joints != motion.joints or model.parents != motion.parents:
        raise ValueError("MD5 animation and mesh use different joint hierarchies")
    if np.any(motion.positions[:, 0]) or not np.allclose(motion.rotations[:, 0], motion.rotations[0, 0]):
        raise ValueError("A weapon animation must have a stationary origin")
    motion = replace(
        motion,
        rotations=motion.rotations.copy(),
        positions=motion.positions.copy(),
        bounds=motion.bounds.astype(float, copy=True),
    )
    roots = np.flatnonzero(np.array(model.parents) == 0)
    # Some Maya exports keep a fixed axis conversion on the unweighted root.
    # Bake it into its children before the host consumes the root motion.
    q = motion.rotations[0, 0].copy()
    if np.any(q[:3]):
        motion.positions[:, roots] = motion.positions[:, roots] @ quat_matrix(q).T
        for i in roots:
            motion.rotations[:, i] = [qmul(q, r) for r in motion.rotations[:, i]]
        motion.rotations[:, 0] = (0, 0, 0, 1)
    motion.positions[:, roots] += offset
    motion.bounds += offset
    if mount is not None:
        q, pos = mount
        mat = quat_matrix(q)
        motion.positions[:, roots] = motion.positions[:, roots] @ mat.T + pos
        for i in roots:
            motion.rotations[:, i] = [qmul(q, r) for r in motion.rotations[:, i]]
        center = motion.bounds.mean(axis=1) @ mat.T + pos
        radius = np.diff(motion.bounds, axis=1)[:, 0] @ abs(mat.T) / 2
        motion.bounds = np.stack((center - radius, center + radius), axis=1)
    return motion


def _unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def _basis(xyz, uv, faces):
    """Clockwise triangles and normalized per-face tangents (Simd_Generic.cpp).

    As in R_DuplicateMirroredVertexes, opposing UV orientations need distinct
    tangent frames. Smooth the normal alone across coincident seam vertices.
    """
    a, b, c = faces.T
    ab, ac = xyz[b] - xyz[a], xyz[c] - xyz[a]
    s, t = uv[b] - uv[a], uv[c] - uv[a]
    flip = s[:, 0] * t[:, 1] < s[:, 1] * t[:, 0]
    sign = np.where(flip, -1., 1.)[:, None]
    face_normal = _unit(np.cross(ac, ab))
    face_s = _unit(ab * t[:, 1:] - ac * s[:, 1:]) * sign
    face_t = _unit(ac * s[:, :1] - ab * t[:, :1]) * sign

    # Keep source vertex IDs in order, appending only mirrored duplicates.
    negative, positive = np.unique(faces[flip]), np.unique(faces[~flip])
    duplicates = np.intersect1d(negative, positive)
    source = np.r_[np.arange(len(xyz)), duplicates]
    indices = faces.copy()
    remap = np.arange(len(xyz))
    remap[duplicates] = np.arange(len(duplicates)) + len(xyz)
    indices[flip] = remap[indices[flip]]
    _, shared = np.unique(xyz, axis=0, return_inverse=True)
    normals, tangents, bitangents = np.zeros_like(xyz), np.zeros_like(xyz[source]), np.zeros_like(xyz[source])
    for v, u in zip(faces.T, indices.T, strict=True):
        np.add.at(normals, shared[v], face_normal)
        np.add.at(tangents, u, face_s)
        np.add.at(bitangents, u, face_t)
    normal = _unit(normals[shared[source]])
    # Opposing faces of a double-sided card can cancel at a coincident
    # seam. Recover the corner's own face, and give collapsed idle FX
    # cards a valid basis until their joints unfold them.
    cancelled = np.linalg.norm(normal, axis=1) < 1e-8
    if cancelled.any():
        corner = np.zeros_like(normal)
        for ids in indices.T:
            corner[ids] = face_normal
        normal[cancelled] = corner[cancelled]
        normal[np.linalg.norm(normal, axis=1) < 1e-8] = (0., 0., 1.)
    tangents -= normal * (tangents * normal).sum(axis=1, keepdims=True)
    flat = np.linalg.norm(tangents, axis=1) < 1e-8
    n = normal[flat]
    tangents[flat] = np.cross(n, np.eye(3)[abs(n).argmin(axis=1)])
    tangent = _unit(tangents)
    handed = (np.cross(normal, tangent) * bitangents).sum(axis=1) >= 0
    return source, indices.ravel(), normal, tangent, handed.astype(np.uint8) * 128


@dataclass
class _Draw:
    name: str
    material: str
    positions: np.ndarray
    uvs: np.ndarray
    indices: np.ndarray
    normals: np.ndarray
    tangents: np.ndarray
    tangent_sign: np.ndarray
    joints: np.ndarray
    weights: np.ndarray


def _skin_bind(model, matrices, translations):
    """Recover the common rest pose implicit in the MD5 weight offsets.

    Unlike the target, MD5 stores one local point per influence. The exported
    joints are a *display* pose. In that pose the points of a shared vertex
    can be several inches apart. Three non-collinear shared points determine
    a rigid alignment between the corresponding joints. Walk those links and
    take only fits consistent with every point to export precision. This is
    inferred from the 12 view rigs, independent of the animation tracks.
    """
    pairs = {}
    for surface in model.surfaces:
        for v in np.flatnonzero((surface.weights > 0).sum(axis=1) > 1):
            for i, j in combinations(np.flatnonzero(surface.weights[v]), 2):
                a, b = surface.joints[v, [i, j]]
                if a > b:
                    a, b, i, j = b, a, j, i
                pairs.setdefault((a, b), []).append(surface.offsets[v, [i, j]])
    links = {}
    for (a, b), points in sorted(pairs.items(), key=lambda item: -len(item[1])):
        if len(points) < 3:
            continue
        x, y = np.stack(points, axis=1)
        cx, cy = x.mean(axis=0), y.mean(axis=0)
        u, values, vt = np.linalg.svd((x - cx).T @ (y - cy))
        if values[1] < 1e-8:
            continue
        # Kabsch rotation mapping the local points of b to the space of a.
        rotation = u @ np.diag([1., 1., np.linalg.det(u @ vt)]) @ vt
        shift = cx - rotation @ cy
        if np.max(np.linalg.norm(x - (y @ rotation.T + shift), axis=1)) <= 1e-4:
            links.setdefault(a, []).append((b, rotation, shift))
            links.setdefault(b, []).append((a, rotation.T, -rotation.T @ shift))
    seen = set()
    for root in sorted(links):
        if root in seen:
            continue
        seen.add(root)
        todo = [root]
        while todo:
            a = todo.pop()
            for b, rotation, shift in links[a]:
                if b not in seen:
                    matrices[b] = matrices[a] @ rotation
                    translations[b] = matrices[a] @ shift + translations[a]
                    seen.add(b)
                    todo.append(b)


def _draws(model, matrices, translations, materials, keep_joints):
    keep = {model.joints.index(name) for name in keep_joints}
    for i, p in enumerate(model.parents):
        if p in keep:
            keep.add(i)
    for i, surface in enumerate(model.surfaces):
        if not materials[surface.material]:
            continue
        joints, weights = surface.joints, surface.weights
        # MD5 stores a different local position per weight. Evaluate every
        # influence before reducing the skinned draw to MD6's four slots.
        points = np.einsum("...ij,...j->...i", matrices[joints], surface.offsets) + translations[joints]
        xyz = np.sum(points * weights[:, :, None], axis=1)
        faces = surface.indices
        if keep:
            dominant = joints[np.arange(len(xyz)), weights.argmax(axis=1)]
            faces = faces[np.isin(dominant[faces], list(keep)).all(axis=1)]
            if not len(faces):
                continue
        src, idx, n, t, sign = _basis(xyz, surface.uvs, faces)
        used, idx = np.unique(idx, return_inverse=True)
        v = src[used]
        yield _Draw(f"surface_{i}", surface.material, xyz[v], surface.uvs[v], idx,
                    n[used], t[used], sign[used], joints[v], weights[v])


def _pickup(draws, materials):
    draws = [d for d in draws if materials[d.material]]
    if not draws:
        raise ValueError("The pickup has no visible surfaces")
    positions = np.concatenate([d.positions for d in draws])
    origin = (positions.max(axis=0) + positions.min(axis=0)) / 2
    surfaces = []
    for d in draws:
        pos = (d.positions - origin) * SCALE
        verts = [pack_vertex(p, uv, n, t, int(sign), b"\xff" * 4)[:32] + bmodel.DEFAULT_VERTEX_TAIL
                 for p, uv, n, t, sign in zip(pos, d.uvs, d.normals, d.tangents, d.tangent_sign, strict=True)]
        surfaces.append(bmodel.DrawSurface(materials[d.material].encode(), verts, d.indices.tolist(),
                                           pos.min(axis=0), pos.max(axis=0)))
    return bmodel.emit_surfaces(bmodel.EDITOR_HEADER, surfaces)


@dataclass
class Cooked:
    mesh: bytes
    skeleton: bytes
    static: bytes | None
    reduced_skin_vertices: dict[str, int]


def cook(model: Mesh, skeleton_path: str, materials: dict, *, view: bool, idle=None,
         pickup_materials=None, offset=(0, 0, 0), mount=None, keep_joints=(), tag_only=False,
         joint_groups=None) -> Cooked:
    """Set the rest pose from the first authored idle frame. None materials omit a draw."""
    if idle is not None:
        idle_mot = idle if isinstance(idle, Motion) else read_anim(idle)
        pose = _placed(model, idle_mot, offset, mount)
        r, t = pose.rotations[0], pose.positions[0]
    else:
        if mount is not None:
            raise ValueError("Mounting a weapon requires the source idle pose")
        r, t = _local_pose(model)
        t[0] += offset
    rotations, translations = _model_pose(model.parents, r, t)
    matrices = np.array([quat_matrix(q) for q in rotations])
    if view:
        _skin_bind(model, matrices, translations)
    inverse = matrices.transpose(0, 2, 1)
    inv = np.concatenate((inverse, -inverse @ translations[:, :, None]), axis=2)
    draws = list(_draws(model, matrices, translations, materials, keep_joints))
    if tag_only and not draws:
        from mounts.sdk.doom2016.model.mesh import build_2016
        empty, _ = build_2016([], skeleton_path.encode(), b"", real_bindings=True, num_skl_joints=len(model.joints))
        empty.bounds_a = empty.bounds_b = bytes(24)
        cooked = serialize_mesh(empty)
    else:
        cooked = skin.build_mesh(draws, model.parents, inv, materials, skeleton_path, unit_scale=SCALE)
    inv[:, :, 3] *= SCALE
    skeleton = skeleton_edit.build(model.joints, model.parents, r, np.ones_like(t), t * SCALE,
                                   inv.reshape(-1, 12), skin.skeleton_crc(model),
                                   joint_groups=joint_groups)
    static = None if view else _pickup(draws, pickup_materials or materials)
    return Cooked(cooked, skeleton, static, skin.reduced_skin_vertices(draws))


def _spin(profile, motion, view, spin, bounds):
    """One turn of JOINTMOD_LOCAL as applied by weapon_chaingun::UpdateBarrel.

    The stock turbine_spin.md6anim in 2016 build 13954591 uses flags 0x043f
    and only the rotating joint's delta. Supplying absolute idle transforms
    here would add the gun's offset to the base animation a second time.
    """
    name, degrees_per_second = spin
    if not math.isfinite(degrees_per_second) or not degrees_per_second:
        raise ValueError("Barrel spin must specify a nonzero angular velocity")
    joint = motion.joints.index(name)
    fps = 60
    count = round(360 * fps / abs(degrees_per_second)) + 1
    if not 4 <= count <= 4096:
        raise ValueError("Cannot sample one turn at the specified rate")
    halves = np.linspace(0., math.copysign(math.pi, degrees_per_second), count)
    rotations = np.zeros((count, 4))
    rotations[:, 3] = np.cos(halves)
    rotations[:, 0 if view else 2] = np.sin(halves)
    body = build_player_clip(profile, count, fps=fps, flags=0x043f, bounds=bounds, rotations={joint: rotations})
    return body, count, fps


def clip(model: Mesh, text: str | Motion, skeleton_path: str, *, view: bool, offset=(0, 0, 0),
         mount=None, spin=None, hold=None) -> tuple[bytes, int, int]:
    """Write MD5 parent-relative tracks into R1 at the declared source rate."""
    raw = text if isinstance(text, Motion) else read_anim(text)
    a = _placed(model, raw, offset, mount)
    profile = SkeletonProfile("weapon", skeleton_path.encode(), len(model.joints), skin.skeleton_crc(model), "", {})
    lo = np.floor(a.bounds[:, 0].min(axis=0) * SCALE)
    hi = np.ceil(a.bounds[:, 1].max(axis=0) * SCALE)
    bounds = tuple(map(int, [*lo, *hi]))
    if spin:
        return _spin(profile, a, view, spin, bounds)
    return encode_motion(profile, a, bounds, hold)


def encode_motion(profile: SkeletonProfile, a: Motion, bounds, hold=None) -> tuple[bytes, int, int]:
    """Encode local tracks in source units against integer target-space bounds."""
    count = max(2, len(a.positions))
    fps = a.fps
    if hold:
        count, fps = hold
    options = {}
    for key, tracks in (("rotations", a.rotations), ("translations", a.positions * SCALE)):
        if hold:
            tracks = tracks[:1]
        constant = np.all(tracks == tracks[0], axis=(0, 2))
        options["const_" + key] = {int(j): tracks[0, j] for j in np.flatnonzero(constant)}
        options[key] = {int(j): tracks[:, j] for j in np.flatnonzero(~constant)}
    body = build_player_clip(profile, count, fps=fps, bounds=bounds, **options)
    return body, count, fps
