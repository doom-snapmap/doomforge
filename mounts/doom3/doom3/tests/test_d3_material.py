"""Doom 3 weapon material fixtures and mounted PK4 coverage."""

from io import BytesIO
import json
import re

import numpy as np
from PIL import Image
import pytest

from mounts.doom3.doom3 import material, read
from mounts.sdk.doom2016.image import bimage
from mounts.sdk.doom2016.modfolder.authoring import engine_text
from mounts.sdk.core.sources import SourceError


class Images:
    def __init__(self, **images):
        self.images = images

    def read(self, name):
        buf = BytesIO()
        self.images[name.removesuffix(".tga")].save(buf, format="TGA")
        return buf.getvalue()


def _image(folder, path):
    return bimage.parse((folder / path).with_suffix(".bimage").read_bytes())


def _pixels(image, level=0):
    mip = image.mips[level]
    return bimage.decode_mip(mip.data, mip.width, mip.height, image.fmt)


def test_two_slopes_wrap_and_add_to_repaired_normals():
    data = Images(n=Image.new("RGB", (4, 4), (128, 128, 128)), h=Image.new("RGB", (2, 2)))
    data.images["h"].putpixel((1, 0), (128, 128, 128))
    data.images["h"].putpixel((1, 1), (128, 128, 128))
    result = material._bump(data, "addnormals( n, heightmap( h.tga, 2 ) )")
    # A unit height gradient yields +/- sqrt(1/2) on X. Added to the repaired
    # flat tangent normal, this normalizes to +/- sqrt(1/3).
    assert result.getpixel((0, 0)) == pytest.approx((54, 128, 231), abs=1)
    assert result.getpixel((3, 3)) == pytest.approx((201, 128, 231), abs=1)
    with pytest.raises(ValueError, match="bump image"):
        material._bump(data, "invertalpha(n)")


def test_map_precedence_coverage_and_normal_channels(tmp_path):
    data = Images(d=Image.new("RGBA", (4, 4), (25, 45, 115, 102)),
                  n=Image.new("RGB", (4, 4), (183, 118, 224)),
                  s=Image.new("RGB", (4, 4), (32, 35, 48)))
    body = """diffusemap d
    { blend bumpmap
      map placeholder
      map n }
    specularmap s"""
    maps = material._maps(body)
    assert maps == {"diffusemap": "d", "bumpmap": "n", "specularmap": "s"}
    textures = material._lighting(data, body, maps, tmp_path)
    assert _pixels(_image(tmp_path, textures["albedo"]))[0][3] == 255
    normal = _image(tmp_path, textures["normal"])
    for level in range(len(normal.mips)):
        _, y, z, x = _pixels(normal, level)[0]
        assert x == 183
        assert abs(y - 118) <= 3 and abs(z - 224) <= 7  # BC3's RGB565 endpoints
    cut = material._lighting(data, body + "\nalphatest .5", maps, tmp_path)
    assert _pixels(_image(tmp_path, cut["albedo"]))[0][3] < 0.3 * 255
    assert textures["normal"] == cut["normal"]


def test_normal_x_does_not_premultiply_other_mip_channels(tmp_path):
    n = Image.new("RGBA", (2, 2), (0, 255, 128, 0))
    n.paste((255, 0, 128, 255), (0, 0, 1, 2))
    out = _image(tmp_path, material._texture(tmp_path, n))
    assert _pixels(out, 1)[0] == pytest.approx((128, 128, 128, 128), abs=5)


def test_unknown_shader_reports_its_source_name(tmp_path):
    mount = Images()
    mount.names = ()
    with pytest.raises(ValueError, match="models/custom/missing"):
        material.write_materials(mount, {"models/custom/missing"}, tmp_path, "testd3mt")


