"""T4 map material bindings and static sky capture from the authored sky model."""
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

from mounts.sdk.core.world import Look, Sky
from mounts.sdk.doom2016.world.lighting import directions
from .material import material_images
from .read.iwi import parse_iwi, parse_iwi_cubemap
from .read.material import read_material


def _color(data):
    return next(t["image"] for t in data["textures"] if t.get("name") == "colorMap")


def _image(mount, name):
    return parse_iwi(mount.read(f"images/{name}.iwi")).rgba()


def _sky_layer(rays, draw, image):
    """Intersect cube rays with a sky layer at time zero, nearest hit per ray.

    Invert the three homogeneous corner directions to get perspective-correct
    barycentric coordinates. Only visit faces that can see this triangle.
    """
    pixels = np.zeros((len(rays), 4), np.float32)
    depth = np.zeros(len(rays))
    for tri in draw.faces:
        xyz = draw.positions[tri].astype(float)
        if abs(np.linalg.det(xyz)) < 1.e-7:
            continue
        axis = xyz.mean(0)
        radius = np.linalg.norm(xyz-axis, axis=1).max()
        distance = np.linalg.norm(axis)
        limit = np.sqrt(max(0, distance**2-radius**2)) if distance > radius else -distance
        region = np.flatnonzero(np.einsum("ij,j->i", rays, axis) >= limit-1.e-5)
        weights = rays[region] @ np.linalg.inv(xyz)
        hit = (weights >= -1.e-8).all(1)
        idx = region[hit]
        inv = weights[hit].sum(1)
        keep = inv > depth[idx]
        idx = idx[keep]
        depth[idx] = inv[keep]
        uv = weights[hit][keep] @ draw.uv[tri] / inv[keep, None]
        uv_f = uv.astype(np.float32)
        for k in range(0, len(idx), 16384):
            pixels[idx[k:k+16384]] = _sample(image, uv_f[k:k+16384, None, :])[:, 0, :]
    return pixels, depth > 0


def _deblock_rgba(arr, sigma_color=11.0, sigma_space=3.5):
    """Smooth 4x4 5:6:5 DXT1/DXT5 sky block stair-steps in float32 while preserving sharp moon edges."""
    f = np.asarray(arr, dtype=np.float32)
    rgb = cv2.bilateralFilter(f[:, :, :3], d=7, sigmaColor=sigma_color, sigmaSpace=sigma_space)
    if f.shape[2] == 4 and (f[:, :, 3].min() < 254.5):
        alpha = cv2.bilateralFilter(f[:, :, 3], d=7, sigmaColor=sigma_color, sigmaSpace=sigma_space)
        return np.dstack((rgb, alpha))
    alpha = np.full(f.shape[:2] + (1,), 255.0, dtype=np.float32) if f.shape[2] < 4 else f[:, :, 3:4]
    return np.concatenate((rgb, alpha), axis=2)


def _dither_u8(arr_f32):
    rng = np.random.default_rng(0x534B5934)
    dither = (rng.random(arr_f32.shape, dtype=np.float32) - rng.random(arr_f32.shape, dtype=np.float32)) * 0.5
    out = np.clip(np.rint(arr_f32 + dither), 0.0, 255.0).astype("u1")
    out[..., 3] = 255
    return out


