"""DOOM 2016's two-bone leg IK, ported statement by statement (Vulkan build 13954591).

Every md6 skeleton that has joints named LeftUpLeg, LeftLeg and LeftFoot (and the right ones) and the joints
rig_leg_left_target and rig_leg_left_pole gets a rig at load (MD6Skel load FUN_1416d0770 -> FUN_14171b430 ->
FUN_1417190b0): after the animation stack has blended a pose, the leg is solved from the hips to the target joint's
model transform, swivelled about the hip-to-target axis by the pole joint's local rotation about x, and the foot
takes the target's orientation (evaluator FUN_141a29310).  The clip's own thigh, shin and foot rotations are not
used.  This module is that solve, so a converter can find the target and pole values that reproduce a pose
(:mod:`doomforge.eternal.rules.animation.legrig`).

Source: the Ghidra decompiles of the functions named below.  The arithmetic is transliterated with Ghidra's
variable names; it runs in Python doubles, so results differ from the game's by float rounding only.  Quaternions
are tuples (x, y, z, w).

Functions
  qmul(a, b)          FUN_1402e9570   Hamilton product a*b (apply b first, then a).
  bake(...)           FUN_141a26ce0   bakes the proto from the BIND pose.
                                      (caller FUN_141a23460 allocates 0x98 bytes = 0x26 floats)
  core(...)           FUN_141a25f50   law-of-cosines core.
  solve(...)          FUN_141a26940   the solve (swivel, core, assemble q1/q2).
  evaluate(...)       FUN_141a29310   per-job evaluator body (model space).

bake argument roles (established from the reads in FUN_141a26ce0, and the
argument shuffle in FUN_141a23460, which calls
FUN_141a26ce0(buf, pose, (int)sVar1, (int)sVar4, (int)sVar2, (int)sVar3, (int)sVar5, (int)sVar6)
with sVarN = joint-name lookups of param_3, param_4, stack0x28, 0x30, 0x38, 0x40):
  param_3 = upleg   (reads model t and q; proto[0x23])
  param_4 = parent  (reads model q only;  proto[0x20])
  param_5 = leg     (reads model t and q; proto[0x24])
  param_6 = foot    (reads model t only;  proto[0x25])
  param_7 = target  (stored only;         proto[0x21])
  param_8 = pole    (stored only;         proto[0x22])

Proto indices labelled with certainty (read out of bake, used by core/solve/evaluate):
  [0x00..0x02]  foot - upleg (unnormalized) rotated into the upleg bind frame (conj(q_upleg))
  [0x03..0x05]  a vector perpendicular to [0..2] (axis-picking fallback; unit only if [0..2] is)
  [0x06..0x08]  unit bend-plane normal (cross of upleg->foot and leg->foot style vectors,
                computed in the upleg bind frame); core rotates it by q0 and uses it as the swing axis
  [0x09..0x0b]  unit direction upleg->leg, in the upleg bind frame
  [0x0c..0x0e]  unit direction leg->foot, in the upleg bind frame
  [0x0f]        L1, upleg->leg segment length
  [0x10]        L2, leg->foot segment length
  [0x11]        bind cosine = dot([0x09..0x0b], [0x0c..0x0e]) clamped to [-1,1]
  [0x12..0x15]  quaternion: upleg model q * conj(parent model q)  (solve: q1 = parent_q * this)
  [0x16..0x19]  quaternion: leg model q * conj(upleg model q)     (solve: leg local, used for q2)
  [0x1a..0x1c]  leg offset (leg - upleg) in the upleg bind frame (conj(q_upleg) applied)
  [0x1d..0x1f]  foot offset (foot - leg) in the leg bind frame (conj(q_leg) applied)
  [0x20] parent joint, [0x21] target joint, [0x22] pole joint,
  [0x23] upleg joint, [0x24] leg joint, [0x25] foot joint   (ints as stored)

The meaning of [0x00..0x08] is named from the arithmetic only.
rsqrtss + two Newton steps is modelled as 1/sqrt(max(x, TINY)).
"""
import math

