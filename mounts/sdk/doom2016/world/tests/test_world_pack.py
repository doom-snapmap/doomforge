"""Offline room controls and the installed, emitted pack integration gates."""
from dataclasses import FrozenInstanceError
import json
from pathlib import Path

import numpy as np
import pytest

from mounts.sdk.audit import world as audit
from mounts.sdk.core import paths, sources
from mounts.sdk.core.world import Frame, Surface
from mounts.sdk.core.world_geometry import clip
from mounts.sdk.doom2016.world import graphics, lighting, pack, scripts
from mounts.doom3.doom3 import world as importer
from mounts.sdk.emit import room, worlds
from mounts.sdk.local_paths import sdk_lua
from mounts.sdk.sim.runner import run_mod_sim


@pytest.fixture(scope="module")
def modern():
    return room.build(json.loads((worlds.ROOT/"modern/package.json").read_text()))


def test_frame_requires_volume_and_frozen_coordinates():
    with pytest.raises(ValueError):
        Frame((0,0,0,128,128,0))
    with pytest.raises(FrozenInstanceError):
        Frame((0,0,0,128,128,128)).scale = 2


def test_clip_preserves_winding_uv_and_discrete_membership():
    src = np.array([[[-2,0,0,0,8],[2,0,0,1,16],[2,4,0,1,16]]],float)
    tri = clip(src,(0,-1,-1,3,6,1),discrete=slice(4,None))
    assert len(tri)==2 and set(tri[:,:,4].flat)<={8,16}
    assert np.allclose(tri[:,:,3],(tri[:,:,0]+2)/4)
    assert np.all(np.cross(tri[:,1,:3]-tri[:,0,:3],tri[:,2,:3]-tri[:,0,:3])[:,2]>0)


def test_invalid_model_indices_rejected():
    with pytest.raises(ValueError):
        Surface("bad",np.zeros((3,3)),np.zeros((3,2)),np.array([[0,1,-1]]))


def test_proc_rejects_duplicate_dynamic_models():
    with pytest.raises(ValueError,match="Duplicate"):
        importer.parse_proc('mapProcFile003 model { "door" 0 } model { "door" 0 }')


def test_collision_source_revision():
    with pytest.raises(ValueError, match="CM"):
        importer.parse_cm('CM "0.99"')


def test_modern_openings_and_approaches(modern):
    assert len(modern.portals)==4 and len(modern.collision.flight)==1
    for door in modern.portals:
        lo,hi = np.array(door.bounds).reshape(2,3)
        assert sorted((hi-lo).tolist())==[0,256,512]
        assert np.dot(door.normal,lo)==1280
    assert {b.kind for b in modern.behaviors}=={"elevator","jump_pad","interactable"}


def test_bc6h_all_faces_and_mip_sizes(modern):
    data = lighting.probe_image(modern,modern.probes[0])
    audit._probe(data,False)
    for broken in (data[:-1],data+b"x",data[:62]+b"\0"+data[63:]):
        with pytest.raises(ValueError):
            audit._probe(broken,False)


def test_cubemap_directions_and_sh_condon_shortley_signs():
    faces = list(lighting.directions(8))
    assert len(faces) == 6
    # Verify Khronos samplerCube edge seams match across (+X,-X,+Y,-Y) <-> +Z (face 4).
    assert np.allclose(faces[0][:, 0], faces[4][:, -1], atol=.2)
    assert np.allclose(faces[1][:, -1], faces[4][:, 0], atol=.2)
    assert np.allclose(faces[2][-1, :], faces[4][0, :], atol=.2)
    assert np.allclose(faces[3][0, :], faces[4][-1, :], atol=.2)
    # APPLY_IRRADIANCE_CONTRIBUTION evaluates shc0 - ny*shc1 + nz*shc2 - nx*shc3.
    b = lighting._basis(np.array([[[1., 0., 0.], [0., 1., 0.], [0., 0., 1.]]]))[0]
    assert b[0, 3] < 0 and b[1, 1] < 0 and b[2, 2] > 0


def test_vt_planes_preserve_rgb_specular_and_full_ao():
    from mounts.sdk.core.world import Look
    look = Look("neutral_metal",
                np.full((4,4,4),(140,130,120,255),"u1"),
                np.full((4,4,3),(128,128,255),"u1"),
                np.full((4,4,3),(180,170,160),"u1"),
                gloss=.5)
    planes, _ = graphics._planes(look)
    assert (planes[1,:,:,:3] == (180,170,160)).all()
    assert (planes[2,:,:,1] == 255).all()


