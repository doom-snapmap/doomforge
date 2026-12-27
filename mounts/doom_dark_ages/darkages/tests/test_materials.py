from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest

from mounts.sdk.core.sources import SourceError
from mounts.sdk.core.package import load
from mounts.doom_dark_ages.darkages import materials, skin_layers
from mounts.doom_dark_ages.darkages.gore import Tile
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.vt import mega2, page


@pytest.mark.mounted
def test_mounted_eye_preserves_emission_at_each_mip(tmp_path):
    from mounts.doom_dark_ages.darkages import sync_materials
    from mounts.doom_dark_ages.darkages.read.image import read_mips
    from mounts.doom_dark_ages.darkages.read.presentation import edit
    from mounts.sdk.doom2016.image import bimage

    try:
        mount = SOURCE.open_package(load("cosmic-elemental"))
    except SourceError as exc:
        pytest.skip(str(exc))
    name = "art/characters/library/commons/inherited_material/lost_soul_painelemental_eye"
    with mount as catalog:
        source = edit(catalog, "material2", name)
        stem, receipt = sync_materials.standalone(catalog, tmp_path, name, source)
        decl = (tmp_path / ("materials/" + stem + ".decl")).read_text()
        fields = dict(line.split("\t", 1) for line in decl.splitlines() if "\t" in line)
        assert fields["ambientprogram"] == '"snapmapplus/emissive/eye"'
        assert float(fields["bloommaskscale"]) == 5
        tint = [float(v) for v in fields["bloomcolor"].strip("{} ").split(",")]
        np.testing.assert_allclose(tint, (.714681745, .270434171, .815165937, 1), atol=1e-6)
        result = bimage.parse((tmp_path / fields["rgbemissivemap"].strip('"')).with_suffix(".bimage").read_bytes())
        original = catalog.find("image", receipt["images"]["eyeemissivemap"])
        for before, after in zip(read_mips(catalog, original, max(result.width, result.height)), result.mips, strict=True):
            rgb = np.frombuffer(after.data, "<f2").reshape(after.height, after.width, 4)[..., :3]
            np.testing.assert_allclose(rgb, materials._LINEAR[np.asarray(before.convert("RGB"))], atol=.00025)
        source.get("Parms").set("surfaceemissivescale", "0")
        _, unlit = sync_materials.standalone(catalog, tmp_path, name, source)
        assert unlit["program"] == "eye" and "eyeemissivemap" not in unlit["images"]


@pytest.mark.mounted
def test_mounted_elemental_eye_uses_its_colored_emission(tmp_path):
    from mounts.sdk.core.decl.decltext import unquote
    from mounts.doom_dark_ages.darkages.read.presentation import edit
    from mounts.doom_dark_ages.darkages.read.image import read_mips
    from mounts.sdk.doom2016.image import bimage

    try:
        mount = SOURCE.open_package(load("cosmic-elemental"))
    except SourceError as exc:
        pytest.skip(str(exc))
    with mount as catalog:
        source = edit(catalog, "material2", "models/characters/painelemental/1002/painelemental_body_1002")
        path = unquote(source.scalar("RenderLayers", "item[0]", "parms", "bloommaskmap", "filePath"))
        image = materials._image(catalog, path, "bloommask")
        color, error, uniform = materials._bloom_color(catalog, image, materials._emission(source)[0])
        ref = materials.rgb_emission.write_image(catalog, tmp_path, image)
        texture = bimage.parse((tmp_path / ref).with_suffix(".bimage").read_bytes())
        assert texture.fmt == 2
        source_mips = read_mips(catalog, catalog.find("image", image.name), max(image.size))
        for before, after in zip(source_mips, texture.mips, strict=True):
            assert before.size == (after.width, after.height)
            rgb = np.frombuffer(after.data, "<f2").reshape(after.height, after.width, 4)[:, :, :3]
            np.testing.assert_allclose(rgb, materials._LINEAR[np.asarray(before.convert("RGB"))], atol=.00025)
    np.testing.assert_allclose(color, (1., .04898, .62885), atol=.0001)
    assert error == pytest.approx(.24110, abs=.0001) and not uniform


