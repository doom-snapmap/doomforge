"""Fit a Dark Ages creature to the acting skeleton in a 2016 synchronized performance."""

import numpy as np

from mounts.sdk.doom2016.anim import anim_tracks, limbs
from mounts.sdk.doom2016.model import rig2016, skeleton_edit


def _landmarks(donor_names=()):
    pairs = {"origin": "origin", "hips_part01_md": "hips", "spine_part01_md": "spine",
             "spine_part02_md": "spine1", "spine_part03_md": "spine2", "spine_part05_md": "spine3",
             "neck_part01_md": "neck", "head_part01_md": "head", "jaw_part01_md": "jaw"}
    for i in range(1, 4):
        pairs[f"tongue_part{i:02}_md"] = f"tongue{i}"
    use_flying_arms = "leftarm" not in donor_names and ("leftclavical" in donor_names or "leftelbow" in donor_names)
    arms = (("arm_clavicle", "clavical"), ("arm_upper", "shoulder"), ("arm_lower", "elbow"), ("arm_hand", "wrist")) \
        if use_flying_arms else \
        (("arm_clavicle", "shoulder"), ("arm_upper", "arm"), ("arm_lower", "forearm"), ("arm_hand", "hand"))
    legs = (("leg_upper", "upleg"), ("leg_middle", "leg"), ("leg_lower", "foot"), ("leg_foot", "toebase"),
            ("leg_ball", "footmiddle1"), ("leg_toe", "footmiddle2"))
    for side, suffix in (("left", "lf"), ("right", "rt")):
        for part, host in (*arms, *legs):
            pairs[part+"_"+suffix] = side+host
    return pairs


def _rotation(a, b):
    a, b = np.asarray(a), np.asarray(b)
    a, b = a/np.linalg.norm(a), b/np.linalg.norm(b)
    cross = np.cross(a, b)
    dot = float(np.dot(a, b))
    if dot < -0.999999:
        axis = np.cross(a, np.eye(3)[np.argmin(np.abs(a))])
        return (*tuple(axis / np.linalg.norm(axis)), 0.)
    return limbs._norm((*cross, 1. + dot))


def _bind(skeleton):
    table = skeleton_edit.joint_table(skeleton)
    local = skeleton_edit.bind_pose(skeleton)
    t, q = limbs.model_pose([p for _, p in table], [r for r, _ in local], [x for _, x in local])
    return table, local, t, q


class UnsupportedAnatomy(ValueError):
    pass


