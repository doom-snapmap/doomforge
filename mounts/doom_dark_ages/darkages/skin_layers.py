"""Bake the static UV0 material layers used by Dark Ages characteropaque."""

from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
import threading

import numpy as np

from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages.read.image import read_mip
from mounts.doom_dark_ages.darkages.read.presentation import edit


class MipCache:
    """Thread-safe bounded byte-budget LRU cache for decoded source RGBA mips."""

    def __init__(self, max_bytes: int = 256 * 1024 * 1024):
        self._max_bytes = max_bytes
        self._used = 0
        self._items: OrderedDict[tuple[str, int], np.ndarray] = OrderedDict()
        self._lock = threading.Lock()
        self._inflight: dict[tuple[str, int], threading.Event] = {}

    def get_or_load(self, key: tuple[str, int], loader) -> np.ndarray:
        while True:
            with self._lock:
                hit = self._items.get(key)
                if hit is not None:
                    self._items.move_to_end(key)
                    return hit
                wait = self._inflight.get(key)
                if wait is None:
                    wait = threading.Event()
                    self._inflight[key] = wait
                    break
            wait.wait()
        try:
            arr = loader()
            arr.setflags(write=False)
            with self._lock:
                self._items[key] = arr
                self._used += arr.nbytes
                while self._used > self._max_bytes and len(self._items) > 1:
                    _, evicted = self._items.popitem(last=False)
                    self._used -= evicted.nbytes
            return arr
        finally:
            with self._lock:
                ev = self._inflight.pop(key, None)
                if ev is not None:
                    ev.set()

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._used = 0


@dataclass(frozen=True)
class Detail:
    channel: int
    name: str
    layer_weight: float
    height_scale: float
    softness: float
    tiling: tuple
    height_tiling: tuple
    maps: tuple
    weights: tuple
    uv_set: int = 0


@dataclass(frozen=True)
class Blend:
    mask: object
    base_height: object
    height_scale: float
    mode: int
    layers: tuple
    unsupported: tuple = ()


def resolve(catalog, source, lookup):
    parms = source.get("Parms")
    if "MATERIAL_IS_MULTILAYER" not in unquote(source.scalar("Flags", default='""')).split():
        return None

    def image(node, slot, kind):
        name = unquote(node.scalar(slot, "filePath", default='""'))
        if not name or name.startswith("_"):
            return name
        return lookup(name, kind, unquote(node.scalar(slot, "options", "format", default='""')))

    fields = ("BaseBlendLayer", "SecondaryBlendLayer", "ThirdBlendLayer", "FourthBlendLayer")
    enabled = [(i, unquote(source.scalar(field, default='""')), float(parms.scalar(
        "multiblendlayerscale", "xyzw"[i], default="1"))) for i, field in enumerate(fields)]
    enabled = [(i, name, scale) for i, name, scale in enabled if name and scale]
    if not enabled:
        return None
    mask = image(parms, "layerblendmask", "blendmask")
    if mask in ("", "_black"):
        return None
    if isinstance(mask, str):
        if mask != "_white":
            raise ValueError(f"Unknown material blend mask {mask}")
        active = [True] * 4
    else:
        im = read_mip(catalog, catalog.find("image", mask.name), max(mask.size)).convert("RGBA")
        active = [hi > 0 for _, hi in im.getextrema()]
        if mask.fmt == 54:
            active[3] = False
    layers, unsupported = [], []
    for i, name, scale in enabled:
        def parm(name, default):
            return float(parms.scalar(name, "xyzw"[i], default=str(default)))
        if not active[i]:
            continue
        child = edit(catalog, "material2", name)
        node = child.find("RenderLayers", "item[0]", "parms")
        def child_parm(k, default):
            return float(child.scalar("Parms", k, default=str(default)))
        uv_set = int(round(parm("multiblenduvset", 0)))
        scroll = tuple(child_parm("surfacescroll"+k, 0) for k in "xy")
        if uv_set not in (0, 1) or any(scroll):
            unsupported.append((i, name, f"UV set {uv_set:g}, scroll {scroll}"))
            continue
        tile = parm("layerstilingfactor", 1)
        st = tile, parm("layerstilingfactor_nonuniformv", 0) or tile
        uv = tuple(t * child_parm("surfacetiling"+k, 1) for t, k in zip(st, "xy"))
        channels = ("normal", "smoothness", "albedo", "specular", "sss")
        weights = tuple(parm("multiblend"+k+"scale", 1) for k in channels)
        if parm("multiblendemissivescale", 1) and child_parm("surfaceemissivescale", 0):
            unsupported.append((i, name, "layer-specific emission color and scale"))
        slots = tuple((k, image(node, s, s)) for k, weight in zip(channels, weights) if weight
                      for s in ("sssmask" if k == "sss" else k,))
        layers.append(Detail(i, name, scale, parm("multiblendheightmapscale", 1), parm("multiblendsoftness", .25),
                             uv, st, (("heightmap", image(node, "heightmap", "heightmap")), *slots), weights, uv_set))
    if not layers and not unsupported:
        return None
    base = source.find("RenderLayers", "item[0]", "parms")
    return Blend(mask, image(base, "heightmap", "heightmap"), float(parms.scalar("blendheightmapscale", default="1")),
                 int(parms.scalar("multiblendsmoothnessblendmode", default="0")), tuple(layers), tuple(unsupported))


