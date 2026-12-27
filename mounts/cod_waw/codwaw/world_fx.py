"""Compile placed CoD:WaW createfx world emitters and companion fire lights into DOOM 2016."""

from __future__ import annotations

import hashlib
import math
import re

import numpy as np

from mounts.cod_waw.codwaw import world_geometry as geo
from mounts.cod_waw.codwaw.effects import (
    _INCH,
    _array,
    _axis,
    _curve,
    _decl,
    _image_path,
    _is_distortion_material,
    _parm,
    _particle_pixels,
)
from mounts.cod_waw.codwaw.read import fastfile, world_ff
from mounts.cod_waw.codwaw.read.fx import weapon_effects
from mounts.cod_waw.codwaw.read.iwi import parse_iwi, parse_iwi_cubemap
from mounts.cod_waw.codwaw.read.material import read_material
from mounts.sdk.core.world import Emitter, Fog, Light
from mounts.sdk.doom2016.effects.materials import particle_base_lines, particle_program_lines
from mounts.sdk.doom2016.image.fximages import cook_rgba


_LOADFX_RE = re.compile(
    r'level\._effect\[\s*"([^"]+)"\s*\]\s*=\s*loadfx\s*\(\s*"([^"]+)"\s*\)',
    re.IGNORECASE,
)
_CREATE_SPLIT = "ent = maps\\_utility::"
_CREATE_FN_RE = re.compile(r'(create(?:Oneshot|Loop)Effect)\(\s*"([^"]+)"\s*\)')
_VEC_RE_CACHE = {
    k: re.compile(rf'\[\s*"{k}"\s*\]\s*=\s*\(\s*([^)]+)\s*\)')
    for k in ("origin", "angles")
}
_DELAY_RE = re.compile(r'\[\s*"delay"\s*\]\s*=\s*([-+0-9.eE]+)')
_DVAR_FOG_RE = re.compile(r'setdvar\s*\(\s*"(scr_fog_[a-z_]+)"\s*,\s*"?([-+0-9.eE]+)"?\s*\)', re.IGNORECASE)
_ASSIGN_NUM_RE = re.compile(
    r'\b(start_dist|halfway_dist|halfway_height|base_height|red|green|blue)\s*=\s*([-+0-9.eE]+)\s*;'
)
_SKIP_PARTICLE = "__skip__"


def _stock_doom_particle(fxid: str, fx_path: str) -> str | None:
    """Map fire, smoke, ember, spark, and rolling fog FX to DOOM 2016 volumetric particles."""
    key = fxid.lower()
    path = fx_path.lower()
    if any(tok in key or tok in path for tok in ("god_ray", "light_ceiling", "ray_ceiling")):
        return None
    if any(tok in path for tok in ("env/water/", "env/foliage/")) or "dust_motes" in key:
        return None
    # Match only pure dynamic-light FX (fx_dlight_*); do not match *_ndlight ("no dlight") fire definitions.
    if key.startswith("dlight") or "/fx_dlight" in path:
        return None
    # Faint indoor air-fill cards are superseded by compiled volumetric globalfog; never spawn localized smoke/fire.
    if "room_fill" in key or "smoke_fill_indoor" in path or "hallway_faint" in key:
        return _SKIP_PARTICLE
    if "ember" in key or "ash" in key or "fire_motes" in path:
        return "generic/fire/embers_constant_s" if "small" in key else "env/fire/embers_area_med_01"
    if "env/fire/" in path or "fire" in key:
        if any(tok in key for tok in ("distant", "wall", "100_100", "bookcase", "large")):
            return "env/fire/gasline_fire_large"
        if any(tok in key for tok in ("window", "50_100", "static_blk_smk")):
            return "missions/hell/fire_torch_m_nowind"
        if any(tok in key for tok in ("column_creep_sm", "static_small", "med", "md")):
            return "env/fire/fire_small_02_wide"
        return "env/fire/fire_tiny_01"
    if "env/electrical/" in path or "spark" in key:
        return "missions/foundry/electric_sparks"
    if "fog" in key or "fx_fog" in path:
        return "env/fog/fog_low_area_med_lit"
    if "env/smoke/" in path or "smk_plume" in path or "smoke" in key:
        if "plume" in key or "smk_plume" in path:
            return "env/fire/gasline_smokeplume_large"
        if any(tok in key for tok in ("bank", "wide", "xlg", "lg")):
            return "env/fog/fog_rolling_ground_large"
        return "env/smoke/smoke_wispy_smpl_slow"
    return None


