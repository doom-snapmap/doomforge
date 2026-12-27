"""PC T4 level import. Keep authored local models separate from the static shell."""
from collections import Counter, defaultdict
from dataclasses import replace
import re

import numpy as np

from mounts.sdk.core.world import (Acoustics, Ambient, Anchor, Behavior, Collision, Frame,
                                  Light, Model, Probe, Speaker, World)
from . import sound, world_fx, world_material
from . import world_geometry as geo
from .exports import zone_exports
from .read import fastfile, world_ff
from .read.iwd import IwdMount
from .read.material import read_material
from .read.sound import SoundZone


def _xyz(text):
    x, y, z = map(float, text.split())
    return np.array([x, y, z])


def _origin(e):
    return _xyz(e.get("origin", "0 0 0"))


def _lights(world, scale, bounds=None):
    """ComPrimaryLight includes entity intensity already. pl# joins the two lists."""
    del bounds
    linked = {int(e["pl#"]): e for e in world.entities if e["classname"] == "light" and "pl#" in e}
    for i, light in enumerate(world.lights):
        if light["type"] not in (2, 3):
            continue  # null and directional sky source
        ent = linked.get(i)
        if ent is not None and not np.allclose(_origin(ent), light["origin"], atol=.1):
            raise ValueError(f"Unmatched primary light {i}")
        radius = float(light["radius"])*scale
        projection = ()
        if light["type"] == 2 and light["outer"] > 0:
            direction = -light["direction"].astype(float)
            right = np.cross(direction, np.eye(3)[abs(direction).argmin()])
            right /= np.linalg.norm(right)
            width = radius*np.tan(np.arccos(float(light["outer"])))
            projection = tuple(map(tuple, (direction*radius, right*width, np.cross(right, direction)*width)))
        is_fire = ent is not None and "fire" in ent.get("targetname", "").lower()
        # Disable grazing VSM shadows on ceiling-flush indoor bounce fill spots; keep shadows on hero and fire lights.
        ceiling_fill = (ent is None and light["type"] == 2 and float(light["direction"][2]) > 0.80)
        shadows = bool(light["shadow"]) and not ceiling_fill
        material = "lights/fire_light_01" if is_fire else ("lights/gaus" if not projection else "")
        intensity = 2.5 if is_fire else 1.35
        yield Light(f"primary_{i}", tuple(light["origin"]*scale), (radius,)*3,
                    tuple(light["color"]), shadows=shadows, projection=projection,
                    intensity=intensity, material=material)
    for i, e in enumerate(world.entities):
        if e["classname"] == "light" and "pl#" not in e:
            color = _xyz(e.get("_color", "1 1 1"))*float(e.get("intensity", 1))
            is_fire = "fire" in e.get("targetname", "").lower()
            yield Light(f"light_{i}", tuple(_origin(e)*scale), (float(e["radius"])*scale,)*3, tuple(color),
                        intensity=2.5 if is_fire else 1.35,
                        material="lights/fire_light_01" if is_fire else "lights/gaus")


def _anchors(rows, floors, scale):
    """Land on the first upward trace below each SP, Zombies or MP start."""
    a, b, c = floors.astype(float).transpose(1, 0, 2)
    u, v = b-a, c-a
    area = u[:, 0]*v[:, 1]-u[:, 1]*v[:, 0]
    for i, e in enumerate(rows):
        if not (e["classname"].startswith(("info_player_start", "info_player_deathmatch", "mp_tdm_spawn"))
                or (e["classname"] == "script_struct" and e.get("targetname") in
                    ("initial_spawn_points", "player_spawn", "player_spawn_points"))):
            continue
        x, y, z = _origin(e)*scale
        s = ((x-a[:, 0])*v[:, 1] - (y-a[:, 1])*v[:, 0])/area
        t = (u[:, 0]*(y-a[:, 1])-u[:, 1]*(x-a[:, 0]))/area
        h = a[:, 2]+s*u[:, 2]+t*v[:, 2]
        under = h[(s >= -1e-6) & (t >= -1e-6) & (s+t <= 1.000001) & (h <= z+2)]
        if not len(under) or z-under.max() > 96*scale:
            raise ValueError(f"Unsupported T4 spawn at {e['origin']}")
        yield Anchor(f"spawn_{i}", (x, y, float(under.max())+2), _xyz(e.get("angles", "0 0 0"))[1])


