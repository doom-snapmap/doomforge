"""Eternal's leg rig carried to 2016's leg IK: the solve's port, the plan, the baked clips, the decl and the text
rewrite.  Made-up skeleton, rig decl and clips; no game data."""
from __future__ import annotations

import math
import random
import struct

import pytest

from mounts.doom_eternal.eternal.rules.animation import legrig as LR
from mounts.sdk.doom2016.model import rig2016, skeleton_edit as SE
from mounts.sdk.doom2016.anim.anim_tracks import rebuild, sample
from mounts.doom_eternal.eternal.rules.animation.tests.legrig_fixtures import RIG, biped, cooked_skeleton, empty_clip, quat
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def angle(a, b):
    return math.degrees(2 * math.acos(min(1.0, abs(sum(x * y for x, y in zip(a, b))))))


def bind_model(cooked):
    table = SE.joint_table(cooked)
    pose = SE.bind_pose(cooked)
    return LR.model_pose([p for _n, p in table], [q for q, _t in pose], [t for _q, t in pose])


# ----------------------------------------------------------------------------- the solve
def test_sprint_only_contacts_do_not_become_permanent_legs():
    rig = RIG.replace("surfaceContactJoint", 'activeGroup = "IKGROUP_SPRINT"; surfaceContactJoint')
    plan = LR.plan(biped(), rig)
    assert not plan.limbs and not plan.rename and not plan.add
    assert sum("sprint-only" in reason for reason in plan.skipped) == 2


def test_the_solve_reproduces_the_base_pose():
    cooked = biped()
    mt, mq = bind_model(cooked)
    proto = rig2016.bake(mt, mq, 1, 3, 4, 5)
    assert proto[0x0F] == pytest.approx(30.0, abs=1e-4) and proto[0x10] == pytest.approx(28.0, abs=1e-4)
    out = rig2016.evaluate(proto, mt[3], mq[1], mt[5], mq[5], 0.0, 1.0)
    assert math.dist(out["leg_t"], mt[4]) < 1e-4 and math.dist(out["foot_t"], mt[5]) < 1e-4
    assert angle(out["upleg_q"], mq[3]) < 1e-3 and angle(out["leg_q"], mq[4]) < 1e-3


def test_the_solve_reaches_a_target_and_swivels_by_the_pole_angle():
    cooked = biped()
    mt, mq = bind_model(cooked)
    proto = rig2016.bake(mt, mq, 1, 3, 4, 5)
    rnd = random.Random(11)
    target = tuple(a + b for a, b in zip(mt[5], (4.0, -3.0, 6.0)))
    rest = rig2016.evaluate(proto, mt[3], mq[1], target, mq[5], 0.0, 1.0)
    axis = [b - a for a, b in zip(mt[3], target)]
    n = math.sqrt(sum(c * c for c in axis))
    axis = [c / n for c in axis]

    def off_axis(p):
        v = [b - a for a, b in zip(mt[3], p)]
        d = sum(a * b for a, b in zip(v, axis))
        return [a - d * b for a, b in zip(v, axis)]

    for _ in range(20):
        theta = rnd.uniform(-2.5, 2.5)
        out = rig2016.evaluate(proto, mt[3], mq[1], target, mq[5], math.sin(theta / 2), math.cos(theta / 2))
        assert math.dist(out["foot_t"], target) < 1e-3
        assert math.dist(out["leg_t"], mt[3]) == pytest.approx(30.0, abs=1e-3)
        a, b = off_axis(rest["leg_t"]), off_axis(out["leg_t"])
        cross = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
        got = math.atan2(sum(x * y for x, y in zip(cross, axis)), sum(x * y for x, y in zip(a, b)))
        assert got == pytest.approx(theta, abs=1e-3)               # right-handed about hip -> target


# ----------------------------------------------------------------------------- the plan
def test_plan_names_the_legs_by_side_and_appends_the_rig_joints():
    cooked = biped()
    plan = LR.plan(cooked, RIG)
    assert plan.root == "hips" and plan.skipped == []
    assert plan.rename == {"leg_upper_lf": "leftupleg", "leg_lower_lf": "leftleg", "leg_foot_lf": "leftfoot",
                           "leg_upper_rt": "rightupleg", "leg_lower_rt": "rightleg", "leg_foot_rt": "rightfoot"}
    assert [name for name, _p, _l in plan.add] == ["rig_leg_left_target", "rig_leg_left_pole",
                                                   "rig_leg_right_target", "rig_leg_right_pole"]
    edited = LR.skeleton(cooked, plan)
    table = SE.joint_table(edited)
    assert table[3][0] == "leftupleg" and table[9][0] == "rightfoot" and table[6][0] == "leg_ball_lf"
    assert table[11:] == [("rig_leg_left_target", 0), ("rig_leg_left_pole", 0), ("rig_leg_right_target", 0),
                          ("rig_leg_right_pole", 0)]
    assert [(l.side, l.target, l.pole) for l in plan.limbs] == [("left", 11, 12), ("right", 13, 14)]
    # a rig joint is weighted as its leg in every weight table
    state = SE._parse(edited)
    second = state["weights"][sorted(state["weights"])[1]]
    assert second[11] == second[3] and second[13] == second[7]