def test_cutout_and_alpha_blend_materials_and_twosided_draws(tmp_path):
    from dataclasses import replace
    from mounts.sdk.core.world import Collision, Look, World
    quad_pos = np.array([[0., 0., 0.], [16., 0., 0.], [16., 16., 0.], [0., 16., 0.]], dtype=np.float32)
    quad_uv = np.array([[0., 0.], [1., 0.], [1., 1.], [0., 1.]], dtype=np.float32)
    quad_faces = np.array([[0, 2, 1], [0, 3, 2]], dtype=np.int32)
    quad_nrm = np.tile([[0., 0., 1.]], (4, 1)).astype(np.float32)
    quad_col = np.full((4, 4), (255, 255, 255, 64), dtype="u1")

    cutout_rgba = np.zeros((8, 8, 4), dtype="u1")
    cutout_rgba[:4, :, :] = (40, 90, 35, 255)
    chalk_rgba = np.zeros((8, 8, 4), dtype="u1")
    chalk_rgba[2:6, 2:6, :] = (210, 210, 210, 130)
    flat_n = np.full((8, 8, 3), (128, 128, 255), dtype="u1")
    flat_s = np.zeros((8, 8, 3), dtype="u1")

    looks = (
        Look("foliage_card", cutout_rgba, flat_n, flat_s, cutout=True, blend="opaque", twosided=True),
        Look("wall_chalk", chalk_rgba, flat_n, flat_s, glow=np.ones((8, 8, 3), dtype="f"),
             cutout=False, blend="alpha", twosided=False),
    )
    surfs = (
        Surface("foliage_card", quad_pos, quad_uv, quad_faces, quad_nrm),
        Surface("wall_chalk", quad_pos, quad_uv, quad_faces, quad_nrm, colors=quad_col),
    )
    scene = World(Frame((-32, -32, -32, 64, 64, 64)), surfs, Collision.classify(quad_pos[quad_faces[:, ::-1]]), looks)
    unit = pack.Unit(tmp_path, "room", "12345678", "test_vt", False)
    names = graphics.materials(unit, scene, 1)

    # Cutout Look emits derived world outsidetrans + covermap into VT; alpha Look emits basicblend without VT pages.
    assert len(unit.stats["vt"]["rows"]) == 1
    assert unit.stats["vt"]["rows"][0]["kind"] == "cutout"
    cut_decl = (tmp_path / "materials/room/surface_000.decl").read_text(encoding="utf8")
    assert 'ambientprogram\t"snapmapplus/world/outsidetrans"' in cut_decl
    assert "zprepassprogram\tprezdrawalpha" in cut_decl
    assert "shadowprogram\tshadowvmtrtrans" in cut_decl
    assert 'covermap\t"images/room/surface_000.tga"' in cut_decl
    chalk_decl = (tmp_path / "materials/room/surface_001.decl").read_text(encoding="utf8")
    assert "stageprogram\tbasicblend" in chalk_decl
    assert 'transmap\t"images/room/surface_001.tga"' in chalk_decl

    # Two-sided cutout surface duplicates backfaces (4 triangles); alpha decal forces vertex.color.w = 255.
    blob = graphics.model(surfs, names, looks, scene)
    refs = set()
    parsed = audit._model(blob, refs, False)
    assert parsed["triangles"] == 6
    chalk_draw = next(graphics._draws(replace(surfs[1]), names, looks[1], scene))
    assert all(v[31] == 255 for v in chalk_draw.vertices)


