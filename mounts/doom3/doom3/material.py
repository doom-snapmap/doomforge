"""Translate id Tech 4 weapon and actor surfaces into 2016 material passes.

Material bindings come from the mounted MTR and weapon DEF files. The image
programs follow id Software's DOOM-3, neo/renderer/Image_program.cpp. The
lighting fit is inferred from the two games' shaders, without an in-game check.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from math import sqrt
import re

import numpy as np
from PIL import Image

from mounts.doom3.doom3 import hands, read
from mounts.sdk.doom2016.effects.materials import TAIL
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.vt.material import standalone_weapon_material
from mounts.sdk.doom2016.vt import board, material as skin, mega2, page
from mounts.sdk.doom2016.weapon import hud


def _write(folder, rel, data):
    target = folder / rel
    target.parent.mkdir(exist_ok=True, parents=True)
    target.write_bytes(data.encode("ascii") if isinstance(data, str) else data)


def _tga(mount, path, *, usage=None):
    if hasattr(mount, "image") and (image := mount.image(path, usage=usage)) is not None:
        return image
    with Image.open(BytesIO(mount.read(path.removesuffix(".tga") + ".tga")), formats=["TGA"]) as image:
        return image.convert("RGBA")


def write_cursor(mount, folder, *, composite=False):
    """Retain the 32-square combat cursor layers, including their original alpha."""
    gui = read.uncomment(mount.text("guis/cursor.gui"))
    layers = []
    # A standalone Player HUD crosshair accepts one material. Compose the
    # resting cursor in source order, retaining separate layers for feedback.
    combined = np.zeros((32, 32, 4)) if composite else None
    for name, body in read.blocks(gui, "windowDef"):
        if name not in {"crosshaircenter", "crosshaircenter2", "crosshairlight", "crosshairframe"}:
            continue
        path = re.search(r'\bbackground\s+"([^"]+)"', body)[1]
        color = [float(c) for c in re.search(r'\bmatcolor\s+([0-9., ]+)', body)[1].split(",")]
        image = _tga(mount, path)
        if combined is not None:
            rgba = np.asarray(image) * np.asarray(color) / 255
            alpha = rgba[..., 3:]
            combined *= 1 - alpha
            combined[..., :3] += rgba[..., :3] * alpha
            combined[..., 3:] += alpha
        stem = "d3_" + name
        bi = bimage.cook(list(image.get_flattened_data()), *image.size, fmt=bimage.FMT_BC3,
                         tex_filter=5, repeat=0, min_dim=max(image.size))
        _write(folder, f"images/{stem}.bimage", bimage.serialize(bi))
        _write(folder, f"materials/{stem}.decl", hud.icon_material_decl(f"images/{stem}.tga"))
        layers.append((stem, color))
    if len(layers) != 4:
        raise ValueError("Missing combat cursor layers in guis/cursor.gui")
    if combined is not None:
        combined[..., :3] /= np.where(combined[..., 3:] > 0, combined[..., 3:], 1)
        pixels = np.rint(combined * 255).astype(np.uint8)
        bi = bimage.cook(pixels, 32, 32, fmt=bimage.FMT_RGBA8, repeat=1, min_dim=32)
        _write(folder, "images/d3_combat.bimage", bimage.serialize(bi))
        _write(folder, "materials/d3_combat.decl", hud.icon_material_decl("images/d3_combat.tga"))
    return layers


def write_icon(mount, weapon, folder, stem):
    """The HUD's WeapIconN uses player_base's slot, independent of the pickup icon."""
    player = read.entities(mount.text("def/player.def"))["player_base"]
    gui = read.uncomment(mount.text("guis/hud.gui"))
    if "guis/d3xp-weapons.pd" in gui:
        player = read.entities(mount.text("def/d3xp-player.def"))["player_base_d3xp_sp"]
        gui = read.uncomment(mount.text("guis/d3xp-weapons.pd"))
    for slot, path in re.findall(r'(?i)windowDef\s+WeapIcon(\d+)\s*\{[^{}]*?\bbackground\s+"([^"]+)"', gui):
        if player.get("def_weapon" + slot) == weapon:
            # The weapon silhouettes face right in the source HUD.
            image = _tga(mount, path)
            data, _, _ = hud.encode_hud_weapon_icon_bimage(list(image.get_flattened_data()), *image.size, flip_x=True)
            _write(folder, f"images/{stem}.bimage", data)
            _write(folder, f"materials/{stem}.decl", hud.icon_material_decl(f"images/{stem}.tga"))
            return image
    raise ValueError(f"Missing Doom 3 HUD slot for {weapon}")


def _unit(vectors):
    return vectors / np.maximum(np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-8)


def _heightmap(image, scale):
    """Two normalized slopes per texel, wrapping at both edges as R_HeightmapToNormalMap does."""
    depth = np.floor(np.asarray(image, dtype=np.float32)[..., :3].mean(axis=-1)) * (scale / 256.)
    dx = depth - np.roll(depth, -1, axis=1)
    dy = depth - np.roll(depth, -1, axis=0)
    one = np.ones_like(dx)
    a = _unit(np.stack((dx, dy, one), axis=-1))
    # Image_program.cpp uses the same vertical edge for both triangles.
    b = _unit(np.stack((np.roll(dx, -1, axis=0), dy, one), axis=-1))
    return Image.fromarray((_unit(a + b) * 127 + 128).astype(np.uint8))


def _bump(mount, program):
    """MD5 and the cooked tangent frame both point along increasing V.

    Preserve Y, including the negative height gradient. BFG stores the
    complete addnormals program in one image, never add the height twice.
    """
    if hasattr(mount, "image") and (image := mount.image(program, usage=3)) is not None:
        return image.convert("RGB")
    hm = re.fullmatch(r"heightmap\s*\(\s*([^, ]+)\s*,\s*([-.\d]+)\s*\)", program)
    if hm:
        return _heightmap(_tga(mount, hm[1]), float(hm[2]))
    args = re.fullmatch(r"addnormals\s*\(\s*([^, ]+)\s*,\s*heightmap\s*\(\s*([^, ]+)\s*,\s*"
                        r"([-.\d]+)\s*\)\s*\)", program)
    if not args:
        if "(" in program:
            raise ValueError(f"Unknown Doom 3 weapon bump image program {program}")
        return _tga(mount, program).convert("RGB")
    base = _tga(mount, args[1])
    detail = _heightmap(_tga(mount, args[2]), float(args[3]))
    if detail.size != base.size:
        detail = detail.resize(base.size, Image.Resampling.NEAREST)
    xyz = (np.asarray(base.convert("RGB"), dtype=np.float32) - 128) / 127
    short = (xyz * xyz).sum(axis=-1) < 1
    xyz[..., 2][short] = np.sqrt(1 - (xyz[..., :2][short] ** 2).sum(axis=-1))
    xyz[..., :2] += (np.asarray(detail, dtype=np.float32)[..., :2] - 128) / 127
    return Image.fromarray((_unit(xyz) * 127 + 128).astype(np.uint8))


def _smoothness():
    """Match the half-maximum of R_SpecularTableImage to global.inc's GGX lobe.

    Doom 3 uses max(0, 4*h - 3)^2 for every weapon. DOOM 2016's normalized
    distribution is (m2 / (1 + (m2 - 1)*h^2))^2 where m2 = (1 - 0.8*s)^8.
    """
    half = (0.75 + sqrt(0.5) / 4) ** 2
    m2 = (1 - half) / (sqrt(2) - half)
    return (1 - m2 ** 0.125) / 0.8


def _texture(folder, image, *, lossless=False):
    """Hardware wrap for repeating UVs. Share every mip chain across draws by content."""
    rgba = image.convert("RGBA")
    fmt = bimage.FMT_RGBA8 if lossless else bimage.FMT_BC3
    identity = str(rgba.size).encode() + rgba.tobytes()
    digest = sha256((bytes([fmt]) if lossless else b"") + identity).hexdigest()[:20]
    ref = f"images/surfaces/{digest}"
    if not (folder / (ref + ".bimage")).exists():
        chain = bimage.Bimage(width=rgba.width, height=rgba.height)
        chain.fmt_block = bytes([fmt]) + chain.fmt_block[1:]
        while True:
            data = rgba.tobytes() if lossless else rgba.tobytes("bcn", 3)
            chain.mips.append(bimage.BimageMip(len(chain.mips), 0, *rgba.size, data))
            if rgba.size == (1, 1):
                break
            # Filter channels independently. Alpha is tangent X in the normal map.
            size = tuple(max(1, n // 2) for n in rgba.size)
            rgba = Image.merge("RGBA", tuple(band.resize(size, Image.Resampling.BOX) for band in rgba.split()))
        _write(folder, ref + ".bimage", bimage.serialize(chain))
    return ref + ".tga"


def _catalog(mount):
    materials, tables, unlit = {}, {}, set()
    for path in mount.names:
        embedded = path.startswith("def/") and path.endswith(".def")
        if not embedded and not path.endswith(".mtr"):
            continue
        text = read.uncomment(mount.text(path)).lower()
        if embedded:
            # A dropped light uses the inactive skin, even if its owner had it on.
            skins = dict(read.blocks(text, "skin"))
            for off in re.findall(r'"skin_off"\s+"([^"]+)"', text):
                unlit.update(re.findall(r"(\S+)\s+textures/common/nodraw\b", skins.get(off, "")))
        # A weapon material only nests one level of stage braces.
        kind = r"material\s+" if embedded else r"(?:material\s+)?"
        for name, body in re.findall(r"(?m)^\s*" + kind + r"([\w/.-]+)\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", text):
            materials[name] = body
        for name, values in re.findall(r"(?m)^\s*table\s+(\w+)\s*\{\s*(?:clamp\s*)?\{([\s\d.,-]+)\}", text):
            # Ignore malformed, unused map tables in expansion MTRs. A referenced
            # curve still requires a valid table at the point of use.
            try:
                tables[name] = [float(v) for v in values.split(",") if v.strip()]
            except ValueError:
                continue
    return materials, tables, unlit


def _maps(body):
    """Handle shorthand and explicit blend stages. The last map in a stage wins."""
    roles = dict(re.findall(r"(?m)^\s*(diffusemap|specularmap|bumpmap)\s+([^\n{}]+)", body))
    for stage in re.findall(r"\{([^{}]*)\}", body):
        blend = re.search(r"\bblend\s+([\w_]+)", stage)
        paths = re.findall(r"\bmap\s+((?:addnormals|heightmap)\s*\([^()]*(?:\([^()]*\)[^()]*)*\)|[^\s{}]+)", stage)
        if blend and paths:
            roles[blend[1]] = paths[-1]
    return {key: value.strip() for key, value in roles.items()}


def _lighting(mount, body, maps, folder, notes=None):
    albedo = _tga(mount, maps["diffusemap"])
    # Armor has a separate conditional disintegration mask.
    cut = re.search(r"\balphatest\s+([\d.]+)", re.sub(r"\{[^{}]*\bif\s+parm7\b[^{}]*\}", "", body))
    if cut:
        # Preserve source coverage at outsidenonvmtr and shadownonvmtr's 0.3 threshold.
        threshold = float(cut[1])
        albedo.putalpha(albedo.getchannel("A").point(lambda x: x + (0.3 - threshold) * 255))
    else:
        albedo.putalpha(255)
    if "bumpmap" in maps:
        normal = _bump(mount, maps["bumpmap"]).convert("RGBA")
    else:
        normal = Image.new("RGBA", (4, 4), (128, 128, 255, 255))
        if notes is not None:
            notes.append("The source material omits a bump map; using a flat tangent normal.")
    normal.putalpha(normal.getchannel("R"))  # outsidenonvmtr reads spareBumpMap.wyz
    if "specularmap" in maps:
        spec = _tga(mount, maps["specularmap"]).convert("RGB")
    else:
        spec = Image.new("RGB", (4, 4), (0, 0, 0))
        if notes is not None:
            notes.append("The source material omits a specular map; using zero specular reflectance.")
    smoothness = Image.new("L", (4, 4), round(_smoothness() * 255))
    return {k: _texture(folder, v) for k, v in (("albedo", albedo), ("normal", normal),
                                                 ("specular", spec), ("smoothness", smoothness))}


def _lit(body, textures, glow, pickup):
    decl = standalone_weapon_material(textures, pickup=pickup)
    # Use the depth-only pass which clips the same albedo and uses the same
    # skinOffsets as the colour pass. Plain prezdraw fills the holes.
    if "alphatest" in body:
        decl = re.sub(r"zprepassprogram\t\w+", "zprepassprogram\tshadownonvmtr", decl)
    scroll = re.search(r"\bscroll\s+time\s*\*\s*([-\d.]+)\s*,\s*time\s*\*\s*([-\d.]+)", body)
    if scroll:
        for i, axis in enumerate("xy", 1):
            if float(scroll[i]):
                decl = decl.replace(TAIL, f"temp{i}\t{float(scroll[i]):f}\nskinoffsets.{axis}\ttime * temp{i}\n" + TAIL)
    if glow:
        decl = decl.replace(TAIL, _emission(glow, add=True) + TAIL)
    return decl


def _emission(image, *, add=False, pulse=""):
    # A standalone outside material ignores bloommask. Use its additive pass
    # for RGB emission on a lit surface. Independent glows need no depth writes.
    program = "addprogram\tbasicemissive" if add else "stageprogram\tbasicemissivetwosidescroll"
    return (f'{program}\ntransmap\t"{image}"\ncolor\t{{ 1, 1, 1, 1 }}\ncolor2\t{{ 1, 1, 1, 1 }}\n'
            + ("" if add else "scrollspeed\t{ 0, 0, 0, 0 }\n") + (pulse or "factor\t1.000000\n"))


def _pulse(folder, tables, body):
    curve = re.search(r"\brgb\s+(\w+)\s*\[\s*time\s*\*\s*([\d.]+)\s*\]", body)
    if not curve:
        return ""
    values = tables[curve[1]]
    knots = ", ".join(f"{i/len(values):.9g}:{v:g}" for i, v in enumerate(values + values[:1]))
    table = "decls/table/surfaces/" + curve[1]
    _write(folder, table + ".decl", f"{{ min 0 max 1 left 0 right 1 {{ {knots} }} }}\n")
    return f"temp1\t{float(curve[2]):f}\ntemp2\ttime * temp1\nfactor\t{table}[temp2]\n"


def _glow(mount, body, maps, folder, tables, notes, *, actor=False):
    if "parm4" in body or re.search(r"\brgb\s+parm[56]|\bcolored\b|\bparm[012]\b", body):
        return None
    if "parm7" in body:
        notes.append("The glow uses the fully charged state and its source pulse.")
    if "cubemap" in body:
        notes.append("The additive light omits the source environment reflection.")
    if "deform" in body:
        notes.append("The glow follows its skinned surface without view-dependent deformation.")
    if "gl_dst_alpha" in maps:
        # The source draws a makealpha mask and adds a second, scrolling dust
        # map through it. Stock ca_fakelight on both sets of skinned UVs
        # multiplies the squared mask by an independently tiled second image.
        mask = re.search(r"\bmakealpha\(([^)]+)\)", body)[1]
        image = _texture(folder, _tga(mount, mask).convert("L"), lossless=actor)
        dust = _texture(folder, _tga(mount, maps["gl_dst_alpha"]).convert("RGB"), lossless=actor)
        scale = re.search(r"\bscale\s+([\d.]+)\s*,\s*([\d.]+)", body)
        speed = re.search(r"\b(?:scroll|translate)\s+time\s*\*\s*([-\d.]+)\s*,\s*time\s*\*\s*([-\d.]+)", body)
        sx, sy = scale.groups() if scale else ("1", "1")
        vx, vy = speed.groups() if speed else ("0", "0")
        tiling = ", ".join(f"{float(n):f}" for n in (sx, sy, vx, vy))
        tint = [1.0, 1.0, 1.0]
        for idx, channel in enumerate(("red", "green", "blue")):
            m = re.search(rf"\b{channel}\s+([\d.]+)\b", body)
            if m:
                tint[idx] = float(m[1])
        color = ", ".join(f"{c:g}" for c in (*tint, 1.0))
        notes.append("The beam scrolls the dust texture at its initial rotation.")
        return (f'stageprogram\tca_fakelight\ntransmap\t"{image}"\ntransmap2\t"{dust}"\n'
                f'tiling\t{{ {tiling} }}\ntiling2\t{{ 1, 1, 0, 0 }}\n'
                f'color\t{{ {color} }}\nemissive\t{{ 1, 0, 0, 0 }}\n')
    if actor:
        layers = list(_glow_layers(mount, body, folder, tables))
        if len(layers) != 1:
            raise ValueError("A transparent glow card needs one independent timing channel")
        _, rgb, pulse = layers[0]
        return _emission(_texture(folder, _pixels(np.sqrt(rgb)*255), lossless=True), pulse=pulse)
    return _emission(_texture(folder, _tga(mount, maps["add"]).convert("RGB")), pulse=_pulse(folder, tables, body))


class _Bindings(dict):
    """MD5 shader names are global except for guiSurf, which reads its entityDef's GUI."""

    def __init__(self):
        super().__init__()
        self.screens = {}
        self.conditional = {}