def test_plan_gives_the_rig_root_the_name_the_aligner_looks_up():
    cooked = biped(waist="hips_part01_md")
    rig = RIG.replace('rootJoint = "hips";', 'rootJoint = "hips_part01_md";')
    plan = LR.plan(cooked, rig)
    assert plan.rename["hips_part01_md"] == "hips"
    assert SE.joint_table(LR.skeleton(cooked, plan))[1][0] == "hips"
    assert 'waistJoint = "hips";' in LR.walk_ik_decl(plan)
    assert LR.rename_text('parent "hips_part01_md"', plan) == ('parent "hips"', 1)
    missing = LR.plan(cooked, RIG)                                 # the rig decl names a root the skeleton lacks
    assert missing.limbs == [] and any("root joint" in s for s in missing.skipped)


def test_biped_profile_without_rig_uses_its_joint_map_and_foot_size():
    profile = """{ edit = {
        waistJoint = "hips"; footSize = 0.095;
        legJoints = { num = 2;
            item[0] = { hip = "lu"; knee = "ll"; ankle = "la"; foot = "lt"; }
            item[1] = { hip = "ru"; knee = "rl"; ankle = "ra"; foot = "rt"; }
        }
    } }"""
    names = {side + key: f"leg_{part}_{suffix}" for side, suffix in (("l", "lf"), ("r", "rt"))
             for key, part in zip("ulat", ("upper", "lower", "foot", "ball"))}
    profile_plan = LR.plan(biped(), "", walk_text=profile, walk_joints=names)
    assert profile_plan == LR.plan(biped(), RIG)
    assert "footSize = 4.9869;" in LR.walk_ik_decl(profile_plan, profile)
    with pytest.raises(LR.LegRigError, match="one parent chain"):
        LR.plan(biped(), "", walk_text=profile, walk_joints=dict(names, lt="leg_ball_rt"))
    with pytest.raises(LR.LegRigError, match="exactly two legs"):
        LR.plan(biped(), "", walk_text=profile.replace("num = 2", "num = 1"), walk_joints=names)


def test_stock_foot_with_a_fourth_toe_contact_keeps_its_ground_alignment():
    rig, names = RIG, {}
    for suffix, side in (("lf", "Left"), ("rt", "Right")):
        old = ["leg_" + part + "_" + suffix for part in ("upper", "lower", "foot", "ball")]
        names.update(zip(old, [side + part for part in ("UpLeg", "Leg", "Foot", "ToeBase")]))
        rig = rig.replace(f'item[2] = "{old[2]}";', f'item[2] = "{old[2]}"; item[3] = "{old[3]}";')
    rig = rig.replace("num = 3;", "num = 4;")
    for before, after in names.items():
        rig = rig.replace(before, after)
    cooked = SE.edit(biped(), rename=names)
    plan = LR.plan(cooked, rig)
    assert [limb.index for limb in plan.limbs] == [(3, 4, 5), (7, 8, 9)]
    assert [limb.contact for limb in plan.limbs] == ["LeftToeBase", "RightToeBase"]
    assert not plan.rename and not plan.skipped
    assert SE.joint_table(LR.skeleton(cooked, plan))[6] == ("LeftToeBase", 5)
    assert 'foot = "LeftToeBase";' in LR.walk_ik_decl(plan)
    assert not LR.plan(cooked, rig.replace('surfaceContactJoint = "LeftToeBase";',
                                         'surfaceContactJoint = "LeftFoot";')).limbs
    # A true four-joint chain ends in a foot. Its contact is not a spare toe.
    four = rig.replace("ToeBase", "FootEnd")
    other = SE.edit(cooked, rename={"LeftToeBase": "LeftFootEnd", "RightToeBase": "RightFootEnd"})
    assert not LR.plan(other, four).limbs


