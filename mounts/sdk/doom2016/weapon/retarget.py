"""Transfer camera-space grips to the player's two native arm rigs.

Input arrays are model-space column-vector rotations and points in 2016
units. Only the adapter knows how the source names or groups its fingers.
"""
from dataclasses import dataclass

import numpy as np

from mounts.sdk.doom2016.anim import limbs
from mounts.sdk.doom2016.anim.anim_tracks import sample
from mounts.sdk.doom2016.anim.player_clip import build_player_clip, verify_player_clip
from mounts.sdk.doom2016.model import rig2016, skeleton_edit
from mounts.sdk.doom2016.model.fragments import quat_matrix

DIGITS = ("thumb", "index", "middle", "ring", "pinky")


def unit(v):
    length = np.linalg.norm(v, axis=-1, keepdims=True)
    if not np.all(np.isfinite(length) & (length > 1e-8)):
        raise ValueError("Missing or degenerate anatomical landmark")
    return v / length


def basis(forward, across):
    """Orthonormal anatomical frame. Remove the forward component of the span."""
    x = unit(forward)
    z = unit(np.cross(x, across))
    return np.stack((x, np.cross(z, x), z), axis=-1)


def quaternions(matrix):
    """Recover xyzw from each rotation using the largest component for stability."""
    a, b, c = np.moveaxis(matrix[..., 0, :], -1, 0)
    d, e, f = np.moveaxis(matrix[..., 1, :], -1, 0)
    g, h, i = np.moveaxis(matrix[..., 2, :], -1, 0)
    # Each row of 4*q*q.T is proportional to q, including at half turns.
    rows = np.stack((1+a-e-i, b+d, c+g, h-f, b+d, 1-a+e-i, f+h, c-g,
                     c+g, f+h, 1-a-e+i, d-b, h-f, c-g, d-b, 1+a+e+i), -1).reshape(-1, 4, 4)
    best = rows.diagonal(axis1=1, axis2=2).argmax(axis=1)
    return unit(rows[np.arange(len(rows)), best]).reshape(matrix.shape[:-2] + (4,))


@dataclass
class Arm:
    upper: int | None
    elbow: int
    wrist: int
    fingers: np.ndarray  # [5,3] ordered proximal to distal, repeated rows for grouped digits
    tips: np.ndarray  # [5,3] end points in the reference pose

    @property
    def joints(self):
        return np.r_[self.wrist, self.fingers.ravel()]

    def frames(self, points):
        fingers = points[self.fingers]
        palm = fingers[1:, 0].mean(axis=0) - points[self.wrist]
        span = fingers[1, 0] - fingers[-1, 0]
        if self.fingers[1, 0] == self.fingers[-1, 0]:
            # A single curled chain defines the fist plane. The thumb
            # disambiguates which edge of the palm carries the index.
            span = np.cross(palm, fingers[1, 1] - fingers[1, 0])
            if span @ (fingers[0, 0] - points[self.wrist]) < 0:
                span = -span
        hand = basis(palm, span)
        bones = np.diff(np.concatenate((fingers, self.tips[:, None]), axis=1), axis=1)
        across = np.broadcast_to(hand[:, 1], bones.shape).copy()
        # The thumb opposes the four fingers. Its own plane fixes its roll.
        across[0] = np.cross(bones[0, 0], bones[0, 1])
        return np.concatenate((hand[None], basis(bones, across).reshape(-1, 3, 3)))


