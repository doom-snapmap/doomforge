"""Convert DOOM 3 id Tech 4 ``af/*.af`` ragdolls into DOOM 2016 ``articulatedFigure`` decls.

DOOM 3's ``.af`` files are authored in Z-up entity space against the MD5mesh bind
pose. DOOM 2016's ``idDeclAF`` parser reads the direct id Tech 6 descendant of
that grammar: a ``settings`` block with 2016 solver constants, ``body`` blocks
with ``box`` collision models, ``mod both`` on root bodies and ``mod orientation``
on child bodies, explicit ``containedJoints`` lists covering the uprighted
``welded_mesh`` skeleton (including welded ``head_*`` joints), and
``ballAndSocketJoint`` / ``hinge`` constraints.
"""
from __future__ import annotations

import math
import re

import numpy as np

from mounts.doom3.doom3 import md5, read

CLIP_MATERIAL = "textures/common/ai_hitbox"
DENSITY = "0.0005"

_SOLVER_BLOCK = """\tclipMaterial "textures/common/ai_hitbox"
\tdefaultBouncyness 0
\tdefaultLinearFriction 0.5
\tdefaultAngularFriction 0.5
\tdefaultContactFriction 0.5
\tdefaultConstraintFriction 0.1
\tsuspendSpeed 20, 30, 40, 60
\tnoMoveTime 1
\tnoMoveTranslation 10
\tnoMoveRotation 10
\tminMoveTime -1
\tmaxMoveTime 15
\tcontents corpse
\tclipMask solid
\tselfCollision 0
\tsolverConstants {
\t\terrorReduction 0.5
\t\terrorReductionMax 256
\t\tlcpEpsilon 0.00001
\t\tmaxLcpEpsilon 0.001
\t\tlimitErrorReduction 0.3
\t\tlimitErrorReductionMax 256
\t\tlimitLcpEpsilon 0.0001
\t\tcontactErrorReduction 0.2
\t\tcontactErrorReductionMax 256
\t\tcontactLcpEpsilon 0.000001
\t\tuniversalErrorReduction 0.5
\t\tuniversalErrorReductionMax 256
\t\tuniversalTorsionLcpEpsilon 0.1
\t\tminTwistErrorReduction 0.1
\t\tmaxTwistErrorReduction 0.5
\t}
\tsyncSolverConstants {
\t\terrorReduction 0.5
\t\terrorReductionMax 512
\t\tlcpEpsilon 0.00001
\t\tmaxLcpEpsilon 0.001
\t\tlimitErrorReduction 0.1
\t\tlimitErrorReductionMax 128
\t\tlimitLcpEpsilon 0.000001
\t\tcontactErrorReduction 0.2
\t\tcontactErrorReductionMax 256
\t\tcontactLcpEpsilon 0.000001
\t\tuniversalErrorReduction 0.5
\t\tuniversalErrorReductionMax 512
\t\tuniversalTorsionLcpEpsilon 0.1
\t\tminTwistErrorReduction 0.1
\t\tmaxTwistErrorReduction 0.5
\t}"""


def _f(val: float) -> str:
    if not math.isfinite(val) or abs(val) < 5e-7:
        return "0"
    s = f"{float(val):.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _v(vec) -> str:
    return "( " + ", ".join(_f(float(c)) for c in vec) + " )"


def _unit3(vec, fallback=(0.0, 0.0, 1.0)) -> np.ndarray:
    arr = np.asarray(vec, dtype=float)
    n = float(np.linalg.norm(arr))
    if not math.isfinite(n) or n < 1e-6:
        return np.asarray(fallback, dtype=float)
    return arr / n


def _angles_from_dir(seg: np.ndarray) -> tuple[float, float, float]:
    n = float(np.linalg.norm(seg))
    if n < 1e-6:
        return (0.0, 0.0, 0.0)
    x, y, z = (float(c) / n for c in seg)
    yaw = math.degrees(math.atan2(y, x))
    pitch = -math.degrees(math.asin(max(-1.0, min(1.0, z))))
    return (pitch, yaw, 0.0)


