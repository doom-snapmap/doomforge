"""Retail PC T4 world witnesses and negative stream controls."""
from collections import defaultdict
from dataclasses import replace
import json
import struct

import numpy as np
import pytest

from mounts.sdk.audit.world_fields import check_collision, check_sound
from mounts.cod_waw.codwaw import world as adapter
from mounts.cod_waw.codwaw import world_geometry as geometry
from mounts.cod_waw.codwaw import world_material
from mounts.cod_waw.codwaw.exports import zone_exports
from mounts.cod_waw.codwaw.read import fastfile, world_ff
from mounts.cod_waw.codwaw.read.iwd import IwdMount
from mounts.cod_waw.codwaw.read.iwi import parse_iwi, parse_iwi_cubemap
from mounts.cod_waw.codwaw.source import SOURCE
from mounts.sdk.core import paths
from mounts.sdk.core.world import Surface
from mounts.sdk.core.sources import SourceError
from mounts.sdk.doom2016.sound import bank_check
from mounts.sdk.doom2016.vt import mega2
from mounts.sdk.doom2016.world import acoustic, collision, graphics, navigation
from mounts.sdk.emit.worlds import ROOT
from mounts.sdk.doom2016.world.aas import augment, codec


def test_cube_deinterleaves_reversed_mips():
    # 2x2 BGR, six faces. The tail is a complete set of 1x1 faces.
    data = struct.pack("<4sBB3H4I", b"IWi\x06", 2, 4, 2, 2, 1, 118, 46, 46, 46)
    data += b"".join(bytes([face, 20, level])*level for level in (1, 4) for face in range(6))
    cube = parse_iwi_cubemap(data)
    assert tuple(cube) == ("px", "nx", "py", "ny", "pz", "nz")
    for i, face in enumerate(cube.values()):
        assert face.rgba().getpixel((1, 1)) == (4, 20, i, 255)
        assert face.rgba(1).getpixel((0, 0)) == (1, 20, i, 255)
    with pytest.raises(ValueError):
        parse_iwi(data)
    with pytest.raises(ValueError):
        parse_iwi_cubemap(data[:-1])


def test_material_blends_use_independent_uvs_and_corner_weights():
    def layer(color):
        return np.array([color], "u1"), np.full((1, 1, 2), 128, "u1"), np.zeros((1, 1, 4), "u1")

    images = [layer([[0, 0, 200, 255]]), layer([[255, 0, 0, 255], [0, 200, 0, 128]])]
    corners = np.tile(np.array([.25, .5, .75, .5, 1, .5, 1, 1], "f"), (3, 1))
    atlas = world_material._paint(images, corners, (8, 8))
    assert (atlas[:, :, :4] == [0, 50, 150, 255]).all()
    corners[:, 5] = 0
    assert (world_material._paint(images, corners, (8, 8))[:, :, :4] == [0, 0, 200, 255]).all()


def test_remapped_charts_keep_authored_tangent_frame():
    s = Surface("chart", np.array([[0, 0, 0], [0, 1, 0], [1, 0, 0]], "f"),
                np.array([[0, 0], [1, 0], [0, 1]], "f"), np.array([[0, 1, 2]]),
                np.tile([0., 0., 1.], (3, 1)), np.tile([1., 0., 0.], (3, 1)),
                tangent_signs=np.array([-1, 1, -1]))
    draw, = graphics._draws(s, {})
    assert [list(draw.vertices[i][24:28]) for i in draw.indices] == [
        [255, 128, 128, 0], [255, 128, 128, 255], [255, 128, 128, 0]]


def test_pointer_slots_require_alignment_and_extent():
    base = 0x80000101
    assert world_ff._slots([base+16, base], 3, 8, "test", base).tolist() == [2, 0]
    for bad in (base-1, base+1, base+24, 0xfffffffe, 0xffffffff):
        with pytest.raises(ValueError, match="test"):
            world_ff._slots([bad], 3, 8, "test", base)


