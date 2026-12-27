"""Check every triangle of the mounted Elemental against its packed draw and wound switches."""
from types import SimpleNamespace

import numpy as np
import pytest

from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import effects, gore, materials, wound_skin
from mounts.doom_dark_ages.darkages.extract import model_binding
from mounts.doom_dark_ages.darkages.read.mesh import default_surfaces, load_rigged_lod0
from mounts.doom_dark_ages.darkages.source import SOURCE
from mounts.sdk.doom2016.vt import mega2


def test_elemental_geometry_visibility_and_shaders(monkeypatch, tmp_path):
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    unpacked_masks = {}
    cut = wound_skin.cut

    def record_cut(*args, source_faces):
        pieces, hides, rims, parts = cut(*args, source_faces=source_faces)
        for draw in pieces:
            source, indices = source_faces[draw.name]
            mask = {kit for kit, names in hides.items() if draw.name in names}
            unpacked_masks[source, tuple(indices)] = mask
        return pieces, hides, rims, parts

    monkeypatch.setattr(wound_skin, "cut", record_cut)
    with SOURCE.open("game/dlc/m17_ice_hell/m17_ice_hell") as catalog:
        p = effects.read_presentation(catalog, "ai/superheavy/painelemental")
        definition, mesh = model_binding(catalog, p.model)
        skeleton, source = load_rigged_lod0(catalog, catalog.find("baseModel", mesh))
        intact = default_surfaces(source, definition.decode())
        target = gore.gore_surfaces(p, source, intact, catalog=catalog)
        assert (len(unpacked_masks), len(target.default_draws), len(target)) == (49, 31, 63)
        raw = {d.name: d for d in source}
        seen = {n: np.zeros(len(d.indices) // 3, dtype=int) for n, d in raw.items()}
        for draw in target:
            offset = 0
            faces = draw.indices.reshape(-1, 3)
            enabled = {kit for kit, names in target.kits.items() if draw.name in names}
            hidden = {kit for kit, names in target.skin_hides.items() if draw.name in names}
            for (name, selected), mat in target.draw_provenance[draw.name]:
                src = raw[name]
                assert src.material == mat
                np.add.at(seen[name], selected, 1)
                src_faces = src.indices.reshape(-1, 3)[selected]
                out_faces = faces[offset:offset + len(selected)]
                offset += len(selected)
                for field in ("positions", "normals", "tangents", "tangent_sign", "joints", "weights"):
                    actual, expected = getattr(draw, field)[out_faces], getattr(src, field)[src_faces]
                    if field in ("joints", "weights"):
                        assert np.all(actual[..., expected.shape[-1]:] == 0)
                        actual = actual[..., :expected.shape[-1]]
                    np.testing.assert_array_equal(actual, expected)
                src_uv, out_uv = src.uvs[src_faces], draw.uvs[out_faces]
                if draw.material == gore.CAP_MATERIAL or draw.material in target.packed_skin_materials:
                    tile = target.tiles[mat]
                    expected = (src_uv - np.floor(src_uv.min(axis=1))[:, None]) * [tile.width, tile.height]
                    expected += [tile.left + mega2.PAGE // 2, tile.top + mega2.PAGE // 2]
                    np.testing.assert_allclose(out_uv.astype(np.float32) * mega2.SQ_TEXELS, expected,
                                               rtol=0, atol=.004)
                else:
                    assert draw.material == mat
                    np.testing.assert_array_equal(out_uv, src_uv)
                if draw.name in target.default_draws:
                    assert hidden == unpacked_masks[name, tuple(selected)] and not enabled
                else:
                    assert enabled == {kit for kit, members in p.kits[2].items()
                                       if name in members or name.split("$")[0] in members}
            assert offset == len(faces)
        required = target.source_defaults | {n for names in p.kits[2].values() for n in names}
        for name, counts in seen.items():
            np.testing.assert_array_equal(counts, int(name in required or name.split("$")[0] in required))
        assert sum(len(s.indices) // 3 for s in target) == 166827
        receipt = gore.gore_expected(p, "test0001", skeleton, target, {})
        assert set(receipt["surface_sources"]) == {d.name for d in target}

        # Check actual emitted declarations independently of the compression of the VT pages.
        monkeypatch.setattr(materials, "_write_member", lambda *_: {})
        refs = materials.write_body_materials(catalog, target, tmp_path, "test0001")

    def shader(name):
        stem = refs[name].rsplit("/", 1)[1]
        text = (tmp_path / "materials" / "body" / (stem + ".decl")).read_text()
        return [line for line in text.splitlines() if "virtualmapping\t{" not in line]

    assert len(target.packed_skin_materials) == 1
    for packed, names in target.packed_skin_materials.items():
        assert len(names) == 4
        assert all(shader(n) == shader(packed) for n in names)

    eye = "models/characters/painelemental/1002/painelemental_body_1002"
    eye_gib = "models/characters/painelemental/1002/painelemental_body_gib_1002"
    assert set(target.tiles.rgb_images) == {eye, eye_gib}
    for name, program in ((eye, "skinvmtr"), (eye_gib, "skinvmtrwounds")):
        lines = dict(line.split("\t", 1) for line in shader(name) if "\t" in line)
        assert lines["ambientprogram"] == f'"snapmapplus/emissive/{program}"'
        ref = lines["rgbemissivemap"].strip('"')
        assert (tmp_path / ref).with_suffix(".bimage").is_file()
        assert lines["rgbemissiveuv"] == materials.material.mapping_text((1., 1., 0., 0.))
        assert float(lines["bloommaskscale"]) == 3.
        assert lines["zprepassprogram"] == "prezdrawwound"
        assert target.tiles.source_terms[name]["bloom"]["image"] == ref
    assert len(list((tmp_path / "images" / "emission").glob("*.bimage"))) == 1
    for draw in target:
        if draw.material == gore.CAP_MATERIAL:
            assert not any(mat in target.tiles.rgb_images for _, mat in target.draw_provenance[draw.name])


def test_shared_material_still_separates_independent_visibility():
    draws = [SimpleNamespace(name=n, material="skin") for n in ("wing$0", "wing$1", "ear", "eye", "lip")]
    source = {d.name: (d.name, range(1)) for d in draws}
    wound = {"visuals": {"disableMeskKits": {"num": 1, "item[0]": "ear"}}}
    p = SimpleNamespace(kits={2: {"wing": ["wing"]}}, wounds={"ear_cut": wound})
    batches = gore._skin_batches(p, draws, {"eye_cut": ["eye"]}, source, lambda name: name)
    assert [[d.name for d in batch] for batch in batches] == [["wing$0", "wing$1"], ["ear"], ["eye"], ["lip"]]
