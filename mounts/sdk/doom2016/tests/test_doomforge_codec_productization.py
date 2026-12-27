"""Regression coverage for maintained Doomforge format implementations."""

from __future__ import annotations

import ast
import hashlib
from pathlib import Path
import struct
import subprocess
import sys

import pytest

from mounts.sdk.doom2016.anim import anim_r1
from mounts.sdk.doom2016.anim import anim_frames
from mounts.doom_eternal.eternal.rules.model import animation
from mounts.sdk.doom2016.image import bimage
from mounts.doom_eternal.eternal.rules.model import mesh as mesh_codec
from mounts.doom_eternal.eternal.rules.model import skeleton
from mounts.doom_eternal.eternal.rules import texture
from mounts.sdk.doom2016.model import md6_codec
from mounts.sdk.doom2016.units import UNITS_PER_METRE


REPO = Path(__file__).resolve().parents[4]
GRANTED_CONVERTERS = [
    REPO / "doomforge" / "convert" / "__init__.py",
]

# Frozen from byte-for-byte comparisons with the previously proven campaign
# implementations. The tests no longer need those scratch modules at runtime.
BIMAGE_GOLDEN = (
    "933157d8ae377a2368714187fb5ada9152e4bd058e52ff369757fd876911cf04"
)
MESH_GOLDEN = (
    "07e3cbecc5cf34a3cae7037b01536f0d2c174dcc180d69f00464d027cbbc0d15"
)
# Goldens re-bound 2026-11-13 (M17): the converted bytes carry lengths at doomforge.doom2016.units.UNITS_PER_METRE;
# the tests below also check the converted lengths against the source metres times that factor.
SKELETON_GOLDEN = (
    "477a0e4cd11d2b4dd0978fff4b168cc4ae567f1a5a4a8f92ac870816c01447f2"
)
ANIMATION_GOLDEN = (
    "d86d231502aeb5696a7cb41ac863b1ec7d6fc273065f0b7ca1da37d1ca5b41d0"
)


def _sha256(buffer: bytes) -> str:
    return hashlib.sha256(buffer).hexdigest()


def _synthetic_pixels(width=8, height=8):
    return [
        (
            (x * 37 + y * 11) & 0xFF,
            (x * 13 + y * 47) & 0xFF,
            (x * 71 + y * 5) & 0xFF,
            (x * 19 + y * 29) & 0xFF,
        )
        for y in range(height)
        for x in range(width)
    ]


def _synthetic_mesh():
    return [
        {
            "name": "arachnotron_body",
            "verts": [
                (
                    (0.0, 0.0, 0.0),
                    (0.0, 0.0),
                    (0.0, 0.0, 1.0),
                    (1.0, 0.0, 0.0),
                    0xC1,
                    bytes((3, 2, 1, 0)),
                    0x42,
                ),
                (
                    (12.5, -3.0, 2.0),
                    (1.0, 0.0),
                    (0.0, 1.0, 0.0),
                    (1.0, 0.0, 0.0),
                    0x80,
                    bytes((1, 1, 1, 1)),
                    0x00,
                ),
                (
                    (-4.0, 9.25, 7.0),
                    (0.0, 1.0),
                    (1.0, 0.0, 0.0),
                    (0.0, 1.0, 0.0),
                    0xFF,
                    bytes((2, 0, 3, 1)),
                    0xF1,
                ),
            ],
            "idx": (0, 1, 2),
            "nf": 1,
        }
    ]


