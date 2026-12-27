"""Fit a whole source idle into the editor's single animated render slot."""

from dataclasses import replace
import struct

import numpy as np

from mounts.sdk.core.decl.decltext import fmt, unquote
from mounts.doom_dark_ages.darkages import animation, cloth_sim, pose_assets, render_parts, rig
from mounts.doom_dark_ages.darkages.read.skeleton import parse_skeleton
from mounts.sdk.doom2016.anim import anim_tracks, framesets
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob, decode_frame, dequant3, frame_scales
from mounts.sdk.doom2016.anim.anim_r1 import HDR_U16, MAX_PLAYBACK_JOINTS, parse_container, require_playback_joints, serialize_2016
from mounts.sdk.doom2016.anim.decltree import block, leaf, q
from mounts.sdk.doom2016.anim.editor import editor_animweb
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.snapmap.selection import box_extent, selection_box
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def _first_controls(skeleton, clip):
    rotation, scale, translation = [np.array(getattr(skeleton, k), dtype=float) for k in ("rotations", "scales", "translations")]
    first = clip.frame_sets[0]
    first_offsets = struct.unpack_from("<4H", first)
    for maps, data, offsets in ((clip.joint_maps[:4], clip.constants, clip.constant_offsets),
                                (clip.joint_maps[4:], first, first_offsets)):
        for i, (target, layout) in enumerate(zip((rotation, scale, translation), ("<3H", "<3f", "<3f"), strict=True)):
            for k, joint in enumerate(maps[i]):
                value = struct.unpack_from(layout, data, offsets[i] + k * struct.calcsize(layout))
                target[joint] = dequant3(*value)[0] if i == 0 else value
    return rotation, scale, translation


def _pose(skeleton, rotation, scale, translation):
    matrices = np.tile(np.eye(4), (len(rotation), 1, 1))
    for i, parent in enumerate(skeleton.parents):
        local = matrices[i]
        local[:3, :3] = quat_matrix(rotation[i]) * scale[i]
        local[:3, 3] = translation[i]
        if parent >= 0:
            matrices[i] = matrices[parent] @ local
    return matrices


def _skin(skeleton, rotation, scale, translation):
    matrices = _pose(skeleton, rotation, scale, translation)
    inverse = np.tile(np.eye(4), (len(rotation), 1, 1))
    inverse[:, :3] = np.asarray(skeleton.inverse_bind).reshape(-1, 3, 4)
    return (matrices @ inverse)[:, :3]


def first_skin(skeleton, clip):
    return _skin(skeleton, *_first_controls(skeleton, clip))


def _first_visible_bounds(part, motion):
    """Measure the indexed native mesh in its first editor pose."""
    return visible_bounds(part.skeleton, part.surfaces, motion)


def visible_bounds(skeleton, surfaces, motion, *, all_frames=False):
    """Use the target's quantized weights and indexed geometry, in 2016 units."""
    hierarchy = rig._hierarchy(skeleton)
    points, bones = [], []
    for draw in surfaces:
        joints, w1, packed = rig.target_influences(draw.joints, draw.weights, draw.positions, hierarchy)
        weights = np.column_stack((np.ones(len(joints)), w1 / 254., (packed >> 4) / 45., (packed & 15) / 60.))
        weights[:, 0] -= weights[:, 1:].sum(axis=1)
        used = np.unique(draw.indices)
        homogeneous = np.column_stack((draw.positions[used], np.ones(len(used))))
        points.append(homogeneous[:, None, :] * weights[used, :, None])
        bones.append(joints[used])
    vertices, joints = np.concatenate(points), np.concatenate(bones)
    rotation, scale, translation = _first_controls(skeleton, motion)
    blob = AnimBlob(motion.r1_blob(0, "<"), "<") if all_frames else None
    low, high = np.full(3, np.inf), np.full(3, -np.inf)
    for frame in range(motion.frames if all_frames else 1):
        if frame:
            rs, ts = decode_frame(blob, frame, "msb_stored", "contiguous")
            for j, value in rs.items():
                rotation[j] = value
            for j, value in ts.items():
                translation[j] = value
            if blob.maps["animS"]:
                for j, value in frame_scales(blob, frame).items():
                    scale[j] = value
        skin = _skin(skeleton, rotation, scale, translation)
        posed = np.einsum("nwc,nwdc->nd", vertices, skin[joints]) * UNITS_PER_METRE
        low, high = np.minimum(low, posed.min(axis=0)), np.maximum(high, posed.max(axis=0))
    return low, high


