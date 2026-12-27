"""tools/vt, the private virtual-texture family baker (product docs/vt-baker.md):
member geometry, layouts, the material form, and a small bake validated end to
end (the codec and the game-decoder round trip run when their binaries and the
DOOM 2016 install are present)."""

from __future__ import annotations

import json
import os
import struct
from pathlib import Path

import numpy as np
import pytest

from mounts.doom_eternal.eternal.rules.board import bake
from mounts.sdk.doom2016.vt import material, mega2, page
from mounts.doom_eternal.eternal.rules.board import validate

REPO = Path(__file__).resolve().parents[5]
HDP_DLL = Path(__import__("mounts.sdk.doom2016.vt.hdp", fromlist=["_native"])._native("hdp.dll"))


def test_level_table_follows_the_product_geometry():
    table = mega2.level_table(1)
    assert [row[2] for row in table] == [512, 256, 128, 64, 32, 16, 8, 4, 2, 1, 1, 1]
    assert mega2.CELLS == 349527
    assert [row[4] for row in table][:3] == [0, 512 * 512, 512 * 512 + 256 * 256]
    col, row = mega2.square_origin(6)
    assert (col, row) == (1, 1)
    assert mega2.level_table(6)[0][:2] == (512, 512)
    with pytest.raises(ValueError):
        mega2.square_origin(17)


def test_write_member_header_index_and_table(tmp_path):
    pages = [b"\x1e\x1e\x1e\x04" + struct.pack(">5H", 1, 1, 1, 0, 0) + b"\x60\x00" + b"abc", b"x" * 40]
    path = tmp_path / "virtualtextures" / "mods" / "abcdefgh" / "fam_sq1.mega2"
    path.parent.mkdir(parents=True)
    size = mega2.write_member(str(path), 1, {(0, 0, 0): 0, (11, 0, 0): 1}, pages)
    raw = path.read_bytes()
    assert len(raw) == size
    assert struct.unpack_from("<4I", raw, 0) == (mega2.MAGIC, 2, 16, 12)
    table_off, index_off, count, cells = struct.unpack_from("<QQII", raw, 0x38)
    assert (count, cells) == (2, mega2.CELLS)
    assert index_off == mega2.HDR + sum(len(p) for p in pages)
    assert struct.unpack_from("<I", raw, index_off)[0] == 0
    assert struct.unpack_from("<I", raw, index_off + 4)[0] == mega2.EMPTY
    assert struct.unpack_from("<QQ", raw, table_off + 16) == (mega2.HDR + len(pages[0]), 40)
    with pytest.raises(ValueError):
        mega2.write_member(str(path), 1, {(0, 600, 0): 0}, pages)


def test_member_names_follow_the_builder_rule():
    assert validate.check_name("x/virtualtextures/mods/abcdefgh/tyrant_sq1.mega2") == []
    assert validate.check_name("virtualtextures/mods/abcdefgh/Tyrant_sq1.mega2")
    assert validate.check_name("virtualtextures/mods/abcdefgh/tyrant_vmtr_sq1.mega2")
    assert validate.check_name("virtualtextures/mods/abcdefgh/tyrant_sq17.mega2")
    assert validate.family_of("o/virtualtextures/mods/abcdefgh/tyrant_sq1.mega2") == "mods/abcdefgh/tyrant"


