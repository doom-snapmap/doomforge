"""Map a T4 camera-space viewmodel pose to the combined DOOM 2016 rig."""
from pathlib import Path

import numpy as np

from mounts.cod_waw.codwaw.model import UNITS_PER_INCH
from mounts.cod_waw.codwaw.read.xanim import read_xanim
from mounts.sdk.doom2016.anim.player_clip import build_player_clip, profile_from_bmd6skl
from mounts.sdk.doom2016.model import skeleton_edit
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.model.rig2016 import qmul


def xanim_from_roots(roots, name):
    if not name or any(ch in name for ch in "/\\:"):
        raise ValueError(f"invalid XAnim asset name: {name!r}")
    for root in roots:
        path = Path(root) / "xanim" / name.lower()
        if path.is_file():
            return read_xanim(path.read_bytes())
    raise FileNotFoundError(f"XAnim {name!r} is missing from the extracted zones")


class ViewRig:
    def __init__(self, skeleton, path, gun_bones, knife_bones=()):
        self.profile = profile_from_bmd6skl(skeleton, path.encode())
        self.bind = skeleton_edit.bind_pose(skeleton)
        self.parents = [p for _, p in skeleton_edit.joint_table(skeleton)]
        self.relative = set(gun_bones) | set(knife_bones)
        self.knife_root = knife_bones[0] if knife_bones else None

    def tracks(self, action, ads_up, *, ads=False, sprint=None, min_frames=2):
        """Bake the hands pose, selected ADS torso and relative gun/knife channels.

        T4 viewmodel hand and attached-weapon rotation tracks store parent-local
        orientations directly; attached gun/knife translations are deltas from
        their model bind translations. The separate ADS XAnim provides the torso
        position even for hip fire.
        """
        if action.delta is not None or action.asset_type != 1:
            raise ValueError("expected a T4 viewmodel action without delta motion")
        n = len(sprint[2]) if sprint is not None else max(min_frames, action.frame_count)
        rots, trans, const_rots, const_trans = {}, {}, {}, {}
        joints = self.profile.joint_indices
        for name, index in joints.items():
            source = action
            endpoint = None
            if name in ads_up.rotations and (name not in action.rotations or ads):
                source = ads_up
                endpoint = -1 if ads else 0
            if name not in source.rotations:
                continue
            q = source.rotations[name]
            t = source.translations[name]
            r = q.values[[endpoint]] if endpoint is not None else q.values if len(q.frames) == 1 else q.sample(n, quaternion=True)
            p = t.values[[endpoint]] if endpoint is not None else t.values if len(t.frames) == 1 else t.sample(n)
            p = p * UNITS_PER_INCH
            if name in self.relative:
                base_q, base_t = self.bind[index]
                if name in getattr(source, "empty_rotations", ()):
                    r = np.array([base_q])
                p = p + base_t
            if sprint is not None and name == "tag_torso":
                offset, angle, fraction = sprint
                q0 = np.array([0., 0., 0., 1.])
                orient = q0 + fraction[:, None] * (np.asarray(angle) - q0)
                orient /= np.linalg.norm(orient, axis=1, keepdims=True)
                r = np.array([qmul(a, v) for a, v in zip(orient, np.broadcast_to(r, (n, 4)))])
                p = p + fraction[:, None] * np.asarray(offset) * UNITS_PER_INCH
            if len(r) == 1:
                const_rots[index] = r[0]
            else:
                rots[index] = r
            if len(p) == 1:
                const_trans[index] = p[0]
            else:
                trans[index] = p
        return n, dict(rotations=rots, translations=trans, const_rotations=const_rots, const_translations=const_trans)

    def clip(self, action, ads_up, *, melee=False, knife_until=None, **kwargs):
        n, tracks = self.tracks(action, ads_up, **kwargs)
        return self.encode(n, action.fps, tracks, melee=melee, knife_until=knife_until)

    def encode(self, n, fps, tracks, *, melee=False, knife_until=None):
        rots, trans = tracks["rotations"], tracks["translations"]
        const_rots, const_trans = tracks["const_rotations"], tracks["const_translations"]
        hide_from = None
        if self.knife_root:
            if not melee:
                hide_from = 0
            elif knife_until is not None and knife_until < n:
                hide_from = max(0, knife_until)
        if hide_from is not None:
            index = self.profile.joint_indices[self.knife_root]
            # The source attaches the knife only during melee. With one merged
            # draw rig, park it behind the camera, compensating the animated
            # wrist so that a turn of the hand cannot swing it back into view.
            ancestors = []
            parent = self.parents[index]
            while parent >= 0:
                ancestors.append(parent)
                parent = self.parents[parent]
            orig_t = trans.get(index)
            const_t = const_trans.get(index, self.bind[index][1])
            hidden = []
            for frame in range(n):
                if frame < hide_from:
                    hidden.append(orig_t[frame] if orig_t is not None else const_t)
                    continue
                world = np.eye(4)
                for joint in reversed(ancestors):
                    bind_q, bind_t = self.bind[joint]
                    local = np.eye(4)
                    q = rots[joint][frame] if joint in rots else const_rots.get(joint, bind_q)
                    t = trans[joint][frame] if joint in trans else const_trans.get(joint, bind_t)
                    local[:3, :3], local[:3, 3] = quat_matrix(q), t
                    world = world @ local
                hidden.append((np.linalg.inv(world) @ [-64., 0., -64., 1.])[:3])
            const_trans.pop(index, None)
            trans[index] = hidden
        return build_player_clip(self.profile, n, fps=fps, rotations=rots, translations=trans,
                                 const_rotations=const_rots, const_translations=const_trans)
