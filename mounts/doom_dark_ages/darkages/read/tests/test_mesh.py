import json
from pathlib import Path
import struct
from types import SimpleNamespace

import numpy as np
import pytest

from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, read_mesh
from mounts.doom_dark_ages.darkages.read.streams import read_chunk, stream_id


def _string(value):
    return struct.pack("<I", len(value)) + value.encode()


def _triangle(two_uvs=False, aliases=(), offset=None):
    joints = 6 if two_uvs else 1
    palette = [0, 2, 3, 5] if two_uvs else [0]
    prefix = _string("rig.md6skl") + bytes(29) + struct.pack(f"<H{len(palette)}H", len(palette), *palette)
    prefix += struct.pack(f"<H{len(aliases)}H", len(aliases), *aliases) + bytes(24)
    prefix += struct.pack("<I", 1) + bytes(60 + 8 * 4) + struct.pack("<I", 1)
    meta = (0, 0, 0, 1, 1, 0, 0, 0, 0, 1, 0, 0, 1)
    record = struct.pack("<IIB13f4B8xI2x", 3, 1, 5 if two_uvs else 1, *meta, 0x3C, 0, 2,
                         0x24 if two_uvs else 1, int(two_uvs) if offset is None else offset)
    window = 3 if two_uvs else 1
    header = prefix + _string("body") + _string("material") + bytes(8) + struct.pack("<IH", window, 0) + record + bytes(1)
    positions = struct.pack("<12H", 0, 0, 0, 0, 0, 65535, 0, 0, 65535, 0, 0, 0)
    normals = bytes([128, 128, 255, 0, 0, 0, 0, 0]) * 3
    uv = struct.pack("<6H", 0, 0, 0, 65535, 65535, 0)
    skin = bytes(16) + bytes([2, 1, 0, 2, 2, 64, 32, 0]) * 3 if two_uvs else b""
    lod = positions + normals + uv + bytes(12) + skin + struct.pack("<3H", 0, 1, 2) + bytes(2)
    header += struct.pack("<4I", 1, len(lod), len(lod), 0)
    header += struct.pack("<4I", 4, len(lod), 10, 0)
    return header, lod, joints


def test_decodes_clockwise_triangle_and_primary_coordinates():
    header, lod, joints = _triangle()
    surface, = read_mesh(header, lod, joints)
    assert (surface.name, surface.material) == ("body", "material")
    np.testing.assert_array_equal(surface.positions, [[0, 0, 0], [0, 1, 0], [1, 0, 0]])
    np.testing.assert_array_equal(surface.indices, [0, 1, 2])
    np.testing.assert_array_equal(surface.uvs, [[0, 0], [0, 1], [1, 0]])
    assert np.all(surface.normals[:, 2] > 0.99)


def test_secondary_uvs_align_eight_byte_skin_packets_and_apply_lod_palette_window():
    header, lod, joints = _triangle(two_uvs=True)
    surface, = read_mesh(header, lod, joints)
    assert surface.joints[0].tolist() == [5, 3, 2, 5, 5]
    np.testing.assert_allclose(surface.weights[0], [159/255, 64/255, 32/255, 0, 0])


def test_rejects_wrong_lod_missing_indices_and_wrong_source_bounds():
    header, lod, joints = _triangle()
    with pytest.raises(ValueError, match="size"):
        read_mesh(header, lod[:-1], joints)
    bad = bytearray(lod)
    bad[:24] = bytes(24)
    with pytest.raises(ValueError, match="bounds"):
        read_mesh(header, bad, joints)
    bad[:] = lod
    bad[-4:-2] = struct.pack("<H", 3)
    with pytest.raises(ValueError, match="index"):
        read_mesh(header, bad, joints)


def test_duplicate_palette_starts_at_eight_joint_boundary():
    header, lod, joints = _triangle(True, aliases=(3, 0, 1), offset=8)
    surface, = read_mesh(header, lod, joints)
    assert surface.joints[0].tolist() == [2, 0, 5, 2, 2]
    header, lod, joints = _triangle(True, aliases=(3, 0, 1), offset=5)
    with pytest.raises(ValueError, match="padding"):
        read_mesh(header, lod, joints)


@pytest.mark.parametrize(("selected", "expected"), [
    ("whole", ("body$0", "body$1", "eyes")), ("damaged", ("wound", "eyes")),
    ("empty", ("eyes",)), ("unused_kit_name", ("eyes",)),
])
def test_mesh_kits_select_splits_and_leave_ungrouped_draws_visible(selected, expected):
    surfaces = [SimpleNamespace(name=n) for n in ("body$0", "body$1", "wound", "eyes")]
    decl = """{edit = {
        meshKitGroups = { meshKitGroups[3] = {
            "whole" = {name = "whole"; meshNames = {num = 1; item[0] = "body";} }
            "damaged" = {name = "damaged"; meshNames = {num = 1; item[0] = "wound";} }
            "empty" = {name = "empty";}
        } }
        defaultMeshKit = {defaultMeshKit[3] = "%s";}
    } }""" % selected
    assert tuple(s.name for s in default_surfaces(surfaces, decl)) == expected


def test_stream_hash_matches_both_installed_mesh_ids():
    assert stream_id(0x02B30D176C26115A, 4) == 0x5D5625584368C8A8
    assert stream_id(0xBA17D4D755EC7227, 4) == 0xDCE79EEECEB4D742
    assert stream_id(0x02B30D176C26115A, 0) == 0xAFC304354CDADF12


def test_stream_lookup_checks_the_identifier_extent_and_manifest(tmp_path):
    p = tmp_path / "a.streamdb"
    p.write_bytes(struct.pack("<QQQIIQII", 0x61C7F32E29C2A550, 48, 0, 1, 3, 42, 3, 4) + b"mesh")
    (tmp_path / "packagemapspec.json").write_text(json.dumps({"files": [{"name": p.name}]}))
    assert read_chunk(tmp_path, 42, 4) == b"mesh"
    level = tmp_path / "game" / "dlc" / "level"
    level.mkdir(parents=True)
    assert read_chunk(level, 42, 4) == b"mesh"
    with pytest.raises(ValueError, match="extent"):
        read_chunk(tmp_path, 42, 3)
    with pytest.raises(ValueError, match="missing"):
        read_chunk(tmp_path, 41, 4)