def test_the_tyrant_layout_is_every_lit_surface_at_eternal_resolution():
    lay = json.loads((REPO / "doomforge" / "demons" / "tyrant" / "board.json").read_text(encoding="utf-8"))
    lay["family"] = "mods/abcdefgh/tyrant"
    bake.check_layout(lay)
    names = [m["name"] for m in lay["materials"]]
    assert len(set(names)) == len(names)
    materials = [m["material"] for m in lay["materials"]]
    assert len(set(materials)) == len(materials) == 19
    kinds = {m["material"].rsplit("/", 1)[-1]: m["kind"] for m in lay["materials"]}
    # the rocket on a demon program; every destructible material a gib piece names on the wound program
    assert kinds["rocket"] == "projectile"
    assert {k for k, v in kinds.items() if v == "gib"} == {
        "tyrant_gun_destructable", "tyrant_armleft_destructable", "tyrant_horn_destructable",
        "tyrant_legplates_destructable", "tyrant_sigdeath_head_destructable", "tyrant_meat_destructable"}
    owners = bake.owners(lay)
    sizes = {m["name"]: tuple(m["rect"][2:]) for m in owners}
    # Eternal's own sizes, no resampling (images.json of the decode)
    assert sizes["torso"] == sizes["wounds"] == (2048, 2048)
    assert sizes["rocket"] == (512, 1024)
    assert all(v == (1024, 1024) for k, v in sizes.items() if k not in ("torso", "wounds", "rocket"))
    for m in owners:
        for kind in ("albedo", "normal", "specular", "smoothness"):
            assert m[kind].endswith(f"_{kind}.png")
    for m in lay["materials"]:
        if m.get("pages_of"):
            assert m["pages_of"] in {o["name"] for o in owners} and "rect" not in m
    bad = dict(lay, materials=lay["materials"] + [dict(lay["materials"][0], name="dup")])
    with pytest.raises(ValueError, match="overlaps"):
        bake.check_layout(bad)
    with pytest.raises(ValueError):
        bake.check_layout(dict(lay, family="mods/abcdefgh/x_vmtr"))
    with pytest.raises(ValueError, match="page boundary"):
        bake.check_layout(dict(lay, materials=[dict(owners[0], rect=[7, 0, 64, 64])]))


def test_eternal_image_names_classify_by_mtlkind_then_suffix():
    from mounts.doom_eternal.eternal.read import images as EI

    t = "models/monsters/tyrant/tyrant_"
    assert EI.classify(t + "gun_n.tga$streamed$mtlkind=normal", t) == ("gun", "normal")
    assert EI.classify("models/weapons/ammo/rocket_local.tga$streamed$mtlkind=normal", "models/weapons/ammo/") == ("rocket", "normal")
    assert EI.classify("models/weapons/ammo/rocket_pm.tga$x$streamed$mtlkind=smoothness", "models/weapons/ammo/") == ("rocket", "smoothness")
    assert EI.classify(t + "wounds_sss.tga$streamed$mtlkind=sssmask", t) == ("wounds", "sss")
    assert EI.classify(t + "wounds_glow.tga$bc7$streamed", t) == ("wounds", "glow")
    assert EI.classify(t + "head_horn_blood.tga$bc7srgb$streamed", t) == ("head_horn", "blood")
    assert EI.classify("models/monsters/gorekit/gorekit_heat_mask.tga$bc7srgb$streamed", "models/monsters/gorekit/") == ("gorekit", "heatmask")
    # 35 is BC7 sRGB ($bc7srgb), 34 BC3 sRGB ($bc3srgb)
    assert EI.BCN[35] == ("RGBA", 7) and EI.BCN[34] == ("RGBA", 3)


def test_the_planes_hold_what_the_demon_programs_read(tmp_path):
    """Plane 1 = thickness, grey specular, 0, normal Y (packedspec); plane 2 = emissive mask (sqrt of the
    linear intensity), subsurface mask, cover 255, power -- the stock Baron and Cyberdemon page form."""
    from PIL import Image

    size = (8, 8)
    Image.new("RGB", size, (10, 20, 30)).save(tmp_path / "a.png")
    Image.new("RGBA", size, (128, 64, 255, 255)).save(tmp_path / "n.png")
    Image.new("RGB", size, (100, 100, 100)).save(tmp_path / "s.png")
    Image.new("L", size, 200).save(tmp_path / "g.png")
    Image.new("RGB", size, (255, 0, 0)).save(tmp_path / "e.png")
    Image.new("RGB", size, (90, 30, 10)).save(tmp_path / "sss.png")
    m = {"name": "p", "rect": [0, 0, 8, 8], "albedo": "a.png", "normal": "n.png", "specular": "s.png",
         "smoothness": "g.png", "emissive": [["e.png", "srgb"]], "sss": "sss.png"}
    p = bake.material_planes(m, str(tmp_path))
    assert tuple(p[0, 0, 0]) == (10, 20, 30, 128)
    assert tuple(p[1, 0, 0]) == (90, 100, 0, 64)
    assert tuple(p[2, 0, 0]) == (255, 90, 255, 200)
    _mask, colour = bake.emissive_plane(m, str(tmp_path), size)
    assert colour == [1.0, 0.0, 0.0]


