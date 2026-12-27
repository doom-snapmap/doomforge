"""Child slots in a binary container require agreement with the wound declarations."""

from mounts.sdk.core.decl.decltext import parse
from mounts.doom_eternal.eternal.rules.gore.masks import expanded_rows


def test_child_after_parent_retains_duplicates_and_checks_each_mask():
    wounds = {
        "cut": parse('{ edit = { childWounds = { num = 1; item[0] = "skin"; } } }'),
        "skin": parse('{ edit = { woundMasks = { num = 1; item[0] = "a"; } } }'),
    }
    names = ["cut", "skin"]
    empty, full = {"meshes": []}, {"meshes": [1]}
    bake = {"wounds": [empty, full, full]}
    assert expanded_rows(bake, names, wounds.get) == ["cut", "skin", "skin"]
    assert expanded_rows(bake, ["cut"], wounds.get) is None
    assert expanded_rows(bake, ["missing"], wounds.get) is None
    assert expanded_rows({"wounds": [full, empty, full]}, names, wounds.get) is None
    del wounds["skin"]
    assert expanded_rows({"wounds": [empty, full]}, ["cut"], wounds.get) is None


def test_empty_constant_masks_need_evidence_of_an_unbound_surface():
    def check(texture, material, mesh, populated=False):
        fields = f'woundTexture = "textures/system/constant_color/{texture}.tga";'
        if material:
            fields += f' baseMaterial = "{material}";'
        wound = parse('{ edit = { woundMasks = { num = 1; item[0] = { ' + fields + ' } } } }')
        bake = {"wounds": [{"meshes": [3] if populated else []}]}
        return expanded_rows(bake, ["test"], lambda name: wound, mesh_materials=mesh)

    assert check("white", None, ["skin"]) == ["test"]
    assert check("black_noalpha", "other", ["skin"]) == ["test"]
    assert check("black_noalpha", "other", []) is None
    assert check("black_noalpha", "skin", ["SKIN"]) is None
    assert check("white", "skin", ["skin"]) is None
    assert check("nonconstant", None, ["skin"]) is None
    assert check("white", "skin", ["skin"], True) == ["test"]


def test_surface_bindings_must_predict_all_rows_before_allowing_an_obsolete_mask():
    def mask(material):
        return parse('{ edit = { woundMasks = { num = 1; item[0] = { baseMaterial = "'
                     + material + '"; woundTexture = "image.tga"; } } } }')

    names = ["current", "retired"]
    wounds = {name: mask(name) for name in names}
    bake = {"wounds": [{"meshes": [1]}, {"meshes": []}]}
    assert expanded_rows(bake, names, wounds.get, mesh_materials=["current"]) == names
    assert expanded_rows(bake, names, wounds.get, mesh_materials=["other"]) is None
    assert expanded_rows(bake, names, wounds.get, mesh_materials=names) is None
    assert expanded_rows(bake, names, wounds.get, mesh_materials=[]) is None


def test_extra_empty_self_reference_and_terminal_white_require_verified_repeated_cuts():
    def wound(child, material, image):
        child = f'childWounds = {{ num = 1; item[0] = "{child}"; }}' if child else ""
        material = f'baseMaterial = "{material}";' if material else ""
        return parse('{ edit = { ' + child + ' woundMasks = { num = 1; item[0] = { ' + material
                     + ' woundTexture = "' + image + '"; } } } }')

    white = "textures/system/constant_color/white.tga"
    wounds = {"main": wound("edge", "skin", "main.tga"), "edge": wound("", "skin", "edge.tga"),
              "blank": wound("blank", "", white), "tip": wound("", "skin", white)}
    empty = {"meshes": [], "sphere": (0., 0., 0., 0.)}

    def row(vertex, value):
        return {"meshes": [{"mesh": 0, "lods": [([vertex], bytes([value]))]}]}

    def resolve(names, baked):
        return expanded_rows({"wounds": baked}, names, wounds.get, mesh_materials=["skin"])

    names = ["main", "edge", "blank", "tip"]
    prefix = [row(1, 10), row(2, 12), row(2, 28)]
    baked = prefix + [empty, empty, empty, row(0, 0)]
    assert resolve(names, baked) == ["main", "edge", "edge", "blank", "blank", "blank", "tip"]
    assert resolve(names, prefix + [empty, empty, row(0, 0), row(0, 0)]) is None
    assert resolve(names, prefix + [empty, empty, dict(empty, sphere=(0., 0., 0., 1.)), row(0, 0)]) is None
    assert resolve(["main", "edge", "tip"], prefix + [empty]) == ["main", "edge", "edge", "tip"]
    for mismatch in (row(3, 12), row(2, 11)):
        assert resolve(names, prefix[:2] + [mismatch] + baked[3:]) is None
        assert resolve(["main", "edge", "tip"], prefix[:2] + [mismatch, empty]) is None
    # Leading white placeholders also occur before a complete run of repeated cuts.
    lead = ["tip", "main", "edge"]
    assert resolve(lead, [empty] + prefix) == ["tip", "main", "edge", "edge"]
    assert resolve(lead, [dict(empty, sphere=(0., 0., 0., 1.))] + prefix) is None
    assert resolve(lead, [empty] + prefix[:2] + [row(3, 12)]) is None
