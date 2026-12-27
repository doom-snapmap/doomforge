"""Translate the separate eye and glass shader inputs of a skinned prop."""

from hashlib import sha256
from pathlib import PurePosixPath

import numpy as np
from PIL import Image, ImageStat

from mounts.sdk.core.decl.decltext import quote, unquote
from mounts.doom_dark_ages.darkages.read.image import image_info, read_mip
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.vt.material import vec4


def _asset(catalog, parms, key):
    source = unquote(parms.scalar(key, "filePath", default='""'))
    if not source:
        raise ValueError(f"Missing image path for {key}")
    fmt = unquote(parms.scalar(key, "options", "format", default='""')).casefold().removeprefix("fmt_").replace("_", "")
    paths = (source,) if PurePosixPath(source).suffix else (source, source + ".tga")
    for suffix in ([f"${fmt}$streamed", "$streamed"] if fmt else ["$streamed"]):
        for path in paths:
            asset = catalog.find("image", path + suffix)
            if asset is not None:
                return asset
    prefixes = tuple(path.casefold() + "$" for path in paths)
    matches = [a for (typ, n), a in catalog.assets.items() if typ == "image" and n.startswith(prefixes)]
    if fmt:
        matches = [a for a in matches if fmt in a.entry.name.casefold().split("$")[1:]] or matches
    if matches:
        return matches[0]
    raise ValueError(f"No mounted {fmt} image for {key} {source}")


def _image(catalog, parms, key):
    asset = _asset(catalog, parms, key)
    _, size, _ = image_info(catalog, asset)
    return read_mip(catalog, asset, max(size)), asset.entry.name