TINY = 1.17549435e-38     # DAT_14583f4d0
EPS = 1.1920929e-07
IDENT = (0.0, 0.0, 0.0, 1.0)   # DAT_142f47058..64
ZERO3 = (0.0, 0.0, 0.0)        # DAT_147060d08/0c/10
DAT_147060930 = 0              # cvar, 0 -> apply the swivel


def _rsqrt(x):
    """rsqrtss + two Newton steps on max(x, tiny)."""
    return 1.0 / math.sqrt(x if x > TINY else TINY)


def qmul(a, b):
    """FUN_1402e9570(a=param_1, out=param_2, b=param_3). Hamilton product a*b."""
    fVar1 = b[0]
    fVar2 = a[3]
    fVar3 = a[1]
    fVar4 = a[0]
    fVar5 = b[1]
    fVar6 = a[2]
    fVar7 = b[2]
    fVar8 = b[3]
    x = (fVar4 * fVar8 + fVar1 * fVar2 + fVar3 * fVar7) - fVar6 * fVar5
    y = (fVar3 * fVar8 + fVar5 * fVar2 + fVar6 * fVar1) - fVar7 * fVar4
    w = ((fVar8 * fVar2 - fVar4 * fVar1) - fVar5 * fVar3) - fVar6 * fVar7
    z = (fVar6 * fVar8 + fVar7 * fVar2 + fVar5 * fVar4) - fVar3 * fVar1
    return (x, y, z, w)


def _isqrt_or0(s):
    """The recurring 'if (s <= 1.1754944e-38) 0 else 1/sqrt(s)'."""
    if s <= 1.1754944e-38:
        return 0.0
    return 1.0 / math.sqrt(s)


