"""BMODEL codec regression: byte-identical round-trip on the proven samples.

``doomforge/doom2016/model/bmodel.py`` is the maintained promotion of the codec
proven in the resource-registration ``eternal-blade-model`` workspace
(fx-domain-design design.md section 2 "Fresh RE" item 2, test module 5).

The samples are extracted/generated game content (never committed) under
``tests/data/bmodel_samples/`` (self-gitignored).  To (re)generate them,
with ``$DOOM`` = ``$DOOM_INSTALL`` from ``.re-discipline/local-paths.md``:

  shipped DOOM 2016 cooked static models (the resource DATA of a
  ``type=model`` entry is the cooked bmodel; extract by name1):

    python tools/re/extract_resources_entry.py \
        "$DOOM\\base\\snap_gameresources.pindex" \
        "$DOOM\\base\\snap_gameresources.patch" \
        models/fx/tv_static.lwo tests/data/bmodel_samples/tv_static.bmodel

    python tools/re/extract_resources_entry.py \
        "$DOOM\\base\\snap_gameresources.pindex" \
        "$DOOM\\base\\snap_gameresources.patch" \
        models/effects/misc/fogvolume.lwo \
        tests/data/bmodel_samples/fogvolume.bmodel

  blade.bmodel (generated from the user's own DOOM Eternal blade.lwo
  geometry): copy the tracked campaign artifact
  ``active/resource-registration/subagents/eternal-blade-model/artifacts/
  blade.bmodel`` while it exists, or rebuild it with that workspace's
  ``scripts/build_blade_bmodel.py`` (requires ``$ETERNAL_INSTALL``).

Every sample's identity is additionally pinned by sha256 so a regenerated
file is checked against the exact bytes the original campaign proved.
Sample-dependent tests skip (not fail) when a sample is absent, so the
suite stays green on a checkout without the game content.
"""

from __future__ import annotations

import binascii
import hashlib
import os
import struct

import pytest

from mounts.sdk.doom2016.model import bmodel

pytestmark = pytest.mark.mounted

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
SAMPLES = os.path.join(REPO, "tests", "data", "bmodel_samples")

# name -> (bytes, sha256, nv, ni, material)
SHIPPED_SAMPLES = {
    "tv_static.bmodel": (
        924,
        "9c0458fc69a6ec94ca7cb37678e96b83480ec1f768dc99d544877c4faa0aef6b",
        14,
        36,
        b"textures/sfx/tv_static",
    ),
    "fogvolume.bmodel": (
        23348,
        "f52fd2c522856339b7b97112e80e27934b8056f73423aeddb39eeb0b621b0171",
        392,
        2160,
        b"textures/effects/models/misc/fogvolume",
    ),
}
BLADE_SAMPLE = (
    "blade.bmodel",
    3422,
    "098072b1b73ba14269d7096c6ea33e9de3caed705ae2b19fe543f9042282dfef",
    58,
    216,
    b"models/monsters/tyrant/tyrant_blade",
)
# blade.bmodel was emitted with the shipped tv_static magic+version header
# (a proven-valid cook header; the version field varies per shipped cook).
BLADE_MAGIC8 = bytes.fromhex("1b4c4d4250e5bc05")


def _load(name):
    path = os.path.join(SAMPLES, name)
    if not os.path.isfile(path):
        pytest.skip(
            "sample %s not present (see module docstring for the recipe)"
            % name
        )
    with open(path, "rb") as source:
        return source.read()


def _crc32_be(material):
    return struct.pack(">I", binascii.crc32(material) & 0xffffffff)


# ---------------------------------------------------------------------------
# synthetic coverage (always runs)
# ---------------------------------------------------------------------------