@pytest.fixture(scope="module")
def install():
    try:
        return SOURCE.locate()
    except SourceError as error:
        pytest.skip(str(error))


@pytest.fixture(scope="module", params=["nazi_zombie_prototype", "mp_dome"])
def level(request, install):
    zone = install/"zone"/"english"/(request.param+".ff")
    return world_ff.read_world(install, zone)


@pytest.mark.mounted
def test_retail_map_tables_and_corners(level):
    g, c = level.gfx, level.clip
    counts = (c.kind, len(g.vertices), len(g.indices), len(g.surfaces), len(g.draws), len(g.models),
              len(c.triangles), len(c.brushes), len(c.props), len(level.lights))
    if level.name == "mp_dome":
        assert counts == (12, 321384, 653130, 8724, 395, 63, 64241, 7323, 372, 10)
        assert g.names[g.draws[0]["model"]] == "static_berlin_sandbags_lego_mdl"
        assert set(g.materials[i] for i in g.sky_surfaces) == {"wc/sky_berlin3"}
    else:
        assert counts == (11, 91002, 203895, 3741, 1506, 145, 19500, 2715, 977, 21)
        assert g.names[g.draws[0]["model"]] == "static_peleliu_shelves_ammo"
        assert set(g.materials[i] for i in g.sky_surfaces) == {"wc/sky_mak1"}
        assert g.materials[g.models[88]["first"]] == "wc/okinawa_door_wood_heavy"
    assert len(g.models) == len(c.submodels)
    assert set(g.names) == set(g.draws["model"])
    assert len(g.lightmaps) >= 1 and np.isfinite(g.vertices["light_uv"]).all()
    assert len(level.entities) and level.entities[0]["classname"] == "worldspawn"
    assert np.isfinite(c.triangles).all()
    models = geometry.bsp(g)
    assert sum(map(len, models)) == len(g.surfaces)
    for model in models:
        for s in model:
            assert np.isfinite(s.uv).all() and s.colors.shape == (len(s.positions), 4)
            assert np.allclose(np.linalg.norm(s.tangents, axis=1), 1, atol=.015)
            a, b, d = s.positions[s.faces].transpose(1, 0, 2)
            assert (np.sum(np.cross(d-a, b-a)*s.normals[s.faces].sum(1), axis=1) > 0).all()


@pytest.mark.mounted
def test_retail_sky_and_props(level, install):
    mount = IwdMount(install)
    mp = level.clip.kind == 12
    dependencies = ("common_mp", "localized_common_mp", "localized_mp_dome") if mp else ("common",)
    roots = zone_exports(install, tuple(install/"zone"/"english"/(k+".ff")
                                        for k in (*dependencies, level.name)))
    load = geometry.model_reader(roots)
    sky = world_material.sky(level, mount, roots, load)
    assert sky.name in level.gfx.materials
    assert len(sky.faces) == 6 and all(im.shape[0] >= 1024 and im.std() > 0 for im in sky.faces.values())
    assert all(load(name) for name in level.gfx.names.values())
    lights = list(adapter._lights(level, 1.))
    assert len(lights) == len(level.lights)-2 and any(light.projection for light in lights)
    assert all(np.isfinite(light.color).all() and min(light.radius) > 0 for light in lights)


@pytest.mark.mounted
def test_stream_rejects_wrong_directory_and_counts(install):
    name = "nazi_zombie_prototype"
    zone = install/"zone"/"english"/(name+".ff")
    ff = fastfile.read_fastfile(zone)
    with pytest.raises(ValueError, match="map directory"):
        world_ff.parse_world(replace(ff, assets=()), name, [])
    pos = ff.payload.index(name.encode()+b"\0")-800+52
    bad = ff.payload[:pos]+bytes(4)+ff.payload[pos+4:]
    listing = fastfile._run(install, zone, ["--skip-obj", "--list"]).splitlines()
    with pytest.raises(ValueError, match="surface spans"):
        world_ff.parse_world(replace(ff, payload=bad), name, listing)


