"""An Eternal demon's leg IK, carried to DOOM 2016's leg rig.

Eternal (read in DOOMEternalx64vk 25216728).  A demon's rig decl holds an
``idRigIKComponent``: limbs (a joint chain and a surface contact joint) and a
root joint.  After the animation is blended, each limb's contact joint is
traced against the ground and the chain is solved to the animated place of
its end joint, moved by the ground's depth and tilted to its normal (instance
update 0x1419EFB70).  On a flat floor the result is the animated pose itself:
no foot is locked and nothing is held against an additive layer.  The clips
drive the leg joints forward (thigh, shin and foot rotations).

2016 (Vulkan 13954591).  The legs are solved the other way round.  A skeleton
whose joints are named LeftUpLeg, LeftLeg, LeftFoot (RightUpLeg, ...) and that
has the joints rig_leg_left_target and rig_leg_left_pole gets a rig when it is
loaded (FUN_1417190b0); every pose then has its legs solved from the hip to
the target joint (:mod:`doomforge.doom2016.model.rig2016`), and the clip's own leg
rotations are not used.  Stock clips carry no thigh, shin or foot tracks at
all: they animate the target joints (the foot's model transform under the
root joint) and the pole joints (a rotation about x: the knee's swivel).

The ground is followed by the rig's aligner (FUN_141A1F370, FUN_141A201E0): an
AI whose entityDef names a walkIKDecl gets one at spawn (FUN_1416FC110, from
the AI's animation setup at 0x140426335), built from the skeleton's joint
named Hips and its two rig target joints (FUN_141A1EC20) and the decl's
aligner fields; before the rig solves, it lowers the hips and moves and tilts
the target joints by the traced ground.  The walk IK animator proper
(idAnimator_WalkIK, the decl's legJoints) is idActor's, used by players; it
writes the same target joints.  An articulated figure drives the targets
through its bodies named body_LeftFoot and body_RightFoot (FUN_141651CC0).

So a converted demon gets 2016's leg IK when

* its limb joints and its rig root carry 2016's names and its skeleton has
  the four rig joints (:func:`plan`, :func:`skeleton`), and its base pose bends
  each knee to the side the clips bend it (:func:`bend_knees`: 2016's solve
  takes that side from the base pose);
* every clip carries the tracks of the rig joints that reproduce the clip's
  own legs (:class:`Baker`): the target is the animated foot, the pole is the
  swivel that brings the solved thigh to the animated one.  An additive clip
  carries the difference its layer makes on a reference pose;
* a walkIK decl names the legs (:func:`walk_ik_decl`), the entity names it,
  and the figure's foot bodies carry 2016's names (:func:`rename_text`).

Only limbs of three joints in one parent chain are carried (2016's solve is
two-bone). A fourth toe contact under the stock foot stays a contact.
A genuine four-bone limb keeps its forward animation.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Mapping, Sequence

from mounts.sdk.doom2016.anim.limbs import _conj, _norm, _rot, _sub, model_pose
from mounts.sdk.doom2016.model import rig2016, skeleton_edit
from mounts.sdk.doom2016.anim.anim_tracks import rebuild, retarget, sample
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.units import UNITS_PER_METRE

SIDES = ("left", "right")
CHAIN_NAMES = {"left": ("leftupleg", "leftleg", "leftfoot"), "right": ("rightupleg", "rightleg", "rightfoot")}
WAIST = "hips"                          # the aligner finds the waist by this name (FUN_141A1EC20, "Hips")
TARGET = {"left": "rig_leg_left_target", "right": "rig_leg_right_target"}
POLE = {"left": "rig_leg_left_pole", "right": "rig_leg_right_pole"}
FOOT_BODY = {"left": "body_LeftFoot", "right": "body_RightFoot"}
FOOTSTEP = {"left": "FOOTSTEP_LEFT_FOOT", "right": "FOOTSTEP_RIGHT_FOOT"}
ADDITIVE_FLAG = 1                       # md6anim header flags bit 0: the clip is a delta layer
IDENTITY = (0.0, 0.0, 0.0, 1.0)
# the rig is carried only when the median full clip's legs come back from 2016's solve this close (units, degrees):
# the first ported demon's lie 0.0015 units and 0.012 degrees off
SOLVE_KNEE_LIMIT = 2.0
SOLVE_THIGH_LIMIT = 10.0


class LegRigError(ValueError):
    """The leg rig cannot be built from the given skeleton and rig decl."""


@dataclass
class Limb:
    side: str
    joints: tuple[str, str, str]        # Eternal's names: thigh, shin, foot
    contact: str                        # Eternal's surface contact joint
    index: tuple[int, int, int] = (0, 0, 0)
    parent: int = 0
    target: int = 0
    pole: int = 0
    proto: list = field(default_factory=list)


@dataclass
class Plan:
    root: str                           # Eternal's rig root joint (the waist)
    limbs: list[Limb]
    rename: dict[str, str]              # Eternal joint name -> 2016's rig name
    add: list[tuple[str, int, int]]     # joints appended to the skeleton: (name, parent index, like index)
    skipped: list[str]                  # limbs of the rig decl that are not carried, with the reason
    knee: dict[int, tuple] = field(default_factory=dict)   # shin joint index -> its new base-pose rotation
    knee_report: dict[str, dict] = field(default_factory=dict)  # per side: the knee's bend before and after


# ----------------------------------------------------------------------------- small vector helpers
# ----------------------------------------------------------------------------- the plan
_ITEM = re.compile(r'item\[\d+\]\s*=\s*"([^"]+)"')


def rig_limbs(rig_text: str) -> tuple[str, list[tuple[list[str], str, bool, str]]]:
    """The root joint and limbs (joint chain, contact, tail flag and active group) of the
    idRigIKComponent in an Eternal rig decl's text."""
    at = rig_text.find('"idRigIKComponent"')
    if at < 0:
        raise LegRigError("the rig decl has no idRigIKComponent")
    body = rig_text[at:]
    root = re.search(r'rootJoint\s*=\s*"([^"]+)"', body)
    limbs = []
    start = body.find("limbConfigs")
    if start >= 0:
        for block in re.split(r"item\[\d+\]\s*=\s*\{", body[start:])[1:]:
            joints_at = block.find("joints")
            if joints_at < 0:
                continue
            end = block.find("}", joints_at)
            chain = _ITEM.findall(block[joints_at:end])
            contact = re.search(r'surfaceContactJoint\s*=\s*"([^"]+)"', block)
            tail = re.search(r"isTail\s*=\s*true", block) is not None
            group = re.search(r'activeGroup\s*=\s*"([^"]+)"', block)
            limbs.append((chain, contact.group(1) if contact else (chain[-1] if chain else ""),
                          tail, group.group(1) if group else ""))
    return (root.group(1) if root else ""), limbs