def _synthetic_model():
    material = b"models/synthetic/fx_card"
    verts = [
        bmodel.make_vertex(
            (float(i), float(i) * 2.0, -1.5),
            (0.25 * i, 1.0 - 0.25 * i),
            bytes((128, 128, 255, 0x21)),
            bytes((255, 128, 128, 0x81)),
        )
        for i in range(3)
    ]
    indices = [0, 1, 2]
    magic8 = BLADE_MAGIC8
    return magic8, material, verts, indices, (-1.5, 0.0, -1.5), (2.0, 4.0, -1.5)


def test_synthetic_emit_parse_emit_round_trip():
    magic8, material, verts, indices, bmin, bmax = _synthetic_model()
    body = bmodel.emit(magic8, material, verts, indices, bmin, bmax)
    parsed = bmodel.parse(body)
    assert parsed["numSurf"] == 1
    assert parsed["nv"] == 3
    assert parsed["ni"] == 3
    assert parsed["material"] == material
    assert parsed["magic8"] == magic8
    assert parsed["desc"] == bmodel.DESCRIPTOR
    assert parsed["hfloats"] == bmodel.HEADER_FLOATS
    assert parsed["matHash"] == _crc32_be(material)
    assert parsed["bmin"] == pytest.approx(bmin)
    assert parsed["bmax"] == pytest.approx(bmax)
    again = bmodel.emit(
        parsed["magic8"], parsed["material"], parsed["verts"],
        parsed["indices"], parsed["bmin"], parsed["bmax"],
        mat_hash=parsed["matHash"],
    )
    assert again == body


def test_make_vertex_packs_48_bytes():
    vertex = bmodel.make_vertex(
        (1.0, 2.0, 3.0), (0.5, 0.5), b"\x00\x01\x02\x03", b"\x04\x05\x06\x07"
    )
    assert len(vertex) == bmodel.VERTEX_SIZE == 48
    assert struct.unpack_from(">3f", vertex, 0) == (1.0, 2.0, 3.0)
    assert vertex[28:32] == bmodel.DEFAULT_VERTEX_COLOR
    assert vertex[32:48] == bmodel.DEFAULT_VERTEX_TAIL


def test_parse_fails_closed_on_malformed_bodies():
    magic8, material, verts, indices, bmin, bmax = _synthetic_model()
    body = bmodel.emit(magic8, material, verts, indices, bmin, bmax)

    with pytest.raises(bmodel.BModelCodecError) as caught:
        bmodel.parse(b"\x00" * 32)
    assert caught.value.code == "bmodel_magic_invalid"

    with pytest.raises(bmodel.BModelCodecError) as caught:
        bmodel.parse(body[:8])
    assert caught.value.code == "bmodel_truncated"

    multi = bytearray(body)
    struct.pack_into(">I", multi, 8, 2)
    with pytest.raises(bmodel.BModelCodecError) as caught:
        bmodel.parse(bytes(multi))
    assert caught.value.code == "bmodel_surface_count_unsupported"

    # leave fewer than the minimal 24 footer bytes after the index region
    with pytest.raises(bmodel.BModelCodecError) as caught:
        bmodel.parse(body[:-70])
    assert caught.value.code == "bmodel_truncated"


def test_emit_fails_closed_on_invalid_inputs():
    magic8, material, verts, indices, bmin, bmax = _synthetic_model()

    with pytest.raises(bmodel.BModelCodecError) as caught:
        bmodel.emit(b"\x00" * 8, material, verts, indices, bmin, bmax)
    assert caught.value.code == "bmodel_magic_invalid"

    with pytest.raises(bmodel.BModelCodecError) as caught:
        bmodel.emit(magic8, b"", verts, indices, bmin, bmax)
    assert caught.value.code == "bmodel_material_invalid"

    with pytest.raises(bmodel.BModelCodecError) as caught:
        bmodel.emit(magic8, material, [], indices, bmin, bmax)
    assert caught.value.code == "bmodel_geometry_empty"

    with pytest.raises(bmodel.BModelCodecError) as caught:
        bmodel.emit(magic8, material, [b"\x00" * 47], indices, bmin, bmax)
    assert caught.value.code == "bmodel_vertex_invalid"

    with pytest.raises(bmodel.BModelCodecError) as caught:
        bmodel.emit(magic8, material, verts, [0, 1, 0x10000], bmin, bmax)
    assert caught.value.code == "bmodel_index_invalid"

    with pytest.raises(bmodel.BModelCodecError) as caught:
        bmodel.emit(magic8, material, verts, indices, bmin, bmax, mat_hash=b"\x00")
    assert caught.value.code == "bmodel_mat_hash_invalid"