@pytest.fixture(scope="module")
def bunker(install):
    pkg = json.loads((ROOT/"nacht/package.json").read_bytes())
    zones = tuple(install/"zone"/"english"/(n+".ff") for n in (*pkg["load"], pkg["map"]))
    data = world_ff.read_world(install, zones[-1])
    load = geometry.model_reader(zone_exports(install, zones))
    draws, geo, movers, features = adapter._geometry(data, load, pkg, pkg["scale"])
    return data, geo, movers, features, pkg


@pytest.mark.mounted
def test_bunker_collision_and_sound(bunker, install):
    data, geo, movers, features, pkg = bunker
    assert movers == ()
    assert not any(f.kind in ("door", "interactable") for f in features)
    assert not pkg["include_playerclip"]
    assert pkg["strip_gamemode_overlays"]
    assert len(geo.actor_clips) > 100 and len(geo.nav_clips) > 10
    world_bcm = collision.encode(geo.solids, actor_clips=geo.actor_clips, nav_clips=geo.nav_clips)
    world_rep = check_collision(world_bcm, floor=False)
    assert world_rep["contents"] == 0x19
    # A horizontal bullet ray across Nacht's curved stairwell banister (x = 90..205, y = 75, z = 165 DOOM units)
    # must pass straight through 0x01 solid collision while intersecting 0x18 actor-clip railing geometry.
    def ray_hits(tris, orig, dst):
        orig = np.asarray(orig, dtype=np.float64)
        d = np.asarray(dst, dtype=np.float64) - orig
        a, b, c = tris.astype(np.float64).transpose(1, 0, 2)
        e1, e2 = b - a, c - a
        h = np.cross(d, e2)
        det = np.einsum("ij,ij->i", e1, h)
        ok = np.abs(det) > 1e-6
        inv = np.zeros_like(det)
        inv[ok] = 1.0 / det[ok]
        s = orig - a
        u = np.einsum("ij,ij->i", s, h) * inv
        q = np.cross(s, e1)
        v = (q @ d) * inv
        t = np.einsum("ij,ij->i", e2, q) * inv
        return int((ok & (u >= 0.0) & (v >= 0.0) & (u + v <= 1.0) & (t >= 0.0) & (t <= 1.0)).sum())

    solid_tris = collision.triangles(world_bcm, contents=0x01)
    actor_tris = collision.triangles(world_bcm, contents=0x08)
    assert ray_hits(solid_tris, (90.0, 75.0, 165.0), (205.0, 75.0, 165.0)) == 0
    assert ray_hits(actor_tris, (90.0, 75.0, 165.0), (205.0, 75.0, 165.0)) >= 1
    # Second-floor iron-bar railing above the sandbags overlooking the stairwell (x = 90, y = 140..200, z = 300 DOOM units):
    assert ray_hits(solid_tris, (90.0, 140.0, 300.0), (90.0, 200.0, 300.0)) == 0
    assert ray_hits(actor_tris, (90.0, 140.0, 300.0), (90.0, 200.0, 300.0)) >= 1

    floor_bcm = collision.encode(geo.floors)
    floor_rep = check_collision(floor_bcm, floor=True)
    assert floor_rep["contents"] == 1 and floor_rep["floor_pick_rays"] > 0
    anchors = tuple(adapter._anchors(data.entities, geo.floors, pkg["scale"]))
    assert len(anchors) == 5 and all(a.origin[2] == 3.5 for a in anchors)
    bounds = np.array(pkg["play_bounds"])*pkg["scale"]
    blob = acoustic.encode(bounds, (), (), (1,))
    assert blob[:4] == b"SND\x0b"
    assert check_sound(blob, witnesses=[p.origin for p in anchors])["areas"] == 1

    # Opting out of strip_gamemode_overlays preserves scripted door/debris movers.
    zones = tuple(install/"zone"/"english"/(n+".ff") for n in (*pkg["load"], pkg["map"]))
    load = geometry.model_reader(zone_exports(install, zones))
    legacy_pkg = {**pkg, "strip_gamemode_overlays": False, "play_bounds": [-265, -455, -60, 1090, 1140, 330]}
    _, _, legacy_movers, legacy_features = adapter._geometry(data, load, legacy_pkg, pkg["scale"])
    assert len(legacy_movers) == 3
    assert sum(f.kind == "interactable" for f in legacy_features) == 6


