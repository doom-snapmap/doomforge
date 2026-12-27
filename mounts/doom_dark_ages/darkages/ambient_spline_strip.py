"""Cook the plane of an emitter-space spline ribbon into native, animated static particle strips."""

from hashlib import sha256
import struct

import numpy as np

from mounts.sdk.core.decl.decltext import quote, unquote
from mounts.doom_dark_ages.darkages import particle_stage
from mounts.doom_dark_ages.darkages.ambient_model_family import LocalPaths
from mounts.doom_dark_ages.darkages.read.presentation import items, value
from mounts.sdk.doom2016.model import particle as pmodel
from mounts.sdk.doom2016.units import UNITS_PER_METRE


def _longitudinal(node, u):
    result = np.full(len(u), float(node.scalar("baseValue", default="1")) if node else 1.0)
    limits = []
    for kind, obj in particle_stage.modifiers(node):

        def number(k, d):
            return float(obj.scalar(k, default=str(d))) if obj else d

        if (
            kind == "idParticleScalarModifierFadeInOut"
            and obj
            and obj.scalar("functionOf") == '"FUNCTION_OF_RIBBON_FRACTION"'
        ):
            for field, t in (("fadeIn", u), ("fadeOut", 1 - u)):
                if span := number(field, 0):
                    result *= np.minimum(t / span, 1)
        elif kind == "idParticleScalarModifierNoise":
            # Width noise is stochastic per knot, independently of the advancing particle clock.
            rng = np.random.default_rng(9813)
            result *= rng.uniform(number("min", 0), number("max", 1), len(u))
            limits.append("Knot noise replaces source octave noise with a deterministic bounded sample.")
        elif kind == "idParticleScalarModifierRemapModifier":
            # The remap acts on the previous normalized modifier before the base scalar.
            base = float(node.scalar("baseValue", default="1"))
            if base:
                result = base * (number("min", 0) + (number("max", 1) - number("min", 0)) * result / base)
    return result, limits


