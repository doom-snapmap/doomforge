"""DOOM 2016 cooked-texture (``.bimage``) codec.

The parser and serializer preserve the observed 42-byte BIM-v7 header and
every mip byte exactly.  Deterministic BC1/BC3 authoring helpers provide the
same conversion behavior used by the established Eternal texture cooker.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import List


BIMAGE_MAGIC = 0x074D4942
TEXTURE_TYPE_CUBIC = 2
CUBE_FACES = ("px", "nx", "py", "ny", "pz", "nz")

FMT_RGBA8 = 3
FMT_ALPHA = 5
FMT_L8A8 = 6
FMT_BC1 = 10
FMT_BC3 = 11
FMT_BC7 = 23

_BLOCK_BYTES = {FMT_BC1: 8, FMT_BC3: 16, FMT_BC7: 16}


class BimageError(Exception):
    """Malformed or unsupported cooked-image data."""


@dataclass
class BimageMip:
    level: int
    dest_z: int
    width: int
    height: int
    data: bytes


@dataclass
class Bimage:
    source_file_time: int = 0
    texture_type: int = 0
    width: int = 0
    height: int = 0
    unk14: int = 0
    unk1c: int = 0
    fmt_block: bytes = (
        b"\x0b\x00\x00\x00\x05\x00\x00\x00\x00\x00"
    )
    mips: List[BimageMip] = field(default_factory=list)

    @property
    def fmt(self) -> int:
        return self.fmt_block[0]

    @property
    def tex_filter(self) -> int:
        return self.fmt_block[4]

    @property
    def repeat(self) -> int:
        return self.fmt_block[8]


def parse(buffer: bytes) -> Bimage:
    if len(buffer) < 0x2A:
        raise BimageError("truncated header (%d bytes)" % len(buffer))
    source_file_time, magic = struct.unpack_from(">II", buffer, 0)
    if magic != BIMAGE_MAGIC:
        raise BimageError(
            "bad magic 0x%08x (want 0x%08x)"
            % (magic, BIMAGE_MAGIC)
        )
    (
        texture_type,
        width,
        height,
        unknown_14,
        mip_count,
        unknown_1c,
    ) = struct.unpack_from(">6I", buffer, 8)
    image = Bimage(
        source_file_time=source_file_time,
        texture_type=texture_type,
        width=width,
        height=height,
        unk14=unknown_14,
        unk1c=unknown_1c,
        fmt_block=bytes(buffer[0x20:0x2A]),
    )
    position = 0x2A
    # BIM v7 counts levels, then stores six records per cube level.
    faces = len(CUBE_FACES) if texture_type == TEXTURE_TYPE_CUBIC else 1
    for mip_index in range(mip_count * faces):
        if position + 20 > len(buffer):
            raise BimageError(
                "mip %d record truncated at 0x%x"
                % (mip_index, position)
            )
        level, dest_z, mip_width, mip_height, data_size = (
            struct.unpack_from(">5I", buffer, position)
        )
        position += 20
        data = buffer[position:position + data_size]
        if len(data) != data_size:
            raise BimageError(
                "mip %d data truncated: have %d want %d"
                % (mip_index, len(data), data_size)
            )
        position += data_size
        image.mips.append(
            BimageMip(
                level=level,
                dest_z=dest_z,
                width=mip_width,
                height=mip_height,
                data=data,
            )
        )
    if position != len(buffer):
        raise BimageError(
            "trailing bytes: parsed 0x%x of 0x%x"
            % (position, len(buffer))
        )
    if faces == 6:
        _cube_levels(image)
    return image


def _cube_levels(image: Bimage) -> int:
    if not image.mips or len(image.mips) % 6 or image.width != image.height or not image.width:
        raise BimageError("a cubemap needs six square faces per level")
    for i, mip in enumerate(image.mips):
        level, face = divmod(i, 6)
        side = max(1, image.width >> level)
        if (mip.level, mip.dest_z, mip.width, mip.height) != (level, face, side, side):
            raise BimageError(f"invalid cubemap record at level {level}, face {CUBE_FACES[face]}")
        if image.fmt in _BLOCK_BYTES and len(mip.data) != ((side + 3) // 4)**2 * _BLOCK_BYTES[image.fmt]:
            raise BimageError(f"invalid cubemap payload at level {level}, face {CUBE_FACES[face]}")
    return len(image.mips) // 6


def serialize(image: Bimage) -> bytes:
    if len(image.fmt_block) != 10:
        raise BimageError("fmt_block must be 10 bytes")
    output = bytearray()
    output += struct.pack(
        ">II", image.source_file_time, BIMAGE_MAGIC
    )
    output += struct.pack(
        ">6I",
        image.texture_type,
        image.width,
        image.height,
        image.unk14,
        _cube_levels(image) if image.texture_type == TEXTURE_TYPE_CUBIC else len(image.mips),
        image.unk1c,
    )
    output += image.fmt_block
    for mip in image.mips:
        output += struct.pack(
            ">5I",
            mip.level,
            mip.dest_z,
            mip.width,
            mip.height,
            len(mip.data),
        )
        output += mip.data
    return bytes(output)


def _f565(red: int, green: int, blue: int) -> int:
    return (
        ((red >> 3) << 11)
        | ((green >> 2) << 5)
        | (blue >> 3)
    )


def _unpack565(color: int):
    red = (color >> 11) & 31
    green = (color >> 5) & 63
    blue = color & 31
    return (
        (red << 3) | (red >> 2),
        (green << 2) | (green >> 4),
        (blue << 3) | (blue >> 2),
    )


def _encode_bc1_block(pixels):
    """Encode 16 RGBA pixels as one deterministic opaque DXT1 block."""

    def luminance(pixel):
        return (
            pixel[0] * 299
            + pixel[1] * 587
            + pixel[2] * 114
        )

    low = min(pixels, key=luminance)
    high = max(pixels, key=luminance)
    color_0 = _f565(*high[:3])
    color_1 = _f565(*low[:3])
    if color_0 == color_1:
        return struct.pack("<HHI", color_0, color_1, 0)
    if color_0 < color_1:
        color_0, color_1 = color_1, color_0
    palette_0 = _unpack565(color_0)
    palette_1 = _unpack565(color_1)
    palette = [
        palette_0,
        palette_1,
        tuple(
            (2 * left + right) // 3
            for left, right in zip(palette_0, palette_1)
        ),
        tuple(
            (left + 2 * right) // 3
            for left, right in zip(palette_0, palette_1)
        ),
    ]
    packed_indices = 0
    for index, pixel in enumerate(pixels):
        best = min(
            range(4),
            key=lambda candidate: sum(
                (pixel[channel] - palette[candidate][channel]) ** 2
                for channel in range(3)
            ),
        )
        packed_indices |= best << (2 * index)
    return struct.pack(
        "<HHI", color_0, color_1, packed_indices
    )


def _encode_bc3_alpha_block(alphas):
    alpha_0 = max(alphas)
    alpha_1 = min(alphas)
    if alpha_0 == alpha_1:
        return (
            struct.pack("<BB", alpha_0, alpha_1)
            + b"\x00" * 6
        )
    palette = [alpha_0, alpha_1] + [
        ((7 - index) * alpha_0 + index * alpha_1) // 7
        for index in range(1, 7)
    ]
    bits = 0
    for index, alpha in enumerate(alphas):
        best = min(
            range(8),
            key=lambda candidate: abs(
                alpha - palette[candidate]
            ),
        )
        bits |= best << (3 * index)
    return (
        struct.pack("<BB", alpha_0, alpha_1)
        + bits.to_bytes(6, "little")
    )


def _blocks(pixels, width: int, height: int):
    for block_y in range(0, max(height, 1), 4):
        for block_x in range(0, max(width, 1), 4):
            block = []
            for y in range(4):
                for x in range(4):
                    source_x = min(block_x + x, width - 1)
                    source_y = min(block_y + y, height - 1)
                    block.append(
                        pixels[source_y * width + source_x]
                    )
            yield block


def _encode_mip_numpy(pixels, width: int, height: int, image_format: int) -> bytes:
    import numpy as np

    if isinstance(pixels, np.ndarray):
        arr = np.asarray(pixels, dtype=np.uint8).reshape(height, width, 4)
    else:
        arr = np.asarray(pixels, dtype=np.uint8).reshape(height, width, 4)
    if image_format == FMT_RGBA8:
        return arr.tobytes()

    bw = max(1, (width + 3) // 4)
    bh = max(1, (height + 3) // 4)
    pw = bw * 4
    ph = bh * 4
    if pw != width or ph != height:
        ys = np.minimum(np.arange(ph), height - 1)
        xs = np.minimum(np.arange(pw), width - 1)
        arr = arr[ys[:, None], xs[None, :]]
    # blocks: (N, 16, 4)
    blocks = arr.reshape(bh, 4, bw, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * bw, 16, 4)
    n = blocks.shape[0]

    # BC1 color block (N, 8)
    rgb = blocks[:, :, :3].astype(np.int32)
    lum = rgb[:, :, 0] * 299 + rgb[:, :, 1] * 587 + rgb[:, :, 2] * 114
    low_idx = np.argmin(lum, axis=1)
    high_idx = np.argmax(lum, axis=1)
    idx_n = np.arange(n)
    low_rgb = blocks[idx_n, low_idx, :3].astype(np.uint16)
    high_rgb = blocks[idx_n, high_idx, :3].astype(np.uint16)

    c0 = ((high_rgb[:, 0] >> 3) << 11) | ((high_rgb[:, 1] >> 2) << 5) | (high_rgb[:, 2] >> 3)
    c1 = ((low_rgb[:, 0] >> 3) << 11) | ((low_rgb[:, 1] >> 2) << 5) | (low_rgb[:, 2] >> 3)
    swap = c0 < c1
    c0_new = np.where(swap, c1, c0)
    c1_new = np.where(swap, c0, c1)
    c0, c1 = c0_new, c1_new

    def unpack565(c: np.ndarray) -> np.ndarray:
        r = ((c >> 11) & 31).astype(np.int32)
        g = ((c >> 5) & 63).astype(np.int32)
        b = (c & 31).astype(np.int32)
        return np.stack(((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)), axis=-1)

    p0 = unpack565(c0)
    p1 = unpack565(c1)
    p2 = (2 * p0 + p1) // 3
    p3 = (p0 + 2 * p1) // 3
    # palette: (N, 4, 3)
    pal = np.stack((p0, p1, p2, p3), axis=1)
    # dists: (N, 16, 4)
    diff = rgb[:, :, None, :] - pal[:, None, :, :]
    dists = np.sum(diff * diff, axis=-1)
    best = np.argmin(dists, axis=-1).astype(np.uint32)
    same = (c0 == c1)
    shifts = (2 * np.arange(16, dtype=np.uint32))[None, :]
    packed = np.bitwise_or.reduce(best << shifts, axis=1)
    packed = np.where(same, np.uint32(0), packed)

    bc1 = np.empty((n, 8), dtype=np.uint8)
    bc1[:, 0] = c0 & 0xFF
    bc1[:, 1] = (c0 >> 8) & 0xFF
    bc1[:, 2] = c1 & 0xFF
    bc1[:, 3] = (c1 >> 8) & 0xFF
    bc1[:, 4] = packed & 0xFF
    bc1[:, 5] = (packed >> 8) & 0xFF
    bc1[:, 6] = (packed >> 16) & 0xFF
    bc1[:, 7] = (packed >> 24) & 0xFF

    if image_format == FMT_BC1:
        return bc1.tobytes()

    if image_format == FMT_BC3:
        alphas = blocks[:, :, 3].astype(np.int32)
        a0 = np.max(alphas, axis=1)
        a1 = np.min(alphas, axis=1)
        a_pal = np.stack(
            [a0, a1] + [((7 - k) * a0 + k * a1) // 7 for k in range(1, 7)],
            axis=1,
        )  # (N, 8)
        a_best = np.argmin(np.abs(alphas[:, :, None] - a_pal[:, None, :]), axis=-1).astype(np.uint64)
        a_shifts = (3 * np.arange(16, dtype=np.uint64))[None, :]
        a_bits = np.bitwise_or.reduce(a_best << a_shifts, axis=1)
        a_bits = np.where(a0 == a1, np.uint64(0), a_bits)

        out = np.empty((n, 16), dtype=np.uint8)
        out[:, 0] = a0.astype(np.uint8)
        out[:, 1] = a1.astype(np.uint8)
        for byte_idx in range(6):
            out[:, 2 + byte_idx] = ((a_bits >> np.uint64(8 * byte_idx)) & np.uint64(0xFF)).astype(np.uint8)
        out[:, 8:16] = bc1
        return out.tobytes()

    raise BimageError("no encoder for format %d" % image_format)


def encode_mip(pixels, width: int, height: int, image_format: int):
    if image_format in (FMT_RGBA8, FMT_BC1, FMT_BC3):
        try:
            return _encode_mip_numpy(pixels, width, height, image_format)
        except ImportError:
            pass
    if image_format == FMT_RGBA8:
        return b"".join(
            struct.pack("4B", *pixel) for pixel in pixels
        )
    if image_format == FMT_BC1:
        return b"".join(
            _encode_bc1_block(block)
            for block in _blocks(pixels, width, height)
        )
    if image_format == FMT_BC3:
        output = bytearray()
        for block in _blocks(pixels, width, height):
            output += _encode_bc3_alpha_block(
                [pixel[3] for pixel in block]
            )
            output += _encode_bc1_block(block)
        return bytes(output)
    raise BimageError(
        "no encoder for format %d" % image_format
    )


def _downsample(pixels, width: int, height: int):
    new_width = max(width // 2, 1)
    new_height = max(height // 2, 1)
    try:
        import numpy as np
        if isinstance(pixels, np.ndarray):
            arr = np.asarray(pixels, dtype=np.uint16).reshape(height, width, 4)
            y0 = np.minimum(2 * np.arange(new_height), height - 1)
            y1 = np.minimum(y0 + 1, height - 1)
            x0 = np.minimum(2 * np.arange(new_width), width - 1)
            x1 = np.minimum(x0 + 1, width - 1)
            box = (arr[y0[:, None], x0[None, :]] + arr[y0[:, None], x1[None, :]]
                   + arr[y1[:, None], x0[None, :]] + arr[y1[:, None], x1[None, :]]) // 4
            return box.astype(np.uint8), new_width, new_height
    except ImportError:
        pass
    output = []
    for y in range(new_height):
        for x in range(new_width):
            accumulator = [0, 0, 0, 0]
            count = 0
            for offset_y in (0, 1):
                for offset_x in (0, 1):
                    source_x = min(2 * x + offset_x, width - 1)
                    source_y = min(2 * y + offset_y, height - 1)
                    pixel = pixels[source_y * width + source_x]
                    for channel in range(4):
                        accumulator[channel] += pixel[channel]
                    count += 1
            output.append(
                tuple(value // count for value in accumulator)
            )
    return output, new_width, new_height


def cook(
    pixels,
    width: int,
    height: int,
    fmt: int = FMT_BC3,
    source_file_time: int = 0,
    tex_filter: int = 5,
    repeat: int = 0,
    min_dim: int | None = None,
):
    """Author a cooked image using observed mip-chain conventions."""

    if min_dim is None:
        min_dim = 4 if fmt in _BLOCK_BYTES else 1
    format_block = bytes(
        [
            fmt,
            0,
            0,
            0,
            tex_filter,
            0,
            0,
            0,
            repeat,
            0,
        ]
    )
    image = Bimage(
        source_file_time=source_file_time,
        width=width,
        height=height,
        fmt_block=format_block,
    )
    level = 0
    while True:
        image.mips.append(
            BimageMip(
                level=level,
                dest_z=0,
                width=width,
                height=height,
                data=encode_mip(
                    pixels, width, height, fmt
                ),
            )
        )
        if width <= min_dim and height <= min_dim:
            break
        pixels, width, height = _downsample(
            pixels, width, height
        )
        level += 1
    return image


def cook_cube(faces, side: int) -> Bimage:
    """Cook a named set of RGBA faces already oriented along the native cube axes.

    Read on 13954591, VK 1419ed680 and GL 1419e1f50. Stock Mars from Space
    interleaves faces within each level and stops at a single compression block.
    """
    if side < 4 or side & (side - 1) or set(faces) != set(CUBE_FACES):
        raise BimageError("provide px, nx, py, ny, pz, nz at a power-of-two size of at least 4")
    if any(len(pixels) != side * side for pixels in faces.values()):
        raise BimageError("cubemap faces must all have the requested pixel count")
    images = [cook(faces[name], side, side, repeat=1) for name in CUBE_FACES]
    cube = Bimage(texture_type=TEXTURE_TYPE_CUBIC, width=side, height=side, fmt_block=images[0].fmt_block)
    for level in zip(*(image.mips for image in images), strict=True):
        for face, mip in enumerate(level):
            mip.dest_z = face
            cube.mips.append(mip)
    return cube


def _decode_bc1_block(block: bytes, opaque_only: bool = False):
    color_0, color_1, indices = struct.unpack("<HHI", block)
    palette_0 = _unpack565(color_0)
    palette_1 = _unpack565(color_1)
    if color_0 > color_1 or opaque_only:
        palette = [
            palette_0 + (255,),
            palette_1 + (255,),
            tuple(
                (2 * left + right) // 3
                for left, right in zip(palette_0, palette_1)
            )
            + (255,),
            tuple(
                (left + 2 * right) // 3
                for left, right in zip(palette_0, palette_1)
            )
            + (255,),
        ]
    else:
        palette = [
            palette_0 + (255,),
            palette_1 + (255,),
            tuple(
                (left + right) // 2
                for left, right in zip(palette_0, palette_1)
            )
            + (255,),
            (0, 0, 0, 0),
        ]
    return [
        palette[(indices >> (2 * index)) & 3]
        for index in range(16)
    ]


def decode_mip(
    data: bytes, width: int, height: int, image_format: int
):
    if image_format == FMT_RGBA8:
        return [
            tuple(data[index:index + 4])
            for index in range(0, len(data), 4)
        ]
    if image_format == FMT_ALPHA:
        return [(alpha, alpha, alpha, alpha) for alpha in data]
    if image_format == FMT_L8A8:
        return [
            (
                data[index],
                data[index],
                data[index],
                data[index + 1],
            )
            for index in range(0, len(data), 2)
        ]
    if image_format not in (FMT_BC1, FMT_BC3):
        raise BimageError(
            "no decoder for format %d" % image_format
        )

    block_size = _BLOCK_BYTES[image_format]
    block_width = max(1, (width + 3) // 4)
    output = [(0, 0, 0, 0)] * (width * height)
    for block_offset in range(0, len(data), block_size):
        block = data[block_offset:block_offset + block_size]
        block_index = block_offset // block_size
        block_x = (block_index % block_width) * 4
        block_y = (block_index // block_width) * 4
        if image_format == FMT_BC3:
            alpha_0, alpha_1 = block[0], block[1]
            alpha_bits = int.from_bytes(block[2:8], "little")
            if alpha_0 > alpha_1:
                alpha_palette = [alpha_0, alpha_1] + [
                    (
                        (7 - index) * alpha_0
                        + index * alpha_1
                    )
                    // 7
                    for index in range(1, 7)
                ]
            else:
                alpha_palette = [alpha_0, alpha_1] + [
                    (
                        (5 - index) * alpha_0
                        + index * alpha_1
                    )
                    // 5
                    for index in range(1, 5)
                ] + [0, 255]
            rgb = _decode_bc1_block(
                block[8:16], opaque_only=True
            )
            pixels = [
                rgb[index][:3]
                + (
                    alpha_palette[
                        (alpha_bits >> (3 * index)) & 7
                    ],
                )
                for index in range(16)
            ]
        else:
            pixels = _decode_bc1_block(block)
        for index, pixel in enumerate(pixels):
            x = block_x + (index % 4)
            y = block_y + (index // 4)
            if x < width and y < height:
                output[y * width + x] = pixel
    return output