def test_plan_carries_nothing_for_limbs_2016_cannot_solve():
    cooked = biped()
    four = RIG.replace('num = 3;\n\t\t\t\t\t\t\t\titem[0] = "leg_upper_lf";',
                       'num = 4;\n\t\t\t\t\t\t\t\titem[3] = "leg_ball_lf";\n\t\t\t\t\t\t\t\titem[0] = "leg_upper_lf";')
    plan = LR.plan(cooked, four)
    assert plan.limbs == [] and any("three joints" in s for s in plan.skipped)
    assert LR.skeleton(cooked, plan) == cooked
    with pytest.raises(LR.LegRigError):
        LR.plan(cooked, "{ edit = { } }")


def test_another_skeleton_of_the_demon_is_renamed_without_a_rig():
    plan = LR.plan(biped(), RIG)
    gore = cooked_skeleton([("origin", -1, (0, 0, 0, 1), (0, 0, 0)), ("leg_upper_lf", 0, (0, 0, 0, 1), (0, 5, 0)),
                            ("chunk_leg_upper_lf", 1, (0, 0, 0, 1), (0, 0, 1))])
    out = LR.rename_only(gore, plan)
    assert [n for n, _p in SE.joint_table(out)] == ["origin", "leftupleg", "chunk_leg_upper_lf"]


# ----------------------------------------------------------------------------- the clips
def posed_clip(frames, additive=False):
    """A clip that swings the thighs, bends the knees, turns the feet, moves the hips and twists a thigh."""
    rot = {1: [], 3: [], 4: [], 5: [], 7: [], 8: [], 9: []}
    trans = {1: []}
    for f in range(frames):
        s = math.sin(f * 0.4)
        k = 0.2 if additive else 1.0
        rot[1].append(quat((0, 0, 1), 5 * k + 4 * s * k))
        rot[3].append(LR._norm(rig2016.qmul(quat((0, 1, 0), (160 if not additive else 0) + 25 * s * k), quat((0, 0, 1), 8 * s * k))))
        rot[4].append(quat((0, 1, 0), (40 if not additive else 0) + 20 * s * k))
        rot[5].append(quat((0, 1, 0), (-20 if not additive else 0) + 10 * s * k))
        rot[7].append(quat((0, 1, 0), (160 if not additive else 0) - 25 * s * k))
        rot[8].append(quat((0, 1, 0), (40 if not additive else 0) + 15 * (1 - s) * k))
        rot[9].append(quat((1, 0, 0), 6 * s * k) if not additive else quat((1, 0, 0), 2 * s))
        trans[1].append((0.0, 0.0, (60.0 if not additive else 0.0) + 3 * s * k))
    return rebuild(empty_clip(frames, (7,), additive=additive), rot, trans)


def decoded_values(baker, rr, tt):
    out = []
    for limb in baker.limbs:
        pole = rr[limb.pole]
        sign = -1.0 if pole[0] < 0 else 1.0
        out.append((tuple(tt[limb.target]), tuple(rr[limb.target]), 2 * math.atan2(sign * pole[0], sign * pole[3])))
    return out


def test_rig_tracks_replace_only_unused_padding_slots():
    cooked = biped()
    plan = LR.plan(cooked, RIG)
    baker = LR.Baker(LR.skeleton(cooked, plan), plan)
    raw = posed_clip(16)
    padded = rebuild(raw, {}, {11: [(float(i), 1., 2.) for i in range(16)]})
    baseline, _ = baker.bake(raw)
    actual, _ = baker.bake(padded)
    assert sample(actual) == sample(baseline)


def test_a_baked_clip_solves_to_its_own_legs():
    cooked = biped()
    plan = LR.plan(cooked, RIG)
    baker = LR.Baker(LR.skeleton(cooked, plan), plan)
    clip = posed_clip(16)
    out, report = baker.bake(clip)
    assert report["additive"] is False and report["knee"] < 1e-3 and report["thigh"] < 0.05
    before, after = sample(clip), sample(out)
    for (r0, t0), (r1, t1) in zip(before, after):
        assert all(r1[j] == r0[j] for j in r0) and all(t1[j] == t0[j] for j in t0)     # the clip's tracks are kept
        q, t = baker._locals(r1, t1)
        mt, mq = LR.model_pose(baker.parents, q, t)
        for limb, s in zip(baker.limbs, baker.solved(q, t, decoded_values(baker, r1, t1))):
            u, l, f = limb.index
            assert math.dist(s["leg_t"], mt[l]) < 0.02 and math.dist(s["foot_t"], mt[f]) < 0.02
            assert angle(s["upleg_q"], mq[u]) < 0.1 and angle(s["leg_q"], mq[l]) < 0.1


