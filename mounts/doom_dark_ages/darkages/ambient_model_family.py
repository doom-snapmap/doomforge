"""Play parent-triggered opaque ambient particles on native FX model clocks."""

from dataclasses import replace
from functools import lru_cache
from hashlib import sha256

import numpy as np

from mounts.sdk.core.decl.decltext import Node, parse, quote, unquote
from mounts.doom_dark_ages.darkages import materials, model, particle_curve, particle_model_art, particle_stage
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.doom_dark_ages.darkages.read.static_model import lod
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def _life(stage):
    return float(stage.scalar("systemProperties", "lifeTime", "baseValue", default="1"))


def _curve(catalog, name):
    asset = catalog.find("table", name) or catalog.group_assets("core", "table", {name}).get(name.lower())
    if not asset:
        raise ValueError(f"Missing particle curve {name}")
    table = parse(catalog.body(asset).decode()).find("edit", "table")
    if table.scalar("curveType", default='"LINEAR"') == '"LINEAR"':
        x, y = np.asarray(particle_curve.points(catalog, name)).T
        return lambda t: np.interp(t, x, y)
    values = table.get("values")
    if table.scalar("curveType") != '"SPLINE"' or values.scalar("boundaryType") != '"CLOSED"':
        raise ValueError(f"Unsupported particle spline {name}")
    n = int(values.scalar("numKnots"))
    x, y = np.array(
        [
            [float(values.scalar(axis, f"{axis}[{i}]", default="0")) for i in range(n)]
            for axis in ("times", "values")
        ]
    )
    low, high = (float(table.scalar(k, default=v)) for k, v in (("_min", "0"), ("_max", "1")))
    y = low + (high - low) * y
    if n < 3 or np.any(np.diff(x) <= 0) or not np.isclose(y[0], y[-1]):
        raise ValueError(f"Invalid closed particle spline {name}")
    # Catmull-Rom uses the preceding and following knot, wrapping at the repeated end knot.
    xp = np.r_[x[-2] - (x[-1] - x[0]), x, x[1] + (x[-1] - x[0])]
    yp = np.r_[y[-2], y, y[1]]
    slopes = (yp[2:] - yp[:-2]) / (xp[2:] - xp[:-2])

    def sample(t):
        t = np.clip(t, x[0], x[-1])
        i = np.clip(np.searchsorted(x, t, side="right") - 1, 0, n - 2)
        width = x[i + 1] - x[i]
        u = (t - x[i]) / width
        return (
            (2 * u**3 - 3 * u**2 + 1) * y[i]
            + (u**3 - 2 * u**2 + u) * width * slopes[i]
            + (-2 * u**3 + 3 * u**2) * y[i + 1]
            + (u**3 - u**2) * width * slopes[i + 1]
        )

    return sample


