import struct
from types import SimpleNamespace

import numpy as np
import pytest

from mounts.cod_waw.codwaw.anim import ViewRig
from mounts.cod_waw.codwaw.model import UNITS_PER_INCH, convert_model
from mounts.cod_waw.codwaw.read.xanim import read_xanim
from mounts.cod_waw.codwaw.read.xmodel import read_xmodel
from mounts.cod_waw.codwaw.weapon_models import _md6, _trees, _web_nodes, static_model
from mounts.sdk.doom2016.anim.anim_frames import AnimBlob
from mounts.sdk.doom2016.anim.anim_r1 import parse_container
from mounts.sdk.doom2016.model import bmodel
from mounts.sdk.doom2016.weapon.hands import HandsNodeSpec
from mounts.sdk.doom2016.model.skeleton_edit import joint_table
from mounts.sdk.doom2016.model.md6_codec import parse_mesh


def _anim():
    # Four samples on a looping timeline, with sparse keys at the endpoints.
    return (struct.pack("<3H2BH", 17, 3, 1, 1, 1, 30) + b"\0\1joint\0"
            + struct.pack("<H2B2h", 2, 0, 3, 0, 32767)
            + struct.pack("<H2BB6f6B", 2, 0, 3, 1, 1, 2, 3, 3, 3, 3, 0, 0, 0, 255, 255, 255)
            + b"\1contact\0" + struct.pack("<H", 2))


def test_t4_sparse_rotation_translation_and_note_time():
    clip = read_xanim(_anim())
    assert (clip.frame_count, clip.fps, clip.loop, clip.notes) == (4, 30, True, (("contact", 2),))
    np.testing.assert_allclose(clip.translations["joint"].sample(4),
                               [[1, 2, 3], [2, 3, 4], [3, 4, 5], [4, 5, 6]])
    r = clip.rotations["joint"].sample(4, quaternion=True)
    np.testing.assert_allclose(r[[0, -1]], [[0, 0, 0, 1], [0, 0, 1, 0]])
    np.testing.assert_allclose(np.linalg.norm(r, axis=1), 1)


@pytest.mark.parametrize("edit", [lambda b: b[:-1], lambda b: b+b"!", lambda b: b"\x12"+b[1:]])
def test_corrupt_or_wrong_version_xanim_fails(edit):
    with pytest.raises(ValueError):
        read_xanim(edit(_anim()))


def _model(name="joint", uv=0):
    rows = ["MODEL", "VERSION 6", "NUMBONES 1", f'BONE 0 -1 "{name}"', "BONE 0",
            "OFFSET 2, 0, 0", "SCALE 1, 1, 1", "X 1, 0, 0", "Y 0, 1, 0", "Z 0, 0, 1", "NUMVERTS 3"]
    for i, point in enumerate(["0, 0, 0", "3, 0, 0", "0, 2, 0"]):
        rows += [f"VERT {i}", "OFFSET "+point, "BONES 1", "BONE 0 1"]
    rows += ["NUMFACES 1", "TRI 0 0 0 0"]
    for i, uv_value in enumerate([f"{uv} 0", "1 0", "0 1"]):
        rows += [f"VERT {i}", "NORMAL 0 0 -1", "COLOR 1 1 1 1", "UV 1 "+uv_value]
    rows += ["NUMOBJECTS 1", 'OBJECT 0 "body"', "NUMMATERIALS 1", 'MATERIAL 0 "source/image" "Phong" ""']
    return "\n".join(rows)


def test_merged_xmodel_bind_skin_uv_and_clip_identity():
    gun = read_xmodel(_model(uv=3.2))
    assert gun.surfaces[0].vertices[0][2] == (3.2, 0)
    hands = read_xmodel(_model("tag_weapon"))
    path = "md6/mods/fixture/view.md6skl"
    out = convert_model(gun, path, {"source/image": "mods/fixture/image"}, hands=hands)
    assert joint_table(out.skeleton) == [("tag_weapon", -1), ("joint", 0)]
    mesh = parse_mesh(out.mesh)
    assert mesh.skeleton_name == path.encode() and len(mesh.meshes) == 1
    surface = mesh.meshes[0]
    assert surface.name.startswith(b"part1_")
    np.testing.assert_allclose(struct.unpack_from(">3f", surface.verts), [2*UNITS_PER_INCH, 0, 0])
    assert surface.verts[28:32] == b"\1"*4
    rig = ViewRig(out.skeleton, path, gun.names)
    a = read_xanim(_anim())
    b = rig.clip(a, a)
    container = parse_container(b)
    assert container["skel"] == path.encode()
    stream = AnimBlob(container["blob"], ">")
    assert stream.h["frameRate"] == 30 and stream.h["numFrames"] == 4