def bake_report(cooked, plan, clip):
    return LR.Baker(LR.skeleton(cooked, plan), plan).bake(clip)[1]


def test_a_base_pose_knee_bent_against_the_clips_is_bent_to_their_side():
    """2016's solve takes the knee's side from the base pose: a base-pose knee 0.1 degrees backwards (the third ported
    demon's) makes it bend every knee backwards, and the pole then turns the thigh over; bent to the clips' side the
    clips' legs come back, and the skin's bind (the inverse base pose) is not touched."""
    cooked = biped(knee=-0.1)
    clip = posed_clip(16)
    plain = LR.plan(cooked, RIG)
    assert bake_report(cooked, plain, clip)["thigh"] > LR.SOLVE_THIGH_LIMIT
    plan = LR.plan(cooked, RIG)
    LR.bend_knees(cooked, plan, sample(clip))
    for side in LR.SIDES:
        row = plan.knee_report[side]
        assert row["base_bend_deg"] == pytest.approx(-0.1, abs=1e-3) and row["clips_bend_to_hinge"] == 1.0
        assert row["base_bend_after_deg"] == pytest.approx(LR.BIND_BEND, abs=1e-3)
    assert len(plan.knee) == 2
    report = bake_report(cooked, plan, clip)
    assert report["knee"] < 0.02 and report["thigh"] < 0.1
    bent, unbent = SE._parse(LR.skeleton(cooked, plan)), SE._parse(LR.skeleton(cooked, plain))
    assert bent["inverse"] == unbent["inverse"] and bent["trans"] == unbent["trans"]
    assert [i for i, (a, b) in enumerate(zip(bent["quat"], unbent["quat"])) if a != b] == sorted(plan.knee)


def test_a_base_pose_knee_bent_to_the_clips_side_is_left_as_it_is():
    cooked = biped()
    plan = LR.plan(cooked, RIG)
    LR.bend_knees(cooked, plan, sample(posed_clip(16)))
    assert plan.knee == {} and all(r["base_bend_deg"] == pytest.approx(40.0, abs=1e-3)
                                   and r["base_bend_after_deg"] == r["base_bend_deg"] for r in plan.knee_report.values())
    assert LR.skeleton(cooked, plan) == LR.skeleton(cooked, LR.plan(cooked, RIG))


def test_the_base_rotation_edit_replaces_one_joint_and_keeps_the_rest():
    cooked = biped()
    q = quat((0, 1, 0), 12)
    out = SE.edit(cooked, base_rotation={4: q})
    assert SE.bind_pose(out)[4][0] == pytest.approx(q, abs=1e-6)
    assert [p for i, p in enumerate(SE.bind_pose(out)) if i != 4] == [p for i, p in enumerate(SE.bind_pose(cooked))
                                                                     if i != 4]
    assert SE._parse(out)["inverse"] == SE._parse(cooked)["inverse"]
    with pytest.raises(SE.SkeletonEditError):
        SE.edit(cooked, base_rotation={99: q})


def test_an_additive_clip_carries_the_difference_it_makes_on_the_reference_pose():
    cooked = biped()
    plan = LR.plan(cooked, RIG)
    baker = LR.Baker(LR.skeleton(cooked, plan), plan)
    full = posed_clip(16)
    baker.set_reference(full, 3)
    layer = posed_clip(16, additive=True)
    out, report = baker.bake(layer)
    assert report["additive"] is True
    base = baker.rig_values(*baker.reference)
    for rr, tt in sample(out):
        # the reference pose with the layer on it, forward ...
        q, t = baker._layered({j: v for j, v in rr.items() if j < 11}, {j: v for j, v in tt.items() if j < 11})
        mt, mq = LR.model_pose(baker.parents, q, t)
        # ... against the reference's rig values with the layer's rig tracks added as the engine adds them
        values = []
        for (bt, bq, btheta), (dt, dq, dtheta) in zip(base, decoded_values(baker, rr, tt)):
            values.append((tuple(a + b for a, b in zip(bt, dt)), LR._norm(rig2016.qmul(dq, bq)), btheta + dtheta))
        for limb, s in zip(baker.limbs, baker.solved(q, t, values)):
            u, l, f = limb.index
            assert math.dist(s["leg_t"], mt[l]) < 0.05 and math.dist(s["foot_t"], mt[f]) < 0.05
            assert angle(s["upleg_q"], mq[u]) < 0.2


