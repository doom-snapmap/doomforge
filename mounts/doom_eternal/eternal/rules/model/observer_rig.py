"""Retarget the authored external player performance to 2016's multiplayer body."""

from mounts.sdk.doom2016.anim import anim_tracks
from mounts.sdk.doom2016.model import rig2016, skeleton_edit
from mounts.doom_eternal.eternal.rules.animation.legrig import _conj, _norm, _rot, _sub, model_pose
from mounts.doom_eternal.eternal.rules.model import retarget

SOURCE = "md6/characters/humans/male/base/assets/mesh/doom_marine_3p.md6skl"
DEST = "md6/characters/humans/mp_male/assets/mesh/mp_uac_striker.md6skl"


def joint_names():
    pairs = {"origin": "origin", "align": "align", "hips_part01_md": "hips",
             "spine_part01_md": "spine", "spine_part02_md": "spine1",
             "spine_part03_md": "spine2", "spine_part05_md": "spine3",
             "neck_part01_md": "neck", "head_part01_md": "head", "jaw_part01_md": "jaw_center"}
    for side, suffix in (("left", "lf"), ("right", "rt")):
        for source, target in (("arm_clavicle", "shoulder"), ("arm_upper", "arm"),
                               ("rollarmupper_pin1", "armroll"), ("arm_lower", "forearm"),
                               ("rollarmlower_pin2", "forearmroll"), ("arm_hand", "hand"),
                               ("leg_upper", "upleg"), ("leg_lower", "leg"), ("leg_foot", "foot"),
                               ("leg_ball", "toebase")):
            pairs[f"{source}_{suffix}"] = side + target
        for finger in ("thumb", "index", "middle", "ring", "pinky"):
            for n in range(1, 4):
                pairs[f"{finger}_part0{n}_{suffix}"] = f"{side}hand{finger}{n}"
        pairs[f"weapon_part01_{suffix}"] = "weapon_" + side
    return pairs


def _sum(a, b):
    return tuple(x + y for x, y in zip(a, b))


def _skeleton(data):
    joints = skeleton_edit.joint_table(data)
    pose = skeleton_edit.bind_pose(data)
    rotations, positions = zip(*pose)
    parents = [parent for _, parent in joints]
    return {name.lower(): i for i, (name, _) in enumerate(joints)}, parents, rotations, positions


def carry(clip, source_skeleton, dest_skeleton):
    src, sp, sq, st = _skeleton(source_skeleton)
    dst, dp, dq, dt = _skeleton(dest_skeleton)
    mapping = {dst[t]: src[s] for s, t in joint_names().items()}
    sbase, sbasis = model_pose(sp, sq, st)
    dbase, dbasis = model_pose(dp, dq, dt)
    rotations = {j: [] for j in mapping}
    positions = {j: [] for j in mapping}
    for fr, ft in anim_tracks.sample(clip):
        spos, sb = model_pose(sp, [fr.get(i, q) for i, q in enumerate(sq)],
                             [ft.get(i, t) for i, t in enumerate(st)])
        world_q, world_t = [], []
        for j, parent in enumerate(dp):
            if j in mapping:
                i = mapping[j]
                delta = rig2016.qmul(sb[i], _conj(sbasis[i]))
                q = _norm(rig2016.qmul(delta, dbasis[j]))
                t = _sum(spos[i], _rot(delta, _sub(dbase[j], sbase[i])))
                inv = _conj(world_q[parent]) if parent >= 0 else None
                rotations[j].append(_norm(rig2016.qmul(inv, q)) if inv else q)
                positions[j].append(_rot(inv, _sub(t, world_t[parent])) if inv else t)
            elif parent >= 0:
                q = rig2016.qmul(world_q[parent], dq[j])
                t = _sum(world_t[parent], _rot(world_q[parent], dt[j]))
            else:
                q, t = dq[j], dt[j]
            world_q.append(q)
            world_t.append(t)
    crc = skeleton_edit._parse(dest_skeleton)["crc"]
    base = anim_tracks.retarget(clip, {i: j for j, i in mapping.items()}, DEST.encode(), crc, channels="SU")
    result = anim_tracks.rebuild(base, rotations, positions)
    result, rig = retarget.rig_tracks(result, dest_skeleton)
    result = result[:8] + dest_skeleton[4:8] + result[12:]
    return result, {"skeleton": DEST, "check_word": crc, "joints_mapped": len(mapping), "rig": rig}