def walk_limbs(walk_text: str, aliases: Mapping[str, str]):
    """A biped may name a walkIK profile without shipping an idRigIKComponent.

    Bind only the two feet and waist in that profile. The recipe supplies
    the model's joint spellings. The same parent and pose checks still apply.
    """
    from mounts.sdk.core.decl.decltext import parse, unquote

    edit = parse(walk_text).get("edit")
    legs = edit and edit.get("legJoints")
    if not legs or legs.scalar("num") != "2":
        raise LegRigError("a biped walkIK profile must name exactly two legs")

    def joint(row, field):
        old = unquote(row.scalar(field) or "")
        if not old:
            raise LegRigError(f"the walkIK profile has no {field} joint")
        return aliases.get(old, old)

    found = []
    for i in range(2):
        row = legs.get(f"item[{i}]")
        if not row:
            raise LegRigError(f"the walkIK profile has no leg {i}")
        found.append(([joint(row, k) for k in ("hip", "knee", "ankle")], joint(row, "foot"), False, ""))
    return joint(edit, "waistJoint"), found


def plan(cooked_skeleton: bytes, rig_text: str, *, walk_text: str = "", walk_joints=None) -> Plan:
    """What carrying the rig decl's limbs to 2016's leg rig takes on this skeleton (before any edit)."""
    table = skeleton_edit.joint_table(cooked_skeleton)
    names = [n.lower() for n, _p in table]
    parents = [p for _n, p in table]
    pose = skeleton_edit.bind_pose(cooked_skeleton)
    mt, _mq = model_pose(parents, [q for q, _t in pose], [t for _q, t in pose])
    profile = not rig_text and walk_joints is not None
    root, found = walk_limbs(walk_text, walk_joints) if profile else rig_limbs(rig_text)
    out = Plan(root=root, limbs=[], rename={}, add=[], skipped=[])
    by_side: dict[str, Limb] = {}
    for chain, contact, tail, group in found:
        label = "/".join(chain)
        if group == "IKGROUP_SPRINT":
            # These contacts can be hands. A permanent walkIK constraint
            # would drag them to the floor during idle and attack clips.
            out.skipped.append(f"{label}: sprint-only contact retains its animated pose")
            continue
        # A stock three-joint chain may list its toe contact as a fourth
        # joint. Require its exact names and hierarchy. A foot at the end
        # of a four-bone limb is itself the end effector and cannot be cut.
        if not tail and len(chain) == 4 and chain[-1].lower() == contact.lower():
            joints = tuple(j.lower() for j in chain)
            if (any(joints == CHAIN_NAMES[side] + (side + "toebase",) for side in SIDES)
                    and all(j in names for j in joints)
                    and parents[names.index(joints[3])] == names.index(joints[2])):
                chain = chain[:3]
        if tail or len(chain) != 3:
            out.skipped.append(f"{label}: 2016's leg solve takes a chain of three joints, this limb has {len(chain)}"
                               + (" and is a tail" if tail else ""))
            continue
        if any(j.lower() not in names for j in chain) or contact.lower() not in names:
            out.skipped.append(f"{label}: a joint of the limb is not in the skeleton")
            continue
        idx = tuple(names.index(j.lower()) for j in chain)
        if profile and (parents[idx[0]] < 0 or names[parents[idx[0]]] != root.lower()
                        or parents[names.index(contact.lower())] != idx[2]):
            raise LegRigError(f"{label}: expected waist, hip, knee, ankle and contact in one parent chain")
        if parents[idx[1]] != idx[0] or parents[idx[2]] != idx[1] or parents[idx[0]] < 0:
            out.skipped.append(f"{label}: the joints are not one parent chain under a parent joint")
            continue
        side = "left" if mt[idx[0]][1] > 0 else "right"            # 2016's model space: +y is the left side
        if side in by_side:
            out.skipped.append(f"{label}: a second limb on the {side} side (2016's rig has one leg a side)")
            continue
        by_side[side] = Limb(side=side, joints=(chain[0], chain[1], chain[2]), contact=contact, index=idx,
                             parent=parents[idx[0]])
    if set(by_side) != set(SIDES):
        out.skipped.append("no leg rig: 2016's rig needs one three-joint limb on each side")
        return out
    taken = set(names)
    count = len(names)
    if root.lower() not in taken:
        out.skipped.append(f"no leg rig: the rig's root joint {root!r} is not in the skeleton")
        return out
    if root.lower() != WAIST:
        if WAIST in taken:
            raise LegRigError(f"the skeleton already has a joint named {WAIST}")
        out.rename[root] = WAIST
    for side in SIDES:
        limb = by_side[side]
        for old, new in zip(limb.joints, CHAIN_NAMES[side]):
            if new in taken and new != old.lower():
                raise LegRigError(f"the skeleton already has a joint named {new}")
            if old.lower() != new:
                out.rename[old] = new
        for name in (TARGET[side], POLE[side]):
            if name in taken:
                raise LegRigError(f"the skeleton already has a joint named {name}")
        limb.target, limb.pole = count, count + 1
        # a rig joint hangs under the root joint (as in every stock skeleton) and is weighted as its leg
        out.add += [(TARGET[side], 0, limb.index[0]), (POLE[side], 0, limb.index[0])]
        count += 2
        out.limbs.append(limb)
    return out