def smoothness(base, layer, mode):
    if mode == 0:
        return layer
    if mode == 1:
        return np.where(layer < .5, 2 * base * layer, 1 - 2 * (1-base) * (1-layer))
    if mode == 2:
        return 1 - (1-base) * (1-layer)
    if mode == 3:
        return base * layer
    raise ValueError(f"Unknown characteropaque smoothness mode {mode}")


def _normal(xy):
    xy = xy * (255/128) - 1
    z = np.sqrt(np.maximum(0, 1 - np.sum(xy * xy, axis=-1, keepdims=True)))
    return np.concatenate((xy, z), axis=-1)


def _reorient(base, detail):
    t, u = _normal(base), _normal(detail)
    t[..., 2] += 1
    u[..., :2] *= -1
    n = t * np.sum(t*u, axis=-1, keepdims=True) - u * t[..., 2:3]
    return n[..., :2] / np.maximum(1e-12, np.linalg.norm(n, axis=-1, keepdims=True)) * .5 + .5


_LINEAR = np.linspace(0, 1, 256, dtype=np.float32)
_SRGB = np.where(_LINEAR <= .04045, _LINEAR/12.92, ((_LINEAR + .055)/1.055)**2.4)


def _bytes(v):
    return np.rint(np.clip(v, 0, 1)*255).astype(np.uint8)


def _srgb(v):
    return np.where(v <= .0031308, 12.92*v, 1.055*np.maximum(0, v)**(1/2.4) - .055)