def _aim_bounds(skeleton, original, anchors):
    """Sample only the joint chains needed to click the source's moving face and torso."""
    joints = {name: i for i, name in enumerate(skeleton.joint_names)}
    needed = set()
    for joint, _ in anchors:
        j = joints[joint]
        while j >= 0 and j not in needed:
            needed.add(j)
            j = skeleton.parents[j]
    subset, local = render_parts.subset_skeleton(skeleton, sorted(needed))
    clip = original.project(local, {})
    blob = AnimBlob(clip.r1_blob(0, "<"), "<")
    rotation, scale, translation = _first_controls(subset, clip)
    indices = [local[joints[name]] for name, _ in anchors]
    offsets = np.array([(*position, 1) for _, position in anchors])
    low, high = np.full(3, np.inf), np.full(3, -np.inf)
    for frame in range(clip.frames):
        rs, ts = decode_frame(blob, frame, "msb_stored", "contiguous")
        for j, value in rs.items():
            rotation[j] = value
        for j, value in ts.items():
            translation[j] = value
        if blob.maps["animS"]:
            for j, value in frame_scales(blob, frame).items():
                scale[j] = value
        pose = _pose(subset, rotation, scale, translation)
        points = np.einsum("nij,nj->ni", pose[indices, :3], offsets) * UNITS_PER_METRE
        low, high = np.minimum(low, points.min(axis=0)), np.maximum(high, points.max(axis=0))
    return low, high


def _remap_source_motion(catalog, skeleton, motion, source):
    if catalog is None or skeleton is None or motion is None:
        return motion
    original = parse_skeleton(catalog.body(animation._asset(catalog, "skeleton", motion.skeleton)))
    count = len(original.parents)
    if (skeleton.joint_names[:count] == original.joint_names
            and skeleton.parents[:count] == original.parents and skeleton.inverse_bind[:count] == original.inverse_bind):
        return motion
    sk_index = {n: i for i, n in enumerate(skeleton.joint_names)}
    used_joints = set().union(*motion.joint_maps[:3], *motion.joint_maps[4:7])
    if not all(original.joint_names[j] in sk_index for j in used_joints):
        raise ValueError(f"Editor preview {source} uses an incompatible skeleton: {motion.skeleton}")
    mapping = {i: sk_index[n] for i, n in enumerate(original.joint_names) if n in sk_index}
    return motion.project(mapping, {})


