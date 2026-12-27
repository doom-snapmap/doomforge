"""The emitted wound layer follows the stock key set (no bloom, sssmap or shadow program); synthetic text only."""

from __future__ import annotations

from mounts.doom_eternal.eternal.emit.emitter import WOUND_LAYER_KEYS, is_wound_layer, strip_wound_layer_keys

BOARD_TEXT = "\n".join([
    "{", "surfacetype\tsurftype_flesh", 'diffusemap\t"mods/x/a.tga"', "ambientprogram\tskinvmtrwounds",
    "shadowprogram\tshadowvmtrclipspheres", "zprepassprogram\tprezdrawwound", 'sssmap\t"_black"',
    "sssmaskscale\t4.000000", "packedspec\t1.000000", 'bloommask\t"mods/x/a_e.tga"',
    "bloomcolor\t{ 1.000000, 0.297600, 0.088200, 1.000000 }", "bloommaskscale\t4.000000",
    "woundbloodblend\tmods/x/blood.tga", "usewoundclip\t0.000000", 'landpagefile\t"mods/x/fam"', "}", ""])


def test_wound_layer_is_the_in_mesh_wounds_material_only():
    assert is_wound_layer("models/monsters/tyrant/tyrant_wounds", "wound")
    assert not is_wound_layer("models/monsters/tyrant/tyrant_cs", "wound")          # a gore model's wound-kind material
    assert not is_wound_layer("models/monsters/tyrant/tyrant_wounds", "body")


def test_an_unplaced_sibling_cannot_replace_the_body_kit_of_a_shared_mesh():
    from mounts.sdk.core.decl.decltext import parse
    from mounts.doom_eternal.eternal.rules.model.kits import mesh_kits

    parent = 'init { mesh "shared.md6mesh" }\nmeshKits {\n Body 2 {\n "Base" = "skin"\n "Shield" = "skin armor"\n }\n}'
    models = {"base": parent, "variant": 'init { inherit "base" }'}
    entity = parse('{ edit = { renderModelInfo = { model = "base"; showHideMeshInfo = { bodyKit = "Shield"; } } } }')

    class Decls:
        def names(self, kind):
            return list(models) if kind == "md6def" else ["actor"]

        def has(self, kind, name):
            return name in self.names(kind)

        def _read(self, kind, name):
            return models[name]

        def tree(self, kind, name):
            return entity

    kits, active, users = mesh_kits(Decls())["shared.md6mesh"]
    assert kits == {"Base": ["skin"], "Shield": ["skin", "armor"]}
    assert active == "Shield" and users == ["actor"]


def test_strip_removes_exactly_the_keys_no_stock_wound_layer_writes():
    out = strip_wound_layer_keys(BOARD_TEXT).split("\n")
    names = {line.split("\t", 1)[0] for line in out}
    assert not names & set(WOUND_LAYER_KEYS)
    # everything the stock `*_wounds` materials do write survives, in order
    for kept in ("ambientprogram", "zprepassprogram", "sssmaskscale", "packedspec", "woundbloodblend", "usewoundclip",
                 "landpagefile", "diffusemap"):
        assert kept in names
    assert out[0] == "{" and out[-2] == "}" and out[-1] == ""
    assert len(out) == len(BOARD_TEXT.split("\n")) - len(WOUND_LAYER_KEYS)


def test_a_wound_layer_whose_pages_carry_a_mask_keeps_its_bloom_keys():
    # G3: without bloomcolor / bloommaskscale skinvmtrwounds lights its pages' mask at the decl defaults (8, white)
    out = strip_wound_layer_keys(BOARD_TEXT, keep_bloom=True).split("\n")
    names = {line.split("\t", 1)[0] for line in out}
    assert {"bloommask", "bloomcolor", "bloommaskscale"} <= names
    assert not names & {"sssmap", "shadowprogram"}


# ---------------------------------------------------------------- the Gore mesh kit (what hides the layer at spawn)
from mounts.sdk.doom2016.anim.editor import editor_md6def
from mounts.doom_eternal.eternal.rules.animation import md6grammar as legacy


def test_destructible_surfaces_stay_out_of_the_gore_kit():
    # DOOM 2016 hides the Gore kit's surfaces at spawn; a destructible's intact surface is drawn until its wound opens
    src = ('meshKits {\n\tGore 3 {\n\t\t"a_chunk_base" = "a_chunk_base"\n\t\t"b_breakable_base" = "b_breakable_base"\n'
           '\t\t"c_chunk_base" = "c_chunk_base"\n\t}\n}\n')
    out, removed = legacy._translate_mesh_kits(src)
    assert '"b_breakable_base"' not in out and '"a_chunk_base"' in out and '"c_chunk_base"' in out


