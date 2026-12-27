from mounts.sdk.doom2016.vt.board import check_layout
from mounts.doom_eternal.eternal.rules.board import layout, multilayer


def test_source_layout_packs_the_meshes_and_shares_exact_image_resources(tmp_path):
    recipe = {"demon": "demo", "slots": {"vt_family": "demo"}, "meshes": ["living"],
              "vt": {"materials": {"gib": {"kind": "gib"}}}}
    assets = [{"name": "living", "mesh": {"materials": ["skin"]}},
              {"name": "unused", "mesh": {"materials": ["unrelated"]}}]
    decls = {"material2/skin.decl": '{ inherit = "base"; edit = {} }',
             "material2/gib.decl": '{ inherit = "base"; edit = {} }',
             "material2/base.decl": '{ edit = { RenderLayers = { item[0] = { parms = {'
                                    ' albedo = { filePath = "body"; } normal = { filePath = "norm"; }'
                                    ' } } } } }'}

    class Images:
        def resource(self, path, slot, **kwargs):
            return path + "$" + slot

        def size(self, resource):
            return 256, 128

    r = layout.read(recipe, tmp_path, layout.mesh_materials(recipe, assets), multilayer.Decls(decls.__getitem__), Images())
    check_layout(r)
    rows = {m["material"]: m for m in r["materials"]}
    assert set(rows) == {"skin", "gib"}
    assert rows["gib"]["kind"] == "gib" and rows["skin"]["kind"] == "body"
    assert rows["skin"]["albedo"] == rows["gib"]["albedo"]
    assert rows["skin"]["rect"][2:] == [256, 128] and rows["gib"]["pages_of"] == "skin"
    assert set(r["sources"][0]["images"].values()) == {"body$albedo", "norm$normal"}

    recipe["vt"]["materials"]["skin"] = {"texel_density": 2}
    large = layout.read(recipe, tmp_path, {"skin"}, multilayer.Decls(decls.__getitem__), Images())
    check_layout(large)
    rows = {m["material"]: m for m in large["materials"]}
    assert rows["skin"]["rect"][2:] == [512, 256]
    assert rows["gib"]["rect"][2:] == [256, 128]
    assert large["sources"] == r["sources"]

    import pytest

    for bad in (0, 0.5, 65536):
        recipe["vt"]["materials"]["skin"]["texel_density"] = bad
        with pytest.raises(ValueError, match="invalid texel density"):
            layout.read(recipe, tmp_path, {"skin"}, multilayer.Decls(decls.__getitem__), Images())