def bake(model_t, model_q, parent, upleg, leg, foot, target=0, pole=0):
    """FUN_141a26ce0. model_t[j]=(x,y,z), model_q[j]=(x,y,z,w) of the BIND pose.
    param_3=upleg, param_4=parent, param_5=leg, param_6=foot, param_7=target, param_8=pole."""
    param_3, param_4, param_5, param_6, param_7, param_8 = upleg, parent, leg, foot, target, pole
    p = [0.0] * 0x26
    p[0x20] = param_4
    p[0x23] = param_3
    p[0x24] = param_5
    p[0x25] = param_6
    p[0x21] = param_7
    p[0x22] = param_8
    pfVar5 = model_q[param_4]
    fVar7 = pfVar5[3]
    fVar10, fVar12, fVar17 = model_t[param_3]
    fVar9, fVar8, fVar20, fVar1 = model_q[param_3]
    fVar13, fVar18, fVar22 = model_t[param_5]
    fVar28, fVar26, fVar27, fVar16 = model_q[param_5]
    fVar2, fVar3, fVar4 = model_t[param_6]
    fVar23 = -pfVar5[2]
    fVar14 = -pfVar5[0]
    fVar19 = -pfVar5[1]
    p[0x12] = (fVar1 * fVar14 + fVar9 * fVar7 + fVar20 * fVar19) - fVar8 * fVar23
    p[0x13] = (fVar1 * fVar19 + fVar8 * fVar7 + fVar9 * fVar23) - fVar20 * fVar14
    p[0x14] = (fVar1 * fVar23 + fVar20 * fVar7 + fVar8 * fVar14) - fVar9 * fVar19
    fVar29 = -fVar9
    fVar30 = -fVar20
    fVar24 = -fVar8
    p[0x15] = ((fVar1 * fVar7 - fVar9 * fVar14) - fVar8 * fVar19) - fVar20 * fVar23
    fVar20 = fVar18 - fVar12
    p[0x17] = (fVar16 * fVar24 + fVar26 * fVar1 + fVar28 * fVar30) - fVar27 * fVar29
    fVar14 = fVar22 - fVar17
    p[0x16] = (fVar16 * fVar29 + fVar28 * fVar1 + fVar27 * fVar24) - fVar26 * fVar30
    p[0x18] = (fVar16 * fVar30 + fVar27 * fVar1 + fVar26 * fVar29) - fVar28 * fVar24
    fVar8 = fVar13 - fVar10
    p[0x19] = ((fVar16 * fVar1 - fVar28 * fVar29) - fVar26 * fVar24) - fVar27 * fVar30
    fVar11 = (fVar24 * fVar14 - fVar30 * fVar20) + fVar8 * fVar1
    fVar23 = (fVar30 * fVar8 - fVar29 * fVar14) + fVar20 * fVar1
    fVar7 = (fVar29 * fVar20 - fVar24 * fVar8) + fVar14 * fVar1
    fVar19 = fVar24 * fVar7 - fVar30 * fVar23
    fVar9 = fVar30 * fVar11 - fVar29 * fVar7
    p[0x1a] = fVar19 + fVar19 + fVar8
    fVar7 = fVar29 * fVar23 - fVar24 * fVar11
    p[0x1b] = fVar9 + fVar9 + fVar20
    p[0x1c] = fVar7 + fVar7 + fVar14
    fVar28 = -fVar28
    fVar15 = fVar3 - fVar18
    fVar27 = -fVar27
    fVar11 = fVar4 - fVar22
    fVar26 = -fVar26
    fVar21 = fVar2 - fVar13
    fVar23 = (fVar26 * fVar11 - fVar27 * fVar15) + fVar21 * fVar16
    fVar19 = (fVar27 * fVar21 - fVar28 * fVar11) + fVar15 * fVar16
    fVar25 = fVar10 - fVar13
    fVar7 = (fVar28 * fVar15 - fVar26 * fVar21) + fVar11 * fVar16
    fVar9 = fVar26 * fVar7 - fVar27 * fVar19
    fVar27 = fVar27 * fVar23 - fVar28 * fVar7
    fVar28 = fVar28 * fVar19 - fVar26 * fVar23
    fVar7 = fVar12 - fVar18
    p[0x1d] = fVar9 + fVar9 + fVar21
    p[0x1e] = fVar27 + fVar27 + fVar15
    p[0x1f] = fVar28 + fVar28 + fVar11
    fVar9 = fVar17 - fVar22
    fVar28 = _isqrt_or0(fVar7 * fVar7 + fVar25 * fVar25 + fVar9 * fVar9)
    fVar26 = _isqrt_or0(fVar15 * fVar15 + fVar21 * fVar21 + fVar11 * fVar11)
    fVar27 = fVar11 * fVar26 * fVar7 * fVar28 - fVar15 * fVar26 * fVar9 * fVar28
    fVar16 = fVar15 * fVar26 * fVar25 * fVar28 - fVar21 * fVar26 * fVar7 * fVar28
    fVar26 = fVar21 * fVar26 * fVar9 * fVar28 - fVar11 * fVar26 * fVar25 * fVar28
    fVar28 = (fVar24 * fVar16 - fVar30 * fVar26) + fVar27 * fVar1
    fVar9 = (fVar30 * fVar27 - fVar29 * fVar16) + fVar26 * fVar1
    fVar7 = (fVar29 * fVar26 - fVar24 * fVar27) + fVar16 * fVar1
    fVar19 = fVar24 * fVar7 - fVar30 * fVar9
    fVar7 = fVar30 * fVar28 - fVar29 * fVar7
    fVar27 = fVar19 + fVar19 + fVar27
    fVar26 = fVar7 + fVar7 + fVar26
    fVar7 = fVar29 * fVar9 - fVar24 * fVar28
    fVar16 = fVar7 + fVar7 + fVar16
    fVar7 = _isqrt_or0(fVar26 * fVar26 + fVar27 * fVar27 + fVar16 * fVar16)
    fVar17 = fVar4 - fVar17
    fVar10 = fVar2 - fVar10
    p[7] = fVar7 * fVar26
    fVar12 = fVar3 - fVar12
    p[8] = fVar7 * fVar16
    p[6] = fVar7 * fVar27
    fVar26 = (fVar24 * fVar17 - fVar30 * fVar12) + fVar10 * fVar1
    fVar9 = (fVar30 * fVar10 - fVar29 * fVar17) + fVar12 * fVar1
    fVar7 = (fVar29 * fVar12 - fVar24 * fVar10) + fVar17 * fVar1
    fVar28 = fVar24 * fVar7 - fVar30 * fVar9
    fVar10 = fVar28 + fVar28 + fVar10
    fVar28 = fVar30 * fVar26 - fVar29 * fVar7
    p[0] = fVar10
    fVar7 = fVar29 * fVar9 - fVar24 * fVar26
    fVar12 = fVar28 + fVar28 + fVar12
    p[1] = fVar12
    fVar17 = fVar7 + fVar7 + fVar17
    p[2] = fVar17
    fVar9 = abs(fVar12)
    fVar7 = abs(fVar10)
    if (fVar9 < fVar7) or (abs(fVar17) < fVar7):
        if (fVar7 < fVar9) or (abs(fVar17) < fVar9):
            fVar7 = 0.0
            fVar17 = fVar10
        else:
            fVar12 = fVar17
            fVar17 = 0.0
            fVar7 = fVar10
        fVar10 = -fVar12
    else:
        fVar17 = -fVar17
        fVar10 = 0.0
        fVar7 = fVar12
    p[3] = fVar10
    p[4] = fVar17
    p[5] = fVar7
    fVar17 = (fVar24 * fVar14 - fVar30 * fVar20) + fVar8 * fVar1
    fVar12 = (fVar30 * fVar8 - fVar29 * fVar14) + fVar20 * fVar1
    fVar7 = (fVar29 * fVar20 - fVar24 * fVar8) + fVar14 * fVar1
    fVar10 = fVar24 * fVar7 - fVar30 * fVar12
    fVar8 = fVar10 + fVar10 + fVar8
    fVar10 = fVar30 * fVar17 - fVar29 * fVar7
    p[9] = fVar8
    fVar7 = fVar29 * fVar12 - fVar24 * fVar17
    fVar20 = fVar10 + fVar10 + fVar20
    p[10] = fVar20
    p[0xb] = fVar7 + fVar7 + fVar14
    fVar7 = math.sqrt(fVar8 * fVar8 + fVar20 * fVar20 + p[0xb] * p[0xb])
    fVar13 = fVar13 - fVar2
    fVar18 = fVar18 - fVar3
    fVar22 = fVar22 - fVar4
    p[0xf] = fVar7
    fVar7 = 1.0 / fVar7
    p[9] = fVar7 * p[9]
    p[10] = fVar7 * p[10]
    p[0xb] = fVar7 * p[0xb]
    fVar17 = (fVar24 * fVar22 - fVar30 * fVar18) + fVar13 * fVar1
    fVar12 = (fVar30 * fVar13 - fVar29 * fVar22) + fVar18 * fVar1
    fVar7 = (fVar29 * fVar18 - fVar24 * fVar13) + fVar22 * fVar1
    fVar10 = fVar24 * fVar7 - fVar30 * fVar12
    fVar8 = fVar30 * fVar17 - fVar29 * fVar7
    fVar7 = fVar29 * fVar12 - fVar24 * fVar17
    fVar13 = fVar10 + fVar10 + fVar13
    fVar18 = fVar8 + fVar8 + fVar18
    p[0xc] = fVar13
    fVar22 = fVar7 + fVar7 + fVar22
    p[0xd] = fVar18
    p[0xe] = fVar22
    extraout_XMM0_Da = math.sqrt(fVar13 * fVar13 + fVar18 * fVar18 + fVar22 * fVar22)
    p[0x10] = extraout_XMM0_Da
    fVar12 = 1.0 / extraout_XMM0_Da
    fVar7 = p[0xd]
    fVar10 = p[0xc]
    p[0xe] = fVar12 * p[0xe]
    p[0xd] = fVar12 * fVar7
    p[0xc] = fVar12 * fVar10
    fVar7 = fVar12 * fVar7 * p[10] + fVar12 * fVar10 * p[9] + p[0xe] * p[0xb]
    if 1.0 <= fVar7:
        fVar7 = 1.0
    if fVar7 <= -1.0:
        fVar7 = -1.0
    p[0x11] = fVar7
    return p


