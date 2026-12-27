"""Bind Doom 3 modelDef animations to native 2016 magazine and hands events.

Source frame commands use one-based frames. The weapon scripts commit a full
reload on animDone, the looping reload after each pair, and the launcher with
RELOAD_FRAME frames left. All three are read in the retail scripts.
"""
from dataclasses import dataclass, replace
import math

import numpy as np

from mounts.sdk.doom2016.anim.player_clip import verify_player_clip
from mounts.sdk.doom2016.model.rig2016 import qmul
from mounts.sdk.doom2016.weapon import hands, retarget, spin, view
from mounts.doom3.doom3 import deform, material, md5, melee, static_mesh
from mounts.doom3.doom3.hands import ARM_MATERIALS, ViewHands
from mounts.sdk.doom2016.modfolder.authoring import engine_name
from mounts.sdk.local_paths import resolve_local_path


def _apply_root_rigid(motion: md5.Motion, rot_mat: np.ndarray, shift: np.ndarray) -> md5.Motion:
    """Apply ``X' = rot_mat @ X + shift`` to all direct children of stationary joint 0."""
    q = retarget.quaternions(rot_mat[None])[0]
    roots = np.flatnonzero(np.array(motion.parents) == 0)
    pos = motion.positions.copy()
    rot = motion.rotations.copy()
    pos[:, roots] = pos[:, roots] @ rot_mat.T + shift
    for idx in roots:
        rot[:, idx] = [qmul(q, r) for r in rot[:, idx]]
    center = motion.bounds.mean(axis=1) @ rot_mat.T + shift
    radius = np.diff(motion.bounds, axis=1)[:, 0] @ np.abs(rot_mat.T) / 2.0
    bounds = np.stack((center - radius, center + radius), axis=1)
    return replace(motion, rotations=rot, positions=pos, bounds=bounds)


def _view_correction(mount, model, rig: md5.Mesh):
    """Detect exported view takes whose idle receiver disagrees with raise/fire or nose-dives.

    DOOM 3's ``weapon_plasmagun`` viewmodel exported ``idle.md5anim`` tilted 4.3 degrees
    away from the shared aimed pose of ``raise[-1]`` / ``fire[-1]`` / ``reload[0]`` and
    pitched downward into the floor (``fwd_z = -0.099 .. -0.185``), causing a visible
    crooked idle pose and a snap on every fire/reload/raise transition.
    """
    by_lower = {j.lower(): i for i, j in enumerate(rig.joints)}
    if "barrel" not in by_lower or not model.takes("raise") or not model.takes("fire"):
        return None
    barrel_i = by_lower["barrel"]
    recv_i = rig.parents[barrel_i]
    if recv_i <= 0:
        return None
    idle_path = model.first("idle").path
    raise_a = md5.read_anim(mount.text(model.first("raise").path))
    idle_a = md5.read_anim(mount.text(idle_path))
    r_raise, p_raise = md5._model_pose(rig.parents, raise_a.rotations[-1], raise_a.positions[-1])
    r_idle0, p_idle0 = md5._model_pose(rig.parents, idle_a.rotations[0], idle_a.positions[0])

    fwd_raise = md5.quat_matrix(r_raise[barrel_i])[:, 0]
    fwd_idle0 = md5.quat_matrix(r_idle0[barrel_i])[:, 0]

    idle_fix = None
    if float(np.dot(fwd_raise, fwd_idle0)) < 0.9994:
        m_aim = md5.quat_matrix(r_raise[recv_i])
        m_idl = md5.quat_matrix(r_idle0[recv_i])
        r_delta = m_aim @ m_idl.T
        t_delta = p_raise[recv_i] - r_delta @ p_idle0[recv_i]
        idle_fix = (idle_path, r_delta, t_delta)

    level_fix = None
    if fwd_raise[0] > 0.9 and fwd_raise[2] < -0.08:
        target = np.array([1.0, 0.0, 0.0], dtype=float)
        axis = np.cross(fwd_raise, target)
        norm = float(np.linalg.norm(axis))
        if norm > 1e-7:
            axis /= norm
            ang = math.acos(max(-1.0, min(1.0, float(np.dot(fwd_raise, target)))))
            k_mat = np.array([[0.0, -axis[2], axis[1]], [axis[2], 0.0, -axis[0]], [-axis[1], axis[0], 0.0]])
            r_lvl = np.eye(3) + math.sin(ang) * k_mat + (1.0 - math.cos(ang)) * (k_mat @ k_mat)
            grip_i = next(
                (i for i, j in enumerate(rig.joints) if j.lower().removeprefix("new_") in ("rhand", "rhand1")),
                recv_i,
            )
            pivot = p_raise[grip_i]
            t_lvl = pivot - r_lvl @ pivot
            level_fix = (r_lvl, t_lvl)

    if idle_fix is None and level_fix is None:
        return None
    return idle_fix, level_fix