def test_a_page_mask_is_divided_by_2016s_double_add(tmp_path):
    """2016's lit page programs add a page's emissive into the ambient light the albedo multiplies and again in their
    composite: bloommaskscale m^2 bloomcolor (1 + albedo). DOOM Eternal writes it once, so the mask holds Eternal's
    emissive over 1 + the linear albedo in the bloom colour's brightest channel (R-G11)."""
    from PIL import Image

    size = (8, 8)
    Image.new("RGB", size, (255, 0, 0)).save(tmp_path / "e.png")
    Image.new("RGB", size, (188, 255, 0)).save(tmp_path / "a.png")         # red 188: linear 0.5
    Image.new("RGBA", size, (128, 128, 255, 255)).save(tmp_path / "n.png")
    m = {"name": "p", "rect": [0, 0, 8, 8], "albedo": "a.png", "normal": "n.png", "emissive": [["e.png", "srgb"]]}
    p = bake.material_planes(m, str(tmp_path))
    lin = bake._srgb_to_linear(np.array([188.0]))[0]
    assert abs(lin - 0.5) < 0.01
    assert p[2, 0, 0, 0] == bake.mask_bytes(1.0 / (1.0 + lin))              # the green albedo (1) is not the channel
    mask, _c = bake.emissive_plane(m, str(tmp_path), size)
    assert mask[0, 0] == 255                                                # without the page's albedo: Eternal's
    # a program material's mask stays layer 0's own (the program divides its blended emissive)
    assert bake.material_planes(dict(m, program={"x": 1}), str(tmp_path))[2, 0, 0, 0] == 255


def test_the_mask_byte_decodes_to_the_square_root_of_the_intensity():
    """Plane 2 is read through the same sRGB texture array as the albedo: the byte is the sRGB encoding of
    sqrt(intensity), so the decoded mask squared is the intensity (R-G11; it was sqrt(intensity) undecoded)."""
    for i in (0.0, 0.01, 0.1, 0.25, 0.5, 1.0):
        b = int(bake.mask_bytes(i))
        m = bake._srgb_to_linear(np.array([float(b)]))[0]
        assert abs(m * m - i) < 0.02 * max(i, 0.05), (i, b, m * m)       # one byte of quantisation


