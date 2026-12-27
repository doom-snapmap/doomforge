"""Offline composition and publication checks with synthetic geometry and imagery."""

from contextlib import nullcontext
import json
from pathlib import Path
import struct
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest

from mounts.sdk.core.decl.decltext import Node, parse
from mounts.sdk.core.sources import SourceError
from mounts.doom_dark_ages.darkages import particles, prop_icons, props
from mounts.doom_dark_ages.darkages.read.animation import Animation
from mounts.sdk.doom2016.image import bimage

pytestmark = pytest.mark.unit


@pytest.mark.mounted
def test_cinematic_skin_stays_centered_when_animweb_consumes_the_origin_joint():
    from mounts.doom_dark_ages.darkages.source import SOURCE
    try:
        SOURCE.locate()
    except SourceError as exc:
        pytest.skip(str(exc))
    pack = props.load_prop_pack(Path("doomforge/props/dark-ages-cosmic-props.props.json"))
    prop = next(p for p in pack.props if p.source_model == "props/princess_tentacle/base/princess_tentacle")
    with SOURCE.open(prop.resource_group) as catalog:
        skeleton, surfaces = props._load_group_item(catalog, prop)
        for anim in prop.animations:
            clip, lo, hi, correction = props._prop_motion(catalog, skeleton, surfaces, anim)
            _, _, translations = props.render_preview._first_controls(skeleton, clip)
            np.testing.assert_allclose(translations[0], [0, 0, 0], atol=1e-6)
            np.testing.assert_allclose(lo + hi, [0, 0, 0], atol=.01)
            assert np.linalg.norm(correction) > 190


def test_overflow_split_keeps_later_draws_of_each_material(monkeypatch, tmp_path):
    from mounts.doom_dark_ages.darkages.gore import AtlasOverflow

    def bake(_, draws, *args, family, **kwargs):
        names = {draw.material for draw in draws}
        if len(names) > 1:
            raise AtlasOverflow()
        return {names.pop(): [draw.id for draw in draws]}

    monkeypatch.setattr(props.materials, "write_body_materials", bake)
    prop = SimpleNamespace(surface_type="surftype_stone")
    loaded = [(prop, (None, [SimpleNamespace(id=i, material=name)]))
              for i, name in enumerate(("a", "b", "c", "a", "b"))]
    assert props._bake_group_materials(None, loaded, tmp_path, "test0001", 0) == {
        "a": [0, 3], "b": [1, 4], "c": [2]}


def test_cube_layout_and_face_order():
    pixels = {name: [(30*i, 0, 5, 255)]*64 for i, name in enumerate(bimage.CUBE_FACES)}
    cube = bimage.cook_cube(pixels, 8)
    blob = bimage.serialize(cube)
    assert struct.unpack_from(">I", blob, 24)[0] == 2
    assert bimage.serialize(bimage.parse(blob)) == blob
    assert [(m.level, m.dest_z) for m in cube.mips] == [(l, f) for l in range(2) for f in range(6)]
    for i, mip in enumerate(cube.mips[:6]):
        assert bimage.decode_mip(mip.data, 8, 8, cube.fmt)[0][0] == pytest.approx(i*30, abs=8)
    cube.mips[5].dest_z = 4
    with pytest.raises(bimage.BimageError):
        bimage.serialize(cube)
    with pytest.raises(bimage.BimageError):
        bimage.parse(blob[:-1])
    del pixels["pz"]
    with pytest.raises(bimage.BimageError):
        bimage.cook_cube(pixels, 8)


def test_sparse_cinematic_root_is_shifted_without_moving_other_bones():
    maps = [()] * 8
    maps[6] = (0, 1)
    frame = bytearray(110)
    fields = [0] * 19
    fields[2], fields[6], fields[7], fields[10], fields[18] = 40, 64, 100, 100, 3
    struct.pack_into("<19H", frame, 0, *fields)
    struct.pack_into("<15f", frame, 40, *range(15))
    frame[100:102] = b"\x80\xc0"
    clip = Animation("rig", 1, 1., (0,)*6, (0,)*6, 4, 30, 0, (), tuple(maps), b"", (0,)*4, b"", (bytes(frame),))
    moved = clip.translate_root(1, (0,0,0), (3., 4., 5.))
    expected = np.arange(15).reshape(5,3)
    expected[[1,3,4]] += [3,4,5]
    np.testing.assert_allclose(struct.unpack_from("<15f", moved.frame_sets[0], 40), expected.ravel())
    constant = clip.translate_root(2, (5., 3., 1.), (-5., 1., 2.))
    assert constant.joint_maps[2] == (2,) and constant.constant_offsets[3] == 16
    assert struct.unpack_from("<3f", constant.constants) == (0., 4., 3.)
    edited = constant.translate_root(2, (0.,)*3, (2.,)*3)
    assert struct.unpack_from("<3f", edited.constants) == (2., 6., 5.)


