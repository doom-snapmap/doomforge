"""Draw a shield's color table using separate models for the stock, instance-independent blend pass."""

import hashlib

import numpy as np
from PIL import Image

from mounts.sdk.core.decl.decltext import parse, unquote
from mounts.sdk.doom2016.effects import distortedclouds as dc
from . import fximages


def tint(definition, tier):
    table = definition.get("shieldColorTable")
    if tier == -1:
        tier = int(table.scalar("num")) - 1
    color = table.find(f"item[{tier}]", "color")
    if color is None:
        raise ValueError(f"missing shieldColorTable tier {tier}")
    return tuple(float(color.scalar(channel) or 1) for channel in "rgba")


def key(name, color):
    return hashlib.sha256(f"{name}/{color}".encode()).hexdigest()[:12]


def two_sided(effects, name):
    text = effects.assets.decl_text("material2", name)
    if not text or "MATERIAL_TWOSIDED" not in text:
        return False
    source = parse(text)
    return "MATERIAL_TWOSIDED" in unquote(source.scalar("edit", "Flags") or "").split()


def coverage(mask, damaged, health):
    """Shield fragment %842..889, sampled at time zero. Freeze the damage flicker on the red channel."""
    if health < .25:
        return damaged
    return damaged * (1 - health) + mask * health


def material(effects, name, color):
    from .effects import PREFIX, _vec

    template, parms, passes = effects._merged(name)
    prog = unquote(passes.scalar("MATERIALPASS_BLEND", "prog") or "") if passes else ""
    shield = prog == "emissive_shield"
    if not shield and (prog != "emissive" or "surfaceemissivetiledmask2" not in parms):
        return effects.fx_model_material(name)
    # Connectors are ordinary emissives with the same tile mix and no damage signal.
    if not shield:
        color = (1., 1., 1., 1.)
    out = name + "_" + key(name, color) if shield else name
    if out in effects.materials:
        return PREFIX + out

    def path(slot):
        return unquote(parms["surfaceemissive" + slot].scalar("filePath"))

    def decoded(slot):
        image = effects._decoded(path(slot))
        if image is None:
            raise ValueError(f"{name} needs {path(slot)}")
        return image

    def axes(slot):
        return tuple(effects._scalar(parms, "surfaceemissiveflowmap_" + slot + axis) for axis in "xy")

    # The constant second tile replaces the first tile's RGB by its own opaque
    # texel. The first tile is also the animated flow map. Preserve that lookup.
    if not all(effects._scalar(parms, "surfaceemissivetilingmask2_tiling" + a) > 0 for a in "xy"):
        if not shield:
            return effects.fx_model_material(name)
        raise ValueError(f"{name} has no active second shield tile")
    tile = decoded("tiledmask2")
    if not np.allclose(tile, tile[0, 0]) or tile[0, 0, 3] < .999:
        if not shield:
            return effects.fx_model_material(name)
        raise ValueError(f"{name} needs a varying second shield tile")
    rgb = _vec(parms.get("surfaceemissivecolor2"), (1., 1., 1., 1.))
    tint_rgb = tuple(float(tile[0, 0, i]) * dc.srgb_to_linear(rgb[i]) * color[i] for i in range(3))
    scale = effects._scalar(parms, "surfaceemissivescale", 1.)
    if not max(tint_rgb) > 0 or not scale > 0:
        raise ValueError(f"{name} has no shield emission")
    stem = name + "_coverage_" + key(name, color[3])
    if stem not in effects.images:
        mask = decoded("mask")[..., 3]
        alpha = mask
        rule = "authored opacity"
        if shield:
            damage = decoded("damagedmask")[..., 0]
            damage = np.asarray(Image.fromarray(damage).resize(mask.shape[::-1], Image.Resampling.BILINEAR))
            alpha = coverage(mask, damage, color[3])
            rule += f" mixed with {path('damagedmask')} at {color[3]:g}"
        if alpha.min() >= 1 or alpha.max() <= 0:
            raise ValueError(f"{name} has no usable shield opacity")
        pixels = np.ones((*mask.shape, 4), dtype=np.float32)
        pixels[..., 3] = dc.degamma_inverse(alpha)
        blob, record = fximages.cook_rgba(pixels)
        effects.images[stem] = dict(record, name=stem, eternal=path("mask"), blob=blob, kind="baked-emissive",
                                    rule=rule)
    flow = effects._image(path("flowmap"), "pass")
    if not flow:
        raise ValueError(f"{name} needs a flow image")
    lines = dc.surface_lines(PREFIX + stem + ".tga", "_white", PREFIX + flow + ".tga", period=(1, 1),
                             matrix_speed=(0, 0), scroll_speed=0, color2=(*tint_rgb, 1), factor=scale - 1,
                             flow_tiling=axes("tiling"), flow_speed=axes("speed"), flow_strength=axes("strength"))
    notes = [f"emission {scale:g}, second tile {path('tiledmask2')}, flow uses stock corner coordinates"]
    if shield:
        notes.append(f"shieldColorTable {color}, damage flicker held at its initial sample")
    return effects._effect_model_material(out, lines, dc.PROGRAM, stem, template, notes)
