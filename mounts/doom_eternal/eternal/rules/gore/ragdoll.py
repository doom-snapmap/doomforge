"""Eternal havok ragdolls -> DOOM 2016 articulatedFigure decls.

2016's articulated figure is the idTech text grammar its parsers read
(Vulkan 13954591: body FUN_1419fbbb0, ballAndSocketJoint FUN_1419fb600,
universalJoint FUN_1419fde40, hinge FUN_1419fc840; .local/shared-ghidra/ty12-*):
a ``settings`` block, ``body`` blocks (joint, mod, model shape, origin,
angles, density, frictions, contents, clipMask, containedJoints) and
constraints between bodies.  Eternal names a havok ragdoll file instead
(``havokragdoll``) whose records carry, per body, the bound joint, the
contained joints, the bind position and a capsule radius, and per
constraint the parent and child bodies, friction, the kind (ball and socket
with a cone limit, or hinge with two limits) and the twist axis.

The conversion keeps Eternal's topology, joints, constraint frictions, cone
and hinge limits and radii; the figure's settings and each body's frictions
and bounce are 2016's own (``SETTINGS_2016``: Eternal's figure load applies
none of its settings, and its havok record holds no body friction).  Each
capsule is expressed as the box 2016 writes: the box
runs along the body's bone (from its joint to the joint of its child body,
or for an end body to its farthest skeleton descendant) and is two radii
wide.  A hinge turns about its child joint's own bind-pose Y axis (``hinge_axis``), signed so Eternal's signed
limits bend each joint the way it bends in Eternal.
"""

from __future__ import annotations

import math

from mounts.doom_eternal.eternal.read.gore import Ragdoll, Skeleton
from mounts.sdk.doom2016.units import UNITS_PER_METRE

# The settings keys a figure writes, in 2016's order: 2016's values (SETTINGS_2016) where it has them, else Eternal's
# settings block (the skin, contents, clipMask, selfCollision; its solver constants below).
SETTINGS_KEYS = ("skin", "defaultBouncyness", "defaultLinearFriction", "defaultAngularFriction",
                 "defaultContactFriction", "defaultConstraintFriction", "suspendSpeed", "noMoveTime",
                 "noMoveTranslation", "noMoveRotation", "minMoveTime", "maxMoveTime", "contents", "clipMask",
                 "selfCollision")
# The density every shipped 2016 demon figure but the light ones writes
# (585 of 1,032 bodies); Eternal's havok masses are not in the record.
DENSITY = "0.0005"
# Eternal's clip material (textures/common/af_default) is not a 2016
# material; 2016's own AI figures name this engine-generic one.
CLIP_MATERIAL = "textures/common/ai_hitbox"


# A figure's settings are DOOM 2016's own (R-ST1). 2016's figure load (VK 13954591 FUN_141656d44, lines 72-76) hands the
# decl's settings to the physics: the default frictions (FUN_141649080, decl +0x74 .. +0x7c), suspendSpeed
# (FUN_14164a570, +0x84, +0x8c), noMoveTime, noMoveTranslation and noMoveRotation (FUN_14164a5b0 into physics +0x2f8 ..
# +0x300) and minMoveTime, maxMoveTime (FUN_14164a590). Eternal's figure load (Eternal 25216728 FUN_14047f9e0, the same
# "is missing pose anim" error) calls none of them: its ragdolls are havok's (``havokragdoll``) and the settings are
# parsed into idDeclAF (FUN_1404b331d) without reaching the load (read on that path; no other reader found, inferred).
# Eternal's numbers there are inert: 70 of its 109 figures write idTech 6's text unconverted (noMoveTranslation 10,
# "{{ units = m }}"), 33 the same in metres (0.191), one all zeros and frictions 1. Its havok record gives a body its mass,
# position and radius and a constraint its friction and limits (``read.gore.type_ragdoll``), but no body friction or
# bounce (the one other float, +0 of each body run, is 0.2988 on every body of every ragdoll read). So every figure, and
# every body the figure's defaults fill, writes what 2016's own demon figures write (the 54 stock figures under
# characters/monsters, 48 of them alike): frictions 0.5, contact 0.5, constraint 0.1, bouncyness 0, maxMoveTime 15 (47 of
# 54); suspendSpeed 20, 30, 40, 60, noMoveTime 1, noMoveTranslation 10, noMoveRotation 10 and minMoveTime -1 on all of
# them (and on all 151 stock figures; the engine's default figure text, VK 0x1428df630, writes the same rest numbers).
SETTINGS_2016 = {"defaultBouncyness": "0", "defaultLinearFriction": "0.5", "defaultAngularFriction": "0.5",
                 "defaultContactFriction": "0.5", "defaultConstraintFriction": "0.1", "suspendSpeed": "20, 30, 40, 60",
                 "noMoveTime": "1", "noMoveTranslation": "10", "noMoveRotation": "10", "minMoveTime": "-1",
                 "maxMoveTime": "15"}


