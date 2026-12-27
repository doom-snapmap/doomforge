"""Use a stock weapon-hand attachment to move a camera-authored first-person rig."""
from dataclasses import dataclass

from mounts.sdk.doom2016.anim.anim_frames import AnimBlob
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.anim.anim_tracks import sample
from mounts.sdk.doom2016.anim.player_clip import SkeletonProfile, build_player_clip, profile_from_bmd6skl
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.model.rig2016 import qmul
from mounts.sdk.doom2016.model.skeleton_edit import bind_pose, joint_table


# A combined rig draws its own arms. Move the stock skin and IK targets out
# of view while leaving the right weapon attachment available to idHands.
_HIDDEN = {name: (-1024.0, 0.0, 0.0) for name in (
    "righthand", "rig_arm_right_target", "lefthandattach", "rig_arm_left_root",
    "rig_arm_right_root", "rig_arm_left_pole", "rig_arm_right_pole",
    "rig_arm_left_hinge", "rig_arm_right_hinge")}


@dataclass
class CameraSpaceCarrier:
    profile: SkeletonProfile
    joint: int
    base_q: tuple
    base_t: tuple
    idle_q: tuple
    idle_t: tuple
    mount_q: tuple
    mount_t: tuple
    custom_hands_only: bool = False

    @classmethod
    def from_idle(cls, skeleton, path, idle, *, custom_hands_only=False):
        """Align the camera-space asset at rest, then follow the stock hand.

        The marine's camera and right attachment share the origin parent.
        The authored prop transform is inverse(idle attachment) * camera.
        """
        profile = profile_from_bmd6skl(skeleton, path.encode())
        attach = profile.resolve_joint("righthandattach")
        camera = profile.resolve_joint("camera")
        joints = joint_table(skeleton)
        if joints[attach][1] != joints[camera][1]:
            raise ValueError("First-person camera and attachment must share a parent")
        bind = bind_pose(skeleton)
        base_q, base_t = bind[attach]
        r, t = sample(idle)[0]
        idle_q, idle_t = tuple(r.get(attach, base_q)), tuple(t.get(attach, base_t))
        camera_q, camera_t = bind[camera]
        inverse = (-idle_q[0], -idle_q[1], -idle_q[2], idle_q[3])
        delta = [a - b for a, b in zip(camera_t, idle_t)]
        # md6Def prop tag rotations are parsed as idQuat, whose ToMat3() is the
        # transpose of standard column-vector quat_matrix(q). Store the conjugate
        # of inverse(idle_q) * camera_q so R_attach @ idQuat(mount_q).ToMat3() == R_camera.
        rel_q = qmul(inverse, camera_q)
        mount_q = (-rel_q[0], -rel_q[1], -rel_q[2], rel_q[3])
        return cls(profile, attach, base_q, base_t, idle_q, idle_t,
                   tuple(mount_q), tuple(quat_matrix(inverse) @ delta), custom_hands_only)

    @property
    def hidden_tracks(self):
        return _HIDDEN if self.custom_hands_only else {}

    def stationary(self, count, fps):
        return build_player_clip(self.profile, count, fps=fps, const_rotations={self.joint: self.idle_q},
                                 const_translations={self.joint: self.idle_t, **self.hidden_tracks})

    def moving(self, body, *, align_start=False):
        """Keep the game's attachment track at its original frame rate."""
        frames = sample(body)
        fps = AnimBlob(parse_container(body)["blob"], ">").h["frameRate"]
        q = [r.get(self.joint, self.base_q) for r, _ in frames]
        t = [v.get(self.joint, self.base_t) for _, v in frames]
        if align_start:
            # Apply only the stock idle's change from its initial pose. The
            # imported model's hip/ADS state already locates its own sights.
            q0 = q[0]
            inverse = (-q0[0], -q0[1], -q0[2], q0[3])
            delta = [qmul(rot, inverse) for rot in q]
            origin = [a - b for a, b in zip(self.idle_t, t[0])]
            t = [quat_matrix(rot) @ origin + pos for rot, pos in zip(delta, t)]
            q = [qmul(rot, self.idle_q) for rot in delta]
        return build_player_clip(self.profile, len(frames), fps=fps,
                                 rotations={self.joint: q}, translations={self.joint: t},
                                 const_translations=self.hidden_tracks)