def _walks(nav, scale, stair=None):
    links = defaultdict(set)
    for r in nav.reachabilities:
        if r.travel_flags != 32:
            continue
        # Remove intermediate-height links on the opposite side of the
        # building. Reaching both midpoints via one staircase is insufficient.
        if stair and 20*scale < r.sz < 130*scale and (r.sy > 500*scale) == (stair == "main"):
            continue
        links[r.from_area].add(r.to_area)

    def area(x, y, z):
        return augment.point_area(nav, x*scale, y*scale, z*scale+2)

    start = area(0, 424, 1)
    assert start
    seen, stack = {start}, [start]
    while stack:
        new = links[stack.pop()]-seen
        seen.update(new)
        stack.extend(new)
    return seen, area


@pytest.mark.mounted
def test_walk_both_stairs_ground_rooms_and_window_traversals(bunker):
    _, geo, _, _, pkg = bunker
    scale = pkg["scale"]
    bunker_bounds = np.array([-360, -520, -60, 1160, 1220, 330], dtype=float)
    # At 1.0x scale the 69-unit HELP doorway blocks DOOM's 96-wide monster96 hull; at 1.5x (103.5u) it walks into Room 2.
    nav96_unscaled = codec.read_binary(
        navigation.encode(96, bunker_bounds, (), geo.nav_floors / scale, geo.nav_blockers / scale)
    )
    seen96_1, area96_1 = _walks(nav96_unscaled, 1.0)
    assert area96_1(30, 832, 1) not in seen96_1

    nav96_scaled = codec.read_binary(
        navigation.encode(96, bunker_bounds * scale, (), geo.nav_floors, geo.nav_blockers)
    )
    for stair, midpoint in (("main", (155, 10, 80)), ("rear", (0, 1050, 85))):
        seen96, area96 = _walks(nav96_scaled, scale, stair)
        for witness in ((177, 587, 1), (30, 832, 1), midpoint, (0, 500, 144), (0, 700, 144)):
            assert area96(*witness) in seen96, ("monster96", stair, witness)

    nav48 = codec.read_binary(
        navigation.encode(48, bunker_bounds * scale, (), geo.nav_floors, geo.nav_blockers)
    )
    assert len(nav48.traversalPoints) > 10
    for stair, midpoint in (("main", (155, 10, 80)), ("rear", (0, 1050, 85))):
        seen, area = _walks(nav48, scale, stair)
        for witness in ((177, 587, 1), (30, 832, 1), midpoint, (0, 500, 144), (0, 700, 144)):
            assert area(*witness) in seen, (stair, witness)


def test_wc_water_synthesizes_muddy_reflective_water():
    from PIL import Image
    data = {
        "techniqueSet": "wc_water",
        "textures": [{"name": "colorMap", "image": "case64blue"}, {"name": "normalMap", "image": "ripple_n"}],
        "constants": [
            {"name": "waterColor", "literal": [0.267, 0.290, 0.208, 0.5]},
            {"nameFragment": "waterGroundC", "literal": [0.259, 0.267, 0.110, 0.0]},
        ],
    }
    images = {"bumpmap": Image.fromarray(np.full((64, 64, 3), (128, 128, 255), dtype=np.uint8))}
    lk = world_material._water_look("wc/puddle_muddy_green", data, images)
    assert lk.blend == "opaque" and not lk.cutout and abs(lk.gloss - 0.92) < 1.e-6
    assert (lk.specular == 56).all()
    # Muddy olive-green: green > red > blue (no case64blue placeholder).
    px = lk.diffuse[0, 0]
    assert px[1] >= px[0] > px[2] and px[3] == 255


