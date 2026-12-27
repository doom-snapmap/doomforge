"""Carry a Dark Ages first-person performance onto the native 2016 player skeleton."""

import math

from mounts.sdk.doom2016.anim import anim_tracks, limbs
from mounts.sdk.doom2016.model import rig2016, skeleton_edit
from mounts.sdk.doom2016.units import UNITS_PER_METRE


PLAYER_SKELETON = "md6/player/human/base/assets/mesh/marine.md6skl"


def _joint_pairs(source, target, camera):
    pairs = {"origin": "origin", "camera": camera, "align": "align", "melee_impact": "melee_impact",
             "hips": "hips_part01_md", "spine": "spine_part01_md", "spine1": "spine_part03_md",
             "spine2": "spine_part05_md", "worldpropattach": "propworld_part03_md"}
    for side, suffix in (("left", "lf"), ("right", "rt")):
        arm = {"hand": "arm_hand", "arm": "arm_upper", "forearm": "arm_lower", "shoulder": "arm_clavicle",
               "forearmroll": "arm_rolllowerpin1", "forearmroll2": "arm_rolllowerpin2",
               "upleg": "leg_upper", "leg": "leg_lower", "foot": "leg_foot", "toebase": "leg_ball",
               "handprop": "weapon_part01", "handattach": "arm_hand"}
        for host, joint in arm.items():
            pairs[side + host] = joint + "_" + suffix
        for finger in ("thumb", "index", "middle", "ring", "pinky"):
            for part in range(1, 4):
                # Dark Ages includes a metacarpal on each non-thumb finger.
                segment = part if finger == "thumb" else part + 1
                pairs[f"{side}hand{finger}{part}"] = f"{finger}_part{segment:02}_{suffix}"
            if finger != "thumb":
                pairs[f"{side}hand{finger}root"] = f"{finger}_part01_{suffix}"
    indices = {name.lower(): i for i, name in enumerate(source.joint_names)}
    # The first-person rig moves its arms independently of the spine. The host's
    # separate shoulder_body and arm_body joints belong to the armor torso.
    return {i: indices[pairs[name.lower()]] for i, (name, _) in enumerate(target)
            if name.lower() in pairs and pairs[name.lower()] in indices}


def _source_frames(source, clip):
    base_t = [tuple(UNITS_PER_METRE*v for v in t) for t in source.translations]
    for rr, tt in anim_tracks.sample(clip):
        yield limbs.model_pose(source.parents, [rr.get(j, q) for j, q in enumerate(source.rotations)],
                               [tt.get(j, t) for j, t in enumerate(base_t)])


def _observer_frames(source, frames):
    names = {name.lower():j for j,name in enumerate(source.joint_names)}
    if not {"torso_chest_md","spine_part05_md","hips_part01_md"} <= names.keys():
        return frames,None
    chest,spine,hips = (names[n] for n in ("torso_chest_md","spine_part05_md","hips_part01_md"))
    body = {hips}
    for j,p in enumerate(source.parents):
        if p in body:
            body.add(j)
    if chest in body or spine not in body:
        return frames,None
    bt,bq = limbs.model_pose(source.parents,source.rotations,
                             [tuple(v*UNITS_PER_METRE for v in t) for t in source.translations])
    inv = limbs._conj(bq[chest])
    offset = limbs._rot(inv,limbs._sub(bt[spine],bt[chest]))
    orientation = rig2016.qmul(inv,bq[spine])

    def connected():
        for t,q in frames:
            # An observer sees a connected body. Carry its original leg pose along
            # with the independent first-person chest that drives both shoulders.
            origin = tuple(a+b for a,b in zip(t[chest],limbs._rot(q[chest],offset)))
            rotation = rig2016.qmul(rig2016.qmul(q[chest],orientation),limbs._conj(q[spine]))
            anchor = t[spine]
            for j in body:
                t[j] = tuple(a+b for a,b in zip(origin,limbs._rot(rotation,limbs._sub(t[j],anchor))))
                q[j] = rig2016.qmul(rotation,q[j])
            yield t,q
    return connected(),source.joint_names[chest]


def carry(clip, source, target, *, camera_joint=None, skeleton_name=PLAYER_SKELETON):
    table = skeleton_edit.joint_table(target)
    bind = skeleton_edit.bind_pose(target)
    parents = [p for _, p in table]
    names = [name.lower() for name, _ in table]
    mapping = _joint_pairs(source, table, (camera_joint or "").lower())
    essentials = ("lefthand", "righthand", "camera") if camera_joint else ("lefthand", "righthand", "hips")
    if not all(names.index(n) in mapping for n in essentials):
        raise ValueError("The execution rig lacks a camera or wrist required by the stock player")
    _, target_q = limbs.model_pose(parents, [q for q,_ in bind], [t for _,t in bind])
    _, source_q = limbs.model_pose(source.parents, source.rotations, source.translations)
    # Retain each target bone's skin axes. The motion and placement are in common model space.
    basis = {j: rig2016.qmul(limbs._conj(source_q[s]), target_q[j]) for j,s in mapping.items()}
    if camera_joint:
        basis[names.index("camera")] = (0., 0., 0., 1.)
    tracks_q, tracks_t = {j: [] for j in mapping}, {j: [] for j in mapping}
    desired = []
    root = (0., 0., 0.), (0., 0., 0., 1.)
    frames, observer_anchor = _source_frames(source,clip), None
    if not camera_joint:
        frames,observer_anchor = _observer_frames(source,frames)
    for st, sq in frames:
        posed = []
        for j, (_, parent) in enumerate(table):
            pt, pq = posed[parent] if parent >= 0 else root
            if j in mapping:
                src = mapping[j]
                wt, wq = st[src], rig2016.qmul(sq[src], basis[j])
                iq = limbs._conj(pq)
                tracks_t[j].append(limbs._rot(iq, limbs._sub(wt, pt)))
                tracks_q[j].append(limbs._norm(rig2016.qmul(iq, wq)))
            else:
                lq, lt = bind[j]
                wt = tuple(x+y for x,y in zip(pt, limbs._rot(pq, lt)))
                wq = rig2016.qmul(pq, lq)
            posed.append((wt,wq))
        desired.append({n: posed[names.index(n)] for n in essentials})
    crc = skeleton_edit._parse(target)["crc"]
    shell = anim_tracks.retarget(clip, {}, skeleton_name.encode(), crc)
    body = anim_tracks.rebuild(shell, tracks_q, tracks_t)
    body = body[:8] + target[4:8] + body[12:]
    body, rig = limbs.rig_tracks(body, target)
    errors = {n: {"position_units": 0., "orientation_degrees": 0.} for n in essentials}
    for frame, (rr, tt) in enumerate(anim_tracks.sample(body)):
        wt, wq = limbs.model_pose(parents, [rr.get(j,q) for j,(q,_) in enumerate(bind)],
                                  [tt.get(j,t) for j,(_,t) in enumerate(bind)])
        for n, error in errors.items():
            j, (want_t, want_q) = names.index(n), desired[frame][n]
            dot = min(1., abs(sum(x*y for x,y in zip(wq[j], want_q))))
            error["position_units"] = max(error["position_units"], math.dist(wt[j],want_t))
            error["orientation_degrees"] = max(error["orientation_degrees"], math.degrees(2*math.acos(dot)))
    return body, {"skeleton": skeleton_name, "parent_check": crc, "camera_source_joint": camera_joint,
                  "observer_body_anchor": observer_anchor,
                  "source_joints": len(source.parents), "target_joints": len(table), "anatomical_bindings": len(mapping),
                  "frame_count": len(desired), "joint_errors": errors, "native_limb_rigs": rig}
