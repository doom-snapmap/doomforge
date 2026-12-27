"""Translate the mounted weapon FX graph into per-view DOOM 2016 FX and particle decls."""

from __future__ import annotations

import math
import re
import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from mounts.cod_waw.codwaw.model import convert_model, load_model
from mounts.cod_waw.codwaw.read.fx import weapon_effects
from mounts.cod_waw.codwaw.read.iwi import parse_iwi
from mounts.cod_waw.codwaw.read.material import read_material
from mounts.sdk.core.decl.decltext import Node, fmt, quote, write
from mounts.sdk.doom2016.effects.materials import TAIL, particle_base_lines, particle_program_lines
from mounts.sdk.doom2016.image.fximages import cook_rgba
from mounts.sdk.doom2016.modfolder.authoring import author_path, engine_name
from mounts.sdk.doom2016.units import metres_to_units


_INCH = metres_to_units(0.0254)
_ROOTS = ("viewFlashEffect", "worldFlashEffect", "viewShellEjectEffect", "worldShellEjectEffect",
          "viewLastShotEjectEffect", "worldLastShotEjectEffect", "projTrailEffect", "projExplosionEffect")


def _graph(weapon, zones):
    return weapon_effects(zones, (weapon.fields.get(k, "") for k in _ROOTS))


def _model(roots, name):
    for root in roots:
        if (Path(root) / "xmodel" / (name + ".json")).is_file():
            return load_model(root, name)
    raise FileNotFoundError(f"Missing source FX XModel {name}")


def fx_model_materials(export_roots, weapondef, zones):
    from mounts.cod_waw.codwaw.impactfx import impact_graph, model_projection
    _, impact = impact_graph(weapondef, zones)
    effects = [*_graph(weapondef, zones).values(), *impact.values()]
    models = {a for e in effects for s in e.stages if s.kind == "model" for a in s.assets}
    return {(surf.material, "pickup") for n in models
            if model_projection(export_roots, n) is None for surf in _model(export_roots, n).surfaces}


def fx_sound_aliases(weapondef, zones):
    from mounts.cod_waw.codwaw.exports import zone_exports
    from mounts.cod_waw.codwaw.impactfx import impact_sounds
    roots = zone_exports(Path(zones[0]).parents[2], zones)
    impacts = {alias for event in impact_sounds(tuple(roots), weapondef.fields["impactType"]).values()
               for alias in event.values() if alias}
    return impacts | {s.asset for e in _graph(weapondef, zones).values() for s in e.stages if s.kind == "sound"}


def _write(folder, path, data):
    target = Path(folder) / path
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        target.write_bytes(data)
    else:
        target.write_text(data, encoding="ascii")


def _node(key, value):
    if isinstance(value, dict):
        return Node(key, children=[_node(k, v) for k, v in value.items()])
    if isinstance(value, bool):
        return Node(key, str(value).lower())
    if value is None:
        return Node(key, "NULL")
    return Node(key, quote(value) if isinstance(value, str) else fmt(float(value)))


def _decl(fields):
    return write(Node("", children=[_node("edit", fields)]))


def _array(items, key="item"):
    return {"num": len(items), **{f"{key}[{i}]": item for i, item in enumerate(items)}}


def _parm(start, end=None, variance=None):
    res = {"val0": start, "val1": start if end is None else end}
    if end is not None and end != start:
        res["calcType"] = "PARTICLE_CALC_PARAMETRIC_EVAL"
    if variance:
        res["variance"] = variance
    return res


def _axis(key, vals):
    return {f"{key}[{i}]": val for i, val in enumerate(vals)}


def _curve(samples, variance=0):
    points = tuple(samples)
    spread = max(points) - min(points)
    if len(points) <= 2 or spread == 0:
        return _parm(points[0], points[-1], variance)
    if all(abs(v - (points[0] + (points[-1] - points[0]) * i / (len(points) - 1))) <= max(spread * 1e-6, 1e-8)
           for i, v in enumerate(points)):
        return _parm(points[0], points[-1], variance)
    return {"val0": spread, "val1": min(points), "calcType": "PARTICLE_CALC_CURVE_GENERIC",
            "_samples": [(i / (len(points) - 1), (v - min(points)) / spread) for i, v in enumerate(points)],
            **({"variance": variance} if variance else {})}


def _particle_file(folder, ref, stages, duration):
    tables = []
    def native(v):
        if not isinstance(v, dict):
            return v
        if "_samples" not in v:
            return {k: native(a) for k, a in v.items()}
        pts = list(v["_samples"])
        # The target reads at most 64 knots. Retain the largest slope changes.
        while len(pts) > 64:
            def deviation(i):
                (a, x), (b, y), (c, z) = pts[i-1:i+2]
                return abs(y - (x + (z-x) * (b-a) / (c-a)))
            pts.pop(min(range(1, len(pts)-1), key=deviation))
        knots = ", ".join(f"{t:.9g}:{y:.9g}" for t, y in pts)
        content = "{ clamp min 0 max 1 left 0 right 1 { " + knots + " } }\n"
        name = "decls/table/weapon_fx/" + hashlib.sha256(content.encode("ascii")).hexdigest()[:20]
        if name not in tables:
            tables.append(name)
            _write(folder, name + ".decl", content)
        return {**{k: a for k, a in v.items() if k != "_samples"}, "tableIdx": tables.index(name)}
    converted = [native(s) for s in stages]
    fields = {"maxSystemDuration": duration, "stages": _array(converted)}
    boxes = [s["bounds"]["b"] for s in stages if "bounds" in s]
    if boxes:
        fields["bounds"] = {"b": {
            "b[0]": {axis: min(box["b[0]"][axis] for box in boxes) for axis in "xyz"},
            "b[1]": {axis: max(box["b[1]"][axis] for box in boxes) for axis in "xyz"},
        }}
    if tables:
        fields["tableDecls"] = _array(tables)
    _write(folder, ref + ".decl", _decl(fields))


def _image_path(source):
    return re.sub(r"[^a-z0-9_/.-]", lambda m: f"_x{ord(m[0]):02x}_", source.lower())


def _particle_pixels(rgba, additive):
    """Pack the target sprite's luminosity and coverage in red and green."""
    rgb = rgba[..., :3]
    linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
    if additive:
        # T4 additive particle shaders (e.g. effect_zfeather_add on fxt_fx_raygun_ring,
        # fxt_smk_gen_add) modulate RGB by the texture's alpha mask before adding.
        # Premultiplying here is a no-op for alpha=1 textures and eliminates solid
        # glowing squares on alpha-masked additive sprites.
        linear = linear * rgba[..., 3:4]
    brightness = linear.max(axis=2)
    # A CPU particle samples one luminosity channel. Retain the best constant
    # RGB tint under a per-pixel least squares fit, weighted by coverage.
    coverage = np.ones_like(brightness) if additive else rgba[..., 3]
    weight = brightness * coverage ** 2
    energy = np.sum(brightness * weight, dtype=np.float64)
    tint = np.sum(linear * weight[..., None], axis=(0, 1), dtype=np.float64) / energy if energy else np.ones(3)
    native = np.stack((brightness, coverage, np.zeros_like(coverage)), axis=2)
    encoded = np.where(native <= .0031308, native * 12.92, 1.055 * native ** (1 / 2.4) - .055)
    return np.dstack((encoded, np.ones_like(coverage))), tuple(float(x) for x in tint)


@dataclass(frozen=True)
class _SpriteMaterial:
    ref: str
    tint: tuple[float, float, float]
    emissive_flash: bool = False
    additive: bool = False


def _is_distortion_material(roots, name):
    """T4 distortion_* techniques store screen-refraction normal maps, not color sprites."""
    mat = read_material(roots, name)
    tech = str(mat.get("techniqueSet") or "").lower()
    return tech.startswith("distortion")


def _sprite(roots, iwd, folder, name, *, tracer=False, muzzle=False):
    mat = read_material(roots, name)
    tex = next((t for t in mat.get("textures", ()) if t.get("name") == "colorMap"), None)
    if tex is None and mat.get("textures"):
        tex = mat["textures"][0]
    if tex is None:
        image = "_fallback_white"
        image_data = None
    else:
        image = tex["image"]
        image_data = parse_iwi(iwd.read("images/" + image + ".iwi")).rgba().convert("RGBA")
    state = mat["stateBits"][0]
    # Treat pure additive ("one","one"), screen-additive ("invdestcolor","one", e.g.
    # gfx_fxt_light_glow), and alpha-additive ("srcalpha","one") as additive so
    # opaque-alpha glow sprites never render as solid blended squares.
    additive = state["dstBlendRgb"] == "one" and state["srcBlendRgb"] in ("one", "invdestcolor", "srcalpha")
    image_ref = "images/fx/" + _image_path(image)
    rgba = np.ones((4, 4, 4), dtype=np.float32) if image_data is None else np.asarray(image_data, dtype=np.float32) / 255.
    tint = (1., 1., 1.)
    if not tracer:
        image_ref += "_add" if additive else "_blend"
        rgba, tint = _particle_pixels(rgba, additive)
    data, _ = cook_rgba(rgba)
    _write(folder, image_ref + ".bimage", data)
    atlas = mat.get("textureAtlas", {})
    dims = (atlas.get("columns", 1), atlas.get("rows", 1))
    ref = "materials/fx/" + name
    if tracer:
        _write(folder, ref + ".decl", '{\nstageprogram\tbasicadd\ntransmap\t"' + image_ref +
               '.tga"\nfactor\t1.000000\n' + TAIL + '}\n')
        return _SpriteMaterial(ref, tint)
    sheet = dims if dims != (1, 1) else None
    soft = next((c["literal"][1] * _INCH for c in mat["constants"] if c["name"] == "featherParms"), 0.)
    if muzzle and additive:
        # The native additive particle program keeps the RGB contribution and
        # writes zero destination attenuation. Its first generic vertex field
        # supplies the same flash gain as the stock assault rifle.
        ref += "_muzzle"
        lines = ['stageprogram\t"particle/add"', "transparencylightmult\t2",
                 *particle_base_lines(image_ref + ".tga", sheet)]
    elif additive:
        program = "softparticleadditiveblend" if soft else "particleadd"
        lines = [f"stageprogram\t{program}", *particle_base_lines(image_ref + ".tga", sheet)]
    else:
        lines = particle_program_lines(image_ref + ".tga", 0, 1, 0, 0, 0, 0, soft,
                                      (1, 1, 1), (1, 1, 1), None, sheet)
    _write(folder, ref + ".decl", "{\n" + "\n".join(lines) + "\n}\n")
    return _SpriteMaterial(ref, tint, muzzle and additive, additive)


_MODEL_MAX_PARTICLES: dict[str, int] = {}