def _build_irradiance_field(bsp_surfaces, fallback):
    """Build a multi-resolution spatial lookup of baked BSP lightmap irradiance for placed XModels."""
    pts = [s.positions for s in bsp_surfaces if s.irradiance is not None and len(s.positions)]
    vals = [s.irradiance for s in bsp_surfaces if s.irradiance is not None and len(s.positions)]
    if not pts:
        base = np.asarray(fallback, dtype=np.float32)
        return lambda xyz, nrm: np.broadcast_to(base, (len(xyz), 3)).copy()
    all_p = np.vstack(pts).astype(np.float32)
    all_v = np.vstack(vals).astype(np.float32)
    fine, coarse = {}, {}
    for step, table in ((72.0, fine), (288.0, coarse)):
        keys = np.floor(all_p / step).astype(np.int32)
        uniq, inv = np.unique(keys, axis=0, return_inverse=True)
        counts = np.bincount(inv, minlength=len(uniq)).astype(np.float32)[:, None]
        sums = np.zeros((len(uniq), 3), dtype=np.float32)
        np.add.at(sums, inv, all_v)
        means = sums / np.maximum(1.0, counts)
        for row_k, row_v in zip(map(tuple, uniq.tolist()), means):
            table[row_k] = row_v
    global_med = np.median(all_v, axis=0).astype(np.float32)

    coarse_pts = np.asarray(list(coarse.keys()), dtype=np.float32) * 288.0 + 144.0
    coarse_vals = np.asarray(list(coarse.values()), dtype=np.float32)
    floor_irrad = np.maximum(np.asarray(fallback, dtype=np.float32), 0.042)

    def sample(xyz, nrm):
        kf = np.floor(xyz / 72.0).astype(np.int32)
        kc = np.floor(xyz / 288.0).astype(np.int32)
        out = np.empty((len(xyz), 3), dtype=np.float32)
        for idx, (f_key, c_key) in enumerate(zip(map(tuple, kf.tolist()), map(tuple, kc.tolist()))):
            v = fine.get(f_key)
            if v is None:
                v = coarse.get(c_key)
                if v is None:
                    d2 = np.sum((coarse_pts - xyz[idx]) ** 2, axis=1)
                    v = coarse_vals[int(d2.argmin())] if len(coarse_vals) else global_med
            out[idx] = v
        if nrm is not None and len(nrm) == len(xyz):
            hemi = 0.80 + 0.20 * np.clip(nrm[:, 2:3], -1.0, 1.0)
            out = out * hemi
        return np.clip(np.maximum(out, floor_irrad), 0.042, 4.0)

    return sample


def _paint_props(surfaces, sample, offset=(0., 0., 0.)):
    off = np.asarray(offset, dtype=np.float32)
    out = []
    for s in surfaces:
        if s.irradiance is not None:
            out.append(s)
        else:
            out.append(replace(s, irradiance=sample(s.positions + off, s.normals)))
    return out


