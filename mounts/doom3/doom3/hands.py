"""Adapt the retail view rigs to camera-space anatomical landmarks."""
import numpy as np

from mounts.doom3.doom3 import md5
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.weapon.retarget import Arm, DIGITS, HandsPoseRetargeter, unit

ARM_MATERIALS = {"models/characters/player/arm2", "models/weapons/hands/hand", "models/weapons/berserk/fist"}
FISTS = "models/md5/weapons/fists_view/fists.md5mesh"


def _finger(names, prefix, digit):
    # The shotgun left chain uses named segments and terminal markers.
    if prefix + "index_base" in names:
        if digit == "thumb":
            keys = ["lothumb", "thumb_base", "thumb_tip"]
        else:
            keys = [digit + "_" + end for end in ("base", "mid", "tip")]
        return [names[prefix + k] for k in keys], names[prefix + digit[0]]
    if prefix + digit + "1" not in names:
        digit = "fings"
    start = 0 if prefix + digit in names else 1
    keys = [prefix + digit + (str(i) if i else "") for i in range(start, start + 4)]
    return [names[k] for k in keys[:3]], names.get(keys[-1])


def _tip(model, rotations, positions, chain, end):
    if end is not None:
        return positions[end]
    # Distal joint axes vary even within one export. Use its weighted
    # fingertip cap in the mesh, never the joint's guessed local axis.
    tip = chain[-1]
    offsets = np.concatenate([s.offsets[(s.joints == tip) & (s.weights > 0)]
                              for s in model.surfaces if s.material in ARM_MATERIALS])
    extent = np.linalg.norm(offsets, axis=1)
    return positions[tip] + rotations[tip] @ offsets[extent >= .8 * extent.max()].mean(axis=0)


def arm_chains(model):
    names = {}
    for j, raw in enumerate(model.joints):
        key = raw.lower().removeprefix("new_").replace("linkdex_mid", "lindex_mid").replace("tiip", "tip")
        key = key[0] + key[1:].replace("rring3", "ring3")
        names[key] = j
    rotations = np.array([quat_matrix(q) for q in model.rotations])
    arms = {}
    for side in ("left", "right"):
        prefix = side[0]
        # Some exports append a 1 to *every* joint, including e.g. Rindex31.
        if prefix + "hand1" in names and prefix + "hand" not in names:
            names.update({n[:-1]: j for n, j in list(names.items()) if n.startswith(prefix) and n.endswith("1")})
        if prefix + "hand" not in names:
            continue
        fingers, tips = [], []
        for d in DIGITS:
            chain, end = _finger(names, prefix, d)
            fingers.append(chain)
            tips.append(_tip(model, rotations, model.positions, chain, end))
        arms[side] = Arm(names.get(prefix + "uparm"), names[prefix + "loarm"], names[prefix + "hand"],
                         np.array(fingers), np.array(tips))
    return arms


def _rigid_fist(mount, model):
    """The saw's boo draw is the fists mesh's left half, frozen into a single joint.

    Fit each landmark from the corresponding weighted vertices in joint
    space. A single fit of the whole arm would import the wrong elbow bend.
    """
    fist = md5.read_mesh(mount.text(FISTS))
    src = fist.surfaces[0]
    rigid = next(s for s in model.surfaces if s.material == src.material)
    count = len(rigid.uvs)
    if not np.allclose(rigid.uvs, src.uvs[:count], atol=1e-6) or not np.all(rigid.joints == rigid.joints[0, 0]):
        raise ValueError("The rigid arm no longer matches the left fist topology")
    arm = arm_chains(fist)["left"]
    rotations = np.tile(np.eye(3), (len(fist.joints), 1, 1))
    positions = np.zeros_like(fist.positions)
    # Include the twist and muscle joints when measuring how well the
    # recovered pose explains the entire frozen arm, including the sleeve.
    ids, weights = src.joints[:count], src.weights[:count]
    for j in np.unique(ids[weights > 0]):
        v, k = np.where((ids == j) & (weights > .1))
        if len(v) < 3:
            raise ValueError(f"Not enough rigid landmarks for {fist.joints[j]}")
        x, y = rigid.offsets[v, 0], src.offsets[v, k]
        u, _, vt = np.linalg.svd((x - x.mean(0)).T @ (y - y.mean(0)))
        rotations[j] = u @ np.diag([1., 1., np.linalg.det(u @ vt)]) @ vt
        positions[j] = x.mean(0) - rotations[j] @ y.mean(0)
    points = (rotations[ids] @ src.offsets[:count, :, :, None])[..., 0] + positions[ids]
    error = np.linalg.norm((points * weights[..., None]).sum(1) - rigid.offsets[:, 0], axis=1)
    if not error.max() < .5:
        raise ValueError("Recovered chainsaw arm misses the source by half an inch or more")
    arm.tips = np.array([_tip(fist, rotations, positions, chain, None) for chain in arm.fingers])
    return rigid.joints[0, 0], arm, rotations, positions