def test_skin_bloom_mask_compensates_for_the_lit_programs_albedo(monkeypatch):
    maps = {k: materials.SourceImage(k, (1, 1), (1, 1), 33) for k in ("albedo", "bloommask")}
    monkeypatch.setattr(materials, "read_mip", lambda *unused: Image.new("RGB", (1, 1), (255, 0, 255)))
    planes = materials._planes(SimpleNamespace(find=lambda *unused: 0), maps, (2, 2), .5, bloom_color=(1., 0., 1.))
    value = materials._LINEAR[planes[2, 0, 0, 0]]
    assert 2 * value**2 == pytest.approx(1., abs=.012)

    def darken(_catalog, planes, _blend):
        planes[0, :, :, :3] = 0

    monkeypatch.setattr(skin_layers, "bake", darken)
    planes = materials._planes(SimpleNamespace(find=lambda *unused: 0), maps, (2, 2), .5,
                              bloom_color=(1., 0., 1.), blend=True)
    assert planes[2, 0, 0, 0] == 255


def test_authored_mip_can_change_the_emissive_hue(monkeypatch):
    mips = [Image.new("RGB", (4, 4), (255, 0, 0)), Image.new("RGB", (2, 2), (0, 255, 0))]
    monkeypatch.setattr(materials, "read_mips", lambda *unused: iter(mips))
    source = materials.SourceImage("light", (4, 4), (4, 4), 23)
    color, error, uniform = materials._bloom_color(SimpleNamespace(find=lambda *unused: 0), source, (1., 1., 1.))
    assert color == (1., 0., 0.) and error == 0 and not uniform


def test_packed_skin_recovers_the_source_emissive_uv(monkeypatch, tmp_path):
    class Draws(list):
        packed_skin_materials = {"__doomforge/skin_atlas_0": ("skin_a", "skin_b")}

    tile = Tile(120, 240, 2048, 1024, (2, 1))
    names = ("skin_a", "skin_b")
    image = materials.SourceImage("light", (8, 8), (8, 8), 23)
    tiles = materials.Atlas.fromkeys(names, tile)
    tiles.lights = {n: ((1., 1., 1.), 3.) for n in names}
    tiles.source_terms = {n: {"passes": {}, "bloom": {}} for n in names}
    tiles.rgb_images = {n: (image, (1., 1., 1.)) for n in names}
    tiles.cells = set()
    monkeypatch.setattr(materials, "_write_member", lambda *_: {tile: True})
    monkeypatch.setattr(materials.rgb_emission, "write_image", lambda *_: "images/emission/light.tga")
    materials._write_atlas_materials(None, Draws(), tiles, tmp_path, "test0001", "body", False)
    lines = (tmp_path / "materials/body/skin_atlas_0.decl").read_text().splitlines()
    uv_line = next(line for line in lines if line.startswith("rgbemissiveuv\t"))
    transform = np.fromstring(uv_line.partition("{")[2].partition("}")[0], sep=",")
    source_uv = np.array([1.02, .7])
    cooked_uv = (source_uv * (tile.width, tile.height) + [tile.left + materials.MARGIN, tile.top + materials.MARGIN]) / mega2.SQ_TEXELS
    np.testing.assert_allclose(cooked_uv * transform[:2] + transform[2:], source_uv, atol=1e-8)