def sky(world, mount, roots, load):
    gfx = world.gfx
    names = {gfx.materials[i] for i in gfx.sky_surfaces}
    if len(names) != 1:
        raise ValueError(f"Expected one T4 sky material, found {names}")
    name, = names
    data = read_material(roots, name)
    if _color(data) != gfx.sky or "sky" not in data["techniqueSet"]:
        raise ValueError(f"Unmatched sky sampler for {name}")
    cube = parse_iwi_cubemap(mount.read(f"images/{gfx.sky}.iwi"))
    model = world.entities[0].get("skyboxmodel")
    if not model:
        return Sky(name, {k: _dither_u8(_deblock_rgba(np.asarray(v.rgba()))) for k, v in cube.items()})
    side = max(1024, cube["px"].width)
    rays = np.concatenate(list(directions(side))).reshape(-1, 3)
    base_faces = []
    for v in cube.values():
        deblocked = _deblock_rgba(np.asarray(v.rgba()))
        if deblocked.shape[0] != side or deblocked.shape[1] != side:
            deblocked = cv2.resize(deblocked, (side, side), interpolation=cv2.INTER_CUBIC)
        base_faces.append(deblocked)
    base = np.concatenate(base_faces).reshape(-1, 4).astype(np.float32)
    for draw in load(model):
        data = read_material(roots, draw.material)
        raw_img = _deblock_rgba(np.asarray(_image(mount, _color(data))))
        tint = _color_tint(data)
        if tint is not None and not np.allclose(tint, 1.0):
            raw_img = np.clip(raw_img * tint, 0.0, 255.0)
        pixels, hit = _sky_layer(rays, draw, raw_img)
        if not hit.any():
            continue
        state = data["stateBits"][0]
        src = pixels[hit]
        src_mode = state.get("srcBlendRgb", "one")
        dst_mode = state.get("dstBlendRgb", "zero")
        alpha = src[:, 3:4] / 255.0
        if src_mode == "srcalpha":
            s_rgb = src[:, :3] * alpha
        elif src_mode == "zero":
            s_rgb = np.zeros_like(src[:, :3])
        else:
            s_rgb = src[:, :3]
        if dst_mode == "invsrcalpha":
            d_rgb = base[hit, :3] * (1.0 - alpha)
        elif dst_mode == "one":
            d_rgb = base[hit, :3]
        else:
            d_rgb = np.zeros_like(base[hit, :3])
        base[hit, :3] = s_rgb + d_rgb
    base[:, 3] = 255.0
    faces = _dither_u8(base.reshape(6, side, side, 4))
    return Sky(name, dict(zip(cube, faces, strict=True)))


def _primary_state(data):
    states = data.get("stateBits", ())
    entry = data.get("stateBitsEntry", ())
    for slot in (4, 8, 5, 36, 43, 49, 0, 1):
        if slot < len(entry) and 0 <= entry[slot] < len(states):
            sb = states[entry[slot]]
            if not sb.get("polymodeLine") and sb.get("polygonOffset") != "offsetShadowmap":
                return sb
    for sb in states:
        if not sb.get("polymodeLine") and sb.get("polygonOffset") != "offsetShadowmap":
            return sb
    return states[0] if states else {}


def classify_material(data):
    sb = _primary_state(data)
    twosided = sb.get("cullFace") == "none"
    tech = str(data.get("techniqueSet") or "")
    if sb.get("alphaTest") == "ge128" or tech == "mc_treecanopy":
        return "opaque", True, twosided
    if sb.get("dstBlendRgb") == "invsrcalpha":
        return "alpha", False, twosided
    if sb.get("dstBlendRgb") == "one" and not sb.get("depthWrite", True):
        return "add", False, twosided
    return "opaque", False, twosided


def is_coplanar_decal(name, data, blend):
    return data.get("cameraRegion") == "decal" or (blend == "alpha" and not name.startswith("mc/"))


def _color_tint(data, suffix=""):
    target = "colorTint" + suffix
    for c in data.get("constants", ()):
        if c.get("name") == target and len(c.get("literal", ())) == 4:
            return np.asarray(c["literal"], dtype=np.float32)
    return None


def _apply_tint(rgba_arr, tint):
    if tint is None or np.allclose(tint, 1.0):
        return rgba_arr
    return np.rint(np.clip(rgba_arr.astype(np.float32) * tint, 0.0, 255.0)).astype("u1")


def _water_constant(data, prefix):
    for c in data.get("constants", ()):
        key = c.get("name") or c.get("nameFragment") or ""
        if key.startswith(prefix) and len(c.get("literal", ())) >= 3:
            return np.asarray(c["literal"], dtype=np.float32)
    return None