def weapon_materials(refs, weapon):
    name = weapon if isinstance(weapon, str) else weapon.name
    return {**refs, **refs.screens.get(name, {})}


def screen_digits(folder):
    """Shared additive glyph layers, addressed by decimal place and value.

    The game has no idTech 4 GUI interpreter. The original display quad and
    its UVs carry each layer, so the digits follow the weapon during reloads.
    """
    segments = ("abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg", "acdefg", "abc", "abcdefg", "abcdfg")
    boxes = ((4, 0, 28, 5), (27, 4, 32, 28), (27, 32, 32, 56), (4, 55, 28, 60),
             (0, 32, 5, 56), (0, 4, 5, 28), (4, 28, 28, 33))
    for place, left in enumerate((26, 70)):
        for value, active in enumerate(segments):
            ref = f"materials/screens/digit_{place}_{value}"
            if not (folder / (ref + ".decl")).exists():
                rgb = np.zeros((128, 128, 3), dtype=np.uint8)
                for code, (x, y, right, bottom) in zip("abcdefg", boxes, strict=True):
                    if code in active:
                        rgb[34+y:34+bottom, left+x:left+right] = (100, 255, 225)
                tex = _texture(folder, Image.fromarray(rgb))
                _write(folder, ref + ".decl", "{\n" + _emission(tex) + TAIL + "}\n")
            yield ref