def _f(x: float) -> str:
    if abs(x) < 5e-7:
        return "0"
    s = f"{x:.6f}".rstrip("0").rstrip(".")
    return s if s != "-0" else "0"


def _v(v) -> str:
    return "( " + ", ".join(_f(x) for x in v) + " )"


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _len(v) -> float:
    return math.sqrt(sum(x * x for x in v))


def _angles(d) -> tuple[float, float, float]:
    """idAngles (pitch, yaw, roll) whose forward axis is ``d``."""
    n = _len(d)
    x, y, z = (c / n for c in d)
    yaw = math.degrees(math.atan2(y, x))
    pitch = -math.degrees(math.asin(max(-1.0, min(1.0, z))))
    return pitch, yaw, 0.0


def _bend_direction(joint: str) -> tuple[float, float, float]:
    """The model axis a limb's hinge turns about in a T-pose bind: knees and ankles the lateral one, elbows and wrists
    the vertical one; its sign is the one Eternal's signed hinge limits assume (TY12: they bend each joint of the first
    ported demon's own figure the way it bends in Eternal)."""
    j = joint.lower()
    if "leg" in j or "foot" in j:
        return (0.0, 1.0, 0.0)
    return (0.0, 0.0, -1.0)


# A hinge turns about its child joint's own Y axis in the bind pose (R-RG1). Eternal's havok hinge record carries no
# axis (its +32 vector is zero on every hinge read), and its clips bend the hinged joints about that joint's local Y:
# at the ragdoll starts of the two ported demons' cut clips the off-axis angle about it is 0.0 degrees on the 11 elbow,
# knee and leg hinges a clip bends (the model axis left them up to 57 off; wrists, ankles and a leg a row breaks off
# first stay where they were, work/RG1/tools/conerr.py), and every hinge of the first ported demon's main figure is
# exactly +-local Y (a T-pose, where it equals the model axis _bend_direction gives). DOOM 2016's own hinges lie along a
# joint axis too: 311 of its demon figures' 320 hinges within 0.99 of one of their child joint's bind axes, the least
# 0.912 (work/RG1/stock-hingeaxes.txt). On a bind that is no T-pose the model axis is not the joint's: the first port's
# cut figure (arms hanging 41 degrees down) wrote its elbows and wrist 48 degrees off, and at the ragdoll start the
# solver turned the arm chain at its angular cap (313 rad/s, read live in idAFBody.current) and threw the body
# thousands of units (R-AR4 12.4b); with the joint's axis it lies still (live, R-RG1). Grade: read (Eternal's data,
# 2016's figures), watched (the throw and the fix).
HINGE_AXIS_ROW = 1