class Fit:
    def __init__(self, creature, donor, *, duplicate_prefix=None):
        self.creature, self.local, ct, cq = _bind(creature)
        self.donor, self.donor_local, dt, dq = _bind(donor)
        self.donor_t, self.donor_q = dt, dq
        ci = {n: i for i, (n, _) in enumerate(self.creature)}
        di = {n: i for i, (n, _) in enumerate(self.donor)}
        pairs = _landmarks(di)
        self.anchors = {ci[n]: di[h] for n, h in pairs.items() if n in ci and h in di}
        arms = {"leftarm", "rightarm"} if "leftarm" in di else {"leftshoulder", "rightshoulder"}
        legs = {"leftleg", "rightleg"} if {"leftleg", "rightleg"} <= di.keys() else set()
        required = {"origin", "hips", "head"} | arms | legs
        missing = sorted(required-{self.donor[d][0] for d in self.anchors.values()})
        if missing or 0 not in self.anchors:
            raise UnsupportedAnatomy("Missing shared execution landmarks: "+", ".join(missing or ["root"]))
        self.drivers, self.bases, self.centers = [], [], []
        self.creature_t, self.creature_q = ct, cq
        for j, (name, parent) in enumerate(self.creature):
            natural = name.removeprefix(duplicate_prefix) if duplicate_prefix else name
            original = ci.get(natural, j)
            if original != j:
                driver, basis, center = self.drivers[original], self.bases[original], self.centers[original]
            elif j in self.anchors:
                driver = self.anchors[j]
                # Align the shaft to the donor's next anatomical landmark. A limb end keeps its parent's twist.
                children = [(i, self.anchors[i]) for i in self.anchors
                            if self.creature[i][1] == j and self.donor[self.anchors[i]][1] == driver
                            and np.linalg.norm(np.subtract(ct[i],ct[j])) > 1.]
                limb = name.startswith(("arm_", "leg_"))
                basis = self.bases[parent] if parent >= 0 and limb else (0.,0.,0.,1.)
                if limb and len(children) == 1:
                    child, other = children[0]
                    basis = _rotation(np.subtract(ct[child],ct[j]), np.subtract(dt[other],dt[driver]))
                center = dt[driver]
            else:
                driver, basis = self.drivers[parent], self.bases[parent]
                offset = limbs._rot(basis, limbs._sub(ct[j],ct[parent]))
                center = np.add(self.centers[parent], offset)
            self.drivers.append(driver)
            self.bases.append(basis)
            self.centers.append(center)
        self.bone_axes = [rig2016.qmul(limbs._conj(dq[d]),rig2016.qmul(b,cq[j]))
                          for j,(d,b) in enumerate(zip(self.drivers,self.bases))]
        self.offsets = [limbs._rot(limbs._conj(dq[d]), limbs._sub(c,dt[d])) for c,d in zip(self.centers,self.drivers)]

    def vertices(self, positions, joints, weights):
        result = np.zeros(positions.shape)
        for j in np.unique(joints[weights > 0]):
            mask, slot = np.nonzero((joints == j) & (weights > 0))
            offset = positions[mask] - self.creature_t[j]
            q = np.asarray(self.bases[j])
            t = 2 * np.cross(q[:3], offset)
            rotated = offset + q[3]*t + np.cross(q[:3], t)
            np.add.at(result, mask, (rotated+self.centers[j])*weights[mask,slot,None])
        return result

    def frames(self, clip):
        names = {n:i for i,(n,_) in enumerate(self.donor)}
        parents = [p for _,p in self.donor]
        legs = []
        for chain, controls in limbs.LEG_LIMBS.values():
            keys = [n.lower() for n in (*chain,controls["target"],controls["pole"])]
            if all(k in names for k in keys):
                u,l,f,target,pole = [names[k] for k in keys]
                legs.append((u,l,f,target,pole,rig2016.bake(self.donor_t,self.donor_q,parents[u],u,l,f)))
        for rr, tt in anim_tracks.sample(clip):
            qs = [rr.get(j,q) for j,(q,_) in enumerate(self.donor_local)]
            ts = [tt.get(j,t) for j,(_,t) in enumerate(self.donor_local)]
            t, q = limbs.model_pose(parents,qs,ts)
            overrides = {}
            for u,l,f,target,pole,proto in legs:
                s = rig2016.evaluate(proto,t[u],q[parents[u]],t[target],q[target],qs[pole][0],qs[pole][3])
                overrides.update({u:(t[u],s["upleg_q"]), l:(s["leg_t"],s["leg_q"]), f:(s["foot_t"],s["foot_q"])})
            # The solved feet also drive the toe chains in the renderer.
            for j, p in enumerate(parents):
                if j in overrides:
                    t[j], q[j] = overrides[j]
                elif p in overrides:
                    t[j],q[j] = np.add(t[p],limbs._rot(q[p],ts[j])),rig2016.qmul(q[p],qs[j])
                    overrides[j] = t[j],q[j]
            yield t,q

    def carry(self, clip, target, target_name):
        qtracks, ttracks = {}, {}
        fixed = {}
        for j, (_,p) in enumerate(self.creature):
            if p >= 0 and self.drivers[j] == self.drivers[p]:
                inv = limbs._conj(self.bone_axes[p])
                t = limbs._rot(inv, limbs._sub(self.offsets[j],self.offsets[p]))
                q = limbs._norm(rig2016.qmul(inv,self.bone_axes[j]))
                bq,bt = self.local[j]
                fixed[j] = (q if abs(np.dot(q,bq)) < 1.-1e-10 else None,
                            t if np.linalg.norm(np.subtract(t,bt)) > 1e-5 else None)
        for dt,dq in self.frames(clip):
            for j, (_,p) in enumerate(self.creature):
                if j in fixed:
                    q,t = fixed[j]
                    if q is not None:
                        qtracks.setdefault(j,[]).append(q)
                    if t is not None:
                        ttracks.setdefault(j,[]).append(t)
                    continue
                d = self.drivers[j]
                t = np.add(dt[d], limbs._rot(dq[d],self.offsets[j]))
                q = rig2016.qmul(dq[d], self.bone_axes[j])
                if p >= 0:
                    pd = self.drivers[p]
                    pt = np.add(dt[pd],limbs._rot(dq[pd],self.offsets[p]))
                    pq = rig2016.qmul(dq[pd],self.bone_axes[p])
                    inv = limbs._conj(pq)
                    t,q = limbs._rot(inv,limbs._sub(t,pt)),rig2016.qmul(inv,q)
                ttracks.setdefault(j,[]).append(t)
                qtracks.setdefault(j,[]).append(limbs._norm(q))
        shell = anim_tracks.retarget(clip,{},target_name.encode(),skeleton_edit._parse(target)["crc"])
        result = anim_tracks.rebuild(shell,qtracks,ttracks)
        return result[:8] + target[4:8] + result[12:]
