"""Bake a Dark Ages point light's metric attenuation into a DOOM 2016 light-atlas tile."""

from functools import lru_cache
from hashlib import sha256

import numpy as np
from PIL import Image

from mounts.sdk.doom2016.effects.materials import TAIL
from mounts.sdk.doom2016.image import bimage, fximages


def source_response(distance, radius):
    return np.maximum(0., 1. - (distance / radius) ** 4) ** 2 / (1. + distance ** 2)


def _sample(tex, x, y):
    h, w = tex.shape
    u, v = (x + 1.) * (w * .5) - .5, (y + 1.) * (h * .5) - .5
    i = np.clip(np.floor(u).astype(int), 0, w - 2)
    j = np.clip(np.floor(v).astype(int), 0, h - 2)
    s, t = np.clip(u - i, 0, 1), np.clip(v - j, 0, 1)
    result = ((1.-s)*(1.-t)*tex[j,i] + s*(1.-t)*tex[j,i+1] +
              (1.-s)*t*tex[j+1,i] + s*t*tex[j+1,i+1])
    return np.where((np.abs(x) < 1) & (np.abs(y) < 1), result, 0.)


def _errors(tex, radius):
    n = 192
    z = (np.arange(n) + .5) * (2. / n) - 1.
    phase = np.arange(n) * np.pi * (3. - 5. ** .5)
    circle = np.sqrt(1. - z*z)
    distance = np.linspace(0., 1.5, 385)
    x, y, z = np.array([circle*np.cos(phase), circle*np.sin(phase), z])[:,:,None] * distance
    target = (_sample(tex, x, y) * _sample(tex, z, 0*z)) ** 2
    error = target - source_response(distance*radius, radius)
    inside = distance <= 1.
    return {"normalized_rms": float(np.mean(error[:,inside]**2)**.5),
            "maximum_error": float(np.max(np.abs(error[:,inside]))),
            "maximum_outside_source_radius": float(target[:,~inside].max())}


@lru_cache(maxsize=128)
def _tile(radius):
    side = 128
    xy = ((np.arange(side)+.5) * (2. / side) - 1.) * radius
    distance = np.hypot(xy[None,:], xy[:,None])
    # The native shader squares two atlas samples: the projected XY plane and the Z centre row.
    tex = np.sqrt(source_response(distance, radius))
    tex[side//2-1:side//2+1, side//2-1:side//2+1] = 1.
    image = bimage.Bimage(width=side, height=side, fmt_block=bytes((24, 0, 0, 0, 5, 0, 0, 0, 0, 0)))
    while side >= 4:
        pixels = np.rint(tex * 255.).astype(np.uint8)
        blocks = pixels.reshape(side//4, 4, side//4, 4).transpose(0,2,1,3).reshape(-1,16)
        data = fximages.encode_bc4(blocks)
        image.mips.append(bimage.BimageMip(len(image.mips), 0, side, side, data))
        if side == 4:
            break
        tex = tex.reshape(side//2,2,side//2,2).mean(axis=(1,3))
        side //= 2
    mip = image.mips[0]
    decoded = np.asarray(Image.frombytes("L",(mip.width, mip.height), mip.data, "bcn", 4)) / 255.
    return bimage.serialize(image), _errors(decoded, radius)


def write(folder, radius):
    if radius <= 0:
        return "lights/defaultpointlight", {"source_radius_m": radius, "target_axis_extent_m": 0.}
    data, errors = _tile(radius)
    stem = "presentation/lights/point_" + sha256(data).hexdigest()[:16]
    atlas = folder / ("atlases/lights/" + stem + ".bimage")
    material = folder / ("materials/" + stem + ".decl")
    if not atlas.is_file():
        atlas.parent.mkdir(parents=True, exist_ok=True)
        atlas.write_bytes(data)
    if not material.is_file():
        material.parent.mkdir(parents=True, exist_ok=True)
        image = '"images/' + stem + '.tga"'
        material.write_text("{\nlightprojectmap\t" + image + "\nlightfalloffmap\t" + image +
                            "\nlightsatlasmap\t_lightimageatlas\n" + TAIL + "}\n", encoding="ascii")
    return "materials/" + stem, {"source_radius_m": radius, "target_axis_extent_m": radius,
                                 "atlas": "atlases/lights/" + stem + ".bimage", **errors}
