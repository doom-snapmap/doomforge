"""Author finite 60-Hz melee_into, melee and melee_out hands states for DOOM 3 weapons.

DOOM 3 viewmodels live in camera space and mount onto ``mp.md6``'s ``righthandattach``
through ``carrier.mount_t``. Leaving ``melee*`` on stock ``heavy_ar`` hands clips
swings ``righthandattach`` without a matching weapon track, flinging the camera-space
weapon backwards off the arm and referencing a non-existent ``melee_impact`` joint.

This module drives all three melee phases on the weapon's own two-tree rig:
- Dedicated melee weapons (``d3_fists``, ``d3_flashlight``, ``d3_chainsaw``) split or
  route their authored DOOM 3 MD5 punch/swing/saw takes across ``melee_into``,
  ``melee``, and ``melee_out`` on ``carrier.stationary``.
- Ranged and thrown weapons execute a grip-locked 60-Hz camera-space butt-stroke /
  barrel-bash carrier trajectory around the grip pivot while ``modelIndex 1`` holds
  ``rest_clip``, keeping both solved IK hands locked onto the weapon grip with
  reachable elbow geometry and firing ``ae_handsStartMeleeTraceTag("right_hand",
  "melee_trace")``.
"""
from __future__ import annotations

from dataclasses import replace
import math

import numpy as np

from mounts.sdk.core.decl import decltext, inherit
from mounts.doom3.doom3 import md5
from mounts.sdk.doom2016.anim.player_clip import build_player_clip, quat_from_euler_xyz
from mounts.sdk.doom2016.model import skin
from mounts.sdk.doom2016.model.fragments import quat_matrix
from mounts.sdk.doom2016.model.rig2016 import qmul
from mounts.sdk.doom2016.weapon import hands, retarget, view

COOP_RIFLE = "weapon/player/coop/loadout/heavy_assault_rifle_mp_base"
MELEE_FPS = 60


def native_reach(stock, weapon: str = COOP_RIFLE) -> float:
    """Read forward melee trace reach from the inherited host weapon's meleeProjectile."""
    def tree(kind: str, name: str):
        name = name.replace("\\", "/")
        path = f"generated/decls/{kind}/{name}.decl"
        return decltext.parse(stock.read(path).decode("latin-1")) if stock.has_path(path) else None

    base = inherit.resolved(tree, "weapon", weapon)
    projectile = decltext.unquote(base.scalar("edit", "meleeProjectile")) if base else None
    trace = inherit.resolved(tree, "projectile", projectile) if projectile else None
    reach = float(trace.scalar("edit", "maxRange") or 0) if trace else 0.0
    if not math.isfinite(reach) or reach <= 0.0:
        raise ValueError(f"{weapon}: missing positive native melee projectile maxRange")
    return reach


def weapon_reach(stock, weapon) -> float:
    """Forward reach in DOOM 2016 units for ``view.md6``'s ``melee_trace`` tag."""
    if "melee_distance" in weapon.fields:
        reach = float(weapon.fields["melee_distance"]) * md5.SCALE
        if math.isfinite(reach) and reach > 0.0:
            return reach
    return native_reach(stock)


def hands_events(role: str, *, sound: str | None = None, interrupt_frame: int = 0) -> list[tuple[int, str, object]]:
    """Native idHands melee trace, lunge, HUD and interrupt events for one phase."""
    if role == "melee_into":
        rows: list[tuple[int, str, object]] = [
            (0, "ae_zoomInhibitOn", ""),
            (0, "ae_handsSuppressAllAdditiveAnims", True),
            (0, "ae_weaponGUIShow", False),
        ]
        if sound:
            rows.append((0, "ae_soundWeapon", sound))
        return rows
    if role == "melee":
        return [
            (0, "ae_handsStartMeleeTraceTag", ("right_hand", "melee_trace")),
            (0, "ae_zoomInhibitOn", ""),
        ]
    if role != "melee_out":
        raise ValueError(f"Unknown melee phase {role!r}")
    return [
        (0, "ae_handsEndMeleeTrace", ""),
        (0, "ae_stopMeleeLunge", ""),
        (0, "ae_handsSuppressAllAdditiveAnims", False),
        (0, "ae_resetHandsFOVScale", ""),
        (0, "ae_weaponGUIShow", True),
        (0, "ae_zoomInhibitOff", ""),
        (interrupt_frame, "ae_interruptTransitionForMelee", ""),
        (interrupt_frame, "ae_setInterruptible", 1),
    ]


def selected_trees(hands_clip: str, weapon_clip: str) -> tuple[hands.HandsTreeSpec, ...]:
    """Stock meleeSelect uses branch 1 for sprint and branches 0 and 2 for normal melee."""
    return tuple(
        hands.HandsTreeSpec(
            idx,
            "anim[meleeSelect]",
            tuple(hands.HandsAliasSpec(clip) for _ in range(3)),
        )
        for idx, clip in enumerate((hands_clip, weapon_clip))
    )