def test_a_woundglow_or_heat_image_is_never_an_emissive_mask(tmp_path):
    """Eternal lights woundglow and heat only by the instance parms woundglowamount and gunglow (default 0); 2016's
    programs add plane 2 x for good (G3: the Tyrant's wound kits glowed white). A real _e mask with a _glow name
    (an mtlkind=bloommask source in images.json) stays emissive."""
    from PIL import Image

    size = (8, 8)
    for n in ("wounds_glow.png", "gorekit_heat_mask.png", "grenade_glow.png"):
        Image.new("RGB", size, (255, 255, 255)).save(tmp_path / n)
    (tmp_path / "images.json").write_text(json.dumps({
        "wounds_glow": {"source": "models/monsters/tyrant/tyrant_wounds_glow.tga$bc7$streamed"},
        "grenade_glow": {"source": "models/x/grenade_glow.tga$bc1srgb$streamed$mtlkind=bloommask"}}), encoding="utf-8")
    with pytest.raises(ValueError, match="woundglow"):
        bake.emissive_plane({"name": "w", "emissive": [["wounds_glow.png", "linear", [1, 0.3, 0.1]]]}, str(tmp_path), size)
    with pytest.raises(ValueError, match="woundglow"):
        bake.emissive_plane({"name": "k", "emissive_mask": "gorekit_heat_mask.png"}, str(tmp_path), size)
    _m, colour = bake.emissive_plane({"name": "g", "emissive": [["grenade_glow.png", "srgb"]]}, str(tmp_path), size)
    assert colour == [1.0, 1.0, 1.0]
    for name in ("tyrant", "arachnotron"):
        lay = json.loads((REPO / "doomforge" / "demons" / name / "board.json").read_text(encoding="utf-8"))
        for m in lay["materials"]:
            for item in m.get("emissive") or []:
                path = item if isinstance(item, str) else item[0]
                assert not path.endswith(("_heat.png", "_heat_mask.png")) and (
                    not path.endswith("_glow.png") or path.startswith("grenade")), (name, m["name"], path)


def test_material_form_names_the_family_and_the_given_images():
    text = material.decl_text(
        "torso", [0.0078125, 0.0078125, 0.0, 0.0], "mods/abcdefgh/tyrant", "", "",
        emissive=True, sss=None,
        maps={"diffusemap": "mods/abcdefgh/models/t.tga", "bumpmap": "mods/abcdefgh/models/t_n.tga",
              "specularmap": "mods/abcdefgh/models/t_s.tga", "powermap": "mods/abcdefgh/models/t_g.tga",
              "bloommask": "mods/abcdefgh/models/t_e.tga"},
    )
    assert 'landpagefile\t"mods/abcdefgh/tyrant"' in text
    assert "ambientprogram\tskinvmtr\n" in text and "shadowprogram\tshadowvmtrclipspheres" in text
    assert 'diffusemap\t"mods/abcdefgh/models/t.tga"' in text
    assert 'bloommask\t"mods/abcdefgh/models/t_e.tga"' in text
    assert 'sssmap\t"_black"' in text
    assert "virtualmapping\t{ 0.0078125000, 0.0078125000, 0.0000000000, 0.0000000000 }" in text
    assert "pagetablemap" not in text and "physicalpagesmaparray0" not in text
    wounds = material.decl_text("wounds", [0.1, 0.1, 0.0, 0.0], "mods/abcdefgh/tyrant", "mods/abcdefgh/m", "tyrant",
                                wounds=True)
    assert "ambientprogram\tskinvmtrwounds" in wounds and "zprepassprogram\tprezdrawwound" in wounds
    assert "shadowprogram\tshadowvmtrclipspheres" in wounds
    assert 'diffusemap\t"mods/abcdefgh/m/tyrant_wounds.tga"' in wounds
    gib = material.decl_text("g", [0.1, 0.1, 0.0, 0.0], "mods/abcdefgh/tyrant", "m", "t", kind="gib",
                             bloodblend="mods/abcdefgh/b.tga", bloodcolor=(0.86, 0.05, 0.05),
                             keys={"usesphereblood": "1.000000", "usewoundclip": "0.000000"})
    assert "ambientprogram\tskinvmtrwounds" in gib and "shadowprogram" not in gib
    assert "woundbloodblend\tmods/abcdefgh/b.tga" in gib and "usewoundclip\t0.000000" in gib
    assert "usesphereblood" not in gib            # the program ignores the blend image while it is set
    assert "bloodcolor\t{ 0.860000, 0.050000, 0.050000, 0.000000 }" in gib
    rocket = material.decl_text("r", [0.1, 0.1, 0.0, 0.0], "mods/abcdefgh/tyrant", "m", "t", kind="projectile")
    assert "ambientprogram\tskinvmtr\n" in rocket and "outsidenonvmtr" not in rocket
    body = material.decl_text("b", [0.1, 0.1, 0.0, 0.0], "mods/abcdefgh/tyrant", "m", "t", emissive=True,
                              bloomcolor=[1.0, 0.3, 0.1], bloodblend="x.tga")
    # the board's colour is linear and bloomcolor an srgba parm the decl parser linearises: the decl carries sRGB
    assert "bloomcolor\t{ 1.000000, 0.583831, 0.349190, 1.000000 }" in body
    assert "woundbloodblend" not in body          # skinvmtr reads no blend image
    # a program key among the keys replaces the kind's program, written once with the others
    cut = material.decl_text("b", [0.1, 0.1, 0.0, 0.0], "mods/abcdefgh/tyrant", "m", "t",
                             keys={"zprepassprogram": "prezdrawwound", "usewoundclip": "0.000000"}).split("\n")
    assert cut.count("zprepassprogram\tprezdrawwound") == 1 and "usewoundclip\t0.000000" in cut
    assert cut.index("shadowprogram\tshadowvmtrclipspheres") < cut.index("zprepassprogram\tprezdrawwound") < \
        cut.index('sssmap\t"_black"')
    for preset in (material.SKIN, material.WOUNDS):
        vals = [float(x) for x in preset["ssscattering"].strip("{} ").split(",")]
        assert len(vals) == 4 and vals[3] >= 1.5, f"ssscattering.w={vals[3]} causes a hard Thales-sphere cutoff"
        assert float(preset["sssmaskscale"]) <= 2.0


