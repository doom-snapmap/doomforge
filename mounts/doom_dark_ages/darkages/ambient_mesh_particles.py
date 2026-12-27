"""Cook moving opaque ambient particles as independently posed DOOM 2016 mesh particles."""

from collections import defaultdict
from hashlib import sha256
import math
import struct

import numpy as np

from mounts.sdk.core.decl.decltext import quote, unquote
from mounts.doom_dark_ages.darkages import ambient_mesh_material, model, particle_collision, particle_kinematics, particle_model_art, particle_stage
from mounts.doom_dark_ages.darkages.read.presentation import items, value
from mounts.doom_dark_ages.darkages.read.static_model import lod
from mounts.sdk.doom2016.effects import particle_motion
from mounts.sdk.doom2016.model import particle as pmodel
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def quad_indices(indices):
    """The native quad uses (0,1,3) and (0,3,2). Share only identical source indices."""
    faces = np.asarray(indices).reshape(-1, 3).tolist()
    edges = defaultdict(list)
    for i, (a, b, c) in enumerate(faces):
        for u, v, w in ((a, b, c), (b, c, a), (c, a, b)):
            edges[u, v].append((i, w))
    used = set()
    for i, (a, b, c) in enumerate(faces):
        if i in used:
            continue
        used.add(i)
        for u, v, w in ((a, b, c), (b, c, a), (c, a, b)):
            match = next(((j, d) for j, d in edges[u, w] if j not in used), None)
            if match:
                j, d = match
                used.add(j)
                yield u, v, d, w
                break
        else:
            yield a, b, c, c