def test_channel_packing_and_native_coverage(monkeypatch):
    data = {"albedo": [140, 70, 60], "sssmask": [0, 64, 32], "normal": [104, 180, 0],
            "smoothness": [78]*3, "specular": [128]*3, "cover": [0]*3}
    maps = {k: materials.SourceImage(k, (1, 1), (1, 1), 33 if k == "albedo" else 23) for k in data}
    monkeypatch.setattr(materials, "read_mip", lambda c, a, side: Image.new("RGB", (1, 1), tuple(data[a])))
    planes = materials._planes(SimpleNamespace(find=lambda k, a: a), maps, (128, 128), .5)
    assert planes[:, 0, 0].tolist() == [[140, 70, 60, 104], [137, 188, 0, 180], [0, 137, 0, 78]]
    # The target decoder overwrites plane 2 blue unless the page carries its separate bitstream.
    mask = np.indices((128, 128)).sum(axis=0) % 3 != 0
    original = page.planes_to_page(planes)
    for expected in (mask, np.zeros_like(mask), np.ones_like(mask)):
        for prior in (original, page.with_cover(original, ~mask)):
            stored = page.with_cover(prior, expected)
            assert not page.check(stored)
            np.testing.assert_array_equal(page.decode(stored)[2, ..., 2], expected * 255)
    assert page.with_cover(original, np.ones_like(mask)) == original


