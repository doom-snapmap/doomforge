"""Bake source model-space poses onto the DOOM 2016 native limb rigs."""

import math
from typing import Sequence

from mounts.sdk.doom2016.anim import anim_tracks as AT
from mounts.sdk.doom2016.model import rig2016, skeleton_edit as SE


def _rot(q, v):
    x, y, z, w = q
    cx, cy, cz = y * v[2] - z * v[1] + w * v[0], z * v[0] - x * v[2] + w * v[1], x * v[1] - y * v[0] + w * v[2]
    return (v[0] + 2 * (y * cz - z * cy), v[1] + 2 * (z * cx - x * cz), v[2] + 2 * (x * cy - y * cx))


def _norm(q):
    n = math.sqrt(sum(c * c for c in q)) or 1.0
    return tuple(c / n for c in q)


def _conj(q):
    return (-q[0], -q[1], -q[2], q[3])


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def model_pose(parents: Sequence[int], local_q: Sequence, local_t: Sequence):
    """Model-space translation and quaternion of every joint, composed as the engine composes them
    (FUN_141713390: a child's translation is turned by its parent's quaternion; scale is not applied)."""
    mt, mq = [None] * len(parents), [None] * len(parents)
    for j, p in enumerate(parents):
        q = _norm(local_q[j])
        if p < 0:
            mt[j], mq[j] = tuple(local_t[j]), q
        else:
            r = _rot(mq[p], local_t[j])
            mt[j] = (mt[p][0] + r[0], mt[p][1] + r[1], mt[p][2] + r[2])
            mq[j] = rig2016.qmul(mq[p], q)
    return mt, mq


# ------------------------------------------------------------------ the game skeleton's rigs
# DOOM 2016 gives a skeleton its limb rigs at load by joint name (VK 13954591): the legs (FUN_1417190b0;
# doomforge.doom2016.model.rig2016) and the arms (FUN_141719dc0, names from FUN_14171c150 and the "LeftArm",
# "LeftForeArm", "LeftHand", "lefthandattach" lookups): for each side whose skeleton has the arm joints, the hand
# attach and the rig joints, a two-bone job (FUN_141a23600 -> the leg rig's own bake FUN_141a23460 / FUN_141a26ce0)
# solves rig_arm_<side>_root (upper end) and rig_arm_<side>_hinge (elbow) so the hand reaches
# rig_arm_<side>_target, swivelled by rig_arm_<side>_pole; then the hinge is copied to the forearm and its roll
# joints and the root to the arm (FUN_141a23320, FUN_141a23070).  So the arm joints a clip animates are replaced by
# the rig's solve: a clip whose root and hinge stay at their base pose (the model origin) draws its arms from the
# floor.  Stock player clips animate the targets, roots and poles and no arm, forearm or leg joint (290 of 290 first-
# person kill clips read).
ARM_LIMBS = {side: ((f"{side}Arm", f"{side}ForeArm", f"{side}Hand"),
                    {"root": f"rig_arm_{side.lower()}_root", "hinge": f"rig_arm_{side.lower()}_hinge",
                     "target": f"rig_arm_{side.lower()}_target", "pole": f"rig_arm_{side.lower()}_pole"})
             for side in ("Left", "Right")}
LEG_LIMBS = {side: ((f"{side}UpLeg", f"{side}Leg", f"{side}Foot"),
                    {"target": f"rig_leg_{side.lower()}_target", "pole": f"rig_leg_{side.lower()}_pole"})
             for side in ("Left", "Right")}