def test_opaque_world_material_and_irradiance_roundtrip(tmp_path):
    from mounts.sdk.core.world import Collision, Look, World
    samples = np.array([[0.008, 0.011, 0.015], [0.095, 0.105, 0.118], [1.4, 1.8, 2.4]], dtype=np.float32)
    packed = graphics._encode_irradiance(samples)
    rgb = packed[:, :3].astype(np.float32) / 255.0
    a = packed[:, 3:4].astype(np.float32) / 255.0
    decoded = (rgb * rgb) * (a * a * 4.0)
    assert np.allclose(decoded, samples, rtol=0.03, atol=1.e-4)

    pos = np.array([[0., 0., 0.], [16., 0., 0.], [16., 16., 0.]], dtype=np.float32)
    uv = np.array([[0., 0.], [1., 0.], [0., 1.]], dtype=np.float32)
    faces = np.array([[0, 2, 1]], dtype=np.int32)
    look = Look("bunker_concrete", np.full((8, 8, 4), (120, 120, 124, 255), "u1"),
                np.full((8, 8, 3), (128, 128, 255), "u1"), np.full((8, 8, 3), 24, "u1"))
    surf = Surface("bunker_concrete", pos, uv, faces, irradiance=samples)
    scene = World(Frame((-32, -32, -32, 64, 64, 64)), (surf,), Collision.classify(pos[faces[:, ::-1]]), (look,))
    unit = pack.Unit(tmp_path, "bunker", "12345678", "test_vt", False)
    graphics.materials(unit, scene, 1)
    assert unit.stats["vt"]["rows"][0]["kind"] == "world"
    decl = (tmp_path / "materials/bunker/surface_000.decl").read_text(encoding="utf8")
    assert 'ambientprogram\t"snapmapplus/world/outside"' in decl
    assert "zprepassprogram\tprezdrawstatic" in decl
    assert "shadowprogram\tshadowvmtrstatic" in decl
    assert "type layered" not in decl


def test_uncompressed_rgba8_sky_and_clamped_cutout_borders(tmp_path):
    from mounts.sdk.core.world import Collision, Look, Sky, World
    from mounts.sdk.doom2016.image import bimage
    quad_pos = np.array([[0., 0., 0.], [16., 0., 0.], [16., 16., 0.], [0., 16., 0.]], dtype=np.float32)
    quad_uv = np.array([[0., 0.], [1., 0.], [1., 1.], [0., 1.]], dtype=np.float32)
    quad_faces = np.array([[0, 2, 1], [0, 3, 2]], dtype=np.int32)
    rgba = np.full((16, 16, 4), (40, 80, 40, 255), dtype="u1")
    look = Look("clamped_tree", rgba, np.full((16, 16, 3), (128, 128, 255), "u1"),
                np.zeros((16, 16, 3), "u1"), cutout=True, clamp_u=True, clamp_v=True)
    planes, _ = graphics._planes(look)
    assert (planes[2, :2, :, 2] == 0).all() and (planes[2, -2:, :, 2] == 0).all()
    assert (planes[2, :, :2, 2] == 0).all() and (planes[2, :, -2:, 2] == 0).all()
    assert (planes[2, 4:12, 4:12, 2] == 255).all()
    sky_faces = {f: np.full((16, 16, 4), (20 + i, 26 + i, 36 + i, 255), dtype="u1")
                 for i, f in enumerate(bimage.CUBE_FACES)}
    scene = World(Frame((-32, -32, -32, 64, 64, 64)),
                  (Surface("clamped_tree", quad_pos, quad_uv, quad_faces),),
                  Collision.classify(quad_pos[quad_faces[:, ::-1]]),
                  (look,), sky=Sky("night_sky", sky_faces))
    unit = pack.Unit(tmp_path, "skyroom", "12345678", "test_vt", False)
    graphics.materials(unit, scene, 2)
    parsed_sky = bimage.parse((tmp_path / "images/skyroom/sky.bimage").read_bytes())
    assert parsed_sky.fmt == bimage.FMT_RGBA8 and parsed_sky.texture_type == bimage.TEXTURE_TYPE_CUBIC
    draw = next(graphics._draws(scene.surfaces[0], {"clamped_tree": "mods/12345678/skyroom/surface_000"}, look, scene))
    uv_packed = np.array([np.frombuffer(v[12:20], dtype=">f4") for v in draw.vertices])
    assert uv_packed.min() >= 2.0 / 16.0 - 1.e-6 and uv_packed.max() <= 1.0 - 2.0 / 16.0 + 1.e-6