def _screens(mount, weapons, catalog, tables, refs, folder):
    for weapon in weapons:
        if isinstance(weapon, str):
            weapon = read.weapon(mount, weapon)
        if "gui" not in weapon.fields:
            continue
        gui = read.uncomment(mount.text(weapon.fields["gui"])).lower()
        bg = re.search(r'\bbackground\s+"(gui/weapons/[^"]+/background)"', gui)
        if bg and bg[1] in catalog:
            body = catalog[bg[1]]
            path = _maps(body)["add"]
        else:
            bg = re.search(r'\bbackground\s+"(guis/assets/[^"]+)"', gui)
            if not bg:
                raise ValueError(f"Missing Doom 3 GUI background for {weapon.name}")
            body, path = "", bg[1]
        tex = _texture(folder, _tga(mount, path).convert("RGB"))
        target = "materials/screens/" + weapon.name
        _write(folder, target + ".decl", "{\n" + _emission(tex, pulse=_pulse(folder, tables, body)) + TAIL + "}\n")
        for shader in re.findall(r'\bshader\s+"([^"]+)"', mount.text(weapon.view.mesh)):
            if "guisurf" in catalog[shader.lower()]:
                refs.screens.setdefault(weapon.name, {})[shader] = target
                refs.setdefault(shader, target)