def _synthetic_eternal_skeleton():
    data_size = 816
    blob = bytearray(data_size)
    fields = (
        data_size,
        1,
        0,
        0x1234,
        64,
        432,
        384,
        400,
        416,
        432,
    )
    struct.pack_into("<10H", blob, 0, *fields)
    struct.pack_into("<8H", blob, 20, *range(8))
    struct.pack_into("<8H", blob, 36, *range(8, 16))

    for joint in range(8):
        struct.pack_into(
            "<4f", blob, 64 + joint * 16, 0.0, 0.0, 0.0, 1.0
        )
        struct.pack_into(
            "<3f", blob, 192 + joint * 12, 1.0, 1.0, 1.0
        )
        struct.pack_into(
            "<3f",
            blob,
            288 + joint * 12,
            joint + 0.25,
            -joint - 0.5,
            joint * 0.125,
        )
    struct.pack_into("<8h", blob, 384, -1, 0, 0, 0, 0, 0, 0, 0)
    blob[400:416] = bytes(range(16))
    struct.pack_into("<8H", blob, 416, *range(100, 108))
    for joint in range(8):
        matrix = [
            1.0,
            0.0,
            0.0,
            joint * 0.1,
            0.0,
            1.0,
            0.0,
            joint * -0.2,
            0.0,
            0.0,
            1.0,
            joint * 0.3,
        ]
        struct.pack_into(
            "<12f", blob, 432 + joint * 48, *matrix
        )

    tail = bytearray()
    for name in (b"root", b"", b"", b"", b"", b"", b"", b""):
        tail += struct.pack("<I", len(name)) + name
    return struct.pack("<I", data_size) + blob + tail