def hinge_axis(joint: str, skel: Skeleton | None = None) -> tuple[float, float, float]:
    """The hinge axis of the constraint whose child body is bound to ``joint``: the joint's bind-pose Y axis in model
    space, signed to agree with the limb's bend direction (so Eternal's signed limits keep their meaning); the bend
    direction alone for a skeleton whose joint axes were not read."""
    ref = _bend_direction(joint)
    if skel is None or not skel.axes:
        return ref
    y = skel.axes[skel.index(joint)][HINGE_AXIS_ROW]
    s = 1.0 if sum(a * b for a, b in zip(ref, y)) >= 0.0 else -1.0
    return tuple(0.0 if abs(c) < 5e-7 else s * c for c in y)


def _plain(value: str) -> str:
    """Eternal writes some constants in exponent form (9.99999975e-06); 2016's
    own figures write plain decimals (0.00001), so write those."""
    try:
        x = float(value)
    except ValueError:
        return value
    if "e" not in value.lower():
        return value
    s = f"{x:.10f}".rstrip("0").rstrip(".")
    return s or "0"


# DOOM 2016 has no figure-wide joint mod: its settings parser (Vulkan 13954591 FUN_1419fcda0) refuses any other token
# ("unknown token %s in settings"), its idDeclAF has no such member, and neither renderer's executable holds the
# words. Each body's own ``mod`` is what 2016 has: the body parser (FUN_1419fbbb0) reads ``orientation`` (0),
# ``position`` (1) or ``both`` (2) (FUN_1419faf00), and idAnimator_AF's load (FUN_1416576a0 -> FUN_141651cc0) makes
# it the joint mod that sets the joint from its body while the figure drives the model (1 axis, 2 origin, 3 both).
# Eternal's figure settings ``doOverrideJointMods 1`` with ``overrideJointMod <mod>`` give every body that mod (its
# idDeclAF members of those names; how the override reaches each body is inferred from them); 65 of Eternal's
# figures write it, the cut bodies among them. The figure's mod is written on every body. Grade: read (2016),
# inferred (Eternal's override).
JOINT_MODS = {"orientation": "orientation", "axis": "orientation", "origin": "position", "position": "position",
              "both": "both"}


def override_joint_mod(settings: dict[str, str]) -> str | None:
    """The 2016 ``mod`` every body of the figure writes when its Eternal settings override the joint mods, else
    None. Raises ValueError for a mod word neither game has."""
    if (settings.get("doOverrideJointMods") or "0").strip() not in ("1", "true"):
        return None
    word = (settings.get("overrideJointMod") or "").strip().strip('"').lower()
    if word not in JOINT_MODS:
        raise ValueError(f"overrideJointMod {word!r}: not a joint mod (orientation, origin or both)")
    return JOINT_MODS[word]


def _settings_lines(settings: dict[str, str], model: str) -> list[str]:
    lines = ["settings {", f'\tmodel "{model}"']
    for k in SETTINGS_KEYS:
        v = SETTINGS_2016.get(k, settings.get(k))
        if v is None:
            continue
        if k == "skin":
            v = '""'
        lines.append(f"\t{k} {_plain(v)}")
    lines.append(f'\tclipMaterial "{CLIP_MATERIAL}"')
    for blk in ("solverConstants", "syncSolverConstants"):
        body = settings.get(blk)
        if body:
            lines.append(f"\t{blk} {{")
            lines += [f"\t\t{a} {_plain(b)}" for a, b in body]
            lines.append("\t}")
    lines.append("}")
    return lines


def parse_settings(text: str) -> dict:
    """Eternal ``articulatedfigure`` settings (the same text grammar)."""
    out: dict = {}
    body = text[text.index("settings"):]
    depth, block, block_rows = 0, None, []
    for raw in body.splitlines()[1:]:
        line = raw.strip()
        if not line:
            continue
        if line == "}":
            if block:
                out[block] = block_rows
                block, block_rows = None, []
                continue
            break
        if line.endswith("{"):
            block = line[:-1].strip()
            continue
        key, _, val = line.partition(" ")
        if block:
            block_rows.append((key, val.strip()))
        else:
            out[key] = val.strip()
    return out