def _geometry(world, load, package, scale, paint=None):
    cm, gfx = world.clip, world.gfx
    include_pclip = bool(package.get("include_playerclip", True))
    mask = geo.SOLID | geo.MONSTERCLIP | (geo.PLAYERCLIP if include_pclip else 0)
    bounds = package.get("play_bounds")
    strip_overlays = bool(package.get("strip_gamemode_overlays", True))
    stripped_targets = set()
    buy_origins = []
    if strip_overlays:
        for e in world.entities:
            cls_name = e["classname"]
            tn = e.get("targetname", "")
            tgt = e.get("target", "")
            if cls_name == "trigger_use" and tn in ("zombie_door", "zombie_debris", "weapon_upgrade"):
                if tgt:
                    stripped_targets.add(tgt)
                if tn == "weapon_upgrade":
                    buy_origins.append(_origin(e))
            elif cls_name == "trigger_use" and tn == "weapon_cabinet_use":
                buy_origins.append(_origin(e))
            elif cls_name == "script_struct" and tn == "exterior_goal" and tgt:
                stripped_targets.add(tgt)
            elif cls_name == "script_model" and tn == "explodable_barrel" and tgt:
                stripped_targets.add(tgt)
            elif cls_name == "script_brushmodel" and ("script_flag_wait" in e or tn == "flag_blocker"):
                if tn:
                    stripped_targets.add(tn)

    winding = geo.brush_faces(cm)
    s0, ac0, nc0 = geo.model_clip_channels(cm, winding, 0, include_playerclip=include_pclip)
    solid_hulls = [s0, *geo.static_clip(world, load, bounds)]
    actor_hulls = [ac0] if len(ac0) else []
    nav_hulls = [nc0] if len(nc0) else []
    switches = defaultdict(list)
    if not strip_overlays:
        for e in world.entities:
            if e["classname"] == "trigger_use" and e.get("targetname") in ("zombie_door", "zombie_debris"):
                switches[e["target"]].append(e)
    for e in world.entities:
        if "script_gameobjectname" in e or e.get("targetname") == "exploder":
            continue
        if e["classname"] == "script_brushmodel":
            if e.get("targetname") in stripped_targets or "script_flag_wait" in e:
                continue
            if e.get("targetname") not in switches:
                index = int(e["model"][1:])
                axis = geo.rotation(_xyz(e.get("angles", "0 0 0")))
                off = _origin(e)
                sb, acb, ncb = geo.model_clip_channels(cm, winding, index, include_playerclip=include_pclip)
                if len(sb):
                    solid_hulls.append(sb @ axis + off)
                if len(acb):
                    actor_hulls.append(acb @ axis + off)
                if len(ncb):
                    nav_hulls.append(ncb @ axis + off)
    solids_unscaled = geo.perimeter(np.concatenate(solid_hulls), bounds)
    actor_unscaled = geo.clip_bounds(np.concatenate(actor_hulls), bounds) if actor_hulls else np.empty((0, 3, 3))
    nav_unscaled = geo.clip_bounds(np.concatenate(nav_hulls), bounds) if nav_hulls else np.empty((0, 3, 3))
    collision = Collision.classify(
        solids_unscaled * scale,
        actor_clips=actor_unscaled * scale,
        nav_clips=nav_unscaled * scale,
    )
    if bounds:
        # The safety cap is not a level on which to place encounters.
        floors = collision.floors
        collision = replace(collision, floors=floors[floors[:, :, 2].max(1) > bounds[2]*scale+.01])
    floors_src = collision.floors.astype(np.float64) / scale
    fa, fb, fc = floors_src.transpose(1, 0, 2)
    fu, fv = fb - fa, fc - fa
    farea = fu[:, 0] * fv[:, 1] - fu[:, 1] * fv[:, 0]
    fcenters = floors_src.mean(axis=1)
    # Identify roof/ceiling triangles inside play_bounds (excluding the artificial perimeter cap at bounds[5])
    # so open-sky courtyard scatter foliage uses vista LODs while roofed interior props keep LOD 0.
    roof_tris = solids_unscaled
    if bounds:
        r_max_z = roof_tris[:, :, 2].max(axis=1)
        r_min_z = roof_tris[:, :, 2].min(axis=1)
        roof_tris = roof_tris[(r_max_z < bounds[5] - 2.0) & (r_min_z > bounds[2] + 48.0)]
    ra, rb, rc = roof_tris.astype(np.float64).transpose(1, 0, 2)
    ru, rv = rb - ra, rc - ra
    rarea = ru[:, 0] * rv[:, 1] - ru[:, 1] * rv[:, 0]
    valid_r = np.abs(rarea) > 1.e-4
    ra, ru, rv, rarea = ra[valid_r], ru[valid_r], rv[valid_r], rarea[valid_r]

    def is_roofed_interior(pt):
        if not bounds:
            return True
        x, y, z = float(pt[0]), float(pt[1]), float(pt[2])
        if not (bounds[0] <= x <= bounds[3] and bounds[1] <= y <= bounds[4] and bounds[2] <= z <= bounds[5]):
            return False
        s = ((x - fa[:, 0]) * fv[:, 1] - (y - fa[:, 1]) * fv[:, 0]) / farea
        t = (fu[:, 0] * (y - fa[:, 1]) - fu[:, 1] * (x - fa[:, 0])) / farea
        h = fa[:, 2] + s * fu[:, 2] + t * fv[:, 2]
        on_floor = ((s >= -0.06) & (t >= -0.06) & (s + t <= 1.06) & (z >= h - 32.0) & (z <= h + 240.0)).any()
        if not on_floor or not len(rarea):
            return False
        rs = ((x - ra[:, 0]) * rv[:, 1] - (y - ra[:, 1]) * rv[:, 0]) / rarea
        rt = (ru[:, 0] * (y - ra[:, 1]) - ru[:, 1] * (x - ra[:, 0])) / rarea
        rh = ra[:, 2] + rs * ru[:, 2] + rt * rv[:, 2]
        return bool(((rs >= -0.05) & (rt >= -0.05) & (rs + rt <= 1.05) & (rh > z + 20.0)).any())

    spawn = world.entities[0]
    amb_min = _xyz(spawn.get("_color", "0.5 0.5 0.5")) * float(spawn.get("ambient", 0.08))
    models = geo.bsp(gfx, paint, lights=world.lights, spawn=spawn)
    sample_irrad = _build_irradiance_field(models[0], amb_min * 0.5)
    base_draws = list(models[0])
    if buy_origins:
        def _is_buy_chalk(surf):
            if not surf.material.endswith("_chalk") or not len(surf.positions):
                return False
            s_lo, s_hi = surf.positions.min(0), surf.positions.max(0)
            return any(float(np.linalg.norm(np.maximum(0.0, np.maximum(s_lo - t, t - s_hi)))) <= 72.0
                       for t in buy_origins)
        base_draws = [s for s in base_draws if not _is_buy_chalk(s)]
    draws, movers, actions = base_draws, [], []
    model_counts = Counter(gfx.names[inst["model"]] for inst in gfx.draws)
    for e in world.entities:
        if (e["classname"] == "script_model" and "script_gameobjectname" not in e
                and e.get("targetname") != "exploder" and e.get("targetname") not in stripped_targets):
            model_counts[e["model"]] += 1
    lods_fn = getattr(load, "lods", None)

    def pick_prop_lod(nm, pt, cull=0.0):
        if not bounds or lods_fn is None or is_roofed_interior(pt):
            return 0
        lod_dists = lods_fn(nm)
        b_lo, b_hi = np.asarray(bounds[:3], dtype=np.float64), np.asarray(bounds[3:], dtype=np.float64)
        dist_box = float(np.linalg.norm(np.maximum(0.0, np.maximum(b_lo - pt, pt - b_hi))))
        dist_flr = float(np.linalg.norm(fcenters - pt, axis=1).min())
        if (cull > 0 and dist_flr * 1.5 > cull) or dist_flr * 1.5 > lod_dists[-1]:
            return None
        repeats = model_counts[nm]
        if repeats <= 6 and dist_box <= 450.0:
            eff = dist_box * 1.2
        else:
            eff = max(650.0, dist_flr) * max(1.5, float(np.sqrt(repeats)) * 0.45)
        return next((k for k, ld in enumerate(lod_dists) if eff <= ld), len(lod_dists) - 1)

    for instance in gfx.draws:
        nm = gfx.names[instance["model"]]
        pt = instance["origin"]
        chosen_lod = pick_prop_lod(nm, pt, float(instance["cull"]))
        if chosen_lod is None:
            continue
        placed = list(geo.place(load(nm, False, chosen_lod) if chosen_lod else load(nm),
                                pt, instance["axis"], instance["scale"]))
        draws.extend(_paint_props(placed, sample_irrad))

    # Join both sides of a use trigger to the same controller. A debris
    # group can pair an invisible clip brush with a separate visible prop.
    moving = defaultdict(list)
    for e in world.entities:
        kind, target = e["classname"], e.get("targetname")
        # Multiplayer objective markers exist only in their named game mode.
        if ("script_gameobjectname" in e or e.get("targetname") == "exploder"
                or target in stripped_targets or "script_flag_wait" in e):
            continue
        if kind not in ("script_brushmodel", "script_model"):
            continue
        point = _origin(e)
        axis = geo.rotation(_xyz(e.get("angles", "0 0 0")))
        if kind == "script_brushmodel":
            index = int(e["model"][1:])
            surfaces = models[index]
            trace = geo.model_clip(cm, winding, index, mask) @ axis
        else:
            chosen_lod = 0 if target in switches else pick_prop_lod(e["model"], point)
            if chosen_lod is None:
                continue
            surfaces = load(e["model"], False, chosen_lod) if chosen_lod else load(e["model"])
            trace = None
        if target in switches:
            moving[target].append((e, surfaces, trace, axis))
        else:
            placed = list(geo.place(surfaces, point, axis))
            draws.extend(_paint_props(placed, sample_irrad))
    for i, (target, triggers) in enumerate(switches.items()):
        parts = moving[target]
        origin = _origin(next(e for e, _, trace, _ in parts if trace is not None))
        local, clips = [], []
        for e, surfaces, trace, axis in parts:
            offset = _origin(e)-origin
            placed = list(geo.place(surfaces, offset, axis))
            local.extend(_paint_props(placed, sample_irrad, offset=origin))
            if trace is not None:
                clips.append(trace+offset)
        name = f"barrier_{i}"
        point = tuple(origin*scale)
        movers.append(Model(name, point, tuple(geo.merge(local, scale)), np.concatenate(clips)*scale))
        # Scripted doors slide by script_vector. Debris rises out of the
        # playable volume, taking its trace with it.
        vector = next((_xyz(e["script_vector"]) for e, *_ in parts if "script_vector" in e), None)
        if vector is None:
            top = bounds[5] if bounds else gfx.vertices["xyz"][:, 2].max()
            distance = top-origin[2]-np.min(movers[-1].clip[:, :, 2])/scale+16
            vector = np.array((0, 0, distance))
        actions.append(Behavior("door", name, dict(entity=name, closed=point, open_offset=tuple(vector*scale),
                                                   duration=1., hold_time=False)))
        prompt = "Use door" if triggers[0]["targetname"] == "zombie_door" else "Clear debris"
        for j, trigger in enumerate(triggers):
            actions.append(Behavior("interactable", f"use_{i}_{j}", dict(
                at=tuple(_origin(trigger)*scale), reach=96*scale, prompt=prompt, open_door=name)))
    return tuple(geo.merge(draws, scale)), collision, tuple(movers), actions


