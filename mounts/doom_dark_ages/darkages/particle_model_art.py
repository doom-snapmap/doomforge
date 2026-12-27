"""Author finite world-space mesh bursts as 2016 FX_MODEL actions with transform tables."""

from hashlib import sha256
import math
import re
import struct
from weakref import WeakKeyDictionary

import numpy as np
from PIL import Image

from mounts.sdk.core.decl.decltext import Node, quote, unquote
from mounts.doom_dark_ages.darkages import particle_curve, particle_kinematics
from mounts.doom_dark_ages.darkages.read.image import image_info, raw_mips
from mounts.doom_dark_ages.darkages.read.presentation import edit, items, stage_material, value
from mounts.doom_dark_ages.darkages.particle_stage import colour_ramp, emission_factor, modifiers, rgba, soft_distance
from mounts.sdk.doom2016.effects import particle_motion
from mounts.sdk.doom2016.effects.materials import TAIL
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.model.particle import STOCK_MAX_PARTICLE_VERTICES
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def _write(folder, ref, data):
    path = folder / ref
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def _geometry(body, dimensions=(1., 1., 1.), uv_transform=None, matrix=None):
    count, = struct.unpack_from(">I", body, 4)
    if not count or count % 4 or len(body) != 8 + count * 80:
        raise ValueError("invalid v4 static particle mesh geometry")
    transform = (matrix @ np.diag(dimensions)) if matrix is not None else (
        np.diag(dimensions) if dimensions != (1., 1., 1.) else None)
    normal_xf = np.linalg.inv(transform).T if transform is not None else None
    flip_winding = bool(transform is not None and np.linalg.det(transform) < 0)
    vertices, positions, indices = [], [], []
    for offset in range(8, len(body), 80):
        vertex = body[offset:offset + 80]
        if any(vertex[12:20]) or any(vertex[40:]):
            raise ValueError("untranslated v4 particle vertex attributes")
        raw_pos = struct.unpack_from(">3f", vertex)
        if transform is not None:
            pos = tuple(float(v) * UNITS_PER_METRE for v in (transform @ raw_pos))
        else:
            pos = tuple(x * UNITS_PER_METRE for x in raw_pos)
        uv = struct.unpack_from(">2f", vertex, 32)
        if uv_transform:
            su, sv, du, dv, cu, cv, clockwise = uv_transform
            u, v = ((uv[0] + du - cu) * su + cu, (uv[1] + dv - cv) * sv + cv)
            if clockwise:
                u, v = 1-v, u
            uv = u, v
        normal, tangent = vertex[20:24], vertex[24:28]
        if transform is not None:
            def rescale(packed, xf):
                direction = xf @ np.array([b - 127.5 for b in packed[:3]])
                n = float(np.linalg.norm(direction))
                if n <= 1e-12:
                    return packed
                return bytes(min(255, max(0, round(127.5 * (1 + x/n)))) for x in direction) + packed[3:]
            normal = rescale(normal, normal_xf)
            tangent = rescale(tangent, transform)
        vertices.append(bmodel.make_vertex(pos, uv, normal, tangent, vertex[28:32]))
        positions.append(pos)
    # The four stream corners make a strip (0,1,3), (0,3,2). A triangle repeats its last corner.
    for base in range(0, count, 4):
        tris = ((base, base + 3, base + 1), (base, base + 2, base + 3)) if flip_winding else (
            (base, base + 1, base + 3), (base, base + 3, base + 2))
        for tri in tris:
            if len({positions[i] for i in tri}) == 3:
                indices.extend(tri)
    mins, maxs = zip(*[(min(axis), max(axis)) for axis in zip(*positions)])
    # Each FX action overrides this stock material. Binary model bytes can be shared across mod salts.
    return bmodel.emit(bmodel.EDITOR_HEADER, b"_white", vertices, indices, mins, maxs), len(indices) // 3


def blends_strip_frames(stage, atlas):
    return math.prod(atlas) > 1 and stage.scalar("texture", "animation", "useFrameBlending", default="true") == "true"


_default_particle_images = WeakKeyDictionary()


def _custom_particle_image(catalog, parms, slot):
    image = unquote(parms.scalar(slot, "filePath", default='""')).lower().removesuffix(".tga")
    if not image:
        return False
    defaults = _default_particle_images.setdefault(catalog, {})
    if slot not in defaults:
        asset = catalog.group_assets("init", "renderparm", [slot]).get(slot)
        match = asset and re.search(rb'\bTex2D\s+streamed\s+(\S+)', catalog.body(asset), re.I)
        if not match:
            raise ValueError(f"source render parameter {slot} has no default image")
        defaults[slot] = match[1].decode().lower().removesuffix(".tga")
    return image != defaults[slot]


def ribbon_optical_motion(catalog, material, stage, atlas):
    parms = material.get("Parms")
    strength = stage.find("texture", "flowMapping", "strength")
    if strength and (float(strength.scalar("baseValue", default="0")) or any(modifiers(strength))):
        if _custom_particle_image(catalog, parms, "particleflowmap"):
            raise ValueError("the animated ribbon uses a separate time-dependent particle flow map")
    scale = tuple(float(parms.scalar("particlemotionvectorscale", axis, default="0")) / cells
                  for axis, cells in zip("xy", atlas))
    return scale if any(scale) and _custom_particle_image(catalog, parms, "particlemotionmap") else None