@pytest.mark.mounted
def test_base_weapon_surfaces_and_hud(tmp_path):
    from mounts.doom3.doom3.source import SOURCE

    try:
        root = SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    with read.Mount(root) as mount:
        player = read.entities(mount.text("def/player.def"))["player_base"]
        weapons = [read.weapon(mount, player[f"def_weapon{i}"]) for i in range(12)]

        def shaders(model):
            return set(re.findall(r'\bshader\s+"([^"]+)"', mount.text(model.mesh)))

        view = set.union(*(shaders(w.view) for w in weapons))
        pickup = set.union(*(shaders(w.world or w.view) for w in weapons))
        refs, report = material.write_materials(mount, view | pickup, tmp_path, "testd3mt",
                                                pickups=pickup, weapons=weapons)
        assert set(refs) == set(report) == view | pickup
        assert len(refs) == 80
        assert all(refs.values())
        assert len(refs.conditional) == 26
        assert report["models/weapons/pistol/pistol_mflash"]["flash_seconds"] == .125
        json.dumps(report)
        screens = set()
        for w in weapons:
            bound = material.weapon_materials(refs, w)
            for shader in shaders(w.view):
                assert (tmp_path / (bound[shader] + ".decl")).exists()
                if "screens" in report[shader]:
                    screens.add(bound[shader])
            for shader in shaders(w.world or w.view):
                name = material.pickup_ref(bound[shader])
                assert (tmp_path / (name + ".decl")).exists()
            material.write_icon(mount, w.name, tmp_path, w.name)
            icon = _image(tmp_path, "images/" + w.name)
            assert len(icon.mips) == 1 and icon.fmt == bimage.FMT_BC3
            assert 2.5 < icon.width / icon.height < 3.1
            assert max(p[3] for p in _pixels(icon)) > 180
        assert len(screens) == 4
        assert report["models/items/flashlight/beam2"]["pickup_skin"] == "skin_off"
        beam = (tmp_path / (refs["models/items/flashlight/beam1"] + ".decl")).read_text()
        assert "stageprogram\tca_fakelight" in beam and "4.000000, 4.000000, 0.001000, 0.001000" in beam
        for path in (tmp_path / "materials").rglob("*.decl"):
            text = path.read_text()
            for image in re.findall(r"(images/[\w/]+\.tga)", text):
                assert _image(tmp_path, image).fmt == bimage.FMT_BC3
            for table in re.findall(r"(decls/table/[\w/]+)\[", text):
                assert (tmp_path / (table + ".decl")).exists()
                assert table not in engine_text("testd3mt", text, set())
        chain = (tmp_path / (refs["models/weapons/chainsaw/chain"] + ".decl")).read_text()
        assert "skinoffsets.y\ttime * temp2" in chain and "temp2\t-4." in chain
        can = (tmp_path / (refs["models/weapons/plasmagun/pl_can_blue"] + ".decl")).read_text()
        assert "addprogram\tbasicemissive" in can


def test_actor_tangent_y_gloss_and_independent_emissive_stages(tmp_path):
    depth = Image.fromarray(np.array([[0, 0], [128, 128]], np.uint8)).convert("RGB")
    slopes = np.asarray(material._heightmap(depth, 2))
    assert slopes[0, 0, 1] < 128 < slopes[1, 0, 1]
    images = Images(base=Image.new("RGB", (2, 2), (100, 100, 100)),
                    local=Image.new("RGB", (2, 2), (91, 175, 239)), spec=depth)
    body = ("flesh\n{ blend diffusemap map base red .5 }\n"
            "{ blend add map base green 0 }\n{ blend add map base red 0 }\n"
            "{ blend add map base rgb beat [ time * .5 ] }")
    row = {"notes": []}
    planes = material._skin_planes(images, body, dict(diffusemap="base", bumpmap="local", specularmap="spec"), {}, row)
    assert planes[0, 0, 0, 0] == 50
    assert planes[0, 0, 0, 3] == 91 and planes[1, 0, 0, 3] == 175
    assert planes[2, 0, 0, 3] < planes[2, 1, 0, 3]
    assert row["flesh"]
    static, pulse = material._glow_layers(images, body, tmp_path, {"beat": [0., 1.]})
    np.testing.assert_allclose(static[1][0, 0], np.array([1, 1, 2])*(100/255)**2, rtol=1e-6)
    assert "beat[temp2]" in pulse[2]
    assert "temp5 * deathfadeopacity" in material._fade_overlay(pulse[2])


def test_actor_maps_store_exact_top_mip_without_changing_weapon_codec(tmp_path):
    pixels = np.arange(256, dtype=np.uint8).reshape(8, 8, 4)
    image = Image.fromarray(pixels)
    ref = material._texture(tmp_path, image, lossless=True)
    normal = _image(tmp_path, ref)
    assert normal.fmt == bimage.FMT_RGBA8
    assert normal.mips[0].data == pixels.tobytes()
    assert _image(tmp_path, material._texture(tmp_path, image)).fmt == bimage.FMT_BC3