def _triangle():
    return props.StaticSurface("triangle", "stone", np.array([[0.,0,0],[1.,0,0],[0.,1,0]]),
                               np.array([[0.,0,1]]*3), np.array([[0.,0],[1.,0],[0.,1]]), np.arange(3))


def test_attachments_and_degenerate_geometry(monkeypatch):
    monkeypatch.setattr(props, "load_static_lod0", lambda *_: [_triangle()])
    child = props.Attachment("bar", (1,0,1), (0,90,0), .5)
    parent = props.PropEntry("pillar", "Pillar", "", "static", "a", "pillar", scale=2., attachments=(child,))
    _, (base, bar) = props._load_group_item(SimpleNamespace(find=lambda *_: True), parent)
    np.testing.assert_allclose(base.positions, _triangle().positions*2)
    np.testing.assert_allclose(bar.positions, [[2,0,2], [2,1,2], [1,0,2]], atol=1e-8)
    bar.positions[:] = 0
    with pytest.raises(SourceError, match="non-degenerate"):
        props._filter_render_surfaces([bar])


def test_linear_sky_projection_and_limits(tmp_path, monkeypatch):
    # Longitude wraps at -X and latitude clamps at the poles.
    source = np.zeros((8, 16, 3), dtype=np.float32)
    source[0, :, 0] = source[-1, :, 1] = 1
    source[:, (0, -1), 2] = 1
    faces = dict(props._project_sky(source, 9))
    assert tuple(faces) == bimage.CUBE_FACES
    assert faces["pz"][4,4].tolist() == [188,0,0]
    assert faces["nz"][4,4].tolist() == [0,188,0]
    assert faces["nx"][4,4].tolist() == [0,0,188]
    assert faces["px"][4,4].tolist() == [0,0,0]
    cube = np.full((6,8,8,3), 2., dtype=np.float32)
    assert all((image == 188).all() for _, image in props._project_sky(cube, 8, .5))
    with pytest.raises(SourceError, match="2:1"):
        list(props._project_sky(source[:, :10], 8))
    cube[0,0,0,0] = np.nan
    with pytest.raises(SourceError, match="finite"):
        list(props._project_sky(cube, 8))
    sky = props.Sky("stars", "Stars", "A sky full of stars.", {}, "group", "sky", 8)
    with pytest.raises(SourceError, match="supply"):
        props._emit_sky(tmp_path, sky, {})
    monkeypatch.setattr(props.paths, "home", lambda: tmp_path)
    adapter = SimpleNamespace(open=lambda group: nullcontext(SimpleNamespace(find=lambda *_: None)))
    load = props._sky_source(adapter)
    with pytest.raises(SourceError, match="No mounted sky image"):
        load("group", "sky")
    with pytest.raises(SourceError, match="escapes"):
        load("group", "../../escape")
    folder = tmp_path/"sky-sources/group"
    folder.mkdir(parents=True)
    np.save(folder/"sky.npy", source)
    props._emit_sky(tmp_path, sky, {}, load)
    cooked = bimage.parse((tmp_path/"images/skies/stars_px.bimage").read_bytes())
    assert len(cooked.mips) == 12


def test_sky_sampler_joins_all_twelve_stock_cube_edges():
    h, w = 128, 256
    lat = np.pi * (.5 - (np.arange(h)[:, None] + .5) / h)
    lon = 2 * np.pi * ((np.arange(w)[None, :] + .5) / w - .5)
    xyz = np.stack(np.broadcast_arrays(np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon),
                                       np.sin(lat)), axis=-1)
    faces = dict(props._project_sky(xyz + 2, 64))
    edges = {}
    for face, rgb in faces.items():
        rgb = rgb.astype(int)
        edges.update(zip((face + side for side in "lrtb"), (rgb[:, 0], rgb[:, -1], rgb[0], rgb[-1])))
    # Correspondences from mip zero of the stock Mars and Hell picker skies.
    pairs = [("pxl","pzr",1), ("pxr","nzl",1), ("pxt","pyr",-1), ("pxb","nyr",1),
             ("nxl","nzr",1), ("nxr","pzl",1), ("nxt","pyl",1), ("nxb","nyl",-1),
             ("pyt","nzt",-1), ("pyb","pzt",1), ("nyt","pzb",1), ("nyb","nzb",-1)]
    for a, b, stride in pairs:
        assert np.abs(edges[a] - edges[b][::stride]).max() <= 1, (a, b)


