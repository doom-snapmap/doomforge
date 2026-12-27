"""Simulate Dark Ages Havok cloth networks over a cyclic idle animation for editor previews."""

from __future__ import annotations

import math
import numpy as np

from mounts.doom_dark_ages.darkages import cloth_asset
from mounts.doom_dark_ages.darkages.cloth_pose import compile_networks


def _mat_to_quat(m: np.ndarray) -> np.ndarray:
    """Convert an orthonormal 3x3 rotation matrix to unit quaternion (x, y, z, w)."""
    t = float(m[0, 0] + m[1, 1] + m[2, 2])
    if t > 0.0:
        s = math.sqrt(t + 1.0) * 2.0
        w = 0.25 * s
        x = (m[2, 1] - m[1, 2]) / s
        y = (m[0, 2] - m[2, 0]) / s
        z = (m[1, 0] - m[0, 1]) / s
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(max(1e-12, 1.0 + m[0, 0] - m[1, 1] - m[2, 2])) * 2.0
        w = (m[2, 1] - m[1, 2]) / s
        x = 0.25 * s
        y = (m[0, 1] + m[1, 0]) / s
        z = (m[0, 2] + m[2, 0]) / s
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(max(1e-12, 1.0 + m[1, 1] - m[0, 0] - m[2, 2])) * 2.0
        w = (m[0, 2] - m[2, 0]) / s
        x = (m[0, 1] + m[1, 0]) / s
        y = 0.25 * s
        z = (m[1, 2] + m[2, 1]) / s
    else:
        s = math.sqrt(max(1e-12, 1.0 + m[2, 2] - m[0, 0] - m[1, 1])) * 2.0
        w = (m[1, 0] - m[0, 1]) / s
        x = (m[0, 2] + m[2, 0]) / s
        y = (m[1, 2] + m[2, 1]) / s
        z = 0.25 * s
    q = np.array([x, y, z, w], dtype=float)
    n = np.linalg.norm(q)
    return q / n if n > 0.0 else np.array([0.0, 0.0, 0.0, 1.0])


def _prepare_stages(sim: dict, schedule: list[int]) -> list[tuple]:
    stages = []
    for idx in schedule:
        if idx < 0:
            continue
        stage = sim["staticConstraintSets"][idx]
        kind = stage["$type"]
        if kind in ("hclStandardLinkConstraintSetMx", "hclStretchLinkConstraintSetMx", "hclCompressibleLinkConstraintSetMx"):
            rows = list(cloth_asset._constraints(stage))
            if not rows:
                continue
            a = np.array([r["particleA"] for r in rows], dtype=np.intp)
            b = np.array([r["particleB"] for r in rows], dtype=np.intp)
            high = np.array([r["restLength"] for r in rows], dtype=float)
            if "stiffness" in rows[0]:
                low = np.zeros(len(rows), dtype=float)
                sa = np.zeros(len(rows), dtype=float)
                sb = np.array([-r["stiffness"] for r in rows], dtype=float)
            else:
                low = np.array([r.get("compressionLength", r["restLength"]) for r in rows], dtype=float)
                sa = np.array([r["stiffnessA"] for r in rows], dtype=float)
                sb = np.array([r["stiffnessB"] for r in rows], dtype=float)
            stages.append(("link", a, b, low, high, sa, sb))
        elif kind == "hclLocalRangeConstraintSet":
            rows = stage["localConstraints"] or stage["localStiffnessConstraints"]
            if not rows:
                continue
            p = np.array([r["particleIndex"] for r in rows], dtype=np.intp)
            v = np.array([r["referenceVertex"] for r in rows], dtype=np.intp)
            rad = np.array([r["shapeRadius"] for r in rows], dtype=float)
            lo = np.array([r["minNormalDistance"] for r in rows], dtype=float)
            hi = np.array([r["maxNormalDistance"] for r in rows], dtype=float)
            stiff = np.array([stage["stiffness"] * r.get("stiffness", 1.0) for r in rows], dtype=float)
            stages.append(("range", bool(stage["applyNormalComponent"]), p, v, rad, lo, hi, stiff))
        elif kind == "hclBendStiffnessConstraintSetMx":
            rows = list(cloth_asset._constraints(stage))
            if not rows:
                continue
            max_h2 = float(stage["maxRestPoseHeightSq"]) if stage["clampBendStiffness"] else -1.0
            stages.append(("bend", rows, max_h2))
        elif kind == "hclVolumeConstraintMx":
            frames = [(i, np.array(vec[:3], dtype=float), float(w))
                      for batch in stage["frameBatchDatas"]
                      for i, vec, w in zip(batch["particleIndex"], batch["frameVector"], batch["weight"], strict=True)]
            apply = [(i, np.array(vec[:3], dtype=float), float(s))
                     for batch in stage["applyBatchDatas"]
                     for i, vec, s in zip(batch["particleIndex"], batch["frameVector"], batch["stiffness"], strict=True)]
            stages.append(("volume", frames, apply))
    return stages


