import hashlib
import json
from pathlib import Path

import pytest

from mounts.sdk.core import package
from mounts.doom_eternal.eternal.emit import emitter
from mounts.doom_eternal.eternal.read.decls import EternalDecls
from mounts.doom_eternal.eternal.rules.animation.table import REQUIRED
from mounts.doom_eternal.eternal.rules.board import layout, multilayer
from mounts.doom_eternal.eternal.rules.model.inputs import model_inputs
from mounts.doom_eternal.eternal.rules.model.kits import mesh_kits


def test_clip_aliases_only_share_identical_skeletons(monkeypatch):
    from mounts.doom_eternal.eternal.emit.stages import model

    monkeypatch.setattr(model, "_read_object", lambda body: body)
    recipe = {"skeletons": ["main"], "clip_skeleton_aliases": {"other": "main"}}
    by_name = {k: {"family": "skeleton", "body": b"rig"} for k in ("main", "other")}
    assert model._clip_aliases(recipe, by_name) == {"other": "main"}
    by_name["other"]["body"] = b"different"
    with pytest.raises(model.EmitError, match="identical"):
        model._clip_aliases(recipe, by_name)
    del by_name["other"]
    with pytest.raises(model.EmitError, match="identical"):
        model._clip_aliases(recipe, by_name)


@pytest.fixture
def closure(tmp_path, monkeypatch):
    owner = "sky_warden"
    monkeypatch.setattr(package, "DEMONS", tmp_path)
    package_dir = tmp_path / owner
    package_dir.mkdir()
    (package_dir / "package.json").write_text(json.dumps({
        "schema": package.SCHEMA, "id": owner, "name": "Sky Warden", "kind": "enemy",
        "source": {"game": "doom-eternal", "entity": "z/selected"}, "target": {"game": "doom-2016"}, "facets": {}}))
    mesh = "geometry/borrowed.md6mesh"
    child = "md6def/actors/casing.md6"
    docs = {("entitydef", "z/selected"): '{ inherit = "catalog/source"; }',
            ("entitydef", "catalog/source"): '{ edit = { renderModelInfo = { model = "' + child + '";'
                ' showHideMeshInfo = { bodyKit = "Paint"; } } } }',
            ("entitydef", "a/visitor"): '{ editorVars = { placeable = true; } edit = { renderModelInfo = { model = "'
                + child + '"; showHideMeshInfo = { bodyKit = "Glass"; } } } }',
            ("md6def", child): 'init { inherit "md6def/fixtures/base.md6" }',
            ("md6def", "md6def/fixtures/base.md6"): 'init { mesh "' + mesh + '" }\nmeshKits {\n Body 2 {\n'
                ' "Paint" = "outer"\n "Glass" = "inner"\n }\n}',
            ("md6def", "md6def/other/casing.md6"): 'init { mesh "shell/foreign.md6mesh" }',
            ("material2", "surfaces/glaze"): '{ inherit = "base/paint"; edit = {} }',
            ("material2", "base/paint"): '{ edit = { Parms = { isember = 0; } } }'}
    assets = []
    for (kind, name), text in docs.items():
        body = text.encode()
        digest = hashlib.sha256(body).hexdigest()
        obj = tmp_path / digest
        obj.write_bytes(body)
        assets.append({"family": "decl/" + kind, "name": f"generated/decls/{kind}/{name}.decl", "status": "extracted",
                       "body": {"object": str(obj), "sha256": digest}})
    for name, rig, materials in [(mesh, "rig/brass.md6skl", ["surfaces/glaze"]),
                                 ("shell/foreign.md6mesh", "rig/foreign.md6skl", ["room/unused"])]:
        assets.append({"family": "baseModel", "name": name, "status": "extracted",
                       "mesh": {"skeleton": rig, "materials": materials}})
    inventory = tmp_path / "inventory.json"
    inventory.write_text(json.dumps({"schema": "doomforge.full-inventory.v1", "assets": assets}))
    return {"demon": owner, "entity": {"model": "host/alias.md6"}, "vt": {}, "slots": {"vt_family": "bronze"}}, inventory


