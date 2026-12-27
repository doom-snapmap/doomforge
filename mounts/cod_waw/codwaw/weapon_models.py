"""Cook T4 weapon models, animation clips and the two-model SnapMap hands web."""
from dataclasses import dataclass, replace
from pathlib import Path
import struct

import numpy as np

from mounts.cod_waw.codwaw.anim import ViewRig, xanim_from_roots
from mounts.cod_waw.codwaw import fire_cycle, gunplay, melee
from mounts.cod_waw.codwaw.hands import ViewHands
from mounts.cod_waw.codwaw.model import convert_model, load_model
from mounts.cod_waw.codwaw.read.xanim import Track
from mounts.cod_waw.codwaw.sound import weapon_sound_pair
from mounts.sdk.doom2016.weapon.view import (
    STOCK_HANDS,
    stock_hands as _stock_hands,
    event_block as _event_block,
    md6 as _md6,
    write as _write,
    edge as _edge,
    trees as _trees,
    empty_variant as _empty_variant,
    clamp_edge_frames as _clamp_edge_frames,
    web_nodes as _web_nodes,
)
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.anim.player_clip import quat_from_euler_xyz
from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.modfolder.authoring import engine_name
from mounts.sdk.doom2016.weapon import hands as wh
from mounts.sdk.local_paths import resolve_local_path
from mounts.sdk.doom2016.model.md6_codec import parse_mesh

def _source(roots, name):
    for root in roots:
        if (Path(root) / "xmodel" / (name + ".json")).is_file():
            return load_model(root, name)
    raise FileNotFoundError(f"missing T4 XModel {name!r}")


@dataclass
class _Models:
    gun: object
    world: object
    hands: object
    knife: object
    projectile: object = None

    @classmethod
    def load(cls, roots, weapon, hands_model):
        fields = weapon.fields
        proj_name = fields.get("projectileModel", "")
        proj = _source(roots, proj_name) if proj_name else None
        return cls(_source(roots, fields["gunModel"]), _source(roots, fields["worldModel"]),
                   _source(roots, hands_model),
                   _source(roots, fields["knifeModel"]) if fields.get("knifeModel") else None,
                   proj)

    def materials(self):
        uses = {}
        for m, kind in ((self.gun, "gun"), (self.world, "gun"),
                        (self.knife, "gun"), (self.world, "pickup"), (self.projectile, "pickup")):
            if m:
                for surface in m.surfaces:
                    key = (surface.material, kind)
                    us, vs = zip(*(corner[2] for corner in surface.vertices))
                    bounds = (min(us), min(vs), max(us), max(vs))
                    if key in uses:
                        old = uses[key]
                        bounds = (min(bounds[0], old[0]), min(bounds[1], old[1]),
                                  max(bounds[2], old[2]), max(bounds[3], old[3]))
                    uses[key] = bounds
        return uses


def model_material_uses(roots, weapondef, *, hands_model):
    return _Models.load(roots, weapondef, hands_model).materials()


