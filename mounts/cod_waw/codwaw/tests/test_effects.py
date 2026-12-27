import struct
from dataclasses import replace
import zlib
from types import SimpleNamespace
import pytest

from mounts.cod_waw.codwaw.read.fastfile import parse_fastfile, unlinker
from mounts.cod_waw.codwaw.read.fx import compact_effect, weapon_effects
from mounts.cod_waw.codwaw.source import SOURCE
from mounts.cod_waw.codwaw.tools import _materialize
from mounts.sdk.core.sources import SourceError


def compact_fixture():
    # One named external Material, one FX containing one billboard using that slot.
    ref = ",test_material"
    fx = "weapon/fx/test"
    asset_table = struct.pack("<4I", 6, 0xFFFFFFFE, 26, 0xFFFFFFFE)
    stub = struct.pack("<I", 0xFFFFFFFF) + bytes(108) + ref.encode() + bytes(1)
    header = struct.pack("<9I", 0xFFFFFFFF, 0, 0, 0, 0, 1, 0, 0, 0xFFFFFFFF)
    stage = bytearray(256)
    struct.pack_into("<III", stage, 0, 0, 1, 0)
    struct.pack_into("<ii", stage, 48, 50, 0)
    struct.pack_into("<4B3I", stage, 180, 0, 1, 0, 0, 0, 0xFFFFFFFF, 0x80000015)
    sample = struct.pack("<4B5f4B5f", 2, 3, 4, 255, 0, 0, 4, 6, 0, 2, 3, 4, 255, 0, 0, 0, 0, 0)
    body = struct.pack("<5I", 1, 0xFFFFFFFF, 2, 0xFFFFFFFF, 0) + asset_table + stub + header
    body += fx.encode() + bytes(1) + stage + sample
    return fx, parse_fastfile(b"IWffu100" + struct.pack("<I", 387) +
                              zlib.compress(struct.pack("<9I", len(body), 0, 0, 0, 0, 0, 0, 0, 0) + body))


def test_typed_fx_reference_and_color_sample():
    name, data = compact_fixture()
    stage, = compact_effect(data, name, [("material", "test_material")]).stages
    assert stage.kind == "billboard" and stage.asset == "test_material"
    assert stage.life == (50, 0)
    assert stage.visual[0][:9] == (2, 3, 4, 255, 0, 0, 4, 6, 0)
    with pytest.raises(ValueError, match="reference body"):
        compact_effect(data, name, [("material", "different")])


def test_impact_particles_start_on_the_mark_and_keep_the_source_burst():
    from mounts.cod_waw.codwaw.impactfx import _contact_particle

    name, data = compact_fixture()
    original, = compact_effect(data, name, [("material", "test_material")]).stages
    stage = replace(original, origin=(5., 7., 1., 3., -4., 2.), spawn=(3, 0))
    particle = _contact_particle(stage, "mark_spark", None, (1., 1., 1.), 0.)
    assert all(p["val0"] == p["val1"] == 0 and not p.get("variance")
               for p in particle["offset"]["offset"].values())
    assert particle["systemProperties"]["totalParticles"] == 3


def test_pinned_archive_rejects_another_payload(tmp_path):
    archive = tmp_path / "bundle.zip"
    archive.write_bytes(b"wrong version")
    with pytest.raises(ValueError, match="SHA256"):
        _materialize(archive, tmp_path / "result", "windows")
    assert not (tmp_path / "result").exists()


def test_shell_has_author_material_in_decls_and_native_material_in_binary(tmp_path, monkeypatch):
    from mounts.cod_waw.codwaw import effects, weapon_models

    tag = "1234abcd"
    shader = "mods/" + tag + "/surface/metal"
    model = SimpleNamespace(surfaces=[SimpleNamespace(material="metal")], positions=[[3., 4., 0.]])
    monkeypatch.setattr(effects, "_model", lambda roots, name: model)
    def geometry(source, skeleton_name, materials):
        assert materials == {"metal": shader}
        return SimpleNamespace(mesh=b"cooked")
    def static(cooked, replacement):
        assert cooked == b"cooked"
        return replacement[shader.encode()]
    monkeypatch.setattr(effects, "convert_model", geometry)
    monkeypatch.setattr(weapon_models, "particle_mesh", static)
    model_ref, material_ref, radius = effects._shell([], tmp_path, tag, "shell", {("metal", "pickup"): shader})
    assert radius == pytest.approx(5 * effects._INCH)
    assert material_ref == "materials/surface/metal"
    assert (tmp_path / model_ref).with_suffix(".pmodel").read_bytes() == shader.encode()