def skeleton(cooked: bytes, the_plan: Plan) -> bytes:
    """The cooked skeleton with the plan's joints renamed, the rig joints appended and its knees bent as
    :func:`bend_knees` found them."""
    if not the_plan.limbs:
        return cooked
    return skeleton_edit.edit(cooked, rename=the_plan.rename, add=the_plan.add, base_rotation=the_plan.knee)


# ----------------------------------------------------------------------------- the knee's side
def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit(a):
    n = math.sqrt(_dot(a, a))
    return (a[0] / n, a[1] / n, a[2] / n) if n > 0 else (0.0, 0.0, 0.0)


def _axis_angle(axis, angle):
    s = math.sin(angle / 2)
    return (axis[0] * s, axis[1] * s, axis[2] * s, math.cos(angle / 2))


def _arc(a, b):
    """The shortest rotation taking unit vector ``a`` to unit vector ``b``."""
    c, d = _cross(a, b), _dot(a, b)
    return _norm((c[0], c[1], c[2], 1.0 + d))


def _leg(mt, mq, limb: Limb):
    """A model pose's leg: the hip-to-knee and knee-to-foot directions and the thigh's model rotation."""
    u, l, f = limb.index
    return _unit(_sub(mt[l], mt[u])), _unit(_sub(mt[f], mt[l])), mq[u]