def test_spotlight_and_emitter_decls(tmp_path):
    from mounts.sdk.core.world import Anchor, Collision, Emitter, Light, World
    from mounts.sdk.doom2016.world import decls
    quad_pos = np.array([[0., 0., 0.], [16., 0., 0.], [16., 16., 0.]], dtype=np.float32)
    quad_uv = np.array([[0., 0.], [1., 0.], [0., 1.]], dtype=np.float32)
    quad_faces = np.array([[0, 2, 1]], dtype=np.int32)
    spot = Light("ceiling_spot", (0., 0., 128.), (400., 400., 400.), (1., .95, .85),
                 shadows=True, projection=((0., 0., -400.), (200., 0., 0.), (0., -200., 0.)),
                 intensity=2.4, material="lights/fire_light_01")
    em = Emitter("barrel_fire", (8., 8., 16.), "particles/spot_room/fx_fire")
    scene = World(Frame((-64, -64, -16, 64, 64, 160)),
                  (Surface("_default", quad_pos, quad_uv, quad_faces),),
                  Collision.classify(quad_pos[quad_faces[:, ::-1]]),
                  lights=(spot,), emitters=(em,), anchors=(Anchor("start", (0., 0., 2.), 0.),))
    unit = pack.Unit(tmp_path, "spot_room", "12345678", "test_vt", False)
    rows = decls._entities(unit, scene, {})
    spot_row = next(r for r in rows if r["name"] == "ceiling_spot")
    parsed = audit._tree(audit.parse(spot_row["text"]))
    assert parsed["inherit"] == "snapmaps/light/dynamic_spot"
    edit = parsed["edit"]
    assert edit["castShadows"] is True and edit["staticLight"] is False and "noShadows" not in edit
    assert edit["spotLight"]["lightTarget"]["z"] == -400
    assert edit["lightIntensity"] == 2.4 and edit["lightMaterial"] == "lights/fire_light_01"
    em_row = next(r for r in rows if r["name"] == "barrel_fire")
    em_parsed = audit._tree(audit.parse(em_row["text"]))
    assert em_parsed["inherit"] == "snapmaps/func/snap_emitter"
    assert em_parsed["edit"]["particleSystem"] == "particles/spot_room/fx_fire"


def test_compiled_fog_emits_module_environment_decl_and_unpremultiplies_chalk(tmp_path):
    from mounts.sdk.core.world import Anchor, Collision, Fog, World
    from mounts.sdk.doom2016.world import decls
    quad_pos = np.array([[-64., -64., 0.], [64., -64., 0.], [64., 64., 0.], [-64., 64., 0.]], dtype=np.float32)
    quad_uv = np.array([[0., 0.], [1., 0.], [1., 1.], [0., 1.]], dtype=np.float32)
    quad_faces = np.array([[0, 2, 1], [0, 3, 2]], dtype=np.int32)
    fog = Fog(color=(0.218, 0.224, 0.238), start=247.5, end=1940.0, scale=0.00018,
              height_start=112.5, height_falloff=1.0 / 300.0, density=0.0008, max_opacity=0.88)
    scene = World(Frame((-96, -96, -16, 96, 96, 160)),
                  (Surface("_default", quad_pos, quad_uv, quad_faces),),
                  Collision.classify(quad_pos[quad_faces[:, ::-1]]),
                  fog=fog, anchors=(Anchor("start", (0., 0., 2.), 0.),))
    unit = pack.Unit(tmp_path, "fog_room", "12345678", "test_vt", False)
    unit.write(unit.palette, graphics.model(scene.surfaces, {}))
    unit.write("map-modules/fog_room/_combo/world.bcm", b"BCM8")
    decls.write(unit, scene, {})
    assert "environments/fog_room.decl" in unit.files
    env_text = (tmp_path / "environments/fog_room.decl").read_text(encoding="utf8")
    assert "maxViewDistance\t\t\t60000" in env_text
    assert "fogMaxOpacity\t\t\t0.880" in env_text
    assert "fogDensity\t\t\t0.000800" in env_text
    assert "fogHeightFalloff\t\t\t0.175000" in env_text
    mod_decl = audit._tree(audit.parse((tmp_path / "map-modules/fog_room.decl").read_text(encoding="utf8")))
    assert mod_decl["edit"]["module"]["environment"] == "environments/fog_room"

    # Multi-channel BCM8 keeps bullet-blocking solids (0x01) separate from shoot-through actor clips (0x18).
    from mounts.sdk.audit.world_fields import check_collision
    from mounts.sdk.doom2016.world import collision
    solid_tri = np.array([[[-32., -32., 0.], [32., -32., 0.], [32., 32., 0.]]], dtype=np.float32)
    railing_clip = np.array([[[0., -16., 0.], [0., 16., 0.], [0., 16., 42.]]], dtype=np.float32)
    nav_clip = np.array([[[16., -16., 0.], [16., 16., 0.], [16., 16., 42.]]], dtype=np.float32)
    bcm = collision.encode(solid_tri, actor_clips=railing_clip, nav_clips=nav_clip)
    rep = check_collision(bcm)
    assert rep["contents"] == 0x19
    assert len(collision.triangles(bcm, contents=0x01)) == 1
    assert len(collision.triangles(bcm, contents=0x08)) == 1
    assert len(collision.triangles(bcm, contents=0x10)) == 2

    # Premultiplied chalk RGB (~90 with alpha ~90) un-premultiplies toward crisp white while zero-alpha stays 0.
    premult = np.zeros((4, 4, 4), dtype=np.uint8)
    premult[1:3, 1:3] = (92, 90, 88, 92)
    restored = graphics._prepare_unlit_alpha(premult)
    assert restored[1, 1, 0] >= 245 and restored[1, 1, 3] > 120
    assert restored[0, 0, 3] == 0 and restored[0, 0, 0] == 0