def flying_placement(catalog, model, skeleton, source, part, motion, actor):
    """Center the flying preview and make its body selectable through the idle."""
    from mounts.doom_dark_ages.darkages import effects, gibs, ragdoll_body

    clip = actor.get("clipModelInfo")
    size = [float(clip.scalar("size", a)) * UNITS_PER_METRE for a in "xyz"]
    offset = [float(clip.scalar("offset", a, default="0")) * UNITS_PER_METRE for a in "xyz"]
    lo, hi = np.array(box_extent(size, offset))
    original, _ = animation._source_motion(catalog, source, None, None, None)
    original = _remap_source_motion(catalog, skeleton, original, source)
    tags = effects.tags(model)
    anchor_names = {"aimassist_body", "aimassist_head", "target_body", "target_head", "eyereferenceleft", "eyereferenceright"}
    anchors = {key: (tag[0], tag[1]) for key, tag in tags.items() if key.casefold() in anchor_names}
    default_hit = unquote(actor.scalar("aiConstants", "defaultHitJoint"))
    if default_hit:
        anchors["default hit joint"] = (default_hit, (0, 0, 0))
    if ragdoll := gibs.read_ragdoll(catalog, model):
        skin = first_skin(skeleton, original)
        bones = {name.casefold(): i for i, name in enumerate(skeleton.joint_names)}
        physical, _ = gibs._physical_frames(ragdoll, skeleton, bones)
        centres, masses = [], []
        for (joint, parent, shape), frame in zip(ragdoll.bodies, physical, strict=True):
            mass, centre = ragdoll_body.mass_properties(shape, frame)
            centres.append(skin[bones[joint]] @ (*centre, 1))
            masses.append(mass)
            if parent == -1:
                anchors["ragdoll root"] = (skeleton.joint_names[bones[joint]], (0, 0, 0))
        pivot = np.average(centres, axis=0, weights=masses) * UNITS_PER_METRE
        receipt = {"basis": "first pose ragdoll mass centre", "ragdoll": ragdoll.resource,
                   "bodies": len(masses), "mass_kg": sum(masses)}
    else:
        visual_lo, visual_hi = _first_visible_bounds(part, motion)
        pivot = (visual_lo + visual_hi) / 2
        receipt = {"basis": "first pose geometry centre"}
    if anchors:
        aim_lo, aim_hi = _aim_bounds(skeleton, original, list(anchors.values()))
        lo, hi = np.minimum(lo, aim_lo), np.maximum(hi, aim_hi)
    size, offset = selection_box(np.floor(lo - pivot), np.ceil(hi - pivot))
    return {**receipt, "pivot": pivot.tolist(), "size": size, "offset": offset, "aim_points": sorted(anchors)}


def apply_placement(tile, placement):
    render = tile.find("edit", "renderInfo")
    for field in ("size", "offset"):
        vector = render.ensure(field)
        for axis, value in zip("xyz", placement[field], strict=True):
            vector.set(axis, fmt(value))
    return "( " + " ".join(fmt(-v) for v in placement["pivot"]) + " )"


def compact_idle(skeleton, motion, draws, attachment_joints=(), *, keep_joints=(), out_tol=None):
    skin = first_skin(skeleton, motion)
    moving = set().union(*motion.joint_maps[4:7])
    forced = set(attachment_joints) | set(keep_joints)
    parent_diff = np.array([
        0.0 if p < 0 else float(np.max(np.abs(skin[i] - skin[p])))
        for i, p in enumerate(skeleton.parents)
    ])
    tolerances = (1e-6,) if not keep_joints else (1e-6, 1e-3, 5e-3, 1e-2, 2e-2, 5e-2, 0.1)
    best_needed = None
    best_remap = None
    for tol in tolerances:
        drivers = []
        for joint, parent in enumerate(skeleton.parents):
            active = parent < 0 or joint in forced or (joint in moving and (tol <= 1e-6 or parent_diff[joint] > tol))
            drivers.append(joint if active else drivers[parent])
        # With no animated local transform in between, equal skin matrices stay equal for the whole clip.
        remap = np.where(np.max(np.abs(skin - skin[drivers]), axis=(1, 2)) <= tol, drivers, np.arange(len(drivers)))
        needed = set()
        for joint in forced:
            while joint >= 0 and joint not in needed:
                needed.add(joint)
                joint = skeleton.parents[joint]
        for draw in draws:
            for j in np.unique(remap[draw.joints[draw.weights > 0]]):
                while j >= 0 and j not in needed:
                    needed.add(j)
                    j = skeleton.parents[j]
        best_needed, best_remap = needed, remap
        if len(needed) <= MAX_PLAYBACK_JOINTS:
            break
    require_playback_joints(len(best_needed), "The Toybox model's source idle and attachments")
    part, local = render_parts.subset_skeleton(skeleton, sorted(best_needed))
    lookup = np.array([local.get(j, 0) for j in best_remap], dtype=np.uint16)
    projected = [replace(d, joints=lookup[np.where(d.weights > 0, d.joints, 0)]) for d in draws]
    if out_tol is not None:
        out_tol[:] = [tol]
    return render_parts.RenderPart(part, local, tuple(projected))