def test_panorama_window_wraps_texture_and_restores_longitude():
    expected = np.arange(4*8*3).reshape(4, 8, 3)
    texture = np.zeros((8, 16, 3))
    texture[2:6, (12 + np.arange(8)) % 16] = np.roll(expected, 2, axis=1)
    window = props.PanoramaWindow(.75, .25, .5, 90)
    assert np.array_equal(window.sample(texture), expected)


def test_ambient_filters_finite_cycles_before_processing_art(tmp_path, monkeypatch):
    decl = Node("", children=[])
    inst = decl.ensure("instances")
    inst.set("num", "1")
    entry = inst.ensure("item[0]")
    entry.set("type", '"PARTICLE_STAGE_EMBEDDED"')
    entry.set("stageIndex", "0")
    stage = Node("", children=[])
    system = stage.ensure("systemProperties")
    system.set("cycles", "1")
    system.ensure("cpuSpawnRate").set("baseValue", "12")
    monkeypatch.setattr(particles, "edit", lambda *_: decl)
    monkeypatch.setattr(particles, "rendering_stages", lambda _: [stage])
    with pytest.raises(ValueError, match="finite emission cycles"):
        particles.ambient(None, tmp_path, "spark", ["burst"], 1.)
    assert not list(tmp_path.iterdir())


def test_composed_pack_with_emitter_and_picker(tmp_path, monkeypatch):
    monkeypatch.setattr(props.paths, "home", lambda: tmp_path)
    faces = {}
    for i, name in enumerate(bimage.CUBE_FACES):
        faces[name] = name+".png"
        Image.new("RGBA", (16,16), (25*i, 50, 144, 255)).save(tmp_path / faces[name])
    manifest = tmp_path / "sample.json"
    doc = dict(id="studio", name="Studio", source_game="test", salt="k8stud01",
               tabs={"lights": "Lights"}, props=[
                   dict(id="pillar", name="Pillar", description="A carved column with a smoldering crown.",
                        resource_group="a", kind="static", source_model="column", particles=["spark"],
                        particle_offset=[0,0,3], attachments=[{"source_model":"band", "offset":[0,0,3]}]),
                   dict(id="fog", name="Fog", description="A bank of mist that swallows the floor.",
                        resource_group="b", kind="fx", particles=["mist"], fx_size=[250,200,150])],
               skyboxes=[dict(id="night", name="Night", description="A moonless sky. Bring a torch.", faces=faces)])
    manifest.write_text(json.dumps(doc))
    spec = props.load_prop_pack(manifest)
    adapter = SimpleNamespace(open=lambda _: nullcontext(SimpleNamespace(find=lambda *_: True)))

    def particle(catalog, stage, name, active, scale, rows, *, continuous_only):
        assert continuous_only
        row = Node("", children=[])
        row.set("type", '"FX_PARTICLE"')
        row.ensure("particleParms").set("declPrt", f'"particles/{name}"')
        rows.append(row)
        return [{"stage": name, "status": "native-particle"}]

    monkeypatch.setattr(particles, "_particle", particle)
    monkeypatch.setattr(props, "load_static_lod0", lambda *_: [_triangle()])
    monkeypatch.setattr(props, "_bake_group_materials", lambda *_: {"stone":"stone"})
    dest = tmp_path / "output"
    salt, receipt = props.emit_prop_pack(adapter, spec, dest, workers=2)
    assert salt == spec.salt
    assert [r["id"] for r in receipt["props"]] == ["pillar", "fog"]
    assert receipt["props"][0]["surfaces"] == 2
    assert json.loads((tmp_path/"output.emit.json").read_text())["salt"] == salt
    picker = json.loads((dest/"editor/toybox.json").read_text())
    assert picker["blocking_materials"]["night"]["category"] == "skyboxes"
    cube = bimage.parse((dest/"images/skies/night_px.bimage").read_bytes())
    assert cube.texture_type == 2 and len(cube.mips) == 18
    props.validate_icon_bimage((dest/"images/icons/night.bimage").read_bytes())
    for name in ("pillar","fog"):
        assert picker["tiles"][name]["fx"] == "effects/"+name
        effect = (dest/f"effects/{name}.decl").read_text()
        assert '"FX_NONE"' in effect and 'looping = true' in effect
        if name == "pillar":
            assert f"z = {3*props.UNITS_PER_METRE:.9g}" in effect
        else:
            assert "offset =" not in effect
    assert 'fxDecl = "effects/pillar"' in (dest/"entities/pillar.decl").read_text()
    assert 'render.play_effect(e, "FX_NONE")' in (dest/"scripts/pillar.lua").read_text()
    entity = parse((dest / "entities/fog.decl").read_text())
    template = parse((dest / "editor/templates/fog.decl").read_text())
    assert entity.scalar("inherit") == '"snapmaps/hazards/ambient_embers"'
    assert entity.scalar("edit", "fxDecl") == '"effects/fog"'
    assert entity.scalar("edit", "startOn") == "true"
    assert template.scalar("inherit") == '"fx/fx_base"'
    clip = entity.find("edit", "clipModelInfo")
    render = template.find("edit", "renderInfo")
    for box in (clip, render):
        assert tuple(float(box.scalar("size", axis)) for axis in "xyz") == (250, 200, 150)
        assert float(box.scalar("offset", "z")) == -75
    assert tuple(render.scalar("arrowSize", axis) for axis in "xyz") == ("0", "0", "1")
    _, _, tiles = prop_icons.load_prop_tiles(manifest, dest)
    assert tiles[0].size[2] == pytest.approx(3*props.UNITS_PER_METRE, abs=.01)
    assert tiles[1].size == (250,200,150) and tiles[1].class_name == "idVolume_ToggleableDamageOverTime"
    assert prop_icons.plan_prop_studio(tiles)["geometry_audit"]["ok"]
    # Dropped particle stages must not replace either half of a previously successful build.
    monkeypatch.setattr(particles, "_particle", lambda *_, **kwargs: [])
    with pytest.raises(ValueError, match="no supported"):
        props.emit_prop_pack(adapter, spec, dest)
    assert json.loads((dest/"editor/toybox.json").read_text()) == picker
    assert json.loads((tmp_path/"output.emit.json").read_text())["props"][0]["surfaces"] == 2


