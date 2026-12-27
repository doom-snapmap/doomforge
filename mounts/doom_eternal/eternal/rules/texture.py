"""Eternal BIM-v21 extraction helpers and DOOM 2016 image cooker."""

from __future__ import annotations

import glob
import math
import os
import struct
from collections.abc import Sequence

from mounts.doom_eternal.eternal.read import eternal_md6 as E

from mounts.sdk.doom2016.image import bimage as B


# Eternal textureFormat -> 2016 format, blocks carried as they are (Eternal's enum rows: BC1 10, BC3 11, BC7 23 linear;
# BC1_SRGB 33, BC3_SRGB 34, BC7_SRGB 35; 41 BC7 normal). 35 was mapped to BC3 (R-DFA F1): BC7 blocks under a BC3
# header decode as noise (the gun and armour explosions' dot_noisy_02 card).
PASSTHROUGH = {
    33: B.FMT_BC1,
    10: B.FMT_BC1,
    34: B.FMT_BC3,
    35: B.FMT_BC7,
    11: B.FMT_BC3,
    23: B.FMT_BC7,
    41: B.FMT_BC7,
}
BIM_HEADER_SIZE = 63
BIM_MIP_SIZE = 36
MAX_MIP_COUNT = 64
MAX_TEXTURE_DIMENSION = 1 << 16
SOURCE_BLOCK_BYTES = {
    33: 8,
    10: 8,
    24: 8,
    34: 16,
    35: 16,
    11: 16,
    23: 16,
    41: 16,
    25: 16,
}