def emit(catalog, folder, decl, stage, name, tables, scale, scalars):
    from mounts.doom_dark_ages.darkages import particles

    curves = items(stage.find("parmSplinePath", "curves"))
    rb = stage.get("ribbon")
    if (
        len(curves) != 1
        or not curves[0]
        or not rb
        or not decl.get("emitterCurves")
        or curves[0].scalar("timing", "mode") != '"PTIME_FRAME_RIBBON_FRACTION"'
        or rb.scalar("activationMode") != '"PRIBBON_KNOT_ACTIVATION_INSTANT"'
        or rb.scalar("orientationType") != '"PRIBBON_ORIENT_TYPE_EMITTER"'
        or stage.scalar("systemProperties", "space") != '"PSPACE_TYPE_EMITTER_SPACE"'
    ):
        return None
    props = stage.get("systemProperties")
    path = unquote(curves[0].scalar("curve", "name"))
    if any(c.key not in {"timing", "curve"} for c in curves[0].children):
        return None
    sampled = LocalPaths(catalog, decl, name)
    if path not in sampled.paths:
        return None
    knots = int(rb.scalar("numKnots", default="1"))
    div = int(rb.scalar("subDivisions", default="1"))
    if not 2 <= knots <= 128 or not 1 <= div <= 16:
        return None
    u = np.linspace(0, 1, knots)
    p = sampled.spline(stage, u)
    # Authored spline plane defines the ribbon face; the centerline and both edges use the same basis.
    _, sv, v = np.linalg.svd(p - p.mean(axis=0), full_matrices=False)
    if sv[1] <= 1e-6 or sv[-1] > max(sv[0] * 0.001, 0.001):
        return None
    tangent = np.gradient(p, axis=0)
    side = np.cross(tangent, v[-1])
    side /= np.maximum(np.linalg.norm(side, axis=1)[:, None], 1e-10)
    width, limits = _longitudinal(stage.find("size", "size"), u)
    opacity, _ = _longitudinal(stage.find("color", "opacity"), u)
    # The emitter path translation follows the spline frame and is retained in the mesh.
    offset = np.zeros(3)
    for o in items(stage.find("offsets", "offsets")):
        if o:
            offset += sampled.vector(o, ("x", "y", "z"), np.array([0.0]))[0]
    edge = np.stack([p + offset + side * width[:, None] / 2, p + offset - side * width[:, None] / 2], axis=1)
    scale_op = None
    rot = np.eye(3)
    for transform in items(stage.find("parmTransform", "postTransform")):
        if not transform:
            continue
        kind = transform.scalar("type")
        if kind == '"PPARM_TRANSFORM_TYPE_SCALE"':
            if scale_op or not transform.get("x0"):
                return None
            scale_op = transform
        elif kind == '"PPARM_TRANSFORM_TYPE_ROTATION"':
            # PPARM x0,y0,z0 hold inverse yaw, pitch, roll.
            xyz = sampled.vector(transform, ("x0", "y0", "z0"), np.array([0.0]))[0]
            rot = particles._angle_basis([-xyz[1], -xyz[0], -xyz[2]]) @ rot
        else:
            return None
    edge = edge @ rot.T

    def smooth(arr):
        dense = [arr[0]]
        for i in range(knots - 1):
            a, b, c, d = arr[max(i - 1, 0)], arr[i], arr[i + 1], arr[min(i + 2, knots - 1)]
            for t in np.arange(1, div + 1) / div:
                dense.append(
                    b + 0.5 * t * ((c - a) + t * ((2 * a - 5 * b + 4 * c - d) + t * (-a + 3 * b - 3 * c + d)))
                )
        return np.asarray(dense)

    edges = smooth(edge)
    s = np.linspace(0, 1, len(edges))
    alphas = np.interp(s, u, opacity)
    base = stage.copy()
    for k in ("parmSplinePath", "parmTransform", "offsets", "ribbon"):
        base.remove(k)
    for k in ("opacity",):
        field = base.find("color", k)
        mods = field.get("modifiers") if field else None
        if mods:
            keep = [
                n
                for n in items(mods)
                if n and n.scalar("object", "functionOf") != '"FUNCTION_OF_RIBBON_FRACTION"'
            ]
            mods.children = []
            mods.set("num", str(len(keep)))
            for j, m in enumerate(keep):
                m.key = f"item[{j}]"
                mods.children.append(m)
    base.get("size").children = []
    row, why = particles._stage(catalog, base, name, folder, tables, scalars)
    if not row:
        return None
    row.ensure("orientation").set("type", '"POR_XYZ"')
    ages = np.linspace(0, 1, 33)
    factors = np.ones((len(ages), 3))
    if scale_op:
        growth = sampled.scalar(scale_op.get("x0"), ages)
        end = sampled.vector(scale_op, ("x1", "y1", "z1"), ages)
        for idx, k in enumerate(("x1", "y1", "z1")):
            if scale_op.get(k):
                factors[:, idx] = 1 + growth * (end[:, idx] - 1)
    slots = row.ensure("size").ensure("size")
    slots.children = []
    for axis in range(3):
        particle_stage._parameter(
            slots.ensure(f"size[{axis}]"), ages, factors[:, axis] * (-1 if axis == 2 else 1), tables, folder
        )
    normal = np.clip((v[-1] * 127.5 + 127.5).round(), 0, 255).astype("uint8").tobytes() + b"\xff"
    tangent3 = (p[-1] - p[0]) / np.linalg.norm(p[-1] - p[0])
    tan = np.clip((tangent3 * 127.5 + 127.5).round(), 0, 255).astype("uint8").tobytes() + b"\xff"
    tiling = [float(stage.scalar("texture", k, "scale", "baseValue", default="1")) for k in "uv"]
    rows = []
    models = []
    max_quads = pmodel.STOCK_MAX_PARTICLE_VERTICES // 4
    for start in range(0, len(s) - 1, max_quads):
        blob = bytearray()
        for j in range(start, min(start + max_quads, len(s) - 1)):
            for n, side_id in ((j, 0), (j, 1), (j + 1, 0), (j + 1, 1)):
                color = bytes([255, 255, 255, int(round(255 * np.clip(alphas[n], 0, 1)))])
                uv = (float(s[n]) * tiling[0], side_id * tiling[1])
                blob.extend(
                    struct.pack(">3f", *edges[n, side_id])
                    + bytes(8)
                    + normal
                    + tan
                    + color
                    + struct.pack(">2f", *uv)
                    + bytes(8)
                )
        cooked, meta = pmodel.particle_model(pmodel.PMODEL_MAGIC + struct.pack(">I", len(blob) // 48) + blob)
        ref = "meshes/presentation/strip_" + sha256(cooked).hexdigest()[:16]
        f = folder / (ref + ".pmodel")
        f.parent.mkdir(parents=True, exist_ok=True)
        if not f.exists():
            f.write_bytes(cooked)
        st = row.copy()
        st.set("stageName", quote(f"{name}_strip_{len(models)}"))
        st.ensure("systemProperties").set("staticData", quote(ref + ".lwo"))
        # Bounds include both edges at the source's largest size over life.
        vv = edges.reshape(-1, 3) * UNITS_PER_METRE
        bounds = np.concatenate([vv * factors.min(0), vv * factors.max(0)])
        bound = st.ensure("bounds").ensure("b")
        for j, coords in enumerate((bounds.min(0), bounds.max(0))):
            for ax, val in zip("xyz", coords):
                bound.ensure(f"b[{j}]").set(ax, f"{val:.9g}")
        rows.extend(particles._cycle_rows(st, props))
        models.append(dict(model=ref + ".pmodel", **meta))
    return rows, dict(
        stage=name,
        status="native-particle",
        source_curve=path,
        source_knots=knots,
        samples=len(s),
        models=models,
        target_stages=len(rows),
        target_stage_names=[unquote(r.scalar("stageName")) for r in rows],
        source_controls=why,
        source_modules=[n.key for n in stage.children],
        center_bounds_metres=[p.min(0).tolist(), p.max(0).tolist()],
        limits=limits
        + [
            "Static-strip UVs retain source repeats. Separate pan and flow, per-birth texture diversity and anisotropic post-transform order can differ."
        ],
    )
