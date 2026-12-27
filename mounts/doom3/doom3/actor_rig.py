"""Compose an in-memory skinned actor and a socket attachment in MD5 space.

Mesh transforms are absolute. Animation tracks are parent relative. Preserve
animated origin travel and keep each attached draw's original weight offsets.
"""
from dataclasses import replace

import numpy as np

from mounts.doom3.doom3 import md5
from mounts.doom3.doom3.md5_read import Mesh, Motion
from mounts.sdk.doom2016.anim.player_clip import SkeletonProfile
from mounts.sdk.doom2016.model import skin
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.model.rig2016 import qmul


def _validate(model, motion):
    if model.parents != motion.parents or model.joints != motion.joints:
        raise ValueError("Actor mesh and motion hierarchies differ")
    if not len(motion.positions) or motion.fps <= 0:
        raise ValueError("Actor motion needs frames and a positive sample rate")


def concatenate(parts: list[Motion]) -> Motion:
    """Join matching MD5 takes at the common endpoint, retaining root delta and bounds."""
    first = parts[0]
    positions, rotations, bounds = [], [], []
    end = first.positions[0, 0, :2]
    for i, part in enumerate(parts):
        _validate(first, part)
        if part.fps != first.fps:
            raise ValueError("A joined actor motion needs a common sample rate")
        delta = end - part.positions[0, 0, :2]
        start = int(i > 0)
        pos, box = part.positions[start:].copy(), part.bounds[start:].copy()
        pos[:, 0, :2] += delta
        box[:, :, :2] += delta
        positions.append(pos)
        rotations.append(part.rotations[start:])
        bounds.append(box)
        end = part.positions[-1, 0, :2] + delta
    return replace(first, positions=np.concatenate(positions), rotations=np.concatenate(rotations),
                   bounds=np.concatenate(bounds))


def _joint(model, name):
    try:
        return [s.casefold() for s in model.joints].index(name.casefold())
    except ValueError:
        raise ValueError(f"Unknown actor joint {name!r}") from None


def _palette(model, motion, required):
    """Only prune when necessary. Protect the parents of every retained joint."""
    keep = {_joint(model, name) for name in required}
    if len(model.joints) <= 248:
        return model, motion
    for draw in model.surfaces:
        keep.update(map(int, np.unique(draw.joints[draw.weights > 0])))
    for i in range(len(model.joints)-1, 0, -1):
        if i in keep:
            keep.add(model.parents[i])
    if len(keep) > 248:
        raise ValueError(f"R1 supports 248 joints, but {len(keep)} are required")
    ids = sorted(keep)
    remap = np.zeros(len(model.joints), dtype=int)
    remap[ids] = np.arange(len(ids))
    names = [model.joints[i] for i in ids]
    parents = [-1] + [int(remap[model.parents[i]]) for i in ids[1:]]
    draws = [replace(s, joints=remap[s.joints]) for s in model.surfaces]
    return (Mesh(names, parents, model.rotations[ids], model.positions[ids], draws),
            replace(motion, joints=names, parents=parents,
                    rotations=motion.rotations[:, ids], positions=motion.positions[:, ids]))


def attach(body: Mesh, motion: Motion, child: Mesh, socket: str, *, prefix="part_",
           controls=None, required=(), entity_space=False) -> tuple[Mesh, Motion]:
    """Weld a child in socket space (or entity space per idActor::SetupHead), optionally copying named local channels.

    controls maps body channel names to unprefixed child channel names.
    required lists additional output joint names that must survive pruning.
    When entity_space is True, the child starts aligned to the body entity axes
    at the socket's position before binding to the socket joint (matching DOOM 3
    idActor::SetupHead -> BindToJoint(this, socket, true) without double-applying
    the child root's Maya-to-Z-up basis rotation).
    """
    _validate(body, motion)
    joint = _joint(body, socket)
    base = len(body.joints)
    names = body.joints + [prefix + s for s in child.joints]
    if len(set(s.casefold() for s in names)) != len(names):
        raise ValueError("Duplicate joint after attaching a rig")
    parents = body.parents + [joint] + [base+p for p in child.parents[1:]]
    q, t = body.rotations[joint], body.positions[joint]
    local_r, local_t = md5._local_pose(child)
    if entity_space:
        rotations = np.vstack((body.rotations, child.rotations))
        positions = np.vstack((body.positions, child.positions + t))
        inv_q = q * (-1.0, -1.0, -1.0, 1.0)
        local_r[0] = qmul(inv_q, child.rotations[0])
        local_t[0] = quat_matrix(inv_q) @ child.positions[0]
    else:
        rotations = np.vstack((body.rotations, [qmul(q, r) for r in child.rotations]))
        positions = np.vstack((body.positions, child.positions @ quat_matrix(q).T + t))
    extra = [replace(s, joints=s.joints + base) for s in child.surfaces]
    model = Mesh(names, parents, rotations, positions, body.surfaces + extra)

    frames = len(motion.positions)
    r = np.concatenate((motion.rotations, np.repeat(local_r[None], frames, axis=0)), axis=1)
    p = np.concatenate((motion.positions, np.repeat(local_t[None], frames, axis=0)), axis=1)
    protected = [*required, socket]
    for src, dst in (controls or {}).items():
        i, j = _joint(body, src), base + _joint(child, dst)
        r[:, j], p[:, j] = r[:, i], p[:, i]
        protected.extend((src, names[j]))

    # Include geometry outside the old clip bounds at every sample.
    bounds = motion.bounds.astype(float, copy=True)
    for frame in range(frames):
        world_r, world_t = md5._model_pose(parents, r[frame], p[frame])
        matrices = np.array([quat_matrix(rot) for rot in world_r[base:]])
        for draw in child.surfaces:
            pts = np.einsum("...ij,...j->...i", matrices[draw.joints], draw.offsets)
            xyz = ((pts + world_t[base:][draw.joints]) * draw.weights[:, :, None]).sum(axis=1)
            bounds[frame, 0] = np.minimum(bounds[frame, 0], xyz.min(axis=0))
            bounds[frame, 1] = np.maximum(bounds[frame, 1], xyz.max(axis=0))
    return _palette(model, Motion(names, parents, r, p, bounds, motion.fps), protected)


