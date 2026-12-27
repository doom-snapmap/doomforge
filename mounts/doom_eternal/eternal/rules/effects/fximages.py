"""Eternal effect images -> DOOM 2016 effect images (ordinary bimages).

Measured on the installed 2016 game (TY10): its particle programs
(``transsortblend``, ``particleshighq``, ...) read a particle image's red
channel as luminance and green as opacity, in the transparency atlases (format
25, two channels) and in the ordinary images they sample directly
(``textures/effects/particles/misc/bubbles_big``: BC1 with R = the atlas R,
G = the atlas G, B = 255; correlation 0.99 per channel).  Eternal packs its
particle images the same way (BC5: R luminance, G opacity).  So:

* ``particle``: an Eternal BC5 image becomes 2016's own particle-image form,
  BC1 (R, G, 255); any other Eternal format passes through block for block
  (the shaders read the same channels);
* ``ribbon``: 2016's ribbon programs (``ribbonblend``) read colour and alpha
  (their images are grey RGB with the shape in A), so a BC5 ribbon image
  becomes BC3 (R, R, R, G);
* ``pass``: block formats pass through (distortion normals, model maps).

Mips below 4x4 are dropped (as the emitter's image cooker does).  The
encoders are vectorised range-fit BC1/BC3 encoders.
"""

from __future__ import annotations

import numpy as np

from mounts.sdk.doom2016.image import bimage as B
from mounts.doom_eternal.eternal.rules.texture import PASSTHROUGH, parse_bim_stub
from mounts.sdk.doom2016.image.fximages import (  # noqa: F401 - moved to the writer (DFC); re-exported for this module's users
    _bc1_encode,
    _bc4_decode,
    _bc4_encode,
    _to_blocks,
    bc5_planes,
    cook_rgb,
    cook_rgba,
    encode,
    tile,
)

BC5 = 25


# ------------------------------------------------------------------ cook
def cook(stub: bytes, mips: list[tuple[int, int, bytes]], kind: str) -> tuple[bytes, dict]:
    """One Eternal image (BIM stub + decoded mip chain, largest first) -> a
    2016 bimage and a record of what was done."""

    header, _m, _tail = parse_bim_stub(stub)
    src = header["textureFormat"]
    chain = [(w, h, d) for (w, h, d) in mips if w >= 4 and h >= 4]
    if not chain:
        raise ValueError("no mip at least 4x4")
    image = B.Bimage(source_file_time=0x11111111, width=chain[0][0], height=chain[0][1])
    if src == BC5 and kind in ("particle", "ribbon"):
        fmt = B.FMT_BC1 if kind == "particle" else B.FMT_BC3
        rule = "BC5 (R lum, G opacity) -> BC1 (R, G, 255), 2016's particle-image form" if kind == "particle" \
            else "BC5 (R lum, G opacity) -> BC3 (R, R, R, G), 2016's ribbon-image form"
        for level, (w, h, data) in enumerate(chain):
            r, g = bc5_planes(data, w, h)
            if kind == "particle":
                img = np.stack([r, g, np.full_like(r, 255)], axis=2)
            else:
                img = np.stack([r, r, r, g], axis=2)
            image.mips.append(B.BimageMip(level=level, dest_z=0, width=w, height=h, data=encode(img, fmt)))
    elif src in PASSTHROUGH:
        fmt = PASSTHROUGH[src]
        rule = f"Eternal format {src} -> 2016 format {fmt}, blocks passed through"
        for level, (w, h, data) in enumerate(chain):
            image.mips.append(B.BimageMip(level=level, dest_z=0, width=w, height=h, data=data))
    else:
        raise ValueError(f"no rule for Eternal image format {src} ({kind})")
    image.fmt_block = bytes([fmt, 0, 0, 0, 5, 0, 0, 0, 0, 0])
    blob = B.serialize(image)
    if B.serialize(B.parse(blob)) != blob:
        raise ValueError("bimage round-trip differs")
    return blob, {"eternal_format": src, "format": fmt, "rule": rule, "width": chain[0][0], "height": chain[0][1],
                  "mips": len(chain)}


def horizontal_frames(blob: bytes, columns: int, rows: int) -> tuple[bytes, dict]:
    """The 2016 static-particle writer advances U only (VK 1419B54A0, GL 1419A9770).

    Preserve frame order and the actual compressed blocks. Stop at the
    last mip where each frame still owns whole blocks.
    """
    image = B.parse(blob)
    if columns < 1 or rows < 1 or image.width * rows > 16384:
        raise ValueError(f"invalid horizontal particle sheet {columns} x {rows} on {image.width} x {image.height}")
    stride = {B.FMT_BC1: 8, B.FMT_BC3: 16, B.FMT_BC7: 16}[image.fmt]
    levels = []
    for mip in image.mips:
        if mip.height % (4 * rows) or mip.width % (4 * columns):
            break
        lines = mip.height // (rows * 4)
        blocks = np.frombuffer(mip.data, dtype=np.uint8).reshape(rows, lines, mip.width // 4, stride)
        data = blocks.transpose(1, 0, 2, 3).tobytes()
        levels.append(B.BimageMip(mip.level, mip.dest_z, mip.width * rows, mip.height // rows, data))
    if not levels:
        raise ValueError("particle sheet has no block-aligned frames")
    image.width, image.height, image.mips = levels[0].width, levels[0].height, levels
    return B.serialize(image), {"width": image.width, "height": image.height, "mips": len(levels),
                                "rule": f"{columns} x {rows} frames as one horizontal strip for static particles"}


# ------------------------------------------------------------------ decode and bake
_DXGI = {B.FMT_BC1: 71, B.FMT_BC3: 77, B.FMT_BC7: 98}


def decode_rgba(stub: bytes, mips: list[tuple[int, int, bytes]]) -> np.ndarray:
    """The largest mip of an Eternal image as (h, w, 4) float32 in 0..1.  BC5 reads as (R, R, R, G), the
    luminance and opacity pair; BC1, BC3 and BC7 are decoded through a DDS wrapper."""

    import io
    import struct

    from PIL import Image

    header, _m, _tail = parse_bim_stub(stub)
    src = header["textureFormat"]
    w, h, data = max(mips, key=lambda m: m[0] * m[1])
    if src == BC5:
        r, g = bc5_planes(data, w, h)
        return np.stack([r, r, r, g], axis=2).astype(np.float32) / 255.0
    if src not in PASSTHROUGH:
        raise ValueError(f"no decoder for Eternal image format {src}")
    dds = (struct.pack("<4sIIIIIII", b"DDS ", 124, 0x81007, h, w, len(data), 0, 1) + bytes(44)
           + struct.pack("<II4sIIIII", 32, 4, b"DX10", 0, 0, 0, 0, 0) + struct.pack("<IIIII", 0x1000, 0, 0, 0, 0)
           + struct.pack("<IIIII", _DXGI[PASSTHROUGH[src]], 3, 0, 1, 0))
    return np.asarray(Image.open(io.BytesIO(dds + data)).convert("RGBA"), dtype=np.float32) / 255.0


__all__ = ["cook", "bc5_planes", "encode", "BC5", "decode_rgba", "tile", "cook_rgb", "cook_rgba"]