def test_page_checks_reject_inconsistent_headers():
    good = b"\x1e\x1e\x1e\x04" + struct.pack(">5H", 2, 2, 2, 0, 0) + bytes([0x60, 0]) + b"aabbcc"
    assert page.check(good) == []
    assert page.check(good + b"x")
    lightmap = good[:14] + bytes([0xE0]) + good[15:]
    assert any("lightmap" in p for p in page.check(lightmap))


@pytest.mark.mounted
@pytest.mark.skipif(not HDP_DLL.is_file(), reason="tools/vt/hdp/hdp.dll is not built")
def test_a_small_bake_validates(tmp_path):
    from PIL import Image

    rng = np.random.default_rng(7)
    for kind, mode in (("albedo", "RGB"), ("normal", "RGBA"), ("specular", "RGB"), ("smoothness", "L")):
        size = 128
        if mode == "L":
            arr = rng.integers(0, 255, (size, size), np.uint8)
        else:
            arr = rng.integers(0, 255, (size, size, len(mode)), np.uint8)
        arr = (np.asarray(Image.fromarray(arr).resize((16, 16)).resize((size, size), Image.BILINEAR)))
        Image.fromarray(arr, mode).save(tmp_path / f"p_{kind}.png")
    layout = {"family": "mods/abcdefgh/fam", "square": 1, "quality": 30,
              "materials": [{"name": "p", "rect": [0, 0, 120, 120], "albedo": "p_albedo.png",
                             "normal": "p_normal.png", "specular": "p_specular.png",
                             "smoothness": "p_smoothness.png"}]}
    lay_path = tmp_path / "layout.json"
    lay_path.write_text(json.dumps(layout), encoding="utf-8")
    out = tmp_path / "out"
    manifest = bake.bake(str(lay_path), str(out), jobs=2, log=lambda *a: None)
    assert manifest["member"] == "virtualtextures/mods/abcdefgh/fam_sq1.mega2"
    assert manifest["pages"] == 12            # one cell per level
    decls = tmp_path / "decls" / "generated" / "decls" / "material" / "mods" / "abcdefgh"
    decls.mkdir(parents=True)
    (decls / "p.decl").write_text(
        material.decl_text("p", manifest["materials"][0]["virtualmapping"], "mods/abcdefgh/fam", "mods/abcdefgh", "m"),
        encoding="utf-8")
    doom = os.environ.get("DOOM_INSTALL")
    if not doom:
        try:
            from mounts.sdk.local_paths import resolve_local_path

            doom = resolve_local_path("DOOM_INSTALL")
        except Exception:
            doom = None
    renderers = ("vulkan",) if doom and Path(doom, "DOOMx64vk.exe").is_file() and \
        (REPO / "tools" / "vt" / "oracle" / "oracle.exe").is_file() else ()
    report = validate.validate(str(out / manifest["member"]), str(lay_path), str(tmp_path), str(tmp_path / "decls"),
                               renderers, 25.0, log=lambda *a: None)
    assert report["ok"], report["errors"]
    assert report["decls"] == 1


