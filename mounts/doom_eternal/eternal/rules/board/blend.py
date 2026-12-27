"""Blend passes on skinned models use the effect programs, outside the opaque page board."""

from __future__ import annotations

import re

from mounts.sdk.core.decl.decltext import unquote


def program(view):
    prog = unquote(view.scalar("edit", "Passes", "MATERIALPASS_BLEND", "prog") or "") if view else ""
    if (view and "MATERIAL_USES_REFRACTION" in (view.scalar("edit", "Flags") or "")
            and view.scalar("edit", "Parms", "glassalphamap", "filePath")
            and view.scalar("edit", "Parms", "glassalbedomap", "filePath")):
        return "glass_refraction"
    return prog if prog in ("emissive", "emissive_blade", "ghost") else None


def back_faces(mesh):
    """Make a single-sided stock pass draw both sides without changing the surface's event name."""
    from mounts.sdk.doom2016.model.bmodel import double_sided

    mesh["idx"] = double_sided(mesh["idx"])
    mesh["nf"] = len(mesh["idx"]) // 3


def glass(effects, name, edit):
    """Bake tinted albedo and the separate coverage map onto an alpha-blended surface."""
    import numpy as np
    from mounts.sdk.doom2016.effects import distortedclouds as dc
    from mounts.doom_eternal.eternal.read.images import inventory_top
    from mounts.doom_eternal.eternal.rules.effects import fximages
    from mounts.doom_eternal.eternal.rules.effects.effects import PREFIX, _vec

    parms = edit.get("Parms")

    def image(slot):
        path = unquote(parms.scalar(slot, "filePath"))
        row = effects.assets.image(path, slot)
        top = inventory_top(row, effects.assets.read) if row else None
        if top is None:
            raise ValueError(f"{name} needs {slot} at {path}")
        return top

    albedo = image("glassalbedomap")
    alpha = image("glassalphamap").resize(albedo.size)
    pixels = np.asarray(albedo, dtype=np.float32) / 255.
    tint = _vec(parms.get("glassalbedo"), (1., 1., 1., 1.))
    pixels[..., :3] *= tint[:3]
    pixels[..., 3] = dc.degamma_inverse(np.asarray(alpha)[..., 0] * (tint[3] / 255.))
    stem = name + "_glass"
    blob, rec = fximages.cook_rgba(pixels)
    effects.images[stem] = dict(rec, name=stem, eternal=name, blob=blob, kind="baked-glass")
    lines = dc.surface_lines(PREFIX + stem + ".tga", "_white", "_white", period=(1, 1),
                             matrix_speed=(0, 0), scroll_speed=0, color2=(1, 1, 1, 1), factor=0)
    notes = [f"glass albedo times {tint}, independent alpha map, no view-dependent refraction or highlights"]
    return effects._effect_model_material(name, lines, dc.PROGRAM, stem, "template/glass_refraction", notes)


def model_tint(src, entities, meshes):
    """Resolve a constant instance tint only for the entity that actually draws this mesh."""
    tints = set()
    for entity in entities:
        if not src.has("entitydef", entity):
            continue
        render = src.tree("entitydef", entity).find("edit", "renderModelInfo")
        model = unquote(render.scalar("model") or "") if render else ""
        if not model or not src.has("md6def", model):
            continue
        mesh = re.search(r'\bmesh\s+"([^"]+)"', src.text("md6def", model))
        if mesh and mesh[1].lower() in meshes:
            tints.add(tuple(float(render.scalar("color", k) or 1) for k in "rgb"))
    if len(tints) > 1:
        raise ValueError("a shared blended material needs distinct instance tints")
    return next(iter(tints), (1., 1., 1.))


def ghost_pixels(diffuse, bloom, low, high, tint, opacity):
    """Approximate the view-dependent ghost lobe with diffuse relief and the authored hot spots.

    The layer's sparse bloom mask adds highlights. Using it as body coverage would erase the silhouette.
    Return linear colour and coverage separately for premultiplication in the fragment program.
    """
    import numpy as np
    from PIL import Image

    h, w = diffuse.shape[:2]
    detail = diffuse[..., :3].max(axis=-1)
    spots = bloom[..., :3].max(axis=-1)
    if spots.shape != detail.shape:
        spots = np.asarray(Image.fromarray(spots.astype("f")).resize((w, h), Image.Resampling.BILINEAR))
    light = np.maximum(detail, spots)[..., None]
    colour = (1 - light) * np.asarray(low) + light * np.asarray(high)
    # The entity colour is the spirit's base light. The brighter regions expose the layer colour.
    rgb = (1 - light) * np.asarray(tint) * opacity + light * colour
    return np.concatenate((rgb, opacity + (1 - opacity) * spots[..., None]), axis=-1)


def ghost(effects, name, edit, tint):
    from mounts.sdk.doom2016.effects import distortedclouds as dc
    from mounts.doom_eternal.eternal.rules.effects import fximages
    from mounts.doom_eternal.eternal.rules.effects.effects import PREFIX, _vec

    parms = edit.get("Parms")
    layers = edit.find("RenderLayers", "item[0]", "parms")

    def image(key):
        path = unquote(layers.scalar(key, "filePath") or "")
        data = effects._decoded(path, prefer=f"mtlkind={key}")
        if data is None:
            raise ValueError(f"{name} needs {key} at {path}")
        return data

    def colour(key):
        return [dc.srgb_to_linear(v) for v in _vec(parms.get(key), (1., 1., 1., 1.))[:3]]

    scale = float(parms.scalar("surfaceemissivescale") or 1)
    opacity = float(parms.scalar("constantopacity") or 1)
    first, second = colour("surfaceemissivecolor"), colour("surfaceemissivecolor2")
    base = tint if int(parms.scalar("tintable") or 0) else first
    pixels = ghost_pixels(image("albedo"), image("bloommaskmap"), first, second, base, opacity)
    stem = name + "_ghost"
    blob, rec = fximages.cook_rgba(dc.degamma_inverse(pixels).astype("f"))
    effects.images[stem] = dict(rec, name=stem, eternal=name, blob=blob, kind="baked-emissive")
    lines = dc.surface_lines(PREFIX + stem + ".tga", "_white", "_white", period=(1, 1),
                             matrix_speed=(0, 0), scroll_speed=0, color2=(1, 1, 1, 1), factor=scale - 1)
    notes = [f"ghost body tint {base}, opacity {opacity:g}, emission {scale:g}",
             "diffuse relief replaces view-dependent rim shading and moving detail"]
    return effects._effect_model_material(name, lines, dc.PROGRAM, stem, "template/ghost", notes)
