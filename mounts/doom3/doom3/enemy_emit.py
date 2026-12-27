"""Build one DOOM 3 enemy or the full DOOM 3 Demons pack."""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
import re

import numpy as np
from PIL import Image

from mounts.sdk.core import cachefs, package, paths
from mounts.sdk.core.decl.decltext import Node, fmt, quote, unquote, write
from mounts.doom3.doom3 import actor_rig, af, encounters, enemies, expansions, finishers, material, md5, read, sound
from mounts.sdk.doom2016.anim.editor import STATES as EDITOR_STATES, _NODES as EDITOR_NODES, _edge as editor_edge
from mounts.sdk.doom2016.decls.build import block, kv
from mounts.sdk.doom2016.decls.decl_lua import lua_string
from mounts.sdk.doom2016.effects import burnaway
from mounts.sdk.doom2016.effects.teleport import TELEPORT_ENTITYDEF, teleport_size
from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.modfolder import authoring, modjson, preview
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.snapmap import contract as C, flight, stock as S, traversal
from mounts.sdk.doom2016.snapmap.selection import selection_box
from mounts.sdk.doom2016.weapon import view
from mounts.sdk.local_paths import resolve_local_path


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="ascii", newline="\n")


def _put_decl(folder: Path, rel: str, tree: Node) -> None:
    dest = folder / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(write(tree), encoding="ascii", newline="\n")


def _put_text(folder: Path, rel: str, text: str) -> None:
    dest = folder / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="ascii", newline="\n")


def members(target) -> list[package.Package]:
    if isinstance(target, package.ModSpec):
        return list(target.packages)
    if donor := target.source.get("summon"):
        return [package.load("doom3-" + donor.replace("_", "-")), target]
    return [target]


def manifest(folder: Path) -> dict[str, str]:
    return {
        f.relative_to(folder).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in sorted(folder.rglob("*"))
        if f.is_file() and ".build" not in f.parts
    }


def _apply_skin(mesh: md5.Mesh, skin_map: dict[str, str]) -> md5.Mesh:
    surfaces = []
    for surf in mesh.surfaces:
        mapped = skin_map.get(surf.material.lower(), skin_map.get("*", surf.material))
        surfaces.append(replace(surf, material=mapped))
    return replace(mesh, surfaces=surfaces)


def _posed_draws(model: md5.Mesh, motion: md5.Motion, offset, engine_materials: dict[str, str | None]):
    pos0 = motion.positions[0].copy()
    pos0[0] += offset
    rot, trans = md5._model_pose(model.parents, motion.rotations[0], pos0)
    matrices = np.array([quat_matrix(q) for q in rot])
    draws = list(md5._draws(model, matrices, trans, engine_materials, ()))
    return draws, rot, trans