def test_exact_doorway_clearance_and_baked_ledge_and_window_traversals():
    from mounts.sdk.audit.world_nav import check_nav
    from mounts.sdk.core.world_geometry import box_surfaces, traces
    from mounts.sdk.doom2016.world import navigation

    def solid_box(b):
        return traces(box_surfaces("clip", b))

    # 1. A 103.5-unit doorway passes a 96-unit monster96 hull without pinching shut.
    floor_door = solid_box((-320, -256, -16, 320, 256, 0))
    wall_left = solid_box((-16, -256, 0, 16, -51.75, 220))
    wall_right = solid_box((-16, 51.75, 0, 16, 256, 220))
    solids_door = np.concatenate((floor_door, wall_left, wall_right))
    floors_door = solids_door[np.cross(solids_door[:, 1] - solids_door[:, 0],
                                       solids_door[:, 2] - solids_door[:, 0])[:, 2] > 0]
    nav96 = navigation.encode(96, (-320, -256, -16, 320, 256, 256), (), floors_door, solids_door)
    rep96 = check_nav(nav96, 96)
    assert rep96["clusters"] == 1 and rep96["areas"] >= 3

    # 2. A 128-unit raised ledge and a 56-unit waist-high window sill both emit reciprocated baked traversals.
    yard_floor = solid_box((-400, -256, -16, -16, 256, 0))
    room_floor = solid_box((16, -256, -16, 400, 256, 0))
    ledge_box = np.concatenate((solid_box((160, -160, -16, 384, 160, 128)),
                                solid_box((160, -160, 48, 384, 160, 80))))
    # Window wall at x in [-16, 16]: solid flanking pillars, 56u sandbag sill, open 88u window up to z=144 lintel.
    pillar_s = solid_box((-16, -256, 0, 16, -64, 240))
    pillar_n = solid_box((-16, 64, 0, 16, 256, 240))
    sill = solid_box((-16, -64, 0, 16, 64, 56))
    lintel = solid_box((-16, -64, 144, 16, 64, 240))
    solids = np.concatenate((yard_floor, room_floor, ledge_box, pillar_s, pillar_n, sill, lintel))
    up = np.cross(solids[:, 1] - solids[:, 0], solids[:, 2] - solids[:, 0])[:, 2] > 0
    nav48 = navigation.encode(48, (-416, -272, -16, 416, 272, 320), (), solids[up], solids)
    rep48 = check_nav(nav48, 48)
    assert rep48["traversals"] >= 20
    assert rep48["clusters"] == 1


def test_patched_model_includes_secondary_material(modern):
    from dataclasses import replace
    data = graphics.model([replace(modern.surfaces[0], patches=("coating",))],{})
    refs = set()
    assert audit._model(data,refs,False)["triangles"]==2
    assert refs=={"panels","coating"}
    with pytest.raises(ValueError):
        audit._model(data[:-1],set(),False)


def test_scripts_reject_nonfinite_numbers_and_bad_feature_names(modern):
    from mounts.sdk.core.world import Behavior
    with pytest.raises(ValueError):
        scripts.lua(float("nan"))
    with pytest.raises(ValueError):
        scripts.entry("key",[Behavior("not.code","key",{})],(0,0,0),"b",modern.anchors[0])


def test_request_ownership_cannot_overlap():
    row = dict(files={"a":dict(request="duplicate")},resources=[],stats={})
    plan = dict(modules=dict(a=row,b=row))
    with pytest.raises(ValueError, match="Multiple owners"):
        pack.select(plan,["a","b"])
    assert len(pack.select(plan,["a","a"])[0])==1


