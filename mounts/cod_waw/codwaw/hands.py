"""T4 viewmodel landmarks and shared camera-space pose sampling."""
import numpy as np

from mounts.cod_waw.codwaw.model import UNITS_PER_INCH, VIEW_ANCHORS
from mounts.sdk.doom2016.weapon.retarget import Arm, HandsPoseRetargeter, quaternions

SIDES = {"left": "le", "right": "ri"}
DIGITS = ("thumb", "index", "mid", "ring", "pinky")


def arm_chains(model):
    # All three mounted view rigs weight 0..2. The unweighted 3 is the tip.
    index = model.names.index
    points = model.bind[:, :3, 3]
    arms = {}
    for side, suffix in SIDES.items():
        ids = np.array([[index(f"j_{d}_{suffix}_{k}") for k in range(4)] for d in DIGITS])
        arms[side] = Arm(index("j_shoulder_" + suffix), index("j_elbow_" + suffix),
                         index("j_wrist_" + suffix), ids[:, :3], points[ids[:, 3]])
    return arms


def matrices(q):
    """Vectorized xyzw rotations for the entire XAnim."""
    x, y, z, w = np.moveaxis(q, -1, 0)
    return np.stack((1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w),
                     2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w),
                     2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)), -1).reshape(q.shape[:-1] + (3, 3))


class ViewHands:
    def __init__(self, model, skeleton, carrier):
        self.solver = HandsPoseRetargeter(skeleton, carrier, arm_chains(model),
                                           model.bind[:, :3, :3], model.bind[:, :3, 3])
        self.model = model
        if model.names[0] != "tag_view" or not np.allclose(model.bind[0], np.eye(4), atol=1e-5):
            raise ValueError("Expected T4 viewmodel in tag_view coordinates")
        local = model.bind.copy()
        local[1:] = np.linalg.inv(model.bind[list(model.parents[1:])]) @ model.bind[1:]
        self.local_q = quaternions(local[:, :3, :3])
        self.local_t = local[:, :3, 3] * UNITS_PER_INCH

    def pose(self, n, tracks):
        """One XAnim sample for both trees, after ADS selection and synthetic sprint."""
        count = len(self.model.names)
        q = np.broadcast_to(self.local_q, (n, count, 4)).copy()
        p = np.broadcast_to(self.local_t, (n, count, 3)).copy()
        for kind, dst in (("rotations", q), ("translations", p)):
            for key in ("const_" + kind, kind):
                for j, values in tracks[key].items():
                    if j < count:
                        dst[:, j] = values
        r = matrices(q)
        for j, parent in enumerate(self.model.parents[1:], 1):
            p[:, j] = p[:, parent] + (r[:, parent] @ p[:, j, :, None])[..., 0]
            r[:, j] = r[:, parent] @ r[:, j]
        # Rebase only the anchor locals. Gun parts and the knife stay under
        # their authored parent, including every relative translation delta.
        inv = r[:, 0].transpose(0, 2, 1)
        for name in VIEW_ANCHORS:
            j = self.model.names.index(name)
            tracks["const_rotations"].pop(j, None)
            tracks["const_translations"].pop(j, None)
            tracks["rotations"][j] = quaternions(inv @ r[:, j])
            tracks["translations"][j] = (inv @ (p[:, j] - p[:, 0])[..., None])[..., 0]
        return self.solver.grips(r, p)