def test_source_coverage_and_additive_energy_bind_to_native_rg_channels():
    import numpy as np
    from mounts.cod_waw.codwaw.effects import _particle_pixels
    blend_px = np.array([[[1., .5, 0., 0.], [0., 0., 0., .5]]])
    blend, _ = _particle_pixels(blend_px, False)
    assert blend[0, 0, 1] == 0 and blend[0, 1, 1] == pytest.approx(.735357, abs=1e-5)
    # Opaque-alpha additive retains full luminosity & RGB tint; alpha-masked additive
    # (e.g. fxt_fx_raygun_ring, fxt_smk_gen_add) zeroes RGB where alpha == 0.
    add_px = np.array([[[1., .5, 0., 1.], [.5, .5, .5, 0.]]])
    additive, tint = _particle_pixels(add_px, True)
    assert np.allclose(additive[0, :, 1], 1)
    assert additive[0, 0, 0] == pytest.approx(1)
    assert additive[0, 1, 0] == pytest.approx(0)
    assert tint == pytest.approx((1., .214041, 0.), abs=1e-5)


def test_retail_muzzle_uses_explicit_sprite_materials_and_shell_graph(tmp_path):
    try:
        install = SOURCE.locate()
        dec = unlinker()
    except SourceError as exc:
        pytest.skip(str(exc))
    if not dec.with_name("Linker" + dec.suffix).is_file():
        pytest.skip("OpenAssetTools T4 Linker missing")
    z = install / "zone/english"
    zones = tuple(z / (s + ".ff") for s in ("common", "nazi_zombie_factory", "nazi_zombie_factory_patch"))
    if not all(path.is_file() for path in zones):
        pytest.skip("Der Riese is not installed")
    standard = "weapon/muzzleflashes/fx_muz_ppsh_view"
    upgraded = "weapon/muzzleflashes/fx_muz_ppsh_ug"
    shell = "weapon/shellejects/fx_ppsh_view"
    graph = weapon_effects(zones, [standard, upgraded, shell])
    assert len(graph[standard].stages) == 7
    assert len(graph[upgraded].stages) == 11
    assert {s.asset for s in graph[upgraded].stages} == {
        "gfx_fxt_muz_vert_gen", "gfx_fxt_fx_spark_field", "gfx_fxt_smk_whisp_spiral",
        "gfx_fxt_fire_flame_vert_b", None}
    assert graph[upgraded].stages[7].visual[0][:4] == (0, 0, 194, 255)
    from mounts.cod_waw.codwaw.effects import _particle
    line = _particle(graph[upgraded].stages[3], "material", own_color=True)
    assert line["colorAttributes"]["entityColorBlendVal"] == 0
    assert "entityColorBlendVal" not in _particle(graph[upgraded].stages[3], "material")["colorAttributes"]
    from mounts.cod_waw.codwaw.effects import _sprite
    from mounts.cod_waw.codwaw.exports import zone_exports
    from mounts.cod_waw.codwaw.read.iwd import IwdMount
    soft_flash = graph[upgraded].stages[3]
    m = _sprite(zone_exports(install, zones), IwdMount(install), tmp_path, soft_flash.asset, muzzle=True)
    assert m.emissive_flash
    text = (tmp_path / (m.ref + ".decl")).read_text()
    assert 'stageprogram\t"particle/add"\n' in text and "transparencylightmult\t2\n" in text
    flash = _particle(soft_flash, m.ref, tint=m.tint, own_color=True, emissive_flash=m.emissive_flash)
    assert flash["colorAttributes"]["minShadowVal"] == 1
    gains = flash["genericParm"]["genericParm"]
    assert gains["genericParm[0]"]["val0"] == 1 and gains["genericParm[3]"]["val0"] == 0
    assert line["texAnimation"]["type"] == "PANIM_TYPE_SINGLE_CYCLE"
    assert not line["texAnimation"]["useFrameBlending"]
    from mounts.cod_waw.codwaw.effects import _muzzle_lights, _INCH
    for effect, source_radius in ((standard, 70), (upgraded, 85)):
        lamp = next(s for s in graph[effect].stages if s.kind == "light")
        first, last = _muzzle_lights(lamp, tmp_path)
        for light in (first, last):
            assert light["type"] == "FX_LIGHT" and light["duration"] == .048
            assert light["lightParms"]["radius"] == dict.fromkeys("xyz", source_radius * _INCH)
            assert light["lightParms"]["lightMtr"] == "lights/gaus"
            assert light["offset"]["x"] == (-15 + 17 / 2) * _INCH
        assert first["color"]["z"] == lamp.visual[0][0] / 255
        assert last["color"]["z"] == lamp.visual[1][0] / 255
        for light, ramp in ((first, "0:1, 1:0"), (last, "0:0, 1:1")):
            assert ramp in (tmp_path / (light["lightParms"]["intensityTable"] + ".decl")).read_text()
    runner, sound = graph[shell].stages
    assert runner.kind == "runner" and sound.asset == "shell_eject"
    model = graph[runner.asset].stages[0]
    assert model.asset == "fx_pistol_shell" and model.impact in graph
