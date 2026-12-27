"""Compare each served view animation to the mounted MD5 vertices in camera space.

Evaluate the original local points independently of the recovered bind pose.
For MD6, read the bytes the game gets, including its inverse binds, four-weight
quantization, draw-local joint window, and decoded R1 tracks.
"""
from pathlib import Path

import numpy as np

from mounts.doom3.doom3 import hands, material, md5, melee, models
from mounts.sdk.doom2016.anim.anim_tracks import sample
from mounts.sdk.doom2016.anim import decltree, limbs
from mounts.sdk.doom2016.model import rig2016, skeleton_edit
from mounts.sdk.doom2016.weapon import view
from mounts.sdk.doom2016.weapon.retarget import unit
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.model.md6_codec import parse_mesh

# In DOOM 2016 units. Allow the four-weight reduction and R1 quantization.
ERROR_LIMIT = 0.25


def _matrices(parents, rotations, translations):
    """Compose local transforms, with an independent matrix-only parent walk."""
    pose = np.zeros((len(parents), 4, 4))
    pose[:, 3, 3] = 1
    for i, parent in enumerate(parents):
        pose[i, :3, :3] = quat_matrix(rotations[i])
        pose[i, :3, 3] = translations[i]
        if parent >= 0:
            pose[i] = pose[parent] @ pose[i]
    return pose[:, :3]


def _points(source, mesh, inverse):
    source_ids, target_ids, source_points, target_points = [], [], [], []
    max_width = max(s.weights.shape[1] for s in source.surfaces)
    remap = np.frombuffer(mesh.joint_remap, "u1").astype(int)
    for draw in mesh.meshes:
        surface = source.surfaces[int(draw.name.decode().removeprefix("surface_"))]
        target = np.frombuffer(draw.indices, ">u2")
        if surface.indices.size != target.size:
            raise ValueError(f"Triangle count differs for {surface.material}")
        # The converter can split a vertex at a mirrored UV seam. Match by triangle corner.
        used, corner = np.unique(target, return_index=True)
        src = surface.indices.ravel()[corner]
        if not np.array_equal(src[np.searchsorted(used, target)], surface.indices.ravel()):
            raise ValueError(f"Triangle connectivity differs for {surface.material}")
        data = np.frombuffer(draw.verts, "u1").reshape(-1, 48)[used]
        floats = np.frombuffer(draw.verts, ">f4").reshape(-1, 12)[used]
        if not np.allclose(floats[:, 3:5], surface.uvs[src], atol=1e-6):
            raise ValueError(f"UVs or triangle order differ for {surface.material}")
        ids = remap[data[:, 28:32].astype(int) + draw.joint_offset]
        weights = np.column_stack((np.ones(len(ids)), (data[:, 27] & 127) / 254.,
                                   (data[:, 23] >> 4) / 45., (data[:, 23] & 15) / 60.))
        weights[:, 0] -= weights[:, 1:].sum(axis=1)
        xyz = np.column_stack((floats[:, :3], np.ones(len(ids))))
        local = np.einsum("nvij,nj->nvi", inverse[ids], xyz)
        points = np.zeros((len(ids), 4, 4))
        points[:, :, :3] = local
        points[:, :, 3] = 1
        target_points.append(points * weights[:, :, None])
        target_ids.append(ids)
        # Source rows have variable width. Preserve every source influence.
        width = surface.weights.shape[1]
        points = np.zeros((len(src), max_width, 4))
        points[:, :width, :3] = surface.offsets[src]
        points[:, :width, 3] = 1
        points[:, :width] *= surface.weights[src, :, None]
        source_points.append(points)
        source_ids.append(np.pad(surface.joints[src], ((0, 0), (0, max_width - width))))
    return tuple(np.concatenate(a) for a in (source_ids, source_points, target_ids, target_points))


