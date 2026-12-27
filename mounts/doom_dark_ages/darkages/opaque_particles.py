"""Draw emitter-space mesh rings in groups using DOOM 2016's native FX_MODEL clock.

Dark Ages' GPU simulation opcode 34 rotates an elliptical XY radius by a birth
phase plus the current angular rate times age. Its Z term is random height plus
axial speed times age. One model per birth would exhaust the stock pool of 128
FX models. Group births from the same emission cycle into the same indexed mesh.
"""

from dataclasses import replace
from hashlib import sha256
import math

import numpy as np

from mounts.sdk.core.decl.decltext import Node, quote, unquote
from mounts.doom_dark_ages.darkages import model, particle_model_art, particle_stage, sync_materials
from mounts.doom_dark_ages.darkages.read.presentation import edit, items
from mounts.doom_dark_ages.darkages.read.static_model import lod
from mounts.sdk.doom2016.effects.materials import TAIL
from mounts.sdk.doom2016.image import bimage


def _sample(node, ages, default, rng):
    """Evaluate the stage's normalized-age ramps with one fixed draw per birth modifier."""
    base = float(node.scalar("baseValue", default=str(default))) if node else default
    values = np.full(len(ages), base, dtype=float)
    for kind, obj in particle_stage.modifiers(node):
        def number(key, fallback):
            return float(obj.scalar(key, default=str(fallback))) if obj else fallback

        if obj and obj.scalar("functionOf") not in (
                None, '"FUNCTION_OF_PARTICLE_FRACTION"', '"FUNCTION_OF_PARTICLE_LIFE_FRACTION"'):
            raise ValueError("Unsupported opaque particle modifier clock")
        if obj and obj.scalar("seedSource") not in (None, '"PARTICLE_SEED_PARTICLE_STATIC"'):
            raise ValueError("Unsupported opaque particle random seed clock")
        if kind == "idParticleScalarModifierLinearRamp":
            mode = unquote(obj.scalar("easing", default='""')) if obj else ""
            eased = particle_stage._ease(ages, mode)
            if eased is None:
                raise ValueError(f"Unsupported opaque particle easing {mode}")
            values *= number("initialValue", 0) * (1 - eased) + number("finalValue", 1) * eased
        elif kind == "idParticleScalarModifierRandom":
            values *= rng.uniform(number("min", 0), number("max", 1))
        elif kind == "idParticleScalarModifierVariance":
            values *= 1 + number("variance", 0) * rng.uniform(-1, 1)
        else:
            raise ValueError(f"Unsupported opaque particle scalar {kind}")
    return values


# Both installed renderer paths support continuous cell selection on a model FX's own clock.
# Within each cell of the outer grid only the matching inner swatch is visible. A rock's
# vertices point at the swatch for their pose, and their vertical UV selects that rock's opacity.
GRID = 8
FRAMES = GRID ** 2
SWATCH_WIDTH = 2
SWATCH_HEIGHT = 4


def _flat_colour(catalog, stage):
    override = unquote(stage.scalar("systemProperties", "opaqueMaterialOverride"))
    if not override or not catalog.find("material2", override):
        raise ValueError("Missing opaque particle material override")
    source = edit(catalog, "material2", override)
    layer = source.find("RenderLayers", "item[0]", "parms")
    if source.scalar("RenderLayers", "num") != "1" or not layer or not layer.get("albedo"):
        raise ValueError(f"Expected one albedo layer in opaque particle override {override}")
    source_image, source_name = sync_materials._image(catalog, layer, "albedo")
    colour = source_image.convert("RGBA").getextrema()
    if any(lo != hi for lo, hi in colour):
        raise ValueError(f"Textured opaque particle override needs per-vertex albedo UVs: {override}")
    rgb = np.rint(np.array([lo for lo, _ in colour]) * particle_stage.rgba(
        stage.find("color", "color", "initialColor"))).clip(0, 255).astype("u1")
    return rgb, source_name