def _slerp_batch(q0: np.ndarray, q1: np.ndarray, t: float) -> np.ndarray:
    """Componentwise SLERP between two [J, 4] unit quaternion arrays."""
    dots = np.sum(q0 * q1, axis=-1, keepdims=True)
    q1_aligned = np.where(dots < 0.0, -q1, q1)
    dots = np.clip(np.abs(dots), 0.0, 1.0)
    theta = np.arccos(dots)
    sin_t = np.sin(theta)
    small = sin_t < 1e-6
    w0 = np.where(small, 1.0 - t, np.sin((1.0 - t) * theta) / np.where(small, 1.0, sin_t))
    w1 = np.where(small, t, np.sin(t * theta) / np.where(small, 1.0, sin_t))
    out = w0 * q0 + w1 * q1_aligned
    out /= np.maximum(np.linalg.norm(out, axis=-1, keepdims=True), 1e-12)
    return out


def _resample_motion(motion: md5.Motion, sample_times: np.ndarray, fps: int = MELEE_FPS) -> md5.Motion:
    """Resample an MD5 Motion at fractional source frame indices ``sample_times``."""
    n_src = len(motion.positions)
    rots = np.zeros((len(sample_times), len(motion.joints), 4), dtype=float)
    pos = np.zeros((len(sample_times), len(motion.joints), 3), dtype=float)
    bnds = np.zeros((len(sample_times), 2, 3), dtype=float)
    for out_i, st in enumerate(sample_times):
        st_clamped = float(np.clip(st, 0.0, max(0, n_src - 1)))
        i0 = min(int(math.floor(st_clamped)), max(0, n_src - 1))
        i1 = min(i0 + 1, max(0, n_src - 1))
        frac = st_clamped - i0
        if i0 == i1 or frac <= 1e-7:
            rots[out_i] = motion.rotations[i0]
            pos[out_i] = motion.positions[i0]
            bnds[out_i] = motion.bounds[i0]
        else:
            rots[out_i] = _slerp_batch(motion.rotations[i0], motion.rotations[i1], frac)
            pos[out_i] = (1.0 - frac) * motion.positions[i0] + frac * motion.positions[i1]
            bnds[out_i] = np.minimum(motion.bounds[i0], motion.bounds[i1])
            bnds[out_i, 1] = np.maximum(motion.bounds[i0, 1], motion.bounds[i1, 1])
    return replace(motion, rotations=rots, positions=pos, bounds=bnds, fps=fps)


def _hermite(u: np.ndarray) -> np.ndarray:
    return u * u * (3.0 - 2.0 * u)