def _simulate_preview_cloth(catalog, model, skeleton, motion, draws):
    _, cloth, state = pose_assets._model_cloth(catalog, model)
    if cloth is None:
        return None
    try:
        jmap = pose_assets._cloth_joint_map(catalog, cloth, skeleton.joint_names, skeleton.parents, skeleton.inverse_bind)
        nets = cloth_sim.compile_networks(cloth, state)
    except ValueError:
        return None
    out_joints = {jmap[int(j)] for net in nets for j in net.output_joints if jmap[int(j)] is not None}
    mesh_used = {int(j) for d in draws for j in np.unique(d.joints[d.weights > 0])}
    visible_cloth = out_joints & mesh_used
    if not visible_cloth:
        return None
    driver_seeds = set(pose_assets.cloth_inputs(catalog, model, skeleton)) | {skeleton.parents[j] for j in visible_cloth if skeleton.parents[j] >= 0}
    needed = set()
    for j in driver_seeds:
        while j >= 0 and j not in needed:
            needed.add(j)
            j = skeleton.parents[j]
    sub, local = render_parts.subset_skeleton(skeleton, sorted(needed))
    clip = motion.project(local, {})
    blob = AnimBlob(clip.r1_blob(0, "<"), "<")
    r0, s0, t0 = _first_controls(sub, clip)
    poses = np.tile(np.eye(4), (clip.frames, len(skeleton.parents), 1, 1))
    inv_local = {v: k for k, v in local.items()}
    for f in range(clip.frames):
        rs, ts = decode_frame(blob, f, "msb_stored", "contiguous")
        rf, sf, tf = r0.copy(), s0.copy(), t0.copy()
        for j, v in rs.items():
            rf[j] = v
        for j, v in ts.items():
            tf[j] = v
        if blob.maps["animS"]:
            for j, v in frame_scales(blob, f).items():
                sf[j] = v
        sub_pose = _pose(sub, rf, sf, tf)
        for lj, gj in inv_local.items():
            poses[f, gj] = sub_pose[lj]
    sim_poses, _ = cloth_sim.simulate_idle(cloth, state, jmap, poses, 1.0 / clip.rate, warmup_cycles=2)
    return sim_poses, visible_cloth