class PlayerRig:
    """Measured base pose, skin matrices and native two-bone jobs on a player skeleton."""

    def __init__(self, skeleton):
        table = skeleton_edit.joint_table(skeleton)
        self.index = {name.lower(): i for i, (name, _) in enumerate(table)}
        self.parents = [parent for _, parent in table]
        self.bind = skeleton_edit.bind_pose(skeleton)
        self.inverse = np.frombuffer(b"".join(skeleton_edit._parse(skeleton)["inverse"][:len(table)]),
                                     ">f4").reshape(-1, 3, 4)
        t, q = limbs.model_pose(self.parents, *zip(*self.bind))
        self.positions = np.array(t)
        self.rotations = np.array([quat_matrix(v) for v in q])
        self.arms, self.jobs, self.rigs = {}, {}, {}
        for side, (chain, rig) in limbs.ARM_LIMBS.items():
            key = side.lower()
            upper, elbow, wrist = (self.index[n.lower()] for n in chain)
            ids = {k: self.index[n] for k, n in rig.items()}
            self.rigs[key] = ids
            self.jobs[key] = rig2016.bake(t, q, self.parents[ids["root"]], upper, elbow, wrist)
            fingers = np.array([[self.index[f"{key}hand{d}{j}"] for j in (1, 2, 3)] for d in DIGITS])
            # Distal joints have no child. Continue the measured local axis
            # of the preceding phalanx, rotated by the distal joint.
            tips = [t[c] + self.rotations[c] @ self.bind[c][1] for _, _, c in fingers]
            self.arms[key] = Arm(upper, elbow, wrist, fingers, np.array(tips))


@dataclass
class Grip:
    shoulder: np.ndarray | None
    elbow: np.ndarray
    wrist: np.ndarray
    rotations: np.ndarray  # [frames,16,3,3], wrist then fifteen phalanges


