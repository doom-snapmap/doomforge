"""Carry a colored emission texture in the color space the skinned shader samples."""

from hashlib import sha256

import numpy as np

from mounts.doom_dark_ages.darkages.read.image import read_mips
from mounts.sdk.doom2016.image.bimage import Bimage, BimageMip, serialize
from mounts.sdk.doom2016.vt.board import _srgb_to_linear


def write_image(catalog, folder, source, *, max_side=None):
    name = "images/emission/" + sha256(source.name.encode()).hexdigest()[:24]
    output = folder / (name + ".bimage")
    asset = catalog.find("image", source.name)
    srgb = source.fmt in (33, 34, 35)
    fmt = 2 if srgb else 3
    limit = max(source.size) if max_side is None else min(max(source.size), int(max_side))
    mips = list(read_mips(catalog, asset, limit))
    first = mips[0]
    image = Bimage(width=first.width, height=first.height, fmt_block=bytes((fmt, 0, 0, 0, 5, 0, 0, 0, 0, 0)))
    lut = _srgb_to_linear(np.arange(256)).astype("<f2") if srgb else None
    for level, mip in enumerate(mips):
        if srgb:
            rgba = np.ones((mip.height, mip.width, 4), dtype="<f2")
            rgba[:, :, :3] = lut[np.asarray(mip.convert("RGB"))]
            data = rgba.tobytes()
        else:
            data = mip.convert("RGBA").tobytes()
        image.mips.append(BimageMip(level, 0, mip.width, mip.height, data))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(serialize(image))
    return name + ".tga"