def rig_tracks(clip: bytes, skeleton: bytes) -> tuple[bytes, dict]:
    """``clip`` (on the game's ``skeleton``) with the tracks of the skeleton's rig joints that make 2016's limb rigs
    reproduce the clip's own limbs: each target is the limb end's transform under the target's parent, an arm's
    root is the arm joint's transform under the root's parent, each pole is the swivel about the root-to-target
    axis that brings the solved upper joint to the posed one (the native leg rig uses the same solve).  A rig joint the clip already animates, a limb the skeleton lacks or an
    additive clip is left as it is.  The report gives, per limb, how far the solve of the written tracks lies from
    the clip's own joints (elbow or knee and hand or foot in units, the upper joint in degrees)."""
    from mounts.sdk.doom2016.anim.anim_frames import AnimBlob
    from mounts.sdk.doom2016.anim.anim_r1 import parse_container

    table = SE.joint_table(skeleton)
    names = {n.lower(): i for i, (n, _p) in enumerate(table)}
    parents = [p for _n, p in table]
    bind = SE.bind_pose(skeleton)
    bq, bt = [q for q, _t in bind], [t for _q, t in bind]
    blob = parse_container(clip)["blob"]
    anim = AnimBlob(blob, ">")
    report: dict = {"limbs": {}}
    if int.from_bytes(blob[0x0E:0x10], "big") & 1:
        report["skipped"] = "an additive clip"
        return clip, report
    animated = set().union(*map(set, anim.maps.values()))
    limbs = []
    for kind, table_ in (("arm", ARM_LIMBS), ("leg", LEG_LIMBS)):
        for side, (chain, rig) in table_.items():
            idx = [names.get(n.lower()) for n in chain]
            rj = {k: names.get(v) for k, v in rig.items()}
            if None in idx or None in rj.values() or any(rj[k] in animated for k in ("target", "pole") + (
                    ("root",) if kind == "arm" else ())):
                continue
            u, l, f = idx
            limbs.append({"kind": kind, "side": side, "chain": idx, "rig": rj,
                          # the job's parent: the root's parent for an arm (FUN_141719dc0), the thigh's for a leg
                          "parent": parents[rj["root"]] if kind == "arm" else parents[u]})
    if not limbs:
        report["skipped"] = "the skeleton has no limb rig the clip leaves to its base pose"
        return clip, report
    mt0, mq0 = model_pose(parents, bq, bt)
    for limb in limbs:
        u, l, f = limb["chain"]
        limb["proto"] = rig2016.bake(mt0, mq0, limb["parent"], u, l, f)
    frames = AT.sample(clip)
    rot: dict[int, list] = {}
    trans: dict[int, list] = {}
    worst = {f"{lb['kind']}_{lb['side'].lower()}": {"middle": 0.0, "end": 0.0, "upper_deg": 0.0} for lb in limbs}

    def local(mt, mq, joint, parent):
        inv = _conj(mq[parent])
        return _rot(inv, _sub(mt[joint], mt[parent])), _norm(rig2016.qmul(inv, mq[joint]))

    for rr, tt in frames:
        lq = [rr.get(j, bq[j]) for j in range(len(parents))]
        lt = [tt.get(j, bt[j]) for j in range(len(parents))]
        mt, mq = model_pose(parents, lq, lt)
        for limb in limbs:
            u, l, f = limb["chain"]
            rj = limb["rig"]
            root_pos = mt[u]
            ax = _sub(mt[f], root_pos)
            n = math.sqrt(sum(c * c for c in ax)) or 1.0
            ax = tuple(c / n for c in ax)
            q0 = rig2016.evaluate(limb["proto"], root_pos, mq[limb["parent"]], mt[f], mq[f], 0.0, 1.0)["upleg_q"]
            d = rig2016.qmul(mq[u], _conj(q0))
            theta = 2 * math.atan2(d[0] * ax[0] + d[1] * ax[1] + d[2] * ax[2], d[3])
            t_t, t_q = local(mt, mq, f, parents[rj["target"]])
            trans.setdefault(rj["target"], []).append(t_t)
            rot.setdefault(rj["target"], []).append(t_q)
            rot.setdefault(rj["pole"], []).append((math.sin(theta / 2), 0.0, 0.0, math.cos(theta / 2)))
            if "root" in rj:
                r_t, r_q = local(mt, mq, u, parents[rj["root"]])
                trans.setdefault(rj["root"], []).append(r_t)
                rot.setdefault(rj["root"], []).append(r_q)
            s = rig2016.evaluate(limb["proto"], root_pos, mq[limb["parent"]], mt[f], mq[f],
                                 math.sin(theta / 2), math.cos(theta / 2))
            w = worst[f"{limb['kind']}_{limb['side'].lower()}"]
            w["middle"] = max(w["middle"], math.dist(s["leg_t"], mt[l]))
            w["end"] = max(w["end"], math.dist(s["foot_t"], mt[f]))
            dot = abs(sum(a * b for a, b in zip(s["upleg_q"], mq[u])))
            w["upper_deg"] = max(w["upper_deg"], math.degrees(2 * math.acos(min(1.0, dot))))
    report["limbs"] = {k: {kk: round(vv, 4) for kk, vv in v.items()} for k, v in worst.items()}
    report["rig_joints_written"] = sorted(table[j][0] for j in set(rot) | set(trans))
    return AT.rebuild(clip, rot, trans), report