def core(proto, target_pos, q0, root_pos):
    """FUN_141a25f50(param_1=proto, param_2=target_pos, param_3=q0, param_4=root_pos,
    param_5=out_a, param_6=out_b) -> (ok, out_a, out_b)."""
    param_1, param_2, param_3, param_4 = proto, target_pos, q0, root_pos
    fVar8 = param_1[0]
    fVar5 = param_3[3]
    fVar12 = param_1[1]
    fVar14 = param_1[2]
    fVar17 = param_4[0]
    fVar23 = param_3[0]
    fVar19 = param_3[1]
    fVar24 = param_3[2]
    fVar18 = (fVar14 * fVar19 - fVar12 * fVar24) + fVar8 * fVar5
    fVar15 = (fVar8 * fVar24 - fVar14 * fVar23) + fVar12 * fVar5
    fVar5 = (fVar12 * fVar23 - fVar8 * fVar19) + fVar14 * fVar5
    fVar9 = fVar19 * fVar5 - fVar24 * fVar15
    fVar28 = fVar24 * fVar18 - fVar23 * fVar5
    fVar18 = fVar23 * fVar15 - fVar19 * fVar18
    fVar21 = fVar17 - param_2[0]
    fVar5 = param_4[1]
    fVar15 = param_4[2]
    fVar10 = fVar5 - param_2[1]
    fVar20 = fVar15 - param_2[2]
    if (EPS < abs(fVar21 - ZERO3[0])) or (EPS < abs(fVar10 - ZERO3[1])) or (EPS < abs(fVar20 - ZERO3[2])):
        fVar6 = fVar10 * fVar10 + fVar21 * fVar21 + fVar20 * fVar20
        fVar7 = fVar6
        if fVar6 <= TINY:
            fVar7 = TINY
        fVar13 = 1.0 / math.sqrt(fVar7)          # rsqrtss + 2 Newton on fVar7
        fVar2 = param_1[0x10]
        fVar10 = fVar10 * fVar13
        fVar20 = fVar20 * fVar13
        fVar7 = param_1[0xf]
        fVar21 = fVar21 * fVar13
        fVar4 = param_1[0x11]
        fVar6 = ((fVar7 * fVar7 + fVar2 * fVar2) - fVar13 * fVar6 * fVar13 * fVar6) / (fVar7 * fVar2 + fVar7 * fVar2)
        fVar7 = -1.0
        if -1.0 <= fVar6:
            fVar7 = fVar6
        fVar6 = 1.0
        if fVar7 <= 1.0:
            fVar6 = fVar7
        fVar2 = 1.0 - fVar6 * fVar6
        fVar13 = (1.0 - fVar4 * fVar4) * fVar2
        fVar7 = fVar13
        if fVar13 <= TINY:
            fVar7 = TINY
        r = 1.0 / math.sqrt(fVar7)               # rsqrt of fVar7, two Newton
        fVar2 = abs((r * fVar13 + fVar4 * fVar6 + 1.0) * 0.5)
        fVar7 = fVar2
        if fVar2 <= TINY:
            fVar7 = TINY
        r = 1.0 / math.sqrt(fVar7)
        fVar2 = r * fVar2
        fVar4 = abs(1.0 - fVar2 * fVar2)
        fVar7 = fVar4
        if fVar4 <= TINY:
            fVar7 = TINY
        r = 1.0 / math.sqrt(fVar7)
        fVar22 = 0.0
        if param_1[0x11] - fVar6 <= 0.0:
            if param_1[0x11] - fVar6 < 0.0:
                fVar22 = -1.0
        else:
            fVar22 = 1.0
        fVar6 = param_1[8]
        fVar11 = param_1[7]
        fVar16 = param_1[6]
        fVar26 = param_3[3]
        fVar22 = r * fVar4 * fVar22
        fVar13 = (fVar6 * fVar19 - fVar11 * fVar24) + fVar16 * fVar26
        fVar4 = (fVar16 * fVar24 - fVar6 * fVar23) + fVar11 * fVar26
        fVar7 = (fVar11 * fVar23 - fVar16 * fVar19) + fVar6 * fVar26
        fVar19 = param_3[1]
        out_a3 = fVar2                              # param_5[3]
        fVar26 = fVar24 * fVar13 - fVar7 * fVar23
        fVar24 = fVar7 * fVar19 - fVar24 * fVar4
        fVar23 = fVar23 * fVar4 - fVar19 * fVar13
        fVar27 = (fVar26 + fVar26 + fVar11) * fVar22
        fVar25 = (fVar24 + fVar24 + fVar16) * fVar22
        out_a1 = fVar27                             # param_5[1]
        out_a0 = fVar25                             # *param_5
        fVar22 = (fVar23 + fVar23 + fVar6) * fVar22
        out_a2 = fVar22                             # param_5[2]
        fVar23 = param_1[0xb]
        fVar19 = param_1[10]
        fVar24 = param_1[9]
        fVar7 = param_3[3]
        fVar6 = param_3[1]
        fVar4 = param_3[0]
        fVar13 = param_3[2]
        fVar26 = (fVar23 * fVar6 - fVar19 * fVar13) + fVar24 * fVar7
        fVar16 = (fVar24 * fVar13 - fVar23 * fVar4) + fVar19 * fVar7
        fVar7 = (fVar19 * fVar4 - fVar24 * fVar6) + fVar23 * fVar7
        fVar11 = fVar6 * fVar7 - fVar13 * fVar16
        fVar13 = fVar13 * fVar26 - fVar4 * fVar7
        fVar7 = param_1[0xf]
        fVar6 = fVar4 * fVar16 - fVar6 * fVar26
        fVar24 = param_4[0] + (fVar11 + fVar11 + fVar24) * fVar7
        fVar19 = param_4[1] + (fVar13 + fVar13 + fVar19) * fVar7
        fVar8 = (fVar17 + fVar9 + fVar9 + fVar8) - fVar24
        fVar23 = param_4[2] + (fVar6 + fVar6 + fVar23) * fVar7
        fVar9 = (fVar28 + fVar28 + fVar12 + fVar5) - fVar19
        fVar15 = (fVar18 + fVar18 + fVar14 + fVar15) - fVar23
        fVar17 = (fVar15 * fVar27 - fVar9 * fVar22) + fVar8 * fVar2
        fVar14 = (fVar8 * fVar22 - fVar15 * fVar25) + fVar9 * fVar2
        fVar5 = (fVar9 * fVar25 - fVar8 * fVar27) + fVar15 * fVar2
        fVar12 = fVar27 * fVar5 - fVar22 * fVar14
        fVar5 = fVar22 * fVar17 - fVar25 * fVar5
        fVar24 = param_4[0] - (fVar24 + fVar12 + fVar12 + fVar8)
        fVar8 = fVar25 * fVar14 - fVar27 * fVar17
        fVar5 = param_4[1] - (fVar19 + fVar5 + fVar5 + fVar9)
        fVar12 = param_4[2] - (fVar23 + fVar8 + fVar8 + fVar15)
        fVar8 = fVar5 * fVar5 + fVar24 * fVar24 + fVar12 * fVar12
        if fVar8 <= TINY:
            fVar8 = TINY
        fVar8 = 1.0 / math.sqrt(fVar8)
        fVar24 = fVar24 * fVar8
        fVar5 = fVar5 * fVar8
        fVar12 = fVar12 * fVar8
        fVar8 = fVar5 * fVar10 + fVar24 * fVar21 + fVar12 * fVar20 + 1.0
        if fVar8 <= EPS:
            fVar8 = abs(fVar5)
            fVar14 = abs(fVar24)
            if (fVar8 < fVar14) or (abs(fVar12) < fVar14):
                if (fVar14 < fVar8) or (abs(fVar12) < fVar8):
                    fVar14 = 0.0
                    fVar12 = fVar24
                else:
                    fVar5 = fVar12
                    fVar12 = 0.0
                    fVar14 = fVar24
                fVar17 = -fVar5
            else:
                fVar12 = -fVar12
                fVar17 = 0.0
                fVar14 = fVar5
            fVar8 = 0.0
        else:
            fVar17 = fVar5 * fVar20 - fVar12 * fVar10
            fVar14 = fVar24 * fVar10 - fVar5 * fVar21
            fVar12 = fVar12 * fVar21 - fVar24 * fVar20
        if fVar12 * fVar12 + fVar17 * fVar17 + fVar14 * fVar14 + fVar8 * fVar8 <= 1.1754944e-38:
            fVar5 = 0.0
        else:
            fVar5 = 1.0 / math.sqrt(fVar12 * fVar12 + fVar17 * fVar17 + fVar14 * fVar14 + fVar8 * fVar8)
        out_b = (fVar17 * fVar5, fVar12 * fVar5, fVar14 * fVar5, fVar8 * fVar5)
        return True, (out_a0, out_a1, out_a2, out_a3), out_b
    return False, IDENT, IDENT