# ----------------------------------------------------------------------------- the decls
def test_walk_ik_decl_names_the_legs_and_carries_eternals_numbers():
    plan = LR.plan(biped(), RIG)
    eternal = "{\n\tedit = {\n\t\tsmoothing = 0.5;\n\t\tstairSmoothing = 0.949999988;\n\t\tfootShift = 3;\n\t}\n}"
    text = LR.walk_ik_decl(plan, eternal, RIG.replace('rootJoint = "hips";', 'rootJoint = "hips";\n\t\t\t\t\ttraceUpDistance = 2;'))
    for line in ('foot = "leg_ball_lf";', 'ankle = "leftfoot";', 'knee = "leftleg";', 'hip = "leftupleg";',
                 'footstep = "FOOTSTEP_LEFT_FOOT";', 'footstep = "FOOTSTEP_RIGHT_FOOT";', 'waistJoint = "hips";',
                 "smoothing = 0.5;", "waistSmoothing = 0.5;", "stairSmoothing = 0.949999988;",
                 "stairWaistSmoothing = 0.949999988;", "footUpTrace = %g;" % round(2 * UNITS_PER_METRE, 4),
                 "footDownTrace = %g;" % round(1.0 * UNITS_PER_METRE, 4),
                 "footSize = %g;" % round(0.06 * UNITS_PER_METRE, 4)):   # the rig's metres (2, default 1, default 0.06)
        assert line in text, line
    assert "footShift" not in text                                  # not a field both games share by meaning


def test_rename_text_replaces_whole_names_only():
    plan = LR.plan(biped(), RIG)
    text = 'joint "leg_foot_lf"\nbody "body_leg_foot_rt" {\nparent "chunk_leg_upper_lf"\nleg_upper_rt {\nleg_ball_lf'
    out, count = LR.rename_text(text, plan, figure_bodies=True)
    assert out == 'joint "leftfoot"\nbody "body_RightFoot" {\nparent "chunk_leg_upper_lf"\nrightupleg {\nleg_ball_lf'
    assert count == 3
    # another skeleton's figure keeps its body names (it has no rig target joint for the animator to find)
    out, count = LR.rename_text(text, plan)
    assert 'body "body_leg_foot_rt"' in out and 'joint "leftfoot"' in out and count == 2


def test_rename_text_ignores_case_as_2016_does():
    # the gore figure names its hips "Hips_Part01_Md" (M22: "Unknown joint 'hips_part01_md'" once the skeleton
    # was renamed and the figure was not); a body name containing the joint stays a body name
    plan = LR.plan(biped(), RIG)
    out, count = LR.rename_text('containedJoints "*origin Leg_Foot_LF"\nbody "body_Leg_Foot_LF"', plan)
    assert out == 'containedJoints "*origin leftfoot"\nbody "body_Leg_Foot_LF"' and count == 1


def test_masked_upper_body_layer_keeps_the_base_rig_and_original_clip():
    from mounts.sdk.doom2016.anim.anim_r1 import HDR_U16, parse_container, serialize_2016

    def weighted(joint, additive=True):
        clip = rebuild(empty_clip(5, additive=additive), {2: [quat((0, 1, 0), 20)] * 5})
        c = parse_container(clip)
        blob = bytearray(c["blob"])
        h = dict(zip(HDR_U16, struct.unpack_from(">13H", blob, 12)))
        start = h["jointWeightsOffset"] = h["frameSetTblOffset"]
        mask = bytearray(16)
        mask[joint] = 255
        blob[start:start] = mask
        for name in ("size", "frameSetTblOffset", "frameSetOffsetTblOffset"):
            h[name] += len(mask)
        off = h["frameSetOffsetTblOffset"]
        for pos in (off, off+2):
            struct.pack_into(">H", blob, pos, struct.unpack_from(">H", blob, pos)[0] + 1)
        struct.pack_into(">I13H", blob, 8, len(blob), *(h[k] for k in HDR_U16))
        return serialize_2016(c["ts_anim"], c["ts_skel"], c["skel"], c["tb"], c["nb"], bytes(blob))

    cooked = biped()
    plan = LR.plan(cooked, RIG)
    baker = LR.Baker(LR.skeleton(cooked, plan), plan)
    layer = weighted(2)
    assert baker.bake(layer)[0] == layer
    for bad in (weighted(2, False), weighted(1), weighted(4), weighted(11)):
        with pytest.raises(LR.LegRigError, match="joint mask"):
            baker.bake(bad)