def _bash_carrier_clips(
    carrier,
    player: retarget.PlayerRig,
    rest_grips: dict[str, retarget.Grip],
    scale: float = 1.0,
) -> dict[str, bytes]:
    """Build 60-Hz melee_into, melee, and melee_out carrier clips moving righthandattach.

    ``righthandattach`` rotates and translates around the weapon's grip pivot in
    camera space so ``modelIndex 1`` (playing ``rest_clip``) and both solved IK arms
    swing rigidly together as one locked assembly.
    """
    cam = player.index["camera"]
    cam_pos = player.positions[cam]
    cam_axis = player.rotations[cam]

    if "right" in rest_grips:
        pivot_local = rest_grips["right"].wrist[0].copy()
    elif "left" in rest_grips:
        pivot_local = rest_grips["left"].wrist[0].copy()
    else:
        pivot_local = np.array([12.0, -4.0, -10.0], dtype=float)

    # Keyframes in camera-local inches (scaled to 2016 units) & intrinsic XYZ degrees:
    # 0: exact idle rest (0, 0, 0), (0, 0, 0)
    # 1: windup apex (end of melee_into / start of melee): cock back-right-up
    # 2: strike apex (end of melee / start of melee_out): forceful cross-center bash forward
    # 3: recovery end (end of melee_out): exact idle rest
    wind_t = np.array([-2.2, -1.8, 1.4], dtype=float) * md5.SCALE * scale
    wind_r = quat_matrix(quat_from_euler_xyz(-10.0 * scale, -14.0 * scale, -14.0 * scale))

    hit_t = np.array([5.2, 4.2, 1.2], dtype=float) * md5.SCALE * scale
    hit_r = quat_matrix(quat_from_euler_xyz(8.0 * scale, 10.0 * scale, 26.0 * scale))

    q_mount = np.asarray(carrier.mount_q, dtype=float)
    r_mount = quat_matrix(q_mount)
    t_mount = np.asarray(carrier.mount_t, dtype=float)

    def build_phase(n_frames: int, r_a: np.ndarray, t_a: np.ndarray, r_b: np.ndarray, t_b: np.ndarray) -> bytes:
        qa = retarget.quaternions(r_a[None])[0]
        qb = retarget.quaternions(r_b[None])[0]
        u = _hermite(np.linspace(0.0, 1.0, n_frames))
        q_track = np.zeros((n_frames, 4), dtype=float)
        t_track = np.zeros((n_frames, 3), dtype=float)
        for i, s in enumerate(u):
            q_loc = _slerp_batch(qa[None], qb[None], float(s))[0]
            r_loc = quat_matrix(q_loc)
            d_loc = (1.0 - float(s)) * t_a + float(s) * t_b
            # Camera-local rigid motion around pivot_local:
            # p' = R_loc @ (p - pivot_local) + pivot_local + d_loc
            #    = R_loc @ p + (pivot_local - R_loc @ pivot_local + d_loc)
            want_axis = cam_axis @ r_loc
            want_pos = cam_pos + cam_axis @ (pivot_local - r_loc @ pivot_local + d_loc)
            mount_mat = want_axis @ r_mount
            q_att = retarget.quaternions(mount_mat[None])[0]
            if i > 0 and float(np.dot(q_att, q_track[i - 1])) < 0.0:
                q_att = -q_att
            elif i == 0 and float(np.dot(q_att, carrier.base_q)) < 0.0:
                q_att = -q_att
            t_att = want_pos - mount_mat @ t_mount
            q_track[i] = q_att
            t_track[i] = t_att
        return build_player_clip(
            carrier.profile,
            n_frames,
            fps=MELEE_FPS,
            bounds=(-48, -48, -16, 64, 48, 96),
            rotations={carrier.joint: q_track},
            translations={carrier.joint: t_track},
        )

    ident_r = np.eye(3)
    zero_t = np.zeros(3)
    return {
        "melee_into": build_phase(7, ident_r, zero_t, wind_r, wind_t),
        "melee": build_phase(7, wind_r, wind_t, hit_r, hit_t),
        "melee_out": build_phase(17, hit_r, hit_t, ident_r, zero_t),
    }


def _hands_within_reach(player: retarget.PlayerRig, grips: dict[str, retarget.Grip], carrier, carrier_clip: bytes) -> bool:
    """Ensure every frame of the bash keeps both wrists well inside the IK reach limit."""
    from mounts.sdk.doom2016.anim.anim_tracks import sample

    r_mount_t = quat_matrix(carrier.mount_q).T
    for r, p in sample(carrier_clip):
        mount = quat_matrix(r[carrier.joint])
        axis = mount @ r_mount_t
        origin = mount @ carrier.mount_t + p[carrier.joint]
        for side, grip in grips.items():
            arm, job = player.arms[side], player.jobs[side]
            wrist = origin + axis @ grip.wrist[0]
            root = player.positions[arm.upper] if grip.shoulder is None else origin + axis @ grip.shoulder[0]
            dist = float(np.linalg.norm(wrist - root))
            max_len = float(sum(job[15:17]))
            min_len = float(abs(job[15] - job[16]))
            if not (min_len + 0.04 * max_len < dist < 0.955 * max_len):
                return False
    return True


def _authored_melee_motions(mount, weapon, rig, unplaced_fn) -> dict[str, md5.Motion] | None:
    """Extract 60-Hz unplaced MD5 motions for dedicated melee weapons (fists, flashlight, chainsaw)."""
    if weapon.name == "weapon_fists":
        take = weapon.view.first("punch_right")
        raw = unplaced_fn(mount, weapon.view, rig, take.path)
        n = len(raw.positions) - 1
        return {
            "melee_into": _resample_motion(raw, np.linspace(0.0, 0.25 * n, 7)),
            "melee": _resample_motion(raw, np.linspace(0.25 * n, 0.55 * n, 7)),
            "melee_out": _resample_motion(raw, np.linspace(0.55 * n, float(n), 15)),
        }
    if weapon.name == "weapon_flashlight":
        takes = weapon.view.takes("fire")
        take = takes[1 if len(takes) > 1 else 0]
        raw = unplaced_fn(mount, weapon.view, rig, take.path)
        n = len(raw.positions) - 1
        return {
            "melee_into": _resample_motion(raw, np.linspace(0.0, 0.28 * n, 8)),
            "melee": _resample_motion(raw, np.linspace(0.28 * n, 0.54 * n, 7)),
            "melee_out": _resample_motion(raw, np.linspace(0.54 * n, float(n), 17)),
        }
    if weapon.kind == "saw":
        m_start = unplaced_fn(mount, weapon.view, rig, weapon.view.first("melee_start").path)
        m_loop = unplaced_fn(mount, weapon.view, rig, weapon.view.first("melee_loop").path)
        m_end = unplaced_fn(mount, weapon.view, rig, weapon.view.first("melee_end").path)
        bite_loop = _resample_motion(m_loop, np.linspace(0.0, len(m_loop.positions) - 1, 9))
        pos = bite_loop.positions.copy()
        roots = [i for i, p in enumerate(bite_loop.parents) if p == 0]
        arc = np.sin(np.linspace(0.0, math.pi, len(pos))) * 2.2
        for r_idx in roots:
            pos[:, r_idx, 0] += arc
        bnds = bite_loop.bounds.copy()
        bnds[:, 1, 0] += 2.5
        bite_loop = replace(bite_loop, positions=pos, bounds=bnds)
        return {
            "melee_into": _resample_motion(m_start, np.linspace(0.0, len(m_start.positions) - 1, 9)),
            "melee": bite_loop,
            "melee_out": _resample_motion(m_end, np.linspace(0.0, len(m_end.positions) - 1, 19)),
        }
    return None


