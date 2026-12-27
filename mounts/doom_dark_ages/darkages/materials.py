"""Bake the material pages reached by the source actor, its wounds and its gibs."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
import hashlib
from itertools import product
import json
import os
from pathlib import Path
import shutil

import numpy as np
from PIL import Image

from mounts.sdk.core import cachefs, paths
from mounts.sdk.core.decl.decltext import unquote
from mounts.doom_dark_ages.darkages import rgb_emission, skin_layers
from mounts.doom_dark_ages.darkages.gore import CAP_MATERIAL, layout
from mounts.doom_dark_ages.darkages.read.image import image_info, read_mip, read_mips
from mounts.doom_dark_ages.darkages.read.presentation import edit
from mounts.sdk.doom2016.vt import board, material, mega2, page


CHANNELS = {"albedo": "albedo", "normal": "normal", "specular": "specular", "smoothness": "smoothness",
            "sssmask": "sssmask", "cover": "cover", "bloommaskmap": "bloommask"}
EYE_CHANNELS = {"eyealbedomap": "albedo", "eyenormalmap": "normal", "eyespecularmap": "specular",
                "eyeouterlayersmoothnessmap": "smoothness", "eyesssmask": "sssmask", "eyeemissivemap": "bloommask"}
SRGB = {33, 34, 35}
P = mega2.PAGE
MARGIN = P // 2
_UNIT = np.arange(256) / 255.
_LINEAR = board._srgb_to_linear(np.arange(256))
_SRGB_BYTES = np.rint(255 * np.where(_UNIT <= .0031308, 12.92 * _UNIT, 1.055 * _UNIT ** (1 / 2.4) - .055)).astype("u1")


@dataclass(frozen=True)
class SourceImage:
    name: str
    logical_size: tuple
    size: tuple
    fmt: int


def _image(catalog, path, kind, fmt=""):
    prefix = path.casefold() + "$"
    tag = fmt.removeprefix("FMT_").lower().replace("_", "")
    asset = catalog.find("image", prefix + tag + "$streamed$mtlkind=" + kind) if tag else None
    asset = asset or catalog.find("image", prefix + "streamed$mtlkind=" + kind)
    if not asset:
        asset = catalog.find("image", prefix + tag + "$streamed") if tag else None
        asset = asset or catalog.find("image", prefix + "streamed")
    if not asset:
        matches = [a for (typ, name), a in catalog.assets.items() if typ == "image" and name.startswith(prefix)
                   and "mtlkind=" + kind in name.split("$")[1:]]
        if not matches:
            matches = [a for (typ, name), a in catalog.assets.items() if typ == "image" and name.startswith(prefix)]
        matches = [a for a in matches if tag in a.entry.name.lower().split("$")[1:]] or matches
        if len(matches) != 1:
            raise ValueError(f"Expected one mounted {kind} image for {path}, found {len(matches)}")
        asset = matches[0]
    logical, size, fmt = image_info(catalog, asset)
    return SourceImage(asset.entry.name, logical, size, fmt)


class Atlas(dict):
    """Every material maps to its tile. Equivalent images share one physical tile."""

    @property
    def receipt(self):
        images = {name: {kind: {"image": v.name, "authored": v.logical_size, "mounted": v.size}
                         for kind, v in maps.items()} for name, maps in self.maps.items()}
        owners = {tile: name for name, tile in self.owners.items()}
        blends = {name: {"mask": getattr(b.mask, "name", b.mask), "smoothness_mode": b.mode,
                         "source_only": b.unsupported,
                         "layers": [{"channel": d.channel, "material": d.name, "tiling": d.tiling,
                                     "maps": {k: getattr(v, "name", v) for k, v in d.maps}} for d in b.layers]}
                  for name, b in self.blends.items() if b}
        return {"images_by_owner": images, "material_owners": {name: owners[tile] for name, tile in self.items()},
                "physical_tiles": len(self.owners), "virtual_pages": len(self.cells), "baked_detail_layers": blends,
                "source_shader_inputs": self.source_terms, "standalone_materials": sorted(self.standalone)}


def _coverage(draw, tile, cap, bitmap):
    uv = draw.uvs[draw.indices.reshape(-1, 3)]
    if not np.isfinite(uv).all():
        raise ValueError(f"Nonfinite UVs in {draw.name}")
    def intervals(start, stop, size, offset):
        def page(coord):
            return np.floor((coord * size + offset + MARGIN) / P).astype(int)

        lo = start % 1.
        hi = stop - np.floor(start)
        first, last = page(lo), page(hi if cap else np.minimum(hi, 1.))
        all_faces = np.ones(len(lo), bool)
        if cap or not np.any(hi > 1):
            return [(all_faces, first, last)]
        wraps = hi > 1
        full = wraps & (hi - lo >= 1)
        split = wraps & ~full
        # A split interval has one literal 0.0 or 1.0 endpoint. Match the original
        # mixed-precision endpoint arithmetic at page boundaries.
        first[split] = page(lo[split].astype(float))
        first[full] = page(0.)
        last[wraps] = page(1.)
        ranges = [(all_faces, first, last)]
        if np.any(split):
            ranges.append((split, np.full(len(lo), page(0.)), page((hi - 1.).astype(float))))
        return ranges

    lower, upper = uv.min(axis=1), uv.max(axis=1)
    xs = intervals(lower[:, 0], upper[:, 0], tile.width, tile.left)
    ys = intervals(lower[:, 1], upper[:, 1], tile.height, tile.top)
    for (xm, x0, x1), (ym, y0, y1) in product(xs, ys):
        mask = xm & ym
        rects = np.column_stack((x0[mask], x1[mask], y0[mask], y1[mask]))
        for left, right, top, bottom in np.unique(rects, axis=0):
            bitmap[max(0, top-1):bottom+2, max(0, left-1):right+2] = True


def _passes(source):
    passes = source.get("Passes")
    return {p.key: unquote(p.scalar("prog", default='""')) for p in passes.children} if passes else {}


def _emission(source):
    color = tuple(float(source.scalar("Parms", "surfaceemissivecolor", k, default="1")) for k in "xyz")
    return color, float(source.scalar("Parms", "surfaceemissivescale", default="0"))


def _bloom_color(catalog, image, tint):
    mips = read_mips(catalog, catalog.find("image", image.name), max(image.size))
    lut = _LINEAR if image.fmt in SRGB else _UNIT
    energy = np.zeros(3)
    rgb_squared = intensity_squared = 0.
    direction, uniform = None, True
    # Measure the scalar fit at full resolution and check the authored hue on every sampled mip.
    for level, mip in enumerate(mips):
        pixels = mip.convert("RGB")
        for y in range(0, pixels.height, 64):
            stripe = np.asarray(pixels.crop((0, y, pixels.width, min(y + 64, pixels.height))))
            rgb = lut[stripe] * tint
            intensity = rgb.max(axis=2)
            if uniform and intensity.any():
                if direction is None:
                    brightest = rgb.reshape(-1, 3)[intensity.argmax()]
                    direction = brightest / brightest.max()
                uniform = np.allclose(rgb, intensity[:, :, None] * direction, rtol=1e-8, atol=1e-12)
            if not level:
                energy += np.einsum("hwc,hw->c", rgb, intensity)
                rgb_squared += np.einsum("hwc,hwc->", rgb, rgb)
                intensity_squared += np.einsum("hw,hw->", intensity, intensity)
        if not uniform:
            break
    if not rgb_squared:
        return tuple(direction) if direction is not None else tuple(tint), 0., uniform
    color = energy / energy.max()
    residual = rgb_squared - 2 * np.dot(color, energy) + np.dot(color, color) * intensity_squared
    return tuple(color), float(np.sqrt(max(0., residual) / rgb_squared)), uniform


def skin_shader(catalog, name):
    source = edit(catalog, "material2", name)
    if not source.find("RenderLayers", "item[0]", "parms", "albedo", "filePath"):
        return ("standalone", name)
    return (tuple(sorted(_passes(source).items())), unquote(source.scalar("sssProfile", default='""')), _emission(source))


def atlas(catalog, direct, caps=(), repeats=None):
    names = sorted({d.material for d in (*direct, *caps)})
    owners, all_maps, lights, dimensions, extents, owner_by_name = {}, {}, {}, {}, {}, {}
    cutoffs, blends, source_terms, separate, bloom_tints, rgb_images = {}, {}, {}, {}, {}, {}
    packed_materials = {draw.material for draw in caps}
    lookup = lru_cache(None)(lambda path, kind, fmt: _image(catalog, path, kind, fmt))
    bloom_color = lru_cache(None)(lambda image, tint: _bloom_color(catalog, image, tint))
    for name in names:
        source = edit(catalog, "material2", name)
        parms = source.find("RenderLayers", "item[0]", "parms")
        channel_map = CHANNELS
        if not parms or not parms.find("albedo", "filePath"):
            eye_parms = source.get("Parms")
            if name in packed_materials and eye_parms and eye_parms.find("eyealbedomap", "filePath"):
                parms = eye_parms
                channel_map = EYE_CHANNELS
            elif name in packed_materials:
                raise ValueError(f"Cannot bake standalone shader {name} into a wound atlas")
            else:
                separate[name] = source
                continue
        maps = {kind: lookup(path, kind, unquote(parms.scalar(key, "options", "format", default='""'))) for key, kind in channel_map.items()
                if (path := unquote(parms.scalar(key, "filePath", default='""'))) and not path.startswith("_")}
        if "albedo" not in maps:
            raise ValueError(f"Missing layer-zero albedo on {name}")
        color, strength = _emission(source)
        tint = color
        emission_fit = None
        if strength and (emission := maps.get("bloommask")) and max(tint) > 0:
            strength *= max(color)
            tint = tuple(c / max(color) for c in color)
            color, relative_error, uniform = bloom_color(emission, tint)
            emission_fit = {"linear_color": color, "scalar_fit_relative_rgb_rms": relative_error}
            if not uniform:
                rgb_images[name] = emission, tint
        lights[name] = color, strength
        cutoff = float(source.scalar("Parms", "alphatestthreshold", default=".5"))
        blend = skin_layers.resolve(catalog, source, lookup)
        ao_path = unquote(parms.scalar("aomap", "filePath", default='""'))
        ao = None
        if ao_path and not ao_path.startswith("_"):
            try:
                ao = lookup(ao_path, "ao", unquote(parms.scalar("aomap", "options", "format", default='""')))
            except ValueError:
                ao = None
        source_terms[name] = {"sss_profile": unquote(source.scalar("sssProfile", default='""')),
                              "ao": {"image": ao.name, "mounted": ao.size, "power": float(source.scalar("Parms", "aointensitypower", default="1"))} if ao else None,
                              "passes": _passes(source)}
        if emission_fit:
            source_terms[name]["bloom"] = emission_fit
        key = tuple(maps.items()), cutoff, blend, tint, color, _passes(source).get("MATERIALPASS_OPAQUE")
        owner = owner_by_name[name] = owners.setdefault(key, name)
        if owner == name:
            all_maps[name] = maps
            bloom_tints[name] = tint
            cutoffs[name] = cutoff
            blends[name] = blend
            dimensions[name] = tuple(map(max, zip(*(v.size for v in maps.values()))))
        extents[owner] = np.maximum(extents.get(owner, (1, 1)), (repeats or {}).get(name, (1, 1)))
    placed = layout(dimensions, extents) if dimensions else {}
    tiles = Atlas((name, placed[owner]) for name, owner in owner_by_name.items())
    tiles.standalone = separate
    tiles.maps, tiles.lights, tiles.owners = all_maps, lights, placed
    tiles.bloom_tints = bloom_tints
    tiles.rgb_images = rgb_images
    tiles.cutoffs = cutoffs
    tiles.blends, tiles.source_terms = blends, source_terms
    uv1_draws = {}
    for draw in (*direct, *caps):
        if draw.material in owner_by_name and getattr(draw, "uvs1", None) is not None:
            uv1_draws.setdefault(owner_by_name[draw.material], []).append(draw)
    tiles.uv1_draws = uv1_draws
    bitmap = np.zeros((mega2.SQ_PAGES, mega2.SQ_PAGES), bool)
    for batch, cap in ((direct, False), (caps, True)):
        for draw in batch:
            if draw.material in tiles:
                _coverage(draw, tiles[draw.material], cap, bitmap)
    tiles.cells = []
    for level in range(mega2.LEVELS):
        ys, xs = np.nonzero(bitmap)
        tiles.cells.extend((level, int(x), int(y)) for x, y in zip(xs, ys))
        if len(bitmap) > 1:
            bitmap = bitmap.reshape(len(bitmap)//2, 2, len(bitmap)//2, 2).any(axis=(1, 3))
    return tiles


def _planes(catalog, maps, size, cutoff, *, bloom_tint=(1., 1., 1.), bloom_color=None, blend=None, mip_cache=None, uv1_map=None):
    w, h = size
    out = np.zeros((3, h, w, 4), np.uint8)
    out[0, :, :, 3] = out[1, :, :, 3] = out[2, :, :, 3] = 128
    out[2, :, :, 2] = 255
    emission = None
    for kind, src in maps.items():
        im = read_mip(catalog, catalog.find("image", src.name), min(max(src.size), max(size)))
        if im.size != size and im.size != (1, 1):
            im = im.resize(size, Image.Resampling.BILINEAR)
        if kind in ("normal", "albedo", "sssmask", "specular", "bloommask"):
            rgb = np.asarray(im.convert("RGB"))
            if kind == "albedo":
                out[0, :, :, :3] = rgb if src.fmt in SRGB else _SRGB_BYTES[rgb]
            elif kind == "normal":
                out[0, :, :, 3], out[1, :, :, 3] = rgb[..., 0], rgb[..., 1]
            elif kind == "sssmask":
                sss = rgb.max(axis=2)
                out[1, :, :, 0] = out[2, :, :, 1] = sss if src.fmt in SRGB else _SRGB_BYTES[sss]
            elif kind == "specular":
                encoded = rgb if src.fmt in SRGB else _SRGB_BYTES[rgb]
                out[1, :, :, 1] = np.asarray(Image.fromarray(encoded).convert("L", (.2126, .7152, .0722, 0)))
            else:
                emission = np.broadcast_to(rgb, (h, w, 3)), _LINEAR if src.fmt in SRGB else _UNIT
        else:
            raw = np.asarray(im.convert("L"))
            if kind == "cover":
                out[2, :, :, 2] = (raw >= cutoff * 255) * 255
            else:
                out[2, :, :, 3] = raw
    if blend:
        kwargs = {}
        if mip_cache is not None:
            kwargs["mip_cache"] = mip_cache
        if uv1_map is not None:
            kwargs["uv1_map"] = uv1_map
        skin_layers.bake(catalog, out, blend, **kwargs)
    if emission is not None:
        rgb, power = emission
        for y in range(0, h, 64):
            rows = slice(y, y + 64)
            light = (power[rgb[rows]] * bloom_tint).max(axis=2)
            if bloom_color is not None:
                light /= board.double_add_divisor(out[0, rows, :, :3], bloom_color)
            out[2, rows, :, 0] = board.mask_bytes(light)
    return out


def _blend_signature(blend):
    if not blend:
        return None
    def _img(v):
        return [v.name, list(v.logical_size), list(v.size), v.fmt] if hasattr(v, "name") else v
    return {
        "mask": _img(blend.mask),
        "base_height": _img(blend.base_height),
        "height_scale": blend.height_scale,
        "mode": blend.mode,
        "layers": [
            {
                "channel": d.channel,
                "name": d.name,
                "layer_weight": d.layer_weight,
                "height_scale": d.height_scale,
                "softness": d.softness,
                "tiling": list(d.tiling),
                "height_tiling": list(d.height_tiling),
                "weights": list(d.weights),
                "uv_set": getattr(d, "uv_set", 0),
                "maps": [[k, _img(v)] for k, v in d.maps],
            }
            for d in blend.layers
        ],
    }


def _member_cache_key(tiles, projectile: bool) -> str:
    has_uv1 = any(
        b and any(getattr(d, "uv_set", 0) == 1 for d in b.layers)
        for b in tiles.blends.values()
    )
    payload = {
        "v": "vt-member-v4-pyramid-uv1" if has_uv1 else "vt-member-v4-pyramid",
        "projectile": bool(projectile),
        "cells": sorted(tiles.cells),
        "owners": [
            {
                "name": name,
                "tile": [t.left, t.top, t.width, t.height, list(t.repeat)],
                "cutoff": tiles.cutoffs[name],
                "light": [list(tiles.lights[name][0]), tiles.lights[name][1]],
                "bloom_tint": list(tiles.bloom_tints[name]),
                "opaque": tiles.source_terms[name]["passes"].get("MATERIALPASS_OPAQUE"),
                "maps": [
                    [k, v.name, list(v.logical_size), list(v.size), v.fmt]
                    for k, v in sorted(tiles.maps[name].items())
                ],
                "blend": _blend_signature(tiles.blends[name]),
            }
            for name, t in sorted(tiles.owners.items())
        ],
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


def _cache_slot(member: Path, tiles, projectile: bool):
    try:
        root = paths.resolved_path(paths.home())
        resolved = paths.resolved_path(member)
        if not resolved.is_relative_to(root) or resolved.is_relative_to(root / "t" / "pytest"):
            return None, None
    except OSError:
        return None, None
    key = _member_cache_key(tiles, projectile)
    cache_dir = root / "cache" / "_shared" / "vt-members"
    return cache_dir / f"{key}.mega2", cache_dir / f"{key}.active.json"


def _write_member(catalog, tiles, member, projectile=False):
    member = Path(member)
    member.parent.mkdir(parents=True, exist_ok=True)
    cached_mega, cached_meta = _cache_slot(member, tiles, projectile)
    if cached_mega is not None and cached_mega.is_file() and cached_meta.is_file():
        shutil.copy2(cached_mega, member)
        active_names = json.loads(cached_meta.read_text(encoding="utf-8"))
        return {tiles.owners[n]: True for n in active_names if n in tiles.owners}

    # A page samples its four-texel border as well as its nominal cell. Index
    # by row so a large prop pack only opens arrays that can supply this page.
    owners_by_row = [[] for _ in range(mega2.SQ_PAGES)]
    for name, tile in tiles.owners.items():
        width, height = tile.span
        right, bottom = tile.left + width, tile.top + height
        first = max(0, (tile.top - mega2.BORDER) // P)
        last = min(mega2.SQ_PAGES - 1, (bottom - 1 + mega2.BORDER) // P)
        for row in range(first, last + 1):
            owners_by_row[row].append((name, tile, right, bottom))

    def owner_order(cell):
        level, x, y = cell
        cx, cy = (x + .5) * (P << level), (y + .5) * (P << level)
        row = int(cy // P)
        if row < len(owners_by_row):
            for name, tile, right, bottom in owners_by_row[row]:
                if tile.left <= cx < right and tile.top <= cy < bottom:
                    return level, name, y, x
        return level, "", y, x

    cells = {cell: i for i, cell in enumerate(sorted(tiles.cells, key=owner_order))}
    active = {}

    owner_ids = {name: i for i, name in enumerate(sorted(tiles.owners))}
    level_cache = {}
    level_paths = {}

    def release():
        for tex in level_cache.values():
            if isinstance(tex, np.memmap):
                tex._mmap.close()
        level_cache.clear()
        for p in level_paths.values():
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        level_paths.clear()

    def _bake_level0(scratch):
        """Bake every unique owner tile once at Level 0 with a bounded thread pool & shared mip cache."""
        mip_cache = skin_layers.MipCache(max_bytes=256 * 1024 * 1024)
        # Keep tile-bake concurrency modest (<= 4) so working strips + shared mip cache stay under ~600 MB.
        bake_workers = min(4, max(1, len(tiles.owners)), os.cpu_count() or 1)

        def _bake_one(name):
            t = tiles.owners[name]
            opaque = tiles.source_terms[name]["passes"].get("MATERIALPASS_OPAQUE")
            skin = opaque != "outsidegun" and not (projectile and opaque in ("outside", "outsidehands"))
            color = tiles.lights[name][0] if skin else None
            blend = tiles.blends[name]
            uv1_map = None
            if blend and any(getattr(d, "uv_set", 0) == 1 for d in blend.layers):
                draws_for_owner = (getattr(tiles, "uv1_draws", None) or {}).get(name) or ()
                if draws_for_owner:
                    uv1_map = skin_layers.rasterize_uv1(draws_for_owner, t.width, t.height)
            arr = _planes(catalog, tiles.maps[name], (t.width, t.height), tiles.cutoffs[name],
                          bloom_tint=tiles.bloom_tints[name], bloom_color=color,
                          blend=blend, mip_cache=mip_cache, uv1_map=uv1_map)
            if arr.nbytes > 2 * 1024 * 1024:
                p = scratch / f"t{owner_ids[name]}_L0.npy"
                np.save(p, arr)
                return name, p, None
            return name, None, arr

        try:
            if bake_workers == 1:
                results = [_bake_one(n) for n in sorted(tiles.owners)]
            else:
                with ThreadPoolExecutor(max_workers=bake_workers) as bake_pool:
                    results = list(bake_pool.map(_bake_one, sorted(tiles.owners)))
        finally:
            mip_cache.clear()

        for name, p, arr in results:
            if p is not None:
                level_paths[name] = p
                level_cache[name] = np.load(p, mmap_mode="r")
            else:
                level_cache[name] = arr

    def planes(cx, cy):
        y, x = board._page_axes((3, mega2.SQ_TEXELS, mega2.SQ_TEXELS), 0, cx, cy, 1)
        frame = np.zeros((3, mega2.FULL, mega2.FULL, 4), np.uint8)
        frame[0:2, :, :, 3], frame[2, :, :, 2] = 128, 255
        for n, t, right, bottom in owners_by_row[cy]:
            if x[-1] < t.left or x[0] >= right:
                continue
            xx = np.flatnonzero((x >= t.left) & (x < right))
            yy = np.flatnonzero((y >= t.top) & (y < bottom))
            if len(xx) and len(yy):
                tex = level_cache[n]
                u = ((x[xx] - t.left - MARGIN) % t.width) * tex.shape[2] // t.width
                v = ((y[yy] - t.top - MARGIN) % t.height) * tex.shape[1] // t.height
                src = tex[:, v[:, None], u[None, :]]
                frame[:, yy[:, None], xx[None, :]] = src
                if np.any(src[2, :, :, 0]):
                    active[t] = True
        return frame

    def encode(frame):
        for quality in range(30, 255, 2):
            try:
                return page.with_cover(page.planes_to_page(frame, q=quality), frame[2, :, :, 2] >= 128)
            except ValueError:
                if quality == 254:
                    raise

    encode_workers = min(8, os.cpu_count() or 4)
    with paths.work_directory() as scratch, ThreadPoolExecutor(max_workers=encode_workers) as pool:
        try:
            _bake_level0(scratch)
            frames = (planes(cx, cy) for level, cx, cy in cells if not level)
            pages = board._ordered(pool, encode, frames, window=encode_workers * 2)
            mega2.bake_member_stream(member, 1, cells, pages)
        finally:
            release()

    if cached_mega is not None and cached_meta is not None:
        cached_mega.parent.mkdir(parents=True, exist_ok=True)
        active_names = sorted(n for n, t in tiles.owners.items() if active.get(t))
        cachefs.atomic_copy(member, cached_mega)
        cachefs.atomic_write_text(cached_meta, json.dumps(active_names))
    return active


def body_materials(names, salt, family="body"):
    return {name: f"mods/{salt}/{family}/surface{i}" for i, name in enumerate(sorted(names), 1)}


class MaterialRefs(dict):
    """Compiled names and the pages actually populated for those draws."""

    def covers(self, name, draws, *, packed=False):
        if name not in self or name not in self.tiles:
            return False
        bitmap = np.zeros((mega2.SQ_PAGES, mega2.SQ_PAGES), bool)
        for draw in draws:
            _coverage(draw, self.tiles[name], packed, bitmap)
        ys, xs = np.nonzero(bitmap)
        return all((0, x, y) in self.cells for x, y in zip(xs, ys))


def write_body_materials(catalog, surfaces, mod_dir, salt, *, family="body", projectile=False,
                         surfacetype="surftype_flesh", surfacetype_by_material=None, emission_max_side=None):
    from mounts.doom_dark_ages.darkages.sync_materials import standalone

    tiles = getattr(surfaces, "tiles", None)
    if tiles is None:
        tiles = atlas(catalog, surfaces)
    if tiles:
        mapping = _write_atlas_materials(catalog, surfaces, tiles, mod_dir, salt, family, projectile,
                                         surfacetype=surfacetype, surfacetype_by_material=surfacetype_by_material,
                                         emission_max_side=emission_max_side)
    else:
        mapping = MaterialRefs()
        mapping.tiles, mapping.cells = tiles, set()
    for name, source in tiles.standalone.items():
        stem, _ = standalone(catalog, mod_dir, name, source)
        mapping[name] = f"mods/{salt}/{stem}"
    return mapping


def _write_atlas_materials(catalog, surfaces, tiles, mod_dir, salt, family, projectile, *,
                           surfacetype="surftype_flesh", surfacetype_by_material=None, emission_max_side=None):
    has_caps = getattr(surfaces, "has_packed_caps", False) or any(s.material == CAP_MATERIAL for s in surfaces)
    active = _write_member(catalog, tiles, mod_dir / f"virtual-textures/{family}_sq1.mega2", projectile)
    mapping = MaterialRefs(body_materials(tiles, salt, family))
    mapping.tiles, mapping.cells = tiles, set(tiles.cells)
    page_family = "entities/body" if family == "body" else f"virtual-textures/{family}"
    out = mod_dir / "materials" / family
    out.mkdir(parents=True, exist_ok=True)
    if emission_max_side is None:
        image_ref = lru_cache(None)(lambda image: rgb_emission.write_image(catalog, mod_dir, image))
    else:
        image_ref = lru_cache(None)(lambda image: rgb_emission.write_image(catalog, mod_dir, image, max_side=emission_max_side))
    fallback = {"diffusemap": "_white", "bumpmap": "_flat", "specularmap": "_black", "powermap": "_white", "bloommask": "_white"}
    def write_surface(slot, name, vm, emitting, *, packed=False):
        gib = name in getattr(surfaces, "gib_materials", ())
        color, strength = tiles.lights[name]
        passes = tiles.source_terms[name]["passes"]
        keys = {"zprepassprogram": "prezdrawwound", "usewoundclip": "0"} if has_caps else {}
        opaque = passes.get("MATERIALPASS_OPAQUE")
        gun = opaque == "outsidegun" or (projectile and opaque == "outsidehands")
        if gun:
            keys.update(ambientprogram="outsidegun", shadowprogram=None, zprepassprogram="zprepassinvis")
        elif projectile and opaque == "outside":
            keys.update(ambientprogram="outside", shadowprogram=None)
        elif name in tiles.rgb_images:
            image, color = tiles.rgb_images[name]
            ref = image_ref(image)
            uv = (1., 1., 0., 0.)
            if packed:
                t = tiles[name]
                uv = (mega2.SQ_TEXELS / t.width, mega2.SQ_TEXELS / t.height,
                      -(t.left + MARGIN) / t.width, -(t.top + MARGIN) / t.height)
            program = material.KINDS["gib" if gib else "body"][0]
            keys.update(ambientprogram=f'"snapmapplus/emissive/{program}"', rgbemissivemap=f'"{ref}"',
                        rgbemissiveuv=material.mapping_text(uv))
            tiles.source_terms[name]["bloom"].update(mode="RGB texture", image=ref)
            emitting = True
        stype = (surfacetype_by_material or {}).get(name, surfacetype)
        text = material.decl_text(slot, vm, page_family, "", "", kind="gib" if gib else None,
                                  emissive=bool(emitting and strength), bloomscale=strength, bloomcolor=color,
                                  surfacetype=None if gun or projectile else stype, keys=keys, maps=fallback)
        (out / f"{slot}.decl").write_text(text, encoding="utf-8")
    for name, t in tiles.items():
        vm = np.array([t.width, t.height, t.left + MARGIN, t.top + MARGIN]) / mega2.TEXELS
        write_surface(mapping[name].rsplit("/", 1)[1], name, vm, active.get(t))
    for packed, names in getattr(surfaces, "packed_skin_materials", {}).items():
        slot = packed.rsplit("/", 1)[1]
        emission_states = {bool(active.get(tiles[n]) and tiles.lights[n][1]) for n in names}
        if len(emission_states) != 1:
            raise ValueError(f"Cannot share {slot}: cooked materials differ in emissive state: {names}")
        write_surface(slot, names[0], [mega2.SQ_TEXELS / mega2.TEXELS] * 2 + [0, 0],
                      emission_states.pop(), packed=True)
        mapping[packed] = f"mods/{salt}/{family}/{slot}"
    if has_caps:
        scale = mega2.SQ_TEXELS / mega2.TEXELS
        text = material.decl_text("wound_caps", [scale, scale, 0, 0], page_family, "", "",
                                  kind="wound", keys={"usewoundclip": "0"}, maps=fallback)
        (out / "wound_caps.decl").write_text(text, encoding="utf-8")
        mapping[CAP_MATERIAL] = f"mods/{salt}/{family}/wound_caps"
    return mapping