class HandsPoseRetargeter:
    def __init__(self, skeleton, carrier, arms, rotations, positions):
        if carrier.custom_hands_only:
            raise ValueError("A combined viewmodel cannot also animate the player's arms")
        self.player = PlayerRig(skeleton)
        self.carrier = carrier
        self.arms = arms
        self.alignment = {}
        for side, arm in arms.items():
            dst = self.player.arms[side]
            # Source local -> anatomical -> target bind. This correction is
            # constant even when a reload turns the palm through 180 degrees.
            self.alignment[side] = (rotations[arm.joints].transpose(0, 2, 1) @ arm.frames(positions)
                                    @ dst.frames(self.player.positions).transpose(0, 2, 1)
                                    @ self.player.rotations[dst.joints])

    def grips(self, rotations, positions):
        result = {}
        for side, arm in self.arms.items():
            result[side] = Grip(None if arm.upper is None else positions[:, arm.upper],
                                positions[:, arm.elbow], positions[:, arm.wrist],
                                rotations[:, arm.joints] @ self.alignment[side])
        return result

    def _arm_tracks(self, side, grip, axis, origin, rotations, translations):
        player = self.player
        arm, ids, job = player.arms[side], player.rigs[side], player.jobs[side]
        count = len(axis)
        upper, lower = job[15:17]
        shoulder = player.positions[arm.upper]
        if grip is None:
            # No geometry and no source arm. Park a bent bind arm entirely
            # below the camera, independent of the moving weapon.
            delta = player.positions[player.index["camera"]] - shoulder - (0, 0, 2 * (upper + lower))
            root, elbow, wrist = [np.tile(player.positions[j] + delta, (count, 1))
                                  for j in (arm.upper, arm.elbow, arm.wrist)]
            world = np.broadcast_to(player.rotations[arm.joints], (count, 16, 3, 3))
        else:
            def place(point):
                return origin + (axis @ point[..., None])[..., 0]
            wrist, elbow = place(grip.wrist), place(grip.elbow)
            root = shoulder if grip.shoulder is None else place(grip.shoulder)
            world = axis[:, None] @ grip.rotations
        # Project into the open reach annulus without changing the grip.
        line = wrist - root
        distance = np.linalg.norm(line, axis=1, keepdims=True)
        direction = unit(np.where(distance > 1e-6, line, wrist - elbow))
        reach = np.clip(distance, abs(upper - lower) + .02 * (upper + lower), .98 * (upper + lower))
        root = wrist - direction * reach
        translations[ids["root"]] = root
        # The native evaluator applies the pole around the root-target line.
        # Rotate its zero-pole elbow onto the source elbow half-plane.
        neutral = np.array([rig2016.evaluate(job, s, rig2016.IDENT, w, rig2016.IDENT, 0., 1.)["leg_t"]
                            for s, w in zip(root.tolist(), wrist.tolist(), strict=True)])
        a = unit(np.cross(direction, neutral - root))
        b = np.cross(direction, elbow - root)
        for i in np.flatnonzero(np.linalg.norm(b, axis=1) < 1e-5):
            b[i] = b[i-1] if i else a[i]
        b = unit(b)
        angle = np.arctan2((np.cross(a, b) * direction).sum(1), (a * b).sum(1)) / 2
        rotations[ids["pole"]] = np.column_stack((np.sin(angle), np.zeros((count, 2)), np.cos(angle)))
        solved = [rig2016.evaluate(job, s, rig2016.IDENT, w, rig2016.IDENT, x, c)
                  for s, w, (x, _, _, c) in zip(root.tolist(), wrist.tolist(),
                                                 rotations[ids["pole"]].tolist(), strict=True)]
        rotations[ids["root"]] = [pose["upleg_q"] for pose in solved]
        attach = player.parents[ids["target"]]
        inv = np.array([quat_matrix(q).T for q in rotations[attach]])
        translations[ids["target"]] = (inv @ (wrist - translations[attach])[..., None])[..., 0]
        rotations[ids["target"]] = quaternions(inv @ world[:, 0])
        # Four fingers have an extra stationary metacarpal on the marine.
        # Keep that offset and bake each driven rotation under its actual parent.
        for i, j in enumerate(arm.fingers.ravel(), 1):
            if (i - 1) % 3 == 0:
                parent = world[:, 0] @ player.rotations[arm.wrist].T @ player.rotations[player.parents[j]]
            else:
                parent = world[:, i-1]
            rotations[int(j)] = quaternions(parent.transpose(0, 2, 1) @ world[:, i])
        return np.vstack((root, [pose["leg_t"] for pose in solved], wrist))

    def clip(self, grips, carrier_clip):
        """Use the decoded attachment so quantization and native bob affect both trees together."""
        carrier = self.carrier
        frames = sample(carrier_clip)
        count = len(frames)
        q = np.array([r[carrier.joint] for r, _ in frames])
        t = np.array([p[carrier.joint] for _, p in frames])
        mount = np.array([quat_matrix(v) for v in q])
        axis = mount @ quat_matrix(carrier.mount_q).T
        origin = mount @ carrier.mount_t + t
        rotations, translations = {}, {}
        landmarks = []
        for side, ids in self.player.rigs.items():
            attach = self.player.parents[ids["target"]]
            rotations[attach], translations[attach] = q, t
            landmarks.append(self._arm_tracks(side, grips.get(side), axis, origin, rotations, translations))
        # Keep the usual player box and extend it around moving shoulders,
        # elbows and wrists. Allow the fingers to extend past the wrist.
        xyz = np.vstack(landmarks)
        lo = np.minimum((-32, -32, -2), np.floor(xyz.min(axis=0) - 12))
        hi = np.maximum((32, 32, 92), np.ceil(xyz.max(axis=0) + 12))
        bounds = tuple(map(int, [*lo, *hi]))
        tracks = {}
        for kind, values in (("rotations", rotations), ("translations", translations)):
            for j, track in values.items():
                data = np.asarray(track)
                if not np.isfinite(data).all():
                    raise ValueError(f"Non-finite {kind} for player joint {j}")
                constant = np.allclose(data, data[0], rtol=0, atol=1e-10)
                tracks.setdefault(("const_" if constant else "") + kind, {})[j] = data[0] if constant else data
        return build_player_clip(carrier.profile, count, fps=verify_player_clip(carrier_clip)["frame_rate"],
                                 bounds=bounds, **tracks)