def view_anim(mount, model, rig: md5.Mesh, path: str) -> md5.Motion:
    """Read an unplaced view MD5 animation with take-boundary and bore-leveling alignment."""
    if isinstance(rig, deform.TrackedMesh):
        return rig.motions[path]
    mot = md5.read_anim(mount.text(path))
    corr = _view_correction(mount, model, rig)
    if corr is None:
        return mot
    idle_fix, level_fix = corr
    if idle_fix is not None and path == idle_fix[0]:
        mot = _apply_root_rigid(mot, idle_fix[1], idle_fix[2])
    if level_fix is not None:
        mot = _apply_root_rigid(mot, level_fix[0], level_fix[1])
    return mot


def idle_pose(mount, model, rig, grip=None):
    raw = md5.read_anim(mount.text(model.first("idle").path)) if grip is not None else view_anim(
        mount, model, rig, model.first("idle").path
    )
    placed = md5._placed(rig, raw, model.offset, grip)
    return md5._model_pose(placed.parents, placed.rotations[0], placed.positions[0])


def frame_view(mount, weapon):
    """Match 4:3 vertical coverage at receiver depth in a 16:9, 90 degree view.

    Moving the whole rig preserves rigid parts and grip distances during reloads.
    Use the halfway point to the bore as the reference depth. Hand-held props
    without a long barrel use the forward grip. Keep visible idle palms inside
    the widescreen action area without pulling parked arms into view.
    """
    rig = md5.read_mesh(mount.text(weapon.view.mesh))
    _, pos = idle_pose(mount, weapon.view, rig)
    points = {j.lower().removeprefix("new_"): p for j, p in zip(rig.joints, pos)}
    grips = [p for name, p in points.items() if name in ("rhand", "lhand", "rhand1", "lhand1", "boo")
             and p[0] > 0 and abs(p[2]) <= 1.5 * p[0]]
    depth = max([float(p[0]) for p in grips] + [float(points.get("barrel", points.get("beam", (0,)))[0]) / 2])
    advance = depth * ((16/9) / (4/3) - 1)
    lift = 0.
    if not weapon.clip and grips:
        advance = max(advance, max(abs(y)/.85 - x for x, y, _ in grips))
        lift = max(0., max(-z - .47 * (x + advance) for x, _, z in grips))
    x, y, z = weapon.view.offset
    return replace(weapon, view=replace(weapon.view, offset=(float(x + advance), y, float(z + lift))))


@dataclass
class Rigs:
    view: md5.Mesh
    world: md5.Mesh
    pickup: tuple = ()

    @classmethod
    def read(cls, mount, weapon):
        fp = md5.read_mesh(mount.text(weapon.view.mesh))
        fp = deform.bake(fp, weapon.view.anims.values(),
                         lambda path: view_anim(mount, weapon.view, fp, path), ARM_MATERIALS)
        return cls(fp, md5.read_mesh(mount.text(weapon.world.mesh)) if weapon.world else fp,
                   tuple(static_mesh.pickup(mount, weapon)))