class LocalPaths:
    def __init__(self, catalog, decl, seed):
        self.curve = lru_cache(None)(lambda name: _curve(catalog, name))
        self.rng = np.random.default_rng(int.from_bytes(sha256(seed.encode()).digest()[:8], "big"))
        self.random = {}
        self.paths = {}
        for path in items(decl.get("emitterCurves")):
            points = path.get("controlPoints")
            knots = np.array(
                [
                    [float(points.scalar(f"item[{i}]", k, default="0")) for k in "xyz"]
                    for i in range(int(points.scalar("num")))
                ]
            )
            self.paths[unquote(path.scalar("curve"))] = (
                knots,
                unquote(path.scalar("type", default='"LINEAR"')),
            )

    def scalar(self, node, age, reset=0.0):
        value = np.full(age.shape, float(node.scalar("baseValue", default=str(reset))) if node else reset)
        for idx, (kind, obj) in enumerate(particle_stage.modifiers(node)):
            key = (node, idx)

            def num(k, d):
                return float(obj.scalar(k, default=str(d))) if obj else d

            if key not in self.random:
                self.random[key] = self.rng.random()
            seed = self.random[key]
            source = obj.scalar("functionOf") if obj else None
            t = np.full(age.shape, seed) if source == '"FUNCTION_OF_PARTICLE_SEED"' else age
            if kind == "idParticleScalarModifierRandom":
                value *= num("min", 0) + (num("max", 1) - num("min", 0)) * seed
            elif kind == "idParticleScalarModifierCurve":
                value *= self.curve(unquote(obj.scalar("curve")))(t) + num("offset", 0)
            elif kind == "idParticleScalarModifierLinearRamp":
                mode = unquote(obj.scalar("easing", default='""')) if obj else ""
                if mode == "EASE_IN_OUT_EXPO":
                    f = np.where(
                        t <= 0,
                        0,
                        np.where(
                            t >= 1, 1, np.where(t < 0.5, 2 ** (20 * t - 10) / 2, (2 - 2 ** (-20 * t + 10)) / 2)
                        ),
                    )
                else:
                    f = particle_stage._ease(t, mode)
                if f is None:
                    raise ValueError("unsupported model family easing " + mode)
                value *= num("initialValue", 0) * (1 - f) + num("finalValue", 1) * f
            elif kind == "idParticleScalarModifierFadeInOut":
                for side, elapsed in (("In", age), ("Out", 1 - age)):
                    span = num("fade" + side, 0)
                    if span > 0:
                        mode = unquote(obj.scalar("easing" + side, default='""'))
                        gain = particle_stage._ease(np.minimum(1, elapsed / span), mode)
                        if gain is None:
                            raise ValueError("unsupported model family fade " + mode)
                        value *= gain
            elif kind == "idParticleScalarModifierSine":
                value *= num("offset", 0) + num("scale", 1) * np.sin(
                    2 * np.pi * (num("timeMultiplier", 1) * t + num("phase", 0))
                )
            elif kind == "idParticleScalarModifierBinary" and (
                not obj or {c.key for c in obj.children} <= {"a"}
            ):
                value *= num("a", 1)
            else:
                raise ValueError("unsupported model family scalar " + kind)
        return value

    def vector(self, node, keys, age):
        return np.column_stack([self.scalar(node.get(k) if node else None, age) for k in keys])

    def spline(self, stage, age):
        spline = stage.get("parmSplinePath")
        if not spline:
            return np.zeros((len(age), 3))
        curves = items(spline.get("curves"))
        values = []
        for entry in curves:
            if entry is None:
                continue
            knots, kind = self.paths[unquote(entry.scalar("curve", "name"))]
            control = entry.find("timing", "param")
            t = np.clip(self.scalar(control, age, 1.0) if control else age, 0, 1) * (len(knots) - 1)
            i = np.minimum(t.astype(int), len(knots) - 2)
            u = (t - i)[:, None]
            b, c = knots[i], knots[i + 1]
            if kind == "PARTICLE_CURVE_CATMULL_ROM_SPLINE":
                a, d = knots[np.maximum(i - 1, 0)], knots[np.minimum(i + 2, len(knots) - 1)]
                values.append(
                    b + 0.5 * u * ((c - a) + u * ((2 * a - 5 * b + 4 * c - d) + u * (-a + 3 * b - 3 * c + d)))
                )
            else:
                values.append(b + (c - b) * u)
        if len(values) == 1:
            return values[0]
        if len(values) != 2:
            raise ValueError("unsupported source spline count")
        f = self.scalar(spline.get("lerpFactor"), age, 0.0)[:, None]
        return values[0] * (1 - f) + values[1] * f

    def transform(self, points, rows, age):
        for transform in items(rows):
            if not transform:
                continue
            kind = transform.scalar("type", default='"PPARM_TRANSFORM_TYPE_OFFSET"')
            x, y, z = self.vector(transform, ("x0", "y0", "z0"), age).T
            if kind == '"PPARM_TRANSFORM_TYPE_OFFSET"':
                points += np.column_stack((x, y, z))
            elif kind == '"PPARM_TRANSFORM_TYPE_ROTATION"':
                # Source PPARM rotations apply inverse yaw, pitch and roll, as in projectile_ribbon._centres.
                for axis, angle in zip((2, 1, 0), (-x, -y, -z)):
                    u, v = (axis + 1) % 3, (axis + 2) % 3
                    r = np.radians(angle)
                    a, b = points[:, u].copy(), points[:, v].copy()
                    points[:, u], points[:, v] = a * np.cos(r) - b * np.sin(r), a * np.sin(r) + b * np.cos(r)
            else:
                raise ValueError("unsupported particle path transform " + kind)
        return points

    def local_position(self, stage, age):
        p = np.zeros((len(age), 3))
        for offset in items(stage.find("offsets", "offsets")):
            if offset:
                p += self.vector(offset, ("x", "y", "z"), age)
        p = self.transform(p, stage.find("parmTransform", "preTransform"), age) + self.spline(stage, age)
        p = self.transform(p, stage.find("parmTransform", "postTransform"), age)
        life = _life(stage)
        p += self.vector(stage.get("velocity"), ("offsetX", "offsetY", "offsetZ"), age) * age[:, None] * life
        if acceleration := stage.get("acceleration"):
            grid = np.linspace(0, 1, 129)
            acc = self.vector(acceleration, ("x", "y", "z"), grid)
            dt = life / 128
            vel = np.vstack(([0, 0, 0], np.cumsum((acc[:-1] + acc[1:]) * dt / 2, axis=0)))
            dis = np.vstack(([0, 0, 0], np.cumsum((vel[:-1] + vel[1:]) * dt / 2, axis=0)))
            p += np.column_stack([np.interp(age, grid, v) for v in dis.T])
        return p