def test_duplicate_group_outputs_must_agree(tmp_path):
    stage, group = tmp_path/"stage", tmp_path/"group"
    for folder in (stage, group):
        folder.mkdir()
        (folder/"shared.decl").write_text("a")
    props._merge_group(stage, group)
    (group/"shared.decl").write_text("b")
    with pytest.raises(SourceError, match="different content"):
        props._merge_group(stage, group)


def test_studio_uses_uncapped_first_pose_from_matching_build(tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps(dict(id="test", name="Test", salt="b01trial", source_game="test",
        props=[dict(id="loop", kind="animated", resource_group="test", source_model="test", name="Loop",
                    description="A long ribbon twists in the air.",
                    animations=[dict(id="rest", label="Rest", source_anim="rest")])])))
    sidecar = tmp_path / "mod.emit.json"
    row = dict(id="loop", poses=[dict(id="rest",low=[-200,-100,-900],high=[400,100,4100])])
    for salt in ("b01trial", "other000"):
        sidecar.write_text(json.dumps(dict(id="test", salt=salt, props=[row])))
        _, _, (tile,) = prop_icons.load_prop_tiles(manifest, tmp_path/"mod")
        if salt == "b01trial":
            assert tile.size == (600,200,5000) and tile.offset == (100,0,-900)
        else:
            assert tile.size_source == "manifest default"


@pytest.mark.parametrize("change", [{"particles":"mist"}, {"fx_size":[1,2,-3]},
                                    {"description":"A glowing mesh."}, {"scale":0}])
def test_manifest_rejects_invalid_emitter(tmp_path, change):
    manifest = tmp_path / "manifest.json"
    row = dict(id="mist", name="Mist", kind="fx", description="A soft haze clings to the floor.",
               resource_group="a", particles=["test"])
    manifest.write_text(json.dumps(dict(id="test", name="Test", source_game="test", props=[row | change])))
    with pytest.raises(SourceError):
        props.load_prop_pack(manifest)


def test_end_on_gizmo_is_not_reused_from_png_or_bimage(tmp_path):
    y, x = np.indices((256, 256))
    mask = ((x-128)/110)**2 + ((y-128)/91)**2 < 1
    pixels = np.zeros((256, 256, 4), dtype=np.uint8)
    pixels[mask] = (18, 225, 250, 255)
    image = Image.fromarray(pixels)
    (tmp_path/"png").mkdir()
    image.save(tmp_path/"png"/"new.png")
    (tmp_path/"old.bimage").write_bytes(prop_icons.encode_icon_bimage(image))
    assert props._load_icon_bimage(tmp_path, "new") is None
    assert props._load_icon_bimage(tmp_path, "old") is None
    pixels[mask, 3] = 96
    Image.fromarray(pixels).save(tmp_path / "png" / "faded.png")
    assert props._load_icon_bimage(tmp_path, "faded", translucent=True) is None