def compare(mount, weapon, base, animations, states, screen=None, overlays=()):
    source = md5.read_mesh(mount.text(weapon.view.mesh))
    cutout_tails = []
    for s_idx, surf in enumerate(list(source.surfaces)):
        if surf.material in hands.ARM_MATERIALS:
            continue
        split = material.split_cutout_surface(mount, surf)
        if split is not None:
            opaque_tris, cutout_tris = split
            source.surfaces[s_idx] = md5.replace(surf, indices=opaque_tris)
            cutout_tails.append(md5.replace(surf, indices=cutout_tris))
    if screen is not None:
        # Every digit overlay must agree at every corner with the source GUI.
        source.surfaces.extend([source.surfaces[screen]] * 20)
    source.surfaces.extend(source.surfaces[i] for i in overlays)
    if cutout_tails:
        source.surfaces.extend(cutout_tails)
    mesh = parse_mesh((base / "view.bmd6model").read_bytes())
    skeleton = (base / "view.bmd6skl").read_bytes()
    inverse = np.frombuffer(b"".join(skeleton_edit._parse(skeleton)["inverse"]), ">f4").reshape(-1, 3, 4)
    parents = [p for _, p in skeleton_edit.joint_table(skeleton)]
    table = skeleton_edit.joint_table(skeleton)
    if (parents[:len(source.parents)] != source.parents or
            any(not name.startswith("skin_") or parent >= len(source.parents)
                for name, parent in table[len(source.parents):])):
        raise ValueError(f"Wrong joint parent in {base.name}")
    expected_draws = [f"surface_{i}" for i, s in enumerate(source.surfaces) if s.material not in hands.ARM_MATERIALS]
    if [d.name.decode() for d in mesh.meshes] != expected_draws:
        raise ValueError(f"Weapon surfaces differ from the mounted non-arm draws in {base.name}")
    if mesh.meshes:
        ids, points, cooked_ids, cooked_points = _points(source, mesh, inverse)
    else:
        points = []
    clips = {}
    for role, row in states.items():
        clip = row["clip"]
        if clip in clips:
            continue
        src = models.view_anim(mount, weapon.view, source, row["path"])
        dst = sample((animations / Path(clip).with_suffix(".bmd6anim").name).read_bytes())
        held = weapon.kind == "rotary" and role.startswith("shoot")
        if not held and len(dst) != len(src.positions):
            raise ValueError(f"Different frame count for {clip}")
        worst = 0.
        for frame, (rotations, translations) in enumerate(dst):
            if not mesh.meshes:
                break
            i = 0 if held else frame
            mat = _matrices(src.parents, src.rotations[i], src.positions[i])
            expected = (np.einsum("nvij,nvj->ni", mat[ids], points) + weapon.view.offset) * md5.SCALE
            target = _matrices(parents, rotations, translations)
            actual = np.einsum("nvij,nvj->ni", target[cooked_ids], cooked_points)
            error = float(np.max(np.linalg.norm(actual - expected, axis=1)))
            if not np.isfinite(error):
                raise ValueError(f"Non-finite pose in {clip}")
            worst = max(worst, error)
        clips[clip] = {"frames": len(dst), "max_error": round(worst, 6)}
    worst_clip = max(clips, key=lambda k: clips[k]["max_error"])
    return {"vertices": len(points), "clips": len(clips), "frames": sum(c["frames"] for c in clips.values()),
            "max_error": clips[worst_clip]["max_error"], "worst": worst_clip}


def _attachment(base):
    tree = decltree.parse_text((base / "hands.md6.decl").read_text())
    tag = tree.find("props").find("prop").find("tag", "right_hand")
    if tag.find("parent").name != "righthandattach":
        raise ValueError("The weapon must follow righthandattach")
    def vector(key):
        return np.fromstring(tag.value(key).strip("() "), sep=" ")
    return quat_matrix(vector("rot")).T, vector("trans")


def _angle(a, b):
    return np.degrees(np.arccos(np.clip(((a * b).sum(axis=(-1, -2)) - 1) / 2, -1, 1)))


