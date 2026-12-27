"""Hold the native per-draw allocation ceiling on previously written model bytes."""
import struct

from mounts.sdk.audit import audit_mod
from mounts.sdk.doom2016.model import bmodel, dmodel


def test_breakable_material_used_only_by_pieces(tmp_path):
    (tmp_path / "mod.json").write_text('{"snapmap-plus":{"salt":"test0001"}}')
    piece = tmp_path / "meshes/shard.dmodel"
    piece.parent.mkdir()
    name = "mods/test0001/skin/flesh"
    surface = dmodel.Surface(name, 0, 0, [], [])
    remap = dmodel.Remap(name, dmodel.remap_hash(name), 0, 0, 0)
    piece.write_bytes(dmodel.emit(dmodel.DModel(0, 1, (0,) * 6, [], [], [], [surface], [remap])))
    result = audit_mod(tmp_path, run_sim=False).sections["models"]
    assert not result["ok"]
    finding, = result["findings"]
    assert finding["kind"] == "dmodel.missing_material" and finding["material"] == name
    material = tmp_path / "materials/skin/flesh.decl"
    material.parent.mkdir(parents=True)
    material.write_text("{}")
    assert audit_mod(tmp_path, run_sim=False).sections["models"]["ok"]


def _string(stream, value):
    stream.write(struct.pack("<I", len(value)) + value)


def _model(path, counts, *, version=0x1b, patches=()):
    # Sparse geometry leaves the historical out-of-range draw representable without using the writer.
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as stream:
        stream.write(bytes([version]) + bmodel.EDITOR_HEADER[1:] + struct.pack(">I", len(counts)))
        for surface, count in enumerate(counts):
            _string(stream, f"stone_{surface}".encode())
            if version == 0x1b:
                stream.write(bytes(4))
            stream.write(struct.pack(">3I", 0xffffffff, 0, len(patches)))
            for patch in patches:
                _string(stream, patch)
            stream.write(struct.pack(">II", count, 3) + bmodel.DESCRIPTOR + struct.pack(">10f", *bmodel.HEADER_FLOATS))
            stream.seek(count * bmodel.VERTEX_SIZE, 1)
            stream.write(struct.pack(">3H", 0, 1, 2) + bytes(28) + bmodel.FOOTER_MARK)
        stream.write(struct.pack(">I", 0))


def test_existing_pack_checked_at_native_draw_boundary(tmp_path):
    (tmp_path / "mod.json").write_text("{}")
    model = tmp_path / "meshes/nested/rock.bmodel"
    _model(model, [65535, 65535])
    legacy = tmp_path / "assets/cooked/model/mods/test0001/patched.bmodel"
    _model(legacy, [3], version=0x19, patches=[b"stone_patch"])
    report = audit_mod(tmp_path, run_sim=False)
    assert report.ok
    assert report.sections["models"] == {"ok": True, "models_checked": 2, "draws_checked": 3, "findings": []}

    _model(model, [65535, 65536])
    report = audit_mod(tmp_path, run_sim=False)
    assert not report.ok
    finding, = report.sections["models"]["findings"]
    assert finding["kind"] == "bmodel.vertex_limit"
    assert finding["file"] == "meshes/nested/rock.bmodel"
    assert (finding["surface"], finding["material"], finding["vertices"]) == (1, "stone_1", 65536)
    assert "65535" in finding["message"]


def test_broken_static_model_reports_path_and_continues(tmp_path):
    (tmp_path / "mod.json").write_text("{}")
    bad = tmp_path / "meshes/a.bmodel"
    _model(bad, [3])
    bad.write_bytes(bad.read_bytes()[:25])
    _model(tmp_path / "meshes/b.bmodel", [3])
    section = audit_mod(tmp_path, run_sim=False).sections["models"]
    assert not section["ok"] and section["draws_checked"] == 1
    finding, = section["findings"]
    assert finding["file"] == "meshes/a.bmodel" and "draw 0" in finding["message"]