def compile_world_fog(zones, world, mount, scale: float) -> Fog | None:
    """Compile _createart GSC SetVolFog / scr_fog_* settings into DOOM 2016 volumetric globalfog."""
    payload = fastfile.read_fastfile(zones[-1]).payload
    prefix = "mp/" if world.clip.kind == 12 else ""
    art = world_ff._script(payload, f"maps/createart/{prefix}{world.name}_art.gsc")
    if not art:
        return None
    dvars = {k.lower(): float(v) for k, v in _DVAR_FOG_RE.findall(art)}
    # Take the top-of-function non-splitscreen assignments before any splitscreen branch.
    head = art.split("IsSplitScreen")[0]
    assigns = {k: float(v) for k, v in _ASSIGN_NUM_RE.findall(head)}
    start_src = assigns.get("start_dist", dvars.get("scr_fog_nearplane"))
    half_src = assigns.get("halfway_dist", dvars.get("scr_fog_exp_halfplane"))
    if start_src is None or half_src is None or half_src <= 0:
        return None
    half_height_src = assigns.get("halfway_height", dvars.get("scr_fog_exp_halfheight"))
    base_height_src = assigns.get("base_height", dvars.get("scr_fog_baseheight", 0.0))
    r = assigns.get("red", dvars.get("scr_fog_red", 0.5))
    g = assigns.get("green", dvars.get("scr_fog_green", 0.5))
    b = assigns.get("blue", dvars.get("scr_fog_blue", 0.5))
    # DOOM 2016 globalfog multiplies fogColor by $transparencyLightMult (0.15) in HDR space, so linear sRGB
    # matches stock SnapMap atmospheric fog brightness (e.g. snapmap/hazy 0.21..0.24) without double-attenuation.
    srgb_lin = np.power(np.clip([r, g, b], 0.0, 1.0), 2.2)

    sky_lin = None
    if getattr(world.gfx, "sky", ""):
        try:
            cb = parse_iwi_cubemap(mount.read(f"images/{world.gfx.sky}.iwi"))
            horiz = np.concatenate([
                np.asarray(cb[face].rgba(), dtype=np.float32)[cb[face].height // 3:2 * cb[face].height // 3, :, :3]
                for face in ("px", "nx", "py", "ny") if face in cb
            ], axis=1) / 255.0
            sky_lin = np.median(np.power(horiz, 2.2), axis=(0, 1))
        except (OSError, KeyError, ValueError):
            sky_lin = None
    if sky_lin is not None:
        color_lin = 0.80 * srgb_lin + 0.20 * np.maximum(sky_lin * 2.2, srgb_lin * 0.85)
    else:
        color_lin = srgb_lin
    color = tuple(float(np.clip(c, 0.02, 1.0)) for c in color_lin)
    fog_start = round(max(0.0, float(start_src) * scale), 1)
    half_dist = max(120.0, float(half_src) * scale)
    if half_height_src is not None and half_height_src > 0:
        half_height = max(60.0, float(half_height_src) * scale)
        return Fog(
            color=color,
            start=fog_start,
            end=round(half_dist * 1.5, 1),
            scale=round(0.18 / half_dist, 6),
            height_start=round(float(base_height_src) * scale, 1),
            height_falloff=round(1.0 / half_height, 6),
            density=round(1.15 / half_dist, 6),
            max_opacity=0.90,
        )
    return Fog(
        color=color,
        start=fog_start,
        end=round(half_dist * 4.0, 1),
        scale=round(1.0 / half_dist, 6),
    )


def _write_once(unit, path: str, data: bytes | str) -> None:
    if path not in unit.files:
        unit.write(path, data)


def _sprite_material(roots, mount, unit, name: str):
    mat = read_material(roots, name)
    tex = next((t for t in mat.get("textures", ()) if t.get("name") == "colorMap"), None)
    if tex is None and mat.get("textures"):
        tex = mat["textures"][0]
    if tex is None:
        image = "_fallback_white"
        rgba = np.ones((4, 4, 4), dtype=np.float32)
    else:
        image = tex["image"]
        img = parse_iwi(mount.read(f"images/{image}.iwi")).rgba().convert("RGBA")
        rgba = np.asarray(img, dtype=np.float32) / 255.0
    state = mat["stateBits"][0]
    additive = state.get("dstBlendRgb") == "one" and state.get("srcBlendRgb") in ("one", "invdestcolor", "srcalpha")
    image_ref = f"images/{unit.key}/fx_{_image_path(image)}_{'add' if additive else 'blend'}"
    encoded_rgba, tint = _particle_pixels(rgba, additive)
    cooked, _ = cook_rgba(encoded_rgba)
    _write_once(unit, image_ref + ".bimage", cooked)

    atlas = mat.get("textureAtlas", {})
    dims = (atlas.get("columns", 1), atlas.get("rows", 1))
    sheet = dims if dims != (1, 1) else None
    soft = next((c["literal"][1] * _INCH for c in mat.get("constants", ()) if c.get("name") == "featherParms"), 0.0)
    mat_ref = f"materials/{unit.key}/fx_{_image_path(name)}"
    if additive:
        program = "softparticleadditiveblend" if soft else "particleadd"
        lines = [f"stageprogram\t{program}", *particle_base_lines(image_ref + ".tga", sheet)]
    else:
        lines = particle_program_lines(image_ref + ".tga", 0, 1, 0, 0, 0, 0, soft,
                                       (1, 1, 1), (1, 1, 1), None, sheet)
    _write_once(unit, mat_ref + ".decl", "{\n" + "\n".join(lines) + "\n}\n")
    return mat_ref, tint, additive


def _compile_stage(stage, mat_ref: str, tint: tuple[float, float, float], additive: bool, loop_delay: float):
    life, variation = stage.life
    life_s = max(0.05, (life + variation * 0.5) / 1000.0)
    var_s = variation * 0.0005
    is_cloud = stage.kind == "cloud"

    if is_cloud:
        props = {
            "material": mat_ref,
            "totalParticles": 18,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "timeOffset": max(0.0, stage.delay[0] / 1000.0),
            "particleLife": _parm(min(4.5, life_s), variance=min(1.0, var_s)),
        }
    elif stage.group == "loop":
        interval, loop_count = stage.spawn
        if interval <= 0:
            interval = 50
        if loop_count <= 0 or loop_count == 0x7FFFFFFF:
            emit_n = max(2, min(28, round(1000.0 / max(20.0, float(interval)))))
            emit_time = max(1.0, float(interval) / 1000.0)
            if interval > 1000:
                emit_n = max(2, min(12, round(life_s / (float(interval) / 1000.0)) + 1))
                emit_time = max(1.0, emit_n * (float(interval) / 1000.0))
            props = {
                "material": mat_ref,
                "totalParticles": emit_n,
                "cycles": 0,
                "spawnBunching": 1,
                "emissionTime": emit_time,
                "timeOffset": max(0.0, stage.delay[0] / 1000.0),
                "particleLife": _parm(life_s, variance=var_s),
            }
        else:
            props = {
                "material": mat_ref,
                "totalParticles": max(1, loop_count),
                "cycles": 0,
                "spawnBunching": 1,
                "emissionTime": max(0.25, (max(1, loop_count - 1)) * interval / 1000.0),
                "timeOffset": max(0.0, stage.delay[0] / 1000.0),
                "particleLife": _parm(life_s, variance=var_s),
            }
    else:
        count, random_count = stage.spawn
        burst = max(1, count + random_count)
        period = loop_delay if loop_delay > 0 else max(0.5, life_s)
        emit_time = max(life_s, period)
        total = max(1, min(24, round(emit_time / max(0.05, period)) * burst))
        props = {
            "material": mat_ref,
            "totalParticles": total,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": emit_time,
            "timeOffset": max(0.0, stage.delay[0] / 1000.0),
            "particleLife": _parm(max(life_s, period * 1.15), variance=var_s),
        }

    s: dict = {"stageName": stage.kind, "systemProperties": props}
    visual = stage.visual
    cloud_spread = 0.0
    if is_cloud and visual:
        cloud_spread = max(abs(visual[0][8]), 24.0) * _INCH * 0.55

    offsets = []
    for v_off, a_off in zip(stage.origin[::2], stage.origin[1::2]):
        offsets.append(_parm((v_off + a_off * 0.5) * _INCH, variance=abs(a_off) * _INCH * 0.5 + cloud_spread))
    s["offset"] = {"offset": _axis("offset", offsets)}

    vel = stage.velocity
    if vel:
        speed = []
        raw_means = []
        for j in range(3):
            vals = [(p[j] + p[j + 12] + 0.5 * (p[j + 3] + p[j + 15])) * 1000.0 * _INCH for p in vel]
            raw_means.append(vals[0])
            if stage.kind in ("line", "tail") and j == 0 and 0.0 < abs(vals[0]) < 0.5 and all(abs(x) < 1.e-4 for x in vals[1:]):
                vals = [math.copysign(0.5, v_item if v_item != 0.0 else vals[0]) for v_item in vals]
            elif stage.kind in ("line", "tail") and j == 0 and len(vals) == 1 and 0.0 < abs(vals[0]) < 0.5:
                vals = [math.copysign(0.5, vals[0])]
            speed.append(_curve(vals, abs(vel[0][j + 3] + vel[0][j + 15]) * 500.0 * _INCH))
        if stage.kind in ("line", "tail") and all(abs(m) < 1.e-9 for m in raw_means):
            speed[0] = _parm(0.5)
        s["direction"] = {"type": "PDIR_SPEED"}
        s["speed"] = {"speed": _axis("speed", speed)}
    elif stage.kind in ("line", "tail"):
        s["direction"] = {"type": "PDIR_SPEED"}
        s["speed"] = {"speed": _axis("speed", [_parm(0.5), _parm(0.0), _parm(0.0)])}

    if any(stage.gravity):
        base, amplitude = stage.gravity
        s["gravity"] = {
            "world": True,
            "gravity": _parm((base + amplitude * 0.5) * 800.0 * _INCH, variance=abs(amplitude) * 400.0 * _INCH),
        }

    if visual:
        first = visual[0]
        alpha_scale = 1.0 if additive else 0.72
        color = []
        for c, c_scale in zip((2, 1, 0, 3), (*tint, alpha_scale)):
            samples = [min(1.0, (p[c] + p[9 + c]) * c_scale / 510.0) for p in visual]
            if is_cloud and c == 3 and max(samples) <= 0.01:
                samples = [0.85, 0.45]
            color.append(_curve(samples, min(0.5, abs(first[9 + c] - first[c]) * c_scale / 510.0)))
        s["colorAttributes"] = {
            "baseColor": _axis("baseColor", color),
            "fadeInFraction": 0.12 if not additive else 0.05,
            "fadeOutFraction": 0.35 if not additive else 0.25,
            "entityColorBlendVal": 0,
        }
        if additive:
            s["colorAttributes"]["minShadowVal"] = 1
        s["genericParm"] = {"genericParm": {"genericParm[3]": _parm(1.0)}}

        if is_cloud:
            dims = [_parm(2.4, 1.2, 0.35)] * 3
        else:
            dims = [
                _curve(((p[c] + p[c + 9] * 0.5) * _INCH for p in visual), abs(first[c + 9]) * _INCH * 0.5)
                for c in (6, 7)
            ]
            if not (stage.flags & 0x10000000):
                dims[1] = dims[0]
            dims.append(dims[0])
        s["size"] = {"size": _axis("size", dims)}

        if stage.kind in ("line", "tail"):
            raw_len = max(max(abs(p[7]), abs(p[7] + p[16])) for p in visual) * 2.0 * _INCH
            s["orientation"] = {
                "type": "POR_AIMED",
                "segmentLength": max(4.0, raw_len),
                "orientToVelOnly": True,
            }
        elif stage.kind == "oriented":
            s["orientation"] = {"type": "POR_X"}

        if stage.rotation != (0.0, 0.0):
            s["initialRotation"] = {
                "initialAngle": _axis(
                    "initialAngle",
                    [_parm(math.degrees(stage.rotation[0] + stage.rotation[1] * 0.5),
                           variance=abs(math.degrees(stage.rotation[1] * 0.5)))],
                )
            }

    behavior, index, fps, loops, col_bits, row_bits, entries = stage.atlas
    if entries > 1:
        clock = "PANIM_TYPE_SINGLE_CYCLE" if behavior & 4 else (
            "PANIM_TYPE_SINGLE_CYCLE_RATE" if behavior & 8 and loops == 1 else "PANIM_TYPE_CYLE_RATE"
        )
        s["texAnimation"] = {
            "type": clock,
            "numColumns": 1 << col_bits,
            "numRows": 1 << row_bits,
            "startFrame": -1 if behavior & 3 == 1 else index,
            "useFrameBlending": False,
            "rate": _parm(max(1.0, float(fps))),
        }

    def magnitude(base_v, amp_v):
        return max(abs(base_v), abs(base_v + amp_v))

    off_mag = math.sqrt(sum(magnitude(v_o, a_o) ** 2 for v_o, a_o in zip(stage.origin[::2], stage.origin[1::2])))
    spd_mag = max(
        (math.sqrt(sum((magnitude(p[c], p[c + 3]) + magnitude(p[c + 12], p[c + 15])) ** 2 for c in range(3)))
         for p in stage.velocity),
        default=0.0,
    )
    rad_mag = max(
        (math.hypot(magnitude(p[6], p[15]), magnitude(p[7], p[16])) for p in visual),
        default=0.0,
    )
    life_ms = life + variation
    extent = max(
        64.0,
        math.ceil((off_mag + rad_mag + spd_mag * life_ms + magnitude(*stage.gravity) * 400.0 * (life_ms / 1000.0) ** 2) * _INCH + cloud_spread * 2.0),
    )
    s["bounds"] = {"b": {"b[0]": dict.fromkeys("xyz", -extent), "b[1]": dict.fromkeys("xyz", extent)}}
    return s


def _write_particle(unit, ref: str, stages: list[dict], duration: float = 1000.0) -> None:
    tables: list[str] = []

    def native(v):
        if not isinstance(v, dict):
            return v
        if "_samples" not in v:
            return {k: native(a) for k, a in v.items()}
        pts = list(v["_samples"])
        while len(pts) > 64:
            def deviation(i):
                (a, x), (b, y), (c, z) = pts[i - 1:i + 2]
                return abs(y - (x + (z - x) * (b - a) / (c - a)))
            pts.pop(min(range(1, len(pts) - 1), key=deviation))
        knots = ", ".join(f"{t:.9g}:{y:.9g}" for t, y in pts)
        content = "{ clamp min 0 max 1 left 0 right 1 { " + knots + " } }\n"
        digest = hashlib.sha256(content.encode("ascii")).hexdigest()[:20]
        name = f"decls/table/{unit.key}/fx_{digest}"
        if name not in tables:
            tables.append(name)
            _write_once(unit, name + ".decl", content)
        return {**{k: a for k, a in v.items() if k != "_samples"}, "tableIdx": tables.index(name)}

    converted = [native(s) for s in stages]
    fields: dict = {"maxSystemDuration": duration, "stages": _array(converted)}
    boxes = [s["bounds"]["b"] for s in stages if "bounds" in s]
    if boxes:
        fields["bounds"] = {
            "b": {
                "b[0]": {axis: min(box["b[0]"][axis] for box in boxes) for axis in "xyz"},
                "b[1]": {axis: max(box["b[1]"][axis] for box in boxes) for axis in "xyz"},
            }
        }
    if tables:
        fields["tableDecls"] = _array(tables)
    _write_once(unit, ref + ".decl", _decl(fields))


def _box_distance(pt: np.ndarray, bounds) -> float:
    if not bounds:
        return 0.0
    lo = np.asarray(bounds[:3], dtype=np.float64)
    hi = np.asarray(bounds[3:], dtype=np.float64)
    return float(np.linalg.norm(np.maximum(0.0, np.maximum(lo - pt, pt - hi))))


def compile_world_fx(zones, roots, mount, map_name: str, is_mp: bool, package: dict, scale: float,
                     unit, existing_lights: tuple[Light, ...]):
    """Parse map _fx.gsc + createfx placements into looping SnapMap particle emitters and fire lights."""
    payload = fastfile.read_fastfile(zones[-1]).payload
    prefix = "mp/" if is_mp else ""
    fx_script = world_ff._script(payload, f"maps/{prefix}{map_name}_fx.gsc")
    cfx_script = world_ff._script(payload, f"maps/createfx/{prefix}{map_name}_fx.gsc")
    if not fx_script or not cfx_script:
        return (), ()

    fx_map = {k: v for k, v in _LOADFX_RE.findall(fx_script)}
    if not fx_map:
        return (), ()

    bounds = package.get("play_bounds")
    raw_placements = []
    for block in cfx_script.split(_CREATE_SPLIT)[1:]:
        m_fn = _CREATE_FN_RE.match(block)
        if not m_fn:
            continue
        fn_name, fxid = m_fn.groups()
        if fxid not in fx_map:
            continue
        m_org = _VEC_RE_CACHE["origin"].search(block)
        if not m_org:
            continue
        org = np.array([float(x) for x in m_org.group(1).split(",")], dtype=np.float64)
        m_ang = _VEC_RE_CACHE["angles"].search(block)
        ang = np.array([float(x) for x in m_ang.group(1).split(",")], dtype=np.float64) if m_ang else np.zeros(3)
        m_del = _DELAY_RE.search(block)
        delay = float(m_del.group(1)) if m_del else 0.0
        loop_delay = delay if fn_name == "createLoopEffect" and delay > 0.0 else 0.0
        raw_placements.append((fxid, org, ang, loop_delay))

    if not raw_placements:
        return (), ()

    # Filter distant background placements and cluster tightly stacked identical ambient emitters.
    selected = []
    kept_by_fxid: dict[str, list[np.ndarray]] = {}
    for fxid, org, ang, loop_delay in raw_placements:
        dist = _box_distance(org, bounds)
        is_fire_or_spark = any(tok in fxid for tok in ("fire", "spark", "dlight"))
        is_ray = "god_ray" in fxid or "light_ceiling" in fxid
        max_dist = 1050.0 if is_fire_or_spark else (320.0 if is_ray else 450.0)
        if bounds and dist > max_dist:
            continue
        if "fog" in fxid or "smokebank" in fxid or "smoke_room" in fxid:
            min_sep = 280.0
        elif "god_ray" in fxid:
            min_sep = 80.0
        elif fxid == "fire_detail":
            min_sep = 56.0
        elif "smoke" in fxid:
            min_sep = 160.0
        else:
            min_sep = 24.0
        prev = kept_by_fxid.setdefault(fxid, [])
        if any(float(np.linalg.norm(org - p)) < min_sep for p in prev):
            continue
        prev.append(org)
        selected.append((fxid, org, ang, loop_delay))

    if not selected:
        return (), ()

    used_paths = sorted({fx_map[fxid] for fxid, *_ in selected})
    defs = weapon_effects(zones, used_paths)

    compiled_particles: dict[tuple[str, float], str] = {}
    light_only_defs: dict[str, tuple[tuple[float, float, float], float]] = {}
    sprite_cache: dict[str, tuple[str, tuple[float, float, float], bool]] = {}

    for fxid, _, _, loop_delay in selected:
        key_pair = (fxid, round(loop_delay, 3))
        if key_pair in compiled_particles or fxid in light_only_defs:
            continue
        stock_prt = _stock_doom_particle(fxid, fx_map[fxid])
        if stock_prt == _SKIP_PARTICLE:
            continue
        if stock_prt is not None:
            compiled_particles[key_pair] = stock_prt
            continue
        ed = defs.get(fx_map[fxid])
        if ed is None:
            continue
        visual_stages = []
        light_stages = []
        for stg in ed.stages:
            if stg.kind == "light" and stg.visual:
                light_stages.append(stg)
                continue
            if stg.kind not in ("billboard", "oriented", "tail", "line", "cloud") or not stg.assets:
                continue
            asset = stg.assets[0]
            if _is_distortion_material(roots, asset):
                continue
            if asset not in sprite_cache:
                sprite_cache[asset] = _sprite_material(roots, mount, unit, asset)
            mat_ref, tint, additive = sprite_cache[asset]
            visual_stages.append(_compile_stage(stg, mat_ref, tint, additive, loop_delay))
        if visual_stages:
            slug = re.sub(r"[^a-z0-9_]+", "_", fxid.lower()).strip("_")
            if loop_delay > 0:
                slug += f"_{int(round(loop_delay * 1000))}ms"
            prt_ref = f"particles/{unit.key}/fx_{slug}"
            _write_particle(unit, prt_ref, visual_stages)
            compiled_particles[key_pair] = prt_ref
        elif light_stages:
            v0 = light_stages[0].visual[0]
            rgb = tuple(min(1.0, max(0.05, (v0[c] + v0[9 + c]) / 510.0)) for c in (2, 1, 0))
            rad = max(120.0, float(v0[6] + 0.5 * v0[15]) * scale)
            light_only_defs[fxid] = (rgb, rad)

    emitters: list[Emitter] = []
    extra_lights: list[Light] = []
    fire_light_positions = [
        np.asarray(l.origin, dtype=np.float64)
        for l in existing_lights
        if l.material == "lights/fire_light_01" or (l.color[0] > 0.8 and l.color[2] < 0.25)
    ]

    fire_candidates: list[tuple[int, str, np.ndarray]] = []
    for fxid, org, ang, loop_delay in selected:
        scaled_pos = tuple(float(v) for v in org * scale)
        if fxid in light_only_defs:
            rgb, rad = light_only_defs[fxid]
            extra_lights.append(
                Light(
                    f"fx_light_{len(extra_lights)}",
                    scaled_pos,
                    (rad, rad, rad),
                    rgb,
                    shadows=False,
                    intensity=2.4,
                    material="lights/fire_light_01",
                )
            )
            fire_light_positions.append(org * scale)
            continue
        prt_ref = compiled_particles.get((fxid, round(loop_delay, 3)))
        if not prt_ref:
            continue
        # DOOM 2016 stock fire/smoke/fog particles emit along +Z at zero pitch; T4 createfx uses pitch 270 for +Z.
        eff_ang = (0.0, float(ang[1]), 0.0) if not prt_ref.startswith("particles/") else ang
        basis = tuple(tuple(float(v) for v in row) for row in geo.rotation(eff_ang))
        emitters.append(Emitter(f"fx_{len(emitters)}", scaled_pos, prt_ref, basis=basis))
        if "fire" in fxid:
            priority = 0 if fxid in ("fire_static_small", "fire_window", "fire_column_creep_sm") else (
                1 if fxid == "fire_column_creep_xsm" else 2
            )
            fire_candidates.append((priority, fxid, org * scale))

    # Give unlit fire clusters a warm flickering dynamic point light so fires illuminate walls, guns, and demons.
    fire_candidates.sort(key=lambda item: item[0])
    for priority, fxid, pos_u in fire_candidates:
        if len(extra_lights) >= 9:
            break
        if any(float(np.linalg.norm(pos_u - lp)) < 340.0 for lp in fire_light_positions):
            continue
        rad = 420.0 if priority == 0 else 320.0
        intensity = 2.35 if priority == 0 else 1.85
        origin_u = (float(pos_u[0]), float(pos_u[1]), float(pos_u[2] + 22.0))
        extra_lights.append(
            Light(
                f"fx_light_{len(extra_lights)}",
                origin_u,
                (rad, rad, rad),
                (1.0, 0.52, 0.14),
                shadows=False,
                intensity=intensity,
                material="lights/fire_light_01",
            )
        )
        fire_light_positions.append(pos_u)

    return tuple(emitters), tuple(extra_lights)
