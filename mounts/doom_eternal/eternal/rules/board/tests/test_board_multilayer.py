"""doomforge/eternal/rules/board/multilayer.py: DOOM Eternal's multilayer character materials baked into the board (R-G8).

Everything here is synthetic: decls served by a reader, images put straight into the decoded-image cache, so the
rule is checked without the DOOM Eternal install. The bake test also needs tools/vt/hdp/hdp.dll."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np
import pytest

from mounts.doom_eternal.eternal.rules.board import bake
from mounts.sdk.doom2016.vt import mega2
from mounts.doom_eternal.eternal.rules.board import multilayer as ML


def test_bc1_zero_alpha_preserves_colour_and_raw_rgba_keeps_alpha():
    from mounts.doom_eternal.eternal.read.images import decode_mip

    red = bytes.fromhex("00 f8 00 00 00 00 00 00")
    assert decode_mip("mask", 54, 4, 4, red).getpixel((0, 0)) == (255, 0, 0, 0)
    assert decode_mip("raw", 3, 1, 1, bytes(range(4))).getpixel((0, 0)) == (0, 1, 2, 3)


REPO = Path(__file__).resolve().parents[6]
HDP_DLL = Path(__import__("mounts.sdk.doom2016.vt.hdp", fromlist=["_native"])._native("hdp.dll"))

TEMPLATE_CHARACTER = """{
    edit = {
        RenderLayers = { item[0] = { parms = {
            heightmap = { filePath = "sys/grey_md.tga"; }
            normal = { filePath = "sys/flat_normal.tga"; }
            albedo = { filePath = "sys/grey.tga"; }
        } } }
        Parms = {
            surfaceemissivescale = 1;
            surfaceemissivecolor = { x = 1; y = 1; z = 1; w = 1; };
            layerstilingfactor = { x = 1; y = 1; z = 1; w = 1; }
            blendheightmapscale = 1;
            multiblendlayerscale = { x = 1; y = 1; z = 1; w = 1; }
            multiblendheightmapscale = { x = 1; y = 1; z = 1; w = 1; }
            multiblendsoftness = { x = 0.25; y = 0.25; z = 0.25; w = 0.25; }
            multiblendalbedoscale = { x = 1; y = 1; z = 1; w = 1; }
            multiblendnormalscale = { x = 1; y = 1; z = 1; w = 1; }
            multiblendspecularscale = { x = 1; y = 1; z = 1; w = 1; }
            multiblendsmoothnessscale = { x = 1; y = 1; z = 1; w = 1; }
            multiblendemissivescale = { x = 1; y = 1; z = 1; w = 1; }
        }
        Flags = "MATERIAL_CASTS_SHADOWS";
    }
}"""
BOSS = """{ inherit = "template/character"; edit = { Flags = "MATERIAL_CASTS_SHADOWS MATERIAL_IS_MULTILAYER"; } }"""
PBR = """{ edit = { RenderLayers = { item[0] = { parms = { heightmap = { filePath = "sys/grey_md.tga"; } } } }
        Parms = { surfaceemissivescale = 1; } } }"""
WOUNDS = """{
    inherit = "template/boss_character";
    edit = {
        RenderLayers = { item[0] = { parms = {
            albedo = { filePath = "m/wounds.tga"; }
            normal = { filePath = "m/wounds_n.tga"; }
        } } }
        Parms = {
            layerstilingfactor = { x = 4; }
            layerblendmask = { filePath = "m/wounds_mask.tga"; }
            multiblendalbedoscale = { x = 0.5; z = 0; };
        }
        BaseBlendLayer = "art/blood";
    }
}"""
BLOOD = """{ inherit = "template/pbr"; edit = { RenderLayers = { item[0] = { parms = {
    albedo = { filePath = "art/blood.tga"; } heightmap = { filePath = "art/blood_h.tga"; } } } } } }"""
PLAIN = """{ inherit = "template/character"; edit = { } }"""
# an isember piece (the Tyrant's tyrant_gun_destructable form): a wound cap, the burnt tile in its sRGB cook
EMBER = """{ inherit = "template/character"; edit = {
    RenderLayers = { item[0] = { parms = { albedo = { filePath = "m/gun.tga"; } normal = { filePath = "m/gun_n.tga"; } } } }
    Parms = {
        burnttile = { filePath = "fx/burnt2.tga"; options = { format = "FMT_BC3_SRGB"; } }
        isember = 1;
        woundcap = { x = 1; }
        woundcapblood = { filePath = "m/gun_blood.tga"; }
        tiling = { x = 2; y = 2; z = 3; w = 3; }
    } } }"""
RENDERPARMS = {"albedoscale": "{ Scalar 1 }", "albedobias": "{ Scalar 0 }", "specularscale": "{ Scalar 1 }",
               "specularbias": "{ Scalar 0 }", "surfacetilingx": "{ Scalar 1 surface edit }",
               "surfacetilingy": "{ Scalar 1 surface edit }", "surfacescrollx": "{ Scalar 0 surface edit }",
               "surfacescrolly": "{ Scalar 0 surface edit }", "surfaceemissivescale": "{ Scalar 1 surface edit }",
               "blendheightmapscale": "{ Scalar 1.0 surface edit }", "isember": "{ Bool false surface edit }",
               "woundcap": "{ Scalar 0 surface edit }", "tiling": "{ Vec { 1, 1, 0, 0 } surface edit }",
               "emissivenoisetiling": "{ Vec { 1.0, 4.0, 0.7, 0.4 } surface edit }",
               "magnificationclouds": "{ Tex2D uncompressed fx/noise view }"}
DECLS = {"material2/template/character.decl": TEMPLATE_CHARACTER, "material2/template/boss_character.decl": BOSS,
         "material2/template/pbr.decl": PBR, "material2/m/wounds.decl": WOUNDS, "material2/art/blood.decl": BLOOD,
         "material2/m/plain.decl": PLAIN, "material2/m/piece.decl": PLAIN, "material2/m/gunpiece.decl": EMBER}
DECLS.update({"renderparm/%s.decl" % k: v for k, v in RENDERPARMS.items()})


def read(path):
    if path not in DECLS:
        raise KeyError(path)
    return DECLS[path]


def put(cache, name, top):
    """Put a decoded image (float (h, w, 4), linear) into the Images cache as doomforge.eternal.rules.board.multilayer writes it."""
    key = hashlib.sha1(name.encode("utf-8")).hexdigest()[:20]
    mips = [np.asarray(top, np.float16)]
    while min(mips[-1].shape[:2]) > 4:
        a = mips[-1].astype(np.float32)
        mips.append(((a[0::2, 0::2] + a[1::2, 0::2] + a[0::2, 1::2] + a[1::2, 1::2]) / 4).astype(np.float16))
    for i, a in enumerate(mips):
        np.save(os.path.join(cache, "%s_%d.npy" % (key, i)), a)
    t = mips[0].reshape(-1, 4).astype(np.float32)
    const = [float(x) for x in t.min(0)] if np.all(t.min(0) == t.max(0)) else None
    json.dump({"name": name, "format": 23, "width": top.shape[1], "height": top.shape[0], "levels": len(mips),
               "const": const}, open(os.path.join(cache, key + ".json"), "w"))


NAMES = {
    "sys/grey_md.tga": ("heightmap", np.full((16, 16, 4), 0.5)),
    "sys/flat_normal.tga": ("normal", np.full((16, 16, 4), 0.5)),
    "sys/grey.tga": ("albedo", np.full((16, 16, 4), 0.5)),
    "m/wounds.tga": ("albedo", None),
    "m/wounds_n.tga": ("normal", None),
    "m/wounds_mask.tga": ("blendmask", None),
    "art/blood.tga": ("albedo", None),
    "art/blood_h.tga": ("heightmap", None),
    "m/gun.tga": ("albedo", None),
    "m/gun_n.tga": ("normal", None),
}
# Parms images: resource name -> base (their cooks carry a format tag, no mtlkind)
PARM_IMAGES = {"m/gun_blood.tga$bc3$streamed": "m/gun_blood.tga", "fx/burnt2.tga$bc3$streamed": "fx/burnt2.tga",
               "fx/burnt2.tga$bc3srgb$streamed": "fx/burnt2.tga", "fx/noise$rgba8": "fx/noise"}


@pytest.fixture
def world(tmp_path):
    cache = tmp_path / "mips"
    cache.mkdir()
    rng = np.random.default_rng(3)
    imgs = dict((k, v[1]) for k, v in NAMES.items())
    imgs["m/wounds.tga"] = np.dstack([rng.random((64, 64, 3)), np.ones((64, 64))])
    n = np.full((64, 64, 4), 0.5)
    n[..., :2] = 0.5 + 0.2 * (rng.random((64, 64, 2)) - 0.5)
    imgs["m/wounds_n.tga"] = n
    mask = np.zeros((64, 64, 4))
    mask[:, 32:, 0] = 1.0                       # the right half selects the blood layer
    mask[:, 28:32, 0] = np.linspace(0.2, 0.8, 4)[None, :]
    imgs["m/wounds_mask.tga"] = mask
    imgs["art/blood.tga"] = np.dstack([np.full((32, 32), 0.6), np.full((32, 32), 0.05), np.full((32, 32), 0.05),
                                       np.ones((32, 32))])
    h = np.full((32, 32, 4), 0.5)
    h[::2, :, 0] = 0.9
    imgs["art/blood_h.tga"] = h
    imgs["m/gun.tga"] = np.dstack([rng.random((64, 64, 3)), np.ones((64, 64))])
    gn = np.full((64, 64, 4), 0.5)
    gn[..., :2] = 0.5 + 0.3 * (rng.random((64, 64, 2)) - 0.5)
    imgs["m/gun_n.tga"] = gn
    im = ML.Images(eternal="none", resources="none", cache=str(cache))
    im._entries = {}
    im._by_base = {}
    for name, (kind, _a) in NAMES.items():
        res = "%s$streamed$mtlkind=%s" % (name, kind)
        im._entries[res] = {}
        im._by_base.setdefault(name, []).append(res)
        put(str(cache), res, imgs[name])
    cap = np.ones((32, 32, 4))
    cap[:, :16, 1] = np.linspace(0.0, 1.0, 16)[None, :]       # the left half burnt (blood level g from 0 up)
    imgs["cap"] = cap
    burnt = np.dstack([rng.random((32, 32, 2)), rng.random((32, 32)), 0.5 * rng.random((32, 32))])
    imgs["burnt_srgb"] = burnt
    imgs["noise"] = np.dstack([0.2 + 0.6 * rng.random((16, 16, 1))] * 4)
    for res, base in PARM_IMAGES.items():
        im._entries[res] = {}
        im._by_base.setdefault(base, []).append(res)
    put(str(cache), "m/gun_blood.tga$bc3$streamed", cap)
    put(str(cache), "fx/burnt2.tga$bc3$streamed", np.zeros((32, 32, 4)))      # the linear cook: must not be bound
    put(str(cache), "fx/burnt2.tga$bc3srgb$streamed", burnt)
    put(str(cache), "fx/noise$rgba8", imgs["noise"])
    return ML.Decls(read), im, imgs


def test_decls_merge_through_inheritance_component_by_component(world):
    decls, _im, _imgs = world
    m = ML.Material(decls, "m/wounds")
    assert m.multilayer
    assert not ML.Material(decls, "m/plain").multilayer
    assert list(m.vec("layerstilingfactor")) == [4, 1, 1, 1]
    assert list(m.vec("multiblendalbedoscale")) == [0.5, 1, 0, 1]   # x, z edited; y, w from the template
    assert m.scalar("albedoscale") == 1 and m.scalar("albedobias") == 0
    assert m.images()["albedo"] == "m/wounds.tga" and m.images()["heightmap"] == "sys/grey_md.tga"
    assert m.blend_layers() == ["art/blood", None, None, None]
    assert ML.parse("{ a = { x = 1; }; b = 2; }") == {"a": {"x": "1"}, "b": "2"}


def test_the_formula_matches_a_hand_evaluation(world):
    decls, im, imgs = world
    b = ML.Blend.resolve(decls, "m/wounds", im)
    # a texel deep in the blood half, the blood tile's height high (row 0) at uv * 4
    u, v = np.array([(48 + 0.5) / 64]), np.array([(0 + 0.5) / 64 / 4 * 1.0])
    e = b.evaluate_uv(u, v, (64.0, 64.0))
    m = 1.0
    hb = (0.5 - ML.H_MID) * 1.0
    H = ML.sample(im.mips("art/blood_h.tga$streamed$mtlkind=heightmap"), u * 4 % 1, v * 4 % 1,
                  math.log2(32 * 4 / 64))[0, 0]
    hi = (H - ML.H_MID) * 1.0
    t0 = min(max(((hi + m) - (hb + 1 - m)) / 0.25, -1), 1) / 2 + 0.5
    f = min(max((abs(0.5 - m) - 0.4) / 0.1, 0), 1)
    t = t0 + (m - t0) * f if (m > 0.9 and t0 < m) else t0
    a0 = ML.sample(im.mips("m/wounds.tga$streamed$mtlkind=albedo"), u, v, 0.0)[0, :3]
    want = a0 + (np.array([0.6, 0.05, 0.05]) - a0) * t * 0.5
    assert np.allclose(e["albedo"][0], want, atol=2e-3)


def test_no_mask_leaves_layer_zero_and_the_normal_is_reoriented_only_by_the_flat_decode(world):
    decls, im, _imgs = world
    b = ML.Blend.resolve(decls, "m/wounds", im)
    us = (np.arange(0, 24) + 0.5) / 64          # the left part: mask 0
    vs = (np.arange(0, 8) + 0.5) / 64
    e = b.evaluate_grid(us, vs, (64.0, 64.0))
    old = ML.Blend(dict(b.spec, mask=None), im).evaluate_grid(us, vs, (64.0, 64.0))
    assert np.allclose(e["albedo"], old["albedo"]) and np.allclose(e["normal"], old["normal"])
    base = ML.decode_normal(ML.sample_grid(im.mips("m/wounds_n.tga$streamed$mtlkind=normal"), us, vs, 0.0)[..., :2])
    base = base / np.linalg.norm(base, axis=-1, keepdims=True)
    assert np.abs(e["normal"] - base).max() < 0.01        # the flat (0.5, 0.5) decodes 0.4 % off flat


def test_grid_and_scattered_evaluations_agree(world):
    decls, im, _imgs = world
    b = ML.Blend.resolve(decls, "m/wounds", im)
    us = (np.arange(20, 40) + 0.5) / 128
    vs = (np.arange(0, 10) + 0.5) / 128
    g = b.evaluate_grid(us, vs, (128.0, 128.0))
    U, V = np.meshgrid(us, vs)
    s = b.evaluate_uv(U, V, (128.0, 128.0))
    for k in ("albedo", "specular", "smoothness", "normal", "emissive"):
        assert np.abs(g[k] - s[k]).max() < 1e-5


def test_the_ask_is_every_read_texture_at_its_own_level_zero(world):
    decls, im, _imgs = world
    b = ML.Blend.resolve(decls, "m/wounds", im)
    rows = dict((r[0].split(" (")[0], r[1]) for r in b.asks())
    assert rows["layer1 heightmap"] == 32 * 4 and rows["layer0 albedo"] == 64 and rows["mask"] == 64
    assert "layer1 albedo" not in rows and "layer0 heightmap" not in rows    # a constant image asks nothing
    assert b.ask() == (128, 128)


def test_the_layout_plan_gives_a_multilayer_material_the_program_at_its_own_size(world):
    decls, im, _imgs = world
    lay = {"family": "mods/abcdefgh/fam", "square": 1, "materials": [
        {"name": "plain", "material": "m/plain", "rect": [0, 0, 120, 120]},
        {"name": "wounds", "material": "m/wounds", "rect": [120, 0, 64, 64]}]}
    out, rows = ML.plan_layout(lay, decls, im, log=lambda *a: None)
    w = next(m for m in out["materials"] if m["name"] == "wounds")
    assert w["rect"] == [120, 0, 64, 64] and "blend" not in w          # layer 0's pages at the layout's size
    assert w["program"]["spec"]["material"] == "m/wounds" and w["program"]["emissive_scale"] == 1.0
    assert rows[0]["program"] and rows[0]["size"] == [64, 64]
    big = {"family": "mods/abcdefgh/fam", "square": 1, "materials": [
        {"name": "a", "rect": [0, 0, 61440, 61440], "blend": {"x": 1}}, {"name": "b", "rect": [0, 0, 240, 240], "blend": {"x": 1}}]}
    ML.pack(big)
    assert [m["square"] for m in big["materials"]] == [1, 2]


def test_the_program_parameters_are_the_blend_spec_on_the_program_s_keys(world):
    decls, im, _imgs = world
    spec = ML.surface_spec(decls, "m/wounds", im)
    vec, tex = ML.program_parms(spec, im, 1.0)
    assert set(vec) == set(ML.PROGRAM_PARMS) and set(tex) == set(ML.PROGRAM_TEXTURES)
    assert vec["multiblendlayerscale"] == [1.0, 0.0, 0.0, 0.0]            # layers 2 to 4 are absent: not blended
    assert vec["layerstilingfactor"] == [4.0, 1.0, 1.0, 1.0]
    assert vec["multiblendalbedoscale"] == [0.5, 1.0, 0.0, 1.0]
    assert vec["multilayerember"] == [0.0, 0.0, 0.0, 0.0]
    assert tex["layerblendmask"] == "m/wounds_mask.tga$streamed$mtlkind=blendmask"
    assert tex["blendlayer1albedomap"][0] == "const"                        # the blood tile is one colour
    assert tex["blendlayer1heightmap"] == "art/blood_h.tga$streamed$mtlkind=heightmap"
    assert tex["blendlayer2albedomap"][0] == "const" and tex["multilayerextramap0"][0] == "const"
    assert tex["blendlayer0heightmap"] == ("const", [0.5, 0.5, 0.5, 0.5])    # sys/grey_md is one colour
    with pytest.raises(ML.ProgramRefused):
        ML.program_parms(spec, im, 2.0)       # layer 0's pages are on its own emissive scale


def test_an_ember_material_s_program_parameters_name_its_images(world):
    decls, im, _imgs = world
    spec = ML.surface_spec(decls, "m/gunpiece", im)
    vec, tex = ML.program_parms(spec, im, 3.0)
    assert vec["multilayerember"] == [1.0, 0.0, 1.0, 2.0]                  # the burnt tile and the cap's blood
    assert tex["multilayerextramap0"] == "fx/burnt2.tga$bc3srgb$streamed"
    assert tex["multilayerextramap1"] == "m/gun_blood.tga$bc3$streamed"
    assert vec["multilayerembertiling"][:2] == [2.0, 2.0] and vec["multilayerembernoise"] == [1.0, 4.0, 0.7, 0.4]
    assert np.allclose(vec["multilayeremberhot"][:3], np.asarray(ML.EMBER_COLOUR) / 3.0)


def test_a_piece_on_a_blended_owner_s_pages_gets_its_own_unless_it_is_the_same_blend(world):
    decls, im, _imgs = world
    lay = {"family": "mods/abcdefgh/fam", "square": 1, "materials": [
        {"name": "wounds", "material": "m/wounds", "rect": [0, 0, 64, 64], "albedo": "w.png", "normal": "wn.png"},
        {"name": "piece", "material": "m/piece", "kind": "gib", "pages_of": "wounds", "blood": "b.png"},
        {"name": "copy", "material": "m/wounds", "kind": "gib", "pages_of": "wounds"}]}
    out, rows = ML.plan_layout(lay, decls, im, log=lambda *a: None)
    piece = next(m for m in out["materials"] if m["name"] == "piece")
    copy = next(m for m in out["materials"] if m["name"] == "copy")
    assert "pages_of" not in piece and piece["albedo"] == "w.png" and piece["rect"][2:] == [64, 64]
    assert piece["blood"] == "b.png" and "square" in piece
    assert copy["pages_of"] == "wounds"                  # the same Eternal blend: the same pages
    bake.check_layout(out)


# ------------------------------------------------------------------ the ember (R-G9): characteropaque's isember branch
def _brute_flicker(im, spec, u, v, dens, steps=4000):
    """The flicker's time mean by direct integration over T = 10 s (7 periods of n1's scroll, 4 of n2's)."""
    ex, ey, ez, ew = spec["noise_tiling"]
    mips = im.mips(spec["noise"])
    h, w = mips[0].shape[:2]
    l1 = math.log2(max(w * ex / dens, h * ex / dens, 1e-12))
    l2 = math.log2(max(w * ey / dens, h * ey / dens, 1e-12))
    t = (np.arange(steps) + 0.5) * 10.0 / steps
    n1 = ML.sample(mips, np.full(steps, u * ex) % 1.0, (v * ex + t * ez) % 1.0, l1)[:, 0]
    n2 = ML.sample(mips, np.full(steps, u * ey) % 1.0, (v * ey - t * ew) % 1.0, l2)[:, 0]
    return float(np.mean(np.clip(n1.astype(np.float64) ** 2 * n2 ** 2 + 0.12, 0.0, 1.0)))