def _static_preview_bmodel(draws, engine_materials: dict[str, str | None]) -> bytes:
    visible = [d for d in draws if engine_materials.get(d.material)]
    if not visible:
        raise ValueError("Actor editor preview has no visible surfaces")
    positions = np.concatenate([d.positions for d in visible])
    origin = (positions.max(axis=0) + positions.min(axis=0)) / 2.0
    surfaces = []
    for d in visible:
        pos = (d.positions - origin) * md5.SCALE
        mat_bytes = engine_materials[d.material].encode("ascii")
        if len(pos) <= bmodel.MAX_SURFACE_VERTICES:
            verts = [
                md5.pack_vertex(p, uv, n, t, int(sign), b"\xff" * 4)[:32] + bmodel.DEFAULT_VERTEX_TAIL
                for p, uv, n, t, sign in zip(pos, d.uvs, d.normals, d.tangents, d.tangent_sign, strict=True)
            ]
            surfaces.append(bmodel.DrawSurface(mat_bytes, verts, d.indices.tolist(), pos.min(axis=0), pos.max(axis=0)))
        else:
            tris = d.indices.reshape(-1, 3)
            step = max(1, bmodel.MAX_SURFACE_VERTICES // 3)
            for start in range(0, len(tris), step):
                chunk = tris[start : start + step].ravel()
                used, remapped = np.unique(chunk, return_inverse=True)
                cpos = pos[used]
                verts = [
                    md5.pack_vertex(p, uv, n, t, int(sign), b"\xff" * 4)[:32] + bmodel.DEFAULT_VERTEX_TAIL
                    for p, uv, n, t, sign in zip(
                        cpos, d.uvs[used], d.normals[used], d.tangents[used], d.tangent_sign[used], strict=True
                    )
                ]
                surfaces.append(bmodel.DrawSurface(mat_bytes, verts, remapped.tolist(), cpos.min(axis=0), cpos.max(axis=0)))
    return bmodel.emit_surfaces(bmodel.EDITOR_HEADER, surfaces)


def _render_portrait(mount, mat_report: dict, draws, size: int = 236) -> Image.Image:
    """Render a lit 3/4-view RGBA portrait thumbnail directly from the posed DOOM 3 mesh."""
    albedo_cache: dict[str, np.ndarray] = {}
    for d in draws:
        if d.material in albedo_cache:
            continue
        src = (mat_report.get(d.material) or {}).get("source") or {}
        tex_path = src.get("diffusemap") or src.get("add") or src.get("specularmap")
        if tex_path and "(" not in tex_path:
            try:
                im = material._tga(mount, tex_path).resize((128, 128), Image.Resampling.BILINEAR)
                albedo_cache[d.material] = np.asarray(im, dtype=np.float32) / 255.0
                continue
            except Exception:
                pass
        albedo_cache[d.material] = np.full((4, 4, 4), (0.68, 0.64, 0.60, 1.0), dtype=np.float32)

    yaw = math.radians(-148.0)
    pitch = math.radians(12.0)
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    # DOOM 3 MD5 faces +X, left +Y, up +Z. Project into screen (u right, v down, depth into screen).
    right = np.array([-sy, cy, 0.0], dtype=np.float32)
    fwd = np.array([cy * cp, sy * cp, -sp], dtype=np.float32)
    up = np.array([cy * sp, sy * sp, cp], dtype=np.float32)
    light = np.array([-0.55, 0.45, 0.70], dtype=np.float32)
    light /= np.linalg.norm(light)

    all_pts = np.concatenate([d.positions for d in draws]).astype(np.float32)
    u_all = all_pts @ right
    v_all = -(all_pts @ up)
    umin, umax = float(u_all.min()), float(u_all.max())
    vmin, vmax = float(v_all.min()), float(v_all.max())
    span = max(umax - umin, vmax - vmin, 1e-3)
    pad = 10.0
    scale = (size - 2.0 * pad) / span
    uc, vc = 0.5 * (umin + umax), 0.5 * (vmin + vmax)

    zbuf = np.full((size, size), np.inf, dtype=np.float32)
    canvas = np.zeros((size, size, 4), dtype=np.uint8)

    for d in draws:
        tex = albedo_cache[d.material]
        th, tw = tex.shape[:2]
        pts = d.positions.astype(np.float32)
        nrms = d.normals.astype(np.float32)
        sx = (pts @ right - uc) * scale + (size * 0.5)
        sy_px = (-(pts @ up) - vc) * scale + (size * 0.5)
        sz = pts @ fwd
        ndotl = np.clip(nrms @ (-light), 0.0, 1.0) * 0.72 + 0.36

        tris = d.indices.reshape(-1, 3)
        for i0, i1, i2 in tris:
            x0, x1, x2 = sx[i0], sx[i1], sx[i2]
            y0, y1, y2 = sy_px[i0], sy_px[i1], sy_px[i2]
            area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
            if abs(area) < 0.25:
                continue
            xmin = max(0, int(math.floor(min(x0, x1, x2))))
            xmax = min(size - 1, int(math.ceil(max(x0, x1, x2))))
            ymin = max(0, int(math.floor(min(y0, y1, y2))))
            ymax = min(size - 1, int(math.ceil(max(y0, y1, y2))))
            if xmin > xmax or ymin > ymax:
                continue
            ys, xs = np.mgrid[ymin : ymax + 1, xmin : xmax + 1]
            px = xs.astype(np.float32) + 0.5
            py = ys.astype(np.float32) + 0.5
            inv_area = 1.0 / area
            w0 = ((x1 - px) * (y2 - py) - (x2 - px) * (y1 - py)) * inv_area
            w1 = ((x2 - px) * (y0 - py) - (x0 - px) * (y2 - py)) * inv_area
            w2 = 1.0 - w0 - w1
            inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
            if not inside.any():
                continue
            z = w0 * sz[i0] + w1 * sz[i1] + w2 * sz[i2]
            sub_z = zbuf[ymin : ymax + 1, xmin : xmax + 1]
            closer = inside & (z < sub_z)
            if not closer.any():
                continue
            uv0, uv1, uv2 = d.uvs[i0], d.uvs[i1], d.uvs[i2]
            u = (w0[closer] * uv0[0] + w1[closer] * uv1[0] + w2[closer] * uv2[0]) % 1.0
            v = (w0[closer] * uv0[1] + w1[closer] * uv1[1] + w2[closer] * uv2[1]) % 1.0
            tx = np.clip((u * (tw - 1)).astype(np.int32), 0, tw - 1)
            ty = np.clip((v * (th - 1)).astype(np.int32), 0, th - 1)
            samples = tex[ty, tx]
            keep = samples[:, 3] >= 0.25
            if not keep.any():
                continue
            cy_idx, cx_idx = np.nonzero(closer)
            cy_idx, cx_idx = cy_idx[keep], cx_idx[keep]
            sub_z[cy_idx, cx_idx] = z[closer][keep]
            shade = (
                w0[closer][keep] * ndotl[i0]
                + w1[closer][keep] * ndotl[i1]
                + w2[closer][keep] * ndotl[i2]
            )[:, None]
            rgb = np.clip(samples[keep, :3] * shade * 255.0, 0.0, 255.0).astype(np.uint8)
            sub_c = canvas[ymin : ymax + 1, xmin : xmax + 1]
            sub_c[cy_idx, cx_idx, :3] = rgb
            sub_c[cy_idx, cx_idx, 3] = 255
    return Image.fromarray(canvas, mode="RGBA")


def _canon_actor_joint(name: str) -> str:
    """Lowercase and namespace non-origin DOOM 3 actor joints to avoid idJointNameManager case collisions.

    DOOM 2016's idDeclAF::ParseBody lowercases body joint names and calls
    idJointNameManager +0x30 (case-sensitive idAtomicString fast path), whose
    fallback FUN_14168b7d0 returns the table slot index instead of the joint
    handle whenever any earlier skeleton registered the same letters in mixed
    case after slot != handle. Keeping joint 0 as 'origin' and lowercasing all
    other actor joints under 'd3_' guarantees 100% exact idAtomicString hits.
    """
    low = name.lower()
    if low == "origin":
        return "origin"
    return low if low.startswith("d3_") else f"d3_{low}"


def _pick_joint(joints: list[str], candidates: tuple[str, ...], fallback: str) -> str:
    by_lower: dict[str, str] = {}
    for j in joints:
        jl = j.lower()
        by_lower[jl] = j
        if jl.startswith("d3_"):
            by_lower.setdefault(jl[3:], j)
    for cand in candidates:
        if cand.lower() in by_lower:
            return by_lower[cand.lower()]
    return fallback


def _resolve_tags(joints: list[str], joint_world_z: dict[str, float], anims: dict, clip_width: float):
    origin = joints[0]
    chest = _pick_joint(
        joints,
        ("chest", "upperchest", "midchest", "chest2", "spine_4", "spine_3", "spine2", "mech_spine_3",
         "waist", "body", "body2", "hips", "aim"),
        origin,
    )
    head = _pick_joint(
        joints,
        ("head_head", "head_neckcontrol", "organic_head", "head_fk", "lhead", "head", "hk_h", "neck_6", "aim"),
        chest,
    )
    eye = _pick_joint(
        joints,
        ("head_leyeaim", "eyecontrol", "organic_eyebase", "gflameleye", "jaw", "mouth"),
        head,
    )
    launch_joints = []
    by_lower: dict[str, str] = {}
    for j in joints:
        jl = j.lower()
        by_lower[jl] = j
        if jl.startswith("d3_"):
            by_lower.setdefault(jl[3:], j)
    for anim in anims.values():
        for _, op, arg in anim.commands:
            if op in ("launch_missile", "create_missile") and arg and arg.lower() in by_lower:
                j = by_lower[arg.lower()]
                if j not in launch_joints:
                    launch_joints.append(j)
    right_muzzle = launch_joints[0] if launch_joints else _pick_joint(
        joints,
        ("barrel", "flash", "missile", "mech_bfg", "caco_mouthfire", "mouthmissile", "rmissile", "rarchhand",
         "gflamerhand", "jaw", "rhand", "rhand1", "rclaw"),
        chest,
    )
    left_muzzle = next((j for j in launch_joints if j.lower().removeprefix("d3_").startswith("l")), None) or _pick_joint(
        joints,
        ("lmissile", "larchhand", "gflamelhand", "lhand", "lhand1", "lclaw"),
        right_muzzle,
    )
    summon_forward = max(72.0, round(clip_width + 40.0, 1))
    tag_rows: list[tuple[str, str, tuple[float, float, float]]] = []
    for tag_name, joint in (
        ("origin", origin),
        ("target_origin", origin),
        ("chest", chest),
        ("fx_chest", chest),
        ("body", chest),
        ("aimassist_body", chest),
        ("target_body", chest),
        ("head", head),
        ("fx_head", head),
        ("aimassist_head", head),
        ("target_head", head),
        ("eye", eye),
        ("eyereferenceleft", eye),
        ("eyereferenceright", eye),
        ("muzzle", right_muzzle),
        ("muzzle_right", right_muzzle),
        ("muzzle_left", left_muzzle),
    ):
        z_lift = 32.0 if tag_name != "origin" and joint_world_z.get(joint, 32.0) < 8.0 else 0.0
        tag_rows.append((tag_name, joint, (0.0, 0.0, z_lift)))
    tag_rows.append(("summon", origin, (summon_forward, 0.0, 8.0)))
    return {
        "origin": origin,
        "chest": chest,
        "head": head,
        "eye": eye,
        "muzzle": right_muzzle,
        "muzzle_left": left_muzzle,
        "muzzle_right": right_muzzle,
        "rows": tag_rows,
    }


def _face_clearance(center, radius, chest):
    """Distance to the nearest exposed head ray from the front or either side."""
    dx, dy, dz = (float(c - h) for c, h in zip(chest, center))
    # Closest ray maximizes projection onto its direction. Clamp to the
    # edge of the cone, then restrict the ray to the outside of the head.
    projection = math.hypot(max(dx, 0.0), dy)
    along = max(radius, projection)
    return math.sqrt(max(0.0, dx*dx + dy*dy + dz*dz + along*(along - 2*projection)))


def _head_scale(fields):
    return max(1.2, float(fields.get("damage_scale head", 1)))


def _build_hit_and_weight_groups(
    up_model: md5.Mesh,
    idle_draws: list,
    idle_rot: np.ndarray,
    idle_trans: np.ndarray,
    engine_materials: dict[str, str | None],
    head_joint_name: str,
    chest_joint_name: str,
    head_scale: float = 1.2,
) -> tuple[str, Node, dict[int, bytes]]:
    """Build md6Def jointGroups, standalone entityDamage decl, and md6skl weight tables."""
    nj = len(up_model.joints)
    j_index = {n: i for i, n in enumerate(up_model.joints)}
    head_idx = j_index.get(head_joint_name, 0)
    chest_idx = j_index.get(chest_joint_name, 0)

    # A two-headed actor needs a separate center on each moving branch.
    roots = [head_idx] if head_idx > 0 and head_idx != chest_idx else []
    if head_joint_name == "d3_lhead" and "d3_rhead" in j_index:
        roots.append(j_index["d3_rhead"])

    pose_mats = np.array([quat_matrix(q) for q in idle_rot])
    pose_pos = idle_trans * md5.SCALE

    pts_list, dom_list = [], []
    for d in idle_draws:
        if not engine_materials.get(d.material):
            continue
        p = d.positions * md5.SCALE
        dom = d.joints[np.arange(len(p)), np.argmax(d.weights, axis=1)]
        pts_list.append(p)
        dom_list.append(dom)
    all_pts = np.concatenate(pts_list)
    all_dom = np.concatenate(dom_list)

    head_spheres: list[tuple[int, np.ndarray, float]] = []
    head_set = set()
    head_caps = []
    for root in roots:
        branch = {root}
        for i in range(root + 1, nj):
            if up_model.parents[i] in branch:
                branch.add(i)
        hp = all_pts[np.isin(all_dom, list(branch))]
        if not len(hp):
            raise ValueError(f"No visible head vertices for {up_model.joints[root]}")
        head_set.update(branch)
        lo, hi = hp.min(axis=0), hp.max(axis=0)
        ctr = 0.5 * (lo + hi)
        rad = float(np.clip(0.55 * np.max(hi - lo), 9.0, 48.0))
        head_caps.append((ctr, rad))
        off_loc = pose_mats[root].T @ (ctr - pose_pos[root])
        head_spheres.append((root, off_loc, rad))
    chest_set = set(range(nj)) - head_set

    chest_candidates = [i for i in sorted(chest_set) if i > 0] or [0]
    body_pts = all_pts[~np.isin(all_dom, list(head_set))] if head_set else all_pts
    if not len(body_pts):
        body_pts = all_pts

    chest_spheres: list[tuple[int, np.ndarray, float]] = []
    z_lo, z_hi = float(body_pts[:, 2].min()), float(body_pts[:, 2].max())
    height = max(16.0, z_hi - z_lo)
    n_slabs = max(2, min(7, int(math.ceil(height / 28.0))))
    edges = np.linspace(z_lo, z_hi, n_slabs + 1)
    for s_i in range(n_slabs):
        zlo_s, zhi_s = edges[s_i] - 2.0, edges[s_i + 1] + 2.0
        slab = body_pts[(body_pts[:, 2] >= zlo_s) & (body_pts[:, 2] <= zhi_s)]
        if not len(slab):
            slab = body_pts
        slo, shi = slab.min(axis=0), slab.max(axis=0)
        span = shi - slo
        sub_slabs = [slab]
        if span[1] > 72.0:
            ymid = 0.5 * (slo[1] + shi[1])
            sub_slabs = [
                slab[np.abs(slab[:, 1] - ymid) <= 0.35 * span[1]],
                slab[slab[:, 1] < ymid],
                slab[slab[:, 1] >= ymid],
            ]
        for sub in sub_slabs:
            if not len(sub):
                continue
            blo, bhi = sub.min(axis=0), sub.max(axis=0)
            ctr = 0.5 * (blo + bhi)
            bspan = bhi - blo
            rad = float(np.clip(max(14.0, 0.48 * math.hypot(bspan[0], bspan[1]), 0.65 * bspan[2]), 14.0, 68.0))
            if all_pts[:, 2].max() < 36.0 and ctr[2] + rad < 29.0:
                rad = max(rad, 29.5 - float(ctr[2]))
            # Outstretched arms can mask the face on oblique approaches.
            for center, radius in head_caps:
                rad = min(rad, _face_clearance(center, radius, ctr) - 0.5)
            if rad < 2:
                continue
            best_j = min(chest_candidates, key=lambda j: float(np.linalg.norm(pose_pos[j] - ctr)))
            off_loc = pose_mats[best_j].T @ (ctr - pose_pos[best_j])
            chest_spheres.append((best_j, off_loc, rad))

    jg_lines: list[str] = []
    groups_ordered: list[tuple[str, list[int]]] = []
    if head_set:
        groups_ordered.append(("head", sorted(head_set)))
    groups_ordered.append(("chest", sorted(chest_set)))

    for g_kind in ("damageGroup", "painGroup", "twitchGroup", "deathGroup"):
        for g_name, j_ids in groups_ordered:
            jg_lines.append(f'\t\t{g_kind} "{g_name}" {{\n')
            for j_id in j_ids:
                jg_lines.append(f"\t\t\t{up_model.joints[j_id]}\n")
            jg_lines.append("\t\t}\n")

    for g_name, sph_list in (("head", head_spheres), ("chest", chest_spheres)):
        if not sph_list:
            continue
        jg_lines.append(f'\t\thitTestGroup "{g_name}" {{\n')
        for j_id, off_v, rad_v in sph_list:
            ox, oy, oz = (round(float(c), 4) for c in off_v)
            jg_lines.append(
                f"\t\t\t{up_model.joints[j_id]} {{\n"
                f"\t\t\t\toffset ( {ox:g} {oy:g} {oz:g} )\n"
                f"\t\t\t\tradius {round(rad_v, 4):g}\n"
                "\t\t\t}\n"
            )
        jg_lines.append("\t\t}\n")

    # Build standalone decls/entitydamage/<slug>.decl matching emitted damageGroups
    ed_items: list[Node] = []
    if head_set:
        ed_items.append(
            block(
                f"item[{len(ed_items)}]",
                kv("groupName", '"head"'),
                kv("maxHealthFraction", "1"),
                block(
                    "damageGroupScalarInfo",
                    kv("num", "1"),
                    block(
                        "item[0]",
                        kv("damageScale", fmt(head_scale)),
                        block("damageFlags", kv("headShot", "true")),
                    ),
                ),
            )
        )
    ed_items.append(
        block(
            f"item[{len(ed_items)}]",
            kv("groupName", '"chest"'),
            kv("maxHealthFraction", "1"),
        )
    )
    entity_damage_tree = block(
        "",
        block("edit", block("damageGroups", kv("num", str(len(ed_items))), *ed_items)),
    )

    # Skeleton weight tables: slot 0 all, slot 1 legs, slot 2 torso (required by idAI2::Spawn),
    # slot 3 head, slot 7 zeroed terminator so trailing unused group offsets never read into inverse bind.
    leg_tokens = ("leg", "foot", "toe", "knee", "ankle", "calf", "thigh", "hip")
    legs_row = bytes(
        255 if (i > 0 and i not in head_set and any(tok in up_model.joints[i].lower() for tok in leg_tokens)) else 0
        for i in range(nj)
    )
    torso_row = bytes([0] + [255] * (nj - 1)) if nj > 1 else bytes([255] * nj)
    head_row = bytes(255 if i in head_set else 0 for i in range(nj))
    skl_weights = {
        0: bytes([255]) * nj,
        1: legs_row,
        2: torso_row,
        3: head_row,
        7: bytes(nj),
    }
    return "".join(jg_lines), entity_damage_tree, skl_weights


def _md6_decl(mesh_ref: str, joint_groups_body: str, events_body: str, aliases: list[tuple[str, str]], tag_rows) -> str:
    alias_text = "".join(
        f'\t\talias {{\n\t\t\tname "{name}"\n\t\t\tflags {{\n\t\t\t\tforceLoad\n\t\t\t}}\n\t\t\tanim "{clip}"\n\t\t}}\n'
        for name, clip in aliases
    )
    tags_text = "".join(
        f'\t\t\ttag "{tag}" {{\n'
        f'\t\t\t\ttrans ( {off[0]:g} {off[1]:g} {off[2]:g} )\n'
        f'\t\t\t\trot ( 0 0 0 1 )\n'
        f'\t\t\t\tparent "{joint}"\n'
        f'\t\t\t}}\n'
        for tag, joint, off in tag_rows
    )
    props = '\t\tprop "_info" {\n' + tags_text + "\t\t}\n"
    return (
        "{\n"
        "\tinit {\n"
        f'\t\tmesh "{mesh_ref}"\n'
        "\t\toffset ( 0 0 0 )\n"
        "\t\tcalcRefBoundsFromJoints 0\n"
        "\t}\n"
        "\tuserProps {\n\t}\n"
        "\tjointGroups {\n"
        + joint_groups_body
        + "\t}\n"
        "\tevents {\n"
        + events_body
        + "\t}\n"
        "\taliases {\n"
        + alias_text
        + "\t}\n"
        "\tprops {\n"
        + props
        + "\t}\n"
        "\teyeInfoCollection 0 {\n\t}\n"
        '\tuserChannelWeightGroupOverride {\n\t\t"MD6_WEIGHTGROUP_ALL"\n\t}\n'
        "}\n"
    )


def _animweb_edge(to_state: str, *, to_subweb: str | None = None, from_end: bool = False, blend: int = 5) -> str:
    src_dur = 0 if from_end else 32767
    sub_line = f'\t\t\t\t\t\ttoSubWeb "{to_subweb}"\n' if to_subweb else ""
    end_line = "\t\t\t\t\t\t\tsourceEndRelative\n" if from_end else ""
    return (
        "\t\t\t\t\tedge {\n"
        f'\t\t\t\t\t\ttoState "{to_state}"\n'
        + sub_line
        + "\t\t\t\t\t\tblendParms {\n"
        '\t\t\t\t\t\t\tsrcAnim ""\n'
        '\t\t\t\t\t\t\texceptSrcAnim ""\n'
        '\t\t\t\t\t\t\tdestAnim ""\n'
        "\t\t\t\t\t\t\tsourceStartFrame 0\n"
        f"\t\t\t\t\t\t\tsourceDuration {src_dur}\n"
        "\t\t\t\t\t\t\tdestStartFrame 0\n"
        f"\t\t\t\t\t\t\tdestDuration {blend}\n"
        '\t\t\t\t\t\t\tblendType "BLEND_EASEIN_EASEOUT"\n'
        + end_line
        + "\t\t\t\t\t\t}\n"
        "\t\t\t\t\t}\n"
    )


def _animweb_node(name: str, clip: str, *, loop: bool, random_start: bool, delta: str, pos_xy: tuple[int, int],
                  edges: list[str]) -> str:
    wrap = "WRAP_REPEAT" if loop else "WRAP_CLAMP"
    rnd = "\t\t\t\t\t\t\t\trandomStart\n" if random_start else ""
    return (
        f'\t\t\tnode "{name}" {{\n'
        "\t\t\t\tprops {\n"
        f"\t\t\t\t\tdelta {delta}\n"
        f"\t\t\t\t\tpos ( {pos_xy[0]} {pos_xy[1]} 0 )\n"
        "\t\t\t\t}\n"
        "\t\t\t\tblendTrees {\n"
        "\t\t\t\t\ttree {\n"
        "\t\t\t\t\t\tmodelIndex 0\n"
        '\t\t\t\t\t\tblendEq "anim0"\n'
        "\t\t\t\t\t\tanims {\n"
        "\t\t\t\t\t\t\talias {\n"
        f'\t\t\t\t\t\t\t\tname "{clip}"\n'
        + rnd
        + f"\t\t\t\t\t\t\t\twrap {wrap}\n"
        "\t\t\t\t\t\t\t}\n"
        "\t\t\t\t\t\t}\n"
        "\t\t\t\t\t}\n"
        "\t\t\t\t}\n"
        "\t\t\t\tedges {\n"
        + "".join(edges)
        + "\t\t\t\t}\n"
        "\t\t\t}\n"
    )


def _build_animweb(model_ref: str, archetype: str, role_clips: dict[str, tuple[str, int]],
                   action_clips: dict[str, tuple[str, int]]) -> str:
    """Build a complete DOOM 2016 actor animWeb with hands_combat, relaxed, death, electrocute, falter, spawn, and editor."""
    delta = "DELTA_DEFAULT" if archetype in ("flight", "stationary") else "DELTA_FULL_GRAVITY"
    idle_clip, idle_frames = role_clips["idle"]
    walk_clip, walk_frames = role_clips["walk"]
    run_clip, run_frames = role_clips["run"]
    pain_clip, pain_frames = role_clips["pain"]
    sight_clip, sight_frames = role_clips["sight"]
    death_clip, _ = role_clips["death"]
    spawn_clip, spawn_frames = role_clips["spawn"]

    loco_names = ("idle", "walk", "run", "sprint")
    one_shots: dict[str, tuple[str, int]] = {"sight": (sight_clip, sight_frames), "pain": (pain_clip, pain_frames)}
    for k, v in sorted(action_clips.items()):
        if k not in loco_names:
            one_shots[k] = v

    falter_state_names = (
        "pain",
        "fallback",
        "to_idle",
        "hands_front",
        "hands_back",
        "hands_left",
        "hands_right",
        "hands_moving_front",
        "hands_moving_back",
        "from_leap",
        "from_leap_moving_forward",
        "from_leap_moving_back",
        "from_leap_moving_left",
        "from_leap_moving_right",
        "rocket_front",
        "rocket_back",
        "rocket_left",
        "rocket_right",
        "rocket_front_flying",
        "rocket_back_flying",
        "rocket_left_flying",
        "rocket_right_flying",
        "rocket_moving_forward_hit_front",
        "rocket_moving_forward_hit_back",
        "rocket_moving_forward_hit_left",
        "rocket_moving_forward_hit_right",
        "rocket_moving_back_hit_front",
        "rocket_moving_back_hit_back",
        "rocket_moving_back_hit_left",
        "rocket_moving_back_hit_right",
        "rocket_moving_left_hit_front",
        "rocket_moving_left_hit_back",
        "rocket_moving_left_hit_left",
        "rocket_moving_left_hit_right",
        "rocket_moving_right_hit_front",
        "rocket_moving_right_hit_back",
        "rocket_moving_right_hit_left",
        "rocket_moving_right_hit_right",
    )
    death_state_names = ("death", "death_flying", "death_jetpack", "despawn", "falling_loop", "ground_hit")

    all_states = sorted(
        set(loco_names)
        | set(one_shots)
        | set(EDITOR_STATES)
        | set(falter_state_names)
        | set(death_state_names)
        | {"teleport_entrance"}
    )

    def blend_for(frames: int) -> int:
        return min(5, max(0, frames - 2))

    idle_blend = blend_for(idle_frames)
    fatal = [_animweb_edge(state, to_subweb="death", blend=2)
             for state in ("death", "death_flying", "falling_loop")]
    interrupts = fatal + [_animweb_edge("pain", to_subweb="falter", blend=2),
                          _animweb_edge("idle", to_subweb="electrocute", blend=2)]
    loco_to_actions = [
        _animweb_edge(act, blend=min(idle_blend, blend_for(act_frames)))
        for act, (_, act_frames) in sorted(one_shots.items())
    ]

    combat_nodes = []
    loco_defs = (
        ("idle", idle_clip, idle_frames, True),
        ("walk", walk_clip, walk_frames, False),
        ("run", run_clip, run_frames, False),
        ("sprint", run_clip, run_frames, False),
    )
    for idx, (lname, lclip, lframes, rnd) in enumerate(loco_defs):
        edges = [
            _animweb_edge(other, blend=min(blend_for(lframes), blend_for(oframes)))
            for other, _, oframes, _ in loco_defs
            if other != lname
        ]
        edges.extend(loco_to_actions)
        edges.extend(interrupts)
        if lname == "idle":
            edges.append(_animweb_edge("idle", to_subweb="hands_relaxed", blend=idle_blend))
        combat_nodes.append(
            _animweb_node(lname, lclip, loop=True, random_start=rnd, delta=delta, pos_xy=(-512 + idx * 160, -256), edges=edges)
        )

    for idx, (aname, (aclip, aframes)) in enumerate(sorted(one_shots.items())):
        ret_edges = [_animweb_edge("idle", from_end=aframes > 2, blend=min(idle_blend, blend_for(aframes)))]
        ret_edges.extend(interrupts)
        combat_nodes.append(
            _animweb_node(aname, aclip, loop=False, random_start=False, delta=delta, pos_xy=(-512 + (idx % 6) * 160, -64 + (idx // 6) * 128), edges=ret_edges)
        )

    relaxed_nodes = [
        _animweb_node(
            "idle", idle_clip, loop=True, random_start=True, delta=delta, pos_xy=(-320, -256),
            edges=[_animweb_edge("walk", blend=blend_for(walk_frames)), _animweb_edge("run", blend=blend_for(run_frames)),
                   _animweb_edge("idle", to_subweb="hands_combat", blend=idle_blend), *interrupts],
        ),
        _animweb_node(
            "walk", walk_clip, loop=True, random_start=False, delta=delta, pos_xy=(-160, -256),
            edges=[_animweb_edge("idle", blend=idle_blend), _animweb_edge("run", blend=blend_for(run_frames)),
                   _animweb_edge("idle", to_subweb="hands_combat", blend=idle_blend), *interrupts],
        ),
        _animweb_node(
            "run", run_clip, loop=True, random_start=False, delta=delta, pos_xy=(0, -256),
            edges=[_animweb_edge("idle", blend=idle_blend), _animweb_edge("walk", blend=blend_for(walk_frames)),
                   _animweb_edge("idle", to_subweb="hands_combat", blend=idle_blend), *interrupts],
        ),
    ]

    death_nodes = [
        _animweb_node("death", death_clip, loop=False, random_start=False, delta="DELTA_DEFAULT", pos_xy=(-160, 0), edges=[]),
        _animweb_node("death_flying", death_clip, loop=False, random_start=False, delta="DELTA_DEFAULT", pos_xy=(-320, 0), edges=[]),
        _animweb_node("death_jetpack", death_clip, loop=False, random_start=False, delta="DELTA_DEFAULT", pos_xy=(160, 0), edges=[]),
        _animweb_node("despawn", death_clip, loop=False, random_start=False, delta="DELTA_DEFAULT", pos_xy=(0, 0), edges=[]),
        _animweb_node(
            "falling_loop", pain_clip, loop=True, random_start=False, delta="DELTA_DEFAULT", pos_xy=(-160, 128),
            edges=[_animweb_edge("ground_hit", blend=blend_for(pain_frames))],
        ),
        _animweb_node("ground_hit", death_clip, loop=False, random_start=False, delta="DELTA_DEFAULT", pos_xy=(0, 128), edges=[]),
    ]
    elec_nodes = [
        _animweb_node(
            "idle", pain_clip, loop=True, random_start=False, delta="DELTA_DEFAULT", pos_xy=(-160, 0),
            edges=[_animweb_edge("to_idle", blend=blend_for(pain_frames)),
                   _animweb_edge("idle", to_subweb="hands_combat", blend=idle_blend), *fatal],
        ),
        _animweb_node(
            "to_idle", pain_clip, loop=False, random_start=False, delta="DELTA_DEFAULT", pos_xy=(0, 0),
            edges=[_animweb_edge("idle", to_subweb="hands_combat", from_end=pain_frames > 2, blend=idle_blend), *fatal],
        ),
    ]

    def pick_falter_clip(state_name: str) -> tuple[str, int]:
        if "left" in state_name:
            for cand in ("pain_left_arm", "pain_left_arm1", "pain_chest", "pain_chest1"):
                if cand in action_clips and action_clips[cand][1] >= 2:
                    return action_clips[cand]
        elif "right" in state_name:
            for cand in ("pain_right_arm", "pain_right_arm1", "pain_chest", "pain_chest1"):
                if cand in action_clips and action_clips[cand][1] >= 2:
                    return action_clips[cand]
        return (pain_clip, pain_frames)

    falter_nodes = []
    for f_idx, f_state in enumerate(falter_state_names):
        f_clip, f_frames = pick_falter_clip(f_state)
        falter_nodes.append(
            _animweb_node(
                f_state,
                f_clip,
                loop=False,
                random_start=False,
                delta=delta,
                pos_xy=(-320 + (f_idx % 6) * 160, (f_idx // 6) * 128),
                edges=[_animweb_edge("idle", to_subweb="hands_combat", from_end=f_frames > 2, blend=idle_blend), *fatal],
            )
        )
    spawn_nodes = [
        _animweb_node(
            "teleport_entrance", spawn_clip, loop=False, random_start=False, delta=delta, pos_xy=(-160, 0),
            edges=[_animweb_edge("idle", to_subweb="hands_combat", from_end=spawn_frames > 2, blend=idle_blend), *fatal],
        ),
    ]

    editor_nodes = []
    ed_blend = blend_for(idle_frames)
    for idx, sname in enumerate(EDITOR_STATES):
        wrap, rnd, edges = EDITOR_NODES[sname]
        ed_edges = [
            _animweb_edge(to, from_end=(end and idle_frames > 2), blend=ed_blend)
            for to, end in edges
        ]
        editor_nodes.append(
            _animweb_node(sname, idle_clip, loop=(wrap == "WRAP_REPEAT"), random_start=rnd,
                          delta="DELTA_DEFAULT", pos_xy=(-256 + 160 * idx, -192), edges=ed_edges)
        )

    def subweb_block(sw_name: str, hub: int, color: str, nodes_list: list[str]) -> str:
        return (
            f'\t\tsubWeb "{sw_name}" {{\n'
            "\t\t\tprops {\n"
            f"\t\t\t\tcolor ( {color} )\n"
            f"\t\t\t\thub {hub}\n"
            "\t\t\t\tvisible 1\n"
            "\t\t\t}\n"
            + "".join(nodes_list)
            + "\t\t}\n"
        )

    out = [
        "{\n"
        "\tprops {\n"
        "\t\tgridSize 32\n"
        "\t\tsnapToGrid 1\n"
        "\t\tshowGrid 1\n"
        "\t\talwaysShowIntraSubwebLinks 1\n"
        "\t\tdefaultBlendOutWindow 5\n"
        "\t\tdefaultBlendDuration 5\n"
        "\t\tdefaultBlendType BLEND_LINEAR\n"
        "\t\tmodelInfos {\n"
        f'\t\t\t"{model_ref}" ""\n'
        "\t\t}\n"
        "\t}\n"
        "\tlayers {\n\t}\n"
        "\tstates {\n"
    ]
    out.extend(f'\t\tstate "{s}" {{\n\t\t}}\n' for s in all_states)
    out.append("\t}\n\tscalars {\n\t}\n\tsubWebs {\n")
    out.append(subweb_block("hands_combat", 1, "1 1 0 1", combat_nodes))
    out.append(subweb_block("hands_relaxed", 0, "0.6 0.8 1 1", relaxed_nodes))
    out.append(subweb_block("death", 0, "1 0.2 0.2 1", death_nodes))
    out.append(subweb_block("electrocute", 0, "0.2 0.8 1 1", elec_nodes))
    out.append(subweb_block("falter", 0, "1 0.6 0.2 1", falter_nodes))
    out.append(subweb_block("spawn", 0, "0.4 1 0.4 1", spawn_nodes))
    out.append(subweb_block("editor", 0, "0 1 0.06 1", editor_nodes))
    out.append("\t}\n}\n")
    return "".join(out)


def _movement_graph(archetype: str) -> Node:
    """Build an acyclic root-down idDeclAIMovementGraph decision tree.

    DOOM 2016 build 13954591 flattens movement graphs into an expanded decision
    tree from ``root`` without a visited set (VK ``0x6de6a0`` / GL ``0x6dda70``),
    so links must form a strict DAG with no back-edges.
    """
    def sub_obj(name: str, walk_state: str, x: int, y: int, *, check_dist: bool = False, max_dist: int = 0) -> Node:
        return block(
            "object",
            kv("className", '"idDeclAIMovementSubGraph"'),
            block(
                "object",
                kv("name", quote(name)),
                block("position", kv("x", str(x)), kv("y", str(y))),
                kv("subwebName", '""'),
                kv("walkState", quote(walk_state)),
                kv("enabled", "true"),
                kv("checkDist", "true" if check_dist else "false"),
                kv("maxWalkStateDist", str(max_dist)),
            ),
        )

    def node_obj(name: str, state: str, flags: str) -> Node:
        return block(
            "node",
            block(
                "object",
                kv("className", '"idDeclAIMovementNode"'),
                block(
                    "object",
                    kv("name", quote(name)),
                    block("position", kv("x", "0"), kv("y", "0")),
                    kv("internalOnly", "false"),
                    kv("stateName", quote(state)),
                    kv("nodeFlags", quote(flags)),
                    kv("enabled", "true"),
                ),
            ),
        )

    def link_obj(start: str, end: str, reason: str) -> Node:
        return block(
            "link",
            block(
                "object",
                kv("className", '"idDeclAIMovementLink"'),
                block(
                    "object",
                    kv("name", quote(f"{start}_To_{end}")),
                    kv("enabled", "true"),
                    kv("rejectReason", quote(reason)),
                ),
            ),
            kv("startNode", quote(start)),
            kv("endNode", quote(end)),
        )

    if archetype == "stationary":
        return block(
            "",
            block(
                "edit",
                block("subGraphs", block("subGraph", sub_obj("subgraph_root", "WALKSTATE_MAX", 0, 0), block("nodes", node_obj("root", "", "MOVE_NODE_NOOP")))),
            ),
        )
    if archetype == "flight":
        return block(
            "",
            block(
                "edit",
                block(
                    "subGraphs",
                    block(
                        "subGraph",
                        sub_obj("subgraph_root", "WALKSTATE_MAX", 0, 0),
                        block("nodes", node_obj("root", "", "MOVE_NODE_NOOP")),
                        block("links", block("root", link_obj("root", "walk", "MOVEREJECT_NOOP"))),
                    ),
                    block(
                        "subGraph",
                        sub_obj("subgraph_walk", "WALKSTATE_WALKING", 0, 112, check_dist=True, max_dist=800),
                        block("nodes", node_obj("walk", "walk", "MOVE_NODE_DEFAULT")),
                        block("links", block("walk", link_obj("walk", "run", "MOVEREJECT_WALKSTATE"))),
                    ),
                    block(
                        "subGraph",
                        sub_obj("subgraph_run", "WALKSTATE_RUNNING", 0, 224, max_dist=1200),
                        block("nodes", node_obj("run", "run", "MOVE_NODE_DEFAULT")),
                    ),
                ),
            ),
        )
    return block(
        "",
        block(
            "edit",
            block(
                "subGraphs",
                block(
                    "subGraph",
                    sub_obj("subgraph_root", "WALKSTATE_MAX", 0, 0),
                    block("nodes", node_obj("root", "", "MOVE_NODE_NOOP")),
                    block("links", block("root", link_obj("root", "walk", "MOVEREJECT_NOOP"))),
                ),
                block(
                    "subGraph",
                    sub_obj("subgraph_walk", "WALKSTATE_WALKING", 0, 112, check_dist=True, max_dist=200),
                    block("nodes", node_obj("walk", "walk", "MOVE_NODE_DEFAULT")),
                    block("links", block("walk", link_obj("walk", "run", "MOVEREJECT_WALKSTATE"))),
                ),
                block(
                    "subGraph",
                    sub_obj("subgraph_run", "WALKSTATE_RUNNING", 0, 224, check_dist=True, max_dist=400),
                    block("nodes", node_obj("run", "run", "MOVE_NODE_DEFAULT")),
                    block("links", block("run", link_obj("run", "sprint", "MOVEREJECT_WALKSTATE"))),
                ),
                block(
                    "subGraph",
                    sub_obj("subgraph_sprint", "WALKSTATE_SPRINTING", 0, 336),
                    block("nodes", node_obj("sprint", "sprint", "MOVE_NODE_DEFAULT")),
                ),
            ),
        ),
    )


def _write_damage_decl(folder: Path, rel_no_ext: str, amount: float, *, melee: bool = False,
                       radius_units: float = 0.0, self_scale: float = 0.0) -> str:
    val = max(1.0, round(float(amount), 2))
    if radius_units > 0:
        base = "damage/zion/ai/range_splash_base"
        parms = block(
            "damageParms",
            kv("maxDamage", fmt(val)),
            kv("minDamage", "0"),
            kv("radius", fmt(radius_units)),
            kv("playerDamageScale", "1"),
            kv("selfDamageScale", fmt(self_scale)),
        )
    elif melee:
        base = "damage/zion/ai/melee_base"
        parms = block(
            "damageParms",
            kv("maxDamage", fmt(val)),
            kv("minDamage", fmt(val)),
            kv("playerDamageScale", "1"),
        )
    else:
        base = "damage/zion/ai/range_single_base"
        parms = block(
            "damageParms",
            kv("maxDamage", fmt(val)),
            kv("minDamage", fmt(val)),
            kv("playerDamageScale", "1"),
        )
    _put_decl(folder, rel_no_ext + ".decl", block("", kv("inherit", quote(base)), block("edit", parms)))
    return rel_no_ext


def _donor_for_projectile(proj_name: str, proj_fields: dict[str, str]):
    low = proj_name.lower()
    if proj_fields.get("model", "").lower().startswith("hellknight_fireball"):
        return "projectile/zion/ai/baron/projectile", "projectile_ent/zion/ai/baron/ball", False
    if "bfg" in low:
        return "projectile/player/coop/loadout/bfg_mp_base", "projectile_ent/player/coop/loadout/bfg_mp_base", True
    if "rev_rocket" in low:
        return "projectile/zion/ai/revenant/rocket", "projectile_ent/zion/ai/revenant/rocket", False
    if "cyber" in low:
        return "projectile/zion/ai/revenant/rocket_barrage", "projectile_ent/zion/ai/revenant/rocket_barrage", False
    if "mancubus" in low or "guardian" in low:
        return "projectile/zion/ai/mancubus/primary", "projectile_ent/zion/ai/mancubus/primary", False
    if "hellknight" in low:
        return "projectile/zion/ai/baron/projectile", "projectile_ent/zion/ai/baron/ball", False
    if "cacodemon" in low:
        return "projectile/zion/ai/cacodemon/bile", "projectile_ent/zion/ai/cacodemon/bile", False
    if "telekinetic" in low or "vagary" in low:
        return "projectile/zion/ai/oliviasguard/boulder", "projectile_ent/zion/ai/oliviasguard/boulder", False
    if "bullet" in low or "cgun" in low or "sentry" in low or float(proj_fields.get("velocity", "0 0 0").split()[0]) >= 1800:
        return "projectile/zion/ai/hellified_soldier/plasma", "projectile_ent/zion/ai/hellified_soldier/plasma", False
    return "projectile/zion/ai/imp/fireball", "projectile_ent/zion/ai/imp/fireball", False


def _is_bullet_projectile(proj_name: str, proj_fields: dict[str, str]) -> bool:
    low = proj_name.lower()
    return ("bullet" in low or "cgun" in low) and not proj_fields.get("model")


def _write_projectile_decl(folder: Path, slug: str, stem: str, proj_name: str, proj_fields: dict[str, str],
                           defs: dict[str, dict[str, str]], player_hp: float, sound_refs: dict[str, str],
                           *, pellets: int = 1, spread_deg: float = 0.0, fire_sound_override: str | None = None) -> dict:
    is_bullet = _is_bullet_projectile(proj_name, proj_fields)
    proj_rel = f"decls/projectile/{slug}_{stem}"

    dmg_def = defs.get(proj_fields.get("def_damage", "").lower(), {})
    direct_amt = enemies.damage(float(dmg_def.get("damage", "10")), player_hp)
    dmg_rel = _write_damage_decl(folder, f"decls/damage/{slug}_{stem}", direct_amt, melee=False)

    splash_rel = None
    splash_name = proj_fields.get("def_splash_damage", "").lower()
    if splash_name and splash_name in defs and "damage" in defs[splash_name]:
        sd = defs[splash_name]
        splash_amt = enemies.damage(float(sd["damage"]), player_hp)
        rad = float(sd.get("radius", "96")) * md5.SCALE
        splash_rel = _write_damage_decl(folder, f"decls/damage/{slug}_{stem}_splash", splash_amt, radius_units=rad)

    fire_key = (fire_sound_override or proj_fields.get("snd_fire", "")).lower()
    fire_snd = sound_refs.get(fire_key)

    if is_bullet:
        proj_base = (
            "projectile/player/coop/loadout/combat_shotgun_mp_base"
            if pellets > 1
            else "projectile/player/coop/loadout/heavy_assault_rifle_mp_base"
        )
        proj_edit = block(
            "edit",
            kv("hitscan", "true"),
            kv("damageDecl", quote(dmg_rel)),
            kv("splashDamageDecl", quote(splash_rel) if splash_rel else "NULL"),
            kv("spawnCount", str(max(1, pellets))),
            kv("spawnSpreadDegrees", str(max(0, int(round(spread_deg))))),
            kv("useDartboardSpread", "false"),
            kv("maxRange", "4096"),
            kv("fireSound", quote(fire_snd) if fire_snd else "NULL"),
        )
        _put_decl(folder, proj_rel + ".decl", block("", kv("inherit", quote(proj_base)), proj_edit))
        return {
            "source": proj_name,
            "projectile": proj_rel,
            "entity": None,
            "damage": dmg_rel,
            "splash_damage": splash_rel,
            "speed": 0.0,
            "direct_damage": direct_amt,
            "pellets": pellets,
            "hitscan": True,
            "gravity": 0.0,
        }

    proj_base, ent_base, is_bfg = _donor_for_projectile(proj_name, proj_fields)
    ent_rel = f"entities/projectile/{slug}_{stem}"

    vel_raw = proj_fields.get("velocity", "750 0 0").split()
    speed = max(200.0, round(math.hypot(*map(float, vel_raw[:3])) * md5.SCALE, 1))
    # Cap instant-bullet tracer velocity to a readable, reliable physics step speed in 2016.
    speed = min(speed, 2800.0)
    radius = 6.0
    if "mins" in proj_fields:
        radius = max(2.0, round(abs(float(proj_fields["mins"].split()[0])) * md5.SCALE, 2))
    grav = float(proj_fields.get("gravity", "0") or 0)

    ent_edit = block(
        "edit",
        kv("projectileDecl", quote(proj_rel)),
        block("clipModelInfo", block("size", kv("x", fmt(radius * 2)), kv("y", fmt(radius * 2)), kv("z", fmt(radius * 2)))),
    )
    if is_bfg:
        ent_edit.set("dotUndeadDamageDecl", "NULL")
        ent_edit.set("dotUndeadEventSound", "NULL")
    _put_decl(folder, ent_rel + ".decl", block("", kv("inherit", quote(ent_base)), ent_edit))

    not_hitscan = block(
        "notHitscanInfo",
        kv("entityDef", quote(ent_rel)),
        kv("speed", fmt(speed)),
        kv("explodeOnImpact", "true" if proj_fields.get("detonate_on_world", "1") != "0" else "false"),
        kv("parabolicFlight", "false"),
        kv("autoDetonateSpeedHack", "false"),
        kv("minTrajectoryTime", "0"),
        kv("maxTrajectoryTime", "0"),
        block("physicsProperties", kv("noGravity", "true" if abs(grav) < 1e-4 else "false"), kv("playerClipRadius", fmt(radius))),
    )
    if fly_snd := sound_refs.get(proj_fields.get("snd_fly", "").lower()):
        not_hitscan.set("flySound", quote(fly_snd))
    if exp_snd := sound_refs.get(proj_fields.get("snd_explode", "").lower()):
        not_hitscan.set("explodeSound", quote(exp_snd))

    proj_edit = block(
        "edit",
        kv("hitscan", "false"),
        kv("damageDecl", quote(dmg_rel)),
        kv("splashDamageDecl", quote(splash_rel) if splash_rel else "NULL"),
        kv("spawnCount", str(max(1, pellets))),
        kv("maxRange", "4096"),
        not_hitscan,
    )
    if fire_snd:
        proj_edit.set("fireSound", quote(fire_snd))
    _put_decl(folder, proj_rel + ".decl", block("", kv("inherit", quote(proj_base)), proj_edit))
    return {
        "source": proj_name,
        "projectile": proj_rel,
        "entity": ent_rel,
        "damage": dmg_rel,
        "splash_damage": splash_rel,
        "speed": speed,
        "direct_damage": direct_amt,
        "pellets": pellets,
        "hitscan": False,
        "gravity": round(abs(grav) * md5.SCALE, 2) if abs(grav) >= 1e-4 else 0.0,
    }


def _lua_table(obj, indent: int = 2) -> str:
    pad = " " * indent
    inner_pad = " " * (indent + 2)
    if isinstance(obj, bool):
        return "true" if obj else "false"
    if isinstance(obj, int):
        return str(obj)
    if isinstance(obj, float):
        return f"{round(obj, 4):g}"
    if isinstance(obj, str):
        if obj.startswith("@RAW:"):
            return obj[5:]
        return lua_string(obj)
    if isinstance(obj, list):
        if not obj:
            return "{}"
        if all(isinstance(v, (str, int, float, bool)) for v in obj):
            return "{ " + ", ".join(_lua_table(v, indent + 2) for v in obj) + " }"
        items = [inner_pad + _lua_table(v, indent + 2) for v in obj]
        return "{\n" + ",\n".join(items) + "\n" + pad + "}"
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        rows = []
        for k, v in obj.items():
            if v is None:
                continue
            rows.append(f"{inner_pad}{k} = {_lua_table(v, indent + 2)}")
        return "{\n" + ",\n".join(rows) + "\n" + pad + "}"
    raise TypeError(f"Unsupported Lua literal: {obj!r}")


def _build_combat_plan(
    folder: Path,
    slug: str,
    archetype: str,
    fields: dict[str, str],
    model_def: read.Model,
    defs: dict[str, dict[str, str]],
    actor_damage: dict[str, float],
    player_hp: float,
    sound_refs: dict[str, str],
    action_clips: dict[str, tuple[str, int]],
    clip_fps: dict[str, int],
    visible_shaders: list[str],
    fallback_damage: dict[str, float],
    helper_def: str | None,
    script: str,
    expansion: bool,
):
    """Derive authentic DOOM 3 attacks, projectiles, damages, shield, and summons from mounted defs & clips."""
    web_prefix = "hands_combat/"
    attacks: list[dict] = []
    owned_decls: list[tuple[str, str]] = []
    used_refs: set[str] = set()
    projectile_records: list[dict] = []
    damage_records: dict[str, str] = {}

    def lua_decl_name(rel_path: str) -> str:
        for pre in ("entities/", "sounds/", "effects/", "materials/", "particles/"):
            if rel_path.startswith(pre):
                return rel_path[len(pre):]
        if rel_path.startswith("decls/"):
            _, _, rest = rel_path[6:].partition("/")
            return rest
        return rel_path

    def ensure_melee_damage(dname: str, amount_override: float | None = None) -> tuple[str, float]:
        key = re.sub(r"[^a-z0-9_]+", "_", dname.lower()).strip("_")
        if key in damage_records:
            amt = amount_override if amount_override is not None else enemies.damage(float(defs[dname]["damage"]), player_hp)
            return lua_decl_name(damage_records[key]), amt
        if amount_override is not None:
            amt = amount_override
        else:
            amt = enemies.damage(float(defs.get(dname, {}).get("damage", "10")), player_hp)
        rel = _write_damage_decl(folder, f"decls/damage/{slug}_{key}", amt, melee=True)
        damage_records[key] = rel
        used_refs.add(rel)
        return lua_decl_name(rel), amt

    def anim_ref(name: str) -> tuple[str, int, int]:
        _, frames = action_clips[name]
        fps = clip_fps[name]
        return web_prefix + name, frames, fps

    c = read.defines(script)
    constants = c if expansion else None
    melee_reach = max(24.0, round(float(fields.get("melee_range", "0") or 0) * md5.SCALE, 1))
    fire_snd_hint = fields.get("snd_fire") or fields.get("snd_attackmissile") or fields.get("snd_burn")

    # 1. Special Boss / Elite / Archetype attacks from source defs and animation commands
    has_shield = any("zsheild" in s.lower() or "shield" in s.lower() for s in visible_shaders)
    explode_key = fields.get("def_explode_damage", "").lower()
    death_damage_rel = None
    death_damage_lua = None
    if explode_key and explode_key in defs:
        ed = defs[explode_key]
        e_amt = enemies.damage(float(ed.get("damage", "50")), player_hp)
        e_rad = float(ed.get("radius", "128")) * md5.SCALE
        death_damage_rel = _write_damage_decl(folder, f"decls/damage/{slug}_explode", e_amt, radius_units=e_rad)
        death_damage_lua = lua_decl_name(death_damage_rel)
        used_refs.add(death_damage_rel)
        owned_decls.append(("damage", death_damage_lua))

    def radius_damage(name, default):
        definition = defs[name]
        amount = enemies.damage(float(definition["damage"]), player_hp)
        radius = float(definition["radius"])*md5.SCALE if "radius" in definition else default
        rel = _write_damage_decl(folder, f"decls/damage/{slug}_{name}", amount, radius_units=radius)
        damage_records[name] = rel
        used_refs.add(rel)
        return lua_decl_name(rel)

    # Arch-vile flamewall & incinerate attacks (damage_archvilefirewall / damage_archvileincinerate)
    for f_anim, d_key, cd in (
        ("turret_attack", "damage_archvileincinerate", 3.5),
        ("incinerate_attack", "damage_archvileincinerate", 3.5),
        ("flamewall_attack", "damage_archvilefirewall", 4.5),
    ):
        if f_anim in action_clips and d_key in defs and "ARCH_FLAME_WALL_NUM" in c:
            aref, frames, fps = anim_ref(f_anim)
            cmd_frame = next((f for f, op, _ in model_def.anims[f_anim].commands if op == "object_call"), 10)
            damage = radius_damage(d_key, 64)
            fire = lua_string(slug + "_fire")
            if f_anim == "flamewall_attack":
                count = int(c["ARCH_FLAME_WALL_NUM"])
                step = c["ARCH_FLAME_WALL_SEPERATION"] * md5.SCALE
                effect = f'd3.fire_line("{damage}", {count}, {step:g}, {fire})'
            else:
                effect = f'd3.incinerate("{damage}", {fire})'
            attacks.append({
                "kind": "custom", "execute": "@RAW:" + effect,
                "min_range": 110,
                "range": 960,
                "reach": 1100,
                "animation": aref,
                "frame": max(1, min(cmd_frame, frames)),
                "fps": fps,
                "duration": round(max(frames / fps, (cmd_frame + 6) / fps + 0.25), 3),
                "cooldown": cd,
            })

    # Summon attacks (Arch-vile resurrection, Guardian spawn_seeker)
    if helper_def:
        helper_lua = lua_decl_name(helper_def)
        for s_anim in ("resurrection", "spawn_seeker"):
            if s_anim in action_clips:
                aref, frames, fps = anim_ref(s_anim)
                cmd_frame = next((f for f, op, _ in model_def.anims[s_anim].commands if op == "object_call"), 10)
                attacks.append({
                    "kind": "summon",
                    "when": "@RAW:d3.can_summon",
                    "count": 3 if s_anim == "spawn_seeker" else 1,
                    "interval": frames / fps if s_anim == "spawn_seeker" else 0,
                    "decl": helper_lua,
                    "tag": "summon",
                    "min_range": 140,
                    "range": 1100,
                    "reach": 1200,
                    "animation": aref,
                    "frame": max(1, min(cmd_frame, frames)),
                    "fps": fps,
                    "duration": round(max(frames / fps, cmd_frame / fps + 0.25) * (3 if s_anim == "spawn_seeker" else 1), 3),
                    "cooldown": 9.0,
                })

    # Primary def_projectile ranged attacks
    proj_names = encounters.projectile_names(fields)
    if fields.get("def_asteroid"):
        proj_names.append(fields["def_asteroid"].lower())
    # Vagary telekinetic throw (ai_monster_boss_vagary.script combat_range throws objects with damage_vagaryobject at 1500 in/s)
    if not proj_names and "damage_vagaryobject" in actor_damage:
        p_rec = _write_projectile_decl(
            folder, slug, "telekinetic", "projectile_vagary_telekinetic",
            {"velocity": "1500 0 0", "def_damage": "damage_vagaryobject", "snd_fire": fields.get("snd_range_attack", "")},
            defs, player_hp, sound_refs,
        )
        projectile_records.append(p_rec)
        p_lua = lua_decl_name(p_rec["projectile"])
        owned_decls.append(("projectile", p_lua))
        owned_decls.append(("damage", lua_decl_name(p_rec["damage"])))
        used_refs.update((p_rec["projectile"], p_rec["entity"], p_rec["damage"]))
        r_anim_name = "sight" if "sight" in action_clips else next(iter(action_clips))
        aref, frames, fps = anim_ref(r_anim_name)
        for ph, cnt, cd in ((1, 1, 2.4), (2, 2, 2.0), (3, 3, 1.6)):
            attacks.append({
                "kind": "projectile",
                "phase": ph,
                "decl": p_lua,
                "tags": ["muzzle_left", "muzzle_right"],
                "count": cnt,
                "interval": 0.28 if cnt > 1 else 0,
                "min_range": 140,
                "range": 1200,
                "reach": 1400,
                "animation": aref,
                "frame": min(14, frames),
                "fps": fps,
                "duration": round(max(frames / fps, 0.58 + cnt * 0.3), 3),
                "cooldown": cd,
            })

    guided_hook = None
    for idx_p, pname in enumerate(proj_names):
        pfields = defs[pname]
        is_shotgun = "shotgun" in pname
        pellets = 7 if is_shotgun else 1
        spread_deg = float(fields.get("projectile_spread") or pfields.get("spread") or 0)
        stem = "shot" if idx_p == 0 else f"shot_{idx_p + 1}"
        p_rec = _write_projectile_decl(
            folder, slug, stem, pname, pfields, defs, player_hp, sound_refs,
            pellets=pellets, spread_deg=spread_deg, fire_sound_override=fire_snd_hint,
        )
        projectile_records.append(p_rec)
        p_lua = lua_decl_name(p_rec["projectile"])
        owned_decls.append(("projectile", p_lua))
        owned_decls.append(("damage", lua_decl_name(p_rec["damage"])))
        if p_rec["splash_damage"]:
            owned_decls.append(("damage", lua_decl_name(p_rec["splash_damage"])))
        used_refs.update((p_rec["projectile"], p_rec["damage"]))
        if p_rec["entity"]:
            used_refs.add(p_rec["entity"])
        if p_rec["splash_damage"]:
            used_refs.add(p_rec["splash_damage"])
        if "rev_rocket" in pname or pfields.get("spawnclass") == "idGuidedProjectile":
            guided_hook = (p_lua, p_rec["speed"])
        if constants is not None and archetype == "boss":
            continue

        range_candidates = [
            k for k in action_clips
            if re.fullmatch(r"(?:range_attack(?:_loop)?|turret_attack|crouch_fire|crouch_range_attack_loop|evade_left|evade_right)\d*", k)
            and (any(op in ("launch_missile", "object_call") for _, op, _ in model_def.anims[k].commands)
                 or archetype == "stationary")
        ]
        if not range_candidates and archetype == "stationary":
            range_candidates = ["idle"]
        for rname in range_candidates:
            aref, frames, fps = anim_ref(rname)
            cmds = model_def.anims[rname].commands if rname in model_def.anims else ()
            launch_frames = [f for f, op, _ in cmds if op == "launch_missile"]
            obj_frames = [f for f, op, _ in cmds if op == "object_call"]
            first_f = (launch_frames[0] if launch_frames else (obj_frames[0] if obj_frames else min(6, frames)))
            first_f = max(1, min(first_f, frames))
            launch_joints = [_canon_actor_joint(arg) for _, op, arg in cmds if op == "launch_missile"]
            is_rapid_gun = any(w in pname for w in ("machinegun", "cgun", "turret", "sentry"))
            cnt = 6 if is_rapid_gun and not launch_frames else 1
            interval = c.get("TURRET_FIRE_RATE", .11)
            if "TURRET_MIN_ATTACK_TIME" in c:
                first_f, cnt = 1, math.ceil(c["TURRET_MIN_ATTACK_TIME"] / interval)
            rate = next((v for k, v in c.items() if k.endswith("_ATTACK_RATE")), None)
            last = (launch_frames[-1] if launch_frames else first_f) - 1
            dur = max(frames / fps, last / fps + (cnt - 1) * interval + interval)
            row = {
                "kind": "bullet" if p_rec["hitscan"] else "projectile",
                "decl": p_lua,
                "min_range": 0 if archetype == "stationary" else (96 if melee_reach < 140 else 130),
                "range": 1400 if archetype in ("stationary", "boss") else 1100,
                "reach": 1600 if archetype in ("stationary", "boss") else 1250,
                "animation": None if archetype == "stationary" else aref,
                "fps": fps,
                "duration": round(dur, 3),
                "cooldown": (0 if "TURRET_FIRE_RATE" in c else
                             rate or (.9 if is_rapid_gun else 1.8)),
            }
            if p_rec["hitscan"] and spread_deg > 0:
                row["spread"] = spread_deg
            elif not p_rec["hitscan"] and p_rec.get("gravity", 0.0) > 0:
                row["speed"] = p_rec["speed"]
                row["gravity"] = p_rec["gravity"]
            if launch_frames:
                row.update(frames=launch_frames, tags=launch_joints)
            else:
                row.update(tag="muzzle", frame=first_f, count=cnt, interval=interval)
            attacks.append(row)

    # The Cyberdemon's script kicks without playing an animation. It
    # shoves the contact immediately, then applies direct damage after .5s.
    if fields.get("def_kickdamage"):
        damage, amount = ensure_melee_damage(fields["def_kickdamage"].lower())
        attacks.append(dict(kind="melee", damage=damage, amount=amount,
                            range=65*md5.SCALE, reach=(65 + 100)*md5.SCALE,
                            start=f"@RAW:d3.kick({200*md5.SCALE:g})", windup=.5, duration=.65, cooldown=.6))

    # Leap / Dive / Charge / Phase-dash gap-closers
    gap_damage = re.search(r'(?:attackBegin|attackMelee)\s*\(\s*"([^"]*(?:leap|charge)[^"]*)"',
                           read.uncomment(script), re.I)
    for gap_anim, g_kind in (
        ("leap_attack", "leap"),
        ("charge", "dive" if archetype == "flight" else "charge"),
        ("jump_start", "dive" if archetype == "flight" else "leap"),
    ):
        if gap_anim in action_clips and archetype != "stationary" and not (constants is not None and archetype == "boss"):
            aref, frames, fps = anim_ref(gap_anim)
            cmds = model_def.anims[gap_anim].commands if gap_anim in model_def.anims else ()
            d_arg = next((arg.lower() for _, op, arg in cmds if op in ("melee", "attack_begin") and arg), "")
            if gap_damage:
                d_arg = gap_damage[1].lower()
            if d_arg and d_arg in defs:
                d_rel, d_amt = ensure_melee_damage(d_arg)
            elif fallback_damage:
                first_k, first_v = max(fallback_damage.items(), key=lambda kv_item: kv_item[1])
                d_rel, d_amt = ensure_melee_damage(first_k, amount_override=first_v)
            else:
                any_melee = next((k for k in defs if k.startswith("melee_") and slug.split("_")[0] in k and "damage" in defs[k]), None)
                d_rel, d_amt = ensure_melee_damage(any_melee or "leap_hit", amount_override=12.0 if not any_melee else None)
            hit_f = next((f for f, op, _ in cmds if op in ("melee", "attack_begin")), max(2, min(12, frames - 1)))
            attacks.append({
                "kind": g_kind,
                "damage": d_rel,
                "amount": round(d_amt, 2),
                "min_range": 140 if g_kind != "dive" else 96,
                "range": 480 if archetype == "flight" else 380,
                "reach": max(110.0, melee_reach + 24.0),
                "animation": aref,
                "frame": max(1, min(hit_f, frames)),
                "fps": fps,
                "duration": round(max(frames / fps, hit_f / fps + 0.25), 3),
                "cooldown": 3.2,
            })
            break

    for action in attacks:
        if action["kind"] not in ("leap", "charge", "dive"):
            continue
        for key in c:
            if not key.endswith(("_LEAP_SPEED", "_CHARGE_SPEED")):
                continue
            prefix = key[:-5]
            action.update(speed=c[key]*md5.SCALE, min_range=c.get(prefix+"RANGE_MIN", 48)*md5.SCALE,
                          range=c.get(prefix+"RANGE_MAX", c.get(prefix+"RANGE", 768))*md5.SCALE,
                          cooldown=c.get(prefix+"RATE", c.get("LOSTSOUL_ATTACK_RATE", 3.2)))
            if prefix+"MAXHEIGHT" in c and action["kind"] == "leap":
                action["height"] = c[prefix+"MAXHEIGHT"] * md5.SCALE

    # Tentacle extended whip (commando_tentacle range_attack1..3 with tentacle_attack_start)
    for t_anim in action_clips:
        if t_anim in action_clips and not proj_names:
            cmds = model_def.anims[t_anim].commands
            if any(op == "object_call" and "tentacle" in arg for _, op, arg in cmds):
                aref, frames, fps = anim_ref(t_anim)
                hit_f = next((f for f, op, arg in cmds if op == "object_call" and "start" in arg), 18)
                d_rel, d_amt = ensure_melee_damage(fields["def_tentacle"].lower())
                maximum = c["ZCT_TENTACLE_RANGE_MAX"] * md5.SCALE
                attacks.append({
                    "kind": "melee",
                    "damage": d_rel,
                    "amount": round(d_amt, 2),
                    "min_range": 0 if t_anim.startswith("melee") else melee_reach,
                    "range": maximum,
                    "reach": maximum + 20,
                    "animation": aref,
                    "frame": max(1, min(hit_f, frames)),
                    "fps": fps,
                    "duration": round(max(frames / fps, hit_f / fps + 0.25), 3),
                    "cooldown": 1.8,
                })

    # Tick proximity detonation attack (monster_demon_trite declares editor_var no_explode for reachable combat)
    if death_damage_lua is not None and "editor_var no_explode" not in fields:
        m_anim = "melee_attack1" if "melee_attack1" in action_clips else next(iter(action_clips))
        aref, frames, fps = anim_ref(m_anim)
        attacks.append({
            "kind": "custom",
            "priority": 4, "hull": True,
            "execute": f"@RAW:d3.detonate_attack({lua_string(death_damage_lua)})",
            "min_range": 0,
            "range": 76,
            "reach": 110,
            "animation": aref,
            "frame": min(10, frames),
            "fps": fps,
            "duration": round(max(frames / fps, 0.8), 3),
            "cooldown": 2.0,
        })

    # Direct melee attacks (melee_attack*, walk_attack*, chainsaw continuous rip, or fallback contact melee)
    melee_candidates = [
        k for k in sorted(action_clips)
        if k.startswith(("melee_attack", "walk_attack"))
    ]
    for mname in ([] if constants is not None and archetype == "boss" else melee_candidates):
        aref, frames, fps = anim_ref(mname)
        cmds = model_def.anims[mname].commands
        melee_cmds = [(f, arg.lower()) for f, op, arg in cmds if op in ("melee", "attack_begin") and arg]
        saw_start = next((f for f, op, arg in cmds if op == "object_call" and arg == "start_attack"), None)
        saw_end = next((f for f, op, arg in cmds if op == "object_call" and arg == "end_attack" and (saw_start is None or f > saw_start)), None)
        if saw_start is not None and "melee_zombie_chainsaw" in defs:
            d_rel, d_amt = ensure_melee_damage("melee_zombie_chainsaw", amount_override=max(2.0, enemies.damage(float(defs["melee_zombie_chainsaw"]["damage"]), player_hp) * 2.0))
            span_frames = max(6, (saw_end or (frames - 4)) - saw_start)
            cnt = max(4, min(8, span_frames // 2))
            iv = round(span_frames / (fps * cnt), 3)
            dur = max(frames / fps, (saw_start - 1) / fps + (cnt - 1) * iv + 0.25)
            attacks.append({
                "kind": "melee",
                "damage": d_rel,
                "amount": round(d_amt, 2),
                "min_range": 0,
                "range": melee_reach,
                "reach": melee_reach + 20.0,
                "animation": aref,
                "frame": max(1, min(saw_start, frames)),
                "fps": fps,
                "count": cnt,
                "interval": iv,
                "duration": round(dur, 3),
                "cooldown": 0.6,
            })
        elif melee_cmds:
            first_f, d_arg = melee_cmds[0]
            d_rel, d_amt = ensure_melee_damage(d_arg)
            hits = [dict(zip(("damage", "amount"), ensure_melee_damage(arg))) for _, arg in melee_cmds]
            reach = c["MELEE_INIT"] * md5.SCALE if "MELEE_INIT" in c else melee_reach
            attacks.append({
                "kind": "melee", "damage": d_rel, "amount": d_amt,
                "range": reach, "reach": reach + 24.0, "animation": aref,
                "frames": [f for f, _ in melee_cmds], "fps": fps,
                "hits": hits if any(hit != hits[0] for hit in hits) else None,
                "duration": round(max(frames / fps, (melee_cmds[-1][0]-1) / fps + .25), 3),
                "cooldown": c.get("SABAOTH_ATTACK_RATE_MELEE", .85),
            })

    if not attacks and fallback_damage:
        first_k, first_v = min(fallback_damage.items(), key=lambda kv_item: kv_item[1])
        d_rel, d_amt = ensure_melee_damage(first_k, amount_override=first_v)
        attacks.append({
            "kind": "melee",
            "damage": d_rel,
            "amount": round(d_amt, 2),
            "min_range": 0,
            "range": melee_reach,
            "reach": melee_reach + 20.0,
            "windup": 0.2,
            "duration": 0.75,
            "cooldown": 0.9,
        })

    standoff = 48
    if archetype == "stationary":
        standoff = 0
    elif proj_names or "damage_vagaryobject" in actor_damage or "incinerate_attack" in action_clips:
        standoff = 320 if archetype != "boss" else 380
    elif archetype == "flight":
        standoff = 64

    spec: dict = {
        "rotate_attacks": True,
        "idle_anim": web_prefix + "idle",
        "standoff": standoff,
        "attacks": attacks,
    }
    if archetype == "flight":
        fly_z = round(float(fields.get("fly_offset", "48") or 48) * md5.SCALE, 1)
        spec["fly_offset"] = max(24.0, min(fly_z if fly_z > 0 else 48.0, 120.0))
        if proj_names or fallback_damage:
            spec["orbit"] = 48
    if has_shield:
        spec["shield"] = {"half_angle": 55, "scale": 0.15}
    if death_damage_lua:
        spec["death_damage"] = death_damage_lua
    if guided_hook:
        spec["projectile"] = f"@RAW:d3.guided_rocket({lua_string(guided_hook[0])}, {round(guided_hook[1], 1):g})"

    pain_snd = sound_refs.get(fields.get("snd_pain", "").lower())
    death_snd = sound_refs.get(fields.get("snd_death", "").lower())
    if pain_snd or death_snd:
        p_arg = lua_string(lua_decl_name(pain_snd)) if pain_snd else "nil"
        d_arg = lua_string(lua_decl_name(death_snd)) if death_snd else "nil"
        spec["client"] = f"@RAW:d3.client_voice({p_arg}, {d_arg})"
        if pain_snd:
            used_refs.add(pain_snd)
        if death_snd:
            used_refs.add(death_snd)

    if "WRAITH_INVISIBLE_DELAY_MIN" in c:
        spec["phase_shift"] = {
            "near": c["WRAITH_INVISIBLE_DIST_MIN"]*md5.SCALE,
            "far": c["WRAITH_INVISIBLE_DIST_MAX"]*md5.SCALE,
            "duration": [c["WRAITH_INVISIBLE_DELAY_"+n] for n in ("MIN", "MAX")],
            "rest": [c["WRAITH_VISIBLE_DELAY_"+n] for n in ("MIN", "MAX")],
        }
        for key in ("snd_fade_in", "snd_fade_out"):
            if ref := sound_refs.get(fields.get(key, "").lower()):
                spec["phase_shift"][key] = lua_decl_name(ref)
                used_refs.add(ref)
    if expansion or "GUARDIAN_NUM_PROJECTILES" in c:
        encounters.combat(spec, model_def, action_clips, clip_fps, fields, c,
                          [lua_decl_name(p["projectile"]) for p in projectile_records],
                          ensure_melee_damage, radius_damage, lua_decl_name(helper_def) if helper_def else None,
                          [p["speed"] for p in projectile_records],
                          [p.get("gravity", 0.0) for p in projectile_records])
        if spec.get("teleport"):
            spec["blink_fx"] = f"{slug}_spawn_fx"
    close = any(a["kind"] == "melee" for a in attacks)
    for action in attacks:
        if action["kind"] in ("projectile", "bullet") and not close:
            action["min_range"] = 0
        if action["kind"] == "melee":
            action.update(hull=True, priority=3)
            if spec.get("phase_shift"):
                action["when"] = "@RAW:d3.visible"
        elif action["kind"] in ("charge", "dive", "leap") and action.get("speed"):
            action["contact"] = True
            action["duration"] = max(action["duration"], round(action["range"]/action["speed"] + .3, 3))
        elif action["kind"] == "summon":
            action["priority"] = 2
    if not attacks:
        raise ValueError(f"No attack bindings for {slug}")
    for d_rel in damage_records.values():
        owned_decls.append(("damage", lua_decl_name(d_rel)))

    return {
        "spec": spec,
        "owned_decls": owned_decls,
        "used_refs": sorted(used_refs),
        "projectiles": projectile_records,
        "damages": damage_records,
        "has_shield": "shield" in spec,
        "death_damage": death_damage_rel,
    }


def _emit_helper_actor(
    folder: Path,
    owner_slug: str,
    donor_slug: str,
    donor_info: dict,
    stock_index: StockIndex,
) -> dict:
    """Emit a dedicated helper idAI2 + unique aiBehavior for owned summons (`helper = true`)."""
    helper_slug = f"{owner_slug}_summon"
    beh_rel = f"decls/aibehavior/{helper_slug}"
    ent_rel = f"entities/{helper_slug}"

    behavior = block(
        "",
        kv("inherit", '"behaviors/zion/default"'),
        block("edit", block("movementBehaviors", kv("movementGraph", quote(f"decls/aimovementgraph/{donor_slug}")))),
    )
    donor_ent = donor_info["entity_tree"].copy()
    edit = donor_ent.get("edit")
    S.bind_scripted_combat(edit, edit, behavior.get("edit"))
    edit.ensure("aiEditable").ensure("behaviors").set("decl", quote(beh_rel))
    edit.ensure("aiEditable").remove("spawnSettings")
    hp_node = edit.ensure("aiHealth").ensure("components").ensure("components[0]")
    helper_hp = max(60, round(donor_info["target_health"] * 0.65))
    hp_node.set("max", fmt(helper_hp))
    hp_node.set("starting", fmt(helper_hp))
    _put_decl(folder, beh_rel + ".decl", behavior)
    _put_decl(folder, ent_rel + ".decl", donor_ent)

    web_prefix = "hands_combat/"
    d_rel = _write_damage_decl(folder, f"decls/damage/{helper_slug}_melee", 10.0, melee=True)
    d_lua = f"{helper_slug}_melee"
    helper_archetype = donor_info["archetype"]
    helper_spec = {
        "helper": True,
        "idle_anim": web_prefix + "idle",
        "standoff": 56,
        "attacks": [
            {
                "kind": "dive" if helper_archetype == "flight" else "melee",
                "damage": d_lua,
                "amount": 10,
                "min_range": 0,
                "range": 220 if helper_archetype == "flight" else 96,
                "reach": 112,
                "windup": 0.25,
                "duration": 0.8,
                "cooldown": 1.0,
            }
        ],
    }
    if helper_archetype == "flight":
        helper_spec["fly_offset"] = 64
    return {
        "slug": helper_slug,
        "donor_slug": donor_slug,
        "donor_af": donor_info.get("af"),
        "entity": ent_rel,
        "entity_lua": helper_slug,
        "behavior": beh_rel,
        "damage": d_rel,
        "damage_lua": d_lua,
        "archetype": helper_archetype,
        "spec": helper_spec,
    }


def _entry_script(slug: str, archetype: str, plan: dict, helper: dict | None) -> str:
    lines = [
        "api = 1",
        f'owns("entities/{slug}")',
        f'owns("{slug}_encounter")',
        f'owns("{slug}_spawn_fx")',
    ]
    seen_decl = set()
    if plan.get("fire"):
        lines.append(f'owns("{slug}_fire")')
    if helper and helper["spec"].get("flame"):
        lines.append(f'uses("entities/{helper["spec"]["flame"]}")')
    for d_type, d_name in plan["owned_decls"]:
        if (d_type, d_name) not in seen_decl:
            seen_decl.add((d_type, d_name))
            lines.append(f"decl({lua_string(d_type)}, {lua_string(d_name)})")
    if helper:
        lines.append(f'owns({lua_string(helper["entity_lua"])})')
        lines.append(f'decl("damage", {lua_string(helper["damage_lua"])})')
        lines.append(f'uses({lua_string(helper["damage"])})')
        lines.append(f'uses({lua_string(helper["behavior"])})')
        if helper["donor_slug"] != slug:
            ds = helper["donor_slug"]
            lines.append(f'uses("meshes/{ds}/")')
            lines.append(f'uses("animations/{ds}/")')
            lines.append(f'uses("decls/animweb/{ds}")')
            lines.append(f'uses("decls/aimovementgraph/{ds}")')
            lines.append(f'uses("decls/entitydamage/{ds}")')
            lines.append(f'uses("effects/{ds}_body")')
            if helper.get("donor_af"):
                lines.append(f'uses({lua_string(helper["donor_af"])})')
            if helper["archetype"] == "flight":
                lines.append(f'uses("decls/aicomponent_flight/{ds}")')
    lines.append(f'uses("meshes/{slug}/")')
    lines.append(f'uses("animations/{slug}/")')
    lines.append(f'uses("decls/animweb/{slug}")')
    lines.append(f'uses("decls/aibehavior/{slug}")')
    lines.append(f'uses("decls/aimovementgraph/{slug}")')
    lines.append(f'uses("decls/entitydamage/{slug}")')
    lines.append(f'uses("decls/snapaiencounter/{slug}")')
    lines.append(f'uses("decls/codex/{slug}")')
    lines.append(f'uses("effects/{slug}_body")')
    if plan.get("af"):
        lines.append(f'uses({lua_string(plan["af"])})')
    if archetype == "flight":
        lines.append(f'uses("decls/aicomponent_flight/{slug}")')
    for u in plan["used_refs"]:
        lines.append(f"uses({lua_string(u)})")
    lines.append('local d3 = require("doom3_enemy")')
    if helper:
        lines.append(
            f'd3.define({lua_string(helper["archetype"])}, {_lua_table(helper["spec"], 0)}):bind({lua_string(helper["entity_lua"])})'
        )
    lines.append(f'd3.define({lua_string(archetype)}, {_lua_table(plan["spec"], 0)}):bind("{slug}")')
    return "\n".join(lines) + "\n"


def _add_conductor_row(tree: Node, name: str, row: Node) -> None:
    array = tree.find("edit", name)
    items = S.items(array)
    if array is None or array.scalar("num") != str(len(items)):
        raise ValueError(f"Stock conductor has an invalid {name} list")
    row.key = f"item[{len(items)}]"
    array.children.append(row)
    array.set("num", str(len(items) + 1))


def _actor_motions(mount, model):
    """Read every binding. The two Guardians play alternating leg takes.

    Their frame commands are local to each take. Commands on a single
    comma-list declaration already address that declaration's timeline.
    """
    anims = dict(model.anims)
    raw, motions = {}, {}
    for anim in anims.values():
        for path in anim.path.split(","):
            if path not in raw:
                raw[path] = mount.motion(path)
        if anim.path not in motions:
            parts = [raw[path] for path in anim.path.split(",")]
            motions[anim.path] = parts[0] if len(parts) == 1 else actor_rig.concatenate(parts)
    for role in ("walk", "run"):
        left, right = (anims.get(role + side) for side in ("_left", "_right"))
        if role in anims or not left or not right:
            continue
        path = left.path + "," + right.path
        offset = len(motions[left.path].positions) - 1
        motions[path] = actor_rig.concatenate([motions[left.path], motions[right.path]])
        commands = left.commands + tuple((f + offset, op, arg) for f, op, arg in right.commands)
        anims[role] = read.Animation(path, commands)
    return replace(model, anims=anims), motions


def build(adapter, target, destination: Path) -> str:
    destination = paths.output_path(destination)
    packages = members(target)
    slugs = [pkg.target["slug"] for pkg in packages]
    if len(set(slugs)) != len(slugs) or any(not re.fullmatch(r"[a-z][a-z0-9_]*", s) for s in slugs):
        raise ValueError("Choose a distinct lowercase slug for each DOOM 3 enemy package.")

    stock_index = StockIndex(resolve_local_path("DOOM_INSTALL"))
    st = S.StockText(stock_index)
    all_stock_demons = S.read(stock_index)
    placeable_hosts = {k: d for k, d in all_stock_demons.items() if d.placeable_row}
    burn_items = burnaway.stock(stock_index).body_items()

    with ExitStack() as stack, cachefs.build_directory(
        destination, "mod.json", sidecars=(".emit.json",)
    ) as folder:
        folder.mkdir(exist_ok=True, parents=True)
        old = modjson.read_existing(destination)
        salt = modjson.folder_salt(old) or getattr(target, "salt", None) or modjson.new_salt(modjson.store_salts())

        groups = {}
        for pkg in packages:
            groups.setdefault(pkg.source.get("campaign", "base"), []).append(pkg)
        mounts, catalogs, qual, shaders, screens = {}, {}, {}, {}, {}
        for campaign, group in groups.items():
            mount = stack.enter_context(expansions.mount_for(adapter.locate(), campaign))
            cat = enemies.Catalog(mount)
            result = enemies.qualify(mount, stock_index, catalog=cat, packages=group)
            if result["issues"]:
                raise ValueError("DOOM 3 enemy qualification failed: " + "; ".join(result["issues"]))
            mounts[campaign], catalogs[campaign] = mount, cat
            qual.update(result["members"])
            shaders[campaign], screens[campaign] = set(), {}

        all_sounds: set[str] = set()
        actor_sources = {}
        for pkg in packages:
            slug = pkg.target["slug"]
            campaign = pkg.source.get("campaign", "base")
            cat = catalogs[campaign]
            all_shaders = shaders[campaign]
            def_name = pkg.source["entity"].lower()
            fields = cat.defs[def_name]
            mdef = cat.model(fields["model"])
            b_skin_name = read.key(fields.get("skin_xray") or fields.get("skin") or mdef.skin).removesuffix(".skin")
            b_skin = cat.skins.get(b_skin_name, {})
            b_vis = enemies.visible(cat.rig(mdef).materials, b_skin)
            if fields.get("gui") and "textures/common/entitygui" in b_vis:
                screens[campaign]["textures/common/entitygui"] = fields["gui"]
            all_shaders.update(b_vis)

            cdef, c_skin, socket, controls = None, {}, None, {}
            if ref := fields.get("def_head"):
                socket = fields.get("head_joint") or fields.get("joint_head")
                rl = ref.lower()
                cdef = cat.model(rl if rl in cat.models else cat.defs[rl]["model"])
                c_skin_name = read.key(fields.get("skin_head_xray") or cdef.skin).removesuffix(".skin")
                c_skin = cat.skins.get(c_skin_name, {})
                all_shaders.update(enemies.visible(cat.rig(cdef).materials, c_skin))
                body_j = cat.rig(mdef).names
                child_j = cat.rig(cdef).names
                controls = {
                    k.split()[1]: dst
                    for k, dst in fields.items()
                    if k.startswith("copy_joint ") and k.split()[1] in body_j and dst.lower() in child_j
                }

            for k, v in fields.items():
                if k.startswith("snd_") and v:
                    all_sounds.add(v.lower())
                if (k.startswith("def_projectile") or k in ("def_guided", "def_asteroid")) and v:
                    for pk, pv in cat.defs.get(v.lower(), {}).items():
                        if pk.startswith("snd_") and pv:
                            all_sounds.add(pv.lower())
            for anim in mdef.anims.values():
                for _, op, arg in anim.commands:
                    if op.startswith("sound") and arg:
                        al = arg.lower()
                        all_sounds.add(fields.get(al, al).lower() if al.startswith("snd_") else al)
            actor_sources[slug] = (pkg, def_name, fields, mdef, b_skin, b_vis, cdef, c_skin, socket, controls)

        bindings, mat_report = {}, {}
        for campaign, mount in mounts.items():
            prefix = "" if campaign == "base" else campaign + "_"
            refs, rows = material.write_materials(mount, shaders[campaign], folder, salt, world=True,
                                                  prefix=prefix, screens=screens[campaign])
            bindings[campaign] = refs, rows
            mat_report.update({prefix + k: v for k, v in rows.items()})
        # The expansion sound mount includes the original PC bank sources.
        mount = mounts.get("d3xp") or mounts.get("base") or mounts["d3le"]
        raw_sound_refs, sound_report = sound.write_sounds(mount, all_sounds, folder, salt, bank_stem="enemy")
        sound_refs = {k.lower(): v for k, v in raw_sound_refs.items()}
        unresolved_sounds = [r for r in sound_report["residuals"] if not r.endswith("has no playable samples.")]
        if unresolved_sounds:
            raise ValueError("Unresolved DOOM 3 enemy sounds: " + " ".join(unresolved_sounds))

        lib_dir = folder / "scripts/lib"
        lib_dir.mkdir(parents=True, exist_ok=True)
        (lib_dir / "doom3_enemy.lua").write_bytes(
            Path(__file__).with_name("enemy.lua").read_bytes().replace(b"\r\n", b"\n")
        )

        conductor = st.tree(S.CONDUCTOR).copy()
        toybox_tiles: dict[str, dict] = {}
        strings: dict[str, str] = {}
        cooked_actors: dict[str, dict] = {}
        pending_entries: list[tuple[str, str, dict, dict, dict]] = []

        for idx_pkg, pkg in enumerate(packages):
            slug = pkg.target["slug"]
            slot = int(pkg.target.get("slot", idx_pkg))
            archetype = pkg.source["archetype"]
            print(f"Cooking {pkg.name} ({idx_pkg + 1}/{len(packages)})", flush=True)
            _, def_name, fields, mdef, b_skin, b_vis, cdef, c_skin, socket, controls = actor_sources[slug]
            qrow = qual[slug]
            campaign = pkg.source.get("campaign", "base")
            mount, cat = mounts[campaign], catalogs[campaign]
            mat_refs, actor_materials = bindings[campaign]
            motion_kind = "flight" if pkg.source.get("flight") else archetype
            engine_materials: dict[str, str | None] = {
                "textures/common/nodraw": None,
                "textures/common/shadow": None,
            }
            for sh_name, author_mat in mat_refs.items():
                if sh_name in mat_refs.conditional:
                    engine_materials[sh_name] = None
                    engine_materials[sh_name.lower()] = None
                else:
                    eng = authoring.engine_name(salt, author_mat)
                    engine_materials[sh_name] = eng
                    engine_materials[sh_name.lower()] = eng
            if cdef:
                b_vis = b_vis + enemies.visible(cat.rig(cdef).materials, c_skin)
            if "death_ew" in mdef.anims and "death" not in mdef.anims:
                mdef = replace(mdef, anims={**mdef.anims, "death": mdef.anims["death_ew"]})
            if "berzerk_death" in mdef.anims:
                mdef = replace(mdef, anims={**mdef.anims, "death": mdef.anims["berzerk_death"]})
            extra_death = f"models/md5/monsters/{slug}/death.md5anim"
            if "death" not in mdef.anims and extra_death in mount.members:
                mdef = replace(mdef, anims={**mdef.anims, "death": read.Animation(extra_death, ())})

            body_mesh = _apply_skin(cat.mesh(mdef), b_skin)
            child_mesh = _apply_skin(mount.mesh(cdef.mesh), c_skin) if cdef else None

            # Choose primary idle clip
            idle_key = next((k for k in ("idle", "idle1", "stand", "fly") if k in mdef.anims), next(iter(mdef.anims)))
            mdef, raw_motions = _actor_motions(mount, mdef)
            idle_path = mdef.anims[idle_key].path

            if child_mesh is not None:
                welded_mesh, idle_motion = actor_rig.attach(
                    body_mesh, raw_motions[idle_path],
                    child_mesh, socket, prefix="head_", controls=controls, entity_space=True,
                )
                motions_by_path = {}
                for p0, rmot in raw_motions.items():
                    _, wmot = actor_rig.attach(
                        body_mesh, rmot, child_mesh, socket, prefix="head_", controls=controls,
                        required=welded_mesh.joints, entity_space=True,
                    )
                    motions_by_path[p0] = wmot
            else:
                welded_mesh = body_mesh
                motions_by_path = raw_motions
                idle_motion = motions_by_path[idle_path]

            # Grounding offset: lift ceiling mounts or centered meshes (z_min < -6u) onto z=0 so mesh matches CLIPMODEL_BOX
            lo_clip, hi_clip = [list(pt) for pt in qrow["bounds"]]
            eff_offset = list(mdef.offset)
            probe_draws, _, _ = _posed_draws(welded_mesh, idle_motion, tuple(eff_offset), engine_materials)
            posed_pts_in = np.concatenate([d.positions for d in probe_draws if engine_materials.get(d.material)])
            if (lo_clip[2] < 0.0 and hi_clip[2] <= 0.0) or (float(posed_pts_in[:, 2].min()) * md5.SCALE < -6.0):
                lift_in = -float(posed_pts_in[:, 2].min())
                eff_offset[2] += lift_in
                lo_clip[2] = 0.0
                hi_clip[2] = max(hi_clip[2], 28.0, float((posed_pts_in[:, 2].max() + lift_in) * md5.SCALE))

            # Normalize joint 0 (origin) to identity Z-up rotation while preserving root travel
            welded_mesh, motions_by_path = actor_rig.upright(
                welded_mesh, motions_by_path, offset=tuple(eff_offset)
            )
            if pkg.source.get("arena_flight"):
                welded_mesh, motions_by_path = actor_rig.arena_flight(welded_mesh, motions_by_path)
                lo_clip, hi_clip = (-56, -56, 0), (56, 56, 160)
            canon_joints = [_canon_actor_joint(j) for j in welded_mesh.joints]
            welded_mesh = replace(welded_mesh, joints=canon_joints)
            motions_by_path = {k: replace(m, joints=canon_joints) for k, m in motions_by_path.items()}
            welded_mesh, motions_by_path = actor_rig.pad_r1_joints(welded_mesh, motions_by_path)
            idle_motion = motions_by_path[idle_path]
            idle_draws, idle_rot, idle_trans = _posed_draws(welded_mesh, idle_motion, (0.0, 0.0, 0.0), engine_materials)

            joint_world_z = {
                jname: float(idle_trans[j_idx, 2] * md5.SCALE)
                for j_idx, jname in enumerate(welded_mesh.joints)
            }
            clip_size = tuple(max(16.0, round(b - a, 2)) for a, b in zip(lo_clip, hi_clip))
            tags = _resolve_tags(welded_mesh.joints, joint_world_z, mdef.anims, clip_size[0])
            jg_body, entity_damage_tree, skl_weights = _build_hit_and_weight_groups(
                welded_mesh, idle_draws, idle_rot, idle_trans, engine_materials, tags["head"], tags["chest"],
                _head_scale(fields),
            )
            entity_damage_rel = f"decls/entitydamage/{slug}"
            _put_decl(folder, entity_damage_rel + ".decl", entity_damage_tree)

            skl_rel = f"meshes/{slug}/body.md6skl"
            skl_engine = authoring.engine_name(salt, skl_rel)
            cooked_md6 = md5.cook(
                welded_mesh, skl_engine, engine_materials, view=True, offset=(0.0, 0.0, 0.0), joint_groups=skl_weights
            )

            view.write(folder, f"meshes/{slug}/body.bmd6model", cooked_md6.mesh)
            view.write(folder, f"meshes/{slug}/body.bmd6skl", cooked_md6.skeleton)
            preview_bmodel = _static_preview_bmodel(idle_draws, engine_materials)
            view.write(folder, f"meshes/{slug}/preview.bmodel", preview_bmodel)

            portrait_img = _render_portrait(mount, actor_materials, idle_draws)
            portrait_stem = f"portrait_{slug}"
            preview.write_portrait(folder, portrait_img, portrait_stem)

            # Cook unique animation clips and bind frame sound events
            cooked_clips_by_path = {}
            anim_clips_by_name: dict[str, tuple[str, int]] = {}
            clip_fps: dict[str, int] = {}
            event_blocks: list[str] = []
            aliases: list[tuple[str, str]] = []

            for aname, anim in sorted(mdef.anims.items()):
                key = (anim.path, tuple(anim.sounds()))
                if key not in cooked_clips_by_path:
                    stem = aname if "," in anim.path else Path(anim.path).stem.lower()
                    safe_stem = re.sub(r"[^a-z0-9_]+", "_", stem).strip("_") or aname
                    clip_rel = f"animations/{slug}/{safe_stem}"
                    if (folder / (clip_rel + ".bmd6anim")).exists():
                        safe_stem = f"{safe_stem}_{len(cooked_clips_by_path)}"
                        clip_rel = f"animations/{slug}/{safe_stem}"
                    raw_bytes, num_frames, fps = actor_rig.clip(
                        welded_mesh, motions_by_path[anim.path], skl_engine, offset=(0.0, 0.0, 0.0)
                    )
                    view.write(folder, clip_rel + ".bmd6anim", raw_bytes)
                    clip_ref = clip_rel + ".md6anim"
                    cooked_clips_by_path[key] = (clip_ref, num_frames, fps)

                    # Frame sound events on this clip
                    final_f = max(0, num_frames - 2)
                    ev_rows = []
                    for src_f, op, arg in anim.commands:
                        if not op.startswith("sound") or not arg:
                            continue
                        al = arg.lower()
                        s_key = fields.get(al, al).lower() if al.startswith("snd_") else al
                        s_ref = sound_refs.get(s_key)
                        if s_ref:
                            ev_kind = "ae_soundVoice" if "voice" in op else "ae_sound"
                            ev_rows.append((min(max(0, src_f - 1), final_f), ev_kind, s_ref))
                    ev_rows.sort(key=lambda r: r[0])
                    if ev_rows:
                        event_blocks.append(view.event_block(clip_ref, ev_rows))

                clip_ref, num_frames, fps = cooked_clips_by_path[key]
                anim_clips_by_name[aname] = (clip_ref, num_frames)
                clip_fps[aname] = fps
                aliases.append((aname, clip_ref))

            def pick_role(*names: str) -> tuple[str, int]:
                for n in names:
                    if n in anim_clips_by_name and anim_clips_by_name[n][1] >= 2:
                        return anim_clips_by_name[n]
                return anim_clips_by_name[idle_key]

            role_clips = {
                "idle": pick_role("idle", "idle1", "stand", "fly"),
                "walk": pick_role("walk", "walk1", "move_forward", "fly", "idle", "stand"),
                "run": pick_role("run", "run1", "move_forward", "fly", "walk", "walk1", "idle"),
                "pain": pick_role("pain", "pain1", "pain_chest", "pain_chest1", "pain_head", "pain_head1", "idle"),
                "sight": pick_role("sight", "sight1", "idle", "stand"),
                "death": pick_role("death", "pain", "pain1", "idle"),
                "spawn": pick_role("teleport", "sight", "sight1", "idle"),
            }
            aliases.append(("idle/idle", role_clips["idle"][0]))

            md6_text = _md6_decl(f"meshes/{slug}/body.md6mesh", jg_body, "".join(event_blocks), aliases, tags["rows"])
            _put_text(folder, f"meshes/{slug}/body.md6.decl", md6_text)

            animweb_text = _build_animweb(f"meshes/{slug}/body.md6", motion_kind, role_clips, anim_clips_by_name)
            _put_text(folder, f"decls/animweb/{slug}.decl", animweb_text)
            _put_decl(folder, f"decls/aimovementgraph/{slug}.decl", _movement_graph(motion_kind))

            # Death burn-away fxDecl & teleport spawn FX
            fx_rel = f"effects/{slug}_body"
            fx_tree = Node("", children=[])
            fx_events = fx_tree.ensure("edit").ensure("editEvents")
            fx_events.set("num", str(len(burn_items)))
            for i_ev, item in enumerate(burn_items):
                c_item = item.copy()
                c_item.key = f"item[{i_ev}]"
                fx_events.children.append(c_item)
            _put_decl(folder, fx_rel + ".decl", fx_tree)

            spawn_fx_rel = f"entities/{slug}_spawn_fx"
            _put_decl(
                folder,
                spawn_fx_rel + ".decl",
                block("", kv("inherit", quote(TELEPORT_ENTITYDEF)), block("edit", kv("fxSizeScalar", fmt(teleport_size(clip_size[2]))))),
            )

            # Stand-in & SnapMap contract
            is_ranged = bool(qrow["projectiles"]) or ("damage_vagaryobject" in qrow["damage"]) or ("incinerate_attack" in mdef.anims)
            facts = C.Facts(archetype == "boss", motion_kind == "flight", is_ranged, qrow["target_health"])
            donor = C.choose_standin(facts, placeable_hosts)
            stock_actor = st.merged("entitydef/" + donor.entitydef)

            aas_val = None
            if motion_kind not in ("flight", "stationary"):
                aas_val = quote(traversal.profile(stock_index, clip_size, None).aas)
            toybox_box = tuple(math.ceil(x) for x in clip_size)
            if motion_kind != "flight":
                toybox_box = C.cap_toybox_size(toybox_box)

            demon = C.Demon(
                entitydef=f"entities/{slug}",
                placeable=f"entities/{slug}_encounter",
                encounter=f"decls/snapaiencounter/{slug}",
                name_tag=f"#str_{slug}_name",
                desc_tag=f"#str_{slug}_desc",
                editor_model=f"meshes/{slug}/body.md6",
                editor_web=f"decls/animweb/{slug}",
                fx=fx_rel,
                size=toybox_box,
                nav=C.nav_of(aas_val, motion_kind == "flight" or not aas_val),
                defend=is_ranged,
                standin=donor,
                number=C.number_for(slot),
                boss=(archetype == "boss"),
                codex=f"decls/codex/{slug}",
            )

            edit = block("edit")
            C.apply_deltas(edit, C.entity_deltas(demon, st, all_stock_demons))
            edit.set("npcName", quote(demon.name_tag))
            edit.set("fxDecl", quote(fx_rel))
            edit.ensure("renderModelInfo").set("model", quote(demon.editor_model))

            # Clip model
            cinfo = edit.ensure("clipModelInfo")
            cinfo.set("type", '"CLIPMODEL_BOX"')
            csize = cinfo.ensure("size")
            for axis, val in zip("xyz", clip_size, strict=True):
                csize.set(axis, fmt(val))

            # Health
            hp_comp = edit.ensure("aiHealth").ensure("components").ensure("components[0]")
            hp_comp.set("max", fmt(qrow["target_health"]))
            hp_comp.set("starting", fmt(qrow["target_health"]))

            # Aim points, hit joints, radiusDamageJoints
            rad_joints = []
            for jcand in (tags["chest"], tags["head"], tags["muzzle"]):
                if jcand not in rad_joints:
                    rad_joints.append(jcand)
            rad_node = edit.ensure("actorEditable").ensure("radiusDamageJoints")
            rad_node.set("num", str(len(rad_joints)))
            for r_i, r_j in enumerate(rad_joints):
                rad_node.set(f"item[{r_i}]", quote(r_j))
            edit.ensure("actorEditable").ensure("entityDamageComponent").set("entityDamage", quote(entity_damage_rel))
            inj_node = edit.ensure("actorEditable").ensure("injuredStates")
            inj_node.children = [
                kv("num", "1"),
                block(
                    "item[0]",
                    kv("name", '"not_injured"'),
                    block(
                        "damageGroupMaxGoreLevels",
                        kv("num", "1"),
                        block(
                            "item[0]",
                            kv("damageGroupName", '"chest"'),
                            kv("maxGoreLevel", '"GORELEVEL_LIGHT_DAMAGE"'),
                        ),
                    ),
                    kv("allowIK", "true"),
                    kv("canUseAllTraversalsWhileInjured", "true"),
                    kv("canUseDownTraversalsWhileInjured", "true"),
                ),
            ]

            af_src = af.resolve_af_path(mount, def_name, fields)
            af_rel: str | None = None
            af_report: dict | None = None
            if af_src is not None:
                af_text, af_report = af.convert_af(
                    mount.text(af_src),
                    welded_mesh,
                    offset=tuple(eff_offset),
                    model_ref=demon.editor_model,
                )
                af_rel = f"decls/articulatedfigure/{slug}"
                _put_text(folder, af_rel + ".decl", af_text)
                edit.ensure("afProperties").set("articulatedFigure", quote(af_rel))
            else:
                edit.ensure("afProperties").set("articulatedFigure", "NULL")

            constants = edit.ensure("aiConstants")
            constants.set("defaultHitJoint", quote(tags["chest"]))
            eye_z = max(16.0, min(round(joint_world_z.get(tags["eye"], clip_size[2] * 0.8), 2), max(16.0, clip_size[2] - 4.0)))
            perc = edit.ensure("actorConstants").ensure("perception")
            perc.ensure("eyeOffset").set("z", fmt(eye_z))
            perc.ensure("crouchedEyeOffset").set("z", fmt(round(max(12.0, eye_z * 0.65), 2)))
            aim_node = edit.ensure("actorConstants").ensure("aimPointJoints")
            aim_items = [("AIMPOINT_CENTER", tags["chest"]), ("AIMPOINT_TORSO", tags["chest"]), ("AIMPOINT_HEAD", tags["head"])]
            aim_node.children = [kv("num", str(len(aim_items)))]
            for a_i, (a_kind, a_joint) in enumerate(aim_items):
                aim_node.children.append(block(f"item[{a_i}]", kv("type", quote(a_kind)), kv("name", quote(a_joint))))

            if cs := stock_actor.scalar("edit", "aiConstants", "combat", "chainsawMSToOverheat"):
                constants.ensure("combat").set("chainsawMSToOverheat", cs)
            if aas_val:
                constants.ensure("movement").set("aasName", aas_val)
            elif motion_kind == "stationary":
                constants.ensure("movement").set("defaultMovementMode", '"AIMOVEMODE_STATIC"')
                edit.ensure("aiEditable").ensure("movement").set("attackPathBlockers", "false")
            constants.ensure("animation").ensure("animWebs").set("animWebs[0]", quote(demon.editor_web))

            # Native sounds on actor
            foot_key = fields.get("snd_footstep", "").lower()
            if foot_snd := sound_refs.get(foot_key):
                edit.ensure("actorConstants").ensure("actorSounds").set("sndFootsteps", quote(foot_snd))
            elif stock_foot := stock_actor.scalar("edit", "actorConstants", "actorSounds", "sndFootsteps"):
                if stock_foot != "NULL":
                    edit.ensure("actorConstants").ensure("actorSounds").set("sndFootsteps", stock_foot)
            amb_key = (fields.get("snd_ambient") or fields.get("snd_chatter") or "").lower()
            if amb_snd := sound_refs.get(amb_key):
                edit.ensure("aiEditable").ensure("ambient").set("sndAmbient", quote(amb_snd))

            has_boss_death_anim = (
                archetype == "boss"
                and "death" in anim_clips_by_name
                and anim_clips_by_name["death"][1] >= 10
            )
            beh_rel = f"decls/aibehavior/{slug}"
            editable = edit.ensure("aiEditable")
            editable.ensure("behaviors").set("decl", quote(beh_rel))
            death_ed = editable.ensure("death")
            if af_rel is not None and not has_boss_death_anim:
                death_ed.set("useDeathAnims", "false")
                death_ed.set("enableRagdollOnDeath", "true")
                death_ed.set("removeTime", "4500")
                death_mode = "ragdoll"
            elif has_boss_death_anim:
                death_ed.set("useDeathAnims", "true")
                death_ed.set("enableRagdollOnDeath", "false")
                d_ms = int(math.ceil(anim_clips_by_name["death"][1] / max(1, clip_fps["death"]) * 1000)) + 1200
                death_ed.set("removeTime", str(max(5200, d_ms)))
                death_mode = "death_anim"
            else:
                death_ed.set("enableRagdollOnDeath", "false")
                death_ed.set("useDeathAnims", "false")
                death_ed.set("explosionDecl", '"zion/ai/lostsoul/killed"')
                death_ed.set("removeTime", "4000")
                death_mode = "burst"
            death_ed.set("canBecomeInjured", "false")
            editable.ensure("spawnSettings").set("spawnFXEntityDef", quote(spawn_fx_rel))
            editable.ensure("spawnSettings").set("entranceAnimPath", quote(f"decls/animweb/{slug}/spawn/teleport_entrance"))

            entity_tree = block("", kv("inherit", '"ai/default"'), kv("class", '"idAI2"'), edit)

            # Flight component for flyers
            if motion_kind == "flight":
                fl_rel = f"decls/aicomponent_flight/{slug}"
                fl_donor = "aicomponent/flight/cacodemon_coop" if is_ranged else "aicomponent/flight/lostsoul"
                fl_edit = block(
                    "edit",
                    kv("deathFallingLoop", quote(f"decls/animweb/{slug}/death/falling_loop")),
                    kv("deathGroundHit", quote(f"decls/animweb/{slug}/death/ground_hit")),
                    block("delayToHideAfterDeath", kv("value", "-1")),
                    block("maxDroppingTime", kv("value", "5.5")),
                )
                _put_decl(folder, fl_rel + ".decl", block("", kv("inherit", quote(fl_donor)), fl_edit))
                flight.bind(entity_tree, fl_rel)

            behavior = block(
                "",
                kv("inherit", '"behaviors/zion/default"'),
                block(
                    "edit",
                    kv("monsterType", quote(finishers.FUEL_CLASSES[pkg.target.get("chainsaw_fuel", 1)])),
                    block("movementBehaviors", kv("movementGraph", quote(f"decls/aimovementgraph/{slug}"))),
                    block("traversalBehaviors", kv("traversalMonsterType", quote(traversal.NONE))),
                ),
            )
            S.bind_scripted_combat(entity_tree.get("edit"), entity_tree.get("edit"), behavior.get("edit"))
            finishers.stagger(st, folder, slug, behavior.get("edit"))
            reaction = next((clip for name, (clip, frames) in anim_clips_by_name.items()
                             if "pain" in name and frames > 2), role_clips["death"][0])
            sync_refs = finishers.install(st, folder, slug, edit, reaction, skl_engine, death_mode == "ragdoll")
            _put_decl(folder, beh_rel + ".decl", behavior)
            _put_decl(folder, f"entities/{slug}.decl", entity_tree)

            # SnapMap placeable, single encounter, codex, conductor rows, and Toybox template
            _put_decl(folder, f"entities/{slug}_encounter.decl", C.placeable(demon))
            _put_decl(folder, f"decls/snapaiencounter/{slug}.decl", C.encounter(demon, st.merged("snapaiencounter/" + donor.encounter)))
            _put_decl(folder, f"decls/codex/{slug}.decl", C.codex(demon))
            _add_conductor_row(conductor, "aiTypeList", C.conductor_row(demon))
            if mods_row := C.mods_row(demon):
                _add_conductor_row(conductor, "globalAIMods", mods_row)

            tile_tree = C.toybox_row(demon, all_stock_demons, f"materials/{portrait_stem}")
            # Fit flyer / offset posed geometry inside editor selection bounds
            vis_posed_u = np.concatenate([d.positions for d in idle_draws if engine_materials.get(d.material)]) * md5.SCALE
            if motion_kind == "flight":
                sel_size, sel_off = selection_box(np.floor(vis_posed_u.min(axis=0)), np.ceil(vis_posed_u.max(axis=0)))
                rinfo = tile_tree.find("edit", "renderInfo")
                for field_name, vec_vals in (("size", sel_size), ("offset", sel_off)):
                    vnode = rinfo.ensure(field_name)
                    for axis, val in zip("xyz", vec_vals, strict=True):
                        vnode.set(axis, fmt(val))

            donor_tile = st.merged("snapeditorentitydef/" + donor.row)
            if donor_tile.find("edit", "renderInfo", "renderModelAttachments") is not None:
                tile_tree.find("edit", "renderInfo").ensure("renderModelAttachments").set("num", "0")
                tile_tree.find("edit", "fxInfo").set("startCondition", '"FX_NONE"')

            ev_info = tile_tree.find("edit", "eventInfo")
            sight_snd = sound_refs.get((fields.get("snd_sight") or fields.get("snd_sight1") or "").lower())
            place_snd = sound_refs.get((fields.get("snd_chatter_combat") or fields.get("snd_chatter") or "").lower()) or sight_snd
            if sight_snd:
                ev_info.ensure("selectedEvent").set("sound", quote(sight_snd))
            if place_snd:
                ev_info.ensure("placedEvent").set("sound", quote(place_snd))

            template_rel = f"editor/templates/{slug}.decl"
            _put_decl(folder, template_rel, tile_tree)
            tab = unquote(st.merged("snapeditorentitydef/" + donor.row).scalar("edit", "categoryNameTag"))
            toybox_tiles[slug] = {
                "entity": demon.placeable,
                "template": template_rel,
                "tab": tab,
            }
            strings[f"{slug}_name"] = pkg.name
            strings[f"{slug}_desc"] = pkg.description

            cooked_actors[slug] = {
                "sync_refs": sync_refs,
                "pkg": pkg,
                "archetype": archetype,
                "fields": fields,
                "mdef": mdef,
                "visible_shaders": b_vis,
                "anim_clips": anim_clips_by_name,
                "clip_fps": clip_fps,
                "qrow": qrow,
                "entity_tree": entity_tree,
                "target_health": qrow["target_health"],
                "tags": {k: v for k, v in tags.items() if k != "rows"},
                "joints": len(welded_mesh.joints),
                "clips": len(cooked_clips_by_path),
                "standin": donor.entitydef,
                "number": demon.number,
                "aas": unquote(aas_val) if aas_val else None,
                "af": af_rel,
                "af_report": af_report,
                "death_mode": death_mode,
            }
            pending_entries.append((slug, archetype, fields, mdef, qrow))

        # Second pass: emit summon helpers + combat plans + entry Lua scripts
        member_reports = {}
        for slug, archetype, fields, mdef, qrow in pending_entries:
            info = cooked_actors[slug]
            pkg = info["pkg"]
            cat = catalogs[pkg.source.get("campaign", "base")]
            player_hp = float(cat.defs["player_base"]["health"])
            helper = None
            if "resurrection" in info["anim_clips"]:
                donor_slug = "imp" if "imp" in cooked_actors else slug
                helper = _emit_helper_actor(folder, slug, donor_slug, cooked_actors[donor_slug], stock_index)
            elif pkg.source.get("summon"):
                donor_slug = pkg.source["summon"]
                donor_info = cooked_actors[donor_slug]
                helper = _emit_helper_actor(folder, slug, donor_slug, donor_info, stock_index)
                # Keep the helper private while using the donor's own charge
                # clips, movement and timing. Damage belongs to this entry.
                donor_spec = donor_info["combat"]
                helper["spec"] = dict(donor_spec, helper=True, attacks=[
                    dict(a, damage=helper["damage_lua"], amount=10)
                    for a in donor_spec["attacks"] if a["kind"] in ("melee", "dive")])
                helper["spec"].pop("client", None)
            elif "spawn_seeker" in info["anim_clips"] and not any(
                arg == "artillery_strike" for _, _, arg in mdef.anims["spawn_seeker"].commands
            ):
                donor_slug = "guardian_seeker" if "guardian_seeker" in cooked_actors else slug
                helper = _emit_helper_actor(folder, slug, donor_slug, cooked_actors[donor_slug], stock_index)

            plan = _build_combat_plan(
                folder,
                slug,
                archetype,
                fields,
                mdef,
                cat.defs,
                qrow["damage"],
                player_hp,
                sound_refs,
                info["anim_clips"],
                info["clip_fps"],
                info["visible_shaders"],
                qrow.get("fallback_damage", {}),
                helper["entity"] if helper else None,
                cat.mount.text(qrow["script"]), bool(pkg.source.get("campaign")),
            )
            plan["af"] = info["af"]
            plan["used_refs"].extend(info["sync_refs"])
            if plan["spec"].get("flame") or pkg.source.get("summon") or "flamewall_attack" in mdef.anims:
                plan["fire"] = True
                _put_decl(folder, f"entities/{slug}_fire.decl", block("",
                          kv("inherit", '"zion/ai/archvile/generic_burner"'),
                          block("edit", kv("fxSizeScalar", "0.22" if plan["spec"].get("flame") else "1"))))
            info["combat"] = plan["spec"]
            if info["death_mode"] == "death_anim":
                plan["spec"]["death_anim"] = "death/death"
            script_text = _entry_script(slug, "flight" if pkg.source.get("flight") else archetype, plan, helper)
            _put_text(folder, f"scripts/{slug}.lua", script_text)

            rec = {
                "source": pkg.source["entity"],
                "slug": slug,
                "slot": int(pkg.target.get("slot", 0)),
                "archetype": archetype,
                "campaign": pkg.source.get("campaign", "base"),
                "flight": archetype == "flight" or pkg.source.get("flight", False),
                "script": qrow["script"],
                "surfaces": info["visible_shaders"],
                "source_sounds": {name: sound_refs[name] for name in sorted({
                    fields.get(arg.lower(), arg.lower()).lower() if arg.lower().startswith("snd_") else arg.lower()
                    for anim in mdef.anims.values() for _, op, arg in anim.commands
                    if op.startswith("sound") and arg
                }) if name in sound_refs},
                "source_projectiles": [p["source"] for p in plan["projectiles"]],
                "skin": qrow["body"]["skin"],
                "actions": plan["spec"]["attacks"],
                "emitted_team": qrow["emitted_team"],
                "source_health": qrow["health"],
                "target_health": qrow["target_health"],
                "standin": info["standin"],
                "number": info["number"],
                "aas": info["aas"],
                "joints": info["joints"],
                "head_scale": _head_scale(fields) if archetype != "stationary" else None,
                "head_zone": fields.get("damage_zone head"),
                "head_welded": bool(qrow["head"]),
                "clips": info["clips"],
                "bindings": {name: dict(paths=anim.path.split(","), clip=info["anim_clips"][name][0],
                                         frames=info["anim_clips"][name][1], fps=info["clip_fps"][name],
                                         commands=anim.commands) for name, anim in mdef.anims.items()},
                "tags": info["tags"],
                "articulated_figure": info["af"],
                "death_mode": info["death_mode"],
                "sync": info["sync_refs"],
                "editor_preview_bmodel": f"meshes/{slug}/preview.bmodel",
                "portrait": f"materials/portrait_{slug}",
                "attacks": len(plan["spec"]["attacks"]),
                "projectiles": [p["projectile"] for p in plan["projectiles"]],
                "shield": plan["has_shield"],
                "death_damage": plan["death_damage"],
                "helper": helper["entity"] if helper else None,
            }
            if "hostile_definition" in qrow:
                rec["hostile_definition"] = qrow["hostile_definition"]
                rec["friendly_health"] = qrow["friendly_health"]
            if "fallback_damage" in qrow:
                rec["fallback_damage"] = qrow["fallback_damage"]
            member_reports[pkg.id] = rec

        _put_decl(folder, "native/" + C.CONDUCTOR_FILE, conductor)
        _write_json(folder / "editor/toybox.json", {"tiles": toybox_tiles})
        _write_json(folder / "editor/strings.json", strings)

        meta = {
            "name": target.name,
            "description": getattr(target, "description", None)
            or "DOOM 3, Resurrection of Evil and The Lost Mission enemies and bosses for DOOM 2016 SnapMap.",
            "requirements": {"cvars": {"g_useResourceBlackList": "0", "g_useImageBlackList": "0"}},
        }
        modjson.write_sources(folder, meta, salt)

        # Verify every non-editor file maps cleanly to an engine request path
        for f in sorted(folder.rglob("*")):
            rel = f.relative_to(folder)
            if f.is_file() and rel.as_posix() != "mod.json" and rel.parts[0] not in {"editor", "gameplay", "player", ".build"}:
                authoring.engine_request(salt, rel.as_posix())

        report = {
            "game": adapter.id,
            "kind": "enemy",
            "pack": target.id,
            "salt": salt,
            "packages": [p.id for p in packages],
            "members": member_reports,
            "materials": mat_report,
            "sound": sound_report,
            "campaign_archives": {key: expansions.identity(m) for key, m in mounts.items()},
            "files": manifest(folder),
        }
        _write_json(folder.with_name(folder.name + ".emit.json"), report)
    return salt