def _shell(roots, folder, salt, name, materials):
    from mounts.cod_waw.codwaw.weapon_models import particle_mesh

    model = _model(roots, name)
    refs = {}
    for surf in model.surfaces:
        ref = materials[surf.material, "pickup"]
        refs[surf.material] = engine_name(salt, ref) or ref
    base = "meshes/weapon_fx/" + name
    cooked = convert_model(model, engine_name(salt, base + ".md6skl"), refs).mesh
    names = {m.encode(): m.encode() for m in refs.values()}
    pmodel = particle_mesh(cooked, names)
    _write(folder, base + ".pmodel", pmodel)
    if len(pmodel) >= 12:
        nverts = int.from_bytes(pmodel[8:12], "big", signed=True)
        if nverts > 0:
            _MODEL_MAX_PARTICLES[base + ".lwo"] = max(1, 0x8000 // (nverts * 0x30))
    native_material = next(iter(refs.values()))
    request = "generated/decls/material/" + native_material + ".decl"
    radius = float(np.linalg.norm(model.positions, axis=1).max()) * _INCH
    return base + ".lwo", author_path(salt, request).removesuffix(".decl"), radius


def _scale_size_val(val, *, role, additive):
    if role == "explosion":
        # Keep additive explosion fireballs/flashes/cores at full authored WaW size;
        # only cap non-additive smoke clouds (which reach 200-333u radius in T4).
        if additive:
            return val
        cap = 64.0
        knee = 20.0
        if val <= knee:
            return val
        return min(cap, knee + (val - knee) * 0.22)
    if role == "trail":
        # T4 rocket smoke trails reach 126u; proportion to crisp 10-22u exhaust plumes.
        cap = 26.0 if additive else 20.0
        knee = 10.0 if additive else 8.0
        if val <= knee:
            return val
        return min(cap, knee + (val - knee) * 0.20)
    return val


def _particle(stage, material, model=None, *, tint=(1., 1., 1.), model_radius=0., own_color=False,
              emissive_flash=False, role="muzzle", additive=False):
    life, variation = stage.life
    if role == "explosion" and not additive and not model and stage.kind != "light":
        life = min(life, 1400)
        variation = min(variation, 350)
    elif role == "trail" and not model and stage.kind != "light":
        life = min(life, 850 if not additive else 650)
        variation = min(variation, 220)
    count, random_count = stage.spawn
    if role == "trail" and not model and stage.kind != "light":
        # World-space smoke-system trail: idFXManager stamps 1 particle per trailSpacing units.
        props = {"material": material, "totalParticles": 1, "cycles": 1, "spawnBunching": 0,
                 "emissionTime": 0, "timeOffset": 0,
                 "particleLife": _parm(max(0.06, (life + variation * 0.5) / 1000), variance=variation * .0005)}
    elif stage.group == "loop":
        interval, loop_count = stage.spawn
        if interval <= 0:
            interval = 50
        if loop_count <= 0 or loop_count == 0x7fffffff:
            # Unbounded T4 looping trail/flight emitter -> native infinite-cycle particle.
            emit_n = max(4, min(32, round(1000 / max(15, interval))))
            props = {"material": material, "totalParticles": emit_n, "cycles": 0, "spawnBunching": 1,
                     "emissionTime": 1.0, "timeOffset": stage.delay[0] / 1000,
                     "particleLife": _parm(max(0.05, (life + variation * 0.5) / 1000), variance=variation * .0005)}
        else:
            props = {"material": material, "totalParticles": loop_count, "cycles": 1, "spawnBunching": 1,
                     "emissionTime": (loop_count - 1) * interval / 1000, "timeOffset": stage.delay[0] / 1000,
                     "particleLife": _parm(max(0.02, (life + variation * 0.5) / 1000), variance=variation * .0005)}
    else:
        if not count and not random_count:
            count = 1
        if role == "explosion" and not additive and not model:
            count = min(count, 6)
            random_count = min(random_count, 3)
        props = {"material": material, "totalParticles": count + random_count, "cycles": 1, "spawnBunching": 0,
                 "emissionTime": 0, "timeOffset": stage.delay[0] / 1000,
                 "particleLife": _parm(max(0.02, (life + variation * 0.5) / 1000), variance=variation * .0005)}
    if model:
        props["staticData"] = model
        cap = _MODEL_MAX_PARTICLES.get(model)
        if cap is not None and props["totalParticles"] > cap:
            props["totalParticles"] = cap
    if stage.kind == "light":
        props["isLight"] = True
    s = {"stageName": stage.kind, "systemProperties": props}
    near, width = stage.spawn_range
    if width > 0:
        far = (near + width) * _INCH
        s["emissionRateScale"] = {"nearDist": far, "farDist": far + .01,
                                  "nearEmissionScale": 1, "farEmissionScale": 0}
    if near > 0:
        start = near * _INCH
        s["distanceScale"] = {"nearDist": max(0, start - .01), "farDist": start, "nearScale": 0, "farScale": 1}
    off_scale = 0.35 if (role == "explosion" and not additive and not model) else 1.0
    s["offset"] = {"offset": _axis("offset", [_parm((v + a * 0.5) * _INCH * off_scale, variance=a * _INCH * 0.5 * off_scale)
                                             for v, a in zip(stage.origin[::2], stage.origin[1::2])])}
    vel = stage.velocity
    if vel:
        vel_scale = 0.45 if (role == "explosion" and not additive and not model) else 1.0
        speed = []
        for j in range(3):
            def v(p):
                return (p[j] + p[j+12] + 0.5 * (p[j+3] + p[j+15])) * 1000 * _INCH * vel_scale
            speed.append(_curve((v(p) for p in vel), abs(vel[0][j+3] + vel[0][j+15]) * 500 * _INCH * vel_scale))
        s["direction"] = {"type": "PDIR_SPEED"}
        s["speed"] = {"speed": _axis("speed", speed)}
    if model:
        # Model angular velocities are radians per millisecond in the compiled element.
        rot = [_parm(math.degrees((v + a * .5) * 1000), variance=abs(math.degrees(a * .5 * 1000)))
               for v, a in zip(stage.angular_velocity[::2], stage.angular_velocity[1::2])]
        s["rotation"] = {"rotation": _axis("rotation", rot)}
        s["emissionSpace"] = {"emitWorldSpace": True}
    elif role in ("trail", "explosion"):
        s["emissionSpace"] = {"emitWorldSpace": True}
    if any(stage.gravity):
        # Compiled IW effect gravity is a multiplier of 800 source inches/s^2.
        base, amplitude = stage.gravity
        s["gravity"] = {"world": True, "gravity": _parm((base + amplitude * .5) * 800 * _INCH,
                                                        variance=abs(amplitude) * 400 * _INCH)}
    visual = stage.visual
    if visual:
        first = visual[0]
        alpha_cap = 0.48 if (role == "explosion" and not additive and not model) else (
            0.55 if (role == "trail" and not additive and not model) else 1.0
        )
        # In each sample the packed BGRA values are the two colors to interpolate.
        # Scalar dimensions and rotations store a base and signed amplitude.
        color = []
        for c, scale in zip((2, 1, 0, 3), (*tint, alpha_cap)):
            color.append(_curve(((p[c] + p[9+c]) * scale / 510 for p in visual),
                                abs(first[9+c] - first[c]) * scale / 510))
        fade_out = 0.45 if (role in ("explosion", "trail") and not model and stage.kind != "light") else 0
        s["colorAttributes"] = {"baseColor": _axis("baseColor", color), "fadeInFraction": 0,
                                "fadeOutFraction": fade_out}
        if own_color:
            # Weapon sprites carry their full source tint in the vertex colors.
            # The native default multiplies those channels by an instance Color.
            s["colorAttributes"]["entityColorBlendVal"] = 0
        if not model and stage.kind != "light":
            # The stock particle program's fourth generic parameter chooses
            # multiplicative texture * vertex opacity, as in the source shader.
            s["genericParm"] = {"genericParm": {"genericParm[3]": _parm(1)}}
        if emissive_flash:
            # particle/add uses gp0 to scale RGB and subtracts gp3 from the
            # sampled texel. Source additive light retains its brightness in shadow.
            s["genericParm"] = {"genericParm": {"genericParm[0]": _parm(1), "genericParm[3]": _parm(0)}}
            s["colorAttributes"]["minShadowVal"] = 1
        if stage.kind == "light":
            dims = [_curve(((p[6] + .5 * p[15]) * _INCH for p in visual))] * 3
        elif model:
            dims = [_curve(p[8] + p[17]*.5 for p in visual)] * 3
        else:
            dims = [_curve((_scale_size_val((p[c] + p[c+9] * .5) * _INCH, role=role, additive=additive) for p in visual),
                           _scale_size_val(abs(first[c+9]) * _INCH * .5, role=role, additive=additive))
                    for c in (6, 7)]
            if not stage.flags & 0x10000000:  # T4 applies the width to both axes for uniform sprites.
                dims[1] = dims[0]
            dims.append(dims[0])
        s["size"] = {"size": _axis("size", dims)}
        if stage.kind in ("line", "tail"):
            # A T4 tail is one elongated quad facing along velocity. Native
            # POR_TRAIL instead joins past positions and collapses on first spawn.
            raw_len = max(max(abs(p[7]), abs(p[7] + p[16])) for p in visual) * 2 * _INCH
            length = min(raw_len, 96.0) if (role == "explosion" and not additive) else raw_len
            s["orientation"] = {"type": "POR_AIMED", "segmentLength": length,
                                "orientToVelOnly": True}
        elif stage.kind == "oriented":
            s["orientation"] = {"type": "POR_X"}
        if stage.rotation != (0., 0.):
            s["initialRotation"] = {"initialAngle": _axis("initialAngle", [
                _parm(math.degrees(stage.rotation[0] + stage.rotation[1] * .5),
                      variance=abs(math.degrees(stage.rotation[1] * .5)))])}
    behavior, index, fps, loops, col_bits, row_bits, entries = stage.atlas
    if entries > 1:
        clock = "PANIM_TYPE_SINGLE_CYCLE" if behavior & 4 else (
            "PANIM_TYPE_SINGLE_CYCLE_RATE" if behavior & 8 and loops == 1 else "PANIM_TYPE_CYLE_RATE")
        s["texAnimation"] = {"type": clock, "numColumns": 1 << col_bits,
                             "numRows": 1 << row_bits, "startFrame": -1 if behavior & 3 == 1 else index,
                             "useFrameBlending": False, "rate": _parm(fps)}
    # Store the cull boxes the target's shipped CPU particle decls carry. Use
    # the furthest source offset, radius and motion in any allowed direction.
    def magnitude(base, amplitude):
        return max(abs(base), abs(base + amplitude))
    offset = math.sqrt(sum(magnitude(v, a) ** 2 for v, a in zip(stage.origin[::2], stage.origin[1::2])))
    speed = max((math.sqrt(sum((magnitude(p[c], p[c+3]) + magnitude(p[c+12], p[c+15])) ** 2
                               for c in range(3))) for p in stage.velocity), default=0.)
    radius = max((math.hypot(magnitude(p[6], p[15]), magnitude(p[7], p[16]))
                  for p in visual), default=0.)
    life_ms = life + variation
    distance = (offset + radius + speed * life_ms + magnitude(*stage.gravity) * 400 * (life_ms / 1000) ** 2) * _INCH
    if model:
        distance += model_radius * max((magnitude(p[8], p[17]) for p in visual), default=1.)
    extent = max(1., math.ceil(distance))
    s["bounds"] = {"b": {"b[0]": dict.fromkeys("xyz", -extent), "b[1]": dict.fromkeys("xyz", extent)}}
    return s


def _muzzle_lights(stage, folder):
    """The weapon light action samples a scalar intensity table over its duration."""
    if not stage.visual:
        return []
    first, last = stage.visual[0], stage.visual[-1]
    radius = max(1.0, max(v[6] * _INCH for v in stage.visual))
    offset = {k: (base + spread / 2) * _INCH for k, base, spread in
              zip("xyz", stage.origin[::2], stage.origin[1::2])}
    samples = [first, last] if len(stage.visual) >= 2 else [first]
    colors = [dict(zip("xyzw", ((v[c] + v[9 + c]) / 510 for c in (2, 1, 0, 3)))) for v in samples]
    duration = max(0.02, stage.life[0] / 1000)
    lights = []
    for i, color in enumerate(colors if len(colors) == 2 and colors[0] != colors[1] else colors[:1]):
        parms = {"radius": dict.fromkeys("xyz", radius), "intensity": 1, "lightMtr": "lights/gaus"}
        if len(colors) == 2 and colors[0] != colors[1]:
            curve = "decls/table/weapon_fx/muzzle_light_" + ("fall", "rise")[i]
            _write(folder, curve + ".decl", "{ clamp min 0 max 1 left 0 right 1 { "
                   + ("0:1, 1:0", "0:0, 1:1")[i] + " } }\n")
            parms["intensityTable"] = curve
        lights.append({"type": "FX_LIGHT", "duration": duration, "offset": offset,
                       "localOffset": True, "color": color, "lightParms": parms})
    return lights


def _flamethrower_stream_events(mod_dir, weapon_name, upgraded, start_sound=None):
    """Build a full-fidelity CoD:WaW quinn_flame continuous billowing cone stream along +X from tag_flash.

    Uses DOOM 2016's verified native continuous-hold weapon FX lifecycle:
    - startCondition = FX_WEAPON_START_FIRE, stopCondition = [FX_WEAPON_START_FIRE, FX_WEAPON_OVERHEAT_PERCENT_100]
      with looping = True, forceLoopRestart = False: starts once on shot 1, streams seamlessly while held
      without per-shot restart stutter, and stops immediately on trigger release, overheat, or holster.
    - 5 WaW quinn_flame_firstperson layers with DOOM 2016 world gravity (negative rises, positive falls):
      1. nozzle_fuel_jet (POR_AIMED fire_jet 8x4): tight white-hot pressurized stream right off the barrel tip.
      2. core_billow (fir_side_m_bright 8x8): expanding primary fireball cone blooming out across 720u.
      3. outer_roil (fir_m 8x4): turbulent buoyant rising flame clouds (WaW fireGravity < 0).
      4. napalm_drips (embers_falling): glowing molten fuel droplets falling downward (WaW dripsGravity > 0).
      5. rising_smoke (smo_whispy 8x4): curling rising dark smoke / cryogenic vapor plume (WaW smokeGravity < 0).
    """
    stem = f"particles/weapon_fx/{weapon_name}_flame"
    if upgraded:
        c_jet = (0.82, 0.98, 1.0, 0.98)
        c_plume_r = _curve((0.78, 0.24, 0.08, 0.04))
        c_plume_g = _curve((0.98, 0.80, 0.44, 0.16))
        c_plume_b = _curve((1.0, 1.0, 0.98, 0.78))
        c_plume_a = _curve((0.96, 0.92, 0.70, 0.0))
        c_roil_r = _curve((0.46, 0.16, 0.06, 0.03))
        c_roil_g = _curve((0.90, 0.66, 0.34, 0.12))
        c_roil_b = _curve((1.0, 1.0, 0.94, 0.70))
        c_roil_a = _curve((0.88, 0.84, 0.56, 0.0))
        c_ember = (0.68, 0.96, 1.0, 0.98)
        c_smoke = (0.48, 0.76, 0.95, 0.26)
        l_col = {"x": 0.22, "y": 0.80, "z": 1.0, "w": 1.0}
    else:
        c_jet = (1.0, 0.95, 0.68, 0.98)
        c_plume_r = _curve((1.0, 1.0, 0.95, 0.58))
        c_plume_g = _curve((0.92, 0.52, 0.18, 0.05))
        c_plume_b = _curve((0.48, 0.09, 0.02, 0.01))
        c_plume_a = _curve((0.96, 0.94, 0.72, 0.0))
        c_roil_r = _curve((1.0, 0.96, 0.84, 0.40))
        c_roil_g = _curve((0.68, 0.34, 0.12, 0.03))
        c_roil_b = _curve((0.18, 0.04, 0.01, 0.0))
        c_roil_a = _curve((0.88, 0.86, 0.58, 0.0))
        c_ember = (1.0, 0.82, 0.28, 0.98)
        c_smoke = (0.14, 0.12, 0.11, 0.30)
        l_col = {"x": 1.0, "y": 0.50, "z": 0.12, "w": 1.0}

    def box(ext):
        return {"b": {"b[0]": dict.fromkeys("xyz", -ext), "b[1]": dict.fromkeys("xyz", ext)}}

    fire_gp = {"genericParm": {"genericParm[0]": _parm(1.0), "genericParm[3]": _parm(1.25)}}
    jet_gp = {"genericParm": {"genericParm[0]": _parm(1.0), "genericParm[3]": _parm(1.15)}}
    smoke_gp = {"genericParm": {"genericParm[3]": _parm(1.0)}}

    nozzle_jet = {
        "stageName": "nozzle_fuel_jet",
        "bounds": box(480.0),
        "systemProperties": {
            "material": "textures/effects/particles/fire/fir_side_m_bright",
            "totalParticles": 48,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "particleLife": _parm(0.16, 0.26, 0.14),
            "textureFlipS": "PTEXTURE_FLIP_RANDOM",
            "textureFlipT": "PTEXTURE_FLIP_RANDOM",
        },
        "emissionSpace": {"emitWorldSpace": True},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 3.5}},
        "speed": {"speed": _axis("speed", [_parm(24.0, 42.0, 0.25), _parm(24.0, 42.0, 0.25), _parm(1180.0, 920.0, 0.12)])},
        "gravity": {"world": True, "gravity": _parm(90.0, 130.0)},
        "rotation": {"rotation": {"rotation[0]": {"val0": -180.0, "val1": 180.0, "calcType": "PARTICLE_CALC_PARAMETRIC_INTEGRATE_MINMAX"}}},
        "initialRotation": {"initialAngle": _axis("initialAngle", [_parm(-60.0, 60.0)] * 3)},
        "size": {"size": _axis("size", [_parm(9.0, 30.0, 0.18)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_jet]),
            "fadeInFraction": 0.04,
            "fadeOutFraction": 0.40,
            "softParticleAlphaScale": 0.03,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": jet_gp,
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 8,
            "numRows": 8,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(36.0, 36.0, 0.20),
        },
    }
    core_billow = {
        "stageName": "core_billow",
        "bounds": box(1040.0),
        "systemProperties": {
            "material": "textures/effects/particles/fire/fir_side_m_bright",
            "totalParticles": 58,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "particleLife": _parm(0.42, 0.66, 0.16),
            "textureFlipS": "PTEXTURE_FLIP_RANDOM",
            "textureFlipT": "PTEXTURE_FLIP_RANDOM",
        },
        "emissionSpace": {"emitWorldSpace": True},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 8.5}},
        "speed": {"speed": _axis("speed", [_parm(65.0, 125.0, 0.35), _parm(65.0, 125.0, 0.35), _parm(1260.0, 620.0, 0.15)])},
        "gravity": {"world": True, "gravity": _parm(35.0, 75.0)},
        "rotation": {"rotation": {"rotation[0]": {"val0": -180.0, "val1": 180.0, "calcType": "PARTICLE_CALC_PARAMETRIC_INTEGRATE_MINMAX"}}},
        "initialRotation": {"initialAngle": _axis("initialAngle", [_parm(-60.0, 60.0)] * 3)},
        "size": {"size": _axis("size", [_parm(14.0, 88.0, 0.22)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [c_plume_r, c_plume_g, c_plume_b, c_plume_a]),
            "fadeInFraction": 0.05,
            "fadeOutFraction": 0.32,
            "softParticleAlphaScale": 0.025,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": fire_gp,
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 8,
            "numRows": 8,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(32.0, 32.0, 0.20),
        },
    }
    outer_roil = {
        "stageName": "outer_roil",
        "bounds": box(1120.0),
        "systemProperties": {
            "material": "textures/effects/particles/fire/fir_m",
            "totalParticles": 44,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "particleLife": _parm(0.60, 0.88, 0.18),
            "textureFlipS": "PTEXTURE_FLIP_RANDOM",
            "textureFlipT": "PTEXTURE_FLIP_RANDOM",
        },
        "emissionSpace": {"emitWorldSpace": True},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 13.5}},
        "speed": {"speed": _axis("speed", [_parm(120.0, 200.0, 0.38), _parm(120.0, 200.0, 0.38), _parm(1040.0, 360.0, 0.18)])},
        "gravity": {"world": True, "gravity": _parm(-55.0, -95.0)},
        "rotation": {"rotation": {"rotation[0]": {"val0": -180.0, "val1": 180.0, "calcType": "PARTICLE_CALC_PARAMETRIC_INTEGRATE_MINMAX"}}},
        "initialRotation": {"initialAngle": _axis("initialAngle", [_parm(-90.0, 90.0)] * 3)},
        "size": {"size": _axis("size", [_parm(22.0, 118.0, 0.24)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [c_roil_r, c_roil_g, c_roil_b, c_roil_a]),
            "fadeInFraction": 0.08,
            "fadeOutFraction": 0.36,
            "softParticleAlphaScale": 0.025,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": fire_gp,
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 8,
            "numRows": 4,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(28.0, 28.0, 0.22),
        },
    }
    napalm_drips = {
        "stageName": "napalm_drips",
        "bounds": box(960.0),
        "systemProperties": {
            "material": "textures/effects/particles/fire/embers_falling",
            "totalParticles": 32,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "particleLife": _parm(0.55, 0.95, 0.24),
        },
        "emissionSpace": {"emitWorldSpace": True},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 12.0}},
        "speed": {"speed": _axis("speed", [_parm(90.0, 155.0, 0.40), _parm(90.0, 155.0, 0.40), _parm(900.0, 400.0, 0.20)])},
        "gravity": {"world": True, "gravity": _parm(320.0, 400.0)},
        "size": {"size": _axis("size", [_parm(7.0, 2.4, 0.25)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_ember]),
            "fadeInFraction": 0.04,
            "fadeOutFraction": 0.48,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": fire_gp,
    }
    rising_smoke = {
        "stageName": "rising_smoke",
        "bounds": box(1040.0),
        "systemProperties": {
            "material": "textures/effects/particles/smoke/smo_whispy",
            "totalParticles": 26,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "timeOffset": 0.14,
            "particleLife": _parm(0.65, 1.02, 0.20),
        },
        "emissionSpace": {"emitWorldSpace": True},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 14.0}},
        "speed": {"speed": _axis("speed", [_parm(100.0, 165.0, 0.35), _parm(100.0, 165.0, 0.35), _parm(720.0, 260.0, 0.20)])},
        "gravity": {"world": True, "gravity": _parm(-105.0, -145.0)},
        "size": {"size": _axis("size", [_parm(24.0, 96.0, 0.22)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_smoke]),
            "fadeInFraction": 0.20,
            "fadeOutFraction": 0.50,
            "softParticleAlphaScale": 0.04,
            "entityColorBlendVal": 0,
        },
        "genericParm": smoke_gp,
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 8,
            "numRows": 4,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(22.0),
        },
    }
    _particle_file(mod_dir, stem, [nozzle_jet, core_billow, outer_roil, napalm_drips, rising_smoke], 1000)
    # Verified dual-renderer idWeapon hold lifecycle: ReleaseTriggerForFireMode_Impl calls
    # StopFX(1P/3P, FX_WEAPON_START_FIRE); StartAction ignores repeat StartFX while looping && !forceLoopRestart.
    stop_conds = ["FX_WEAPON_START_FIRE", "FX_WEAPON_OVERHEAT_PERCENT_100"]
    out = [
        {
            "name": "flame_stream",
            "type": "FX_PARTICLE",
            "duration": 100.0,
            "looping": True,
            "forceLoopRestart": False,
            "fadeOutTime": 0.14,
            "tagNames": _array(["tag_flash"]),
            "startCondition": _array(["FX_WEAPON_START_FIRE"]),
            "stopCondition": _array(stop_conds),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "offset": {"x": 2.0, "y": 0.0, "z": 0.0},
            "localOffset": True,
            "rotOffsetAngles": {"pitch": 90.0},
            "particleParms": {
                "declPrt": stem,
                "velocityScale": 0.20,
                "trackVelocity": True,
                "useSmokeSystem": False,
            },
        },
        {
            "name": "flame_light",
            "type": "FX_LIGHT",
            "duration": 100.0,
            "looping": True,
            "forceLoopRestart": False,
            "fadeOutTime": 0.14,
            "tagNames": _array(["tag_flash"]),
            "startCondition": _array(["FX_WEAPON_START_FIRE"]),
            "stopCondition": _array(stop_conds),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "offset": {"x": 56.0, "y": 0.0, "z": 0.0},
            "localOffset": True,
            "color": l_col,
            "lightParms": {
                "radius": {"x": 320.0, "y": 320.0, "z": 320.0},
                "intensity": 1.25,
                "lightMtr": "lights/biground1_flicker",
            },
        },
    ]
    if start_sound:
        out.append({
            "name": "flame_ignite_sound",
            "type": "FX_SOUND",
            "duration": 1.5,
            "looping": False,
            "tagNames": _array(["tag_flash"]),
            "startCondition": _array(["FX_WEAPON_TRIGGER_PULL"]),
            "stopCondition": _array(stop_conds),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "soundParms": {"sound": start_sound},
        })
    return out