def _cluster_probes(points, bounds, scale):
    kept = []
    for pt in points:
        px, py, pz = map(float, pt)
        if bounds:
            x0, y0, z0, x1, y1, z1 = bounds
            if not (x0 - 160.0 <= px <= x1 + 160.0 and y0 - 160.0 <= py <= y1 + 160.0
                    and z0 - 120.0 <= pz <= z1 + 160.0):
                continue
        if any(abs(pz - kz) < 120.0 and (px - kx) ** 2 + (py - ky) ** 2 < 340.0 ** 2 for kx, ky, kz in kept):
            continue
        kept.append((px, py, pz))
    if not kept and len(points):
        px, py, pz = map(float, points[0])
        kept.append((px, py, pz))
    return tuple(Probe(f"probe_{i}", (px * scale, py * scale, pz * scale),
                       (340 * scale, 340 * scale, 170 * scale))
                 for i, (px, py, pz) in enumerate(kept, 1))


def _audio(world, scale, mount, zones, roots, unit, actions, bounds=None):
    loops, intervals, radios = [], [], []
    for e in world.entities:
        label = e.get("script_label")
        alias = e.get("script_sound")
        if label in ("looper", "line_emitter", "random") and alias:
            pt = _origin(e)
            if bounds:
                x0, y0, _, x1, y1, _ = bounds
                if pt[0] < x0 - 650.0 or pt[0] > x1 + 650.0 or pt[1] < y0 - 650.0 or pt[1] > y1 + 650.0:
                    continue
            if label == "random":
                intervals.append((tuple(pt * scale), alias, float(e["script_wait_min"]), float(e["script_wait_max"])))
            else:
                loops.append((pt, alias))
    songs = re.findall(r'\badd_song\(\s*"([^"]+)"', world.ambient_script)
    for e in world.entities:
        if e.get("targetname") == "kzmb" and songs:
            radios.append(tuple(_origin(e) * scale))
    aliases = ({alias for _, alias in loops} | {alias for _, alias, _, _ in intervals}
               | (set(songs) if radios else set()))
    if not aliases:
        return ()
    sources = []
    for zone, root in zip(reversed(zones), roots, strict=True):
        src = SoundZone.from_export(fastfile.read_fastfile(zone).payload, root)
        sources.append((src, root))
        if all(any(k in s for s, _ in sources) for k in aliases):
            break
    refs = sound.write_sounds(sources, mount, aliases, unit.folder, unit.salt, unit=unit,
                              distance_scale=scale, spatial_aliases=aliases)

    def dist_pair(alias):
        src = next(s for s, _ in sources if alias in s)
        near, far = src.resolve(alias)[0].distance
        return float(near * scale), float(far * scale)

    # Merge overlapping continuous loop emitters sharing the same alias to preserve NETWORK entity headroom.
    clustered_loops = []
    by_alias = defaultdict(list)
    for pt, alias in loops:
        by_alias[alias].append(pt)
    for alias in sorted(by_alias):
        group = []
        for pt in by_alias[alias]:
            if any(float(np.linalg.norm(pt - g)) < 260.0 for g in group):
                continue
            group.append(pt)
        near, far = dist_pair(alias)
        for pt in group:
            name = f"emitter_{len(clustered_loops)}"
            clustered_loops.append(Speaker(name, tuple(pt * scale), refs[alias], near=near, far=far, triggered=False))

    # Drive random ambient one-shots and radio tracks directly through audio.play_at with zero idSpeaker entities.
    for idx, (point, alias, low, high) in enumerate(intervals):
        near, far = dist_pair(alias)
        actions.append(Behavior("ambient_interval", f"ambient_{idx}", dict(
            shader=refs[alias], at=point, near=near, far=far, low=low, high=high)))
    for idx, point in enumerate(radios):
        track_specs = []
        for alias in songs:
            near, far = dist_pair(alias)
            track_specs.append(dict(shader=refs[alias], near=near, far=far))
        actions.append(Behavior("interactable", f"radio_{idx}", dict(
            at=point, reach=96 * scale, prompt="Tune radio", radio_tracks=track_specs)))
    return tuple(clustered_loops)