def _angles_matrix(pitch_deg: float, yaw_deg: float, roll_deg: float) -> np.ndarray:
    sp, cp = math.sin(math.radians(pitch_deg)), math.cos(math.radians(pitch_deg))
    sy, cy = math.sin(math.radians(yaw_deg)), math.cos(math.radians(yaw_deg))
    sr, cr = math.sin(math.radians(roll_deg)), math.cos(math.radians(roll_deg))
    return np.array(
        [
            [cp * cy, sr * sp * cy - cr * sy, cr * sp * cy + sr * sy],
            [cp * sy, sr * sp * sy + cr * cy, cr * sp * sy - sr * cy],
            [-sp, sr * cp, cr * cp],
        ],
        dtype=float,
    )


def _parse_vec3(expr: str) -> np.ndarray | None:
    m = re.search(r"\(\s*([-+.\deE]+)\s*,\s*([-+.\deE]+)\s*,\s*([-+.\deE]+)\s*\)", expr)
    if not m:
        return None
    return np.array([float(m.group(1)), float(m.group(2)), float(m.group(3))], dtype=float)


def resolve_af_path(mount, def_name: str, fields: dict) -> str | None:
    """Locate the DOOM 3 ``af/*.af`` file for an actor entityDef, if present."""
    candidates = [fields.get("ragdoll", "").strip(), def_name.strip()]
    for raw in candidates:
        if not raw:
            continue
        stem = raw.replace("\\", "/").lower()
        if not stem.startswith("af/"):
            stem = "af/" + stem
        if not stem.endswith(".af"):
            stem += ".af"
        if stem in mount.members:
            return stem
    return None


