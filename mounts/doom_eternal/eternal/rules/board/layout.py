"""Read a board's materials from the meshes and their inherited Eternal material declarations."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from mounts.sdk.doom2016.vt import program
from mounts.doom_eternal.eternal.rules.board import hair, multilayer as ML, slots


def mesh_materials(recipe, assets):
    meshes = {mesh.lower() for mesh in recipe.get("meshes", ())}
    return {name for asset in assets if asset["name"].lower() in meshes
            for name in asset.get("mesh", {}).get("materials", ())}


def read(recipe, repo: Path, materials, decls=None, images=None):
    spec = recipe["vt"]
    if "layout" in spec:
        return json.loads((repo / spec["layout"]).read_text(encoding="utf-8"))

    decls = decls or ML.Decls.eternal()
    images = images or ML.Images()
    choices = spec.get("materials", {})
    materials = ((set(materials) | set(choices)) - set(recipe.get("mesh_material_keep", ()))
                 - set(spec.get("standalone_materials", ())))
    rows, resources, owners = [], {}, {}
    for name in sorted(materials, key=lambda n: (choices.get(n, {}).get("kind", "body") != "body", n)):
        choice = choices.get(name, {})
        source_name = choice.get("source") or name
        material = ML.Material(decls, source_name)
        passes = material.edit.get("Passes", {})
        if hair.is_hair({k: v.get("prog") for k, v in passes.items() if isinstance(v, dict)}):
            continue
        kind = choice.get("kind") or slots.material_kind(material, default="body")
        row = {"name": name, "material": name, "kind": kind}
        if source_name != name:
            row["source_material"] = source_name
        if "surfacetype" in choice:
            row["surfacetype"] = choice["surfacetype"]
        elif kind in ("gun", "pickup", "arcade_pickup"):
            row["surfacetype"] = slots.surface_type(material, default="surftype_metal")
        paths = {slot: slots.slot_source(material, slot) for slot in slots.SLOT_PARMS}
        paths["sssmask"] = (material.images().get("sssmask"), None)
        paths["woundcapblood"] = material.parm_image("woundcapblood")
        sizes = {}
        for slot, (path, fmt) in paths.items():
            if not path:
                continue
            normal = paths["normal"][0] if slot == "smoothness" else None
            resource = ML._resource(images, path, slot, normal=normal, fmt=fmt)
            if not resource:
                continue
            size = (1, 1) if resource.startswith("builtin:") else images.size(resource)
            sizes[slot] = size
            stem = hashlib.sha256(resource.encode("utf-8")).hexdigest()
            resources[stem] = resource
            png = stem + ".png"
            if slot == "bloommaskmap":
                row["emissive"] = [[png, "srgb" if "srgb" in resource else "linear"]]
                row["emissive_colour"] = ML.linear_to_srgb(material.vec("surfaceemissivecolor")[:3]).tolist()
                row["bloomscale"] = material.scalar("surfaceemissivescale")
            else:
                row[{"sssmask": "sss", "woundcapblood": "blood"}.get(slot, slot)] = png
        size = tuple(min(program.SQUARE, max((s[i] for s in sizes.values()), default=1)) for i in (0, 1))
        # A dense, high-frequency map can outrun the stock page profile
        # even at fine QP. Give just that material more samples. Retain the
        # source images and validate every page against the enlarged board.
        density = choice.get("texel_density", 1)
        if type(density) is not int or density < 1 or max(size) * density > program.SQUARE:
            raise ValueError(f"{name}: invalid texel density {density} for {size}")
        size = tuple(side * density for side in size)
        pages = {k: v for k, v in row.items() if k not in {"name", "material", "kind", "surfacetype", "source_material"}}
        key = json.dumps([size, pages], sort_keys=True)
        if key in owners:
            row["pages_of"] = owners[key]
        else:
            owners[key] = name
            row["rect"] = [0, 0, *size]
            row["place"] = True
        rows.append(row)
    layout = {"family": f"mods/{recipe['demon']}/{recipe['slots']['vt_family']}", "square": 1,
              "quality": spec.get("quality", 30), "materials": rows, "sources": [{"images": resources}]}
    program.pack(layout)
    return layout
