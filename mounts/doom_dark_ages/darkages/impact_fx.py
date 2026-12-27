"""Cook a one-shot world FX instance and its source decal atlas images."""

from hashlib import sha256
from functools import lru_cache
import math
from pathlib import PurePosixPath
import re

from mounts.sdk.core.decl.decltext import Node, quote, unquote, write
from mounts.doom_dark_ages.darkages import particles
from mounts.doom_dark_ages.darkages.materials import _image
from mounts.doom_dark_ages.darkages.read.image import raw_mips
from mounts.doom_dark_ages.darkages.read.presentation import edit, items
from mounts.sdk.doom2016.effects.materials import TAIL
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.modfolder.stock2016 import StockIndex
from mounts.sdk.doom2016.snapmap.stock import StockText
from mounts.sdk.doom2016.units import metres_to_units
from mounts.sdk.local_paths import resolve_local_path


def _decal_material(catalog, folder, name):
    parms = edit(catalog, "material2", name).get("Parms")
    lines, images = [], {}
    for slot, host in (("decalalbedo", "decaldiffusemap"), ("decalnormal", "decalbumpmap"),
                       ("decalspecular", "decalspecularmap")):
        path = unquote(parms.scalar(slot, "filePath", default='""'))
        if not path:
            continue
        src = _image(catalog, path, slot, unquote(parms.scalar(slot, "options", "format", default='""')))
        if src.fmt not in (23, 35):
            raise ValueError(f"Expected BC7 decal atlas image for {name}: {src.name}")
        stem = str(PurePosixPath(path).with_suffix("")) + "_" + sha256(src.name.encode()).hexdigest()[:8]
        ref = "atlases/decals/presentation/" + stem
        dest = folder / (ref + ".bimage")
        if not dest.exists():
            tex = bimage.Bimage(fmt_block=bytes((23, 0, 0, 0, 5, 0, 0, 0, 0, 0)))
            for _, (w, h), blocks in raw_mips(catalog, catalog.find("image", src.name), max(src.size)):
                if min(w, h) < 4 and tex.mips:
                    break
                # A constant 1x1 source still occupies one complete BC7 block.
                tex.mips.append(bimage.BimageMip(len(tex.mips), 0, max(w, 4), max(h, 4), blocks))
            tex.width, tex.height = tex.mips[0].width, tex.mips[0].height
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(bimage.serialize(tex))
        lines.append(f'{host}\t"images/presentation/{stem}.tga"')
        images[slot] = {"source": src.name, "atlas": ref, "size": src.size}
    if not images:
        raise ValueError(f"Decal material {name} has no atlas images")
    for key in ("decalsthresholdblend", "decalssmoothnessopacity", "decalsnormalsopacity", "decalsalbedoopacity"):
        if (v := parms.get(key)) is not None:
            lines.append(f"{key}\t{v.scalar('x') if v.is_block else v.value}")
    target = "materials/presentation/" + name
    particles._store(folder, target + ".decl", "{\n" + "\n".join(lines) + "\n" + TAIL + "}\n")
    return target, images


def _decal(catalog, folder, info):
    source = info["material"]
    ref, images = _decal_material(catalog, folder, source)
    sx, sy = info["size"]
    if sx != sy:
        raise ValueError(f"Native FX decals need a square size: {source} has {sx} x {sy}")
    row = Node("", children=[])
    row.set("name", quote(source))
    row.set("type", '"FX_DECAL"')
    row.set("originType", '"FX_ORG_START_POS"')
    row.set("rotationType", '"FX_ROT_EXPLICIT_ANGLES"')
    x, y, z = info["normal"]
    if not math.isclose(x*x + y*y + z*z, 1., abs_tol=.001):
        raise ValueError(f"Invalid decal normal on {source}: {info['normal']}")
    if (x, y, z) != (0., 0., 1.):
        angles = row.ensure("explicitAngles")
        angles.set("pitch", f"{math.degrees(math.atan2(math.hypot(x,y),z)):.8g}")
        angles.set("yaw", f"{math.degrees(math.atan2(y,x)):.8g}")
    row.set("size", f"{metres_to_units(sx):.8g}")
    for src, key in (("lifetime_ms", "duration"), ("fade_in_ms", "fadeInTime"), ("fade_out_ms", "fadeOutTime")):
        if src in info:
            row.set(key, f"{info[src] / 1000:.8g}")
    dp = row.ensure("decalParms")
    dp.set("decalMtr", quote(ref))
    dp.set("depth", f"{metres_to_units(info['clip_depth']):.8g}")
    if "emissive_ms" in info:
        dp.set("emissiveLifetime", str(info["emissive_ms"]))
    if tint := info.get("emissive"):
        for source_axis, target_axis, default in zip("rgba", "xyzw", (0, 0, 0, 1), strict=True):
            dp.ensure("emissiveTint").set(target_axis, str(tint.get(source_axis, default)))
    return row, {"material": ref, "images": images, "source": info}