_BURN_TIERS = {
    "small": {
        "box": 80.0,
        "f_count": 18, "f_life": (0.26, 0.40), "f_dist": (14.0, 14.0, 24.0), "f_off": 26.0,
        "f_spd": (6.0, 10.0, 22.0, 38.0), "f_grav": (-45.0, -65.0), "f_size": (11.0, 6.5),
        "l_count": 12, "l_life": (0.30, 0.46), "l_dist": (12.0, 12.0, 22.0), "l_off": 30.0,
        "l_spd": (8.0, 12.0, 28.0, 46.0), "l_grav": (-55.0, -75.0), "l_size": (12.0, 7.0),
        "s_count": 12, "s_life": (0.32, 0.54), "s_dist": (14.0, 14.0, 24.0), "s_off": 28.0,
        "s_spd": (14.0, 24.0, 36.0, 62.0), "s_grav": (-60.0, -85.0), "s_size": (2.8, 0.9),
        "light_z": 32.0, "light_r": 90.0, "light_i": 0.80,
        "trig_xy": 38.0, "trig_z": 62.0,
    },
    "medium": {
        "box": 115.0,
        "f_count": 22, "f_life": (0.30, 0.46), "f_dist": (20.0, 20.0, 36.0), "f_off": 40.0,
        "f_spd": (8.0, 14.0, 28.0, 48.0), "f_grav": (-55.0, -80.0), "f_size": (16.0, 9.5),
        "l_count": 14, "l_life": (0.34, 0.52), "l_dist": (18.0, 18.0, 32.0), "l_off": 46.0,
        "l_spd": (10.0, 16.0, 36.0, 58.0), "l_grav": (-65.0, -90.0), "l_size": (17.5, 10.0),
        "s_count": 14, "s_life": (0.36, 0.62), "s_dist": (20.0, 20.0, 34.0), "s_off": 42.0,
        "s_spd": (18.0, 30.0, 46.0, 76.0), "s_grav": (-70.0, -95.0), "s_size": (3.4, 1.1),
        "light_z": 46.0, "light_r": 125.0, "light_i": 0.90,
        "trig_xy": 50.0, "trig_z": 86.0,
    },
    "large": {
        "box": 145.0,
        "f_count": 26, "f_life": (0.34, 0.52), "f_dist": (26.0, 26.0, 48.0), "f_off": 52.0,
        "f_spd": (10.0, 18.0, 32.0, 56.0), "f_grav": (-65.0, -90.0), "f_size": (22.0, 13.0),
        "l_count": 16, "l_life": (0.38, 0.56), "l_dist": (22.0, 22.0, 42.0), "l_off": 58.0,
        "l_spd": (12.0, 20.0, 42.0, 68.0), "l_grav": (-75.0, -100.0), "l_size": (23.0, 13.5),
        "s_count": 18, "s_life": (0.40, 0.68), "s_dist": (26.0, 26.0, 46.0), "s_off": 54.0,
        "s_spd": (20.0, 34.0, 54.0, 88.0), "s_grav": (-80.0, -105.0), "s_size": (4.0, 1.3),
        "light_z": 58.0, "light_r": 155.0, "light_i": 1.00,
        "trig_xy": 62.0, "trig_z": 110.0,
    },
}