def test_reject_unreviewed_stock_operation():
    record = dict(source="doom2016-stock",recipe={"map":"maps/game/mp/different"})
    with pytest.raises(ValueError,match="Unrecognized"):
        worlds.checked_recipe("basin",record)
    with pytest.raises(ValueError,match="Invalid"):
        worlds.checked_recipe("../escape",record)


def test_sidecar_restore_and_legacy_release(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from mounts.sdk.doom2016.modfolder.module_sources import has_sources, read_sources

    key = "basin"
    folder = tmp_path / "map-modules"
    folder.mkdir()
    meta = {"name": "Basin", "snapmap-plus": {"format": 2, "salt": "basin123"}}
    descriptor = tmp_path / "mod.json"
    descriptor.write_text(json.dumps(meta))
    recipe = json.loads((worlds.ROOT / key / "package.json").read_text(encoding="utf8"))
    files = {"map-modules/basin.decl": {"mode": "derived", "sha256": "a" * 64}}
    record = dict(source="doom2016-stock", recipe=recipe, resources=[], files=files)
    sidecar = folder / "basin.source.json"
    (folder / "basin.decl").write_bytes(pack.module_source(recipe, key))
    sidecar.write_text(json.dumps(record))
    assert has_sources(tmp_path)
    legacy = dict(meta, module_sources={"format": 1, "modules": {key: record}})
    assert read_sources(tmp_path) == legacy
    assert json.loads(descriptor.read_text()) == meta
    monkeypatch.setattr(paths, "work_directory", lambda: nullcontext(tmp_path))
    monkeypatch.setattr(sources, "source", lambda _name: SimpleNamespace(
        read_world=lambda spec, unit: SimpleNamespace(resources=[])))
    monkeypatch.setattr(pack.Unit, "compile", lambda unit, scene, idx: unit.files.update(files))
    assert worlds.restore_local(tmp_path, key) == worlds.restore_local(legacy, key) == files
    descriptor.write_text(json.dumps(legacy))
    with pytest.raises(ValueError, match=r"mod.json.*map-modules/basin.source.json"):
        read_sources(tmp_path)
    for invalid in (True, 1.2):
        descriptor.write_text(json.dumps(dict(meta, module_sources={"format": invalid, "modules": {}})))
        with pytest.raises(ValueError, match="format 1"):
            read_sources(tmp_path)
    descriptor.write_text(json.dumps(meta))
    sidecar.write_text("{}")
    with pytest.raises(ValueError, match="resources"):
        read_sources(tmp_path)
    record["files"] = {"map-modules/basin.decl": {"mode": "derived", "sha256": "b" * 64}}
    sidecar.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="Derivative mismatch"):
        worlds.restore_local(tmp_path, key)


def test_missing_plan_is_not_a_pass(tmp_path):
    (tmp_path/"mod.json").write_text('{"module_sources":{}}')
    assert not audit.audit_world(tmp_path)["ok"]
    assert not run_mod_sim(tmp_path).ok


def test_installed_room_needs_matching_receipt_and_exact_compiled_body(tmp_path, monkeypatch):
    from hashlib import sha256
    from mounts.sdk.doom2016.modfolder import modjson
    from mounts.sdk.doom2016.modfolder.module_sources import materialized, read_plan

    monkeypatch.setattr(paths, "primary_home", lambda: tmp_path)
    folder = tmp_path / "install" / "test-world"
    key, salt = "basin", "basin123"
    recipe = json.loads((worlds.ROOT / key / "package.json").read_text(encoding="utf8"))
    target = folder / "map-modules/basin.decl"
    target.parent.mkdir(parents=True)
    target.write_bytes(pack.module_source(recipe, key))
    files = {"map-modules/basin.decl": {"mode": "derived", "size": 4, "sha256": sha256(b"body").hexdigest()}}
    record = dict(source="doom2016-stock", recipe=recipe, resources=[], files=files)
    sources = {"format": 1, "modules": {key: record}}
    modjson.write_sources(folder, {"name": "Rooms", "module_sources": sources}, salt)
    assert json.loads((folder / "map-modules/basin.source.json").read_bytes()) == record
    assert modjson.read_existing(folder) == {"name": "Rooms", "snapmap-plus": {"salt": salt}}
    meta = modjson.read_sources(folder)
    assert meta["module_sources"] == sources
    plan = dict(format=1, salt=salt, family="test-world", modules={key: dict(record, stats={})})
    report = paths.mods(folder.name).with_suffix(".emit.json")
    report.parent.mkdir()
    report.write_text(json.dumps(plan))
    assert read_plan(folder, meta) == plan
    assert not materialized(folder, key, record)
    target.write_bytes(b"body")
    assert materialized(folder, key, record)
    target.write_bytes(b"edit")
    with pytest.raises(ValueError, match="Wrong stock module source"):
        materialized(folder, key, record)
    report.write_text(json.dumps(dict(plan, salt="wrong123")))
    with pytest.raises(ValueError, match="wrong identity"):
        read_plan(folder, meta)
    report.write_text(json.dumps(plan))
    meta["module_sources"]["modules"][key]["files"].clear()
    with pytest.raises(ValueError, match="inventory"):
        read_plan(folder, meta)