def test_a_parms_image_resolves_to_the_cook_of_its_decl_format(world):
    decls, im, _imgs = world
    spec = ML.surface_spec(decls, "m/gunpiece", im)
    assert spec["ember"]["burnt"] == "fx/burnt2.tga$bc3srgb$streamed"      # FMT_BC3_SRGB, not the linear cook
    assert spec["ember"]["capblood"] == "m/gun_blood.tga$bc3$streamed"
    assert spec["ember"]["noise"] == "fx/noise$rgba8" and spec["ember"]["noise_tiling"] == pytest.approx([1, 4, 0.7, 0.4])
    assert spec["ember"]["tiling"] == [2.0, 2.0] and spec["ember"]["woundcap"] == 1.0
    assert "ember" not in ML.surface_spec(decls, "m/wounds", im)               # a multilayer without ember: unchanged
    assert ML.surface_spec(decls, "m/wounds", im) == ML.blend_spec(decls, "m/wounds", im)


def test_the_flicker_mean_is_the_time_average_of_the_scrolled_noise(world):
    decls, im, _imgs = world
    e = ML.surface_spec(decls, "m/gunpiece", im)["ember"]
    rng = np.random.default_rng(11)
    u, v = rng.random(12), rng.random(12)
    got = ML.flicker_mean(im, e, u, v, (64.0, 64.0), False)
    for i in range(len(u)):
        assert abs(float(got[i]) - _brute_flicker(im, e, float(u[i]), float(v[i]), 64.0)) < 3e-4
    us, vs = (np.arange(5) + 0.5) / 5, (np.arange(3) + 0.5) / 3
    g = ML.flicker_mean(im, e, us, vs, (64.0, 64.0), True)
    U, V = np.meshgrid(us, vs)
    assert np.abs(g - ML.flicker_mean(im, e, U, V, (64.0, 64.0), False)).max() < 1e-6


