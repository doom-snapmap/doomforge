"""Retail HUD material passes in draw order, including UV and mask dependencies.

The theme supplies GUI colours and animation time. Do not bake an animated
stage into its neighbours or apply a window's alpha to the image on disk.
"""

from __future__ import annotations

import re

import numpy as np

from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.weapon.hud import icon_material_decl
from . import material


def _stage(body):
    stage = {"transforms": []}
    for line in body.splitlines():
        if not line.strip():
            continue
        key, *args = line.split(None, 1)
        if key in ("colored", "clamp", "maskcolor"):
            stage[key] = True
        elif key in ("scroll", "scale", "centerscale", "translate", "rotate"):
            stage["transforms"].append([key, *(v.strip() for v in args[0].split(","))])
        elif key in ("map", "blend", "red", "green", "blue", "alpha", "rgb"):
            stage[key] = args[0].strip()
        else:
            raise ValueError(f"Unknown Doom 3 HUD stage directive {line.strip()}")
    if "map" not in stage:
        raise ValueError(f"Missing HUD stage map in {body!r}")
    stage.setdefault("blend", "replace")
    return stage


def _stages(name, catalog):
    if name not in catalog:
        # Implicit GUI materials draw the named TGA modulated by the window.
        return [dict(map=name + ".tga", blend="blend", colored=True, transforms=[])]
    stages = [_stage(s) for s in re.findall(r"\{([^{}]*)\}", catalog[name])]
    if not stages:
        raise ValueError(f"No image stages in Doom 3 HUD material {name}")
    mask = None
    for index, stage in enumerate(stages, 1):
        blend = stage["blend"].replace(" ", "")
        if stage.get("maskcolor"):
            mask = index
        elif blend.startswith("gl_dst_alpha,"):
            if mask is None:
                raise ValueError(f"Missing destination alpha mask for {name}")
            stage["mask_stage"] = mask
        if blend in ("add", "gl_one,gl_one", "gl_dst_alpha,gl_one"):
            stage["additive"] = True
        elif blend not in ("blend", "replace", "gl_dst_color,gl_zero", "diffusemap"):
            raise ValueError(f"Unknown Doom 3 HUD blend {blend} in {name}")
    return stages


def _pixels(mount, program, additive):
    alpha = re.fullmatch(r"makealpha\(\s*([^) ]+)\s*\)", program)
    path = alpha[1] if alpha else program
    pixels = np.array(material._tga(mount, path))
    if alpha:
        # neo/renderer/Image_program.cpp averages unsigned bytes with integer division.
        pixels[..., 3] = pixels[..., :3].sum(axis=2, dtype=np.uint16) // 3
        pixels[..., :3] = 255
    elif additive:
        # guiBlend premultiplies even in additive mode. Factor RGB into a
        # straight colour and coverage so black is transparent and multiplying
        # back by coverage recovers every original channel to the nearest byte.
        rgb = pixels[..., :3].astype(np.uint16)
        peak = rgb.max(axis=2)
        pixels[..., 3] = peak
        pixels[..., :3] = np.rint(rgb * 255 / np.maximum(peak[..., None], 1))
    return pixels


def _write_image(mount, folder, stem, program, additive, clamp):
    pixels = _pixels(mount, program, additive)
    h, w = pixels.shape[:2]
    bi = bimage.cook(pixels, w, h, fmt=bimage.FMT_RGBA8, repeat=int(clamp), min_dim=max(w, h))
    # Only images/ is routed to generated/image by the mod folder writer.
    path = "images/hud/d3_visor/textures/" + stem
    material._write(folder, path + ".bimage", bimage.serialize(bi))
    decl = icon_material_decl(path + ".tga")
    if additive:
        # Stock renderprog guiblend + global.inc PREMULTIPLY_ALPHA_DYNAMIC mode 1.
        decl = decl.removesuffix("}\n") + "alphablendingmode\t1.000000\n}\n"
    ref = "hud/d3_visor/" + stem
    material._write(folder, "materials/" + ref + ".decl", decl)
    return dict(material=ref, width=w, height=h)


def write_materials(mount, catalog, names, folder):
    """Write one stock guiblend decl per distinct texture/sampler/blend variant."""
    result, written = {}, {}
    for name in sorted(names):
        result[name] = stages = _stages(name, catalog)
        for stage in stages:
            program = stage["map"]
            additive, clamp = stage.get("additive", False), stage.get("clamp", False)
            stem = re.sub("[^a-z0-9_]+", "_", program.removeprefix("guis/assets/").removesuffix(".tga"))
            stem = stem.strip("_") + ("_add" if additive else "") + ("_clamp" if clamp else "")
            variant = program, additive, clamp
            if stem not in written:
                written[stem] = variant, _write_image(mount, folder, stem, *variant)
            previous, image = written[stem]
            if previous != variant:
                raise ValueError(f"Conflicting HUD texture name {stem}")
            stage.update(image)
    return result