def test_unowned_stock_payload_is_not_a_valid_unit(tmp_path):
    folder = tmp_path/"editor"
    folder.mkdir()
    (folder/"strings.json").write_text('{"room_x":"A"}')
    (folder/"toybox.json").write_text('{"modules":{"map-modules/x":{"title":"A","description":"B","tab":"T","order":0}}}')
    meta = {"name":"T","snapmap-plus":{"salt":"12345678"},"module_sources":{"format":1,"modules":{}}}
    plan = dict(format=1,salt="12345678",modules=dict(x=dict(source="room",files={},stats={},
                recipe=dict(title="A",description="B"))))
    (tmp_path/"mod.json").write_text(json.dumps(meta))
    audit._inventory(tmp_path,plan,meta)
    (tmp_path/"extra.bcm").write_bytes(b"extra")
    with pytest.raises(ValueError,match="unowned"):
        audit._inventory(tmp_path,plan,meta)


@pytest.mark.mounted
def test_mounted_d3_area_graph_and_trace():
    from mounts.doom3.doom3.read import Mount
    from mounts.sdk.core.sources import SourceError
    try:
        install = sources.source("doom3").locate()
    except SourceError as e:
        pytest.skip(str(e))
    with Mount(install) as mount:
        models, graph = importer.parse_proc(mount.text("maps/game/mp/d3dm1.proc"))
        cm = importer.parse_cm(mount.text("maps/game/mp/d3dm1.cm"))
    assert len(graph.slots)==32 and len(graph.portals)==36
    assert sum(map(len,models.values()))==1165
    assert sum(len(models[f"_area{i}"]) for i in range(32))==776
    assert models["_area31"]==()  # The last acoustic cell has no render draws.
    assert models["func_plat_1"] and len(cm["worldMap"][1])>1000


@pytest.fixture(scope="module")
def emitted():
    folder = paths.mods("custom-worlds")
    if not (folder/"mod.json").exists():
        pytest.skip("emit custom-worlds first")
    return folder


@pytest.mark.mounted
def test_installed_pack_and_all_slices(emitted):
    report = audit.audit_world(emitted)
    assert report["ok"], report["findings"]
    assert report["slices"]==32
    rooms = report["modules"]
    assert set(rooms)=={"modern","basin","foundry_arena","d3dm1","nacht"}
    assert rooms["basin"]["aliases"]>55 and rooms["foundry_arena"]["derived"]>=10
    assert rooms["d3dm1"]["samples"]>0 and rooms["d3dm1"]["sound"]["portals"]==36
    assert all(r["joins"]==16 for r in rooms["modern"]["nav"].values())
    assert all(row["floor"]["floor_pick_rays"]>0 for row in rooms.values())


@pytest.mark.mounted
@pytest.mark.parametrize("key",["foundry_arena","basin"])
def test_local_rebuild_from_published_descriptor(emitted,key):
    rows = worlds.restore_local(emitted,key)
    assert all(row["mode"] in ("derived","stock") for row in rows.values())
    assert rows[f"map-modules/{key}.decl"]["mode"]=="derived"


@pytest.mark.mounted
def test_headless_world_sdk(emitted):
    sdk = sdk_lua()
    if not sdk or "function M.register_module" not in (Path(sdk)/"world.lua").read_text(encoding="utf8"):
        pytest.skip("requires the module-capable product SDK")
    sim = run_mod_sim(emitted)
    assert sim.ok, (sim.payload.get("mod"),sim.stderr)
    results = sim.payload["mod"]["results"]
    assert len(results)==5
    for row in results:
        assert sorted(item["rotation"] for item in row["matrix"])==sorted(list(range(8))*2)
    assert sim.elapsed_s<1