def build_af(rd: Ragdoll, skel: Skeleton, model: str, settings: dict, *, scale: float = 1.0) -> tuple[str, dict]:
    """The 2016 articulatedFigure text for one ragdoll on one skeleton."""
    if scale != 1.0:
        from dataclasses import replace
        skel = replace(skel, positions=[tuple(c * scale for c in pos) for pos in skel.positions])
    unit_scale = UNITS_PER_METRE * scale

    bodies = {b.joint: b for b in rd.bodies}
    children: dict[str, list[str]] = {j: [] for j in bodies}
    parent_of: dict[str, str] = {}
    for c in rd.constraints:
        children[c.parent].append(c.child)
        parent_of[c.child] = c.parent
    root = next(j for j in bodies if j not in parent_of)
    figure_mod = override_joint_mod(settings)

    def bname(j: str) -> str:
        return "body_" + skel.exact(j)

    lines = ["{", ""] + _settings_lines(settings, model) + [""]
    report_bodies = []
    for j, b in bodies.items():
        p = skel.pos(j)
        r = b.radius_m * unit_scale
        kids = children[j]
        if j == root and len(kids) > 1:
            # the pelvis: Eternal's capsule runs across the hips (between the thighs)
            ys = [skel.pos(k)[1] for k in kids if abs(skel.pos(k)[1] - p[1]) > 1.0]
            half = (max(ys) - min(ys)) / 2.0 if ys else r
            centre, along, angles = p, half + r, (0.0, 90.0, 0.0)
        else:
            if kids:
                tips = [skel.pos(k) for k in kids]
                tip = tuple(sum(t[i] for t in tips) / len(tips) for i in range(3))
            else:
                base = skel.pos(parent_of[j]) if j in parent_of else (p[0], p[1], p[2] + 1.0)
                d = _sub(p, base)
                dn = _len(d) or 1.0
                best = max((sum((skel.positions[i][k] - p[k]) * d[k] / dn for k in range(3)), i)
                           for i in skel.descendants(j)) if skel.descendants(j) else (0.0, None)
                reach = max(best[0], 2.0 * r)
                tip = tuple(p[k] + d[k] / dn * reach for k in range(3))
            seg = _sub(tip, p)
            length = _len(seg)
            centre = tuple(p[k] + seg[k] / 2.0 for k in range(3))
            along = length / 2.0 + r / 2.0
            angles = _angles(seg)
        lines += [f'body "{bname(j)}" {{',
                  f'\tjoint "{skel.exact(j)}"',
                  f"\tmod {figure_mod or ('both' if j == root else 'orientation')}",
                  f"\tmodel box( {_v((-along, -r, -r))}, {_v((along, r, r))} )",
                  f"\torigin {_v(centre)}"]
        if j != root or angles != (0.0, 0.0, 0.0):
            lines.append(f"\tangles {_v(angles)}")
        contained = " ".join(("*" if t.startswith("*") else "") + skel.exact(t.lstrip("*"))
                             for t in b.contained.split() if skel.has(t.lstrip("*")))
        lines += [f"\tdensity {DENSITY}",
                  f"\tlinearFriction {SETTINGS_2016['defaultLinearFriction']}",
                  f"\tangularFriction {SETTINGS_2016['defaultAngularFriction']}",
                  f"\tcontactFriction {SETTINGS_2016['defaultContactFriction']}",
                  "\tcontents corpse",
                  f"\tclipMask {settings.get('clipMask', 'solid')}",
                  "\tselfCollision 0",
                  "\tnoSyncCollide 0",
                  "\tclearClipMaskInSolid 0",
                  f"\tbouncyness {SETTINGS_2016['defaultBouncyness']}",
                  f'\tcontainedJoints "{contained}"',
                  "}", ""]
        report_bodies.append({"body": bname(j), "joint": skel.exact(j), "radius_in": round(r, 3),
                              "half_length_in": round(along, 3), "origin": [round(x, 3) for x in centre],
                              "eternal_position_m": [round(x, 4) for x in b.position_m],
                              "bind_error_in": round(_len(_sub(tuple(x * unit_scale for x in b.position_m), p)), 3)})
    report_cons = []
    for c in rd.constraints:
        name = skel.exact(c.child)
        if c.kind == "ballAndSocket":
            ax = c.twist_axis
            lines += [f'ballAndSocketJoint "{name}" {{',
                      f'\tbody1 "{bname(c.child)}"',
                      f'\tbody2 "{bname(c.parent)}"',
                      f'\tanchor joint( "{name}" )',
                      f"\tshafts {_v(ax)}, -{_v(ax)}",
                      "\tminTwist 0",
                      "\tmaxTwist 0",
                      f"\tfriction {_f(c.friction)}",
                      f"\tconeLimit {_v(ax)}, {_f(c.cone_deg)}, {_v(ax)}",
                      "\tlimitFudge 0",
                      "\tsyncConstraint 0",
                      "}", ""]
            report_cons.append({"constraint": name, "kind": "ballAndSocketJoint", "cone": c.cone_deg})
        else:
            lo, hi = c.low_deg, c.high_deg
            ax = hinge_axis(c.child, skel)
            lines += [f'hinge "{name}" {{',
                      f'\tbody1 "{bname(c.child)}"',
                      f'\tbody2 "{bname(c.parent)}"',
                      f'\tanchor joint( "{name}" )',
                      f"\taxis {_v(ax)}",
                      "\tminTwist 0",
                      "\tmaxTwist 0",
                      f"\tfriction {_f(c.friction)}",
                      f"\tlimit {_f(lo)}, {_f(hi)}, {_f(lo + 10.0)}, {_f(hi - 10.0)}",
                      "\tlimitFudge 0",
                      "\tsyncConstraint 0",
                      "}", ""]
            report_cons.append({"constraint": name, "kind": "hinge", "limits": [round(lo, 3), round(hi, 3)],
                                "axis": list(ax)})
    lines.append("}")
    return "\n".join(lines) + "\n", {"bodies": report_bodies, "constraints": report_cons, "root": skel.exact(root),
                                     "joint_mod": figure_mod or "both on the root, orientation on every other body"}