def test_selected_entity_supplies_its_model_and_board(closure):
    recipe, inventory = closure
    src = EternalDecls(inventory)
    got = model_inputs(recipe, inventory, src)
    assert got["md6defs"] == {"host/alias.md6": {"mesh": "geometry/borrowed.md6mesh",
                                                  "source": "md6def/actors/casing.md6"}}
    assert got["meshes"] == ["geometry/borrowed.md6mesh"] and got["skeletons"] == ["rig/brass.md6skl"]
    materials = layout.mesh_materials(got, src.assets)
    assert materials == {"surfaces/glaze"}
    inks = layout.read(got, inventory.parent, materials, multilayer.Decls.from_inventory(src), object())
    assert [r["material"] for r in inks["materials"]] == ["surfaces/glaze"]
    assert mesh_kits(src)[got["meshes"][0]][1] == "Glass"
    assert mesh_kits(src, "z/selected")[got["meshes"][0]][1] == "Paint"
    assert mesh_kits(src, "a/visitor")[got["meshes"][0]][1] == "Glass"


def test_explicit_model_inputs_are_preserved_and_missing_rigs_are_reported(closure):
    recipe, inventory = closure
    explicit = dict(recipe, meshes=["shell/foreign.md6mesh"], md6defs={})
    assert model_inputs(explicit, inventory)["skeletons"] == ["rig/foreign.md6skl"]
    frozen = dict(explicit, skeletons=["elsewhere"], mesh_material_keep=[])
    assert model_inputs(frozen, Path("never-read")) is frozen
    with pytest.raises(ValueError, match="no skeleton for mesh missing"):
        model_inputs(dict(explicit, meshes=["missing.md6mesh"]), inventory)


def test_explicit_model_mapping_alone_supplies_the_mesh_list(closure):
    recipe, inventory = closure
    explicit = dict(recipe, demon="no_source_package", animlayer_table="no_animation_table.json",
                    md6defs={"alias.md6": {"mesh": "shell/foreign.md6mesh"}})
    got = model_inputs(explicit, inventory)
    assert got["meshes"] == ["shell/foreign.md6mesh"] and got["skeletons"] == ["rig/foreign.md6skl"]
    assert model_inputs(dict(explicit, skeletons=["custom/rig"]), None)["meshes"] == got["meshes"]


def test_an_animation_attachment_can_share_the_primary_models_leaf(closure, tmp_path):
    recipe, inventory = closure
    model = "md6def/other/casing.md6"
    table = dict.fromkeys(REQUIRED, "")
    table["md6def_sources"] = [model, "md6def/actors/casing.md6", model]
    path = tmp_path / "animation.json"
    path.write_text(json.dumps(table))
    recipe = dict(recipe, animlayer_table=str(path))
    got = model_inputs(recipe, inventory)
    assert got["meshes"] == ["geometry/borrowed.md6mesh", "shell/foreign.md6mesh"]
    assert got["skeletons"] == ["rig/brass.md6skl", "rig/foreign.md6skl"]
    assert list(got["md6defs"]) == ["host/alias.md6", "other/casing.md6"]
    with pytest.raises(ValueError, match="other/casing.md6 needs mesh"):
        model_inputs(dict(recipe, meshes=["geometry/borrowed.md6mesh"]), inventory)
    with pytest.raises(ValueError, match="both .* select output model"):
        model_inputs(dict(recipe, entity={"model": "other/casing.md6"}), inventory)


def test_a_no_kit_owner_cannot_acquire_a_foreign_kit_on_the_same_mesh(closure):
    _, inventory = closure
    src = EternalDecls(inventory)
    src._cache["md6def", "md6def/other/casing.md6"] = 'init { mesh "geometry/borrowed.md6mesh" }'
    src._cache["entitydef", "z/selected"] = '{ edit = { renderModelInfo = { model = "md6def/other/casing.md6"; } } }'
    assert "geometry/borrowed.md6mesh" not in mesh_kits(src, "z/selected")


