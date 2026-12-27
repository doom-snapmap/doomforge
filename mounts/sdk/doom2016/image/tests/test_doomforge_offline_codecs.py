"""Body-oriented Doomforge codec coverage.

The fixtures are synthetic and independently redistributable.  They exercise
the immutable-body APIs without consulting a game install or scratch tree.
"""

from __future__ import annotations

import struct

import pytest

from mounts.doom_eternal.eternal.rules.model import animation
from mounts.sdk.doom2016.image import bimage
from mounts.doom_eternal.eternal.rules.model import mesh
from mounts.doom_eternal.eternal.rules import texture


def _mesh_geometry_body() -> bytes:
    blob = bytearray(48)
    struct.pack_into("<4H", blob, 0, 0, 0, 0, 0)
    struct.pack_into("<4H", blob, 8, 65535, 0, 0, 0)
    blob[16:24] = bytes(
        (128, 128, 255, 0x21, 255, 128, 128, 0x81)
    )
    blob[24:32] = bytes(
        (128, 255, 128, 0x43, 128, 128, 255, 0xC2)
    )
    struct.pack_into("<2H", blob, 32, 0, 0)
    struct.pack_into("<2H", blob, 36, 65535, 65535)
    blob[40:44] = bytes((0, 1, 2, 3))
    blob[44:48] = bytes((0, 1, 2, 3))
    return bytes(blob)


def _mesh_stub_body(geometry_size: int = 48) -> bytes:
    skeleton_name = b"md6/synthetic/arachnotron.md6skl"
    bone_numbers = bytes((2, 0, 3, 1, 4, 5))
    output = bytearray()
    output += struct.pack("<I", len(skeleton_name))
    output += skeleton_name
    output += struct.pack("<6f", -1.0, -1.0, -1.0, 1.0, 1.0, 1.0)
    output += b"\x00"
    output += struct.pack("<I", 0)
    output += struct.pack("<H", len(bone_numbers))
    output += bone_numbers
    output += b"\x00" * 32
    output += struct.pack("<2f", 0.0, 0.0)
    output += b"\x00" * 48
    output += struct.pack("<I", 2)

    lod_metadata = (
        0.0,
        0.0,
        0.0,
        1.0,
        1.0,
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        1.0,
    )
    for name, material, joint_offset in (
        (b"left", b"models/synthetic/left", 0),
        (b"right", b"models/synthetic/right", 2),
    ):
        output += struct.pack("<I", len(name)) + name
        output += struct.pack("<I", len(material)) + material
        joint_window = bytearray(21)
        struct.pack_into("<II", joint_window, 9, joint_offset, 4)
        output += joint_window
        output += struct.pack("<III", 0, 1, 0)
        output += struct.pack("<13f", *lod_metadata)
        output += struct.pack("<2H", 0, 0)
        output += b"\x00" * 8
        output += b"\x00" * 8
        output += b"\x00" * 13

    footer = bytearray(struct.pack("<I", 1))
    for index in range(5):
        if index == 0:
            footer += struct.pack("<HHII", 0, 0, geometry_size, 0)
            footer += struct.pack(
                "<9I",
                0,
                0,
                0,
                0,
                0,
                16,
                32,
                40,
                48,
            )
        else:
            footer += b"\x00" * 48
    for index in range(5):
        footer += (
            struct.pack("<4I", 2, geometry_size, 0, 0)
            if index == 0
            else b"\x00" * 16
        )
    assert len(footer) == 324
    return bytes(output + footer)


def _eternal_animation_body() -> bytes:
    blob = bytearray(0xE0)
    struct.pack_into("<I", blob, 8, len(blob))
    struct.pack_into(
        "<13H",
        blob,
        0xC,
        0xB0,
        0,
        1,
        30,
        1,
        0xA8,
        0xA8,
        0xA8,
        0xA8,
        0xA8,
        0xA8,
        0,
        0,
    )
    struct.pack_into("<12f", blob, 0x28, *range(1, 13))
    struct.pack_into(
        "<12f",
        blob,
        0x58,
        -1.0,
        -2.0,
        -3.0,
        4.0,
        5.0,
        6.0,
        7.0,
        8.0,
        9.0,
        10.0,
        11.0,
        12.0,
    )
    struct.pack_into("<H", blob, 0x90, 1)
    struct.pack_into("<H", blob, 0x92, 0x1234)
    # All eight channels point to the empty joint map at 0xA4.
    struct.pack_into("<8H", blob, 0x94, *([0x14] * 8))
    struct.pack_into("<2I", blob, 0xA8, 0xB, 0xE)
    struct.pack_into(
        "<19H",
        blob,
        0xB0,
        *(0x30 for _ in range(12)),
        0,
        0,
        0,
        0,
        0x30,
        0,
        1,
    )
    blob[0xD6:0xE0] = b"_FRAMESET_"

    skeleton_name = b"eternal/synthetic.md6skl"
    output = bytearray()
    output += struct.pack("<I", len(skeleton_name))
    output += skeleton_name
    output += struct.pack(
        "<6f", -1.0, -2.0, -3.0, 1.0, 2.0, 3.0
    )
    output += struct.pack(
        "<6f", -0.5, -0.25, -0.125, 0.5, 0.25, 0.125
    )
    output += struct.pack("<I", len(blob))
    output += blob
    output += b"\x00\x00"
    return bytes(output)