class ViewHands:
    def __init__(self, mount, model, skeleton, carrier, view, *, anim_fn=None):
        self.model = model
        self.offset = view.offset
        self._anim_fn = anim_fn
        arms = arm_chains(model)
        rotations = np.array([quat_matrix(q) for q in model.rotations])
        positions = model.positions
        self.rigid = None
        if "left" not in arms and "models/weapons/berserk/fist" in model.materials:
            joint, arm, r, t = _rigid_fist(mount, model)
            self.rigid = joint, r, t
            shift = len(positions)
            arms["left"] = Arm(arm.upper + shift, arm.elbow + shift, arm.wrist + shift,
                               arm.fingers + shift, arm.tips)
            rotations = np.concatenate((rotations, r))
            positions = np.concatenate((positions, t))
        self.solver = HandsPoseRetargeter(skeleton, carrier, arms, rotations, positions)

        # A shoulder near eye height brings the Marine's thicker armor into
        # the bottom corners. Reserve the upper half of the camera-to-shoulder
        # gap for clearance. Calibrate once at idle so actions keep their arcs.
        player = self.solver.player
        cam = player.index["camera"]
        idle_src = anim_fn(view.first("idle").path) if anim_fn else mount.text(view.first("idle").path)
        idle = self._source_grips(idle_src, hold=True)
        self._drops = {}
        for side, grip in idle.items():
            if grip.shoulder is None or grip.wrist[0, 0] <= 0:
                continue
            upper = player.arms[side].upper
            native = (player.positions[upper] - player.positions[cam]) @ player.rotations[cam]
            if grip.shoulder[0, 2] > native[2] / 2:
                self._drops[side] = grip.shoulder[0, 2] - native[2]
        self.rest = self._frame(idle)

    def _frame(self, grips):
        # Move the elbow hint with the shoulder. The native two-bone job
        # still targets the original wrist, palm rotation and finger tracks.
        for side, drop in self._drops.items():
            grips[side].shoulder[:, 2] -= drop
            grips[side].elbow[:, 2] -= drop
        return grips

    def grips(self, text_or_motion, *, hold=False):
        return self._frame(self._source_grips(text_or_motion, hold=hold))

    def grips_from_motion(self, placed_motion, *, hold=False):
        return self._frame(self._grips_of_placed(placed_motion, hold=hold))

    def _source_grips(self, text_or_motion, *, hold):
        raw = text_or_motion if isinstance(text_or_motion, md5.Motion) else md5.read_anim(text_or_motion)
        a = md5._placed(self.model, raw, self.offset, None)
        return self._grips_of_placed(a, hold=hold)

    def _grips_of_placed(self, a, *, hold):
        frames = 1 if hold else len(a.positions)
        r, t = zip(*(md5._model_pose(a.parents, a.rotations[i], a.positions[i]) for i in range(frames)))
        r = np.array([[quat_matrix(q) for q in row] for row in r])
        t = np.array(t)
        if self.rigid is not None:
            joint, local_r, local_t = self.rigid
            t = np.concatenate((t, local_t @ r[:, joint].transpose(0, 2, 1) + t[:, joint, None]), axis=1)
            r = np.concatenate((r, r[:, joint, None] @ local_r), axis=1)
        # A breathing grip can translate knuckles as well as rotate them.
        # Swing each phalanx onto its actual animated segment while keeping
        # authored twist. The target skeleton has fixed-length finger bones.
        for arm in self.solver.arms.values():
            if arm.wrist >= len(self.model.joints):
                continue
            for j, child in set(zip(arm.fingers[:, :-1].flat, arm.fingers[:, 1:].flat)):
                bind = self.model.positions[child] - self.model.positions[j]
                local = quat_matrix(self.model.rotations[j]).T @ unit(bind)
                predicted = r[:, j] @ local
                actual = unit(t[:, child] - t[:, j])
                if np.allclose(predicted, actual, atol=1e-4):
                    continue
                x, y, z = np.cross(predicted, actual).T
                zero = np.zeros_like(x)
                skew = np.stack((zero, -z, y, z, zero, -x, -y, x, zero), -1).reshape(-1, 3, 3)
                cosine = (predicted * actual).sum(axis=1)
                swing = np.eye(3) + skew + (skew @ skew) / (1 + cosine[:, None, None])
                r[:, j] = swing @ r[:, j]
        return self.solver.grips(r, t * md5.SCALE)
