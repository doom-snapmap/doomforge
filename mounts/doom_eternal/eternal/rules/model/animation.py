"""Eternal md6anim normalization and DOOM 2016 conversion wrapper."""

from __future__ import annotations

import struct

from mounts.sdk.doom2016.anim.anim_r1 import HDR_U16, R, convert_eternal_to_2016, parse_container, parse_eternal
from mounts.sdk.doom2016.units import UNITS_PER_METRE


DEFAULT_SKELETON = (
    b"md6/objects/syncentities/syncentity11/assets/mesh/"
    b"syncentity11.md6skl"
)


class AnimationCodecError(ValueError):
    """An offline Eternal animation body is malformed or unsupported."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


def _fail(code: str, message: str) -> AnimationCodecError:
    return AnimationCodecError(code, message)


def _validate_source_bytes(source_bytes: bytes) -> None:
    if type(source_bytes) is not bytes:
        raise _fail(
            "animation_source_type",
            "animation source must be exact immutable bytes",
        )
    if len(source_bytes) < 56:
        raise _fail(
            "animation_source_truncated",
            "animation source is shorter than its variable container header",
        )
    try:
        name_length = struct.unpack_from("<I", source_bytes, 0)[0]
    except struct.error as exc:
        raise _fail(
            "animation_source_truncated",
            "animation source has no skeleton-name length",
        ) from exc
    fixed_offset = 4 + name_length
    if (
        name_length == 0
        or fixed_offset > len(source_bytes)
        or fixed_offset + 52 > len(source_bytes)
    ):
        raise _fail(
            "animation_container_layout_invalid",
            "skeleton name or fixed animation container fields are out of bounds",
        )
    skeleton = source_bytes[4:fixed_offset]
    if b"\x00" in skeleton:
        raise _fail(
            "animation_skeleton_name_invalid",
            "source skeleton name contains a NUL byte",
        )
    total = struct.unpack_from("<I", source_bytes, fixed_offset + 48)[0]
    blob_offset = fixed_offset + 52
    if total < 0x94 or blob_offset + total > len(source_bytes):
        raise _fail(
            "animation_blob_size_invalid",
            "declared animation blob does not fit the source container",
        )
    blob = source_bytes[blob_offset:blob_offset + total]
    if struct.unpack_from("<I", blob, 8)[0] != total:
        raise _fail(
            "animation_blob_size_invalid",
            "inner and outer animation blob sizes disagree",
        )


def normalize_eternal_u32_table(blob):
    """Normalize Eternal's u32 frameset offsets to the 2016 u16 table."""

    output = bytearray(blob)
    reader = R("<")
    header = dict(
        zip(HDR_U16, reader.u16a(output, 0xC, 13))
    )
    table_offset = header["frameSetOffsetTblOffset"]
    frameset_count = header["numFrameSets"]
    size = header["size"]
    total = reader.u32(output, 8)
    count = frameset_count + 1
    if table_offset + count * 4 > len(output):
        return bytes(output)

    entries = list(
        struct.unpack_from(
            "<%dI" % count, output, table_offset
        )
    )
    blocks = [entry * 0x10 for entry in entries]
    if not (
        blocks[0] == size
        and blocks[-1] == total
        and all(
            blocks[index] < blocks[index + 1]
            for index in range(count - 1)
        )
        and all(entry < 0x10000 for entry in entries)
        and table_offset + count * 4 <= size
    ):
        return bytes(output)

    struct.pack_into(
        "<%dH" % count, output, table_offset, *entries
    )
    for index in range(
        table_offset + count * 2,
        table_offset + count * 4,
    ):
        output[index] = 0
    return bytes(output)


def _parse_eternal_normalized_bytes(source_bytes: bytes):
    _validate_source_bytes(source_bytes)
    try:
        eternal = parse_eternal(source_bytes)
        eternal["blob"] = normalize_eternal_u32_table(
            eternal["blob"]
        )
    except (AssertionError, IndexError, KeyError, ValueError, struct.error) as exc:
        raise _fail(
            "animation_layout_invalid",
            "animation header, table, or frameset layout is malformed",
        ) from exc
    return eternal


def parse_eternal_normalized(path):
    with open(path, "rb") as source:
        return _parse_eternal_normalized_bytes(source.read())


def convert_clip_bytes(
    source_bytes: bytes,
    new_skel_name: bytes,
    *,
    scale: float = 1.0,
):
    """Convert one exact Eternal clip body without filesystem access."""

    if (
        type(new_skel_name) is not bytes
        or not new_skel_name
        or b"\x00" in new_skel_name
    ):
        raise _fail(
            "animation_target_skeleton_invalid",
            "target skeleton name must be nonempty exact NUL-free bytes",
        )
    eternal = _parse_eternal_normalized_bytes(source_bytes)
    try:
        output = convert_eternal_to_2016(
            eternal, new_skel_name, unit_scale=UNITS_PER_METRE * scale
        )
        parsed = parse_container(output)
    except AnimationCodecError:
        raise
    except (AssertionError, IndexError, KeyError, ValueError, struct.error) as exc:
        raise _fail(
            "animation_conversion_failed",
            "animation typed layout could not be converted losslessly",
        ) from exc
    if (
        parsed["skel"] != new_skel_name
        or parsed["total"] != len(parsed["blob"])
        or len(output)
        != 44 + len(new_skel_name) + parsed["total"] + len(parsed["trailing"])
    ):
        raise _fail(
            "animation_output_readback_failed",
            "converted animation failed structural readback",
        )
    return output


def convert_clip(path, new_skel_name=DEFAULT_SKELETON):
    """Legacy path wrapper over :func:`convert_clip_bytes`."""

    with open(path, "rb") as source:
        source_bytes = source.read()
    return convert_clip_bytes(source_bytes, new_skel_name)