def _blend_stage(mount, maps, folder, notes, *, actor=False):
    if "filter" in maps or "gl_dst_color" in maps:
        src = maps.get("filter") or maps["gl_dst_color"]
        rgb = np.asarray(_tga(mount, src).convert("RGB"), dtype=np.float32) / 255.0
        alpha = np.clip(1.0 - rgb.min(axis=-1), 0.0, 1.0)
        denom = np.maximum(alpha[..., None], 1e-4)
        color = np.where(alpha[..., None] > 1e-4, np.clip((rgb - (1.0 - alpha[..., None])) / denom, 0.0, 1.0), 0.0)
        notes.append("Multiplicative filter stage approximated with two-sided alpha blend.")
    else:
        rgb = np.asarray(_tga(mount, maps["specularmap"]).convert("RGB"), dtype=np.float32) / 255.0
        peak = rgb.max(axis=-1)
        alpha = np.clip(peak * 0.45, 0.0, 1.0)
        color = np.where(peak[..., None] > 1e-4, np.clip(rgb / np.maximum(peak[..., None], 1e-4), 0.0, 1.0), 0.0)
        notes.append("Specular sheen overlay approximated with two-sided alpha blend.")
    rgba = np.dstack(((color * 255.0).round().astype(np.uint8), (alpha * 255.0).round().astype(np.uint8)))
    tex = _texture(folder, Image.fromarray(rgba), lossless=actor)
    return (f'stageprogram\tbasicblendtwoside\ntransmap\t"{tex}"\n'
            'color\t{ 1, 1, 1, 1 }\ncolor2\t{ 1, 1, 1, 1 }\nfactor\t1.000000\n')