def solve(proto, root_pos, parent_q, target_pos, swivel_q):
    """FUN_141a26940(param_1=rootPos, param_2=parentModelQ, param_3=proto, param_4=target,
    param_5=out_q1, param_6=out_q2). target = {pos, q, swivel_q(+0x1c)}; only the swivel
    is read here, the position goes to core. Returns (q1, q2)."""
    param_5 = qmul(parent_q, tuple(proto[0x12:0x16]))      # FUN_1402e9570(param_2, local_88, param_3+0x48)
    if DAT_147060930 == 0:
        param_5 = qmul(swivel_q, param_5)                  # FUN_1402e9570(param_4+0x1c, local_88, param_5)
    ok, a, b = core(proto, target_pos, param_5, root_pos)  # local_98.. = a ; local_88 = b
    local_98, local_94, local_90, local_8c = a
    local_a8, local_a4, local_a0, local_9c = qmul(param_5, tuple(proto[0x16:0x1a]))  # param_3+0x58
    fVar9 = (local_9c * local_98 + local_8c * local_a8 + local_94 * local_a0) - local_a4 * local_90
    fVar7 = (local_9c * local_94 + local_8c * local_a4 + local_a8 * local_90) - local_98 * local_a0
    fVar1 = param_5[3]
    fVar6 = (local_9c * local_90 + local_8c * local_a0 + local_98 * local_a4) - local_a8 * local_94
    fVar4 = -param_5[1]
    fVar3 = -param_5[0]
    fVar5 = -param_5[2]
    fVar8 = ((local_8c * local_9c - local_98 * local_a8) - local_94 * local_a4) - local_90 * local_a0
    q2 = ((fVar3 * fVar8 + fVar1 * fVar9 + fVar4 * fVar6) - fVar5 * fVar7,
          (fVar4 * fVar8 + fVar1 * fVar7 + fVar5 * fVar9) - fVar3 * fVar6,
          (fVar5 * fVar8 + fVar1 * fVar6 + fVar3 * fVar7) - fVar4 * fVar9,
          ((fVar1 * fVar8 - fVar3 * fVar9) - fVar4 * fVar7) - fVar5 * fVar6)
    q1 = qmul(b, param_5)                                  # FUN_1402e9570(local_88, &local_98, param_5)
    return q1, q2


