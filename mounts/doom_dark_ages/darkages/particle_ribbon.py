"""Translate the source GPU trail into a native tag-following ribbon and its age material."""

from mounts.sdk.core.decl.decltext import Node, unquote
from mounts.doom_dark_ages.darkages.particle_stage import modifiers, rgba, soft_distance
from mounts.doom_dark_ages.darkages.read.presentation import items, value
from mounts.sdk.doom2016.units import metres_to_units


def _endpoints(stage, path, limits, scalars):
    row = stage.find(*path)
    base = float(row.scalar("baseValue", default="1")) if row else 1.
    start = end = base
    for kind, mod in modifiers(row):
        if kind == "idParticleScalarModifierLinearRamp":
            start *= float(mod.scalar("initialValue", default="0")) if mod else 0.
            end *= float(mod.scalar("finalValue", default="1")) if mod else 1.
        elif kind == "idParticleScalarModifierExternal" and mod and not mod.get("scalarType"):
            gain = scalars.get(unquote(mod.scalar("scalarName")), float(mod.scalar("scalarDefault", default="1")))
            start *= gain
            end *= gain
        else:
            limits[".".join(path) + "." + kind] = value(mod) if mod else {}
    return start, end


def convert(stage, image, scale, distortion, scalars, *, linked=False, tint=(1., 1., 1., 1.)):
    limits = {}
    props, rb = stage.get("systemProperties"), stage.get("ribbon")
    material = ["type\tribbon", f"transmap\t{image}"]
    if not distortion and (distance := soft_distance(stage)):
        material.append(f"softdistance\t{distance:.9g}")
    base = rgba(stage.find("color", "color", "initialColor"))
    start = end = base
    gradient = items(stage.find("color", "color", "colorGradient", "points"))
    if gradient:
        start = base * rgba(gradient[0].get("color"))
        end = base * rgba(gradient[-1].get("color"))
        times = [float(point.scalar("t", default="0")) for point in gradient]
        if len(times) != 2 or times != [0., 1.]:
            limits["color.gradient_knots"] = times
    gains = _endpoints(stage, ("color", "overbright"), limits, scalars)
    peak = max(1., *(g * max(col[:3]) for g, col in zip(gains, (start, end))))
    def vec(xs):
        return "{ " + ", ".join(f"{v:.8g}" for v in xs) + " }"
    opacity = stage.find("color", "opacity")
    fades = (0., 0.)
    opacity_endpoints = [1., 1.]
    for kind, mod in modifiers(opacity):
        if kind == "idParticleScalarModifierFadeInOut":
            fades = tuple(float(mod.scalar(k, default="0")) for k in ("fadeIn", "fadeOut"))
        elif kind == "idParticleScalarModifierLinearRamp" and mod and not mod.get("functionOf"):
            for i, (field, default) in enumerate((("initialValue", "0"), ("finalValue", "1"))):
                opacity_endpoints[i] *= float(mod.scalar(field, default=default))
            if mod.get("easing"):
                limits["color.opacity.easing"] = value(mod.get("easing"))
        else:
            limits["color.opacity." + kind] = value(mod) if mod else {}
    for key, g, col, a in zip(("colour", "deathcolour"), gains, (start, end), opacity_endpoints):
        material.append(key + "\t" + vec((*[min(1., max(0., x*g/peak)) for x in col[:3]], min(1., max(0., col[3]*a)))))
    alpha = float(opacity.scalar("baseValue", default="1")) if opacity else 1.
    brightness = peak * (float(stage.scalar("emissive", "scale", "baseValue", default="1")) if linked else 1.)
    tiling = []
    for axis in ("u", "v"):
        scale_field = stage.find("texture", axis, "scale")
        tiling.append(float(scale_field.scalar("baseValue", default="1")) if scale_field else 1.)
        if scale_field and scale_field.get("modifiers"):
            limits[f"texture.{axis}.scale.modifiers"] = value(scale_field.get("modifiers"))
    # 2016's FX_RIBBON supplies white at node birth. The material carries this source instance's tint.
    instance = vec((brightness*tint[0], brightness*tint[1], brightness*tint[2], alpha*tint[3]))
    material.extend(("lifefade\t" + vec(fades), "color2\t" + instance,
                     "factor\t1", "tiling\t" + vec((*tiling, 0, 0))))

    decl = Node("", children=[])
    out = decl.ensure("edit")
    lifetime = float(props.scalar("lifeTime", "baseValue", default="1"))
    out.set("duration", str(round(lifetime * 1000)))
    widths = _endpoints(stage, ("size", "size"), limits, scalars)
    for key, size in zip(("startWidth", "endWidth"), widths):
        out.set(key, f"{metres_to_units(size)*scale:.8g}")
    for k in "xyzw":
        out.ensure("color").set(k, "1")
    out.set("fadeInFraction", "0")
    out.set("fadeOutFraction", "1")
    if distortion:
        # This stock program takes XY displacement and alpha directly from the distortion map.
        material = ["stageprogram\tribbontracerouterradius_distort", f"transmap\t{image}", "tracersizestart\t0",
                    "tracersizeend\t0", "tiling2\t{ 1, 1, 0, 0 }", "distortionscale\t2",
                    "color2\t" + vec((1., 1., 1., alpha*tint[3]))]
        if tiling != [1., 1.]:
            limits["texture.scale"] = tiling
        for key, strength in zip(("fadeInFraction", "fadeOutFraction"), fades):
            out.set(key, f"{strength:.8g}")
        limits["distortion"] = "host depth, fog and distance falloff"
    if z := stage.scalar("gravity", "gravity"):
        out.ensure("gravity").set("z", f"{metres_to_units(float(z)):.8g}")
    # Source textureRepeat selects the sampler. The 2016 flag tiles by world distance.
    out.set("textureRepeat", "false")
    mapping = stage.find("texture", "ribbon")
    if mapping:
        limits["texture.ribbon"] = value(mapping)
    # 2016 samples the owner's tag on each update and builds a two-sided strip.
    for key in ("numKnots", "revealMode", "maxRevealDuration", "numPolygonSides",
                "orientationType", "subDivisions", "catmullRomSmoothing"):
        if field := rb.get(key):
            limits["ribbon." + key] = value(field)
    if rotation := stage.get("rotation"):
        limits["rotation"] = value(rotation)
    if gain := props.get("emissive"):
        limits["systemProperties.emissive"] = value(gain)
    return decl, "{\n" + "\n".join(material) + "\n}\n", limits