def _material(catalog, folder, source, stage, stage_name, *, strip_atlas=None, strip_gain=1., opacity_peak=None, instance_mesh=False, material_clock=False, mesh_flipbook=False):
    from mounts.doom_dark_ages.darkages.particles import _source_image, _texture_map, write_colour_ramp

    material = edit(catalog, "material2", source)
    distortion = unquote(material.scalar("Passes", "MATERIALPASS_DISTORTION", "prog", default='""')).lower() == "gpuparticlerenderdistortion"
    if not distortion and unquote(material.scalar("Passes", "MATERIALPASS_BLEND", "prog", default='""')).lower() != "uberparticles":
        raise ValueError("model burst requires a particle blend or distortion material")
    tex = material.find("Parms", "particletexturemap")
    path = unquote(tex.scalar("filePath", default='""')) if tex else ""
    fmt_hint = unquote(tex.scalar("options", "format", default='""')).casefold().removeprefix("fmt_") if tex else ""
    image = _source_image(catalog, path, fmt_hint or ("bc3" if distortion else "bc5"))
    if not image:
        raise ValueError("model burst requires the source BC5 luminance and opacity map")
    _, size, fmt = image_info(catalog, image)
    if (distortion and fmt not in (11,34)) or (not distortion and fmt != 25 and not (strip_atlas and fmt == 23)):
        raise ValueError("model burst requires the source BC5 luminance and opacity map")
    gradient = stage.find("color", "colorGradient")
    blend = bool(strip_atlas and (not instance_mesh or mesh_flipbook) and blends_strip_frames(stage, strip_atlas))
    raw_ramp = blend and gradient is not None
    channel = gradient.scalar("sourceChannel") if gradient else None
    alpha_ramp = channel == '"PGRADIENT_MAP_MODE_ALPHA"'
    palette = None
    key = image.entry.name
    if gradient and not raw_ramp:
        ramp = colour_ramp(gradient)
        stops = ramp[:, 0, :] if alpha_ramp else ramp[0, :, :]
        fractions = np.linspace(0., 1., 256)
        palette = np.array([np.interp(fractions, np.linspace(0., 1., 8), curve / 255.) for curve in stops.T])
        if strip_atlas and not instance_mesh:
            # Native ribbonblend samples linear RGB. BasicBlend decodes the sampled RGB itself.
            rgb = palette[:3]
            palette[:3] = rgb * (rgb * (rgb * .305306011 + .682171111) + .012522878)
        key += "/gradient8/" + sha256(stops.tobytes()).hexdigest() + "/" + channel
    else:
        key += "[]"
    if strip_atlas:
        clockwise = not material_clock and stage.scalar("texture","rotation") == '"PTEXTURE_ROTATE_90_CW"'
        key += f"/particle-gradient8-bc3/{strip_atlas}/{clockwise and not blend}/{channel}"
        if palette is not None and not instance_mesh:
            key += "/linear-rgb"
    stem = "presentation/model_" + sha256(key.encode()).hexdigest()[:16]
    target = "images/" + stem + ".bimage"
    if raw_ramp:
        texture = _texture_map(catalog, material.get("Parms"), folder, raw=True)
        if not texture:
            raise ValueError("a ribbon colour ramp requires the original particle atlas")
        target = texture.removesuffix(".tga") + ".bimage"
    elif not (folder / target).exists():
        target_format = bimage.FMT_BC3 if distortion or strip_atlas else bimage.FMT_RGBA8
        tex = bimage.Bimage(width=size[0], height=size[1], fmt_block=bytes((target_format,0,0,0,5,0,0,0,0,0)))
        for _, dim, blocks in raw_mips(catalog, image, max(size)):
            if distortion:
                if min(dim) < 4:
                    break
                tex.mips.append(bimage.BimageMip(len(tex.mips), 0, *dim, blocks))
                continue
            if fmt == 23:
                red, green, blue, alpha = Image.frombytes("RGBA", dim, blocks, "bcn", (7, "")).split()
                channels = [red, green, blue]
                lum = red
                if palette is not None:
                    alpha = green
            else:
                lum, alpha, _ = Image.frombytes("RGB", dim, blocks, "bcn", (5, "")).split()
                channels = [lum, lum, lum]
            if palette is not None:
                value_channel = alpha if alpha_ramp else lum
                channels = [value_channel.point(np.rint(255 * component).tolist()) for component in palette[:3]]
                if min(palette[3]) < 1:
                    mask = palette[3][np.asarray(value_channel)]
                    alpha = Image.fromarray(np.rint(np.asarray(alpha) * mask).astype("uint8"))
            pixels = Image.merge("RGBA", (*channels, alpha))
            if strip_atlas:
                cols, rows = strip_atlas
                if dim[0] < cols or dim[1] < rows:
                    break
                w, h = dim[0] // cols, dim[1] // rows
                if dim != (cols*w, rows*h):
                    raise ValueError("the ribbon atlas does not contain whole material cells")
                if clockwise and not blend:
                    tiles = np.asarray(pixels).reshape(rows,h,cols,w,4)
                    # Sample source (1-v, u) inside each cell; each index still selects its original frame.
                    dim = (cols*h, rows*w)
                    pixels = Image.fromarray(np.rot90(tiles, axes=(1,3)).reshape(dim[1],dim[0],4))
                    if not tex.mips:
                        tex.width, tex.height = dim
                data = pixels.tobytes("bcn", 3)
            else:
                data = pixels.tobytes()
            tex.mips.append(bimage.BimageMip(len(tex.mips), 0, *dim, data))
        _write(folder, target, bimage.serialize(tex))
    lines = [f'stageprogram\t{"particledistortion" if distortion else "basicblendtwoside"}', f'transmap\t"images/{stem}.tga"']
    if strip_atlas and (not instance_mesh or mesh_flipbook):
        lines = ["type\tsoftsurface" if mesh_flipbook else "type\tribbon", f'transmap\t"{target.removesuffix(".bimage")}.tga"']
        if not mesh_flipbook:
            lines.append("factor\t1")
        if blend:
            cols, rows = strip_atlas
            angle = ", 90" if clockwise else ""
            lines.append(f"flipbook\t{{ {cols}, {rows}{angle} }}")
            if raw_ramp:
                lines.append(f'colourramp\t"{write_colour_ramp(folder, gradient)}"')
            if flow := ribbon_optical_motion(catalog, material, stage, strip_atlas):
                motion = _texture_map(catalog, material.get("Parms"), folder, raw=True, slot="particlemotionmap")
                if not motion:
                    raise ValueError("the particle motion vector image is unavailable")
                lines.extend((f'motionmap\t"{motion}"', f"motionscale\t{{ {flow[0]:.9g}, {flow[1]:.9g} }}"))
        else:
            lines.extend(("lengthfade\t{ 0, 0 }", "tiling\t{ 1, 1, 0, 0 }"))
    if not distortion and (distance := soft_distance(stage)):
        if not strip_atlas or instance_mesh:
            lines[0] = "type\tsoftsurface"
        lines.append(f"softdistance\t{distance:.9g}")
    if instance_mesh and not material_clock:
        lines.extend(("smatrix\t{ 1, 0, 0, 0 }", "tmatrix\t{ 0, 1, 0, 0 }"))
    if distortion:
        alpha = _fixed(stage, "color", "opacity")
        lines.extend(("particlestscalebias\t{ 1, 0, 0, 0 }", f"distortionscale\t{{ {alpha:.9g}, {alpha:.9g}, 0, 0 }}"))
    else:
        gain = _fixed(stage,"color","overbright") * float(stage.scalar("rendering","emissiveMultiplier",default="1"))
        tint = rgba(stage.find("color", "color", "initialColor")) if strip_atlas and not material_clock else np.ones(4)
        scale = strip_gain if strip_atlas else _fixed(stage,"emissive","scale")
        if opacity_peak is not None:
            emission = rgba(stage.find("emissive", "color", "initialColor"))[:3]
            tint[:3] *= gain * opacity_peak * emission_factor(stage, scale, emission)
            tint[3] *= opacity_peak
        else:
            tint[:3] *= gain * scale
        if np.any(tint != 1.):
            lines.append("color2\t{ " + ", ".join(f"{v:.9g}" for v in tint) + " }")
    tables = []
    if (anim := stage.find("texture", "animation")) and (not strip_atlas or material_clock and not mesh_flipbook):
        cols, rows = (int(anim.scalar(k, default="1")) for k in ("numColumns", "numRows"))
        frames = cols * rows
        if (min(cols, rows) < 1 or cols > size[0] or rows > size[1] or {n.key for n in anim.children} -
                {"numColumns", "numRows", "type", "rate", "startFrameType", "startFrame", "useFrameBlending"} or
                anim.scalar("type") not in (None, '"PANIM_TYPE_CYLE_RATE"')):
            raise ValueError("unsupported model flipbook timing or dimensions")
        life = _fixed(stage,"systemProperties","lifeTime")
        rate = _fixed(anim,"rate", default=frames/life)
        start = int(anim.scalar("startFrame", default="0"))
        if anim.scalar("startFrameType") == '"PSTART_FRAME_RANDOM_PER_PARTICLE"':
            start = int.from_bytes(sha256(stage_name.encode()).digest()[:4], "big") % frames
        elif anim.scalar("startFrameType") not in (None, '"PSTART_FRAME_CONSTANT_FRAME"') or not 0 <= start < frames:
            raise ValueError("unsupported model flipbook start frame")
        sequence = [(start+i)%frames for i in range(frames)]
        lines.extend((f"temp1\t{rate/frames:.9g}", "temp2\ttime * temp1",
                      f"smatrix\t{{ {1/cols:.9g}, 0, 0, 0 }}", f"tmatrix\t{{ 0, {1/rows:.9g}, 0, 0 }}"))
        for axis, cells in (("smatrix", [i%cols/cols for i in sequence]),
                            ("tmatrix", [i//cols/rows for i in sequence])):
            table = _table(folder, [(i/frames, cell) for i, cell in enumerate(cells)], mode="snap")
            lines.append(f"{axis}.w\t{table}[temp2]")
            tables.append(table)
    text = "{\n" + "\n".join(lines) + "\n" + TAIL + "}\n"
    name = "materials/presentation/model_" + sha256(text.encode()).hexdigest()[:16]
    _write(folder, name + ".decl", text.encode())
    return name, target, image.entry.name, tables


def _table(folder, knots, mode="clamp"):
    lower = min(v for _, v in knots)
    upper = max(v for _, v in knots)
    span = upper - lower
    points = ", ".join(f"{t:.9g}:{(v-lower)/span if span else 0:.9g}" for t, v in knots)
    text = f"{{ {mode} min {lower:.9g} max {upper:.9g} left 0 right 1 {{ {points} }} }}\n"
    ref = "decls/table/presentation/" + sha256(text.encode()).hexdigest()[:16]
    _write(folder, ref + ".decl", text.encode())
    return ref


def _size(catalog, node, scalars):
    """Separate a random birth-size multiplier from its normalized-age curve."""
    if node is None:
        return (.02, .02), [(0., 1.), (1., 1.)]
    base = node.copy()
    mods = base.remove("modifiers")
    knots = None
    randoms = []
    for mod in (mods.children if mods else []):
        if mod.key == "num":
            continue
        if mod.scalar("className") == '"idParticleScalarModifierCurve"':
            obj = mod.get("object")
            if not obj or set(n.key for n in obj.children) != {"curve"} or knots is not None:
                raise ValueError("unsupported compound model size curve")
            knots = particle_curve.points(catalog, unquote(obj.scalar("curve")))
        else:
            randoms.append(mod)
    if randoms:
        dest = base.ensure("modifiers")
        dest.set("num", str(len(randoms)))
        for i, mod in enumerate(randoms):
            mod.key = f"item[{i}]"
            dest.children.append(mod)
    limits = {}
    span = particle_kinematics._range(base, .02, scalars, limits, "size")
    if limits:
        raise ValueError("unsupported model birth-size modifiers")
    return span, knots or [(0., 1.), (1., 1.)]


def _span(node, default, scalars):
    limits = {}
    result = particle_kinematics._range(node, default, scalars, limits, "model")
    if limits:
        raise ValueError("unsupported model burst scalar modifiers")
    return result


def _pick(span, seed, channel):
    return span[0] + (span[1] - span[0]) * particle_motion.uniform(seed, channel, 0)


def _rotations(stage, scalars):
    rotations = []
    for key in ("rotation", "rotation2"):
        obj = stage.get(key)
        if not obj:
            continue
        axes = tuple(float(obj.scalar("axis", axis, default="0")) for axis in "xyz")
        fields = {(1., 0., 0.): "rotateTableRoll", (0., 1., 0.): "rotateTablePitch", (0., 0., 1.): "rotateTableYaw"}
        if obj.scalar("type") != '"PROT_TYPE_AXISANGLE"' or axes not in fields:
            raise ValueError("model burst requires axis-aligned rotations")
        rotations.append((fields[axes], _span(obj.get("angle"), 0, scalars),
                          _span(obj.get("rotationSpeed"), 0, scalars)))
    if len({rot[0] for rot in rotations}) != len(rotations):
        raise ValueError("model burst has more than one rotation on an axis")
    return rotations


def _instances(catalog, folder, particle, name, stage, scale, scalars, model, material):
    props = stage.get("systemProperties")
    if (props.scalar("spawnMode") != '"PSPAWN_MODE_INSTANT"' or props.scalar("cycles") != "1"
            or props.scalar("alignment") != '"PALIGN_TYPE_WORLD"'
            or stage.scalar("spawnDistribution", "type") != '"PDIST_GPU_CYLINDER"'
            or stage.scalar("rendering", "mode", default='"PRENDER_MODE_UNLIT"') != '"PRENDER_MODE_UNLIT"'):
        raise ValueError("expected a finite unlit world-aligned cylinder burst")
    count = _span(props.get("cpuSpawnRate"), 1, scalars)
    if not (count[0] == count[1] == int(count[0]) and count[0] > 0):
        raise ValueError("model burst requires a fixed positive integral count")
    count = int(count[0])
    life_span = _span(props.get("lifeTime"), 1, scalars)
    if life_span[0] <= 0:
        raise ValueError("model burst requires positive lifetimes")
    size_span, size_curve = _size(catalog, stage.find("size", "size"), scalars)
    rotations = _rotations(stage, scalars)
    # Reuse the Dark Ages launch/cone/collision conversion and the target particle motion evaluator.
    converted, limits = Node("", children=[]), {}
    particle_kinematics.apply(stage, converted, None, scalars, limits)
    motion = particle_motion.read(converted) or particle_motion.Motion()
    if not motion.collides() and stage.get("collision"):
        raise ValueError("model burst collision requires a supported world plane")
    distribution = converted.find("distribution", "size")
    radii = [tuple(float(distribution.scalar(f"size[{i}]", k)) for k in ("val0", "val1")) for i in range(3)]
    limits.pop("rotation.rotationSpeed", None)
    if motion.collides():
        limits["collision.world"] = "fixed horizontal plane through the world effect origin"
    limits["variation"] = "one deterministic set of birth positions, velocities, spin, sizes and lifetimes per stage"
    limits["trajectory"] = "model XYZ offsets linearly interpolate up to 64 samples of the target launch and collision simulation"
    limits["distribution"] = "source cylinder dimensions used as elliptical semiaxes and half-height"
    limits["rotation"] = "source axis-angle speeds interpreted as radians/second, composed as 2016 Euler rotations"
    limits["rendering"] = "two-sided unlit model material with source luminance and opacity; 2016 model colour transfer, camera fade and entity colour blend differ"
    if extras := set(c.key for c in stage.children) - {
            "geometryBoundsFactor", "estSpawnBounds", "systemProperties", "rendering", "spawnDistribution",
            "velocityCone", "velocitySphere", "velocityField", "gravity", "rotation", "rotation2", "size", "collision"}:
        raise ValueError(f"unsupported model stage modules: {', '.join(sorted(extras))}")
    rows, refs = [], set()
    for i in range(count):
        seed = int.from_bytes(sha256(f"{particle}/{name}/{i}".encode()).digest()[:4], "big")
        life = _pick(life_span, seed, 0)
        angle = 2 * math.pi * particle_motion.uniform(seed, 1, 0)
        radius = math.sqrt(particle_motion.uniform(seed, 1, 1))
        coords = (radius * math.cos(angle), radius * math.sin(angle), 2 * particle_motion.uniform(seed, 1, 2) - 1)
        p0 = [v * _pick(span, seed, 2 + axis) * scale for axis, (v, span) in enumerate(zip(coords, radii))]
        v0 = particle_motion.launch_velocity(motion, seed, (0., 0., 0.))
        planes = (((0., 0., 1.), 0.),) if motion.collides() else ()
        # Sample 64 points, the stock table format's knot budget. A conditional kill ends the action.
        points = []
        for k in range(64):
            t = k * life / 63
            position, _, dead = particle_motion.run_ex(motion, particle_motion.Frame(), seed, t, life, p0, v0, scale, planes)
            points.append((t, position))
            if dead:
                break
        duration = points[-1][0]
        row = Node("", children=[])
        row.set("name", quote(f"{name}_{i}"))
        row.set("group", quote(name))
        row.set("type", '"FX_MODEL"')
        row.set("originType", '"FX_ORG_TRACK_POS"')
        row.set("rotationType", '"FX_ROT_EXPLICIT_TABLES"')
        row.set("duration", f"{duration:.9g}")
        if delay := props.scalar("timeOffset"):
            for axis in "xy":
                row.ensure("delay").set(axis, delay)
        parms = row.ensure("modelParms")
        parms.set("modelName", quote(model))
        parms.set("customMaterial", quote(material))
        if initial := stage.find("color", "color", "initialColor"):
            for axis, component in zip("xyzw", rgba(initial), strict=True):
                row.ensure("color").set(axis, f"{component:.9g}")

        def table(field, knots):
            ref = _table(folder, knots)
            refs.add(ref)
            row.set(field, quote(ref))

        for j, axis in enumerate("XYZ"):
            table("offsetTable" + axis, [(t/duration, p[j]) for t, p in points])
        for j, (field, angles, speeds) in enumerate(rotations):
            initial = _pick(angles, seed, 5 + j*2)
            speed = math.degrees(_pick(speeds, seed, 6 + j*2))
            table(field, [(0., initial), (1., initial + speed*duration)])
        size = _pick(size_span, seed, 9) * scale
        size_points = [(t * life/duration, v*size) for t, v in size_curve if t*life < duration]
        end = duration / life
        final_size = float(np.interp(end, *zip(*size_curve)))
        table("sizeTable", [*size_points, (1., final_size*size)])
        rows.append(row)
    return rows, sorted(refs), limits


def _fixed(stage, *path, default=1.):
    node = stage.find(*path)
    if node and node.get("modifiers"):
        raise ValueError(f"unsupported changing attached model parameter {'.'.join(path)}")
    return float(node.scalar("baseValue", default=str(default))) if node else default


def _samples(node, ages, duration, default):
    base = float(node.scalar("baseValue", default=str(default))) if node else default
    out = np.full(len(ages), base)
    for kind, obj in modifiers(node):
        def val(key, reset):
            return float(obj.scalar(key, default=str(reset))) if obj else reset
        if kind == "idParticleScalarModifierEmitterTime":
            start, end = val("beginTime", 0), val("endTime", 1)
            t = np.clip((ages*duration-start)/max(end-start, 1e-9), 0, 1)
            easing = unquote(obj.scalar("easing", default='""')) if obj else ""
            if easing == "EASE_IN_CUBIC":
                t = t**3
            elif easing not in ("", "EASE_LINEAR"):
                raise ValueError(f"unsupported model easing {easing}")
            out *= val("minValue", 0)*(1-t) + val("maxValue", 1)*t
        elif kind == "idParticleScalarModifierLinearRamp":
            out *= val("initialValue", 0)*(1-ages) + val("finalValue", 1)*ages
        else:
            raise ValueError(f"unsupported model transform modifier {kind}")
    return out


def _compose_angles(basis, samples, *, emitter_aligned=False):
    """Choose continuous Euler triples for the composed orientations of a sampled local rotation."""
    from mounts.doom_dark_ages.darkages.particles import _angle_basis

    from mounts.doom_dark_ages.darkages.particle_transform import euler_track

    base = np.eye(3) if basis is None else basis
    if emitter_aligned:
        half_turn = np.diag([-1., 1., -1.])
        return euler_track(base @ half_turn @ _angle_basis(local).T @ half_turn for local in samples)
    return euler_track(base @ _angle_basis(local) for local in samples)


def _single_model(folder, name, stage, scale, dimensions, model, material, model_basis, *, finite, baked_rotation=False, emitter_aligned=False):
    props = stage.get("systemProperties")
    if props.scalar("spawnMode") != '"PSPAWN_MODE_AMOUNT"' or _fixed(props, "cpuSpawnRate") != 1:
        raise ValueError("expected one model in the amount-based source stage")
    if not finite and (props.scalar("space") != '"PSPACE_TYPE_EMITTER_SPACE"'
            or props.scalar("alignment") != '"PALIGN_TYPE_EMITTER"'
            or float(props.scalar("cycles", default="0")) != 0 or stage.scalar("rotation", "type") != '"PROT_TYPE_EULER"'):
        raise ValueError("expected one looping emitter-aligned mesh")
    duration = _fixed(props, "lifeTime")
    immortal = props.scalar("immortal") == "true"
    if not duration > 0 or (not immortal and not finite and duration != float(props.scalar("emissionTime", default="1"))):
        raise ValueError("attached model burst needs matching positive lifetime and cycle")
    row = Node("", children=[])
    row.set("name", quote(f"{name}_0"))
    row.set("group", quote(name))
    row.set("type", '"FX_MODEL"')
    row.set("originType", '"FX_ORG_START_POS"' if finite else '"FX_ORG_TRACK_POS"')
    row.set("rotationType", '"FX_ROT_START_AXIS"' if finite else '"FX_ROT_TRACK_AXIS"')
    if finite:
        row.set("localOffset", "true")
    row.set("duration", f"{duration:.9g}")
    refs = []
    # The source emitter's grow-in finishes early in the cycle. Include exact transition times among the samples.
    ages = set(np.linspace(0, 1, 33))
    def add_times(node):
        if node.scalar("className") == '"idParticleScalarModifierEmitterTime"':
            for key in ("beginTime","endTime"):
                t = float(node.scalar("object",key,default="0")) / duration
                if 0 < t < 1:
                    ages.add(t)
        for child in node.children or ():
            if child.is_block:
                add_times(child)
    add_times(stage)
    ages = np.array(sorted(ages))
    def table(field, values):
        ref = _table(folder, list(zip(ages, values)))
        refs.append(ref)
        row.set(field, quote(ref))
    if stage.scalar("size", "mode") == '"PSIZE_MODE_3D"':
        growth = np.array([_samples(stage.find("size", "size3D", f"size3D[{i}]"), ages, duration, 1.)
                           for i in range(3)])
        # A native action scales a model uniformly. Fit the three independently authored axes.
        sizes = scale * (np.asarray(dimensions) @ growth) / (np.asarray(dimensions) @ dimensions)
    else:
        sizes = scale * _samples(stage.find("size", "size"), ages, duration, .02)
    variable_size = not np.allclose(sizes, sizes[0])
    if variable_size:
        table("sizeTable", sizes)
    else:
        row.set("size", f"{sizes[0]:.9g}")
    rotations = {dest: _samples(stage.find("rotation", source), ages, duration, 0.)
                 for source,dest in (("angle", "roll"), ("pitch", "pitch"), ("yaw", "yaw"))}
    if any(not np.allclose(values, values[0]) for values in rotations.values()):
        row.set("rotationType", '"FX_ROT_EXPLICIT_TABLES_LOCAL"')
        if emitter_aligned or (model_basis is not None and not np.allclose(model_basis, np.eye(3))):
            keys = ("pitch","yaw","roll")
            angles = _compose_angles(model_basis, zip(*(rotations[k] for k in keys)), emitter_aligned=emitter_aligned)
            rotations = dict(zip(keys, angles))
        for axis, values in rotations.items():
            table("rotateTable" + axis.capitalize(), values)
    elif not baked_rotation:
        for axis, values in rotations.items():
            row.ensure("rotOffsetAngles").set(axis, f"{values[0]:.9g}")
    if rotation := stage.get("rotation2"):
        if rotation.scalar("type") != '"PROT_TYPE_EULER"' or rotation.scalar("axis","z") != "1":
            raise ValueError("unsupported secondary rotation on impact model")
        span = _span(rotation.get("angle"), 0., {})
        for key,v in zip("xy",span):
            row.ensure("rndRotZ").set(key, f"{v:.9g}")
    offsets = [off for off in items(stage.find("offsets", "offsets")) if off]
    changing = np.zeros((3,len(ages)))
    for i,axis in enumerate("xyz"):
        vals = sum((_samples(off.get(axis), ages, duration, 0.) for off in offsets), np.zeros(len(ages))) * (scale*UNITS_PER_METRE)
        if not np.allclose(vals, vals[0]):
            changing[i] = vals
        elif vals[0]:
            row.ensure("offset").set(axis, f"{vals[0]:.9g}")
    if model_basis is not None:
        changing = model_basis @ changing
    for axis,vals in zip("XYZ", changing):
        if not np.allclose(vals, 0):
            table("offsetTable" + axis, vals)
    tint = rgba(stage.find("color", "color", "initialColor"))
    age_gradient = items(stage.find("color","color","colorGradient","points"))
    if age_gradient:
        ts = [float(p.scalar("t",default="0")) for p in age_gradient]
        channels = np.array([rgba(p.get("color")) for p in age_gradient]).T
        # A static native model colour approximates the original age tint over its visible lifetime.
        tint *= [np.average(np.interp(ages,ts,c),weights=1-ages) for c in channels]
    opacity = stage.find("color","opacity")
    tint[3] *= float(opacity.scalar("baseValue",default="1")) if opacity else 1.
    for kind,obj in modifiers(opacity):
        if (kind == "idParticleScalarModifierLinearRamp" and obj and obj.scalar("initialValue") == "1"
                and obj.scalar("finalValue") == "0"):
            row.set("fadeOutTime", f"{duration:.9g}")
            continue
        if kind != "idParticleScalarModifierFadeInOut" or not obj:
            raise ValueError(f"unsupported model opacity modifier {kind}")
        for src, dst in (("fadeIn","fadeInTime"),("fadeOut","fadeOutTime")):
            if obj.get(src):
                row.set(dst, f"{duration*float(obj.scalar(src)):.9g}")
    for axis, v in zip("xyzw", tint):
        row.ensure("color").set(axis, f"{v:.9g}")
    row.ensure("modelParms").set("modelName", quote(model))
    row.ensure("modelParms").set("customMaterial", quote(material))
    limits = {"rendering": "two-sided unlit 2016 model samples source luminance and opacity; its colour transfer and emissive response differ",
              "emissive_scale": _fixed(stage, "emissive", "scale")}
    if variable_size:
        limits["size3D"] = "three source axes fitted by a uniform native scale during growth; final proportions are exact"
    if immortal:
        limits["immortal"] = "held model stops at projectile termination; the native action repeats its transform cycle if the projectile outlives it"
    for path in ("texture.flowMapping", "color.erosion", "rendering.alphaFade", "systemProperties.curvature"):
        if node := stage.find(*path.split(".")):
            limits[path] = value(node)
    if age_gradient:
        limits["color.age_gradient"] = "linear-fade-weighted lifetime mean of the source age-gradient colour"
    if not finite and stage.scalar("systemProperties","material") and stage.scalar("rendering","mode") is None:
        limits["rendering"] = "source BC3 displacement and opacity on the 2016 distortion program with its own depth rejection, edge blur and distance fade"
    if stage.find("texture", "animation"):
        limits["flipbook"] = "all source cells play at the authored rate or once per lifetime on the shared material clock; random starts use a fixed stage phase, with no frame blending"
    return [row], sorted(set(refs)), limits


def _model_clock(folder, stage, row, grid, window):
    anim = stage.find("texture", "animation")
    if ({n.key for n in anim.children} - {"numRows", "numColumns", "type", "rate", "startFrameType", "startFrame", "useFrameBlending"}
            or anim.scalar("type") != '"PANIM_TYPE_CYLE_RATE"'):
        raise ValueError("unsupported model atlas clock")
    frames = math.prod(grid)
    rate = _fixed(anim, "rate", default=0.)
    start = int(anim.scalar("startFrame", default="0"))
    random_start = anim.scalar("startFrameType") == '"PSTART_FRAME_RANDOM_PER_PARTICLE"'
    if not math.isfinite(rate) or rate <= 0 or not (random_start or 0 <= start < frames):
        raise ValueError("invalid model atlas rate or start cell")
    if not random_start and anim.scalar("startFrameType") not in (None, '"PSTART_FRAME_CONSTANT_FRAME"'):
        raise ValueError("unsupported model atlas start mode")
    life = float(row.scalar("duration"))
    duration = window or life
    row.set("duration", f"{duration:.9g}")
    row.set("customRenderParm", '"gpuparticletexanimparms0"')
    first = 0 if random_start else start
    clock = _table(folder, [(0., first), (1., first + duration * rate)])
    row.set("customTable1", quote(clock))
    tables = [clock]
    if random_start:
        choices = _table(folder, [(0., frames), (1., frames)])
        row.set("customTable2", quote(choices))
        tables.append(choices)
    return tables


def world_model(catalog, folder, particle, name, stage, scale, scalars, *, active_projectile=False, model_basis=None, owner_window=0.):
    """Return FX actions and a receipt for oversized world models, leaving ordinary particle stages alone."""
    static = unquote(stage.scalar("systemProperties", "staticData", default='""'))
    asset = catalog.find("staticParticleModel", static) if static else None
    if not asset or asset.entry.resource_version != 4:
        return None
    body = catalog.body(asset)
    if len(body) < 8 or body[:4] != b"\x04LMP" or struct.unpack_from(">I", body, 4)[0] <= STOCK_MAX_PARTICLE_VERTICES:
        return None
    try:
        dims = (1., 1., 1.)
        uv_transform = None
        props = stage.get("systemProperties")
        finite = (not active_projectile and props.scalar("spawnMode") == '"PSPAWN_MODE_AMOUNT"'
                  and props.scalar("alignment") == '"PALIGN_TYPE_WORLD"' and props.scalar("cycles") == "1"
                  and not any(stage.get(k) for k in ("velocityCone","velocitySphere","gravity","collision","spawnDistribution")))
        if active_projectile or finite:
            duration = _fixed(props,"lifeTime")
            if stage.scalar("size", "mode") == '"PSIZE_MODE_3D"':
                dims = tuple(float(_samples(stage.find("size","size3D",f"size3D[{i}]"),np.array([1.]),duration,1.)[0])
                             for i in range(3))
            # The vertex cache holds half-scale. The uploader packs each scale center as a wrapping unorm byte.
            center = [int(math.fmod(float(stage.scalar("texture", axis, "center", default=".5")), 1.) * 255) & 255 for axis in "uv"]
            uv_transform = (*(float(np.float16(_fixed(stage, "texture", axis, "scale"))) for axis in "uv"),
                            *(_fixed(stage, "texture", axis, "offset", default=0.) for axis in "uv"),
                            *(v / 255. for v in center),
                            stage.scalar("texture","rotation") == '"PTEXTURE_ROTATE_90_CW"')
        if min(dims) <= 0:
            raise ValueError("expected positive attached model dimensions")
        emitter_aligned = (active_projectile and not finite
                           and props.scalar("space") == '"PSPACE_TYPE_EMITTER_SPACE"'
                           and props.scalar("alignment") == '"PALIGN_TYPE_EMITTER"'
                           and stage.scalar("rotation", "type") == '"PROT_TYPE_EULER"')
        geom_matrix = None
        baked_rotation = False
        if emitter_aligned:
            from mounts.doom_dark_ages.darkages.particles import _angle_basis
            ages_probe = np.linspace(0., 1., 9)
            rot_samples = [_samples(stage.find("rotation", key), ages_probe, duration, 0.)
                           for key in ("pitch", "yaw", "angle")]
            if all(np.allclose(vals, vals[0]) for vals in rot_samples):
                # Bake the Dark Ages PALIGN_TYPE_EMITTER basis (Y half-turn, inverse Euler, X-negated mesh frame)
                # into the mesh so FX_MODEL rotOffsetAngles stays identity and never rotates emitter-space offsets.
                half_turn = np.diag([-1., 1., -1.])
                geom_matrix = half_turn @ _angle_basis([vals[0] for vals in rot_samples]).T @ np.diag([-1., 1., 1.])
                baked_rotation = True
            else:
                geom_matrix = np.diag([1., 1., -1.])
        model, tris = _geometry(body, dims, uv_transform, matrix=geom_matrix)
        stem = "meshes/presentation/model_" + sha256(model).hexdigest()[:16]
        source_mat = stage_material(stage)
        atlas = stage.find("texture", "animation")
        opts = {}
        if active_projectile or finite:
            rows, tables, limits = _single_model(folder, name, stage, scale, dims, stem + ".lwo", "", model_basis,
                                                 finite=finite, baked_rotation=baked_rotation, emitter_aligned=emitter_aligned)
        if (active_projectile and props.scalar("immortal") == "true" and atlas and
                stage.scalar("rendering", "mode") == '"PRENDER_MODE_UNLIT"' and stage.find("color", "colorGradient")):
            grid = tuple(int(atlas.scalar(k, default="1")) for k in ("numColumns", "numRows"))
            if min(grid) < 1 or max(grid) > 255:
                raise ValueError("model atlas exceeds the source stage uploader's byte-sized rows or columns")
            row = rows[0]
            shape_clock = any(row.get(k) for k in ("sizeTable", "rotateTablePitch", "rotateTableYaw", "rotateTableRoll",
                                                   "offsetTableX", "offsetTableY", "offsetTableZ", "fadeInTime", "fadeOutTime"))
            # A projectile may supply scale and fade later. Preserve its action period if the two clocks differ.
            rate = _fixed(atlas, "rate", default=0.)
            cycles = float(row.scalar("duration")) * rate / math.prod(grid)
            same_period = rate > 0 and math.isclose(cycles, round(cycles), abs_tol=1.e-7)
            blend = (not shape_clock and atlas.scalar("type") == '"PANIM_TYPE_CYLE_RATE"' and rate > 0
                     and (owner_window > 0 or same_period) and blends_strip_frames(stage, grid))
            opacity = float(stage.scalar("color", "opacity", "baseValue", default="1"))
            if opacity > 0:
                color = row.ensure("color")
                color.set("w", f"{float(color.scalar('w', default='1')) / opacity:.9g}")
            opts = dict(strip_atlas=grid, strip_gain=_fixed(stage, "emissive", "scale"), opacity_peak=opacity, instance_mesh=True,
                        material_clock=True, mesh_flipbook=blend)
            if blend:
                tables.extend(_model_clock(folder, stage, row, grid, owner_window))
                limits.pop("flipbook", None)
                if owner_window:
                    limits.pop("immortal", None)
        mat, image, source_image, material_tables = _material(catalog, folder, source_mat, stage, name, **opts)
        if active_projectile or finite:
            rows[0].get("modelParms").set("customMaterial", quote(mat))
        else:
            rows, tables, limits = _instances(catalog, folder, particle, name, stage, scale, scalars, stem + ".lwo", mat)
        _write(folder, stem + ".bmodel", model)
    except ValueError as exc:
        return [], {"stage": name, "status": "source-only", "reason": str(exc)}
    return rows, {"stage": name, "status": "native-model", "source_model": static, "source_material": source_mat,
                  "source_image": source_image, "source_vertices": (len(body)-8)//80, "triangles": tris,
                  "target_model": stem + ".bmodel", "target_model_ref": stem + ".lwo", "target_material": mat,
                  "target_image": image, "target_instances": len(rows), "target_tables": tables + material_tables,
                  "source_controls": limits}