@pytest.mark.skipif(not HDP_DLL.is_file(), reason="hdp.dll is not built")
def test_pyramid_stitches_decoded_interiors_and_or_coverage(tmp_path):
    from mounts.sdk.doom2016.vt import mega2, page

    # The middle four cells need all twelve neighbours to supply their borders.
    rng = np.random.default_rng(341)
    cells, pages = {}, []
    src = np.empty((3, 600, 600, 4), np.uint8)
    for y in range(1, 5):
        for x in reversed(range(1, 5)):
            rgba = rng.integers(0, 256, (3, 128, 128, 4), dtype=np.uint8)
            stored = page.with_cover(page.planes_to_page(rgba), rgba[2, :, :, 2] < 35)
            cells[0, x, y] = len(pages)
            pages.append(stored)
            src[:, y*120:y*120+120, x*120:x*120+120] = page.decode(stored)[:3, 4:124, 4:124]
    cells[1, 1, 1] = len(pages)
    box = src[:, 232:488, 232:488]
    path = tmp_path / "board.mega2"
    mega2.bake_member_stream(path, 1, cells, pages)
    import hashlib
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert (tmp_path / ".build" / "pyramid" / f"{digest}.cache").stat().st_size > 84
    m = mega2.Member(path)
    try:
        assert all(m.page_bytes(i) == stored for i, stored in enumerate(pages))
        total = box.reshape(3, 128, 2, 128, 2, 4).sum(axis=(2, 4))
        expected = ((total + 2) >> 2).astype(np.uint8)
        expected[2, :, :, 2] = (total[2, :, :, 2] > 0) * 255
        ref = page.with_cover(page.planes_to_page(expected), expected[2, :, :, 2])
        assert m.page(1, 1, 1) == ref
    finally:
        m.data.close()


@pytest.mark.skipif(not HDP_DLL.is_file(), reason="hdp.dll is not built")
def test_pyramid_extends_isolated_polished_slot(tmp_path):
    from mounts.sdk.doom2016.vt import board, mega2, page

    # A tiny material whose edge fills the rest of its single L0 slot.
    rgba = np.empty((3, 8, 8, 4), np.uint8)
    rgba[:] = np.array([[159, 183, 252, 128], [57, 63, 89, 128], [0, 255, 255, 243]])[:, None, None]
    stored = page.planes_to_page(np.pad(rgba, ((0, 0), (4, 116), (4, 116), (0, 0)), mode="edge"))
    cells = {(l, *board.global_cell(16, l, 0, 0)): l for l in range(12)}
    path = tmp_path / "slot.mega2"
    mega2.bake_member_stream(path, 16, cells, [stored])
    m = mega2.Member(path)
    try:
        assert m.page_bytes(0) == stored
        for i in range(12):
            p = page.decode(m.page_bytes(i))[:3]
            # The overlap transform itself attenuates even constant input
            # at the outer four texels. Check the actual sampling interior.
            inside = p[:, 4:124, 4:124]
            assert np.all(inside[:2, :, :, 3] == 128)
            assert np.all(inside[2, :, :, 2] == 255)
            assert np.max(np.abs(inside.astype(int) - rgba[:, :1, :1])) <= 12
    finally:
        m.data.close()