def test_the_ember_branch_matches_a_hand_evaluation(world):
    decls, im, _imgs = world
    b = ML.Blend(ML.surface_spec(decls, "m/gunpiece", im), im)
    E = b.ember
    u, v = np.array([(5 + 0.5) / 32]), np.array([(9 + 0.5) / 32])        # in the burnt half: g about 0.33
    e = b.evaluate_uv(u, v, (64.0, 64.0))
    alb0 = ML.sample(im.mips("m/gun.tga$streamed$mtlkind=albedo"), u, v, 0.0)[0, :3]
    nb = ML.sample(im.mips("m/gun_n.tga$streamed$mtlkind=normal"), u, v, 0.0)[0, :2]
    g = float(ML.sample(im.mips(E["capblood"]), u, v, math.log2(32 / 64))[0, 1])
    B = ML.sample(im.mips(E["burnt"]), u * 2 % 1, v * 2 % 1, math.log2(32 * 2 / 64))[0]
    assert 0.05 < g < 0.95
    n0 = ML.decode_normal(nb[None])[0]
    d = ML.decode_normal(np.array([[0.5, 0.5]]))[0]
    t = n0 + np.array([0, 0, 1.0])
    uu = d * np.array([-1, -1, 1.0])
    r = t * np.dot(t, uu) - uu * t[2]
    N = (r / np.linalg.norm(r) + 1) * 0.5
    w = min(max(1 - g * g, 0), 1)
    m = min(max(w ** 3 * B[2] * (2 - w) - (1 - w ** 3) + min(max(8 * w * w - 7, 0), 1), 0), 1)
    m = min(16 * m, 1)
    spec = 0.0 + (0.02 - 0.0) * m * m
    smooth = 1.0 + (0.75 - 1.0) * m * m
    ig = 1 - g
    nxy = N[:2] + (B[:2] - N[:2]) * ig
    char = np.array([0.01, 0.01, 0.01]) + (np.array([0.12, 0.11, 0.10]) - 0.01) * B[2]
    alb = alb0 + (char - alb0) * ig
    smooth = smooth + ((0.1 + 0.6 * B[2]) - smooth) * ig
    spec = spec + (0.048 - spec) * ig
    c = np.array([1.0, 0.07, 0.0])
    e1 = B[2] ** 2 * c * (1 - g)                       # the layer's own emissive is 0 here
    s = (B[3] + (B[2] - B[3]) * ig) * ig
    k = (s + (e1 - s) * g) * c * 25 * nxy[0] * nxy[1]
    fl = _brute_flicker(im, E, float(u[0]), float(v[0]), 64.0)
    assert np.allclose(e["albedo"][0], alb, atol=1e-5)
    assert np.allclose(e["specular"][0], spec, atol=1e-5) and abs(float(e["smoothness"][0]) - smooth) < 1e-5
    assert np.allclose(e["normal"][0][:2], nxy * 2 - 1, atol=1e-5)
    assert np.allclose(e["emissive"][0], e1 + k * fl, atol=3e-4 * 25)
    assert e["emissive"][0][0] > 0.0