def evaluate(proto, root_pos, parent_q, target_pos, target_q, pole_x, pole_w):
    """FUN_141a29310 loop body for one job (model space). pfVar7[k] == proto[k + 0x1c].
    Returns dict(upleg_q, leg_t, leg_q, foot_t, foot_q)."""
    pf = lambda k: proto[k + 0x1c]
    local_e8, local_e4, local_e0 = target_pos
    local_dc_uStack_d4 = tuple(target_q)
    fVar10 = pole_x
    local_c0 = pole_w
    local_128 = root_pos[0]
    local_128_4 = root_pos[1]
    local_120 = root_pos[2]
    local_f8_uStack = tuple(parent_q)
    if fVar10 < 0.0:
        local_c0 = -local_c0
        fVar10 = -fVar10
    fVar14 = local_e8 - local_128
    fVar15 = local_e4 - local_128_4
    fVar16 = local_e0 - local_120
    fVar8 = _isqrt_or0(fVar15 * fVar15 + fVar14 * fVar14 + fVar16 * fVar16)
    local_cc = fVar14 * fVar8 * fVar10
    local_c8 = fVar15 * fVar8 * fVar10
    local_c4 = fVar16 * fVar8 * fVar10
    swivel_q = (local_cc, local_c8, local_c4, local_c0)
    q1, q2 = solve(proto, (local_128, local_128_4, local_120), local_f8_uStack,
                   (local_e8, local_e4, local_e0), swivel_q)
    local_118, local_114, local_110, local_10c = q1
    local_108, local_104, local_100, local_fc = q2
    local_f_dc = local_dc_uStack_d4
    fVar10 = pf(0)
    fVar11 = (local_fc * local_118 + local_10c * local_108 + local_114 * local_100) - local_104 * local_110
    fVar14 = pf(-1)
    fVar12 = (local_fc * local_114 + local_10c * local_104 + local_108 * local_110) - local_118 * local_100
    fVar22 = (local_fc * local_110 + local_10c * local_100 + local_118 * local_104) - local_108 * local_114
    fVar15 = pf(-2)
    fVar21 = ((local_10c * local_fc - local_118 * local_108) - local_114 * local_104) - local_110 * local_100
    fVar13 = (fVar10 * local_114 - local_110 * fVar14) + local_10c * fVar15
    fVar8 = (local_110 * fVar15 - fVar10 * local_118) + local_10c * fVar14
    fVar16 = (local_118 * fVar14 - local_114 * fVar15) + fVar10 * local_10c
    fVar19 = local_114 * fVar16 - local_110 * fVar8
    fVar17 = local_110 * fVar13 - local_118 * fVar16
    fVar16 = pf(1)
    fVar13 = local_118 * fVar8 - local_114 * fVar13
    fVar20 = fVar19 + fVar19 + fVar15 + local_128
    fVar15 = pf(2)
    fVar8 = pf(3)
    fVar18 = fVar17 + fVar17 + fVar14 + local_128_4
    fVar19 = fVar13 + fVar13 + fVar10 + local_120
    fVar17 = (fVar12 * fVar8 - fVar22 * fVar15) + fVar21 * fVar16
    fVar13 = (fVar22 * fVar16 - fVar11 * fVar8) + fVar21 * fVar15
    fVar10 = (fVar11 * fVar15 - fVar12 * fVar16) + fVar21 * fVar8
    fVar14 = fVar12 * fVar10 - fVar22 * fVar13
    fVar16 = fVar14 + fVar14 + fVar16 + fVar20
    fVar10 = fVar22 * fVar17 - fVar11 * fVar10
    fVar14 = fVar10 + fVar10 + fVar15 + fVar18
    fVar10 = fVar11 * fVar13 - fVar12 * fVar17
    fVar10 = fVar10 + fVar10 + fVar8 + fVar19
    return {
        "upleg_q": (local_118, local_114, local_110, local_10c),   # slot pfVar7[8]
        "leg_t": (fVar20, fVar18, fVar19),                          # slot pfVar7[9]
        "leg_q": (fVar11, fVar12, fVar22, fVar21),
        "foot_t": (fVar16, fVar14, fVar10),                         # slot pfVar7[10]
        "foot_q": local_f_dc,                                       # := target model q
    }