def test_direct_and_cap_triangles_keep_their_distinct_wrap_domains():
    tile = Tile(120, 240, 2048, 1024, (2, 1))
    draw = SimpleNamespace(name="seam", indices=np.arange(3), uvs=np.array([[.96,.6],[1.04,.61],[.99,.65]]))
    position = lambda u,v: (int((tile.top + 60 + v*tile.height)//120), int((tile.left + 60 + u*tile.width)//120))
    direct = np.zeros((512, 512), bool)
    cap = np.zeros_like(direct)
    materials._coverage(draw, tile, False, direct)
    materials._coverage(draw, tile, True, cap)
    assert direct[position(.02,.61)] and direct[position(.98,.61)]
    assert cap[position(1.02,.61)] and cap[position(.98,.61)] and not cap[position(.02,.61)]


@pytest.mark.mounted
def test_installed_dimensions_and_parent_gib_share_one_tile():
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    name = "models/characters/baron/1002/baron_1002"
    gib = "models/characters/baron/1002/baron_gib_1002"
    draws = [SimpleNamespace(material=s, name=s, indices=np.arange(3), uvs=np.array([[.2,.2],[.6,.6],[.45,.61]]))
             for s in (name, gib)]
    with SOURCE.open() as catalog:
        tiles = materials.atlas(catalog, draws)
    images = tiles.maps[name]
    assert images["albedo"].logical_size == (4096,4096) and images["albedo"].size == (1024,1024)
    assert images["normal"].size == (2048,2048) and images["cover"].size == (1024,1024)
    assert images["sssmask"].size == (512,512)
    assert tiles[name] is tiles[gib] and len(tiles.owners) == 1
    assert tiles[name].width == tiles[name].height == 2048
    assert {level for level, _, _ in tiles.cells} == set(range(mega2.LEVELS))
    blend = tiles.blends[name]
    assert blend.mode == 2 and [d.channel for d in blend.layers] == [0, 1, 2]
    assert [d.tiling for d in blend.layers] == [(24,24), (32,32), (12,12)]
    assert tiles.receipt["source_shader_inputs"][name]["ao"]["mounted"] == (1024,1024)


def test_static_layer_reorients_normal_and_applies_authored_smoothness_mode(monkeypatch):
    src = materials.SourceImage("detail", (1, 1), (1, 1), 23)
    monkeypatch.setattr(skin_layers, "read_mip", lambda *args: Image.new("RGBA", (1,1), (192,128,0,255)))
    layer = skin_layers.Detail(0, "detail", 1, 0, .25, (1,1), (1,1),
                               (("heightmap","_white"), ("normal",src), ("smoothness",src)), (1,.5,0,0,0))
    planes = np.full((3,8,7,4),128,dtype=np.uint8)
    original = planes.copy()
    skin_layers.bake(SimpleNamespace(find=lambda k,n:n), planes, skin_layers.Blend("_white","_white",0,2,(layer,)))
    assert planes[0,0,0,3] == pytest.approx(192, abs=1)
    assert planes[1,0,0,3] == pytest.approx(128, abs=1)
    assert planes[2,0,0,3] == 176
    np.testing.assert_array_equal(planes[..., :3],original[..., :3])
    np.testing.assert_allclose([skin_layers.smoothness(.25,.75,m) for m in range(4)], [.75,.625,.8125,.1875])


def test_standalone_emissive_sets_white_color2(tmp_path):
    """basicemissive multiplies $color * $colorscale * $color2 * factor; static emissives must not zero color2."""
    from mounts.sdk.core.decl import decltext
    from mounts.doom_dark_ages.darkages import sync_materials

    source = decltext.parse(
        """{
            Passes {
                MATERIALPASS_OPAQUE { prog = "emissiveopaque"; }
            }
            Parms {
                surfaceemissivecolor { x = 0.25; y = 0.8; z = 1.0; w = 1; }
                surfaceemissivescale = 3.5;
            }
        }"""
    )
    stem, receipt = sync_materials.standalone(None, tmp_path, "art/effects/glow/test_emissive", source)
    assert receipt["program"] == "basicemissive"
    decl = (tmp_path / "materials" / f"{stem}.decl").read_text(encoding="utf-8")
    fields = dict(line.split("\t", 1) for line in decl.splitlines() if "\t" in line)
    assert fields["stageprogram"] == "basicemissive"
    assert fields["transmap"] == "_white"
    c1 = [float(v) for v in fields["color"].strip("{} ").split(",")]
    c2 = [float(v) for v in fields["color2"].strip("{} ").split(",")]
    np.testing.assert_allclose(c1, (0.25, 0.8, 1.0, 1.0), atol=1e-6)
    np.testing.assert_allclose(c2, (1.0, 1.0, 1.0, 1.0), atol=1e-6)
    assert float(fields["factor"]) == pytest.approx(3.5)


def test_uv1_multilayer_rasterize_and_bake(monkeypatch):
    """UV set 1 detail layers rasterize (UV0 -> UV1) and sample detail maps at UV1 coordinates."""
    # Two triangles covering UV0 [0,1]^2 mapped to UV1 [0.5, 1.0] x [0, 1]
    draw = SimpleNamespace(
        uvs=np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]], dtype=np.float32),
        uvs1=np.array([[0.5, 0.0], [1.0, 0.0], [1.0, 1.0], [0.5, 1.0]], dtype=np.float32),
        indices=np.array([0, 1, 2, 0, 2, 3], dtype=np.int32),
    )
    uv1_map = skin_layers.rasterize_uv1([draw], 8, 8)
    assert uv1_map is not None and uv1_map.shape == (8, 8, 2)
    assert uv1_map[4, 4, 0] == pytest.approx(0.75, abs=0.08)

    # 2x1 detail texture: left half (u<0.5) red, right half (u>=0.5) green
    detail_img = Image.new("RGBA", (2, 1))
    detail_img.putpixel((0, 0), (255, 0, 0, 255))
    detail_img.putpixel((1, 0), (0, 255, 0, 255))
    src = materials.SourceImage("uv1_detail", (2, 1), (2, 1), 33)
    monkeypatch.setattr(skin_layers, "read_mip", lambda *args: detail_img)

    layer = skin_layers.Detail(
        0, "uv1_detail", 1.0, 0.0, 0.25, (1.0, 1.0), (1.0, 1.0),
        (("heightmap", "_white"), ("albedo", src)), (0.0, 0.0, 1.0, 0.0, 0.0), uv_set=1,
    )
    planes = np.full((3, 8, 8, 4), 128, dtype=np.uint8)
    skin_layers.bake(SimpleNamespace(find=lambda k, n: n), planes,
                     skin_layers.Blend("_white", "_white", 0, 2, (layer,)), uv1_map=uv1_map)
    # At x=4, uv1.u ~= 0.78 -> near center of right (green) texel at u=0.75
    assert int(planes[0, 4, 4, 1]) > int(planes[0, 4, 4, 0]) + 150