class TextureCodecError(ValueError):
    """An offline BIM stub or decoded mip chain is malformed."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


def _fail(code: str, message: str) -> TextureCodecError:
    return TextureCodecError(code, message)


def parse_bim_stub(buffer: bytes):
    """Parse an Eternal packed BIM header, mip ledger, and resident tail."""

    if type(buffer) is not bytes:
        raise _fail(
            "texture_stub_type",
            "BIM stub must be exact immutable bytes",
        )
    if len(buffer) < BIM_HEADER_SIZE:
        raise _fail(
            "texture_stub_truncated",
            "BIM stub is shorter than its fixed header",
        )
    if buffer[:3] != b"BIM":
        raise _fail(
            "texture_stub_signature",
            "bad BIM signature %r" % buffer[:3],
        )
    header = {"version": buffer[3]}
    if header["version"] != 21:
        raise _fail(
            "texture_stub_version",
            "unsupported Eternal BIM version %d" % header["version"],
        )
    try:
        (
            header["textureType"],
            header["materialKind"],
            header["width"],
            header["height"],
            header["depth"],
            header["mipCount"],
        ) = struct.unpack_from("<6i", buffer, 4)
        (header["mipLevel"],) = struct.unpack_from("<q", buffer, 28)
        (header["unkFloat1"],) = struct.unpack_from("<f", buffer, 36)
        header["isEnvMap"] = buffer[40]
        (
            header["textureFormat"],
            header["always7"],
            header["nullPad"],
        ) = struct.unpack_from("<3i", buffer, 41)
        (header["atlasPad"],) = struct.unpack_from("<h", buffer, 53)
        (
            header["isStreamed"],
            header["unkBool"],
            header["noMips"],
            header["fftBloom"],
        ) = buffer[55:59]
        # v21 packs the streamed row count and the material's $minmip
        # setting into adjacent nibbles. Only the count indexes the ledger.
        (stream_info,) = struct.unpack_from("<I", buffer, 59)
        header["streamDBMipCount"] = stream_info & 0xF
        header["minMip"] = stream_info >> 4
    except struct.error as exc:
        raise _fail(
            "texture_stub_truncated",
            "BIM fixed header is truncated",
        ) from exc
    boolean_fields = (
        header["isEnvMap"],
        header["isStreamed"],
        header["unkBool"],
        header["noMips"],
        header["fftBloom"],
    )
    if (
        header["width"] <= 0
        or header["height"] <= 0
        or header["depth"] < 0
        or header["width"] > MAX_TEXTURE_DIMENSION
        or header["height"] > MAX_TEXTURE_DIMENSION
        or header["depth"] > MAX_TEXTURE_DIMENSION
        or header["mipCount"] <= 0
        or header["mipCount"] > MAX_MIP_COUNT
        or header["mipCount"]
        > max(header["width"], header["height"]).bit_length()
        or header["minMip"] >= header["mipCount"]
        or header["streamDBMipCount"] > header["mipCount"]
        or header["always7"] != 7
        or header["nullPad"] != 0
        or not math.isfinite(header["unkFloat1"])
        or any(value not in {0, 1} for value in boolean_fields)
        or (
            header["streamDBMipCount"] > 0
            and header["isStreamed"] != 1
        )
        or (header["noMips"] and header["mipCount"] != 1)
    ):
        raise _fail(
            "texture_stub_header_invalid",
            "BIM fixed-header values are outside the v21 bounds",
        )
    ledger_end = (
        BIM_HEADER_SIZE + header["mipCount"] * BIM_MIP_SIZE
    )
    if ledger_end > len(buffer):
        raise _fail(
            "texture_mip_ledger_truncated",
            "BIM mip ledger extends beyond the stub body",
        )

    mips = []
    offset = BIM_HEADER_SIZE
    streamed_cumulative_size = 0
    next_resident_coordinate = None
    for index in range(header["mipCount"]):
        try:
            (
                level,
                width,
                height,
                flag,
                decompressed_size,
                compressed,
                compressed_size,
                cumulative_streamdb,
            ) = struct.unpack_from("<q7i", buffer, offset)
        except struct.error as exc:
            raise _fail(
                "texture_mip_ledger_truncated",
                f"BIM mip row {index} is truncated",
            ) from exc
        if (
            level != index
            or width <= 0
            or height <= 0
            or width != max(1, header["width"] >> index)
            or height != max(1, header["height"] >> index)
            or decompressed_size <= 0
            or compressed_size < 0
            or cumulative_streamdb < 0
            or (
                index < header["streamDBMipCount"]
                and cumulative_streamdb != streamed_cumulative_size
            )
            or (
                index >= header["streamDBMipCount"]
                and next_resident_coordinate is not None
                and cumulative_streamdb != next_resident_coordinate
            )
            or (
                index < header["streamDBMipCount"]
                and compressed_size == 0
            )
            or compressed not in {0, 1}
            or (
                index < header["streamDBMipCount"]
                and compressed == 0
                and compressed_size != decompressed_size
            )
            or (
                index >= header["streamDBMipCount"]
                and compressed != 0
            )
            or (
                index >= header["streamDBMipCount"]
                and compressed_size not in {0, decompressed_size}
            )
        ):
            raise _fail(
                "texture_mip_ledger_invalid",
                f"BIM mip row {index} violates v21 ordering or size semantics",
            )
        block_bytes = SOURCE_BLOCK_BYTES.get(header["textureFormat"])
        if (
            block_bytes is not None
            and header["textureType"] == 0
            and header["depth"] in {0, 1}
            and decompressed_size
            != (
                max(1, (width + 3) // 4)
                * max(1, (height + 3) // 4)
                * block_bytes
            )
        ):
            raise _fail(
                "texture_mip_ledger_invalid",
                f"BIM mip row {index} byte count disagrees with its format",
            )
        mips.append(
            {
                "level": level,
                "w": width,
                "h": height,
                "flag": flag,
                "decompressedSize": decompressed_size,
                "isCompressed": compressed,
                "compressedSize": compressed_size,
                "cumStreamDB": cumulative_streamdb,
            }
        )
        offset += BIM_MIP_SIZE
        if index < header["streamDBMipCount"]:
            streamed_cumulative_size += compressed_size
        else:
            next_resident_coordinate = (
                cumulative_streamdb + decompressed_size
            )
    resident_tail = buffer[offset:]
    expected_resident = sum(
        row["decompressedSize"]
        for row in mips[header["streamDBMipCount"]:]
    )
    if len(resident_tail) != expected_resident:
        raise _fail(
            "texture_resident_tail_mismatch",
            "resident mip bytes do not match the BIM ledger",
        )
    return header, mips, resident_tail


def _load_stub_body(name: str, eternal: str, resources_path: str):
    entry = next(
        (
            entry
            for resource_name, _resource_type, entry
            in E.parse_resources_index(resources_path)
            if resource_name == name
        ),
        None,
    )
    if entry is None:
        raise KeyError(name)
    with open(resources_path, "rb") as source:
        source.seek(entry["data_offset"])
        raw = source.read(entry["data_size"])
    if entry["data_size"] != entry["data_size_unc"]:
        raw = E.oodle_decompress(
            raw, entry["data_size_unc"], eternal
        )
    return entry, raw


def load_stub(name: str, eternal: str, resources_path: str):
    """Legacy source wrapper returning parsed BIM metadata."""

    entry, raw = _load_stub_body(name, eternal, resources_path)
    return entry, parse_bim_stub(raw)


_STREAM_DATABASES = None


def streamdbs(eternal: str):
    global _STREAM_DATABASES
    if _STREAM_DATABASES is None:
        _STREAM_DATABASES = [
            E.StreamDBFile(path)
            for path in sorted(
                glob.glob(
                    os.path.join(eternal, "base", "*.streamdb")
                )
            )
        ]
    return _STREAM_DATABASES


def split_resident(mips, tail: bytes, first_resident: int):
    if type(tail) is not bytes:
        raise _fail(
            "texture_resident_tail_type",
            "resident mip tail must be exact immutable bytes",
        )
    output = []
    position = 0
    for mip in mips[first_resident:]:
        size = mip["decompressedSize"]
        output.append(
            (
                mip["w"],
                mip["h"],
                tail[position:position + size],
            )
        )
        position += size
    if position != len(tail):
        raise _fail(
            "texture_resident_tail_mismatch",
            "resident tail mis-split (%d != %d)"
            % (position, len(tail)),
        )
    return output


def decode_bc4_block(block: bytes):
    endpoint_0, endpoint_1 = block[0], block[1]
    bits = int.from_bytes(block[2:8], "little")
    if endpoint_0 > endpoint_1:
        palette = [endpoint_0, endpoint_1] + [
            (
                (7 - index) * endpoint_0
                + index * endpoint_1
            )
            // 7
            for index in range(1, 7)
        ]
    else:
        palette = [endpoint_0, endpoint_1] + [
            (
                (5 - index) * endpoint_0
                + index * endpoint_1
            )
            // 5
            for index in range(1, 5)
        ] + [0, 255]
    return [
        palette[(bits >> (3 * index)) & 7]
        for index in range(16)
    ]


def _decode_bc4_blocks_numpy(blocks_u8):
    """Vectorized decode of (N, 8) BC4 blocks -> (N, 16) uint8."""
    import numpy as np

    n = blocks_u8.shape[0]
    a0 = blocks_u8[:, 0].astype(np.int32)
    a1 = blocks_u8[:, 1].astype(np.int32)
    gt = a0 > a1
    pal = np.empty((n, 8), dtype=np.int32)
    pal[:, 0] = a0
    pal[:, 1] = a1
    for k in range(1, 5):
        pal[:, 1 + k] = np.where(gt, ((7 - k) * a0 + k * a1) // 7, ((5 - k) * a0 + k * a1) // 5)
    pal[:, 6] = np.where(gt, (2 * a0 + 5 * a1) // 7, 0)
    pal[:, 7] = np.where(gt, (a0 + 6 * a1) // 7, 255)
    bits = np.zeros(n, dtype=np.uint64)
    for b in range(6):
        bits |= blocks_u8[:, 2 + b].astype(np.uint64) << np.uint64(8 * b)
    shifts = (3 * np.arange(16, dtype=np.uint64))[None, :]
    indices = ((bits[:, None] >> shifts) & np.uint64(7)).astype(np.intp)
    return pal[np.arange(n)[:, None], indices].astype(np.uint8)


def _bc5_to_rgba_numpy(data: bytes, width: int, height: int):
    import numpy as np

    bw = max(1, (width + 3) // 4)
    bh = max(1, (height + 3) // 4)
    n = bw * bh
    raw = np.frombuffer(data, dtype=np.uint8, count=n * 16).reshape(n, 16)
    reds = _decode_bc4_blocks_numpy(raw[:, :8])
    greens = _decode_bc4_blocks_numpy(raw[:, 8:16])
    nx = reds.astype(np.float32) / 127.5 - 1.0
    ny = greens.astype(np.float32) / 127.5 - 1.0
    nz = np.sqrt(np.maximum(0.0, 1.0 - nx * nx - ny * ny))
    blues = np.rint((nz + 1.0) * 127.5).astype(np.uint8)
    blocks = np.stack((reds, greens, blues, reds), axis=-1)  # (N, 16, 4)
    img = blocks.reshape(bh, bw, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 4)
    return img[:height, :width, :]


def _bc4_to_rgba_numpy(data: bytes, width: int, height: int):
    import numpy as np

    bw = max(1, (width + 3) // 4)
    bh = max(1, (height + 3) // 4)
    n = bw * bh
    raw = np.frombuffer(data, dtype=np.uint8, count=n * 8).reshape(n, 8)
    vals = _decode_bc4_blocks_numpy(raw)
    alpha = np.full_like(vals, 255)
    blocks = np.stack((vals, vals, vals, alpha), axis=-1)
    img = blocks.reshape(bh, bw, 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(bh * 4, bw * 4, 4)
    return img[:height, :width, :]


def _cook_bc5_mip(data: bytes, width: int, height: int) -> bytes:
    try:
        rgba = _bc5_to_rgba_numpy(data, width, height)
    except ImportError:
        rgba = bc5_to_rgba(data, width, height)
    return B.encode_mip(rgba, width, height, B.FMT_BC3)


def _cook_bc4_mip(data: bytes, width: int, height: int) -> bytes:
    try:
        rgba = _bc4_to_rgba_numpy(data, width, height)
    except ImportError:
        rgba = bc4_to_rgba(data, width, height)
    return B.encode_mip(rgba, width, height, B.FMT_BC1)


def bc5_to_rgba(data: bytes, width: int, height: int):
    pixels = [(0, 0, 0, 255)] * (width * height)
    block_width = max(1, (width + 3) // 4)
    for block_index in range(len(data) // 16):
        reds = decode_bc4_block(
            data[block_index * 16:block_index * 16 + 8]
        )
        greens = decode_bc4_block(
            data[
                block_index * 16 + 8:
                block_index * 16 + 16
            ]
        )
        block_x = (block_index % block_width) * 4
        block_y = (block_index // block_width) * 4
        for index in range(16):
            x = block_x + (index % 4)
            y = block_y + (index // 4)
            if x < width and y < height:
                red = reds[index]
                green = greens[index]
                normal_x = red / 127.5 - 1
                normal_y = green / 127.5 - 1
                normal_z = max(
                    0.0,
                    1 - normal_x * normal_x - normal_y * normal_y,
                ) ** 0.5
                pixels[y * width + x] = (
                    red,
                    green,
                    int(round((normal_z + 1) * 127.5)),
                    red,
                )
    return pixels


def bc5_color_alpha_to_rgba(data: bytes, width: int, height: int):
    """Recombine an Eternal BC5 EFFECT texture as (R,R,R,G) RGBA pixels.

    Eternal particle/effect BC5 textures are NOT normal maps: they pack
    R = grayscale luminance/colour and G = opacity (DIRECT, the
    eternal-fx-textures crack: bfg_rays R=const-255 + G=the ray shapes;
    muzzle_gauss G=clean silhouette).  The 2016 target is BC3 with RGB=R
    (runtime-tinted by the particle colour) and A=G.
    """

    pixels = [(0, 0, 0, 0)] * (width * height)
    block_width = max(1, (width + 3) // 4)
    for block_index in range(len(data) // 16):
        reds = decode_bc4_block(
            data[block_index * 16:block_index * 16 + 8]
        )
        greens = decode_bc4_block(
            data[
                block_index * 16 + 8:
                block_index * 16 + 16
            ]
        )
        block_x = (block_index % block_width) * 4
        block_y = (block_index // block_width) * 4
        for index in range(16):
            x = block_x + (index % 4)
            y = block_y + (index // 4)
            if x < width and y < height:
                value = reds[index]
                pixels[y * width + x] = (
                    value,
                    value,
                    value,
                    greens[index],
                )
    return pixels


def bc4_to_rgba(data: bytes, width: int, height: int):
    pixels = [(0, 0, 0, 255)] * (width * height)
    block_width = max(1, (width + 3) // 4)
    for block_index in range(len(data) // 8):
        values = decode_bc4_block(
            data[block_index * 8:block_index * 8 + 8]
        )
        block_x = (block_index % block_width) * 4
        block_y = (block_index // block_width) * 4
        for index in range(16):
            x = block_x + (index % 4)
            y = block_y + (index // 4)
            if x < width and y < height:
                value = values[index]
                pixels[y * width + x] = (
                    value,
                    value,
                    value,
                    255,
                )
    return pixels


def _texture_source(name: str, eternal: str, resources_path: str):
    entry, stub_body = _load_stub_body(name, eternal, resources_path)
    header, mips, resident_tail = parse_bim_stub(stub_body)
    chain = []
    base = E.calculate_streamdb_index(
        entry["stream_hash"], header["streamDBMipCount"]
    )
    for mip_index in range(header["minMip"], header["streamDBMipCount"]):
        mip = mips[mip_index]
        payload = None
        for stream_database in streamdbs(eternal):
            located = stream_database.locate(
                base - mip_index, mip["compressedSize"]
            )
            if located:
                payload = stream_database.get_chunk(located)
                if mip["isCompressed"]:
                    payload = E.oodle_decompress(
                        payload,
                        mip["decompressedSize"],
                        eternal,
                    )
                break
        if payload is None:
            raise LookupError(
                "streamdb miss for mip %d of %s"
                % (mip_index, name)
            )
        chain.append((mip["w"], mip["h"], payload))
    chain += split_resident(
        mips,
        resident_tail,
        header["streamDBMipCount"],
    )
    return stub_body, header, chain


def _texture_chain(name: str, eternal: str, resources_path: str):
    """Legacy helper retaining the parsed-header/chain return shape."""

    _stub_body, header, chain = _texture_source(
        name, eternal, resources_path
    )
    return header, chain


def _source_block_bytes(source_format: int) -> int:
    block_bytes = SOURCE_BLOCK_BYTES.get(source_format)
    if block_bytes is not None:
        return block_bytes
    raise _fail(
        "texture_format_unsupported",
        "no conversion rule for Eternal textureFormat %d"
        % source_format,
    )


def _validate_decoded_mips(
    header,
    mips,
    resident_tail: bytes,
    decoded_mips,
):
    if (
        isinstance(decoded_mips, (str, bytes, bytearray))
        or not isinstance(decoded_mips, Sequence)
    ):
        raise _fail(
            "texture_mip_chain_type",
            "decoded mip chain must be an ordered sequence",
        )
    chain = tuple(decoded_mips)
    if len(chain) != len(mips):
        raise _fail(
            "texture_mip_chain_count",
            "decoded mip count differs from the BIM ledger",
        )
    block_bytes = _source_block_bytes(header["textureFormat"])
    normalized = []
    resident_position = 0
    for index, (row, expected) in enumerate(zip(chain, mips)):
        if type(row) is not tuple or len(row) != 3:
            raise _fail(
                "texture_mip_row_type",
                f"decoded mip {index} must be an exact (width, height, bytes) tuple",
            )
        width, height, data = row
        if (
            isinstance(width, bool)
            or not isinstance(width, int)
            or isinstance(height, bool)
            or not isinstance(height, int)
            or type(data) is not bytes
        ):
            raise _fail(
                "texture_mip_row_type",
                f"decoded mip {index} has non-exact dimensions or body bytes",
            )
        if width != expected["w"] or height != expected["h"]:
            raise _fail(
                "texture_mip_dimensions_mismatch",
                f"decoded mip {index} dimensions disagree with the BIM ledger",
            )
        expected_size = (
            max(1, (width + 3) // 4)
            * max(1, (height + 3) // 4)
            * block_bytes
        )
        if (
            len(data) != expected["decompressedSize"]
            or len(data) != expected_size
        ):
            raise _fail(
                "texture_mip_size_mismatch",
                f"decoded mip {index} byte count disagrees with its format and ledger",
            )
        if index >= header["streamDBMipCount"]:
            resident_end = (
                resident_position + expected["decompressedSize"]
            )
            if data != resident_tail[resident_position:resident_end]:
                raise _fail(
                    "texture_resident_body_mismatch",
                    f"decoded resident mip {index} differs from its BIM body",
                )
            resident_position = resident_end
        normalized.append((width, height, data))
    if resident_position != len(resident_tail):
        raise _fail(
            "texture_resident_tail_mismatch",
            "decoded resident mips do not consume the exact BIM tail",
        )
    return tuple(normalized)


def _cook_from_bytes(
    bim_stub_body: bytes,
    decoded_mips,
    source_file_time: int = 0x11111111,
) -> bytes:
    """Validated implementation for :func:`cook_from_bytes`."""

    if (
        isinstance(source_file_time, bool)
        or not isinstance(source_file_time, int)
        or not 0 <= source_file_time <= 0xFFFFFFFF
    ):
        raise _fail(
            "texture_timestamp_invalid",
            "source file time must be an unsigned 32-bit integer",
        )
    header, mips, resident_tail = parse_bim_stub(bim_stub_body)
    # An authored minimum mip can leave the highest streamed levels
    # uninstalled. Only accept the exact suffix, checking every surviving
    # size and every byte of the resident tail against the original stub.
    first = header["minMip"]
    if (0 < first <= header["streamDBMipCount"] and isinstance(decoded_mips, Sequence)
            and len(decoded_mips) == len(mips) - first):
        mips = mips[first:]
        header.update(width=mips[0]["w"], height=mips[0]["h"], mipCount=len(mips),
                      streamDBMipCount=header["streamDBMipCount"] - first)
    if (
        header["textureType"] != 0
        or header["depth"] not in {0, 1}
    ):
        raise _fail(
            "texture_depth_unsupported",
            "offline cooker currently supports exact 2D BIM bodies only",
        )
    chain = _validate_decoded_mips(
        header,
        mips,
        resident_tail,
        decoded_mips,
    )
    source_format = header["textureFormat"]
    image = B.Bimage(
        source_file_time=source_file_time,
        width=header["width"],
        height=header["height"],
    )

    if source_format in PASSTHROUGH:
        destination_format = PASSTHROUGH[source_format]
        for width, height, data in chain:
            if width < 4 or height < 4:
                break
            image.mips.append(
                B.BimageMip(
                    level=len(image.mips),
                    dest_z=0,
                    width=width,
                    height=height,
                    data=data,
                )
            )
    elif source_format == 25:
        destination_format = B.FMT_BC3
        for width, height, data in chain:
            if width < 4 or height < 4:
                break
            image.mips.append(
                B.BimageMip(
                    level=len(image.mips),
                    dest_z=0,
                    width=width,
                    height=height,
                    data=_cook_bc5_mip(data, width, height),
                )
            )
    elif source_format == 24:
        destination_format = B.FMT_BC1
        for width, height, data in chain:
            if width < 4 or height < 4:
                break
            image.mips.append(
                B.BimageMip(
                    level=len(image.mips),
                    dest_z=0,
                    width=width,
                    height=height,
                    data=_cook_bc4_mip(data, width, height),
                )
            )
    else:  # pragma: no cover - _source_block_bytes rejects this first
        raise _fail(
            "texture_format_unsupported",
            "no conversion rule for Eternal textureFormat %d"
            % source_format,
        )
    if not image.mips:
        raise _fail(
            "texture_output_empty",
            "BIM chain contains no block-compressed mip at least 4x4",
        )
    image.fmt_block = bytes(
        [
            destination_format,
            0,
            0,
            0,
            5,
            0,
            0,
            0,
            0,
            0,
        ]
    )
    blob = B.serialize(image)
    try:
        parsed = B.parse(blob)
    except B.BimageError as exc:
        raise _fail(
            "texture_output_readback_failed",
            "cooked bimage failed structural readback",
        ) from exc
    if B.serialize(parsed) != blob:
        raise _fail(
            "texture_output_readback_failed",
            "cooked bimage changed during structural readback",
        )
    return blob


def cook_from_bytes(
    bim_stub_body: bytes,
    decoded_mips,
    source_file_time: int = 0x11111111,
) -> bytes:
    """Cook exact offline BIM/mip bodies into one DOOM 2016 bimage."""

    try:
        return _cook_from_bytes(
            bim_stub_body,
            decoded_mips,
            source_file_time,
        )
    except TextureCodecError:
        raise
    except (
        AssertionError,
        B.BimageError,
        IndexError,
        KeyError,
        OverflowError,
        TypeError,
        ValueError,
        struct.error,
    ) as exc:
        raise _fail(
            "texture_conversion_failed",
            "validated BIM inputs failed deterministic image conversion",
        ) from exc


def cook_effect_from_bytes(
    bim_stub_body: bytes,
    decoded_mips,
    source_file_time: int = 0x11111111,
) -> bytes:
    """Cook one Eternal EFFECT texture into a DOOM 2016 bimage.

    Identical to :func:`cook_from_bytes` except for the BC5 rule: effect
    BC5 sources recombine as colour/alpha (RGB=R, A=G via
    :func:`bc5_color_alpha_to_rgba`) rather than as a reconstructed normal
    map, per the eternal-fx-textures crack.  Block-passthrough formats are
    unchanged.
    """

    try:
        header, mips, resident_tail = parse_bim_stub(bim_stub_body)
        if header["textureType"] != 0 or header["depth"] not in {0, 1}:
            raise _fail(
                "texture_depth_unsupported",
                "offline cooker currently supports exact 2D BIM bodies only",
            )
        chain = _validate_decoded_mips(
            header,
            mips,
            resident_tail,
            decoded_mips,
        )
        source_format = header["textureFormat"]
        if source_format != 25:
            return _cook_from_bytes(
                bim_stub_body,
                decoded_mips,
                source_file_time,
            )
        image = B.Bimage(
            source_file_time=source_file_time,
            width=header["width"],
            height=header["height"],
        )
        destination_format = B.FMT_BC3
        for width, height, data in chain:
            if width < 4 or height < 4:
                break
            image.mips.append(
                B.BimageMip(
                    level=len(image.mips),
                    dest_z=0,
                    width=width,
                    height=height,
                    data=B.encode_mip(
                        bc5_color_alpha_to_rgba(data, width, height),
                        width,
                        height,
                        destination_format,
                    ),
                )
            )
        if not image.mips:
            raise _fail(
                "texture_output_empty",
                "BIM chain contains no block-compressed mip at least 4x4",
            )
        image.fmt_block = bytes(
            [destination_format, 0, 0, 0, 5, 0, 0, 0, 0, 0]
        )
        blob = B.serialize(image)
        parsed = B.parse(blob)
        if B.serialize(parsed) != blob:
            raise _fail(
                "texture_output_readback_failed",
                "cooked bimage changed during structural readback",
            )
        return blob
    except TextureCodecError:
        raise
    except (
        AssertionError,
        B.BimageError,
        IndexError,
        KeyError,
        OverflowError,
        TypeError,
        ValueError,
        struct.error,
    ) as exc:
        raise _fail(
            "texture_conversion_failed",
            "validated BIM inputs failed deterministic effect conversion",
        ) from exc


def cook(
    name_substring: str,
    output_path: str,
    ts: int = 0x11111111,
):
    """Cook the first matching Eternal image into a DOOM 2016 bimage."""

    eternal = E.read_paths()["$ETERNAL_INSTALL"]
    resources_path = os.path.join(
        eternal, "base", "gameresources.resources"
    )
    matches = [
        name
        for name, resource_type, _entry
        in E.parse_resources_index(resources_path)
        if resource_type == "image"
        and name_substring.lower() in name.lower()
    ]
    if not matches:
        raise SystemExit(
            "no image entry matches %r" % name_substring
        )
    name = matches[0]
    stub_body, _header, chain = _texture_source(
        name, eternal, resources_path
    )
    try:
        blob = cook_from_bytes(
            stub_body,
            tuple(chain),
            source_file_time=ts,
        )
    except TextureCodecError as exc:
        if exc.code == "texture_format_unsupported":
            raise SystemExit(str(exc)) from exc
        raise
    with open(output_path, "wb") as output:
        output.write(blob)