def test_an_ember_piece_on_another_material_s_pages_gets_its_own_evaluated_pages(world):
    decls, im, _imgs = world
    lay = {"family": "mods/abcdefgh/fam", "square": 1, "materials": [
        {"name": "gun", "material": "m/plain", "rect": [0, 0, 120, 120], "albedo": "g.png", "normal": "gn.png"},
        {"name": "gun_gib", "material": "m/gunpiece", "kind": "gib", "pages_of": "gun", "blood": "b.png"}]}
    out, rows = ML.plan_layout(lay, decls, im, log=lambda *a: None)
    gib = next(m for m in out["materials"] if m["name"] == "gun_gib")
    assert "pages_of" not in gib and gib["blend"]["ember"] and gib["square"] == 1
    assert gib["rect"][2:] == [64, 64]                                         # layer 0 at 64, burnt 32 x 2
    row = next(r for r in rows if r["name"] == "gun_gib")
    assert row["ember"] and not row["multilayer"] and row["own_pages"]
    b = ML.Blend(gib["blend"], im)
    mx = float(b.evaluate(64, 64)["emissive"].max())
    assert mx <= gib["blend"]["bake_emissive_scale"] < mx + 2e-3            # nothing clips, rounded up
    bake.check_layout(out)


@pytest.mark.skipif(not HDP_DLL.is_file(), reason="tools/vt/hdp/hdp.dll is not built")
def test_an_ember_bake_lights_its_pages_at_its_own_scale(world, tmp_path):
    from PIL import Image
    decls, im, _imgs = world
    rng = np.random.default_rng(6)
    for kind in ("albedo", "normal"):
        Image.fromarray((rng.random((120, 120, 3)) * 255).astype(np.uint8)).save(tmp_path / ("g_%s.png" % kind))
    lay = {"family": "mods/abcdefgh/fam", "square": 1, "quality": 30, "materials": [
        {"name": "gun", "material": "m/plain", "rect": [0, 0, 120, 120], "albedo": "g_albedo.png",
         "normal": "g_normal.png"},
        {"name": "gun_gib", "material": "m/gunpiece", "kind": "gib", "pages_of": "gun"}]}
    out = tmp_path / "out"
    manifest, kept, comp = bake.bake(lay, str(out), jobs=2, log=lambda *a: None, images=str(tmp_path),
                                     multilayer=True, ml_images=im, ml_decls=decls, keep_planes=True,
                                     work=str(tmp_path / "comp"))
    planned = json.load(open(out / "layout.json"))
    w = next(m for m in planned["materials"] if m["name"] == "gun_gib")
    row = next(r for r in manifest["materials"] if r["name"] == "gun_gib")
    assert row["ember"] and not row["multilayer"] and row["bloomscale"] == w["blend"]["bake_emissive_scale"]
    assert row["ember_cap"]
    assert row["emissive"] and row["bloomcolor"][0] == 1.0 and row["bloomcolor"][2] == 0.0
    x0, y0 = w["rect"][0], w["rect"][1]
    got = np.asarray(kept[1][0][:, y0:y0 + 64, x0:x0 + 64])
    # the mask is divided by 2016's double add, 1 + the albedo in the bloom colour's brightest channel (red)
    assert w["blend"]["emissive_channel"] == 0
    e = ML.Blend(w["blend"], im).evaluate(64, 64)
    want = ML.to_planes(e, row["bloomscale"], False, double_add=0)
    assert np.array_equal(got, want)
    plain = ML.to_planes(e, row["bloomscale"], False)
    lit = plain[2, ..., 0] > 0
    assert lit.any() and (got[2, ..., 0][lit] <= plain[2, ..., 0][lit]).all()
    del kept