@lru_cache(maxsize=32)
def _stock_light_material(name):
    stock = StockText(StockIndex(resolve_local_path("DOOM_INSTALL")))
    text = stock.text("material/" + name)
    return dict(re.findall(r'^(lightprojectmap|lightfalloffmap)\s+"([^"]+)"', text, re.M))


def _light(catalog, info):
    material = info["material"]
    src = edit(catalog, "material2", material)
    profile = _stock_light_material(material)
    if not profile:
        raise ValueError(f"Target light material {material} has no projection or falloff maps")
    row = Node("", children=[])
    row.set("type", '"FX_LIGHT"')
    row.set("name", quote(material))
    row.set("originType", '"FX_ORG_START_POS"')
    row.set("duration", str(info["duration"]))
    row.set("fadeOutTime", str(info["fade_out"]))
    for axis, v in zip("xyzw", info["color"], strict=True):
        row.ensure("color").set(axis, f"{v:.9g}")
    lamp = row.ensure("lightParms")
    lamp.set("lightMtr", quote(material))
    lamp.set("intensity", str(info["intensity"]))
    for axis, rad, off in zip("xyz", info["radius"], info["offset"], strict=True):
        lamp.ensure("radius").set(axis, f"{metres_to_units(rad):.9g}")
        row.ensure("offset").set(axis, f"{metres_to_units(off):.9g}")
    projection = {k: unquote(src.scalar("Parms", k, "filePath", default='""'))
                  for k in ("lightproject", "lightprojectfar")}
    return row, {"source": info, "source_projection": projection, "target_profile": profile,
                 "falloff": "2016 material falloff texture"}


def write_world_effect(catalog, folder, action):
    rows, stages, lifetime = [], [], 0.
    receipt = {}
    if name := action.get("particle"):
        scale = action.get("scale", [1., 1., 1.])
        if len(set(scale)) != 1:
            raise ValueError(f"Native world particle {name} needs a uniform scale: {scale}")
        source = edit(catalog, "particle", name)
        if any(action.get("velocity", ())):
            inheriting = []
            for index, stage in enumerate(items(source.get("stages"))):
                factor = stage.find("velocity", "inheritVelFactor")
                if factor and (float(factor.scalar("baseValue", default="0")) or factor.get("modifiers")):
                    inheriting.append(index)
            receipt["emitter_velocity"] = {"source_mps": action["velocity"],
                                           "unconverted_inheriting_stage_indices": inheriting}
        duration = source.scalar("maxSystemDuration")
        if duration is None or int(duration) <= 0:
            raise ValueError(f"World particle {name} has no finite source duration")
        lifetime = int(duration) / 1000.
        stages = particles._particle(catalog, folder, name, False, scale[0], rows, scalars=action.get("scalars"),
                                    model_effects=True, instance_color=action.get("color"))
        for row in rows:
            for key, field in (("fade_in", "fadeInTime"), ("fade_out", "fadeOutTime")):
                if action.get(key):
                    row.set(field, str(action[key]))
        receipt["particle"] = name
    if decal := action.get("decal"):
        row, receipt["decal"] = _decal(catalog, folder, decal)
        rows.append(row)
        lifetime = max(lifetime, decal["lifetime_ms"] / 1000.)
    if light := action.get("light"):
        row, receipt["light"] = _light(catalog, light)
        rows.append(row)
        lifetime = max(lifetime, light["duration"])
    if not rows:
        raise ValueError(f"World effect has no drawable action: {action}")
    stem, fx, entity = write_emitter(folder, rows, "world")
    return stem, {**receipt, "effect": fx, "emitter": entity, "stages": stages, "lifetime": lifetime}


def write_emitter(folder, rows, label):
    from mounts.doom_dark_ages.darkages import particles
    decl = Node("", children=[])
    events = decl.ensure("edit").ensure("editEvents")
    events.set("num", str(len(rows)))
    for i, row in enumerate(rows):
        for key in ("startCondition", "stopCondition"):
            row.remove(key)
            cond = row.ensure(key)
            cond.set("num", "1")
            cond.set("item[0]", '"FX_NONE"')
        row.key = f"item[{i}]"
        events.children.append(row)
    data = write(decl)
    stem = f"presentation/{label}_" + sha256(data.encode()).hexdigest()[:16]
    fx, entity = "effects/" + stem, "entities/" + stem
    particles._store(folder, fx + ".decl", data)
    emitter = Node("", children=[])
    emitter.set("inherit", '"func/fx"')
    emitter.ensure("edit").set("fxEffect", quote(fx))
    particles._store(folder, entity + ".decl", write(emitter))
    return stem, fx, entity