def test_inheriting_body_kit_and_skin_across_independent_gore_override(closure):
    _, inventory = closure
    src = EternalDecls(inventory)
    child = ("md6def", "md6def/actors/casing.md6")
    src._cache[child] = src._read(*child) + '\nmeshKits {\n Gore 0 {\n }\n}'
    parent = ("entitydef", "catalog/source")
    src._cache[parent] = src._read(*parent).replace("showHideMeshInfo", 'materialRemap = { num = 1; '
        'item[0] = { from = "surfaces/glaze"; to = "surfaces/patina"; } } showHideMeshInfo')
    remaps = {}
    assert mesh_kits(src, "z/selected", remaps=remaps)["geometry/borrowed.md6mesh"][1] == "Paint"
    assert remaps == {"geometry/borrowed.md6mesh": ("z/selected", {"surfaces/glaze": "surfaces/patina"})}
    src._cache[child] = src._cache[child].replace("Gore 0", "Body 0")
    assert "geometry/borrowed.md6mesh" not in mesh_kits(src, "z/selected")


@pytest.mark.parametrize("explicit_source", [True, False])
def test_gore_bakes_use_full_source_identity_on_a_shared_mesh(closure, tmp_path, monkeypatch, explicit_source):
    from mounts.doom_eternal.eternal.rules.gore import masks

    recipe, inventory = closure
    doc = json.loads(inventory.read_bytes())
    index = {r["name"]: r for r in doc["assets"]}
    parent = "generated/decls/md6def/md6def/fixtures/base.md6.decl"
    index["generated/decls/md6def/md6def/other/casing.md6.decl"]["body"] = index[parent]["body"]
    for folder in ("actors", "other"):
        text = ('{ edit = { model = "md6def/' + folder + '/casing.md6"; } }').encode()
        obj = tmp_path / (folder + ".decl")
        obj.write_bytes(text)
        doc["assets"].append({"family": "decl/gorecontainer", "name": f"generated/decls/gorecontainer/{folder}.decl",
                              "status": "extracted", "body": {"object": str(obj), "sha256": hashlib.sha256(text).hexdigest()}})
    inventory.write_text(json.dumps(doc))
    mesh = "geometry/borrowed.md6mesh"
    spec = {"mesh": mesh}
    if explicit_source:
        spec["source"] = "md6def/actors/casing.md6"
    target = "independent.md6" if explicit_source else "casing.md6"
    recipe = dict(recipe, meshes=[mesh], md6defs={target: spec})
    e = emitter.Emitter(recipe, tmp_path / "out", inventory=inventory, cache=tmp_path, doom_root=tmp_path)
    monkeypatch.setattr(masks, "load", lambda name, cache: b"fixture")
    monkeypatch.setattr(masks, "parse", lambda b: {"mesh": mesh, "wounds": []})
    assert [row["container"] for row in e._gore_bakes()[mesh]] == ["actors"]
    assert [row["name"] for row in e.excluded] == ["gorecontainer/other"]


def test_normal_emit_uses_its_filtered_bindings_to_plan_the_board(closure, tmp_path, monkeypatch):
    monkeypatch.setattr(emitter.P, "primary_home", lambda: tmp_path.parent)
    recipe, inventory = closure
    recipe.update(schema="doomforge.emit-recipe.v1", inventory=str(inventory))
    emit_json = tmp_path / "emit.json"
    emit_json.write_text(json.dumps(recipe))
    out = tmp_path / "out"
    out.mkdir()
    (out / "mod.json").write_text(json.dumps({"name": "Sky Warden", "snapmap-plus": {"format": 2, "salt": "orbit913"}}))
    monkeypatch.setattr(emitter, "StockIndex", lambda root: None)
    monkeypatch.setattr(emitter.Emitter, "_ledger_begin", lambda e: None)
    monkeypatch.setattr(emitter.Emitter, "_blade", lambda e: None)
    monkeypatch.setattr(multilayer, "Images", lambda **kw: object())

    def selected_bindings(e):
        assert e.recipe["meshes"] == ["geometry/borrowed.md6mesh"]
        e.mesh_materials = {e.recipe["meshes"][0]: ["surfaces/glaze"]}

    class ReachedBake(Exception):
        pass

    def bake(e, members, family):
        assert members == [e] and family == "mods/orbit913/bronze"
        assert [row["material"] for row in e._planned["materials"]] == ["surfaces/glaze"]
        raise ReachedBake

    monkeypatch.setattr(emitter.Emitter, "_convert_binaries", selected_bindings)
    monkeypatch.setattr(emitter.Emitter, "_bake_board", bake)
    with pytest.raises(ReachedBake):
        emitter.emit("sky_warden", out, recipe=emit_json, inventory=inventory, cache=tmp_path, doom_root=tmp_path)