# ---------------------------------------------------------------------------
# shipped-sample round-trips (the original campaign proof, pinned)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(SHIPPED_SAMPLES))
def test_shipped_sample_round_trip_byte_identical(name):
    body = _load(name)
    size, sha256, nv, ni, material = SHIPPED_SAMPLES[name]
    assert len(body) == size
    assert hashlib.sha256(body).hexdigest() == sha256
    parsed = bmodel.parse(body)
    assert parsed["numSurf"] == 1
    assert parsed["nv"] == nv
    assert parsed["ni"] == ni
    assert parsed["material"] == material
    assert parsed["magic8"][:4] == bmodel.MAGIC4
    out = bmodel.emit(
        parsed["magic8"], parsed["material"], parsed["verts"],
        parsed["indices"], parsed["bmin"], parsed["bmax"],
        mat_hash=parsed["matHash"],
    )
    assert out == body
    # shipped matHash is the cook-time material id, not a name CRC
    assert parsed["matHash"] != _crc32_be(material)


def test_blade_golden_round_trip_byte_identical():
    name, size, sha256, nv, ni, material = BLADE_SAMPLE
    body = _load(name)
    assert len(body) == size
    assert hashlib.sha256(body).hexdigest() == sha256
    parsed = bmodel.parse(body)
    assert parsed["numSurf"] == 1
    assert parsed["nv"] == nv
    assert parsed["ni"] == ni
    assert parsed["material"] == material
    assert parsed["magic8"] == BLADE_MAGIC8
    # the blade was emitted with the default CRC32 mat_hash placeholder, so
    # emit() without mat_hash reproduces the exact proven 3,422 bytes
    out = bmodel.emit(
        parsed["magic8"], parsed["material"], parsed["verts"],
        parsed["indices"], parsed["bmin"], parsed["bmax"],
    )
    assert out == body
    assert parsed["matHash"] == _crc32_be(material)
    # the proven blade bounds (units), per the workspace format evidence
    assert parsed["bmin"] == pytest.approx((-20.6053, -1.8449, 0.0), abs=1e-3)
    assert parsed["bmax"] == pytest.approx((11.1561, 1.8445, 108.3262), abs=1e-3)

def test_stock_multisurface_snapmap_lift_round_trips():
    import zlib
    from pathlib import Path

    from mounts.sdk.local_paths import resolve_local_path
    from tools.re.extract_resources_entry import parse_index

    try:
        index = Path(resolve_local_path("DOOM_INSTALL")) / "base/snap_gameresources.pindex"
    except RuntimeError:
        pytest.skip("requires a DOOM 2016 installation")
    if not index.is_file():
        pytest.skip("requires the SnapMap resource index")
    name = "models/maps/game/snapmaps/classic/e1m1_areas/e1m1_area_04_lift_04.lwo"
    typ, _, offset, size, stored, flags = next(row for row in parse_index(index)
                                                if row[:2] == ("model", name))
    with index.with_suffix(".patch" if flags[-1] else ".resources").open("rb") as resource:
        resource.seek(offset)
        body = resource.read(stored)
    if size != stored:
        body = zlib.decompressobj(-15).decompress(body)
    parsed = bmodel.parse_surfaces(body)
    assert len(parsed["surfaces"]) == 3
    surfaces = [bmodel.DrawSurface(s["material"], s["verts"], s["indices"], s["bmin"], s["bmax"], s["matHash"])
                for s in parsed["surfaces"]]
    assert bmodel.emit_surfaces(parsed["magic8"], surfaces) == body
