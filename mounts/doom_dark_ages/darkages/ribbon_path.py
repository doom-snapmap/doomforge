"""Read particle curves supplied at runtime by an actor's source logic graph."""

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages.particle_curve import points as _radius_curve
from mounts.doom_dark_ages.darkages.particle_stage import modifiers, rgba
from mounts.doom_dark_ages.darkages.read.presentation import items
from mounts.sdk.doom2016.units import metres_to_units


def recipe(catalog, stage, bindings, scalars, scale):
    curves = items(stage.find("parmSplinePath", "curves"))
    if len(curves) != 1:
        return None
    source = curves[0]
    name = unquote(source.scalar("curve", "name", default='""'))
    deform = source.get("deform")
    if not bindings.get(name) or not deform or unquote(deform.scalar("type", default='""')) != "PCURVE_DEFORM_HELIX":
        return None
    radius = deform.get("radius")
    size = metres_to_units(float(radius.scalar("baseValue", default="1"))) * scale
    keys = [[0, 1], [1, 1]]
    for kind, obj in modifiers(radius):
        if kind == "idParticleScalarModifierCurve":
            keys = _radius_curve(catalog, unquote(obj.scalar("curve")))
        elif kind == "idParticleScalarModifierExternal":
            scalar = unquote(obj.scalar("scalarName"))
            if obj.get("scalarType"):
                return None
            size *= scalars.get(scalar, float(obj.scalar("scalarDefault", default="1")))
        else:
            return None
    return _path(stage, bindings[name], size, keys, float(deform.scalar("timeScale", "baseValue", default="1")),
                 float(deform.scalar("timeOffset", default="0")))


def emitter_target(stage):
    path = stage.get("parmCustomPath")
    if not path or unquote(path.scalar("type", default='""')) != "PPATH_TO_EMITTER_TARGET":
        return None
    if unquote(path.scalar("timing", "mode", default='""')) != "PTIME_FRAME_RIBBON_FRACTION":
        return None
    return dict(_path(stage, [], 0., [[0., 1.], [1., 1.]], 0., 0.), kind="emitter_target")


def _path(stage, tags, size, keys, turns, phase):
    rb = stage.get("ribbon")
    sys = stage.get("systemProperties")
    grad = items(stage.find("color", "color", "colorGradient", "points"))
    opacity = next((obj for kind, obj in modifiers(stage.find("color", "opacity"))
                    if kind == "idParticleScalarModifierFadeInOut"), None)
    widths = {unquote(obj.scalar("functionOf", default='""')): obj for kind, obj in modifiers(stage.find("size", "size"))
              if kind == "idParticleScalarModifierFadeInOut"}
    taper = widths.get("FUNCTION_OF_RIBBON_FRACTION")
    return dict(tags=tags, radius=size, radius_curve=keys, turns=turns,
                phase=phase, knots=int(rb.scalar("numKnots", default="0")),
                rate=float(rb.scalar("knotsPerSecond", default="0")), subdivisions=int(rb.scalar("subDivisions", default="1")),
                smooth=rb.scalar("catmullRomSmoothing") == "true", reveal=float(rb.scalar("maxRevealDuration", default="0")),
                life=float(sys.scalar("lifeTime", "baseValue", default="1")), one_shot=sys.scalar("cycles") == "1",
                colours=[[float(p.scalar("t", default="0")), rgba(p.get("color")).tolist()] for p in grad],
                taper=[float(taper.scalar(k, default="0")) for k in ("fadeIn", "fadeOut")] if taper else [0, 0],
                fade_in=float(opacity.scalar("fadeIn", default="0")) if opacity else 0,
                fade_power=3 if opacity and opacity.scalar("easingIn") == '"EASE_IN_CUBIC"' else 1)