def emit_melee(
    mount,
    weapon,
    rig: md5.Mesh,
    skeleton_path: str,
    source_hands,
    carrier,
    rest_clip: str,
    sounds: dict[str, str],
    save_fn,
    unplaced_fn,
) -> tuple[dict[str, tuple[hands.HandsTreeSpec, ...]], list[str], dict[str, str | None]]:
    """Emit melee_into, melee and melee_out clips, events and web trees for one DOOM 3 weapon."""
    from mounts.sdk.doom2016.anim.player_clip import SkeletonProfile

    swing_sound = None
    for key in ("snd_attack", "snd_miss"):
        shader = weapon.fields.get(key) or weapon.damage.get(key)
        if shader and shader in sounds:
            swing_sound = sounds[shader]
            break

    actions: dict[str, tuple[hands.HandsTreeSpec, ...]] = {}
    events: list[str] = []
    borrowed: dict[str, str | None] = {}

    authored = _authored_melee_motions(mount, weapon, rig, unplaced_fn)
    if authored is not None:
        profile = SkeletonProfile(
            "weapon", skeleton_path.encode(), len(rig.joints), skin.skeleton_crc(rig), "", {}
        )
        for role in ("melee_into", "melee", "melee_out"):
            raw_mot = authored[role]
            mot = md5._placed(rig, raw_mot, weapon.view.offset, None)
            count = len(mot.positions)
            if not weapon.world:
                vis_path = rest_clip
            else:
                lo = np.floor(mot.bounds[:, 0].min(axis=0) * md5.SCALE) - 8
                hi = np.ceil(mot.bounds[:, 1].max(axis=0) * md5.SCALE) + 8
                bounds = tuple(map(int, [*lo, *hi]))
                vis_bytes, _, _ = md5.encode_motion(profile, mot, bounds)
                vis_path = save_fn(role, vis_bytes, count)
            grips = source_hands.grips_from_motion(mot)
            hands_bytes = source_hands.solver.clip(grips, carrier.stationary(count, MELEE_FPS))
            hands_path = save_fn(role + "_hands", hands_bytes, count)
            interrupt_f = max(0, count - 6)
            ev_rows = hands_events(role, sound=swing_sound, interrupt_frame=interrupt_f)
            events.append(view.event_block(hands_path, ev_rows))
            if role in ("melee_into", "melee"):
                actions[role] = selected_trees(hands_path, vis_path)
            else:
                actions[role] = view.trees((hands_path, vis_path, None), 1, False)
            borrowed[hands_path] = f"@motion:{role}"
        return actions, events, borrowed

    rest = source_hands.rest
    player = source_hands.solver.player
    scale = 1.0
    carrier_clips = _bash_carrier_clips(carrier, player, rest, scale=scale)
    while scale > 0.25 and not all(
        _hands_within_reach(player, rest, carrier, c_bytes) for c_bytes in carrier_clips.values()
    ):
        scale *= 0.8
        carrier_clips = _bash_carrier_clips(carrier, player, rest, scale=scale)

    for role in ("melee_into", "melee", "melee_out"):
        c_bytes = carrier_clips[role]
        hands_bytes = source_hands.solver.clip(rest, c_bytes)
        count = 7 if role != "melee_out" else 17
        hands_path = save_fn(role + "_hands", hands_bytes, count)
        borrowed[hands_path] = hands_path
        interrupt_f = max(0, count - 6)
        ev_rows = hands_events(role, sound=swing_sound, interrupt_frame=interrupt_f)
        events.append(view.event_block(hands_path, ev_rows))
        if role in ("melee_into", "melee"):
            actions[role] = selected_trees(hands_path, rest_clip)
        else:
            actions[role] = view.trees((hands_path, rest_clip, None), 1, False)

    return actions, events, borrowed