def _tags(mount, weapon, rig, world):
    # flash is the source light origin, often several inches off the bore.
    # Keep the barrel's animated position and cancel its idle rotation only.
    model = weapon.world if world else weapon.view
    rotations, positions = idle_pose(mount, model, rig, _grip(mount, weapon) if world else None)
    by_name = {joint.lower(): i for i, joint in enumerate(rig.joints)}
    tags, corrections, audit = {}, {}, {}
    for tag, names in (("muzzle", ("barrel", "flash", "beam")), ("shell_eject", ("eject",))):
        index = next((by_name[n] for n in names if n in by_name), None)
        if index is None:
            if tag == "shell_eject":
                continue
            index = 0
        q = rotations[index]
        inverse = tuple(float(v) for v in q * (-1, -1, -1, 1))
        for suffix in ("", "_right"):
            tags[tag + suffix] = rig.joints[index]
            corrections[tag + suffix] = inverse
        audit[tag] = {"joint": rig.joints[index], "position": (positions[index] * md5.SCALE).tolist(),
                      "forward": md5.quat_matrix(q)[:, 0].tolist(), "rotation": inverse}
    return tags, corrections, audit


def _grip(mount, weapon):
    if not weapon.world:
        return None
    prefix = "models/md5/characters/npcs/playermoves/"
    name = "nade" if weapon.kind == "grenade" else weapon.name.removeprefix("weapon_")
    path = prefix + name + "_aim.md5anim"
    if path not in mount.members:
        path = prefix + name + "_idle.md5anim"
    return md5.world_mount(mount.text(weapon.fields.get("aim_track", path)), weapon.fields["joint_attach"])


def _states(weapon):
    loop = bool(weapon.view.takes("reload_loop"))
    states = {"idle": "idle", "bringup": "raise", "bringdown": "putaway",
              "shoot": weapon.fire, "shoot_again": weapon.fire}
    if weapon.view.takes("idle_empty"):
        states["idle_empty"] = "idle_empty"
    if weapon.view.takes("noammo"):
        states["dryfire"] = "noammo"
    if loop:
        states.update(reloadinto="reload_start", reload="reload_loop", reloadout="reload_end")
    elif weapon.clip:
        states["reload"] = "reload" if weapon.view.takes("reload") else "reload_start"
    if weapon.view.takes("punch_right"):
        states["shoot_again"] = "punch_right"
    for role in ("open", "idleopen", "close", "absorb", "idle_charged", "idle_petrified", "windup", "winddown", "fire_begin", "throw_start", "throw", "melee_start", "melee_end", "spin"):
        if weapon.view.takes(role):
            states["d3_" + role] = role
    if weapon.kind == "artifact":
        # A held custom idle blocks native shoot and bringdown actions.
        states["idle"] = "idle_charged"
        del states["d3_idle_charged"]
        states["d3_idle_normal"] = "idle"
    return states


def _event_rows(weapon, role, anim, count, fps, sounds):
    # The single unblended carrier owns each cue even during an empty-mag blend.
    final = count - 2
    rows = [(min(max(frame, 0), final), "ae_soundWeapon", sounds[weapon.fields.get(shader.lower(), shader)])
            for frame, shader in anim.sounds() if shader.lower() != "snd_fire"
            and weapon.fields.get(shader.lower(), shader) in sounds]
    if role in ("shoot", "shoot_again", "d3_throw"):
        frame = 0
        if weapon.kind == "melee":
            frame = round(.1 * fps)
        elif weapon.kind == "grenade":
            delay = "NORMALTHROWLAUNCH" if role == "d3_throw" else "QUICKTHROWLAUNCH"
            frame = round(weapon.constants[delay] * fps)
        for number, command, arg in anim.commands:
            if command == "object_call" and arg == "Launch":
                frame = number - 1
        rows.append((min(frame, final), "ae_fireWeaponRight", ""))
    if role == "bringup":
        rows.extend([(0, "ae_equipNextWeaponRight", ""), (min(8, final), "ae_setInterruptible", 1)])
    if role == "reload":
        c = weapon.constants
        margin = int(c.get("RELOAD_FRAME", c.get("RELOAD_TO_IDLE", 0)))
        # The native exit blend can skip events on the last three frames.
        margin = 4 if "RELOADRATE" in c else max(4, margin)
        rows.append((min(final, max(0, count - 1 - margin)), "ae_reloadWeaponRight", ""))
    return sorted(rows, key=lambda row: row[0])