def _bc_bytes(width: int, height: int, block_bytes: int, seed: int) -> bytes:
    size = (
        max(1, (width + 3) // 4)
        * max(1, (height + 3) // 4)
        * block_bytes
    )
    return bytes((seed + index) & 0xFF for index in range(size))


def _bim_stub(
    chain,
    *,
    source_format: int = 33,
    streamed_mips: int = 0,
    depth: int = 1,
    is_streamed: int | None = None,
) -> bytes:
    width, height, _data = chain[0]
    header = bytearray(63)
    header[:4] = b"BIM\x15"
    struct.pack_into(
        "<6i",
        header,
        4,
        0,
        0,
        width,
        height,
        depth,
        len(chain),
    )
    struct.pack_into("<q", header, 28, 0)
    struct.pack_into("<f", header, 36, 0.0)
    struct.pack_into("<3i", header, 41, source_format, 7, 0)
    struct.pack_into("<h", header, 53, 0)
    header[55:59] = bytes(
        (
            bool(streamed_mips)
            if is_streamed is None
            else is_streamed,
            0,
            0,
            0,
        )
    )
    struct.pack_into("<i", header, 59, streamed_mips)

    ledger = bytearray()
    cumulative_streamed_size = 0
    resident_coordinate = 0
    for level, (mip_width, mip_height, data) in enumerate(chain):
        streamed = level < streamed_mips
        compressed_size = len(data) if streamed else 0
        cumulative = (
            cumulative_streamed_size
            if streamed
            else resident_coordinate
        )
        ledger += struct.pack(
            "<q7i",
            level,
            mip_width,
            mip_height,
            0,
            len(data),
            0,
            compressed_size,
            cumulative,
        )
        if streamed:
            cumulative_streamed_size += compressed_size
        else:
            resident_coordinate += len(data)
    resident = b"".join(data for _width, _height, data in chain[streamed_mips:])
    return bytes(header + ledger + resident)


def test_mesh_body_api_matches_legacy_decode_core(monkeypatch):
    geometry = _mesh_geometry_body()
    stub_body = _mesh_stub_body()
    expected = mesh.decode_lod0_from_bytes(geometry, stub_body)
    parsed_stub = mesh.E.parse_mesh_stub(stub_body)
    monkeypatch.setattr(
        mesh.E,
        "extract_lod0",
        lambda _name: (geometry, {"stub": parsed_stub}),
    )

    assert mesh.decode_lod0("synthetic") == expected
    assert expected[0]["verts"][0][5] == bytes((1, 3, 0, 2))
    assert expected[1]["verts"][0][5] == bytes((0, 2, 4, 5))


def test_mesh_body_api_never_uses_source_discovery(monkeypatch):
    monkeypatch.setattr(
        mesh.E,
        "extract_lod0",
        lambda *_args, **_kwargs: pytest.fail("source discovery was called"),
    )
    assert len(
        mesh.decode_lod0_from_bytes(
            _mesh_geometry_body(),
            _mesh_stub_body(),
        )
    ) == 2


def test_mesh_body_api_exposes_exact_immutable_material_bindings():
    meshes, materials = mesh.decode_lod0_with_materials(
        _mesh_geometry_body(),
        _mesh_stub_body(),
    )
    assert [row["name"] for row in meshes] == ["left", "right"]
    assert dict(materials) == {
        "left": b"models/synthetic/left",
        "right": b"models/synthetic/right",
    }
    with pytest.raises(TypeError):
        materials["left"] = b"changed"


@pytest.mark.parametrize(
    ("geometry_mutation", "stub_mutation", "code"),
    [
        (
            lambda body: bytearray(body),
            lambda body: body,
            "mesh_geometry_type",
        ),
        (
            lambda body: body,
            lambda body: body[:100],
            "mesh_stub_truncated",
        ),
        (
            lambda body: body[:-1],
            lambda body: body,
            "mesh_stream_layout_invalid",
        ),
        (
            lambda body: body,
            lambda body: (
                body[:-76]
                + struct.pack("<I", 49)
                + body[-72:]
            ),
            "mesh_geometry_size_mismatch",
        ),
        (
            lambda body: body[:40] + b"\x04" + body[41:],
            lambda body: body,
            "mesh_blend_index_invalid",
        ),
    ],
)
def test_mesh_body_api_rejects_malformed_sizes_and_layouts(
    geometry_mutation,
    stub_mutation,
    code,
):
    with pytest.raises(mesh.MeshDecodeError) as raised:
        mesh.decode_lod0_from_bytes(
            geometry_mutation(_mesh_geometry_body()),
            stub_mutation(_mesh_stub_body()),
        )
    assert raised.value.code == code


def test_animation_body_api_matches_legacy_path_wrapper(tmp_path):
    source_bytes = _eternal_animation_body()
    target_skeleton = b"md6/synthetic/arachnotron.md6skl"
    source_path = tmp_path / "synthetic.md6anim"
    source_path.write_bytes(source_bytes)

    from_bytes = animation.convert_clip_bytes(
        source_bytes,
        target_skeleton,
    )
    from_path = animation.convert_clip(
        source_path,
        target_skeleton,
    )

    assert from_path == from_bytes
    parsed = animation.parse_container(from_bytes)
    assert parsed["skel"] == target_skeleton
    assert parsed["blob"][0x90:0x94] == b"\x00\x01\x12\x34"


@pytest.mark.parametrize(
    ("mutation", "code"),
    [
        (lambda body: bytearray(body), "animation_source_type"),
        (lambda body: body[:20], "animation_source_truncated"),
        (
            lambda body: (
                body[:52 + len(b"eternal/synthetic.md6skl")]
                + struct.pack("<I", 0xFFFFFFFF)
                + body[56 + len(b"eternal/synthetic.md6skl"):]
            ),
            "animation_blob_size_invalid",
        ),
        (
            lambda body: (
                body[:64 + len(b"eternal/synthetic.md6skl")]
                + struct.pack("<I", 1)
                + body[68 + len(b"eternal/synthetic.md6skl"):]
            ),
            "animation_blob_size_invalid",
        ),
    ],
)
def test_animation_body_api_rejects_malformed_sizes(mutation, code):
    with pytest.raises(animation.AnimationCodecError) as raised:
        animation.convert_clip_bytes(
            mutation(_eternal_animation_body()),
            b"md6/synthetic/target.md6skl",
        )
    assert raised.value.code == code


def test_animation_body_api_rejects_non_bytes_target_name():
    with pytest.raises(animation.AnimationCodecError) as raised:
        animation.convert_clip_bytes(
            _eternal_animation_body(),
            "md6/not-bytes.md6skl",
        )
    assert raised.value.code == "animation_target_skeleton_invalid"


def test_texture_body_cooker_passthrough_and_legacy_wrapper(
    tmp_path,
    monkeypatch,
):
    chain = (
        (8, 8, _bc_bytes(8, 8, 8, 3)),
        (4, 4, _bc_bytes(4, 4, 8, 77)),
    )
    stub = _bim_stub(chain, source_format=33)
    pure = texture.cook_from_bytes(
        stub,
        chain,
        source_file_time=0x11223344,
    )

    expected_image = bimage.Bimage(
        source_file_time=0x11223344,
        width=8,
        height=8,
        fmt_block=bytes((bimage.FMT_BC1, 0, 0, 0, 5, 0, 0, 0, 0, 0)),
        mips=[
            bimage.BimageMip(0, 0, 8, 8, chain[0][2]),
            bimage.BimageMip(1, 0, 4, 4, chain[1][2]),
        ],
    )
    assert pure == bimage.serialize(expected_image)

    monkeypatch.setattr(
        texture.E,
        "read_paths",
        lambda: {"$ETERNAL_INSTALL": "synthetic"},
    )
    monkeypatch.setattr(
        texture.E,
        "parse_resources_index",
        lambda _path: iter((("synthetic_image", "image", {}),)),
    )
    monkeypatch.setattr(
        texture,
        "_texture_source",
        lambda *_args: (stub, texture.parse_bim_stub(stub)[0], list(chain)),
    )
    calls = []
    real_cook = texture.cook_from_bytes

    def recording_cook(*args, **kwargs):
        calls.append((args, kwargs))
        return real_cook(*args, **kwargs)

    monkeypatch.setattr(texture, "cook_from_bytes", recording_cook)
    output = tmp_path / "synthetic.bimage"
    texture.cook(
        "synthetic_image",
        str(output),
        ts=0x11223344,
    )
    assert output.read_bytes() == pure
    assert len(calls) == 1


def test_texture_body_cooker_bc5_conversion_is_deterministic():
    red = bytes((255, 0)) + b"\x00" * 6
    green = bytes((0, 255)) + b"\x00" * 6
    chain = ((4, 4, red + green),)
    stub = _bim_stub(chain, source_format=25)

    first = texture.cook_from_bytes(stub, chain)
    second = texture.cook_from_bytes(stub, chain)
    parsed = bimage.parse(first)

    assert first == second
    assert parsed.fmt == bimage.FMT_BC3
    assert parsed.mips[0].data == bimage.encode_mip(
        texture.bc5_to_rgba(chain[0][2], 4, 4),
        4,
        4,
        bimage.FMT_BC3,
    )


def test_texture_body_cooker_accepts_eternal_bc3_srgb_format_34():
    chain = ((4, 4, _bc_bytes(4, 4, 16, 37)),)
    stub = _bim_stub(chain, source_format=34)

    cooked = texture.cook_from_bytes(stub, chain)
    parsed = bimage.parse(cooked)

    assert parsed.fmt == bimage.FMT_BC3
    assert parsed.mips[0].data == chain[0][2]


def test_texture_body_cooker_accepts_ordered_streamed_and_resident_mips():
    chain = (
        (8, 8, _bc_bytes(8, 8, 8, 9)),
        (4, 4, _bc_bytes(4, 4, 8, 91)),
    )
    stub = _bim_stub(
        chain,
        source_format=33,
        streamed_mips=1,
    )

    cooked = texture.cook_from_bytes(stub, chain)
    parsed = bimage.parse(cooked)

    assert [mip.data for mip in parsed.mips] == [
        chain[0][2],
        chain[1][2],
    ]


def test_texture_accepts_eternal_depth_zero_as_2d():
    chain = (
        (8, 8, _bc_bytes(8, 8, 8, 9)),
        (4, 4, _bc_bytes(4, 4, 8, 91)),
    )
    stub = _bim_stub(
        chain,
        source_format=33,
        streamed_mips=1,
        depth=0,
    )

    header, _mips, _resident = texture.parse_bim_stub(stub)
    cooked = texture.cook_from_bytes(stub, chain)

    assert header["depth"] == 0
    assert bimage.parse(cooked).width == 8


def test_texture_accepts_resident_coordinate_and_streamed_flag_without_mips():
    chain = (
        (8, 8, _bc_bytes(8, 8, 8, 9)),
        (4, 4, _bc_bytes(4, 4, 8, 91)),
        (2, 2, _bc_bytes(2, 2, 8, 17)),
    )
    fully_resident = _bim_stub(
        chain,
        source_format=33,
        is_streamed=1,
    )
    header, mips, resident = texture.parse_bim_stub(fully_resident)
    assert header["isStreamed"] == 1
    assert header["streamDBMipCount"] == 0
    assert [row["cumStreamDB"] for row in mips] == [0, 32, 40]
    assert resident == b"".join(row[2] for row in chain)

    split = _bim_stub(
        chain,
        source_format=33,
        streamed_mips=1,
    )
    _header, split_mips, _resident = texture.parse_bim_stub(split)
    assert [row["cumStreamDB"] for row in split_mips] == [0, 0, 8]

    for original, minimum, count in ((fully_resident, 2, 0), (split, 1, 1)):
        tagged = bytearray(original)
        struct.pack_into("<I", tagged, 59, minimum << 4 | count)
        h, levels, tail = texture.parse_bim_stub(bytes(tagged))
        assert (h["minMip"], h["streamDBMipCount"]) == (minimum, count)
        assert (levels, tail) == texture.parse_bim_stub(original)[1:]


def test_material_minimum_mip_accepts_only_the_exact_streamed_prefix_omission():
    chain = tuple((n, n, _bc_bytes(n, n, 8, n)) for n in (32, 16, 8, 4))
    stub = bytearray(_bim_stub(chain, source_format=33, streamed_mips=2))
    struct.pack_into("<I", stub, 59, 0x12)
    image = texture.B.parse(texture.cook_from_bytes(bytes(stub), chain[1:]))
    assert image.width == image.height == 16
    assert [m.data for m in image.mips] == [r[2] for r in chain[1:]]
    for bad in (chain[2:], (chain[0], *chain[2:]), (*chain[1:-1], (4, 4, bytes(8)))):
        with pytest.raises(texture.TextureCodecError):
            texture.cook_from_bytes(bytes(stub), bad)


@pytest.mark.parametrize(
    ("stub_mutation", "chain_mutation", "code"),
    [
        (
            lambda body: bytearray(body),
            lambda chain: chain,
            "texture_stub_type",
        ),
        (
            lambda body: body[:20],
            lambda chain: chain,
            "texture_stub_truncated",
        ),
        (
            lambda body: body[:3] + b"\x14" + body[4:],
            lambda chain: chain,
            "texture_stub_version",
        ),
        (
            lambda body: body[:-1],
            lambda chain: chain,
            "texture_resident_tail_mismatch",
        ),
        (
            lambda body: body,
            lambda chain: chain[:-1],
            "texture_mip_chain_count",
        ),
        (
            lambda body: body,
            lambda chain: ((4, 4, chain[0][2]), chain[1]),
            "texture_mip_dimensions_mismatch",
        ),
        (
            lambda body: body,
            lambda chain: ((8, 8, chain[0][2][:-1]), chain[1]),
            "texture_mip_size_mismatch",
        ),
        (
            lambda body: body,
            lambda chain: ([*chain[0]], chain[1]),
            "texture_mip_row_type",
        ),
        (
            lambda body: body,
            lambda chain: (
                (chain[0][0], chain[0][1], b"\xff" + chain[0][2][1:]),
                chain[1],
            ),
            "texture_resident_body_mismatch",
        ),
    ],
)
def test_texture_body_cooker_rejects_malformed_sizes_and_layouts(
    stub_mutation,
    chain_mutation,
    code,
):
    chain = (
        (8, 8, _bc_bytes(8, 8, 8, 3)),
        (4, 4, _bc_bytes(4, 4, 8, 77)),
    )
    stub = _bim_stub(chain, source_format=33)
    with pytest.raises(texture.TextureCodecError) as raised:
        texture.cook_from_bytes(
            stub_mutation(stub),
            chain_mutation(chain),
        )
    assert raised.value.code == code


@pytest.mark.parametrize(
    ("offset", "packing", "value"),
    [
        (12, "<i", 0),
        (12, "<i", -1),
        (12, "<i", texture.MAX_TEXTURE_DIMENSION + 1),
        (24, "<i", 0),
        (24, "<i", -1),
        (45, "<i", 8),
        (49, "<i", 1),
        (55, "<B", 2),
        (59, "<i", 3),
        (59, "<i", 32),
        (63 + 0, "<q", 1),
        (63 + 8, "<i", 4),
        (63 + 20, "<i", 7),
        (63 + 24, "<i", 2),
        (63 + 28, "<i", 7),
        (63 + 36 + 32, "<i", -1),
    ],
)
def test_texture_stub_rejects_invalid_header_and_ledger_fields(
    offset,
    packing,
    value,
):
    chain = (
        (8, 8, _bc_bytes(8, 8, 8, 3)),
        (4, 4, _bc_bytes(4, 4, 8, 77)),
    )
    mutated = bytearray(_bim_stub(chain, source_format=33))
    struct.pack_into(packing, mutated, offset, value)

    with pytest.raises(texture.TextureCodecError):
        texture.parse_bim_stub(bytes(mutated))


def test_texture_streamed_ledger_rejects_flag_and_size_mismatch():
    chain = (
        (8, 8, _bc_bytes(8, 8, 8, 3)),
        (4, 4, _bc_bytes(4, 4, 8, 77)),
    )
    stub = bytearray(
        _bim_stub(chain, source_format=33, streamed_mips=1)
    )
    struct.pack_into("<i", stub, 63 + 28, len(chain[0][2]) - 1)

    with pytest.raises(texture.TextureCodecError) as raised:
        texture.parse_bim_stub(bytes(stub))
    assert raised.value.code == "texture_mip_ledger_invalid"


def test_texture_conversion_translates_raw_codec_failures(monkeypatch):
    chain = ((4, 4, _bc_bytes(4, 4, 8, 3)),)
    stub = _bim_stub(chain, source_format=33)
    monkeypatch.setattr(
        texture.B,
        "serialize",
        lambda _image: (_ for _ in ()).throw(
            struct.error("synthetic")
        ),
    )

    with pytest.raises(texture.TextureCodecError) as raised:
        texture.cook_from_bytes(stub, chain)
    assert raised.value.code == "texture_conversion_failed"
