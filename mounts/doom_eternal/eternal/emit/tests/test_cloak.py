from types import SimpleNamespace

import pytest

from mounts.sdk.doom2016.anim.decltree import parse_text
from mounts.sdk.doom2016.modfolder.names import NameMap
from mounts.doom_eternal.eternal.emit.base import Carried, EmitError
from mounts.doom_eternal.eternal.emit.cloak import bind
from mounts.doom_eternal.eternal.emit.emitter import Emitter
from mounts.sdk.doom2016.model import md6_codec as codec


def _fixture():
    emitter = Emitter.__new__(Emitter)
    names = emitter.names = NameMap("abcd1234")
    emitter.files = {}
    emitter.report = {}
    emitter.recipe = {"entity": {"model": "base.md6", "entitydef": "test"},
                      "mesh_material_keep": ["_emptyname"]}
    emitter.vt_materials = {"skin": {}}
    emitter._decl("material", "skin", """{
diffusemap "diffuse"
bumpmap "normal"
specularmap "spec"
powermap "p"
usevirtualmapping 1
virtualmapping { 1, 1, 0, 0 }
landpagefile "mods/abcd1234/board"
virtualtexturefeedbackfloat { 1, 1024, 245760, 16 }
}""")
    emitter._decl("md6def", "base.md6", """{
init { mesh "md6/mods/abcd1234/test.md6mesh" }
events {
    anim "clip" {
        event "ae_startFX" {
            frame 3
            fxCondition_t show
        }
        event "ae_startFX" {
            frame 8
            fxCondition_t cloak
        }
    }
}
}""")
    mesh = "md6/test.md6mesh"
    path = names.mesh_path(mesh)
    parts = [codec.Md6MeshGeom(name, names.salted("skin").encode()) for name in (b"body", b"body$1")]
    parts.append(codec.Md6MeshGeom(b"mask", b"_emptyname"))
    cooked = codec.serialize_mesh(codec.Md6MeshFile(meshes=parts))
    emitter.files[path] = Carried(path, cooked, "mesh", "converted", mesh)
    return SimpleNamespace(emitter=emitter, asset=emitter.files[path], names=names,
                           setup=({"show": False, "cloak": True}, "{}", {}))


def test_baked_cells_switch_on_the_same_actor_without_an_extra_draw():
    case = _fixture()
    bind(case.emitter, case.setup)
    body = codec.parse_mesh(case.asset.body)
    assert [p.material for p in body.meshes] == [b"mods/abcd1234/phase/skin"] * 2 + [b"_emptyname"]
    assert codec.serialize_mesh(body) == case.asset.body
    files = case.emitter.files
    assert b"skinvmtrspectre" in files[case.names.decl_path("material", "phase/skin")].body
    model = parse_text(files[case.names.decl_path("md6def", "base.md6")].body.decode())
    commands = [e for e in model.find("events").find("anim").all("event") if e.name == "ae_setMaterial"]
    assert [e.find("material").name for e in commands] == [
        "mods/abcd1234/skin", "mods/abcd1234/skin", "mods/abcd1234/phase/skin", "mods/abcd1234/phase/skin"]
    assert case.emitter.report["cloak"]["commands"] == 4
    assert case.asset.source in case.emitter.report["material_remaps"]


def test_non_board_draw_cannot_be_silently_hidden():
    case = _fixture()
    case.emitter.vt_materials.clear()
    with pytest.raises(EmitError, match="no board placement"):
        bind(case.emitter, case.setup)
