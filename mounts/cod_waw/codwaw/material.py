"""Bake T4 lit model materials from their color, DXT5nm, detail and spec/gloss bindings.

The standard and upgraded model materials and both sets of marine viewhands use this
binding convention in the PC retail factory and common zones. Grade: read from data.
"""
import hashlib
import math
from collections.abc import Mapping
from pathlib import Path
import re

import numpy as np
from PIL import Image

from mounts.cod_waw.codwaw.read.iwi import parse_iwi
from mounts.cod_waw.codwaw.read.material import read_material
from mounts.sdk.doom2016.effects.materials import TAIL
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.vt import board, hdp, material, mega2


def _normal_xy(image):
    # T4 DXT5nm stores tangent X in alpha and Y in the green channel.
    return np.asarray(image, dtype=np.float32)[..., [3, 1]] / 127.5 - 1


def _tangent_normal(image, detail, scale):
    xy = _normal_xy(image)
    if detail is not None:
        width, height = image.size
        # Sample the repeated detail texture at source texel centres before combining slopes.
        tw = max(1, round(width / scale[0]))
        th = max(1, round(height / scale[1]))
        tile = _normal_xy(detail.resize((tw, th), Image.Resampling.LANCZOS))
        xy = xy + tile[np.arange(height)[:, None] % th, np.arange(width) % tw] * scale[2]
    z = np.sqrt(np.maximum(0, 1 - (xy * xy).sum(axis=2, keepdims=True)))
    direction = np.concatenate([xy, z], axis=2)
    direction /= np.maximum(1, np.linalg.norm(direction, axis=2, keepdims=True))
    return Image.fromarray(np.rint((direction + 1) * 127.5).astype("uint8"))


def material_images(data, mount):
    maps = {t["name"]: t["image"] for t in data.get("textures", ()) if "name" in t and "image" in t}
    constants = {c["name"]: c["literal"] for c in data.get("constants", ()) if "name" in c}
    def image(key, default_rgba=(128, 128, 128, 255)):
        name = maps.get(key)
        if not name or name.startswith("$"):
            if name == "$identitynormalmap":
                return Image.new("RGBA", (1, 1), (128, 128, 128, 128))
            if name in ("$white", "$additive"):
                return Image.new("RGBA", (1, 1), (255, 255, 255, 255))
            if name == "$black":
                return Image.new("RGBA", (1, 1), (0, 0, 0, 255))
            return Image.new("RGBA", (1, 1), default_rgba)
        return parse_iwi(mount.read("images/" + name + ".iwi")).rgba()

    color_key = "colorMap" if "colorMap" in maps else next(
        (k for k in ("colorMap00", "diffuseMap") if k in maps),
        next((k for k in maps if k not in ("normalMap", "specularMap", "detailMap")), None),
    )
    albedo = image(color_key, (160, 160, 160, 255)).convert("RGB") if color_key else Image.new("RGB", (1, 1), (160, 160, 160))
    # T4's diffuse-only lit techniques omit a specular sampler. Zero RGB
    # disables the specular term and zero alpha supplies its unused gloss.
    spec = image("specularMap", (0, 0, 0, 0)) if "specularMap" in maps else Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    normal = image("normalMap", (128, 128, 128, 128)) if "normalMap" in maps else Image.new("RGBA", (1, 1), (128, 128, 128, 128))
    detail = image("detailMap", (128, 128, 128, 128)) if "detailMap" in maps else None
    detail_scale = constants.get("detailScale")
    if detail is not None and detail_scale:
        normal = normal.resize(albedo.size, Image.Resampling.BILINEAR)
    else:
        detail = None
    return {"diffusemap": albedo, "bumpmap": _tangent_normal(normal, detail, detail_scale),
            "specularmap": spec.convert("RGB"), "powermap": spec.getchannel("A")}