def _motion(mount, folder, weapon, rig, skeleton, tile, sounds):
    stock_archive, carrier, host = view.stock_hands(resolve_local_path("DOOM_INSTALL"))
    base = "animations/" + tile + "/"
    actions, counts, records = {}, {}, {}
    events, aliases = [], []

    def save(stem, body, count):
        path = base + stem
        view.write(folder, path + ".bmd6anim", body)
        counts[path + ".md6anim"] = count
        return path + ".md6anim"

    def read_view(path):
        return view_anim(mount, weapon.view, rig, path)

    source_hands = ViewHands(mount, rig, stock_archive.read(view.STOCK_HANDS), carrier, weapon.view, anim_fn=read_view)
    idle = read_view(weapon.view.first("idle").path)
    states = _states(weapon)
    visuals = {}
    for role, source in states.items():
        takes = weapon.view.takes(source)
        anim = takes[1 if role == "shoot_again" and len(takes) > 1 else 0]
        raw_anim = read_view(anim.path)
        if anim.path not in visuals:
            body, count, fps = md5.clip(rig, raw_anim, skeleton, view=True, offset=weapon.view.offset)
            visuals[anim.path] = save(role, body, count), count, fps
        visual, count, fps = visuals[anim.path]
        # A rotary's visible motion comes from the independent full-turn alias.
        if weapon.kind == "rotary" and role.startswith("shoot"):
            count, fps = int(weapon.constants["FIRE_SKIPFRAMES"]) + 1, int(weapon.fps)
            visual = save(role, md5.clip(rig, raw_anim, skeleton, view=True,
                                          offset=weapon.view.offset, hold=(count, fps))[0], count)
        grips = source_hands.grips(raw_anim,
                                   hold=weapon.kind == "rotary" and role.startswith("shoot"))
        data = source_hands.solver.clip(grips, carrier.stationary(count, fps))
        path = save(role + "_hands", data, count)
        rows = _event_rows(weapon, role, anim, count, fps, sounds)
        events.append(view.event_block(path, rows))
        if role == "shoot":
            aliases.append(("shoot", visual))
        looping = role.startswith(("idle", "d3_idle")) or (role == "reload" and "reloadinto" in states)
        actions[role] = view.trees((path, visual, None), 1, looping)
        records[role] = {"path": anim.path, "clip": visual, "hands": path, "frames": count, "fps": fps,
                         "events": rows}
    if weapon.kind == "rotary":
        speed = 60 * weapon.fps / weapon.constants["FIRE_SKIPFRAMES"]
        data, count, fps = md5.clip(rig, idle, skeleton,
                                    view=True, offset=weapon.view.offset, spin=("spinner", speed))
        if not spin.is_full_turn(data):
            raise ValueError(f"Invalid barrel revolution for {tile}")
        aliases.append(("spin", save("spin", data, count)))

    actions["reloadfromempty"] = actions.get("reload", actions["idle"])
    actions["sprint"] = actions["idle"]
    # Hold one idle sample on both trees for short transitions and native bob.
    rest = source_hands.rest
    still = md5.clip(rig, idle, skeleton, view=True, offset=weapon.view.offset, hold=(6, 30))[0]
    rest_clip = save("rest", still, 6)
    borrowed = {}
    for role in ("sprint_in", "sprint_out", "dryfire"):
        if role not in actions:
            path = save(role + "_hands", source_hands.solver.clip(rest, carrier.stationary(6, 30)), 6)
            borrowed[path] = None
            actions[role] = view.trees((path, rest_clip, None), 1, False)

    melee_actions, melee_events, melee_borrowed = melee.emit_melee(
        mount, weapon, rig, skeleton, source_hands, carrier, rest_clip, sounds, save, view_anim
    )
    actions.update(melee_actions)
    events.extend(melee_events)
    borrowed.update(melee_borrowed)

    # Reuse each marine track once, including the shared zoom branch.
    moving = {}
    for node in host.nodes:
        if node.name not in ("jump", "fall", "fall_loop", "land_sm", "land_med", "land_lg"):
            continue
        stock = next(t for t in node.trees if t.model_index == 0)
        tracks = []
        for i, alias in enumerate(stock.anims):
            if alias.clip not in moving:
                data = source_hands.solver.clip(rest, carrier.moving(stock_archive.read(alias.clip)))
                moving[alias.clip] = save(f"{node.name}_{i}_hands", data, verify_player_clip(data)["num_frames"])
                borrowed[moving[alias.clip]] = alias.clip
            tracks.append(replace(alias, clip=moving[alias.clip]))
        actions[node.name] = (replace(stock, anims=tuple(tracks)), actions["sprint_in"][1])
    # Leave equipment throws on the host threat-sensor tree while all 12 DOOM 3 weapons
    # run their own two-tree melee_into -> melee / melee_miss -> melee_out chain.
    native = {"custom", "dh_flag", "throw", "throw_into"}
    reduced = replace(host, nodes=tuple(n for n in host.nodes if n.name not in native))
    nodes = view.web_nodes(reduced, actions, segmented="reloadinto" in states, include_intro=False,
                           blend_idle_hands=True)
    nodes, extras, _ = hands.complete_from_host(nodes, host, host_weapon_model="zion/objects/weapons/assaultrifles/heavy_ar.md6")
    for node in nodes:
        if node.name in native:
            for tree in node.trees:
                for a in tree.anims:
                    if a.clip not in counts:
                        counts[a.clip] = verify_player_clip(stock_archive.read(a.clip))["num_frames"]
    extra = [role for role in states if role.startswith("d3_")]
    if extra:
        nodes = [replace(n, edges=view.merged_edges(n, [view.edge(r) for r in extra]))
                 if n.name == "idle" else n for n in nodes]
        for name in extra:
            held = name in ("d3_throw_start", "d3_fire_begin", "d3_idleopen", "d3_open")
            exits = [view.edge("idle", end=not held, blend=1), view.edge("shoot"), view.edge("bringdown")]
            if name.startswith("d3_idle") or name == "d3_open":
                exits.extend(view.edge(other) for other in extra if other != name)
            if name == "d3_throw_start":
                exits.append(view.edge("d3_throw"))
            nodes.append(hands.HandsNodeSpec(name, actions[name], tuple(exits)))
    nodes = view.clamp_edge_frames(nodes, counts)
    subweb = hands.hands_subweb_path(tile)
    view.write(folder, subweb, hands.hands_subweb_decl(tile, f"meshes/{tile}/view.md6", nodes, extra_models=extras))
    reach = melee.weapon_reach(stock_archive, weapon)
    return "".join(events), aliases, records, carrier, borrowed, reach