def _store_image(folder, image, names):
    key = sha256("\0".join(names).encode()).hexdigest()[:16]
    stem = "images/sync/" + key
    output = folder / (stem + ".bimage")
    if not output.is_file():
        output.parent.mkdir(parents=True, exist_ok=True)
        current = image.convert("RGBA")
        result = bimage.Bimage(width=current.width, height=current.height)
        while True:
            result.mips.append(bimage.BimageMip(len(result.mips), 0, *current.size, current.tobytes("bcn", 3)))
            if current.size == (1, 1):
                break
            current = current.resize(tuple(max(1, s // 2) for s in current.size), Image.Resampling.BOX)
        output.write_bytes(bimage.serialize(result))
    return stem + ".tga"


def _vector(node, key):
    return vec4([float(node.scalar(key, k, default="1")) for k in "xyzw"])


def _intersection(catalog, folder, parms, images):
    from mounts.sdk.doom2016.effects import distortedclouds as clouds
    from mounts.sdk.doom2016.units import metres_to_units

    def xy(key, default=0):
        return tuple(float(parms.scalar(key, axis, default=str(default))) for axis in "xy")

    def read(key):
        asset = _asset(catalog, parms, key)
        _, size, fmt = image_info(catalog, asset)
        images[key] = asset.entry.name
        return read_mip(catalog, asset, max(size)).convert("RGBA"), fmt

    def encoded_lut(srgb):
        values = np.arange(256) / 255
        if srgb:
            values = [clouds.srgb_to_linear(v) for v in values]
        return np.rint(clouds.degamma_inverse(values) * 255).astype(int).tolist()

    if (int(parms.scalar("alphablendingmode", default="0")) != 3
            or float(parms.scalar("fresnelfalloff", default="0")) or any(xy("surfaceemissiveflowmap_strength"))):
        raise ValueError("Emissive intersection requires premultiplied blending, neutral flow and no fresnel term")
    second, _ = read("surfaceemissivetiledmask2")
    if second.getchannel("A").getextrema()[1] or int(parms.scalar("usetiledmaskalpha2", default="0")):
        raise ValueError("Emissive intersection has an active second colour layer")
    tiling = xy("surfaceopacitymask_tiling", 1)
    if min(tiling) <= 0 or tiling != xy("surfaceemissivetilingmask_tiling", 1):
        raise ValueError("Emissive intersection requires matching opacity and colour tilings")
    drift = xy("surfaceopacitymask_speed")
    dx, dy = (a - b for a, b in zip(xy("surfaceemissivetilingmask_speed"), drift))
    if dx and dy:
        raise ValueError("Emissive intersection has differential motion on both UV axes")
    # The program's independent clock advances U. Store both images and their texture matrices
    # on swapped axes for a source V scroll, leaving the opacity mask in its authored position.
    transpose = bool(dy)
    order = (1, 0) if transpose else (0, 1)
    moving_key, still_key = "surfaceemissivetiledmask", "surfaceemissivemask"
    moving, fmt = read(moving_key)
    rgb_lut, alpha_lut = encoded_lut(fmt in (33, 34, 35)), encoded_lut(False)
    use_alpha = bool(int(parms.scalar("usetiledmaskalpha", default="0")))
    moving = moving.point(rgb_lut * 3 + (alpha_lut if use_alpha else [255] * 256))
    opacity, _ = read(still_key)
    still = Image.new("RGBA", opacity.size, "white")
    still.putalpha(opacity.getchannel("A").point(alpha_lut))
    if transpose:
        moving = moving.transpose(Image.Transpose.TRANSPOSE)
        still = still.transpose(Image.Transpose.TRANSPOSE)
    scroll_ref = _store_image(folder, moving, [images[moving_key], "intersection-colour", str(transpose), str(use_alpha)])
    still_ref = _store_image(folder, still, [images[still_key], "intersection-opacity", str(transpose)])
    neutral = _store_image(folder, Image.new("RGBA", (4, 4), (128, 128, 128, 255)), ["distortedclouds-neutral-flow"])
    gain = float(parms.scalar("surfaceemissivescale", default="0"))
    tint = tuple(clouds.srgb_to_linear(float(parms.scalar("surfaceemissivecolor", axis, default="1")))
                 * min(gain, 1.0) for axis in "xyz")
    lines = clouds.surface_lines(scroll_ref, still_ref, neutral, period=tuple(1 / tiling[i] for i in order),
                                 matrix_speed=tuple(drift[i] for i in order), scroll_speed=dy if transpose else dx,
                                 color2=(*tint, 1.0), factor=max(gain - 1, 0), transpose_uv=transpose,
                                 edge_falloff=metres_to_units(float(parms.scalar("edgefalloff", default="0"))))
    return dict(line.split("\t", 1) for line in lines)


def add_heat_mask(catalog, folder, material_ref, source, *, salt=None):
    """Add a masked skinned emissive pass, independently of the material's static bloom."""
    parms = source.get("Parms")
    name = unquote(parms.scalar("heatmask", "filePath", default='""')) if parms else ""
    if not name or name.rsplit("/",1)[-1] in ("black", "_black"):
        return None
    image, source_asset = _image(catalog, parms, "heatmask")
    raw = np.asarray(image.convert("RGB"))[...,0]
    # basicEmissive's texture lookup squares its sRGB approximation.
    encoded=np.rint(255*np.sqrt(raw/255.)).astype(np.uint8)
    texture=_store_image(folder,Image.fromarray(encoded).convert("RGBA"),[source_asset,"heat-linear"])
    if salt is None:
        _, salt, name = material_ref.split("/", 2)
    else:
        prefix = f"mods/{salt}/"
        if not material_ref.startswith(prefix):
            raise ValueError(f"Material {material_ref} is outside {prefix}")
        name = material_ref[len(prefix):]
    base = (folder / ("materials/"+name+".decl")).read_text(encoding="utf-8").rstrip()
    if not base.endswith("}") or "stageprogram\t" in base:
        raise ValueError(f"Cannot add the heat pass to {name}")
    stem = "sync/heat_" + sha256((name+"\0"+source_asset).encode()).hexdigest()[:16]
    path = folder / ("materials/"+stem+".decl")
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(base[:-1] + "stageprogram\tbasicemissivetwosidescroll\n"
                    + f"transmap\t{texture}\ncolor2\t{{ 0, 0, 0, 1 }}\nfactor\t1\nscrollspeed\t{{ 0, 0, 0, 0 }}\n}}\n",encoding="utf-8")
    return {"image":source_asset, "material":f"mods/{salt}/{stem}", "target_shader":"basicemissivetwosidescroll"}


def standalone(catalog, folder, name, source):
    """Return a private material reference and its observable source-to-target limits."""
    parms = source.get("Parms")
    shader = unquote(source.scalar("Passes", "MATERIALPASS_BLEND", "prog", default='""'))
    fields, images, limits = {}, {}, []

    def read(key):
        im, images[key] = _image(catalog, parms, key)
        return im

    def texture(key, *, alpha=None, normal=False, linear=False):
        im = read(key).convert("RGBA")
        names = [images[key]]
        if alpha:
            mask = read(alpha).convert("L")
            im.putalpha(mask.resize(im.size, Image.Resampling.BILINEAR))
            names.append(images[alpha])
        if normal:
            a = np.array(im)
            xy = a[..., :2].astype(np.float32) / 127.5 - 1
            a[..., 2] = np.rint((np.sqrt(np.maximum(0, 1-(xy*xy).sum(axis=-1)))+1)*127.5)
            im = Image.fromarray(a)
            names.append("normal-z")
        if linear:
            from mounts.doom_dark_ages.darkages.materials import _SRGB_BYTES
            im = Image.fromarray(_SRGB_BYTES[np.asarray(im.convert("L"))]).convert("RGBA")
            names.append("srgb")
        return _store_image(folder, im, names)

    if "MATERIAL_NON_RUNTIME_MARKUP_ONLY" in unquote(source.scalar("Flags", default='""')).split():
        shader = unquote(source.scalar("Passes", "MATERIALPASS_OPAQUE", "prog", default='""'))
        fields.update({"if": "editordraw", "stageprogram": "editordraw", "editorcolor": "1", "noshadows": "1"})
        flags = unquote(source.scalar("FlagsContents", default='""')).lower().split()
        known = {"contents_playerclip", "contents_monsterclip", "contents_moveableclip", "contents_shotclip", "contents_ikclip"}
        if set(flags) - known:
            raise ValueError(f"Unknown editor markup collision flags for {name}: {flags}")
        fields["editormap"] = quote("textures/common/clipping/clip_full.tga" if flags else "textures/common/nodraw.tga")
        expression = "contents_nonsolid"
        for i, flag in enumerate(flags, 1):
            fields[f"temp{i}"] = f"{expression} + {flag}"
            expression = f"temp{i}"
        fields["contentflags"] = expression
    elif shader in ("glass", "glassrefractiongun"):
        refract = float(parms.scalar("glassrefractionlength", default="0")) > 0 and parms.scalar("isrefractiveglass") != "0"
        fields.update(stageprogram="glassrefraction" if refract else "glass", surfacetype="surftype_glass",
                      tiling="1", glassalbedo=_vector(parms, "glassalbedo"),
                      sparediffusemap=texture("glassalbedomap", alpha="glassalphamap"),
                      sparebumpmap=texture("glassnormalmap", normal=True),
                      sparepowermap=texture("glasssmoothnessmap", linear=True))
        limits.append("Target glass.inc fixes dielectric specular at 0.08.")
        if refract:
            limits.append("Target glass.inc uses a fixed refraction distance.")
    elif shader == "emissive_edges_intersection":
        fields = _intersection(catalog, folder, parms, images)
    elif unquote(source.scalar("Passes", "MATERIALPASS_OPAQUE", "prog", default='""')) == "eye":
        shader = "eye"
        def average(key):
            return ImageStat.Stat(read(key).convert("L")).mean[0] / 255
        reflectance = average("eyespecularmap")
        fields.update(ambientprogram="eye", shadowprogram="shadowvmtrclipspheres",
                      sparediffusemap=texture("eyealbedomap", alpha="eyeheightmap"),
                      sparebumpmap=texture("eyenormalmap", normal=True),
                      eyeirisalbedo=_vector(parms, "eyeirisalbedo"),
                      eyeirisdepth=parms.scalar("eyerefractiondepthscale", default="0"),
                      eyeparms=vec4((float(parms.scalar("eyewetnesslayerreflectance", default="0")),
                                     average("eyeouterlayersmoothnessmap"), reflectance,
                                     average("eyeinnerlayersmoothnessmap"))))
        from mounts.doom_dark_ages.darkages.materials import SourceImage, _emission
        from mounts.doom_dark_ages.darkages.rgb_emission import write_image

        tint, gain = _emission(source)
        path = unquote(parms.scalar("eyeemissivemap", "filePath", default='""'))
        if gain and max(tint) > 0 and path and path not in ("_black", "_default"):
            asset = _asset(catalog, parms, "eyeemissivemap")
            images["eyeemissivemap"] = asset.entry.name
            image = SourceImage(asset.entry.name, *image_info(catalog, asset))
            fields.update(ambientprogram=quote("snapmapplus/emissive/eye"), rgbemissivemap=quote(write_image(catalog, folder, image)),
                          bloomcolor=vec4((*tint, 1)), bloommaskscale=f"{gain:g}")
        limits.extend(("Target eye uses uniform reflectance and smoothness parameters.",
                       "The stock eye uses its own iris, sclera and wetness lighting."))
    elif shader == "emissive" or unquote(source.scalar("Passes", "MATERIALPASS_OPAQUE", "prog", default='""')) in ("emissive", "emissiveopaque"):
        shader = "emissive"
        from mounts.doom_dark_ages.darkages.materials import _emission
        tint, gain = _emission(source)
        factor = max(gain, 1.0)
        mask_tex = "_white"
        if parms is not None:
            for mask_key in ("surfaceemissivemask", "surfaceemissivetiledmask"):
                mpath = unquote(parms.scalar(mask_key, "filePath", default='""'))
                if mpath and not mpath.startswith("_") and mpath.rsplit("/", 1)[-1] not in ("black", "black.tga", "white", "white.tga"):
                    try:
                        mask_tex = texture(mask_key)
                        break
                    except ValueError:
                        pass
        fields.update(
            stageprogram="basicemissive",
            transmap=mask_tex,
            color=vec4((*tint, 1.0)),
            # basicemissive multiplies $color * $colorscale * $color2 * DeGamma(vertex.color) * factor;
            # static standalone emissives must keep color2 at white so they do not zero out RGB.
            color2=vec4((1.0, 1.0, 1.0, 1.0)),
            factor=f"{factor:g}",
        )
    elif unquote(source.scalar("Passes", "MATERIALPASS_WATER", "prog", default='""')) == "watervolume":
        shader = "watervolume"
        fields.update(
            stageprogram="glass",
            surfacetype="surftype_liquid",
            tiling="1",
            glassalbedo=vec4((0.06, 0.14, 0.16, 0.7)),
            sparediffusemap="_white",
            sparebumpmap="_flat",
            sparepowermap="_white",
        )
    else:
        raise ValueError(f"No adapter for the non-layered sync material {name}")
    stem = "sync/shader_" + sha256(name.encode()).hexdigest()[:12]
    output = folder / ("materials/" + stem + ".decl")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("{\n" + "".join(f"{k}\t{v}\n" for k,v in fields.items()) + "}\n", encoding="utf-8")
    return stem, {"source_program": shader, "program": unquote(fields.get("stageprogram", fields.get("ambientprogram"))),
                  "images": images, "limits": limits}