def _art(catalog, folder, mesh, override):
    token = sha256((mesh + "\0" + override).encode()).hexdigest()[:16]
    family = "child_" + token
    stem = "meshes/presentation/" + family
    material = "materials/" + family + "/surface1"
    if (folder / (stem + ".bmodel")).is_file() and (folder / (material + ".decl")).is_file():
        return stem + ".lwo", material
    obj = catalog.find("model", mesh)
    if not obj:
        raise ValueError("missing child mesh " + mesh)
    draws = [replace(s, material=override) for s in lod(catalog, obj, 0)]
    # The event binds the material via its author-relative name. Native draw vertices
    # retain the authored UVs and the same canonical pages as an ordinary static prop.
    mapping = materials.write_body_materials(
        catalog, draws, folder, family, family=family, surfacetype="surftype_stone"
    )
    if mapping.get(override) != f"mods/{family}/{family}/surface1":
        raise ValueError("unsupported child mesh material " + override)
    blob = model.build_editor_model(draws, {override: "_white"})
    particle_model_art._write(folder, stem + ".bmodel", blob)
    return stem + ".lwo", material


def _schedule(stages, root):
    def walk(name, start, ancestors, depth):
        if name in (s[0] for s in ancestors):
            raise ValueError("recursive ambient particle family")
        stage = stages[name]
        path = ancestors + [(name, start, stage)]
        yield path
        if depth == 0:
            return
        for link in items(stage.find("spawnChildren", "spawns")):
            name2 = unquote(link.scalar("stage"))
            condition = unquote(link.scalar("condition", default='""'))
            if name2 not in stages:
                continue
            rate = link.get("rate")
            if (
                not rate
                or {k.key for k in rate.children} != {"baseValue"}
                or float(rate.scalar("baseValue")) != 1
                or link.get("spawnChance")
            ):
                continue
            if condition not in (
                "PSPAWN_CONDITION_ON_BIRTH",
                "PSPAWN_CONDITION_ON_DEATH",
                "PSPAWN_CONDITION_AMOUNT_AT_TIME",
            ):
                continue
            delay = float(link.scalar("delay", default="0"))
            if condition == "PSPAWN_CONDITION_ON_DEATH":
                delay += _life(stage)
            yield from walk(name2, start + delay, path, depth - 1)

    return list(walk(root, 0.0, [], int(stages[root].scalar("spawnChildren", "maxRecurseCount", default="2"))))


