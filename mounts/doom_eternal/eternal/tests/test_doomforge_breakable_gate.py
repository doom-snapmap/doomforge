import json
import struct

import numpy as np
import pytest

from mounts.sdk.doom2016.model import dmodel as D
from mounts.doom_eternal.eternal.ledger.collect import emitted_from_mod
from mounts.doom_eternal.eternal.treatment import generated_breakables


NAME = "salvage/wing/chip"
SALT = "orbit913"
MODEL = "models/parts/wing"
TEXT = """{
    model meshes/models/parts/wing.lwo
    pieceNames {
        1 "left"
        2 "right"
    }
    useablePieces { 1 1 }
    explosion { fx effects/flash }
    trail {
        particleBounce stock/sparks
        pieces { 2 }
    }
    decal { materials { stock/paint } }
}"""


@pytest.fixture
def module(tmp_path):
    def store(name, text):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    store("mod.json", json.dumps({"name": "Sky Warden", "snapmap-plus": {"format": 2, "salt": SALT}}))
    store("entities/" + NAME + ".decl", '{ class = "idBreakable"; edit = { renderModelInfo = { model = '
                                        '"entities/' + NAME + '.break"; } } }')
    store("effects/flash.decl", "{}")
    store("decls/breakable/" + NAME + ".decl", TEXT)
    store("decls/breakable/breakable/sibling/damaged.decl", "{}")
    transform = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0)
    hull, _, _ = D.piece_hull(np.array([(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]))
    material = "stock/paint"
    vertices = [D.Vertex(pos, (0, 0), bytes([128, 128, 255, 0]), bytes([255, 128, 128, 255]), bytes([i]) * 4)
                for i in range(2) for pos in [(0, 0, 0), (1, 0, 0), (0, 1, 0)]]
    surface = D.Surface(material, 0, 2, vertices, list(range(6)))
    remaps = [D.Remap(material, D.remap_hash(material), 0, i, i + 2) for i in (0, 3)]
    model = D.DModel(1, D.bounds_radius(hull.bounds), (0, 0, 0, 1, 1, 1),
                     [hull, hull], [material] * 2, [transform] * 2, [surface], remaps)
    path = tmp_path / ("meshes/" + MODEL + ".dmodel")
    path.parent.mkdir(parents=True)
    path.write_bytes(D.emit(model))
    owner = {"demon": "sky_warden", "salt": SALT, "contributions": [
        {"path": f"generated/decls/breakable/mods/{SALT}/{NAME}.decl"},
        {"path": f"generated/discreteanimation/mods/{SALT}/{MODEL}.dmodel"}]}
    return tmp_path, owner


def check(module):
    folder, report = module
    rows = []
    decls, _, _ = emitted_from_mod(folder)
    stock = {"stock/sparks": {"particle"}, "stock/paint": {"material"}}
    generated_breakables(rows, decls, folder, report, lambda name: stock.get(name, set()))
    return rows[0]


def test_future_package_and_its_sibling_have_separate_gates(module):
    row = check(module)
    assert row["ok"] and row["breakables"] == {"declarations": 1, "models": 1, "findings": []}
    folder, owner = module
    sibling = dict(owner, demon="sibling", contributions=[])
    assert "breakable/sibling/damaged" in check((folder, sibling))["detail"]
    assert not check((folder, {"demon": "absent", "salt": SALT}))["ok"]
    (folder / ("decls/breakable/" + NAME + ".decl")).unlink()
    assert "missing generated breakable declaration" in check(module)["detail"]


@pytest.mark.parametrize(("old", "new", "reason"), [
    ('2 "right"', '1 "right"', "pieceNames row 2"),
    ('2 "right"', '', "2 model hulls"),
    ("useablePieces { 1 1 }", "useablePieces { 1 }", "2 flags"),
    ("pieces { 2 }", "pieces { 3 }", "outside model pieces"),
    ("particleBounce", "particleBounse", "unknown trail field"),
    ("stock/sparks", "stock/paint", "expects particle stock/paint"),
    ("stock/paint", "stock/absent", "expects material stock/absent"),
    ("effects/flash", "effects/missing", f"expects fx mods/{SALT}/missing"),
    ("meshes/models/parts/wing.lwo", "meshes/models/parts/sibling.lwo", "outside this member's contributions"),
])
def test_corrupt_generated_declaration_is_red(module, old, new, reason):
    decl = module[0] / ("decls/breakable/" + NAME + ".decl")
    decl.write_text(TEXT.replace(old, new), encoding="utf-8")
    row = check(module)
    assert not row["ok"] and reason in row["detail"]


def test_a_missing_entity_wrong_break_link_and_bad_cooked_bytes_are_red(module):
    folder, _ = module
    model = folder / ("meshes/" + MODEL + ".dmodel")
    model.write_bytes(b"invalid discrete model")
    assert "unreadable discrete model" in check(module)["detail"]
    model.unlink()
    assert "missing discrete model" in check(module)["detail"]
    entity = folder / ("entities/" + NAME + ".decl")
    text = entity.read_text()
    entity.write_text(text.replace(NAME + ".break", "breakable/sibling/damaged.break"))
    assert "expected idBreakable entity" in check(module)["detail"]
    entity.write_text(text.replace("idBreakable", "idEntity"))
    assert "expected idBreakable entity" in check(module)["detail"]
    entity.unlink()
    assert "expected idBreakable entity" in check(module)["detail"]


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("extra_surface", None, "one render surface"),
    ("first_piece", 1, "surface piece range"),
    ("num_pieces", 1, "surface piece range"),
    ("piece_index", 2, "vertex 3 must reference piece 1"),
    ("piece_index", 0, "vertex 3 must reference piece 1"),
    ("remap_surface", 1, "invalid surface or vertex remap range"),
    ("remap_start", 2, "invalid surface or vertex remap range"),
    ("remap_end", 6, "invalid surface or vertex remap range"),
    ("remap_end", 4, "do not cover"),
    ("hull_edge", 4, "edge refers outside its vertices"),
    ("polygon_edge", 127, "polygon refers outside its edges"),
])
def test_decodable_wrong_piece_relationship_is_red(module, field, value, reason):
    path = module[0] / ("meshes/" + MODEL + ".dmodel")
    m = D.parse(path.read_bytes())
    surface = m.surfaces[0]
    if field == "extra_surface":
        m.surfaces.append(surface)
    elif field in ("first_piece", "num_pieces"):
        setattr(surface, field, value)
    elif field == "piece_index":
        surface.verts[3].color = bytes([value]) * 4
    elif field == "hull_edge":
        m.hulls[0].edges[0] = (value, 0)
    elif field == "polygon_edge":
        m.hulls[0].polys[0][0] = value | 0x80
    else:
        attr = {"remap_surface": "surface", "remap_start": "first_vert", "remap_end": "last_vert"}[field]
        setattr(m.remaps[1], attr, value)
    damaged = D.emit(m)
    assert len(D.parse(damaged).hulls) == 2
    path.write_bytes(damaged)
    row = check(module)
    assert not row["ok"] and MODEL in row["detail"] and reason in row["detail"]


@pytest.mark.parametrize(("field", "reason"), [
    ("collision_materials", "one collision material and transform"),
    ("transforms", "one collision material and transform"),
    ("triangle_index", "out-of-range vertex indices"),
])
def test_inconsistent_on_disk_tables_are_red(module, field, reason):
    path = module[0] / ("meshes/" + MODEL + ".dmodel")
    data = bytearray(path.read_bytes())
    model = D.parse(data)
    materials = 40 + len(model.hulls) * D.HULL_SIZE
    material_bytes = 4 + len(model.hull_materials[0])
    transforms = materials + 4 + len(model.hull_materials) * material_bytes
    if field == "triangle_index":
        indices = struct.pack(">6H", *model.surfaces[0].indices)
        assert data.count(indices) == 1
        struct.pack_into(">H", data, data.index(indices), len(model.surfaces[0].verts))
    else:
        offset, size = (materials, material_bytes) if field == "collision_materials" else (transforms, 48)
        struct.pack_into(">I", data, offset, 1)
        del data[offset + 4:offset + 4 + size]
    assert len(D.parse(data).hulls) == 2
    path.write_bytes(data)
    row = check(module)
    assert not row["ok"] and MODEL in row["detail"] and reason in row["detail"]