def _water_look(name, data, images):
    wc = _water_constant(data, "waterColor")
    wg = _water_constant(data, "waterGround")
    c_surf = wc[:3] if wc is not None else np.array([0.24, 0.27, 0.19], dtype=np.float32)
    c_ground = wg[:3] if wg is not None else c_surf * 0.75
    mix = float(np.clip(wc[3], 0.25, 0.85)) if wc is not None and len(wc) >= 4 else 0.5
    rgb = np.clip((mix * c_surf + (1.0 - mix) * c_ground) * 0.78 * 255.0, 12.0, 220.0)
    normal = np.array(images["bumpmap"])
    h, w = max(64, normal.shape[0]), max(64, normal.shape[1])
    if normal.shape[:2] != (h, w):
        normal = np.asarray(Image.fromarray(normal).resize((w, h), Image.Resampling.BILINEAR))
    albedo = np.empty((h, w, 4), dtype=np.uint8)
    albedo[:, :, :3] = np.rint(rgb).astype(np.uint8)
    albedo[:, :, 3] = 255
    specular = np.full((h, w, 3), 56, dtype=np.uint8)
    return Look(name, albedo, normal, specular, None, 0.92, False, "opaque", False)


def looks(names, mount, roots):
    for name in sorted(names):
        data = read_material(roots, name)
        tech = data["techniqueSet"]
        images = material_images(data, mount)
        if tech == "wc_water" or (_color(data) == "case64blue" and _water_constant(data, "waterColor") is not None):
            yield _water_look(name, data, images)
            continue
        albedo = images["diffusemap"].convert("RGBA")
        blend, cutout, twosided = classify_material(data)
        if (cutout or blend != "opaque") and not _color(data).startswith("$"):
            albedo = _image(mount, _color(data))
        albedo_arr = _apply_tint(np.array(albedo), _color_tint(data))
        glow = (albedo_arr[:, :, :3].astype("f")/255.)**2 if "unlit" in tech else None
        sampler = next((t.get("samplerState", {}) for t in data.get("textures", ()) if t.get("name") == "colorMap"), {})
        yield Look(name, albedo_arr, np.array(images["bumpmap"]), np.array(images["specularmap"]),
                   glow, float(np.asarray(images["powermap"]).mean()/255), cutout, blend, twosided,
                   clamp_u=bool(sampler.get("clampU")), clamp_v=bool(sampler.get("clampV")))


def _charts(triangles, bounds):
    """Pack per-triangle charts by height. Reserve a three-texel gutter.

    The two short sides meet at the chart origin. Spend most of the texels
    on the playable interior, giving vertical walls higher texel density than
    sprawling exterior ground while capping total atlas dimensions cleanly.
    """
    edges = np.linalg.norm(triangles-np.roll(triangles, 1, axis=1), axis=2)
    origin = (edges.argmax(1)+1) % 3
    axes = (origin[:, None]+[1, 0]) % 3
    nrm = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    is_wall = np.abs(nrm[:, 2]) < 0.75 * np.maximum(1.e-6, np.linalg.norm(nrm, axis=1))
    if bounds:
        near = ((triangles.max(1) >= np.subtract(bounds[:3], 64)).all(1)
                & (triangles.min(1) <= np.add(bounds[3:], 64)).all(1))
        density = np.where(near, np.where(is_wall, 3.2, 1.8), 0.45)
        cap = np.where(near, np.where(is_wall, 1024, 512), 256)
    else:
        density = np.where(is_wall, 2.4, 1.4)
        cap = np.where(is_wall, 1024, 512)
    raw_dims = np.ceil(np.take_along_axis(edges, axes, axis=1) * density[:, None]).astype(int)
    dims = np.minimum(np.maximum(raw_dims, 8), cap[:, None])

    def pack(d_arr):
        w_target = max(int(d_arr[:, 0].max()) + 6, int(np.ceil(np.sqrt((d_arr + 6).astype(np.int64).prod(1).sum()))))
        out_xy = np.empty_like(d_arr)
        cx = cy = cbot = 0
        for idx in np.argsort(-d_arr[:, 1], kind="stable"):
            cw, ch = d_arr[idx] + 6
            if cx + cw > w_target:
                cx, cy = 0, cbot
            out_xy[idx] = cx, cy
            cx += cw
            cbot = max(cbot, int(cy + ch))
        return w_target, cbot, out_xy

    width, bottom, xy = pack(dims)
    if max(width, bottom) > 4096:
        shrink = 4000.0 / float(max(width, bottom))
        dims = np.maximum(8, np.floor(dims * shrink).astype(int))
        width, bottom, xy = pack(dims)
    # The fallback texture and the tiled VT share these normalized UVs.
    extent = (np.array((width, bottom))+3)//4*4
    corners = (np.arange(3)-origin[:, None]) % 3
    uv = (xy[:, None]+3 + np.array([[0, 0], [1, 0], [0, 1]])[corners]*dims[:, None])/extent
    return extent, xy, dims, origin, uv


