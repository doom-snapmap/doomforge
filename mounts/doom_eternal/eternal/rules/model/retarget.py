"""An Eternal clip carried onto a DOOM 2016 skeleton of the game's own, by joint name.

Rule (keyed on the clip's Eternal skeleton name and the two skeletons' joint tables): a clip that plays on an
Eternal skeleton the mod does not carry, where DOOM 2016 ships a skeleton under the same name, is written for that
2016 skeleton.  Each joint's tracks go to the 2016 joint of the same name (compared without case: Eternal writes
``RightHand``, 2016 ``righthand``); a joint 2016's skeleton does not have loses its tracks; a 2016 joint the clip
has no track for keeps its base pose, as for any joint a clip does not animate.  The values are the clip's own
(converted to 2016 units by the transcoder), so root motion, the start and end deltas and the camera joint are
carried exactly.  The clip names the 2016 skeleton and carries its parent-table check word.

Evidence (read, 2026-11-16, work/GK): Eternal's ``md6/player/human/base/assets/mesh/marine.md6skl`` (92 joints) and
2016's skeleton of the same name (91 joints, the same table as ``mp.md6skl`` and ``arms.md6skl``, check word 8090)
share 79 joints by name, in the same order and with the same parents; every one of 2016's 856 player sync clips
names that skeleton and carries that word.  Checked on the seven player kill clips of one demon: the model-space
camera, hands and root agree with the source clip on Eternal's skeleton (doomforge/eternal/rules/sync/tests/test_doomforge_sync_rules.py).
Grade: read (format and joint tables), inferred (that the engine plays the carried clip as it plays a stock one;
the live check is the camera and hands following the kill).
"""

from __future__ import annotations

import math
from typing import Sequence

from mounts.sdk.doom2016.anim import anim_tracks as AT
from mounts.sdk.doom2016.anim.limbs import ARM_LIMBS, LEG_LIMBS, rig_tracks
from mounts.sdk.doom2016.model import skeleton_edit as SE


def joint_map(eternal_joints: Sequence[str], joints_2016: Sequence[str]) -> dict[int, int]:
    """Eternal joint index -> 2016 joint index of the same name (case-insensitive)."""
    index = {}
    for i, name in enumerate(joints_2016):
        index.setdefault(name.lower(), i)
    return {i: index[n.lower()] for i, n in enumerate(eternal_joints) if n.lower() in index}


def carry(
    clip_2016_form: bytes,
    eternal_skeleton: bytes,
    skeleton_2016: bytes,
    skeleton_name: str,
    *,
    promote_origin_to_root: bool = False,
) -> tuple[bytes, dict]:
    """``clip_2016_form``: the Eternal clip through the transcoder (2016 container, 2016 units, Eternal joint
    indices); ``eternal_skeleton``: Eternal's skeleton converted to 2016's cooked form; ``skeleton_2016``: the
    game's cooked skeleton named ``skeleton_name``.  Returns the clip for the game's skeleton and a report."""
    from mounts.sdk.doom2016.anim.anim_frames import AnimBlob
    from mounts.sdk.doom2016.anim.anim_r1 import parse_container

    e_names = [n for n, _p in SE.joint_table(eternal_skeleton)]
    g_table = SE.joint_table(skeleton_2016)
    g_names = [n for n, _p in g_table]
    mapping = joint_map(e_names, g_names)
    used: set[int] = set()
    blob = AnimBlob(parse_container(clip_2016_form)["blob"], ">")
    for joints in blob.maps.values():
        used.update(joints)
    # DOOM Eternal 1P chainsaw sync clips animate joint 0 ('origin') and leave joint 1 ('root')
    # untracked; DOOM 2016's idSyncEntity::PlaceParticipantAtStart places the helper at its
    # attachJoint and renders joint 1 ('root') while ignoring joint 0 ('origin'). Promoting
    # origin -> root locks the 1P chainsaw cleanly into the player's hands on every frame.
    promoted = False
    if (
        promote_origin_to_root
        and 0 in used
        and 1 not in used
        and len(e_names) > 1
        and len(g_names) > 1
        and e_names[0].lower() == "origin"
        and g_names[1].lower() == "root"
    ):
        mapping = {k: (1 if k == 0 else v) for k, v in mapping.items() if k != 1}
        promoted = True
    check = SE._parse(skeleton_2016)["crc"]
    body = AT.retarget(clip_2016_form, mapping, skeleton_name.encode("utf-8"), check)
    # the skeleton's own timestamp, as every stock clip of it carries (not enforced at retail; fidelity only)
    body = body[:8] + skeleton_2016[4:8] + body[12:]
    body, rig = rig_tracks(body, skeleton_2016)
    return body, {
        "skeleton": skeleton_name,
        "check_word": check,
        "joints_shared": len(mapping),
        "origin_promoted_to_root": promoted,
        # a clip may index joints past the shipped skeleton's table (built on a later revision of it that appended
        # joints: three of one demon's 17 player clips animate joint 95 of a 92-joint skeleton, and 75 of their 90
        # translation tracks below 92 hold the shipped skeleton's base values, so the shared indices agree; read):
        # such a track has no name to carry it by and is dropped like any joint 2016's skeleton lacks
        "tracks_dropped": sorted(e_names[j] if j < len(e_names) else f"joint {j} (past the shipped skeleton's {len(e_names)})"
                                 for j in used if j not in mapping),
        "joints_without_tracks": sorted(g_names[j] for j in set(range(len(g_names))) - {mapping[u] for u in used if u in mapping}
                                        - {g_names.index(n) for n in rig.get("rig_joints_written", [])}),
        "rig": rig,
    }