def pickup_ref(author_name):
    return author_name.replace("/surfaces/", "/pickups/")


def opaque_ref(author_name):
    return author_name + "_opaque"


def split_cutout_surface(mount, surface):
    """Partition a predominantly opaque alpha-tested surface into opaque + cutout triangle sets.

    When a full-body weapon material (such as DOOM 3's ``plasmagun``) declares
    ``alphaTest`` solely for a small vent grille (< 25% of triangles), keeping the
    entire body on ``shadownonvmtr`` suppresses first-person motion vectors and causes
    TAA/motion-blur smearing. Splitting the opaque majority onto an ``_opaque``
    ``zprepassinvis`` pass restores crisp motion vectors while keeping the cutout
    grille open over internal glow geometry.
    """
    if not hasattr(mount, "names"):
        return None
    catalog, _, _ = _catalog(mount)
    body = catalog.get(surface.material.lower(), "")
    body_clean = re.sub(r"\{[^{}]*\bif\s+parm7\b[^{}]*\}", "", body)
    if "alphatest" not in body_clean:
        return None
    maps = _maps(body_clean)
    if "diffusemap" not in maps:
        return None
    img = np.asarray(_tga(mount, maps["diffusemap"]))
    h, w = img.shape[:2]
    cut_mask = np.zeros(len(surface.indices), dtype=bool)
    for ti, (a, b, c) in enumerate(surface.indices):
        uv = surface.uvs[[a, b, c]] % 1.0
        xs = np.clip((uv[:, 0] * w).astype(int), 0, w - 1)
        ys = np.clip((uv[:, 1] * h).astype(int), 0, h - 1)
        if img[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1, 3].min() < 128:
            cut_mask[ti] = True
    n_cut = int(cut_mask.sum())
    if n_cut == 0 or n_cut > 0.25 * len(surface.indices):
        return None
    return surface.indices[~cut_mask], surface.indices[cut_mask]


def _stages(body, role):
    for stage in re.findall(r"\{([^{}]*)\}", body):
        if re.search(rf"\bblend\s+{role}\b", stage) and re.search(r"\bmap\s+", stage):
            yield stage


def _tinted(image, stage):
    """Static MTR colour terms multiply a stage before additive composition."""
    scale = np.ones(3, np.float32)
    for key, value in re.findall(r"\b(rgb|red|green|blue)\s+(-?[\d.]+)", stage):
        scale[slice(None) if key == "rgb" else ("red", "green", "blue").index(key)] = float(value)
    return np.asarray(image.convert("RGB"), np.float32) * scale


def _pixels(rgb):
    return Image.fromarray(np.clip(np.rint(rgb), 0, 255).astype(np.uint8))


def _glow_layers(mount, body, folder, tables):
    """Keep independently pulsing layers separate. Combine static maps in linear light."""
    groups = {}
    for stage in _stages(body, "add"):
        path = _maps("{" + stage + "}")["add"]
        pulse = _pulse(folder, tables, stage)
        rgb = _tinted(_tga(mount, path, usage=2), stage)
        groups.setdefault(pulse, []).append((path, rgb))
    for pulse, layers in groups.items():
        size = tuple(map(max, zip(*(arr.shape[1::-1] for _, arr in layers))))
        summed = np.zeros((size[1], size[0], 3), np.float32)
        for _, rgb in layers:
            if rgb.shape[1::-1] != size:
                rgb = np.asarray(_pixels(rgb).resize(size), np.float32)
            summed += (rgb / 255) ** 2
        yield [path for path, _ in layers], summed, pulse


_ARM_SHADERS = frozenset(m.lower() for m in hands.ARM_MATERIALS)