def _step_stages(stages: list[tuple], points: np.ndarray, previous: np.ndarray,
                 reference: np.ndarray, normals: np.ndarray) -> None:
    eps = 1.1920929e-7
    for entry in stages:
        kind = entry[0]
        if kind == "link":
            _, a_idx, b_idx, low, high, sa, sb = entry
            for k in range(len(a_idx)):
                ia, ib = int(a_idx[k]), int(b_idx[k])
                d = points[ib] - points[ia]
                n = float(np.linalg.norm(d))
                if n > 0.0:
                    clamped = max(low[k], min(n, high[k]))
                    corr = d * ((n - clamped) / n)
                    if sa[k]:
                        points[ia] += corr * sa[k]
                    if sb[k]:
                        points[ib] += corr * sb[k]
        elif kind == "range":
            _, use_normal, p_idx, v_idx, rad, lo, hi, stiff = entry
            delta = points[p_idx] - reference[v_idx] + eps
            n = np.linalg.norm(delta, axis=1)
            safe_n = np.where(n > 0.0, n, 1.0)
            axis = np.where((n > 0.0)[:, None], delta / safe_n[:, None], 0.0)
            radial = np.minimum((rad - n) * stiff, 0.0)
            p_new = points[p_idx] + axis * radial[:, None]
            if use_normal:
                vn = normals[v_idx]
                dist = np.einsum("ij,ij->i", axis, vn) * (n + radial)
                clamped = np.minimum(hi, np.maximum(lo, dist))
                p_new = p_new + vn * (clamped - dist)[:, None]
            previous[p_idx] = p_new - (points[p_idx] - previous[p_idx])
            points[p_idx] = p_new
        elif kind == "bend":
            _, rows, max_h2 = entry
            for r in rows:
                idx = [r["particleA"], r["particleB"], r["particleC"], r["particleD"]]
                w = [r["weightA"], r["weightB"], r["weightC"], r["weightD"]]
                im = [r["invMassA"], r["invMassB"], r["invMassC"], r["invMassD"]]
                c = points[idx[2]]
                edge = points[idx[3]] - c
                a = np.cross(edge, points[idx[0]] - c)
                b = np.cross(points[idx[1]] - c, edge)
                e2 = float(np.dot(edge, edge))
                na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
                height = r["restCurvature"] * na * nb / e2 if e2 > 0.0 else 0.0
                if max_h2 >= 0.0 and height * height > max_h2:
                    continue
                ua = a / na if na > 0.0 else np.zeros(3)
                ub = b / nb if nb > 0.0 else np.zeros(3)
                s = ua + ub
                ns = float(np.linalg.norm(s))
                corr = (s / ns if ns > 0.0 else np.zeros(3)) * height
                for k in range(4):
                    corr = corr + points[idx[k]] * w[k]
                st = r["bendStiffness"]
                for k in range(4):
                    points[idx[k]] += corr * (w[k] * im[k] * st)
        elif kind == "volume":
            _, frames, apply = entry
            center = np.zeros(3)
            for i, _, w in frames:
                center += points[i] * w
            m = np.zeros((3, 3))
            for i, vec, w in frames:
                m += np.outer((points[i] - center) * w, vec)
            u, _, vt = np.linalg.svd(m)
            rot = u @ vt
            for i, vec, st in apply:
                target = rot @ vec + center
                points[i] += (target - points[i]) * st


def simulate_idle(cloth: dict, state: str, joint_map: list[int | None], poses: np.ndarray,
                  dt: float, *, warmup_cycles: int = 2) -> tuple[np.ndarray, set[int]]:
    """Simulate every Havok cloth network over the cyclic idle poses (F, N, 4, 4).

    Returns ``(updated_poses, output_actor_joints)`` where cloth-driven output joints
    carry their converged cyclic world-space transforms in model space.
    """
    networks = compile_networks(cloth, state)
    frame_count, actor_count = poses.shape[0], poses.shape[1]
    local_count = len(joint_map)
    valid_local = np.array([i for i, a in enumerate(joint_map) if a is not None], dtype=np.intp)
    valid_actor = np.array([a for a in joint_map if a is not None], dtype=np.intp)
    out_poses = poses.copy()
    output_actor_joints: set[int] = set()

    for net in networks:
        sim = net.simulation
        config, = net.configurations
        stages = _prepare_stages(sim, config["constraintExecution"])
        rest, = sim["simClothPoses"]
        info = sim["simulationInfo"]
        inv_mass = np.array([float(p["invMass"]) for p in sim["particleDatas"]], dtype=float)
        gravity = np.array(info["gravity"][:3], dtype=float)
        damping = float(info["globalDampingPerSecond"])
        retain = math.pow(max(1.0 - damping, 0.0), dt)
        # Initialize particles at frame-0 rest positions.
        local_pose = np.tile(np.eye(4), (local_count, 1, 1))
        local_pose[valid_local] = poses[0, valid_actor]
        ref0, _ = net.reference.evaluate(local_pose)
        points = np.array([p[:3] for p in rest["positions"]], dtype=float)
        net.pin(points, ref0)
        previous = points.copy()

        actor_outs = [joint_map[int(j)] for j in net.output_joints]
        if any(a is None for a in actor_outs):
            continue
        output_actor_joints.update(actor_outs)

        recorded = np.empty((frame_count, len(points), 3), dtype=float)
        total_steps = (warmup_cycles + 1) * frame_count
        for step in range(total_steps):
            f = step % frame_count
            local_pose[valid_local] = poses[f, valid_actor]
            ref_pos, ref_norm = net.reference.evaluate(local_pose)
            net.pin(points, ref_pos)
            net.pin(previous, ref_pos)
            vel = (points - previous) * retain
            next_pts = points + vel + (inv_mass > 0.0)[:, None] * (gravity * (dt * dt))
            previous = points.copy()
            points = next_pts
            _step_stages(stages, points, previous, ref_pos, ref_norm)
            if step >= warmup_cycles * frame_count:
                recorded[f] = points

        # Smoothly close any residual loop seam over the final few frames.
        blend = min(6, frame_count // 4)
        if blend >= 2:
            seam = recorded[0] - recorded[-1]
            for k in range(blend):
                alpha = (k + 1) / blend
                recorded[frame_count - blend + k] += seam * alpha

        for f in range(frame_count):
            local_pose[valid_local] = poses[f, valid_actor]
            net.write_pose(local_pose, recorded[f])
            out_poses[f, actor_outs] = local_pose[net.output_joints]

    return out_poses, output_actor_joints