def upright(model: Mesh, motions: dict[str, Motion], *, offset=(0.0, 0.0, 0.0)) -> tuple[Mesh, dict[str, Motion]]:
    """Re-root joint 0 (origin) to identity Z-up rotation while preserving root travel.

    DOOM 3 MD5 rigs store a Maya-to-Z-up basis rotation on joint 0 (such as
    ``(0.5, 0.5, 0.5, 0.5)`` or ``(0.707, 0, 0, 0.707)``). DOOM 2016 consumes
    joint 0 as its root-motion delta channel under ``DELTA_FULL_GRAVITY``,
    resetting joint 0 to identity on the skeleton. Baking joint 0's rotation,
    frame-0 base translation, and static model offset into direct child joints
    (and any joint-0-weighted surface offsets) keeps every posed vertex
    identical in Z-up world space while leaving root travel on joint 0.
    """
    off = np.asarray(offset, dtype=float)
    r0_mesh = model.rotations[0].copy()
    p0_mesh = model.positions[0].copy()
    m0_mesh = quat_matrix(r0_mesh)

    new_rot = model.rotations.copy()
    new_pos = model.positions.copy()
    new_rot[0] = (0.0, 0.0, 0.0, 1.0)
    new_pos[0] = (0.0, 0.0, 0.0)
    if len(new_pos) > 1:
        new_pos[1:] = new_pos[1:] + off

    new_surfaces = []
    for surf in model.surfaces:
        mask = (surf.joints == 0) & (surf.weights > 0)
        if mask.any():
            offs = surf.offsets.copy()
            offs[mask] = offs[mask] @ m0_mesh.T + p0_mesh + off
            new_surfaces.append(replace(surf, offsets=offs))
        else:
            new_surfaces.append(surf)
    up_model = replace(model, rotations=new_rot, positions=new_pos, surfaces=new_surfaces)

    direct_children = [i for i, parent in enumerate(model.parents) if parent == 0]
    up_motions: dict[str, Motion] = {}
    for key, mot in motions.items():
        _validate(model, mot)
        mr = mot.rotations.copy()
        mp = mot.positions.copy()
        p0_start = mot.positions[0, 0].copy()
        base_shift = p0_start + off
        for frame in range(len(mp)):
            q0 = mr[frame, 0].copy()
            m0 = quat_matrix(q0)
            root_travel = mp[frame, 0] - p0_start
            for child in direct_children:
                mp[frame, child] = m0 @ mp[frame, child] + base_shift
                mr[frame, child] = qmul(q0, mr[frame, child])
            mr[frame, 0] = (0.0, 0.0, 0.0, 1.0)
            mp[frame, 0] = root_travel
        up_bounds = mot.bounds.astype(float, copy=True) + off
        up_motions[key] = replace(mot, rotations=mr, positions=mp, bounds=up_bounds)
    return up_model, up_motions