def _skin_planes(mount, body, maps, tables, row, shader=""):
    """Stock packed skin. Each tangent component has an independent plane.

    Gloss and tissue thickness are inferred from reflectance and the MTR
    surface type. DOOM 3 supplies neither a roughness nor a thickness image.
    """
    base = _tga(mount, maps["diffusemap"], usage=1)
    normal = _bump(mount, maps["bumpmap"]) if "bumpmap" in maps else Image.new("RGB", (1, 1), (128, 128, 255))
    spec = _tga(mount, maps["specularmap"], usage=0) if "specularmap" in maps else Image.new("RGB", (1, 1))
    w, h = size = tuple(map(max, zip(base.size, normal.size, spec.size)))
    def colour(img, role):
        stage = next(_stages(body, role), "")
        rgb = _tinted(img.resize(size, Image.Resampling.BILINEAR), stage)
        curve = re.search(r"\brgb\s+(\w+)\s*\[", stage)
        if curve:
            # The skin program has a dynamic emission gain but no diffuse gain.
            rgb *= np.mean(tables[curve[1]])
            row["notes"].append(f"{role} uses the cycle mean of {curve[1]}.")
        return _pixels(rgb)

    albedo, reflection = colour(base, "diffusemap"), colour(spec, "specularmap")
    xy = np.asarray(normal.resize(size, Image.Resampling.BILINEAR))
    grey = np.asarray(reflection.convert("L", (.2126, .7152, .0722, 0)))
    organic = bool(re.search(r"\bflesh\b", body)) or shader.lower() in _ARM_SHADERS
    planes = np.zeros((3, h, w, 4), np.uint8)
    planes[0, ..., :3] = np.asarray(albedo)
    planes[0, ..., 3], planes[1, ..., 3] = xy[..., 0], xy[..., 1]
    planes[1, ..., 1] = grey
    if organic:
        planes[1, ..., 0] = planes[2, ..., 1] = 255 - grey
    planes[2, ..., 2] = 255
    cut = re.search(r"\balphatest\s+([\d.]+)", body)
    if cut:
        alpha = np.asarray(base.getchannel("A").resize(size))
        planes[2, ..., 2] = (alpha >= float(cut[1])*255) * 255
    gloss = _smoothness() * (.75 if organic else 1.) + grey.astype(np.float32)/1020
    planes[2, ..., 3] = np.rint(255 * np.clip(gloss, 0, 1))
    row.update(size=size, flesh=organic, gloss=[int(planes[2,...,3].min()), int(planes[2,...,3].max())],
               cutout=bool(cut), planes_sha256=sha256(planes).hexdigest())
    return planes