def convert_af(
    af_text: str,
    mesh: md5.Mesh,
    *,
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0),
    model_ref: str = "",
) -> tuple[str, dict]:
    """Convert DOOM 3 ``.af`` text into a DOOM 2016 ``articulatedFigure`` decl."""
    cleaned = read.uncomment(af_text)
    outer = list(read.blocks(cleaned, "articulatedFigure"))
    inner_text = outer[0][1] if outer else cleaned

    by_lower: dict[str, int] = {}
    for i, j in enumerate(mesh.joints):
        jl = j.lower()
        by_lower[jl] = i
        if jl.startswith("d3_"):
            by_lower.setdefault(jl[3:], i)
    off_arr = np.asarray(offset, dtype=float)

    def joint_idx(name: str) -> int:
        key = name.strip().strip('"').lower()
        if key not in by_lower:
            raise ValueError(f"AF references unknown skeleton joint {name!r}")
        return by_lower[key]

    def exact_joint(name: str) -> str:
        return mesh.joints[joint_idx(name)]

    def eval_point_2016(expr: str) -> np.ndarray:
        s = expr.strip()
        m_bc = re.match(r'(?i)bonecenter\s*\(\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\)', s)
        if m_bc:
            j1, j2 = joint_idx(m_bc.group(1)), joint_idx(m_bc.group(2))
            return 0.5 * (mesh.positions[j1] + mesh.positions[j2]) * md5.SCALE
        m_j = re.match(r'(?i)joint\s*\(\s*"([^"]+)"\s*\)', s)
        if m_j:
            j = joint_idx(m_j.group(1))
            return mesh.positions[j] * md5.SCALE
        v = _parse_vec3(s)
        if v is not None:
            return (v + off_arr) * md5.SCALE
        raise ValueError(f"Unsupported DOOM 3 AF point expression: {expr!r}")

    def eval_anchor_2016(expr: str) -> str:
        s = expr.strip()
        m_j = re.match(r'(?i)joint\s*\(\s*"([^"]+)"\s*\)', s)
        if m_j:
            return f'joint( "{exact_joint(m_j.group(1))}" )'
        pt = eval_point_2016(s)
        return _v(pt)

    raw_bodies = list(read.blocks(inner_text, "body"))
    if not raw_bodies:
        raise ValueError("DOOM 3 AF contains zero body blocks")

    # Collect raw constraints first so we know body hierarchy and root bodies
    constraint_kinds = ("universalJoint", "ballAndSocketJoint", "hinge", "fixed")
    raw_constraints: list[tuple[str, str, str]] = []
    for kw in constraint_kinds:
        for cname, cbody in read.blocks(inner_text, kw):
            raw_constraints.append((kw, cname, cbody))

    body_name_map: dict[str, str] = {}
    parsed_bodies: list[dict] = []
    used_joints: set[int] = set()

    # Collect all explicit non-origin body joints first so an 'origin' root body maps cleanly to pelvis/root child
    explicit_non_origin: set[int] = set()
    for _, b_text in raw_bodies:
        mj = re.search(r'(?im)^\s*joint\s+"([^"]+)"', b_text)
        if mj:
            ji = joint_idx(mj.group(1))
            if ji > 0:
                explicit_non_origin.add(ji)

    for b_raw_name, b_text in raw_bodies:
        m_joint = re.search(r'(?im)^\s*joint\s+"([^"]+)"', b_text)
        if not m_joint:
            raise ValueError(f"AF body {b_raw_name!r} missing joint binding")
        j_id = joint_idx(m_joint.group(1))
        if j_id == 0 and len(mesh.joints) > 1:
            # DOOM 2016 idAnimator_AF::LoadBody has a broken legacy fallback for joint "origin"
            # that allocates a non-interned temporary idStr and corrupts idJointNameManager +0x30.
            # Retail 2016 binds the root `mod both` body directly to the first child of origin.
            j_id = next(
                (k for k, par in enumerate(mesh.parents) if k > 0 and par == 0 and k not in explicit_non_origin and k not in used_joints),
                next((k for k, par in enumerate(mesh.parents) if k > 0 and par == 0 and k not in used_joints), 1),
            )
        if j_id in used_joints:
            # Skip duplicate body bound to an already-owned joint
            continue
        used_joints.add(j_id)
        safe_bname = "afbody_" + re.sub(r"[^A-Za-z0-9_]+", "_", b_raw_name.strip().strip('"'))
        body_name_map[b_raw_name.lower()] = safe_bname

        m_orig = re.search(r"(?im)^\s*origin\s+(.+)$", b_text)
        origin_2016 = eval_point_2016(m_orig.group(1)) if m_orig else mesh.positions[j_id] * md5.SCALE

        m_ang = re.search(r"(?im)^\s*angles\s+(.+)$", b_text)
        ang_vec = _parse_vec3(m_ang.group(1)) if m_ang else None
        angles_deg = (float(ang_vec[0]), float(ang_vec[1]), float(ang_vec[2])) if ang_vec is not None else (0.0, 0.0, 0.0)

        m_mod = re.search(r"(?im)^\s*model\s+(\w+)\s*\((.+)\)\s*$", b_text)
        half_ext = np.array([6.0, 6.0, 6.0], dtype=float)
        if m_mod:
            shape_kind = m_mod.group(1).lower()
            shape_args = m_mod.group(2).strip()
            if shape_kind == "bone":
                m_bone = re.match(
                    r'(?i)(joint\s*\(\s*"[^"]+"\s*\)|\([^)]+\))\s*,\s*(joint\s*\(\s*"[^"]+"\s*\)|\([^)]+\))\s*,\s*([-+.\deE]+)',
                    shape_args,
                )
                if m_bone:
                    p1 = eval_point_2016(m_bone.group(1))
                    p2 = eval_point_2016(m_bone.group(2))
                    rad = max(1.5, 0.5 * float(m_bone.group(3)) * md5.SCALE)
                    seg = p2 - p1
                    seg_len = float(np.linalg.norm(seg))
                    if not m_orig:
                        origin_2016 = 0.5 * (p1 + p2)
                    if seg_len > 1e-3:
                        angles_deg = _angles_from_dir(seg)
                        half_ext = np.array([max(1.5, 0.5 * seg_len), rad, rad], dtype=float)
                    else:
                        half_ext = np.array([rad, rad, rad], dtype=float)
            else:
                vecs = re.findall(r"\(\s*[-+.\deE]+\s*,\s*[-+.\deE]+\s*,\s*[-+.\deE]+\s*\)", shape_args)
                if len(vecs) >= 2:
                    v1 = _parse_vec3(vecs[0])
                    v2 = _parse_vec3(vecs[1])
                    c_loc = 0.5 * (v1 + v2) * md5.SCALE
                    half_ext = np.maximum(0.5 * np.abs(v2 - v1) * md5.SCALE, 1.5)
                    if float(np.linalg.norm(c_loc)) > 1e-4:
                        rot_m = _angles_matrix(*angles_deg)
                        origin_2016 = origin_2016 + rot_m @ c_loc

        parsed_bodies.append(
            {
                "raw_name": b_raw_name.lower(),
                "name": safe_bname,
                "joint_idx": j_id,
                "joint_name": mesh.joints[j_id],
                "origin": origin_2016,
                "angles": angles_deg,
                "half": half_ext,
            }
        )

    # Identify constrained child bodies so root bodies get `mod both` and child bodies `mod orientation`
    child_body_names: set[str] = set()
    valid_constraints: list[dict] = []
    for idx_c, (kw, cname, cbody) in enumerate(raw_constraints):
        m_b1 = re.search(r'(?im)^\s*body1\s+"([^"]+)"', cbody)
        m_b2 = re.search(r'(?im)^\s*body2\s+"([^"]+)"', cbody)
        if not m_b1 or not m_b2:
            continue
        b1_key, b2_key = m_b1.group(1).lower(), m_b2.group(1).lower()
        if b1_key not in body_name_map or b2_key not in body_name_map or b1_key == b2_key:
            continue
        child_body_names.add(body_name_map[b1_key])
        m_anc = re.search(r"(?im)^\s*anchor\s+(.+)$", cbody)
        anchor_str = eval_anchor_2016(m_anc.group(1)) if m_anc else f'joint( "{parsed_bodies[0]["joint_name"]}" )'
        m_fric = re.search(r"(?im)^\s*friction\s+([-+.\deE]+)", cbody)
        friction = max(0.05, min(float(m_fric.group(1)), 5.0)) if m_fric else 0.8
        safe_cname = re.sub(r"[^A-Za-z0-9_]+", "_", cname.strip().strip('"')) or f"c_{idx_c}"
        valid_constraints.append(
            {
                "kw": kw,
                "name": f"{safe_cname}_{idx_c}" if idx_c > 0 else safe_cname,
                "body1": body_name_map[b1_key],
                "body2": body_name_map[b2_key],
                "anchor": anchor_str,
                "friction": friction,
                "text": cbody,
            }
        )

    # Partition every non-origin joint in mesh.joints (including welded head_* joints) to its nearest ancestor AF body
    joint_to_body: dict[int, int] = {b["joint_idx"]: idx_b for idx_b, b in enumerate(parsed_bodies)}
    contained_by_body: list[list[str]] = [[] for _ in parsed_bodies]
    for j in range(1, len(mesh.joints)):
        cur = j
        owner_b = 0
        hops = 0
        while cur >= 0 and hops <= len(mesh.joints):
            if cur in joint_to_body:
                owner_b = joint_to_body[cur]
                break
            cur = mesh.parents[cur]
            hops += 1
        contained_by_body[owner_b].append(mesh.joints[j])

    lines = [
        "{",
        "",
        "settings {",
        f'\tmodel "{model_ref}"',
        '\tskin ""',
        _SOLVER_BLOCK,
        "}",
        "",
    ]

    for idx_b, b in enumerate(parsed_bodies):
        is_root = b["name"] not in child_body_names
        mod_word = "both" if is_root else "orientation"
        hx, hy, hz = b["half"]
        contained_str = " ".join(contained_by_body[idx_b]) or b["joint_name"]
        lines.extend(
            [
                f'body "{b["name"]}" {{',
                f'\tjoint "{b["joint_name"]}"',
                f"\tmod {mod_word}",
                f"\tmodel box( {_v((-hx, -hy, -hz))}, {_v((hx, hy, hz))} )",
                f'\torigin {_v(b["origin"])}',
            ]
        )
        if any(abs(a) > 1e-4 for a in b["angles"]):
            lines.append(f'\tangles {_v(b["angles"])}')
        lines.extend(
            [
                f"\tdensity {DENSITY}",
                "\tlinearFriction 0.5",
                "\tangularFriction 0.5",
                "\tcontactFriction 0.5",
                "\tcontents corpse",
                "\tclipMask solid",
                "\tselfCollision 0",
                "\tnoSyncCollide 0",
                "\tclearClipMaskInSolid 0",
                "\tbouncyness 0",
                f'\tcontainedJoints "{contained_str}"',
                "}",
                "",
            ]
        )

    for c in valid_constraints:
        kw = c["kw"].lower()
        cbody = c["text"]
        if kw == "hinge":
            m_ax = re.search(r"(?im)^\s*axis\s+(.+)$", cbody)
            ax_vec = _unit3(_parse_vec3(m_ax.group(1)) if m_ax else None, fallback=(0.0, 1.0, 0.0))
            m_lim = re.search(r"(?im)^\s*limit\s+([-+.\deE]+)\s*,\s*([-+.\deE]+)", cbody)
            lo = float(m_lim.group(1)) if m_lim else -45.0
            hi = float(m_lim.group(2)) if m_lim else 45.0
            if hi < lo + 2.0:
                mid = 0.5 * (lo + hi)
                lo, hi = mid - 2.0, mid + 2.0
            span = hi - lo
            inset = min(10.0, 0.25 * span)
            lines.extend(
                [
                    f'hinge "{c["name"]}" {{',
                    f'\tbody1 "{c["body1"]}"',
                    f'\tbody2 "{c["body2"]}"',
                    f'\tanchor {c["anchor"]}',
                    f"\taxis {_v(ax_vec)}",
                    "\tminTwist 0",
                    "\tmaxTwist 0",
                    f'\tfriction {_f(c["friction"])}',
                    f"\tlimit {_f(lo)}, {_f(hi)}, {_f(lo + inset)}, {_f(hi - inset)}",
                    "\tlimitFudge 0",
                    "\tsyncConstraint 0",
                    "}",
                    "",
                ]
            )
        else:
            # Convert universalJoint / ballAndSocketJoint / fixed into 2016 ballAndSocketJoint
            m_sh = re.search(r"(?im)^\s*shafts\s+(\([^)]+\))", cbody)
            shaft = _unit3(_parse_vec3(m_sh.group(1)) if m_sh else None, fallback=(0.0, 0.0, 1.0))
            cone_axis = shaft
            cone_deg = 5.0 if kw == "fixed" else 45.0
            m_cone = re.search(r"(?im)^\s*coneLimit\s+(\([^)]+\))\s*,\s*([-+.\deE]+)", cbody)
            m_pyr = re.search(
                r"(?im)^\s*pyramidLimit\s+(\([^)]+\))\s*,\s*([-+.\deE]+)\s*,\s*([-+.\deE]+)",
                cbody,
            )
            if m_cone:
                cone_axis = _unit3(_parse_vec3(m_cone.group(1)), fallback=shaft)
                cone_deg = max(2.0, min(170.0, float(m_cone.group(2))))
            elif m_pyr:
                cone_axis = _unit3(_parse_vec3(m_pyr.group(1)), fallback=shaft)
                cone_deg = max(2.0, min(170.0, 0.5 * (float(m_pyr.group(2)) + float(m_pyr.group(3)))))
            lines.extend(
                [
                    f'ballAndSocketJoint "{c["name"]}" {{',
                    f'\tbody1 "{c["body1"]}"',
                    f'\tbody2 "{c["body2"]}"',
                    f'\tanchor {c["anchor"]}',
                    f"\tshafts {_v(shaft)}, -{_v(shaft)}",
                    "\tminTwist 0",
                    "\tmaxTwist 0",
                    f'\tfriction {_f(c["friction"])}',
                    f"\tconeLimit {_v(cone_axis)}, {_f(cone_deg)}, {_v(shaft)}",
                    "\tlimitFudge 0",
                    "\tsyncConstraint 0",
                    "}",
                    "",
                ]
            )

    lines.append("}")
    report = {
        "bodies": len(parsed_bodies),
        "constraints": len(valid_constraints),
        "joints_covered": sum(len(x) for x in contained_by_body),
    }
    return "\n".join(lines) + "\n", report