def test_classify_material_ignores_shadowmap_pass_cutout_and_cull_none():
    wall_data = {
        "techniqueSet": "wc_l_sm_r0c0n0s0_sco",
        "stateBitsEntry": [0, 1, 2, 3, 1, -1, -1, -1, 1],
        "stateBits": [
            {"alphaTest": "disabled", "cullFace": "back", "depthWrite": True, "dstBlendRgb": "zero"},
            {"alphaTest": "disabled", "cullFace": "back", "depthWrite": True, "dstBlendRgb": "zero"},
            {"alphaTest": "ge128", "cullFace": "none", "polygonOffset": "offsetShadowmap", "depthWrite": True},
            {"alphaTest": "disabled", "cullFace": "none", "depthWrite": True},
        ],
    }
    assert world_material.classify_material(wall_data) == ("opaque", False, False)


@pytest.mark.mounted
def test_emitted_materials_bank_and_stair_routes():
    folder = paths.mods("custom-worlds")
    if not (folder/"mod.json").exists():
        pytest.skip("emit custom-worlds first")
    report = json.loads(folder.with_suffix(".emit.json").read_bytes())
    room = report["modules"]["nacht"]
    stats, scale = room["stats"], room["recipe"]["scale"]
    assert stats["lights"] >= 20 and stats["emitters"] >= 20 and stats["movers"] == 0
    assert "environments/nacht.decl" in room["files"]
    assert not any("fx_fire_" in p for p in room["files"] if p.startswith("particles/"))
    assert 1 <= stats["speakers"] <= 20 and 4 <= stats["probes"] <= 40
    assert room["files"]["map-modules/palettes/mega_blessed/nacht.bmodel"]["size"] < 64 * 1024 * 1024
    assert stats["sky_image"] == "makin1_ft"
    board = stats["vt"]
    col, row = mega2.square_origin(board["square"])
    width = mega2.PAGE * mega2.SQ_PAGES
    assert 75 <= stats["layered_materials"] <= 115
    assert 15 <= sum(r.get("kind") == "cutout" for r in board["rows"]) == stats["cutout_materials"] <= 40
    assert stats["translucent_materials"] >= 15
    for tile in board["rows"]:
        w, h, x, y = tile["rectangle"]
        assert col*width <= x < x+w <= (col+1)*width
        assert row*width <= y < y+h <= (row+1)*width

    bank = bank_check.parse_bank((folder/"sounds/nacht.bnk").read_bytes())
    assert bank["bkhd"][:2] == (113, bank_check.fnv1(report["salt"]+"_nacht"))
    assert len(bank["media"]) >= 25
    assert sum(o["type"] == 4 for o in bank["objs"].values()) >= 14
    nav = codec.read_binary((folder/"map-modules/nacht/nacht.baas_monster48").read_bytes())
    assert len(nav.traversalPoints) > 20
    for stair in ("main", "rear"):
        seen, area = _walks(nav, scale, stair)
        assert area(177, 587, 1) in seen and area(30, 832, 1) in seen and area(0, 500, 144) in seen
    # Exterior south courtyard beyond the M1 Carbine wall joins the bunker cluster via baked window traversals.
    yard_area = augment.point_area(nav, -293.0 * scale, -688.0 * scale, -16.0 * scale + 2.0)
    assert yard_area > 0 and nav.areas[yard_area].cluster == nav.areas[area(0, 424, 1)].cluster
    nav96 = codec.read_binary((folder/"map-modules/nacht/nacht.baas_monster96").read_bytes())
    for stair in ("main", "rear"):
        seen96, area96 = _walks(nav96, scale, stair)
        assert area96(177, 587, 1) in seen96 and area96(30, 832, 1) in seen96 and area96(0, 500, 144) in seen96
    yard_area96 = augment.point_area(nav96, -293.0 * scale, -688.0 * scale, -16.0 * scale + 2.0)
    assert yard_area96 > 0 and nav96.areas[yard_area96].cluster == nav96.areas[area96(0, 424, 1)].cluster