class _SkinBoard:
    """Pack wrapping material rectangles on whole pages with repeat gutters."""
    def __init__(self, folder, prefix):
        self.folder = folder
        self.family = "virtual-textures/" + prefix + "actors"
        self.tiles = {}
        self.x = self.y = self.bottom = 0

    def add(self, planes, digest):
        if digest not in self.tiles:
            h, w = planes.shape[1:3]
            cols, rows = (1 + (n + 2*mega2.BORDER - 1)//mega2.PAGE for n in (w, h))
            if self.x + cols > mega2.SQ_PAGES:
                self.x, self.y = 0, self.bottom
            if self.y + rows > mega2.SQ_PAGES:
                raise ValueError("Actor material layout exceeds one virtual-texture square")
            self.tiles[digest] = self.x, self.y, cols, rows, planes
            self.x += cols
            self.bottom = max(self.bottom, self.y + rows)
        x, y, cols, rows, pixels = self.tiles[digest]
        h, w = pixels.shape[1:3]
        ox, oy = (cols*mega2.PAGE-w)//2, (rows*mega2.PAGE-h)//2
        return [v / mega2.TEXELS for v in (w, h, x*mega2.PAGE + ox, y*mega2.PAGE + oy)]

    def write(self):
        if not self.tiles:
            return
        cells = {}
        def frames():
            axis = np.arange(mega2.FULL) - mega2.BORDER
            for x, y, cols, rows, tile in self.tiles.values():
                h, w = tile.shape[1:3]
                for j in range(rows):
                    v = (axis + j*mega2.PAGE - (rows*mega2.PAGE-h)//2) % h
                    for i in range(cols):
                        u = (axis + i*mega2.PAGE - (cols*mega2.PAGE-w)//2) % w
                        yield tile[:, v[:, None], u[None, :]]

        for x, y, cols, rows, _ in self.tiles.values():
            for j in range(rows):
                for i in range(cols):
                    cells[0, x+i, y+j] = len(cells)
        occupied = {(x, y) for _, x, y in cells}
        for level in range(1, mega2.LEVELS):
            occupied = {(x//2, y//2) for x,y in occupied}
            for x, y in sorted(occupied):
                cells[level, x, y] = len(cells)

        def encode(frame):
            for quality in range(30, 255, 2):
                try:
                    return page.with_cover(page.planes_to_page(frame, q=quality), frame[2, ..., 2] >= 128)
                except ValueError:
                    if quality == 254:
                        raise
        dest = self.folder / (self.family + "_sq1.mega2")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(max_workers=8) as pool:
            mega2.bake_member_stream(dest, 1, cells, board._ordered(pool, encode, frames(), window=16))


def _skin_decl(mount, body, maps, folder, tables, row, atlas, shader=""):
    pixels = _skin_planes(mount, body, maps, tables, row, shader=shader)
    vm = atlas.add(pixels, row["planes_sha256"])
    row.update(family=atlas.family, mapping=vm)
    # Ordinary fallback images retain the two normal components independently.
    normal = np.dstack((pixels[0,...,3], pixels[1,...,3], np.full_like(pixels[0,...,3], 255), pixels[0,...,3]))
    fallback = {"diffusemap": np.dstack((pixels[0,...,:3], pixels[2,...,2])), "bumpmap": normal,
                "specularmap": pixels[1,...,:3], "powermap": pixels[2,...,3]}
    textures = {k: _texture(folder, Image.fromarray(v), lossless=True) for k,v in fallback.items()}
    row["textures"] = textures
    layers = list(_glow_layers(mount, body, folder, tables))
    if len(layers) > 2:
        raise ValueError("Skin supports two independent emissive timing channels")
    row["additive"] = [p for paths, _, _ in layers for p in paths]
    keys = {}
    extra = ""
    gain = 1.
    if layers:
        _, rgb, pulse = layers[0]
        gain = max(1., float(rgb.max()))
        ref = _texture(folder, _pixels(rgb * (255/gain)), lossless=True)
        keys.update(ambientprogram='"snapmapplus/emissive/skinvmtr"', rgbemissivemap=f'"{ref}"',
                    rgbemissiveuv=skin.mapping_text((1, 1, 0, 0)))
        row["glow"] = ref
        extra = pulse.replace("factor\t", "bloommaskscale\t")
        if len(layers) > 1:
            _, rgb2, pulse2 = layers[1]
            second = _texture(folder, _pixels(np.sqrt(rgb2)*255), lossless=True)
            extra += _emission(second, add=True, pulse=pulse2.replace("temp1", "temp3").replace("temp2", "temp4"))
    if "gl_dst_alpha" in maps:
        extra += _glow(mount, body, maps, folder, tables, row["notes"], actor=True).replace("stageprogram", "addprogram")
    decl = skin.decl_text("", vm, atlas.family, "", "", kind="body", maps=textures,
                          surfacetype="surftype_flesh" if row["flesh"] else "surftype_metal",
                          sss="_white" if row["flesh"] else "_black", keys=keys,
                          emissive=bool(layers), bloomscale=gain)
    if layers:
        decl = re.sub(r"(?m)^bloommask\s+.*\n", "", decl)
        if layers[0][2]:
            decl = re.sub(r"(?m)^bloommaskscale\s+.*\n", "", decl)
    return decl.removesuffix("}\n") + extra + "}\n"


def _fade_overlay(decl):
    """Keep transparent cards in step with the skin's FX_RENDERPARM ramp.

    The basic programs read factor.x, including alpha for basicBlend.
    ca_fakelight multiplies its final colour by emissive.x instead.
    """
    def gain(match):
        expr = match[1]
        if expr == "1.000000":
            return "factor\tdeathfadeopacity"
        return f"temp5\t{expr}\nfactor\ttemp5 * deathfadeopacity"
    text = re.sub(r"(?m)^factor\s+([^\n]+)$", gain, decl)
    return text.replace("emissive\t{ 1, 0, 0, 0 }", "emissive\tdeathfadeopacity")


def write_materials(mount, shaders, folder, salt, *, pickups=(), weapons=(), world=False,
                    prefix="", screens=None):
    """Return author material stems, visibility windows and a serializable ledger.

    Salt is applied by the caller when writing the engine names into the meshes.
    """
    catalog, tables, unlit = _catalog(mount)
    atlas = _SkinBoard(folder, prefix) if world else None
    for shader, gui in (screens or {}).items():
        # Actor guiSurfs select their own GUI. Bake its visible initial window.
        source = read.uncomment(mount.text(gui))
        idle = re.search(r'(?is)\bwindowDef\s+Idle\s*\{[^{}]*?\bbackground\s+"([^"]+)"', source)
        if not idle:
            raise ValueError(f"Missing idle screen in {gui}")
        catalog[shader] = "{ blend add map " + idle[1] + " }"
    missing = sorted(s for s in shaders if s.lower() not in catalog)
    if missing:
        raise ValueError(f"Missing Doom 3 material declarations for {', '.join(missing)}")
    refs, report = _Bindings(), {}
    refs.overlays = {}
    if any("guisurf" in catalog[s.lower()] for s in shaders):
        if not weapons:
            weapons = [n[4:-4] for n in mount.names if n.startswith("def/weapon_") and n.endswith(".def")
                       and '"gui"' in mount.text(n).lower()]
        _screens(mount, weapons, catalog, tables, refs, folder)
    for shader in sorted(shaders):
        body = catalog[shader.lower()]
        # In DOOM 3, `if parm7` stages are corpse/item burn-away disintegration
        # masks (`*_dis.tga` / `global_dis.tga`); DOOM 2016 uses native death FX,
        # and keeping alphaTest on opaque weapons/skins disables motion vectors.
        body = re.sub(r"\{[^{}]*\bif\s+parm7\b[^{}]*\}", "", body)
        if world:
            # The Arch-vile hand light offsets its cycle by the spawn time.
            # Keep the entire waveform on the material clock.
            body = re.sub(r"\(\s*time\s*\+\s*parm4\s*\)(?=\s*\*\s*[\d.]+\s*\]\s*\})", "time", body)
        maps = _maps(body)
        if not maps and "alphatest" in body:
            if stage := re.search(r"\bmap\s+([^\s{}]+)", body):
                maps["diffusemap"] = stage[1]
        notes = []
        report[shader] = row = {"source": maps, "notes": notes}
        if "guisurf" in body:
            row["screens"] = {w: s[shader] for w, s in refs.screens.items() if shader in s}
            notes.append("The weapon screen combines its source background and pulse with live magazine digits.")
            if shader not in refs:
                raise ValueError(f"No Doom 3 weapon GUI supplies {shader}")
            continue
        stem = re.sub("[^a-z0-9_]+", "_", shader.lower()).strip("_")
        refs[shader] = row["material"] = "materials/surfaces/" + prefix + stem
        if world and "diffusemap" in maps:
            decl = _skin_decl(mount, body, maps, folder, tables, row, atlas, shader=shader)
            pickup = decl
        elif "diffusemap" in maps:
            textures = _lighting(mount, body, maps, folder, notes)
            stages = re.findall(r"\{([^{}]*\bif\s+parm(?:9|10|11)\b[^{}]*)\}", body)
            if len(stages) == 3 and not world:
                row["overlays"] = []
                for stage in sorted(stages, key=lambda s: int(re.search(r"parm(\d+)", s)[1])):
                    path = _maps("{" + stage + "}")["add"]
                    tex = _texture(folder, _tga(mount, path).convert("RGB"))
                    ref = refs[shader] + "_" + re.search(r"parm\d+", stage)[0]
                    pulse = _pulse(folder, tables, stage.replace(" [", "["))
                    _write(folder, ref + ".decl", "{\n" + _emission(tex, pulse=pulse) + TAIL + "}\n")
                    row["overlays"].append(ref)
                refs.overlays[shader] = row["overlays"]
            glow = (_texture(folder, _tga(mount, maps["add"]).convert("RGB"))
                    if "add" in maps and "overlays" not in row else None)
            row.update(textures=textures, glow=glow)
            if "rotate" in body:
                notes.append("The lit cutout keeps its initial UV rotation.")
            if "translucent" in body:
                notes.append("The lighted canister uses an opaque base and an additive glow.")
            decl = _lit(body, textures, glow, world)
            pickup = decl if world else _lit(body, textures, glow, True)
        elif {"filter", "gl_dst_color", "specularmap"} & maps.keys() and not ({"add", "gl_dst_alpha"} & maps.keys()):
            decl = "{\n" + _blend_stage(mount, maps, folder, notes, actor=world) + TAIL + "}\n"
            pickup = decl
        else:
            if "heathazewithmask" in body and "deform sprite" in body:
                refs.conditional[shader] = 0
                notes.append("Omit the camera-facing heat haze card on a skinned surface.")
                continue
            if not {"add", "gl_dst_alpha"} & maps.keys():
                raise ValueError(f"Unknown Doom 3 surface stages for {shader}")
            glow = _glow(mount, body, maps, folder, tables, notes, actor=world)
            if glow is None:
                # These are indexed cards. Drive their visibility by weapon
                # state instead of exposing them permanently at full intensity.
                timing = re.search(r"\bparm4\s*\)\s*\*\s*([\d.]+)", body)
                window = 1 / float(timing[1]) if timing else 0
                refs.conditional[shader] = row["flash_seconds"] = window
                image = _tga(mount, maps.get("add") or maps["gl_dst_alpha"]).convert("RGB")
                strip = re.search(r"\bscale\s+1\s*/\s*(\d+)", body)
                if strip:
                    cells = np.array_split(np.asarray(image), int(strip[1]), axis=1)
                    image = Image.fromarray(max(cells, key=lambda c: c.mean()))
                glow = _emission(_texture(folder, image))
                notes.append("Equipped weapon controls visibility. Strips use their brightest cell.")
            decl = "{\n" + glow + TAIL + "}\n"
            pickup = decl
        if world and ("stageprogram" in decl or "addprogram" in decl):
            decl = _fade_overlay(decl)
        _write(folder, refs[shader] + ".decl", decl)
        if not world and "diffusemap" in maps and "alphatest" in body:
            opaque_decl = _lit(re.sub(r"\balphatest\b[^\n;]*", "", body), textures, glow, False)
            row["opaque"] = opaque_ref(refs[shader])
            _write(folder, row["opaque"] + ".decl", opaque_decl)
        if shader in pickups:
            row["pickup"] = pickup_ref(refs[shader])
            if shader.lower() in unlit:
                row["pickup_skin"] = "skin_off"
                pickup = "{\n" + _emission("_black") + TAIL + "}\n"
            _write(folder, row["pickup"] + ".decl", pickup)
    if atlas:
        atlas.write()
    return refs, report