@pytest.mark.skipif(not HDP_DLL.is_file(), reason="tools/vt/hdp/hdp.dll is not built")
def test_a_program_material_bakes_layer_zero_with_its_specular_in_colour(world, tmp_path):
    from PIL import Image
    decls, im, _imgs = world
    rng = np.random.default_rng(5)
    arrs = {}
    for kind in ("albedo", "normal", "specular", "smoothness"):
        arrs[kind] = (rng.random((120, 120, 3)) * 255).astype(np.uint8)
        Image.fromarray(arrs[kind]).save(tmp_path / ("w_%s.png" % kind))
    lay = {"family": "mods/abcdefgh/fam", "square": 1, "quality": 30, "materials": [
        {"name": "wounds", "material": "m/wounds", "kind": "wound", "rect": [0, 0, 120, 120],
         "albedo": "w_albedo.png", "normal": "w_normal.png", "specular": "w_specular.png",
         "smoothness": "w_smoothness.png"}]}
    out = tmp_path / "out"
    manifest, kept, comp = bake.bake(lay, str(out), jobs=2, log=lambda *a: None, images=str(tmp_path),
                                     multilayer=True, ml_images=im, ml_decls=decls, keep_planes=True,
                                     work=str(tmp_path / "comp"))
    planned = json.load(open(out / "layout.json"))
    row = next(r for r in manifest["materials"] if r["name"] == "wounds")
    assert row["multilayer"] and row["program"]["spec"]["material"] == "m/wounds" and not row["ember"]
    top = np.asarray(kept[1][0][:, 0:120, 0:120])
    assert np.array_equal(top[0, ..., :3], arrs["albedo"])
    assert np.array_equal(top[1, ..., :3], arrs["specular"])                # packedspec 0: the rgb itself
    assert np.array_equal(top[1, ..., 3], arrs["normal"][..., 1])
    from mounts.doom_eternal.eternal.rules.board import validate
    rep = validate.validate(str(out / manifest["member"]), lay=planned, renderers=(), log=lambda *a: None,
                            levels=kept[1])
    assert rep["ok"], rep["errors"]
    del kept