def _sample(image, uv):
    pixels = uv*np.array(image.shape[1::-1], "f")-.5
    return cv2.remap(image, pixels, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)


def _paint(images, corners, dims, alpha_blend=False, single_vertex_alpha=False):
    """Interpolate each layer in its own UV frame.

    Opaque r0c0 blends weight overlay layers 1..3 by G, B and A over an opaque base.
    Translucent b0c0 decal blends weight layer 0 by R (or A on single-layer decals)
    and overlay layers 1..3 by G, B and A in premultiplied alpha space.
    """
    w, h = dims
    v, u = (np.mgrid[:h+6, :w+6].astype("f")-2.5)/np.array([h, w], "f")[:, None, None]
    weights = np.stack((1-u-v, u, v), axis=2)
    samples = weights @ corners
    if not alpha_blend:
        for layer, (rgba, normal, spec) in enumerate(images):
            uv = samples[:, :, layer*2:layer*2+2]
            color = _sample(rgba, uv)
            values = np.concatenate((color, _sample(normal, uv), _sample(spec, uv)), axis=2).astype("f")
            if not layer:
                result = values
                continue
            alpha = color[:, :, 3] * samples[:, :, -4+layer].clip(0, 1) / 255
            result[:, :, 3] += (255-result[:, :, 3])*alpha
            values[:, :, 3] = result[:, :, 3]
            result += (values-result)*alpha[:, :, None]
        return result.round().astype("u1")

    premult_rgb = np.zeros((h+6, w+6, 3), np.float32)
    premult_aux = np.zeros((h+6, w+6, 6), np.float32)
    out_a = np.zeros((h+6, w+6), np.float32)
    for layer, (rgba, normal, spec) in enumerate(images):
        uv = samples[:, :, layer*2:layer*2+2]
        color = _sample(rgba, uv).astype(np.float32)
        aux = np.concatenate((_sample(normal, uv), _sample(spec, uv)), axis=2).astype(np.float32)
        vw = samples[:, :, -1 if single_vertex_alpha else -4+layer].clip(0.0, 1.0)
        ak = (color[:, :, 3] / 255.0) * vw
        keep = 1.0 - ak[:, :, None]
        premult_rgb = premult_rgb * keep + color[:, :, :3] * ak[:, :, None]
        premult_aux = premult_aux * keep + aux * ak[:, :, None]
        out_a = out_a + (1.0 - out_a) * ak
    denom = np.maximum(out_a[:, :, None], 1.e-5)
    active = out_a[:, :, None] > 1.e-5
    rgb = np.where(active, premult_rgb / denom, 0.0)
    default_aux = np.array([128., 128., 0., 0., 0., 0.], dtype=np.float32)
    aux_out = np.where(active, premult_aux / denom, default_aux)
    out = np.concatenate((rgb, (out_a * 255.0)[:, :, None], aux_out), axis=2)
    return np.clip(np.rint(out), 0, 255).astype("u1")


