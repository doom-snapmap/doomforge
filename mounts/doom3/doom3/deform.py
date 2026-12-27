"""Bake dense MD5 skin motion into rigid tracks under its common parent.

A surface with more than four weights on most vertices (the retail beating
heart) loses visible motion if reduced by weight alone. Cluster its animated
displacements in parent space. One track drives points that stay together,
with the same fixed local offset on every take. The gate independently
measures every decoded corner against all the original weight points.
"""
from dataclasses import dataclass, replace

import numpy as np

from . import md5


@dataclass
class TrackedMesh(md5.Mesh):
    motions: dict[str, md5.Motion]


def _positions(s, parent, motion):
    frames = []
    for q, t in zip(motion.rotations, motion.positions, strict=True):
        rot, pos = md5._model_pose(motion.parents, q, t)
        mat = np.asarray([md5.quat_matrix(r) for r in rot])
        points = (mat[s.joints] @ s.offsets[..., None])[..., 0] + pos[s.joints]
        xyz = (points * s.weights[..., None]).sum(axis=1)
        frames.append((xyz - pos[parent]) @ mat[parent])
    return np.stack(frames, axis=1)


def _clusters(xyz, budget):
    """Cover complete trajectories in descending order of worst error."""
    delta = xyz - xyz[:, :1]
    errors = np.full(len(delta), np.inf)
    labels = np.zeros(len(delta), dtype=int)
    seeds = []
    while errors.max() * md5.SCALE > .19 and len(seeds) < budget:
        seed = int(errors.argmax())
        dist = np.linalg.norm(delta - delta[seed], axis=2).max(axis=1)
        labels[dist < errors] = len(seeds)
        seeds.append(seed)
        errors = np.minimum(errors, dist)
    return seeds, labels


def bake(mesh, takes, read, omitted):
    dense = [(i, s) for i, s in enumerate(mesh.surfaces)
             if s.material not in omitted and ((s.weights > 0).sum(1) > 4).mean() > .5]
    if not dense:
        return mesh
    motions = {path: read(path) for path in dict.fromkeys(a.path for a in takes)}
    result = TrackedMesh(mesh.joints.copy(), mesh.parents.copy(), mesh.rotations, mesh.positions,
                         mesh.surfaces.copy(), motions)
    for index, surface in dense:
        # Choose the closest ancestor shared by the entire draw.
        def ancestors(j):
            while j >= 0:
                yield int(j)
                j = mesh.parents[j]

        parent = max(set.intersection(*(set(ancestors(j)) for j in
                                       np.unique(surface.joints[surface.weights > 0]))))
        xyz = np.concatenate([_positions(surface, parent, motion) for motion in motions.values()], axis=1)
        start = len(result.joints)
        seeds, ids = _clusters(xyz, 248 - start)
        if not seeds:
            continue
        n = len(seeds)
        result.joints.extend(f"skin_{index}_{i}" for i in range(n))
        result.parents.extend([parent] * n)
        identity = np.tile([0., 0., 0., 1.], (n, 1))
        result.rotations = np.vstack((result.rotations, identity))
        result.positions = np.vstack((result.positions, xyz[seeds, 0]))
        offsets = xyz[:, 0] - xyz[np.asarray(seeds)[ids], 0]
        result.surfaces[index] = replace(surface, joints=(ids + start)[:, None],
                                         weights=np.ones((len(ids), 1)), offsets=offsets[:, None, :])
        first = 0
        for path, motion in motions.items():
            count = len(motion.positions)
            tracks = xyz[seeds, first:first+count].transpose(1, 0, 2)
            motions[path] = replace(motion, joints=result.joints.copy(), parents=result.parents.copy(),
                                    positions=np.concatenate((motion.positions, tracks), axis=1),
                                    rotations=np.concatenate((motion.rotations, np.tile(identity, (count, 1, 1))), axis=1))
            first += count
    return result