def _synthetic_eternal_animation():
    blob = bytearray(0xE0)
    struct.pack_into("<I", blob, 8, len(blob))
    header = (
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
    struct.pack_into("<13H", blob, 0xC, *header)
    struct.pack_into(
        "<12f",
        blob,
        0x28,
        1.0,
        2.0,
        3.0,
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
    frameset_header = (
        *(0x30 for _ in range(12)),
        0,
        0,
        0,
        0,
        0x30,
        0,
        1,
    )
    struct.pack_into("<19H", blob, 0xB0, *frameset_header)
    blob[0xD6:0xE0] = b"_FRAMESET_"

    skeleton_name = b"eternal/test.md6skl"
    container = bytearray()
    container += struct.pack("<I", len(skeleton_name))
    container += skeleton_name
    container += struct.pack(
        "<6f", -1.0, -2.0, -3.0, 1.0, 2.0, 3.0
    )
    container += struct.pack(
        "<6f", -0.5, -0.25, -0.125, 0.5, 0.25, 0.125
    )
    container += struct.pack("<I", len(blob))
    container += blob
    container += b"\x00\x00"
    return bytes(container)


def _string_constants(node):
    return {
        child.value.casefold().replace("\\", "/")
        for child in ast.walk(node)
        if isinstance(child, ast.Constant)
        and isinstance(child.value, str)
    }


def _is_import_path_call(node):
    if not isinstance(node, ast.Call):
        return False
    name = ast.unparse(node.func)
    return (
        name.endswith("sys.path.insert")
        or name.endswith("sys.path.append")
        or name.endswith("spec_from_file_location")
        or name.endswith("SourceFileLoader")
        or name.endswith("SourcelessFileLoader")
    )


def test_production_doomforge_has_no_scratch_import_path():
    # PRODUCTION doomforge only. Until 2026-07-31 the Doomforge tests lived in
    # the repository-root ``tests/`` and were therefore outside this rglob by
    # construction; they now sit at ``doomforge/tests/``, so excluding that one
    # directory reproduces the exact same file set this gate has always
    # scanned. It is a scope-preserving exclusion, not a relaxation: test code
    # may legitimately name campaign paths under ``active/`` (several of these
    # modules already do), which is precisely what production code may not.
    tests_dir = REPO / "doomforge" / "tests"
    source_paths = [
        path
        for path in (REPO / "doomforge").rglob("*.py")
        if tests_dir not in path.parents
    ]
    assert source_paths, "production doomforge sources not found"
    for path in source_paths:
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any(
                    name.name == "active"
                    or name.name.startswith("active.")
                    for name in node.names
                ), path
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                assert module != "active" and not module.startswith("active."), path
            if _is_import_path_call(node):
                assert not any(
                    value == "active"
                    or value.startswith("active/")
                    or "/active/" in value
                    for value in _string_constants(node)
                ), (path, node.lineno)

    code = """
import importlib
import importlib.abc
import importlib.machinery
import pathlib
import sys
repo = pathlib.Path.cwd().resolve()
active_root = repo / "active"
class RejectScratch(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        spec = importlib.machinery.PathFinder.find_spec(fullname, path)
        origin = getattr(spec, "origin", None)
        if origin:
            candidate = pathlib.Path(origin).resolve()
            try:
                candidate.relative_to(active_root)
            except ValueError:
                pass
            else:
                raise ImportError("scratch import rejected: %s" % candidate)
        return None
sys.meta_path.insert(0, RejectScratch())
mods = [
    "mounts.doom_eternal.eternal.rules.model.mesh",
    "mounts.doom_eternal.eternal.rules.model.skeleton",
    "mounts.sdk.doom2016.image.bimage",
    "mounts.doom_eternal.eternal.rules.texture",
    "mounts.sdk.doom2016.anim.anim_r1",
    "mounts.sdk.doom2016.anim.anim_frames",
    "mounts.doom_eternal.eternal.rules.model.animation",
    "mounts.doom_eternal.eternal.emit.emitter",
]
for name in mods:
    importlib.import_module(name)
for module in tuple(sys.modules.values()):
    origin = getattr(module, "__file__", None)
    if origin:
        path = pathlib.Path(origin).resolve()
        try:
            rel = path.relative_to(repo)
        except ValueError:
            continue
        assert not rel.parts or rel.parts[0] != "active", (module.__name__, path)
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_animation_frame_key_model_is_deterministic_and_fail_closed():
    quaternion, squared_sum = anim_frames.dequant3(0, 0, 0)
    assert squared_sum == pytest.approx(1.5)
    assert sum(value * value for value in quaternion) == pytest.approx(1.0)

    frame_set = {
        "frameRange": 8,
        "RBytes": b"\x50",
        "TBytes": b"\x20",
    }
    positions, entries, consumed = anim_frames.channel_keys(
        frame_set,
        "R",
        "msb_stored",
        "contiguous",
        1,
    )
    assert positions == [[1, 3]]
    assert entries == [[0, 1]]
    assert consumed == 2

    with pytest.raises(
        anim_frames.AnimationFrameError,
        match="animation_bit_record_invalid",
    ):
        anim_frames.channel_keys(
            frame_set,
            "R",
            "msb_stored",
            "contiguous",
            2,
        )


def test_bimage_codec_golden_and_roundtrip():
    image = bimage.cook(
        _synthetic_pixels(),
        8,
        8,
        fmt=bimage.FMT_BC3,
        source_file_time=0x11223344,
    )
    blob = bimage.serialize(image)
    assert _sha256(blob) == BIMAGE_GOLDEN
    parsed = bimage.parse(blob)
    assert bimage.serialize(parsed) == blob
    assert [(m.level, m.width, m.height) for m in parsed.mips] == [
        (0, 8, 8),
        (1, 4, 4),
    ]


def test_mesh_codec_golden_and_roundtrip():
    model, bounds = mesh_codec.build_2016(
        _synthetic_mesh(),
        b"md6/characters/monsters/arachnotron/base/"
        b"assets/mesh/arachnotron.md6skl",
        b"models/monsters/arachnotron/body",
        real_bindings=True,
        num_skl_joints=4,
        material_of={
            "arachnotron_body": (
                b"models/monsters/arachnotron/body"
            )
        },
    )
    blob = md6_codec.serialize_mesh(model)
    assert _sha256(blob) == MESH_GOLDEN
    assert md6_codec.serialize_mesh(
        md6_codec.parse_mesh(blob)
    ) == blob
    assert bounds == ([-4.0, -3.0, 0.0], [12.5, 9.25, 7.0])
    vertex = md6_codec.parse_mesh(blob).meshes[0].verts[:0x30]
    assert vertex[0x17] == 0x42
    assert vertex[0x1B] == 0xC1
    assert vertex[0x1C:0x20] == bytes((3, 2, 1, 0))


def test_mesh_decode_uses_each_surface_joint_window(monkeypatch):
    blob = bytearray(48)
    struct.pack_into("<4H", blob, 0, 0, 0, 0, 0)
    struct.pack_into("<4H", blob, 8, 65535, 0, 0, 0)
    blob[16:24] = bytes((128, 128, 255, 0x21, 255, 128, 128, 0x81))
    blob[24:32] = bytes((128, 255, 128, 0x43, 128, 128, 255, 0xC2))
    struct.pack_into("<2H", blob, 32, 0, 0)
    struct.pack_into("<2H", blob, 36, 65535, 65535)
    blob[40:44] = bytes((0, 1, 2, 3))
    blob[44:48] = bytes((0, 1, 2, 3))
    source_meshes = [
        {
            "name": "left",
            "joint_offset": 0,
            "lods": [
                {
                    "nverts": 1,
                    "nfaces": 0,
                    "voff": (0.0, 0.0, 0.0),
                    "vscale": 1.0,
                    "uvoff": (0.0, 0.0),
                    "uvscale": 1.0,
                }
            ],
        },
        {
            "name": "right",
            "joint_offset": 2,
            "lods": [
                {
                    "nverts": 1,
                    "nfaces": 0,
                    "voff": (0.0, 0.0, 0.0),
                    "vscale": 1.0,
                    "uvoff": (0.0, 0.0),
                    "uvscale": 1.0,
                }
            ],
        },
    ]
    metadata = {
        "stub": {
            "bone_numbers": [2, 0, 3, 1, 4, 5],
            "stream_data": [
                {
                    "normal_off": 16,
                    "uv_off": 32,
                    "color_off": 40,
                    "faces_off": 48,
                }
            ],
            "meshes": source_meshes,
        }
    }
    monkeypatch.setattr(
        mesh_codec.E,
        "extract_lod0",
        lambda _name: (bytes(blob), metadata),
    )
    meshes = mesh_codec.decode_lod0("synthetic")
    assert meshes[0]["verts"][0][5] == bytes((1, 3, 0, 2))
    assert meshes[1]["verts"][0][5] == bytes((0, 2, 4, 5))
    assert meshes[0]["verts"][0][4:] == (
        0x81,
        bytes((1, 3, 0, 2)),
        0x21,
    )
    assert meshes[1]["verts"][0][4:] == (
        0xC2,
        bytes((0, 2, 4, 5)),
        0x43,
    )


def test_skeleton_codec_golden_and_roundtrip():
    blob, census = skeleton.convert(
        _synthetic_eternal_skeleton()
    )
    assert _sha256(blob) == SKELETON_GOLDEN
    parsed = md6_codec.parse_skl(blob)
    assert md6_codec.serialize_skl(parsed) == blob
    assert census["nj"] == 1
    assert census["pj"] == 8
    translation = struct.unpack_from(
        ">3f", parsed.data, 288
    )
    assert translation == pytest.approx((
        0.25 * UNITS_PER_METRE,
        -0.5 * UNITS_PER_METRE,
        0.0,
    ))


def test_animation_codec_golden_and_roundtrip(tmp_path):
    source = tmp_path / "synthetic.md6anim"
    source.write_bytes(_synthetic_eternal_animation())
    skeleton_name = (
        b"md6/characters/monsters/arachnotron/base/"
        b"assets/mesh/arachnotron.md6skl"
    )
    blob = animation.convert_clip(
        source, new_skel_name=skeleton_name
    )
    assert _sha256(blob) == ANIMATION_GOLDEN
    container = anim_r1.parse_container(blob)
    assert container["skel"] == skeleton_name
    assert container["tb"] == tuple(int(round(v * UNITS_PER_METRE)) for v in (-1, -2, -3, 1, 2, 3))
    assert anim_r1.recompose_blob(
        anim_r1.decompose_blob(container["blob"], ">"), ">"
    ) == container["blob"]
    assert container["blob"][0x90:0x94] == b"\x00\x01\x12\x34"
    assert struct.unpack_from(">8H", container["blob"], 0x94) == (0x14,) * 8
    assert container["blob"][0xA4] == 0
    # root deltas: only the translation slots [8..10] are lengths
    start = struct.unpack_from(">12f", container["blob"], 0x28)
    assert start[:8] == pytest.approx((1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0))
    assert start[8:11] == pytest.approx(tuple(v * UNITS_PER_METRE for v in (9.0, 10.0, 11.0)))
    assert start[11] == pytest.approx(12.0)
    offsets = struct.unpack_from(
        ">2H", container["blob"], 0xA8
    )
    assert offsets == (0xB, 0xE)


def test_texture_channel_helpers_preserve_established_semantics():
    red = bytes((255, 0)) + b"\x00" * 6
    green = bytes((0, 255)) + b"\x00" * 6
    bc5 = red + green
    normal_pixels = texture.bc5_to_rgba(bc5, 4, 4)
    assert normal_pixels == [(255, 0, 128, 255)] * 16
    assert texture.bc4_to_rgba(red, 4, 4) == [
        (255, 255, 255, 255)
    ] * 16