def bake_layers(gfx, draws, mount, roots, bounds):
    """Flatten generated T4 blends and vertex-faded decals into single-UV native looks.

    Each layered vertex starts with extra float2 UV pairs, followed by
    optional packed vectors. Draws sharing a vertex window reuse its offset.
    Keep the original tangent basis when remapping a chart.
    """
    groups = defaultdict(list)
    windows = {}
    vertex_faded = set()
    for s in draws:
        if not s.material.startswith("*") and (s.colors[:, 3] < 255).any():
            blend, *_ = classify_material(read_material(roots, s.material))
            if blend == "alpha":
                vertex_faded.add(s.material)
    for i, (s, row) in enumerate(zip(draws, gfx.surfaces, strict=True)):
        if s.material.startswith("*"):
            groups[s.material].append(i)
            windows[int(row["layer"])] = int(row["count"])
        elif s.material in vertex_faded:
            groups[s.material].append(i)
    starts = sorted(windows)
    strides = {}
    for a, b in zip(starts, starts[1:]+[len(gfx.layers)]):
        stride, remainder = divmod(b-a, windows[a])
        if a < 0 or remainder or stride % 4:
            raise ValueError("Invalid T4 layer window")
        strides[a] = stride

    @lru_cache(24)
    def image(key):
        return np.asarray(_image(mount, key))

    for key, indices in groups.items():
        multi = key.startswith("*")
        data = read_material(roots, "generated/_"+key[1:] if multi else key)
        maps = {t.get("name") or t["semantic"]+t["nameEnd"]: t["image"] for t in data["textures"]}
        layers = len(key.split("_")) if multi else 1
        images = []
        for layer in range(layers):
            suffix = str(layer or "")
            rgb = _apply_tint(image(maps["colorMap"+suffix]), _color_tint(data, suffix))
            n = maps.get("normalMap"+suffix, "$identitynormalmap")
            normal = (image(n)[:, :, [3, 1]].copy() if not n.startswith("$") else
                      np.full((1, 1, 2), 128, "u1"))
            spec = maps.get("specularMap"+suffix, "$black")
            images.append((rgb, normal, image(spec) if not spec.startswith("$") else np.zeros((1, 1, 4), "u1")))
        triangles = np.concatenate([draws[i].positions[draws[i].faces] for i in indices])
        extent, offsets, sizes, origins, uv = _charts(triangles, bounds)
        atlas = np.zeros((*extent[::-1], 10), "u1")
        blend, cutout, twosided = classify_material(data)
        alpha_blend = blend == "alpha"
        j = 0
        for i in indices:
            row, s = gfx.surfaces[i], draws[i]
            if multi:
                start, offset = int(row["start"]), int(row["layer"])
                ids = np.unique(gfx.indices[start:start+int(row["tris"])*3])
                extra = np.ndarray((int(row["count"]), 2*(layers-1)), "<f", gfx.layers, offset,
                                   strides=(strides[offset], 4))
                if strides[offset] < 8*(layers-1) or not np.isfinite(extra).all():
                    raise ValueError(f"Invalid layer UVs for {key}")
                corners = np.column_stack((s.uv, extra[ids], s.colors.astype("f")/255))
            else:
                corners = np.column_stack((s.uv, s.colors.astype("f")/255))
            end = j+len(s.faces)
            src = s.faces.ravel()
            draws[i] = replace(s, uv=uv[j:end].reshape(-1, 2), positions=s.positions[src],
                               faces=np.arange(len(src)).reshape(-1, 3), normals=s.normals[src],
                               tangents=s.tangents[src], tangent_signs=s.tangent_signs[src],
                               colors=np.full((len(src), 4), 255, "u1"),
                               irradiance=None if s.irradiance is None else s.irradiance[src])
            for face in s.faces:
                x, y = offsets[j]
                w, h = sizes[j]
                order = np.roll(face, -origins[j])
                atlas[y:y+h+6, x:x+w+6] = _paint(images, corners[order], sizes[j],
                                                 alpha_blend=alpha_blend, single_vertex_alpha=not multi)
                j += 1
        if not cutout and blend == "opaque":
            atlas[:, :, 3] = 255
        normal = np.empty((*extent[::-1], 3), "u1")
        normal[:, :, :2] = atlas[:, :, 4:6]
        xy = normal[:, :, :2].astype("f") / 127.5 - 1
        normal[:, :, 2] = 127.5*(1+np.sqrt(np.maximum(0, 1-(xy*xy).sum(2))))
        glow = (atlas[:, :, :3].astype("f")/255.)**2 if "unlit" in data["techniqueSet"] else None
        yield Look(key, atlas[:, :, :4].copy(), normal,
                   atlas[:, :, 6:9].copy(), glow, float(atlas[:, :, 9].mean()/255),
                   cutout=cutout, blend=blend, twosided=twosided)