def rasterize_uv1(draws, width: int, height: int) -> np.ndarray | None:
    """Rasterize (UV0 -> UV1) across all triangles of `draws` into a (height, width, 2) float32 map.

    Returns None if no draw supplies secondary UVs (`uvs1`). Uncovered gutter texels are filled
    by iterative neighbor dilation so mip/seam sampling stays continuous.
    """
    valid = [d for d in draws if getattr(d, "uvs1", None) is not None and len(d.indices) >= 3]
    if not valid:
        return None
    uv1_map = np.zeros((height, width, 2), dtype=np.float32)
    filled = np.zeros((height, width), dtype=bool)
    for draw in valid:
        tris = np.asarray(draw.indices, dtype=np.intp).reshape(-1, 3)
        uv0_raw = np.asarray(draw.uvs, dtype=np.float32)[tris]
        # Translate each triangle by its integer tile base so boundary UVs at 1.0 stay at 1.0 instead of wrapping to 0.0
        tile_base = np.floor(uv0_raw.min(axis=1, keepdims=True))
        uv0 = uv0_raw - tile_base
        uv1 = np.asarray(draw.uvs1, dtype=np.float32)[tris]
        # Convert UV0 to pixel coordinates in [0, w) x [0, h)
        px = uv0[..., 0] * width - 0.5
        py = uv0[..., 1] * height - 0.5
        x0 = px[:, 0]; y0 = py[:, 0]
        x1 = px[:, 1]; y1 = py[:, 1]
        x2 = px[:, 2]; y2 = py[:, 2]
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        keep = np.abs(area) > 1e-6
        if not np.any(keep):
            continue
        x0, y0, x1, y1, x2, y2 = x0[keep], y0[keep], x1[keep], y1[keep], x2[keep], y2[keep]
        inv_area = 1.0 / area[keep]
        u1v = uv1[keep]
        xmin = np.clip(np.floor(np.minimum(np.minimum(x0, x1), x2)).astype(np.intp), 0, width - 1)
        xmax = np.clip(np.ceil(np.maximum(np.maximum(x0, x1), x2)).astype(np.intp), 0, width - 1)
        ymin = np.clip(np.floor(np.minimum(np.minimum(y0, y1), y2)).astype(np.intp), 0, height - 1)
        ymax = np.clip(np.ceil(np.maximum(np.maximum(y0, y1), y2)).astype(np.intp), 0, height - 1)
        for idx in range(len(x0)):
            xs = np.arange(xmin[idx], xmax[idx] + 1, dtype=np.float32)
            ys = np.arange(ymin[idx], ymax[idx] + 1, dtype=np.float32)
            gx, gy = np.meshgrid(xs, ys)
            ia = inv_area[idx]
            w0 = ((x1[idx] - gx) * (y2[idx] - gy) - (x2[idx] - gx) * (y1[idx] - gy)) * ia
            w1 = ((x2[idx] - gx) * (y0[idx] - gy) - (x0[idx] - gx) * (y2[idx] - gy)) * ia
            w2 = 1.0 - w0 - w1
            inside = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
            if not np.any(inside):
                continue
            iy, ix = np.nonzero(inside)
            py_i = ymin[idx] + iy
            px_i = xmin[idx] + ix
            a, b, c = w0[inside], w1[inside], w2[inside]
            uv1_map[py_i, px_i, 0] = a * u1v[idx, 0, 0] + b * u1v[idx, 1, 0] + c * u1v[idx, 2, 0]
            uv1_map[py_i, px_i, 1] = a * u1v[idx, 0, 1] + b * u1v[idx, 1, 1] + c * u1v[idx, 2, 1]
            filled[py_i, px_i] = True
    if not np.any(filled):
        return None
    # Dilate 6 pixels outward so seam/border texels inherit valid UV1 coordinates.
    for _ in range(6):
        if np.all(filled):
            break
        missing = ~filled
        acc = np.zeros_like(uv1_map)
        cnt = np.zeros((height, width), dtype=np.float32)
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            ys = slice(max(0, dy), height + min(0, dy))
            xs = slice(max(0, dx), width + min(0, dx))
            yd = slice(max(0, -dy), height + min(0, -dy))
            xd = slice(max(0, -dx), width + min(0, -dx))
            m = filled[ys, xs] & missing[yd, xd]
            if np.any(m):
                acc[yd, xd][m] += uv1_map[ys, xs][m]
                cnt[yd, xd][m] += 1.0
        grow = cnt > 0
        if not np.any(grow):
            break
        uv1_map[grow] = acc[grow] / cnt[grow, None]
        filled[grow] = True
    if not np.all(filled):
        # Fill remaining unreachable gutter with fallback UV0 grid so sampling is always finite.
        yy, xx = np.mgrid[0:height, 0:width]
        uv1_map[~filled, 0] = (xx[~filled].astype(np.float32) + 0.5) / width
        uv1_map[~filled, 1] = (yy[~filled].astype(np.float32) + 0.5) / height
    return uv1_map