TRANSLATED = 'meshKits {\n\tGore 2 {\n\t\t"a_chunk" = "a_chunk"\n\t\t"c_chunk" = "c_chunk"\n\t}\n\tDoor 0 {\n\t}\n}\n'


def test_editor_md6def_carries_the_kits_before_the_weight_override():
    text = editor_md6def("md6/x.md6mesh", "md6/idle.md6anim", TRANSLATED)
    assert text.index("eyeInfoCollection") < text.index("meshKits") < text.index("userChannelWeightGroupOverride")
    assert "meshKits" not in editor_md6def("md6/x.md6mesh", "md6/idle.md6anim")


def test_a_mask_cut_demon_takes_its_wound_materials_out_of_the_sphere_cut_too():
    # R-LV1: a pre-cut kill body's cut caps draw with the demon's wound material outside the Gore kit; at the decl
    # default usewoundclip 1 the wound pre-pass clipped them to the open spheres and the body showed holes
    from mounts.doom_eternal.eternal.emit.stages.board import sphere_opt_out
    from mounts.doom_eternal.eternal.rules.gore.build import CUT_MODEL_KEYS
    from mounts.sdk.doom2016.vt import material as VM

    assert sphere_opt_out("wound", True) == CUT_MODEL_KEYS == sphere_opt_out("body", True)
    assert sphere_opt_out("gib", True) == {} and sphere_opt_out("wound", False) == {} == sphere_opt_out("body", False)
    lines = VM.decl_text("cs", (0, 0, 0, 0), "mods/x/fam", "", "", kind="wound",
                         keys=sphere_opt_out("wound", True)).split("\n")
    assert lines.count("zprepassprogram\tprezdrawwound") == 1 and "usewoundclip\t0.000000" in lines
    assert "ambientprogram\tskinvmtrwounds" in lines


def test_a_mask_cut_body_names_the_pre_pass_that_reads_its_sphere_opt_out():
    # G7: a body that names no pre-pass is drawn there by the engine's built-in wound pre-pass, which reads
    # usewoundclip at its decl default 1 (the body's parm block keeps no parm its own programs do not read), so the
    # wound spheres cut its skin past the kit.  The body names prezdrawwound, which reads the 0 it writes.
    from mounts.doom_eternal.eternal.rules.gore.build import CUT_MODEL_KEYS
    from mounts.sdk.doom2016.vt import material as VM

    lines = VM.decl_text("torso", (0, 0, 0, 0), "mods/x/fam", "", "", kind="body", keys=CUT_MODEL_KEYS).split("\n")
    assert lines.count("zprepassprogram\tprezdrawwound") == 1
    assert "usewoundclip\t0.000000" in lines
    # written with the programs (the stock order), the body's own ambient and shadow programs kept
    assert lines.index("ambientprogram\tskinvmtr") < lines.index("zprepassprogram\tprezdrawwound") < lines.index(
        'sssmap\t"_black"')
    assert "shadowprogram\tshadowvmtrclipspheres" in lines
    # a body the masks do not cut keeps the engine's own pre-pass and the stock sphere cut
    plain = VM.decl_text("torso", (0, 0, 0, 0), "mods/x/fam", "", "", kind="body").split("\n")
    assert not any(line.startswith(("zprepassprogram", "usewoundclip")) for line in plain)


def test_an_ember_cap_switches_off_2016s_wound_blood_with_a_zero_alpha_wound_texture():
    # G9: an isember cap's whole wound block is in its pages; 2016's APPLY_GORE_WOUND mask is
    # sat((1 - sat(b / 2) - (1 - w)) * 3) with w the wound tile's alpha, so a zero-alpha tile adds no blood colour
    from types import SimpleNamespace

    from mounts.sdk.doom2016.image import bimage as B
    from mounts.doom_eternal.eternal.emit.emitter import Emitter

    put = {}
    names = SimpleNamespace(image_path=lambda n: "generated/image/" + n, add=lambda n: None,
                            raw_name=lambda n: "mods/x/" + n)
    stub = SimpleNamespace(names=names, files={}, _put=lambda c: put.setdefault(c.path, c))
    ref = Emitter._no_wound_texture(stub, "models/monsters/tyrant/tyrant_gun_destructable")
    assert ref == "mods/x/models/monsters/tyrant/tyrant_gun_destructable_nowound.tga"
    (carried,) = put.values()
    img = B.parse(carried.body)
    assert (img.width, img.height) == (4, 4)
    assert img.fmt_block[0] == B.FMT_BC3
    pixels = B.decode_mip(img.mips[0].data, 4, 4, img.fmt_block[0])
    assert len(pixels) == 16 and all(p[3] == 0 for p in pixels)