def knee_bend(leg, hinge) -> float:
    """The knee's bend (radians) of a leg (:func:`_leg`) about ``hinge``, an axis in the thigh's own frame: the signed
    angle from the hip-to-knee direction to the knee-to-foot direction (0 for a straight leg)."""
    a, b, thigh_q = leg
    return math.atan2(_dot(_cross(a, b), _rot(thigh_q, hinge)), _dot(a, b))


#: the base-pose bend (degrees) a knee is given when its base pose does not bend it to the clips' side (the knee's
#: side is all 2016's solve takes from the base pose: any bend on that side gives the clips' legs, and 1 degree moves
#: the third ported demon's base-pose foot 0.4 units, so the skin's bind and the figures stay where they were)
BIND_BEND = 1.0
#: the share of the clips' bent frames whose knee must bend to the hinge's side for the hinge to be the clips' own
HINGE_AGREEMENT = 0.9


def bend_knees(cooked_skeleton: bytes, the_plan: Plan, frames) -> None:
    """Give each leg of the plan a base-pose knee bent to the side its clips bend it (``the_plan.knee``).

    2016's solve (FUN_141a26ce0, the bake at skeleton load, reads the skeleton's base pose: FUN_14171c350 builds it
    with FUN_141718530 from the data block's base-pose rows) takes the plane and the side of the knee's bend from the
    base pose, and bends every solved knee to that side.  The clips' legs it cannot reproduce when the base pose's knee
    is straight or bent the other way: the solve bends the knee backwards and the pole then turns the whole leg about
    the hip-to-foot line to put the knee back, which turns the thigh over (R-SO1: the third ported demon's median clip
    came out 180 degrees over at the thigh; its base-pose knees lie 0.107 degrees bent backwards).  Eternal's rig decl
    names no bend axis (its IK starts from the blended pose), so the side is read from the clips themselves: the hinge
    is the mean, in the thigh's frame, of every full clip frame's knee bend axis; when the base pose bends the knee
    less than BIND_BEND degrees toward it, the shin's base-pose rotation is turned about the knee, in the plane of that
    hinge, to BIND_BEND degrees.  The inverse base pose (the skin's bind) is kept, so the mesh is not moved.  Every
    stock SnapMap demon with legs bends its base-pose knees 20 to 115 degrees forward (the installed base skeletons;
    the campaign's Cyberdemon 15; the straight ones are props, corpses, gore pieces and the multiplayer player
    demons); the first ported demon's base pose bends them 10.2
    degrees to its clips' side, and is left as it is.  Checked on three demons (read: the bake's input; ran: the
    solve's reproduction of every clip).

    ``frames``: (local rotations, local translations) of full clip frames, joint index -> value, on the plan's
    skeleton before its edit."""
    if not the_plan.limbs:
        return
    table = skeleton_edit.joint_table(cooked_skeleton)
    parents = [p for _n, p in table]
    pose = skeleton_edit.bind_pose(cooked_skeleton)
    bind_q, bind_t = [q for q, _t in pose], [t for _q, t in pose]
    sums = {limb.side: [0.0, 0.0, 0.0] for limb in the_plan.limbs}
    legs: list[list] = [[] for _limb in the_plan.limbs]
    for rr, tt in frames:
        q = [rr.get(j, bind_q[j]) for j in range(len(parents))]
        t = [tt.get(j, bind_t[j]) for j in range(len(parents))]
        mt, mq = model_pose(parents, q, t)
        for k, limb in enumerate(the_plan.limbs):
            leg = _leg(mt, mq, limb)
            local = _rot(_conj(leg[2]), _cross(leg[0], leg[1]))
            acc = sums[limb.side]
            for i in range(3):
                acc[i] += local[i]
            legs[k].append(leg)
    mt0, mq0 = model_pose(parents, bind_q, bind_t)
    for k, limb in enumerate(the_plan.limbs):
        u, l, f = limb.index
        a0 = _unit(_sub(mt0[l], mt0[u]))
        # the hinge across the base-pose thigh (the knee's bend plane holds the thigh)
        h_model = _rot(mq0[u], _unit(tuple(sums[limb.side])))
        h_model = _unit(_sub(h_model, tuple(_dot(h_model, a0) * c for c in a0)))
        hinge = _rot(_conj(mq0[u]), h_model)
        bends = [knee_bend(leg, hinge) for leg in legs[k]]
        bent = [b for b in bends if abs(b) > math.radians(BIND_BEND)]
        agree = sum(1 for b in bent if b > 0) / len(bent) if bent else 0.0
        before = knee_bend(_leg(mt0, mq0, limb), hinge)
        entry = {"base_bend_deg": round(math.degrees(before), 3), "clip_frames": len(bends),
                 "clips_bend_to_hinge": round(agree, 4),
                 "clips_median_bend_deg": round(math.degrees(sorted(bends)[len(bends) // 2]), 2) if bends else None,
                 "hinge": [round(c, 4) for c in hinge]}
        the_plan.knee_report[limb.side] = entry
        if not bent or agree < HINGE_AGREEMENT or math.degrees(before) >= BIND_BEND:
            entry["base_bend_after_deg"] = entry["base_bend_deg"]
            continue
        # the shin's direction bent BIND_BEND degrees from the thigh's about the hinge; the shin turned there about
        # the knee, its local rotation under the thigh rewritten
        b0 = _unit(_sub(mt0[f], mt0[l]))
        want = _rot(_axis_angle(h_model, math.radians(BIND_BEND)), a0)
        shin_q = _norm(rig2016.qmul(_arc(b0, want), mq0[l]))
        the_plan.knee[l] = _norm(rig2016.qmul(_conj(mq0[parents[l]]), shin_q))
        bq = list(bind_q)
        bq[l] = the_plan.knee[l]
        mt1, mq1 = model_pose(parents, bq, bind_t)
        entry["base_bend_after_deg"] = round(math.degrees(knee_bend(_leg(mt1, mq1, limb), hinge)), 3)


def rename_only(cooked: bytes, the_plan: Plan) -> bytes:
    """Another skeleton of the same demon (a gore model's): its joints of the same names are renamed with
    the base skeleton's, so one decl text names both; it gets no rig joints and so no rig."""
    have = {n.lower() for n, _p in skeleton_edit.joint_table(cooked)}
    rename = {old: new for old, new in the_plan.rename.items() if old.lower() in have}
    return skeleton_edit.edit(cooked, rename=rename) if rename else cooked


# ----------------------------------------------------------------------------- the clips
class Baker:
    """Writes the rig joints' tracks into the clips of one skeleton (the edited one)."""

    def __init__(self, edited_skeleton: bytes, the_plan: Plan):
        table = skeleton_edit.joint_table(edited_skeleton)
        self.parents = [p for _n, p in table]
        pose = skeleton_edit.bind_pose(edited_skeleton)
        self.bind_q = [q for q, _t in pose]
        self.bind_t = [t for _q, t in pose]
        self.limbs = the_plan.limbs
        mt, mq = model_pose(self.parents, self.bind_q, self.bind_t)
        for limb in self.limbs:
            u, l, f = limb.index
            limb.proto = rig2016.bake(mt, mq, limb.parent, u, l, f)
        self.reference: tuple[list, list] | None = None

    # -- poses
    def _locals(self, rr: Mapping[int, Sequence[float]], tt: Mapping[int, Sequence[float]]):
        n = len(self.parents)
        return [rr.get(j, self.bind_q[j]) for j in range(n)], [tt.get(j, self.bind_t[j]) for j in range(n)]

    def set_reference(self, clip: bytes, frame: int = 0) -> None:
        """The pose an additive clip's rig tracks are derived on: a frame of a full clip (the idle)."""
        rr, tt = sample(clip)[frame]
        self.reference = self._locals(rr, tt)

    def _layered(self, rr, tt):
        """The reference pose with an additive clip's frame laid on it, as the engine's add blend lays it
        (FUN_141735E40: rotation = delta * base, translation = base + delta)."""
        base_q, base_t = self.reference if self.reference else (self.bind_q, self.bind_t)
        q = [_norm(rig2016.qmul(rr[j], base_q[j])) if j in rr else base_q[j] for j in range(len(base_q))]
        t = [tuple(a + b for a, b in zip(base_t[j], tt[j])) if j in tt else base_t[j] for j in range(len(base_t))]
        return q, t

    def _swivel(self, limb: Limb, root, parent_q, target, target_q, thigh_q) -> float:
        """The pole angle that brings the solved leg onto the posed one; the solve turns the whole leg by exactly the
        pole angle about the hip-to-target axis (right-handed): the part of the rotation from the thigh the solve gives
        at angle 0 to the posed thigh that turns about that axis.  It is the rule Snapmap+ applies every frame in Play
        (``ai:posed_legs()``, script_api_ai.c ``sh_ai_posed_leg``), so the written tracks pose the legs as Play does
        where no script runs (the editor).  With the knees bent to the clips' side (:func:`bend_knees`) it gives the
        clips' knees at the median clip to 0.03 units on the third ported demon, whose knees are no pure hinge (R-SO2;
        a pole taken from the knee instead put the knee exactly but turned a near-straight thigh up to 76 degrees about
        its own bone)."""
        ax = _sub(target, root)
        n = math.sqrt(sum(c * c for c in ax)) or 1.0
        ax = (ax[0] / n, ax[1] / n, ax[2] / n)
        solved = rig2016.evaluate(limb.proto, root, parent_q, target, target_q, 0.0, 1.0)
        d = rig2016.qmul(thigh_q, _conj(solved["upleg_q"]))
        return 2 * math.atan2(d[0] * ax[0] + d[1] * ax[1] + d[2] * ax[2], d[3])

    def rig_values(self, local_q, local_t):
        """Per limb: the target joint's local translation and quaternion and the pole angle of a pose."""
        mt, mq = model_pose(self.parents, local_q, local_t)
        root_q_inv = _conj(mq[0])
        out = []
        for limb in self.limbs:
            u, _l, f = limb.index
            t = _rot(root_q_inv, _sub(mt[f], mt[0]))
            q = _norm(rig2016.qmul(root_q_inv, mq[f]))
            theta = self._swivel(limb, mt[u], mq[limb.parent], mt[f], mq[f], mq[u])
            out.append((t, q, theta))
        return out

    def solved(self, local_q, local_t, values=None):
        """The legs as 2016's rig poses them from the rig values of a pose: per limb the model translation
        of the shin and the foot and the model quaternions of the thigh and the shin."""
        mt, mq = model_pose(self.parents, local_q, local_t)
        values = values or self.rig_values(local_q, local_t)
        out = []
        for limb, (t, q, theta) in zip(self.limbs, values):
            target = tuple(a + b for a, b in zip(mt[0], _rot(mq[0], t)))
            target_q = rig2016.qmul(mq[0], q)
            out.append(rig2016.evaluate(limb.proto, mt[limb.index[0]], mq[limb.parent], target, target_q,
                                        math.sin(theta / 2), math.cos(theta / 2)))
        return out

    # -- one clip
    def bake(self, clip: bytes) -> tuple[bytes, dict]:
        """``clip`` with the rig joints' tracks, and a report: whether it is additive, and how far 2016's
        solve of the written tracks lies from the clip's own legs (knee and foot in units, thigh in degrees)."""
        blob = parse_container(clip)["blob"]
        additive = bool(int.from_bytes(blob[0x0E:0x10], "big") & ADDITIVE_FLAG)
        frames = sample(clip)
        rot: dict[int, list] = {}
        trans: dict[int, list] = {}
        for limb in self.limbs:
            rot[limb.target], rot[limb.pole], trans[limb.target] = [], [], []
        report = {"additive": additive, "frames": len(frames), "knee": 0.0, "foot": 0.0, "thigh": 0.0}
        from mounts.sdk.doom2016.anim.anim_frames import AnimBlob

        anim = AnimBlob(blob, ">")
        if start := anim.h["jointWeightsOffset"]:
            # An additive location reaction masks out every leg transform and
            # its ancestors. The new targets and poles can occupy only zero
            # bytes in the original joint mask's alignment padding. Such a
            # layer already leaves the base locomotion's solved pose intact.
            mask = blob[start:anim.h["frameSetTblOffset"]]
            driven = set(rot)
            for limb in self.limbs:
                joint = limb.index[-1]
                while joint >= 0:
                    driven.add(joint)
                    joint = self.parents[joint]
            if (not additive or len(mask) % 16 or len(mask) < len(self.parents)
                    or any(mask[j] for j in driven)):
                raise LegRigError("joint mask is incompatible with the appended leg rig")
            return clip, report
        base = None
        if additive:
            base_q, base_t = self.reference if self.reference else (self.bind_q, self.bind_t)
            base = self.rig_values(base_q, base_t)
        for rr, tt in frames:
            if additive:
                q, t = self._layered(rr, tt)
            else:
                q, t = self._locals(rr, tt)
            values = self.rig_values(q, t)
            if not additive:
                mt, mq = model_pose(self.parents, q, t)
                for limb, s in zip(self.limbs, self.solved(q, t, values)):
                    u, l, f = limb.index
                    report["knee"] = max(report["knee"], math.dist(s["leg_t"], mt[l]))
                    report["foot"] = max(report["foot"], math.dist(s["foot_t"], mt[f]))
                    dot = abs(sum(a * b for a, b in zip(s["upleg_q"], mq[u])))
                    report["thigh"] = max(report["thigh"], math.degrees(2 * math.acos(min(1.0, dot))))
            for i, limb in enumerate(self.limbs):
                tv, qv, theta = values[i]
                if additive:
                    bt, bq, btheta = base[i]
                    tv = _sub(tv, bt)
                    qv = _norm(rig2016.qmul(qv, _conj(bq)))
                    theta -= btheta
                trans[limb.target].append(tv)
                rot[limb.target].append(qv)
                rot[limb.pole].append((math.sin(theta / 2), 0.0, 0.0, math.cos(theta / 2)))
        # The source compressor can store tracks in padding slots. The
        # new targets and poles occupy the first four of those slots and
        # must start with their own transforms, including unit scale.
        maps = anim.maps
        first = min(rot)
        if any(j >= first for name, indices in maps.items() if not name.endswith("U") for j in indices):
            if any(j >= first for name, indices in maps.items() if name.endswith("U") for j in indices):
                raise LegRigError("user channels overlap padded joint indices")
            clip = retarget(clip, {j: j for j in range(first)})
        return rebuild(clip, rot, trans), report


# ----------------------------------------------------------------------------- the decls
def _scalars(text: str) -> dict[str, str]:
    return dict(re.findall(r"^\s*(\w+)\s*=\s*([-+0-9.eE]+|true|false)\s*;", text, re.M))


def walk_ik_decl(the_plan: Plan, eternal_walk_ik: str = "", rig_text: str = "") -> str:
    """The 2016 walkIK decl of the plan's legs.

    The legs: the foot is Eternal's surface contact joint, the ankle the limb's end joint, the waist the
    rig's root joint.  The smoothing numbers are those of Eternal's own walkIK decl, carried by name (both
    games reflect the same fields; a waist number Eternal leaves out takes its foot counterpart, as the
    stock decls pair them).  The trace distances and the foot size are the rig component's (metres there,
    units here; a field the rig decl leaves out has the component constructor's value, 0x1419EE6C0)."""
    lines = ["{", "\tedit = {", "\t\tlegJoints = {", f"\t\t\tnum = {len(the_plan.limbs)};"]
    for i, limb in enumerate(the_plan.limbs):
        hip, knee, ankle = (the_plan.rename.get(j, j) for j in limb.joints)
        lines += [f"\t\t\titem[{i}] = {{", f'\t\t\t\tfoot = "{the_plan.rename.get(limb.contact, limb.contact)}";',
                  f'\t\t\t\tankle = "{ankle}";', f'\t\t\t\tknee = "{knee}";', f'\t\t\t\thip = "{hip}";',
                  '\t\t\t\tforward = "";', f'\t\t\t\tfootstep = "{FOOTSTEP[limb.side]}";', "\t\t\t}"]
    lines += ["\t\t}", f'\t\twaistJoint = "{the_plan.rename.get(the_plan.root, the_plan.root)}";']
    walk = {k: v for k, v in _scalars(eternal_walk_ik).items() if k in WALK_IK_SCALARS}
    for waist, foot in WAIST_PAIRS:
        if waist not in walk and foot in walk:
            walk[waist] = walk[foot]
    rig = _scalars(rig_text)
    profile = None
    if not rig_text and eternal_walk_ik:
        from mounts.sdk.core.decl.decltext import parse

        profile = parse(eternal_walk_ik).get("edit")
    for key, source in RIG_LENGTHS.items():
        metres = float((profile and profile.scalar(key)) or rig.get(source, RIG_DEFAULTS[source]))
        walk[key] = "%g" % round(metres * UNITS_PER_METRE, 4)
    for key in WALK_IK_ORDER:
        if key in walk:
            lines.append(f"\t\t{key} = {walk[key]};")
    lines += ["\t}", "}", ""]
    return "\n".join(lines)


# idRigIKComponent's constructor values (Eternal 0x1419EE6C0), used when the rig decl leaves a field out
RIG_DEFAULTS = {"traceUpDistance": "1.0", "traceDownDistance": "1.0", "contactShapeSize": "0.06"}
# 2016 walkIK field <- Eternal rig component field (a length)
RIG_LENGTHS = {"footUpTrace": "traceUpDistance", "footDownTrace": "traceDownDistance", "footSize": "contactShapeSize"}
WAIST_PAIRS = (("waistSmoothing", "smoothing"), ("stairWaistSmoothing", "stairSmoothing"),
               ("airWaistSmoothing", "airSmoothing"))
WALK_IK_ORDER = ("smoothing", "waistSmoothing", "stairSmoothing", "stairWaistSmoothing", "airSmoothing",
                 "airWaistSmoothing", "footSmoothing", "footSize", "footUpTrace", "footDownTrace", "usePivot",
                 "restrictToBounds", "dirsFromBasePose", "checkFeetForSolids", "useAirSmoothingScalars")


# the scalar fields of idDeclWalkIK that both games reflect under one name (2016's reflection, live; Eternal's, exe)
WALK_IK_SCALARS = frozenset({
    "smoothing", "waistSmoothing", "stairSmoothing", "stairWaistSmoothing", "airSmoothing", "airWaistSmoothing",
    "footSmoothing", "usePivot", "restrictToBounds", "dirsFromBasePose", "checkFeetForSolids",
    "useAirSmoothingScalars",
})


def rename_text(text: str, the_plan: Plan, figure_bodies: bool = False) -> tuple[str, int]:
    """A decl's or script's text with the renamed joints' names replaced (whole names only: a longer
    name that contains one is another joint's).  ``figure_bodies``: the text is the articulated figure of
    the rigged skeleton, and its foot bodies take the names 2016's figure animator maps to the rig target
    joints (a figure of a skeleton without the rig joints must keep its own body names: the animator
    would look for a target joint that skeleton does not have).  Returns the text and the number of
    replacements."""
    total = 0
    pairs = dict(the_plan.rename)
    if figure_bodies:
        for limb in the_plan.limbs:
            pairs["body_" + limb.joints[2]] = FOOT_BODY[limb.side]
    for old in sorted(pairs, key=len, reverse=True):
        # 2016 looks joint names up without case (the gore figure's "*origin Hips_Part01_Md" was not renamed with
        # its skeleton: "Unknown joint 'hips_part01_md' ... while loading articulatedFigure", M22)
        text, n = re.subn(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(old), pairs[old], text, flags=re.I)
        total += n
    return text, total


__all__ = ["BIND_BEND", "Baker", "LegRigError", "Limb", "Plan", "bend_knees", "knee_bend", "model_pose", "plan",
           "rename_only", "rename_text", "rig_limbs", "skeleton", "walk_ik_decl"]