def bake(catalog, planes, blend, *, mip_cache: MipCache | None = None, uv1_map: np.ndarray | None = None):
    if not blend.layers:
        return
    h, w = planes.shape[1:3]
    u = (np.arange(w, dtype=np.float32) + .5) / w
    constants = {"_white": (1,1,1,1), "_black": (0,0,0,1), "_flat": (.5,.5,1,1)}

    def _decode_mip(src, level):
        im = read_mip(catalog, catalog.find("image", src.name), max(1, max(src.size) >> level)).convert("RGBA")
        rgba = np.asarray(im)
        if src.fmt == 54:
            rgba = rgba.copy()
            rgba[..., 3] = 0
        return rgba

    local_mips = {}
    if mip_cache is not None:
        def pixels(src, level):
            return mip_cache.get_or_load((src.name, level), lambda: _decode_mip(src, level))
    else:
        def pixels(src, level):
            key = (src.name, level)
            arr = local_mips.get(key)
            if arr is None:
                arr = _decode_mip(src, level)
                local_mips[key] = arr
            return arr

    def _axis(values, repeat, length):
        at = (values * repeat % 1) * length - .5
        lo = np.floor(at).astype(np.intp)
        return lo % length, (lo + 1) % length, (at - lo).astype(np.float32)

    plan_cache = {}

    def _prep(src, tiling, ch_slice, is_srgb):
        key = (src.name, tiling, ch_slice, is_srgb)
        hit = plan_cache.get(key)
        if hit is not None:
            return hit
        ratio = max(abs(tiling[0]) * src.size[0] / w, abs(tiling[1]) * src.size[1] / h, 1)
        lod = min(np.log2(ratio), int(np.log2(max(src.size))))
        lut = _SRGB if is_srgb else _LINEAR

        def prep_level(level):
            tex = pixels(src, level)
            sub = tex[:, :, ch_slice]
            if sub.shape[0] == 1 and sub.shape[1] == 1:
                return ("const", lut[sub[0, 0]].reshape(1, 1, -1))
            sub_f = lut[sub]
            x0, x1, fx = _axis(u, tiling[0], sub.shape[1])
            fx3 = fx[None, :, None]
            no_fx = bool(not np.any(fx))
            if sub_f.shape[0] <= max(h // 2, 512):
                sub_x = sub_f[:, x0] if no_fx else sub_f[:, x0] * (1.0 - fx3) + sub_f[:, x1] * fx3
                return ("xrow", np.ascontiguousarray(sub_x, dtype=np.float32))
            return ("tex", sub_f, x0, x1, fx3, 1.0 - fx3, no_fx)

        lvl = int(lod)
        frac = float(lod % 1)
        p0 = prep_level(lvl)
        p1 = None if frac < 1e-5 else prep_level(lvl + 1)
        hit = (p0, p1, np.float32(frac))
        plan_cache[key] = hit
        return hit

    def sample(src, tiling, ch_slice, srgb_ok, v, uv_strip=None):
        if isinstance(src, str):
            return np.array(constants[src], np.float32)[ch_slice]
        is_srgb = bool(srgb_ok and src.fmt in (33, 34, 35))
        if uv_strip is not None:
            lut = _SRGB if is_srgb else _LINEAR
            ratio = max(abs(tiling[0]) * src.size[0] / w, abs(tiling[1]) * src.size[1] / h, 1)
            lod = min(int(np.log2(ratio)), int(np.log2(max(src.size))))
            sub = pixels(src, lod)[:, :, ch_slice]
            if sub.shape[0] == 1 and sub.shape[1] == 1:
                return lut[sub[0, 0]].reshape(1, 1, -1)
            sub_f = lut[sub]
            th, tw = sub_f.shape[:2]
            ux = (uv_strip[..., 0] * tiling[0] % 1.0) * tw - 0.5
            vy = (uv_strip[..., 1] * tiling[1] % 1.0) * th - 0.5
            x0 = np.floor(ux).astype(np.intp); fx = (ux - x0)[..., None]
            y0 = np.floor(vy).astype(np.intp); fy = (vy - y0)[..., None]
            x0m, x1m = x0 % tw, (x0 + 1) % tw
            y0m, y1m = y0 % th, (y0 + 1) % th
            c00 = sub_f[y0m, x0m]; c10 = sub_f[y0m, x1m]
            c01 = sub_f[y1m, x0m]; c11 = sub_f[y1m, x1m]
            return (c00 * (1.0 - fx) + c10 * fx) * (1.0 - fy) + (c01 * (1.0 - fx) + c11 * fx) * fy
        p0, p1, frac = _prep(src, tiling, ch_slice, is_srgb)

        def eval_p(p):
            kind = p[0]
            if kind == "const":
                return p[1]
            if kind == "xrow":
                sub_x = p[1]
                y0, y1, fy = _axis(v, tiling[1], sub_x.shape[0])
                a0 = sub_x[y0]
                if not np.any(fy):
                    return a0
                fy3 = fy[:, None, None]
                return a0 * (1.0 - fy3) + sub_x[y1] * fy3
            _, sub_f, x0, x1, fx3, fx1, no_fx = p
            y0, y1, fy = _axis(v, tiling[1], sub_f.shape[0])
            r0 = sub_f[y0]
            a0 = r0[:, x0] if no_fx else r0[:, x0] * fx1 + r0[:, x1] * fx3
            if not np.any(fy):
                return a0
            fy3 = fy[:, None, None]
            r1 = sub_f[y1]
            a1 = r1[:, x0] if no_fx else r1[:, x0] * fx1 + r1[:, x1] * fx3
            return a0 * (1.0 - fy3) + a1 * fy3

        a = eval_p(p0)
        return a if p1 is None else a + (eval_p(p1) - a) * frac

    for y in range(0, h, 48):
        strip = planes[:, y:y+48]
        rows = strip.shape[1]
        v = (np.arange(y, y+rows, dtype=np.float32) + .5) / h
        uv1_strip = uv1_map[y:y+rows] if uv1_map is not None else None
        base = _LINEAR[np.stack((strip[0, ..., 3], strip[1, ..., 3]), axis=-1)]
        detail = np.full_like(base, .5)
        rough = _LINEAR[strip[2, ..., 3:4]]
        hb = (sample(blend.base_height, (1, 1), slice(0, 1), True, v) - 127/255) * blend.height_scale
        for layer in blend.layers:
            sources = dict(layer.maps)
            c = layer.channel
            mask = np.minimum(1, sample(blend.mask, (1, 1), slice(c, c + 1), c < 3, v) * layer.layer_weight)
            if not np.any(mask):
                continue
            ls = uv1_strip if layer.uv_set == 1 else None
            hi = (sample(sources["heightmap"], layer.height_tiling, slice(0, 1), True, v, ls) - 127/255) * layer.height_scale
            t = np.clip((hi - hb + 2*mask - 1) / max(layer.softness, 1e-6), -1, 1) * .5 + .5
            edge = np.clip((abs(.5-mask)-.4)/.1, 0, 1)
            t = np.where(((mask < .1) & (t > mask)) | ((mask > .9) & (t < mask)), t + (mask-t)*edge, t)
            t = np.where(mask > 0, t, 0)
            normal, smooth, color, spec, sss = layer.weights
            if normal:
                detail += (sample(sources["normal"], layer.tiling, slice(0, 2), True, v, ls) - detail) * (t*normal)
            if smooth:
                gloss = sample(sources["smoothness"], layer.tiling, slice(0, 1), True, v, ls)
                rough += (smoothness(rough, gloss, blend.mode) - rough) * (t*smooth)
            if color:
                dst = _SRGB[strip[0,...,:3]]
                strip[0,...,:3] = _bytes(_srgb(dst + (sample(sources["albedo"], layer.tiling, slice(0, 3), True, v, ls)-dst)*(t*color)))
            if spec:
                dst = _SRGB[strip[1,...,1:2]]
                rgb = sample(sources["specular"], layer.tiling, slice(0, 3), True, v, ls)
                lum = rgb @ np.array([.2126,.7152,.0722], np.float32)
                strip[1,...,1:2] = _bytes(_srgb(dst + (lum[...,None]-dst)*(t*spec)))
            if sss:
                dst = _SRGB[strip[2,...,1:2]]
                skin = sample(sources["sss"], layer.tiling, slice(0, 3), True, v, ls).max(axis=-1,keepdims=True)
                strip[1,...,0] = strip[2,...,1] = _bytes(_srgb(dst+(skin-dst)*(t*sss)))[...,0]
        xy = _bytes(_reorient(base, detail))
        strip[0,...,3], strip[1,...,3] = xy[...,0], xy[...,1]
        strip[2,...,3:4] = _bytes(rough)