def read_world(install, zones, package, unit):
    world = world_ff.read_world(install, zones[-1])
    roots = zone_exports(install, zones)
    mount = IwdMount(install, package.get("language", "english"))
    scale = float(package.get("scale", 1))
    load = geo.model_reader(roots)
    layered = {}

    def paint(gfx, draws):
        for look in world_material.bake_layers(gfx, draws, mount, roots, package.get("play_bounds")):
            layered[look.name] = look

    draws, collision, movers, actions = _geometry(world, load, package, scale, paint)
    sky = world_material.sky(world, mount, roots, load)
    bounds = package.get("play_bounds")
    if bounds:
        dome_center = tuple(0.5 * (np.asarray(bounds[:3], dtype=np.float64) + np.asarray(bounds[3:], dtype=np.float64)) * scale)
    else:
        dome_center = tuple(0.5 * (collision.solids.min((0, 1)) + collision.solids.max((0, 1))))
    dome_radius = 5400.0
    trimmed_draws = []
    for s in draws:
        if s.material == sky.name:
            continue
        ts = geo.trim_vista(s, dome_center, dome_radius - 120.0)
        if ts is not None:
            trimmed_draws.append(ts)
    trimmed_draws.append(geo.sky_dome(sky.name, dome_center, radius=dome_radius))
    draws = tuple(trimmed_draws)
    movers = tuple(replace(m, surfaces=tuple(s for s in m.surfaces if s.material != sky.name)) for m in movers)
    raw_names = ({s.material for s in draws} | {s.material for m in movers for s in m.surfaces}) - {sky.name}
    hidden = set()
    for nm in raw_names:
        rname = "generated/_" + nm[1:] if nm.startswith("*") else nm
        meta = read_material(roots, rname)
        if meta.get("cameraRegion") == "none" or meta.get("techniqueSet") in ("wc_tools", "mc_tools"):
            hidden.add(nm)
    if hidden:
        draws = tuple(s for s in draws if s.material not in hidden)
        movers = tuple(replace(m, surfaces=tuple(s for s in m.surfaces if s.material not in hidden)) for m in movers)
    names = raw_names - hidden
    layer_count = sum(k.startswith("*") for k in layered if k in names)
    layered.update((s.name, s) for s in world_material.looks(names-layered.keys(), mount, roots))
    looks = tuple(layered[name] for name in sorted(names))
    decal_names = set()
    for lk in looks:
        rname = "generated/_" + lk.name[1:] if lk.name.startswith("*") else lk.name
        if world_material.is_coplanar_decal(lk.name, read_material(roots, rname), lk.blend):
            decal_names.add(lk.name)
    if decal_names:
        bias = 0.15 * scale
        draws = tuple(geo.offset_decal(s, bias) if s.material in decal_names else s for s in draws)
        movers = tuple(replace(m, surfaces=tuple(geo.offset_decal(s, bias) if s.material in decal_names else s
                                                 for s in m.surfaces)) for m in movers)
    base_lights = tuple(_lights(world, scale, bounds))
    fog = world_fx.compile_world_fog(zones, world, mount, scale)
    emitters, fx_lights = world_fx.compile_world_fx(
        zones, roots, mount, world.name, world.clip.kind == 12, package, scale, unit, base_lights
    )
    lights = base_lights + fx_lights
    anchors = tuple(_anchors(world.entities, collision.floors, scale))
    probes = _cluster_probes(world.gfx.probes[1:], bounds, scale)
    speakers = _audio(world, scale, mount, zones, roots, unit, actions, bounds)
    spawn = world.entities[0]
    # Fold the diffuse sky component into the SH and probe fits. Direct
    # local sources retain their native spot cones and shadow settings.
    fraction = float(spawn.get("diffusefraction", 0))
    sun = tuple((tuple(l["direction"]), tuple(l["color"]*fraction))
                for l in world.lights if l["type"] == 1)
    ambient = Ambient(minimum=tuple(_xyz(spawn["_color"])*float(spawn["ambient"])),
                      reflectance=float(spawn.get("bouncefraction", .24)), directional=sun)
    extents = np.vstack([*(s.positions.min(0) for s in draws), *(s.positions.max(0) for s in draws),
                         *[p.origin for p in (*speakers, *lights, *anchors, *probes, *emitters)],
                         collision.solids.min((0, 1)), collision.solids.max((0, 1))])
    frame = Frame(tuple(np.r_[extents.min(0)-32, extents.max(0)+32]), scale=scale)
    evidence = dict(static_instances=len(world.gfx.draws), source_surfaces=len(world.gfx.surfaces),
                    collision_instances=len(world.clip.props), primary_lights=len(world.lights),
                    sky_image=world.gfx.sky, layered_materials=layer_count,
                    cutout_materials=sum(s.cutout and s.blend == "opaque" for s in looks),
                    translucent_materials=sum(s.blend in ("alpha", "add") for s in looks),
                    fx_emitters=len(emitters), fx_lights=len(fx_lights),
                    texels=sum(int(np.prod(s.diffuse.shape[:2])) for s in looks))
    return World(frame, draws, collision, looks, sky=sky, fog=fog, acoustics=Acoustics(), ambient=ambient,
                 lights=lights, probes=probes, anchors=anchors, models=movers,
                 speakers=speakers, emitters=emitters, behaviors=tuple(actions), evidence=evidence)