def test_xmodel_rejects_invalid_skin_and_corner():
    for text in (_model().replace("BONE 0 1\n", "BONE 3 1\n"),
                 _model().replace("TRI 0 0 0 0\nVERT 0", "TRI 0 0 0 0\nVERT 20"),
                 _model().replace("UV 1 1 0", "UV 1 nan 0")):
        with pytest.raises(ValueError):
            read_xmodel(text)


def test_static_surface_preserves_corner_color_and_uses_its_pickup_material():
    src = read_xmodel(_model().replace("COLOR 1 1 1 1", "COLOR 1 0.5 0 1"))
    mesh = convert_model(src, "md6/mods/fixture/world.md6skl", {"source/image": "mods/fixture/gun"})
    colors = [[v[3] for v in s.vertices] for s in src.surfaces]
    result = static_model(mesh.mesh, {b"mods/fixture/gun": b"mods/fixture/pickup"}, surface_colors=colors)
    surface = bmodel.parse_surfaces(result)["surfaces"][0]
    assert surface["material"] == b"mods/fixture/pickup" and surface["indices"] == [0, 1, 2]
    assert all(v[28:32] == bytes((255, 128, 0, 255)) for v in surface["verts"])
    np.testing.assert_allclose(surface["bmax"], [3 * UNITS_PER_INCH, 2 * UNITS_PER_INCH, 0])


def test_particle_mesh_preserves_draw_vertices_and_winding():
    from mounts.cod_waw.codwaw.weapon_models import particle_mesh
    from mounts.sdk.doom2016.model.particle import PMODEL_MAGIC, PMODEL_STAMP

    mesh = convert_model(read_xmodel(_model()), "md6/mods/fixture/world.md6skl", {"source/image": "mods/fixture/gun"})
    names = {b"mods/fixture/gun": b"mods/fixture/pickup"}
    data = particle_mesh(mesh.mesh, names)
    surface = bmodel.parse_surfaces(static_model(mesh.mesh, names))["surfaces"][0]
    assert data[:12] == PMODEL_MAGIC + struct.pack(">Ii", PMODEL_STAMP, 4)
    assert data[12:] == b"".join(surface["verts"][i] for i in (0, 1, 2, 2))


def test_particle_lod_pairs_edges_and_keeps_dense_mesh_within_stock_range():
    from mounts.cod_waw.codwaw.weapon_models import _particle_stream
    from mounts.sdk.doom2016.model.particle import STOCK_MAX_PARTICLE_VERTICES

    def vertex(x, y):
        return struct.pack(">3f", x, y, 0) + bytes(36)

    triangles = []
    for x in range(50):
        a, b, c, d = vertex(x, 0), vertex(x+1, 0), vertex(x+1, 1), vertex(x, 1)
        triangles.extend(((a, b, c), (a, c, d)))
        if not x:
            assert _particle_stream(triangles)[12:] == a + b + c + d
    stream = _particle_stream(triangles)
    count, = struct.unpack_from(">i", stream, 8)
    assert 0 < count <= STOCK_MAX_PARTICLE_VERTICES and count % 4 == 0
    assert len(stream) == 12 + count * 48


def test_shot_interval_scalar_covers_both_hands_and_all_visual_branches():
    role_names = ("shoot", "shoot_again", "lastshot", "sprint", "sprint_in", "sprint_out", "bringup_intro")
    roles = {r: _trees((r + "_hands", r, r + "_ads"), 1, False, allow_zoom=True, hands_ads=r + "_hands_ads") for r in role_names}
    host = SimpleNamespace(nodes=[HandsNodeSpec("shoot"), HandsNodeSpec("shoot_again")])
    nodes = _web_nodes(host, roles, blend_hands=True)
    for node in nodes[:2]:
        event, visual = node.trees
        assert event.blend_eq == visual.blend_eq and len(event.anims) == 4
        assert event.anims[0].clip == node.name + "_hands"
        assert visual.blend_eq.endswith(",zoomPCT)*shootAnimRate") and len(visual.anims) == 4
    model = _md6("meshes/fixture/view.md6mesh", aliases=[("shoot", "animations/fixture/shoot.md6anim")])
    assert 'name "shoot"\n\t\t\tanim "animations/fixture/shoot.md6anim"' in model