@pytest.mark.mounted
@pytest.mark.parametrize("group", ["game/dlc/m18_cosmic_maze/m18_cosmic_maze", "game/sp/m8_terror/m8_terror"])
def test_mounted_environment_standalone_materials_and_disabled_shrine_layers(tmp_path, group):
    from mounts.doom_dark_ages.darkages import sync_materials as sync
    from mounts.doom_dark_ages.darkages.read.presentation import edit
    from mounts.sdk.doom2016.effects import distortedclouds as clouds
    from mounts.sdk.doom2016.image import bimage
    from mounts.sdk.doom2016.units import metres_to_units

    try:
        mount = SOURCE.open(group)
    except SourceError as exc:
        pytest.skip(str(exc))
    with mount as catalog:
        def convert(name):
            source = edit(catalog, "material2", name)
            stem, receipt = sync.standalone(catalog, tmp_path, name, source)
            decl = (tmp_path / ("materials/" + stem + ".decl")).read_text()
            fields = dict(line.split("\t", 1) for line in decl.splitlines() if "\t" in line)
            return source, fields, receipt

        if "m8_terror" in group:
            _, fields, receipt = convert("art/tiles/glass/glass_a")
            assert fields["stageprogram"] == "glassrefraction"
            assert len(receipt["images"]) == 4
            for key in ("sparediffusemap", "sparebumpmap", "sparepowermap"):
                assert (tmp_path / fields[key]).with_suffix(".bimage").is_file()
            return

        for name, clips in (("art/design/clip/clip_full", 5), ("editor/worldeditor/missing_material", 0)):
            _, fields, _ = convert(name)
            assert fields["stageprogram"] == fields["if"] == "editordraw"
            assert sum("clip" in expr for key, expr in fields.items() if key.startswith("temp")) == clips
        _, _, receipt = convert("art/characters/library/commons/eyes/monster_4_eye")
        assert receipt["images"]["eyeheightmap"].endswith("black_noalpha.tga$bc4$streamed")
        shrine = edit(catalog, "material2", "art/props_dlc/wretch_shrine/wretch_shrine_a")
        assert skin_layers.resolve(catalog, shrine, lambda *args: pytest.fail("disabled layer lookup")) is None

        source, fields, _ = convert("art/tiles/liquid/oil_a_pattern_a_shield_a")
        assert fields["stageprogram"] == "distortedclouds"
        def vector(key):
            return tuple(float(s) for s in fields[key].strip("{} ").split(","))
        assert vector("smatrix") == (0, 1, 0, 0) and vector("tmatrix") == (1, 0, 0, 0)
        assert vector("tiling") == (0, 0, .5, 0)
        assert float(fields["factor"]) == 1
        assert float(fields["depthfalloff"]) == pytest.approx(metres_to_units(2.5))
        for key, native_key, channels in (("transmap", "surfaceemissivetiledmask", "RGB"),
                                           ("transmap1", "surfaceemissivemask", "A")):
            cooked = bimage.parse((tmp_path / fields[key]).with_suffix(".bimage").read_bytes())
            top = cooked.mips[0]
            decoded = Image.frombytes("RGBA", (top.width, top.height), top.data, "bcn", 3)
            native, _ = sync._image(catalog, source.get("Parms"), native_key)
            assert decoded.size == native.size[::-1]
            def sample(im, lut):
                im = im.convert("RGB") if channels == "RGB" else im.getchannel("A")
                lut = np.rint(lut * 255).astype(int).tolist() * len(im.getbands())
                return np.asarray(im.point(lut).resize((32, 32), Image.Resampling.BOX)) / 255
            unit = np.arange(256) / 255
            actual = sample(decoded.transpose(Image.Transpose.TRANSPOSE), clouds.degamma_approx(unit))
            native_lut = np.array([clouds.srgb_to_linear(v) for v in unit]) if channels == "RGB" else unit
            expected = sample(native, native_lut)
            assert np.ptp(actual) > .025
            # The target samples BC3 compressed data.
            assert np.mean(abs(actual - expected)) < .025