def _fallback(mod_dir, image, role, written, *, directory="surfaces"):
    rgba = image.convert("RGBA")
    if role == "bumpmap":
        # outsidenonvmtr samples spareBumpMap.wyz in retail build 13954591.
        rgba.putalpha(image.getchannel("R"))
    digest = hashlib.sha256(str(rgba.size).encode() + rgba.tobytes()).hexdigest()[:20]
    stem = f"images/{directory}/" + digest
    if stem not in written:
        chain = bimage.Bimage(width=rgba.width, height=rgba.height)
        while True:
            chain.mips.append(bimage.BimageMip(len(chain.mips), 0, *rgba.size, rgba.tobytes("bcn", 3)))
            if rgba.size == (1, 1):
                break
            rgba = rgba.resize(tuple(max(1, s // 2) for s in rgba.size), Image.Resampling.BOX)
        dest = mod_dir / (stem + ".bimage")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(bimage.serialize(chain))
        written.add(stem)
    return stem + ".tga"


def _special_material_decl(mod_dir, data, iwd, maps, written, *, sls_tint=None):
    """Emit native DOOM 2016 shader decls for non-opaque/emissive/glass T4 weapon materials.

    Handles all 5 non-standard technique families used by CoD:WaW weapons:
    - mc_reflexsight (Ray Gun ADS glowing red cross + dot) -> basicadd
    - mc_unlit (Wunderwaffe inner bulb filaments) -> basicemissive
    - mc_unlit_add (Wunderwaffe outer bulb filament halo) -> basicadd
    - *_sls (Wunderwaffe scrolling blue inner barrel, PaP crimson chamber) -> basicemissivetwosidescroll
    - *b0c0* (Wunderwaffe vacuum tube / chamber glass, scoped rifle lenses) -> basicaddtwoside
    """
    tech = str(data.get("techniqueSet") or "").lower()
    tex_list = data.get("textures", ())
    named = {t["name"]: t["image"] for t in tex_list if "name" in t and "image" in t}

    def load_rgba(img_name):
        if not img_name or img_name.startswith("$"):
            return None
        return parse_iwi(iwd.read("images/" + img_name + ".iwi")).rgba().convert("RGBA")

    if tech == "mc_reflexsight":
        dot_img = load_rgba(named.get("colorMap"))
        cross_img = load_rgba(named.get("detailMap"))
        size = cross_img.size if cross_img is not None else (dot_img.size if dot_img is not None else (128, 128))
        comp = np.zeros((size[1], size[0], 3), dtype=np.float32)
        if cross_img is not None:
            ca = np.asarray(cross_img.resize(size, Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
            cross_mask = ca[..., 3:4] * ca[..., :3].mean(axis=2, keepdims=True)
            comp += cross_mask * np.array([1.0, 0.14, 0.08], dtype=np.float32) * 1.45
        if dot_img is not None:
            da = np.asarray(dot_img.resize(size, Image.Resampling.LANCZOS), dtype=np.float32) / 255.0
            dot_a = da[..., 3:4]
            comp += dot_a * (da[..., :3] + np.array([1.0, 0.35, 0.18], dtype=np.float32) * 0.85)
        rgb = np.rint(np.clip(comp, 0.0, 1.0) * 255.0).astype("uint8")
        out_img = Image.fromarray(np.dstack([rgb, np.full(rgb.shape[:2], 255, dtype="uint8")]), "RGBA")
        tga = _fallback(mod_dir, out_img, "emissive", written)
        return (
            "{\n"
            "stageprogram\tbasicaddtwoside\n"
            f'transmap\t"{tga}"\n'
            "color\t{ 1.000000, 0.140000, 0.060000, 1.000000 }\n"
            "color2\t{ 1.000000, 1.000000, 1.000000, 1.000000 }\n"
            "factor\t40.000000\n"
            + TAIL + "}\n"
        )

    if tech == "mc_unlit":
        col = "{ 1.000000, 0.220000, 0.140000, 1.000000 }" if sls_tint == "crimson" else "{ 0.480000, 0.920000, 1.000000, 1.000000 }"
        return (
            "{\n"
            "stageprogram\tbasicemissive\n"
            f'transmap\t"{maps["diffusemap"]}"\n'
            f"color\t{col}\n"
            "color2\t{ 1.000000, 1.000000, 1.000000, 1.000000 }\n"
            "factor\t7.000000\n"
            + TAIL + "}\n"
        )

    if tech == "mc_unlit_add":
        img = load_rgba(named.get("colorMap"))
        if img is not None:
            arr = np.asarray(img, dtype=np.float32) / 255.0
            rgb = np.rint(np.clip(arr[..., :3] * arr[..., 3:4], 0.0, 1.0) * 255.0).astype("uint8")
            img = Image.fromarray(np.dstack([rgb, np.full(rgb.shape[:2], 255, dtype="uint8")]), "RGBA")
            tga = _fallback(mod_dir, img, "emissive", written)
        else:
            tga = maps["diffusemap"]
        col = "{ 1.000000, 0.180000, 0.100000, 1.000000 }" if sls_tint == "crimson" else "{ 0.450000, 0.900000, 1.000000, 1.000000 }"
        return (
            "{\n"
            "stageprogram\tbasicaddtwoside\n"
            f'transmap\t"{tga}"\n'
            f"color\t{col}\n"
            "color2\t{ 1.000000, 1.000000, 1.000000, 1.000000 }\n"
            "factor\t6.500000\n"
            + TAIL + "}\n"
        )

    if tech.endswith("_sls"):
        base_img = load_rgba(named.get("colorMap"))
        scroll_img = None
        mult_img = None
        for t in tex_list:
            img_name = t.get("image", "")
            low = img_name.lower()
            if t.get("semantic") == "2D" and "scroll_base" in low:
                scroll_img = load_rgba(img_name)
            elif t.get("semantic") == "2D" and "scroll_multiply" in low:
                mult_img = load_rgba(img_name)
        if scroll_img is None:
            for t in tex_list:
                if t.get("semantic") == "2D" and t.get("image"):
                    scroll_img = load_rgba(t["image"])
                    break
        if scroll_img is not None:
            sz = scroll_img.size
            s = np.asarray(scroll_img, dtype=np.float32)[..., :3] / 255.0
            if mult_img is not None:
                m = np.asarray(mult_img.resize(sz, Image.Resampling.BILINEAR), dtype=np.float32)[..., :3] / 255.0
                # Preserve T4's subLayerBase * subLayerMult contrast: dark plasma troughs stay
                # deep saturated color while electric veins peak brightly without HDR blowout.
                combined = np.clip(np.power(np.clip(s * (0.14 + 0.86 * m), 0.0, 1.0), 1.35), 0.0, 1.0)
            elif base_img is not None:
                b = np.asarray(base_img.resize(sz, Image.Resampling.BILINEAR), dtype=np.float32)[..., :3] / 255.0
                combined = np.clip(np.power(np.clip(b * (0.20 + 0.80 * s), 0.0, 1.0), 1.35), 0.0, 1.0)
            else:
                combined = np.clip(np.power(s, 1.35), 0.0, 1.0)
            if sls_tint == "crimson":
                # Remap electric blue plasma channels (R, G, B) -> crimson-red for DG-3 JZ.
                r = combined[..., 2]
                g = np.clip(combined[..., 1] * 0.28 + np.power(combined[..., 0], 1.4) * 0.55, 0.0, 1.0)
                b = np.clip(combined[..., 0] * 0.32, 0.0, 1.0)
                combined = np.stack([r, g, b], axis=-1)
            rgb = np.rint(combined * 255.0).astype("uint8")
            out_img = Image.fromarray(np.dstack([rgb, np.full(rgb.shape[:2], 255, dtype="uint8")]), "RGBA")
            tag = "emissive_crimson" if sls_tint == "crimson" else "emissive"
            tga = _fallback(mod_dir, out_img, tag, written)
        else:
            tga = maps["diffusemap"]
        sx, sy = 0.0, -0.65
        for c in data.get("constants", ()):
            frag = str(c.get("nameFragment") or c.get("name") or "")
            if frag == "subLayerBase" and len(c.get("literal", ())) >= 2:
                sx, sy = float(c["literal"][0]), float(c["literal"][1])
                break
        return (
            "{\n"
            "stageprogram\tbasicemissivetwosidescroll\n"
            f'transmap\t"{tga}"\n'
            f"scrollspeed\t{{ {sx:.6f}, {sy:.6f}, 0.000000, 0.000000 }}\n"
            "color\t{ 1.000000, 1.000000, 1.000000, 1.000000 }\n"
            "color2\t{ 1.000000, 1.000000, 1.000000, 1.000000 }\n"
            "factor\t2.400000\n"
            + TAIL + "}\n"
        )

    if "b0c0" in tech:
        # Additive specular glass sheen on viewmodels: litglassreflection renders opaque dark
        # on weapon viewmodels and occludes emissive interiors (Wunderwaffe bulbs & blue chamber).
        return (
            "{\n"
            "stageprogram\tbasicaddtwoside\n"
            f'transmap\t"{maps["specularmap"]}"\n'
            "color\t{ 0.320000, 0.560000, 0.720000, 1.000000 }\n"
            "color2\t{ 1.000000, 1.000000, 1.000000, 1.000000 }\n"
            "factor\t0.320000\n"
            + TAIL + "}\n"
        )

    return None


def write_materials(export_roots, iwd, uses, mod_dir, salt, *, uv_bounds=None):
    """Return {(source material name, 'gun' or 'pickup'): native salted material}.

    export_roots are in load precedence order, with the patch first. First-person skins draw from VT pages and static pickups use full-resolution
    standalone image maps. Supply
    UV bounds (umin, vmin, umax, vmax) for repeating draws, either as the values
    of a uses mapping or in uv_bounds keyed by (material, kind).
    """
    mod_dir = Path(mod_dir)
    if uv_bounds is None:
        uv_bounds = uses if isinstance(uses, Mapping) else {}
    uses = sorted(set(uses))
    if any(kind not in ("gun", "pickup") for _, kind in uses):
        raise ValueError("Expected a gun or pickup material")
    source = {}
    written, refs = set(), {}
    native_names = set()
    # Pack gun materials in 2D page-aligned shelves across up to 16 VT squares so large
    # multi-weapon packs never overflow one 61,440-texel square or allocate giant strips.
    shelf_max_w = 48 * mega2.PAGE   # 5,760 texels per square width (keeps per-square RAM small)
    shelf_max_h = 48 * mega2.PAGE   # 5,760 texels per square height before spilling to next square
    sq, x, y, row_h = 1, 0, 0, 0
    for name in sorted({name for name, _ in uses}):
        data = read_material(export_roots, name)
        images = material_images(data, iwd)
        maps = {role: _fallback(mod_dir, img, role, written) for role, img in images.items()}
        special_decl = _special_material_decl(mod_dir, data, iwd, maps, written)
        tech_low = str(data.get("techniqueSet") or "").lower()
        pap_emissive_decl = (
            _special_material_decl(mod_dir, data, iwd, maps, written, sls_tint="crimson")
            if (tech_low.endswith("_sls") or tech_low in ("mc_unlit", "mc_unlit_add")) else None
        )
        stem = re.sub("[^a-z0-9_]+", "_", name.lower()).strip("_")
        for reference, kind in uses:
            if reference != name:
                continue
            rel = f"surfaces/{kind}/{stem}"
            native = f"mods/{salt}/{rel}"
            if native in native_names:
                raise ValueError(f"Conflicting converted material name {name}")
            refs[name, kind] = native
            native_names.add(native)
            if special_decl is not None:
                dest = mod_dir / "materials" / (rel + ".decl")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(special_decl, encoding="ascii")
                if pap_emissive_decl is not None:
                    pap_rel = f"surfaces/{kind}/{stem}_pap"
                    pap_native = f"mods/{salt}/{pap_rel}"
                    refs[name + "#pap", kind] = pap_native
                    native_names.add(pap_native)
                    pap_dest = mod_dir / "materials" / (pap_rel + ".decl")
                    pap_dest.parent.mkdir(parents=True, exist_ok=True)
                    pap_dest.write_text(pap_emissive_decl, encoding="ascii")
            elif kind == "pickup":
                spare = {"albedo": maps["diffusemap"], "normal": maps["bumpmap"],
                         "specular": maps["specularmap"], "smoothness": maps["powermap"]}
                decl = material.standalone_weapon_material(spare, pickup=True)
                dest = mod_dir / "materials" / (rel + ".decl")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(decl, encoding="ascii")
        if special_decl is not None or (name, "gun") not in refs:
            continue
        width, height = images["diffusemap"].size
        planes = np.zeros((3, height, width, 4), dtype="uint8")
        def samples(role):
            return np.asarray(images[role].resize((width, height), Image.Resampling.BILINEAR))
        planes[0, ..., :3] = samples("diffusemap")
        planes[0, ..., 3] = samples("bumpmap")[..., 0]
        planes[1, ..., :3] = samples("specularmap")
        planes[1, ..., 3] = samples("bumpmap")[..., 1]
        planes[2, ..., 1:3] = 255
        planes[2, ..., 3] = samples("powermap")
        # Pad the filtering border on every side with the adjacent wrapping texels.
        umin, vmin, umax, vmax = uv_bounds.get((name, "gun"), (0, 0, 1, 1))
        u0, v0 = min(0, math.floor(umin)), min(0, math.floor(vmin))
        u1, v1 = max(1, math.ceil(umax)), max(1, math.ceil(vmax))
        span_w, span_h = width * (u1 - u0), height * (v1 - v0)
        # Repeating gun surfaces with wide UV spans (e.g. Pack-a-Punch etching or multi-tile straps)
        # use native standalone hardware-repeat materials instead of duplicating tiles into giant VT pages.
        if span_w > 2048 or span_h > 2048:
            spare = {"albedo": maps["diffusemap"], "normal": maps["bumpmap"],
                     "specular": maps["specularmap"], "smoothness": maps["powermap"]}
            decl = material.standalone_weapon_material(spare, pickup=False)
            dest = mod_dir / "materials" / f"surfaces/gun/{stem}.decl"
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(decl, encoding="ascii")
            continue
        # Centre tiny textures in a filled physical page. Otherwise the box
        # mips pull zeros into their specular, gloss and normal channels.
        w = max(mega2.PAGE, span_w + 2 * mega2.BORDER)
        h = max(mega2.PAGE, span_h + 2 * mega2.BORDER)
        slot_w = ((w + mega2.PAGE - 1) // mega2.PAGE) * mega2.PAGE
        slot_h = ((h + mega2.PAGE - 1) // mega2.PAGE) * mega2.PAGE
        if x > 0 and x + slot_w > max(shelf_max_w, slot_w):
            x = 0
            y += row_h
            row_h = 0
        if y > 0 and y + slot_h > max(shelf_max_h, slot_h):
            if sq < 16:
                sq += 1
                x, y, row_h = 0, 0, 0
            elif y + slot_h > mega2.SQ_TEXELS:
                raise ValueError(f"VT family exhausted all 16 squares placing {name}")
        origin = ((w - span_w) // 2 - u0 * width, (h - span_h) // 2 - v0 * height)
        rect = (x, y, w, h)
        source[name] = (sq, rect, slot_w, slot_h, planes, origin, maps)
        x += slot_w
        row_h = max(row_h, slot_h)
    if not source:
        return refs
    layout = {"square": 1, "family": f"mods/{salt}/surfaces",
              "materials": [{"name": n, "square": v[0], "rect": v[1]} for n, v in source.items()]}
    board.check_layout(layout)
    by_sq = {}
    for name, entry in source.items():
        by_sq.setdefault(entry[0], []).append((name, entry))
    for square_num, items in sorted(by_sq.items()):
        col, row = mega2.square_origin(square_num)
        sq_ox, sq_oy = col * mega2.SQ_TEXELS, row * mega2.SQ_TEXELS
        sq_w = max(e[1][0] + e[2] for _, e in items)
        sq_h = max(e[1][1] + e[3] for _, e in items)
        pixels = np.zeros((3, sq_h, sq_w, 4), dtype="uint8")
        for name, (_, rect, slot_w, slot_h, planes, (origin_x, origin_y), maps) in items:
            left, top, _, _ = rect
            _, th, tw, _ = planes.shape
            # Fill the slot's full page-aligned rectangle with wrapping texels so
            # downsampling never pulls black slack into adjacent mip levels.
            iy = (np.arange(slot_h) - origin_y) % th
            ix = (np.arange(slot_w) - origin_x) % tw
            pixels[:, top:top + slot_h, left:left + slot_w] = planes[:, iy[:, None], ix]
            vm = np.array([tw, th, sq_ox + left + origin_x, sq_oy + top + origin_y]) / mega2.TEXELS
            rel = refs[name, "gun"].split("/", 2)[2]
            decl = material.decl_text(name, vm, "virtual-textures/surfaces", "", "",
                                      maps=maps, kind="gun", surfacetype=None)
            dest = mod_dir / "materials" / (rel + ".decl")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(decl, encoding="ascii")
        levels = [pixels]
        board._write_pages(str(mod_dir / f"virtual-textures/surfaces_sq{square_num}.mega2"), square_num,
                           board.plan(layout, square=square_num), levels, hdp.QUALITY, 4, lambda *args: None)
    return refs