# ------------------------------------------------------------------ the numerical check
def _qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)


def _rot(q, v):
    x, y, z, w = q
    p = (v[0], v[1], v[2], 0.0)
    r = _qmul(_qmul(q, p), (-x, -y, -z, w))
    return r[:3]


def model_space(clip: bytes, skeleton: bytes, frames: Sequence[int]) -> list[list[tuple[float, float, float]]]:
    """Model-space joint positions of ``clip`` on ``skeleton`` at ``frames``: each joint's local rotation and
    translation is its track's value, else the skeleton's base pose, composed down the parent table (quaternions
    x, y, z, w; the same composition on both sides of a comparison)."""
    table = SE.joint_table(skeleton)
    bind = SE.bind_pose(skeleton)
    samples = AT.sample(clip)
    out = []
    for f in frames:
        rots, trans = samples[f]
        world: list[tuple[tuple, tuple]] = []
        for j, (_name, parent) in enumerate(table):
            q = tuple(rots.get(j, bind[j][0]))
            t = tuple(trans.get(j, bind[j][1]))
            n = math.sqrt(sum(c * c for c in q)) or 1.0
            q = tuple(c / n for c in q)
            if 0 <= parent < j:
                pq, pt = world[parent]
                wt = tuple(pt[k] + _rot(pq, t)[k] for k in range(3))
                world.append((_qmul(pq, q), wt))
            else:
                world.append((q, t))
        out.append([w[1] for w in world])
    return out


def compare(source: bytes, eternal_skeleton: bytes, carried: bytes, skeleton_2016: bytes, joints: Sequence[str],
            frames: Sequence[int]) -> float:
    """The largest distance (2016 units) between a named joint's model-space position from the source clip on
    Eternal's skeleton and from the carried clip on the 2016 skeleton, over ``frames``."""
    e_names = [n.lower() for n, _p in SE.joint_table(eternal_skeleton)]
    g_names = [n.lower() for n, _p in SE.joint_table(skeleton_2016)]
    a = model_space(source, eternal_skeleton, frames)
    b = model_space(carried, skeleton_2016, frames)
    worst = 0.0
    for fa, fb in zip(a, b):
        for name in joints:
            pa, pb = fa[e_names.index(name.lower())], fb[g_names.index(name.lower())]
            worst = max(worst, math.dist(pa, pb))
    return worst


__all__ = ["carry", "compare", "joint_map", "model_space"]