def write_burn_effect(mod_dir, upgraded=False, tier="medium"):
    """Emit a size-tiered looping func/fx burning-demon entitydef with tapering flames + flickering firelight."""
    spec = _BURN_TIERS[tier]
    base = "flame_burn_cold" if upgraded else "flame_burn"
    suffix = f"{base}_{tier}"
    prt_stem = f"particles/waw/{suffix}"
    fx_stem = f"effects/waw/{suffix}"
    ent_stem = f"entities/waw/{suffix}_fx"
    if upgraded:
        c_plume = (0.20, 0.80, 1.0, 0.94)
        c_licks = (0.12, 0.56, 1.0, 0.86)
        c_core = (0.72, 0.98, 1.0, 0.96)
        l_col = {"x": 0.22, "y": 0.78, "z": 1.0, "w": 1.0}
    else:
        c_plume = (1.0, 0.48, 0.08, 0.94)
        c_licks = (1.0, 0.26, 0.04, 0.86)
        c_core = (1.0, 0.88, 0.38, 0.96)
        l_col = {"x": 1.0, "y": 0.48, "z": 0.10, "w": 1.0}
    b = spec["box"]
    box = {"b": {"b[0]": dict.fromkeys("xyz", -b), "b[1]": dict.fromkeys("xyz", b)}}
    fire_gp = {"genericParm": {"genericParm[0]": _parm(1.0), "genericParm[3]": _parm(1.20)}}
    flames = {
        "stageName": "burn_flames",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/fire/fir_side_m_bright",
            "totalParticles": spec["f_count"],
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "particleLife": _parm(spec["f_life"][0], spec["f_life"][1], 0.20),
            "textureFlipS": "PTEXTURE_FLIP_RANDOM",
            "textureFlipT": "PTEXTURE_FLIP_RANDOM",
        },
        "emissionSpace": {"emitWorldSpace": True},
        "distribution": {"size": _axis("size", [_parm(v) for v in spec["f_dist"]])},
        "offset": {"offset": _axis("offset", [_parm(0.0), _parm(0.0), _parm(spec["f_off"])])},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 22.0}},
        "speed": {"speed": _axis("speed", [
            _parm(spec["f_spd"][0], spec["f_spd"][1], 0.35),
            _parm(spec["f_spd"][0], spec["f_spd"][1], 0.35),
            _parm(spec["f_spd"][2], spec["f_spd"][3], 0.22),
        ])},
        "gravity": {"world": True, "gravity": _parm(spec["f_grav"][0], spec["f_grav"][1])},
        "size": {"size": _axis("size", [_parm(spec["f_size"][0], spec["f_size"][1], 0.22)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_plume]),
            "fadeInFraction": 0.10,
            "fadeOutFraction": 0.45,
            "softParticleAlphaScale": 0.04,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": fire_gp,
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 8,
            "numRows": 8,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(28.0),
        },
    }
    licks = {
        "stageName": "burn_licks",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/fire/fir_m",
            "totalParticles": spec["l_count"],
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "particleLife": _parm(spec["l_life"][0], spec["l_life"][1], 0.20),
            "textureFlipS": "PTEXTURE_FLIP_RANDOM",
            "textureFlipT": "PTEXTURE_FLIP_RANDOM",
        },
        "emissionSpace": {"emitWorldSpace": True},
        "distribution": {"size": _axis("size", [_parm(v) for v in spec["l_dist"]])},
        "offset": {"offset": _axis("offset", [_parm(0.0), _parm(0.0), _parm(spec["l_off"])])},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 20.0}},
        "speed": {"speed": _axis("speed", [
            _parm(spec["l_spd"][0], spec["l_spd"][1], 0.35),
            _parm(spec["l_spd"][0], spec["l_spd"][1], 0.35),
            _parm(spec["l_spd"][2], spec["l_spd"][3], 0.22),
        ])},
        "gravity": {"world": True, "gravity": _parm(spec["l_grav"][0], spec["l_grav"][1])},
        "size": {"size": _axis("size", [_parm(spec["l_size"][0], spec["l_size"][1], 0.22)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_licks]),
            "fadeInFraction": 0.12,
            "fadeOutFraction": 0.48,
            "softParticleAlphaScale": 0.04,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": fire_gp,
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 8,
            "numRows": 4,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(26.0),
        },
    }
    sparks = {
        "stageName": "burn_sparks",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/fire/embers_falling",
            "totalParticles": spec["s_count"],
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "particleLife": _parm(spec["s_life"][0], spec["s_life"][1], 0.25),
        },
        "emissionSpace": {"emitWorldSpace": True},
        "distribution": {"size": _axis("size", [_parm(v) for v in spec["s_dist"]])},
        "offset": {"offset": _axis("offset", [_parm(0.0), _parm(0.0), _parm(spec["s_off"])])},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 34.0}},
        "speed": {"speed": _axis("speed", [
            _parm(spec["s_spd"][0], spec["s_spd"][1], 0.35),
            _parm(spec["s_spd"][0], spec["s_spd"][1], 0.35),
            _parm(spec["s_spd"][2], spec["s_spd"][3], 0.25),
        ])},
        "gravity": {"world": True, "gravity": _parm(spec["s_grav"][0], spec["s_grav"][1])},
        "size": {"size": _axis("size", [_parm(spec["s_size"][0], spec["s_size"][1], 0.25)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_core]),
            "fadeInFraction": 0.06,
            "fadeOutFraction": 0.50,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": fire_gp,
    }
    _particle_file(mod_dir, prt_stem, [flames, licks, sparks], 1000)
    lr = spec["light_r"]
    events = [
        {
            "name": "burn_particles",
            "type": "FX_PARTICLE",
            "duration": 100.0,
            "looping": True,
            "fadeOutTime": 0.16,
            "startCondition": _array(["FX_NONE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "particleParms": {"declPrt": prt_stem},
        },
        {
            "name": "burn_light",
            "type": "FX_LIGHT",
            "duration": 100.0,
            "looping": True,
            "fadeOutTime": 0.16,
            "startCondition": _array(["FX_NONE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "offset": {"x": 0.0, "y": 0.0, "z": spec["light_z"]},
            "color": l_col,
            "lightParms": {
                "radius": {"x": lr, "y": lr, "z": lr},
                "intensity": spec["light_i"],
                "lightMtr": "lights/biground1_flicker",
            },
        },
    ]
    _write(mod_dir, fx_stem + ".decl", _decl({"editEvents": _array(events)}))
    _write(mod_dir, ent_stem + ".decl", f'{{\n\tinherit = "func/fx";\n\tedit = {{\n\t\tfxEffect = "{fx_stem}";\n\t}}\n}}\n')
    return f"waw/{suffix}_fx"


def write_burn_effects(mod_dir, upgraded=False):
    """Emit small, medium, and large enemy-relative burning-demon func/fx entitydefs."""
    return {
        tier: write_burn_effect(mod_dir, upgraded=upgraded, tier=tier)
        for tier in ("small", "medium", "large")
    }


def write_flame_pool_effect(mod_dir, upgraded=False, hazard_damage_decl=None):
    """Emit a lingering ground fire damage hazard func/fx entitydef with rising flames + native FX_HURT_TRIGGER."""
    suffix = "flame_pool_cold" if upgraded else "flame_pool"
    prt_stem = f"particles/waw/{suffix}"
    fx_stem = f"effects/waw/{suffix}"
    ent_stem = f"entities/waw/{suffix}_fx"
    trig_stem = f"entities/waw/{suffix}_trigger"
    if upgraded:
        c_plume = (0.18, 0.78, 1.0, 0.95)
        c_licks = (0.10, 0.54, 1.0, 0.88)
        c_core = (0.68, 0.96, 1.0, 0.96)
        c_smoke = (0.45, 0.72, 0.92, 0.24)
        l_col = {"x": 0.22, "y": 0.78, "z": 1.0, "w": 1.0}
    else:
        c_plume = (1.0, 0.46, 0.07, 0.95)
        c_licks = (1.0, 0.26, 0.03, 0.88)
        c_core = (1.0, 0.86, 0.34, 0.96)
        c_smoke = (0.15, 0.12, 0.11, 0.28)
        l_col = {"x": 1.0, "y": 0.48, "z": 0.10, "w": 1.0}
    box = {"b": {"b[0]": dict.fromkeys("xyz", -150.0), "b[1]": dict.fromkeys("xyz", 150.0)}}
    fire_gp = {"genericParm": {"genericParm[0]": _parm(1.0), "genericParm[3]": _parm(1.25)}}
    smoke_gp = {"genericParm": {"genericParm[3]": _parm(1.0)}}
    flames = {
        "stageName": "pool_flames",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/fire/fir_side_m_bright",
            "totalParticles": 18,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "particleLife": _parm(0.34, 0.54, 0.20),
            "textureFlipS": "PTEXTURE_FLIP_RANDOM",
            "textureFlipT": "PTEXTURE_FLIP_RANDOM",
        },
        "emissionSpace": {"emitWorldSpace": True},
        "distribution": {"size": _axis("size", [_parm(48.0), _parm(48.0), _parm(4.0)])},
        "offset": {"offset": _axis("offset", [_parm(0.0), _parm(0.0), _parm(6.0)])},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 24.0}},
        "speed": {"speed": _axis("speed", [_parm(12.0, 22.0, 0.35), _parm(12.0, 22.0, 0.35), _parm(22.0, 44.0, 0.25)])},
        "gravity": {"world": True, "gravity": _parm(-45.0, -75.0)},
        "size": {"size": _axis("size", [_parm(14.0, 32.0, 0.22)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_plume]),
            "fadeInFraction": 0.12,
            "fadeOutFraction": 0.45,
            "softParticleAlphaScale": 0.04,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": fire_gp,
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 8,
            "numRows": 8,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(26.0),
        },
    }
    licks = {
        "stageName": "pool_licks",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/fire/fir_m",
            "totalParticles": 12,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "particleLife": _parm(0.40, 0.62, 0.22),
            "textureFlipS": "PTEXTURE_FLIP_RANDOM",
            "textureFlipT": "PTEXTURE_FLIP_RANDOM",
        },
        "emissionSpace": {"emitWorldSpace": True},
        "distribution": {"size": _axis("size", [_parm(42.0), _parm(42.0), _parm(4.0)])},
        "offset": {"offset": _axis("offset", [_parm(0.0), _parm(0.0), _parm(10.0)])},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 22.0}},
        "speed": {"speed": _axis("speed", [_parm(14.0, 24.0, 0.35), _parm(14.0, 24.0, 0.35), _parm(32.0, 60.0, 0.25)])},
        "gravity": {"world": True, "gravity": _parm(-65.0, -95.0)},
        "size": {"size": _axis("size", [_parm(16.0, 36.0, 0.24)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_licks]),
            "fadeInFraction": 0.14,
            "fadeOutFraction": 0.46,
            "softParticleAlphaScale": 0.04,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": fire_gp,
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 8,
            "numRows": 4,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(24.0),
        },
    }
    embers = {
        "stageName": "pool_embers",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/fire/embers_falling",
            "totalParticles": 12,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "particleLife": _parm(0.45, 0.75, 0.25),
        },
        "emissionSpace": {"emitWorldSpace": True},
        "distribution": {"size": _axis("size", [_parm(44.0), _parm(44.0), _parm(4.0)])},
        "offset": {"offset": _axis("offset", [_parm(0.0), _parm(0.0), _parm(6.0)])},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 30.0}},
        "speed": {"speed": _axis("speed", [_parm(16.0, 28.0, 0.35), _parm(16.0, 28.0, 0.35), _parm(45.0, 85.0, 0.25)])},
        "gravity": {"world": True, "gravity": _parm(-75.0, -110.0)},
        "size": {"size": _axis("size", [_parm(3.8, 1.2, 0.25)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_core]),
            "fadeInFraction": 0.08,
            "fadeOutFraction": 0.50,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": fire_gp,
    }
    smoke = {
        "stageName": "pool_smoke",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/smoke/smo_whispy",
            "totalParticles": 8,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 1.0,
            "particleLife": _parm(0.65, 0.95, 0.22),
        },
        "emissionSpace": {"emitWorldSpace": True},
        "distribution": {"size": _axis("size", [_parm(38.0), _parm(38.0), _parm(4.0)])},
        "offset": {"offset": _axis("offset", [_parm(0.0), _parm(0.0), _parm(18.0)])},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 22.0}},
        "speed": {"speed": _axis("speed", [_parm(12.0, 20.0, 0.35), _parm(12.0, 20.0, 0.35), _parm(30.0, 55.0, 0.25)])},
        "gravity": {"world": True, "gravity": _parm(-90.0, -125.0)},
        "size": {"size": _axis("size", [_parm(18.0, 48.0, 0.24)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_smoke]),
            "fadeInFraction": 0.20,
            "fadeOutFraction": 0.52,
            "softParticleAlphaScale": 0.04,
            "entityColorBlendVal": 0,
        },
        "genericParm": smoke_gp,
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 8,
            "numRows": 4,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(20.0),
        },
    }
    _particle_file(mod_dir, prt_stem, [flames, licks, embers, smoke], 1000)
    events = [
        {
            "name": "pool_particles",
            "type": "FX_PARTICLE",
            "duration": 100.0,
            "looping": True,
            "fadeOutTime": 0.30,
            "startCondition": _array(["FX_NONE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_START_POS",
            "rotationType": "FX_ROT_START_AXIS",
            "particleParms": {"declPrt": prt_stem},
        },
        {
            "name": "pool_light",
            "type": "FX_LIGHT",
            "duration": 100.0,
            "looping": True,
            "fadeOutTime": 0.30,
            "startCondition": _array(["FX_NONE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_START_POS",
            "rotationType": "FX_ROT_START_AXIS",
            "offset": {"x": 0.0, "y": 0.0, "z": 24.0},
            "color": l_col,
            "lightParms": {
                "radius": {"x": 175.0, "y": 175.0, "z": 175.0},
                "intensity": 1.15,
                "lightMtr": "lights/biground1_flicker",
            },
        },
    ]
    if hazard_damage_decl:
        # AI-only native idTrigger_Hurt so lingering flame patches act as real DOOM 2016 fire damage hazards
        # (never damaging the player; owner attribution comes from play_effect(..., { owner = ply })).
        _write(mod_dir, trig_stem + ".decl", (
            '{\n'
            '\tinherit = "triggers/hurt/mancubus_flame";\n'
            '\tedit = {\n'
            '\t\tclipModelInfo = {\n'
            '\t\t\ttype = "CLIPMODEL_CYLINDER";\n'
            '\t\t\tsize = {\n'
            '\t\t\t\tx = 64;\n'
            '\t\t\t\ty = 64;\n'
            '\t\t\t\tz = 64;\n'
            '\t\t\t}\n'
            '\t\t\toffset = {\n'
            '\t\t\t\tz = 32;\n'
            '\t\t\t}\n'
            '\t\t\tnumSides = 8;\n'
            '\t\t}\n'
            '\t\twait = 0.45;\n'
            '\t\twaitMin = 0.45;\n'
            '\t\twaitMax = 0.45;\n'
            '\t\ttriggerOnce = false;\n'
            '\t\tplayerCanActivate = false;\n'
            '\t\taiCanActivate = true;\n'
            f'\t\tdamageDecl = "{hazard_damage_decl}";\n'
            '\t\tfxDecl = NULL;\n'
            '\t}\n'
            '}\n'
        ))
        events.append({
            "name": "pool_hurt_hazard",
            "type": "FX_HURT_TRIGGER",
            "duration": 100.0,
            "looping": True,
            "extents": {"x": 64.0, "y": 64.0, "z": 64.0},
            "startCondition": _array(["FX_NONE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_START_POS",
            "rotationType": "FX_ROT_START_AXIS",
            "hurtTriggerParms": {
                "triggerDef": trig_stem,
                "damageDecl": hazard_damage_decl,
                "periodMS": 450,
                "startScale": {"x": 1.0, "y": 1.0, "z": 1.0},
                "endScale": {"x": 1.25, "y": 1.25, "z": 1.25},
            },
        })
    _write(mod_dir, fx_stem + ".decl", _decl({"editEvents": _array(events)}))
    _write(mod_dir, ent_stem + ".decl", f'{{\n\tinherit = "func/fx";\n\tedit = {{\n\t\tfxEffect = "{fx_stem}";\n\t}}\n}}\n')
    return f"waw/{suffix}_fx"


def write_tesla_shock_effect(mod_dir, upgraded=True):
    """Emit crisp, body-distributed crimson-red (or cyan-blue) electrocution FX matching stock plasma_stunned."""
    suffix = "tesla_shock_red" if upgraded else "tesla_shock_blue"
    prt_stem = f"particles/waw/{suffix}"
    fx_stem = f"effects/waw/{suffix}"
    ent_stem = f"entities/waw/{suffix}_fx"
    if upgraded:
        c_bolt = (1.0, 0.16, 0.08, 0.78)
        c_core = (1.0, 0.42, 0.22, 0.80)
        l_col = {"x": 1.0, "y": 0.16, "z": 0.08, "w": 1.0}
    else:
        c_bolt = (0.25, 0.86, 1.0, 0.78)
        c_core = (0.72, 0.96, 1.0, 0.80)
        l_col = {"x": 0.24, "y": 0.85, "z": 1.0, "w": 1.0}
    box = {"b": {"b[0]": dict.fromkeys("xyz", -90.0), "b[1]": dict.fromkeys("xyz", 90.0)}}
    bolt_gp = {"genericParm": {"genericParm[0]": _parm(0.55), "genericParm[3]": _parm(0.45)}}
    # Stock creature/misc/plasma_stunned recipe: electric_bolts_round is a 4-column sheet
    # (numColumns=4); distribute crisp low-count bolts across the demon's torso/limbs volume
    # rather than stacking 28 sprites at one point.
    arcs = {
        "stageName": "shock_arcs",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/electric/electric_bolts_round",
            "totalParticles": 4,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 0.45,
            "particleLife": _parm(0.08, 0.16, 0.20),
            "textureFlipS": "PTEXTURE_FLIP_RANDOM",
            "textureFlipT": "PTEXTURE_FLIP_RANDOM",
        },
        "emissionSpace": {"emitWorldSpace": True},
        "distribution": {"size": _axis("size", [_parm(26.0), _parm(26.0), _parm(44.0)])},
        "offset": {"offset": _axis("offset", [_parm(0.0), _parm(0.0), _parm(38.0)])},
        "size": {"size": _axis("size", [_parm(10.0, 24.0, 0.22)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_bolt]),
            "fadeInFraction": 0.0,
            "fadeOutFraction": 0.72,
            "softParticleAlphaScale": 0.125,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 4,
            "numRows": 1,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(18.0),
        },
        "genericParm": bolt_gp,
    }
    tendrils = {
        "stageName": "shock_tendrils",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/electric/electric_bolts_dir",
            "totalParticles": 4,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 0.45,
            "particleLife": _parm(0.08, 0.15, 0.22),
        },
        "emissionSpace": {"emitWorldSpace": True},
        "distribution": {"size": _axis("size", [_parm(24.0), _parm(24.0), _parm(40.0)])},
        "offset": {"offset": _axis("offset", [_parm(0.0), _parm(0.0), _parm(40.0)])},
        "orientation": {"type": "POR_AIMED", "segmentLength": 24.0, "orientToVelOnly": True},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 85.0}},
        "speed": {"speed": _axis("speed", [_parm(45.0, 75.0, 0.35), _parm(45.0, 75.0, 0.35), _parm(40.0, 65.0, 0.35)])},
        "size": {"size": _axis("size", [_parm(7.0, 15.0, 0.25)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_core]),
            "fadeInFraction": 0.0,
            "fadeOutFraction": 0.65,
            "softParticleAlphaScale": 0.125,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": bolt_gp,
    }
    _particle_file(mod_dir, prt_stem, [arcs, tendrils], 1000)
    events = [
        {
            "name": "shock_particles",
            "type": "FX_PARTICLE",
            "duration": 100.0,
            "looping": True,
            "fadeOutTime": 0.10,
            "startCondition": _array(["FX_NONE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "particleParms": {"declPrt": prt_stem},
        },
        {
            "name": "shock_light",
            "type": "FX_LIGHT",
            "duration": 100.0,
            "looping": True,
            "fadeOutTime": 0.10,
            "startCondition": _array(["FX_NONE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "offset": {"x": 0.0, "y": 0.0, "z": 42.0},
            "color": l_col,
            "lightParms": {
                "radius": {"x": 90.0, "y": 90.0, "z": 90.0},
                "intensity": 0.70,
                "lightMtr": "lights/gaus_flicker_01",
            },
        },
    ]
    _write(mod_dir, fx_stem + ".decl", _decl({"editEvents": _array(events)}))
    _write(mod_dir, ent_stem + ".decl", f'{{\n\tinherit = "func/fx";\n\tedit = {{\n\t\tfxEffect = "{fx_stem}";\n\t}}\n}}\n')
    return f"waw/{suffix}_fx"


def _tesla_impact_events(mod_dir, weapon_name, upgraded):
    """Crackling electric impact burst + controlled flash light on Wunderwaffe DG-2 / DG-3 JZ hit."""
    stem = f"particles/weapon_fx/{weapon_name}_impact"
    if upgraded:
        c_main = (1.0, 0.18, 0.10, 0.90)
        c_core = (1.0, 0.56, 0.36, 0.95)
        l_col = {"x": 1.0, "y": 0.18, "z": 0.10, "w": 1.0}
    else:
        c_main = (0.24, 0.88, 1.0, 0.90)
        c_core = (0.76, 0.96, 1.0, 0.95)
        l_col = {"x": 0.25, "y": 0.86, "z": 1.0, "w": 1.0}
    box = {"b": {"b[0]": dict.fromkeys("xyz", -120.0), "b[1]": dict.fromkeys("xyz", 120.0)}}
    bolt_gp = {"genericParm": {"genericParm[0]": _parm(0.75), "genericParm[3]": _parm(0.55)}}
    flash = {
        "stageName": "impact_flash",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/weapons/muzzleflash_front_l",
            "totalParticles": 1,
            "cycles": 1,
            "spawnBunching": 0,
            "particleLife": _parm(0.14, 0.18, 0.15),
        },
        "size": {"size": _axis("size", [_parm(40.0, 12.0, 0.20)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_core]),
            "fadeInFraction": 0.0,
            "fadeOutFraction": 0.78,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 2,
            "numRows": 2,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(16.0),
        },
    }
    arcs = {
        "stageName": "impact_arcs",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/electric/electric_bolts_round",
            "totalParticles": 5,
            "cycles": 1,
            "spawnBunching": 0,
            "particleLife": _parm(0.14, 0.26, 0.22),
            "textureFlipS": "PTEXTURE_FLIP_RANDOM",
            "textureFlipT": "PTEXTURE_FLIP_RANDOM",
        },
        "emissionSpace": {"emitWorldSpace": True},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 85.0}},
        "speed": {"speed": _axis("speed", [_parm(55.0, 95.0, 0.35), _parm(55.0, 95.0, 0.35), _parm(55.0, 95.0, 0.35)])},
        "size": {"size": _axis("size", [_parm(14.0, 32.0, 0.22)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_main]),
            "fadeInFraction": 0.04,
            "fadeOutFraction": 0.65,
            "softParticleAlphaScale": 0.125,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 4,
            "numRows": 1,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(18.0),
        },
        "genericParm": bolt_gp,
    }
    tendrils = {
        "stageName": "impact_tendrils",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/electric/electric_bolts_dir",
            "totalParticles": 8,
            "cycles": 1,
            "spawnBunching": 0,
            "particleLife": _parm(0.10, 0.20, 0.22),
        },
        "emissionSpace": {"emitWorldSpace": True},
        "orientation": {"type": "POR_AIMED", "segmentLength": 34.0, "orientToVelOnly": True},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 85.0}},
        "speed": {"speed": _axis("speed", [_parm(110.0, 185.0, 0.35), _parm(110.0, 185.0, 0.35), _parm(110.0, 185.0, 0.35)])},
        "size": {"size": _axis("size", [_parm(10.0, 22.0, 0.22)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_main]),
            "fadeInFraction": 0.0,
            "fadeOutFraction": 0.65,
            "softParticleAlphaScale": 0.125,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": bolt_gp,
    }
    _particle_file(mod_dir, stem, [flash, arcs, tendrils], 400)
    return [
        {
            "name": "tesla_impact_burst",
            "type": "FX_PARTICLE",
            "duration": 0.40,
            "looping": False,
            "startCondition": _array(["FX_PROJECTILE_EXPLODE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_START_POS",
            "rotationType": "FX_ROT_START_AXIS",
            "particleParms": {"declPrt": stem},
        },
        {
            "name": "tesla_impact_light",
            "type": "FX_LIGHT",
            "duration": 0.22,
            "looping": False,
            "fadeOutTime": 0.18,
            "startCondition": _array(["FX_PROJECTILE_EXPLODE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_START_POS",
            "rotationType": "FX_ROT_START_AXIS",
            "color": l_col,
            "lightParms": {
                "radius": {"x": 85.0, "y": 85.0, "z": 85.0},
                "intensity": 0.60,
                "lightMtr": "lights/gaus",
            },
        },
    ]


def _raygun_impact_events(mod_dir, weapon_name, upgraded):
    """Punchy WaW Ray Gun / Porter's X2 plasma impact detonation + shock ring + radial sparks."""
    stem = f"particles/weapon_fx/{weapon_name}_impact"
    if upgraded:
        c_core = (1.0, 0.72, 0.52, 0.98)
        c_ring = (1.0, 0.18, 0.08, 0.95)
        c_cloud = (1.0, 0.24, 0.10, 0.82)
        c_spark = (1.0, 0.52, 0.24, 0.98)
        l_col = {"x": 1.0, "y": 0.20, "z": 0.10, "w": 1.0}
    else:
        c_core = (0.72, 1.0, 0.76, 0.98)
        c_ring = (0.14, 1.0, 0.34, 0.95)
        c_cloud = (0.12, 0.94, 0.32, 0.82)
        c_spark = (0.48, 1.0, 0.56, 0.98)
        l_col = {"x": 0.16, "y": 1.0, "z": 0.36, "w": 1.0}
    box = {"b": {"b[0]": dict.fromkeys("xyz", -160.0), "b[1]": dict.fromkeys("xyz", 160.0)}}
    flash = {
        "stageName": "raygun_impact_core",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/weapons/muzzleflash_front_l",
            "totalParticles": 2,
            "cycles": 1,
            "spawnBunching": 0,
            "particleLife": _parm(0.16, 0.24, 0.12),
        },
        "size": {"size": _axis("size", [_parm(76.0, 20.0, 0.18)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_core]),
            "fadeInFraction": 0.0,
            "fadeOutFraction": 0.72,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 2,
            "numRows": 2,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(18.0),
        },
    }
    ring = {
        "stageName": "raygun_impact_ring",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/fire/fir_shockwave",
            "totalParticles": 2,
            "cycles": 1,
            "spawnBunching": 0,
            "particleLife": _parm(0.24, 0.34, 0.12),
        },
        "size": {"size": _axis("size", [_parm(18.0, 118.0, 0.15)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_ring]),
            "fadeInFraction": 0.02,
            "fadeOutFraction": 0.65,
            "softParticleAlphaScale": 0.08,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
        "genericParm": {"genericParm": {"genericParm[0]": _parm(1.0), "genericParm[3]": _parm(1.0)}},
    }
    plasma = {
        "stageName": "raygun_impact_plasma",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/weapons/bfg_noisy_energy",
            "totalParticles": 8,
            "cycles": 1,
            "spawnBunching": 0,
            "particleLife": _parm(0.28, 0.44, 0.18),
            "textureFlipS": "PTEXTURE_FLIP_RANDOM",
            "textureFlipT": "PTEXTURE_FLIP_RANDOM",
        },
        "emissionSpace": {"emitWorldSpace": True},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 85.0}},
        "speed": {"speed": _axis("speed", [_parm(70.0, 125.0, 0.35), _parm(70.0, 125.0, 0.35), _parm(70.0, 125.0, 0.35)])},
        "size": {"size": _axis("size", [_parm(26.0, 74.0, 0.22)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_cloud]),
            "fadeInFraction": 0.04,
            "fadeOutFraction": 0.58,
            "softParticleAlphaScale": 0.08,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
    }
    sparks = {
        "stageName": "raygun_impact_sparks",
        "bounds": box,
        "systemProperties": {
            "material": "textures/effects/particles/electric/electric_bolts_dir",
            "totalParticles": 16,
            "cycles": 1,
            "spawnBunching": 0,
            "particleLife": _parm(0.26, 0.44, 0.25),
        },
        "emissionSpace": {"emitWorldSpace": True},
        "orientation": {"type": "POR_AIMED", "segmentLength": 30.0, "orientToVelOnly": True},
        "direction": {"type": "PDIR_CONE", "parms": {"parms[0]": 85.0}},
        "speed": {"speed": _axis("speed", [_parm(190.0, 320.0, 0.35), _parm(190.0, 320.0, 0.35), _parm(170.0, 300.0, 0.35)])},
        "gravity": {"world": True, "gravity": _parm(-220.0, -260.0)},
        "size": {"size": _axis("size", [_parm(10.0, 20.0, 0.25)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in c_spark]),
            "fadeInFraction": 0.0,
            "fadeOutFraction": 0.65,
            "softParticleAlphaScale": 0.125,
            "entityColorBlendVal": 0,
            "minShadowVal": 1,
        },
    }
    _particle_file(mod_dir, stem, [flash, ring, plasma, sparks], 520)
    return [
        {
            "name": "raygun_impact_burst",
            "type": "FX_PARTICLE",
            "duration": 0.52,
            "looping": False,
            "startCondition": _array(["FX_PROJECTILE_EXPLODE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_START_POS",
            "rotationType": "FX_ROT_START_AXIS",
            "particleParms": {"declPrt": stem},
        },
        {
            "name": "raygun_impact_light",
            "type": "FX_LIGHT",
            "duration": 0.18,
            "looping": False,
            "fadeOutTime": 0.15,
            "startCondition": _array(["FX_PROJECTILE_EXPLODE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_START_POS",
            "rotationType": "FX_ROT_START_AXIS",
            "color": l_col,
            "lightParms": {
                "radius": {"x": 90.0, "y": 90.0, "z": 90.0},
                "intensity": 0.70,
                "lightMtr": "lights/gaus",
            },
        },
    ]


def _write_raygun_impact_table(mod_dir, upgraded, sound_map):
    """Emit dedicated Ray Gun glowing green/red scorched plasma crater impact table."""
    from mounts.cod_waw.codwaw.impactfx import SURFACE_SLOTS
    ref = "decls/projectileimpacteffect/weapon_hits/" + ("raygun_pap" if upgraded else "raygun_base")
    tint = ({"x": 1.0, "y": 0.16, "z": 0.08, "w": 10.0} if upgraded
            else {"x": 0.16, "y": 1.0, "z": 0.34, "w": 10.0})
    snd = sound_map.get("weap_rgun_exp")
    slots = {}
    for target, surface in SURFACE_SLOTS.items():
        if surface.startswith("flesh_") or surface == "water":
            slots[target] = {
                "particleImpact": _array([]),
                "decalMaterial": _array([]),
                "sndImpact": snd,
                "sndImpact_local": None,
            }
        else:
            slots[target] = {
                "particleImpact": _array([]),
                "decalMaterial": _array(["textures/effects/decals/impacts/bullethole_metal_large"]),
                "decalSize": 46.0,
                "decalLifetime": 7500,
                "decalFadeOutTime": 1000,
                "decalEmissiveLifetime": 1200,
                "decalEmmissiveTint": tint,
                "sndImpact": snd,
                "sndImpact_local": None,
            }
    _write(mod_dir, ref + ".decl", write(Node("", children=[Node("inherit", quote("default")), _node("edit", slots)])))
    return ref


def _write_tesla_impact_table(mod_dir, upgraded, sound_map):
    """Emit dedicated Wunderwaffe charred scorch decal + glowing emissive impact table."""
    from mounts.cod_waw.codwaw.impactfx import SURFACE_SLOTS
    ref = "decls/projectileimpacteffect/weapon_hits/" + ("tesla_dg3" if upgraded else "tesla_dg2")
    tint = ({"x": 1.0, "y": 0.14, "z": 0.08, "w": 16.0} if upgraded
            else {"x": 0.20, "y": 0.78, "z": 1.0, "w": 14.0})
    snd = sound_map.get("wpn_tesla_proj_impact")
    slots = {}
    for target, surface in SURFACE_SLOTS.items():
        if surface.startswith("flesh_") or surface == "water":
            slots[target] = {
                "particleImpact": _array([]),
                "decalMaterial": _array([]),
                "sndImpact": snd,
                "sndImpact_local": None,
            }
        else:
            slots[target] = {
                "particleImpact": _array([]),
                "decalMaterial": _array(["textures/effects/decals/impacts/bullethole_metal_large"]),
                "decalSize": 56.0,
                "decalLifetime": 8000,
                "decalFadeOutTime": 1000,
                "decalEmissiveLifetime": 1200,
                "decalEmmissiveTint": tint,
                "sndImpact": snd,
                "sndImpact_local": None,
            }
    _write(mod_dir, ref + ".decl", write(Node("", children=[Node("inherit", quote("default")), _node("edit", slots)])))
    return ref


def _raygun_beam_events(mod_dir, weapon_name, upgraded):
    """Bright glowing energy core + dynamic light accompanying Ray Gun / Porter's X2 rings."""
    stem = f"particles/weapon_fx/{weapon_name}_beam"
    if upgraded:
        rgb = (1.0, 0.16, 0.08, 1.0)
        l_col = {"x": 1.0, "y": 0.18, "z": 0.08, "w": 1.0}
    else:
        rgb = (0.12, 1.0, 0.34, 1.0)
        l_col = {"x": 0.15, "y": 1.0, "z": 0.35, "w": 1.0}
    core = {
        "stageName": "beam_core",
        "bounds": {"b": {"b[0]": dict.fromkeys("xyz", -48.0), "b[1]": dict.fromkeys("xyz", 48.0)}},
        "systemProperties": {
            "material": "textures/effects/particles/fire/fire_jet",
            "totalParticles": 1,
            "cycles": 1,
            "particleLife": _parm(0.24, 0.28),
        },
        "emissionSpace": {"emitWorldSpace": True},
        "size": {"size": _axis("size", [_parm(7.5, 2.0)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in rgb]),
            "fadeInFraction": 0.0,
            "fadeOutFraction": 0.55,
            "entityColorBlendVal": 0,
        },
    }
    _particle_file(mod_dir, stem, [core], 350)
    stops = ["FX_PROJECTILE_EXPLODE", "FX_PROJECTILE_EXPLODE_ALT", "FX_PROJECTILE_EXPLODE_AIR", "FX_PROJECTILE_STOP"]
    return [
        {
            "name": "raygun_core",
            "type": "FX_PARTICLE",
            "duration": 1.0,
            "looping": True,
            "fadeOutTime": 0.1,
            "startCondition": _array(["FX_PROJECTILE_TRAIL"]),
            "stopCondition": _array(stops),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "particleParms": {"declPrt": stem, "trailSpacing": 12.0, "useSmokeSystem": True},
        },
        {
            "name": "raygun_light",
            "type": "FX_LIGHT",
            "duration": 1.0,
            "looping": True,
            "fadeOutTime": 0.1,
            "startCondition": _array(["FX_PROJECTILE_LAUNCH"]),
            "stopCondition": _array(stops),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "color": l_col,
            "lightParms": {"radius": {"x": 64.0, "y": 64.0, "z": 64.0}, "intensity": 0.55, "lightMtr": "lights/gaus"},
        },
    ]


def _rocket_thruster_events(mod_dir, weapon_name):
    """Crisp animated orange thruster core + dynamic flight light for WaW rocket launchers."""
    stem = f"particles/weapon_fx/{weapon_name}_thruster"
    thruster = {
        "stageName": "thruster",
        "bounds": {"b": {"b[0]": dict.fromkeys("xyz", -32.0), "b[1]": dict.fromkeys("xyz", 32.0)}},
        "systemProperties": {
            "material": "textures/effects/particles/fire/fir_side_m",
            "totalParticles": 1,
            "cycles": 1,
            "particleLife": _parm(0.14, 0.20),
        },
        "emissionSpace": {"emitWorldSpace": True},
        "size": {"size": _axis("size", [_parm(11.0, 2.5, 2.0)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(1.0), _parm(0.55), _parm(0.15), _parm(0.95)]),
            "fadeInFraction": 0.0,
            "fadeOutFraction": 0.65,
            "entityColorBlendVal": 0,
        },
        "texAnimation": {
            "type": "PANIM_TYPE_CYLE_RATE",
            "numColumns": 8,
            "numRows": 8,
            "startFrame": -1,
            "useFrameBlending": False,
            "rate": _parm(30.0),
        },
    }
    _particle_file(mod_dir, stem, [thruster], 250)
    stops = ["FX_PROJECTILE_EXPLODE", "FX_PROJECTILE_EXPLODE_ALT", "FX_PROJECTILE_EXPLODE_AIR", "FX_PROJECTILE_STOP"]
    return [
        {
            "name": "rocket_thruster",
            "type": "FX_PARTICLE",
            "duration": 1.0,
            "looping": True,
            "fadeOutTime": 0.1,
            "startCondition": _array(["FX_PROJECTILE_TRAIL"]),
            "stopCondition": _array(stops),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "particleParms": {"declPrt": stem, "trailSpacing": 9.0, "useSmokeSystem": True},
        },
        {
            "name": "rocket_light",
            "type": "FX_LIGHT",
            "duration": 1.0,
            "looping": True,
            "fadeOutTime": 0.1,
            "startCondition": _array(["FX_PROJECTILE_LAUNCH"]),
            "stopCondition": _array(stops),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "color": {"x": 1.0, "y": 0.52, "z": 0.16, "w": 1.0},
            "lightParms": {"radius": {"x": 130.0, "y": 130.0, "z": 130.0}, "intensity": 3.5, "lightMtr": "lights/gaus"},
        },
    ]


def _tesla_viewmodel_ambient_events(mod_dir, weapon_name, upgraded):
    """Ambient looping bulb flares, rear lamp glow, and coil light on real Wunderwaffe joints.

    Uses FX_WEAPON_BEGIN_RAISE (DOOM 2016's real weapon-equip looping FX condition, matching
    bfg_1st_rapid_beam_burn and power_weapon_gbf_1st) and multiTagUseType=FX_MULTI_TAG_USE_ALL
    on the authored j_bulb_1/j_bulb_2/j_bulb_3 and tag_fx_1 joints.
    """
    bulb_stem = f"particles/weapon_fx/{weapon_name}_bulbs"
    coil_stem = f"particles/weapon_fx/{weapon_name}_coil"
    if upgraded:
        rgb = (1.0, 0.22, 0.12, 0.95)
        l_col = {"x": 1.0, "y": 0.20, "z": 0.12, "w": 1.0}
    else:
        rgb = (0.28, 0.85, 1.0, 0.95)
        l_col = {"x": 0.25, "y": 0.82, "z": 1.0, "w": 1.0}
    bulb_stage = {
        "stageName": "bulb_glow",
        "bounds": {"b": {"b[0]": dict.fromkeys("xyz", -18.0), "b[1]": dict.fromkeys("xyz", 18.0)}},
        "systemProperties": {
            "material": "textures/effects/particles/electric/electric_bolts_round",
            "totalParticles": 4,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 0.45,
            "particleLife": _parm(0.32, 0.48),
        },
        "size": {"size": _axis("size", [_parm(0.95, 1.45, 0.22)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in rgb]),
            "fadeInFraction": 0.22,
            "fadeOutFraction": 0.28,
            "entityColorBlendVal": 0,
        },
    }
    _particle_file(mod_dir, bulb_stem, [bulb_stage], 1000)
    coil_stage = {
        "stageName": "coil_spark",
        "bounds": {"b": {"b[0]": dict.fromkeys("xyz", -18.0), "b[1]": dict.fromkeys("xyz", 18.0)}},
        "systemProperties": {
            "material": "textures/effects/particles/electric/electric_bolts_round",
            "totalParticles": 3,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 0.5,
            "particleLife": _parm(0.24, 0.36),
        },
        "size": {"size": _axis("size", [_parm(1.2, 2.0, 0.35)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in rgb]),
            "fadeInFraction": 0.15,
            "fadeOutFraction": 0.35,
            "entityColorBlendVal": 0,
        },
    }
    _particle_file(mod_dir, coil_stem, [coil_stage], 1000)
    return [
        {
            "name": "tesla_bulbs",
            "type": "FX_PARTICLE",
            "duration": 100.0,
            "looping": True,
            "fadeOutTime": 0.1,
            "multiTagUseType": "FX_MULTI_TAG_USE_ALL",
            "tagNames": _array(["j_bulb_1", "j_bulb_2", "j_bulb_3", "tag_fx_1"]),
            "startCondition": _array(["FX_WEAPON_BEGIN_RAISE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "particleParms": {"declPrt": bulb_stem},
        },
        {
            "name": "tesla_muzzle_coil",
            "type": "FX_PARTICLE",
            "duration": 100.0,
            "looping": True,
            "fadeOutTime": 0.1,
            "tagNames": _array(["tag_flash"]),
            "startCondition": _array(["FX_WEAPON_BEGIN_RAISE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "particleParms": {"declPrt": coil_stem},
        },
        {
            "name": "tesla_bulb_light",
            "type": "FX_LIGHT",
            "duration": 100.0,
            "looping": True,
            "fadeOutTime": 0.1,
            "multiTagUseType": "FX_MULTI_TAG_USE_ALL",
            "tagNames": _array(["j_bulb_2", "tag_fx_1"]),
            "startCondition": _array(["FX_WEAPON_BEGIN_RAISE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "color": l_col,
            "lightParms": {"radius": {"x": 14.0, "y": 14.0, "z": 14.0}, "intensity": 0.55, "lightMtr": "lights/gaus_flicker_01"},
        },
    ]


def _raygun_viewmodel_ambient_events(mod_dir, weapon_name, upgraded):
    """Ambient rear power-dial glow and soft energy light on Ray Gun / Porter's X2 tag_fx."""
    stem = f"particles/weapon_fx/{weapon_name}_dial"
    if upgraded:
        rgb = (1.0, 0.18, 0.10, 0.90)
        l_col = {"x": 1.0, "y": 0.18, "z": 0.10, "w": 1.0}
    else:
        rgb = (0.14, 1.0, 0.34, 0.90)
        l_col = {"x": 0.14, "y": 1.0, "z": 0.36, "w": 1.0}
    dial_stage = {
        "stageName": "dial_glow",
        "bounds": {"b": {"b[0]": dict.fromkeys("xyz", -12.0), "b[1]": dict.fromkeys("xyz", 12.0)}},
        "systemProperties": {
            "material": "textures/effects/particles/electric/electric_bolts_round",
            "totalParticles": 3,
            "cycles": 0,
            "spawnBunching": 1,
            "emissionTime": 0.5,
            "particleLife": _parm(0.35, 0.45),
        },
        "size": {"size": _axis("size", [_parm(0.50, 0.78, 0.12)] * 3)},
        "colorAttributes": {
            "baseColor": _axis("baseColor", [_parm(c) for c in rgb]),
            "fadeInFraction": 0.25,
            "fadeOutFraction": 0.25,
            "entityColorBlendVal": 0,
        },
    }
    _particle_file(mod_dir, stem, [dial_stage], 1000)
    return [
        {
            "name": "raygun_dial_fx",
            "type": "FX_PARTICLE",
            "duration": 100.0,
            "looping": True,
            "fadeOutTime": 0.1,
            "tagNames": _array(["tag_fx"]),
            "startCondition": _array(["FX_WEAPON_BEGIN_RAISE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "particleParms": {"declPrt": stem},
        },
        {
            "name": "raygun_dial_light",
            "type": "FX_LIGHT",
            "duration": 100.0,
            "looping": True,
            "fadeOutTime": 0.1,
            "tagNames": _array(["tag_fx"]),
            "startCondition": _array(["FX_WEAPON_BEGIN_RAISE"]),
            "stopCondition": _array(["FX_NONE"]),
            "originType": "FX_ORG_TRACK_POS",
            "rotationType": "FX_ROT_TRACK_AXIS",
            "color": l_col,
            "lightParms": {"radius": {"x": 10.0, "y": 10.0, "z": 10.0}, "intensity": 0.45, "lightMtr": "lights/gaus"},
        },
    ]


def _collect_reachable(graph, seeds):
    seen = set()
    stack = [s for s in seeds if s and s in graph]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        for st in graph[cur].stages:
            if st.kind == "runner" and st.asset in graph and st.asset not in seen:
                stack.append(st.asset)
    return seen


def write_weapon_fx(export_roots, weapondef, mod_dir, salt, *, zones, iwd, material_map, sound_map):
    """Return authored FX decl refs, the projectile surface mapping and a per-root coverage receipt."""
    f = weapondef.fields
    graph = _graph(weapondef, zones)
    muzzle_set = _collect_reachable(graph, (f.get("viewFlashEffect", "").lstrip(","),
                                            f.get("worldFlashEffect", "").lstrip(",")))
    trail_set = _collect_reachable(graph, (f.get("projTrailEffect", "").lstrip(","),))
    exp_set = _collect_reachable(graph, (f.get("projExplosionEffect", "").lstrip(","),))

    slots = {}
    mats, models, receipt = {}, {}, {}
    for name, effect in graph.items():
        role = "trail" if name in trail_set else ("explosion" if name in exp_set else "muzzle")
        is_muzzle = name in muzzle_set and role == "muzzle"
        rows = []
        for j, s in enumerate(effect.stages):
            tint = (1., 1., 1.)
            radius = 0.
            emissive_flash = False
            additive = False
            if s.kind == "decal" or (not s.asset and s.kind not in ("light", "spotlight")):
                continue
            if s.kind in ("sound", "runner"):
                rows.append({"kind": s.kind, "ref": s.asset})
                continue
            if s.kind == "model":
                if s.asset not in models:
                    models[s.asset] = _shell(export_roots, mod_dir, salt, s.asset, material_map)
                static, material, radius = models[s.asset]
            elif s.kind in ("light", "spotlight"):
                acts = _muzzle_lights(s, mod_dir)
                if acts:
                    rows.append({"kind": "light", "ref": None, "actions": acts,
                                 "track_attachment": s.flags & 0xc0 == 0x80})
                continue
            elif s.kind in ("billboard", "oriented", "line", "tail", "trail", "cloud"):
                if _is_distortion_material(export_roots, s.asset):
                    continue
                mat_key = (s.asset, is_muzzle)
                if mat_key not in mats:
                    mats[mat_key] = _sprite(export_roots, iwd, mod_dir, s.asset, muzzle=is_muzzle)
                static = None
                sprite = mats[mat_key]
                material, tint, emissive_flash, additive = sprite.ref, sprite.tint, sprite.emissive_flash, sprite.additive
            else:
                continue
            role_tag = f"_{role}" if role != "muzzle" else ""
            prt = "particles/weapon_fx/" + name + role_tag + "_" + str(j)
            particle = _particle(s, material, static, tint=tint, model_radius=radius,
                                 own_color=static is None, emissive_flash=emissive_flash,
                                 role=role, additive=additive)
            _particle_file(mod_dir, prt, [particle], max(50, sum(s.life) + sum(s.delay)))
            spacing = 32.0 if (s.group == "emission" or "ring" in str(s.asset).lower()) else (18.0 if additive else 14.0)
            rows.append({"kind": s.kind, "ref": prt, "source_asset": s.asset, "impact": s.impact,
                         "track_attachment": s.flags & 0xc0 == 0x80 and s.kind != "model",
                         "looping": s.group == "loop" and s.spawn[1] in (0, 0x7fffffff),
                         "trail_spacing": spacing,
                         "duration": max(0.05, (sum(s.life) + sum(s.delay)) / 1000)})
        receipt[name] = rows

    def events_for(name, condition, tag, ancestry=(), *, stop_conditions=("FX_NONE",), force_loop=False,
                   smoke_trail=False):
        if not name or name not in receipt or name in ancestry:
            if name in ancestry:
                raise ValueError(f"Recursive weapon FX graph at {name}")
            return []
        result = []
        for row in receipt[name]:
            ref = row["ref"]
            if row["kind"] == "runner":
                result.extend(events_for(ref, condition, tag, (*ancestry, name),
                                         stop_conditions=stop_conditions, force_loop=force_loop,
                                         smoke_trail=smoke_trail))
                continue
            event = {"name": f"{tag or 'proj'}_{len(result)}_{row['kind']}",
                     "startCondition": _array([condition]), "stopCondition": _array(list(stop_conditions)),
                     "originType": "FX_ORG_START_POS", "rotationType": "FX_ROT_START_AXIS"}
            if tag:
                event["tagNames"] = _array([tag])
            if row.get("track_attachment") or force_loop:
                event.update(originType="FX_ORG_TRACK_POS", rotationType="FX_ROT_TRACK_AXIS")
            if force_loop or row.get("looping"):
                event["looping"] = True
            if row["kind"] == "light":
                for light in row["actions"]:
                    ev = {**event, **light}
                    if smoke_trail:
                        ev["startCondition"] = _array(["FX_PROJECTILE_LAUNCH"])
                        ev["looping"] = True
                    result.append(ev)
                continue
            if row["kind"] == "sound":
                if ref in sound_map:
                    event.update(type="FX_SOUND", soundParms={"sound": sound_map[ref]})
                    result.append(event)
                continue
            parms = {"declPrt": ref}
            if smoke_trail:
                event["fadeOutTime"] = 0.2
                parms["trailSpacing"] = row.get("trail_spacing", 14.0)
                parms["useSmokeSystem"] = True
            event.update(type="FX_PARTICLE", duration=row["duration"], particleParms=parms)
            result.append(event)
        return result

    wtype = f.get("weaponType", "bullet").lower()
    wclass = f.get("weaponClass", "").lower()
    is_tesla = wtype == "projectile" and f.get("impactType") == "tank_shell" and weapondef.number("damage") <= 1
    is_raygun = "ray_gun" in weapondef.name.lower()
    upgraded = "upgraded" in weapondef.name.lower()

    def _attenuate_lights(ev_list, *, intensity_scale, radius_scale, max_lights=1):
        out, kept = [], 0
        for ev in ev_list:
            if ev.get("type") == "FX_LIGHT":
                if kept >= max_lights:
                    continue
                kept += 1
                lp = dict(ev.get("lightParms", {}))
                if "intensity" in lp:
                    lp["intensity"] = round(float(lp["intensity"]) * intensity_scale, 4)
                if isinstance(lp.get("radius"), dict):
                    lp["radius"] = {k: round(float(v) * radius_scale, 3) for k, v in lp["radius"].items()}
                ev = {**ev, "lightParms": lp}
            out.append(ev)
        return out

    for view, root, shell, last, dest in (("view", "viewFlashEffect", "viewShellEjectEffect", "viewLastShotEjectEffect", "weaponFX"),
                                          ("world", "worldFlashEffect", "worldShellEjectEffect", "worldLastShotEjectEffect", "thirdPersonWeaponFX")):
        if f.get(last) and f[last] != f.get(shell):
            raise ValueError(f"{weapondef.name}: source uses a distinct last-shot shell effect")
        if wtype == "gas":
            start_key = "weap_flamethrower_start" if view == "view" else "weap_flamethrower_start_3p"
            muzzle = _flamethrower_stream_events(mod_dir, weapondef.name + "_" + view, upgraded,
                                                 start_sound=sound_map.get(start_key))
            eject = []
        else:
            muzzle = events_for(f.get(root, "").lstrip(","), "FX_WEAPON_START_FIRE", "tag_flash")
            if is_raygun or is_tesla:
                muzzle = _attenuate_lights(muzzle, intensity_scale=0.38, radius_scale=0.45, max_lights=1)
            eject = events_for(f.get(shell, "").lstrip(","), "FX_WEAPON_START_FIRE", "tag_brass")
            if is_tesla and view == "view":
                eject.extend(_tesla_viewmodel_ambient_events(mod_dir, weapondef.name, upgraded))
            elif is_raygun and view == "view":
                eject.extend(_raygun_viewmodel_ambient_events(mod_dir, weapondef.name, upgraded))
        fx = "effects/weapon_fx/" + weapondef.name + "_" + view
        for n, event in enumerate(muzzle + eject):
            event["name"] = f"{view}_{n}"
        _write(mod_dir, fx + ".decl", _decl({"editEvents": _array(muzzle + eject)}))
        slots[dest] = fx
    # Emit projectile flight + explosion FX decl when the source weapon carries trail or explosion FX.
    proj_trail = f.get("projTrailEffect", "").lstrip(",")
    proj_exp = f.get("projExplosionEffect", "").lstrip(",")
    if proj_trail or proj_exp:
        trail_events = events_for(proj_trail, "FX_PROJECTILE_TRAIL", "",
                                  stop_conditions=("FX_PROJECTILE_EXPLODE", "FX_PROJECTILE_EXPLODE_ALT",
                                                   "FX_PROJECTILE_EXPLODE_AIR", "FX_PROJECTILE_STOP"),
                                  force_loop=True, smoke_trail=True)
        if is_tesla:
            trail_events = _attenuate_lights(trail_events, intensity_scale=0.40, radius_scale=0.40, max_lights=1)
        if "raygun" in proj_trail.lower():
            trail_events = [e for e in trail_events if e.get("type") != "FX_LIGHT"]
            trail_events.extend(_raygun_beam_events(mod_dir, weapondef.name, upgraded))
        elif wclass == "rocketlauncher":
            trail_events.extend(_rocket_thruster_events(mod_dir, weapondef.name))
        if is_tesla:
            # Emit a dedicated tintable Wunderwaffe electric arc ribbon (width 18, pure electricalarc)
            # and precache it + arccannon_sub + lightning_3rd_charged on the flying bolt.
            _write(mod_dir, "decls/ribbon/waw/tesla_arc.decl", _decl({
                "material": "textures/ribbons/electricalarc",
                "duration": 2000,
                "startWidth": 18,
                "endWidth": 18,
                "textureRepeat": True,
                "textureRepeatDistance": 256,
                "nodeSubdivision": 70,
                "minNodeDistance": 10,
                "turbulence": {
                    "frequency": 0.02,
                    "magnitude": 1.0,
                    "velocity": 100.0,
                    "magic": {"x": 0.73, "y": 1.37, "z": 1.13, "w": 1.73},
                },
                "turbulenceAsElectricityTimeMin": 0.08,
                "turbulenceAsElectricityTimeMax": 0.22,
                "turbulenceAsElectricity": True,
            }))
            trail_events.append({
                "name": "tesla_bolt_ribbon",
                "type": "FX_RIBBON",
                "duration": 2.5,
                "startCondition": _array(["FX_PROJECTILE_LAUNCH"]),
                "stopCondition": _array(["FX_PROJECTILE_EXPLODE", "FX_PROJECTILE_EXPLODE_ALT",
                                         "FX_PROJECTILE_EXPLODE_AIR", "FX_PROJECTILE_STOP"]),
                "originType": "FX_ORG_TRACK_POS",
                "rotationType": "FX_ROT_TRACK_AXIS",
                "ribbonParms": {"declRibbon": "decls/ribbon/waw/tesla_arc"},
            })
            trail_events.append({
                "name": "tesla_bolt_sub_ribbon",
                "type": "FX_RIBBON",
                "duration": 2.5,
                "startCondition": _array(["FX_PROJECTILE_LAUNCH"]),
                "stopCondition": _array(["FX_PROJECTILE_EXPLODE", "FX_PROJECTILE_EXPLODE_ALT",
                                         "FX_PROJECTILE_EXPLODE_AIR", "FX_PROJECTILE_STOP"]),
                "originType": "FX_ORG_TRACK_POS",
                "rotationType": "FX_ROT_TRACK_AXIS",
                "ribbonParms": {"declRibbon": "arccannon_sub"},
            })
            trail_events.append({
                "name": "tesla_bolt_charge_ribbon",
                "type": "FX_RIBBON",
                "duration": 2.5,
                "startCondition": _array(["FX_PROJECTILE_LAUNCH"]),
                "stopCondition": _array(["FX_PROJECTILE_EXPLODE", "FX_PROJECTILE_EXPLODE_ALT",
                                         "FX_PROJECTILE_EXPLODE_AIR", "FX_PROJECTILE_STOP"]),
                "originType": "FX_ORG_TRACK_POS",
                "rotationType": "FX_ROT_TRACK_AXIS",
                "ribbonParms": {"declRibbon": "lightning_3rd_charged"},
            })
        if is_raygun:
            exp_events = _raygun_impact_events(mod_dir, weapondef.name, upgraded)
        else:
            exp_events = events_for(proj_exp, "FX_PROJECTILE_EXPLODE", "")
        if is_tesla:
            exp_events.extend(_tesla_impact_events(mod_dir, weapondef.name, upgraded))
        pfx = "effects/weapon_fx/" + weapondef.name + "_proj"
        for n, event in enumerate(trail_events + exp_events):
            event["name"] = f"proj_{n}"
        _write(mod_dir, pfx + ".decl", _decl({"editEvents": _array(trail_events + exp_events)}))
        slots["projectileFX"] = pfx
    from mounts.cod_waw.codwaw.impactfx import write_impacts
    if proj_exp:
        fields, coverage = write_impacts(export_roots, weapondef, mod_dir, salt, zones, iwd, material_map, sound_map,
                                         suppress_particles=True)
    else:
        fields, coverage = write_impacts(export_roots, weapondef, mod_dir, salt, zones, iwd, material_map, sound_map)
    if is_tesla:
        tesla_tbl = _write_tesla_impact_table(mod_dir, upgraded, sound_map)
        fields = {**fields, "impactEffectTable": tesla_tbl, "impactEffectTableQuad": tesla_tbl}
    elif is_raygun:
        raygun_tbl = _write_raygun_impact_table(mod_dir, upgraded, sound_map)
        fields = {**fields, "impactEffectTable": raygun_tbl, "impactEffectTableQuad": raygun_tbl}
    return {**slots, "projectile_fields": fields,
            "coverage": {"effects": receipt, "impact_class": f["impactType"], **coverage}}