def emit(mount, folder, salt, weapon, rig, tile, refs, sounds, meta):
    bindings = material.weapon_materials(refs, weapon)
    shaders = {name: engine_name(salt, ref) if ref else None for name, ref in bindings.items()}
    pickups = {name: engine_name(salt, material.pickup_ref(ref)) if ref else None for name, ref in bindings.items()}
    base = f"meshes/{tile}/"
    view_path, world_path = base + "view.md6", base + "world.md6"
    skeleton = engine_name(salt, view_path + "skl")
    draws = {s: None if s in refs.conditional else value for s, value in shaders.items()}
    fp_shaders = {s: None if s in ARM_MATERIALS else shaders[s] for s in rig.view.materials}
    base_surfaces = list(rig.view.surfaces)
    cutout_tails = []
    cutout_sources = []
    for s_idx, surf in enumerate(base_surfaces):
        if surf.material in ARM_MATERIALS:
            continue
        split = material.split_cutout_surface(mount, surf)
        if split is not None:
            opaque_tris, cutout_tris = split
            opaque_key = surf.material + "#opaque"
            fp_shaders[opaque_key] = engine_name(salt, material.opaque_ref(bindings[surf.material]))
            base_surfaces[s_idx] = replace(surf, material=opaque_key, indices=opaque_tris)
            cutout_tails.append(replace(surf, indices=cutout_tris))
            cutout_sources.append(s_idx)
    fp_rig, screen = replace(rig.view, surfaces=base_surfaces), None
    if weapon.name in refs.screens and weapon.clip:
        screen = next(i for i, s in enumerate(rig.view.materials) if s in refs.screens[weapon.name])
        overlays = []
        for ref in material.screen_digits(folder):
            fp_shaders[ref] = engine_name(salt, ref)
            overlays.append(replace(rig.view.surfaces[screen], material=ref))
        fp_rig = replace(fp_rig, surfaces=fp_rig.surfaces + overlays)
    overlay_sources = []
    for i, surface in enumerate(rig.view.surfaces):
        for ref in refs.overlays.get(surface.material, ()):
            fp_shaders[ref] = engine_name(salt, ref)
            fp_rig.surfaces.append(replace(surface, material=ref))
            overlay_sources.append(i)
    if cutout_tails:
        fp_rig = replace(fp_rig, surfaces=fp_rig.surfaces + cutout_tails)
    idle_view = view_anim(mount, weapon.view, rig.view, weapon.view.first("idle").path)
    fp = md5.cook(fp_rig, skeleton, fp_shaders, view=True, idle=idle_view,
                  offset=weapon.view.offset, tag_only=not weapon.world)
    world = weapon.world or weapon.view
    tp = md5.cook(rig.world, engine_name(salt, world_path + "skl"), draws, view=False,
                  idle=mount.text(world.first("idle").path), offset=world.offset,
                  mount=_grip(mount, weapon), pickup_materials=pickups,
                  keep_joints=() if weapon.world else ("Lhand", "Rhand"))
    events, aliases, records, carrier, borrowed, melee_reach = _motion(mount, folder, weapon, rig.view, skeleton, tile, sounds)
    tag_audit = {}
    for stem, asset, model in ((view_path, fp, rig.view), (world_path, tp, rig.world)):
        if stem == world_path and not weapon.world:
            # The MP and hands tag registries key by prop name. Give the
            # observer its own identity over the same zero-draw mesh.
            view.write(folder, stem + ".decl", view.md6(view_path + "mesh"))
            continue
        view.write(folder, stem.replace(".md6", ".bmd6model"), asset.mesh)
        view.write(folder, stem.replace(".md6", ".bmd6skl"), asset.skeleton)
        tags, corrections, tag_audit[stem] = _tags(mount, weapon, model, stem == world_path)
        view.write(folder, stem + ".decl", view.md6(stem + "mesh", aliases=aliases if stem == view_path else (),
                                                   tags=tags, tag_rotations=corrections, contact=(
                                                       (model.joints[0], melee_reach)
                                                       if stem == view_path else None)))
    pickup = md5._pickup([s.draw() for s in rig.pickup], pickups) if rig.pickup else tp.static
    view.write(folder, base + "pickup.bmodel", pickup)
    view.write(folder, base + "hands.md6.decl", hands.hands_prop_md6def(
        view_path, trans=carrier.mount_t, rot=carrier.mount_q, events_body=events))
    view.write(folder, base + "body.md6.decl", hands.third_person_prop_md6def(world_path))
    meta["attachment_tags"].append(base + "body.md6")
    meta["hands_subwebs"].append(hands.hands_subweb_path(tile))
    meta["animation_events"].append(base + "hands.md6")
    meta["attachment_tags"].append(base + "hands.md6")
    def span(role):
        return (records[role]["frames"] - 1) / records[role]["fps"]

    # The empty idle is a leaf in idle's weaponLoadedBlend, not a transition.
    named = [{"decl": tile, "field": "hands", "state": name, "subweb": tile}
             for name in (*[n for n in records if n != "idle_empty"], "melee_into", "melee", "melee_miss", "melee_out")]
    return {"pickup_source": weapon.fields["model"] if rig.pickup else world.mesh,
            "view": view_path, "world": world_path, "pickup": base + "pickup.lwo",
            "states": records, "borrowed": borrowed, "weapon_checks": {"hands_states_named": named},
            "surfaces": [{"shader": s.material, "triangles": len(s.indices), "arm": s.material in ARM_MATERIALS}
                         for s in rig.view.surfaces],
            "conditional": {f"surface_{i}": refs.conditional[s] for i, s in enumerate(rig.view.materials)
                            if s in refs.conditional},
            "fire_ms": weapon.interval_ms(span("shoot")),
            "raise_s": span("bringup"), "lower_s": span("bringdown"),
            "overlays": overlay_sources, "screen": screen, "tags": tag_audit, "offset": weapon.view.offset, "skin_reductions": [fp.reduced_skin_vertices, tp.reduced_skin_vertices],
            "unused_takes": sorted({a.path for a in weapon.view.anims.values()} -
                                   {row["path"] for row in records.values()})}