def _rewindow(clip, max_span=8):
    container = parse_container(clip)
    anim = AnimBlob(container["blob"], ">")
    total = anim.h["numFrames"]
    if total <= 1:
        return clip
    tracks = framesets._tracks(anim)
    edges = []
    start = 0
    while start < total - 1:
        span = min(max_span, total - 1 - start)
        edges.append((start, span))
        start += span
    edges.append((total - 1, 1))
    blocks = [framesets._block(tracks, s, sp) for s, sp in edges]
    header = anim.h.copy()
    head = bytearray(anim.b[:header["frameSetTblOffset"]])
    head.extend(b"".join(bytes([i]) * sp for i, (_, sp) in enumerate(edges)))
    head.extend(bytes(-len(head) % 16))
    table = len(head)
    head.extend(bytes(2 * (len(blocks) + 1)))
    head.extend(bytes(-len(head) % 16))
    offsets = [len(head) // 16]
    for i, blk in enumerate(blocks):
        if i + 1 < len(blocks):
            first = struct.unpack_from(">4H", blocks[i + 1])
            struct.pack_into(">4H", blk, 24, *(len(blk) + p for p in first))
        offsets.append(offsets[-1] + len(blk) // 16)
    header.update(size=len(head), numFrameSets=len(blocks), frameSetOffsetTblOffset=table,
                  nextSize=struct.unpack_from(">H", blocks[0], 8)[0])
    struct.pack_into(">I13H", head, 8, offsets[-1] * 16, *(header[k] for k in HDR_U16))
    struct.pack_into(f">{len(offsets)}H", head, table, *offsets)
    return serialize_2016(container["ts_anim"], container["ts_skel"], container["skel"], container["tb"],
                          container["nb"], b"".join((head, *blocks)), container["trailing"])


def _bake_cloth_animation(base_bytes, skeleton, part, sim_poses, visible_cloth, *, model_scale=1.0):
    n = len(part.skeleton.parents)
    sampled = anim_tracks.sample(base_bytes)
    frames = len(sampled)
    rotations = {}
    translations = {}
    for j in range(n):
        if any(j in rs for rs, _ in sampled):
            rotations[j] = [rs[j] for rs, _ in sampled]
        if any(j in ts for _, ts in sampled):
            translations[j] = [ts[j] for _, ts in sampled]
    for gj in sorted(visible_cloth):
        if gj not in part.joint_map:
            continue
        lj = part.joint_map[gj]
        gp = skeleton.parents[gj]
        qs, ts = [], []
        for f in range(frames):
            parent_inv = np.linalg.inv(sim_poses[f, gp]) if gp >= 0 else np.eye(4)
            local_m = parent_inv @ sim_poses[f, gj]
            q = cloth_sim._mat_to_quat(local_m[:3, :3])
            if qs and float(np.dot(q, qs[-1])) < 0.0:
                q = -q
            qs.append(q.tolist())
            ts.append((local_m[:3, 3] * (UNITS_PER_METRE * model_scale)).tolist())
        rotations[lj] = qs
        translations[lj] = ts
    stripped = _rewindow(anim_tracks.retarget(base_bytes, {i: i for i in range(n)}, channels="SU"), max_span=8)
    rebuilt = anim_tracks.rebuild(stripped, rotations=rotations, translations=translations)
    return framesets.native_framesets(rebuilt)


def preferred_idle(model, catalog=None):
    table = model.find("edit", "aliasMap")
    aliases = {unquote(a.key): unquote(a.value) for a in table.children} if table else {}
    first = None
    for name in ("model_viewer/idle", "combat/idle", "combat/idle_01", "idle"):
        if source := aliases.get(name):
            if catalog is None or animation.motion_asset(catalog, source):
                return name, source
            if first is None:
                first = (name, source)
    if first is not None:
        return first
    raise ValueError("The source model declares no editor or idle animation")


def _idle(catalog, model, skeleton, draws, *, cloth_result=None):
    name, source = preferred_idle(model, catalog=catalog)
    asset = animation.motion_asset(catalog, source)
    if not asset:
        raise ValueError(f"Editor preview {name} references a missing animation: {source}")
    motion, _ = animation._source_motion(catalog, source, asset, None, None)
    motion = _remap_source_motion(catalog, skeleton, motion, source)
    if cloth_result is None:
        cloth_result = _simulate_preview_cloth(catalog, model, skeleton, motion, draws)
    keep = cloth_result[1] if cloth_result else ()
    tol_box = [1e-6]
    part = compact_idle(skeleton, motion, draws, keep_joints=keep, out_tol=tol_box)
    return name, source, part, part.project(motion), "animated source idle", cloth_result, tol_box[0]


def write(catalog, folder, salt, model, skeleton, surfaces, materials, tile, *, flying_actor=None, presentation=None, model_scale=1.0):
    from mounts.doom_dark_ages.darkages.sync_assets import _model_decl

    defaults = getattr(surfaces, "default_draws", {d.name for d in surfaces})
    draws = [draw for draw, _ in render_parts.material_groups([d for d in surfaces if d.name in defaults])]
    name, source, part, motion, mode, cloth_result, compaction_tol = _idle(catalog, model, skeleton, draws)
    model_name, web = "meshes/editor_preview.md6", "decls/animweb/editor_preview"
    clip = "animations/editor_preview.md6anim"
    skeleton_path = f"md6/mods/{salt}/editor_preview.md6skl"
    events, props, fx_receipt = block("events"), "", None
    if presentation:
        from mounts.sdk.core.decl.decltext import Node
        from mounts.doom_dark_ages.darkages import effects, preview_fx
        plan = preview_fx.resolve(catalog, folder, model, source, motion.frames, motion.rate, *presentation)
        sockets = {key: tag for key, tag in effects.tags(model).items() if key in plan.tags()}
        wanted = {tag[0] for tag in sockets.values()}
        if wanted - set(part.skeleton.joint_names):
            raw, _ = animation._source_motion(catalog, source, None, None, None)
            raw = _remap_source_motion(catalog, skeleton, raw, source)
            indices = [i for i, joint in enumerate(skeleton.joint_names) if joint in wanted]
            keep = cloth_result[1] if cloth_result else ()
            tol_box = [compaction_tol]
            part = compact_idle(skeleton, raw, draws, indices, keep_joints=keep, out_tol=tol_box)
            compaction_tol = tol_box[0]
            motion = part.project(raw)
        sockets = {key: tag for key, tag in sockets.items() if tag[0] in part.skeleton.joint_names}
        events, fx_receipt = plan.write(folder, tile, clip, set(sockets))
        if sockets:
            props = effects.md6_props(Node("", children=[]), extra_tags=sockets, model_scale=model_scale)
    try:
        geometry, bones = rig.build_skinned_model(part.surfaces, part.skeleton, materials, skeleton_path, scale=model_scale)
        animation_bytes = animation._cook_motion(motion, skeleton_path, rig.skeleton_crc(part.skeleton), model_scale=model_scale)
        if cloth_result is not None:
            sim_poses, visible_cloth = cloth_result
            animation_bytes = _bake_cloth_animation(animation_bytes, skeleton, part, sim_poses, visible_cloth, model_scale=model_scale)
    except ValueError as exc:
        raise ValueError(f"Cannot encode editor preview {source} with {len(part.skeleton.parents)} joints: {exc}") from exc
    for path, data in (("meshes/editor_preview.bmd6model", geometry), ("meshes/editor_preview.bmd6skl", bones),
                       ("animations/editor_preview.bmd6anim", animation_bytes)):
        (folder / path).write_bytes(data)
    idle = block("alias", children=[leaf("name", q("idle/idle")), block("flags", children=[leaf("forceLoad")]), leaf("anim", q(clip))])
    placement = flying_placement(catalog, model, skeleton, source, part, motion, flying_actor) if flying_actor else None
    init = f'mesh {q(model_name + "mesh")}'
    if placement:
        init += f"\n\t\toffset {apply_placement(tile, placement)}"
    model_text = _model_decl(init, events, block("aliases", children=[idle]), props=props)
    (folder / (model_name + ".decl")).write_text(model_text, encoding="utf-8")
    (folder / (web + ".decl")).write_text(editor_animweb(clip, model_name, resource_prefix=""), encoding="utf-8")
    tile.find("edit", "renderInfo").set("renderModelName", q(model_name))
    tile.find("edit", "eventInfo").set("animWebDecl", q(web))
    receipt = {"model": model_name, "mode": mode, "alias": name, "source": source,
               "joints": len(part.skeleton.parents), "frames": motion.frames,
               "triangles": sum(len(d.indices) // 3 for d in part.surfaces)}
    if cloth_result is not None:
        receipt["cloth_baked"] = True
        receipt["compaction_tol"] = compaction_tol
    if placement:
        receipt["placement"] = placement
    if fx_receipt:
        receipt["effects"] = fx_receipt
    return receipt
