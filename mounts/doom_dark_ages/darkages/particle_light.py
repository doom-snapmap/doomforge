"""Translate particle lights into native FX lights and intensity tables."""

from hashlib import sha256
import json

from mounts.sdk.core.decl.decltext import parse, unquote, write
from mounts.doom_dark_ages.darkages.particle_stage import modifiers
from mounts.doom_dark_ages.darkages import point_falloff
from mounts.doom_dark_ages.darkages.read.presentation import items, value
from mounts.sdk.doom2016.decls.tables import table_text
from mounts.sdk.doom2016.units import metres_to_units


def _intensity(catalog, source, folder, target, limits):
    gain = float(source.scalar("baseValue", default="1")) if source else 1.
    target.set("intensity", f"{gain:.9g}")
    mods = list(modifiers(source))
    if not mods:
        return
    if len(mods) != 1:
        limits["light.intensity"] = value(source)
        return
    kind, args = mods[0]
    if args and args.get("functionOf"):
        limits["light.intensity"] = value(source)
        return
    if kind == "idParticleScalarModifierLinearRamp":
        start = float(args.scalar("initialValue", default="0")) if args else 0.
        end = float(args.scalar("finalValue", default="1")) if args else 1.
        text = f"{{ clamp min 0 max 1 left 0 right 1 {{ 0:{start*gain:.9g}, 1:{end*gain:.9g} }} }}\n"
    elif kind == "idParticleScalarModifierCurve" and args:
        name = unquote(args.scalar("curve", default='""'))
        asset = catalog.find("table", name) or catalog.group_assets("core", "table", {name}).get(name.casefold())
        if not asset or set(n.key for n in args.children) != {"curve"}:
            limits["light.intensity"] = value(source)
            return
        curve = parse(catalog.body(asset).decode())
        table = curve.find("edit", "table")
        for field, default in (("_min", "0"), ("_max", "1")):
            table.set(field, f"{gain * float(table.scalar(field, default=default)):.9g}")
        text = table_text(write(curve))
    else:
        limits["light.intensity"] = value(source)
        return
    ref = "decls/table/presentation/" + sha256(text.encode()).hexdigest()[:16]
    dest = folder / (ref + ".decl")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="ascii")
    target.set("intensityTable", json.dumps(ref))


def configure(catalog, stage, scale, folder, row, *, evidence=None):
    lamp = row.ensure("lightParms")
    radius = float(stage.scalar("size", "size", "baseValue", default=".02")) * scale
    material, profile = point_falloff.write(folder, radius)
    lamp.set("lightMtr", json.dumps(material))
    if evidence is not None:
        evidence["point_falloff"] = {"material": material, **profile}
    for axis in "xyz":
        lamp.ensure("radius").set(axis, f"{metres_to_units(radius):.8g}")
    limits = {}
    _intensity(catalog, stage.find("light", "intensity"), folder, lamp, limits)
    if initial := stage.find("color", "color", "initialColor"):
        for axis, channel in zip("xyz", "rgb", strict=True):
            row.ensure("color").set(axis, initial.scalar(channel, default="1"))
    if stage.scalar("systemProperties", "immortal") != "true":
        row.set("duration", stage.scalar("systemProperties", "lifeTime", "baseValue", default="1"))

    offsets = [off for off in items(stage.find("offsets", "offsets")) if off is not None]
    if offsets:
        frames = {unquote(off.scalar("alignTo", default='"POFFSET_ALIGN_TO_EMITTER"')) for off in offsets}
        if (len(frames) == 1 and frames <= {"POFFSET_ALIGN_TO_EMITTER", "POFFSET_ALIGN_TO_WORLD"}
                and all(not off.find(axis, "modifiers") for axis in "xyz" for off in offsets)):
            # An explicit identity basis keeps a world offset fixed as the tagged point moves.
            if "POFFSET_ALIGN_TO_WORLD" in frames:
                row.set("rotationType", '"FX_ROT_EXPLICIT_ANGLES"')
            for axis in "xyz":
                amount = sum(float(off.scalar(axis, "baseValue", default="0")) for off in offsets)
                if amount:
                    row.ensure("offset").set(axis, f"{metres_to_units(amount)*scale:.9g}")
        else:
            limits["offsets"] = value(stage.get("offsets"))
    return limits