# Every token the generated figures write, by context; each is a token the
# 13954591 parsers compare against (ty12 Ghidra envelopes) and occurs in the
# installed game's own figures.
AF_TOKENS = {
    "settings": {"model", "skin", "clipMaterial", "defaultBouncyness", "defaultLinearFriction",
                 "defaultAngularFriction", "defaultContactFriction", "defaultConstraintFriction", "suspendSpeed",
                 "noMoveTime", "noMoveTranslation", "noMoveRotation", "minMoveTime", "maxMoveTime", "contents",
                 "clipMask", "selfCollision", "solverConstants", "syncSolverConstants"},
    "body": {"joint", "mod", "model", "origin", "angles", "density", "linearFriction", "angularFriction",
             "contactFriction", "contents", "clipMask", "selfCollision", "noSyncCollide", "clearClipMaskInSolid",
             "bouncyness", "containedJoints"},
    "ballAndSocketJoint": {"body1", "body2", "anchor", "shafts", "minTwist", "maxTwist", "friction", "coneLimit",
                           "limitFudge", "syncConstraint"},
    "hinge": {"body1", "body2", "anchor", "axis", "minTwist", "maxTwist", "friction", "limit", "limitFudge",
              "syncConstraint"},
}


def af_tokens(text: str) -> dict[str, set[str]]:
    """The first token of every line, per top-level block kind."""
    out: dict[str, set[str]] = {}
    kind, depth = None, 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if depth == 1 and line.endswith("{"):
            kind = line.split()[0]
            depth += 1
            continue
        if line == "{":
            depth += 1
            continue
        if line == "}":
            depth -= 1
            continue
        if depth == 2 and kind:
            out.setdefault(kind, set()).add(line.split()[0])
        if line.endswith("{"):
            depth += 1
    return out


__all__ = ["build_af", "parse_settings", "af_tokens", "AF_TOKENS", "hinge_axis", "DENSITY", "CLIP_MATERIAL"]