def _pose_material(catalog, stage, folder):
    rgb, source_name = _flat_colour(catalog, stage)
    atlas = np.zeros((FRAMES * SWATCH_HEIGHT, FRAMES * SWATCH_WIDTH, 4), dtype="u1")
    atlas[:, :, :3] = rgb[:3]
    ramp = np.rint(np.linspace(0., rgb[3], SWATCH_HEIGHT)).astype("u1")[:, None]
    for pose in range(FRAMES):
        x = ((pose % GRID) * GRID + pose % GRID) * SWATCH_WIDTH
        y = ((pose // GRID) * GRID + pose // GRID) * SWATCH_HEIGHT
        atlas[y:y+SWATCH_HEIGHT, x:x+SWATCH_WIDTH, 3] = ramp
    # Every triangle has constant UV and always samples the top mip. Keep the mask lossless
    # so that interpolating the texel centres gives the original opacity, including zero.
    height, width, _ = atlas.shape
    image = bimage.cook(atlas.reshape(-1, 4), width, height, fmt=bimage.FMT_RGBA8, min_dim=max(width, height))
    tex = "images/presentation/opaque_" + sha256(atlas.tobytes()).hexdigest()[:16]
    particle_model_art._write(folder, tex + ".bimage", bimage.serialize(image))
    decl = f'{{\ntype softsurface\ntransmap "{tex}.tga"\nflipbook {{ {GRID}, {GRID} }}\n{TAIL}}}\n'
    name = "materials/presentation/opaque_" + sha256(decl.encode()).hexdigest()[:16]
    particle_model_art._write(folder, name + ".decl", decl.encode())
    return name, source_name


def _rz(angle):
    c, s = np.cos(angle), np.sin(angle)
    return np.array(((c, -s, 0.), (s, c, 0.), (0., 0., 1.)))


def _pose_mesh(catalog, stage, particle, name, life, emission, period, count):
    from mounts.doom_dark_ages.darkages.particles import _angle_basis

    mesh = unquote(stage.scalar("systemProperties", "opaqueMesh"))
    asset = catalog.find("model", mesh)
    if asset is None:
        raise ValueError(f"Missing opaque particle mesh {mesh}")
    # A distant emitter repeats the same mesh hundreds of times. Keep the game's own
    # coarsest complete LOD across the pose bank, preserving its indexed surface outlines.
    surfaces = lod(catalog, asset, -1)
    if not surfaces:
        raise ValueError(f"No geometry at the coarsest LOD of {mesh}")
    src_positions = np.concatenate([s.positions for s in surfaces])
    src_normals = np.concatenate([s.normals for s in surfaces])
    bases = np.cumsum([0] + [len(s.positions) for s in surfaces[:-1]])
    src_indices = np.concatenate([s.indices.astype("int64") + base for s, base in zip(surfaces, bases, strict=True)])
    clock = np.linspace(0., period, FRAMES + 1)
    common_age = np.clip((clock - emission / 2) / life, 0., 1.)
    rng = np.random.default_rng(int.from_bytes(sha256((particle + "/" + name).encode()).digest()[:8], "big"))
    path = stage.get("parmCustomPath")
    # Remove the mean angular motion from each baked pose. Native continuous rotation puts
    # it back between adjacent poses so a small frame bank can follow a fast, large orbit.
    yaw = _sample(path.get("parm3"), common_age, 0., rng) * common_age * life
    pose_times = clock[:-1]
    draws = []
    for j in range(count):
        birth = j * emission / count
        ages = np.clip((pose_times - birth) / life, 0., 1.)
        valid = (pose_times >= birth) & (pose_times < birth + life)
        pars = [_sample(path.get(f"parm{i}"), ages, 0., rng) for i in range(5)]
        phase = rng.uniform(0., 2 * math.pi) + pars[3] * ages * life
        xyz = np.stack((pars[0] * np.cos(phase), pars[1] * np.sin(phase),
                        pars[2] * rng.random() + pars[4] * ages * life), axis=1)
        for off in items(stage.find("offsets", "offsets")):
            for axis, ch in enumerate("xyz"):
                xyz[:, axis] += _sample(off.get(ch), ages, 0., rng)
        angles = np.stack([_sample(stage.find("rotation", field), ages, 0., rng)
                           for field in ("pitch", "yaw", "angle")], axis=1)
        sizes = _sample(stage.find("size", "size"), ages, 1., rng)
        limits = {}
        alpha = particle_stage._scalar(stage.find("color", "opacity"), ages, 1., {}, limits, "opacity", {})
        if limits:
            raise ValueError(f"Unsupported opaque mesh opacity controls: {limits}")
        positions, normals, uvs, indices = [], [], [], []
        for k in np.flatnonzero(valid & (alpha > 0)):
            basis = _angle_basis(angles[k]).T @ _rz(-yaw[k]).T
            positions.append((src_positions @ basis) * sizes[k] + xyz[k] @ _rz(-yaw[k]).T)
            normals.append(src_normals @ basis)
            u = (k % GRID + .5) / GRID
            v = (k // GRID + (.5 + np.clip(alpha[k], 0, 1) * (SWATCH_HEIGHT - 1)) / SWATCH_HEIGHT) / GRID
            uvs.append(np.tile((u, v), (len(src_positions), 1)))
            indices.append(src_indices + (len(positions) - 1) * len(src_positions))
        if positions:
            draws.append(replace(surfaces[0], material="_white", positions=np.concatenate(positions),
                                 normals=np.concatenate(normals), uvs=np.concatenate(uvs), indices=np.concatenate(indices)))
    if not draws:
        raise ValueError("No visible sampled poses for opaque particle mesh")
    # Combine the rocks into as few indexed model surfaces as the 16-bit draw format permits.
    bases = np.cumsum([0] + [len(s.positions) for s in draws[:-1]])
    packed = replace(draws[0], positions=np.concatenate([s.positions for s in draws]),
                     normals=np.concatenate([s.normals for s in draws]), uvs=np.concatenate([s.uvs for s in draws]),
                     indices=np.concatenate([s.indices + base for s, base in zip(draws, bases, strict=True)]))
    blob = model.build_editor_model((packed,), {"_white": "_white"})
    return blob, yaw, len(src_indices) // 3, len(packed.indices) // 3


def stationary(catalog, folder, name, stage, scale):
    """Represent coincident, fully opaque immortal births with one emitter-local render model."""
    from mounts.doom_dark_ages.darkages.particles import _angle_basis

    props = stage.get("systemProperties")
    def keys(node):
        return {p.key for p in node.children or []} if node else set()

    if (props.scalar("immortal") != "true" or props.scalar("space") != '"PSPACE_TYPE_EMITTER_SPACE"'
            or props.scalar("alignment") != '"PALIGN_TYPE_EMITTER"'
            or props.scalar("cpuSpawnRate", "baseValue") != "1"
            or props.find("cpuSpawnRate", "modifiers")
            or keys(props) - {"spawnMode", "cpuSpawnRate", "immortal", "lifeTime", "material", "opaqueMesh",
                              "opaqueMaterialOverride", "alignment", "space", "timeOffset"}
            or stage.scalar("rendering", "mode") != '"PRENDER_MODE_UNLIT"'
            or stage.scalar("rotation", "type") not in (None, '"PROT_TYPE_EULER"')
            or stage.scalar("size", "mode") is not None
            or keys(stage) - {"geometryBoundsFactor", "estSpawnBounds", "systemProperties",
                              "rendering", "offsets", "color", "rotation", "size"}
            or keys(stage.find("color", "color")) - {"initialColor"} or keys(stage.get("color")) - {"color"}
            or keys(stage.get("rendering")) - {"mode"} or keys(stage.get("size")) - {"size", "size3D"}
            or keys(stage.get("rotation")) - {"type", "axis", "pitch", "yaw", "angle"}):
        raise ValueError("Opaque stage has movement, alignment or colour controls outside a stationary model")

    def constant(node, default):
        if node and any(k.key != "baseValue" for k in node.children or []):
            raise ValueError("Stationary opaque particle has time-varying or random controls")
        return float(node.scalar("baseValue", default=str(default))) if node else default

    xyz = np.zeros(3)
    for offset in items(stage.find("offsets", "offsets")):
        if any(c.key not in ("x", "y", "z") for c in offset.children):
            raise ValueError("Stationary opaque particle has a transformed offset")
        xyz += [constant(offset.get(k), 0.) for k in "xyz"]
    angles = [constant(stage.find("rotation", k), 0.) for k in ("pitch", "yaw", "angle")]
    size = constant(stage.find("size", "size"), 1.)
    basis = _angle_basis(angles)
    mesh = unquote(props.scalar("opaqueMesh"))
    asset = catalog.find("model", mesh)
    if not asset:
        raise ValueError(f"Missing mounted opaque mesh {mesh}")
    surfaces = lod(catalog, asset, 0)
    colour, albedo = _flat_colour(catalog, stage)
    if colour[3] != 255:
        raise ValueError("Coincident translucent births need separate blend layers")
    tex = "images/presentation/opaque_flat_" + bytes(colour).hex()
    image = bimage.cook(colour.reshape(1, 4), 1, 1, fmt=bimage.FMT_RGBA8)
    particle_model_art._write(folder, tex + ".bimage", bimage.serialize(image))
    text = f'{{\nstageprogram basicblendtwoside\ntransmap "{tex}.tga"\n{TAIL}}}\n'
    material = "materials/presentation/opaque_" + sha256(text.encode()).hexdigest()[:16]
    particle_model_art._write(folder, material + ".decl", text.encode())
    posed = [replace(s, positions=size * s.positions @ basis.T + xyz, normals=s.normals @ basis.T) for s in surfaces]
    model_data = model.build_editor_model(posed, {s.material: "_white" for s in surfaces})
    stem = "meshes/presentation/opaque_" + sha256(model_data).hexdigest()[:16]
    particle_model_art._write(folder, stem + ".bmodel", model_data)
    row = Node("", children=[])
    row.set("name", quote(name))
    row.set("type", '"FX_MODEL"')
    row.set("size", f"{scale:.9g}")
    row.ensure("modelParms").set("modelName", quote(stem + ".lwo"))
    row.ensure("modelParms").set("customMaterial", quote(material))
    if delay := props.scalar("timeOffset"):
        for axis in "xy":
            row.ensure("delay").set(axis, delay)
    return [row], {"stage": name, "status": "native-model", "source_mesh": mesh, "model": stem + ".lwo",
                   "material_override": unquote(props.scalar("opaqueMaterialOverride")), "source_albedo": albedo,
                   "source_lod": 0, "triangles": sum(len(s.indices) // 3 for s in surfaces),
                   "scale": size, "offset_metres": xyz.tolist(), "angles_degrees": angles,
                   "limits": ["All immortal births share one fully opaque pose. One render model draws their surface."]}


def emit(catalog, folder, particle, name, stage, scale):
    props = stage.get("systemProperties")
    allowed = {"geometryBoundsFactor", "estSpawnBounds", "systemProperties", "rendering", "offsets",
               "color", "rotation", "size", "parmCustomPath"}
    if extra := {child.key for child in stage.children} - allowed:
        raise ValueError(f"Unsupported opaque particle modules: {', '.join(sorted(extra))}")
    for node, keys in ((props, {"spawnMode", "cpuSpawnRate", "lifeTime", "material", "opaqueMesh",
                               "opaqueMaterialOverride", "space", "cycles", "deadTime", "emissionTime", "timeOffset"}),
                       (stage.get("color"), {"color", "opacity"}), (stage.find("color", "color"), {"initialColor"}),
                       (stage.get("rendering"), {"mode"}), (stage.get("rotation"), {"type", "axis", "pitch", "yaw", "angle"}),
                       (stage.get("size"), {"mode", "size", "size3D"})):
        if node and (extra := {child.key for child in node.children} - keys):
            raise ValueError(f"Unsupported opaque particle {node.key} controls: {', '.join(sorted(extra))}")
    if (stage.scalar("parmCustomPath", "type") != '"PPATH_HELIX"'
            or props.scalar("space") != '"PSPACE_TYPE_EMITTER_SPACE"'
            or props.scalar("spawnMode") != '"PSPAWN_MODE_AMOUNT"'
            or int(props.scalar("cycles", default="0"))
            or stage.scalar("rendering", "mode") != '"PRENDER_MODE_UNLIT"'
            or stage.scalar("size", "mode") == '"PSIZE_MODE_3D"'
            or stage.scalar("rotation", "type") not in (None, '"PROT_TYPE_EULER"')):
        raise ValueError("Opaque mesh stage needs a repeating, unlit, emitter-space Euler helix with uniform sizing")
    emission = float(props.scalar("emissionTime", default="1"))
    cycle = emission + float(props.scalar("deadTime", default="0"))
    life = float(props.scalar("lifeTime", "baseValue", default="1"))
    amount = float(props.scalar("cpuSpawnRate", "baseValue"))
    if (not amount.is_integer() or amount <= 0 or emission <= 0 or cycle <= 0 or life <= 0
            or props.find("lifeTime", "modifiers") or props.find("cpuSpawnRate", "modifiers")):
        raise ValueError("Opaque particle ring needs a fixed amount and lifetime")
    count = int(amount)
    groups = math.ceil((life + emission) / cycle)
    period = groups * cycle
    material, albedo = _pose_material(catalog, stage, folder)
    mesh, yaw, triangles, pose_triangles = _pose_mesh(catalog, stage, particle, name, life, emission, period, count)
    stem = "meshes/presentation/opaque_" + sha256(mesh).hexdigest()[:16]
    particle_model_art._write(folder, stem + ".bmodel", mesh)
    clock = particle_model_art._table(folder, [(0., 0.), (1., FRAMES)])
    ages = np.linspace(0., 1., len(yaw))
    rows = []
    for i in range(groups):
        row = Node("", children=[])
        row.set("name", quote(f"{name}_{i}"))
        row.set("group", quote(name))
        row.set("type", '"FX_MODEL"')
        row.set("originType", '"FX_ORG_TRACK_POS"')
        row.set("rotationType", '"FX_ROT_EXPLICIT_TABLES_LOCAL"')
        row.set("duration", f"{period:.9g}")
        row.set("size", f"{scale:.9g}")
        angles = np.degrees(yaw) + i * 360 / groups
        # The native table accepts 64 knots. The common motion is static for the last two samples.
        yaw_table = particle_model_art._table(folder, list(zip(ages[:-2], angles[:-2], strict=True)) + [(1., angles[-1])])
        row.set("rotateTableYaw", quote(yaw_table))
        row.set("customRenderParm", '"gpuparticletexanimparms0"')
        row.set("customTable1", quote(clock))
        delay = float(props.scalar("timeOffset", default="0")) + i * cycle
        for axis in "xy":
            row.ensure("delay").set(axis, f"{delay:.9g}")
        row.ensure("modelParms").set("modelName", quote(stem + ".lwo"))
        row.ensure("modelParms").set("customMaterial", quote(material))
        rows.append(row)
    return rows, {
        "stage": name, "status": "native-model", "source_mesh": unquote(props.scalar("opaqueMesh")),
        "source_lod": "coarsest", "triangles_per_rock": triangles, "triangles_per_pose_bank": pose_triangles,
        "model": stem + ".lwo", "model_bytes": len(mesh), "material_override": unquote(props.scalar("opaqueMaterialOverride")),
        "source_albedo": albedo, "pose_frames": FRAMES, "period_s": period, "action_count": groups,
        "particles_per_emission": count, "lifetime_s": life, "emission_s": emission, "cycle_s": cycle,
        "limits": ["The source-authored far LOD renders at every distance.",
                   "Each rock has an independent seeded orbit, size, Euler spin, birth and fade; subsequent groups replay the bank at rotated azimuths.",
                   "The native yaw clock moves continuously while residual 3D poses crossfade between samples.",
                   "Counts use the authored base quality; the unlit albedo uses target alpha blending."],
    }