def _static_surfaces(cooked, replacement, surface_colors):
    draws = []
    meshes = parse_mesh(cooked).meshes
    if surface_colors is not None and len(surface_colors) != len(meshes):
        raise ValueError("static vertex colors must cover every surface")
    for draw, s in enumerate(meshes):
        verts = []
        colors = surface_colors[draw] if surface_colors is not None else None
        if colors is not None and len(colors) != len(s.verts) // 48:
            raise ValueError("static vertex colors must match the source vertices")
        for i in range(0, len(s.verts), 48):
            v = s.verts[i:i+48]
            color = bytes([255] * 4) if colors is None else colors[i // 48]
            verts.append(v[:23] + b"\0" + v[24:27] + bytes([v[27] & 128]) +
                         color + bmodel.DEFAULT_VERTEX_TAIL)
        bounds = struct.unpack(">6f", s.bounds)
        draws.append(bmodel.DrawSurface(replacement[s.material], verts, list(struct.unpack(f">{len(s.indices)//2}H", s.indices)),
                                        bounds[:3], bounds[3:]))
    return draws


def static_model(cooked, replacement, *, surface_colors=None):
    """Build a stationary BMODEL from MD6 geometry and a byte-name material map."""
    return bmodel.emit_surfaces(bmodel.EDITOR_HEADER, _static_surfaces(cooked, replacement, surface_colors))


def _particle_quads(triangles):
    """Join adjacent triangles across opposite edges with identical draw attributes."""
    edges = {}
    for i, tri in enumerate(triangles):
        for a, b, c in (tri, tri[1:] + tri[:1], tri[2:] + tri[:2]):
            edges[a, b] = i, c
    used = set()
    for i, tri in enumerate(triangles):
        if i in used:
            continue
        used.add(i)
        for a, b, c in (tri, tri[1:] + tri[:1], tri[2:] + tri[:2]):
            j, d = edges.get((b, a), (i, None))
            if j not in used and c != d:
                used.add(j)
                yield b, c, a, d
                break
        else:
            yield *tri, tri[-1]


def _particle_stream(triangles):
    """Fit the particle LOD to the native static particle writer's geometry range.

    Collapse the shortest edges only when pairing leaves too many quads. Move
    all seam copies of the same point together, retaining their individual UVs.
    """
    from mounts.sdk.doom2016.model.particle import PMODEL_MAGIC, PMODEL_STAMP, STOCK_MAX_PARTICLE_VERTICES

    while triangles:
        quads = list(_particle_quads(triangles))
        if len(quads) * 4 <= STOCK_MAX_PARTICLE_VERTICES:
            body = b"".join(v for quad in quads for v in quad)
            return PMODEL_MAGIC + struct.pack(">Ii", PMODEL_STAMP, len(quads) * 4) + body
        points = {v[:12]: struct.unpack_from(">3f", v) for tri in triangles for v in tri}
        edges = ((a[:12], b[:12]) for tri in triangles for a, b in zip(tri, tri[1:] + tri[:1]))
        a, b = min(edges, key=lambda e: sum((x-y)**2 for x, y in zip(points[e[0]], points[e[1]])))
        middle = struct.pack(">3f", *((x+y)*0.5 for x, y in zip(points[a], points[b])))
        moved = (tuple(middle + v[12:] if v[:12] in (a, b) else v for v in tri) for tri in triangles)
        triangles = [tri for tri in moved if len({v[:12] for v in tri}) == 3]
    raise ValueError("Model particle has no triangles")


def particle_mesh(cooked, replacement):
    """The converted draw positions are already in 2016 game units."""
    return _particle_stream([tuple(surface.vertices[i] for i in tri)
                             for surface in _static_surfaces(cooked, replacement, None)
                             for tri in zip(*[iter(surface.indices)] * 3, strict=True)])


@dataclass(frozen=True)
class _Action:
    field: str
    timing: str = ""
    sound: str = ""
    ads: bool = False
    loop: bool = False
    shot: bool = False
    knife: bool = False


ACTIONS = {
    "idle": _Action("idleAnim", ads=True, loop=True),
    "idle_empty": _Action("emptyIdleAnim", ads=True, loop=True),
    "bringup": _Action("raiseAnim", "raiseTime", "raiseSoundPlayer"),
    "bringup_empty": _Action("emptyRaiseAnim", "emptyRaiseTime", "raiseSoundPlayer"),
    "bringup_intro": _Action("firstRaiseAnim", "firstRaiseTime", "firstRaiseSoundPlayer"),
    "bringdown": _Action("dropAnim", "dropTime", "putawaySoundPlayer"),
    "bringdown_empty": _Action("emptyDropAnim", "emptyDropTime", "putawaySoundPlayer"),
    "shoot": _Action("fireAnim", ads=True, shot=True),
    "shoot_again": _Action("fireAnim", ads=True, shot=True),
    "lastshot": _Action("lastShotAnim", ads=True, shot=True),
    "dryfire": _Action("emptyIdleAnim", sound="emptyFireSoundPlayer"),
    "reload": _Action("reloadAnim", "reloadTime", "reloadSoundPlayer"),
    "reloadfromempty": _Action("reloadEmptyAnim", "reloadEmptyTime", "reloadEmptySoundPlayer"),
    "melee": _Action("meleeAnim", "meleeTime", "meleeSwipeSoundPlayer", knife=True),
    "melee_charge": _Action("meleeChargeAnim", "meleeChargeTime", "meleeSwipeSoundPlayer", knife=True),
    "sprint": _Action("idleAnim", "sprintLoopTime", loop=True),
    "sprint_in": _Action("idleAnim", "sprintInTime"),
    "sprint_out": _Action("idleAnim", "sprintOutTime"),
}


_ANIM_FALLBACKS = {
    "emptyIdleAnim": ("idleAnim",),
    "emptyRaiseAnim": ("raiseAnim", "idleAnim"),
    "firstRaiseAnim": ("raiseAnim", "idleAnim"),
    "emptyDropAnim": ("dropAnim", "idleAnim"),
    "lastShotAnim": ("fireAnim", "idleAnim"),
    "adsFireAnim": ("fireAnim", "idleAnim"),
    "adsLastShotAnim": ("adsFireAnim", "lastShotAnim", "fireAnim", "idleAnim"),
    "reloadAnim": ("idleAnim",),
    "reloadEmptyAnim": ("reloadAnim", "idleAnim"),
    "reloadStartAnim": ("reloadAnim", "idleAnim"),
    "reloadEndAnim": ("idleAnim",),
    "adsUpAnim": ("idleAnim",),
    "meleeChargeAnim": ("meleeAnim", "idleAnim"),
}


def resolve_anim_name(fields, field):
    """Resolve an authored T4 XAnim field with graceful fallbacks when optional slots are empty."""
    val = fields.get(field, "")
    if val:
        return val
    for alt in _ANIM_FALLBACKS.get(field, ()):
        val = fields.get(alt, "")
        if val:
            return val
    raise ValueError(f"Missing required T4 XAnim field {field!r} and fallbacks")


def _stitch_actions(first, first_dur, second, second_dur, *, fps=30.0):
    """Concatenate two XAnims into one composite clip (e.g. fire+rechamber or melee+raise)."""
    n1 = max(2, round(first_dur * fps))
    n2 = max(2, round(second_dur * fps))
    total = n1 + n2

    def sample_part(action, n, rot):
        out = {}
        t = np.linspace(0, max(0, action.frame_count - 1), n)
        tracks = action.rotations if rot else action.translations
        for name, track in tracks.items():
            if len(track.frames) == 1:
                vals = np.repeat(track.values[:1], n, axis=0)
            else:
                vals = np.array([np.interp(t, track.frames, c) for c in track.values.T]).T
                if rot:
                    vals /= np.maximum(np.linalg.norm(vals, axis=1, keepdims=True), 1e-12)
            out[name] = vals
        return out

    def merge(rot):
        a = sample_part(first, n1, rot)
        b = sample_part(second, n2, rot)
        ident = np.array([[0., 0., 0., 1.]]) if rot else np.array([[0., 0., 0.]])
        merged = {}
        for name in set(a) | set(b):
            va = a.get(name, np.repeat(ident, n1, axis=0))
            vb = b.get(name, np.repeat(va[-1:], n2, axis=0))
            merged[name] = Track(tuple(range(total)), np.concatenate([va, vb], axis=0))
        return merged

    notes = []
    if first.frame_count > 1:
        for nm, fr in first.notes:
            notes.append((nm, min(n1 - 1, round(fr * (n1 - 1) / (first.frame_count - 1)))))
    if second.frame_count > 1:
        for nm, fr in second.notes:
            notes.append((nm, n1 + min(n2 - 1, round(fr * (n2 - 1) / (second.frame_count - 1)))))
    empty = (getattr(first, "empty_rotations", frozenset()) &
             getattr(second, "empty_rotations", frozenset()))
    return replace(first, frame_count=total, fps=fps, loop=False,
                   rotations=merge(True), translations=merge(False), notes=tuple(notes),
                   empty_rotations=empty)


def _extend_dropped_pistol_clip(action):
    """Continue a dropped pistol magazine downward past DOOM 2016's wider FOV floor.

    CoD:WaW's 65-degree FOV hid dropped pistol magazines (e.g. Colt M1911) at
    z ~= -7.8 in, where they freeze for 10-12 frames before the fresh magazine
    is raised. In DOOM 2016's 90-120 degree FOV that pause is visible on screen.
    """
    if "j_clip" not in action.translations or action.frame_count < 16:
        return action
    n = action.frame_count
    tr = action.translations["j_clip"].sample(n).copy()
    # Find a contiguous plateau of >= 4 frames where j_clip sits motionless below z <= -6 in.
    i = 0
    changed = False
    while i < n:
        if tr[i, 2] <= -6.0 and np.linalg.norm(tr[i]) >= 6.5:
            j = i + 1
            while j < n and np.linalg.norm(tr[j] - tr[i]) <= 0.25:
                j += 1
            if j - i >= 4:
                # Extrapolate along the entry drop direction (falling cleanly out of view).
                step = tr[i] - tr[max(0, i - 1)]
                if step[2] > -1.0:
                    step = np.array([tr[i, 0] * 0.3, 0.0, -5.5])
                else:
                    step = step * 1.8
                    if step[2] > -5.5:
                        step[2] = -5.5
                cur = tr[i].copy()
                for k in range(i, j):
                    if cur[2] > -38.0:
                        cur = cur + step
                        if cur[2] < -38.0:
                            cur[2] = -38.0
                    tr[k] = cur
                # Hide cleanly during the single pickup frame before the hand lifts the fresh mag.
                changed = True
            i = j
        else:
            i += 1
    if not changed:
        return action
    new_trans = dict(action.translations)
    new_trans["j_clip"] = Track(tuple(range(n)), tr)
    return replace(action, translations=new_trans)


def _motion_tree(stock_tree, actions, save):
    """Apply stock bob to the matching loaded, empty and sighted grips."""
    tree = _empty_variant(actions["idle"], actions["idle_empty"], blend_hands=True)[0]
    aliases = []
    for role, slot in (("idle", 0), ("idle_empty", 1)):
        for ads in (False, True):
            index = 2 if ads and len(stock_tree.anims) == 3 else slot
            alias = stock_tree.anims[index]
            aliases.append(replace(alias, clip=save(role, ads, alias.clip)))
    return replace(tree, anims=tuple(aliases))


def emit_models(export_roots, weapondef, folder, salt, material_map, sound_map, *, hands_model, include_intro=True):
    """Write author-layout assets and return the paths the weapon and mod register."""
    roots = tuple(export_roots)
    models = _Models.load(roots, weapondef, hands_model)
    prefix = weapondef.name.lower()
    mesh_base = "meshes/" + prefix + "/"
    anim_base = "animations/" + prefix + "/"
    fields = weapondef.fields
    materials = {m: engine_name(salt, ref) or ref for (m, use), ref in material_map.items() if use == "gun"}
    if "upgraded" in weapondef.name.lower():
        for (m, use), ref in material_map.items():
            if use == "gun" and m.endswith("#pap"):
                base_mat = m.removesuffix("#pap")
                if base_mat in materials:
                    materials[base_mat] = engine_name(salt, ref) or ref
    pickup = {materials[m].encode(): (engine_name(salt, ref) or ref).encode()
              for (m, use), ref in material_map.items() if use == "pickup" and m in materials}
    if "upgraded" in weapondef.name.lower():
        for (m, use), ref in material_map.items():
            if use == "pickup" and m.endswith("#pap"):
                base_mat = m.removesuffix("#pap")
                if base_mat in materials:
                    pickup[materials[base_mat].encode()] = (engine_name(salt, ref) or ref).encode()
    gun_path = engine_name(salt, mesh_base + "view.md6skl")
    view = convert_model(models.gun, gun_path, materials, hands=models.hands, knife=models.knife)
    world = convert_model(models.world, engine_name(salt, mesh_base + "world.md6skl"), materials)
    for name, assets in (("view", view), ("world", world)):
        _write(folder, mesh_base + name + ".bmd6model", assets.mesh)
        _write(folder, mesh_base + name + ".bmd6skl", assets.skeleton)
    colors = [[corner[3] for corner in surface.vertices] for surface in models.world.surfaces]
    _write(folder, mesh_base + "pickup.bmodel", static_model(world.mesh, pickup, surface_colors=colors))
    proj_lwo = None
    if models.projectile is not None:
        proj_mats = {s.material: (engine_name(salt, material_map[s.material, "pickup"]) or material_map[s.material, "pickup"])
                     for s in models.projectile.surfaces}
        proj_cooked = convert_model(models.projectile, engine_name(salt, mesh_base + "proj.md6skl"), proj_mats).mesh
        proj_rep = {m.encode(): m.encode() for m in proj_mats.values()}
        pcolors = [[corner[3] for corner in surface.vertices] for surface in models.projectile.surfaces]
        _write(folder, mesh_base + "proj.bmodel", static_model(proj_cooked, proj_rep, surface_colors=pcolors))
        proj_lwo = mesh_base + "proj.lwo"
    rig = ViewRig(view.skeleton, gun_path, models.gun.names, models.knife.names if models.knife else ())
    stock, hand_carrier, host = _stock_hands(resolve_local_path("DOOM_INSTALL"))
    arms = ViewHands(models.hands, stock.read(STOCK_HANDS), hand_carrier)
    torso = xanim_from_roots(roots, resolve_anim_name(fields, "adsUpAnim"))

    segmented = fields.get("segmentedReload") == "1" and bool(fields.get("reloadStartAnim")) and bool(fields.get("reloadEndAnim"))
    bolt = gunplay.is_bolt_action(weapondef)
    looping_fire = gunplay.uses_looping_cycle(weapondef)

    weapon_events, hands_events, actions = [], [], {}
    clip_frames = {}
    sounds = weapondef.notetrack_sounds()
    def save_clip(path, data, n_frames=None):
        _write(folder, path.removesuffix(".md6anim") + ".bmd6anim", data)
        if n_frames is not None:
            clip_frames[path] = n_frames
        else:
            clip_frames[path] = max(2, int(AnimBlob(parse_container(data)["blob"], ">").h["numFrames"]))

    def note_cues(notes_seq):
        return [(f, "ae_soundWeapon", sound_map[sounds[n]])
                for n, f in notes_seq if n in sounds and sounds[n] in sound_map]

    def sound_pair_ref(pair):
        return sound_map.get(pair) if any(pair) else None

    phase_paths = {}
    rests, air_visuals = {}, {}
    idle_tree = next(t for node in host.nodes if node.name == "idle" for t in node.trees if t.model_index == 0)

    def save_pair(visual, carrier, source, *, idle=None, ads=False, melee=False, knife_until=None, **kwargs):
        n, tracks = rig.tracks(source, torso, ads=ads, **kwargs)
        grips = arms.pose(n, tracks)
        save_clip(visual, rig.encode(n, source.fps, tracks, melee=melee, knife_until=knife_until), n)
        motion = hand_carrier.stationary(n, source.fps)
        if idle:
            slot = 2 if ads else int(idle == "idle_empty")
            rests[idle, ads] = {side: replace(g, shoulder=g.shoulder[:1], elbow=g.elbow[:1],
                                               wrist=g.wrist[:1], rotations=g.rotations[:1])
                                for side, g in grips.items()}
            channels = (*source.rotations.values(), *source.translations.values())
            if not any(np.any(t.values != t.values[:1]) for t in channels):
                motion = hand_carrier.moving(stock.read(idle_tree.anims[slot].clip), align_start=True)
                grips = rests[idle, ads]
            else:
                # The airborne hand borrows the stock mount with the first
                # source grip held. Freeze an animated idle on the gun too.
                rest = visual.replace(anim_base, anim_base + "motion/")
                held = {kind: {j: np.repeat(np.asarray(values[:1]), 2, axis=0) for j, values in rows.items()}
                        if not kind.startswith("const_") else rows.copy() for kind, rows in tracks.items()}
                save_clip(rest, rig.encode(2, source.fps, held), 2)
                air_visuals[visual] = rest
        save_clip(carrier, arms.solver.clip(grips, motion))


    action_table = dict(ACTIONS)
    if segmented:
        action_table["reloadinto"] = _Action("reloadStartAnim", "reloadStartTime", "reloadStartSoundPlayer")
        action_table["reloadout"] = _Action("reloadEndAnim", "reloadEndTime", "reloadEndSoundPlayer")

    for role, action in action_table.items():
        if role == "bringup_intro" and not include_intro:
            continue
        pair = weapon_sound_pair(fields, action.sound) if action.sound else ("", "")
        pair_ref = sound_pair_ref(pair)
        sprint_fields = {"sprint": "sprintLoopAnim", "sprint_in": "sprintInAnim", "sprint_out": "sprintOutAnim"}
        sprint_source = fields.get(sprint_fields[role]) if role in sprint_fields else ""
        source = xanim_from_roots(roots, sprint_source or resolve_anim_name(fields, action.field))
        idle = role if role in ("idle", "idle_empty") else None
        if action.knife:
            delay_key = "meleeChargeDelay" if role == "melee_charge" else "meleeDelay"
            dur_val = weapondef.number(action.timing) if fields.get(action.timing) else 0.7
            if dur_val <= 0:
                dur_val = 0.7
            delay_val = weapondef.number(delay_key) if fields.get(delay_key) else dur_val * 0.35
            if delay_val <= 0:
                delay_val = dur_val * 0.35
            wclass = fields.get("weaponClass", "").lower()
            raise_field = "raiseAnim" if wclass == "rocketlauncher" else (
                "quickRaiseAnim" if fields.get("quickRaiseAnim") else "raiseAnim"
            )
            post_raise = xanim_from_roots(roots, resolve_anim_name(fields, raise_field))
            if wclass == "rocketlauncher":
                raise_dur = max(0.38, min(0.55, weapondef.number("raiseTime") if fields.get("raiseTime") else 0.5))
            else:
                q_t = weapondef.number("quickRaiseTime") if fields.get("quickRaiseTime") else 0.0
                r_t = weapondef.number("raiseTime") if fields.get("raiseTime") else 0.4
                raise_dur = max(0.20, min(0.40, q_t if q_t >= 0.20 else r_t * 0.55))
            for phase, part in melee.phases(source, delay_val, dur_val):
                clip_name = phase + ("_charge" if role == "melee_charge" else "")
                carrier = anim_base + clip_name + "_hands.md6anim"
                visual = anim_base + clip_name + ".md6anim"
                knife_until = None
                interrupt_frame = 0
                if phase == "melee_out":
                    swipe_frames = part.frame_count
                    swipe_dur = max(0.05, (swipe_frames - 1) / max(1, part.fps))
                    part = _stitch_actions(part, swipe_dur, post_raise, raise_dur, fps=60.0)
                    knife_until = max(2, round(swipe_dur * 60.0))
                    interrupt_frame = max(0, min(part.frame_count - 2, knife_until + round(raise_dur * 60.0 * 0.45)))
                save_pair(visual, carrier, part, melee=True, knife_until=knife_until)
                trace_events = melee.hands_events(phase, weapon_endpoint=models.knife is not None,
                                                  interrupt_frame=interrupt_frame)
                hands_events.append(_event_block(carrier, trace_events))
                cue = note_cues(part.notes)
                if phase == "melee_into" and pair_ref:
                    cue.append((0, "ae_sound", pair_ref))
                weapon_events.append(_event_block(visual, cue))
                phase_paths.setdefault(phase, {})[role] = (carrier, visual)
            continue

        # Bolt/pump action: stitch fireAnim + rechamberAnim into shoot/shoot_again (keep lastshot short!)
        if bolt and role in ("shoot", "shoot_again"):
            rechamber = xanim_from_roots(roots, fields["rechamberAnim"])
            fire_dur = max(0.05, weapondef.number("fireTime"))
            rech_dur = max(0.1, weapondef.number("rechamberTime"))
            source = _stitch_actions(source, fire_dur, rechamber, rech_dur)

        # Pistol dropped-mag plateau continuation (e.g. Colt M1911 / Tokarev; leaves FG42 untouched).
        if role in ("reload", "reloadfromempty") and fields.get("weaponClass", "").lower() == "pistol":
            source = _extend_dropped_pistol_clip(source)

        # Segmented weapons whose reloadStartAnim includes the first shell insert (e.g. Trench Gun:
        # 56 frames = 17-frame tilt-up prep + 40-frame shell insert matching reloadAnim) must slice
        # reloadinto to the tilt-up prefix so DOOM 2016's idHands (which always enters reload before
        # exiting to reloadout) inserts exactly N shells for N missing rounds.
        trim_ratio = 1.0
        if segmented and role == "reloadinto" and fields.get("reloadStartAdd") and weapondef.integer("reloadStartAdd") > 0:
            rl_src = xanim_from_roots(roots, resolve_anim_name(fields, "reloadAnim"))
            if source.frame_count > rl_src.frame_count + 4:
                prefix_n = max(6, source.frame_count - rl_src.frame_count + 1)
                trim_ratio = (prefix_n - 1) / max(1, source.frame_count - 1)
                new_rot = {b: replace(t, frames=t.frames[:prefix_n], values=t.values[:prefix_n])
                           for b, t in source.rotations.items()}
                new_pos = {b: replace(t, frames=t.frames[:prefix_n], values=t.values[:prefix_n])
                           for b, t in source.translations.items()}
                new_notes = tuple((n, f) for n, f in source.notes if f < prefix_n)
                source = replace(source, frame_count=prefix_n, rotations=new_rot,
                                 translations=new_pos, notes=new_notes)

        frames = max(2, source.frame_count)
        span = (frames - 1) / source.fps
        if action.timing and fields.get(action.timing):
            target_duration = weapondef.number(action.timing) * trim_ratio
        else:
            target_duration = span
        if target_duration <= 0:
            if role == "reloadfromempty" and fields.get("reloadTime") and weapondef.number("reloadTime") > 0:
                target_duration = weapondef.number("reloadTime")
            elif role in ("bringup_empty", "bringup_intro") and fields.get("raiseTime") and weapondef.number("raiseTime") > 0:
                target_duration = weapondef.number("raiseTime")
            elif role == "bringdown_empty" and fields.get("dropTime") and weapondef.number("dropTime") > 0:
                target_duration = weapondef.number("dropTime")
            else:
                target_duration = max(0.05, span)
        # Both animators sample the original timeline at the same rate.
        carrier_frames = max(2, round(target_duration * source.fps) + 1)
        min_vis_frames = 8 if role == "dryfire" else 2
        carrier, hip, aim, sighted = (anim_base + role + s + ".md6anim"
                                      for s in ("_hands", "", "_ads", "_hands_ads"))
        sprint = None
        if role in sprint_fields and not sprint_source:
            offset = tuple(weapondef.number("sprintOfs" + axis) for axis in "FRU")
            rot = tuple(weapondef.number("sprintRot" + axis) for axis in "RPY")
            start = 0 if role == "sprint_in" else 1
            end = 0 if role == "sprint_out" else 1
            sprint = ((offset[0], -offset[1], offset[2]), quat_from_euler_xyz(*rot),
                      np.linspace(start, end, carrier_frames))
        save_pair(hip, carrier, source, idle=idle, sprint=sprint, min_frames=min_vis_frames)
        carrier_frames = clip_frames[carrier]
        cue = note_cues(source.notes)
        if pair_ref and role not in ("reload", "reloadfromempty", "reloadinto", "reloadout"):
            cue.append((0, "ae_sound", pair_ref))
        # Do NOT emit lastShotSoundPlayer as ae_soundWeapon on lastshot/lastshot_ads clips:
        # idAnimWeb evaluates frame-0 events on every active leaf of Lerp(shoot, lastshot, weaponLoadedBlend),
        # which fires the Garand clip ping on every non-empty round. weapon.lua triggers last_shot_event
        # strictly when a shot empties the magazine (loaded == 0).
        if role in ("shoot", "shoot_again"):
            hands_events.append(_event_block(carrier, [(0, "ae_fireWeaponRight", "")]))
        weapon_events.append(_event_block(hip, cue))
        if action.ads:
            if action.shot:
                ads_field = "adsLastShotAnim" if role == "lastshot" else "adsFireAnim"
                source_ads = xanim_from_roots(roots, resolve_anim_name(fields, ads_field))
                if bolt and role in ("shoot", "shoot_again"):
                    ads_rech_name = fields.get("adsRechamberAnim") or fields["rechamberAnim"]
                    source_ads = _stitch_actions(source_ads, max(0.05, weapondef.number("fireTime")),
                                                 xanim_from_roots(roots, ads_rech_name), max(0.1, weapondef.number("rechamberTime")))
            else:
                source_ads = source
            save_pair(aim, sighted, source_ads, idle=idle, ads=True, min_frames=min_vis_frames)
            ads_cue = note_cues(source_ads.notes)
            if pair_ref and role not in ("reload", "reloadfromempty", "reloadinto", "reloadout"):
                ads_cue.append((0, "ae_sound", pair_ref))
            weapon_events.append(_event_block(aim, ads_cue))
        if role in ("reload", "reloadfromempty"):
            add_ms = weapondef.reload_add_ms(empty=role == "reloadfromempty")
            add = add_ms / 1000
            if add <= 0:
                add = target_duration * (0.5 if segmented else 0.68)
            # idHands drives weaponLoadedBlend via a damped spring (hands_weaponLoadedBlendSpringK=500,
            # settling time ~0.25-0.32s). When reloadAddTime sits near reloadTime on a weapon whose
            # emptyIdleAnim hides a part (e.g. M7 Launcher tag_grenade), firing ae_reloadWeaponRight
            # right before reload->idle lets idle begin while weaponLoadedBlend is still > 0, visibly
            # yanking the part off and back on. Reserve >= 0.38s before exit so the spring settles to 0.
            has_distinct_empty_idle = bool(fields.get("emptyIdleAnim")) and fields.get("emptyIdleAnim") != fields.get("idleAnim")
            if not segmented and has_distinct_empty_idle and target_duration > 0.6:
                add = min(add, max(target_duration * 0.55, target_duration - 0.38))
            # Reserve margin ahead of the end-relative exit blend so ae_reloadWeaponRight
            # always fires before the state exits (fixes .357, M7, M1 Garand, Arisaka, PaP DB).
            max_ev_frame = max(1, carrier_frames - (5 if segmented else 3))
            frame = min(max_ev_frame, max(1 if carrier_frames > 2 else 0, round(add * (carrier_frames - 1) / target_duration)))
            cues = [(frame, "ae_reloadWeaponRight", "")]
            if pair_ref:
                cues.insert(0, (1 if carrier_frames > 2 else 0, "ae_sound", pair_ref))
            hands_events.append(_event_block(carrier, cues))
        elif role == "reloadinto":
            if pair_ref:
                hands_events.append(_event_block(carrier, [(1 if carrier_frames > 2 else 0, "ae_sound", pair_ref)]))
        elif role == "reloadout" and pair_ref:
            hands_events.append(_event_block(carrier, [(0, "ae_sound", pair_ref)]))
        if role in ("bringup", "bringup_empty", "bringup_intro"):
            hands_events.append(_event_block(carrier, [(0, "ae_equipNextWeaponRight", ""),
                                                       (min(8, carrier_frames - 1), "ae_setInterruptible", 1)]))
        loop_flag = action.loop or (segmented and role == "reload")
        rate = (carrier_frames - 1) / (source.fps * target_duration) if action.timing else 1.
        actions[role] = _trees((carrier, hip, aim), rate, loop_flag, allow_zoom=action.ads, visual_rate=rate,
                               hands_ads=sighted if action.ads else None)

    for phase, paths in phase_paths.items():
        actions[phase] = melee.selected_trees(paths["melee"], paths["melee_charge"])
    cycle_aliases, cycle_hands = [], []
    if looping_fire:
        is_gas = fields.get("weaponType", "").lower() == "gas"
        idle_src = xanim_from_roots(roots, resolve_anim_name(fields, "idleAnim")) if is_gas else None
        for field, name, ads in (("fireAnim", "shoot_cycle", False), ("adsFireAnim", "shoot_cycle_ads", True)):
            source = xanim_from_roots(roots, resolve_anim_name(fields, field))
            if is_gas and idle_src is not None:
                # Damp choppy per-shot recoil bounce toward idle so holding fire produces a
                # smooth continuous pressurized nozzle hold instead of a repeating jolt loop.
                n_f = max(2, source.frame_count)
                new_rot = {}
                for b, tr in source.rotations.items():
                    vs = tr.sample(n_f).copy()
                    if b in idle_src.rotations:
                        ref = idle_src.rotations[b].sample(1)[0]
                        dots = np.sum(vs * ref[None, :], axis=1, keepdims=True)
                        vs = np.where(dots < 0, -vs, vs)
                        vs = ref[None, :] * 0.78 + vs * 0.22
                        vs /= np.maximum(np.linalg.norm(vs, axis=1, keepdims=True), 1e-12)
                    new_rot[b] = Track(tuple(range(n_f)), vs)
                new_pos = {}
                for b, tr in source.translations.items():
                    vs = tr.sample(n_f).copy()
                    if b in idle_src.translations:
                        ref = idle_src.translations[b].sample(1)[0]
                        vs = ref[None, :] * 0.78 + vs * 0.22
                    new_pos[b] = Track(tuple(range(n_f)), vs)
                source = replace(source, frame_count=n_f, rotations=new_rot, translations=new_pos)
            clip_sz = max(1, min(125, weapondef.integer("clipSize")))
            fire_dt = 0.10 if is_gas else weapondef.number("fireTime")
            cycle, frames, rate = fire_cycle.repeat_action(source, fire_dt, clip_sz)
            clip = anim_base + name + ".md6anim"
            carrier = anim_base + ("shoot_cycle_hands_ads" if ads else "shoot_cycle_hands") + ".md6anim"
            save_pair(clip, carrier, cycle, ads=ads)
            cycle_hands.append(wh.HandsAliasSpec(carrier, "WRAP_REPEAT", rate))
            if not ads:
                events = [(frame, "ae_fireWeaponRight", "") for frame in frames]
                events.extend((frame, "ae_soundWeapon", sound_map[sounds[note]])
                              for note, frame in cycle.notes if note in sounds and sounds[note] in sound_map)
                weapon_events.append(_event_block(clip, events))
            cycle_aliases.append(wh.HandsAliasSpec(clip, "WRAP_REPEAT", rate))
    view_ref, world_ref = mesh_base + "view.md6", mesh_base + "world.md6"
    hands_ref, third_ref = mesh_base + "hands.md6", mesh_base + "body.md6"
    # idHands samples the named weapon-model alias to derive shootAnimRate.
    shot_alias = ("shoot", cycle_aliases[0].clip if cycle_aliases else anim_base + "shoot.md6anim")
    for model, ref, mesh, events, aliases in (
        (models.gun, view_ref, "view", "".join(weapon_events), [shot_alias]),
        (models.world, world_ref, "world", "", []),
    ):
        fx_joints = tuple(joint for joint in model.names
                          if joint in ("tag_flash", "tag_brass", "tag_fx", "tag_fx_1",
                                       "j_bulb_1", "j_bulb_2", "j_bulb_3"))
        contact = None
        if mesh == "view" and models.knife is not None:
            fx_joints += ("melee_impact",)
            contact = (models.hands.names[0], melee.native_reach(stock, melee.COOP_RIFLE))
        _write(folder, ref + ".decl", _md6(mesh_base + mesh + ".md6mesh", events, aliases,
                                           fx_joints=fx_joints, contact=contact))
    _write(folder, hands_ref + ".decl", wh.hands_prop_md6def(view_ref, trans=hand_carrier.mount_t,
                                                             rot=hand_carrier.mount_q, events_body="".join(hands_events)))
    _write(folder, third_ref + ".decl", wh.third_person_prop_md6def(world_ref))
    subweb = "waw_" + prefix
    web_path = wh.hands_subweb_path(subweb)
    idle_weapon = _empty_variant(actions["idle"], actions["idle_empty"])[1]
    held_weapon = replace(idle_weapon, anims=tuple(replace(a, clip=air_visuals.get(a.clip, a.clip))
                                                   for a in idle_weapon.anims))
    for node in host.nodes:
        if node.name not in {"jump", "fall", "fall_loop", "land_sm", "land_med", "land_lg"}:
            continue
        tree = next(tree for tree in node.trees if tree.model_index == 0)

        def save_motion(role, ads, source):
            suffix = "_hands_ads" if ads else "_hands"
            path = f"{anim_base}motion/{node.name}_{role}{suffix}.md6anim"
            motion = hand_carrier.moving(stock.read(source))
            save_clip(path, arms.solver.clip(rests[role, ads], motion))
            return path

        actions[node.name] = (_motion_tree(tree, actions, save_motion), held_weapon)
    native = {"custom", "dh_flag", "throw", "throw_into"}
    reduced = replace(host, nodes=tuple(n for n in host.nodes if n.name not in native))
    nodes = _web_nodes(reduced, actions, segmented=segmented, include_intro=include_intro, blend_hands=True)
    nodes, extras, _ = wh.complete_from_host(
        nodes, host, host_weapon_model="zion/objects/weapons/assaultrifles/heavy_ar.md6")
    for node in nodes:
        if node.name in native:
            for tree in node.trees:
                for alias in tree.anims:
                    if alias.clip not in clip_frames:
                        clip_frames[alias.clip] = AnimBlob(parse_container(stock.read(alias.clip))["blob"], ">").h["numFrames"]
    if cycle_aliases:
        nodes = fire_cycle.append_states(nodes, cycle_aliases, cycle_hands, _edge)
    nodes = _clamp_edge_frames(nodes, clip_frames)
    _write(folder, web_path, wh.hands_subweb_decl(subweb, view_ref, nodes, extra_models=extras))
    return {"view": view_ref, "world": world_ref, "pickup": mesh_base + "pickup.lwo",
            "projectile_model": proj_lwo, "subweb": subweb,
            "hands_subwebs": [web_path], "attachment_tags": [hands_ref, third_ref], "animation_events": [hands_ref]}