def compare_hands(mount, weapon, base, animations, report, stock, carrier):
    """Forward-solve decoded native jobs, including poles and every borrowed bob.

    Reconstruct actual fingers from decoded locals under the solved wrist.
    Compare the moving anatomical frames in the palm's coordinates so a
    common camera shift cannot hide reversed finger motion.
    """
    model = md5.read_mesh(mount.text(weapon.view.mesh))
    skeleton = stock.read(view.STOCK_HANDS)
    read_view = lambda p: models.view_anim(mount, weapon.view, model, p)
    adapter = hands.ViewHands(mount, model, skeleton, carrier, weapon.view, anim_fn=read_view)
    player = adapter.solver.player
    tag_axis, tag_pos = _attachment(base)
    idle_path = weapon.view.first("idle").path
    idle_mot = read_view(idle_path)
    authored_melee = melee._authored_melee_motions(mount, weapon, model, models.view_anim) or {}
    clips = {row["hands"]: (row["path"], weapon.kind == "rotary" and state.startswith("shoot"), None)
             for state, row in report["states"].items()}
    clips.update({path: (None, True, alias) for path, alias in report["borrowed"].items()})
    if {Path(p).stem for p in clips} != {p.stem for p in animations.glob("*_hands.bmd6anim")}:
        raise ValueError("Incomplete hands clip inventory")
    bases = {}
    for side, arm in adapter.solver.arms.items():
        if arm.wrist < len(model.joints):
            native = player.arms[side]
            bases[side] = (quat_matrix(model.rotations[arm.wrist]).T @ arm.frames(model.positions)[0],
                           player.rotations[native.wrist].T @ native.frames(player.positions)[0])
    checks = dict(frames=0, clips=len(clips), source_wrists=0, parked_wrists=0, min_finger_dot=1.,
                  max_wrist_error=0., max_wrist_degrees=0., max_mount_error=0., max_reach=0., max_upper_degrees=0.,
                  min_segment_dot=1., min_elbow_dot=1., max_park_error=0., idle_clearance={})
    bq, bt = map(np.array, zip(*player.bind))
    cam = player.index["camera"]
    for path, (source, held, alias) in clips.items():
        if alias and alias.startswith("@motion:"):
            m_role = alias.split(":", 1)[1]
            src = authored_melee[m_role]
            grips = adapter.grips_from_motion(md5._placed(model, src, weapon.view.offset, None))
            held = False
            expected = None
        else:
            src = read_view(source) if source else idle_mot
            grips = adapter.grips(src, hold=held) if source else adapter.rest
            if alias:
                raw_alias = (
                    stock.read(alias)
                    if stock.has_path(alias)
                    else (animations.parents[1] / alias.replace(".md6anim", ".bmd6anim")).read_bytes()
                )
                expected = sample(raw_alias)
            else:
                expected = None
        data = (animations / Path(path).with_suffix(".bmd6anim").name).read_bytes()
        frames = sample(data)
        checks["frames"] += len(frames)
        if expected and len(expected) != len(frames):
            raise ValueError(f"Truncated stock attachment track in {path}")
        if not held and any(len(g.wrist) != len(frames) for g in grips.values()):
            raise ValueError(f"Truncated hand motion in {path}")
        for i, (r, t) in enumerate(frames):
            k = 0 if held else i
            original = _matrices(src.parents, src.rotations[k], src.positions[k])
            q, pos = bq.copy(), bt.copy()
            q[list(r)], pos[list(t)] = list(r.values()), list(t.values())
            if not np.allclose(np.linalg.norm(q, axis=1), 1, atol=1e-5) or not np.isfinite(pos).all():
                raise ValueError(f"Non-unit rotation or non-finite position in {path} frame {i}")
            mt, mq = limbs.model_pose(player.parents, q.tolist(), pos.tolist())
            attach = carrier.joint
            rot = quat_matrix(mq[attach])
            axis, origin = rot @ tag_axis, mt[attach] + rot @ tag_pos
            if expected:
                rr, tt = expected[i]
                aim = quat_matrix(rr.get(attach, carrier.base_q))
                want_axis = aim @ quat_matrix(carrier.mount_q).T
                want_pos = aim @ carrier.mount_t + tt.get(attach, carrier.base_t)
            else:
                want_axis, want_pos = player.rotations[cam], player.positions[cam]
            checks["max_mount_error"] = max(checks["max_mount_error"], float(np.linalg.norm(origin - want_pos)))
            if _angle(axis, want_axis) > .05:
                raise ValueError(f"Weapon axis mismatch in {path} frame {i}")
            for side, arm in player.arms.items():
                ids, job = player.rigs[side], player.jobs[side]
                if not set(arm.fingers.flat).issubset(r) or not {ids[k] for k in ("root", "pole", "target")} <= r.keys():
                    raise ValueError(f"Incomplete {side} controls in {path}")
                root, target = mt[ids["root"]], mt[ids["target"]]
                pole = q[ids["pole"]]
                distance = np.linalg.norm(np.subtract(root, target))
                if not abs(job[15] - job[16]) < distance < sum(job[15:17]):
                    raise ValueError(f"Unreachable {side} wrist in {path} frame {i}")
                checks["max_reach"] = max(checks["max_reach"], float(distance / sum(job[15:17])))
                solved = rig2016.evaluate(job, root, mq[player.parents[ids["root"]]], target, mq[ids["target"]],
                                          float(pole[0]), float(pole[3]))
                if not np.isfinite([*solved["leg_t"], *solved["foot_t"], *solved["leg_q"], *solved["upleg_q"]]).all():
                    raise ValueError(f"Invalid {side} solve in {path} frame {i}")
                wrist = np.array(solved["foot_t"])
                hand = quat_matrix(solved["foot_q"])
                checks["max_upper_degrees"] = max(checks["max_upper_degrees"], float(
                    _angle(quat_matrix(solved["upleg_q"]), quat_matrix(mq[ids["root"]]))))
                if side not in grips:
                    checks["parked_wrists"] += 1
                    park = (player.positions[arm.wrist] + player.positions[cam] -
                            player.positions[arm.upper] - (0, 0, 2 * sum(job[15:17])))
                    checks["max_park_error"] = max(checks["max_park_error"], float(np.linalg.norm(wrist - park)))
                    if max(root[2], solved["leg_t"][2], wrist[2]) >= want_pos[2] - sum(job[15:17]):
                        raise ValueError(f"Unparked {side} arm in {path} frame {i}")
                    continue
                grip = grips[side]
                if source == idle_path:
                    # Vertical room for armor below the 16:9 frame at 90 degrees
                    # horizontal FOV, measured on the decoded shoulder and elbow.
                    upper = (np.array([root, solved["leg_t"]]) - want_pos) @ want_axis
                    room = float(np.min(-upper[:, 2] - (9 / 16) * upper[:, 0]))
                    clearance = checks["idle_clearance"]
                    clearance[side] = min(clearance.get(side, room), room)
                ref = grip.rotations[k]
                want = want_pos + want_axis @ grip.wrist[k]
                want_rot = want_axis @ ref[0]
                if side in bases:
                    # Derive the reference directly from the unplaced MD5
                    # animation and bind landmarks, bypassing the adapter.
                    src_arm = adapter.solver.arms[side]
                    a, b = bases[side]
                    local = original[src_arm.wrist]
                    raw_pos = (local[:, 3] + weapon.view.offset) * md5.SCALE
                    want = want_pos + want_axis @ raw_pos
                    want_rot = want_axis @ local[:, :3] @ a @ b.T
                # The pole must place the bend on the source side of the
                # shoulder-wrist line, even at a reach-clamped shoulder.
                line = unit(wrist - root)
                source_plane = np.cross(line, want_pos + want_axis @ grip.elbow[k] - root)
                actual_plane = np.cross(line, solved["leg_t"] - np.asarray(root))
                if np.linalg.norm(source_plane) > .01:
                    dot = unit(source_plane) @ unit(actual_plane)
                    checks["min_elbow_dot"] = min(checks["min_elbow_dot"], float(dot))
                checks["source_wrists"] += 1
                checks["max_wrist_error"] = max(checks["max_wrist_error"], float(np.linalg.norm(wrist - want)))
                checks["max_wrist_degrees"] = max(checks["max_wrist_degrees"], float(_angle(hand, want_rot)))
                # Pre-solve FK below the hand has the same palm-relative
                # rotations as after the native job replaces the hand.
                palm = quat_matrix(mq[arm.wrist]).T
                actual = palm @ np.array([quat_matrix(mq[j]) for j in arm.fingers.flat])
                desired = ref[0].T @ ref[1:]
                dots = (actual * desired).sum(axis=1)
                checks["min_finger_dot"] = min(checks["min_finger_dot"], float(dots.min()))
                if side in bases:
                    # Independent of the adapter's grip rotations. Compare
                    # the actual joint-to-joint vectors on both skeletons.
                    src_pos = original[src_arm.fingers, :, 3]
                    dst_pos = np.asarray(mt)[arm.fingers]
                    src_dirs = unit(np.diff(src_pos, axis=1)) @ original[src_arm.wrist, :, :3] @ a
                    dst_dirs = unit(np.diff(dst_pos, axis=1)) @ palm.T @ b
                    dot = (src_dirs * dst_dirs).sum(axis=-1)
                    checks["min_segment_dot"] = min(checks["min_segment_dot"], float(dot.min()))
    return checks


def check_hands(checks, tile):
    for key, limit in (("max_wrist_error", .01), ("max_wrist_degrees", .5), ("max_park_error", .01),
                       ("max_mount_error", .01), ("max_upper_degrees", .5), ("max_reach", .98001)):
        if not checks[key] < limit:
            raise ValueError(f"{tile} {key} is {checks[key]}, limit {limit}")
    for key in ("min_finger_dot", "min_segment_dot", "min_elbow_dot"):
        if not checks[key] > .99:
            raise ValueError(f"{tile} {key} is {checks[key]}, minimum .99")