def test_a_page_material_is_lit_at_its_own_eternal_emissive_scale(world, tmp_path):
    """Every board row is lit at DOOM Eternal's resolved surfaceemissivescale of its own material (R-G11: the body
    materials' 1, not a recipe's 8); a program material at the program's scale, an ember at its bake's range."""
    decls, im, _imgs = world
    assert bake.eternal_emissive_scale(decls, "m/plain") == 1.0
    assert bake.eternal_emissive_scale(decls, "m/missing") is None
    from PIL import Image

    rng = np.random.default_rng(3)
    for kind in ("albedo", "normal"):
        Image.fromarray((rng.random((120, 120, 3)) * 255).astype(np.uint8)).save(tmp_path / ("p_%s.png" % kind))
    Image.new("RGB", (120, 120), (255, 64, 0)).save(tmp_path / "p_e.png")
    lay = {"family": "mods/abcdefgh/fam", "square": 1, "quality": 30, "materials": [
        {"name": "plain", "material": "m/plain", "rect": [0, 0, 120, 120], "albedo": "p_albedo.png",
         "normal": "p_normal.png", "emissive": [["p_e.png", "srgb"]], "bloomscale": 8.0}]}
    manifest = bake.bake(lay, str(tmp_path / "out"), jobs=1, log=lambda *a: None, images=str(tmp_path),
                         multilayer=True, ml_images=im, ml_decls=decls)
    row = manifest["materials"][0]
    assert row["emissive"] and row["bloomscale"] == 1.0