def _geometry(catalog, folder, stage):
    props = stage.get("systemProperties")
    mesh = unquote(props.scalar("opaqueMesh"))
    asset = catalog.find("model", mesh)
    if not asset or asset.entry.resource_version != 81:
        raise ValueError(f"No mounted v81 source geometry for {mesh}")
    levels, = struct.unpack_from("<I", catalog.body(asset), 12)
    for level in range(levels):
        draws = lod(catalog, asset, level)
        triangles = sum(len(s.indices) // 3 for s in draws)
        if not triangles or triangles * 2 > pmodel.STOCK_MAX_PARTICLE_VERTICES:
            continue
        strips = [list(quad_indices(s.indices)) for s in draws]
        vertices = sum(len(q) * 4 for q in strips)
        if vertices <= pmodel.STOCK_MAX_PARTICLE_VERTICES:
            break
    else:
        raise ValueError(f"No complete authored LOD of {mesh} fits the native particle mesh")
    override = unquote(props.scalar("opaqueMaterialOverride", default='""'))
    if not override or override == "NULL":
        original = {s.material for s in draws}
        if len(original) != 1:
            raise ValueError("One native particle mesh requires one material")
        override, = original
    look = ambient_mesh_material.cook(catalog,folder,override)
    records = bytearray()
    for surface, quads in zip(draws, strips, strict=True):
        normals, tangents, signs = model._basis(surface.positions, surface.uvs,
                                                surface.indices.reshape(-1, 3), surface.normals)
        normals = np.rint((normals + 1) * 127.5).clip(0, 255).astype("u1")
        tangents = np.rint((tangents + 1) * 127.5).clip(0, 255).astype("u1")
        for i in np.asarray(quads).ravel():
            records += (struct.pack(">3f", *surface.positions[i]) + bytes(8) + normals[i].tobytes() + b"\0"
                        + tangents[i].tobytes() + bytes([128 if signs[i] else 0]) + b"\xff" * 4
                        + struct.pack(">2f", *surface.uvs[i]) + bytes(8))
    blob, meta = pmodel.particle_model(pmodel.PMODEL_MAGIC + struct.pack(">I", vertices) + records)
    ref = "meshes/presentation/debris_" + sha256(blob).hexdigest()[:16]
    particle_model_art._write(folder, ref + ".pmodel", blob)
    return dict(source_mesh=mesh, source_material=override, lod=level, source_triangles=triangles,
                mesh=ref, **look, **meta)


def _sample(field, ages, default, rng, scalars):
    """Evaluate the same seed for all age samples of each birth modifier."""
    if not field:
        return np.full(len(ages), float(default))
    clean = field.copy()
    scale = 1.
    mods = clean.get("modifiers")
    kept = []
    for m in items(mods):
        kind = unquote(m.scalar("className"))
        obj = m.get("object")
        def number(k, reset):
            return float(obj.scalar(k, default=str(reset))) if obj else reset
        if kind == "idParticleScalarModifierRandom":
            scale *= rng.uniform(number("min", 0), number("max", 1))
        elif kind == "idParticleScalarModifierVariance":
            scale *= 1 + number("variance", 0) * rng.uniform(-1, 1)
        else:
            kept.append(m)
    if mods:
        mods.children = []
        mods.set("num", str(len(kept)))
        for i, m in enumerate(kept):
            m.key = f"item[{i}]"
            mods.children.append(m)
    limits = {}
    values = particle_stage._scalar(clean, ages, default, scalars, limits, "value", {})
    if limits:
        raise ValueError(f"Unsupported moving mesh scalar {limits}")
    return values * scale


def _trajectory(stage, ages, life, rng, scalars, sample, seed, index, count):
    dist = stage.get("spawnDistribution")
    shape = unquote(dist.scalar("type", default='""')) if dist else ""
    radii = np.array([sample(f"spawnDistribution.size.size[{i}]")[0] for i in range(3)])
    if shape in ("PDIST_GPU_BOX", ""):
        p = rng.uniform(-1., 1., 3) * radii
    elif shape in ("PDIST_GPU_SPHERE_SURFACE", "PDIST_GPU_SPHERE"):
        if dist.scalar("evenDistribution") == "true" and shape.endswith("_SURFACE"):
            z = 1 - 2*(index + .5)/count
            theta = math.pi*(3 - math.sqrt(5))*index
            r = math.sqrt(1-z*z)
            direction = np.array([r*math.cos(theta), r*math.sin(theta), z])
        else:
            direction = rng.normal(size=3)
        p = radii * direction / np.linalg.norm(direction)
        if shape.endswith("_SPHERE"):
            p *= rng.random() ** (1 / 3)
    else:
        raise ValueError(f"Unsupported opaque particle birth distribution {shape}")
    offsets = np.zeros((len(ages), 3))
    for o in items(stage.find("offsets", "offsets")):
        offsets += np.stack([_sample(o.get(axis), ages, 0., rng, scalars) for axis in "xyz"],axis=1)
    p += offsets[0]
    v = np.array([sum(sample(k + ".offset" + axis)[0] for k in ("velocity", "velocityOffset")) for axis in "XYZ"])
    motion = particle_motion.Motion()
    if stage.get("velocitySphere"):
        motion.launch = sample("velocitySphere.radius")[0]
        motion.uniform_volume = True
        motion.ball_scale = (1., 1.)
    if cone := stage.get("velocityCone"):
        motion.uniform_volume = True
        speed = sample("velocityCone.speed")[0]
        motion.cone_speeds = (speed, speed)
        motion.cone_angles = tuple(math.radians(sample("velocityCone."+key)[0]) for key in ("pitchAngle","yawAngle"))
        axis = tuple(float(cone.scalar("axis", ch, default=str(reset))) for ch,reset in zip("xyz",(0.,0.,1.)))
        if axis != (0.,0.,1.):
            motion.cone_rotation = particle_kinematics._cone_rotation(axis)
    v = np.array(particle_motion.launch_velocity(motion, seed, v))
    if attraction := stage.get("attractor"):
        if attraction.scalar("type") != '"PATTRACT_TYPE_POINT"':
            raise ValueError("Unsupported moving opaque particle attractor")
        motion.attract_kind = 1.
        motion.attract_at = tuple(float(attraction.scalar("position", ch, default="0")) for ch in "xyz")
        motion.attract_radius = float(attraction.scalar("radius", default="0"))
        motion.attract_strength = sample("attractor.factor")[0]
        motion.emitter_drag0 = motion.emitter_drag1 = sample("attractor.resistance")[0]
        motion.emitter_drag_radius = float(attraction.scalar("resistanceRadius", default="0"))
    force = np.stack([sample("acceleration." + ch) for ch in "xyz"], axis=1)
    force[:, 2] -= float(stage.scalar("gravity", "gravity", default="0"))
    collision, = items(stage.find("collision", "collisions")) or (None,)
    plane = ()
    if collision and collision.scalar("source", default='"PCOLLISION_SOURCE_WORLD"') == '"PCOLLISION_SOURCE_WORLD"':
        particle_collision.apply(stage, motion, {})
        if motion.collides():
            for key in ("collide_thickness","collide_offset","collide_speed","collide_penetration"):
                setattr(motion,key,getattr(motion,key) / UNITS_PER_METRE)
            plane = (((0.,0.,1.),0.),)
    kill = collision and collision.scalar("mode") == '"PCOLLISION_MODE_INSTANT_KILL"'
    minimum = float(collision.scalar("minimalLifeTime",default="0")) if kill else 0.
    depth = float(collision.scalar("depthOffset",default="0")) if kill else 0.
    # Integrate in source metres. The native stage plays these positions in emitter units.
    # A model particle's shader has no access to the live scene's depth-collision query.
    path, death = [p.copy()], life
    frame = particle_motion.Frame()
    for j, dt in enumerate(np.diff(ages) * life):
        n = max(1, math.ceil(dt * 60))
        step = dt / n
        for sub in range(n):
            t = (sub + .5) / n
            motion.accel = (1 - t) * force[j] + t * force[j + 1]
            age = ages[j]*life + sub*step
            if age >= death:
                break
            before = p[2]
            dead = particle_motion._one(motion, frame, seed, j*n+sub, age, step, life, p, v, planes=plane)
            if dead or (kill and age >= minimum and before >= -depth and p[2] < -depth):
                death = age + step
        path.append(p.copy())
    return np.array(path) + offsets - offsets[0], death


def _parameter(slot, ages, values, tables, folder):
    # The engine evaluates CURVE_GENERIC as val0 * table(age) + val1. Births with
    # different sizes or spin amplitudes therefore share the same normalized curve.
    bias = values[0]
    raw = values - bias
    gain = raw[np.argmax(np.abs(raw))]
    if abs(gain) < 1e-8 or np.allclose(values, bias + ages*(values[-1]-bias), rtol=1e-8, atol=1e-8):
        particle_stage._parameter(slot, ages, values, tables, folder)
        return
    curve = np.round(raw / gain, 7)
    curve[curve == 0.] = 0.
    particle_stage._parameter(slot, ages, curve, tables, folder)
    if slot.scalar("calcType") == '"PARTICLE_CALC_CURVE_GENERIC"':
        slot.set("val0", f"{gain:.9g}")
        slot.set("val1", f"{bias:.9g}")
    else:
        particle_stage._parameter(slot, ages, values, tables, folder)


def emit(catalog, folder, particle, name, stage, tables, scalars):
    from mounts.doom_dark_ages.darkages import particles
    props = stage.get("systemProperties")
    unsupported = {n.key for n in stage.children} - {
        "geometryBoundsFactor", "estSpawnBounds", "systemProperties", "rendering", "color", "emissive",
        "spawnDistribution", "offsets", "velocitySphere", "velocityCone", "velocity", "velocityOffset", "acceleration",
        "gravity", "attractor", "rotation", "size", "curlNoise", "collision", "spawnChildren"}
    if unsupported or stage.scalar("size", "mode") == '"PSIZE_MODE_3D"':
        raise ValueError(f"Unsupported moving opaque particle modules {sorted(unsupported)}")
    art = _geometry(catalog, folder, stage)
    shaded = stage.copy()
    color = shaded.ensure("color").ensure("color").ensure("initialColor")
    for key, gain in zip("rgb", art["stage_tint"]):
        color.set(key,f"{float(color.scalar(key,default='1')) * gain:.9g}")
    base, limits = particles._stage(catalog, shaded, name, folder, tables, scalars, opaque_art=art)
    if base is None:
        raise ValueError(str(limits))
    for k in ("offset", "distribution", "gravity", "acceleration", "initialRotation", "rotation", "size"):
        base.remove(k)
    base.ensure("orientation").set("type", '"POR_XYZ"')
    system = base.get("systemProperties")
    count = int(system.scalar("totalParticles"))
    duration = float(system.scalar("emissionTime"))
    period = duration + float(props.scalar("deadTime", default="0"))
    immortal = props.scalar("immortal") == "true"
    if period <= 0:
        raise ValueError("A repeating mesh particle needs a positive period")
    offset = float(system.scalar("timeOffset", default="0"))
    spread = duration if system.scalar("spawnBunching") == "1" else 0
    life_range = particles._range(props.get("lifeTime"))
    rows, pose_bounds, witnesses = [], [], []
    ages = np.linspace(0., 1., 64)
    for i in range(count):
        seed = int.from_bytes(sha256(f"{particle}/{name}/{i}".encode()).digest()[:4], "big")
        rng = np.random.default_rng(seed)
        def sample(path, default=0.):
            return _sample(stage.find(*path.split(".")), ages, default, rng, scalars)
        life = 32. if immortal else rng.uniform(*life_range)
        if life <= 0:
            raise ValueError("Moving mesh birth needs a positive lifetime")
        xyz, death = _trajectory(stage, ages, life, rng, scalars, sample, seed, i, count)
        xyz *= UNITS_PER_METRE
        size = sample("size.size", 1.)
        size[ages*life > death] = 0.
        rotation = stage.get("rotation")
        angles = [sample("rotation." + k) for k in ("angle", "pitch", "yaw")]
        if rotation and rotation.scalar("type") == '"PROT_TYPE_AXISANGLE"':
            axis = np.array([float(rotation.scalar("axis", k, default="0")) for k in "xyz"])
            if np.count_nonzero(axis) != 1:
                raise ValueError("Moving mesh rotation requires an axial or Euler rotation")
            ax = int(np.flatnonzero(axis)[0])
            angles = [np.zeros(len(ages)) for _ in range(3)]
            angles[ax] = np.sign(axis[ax]) * (sample("rotation.angle") + np.degrees(sample("rotation.rotationSpeed")) * ages * life)
        if props.scalar("alignment") == '"PALIGN_TYPE_FACE_EMITTER_LOCK_Z"':
            angles[2] += np.degrees(np.unwrap(np.arctan2(-xyz[:,1], -xyz[:,0])))
        if props.scalar("randomRoll") == "true":
            angles[0] += rng.uniform(0, 360)
        for j in (12, 28, 44):
            if size[j] > 0:
                witnesses.append(dict(birth=i, local_xyz=xyz[j].round(2).tolist(), size=float(size[j]),
                                      seconds=round(offset + spread*i/count + ages[j]*life, 4)))
        row = base.copy()
        row.set("stageName", quote(f"{name}_mesh_{i}"))
        system = row.get("systemProperties")
        system.set("totalParticles", "1")
        system.set("spawnBunching", "0")
        particles._fixed(system, "particleLife", life)
        bound = np.linalg.norm(np.max(np.abs(art["bounds"]), axis=0)) * np.max(np.abs(size))
        bounds = np.stack((xyz.min(0)-bound, xyz.max(0)+bound))
        pose_bounds.append(bounds)
        for j, values in enumerate(bounds):
            for c, v in zip("xyz", values):
                row.ensure("bounds").ensure("b").ensure(f"b[{j}]").set(c, f"{v:.9g}")
        for axis in range(3):
            for outer, inner, data in (("offset", "offset", xyz[:,axis]), ("size", "size", size * (-1 if axis==2 else 1)),
                                       ("initialRotation", "initialAngle", angles[axis])):
                slot = row.ensure(outer).ensure(inner).ensure(f"{inner}[{axis}]")
                _parameter(slot, ages, data, tables, folder)
        phases = 1 if immortal else max(1, math.ceil(life / period - 1e-8))
        for phase in range(phases):
            r = row.copy()
            sp = r.get("systemProperties")
            sp.set("timeOffset", f"{offset + spread*i/count + phase*period:.9g}")
            particles._fixed(sp, "deadTime", 0. if immortal else max(0., phases*period - life))
            rows.append(r)
    residual = {k:value(stage.get(k)) for k in ("curlNoise", "collision", "spawnChildren") if stage.get(k)}
    all_bounds = np.asarray(pose_bounds)
    return rows, dict(stage=name, status="native-particle", target_stages=len(rows),
        target_stage_names=sorted({unquote(row.scalar("stageName")) for row in rows}),
        source_controls={"opaqueMesh":{"mesh":art["source_mesh"], "material_override":art["source_material"],
                                      "target":"native particle mesh", "material":art["material"]}},
        source_modules=[q.key for q in stage.children], opaque_particle={**art, "births_per_emission":count,
        "timing_mode":unquote(props.scalar("spawnMode",default='"PSPAWN_MODE_RATE"')), "period_seconds":period,
        "source_life_range":list(life_range), "immortal_track_seconds":32 if immortal else None,
        "trajectory_bounds":[all_bounds[:,0].min(0).tolist(), all_bounds[:,1].max(0).tolist()],
        "variation":"Per-birth deterministic source draws repeat with each cycle; rate uses nominal author quality.",
        "pose_witnesses":sorted(witnesses,key=lambda w:-w["size"])[:4],
        "world_collision":"Horizontal plane at the emitter origin; arbitrary scene geometry and depth events are unavailable.",
        "residual":residual})