def emit(catalog, folder, decl, source, particle, scale):
    if not decl.get("emitterCurves"):
        return [], {}
    stages = {
        unquote(i.scalar("name")): source[int(i.scalar("stageIndex"))]
        for i in items(decl.get("instances"))
        if i.scalar("type") == '"PARTICLE_STAGE_EMBEDDED"'
    }
    models = []
    records = {}
    for root, stage in stages.items():
        if (
            not stage.get("spawnChildren")
            or stage.scalar("systemProperties", "spawnMode") != '"PSPAWN_MODE_INSTANT"'
            or float(stage.scalar("systemProperties", "cpuSpawnRate", "baseValue", default="0")) != 1
            or stage.scalar("systemProperties", "cycles", default="0") != "0"
        ):
            continue
        compiler = LocalPaths(catalog, decl, particle + "/" + root)
        period = float(stage.scalar("systemProperties", "emissionTime", default="1")) + float(
            stage.scalar("systemProperties", "deadTime", default="0")
        )
        for path in _schedule(stages, root):
            name, birth, subject = path[-1]
            prop = subject.get("systemProperties")
            mesh = unquote(prop.scalar("opaqueMesh", default='""'))
            override = unquote(prop.scalar("opaqueMaterialOverride", default='""'))
            if (
                len(path) < 2
                or not mesh
                or not override
                or float(prop.scalar("cpuSpawnRate", "baseValue", default="0"))
            ):
                continue
            life = _life(subject)
            if life > period or min(life, period) <= 0:
                continue
            # Each row first starts at this child's source birth and then repeats on the
            # root period. Gate geometry through the inactive interval of that period.
            t = np.unique(np.r_[np.linspace(0, life, 59), min(period, life + 0.001), period - 0.001, period])
            t = t[t >= 0]
            age = np.minimum(t / life, 1)
            pos = np.zeros((len(t), 3))
            sample = birth + t
            for parent, born, node in reversed(path):
                elapsed = np.clip(sample - born, 0, _life(node))
                pos += compiler.local_position(node, elapsed / _life(node))
                if node.scalar("systemProperties", "space") != '"PSPACE_TYPE_PARENT_SPACE"':
                    sample = np.full(len(t), born)
            mesh_ref, material = _art(catalog, folder, mesh, override)
            row = Node("", children=[])
            row.set("name", quote(name))
            row.set("type", '"FX_MODEL"')
            row.set("duration", f"{period:.9g}")
            row.set("localOffset", "true")
            row.set("size", "1")
            row.set("rotationType", '"FX_ROT_EXPLICIT_TABLES_LOCAL"')
            if birth:
                for k in "xy":
                    row.ensure("delay").set(k, f"{birth:.9g}")
            row.ensure("modelParms").set("modelName", quote(mesh_ref))
            row.ensure("modelParms").set("customMaterial", quote(material))

            def table(key, val):
                row.set(key, quote(particle_model_art._table(folder, list(zip(t / period, val)))))

            for dim, k in enumerate("XYZ"):
                table("offsetTable" + k, pos[:, dim] * UNITS_PER_METRE * scale)
            for k, field in (("Pitch", "pitch"), ("Yaw", "yaw"), ("Roll", "angle")):
                table("rotateTable" + k, compiler.scalar(subject.find("rotation", field), age))
            sizes = compiler.scalar(subject.find("size", "size"), age, 1.0) * scale
            table("sizeTable", np.where(t <= life, sizes, 0))
            models.append(row)
            records[name] = dict(
                stage=name,
                status="native-model",
                parent_chain=[s[0] for s in path[:-1]],
                source_mesh=mesh,
                material_override=override,
                model=mesh_ref,
                material=material,
                birth_s=birth,
                lifetime_s=life,
                root_period_s=period,
                position_bounds_units=[
                    (pos.min(axis=0) * UNITS_PER_METRE * scale).tolist(),
                    (pos.max(axis=0) * UNITS_PER_METRE * scale).tolist(),
                ],
                samples=len(t),
                limits=[
                    "Native tracks linearly interpolate deterministic source paths. Per-frame random rotation uses a fixed birth sample.",
                    "Opaque material cutoffs use the source lifetime; intermediate source transparency is not reproduced.",
                ],
            )
    for record in list(records.values()):
        for relay in record["parent_chain"][1:]:
            if relay not in records:
                records[relay] = dict(stage=relay, status="compiled-relay", children=[])
            if records[relay]["status"] == "compiled-relay":
                records[relay]["children"].append(record["stage"])
    return models, records