def test_a_material_naming_more_than_two_extra_images_is_packed_not_refused(world):
    """The program binds two images beyond the blend's own: a third is drawn as its mean colour, with a note."""
    import copy
    decls, im, _imgs = world
    spec = copy.deepcopy(ML.surface_spec(decls, "m/wounds", im))
    one = spec["layers"][0]
    images = [one["res"]["heightmap"], spec["mask"], spec["base"]["res"]["albedo"]]
    assert all(im.const(r) is None for r in images) and len(set(images)) == 3
    spec["layers"] = [copy.deepcopy(one) for _ in range(3)] + [None]
    for layer, res in zip(spec["layers"], images):
        layer["res"]["specular"] = res
    spec["s_spec"] = [1.0, 1.0, 1.0, 1.0]
    notes = []
    vec, tex = ML.program_parms(spec, im, 1.0, notes)
    assert set(vec) == set(ML.PROGRAM_PARMS) and set(tex) == set(ML.PROGRAM_TEXTURES)
    assert vec["blendlayer1specular"] == [1.0, 1.0, 1.0, 1.0] and vec["blendlayer2specular"] == [1.0, 1.0, 1.0, 2.0]
    assert tex["multilayerextramap0"] == images[0] and tex["multilayerextramap1"] == images[1]
    packed = vec["blendlayer3specular"]
    mean = np.asarray(im.mips(images[2])[-1], np.float64).reshape(-1, 4).mean(0)
    assert packed[3] == 0.0 and np.allclose(packed[:3], mean[:3])
    assert len(notes) == 1 and "layer 3 specular" in notes[0] and "mean colour" in notes[0]
    # two or fewer: nothing is packed and nothing is noted
    spec["layers"][2]["res"]["specular"] = images[1]
    notes = []
    vec, tex = ML.program_parms(spec, im, 1.0, notes)
    assert vec["blendlayer3specular"] == [1.0, 1.0, 1.0, 2.0] and notes == []
