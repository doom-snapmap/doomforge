"""Read Dark Ages actor FX conditions and cook their particle and light actions."""

from hashlib import sha256

import numpy as np

from mounts.sdk.core.decl.decltext import Node, quote, unquote
from mounts.doom_dark_ages.darkages import particles
from mounts.doom_dark_ages.darkages.extract import actor_inheritance
from mounts.doom_dark_ages.darkages.impact_fx import _stock_light_material
from mounts.doom_dark_ages.darkages.materials import _image
from mounts.doom_dark_ages.darkages.read.image import read_mips
from mounts.doom_dark_ages.darkages.read.presentation import actor_edit, edit, items
from mounts.sdk.doom2016.decls.tables import table_text
from mounts.sdk.doom2016.effects.materials import TAIL
from mounts.sdk.doom2016.image import bimage, fximages
from mounts.sdk.doom2016.units import metres_to_units


def actor_rows(catalog, actor_name):
    chain, *_ = actor_inheritance(catalog, actor_name)
    name = unquote(actor_edit(catalog, chain).scalar("fxDecl", default='""'))
    return name, items(edit(catalog, "fx", name).get("editEvents")) if name else ()


def conditions(row, field):
    return tuple(unquote(n.value) for n in items(row.get(field)))


def _atlas_map(catalog, folder, binding):
    if not binding or not binding.scalar("filePath"):
        raise ValueError("The source light material has no projection image")
    path = unquote(binding.scalar("filePath"))
    image = _image(catalog, path, binding.key, unquote(binding.scalar("options", "format", default='""')))
    stem = "presentation/lights/" + sha256(image.name.encode()).hexdigest()[:16]
    dest = folder / ("atlases/lights/" + stem + ".bimage")
    if not dest.exists():
        tex = bimage.Bimage(width=image.size[0], height=image.size[1], fmt_block=bytes((24, 0, 0, 0, 5, 0, 0, 0, 0, 0)))
        for mip in read_mips(catalog, catalog.find("image", image.name), max(image.size)):
            w, h = mip.size
            pixels = np.asarray(mip.convert("L"))
            pixels = np.pad(pixels, ((0, -h % 4), (0, -w % 4)), mode="edge")
            padded_h, padded_w = pixels.shape
            blocks = pixels.reshape(padded_h // 4, 4, padded_w // 4, 4).transpose(0, 2, 1, 3).reshape(-1, 16)
            tex.mips.append(bimage.BimageMip(len(tex.mips), 0, w, h, fximages.encode_bc4(blocks)))
            if max(w, h) <= 4:
                break
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(bimage.serialize(tex))
    return quote("images/" + stem + ".tga")


def _light_material(catalog, folder, name):
    try:
        if _stock_light_material(name):
            return name
    except KeyError:
        pass
    parms = edit(catalog, "material2", name).get("Parms")
    project = _atlas_map(catalog, folder, parms.get("lightproject"))
    far = parms.get("lightprojectfar")
    falloff = _atlas_map(catalog, folder, far) if far and far.scalar("filePath") else project
    lines = "{\nlightprojectmap\t" + project + "\nlightfalloffmap\t" + falloff + "\nlightsatlasmap\t_lightimageatlas\n" + TAIL + "}\n"
    stem = "materials/presentation/lights/" + sha256(lines.encode()).hexdigest()[:16]
    dest = folder / (stem + ".decl")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(lines, encoding="ascii")
    return stem


def convert(catalog, folder, source):
    name = unquote(source.scalar("name", default='""'))
    if source.scalar("enabled") == "false":
        return [], [{"stage": name, "status": "disabled"}]
    kind = unquote(source.scalar("type", default='""'))
    rows, audit = [], []
    if kind == "FX_LIGHT":
        row = Node("", children=[])
        row.set("type", quote(kind))
        row.set("name", quote(name))
        parms, lamp = source.get("lightParms"), row.ensure("lightParms")
        for axis in "xyz":
            lamp.ensure("radius").set(axis, str(metres_to_units(float(parms.scalar("radius", axis, default="0")))))
        profile = unquote(parms.scalar("lightMtr", default='"lights/defaultpointlight"'))
        lamp.set("lightMtr", quote(_light_material(catalog, folder, profile)))
        mapped = {"radius", "lightMtr", "intensity", "dynamicOnly", "specularScale", "maxVisibleRange", "fadeVisibilityOver"}
        for key in ("intensity", "dynamicOnly", "specularScale"):
            if node := parms.get(key):
                lamp.children.append(node.copy())
        for key in ("maxVisibleRange", "fadeVisibilityOver"):
            if node := parms.get(key):
                lamp.set(key, str(metres_to_units(float(node.value))))
        if ref := parms.scalar("intensityTable"):
            table = unquote(ref)
            asset = catalog.find("table", table) or catalog.group_assets("core", "table", {table}).get(table.casefold())
            if asset:
                text = table_text(catalog.body(asset).decode("utf-8-sig"))
                path = "decls/table/presentation/" + sha256(text.encode()).hexdigest()[:16]
                dest = folder / (path + ".decl")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(text, encoding="ascii")
                lamp.set("intensityTable", quote(path))
                mapped.add("intensityTable")
        audit.append({"stage": name, "status": "native-light", "projection": profile,
                      "source_only_light_fields": [x.key for x in parms.children if x.key not in mapped]})
        rows.append(row)
    elif kind == "FX_PARTICLE":
        particle = unquote(source.scalar("particleParms", "declPrt"))
        audit = particles._particle(catalog, folder, particle, False, float(source.scalar("size", default="1")), rows)
    else:
        return [], [{"stage": name, "status": "source-only", "reason": "unsupported legacy actor FX type " + kind}]
    for row in rows:
        for key in ("tagNames", "startCondition", "stopCondition", "originType", "rotationType", "restart",
                    "looping", "forceLoopRestart", "multiTagUseType"):
            if node := source.get(key):
                row.remove(key)
                row.children.append(node.copy())
        for key in ("duration", "fadeInTime", "fadeOutTime"):
            if node := source.get(key):
                seconds = float(node.value) / 1000.
                if key == "duration" and row.scalar(key):
                    seconds = min(seconds, float(row.scalar(key)))
                row.set(key, f"{seconds:.9g}")
        for key, axis in (("delayMin", "x"), ("delayMax", "y")):
            if node := source.get(key):
                delay = float(row.scalar("delay", axis, default="0")) + float(node.value) / 1000.
                row.ensure("delay").set(axis, f"{delay:.9g}")
        if color := source.get("color"):
            for axis in "xyzw":
                gain = float(color.scalar(axis, default="1"))
                row.ensure("color").set(axis, str(gain * float(row.scalar("color", axis, default="1"))))
        transform = {"offset": [float(source.scalar("offset", a, default="0")) for a in "xyz"],
                     "rotation": [float(source.scalar("rotOffsetAngles", a, default="0")) for a in ("pitch","yaw","roll")]}
        if reason := particles._projectile_transform(row, transform):
            raise ValueError(f"Cannot convert {name} transform: {reason}")
    return rows, audit