def arena_flight(model, motions, scale=.6, height=60.):
    """Remove the campaign flight path baked into a dragon's body track.

    Run after upright. The origin is stationary but Body carries a different
    map-space trajectory on every take. Express each frame in a thorax frame,
    retaining articulation and a common target at the center of the torso.
    """
    from itertools import product
    from mounts.sdk.doom2016.weapon.retarget import basis, quaternions

    body, hips, chest, neck, left, right = (
        _joint(model, n) for n in ("Body", "Hips", "Chest1", "Chest2", "Lshldr", "Rshldr"))
    if [i for i, p in enumerate(model.parents) if p == 0] != [body] or any(
            np.any((s.joints == 0) & (s.weights > 0)) for s in model.surfaces):
        raise ValueError("Expected one animated flight root and no origin influences")
    pivot = np.array([0, 0, height])
    corners = np.array(list(product((0, 1), repeat=3)))

    def frame(t):
        axes = basis(t[neck]-t[hips], t[left]-t[right]).T
        return axes, quaternions(axes)

    axes, q = frame(model.positions)
    rot, pos = model.rotations.copy(), model.positions.copy()
    pos[1:] = (pos[1:] - model.positions[chest]) @ axes.T * scale + pivot
    rot[1:] = [qmul(q, r) for r in rot[1:]]
    mesh = replace(model, rotations=rot, positions=pos,
                   surfaces=[replace(s, offsets=s.offsets*scale) for s in model.surfaces])
    local = {}
    for path, motion in motions.items():
        rotations, positions = motion.rotations.copy(), motion.positions*scale
        bounds = np.empty_like(motion.bounds, dtype=float)
        for i, (r, p) in enumerate(zip(motion.rotations, motion.positions)):
            _, t = md5._model_pose(model.parents, r, p)
            axes, q = frame(t)
            positions[i, 0] = 0
            positions[i, body] = axes @ (t[body]-t[chest])*scale + pivot
            rotations[i, body] = qmul(q, r[body])
            box = motion.bounds[i][corners, np.arange(3)]
            box = (box - t[chest]) @ axes.T * scale + pivot
            bounds[i] = box.min(axis=0), box.max(axis=0)
        local[path] = replace(motion, rotations=rotations, positions=positions, bounds=bounds)
    return mesh, local


def pad_r1_joints(model: Mesh, motions: dict[str, Motion]) -> tuple[Mesh, dict[str, Motion]]:
    """Pad low-joint (>8, <24) actor skeletons to an 8-joint SIMD boundary.

    DOOM 2016's R1 origin-delta evaluator calls DecodeMD6Anim with maxJoints=8
    into three contiguous 9-slot (0x90-byte) scratch arrays, but DecodeMD6Anim
    unconditionally zeroes/identities [skel->numJoints .. (skel->numJoints+7)&~7).
    When numJoints is 9 (or 17..18), that tail-padding loop overwrites
    prev_origin_scale (+0x90) and prev_origin_trans (+0x120), injecting a
    bogus (-1, -1, -1) world-unit root delta every engine tick even in vanilla
    DOOM 2016. Appending inert leaf joints to the 8-joint boundary makes
    numJoints == paddedJoints so the buggy loop never executes.
    """
    nj = len(model.joints)
    if not (8 < nj < 24 and (nj % 8) != 0):
        return model, motions
    target = (nj + 7) & ~7
    extra = target - nj
    taken = {j.casefold() for j in model.joints}
    pad_names: list[str] = []
    idx = 0
    while len(pad_names) < extra:
        cand = f"d3_r1pad{idx}"
        idx += 1
        if cand not in taken:
            taken.add(cand)
            pad_names.append(cand)
    names = list(model.joints) + pad_names
    parents = list(model.parents) + [0] * extra
    id_r = np.tile(np.array([[0.0, 0.0, 0.0, 1.0]], dtype=float), (extra, 1))
    id_t = np.zeros((extra, 3), dtype=float)
    padded_model = replace(
        model,
        joints=names,
        parents=parents,
        rotations=np.vstack((model.rotations, id_r)),
        positions=np.vstack((model.positions, id_t)),
    )
    padded_motions: dict[str, Motion] = {}
    for key, mot in motions.items():
        frames = len(mot.positions)
        mr = np.concatenate((mot.rotations, np.repeat(id_r[None], frames, axis=0)), axis=1)
        mp = np.concatenate((mot.positions, np.repeat(id_t[None], frames, axis=0)), axis=1)
        padded_motions[key] = replace(mot, joints=names, parents=parents, rotations=mr, positions=mp)
    return padded_model, padded_motions


def clip(model: Mesh, motion: Motion, skeleton_path: str, *, offset=(0, 0, 0)):
    """Encode an actor clip with moving root and bounds in the same coordinate system."""
    _validate(model, motion)
    if len(model.joints) > 248:
        raise ValueError("R1 supports at most 248 joints")
    pos = motion.positions.copy()
    pos[:, 0] += offset
    lo = np.floor((motion.bounds[:, 0].min(axis=0) + offset) * md5.SCALE)
    hi = np.ceil((motion.bounds[:, 1].max(axis=0) + offset) * md5.SCALE)
    profile = SkeletonProfile("actor", skeleton_path.encode(), len(model.joints), skin.skeleton_crc(model), "", {})
    return md5.encode_motion(profile, replace(motion, positions=pos), tuple(map(int, [*lo, *hi])))
